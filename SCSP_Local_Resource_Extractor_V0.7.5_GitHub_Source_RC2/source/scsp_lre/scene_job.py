"""Offline scene adapter for the original v0.1.8 converters; no CDN access."""
from __future__ import annotations
import hashlib
import json
import re
import sys
from pathlib import Path
from datetime import datetime
from .cache_engine import checked, separate, closure, export_job, unity_header, write_new
from .integration import payload, metadata
from . import model_adapter as bridge  # existing upstream import path
import scsp_scene_export as unity
import scsp_scene_fbx as fbx

FORMATS = ('unity', 'fbx')


def scene_ids(db, items):
    """Reject mixed selections rather than silently dropping non-scene resources."""
    ids = []
    for item in items:
        e = payload(db, item.get('record', {}).get('id')) if item.get('kind') == 'resource' else None
        if not e or e.get('type') != 'unity' or not e.get('name','').lower().endswith('.unity'):
            raise ValueError('请选择 .unity 场景；Prefab/FBX 部件与其他资源请使用原始资源导出。')
        ids.append(e['id'])
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise ValueError('请先选择场景。')
    return ids


def plan(db, rid):
    e = payload(db, rid)
    if not e or e.get('type') != 'unity' or not e.get('name','').lower().endswith('.unity'):
        raise ValueError('所选资源不是 Unity 场景。')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', Path(e['name']).stem):
        raise ValueError('场景名称不安全或不受支持。')
    entries, issues = closure(db, [rid])
    unique = {v['file']:v for v in entries}
    m = metadata(db)
    return dict(selected_ids=[rid], entries=entries, dependency_complete=not issues,
                unresolved_dependencies=issues, unique_files=len(unique),
                total_bytes=sum(v['size'] for v in unique.values()),
                game_version=m.get('game_version'), resource_version=m.get('resource_version'),
                index_sha256=m.get('index_sha256'), source_kind='local_cache')


def check_runtime(fmt):
    if sys.platform != 'win32' or sys.maxsize <= 2**32:
        raise RuntimeError('场景转换需要 Windows x64；当前环境不能执行原生转换器。')
    if fmt == 'unity':
        if not unity.RIPPER.is_file() or not unity.RIPPER.with_name('capstone.dll').is_file():
            raise RuntimeError('内置 AssetRipper 2.0.0 运行文件缺失。请完整解压本版本 ZIP，详见 docs/V041_ACCEPTANCE_zh-CN.md。')
    elif fmt == 'fbx':
        # Reuse the existing .NET Framework/native DLL validation.
        from .model_job import check_runtime as check_model_runtime
        check_model_runtime()
        if not bridge.models.STUDIO.with_name('SCSPSceneFbx.exe').is_file():
            raise RuntimeError('缺少 SCSPSceneFbx.exe。')
    else:
        raise ValueError('不支持的场景格式。')


def prepare(db, cache, job, rid, allow_missing=False):
    p = plan(db, rid)
    if any(i.get('status') == 'dependency_limit' for i in p['unresolved_dependencies']):
        raise ValueError('依赖数量超过安全上限，拒绝截断转换。')
    report = export_job(db, cache, job, [rid])
    by_id = {r['id']: r for r in report['resources']}
    if rid not in by_id:
        raise ValueError('所选场景根资源缺失或校验失败，不能转换。详见 export-manifest.json。')
    e_by_id = {e['id']:e for e in p['entries']}
    outputs = {}
    for rid2,r in by_id.items():
        e = e_by_id[rid2]
        rel = Path(r['decoded']).as_posix()
        path = checked(job / rel)
        if not path.is_relative_to(job):
            raise ValueError('导出路径越界。')
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != r['decoded_sha256']:
            raise ValueError('解码资源 SHA-256 校验失败。')
        if e['resource_type'] == 1 or rid2 == rid:
            unity_header(data)
        item = dict(file=e['file'], output=rel, sha256=digest)
        if e['file'] in outputs and outputs[e['file']] != item:
            raise ValueError('资源输出冲突。')
        outputs[e['file']] = item
    p.update(outputs=list(outputs.values()), local_export_status=report['status'],
             local_failures=report['failures'], dependency_complete=not p['unresolved_dependencies'] and not report['failures'],
             local_export_manifest='export-manifest.json')
    write_new(job/'manifest.json', json.dumps(p,ensure_ascii=False,indent=2).encode('utf-8'))
    if (report['failures'] or p['unresolved_dependencies']) and not allow_missing:
        raise ValueError('索引依赖缺项或本地资源缺失/校验失败；已保留提取报告，未运行转换器。')
    # Invalid cached bytes are never passed to either converter; opt-in allows only verified inputs.
    return p


def validate_result(job, rid, fmt, result):
    scenes = result.get('scenes', [])
    if not scenes:
        raise ValueError('转换器未生成场景输出。')
    for rel in scenes:
        path = checked(job/rel)
        if not path.is_relative_to(job) or not path.is_file() or path.stat().st_size == 0:
            raise ValueError('转换器场景输出路径无效或文件为空。')
        if fmt == 'fbx':
            with path.open('rb') as f:
                if path.stat().st_size <= 27 or f.read(23) != b'Kaydara FBX Binary  \x00\x1a\x00':
                    raise ValueError('FBX 文件头无效或文件不完整。')
        elif path.suffix.lower() != '.unity':
            raise ValueError('Unity 工程未恢复 .unity 文件。')
    if fmt == 'unity':
        project = job/'scene-project'
        if not all((project/x).is_dir() for x in ('Assets','ProjectSettings','Packages')):
            raise ValueError('Unity 工程目录不完整。')
        # A dependency can contain a different scene: never pass without the requested name.
        if not any(Path(s).stem.casefold() == Path(rid).stem.casefold() for s in scenes):
            return ['未在恢复的 .unity 文件名中找到所选场景；请核对原始场景身份。']
        return []
    geometry = result.get('geometry', [])
    if len(scenes) != 1 or len(geometry) != 1 or geometry[0].get('resource') != rid or geometry[0].get('meshes',0)<=0:
        raise ValueError('FBX 报告未覆盖所选场景或没有可用网格。')
    g = geometry[0]
    warnings = list(result.get('warnings', []))
    if g.get('unresolved_mesh_references') or not g.get('mesh_count_matches_renderers',False):
        warnings.append('源网格节点与转换网格不一致或存在未解析网格引用。')
    return warnings


def run_job(db, cache, job, rid, fmt, allow_missing=False, progress=lambda _:None):
    cache,job=checked(cache),checked(job)
    separate(cache,job)
    for _,_,filename in db.execute('PRAGMA database_list'):
        if filename:separate(filename,job)
    job.mkdir(parents=True,exist_ok=False)
    task=job/'scene-task'
    report=dict(status='FAIL',selected_id=rid,format=fmt,allow_missing=bool(allow_missing),source='local_cache',
                scene_count=0,scene_task='scene-task',unity_import_verified=False,blender_import_verified=False,
                game_playback_verified=False)
    try:
        if fmt not in FORMATS:raise ValueError('不支持的导出格式。')
        progress('正在解析并校验场景及递归依赖……')
        # Preflight before extraction avoids large useless copies if runtime is unavailable.
        check_runtime(fmt)
        p=prepare(db,cache,task,rid,allow_missing)
        report.update(local_export_status=p['local_export_status'], dependency_complete=p['dependency_complete'],
                      unresolved_dependencies=p['unresolved_dependencies'],local_failures=p['local_failures'])
        progress('正在调用 L 场景转换器……')
        result=(unity.export_scenes if fmt=='unity' else fbx.export_scene_fbx)(task,progress)
        warnings=validate_result(task,rid,fmt,result)
        report.update(converter_report=result,warnings=warnings,scene_count=len(result['scenes']),
                      status='PASS' if p['local_export_status']=='PASS' and not warnings else 'PARTIAL')
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}'
        # Retain local evidence even when strict preconditions blocked the converter.
        manifest=task/'export-manifest.json'
        if manifest.is_file():
            m=json.loads(manifest.read_text('utf-8'))
            report.update(local_export_status=m['status'],unresolved_dependencies=m['unresolved_dependencies'],local_failures=m['failures'])
    write_new(job/'scene-job-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    return report


def new_job_path(dest):
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    candidate=Path(dest)/('scene-job-'+stamp)
    i=2
    while candidate.exists():
        candidate=Path(dest)/f'scene-job-{stamp}_{i:02d}';i+=1
    return candidate
