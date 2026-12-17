#include "model.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sbproto.h"

static void setstatus(sb_model *m, const char *fmt, const char *a)
{
    snprintf(m->status, sizeof m->status, fmt, a ? a : "");
}

/* One request/reply. Returns 1 on ok:true; on failure sets the status line. reply (if given) always holds the reply text. */
static int call(sb_model *m, sb_req *rq, char *reply, size_t cap)
{
    char err[48], msg[96];
    int n = sb_req_end(rq);
    reply[0] = 0;
    m->failed = 1;
    if (n < 0) { setstatus(m, "Request too long", NULL); return 0; }
    if (m->tr.roundtrip(m->tr.ctx, rq->buf, (size_t)n, reply, cap) != 0) { setstatus(m, "Cannot reach the system. Reopen Settings and try again.", NULL); return 0; }
    if (!sb_reply_ok(reply)) {
        sb_reply_error(reply, err, sizeof err);
        sb_reply_message(reply, msg, sizeof msg);
        if (!strcmp(err, "confirm_pending") && !m->conf_on && sb_field(reply, "token", m->conf_token, sizeof m->conf_token) && m->conf_token[0]) {
            /* SR-06: the device waits for the chord. Not an error: the status line says what to hold, and the UI polls sbm_poll_confirm. */
            m->conf_on = 1, m->conf_page = m->page, m->conf_row = m->act_row;
            setstatus(m, "%s", msg[0] ? msg : "Hold L + R on the device for 2 seconds to confirm.");
            m->failed = 0;
            return 0;
        }
        if (msg[0]) setstatus(m, "%s", msg);   /* the system's own sentence (RetroAchievements sign-in): never the raw code */
        else if (!strcmp(err, "no_previous")) setstatus(m, "No earlier version is saved. Keep using this version.", NULL);
        else if (!strcmp(err, "ota_unavailable")) setstatus(m, "Updates unavailable. Check your setup in EternalOS Connect.", NULL);
        else if (!strcmp(err, "hbmenu_unavailable")) setstatus(m, "Launcher unavailable. Check your setup in EternalOS Connect.", NULL);
        else if (!strcmp(err, "busy")) setstatus(m, "The system is busy. Try again in a moment.", NULL);
        else setstatus(m, "Could not finish. Try again or report the problem.", NULL);
        return 0;
    }
    m->failed = 0;
    return 1;
}

static int simple(sb_model *m, const char *cmd, char *reply, size_t cap)
{
    char buf[160];
    sb_req rq;
    sb_req_begin(&rq, buf, sizeof buf, m->next_id++, cmd);
    return call(m, &rq, reply, cap);
}

void sbm_init(sb_model *m, sb_transport tr, sb_ui ui)
{
    int i;
    memset(m, 0, sizeof *m);
    m->tr = tr;
    m->ui = ui;
    m->next_id = 1;
    m->act_row = -1;
    for (i = 0; i < SBM_CACHE; i++) m->cache[i].reply = m->cache_store[i];
}

int sbm_connect(sb_model *m)
{
    char *r = m->detail; /* scratch */
    char v[40];
    if (!simple(m, "hello", r, sizeof m->detail)) return -1;
    if (!sb_field(r, "api", v, sizeof v) || atoi(v) != 1) { setstatus(m, "Unsupported system version", NULL); return -1; }
    sb_field(r, "device", m->device, sizeof m->device);
    m->detail[0] = 0;
    m->connected = 1;
    return 0;
}

static sbm_cache_entry *cache_find(sb_model *m, const char *cmd)
{
    int i;
    for (i = 0; i < SBM_CACHE; i++) if (m->cache[i].cmd[0] && strcmp(m->cache[i].cmd, cmd) == 0) return &m->cache[i];
    return NULL;
}

static sbm_cache_entry *cache_slot(sb_model *m, const char *cmd)
{
    int i;
    sbm_cache_entry *e = cache_find(m, cmd);
    if (e) return e;
    for (i = 0; i < SBM_CACHE; i++) if (!m->cache[i].cmd[0]) { e = &m->cache[i]; break; }
    if (!e) e = &m->cache[0];
    snprintf(e->cmd, sizeof e->cmd, "%s", cmd);
    e->reply[0] = 0;
    return e;
}

static const char *fetch(sb_model *m, const char *cmd)
{
    sbm_cache_entry *e = cache_slot(m, cmd);
    /* The optional launcher must not replace the system update result or block the page. */
    if (!strcmp(cmd, "hbmenu.status")) {
        char status[sizeof m->status];
        int failed = m->failed;
        strcpy(status, m->status);
        if (!simple(m, cmd, e->reply, SBM_REPLY)) e->reply[0] = 0;
        strcpy(m->status, status);
        m->failed = failed;
    } else if (!simple(m, cmd, e->reply, SBM_REPLY)) e->reply[0] = 0;
    return e->reply;
}

static int nch(const sb_model *m, const sb_row *r) { return r->dyn_choices ? m->ndyn : r->nchoices; }
static const char *chval(const sb_model *m, const sb_row *r, int i) { return r->dyn_choices ? m->dyn_choices[i] : r->choices[i]; }
static const char *chlabel(const sb_model *m, const sb_row *r, int i)
{
    return (r->dyn_choices || !r->choice_labels) ? chval(m, r, i) : r->choice_labels[i];
}

int sbm_row_interactive(const sb_row *r) { return r->kind != SB_ROW_INFO; }

/* The row's current wire value (from the cached replies); "" when unknown. */
static void row_raw(sb_model *m, const sb_row *r, char *out, size_t cap)
{
    const char *cmd = NULL, *field = NULL, *reply;
    out[0] = 0;
    if (r->kind == SB_ROW_SETTING) { cmd = "settings.all"; field = r->key; }
    else if (r->kind == SB_ROW_CHOICE || r->kind == SB_ROW_TOGGLE) { cmd = r->read_cmd; field = r->read_field; }
    else if (r->kind == SB_ROW_INFO) { cmd = r->cmd; field = r->field; }
    if (!cmd) return;
    { sbm_cache_entry *e = cache_find(m, cmd); reply = e ? e->reply : ""; }
    if (reply[0]) sb_field(reply, field, out, cap);
}

/* 1 when the row is locked by its gate (both gate keys hold gate_val, e.g. Integer scale while both screens are Fill). */
static int row_locked(sb_model *m, const sb_row *r)
{
    char a[32], b[32], *all;
    sbm_cache_entry *e;
    if (!r->gate_a || r->kind != SB_ROW_SETTING) return 0;
    e = cache_find(m, "settings.all");
    all = e ? e->reply : "";
    if (!all[0]) return 0;
    sb_field(all, r->gate_a, a, sizeof a);
    sb_field(all, r->gate_b, b, sizeof b);
    return strcmp(a, r->gate_val) == 0 && strcmp(b, r->gate_val) == 0;
}

static void first_line(char *s)
{
    char *nl = strchr(s, '\n');
    if (nl) *nl = 0;
}

static void compute_values(sb_model *m)
{
    const sb_page *p = &sb_pages[m->page];
    int i, k;
    for (i = 0; i < p->nrows && i < SBM_MAX_ROWS; i++) {
        const sb_row *r = &p->rows[i];
        char raw[64], *v = m->values[i];
        v[0] = 0;
        if (r->kind == SB_ROW_ACTION) continue;
        row_raw(m, r, raw, sizeof raw);
        if (row_locked(m, r)) snprintf(v, sizeof m->values[0], "%s", r->gate_text);
        else if (r->kind == SB_ROW_TOGGLE || (r->kind == SB_ROW_SETTING && r->vtype == SB_V_BOOL))
            snprintf(v, sizeof m->values[0], "%s", raw[0] ? (strcmp(raw, "true") == 0 ? "On" : "Off") : "-");
        else if (nch(m, r) > 0) {
            snprintf(v, sizeof m->values[0], "%s", raw[0] ? raw : "-");
            for (k = 0; k < nch(m, r); k++)
                if (strcmp(chval(m, r, k), raw) == 0) { snprintf(v, sizeof m->values[0], "%s", chlabel(m, r, k)); break; }
        } else
            snprintf(v, sizeof m->values[0], "%s", raw[0] ? raw : "-");
        first_line(v);
    }
}

static void load_page(sb_model *m, int keep_lazy)
{
    const sb_page *p = &sb_pages[m->page];
    int i;
    if (!keep_lazy) {
        for (i = 0; i < SBM_CACHE; i++) m->cache[i].cmd[0] = 0;
    } else {
        for (i = 0; i < SBM_CACHE; i++) {
            int lazy = strcmp(m->cache[i].cmd, "ota.check") == 0;
            if (!lazy) m->cache[i].cmd[0] = 0;
        }
    }
    m->ndyn = 0;
    for (i = 0; i < p->nrows; i++) {
        const sb_row *r = &p->rows[i];
        if (r->kind == SB_ROW_SETTING && !cache_find(m, "settings.all")) fetch(m, "settings.all");
        if ((r->kind == SB_ROW_CHOICE || r->kind == SB_ROW_TOGGLE) && !cache_find(m, r->read_cmd)) fetch(m, r->read_cmd);
        if (r->kind == SB_ROW_INFO && !r->lazy && !cache_find(m, r->cmd)) fetch(m, r->cmd);
        if (r->dyn_choices && !m->ndyn) {
            const char *rep = fetch(m, "profile.reserved_keys");
            m->ndyn = sb_str_array(rep, "keys", m->dyn_pool, sizeof m->dyn_pool, m->dyn_choices, SBM_DYN);
        }
    }
    compute_values(m);
}

int sbm_page_index(const char *id)
{
    for (int i = 0; i < sb_npages; i++) if (!strcmp(sb_pages[i].id, id)) return i;
    return -1;
}

/* The Switch System page: which home runs and which are on. A reply that cannot be read leaves every home on (mode.switch still refuses a home that is off). */
static void load_homes(sb_model *m)
{
    const sb_page *p = &sb_pages[m->page];
    char r[SBM_REPLY];
    int i;
    m->home_cur[0] = 0;
    for (i = 0; i < SBM_MAX_ROWS; i++) { m->home_on[i] = 1; m->home_hide[i] = 0; }
    if (simple(m, "mode.current", r, sizeof r)) sb_field(r, "mode", m->home_cur, sizeof m->home_cur);
    if (simple(m, "homes.status", r, sizeof r) && sb_obj_array(r, "homes"))
        for (i = 0; i < p->nrows && i < SBM_MAX_ROWS; i++) {
            int on = p->rows[i].val ? sb_home_enabled(r, p->rows[i].val) : 1;
            m->home_on[i] = on != 0;
            m->home_hide[i] = on < 0;     /* not listed: the device does not have this home */
        }
    m->failed = 0;
    m->status[0] = 0;
}

void sbm_open_page(sb_model *m, int p)
{
    if (p < 0 || p >= sb_npages) return;
    m->page = p;
    m->status[0] = 0;
    m->detail[0] = 0;
    if (sb_pages[p].open_cmd) { char r[SBM_REPLY]; simple(m, sb_pages[p].open_cmd, r, sizeof r); m->failed = 0; m->status[0] = 0; }
    load_page(m, 0);
    if (!strcmp(sb_pages[p].id, "switch")) load_homes(m);
    /* an INFO row filled by a previous check is meaningless on a fresh page */
}

const char *sbm_row_value(const sb_model *m, int row) { return row >= 0 && row < SBM_MAX_ROWS ? m->values[row] : ""; }
const char *sbm_status(const sb_model *m) { return m->status; }
const char *sbm_detail(const sb_model *m) { return m->detail; }

/* Sends settings.set for a store key. 1 = ok. */
static int set_setting(sb_model *m, const sb_row *r, const char *wire)
{
    char buf[160], reply[256];
    sb_req rq;
    sb_req_begin(&rq, buf, sizeof buf, m->next_id++, "settings.set");
    sb_req_str(&rq, "key", r->key);
    if (r->vtype == SB_V_BOOL) sb_req_bool(&rq, "value", strcmp(wire, "true") == 0);
    else if (r->vtype == SB_V_INT) sb_req_int(&rq, "value", atol(wire));
    else sb_req_str(&rq, "value", wire);
    return call(m, &rq, reply, sizeof reply);
}

static int set_via_cmd(sb_model *m, const sb_row *r, const char *wire, int as_bool)
{
    char buf[160], reply[256];
    sb_req rq;
    sb_req_begin(&rq, buf, sizeof buf, m->next_id++, r->cmd);
    if (as_bool) sb_req_bool(&rq, r->arg, strcmp(wire, "true") == 0);
    else sb_req_str(&rq, r->arg, wire);
    return call(m, &rq, reply, sizeof reply);
}

static int index_of(const sb_model *m, const sb_row *r, const char *raw)
{
    int k;
    for (k = 0; k < nch(m, r); k++) if (strcmp(chval(m, r, k), raw) == 0) return k;
    return -1;
}

static void finish_action(sb_model *m, const sb_row *r, const char *reply)
{
    char v[256];
    int unreachable = 0;
    { sbm_cache_entry *e = cache_slot(m, r->cmd); snprintf(e->reply, SBM_REPLY, "%s", reply); }
    m->detail[0] = 0;
    setstatus(m, "Done", NULL);
    if (strcmp(r->cmd, "ota.check") == 0) {
        m->update_available = sb_field(reply, "available", v, sizeof v) && strcmp(v, "true") == 0;
        if (!m->update_available && sb_field(reply, "unreachable", v, sizeof v) && !strcmp(v, "true")) {
            unreachable = 1;   /* no connection: never "Up to date" (the server answering "nothing for you" still is) */
            setstatus(m, "Couldn't check for updates. Check Wi-Fi and try again.", NULL);
        } else if (m->update_available) {
            char ver[64] = "";
            sb_field(reply, "version", ver, sizeof ver);
            sb_field(reply, "notes", m->detail, sizeof m->detail);
            snprintf(m->status, sizeof m->status, "Update %s available", ver);
        } else {
            setstatus(m, "Up to date", NULL);
        }
    } else if (strcmp(r->cmd, "update.start") == 0) {
        m->update_available = 0;
        m->update_in_progress = 1;
        setstatus(m, "Installing update...", NULL);
    } else if (strcmp(r->cmd, "ota.rollback") == 0) {
        setstatus(m, "Rolled back: restart to finish", NULL);
    } else if (r->field && sb_field(reply, r->field, m->detail, sizeof m->detail)) {
        setstatus(m, r->field[0] ? "Saved" : "Done", NULL);
        if (strcmp(r->field, "path") == 0)
            setstatus(m, m->detail[0] ? "Report saved" : "No report yet. Choose Collect logs first.", NULL);
    }
    load_page(m, 1);
    if (unreachable) m->failed = 1;   /* load_page's own requests succeeded; the check did not */
}

static void run_action(sb_model *m, const sb_row *r)
{
    char buf[512], reply[SBM_REPLY], answers[SB_MAX_PROMPTS][128];
    sb_req rq;
    int i, ok;
    if (r->confirm && m->ui.confirm && !m->ui.confirm(m->ui.ui, "Are you sure?")) { setstatus(m, "Cancelled", NULL); return; }
    for (i = 0; i < r->nprompts; i++) {
        answers[i][0] = 0;
        if (!m->ui.prompt || !m->ui.prompt(m->ui.ui, r->prompts[i], strcmp(r->prompts[i], "password") == 0, answers[i], sizeof answers[i])) {
            setstatus(m, "Cancelled", NULL);
            memset(answers, 0, sizeof answers);
            return;
        }
    }
    sb_req_begin(&rq, buf, sizeof buf, m->next_id++, r->cmd);
    for (i = 0; i < r->nprompts; i++) sb_req_str(&rq, r->prompts[i], answers[i]);
    if (r->arg && r->val) sb_req_str(&rq, r->arg, r->val);
    m->act_row = (int)(r - sb_pages[m->page].rows);
    ok = call(m, &rq, reply, sizeof reply);
    m->act_row = -1;
    memset(buf, 0, sizeof buf);        /* the password never lingers */
    memset(answers, 0, sizeof answers);
    if (!ok) return;
    finish_action(m, r, reply);
}

int sbm_poll_update(sb_model *m)
{
    char reply[SBM_REPLY], phase[32];
    if (!m->update_in_progress) return 0;
    if (simple(m, "update.status", reply, sizeof reply)) {
        sb_field(reply, "phase", phase, sizeof phase);
        if (!strcmp(phase, "checking") || !strcmp(phase, "downloading")) return 0;
        if (!strcmp(phase, "reboot_required")) {
            if (simple(m, "update.reboot", reply, sizeof reply)) setstatus(m, "Restarting...", NULL);
        } else if (!strcmp(phase, "up_to_date")) {
            setstatus(m, "Up to date", NULL);
        } else {
            m->failed = 1;
            if (!sb_field(reply, "text", m->status, sizeof m->status)) setstatus(m, "Update failed. Check Wi-Fi and power, then try again.", NULL);
        }
    }
    m->update_in_progress = 0;
    return 1;
}

void sbm_adjust(sb_model *m, int row, int dir)
{
    const sb_page *p = &sb_pages[m->page];
    const sb_row *r;
    char raw[64], out[32];
    int k;
    if (row < 0 || row >= p->nrows) return;
    r = &p->rows[row];
    if (row_locked(m, r)) return;
    row_raw(m, r, raw, sizeof raw);
    m->status[0] = 0;
    if (r->kind == SB_ROW_SETTING && r->vtype == SB_V_INT) {
        long x = atol(raw) + (long)dir * r->step;
        if (x < r->min) x = r->min;
        if (x > r->max) x = r->max;
        snprintf(out, sizeof out, "%ld", x);
        if (set_setting(m, r, out)) load_page(m, 1);
    } else if (nch(m, r) > 0 && (r->kind == SB_ROW_SETTING || r->kind == SB_ROW_CHOICE)) {
        k = index_of(m, r, raw);
        k = (k + dir + nch(m, r)) % nch(m, r);
        if (k < 0) k = 0;
        if (r->kind == SB_ROW_SETTING ? set_setting(m, r, chval(m, r, k)) : set_via_cmd(m, r, chval(m, r, k), 0)) load_page(m, 1);
    } else if (r->kind == SB_ROW_TOGGLE || (r->kind == SB_ROW_SETTING && r->vtype == SB_V_BOOL)) {
        const char *nv = strcmp(raw, "true") == 0 ? "false" : "true";
        if (r->kind == SB_ROW_TOGGLE ? set_via_cmd(m, r, nv, 1) : set_setting(m, r, nv)) load_page(m, 1);
    }
}

static int is_bool_row(const sb_row *r) { return r->kind == SB_ROW_TOGGLE || (r->kind == SB_ROW_SETTING && r->vtype == SB_V_BOOL); }

int sbm_choice_count(const sb_model *m, int row)
{
    const sb_row *r;
    if (row < 0 || row >= sb_pages[m->page].nrows) return 0;
    r = &sb_pages[m->page].rows[row];
    if (row_locked((sb_model *)m, r)) return 0;
    if (is_bool_row(r)) return 2;
    return (r->kind == SB_ROW_SETTING || r->kind == SB_ROW_CHOICE) ? nch(m, r) : 0;
}

const char *sbm_choice_label(const sb_model *m, int row, int i)
{
    const sb_row *r = &sb_pages[m->page].rows[row];
    if (is_bool_row(r)) return i ? "Off" : "On";
    return chlabel(m, r, i);
}

int sbm_choice_index(sb_model *m, int row)
{
    const sb_row *r = &sb_pages[m->page].rows[row];
    char raw[64];
    row_raw(m, r, raw, sizeof raw);
    if (is_bool_row(r)) return raw[0] ? (strcmp(raw, "true") == 0 ? 0 : 1) : -1;
    return index_of(m, r, raw);
}

int sbm_choose(sb_model *m, int row, int i)
{
    const sb_row *r;
    const char *wire;
    int ok;
    if (row < 0 || row >= sb_pages[m->page].nrows || i < 0 || i >= sbm_choice_count(m, row)) return 0;
    r = &sb_pages[m->page].rows[row];
    m->status[0] = 0;
    if (is_bool_row(r)) {
        wire = i ? "false" : "true";
        ok = r->kind == SB_ROW_TOGGLE ? set_via_cmd(m, r, wire, 1) : set_setting(m, r, wire);
    } else {
        wire = chval(m, r, i);
        ok = r->kind == SB_ROW_SETTING ? set_setting(m, r, wire) : set_via_cmd(m, r, wire, 0);
    }
    if (ok) load_page(m, 1);
    return ok;
}

void sbm_activate(sb_model *m, int row)
{
    const sb_page *p = &sb_pages[m->page];
    const sb_row *r;
    if (row < 0 || row >= p->nrows) return;
    r = &p->rows[row];
    if (r->kind == SB_ROW_ACTION) { run_action(m, r); return; }
    if (r->kind == SB_ROW_INFO) return;
    if (r->kind == SB_ROW_SETTING && r->vtype == SB_V_INT) { /* A on a slider steps up, wrapping to the minimum */
        char raw[32];
        row_raw(m, r, raw, sizeof raw);
        sbm_adjust(m, row, atol(raw) + r->step > r->max ? -((r->max - r->min) / r->step) : 1);
        return;
    }
    sbm_adjust(m, row, 1);
}

int sbm_get(sb_model *m, const char *key, char *out, size_t cap)
{
    char buf[160], reply[256], status[sizeof m->status];   /* a settings.get reply is one short value */
    int failed = m->failed, ok;
    sb_req rq;
    memcpy(status,m->status,sizeof status);
    sb_req_begin(&rq,buf,sizeof buf,m->next_id++,"settings.get");
    sb_req_str(&rq,"key",key);
    ok = call(m,&rq,reply,sizeof reply) && sb_field(reply,"value",out,cap);
    memcpy(m->status,status,sizeof status);
    m->failed = failed;
    return ok;
}


int sbm_confirm_waiting(const sb_model *m) { return m->conf_on; }

#define NOT_CONFIRMED "Not confirmed. Nothing was changed."

int sbm_poll_confirm(sb_model *m)
{
    char buf[160], reply[SBM_REPLY], state[16];
    sb_req rq;
    int n;
    if (!m->conf_on) return 0;
    sb_req_begin(&rq, buf, sizeof buf, m->next_id++, "confirm.status");
    sb_req_str(&rq, "token", m->conf_token);
    n = sb_req_end(&rq);
    reply[0] = 0;
    if (n < 0 || m->tr.roundtrip(m->tr.ctx, rq.buf, (size_t)n, reply, sizeof reply) != 0 || !sb_reply_ok(reply)) {
        m->conf_on = 0, m->failed = 1;
        setstatus(m, "Cannot reach the system. Reopen Settings and try again.", NULL);
        return 1;
    }
    sb_field(reply, "state", state, sizeof state);
    if (!strcmp(state, "pending")) return 0;   /* the status line keeps saying what to hold */
    m->conf_on = 0;
    if (!strcmp(state, "applied")) {
        m->failed = 0;
        m->status[0] = 0;
        if (m->conf_row >= 0 && m->conf_page >= 0 && m->conf_page < sb_npages && m->conf_row < sb_pages[m->conf_page].nrows) {
            m->detail[0] = 0;
            finish_action(m, &sb_pages[m->conf_page].rows[m->conf_row], reply);
        } else load_page(m, 1);
        return 1;
    }
    m->failed = 1;
    setstatus(m, !strcmp(state, "failed") ? "Could not finish. Try again or report the problem." : NOT_CONFIRMED, NULL);
    return 1;
}
