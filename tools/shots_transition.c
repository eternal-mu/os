// The compositor's hinge cycle in stage/splash/transition.c, without Wayland.
#include "../stage/splash/motion.h"
int main(int argc, char **argv) {
    struct panel p = {0};
    if (argc != 3 || load_panels("panel.conf", &p) != 1) return 1;
    int fps = atoi(argv[1]), frames = atoi(argv[2]);
    uint32_t *pixels = malloc(p.width * p.height * 4);
    for (int f = 0; f < frames; f++) {
        int phase = (1000 * f / fps) % 3400;
        draw(&p, pixels, phase < 2200 ? phase : 3400 - phase);
        fwrite(pixels, 4, p.width * p.height, stdout);
    }
    return ferror(stdout);
}
