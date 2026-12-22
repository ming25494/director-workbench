"""One shared process budget for FFmpeg workers across editing modules."""
from __future__ import annotations
import os
import subprocess
import threading
FFMPEG_BUDGET=threading.BoundedSemaphore(max(1,min(2,int(os.environ.get('WORKBENCH_FFMPEG_CONCURRENCY','2')))))

def run(*args,**kwargs):
    cmd=args[0] if args else kwargs.get('args',[])
    executable=os.path.basename(str(cmd[0])) if cmd else ''
    if executable.startswith(('ffmpeg','ffprobe')):
        with FFMPEG_BUDGET: return subprocess.run(*args,**kwargs)
    return subprocess.run(*args,**kwargs)
