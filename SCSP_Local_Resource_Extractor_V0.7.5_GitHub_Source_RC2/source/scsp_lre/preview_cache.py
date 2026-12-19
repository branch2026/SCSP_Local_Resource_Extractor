"""Bounded memory and optional local thumbnail cache; never caches failed reads."""
import hashlib, io, os, tempfile
from pathlib import Path
from PIL import Image
from collections import OrderedDict
from threading import Lock
from .cache_engine import checked, validate_entry, read_resource, image_bytes, separate, CacheError

class PreviewCache:
    def __init__(self, max_bytes=64*1024*1024, max_entries=256, disk_folder=None, disk_limit=256*1024*1024):
        self.max_bytes=max_bytes; self.max_entries=max_entries
        self._data=OrderedDict();self._size=0;self._lock=Lock();self._stripes=[Lock() for _ in range(16)]
        self._epoch=0;self.disk_folder=Path(disk_folder) if disk_folder else None;self.disk_limit=disk_limit;self._disk_writes=0;self._disk_lock=Lock()
    def clear(self):
        with self._lock:
            self._epoch+=1;self._data.clear();self._size=0
    @staticmethod
    def _signature(root,entry):
        validate_entry(entry);root=checked(root);k=entry['file'];stats=[]
        for p in (root/k[:2]/k,root/k,root/k[:2]/k[2:]):
            p=checked(p)
            try:
                s=p.stat();stats.append((str(p),s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_ino,s.st_dev,s.st_mode))
            except FileNotFoundError:stats.append((str(p),None))
        return (str(root),k,entry.get('id'),entry.get('name'),entry.get('type'),entry['size'],entry['resource_type'],entry['seed'],entry.get('sha256'),tuple(stats))
    def _disk_path(self,key):
        if not self.disk_folder:return None
        return self.disk_folder/(hashlib.sha256(repr(('v022-thumb-1',key)).encode()).hexdigest()+'.png')
    def _read_disk(self,p):
        if p is None:return None
        try:
            if p.stat().st_size>2*1024*1024:return None
            data=p.read_bytes()
            with Image.open(io.BytesIO(data)) as im:
                if im.format!='PNG' or max(im.size)>512:return None
                im.load()
            try:os.utime(p,None)
            except OSError:pass
            return data
        except (OSError,ValueError):return None
    def _write_disk(self,p,data):
        if p is None:return
        tmp=None
        try:
            p.parent.mkdir(parents=True,exist_ok=True)
            fd,tmp=tempfile.mkstemp(prefix='.thumb-',dir=p.parent)
            with os.fdopen(fd,'wb') as f:f.write(data)
            os.replace(tmp,p);tmp=None
            with self._disk_lock:
                self._disk_writes+=1
                if self._disk_writes==1 or self._disk_writes%32==0:
                    files=[]
                    for path in p.parent.glob('*.png'):
                        try:st=path.stat();files.append((st.st_mtime_ns,st.st_size,path))
                        except OSError:pass
                    total=sum(x[1] for x in files)
                    for _,size,path in sorted(files):
                        if total<=self.disk_limit:break
                        try:path.unlink();total-=size
                        except OSError:pass
        except OSError:pass
        finally:
            if tmp:
                try:os.unlink(tmp)
                except OSError:pass
    def get(self,root,entry):
        # Same file/card/detail requests share one decode. Check current file metadata before reuse.
        with self._stripes[hash((str(root),entry.get('file')))%len(self._stripes)]:
            key=self._signature(root,entry)
            with self._lock:
                epoch=self._epoch
                if key in self._data:
                    self._data.move_to_end(key);return self._data[key]
            disk=self._disk_path(key)
            if disk is not None:
                try:separate(root,disk.parent)
                except CacheError:disk=None
            data=self._read_disk(disk)
            if data is None:
                _,decoded,_=read_resource(root,entry);data=image_bytes(decoded,entry)
                if disk is not None:
                    with Image.open(io.BytesIO(data)) as im:
                        im.thumbnail((512,512),Image.Resampling.LANCZOS);out=io.BytesIO();im.save(out,format='PNG');data=out.getvalue()
                    if self._signature(root,entry)==key:self._write_disk(disk,data)
            # A concurrently changed file must not seed the cache.
            if self._signature(root,entry)==key and len(data)<=self.max_bytes:
                with self._lock:
                    if epoch==self._epoch:
                        if key in self._data:self._size-=len(self._data.pop(key))
                        self._data[key]=data;self._size+=len(data)
                        while self._size>self.max_bytes or len(self._data)>self.max_entries:
                            _,old=self._data.popitem(last=False);self._size-=len(old)
            return data
