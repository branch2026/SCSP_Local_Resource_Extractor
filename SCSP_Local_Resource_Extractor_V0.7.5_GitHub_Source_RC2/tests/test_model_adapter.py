import hashlib,json,sqlite3,struct,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from scsp_lre import model_adapter as adapter
from scsp_lre.codec import real_name
from scsp_lre.cache_engine import PREFIX

def bundle():
    h=b'UnityFS\0'+struct.pack('>I',7)+b'5.x.x\0'+b'6000.1.16f1\0';tail=b'fixture-only'
    return h+struct.pack('>QIII',len(h)+20+len(tail),len(tail),len(tail),0)+tail

def entry(name,seq,deps=(),kind='prefab'):
    e=dict(id='root/assetbundles/'+name,catalog='root/assetbundles',name=name,type=kind,contents=[],dependencies=list(deps),size=len(PREFIX+bundle()),checksum=seq,seed=5,label_crc=3,resource_type=1)
    e['file']=real_name(e);return e

class TestBridge(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.cache=self.root/'D';self.cache.mkdir();self.out=self.root/'job';self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);')
        self.db.executemany('INSERT INTO metadata VALUES(?,?)',[(k,json.dumps(v)) for k,v in dict(game_version='test',resource_version='test@fixture',mode='SYNTHETIC').items()]);self.mesh=entry('mesh.asset',2,kind='asset');self.head=entry('m_head_14.prefab',1,[self.mesh['id']]);self.insert([self.head,self.mesh])
    def insert(self,es):
        self.db.executemany('INSERT INTO resource VALUES(?,?)',[(e['id'],json.dumps(e)) for e in es]);self.db.executemany('INSERT INTO dependency VALUES(?,?,?,?,?)',[(e['id'],i,x,x,'exact_id') for e in es for i,x in enumerate(e['dependencies'])])
    def put(self,e):
        p=self.cache/e['file'][:2]/e['file'];p.parent.mkdir(exist_ok=True);p.write_bytes(PREFIX+bundle());return p
    def ready(self):
        self.put(self.head);self.put(self.mesh);return adapter.prepare(self.db,self.cache,self.out,[self.head['id']])
    def test_plan(self):
        p=adapter.plan(self.db,[self.head['id']]);self.assertTrue(p['dependency_complete']);self.assertEqual(p['selected_ids'],[self.head['id']]);self.assertEqual(p['unique_files'],2)
    def test_no_non_model(self):
        with self.assertRaises(adapter.BridgeError):adapter.plan(self.db,[self.mesh['id']])
    def test_missing_local_cache(self):
        self.put(self.head)
        with self.assertRaises(adapter.BridgeError):adapter.prepare(self.db,self.cache,self.out,[self.head['id']])
        self.assertFalse((self.out/'manifest.json').exists());self.assertTrue((self.out/'export-manifest.json').exists())
    def test_missing_geometry_blocks(self):
        head91=entry('m_head_91.prefab',3);self.insert([head91]);p=adapter.plan(self.db,[head91['id']]);self.assertFalse(p['dependency_complete']);self.assertEqual(sum(x['status']=='missing_geometry' for x in p['unresolved_dependencies']),16)
    def test_resolver_disagreement(self):
        self.db.execute('DELETE FROM dependency');p=adapter.plan(self.db,[self.head['id']]);self.assertFalse(p['dependency_complete']);self.assertTrue(any(x['status']=='resolver_disagreement' for x in p['unresolved_dependencies']))
    def test_ambiguous_model(self):
        dup=dict(self.head,id='other/'+self.head['name']);self.db.execute('INSERT INTO resource VALUES(?,?)',(dup['id'],json.dumps(dup)))
        with self.assertRaises(adapter.BridgeError):adapter.plan(self.db,[self.head['id']])
    def test_manifest_and_source_unchanged(self):
        p=self.ready();self.assertEqual(p['selected_ids'],[self.head['id']]);self.assertEqual(len(p['outputs']),2)
        for o in p['outputs']:self.assertEqual(hashlib.sha256((self.out/o['output']).read_bytes()).hexdigest(),o['sha256'])
        self.assertEqual((self.cache/self.head['file'][:2]/self.head['file']).read_bytes(),PREFIX+bundle())
        with self.assertRaises(FileExistsError):adapter.prepare(self.db,self.cache,self.out,[self.head['id']])
    def fake_runtime(self):
        # Empty files are markers for is_file only. Never executed; subprocess is mocked.
        studio=self.root/'AssetStudioModCLI.exe';studio.touch();studio.with_name('SCSPModelFbx.exe').touch();return studio
    def test_original_exporter_consumes_manifest(self):
        self.ready();studio=self.fake_runtime()
        def run(args,**kwargs):
            request=json.loads(Path(args[1]).read_text());self.assertEqual(request['name'],'m_head_14');self.assertEqual(len(request['inputs']),2);self.assertTrue(request['prefab_input'].endswith(self.head['file']+'.unity3d'))
            folder=Path(request['output']);folder.mkdir();(folder/'geometry-report.json').write_text(json.dumps(dict(selection='source_prefab_root',meshes=1,animations=0)))
            (folder/'head.fbx').write_bytes(b'Kaydara FBX Binary  \x00\x1a\x00fixture-not-real-fbx');return SimpleNamespace(returncode=0)
        with patch.object(adapter.models,'STUDIO',studio),patch.object(adapter.models.subprocess,'run',side_effect=run):r=adapter.models.export_models(self.out)
        self.assertEqual(len(r['models']),1);self.assertFalse(r['unity_import_verified']);self.assertTrue((self.out/'models/head_14/head.fbx').exists())
    def test_original_exporter_hash_rejection(self):
        p=self.ready();studio=self.fake_runtime();(self.out/p['outputs'][0]['output']).write_bytes(b'tampered')
        with patch.object(adapter.models,'STUDIO',studio),patch.object(adapter.models.subprocess,'run') as run:
            with self.assertRaises(ValueError):adapter.models.export_models(self.out)
            run.assert_not_called()
    def test_missing_native_tools(self):
        self.ready()
        with patch.object(adapter.models,'STUDIO',self.root/'absent.exe'),patch.object(adapter.models.subprocess,'run') as run:
            with self.assertRaises(RuntimeError):adapter.models.export_models(self.out)
            run.assert_not_called()
    def test_no_network_calls(self):
        with patch('urllib.request.urlopen',side_effect=AssertionError('network forbidden')),patch('http.client.HTTPSConnection',side_effect=AssertionError('network forbidden')):self.ready()
    def test_accessory_carrier_in_plan(self):
        mat=entry('shared.mat',4,kind='mat');acce=entry('m_acce_12345_16ev01_00_16.prefab',5,[mat['id']]);hair=entry('m_hair_16_001_12345.prefab',6,[mat['id']]);self.insert([mat,acce,hair]);p=adapter.plan(self.db,[acce['id']]);self.assertEqual(p['carrier_ids'],{acce['id']:hair['id']});self.assertTrue(p['dependency_complete']);self.assertEqual(len(p['entries']),3);self.assertEqual(p['selected_ids'],[acce['id']])
if __name__=='__main__':unittest.main()
