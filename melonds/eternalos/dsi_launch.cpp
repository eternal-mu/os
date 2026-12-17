// EternalOS DSi Menu launch hook: see dsi_launch.h and docs/ds-dsi-applets.md section 1.
#include <atomic>
#include "dsi_launch.h"

#include <QFile>
#include <QStringList>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <map>
#include <mutex>
#include <sstream>

#include "DSi.h"
#include "DSi_NAND.h"
#include "DSi_TMD.h"
#include "EmuInstance.h"
#include "Platform.h"
#include "fatfs/ff.h"
#include "sha1/sha1.hpp"

using namespace melonDS;

namespace EternalOS {

namespace {

constexpr u64 kNandFatBase = 0x10EE00;      // byte offset of the main FAT partition in the NAND image (as DSi_NAND.cpp)
constexpr double kWindowSec = 3.0;          // the launch pattern: TMD + .app header of one title within this window
const char* kCfgKey = "EternalOS.DsiLaunchHook";

std::string Hex(const u8* p, int n)
{
    static const char* x = "0123456789abcdef";
    std::string s;
    for (int i = 0; i < n; i++) { s += x[p[i] >> 4]; s += x[p[i] & 15]; }
    return s;
}

std::string Sha1File(const std::string& path)
{
    std::ifstream f(path, std::ios::binary);
    if (!f) return {};
    SHA1_CTX c;
    SHA1Init(&c);
    std::vector<char> buf(1 << 16);
    while (f) {
        f.read(buf.data(), buf.size());
        if (f.gcount() > 0) SHA1Update(&c, reinterpret_cast<const unsigned char*>(buf.data()), (u32)f.gcount());
    }
    unsigned char d[20];
    SHA1Final(d, &c);
    return Hex(d, 20);
}

/// The byte range of a file's first cluster in the NAND image (the NAND must be mounted). false if it does not exist.
bool FirstCluster(const std::string& path, u64& start, u64& end)
{
    FF_FIL fp;
    if (f_open(&fp, path.c_str(), FA_READ) != FR_OK) return false;
    FATFS* fs = fp.obj.fs;
    bool ok = fp.obj.sclust >= 2;
    if (ok) {
        u64 sec = fs->database + (u64)(fp.obj.sclust - 2) * fs->csize;
        start = kNandFatBase + sec * 512;
        end = start + (u64)fs->csize * 512;
    }
    f_close(&fp);
    return ok;
}

bool ReadTmd(const std::string& path, DSi_TMD::TitleMetadata& tmd)
{
    FF_FIL fp;
    if (f_open(&fp, path.c_str(), FA_READ) != FR_OK) return false;
    UINT n = 0;
    FRESULT r = f_read(&fp, &tmd, sizeof tmd, &n);
    f_close(&fp);
    return r == FR_OK && n == sizeof tmd;
}

std::string TitleDir(u32 cat, u32 lo)
{
    char b[64];
    snprintf(b, sizeof b, "0:/title/%08x/%08x/content/", cat, lo);
    return b;
}

void Log(const char* fmt, const std::string& a = {}, const std::string& b = {})
{
    Platform::Log(Platform::LogLevel::Info, fmt, a.c_str(), b.c_str());
}

} // namespace

std::vector<DsiMapEntry> ParseDsiMap(const std::string& text)
{
    std::vector<DsiMapEntry> out;
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::vector<std::string> f;
        std::string cur;
        for (char c : line) { if (c == '\t') { f.push_back(cur); cur.clear(); } else if (c != '\r') cur += c; }
        f.push_back(cur);
        if (f.size() < 3 || f[0].size() != 8 || f[1].size() != 40) continue;
        DsiMapEntry e;
        char* endp = nullptr;
        e.titleLo = (u32)strtoul(f[0].c_str(), &endp, 16);
        if (*endp || !InEternalosRange(kEternalosCategory, e.titleLo)) continue;
        e.sha1 = f[1];
        std::transform(e.sha1.begin(), e.sha1.end(), e.sha1.begin(), ::tolower);
        if (e.sha1.find_first_not_of("0123456789abcdef") != std::string::npos) continue;
        e.path = f[2];
        if (f.size() > 3) e.name = f[3];
        out.push_back(e);
    }
    return out;
}

std::string DsiMapPathFor(const std::string& nandPath)
{
    size_t s = nandPath.find_last_of('/');
    return (s == std::string::npos ? std::string(".") : nandPath.substr(0, s)) + "/eternalos-titles.tsv";
}

struct DsiLaunch::Impl
{
    EmuInstance* ei;
    NDS* armedFor = nullptr;
    std::atomic<const void*> bootedFor{nullptr}; ///< the console whose ROM Tick() direct-booted from the map (one of ours): the mailbox gate asks

    struct Region { u64 start, end; int title; bool tmd; }; // title: index into titles (any NAND title, ours or not)
    struct Title { u32 cat, lo; int entry = -1; double lastTmd = -1e9, lastApp = -1e9; };
    std::vector<Region> regions;
    std::vector<Title> titles;
    std::vector<DsiMapEntry> entries;

    std::mutex mu;
    int pending = -1; // entry index to boot (set on the emu thread inside the core, consumed in Tick)

    explicit Impl(EmuInstance* e) : ei(e) {}

    double Now(NDS* nds) const { return nds->ARM9Timestamp / (2.0 * 33513982.0); }

    void Arm(NDS* nds)
    {
        armedFor = nds;
        regions.clear(); titles.clear(); entries.clear(); pending = -1;
        if (!nds || nds->ConsoleType != 1) return;
        auto* dsi = static_cast<DSi*>(nds);
        if (!ei->getGlobalConfig().GetBool(kCfgKey)) { Log("eternalos: DSi launch hook off (%s)\n", kCfgKey); return; }
        std::string nandPath = ei->getGlobalConfig().GetString("DSi.NANDPath");
        std::string mapPath = DsiMapPathFor(nandPath);
        QFile mf(QString::fromStdString(mapPath));
        if (!mf.open(QIODevice::ReadOnly)) return; // no EternalOS titles: nothing to do, stock behaviour
        entries = ParseDsiMap(mf.readAll().toStdString());
        if (entries.empty()) return;

        DSi_NAND::NANDImage* img = dsi->SDMMC.GetNAND();
        if (!img || !*img) return;
        DSi_NAND::NANDMount m(*img);
        if (!m) return;
        for (u32 cat : {0x00030004u, 0x00030005u, 0x0003000Fu, 0x00030015u, 0x00030017u}) {
            std::vector<u32> ids;
            m.ListTitles(cat, ids);
            for (u32 lo : ids) {
                Title t{cat, lo};
                std::string dir = TitleDir(cat, lo);
                DSi_TMD::TitleMetadata tmd {};
                u64 s, e;
                if (!ReadTmd(dir + "title.tmd", tmd) || !FirstCluster(dir + "title.tmd", s, e)) continue;
                int ti = (int)titles.size();
                regions.push_back({s, e, ti, true});
                for (size_t k = 0; k < entries.size() && InEternalosRange(cat, lo); k++) {
                    if (entries[k].titleLo != lo) continue;
                    std::string tmdSha = Hex(tmd.Contents.ContentSha1Hash, 20);
                    if (tmd.GetCategory() != cat || tmd.GetID() != lo || tmdSha != entries[k].sha1) {
                        Log("eternalos: DSi title %s: TMD does not match its map entry, not hooked\n", entries[k].name);
                        break;
                    }
                    if (Sha1File(entries[k].path) != entries[k].sha1) {
                        Log("eternalos: DSi title %s: %s missing or changed, not hooked\n", entries[k].name, entries[k].path);
                        break;
                    }
                    char app[32];
                    snprintf(app, sizeof app, "%08x.app", tmd.Contents.GetVersion());
                    if (!FirstCluster(dir + app, s, e)) break;
                    regions.push_back({s, e, ti, false});
                    t.entry = (int)k;
                    Log("eternalos: DSi title %s hooked\n", entries[k].name);
                }
                titles.push_back(t);
            }
        }
        std::sort(regions.begin(), regions.end(), [](const Region& a, const Region& b) { return a.start < b.start; });
        dsi->SDMMC.NANDReadHook = [this, nds](u64 addr) { OnRead(nds, addr); };
    }

    void OnRead(NDS* nds, u64 addr)
    {
        auto it = std::upper_bound(regions.begin(), regions.end(), addr, [](u64 a, const Region& r) { return a < r.start; });
        if (it == regions.begin()) return;
        const Region& r = *--it;
        if (addr >= r.end) return;
        double now = Now(nds);
        Title& t = titles[r.title];
        (r.tmd ? t.lastTmd : t.lastApp) = now;
        if (t.entry < 0 || now - t.lastTmd > kWindowSec || now - t.lastApp > kWindowSec) return;
        for (const Title& o : titles) // a list build reads every title's TMD in one go: not a launch
            if (&o != &t && now - o.lastTmd <= kWindowSec) return;
        std::lock_guard<std::mutex> g(mu);
        if (pending < 0) pending = t.entry;
        t.lastTmd = t.lastApp = -1e9;
    }

    void Tick()
    {
        NDS* nds = ei->getNDS();
        if (nds != armedFor) Arm(nds);
        int p;
        { std::lock_guard<std::mutex> g(mu); p = pending; pending = -1; }
        if (p < 0 || p >= (int)entries.size()) return;
        const DsiMapEntry& e = entries[p];
        Log("eternalos: DSi Menu launched EternalOS title %s, direct boot %s\n", e.name, e.path);
        Config::Table& cfg = ei->getGlobalConfig();
        bool db = cfg.GetBool("Emu.DirectBoot");
        cfg.SetBool("Emu.DirectBoot", true);
        QString err;
        bool ok = ei->eternalosBootROM(QString::fromStdString(e.path), err);
        cfg.SetBool("Emu.DirectBoot", db);
        bootedFor = ok ? static_cast<const void*>(ei->getNDS()) : nullptr;
        if (ok && ei->getNDS()) ei->getNDS()->Start();
        else Log("eternalos: DSi title boot failed: %s\n", err.toStdString());
    }
};

DsiLaunch::DsiLaunch(EmuInstance* ei) : d(std::make_unique<Impl>(ei)) {}
DsiLaunch::~DsiLaunch() = default;
void DsiLaunch::Tick() { d->Tick(); }
bool DsiLaunch::BootedOwnTitle(const void* nds) const { return nds && d->bootedFor.load() == nds; }

// ---- the NAND CLI (tools/dsi-import calls it; it never runs the emulator) ----

namespace {

int CliFail(const char* msg, const std::string& a = {})
{
    fprintf(stderr, "eternalos-dsi-nand: %s%s\n", msg, a.c_str());
    return 2;
}

bool ReadHeader(const std::string& path, u8 (&hdr)[0x1000], long& size)
{
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) return false;
    bool ok = fread(hdr, 1, sizeof hdr, f) == sizeof hdr;
    fseek(f, 0, SEEK_END);
    size = ftell(f);
    fclose(f);
    return ok;
}

} // namespace

int DsiNandCli(int argc, char** argv)
{
    if (argc < 2 || strcmp(argv[1], "--eternalos-dsi-nand") != 0) return -1;
    std::string cmd = argc > 2 ? argv[2] : "", nand, bios7, arg;
    for (int i = 3; i < argc; i++) {
        if (!strcmp(argv[i], "--nand") && i + 1 < argc) nand = argv[++i];
        else if (!strcmp(argv[i], "--bios7") && i + 1 < argc) bios7 = argv[++i];
        else arg = argv[i];
    }
    const bool twlGet = cmd == "twlcfg-get", twlPut = cmd == "twlcfg-put";
    if (cmd != "list" && cmd != "import" && cmd != "remove" && !twlGet && !twlPut)
        return CliFail("usage: --eternalos-dsi-nand <list|import|remove|twlcfg-get|twlcfg-put> --nand N --bios7 B [arg]");
    if (twlPut) { // only two 16 KB files, nothing else, ever (docs/native-onboarding.md)
        for (const char* n : {"TWLCFG0.dat", "TWLCFG1.dat"}) {
            FILE* t = fopen((arg + "/" + n).c_str(), "rb");
            long tsz = -1;
            if (t) { fseek(t, 0, SEEK_END); tsz = ftell(t); fclose(t); }
            if (tsz != 0x4000) return CliFail("not a 16 KB TWLCFG file: ", arg + "/" + n);
        }
    }
    std::vector<u8> bios(0x10000);
    FILE* b = fopen(bios7.c_str(), "rb");
    if (!b || fread(bios.data(), 1, bios.size(), b) != bios.size()) { if (b) fclose(b); return CliFail("cannot read the DSi ARM7 BIOS"); }
    fclose(b);
    FILE* probe = fopen(nand.c_str(), "rb");
    long nsz = 0;
    if (probe) { fseek(probe, 0, SEEK_END); nsz = ftell(probe); fclose(probe); }
    if (nsz < 0x10EE00 + 0x100000) return CliFail("NAND missing, empty or too small: ", nand); // fail safe, never create one

    Platform::FileHandle* fh = Platform::OpenLocalFile(nand, cmd == "list" || twlGet ? Platform::FileMode::Read : Platform::FileMode::ReadWriteExisting);
    if (!fh) return CliFail("cannot open ", nand);
    DSi_NAND::NANDImage img(fh, &bios[0x8308]);
    if (!img) return CliFail("not a DSi NAND (or the BIOS does not match it): ", nand);
    DSi_NAND::NANDMount m(img);
    if (!m) return CliFail("cannot mount the NAND's FAT partition: ", nand);

    if (twlGet || twlPut) { // the DSi's System Settings pair, in or out of shared1: native onboarding reads and marks it (sysbridge/firstboot.py)
        if (arg.empty()) return CliFail("twlcfg needs a folder");
        for (const char* n : {"TWLCFG0.dat", "TWLCFG1.dat"}) {
            std::string inNand = std::string("0:/shared1/") + n, host = arg + "/" + n;
            bool ok = twlGet ? m.ExportFile(inNand.c_str(), host.c_str()) : m.ImportFile(inNand.c_str(), host.c_str());
            if (!ok) return CliFail("TWLCFG copy failed: ", n);
        }
        printf("%s ok\n", cmd.c_str());
        return 0;
    }
    if (cmd == "list") { // EternalOS-range titles only: "<lo>\t<content sha1>"
        std::vector<u32> ids;
        m.ListTitles(kEternalosCategory, ids);
        for (u32 lo : ids) {
            if (!InEternalosRange(kEternalosCategory, lo)) continue;
            DSi_TMD::TitleMetadata tmd {};
            std::string sha = ReadTmd(TitleDir(kEternalosCategory, lo) + "title.tmd", tmd) ? Hex(tmd.Contents.ContentSha1Hash, 20) : "-";
            printf("%08x\t%s\n", lo, sha.c_str());
        }
        return 0;
    }
    if (cmd == "remove") {
        char* endp = nullptr;
        u32 lo = (u32)strtoul(arg.c_str(), &endp, 16);
        if (arg.size() != 8 || *endp || !InEternalosRange(kEternalosCategory, lo)) return CliFail("refusing to remove a title outside the EternalOS range: ", arg);
        if (m.TitleExists(kEternalosCategory, lo)) m.DeleteTitle(kEternalosCategory, lo);
        printf("removed %08x\n", lo);
        return 0;
    }
    // import <nds>: the .nds header must already carry an EternalOS-range title ID (tools/dsi-import writes that copy)
    u8 hdr[0x1000];
    long size = 0;
    if (!ReadHeader(arg, hdr, size)) return CliFail("cannot read a DSi header from ", arg);
    u32 lo = (hdr[0x0C] << 24) | (hdr[0x0D] << 16) | (hdr[0x0E] << 8) | hdr[0x0F];
    u32 cat = hdr[0x234] | (hdr[0x235] << 8) | (hdr[0x236] << 16) | (hdr[0x237] << 24);
    if (!(hdr[0x12] & 2) || cat != kEternalosCategory || !InEternalosRange(cat, lo) || hdr[0x230] != hdr[0x0F] || hdr[0x231] != hdr[0x0E] || hdr[0x232] != hdr[0x0D] || hdr[0x233] != hdr[0x0C])
        return CliFail("not a DSi-mode .nds with an EternalOS title ID: ", arg);
    std::string sha = Sha1File(arg);
    if (m.TitleExists(kEternalosCategory, lo)) {
        DSi_TMD::TitleMetadata old {};
        if (ReadTmd(TitleDir(kEternalosCategory, lo) + "title.tmd", old) && Hex(old.Contents.ContentSha1Hash, 20) == sha) {
            printf("unchanged %08x\t%s\n", lo, sha.c_str());
            return 0;
        }
        m.DeleteTitle(kEternalosCategory, lo); // ours (range checked above), replaced by the new build
    }
    DSi_TMD::TitleMetadata tmd {}; // unsigned: the Menu lists it; the launch hook boots it
    const u8 tid[8] = {0x00, 0x03, 0x00, 0x04, hdr[0x0C], hdr[0x0D], hdr[0x0E], hdr[0x0F]};
    memcpy(tmd.TitleId, tid, 8);
    tmd.NumberOfContents = 0x0100; // big-endian 1
    for (int i = 0; i < 4; i++) tmd.Contents.ContentSize[7 - i] = (size >> (8 * i)) & 0xFF;
    tmd.Contents.ContentType[1] = 1;
    for (int i = 0; i < 20; i++) tmd.Contents.ContentSha1Hash[i] = (u8)std::stoul(sha.substr(2 * i, 2), nullptr, 16);
    if (!m.ImportTitle(arg.c_str(), tmd, false)) return CliFail("import failed: ", arg);
    printf("imported %08x\t%s\n", lo, sha.c_str());
    return 0;
}

} // namespace EternalOS
