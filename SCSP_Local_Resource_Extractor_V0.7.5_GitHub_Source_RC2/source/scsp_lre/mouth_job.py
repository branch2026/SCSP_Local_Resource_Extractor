"""Offline adapter for v0.1.8 vowel extraction; never guesses a lip binding."""
from pathlib import Path
import hashlib, importlib, json, math, re
from .cache_engine import checked, write_new
from .integration import payload
from . import model_adapter as bridge
from generic_motion import VOWELS, path_hash, lip_data
from scsp_mouth_export import export_mouth


def native_candidate(db, entry):
    if not entry or entry.get('type') != 'asset' or entry.get('resource_type') != 1:
        return False
    m = re.fullmatch(r'([a-z][a-z0-9]*)_[a-z]+\.asset', Path(entry['name']).name.lower())
    if not m or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='song_family'").fetchone():
        return False
    return bool(db.execute('SELECT 1 FROM song_family WHERE substr(code,5)=? LIMIT 1', (m[1],)).fetchone())


def native_ids(db, items):
    ids=[]
    for item in items:
        e=payload(db,item.get('record',{}).get('id')) if item.get('kind')=='resource' else None
        if not native_candidate(db,e):
            raise ValueError('请选择歌曲口型 .asset 命名候选；混合选择不会静默跳过。')
        ids.append(e['id'])
    if not ids:raise ValueError('请先选择口型资源。')
    return list(dict.fromkeys(ids))


def check_runtime():
    try:importlib.import_module('UnityPy')
    except ImportError as exc:raise RuntimeError('缺少 UnityPy，请运行 Setup_Optional_Dependencies.bat。') from exc


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def validate_data(data):
    def number(v):return type(v) in (int,float) and math.isfinite(v)
    rate=data.get('frameRate');offset=data.get('offsetFrame');frames=data.get('datas')
    if not number(rate) or rate<=0 or not number(offset) or not isinstance(frames,list) or not frames:
        raise ValueError('无效口型采样率、偏移或空采样数据')
    if any(not isinstance(f,dict) or not all(number(f.get(k)) for k in 'aiueo') for f in frames):
        raise ValueError('口型元音采样结构无效或含非有限值')
    return rate,offset,len(frames)


def exact_lip_candidate(path):
    # Avoid invoking weighted-curve parsing on unrelated Generic animations.
    # Match the upstream vector sections and path hash logic, not file names.
    with path.open(encoding='utf-8-sig') as f:
        if '  m_PositionCurves: []' in f.read(262144):return False
        f.seek(0);section=None;paths=[]
        for line in f:
            m=re.match(r'  m_(Position|Rotation|Euler|Scale)Curves:',line)
            if m:section=m[1];continue
            if re.match(r'  m_\w+:',line):section=None;continue
            if section and line.startswith('    path:'):
                p=line.split(':',1)[1].strip().strip('"\'')
                if section!='Position' or path_hash(p) not in VOWELS:return False
                paths.append(p)
        return bool(paths)


def clip_mouth(task, result, progress=lambda _:None):
    task=checked(task);out=checked(task/'mouth')
    report=dict(status='no_mouth',files=[],warnings=[],skipped=[],automatic_slot_assignment=False,source='exact vowel Transform channels',playback_verified=False)
    for item in result['clips']:
        try:
            src=checked(task/item['file'])
            if not src.is_relative_to(task/'animations') or digest(src)!=item['sha256']:raise ValueError('动作输入身份或哈希不符')
            if not exact_lip_candidate(src):
                report['skipped'].append(dict(resource=src.name,reason='非精确五元音位置曲线候选'));continue
            data=lip_data(src)
            if data is None:
                report['skipped'].append(dict(resource=src.name,reason='不符合原版口型曲线限制'));continue
            rate,offset,n=validate_data(data)
            if digest(src)!=item['sha256']:raise ValueError('原动作发生改变')
            target=checked(out/(src.stem+'_mouth.json'));out.mkdir(exist_ok=True)
            progress('正在导出口型：'+src.name)
            write_new(target,json.dumps(data,ensure_ascii=False,allow_nan=False).encode('utf-8'))
            report['files'].append(dict(file=target.relative_to(task).as_posix(),resource=src.name,frame_rate=rate,frames=n,offset_frame=offset,sha256=digest(target),source_format=data['source_format']))
        except Exception as exc:report['warnings'].append(f"{item.get('file')}: {type(exc).__name__}: {exc}")
    report['status']='partial' if report['warnings'] else 'exported' if report['files'] else 'no_mouth'
    if report['files']:
        write_new(out/'export-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    write_new(task/'mouth-export-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    return report


def native_mouth(task, plan, progress=lambda _:None):
    """Use original exporter on selected asset only, after strict local dependency extraction."""
    task=checked(task);entry=plan['entries'][0]
    if entry['id']!=plan['selected_ids'][0]:raise ValueError('口型根资源身份不符')
    o=next(o for o in plan['outputs'] if o['file']==entry['file']);src=checked(task/o['output'])
    if not src.is_relative_to(task) or digest(src)!=o['sha256']:raise ValueError('口型输入哈希不符')
    work=checked(task/'mouth-export-work');work.mkdir(exist_ok=False)
    copy=work/'selected.unity3d';write_new(copy,src.read_bytes())
    p=dict(entries=[entry],outputs=[dict(file=entry['file'],output=copy.name,sha256=o['sha256'])],selected_ids=[entry['id']],song_selection=dict(roles={entry['id']:'mouth_samples'},mouth_required_ids=[entry['id']]))
    write_new(work/'manifest.json',json.dumps(p,ensure_ascii=False,indent=2).encode('utf-8'))
    result=export_mouth(work,progress=progress)
    if not result['files']:raise ValueError('所选资源没有有效的原始五元音采样')
    seen=set()
    for item in result['files']:
        f=checked(work/item['file'])
        if f.parent!=work/'mouth' or not f.name.endswith('_mouth.json') or f.name.casefold() in seen or digest(f)!=item['sha256']:
            raise ValueError('口型输出路径、名称或哈希不符')
        seen.add(f.name.casefold());rate,offset,n=validate_data(json.loads(f.read_text('utf-8')))
        if (rate,offset,n)!=(item['frame_rate'],item['offset_frame'],item['frames']):raise ValueError('口型报告与实际输出不符')
        if item['resource']!=entry['name']:raise ValueError('口型输出资源身份不符')
    if {f.name.casefold() for f in (work/'mouth').glob('*_mouth.json')}!=seen:raise ValueError('口型输出清单不符')
    if digest(src)!=o['sha256']:raise ValueError('原资源发生改变')
    out=checked(task/'mouth');out.mkdir(exist_ok=False)
    for item in result['files']:
        f=checked(work/item['file']);write_new(out/f.name,f.read_bytes())
    write_new(out/'export-report.json',(work/'mouth/export-report.json').read_bytes())
    result.update(status='exported',playback_verified=False)
    write_new(task/'mouth-export-report.json',json.dumps(result,ensure_ascii=False,indent=2).encode('utf-8'))
    return result
