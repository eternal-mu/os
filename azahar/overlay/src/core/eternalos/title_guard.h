// ds-os: read the running title only while a title runs. Core::System::GetAppLoader() dereferences a unique_ptr that is null before a title boots and
// after Shutdown(); the overlay's 100 ms timer on the GUI thread kept calling it while Azahar was being stopped for a mode switch (the
// bits/unique_ptr.h assertion, a coredump on every stop). Pure and portable: tests/azahar/overlay_test.cpp.
#pragma once
#include <cstdint>
#include <cstdio>
#include <string>

namespace EternalOS {

/// `powered_on()` is Core::System::IsPoweredOn() (cleared first thing in Shutdown, before the loader is reset); `read_pid(pid)` is
/// GetAppLoader().ReadProgramId(pid) == Success. "" = no title running (the reader is not called when powered off).
template <class Powered, class ReadPid>
std::string RunningTitleHex(Powered powered_on, ReadPid read_pid) {
    if (!powered_on())
        return {};
    uint64_t pid = 0;
    if (!read_pid(pid) || pid == 0)
        return {};
    char b[17];
    std::snprintf(b, sizeof b, "%016llX", static_cast<unsigned long long>(pid));
    return b;
}

} // namespace EternalOS
