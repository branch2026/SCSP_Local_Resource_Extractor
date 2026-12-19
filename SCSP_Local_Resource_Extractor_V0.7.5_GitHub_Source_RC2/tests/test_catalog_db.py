import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"source"))
import copy, hashlib, json, sqlite3, tempfile, unittest
from contextlib import closing
from pathlib import Path
from scsp_lre.catalog_db import build, file_key, Catalog, ContractError

V='20006600@cvylmmLAvxVozqD8Vb6jQWo='
SCHEMA={'version':1,'identity_scope':'top-level resource_version','record_key':['group','id','character'],'explicit_slot_source':'CostumeSets.MstAccessoryIdList','derived_headwear_source':'Hairstyles.HairAccessoryResourceIdListForClient','hair_candidate_scope':'same_version_catalog'}
def entry(cat,name,seed,refs=(),addresses=()):
    e=dict(id=cat+'/'+name,catalog=cat,name=name,type='prefab',size=100+seed,checksum=seed,label_crc=seed+1,dependencies=list(refs),content_addresses=list(addresses));e['file']=file_key(e);return e

def idobj(g,i,c):return dict(group=g,id=str(i),character=c)
def record(g,i,c,**kw):return dict(group=g,id=i,character=c,identity=idobj(g,i,c),**kw)
def matched(g,i,c):return dict(status='matched_same_character',identity=idobj(g,i,c))

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name);self.db=self.p/'test.sqlite';self.ip=self.p/'index.json';self.master=self.p/'master';self.master.mkdir()
        self.e=entry('a','dir/hair.prefab',1,('x.prefab','b/x.prefab','address','unique.prefab','ambiguous.prefab','not-found'));self.entries=[self.e,entry('a','x.prefab',2),entry('b','x.prefab',3),entry('b','addr.prefab',4,addresses=['address']),entry('b','folder/unique.prefab',5),entry('b','one/ambiguous.prefab',6),entry('c','two/ambiguous.prefab',7)]
        scope=dict(game_version='2.20.0',resource_version=V,schema=1,schemaVersion='v030-1');self.i={**scope,'entries':self.entries};self.c={**scope,'characters':{'01':'A','02':'B'},'profiles':[{'code':'01','name':'A','id':1,'head_models':[]},{'code':'02','name':'B','id':2,'head_models':[]}]}
        model={k:self.e[k] for k in ('id','name','file','size','type')};self.w={**scope,'association_schema':SCHEMA,'records':[record('dress',1,'01'),record('dress',1,'02'),record('hair',1,'01',linked_resources=[0,12800,12800],hair_models={'official_default':None,'candidates':[model]}),record('accessory',5,'01',semantic_class='contact_lens_item',models=[]),record('accessory',6,'02'),record('accessory','headwear-01-12800','01',derived_from='hairstyle_headwear',resource=12800,source_hair_ids=[1])], 'sets':[dict(id=1,character='01',identity=idobj('costume_set',1,'01'),dress_id=1,hair_id=1,accessory_ids=[0,5,5,6,7],associations={'dress':matched('dress',1,'01'),'hair':matched('hair',1,'01'),'explicit_accessory_slots':[dict(slot_index=n,id=i,**s) for n,(i,s) in enumerate([(0,{'status':'empty'}),(5,matched('accessory',5,'01')),(5,matched('accessory',5,'01')),(6,{'status':'owner_mismatch','candidate_characters':['02']}),(7,{'status':'missing_record'})])],'hairstyle_derived_headwear':[dict(resource_id=12800,**matched('accessory','headwear-01-12800','01'))]})]}
        self.m=dict(schemaVersion='v030-1',gameVersion='2.20.0',resourceVersion=V,schema_compatibility={'result':'PASS'},wardrobe_association_schema=SCHEMA)
    def tearDown(self):self.tmp.cleanup()
    def write(self):
        self.ip.write_text(json.dumps(self.i),encoding='utf-8');self.m['index_sha256']=hashlib.sha256(self.ip.read_bytes()).hexdigest()
        for name,obj in [('character-data',self.c),('wardrobe-data',self.w),('export-manifest',self.m)]: (self.master/(name+'.json')).write_text(json.dumps(obj),encoding='utf-8')
    def run_build(self):self.write();return build(self.ip,self.master,self.db)
    def test_normal(self):
        r=self.run_build();self.assertEqual(r['outfit_links'],{'matched_same_character':5,'empty':1,'owner_mismatch':1,'missing_record':1});self.assertEqual(r['dependencies'],{'same_catalog':1,'exact_id':1,'unique_name_or_address':1,'basename_candidate':1,'ambiguous_basename_candidate':1,'not_found':1})
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute("select count(*) from wardrobe where grp='dress' and id='1'").fetchone()[0],2)
            self.assertEqual(c.execute("select count(*) from outfit_link where role='explicit_accessory' and target_id='5'").fetchone()[0],2)
            self.assertEqual(c.execute("select semantic_class from wardrobe where id='5'").fetchone()[0],'contact_lens_item')
            self.assertEqual(c.execute('pragma integrity_check').fetchone()[0],'ok')
    def test_full_version_mismatch(self):
        self.w['resource_version']='20006600@different';self.assertRaises(ContractError,self.run_build)
    def test_game_version_mismatch(self):
        self.c['game_version']='2.19.0';self.assertRaises(ContractError,self.run_build)
    def test_manifest_hash_mismatch(self):
        self.write();self.ip.write_bytes(self.ip.read_bytes()+b' ');self.assertRaisesRegex(ContractError,'SHA-256',build,self.ip,self.master,self.db)
    def test_missing_manifest(self):
        self.write();(self.master/'export-manifest.json').unlink();self.assertRaises(FileNotFoundError,build,self.ip,self.master,self.db)
    def test_wrong_schema(self):
        self.w['schemaVersion']='unknown';self.assertRaises(ContractError,self.run_build)
    def test_duplicate_resource(self):
        self.entries.append(self.e);self.assertRaises(ContractError,self.run_build)
    def test_wrong_file_key(self):
        self.e['file']='A'*26;self.assertRaises(ContractError,self.run_build)
    def test_duplicate_identity(self):
        self.w['records'].append(self.w['records'][0]);self.assertRaises(ContractError,self.run_build)
    def test_cross_character_link(self):
        self.w['sets'][0]['associations']['dress']=matched('dress',1,'02');self.assertRaises(ContractError,self.run_build)
    def test_headwear_provenance(self):
        self.w['records'][-1]['source_hair_ids']=[];self.assertRaises(ContractError,self.run_build)
    def test_asset_metadata_conflict(self):
        self.w['records'][2]['hair_models']['candidates'][0]['size']+=1;self.assertRaises(ContractError,self.run_build)
    def test_official_default_claim(self):
        self.w['records'][2]['hair_models']['official_default']='fake';self.assertRaises(ContractError,self.run_build)
    def test_atomic_preservation(self):
        self.run_build();old=self.db.read_bytes();self.w['sets'][0]['associations']['dress']=matched('dress',1,'02');self.assertRaises(ContractError,self.run_build);self.assertEqual(old,self.db.read_bytes());self.assertFalse(list(self.p.glob('.catalog-*')))
    def test_no_overwrite_source(self):
        self.write();old=self.ip.read_bytes();self.assertRaises(ContractError,build,self.ip,self.master,self.ip);self.assertEqual(old,self.ip.read_bytes())
    def test_ambiguous_exact_not_fallback(self):
        c=Catalog({'schema':1,'entries':[entry('a','same',1),entry('b','same',2),entry('c','other',3,addresses=['same'])]});self.assertEqual(c.resolve('same',{'catalog':'z'})[1],'ambiguous_unique_name_or_address')

if __name__=='__main__':unittest.main(verbosity=2)
