"""Teacher-only feature and overlay definitions copied from the verified training source.
These expensive five-RGB features are never needed in the student runtime."""
import cv2,numpy as np,torch
game="cs2"
W,H=256,160
rng=np.random.default_rng(171);torch.manual_seed(171);torch.set_num_threads(4);cv2.setNumThreads(1)
def rand(a,b):return int(rng.integers(a,b))
def features(fr):
    f=fr.astype(np.float32)/255.
    cur=f[-1];lum=(f[...,0]*.114+f[...,1]*.587+f[...,2]*.299)
    # Local edges and temporal per-pixel color stability, with neighborhood motion evidence.
    spread=np.max(f,axis=0)-np.min(f,axis=0)
    dif=np.abs(f[1:]-f[:-1]).mean((0,3))
    stable=spread.max(2)
    contrast=np.maximum(np.abs(lum[-1]-cv2.blur(lum[-1],(3,3))),np.abs(lum[-1]-cv2.blur(lum[-1],(7,7))))
    neigh=cv2.blur(stable,(9,9))
    edge=cv2.morphologyEx(lum[-1],cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))
    yy,xx=np.mgrid[:H,:W].astype(np.float32)
    xx=np.abs(xx-(W-1)/2)/(W/2);yy=np.abs(yy-(H-1)/2)/(H/2)
    stable3=cv2.blur(stable,(3,3));stable5=cv2.blur(stable,(5,5))
    return np.stack([cur[...,0],cur[...,1],cur[...,2],spread[...,0],spread[...,1],spread[...,2],dif,stable,contrast,neigh,edge,np.abs(neigh-stable),xx,yy,stable3,stable5,np.abs(stable3-stable),np.abs(stable5-stable),cv2.blur(edge,(5,5)),cv2.blur(contrast,(5,5))],axis=-1)

def overlay(kind):
    a=np.zeros((H,W),np.uint8);rgb=np.zeros((H,W,3),np.uint8)
    color=tuple(int(x) for x in rng.choice(np.array([[255,255,255],[50,255,50],[255,255,0],[30,190,255],[200,200,200],[40,40,255]],np.uint8),axis=0))
    if kind==1:
        if game=="cs2":
            x=W//2+rand(-6,7);y=H//2+rand(-6,7);gap=rand(0,9);length=rand(2,16);thick=rand(1,4)
            if rng.random()<.2:cv2.circle(a,(x,y),rand(1,4),255,-1,cv2.LINE_AA)
            else:
                for dx,dy in [(1,0),(-1,0),(0,1),(0,-1)]:cv2.line(a,(x+dx*gap,y+dy*gap),(x+dx*(gap+length),y+dy*(gap+length)),255,thick,cv2.LINE_AA)
                if rng.random()<.3:cv2.circle(a,(x,y),1,255,-1)
        else:
            # LoL has a pointer/targeting cursor, not an always-centred FPS reticle.
            x=rand(20,W-25);y=rand(20,H-30);k=rand(1,3)
            pts=np.array([(x,y),(x+3*k,y+14*k),(x+6*k,y+10*k),(x+10*k,y+15*k),(x+12*k,y+12*k),(x+8*k,y+8*k),(x+14*k,y+6*k)],np.int32)
            cv2.fillPoly(a,[pts],255,cv2.LINE_AA)
    elif kind==2:
        x=rand(4,W-92);y=rand(15,H-5)
        if game=="cs2":
            cv2.putText(a,str(rand(0,100))+"  "+str(rand(0,30)),(x,y),cv2.FONT_HERSHEY_SIMPLEX,float(rng.uniform(.35,.75)),255,rand(1,3),cv2.LINE_AA)
            if rng.random()<.5:cv2.rectangle(a,(x,y-12),(x+rand(16,55),y-9),255,-1)
        else:
            cv2.putText(a,str(rand(1,19))+"  "+str(rand(0,999)),(x,y),cv2.FONT_HERSHEY_SIMPLEX,float(rng.uniform(.3,.65)),255,1,cv2.LINE_AA)
            for j in range(rand(2,5)):
                xx=x+j*18;yy=max(0,y-32)
                cv2.rectangle(a,(xx,yy),(xx+15,yy+15),255,1)
                cv2.rectangle(a,(xx+2,yy+11),(xx+13,yy+13),255,-1)
            if rng.random()<.5:cv2.rectangle(a,(x,y-5),(x+rand(20,70),y-2),255,-1)
    rgb[a>0]=color
    if kind and rng.random()<.4:
        b=cv2.dilate(a,np.ones((3,3),np.uint8));a=np.maximum(a,b)
    if kind and rng.random()<.35:a=np.rint(a.astype(np.float32)*rng.uniform(.5,1)).astype(np.uint8)
    return rgb,a

