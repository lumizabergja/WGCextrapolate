#include "profile.h"
using std::max;
#include <cstdio>
#include <algorithm>
#include <cassert>
#include <cmath>
#include <vector>
#include <random>
using std::min;
#define CPU_TEST
#define __device__
#define __global__
struct uchar4 {unsigned char x,y,z,w;};
uchar4 make_uchar4(unsigned char x,unsigned char y,unsigned char z,unsigned char w){return {x,y,z,w};}
int __float2int_rn(float x){return int(std::nearbyint(x));}
struct Coord {int x,y;} blockIdx{},blockDim{32,8},threadIdx{};
#include "kernels.cu"
int main(){
    const int w=641,h=369,stride=w+7;
    std::mt19937 rng(123);
    std::vector<Gray> prev(w*h),cur(w*h),old(w*h);
    std::vector<uchar4> raw(stride*h),out(w*h);
    for(auto& x:prev)x=rng()%256;
    int shift[5]{},costs[4225];
    auto estimate=[&](float fx=0,float fy=0){
        int best=0;
        for(int id=0;id<4225;id++){
            costs[id]=0;
            for(int n=0;n<512;n++) costs[id]+=sampleCost(prev.data(),cur.data(),w,h,n,id,fx,fy);
            if(rankShift(costs,id)<rankShift(costs,best))best=id;
        }
        selectShift(costs,best,shift);
    };
    auto draw=[&](int x,int y,int local){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),local,250,220,2,0,0);
        return out[y*w+x].x;
    };
    for(int dx:{-32,-8,0,4,32}) for(int dy:{-16,0,12}){
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            int i=y*w+x;
            Gray v=prev[((y-dy+h)%h)*w+(x-dx+w)%w];
            if(hud(x,y,w,h))v=prev[i];
            if(x>320&&x<400&&y>120&&y<202)v=rng()%256;
            raw[y*stride+x]={v,v,v,255};
            blockIdx={x/32,y/8};threadIdx={x%32,y%8};
            luminance(raw.data(),stride,cur.data(),w,h);
            assert(cur[i]==v);
        }
        estimate();
        fprintf(stderr,"%d %d -> %d %d %d %d\n",dx,dy,shift[0],shift[1],shift[4],costs[(dy+32)*65+dx+32]);
        assert(shift[4]&&shift[0]==dx&&shift[1]==dy);
        assert(draw(140,100,0)==cur[(100-dy/2)*w+140-dx/2]);
        assert(draw(250,220,0)==cur[220*w+250]);
        assert(draw(600,340,0)==cur[340*w+600]);
    }
    for(auto& x:cur)x=rng()%256;
    estimate();assert(!shift[4]);
    std::fill(cur.begin(),cur.end(),100);
    std::fill(prev.begin(),prev.end(),94);
    std::fill(old.begin(),old.end(),88);
    std::fill(raw.begin(),raw.end(),uchar4{100,100,100,255});
    estimate();assert(!shift[0]&&!shift[1]);
    assert(draw(140,100,0)==100&&draw(140,100,1)==102);
    assert(selectProfile(L"Counter-Strike 2",0)==3);
    assert(selectProfile(L"League of Legends (TM) Client",0)==2);
    assert(selectProfile(L"Other",0)==1&&selectProfile(L"Counter-Strike 2",4)==4);
    assert(hud(320,184,w,h,3)&&!hud(320,184,w,h,1));
    assert(hud(50,60,w,h,4)&&!hud(50,60,w,h,5));
    for(auto& x:prev)x=rng()%256;
    for(int mode:{3,4,5}){
        float fx=mode==3?w*.5f:mode==4?h*2.f/3.f:w*.42f;
        float fy=mode==3?h*2.f/3.f:fx;
        for(int dx:{-21,0,15})for(int dy:{-7,8}){
            // Independent reference from a pinhole camera rotation.
            auto project=[&](int x,int y,double t){
                double yaw=atan(t*dx/fx),pitch=atan(t*dy/fy);
                double u=(x-320)/fx,v=(y-184)/fy;
                double z=v*sin(pitch)+cos(pitch),d=z*cos(yaw)+u*sin(yaw);
                int xx=int(round(320+fx*(u*cos(yaw)-z*sin(yaw))/d));
                int yy=int(round(184+fy*(v*cos(pitch)-sin(pitch))/d));
                return xx<0||xx>=w||yy<0||yy>=h?0:yy*w+xx;
            };
            for(int y=0;y<h;y++)for(int x=0;x<w;x++){
                auto v=prev[project(x,y,1)];
                if(hud(x,y,w,h,mode))v=prev[y*w+x];
                cur[y*w+x]=v;raw[y*stride+x]={v,v,v,255};
            }
            estimate(fx,fy);
            assert(shift[0]==dx&&shift[1]==dy&&shift[4]);
            for(int x:{140,320,490}){
                blockIdx={x/32,23};threadIdx={x%32,0};
                predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,-100,-100,mode,fx,fy);
                if(x==320)assert(out[184*w+x].x==cur[184*w+x]);
                else{
                    float sx,sy;sourceXY(float(x),184,w,h,dx*.5f,dy*.5f,fx,fy,sx,sy);
                    assert(int(round(sy))*w+int(round(sx))==project(x,184,.5));
                }
            }
        }
    }
}
