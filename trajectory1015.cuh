// Round 1015 live CUDA approximation: native output, motion on a 4x4 grid.
// Shares neural.cuh's tested bilinear sampling functions. No neural weights.
#ifndef CPU_TEST
#define RDEV __device__
#define RK extern "C" __global__
#else
#define RDEV
#define RK
#endif
RDEV float r15sig(float x){return 1.f/(1.f+expf(-nf(x,-20.f,20.f)));}
RK void r15Down(const uchar4* p,int stride,int W,int H,float* out,int w,int h){
 int i=ni();if(i>=w*h)return;int x=i%w,y=i/w;
 int l=x*W/w,r=(x+1)*W/w,t=y*H/h,b=(y+1)*H/h;float s=0;
 for(int yy=t;yy<b;yy++)for(int xx=l;xx<r;xx++){uchar4 v=p[yy*stride+xx];s+=(29*v.x+150*v.y+77*v.z)/65280.f;}
 out[i]=s/((r-l)*(b-t));
}
RDEV float r15cost(const float* cur,const float* prev,int w,int h,int x,int y,float dx,float dy){
 float z=0;
 for(int j=-1;j<=1;j++)for(int k=-1;k<=1;k++){
  if(j&&k)continue;int xx=nc(x+k,w),yy=nc(y+j,h);
  z+=fabsf(cur[yy*w+xx]-ns(prev,1,w,h,xx+dx,yy+dy,0));
 }return z*.2f;
}
RK void r15Match(const float* cur,const float* prev,const float* parent,int pw,int ph,float* out,int w,int h,int coarse){
 int i=ni();if(i>=w*h)return;int x=i%w,y=i/w;float bx=0,by=0;
 if(!coarse){float px=(x+.5f)*pw/w-.5f,py=(y+.5f)*ph/h-.5f;bx=ns(parent,3,pw,ph,px,py,0)*w/pw;by=ns(parent,3,pw,ph,px,py,1)*h/ph;}
 float dx=bx,dy=by,best=1e10f;int radius=coarse?4:1;
 for(int j=-radius;j<=radius;j++)for(int k=-radius;k<=radius;k++){
  float u=bx+k,v=by+j;float e=r15cost(cur,prev,w,h,x,y,u,v)+.00012f*(fabsf(u)+fabsf(v))+.00005f*(abs(k)+abs(j));
  if(e<best){best=e;dx=u;dy=v;}
 }
 // Subpixel adjustment after integer search. Retain the zero vector in textureless static regions.
 float center=r15cost(cur,prev,w,h,x,y,dx,dy);
 if(fabsf(dx)+fabsf(dy)>.01f||fabsf(cur[i]-prev[i])>.003f){
  float l=r15cost(cur,prev,w,h,x,y,dx-1,dy),r=r15cost(cur,prev,w,h,x,y,dx+1,dy);
  float u=r15cost(cur,prev,w,h,x,y,dx,dy-1),d=r15cost(cur,prev,w,h,x,y,dx,dy+1);
  if(l+r>2*center+.0001f)dx+=nf(.5f*(l-r)/(l+r-2*center),-.5f,.5f);
  if(u+d>2*center+.0001f)dy+=nf(.5f*(u-d)/(u+d-2*center),-.5f,.5f);
 }
 out[3*i]=dx;out[3*i+1]=dy;out[3*i+2]=center;
}
RDEV float r15cycle(const float* rev,int w,int h,int x,int y,float dx,float dy){
 float u=dx+ns(rev,3,w,h,x+dx,y+dy,0),v=dy+ns(rev,3,w,h,x+dx,y+dy,1);
 return expf(-sqrtf(u*u+v*v)/(.125f+.12f*sqrtf(dx*dx+dy*dy)));
}
// Robust similarity fit on sparse flow samples, rather than CPU RANSAC.
RK void r15Camera(const float* f,const float* rev,const float* cur,const float* prev,float* camera,int w,int h){
 if(ni())return;
 float tx=0,ty=0,s=0,r=0,coverage=0;int sx=w/16>0?w/16:1,sy=h/12>0?h/12:1;
 for(int pass=0;pass<3;pass++){
  float sw=0,mx=0,my=0,mu=0,mv=0,dot=0,cross=0,den=0;int count=0,good=0;
  for(int y=sy/2;y<h;y+=sy)for(int x=sx/2;x<w;x+=sx){
   int i=y*w+x;float u=f[i*3],v=f[i*3+1],px=x-(w-1)*.5f,py=y-(h-1)*.5f;
   float raw=fabsf(cur[i]-prev[i]),err=fabsf(cur[i]-ns(prev,1,w,h,x+u,y+v,0));
   float wt=r15cycle(rev,w,h,x,y,u,v)*r15sig(1.5f+3*nf((raw-err)/(raw+.01f),-1,1));
   float ex=u-tx-s*px+r*py,ey=v-ty-r*px-s*py;float residual=sqrtf(ex*ex+ey*ey);
   if(pass)wt*=1.f/(1.f+residual*residual);if(wt>.25f)good++;count++;
   sw+=wt;mx+=wt*px;my+=wt*py;mu+=wt*u;mv+=wt*v;dot+=wt*(px*u+py*v);cross+=wt*(px*v-py*u);den+=wt*(px*px+py*py);
  }
  if(sw<3){coverage=0;break;}
  float norm=den-(mx*mx+my*my)/sw;
  if(norm<1){coverage=0;break;}
  s=nf((dot-(mx*mu+my*mv)/sw)/norm,-.25f,.25f);
  r=nf((cross-(mx*mv-my*mu)/sw)/norm,-.25f,.25f);
  tx=(mu-s*mx+r*my)/sw;ty=(mv-r*mx-s*my)/sw;coverage=float(good)/count;
 }
 camera[0]=tx;camera[1]=ty;camera[2]=s;camera[3]=r;camera[4]=coverage;
}
RK void r15Coeff(const float* f,const float* rev,const float* prior,const float* cur,const float* prev,const float* camera,float* coeff,int w,int h,int W,int H,float ratio){
 int i=ni();if(i>=w*h)return;int x=i%w,y=i/w;float u=f[i*3],v=f[i*3+1];
 float raw=fabsf(cur[i]-prev[i]),err=fabsf(cur[i]-ns(prev,1,w,h,x+u,y+v,0)),region=raw,local=0;
 for(int j=-1;j<=1;j++)for(int k=-1;k<=1;k++){
  int z=nc(y+j,h)*w+nc(x+k,w);region=fmaxf(region,fabsf(cur[z]-prev[z]));
  local+=(fabsf(u-f[3*z])+fabsf(v-f[3*z+1]))/18.f;
 }
 float conf=nf((raw-err)/(raw+.01f),-1,1),motion=r15sig(1.5f+3*conf);
 float ag=r15sig(-2+2*conf-2*local*W/w-4*err);
 float quiet=1-expf(-region/.009f),reliable=r15sig(5*(raw-err)/(.015f+raw)),gate=(quiet+(1-quiet)*reliable*.25f)*motion;
 float cycle=r15cycle(rev,w,h,x,y,u,v),px=x-(w-1)*.5f,py=y-(h-1)*.5f;
 float cx=camera[0]+camera[2]*px-camera[3]*py,cy=camera[1]+camera[3]*px+camera[2]*py;
 float delta=sqrtf((u-cx)*(u-cx)+(v-cy)*(v-cy));
 float close=expf(-delta*W/w/1.5f)*fminf(1.f,camera[4]*2),blend=close*(1-cycle)*.65f;
 float ax=0,ay=0;
 if(ratio>0){
  ax=nf(u-ratio*ns(prior,3,w,h,x+u,y+v,0),-4.f*w/W,4.f*w/W);
  ay=nf(v-ratio*ns(prior,3,w,h,x+u,y+v,1),-4.f*h/H,4.f*h/H);
 }
 coeff[4*i]=(u+(cx-u)*blend)*gate;coeff[4*i+1]=(v+(cy-v)*blend)*gate;
 coeff[4*i+2]=.5f*ag*ax*gate;coeff[4*i+3]=.5f*ag*ay*gate;
}
RK void r15Place(const float* coeff,float* disp,int w,int h,float t){
 int i=ni();if(i>=w*h)return;float x=i%w,y=i/w,qx=x,qy=y;
 for(int k=0;k<5;k++){
  float dx=ns(coeff,4,w,h,qx,qy,0)*t+ns(coeff,4,w,h,qx,qy,2)*t*(1+t);
  float dy=ns(coeff,4,w,h,qx,qy,1)*t+ns(coeff,4,w,h,qx,qy,3)*t*(1+t);
  qx=.15f*qx+.85f*(x+dx);qy=.15f*qy+.85f*(y+dy);
 }disp[2*i]=qx-x;disp[2*i+1]=qy-y;
}
RK void r15Native(const uchar4* color,int stride,uchar4* dst,int pitch,int W,int H,const float* disp,const unsigned char* mask,int w,int h){
 int i=ni();if(i>=W*H)return;int x=i%W,y=i/W;uchar4 p=color[y*stride+x];
 float lx=(x+.5f)*w/W-.5f,ly=(y+.5f)*h/H-.5f;
 float sx=x+ns(disp,2,w,h,lx,ly,0)*W/w,sy=y+ns(disp,2,w,h,lx,ly,1)*H/h;
 float keep=mask?nf((int(mask[i])-48)/160.f,0,1):0.f;
 int rgb[3];for(int k=0;k<3;k++){float original=(k==0?p.z:k==1?p.y:p.x)/255.f;rgb[k]=int(nf(npx(color,stride,W,H,sx,sy,k)*(1-keep)+original*keep,0,1)*255+.5f);}
 dst[y*pitch+x]=make_uchar4(rgb[2],rgb[1],rgb[0],255);
}

// A sparse shadow evaluation uses the previous anchor's immutable coefficient
// field and the subsequently captured actual frame, never the current fit.
RDEV void r15Inverse(const float* coeff,int w,int h,float x,float y,float t,float v,float a,float& qx,float& qy){
 qx=x;qy=y;
 for(int k=0;k<5;k++){
  float dx=ns(coeff,4,w,h,qx,qy,0)*v*t+ns(coeff,4,w,h,qx,qy,2)*a*t*(1+t);
  float dy=ns(coeff,4,w,h,qx,qy,1)*v*t+ns(coeff,4,w,h,qx,qy,3)*a*t*(1+t);
  qx=.15f*qx+.85f*(x+dx);qy=.15f*qy+.85f*(y+dy);
 }
}
RK void r15PlaceLearned(const float* coeff,float* disp,int w,int h,float t,float v,float a){
 int i=ni();if(i>=w*h)return;float x=i%w,y=i/w,qx,qy;
 r15Inverse(coeff,w,h,x,y,t,v,a,qx,qy);
 disp[2*i]=qx-x;disp[2*i+1]=qy-y;
}
RK void r15Evaluate(const float* coeff,const float* anchor,const float* truth,int w,int h,float t,float iv,float ia,float cv,float ca,unsigned seed,float* result){
 int i=ni();if(i>=256)return;
 // Deterministic rotating spatial stratification, including edge and quiet pixels.
 unsigned hash=(seed+1)*2654435761u+unsigned(i)*2246822519u;hash^=hash>>16;hash*=3266489917u;hash^=hash>>13;
 int x=(int(i%16)*w+int(hash%unsigned(w)))/16,y=(int(i/16)*h+int((hash>>16)%unsigned(h)))/16;
 float target=truth[y*w+x],target2=ns(truth,1,w,h,x+1,y,0);
 float v[3]={1,iv,cv},a[3]={1,ia,ca};float* o=result+i*7;
 for(int k=0;k<3;k++){
  float qx,qy,rx,ry;r15Inverse(coeff,w,h,x,y,t,v[k],a[k],qx,qy);
  r15Inverse(coeff,w,h,x+1,y,t,v[k],a[k],rx,ry);
  float p=ns(anchor,1,w,h,qx,qy,0),p2=ns(anchor,1,w,h,rx,ry,0);
  o[k]=fabsf(p-target);o[k+3]=fabsf((p2-p)-(target2-target));
 }
 o[6]=fabsf(anchor[y*w+x]-target);
}

#undef RK
#undef RDEV
