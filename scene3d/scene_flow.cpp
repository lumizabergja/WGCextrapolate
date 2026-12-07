// Reference scene-flow extrapolator. Offline, no NVOFA, no game access.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>
namespace fs=std::filesystem;
static void need(bool b,const char* m){if(!b)throw std::runtime_error(m);}
struct V {float x=0,y=0,z=0; V operator+(V a)const{return{x+a.x,y+a.y,z+a.z};} V operator-(V a)const{return{x-a.x,y-a.y,z-a.z};} V operator*(float a)const{return{x*a,y*a,z*a};}};
static bool finite(V p){return std::isfinite(p.x)&&std::isfinite(p.y)&&std::isfinite(p.z);}
static float length(V p){return std::sqrt(p.x*p.x+p.y*p.y+p.z*p.z);}
struct Camera{
 std::array<float,12> e{1,0,0,0,0,1,0,0,0,0,1,0};
 float fx=1,fy=1,cx=0,cy=0;
 V cam(V p)const{return{e[0]*p.x+e[1]*p.y+e[2]*p.z+e[3],e[4]*p.x+e[5]*p.y+e[6]*p.z+e[7],e[8]*p.x+e[9]*p.y+e[10]*p.z+e[11]};}
 V world(int x,int y,float z)const{
   const V p{(x-cx)*z/fx-e[3],(y-cy)*z/fy-e[7],z-e[11]};
   return{e[0]*p.x+e[4]*p.y+e[8]*p.z,e[1]*p.x+e[5]*p.y+e[9]*p.z,e[2]*p.x+e[6]*p.y+e[10]*p.z};
 }
 bool pixel(V p,float& x,float& y)const{auto q=cam(p);if(!finite(q)||q.z<=1e-6f)return false;x=fx*q.x/q.z+cx;y=fy*q.y/q.z+cy;return std::isfinite(x)&&std::isfinite(y);}
};
struct Frame{
 int w=0,h=0;Camera c;std::vector<V> rgb;std::vector<float> depth,confidence;
 bool inside(int x,int y)const{return x>=0&&y>=0&&x<w&&y<h;}
 int id(int x,int y)const{return y*w+x;}
 bool valid(int i)const{return std::isfinite(depth[i])&&depth[i]>1e-6f&&std::isfinite(confidence[i])&&confidence[i]>0;}
};
struct Flow{std::vector<V> displacement;std::vector<uint8_t> matched;};
static float patch(const Frame& a,int ax,int ay,const Frame& b,int bx,int by){
 float cost=0;int n=0;
 for(int j=-1;j<=1;++j)for(int i=-1;i<=1;++i){
   if(!a.inside(ax+i,ay+j)||!b.inside(bx+i,by+j))continue;
   auto p=a.rgb[a.id(ax+i,ay+j)]-b.rgb[b.id(bx+i,by+j)];
   cost+=std::abs(p.x)+std::abs(p.y)+std::abs(p.z);++n;
 }
 return n>=4?cost/(3*n):1e9f;
}
struct Match{int x=0,y=0;float cost=1e9f,second=1e9f;};
static Match search(const Frame& a,int x,int y,const Frame& b,int r){
 if(!a.valid(a.id(x,y)))return{};
 float px,py;
 if(!b.c.pixel(a.c.world(x,y,a.depth[a.id(x,y)]),px,py)||px<-r||py<-r||px>b.w+r||py>b.h+r)return{};
 int cx=int(std::lround(px)),cy=int(std::lround(py));Match m;
 for(int by=cy-r;by<=cy+r;++by)for(int bx=cx-r;bx<=cx+r;++bx){
   if(!b.inside(bx,by)||!b.valid(b.id(bx,by)))continue;
   const float c=patch(a,x,y,b,bx,by);
   if(c<m.cost){m.second=m.cost;m.cost=c;m.x=bx;m.y=by;}else if(c<m.second)m.second=c;
 }
 return m;
}
static Flow estimate(const Frame& prev,const Frame& cur,int radius){
 need(prev.w==cur.w&&prev.h==cur.h,"frame dimensions differ");
 Flow f;f.displacement.resize(cur.rgb.size());f.matched.resize(cur.rgb.size());
 for(int y=0;y<cur.h;++y)for(int x=0;x<cur.w;++x){
   int i=cur.id(x,y);if(!cur.valid(i))continue;
   auto m=search(cur,x,y,prev,radius);
   // Reject low-texture ambiguities and inconsistent matches.
   if(m.cost>0.09f||m.second-m.cost<0.003f)continue;
   auto rev=search(prev,m.x,m.y,cur,radius);
   if(rev.cost>0.09f||std::abs(rev.x-x)>1||std::abs(rev.y-y)>1)continue;
   V d=cur.c.world(x,y,cur.depth[i])-prev.c.world(m.x,m.y,prev.depth[prev.id(m.x,m.y)]);
   if(!finite(d)||length(d)>cur.depth[i]*0.25f)continue;
   f.displacement[i]=d;f.matched[i]=1;
 }
 return f;
}
struct Generated{Frame frame;std::vector<V> points,motion;std::vector<uint8_t> validity;};
static Generated generate(const Frame& cur,const Flow& f,float alpha,const Camera& target){
 need(alpha>0&&alpha<=2&&std::isfinite(alpha),"invalid horizon");
 Generated g;auto& o=g.frame;o.w=cur.w;o.h=cur.h;o.c=target;
 size_t n=cur.rgb.size();o.rgb.resize(n);o.depth.resize(n,std::numeric_limits<float>::infinity());o.confidence.resize(n);
 g.points.resize(n);g.motion.resize(n);g.validity.resize(n);
 for(int y=0;y<cur.h;++y)for(int x=0;x<cur.w;++x){
   int i=cur.id(x,y);if(!cur.valid(i))continue;
   V d=f.matched[i]?f.displacement[i]*alpha:V{};
   V p=cur.c.world(x,y,cur.depth[i])+d;
   float u,v;if(!target.pixel(p,u,v)||u<-.5f||v<-.5f||u>cur.w-.5f||v>cur.h-.5f)continue;
   int xx=int(std::lround(u)),yy=int(std::lround(v));if(!o.inside(xx,yy))continue;
   int j=o.id(xx,yy);float z=target.cam(p).z;if(z>=o.depth[j])continue;
   o.depth[j]=z;o.rgb[j]=cur.rgb[i];o.confidence[j]=cur.confidence[i];g.points[j]=p;g.motion[j]=d;g.validity[j]=f.matched[i]?2:1;
 }
 // Explicit holes, never fabricate known geometry. Consumer must respect mask.
 for(size_t i=0;i<n;++i)if(!g.validity[i])o.depth[i]=0;
 return g;
}
template<class T>static std::vector<T> read(const fs::path& p,size_t n){
 need(fs::file_size(p)==n*sizeof(T),"input size mismatch");std::vector<T> a(n);std::ifstream f(p,std::ios::binary);
 need(bool(f.read(reinterpret_cast<char*>(a.data()),std::streamsize(n*sizeof(T)))),"input read failed");return a;
}
template<class T>static void write(const fs::path& p,const std::vector<T>& a){
 std::ofstream f(p,std::ios::binary);need(bool(f.write(reinterpret_cast<const char*>(a.data()),std::streamsize(a.size()*sizeof(T)))),"output write failed");
}
static_assert(sizeof(V)==3*sizeof(float),"packed XYZ/RGB");
static Frame load(int w,int h,int view,const std::vector<uint8_t>& rgb,const std::vector<float>& z,const std::vector<float>& conf,const std::vector<float>& e,const std::vector<float>& k){
 Frame f;f.w=w;f.h=h;size_t n=size_t(w)*h,s=view*n;f.rgb.resize(n);f.depth.assign(z.begin()+s,z.begin()+s+n);f.confidence.assign(conf.begin()+s,conf.begin()+s+n);
 for(size_t i=0;i<n;++i)f.rgb[i]={rgb[(s+i)*3]/255.f,rgb[(s+i)*3+1]/255.f,rgb[(s+i)*3+2]/255.f};
 std::copy_n(e.begin()+view*12,12,f.c.e.begin());const auto* m=k.data()+view*9;f.c.fx=m[0];f.c.fy=m[4];f.c.cx=m[2];f.c.cy=m[5];
 need(std::isfinite(f.c.fx)&&std::isfinite(f.c.fy)&&f.c.fx>0&&f.c.fy>0,"invalid camera");
 need(std::all_of(f.c.e.begin(),f.c.e.end(),[](float a){return std::isfinite(a);}),"invalid extrinsics");return f;
}
static void tests(){
 Frame f;f.w=32;f.h=24;f.c.fx=f.c.fy=20;f.c.cx=16;f.c.cy=12;size_t n=768;f.rgb.resize(n);f.depth.assign(n,2);f.confidence.assign(n,1);
 for(size_t i=0;i<n;++i){unsigned h=unsigned(i+1)*2654435761u;f.rgb[i]={float(h&255)/255,float((h>>8)&255)/255,float((h>>16)&255)/255};}
 auto p=f.c.world(11,8,2);float x,y;need(f.c.pixel(p,x,y)&&std::abs(x-11)<1e-4f&&std::abs(y-8)<1e-4f,"projection");
 auto stationary=estimate(f,f,3);auto i=f.id(16,12);need(stationary.matched[i]&&length(stationary.displacement[i])<1e-5f,"stationary flow");
 Frame moved=f;for(int y0=0;y0<f.h;++y0)for(int x0=1;x0<f.w;++x0)moved.rgb[f.id(x0,y0)]=f.rgb[f.id(x0-1,y0)];
 auto flow=estimate(f,moved,3);need(flow.matched[i]&&std::abs(flow.displacement[i].x-0.1f)<1e-4f,"moving scene flow");
 auto predicted=generate(moved,flow,1,moved.c);need(predicted.validity[f.id(17,12)]==2&&std::abs(predicted.points[f.id(17,12)].x-0.1f)<1e-4f,"future geometry");
 Flow none;none.displacement.resize(n);none.matched.resize(n);auto g=generate(f,none,0.5f,f.c);need(g.validity[i]==1&&g.frame.depth[i]==2,"static geometry");
 Frame holes=f;holes.confidence[i]=0;g=generate(holes,none,0.5f,f.c);need(g.validity[i]==0&&g.frame.depth[i]==0,"hole validity");
 std::cout<<"Scene-flow projection, stationary, motion, future geometry, static and hole tests PASS\n";
}
int main(int argc,char** argv){try{
 if(argc==2&&std::string(argv[1])=="--selftest"){tests();return 0;}
 need(argc==8,"usage: SceneFlow width height DA3-output-directory rgb-pair-u8.bin generated-directory count radius");
 int w=std::stoi(argv[1]),h=std::stoi(argv[2]),frames=std::stoi(argv[6]),r=std::stoi(argv[7]);
 need(w>0&&h>0&&w<=2048&&h<=2048&&frames>=1&&frames<=12&&r>=1&&r<=12,"invalid dimensions/count/radius");
 size_t n=size_t(w)*h;fs::path in=argv[3],out=argv[5];auto rgb=read<uint8_t>(argv[4],6*n);
 auto z=read<float>(in/"depth.f32",2*n),conf=read<float>(in/"confidence.f32",2*n),e=read<float>(in/"extrinsics.f32",24),k=read<float>(in/"intrinsics.f32",18);
 auto prev=load(w,h,0,rgb,z,conf,e,k),cur=load(w,h,1,rgb,z,conf,e,k);auto flow=estimate(prev,cur,r);fs::create_directories(out);
 for(int j=1;j<=frames;++j){
   float alpha=float(j)/(frames+1);auto g=generate(cur,flow,alpha,cur.c);auto dir=out/("generated-"+std::to_string(j));fs::create_directories(dir);
   write(dir/"rgb.f32",g.frame.rgb);write(dir/"depth.f32",g.frame.depth);write(dir/"confidence.f32",g.frame.confidence);write(dir/"world-xyz.f32",g.points);write(dir/"world-displacement.f32",g.motion);write(dir/"validity.u8",g.validity);
   write(dir/"extrinsics.f32",std::vector<float>(cur.c.e.begin(),cur.c.e.end()));write(dir/"intrinsics.f32",std::vector<float>(k.begin()+9,k.end()));
   std::ofstream m(dir/"manifest.txt");m<<"estimated scene; fixed current camera; horizon in real-frame intervals "<<alpha<<"\nvalidity 0=hole 1=static assumption 2=matched motion\nRGB and XYZ are packed float32 triplets; depth in DA3 scene scale; not NGX-ready.\n";
 }
 std::cout<<"Generated "<<frames<<" estimated 3D frames (offline reference)\n";return 0;
 }catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}}
