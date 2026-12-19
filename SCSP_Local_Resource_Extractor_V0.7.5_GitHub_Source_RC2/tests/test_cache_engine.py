import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"source"))
import hashlib,io,json,sqlite3,struct,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
import lz4.frame
from PIL import Image
from scsp_lre.codec import real_name,crypt
from scsp_lre.cache_engine import *

def fixture_bundle():
    h=b'UnityFS\0'+struct.pack('>I',7)+b'5.x.x\0'+b'6000.1.16f1\0'; tail=b'fake-block'
    return h+struct.pack('>QIII',len(h)+20+len(tail),len(tail),len(tail),0)+tail

def entry(data,kind=1,typ='png',i=1,sha=False,size=None):
    e=dict(id='root/test/'+str(i),name='sample.'+typ,type=typ,resource_type=kind,size=len(data) if size is None else size,checksum=i,seed=5,label_crc=3)
    e['file']=real_name(e)
    if sha:e['sha256']=hashlib.sha256(data).hexdigest()
    return e
class Test(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name);self.root=self.base/'D';self.root.mkdir();self.raw=PREFIX+fixture_bundle();self.e=entry(self.raw)
    def tearDown(self):self.tmp.cleanup()
    def put(self,e,data,layout=0):
        k=e['file'];p=[self.root/k[:2]/k,self.root/k,self.root/k[:2]/k[2:]][layout];p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);return p
    def db(self,es,deps=()):
        d=sqlite3.connect(':memory:');self.addCleanup(d.close);d.executescript('CREATE TABLE resource(id,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);');d.executemany('INSERT INTO resource VALUES(?,?)',[(e['id'],json.dumps(e)) for e in es]);d.executemany('INSERT INTO dependency VALUES(?,?,?,?,?)',deps);return d
    def test_three_layouts(self):
        for i in range(3):
            p=self.put(self.e,self.raw,i);self.assertEqual(read_resource(self.root,self.e)[1],fixture_bundle());p.unlink()
    def test_missing_then_present(self):
        with self.assertRaisesRegex(CacheError,'missing'):read_resource(self.root,self.e)
        self.put(self.e,self.raw);read_resource(self.root,self.e)
    def test_size_mismatch(self):
        self.put(self.e,self.raw[:-1]);self.assertRaisesRegex(CacheError,'size_mismatch',read_resource,self.root,self.e)
    def test_bad_prefix(self):
        self.put(self.e,b'xxxx'+self.raw[4:]);self.assertRaisesRegex(CacheError,'prefix',read_resource,self.root,self.e)
    def test_bad_header(self):
        self.put(self.e,PREFIX+b'x'*(len(self.raw)-4));self.assertRaises(CacheError,read_resource,self.root,self.e)
    def test_plus4_candidate(self):
        e=entry(self.raw,size=len(self.raw)-4);self.put(e,self.raw);self.assertEqual(read_resource(self.root,e)[2]['size_policy'],'prefix_plus4_candidate')
    def test_hash(self):
        e=entry(self.raw,sha=True);self.put(e,self.raw);self.assertTrue(read_resource(self.root,e)[2]['expected_hash_verified']);self.put(e,self.raw[:-1]+b'z');self.assertRaisesRegex(CacheError,'sha256',read_resource,self.root,e)
    def test_bad_key(self):
        self.e['file']='A'*26;self.assertRaisesRegex(CacheError,'invalid_file_key',read_resource,self.root,self.e)
    def test_conflicting_paths(self):
        self.put(self.e,self.raw);self.put(self.e,self.raw[:-1]+b'z',1);self.assertRaisesRegex(CacheError,'conflicting',read_resource,self.root,self.e)
    def test_same_duplicate(self):
        self.put(self.e,self.raw);self.put(self.e,self.raw,1);self.assertEqual(read_resource(self.root,self.e)[0],self.raw)
    def test_symlink(self):
        p=self.base/'external';p.write_bytes(self.raw);(self.root/self.e['file']).symlink_to(p);self.assertRaisesRegex(CacheError,'unsafe_path',read_resource,self.root,self.e)
    def test_type64(self):
        d=b'@UTF'+b'fake';e=entry(d,64,'acb');self.put(e,d);self.assertEqual(read_resource(self.root,e)[1],d)
    def test_type0(self):
        d=b'raw text';e=entry(d,0,'txt');self.put(e,d);self.assertEqual(read_resource(self.root,e)[1],d)
    def test_type65(self):
        d=lz4.frame.compress(b'hello');e=entry(d,65,'json');self.put(e,d);self.assertEqual(read_resource(self.root,e)[1],b'hello')
    def test_type66(self):
        c=lz4.frame.compress(b'hello');e=entry(c,66,'bytes');d=crypt(c,struct.pack('>QQQ',e['seed'],e['label_crc'],e['size']));self.put(e,d);self.assertEqual(read_resource(self.root,e)[1],b'hello')
    def test_bad_frame(self):
        d=lz4.frame.compress(b'hello')[:-1];e=entry(d,65,'json');self.put(e,d);self.assertRaisesRegex(CacheError,'decode_failed',read_resource,self.root,e)
    def test_trailing_frame(self):
        d=lz4.frame.compress(b'hello')+b'x';e=entry(d,65,'json');self.put(e,d);self.assertRaisesRegex(CacheError,'decode_failed',read_resource,self.root,e)
    def test_raw_signature(self):
        d=b'not audio';e=entry(d,64,'acb');self.put(e,d);self.assertRaisesRegex(CacheError,'raw_signature',read_resource,self.root,e)
    def test_cycle_and_candidate(self):
        a=self.e;b=entry(self.raw,i=2);c=entry(self.raw,i=3);d=self.db([a,b,c],[(a['id'],0,'b',b['id'],'same_catalog'),(b['id'],0,'a',a['id'],'exact_id'),(b['id'],1,'c',c['id'],'basename_candidate')]);es,issues=closure(d,[a['id']]);self.assertEqual(len(es),2);self.assertEqual(issues[0]['status'],'basename_candidate');self.assertEqual(closure(d,[a['id']],max_items=1)[1][-1]['status'],'dependency_limit')
    def test_empty_export(self):
        d=self.db([]);r=export_job(d,self.root,self.base/'out',[]);self.assertEqual(r['status'],'FAIL');self.assertEqual(r['copied_count'],0)
    def test_partial_export(self):
        b=entry(self.raw,i=2);d=self.db([self.e,b]);p=self.put(self.e,self.raw);self.put(b,self.raw[:-1]);r=export_job(d,self.root,self.base/'out',[self.e['id'],b['id']]);self.assertEqual((r['status'],r['copied_count']),('PARTIAL',1));self.assertEqual(p.read_bytes(),self.raw);self.assertEqual(len(list((self.base/'out/raw').iterdir())),1)
    def test_success_and_no_overwrite(self):
        d=self.db([self.e]);self.put(self.e,self.raw);out=self.base/'out';r=export_job(d,self.root,out,[self.e['id']]);self.assertEqual(r['status'],'PASS');self.assertEqual((out/r['resources'][0]['decoded']).read_bytes(),fixture_bundle());self.assertRaises(FileExistsError,export_job,d,self.root,out,[self.e['id']])
    def test_overlap(self):
        self.assertRaisesRegex(CacheError,'overlapping',export_job,self.db([]),self.root,self.root/'output',[])
    def test_png(self):
        b=io.BytesIO();Image.new('RGBA',(3,4),(100,200,50,255)).save(b,format='PNG');data=b.getvalue();out=image_bytes(data,self.e);self.assertEqual(Image.open(io.BytesIO(out)).getpixel((0,0)),(100,200,50,255));self.assertRaises(Exception,image_bytes,data[:16],self.e)
    def test_raw_image_formats(self):
        for typ,fmt in [('jpg','JPEG'),('jpeg','JPEG'),('bmp','BMP'),('tga','TGA'),('webp','WEBP')]:
            with self.subTest(typ=typ):
                b=io.BytesIO(); Image.new('RGB',(3,4),(64,128,200)).save(b,format=fmt)
                out=image_bytes(b.getvalue(),{'type':typ,'name':'sample.'+typ})
                with Image.open(io.BytesIO(out)) as im:self.assertEqual((im.format,im.size),('PNG',(3,4)))
    def test_wrong_raw_image_format(self):
        b=io.BytesIO();Image.new('RGB',(3,4)).save(b,format='JPEG')
        self.assertRaisesRegex(CacheError,'image_format_mismatch',image_bytes,b.getvalue(),{'type':'png','name':'sample.png'})
    def test_mock_texture_selection(self):
        def obj(name):return NS(type=NS(name='Texture2D'),read=lambda:NS(m_Name=name,image=Image.new('RGB',(2,3))))
        loader=lambda _:NS(objects=[obj('other'),obj('sample')]);self.assertEqual(Image.open(io.BytesIO(image_bytes(fixture_bundle(),self.e,loader))).size,(2,3));self.assertRaisesRegex(CacheError,'ambiguous',image_bytes,fixture_bundle(),self.e,lambda _:NS(objects=[obj('a'),obj('b')]))
if __name__=='__main__':unittest.main()
