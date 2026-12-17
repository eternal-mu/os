// Render the real first-boot widgets without a display, sysbridge or input devices.
#define main firstboot_main
#include "../firstboot/src/app.cpp"
#undef main

struct Showcase : Backend {
    Files files() override { return {}; }
    bool installed() override { return false; }
    bool startInstall() override { return true; }
    InstallState install() override { return {true, 60, "Setting up system files", "running", ""}; }
    void powerOff() override {}
};

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    Showcase be;
    Wizard wizard(be, Mode::Install);
    wizard.tick();
    for (bool dark : {true, false}) {
        Screen screen(wizard, Screen::Both, dark);
        screen.resize(800, 960);
        if (!screen.grab().save(dark ? "dark.png" : "light.png")) return 1;
    }
}
