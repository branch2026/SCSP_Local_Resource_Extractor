"""Publish song-only results at the selected task root for scsp_mmd_tools 0.2.3.
Original conversion reports are execution snapshots, never rewritten. No converter
or source game data is modified. All paths in the compatibility view are relative
 to the outer song-job directory.
"""
from pathlib import Path, PurePosixPath
import json
import re
import shutil
from .cache_engine import checked, write_new
from .root_motion import digest


def _read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _inside(root, rel):
    # Historical Windows reports may use backslashes. Reject absolute/drive paths.
    text = str(rel).replace('\\', '/')
    p = PurePosixPath(text)
    if p.is_absolute() or ':' in text or '..' in p.parts:
        raise ValueError('无效任务相对路径：'+text)
    path = checked(root / p)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError('任务文件缺失或路径越界：'+text)
    return path


def publish(job, report):
    """Finalize only validated outputs, with collision preflight and rollback.

    This also accepts an untouched V0.7.0 task for offline regression replay.
    The caller owns the song-level status. A partial task remains non-completed.
    """
    job = checked(job)
    task = checked(job/'song-task')
    plan = _read(task/'manifest.json')
    selection = plan['song_selection']
    if selection['code'] != report['code']:
        raise ValueError('歌曲任务身份不一致')
    entries = {e['id']: e for e in plan['entries']}
    outputs = {e['id']: e for e in plan['outputs']}
    moves, copies, records, sources, clips, mouths, roots, companions = [], [], [], [], [], [], [], []
    names = set()

    def rel(path):
        return path.relative_to(job).as_posix()

    def add(src, folder, name, kind, rid, sha, size=None, copy=False):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', name) or name in ('.','..'):
            # Original AnimationClip names can be Unicode, but must be single safe Windows names.
            if not name or name in ('.','..') or any(c in name for c in '\\/<>:"|?*') or any(ord(c)<32 for c in name) or name.endswith((' ','.')):
                raise ValueError('不安全的正式成果文件名：'+name)
        target = checked(job/folder/name)
        if not target.is_relative_to(job) or not src.is_relative_to(job):
            raise ValueError('正式成果路径越界')
        key = rel(target).casefold()
        if key in names or target.exists() or (target.parent.is_dir() and any(p.name.casefold()==name.casefold() for p in target.parent.iterdir())):
            raise ValueError('正式成果文件名冲突，拒绝覆盖：'+name)
        actual_size = src.stat().st_size
        if (size is not None and actual_size!=size) or digest(src)!=sha:
            raise ValueError('正式成果大小或哈希不一致：'+rel(src))
        names.add(key)
        record = dict(resource_id=rid,kind=kind,source_file=rel(src),file=rel(target),bytes=actual_size,sha256=sha)
        records.append(record)
        (copies if copy else moves).append((src,target,record))
        return record

    # Preserve the real source identity, sample_rate, stop_time, bindings and
    # humanoid_bindings, rather than trying to infer them from file names.
    for child in report['children']:
        if child['status'] not in ('PASS','PARTIAL'):
            continue
        rid=child['resource_id']
        original_report=_inside(job,child['report'])
        r=_read(original_report)
        old=checked(original_report.parent/'motion-task')
        cr=r.get('converter_report') or {}
        for source in cr.get('sources',[]):
            source=dict(source)
            source['bundle']=rel(_inside(old,source['bundle']))
            sources.append(source)
        merged=r.get('root_merge') or {}
        for item,kind in [(i,'body_clip') for i in cr.get('clips',[])]+[(i,'body_with_root') for i in merged.get('merged_clips',[])]:
            src=_inside(old,item['file'])
            if not src.is_relative_to(old/'animations') or src.suffix.lower()!='.anim':
                raise ValueError('动作输出路径/类型不符')
            rec=add(src,'animations',src.name,kind,rid,item['sha256'],item['bytes'])
            clip={**item,'file':rec['file']}
            if kind=='body_with_root':
                clip['kind']='body_with_root'
                if clip.get('source_file'):
                    clip['source_file']='animations/'+PurePosixPath(str(clip['source_file']).replace('\\','/')).name
            clips.append(clip)
            meta=src.with_suffix('.anim.meta')
            if meta.is_file():add(meta,'animations',meta.name,'animation_meta',rid,digest(meta))
        for item in (r.get('mouth_export') or {}).get('files',[]):
            src=_inside(old,item['file'])
            if not src.is_relative_to(old/'mouth') or not src.name.endswith('_mouth.json'):
                raise ValueError('口型输出路径/类型不符')
            rec=add(src,'mouth',src.name,'mouth_json',rid,item['sha256'],item.get('bytes'))
            mouths.append({**item,'file':rec['file']})
    if len(clips)!=report['clip_count'] or len(mouths)!=report['mouth_count']:
        raise ValueError('正式成果数量与已验证子任务不一致')
    # Move the already validated named copies. Raw/decoded copies remain intact.
    for item in report['companions']:
        rid,role=item['resource_id'],item['role']
        src=_inside(job,item['file'])
        name=src.name
        if role=='timeline' and name.endswith('.playable.unity3d'):
            name=name[:-len('.playable.unity3d')]+'.unity3d'
        folder='timeline' if role=='timeline' else 'data'
        rec=add(src,folder,name,item['kind'],rid,item['sha256'])
        companions.append({**item,'file':rec['file']})
    # Required by MMD tools, even when the user disables root merging.
    for rid,role in selection['roles'].items():
        if role!='root' or rid not in outputs:continue
        e=entries[rid];row=outputs[rid]
        src=_inside(task,row['output'])
        name=PurePosixPath(e['name'].replace('\\','/')).stem+'.unity3d'
        rec=add(src,'root-data',name,'original_root_bundle',rid,row['sha256'],copy=True)
        roots.append(rec)
    # Root manifest references the same actual extracted resources, not a
    # fabricated downloader job. Never change selected slots or Unit contents.
    root_manifest={**plan,'schema':1,'outputs':[dict(o,output=rel(_inside(task,o['output']))) for o in plan['outputs']],
                   'include_raw':True,'cleanup_work':False,'temporary_inputs_removed':False,
                   'animation_export':'animations/export-report.json','source_kind':'local_cache'}
    completed=(report['status']=='PASS' and plan['dependency_complete'] and not plan['local_failures'])
    job_report=dict(schema=1,id=job.name,status='completed' if completed else 'incomplete',
                    dependency_complete=bool(plan['dependency_complete'] and not plan['local_failures']),
                    missing_count=len(plan['unresolved_dependencies'])+len(plan['local_failures']),
                    selected_ids=plan['selected_ids'],resource_name=report['code'],
                    source_kind='local_cache',local_song_status=report['status'],
                    animation_files=[c['file'] for c in clips],animation_count=len(clips),
                    mouth_files=[m['file'] for m in mouths],mouth_count=len(mouths),
                    native_vmd_verified=False)
    animation_report=dict(exporter='AssetRipper 2.0.0 / local song aggregation',sources=sources,clips=clips,
                          unity_import_verified=False,model_playback_verified=False,
                          warnings=list(report['warnings']))
    layout=dict(schema=2,path_base='song_job',files=records,original_reports='execution_snapshot_before_relocation',
                consumer='scsp_mmd_tools v0.2.3',native_vmd_verified=False)
    documents=[('manifest.json',root_manifest),('animations/export-report.json',animation_report),
               ('mouth/export-report.json',dict(files=mouths,playback_verified=False)),
               ('layout-manifest.json',layout),('job.json',job_report)]
    for name,_ in documents:
        path=checked(job/name)
        if not path.is_relative_to(job) or path.exists():raise ValueError('拒绝覆盖任务报告：'+name)
    done=[];created=[]
    try:
        for src,target,record in moves+copies:
            target.parent.mkdir(parents=True,exist_ok=True)
            if target.exists():raise FileExistsError(str(target))
            if (src,target,record) in copies:
                with target.open('xb') as out:
                    created.append(target)
                    with src.open('rb') as inp:shutil.copyfileobj(inp,out,1024*1024)
            else:
                src.rename(target);done.append((src,target))
            if target.stat().st_size!=record['bytes'] or digest(target)!=record['sha256']:
                raise ValueError('正式成果整理后校验失败')
        for name,data in documents:
            path=job/name;path.parent.mkdir(parents=True,exist_ok=True)
            # exclusive creation so rollback only deletes files owned here
            with path.open('xb') as f:
                created.append(path);f.write(json.dumps(data,ensure_ascii=False,indent=2).encode('utf-8'))
    except Exception:
        for path in reversed(created):path.unlink(missing_ok=True)
        for src,target in reversed(done):
            if not src.exists():target.rename(src)
        raise
    report.update(companions=companions,root_data=roots,output_layout='mmd_task_root_v071_rebuild1',
                  layout_manifest='layout-manifest.json',mmd_task_dir='.',mmd_job_status=job_report['status'],
                  native_vmd_verified=False)
    return report
