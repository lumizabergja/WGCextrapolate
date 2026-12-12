#include "profile.h"
#include "scene.h"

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
// CPU emulation of the 4x4 average used by the CUDA preparation pass.
void quarter(const Gray* src,Gray* dst,int w,int h,int x,int y){
    assert(x<w/4&&y<h/4);
    int sum=0;
    for(int a=0;a<4;a++)for(int b=0;b<4;b++)sum+=src[(4*y+a)*w+4*x+b];
    dst[y*(w/4)+x]=Gray((sum+8)/16);
}
void tiled(const Gray* cur,const Gray* prev,const Gray* history,Gray* next,Gray* mask,
           int w,int h,const int* shift,float fx,float fy,int reset){
    Gray tile[34*18];
    for(int oy=0;oy<h;oy+=16)for(int ox=0;ox<w;ox+=32){
        for(int t=0;t<256;t++)fillTile(tile,t,ox,oy,cur,prev,history,w,h,shift,fx,fy,reset);
        for(int t=0;t<256;t++)saveTile(tile,t,ox,oy,next,mask,w,h);
    }
}
void verifyTiles(){
    std::mt19937 rng(194);
    for(int w:{1,3,31,32,33,127,321,641,1920})for(int h:{1,15,16,17,43}){
        std::vector<Gray> a(w*h),b(w*h),hist(w*h),next(w*h),mask(w*h),ref(w*h);
        for(auto& v:a)v=Gray(rng());
        for(auto& v:b)v=Gray(rng());
        for(auto& v:hist)v=Gray(rng());
        for(int j=0;j<5;j++){
            int d[5]={j==0?0:5,j==0?0:-3,0,0,j!=4};
            float fx=j==2?w*.5f:0,fy=j==2?h*.667f:0;
            tiled(a.data(),b.data(),hist.data(),next.data(),mask.data(),w,h,d,fx,fy,j==3);
            for(int i=0;i<w*h;i++)ref[i]=confidenceAt(a.data(),b.data(),hist.data(),i%w,i/w,w,h,d,fx,fy,j==3);
            assert(next==ref);
            for(int i=0;i<w*h;i++){
                int x=i%w,y=i/w;
                assert(mask[i]==edgeWeight(ref[i],ref[x?i-1:i],ref[x+1<w?i+1:i],
                                           ref[y?i-w:i],ref[y+1<h?i+w:i]));
            }
        }
    }
}
void testScene(int w,int h,int mode){
    std::vector<unsigned> image((w+16)*h);
    std::vector<Gray> prev(w*h),cur(w*h),old(w*h),history(w*h),mask(w*h);
    std::vector<Gray> small[2];
    for(int k=0;k<2;k++){
        makeScene(image.data(),w,h,w+16,mode,k);
        auto& plane=k?cur:prev;
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)
            plane[y*w+x]=Gray(image[y*(w+16)+x]);
        small[k].resize(w*h/16);
        for(int y=0;y<h/4;y++)for(int x=0;x<w/4;x++)
            quarter(plane.data(),small[k].data(),w,h,x,y);
    }
    int anchor=origin,shift[5]{};
    float fx=mode==3?w*.5f:0,fy=mode==3?h*(2.f/3.f):0;
    for(int stage=0;stage<2;stage++){
        int best=2147483647,select=0,cost[289]{};
        for(int j=0;j<(stage?99:289);j++){
            for(int i=0;i<256;i++)cost[j]+=evaluate(stage?prev.data():small[0].data(),
                stage?cur.data():small[1].data(),w,h,fx,fy,shift,stage,j,i,anchor);
            int r=rankShift(cost[j],candidate(j,stage,shift,anchor));
            if(r<best){best=r;select=j;}
        }
        anchor=candidate(select,stage,shift,anchor);
        if(stage)selectShift(cost[select],cost[98],anchor,shift);
    }
    assert(shift[0]==8&&shift[1]==4&&shift[4]);
    tiled(cur.data(),prev.data(),old.data(),history.data(),mask.data(),w,h,shift,fx,fy,1);
    assert(mask[(h/2)*w+w/2]==255);
}
// Exercise the same candidate scoring and selection with the recovery window.
void verifyWide(){
    const int w=1024,h=768;
    std::vector<Gray> prev(w*h),cur(w*h),a(w*h/16),b(w*h/16);
    // Natural-ish low-frequency texture, so quarter-scale samples retain structure.
    std::mt19937 rng(198);
    std::vector<int> seed((w/8+2)*(h/8+2));
    for(auto& v:seed)v=rng()%256;
    int pitch=w/8+2;
    for(int y=0;y<h;y++)for(int x=0;x<w;x++){
        int i=(y/8)*pitch+x/8,u=x%8,v=y%8;
        prev[y*w+x]=Gray(((8-v)*((8-u)*seed[i]+u*seed[i+1])+v*((8-u)*seed[i+pitch]+u*seed[i+pitch+1])+32)/64);
    }
    for(int y=0;y<h/4;y++)for(int x=0;x<w/4;x++)quarter(prev.data(),a.data(),w,h,x,y);
    for(int dx:{-120,-71,43,92,128})for(int dy:{-55,0,67}){
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)
            cur[y*w+x]=prev[((y-dy+h)%h)*w+(x-dx+w)%w];
        for(int y=0;y<h/4;y++)for(int x=0;x<w/4;x++)quarter(cur.data(),b.data(),w,h,x,y);
        int shift[5]{},anchor=origin;
        for(int stage=0;stage<2;stage++){
            int count=stage?171:1089,best=2147483647,selected=0;
            std::vector<int> costs(count);
            for(int j=0;j<count;j++){
                for(int i=0;i<256;i++)costs[j]+=evaluate(stage?prev.data():a.data(),stage?cur.data():b.data(),w,h,0,0,shift,stage,j,i,anchor,1);
                int rank=rankShift(costs[j],candidate(j,stage,shift,anchor,1));
                if(rank<best){best=rank;selected=j;}
            }
            int id=candidate(selected,stage,shift,anchor,1);
            if(stage)selectShift(costs[selected],costs.back(),id,shift);else anchor=id;
        }
        assert(shift[4]&&shift[0]==dx&&shift[1]==dy);
    }
    assert(subpixel(300,100,200)>.16f&&subpixel(300,100,200)<.17f);
    assert(subpixel(100,100,100)==0&&subpixel(-1,100,200)==0);
    int d[5]{};selectShift(8000,8300,encode(22,0),d);assert(!d[4]);
    selectShift(100,100,origin,d);assert(d[4]&&!d[0]&&!d[1]);
}
int main(){
    verifyTiles();
    verifyWide();
    testScene(1920,1080,2);
    testScene(1280,960,3);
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
            quarter(prev.data(),left.data(),w,h,x,y);
            quarter(cur.data(),right.data(),w,h,x,y);
        }
        int anchor=origin;
        for(int stage=0;stage<2;stage++){
            int ranks[256],slots[256],cost[289]{};
            for(int i=0;i<256;i++){
                ranks[i]=2147483647;slots[i]=0;
                for(int j=i;j<(stage?99:289);j+=256){
                    for(int n=0;n<256;n++)
                        cost[j]+=evaluate(stage?prev.data():left.data(),stage?cur.data():right.data(),w,h,fx,fy,shift,stage,j,n,anchor);
                    int id=candidate(j,stage,shift,anchor);
                    assert(id>=0&&id<side*side);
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
    std::vector<Gray> nextHistory(w*h);
    auto populate=[&](float fx,float fy,int reset){
        tiled(cur.data(),prev.data(),history.data(),nextHistory.data(),mask.data(),w,h,shift,fx,fy,reset);
        history.swap(nextHistory);
    };
    auto draw=[&](int x,int y,int local){
        blockIdx={x/32,y/8};threadIdx={x%32,y%8};
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),local,mask.data(),0,0,nullptr);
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
            cur[i]=grayOf(raw[y*stride+x]);
            assert(cur[i]==v);
        }
        estimate();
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
            assert(shift[0]==dx&&shift[1]==dy&&shift[4]);
            populate(fx,fy,1);populate(fx,fy,0);
            for(int x:{140,320,490}){
                blockIdx={x/32,23};threadIdx={x%32,0};
                predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,mask.data(),fx,fy,nullptr);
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
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,nullptr,0,0,nullptr);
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
        predict(raw.data(),stride,out.data(),w,h,.5f,shift,cur.data(),prev.data(),old.data(),0,nullptr,0,0,nullptr);
        assert(out[y*w+x].x==std::nearbyint((cur[i]+cur[i+1]+cur[i+w]+cur[i+w+1])*.25f));
    }
    return 0;
}
