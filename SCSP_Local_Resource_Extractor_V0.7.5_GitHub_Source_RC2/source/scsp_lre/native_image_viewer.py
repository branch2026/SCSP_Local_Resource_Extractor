"""V0.7.5 Windows Direct2D controller with bounded, no-clear page transitions."""
from __future__ import annotations
import os
from pathlib import Path
import queue
import struct
import subprocess
import sys
import threading
import time
from .image_viewer import ImageViewer, ImageSequence
from .cache_engine import MAX_PIXELS

MAGIC = 0x33565343  # CSV3: generation + navigation acknowledgement
RESIZE, NEW_SEQUENCE, ERROR, LOADING = 1, 2, 4, 8
NAV_SHIFT = 4
NAV_MAX = (1 << 28) - 1
HEADER = struct.Struct("<9I")
EXE = Path(__file__).resolve().parents[1] / "image_viewer_native" / "SCSP_Image_Viewer.exe"

def packet(generation, index, count, title, image=None, flags=0):
    """Return framing bytes and source image; image bytes are made only on the writer thread."""
    title_bytes = str(title).encode("utf-8")
    if len(title_bytes)>16384:
        title_bytes = title_bytes[:16384].decode("utf-8", "ignore").encode("utf-8")
    w,h = image.size if image is not None else (0,0)
    if image is not None and (image.mode!="RGBA" or w*h>MAX_PIXELS or not w or not h):
        raise ValueError("invalid original RGBA")
    return HEADER.pack(MAGIC,1 if image is not None else 2,generation,w,h,index,count,flags,len(title_bytes))+title_bytes,image

class PipeTransport:
    """Latest-only bounded queue; never block Tk on native I/O."""
    def __init__(self, process):
        self.process=process
        self.events=queue.Queue()
        self.cv=threading.Condition()
        self.pending=None
        self.closed=False
        threading.Thread(target=self._write,daemon=True,name="scsp-d2d-write").start()
        threading.Thread(target=self._read,daemon=True,name="scsp-d2d-read").start()

    def submit(self, item):
        with self.cv:
            if not self.closed:
                self.pending=item
                self.cv.notify()

    def _write(self):
        try:
            while True:
                with self.cv:
                    self.cv.wait_for(lambda:self.closed or self.pending is not None)
                    if self.closed:return
                    head,image=self.pending
                    self.pending=None
                # Buffered file writes can return short; Python's buffered Popen stdin
                # writes the full block or raises. One full RGBA allocation, no PNG encode.
                started=time.monotonic()
                rgba=image.tobytes() if image is not None else None
                serialized=time.monotonic()
                self.process.stdin.write(head)
                if rgba is not None:self.process.stdin.write(rgba)
                self.process.stdin.flush()
                if image is not None:
                    print(f"[image-viewer] PAGE_PIPE generation={HEADER.unpack_from(head)[2]} "
                          f"serialize_ms={(serialized-started)*1000:.3f} "
                          f"write_ms={(time.monotonic()-serialized)*1000:.3f}",flush=True)
                del head,image,rgba
        except (OSError, ValueError) as e:
            self.events.put("FAIL pipe_write "+str(e))

    def _read(self):
        try:
            for raw in self.process.stdout:
                self.events.put(raw.decode("utf-8","replace").strip())
        except (OSError, ValueError) as e:
            self.events.put("FAIL pipe_read "+str(e))
        finally:
            self.events.put("EOF")

    def close(self):
        with self.cv:
            if self.closed:return
            self.closed=True
            self.pending=None
            self.cv.notify_all()
        # Closing or waiting on a blocked stream may block; do not do it on Tk thread.
        def reap():
            try:
                if self.process.poll() is None:
                    self.process.terminate()
                self.process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                try:self.process.kill()
                except OSError:pass
            finally:
                for f in (self.process.stdin,self.process.stdout):
                    try:f.close()
                    except (OSError,ValueError):pass
        threading.Thread(target=reap,daemon=True,name="scsp-d2d-reap").start()

class CPUImageViewer(ImageViewer):
    def _position(self):
        position=super()._position()
        return (position+"  |  " if position else "")+"CPU（Fix1 回退）"

class PreferredImageViewer:
    """Same open/close contract as ImageViewer. Native failure reopens the current original."""
    def __init__(self,parent,loader,on_close,*,exe=EXE,popen=subprocess.Popen,force_native=False):
        self.parent,self.loader,self.on_close=parent,loader,on_close
        self.closed=False
        self.fallback=None
        self.transport=None
        self.timer=None
        self.token=None
        self.generation=0
        self.epoch=0
        self.nav_serial=0
        self.request_started=0.
        self.ids=()
        self.index=-1
        self.current=None
        self.ready=False
        self.ready_at=0
        if (force_native or sys.platform=="win32") and not os.environ.get("SCSP_IMAGE_VIEWER_CPU") and exe.is_file():
            try:
                process=popen([str(exe),str(parent.winfo_id())],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                self.transport=PipeTransport(process)
                self.ready_at=time.monotonic()
            except (OSError,ValueError) as e:
                print("[image-viewer] native start failed:",e,flush=True)
        if self.transport is None:
            self._cpu("native unavailable or disabled")
        else:
            self.timer=self.parent.after(20,self._poll)

    def _cpu(self,why):
        print("[image-viewer] CPU Fix1 fallback:",why,flush=True)
        if self.transport:
            self.transport.close()
            self.transport=None
        if self.timer is not None:
            self.parent.after_cancel(self.timer)
            self.timer=None
        self.loader.cancel()
        self.fallback=CPUImageViewer(self.parent,self.loader,self._fallback_closed)
        if self.current:
            self.fallback.open(*self.current)
            # Make fallback identifiable without changing the rest of the UI.
            self.fallback.status.configure(text="CPU 查看器（Fix1 回退） · 正在读取原图…")

    def _fallback_closed(self):
        self.closed=True
        self.on_close()

    def open(self,path,root,sequence,rid,name):
        if self.closed:return
        self.current=(path,root,sequence,rid,name)
        if self.fallback:
            self.fallback.open(*self.current)
            return
        self.loader.cancel()  # fresh open/snapshot invalidates all neighbor images
        self.ids=sequence.ids or ()
        self.index=self.ids.index(rid) if rid in self.ids else -1
        self.nav_serial=0
        self._request(sequence,rid,name,True)

    def _flags(self):
        return ((self.nav_serial << NAV_SHIFT) |
                ((RESIZE | NEW_SEQUENCE) if self.resize else 0))

    def _request(self,sequence,rid,name,resize):
        self.generation+=1
        if resize:
            self.epoch=self.generation
        self.resize=resize
        self.request_started=time.monotonic()
        self.current=(*self.current[:2],sequence,rid,name)
        self.token=self.loader.submit(*self.current[:2],sequence,rid)
        self.transport.submit(packet(self.generation,self.index+1,len(self.ids),
                                     "正在读取原图…",flags=self._flags()|LOADING))

    def _step(self,direction):
        self._navigate(self.index+direction)

    def _navigate(self,i):
        if self.index<0 or not 0<=i<len(self.ids):return
        self.index=i
        rid=self.ids[i]
        self._request(ImageSequence(self.ids),rid,rid,False)

    def _native_nav(self,event):
        # The native window owns requested cursor and serial while a page
        # is in flight. Absolute target avoids lost/doubled rapid key presses.
        try:
            _,epoch,serial,target=event.split()
            epoch,serial,target=int(epoch),int(serial),int(target)
        except ValueError:
            return
        if epoch!=self.epoch or not self.nav_serial<serial<=NAV_MAX:
            return
        if not 1<=target<=len(self.ids):
            return
        self.nav_serial=serial
        self._navigate(target-1)

    def _poll(self):
        self.timer=None
        if self.closed or self.transport is None:return
        events=self.transport.events
        for _ in range(256):
            try:event=events.get_nowait()
            except queue.Empty:break
            if event=="CLOSE":
                self.close();return
            if event=="READY HARDWARE":
                self.ready=True
                print("[image-viewer] Direct2D hardware target ready",flush=True)
            elif event.startswith("PAGE_DRAW "):
                print("[image-viewer]",event,flush=True)
                try:drawn=int(event.split()[1])
                except (ValueError,IndexError):drawn=-1
                if drawn==self.generation:
                    print(f"[image-viewer] PAGE_PRESENT generation={drawn} controller_ms={(time.monotonic()-self.request_started)*1000:.3f}",flush=True)
            elif event.startswith(("METRICS ","INFO ","IMAGE ","PAGE_UPLOAD ","PAGE_RX ")):
                print("[image-viewer]",event,flush=True)
            elif event.startswith("NAV "):self._native_nav(event)
            elif event=="NEXT":self._step(1)
            elif event=="PREV":self._step(-1)
            elif event=="EOF" or event.startswith("FAIL"):
                self._cpu(event);return
        if not self.ready and time.monotonic()-self.ready_at>8:
            self._cpu("native startup timeout");return
        if self.token is not None:
            result=self.loader.take(self.token)
            if result is not None:
                self.token=None
                self.ids,rid,name,image,error=result
                self.index=self.ids.index(rid) if rid in self.ids else -1
                self.current=(*self.current[:2],ImageSequence(self.ids),rid,name)
                try:
                    request=packet(self.generation,self.index+1,len(self.ids),
                                   "无法查看图片："+error if error else name,image,
                                   self._flags()|(ERROR if error else 0))
                    self.transport.submit(request)
                except (ValueError,OverflowError) as e:self._cpu(str(e));return
        self.timer=self.parent.after(20,self._poll)

    def close(self):
        if self.closed:return
        if self.fallback:
            self.fallback.close()
            return
        self.closed=True
        if self.timer is not None:
            self.parent.after_cancel(self.timer);self.timer=None
        self.loader.cancel()
        if self.transport:self.transport.close();self.transport=None
        self.current=None;self.ids=()
        self.on_close()

def create_image_viewer(parent,loader,on_close):
    # Preserve the exact original CPU path on non-Windows; on Windows expose the
    # fallback backend explicitly if the optional helper is absent or disabled.
    if sys.platform!="win32":
        return ImageViewer(parent,loader,on_close)
    return PreferredImageViewer(parent,loader,on_close)
