#include <windows.h>
#include <vulkan/vulkan.h>
#include <nvsdk_ngx_vk.h>
#include <iostream>
#include <vector>
#include <string>
#include <filesystem>
#include <cstdint>
#include <cstring>
#include <algorithm>

// Experimental creation test using the public generic NGX ABI.
// Feature ID from NVIDIA-RTX/Streamline_Sample/src/NGXWrapper.cpp.
// The two creation keys were independently found in the user's own
// StreamlineSample.exe and nvngx_latewarp.dll. No guessed private structs.
constexpr auto feature=NVSDK_NGX_Feature_Reserved15;
constexpr auto project="04ac0e08-0d3c-42a4-a87b-47153a8218a6";
bool report(const char* label,NVSDK_NGX_Result r){
    std::cout<<label<<": 0x"<<std::hex<<static_cast<uint32_t>(r)<<std::dec<<std::endl;
    return NVSDK_NGX_SUCCEED(r);
}
bool vkcheck(const char* label,VkResult r){
    std::cout<<label<<": "<<r<<std::endl;
    return r==VK_SUCCESS;
}
struct Scope {
    HMODULE loader{};
    VkInstance instance{};
    VkDevice device{};
    VkCommandPool pool{};
    PFN_vkGetInstanceProcAddr gipa{};
    PFN_vkGetDeviceProcAddr gdpa{};
    bool initialized{},submitted{};
    NVSDK_NGX_Handle* handle{};
    NVSDK_NGX_Parameter* params{};
    ~Scope(){
        if(device && submitted && gdpa){
            auto idle=reinterpret_cast<PFN_vkDeviceWaitIdle>(gdpa(device,"vkDeviceWaitIdle"));
            if(idle)idle(device);
        }
        if(handle)report("ReleaseFeature",NVSDK_NGX_VULKAN_ReleaseFeature(handle));
        if(params)report("DestroyParameters",NVSDK_NGX_VULKAN_DestroyParameters(params));
        if(initialized)report("NGX Shutdown",NVSDK_NGX_VULKAN_Shutdown1(device));
        if(device && gdpa){
            auto dp=reinterpret_cast<PFN_vkDestroyCommandPool>(gdpa(device,"vkDestroyCommandPool"));
            if(pool && dp)dp(device,pool,nullptr);
            auto dd=reinterpret_cast<PFN_vkDestroyDevice>(gdpa(device,"vkDestroyDevice"));
            if(dd)dd(device,nullptr);
        }
        if(instance && gipa){
            auto di=reinterpret_cast<PFN_vkDestroyInstance>(gipa(instance,"vkDestroyInstance"));
            if(di)di(instance,nullptr);
        }
        if(loader)FreeLibrary(loader);
    }
};
#define INSTANCE_FN(name) auto name=reinterpret_cast<PFN_##name>(s.gipa(s.instance,#name)); if(!name){std::cerr<<"Missing "<<#name<<"\n";return 2;}
#define DEVICE_FN(name) auto name=reinterpret_cast<PFN_##name>(s.gdpa(s.device,#name)); if(!name){std::cerr<<"Missing "<<#name<<"\n";return 2;}
bool validate_extensions(const std::vector<VkExtensionProperties>& supported,
                         VkExtensionProperties* req,uint32_t count,
                         std::vector<std::string>& names){
    if(count && !req)return false;
    for(uint32_t i=0;i<count;++i){
        const char* name=req[i].extensionName;
        bool ok=std::any_of(supported.begin(),supported.end(),[&](const auto& x){return std::strcmp(x.extensionName,name)==0;});
        std::cout<<"Required extension: "<<name<<" "<<(ok?"supported":"MISSING")<<std::endl;
        if(!ok)return false;
        if(std::find(names.begin(),names.end(),name)==names.end())names.emplace_back(name);
    }
    return true;
}
int main(){
    std::cout<<"FG native Vulkan LateWarp creation test (not frame evaluation)\n";
    wchar_t exe[32768]{};
    DWORD len=GetModuleFileNameW(nullptr,exe,32768);
    if(!len || len>=32768)return 1;
    auto folder=std::filesystem::path(exe).parent_path();
    std::error_code ec;
    if(!std::filesystem::is_regular_file(folder/L"nvngx_latewarp.dll",ec)){
        std::cerr<<"Place your original nvngx_latewarp.dll beside this exe.\n";return 1;
    }
    const auto data=std::filesystem::temp_directory_path(ec)/L"FG-LateWarp-Create";
    if(!ec)std::filesystem::create_directories(data,ec);
    if(ec){std::cerr<<"Cannot create NGX data directory\n";return 1;}
    const wchar_t* paths[]={folder.c_str()};
    NVSDK_NGX_FeatureCommonInfo common{};
    common.PathListInfo.Path=paths;common.PathListInfo.Length=1;
    NVSDK_NGX_FeatureDiscoveryInfo info{};
    info.SDKVersion=NVSDK_NGX_Version_API;
    info.FeatureID=feature;
    info.Identifier.IdentifierType=NVSDK_NGX_Application_Identifier_Type_Project_Id;
    info.Identifier.v.ProjectDesc.ProjectId=project;
    info.Identifier.v.ProjectDesc.EngineType=NVSDK_NGX_ENGINE_TYPE_CUSTOM;
    info.Identifier.v.ProjectDesc.EngineVersion="FGProbe-1";
    info.ApplicationDataPath=data.c_str();info.FeatureInfo=&common;
    Scope s; // common info and path strings outlive NGX shutdown
    s.loader=LoadLibraryExW(L"vulkan-1.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!s.loader)return 2;
    s.gipa=reinterpret_cast<PFN_vkGetInstanceProcAddr>(GetProcAddress(s.loader,"vkGetInstanceProcAddr"));
    if(!s.gipa)return 2;
    INSTANCE_FN(vkCreateInstance);
    INSTANCE_FN(vkEnumerateInstanceExtensionProperties);
    uint32_t count=0;
    if(!report("LateWarp instance extension query",NVSDK_NGX_VULKAN_GetFeatureInstanceExtensionRequirements(&info,&count,nullptr)))return 3;
    if(count>4096)return 3;
    std::vector<VkExtensionProperties> required(count);
    auto req=required.data();
    const uint32_t capacity=count;
    if(count && !report("LateWarp instance extension list",NVSDK_NGX_VULKAN_GetFeatureInstanceExtensionRequirements(&info,&count,&req)))return 3;
    if(req==required.data() && count>capacity)return 3;
    uint32_t total=0;
    if(!vkcheck("Instance extension count",vkEnumerateInstanceExtensionProperties(nullptr,&total,nullptr)))return 3;
    std::vector<VkExtensionProperties> supported(total);
    if(!vkcheck("Instance extension list",vkEnumerateInstanceExtensionProperties(nullptr,&total,supported.data())))return 3;
    supported.resize(total);
    std::vector<std::string> instanceNames;
    if(!validate_extensions(supported,req,count,instanceNames))return 3;
    std::vector<const char*> instancePtrs;
    for(const auto& n:instanceNames)instancePtrs.push_back(n.c_str());
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.pApplicationName="FG LateWarp Create";app.apiVersion=VK_API_VERSION_1_2;
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ci.pApplicationInfo=&app;ci.enabledExtensionCount=static_cast<uint32_t>(instancePtrs.size());ci.ppEnabledExtensionNames=instancePtrs.data();
    if(!vkcheck("vkCreateInstance",vkCreateInstance(&ci,nullptr,&s.instance)))return 3;
    INSTANCE_FN(vkEnumeratePhysicalDevices);INSTANCE_FN(vkGetPhysicalDeviceProperties);
    INSTANCE_FN(vkGetPhysicalDeviceQueueFamilyProperties);INSTANCE_FN(vkCreateDevice);
    INSTANCE_FN(vkEnumerateDeviceExtensionProperties);INSTANCE_FN(vkGetDeviceProcAddr);
    s.gdpa=vkGetDeviceProcAddr;
    total=0;
    if(!vkcheck("Physical device count",vkEnumeratePhysicalDevices(s.instance,&total,nullptr))||!total)return 4;
    std::vector<VkPhysicalDevice> devices(total);
    if(!vkcheck("Physical device list",vkEnumeratePhysicalDevices(s.instance,&total,devices.data())))return 4;
    VkPhysicalDevice pd{};
    for(uint32_t i=0;i<total;++i){VkPhysicalDeviceProperties p{};vkGetPhysicalDeviceProperties(devices[i],&p);
        std::cout<<"GPU: "<<p.deviceName<<std::endl;
        if(!pd && p.vendorID==0x10de && p.apiVersion>=VK_API_VERSION_1_2)pd=devices[i];}
    if(!pd)return 4;
    NVSDK_NGX_FeatureRequirement requirement{};
    if(!report("LateWarp GetFeatureRequirements",NVSDK_NGX_VULKAN_GetFeatureRequirements(s.instance,pd,&info,&requirement)))return 5;
    std::cout<<"FeatureSupported flags: "<<static_cast<unsigned>(requirement.FeatureSupported)<<std::endl;
    if(requirement.FeatureSupported!=0){std::cerr<<"Runtime reports unsupported feature; stopping.\n";return 5;}
    count=0;
    if(!report("LateWarp device extension query",NVSDK_NGX_VULKAN_GetFeatureDeviceExtensionRequirements(s.instance,pd,&info,&count,nullptr)))return 5;
    if(count>4096)return 5;
    required.resize(count);req=required.data();
    const uint32_t deviceCapacity=count;
    if(count && !report("LateWarp device extension list",NVSDK_NGX_VULKAN_GetFeatureDeviceExtensionRequirements(s.instance,pd,&info,&count,&req)))return 5;
    if(req==required.data() && count>deviceCapacity)return 5;
    total=0;
    if(!vkcheck("Device extension count",vkEnumerateDeviceExtensionProperties(pd,nullptr,&total,nullptr)))return 5;
    supported.resize(total);
    if(!vkcheck("Device extension list",vkEnumerateDeviceExtensionProperties(pd,nullptr,&total,supported.data())))return 5;
    supported.resize(total);
    std::vector<std::string> deviceNames;
    if(!validate_extensions(supported,req,count,deviceNames))return 5;
    std::vector<const char*> devicePtrs;
    for(const auto& n:deviceNames)devicePtrs.push_back(n.c_str());
    total=0;vkGetPhysicalDeviceQueueFamilyProperties(pd,&total,nullptr);
    std::vector<VkQueueFamilyProperties> queues(total);vkGetPhysicalDeviceQueueFamilyProperties(pd,&total,queues.data());
    uint32_t family=UINT32_MAX;
    for(uint32_t i=0;i<total;++i)if(queues[i].queueCount && (queues[i].queueFlags&VK_QUEUE_COMPUTE_BIT) && (queues[i].queueFlags&VK_QUEUE_GRAPHICS_BIT)){family=i;break;}
    if(family==UINT32_MAX)return 6;
    float priority=1.f;
    VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};qi.queueFamilyIndex=family;qi.queueCount=1;qi.pQueuePriorities=&priority;
    VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    di.queueCreateInfoCount=1;di.pQueueCreateInfos=&qi;di.enabledExtensionCount=static_cast<uint32_t>(devicePtrs.size());di.ppEnabledExtensionNames=devicePtrs.data();
    if(!vkcheck("vkCreateDevice",vkCreateDevice(pd,&di,nullptr,&s.device)))return 6;
    if(!report("NGX Vulkan Init",NVSDK_NGX_VULKAN_Init_with_ProjectID(project,NVSDK_NGX_ENGINE_TYPE_CUSTOM,"FGProbe-1",data.c_str(),s.instance,pd,s.device,s.gipa,s.gdpa,&common)))return 7;
    s.initialized=true;
    if(!report("AllocateParameters",NVSDK_NGX_VULKAN_AllocateParameters(&s.params))||!s.params)return 7;
    DEVICE_FN(vkGetDeviceQueue);DEVICE_FN(vkCreateCommandPool);DEVICE_FN(vkAllocateCommandBuffers);
    DEVICE_FN(vkBeginCommandBuffer);DEVICE_FN(vkEndCommandBuffer);DEVICE_FN(vkQueueSubmit);DEVICE_FN(vkQueueWaitIdle);
    VkQueue queue{};vkGetDeviceQueue(s.device,family,0,&queue);
    VkCommandPoolCreateInfo pi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};pi.queueFamilyIndex=family;
    if(!vkcheck("vkCreateCommandPool",vkCreateCommandPool(s.device,&pi,nullptr,&s.pool)))return 8;
    VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};ai.commandPool=s.pool;ai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;ai.commandBufferCount=1;
    VkCommandBuffer cmd{};
    if(!vkcheck("vkAllocateCommandBuffers",vkAllocateCommandBuffers(s.device,&ai,&cmd)))return 8;
    VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};bi.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    if(!vkcheck("vkBeginCommandBuffer",vkBeginCommandBuffer(cmd,&bi)))return 8;
    s.params->Set("Latewarp.Output.Width",1920u);s.params->Set("Latewarp.Output.Height",1080u);
    if(!report("Native LateWarp CreateFeature",NVSDK_NGX_VULKAN_CreateFeature(cmd,feature,s.params,&s.handle))||!s.handle)return 9;
    if(!vkcheck("vkEndCommandBuffer",vkEndCommandBuffer(cmd)))return 9;
    VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};si.commandBufferCount=1;si.pCommandBuffers=&cmd;
    if(!vkcheck("vkQueueSubmit",vkQueueSubmit(queue,1,&si,VK_NULL_HANDLE)))return 9;
    s.submitted=true;
    if(!vkcheck("vkQueueWaitIdle",vkQueueWaitIdle(queue)))return 9;
    s.submitted=false;
    std::cout<<"PASS: native LateWarp feature creation and GPU submission completed.\n";
    std::cout<<"Frame evaluation, latency, and DraFG integration NOT TESTED.\n";
    return 0;
}
