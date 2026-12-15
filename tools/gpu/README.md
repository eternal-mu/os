# GPU check recipe (on the RG DS, once it boots our Linux)

No build was needed for the verdict (docs/gpu.md): Azahar's Vulkan backend needs only Vulkan 1.1 and swapchain, which PanVK v7 reports (1.3). This recipe turns that into proof. Run on the device, not on the build host.

## 1. Driver reports
```
# PanVK (Mesa 26.x built with -Dvulkan-drivers=panfrost); needed on v7, it refuses otherwise
PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1 vulkaninfo --summary          # want: apiVersion >= 1.1, driverName panvk
PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1 vulkaninfo | grep -E 'VK_KHR_swapchain|VK_EXT_(extended_dynamic_state|custom_border_color|index_type_uint8|shader_stencil_export)|shaderClipDistance|geometryShader|logicOp'
# Panfrost GL, expected to say OpenGL ES 3.1 (that is the "not viable for Azahar GL" evidence)
eglinfo -B 2>/dev/null | grep -E 'OpenGL ES profile version'      # or: es2_info
```
Pass: Vulkan >= 1.1 and `VK_KHR_swapchain` listed. Record which of the optional entries in docs/gpu.md table 1 are present.

## 2. Azahar on PanVK
Build or take an aarch64 Azahar with `-DENABLE_VULKAN=ON` (default on Linux aarch64). Set `graphics_api=2` (Vulkan) in `qt-config.ini` (what ROCKNIX's `start_azahar.sh` does), then:
```
PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1 cage -s -- azahar -f <home menu .app>   # same as the VM image, Wayland
```
Pass: HOME renders and advances for 60 s with no `Vulkan ... required` / device-lost error in the Azahar log (`~/.local/share/azahar/log/`). Any "Extension X unavailable" warnings are expected (table 1, optional).

## 3. If PanVK fails
Retry with the `libmali` blob userspace (what ROCKNIX ships by default for RK3566). That is proprietary, so decide separately whether ds-os can ship it.

## Notes
`MESA_GLES_VERSION_OVERRIDE=3.2` is not a workaround: Azahar's GL path also compiles geometry shaders, which Panfrost does not have.
