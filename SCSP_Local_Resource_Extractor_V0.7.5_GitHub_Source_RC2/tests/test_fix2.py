"""Fix2: same-owner heads are added only to outfit FBX selections."""
import os, json, tempfile, unittest, sqlite3
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from types import SimpleNamespace
from scsp_lre import model_job
from scsp_lre.integration import references,connect,rows
from scsp_lre.import_cache import cached_import
import test_catalog_db as fixture

class OutfitHeads(unittest.TestCase):
    def setUp(self):
        f=fixture.Tests();f.setUp();self.addCleanup(f.tearDown);self.f=f
        self.heads={};self.dresses={}
        for n,profile in enumerate(f.c['profiles'],1):
            owner=profile['code']
            head=fixture.entry('root',f'm_head_{owner}.prefab',200+n)
            dress=fixture.entry('root',f'm_dress_0000_{owner}test_00.prefab',300+n)
            f.entries.extend([head,dress]);self.heads[owner]=head['id'];self.dresses[owner]=dress['id']
            profile['head_models']=[{k:head[k] for k in ('id','name','file','size','type')}]
            next(r for r in f.w['records'] if r['group']=='dress' and r['character']==owner)['models']=[{k:dress[k] for k in ('id','name','file','size','type')}]
        for owner in ('01','02'):
            f.w['records'].append(fixture.record('hair',99,owner,linked_resources=[]))
        f.w['sets']=[dict(id=sid,character=owner,identity=fixture.idobj('costume_set',sid,owner),dress_id=1,hair_id=99,accessory_ids=[],associations={'dress':fixture.matched('dress',1,owner),'hair':fixture.matched('hair',99,owner),'explicit_accessory_slots':[],'hairstyle_derived_headwear':[]}) for owner,sid in [('01',1),('01',2),('02',1)]]
        f.write();p,_=cached_import(f.ip,f.master,f.p/'cache');self.db=connect(p);self.addCleanup(self.db.close)
        self.items=[dict(kind='set',record=r,title=f"{r['character']}-{r['id']}") for r,_ in rows(self.db,'sets')]
        self.one=next(i for i in self.items if i['record']['character']=='01');self.other=next(i for i in self.items if i['record']['character']=='02')
    def test_default_same_owner_head(self):
        self.assertEqual(model_job.selection(self.db,[self.one]),([self.dresses['01'],self.heads['01']],[],[]))
    def test_disabled_identical_to_original_selection_and_raw_unchanged(self):
        self.assertEqual(model_job.selection(self.db,[self.one],include_set_head=False),([self.dresses['01']],[],[]))
        self.assertEqual(references(self.db,'set',self.one['record']),([self.dresses['01']],[]))
    def test_batch_same_owner_deduplicates_and_distinct_owners_resolved(self):
        ids,notes,skipped=model_job.selection(self.db,self.items)
        self.assertCountEqual(ids,[*self.dresses.values(),*self.heads.values()]);self.assertFalse(notes or skipped)
    def test_non_set_unchanged_and_explicit_head_still_exported_when_disabled(self):
        dress={'kind':'wardrobe','record':{'character':'02','id':1,'group':'dress'},'title':'Dress 02'}
        head={'kind':'character','record':{'character':'02'},'title':'Head 02'}
        for enabled in (True,False):self.assertEqual(model_job.selection(self.db,[dress,head],include_set_head=enabled),([self.dresses['02'],self.heads['02']],[],[]))
        ids,_,_=model_job.selection(self.db,[self.other,head]);self.assertEqual(ids,[self.dresses['02'],self.heads['02']])
    def writable_copy(self):
        db=sqlite3.connect(':memory:');self.db.backup(db);self.addCleanup(db.close);self.db=db
    def test_missing_head_is_reported_not_replaced(self):
        self.writable_copy();self.db.execute("DELETE FROM asset_ref WHERE owner='01' AND role='head_models'")
        ids,notes,skipped=model_job.selection(self.db,[self.one]);self.assertEqual(ids,[self.dresses['01']]);self.assertFalse(skipped);self.assertEqual(notes[0]['status'],'missing_set_head')
        self.assertEqual(model_job.selection(self.db,[self.one],include_set_head=False),([self.dresses['01']],[],[]))
    def test_invalid_head_candidate_not_exported(self):
        self.writable_copy();self.db.execute("UPDATE asset_ref SET resource_id=? WHERE owner='01' AND role='head_models'",(self.dresses['02'],))
        ids,notes,_=model_job.selection(self.db,[self.one]);self.assertEqual(ids,[self.dresses['01']]);self.assertEqual([n['status'] for n in notes],['invalid_head_candidate','missing_set_head'])
    def test_report_contains_option_and_planned_ids(self):
        cache=self.f.p/'D';cache.mkdir()
        for enabled in (True,False):
            job=self.f.p/f'job-{enabled}'
            with patch.object(model_job,'check_runtime',side_effect=RuntimeError('no native')):
                report=model_job.run_job(self.db,cache,job,[self.one],include_set_head=enabled)
            self.assertEqual(report['include_set_head'],enabled);self.assertEqual(report['selected_ids'],[self.dresses['01']]+([self.heads['01']] if enabled else []));self.assertEqual(json.loads((job/'fbx-job-report.json').read_text())['selected_ids'],report['selected_ids'])

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class Gui(unittest.TestCase):
    def test_visible_only_in_outfit_and_default_checked(self):
        from scsp_lre.ui import App
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            a=App();a.geometry('1450x920');a.update()
            try:
                self.assertTrue(a.include_set_head_var.get());self.assertFalse(a.include_set_head_check.winfo_ismapped())
                a._set_category('sets');a.update();self.assertTrue(a.include_set_head_check.winfo_ismapped());self.assertEqual(a.include_set_head_check.cget('text'),'套装导出时包含 Head')
                children=a.right.pack_slaves();self.assertEqual(children.index(a.include_set_head_check),children.index(a.fbx_current_btn)-1);self.assertEqual(children.index(a.include_set_head_check),children.index(a.detail_export_btn)+1)
                a.include_set_head_check.invoke();self.assertFalse(a.include_set_head_var.get());a._set_category('dress');a.update();self.assertFalse(a.include_set_head_check.winfo_ismapped());a._set_category('sets');a.update();self.assertFalse(a.include_set_head_var.get());self.assertTrue(a.include_set_head_check.winfo_ismapped())
            finally:a._on_close()
    def test_both_buttons_pass_same_option_and_snapshot_to_worker(self):
        from scsp_lre.ui import App
        from scsp_lre import ui
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            a=App();a.update()
            try:
                root=Path(tmp);a.cache.root=root;a.db_path=root/'db';a.index_path=root/'index';a.output_root=root/'out';a.current_item={'kind':'set','record':{'character':'01','id':1},'title':'set1'};a.selected={'1':a.current_item,'2':{'kind':'set','record':{'character':'02','id':2},'title':'set2'}}
                for button,enabled,expected in [(a.fbx_current_btn,True,[a.current_item]),(a.fbx_selected_btn,False,list(a.selected.values()))]:
                    a.exporting=False;a.include_set_head_var.set(enabled)
                    with patch.object(ui.threading,'Thread') as thread,patch.object(ui,'separate'),patch.object(ui,'connect',return_value=SimpleNamespace(close=lambda:None)),patch.object(model_job,'run_job',return_value={'status':'PASS','fbx_count':1}) as run:
                        button.invoke();a.include_set_head_var.set(not enabled);thread.call_args.kwargs['target']()
                        if button is a.fbx_current_btn:
                            self.assertEqual(run.call_count,1);self.assertEqual(run.call_args.args[3],expected)
                        else:
                            self.assertEqual(run.call_count,2)
                            self.assertEqual([call.args[3] for call in run.call_args_list],[[expected[0]],[expected[1]]])
                        self.assertTrue(all(call.kwargs['include_set_head'] is enabled for call in run.call_args_list))
            finally:a.exporting=False;a._on_close()
