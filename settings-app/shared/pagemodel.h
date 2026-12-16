/* ds-os settings app: the page model's data types. Portable C (no console SDK); a DS/DSi build includes this directory.
 * The page data itself (pages_gen.c) is generated from sysbridge/schema.py by tools/gen-pages.py. Do not edit it by hand. */
#ifndef ETERNALOS_PAGEMODEL_H
#define ETERNALOS_PAGEMODEL_H

#include <stddef.h>

typedef enum {
    SB_ROW_SETTING,  /* a store key: key, vtype, min/max, choices */
    SB_ROW_INFO,     /* read-only: shows `field` of the reply to `cmd` */
    SB_ROW_CHOICE,   /* command that sets `arg` from `choices`; current value read from read_cmd/read_field */
    SB_ROW_TOGGLE,   /* same, boolean */
    SB_ROW_ACTION    /* a command; optional confirm, prompt fields, a field of the reply to show */
} sb_row_kind;

typedef enum { SB_V_BOOL, SB_V_INT, SB_V_STR } sb_vtype;

#define SB_MAX_PROMPTS 2

typedef struct {
    sb_row_kind kind;
    const char *label;
    const char *key;          /* SETTING: store key */
    sb_vtype vtype;           /* SETTING */
    int min, max, step;       /* SETTING int */
    const char *const *choices; /* choice list (NULL = none); values are wire values */
    const char *const *choice_labels; /* parallel display labels (NULL = show the value) */
    int nchoices;
    int dyn_choices;          /* 1: the list comes from sysbridge at run time (profile.reserved_keys) */
    const char *cmd;          /* INFO/CHOICE/TOGGLE/ACTION: sysbridge command */
    const char *arg;          /* CHOICE/TOGGLE: request field that carries the value */
    const char *field;        /* INFO: reply field; ACTION: reply field to show ("show") */
    const char *read_cmd;     /* CHOICE/TOGGLE: where the current value is read */
    const char *read_field;
    int lazy;                 /* INFO: only filled by an action's reply */
    int confirm;              /* ACTION: ask "Are you sure?" */
    const char *prompts[SB_MAX_PROMPTS]; /* ACTION: text fields to ask for, in order; the last is secret if it is "password" */
    int nprompts;
    const char *val;          /* ACTION with `arg`: the value sent as that request field (mode.switch {mode: val}); NULL = none */
    const char *gate_a, *gate_b, *gate_val, *gate_text; /* SETTING: locked while store keys gate_a and gate_b both equal gate_val; the row then shows gate_text (NULL = never locked) */
} sb_row;

typedef struct {
    const char *id;
    const char *title;
    const sb_row *rows;
    int nrows;
    const char *open_cmd;      /* sent once when the page opens (not on a refresh): the report page's screenshots; NULL = none */
} sb_page;

extern const sb_page sb_pages[];
extern const int sb_npages;

#endif
