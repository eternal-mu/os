// ds-os: "hb:ldr", the loader port the Homebrew Launcher (devkitPro hbmenu, loaders/rosalina.c) uses to start the next 3DSX.
// Same two commands as Luma3DS Rosalina's hb:ldr; the launcher then exits and we start the target (see hbldr_logic.h).
#pragma once
#include <memory>
#include <string>
#include "core/hle/service/service.h"
#include "core/hle/service/hbldr/hbldr_logic.h"

namespace Core {
class System;
}
namespace Kernel {
class Process;
}

namespace Service::HBLDR {

/// Command 0x0002 SetTarget: in  static buffer 0 = NUL-terminated SD path ("/3ds/x/x.3dsx");   out [1]=result
/// Command 0x0003 SetArgv:   in  static buffer 1 = argument block (libctru argv format);        out [1]=result
class HB_LDR final : public ServiceFramework<HB_LDR> {
public:
    explicit HB_LDR(Core::System& system);

private:
    void SetTarget(Kernel::HLERequestContext& ctx);
    void SetArgv(Kernel::HLERequestContext& ctx);

    Core::System& system;

    SERVICE_SERIALIZATION_SIMPLE
};

void InstallInterfaces(Core::System& system);

/// Kernel hooks (process.cpp, applet_manager.cpp): the 3DSX that was just loaded, a process that exited, the HOME button.
void OnLoaded(const std::string& host_path);
void OnProcessExit(u32 process_id);
/// The application is closing with no HOME Menu to go to (APT CloseApplication). True when hb:ldr takes over (chains, returns to the launcher, or a reset is
/// already pending): the caller must not shut the emulator down.
bool OnApplicationClose();
void OnHomeButton();
bool Chained();

} // namespace Service::HBLDR

BOOST_CLASS_EXPORT_KEY(Service::HBLDR::HB_LDR)
