"""Song-only settings; explicit positions and optional native mouth selection."""
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox

class SongDialog(simpledialog.Dialog):
    def __init__(self,parent,song,cover=None):
        self.song=song;self.cover=cover
        super().__init__(parent,title='歌曲动作导出设置')
    def body(self,master):
        bg=master.cget('background');style=ttk.Style(master)
        style.configure('SongDialog.TLabel',background=bg,foreground='#000000')
        style.map('SongDialog.TLabel',foreground=[('!disabled','#000000'),('disabled','#000000')])
        def check(parent,text,var):
            return tk.Checkbutton(parent,text=text,variable=var,bg=bg,fg='#000000',activebackground=bg,activeforeground='#000000',selectcolor='#ffffff',highlightthickness=0)
        def label(text):ttk.Label(master,text=text,style='SongDialog.TLabel',wraplength=620,justify='left').pack(anchor='w',pady=3)
        if self.cover:ttk.Label(master,image=self.cover,style='SongDialog.TLabel').pack(anchor='w')
        s=self.song;label((s.get('title') or s['code'])+' · '+s['code']+'\n身体模式：'+{'numbered':'独立站位','shared':'共享身体','single':'无编号'}.get(s['mode'],s['mode']))
        form=s.get('formation',{});members=form.get('members',[])
        if members:label('主数据成员配置（未验证动作槽绑定）：'+', '.join(f"{m['position']}:{m.get('name') or m.get('character_id')}" for m in members))
        else:label('未提供已核验来源的成员配置；按实际动作站位选择。')
        self.slot_vars={}
        if s['mode']!='single':
            label('选择站位（默认全部）');row=tk.Frame(master,bg=bg);row.pack(anchor='w')
            for i,n in enumerate(s['slots']):
                v=tk.BooleanVar(master,value=True);self.slot_vars[n]=v;check(row,f'{n:02d}',v).grid(row=i//8,column=i%8,sticky='w')
        self.vars={}
        for key,title in [('merge_roots','合并身体动作与根位移'),('expression','提取表情 JSON'),('camera','提取相机资源'),('timeline','提取 Unit、Sequence 和 Timeline')]:
            v=tk.BooleanVar(master,value=True);self.vars[key]=v;check(master,title,v).pack(anchor='w')
        detail=s.get('plan',{}).get('detail',{});self.mouth_vars={}
        candidates=detail.get('mouth_candidates',[])
        if candidates:
            label('口型 .asset 候选（默认全选，实际结构校验后导出 JSON）')
            row=tk.Frame(master,bg=bg);row.pack(anchor='w')
            for i,c in enumerate(candidates):
                v=tk.BooleanVar(master,value=True);self.mouth_vars[c['id']]=v;check(row,c['name'],v).grid(row=i//3,column=i%3,sticky='w')
        if detail.get('missing_companions'):label('索引配套缺项：'+', '.join(detail['missing_companions']))
        label('保留所有原始资源及中间文件。缺项/不兼容根位移不猜配；不转换 Generic，不导出歌曲 WAV 或场景。')
    def validate(self):
        if self.slot_vars and not any(v.get() for v in self.slot_vars.values()):
            messagebox.showwarning('站位选择','至少选择一个站位。',parent=self);return False
        return True
    def apply(self):
        self.result=dict(slots=[n for n,v in self.slot_vars.items() if v.get()] if self.slot_vars else None,
            mouth_ids=[rid for rid,v in self.mouth_vars.items() if v.get()],**{k:v.get() for k,v in self.vars.items()})
