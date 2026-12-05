#pragma once
#define VK_USE_PLATFORM_WIN32_KHR
#include "common.hpp"
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cstring>
#include <vector>

#define VK_CHECK(x) do { VkResult r_ = (x); if (r_ != VK_SUCCESS) \
  throw std::runtime_error(std::string(#x " -> VkResult ") + std::to_string((int)r_)); } while (0)

class VkPresenter {
 public:
  ~VkPresenter() { destroy(); }
  uint8_t* cudaPtr() const {
    // The previous Vulkan copy must finish before CUDA overwrites the shared buffer.
    VK_CHECK(vkWaitForFences(dev_, 1, &fence_, VK_TRUE, UINT64_MAX));
    return cudaPtr_;
  }

  void init(HWND hwnd, int w, int h, const uint8_t* cudaUuid) {
    w_ = w; h_ = h;
    VkApplicationInfo ai{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    ai.pApplicationName = "extrap";
    ai.apiVersion = VK_API_VERSION_1_1;
    const char* iext[] = {VK_KHR_SURFACE_EXTENSION_NAME, VK_KHR_WIN32_SURFACE_EXTENSION_NAME};
    VkInstanceCreateInfo ici{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ici.pApplicationInfo = &ai;
    ici.enabledExtensionCount = 2;
    ici.ppEnabledExtensionNames = iext;
    VK_CHECK(vkCreateInstance(&ici, nullptr, &inst_));

    VkWin32SurfaceCreateInfoKHR sci{VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR};
    sci.hinstance = GetModuleHandleW(nullptr);
    sci.hwnd = hwnd;
    VK_CHECK(vkCreateWin32SurfaceKHR(inst_, &sci, nullptr, &surf_));

    uint32_t n = 0;
    vkEnumeratePhysicalDevices(inst_, &n, nullptr);
    std::vector<VkPhysicalDevice> pds(n);
    vkEnumeratePhysicalDevices(inst_, &n, pds.data());
    for (auto d : pds) {
      VkPhysicalDeviceIDProperties id{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
      VkPhysicalDeviceProperties2 p2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
      p2.pNext = &id;
      vkGetPhysicalDeviceProperties2(d, &p2);
      if (!memcmp(id.deviceUUID, cudaUuid, 16)) { pd_ = d; break; }
    }
    if (!pd_) throw std::runtime_error("No Vulkan device matches the CUDA GPU");

    uint32_t qn = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(pd_, &qn, nullptr);
    std::vector<VkQueueFamilyProperties> qf(qn);
    vkGetPhysicalDeviceQueueFamilyProperties(pd_, &qn, qf.data());
    for (uint32_t i = 0; i < qn && qfam_ == UINT32_MAX; ++i) {
      VkBool32 ok = VK_FALSE;
      vkGetPhysicalDeviceSurfaceSupportKHR(pd_, i, surf_, &ok);
      if (ok && (qf[i].queueFlags & VK_QUEUE_GRAPHICS_BIT)) qfam_ = i;
    }
    if (qfam_ == UINT32_MAX) throw std::runtime_error("No Vulkan queue family can present");

    float prio = 1.f;
    VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qci.queueFamilyIndex = qfam_; qci.queueCount = 1; qci.pQueuePriorities = &prio;
    const char* dext[] = {VK_KHR_SWAPCHAIN_EXTENSION_NAME, VK_KHR_EXTERNAL_MEMORY_EXTENSION_NAME,
                          VK_KHR_EXTERNAL_MEMORY_WIN32_EXTENSION_NAME};
    VkDeviceCreateInfo dci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    dci.queueCreateInfoCount = 1; dci.pQueueCreateInfos = &qci;
    dci.enabledExtensionCount = 3; dci.ppEnabledExtensionNames = dext;
    VK_CHECK(vkCreateDevice(pd_, &dci, nullptr, &dev_));
    vkGetDeviceQueue(dev_, qfam_, 0, &q_);
    createSwapchain();
    createSharedBuffer();
    createCommands();
  }

  bool present() {
    VK_CHECK(vkWaitForFences(dev_, 1, &fence_, VK_TRUE, UINT64_MAX));
    uint32_t idx = 0;
    VkResult r = vkAcquireNextImageKHR(dev_, sc_, UINT64_MAX, imgAvail_, VK_NULL_HANDLE, &idx);
    if (r == VK_ERROR_OUT_OF_DATE_KHR) return false;
    if (r != VK_SUCCESS && r != VK_SUBOPTIMAL_KHR) throw std::runtime_error("vkAcquireNextImageKHR failed");
    VK_CHECK(vkResetFences(dev_, 1, &fence_));
    VkPipelineStageFlags ws = VK_PIPELINE_STAGE_TRANSFER_BIT;
    VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    si.waitSemaphoreCount = 1; si.pWaitSemaphores = &imgAvail_; si.pWaitDstStageMask = &ws;
    si.commandBufferCount = 1; si.pCommandBuffers = &cmd_[idx];
    si.signalSemaphoreCount = 1; si.pSignalSemaphores = &done_[idx];
    VK_CHECK(vkQueueSubmit(q_, 1, &si, fence_));
    VkPresentInfoKHR pi{VK_STRUCTURE_TYPE_PRESENT_INFO_KHR};
    pi.waitSemaphoreCount = 1; pi.pWaitSemaphores = &done_[idx];
    pi.swapchainCount = 1; pi.pSwapchains = &sc_; pi.pImageIndices = &idx;
    r = vkQueuePresentKHR(q_, &pi);
    return r == VK_SUCCESS || r == VK_SUBOPTIMAL_KHR;
  }

 private:
  void createSwapchain() {
    VkSurfaceCapabilitiesKHR caps;
    VK_CHECK(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(pd_, surf_, &caps));
    if (!(caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_DST_BIT))
      throw std::runtime_error("Surface does not support TRANSFER_DST swapchain images");
    ext_ = caps.currentExtent.width != 0xFFFFFFFFu ? caps.currentExtent
                                                    : VkExtent2D{(uint32_t)w_, (uint32_t)h_};
    uint32_t fn = 0;
    vkGetPhysicalDeviceSurfaceFormatsKHR(pd_, surf_, &fn, nullptr);
    std::vector<VkSurfaceFormatKHR> fm(fn);
    vkGetPhysicalDeviceSurfaceFormatsKHR(pd_, surf_, &fn, fm.data());
    VkSurfaceFormatKHR sf{};
    bool found = false;
    for (auto& f : fm) if (f.format == VK_FORMAT_B8G8R8A8_UNORM) { sf = f; found = true; break; }
    if (!found) throw std::runtime_error("No B8G8R8A8_UNORM swapchain format");

    uint32_t pn = 0;
    vkGetPhysicalDeviceSurfacePresentModesKHR(pd_, surf_, &pn, nullptr);
    std::vector<VkPresentModeKHR> pms(pn);
    vkGetPhysicalDeviceSurfacePresentModesKHR(pd_, surf_, &pn, pms.data());
    VkPresentModeKHR pm = VK_PRESENT_MODE_FIFO_KHR;
    for (auto m : pms) if (m == VK_PRESENT_MODE_MAILBOX_KHR) pm = m;
    for (auto m : pms) if (m == VK_PRESENT_MODE_IMMEDIATE_KHR) { pm = m; break; }

    VkCompositeAlphaFlagBitsKHR ca = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
    for (auto c : {VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR, VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR,
                   VK_COMPOSITE_ALPHA_PRE_MULTIPLIED_BIT_KHR, VK_COMPOSITE_ALPHA_POST_MULTIPLIED_BIT_KHR})
      if (caps.supportedCompositeAlpha & c) { ca = c; break; }

    VkSwapchainCreateInfoKHR sc{VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR};
    sc.surface = surf_;
    sc.minImageCount = std::max(2u, caps.minImageCount);
    if (caps.maxImageCount && sc.minImageCount > caps.maxImageCount) sc.minImageCount = caps.maxImageCount;
    sc.imageFormat = sf.format; sc.imageColorSpace = sf.colorSpace;
    sc.imageExtent = ext_; sc.imageArrayLayers = 1;
    sc.imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    sc.imageSharingMode = VK_SHARING_MODE_EXCLUSIVE;
    sc.preTransform = caps.currentTransform;
    sc.compositeAlpha = ca; sc.presentMode = pm; sc.clipped = VK_TRUE;
    VK_CHECK(vkCreateSwapchainKHR(dev_, &sc, nullptr, &sc_));

    uint32_t ic = 0;
    vkGetSwapchainImagesKHR(dev_, sc_, &ic, nullptr);
    imgs_.resize(ic);
    vkGetSwapchainImagesKHR(dev_, sc_, &ic, imgs_.data());
  }

  void createSharedBuffer() {
    const VkDeviceSize sz = VkDeviceSize(w_) * h_ * 4;
    const auto handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
    VkExternalMemoryBufferCreateInfo ebi{VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO};
    ebi.handleTypes = handleType;
    VkBufferCreateInfo bci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    bci.pNext = &ebi; bci.size = sz;
    bci.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
    bci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    VK_CHECK(vkCreateBuffer(dev_, &bci, nullptr, &buf_));

    VkMemoryRequirements mr;
    vkGetBufferMemoryRequirements(dev_, buf_, &mr);
    VkPhysicalDeviceMemoryProperties mp;
    vkGetPhysicalDeviceMemoryProperties(pd_, &mp);
    uint32_t mt = UINT32_MAX;
    for (uint32_t i = 0; i < mp.memoryTypeCount; ++i)
      if ((mr.memoryTypeBits & (1u << i)) && (mp.memoryTypes[i].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) { mt = i; break; }
    if (mt == UINT32_MAX) throw std::runtime_error("No device-local memory type for shared buffer");

    VkExportMemoryAllocateInfo exi{VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO};
    exi.handleTypes = handleType;
    VkMemoryAllocateInfo mai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    mai.pNext = &exi; mai.allocationSize = mr.size; mai.memoryTypeIndex = mt;
    VK_CHECK(vkAllocateMemory(dev_, &mai, nullptr, &mem_));
    VK_CHECK(vkBindBufferMemory(dev_, buf_, mem_, 0));

    auto getHandle = (PFN_vkGetMemoryWin32HandleKHR)vkGetDeviceProcAddr(dev_, "vkGetMemoryWin32HandleKHR");
    if (!getHandle) throw std::runtime_error("vkGetMemoryWin32HandleKHR unavailable");
    VkMemoryGetWin32HandleInfoKHR gi{VK_STRUCTURE_TYPE_MEMORY_GET_WIN32_HANDLE_INFO_KHR};
    gi.memory = mem_; gi.handleType = handleType;
    VK_CHECK(getHandle(dev_, &gi, &handle_));

    cudaExternalMemoryHandleDesc hd{};
    hd.type = cudaExternalMemoryHandleTypeOpaqueWin32;
    hd.handle.win32.handle = handle_;
    hd.size = mai.allocationSize;
    CUDA_CHECK(cudaImportExternalMemory(&cuExt_, &hd));
    cudaExternalMemoryBufferDesc bd{};
    bd.offset = 0; bd.size = sz;
    void* p = nullptr;
    CUDA_CHECK(cudaExternalMemoryGetMappedBuffer(&p, cuExt_, &bd));
    cudaPtr_ = static_cast<uint8_t*>(p);
  }

  static void barrier(VkCommandBuffer c, VkImage img, VkImageLayout from, VkImageLayout to,
                      VkAccessFlags sa, VkAccessFlags da, VkPipelineStageFlags ss, VkPipelineStageFlags ds) {
    VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
    b.srcAccessMask = sa; b.dstAccessMask = da; b.oldLayout = from; b.newLayout = to;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = img;
    b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    vkCmdPipelineBarrier(c, ss, ds, 0, 0, nullptr, 0, nullptr, 1, &b);
  }

  void createCommands() {
    VkCommandPoolCreateInfo cpi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    cpi.queueFamilyIndex = qfam_;
    VK_CHECK(vkCreateCommandPool(dev_, &cpi, nullptr, &pool_));
    cmd_.resize(imgs_.size());
    VkCommandBufferAllocateInfo cai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    cai.commandPool = pool_; cai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    cai.commandBufferCount = (uint32_t)cmd_.size();
    VK_CHECK(vkAllocateCommandBuffers(dev_, &cai, cmd_.data()));
    VkSemaphoreCreateInfo sem{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VK_CHECK(vkCreateSemaphore(dev_, &sem, nullptr, &imgAvail_));
    done_.resize(imgs_.size());
    for (auto& s : done_) VK_CHECK(vkCreateSemaphore(dev_, &sem, nullptr, &s));
    VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    fi.flags = VK_FENCE_CREATE_SIGNALED_BIT;
    VK_CHECK(vkCreateFence(dev_, &fi, nullptr, &fence_));

    for (size_t i = 0; i < imgs_.size(); ++i) {
      VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
      VK_CHECK(vkBeginCommandBuffer(cmd_[i], &bi));
      barrier(cmd_[i], imgs_[i], VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
              0, VK_ACCESS_TRANSFER_WRITE_BIT, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT);
      VkBufferImageCopy rg{};
      rg.bufferRowLength = (uint32_t)w_;
      rg.bufferImageHeight = (uint32_t)h_;
      rg.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
      rg.imageExtent = {std::min((uint32_t)w_, ext_.width), std::min((uint32_t)h_, ext_.height), 1};
      vkCmdCopyBufferToImage(cmd_[i], buf_, imgs_[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &rg);
      barrier(cmd_[i], imgs_[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
              VK_ACCESS_TRANSFER_WRITE_BIT, 0, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT);
      VK_CHECK(vkEndCommandBuffer(cmd_[i]));
    }
  }

  void destroy() {
    if (dev_) vkDeviceWaitIdle(dev_);
    if (cudaPtr_) { cudaFree(cudaPtr_); cudaPtr_ = nullptr; }
    if (cuExt_) { cudaDestroyExternalMemory(cuExt_); cuExt_ = nullptr; }
    if (handle_) { CloseHandle(handle_); handle_ = nullptr; }
    if (dev_) {
      if (fence_) vkDestroyFence(dev_, fence_, nullptr);
      if (imgAvail_) vkDestroySemaphore(dev_, imgAvail_, nullptr);
      for (auto s : done_) vkDestroySemaphore(dev_, s, nullptr);
      if (pool_) vkDestroyCommandPool(dev_, pool_, nullptr);
      if (buf_) vkDestroyBuffer(dev_, buf_, nullptr);
      if (mem_) vkFreeMemory(dev_, mem_, nullptr);
      if (sc_) vkDestroySwapchainKHR(dev_, sc_, nullptr);
      vkDestroyDevice(dev_, nullptr);
    }
    if (surf_) vkDestroySurfaceKHR(inst_, surf_, nullptr);
    if (inst_) vkDestroyInstance(inst_, nullptr);
    fence_ = VK_NULL_HANDLE; imgAvail_ = VK_NULL_HANDLE; done_.clear(); pool_ = VK_NULL_HANDLE;
    buf_ = VK_NULL_HANDLE; mem_ = VK_NULL_HANDLE; sc_ = VK_NULL_HANDLE; dev_ = VK_NULL_HANDLE;
    surf_ = VK_NULL_HANDLE; inst_ = VK_NULL_HANDLE;
  }

  int w_ = 0, h_ = 0;
  VkInstance inst_ = VK_NULL_HANDLE;
  VkSurfaceKHR surf_ = VK_NULL_HANDLE;
  VkPhysicalDevice pd_ = VK_NULL_HANDLE;
  VkDevice dev_ = VK_NULL_HANDLE;
  VkQueue q_ = VK_NULL_HANDLE;
  uint32_t qfam_ = UINT32_MAX;
  VkSwapchainKHR sc_ = VK_NULL_HANDLE;
  VkExtent2D ext_{};
  std::vector<VkImage> imgs_;
  VkBuffer buf_ = VK_NULL_HANDLE;
  VkDeviceMemory mem_ = VK_NULL_HANDLE;
  HANDLE handle_ = nullptr;
  cudaExternalMemory_t cuExt_ = nullptr;
  uint8_t* cudaPtr_ = nullptr;
  VkCommandPool pool_ = VK_NULL_HANDLE;
  std::vector<VkCommandBuffer> cmd_;
  VkSemaphore imgAvail_ = VK_NULL_HANDLE;
  std::vector<VkSemaphore> done_;
  VkFence fence_ = VK_NULL_HANDLE;
};
