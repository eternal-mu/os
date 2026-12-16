/* The applets' self-test: no input needed. Walks every page of the DS/DSi table and, for each store key, picks a different value through the
 * UI (open the row, move, OK) exactly as the stylus or D-pad would, then checks the choice page shows it. The VM test (tests/ds-dsi-applets.sh)
 * then checks sysbridge's store from the outside. Rule: the last choice; a bool flips; the fast-forward key takes the second one (the last
 * is where the overlay hotkey just went). */
#include <string.h>

#include "ui.h"

static int pick(UI *u, int p, int row, int idx)
{
    int i;
    ui_goto(u, ui_item_for_page(p), row);
    ui_key(u, K_A, 0, 0);
    if (u->st[u->sp].row != row) return 0;
    for (i = 0; i < 20; i++) ui_key(u, K_UP, 0, 0);
    for (i = 0; i < idx; i++) ui_key(u, K_DOWN, 0, 0);
    ui_key(u, K_A, 0, 0);
    return u->sp == 1 && !u->modal.on;
}

int ui_selftest(UI *u)
{
    int p, r, bad = 0;
    for (p = 0; p < sb_npages; p++)
        for (r = 0; r < sb_pages[p].nrows; r++) {
            const sb_row *row = &sb_pages[p].rows[r];
            int n, idx, was;
            if (row->kind != SB_ROW_SETTING) continue;
            ui_goto(u, ui_item_for_page(p), r);
            n = sbm_choice_count(&u->model, r);
            was = sbm_choice_index(&u->model, r);
            if (n < 2) continue;
            idx = row->vtype == SB_V_BOOL ? (was == 0 ? 1 : 0) : n - 1;
            if (row->key && strcmp(row->key, "ff.key") == 0) idx = 1;
            if (idx == was) idx = idx ? idx - 1 : 1;
            if (!pick(u, p, r, idx)) { bad++; continue; }
            ui_goto(u, ui_item_for_page(p), r);
            if (sbm_choice_index(&u->model, r) != idx) bad++;
            if (row->key && strcmp(row->key, "overlay.enabled") == 0 && idx == 1) pick(u, p, r, 0); /* the hotkey row is dim while it is off */
        }
    return bad;
}
