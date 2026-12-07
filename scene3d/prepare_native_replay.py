"""Convert one existing SceneFlow output into the strict NGX replay format.
Offline diagnostic only; no claim of calibrated game depth or vendor MV units.
Requires Python 3.8+ (stdlib only)."""
import argparse, math, struct
from pathlib import Path
from array import array
def read_float(path,n):
    a=array("f")
    with path.open("rb") as f:a.frombytes(f.read())
    if len(a)!=n:raise ValueError(f"{path}: expected {n} floats")
    return a
def mul(a,b):
    return [sum(a[i*4+k]*b[k*4+j] for k in range(4)) for i in range(4) for j in range(4)]
def run(args):
    src=Path(args.source);dst=Path(args.output);w,h=args.width,args.height;n=w*h
    if not(32<=w<=4096 and 32<=h<=4096 and 0<args.near<args.far):raise ValueError("invalid extent or clipping planes")
    rgb=read_float(src/"rgb.f32",3*n);depth=read_float(src/"depth.f32",n)
    xyz=read_float(src/"world-xyz.f32",3*n);delta=read_float(src/"world-displacement.f32",3*n)
    validity=(src/"validity.u8").read_bytes()
    if len(validity)!=n:raise ValueError("invalid geometry validity length")
    e=read_float(src/"extrinsics.f32",12);k=read_float(src/"intrinsics.f32",9)
    fx,fy,cx,cy=k[0],k[4],k[2],k[5]
    if not all(math.isfinite(v) for v in (*e,*k)) or fx<=0 or fy<=0:raise ValueError("invalid camera")
    # DA3 camera has y down. D3D row-vector view uses y up and z forward.
    view=[e[0],-e[4],e[8],0,e[1],-e[5],e[9],0,e[2],-e[6],e[10],0,e[3],-e[7],e[11],1]
    q=args.far/(args.far-args.near)
    proj=[2*fx/w,0,0,0,0,2*fy/h,0,0,2*(cx+.5)/w-1,1-2*(cy+.5)/h,q,1,0,0,-args.near*q,0]
    yaw,pitch=math.radians(args.yaw),math.radians(args.pitch)
    cyaw,syaw,cp,sp=math.cos(yaw),math.sin(yaw),math.cos(pitch),math.sin(pitch)
    rotation=[cyaw,syaw*sp,syaw*cp,0,0,cp,-sp,0,-syaw,cyaw*sp,cyaw*cp,0,0,0,0,1]
    target=mul(view,rotation)
    def pixel(p):
        x,y,z=[sum(e[4*j+i]*p[i] for i in range(3))+e[4*j+3] for j in range(3)]
        if not all(math.isfinite(v) for v in (x,y,z)) or z<=0:return None
        return fx*x/z+cx,fy*y/z+cy,z
    color=bytearray(4*n);mask=bytearray(n);zout=array("f");motion=bytearray()
    accepted=0
    for i,z in enumerate(depth):
        p=xyz[3*i:3*i+3];d=delta[3*i:3*i+3]
        valid=validity[i] in (1,2) and math.isfinite(z) and args.near<=z<=args.far
        now=pixel(p) if valid else None
        valid=valid and now is not None and abs(now[2]-z)<=max(.001,.01*z)
        # Reject geometric pixels that do not correspond to the color texel.
        if valid:valid=abs(now[0]-(i%w))<=.55 and abs(now[1]-(i//w))<=.55
        if valid:
            zout.append(min(1,max(0,q-args.near*q/z)));accepted+=1
        else:zout.append(1.);mask[i]=255
        prev=pixel([p[j]-d[j] for j in range(3)]) if valid and validity[i]==2 else None
        # Current-to-source pixel displacement. NGX scale/sign require GPU validation.
        dx,dy=(prev[0]-now[0],prev[1]-now[1]) if prev is not None else (0.,0.)
        motion.extend(struct.pack("<ee",max(-65504,min(65504,dx)),max(-65504,min(65504,dy))))
        for j,v in enumerate(rgb[3*i:3*i+3]):
            color[4*i+j]=round(255*min(1,max(0,v))) if math.isfinite(v) else 0
        color[4*i+3]=255
    if accepted==0:raise ValueError("no valid matching geometry; refusing flat-depth replay")
    dst.mkdir(parents=True,exist_ok=True)
    (dst/"extent.txt").write_text(f"{w} {h}\n")
    (dst/"color.rgba").write_bytes(color);(dst/"depth-ndc.f32").write_bytes(zout.tobytes())
    (dst/"motion.f16x2").write_bytes(motion);(dst/"no-warp.u8").write_bytes(mask)
    (dst/"matrices.f32").write_bytes(struct.pack("<48f",*(proj+view+target)))
    (dst/"geometry-info.txt").write_text(f"Accepted geometry {accepted}/{n}; invalid pixels masked. Relative scene units; clip near={args.near}, far={args.far}; motion convention experimental.\n")
    print(f"Prepared {accepted}/{n} matching geometry pixels for native NGX replay")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source");p.add_argument("output")
    p.add_argument("width",type=int);p.add_argument("height",type=int)
    p.add_argument("--near",type=float,default=.1);p.add_argument("--far",type=float,default=1000.)
    p.add_argument("--yaw",type=float,default=1.);p.add_argument("--pitch",type=float,default=0.)
    run(p.parse_args())
