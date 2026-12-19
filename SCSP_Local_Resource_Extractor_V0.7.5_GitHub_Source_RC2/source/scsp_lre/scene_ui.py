"""Small scene-only settings dialog; no change to existing Canvas cards."""
import tkinter as tk
from tkinter import ttk, simpledialog

class SceneDialog(simpledialog.Dialog):
    def __init__(self,parent,summary):
        self.summary=summary
        super().__init__(parent,title='场景导出设置')
    def body(self,master):
        # Scope the light dialog styles locally; keep the main application's dark theme.
        bg=master.cget('background')
        style=ttk.Style(master)
        for kind in ('TLabel','TRadiobutton','TCheckbutton','TFrame'):
            name='SceneDialog.'+kind
            style.configure(name,background=bg,foreground='#000000')
            style.map(name,background=[('!disabled',bg),('disabled',bg)],
                      foreground=[('!disabled','#000000'),('disabled','#000000')])
        # Use the existing button face color, not a newly designed palette.
        face=style.lookup('TButton','background') or '#dcdad5'
        style.configure('SceneDialog.Summary.TLabel',background=face,foreground='#000000')
        style.map('SceneDialog.Summary.TLabel',background=[('!disabled',face),('disabled',face)],
                  foreground=[('!disabled','#000000'),('disabled','#000000')])
        # The app's TCheckbutton layout uses an image element, so changing
        # indicatorbackground cannot change its pixels. Install a separate
        # white image element only for this dialog; leave the main theme alone.
        self._install_light_checks(master,style)
        self.fmt=tk.StringVar(master,value='unity')
        self.allow=tk.BooleanVar(master,value=False)
        ttk.Label(master,style="SceneDialog.Summary.TLabel",text=self.summary,wraplength=530,justify='left').pack(anchor='w',pady=(0,12))
        ttk.Label(master,style="SceneDialog.TLabel",text='场景导出格式').pack(anchor='w')
        first=ttk.Radiobutton(master,style="SceneDialog.TRadiobutton",text='Unity 工程（场景及资源）',variable=self.fmt,value='unity')
        first.pack(anchor='w',pady=3)
        ttk.Radiobutton(master,style="SceneDialog.TRadiobutton",text='单个 FBX（模型与贴图）',variable=self.fmt,value='fbx').pack(anchor='w',pady=3)
        ttk.Checkbutton(master,style="SceneDialog.TCheckbutton",text='允许带依赖缺项导出（不允许缺失场景根资源）',variable=self.allow).pack(anchor='w',pady=8)
        ttk.Label(master,style="SceneDialog.TLabel",text='每个场景独立目录；仅使用已校验的本地资源。\nUnity 工程需要 AssetRipper 2.0.0。FBX 不包含动态演出。',wraplength=530,justify='left').pack(anchor='w')
        return first
    @staticmethod
    def _install_light_checks(master,style):
        root=master._root()
        element='SCSP.SceneDialog.Check.indicator'
        theme=style.theme_use()
        # The theme element outlives a dialog. Keep PhotoImage references on
        # the Tk root, not the transient dialog, for repeated open/close.
        images=getattr(root,'_scene_dialog_check_images',None)
        if images is None:
            images=root._scene_dialog_check_images={}
        if theme not in images:
            scale=max(1,round(float(master.tk.call('tk','scaling'))/1.333))
            size=16*scale
            def indicator(selected):
                im=tk.PhotoImage(master=root,width=size,height=size)
                im.put('#8994a2',to=(0,0,size,size))
                im.put('#ffffff',to=(scale,scale,size-scale,size-scale))
                if selected:
                    for x,y in [(3,8),(4,9),(5,10),(6,11),(7,10),(8,9),(9,8),(10,7),(11,6),(12,5)]:
                        im.put('#000000',to=(x*scale,y*scale,min(size,(x+2)*scale),min(size,(y+2)*scale)))
                return im
            images[theme]=(indicator(False),indicator(True))
        unchecked,checked=images[theme]
        if element not in style.element_names():
            style.element_create(element,'image',unchecked,('selected',checked),sticky='w')
        def replace_indicator(layout):
            return [(element if name.endswith('.indicator') else name,
                     {**opts,**({'children':replace_indicator(opts['children'])} if 'children' in opts else {})})
                    for name,opts in layout]
        style.layout('SceneDialog.TCheckbutton',replace_indicator(style.layout('TCheckbutton')))
    def buttonbox(self):
        box=ttk.Frame(self,style="SceneDialog.TFrame")
        ttk.Button(box,text='开始导出',command=self.ok).pack(side='left',padx=8,pady=8)
        ttk.Button(box,text='取消',command=self.cancel).pack(side='left',padx=8,pady=8)
        self.bind('<Return>',self.ok);self.bind('<Escape>',self.cancel)
        box.pack()
    def apply(self):
        self.result=(self.fmt.get(),self.allow.get())
