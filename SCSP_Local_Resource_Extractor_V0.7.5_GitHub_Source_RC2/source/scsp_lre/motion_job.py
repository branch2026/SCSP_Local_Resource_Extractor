"""Local cache adapter for the original v0.1.8 independent AnimationClip exporter."""
from __future__ import annotations
import hashlib
import importlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from .cache_engine import checked, separate, closure, export_job, unity_header, write_new
from .integration import payload, metadata
from . import model_adapter as bridge  # existing upstream import path
import scsp_anim_export as anim


def is_clip(e):
    if not e or e.get('resource_type') != 1:
        return False
    name=str(e.get('name','')).lower()
    return (e.get('type')=='anim' and name.endswith('.anim')) or (e.get('type')=='asset' and name.endswith('_body.asset'))


def motion_ids(db,items):
    ids=[]
    for item in items:
        e=payload(db,item.get('record',{}).get('id')) if item.get('kind')=='resource' else None
        if not is_clip(e):
            raise ValueError('请选择 .anim 或 _body.asset 动作；根位移、JSON、时间线等请使用原始资源导出。混合选择不会静默跳过。')
        ids.append(e['id'])
    if not ids:raise ValueError('请先选择动作。')
    return list(dict.fromkeys(ids))


def plan(db,rid):
    root=payload(db,rid)
    from .mouth_job import native_candidate
    if not is_clip(root) and not native_candidate(db,root):raise ValueError('所选资源不是支持的独立动作或歌曲口型候选。')
    entries,issues=closure(db,[rid])
    # The upstream manifest addresses entries by file key, not resource ID.
    unique={}
    for e in entries:
        if e['file'] in unique and unique[e['file']]['id']!=e['id']:
            raise ValueError('动作依赖存在同文件键的不同资源身份，拒绝歧义转换。')
        unique[e['file']]=e
    m=metadata(db)
    return dict(selected_ids=[rid],entries=entries,dependency_complete=not issues,
                unresolved_dependencies=issues,unique_files=len(unique),total_bytes=sum(e['size'] for e in unique.values()),
                game_version=m.get('game_version'),resource_version=m.get('resource_version'),index_sha256=m.get('index_sha256'),
                source_kind='local_cache',convert_generic_humanoid=False,root_merge_requested=False)


def check_runtime():
    if sys.platform!='win32' or sys.maxsize<=2**32:
        raise RuntimeError('动作恢复需要 Windows x64 原生 AssetRipper。')
    if not anim.RIPPER.is_file() or not anim.RIPPER.with_name('capstone.dll').is_file():
        raise RuntimeError('缺少内置 AssetRipper 2.0.0 运行文件，请完整解压。')
    try:
        importlib.import_module('UnityPy')
        importlib.import_module('scsp_root_merge')
    except ImportError as exc:
        raise RuntimeError('动作运行组件缺失，请运行 Setup_Optional_Dependencies.bat 或完整解压开发包。') from exc


def prepare(db,cache,task,rid):
    task=checked(task)
    p=plan(db,rid)
    if any(i.get('status')=='dependency_limit' for i in p['unresolved_dependencies']):
        raise ValueError('依赖数量超过安全上限，拒绝截断转换。')
    local=export_job(db,cache,task,[rid])
    by_id={r['id']:r for r in local['resources']}
    if rid not in by_id:raise ValueError('动作根资源缺失或校验失败，详见 export-manifest.json。')
    if local['failures'] or p['unresolved_dependencies'] or set(by_id)!={e['id'] for e in p['entries']}:
        raise ValueError('动作依赖缺项或本地资源缺失/校验失败；已保留提取报告，未运行转换器。')
    outputs=[]
    for e in p['entries']:
        row=by_id[e['id']];rel=Path(row['decoded']).as_posix();path=checked(task/rel)
        if not path.is_relative_to(task):raise ValueError('动作导出路径越界。')
        data=path.read_bytes();digest=hashlib.sha256(data).hexdigest()
        if digest!=row['decoded_sha256']:raise ValueError('解码资源 SHA-256 校验失败。')
        if e['resource_type']==1:unity_header(data)
        outputs.append(dict(file=e['file'],output=rel,sha256=digest))
    p.update(outputs=outputs,local_export_status=local['status'],local_failures=local['failures'],local_export_manifest='export-manifest.json')
    write_new(task/'manifest.json',json.dumps(p,ensure_ascii=False,indent=2).encode('utf-8'))
    return p


def validate_result(task,p,result):
    """Require actual reported Unity YAML AnimationClips, not original bundle bytes."""
    task=checked(task);output=checked(task/'animations')
    clips=result.get('clips',[]);sources=result.get('sources',[])
    root=p['entries'][0];selected_output=next(o['output'] for o in p['outputs'] if o['file']==root['file'])
    selected_sources=[s for s in sources if s.get('bundle')==selected_output and s.get('resource')==root['name']]
    if not selected_sources or not clips or len(clips)!=len(sources):
        raise ValueError('动作恢复报告未覆盖所选资源，或源/输出 AnimationClip 数量不一致。')
    seen=set();warnings=list(result.get('warnings',[]))
    for item in clips:
        path=checked(task/item['file'])
        if not path.is_relative_to(output) or path.suffix.lower()!='.anim' or not path.is_file():
            raise ValueError('动作输出路径无效。')
        key=path.relative_to(output).as_posix().casefold()
        if key in seen:raise ValueError('动作输出名称重复。')
        seen.add(key)
        data=path.read_bytes()
        if not data or len(data)!=item.get('bytes') or hashlib.sha256(data).hexdigest()!=item.get('sha256'):
            raise ValueError('动作输出大小或 SHA-256 校验失败。')
        text=data.decode('utf-8-sig')
        if not text.startswith('%YAML') or not re.search(r'^--- !u!74 &[^\n]+\s*\nAnimationClip:',text,re.M):
            raise ValueError('输出不是可识别的 Unity AnimationClip YAML。')
        meta=checked(path.with_suffix('.anim.meta'))
        if not meta.is_file() or not meta.stat().st_size:
            warnings.append(path.name+'：未生成配套 .meta，请在 Unity 中检查。')
    actual={f.relative_to(output).as_posix().casefold() for f in output.rglob('*.anim') if f.is_file()}
    if actual!=seen:raise ValueError('动作目录与转换报告的文件清单不一致。')
    report=checked(output/'export-report.json')
    if not report.is_file() or json.loads(report.read_text('utf-8'))!=result:
        raise ValueError('L 动作导出报告缺失或不一致。')
    return warnings


def run_job(db,cache,job,rid,progress=lambda _:None,*,merge_roots=True):
    cache,job=checked(cache),checked(job);separate(cache,job)
    for _,_,filename in db.execute('PRAGMA database_list'):
        if filename:separate(filename,job)
    job.mkdir(parents=True,exist_ok=False);task=job/'motion-task'
    report=dict(status='FAIL',selected_id=rid,source='local_cache',motion_task='motion-task',clip_count=0,
                unity_import_verified=False,model_playback_verified=False,root_merge_requested=merge_roots,convert_generic_humanoid=False,merged_clip_count=0)
    try:
        from . import mouth_job
        native=mouth_job.native_candidate(db,payload(db,rid))
        if native:mouth_job.check_runtime()
        else:check_runtime()
        progress('正在解析并校验动作及递归依赖……')
        p=prepare(db,cache,task,rid)
        report.update(local_export_status=p['local_export_status'],dependency_complete=p['dependency_complete'],unresolved_dependencies=p['unresolved_dependencies'],local_failures=p['local_failures'])
        if native:
            report.update(root_merge_requested=False,task_kind='native_mouth',mouth_count=0)
            mr=mouth_job.native_mouth(task,p,progress)
            report.update(mouth_export=mr,mouth_count=len(mr['files']),status='PASS' if p['local_export_status']=='PASS' and not mr['warnings'] else 'PARTIAL')
            write_new(job/'motion-job-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
            return report
        progress('正在调用 L 动作恢复工具……')
        result=anim.export_animations(task,progress=progress)
        warnings=validate_result(task,p,result)
        report.update(converter_report=result,warnings=warnings,clip_count=len(result['clips']),status='PASS' if p['local_export_status']=='PASS' and not warnings else 'PARTIAL')
        # Derive mouth JSON from original validated clips before root-motion additions.
        try:
            mr=mouth_job.clip_mouth(task,result,progress)
        except Exception as exc:
            mr=dict(status='partial',files=[],warnings=[f'{type(exc).__name__}: {exc}'])
        report.update(mouth_export=mr,mouth_count=len(mr['files']))
        if mr['warnings']:
            report['status']='PARTIAL';report['warnings'].extend(mr['warnings'])
        if merge_roots:
            from . import root_motion
            try:
                merged=root_motion.merge_task(db,cache,task,rid,p,result,progress)
            except Exception as exc:
                merged=dict(status='failed',reason=f'{type(exc).__name__}: {exc}',merged_clips=[])
            count=len(merged['merged_clips'])
            report.update(root_merge=merged,original_clip_count=len(result['clips']),merged_clip_count=count,clip_count=len(result['clips'])+count)
            if merged['status'] in ('failed','ambiguous'):
                report['status']='PARTIAL'
                report['warnings'].append('根位移未合并：'+merged.get('reason','未知原因'))
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}'
        manifest=task/'export-manifest.json'
        if manifest.is_file():
            try:
                m=json.loads(manifest.read_text('utf-8'))
                report.update(local_export_status=m['status'],unresolved_dependencies=m['unresolved_dependencies'],local_failures=m['failures'])
            except Exception as evidence_error:report['evidence_error']=str(evidence_error)
    write_new(job/'motion-job-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    return report


def new_job_path(dest):
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');candidate=Path(dest)/('motion-job-'+stamp);i=2
    while candidate.exists():
        candidate=Path(dest)/f'motion-job-{stamp}_{i:02d}';i+=1
    return candidate
