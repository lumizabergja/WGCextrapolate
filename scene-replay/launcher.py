import os, sys, subprocess
from pathlib import Path
root=Path(sys.executable).resolve().parent
args=sys.argv[1:]
if not args:
    print('Offline renderer. Supply --input video.mp4 or --self-test.')
    args=['--help']
sys.exit(subprocess.call([str(root/'runtime'/'python.exe'),str(root/'scene_replay.py'),*args],env={**os.environ,'PYTHONUTF8':'1'}))
