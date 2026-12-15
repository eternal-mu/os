# Can Azahar run on the RG DS GPU (Mali-G52, Bifrost v7)?

Research 2026-12-15, from source only (no device, no build). Azahar tree: tag 2127.1.1 plus master `5f88522`.
Mesa: main `57b1d9a` (27.0.0-devel) and latest tag `mesa-26.3.2`. ROCKNIX `distribution` `0ecdf31`. All read-only.

## Verdict

**Use the Vulkan renderer on the libmali blob. Measured on the RG DS (section 6): libmali Vulkan 1.3 runs Azahar's HOME Menu and a game; PanVK on this GPU is Vulkan 1.0 and Azahar refuses it; Panfrost GL cannot create Azahar's context. The text below this box is the pre-device research; where it expected PanVK to work, section 6 overrides it.**

1. Azahar's Vulkan path hard-requires only Vulkan 1.1 and a graphics queue (plus swapchain). PanVK on Bifrost v7 reports Vulkan 1.3, so every hard requirement is met. Every other extension and feature Azahar asks for is optional and degrades quietly (table 1).
2. Azahar's GL path hard-requires GLES 3.2 (or GL 4.3) and compiles geometry shaders. Panfrost stops at GLES 3.1 and has no geometry or tessellation shaders (table 3). Faking the version (`MESA_GLES_VERSION_OVERRIDE`) would only move the failure to shader compile. Not worth patching.
3. ROCKNIX already ships Azahar for RK3566/RK3568 (including the RG DS DTS) with Vulkan as the default renderer (table 4). It does so on Arm's proprietary `libmali` blob by default, with Mesa 26.2.0 PanVK built in as the alternative. No public speed numbers exist; speed is out of scope for now.

Risks to carry: PanVK on v7 is flagged "not well-tested" and refuses to load without `PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1`; it may need a newer kernel panfrost UAPI than ROCKNIX's 6.12/mainline; `libmali` is proprietary (EULA `LES-PRE-20769`), which matters for what ds-os may redistribute; the two shipped `libmali`/Panfrost paths can't coexist in one boot (ROCKNIX's `gpudriver` swaps kernel modules and bind-mounts).

If PanVK fails on the device, the fallback is the `libmali` blob (Android's Azahar already uses Vulkan on it), not a different device.

## 1. What Azahar's Vulkan backend requires (`src/video_core/renderer_vulkan/`)

| Requirement | Where | If missing |
|---|---|---|
| Vulkan API >= 1.1 (`TargetVulkanApiVersion`) | `vk_platform.h:22`; check `vk_instance.cpp:155-160` | **Refuses**: throws `runtime_error` "Vulkan 1.1 is required" |
| A queue family with graphics | `vk_instance.cpp:~500-515` | Refuses (device creation returns false) |
| `VK_KHR_swapchain`, plus a surface extension for the window system (`VK_KHR_wayland_surface` for Wayland, Xlib/Xcb for X) | `vk_instance.cpp:451`, `vk_platform.cpp:149-170,237` | No presentation; effectively refuses |
| `VK_KHR_image_format_list`, `create_renderpass2`, `depth_stencil_resolve` | `vk_instance.cpp:452-454` | Optional; multisample off if absent (`vk_instance.h:261`) |
| `VK_EXT_shader_stencil_export` | `vk_instance.cpp:455`; `vk_blit_helper.cpp:354,470` | Optional; depth/stencil blit falls back |
| `VK_EXT_external_memory_host` | `vk_instance.cpp:456`; `renderer_vulkan.cpp:1337` | Optional; no zero-copy host import |
| `VK_KHR_timeline_semaphore`, `VK_EXT_extended_dynamic_state`, `VK_EXT_custom_border_color`, `VK_EXT_index_type_uint8`, `VK_EXT_pipeline_creation_cache_control` | `vk_instance.cpp:459-478` | Optional; fixed-state pipelines / emulated u8 indices / binary semaphores |
| `VK_EXT_robustness2` (`nullDescriptor`) | `vk_instance.cpp:472,580`; `vk_rasterizer.cpp:129,672` | Optional; uses a dummy null image view |
| `VK_EXT_fragment_shader_interlock`, `VK_KHR_fragment_shader_barycentric` | `vk_instance.cpp:473-480` | Optional; barycentric absent turns on the geometry-shader/other fallback (`vk_pipeline_cache.cpp:550`) |
| Core features `geometryShader`, `logicOp`, `shaderClipDistance`, `sampleRateShading`, `shaderStorageImageMultisample`, `samplerAnisotropy` | `vk_instance.cpp:522-531`; uses `vk_instance.h:115-131,250-263` | All degrade: no logic op -> shader emulation; no clip distance -> no user clip planes; no MS storage image or sample-rate shading -> no MSAA/antialiasing; no GS -> `UseGeometryShaders()` false (already forced off on Android) |
| Format support (transfer + attachment + blit for each 3DS format) | `vk_instance.cpp:288-300` | Falls back to RGBA8 / D32 |
| Not an Azahar requirement: "Vulkan 1.3" | | A third-party guide claims it; the code says 1.1 |

## 2. What Azahar's OpenGL ES backend requires

| Requirement | Where | If missing |
|---|---|---|
| Qt context requested as GLES **3.2** core (or GL **4.3**) | `src/citra_qt/bootmanager.cpp:159-167` | Context creation fails or returns lower |
| Hard check `GLAD_GL_ES_VERSION_3_2` / `GLAD_GL_VERSION_4_3` | `bootmanager.cpp:841-856` | **Refuses**: "Your GPU may not support OpenGL ES 3.2" dialog |
| Geometry shaders always on in the shader gen (`has_geometry_shader = true`); fixed GS used whenever per-fragment lighting is on | `renderer_opengl/gl_shader_manager.cpp:274,336-341` | Shader compile failure on the common lighting path |
| `EXT_clip_cull_distance` on GLES (else clip planes off) | `gl_driver.cpp:172` | Degrades |
| Other extensions (buffer_storage, clear_texture, framebuffer_fetch, interlock, ...) | `gl_driver.cpp:167-179` | All optional |
| Build default | `CMakeLists.txt:100-106` | **OpenGL is OFF by default on Linux aarch64** (`ENABLE_OPENGL`); Vulkan is ON. ROCKNIX turns it on (`-DENABLE_OPENGL=ON`) |

## 3. What Mesa exposes on Mali-G52 (Bifrost v7)

| Item | Mesa main 27.0-devel (`57b1d9a`) and 26.3.2 | Source |
|---|---|---|
| PanVK Vulkan version | **1.3** on v6-v9 (1.4 only on v10+) | `src/panfrost/vulkan/panvk_vX_physical_device.c:820-830`; `docs/features.txt` ("Vulkan 1.3 -- ... panvk") |
| PanVK status on v7 | Experimental: refuses to load unless `PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1`; non-conformant (only v10 is conformant) | `panvk_physical_device.c:399-414,454`; `docs/drivers/panfrost.rst:10-16,44-50` |
| PanVK Azahar-relevant extensions on v7 | Present: swapchain, image_format_list, create_renderpass2, depth_stencil_resolve, shader_stencil_export, tooling_info, timeline_semaphore, extended_dynamic_state, custom_border_color, index_type_uint8, pipeline_creation_cache_control. **Absent:** external_memory_host, fragment_shader_interlock, fragment_shader_barycentric, robustness2 (v10+ only) | `panvk_vX_physical_device.c` lines 56-232 |
| PanVK core features on v7 | `logicOp`, `sampleRateShading`, `samplerAnisotropy`, `fragmentStoresAndAtomics`, `shaderSampledImageArrayDynamicIndexing` true. `shaderClipDistance` **false**, `shaderStorageImageMultisample` **false**, `geometryShader` false unless drirc `panvk_enable_gs_xfb` | same file 317-355; `panvk_drirc_gen.py:39-42` |
| Effect on Azahar | Runs; loses user clip planes, MSAA/antialiasing, zero-copy import, GS (GS is the Android default anyway) | table 1 |
| Panfrost GL/GLES | **GLES 3.1 / GL 3.1** on G52 (GLES 3.1 conformant: Khronos submission 949) | `docs/drivers/panfrost.rst:44-50,66`; `pan_screen.c:777` (essl level 320 shader dialect on v6+, API still 3.1) |
| Missing for GLES 3.2 on Panfrost | `GL_OES_geometry_shader`, `GL_OES_tessellation_shader`, `GL_OES_texture_cube_map_array` (not listed for panfrost; geometry/tess stages are not implemented at all in `pan_screen.c`) | `docs/features.txt:274-297` |
| ROCKNIX Mesa for RK3566 | **26.2.0** (`packages/graphics/mesa/package.mk:6`), gallium `panfrost` plus Vulkan driver `panfrost` (PanVK) built when `VULKAN_SUPPORT=yes` (`config/graphic:101-105`, RK3566 `options`) | ROCKNIX |

## 4. Does anyone already run Azahar on RK3566/RK3568?

| Finding | Source |
|---|---|
| ROCKNIX package `azahar-sa` (pinned tag 2127.1, Mesa/Qt6/Vulkan loader deps) is built for every device incl. RK3566, which covers the RG DS (`rk3568-anbernic-rg-ds.dts` and `-plus` in `projects/ROCKNIX/devices/RK3566/linux/dts/rockchip/`) | `projects/ROCKNIX/packages/emulators/standalone/azahar-sa/package.mk`, `config.xml:94-95` |
| Default renderer is **Vulkan** (`graphics_api=2`; `1` = OpenGL, selectable per game as `graphics_backend`). `-DENABLE_OPENGL=ON`; a `prefer_gles` patch (sets `use_gles` true) is applied where `PREFER_GLES=yes`, which RK3566 sets | `azahar-sa/scripts/start_azahar.sh` ("Video Backend - default to Vulkan"), `patches/prefer_gles/`, RK3566 `options` |
| It handles dual-screen devices: `DEVICE_HAS_DUAL_SCREEN=true` defaults `layout_option=4` (separate windows) and sizes the second window (320x240) | `start_azahar.sh` |
| RK3566 GPU userspace is **`libmali` (g29p1, Rockchip/JeffyCN blob) by default** with `mali_kbase`; Panfrost (and PanVK ICD) is the switchable alternative via `gpudriver` (`gpu.driver` setting), which masks the panfrost Vulkan ICD while libmali is active. ROCKNIX never sets `PAN_I_WANT_A_BROKEN_VULKAN_DRIVER` in the repo | `devices/RK3566/options`, `packages/graphics/libmali/package.mk`, `packages/graphics/gpudriver/sources/bin/gpudriver` |
| Public reports of Azahar speed/compat on RG DS / RK3566: none found (web search 2026-12-15, two queries). A third-party page claims Azahar needs Vulkan 1.3; the code says 1.1 | web search; `vk_platform.h:22` |

So the answer to "does a handheld distro run it" is yes by packaging, but which renderer on which GPU driver actually works on the RG DS is not documented anywhere I could reach; I only read build config, not runtime reports.

## 6. Measured on the RG DS (2026-12-15, ROCKNIX 20261201, kernel 7.3.5)

| Driver | Result |
|---|---|
| libmali (blob g29p1, ROCKNIX default) | `vulkaninfo`: Vulkan 1.3.303, `Mali-G52`, conformance 1.4.1.0, `VK_KHR_swapchain`, `VK_KHR_wayland_surface`. Azahar renders HOME on both screens and a game. |
| PanVK (Mesa 26.2.4, `PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1`) | `apiVersion 1.0.354`, `panvk`, non-conformant. Azahar: `std::runtime_error: Vulkan 1.1 is required, but only 1.0 is supported by device!`. **Dead end on Bifrost v7 until Mesa exposes 1.1 there** (table 1 claimed 1.3: wrong for this Mesa). |
| Panfrost GL (`graphics_api=1`) | `QEGLPlatformContext: Failed to create context: 3009`, segfault. Dead end, as predicted. |

libmali against table 1 (optional items): present `image_format_list`, `create_renderpass2`, `depth_stencil_resolve`, `external_memory_host`, `timeline_semaphore`, `extended_dynamic_state` (1, 2, 3), `custom_border_color`, `index_type_uint8`, `pipeline_creation_cache_control`, `robustness2` (`nullDescriptor` true); core `geometryShader`, `logicOp`, `sampleRateShading`, `samplerAnisotropy` true. **Absent:** `shader_stencil_export`, `fragment_shader_interlock`, `fragment_shader_barycentric`, `shaderClipDistance`, `shaderStorageImageMultisample` (Azahar degrades quietly; no visible fault in HOME or the game).
Speed (presented frames per second, Wayland commits, 1x resolution, libmali): HOME and dialog screens 59-61; the test game's intro cut scene 44.8 average, 24 minimum. HOME in about 18.5 s from Azahar start.
Shipping consequence: libmali is the only working userspace here, and it is proprietary (EULA `LES-PRE-20769`): ds-os on the RG DS must keep ROCKNIX's blob (or the user installs it) until PanVK reaches 1.1.

## 5. Open items (need the device)

- `vulkaninfo --summary` under PanVK (`PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1`) and under libmali on the RG DS: confirm the device version and extension list match table 3.
- Run Azahar's HOME Menu on each. Recipe and pass criteria: `tools/gpu/README.md`.
- Our own mainline kernel (`rk3568-anbernic-rg-ds.dts`, `&gpu` enabled) must expose the panfrost DRM node PanVK needs; confirm kernel UAPI >= what Mesa 26.x PanVK asks for.
- Decide PanVK (open) vs libmali (blob, EULA) as the shipped userspace once measured.
