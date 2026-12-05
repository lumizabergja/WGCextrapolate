#include <windows.h>
#include <vulkan/vulkan.h>
#include <nvsdk_ngx_vk.h>
#include <iostream>
#include <vector>
#include <filesystem>
#include <cstdint>

int main() {
    std::cout << "FG Vulkan NGX initialization probe (no Frame Warp execution)\n";
    HMODULE loader=LoadLibraryExW(L"vulkan-1.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!loader) { std::cerr<<"Vulkan loader unavailable: "<<GetLastError()<<"\n"; return 1; }
    auto gipa=reinterpret_cast<PFN_vkGetInstanceProcAddr>(GetProcAddress(loader,"vkGetInstanceProcAddr"));
    if (!gipa) { FreeLibrary(loader); return 2; }
    auto create=reinterpret_cast<PFN_vkCreateInstance>(gipa(nullptr,"vkCreateInstance"));
    if(!create){ FreeLibrary(loader); return 2; }
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.pApplicationName="FG NGX Probe"; app.apiVersion=VK_API_VERSION_1_2;
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ci.pApplicationInfo=&app;
    VkInstance instance{};
    auto vr=create(&ci,nullptr,&instance);
    std::cout<<"vkCreateInstance: "<<vr<<"\n";
    if(vr!=VK_SUCCESS){ FreeLibrary(loader); return 3; }
    auto destroyInstance=reinterpret_cast<PFN_vkDestroyInstance>(gipa(instance,"vkDestroyInstance"));
    auto enumerate=reinterpret_cast<PFN_vkEnumeratePhysicalDevices>(gipa(instance,"vkEnumeratePhysicalDevices"));
    auto props=reinterpret_cast<PFN_vkGetPhysicalDeviceProperties>(gipa(instance,"vkGetPhysicalDeviceProperties"));
    auto queues=reinterpret_cast<PFN_vkGetPhysicalDeviceQueueFamilyProperties>(gipa(instance,"vkGetPhysicalDeviceQueueFamilyProperties"));
    auto createDevice=reinterpret_cast<PFN_vkCreateDevice>(gipa(instance,"vkCreateDevice"));
    auto gdpa=reinterpret_cast<PFN_vkGetDeviceProcAddr>(gipa(instance,"vkGetDeviceProcAddr"));
    if(!destroyInstance||!enumerate||!props||!queues||!createDevice||!gdpa){ if(destroyInstance)destroyInstance(instance,nullptr); FreeLibrary(loader); return 4; }
    uint32_t n=0;
    vr=enumerate(instance,&n,nullptr);
    std::vector<VkPhysicalDevice> devices(n);
    VkPhysicalDevice pd{};
    if(vr==VK_SUCCESS && n && enumerate(instance,&n,devices.data())==VK_SUCCESS){
      for(uint32_t i=0;i<n;++i){
        VkPhysicalDeviceProperties p{}; props(devices[i],&p);
        std::cout<<"GPU: "<<p.deviceName<<" vendor=0x"<<std::hex<<p.vendorID<<std::dec<<"\n";
        if(!pd && p.vendorID==0x10de && p.apiVersion>=VK_API_VERSION_1_2) pd=devices[i];
      }
    }
    if(!pd){ std::cerr<<"No NVIDIA Vulkan 1.2 device\n"; destroyInstance(instance,nullptr); FreeLibrary(loader); return 5; }
    uint32_t count=0; queues(pd,&count,nullptr);
    std::vector<VkQueueFamilyProperties> q(count); queues(pd,&count,q.data());
    uint32_t family=UINT32_MAX;
    for(uint32_t i=0;i<count;++i) if(q[i].queueCount && (q[i].queueFlags&VK_QUEUE_GRAPHICS_BIT) && (q[i].queueFlags&VK_QUEUE_COMPUTE_BIT)){family=i;break;}
    if(family==UINT32_MAX){destroyInstance(instance,nullptr); FreeLibrary(loader); return 6;}
    float priority=1.f;
    VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qi.queueFamilyIndex=family; qi.queueCount=1; qi.pQueuePriorities=&priority;
    VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO}; di.queueCreateInfoCount=1; di.pQueueCreateInfos=&qi;
    VkDevice dev{}; vr=createDevice(pd,&di,nullptr,&dev);
    std::cout<<"vkCreateDevice: "<<vr<<" queueFamily="<<family<<"\n";
    if(vr!=VK_SUCCESS){destroyInstance(instance,nullptr); FreeLibrary(loader); return 7;}
    auto destroyDevice=reinterpret_cast<PFN_vkDestroyDevice>(gdpa(dev,"vkDestroyDevice"));
    std::error_code ec;
    auto dir=std::filesystem::temp_directory_path(ec)/L"FG-NGX-Probe";
    if(!ec)std::filesystem::create_directories(dir,ec);
    if(ec){std::cerr<<"Cannot create NGX data directory\n"; if(destroyDevice)destroyDevice(dev,nullptr); destroyInstance(instance,nullptr); FreeLibrary(loader); return 8;}
    // A new project identifier for this probe; not borrowed from any game.
    auto result=NVSDK_NGX_VULKAN_Init_with_ProjectID("04ac0e08-0d3c-42a4-a87b-47153a8218a6",
       NVSDK_NGX_ENGINE_TYPE_CUSTOM,"FGProbe-1",dir.c_str(),instance,pd,dev,gipa,gdpa);
    std::cout<<"NGX Vulkan Init: 0x"<<std::hex<<static_cast<uint32_t>(result)<<std::dec<<"\n";
    bool ok=NVSDK_NGX_SUCCEED(result);
    if(ok){
      auto shutdown=NVSDK_NGX_VULKAN_Shutdown1(dev);
      std::cout<<"NGX Shutdown: 0x"<<std::hex<<static_cast<uint32_t>(shutdown)<<std::dec<<"\n";
      ok=NVSDK_NGX_SUCCEED(shutdown);
    }
    if(destroyDevice)destroyDevice(dev,nullptr);
    destroyInstance(instance,nullptr); FreeLibrary(loader);
    std::cout<<(ok?"PASS: generic Vulkan NGX initialization and shutdown":"FAIL: generic Vulkan NGX initialization or shutdown")<<"\n";
    std::cout<<"Frame Warp feature availability and DraFG integration: NOT TESTED\n";
    return ok?0:9;
}
