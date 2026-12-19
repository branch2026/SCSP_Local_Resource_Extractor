"""JSON-lines client for the NAudio playback-only helper."""
import json, queue, subprocess, threading
from pathlib import Path
from .cache_engine import checked
ROOT=Path(__file__).resolve().parents[2]
PLAYER=ROOT/'tools/ListenPlayer/SCSPListenPlayer.exe'

def check_player():
    if not checked(PLAYER).is_file():raise RuntimeError('尚未构建 NAudio 试听组件。请先运行 Build_Listen_Player.bat（需要 .NET 9 SDK）。')

class Player:
    def __init__(self):
        check_player();self.q=queue.Queue()
        self.proc=subprocess.Popen([str(PLAYER)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',errors='replace',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        def read():
            try:
                for line in self.proc.stdout:self.q.put(line)
            finally:self.q.put(None)
        threading.Thread(target=read,daemon=True).start()
    def call(self,cmd,**kwargs):
        try:
            self.proc.stdin.write(json.dumps(dict(cmd=cmd,**kwargs),ensure_ascii=True)+'\n');self.proc.stdin.flush()
            line=self.q.get(timeout=15)
            if line is None:raise RuntimeError('试听播放器已退出。')
            reply=json.loads(line)
        except Exception:
            self.close(force=True);raise
        if not reply.get('ok'):raise RuntimeError(reply.get('error','播放失败'))
        return reply
    def close(self,force=False):
        try:
            if self.proc.poll() is None:
                if not force:
                    try:
                        self.proc.stdin.write('{"cmd":"quit"}\n');self.proc.stdin.flush();self.proc.wait(timeout=3)
                    except Exception:pass
                if self.proc.poll() is None:self.proc.kill();self.proc.wait(timeout=3)
        finally:
            for f in (self.proc.stdin,self.proc.stdout):
                if f:f.close()
