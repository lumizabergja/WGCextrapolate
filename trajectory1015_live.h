#pragma once
// Uses the same ownership contract as the Round1005 asynchronous presenter.
struct TrajectoryLive {
 CUmodule module{};CUstream stream{};
 CUfunction down{},match{},cameraFn{},coeffFn{},place{},native{},hud{};
 CUdeviceptr images[2][4]{},fwd[4]{},rev[4]{},previous{},camera{},coeff{},disp{},luma[2]{},mask{};
 int W{},H{},stride{},pitch{},w[4]{},h[4]{},valid{};
 void run(CUfunction fn,int n,CUstream s,void** a){check(cuLaunchKernel(fn,(n+127)/128,1,1,128,1,1,0,s,a,nullptr));}
 void init(CUmodule m,CUstream s,int width,int height,int row,int destPitch){
  module=m;stream=s;W=width;H=height;stride=row;pitch=destPitch;
  auto get=[&](CUfunction& f,const char* name){check(cuModuleGetFunction(&f,module,name));};
  get(down,"r15Down");get(match,"r15Match");get(cameraFn,"r15Camera");get(coeffFn,"r15Coeff");get(place,"r15Place");get(native,"r15Native");get(hud,"nnHud");
  auto alloc=[&](CUdeviceptr& p,size_t bytes){check(cuMemAlloc(&p,bytes));};
  for(int k=0;k<4;k++){int d=32>>k;w[k]=(W+d-1)/d;h[k]=(H+d-1)/d;size_t n=size_t(w[k])*h[k];
   for(auto& im:images)alloc(im[k],n*sizeof(float));alloc(fwd[k],3*n*sizeof(float));alloc(rev[k],3*n*sizeof(float));
  }
  size_t n=size_t(w[3])*h[3];alloc(previous,3*n*sizeof(float));alloc(coeff,4*n*sizeof(float));alloc(disp,2*n*sizeof(float));alloc(camera,5*sizeof(float));
  for(auto& p:luma)alloc(p,size_t(W)*H);alloc(mask,size_t(W)*H);
 }
 void prepare(CUdeviceptr color,bool continuous,bool train=false,float ratio=0){
  (void)train;if(!continuous)valid=0;
  for(int k=0;k<4;k++){
   std::swap(images[0][k],images[1][k]);
   void* a[]={&color,&stride,&W,&H,&images[0][k],&w[k],&h[k]};run(down,w[k]*h[k],stream,a);
  }
  if(valid){
   if(valid>=2)std::swap(previous,fwd[3]);else ratio=0;
   for(int k=0;k<4;k++){
    int coarse=k==0,pw=k?w[k-1]:1,ph=k?h[k-1]:1;
    CUdeviceptr pf=k?fwd[k-1]:0,pr=k?rev[k-1]:0;
    void* a[]={&images[0][k],&images[1][k],&pf,&pw,&ph,&fwd[k],&w[k],&h[k],&coarse};
    void* b[]={&images[1][k],&images[0][k],&pr,&pw,&ph,&rev[k],&w[k],&h[k],&coarse};
    run(match,w[k]*h[k],stream,a);run(match,w[k]*h[k],stream,b);
   }
   void* c[]={&fwd[3],&rev[3],&images[0][3],&images[1][3],&camera,&w[3],&h[3]};run(cameraFn,1,stream,c);
   void* d[]={&fwd[3],&rev[3],&previous,&images[0][3],&images[1][3],&camera,&coeff,&w[3],&h[3],&W,&H,&ratio};run(coeffFn,w[3]*h[3],stream,d);
  }
  std::swap(luma[0],luma[1]);int reset=valid==0;
  void* a[]={&color,&stride,&W,&H,&fwd[3],&w[3],&h[3],&luma[1],&luma[0],&mask,&reset};run(hud,W*H,stream,a);
  valid=std::min(3,valid+1);
 }
 void renderScaled(CUdeviceptr color,CUdeviceptr dest,float t,bool cached,CUstream s){
  (void)cached;
  void* a[]={&coeff,&disp,&w[3],&h[3],&t};run(place,w[3]*h[3],s,a);
  void* b[]={&color,&stride,&dest,&pitch,&W,&H,&disp,&mask,&w[3],&h[3]};run(native,W*H,s,b);
 }
 void generate(CUdeviceptr color,CUdeviceptr dest,float t){renderScaled(color,dest,t,true,stream);}
 // 1015 is mathematical; no online neural learning or endpoint forecast.
 void enableLearning(){} void discardForecast(){} void saveLearning(){}
 bool matchForecast(double,double,bool){return false;}
 void predictEndpoint(float){} void captureForecast(double,double){}
 ~TrajectoryLive(){
  if(stream)cuStreamSynchronize(stream);
  for(auto& im:images)for(auto p:im)if(p)cuMemFree(p);
  for(auto p:fwd)if(p)cuMemFree(p);for(auto p:rev)if(p)cuMemFree(p);for(auto p:luma)if(p)cuMemFree(p);
  for(auto p:{previous,camera,coeff,disp,mask})if(p)cuMemFree(p);
 }
};
