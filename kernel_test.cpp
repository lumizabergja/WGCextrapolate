// Exercise the CUDA sampling math on the CPU with padded rows and odd widths.
#include <algorithm>
#include <cassert>
#include <cmath>
#include <vector>
#include "camera.h"
using std::min;
#define __global__
#define __device__
struct uchar4 { unsigned char x,y,z,w; };
struct short2 { short x,y; };
struct float2 { float x,y; };
float2 make_float2(float x,float y){return {x,y};}
uchar4 make_uchar4(unsigned char x,unsigned char y,unsigned char z,unsigned char w){return {x,y,z,w};}
int __float2int_rn(float x){return int(std::nearbyint(x));}
struct Coord {int x,y;} blockIdx{},blockDim{32,8},threadIdx{};
#include "kernels.cu"
int main(){
    for(int w=1;w<=65;w++) for(int h=1;h<=17;h++){
        int stride=w+7,pitch=(w+3)/4+1;
        std::vector<uchar4> color(stride*h),out(w*h);
        std::vector<unsigned char> gray(stride*h,222);
        std::vector<short2> field(pitch*((h+3)/4),{-64,0});
        for(int y=0;y<h;y++) for(int x=0;x<w;x++)
            color[y*stride+x]=make_uchar4(x,x,x,0);
        for(int y=0;y<h;y++) for(int x=0;x<w;x++){
            blockIdx={x/32,y/8};
            threadIdx={x%32,y%8};
            luminance(color.data(),stride,gray.data(),stride,w,h);
            predict(color.data(),stride,field.data(),pitch,out.data(),w,h,.5f,0,20,0,0,0,0,nullptr,0);
            assert(gray[y*stride+x]==x && gray[y*stride+w]==222);
            assert(out[y*w+x].x==std::max(x-1,0));
        }
    }

    auto c=correction({0,0},{10,10},{20,0},1.5f,.005,.001);
    assert(c.x>c.oldX && c.y<0 && c.oldY>0);
    assert(correction({},{},{uint32_t(-1),0},1.5f,.005,0).x<0);
    assert(correction({},{},{99999,0},1.5f,.005,0).x==.35f);
    for(int h:{720,960,1080,1440}){
        int w=h*4/3;
        assert(protect(w/2,h/2,w,h,2,20)==1);
        assert(protect(w/2+int(h*.04),h/2,w,h,2,20)==0);
        assert(protect(w*.1f,h*.1f,w,h,1,20)==1);
        assert(protect(w*.8f,h*.8f,w,h,4,20)==1);
        assert(protect(w*.2f,h*.8f,w,h,4,20)==0);
        assert(protect(w*.2f,h*.8f,w,h,12,20)==1);
        assert(protect(w*.5f,h*.4f,w,h,7,20)==0);
    }
    const int w=1440,h=1080;
    std::vector<uchar4> rgb(w*h),out(w*h);
    std::vector<unsigned char> prev(w*h);
    std::vector<short2> vec(w*h/16,{0,0});
    for(int j=0;j<w*h;++j) rgb[j]=make_uchar4(j%251,0,0,255);
    auto sample=[&](int x,int y,unsigned mask,float yaw,float old){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(rgb.data(),w,vec.data(),w/4,out.data(),w,h,.5f,mask,20,
                yaw,0,old,0,prev.data(),w);
        return int(out[y*w+x].x);
    };
    for(auto pt:std::vector<Coord>{{720,540},{100,80},{1100,900},{690,540}}){
        int offset=pt.y*w+pt.x;
        assert(sample(pt.x,pt.y,23,.04f,0)==rgb[offset].x);
    }
    assert(sample(720,540,7,.04f,0)==rgb[540*w+720].x);
    assert(sample(690,540,7,.04f,0)==rgb[540*w+690].x);
    for(int y=78;y<=82;y++) for(int x=98;x<=102;x++) rgb[y*w+x]=make_uchar4(0,0,0,255);
    assert(selective(100,80,w,h,7,20,rgb.data(),w,prev.data(),w,vec.data(),w/4)<.5f);
    rgb[80*w+100]=make_uchar4(255,255,255,255);
    prev[80*w+100]=255;
    assert(sample(100,80,7,.04f,0)==255);
    assert(sample(720,540,0,.01f,0)==rgb[540*w+727].x);
    std::fill(vec.begin(),vec.end(),short2{320,0});
    assert(sample(720,540,0,5.f/720,10.f/720)==rgb[540*w+725].x);

    // Single frozen capture with neither previous image nor optical flow.
    auto frozen=[&](int x,int y,float yaw,float tilt,unsigned mask){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(rgb.data(),w,nullptr,0,out.data(),w,h,0,mask,20,
                yaw,tilt,0,0,nullptr,0);
        return int(out[y*w+x].x);
    };
    assert(std::abs(frozen(720,540,.1f,0,0)-int(rgb[540*w+792].x))<=1);
    assert(std::abs(frozen(720,540,-.1f,0,0)-int(rgb[540*w+648].x))<=1);
    assert(frozen(720,540,.1f,.02f,7)==rgb[540*w+720].x);
    assert(frozen(720,420,.01f,0,7)!=rgb[420*w+720].x);
    assert(frozen(720,420,0,0,7)==rgb[420*w+720].x);
    for(int x:{0,w-1}) for(int y:{0,h-1}) frozen(x,y,-.35f,.35f,7);
    assert(cameraMotion(720,540,1440,1080,0,.01f).y>7.f);
}
