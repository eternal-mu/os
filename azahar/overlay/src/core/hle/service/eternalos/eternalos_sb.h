// ds-os: "eos:sb", the 3DS-side door to sysbridge. One request, one reply: the app hands over a sysbridge JSON line
// (docs/sysbridge-api.md) and gets the reply line back. The service does not look inside either.
#pragma once
#include <memory>
#include "core/hle/service/service.h"

namespace Core {
class System;
}

namespace Service::ETERNALOS {

/// Command 0x0001 Request:  in  [1]=request bytes, [2]=reply capacity, buffer(R, request), buffer(W, reply)
///                          out [1]=result, [2]=reply bytes (0 + error result when sysbridge is unreachable)
/// Command 0x0002 Version:  out [1]=result, [2]=transport version (1)
class ETERNALOS_SB final : public ServiceFramework<ETERNALOS_SB> {
public:
    explicit ETERNALOS_SB(Core::System& system);

private:
    void Request(Kernel::HLERequestContext& ctx);
    void Version(Kernel::HLERequestContext& ctx);

    Core::System& system;

    SERVICE_SERIALIZATION_SIMPLE
};

void InstallInterfaces(Core::System& system);

} // namespace Service::ETERNALOS

// eternalos: without the export key a savestate (hybrid sleep) dies with "unregistered class" on the first polymorphic save
BOOST_CLASS_EXPORT_KEY(Service::ETERNALOS::ETERNALOS_SB)
