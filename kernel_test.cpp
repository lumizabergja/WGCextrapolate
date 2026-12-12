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
    int shift[5]{};
    std::vector<Gray> left((w/4)*(h/4)),right(left.size());
    auto estimate=[&](float fx=0,float fy=0){
        for(int y=0;y<h/4;y++)for(int x=0;x<w/4;x++){
            blockIdx={x/32,y/8};threadIdx={x%32,y%8};
            shrink(prev.data(),left.data(),w,h);
            shrink(cur.data(),right.data(),w,h);
        }
        int anchor=2112;
        for(int stage=0;stage<2;stage++){
            int ranks[256],slots[256],cost[289]{};
            for(int i=0;i<256;i++){
                ranks[i]=2147483647;slots[i]=0;
                for(int j=i;j<(stage?99:289);j+=256){
                    for(int n=0;n<256;n++)
                        cost[j]+=evaluate(stage?prev.data():left.data(),stage?cur.data():right.data(),w,h,fx,fy,shift,stage,j,n,anchor);
                    int id=candidate(j,stage,shift,anchor);
                    assert(id>=0&&id<65*65);
                    int r=rankShift(cost[j],id);
                    if(r<ranks[i]){ranks[i]=r;slots[i]=j;}
                }
            }
            for(int n=128;n;n>>=1)for(int i=0;i<n;i++)
                if(ranks[i+n]<ranks[i]){ranks[i]=ranks[i+n];slots[i]=slots[i+n];}
            int id=candidate(slots[0],stage,shift,anchor);
            if(stage)selectShift(cost[slots[0]],cost[98],id,shift);
            else anchor=id;
        }
    };
    std::vector<Gray> history(w*h),mask(w*h);
    auto populate=[&](float fx,float fy,int reset){
        for(int pass=0;pass<2;pass++)
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            blockIdx={x/32,y/8};threadIdx={x%32,y%8};
            if(pass==0) classify(cur.data(),prev.data(),history.data(),w,h,shift,fx,fy,reset);
            else feather(history.data(),mask.data(),w,h);
        }
    };
    auto draw=[&](int x,int y,int local){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),local,mask.data(),0,0);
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
            luminance(raw.data(),stride,cur.data(),w,h);
            assert(cur[i]==v);
        }
        estimate();
        fprintf(stderr,"%d %d -> %d %d %d\n",dx,dy,shift[0],shift[1],shift[4]);
        assert(shift[4]&&shift[0]==dx&&shift[1]==dy);
        populate(0,0,1);
        populate(0,0,0);
        assert(draw(140,100,0)==cur[(100-dy/2)*w+140-dx/2]);
        if(abs(dx)>=8||dy!=0) assert(abs(int(draw(250,220,0))-cur[220*w+250])<=12);
        assert(abs(int(draw(600,340,0))-cur[340*w+600])<=12);
    }
    for(auto& x:cur)x=rng()%256;
    estimate();assert(!shift[4]);populate(0,0,0);assert(*std::max_element(mask.begin(),mask.end())==0);
    std::fill(cur.begin(),cur.end(),100);
    std::fill(prev.begin(),prev.end(),94);
    std::fill(old.begin(),old.end(),88);
    std::fill(raw.begin(),raw.end(),uchar4{100,100,100,255});
    estimate();assert(!shift[0]&&!shift[1]);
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
            estimate(fx,fy);
            fprintf(stderr,"mode%d %d %d -> %d %d\n",mode,dx,dy,shift[0],shift[1]);
            assert(shift[0]==dx&&shift[1]==dy&&shift[4]);
            populate(fx,fy,1);populate(fx,fy,0);
            for(int x:{140,320,490}){
                blockIdx={x/32,23};threadIdx={x%32,0};
                predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,mask.data(),fx,fy);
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
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,nullptr,0,0);
        assert(out[132*w+pos].x!=255);
        populate(0,0,0);assert(history[132*w+pos]==255);
        cur[132*w+pos]=prev[132*w+pos-12];
        populate(0,0,0);assert(history[132*w+pos]==0);
    }
    // Alternate directions and test offsets between coarse grid points.
    for(auto& pixel:prev)pixel=Gray(rng()%256);
    for(int dx:{-29,19,-15,31,-3,1})for(int dy:{21,-11,1}){
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)
            cur[y*w+x]=prev[((y-dy+h)%h)*w+(x-dx+w)%w];
        estimate();
        assert(shift[4]&&shift[0]==dx&&shift[1]==dy);
        int x=140,y=100;
        float sx=x-dx*.5f,sy=y-dy*.5f;
        int i=int(sy)*w+int(sx);
        for(int j:{i,i+1,i+w,i+w+1}){
            Gray c=cur[j];raw[(j/w)*stride+j%w]={c,c,c,255};
        }
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,nullptr,0,0);
        assert(out[y*w+x].x==std::nearbyint((cur[i]+cur[i+1]+cur[i+w]+cur[i+w+1])*.25f));
    }
}
