"""V075 production code tests; no assertions about real Windows GPU performance."""
import io, os, threading, time, unittest
from unittest.mock import patch
from PIL import Image
import test_v074_viewer as old_viewer
from test_v074_viewer import wait_for
import test_v074_fix2 as old_native
from scsp_lre import image_viewer as v
from scsp_lre.cache_engine import image_rgba,image_bytes,CacheError
from scsp_lre.native_image_viewer import HEADER, NEW_SEQUENCE, LOADING, NAV_SHIFT

class DirectDecode(unittest.TestCase):
    def test_no_intermediate_png_and_exact_alpha(self):
        im=Image.new("RGBA",(19,13))
        im.putdata([(i%256,(i*3)%256,(i*17)%256,i%256) for i in range(19*13)])
        stream=io.BytesIO();im.save(stream,format="PNG")
        raw=stream.getvalue();e={"type":"png","name":"a.png"}
        exported=image_bytes(raw,e)
        with patch.object(Image.Image,"save",side_effect=AssertionError("PNG encode called")):
            out=image_rgba(raw,e)
        with Image.open(io.BytesIO(exported)) as png:
            self.assertEqual(out.tobytes(),im.tobytes())
            self.assertEqual(out.tobytes(),png.convert("RGBA").tobytes())
        with self.assertRaises(CacheError):image_rgba(raw,{"type":"jpg"})
    def test_real_load_image_does_not_encode_png(self):
        fixture=old_viewer.ViewerCore("test_original_pixels_and_no_writes");fixture.setUp()
        try:
            with patch.object(Image.Image,"save",side_effect=AssertionError("PNG encode called")):
                r=v.load_image(fixture.path,fixture.root,v.ImageSequence(fixture.ids),fixture.ids[1])
            self.assertIsNone(r[-1]);self.assertEqual(r[3].getpixel((0,0)),(1,40,70,123))
            self.assertEqual(fixture.path.read_bytes(),fixture.old)
        finally:fixture.doCleanups()

class NeighborWorker(unittest.TestCase):
    def make(self,load):
        worker=v.LatestImageLoader(load);self.addCleanup(worker.close)
        return worker
    def result(self,w,t):return wait_for(lambda:w.take(t))
    def test_direction_hits_and_bound(self):
        ids=("a","b","c","d","e");seq=v.ImageSequence(ids);calls=[]
        def load(path,root,sequence,rid):
            calls.append(rid);return ids,rid,rid+".png",Image.new("RGBA",(10,10),(ord(rid),1,2,3)),None
        w=self.make(load)
        self.result(w,w.submit("db","root",seq,"c"))
        wait_for(lambda:len(w.cache)==2)
        self.assertEqual(calls,["c","d","b"])
        r=self.result(w,w.submit("db","root",seq,"b"))
        self.assertEqual(r[3].getpixel((0,0)),(ord("b"),1,2,3))
        wait_for(lambda:len(w.cache)==2)
        self.assertEqual(calls,["c","d","b","a","c"])
        self.assertLessEqual(len(w.cache),2)
        w.cancel();self.assertEqual(w.cache,{})
    def test_foreground_promotes_inflight(self):
        ids=("a","b","c");seq=v.ImageSequence(ids);entered=threading.Event();release=threading.Event();calls=[]
        def load(path,root,sequence,rid):
            calls.append(rid)
            if rid=="b":entered.set();release.wait(3)
            return ids,rid,rid,Image.new("RGBA",(2,2)),None
        w=self.make(load);self.addCleanup(release.set)
        self.result(w,w.submit("db","D",seq,"a"));self.assertTrue(entered.wait(2))
        t=w.submit("db","D",seq,"b");release.set()
        self.assertEqual(self.result(w,t)[1],"b");self.assertEqual(calls.count("b"),1)
    def test_new_session_discards_old_inflight_even_same_id(self):
        ids=("a","b");seq=v.ImageSequence(ids);entered=threading.Event();release=threading.Event()
        def load(path,root,sequence,rid):
            if root=="old" and rid=="b":entered.set();release.wait(3)
            return ids,rid,rid,Image.new("RGBA",(2,2),(1 if root=="old" else 2,0,0,255)),None
        w=self.make(load);self.addCleanup(release.set)
        self.result(w,w.submit("db","old",seq,"a"));self.assertTrue(entered.wait(2))
        w.cancel();t=w.submit("db","new",seq,"b");release.set()
        self.assertEqual(self.result(w,t)[3].getpixel((0,0))[0],2)
        self.assertNotIn("b",w.cache)
    def test_missing_not_cached_and_can_recover(self):
        ids=("a","b","c");seq=v.ImageSequence(ids);attempts=[]
        def load(path,root,sequence,rid):
            attempts.append(rid)
            if rid=="b":return ids,rid,rid,None,"missing"
            return ids,rid,rid,Image.new("RGBA",(2,2)),None
        w=self.make(load);self.result(w,w.submit(None,None,seq,"a"))
        wait_for(lambda:"b" in attempts and w.active is None)
        self.assertNotIn("b",w.cache)
        self.assertEqual(self.result(w,w.submit(None,None,seq,"b"))[-1],"missing")
        self.assertEqual(attempts.count("b"),2)
        self.assertEqual(self.result(w,w.submit(None,None,seq,"c"))[1],"c")
    def test_byte_budget_and_close(self):
        ids=("a","b","c");seq=v.ImageSequence(ids)
        def load(path,root,sequence,rid):
            return ids,rid,rid,Image.new("RGBA",(10,10)),None
        with patch.object(v,"PREFETCH_BYTES",500):
            w=self.make(load);self.result(w,w.submit(None,None,seq,"b"))
            wait_for(lambda:len(w.cache)==1 and not w.prefetch and w.active is None)
            self.assertEqual(sum(map(w._bytes,w.cache.values())),400)
            w.close();w.thread.join(2);self.assertFalse(w.thread.is_alive());self.assertFalse(w.cache)
    def test_close_during_prefetch_nonblocking(self):
        ids=("a","b");seq=v.ImageSequence(ids);entered=threading.Event();release=threading.Event()
        def load(path,root,sequence,rid):
            if rid=="b":entered.set();release.wait(3)
            return ids,rid,rid,Image.new("RGBA",(2,2)),None
        w=self.make(load);self.addCleanup(release.set)
        self.result(w,w.submit(None,None,seq,"a"));self.assertTrue(entered.wait(2))
        started=time.monotonic();w.close();self.assertLess(time.monotonic()-started,.5)
        release.set();w.thread.join(2);self.assertFalse(w.cache);self.assertFalse(w.thread.is_alive())
    def test_oversized_prefetch_not_retained(self):
        ids=("a","b");seq=v.ImageSequence(ids);done=threading.Event()
        def load(path,root,sequence,rid):
            if rid=="b":done.set()
            return ids,rid,rid,Image.new("RGBA",(10,10)),None
        with patch.object(v,"PREFETCH_BYTES",399):
            w=self.make(load);self.result(w,w.submit(None,None,seq,"a"));self.assertTrue(done.wait(2))
            wait_for(lambda:w.active is None)
            self.assertFalse(w.cache)
            self.assertIsNotNone(self.result(w,w.submit(None,None,seq,"b"))[3])

class NativePage(unittest.TestCase):
    def test_request_flags_absolute_navigation_and_stale_epoch(self):
        v,l,_=old_native.Controller().make();t=v.transport
        try:
            v.open("db","D",v_ids:=vseq(("a","b","c","d")),"b","B")
            first=HEADER.unpack_from(t.requests[-1][0])
            self.assertEqual(first[7],NEW_SEQUENCE|LOADING|1)
            epoch=v.epoch
            l.result=(v_ids.ids,"b","B",Image.new("RGBA",(3,2)),None)
            v._poll()
            self.assertEqual(HEADER.unpack_from(t.requests[-1][0])[7],NEW_SEQUENCE|1)
            t.events.put(f"NAV {epoch} 1 3");t.events.put(f"NAV {epoch} 2 4");t.events.put(f"NAV {epoch} 1 2")
            v._poll();self.assertEqual(l.calls[-1][-1],"d")
            self.assertEqual(HEADER.unpack_from(t.requests[-1][0])[7],(2<<NAV_SHIFT)|LOADING)
            t.events.put(f"NAV {epoch} 3 3");v._poll()
            self.assertEqual(l.calls[-1][-1],"c")
            v.open("db","D",vseq(("a","b")),"a","A")
            t.events.put(f"NAV {epoch} 4 4");v._poll();self.assertEqual(l.calls[-1][-1],"a")
        finally:v.close()
    def test_pipe_failure_falls_back(self):
        v,l,closed=old_native.Controller().make();t=v.transport
        v.open("db","D",vseq(("a",)),"a","A");t.events.put("FAIL pipe_write broken")
        with patch("scsp_lre.native_image_viewer.CPUImageViewer",old_native.Controller.CPU):v._poll()
        self.assertTrue(t.closed);self.assertEqual(v.fallback.opened[-1][-2:],("a","A"))
        v.close();self.assertEqual(closed,[1])

def vseq(ids):return v.ImageSequence(ids)

@unittest.skipUnless(os.environ.get("DISPLAY") or os.name=="nt","GUI required")
class RetainedFrame(unittest.TestCase):
    def test_old_photo_and_identity_until_commit_and_real_failure(self):
        import tkinter as tk
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        ids=("a","b","c");entered=threading.Event();release=threading.Event()
        def load(path,cache,seq,rid):
            if rid=="b":entered.set();release.wait(4)
            if rid=="c":return ids,rid,"c.png",None,"missing"
            return ids,rid,rid+".png",Image.new("RGBA",(40,30),(ord(rid),2,3,255)),None
        w=v.LatestImageLoader(load);self.addCleanup(w.close);self.addCleanup(release.set)
        viewer=v.ImageViewer(root,w,lambda:None);self.addCleanup(viewer.close)
        viewer.open(None,None,v.ImageSequence(ids),"a","a.png")
        wait_for(lambda:viewer.photo is not None and viewer.window.title()=="a.png",root.update)
        photo=viewer.photo;status=viewer.status["text"]
        viewer.step(1);self.assertTrue(entered.wait(2));root.update()
        self.assertIs(viewer.photo,photo);self.assertEqual(viewer.window.title(),"a.png")
        self.assertEqual(viewer.status["text"],status)
        release.set()
        wait_for(lambda:viewer.window.title()=="b.png" and viewer.photo is not None,root.update)
        self.assertIn("2 / 3",viewer.status["text"])
        viewer.step(1);wait_for(lambda:"missing" in viewer.canvas.itemcget(viewer.message,"text"),root.update)
        self.assertIsNone(viewer.photo);self.assertEqual(viewer.window.title(),"c.png")
        viewer.step(-1);wait_for(lambda:viewer.window.title()=="b.png" and viewer.photo is not None,root.update)
        viewer.close()
