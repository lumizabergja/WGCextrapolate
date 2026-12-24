#include <NvInfer.h>
#include <cuda.h>
#include <cuda_runtime_api.h>
#include <windows.h>
#include <fstream>
#include <filesystem>
#include <vector>
#include <memory>
#include <cstring>
struct Logger: nvinfer1::ILogger {void log(Severity s,const char* msg) noexcept override {if(s<=Severity::kWARNING)OutputDebugStringA(msg);}};
struct State {Logger logger;std::unique_ptr<nvinfer1::IRuntime> runtime;std::unique_ptr<nvinfer1::ICudaEngine> engine;std::unique_ptr<nvinfer1::IExecutionContext> context;};
extern "C" __declspec(dllexport) void* r6Open(const wchar_t* path){try{auto s=std::make_unique<State>();std::ifstream f(std::filesystem::path(path),std::ios::binary);if(!f)return nullptr;std::vector<char> bytes((std::istreambuf_iterator<char>(f)),{});s->runtime.reset(nvinfer1::createInferRuntime(s->logger));if(!s->runtime)return nullptr;s->engine.reset(s->runtime->deserializeCudaEngine(bytes.data(),bytes.size()));if(!s->engine)return nullptr;
 const char* names[]={"input","protection_logits","reconstruction"};for(int i=0;i<3;++i){auto d=s->engine->getTensorShape(names[i]);if(d.nbDims!=4||d.d[0]!=1||d.d[1]!=(i?3:7)||d.d[2]!=144||d.d[3]!=256||s->engine->getTensorDataType(names[i])!=nvinfer1::DataType::kHALF||s->engine->getTensorFormat(names[i])!=nvinfer1::TensorFormat::kLINEAR)return nullptr;}
 s->context.reset(s->engine->createExecutionContext());return s->context?s.release():nullptr;}catch(...){return nullptr;}}
extern "C" __declspec(dllexport) int r6Run(void* p,CUdeviceptr in,CUdeviceptr mask,CUdeviceptr res,CUstream stream){auto& c=*static_cast<State*>(p)->context;return c.setTensorAddress("input",reinterpret_cast<void*>(in))&&c.setTensorAddress("protection_logits",reinterpret_cast<void*>(mask))&&c.setTensorAddress("reconstruction",reinterpret_cast<void*>(res))&&c.enqueueV3(reinterpret_cast<cudaStream_t>(stream));}
extern "C" __declspec(dllexport) void r6Close(void* p){delete static_cast<State*>(p);}
