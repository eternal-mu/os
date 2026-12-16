// Spike helper: import a .nds as a title into a (private, copied) DSi NAND image using melonDS' own
// NANDMount::ImportTitle. Synthesises an UNSIGNED TMD (zero signature); melonDS writes the ticket itself.
// usage: import-title <nand.bin> <arm7ibios.bin> <app.nds> [sha1-hex of app.nds for the TMD content entry]
// Build inside the pinned melonDS builder container, linking libcore.a (see ../run-spike.sh).
#include <array>
#include <cstdio>
#include <cstring>
#include <vector>
#include "DSi_NAND.h"
#include "DSi_TMD.h"
#include "Platform.h"
using namespace melonDS;
using namespace melonDS::Platform;

int main(int argc, char** argv)
{
    if (argc < 4) return 2;
    std::array<u8, 0x10000> bios {};
    FILE* b = fopen(argv[2], "rb"); if (!b || fread(bios.data(), 1, bios.size(), b) != bios.size()) return 3; fclose(b);

    u8 hdr[0x200] {};
    FILE* a = fopen(argv[3], "rb"); if (!a || fread(hdr, 1, sizeof hdr, a) != sizeof hdr) return 4;
    fseek(a, 0, SEEK_END); long sz = ftell(a); fclose(a);

    FileHandle* f = OpenLocalFile(argv[1], FileMode::ReadWriteExisting);
    if (!f) return 5;
    DSi_NAND::NANDImage img(f, &bios[0x8308]);
    if (!img) return 6;
    {
        DSi_NAND::NANDMount m(img);
        if (!m) return 7;
        DSi_TMD::TitleMetadata tmd {};              // all zero: no signature
        const u8 cat[4] = {0x00, 0x03, 0x00, 0x04};  // installed-DSiWare category
        memcpy(tmd.TitleId, cat, 4);
        memcpy(tmd.TitleId + 4, hdr + 0x0C, 4);      // id = game code
        tmd.SrlFlag = 0;
        tmd.NumberOfContents = 0x0100;               // big-endian 1
        tmd.Contents.ContentId[3] = 0;               // content id/version 0
        for (int i = 0; i < 4; i++) tmd.Contents.ContentSize[7 - i] = (sz >> (8 * i)) & 0xFF;
        tmd.Contents.ContentType[1] = 1;
        if (argc > 4 && strlen(argv[4]) == 40)
            for (int i = 0; i < 20; i++) { unsigned v; sscanf(argv[4] + 2 * i, "%2x", &v); tmd.Contents.ContentSha1Hash[i] = v; }
        bool ok = m.ImportTitle(argv[3], tmd, false);
        printf("ImportTitle=%d\n", ok);
        if (!ok) return 8;
    }
    return 0;
}
