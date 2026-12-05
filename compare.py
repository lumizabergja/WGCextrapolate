import numpy as np
x=np.arange(192)
def run(shift,boundary,new,moving_bg=0):
    width=44
    def render(time):
        start=boundary+shift*time
        # Distinct, textured foreground/background moving independently.
        bg=.2+.08*np.sin((x-moving_bg*time)*.35)
        fg=.75+.13*np.sin((x-shift*time)*.7)
        return np.where((x>=start)&(x<start+width),fg,bg)
    prev,cur,target=[render(t) for t in (-1,0,.5)]
    g=np.arange(48)*4+1.5
    field=np.where((g>=boundary)&(g<boundary+width),-shift,-moving_bg)
    flow=lambda p:np.interp(p,g,field)
    v0=flow(x); v=v0.copy(); out=cur.copy();best=np.ones(len(x))
    for k in range(6 if new else 2):
        if k>=2:v=flow(x+(8,-8,0,0)[k-2])
        q=x+.5*v
        m=flow(q);old=q+m;color=np.interp(q,x,cur)
        score=abs(color-np.interp(old,x,prev))/.24+abs(.5*(m-v))/3
        if new:score+=.04/(1+abs(m))
        ok=(score<best)&(q>=0)&(q<192)&(old>=0)&(old<192)&(abs(m)<=.12*192)
        if k>=2:ok &=abs(v-v0)>=.25
        best[ok]=score[ok];out[ok]=color[ok];v=m
    return np.abs(out-target)[20:-20].mean()
for bg in [0,4,-4]:
 a=np.array([[run(d,b,v,bg) for v in (False,True)] for d in (-12,-8,-4,4,8,12) for b in range(61,65)])
 print(bg,a.mean(0), 'wins',sum(a[:,1]<a[:,0]),'of',len(a))
