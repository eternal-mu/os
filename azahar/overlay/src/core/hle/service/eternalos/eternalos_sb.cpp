// ds-os: eos:sb HLE service (see eternalos_sb.h) plus the 250 ms tick that applies live display settings.
#include "core/hle/service/eternalos/eternalos_sb.h"

#include <string>
#include <vector>
#include "common/archives.h"
#include "common/logging/log.h"
#include "core/core.h"
#include "core/core_timing.h"
#include "core/eternalos/display.h"
#include "core/eternalos/sb_client.h"
#include "core/eternalos/sb_guest.h"
#include "core/hle/ipc_helpers.h"
#include "core/hle/kernel/hle_ipc.h"
#include "core/hle/kernel/process.h"
#include "core/hle/kernel/thread.h"
#include "core/hle/service/eternalos/eternalos_sb_policy.h"
#include "core/hle/service/sm/sm.h"

SERIALIZE_EXPORT_IMPL(Service::ETERNALOS::ETERNALOS_SB)

namespace boost::serialization {
template <class Archive>
void load_construct_data(Archive& ar, Service::ETERNALOS::ETERNALOS_SB* t, const unsigned int) {
    ::new (t) Service::ETERNALOS::ETERNALOS_SB(Core::Global<Core::System>());
}
template void load_construct_data<iarchive>(iarchive& ar, Service::ETERNALOS::ETERNALOS_SB* t, const unsigned int);
} // namespace boost::serialization

namespace Service::ETERNALOS {

static constexpr u32 kMaxRequest = 16 * 1024;
static constexpr int kTimeoutMs = 60000; // an update check goes to the network

ETERNALOS_SB::ETERNALOS_SB(Core::System& system_) : ServiceFramework("eos:sb", 4), system(system_) {
    static const FunctionInfo functions[] = {
        {0x0001, &ETERNALOS_SB::Request, "Request"},
        {0x0002, &ETERNALOS_SB::Version, "Version"},
    };
    RegisterHandlers(functions);
    EternalOS::StartPolling();
}

void ETERNALOS_SB::Version(Kernel::HLERequestContext& ctx) {
    IPC::RequestParser rp(ctx);
    IPC::RequestBuilder rb = rp.MakeBuilder(2, 0);
    rb.Push(ResultSuccess);
    rb.Push<u32>(1);
}

void ETERNALOS_SB::Request(Kernel::HLERequestContext& ctx) {
    IPC::RequestParser rp(ctx);
    const u32 req_len = rp.Pop<u32>();
    const u32 reply_cap = rp.Pop<u32>();
    Kernel::MappedBuffer& in = rp.PopMappedBuffer();
    Kernel::MappedBuffer& out = rp.PopMappedBuffer();

    struct Async {
        std::string request, reply;
        bool bad = false;
        Kernel::MappedBuffer* out;
        u32 cap;
    };
    auto a = std::make_shared<Async>();
    a->out = &out;
    a->cap = reply_cap;
    // Only our own titles (the settings app, the other applets, the forwarders) may reach sysbridge; a downloaded game or homebrew gets an error
    // and nothing is sent (docs/security-review.md SR-04). The title id is the calling process's, not anything the request says.
    const auto proc = ctx.ClientThread()->owner_process.lock();
    const u64 program_id = proc && proc->codeset ? proc->codeset->program_id : 0;
    if (!EternalOS::TitleMayUseSysbridge(program_id)) {
        LOG_WARNING(Service, "eos:sb refused title {:016X}", program_id);
        a->bad = true;
    } else if (req_len == 0 || req_len > kMaxRequest || req_len > in.GetSize() || reply_cap > out.GetSize()) {
        a->bad = true;
    } else {
        a->request.resize(req_len);
        in.Read(a->request.data(), 0, req_len);
    }
    // the daemon call can block (update check, Wi-Fi join): run it off the emulation thread
    ctx.RunAsync(
        [a](Kernel::HLERequestContext&) {
            if (!a->bad)
                a->reply = EternalOS::SbRoundTrip(EternalOS::GuestEnvelope("3ds", a->request), kTimeoutMs);
            return 0;
        },
        [a](Kernel::HLERequestContext& ctx) {
            IPC::RequestBuilder rb(ctx, 0x0001, 2, 0);
            if (a->bad || a->reply.size() > a->cap) {
                rb.Push(Result(ErrorDescription::InvalidSize, ErrorModule::Applet, ErrorSummary::InvalidArgument, ErrorLevel::Usage));
                rb.Push<u32>(0);
                return;
            }
            a->out->Write(a->reply.data(), 0, a->reply.size());
            rb.Push(ResultSuccess);
            rb.Push<u32>(static_cast<u32>(a->reply.size()));
        },
        true);
}

static Core::TimingEventType* g_tick_event = nullptr;

void InstallInterfaces(Core::System& system) {
    auto& service_manager = system.ServiceManager();
    std::make_shared<ETERNALOS_SB>(system)->InstallAsService(service_manager);
    g_tick_event = system.CoreTiming().RegisterEvent("ETERNALOS::Tick", [&system](std::uintptr_t, s64 cycles_late) {
        EternalOS::Tick(system);
        system.CoreTiming().ScheduleEvent(msToCycles(250) - cycles_late, g_tick_event);
    });
    system.CoreTiming().ScheduleEvent(msToCycles(250), g_tick_event);
}

} // namespace Service::ETERNALOS
