#pragma once
#include <array>
#include <cmath>
#include <cstdint>

// Host-side contract, NOT an NVIDIA API or DraFG plugin ABI.
// The authorized host must own all resources, synchronization and submission.
namespace fg {
enum class Result { disabled, missing_backend, missing_resources, invalid_camera,
                    invalid_timing, backend_failed, recorded };
struct Image {
    std::uintptr_t image{}, view{}; // host-provided Vulkan handles, opaque here
    std::uint32_t width{}, height{};
};
struct Camera { std::array<float,16> view{}, projection{}; };
struct Frame {
    std::uintptr_t device{}, command_buffer{};
    Image color{}, hudless{}, ui{}, depth{}, motion{}, output{};
    Camera rendered{}, latest{};
    std::uint64_t source_id{}, source_ns{}, input_ns{}, deadline_ns{};
    bool generated{}, camera_valid{};
};
using Record = bool (*)(void*, const Frame&) noexcept;
inline bool valid_image(const Image& x) noexcept { return x.image && x.view && x.width && x.height; }
inline bool same_size(const Image& a,const Image& b) noexcept { return a.width==b.width && a.height==b.height; }
inline bool valid_matrix(const std::array<float,16>& m) noexcept {
    bool nonzero=false;
    for(float x:m){ if(!std::isfinite(x)) return false; nonzero |= x!=0.f; }
    return nonzero;
}
inline Result record_warp(bool enabled, Record backend, void* ctx, const Frame& f) noexcept {
    if(!enabled) return Result::disabled;
    if(!backend) return Result::missing_backend;
    if(!f.device || !f.command_buffer || !valid_image(f.color) || !valid_image(f.hudless) ||
       !valid_image(f.ui) || !valid_image(f.depth) || !valid_image(f.motion) || !valid_image(f.output) ||
       !same_size(f.color,f.hudless) || !same_size(f.color,f.ui) || !same_size(f.color,f.output) ||
       f.output.image==f.color.image || f.output.image==f.hudless.image || f.output.image==f.ui.image ||
       f.output.image==f.depth.image || f.output.image==f.motion.image) return Result::missing_resources;
    if(!f.camera_valid || !valid_matrix(f.rendered.view) || !valid_matrix(f.rendered.projection) ||
       !valid_matrix(f.latest.view) || !valid_matrix(f.latest.projection)) return Result::invalid_camera;
    if(f.input_ns<f.source_ns || f.deadline_ns<f.input_ns) return Result::invalid_timing;
    return backend(ctx,f) ? Result::recorded : Result::backend_failed;
}
}
