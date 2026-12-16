#include "sbproto.h"

#include <stdio.h>
#include <string.h>

static void put(sb_req *r, const char *s)
{
    size_t n = strlen(s);
    if (r->len + n + 1 > r->cap) {
        r->overflow = 1;
        return;
    }
    memcpy(r->buf + r->len, s, n + 1);
    r->len += n;
}

static void put_str(sb_req *r, const char *s)
{
    char c[8];
    put(r, "\"");
    for (; *s; s++) {
        unsigned char u = (unsigned char)*s;
        if (u == '"' || u == '\\') {
            c[0] = '\\'; c[1] = (char)u; c[2] = 0;
        } else if (u < 0x20) {
            snprintf(c, sizeof c, "\\u%04x", u);
        } else {
            c[0] = (char)u; c[1] = 0;
        }
        put(r, c);
    }
    put(r, "\"");
}

void sb_req_begin(sb_req *r, char *buf, size_t cap, int id, const char *cmd)
{
    char n[24];
    r->buf = buf; r->cap = cap; r->len = 0; r->nargs = 0; r->overflow = 0;
    if (cap) buf[0] = 0;
    snprintf(n, sizeof n, "%d", id);
    put(r, "{\"id\":"); put(r, n); put(r, ",\"cmd\":"); put_str(r, cmd);
}

static void key(sb_req *r, const char *k)
{
    put(r, ","); put_str(r, k); put(r, ":");
    r->nargs++;
}

void sb_req_str(sb_req *r, const char *k, const char *v) { key(r, k); put_str(r, v); }
void sb_req_bool(sb_req *r, const char *k, int v) { key(r, k); put(r, v ? "true" : "false"); }
void sb_req_int(sb_req *r, const char *k, long v)
{
    char n[24];
    snprintf(n, sizeof n, "%ld", v);
    key(r, k); put(r, n);
}

int sb_req_end(sb_req *r)
{
    put(r, "}");
    return r->overflow ? -1 : (int)r->len;
}

/* ---- replies ---- */

/* Position just after `"key":` (and spaces), searching from `from`; NULL if absent. Keys are matched as whole quoted strings
 * that are followed by a colon, so a value equal to the key name is not mistaken for it. */
static const char *find_key(const char *from, const char *k)
{
    char pat[96];
    size_t pl;
    const char *p = from;
    snprintf(pat, sizeof pat, "\"%s\"", k);
    pl = strlen(pat);
    while ((p = strstr(p, pat)) != NULL) {
        const char *q = p + pl;
        while (*q == ' ') q++;
        if (*q == ':') {
            q++;
            while (*q == ' ') q++;
            return q;
        }
        p += pl;
    }
    return NULL;
}

int sb_reply_ok(const char *reply)
{
    const char *p = find_key(reply, "ok");
    return p && strncmp(p, "true", 4) == 0;
}

static int read_scalar(const char *p, char *out, size_t cap)
{
    size_t n = 0;
    if (!cap) return 0;
    if (*p == '"') {
        for (p++; *p && *p != '"'; p++) {
            if (*p == '\\' && p[1]) {
                p++;
                if (*p == 'n') { if (n + 1 < cap) out[n++] = '\n'; continue; }
                if (*p == 't') { if (n + 1 < cap) out[n++] = '\t'; continue; }
                if (*p == 'u' && p[1] && p[2] && p[3] && p[4]) { p += 4; if (n + 1 < cap) out[n++] = '?'; continue; }
            }
            if (n + 1 < cap) out[n++] = *p;
        }
    } else {
        while (*p && *p != ',' && *p != '}' && *p != ' ' && *p != ']') {
            if (n + 1 < cap) out[n++] = *p;
            p++;
        }
    }
    out[n] = 0;
    return 1;
}

void sb_reply_error(const char *reply, char *out, size_t cap)
{
    const char *p = find_key(reply, "error");
    if (!cap) return;
    out[0] = 0;
    if (p) read_scalar(p, out, cap);
}

void sb_reply_message(const char *reply, char *out, size_t cap)
{
    const char *p = find_key(reply, "message");
    if (!cap) return;
    out[0] = 0;
    if (p) read_scalar(p, out, cap);
}

int sb_field(const char *reply, const char *k, char *out, size_t cap)
{
    const char *res = find_key(reply, "result");
    const char *p = find_key(res ? res : reply, k);
    if (!p) { if (cap) out[0] = 0; return 0; }
    if (strncmp(p, "null", 4) == 0) { if (cap) out[0] = 0; return 1; }
    return read_scalar(p, out, cap);
}

int sb_str_array(const char *reply, const char *k, char *pool, size_t pool_cap, const char **ptrs, int max_ptrs)
{
    const char *res = find_key(reply, "result");
    const char *p = find_key(res ? res : reply, k);
    size_t used = 0;
    int n = 0;
    if (!p || *p != '[') return 0;
    for (p++; *p && *p != ']' && n < max_ptrs;) {
        if (*p == '"') {
            size_t cap_left = pool_cap - used;
            if (cap_left < 2) break;
            read_scalar(p, pool + used, cap_left);
            ptrs[n++] = pool + used;
            used += strlen(pool + used) + 1;
            for (p++; *p && *p != '"'; p++) if (*p == '\\' && p[1]) p++;
            if (*p) p++;
        } else {
            p++;
        }
    }
    return n;
}

const char *sb_obj_array(const char *reply, const char *k)
{
    const char *res = find_key(reply, "result");
    const char *p = find_key(res ? res : reply, k);
    return p && *p == '[' ? p + 1 : NULL;
}

const char *sb_obj_next(const char *cur, char *out, size_t cap)
{
    const char *p = cur, *start;
    int depth = 0;
    size_t n;
    if (!cur || !cap) return NULL;
    while (*p && *p != '{' && *p != ']') p++;
    if (*p != '{') return NULL;
    start = p;
    for (; *p; p++) {
        if (*p == '"') {
            for (p++; *p && *p != '"'; p++) if (*p == '\\' && p[1]) p++;
            if (!*p) return NULL;
        } else if (*p == '{') depth++;
        else if (*p == '}' && --depth == 0) break;
    }
    if (*p != '}') return NULL;
    n = (size_t)(p - start) + 1;
    if (n >= cap) n = cap - 1;     /* a too-long object is cut: the caller's fields are short, and a cut object never reads past out */
    memcpy(out, start, n);
    out[n] = 0;
    return p + 1;
}

int sb_home_enabled(const char *reply, const char *id)
{
    const char *cur = sb_obj_array(reply, "homes");
    char obj[256], v[16], name[16];
    while (cur && (cur = sb_obj_next(cur, obj, sizeof obj))) {
        if (!sb_field(obj, "id", name, sizeof name) || strcmp(name, id)) continue;
        return sb_field(obj, "enabled", v, sizeof v) && !strcmp(v, "true");
    }
    return -1;
}
