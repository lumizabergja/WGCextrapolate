#pragma once
#include <cstdio>
#include <vector>
#include <cstring>
#include <algorithm>
// FutureNet V4 uses external, versioned weights. Keep native capture,
// direct stream, asynchronous scheduler and presenter exactly as in V1.
struct Neural{
 static constexpr int w=96,h=64,n=w*h;
 int W{},H{},stride{},pitch{},valid{},seen{};
 CUstream stream{};CUfunction copy{},down{},features{},conv{},maskFn{},scoreFn{},pickFn{},keepFn{},render{};
 CUdeviceptr frame[3]{},low[3]{},weights{},feat{},a{},b{},z{},mask{},scores{},motion{},keep{};
 void alloc(CUdeviceptr& p,size_t bytes){check(cuMemAlloc(&p,bytes));}
 void launch(CUfunction f,int count,void** args,CUstream s){check(cuLaunchKernel(f,(count+127)/128,1,1,128,1,1,0,s,args,nullptr));}
 void init(CUmodule module,CUstream work,int width,int height,int row,int out,int mode=1){
  (void)mode;W=width;H=height;stride=row;pitch=out;stream=work;
  if(W<96||H<64)throw std::runtime_error("FutureNet V4 needs at least 96x64 capture");
  auto get=[&](CUfunction& f,const char* name){check(cuModuleGetFunction(&f,module,name));};
  get(copy,"fnCopy");get(down,"fnDown");get(features,"fnFeatures");get(conv,"fnConv");get(maskFn,"fnMask");get(scoreFn,"fnGlobalScore");get(pickFn,"fnGlobalPick");get(keepFn,"fnKeepGlobal");get(render,"fnRenderGlobal");
  wchar_t path[32768]{};DWORD len=GetModuleFileNameW(nullptr,path,DWORD(sizeof(path)/sizeof(*path)));
  if(!len||len>=sizeof(path)/sizeof(*path))throw std::runtime_error("Cannot locate FutureNet V4 weights");
  std::wstring file(path,len);auto slash=file.find_last_of(L"\\/");file=file.substr(0,slash+1)+L"FutureNetV4.bin";
  FILE* f=_wfopen(file.c_str(),L"rb");if(!f)throw std::runtime_error("Missing FutureNetV4.bin beside FG.exe");
  char magic[8]{};unsigned count[2]{};std::vector<float> data(42688+41104);
  bool ok=fread(magic,1,8,f)==8&&memcmp(magic,"FNV4FP32",8)==0&&fread(count,4,2,f)==2&&count[0]==42688&&count[1]==41104&&fread(data.data(),4,data.size(),f)==data.size()&&fgetc(f)==EOF;fclose(f);
  if(!ok)throw std::runtime_error("Invalid FutureNetV4.bin");
  // Preserve the original weight file and transpose only the convolution
  // coefficients in memory for coalesced FP32 CUDA reads. Biases unchanged.
  auto transpose=[&](int off,int ci,int co,int side){
   int K=ci*side*side;std::vector<float> tmp(size_t(K)*co);
   for(int c=0;c<co;c++)for(int k=0;k<K;k++)tmp[size_t(k)*co+c]=data[off+size_t(c)*K+k];
   std::copy(tmp.begin(),tmp.end(),data.begin()+off);
  };
  {int o=42688;transpose(o,16,32,5);transpose(o+12832,32,32,3);transpose(o+22080,32,32,3);transpose(o+31328,32,32,3);transpose(o+40576,32,16,1);}
  alloc(weights,data.size()*sizeof(float));check(cuMemcpyHtoD(weights,data.data(),data.size()*sizeof(float)));
  for(auto& p:frame)alloc(p,size_t(W)*H*4);for(auto& p:low)alloc(p,n*3*sizeof(float));
  alloc(feat,n*16*sizeof(float));alloc(a,n*8*sizeof(float));alloc(b,n*8*sizeof(float));alloc(z,n*4*sizeof(float));alloc(mask,size_t(W)*H);alloc(scores,289*sizeof(float));alloc(motion,2*sizeof(float));alloc(keep,size_t(W)*H);
 }
 void layer(CUdeviceptr in,CUdeviceptr out,int iw,int ih,int ow,int oh,int ci,int co,int side,int step,int dilation,int wo,int bo,int act,CUstream s){
  void* args[]={&in,&out,&weights,&iw,&ih,&ow,&oh,&ci,&co,&side,&step,&dilation,&wo,&bo,&act};check(cuLaunchKernel(conv,(ow*oh+3)/4,1,1,128,1,1,0,s,args,nullptr));
 }
 void maskModel(CUstream s){
  float t=0;void* f[]={&low[0],&low[1],&low[2],&feat,&t};launch(features,n,f,s);
  int o=42688;layer(feat,a,w,h,w/2,h/2,16,32,5,2,1,o,o+12800,1,s);
  layer(a,b,w/2,h/2,w/2,h/2,32,32,3,1,1,o+12832,o+22048,1,s);
  layer(b,a,w/2,h/2,w/2,h/2,32,32,3,1,2,o+22080,o+31296,1,s);
  layer(a,b,w/2,h/2,w/2,h/2,32,32,3,1,4,o+31328,o+40544,1,s);
  layer(b,z,w/2,h/2,w/2,h/2,32,16,1,1,1,o+40576,o+41088,0,s);
 }
 void prepare(CUdeviceptr color,bool cont,double gap=0){
  (void)gap;if(!cont)seen=valid=0;
  std::swap(frame[0],frame[1]);std::swap(frame[1],frame[2]);std::swap(low[0],low[1]);std::swap(low[1],low[2]);
  void* c[]={&color,&stride,&frame[2],&W,&H};launch(copy,W*H,c,stream);
  void* d[]={&frame[2],&low[2],&W,&H};launch(down,n,d,stream);
  if(++seen<2){valid=1;return;}
  if(seen==2){
   // Bootstrap history from the preceding real frame; never read uninitialized data.
   void* bootCopy[]={&frame[1],&W,&frame[0],&W,&H};launch(copy,W*H,bootCopy,stream);
   void* bootDown[]={&frame[0],&low[0],&W,&H};launch(down,n,bootDown,stream);
  }
  seen=3;maskModel(stream);
  void* m[]={&frame[2],&low[2],&z,&mask,&W,&H};launch(maskFn,W*H,m,stream);
  // Three coarse-to-fine searches produce ONE vector, not a motion field.
  for(int stage=0;stage<3;stage++){
   int candidates=stage==0?289:stage==1?81:25;
   void* a[]={&low[1],&low[2],&frame[1],&frame[2],&mask,&motion,&scores,&W,&H,&stage};
   check(cuLaunchKernel(scoreFn,candidates,1,1,128,1,1,0,stream,a,nullptr));
   void* b[]={&scores,&motion,&W,&H,&stage};check(cuLaunchKernel(pickFn,1,1,1,1,1,1,0,stream,b,nullptr));
  }
  void* k[]={&frame[0],&frame[1],&frame[2],&mask,&motion,&keep,&W,&H};launch(keepFn,W*H,k,stream);valid=2;
 }
 bool motionValid()const{return valid>=2;}
 void renderScaled(CUdeviceptr color,CUdeviceptr dest,float t,bool,CUstream output){
  (void)color;void* r[]={&frame[2],&mask,&keep,&motion,&dest,&pitch,&W,&H,&t};launch(render,W*H,r,output);
 }
 void generate(CUdeviceptr color,CUdeviceptr dest,float t){renderScaled(color,dest,t,false,stream);}
 ~Neural(){if(stream)cuStreamSynchronize(stream);for(auto p:frame)if(p)cuMemFree(p);for(auto p:low)if(p)cuMemFree(p);for(auto p:{weights,feat,a,b,z,mask,scores,motion,keep})if(p)cuMemFree(p);}
};
