#pragma once
#include "NvInfer.h"
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>
struct FSLog final:nvinfer1::ILogger{
 void log(Severity s,const char* m) noexcept override{if(s<=Severity::kWARNING)OutputDebugStringA(m);}
};
struct FlowSeekEngine{
 FSLog log;HMODULE dll{};nvinfer1::IRuntime* rt{};nvinfer1::ICudaEngine* eng{};nvinfer1::IExecutionContext* ctx{};
 std::string names[2],out;uint64_t input[2]{},output{};int inHalf[2]{},outHalf{},inter{};
 bool Init(){
  wchar_t p[32768]{};auto n=GetModuleFileNameW(nullptr,p,32768);if(!n||n>=32768)return false;
  auto dir=std::filesystem::path(p).parent_path();
  dll=LoadLibraryExW((dir/L"nvinfer_10.dll").c_str(),nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
  if(!dll)return false;
  using Create=void*(*)(void*,int32_t);
  auto create=reinterpret_cast<Create>(GetProcAddress(dll,"createInferRuntime_INTERNAL"));
  if(!create)return false;
  rt=static_cast<nvinfer1::IRuntime*>(create(&log,NV_TENSORRT_VERSION));if(!rt)return false;
  std::ifstream f(dir/L"flowseek-t.engine",std::ios::binary|std::ios::ate);if(!f)return false;
  auto size=f.tellg();if(size<=0)return false;std::vector<char> data(static_cast<size_t>(size));
  f.seekg(0);if(!f.read(data.data(),static_cast<std::streamsize>(data.size())))return false;
  eng=rt->deserializeCudaEngine(data.data(),data.size());if(!eng||eng->getNbIOTensors()!=3)return false;
  std::ifstream order(dir/L"flowseek-inputs.txt");if(!(order>>names[0]>>names[1])||names[0]==names[1])return false;
  int ni=0,no=0;
  for(int i=0;i<3;++i){
   const char* name=eng->getIOTensorName(i);auto d=eng->getTensorShape(name);auto t=eng->getTensorDataType(name);
   if(t!=nvinfer1::DataType::kHALF&&t!=nvinfer1::DataType::kFLOAT)return false;
   if(eng->getTensorFormat(name)!=nvinfer1::TensorFormat::kLINEAR||d.nbDims!=4||d.d[0]!=1)return false;
   int half=t==nvinfer1::DataType::kHALF;
   if(eng->getTensorIOMode(name)==nvinfer1::TensorIOMode::kINPUT){
    int j=names[0]==name?0:names[1]==name?1:-1;
    if(j<0||d.d[1]!=3||d.d[2]!=270||d.d[3]!=480)return false;
    inHalf[j]=half;++ni;
   }else{
    if(no++)return false;
    if(d.d[1]==2&&d.d[2]==270&&d.d[3]==480)inter=0;
    else if(d.d[1]==270&&d.d[2]==480&&d.d[3]==2)inter=1;else return false;
    out=name;outHalf=half;
   }
  }
  if(ni!=2||no!=1)return false;ctx=eng->createExecutionContext();return ctx!=nullptr;
 }
 template<class Alloc>bool Allocate(Alloc a){
  for(int i=0;i<2;++i)if(a(&input[i],480ull*270*3*(inHalf[i]?2:4)))return false;
  if(a(&output,480ull*270*2*(outHalf?2:4)))return false;
  return ctx->setTensorAddress(names[0].c_str(),reinterpret_cast<void*>(input[0]))&&ctx->setTensorAddress(names[1].c_str(),reinterpret_cast<void*>(input[1]))&&ctx->setTensorAddress(out.c_str(),reinterpret_cast<void*>(output));
 }
 bool Run(void* stream){return ctx->enqueueV3(reinterpret_cast<cudaStream_t>(stream));}
 template<class Free>void Shutdown(Free f){
  delete ctx;delete eng;delete rt;ctx=nullptr;eng=nullptr;rt=nullptr;
  for(auto& p:input)if(p){f(p);p=0;}if(output){f(output);output=0;}if(dll){FreeLibrary(dll);dll=nullptr;}
 }
};
