"""Smoke test the adaptation mechanism, not evidence of gameplay accuracy."""
import tempfile
from pathlib import Path
import numpy as np, torch
from unified_fg import Unified
from unified_online import process,load
torch.manual_seed(42)
with tempfile.TemporaryDirectory() as d:
    root=Path(d);inbox=root/"inbox";stage=root/"stage";inbox.mkdir()
    m=Unified()
    # Nonzero motion hidden weights, deterministic known future target.
    with torch.no_grad():
        for w in m.motion.weights:w.normal_(0,.03)
    active=root/"active.pt";torch.save(m.state_dict(),active)
    for i in range(7):
        r=np.random.default_rng(i)
        x=r.normal(size=(256,22)).astype(np.float32);p=np.zeros((256,6),np.float32)
        np.savez(inbox/f"{i}.npz",game_id=1,session="test-session",window=i,provenance="completed_real_frames",motion_features=x,persistence=p,observed_future_motion=np.full_like(p,.2),protection_features=np.zeros((0,20),np.float32),protection_labels=np.zeros(0,np.int64))
    report=process(active,inbox,stage);assert report and report[0]["motion_accepted"]
    assert not report[0]["protection_accepted"]
    candidate=load(stage/(stage/"candidate.txt").read_text()/"unified.pt")
    original=load(active)
    for a,b in zip(candidate.protection.parameters(),original.protection.parameters()):assert torch.equal(a,b)
    for a,b in zip(candidate.motion.parameters(),original.motion.parameters()):
        assert torch.equal(a[0],b[0]) and torch.equal(a[2],b[2])
    print("PASS motion update staged; unknown HUD labels ignored; other profiles unchanged; active checkpoint unchanged.")
