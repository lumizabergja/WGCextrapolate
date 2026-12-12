#include "profile.h"

#include <cstdio>
#include <algorithm>
#include <cassert>
#include <cmath>
#include <vector>
#include <random>
using std::min; using std::max;
#define CPU_TEST
#define __device__
#define __global__
struct short2 {short x,y;};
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
    float shift[5]{};
    acceptGlobal({-48,17},100,500,shift);
    assert(shift[0]==-1.5f&&shift[1]==17/32.f&&shift[4]);
    acceptGlobal({32767,0},10,100,shift);
    assert(!shift[4]);
    acceptGlobal({320,0},2000,50,shift);
    assert(!shift[4]);
    // Simulate NVIDIA's S10.5 forward result. Validate, do not estimate it.
    auto validate=[&](int dx,int dy,float fx=0,float fy=0){
        int a=0,b=0;
        for(int i=0;i<512;i++){
            a+=checkSample(prev.data(),cur.data(),w,h,w,i,float(dx),float(dy),fx,fy);
            b+=checkSample(prev.data(),cur.data(),w,h,w,i,0,0,0,0);
        }
        acceptGlobal({short(dx*32),short(dy*32)},a,b,shift);
    };
    std::vector<Gray> history(w*h),mask(w*h);
    auto populate=[&](float fx,float fy,int reset){
        for(int pass=0;pass<2;pass++)
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            blockIdx={x/32,y/8};threadIdx={x%32,y%8};
            if(pass==0) classify(cur.data(),prev.data(),history.data(),w,h,shift,fx,fy,reset,w);
            else feather(history.data(),mask.data(),w,h);
        }
    };
    auto draw=[&](int x,int y,int local){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),local,mask.data(),0,0,w);
        return out[y*w+x].x;
    };
    for(int dx:{-32,-8,0,4,32}) for(int dy:{-16,0,12}){
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            int i=y*w+x;
            Gray v=prev[((y-dy+h)%h)*w+(x-dx+w)%w];
            if((x>575&&y>320)||(abs(x-250)<=6&&abs(y-220)<=1))v=prev[i];
            if(x>320&&x<400&&y>120&&y<202)v=rng()%256;
            raw[y*stride+x]={v,v,v,255};
            blockIdx={x/32,y/8};threadIdx={x%32,y%8};
            luminance(raw.data(),stride,cur.data(),w,w,h);
            assert(cur[i]==v);
        }
        validate(dx,dy);
        assert(shift[4]&&shift[0]==dx&&shift[1]==dy);
        populate(0,0,1);
        populate(0,0,0);
        assert(draw(140,100,0)==cur[(100-dy/2)*w+140-dx/2]);
        if(abs(dx)>=8||dy!=0) assert(abs(int(draw(250,220,0))-cur[220*w+250])<=12);
        assert(abs(int(draw(600,340,0))-cur[340*w+600])<=12);
    }
    for(auto& x:cur)x=rng()%256;
    validate(0,0);assert(!shift[4]);populate(0,0,0);assert(*std::max_element(mask.begin(),mask.end())==0);
    std::fill(cur.begin(),cur.end(),100);
    std::fill(prev.begin(),prev.end(),94);
    std::fill(old.begin(),old.end(),88);
    std::fill(raw.begin(),raw.end(),uchar4{100,100,100,255});
    validate(0,0);assert(!shift[0]&&!shift[1]);
    assert(draw(140,100,0)==100&&draw(140,100,1)==102);
    assert(selectProfile(L"Counter-Strike 2",0)==3);
    assert(selectProfile(L"League of Legends (TM) Client",0)==2);
    assert(selectProfile(L"Other",0)==1&&selectProfile(L"Counter-Strike 2",4)==4);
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
                if((abs(x-320)<2&&abs(y-184)<8)||(abs(x-320)<8&&abs(y-184)<2))v=prev[y*w+x];
                cur[y*w+x]=v;raw[y*stride+x]={v,v,v,255};
            }
            validate(dx,dy,fx,fy);
            assert(shift[0]==dx&&shift[1]==dy&&shift[4]);
            populate(fx,fy,1);populate(fx,fy,0);
            for(int x:{140,320,490}){
                blockIdx={x/32,23};threadIdx={x%32,0};
                predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,mask.data(),fx,fy,w);
                if(x==320)assert(abs(int(out[184*w+x].x)-cur[184*w+x])<=12);
                else{
                    float sx,sy;sourceXY(float(x),184,w,h,dx*.5f,dy*.5f,fx,fy,sx,sy);
                    assert(int(round(sy))*w+int(round(sx))==project(x,184,.5));
                }
            }
        }
    }
    // Off-center one-pixel stroke moves between test cases, outside all fixed UI.
    for(int pos:{47,183,471}){
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            int i=y*w+x;
            prev[i]=x==pos?255:Gray(40+x%100);
            cur[i]=x==pos?255:Gray(40+(x+w*100-12)%100);
            raw[y*stride+x]={cur[i],cur[i],cur[i],255};
        }
        shift[0]=12;shift[1]=0;shift[4]=1;
        populate(0,0,1);
        assert(draw(pos,132,0)==255);
        assert(draw(pos+6,132,0)==cur[132*w+pos+6]);
        assert(draw(pos+40,132,0)==cur[132*w+pos+34]);
        assert(mask[132*w+pos-1]>0&&mask[132*w+pos-1]<255);
        threadIdx={pos%32,4};blockIdx={pos/32,16};
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,nullptr,0,0,w);
        assert(out[132*w+pos].x!=255);
        populate(0,0,0);assert(history[132*w+pos]==255);
        cur[132*w+pos]=prev[132*w+pos-12];
        populate(0,0,0);assert(history[132*w+pos]==0);
    }
    // Driver-allocated luma rows can have a different pitch than color.
    int pitch=w+127;
    std::vector<Gray> padded(pitch*h,77);
    for(int y=0;y<h;y++)for(int x=0;x<w;x++){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        luminance(raw.data(),stride,padded.data(),pitch,w,h);
        assert(padded[y*pitch+x]==raw[y*stride+x].x);
        assert(padded[y*pitch+w]==77);
    }
    for(int i=0;i<512;i++)assert(checkSample(padded.data(),padded.data(),w,h,pitch,i,0,0,0,0)==0);
    acceptGlobal({48,0},100,500,shift);
    blockIdx={4,10};threadIdx={12,0};
    predict(raw.data(),stride,out.data(),w,h,.5f,shift,padded.data(),padded.data(),padded.data(),0,nullptr,0,0,pitch);
    assert(out[80*w+140].x==raw[80*stride+139].x);
}
