"""Non-modal current-outfit panel. Existing card clicks/checkboxes remain independent."""
import tkinter as tk
from tkinter import ttk,messagebox
from . import ui_layout as theme
from .outfit import LABELS
from .accessory_categories import accessory_category_label

class OutfitWindow:
    def __init__(self,app):
        self.app=app;self.win=tk.Toplevel(app);self.win.title('当前搭配 / 模型变体');self.win.configure(bg=theme.PANEL);self.win.geometry('740x470');self.win.minsize(560,360)
        self.win.protocol('WM_DELETE_WINDOW',self.close)
        root=ttk.Frame(self.win,padding=10);root.pack(fill='both',expand=True)
        self.title=ttk.Label(root);self.title.pack(anchor='w')
        ttk.Label(root,text='返回主窗口，点击装扮或套装封面，再点击「加入当前搭配」。',wraplength=520).pack(anchor='w',pady=5)
        area=ttk.Frame(root);area.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(area,columns=('kind','name','model'),show='headings',selectmode='browse',height=8)
        for c,l,w in [('kind','部件',80),('name','装扮名称 / ID',220),('model','当前模型',300)]:self.tree.heading(c,text=l);self.tree.column(c,width=w,minwidth=60)
        scroll=ttk.Scrollbar(area,orient='vertical',command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');self.tree.pack(fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.show_variant)
        ttk.Label(root,text='模型变体（选中上方部件后切换）').pack(anchor='w',pady=(8,2))
        self.variant=ttk.Combobox(root,state='readonly',style='Filter.TCombobox');self.variant.pack(fill='x');self.variant.bind('<<ComboboxSelected>>',self.change_variant)
        self.note=ttk.Label(root,wraplength=520);self.note.pack(anchor='w',pady=4)
        self.head=tk.BooleanVar(value=True);ttk.Checkbutton(root,text='搭配导出时包含 Head',variable=self.head).pack(anchor='w')
        buttons=ttk.Frame(root);buttons.pack(fill='x',pady=(5,0))
        ttk.Button(buttons,text='移除所选部件',command=self.remove).pack(side='left');ttk.Button(buttons,text='清空搭配',command=self.clear).pack(side='left',padx=5)
        self.export=ttk.Button(buttons,text='导出当前搭配 FBX',style='Accent.TButton',command=self.do_export);self.export.pack(side='right')
        self.keys={};self.variant_ids=[];self.refresh()
    def close(self):self.app.outfit_window=None;self.win.destroy()
    def refresh(self):
        state=self.app.outfit;old=self.keys.get(self.tree.selection()[0]) if self.tree.selection() else None
        self.title.configure(text='当前搭配 · '+(f'{state.owner} {self.app.characters.get(state.owner,"")}' if state.owner else '尚未选择角色')+f' · {len(state.parts)} 个部件')
        for iid in self.tree.get_children():self.tree.delete(iid)
        self.keys={}
        for i,(key,p) in enumerate(state.parts.items()):
            iid=str(i);self.keys[iid]=key;chosen=next((e['name'] for e in p['candidates'] if e['id']==p['selected']),'无可用 Prefab')
            part_label=accessory_category_label(p['record']) if key[0]=='accessory' else LABELS[key[0]]
            self.tree.insert('', 'end',iid=iid,values=(part_label,p['title']+' · '+key[1],chosen))
        match=next((i for i,k in self.keys.items() if k==old),next(iter(self.keys),None))
        if match is not None:self.tree.selection_set(match);self.tree.see(match)
        self.show_variant();self.app._refresh_outfit_controls()
        self.note.configure(text=('存在未匹配部件，请检查或清空后重新搭配。' if state.issues else '按部件导出 FBX，不合并模型；纯贴图外观资源暂不支持。'))
        self.export.configure(state='normal' if state.parts and not state.issues and all(p['selected'] for p in state.parts.values()) else 'disabled')
    def current_key(self):return self.keys.get(self.tree.selection()[0]) if self.tree.selection() else None
    def show_variant(self,event=None):
        part=self.app.outfit.parts.get(self.current_key());c=part['candidates'] if part else [];self.variant_ids=[e['id'] for e in c]
        # Disambiguate duplicate basenames with their full index paths.
        names=[e['name'] if sum(x['name']==e['name'] for x in c)==1 else e['id'] for e in c]
        self.variant.configure(values=names,state='readonly' if c else 'disabled');self.variant.set('')
        if part and part['selected'] in self.variant_ids:self.variant.current(self.variant_ids.index(part['selected']))
    def change_variant(self,event=None):
        i=self.variant.current();key=self.current_key()
        if key is not None and 0<=i<len(self.variant_ids):self.app.outfit.choose(key,self.variant_ids[i]);self.refresh()
    def remove(self):
        key=self.current_key()
        if key is not None:self.app.outfit.remove(key);self.refresh()
    def clear(self):self.app.outfit.clear();self.refresh()
    def do_export(self):
        try:
            if not self.app.db:raise ValueError('请先导入数据。')
            items=self.app.outfit.export_items(self.app.db,self.head.get())
        except ValueError as exc:messagebox.showwarning('当前搭配',str(exc),parent=self.win);return
        self.app._export_fbx(items)
