// Host-built unit tests for hb:ldr's pure logic (hbldr_logic.h): path mapping and the chain / return-to-launcher state machine.
#include <cstdio>
#include "hbldr_logic.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using namespace HbLdr;

static void test_paths() {
    std::string o;
    CHECK(MapSdmc("/sd/", "/3ds/app/app.3dsx", o) && o == "/sd/3ds/app/app.3dsx");
    CHECK(MapSdmc("/sd", "/3ds/app/app.3dsx", o) && o == "/sd/3ds/app/app.3dsx");        // no trailing slash on the root
    CHECK(MapSdmc("/sd/", "sdmc:/3ds/a.3dsx", o) && o == "/sd/3ds/a.3dsx");              // hbmenu strips it, a direct caller may not
    CHECK(MapSdmc("/sd/", "/boot.3dsx", o) && o == "/sd/boot.3dsx");
    CHECK(!MapSdmc("/sd/", "/3ds/../../etc/passwd", o));                                 // never out of the card
    CHECK(!MapSdmc("/sd/", "/3ds/./a.3dsx/..", o));
    CHECK(!MapSdmc("/sd/", "", o));
    CHECK(!MapSdmc("/sd/", "/", o));
    CHECK(!MapSdmc("/sd/", "relative.3dsx", o));                                         // must be rooted
    CHECK(!MapSdmc("/sd/", "/3ds/a.nds", o));                                            // only 3DSX
    CHECK(!MapSdmc("", "/3ds/a.3dsx", o));
    CHECK(MapSdmc("/sd/", "/3ds/A.3DSX", o));                                            // case-insensitive extension
    CHECK(!MapSdmc("/sd/", std::string("/3ds/a\0b.3dsx", 13), o));                      // embedded NUL
    CHECK(!MapSdmc("/sd/", "/3ds//a.3dsx", o) || o == "/sd/3ds/a.3dsx");                 // double slash: refused or normalised, never traversal
}

static void test_state() {
    State s;
    CHECK(s.OnExit(1).kind == Action::None);                                         // nothing armed: nothing happens
    s.SetLauncher("/sd/boot.3dsx");
    CHECK(s.OnExit(1).kind == Action::None);                                         // the launcher exiting on its own (START): stay
    CHECK(s.SetTarget(7, "/sd/3ds/a/a.3dsx"));
    CHECK(s.OnExit(8).kind == Action::None);                                         // some other process exits: ignore
    auto a = s.OnExit(7);
    CHECK(a.kind == Action::Chain && a.path == "/sd/3ds/a/a.3dsx");                      // the caller exits: start the target
    CHECK(s.Chained());
    CHECK(s.OnExit(9).kind == Action::None);                                         // still settling (the reset has not loaded anything yet): ignore
    s.NoteLoaded("/sd/3ds/a/a.3dsx");                                                // the loader started the target
    CHECK(s.OnExit(9).kind == Action::ReturnToLauncher);                             // the chained app exits: back to the launcher
    CHECK(!s.Chained());
    s.NoteLoaded("/sd/boot.3dsx");
    CHECK(s.OnExit(10).kind == Action::None);                                        // the launcher again: stay
}

static void test_edges() {
    State s;
    State t; t.SetLauncher("/sd/boot.3dsx");
    CHECK(t.OnHome().kind == Action::None);                                              // HOME in the launcher itself: nothing
    CHECK(t.SetTarget(7, "/sd/x.3dsx")); t.OnExit(7);
    CHECK(t.OnHome().kind == Action::None);                                              // HOME while the chain is still loading: ignored
    t.NoteLoaded("/sd/x.3dsx");
    CHECK(t.OnHome().kind == Action::ReturnToLauncher && !t.Chained());                  // HOME in a chained app: back to the launcher
    t.NoteLoaded("/sd/boot.3dsx");
    CHECK(t.OnHome().kind == Action::None);
    // a chained app that itself chains again keeps the same launcher
    State u; u.SetLauncher("/sd/boot.3dsx"); u.SetTarget(1, "/sd/a.3dsx"); u.OnExit(1); u.NoteLoaded("/sd/a.3dsx");
    CHECK(u.SetTarget(2, "/sd/b.3dsx")); auto a = u.OnExit(2); CHECK(a.kind == Action::Chain && a.path == "/sd/b.3dsx"); u.NoteLoaded("/sd/b.3dsx");
    CHECK(u.OnExit(3).kind == Action::ReturnToLauncher && u.Launcher() == "/sd/boot.3dsx");
    // no launcher known (a title started it directly): a chained app's exit has nowhere to return to
    State v; v.SetTarget(1, "/sd/a.3dsx"); v.OnExit(1); v.NoteLoaded("/x/a.cia"); CHECK(v.OnExit(2).kind == Action::None);
    // the first loaded 3DSX becomes the launcher, a later one does not replace it
    State w; w.NoteLoaded("/sd/boot.3dsx"); w.NoteLoaded("/sd/3ds/a.3dsx"); CHECK(w.Launcher() == "/sd/boot.3dsx");
    State x; x.NoteLoaded("/x/game.cia"); CHECK(x.Launcher().empty());                  // only a 3DSX can be the launcher
}

// The application closing (APT CloseApplication: what libctru's aptExit ends in; with no HOME Menu Azahar would shut down) is the same event as the
// process exiting, from whichever process: it must chain or return exactly once.
static void test_close() {
    State s; s.NoteLoaded("/sd/boot.3dsx");
    CHECK(s.OnClose().kind == Action::None);                                         // the launcher closing on its own: the caller shuts down
    CHECK(s.SetTarget(7, "/sd/a.3dsx"));
    auto a = s.OnClose();
    CHECK(a.kind == Action::Chain && a.path == "/sd/a.3dsx");                            // closing with a target armed: chain (any pid)
    CHECK(s.OnClose().kind == Action::Pending && s.OnExit(7).kind == Action::None);  // the same exit seen again (process exit after close): once only, and no shutdown meanwhile
    s.NoteLoaded("/sd/a.3dsx");
    CHECK(s.OnClose().kind == Action::ReturnToLauncher);                             // the chained app closes: back to the launcher
    CHECK(s.OnExit(9).kind == Action::None);                                         // and its process exit right after does not bounce again
    s.NoteLoaded("/sd/boot.3dsx");
    CHECK(s.OnClose().kind == Action::None);                                         // the launcher again: closing is a real close
}

int main() {
    test_paths(); test_state(); test_edges(); test_close();
    std::printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}
