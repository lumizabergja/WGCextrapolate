"""Hard native compositor contract. All predictions are made from real frames;
protected pixels are copied, never synthesized. A detection error is still possible.
This CPU reference is a test oracle for the later GPU compositor."""
import numpy as np
def union_mask(hud_probability,hand_probability,gun_probability,hud_threshold,hand_threshold,gun_threshold,manual=None):
    h=np.asarray(hud_probability)
    if h.shape[-1]!=3:raise ValueError("three HUD classes required")
    mask=(h[...,1:].max(-1)>=hud_threshold)|(np.asarray(hand_probability)>=hand_threshold)|(np.asarray(gun_probability)>=gun_threshold)
    if manual is not None:mask|=np.asarray(manual,dtype=bool)
    return mask
def native_composite(real,generated,mask):
    if real.shape!=generated.shape or real.dtype!=generated.dtype or real.shape[:2]!=mask.shape:raise ValueError("shape or format mismatch")
    return np.where(mask[...,None],real,generated)
if __name__=="__main__":
    rng=np.random.default_rng(7)
    for w,h in ((1280,960),(1440,1080),(1920,1080)):
        real=rng.integers(0,256,(h,w,4),dtype=np.uint8);warped=rng.integers(0,256,real.shape,dtype=np.uint8)
        hud=np.zeros((h,w,3),np.float32);hud[...,0]=1
        hud[h//2-2:h//2+3,w//2-8:w//2+9]=[0,1,0]
        hud[-80:,-200:]=[0,0,1]
        hand=np.zeros((h,w),np.float32);gun=hand.copy();hand[-240:,-420:]=.95;gun[-380:-240,-320:-140]=.95
        mask=union_mask(hud,hand,gun,.5,.5,.5)
        final=native_composite(real,warped,mask)
        assert np.array_equal(final[mask],real[mask])
        assert np.array_equal(final[~mask],warped[~mask])
        print(f"PASS {w}x{h} exact source copy for all selected pixels",flush=True)
