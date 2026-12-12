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
    auto estimate=[&]{
        int best=0;
        for(int id=0;id<4225;id++){
            costs[id]=0;
            for(int n=0;n<512;n++) costs[id]+=sampleCost(prev.data(),cur.data(),w,h,n,id);
            if(rankShift(costs,id)<rankShift(costs,best))best=id;
        }
        selectShift(costs,best,shift);
    };
    auto draw=[&](int x,int y,int local){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),local,250,220);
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
}
