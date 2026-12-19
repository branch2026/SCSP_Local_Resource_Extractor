"""Offline adapter for upstream v0.1.8 full-bank WAV export (not a player)."""
from __future__ import annotations
import hashlib
import json
import math
import sys
import wave
from datetime import datetime
from pathlib import Path, PurePosixPath
from .cache_engine import checked, separate, closure, export_job, write_new
from .integration import payload, metadata
from . import model_adapter as bridge  # existing upstream import path
from audio_companions import with_audio_pairs
import scsp_audio_export as audio

DECODER_FILES = ('vgmstream-cli.exe','avcodec-vgmstream-59.dll','avformat-vgmstream-59.dll',
    'avutil-vgmstream-57.dll','libatrac9.dll','libcelt-0061.dll','libcelt-0110.dll',
    'libg719_decode.dll','libmpg123-0.dll','libspeex-1.dll','libvorbis.dll','swresample-vgmstream-4.dll')


def is_audio(e):
    return bool(e and e.get('type') in ('acb','awb') and e.get('resource_type') == 64
                and str(e.get('name','')).lower().endswith('.'+e['type']))


def _pair_record(db,rid):
    row=db.execute('SELECT payload FROM semantic_audio_pair WHERE resource_id=?',(rid,)).fetchone()
    return json.loads(row[0]) if row else None


def roots_for(db,rid):
    root=payload(db,rid)
    if not is_audio(root):raise ValueError('请选择 ACB/AWB 音频资源；混合选择不会静默跳过。')
    pair=_pair_record(db,rid)
    if pair is None:return [rid]
    ids=pair.get('resource_ids',[])
    if pair.get('status')!='exact_name' or len(ids)!=1 or ids[0]==rid:
        raise ValueError('音频配套资源存在歧义：'+root['name'])
    other=payload(db,ids[0])
    if not is_audio(other) or other['type']==root['type']:
        raise ValueError('音频配对记录无效。')
    if [x['id'] for x in with_audio_pairs([root,other],[root])]!=[rid,ids[0]]:
        raise ValueError('音频配对名称不一致。')
    inverse=_pair_record(db,ids[0])
    if inverse is None or inverse.get('status')!='exact_name' or inverse.get('resource_ids')!=[rid]:
        raise ValueError('音频配对不是唯一双向关联。')
    # Canonical ACB first, so choosing either or both produces a single identical job.
    return [rid,ids[0]] if root['type']=='acb' else [ids[0],rid]


def audio_ids(db,items):
    if not items:raise ValueError('请先选择音频。')
    ids=[]
    for item in items:
        if not isinstance(item,dict) or item.get('kind')!='resource':
            raise ValueError('请选择 ACB/AWB 音频资源。')
        ids.append(roots_for(db,item.get('record',{}).get('id'))[0])
    return list(dict.fromkeys(ids))


def plan(db,rid):
    roots=roots_for(db,rid)
    entries,issues=closure(db,roots)
    unique={};names=set()
    for e in entries:
        if e['file'] in unique and unique[e['file']]['id']!=e['id']:
            raise ValueError('音频依赖存在同文件键的不同资源身份。')
        unique[e['file']]=e
        if e.get('type') in ('acb','awb'):
            if not is_audio(e):raise ValueError('不支持的音频资源类型。')
            name=e['name'];path=PurePosixPath(name)
            if path.is_absolute() or any(part in ('..','.') or any(c in part for c in ':\\<>|?*\"') or part.endswith(('.', ' ')) for part in path.parts):
                raise ValueError('音频资源名称不安全。')
            if name.casefold() in names:raise ValueError('音频配套路径重复。')
            names.add(name.casefold())
    m=metadata(db)
    return dict(selected_ids=roots,requested_id=rid,roots=roots,entries=entries,dependency_complete=not issues,
                unresolved_dependencies=issues,unique_files=len(unique),total_bytes=sum(e['size'] for e in unique.values()),
                game_version=m.get('game_version'),resource_version=m.get('resource_version'),index_sha256=m.get('index_sha256'),source_kind='local_cache')


def check_runtime():
    if sys.platform!='win32' or sys.maxsize<=2**32:
        raise RuntimeError('音频解码需要 Windows x64 原生 vgmstream r2117。')
    folder=checked(audio.DECODER.parent)
    missing=[n for n in DECODER_FILES if not checked(folder/n).is_file() or not (folder/n).stat().st_size]
    if missing:raise RuntimeError('缺少内置 vgmstream r2117 文件，请完整解压：'+', '.join(missing))


def prepare(db,cache,task,rid):
    task=checked(task);p=plan(db,rid)
    if any(i.get('status')=='dependency_limit' for i in p['unresolved_dependencies']):
        raise ValueError('依赖数量超过安全上限，拒绝截断转换。')
    local=export_job(db,cache,task,p['roots'])
    by_id={r['id']:r for r in local['resources']}
    if local['failures'] or p['unresolved_dependencies'] or set(by_id)!={e['id'] for e in p['entries']}:
        raise ValueError('音频配套或依赖缺项、本地缓存缺失/校验失败；已保留提取报告，不联网补下载。')
    outputs=[]
    for e in p['entries']:
        row=by_id[e['id']];rel=Path(row['decoded']).as_posix();path=checked(task/rel)
        if not path.is_relative_to(task):raise ValueError('音频输入路径越界。')
        data=path.read_bytes();digest=hashlib.sha256(data).hexdigest()
        if len(data)!=row['decoded_bytes'] or digest!=row['decoded_sha256']:raise ValueError('音频输入大小或哈希校验失败。')
        if is_audio(e) and not data.startswith(b'@UTF' if e['type']=='acb' else b'AFS2'):
            raise ValueError('音频资源签名不正确。')
        outputs.append(dict(file=e['file'],output=rel,sha256=digest))
    p.update(outputs=outputs,local_export_status=local['status'],local_failures=local['failures'],local_export_manifest='export-manifest.json')
    write_new(task/'manifest.json',json.dumps(p,ensure_ascii=False,indent=2).encode('utf-8'))
    return p


def _digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while chunk:=f.read(1024*1024):h.update(chunk)
    return h.hexdigest()


def validate_result(task,p,result,*,selected_track=None):
    task=checked(task);output=checked(task/'audio')
    files=result.get('files',[]);tracks=result.get('tracks',[])
    expected={e['name'] for e in p['entries'] if is_audio(e)}
    selected_number=None
    if selected_track is not None:
        selected_number=selected_track.get('track')
        if type(selected_number) is not int or selected_number<1 or selected_track.get('resource') not in expected:
            raise ValueError('指定音轨身份无效。')
        expected={selected_track['resource']}
        if len(files)!=1 or len(tracks)!=1 or any(x.get('track')!=selected_number for x in files+tracks):
            raise ValueError('指定音轨报告必须仅包含所请求的一个音轨。')
        keys=('file','resource','track','source_track','track_name','sample_rate','channels','duration')
        if any(x.get(k)!=selected_track.get(k) for x in files+tracks for k in keys):
            raise ValueError('指定音轨与试听时的身份或元数据不一致。')
        if type(selected_track.get('source_track')) is not int or selected_track['source_track']<1:
            raise ValueError('音频包内部音轨编号无效。')
    if result.get('decoder')!='vgmstream r2117' or not files or len(files)!=len(tracks) or {f.get('resource') for f in files}!=expected:
        raise ValueError('音频导出报告未完整覆盖所选资源和音轨。')
    track_by_id={t['track']:t for t in tracks}
    if len(track_by_id)!=len(tracks) or set(track_by_id)!=({selected_number} if selected_track is not None else set(range(1,len(tracks)+1))):
        raise ValueError('音轨编号重复或不连续。')
    seen=set();ids=set();source_tracks={};warnings=[]
    for item in files:
        path=checked(task/item['file']);key=path.relative_to(output).as_posix().casefold() if path.is_relative_to(output) else ''
        if not key or path.suffix.lower()!='.wav' or not path.is_file() or key in seen or item['track'] in ids:
            raise ValueError('WAV 输出路径或音轨重复/无效。')
        seen.add(key);ids.add(item['track']);source_tracks.setdefault(item['resource'],[]).append(item['source_track'])
        track=track_by_id.get(item['track'])
        if not track or any(track.get(k)!=item.get(k) for k in ('file','resource','source_track','track_name','sample_rate','channels','duration')):
            raise ValueError('音轨元数据与 WAV 报告不一致。')
        if path.stat().st_size!=item.get('bytes') or _digest(path)!=item.get('sha256'):
            raise ValueError('WAV 大小或 SHA-256 校验失败。')
        with wave.open(str(path),'rb') as w:
            rate,ch,frames=w.getframerate(),w.getnchannels(),w.getnframes()
            if w.getsampwidth()!=2 or w.getcomptype()!='NONE' or rate<=0 or ch<=0 or frames<=0 or (rate,ch,frames)!=(item.get('sample_rate'),item.get('channels'),item.get('frames')) or not math.isclose(frames/rate,item['duration'],rel_tol=1e-9,abs_tol=1e-9):
                raise ValueError('WAV PCM16、采样率、声道或帧数不一致。')
            total=0;nonzero=False
            while block:=w.readframes(65536):
                total+=len(block);nonzero=nonzero or any(block)
            if total!=frames*ch*2 or nonzero!=item.get('non_silent'):
                raise ValueError('WAV 实际 PCM 数据长度或静音标记不一致。')
            # Valid silence is not a failure; report it without discarding any track.
    if selected_track is None and any(sorted(numbers)!=list(range(1,len(numbers)+1)) for numbers in source_tracks.values()):
        raise ValueError('音频包内部音轨编号重复或不连续。')
    if {f.relative_to(output).as_posix().casefold() for f in output.rglob('*.wav') if f.is_file()}!=seen:
        raise ValueError('WAV 目录与报告清单不一致。')
    report=checked(output/'export-report.json')
    if not report.is_file() or json.loads(report.read_text('utf-8'))!=result:
        raise ValueError('L 音频导出报告缺失或不一致。')
    return warnings


def run_job(db,cache,job,rid,progress=lambda _:None,*,selected_track=None,audition_plan=None):
    cache,job=checked(cache),checked(job);separate(cache,job)
    for _,_,filename in db.execute('PRAGMA database_list'):
        if filename:separate(filename,job)
    job.mkdir(parents=True,exist_ok=False);task=job/'audio-task'
    report=dict(status='FAIL',selected_id=rid,source='local_cache',audio_task='audio-task',wav_count=0,decoder='vgmstream r2117',listening_verified=False)
    if selected_track is not None:
        report.update(export_mode='selected_track',requested_track=selected_track)
    try:
        if selected_track is not None and (not isinstance(audition_plan,dict) or type(selected_track.get('track')) is not int or selected_track['track']<1):
            raise ValueError('缺少有效试听音轨及源资源快照。')
        check_runtime();progress('正在提取音频及配套资源……')
        p=prepare(db,cache,task,rid)
        report.update(roots=p['roots'],local_export_status=p['local_export_status'],dependency_complete=p['dependency_complete'],unresolved_dependencies=p['unresolved_dependencies'],local_failures=p['local_failures'])
        progress('正在调用 L 音频转换工具……')
        if selected_track is None:
            result=audio.export_audio(task,progress=progress)
            warnings=validate_result(task,p,result)
        else:
            # A selected global track is meaningful only for the exact same prepared input set.
            def fingerprint(plan):
                return (plan.get('game_version'),plan.get('resource_version'),plan.get('index_sha256'),
                        plan['roots'],[(e['id'],e['file'],e['name'],e['type']) for e in plan['entries']],
                        [(o['file'],o['sha256']) for o in plan['outputs']])
            if fingerprint(p)!=fingerprint(audition_plan):
                raise ValueError('资源或配套文件已变化，请重新打开试听后导出。')
            result=audio.export_audio(task,progress=progress,track_numbers=[selected_track['track']])
            warnings=validate_result(task,p,result,selected_track=selected_track)
        report.update(converter_report=result,warnings=warnings,wav_count=len(result['files']),status='PASS' if p['local_export_status']=='PASS' and not warnings else 'PARTIAL')
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}'
        manifest=task/'export-manifest.json'
        if manifest.is_file():
            try:
                m=json.loads(manifest.read_text('utf-8'));report.update(local_export_status=m['status'],unresolved_dependencies=m['unresolved_dependencies'],local_failures=m['failures'])
            except Exception as evidence_error:report['evidence_error']=str(evidence_error)
        report['unverified_wav_count']=sum(1 for f in (task/'audio').glob('*.wav') if f.is_file())
    write_new(job/'audio-job-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    return report


def new_job_path(dest):
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');candidate=Path(dest)/('audio-job-'+stamp);i=2
    while candidate.exists():
        candidate=Path(dest)/f'audio-job-{stamp}_{i:02d}';i+=1
    return candidate
