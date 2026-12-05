// Official NVIDIA NVOF 1.0 adapter; standalone compile target, not integrated FG.
#include <NvInfer.h>
#include <NvInferPlugin.h>
#include <cuda_runtime.h>
#include <cuda_fp16.h>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <filesystem>
#include <memory>
#include <string>
#include <vector>
namespace fg {
struct Logger : nvinfer1::ILogger {
 std::string last;
 void log(Severity s,const char* m) noexcept override {if(s<=Severity::kWARNING){try{last=m;}catch(...){}}}
};
template<class T> __device__ T scalar(float v){return T(v);}
template<> __device__ __half scalar<__half>(float v){return __float2half(v);}
__device__ float channel(const unsigned char* p,size_t pitch,int w,int h,float x,float y,int c){
 x=fminf(fmaxf(x,0),w-1.f);y=fminf(fmaxf(y,0),h-1.f);
 int x0=int(x),y0=int(y),x1=min(x0+1,w-1),y1=min(y0+1,h-1);
 float a=x-x0,b=y-y0;
 float q00=p[size_t(y0)*pitch+4*x0+c],q10=p[size_t(y0)*pitch+4*x1+c];
 float q01=p[size_t(y1)*pitch+4*x0+c],q11=p[size_t(y1)*pitch+4*x1+c];
 return (q00+(q10-q00)*a)*(1-b)+(q01+(q11-q01)*a)*b;
}
template<class T> __global__ void input6(const unsigned char* a,size_t ap,const unsigned char* b,size_t bp,int w,int h,int mw,int mh,T* out){
 int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
 if(x>=mw||y>=mh)return;
 float sx=(x+.5f)*w/mw-.5f,sy=(y+.5f)*h/mh-.5f;
 size_t i=size_t(y)*mw+x,n=size_t(mw)*mh;
 for(int c=0;c<3;++c){out[c*n+i]=scalar<T>(channel(a,ap,w,h,sx,sy,2-c));out[(c+3)*n+i]=scalar<T>(channel(b,bp,w,h,sx,sy,2-c));}
}
__device__ float sample(const float* p,int w,int h,float x,float y){
 x=fminf(fmaxf(x,0),w-1.f);y=fminf(fmaxf(y,0),h-1.f);
 int x0=int(x),y0=int(y),x1=min(x0+1,w-1),y1=min(y0+1,h-1);
 float a=x-x0,b=y-y0;
 return (p[y0*w+x0]*(1-a)+p[y0*w+x1]*a)*(1-b)+(p[y1*w+x0]*(1-a)+p[y1*w+x1]*a)*b;
}
__device__ short fixed5(float v){if(!isfinite(v))return 0;return short(__float2int_rn(fminf(fmaxf(v*32.f,-32768.f),32767.f)));}
__global__ void pack8(const float* flow,int mw,int mh,int w,int h,short2* dst,size_t pitch,int gw,int gh){
 int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
 if(x>=gw||y>=gh)return;
 float sx=(8*x+min(8,w-8*x)*.5f)*mw/w-.5f,sy=(8*y+min(8,h-8*y)*.5f)*mh/h-.5f;
 float u=sample(flow,mw,mh,sx,sy)*w/mw,v=sample(flow+size_t(mw)*mh,mw,mh,sx,sy)*h/mh;
 reinterpret_cast<short2*>(reinterpret_cast<char*>(dst)+size_t(y)*pitch)[x]=make_short2(fixed5(u),fixed5(v));
}
class NvidiaNvof8 {
 Logger log_;
 std::unique_ptr<nvinfer1::IRuntime> runtime_;
 std::unique_ptr<nvinfer1::ICudaEngine> engine_;
 std::unique_ptr<nvinfer1::IExecutionContext> context_;
 void* input_{};float* output_{};std::string in_,out_;int mw_{},mh_{};bool half_{},ready_{};
public:
 std::string error;
 ~NvidiaNvof8(){context_.reset();if(input_)cudaFree(input_);if(output_)cudaFree(output_);}
 bool init(const wchar_t* path,int mw,int mh){
  auto fail=[&](const char* msg){error=std::string(msg)+" | "+log_.last;return false;};
  if(runtime_)return fail("Use a fresh adapter");
  if(!path||mw<256||mh<256||mw>1920||mh>1088||mw%64||mh%64)return fail("Invalid model profile");
  mw_=mw;mh_=mh;
  if(!initLibNvInferPlugins(&log_,""))return fail("TensorRT plugins unavailable");
  runtime_.reset(nvinfer1::createInferRuntime(log_));if(!runtime_)return fail("TensorRT runtime failed");
  runtime_->setEngineHostCodeAllowed(false);
  std::ifstream f(std::filesystem::path(path),std::ios::binary|std::ios::ate);if(!f||f.tellg()<=0)return fail("Official NVIDIA engine missing");
  auto n=static_cast<size_t>(f.tellg());std::vector<char> bytes(n);f.seekg(0);
  if(!f.read(bytes.data(),static_cast<std::streamsize>(n)))return fail("Engine read failed");
  engine_.reset(runtime_->deserializeCudaEngine(bytes.data(),bytes.size()));
  if(!engine_)return fail("Engine deserialize failed: verify Windows engine and model plugins");
  if(engine_->getNbIOTensors()!=2)return fail("Expected one input and one output");
  for(int i=0;i<2;++i){const char* name=engine_->getIOTensorName(i);
   if(engine_->getTensorFormat(name)!=nvinfer1::TensorFormat::kLINEAR)return fail("Expected linear tensors");
   if(engine_->getTensorIOMode(name)==nvinfer1::TensorIOMode::kINPUT)in_=name;
   else if(engine_->getTensorIOMode(name)==nvinfer1::TensorIOMode::kOUTPUT)out_=name;
  }
  if(in_.empty()||out_.empty())return fail("Missing tensor names");
  auto t=engine_->getTensorDataType(in_.c_str());half_=t==nvinfer1::DataType::kHALF;
  if(!half_&&t!=nvinfer1::DataType::kFLOAT)return fail("Unsupported input type");
  if(engine_->getTensorDataType(out_.c_str())!=nvinfer1::DataType::kFLOAT)return fail("Expected FP32 output");
  context_.reset(engine_->createExecutionContext());if(!context_)return fail("Context creation failed");
  if(!context_->setInputShape(in_.c_str(),nvinfer1::Dims4(1,6,mh,mw)))return fail("Input shape rejected");
  auto d=context_->getTensorShape(out_.c_str());
  if(d.nbDims!=4||d.d[0]!=1||d.d[1]!=2||d.d[2]!=mh||d.d[3]!=mw)return fail("Unexpected flow shape");
  if(cudaMalloc(&input_,size_t(6)*mw*mh*(half_?2:4))!=cudaSuccess||cudaMalloc(reinterpret_cast<void**>(&output_),size_t(2)*mw*mh*sizeof(float))!=cudaSuccess)return fail("GPU allocation failed");
  if(!context_->setTensorAddress(in_.c_str(),input_)||!context_->setTensorAddress(out_.c_str(),output_))return fail("Tensor binding failed");
  return ready_=true;
 }
 bool enqueue(const void* a,size_t ap,const void* b,size_t bp,int w,int h,void* grid,size_t pitch,cudaStream_t stream){
  if(!ready_||!a||!b||!grid||w<=0||h<=0||ap<size_t(w)*4||bp<size_t(w)*4)return false;
  int gw=(w+7)/8,gh=(h+7)/8;if(pitch<size_t(gw)*sizeof(short2)||pitch%alignof(short2))return false;
  dim3 block(16,16),g((mw_+15)/16,(mh_+15)/16);
  auto aa=static_cast<const unsigned char*>(a),bb=static_cast<const unsigned char*>(b);
  if(half_)input6<<<g,block,0,stream>>>(aa,ap,bb,bp,w,h,mw_,mh_,static_cast<__half*>(input_));
  else input6<<<g,block,0,stream>>>(aa,ap,bb,bp,w,h,mw_,mh_,static_cast<float*>(input_));
  if(cudaPeekAtLastError()!=cudaSuccess||!context_->enqueueV3(stream))return false;
  pack8<<<dim3((gw+15)/16,(gh+15)/16),block,0,stream>>>(output_,mw_,mh_,w,h,static_cast<short2*>(grid),pitch,gw,gh);
  return cudaPeekAtLastError()==cudaSuccess;
 }
};
}
#define EXPORT extern "C" __declspec(dllexport)
// Caller must provide the same current CUDA context and ordered stream; drain before destruction.
// Engine must be official NVIDIA NVOF 1.0. Model-specific trusted plugins must be registered beforehand.
EXPORT fg::NvidiaNvof8* fg_nvof8_create(){try{return new fg::NvidiaNvof8();}catch(...){return nullptr;}}
EXPORT int fg_nvof8_init(fg::NvidiaNvof8* p,const wchar_t* path,int w,int h){try{return p&&p->init(path,w,h);}catch(...){return 0;}}
EXPORT int fg_nvof8_enqueue(fg::NvidiaNvof8* p,const void* a,size_t ap,const void* b,size_t bp,int w,int h,void* grid,size_t pitch,cudaStream_t stream){try{return p&&p->enqueue(a,ap,b,bp,w,h,grid,pitch,stream);}catch(...){return 0;}}
EXPORT const char* fg_nvof8_error(fg::NvidiaNvof8* p){return p?p->error.c_str():"Null adapter";}
EXPORT void fg_nvof8_destroy(fg::NvidiaNvof8* p){delete p;}
