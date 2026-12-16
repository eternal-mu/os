// Host test for azahar/patches/0009-vulkan-mali-no-image-query.patch: runs Azahar's own fragment shader generators (GLSL and SPIR-V)
// on the patched tree and checks
//   - Mali mode (Profile::vk_no_image_query): no image size query anywhere (GLSL: textureSize/imageSize; SPIR-V: OpImageQuerySize,
//     OpImageQuerySizeLod, OpImageQueryLod, OpImageQueryLevels, OpImageQuerySamples, capability ImageQuery), the shader reads the sizes from a
//     push constant block instead (GLSL: EternalosImageSizes; SPIR-V: a PushConstant variable), and the host's size block is 32 bytes;
//   - normal mode: the query is still there (so the Mali check can not pass by the generator emitting nothing), and `--dump` prints a hash of
//     every generated shader so run.sh can compare it with the same generators built from the unpatched pin.
// Built by tests/azahar/run.sh against an Azahar tree (AZAHAR_SRC); with -DPRISTINE it builds against the unpatched pin (only `--dump` works).
// Stubs for Azahar's logging replace its `common` library.
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

#include "common/assert.h"
#include "video_core/pica/regs_internal.h"
#include "video_core/shader/generator/glsl_fs_shader_gen.h"
#include "video_core/shader/generator/spv_fs_shader_gen.h"

namespace Common::Log {
void FmtLogMessageImpl(Class, Level, const char* file, unsigned line, const char*, fmt::string_view format,
                       const fmt::format_args& args) {
    std::fprintf(stderr, "[azahar log] %s:%u: %s\n", file, line, fmt::vformat(format, args).c_str());
}
void Stop() {}
} // namespace Common::Log

using namespace Pica::Shader;
using namespace Pica::Shader::Generator;
using TextureType = Pica::TexturingRegs::TextureConfig::TextureType;

namespace {

int failures = 0;
#define CHECK(cond, ...)                                                                                                                   \
    do {                                                                                                                                   \
        if (!(cond)) {                                                                                                                     \
            ++failures;                                                                                                                    \
            std::printf("FAIL %s:%d: %s: ", __FILE__, __LINE__, #cond);                                                                    \
            std::printf(__VA_ARGS__);                                                                                                      \
            std::printf("\n");                                                                                                             \
        }                                                                                                                                  \
    } while (0)

u64 Fnv(const void* data, size_t size) {
    u64 h = 1469598103934665603ull;
    for (size_t i = 0; i < size; i++) {
        h = (h ^ static_cast<const unsigned char*>(data)[i]) * 1099511628211ull;
    }
    return h;
}

struct Variant {
    const char* name;
    TextureType tex0;
    bool shadow_rendering;
};

constexpr std::array variants{
    Variant{"tex2d", TextureType::Texture2D, false},      Variant{"projection", TextureType::Projection2D, false},
    Variant{"cube", TextureType::TextureCube, false},     Variant{"shadow2d", TextureType::Shadow2D, false},
    Variant{"shadowcube", TextureType::ShadowCube, false}, Variant{"shadow-render", TextureType::Texture2D, true},
};

FSConfig MakeConfig(const Variant& v, const Profile& profile) {
    Pica::RegsInternal regs{};
    FSConfig config{regs};
    config.texture.texture0_type.Assign(v.tex0);
    config.framebuffer.shadow_rendering.Assign(v.shadow_rendering);
    config.ApplyProfile(profile);
    return config;
}

Profile MakeProfile(bool no_image_query) {
    Profile profile{};
    profile.is_vulkan = 1;
    profile.vk_use_spirv_generator = 1;
    profile.has_separable_shaders = 1;
    profile.has_clip_planes = 1;
    profile.has_logic_op = 1;
#ifndef PRISTINE
    profile.vk_no_image_query = no_image_query;
#else
    (void)no_image_query;
#endif
    return profile;
}

bool HasQuerySpirv(const std::vector<u32>& code, bool& has_capability) {
    // Header: magic, version, generator, bound, schema; then instructions (word count << 16 | opcode)
    bool found = false;
    has_capability = false;
    for (size_t i = 5; i < code.size();) {
        const u32 op = code[i] & 0xffff, len = code[i] >> 16;
        if (len == 0 || i + len > code.size()) {
            ++failures;
            std::printf("FAIL malformed SPIR-V at word %zu\n", i);
            return found;
        }
        if (op == 17 /*OpCapability*/ && code[i + 1] == 50 /*ImageQuery*/) {
            has_capability = true;
        }
        // 103 OpImageQuerySizeLod, 104 OpImageQuerySize, 105 OpImageQueryLod, 106 OpImageQueryLevels, 107 OpImageQuerySamples
        if (op >= 103 && op <= 107) {
            found = true;
        }
        i += len;
    }
    return found;
}

bool HasPushConstantVar(const std::vector<u32>& code) {
    for (size_t i = 5; i < code.size(); i += code[i] >> 16) {
        // OpVariable (59): result type, result id, storage class; PushConstant = 9
        if ((code[i] & 0xffff) == 59 && code[i + 3] == 9) {
            return true;
        }
        if ((code[i] >> 16) == 0) {
            return false;
        }
    }
    return false;
}

} // namespace

int main(int argc, char** argv) {
    const bool dump = argc > 1 && std::strcmp(argv[1], "--dump") == 0;
    // --out DIR: also write every generated shader (<mode>-<variant>.frag / .spv) for glslangValidator / spirv-val
    const std::string out_dir = argc > 2 && std::strcmp(argv[1], "--out") == 0 ? argv[2] : "";
#ifndef PRISTINE
    static_assert(sizeof(ImageSizePushConstants) == 32);
#endif

    for (const bool mali : {false, true}) {
        const Profile profile = MakeProfile(mali);
        const UserConfig user{};
        for (const auto& v : variants) {
            const FSConfig config = MakeConfig(v, profile);
            if (dump && mali) {
                continue; // the dump compares only the normal mode: the Mali mode is expected to differ
            }

            const std::string glsl = GLSL::GenerateFragmentShader(config, user, profile);
            CHECK(!glsl.empty(), "%s: empty GLSL", v.name);
            const std::string base = out_dir + "/" + (mali ? "mali-" : "normal-") + v.name;
            if (!out_dir.empty()) {
                std::ofstream{base + ".frag"} << glsl;
            }
            const bool glsl_query = glsl.find("textureSize") != std::string::npos || glsl.find("imageSize") != std::string::npos;
            const bool glsl_push = glsl.find("EternalosImageSizes") != std::string::npos;
            if (dump) {
                std::printf("glsl %s %016llx\n", v.name, static_cast<unsigned long long>(Fnv(glsl.data(), glsl.size())));
            } else if (mali) {
                CHECK(!glsl_query, "%s: GLSL in Mali mode still has an image size query", v.name);
                CHECK(glsl_push, "%s: GLSL in Mali mode has no push constant size block", v.name);
            } else {
                CHECK(glsl_query, "%s: GLSL in normal mode has no image size query (test would prove nothing)", v.name);
                CHECK(!glsl_push, "%s: GLSL in normal mode has the Mali size block", v.name);
            }

            if (config.UsesSpirvIncompatibleConfig()) {
                continue; // these configs only exist as GLSL, the SPIR-V generator is not used for them
            }
            const std::vector<u32> spv = SPIRV::GenerateFragmentShader(config, profile);
            CHECK(spv.size() > 5 && spv[0] == 0x07230203, "%s: bad SPIR-V", v.name);
            if (!out_dir.empty()) {
                std::ofstream{base + ".spv", std::ios::binary}.write(reinterpret_cast<const char*>(spv.data()), spv.size() * 4);
            }
            bool capability = false;
            const bool spv_query = HasQuerySpirv(spv, capability);
            if (dump) {
                std::printf("spirv %s %016llx\n", v.name, static_cast<unsigned long long>(Fnv(spv.data(), spv.size() * 4)));
            } else if (mali) {
                CHECK(!spv_query, "%s: SPIR-V in Mali mode still has an image query op", v.name);
                CHECK(!capability, "%s: SPIR-V in Mali mode still declares ImageQuery", v.name);
                CHECK(HasPushConstantVar(spv), "%s: SPIR-V in Mali mode has no push constant variable", v.name);
            } else {
                CHECK(spv_query, "%s: SPIR-V in normal mode has no image query (test would prove nothing)", v.name);
                CHECK(!HasPushConstantVar(spv), "%s: SPIR-V in normal mode has a push constant variable", v.name);
            }
        }
    }
    if (!dump) {
        std::printf("%s (%d failures)\n", failures ? "image_query_test FAILED" : "image_query_test ok", failures);
    }
    return failures ? 1 : 0;
}
