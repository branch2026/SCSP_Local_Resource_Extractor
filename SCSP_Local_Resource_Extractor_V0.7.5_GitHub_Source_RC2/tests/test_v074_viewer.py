"""V0.7.4 production viewer, read-only loading, real Tk and request lifecycle."""
import io, json, os, sqlite3, sys, tempfile, threading, time, unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre.image_viewer import (ImageSequence, snapshot, load_image, LatestImageLoader,
    fit_scale, clamp_origin, zoom_at, render_view, ImageViewer)
from scsp_lre.integration import connect
from scsp_lre.paged_query import QueryItems
from scsp_lre.codec import real_name

def wait_for(predicate, pump=lambda:None, timeout=10):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        pump()
        value=predicate()
        if value:return value
        time.sleep(.01)
    raise AssertionError("timed out")

def png(size,color):
    stream=io.BytesIO();Image.new('RGBA',size,color).save(stream,format='PNG')
    return stream.getvalue()

class ViewerCore(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.path=self.root/'db.sqlite'
        self.entries=[]
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE resource(id TEXT PRIMARY KEY,name,type,file,size,category,payload)')
            for i,name in enumerate(['a/chr_1.png','b/chr_1.png','missing.png','music_jacket_1.png']):
                data=png((100+i,60+i),(i,40,70,123))
                e=dict(id='root/'+name,name=name,type='png',resource_type=64,size=len(data),checksum=i+1,seed=5,label_crc=3)
                e['file']=real_name(e);self.entries.append(e)
                if i!=2:(self.root/e['file']).write_bytes(data)
                db.execute('INSERT INTO resource VALUES(?,?,?,?,?,?,?)', (e['id'],name,'png',e['file'],len(data),'图片/贴图',json.dumps(e)))
            db.commit()
        self.ids=tuple(e['id'] for e in self.entries)
        self.old=self.path.read_bytes()

    def test_original_pixels_and_no_writes(self):
        e=self.entries[1];source=self.root/e['file'];before=source.read_bytes()
        result=load_image(self.path,self.root,ImageSequence(None),e['id'])
        self.assertEqual(result[:3],(self.ids,e['id'],e['name']))
        self.assertIsNone(result[4]);self.assertEqual(result[3].size,(101,61))
        self.assertEqual(result[3].getpixel((0,0)),(1,40,70,123))
        self.assertEqual(source.read_bytes(),before);self.assertEqual(self.path.read_bytes(),self.old)

    def test_missing_corrupt_and_outside_snapshot(self):
        seq=ImageSequence(self.ids)
        self.assertIn('missing',load_image(self.path,self.root,seq,self.ids[2])[4])
        (self.root/self.entries[0]['file']).write_bytes(b'broken')
        self.assertIsNone(load_image(self.path,self.root,seq,self.ids[0])[3])
        self.assertEqual(load_image(self.path,self.root,ImageSequence(self.ids[:1]),self.ids[1])[0],())
        self.assertIn('目录',load_image(self.path,None,seq,self.ids[1])[4])

    def test_snapshot_query_and_materialized_order(self):
        with closing(connect(self.path)) as db:
            q=QueryItems(db,'图片/贴图','','chr_',2,lambda *a:None)
            seq=snapshot(q)
            q.query='unrelated'
            result=load_image(self.path,self.root,seq,self.ids[1])
            self.assertEqual(result[0],self.ids[:2])
            q=QueryItems(db,'图片/贴图','','',2,lambda *a:None,ordered_ids=self.ids[1::-1])
            self.assertEqual(snapshot(q).ids,self.ids[1::-1])
        items=[dict(kind='resource',group='图片/贴图',record=e) for e in self.entries[::-1]]
        seq=snapshot(items);items.clear();self.assertEqual(seq.ids,self.ids[::-1])

    def test_zoom_crop_and_alpha(self):
        im=Image.new('RGBA',(1920,1080),(23,44,65,128));before=im.tobytes()
        self.assertAlmostEqual(fit_scale(im.size,(800,600)),800/1920)
        origin=clamp_origin(im.size,(800,600),1,(-500,-200))
        z,point=zoom_at(im.size,(800,600),1,origin,(300,200),1.25)
        self.assertAlmostEqual((300-origin[0]),(300-point[0])/z)
        self.assertAlmostEqual((200-origin[1]),(200-point[1])/z)
        for zoom in (1,2,8):
            view,offset=render_view(im,(800,600),zoom,(-400,-200))
            self.assertEqual(view.size,(800,600));self.assertEqual(offset,(0,0))
        self.assertEqual(im.tobytes(),before)

    def test_latest_request_cancel_and_reuse(self):
        start=threading.Event();release=threading.Event();calls=[]
        def load(path,root,seq,rid):
            calls.append(rid)
            if rid=='a':start.set();release.wait(5)
            return seq.ids,rid,rid,None,'test'
        worker=LatestImageLoader(load);self.addCleanup(worker.close);self.addCleanup(release.set)
        seq=ImageSequence(('a','b','c'))
        t1=worker.submit(None,None,seq,'a');self.assertTrue(start.wait(2))
        t2=worker.submit(None,None,seq,'b');t3=worker.submit(None,None,seq,'c')
        release.set()
        result=wait_for(lambda:worker.take(t3));self.assertEqual(result[1],'c')
        self.assertEqual(calls,['a','c']);self.assertIsNone(worker.take(t1));self.assertIsNone(worker.take(t2))
        t4=worker.submit(None,None,seq,'a');worker.cancel();self.assertIsNone(worker.take(t4))
        t5=worker.submit(None,None,seq,'b');self.assertEqual(wait_for(lambda:worker.take(t5))[1],'b')

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class ViewerGUI(unittest.TestCase):
    def test_production_window_zoom_flip_missing_and_close(self):
        import tkinter as tk
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        ids=('a','b','c')
        def load(path,cache,seq,rid):
            if rid=='b':return ids,rid,'missing.png',None,'missing'
            return ids,rid,rid+'.png',Image.new('RGBA',(1200,900),(12,34,56,90)),None
        worker=LatestImageLoader(load);self.addCleanup(worker.close)
        closed=[];v=ImageViewer(root,worker,lambda:closed.append(True))
        self.addCleanup(v.close)
        v.open(None,None,ImageSequence(ids),'a','a.png')
        wait_for(lambda:v.photo is not None,root.update)
        self.assertEqual(v.prev['state'],'disabled');self.assertEqual(v.window.title(),'a.png')
        v.canvas.focus_force();root.update()
        x,y=v.canvas.winfo_width()//2,v.canvas.winfo_height()//2
        old=v.scale
        v.canvas.event_generate('<MouseWheel>',x=x,y=y,delta=120);root.update()
        self.assertGreater(v.scale,old)
        for _ in range(6):v.canvas.event_generate('<MouseWheel>',x=x,y=y,delta=120);root.update()
        old=v.origin
        v.canvas.event_generate('<ButtonPress-1>',x=x,y=y)
        v.canvas.event_generate('<B1-Motion>',x=x+40,y=y+30);root.update()
        self.assertNotEqual(v.origin,old)
        v.canvas.event_generate('<ButtonRelease-1>',x=x+40,y=y+30)
        v.canvas.event_generate('<Right>');root.update()
        wait_for(lambda:'missing' in v.canvas.itemcget(v.message,'text'),root.update)
        self.assertIsNone(v.image);self.assertIsNone(v.photo);self.assertEqual(v.window.title(),'missing.png')
        v.next.invoke();wait_for(lambda:v.photo is not None and v.window.title()=="c.png",root.update)
        self.assertEqual(v.window.title(),'c.png');self.assertEqual(v.next['state'],'disabled')
        v.step(1);self.assertEqual(v.index,2)
        v.canvas.focus_force();root.update();v.canvas.event_generate('<Escape>');root.update()
        self.assertTrue(v.closed);self.assertIsNone(v.image);self.assertEqual(closed,[True])

    def test_real_app_double_click_and_filtered_snapshot(self):
        from scsp_lre.ui import App
        import test_catalog_db as fixture
        f=fixture.Tests();f.setUp();self.addCleanup(f.tearDown)
        cache=f.p/'D';cache.mkdir();entries=[]
        for i,name in enumerate(['a/chr_1.png','b/chr_1.png','chr_3.png','music_jacket_1.png']):
            data=png((100+i,70+i),(i,20,40,128))
            e=fixture.entry('root',name,900+i)
            e.update(type='png',resource_type=64,seed=11,size=len(data));e['file']=fixture.file_key(e)
            f.entries.append(e);entries.append(e)
            (cache/e['file']).write_bytes(data)
        f.write()
        with patch.dict(os.environ,{'LOCALAPPDATA':str(f.p/'settings')}):
            a=App();a.geometry('1600x1000');a.cache.set_root(cache);a.update()
            def ready():
                return not(a._loading or a.filter_busy or a.page_busy or a.virtual_after or a.preview_pending or a.pending_filter)
            def wait():wait_for(ready,a.update,15)
            def click_at(x,y,n=2):
                # Tk recognizes the double event from two physical press/release pairs.
                for _ in range(n):
                    a.canvas.event_generate('<ButtonPress-1>',x=x,y=y)
                    a.canvas.event_generate('<ButtonRelease-1>',x=x,y=y)
                a.update()
            def coords(e,checkbox=False):
                it=next(w for w in a.card_widgets.values() if w['item']['record']['id']==e['id'])
                l,t,w,h=it['position'];return int(l+(10 if checkbox else w//2)-a.canvas.canvasx(0)),int(t+(10 if checkbox else h//2)-a.canvas.canvasy(0))
            try:
                a._start_import(f.ip,f.master);wait();a._set_category('图片/贴图');wait()
                self.assertEqual(len(a.filtered_items),4)
                # Checkbox double click toggles twice; it must not open the viewer.
                click_at(*coords(entries[0],True));self.assertIsNone(a.image_viewer);self.assertEqual(len(a.selected),0)
                a.image_subtype_var.set(next(k for k,v in a.image_subtype_choice.items() if v=='portrait'));a._apply_filters();wait()
                click_at(*coords(entries[1]))
                v=wait_for(lambda:a.image_viewer,a.update)
                wait_for(lambda:v.photo is not None,a.update)
                self.assertEqual(v.window.title(),entries[1]['name']);self.assertEqual(v.image.size,(101,71))
                self.assertEqual(v.ids,tuple(e['id'] for e in entries[:3]));self.assertEqual(len(a.selected),0)
                a.search_var.set('chr_3');a._apply_filters();wait()
                # Existing viewer remains on original sequence.
                v.step(-1);wait_for(lambda:v.photo is not None and v.window.title()==entries[0]["name"],a.update)
                self.assertEqual(v.image.size,(100,70))
                a._refresh_local_status();wait();self.assertIsNone(a.image_viewer);self.assertTrue(v.closed)
                click_at(*coords(entries[2]))
                v=wait_for(lambda:a.image_viewer,a.update);wait_for(lambda:v.photo is not None,a.update)
                self.assertEqual(v.ids,(entries[2]['id'],));self.assertEqual(v.image.size,(102,72))
                a._start_import(f.ip,f.master);wait();self.assertIsNone(a.image_viewer);self.assertTrue(v.closed)
                a.search_var.set('');a._set_category('all');wait()
                # Non-image category still uses legacy click path.
                w=next(iter(a.card_widgets.values()));l,t,width,height=w['position']
                click_at(int(l+width//2),int(t+height//2));self.assertIsNone(a.image_viewer)
            finally:
                a._close_image_viewer()
                wait()
                a._on_close()

if __name__=='__main__':unittest.main()
