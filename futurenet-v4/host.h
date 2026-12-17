#pragma once
#include <cstdio>
#include <vector>
#include <cstring>
// FutureNet V4 uses external, versioned weights. Keep native capture,
// direct stream, asynchronous scheduler and presenter exactly as in V1.
struct Neural{
 static constexpr int w=96,h=64,n=w*h;
 int W{},H{},stride{},pitch{},valid{},seen{};
 CUstream stream{};CUfunction copy{},down{},features{},conv{},maskFn{},render{};
 CUdeviceptr frame[3]{},low[3]{},weights{},feat{},a{},b{},z{},mask{};
 void alloc(CUdeviceptr& p,size_t bytes){check(cuMemAlloc(&p,bytes));}
 void launch(CUfunction f,int count,void** args,CUstream s){check(cuLaunchKernel(f,(count+127)/128,1,1,128,1,1,0,s,args,nullptr));}
 void init(CUmodule module,CUstream work,int width,int height,int row,int out,int mode=1){
  (void)mode;W=width;H=height;stride=row;pitch=out;stream=work;
  if(W<96||H<64)throw std::runtime_error("FutureNet V4 needs at least 96x64 capture");
  auto get=[&](CUfunction& f,const char* name){check(cuModuleGetFunction(&f,module,name));};
  get(copy,"fnCopy");get(down,"fnDown");get(features,"fnFeatures");get(conv,"fnConv");get(maskFn,"fnMask");get(render,"fnRender");
  wchar_t path[32768]{};DWORD len=GetModuleFileNameW(nullptr,path,DWORD(sizeof(path)/sizeof(*path)));
  if(!len||len>=sizeof(path)/sizeof(*path))throw std::runtime_error("Cannot locate FutureNet V4 weights");
  std::wstring file(path,len);auto slash=file.find_last_of(L"\\/");file=file.substr(0,slash+1)+L"FutureNetV4.bin";
  FILE* f=_wfopen(file.c_str(),L"rb");if(!f)throw std::runtime_error("Missing FutureNetV4.bin beside FG.exe");
  char magic[8]{};unsigned count[2]{};std::vector<float> data(42688+41104);
  bool ok=fread(magic,1,8,f)==8&&memcmp(magic,"FNV4FP32",8)==0&&fread(count,4,2,f)==2&&count[0]==42688&&count[1]==41104&&fread(data.data(),4,data.size(),f)==data.size()&&fgetc(f)==EOF;fclose(f);
  if(!ok)throw std::runtime_error("Invalid FutureNetV4.bin");
  alloc(weights,data.size()*sizeof(float));check(cuMemcpyHtoD(weights,data.data(),data.size()*sizeof(float)));
  for(auto& p:frame)alloc(p,size_t(W)*H*4);for(auto& p:low)alloc(p,n*3*sizeof(float));
  alloc(feat,n*16*sizeof(float));alloc(a,n*8*sizeof(float));alloc(b,n*8*sizeof(float));alloc(z,n*16*sizeof(float));alloc(mask,size_t(W)*H);
 }
 void layer(CUdeviceptr in,CUdeviceptr out,int iw,int ih,int ow,int oh,int ci,int co,int side,int step,int dilation,int wo,int bo,int act,CUstream s){
  void* args[]={&in,&out,&weights,&iw,&ih,&ow,&oh,&ci,&co,&side,&step,&dilation,&wo,&bo,&act};int tiles=((ow*oh+15)/16)*((co+7)/8);
  check(cuLaunchKernel(conv,(tiles+3)/4,1,1,128,1,1,0,s,args,nullptr));
 }
 void model(float t,bool gun,CUstream s){
  void* f[]={&low[0],&low[1],&low[2],&feat,&t};launch(features,n,f,s);
  int o=gun?42688:0;layer(feat,a,w,h,w/2,h/2,16,32,5,2,1,o,o+12800,1,s);
  layer(a,b,w/2,h/2,w/2,h/2,32,32,3,1,1,o+12832,o+22048,1,s);
  layer(b,a,w/2,h/2,w/2,h/2,32,32,3,1,2,o+22080,o+31296,1,s);
  layer(a,b,w/2,h/2,w/2,h/2,32,32,3,1,4,o+31328,o+40544,1,s);
  layer(b,z,w/2,h/2,w/2,h/2,32,gun?16:64,1,1,1,o+40576,o+(gun?41088:42624),0,s);
 }
 void prepare(CUdeviceptr color,bool cont,double gap=0){
  (void)gap;if(!cont)seen=valid=0;
  std::swap(frame[0],frame[1]);std::swap(frame[1],frame[2]);std::swap(low[0],low[1]);std::swap(low[1],low[2]);
  void* c[]={&color,&stride,&frame[2],&W,&H};launch(copy,W*H,c,stream);
  void* d[]={&frame[2],&low[2],&W,&H};launch(down,n,d,stream);
  if(++seen<3){valid=1;return;}seen=3;model(0,true,stream);
  void* m[]={&frame[2],&low[2],&z,&mask,&W,&H};launch(maskFn,W*H,m,stream);valid=2;
 }
 bool motionValid()const{return valid>=2;}
 void renderScaled(CUdeviceptr color,CUdeviceptr dest,float t,bool,CUstream output){
  (void)color;model(t,false,output);void* r[]={&frame[0],&frame[1],&frame[2],&mask,&z,&dest,&pitch,&W,&H,&t};launch(render,W*H,r,output);
 }
 void generate(CUdeviceptr color,CUdeviceptr dest,float t){renderScaled(color,dest,t,false,stream);}
 ~Neural(){if(stream)cuStreamSynchronize(stream);for(auto p:frame)if(p)cuMemFree(p);for(auto p:low)if(p)cuMemFree(p);for(auto p:{weights,feat,a,b,z,mask})if(p)cuMemFree(p);}
};
