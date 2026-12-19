"""Offline FBX job coordinator; original Downloader exporter unchanged."""
import json,sys
from pathlib import Path
from . import model_adapter as bridge
from .integration import references,payload,wardrobe_components
from .cache_engine import separate,write_new


# Port of Downloader v0.1.8 source/web/wardrobe.js chooseModel():
# models.find(m => m.name.endsWith('_00000.prefab')) || models[0].
# The source list order is retained; this is a UI default, not an official default.
_MODEL_ROLES=('models','preferred_models','alternative_models','hair_candidates','appearance_prefabs')


def component_candidates(db,key):
    """Keep upstream candidate order and Fix3 fallback precedence."""
    issues=[];by_role={role:[] for role in _MODEL_ROLES}
    for rid,status,role in db.execute('SELECT resource_id,status,role FROM asset_ref WHERE grp=? AND id=? AND owner=? ORDER BY role,position',key):
        if not rid or status!='index_candidate':
            issues.append(dict(status=status,identity=key,role=role));continue
        if role in by_role:
            e=payload(db,rid)
            if e and bridge.models.is_model(e):by_role[role].append(e)
    candidates=by_role['models'] or [e for role in _MODEL_ROLES[1:] for e in by_role[role]]
    return list({e['id']:e for e in candidates}.values()),issues


def component_models(db,kind,r,decisions=None,variant=None):
    """One root per validated identity; optional explicit variant for a single component."""
    keys,issues=wardrobe_components(db,kind,r);roots=[]
    if variant is not None and (kind!='wardrobe' or len(keys)!=1):raise ValueError('手动变体只能用于单个装扮部件')
    for key in keys:
        candidates,notes=component_candidates(db,key);issues.extend(notes)
        if variant is not None:
            chosen=next((e for e in candidates if e['id']==variant),None)
            if not chosen:raise ValueError('模型变体不属于当前装扮：'+str(variant))
        elif candidates:chosen=next((e for e in candidates if e['name'].endswith('_00000.prefab')),candidates[0])
        else:continue
        roots.append(chosen['id'])
        if decisions is not None:
            decisions.append(dict(identity=list(key),selected_id=chosen['id'],candidate_ids=[e['id'] for e in candidates],rule='manual_variant' if variant is not None else 'suffix_00000' if chosen['name'].endswith('_00000.prefab') else 'first_model',official_default=False))
    return roots,issues


def selection(db,items,*,include_set_head=True,decisions=None):
    ids=[];notes=[];skipped=[]
    for it in items:
        r=it['record'];kind=it['kind']
        if kind=='song':skipped.append(it['title']);continue
        if kind=='character':
            rs=db.execute("SELECT resource_id,status FROM asset_ref WHERE owner=? AND role='head_models'",(r['character'],)).fetchall()
            refs=[rid for rid,status in rs if rid and status=='index_candidate'];issues=[dict(status=status,role='head_models') for rid,status in rs if status!='index_candidate']
        elif kind in ('set','wardrobe'):
            refs,issues=component_models(db,kind,r,decisions,it.get('model_variant'))
        else:refs,issues=references(db,kind,r)
        roots=[rid for rid in refs if (e:=payload(db,rid)) and bridge.models.is_model(e)]
        if not roots:skipped.append(it['title'])
        if kind=='set' and include_set_head:
            # Reuse the same owner-scoped, validated head association as character export.
            # Do not guess a head from filenames or change the official outfit links.
            owner=r['character'];head_ids=[]
            for rid,status in db.execute("SELECT resource_id,status FROM asset_ref WHERE owner=? AND grp='head' AND role='head_models' ORDER BY id,position",(owner,)):
                if rid and status=='index_candidate':
                    e=payload(db,rid)
                    if e and bridge.models.is_model(e) and e['name'].rsplit('/',1)[-1].lower().startswith('m_head_'):
                        head_ids.append(rid);continue
                    status='invalid_head_candidate'
                issues.append(dict(status=status,role='head_models',character=owner,resource_id=rid))
            if not head_ids:issues.append(dict(status='missing_set_head',role='head_models',character=owner))
            roots.extend(head_ids)
        ids.extend(roots)
        notes.extend(dict(item=it['title'],**issue) for issue in issues)
    return list(dict.fromkeys(ids)),notes,skipped


def check_runtime():
    if sys.platform!='win32':raise RuntimeError('FBX 导出器仅支持 Windows x64；当前环境不能运行原生工具。')
    if sys.maxsize<=2**32:raise RuntimeError('需要 64 位 Python 和 Windows。')
    tool=bridge.models.STUDIO
    required=[tool,tool.with_name('SCSPModelFbx.exe'),tool.with_name('AssetStudio.dll'),tool.parent/'runtimes/win-x64/native/AssetStudioFBXNative.dll',tool.parent/'runtimes/win-x64/native/Texture2DDecoderNative.dll']
    missing=[x.name for x in required if not x.is_file()]
    if missing:raise RuntimeError('模型导出运行组件缺失：'+', '.join(missing))
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full',0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as key:
            release=winreg.QueryValueEx(key,'Release')[0]
    except OSError:release=0
    if release<461808:raise RuntimeError('缺少 .NET Framework 4.7.2 或更新版本（不是 .NET Desktop Runtime 9.0）。')


def run_job(db,cache,job,items,progress=lambda _:None,*,include_set_head=True):
    cache,job=Path(cache),Path(job);separate(cache,job)
    for _,_,filename in db.execute('PRAGMA database_list'):
        if filename:separate(filename,job)
    job.mkdir(parents=True,exist_ok=False)
    report={'status':'FAIL','fbx_count':0,'source':'local_cache','include_set_head':bool(include_set_head),'native_export_verified':False,'complete_character_assembled':False,'blender_import_verified':False}
    try:
        decisions=[]
        ids,notes,skipped=selection(db,items,include_set_head=include_set_head,decisions=decisions);report.update(selected_ids=ids,association_notes=notes,skipped_items=skipped,model_variant_selection=decisions)
        if not ids:raise bridge.BridgeError('没有可导出的精确人物 Prefab。请选择服装、发型、饰品、套装或人物头部模型。')
        check_runtime();progress('正在解析人物模型依赖及补充网格……')
        task=job/'model-task';p=bridge.prepare(db,cache,task,ids)
        report['local_export_status']=p['local_export_status'];report['planned_resources']=len(p['entries']);report['model_task']='model-task'
        progress('正在调用 L 模型导出器……')
        result=bridge.models.export_models(task,progress)
        report['exporter_report']=result
        if {m['resource'] for m in result['models']}!=set(ids):raise RuntimeError('模型导出报告未覆盖所有选择项')
        files=[f for m in result['models'] for f in m.get('fbxs',[])]
        for rel in files:
            path=bridge.upstream.safe_output(task,rel)
            with path.open('rb') as stream:
                if stream.read(23)!=b'Kaydara FBX Binary  \x00\x1a\x00':raise RuntimeError('FBX 文件头校验失败：'+rel)
            if path.stat().st_size<=27:raise RuntimeError('FBX 文件不完整：'+rel)
        report['fbx_count']=len(files);report['texture_only_count']=sum(m.get('asset_kind')=='texture' for m in result['models']);report['carrier_reused_count']=sum(bool(m.get('geometry',{}).get('carrier_reused')) for m in result['models'])
        report['status']='PASS' if files and not skipped and not notes and p['local_export_status']=='PASS' and not report['texture_only_count'] else 'PARTIAL' if files or report['texture_only_count'] else 'FAIL'
        report['native_export_verified']=bool(files)
        if not files:report['message']='没有独立 FBX 输出；请检查纯贴图或共用发型结果。'
    except Exception as e:report['error']=f'{type(e).__name__}: {e}'
    write_new(job/'fbx-job-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    return report
