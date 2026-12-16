// ds-os: hb:ldr's pure logic (no Azahar types, host-testable: tests/azahar/hbldr_test.cpp). The Homebrew Launcher (hbmenu) asks the loader port
// `hb:ldr` to start the next 3DSX (SetTarget, SetArgv) and then exits. We start that file when the caller's process exits, bring the launcher
// back when the chained app exits (or HOME is pressed inside it), and never leave the SD card.
#pragma once
#include <cctype>
#include <string>

namespace HbLdr {

/// "/3ds/x/x.3dsx" (SD-root relative, as hbmenu sends it) or "sdmc:/3ds/x.3dsx" -> `<sd_root>/3ds/x/x.3dsx`. False for anything that is not a
/// rooted .3dsx path inside the card: "..", ".", empty parts, NULs, other extensions, no root.
inline bool MapSdmc(std::string sd_root, std::string path, std::string& out) {
    if (sd_root.empty() || path.find('\0') != std::string::npos || sd_root.find('\0') != std::string::npos) return false;
    if (path.rfind("sdmc:", 0) == 0) path.erase(0, 5);
    if (path.size() < 2 || path[0] != '/') return false;
    while (sd_root.size() > 1 && sd_root.back() == '/') sd_root.pop_back();
    size_t i = 1;
    while (i <= path.size()) {
        size_t j = path.find('/', i);
        if (j == std::string::npos) j = path.size();
        const std::string part = path.substr(i, j - i);
        if (part.empty() || part == "." || part == "..") return false;
        i = j + 1;
    }
    if (path.size() < 6) return false;
    std::string ext = path.substr(path.size() - 5);
    for (auto& c : ext) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    if (ext != ".3dsx") return false;
    out = sd_root + path;
    return true;
}

struct Action {
    enum Kind { None, Chain, ReturnToLauncher, Pending } kind = None;
    // Pending (OnClose only): a reset is already on its way, the caller must neither shut down nor act again.
    std::string path;  ///< Chain: the host path of the 3DSX to start. ReturnToLauncher: the launcher's.
};

class State {
public:
    /// A 3DSX was loaded (the emulator's boot file or a chained target): the first one is the launcher.
    void NoteLoaded(const std::string& host_path) {
        settling_ = false;  // whatever the last action asked for is running now
        if (!launcher_.empty() || host_path.size() < 5) return;
        std::string ext = host_path.substr(host_path.size() - 5);
        for (auto& c : ext) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        if (ext == ".3dsx") launcher_ = host_path;
    }
    void SetLauncher(const std::string& host_path) { launcher_ = host_path; }
    const std::string& Launcher() const { return launcher_; }
    bool Chained() const { return chained_; }

    /// `pid` asked for `host_path` (already mapped) to run once it exits.
    bool SetTarget(unsigned pid, const std::string& host_path) {
        if (host_path.empty()) return false;
        armed_ = true, armed_pid_ = pid, target_ = host_path;
        return true;
    }

    /// A process exited. An action is emitted once: until the next load (the reset it asked for) further exits and HOME presses are ignored,
    /// so an app's close and its process exit, which both arrive, cannot chain and then bounce back.
    Action OnExit(unsigned pid) {
        if (settling_) return {};
        if (armed_) return pid == armed_pid_ ? Chain() : Action{};
        return Return();
    }

    /// The application is closing (APT CloseApplication, which libctru's aptExit ends in; without a HOME Menu Azahar would shut down here).
    /// Any process: there is only one application. A none result means the caller proceeds with its shutdown.
    Action OnClose() {
        if (settling_) return {Action::Pending, ""};
        return armed_ ? Chain() : Return();
    }

    /// HOME pressed with no HOME Menu: inside a chained app it means "back to the launcher".
    Action OnHome() { return armed_ || settling_ ? Action{} : Return(); }

private:
    Action Chain() {
        armed_ = false, chained_ = true, settling_ = true;
        return {Action::Chain, target_};
    }
    Action Return() {
        if (!chained_) return {};
        chained_ = false;
        if (launcher_.empty()) return {};
        settling_ = true;
        return {Action::ReturnToLauncher, launcher_};
    }
    std::string launcher_, target_;
    bool armed_ = false, chained_ = false, settling_ = false;
    unsigned armed_pid_ = 0;
};

} // namespace HbLdr
