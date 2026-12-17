/* Exercise the integer control without adding an overlay-only slider to the HOME app. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "applet.h"
#include "sbproto.h"

static const sb_row slider = {
    .kind=SB_ROW_SETTING, .key="display.brightness", .vtype=SB_V_INT, .min=1, .max=100, .step=1
};
const sb_page sb_pages[] = {
    [SCREEN] = {"screen","Screen",&slider,1,NULL}
};
const int sb_npages = SCREEN+1;
const char *app_next_text(const char *s) { (void)s; assert(0); return NULL; }
static int level=99, calls;
static Cue heard;
static void record(Cue c) { calls++; heard=c; }
static int transport(void *ctx, const char *req, size_t n, char *reply, size_t cap)
{
    (void)ctx; (void)n;
    char v[12];
    if (sb_field(req,"value",v,sizeof v)) sscanf(v,"%d",&level);
    snprintf(reply,cap,"{\"ok\":true,\"result\":{\"values\":{\"display.brightness\":%d}}}",level);
    return 0;
}
int main(void)
{
    static Applet a;
    a.page=SCREEN;
    a.play=record;
    sbm_init(&a.model,(sb_transport){transport,NULL},(sb_ui){0});
    sbm_open_page(&a.model,SCREEN);
    app_input(&a,RIGHT,0,0);
    assert(calls==1 && heard==TICK && level==100);
    app_input(&a,RIGHT,0,0);
    assert(calls==2 && heard==ERROR_CUE && level==100);
    app_input(&a,LEFT,0,0);
    assert(calls==3 && heard==TICK && level==99);
    app_input(&a,ACCEPT,0,0);
    assert(calls==4 && heard==TICK && level==100);
    puts("4 slider checks, 0 failed");
}
