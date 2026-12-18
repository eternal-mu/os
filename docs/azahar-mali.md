# Azahar on Arm's libmali Vulkan driver (RG DS): crash workarounds

The RG DS runs Azahar on Vulkan through Rockchip/Arm's proprietary libmali (Mali-G52, blob `g29p1`, `docs/gpu.md` section 6). Panfrost/PanVK cannot run
Azahar, so there is no other GPU path. A maintainer note (2026-12-16): Azahar crashing on the RG DS is a known libmali problem, and the ROCKNIX fork and
DroidDeck both carry workarounds. This page lists what we found, what we applied (`azahar/patches/0009-vulkan-mali-no-image-query.patch`) and what
we did not.

## The workaround: no image size queries (patch 0009)

**The bug (not ours, found by others).** On Mali-G52 with the Arm blob r29 (g29p1) the driver's shader compiler segfaults
(`cmpbe_v2_compile_multiple_shaders`) on any pipeline whose SPIR-V contains an image size query (`OpImageQuerySize`, `OpImageQuerySizeLod`:
GLSL `textureSize()` / `imageSize()`). ROCKNIX's ARMSX2 fork measured it ("segfaults ... at the first bilinear depth convert, newer blobs are
unmeasured, so the bound is r30") and works around it with a shader define `DRIVER_NO_IMAGE_QUERY` that makes the host pass the sizes in push
constants: `projects/ROCKNIX/packages/emulators/standalone/armsx2-sa/patches/001-vulkan-mali-no-image-query.patch` in
`beebono/distribution` (GPL, read for the idea; the code here is written for Azahar's generators, not copied).

**What the patch does.**
- Detection: `VkPhysicalDeviceDriverProperties::driverID == VK_DRIVER_ID_ARM_PROPRIETARY` (`Instance::NoImageQuery()`, `vk_instance.cpp`).
  `ETERNALOS_NO_IMAGE_QUERY=1` forces the mode on (testing with Mesa/lavapipe), `=0` forces it off; anything else keeps auto-detection. The log gets one
  line, `Shaders will not query image sizes (push constants instead)`.
- Fragment shaders from Azahar's generators (the SPIR-V generator, and the GLSL one that Azahar falls back to for shadow rendering, ShadowCube and
  min/max blend emulation): `Profile::vk_no_image_query` makes them read `ivec2 sizes[4]` (tex0..tex2 and one spare, 32 bytes) from a fragment push
  constant block instead. The SPIR-V module also drops `Capability ImageQuery`. The GLSL generator rewrites its own `textureSize(texN, 0)` text once at
  the end of its constructor and asserts none is left.
- Host side: the pipeline layout of the main rasterizer gets a 32-byte fragment push constant range (only in this mode), `SyncTextureUnits` records the
  real image size of what is bound to each unit (`Surface::ImageSize()`, level 0 of the current handle: scaled, custom or base as bound), and
  `PipelineCache::BindPipeline` pushes it with the pipeline and descriptor sets, in the same command buffer as the draw.
- Texture filters (bicubic, ScaleForce, xBRZ, MMPX): compiled with `#define ETERNALOS_NO_IMAGE_QUERY 1`, they read the source size at push constant
  offsets 20/24 (`FilterPushConstants::tex_size`, filled for every filter pass; the push range grows from 20 to 28 bytes in every mode).
- The shader disk cache needs no change: `Profile` is part of its file header comparison, so a cache made without the mode is rebuilt with it.
- Everything else is untouched: with the mode off the SPIR-V from both generators is byte-identical to the unpatched pin (test below). The host
  shader sources only gain `#ifdef ETERNALOS_NO_IMAGE_QUERY` blocks, which glslang drops.

**All image-size queries at the pin (2127.1.1, `5f88522`), `src/video_core/`:**

| Where | Query | Path | Handled |
|---|---|---|---|
| `shader/generator/spv_fs_shader_gen.cpp:782` | `OpImageQuerySizeLod` (shadow texture, `SampleShadow`) | Vulkan SPIR-V | yes (size entry 0) |
| `shader/generator/spv_fs_shader_gen.cpp:982` | `OpImageQuerySizeLod` (`sample_lod`, texture units 0-2 LOD) | Vulkan SPIR-V | yes (entry = unit) |
| `shader/generator/spv_fs_shader_gen.cpp:1511` | `Capability::ImageQuery` | Vulkan SPIR-V | dropped in this mode |
| `shader/generator/glsl_fs_shader_gen.cpp:1476, 1488` | `textureSize(tex0, 0)` (shadow 2D) | Vulkan GLSL fallback | yes |
| `shader/generator/glsl_fs_shader_gen.cpp:1541` | `textureSize(tex0[0], 0)` (shadow cube) | Vulkan GLSL fallback | yes (size of face 0) |
| `shader/generator/glsl_fs_shader_gen.cpp:1717, 1741, 1747, 1750` | `textureSize(tex0/1/2, 0)` (LOD) | Vulkan GLSL fallback | yes |
| `shader/generator/glsl_fs_shader_gen.cpp:1504, 1516, 1598` | `imageSize(shadow_texture_px)` | OpenGL only (`!is_vulkan` branch) | not needed |
| `host_shaders/texture_filtering/bicubic.frag:25` | `textureSize` | Vulkan blit helper | yes |
| `host_shaders/texture_filtering/scale_force.frag:107` | `textureSize` | Vulkan blit helper | yes |
| `host_shaders/texture_filtering/xbrz_freescale.frag:58` | `textureSize` | Vulkan blit helper | yes |
| `host_shaders/texture_filtering/mmpx.frag:52` | `textureSize` | Vulkan blit helper | yes |
| `host_shaders/format_reinterpreter/rgba4_to_rgb5a1(_ms).frag:16`, `d24s8_to_rgba8(_ms).frag:17` | `textureSize` | OpenGL only (Vulkan uses the `vulkan_d24s8_*.comp` shaders) | not needed |

No query in: `vulkan_present*.frag`, `vulkan_cursor.*`, `vulkan_blit_depth_stencil.frag`, `vulkan_d24s8_to_rgba8(_ms).comp`,
`vulkan_depth_to_buffer.comp`, the Anime4K filters, `texture_buffer` lookups (those are `texelFetch`, not a size query).

**Tests (`tests/azahar/run.sh`, needs an Azahar tree with its externals: `AZAHAR_SRC`, default `$ETERNALOS_WORK/azahar-src`; skipped with a message
when there is none).** `tests/azahar/image_query_test.cpp` compiles Azahar's real GLSL and SPIR-V fragment generators on the host (sirit, logging
stubbed) and checks, for six texture configurations (2D, projection, cube, shadow 2D, shadow cube, shadow rendering):
Mali mode has no `textureSize`/`imageSize` and a push constant size block (GLSL), no `OpImageQuerySize*` / `OpImageQueryLod` / `OpImageQueryLevels` /
`OpImageQuerySamples` / `ImageQuery` capability and a PushConstant variable (SPIR-V); normal mode still has the query (so the check cannot pass by
emitting nothing); a hash of every normal-mode shader equals the one from the same generators built from `git HEAD` (the unpatched pin) of the
tree (10 shaders). With `spirv-val` installed it validates the SPIR-V. The four filter shaders were run through `glslangValidator -V` +
`spirv-val` by hand, with and without the define: 1 `OpImageQuerySize` without it, 0 with it, valid either way.
The 0009 patch applies on the clean pin by itself and after 0001-0008, and Azahar (Qt, arm64, `host/mac/build.sh --azahar-only` path) compiles with it.

**Not proven.** The crash seen on our own device runs (`devices/rgds.md`, "Crash analysis") was a SIGSEGV at pc 0 or inside a Mali library
right after libmali initialised a second time (window/swapchain creation), not a shader compile, and no core had a backtrace. Image queries are the
only libmali crash with a known mechanism on this exact blob, and Azahar's shaders contain them, but whether this is what kills Azahar on the RG DS
is only confirmed by the device check in `devices/rgds.md` ("Next device check: image-query workaround").

## Other libmali workarounds looked at

| Source | Workaround | Applies to Azahar at our pin? |
|---|---|---|
| ROCKNIX `azahar-sa` `0003-vulkan-release-native-surface-before-destruction.patch` (upstream Azahar PR/issue 1155) | Qt/Wayland: release the Vulkan/GL surface before Qt destroys the `wl_surface`, offscreen surface for shared GL contexts | Targets the Qt frontend's window-system lifecycle (compositor unmap/reparent), not libmali; our kiosk never unmaps the windows. Not applied |
| ROCKNIX `azahar-sa` `0001-common-file-paths.patch` | Data/log paths | Packaging only |
| ROCKNIX `azahar-sa` `prefer_gles` | GLES preference | We run Vulkan (GL fails on libmali) |
| DroidDeck (`Droid-Deck/DroidDeck`, `docs/development/mali-venus.md`, `tools/venus/layer/mali_compat.h`): lower SPIR-V to 1.3 | Same crash site (`cmpbe_v2_compile_multiple_shaders`, null read on Mali-G615 r44p1) with SPIR-V 1.4+ interface lists | Already satisfied: Azahar emits SPIR-V 1.3 (`SPIRV_VERSION_1_3`, `EShTargetSpv_1_3`) |
| DroidDeck: hide `geometryShader` from Zink on ARM GPUs (G610 crashes compiling geometry shaders) | Avoid Mali geometry shaders | Azahar builds them only when `UseGeometryShaders()` and no barycentric extension; evidence is for G610 under Zink, none for G52. Not applied, listed for the device check if a crash survives 0009 |
| DroidDeck: clip/cull distance and dual-source blend emulation, `maxBoundDescriptorSets <= 8` | Mali-G715 / other Valhall-era drivers | No evidence for G52; Azahar uses 3 descriptor sets |
| Azahar's own (upstream, already at the pin) | `is_arm`: `VK_EXT_extended_dynamic_state` disabled ("broken on Qualcomm and ARM drivers") | In place, nothing to do |

Sources: `https://github.com/beebono/distribution` at `abcb61ec9bbb62d1586defe0bc5a9bf3e466153a` (path above); `https://github.com/Droid-Deck/DroidDeck`.
