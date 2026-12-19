"""Regression for per-component model roots; no native executable is invoked."""
import json,sqlite3,unittest
from unittest.mock import patch
from scsp_lre import model_job
from scsp_lre.integration import references
import test_fix2 as fixture

class Variants(fixture.OutfitHeads):
    # Use the same real catalog builder/strict fixture as Fix2, without inheriting tests.
    def setUp(self):
        super().setUp();self.writable_copy()
        self.base=self.add('m_hair_01_011_00000.prefab','hair','99',1)
        self.alt=self.add('m_hair_01_011_42168.prefab','hair','99',0)
        self.alt2=self.add('m_hair_01_011_42170.prefab','hair','99',2)
    def add(self,name,grp,ident,pos,owner='01',role='models',status='index_candidate'):
        rid='root/'+name;entry=dict(id=rid,name=name,type='prefab')
        self.db.execute('INSERT OR IGNORE INTO resource(id,catalog,name,type,file,size,payload,category) VALUES(?,?,?,?,?,?,?,?)',(rid,'root',name,'prefab','test',1,json.dumps(entry),'test'))
        self.db.execute('INSERT INTO asset_ref VALUES(?,?,?,?,?,?,?,?)',(grp,str(ident),owner,role,pos,rid,status,'{}'));return rid
    def test_default_even_when_not_first(self):
        ids,notes,skipped=model_job.selection(self.db,[self.one]);self.assertEqual(ids,[self.dresses['01'],self.base,self.heads['01']]);self.assertFalse(notes or skipped)
    def test_raw_references_unchanged(self):
        ids,_=references(self.db,'set',self.one['record']);self.assertEqual(set(ids),{self.dresses['01'],self.alt,self.base,self.alt2})
    def test_no_base_uses_first_source_order(self):
        self.db.execute('DELETE FROM asset_ref WHERE resource_id=?',(self.base,));ids,_,_=model_job.selection(self.db,[self.one]);self.assertIn(self.alt,ids);self.assertNotIn(self.alt2,ids)
    def test_exact_resource_variant_still_exportable(self):
        item=dict(kind='resource',record={'id':self.alt2},title='exact variant');self.assertEqual(model_job.selection(self.db,[item]),([self.alt2],[],[]))
    def test_individual_hair_and_batch(self):
        hair=dict(kind='wardrobe',record={'group':'hair','id':99,'character':'01'},title='hair');self.assertEqual(model_job.selection(self.db,[hair]),([self.base],[],[]));ids,_,_=model_job.selection(self.db,[self.one,hair,self.other]);self.assertEqual(ids.count(self.base),1);self.assertNotIn(self.alt,ids);self.assertIn(self.heads['02'],ids)
    def test_role_aliases_do_not_add_models(self):
        self.add('m_hair_01_011_42168.prefab','hair','99',0,role='preferred_models');self.add('m_hair_01_011_42170.prefab','hair','99',0,role='hair_candidates');self.assertEqual(model_job.selection(self.db,[self.one])[0],[self.dresses['01'],self.base,self.heads['01']])
    def test_fallback_to_hair_candidates(self):
        self.db.execute("UPDATE asset_ref SET role='hair_candidates' WHERE grp='hair' AND owner='01' AND role='models'");self.assertEqual(model_job.selection(self.db,[self.one])[0],[self.dresses['01'],self.base,self.heads['01']])
    def test_distinct_components_not_collapsed(self):
        a=self.add('m_acce_00100_nonedr_00_01.prefab','accessory','100',0);b=self.add('m_acce_00200_nonedr_00_01.prefab','accessory','200',0)
        for pos,ident in enumerate(('100','200')):self.db.execute('INSERT INTO outfit_link VALUES(?,?,?,?,?,?,?,?,?)',(str(self.one['record']['id']),'01','explicit_accessory',pos,'accessory',ident,ident,'matched_same_character','{}'))
        ids,_,_=model_job.selection(self.db,[self.one],include_set_head=False);self.assertCountEqual(ids,[self.dresses['01'],self.base,a,b])
    def test_dress_and_accessory_first_candidate(self):
        d=self.add('m_dress_1111_01test_00.prefab','dress','1',1);a=self.add('m_acce_00001_nonedr_00_01.prefab','accessory','5',1);b=self.add('m_acce_00002_nonedr_00_01.prefab','accessory','5',0)
        items=[dict(kind='wardrobe',record={'group':g,'id':i,'character':'01'},title=g) for g,i in [('dress',1),('accessory',5)]];self.assertEqual(model_job.selection(self.db,items)[0],[self.dresses['01'],b])
    def test_variant_report_and_head_toggle(self):
        cache=self.f.p/'D';cache.mkdir();job=self.f.p/'variant-report'
        with patch.object(model_job,'check_runtime',side_effect=RuntimeError('no native')):r=model_job.run_job(self.db,cache,job,[self.one],include_set_head=False)
        self.assertEqual(r['selected_ids'],[self.dresses['01'],self.base]);decision=next(d for d in r['model_variant_selection'] if d['identity'][0]=='hair');self.assertEqual(decision['candidate_ids'],[self.alt,self.base,self.alt2]);self.assertEqual(decision['selected_id'],self.base);self.assertFalse(decision['official_default']);self.assertEqual(json.loads((job/'fbx-job-report.json').read_text())['model_variant_selection'],r['model_variant_selection'])

# Inherit only fixture methods, not the original Fix2 assertions (already tested).
for _name in tuple(vars(fixture.OutfitHeads)):
    if _name.startswith('test_'):setattr(Variants,_name,None)
