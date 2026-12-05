# Compare the normalized texture coordinates with Extrap2's manual
# interpolation on even and odd sizes, including clamped edges.
import random, math
r=random.Random(301)
def sample(a,x,y):
    h=len(a);w=len(a[0])
    x0=math.floor(x);y0=math.floor(y);tx=x-x0;ty=y-y0
    def at(i,j):return a[min(h-1,max(0,j))][min(w-1,max(0,i))]
    return (at(x0,y0)*(1-tx)+at(x0+1,y0)*tx)*(1-ty)+(at(x0,y0+1)*(1-tx)+at(x0+1,y0+1)*tx)*ty
for w,h in [(16,12),(17,13),(1,1),(19,20)]:
    fw,fh=(w+3)//4,(h+3)//4
    flow=[[r.uniform(-10,10) for _ in range(fw)] for _ in range(fh)]
    color=[[r.random() for _ in range(w)] for _ in range(h)]
    for y in range(h):
        for x in range(w):
            gx=(x+.5)/4-.5;gy=(y+.5)/4-.5
            u=(x+.5)/(4*fw);v=(y+.5)/(4*fh)
            assert abs(sample(flow,gx,gy)-sample(flow,u*fw-.5,v*fh-.5))<1e-10
            dx=r.uniform(-4,4);dy=r.uniform(-4,4)
            assert abs(sample(color,x+dx,y+dy)-sample(color,((x+.5+dx)/w)*w-.5,((y+.5+dy)/h)*h-.5))<1e-10
print("Extrap3 texture-coordinate equivalence: PASS (ideal filtering; not GPU timing)")
