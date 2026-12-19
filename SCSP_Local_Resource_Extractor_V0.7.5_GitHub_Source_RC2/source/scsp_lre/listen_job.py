"""Local-only audition adapter. Reuses upstream preview/track_numbers mechanism."""
from pathlib import Path
import math
import wave
import json
from . import audio_job as a
from .cache_engine import checked, separate

MAX_BANK_BYTES=256*1048576

class ListenSession:
    def __init__(self, db, cache, folder, rid, progress=lambda _:None):
        self.folder=checked(folder);self.ready={};self.tracks={}
        separate(cache,self.folder)
        for _,_,filename in db.execute('PRAGMA database_list'):
            if filename:separate(filename,self.folder)
        a.check_runtime()
        p=a.plan(db,rid)
        if p['total_bytes']>MAX_BANK_BYTES:raise ValueError('试听资源及依赖超过256 MiB。')
        if not p['dependency_complete']:raise ValueError('试听资源存在索引依赖缺项。')
        self.p=a.prepare(db,cache,self.folder,rid)
        result=a.audio.export_audio(self.folder,progress=progress,preview=True)
        tracks=result.get('tracks',[])
        if not tracks or len(tracks)>10000 or [t['track'] for t in tracks]!=list(range(1,len(tracks)+1)):
            raise ValueError('试听音轨清单无效。')
        expected={e['name'] for e in p['entries'] if a.is_audio(e)}
        if {t['resource'] for t in tracks}!=expected:raise ValueError('试听音轨未覆盖音频资源。')
        names=set()
        for t in tracks:
            path=self._path(t['file']);name=path.as_posix().casefold()
            if name in names or t['sample_rate']<=0 or t['channels']<=0 or not math.isfinite(t['duration']) or t['duration']<=0:raise ValueError('试听元数据无效。')
            names.add(name);self.tracks[t['track']]=t
        self._accept(result,1)
    def _path(self,relative):
        p=checked(self.folder/relative)
        if not p.is_relative_to(self.folder/'audio') or p.suffix.lower()!='.wav':raise ValueError('试听 WAV 路径越界。')
        return p
    def _validate(self,item):
        t=self.tracks[item['track']];p=self._path(item['file'])
        if any(item.get(k)!=t.get(k) for k in ('file','resource','source_track','track_name','sample_rate','channels','duration')):raise ValueError('试听音轨元数据变化。')
        if p.stat().st_size!=item['bytes'] or a._digest(p)!=item['sha256']:raise ValueError('试听 WAV 哈希不一致。')
        with wave.open(str(p),'rb') as w:
            if w.getsampwidth()!=2 or w.getcomptype()!='NONE' or (w.getframerate(),w.getnchannels(),w.getnframes())!=(item['sample_rate'],item['channels'],item['frames']) or not math.isclose(w.getnframes()/w.getframerate(),item['duration'],abs_tol=1e-9):raise ValueError('试听 WAV 格式不一致。')
            total=0
            while block:=w.readframes(65536):total+=len(block)
            if total!=item['frames']*item['channels']*2:raise ValueError('试听 WAV PCM 截断。')
        return p
    def _accept(self,result,number):
        files=result.get('files',[])
        if result.get('decoder')!='vgmstream r2117' or len(files)!=1 or files[0].get('track')!=number:raise ValueError('试听只允许解码请求的单轨。')
        item=files[0];p=self._validate(item);self.ready[number]=item;return p
    def track_file(self,number):
        if number not in self.tracks:raise ValueError('音轨不存在。')
        if number in self.ready:return self._validate(self.ready[number])
        return self._accept(a.audio.export_audio(self.folder,preview=True,track_numbers=[number]),number)
