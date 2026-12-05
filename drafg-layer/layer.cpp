#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define VK_NO_PROTOTYPES
#include <windows.h>
#include <vulkan/vk_layer.h>
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cstring>
#include <mutex>
#include <unordered_map>
#include <vector>
#include <cwchar>

namespace {
struct Instance { VkInstance instance; PFN_vkGetInstanceProcAddr gipa; PFN_GetPhysicalDeviceProcAddr gpdpa; };
struct Device { PFN_vkGetDeviceProcAddr gdpa; };
std::mutex mu;
std::unordered_map<void*,Instance> instances;
std::unordered_map<void*,Device> devices;
template<class H> void* key(H h) { return h?*reinterpret_cast<void**>(h):nullptr; }
template<class H> Instance instance_data(H h){
    std::lock_guard<std::mutex> l(mu); auto it=instances.find(key(h));
    return it==instances.end()?Instance{}:it->second;
}
Device device_data(VkDevice h){
    std::lock_guard<std::mutex> l(mu); auto it=devices.find(key(h));
    return it==devices.end()?Device{}:it->second;
}
bool target(){
    wchar_t path[32768]{}, opt[8]{};
    const DWORD n=GetModuleFileNameW(nullptr,path,32768);
    if(!n || n>=32768 || GetEnvironmentVariableW(L"FG_LATEWARP_DRAFG_ENABLE",opt,8)!=1 || opt[0]!=L'1')return false;
    const wchar_t* slash=wcsrchr(path,L'\\');
    return _wcsicmp(slash?slash+1:path,L"drafg.exe")==0;
}
void note(const char* s){ OutputDebugStringA(s); }
constexpr const char* requirements[]={
    "VK_NVX_binary_import","VK_NVX_image_view_handle",
    "VK_KHR_buffer_device_address","VK_KHR_push_descriptor"
};
bool has(const std::vector<VkExtensionProperties>& p,const char* name){
    return std::any_of(p.begin(),p.end(),[&](const auto& x){return !strcmp(x.extensionName,name);});
}
bool listed(const std::vector<const char*>& p,const char* name){
    return std::any_of(p.begin(),p.end(),[&](const char* x){return !strcmp(x,name);});
}
template<class T> T* link(const void* p,VkStructureType type){
    auto cur=reinterpret_cast<const VkBaseInStructure*>(p);
    while(cur){
        if(cur->sType==type){
            auto t=reinterpret_cast<const T*>(cur);
            if(t->function==VK_LAYER_LINK_INFO)return const_cast<T*>(t);
        }
        cur=cur->pNext;
    }
    return nullptr;
}
}
extern "C" {
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fgGetInstanceProcAddr(VkInstance,const char*);
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fgGetDeviceProcAddr(VkDevice,const char*);
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fgGetPhysicalDeviceProcAddr(VkInstance,const char*);
VKAPI_ATTR VkResult VKAPI_CALL fgCreateInstance(const VkInstanceCreateInfo* ci,const VkAllocationCallbacks* a,VkInstance* out){
    auto c=link<VkLayerInstanceCreateInfo>(ci->pNext,VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO);
    if(!c || !c->u.pLayerInfo)return VK_ERROR_INITIALIZATION_FAILED;
    auto next=c->u.pLayerInfo;
    auto g=next->pfnNextGetInstanceProcAddr;
    auto pg=next->pfnNextGetPhysicalDeviceProcAddr;
    auto create=reinterpret_cast<PFN_vkCreateInstance>(g(nullptr,"vkCreateInstance"));
    if(!create)return VK_ERROR_INITIALIZATION_FAILED;
    c->u.pLayerInfo=next->pNext;
    auto r=create(ci,a,out);
    if(r==VK_SUCCESS){
        try { std::lock_guard<std::mutex> l(mu); instances.emplace(key(*out),Instance{*out,g,pg}); }
        catch(...){ auto d=reinterpret_cast<PFN_vkDestroyInstance>(g(*out,"vkDestroyInstance")); if(d)d(*out,a); *out=VK_NULL_HANDLE; return VK_ERROR_OUT_OF_HOST_MEMORY; }
    }
    return r;
}
VKAPI_ATTR void VKAPI_CALL fgDestroyInstance(VkInstance i,const VkAllocationCallbacks* a){
    if(!i)return;
    auto p=instance_data(i);
    auto d=p.gipa?reinterpret_cast<PFN_vkDestroyInstance>(p.gipa(i,"vkDestroyInstance")):nullptr;
    {std::lock_guard<std::mutex> l(mu);instances.erase(key(i));}
    if(d)d(i,a);
}
VKAPI_ATTR VkResult VKAPI_CALL fgCreateDevice(VkPhysicalDevice pd,const VkDeviceCreateInfo* ci,const VkAllocationCallbacks* a,VkDevice* out){
    auto c=link<VkLayerDeviceCreateInfo>(ci->pNext,VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO);
    if(!c || !c->u.pLayerInfo)return VK_ERROR_INITIALIZATION_FAILED;
    auto next=c->u.pLayerInfo;
    auto g=next->pfnNextGetInstanceProcAddr;
    auto gd=next->pfnNextGetDeviceProcAddr;
    auto inst=instance_data(pd);
    if(!inst.instance)return VK_ERROR_INITIALIZATION_FAILED;
    auto create=reinterpret_cast<PFN_vkCreateDevice>(g(inst.instance,"vkCreateDevice"));
    if(!create)return VK_ERROR_INITIALIZATION_FAILED;
    // Opt-in only, no modifications to unrelated apps or games.
    // The only mutation is the requested extension name array. No feature
    // chain modification, swapchain replacement, or frame interception.
    VkDeviceCreateInfo amended=*ci;
    std::vector<const char*> names;
    bool modified=false;
    if(target()){
        try {
            auto props=reinterpret_cast<PFN_vkGetPhysicalDeviceProperties>(g(inst.instance,"vkGetPhysicalDeviceProperties"));
            auto enumerate=reinterpret_cast<PFN_vkEnumerateDeviceExtensionProperties>(g(inst.instance,"vkEnumerateDeviceExtensionProperties"));
            VkPhysicalDeviceProperties gpu{};
            if(props)props(pd,&gpu);
            if(enumerate && gpu.vendorID==0x10de){
                uint32_t n=0;
                if(enumerate(pd,nullptr,&n,nullptr)==VK_SUCCESS && n<=4096){
                    std::vector<VkExtensionProperties> supported(n);
                    if(enumerate(pd,nullptr,&n,supported.data())==VK_SUCCESS){
                        supported.resize(n);
                        bool all=true;
                        for(auto name:requirements)all=all&&has(supported,name);
                        // Extension dependencies that are promoted to core 1.1/1.2
                        // still require the host to negotiate its actual API
                        // version and feature chain before using them.
                        if(all){
                            if(ci->enabledExtensionCount)names.assign(ci->ppEnabledExtensionNames,ci->ppEnabledExtensionNames+ci->enabledExtensionCount);
                            for(auto name:requirements)if(!listed(names,name))names.push_back(name);
                            amended.enabledExtensionCount=static_cast<uint32_t>(names.size());
                            amended.ppEnabledExtensionNames=names.data(); modified=true;
                        }
                    }
                }
            }
        } catch(...){return VK_ERROR_OUT_OF_HOST_MEMORY;}
    }
    c->u.pLayerInfo=next->pNext;
    VkResult r=create(pd,modified?&amended:ci,a,out);
    if(r==VK_SUCCESS){
        try{std::lock_guard<std::mutex> l(mu);devices.emplace(key(*out),Device{gd});}
        catch(...){auto d=reinterpret_cast<PFN_vkDestroyDevice>(gd(*out,"vkDestroyDevice"));if(d)d(*out,a);*out=VK_NULL_HANDLE;return VK_ERROR_OUT_OF_HOST_MEMORY;}
    }
    if(target()) note(modified && r==VK_SUCCESS?"FG device bridge: extension-enabled device created; no warp active.\n":"FG device bridge: extension preparation not completed; no warp active.\n");
    return r;
}
VKAPI_ATTR void VKAPI_CALL fgDestroyDevice(VkDevice dev,const VkAllocationCallbacks* a){
    if(!dev)return;
    auto p=device_data(dev);
    auto d=p.gdpa?reinterpret_cast<PFN_vkDestroyDevice>(p.gdpa(dev,"vkDestroyDevice")):nullptr;
    {std::lock_guard<std::mutex> l(mu);devices.erase(key(dev));}
    if(d)d(dev,a);
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fgGetDeviceProcAddr(VkDevice dev,const char* name){
    if(!name)return nullptr;
    if(!strcmp(name,"vkGetDeviceProcAddr"))return reinterpret_cast<PFN_vkVoidFunction>(fgGetDeviceProcAddr);
    if(!strcmp(name,"vkDestroyDevice"))return reinterpret_cast<PFN_vkVoidFunction>(fgDestroyDevice);
    auto p=device_data(dev);
    return p.gdpa?p.gdpa(dev,name):nullptr;
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fgGetInstanceProcAddr(VkInstance inst,const char* name){
    if(!name)return nullptr;
#define FG_ENTRY(n) if(!strcmp(name,"vk"#n))return reinterpret_cast<PFN_vkVoidFunction>(fg##n)
    FG_ENTRY(GetInstanceProcAddr);FG_ENTRY(GetDeviceProcAddr);FG_ENTRY(CreateInstance);FG_ENTRY(DestroyInstance);FG_ENTRY(CreateDevice);FG_ENTRY(DestroyDevice);
#undef FG_ENTRY
    auto p=instance_data(inst);
    return p.gipa?p.gipa(inst,name):nullptr;
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fgGetPhysicalDeviceProcAddr(VkInstance inst,const char* name){
    auto p=instance_data(inst);
    return p.gpdpa?p.gpdpa(inst,name):nullptr;
}
__declspec(dllexport) VKAPI_ATTR VkResult VKAPI_CALL vkNegotiateLoaderLayerInterfaceVersion(VkNegotiateLayerInterface* v){
    if(!v || v->sType!=LAYER_NEGOTIATE_INTERFACE_STRUCT || v->loaderLayerInterfaceVersion<2)return VK_ERROR_INITIALIZATION_FAILED;
    v->loaderLayerInterfaceVersion=2;v->pfnGetInstanceProcAddr=fgGetInstanceProcAddr;
    v->pfnGetDeviceProcAddr=fgGetDeviceProcAddr;v->pfnGetPhysicalDeviceProcAddr=fgGetPhysicalDeviceProcAddr;
    return VK_SUCCESS;
}
}
