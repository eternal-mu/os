// ds-os: hb:ldr HLE service (see hbldr.h, hbldr_logic.h).
#include "core/hle/service/hbldr/hbldr.h"

#include <mutex>
#include "common/archives.h"
#include "common/file_util.h"
#include "common/logging/log.h"
#include "core/core.h"
#include "core/hle/ipc_helpers.h"
#include "core/hle/kernel/hle_ipc.h"
#include "core/hle/kernel/process.h"
#include "core/hle/kernel/thread.h"

SERIALIZE_EXPORT_IMPL(Service::HBLDR::HB_LDR)

namespace boost::serialization {
template <class Archive>
void load_construct_data(Archive& ar, Service::HBLDR::HB_LDR* t, const unsigned int) {
    ::new (t) Service::HBLDR::HB_LDR(Core::Global<Core::System>());
}
template void load_construct_data<iarchive>(iarchive& ar, Service::HBLDR::HB_LDR* t, const unsigned int);
} // namespace boost::serialization

namespace Service::HBLDR {

// Lives across System::Reset (the chained app is a fresh System): that is the point. Not part of a savestate.
static HbLdr::State g_state;
static std::mutex g_lock;
static constexpr size_t kMaxPath = 512;

HB_LDR::HB_LDR(Core::System& system_) : ServiceFramework("hb:ldr", 2), system(system_) {
    static const FunctionInfo functions[] = {
        {0x0002, &HB_LDR::SetTarget, "SetTarget"},
        {0x0003, &HB_LDR::SetArgv, "SetArgv"},
    };
    RegisterHandlers(functions);
}

void HB_LDR::SetTarget(Kernel::HLERequestContext& ctx) {
    IPC::RequestParser rp(ctx);
    const std::vector<u8>& buf = rp.PopStaticBuffer();
    std::string path(buf.begin(), buf.end());
    path.resize(path.find('\0') == std::string::npos ? path.size() : path.find('\0'));
    std::string host;
    bool ok = path.size() < kMaxPath &&
              HbLdr::MapSdmc(FileUtil::GetUserPath(FileUtil::UserPath::SDMCDir), path, host) && FileUtil::Exists(host);
    if (ok) {
        const auto proc = ctx.ClientThread()->owner_process.lock();
        std::lock_guard lk{g_lock};
        ok = proc && g_state.SetTarget(proc->process_id, host);
    }
    LOG_INFO(Service, "hb:ldr SetTarget '{}' -> {}", path, ok ? host : "refused");
    IPC::RequestBuilder rb = rp.MakeBuilder(1, 0);
    rb.Push(ok ? ResultSuccess : Result(ErrorDescription::NotFound, ErrorModule::Applet, ErrorSummary::NotFound, ErrorLevel::Usage));
}

void HB_LDR::SetArgv(Kernel::HLERequestContext& ctx) {
    // The 3DSX loader has no homebrew-ABI block (argv/_prm), so a chained app starts as if launched directly and finds its data
    // under sdmc:/3ds/<name>/. Accepted and dropped so the launcher does not report a loader error.
    IPC::RequestParser rp(ctx);
    rp.PopStaticBuffer();
    IPC::RequestBuilder rb = rp.MakeBuilder(1, 0);
    rb.Push(ResultSuccess);
}

void InstallInterfaces(Core::System& system) {
    std::make_shared<HB_LDR>(system)->InstallAsNamedPort(system.Kernel());
}

static void Apply(const HbLdr::Action& a) {
    if (a.kind != HbLdr::Action::Chain && a.kind != HbLdr::Action::ReturnToLauncher) return;  // None, or Pending (a reset is already on its way)
    LOG_INFO(Service, "hb:ldr {} '{}'", a.kind == HbLdr::Action::Chain ? "starting" : "back to the launcher", a.path);
    Core::System::GetInstance().RequestReset(a.path);
}

void OnLoaded(const std::string& host_path) {
    std::lock_guard lk{g_lock};
    g_state.NoteLoaded(host_path);
}

void OnProcessExit(u32 process_id) {
    HbLdr::Action a;
    {
        std::lock_guard lk{g_lock};
        a = g_state.OnExit(process_id);
    }
    Apply(a);
}

bool OnApplicationClose() {
    HbLdr::Action a;
    {
        std::lock_guard lk{g_lock};
        a = g_state.OnClose();
    }
    Apply(a);
    return a.kind != HbLdr::Action::None;
}

void OnHomeButton() {
    HbLdr::Action a;
    {
        std::lock_guard lk{g_lock};
        a = g_state.OnHome();
    }
    Apply(a);
}

bool Chained() {
    std::lock_guard lk{g_lock};
    return g_state.Chained();
}

} // namespace Service::HBLDR
