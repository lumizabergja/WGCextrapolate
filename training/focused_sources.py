"""Bounded, game-specific video sampling; no game process access."""
import io, bisect, json, tarfile, zipfile
from pathlib import Path
import av, numpy as np
from huggingface_hub import HfFileSystem, hf_hub_download
fs=HfFileSystem()
class Joined(io.RawIOBase):
    def __init__(self,paths):
        self.paths=paths;self.offsets=[0];self.pos=0;self.handle=None;self.index=-1
        for p in paths:self.offsets.append(self.offsets[-1]+int(fs.info(p)["size"]))
    def readable(self):return True
    def seekable(self):return True
    def tell(self):return self.pos
    def seek(self,offset,whence=0):
        self.pos=offset+(self.pos if whence==1 else self.offsets[-1] if whence==2 else 0)
        if self.pos<0:raise ValueError("negative seek")
        return self.pos
    def read(self,n=-1):
        if n<0:n=self.offsets[-1]-self.pos
        n=min(n,self.offsets[-1]-self.pos);out=[]
        while n>0:
            i=bisect.bisect_right(self.offsets,self.pos)-1
            if i!=self.index:
                if self.handle:self.handle.close()
                self.handle=fs.open(self.paths[i],"rb",block_size=2*1024*1024);self.index=i
            self.handle.seek(self.pos-self.offsets[i])
            b=self.handle.read(min(n,self.offsets[i+1]-self.pos))
            if not b:raise EOFError("short remote part")
            out.append(b);self.pos+=len(b);n-=len(b)
        return b"".join(out)
    def close(self):
        if self.handle:self.handle.close()
        super().close()
def league_ids():
    file=hf_hub_download("ZhaokunYan/OmniGame-Bench","dataset_game/final_qa.zip",repo_type="dataset")
    ids=set()
    with zipfile.ZipFile(file) as z:
        for name in z.namelist():
            if not name.endswith(".json"):continue
            try:
                q=json.loads(z.read(name))
                if isinstance(q,dict) and str(q.get("game_name","")).lower().strip()=="league of legends":
                    ids.add(str(q["video_id"]))
            except (ValueError,KeyError):pass
    if len(ids)<3:raise RuntimeError("Unable to identify three distinct LoL recordings")
    return sorted(ids)
def sources(game):
    if game=="cs2":
        root="datasets/LumineResearch/Lumine2-data/counter_strike_2/shards"
        shards=sorted(fs.glob(root+"/*.tar"))
        if not shards:raise RuntimeError("No CS2 video shards")
        # First old generalist training shard is excluded if possible.
        chosen=shards[1:7] or shards[:1]
        seen=set()
        for shard in chosen:
            with fs.open(shard,"rb",block_size=2*1024*1024) as f,tarfile.open(fileobj=f,mode="r:") as a:
                count=0
                for m in a:
                    if not m.isfile() or not m.name.lower().endswith((".mp4",".mov",".mkv")):continue
                    if m.name in seen:continue
                    seen.add(m.name);count+=1
                    yield m.name,a.extractfile(m)
                    if count>=3:break
    else:
        ids=set(league_ids())
        root="datasets/ZhaokunYan/OmniGame-Bench/videos"
        parts=sorted(fs.glob(root+"/videos.tar.part.*"))
        if len(parts)!=20:raise RuntimeError("LoL archive parts unavailable")
        with Joined(parts) as f,tarfile.open(fileobj=f,mode="r:") as a:
            for m in a:
                if not m.isfile() or Path(m.name).stem not in ids:continue
                yield m.name,a.extractfile(m)
                ids.remove(Path(m.name).stem)
                if not ids:break
def sample(entry,game,kind):
    with av.open(entry) as v:
        st=v.streams.video[0];st.thread_type="AUTO"
        fps=float(st.average_rate or 0)
        duration=float(st.duration*st.time_base) if st.duration else float(v.duration or 0)/1e6
        if duration<4 or fps<20: return
        n=6 if game=="lol" else 3
        for q in np.linspace(.12,.85,n):
            pos=float(min(duration-2,duration*q))
            v.seek(int(pos/st.time_base),stream=st,backward=True,any_frame=False)
            frames=[];times=[]
            for fr in v.decode(st):
                if fr.pts is None:continue
                t=float(fr.pts*st.time_base)
                if t<pos:continue
                if kind=="motion":
                    frames.append(fr.reformat(width=320,height=180,format="gray").to_ndarray());times.append(t)
                    if len(frames)>=120 or t>pos+6:break
                else:
                    # Preserve source-density pixels, even when the HUD is tiny.
                    frames.append(fr.to_ndarray(format="bgr24"));times.append(t)
                    break
            if frames:yield frames,times,fps
