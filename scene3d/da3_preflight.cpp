// Native Windows DA3 multiview model contract test. Not a presenter.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#define ORT_API_MANUAL_INIT
#include <onnxruntime_cxx_api.h>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <vector>
#include <array>
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <string>
#include <memory>
#include <iterator>
namespace fs=std::filesystem;
static void require(bool condition,const char* msg){if(!condition)throw std::runtime_error(msg);}
static size_t count(const std::vector<int64_t>& shape){
    size_t n=1; for(auto d:shape){require(d>0&&d<=4096,"invalid/static extent required");require(n<=100000000/size_t(d),"tensor too large");n*=size_t(d);}return n;
}
// Load the packaged runtime explicitly, after the pure math test. Keep the
// library resident for all ORT objects. Never substitute a system ORT DLL.
static void initOrt(){
    wchar_t exe[32768]{};
    DWORD n=GetModuleFileNameW(nullptr,exe,DWORD(std::size(exe)));
    require(n>0&&n<std::size(exe),"cannot resolve executable path");
    auto dll=fs::path(exe).parent_path()/L"onnxruntime.dll";
    require(fs::is_regular_file(dll),"onnxruntime.dll missing beside executable");
    HMODULE h=LoadLibraryExW(dll.c_str(),nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if(!h){
        auto error=GetLastError();
        throw std::runtime_error("Cannot load packaged onnxruntime.dll or one of its dependencies; Win32 error "+std::to_string(error));
    }
    using GetBase=const OrtApiBase* (ORT_API_CALL*)();
    auto getBase=reinterpret_cast<GetBase>(GetProcAddress(h,"OrtGetApiBase"));
    require(getBase!=nullptr,"OrtGetApiBase export absent");
    const auto* base=getBase();
    require(base!=nullptr,"OrtGetApiBase returned null");
    const auto* api=base->GetApi(ORT_API_VERSION);
    require(api!=nullptr,"ORT API version mismatch");
    Ort::InitApi(api);
    std::cout<<"Loaded packaged ONNX Runtime "<<base->GetVersionString()<<"\n";
}
int wmain(int argc,wchar_t** argv){
 try{
    if(argc==2&&std::wstring(argv[1])==L"--selftest"){
        require(count({2,3,504,504})==1524096,"shape test failed");
        bool bad=false;try{count({2,-1,504,504});}catch(...){bad=true;}
        require(bad,"dynamic shape rejection failed");
        std::cout<<"Scene3D shape tests PASS\n";return 0;
    }
    if(argc==2&&std::wstring(argv[1])==L"--runtime"){initOrt();return 0;}
    if(argc==2&&std::wstring(argv[1])==L"--providers"){
        initOrt();
        const auto providers=Ort::GetAvailableProviders();
        for(const auto& p:providers)std::cout<<p<<"\n";
        require(std::find(providers.begin(),providers.end(),"TensorrtExecutionProvider")!=providers.end(),"TensorRT provider absent");
        return 0;
    }
    require(argc==4,"usage: DA3-Preflight.exe multiview.onnx normalized_nchw_f32.bin output_directory");
    const fs::path model(argv[1]),input(argv[2]),out(argv[3]);
    require(fs::is_regular_file(model),"missing model");
    initOrt();
    Ort::Env env(ORT_LOGGING_LEVEL_WARNING,"FG-DA3");
    Ort::SessionOptions opt;
    opt.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);
    opt.AddConfigEntry("session.disable_cpu_ep_fallback","1");
    const auto& api=Ort::GetApi();
    OrtTensorRTProviderOptionsV2* raw=nullptr;
    Ort::ThrowOnError(api.CreateTensorRTProviderOptions(&raw));
    auto release=[&api](OrtTensorRTProviderOptionsV2* p){api.ReleaseTensorRTProviderOptions(p);};
    std::unique_ptr<OrtTensorRTProviderOptionsV2,decltype(release)> trt(raw,release);
    const char* keys[]={"device_id","trt_fp16_enable","trt_max_workspace_size","trt_engine_cache_enable","trt_engine_cache_path"};
    const char* values[]={"0","1","1073741824","1","trt_engine_cache"};
    Ort::ThrowOnError(api.UpdateTensorRTProviderOptions(raw,keys,values,5));
    opt.AppendExecutionProvider_TensorRT_V2(*raw);
    Ort::Session session(env,model.c_str(),opt);
    require(session.GetInputCount()==1,"expected one image input");
    Ort::AllocatorWithDefaultOptions alloc;
    auto name=session.GetInputNameAllocated(0,alloc);
    auto info=session.GetInputTypeInfo(0).GetTensorTypeAndShapeInfo();
    auto shape=info.GetShape();
    require(info.GetElementType()==ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,"expected FP32 image input; TensorRT FP16 execution");
    require((shape.size()==5&&shape[0]==1&&shape[1]==2&&shape[2]==3)||(shape.size()==4&&shape[0]==2&&shape[1]==3),"expected fixed 1x2x3xHxW DA3 input or explicit squeezed adapter");
    const auto height=shape[shape.size()-2],width=shape.back();
    auto n=count(shape);
    require(fs::file_size(input)==n*sizeof(float),"input byte count mismatch");
    std::vector<float> pixels(n);
    std::ifstream f(input,std::ios::binary);
    require(bool(f.read(reinterpret_cast<char*>(pixels.data()),n*sizeof(float))),"input read failed");
    require(std::all_of(pixels.begin(),pixels.end(),[](float x){return std::isfinite(x);}),"nonfinite input");
    auto mem=Ort::MemoryInfo::CreateCpu(OrtArenaAllocator,OrtMemTypeDefault);
    auto tensor=Ort::Value::CreateTensor<float>(mem,pixels.data(),n,shape.data(),shape.size());
    const char* inputName=name.get();
    std::array<const char*,4> names={"depth","confidence","extrinsics","intrinsics"};
    std::vector<std::string> available;
    for(size_t i=0;i<session.GetOutputCount();++i){auto p=session.GetOutputNameAllocated(i,alloc);available.emplace_back(p.get());}
    for(auto p:names)require(std::find(available.begin(),available.end(),p)!=available.end(),"model missing required scene output");
    auto outputs=session.Run(Ort::RunOptions{nullptr},&inputName,&tensor,1,names.data(),names.size());
    const std::array<std::vector<int64_t>,4> expected={std::vector<int64_t>{2,1,height,width},std::vector<int64_t>{2,1,height,width},std::vector<int64_t>{2,3,4},std::vector<int64_t>{2,3,3}};
    for(size_t i=0;i<outputs.size();++i){
       auto t=outputs[i].GetTensorTypeAndShapeInfo();
       require(t.GetElementType()==ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,"expected FP32 output");
       auto actual=t.GetShape();
       if(actual.size()>expected[i].size()&&actual.front()==1)actual.erase(actual.begin());
       bool compatible=actual==expected[i];
       if(i<2){compatible=compatible||actual==std::vector<int64_t>{2,height,width}||actual==std::vector<int64_t>{1,2,height,width}||actual==std::vector<int64_t>{1,2,1,height,width};}
       require(compatible,"scene output shape mismatch (requires named DA3 export adapter)");
       auto len=t.GetElementCount();
       auto* data=outputs[i].GetTensorData<float>();
       require(std::all_of(data,data+len,[](float x){return std::isfinite(x);}),"nonfinite scene output");
    }
    fs::create_directories(out);
    std::ofstream manifest(out/"SCENE-CONTRACT.txt");
    require(bool(manifest),"manifest open failed");
    manifest<<"Two-view estimated scene; not native game depth, not calibrated NGX input.\n";
    for(size_t i=0;i<outputs.size();++i){
       auto t=outputs[i].GetTensorTypeAndShapeInfo();
       std::ofstream file(out/(std::string(names[i])+".f32"),std::ios::binary);
       require(bool(file.write(reinterpret_cast<const char*>(outputs[i].GetTensorData<float>()),t.GetElementCount()*sizeof(float))),"output write failed");
       manifest<<names[i];for(auto d:t.GetShape())manifest<<" "<<d;manifest<<"\n";
    }
    require(bool(manifest),"manifest write failed");
    std::cout<<"DA3 TensorRT scene inference completed; outputs are estimates.\n";return 0;
 }catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
