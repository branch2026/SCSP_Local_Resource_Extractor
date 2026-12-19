"""Offline song orchestration. Upstream selectors and validated single-resource converters stay unchanged."""
from pathlib import Path
from datetime import datetime
import json
import re
from . import semantic, motion_job, root_motion, song_mmd_layout
from .integration import payload, metadata
from .cache_engine import checked, separate, closure, export_job, write_new


def song_record(db, code):
    if not isinstance(code,str) or not re.fullmatch(r'\d{3}_[a-z0-9]+',code):
        raise ValueError('无效歌曲代码')
    row=db.execute('SELECT payload FROM song_family WHERE code=?',(code,)).fetchone()
    if not row:raise ValueError('当前目录中不存在歌曲文件族：'+code)
    return json.loads(row[0])


def selection(db,items):
    codes=[]
    for item in items:
        if item.get('kind')!='song':raise ValueError('请选择歌曲动作卡片，不允许混合其他资源。')
        code=item.get('record',{}).get('code');song_record(db,code);codes.append(code)
    if not codes:raise ValueError('请先选择歌曲动作。')
    return list(dict.fromkeys(codes))


def family_entries(db,code):
    stem=code.split('_',1)[1]
    prefixes=(code+'_',code+'.',stem+'_')
    # Support catalog names containing paths; narrow first, then exact basename rules.
    values=(*prefixes,stem+'.playable')
    candidates=[json.loads(p) for p, in db.execute('SELECT payload FROM resource WHERE '+
        ' OR '.join('instr(lower(name),?)>0' for _ in values),values)]
    return semantic.FamilyIndex(candidates).family(code)


def plan(db,code,*,slots=None,expression=True,camera=True,timeline=True,mouth_ids=None,merge_roots=True):
    song=song_record(db,code)
    if any(type(v) is not bool for v in (expression,camera,timeline,merge_roots)):
        raise ValueError('无效歌曲导出选项')
    if slots is not None and (not isinstance(slots,(list,tuple)) or any(type(s) is not int for s in slots)):
        raise ValueError('无效站位')
    if slots==[] and song['mode']!='single':raise ValueError('至少选择一个站位')
    chosen=family_entries(db,code)
    selected,detail=semantic.upstream.select_song(chosen,code,slots or ())
    options=dict(expression=expression,camera=camera,timeline=timeline)
    if mouth_ids is not None:options['mouth_ids']=mouth_ids
    selected,detail=semantic.select_companions(selected,detail,options)
    ids=[e['id'] for e in selected];entries,issues=closure(db,ids)
    if not any(role=='body' for role in detail['roles'].values()):raise ValueError('没有选中的身体动作')
    m=metadata(db)
    return dict(code=code,title=song.get('title',''),formation=song.get('formation',{}),selected_ids=ids,
        entries=entries,song_selection=detail,merge_roots=merge_roots,dependency_complete=not issues,
        unresolved_dependencies=issues,source_kind='local_cache',game_version=m.get('game_version'),
        resource_version=m.get('resource_version'),index_sha256=m.get('index_sha256'),convert_generic_humanoid=False)


def new_job_path(dest):
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');p=Path(dest)/('song-job-'+stamp);i=2
    while p.exists():p=Path(dest)/f'song-job-{stamp}_{i:02d}';i+=1
    return p


def _json(path,data):write_new(path,json.dumps(data,ensure_ascii=False,indent=2).encode('utf-8'))


def run_job(db,cache,job,code,progress=lambda _:None,**options):
    cache,job=checked(cache),checked(job);separate(cache,job)
    for _,_,filename in db.execute('PRAGMA database_list'):
        if filename:separate(filename,job)
    job.mkdir(parents=True,exist_ok=False);task=job/'song-task'
    report=dict(status='FAIL',code=code,source='local_cache',song_task='song-task',children=[],warnings=[],
        clip_count=0,merged_clip_count=0,mouth_count=0,companions=[],unity_import_verified=False,model_playback_verified=False,
        automatic_slot_assignment=False,convert_generic_humanoid=False)
    try:
        p=plan(db,code,**options);detail=p['song_selection'];roles=detail['roles']
        report.update(title=p['title'],song_selection=detail,formation=p['formation'],merge_roots=p['merge_roots'])
        progress('正在提取歌曲原始资源及递归依赖……')
        local=export_job(db,cache,task,p['selected_ids']);rows={r['id']:r for r in local['resources']}
        # A manifest represents the actual extracted bytes, including failures; never pass the whole song to upstream conversion.
        outputs=[];valid=set()
        for e in p['entries']:
            r=rows.get(e['id'])
            if not r:continue
            path=checked(task/r['decoded'])
            if not path.is_relative_to(task) or root_motion.digest(path)!=r['decoded_sha256']:
                report['warnings'].append('歌曲原始资源哈希/路径不符：'+e['id']);continue
            valid.add(e['id']);outputs.append(dict(id=e['id'],file=e['file'],output=Path(r['decoded']).as_posix(),sha256=r['decoded_sha256']))
        p.update(outputs=outputs,local_export_status=local['status'],local_failures=local['failures'])
        _json(task/'manifest.json',p)
        report.update(local_export_status=local['status'],local_failures=local['failures'],unresolved_dependencies=p['unresolved_dependencies'])
        report['warnings'].extend(detail['missing_companions'])
        # Named copies make original companions easy to use while retaining the content-addressed extraction.
        # A UnityFS carrier named .fbx/.playable is not a converted FBX or Unity Timeline asset.
        for rid,role in roles.items():
            if role not in ('expression','camera','camera_animation','unit','sequence','timeline'):continue
            if rid not in valid:continue
            e=payload(db,rid);row=rows[rid]
            try:
                name=e['name'].replace('\\','/').rsplit('/',1)[-1]
                if not re.fullmatch(r'[A-Za-z0-9_.-]+',name) or name in ('.','..'):raise ValueError('不安全的配套文件名')
                src=checked(task/row['decoded']);data=src.read_bytes()
                if e['resource_type']==1:name+='.unity3d';kind='decoded_unity_bundle_not_converted'
                elif e['type']=='json':json.loads(data.decode('utf-8-sig'));kind='original_decoded_json'
                else:kind='original_decoded_resource'
                target=checked(task/'companions'/role/name)
                if not target.is_relative_to(task):raise ValueError('配套资源路径越界')
                target.parent.mkdir(parents=True,exist_ok=True);write_new(target,data)
                digest=root_motion.digest(target)
                if digest!=row['decoded_sha256']:raise ValueError('配套资源复制哈希不符')
                report['companions'].append(dict(resource_id=rid,role=role,file=target.relative_to(job).as_posix(),kind=kind,sha256=digest))
            except Exception as exc:report['warnings'].append(f'配套资源 {rid}：{type(exc).__name__}: {exc}')
        roots={rid for rid,role in roles.items() if role=='root'};used_roots=set()
        pairs=root_motion.catalog_pairs(db) if p['merge_roots'] and roots else None
        for rid,role in roles.items():
            if role not in ('body','mouth_samples'):continue
            entry=payload(db,rid);sub=task/'conversions'/f'{len(report["children"])+1:03d}-{role}'
            child=dict(resource_id=rid,name=entry['name'],role=role,path=sub.relative_to(job).as_posix(),status='FAIL',clip_count=0,merged_clip_count=0,mouth_count=0)
            try:
                entries,issues=closure(db,[rid]);required={e['id'] for e in entries}
                if issues or not required<=valid:raise ValueError('所选资源或递归依赖未通过歌曲原始提取校验')
                merge=False
                if role=='body' and p['merge_roots'] and roots:
                    a=root_motion.association(db,rid,pairs);child['root_association']=a
                    if a['status']=='candidate' and a['root_id'] in roots:
                        root_entries,ri=closure(db,[a['root_id']]);merge=not ri and {e['id'] for e in root_entries}<=valid
                    if not merge and a.get('root_ids'):
                        report['warnings'].append('未合并非唯一、未选中或缺失的根位移：'+entry['name'])
                progress('正在转换：'+entry['name'])
                r=motion_job.run_job(db,cache,sub,rid,progress,merge_roots=merge)
                # Check fresh child input identity against the song snapshot, not a guessed file name.
                manifest=sub/'motion-task/export-manifest.json'
                if manifest.is_file():
                    cm=json.loads(manifest.read_text('utf-8'))
                    if {x['id'] for x in cm['resources']}!=required or any(any(x[k]!=rows[x['id']][k] for k in ('decoded_sha256','raw_sha256')) for x in cm['resources']):
                        raise ValueError('子任务输入与歌曲快照不一致，保留结果供排查')
                elif r.get('status') in ('PASS','PARTIAL'):raise ValueError('缺少子任务输入清单')
                merged=r.get('root_merge',{})
                if merge and merged.get('status')=='merged':
                    root_id=a['root_id']
                    if merged.get('root_decoded_sha256')!=rows[root_id]['decoded_sha256'] or any(x.get('root_resource')!=root_id for x in merged.get('merged_clips',[])):
                        raise ValueError('根合并输入与歌曲快照不一致')
                    used_roots.add(root_id)
                child.update({k:r.get(k,0) for k in ('clip_count','merged_clip_count','mouth_count')},status=r.get('status','FAIL'),error=r.get('error'),root_merge=merged,
                    report=(sub/'motion-job-report.json').relative_to(job).as_posix())
                # Automatic native mouth candidates are not guaranteed to be vowel data; all failures remain explicit.
            except Exception as exc:child['error']=f'{type(exc).__name__}: {exc}'
            report['children'].append(child)
        if p['merge_roots'] and roots-used_roots:report['warnings'].append('未合并的已选根资源：'+', '.join(sorted(roots-used_roots)))
        for key in ('clip_count','merged_clip_count','mouth_count'):
            report[key]=sum(int(c.get(key) or 0) for c in report['children'] if c['status'] in ('PASS','PARTIAL'))
        core=any(c['role']=='body' and c['status'] in ('PASS','PARTIAL') and c.get('clip_count',0)>0 for c in report['children'])
        if core:
            report['status']='PASS' if local['status']=='PASS' and not report['warnings'] and all(c['status']=='PASS' for c in report['children']) else 'PARTIAL'
        else:report['error']='没有经过校验的核心身体动作输出。'
        # The consumer selects the outer song-job directory, not the work directory.
        if core:
            try:song_mmd_layout.publish(job,report)
            except Exception as exc:
                report['status']='FAIL';report['error']='正式成果整理失败：'+type(exc).__name__+': '+str(exc)
    except Exception as exc:report['error']=f'{type(exc).__name__}: {exc}'
    _json(job/'song-job-report.json',report)
    return report


def run_batch(db,cache,dest,requests,progress=lambda _:None):
    results=[]
    for code,options in requests:
        job=new_job_path(dest)
        try:r=run_job(db,cache,job,code,progress,**options)
        except Exception as exc:r=dict(status='FAIL',error=str(exc))
        results.append(dict(r,title=r.get('title') or code,path=str(job)))
    return results
