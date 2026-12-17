// Build against the same melonDS checkout as the VM. No user-supplied
// destination, no filenames or per-title diagnostics on stdout/stderr.
#include "DSi_NAND.h"
#include "fatfs/ff.h"
#include "fatfs/diskio.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <string>

using namespace melonDS;
namespace melonDS::Platform {
bool CloseFile(FileHandle* f) { return !fclose((FILE*)f); }
u64 FileLength(FileHandle* f) {
    fseek((FILE*)f, 0, SEEK_END);
    long len = ftell((FILE*)f);
    rewind((FILE*)f);
    return len;
}
bool FileSeek(FileHandle* f, s64 offset, FileSeekOrigin origin) {
    return !fseek((FILE*)f, offset, int(origin));
}
u64 FileRead(void* d, u64 s, u64 n, FileHandle* f) { return fread(d, s, n, (FILE*)f); }
u64 FileWrite(const void* d, u64 s, u64 n, FileHandle* f) { return fwrite(d, s, n, (FILE*)f); }
void Log(LogLevel, const char*, ...) {}
}
extern "C" DWORD get_fattime() { return 0; }
namespace melonDS::DSi_NAND { u64 showcaseBase; }
using namespace melonDS::DSi_NAND;

#define require(x) verifyStep(bool(x), __LINE__)
static void verifyStep(bool ok, int line) {
    if (!ok) {
        fprintf(stderr, "DSi showcase verification failed at line %d\n", line);
        exit(1);
    }
}

static std::set<std::string> entries(const std::string& path) {
    FF_DIR dir;
    FF_FILINFO info;
    require(f_opendir(&dir, path.c_str()) == FR_OK);
    std::set<std::string> result;
    for (;;) {
        require(f_readdir(&dir, &info) == FR_OK);
        if (!info.fname[0]) break;
        result.insert(info.fname);
    }
    require(f_closedir(&dir) == FR_OK);
    return result;
}

static u32 field(const BYTE* p) {
    u32 value;
    memcpy(&value, p, sizeof(value));
    return value;
}

int main() {
    auto file = (Platform::FileHandle*)fopen("/work/tree/system/dsi/nand.bin", "rb+");
    require(file);
    NANDImage image(file, DSiKey{});
    require(bool(image));
    constexpr u64 system = 0x10EE00;
    u64 photo;
    {
        // Read the partition table via melonDS. Each 16-byte MBR entry
        // has a little-endian starting sector and length at offsets 8 and 12.
        showcaseBase = 0;
        NANDMount disk(image);
        BYTE mbr[512];
        require(disk_initialize(0) == 0);
        require(disk_read(0, mbr, 0, 1) == RES_OK);
        require(mbr[510] == 0x55 && mbr[511] == 0xaa && field(mbr + 454) * 512ULL == system);
        photo = field(mbr + 470) * 512ULL;
        require(photo >= system + field(mbr + 458) * 512ULL &&
                photo + field(mbr + 474) * 512ULL <= image.GetLength());
    }
    {
        showcaseBase = photo;
        NANDMount album(image);
        for (auto& name : entries("0:/")) {
            auto path = "0:/" + name;
            album.RemoveDir(path.c_str());
            album.RemoveFile(path.c_str());
        }
    }
    {
        NANDMount album(image);
        require(entries("0:/").empty());
    }
    showcaseBase = system;
    // DSiWare is the only allowed non-system class. Delete it before
    // boot, then check the directory itself in case ListTitles skipped an entry.
    const std::set<std::string> allowed{"00030004", "00030005", "0003000f", "00030015", "00030017"};
    std::vector<u32> installed;
    DSiFirmwareSystemSettings profile{};
    {
        NANDMount nand(image);
        for (auto& category : entries("0:/title")) require(allowed.count(category));
        nand.ListTitles(0x00030004, installed);
        for (auto id : installed) nand.DeleteTitle(0x00030004, id);
        // Reset cached menu layout and recent titles on the copy.
        for (auto& id : entries("0:/title/00030017")) {
            auto path = "0:/title/00030017/" + id + "/data";
            nand.RemoveDir(path.c_str());
            require(f_mkdir(path.c_str()) == FR_OK);
        }
        DSiFirmwareSystemSettings old{};
        require(nand.ReadUserData(old));
        // Match guestcfg.twl_make's clean setup values.
        profile.Version = 1;
        profile.UpdateCounter = 1;
        profile.BelowRAMAreaSize = 0x128;
        profile.ConfigFlags = 0x0F;
        profile.CountryCode = old.CountryCode;
        profile.Language = static_cast<decltype(profile.Language)>(1);
        profile.BirthdayMonth = profile.BirthdayDay = 1;
        memcpy(profile.Nickname, u"EternalOS", sizeof(u"EternalOS"));
        profile.UpdateHash();
        require(nand.ApplyUserData(profile));
    }
    {
        NANDMount verify(image);
        DSiFirmwareSystemSettings check{};
        require(verify.ReadUserData(check) && !memcmp(&check, &profile, sizeof(profile)));
        require(entries("0:/title/00030004").empty());
        require(!entries("0:/title/00030017").empty());
    }
    fprintf(stderr, "DSiWare removed from VM copy: %zu\n", installed.size());
}
