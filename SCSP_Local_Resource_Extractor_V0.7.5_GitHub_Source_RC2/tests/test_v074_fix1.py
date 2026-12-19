"""Fix1 production geometry, bounded rendering, concurrency and real Tk lifecycle."""
import os, sys, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre import image_viewer as v
from test_v074_viewer import wait_for

class Fix1Core(unittest.TestCase):
    def test_manual_floor_and_initial_fit(self):
        size=(1920,1080); vp=(1001,701)
        s=v.fit_scale(size,vp); o=v.clamp_origin(size,vp,s,(0,0))
        self.assertLess(s,1)
        self.assertEqual(v.zoom_at(size,vp,s,o,(100,100),1/v.ZOOM_STEP),(s,o))
        s,o=v.zoom_at(size,vp,s,o,(100,100),v.ZOOM_STEP)
        self.assertEqual(s,1.0)
        for _ in range(100): s,o=v.zoom_at(size,vp,s,o,(200,200),v.ZOOM_STEP)
        self.assertEqual(s,8.0)
        for _ in range(100): s,o=v.zoom_at(size,vp,s,o,(200,200),1/v.ZOOM_STEP)
        self.assertEqual(s,1.0); self.assertEqual(o,tuple(round(x) for x in o))
        self.assertEqual(v.zoom_at(size,vp,1.00000000000001,o,(200,200),.99)[0],1.0)

    def test_geometry_work_area_and_small_image(self):
        work=(0,0,1920,1040); chrome=(100,24)
        self.assertEqual(v.initial_geometry((584,328),work,chrome)[:2],(684,352))
        for work in [(0,0,1920,1040),(-1920,0,0,1040),(1920,-500,4480,900)]:
            w,h,x,y=v.initial_geometry((4000,3000),work,chrome)
            self.assertGreaterEqual(x,work[0]);self.assertGreaterEqual(y,work[1])
            self.assertLessEqual(x+w+24,work[2]);self.assertLessEqual(y+h+56,work[3])
        w,h,*_=v.initial_geometry((1920,1080),(0,0,1920,1040),chrome)
        self.assertGreater(w,1700);self.assertGreater(h,900)

    def test_fast_pixels_actual_size_and_bounded_viewport(self):
        im=Image.new('RGBA',(17,13),(200,100,40,123)); before=im.tobytes()
        rgb=v.prepare_rgb(im)
        for scale in (1.,2.,8.,.25):
            vp=(61,41); o=v.clamp_origin(im.size,vp,scale,(0,0))
            fast,offset=v.render_fast(im,rgb,vp,scale,o)
            fallback,_=v.render_fast(im,None,vp,scale,o)
            self.assertEqual(fast.size,vp);self.assertEqual(offset,(0,0))
            if scale==1:
                self.assertEqual(fast.tobytes(),v.render_view(im,vp,scale,o)[0].convert('RGB').tobytes())
                self.assertEqual(fallback.tobytes(),fast.tobytes())
        self.assertEqual(im.tobytes(),before)
        with patch.object(v,'MAX_PIXELS',2000):
            for vp in ((1000,1000),(100000,1),(1,100000)):
                (w,h),offset=v.bounded_viewport(vp)
                self.assertLessEqual(w*h,2000)
                frame,actual_offset=v.render_fast(im,rgb,vp,8.,(0,0))
                self.assertEqual(frame.size,(w,h));self.assertEqual(actual_offset,offset)
                self.assertEqual(v.render_view(im,vp,8.,(0,0))[1],offset)

    def test_large_original_no_rgb_cache(self):
        im=Image.new('RGBA',(4096,4096),(50,100,200,128))
        self.assertIsNone(v.prepare_rgb(im))
        resized=[]
        real_resize=Image.Image.resize
        def track(image,*args,**kwargs):
            resized.append(image.size)
            return real_resize(image,*args,**kwargs)
        with patch.object(Image.Image,'resize',track):
            frame,_=v.render_fast(im,None,(640,480),8.,(-1000,-500))
        self.assertTrue(resized)
        self.assertTrue(all(w<100 and h<100 for w,h in resized),resized)
        self.assertEqual(frame.size,(640,480))
        self.assertEqual(im.getpixel((100,100)),(50,100,200,128))

    def test_worker_latest_pending_and_generation(self):
        entered=threading.Event(); release=threading.Event(); calls=[]
        original=v.render_fast
        def slow(image,rgb,vp,s,o):
            calls.append(s)
            if s==2:
                entered.set(); release.wait(5)
            return original(image,rgb,vp,s,o)
        im=Image.new('RGBA',(21,31),'red')
        with patch.object(v,'render_fast',slow):
            worker=v.LatestRenderer(); self.addCleanup(worker.close); self.addCleanup(release.set)
            gen=worker.reset()
            def submit(g,n,s): worker.submit(v.RenderRequest(g,n,im,(80,60),s,(0,0),False))
            submit(gen,1,2.);self.assertTrue(entered.wait(2))
            for i in range(2,20):submit(gen,i,3.)
            newgen=worker.reset();submit(newgen,20,4.)
            release.set()
            result=wait_for(worker.take)
            self.assertEqual(result[:3],(newgen,20,False))
            self.assertEqual(calls,[2.,4.])
            worker.close();worker.thread.join(2);self.assertFalse(worker.thread.is_alive())

    def test_worker_settled_reference_and_original_pixels(self):
        im=Image.new('RGBA',(51,71),(2,67,222,139)); before=im.tobytes()
        worker=v.LatestRenderer();self.addCleanup(worker.close)
        gen=worker.reset()
        for i,s in enumerate((.5,1.,1.1,2.,8.)):
            vp=(150,100); o=v.clamp_origin(im.size,vp,s,(-10,-20))
            worker.submit(v.RenderRequest(gen,i,im,vp,s,o,True))
            r=wait_for(worker.take)
            self.assertEqual(r[:3],(gen,i,True))
            self.assertEqual(r[4].tobytes(),v.render_view(im,vp,s,o)[0].convert('RGB').tobytes())
        self.assertEqual(im.tobytes(),before)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class Fix1GUI(unittest.TestCase):
    def test_initial_large_fit_manual_floor_photo_reuse_keys_and_close(self):
        import tkinter as tk
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        ids=('large','small')
        def load(path,cache,seq,rid):
            return ids,rid,rid+'.png',Image.new('RGBA',(4000,2500) if rid=='large' else (584,328),(40,80,120,128)),None
        loader=v.LatestImageLoader(load);self.addCleanup(loader.close)
        viewer=v.ImageViewer(root,loader,lambda:None);self.addCleanup(viewer.close)
        viewer.open(None,None,v.ImageSequence(ids),'large','large.png')
        def settled(): return viewer.photo is not None and viewer.shown_high and viewer.shown_serial==viewer.serial
        wait_for(settled,root.update)
        self.assertLess(viewer.scale,1); self.assertGreater(viewer.window.winfo_width(),1000)
        x,y=viewer.canvas.winfo_width()//2,viewer.canvas.winfo_height()//2
        def wheel(delta):
            viewer.canvas.event_generate('<MouseWheel>',x=x,y=y,delta=delta);root.update()
        s=viewer.scale;wheel(-120);self.assertEqual(s,viewer.scale)
        ph=viewer.photo
        wheel(120);self.assertEqual(viewer.scale,1.0)
        for _ in range(5):wheel(120)
        for _ in range(12):wheel(-120)
        self.assertEqual(viewer.scale,1.0);wait_for(settled,root.update)
        self.assertIs(viewer.photo,ph)
        viewer.canvas.focus_force();root.update();viewer.canvas.event_generate('<Down>');root.update()
        wait_for(settled,root.update)
        self.assertEqual(viewer.image.size,(584,328));self.assertEqual(viewer.scale,1.)
        viewer.canvas.event_generate('<Up>');root.update()
        viewer.close();root.update()
        viewer.renderer.thread.join(4)
        self.assertFalse(viewer.renderer.thread.is_alive());self.assertIsNone(viewer.photo)

    def test_small_initial_window_natural_pixels(self):
        import tkinter as tk
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        loader=v.LatestImageLoader(lambda *args:(('a',),'a','small.png',Image.new('RGBA',(584,328),'blue'),None))
        self.addCleanup(loader.close)
        viewer=v.ImageViewer(root,loader,lambda:None);self.addCleanup(viewer.close)
        viewer.open(None,None,v.ImageSequence(('a',)),'a','small.png')
        wait_for(lambda:viewer.shown_high,root.update)
        self.assertEqual(viewer.scale,1.)
        self.assertGreaterEqual(viewer.canvas.winfo_width(),584)
        self.assertGreaterEqual(viewer.canvas.winfo_height(),328)
        self.assertLess(viewer.window.winfo_width(),900)

if __name__=='__main__':unittest.main()
