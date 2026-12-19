"""Independent Tk audition window; all decoding and playback IPC off the UI thread."""
import queue, threading, uuid, time
import tkinter as tk
from tkinter import ttk, messagebox
from .integration import connect
from .listen_job import ListenSession
from .listen_backend import Player
from .cache_engine import separate
from . import audio_job
from contextlib import closing

class ListenWindow(tk.Toplevel):
    def __init__(self,app,rid,name):
        folder=app.session/('listen-'+uuid.uuid4().hex)
        for source in (app.cache.root,app.db_path,app.index_path,app.master_dir,app.output_root):
            if source:separate(source,folder)
        super().__init__(app);self.app=app;self.title('SCSP 音频试听');self.geometry('690x350');self.minsize(520,320)
        self.protocol('WM_DELETE_WINDOW',self.close);self.player=None;self.session=None;self.pending=False;self.status_pending=False;self.last_poll=0.;self.closing=False;self.dragging=False;self.sync=False;self.current=0;self.tracks=[];self.track_exporting=False
        self.commands=queue.Queue();self.results=queue.Queue();self.folder=folder
        frame=ttk.Frame(self,padding=14);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text=name,wraplength=620).pack(anchor='w',pady=(0,10))
        # Keep this readonly track selector readable without changing the global dark theme.
        style=ttk.Style(self)
        light=style.lookup('TCombobox','fieldbackground',('readonly',)) or '#dcdad5'
        style.configure('ListenTrack.TCombobox',foreground='#000000',fieldbackground=light,
                        selectforeground='#000000',selectbackground='#c3c3c3')
        style.map('ListenTrack.TCombobox',foreground=[('disabled','#000000'),('!disabled','#000000')],
                  fieldbackground=[('disabled',light),('readonly',light)],
                  selectforeground=[('disabled','#000000'),('!disabled','#000000')])
        self.combo=ttk.Combobox(frame,state='disabled',style='ListenTrack.TCombobox');self.combo.pack(fill='x');self.combo.bind('<<ComboboxSelected>>',self.select)
        # The popup is a Tk Listbox, not a ttk field. Scope its text colors to this widget.
        popup=self.tk.call('ttk::combobox::PopdownWindow',str(self.combo))
        self.tk.call(str(popup)+'.f.l','configure','-foreground','#000000','-selectforeground','#000000')
        self.info=ttk.Label(frame,text='正在准备试听……');self.info.pack(anchor='w',pady=8)
        self.position=tk.DoubleVar(value=0);self.scale=ttk.Scale(frame,from_=0,to=1,variable=self.position,state='disabled');self.scale.pack(fill='x');self.scale.bind('<ButtonPress-1>',self.drag_start);self.scale.bind('<ButtonRelease-1>',self.drag_end);self.scale.bind('<KeyRelease>',self.drag_end)
        self.time=ttk.Label(frame,text='00:00 / 00:00');self.time.pack(anchor='w')
        row=ttk.Frame(frame);row.pack(fill='x',pady=10)
        self.play=ttk.Button(row,text='播放 / 继续',command=lambda:self.request('play'));self.play.pack(side='left')
        self.pause=ttk.Button(row,text='暂停',command=lambda:self.request('pause'));self.pause.pack(side='left',padx=5)
        self.repeat=tk.BooleanVar(value=False);self.repeat_btn=ttk.Checkbutton(row,text='单曲循环',variable=self.repeat,command=lambda:self.request('repeat',value=self.repeat.get()));self.repeat_btn.pack(side='left',padx=8)
        row=ttk.Frame(frame);row.pack(fill='x');ttk.Label(row,text='音量').pack(side='left');self.volume=tk.DoubleVar(value=70)
        self.vol=ttk.Scale(row,from_=0,to=100,variable=self.volume);self.vol.pack(side='left',fill='x',expand=True,padx=8);self.vol.bind('<ButtonRelease-1>',lambda e:self.request('volume',value=self.volume.get()/100));self.vol.bind('<KeyRelease>',lambda e:self.request('volume',value=self.volume.get()/100))
        self.export_btn=ttk.Button(frame,text='导出当前音轨 WAV',command=self.export_current);self.export_btn.pack(anchor='w',pady=(10,0))
        self.status=ttk.Label(frame,text='正在读取音轨……',wraplength=620);self.status.pack(anchor='w',pady=10)
        self.controls=[self.play,self.pause,self.repeat_btn,self.scale,self.vol,self.export_btn];self.set_enabled(False)
        db_path,cache=app.db_path,app.cache.root
        self.export_sources=(db_path,cache,app.index_path,app.master_dir)
        def work():
            try:
                with closing(connect(db_path)) as db:
                    self.session=ListenSession(db,cache,self.folder,rid)
                self.player=Player();self.player.call('volume',value=.7)
                r=self.player.call('open',path=str(self.session.track_file(1)));self.results.put(('initial',(list(self.session.tracks.values()),r)))
                while True:
                    cmd,args=self.commands.get()
                    if cmd=='quit':break
                    try:
                        if cmd=='track':
                            self.player.call('pause');path=self.session.track_file(args['number']);r=self.player.call('open',path=str(path));self.results.put(('track',(args['number'],r)))
                        elif cmd=='export':
                            dest=args['dest'];job=audio_job.new_job_path(dest)
                            try:
                                with closing(connect(db_path)) as db:
                                    report=audio_job.run_job(db,cache,job,rid,selected_track=args['track'],audition_plan=self.session.p)
                            except Exception as exc:report=dict(status='FAIL',error=str(exc),wav_count=0)
                            self.results.put(('export',(job,report)))
                        else:self.results.put(('status' if cmd=='status' else 'action',self.player.call(cmd,**args)))
                    except Exception as e:
                        if cmd=='export':self.results.put(('export',(args['dest'],dict(status='FAIL',error=str(e),wav_count=0))))
                        else:self.results.put(('status_error' if cmd=='status' else 'error',str(e)))
            except Exception as e:self.results.put(('fatal',str(e)))
            finally:
                if self.player:self.player.close()
                self.results.put(('closed',None))
        self.pending=True;threading.Thread(target=work,daemon=True).start();self.after(100,self.poll)
    def set_enabled(self,enabled):
        for w in self.controls:w.configure(state='normal' if enabled else 'disabled')
        self.combo.configure(state='readonly' if enabled else 'disabled')
    def request(self,cmd,**args):
        if self.pending or self.closing or not self.tracks:return
        if cmd=='status':
            if self.status_pending:return
            self.status_pending=True;self.last_poll=time.monotonic()
        else:self.pending=True
        if cmd=='track':self.set_enabled(False);self.status.configure(text='正在按需解码音轨……')
        self.commands.put((cmd,args))
    def export_current(self):
        if self.pending or self.closing or not self.current or self.app.exporting or self.app._loading:return
        # Never export a different track than the one actually loaded in the player.
        if self.combo.current()!=self.current-1:return
        track=dict(self.tracks[self.current-1]);dest=self.app.output_root
        try:
            for source in (*self.export_sources,self.app.db_path,self.app.cache.root,self.app.index_path,self.app.master_dir,self.folder,self.app.session):
                if source:separate(source,dest)
        except Exception as exc:messagebox.showwarning('无法导出音轨',str(exc),parent=self);return
        if not messagebox.askyesno('指定音轨导出确认',f"{track['resource']}\nTrack {track['track']:02} · {track['track_name']}\n只导出此音轨，保留原始编号、配套资源及中间文件。\n输出目录：{dest}",parent=self):return
        if self.pending or self.closing or self.app.exporting or self.app._loading or self.combo.current()!=self.current-1 or self.current!=track['track']:return
        self.app.exporting=True;self.track_exporting=True;self.pending=True;self.set_enabled(False)
        self.status.configure(text='正在导出当前音轨 WAV……');self.app.footer_var.set('正在导出指定音轨……')
        self.commands.put(('export',dict(dest=dest,track=track)))
    def select(self,event=None):
        i=self.combo.current()
        if i>=0:
            number=self.tracks[i]['track']
            if number!=self.current:self.request('track',number=number)
    def drag_start(self,event):self.dragging=True
    def drag_end(self,event):
        self.dragging=False;duration=float(self.scale.cget('to'))
        if duration>0:self.request('seek',fraction=max(0,min(1,self.position.get()/duration)))
    def render(self,r):
        d=max(float(r.get('duration',0)),.001);p=max(0,min(d,float(r.get('position',0))))
        if not self.dragging:self.scale.configure(to=d);self.position.set(p)
        def fmt(t):return f'{int(t)//60:02}:{int(t)%60:02}'
        self.time.configure(text=fmt(self.position.get() if self.dragging else p)+' / '+fmt(d))
        self.status.configure(text={'Playing':'播放中','Paused':'已暂停','Stopped':'播放结束' if r.get('ended') else '就绪'}.get(r.get('state'),'就绪'))
        t=self.tracks[self.current-1];self.info.configure(text=f"{t['sample_rate']:,} Hz · {t['channels']} 声道 · PCM 16 bit · {len(self.tracks)} 个音轨")
    def poll(self):
        try:
            while True:
                kind,data=self.results.get_nowait()
                if kind in ('status','status_error'):self.status_pending=False
                else:self.pending=False
                if kind=='closed':
                    if self.track_exporting:self.app.exporting=False;self.track_exporting=False
                    self.app.listen_window=None;self.destroy();return
                if kind=='export':
                    self.app.exporting=False;self.track_exporting=False
                    job,report=data;headline=f"指定音轨：{report['status']} · WAV {report.get('wav_count',0)} 个"
                    self.app.footer_var.set(headline)
                    if not self.closing:
                        self.set_enabled(True);self.status.configure(text=headline)
                        (messagebox.showinfo if report['status']=='PASS' else messagebox.showwarning)('指定音轨导出结果',headline+'\n'+str(job)+('\n'+report['error'] if report.get('error') else ''),parent=self)
                    continue
                if self.closing:continue
                if kind=='initial':
                    self.tracks,r=data;self.current=1;self.combo.configure(values=[f"Track {t['track']:02} · {t['track_name'] or t['resource']}" for t in self.tracks]);self.combo.current(0);self.set_enabled(True);self.render(r)
                elif kind=='track':self.current,r=data;self.combo.current(self.current-1);self.set_enabled(True);self.render(r)
                elif kind=='action':self.render(data)
                elif kind=='status':
                    if not self.pending:self.render(data)
                elif kind=='status_error':
                    self.status.configure(text='播放器错误：'+data);self.set_enabled(False);self.closing=True;self.commands.put(('quit',{}));messagebox.showerror('试听失败',data,parent=self)
                elif kind=='error':
                    if self.current:self.combo.current(self.current-1)
                    self.set_enabled(bool(self.current));messagebox.showerror('试听失败',data,parent=self)
                elif kind=='fatal':messagebox.showerror('试听失败',data,parent=self)
        except queue.Empty:pass
        if not self.closing and not self.pending and self.tracks and time.monotonic()-self.last_poll>=.25:self.request('status')
        self.after(50,self.poll)
    def close(self):
        if self.closing:return
        self.closing=True;self.set_enabled(False);self.status.configure(text='正在关闭试听，等待当前操作结束……');self.commands.put(('quit',{}))
