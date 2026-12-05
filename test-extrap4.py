import math
for w,h in [(1920,1080),(1280,960),(17,13),(1,1),(9,8)]:
    cols,rows=(w+7)//8,(h+7)//8
    x=[min(8*i,w) for i in range(cols+1)]
    y=[min(8*i,h) for i in range(rows+1)]
    assert x[0]==0 and x[-1]==w and y[0]==0 and y[-1]==h
    assert all(a<b for a,b in zip(x,x[1:]))
    assert all(a<b for a,b in zip(y,y[1:]))
    area=sum((x[i+1]-x[i])*(y[j+1]-y[j]) for j in range(rows) for i in range(cols))
    assert area==w*h
    # Both triangles of each quad interpolate affine source UV exactly.
    def uv(px,py):return ((px+0.12*py+2)/w,(py-0.04*px+1)/h)
    for i,j in [(0,0),(cols-1,rows-1)]:
        for vertices in [((x[i],y[j]),(x[i],y[j+1]),(x[i+1],y[j])),((x[i+1],y[j]),(x[i],y[j+1]),(x[i+1],y[j+1]))]:
            p=[sum(v[k] for v in vertices)/3 for k in range(2)]
            q=[sum(uv(*v)[k] for v in vertices)/3 for k in range(2)]
            assert max(abs(a-b) for a,b in zip(q,uv(*p)))<1e-10
    print(f"{w}x{h}: {cols}x{rows} cells, {2*(cols+1)*rows} VS invocations before caching")
print("Extrap4 mesh coverage and affine UV interpolation: PASS")
