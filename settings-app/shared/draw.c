#include <stdio.h>
#include <string.h>
#include "applet.h"
#include "palette.h"
typedef struct { Sprite rect; float advance; } Glyph;
#include "atlas_gen.h"

static Palette p;
static uint32_t abgr(uint32_t rgb) { return 0xff000000 | (rgb&255)<<16 | (rgb>>8&255)<<8 | rgb>>16; }   /* citro2d colours are 0xAABBGGRR */
static Palette palette(const Theme *t)
{
    return (Palette){abgr(t->bg),abgr(t->surface),abgr(t->surface2),abgr(t->ink),abgr(t->soft),abgr(t->dim),abgr(t->icon),
        abgr(t->violet),abgr(t->lilac),abgr(t->tab),abgr(t->tabink),abgr(t->onviolet)};
}
static const Glyph *glyph(int font, unsigned char c)
{
    return &glyphs[font][(c>=32 && c<=127 ? c : '?')-32];
}

static int width(int font, const char *s)
{
    float w = 0;
    while (*s) w += glyph(font,*s++)->advance;
    return (int)(w+.5f);
}

/* Variable text (versions, device names, profile keys) is bounded at the source box. */
static void line(int font, const char *s, int x, int cy, int max, uint32_t color, int align, int dynamic)
{
    char buf[256];
    int w = width(font,s);
    if (w>max) {
        if (!dynamic) overflow(s);
        int n = 0;
        float used = width(font,"...");
        while (s[n] && n<252 && (used+=glyph(font,s[n])->advance)<=max) n++;
        snprintf(buf,sizeof buf,"%.*s...",n,s);
        w = width(font,buf);
        s = buf;
    }
    float dx = x+(align==0 ? (max-w)/2 : align>0 ? max-w : 0);
    while (*s) {
        const Glyph *g = glyph(font,*s++);
        Sprite r = g->rect;
        blit(r,(Box){(int)(dx+.5f)-2,cy-r.h/2,r.w,r.h},color);
        dx += g->advance;
    }
}

#define center(f,s,x,y,w,c) line(f,s,x,y,w,c,0,0)
/* Wrapping is shared with the scroll controls. A negative centre only measures. */
static const char *paragraph(const char *s, int cy, int max, int rows, int dynamic, int list)
{
    char lines[6][96] = {{0}};
    int count = 0;
    while (*s && count<rows) {
        char *out = lines[count++];
        int i=0, space=-1;
        float w=0;
        while (s[i] && s[i]!='\n' && i<92) {
            if (s[i]==' ') space=i;
            w += glyph(BODY,s[i])->advance;
            if (w>max) { if (space>0) i=space; break; }
            i++;
        }
        memcpy(out,s,i);
        s += i;
        if (*s=='\n' || *s==' ') s++;
    }
    if (*s && !list) {
        if (!dynamic) overflow(s);
        strcat(lines[count-1],"...");
    }
    if (cy<0) return s;
    for (int i=0; i<count; i++)
        line(BODY,lines[i],(max>300?200:160)-max/2,list?86+22*i:cy+(2*i+1-count)*11,max,p.ink,list?-1:0,dynamic);
    return s;
}

const char *app_next_text(const char *text)
{
    return paragraph(text,-1,330,6,1,1);
}

static void box(Sprite mask, Box b, int pad, uint32_t color)
{
    b.x-=pad; b.y-=pad; b.w+=pad*2; b.h+=pad*2;
    int r = mask.w/2-1;
    int u = b.w<2*r ? b.w/2 : r, v = b.h<2*r ? b.h/2 : r;
    int sx[]={0,r,r+2,mask.w}, xs[]={0,u,b.w-u,b.w}, ys[]={0,v,b.h-v,b.h};
    for (int i=0; i<3; i++) for (int j=0; j<3; j++) {
        Box d = {b.x+xs[i],b.y+ys[j],xs[i+1]-xs[i],ys[j+1]-ys[j]};
        if (d.w && d.h)
            blit((Sprite){mask.x+sx[i],mask.y+sx[j],sx[i+1]-sx[i],sx[j+1]-sx[j]},d,color);
    }
}

static void solid(Box b, uint32_t c)
{
    blit((Sprite){card.x+14,card.y+14,1,1},b,c);
}

static const char *title[] = {"Updates","Overlay","Screen","Internal Resolution","Report a Problem","Developer","About","Crash Reports","Switch System","Connect over Wi-Fi","Classic Consoles"};
/* The atlas has one icon per page for the first seven; Crash Reports borrows the Report one and Switch System the About one (a new icon needs the Chromium atlas run). */
static int page_icon(int page) { return page==CRASHES ? REPORT : page==SWITCH ? ABOUT : page==CONNECT ? DEVELOPER : page==CLASSIC ? OVERLAY : page; }
static const char *description(const Applet *a, Item it)
{
    if (a->choice && a->page==RESOLUTION)
        return (const char *[]){"The highest resolution that keeps full speed on this device. Recommended.",
            "400x240, the original resolution. Fastest.","800x480. Sharper 3D for a small cost in speed.",
            "1200x720. Some games may slow down.","1600x960. For light games only."}[a->pending];
    if (a->choice && a->page==SCREEN && a->row<2)
        return (const char *[]){"The original shape, as large as fits. Bars at the sides.",
            "Stretch to fill the whole panel. The shape changes slightly.",
            "Both screens at the same size as on the original console. Sets both screens."}[a->pending];
    if (a->choice && a->page==OVERLAY && a->row==1) return "Choose the buttons that open the overlay.";
    if (a->choice && a->page==UPDATES && a->row==2) return "Download updates in the background while charging.";
    if (a->choice && a->page==UPDATES && a->row==1) return "Choose which releases this system receives.";
    return it.description;
}

static const char *value(const Applet *a, int row)
{
    const char *v = a->model.values[row];
    return !strcmp(v,"On") ? "ON" : !strcmp(v,"Off") ? "OFF" : v;
}

static void upper(const Applet *a, const char *clock, int battery, int signal)
{
    char text[160];
    blit(icons[signal?IC_SIGNAL:IC_SIGNAL+1],(Box){8,0,20,20},p.lilac);
    line(SMALL,clock,150,10,218,p.soft,1,1);
    blit(icons[IC_SIGNAL+2+(battery<=0?0:battery<=1?1:battery<=3?2:3)],(Box){374,0,20,20},p.lilac);
    if (a->page==HOME && !a->moved && !a->message) {
        Box b = {17,30,366,164};
        box(card,b,0,p.surface);
        blit(wash,b,0);
        blit(icons[IC_MARK],(Box){150,27,100,100},0);
        center(HERO,"Settings",17,140,366,p.ink);
        center(SMALL,"EternalOS",17,167,366,p.soft);
        snprintf(text,sizeof text,"Version %s",a->version);
        line(SMALL,text,18,223,364,p.soft,1,1);
        return;
    }
    int page = a->page==HOME ? a->home : a->page;
    Item it = app_item(a,a->page==HOME?a->home:a->row);
    const char *name = a->choice ? it.label : title[page];
    if (a->choice && a->page==OVERLAY && a->row==1) name="Overlay Hotkey";
    if (a->page==HOME && a->message) name="Settings";
    int w = width(TITLE,name);
    blit(icons[IC_HEAD+(a->page==HOME && a->message?IC_SETTINGS:page_icon(page))],(Box){186-w/2,28,20,20},p.icon);
    center(TITLE,name,30,38,368,p.ink);
    solid((Box){17,58,366,1},(p.ink&0xffffff)|0x19000000);
    box(card,(Box){17,64,366,161},0,p.surface);
    const char *d = description(a,it);
    int detail = a->long_message != NULL;
    if (detail) d=a->message;
    else if (a->page==ABOUT && a->row<2) {
        snprintf(text,sizeof text,"%s %s",a->row ? "Device:" : "EternalOS",a->model.values[a->row]);
        d=text;
    }
    else if (a->page==HOME && a->message) d=a->offline ? a->message : "Close Settings?";
    if (detail) paragraph(a->message,145,330,6,1,1);
    else if (a->page==ABOUT && !a->message) {
        blit(icons[IC_UPSTREAM],(Box){168,70,64,64},0);
        center(BODY,"Made by upstream",17,139,366,p.ink);
        center(SMALL,"eternal.mu",17,157,366,p.soft);
        paragraph(d,192,330,3,1,0);
    }
    else paragraph(d,a->choice?129:145,330,a->choice?4:6,d==text,0);
    if (a->choice) {
        const char *v=value(a,it.model_row);
        int len=width(VALUE,v);
        if (len>190) len=190;
        int start=200-(len+102)/2;
        center(SMALL,"Current setting:",start,176,102,p.soft);
        line(VALUE,v,start+102,176,190,p.icon,-1,1);
    }
}

/* The card behind the visible rows (a list page or a choice list), with a scroll bar in its right margin when there are more rows than the window. */
static void list_card(const Applet *a)
{
    int first, total, vis = app_window(a,&first,&total);
    if (!vis) return;
    Box top = app_box(a,first), bottom = app_box(a,first+vis-1);
    box(card,(Box){18,top.y-6,284,bottom.y+bottom.h-top.y+(a->choice ? 14 : 12)},0,p.surface);
    if (total <= vis) return;
    int track = bottom.y+bottom.h-top.y, thumb = track*vis/total;
    if (thumb < 14) thumb = 14;
    int at = (track-thumb)*a->scroll/(total-vis), x = top.x+top.w+(a->choice ? 4 : 6);
    solid((Box){x,top.y,4,track},(p.ink&0xffffff)|0x26000000);
    solid((Box){x,top.y+at,4,thumb},p.icon);
}

static void tab(int x, int w, const char *s, int ok)
{
    int y = w==320 ? 214 : 216;
    box(card,(Box){x,y,w,40},0,p.tab);
    if (w<320) solid((Box){ok?306:0,y,14,24},p.tab);
    int start=x+(w-width(UI,s)-22)/2;
    box(dot,(Box){start,220,16,16},0,p.lilac);
    box(dot,(Box){start,220,16,16},-1,p.tab);
    center(SMALL,ok?"A":"B",start,228,16,p.lilac);
    line(UI,s,start+22,228,w-60,p.tabInk,-1,0);
}

int app_row_fits(const Applet *a, int i, const char *v)
{
    return width(UI,app_item(a,i).label)+6+width(VALUE,v) <= APP_LIST_W-39-12;   /* left edge 39 (icon), right edge 12, label-value gap 6: as button() */
}

static void button(const Applet *a, int i)
{
    Box b=app_box(a,i);
    if (!b.h) return;   /* scrolled out of the list window */
    int y=b.y+b.h/2;
    int home=a->page==HOME, focus=i==(home?a->home:a->choice?a->pending:a->row);
    int primary=!home && !a->choice && b.h==58;
    int chosen=a->choice && focus;
    Sprite mask = b.h>30 ? card : pill;
    if (focus) {
        for (int k=10; k>4; k-=2) box(mask,b,k,(p.violet&0xffffff)|0x12000000);
        box(mask,b,4,p.violet);
        box(mask,b,2,p.bg);
    }
    box(mask,b,0,primary||chosen?p.violet:a->choice||(!home && b.h==APP_ROW_H && !app_disabled(a,i))?p.secondary:p.surface);   /* a disabled row sinks into the card */
    if (a->choice) {
        const char *s=app_option(a,i);
        if (!strcmp(s,"On")) s="ON";
        if (!strcmp(s,"Off")) s="OFF";
        line(app_count(a)>5?SMALL:OPTION,s,b.x,y,b.w,chosen?p.white:p.soft,0,a->page==OVERLAY);
        return;
    }
    Item it=app_item(a,i);
    if (home && !i) {
        solid((Box){4,0,312,14},p.surface);
        blit(icons[IC_ROW+page_icon(i)],(Box){117,y-9,18,18},p.icon);
        center(UI,it.label,26,y,294,p.ink);
    } else if (home) {
        blit(icons[page_icon(i)],(Box){b.x+10,y-11,22,22},p.icon);
        char label[48];
        strcpy(label,it.label);
        char *next=strchr(label,'\n');
        if (next) *next++=0;
        line(TILE,label,b.x+41,y-(next?8:0),96,p.ink,-1,0);
        if (next) line(TILE,next,b.x+41,y+9,96,p.ink,-1,0);
    } else if (primary) center(TITLE,it.label,b.x,y,b.w-2,p.white);
    else {
        int big=b.h==30;
        int disabled=app_disabled(a,i);
        const char *v=it.model_row>=0 ? value(a,it.model_row) : "";
        if (a->page==UPDATES && i==3) v="";
        if (big) blit(icons[IC_ROW+page_icon(a->page)],(Box){b.x+12,y-9,18,18},disabled?p.dim:p.icon);
        int left=b.x+(big?39:(b.w-width(UI,it.label))/2);
        int right=b.x+b.w-12;
        int space=right-left-width(UI,it.label)-6;
        if (*v && space<width(VALUE,v) && !big) left=b.x+12;
        line(UI,it.label,left,y,right-left,disabled?p.dim:p.ink,-1,0);
        int start=left+width(UI,it.label)+6;
        if (*v) line(VALUE,v,start,y,right-start,disabled?p.dim:p.icon,1,1);
    }
}

void app_draw(const Applet *a, const char *clock, int battery, int signal)
{
    p=palette(a->light ? &theme_light : &theme_dark);
    begin_screen(0,p.bg);
    upper(a,clock,battery,signal);
    begin_screen(1,p.bg);
    if (a->message) {
        box(card,(Box){16,36,288,140},0,p.surface);
        paragraph(a->long_message ? "Up / Down to scroll.\nPress OK to go back." : a->message,106,264,6,1,0);
    } else {
        int n=app_count(a);
        if (a->choice) {
            const char *s=app_item(a,a->row).label;
            if (a->page==OVERLAY && a->row==1) s="Open the overlay with";
            center(LABEL,s,0,n>2?24:30,320,p.ink);
        }
        list_card(a);
        for (int i=0; i<n; i++) button(a,i);
    }
    if (a->message || a->choice) {
        if (a->offline) tab(0,320,a->offline==APP_UNAVAILABLE ? "Close" : "Please wait",0);
        else {
            if (!a->message || a->confirm) tab(0,120,"Cancel",0);
            tab(200,120,"OK",1);
        }
    } else if (a->page==HOME) tab(0,320,"Close",0);
    else tab(0,120,"Back",0);
}
