// Exercise the CUDA sampling math on the CPU with padded rows and odd widths.
#include <algorithm>
#include <cassert>
#include <cmath>
#include <vector>
using std::min;
using std::max;
#define __constant__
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
    short2 src[12]{},dst[12]{};
    src[4]={1,0}; src[5]={12,-12}; threadIdx={1,1}; refine(src,dst,4,3,3);
    assert(dst[5].x<12 && dst[5].y>-12);
    threadIdx={0,1}; refine(src,dst,4,3,3); assert(dst[4].x==1);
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
            predict(color.data(),stride,field.data(),pitch,out.data(),w,h,.5f);
            assert(gray[y*stride+x]==x && gray[y*stride+w]==222);
            assert(out[y*w+x].x==std::max(x-1,0));
        }
    }
}
