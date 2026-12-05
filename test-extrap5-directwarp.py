import itertools, struct
def signed16(x):
    return x-65536 if x>=32768 else x
def decode(p):
    return signed16(p&65535)/32,signed16((p>>16)&65535)/32
for x,y in itertools.product([-32768,-1025,-32,-1,0,1,32,1025,32767],repeat=2):
    p=int.from_bytes(struct.pack("<hh",x,y),"little")
    assert decode(p)==(x/32,y/32)
for w,h in [(1920,1080),(1280,960),(17,13),(1,1),(9,8),(5,7)]:
    fw,fh=(w+3)//4,(h+3)//4
    def axis(extent,grid):
        return [max(0,min(extent,4*n-2)) for n in range(grid+2)]
    x,y=axis(w,fw),axis(h,fh)
    assert x[0]==y[0]==0 and x[-1]==w and y[-1]==h
    assert all(a<=b for a,b in zip(x,x[1:]))
    assert all(a<=b for a,b in zip(y,y[1:]))
    assert all(0<=max(0,min(fw-1,n-1))<fw for n in range(fw+2))
    assert all(0<=max(0,min(fh-1,n-1))<fh for n in range(fh+2))
    assert sum((b-a)*(d-c) for a,b in zip(x,x[1:]) for c,d in zip(y,y[1:]))==w*h
    print(f"{w}x{h}: {2*(fw+2)*(fh+1)} vertex invocations before caching")
print("DirectWarp packed signed-vector decode and mesh coverage: PASS")
