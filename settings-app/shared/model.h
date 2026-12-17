/* ds-os settings app: the page model engine. Portable C99. Talks to sysbridge only through an sb_transport; asks the UI layer
 * for text input and confirmation through sb_ui. The 3DS (or a future DS/DSi) code only draws what this holds and feeds it input. */
#ifndef ETERNALOS_MODEL_H
#define ETERNALOS_MODEL_H

#include "pagemodel.h"
#include "sbtransport.h"

#define SBM_CACHE 6
#define SBM_REPLY 8192
#define SBM_MAX_ROWS 16
#define SBM_DYN 8

typedef struct {
    int (*prompt)(void *ui, const char *label, int secret, char *out, size_t cap); /* 1 = text entered, 0 = cancelled */
    int (*confirm)(void *ui, const char *message);                                  /* 1 = yes */
    void *ui;
} sb_ui;

typedef struct {
    char cmd[32];
    char *reply; /* SBM_REPLY bytes, "" = empty */
} sbm_cache_entry;

typedef struct {
    sb_transport tr;
    sb_ui ui;
    int next_id;
    int connected;
    int failed, update_available, update_in_progress;
    char status[96];
    char detail[SBM_REPLY];
    char device[40];
    sbm_cache_entry cache[SBM_CACHE];
    char cache_store[SBM_CACHE][SBM_REPLY];
    char values[SBM_MAX_ROWS][64];
    char dyn_pool[256];
    const char *dyn_choices[SBM_DYN]; /* the hotkey row's choices, from profile.reserved_keys */
    int ndyn;
    int page;
    char home_cur[16];            /* the Switch System page: the running home (mode.current), "" when unknown */
    char home_hide[SBM_MAX_ROWS]; /* ... 1 when homes.status answered and does not list that home at all (the device lacks its capability: the Other home): the row is left out, not greyed */
    char home_on[SBM_MAX_ROWS];   /* ... and per row: 1 when that home's files are there (homes.status; unknown counts as on) */
    int act_row;                  /* the action row being run (-1 = none): where a held request resumes */
    int conf_on, conf_page, conf_row;   /* SR-06: a request waits for the chord on the device; the page and row (-1 = a setting) that asked */
    char conf_token[32];
} sb_model;

void sbm_init(sb_model *m, sb_transport tr, sb_ui ui);
/* hello: checks the API version. 0 = connected. */
int sbm_connect(sb_model *m);
/* Loads page `p`: refreshes every row's value. */
void sbm_open_page(sb_model *m, int p);
int sbm_page_index(const char *id);   /* the index of the page with this schema id, -1 if none (the `@page` rows open one) */
const char *sbm_row_value(const sb_model *m, int row);
/* A / tap on a row: toggle, next choice, or run the action. */
void sbm_activate(sb_model *m, int row);
/* Poll an install until it finishes. Returns 1 when there is a final message to show. */
int sbm_poll_update(sb_model *m);
/* Left/right on a row: int +-step, choice prev/next, toggle. */
void sbm_adjust(sb_model *m, int row, int dir);
/* Choice lists, for a UI that shows them as a page of options (the DS and DSi applets). A bool row is the two choices On/Off; an int row has none.
 * sbm_choice_index is the current value's place (-1 = unknown); sbm_choose writes choice i and reloads the page. 1 = written. */
int sbm_choice_count(const sb_model *m, int row);
const char *sbm_choice_label(const sb_model *m, int row, int i);
int sbm_choice_index(sb_model *m, int row);
int sbm_choose(sb_model *m, int row, int i);
/* One store key by itself (settings.get) into out; 1 = read. Leaves the status line and failed flag as they were: a poll never shows an error. */
int sbm_get(sb_model *m, const char *key, char *out, size_t cap);
/* SR-06: the device holds some requests (the SSH password, SSH or adb turned on) until the person holds a chord on it. The request then
 * answers confirm_pending: the status line shows what to do, sbm_confirm_waiting is 1, and the UI calls sbm_poll_confirm every ~300 ms
 * (like sbm_poll_update). It returns 1 when the answer is in: done (the page reloads, the password is in sbm_detail) or "Not confirmed". */
int sbm_confirm_waiting(const sb_model *m);
int sbm_poll_confirm(sb_model *m);
const char *sbm_status(const sb_model *m);
const char *sbm_detail(const sb_model *m);
/* A row is changeable by the user (not INFO). */
int sbm_row_interactive(const sb_row *r);

#endif
