#pragma once
#include <vulkan/vulkan.h>
#include <nvsdk_ngx_vk.h>
#include <nvsdk_ngx_helpers_latewarp_vk.h>

// Intended for an authorized rendering host, not a drop-in DraFG plugin.
// Caller owns NGX initialization, device extension negotiation, all GPU
// resources, recording, barriers, submission, and completion.
namespace fg::native {
NVSDK_NGX_Result create(VkCommandBuffer recording, NVSDK_NGX_Parameter* parameters,
    unsigned width, unsigned height, NVSDK_NGX_Handle** feature);
NVSDK_NGX_Result evaluate(VkCommandBuffer recording, NVSDK_NGX_Parameter* parameters,
    NVSDK_NGX_Handle* feature, NVSDK_NGX_VULKAN_Latewarp_Eval_Params& inputs);
// Caller must ensure all submitted operations using the feature have completed.
NVSDK_NGX_Result release(NVSDK_NGX_Handle* feature);
}
