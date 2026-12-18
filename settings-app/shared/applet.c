/* Portable navigation. Touch and keys share the same layout, transitions and audio sink. */
#include <stdio.h>
#include <string.h>
#include "applet.h"

/* The home tiles, page menus and their descriptions are generated from the schema (tools/gen-pages.py). */
#include "applet_text_gen.h"

/* The Switch System page lists every home but the running one, in schema order, and leaves out a home homes.status does not list (the device lacks it): position i is schema row switch_row(a, i). */
static int switch_row(const Applet *a, int i)
{
    const sb_page *p = &sb_pages[SWITCH];
    for (int r=0; r<p->nrows; r++) {
        if (a->model.home_hide[r]) continue;
        if (a->model.home_cur[0] && p->rows[r].val && !strcmp(p->rows[r].val,a->model.home_cur)) continue;
        if (!i--) return r;
    }
    return 0;
}

static int switch_off(const Applet *a, int i) { return !a->model.home_on[switch_row(a,i)]; }

static const char *switch_help(int on) { return switch_help_text[on]; }

Item app_item(const Applet *a, int i)
{
    if (a->page == HOME) return home[i];
    if (a->page == SWITCH) {
        int r = switch_row(a,i);
        return (Item){sb_pages[SWITCH].rows[r].label,switch_help(!switch_off(a,i)),r};
    }
    if (a->page == UPDATES && i == 0 && a->install)
        return install_item;
    Item item = menus[a->page][i];
    return item;
}

int app_disabled(const Applet *a, int i)
{
    if (a->page == SWITCH) return switch_off(a,i);
    if (a->page == CLASSIC) return i == 1 && !strcmp(a->model.values[0],"Fill");   /* Integer scale belongs to Fit */
    return i == 1 && a->page == OVERLAY && strcmp(a->model.values[0],"On");
}

static const sb_row *current(const Applet *a)
{
    return &sb_pages[a->page].rows[app_item(a,a->row).model_row];
}

int app_count(const Applet *a)
{
    if (a->page == HOME) return CRASHES;   /* the home tiles: Crash Reports, Saves and Switch System are reached from About, not from a tile */
    if (a->page == SWITCH) {
        int n = 0;
        for (int r=0; r<sb_pages[SWITCH].nrows; r++)
            if (!a->model.home_hide[r] && (!a->model.home_cur[0] || !sb_pages[SWITCH].rows[r].val || strcmp(sb_pages[SWITCH].rows[r].val,a->model.home_cur))) n++;
        return n;
    }
    if (!a->choice) return (int[]){7,10,4,1,4,10,10,8,0,5,7}[a->page];   /* Developer 10 rows (the last is the Connect link), Connect 5 */
    const sb_row *r = current(a);
    return r->dyn_choices ? a->model.ndyn : r->nchoices ? r->nchoices : 2;
}

const char *app_option(const Applet *a, int i)
{
    const sb_row *r = current(a);
    if (r->dyn_choices) return a->model.dyn_choices[i];
    if (r->nchoices) return r->choice_labels[i];
    return i ? "Off" : "On";
}

static int selected(const Applet *a)
{
    const char *v = a->model.values[app_item(a,a->row).model_row];
    for (int i=0; i<app_count(a); i++) if (!strcmp(v,app_option(a,i))) return i;
    return 0;
}

static int hero_page(const Applet *a) { return a->page == UPDATES || a->page == REPORT; }   /* item 0 is a pinned hero button, the rest scroll under it */

Box app_box(const Applet *a, int i)
{
    if (a->page == HOME) {
        if (!i) return (Box){APP_FOCUS_PAD,APP_FOCUS_PAD,320-2*APP_FOCUS_PAD,28};
        return (Box){16+(i-1)%2*148,40+(i-1)/2*56,140,50};
    }
    if (a->choice) {   /* up to 5 options show; more scroll with the focus */
        int n = app_count(a), vis = n>APP_LIST_ROWS ? APP_LIST_ROWS : n, pos = i-a->scroll;
        if (pos < 0 || pos >= vis) return (Box){0,0,0,0};
        int h = vis>4 ? 27 : vis>2 ? 30 : 31;
        return (Box){27,(vis>2 ? 40 : 46)+pos*(h+APP_FOCUS_PAD),264,h};
    }
    int f0 = hero_page(a);
    if (i < f0) return (Box){21,APP_HERO_Y,278,APP_HERO_H};
    int vis = f0 ? APP_HERO_LIST_ROWS : APP_LIST_ROWS, n = app_count(a)-f0, pos = i-f0-a->scroll;
    if (pos < 0 || pos >= vis) return (Box){0,0,0,0};   /* scrolled out: no box, so touch cannot hit it and draw skips it */
    int top = f0 ? APP_HERO_LIST_TOP : APP_LIST_TOP+(APP_LIST_ROWS-(n<vis ? n : vis))*APP_ROW_PITCH/2;   /* a short list is centred in the window */
    return (Box){APP_LIST_X,top+pos*APP_ROW_PITCH,APP_LIST_W,APP_ROW_H};
}

int app_window(const Applet *a, int *first, int *total)
{
    if (a->page == HOME) return 0;
    int f0 = a->choice ? 0 : hero_page(a), n = app_count(a)-f0, vis = f0 ? APP_HERO_LIST_ROWS : APP_LIST_ROWS;
    if (first) *first = f0+a->scroll;   /* an item index, the hero row counted */
    if (total) *total = n;
    return n < vis ? n : vis;
}

/* Keeps the focused row inside the window by the least scrolling; a page change starts at the top. */
static void reveal(Applet *a)
{
    int key = a->page*2+(a->choice != 0);   /* a page change or opening/closing a choice list starts at the top */
    if (a->scroll_page != key) { a->scroll_page = key; a->scroll = 0; }
    if (a->page == HOME) return;
    int f0 = a->choice ? 0 : hero_page(a), vis = f0 ? APP_HERO_LIST_ROWS : APP_LIST_ROWS, n = app_count(a)-f0, j = (a->choice ? a->pending : a->row)-f0;
    if (j >= 0 && j < a->scroll) a->scroll = j;
    if (j >= a->scroll+vis) a->scroll = j-vis+1;
    if (a->scroll > n-vis) a->scroll = n > vis ? n-vis : 0;
}

static void message(Applet *a, const char *text, int confirm, Cue sound)
{
    a->message = text;
    a->long_message = strlen(text)>80 ? text : NULL;
    a->confirm = confirm;
    a->play(sound);
}

void app_start(Applet *a, sb_transport tr, sb_ui ui, void (*play)(Cue))
{
    memset(a,0,sizeof *a);
    a->page = HOME;
    a->play = play;
    sbm_init(&a->model,tr,ui);
    if (sbm_connect(&a->model)) {
        message(a,a->model.status,0,ERROR_CUE);
        return;
    }
    sbm_open_page(&a->model,SCREEN);
    a->light = !strcmp(a->model.values[3],"Light");
    sbm_open_page(&a->model,ABOUT);
    strcpy(a->version,a->model.values[0]);
    play(OPEN);
}

void app_connecting(Applet *a, void (*play)(Cue))
{
    memset(a,0,sizeof *a);
    a->page = HOME;
    a->play = play;
    a->offline = APP_CONNECTING;
    a->message = "Connecting to the\nsettings service...";
}

int app_poll_service(Applet *a, int state, unsigned elapsed_ms, sb_transport tr, sb_ui ui)
{
    if (a->offline != APP_CONNECTING) return a->offline == APP_ONLINE;
    if (state == 1) {
        void (*play)(Cue) = a->play;
        app_start(a,tr,ui,play);
        if (a->model.connected) return 1;
        state = 2; /* the service is there but would not talk: the same page */
    }
    if (state == 2 || elapsed_ms >= APP_SERVICE_WAIT_MS) {
        a->offline = APP_UNAVAILABLE;
        a->message = "Settings service not\navailable.\nPress B or HOME to close.";
        a->play(ERROR_CUE);
    }
    return 0;
}

static void open_choice(Applet *a)
{
    a->choice = 1;
    if (!app_count(a)) {
        a->choice = 0;
        message(a,current(a)->gate_text ? current(a)->gate_text : "No hotkeys available.",0,ERROR_CUE);
        return;
    }
    a->pending = selected(a);
    a->play(OPEN);
}

static void save(Applet *a)
{
    int row = app_item(a,a->row).model_row;
    int delta = a->pending - selected(a);
    int toggle = !current(a)->nchoices && !current(a)->dyn_choices;
    if (delta) {
        sbm_adjust(&a->model,row,delta);
        if (*a->model.status) {
            message(a,a->model.status,0,a->model.failed ? ERROR_CUE : OK);   /* a held request (SR-06) shows what to hold, not an error */
            return;
        }
    }
    if (a->page == SCREEN) a->light = !strcmp(a->model.values[3],"Light");
    a->play(toggle && delta ? (a->pending ? OFF : ON) : OK);
    a->choice = 0;
    if (a->page == RESOLUTION) a->page = HOME;
}

static void activate(Applet *a, int confirmed)
{
    sb_model *m = &a->model;
    if (a->page == HOME) {
        if (confirmed) { a->quit = 1; a->play(OK); return; }
        a->page = a->home;
        a->row = 0;
        a->moved = 1;
        sbm_open_page(m,a->page);
        if (*m->status) {
            if (a->page != UPDATES) a->page = HOME;
            message(a,m->status,0,ERROR_CUE);
        } else if (a->page == RESOLUTION) open_choice(a);
        else a->play(OPEN);
        return;
    }
    if (a->choice) { save(a); return; }
    if (app_disabled(a,a->row)) {
        message(a,a->page == SWITCH ? "Add its files in Connect\nto use this system." : a->page == CLASSIC ? "Choose Fit to use integer scaling." : "Enable the overlay first.",0,ERROR_CUE);
        return;
    }
    int row = app_item(a,a->row).model_row;
    if (row < 0) {
        message(a,*a->path ? a->path : "No report collected yet.",0,OK);
        return;
    }
    const sb_row *r = current(a);
    if (r->cmd && !strcmp(r->cmd,"@page")) {   /* About > Crash Reports: a page that is not a home tile; B returns to About */
        a->page = sbm_page_index(r->arg); a->row = 0; a->moved = 1;
        sbm_open_page(m,a->page);
        if (*m->status) { a->page = r->arg && !strcmp(r->arg,"connect") ? DEVELOPER : r->arg && !strcmp(r->arg,"classic") ? OVERLAY : ABOUT; message(a,m->status,0,ERROR_CUE); } else a->play(OPEN);
        return;
    }
    if (r->kind == SB_ROW_SETTING && r->vtype == SB_V_INT) {
        app_slider(m,row,1,a->play);
        return;
    }
    if (r->kind == SB_ROW_SETTING || r->kind == SB_ROW_CHOICE || r->kind == SB_ROW_TOGGLE) {
        open_choice(a);
        return;
    }
    if (r->kind == SB_ROW_INFO) {
        const char *value = m->values[row];
        if (!strcmp(value,"-")) {
            if (r->lazy) value = "Check for updates first.";
            else if (!strcmp(r->cmd,"hbmenu.status")) value = "Launcher unavailable. Check your setup in EternalOS Connect.";
        }
        message(a,value,0,OK);
        return;
    }
    if (!confirmed) {
        const char *prompt = NULL;
        if ((a->page == DEVELOPER || a->page == CONNECT) && r->confirm) prompt = "Make a new password?\nThe old one stops working.";
        if (a->page == OVERLAY && r->confirm) prompt = "Sign out of RetroAchievements?\nYou can sign in again later.";
        if (a->page == ABOUT && r->confirm) prompt = !strcmp(r->cmd,"saves.restore") ? "Restore a backup?\nYour current saves are kept\nin a backup first." :
            "Import saves from the card?\nYour current saves are kept\nin a backup first.";
        if (a->page == CRASHES && r->confirm) {
            if (!strcmp(r->cmd,"crashes.send_all")) prompt = "Send all waiting crash reports to the developers?";
            else if (!strcmp(r->cmd,"crashes.delete_all")) prompt = "Delete all waiting crash reports?\nThis cannot be undone.";
            else prompt = "Delete this crash report?\nThis cannot be undone.";
        }
        if (a->page == SWITCH) {   /* a running game is closed by the switch: say so before it happens */
            static char ask[96];
            snprintf(ask,sizeof ask,"Switch to %s?\nSave your game first.\nOpen games will close.",r->label);
            prompt = ask;
        }
        if (a->page == UPDATES) {
            if (r->confirm) prompt = "Roll back to the previous version?";
            else if (!strcmp(r->cmd,"update.start")) prompt = "Install the update and restart?\nKeep power connected.";
            else if (!strcmp(r->cmd,"ota.check")) prompt = "Connect to the Internet and\ncheck for an update?";
        }
        if (prompt) { message(a,prompt,1,OPEN); return; }
    }
    m->detail[0] = 0;
    sbm_activate(m,row);
    if (!strcmp(m->status,"Canceled")) { a->play(BACK); return; }
    if (a->page == SWITCH) {   /* mode.switch: the session stops this app along with the system */
        static char going[64];
        if (m->failed) { message(a,"Could not switch.\nAdd its files in Connect,\nor try again in a moment.",0,ERROR_CUE); return; }
        snprintf(going,sizeof going,"Switching to %s...",r->label);
        a->quit = 1;
        message(a,going,0,OK);
        return;
    }
    if (m->failed) {
        message(a,m->status,0,ERROR_CUE);
        return;
    }
    if (a->page == UPDATES) a->install = m->update_available;
    message(a,*m->detail ? m->detail : m->status,0,OK);
}

void app_slider(sb_model *m, int row, int dir, void (*play)(Cue))
{
    char before[64];
    strcpy(before,sbm_row_value(m,row));
    sbm_adjust(m,row,dir);
    play(*m->status || !strcmp(before,sbm_row_value(m,row)) ? ERROR_CUE : TICK);
}

static void input(Applet *a, Input key, int x, int y)
{
    if (a->offline) {
        if (key == CANCEL || key == ACCEPT || (key == TOUCH && y >= 216)) { a->quit = 1; a->play(BACK); }
        return;
    }
    int *cursor = a->page == HOME ? &a->home : a->choice ? &a->pending : &a->row;
    int n = app_count(a), total = 0;
    if (key == TOUCH) {
        if (y>=216 && x<120 && (!a->message || a->confirm)) key = CANCEL;
        else if (y>=216 && x>=200 && (a->message || a->choice)) key = ACCEPT;
        else if (y>=APP_CONTENT_BOTTOM && !a->message && a->page==HOME) key = CANCEL;
        else if (a->message) return;
        else if (a->page != HOME && x >= (a->choice ? 296 : 292) && y < 212 && app_window(a,NULL,&total) < total) key = y < 106 ? UP : DOWN;   /* the scroll gutter */
        else {
            for (int i=0; i<n; i++) {
                Box b = app_box(a,i);
                if (x<b.x || x>=b.x+b.w || y<b.y || y>=b.y+b.h) continue;
                *cursor = i;
                if (a->choice) { a->play(MOVE); return; }
                key = ACCEPT;
                break;
            }
            if (key == TOUCH) return;
        }
    }
    if (a->message) {
        if (a->long_message && (key==UP || key==DOWN)) {
            const char *next = a->long_message;
            if (key==DOWN) next = app_next_text(a->message);
            else if (next!=a->message) {
                while (app_next_text(next)<a->message) next = app_next_text(next);
            }
            if (!*next || next==a->message) a->play(ERROR_CUE);
            else { a->message=next; a->play(MOVE); }
            return;
        }
        if (key != CANCEL && key != ACCEPT) return;
        int run = a->confirm && key == ACCEPT;
        a->message = a->long_message = NULL;
        a->confirm = 0;
        if (a->page == DEVELOPER || a->page == CONNECT) memset(a->model.detail,0,sizeof a->model.detail);  /* a shown password does not linger */
        if (run) activate(a,1);
        else a->play(key == CANCEL ? BACK : OK);
        return;
    }
    if (key == ACCEPT) { activate(a,0); return; }
    if (key == CANCEL) {
        if (a->page == HOME) { message(a,"Close Settings and return\nto the HOME Menu?",1,BACK); return; }
        if (!a->choice || a->page == RESOLUTION) a->page = !a->choice && (a->page == CRASHES || a->page == SWITCH) ? ABOUT : !a->choice && a->page == CONNECT ? DEVELOPER : !a->choice && a->page == CLASSIC ? OVERLAY : HOME;
        a->choice = 0;
        a->play(BACK);
        return;
    }
    int i = *cursor;
    if (a->page == HOME) {
        if (key == DOWN) i = i ? i+2 : 1;
        else if (key == UP) i = i<=2 ? 0 : i-2;
        else if (i) i += i%2 ? 1 : -1;
    } else if ((key == LEFT || key == RIGHT) && !a->choice) {
        if (app_item(a,i).model_row < 0 || current(a)->kind != SB_ROW_SETTING ||
            current(a)->vtype != SB_V_INT) { a->play(ERROR_CUE); return; }
        app_slider(&a->model,app_item(a,i).model_row,key == LEFT ? -1 : 1,a->play);
        return;
    } else i += (key == DOWN || key == RIGHT) ? 1 : -1;
    if (i<0 || i>=n || i==*cursor) { a->play(ERROR_CUE); return; }
    *cursor = i;
    a->moved = 1;
    a->play(MOVE);
}

void app_input(Applet *a, Input key, int x, int y)
{
    input(a,key,x,y);
    reveal(a);
}

int app_tick(Applet *a, unsigned now_ms)
{
    char v[16];
    if (a->offline == APP_ONLINE && a->model.connected && a->model.conf_on) {   /* waiting for the chord on the device */
        if (now_ms-a->conf_at < APP_CONFIRM_POLL_MS) return 0;
        a->conf_at = now_ms;
        if (!sbm_poll_confirm(&a->model)) return 0;
        a->choice = 0;
        if (a->model.failed) message(a,a->model.status,0,ERROR_CUE);
        else if (*a->model.detail) message(a,a->model.detail,0,OK);
        else if (*a->model.status) message(a,a->model.status,0,OK);
        else { a->message = a->long_message = NULL; a->confirm = 0; a->play(OK); }
        return 1;
    }
    if (a->offline != APP_ONLINE || !a->model.connected || now_ms-a->theme_at < APP_THEME_POLL_MS) return 0;
    a->theme_at = now_ms;
    if (sbm_poll_update(&a->model)) {
        message(a,a->model.status,0,a->model.failed ? ERROR_CUE : OK);
        return 1;
    }
    if (!sbm_get(&a->model,"ui.appearance",v,sizeof v)) return 0;
    int light = !strcmp(v,"light");
    if (light == a->light) return 0;
    a->light = light;
    return 1;
}
