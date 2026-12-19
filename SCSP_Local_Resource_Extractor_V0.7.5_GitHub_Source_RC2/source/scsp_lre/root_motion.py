"""Local root-motion association/validation; upstream merge_clip is unchanged.

Only unambiguous one-body/one-root naming candidates are attempted. A name
match is not proof of a runtime association. Keep original clip and raw inputs.
"""
from collections import defaultdict
from pathlib import Path
import hashlib
import json
import re
from .cache_engine import checked, closure, export_job, unity_header, write_new
from .integration import payload
from . import model_adapter as bridge
from scsp_root_merge import clip_identity, merge_clip

REFERENCE = dict(model_id='chiyoko-preview-v1', humanScale=0.900912880897522,
                 source='SCSP-Resource-Downloader v0.1.8 Windows release / tools/PoseWorker/model.json',
                 model_json_sha256='b5804db39c62188482e459f00de5c4cac44a4f2959f836380c229167ef55b4ce')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def body_stem(name, typ):
    name=Path(name).name.casefold()
    if typ=='anim' and name.endswith('.anim') and not name.endswith('_root.anim'):
        return name[:-5]
    if typ=='asset' and name.endswith('_body.asset'):
        return name[:-11]
    return None


def catalog_pairs(db):
    """Read existing catalog only. Include all potential competitors, not just selection."""
    bodies=defaultdict(list);roots=[]
    for rid,name,typ in db.execute("SELECT id,name,type FROM resource WHERE type='anim' OR (type='asset' AND (lower(name) LIKE '%_body.asset' OR lower(name) LIKE '%_root.asset'))"):
        stem=body_stem(name,typ)
        if stem is not None:bodies[stem].append(rid)
        elif typ=='asset' and name.casefold().endswith('_root.asset'):
            roots.append((rid,Path(name).name.casefold()[:-11]))
    by_body=defaultdict(list);by_root={}
    for rid,stem in roots:
        candidates=list(bodies.get(stem,[]))
        if re.search(r'_\d+$',stem):candidates+=bodies.get(stem.rsplit('_',1)[0],[])
        candidates=sorted(set(candidates));by_root[rid]=candidates
        for body in candidates:by_body[body].append(rid)
    return {k:sorted(v) for k,v in by_body.items()},by_root


def association(db,rid,pairs=None):
    entry=payload(db,rid)
    if not entry or entry.get('resource_type')!=1 or body_stem(entry['name'],entry['type']) is None:
        return dict(status='not_applicable',reason='不是可合并的身体动作候选',root_ids=[])
    by_body,by_root=pairs if pairs is not None else catalog_pairs(db)
    roots=by_body.get(rid,[])
    evidence=dict(root_ids=roots,body_candidates={r:by_root[r] for r in roots},association_basis='filename_candidate_only',runtime_association_verified=False)
    if not roots:return dict(status='no_root',reason='未找到关联的 _root.asset 命名候选',**evidence)
    if len(roots)!=1 or by_root[roots[0]]!=[rid]:
        return dict(status='ambiguous',reason='身体动作与根位移不是唯一双向候选，未猜配',**evidence)
    return dict(status='candidate',root_id=roots[0],**evidence)


def root_data(path,expected_name):
    """Same MonoBehaviour/rootCurveData approach as upstream; extra identity check."""
    import UnityPy
    data=path.read_bytes();unity_header(data)
    env=UnityPy.load(data)
    trees=[o.read_typetree() for o in env.objects if o.type.name=='MonoBehaviour']
    matches=[t for t in trees if 'rootCurveData' in t]
    if len(matches)!=1:raise ValueError('根数据结构不存在或不唯一')
    tree=matches[0];name=tree.get('m_Name','')
    if name.casefold()!=Path(expected_name).stem.casefold():
        raise ValueError('根资源内部名称与候选文件名不一致，未猜配')
    return tree['rootCurveData'],name


def merge_task(db,cache,task,rid,p,result,progress=lambda _:None):
    """After base export validation. Optional root errors never invalidate base output."""
    report=dict(status='failed',selected_id=rid,reference=REFERENCE,merged_clips=[],
                unity_import_verified=False,model_playback_verified=False)
    try:
        a=association(db,rid);report['association']=a;report['status']=a['status']
        if a['status']!='candidate':
            report['reason']=a['reason'];return report
        root=payload(db,a['root_id']);body=payload(db,rid)
        if root.get('resource_type')!=1:raise ValueError('根资源不是 UnityFS 类型')
        selected_output=next(o['output'] for o in p['outputs'] if o['file']==body['file'])
        sources=[s for s in result['sources'] if s.get('resource')==body['name'] and s.get('bundle')==selected_output]
        if len(sources)!=1:raise ValueError('身体资源包含多个或无内部动作，未猜配')
        s=sources[0];identity=clip_identity(s['name'])
        if sum(clip_identity(x['name'])==identity for x in result['sources'])!=1:
            raise ValueError('内部动作名称不唯一，未猜配')
        clips=[c for c in result['clips'] if clip_identity(c['file'])==identity]
        if len(clips)!=1:raise ValueError('未找到唯一对应的原始动作输出')
        clip=clips[0];original=checked(task/clip['file']);output=checked(task/'animations')
        if not original.is_relative_to(output) or digest(original)!=clip['sha256']:
            raise ValueError('原始动作身份或哈希不一致')
        progress('正在提取关联根位移资源及依赖……')
        inputs=checked(task/'root-motion-input');entries,issues=closure(db,[root['id']]);local=export_job(db,cache,inputs,[root['id']])
        report['root_export_manifest']='root-motion-input/export-manifest.json';report['root_local_status']=local['status']
        rows={r['id']:r for r in local['resources']}
        if local['failures'] or issues or set(rows)!={e['id'] for e in entries} or local['status']!='PASS':
            raise ValueError('根位移或其依赖缺失/校验不通过，详见根资源提取报告')
        row=rows[root['id']];path=checked(inputs/row['decoded'])
        if not path.is_relative_to(inputs) or digest(path)!=row['decoded_sha256']:
            raise ValueError('根位移输入路径或哈希校验失败')
        data,internal=root_data(path,root['name']);report['root_internal_name']=internal;report['root_decoded_sha256']=row['decoded_sha256']
        # Keep upstream naming of a uniquely matched numeric slot.
        stem=body_stem(body['name'],body['type']);root_stem=Path(root['name']).stem.casefold()[:-5]
        slot=root_stem[len(stem):].strip('_');suffix=('_slot'+slot if slot else '')+'_with_root.anim'
        target=checked(output/(original.stem+suffix))
        if target.exists():raise ValueError('不覆盖已存在的合并动作')
        stage=checked(inputs/'merge-work'/target.name)
        if stage.exists():raise ValueError('不覆盖已有工作文件')
        progress('正在合并根位移：'+target.name)
        info=merge_clip(original,stage,data,REFERENCE['humanScale'])
        with stage.open('rb') as f:header=f.read(4096)
        if not header.startswith(b'%YAML') or not re.search(rb'^--- !u!74 &[^\n]+\s*\nAnimationClip:',header,re.M):
            raise ValueError('合并输出不是可识别的 Unity AnimationClip YAML')
        if digest(original)!=clip['sha256']:raise ValueError('原始动作在合并期间发生改变')
        staged_digest=digest(stage);size=stage.stat().st_size
        if target.exists():raise ValueError('不覆盖已存在的合并动作')
        stage.rename(target)
        report.update(status='merged',merged_clips=[dict(file=target.relative_to(task).as_posix(),bytes=size,
            sha256=staged_digest,kind='body_with_root',source_file=clip['file'],root_resource=root['id'],
            meta_policy='Unity generates a new GUID on import; do not copy original meta',**info)])
    except Exception as exc:
        report.update(status='failed',reason=f'{type(exc).__name__}: {exc}')
    finally:
        write_new(task/'root-merge-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    return report
