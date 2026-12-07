"""Deterministic fixture and converter tests, not DA3 inference."""
from pathlib import Path
from array import array
import argparse, math, struct
from prepare_native_replay import run
def write(path,values):path.write_bytes(array("f",values).tobytes())
def test(out):
    w=h=64;n=w*h;fx=fy=48.;cx=cy=31.5
    out=Path(out);source=out/"synthetic-input";source.mkdir(parents=True,exist_ok=True)
    rgb=[];z=[];xyz=[];mv=[];valid=bytearray()
    for y in range(h):
        for x in range(w):
            d=2. if x<w//2 else 5.
            rgb.extend((x/(w-1),y/(h-1),1. if x<w//2 else .15))
            z.append(d);xyz.extend(((x-cx)*d/fx,(y-cy)*d/fy,d))
            mv.extend((.1,0,0) if x<w//2 else (0,0,0))
            valid.append(0 if x==0 else 2 if x<w//2 else 1)
    for name,values in (("rgb",rgb),("depth",z),("world-xyz",xyz),("world-displacement",mv),
                        ("extrinsics",[1,0,0,0,0,1,0,0,0,0,1,0]),("intrinsics",[fx,0,cx,0,fy,cy,0,0,1])):
        write(source/(name+".f32"),values)
    (source/"validity.u8").write_bytes(valid)
    dst=out/"replay"
    run(argparse.Namespace(source=source,output=dst,width=w,height=h,near=.1,far=1000.,yaw=1.,pitch=0.))
    a=array("f");a.frombytes((dst/"depth-ndc.f32").read_bytes())
    mask=(dst/"no-warp.u8").read_bytes()
    flow=(dst/"motion.f16x2").read_bytes()
    assert len(a)==n and len(mask)==n and len(flow)==4*n
    assert abs(a[2]-(1000/999.9)*(1-.1/2))<1e-6
    assert abs(a[40]-(1000/999.9)*(1-.1/5))<1e-6 and a[40]>a[2]
    assert mask[0]==255 and a[0]==1 and mask[2]==0
    dx,dy=struct.unpack_from("<ee",flow,8)
    assert abs(dx+2.4)<.002 and dy==0
    assert struct.unpack_from("<ee",flow,40*4)==(0.,0.)
    assert len((dst/"matrices.f32").read_bytes())==192
    print("PASS: depth projection, nonflat geometry, motion sign, invalid mask, camera layout")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output");test(p.parse_args().output)
