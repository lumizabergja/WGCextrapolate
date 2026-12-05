#include "framewarp.hpp"

namespace fg::native {
NVSDK_NGX_Result create(VkCommandBuffer recording, NVSDK_NGX_Parameter* parameters,
    unsigned width, unsigned height, NVSDK_NGX_Handle** feature) {
    if (!recording || !parameters || !feature || *feature || !width || !height)
        return NVSDK_NGX_Result_FAIL_InvalidParameter;
    NVSDK_NGX_Latewarp_Create_Params options{};
    options.InOutputWidth = width;
    options.InOutputHeight = height;
    return NGX_VULKAN_CREATE_LATEWARP_EXT(recording, feature, parameters, &options);
}

NVSDK_NGX_Result evaluate(VkCommandBuffer recording, NVSDK_NGX_Parameter* parameters,
    NVSDK_NGX_Handle* feature, NVSDK_NGX_VULKAN_Latewarp_Eval_Params& inputs) {
    if (!recording || !parameters || !feature || !inputs.InBackbuffer ||
        !inputs.InHudlessColor || !inputs.InUIColorAlpha || !inputs.InMotionVectors ||
        !inputs.InDepth || !inputs.OutColor || !inputs.WorldToViewMatrix ||
        !inputs.ViewToClipMatrix || !inputs.PrevRenderedWorldToViewMatrix ||
        !inputs.PrevRenderedViewToClipMatrix)
        return NVSDK_NGX_Result_FAIL_InvalidParameter;
    return NGX_VULKAN_EVALUATE_LATEWARP_EXT(recording, feature, parameters, &inputs);
}

NVSDK_NGX_Result release(NVSDK_NGX_Handle* feature) {
    if (!feature) return NVSDK_NGX_Result_FAIL_InvalidParameter;
    return NVSDK_NGX_VULKAN_ReleaseFeature(feature);
}
}
