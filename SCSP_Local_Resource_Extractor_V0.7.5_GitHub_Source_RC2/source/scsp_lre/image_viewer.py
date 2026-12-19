"""Lightweight original-image viewer; no writes or thumbnail substitution."""
from __future__ import annotations
import math
import sys
import threading
import time
import tkinter as tk
from contextlib import closing
from dataclasses import dataclass
from .cache_engine import read_resource, image_rgba, MAX_PIXELS
from .core import classify_type
from .integration import connect, payload
from .paged_query import QueryItems, sorted_image_ids

BG = "#202020"
ZOOM_MAX = 8.0
ZOOM_STEP = 1.10
SETTLE_MS = 100
RENDER_POLL_MS = 8
# Very large originals avoid a second full-resolution RGB allocation.
RGB_CACHE_PIXELS = 8_388_608

@dataclass(frozen=True)
class ImageSequence:
    ids: tuple | None
    query: str = ""
    options: dict | None = None

def snapshot(items):
    """Freeze identities (not cards) or the immutable query for the worker."""
    if isinstance(items, QueryItems):
        if items.category != "图片/贴图":
            raise ValueError("not an image result")
        return ImageSequence(tuple(items.ordered_ids) if items.ordered_ids is not None else None,
                             items.query, dict(items.options))
    return ImageSequence(tuple(it["record"]["id"] for it in items
                               if it.get("kind") == "resource" and it.get("group") == "图片/贴图"))

def load_image(path, root, sequence, rid):
    """Only called off the Tk thread. Preserve the source resource and RGBA."""
    ids = sequence.ids
    name = rid
    started = time.monotonic()
    try:
        with closing(connect(path)) as db:
            if ids is None:
                ids = sorted_image_ids(db, sequence.query, **(sequence.options or {}))
            if rid not in ids:
                # Never silently open an unrelated image from a stale result.
                return (), rid, name, None, "资源不在当前筛选结果中。"
            entry = payload(db, rid)
        if not entry or classify_type(entry) != "图片/贴图":
            raise ValueError("图片资源不存在或类型不符")
        name = entry["name"]
        if not root:
            raise ValueError("请先选择本地缓存目录 D")
        db_done = time.monotonic()
        raw, decoded, _ = read_resource(root, entry)
        del raw
        read_done = time.monotonic()
        image = image_rgba(decoded, entry)
        del decoded
        print(f"[image-viewer] PAGE_DECODE db_ms={(db_done-started)*1000:.3f} "
              f"read_ms={(read_done-db_done)*1000:.3f} rgba_ms={(time.monotonic()-read_done)*1000:.3f} "
              f"size={image.width}x{image.height}", flush=True)
        return ids, rid, name, image, None
    except Exception as exc:
        return ids or (), rid, name, None, f"{type(exc).__name__}: {exc}"

PREFETCH_BYTES = 64 * 1024 * 1024
PREFETCH_COUNT = 2
PREFETCH_DELAY = 0.025

class LatestImageLoader:
    """Single worker, one latest foreground request, at most two adjacent
    decoded originals. A session is invalidated on open/close/data changes.
    No Tk/stream access on this thread. In-flight work is not interruptible.
    """
    def __init__(self, load=load_image):
        self.load = load
        self.cv = threading.Condition()
        self.serial = self.epoch = 0
        self.pending = self.result = self.active = None
        self.context = None
        self.cache = {}
        self.prefetch = []
        self.target = None
        self.direction = 1
        self.requested_at = self.prefetch_after = 0.
        self.stopped = False
        self.thread = threading.Thread(target=self._run, daemon=True, name="scsp-original-image")
        self.thread.start()

    def _reset(self):
        self.epoch += 1
        self.pending = self.result = self.context = self.target = None
        self.cache.clear()
        self.prefetch.clear()
        self.direction = 1

    @staticmethod
    def _bytes(result):
        image = result[3]
        return image.width * image.height * 4 if image is not None else 0

    def _near(self, ids, rid):
        try:
            i = ids.index(rid)
        except ValueError:
            return []
        return [ids[j] for j in (i+self.direction, i-self.direction) if 0<=j<len(ids)]

    def submit(self, path, root, sequence, rid):
        with self.cv:
            if self.stopped:
                raise RuntimeError("image loader closed")
            context = (path, root, sequence.ids)
            if context != self.context or sequence.ids is None:
                self._reset()
                self.context = context
            ids = sequence.ids or ()
            if self.target in ids and rid in ids:
                self.direction = 1 if ids.index(rid)>ids.index(self.target) else -1
            self.target = rid
            self.serial += 1
            self.requested_at = time.monotonic()
            self.result = None
            self.prefetch.clear()  # foreground always wins over queued speculation
            hit = self.cache.pop(rid, None)
            near = self._near(ids,rid)
            self.cache = {k:v for k,v in self.cache.items() if k in near}
            if hit is not None:
                self.pending = None
                self.result = (self.serial,hit,"hit")
            else:
                self.pending = (self.serial,(path,root,sequence,rid))
            self.cv.notify_all()
            return self.serial

    def take(self, token):
        with self.cv:
            if self.result is None or self.result[0] != token:
                return None
            _,result,source = self.result
            self.result = None
            ids,rid,_,image,error = result
            if self.context is not None:
                self.context = (*self.context[:2],ids)
            if image is not None and not error:
                # Only begin adjacent work after the foreground result has
                # actually been collected; leave time for its first render.
                self.prefetch = [i for i in self._near(ids,rid) if i not in self.cache]
                self.prefetch_after = time.monotonic()+PREFETCH_DELAY
                self.cv.notify_all()
            print(f"[image-viewer] PAGE_READY token={token} source={source} "
                  f"ready_ms={(time.monotonic()-self.requested_at)*1000:.3f} "
                  f"neighbors={len(self.cache)} cache_bytes={sum(map(self._bytes,self.cache.values()))} "
                  f"ok={int(image is not None and not error)}",flush=True)
            return result

    def cancel(self):
        with self.cv:
            self.serial += 1
            self._reset()
            self.cv.notify_all()

    def close(self):
        with self.cv:
            self.stopped = True
            self.serial += 1
            self._reset()
            self.cv.notify_all()

    def _run(self):
        while True:
            with self.cv:
                while not self.stopped and self.pending is None:
                    if (len(self.cache)>=PREFETCH_COUNT or
                        sum(map(self._bytes,self.cache.values()))>=PREFETCH_BYTES):
                        self.prefetch.clear()
                    if self.prefetch and self.context is not None:
                        remaining = self.prefetch_after-time.monotonic()
                        if remaining<=0:
                            break
                        self.cv.wait(remaining)
                    else:
                        self.cv.wait()
                if self.stopped:
                    return
                epoch = self.epoch
                if self.pending is not None:
                    token,args = self.pending
                    self.pending = None
                    speculative = False
                else:
                    path,root,ids = self.context
                    rid = self.prefetch.pop(0)
                    token,args = self.serial,(path,root,ImageSequence(ids),rid)
                    speculative = True
                self.active = (epoch,args[3])
            started = time.monotonic()
            try:
                result = self.load(*args)
            except Exception as exc:
                result = (args[2].ids or (),args[3],args[3],None,str(exc))
            with self.cv:
                if not self.stopped and epoch == self.epoch:
                    # Promote a matching in-flight read, including a prefetch,
                    # to the latest request instead of decoding it twice.
                    if self.pending is not None and self.pending[1][3] == args[3]:
                        latest,_ = self.pending
                        self.pending = None
                        self.result = (latest,result,"inflight")
                    elif not speculative and token == self.serial:
                        self.result = (token,result,"demand")
                    elif speculative and token == self.serial and result[3] is not None and not result[4]:
                        n=self._bytes(result)
                        if n<=PREFETCH_BYTES and len(self.cache)<PREFETCH_COUNT and sum(map(self._bytes,self.cache.values()))+n<=PREFETCH_BYTES:
                            self.cache[args[3]]=result
                            print(f"[image-viewer] PAGE_PREFETCH decode_ms={(time.monotonic()-started)*1000:.3f} "
                                  f"neighbors={len(self.cache)} cache_bytes={sum(map(self._bytes,self.cache.values()))}",flush=True)
                self.active = None
            del result,args

def fit_scale(size, viewport):
    return min(1.0, viewport[0] / size[0], viewport[1] / size[1])

def clamp_origin(size, viewport, scale, origin):
    result = tuple((v - n * scale) / 2 if n * scale <= v else
                   min(0.0, max(v - n * scale, o))
                   for n, v, o in zip(size, viewport, origin))
    # At actual size, snap to physical image-pixel grid (in Tk coordinates).
    return tuple(round(o) for o in result) if scale == 1.0 else result

def zoom_at(size, viewport, scale, origin, point, factor):
    # Initial fit is the only state allowed below 100%.
    if factor == 1 or (factor < 1 and scale <= 1.0):
        return scale, origin
    new_scale = min(ZOOM_MAX, max(1.0, scale * factor))
    if new_scale <= 1.0 + 1e-9:
        new_scale = 1.0
    new_origin = tuple(x - (x - o) * new_scale / scale for x, o in zip(point, origin))
    return new_scale, clamp_origin(size, viewport, new_scale, new_origin)

def bounded_viewport(viewport):
    w, h = max(1, viewport[0]), max(1, viewport[1])
    if w * h > MAX_PIXELS:
        ratio = math.sqrt(MAX_PIXELS / (w*h))
        w, h = max(1, int(w*ratio)), max(1, int(h*ratio))
        if w*h > MAX_PIXELS:
            w = max(1, MAX_PIXELS//h)
            if w*h > MAX_PIXELS:
                h = MAX_PIXELS
    return (w,h), ((viewport[0]-w)//2,(viewport[1]-h)//2)

def initial_geometry(size, work, chrome, frame=(24,56)):
    """Client size with image at 100% when it fits; otherwise use work area.
    work is (left, top, right, bottom), in Tk-compatible screen units.
    chrome is the actual requested width/height of the in-window controls.
    """
    left, top, right, bottom = work
    fw, fh = frame
    available = max(1,right-left-fw), max(1,bottom-top-fh)
    max_vp = max(1,available[0]-chrome[0]), max(1,available[1]-chrome[1])
    scale = fit_scale(size,max_vp)
    w = min(available[0],max(320,math.ceil(size[0]*scale)+chrome[0]))
    h = min(available[1],max(240,math.ceil(size[1]*scale)+chrome[1]))
    return w,h,left+(right-left-w-fw)//2,top+(bottom-top-h-fh)//2

def work_area(parent):
    """Use the parent monitor's usable rectangle on Windows, without
    changing process-wide DPI awareness. Fall back to Tk screen metrics."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            class MonitorInfo(ctypes.Structure):
                _fields_ = [("cbSize",wintypes.DWORD),("rcMonitor",wintypes.RECT),
                            ("rcWork",wintypes.RECT),("dwFlags",wintypes.DWORD)]
            user32 = ctypes.windll.user32
            user32.MonitorFromWindow.argtypes = (wintypes.HWND,wintypes.DWORD)
            user32.MonitorFromWindow.restype = wintypes.HANDLE
            user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE,ctypes.POINTER(MonitorInfo))
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            user32.GetAncestor.argtypes = (wintypes.HWND,wintypes.UINT)
            user32.GetAncestor.restype = wintypes.HWND
            hwnd = user32.GetAncestor(parent.winfo_id(),2) or parent.winfo_id()
            monitor = user32.MonitorFromWindow(hwnd,2)
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            if monitor and user32.GetMonitorInfoW(monitor,ctypes.byref(info)):
                r = info.rcWork
                if r.right > r.left and r.bottom > r.top:
                    return r.left,r.top,r.right,r.bottom
        except (OSError,AttributeError,ValueError,tk.TclError):
            pass
    return (0,0,parent.winfo_screenwidth(),parent.winfo_screenheight())

def place_window(window, geometry):
    w,h,x,y = geometry
    # Tk's "-X" geometry means distance from the right, not a negative
    # desktop coordinate. On Windows use a native absolute move for
    # secondary monitors to the left/above the primary one.
    window.geometry(f"{w}x{h}+{max(0,x)}+{max(0,y)}")
    if sys.platform == "win32" and (x<0 or y<0):
        try:
            import ctypes
            from ctypes import wintypes
            window.update_idletasks()
            u = ctypes.windll.user32
            u.GetAncestor.argtypes=(wintypes.HWND,wintypes.UINT)
            u.GetAncestor.restype=wintypes.HWND
            u.SetWindowPos.argtypes=(wintypes.HWND,wintypes.HWND,ctypes.c_int,
                                     ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT)
            u.SetWindowPos.restype=wintypes.BOOL
            hwnd=u.GetAncestor(window.winfo_id(),2)
            if hwnd:
                u.SetWindowPos(hwnd,None,x,y,0,0,0x0001|0x0004|0x0010)
        except (OSError,AttributeError,ValueError,tk.TclError):
            pass

def render_view(image, viewport, scale, origin):
    """Render only the visible viewport, never an entire scaled bitmap."""
    from PIL import Image
    (w,h),(dx,dy) = bounded_viewport(viewport)
    x, y = origin
    if scale == 1 and x == round(x) and y == round(y):
        view = image.crop((dx-int(x), dy-int(y), dx-int(x)+w, dy-int(y)+h))
    else:
        view = image.transform((w,h), Image.Transform.AFFINE,
                               (1/scale,0,(dx-x)/scale,0,1/scale,(dy-y)/scale),
                               resample=Image.Resampling.BICUBIC, fillcolor=(0,0,0,0))
    out = Image.new("RGBA", (w,h), BG)
    out.alpha_composite(view)
    return out, (dx,dy)

def prepare_rgb(image):
    """Optional one-time compositing, never modifies the authoritative RGBA."""
    from PIL import Image
    if image.width * image.height > RGB_CACHE_PIXELS:
        return None
    rgb = Image.new("RGB",image.size,BG)
    rgb.paste(image,mask=image.getchannel("A"))
    return rgb

def render_fast(image, rgb, viewport, scale, origin):
    """Resize only the source rectangle visible in the bounded viewport."""
    from PIL import Image
    (w,h),(dx,dy) = bounded_viewport(viewport)
    x,y = origin[0]-dx,origin[1]-dy
    l,t = max(0,math.ceil(x)),max(0,math.ceil(y))
    r,b = min(w,math.floor(x+image.width*scale)),min(h,math.floor(y+image.height*scale))
    out = Image.new("RGB",(w,h),BG)
    if r>l and b>t:
        box = (max(0.,(l-x)/scale),max(0.,(t-y)/scale),
               min(image.width,(r-x)/scale),min(image.height,(b-y)/scale))
        source = rgb if rgb is not None else image
        if scale == 1 and x == round(x) and y == round(y):
            # Crop first, including for large originals. No full image conversion.
            tile = source.crop(tuple(round(v) for v in box))
        else:
            if rgb is None:
                # Pillow RGBA resize may premultiply the entire input even with
                # box=. Crop a padded visible source region first, especially
                # for large textures at 800%, so interaction remains bounded.
                pad = max(2,math.ceil(2/scale))
                clip = (max(0,math.floor(box[0])-pad),max(0,math.floor(box[1])-pad),
                        min(image.width,math.ceil(box[2])+pad),
                        min(image.height,math.ceil(box[3])+pad))
                if clip != (0,0,image.width,image.height):
                    source = image.crop(clip)
                    box = (box[0]-clip[0],box[1]-clip[1],
                           box[2]-clip[0],box[3]-clip[1])
            tile = source.resize((r-l,b-t),Image.Resampling.BILINEAR,box=box)
        if tile.mode == "RGBA":
            out.paste(tile,(l,t),tile.getchannel("A"))
        else:
            out.paste(tile,(l,t))
    return out,(dx,dy)

@dataclass(frozen=True)
class RenderRequest:
    generation: int
    serial: int
    image: object
    viewport: tuple
    scale: float
    origin: tuple
    high: bool

class LatestRenderer:
    """Bounded background renderer. One active job, one pending, one result.
    A generation represents one source image; serials increase on interaction.
    No Tk calls, including timers, occur on this thread.
    """
    def __init__(self):
        self.cv = threading.Condition()
        self.pending = self.result = None
        self.generation = 0
        self.stopped = False
        self.thread = threading.Thread(target=self._run,daemon=True,name="scsp-image-render")
        self.thread.start()

    def reset(self):
        with self.cv:
            self.generation += 1
            self.pending = self.result = None
            self.cv.notify()
            return self.generation

    def submit(self, request):
        with self.cv:
            if not self.stopped and request.generation == self.generation:
                self.pending = request
                self.cv.notify()

    def take(self):
        with self.cv:
            result,self.result = self.result,None
            return result

    def close(self):
        with self.cv:
            self.stopped = True
            self.generation += 1
            self.pending = self.result = None
            self.cv.notify()

    def _run(self):
        cached_generation = -1
        rgb = None
        while True:
            with self.cv:
                self.cv.wait_for(lambda: self.stopped or self.pending is not None or
                                 cached_generation != self.generation)
                if self.stopped:
                    return
                if cached_generation != self.generation:
                    rgb = None
                    cached_generation = self.generation
                    prepared = False
                request,self.pending = self.pending,None
            if request is None:
                continue
            try:
                if request.high:
                    frame,offset = render_view(request.image,request.viewport,request.scale,request.origin)
                    # Tk always receives RGB (opaque background), enabling reuse.
                    frame = frame.convert("RGB")
                else:
                    if not prepared:
                        try:
                            rgb = prepare_rgb(request.image)
                        except MemoryError:
                            rgb = None
                        prepared = True
                    frame,offset = render_fast(request.image,rgb,request.viewport,request.scale,request.origin)
                result = (request.generation,request.serial,request.high,request.scale,
                          frame,offset,None)
            except Exception as exc:
                result = (request.generation,request.serial,request.high,request.scale,
                          None,None,f"{type(exc).__name__}: {exc}")
            with self.cv:
                if not self.stopped and self.generation == request.generation:
                    self.result = result
            del request,result
            # Avoid retaining frames and source references between jobs.
            frame = None


class ImageViewer:
    def __init__(self, parent, loader, on_close):
        self.loader, self.on_close = loader, on_close
        self.parent = parent
        self.renderer = LatestRenderer()
        self.generation = 0
        self.serial = 0
        self.shown_serial = -1
        self.shown_high = False
        self.settle_id = self.frame_poll_id = None
        self.size_on_load = False
        self.window = tk.Toplevel(parent)
        self.window.title("图片查看器")
        self.window.configure(bg=BG)
        self.window.geometry("640x420")
        self.window.minsize(320,240)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.closed = False
        self.token = None
        self.poll_id = self.render_id = None
        self.image = self.photo = None
        self.ids = ()
        self.index = -1
        self.display_index = -1
        self.display_count = 0
        self.pending_title = None
        self.scale = 1.0
        self.origin = (0.0,0.0)
        self.fit = True
        self.drag = None
        body = tk.Frame(self.window, bg=BG)
        body.pack(fill="both", expand=True)
        self.prev = tk.Button(body, text="‹", command=lambda:self.step(-1),
                              bg=BG, fg="white", activebackground="#444444",
                              activeforeground="white", relief="flat", font=("Arial",22), width=2)
        self.prev.pack(side="left", fill="y")
        self.next = tk.Button(body, text="›", command=lambda:self.step(1),
                              bg=BG, fg="white", activebackground="#444444",
                              activeforeground="white", relief="flat", font=("Arial",22), width=2)
        self.next.pack(side="right", fill="y")
        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0, takefocus=True)
        self.canvas.pack(fill="both", expand=True)
        self.bitmap = self.canvas.create_image(0,0,anchor="nw")
        self.message = self.canvas.create_text(0,0,text="",fill="white",
                                              justify="center",font=("Microsoft YaHei UI",11))
        self.status = tk.Label(self.window, bg=BG, fg="#dddddd", text="", anchor="w", padx=12)
        self.status.pack(fill="x")
        self.canvas.bind("<Configure>", self._resize)
        for ev in ("<MouseWheel>","<Button-4>","<Button-5>"):
            self.window.bind(ev,self._wheel)
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", lambda e:setattr(self,"drag",None))
        self.window.bind("<Left>", lambda e:self._key_step(-1))
        self.window.bind("<Right>", lambda e:self._key_step(1))
        self.window.bind("<Up>", lambda e:self._key_step(-1))
        self.window.bind("<Down>", lambda e:self._key_step(1))
        self.window.bind("<Escape>", lambda e:self.close())
        self._buttons()

    def open(self, path, root, sequence, rid, name):
        self.loader.cancel()  # new open is a new snapshot/session
        self.path, self.root = path, root
        self.size_on_load = self.window.state() == "normal"
        self.ids = sequence.ids or ()
        self.index = self.ids.index(rid) if rid in self.ids else -1
        self._request(sequence,rid,name)
        self.window.deiconify()
        self.window.lift()
        self.canvas.focus_set()

    def _request(self, sequence, rid, name):
        self._clear_image(keep_photo=self.photo is not None)
        self.pending_title = None
        if self.photo is None:
            self.window.title(name)
            self.status.configure(text="正在读取原图…")
            self._message("正在读取原图…")
        self.token = self.loader.submit(self.path, self.root, sequence, rid)
        self._buttons()
        if self.poll_id is None:
            self.poll_id = self.window.after(20,self._poll)

    def _poll(self):
        self.poll_id = None
        if self.closed:
            return
        result = self.loader.take(self.token)
        if result is None:
            self.poll_id = self.window.after(20,self._poll)
            return
        self.token = None
        self.ids, rid, name, self.image, error = result
        self.index = self.ids.index(rid) if rid in self.ids else -1
        self._buttons()
        if error:
            self._clear_image()
            self.display_index,self.display_count=self.index,len(self.ids)
            self.window.title(name)
            self.status.configure(text=self._position())
            self._message("无法查看图片\n"+error)
            return
        self.pending_title = name
        self.fit = True
        if self.size_on_load:
            self.size_on_load = False
            # Measure controls, not the image canvas's requested size.
            self.window.update_idletasks()
            chrome = (self.prev.winfo_reqwidth()+self.next.winfo_reqwidth(),
                      self.status.winfo_reqheight())
            place_window(self.window,initial_geometry(self.image.size,work_area(self.parent),chrome))
            self.window.update_idletasks()
        self._message("")
        self._resize()

    def _position(self):
        return f"{self.display_index+1:,} / {self.display_count:,}" if self.display_index >= 0 else ""

    def _buttons(self):
        self.prev.configure(state="normal" if self.index>0 else "disabled")
        self.next.configure(state="normal" if 0<=self.index<len(self.ids)-1 else "disabled")

    def step(self, direction):
        index = self.index + direction
        if self.closed or self.index < 0 or not 0<=index<len(self.ids):
            return
        self.index = index
        self.size_on_load = False
        rid = self.ids[index]
        self._request(ImageSequence(self.ids),rid,rid)
        self.canvas.focus_set()

    def _key_step(self, direction):
        self.step(direction)
        return "break"

    def _viewport(self):
        return max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())

    def _message(self,text):
        w,h=self._viewport()
        self.canvas.coords(self.message,w/2,h/2)
        self.canvas.itemconfigure(self.message,text=text,width=max(100,w-30))

    def _resize(self,event=None):
        if self.closed:
            return
        self._message(self.canvas.itemcget(self.message,"text"))
        if self.image is not None:
            vp=self._viewport()
            if self.fit:
                self.scale=fit_scale(self.image.size,vp)
            self.origin=clamp_origin(self.image.size,vp,self.scale,self.origin)
            self._schedule_render()

    def _wheel(self,event):
        if self.closed or self.image is None or self.pending_title is not None:
            return "break"
        delta=getattr(event,"delta",0)
        num=getattr(event,"num",0)
        steps=1 if num==4 else -1 if num==5 else delta/120
        if steps:
            point=(event.x_root-self.canvas.winfo_rootx(),event.y_root-self.canvas.winfo_rooty())
            vp=self._viewport()
            if not (0<=point[0]<vp[0] and 0<=point[1]<vp[1]):
                return "break"
            scale,origin=zoom_at(self.image.size,vp,self.scale,self.origin,point,
                                 ZOOM_STEP**max(-16,min(16,steps)))
            if scale != self.scale:
                self.fit=False
                self.scale,self.origin=scale,origin
                self._schedule_render()
        return "break"

    def _press(self,event):
        self.canvas.focus_set()
        if self.image is not None and self.pending_title is None:
            self.drag=(event.x,event.y,self.origin)

    def _drag(self,event):
        if self.drag is not None and self.image is not None:
            x,y,origin=self.drag
            new_origin=clamp_origin(self.image.size,self._viewport(),self.scale,
                                    (origin[0]+event.x-x,origin[1]+event.y-y))
            if new_origin != self.origin:
                self.origin=new_origin
                self._schedule_render()

    def _schedule_render(self):
        if self.closed or self.image is None:
            return
        self.serial += 1
        if self.render_id is None:
            self.render_id=self.window.after_idle(self._render)
        if self.settle_id is not None:
            self.window.after_cancel(self.settle_id)
        self.settle_id=self.window.after(SETTLE_MS,self._settle)

    def _submit_render(self,high):
        if self.closed or self.image is None:
            return
        self.renderer.submit(RenderRequest(self.generation,self.serial,self.image,
                                            self._viewport(),self.scale,self.origin,high))
        if self.frame_poll_id is None:
            self.frame_poll_id=self.window.after(RENDER_POLL_MS,self._poll_frame)

    def _render(self):
        self.render_id=None
        self._submit_render(False)

    def _settle(self):
        self.settle_id=None
        if self.render_id is not None:
            self.window.after_cancel(self.render_id)
            self.render_id=None
        self._submit_render(True)

    def _poll_frame(self):
        self.frame_poll_id=None
        if self.closed or self.image is None:
            return
        result=self.renderer.take()
        if result is not None:
            generation,serial,high,scale,view,offset,error=result
            # Accept monotonically newer intermediate frames of this image.
            # Obsolete high-quality frames can never overwrite interaction.
            if (generation==self.generation and serial>=self.shown_serial and
                (not high or serial==self.serial) and
                not (serial==self.shown_serial and self.shown_high)):
                if error:
                    if serial==self.serial and high:
                        self._clear_image()
                        self.window.title("图片查看器")
                        self.status.configure(text="")
                        self._message("显示图片失败\n"+error)
                        return
                else:
                    try:
                        from PIL import ImageTk
                        if self.photo is not None and (self.photo.width(),self.photo.height())==view.size:
                            self.photo.paste(view)
                        else:
                            self.photo=ImageTk.PhotoImage(view,master=self.window)
                            self.canvas.itemconfigure(self.bitmap,image=self.photo)
                        self.canvas.coords(self.bitmap,*offset)
                        if self.pending_title is not None:
                            self.window.title(self.pending_title)
                            self.display_index,self.display_count=self.index,len(self.ids)
                            self.pending_title=None
                        self.status.configure(text=f"{self.image.width} × {self.image.height}    {scale*100:.0f}%    {self._position()}")
                        self.shown_serial,self.shown_high=serial,high
                    except Exception as exc:
                        self._clear_image()
                        self.window.title("图片查看器")
                        self.status.configure(text="")
                        self._message("显示图片失败\n"+str(exc))
                        return
        if not (self.shown_serial==self.serial and self.shown_high):
            self.frame_poll_id=self.window.after(RENDER_POLL_MS,self._poll_frame)

    def _clear_image(self,keep_photo=False):
        for name in ("render_id","settle_id","frame_poll_id"):
            ident=getattr(self,name)
            if ident is not None:
                self.window.after_cancel(ident)
                setattr(self,name,None)
        self.generation=self.renderer.reset()
        self.shown_serial=-1
        self.shown_high=False
        if not keep_photo:
            self.canvas.itemconfigure(self.bitmap,image="")
            self.photo=None
        self.image=None
        self.pending_title=None
        self.drag=None
        self.origin=(0.0,0.0)
        self.fit=True

    def close(self):
        if self.closed:
            return
        self.closed=True
        self.loader.cancel()
        for ident in (self.poll_id,self.render_id):
            if ident is not None:
                self.window.after_cancel(ident)
        self.poll_id=self.render_id=None
        self._clear_image()
        self.renderer.close()
        self.ids=()
        self.window.destroy()
        self.on_close()
