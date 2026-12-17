#pragma once
#include "round3_model.h"
// Exact Round 3 classifier, separate from the Round1005 motion and HUD state.
struct R3Protection {
 static constexpr int width=192,height=144,count=width*height;
 int game=1,seen=0;
 CUstream stream{};
 CUfunction down{},features{},detect{},scaled{};
 CUdeviceptr images[3]{},feat{},mask{},hp{},hc{},gp{},gc{};
 bool enabled()const{return game==2||game==3;}
 void init(CUmodule module,CUstream work,int mode){
  stream=work;game=mode&255;if(!enabled())return;
  auto get=[&](CUfunction& f,const char* name){check(cuModuleGetFunction(&f,module,name));};
  get(down,"nnDown");get(features,"gmFeatures");get(detect,"gmDetect");get(scaled,"nnNativeScaledR3");
  auto alloc=[&](CUdeviceptr& p,size_t bytes){check(cuMemAlloc(&p,bytes));};
  auto copy=[&](CUdeviceptr& p,const void* data,size_t bytes){alloc(p,bytes);check(cuMemcpyHtoD(p,data,bytes));};
  for(auto& p:images)alloc(p,count*3*sizeof(float));
  alloc(feat,count*8*sizeof(float));alloc(mask,count);
  copy(hp,game==3?r3::cs_prior:r3::lol_prior,count*sizeof(float));
  copy(hc,game==3?r3::cs_coef:r3::lol_coef,12*sizeof(float));
  copy(gp,r3::gun_prior,count*sizeof(float));copy(gc,r3::gun_coef,18*sizeof(float));
 }
 void run(CUfunction f,int n,void** args){check(cuLaunchKernel(f,(n+127)/128,1,1,128,1,1,0,stream,args,nullptr));}
 void prepare(CUdeviceptr color,int stride,int W,int H,bool continuous){
  if(!enabled())return;
  if(!continuous)seen=0;
  std::swap(images[0],images[1]);std::swap(images[1],images[2]);
  int w=width,h=height;void* d[]={&color,&stride,&W,&H,&images[2],&w,&h};run(down,count,d);
  CUdeviceptr a=seen>=2?images[0]:seen?images[1]:images[2],b=seen?images[1]:images[2];
  void* f[]={&a,&b,&images[2],&feat};run(features,count,f);
  void* q[]={&feat,&hp,&hc,&gp,&gc,&mask,&game};run(detect,count,q);
  seen=std::min(3,seen+1);
 }
 ~R3Protection(){if(!enabled())return;if(stream)cuStreamSynchronize(stream);for(auto p:images)if(p)cuMemFree(p);for(auto p:{feat,mask,hp,hc,gp,gc})if(p)cuMemFree(p);}
};
