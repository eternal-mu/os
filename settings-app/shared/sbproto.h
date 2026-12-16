/* ds-os settings app: the sysbridge request/reply codec. Portable C99, no console SDK, no I/O.
 * Protocol: docs/sysbridge-api.md (one JSON object per line). Transport (how a line reaches the daemon) is separate: see sbtransport.h. */
#ifndef ETERNALOS_SBPROTO_H
#define ETERNALOS_SBPROTO_H

#include <stddef.h>

/* ---- requests ---- */
typedef struct {
    char *buf;
    size_t cap, len;
    int nargs, overflow;
} sb_req;

/* Starts {"id":N,"cmd":"..."}. Add args, then sb_req_end() (always call it); the result is NUL-terminated, no newline. */
void sb_req_begin(sb_req *r, char *buf, size_t cap, int id, const char *cmd);
void sb_req_str(sb_req *r, const char *key, const char *value);   /* value is JSON-escaped */
void sb_req_int(sb_req *r, const char *key, long value);
void sb_req_bool(sb_req *r, const char *key, int value);
/* Returns the request length, or -1 when it did not fit. */
int sb_req_end(sb_req *r);

/* ---- replies ---- */
/* 1 when the reply is {"ok":true,...}. */
int sb_reply_ok(const char *reply);
/* Copies the "error" code ("" when absent). */
void sb_reply_error(const char *reply, char *out, size_t cap);
/* Copies the plain-text "message" a failed reply may carry next to its code ("" when absent). */
void sb_reply_message(const char *reply, char *out, size_t cap);
/* The scalar after "key": (strings unescaped, no quotes; numbers/true/false as text). Searches the "result" object. 1 if found. */
int sb_field(const char *reply, const char *key, char *out, size_t cap);
/* The strings in the array after "key": copied back to back (NUL-separated) into pool; ptrs[i] point into it. Returns the count. */
int sb_str_array(const char *reply, const char *key, char *pool, size_t pool_cap, const char **ptrs, int max_ptrs);
/* An array of objects (the games.list reply): sb_obj_array() points inside the array after "key": (NULL if absent); sb_obj_next(cur, out, cap) copies the
 * next {...} into out (NUL-terminated; read it with sb_field) and returns the cursor after it, or NULL when there is no more. */
const char *sb_obj_array(const char *reply, const char *key);
const char *sb_obj_next(const char *cur, char *out, size_t cap);
/* homes.status: 1 when the home `id` is listed and enabled, 0 when listed and off, -1 when it is not in the reply (read it as "on": the switch refuses). */
int sb_home_enabled(const char *reply, const char *id);

#endif
