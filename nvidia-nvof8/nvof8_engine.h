#pragma once
#include <windows.h>
#include <cstdint>
#include <string>
#include <filesystem>
// Owns one inference context on the capture CUDA context. Calls are ordered on the
// existing output stream. The bridge drains that stream before destroying this object.
class NvidiaNvof8Engine {
 using Create=void*(*)();
 using InitFn=int(*)(void*,const wchar_t*,int,int);
 using RunFn=int(*)(void*,const void*,size_t,const void*,size_t,int,int,void*,size_t,void*);
 using ErrorFn=const char*(*)(void*);
 using Destroy=void(*)(void*);
 HMODULE dll_{};void* instance_{};RunFn run_{};ErrorFn error_{};Destroy destroy_{};
 std::wstring failure_;
 void setError(const wchar_t* prefix) {
   failure_=prefix;
   if(error_&&instance_){const char* p=error_(instance_);if(p&&*p){
      int n=MultiByteToWideChar(CP_UTF8,0,p,-1,nullptr,0);
      if(n>1){std::wstring w(size_t(n),L'\0');MultiByteToWideChar(CP_UTF8,0,p,-1,w.data(),n);w.resize(size_t(n-1));failure_+=L": "+w;}
   }}
 }
public:
 bool Init(){
   wchar_t path[32768]{};DWORD n=GetModuleFileNameW(nullptr,path,32768);
   if(!n||n>=32768){failure_=L"NVIDIA NVOF: executable path unavailable";return false;}
   auto folder=std::filesystem::path(path).parent_path();
   dll_=LoadLibraryExW((folder/L"FG-NVIDIA-NVOF8.dll").c_str(),nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
   if(!dll_){failure_=L"NVIDIA NVOF: adapter/runtime DLL load failed, Windows error "+std::to_wstring(GetLastError());return false;}
   auto create=reinterpret_cast<Create>(GetProcAddress(dll_,"fg_nvof8_create"));
   auto init=reinterpret_cast<InitFn>(GetProcAddress(dll_,"fg_nvof8_init"));
   run_=reinterpret_cast<RunFn>(GetProcAddress(dll_,"fg_nvof8_enqueue"));
   error_=reinterpret_cast<ErrorFn>(GetProcAddress(dll_,"fg_nvof8_error"));
   destroy_=reinterpret_cast<Destroy>(GetProcAddress(dll_,"fg_nvof8_destroy"));
   if(!create||!init||!run_||!error_||!destroy_){failure_=L"NVIDIA NVOF adapter ABI mismatch";return false;}
   instance_=create();if(!instance_){failure_=L"NVIDIA NVOF context allocation failed";return false;}
   if(!init(instance_,(folder/L"nvidia-nvof-optical-flow.engine").c_str(),512,320)){setError(L"NVIDIA NVOF model initialization failed");return false;}
   return true;
 }
 bool Run(uint64_t a,size_t ap,uint64_t b,size_t bp,int w,int h,uint64_t out,size_t pitch,void* stream){
   if(!instance_||!run_||!run_(instance_,reinterpret_cast<const void*>(a),ap,reinterpret_cast<const void*>(b),bp,w,h,reinterpret_cast<void*>(out),pitch,stream)){
     setError(L"NVIDIA NVOF enqueue failed");return false;
   }return true;
 }
 const std::wstring& Error() const {return failure_;}
 void Shutdown(){
   if(instance_&&destroy_)destroy_(instance_);
   instance_=nullptr;run_=nullptr;error_=nullptr;destroy_=nullptr;
   if(dll_){FreeLibrary(dll_);dll_=nullptr;}
 }
};
