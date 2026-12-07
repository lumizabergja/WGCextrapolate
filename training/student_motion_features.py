import cv2,numpy as np
W,H=320,180
HISTORY=4
HORIZONS=(1,2,3)
SCALE=np.array([1920/W,1080/H],dtype=np.float32)
flow=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
flow.setUseSpatialPropagation(True)
def observed(prev,cur):
    # Current -> previous; match the sign of FG's backward flow.
    f=flow.calc(cur,prev,None)
    if f is None or not np.isfinite(f).all():return None
    g=np.median(f.reshape(-1,2),axis=0)*SCALE
    tiles=[]; confidence=[]
    for y in range(3):
        for x in range(4):
            a=f[y*60:(y+1)*60,x*80:(x+1)*80].reshape(-1,2)
            m=np.median(a,axis=0)
            tiles.append(m*SCALE-g)
            confidence.append(float(np.mean(np.linalg.norm((a-m)*SCALE,axis=1)<4.0)))
    return np.asarray(tiles,np.float32),g.astype(np.float32),np.asarray(confidence,np.float32)

def features(m,g,c):
    # History through current anchor only. No future inputs.
    X=[];Y=[];B=[];P=[]
    for i in range(HISTORY-1,len(m)-max(HORIZONS)):
        history=m[i-HISTORY+1:i+1]
        # 4 past local vectors + 4 past global vectors + confidence + tile coords
        xy=np.array([(x/3,y/2) for y in range(3) for x in range(4)],np.float32)
        feat=np.concatenate((history.transpose(1,0,2).reshape(12,-1),
             np.broadcast_to(g[i-HISTORY+1:i+1].reshape(1,-1),(12,8)),
             c[i-HISTORY+1:i+1].T,xy),axis=1)
        target=np.stack([m[i+1:i+1+h].sum(axis=0) for h in HORIZONS],axis=1).reshape(12,6)
        # Fixed previous recurrent readout, zero unknown future actions.
        # Baseline evaluated on same normalized motion target; no claim of
        # exact runtime elapsed-time rollout or rendered-frame quality.
        v=np.clip(m[i]/8,-1,1);a=np.clip((v-m[i-1]/8)*.5,-.3,.3);hidden=np.zeros_like(v)
        cumulative=np.zeros_like(v);pred=[]
        for _ in HORIZONS:
            q=np.clip(1.18615961*v+.41741279*a-.04175667*hidden-.24872123*np.tanh(v)+.05128436*np.tanh(a),-1.5,1.5)
            cumulative+=8*.5*(v+q)
            a=np.clip(a+.3*(q-v)-.3*a,-.75,.75);hidden+=.35*(q-hidden);v=q
            pred.append(cumulative.copy())
        base=np.stack(pred,axis=1).reshape(12,6)
        persist=np.concatenate([h*m[i] for h in HORIZONS],axis=1)
        # Retain motion boundaries, but reject unreliable gross optical-flow
        # outliers; report this selection in metrics.
        good=(np.max(np.abs(target),axis=1)<80)&(np.max(np.abs(feat[:,:16]),axis=1)<80)
        X.append(feat[good]);Y.append(target[good]);B.append(base[good]);P.append(persist[good])
    if not X:return None
    return tuple(np.concatenate(z) for z in (X,Y,B,P))

