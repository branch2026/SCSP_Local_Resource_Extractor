"""V0.7.2 PNG local export: actual PNG pixels, mock Unity objects, real Tk dispatch."""
import hashlib,io,json,os,sqlite3,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre import image_job
from scsp_lre.cache_engine import CacheError,PREFIX
from scsp_lre.codec import real_name
from test_cache_engine import fixture_bundle

class ImageJobs(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.cache=self.base/'D';self.cache.mkdir()
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);')
        self.i=0
    def png(self,size=(1024,768),color=(12,34,56,91)):
        b=io.BytesIO();Image.new('RGBA',size,color).save(b,format='PNG');return b.getvalue()
    def add(self,name,data,kind=64,typ='png',present=True):
        self.i+=1;e=dict(id=f'root/{self.i}/{name}',name=name,type=typ,resource_type=kind,size=len(data),checksum=self.i,seed=5,label_crc=3)
        e['file']=real_name(e);e['sha256']=hashlib.sha256(data).hexdigest()
        self.db.execute('INSERT INTO resource VALUES(?,?)',(e['id'],json.dumps(e)))
        if present:(self.cache/e['file']).write_bytes(data)
        return e
    def run_png(self,es,**kw):
        self.job=image_job.new_job_path(self.base/'exports')
        return image_job.run_job(self.db,self.cache,self.job,[e['id'] for e in es],**kw)
    def out(self,r,n=0):return (self.job/r['files'][n]['file']).read_bytes()
    def test_native_png_preserves_bytes_size_alpha(self):
        data=self.png();e=self.add('icon.png',data);r=self.run_png([e])
        self.assertEqual(r['status'],'PASS');self.assertEqual(self.out(r),data)
        self.assertEqual((r['files'][0]['width'],r['files'][0]['height'],r['files'][0]['has_alpha']),(1024,768,True))
        self.assertEqual((self.cache/e['file']).read_bytes(),data)
        self.assertEqual(r['files'][0]['sha256'],hashlib.sha256(data).hexdigest())
        self.assertTrue((self.job/'raw').is_dir());self.assertTrue((self.job/'decoded').is_dir())
        self.assertEqual(json.loads((self.job/'image-job-report.json').read_text()),r)
    def test_texture_full_resolution(self):
        e=self.add('tex.png',PREFIX+fixture_bundle(),1)
        im=Image.new('RGBA',(1536,768),(1,2,3,27))
        obj=NS(type=NS(name='Texture2D'),read=lambda:NS(m_Name='tex',image=im))
        r=self.run_png([e],env_loader=lambda _:NS(objects=[obj],container={}))
        self.assertEqual(r['status'],'PASS')
        with Image.open(io.BytesIO(self.out(r))) as result:self.assertEqual((result.size,result.getpixel((3,4))),(im.size,(1,2,3,27)))
    def test_sprite_preferred_over_named_atlas(self):
        e=self.add('icon.png',PREFIX+fixture_bundle(),1)
        def obj(typ,size,color):return NS(type=NS(name=typ),read=lambda:NS(m_Name='icon',image=Image.new('RGBA',size,color)))
        r=self.run_png([e],env_loader=lambda _:NS(objects=[obj('Texture2D',(2048,2048),'red'),obj('Sprite',(800,600),(3,4,5,66))],container={}))
        self.assertEqual(r['status'],'PASS')
        with Image.open(io.BytesIO(self.out(r))) as result:self.assertEqual((result.size,result.getpixel((0,0))),((800,600),(3,4,5,66)))
    def test_ambiguous_objects_no_guess(self):
        e=self.add('unknown.png',PREFIX+fixture_bundle(),1)
        def obj(name):return NS(type=NS(name='Texture2D'),read=lambda:NS(m_Name=name,image=Image.new('RGBA',(4,4))))
        r=self.run_png([e],env_loader=lambda _:NS(objects=[obj('x'),obj('y')],container={}))
        self.assertEqual((r['status'],r['png_count']),('FAIL',0));self.assertIn('ambiguous',r['failures'][0]['error'])
        self.assertEqual(len(list((self.job/'images').iterdir())),0)
    def test_batch_collision_and_dedup(self):
        a=self.add('Image.png',self.png());b=self.add('image.png',self.png(color=(5,6,7,8)));c=self.add('CON.png',self.png())
        r=self.run_png([a,b,a,c]);self.assertEqual((r['status'],r['png_count']),('PASS',3))
        names=[Path(f['file']).name for f in r['files']]
        self.assertEqual(names[0],'Image.png');self.assertEqual(len({n.casefold() for n in names}),3)
        self.assertEqual(names[2],'_CON.png');self.assertEqual(self.out(r,1),(self.cache/b['file']).read_bytes())
    def test_partial_missing_corrupt_and_valid(self):
        a=self.add('missing.png',self.png(),present=False);b=self.add('bad.png',b'not a png');c=self.add('ok.png',self.png())
        r=self.run_png([a,b,c]);self.assertEqual((r['status'],r['png_count'],len(r['failures'])),('PARTIAL',1,2));self.assertEqual(r['files'][0]['id'],c['id'])
    def test_corrupt_png_with_signature(self):
        e=self.add('bad.png',self.png()[:-30]);r=self.run_png([e]);self.assertEqual((r['status'],r['png_count']),('FAIL',0));self.assertTrue((self.job/'raw').is_dir())
    def test_dependencies_not_exported_as_selected_images(self):
        a=self.add('a.png',self.png());b=self.add('b.png',self.png())
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(a['id'],0,b['name'],b['id'],'exact_id'))
        r=self.run_png([a]);self.assertEqual(r['png_count'],1);self.assertEqual(len(list((self.job/'raw').iterdir())),2)
        r=self.run_png([a],include_dependencies=False);self.assertEqual(r['png_count'],1);self.assertEqual(len(list((self.job/'raw').iterdir())),1)
    def test_overlap_existing_job_and_mixed_selection(self):
        a=self.add('a.png',self.png());b=self.add('b.txt',b'abc',0,'txt')
        with self.assertRaises(CacheError):self.run_png([a,b])
        with self.assertRaisesRegex(CacheError,'overlapping'):image_job.run_job(self.db,self.cache,self.cache/'out',[a['id']])
        r=self.run_png([a]);old=self.out(r)
        with self.assertRaises(FileExistsError):image_job.run_job(self.db,self.cache,self.job,[a['id']])
        self.assertEqual(self.out(r),old)
    def test_image_limit_no_downscale(self):
        e=self.add('large.png',self.png(size=(4097,4096)))
        r=self.run_png([e]);self.assertEqual((r['status'],r['png_count']),('FAIL',0));self.assertIn('image_limit',r['failures'][0]['error'])
    def test_jpeg_to_png(self):
        b=io.BytesIO();Image.new('RGB',(700,900),'blue').save(b,format='JPEG')
        e=self.add('photo.jpg',b.getvalue(),0,'jpg');r=self.run_png([e]);self.assertEqual(r['status'],'PASS');self.assertEqual(r['files'][0]['file'],'images/photo.png')
        with Image.open(io.BytesIO(self.out(r))) as im:self.assertEqual(im.size,(700,900))

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class ImageGUI(unittest.TestCase):
    def test_image_only_buttons_dispatch_and_restore(self):
        from scsp_lre.ui import App
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            a=App();a.geometry('1450x920');a.update()
            try:
                a._set_category('图片/贴图');a.update()
                self.assertEqual(a.right.pack_slaves()[-2:],[a.detail_export_btn,a.image_controls])
                self.assertFalse(a.fbx_current_btn.winfo_ismapped())
                buttons=a.image_controls.pack_slaves()
                self.assertEqual([b.cget('text') for b in buttons],['导出当前图片 PNG','导出已选图片 PNG'])
                a.current_item={'kind':'resource','record':{'id':'a'}};second={'kind':'resource','record':{'id':'b'}};a.selected={'a':a.current_item,'b':second}
                with patch.object(a,'_export_images') as fn:
                    buttons[0].invoke();fn.assert_called_once_with([a.current_item]);fn.reset_mock()
                    buttons[1].invoke();fn.assert_called_once_with([a.current_item,second])
                for category,control in [('scope:scene',a.scene_controls),('scope:motion',a.motion_controls),('scope:audio',a.audio_controls),('song-families',a.song_controls),('sets',a.fbx_current_btn)]:
                    a._set_category(category);a.update();self.assertFalse(a.image_controls.winfo_ismapped());self.assertTrue(control.winfo_ismapped())
            finally:a._on_close()

if __name__=='__main__':unittest.main()
