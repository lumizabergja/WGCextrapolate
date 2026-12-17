
// True SM120 Tensor Core inference, TF32 high+residual products with FP32 accumulation.
// Same frozen linear coefficients, no learned parameters are changed.
// All 32 lanes must execute each MMA in convergence.
__device__ unsigned gmTF(float v){unsigned x;asm("cvt.rna.tf32.f32 %0, %1;" : "=r"(x) : "f"(v));return x;}
__device__ void gmMma(float* d,const unsigned* a,const unsigned* b){
 asm volatile("mma.sync.aligned.m16n8k8.row.col.f32.tf32.tf32.f32 {%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};"
 : "+f"(d[0]),"+f"(d[1]),"+f"(d[2]),"+f"(d[3])
 : "r"(a[0]),"r"(a[1]),"r"(a[2]),"r"(a[3]),"r"(b[0]),"r"(b[1]));
}
__device__ void gmMmaPrecise(float* d,const float* a,const float* b){
 unsigned ah[4],al[4],bh[2],bl[2];
 for(int j=0;j<4;j++){ah[j]=gmTF(a[j]);al[j]=gmTF(a[j]-__uint_as_float(ah[j]));}
 for(int j=0;j<2;j++){bh[j]=gmTF(b[j]);bl[j]=gmTF(b[j]-__uint_as_float(bh[j]));}
 gmMma(d,al,bh);gmMma(d,ah,bl);gmMma(d,ah,bh);
}
__device__ float gmTensorWeight(int k,int col,const float* hc,const float* gc,int game){
 if(col==0){if(k<=10)return hc[k];if(k==19)return hc[11];return 0;}
 if(col!=1||game!=3)return 0;
 if(k==11)return gc[0];if(k==12)return gc[8];if(k>=13&&k<=18)return gc[k-2];
 if(k==19)return gc[17];if(k>=1&&k<=10&&k!=8)return gc[k];return 0;
}
extern "C" __global__ void gmDetectTensor(const float* f,const float* hp,const float* hc,const float* gp,const float* gc,unsigned char* mask,int game){
 int lane=threadIdx.x&31,warp=threadIdx.x>>5,base=(blockIdx.x*4+warp)*16;
 __shared__ float tile[4][16][24];
 if(game!=2&&game!=3){if(lane<16&&base+lane<GM_N)mask[base+lane]=0;return;}
 if(lane<16){
  int i=base+lane;float* z=tile[warp][lane];for(int j=0;j<24;j++)z[j]=0;
  if(i<GM_N){
   int x=i%GM_W,y=i/GM_W;const float* v=f+8*i;const float g[5]={.0625f,.25f,.375f,.25f,.0625f};float ggray=0,gd=0;
   for(int a=-2;a<=2;a++)for(int b=-2;b<=2;b++){const float* n=f+8*(gmReflect(y+a,GM_H)*GM_W+gmReflect(x+b,GM_W));float w=g[a+2]*g[b+2];ggray+=w*n[2];gd+=w*n[0];}
   float stable=expf(-v[0]*30),edge=fabsf(v[2]-ggray),p=hp[i];
   z[0]=p;z[1]=stable;z[2]=v[1];z[3]=v[2];z[4]=v[3];z[5]=v[4];z[6]=edge;z[7]=gd;z[8]=stable*p;z[9]=stable*v[3];z[10]=stable*edge;
   if(game==3){float s=0,d=0,l=0;for(int a=-4;a<=4;a++)for(int b=-4;b<=4;b++){const float* n=f+8*(gmReflect(y+a,GM_H)*GM_W+gmReflect(x+b,GM_W));s+=n[5]/81;d+=n[7]/81;l+=n[6]/81;}
    z[11]=gp[i];z[12]=stable*gp[i];z[13]=v[5];z[14]=s;z[15]=d;z[16]=l;z[17]=float(x)/(GM_W-1);z[18]=float(y)/(GM_H-1);}
   z[19]=1;
  }
 }
 __syncwarp();
 int group=lane>>2,t=lane&3;float d[4]={0,0,0,0};
 for(int k=0;k<24;k+=8){
  const float *r=tile[warp][group]+k,*s=tile[warp][group+8]+k;
  float a[4]={r[t],s[t],r[t+4],s[t+4]};
  float b[2]={gmTensorWeight(k+t,group,hc,gc,game),gmTensorWeight(k+t+4,group,hc,gc,game)};
  gmMmaPrecise(d,a,b);
 }
 // Column 0 = HUD, column 1 = weapon. Exact legacy scalar decision near zero.
 if(t==0)for(int j=0;j<2;j++){
  int i=base+group+8*j;if(i>=GM_N)continue;const float* z=tile[warp][group+8*j];float h=d[2*j],u=d[2*j+1];
  if(fabsf(h)<.001f){h=hc[11];for(int k=0;k<11;k++)h+=z[k]*hc[k];}
  if(game==3&&fabsf(u)<.001f){u=gc[17];for(int k=0;k<11;k++)u+=z[k==0?11:k==8?12:k]*gc[k];for(int k=0;k<6;k++)u+=z[13+k]*gc[11+k];}
  mask[i]=(h>=0||(game==3&&u>=0))?255:0;
 }
}
extern "C" __global__ void gmTransformTensor(const gm::Live* live,gm::Coefficients active,float t,int w,int h,float* m){
 int lane=threadIdx.x&31,group=lane>>2,k=lane&3;
 __shared__ float p[4];
 auto feature=[&](int j){int a=j/2;float r=live->history?live->recent[a]:0.f;float d=live->history>=2?r-live->older[a]*live->gap/live->oldGap:0.f;return j&1?.5f*t*(1+t)*d:t*r;};
 float a[4]={feature(k),feature(k),feature(k+4),feature(k+4)};
 float b[2]={group<4&&k/2==group?active.v[k]:0.f,group<4&&(k+4)/2==group?active.v[k+4]:0.f};
 float d[4]={0,0,0,0};gmMmaPrecise(d,a,b);
 if(group==0&&k<2){p[2*k]=d[0];p[2*k+1]=d[1];}
 __syncwarp();
 if(lane==0){float r=.5f*sqrtf(192.f*192+108.f*108),ang=p[2]/r,s=expf(gm::clamp(p[3]/r,-.3f,.3f));float co=cosf(ang)/s,si=sinf(ang)/s,cx=(w-1)*.5f,cy=(h-1)*.5f;
  float u=-cx-p[0]*w/192.f,v=-cy-p[1]*h/108.f;m[0]=co;m[1]=si;m[2]=cx+co*u+si*v;m[3]=-si;m[4]=co;m[5]=cy-si*u+co*v;}
}

// Identical original 5x5 SAD metric, candidates and tie-break. Cache each
// search tile in shared memory instead of converting the same RGB pixels
// to grayscale separately for every overlapping candidate.
extern "C" __global__ void gmMatchFast(const float* prev,const float* cur,const unsigned char* pm,const unsigned char* cm,float* points){
 int id=blockIdx.x,tid=threadIdx.x;int x=22+(id%12)*13,y=15+(id/12)*11;
 constexpr int R=12,S=25,K=S*S,T=29;
 __shared__ float tile[T*T],patch[25],cost[256];
 __shared__ int pick[256],allowed;
 for(int j=tid;j<T*T;j+=256){int xx=x+j%T-14,yy=y+j/T-14;tile[j]=gmGray(cur+3*(yy*GM_W+xx));}
 if(tid<25)patch[tid]=gmGray(prev+3*((y+tid/5-2)*GM_W+x+tid%5-2));
 __syncthreads();
 if(!tid){float mean=0,sq=0;for(int j=0;j<25;j++){float v=patch[j];mean+=v/25;sq+=v*v/25;}allowed=!gmMask(pm,x,y)&&sq-mean*mean>.00012f;}
 __syncthreads();
 float best=1e9f;int idx=-1;
 if(allowed)for(int j=tid;j<K;j+=256){
  int dx=j%S-R,dy=j/S-R;if(gmMask(cm,x+dx,y+dy))continue;
  float e=0;for(int a=0;a<5;a++)for(int b=0;b<5;b++)e+=fabsf(patch[a*5+b]-tile[(j/S+a)*T+j%S+b])/25;
  e+=.00015f*(abs(dx)+abs(dy));if(e<best){best=e;idx=j;}
 }
 cost[tid]=best;pick[tid]=idx;__syncthreads();
 for(int s=128;s;s/=2){if(tid<s&&cost[tid+s]<cost[tid]){cost[tid]=cost[tid+s];pick[tid]=pick[tid+s];}__syncthreads();}
 if(!tid){float* p=points+5*id;p[0]=x-(GM_W-1)*.5f;p[1]=y-(GM_MH-1)*.5f;p[2]=pick[0]>=0?pick[0]%S-R:0;p[3]=pick[0]>=0?pick[0]/S-R:0;p[4]=pick[0]>=0&&cost[0]<.065f?1.f:0.f;}
}
