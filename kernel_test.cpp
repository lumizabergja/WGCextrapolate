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
            predict(color.data(),stride,field.data(),pitch,out.data(),w,h,.5f,0,20,0,0,0,0,nullptr,0,nullptr);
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
                yaw,0,old,0,prev.data(),w,nullptr);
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
                yaw,tilt,0,0,nullptr,0,nullptr);
        return int(out[y*w+x].x);
    };
    assert(std::abs(frozen(720,540,.1f,0,0)-int(rgb[540*w+792].x))<=1);
    assert(std::abs(frozen(720,540,-.1f,0,0)-int(rgb[540*w+648].x))<=1);
    assert(frozen(720,540,.1f,.02f,7)==rgb[540*w+720].x);
    assert(frozen(720,420,.01f,0,7)!=rgb[420*w+720].x);
    assert(frozen(720,420,0,0,7)==rgb[420*w+720].x);
    for(int x:{0,w-1}) for(int y:{0,h-1}) frozen(x,y,-.35f,.35f,7);
    assert(cameraMotion(720,540,1440,1080,0,.01f).y>7.f);
    // Camera fit for off-center rays with simultaneous yaw and pitch.
    for(int x=200;x<1250;x+=70) for(int y=120;y<900;y+=65)
    for(float turn:{-.12f,-.01f,0.f,.02f,.12f}){
        auto a=angles(x,y,w,h,cameraMotion(x,y,w,h,turn,-.45f*turn));
        assert(fabsf(a.x-turn)<.00001f && fabsf(a.y+.45f*turn)<.00001f);
    }
    float pose[6]{};
    auto handoff=[&](float input,float seen,float expect){
        reconcile(pose,input,seen,0);
        assert(fabsf(pose[0]-expect)<.00001f);
    };
    handoff(.02f,0,.02f);
    for(int i=0;i<30;i++) handoff(.02f,.02f,.02f);
    handoff(-.02f,.02f,-.02f);
    handoff(0,-.02f,0);
    handoff(0,0,0);
    handoff(.01f,.01f,0);
    handoff(0,.02f,0);
    reconcile(pose,.03f,.01f,.1f);
    assert(pose[0]==0 && pose[1]==0);
    handoff(.01f,0,.01f);
    auto continuous=[&](float age,float yaw,unsigned mask){
        blockIdx={720/32,540/8};threadIdx={720%32,540%8};
        predict(rgb.data(),w,vec.data(),w/4,out.data(),w,h,age,mask,20,
                yaw,0,0,0,prev.data(),w,pose);
        return int(out[540*w+720].x);
    };
    assert(continuous(0,0,0)==rgb[540*w+727].x);
    assert(continuous(0,0,7)==rgb[540*w+720].x);
    handoff(10.f/720,10.f/720,.01f);
    assert(continuous(.5f,0,0)==continuous(0,0,0));
    assert(continuous(.5f,.01f,0)!=continuous(0,0,0));
    handoff(0,.01f,0);
    assert(continuous(0,0,0)==rgb[540*w+720].x);
    // Same source and history, changing only the user input.
    constexpr int W=96,H=72,S=W+3;
    std::vector<uchar4> input(S*H),masked(W*H),mid(W*H),finalImage(W*H);
    std::vector<float2> codes(W*H);
    for(int y=0;y<H;y++)for(int x=0;x<W;x++)
        input[y*S+x]=make_uchar4(20+2*x,10+3*y,90,255);
    auto simulate=[&](float mx,float my,unsigned mask,float age,const short2* flow){
        for(int pass=0;pass<3;pass++)for(int y=0;y<H;y++)for(int x=0;x<W;x++){
            blockIdx={x/32,y/8};threadIdx={x%32,y%8};
            if(!pass)condition6(input.data(),S,flow,W/4,masked.data(),W,H,age,mask,30,mx,my,0,0,nullptr,0,nullptr,codes.data());
            else filter6(pass==1?masked.data():mid.data(),masked.data(),pass==1?mid.data():finalImage.data(),codes.data(),W,H,pass-1,nullptr);
        }
        return finalImage[(H/2)*W+W/2];
    };
    auto zero=simulate(0,0,0,0,nullptr);
    for(int y=0;y<H;y++)for(int x=0;x<W;x++){
        auto p=finalImage[y*W+x],q=input[y*S+x];
        assert(p.x==q.x && p.y==q.y && p.z==q.z && p.w==255);
    }
    assert(simulate(.08f,0,0,0,nullptr).x>zero.x+5);
    assert(simulate(-.08f,0,0,0,nullptr).x<zero.x-5);
    assert(simulate(0,.08f,0,0,nullptr).y>zero.y+8);
    assert(simulate(.08f,0,7,0,nullptr).x==zero.x);
    assert(simulate(0,0,0,.6f,vec.data()).x>zero.x);
    assert(simulate(-.3f,0,0,.6f,vec.data()).x<zero.x);
    assert(fabsf(conditioned(100,0,0,0)-16)<.00001f);
    // V7 starts with one capture, then reads the last prediction. No flow,
    // additional capture, or earlier prediction is required to seed the loop.
    std::vector<uchar4> hist(W*H);
    auto tick7=[&](float dx,int fresh,unsigned mask=0){
        for(int pass=0;pass<3;pass++)for(int y=0;y<H;y++)for(int x=0;x<W;x++){
            blockIdx={x/32,y/8};threadIdx={x%32,y%8};
            if(pass==0)step7(input.data(),S,nullptr,0,masked.data(),W,H,0,mask,25,dx,0,0,0,
                          nullptr,0,nullptr,codes.data(),hist.data(),fresh);
            else filter6(pass==1?masked.data():mid.data(),masked.data(),pass==1?mid.data():finalImage.data(),
                         codes.data(),W,H,pass-1,pass==2?hist.data():nullptr);
        }
        return int(hist[H/2*W+W/2].x);
    };
    int seed=tick7(0,1),value=seed;
    for(int j=0;j<10;++j){
        int moved=tick7(.04f,0);
        assert(moved>value);value=moved;
    }
    assert(value>seed+32); // exceeded the one-tick filter radius
    assert(tick7(0,0)==value);
    assert(tick7(-.04f,0)<value);
    assert(tick7(0,1)==seed);
    for(int j=0;j<5;++j) assert(tick7(.04f,0,2)==seed);
}
