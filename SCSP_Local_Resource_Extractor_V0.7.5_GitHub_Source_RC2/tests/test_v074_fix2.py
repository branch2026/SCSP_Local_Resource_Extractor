"""Portable tests of the exact production transport and controller; no Windows GPU claims."""
import io, os, sys, time, threading, unittest, subprocess, tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"source"))
from scsp_lre.native_image_viewer import packet, HEADER, MAGIC, PipeTransport, PreferredImageViewer
from scsp_lre.image_viewer import ImageSequence

def wait(predicate,timeout=3):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        if predicate():return True
        time.sleep(.005)
    return False

class Protocol(unittest.TestCase):
    def test_packet_utf8_rgba(self):
        im=Image.new("RGBA",(2,3),(12,34,56,78));head,src=packet(3,2,4,"角色立绘",im,1)
        fields=HEADER.unpack_from(head)
        self.assertEqual(fields,(MAGIC,1,3,2,3,2,4,1,len("角色立绘".encode())))
        self.assertEqual(head[36:].decode(),"角色立绘")
        self.assertIs(src,im)
        self.assertEqual(src.tobytes(),bytes([12,34,56,78])*6)
    def test_build_is_optional_and_restores_working_directory(self):
        root=Path(__file__).resolve().parents[1]
        run=(root/"Run.bat").read_bytes();build=(root/"Build_Image_Viewer.bat").read_bytes()
        for data in (run,build):self.assertNotIn(b"\n",data.replace(b"\r\n",b""))
        self.assertIn(b"if not defined SCSP_IMAGE_VIEWER_CPU if not exist",run)
        self.assertIn(b'call "%~dp0Build_Image_Viewer.bat"',run)
        self.assertIn(b'cd /d "%~dp0"\r\n)\r\n',run)
        self.assertIn(b"pushd",build);self.assertIn(b"popd",build)
        self.assertIn(b"/utf-8",build);self.assertIn(b"d2d1.lib",build)
        self.assertNotIn(b"pip install",build)
        self.assertNotIn(b"curl ",build)
    def test_packet_limits(self):
        with self.assertRaises(ValueError):packet(1,1,1,"bad",Image.new("RGB",(2,2)))
        head,src=packet(1,0,0,"错"*9000,None,4)
        self.assertLessEqual(len(head)-36,16384)
        self.assertEqual(HEADER.unpack_from(head)[1:5],(2,1,0,0))
        head[36:].decode()
        self.assertIsNone(src)
    def test_real_pipe_echo_and_cleanup(self):
        code="""import sys,struct
h=sys.stdin.buffer.read(36)
a=struct.unpack('<9I',h)
t=sys.stdin.buffer.read(a[8])
data=sys.stdin.buffer.read(a[3]*a[4]*4)
print('IMAGE '+str(a[2]),flush=True)
print(data.hex(),flush=True)
"""
        p=subprocess.Popen([sys.executable,"-c",code],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        t=PipeTransport(p);self.addCleanup(t.close)
        t.submit(packet(55,1,1,"abc",Image.new("RGBA",(2,1),(1,2,3,4))))
        self.assertEqual(t.events.get(timeout=3),"IMAGE 55")
        self.assertEqual(t.events.get(timeout=3),"0102030401020304")
        self.assertEqual(t.events.get(timeout=3),"EOF")
        t.close();self.assertTrue(wait(lambda:p.poll() is not None))
    def test_latest_writer_pending_only(self):
        class Blocking:
            def __init__(self):self.enter=threading.Event();self.release=threading.Event();self.items=[]
            def write(self,x):self.enter.set();self.release.wait(2);self.items.append(x)
            def flush(self):pass
            def close(self):pass
        class Process:
            stdin=Blocking();stdout=io.BytesIO()
            def poll(self):return 0
            def wait(self,timeout):return 0
        p=Process();t=PipeTransport(p);self.addCleanup(t.close)
        t.submit(packet(1,1,2,"first"));self.assertTrue(p.stdin.enter.wait(1))
        for i in range(2,100):t.submit(packet(i,1,2,str(i)))
        self.assertEqual(HEADER.unpack_from(t.pending[0])[2],99)
        p.stdin.release.set()
        self.assertTrue(wait(lambda:len(p.stdin.items)==2))
        self.assertEqual([HEADER.unpack_from(x)[2] for x in p.stdin.items],[1,99])

class Controller(unittest.TestCase):
    class Parent:
        def __init__(self):self.id=0;self.timers={}
        def winfo_id(self):return 123
        def after(self,ms,cb):self.id+=1;self.timers[self.id]=cb;return self.id
        def after_cancel(self,id):self.timers.pop(id,None)
    class Loader:
        def __init__(self):self.calls=[];self.result=None;self.cancelled=0
        def submit(self,*args):self.calls.append(args);return len(self.calls)
        def take(self,token):r=self.result;self.result=None;return r
        def cancel(self):self.cancelled+=1
    class Transport:
        def __init__(self,p):
            import queue
            self.events=queue.Queue();self.requests=[];self.closed=False
        def submit(self,r):self.requests.append(r)
        def close(self):self.closed=True
    class CPU:
        def __init__(self,parent,loader,close):
            self.on_close=close;self.opened=[]
            self.status=type("Status",(),{"configure":lambda self,**kw:None})()
        def open(self,*a):self.opened.append(a)
        def close(self):self.on_close()
    def make(self):
        parent=self.Parent();loader=self.Loader();closed=[]
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/"viewer.exe";exe.touch()
            with patch("scsp_lre.native_image_viewer.PipeTransport",self.Transport),patch.dict(os.environ,{},clear=True):
                v=PreferredImageViewer(parent,loader,lambda:closed.append(1),exe=exe,popen=lambda *a,**kw:object(),force_native=True)
        return v,loader,closed
    def test_open_flip_close(self):
        v,l,closed=self.make();t=v.transport
        v.open("db","root",ImageSequence(("a","b","c")),"b","B")
        t.events.put("READY HARDWARE");l.result=(("a","b","c"),"b","B",Image.new("RGBA",(3,2)),None)
        v._poll()
        self.assertEqual(HEADER.unpack_from(t.requests[-1][0])[3:8],(3,2,2,3,3))
        t.events.put("NEXT");v._poll();self.assertEqual(l.calls[-1][-1],"c")
        t.events.put("NEXT");v._poll();self.assertEqual(len(l.calls),2)
        t.events.put("CLOSE");v._poll();self.assertEqual(closed,[1]);self.assertTrue(t.closed)
    def test_native_fail_reopens_same_resource(self):
        v,l,closed=self.make();t=v.transport
        v.open("db","root",ImageSequence(("a","b")),"a","A")
        t.events.put("FAIL hardware_target 0x80004005")
        with patch("scsp_lre.native_image_viewer.CPUImageViewer",self.CPU):v._poll()
        self.assertEqual(v.fallback.opened[-1][-2: ],("a","A"))
        self.assertTrue(t.closed);self.assertEqual(closed,[])
        v.close();self.assertEqual(closed,[1])
    def test_error_packet_and_no_wrap(self):
        v,l,closed=self.make();t=v.transport
        v.open("db","root",ImageSequence(("a",)),"a","A")
        t.events.put("PREV")
        l.result=(("a",),"a","A",None,"missing")
        v._poll()
        head,_=t.requests[-1];self.assertEqual(HEADER.unpack_from(head)[1],2)
        self.assertIn("missing",head[36:].decode());self.assertEqual(len(l.calls),1)
        v.close()
if __name__=="__main__":unittest.main()
