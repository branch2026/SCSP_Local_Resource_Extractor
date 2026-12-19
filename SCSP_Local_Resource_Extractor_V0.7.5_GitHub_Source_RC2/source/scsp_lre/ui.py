"""V0.3.0 semantic libraries on the existing Canvas GUI."""
from __future__ import annotations
import io, json, os, queue, shutil, tempfile, threading, uuid, subprocess, sys, time
from datetime import datetime
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from .preview_cache import PreviewCache
from .image_viewer import LatestImageLoader, snapshot as image_sequence
from .native_image_viewer import create_image_viewer
from pathlib import Path
from contextlib import closing
from tkinter import filedialog, messagebox
from . import ui_layout as base
from .canvas_cards import CanvasCard
from .catalog_db import build
from .import_cache import cached_import
from .paged_query import QueryItems, count as query_count, sorted_resource_ids, sorted_image_ids
from .image_categories import ALL_IMAGES, IMAGE_CATEGORIES, build_image_groups, image_choices, image_subtype
from . import semantic
from .music_cover import candidates as music_cover_candidates, song_request
from .music_names import load_for_session as load_music_names
from .outfit import Outfit,set_cover
from .accessory_categories import ACCESSORY_CATEGORIES, accessory_category_label
from .outfit_ui import OutfitWindow
from .set_preview import compose as compose_set_preview
from math import ceil
from .integration import connect,metadata,rows,references,icon,payload,item_key,cache_status,META_CATEGORIES,portrait_catalog,cover_info
from .cache_engine import read_resource,image_bytes,export_job,separate,write_new
from .core import safe_name, classify_type
from . import __version__ as APP_VERSION
base.APP_VERSION=APP_VERSION

def release_settings():
    p=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'SCSP_Local_Resource_Extractor_V0_3_0'/'settings.json'
    p.parent.mkdir(parents=True,exist_ok=True);return p
base.user_config_path=release_settings


def _new_fbx_batch_path(destination):
    """Return a standalone timestamped export directory, never a shared batch parent."""
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    candidate=Path(destination)/f'fbx-batch-{stamp}'
    suffix=2
    while candidate.exists():
        candidate=Path(destination)/f'fbx-batch-{stamp}_{suffix:02d}'
        suffix+=1
    return candidate


def _write_fbx_failure_report(job,report):
    try:
        job=Path(job)
        job.mkdir(parents=True,exist_ok=True)
        target=job/'fbx-job-report.json'
        if not target.exists():
            write_new(target,json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    except Exception as exc:
        report['report_write_error']=f'{type(exc).__name__}: {exc}'


def _fbx_batch_result(title,report,job):
    return {'title':title,'status':report.get('status','FAIL'),'fbx_count':int(report.get('fbx_count',0) or 0),
            'path':str(job),'error':report.get('error') or report.get('message') or report.get('report_write_error')}


def cache_storage_path():
    # Shared cache folder; v028 catalog revision rebuilds incompatible databases; thumbnails remain compatible.
    return release_settings().parent.parent/'SCSP_Local_Resource_Extractor_V0_2_2'


class App(base.App):
    def __init__(self):
        self.image_groups={};self.official_music_names={};self.index_snapshot=None;self.db_path=None;self.db=None;self.session=None;self.master_dir=None;self.index_path=None
        self.events=queue.Queue();self.generation=0;self.filter_seq=0;self.exporting=False;self.filter_busy=False;self.pending_filter=None;self.closing=False
        self.session=Path(tempfile.mkdtemp(prefix='scsp-lre-v030-'))
        self.free_cards=[];self.wheel_after=None;self.wheel_target=None;self.card_created=0;self.card_reused=0;self.photo_cache=OrderedDict();self.virtual_after=None;self.columns=3;self.window_range=None;self.active_card_keys=set();self.image_cache=PreviewCache(disk_folder=cache_storage_path()/"thumbnails");self.preview_errors=set();self.status_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="scsp-status")
        self.page_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='scsp-page');self.page_busy=False;self.page_cache=OrderedDict();self.page_failed=None
        self.preview_waiting={};self.preview_running=set();self.visible_card_keys=set();self.last_visible_row=0;self.scroll_direction=1
        self.status_waiting={};self.status_running=False;self.status_cache=OrderedDict();self.photo_epoch=None;self.scaled_cache=OrderedDict();self.photo_sizes={};self.photo_bytes=0
        self.outfit=Outfit();self.outfit_window=None;self.listen_window=None
        self.image_viewer=None;self.image_loader=None
        super().__init__();self._events_after=self.after(8 if self.preview_pending or self.page_busy or not self.events.empty() else 40,self._poll_events)
    def _read_settings(self):
        # Only cache/output preferences persist. No silent index or master reload.
        return {k:v for k,v in super()._read_settings().items() if k in ('cache_root','output_root')}
    def _save_settings(self):
        try:self.config_path.write_text(json.dumps({'cache_root':str(self.cache.root or ''),'output_root':str(self.output_root)},ensure_ascii=False,indent=2),encoding='utf-8')
        except OSError as e:self.footer_var.set('设置保存失败：'+str(e))
    def _load_default_data(self):
        self._update_status();self._update_category_labels();self._render_empty()
    def _build_ui(self):
        super()._build_ui()
        # Keep the original layout, combine the two unrelated import buttons into one.
        def walk(w):
            for c in w.winfo_children():
                try:t=c.cget('text')
                except Exception:t=None
                if t=='装扮数据':c.configure(text='导入主数据目录')
                elif t=='角色名称':c.destroy();continue
                walk(c)
        walk(self)
        self.include_set_head_var=base.tk.BooleanVar(value=True)
        self.include_set_head_check=base.ttk.Checkbutton(self.right,text='套装导出时包含 Head',variable=self.include_set_head_var)
        self.fbx_current_btn=base.ttk.Button(self.right,text='导出当前人物部件 FBX',command=self._fbx_current,style='Accent.TButton')
        self.fbx_current_btn.pack(fill='x',pady=(5,0))
        self.fbx_selected_btn=base.ttk.Button(self.right,text='导出已选人物部件 FBX',command=self._fbx_selected)
        self.fbx_selected_btn.pack(fill='x',pady=(5,0))
        self._refresh_set_head_option()
        self.outfit_controls=base.ttk.Frame(self.right)
        self.outfit_add=base.ttk.Button(self.outfit_controls,text="加入当前搭配",command=self._add_outfit_current)
        self.outfit_add.pack(side="left",fill="x",expand=True)
        self.outfit_open=base.ttk.Button(self.outfit_controls,text="当前搭配 (0)",command=self._open_outfit)
        self.outfit_open.pack(side="left",fill="x",expand=True,padx=(4,0))
        self._refresh_outfit_controls()
        self.scene_controls=base.ttk.Frame(self.right)
        base.ttk.Button(self.scene_controls,text='导出当前场景',command=self._scene_current,style='Accent.TButton').pack(fill='x')
        base.ttk.Button(self.scene_controls,text='导出已选场景',command=self._scene_selected).pack(fill='x',pady=(5,0))
        self.motion_controls=base.ttk.Frame(self.right)
        base.ttk.Button(self.motion_controls,text='导出当前动作 anim',command=self._motion_current,style='Accent.TButton').pack(fill='x')
        base.ttk.Button(self.motion_controls,text='导出已选动作 anim',command=self._motion_selected).pack(fill='x',pady=(5,0))
        self.mouth_controls=base.ttk.Frame(self.right)
        base.ttk.Button(self.mouth_controls,text='导出当前口型 JSON',command=lambda:self._export_motions([self.current_item] if self.current_item else [],mouth_assets=True),style='Accent.TButton').pack(fill='x')
        base.ttk.Button(self.mouth_controls,text='导出已选口型 JSON',command=lambda:self._export_motions(list(self.selected.values()),mouth_assets=True)).pack(fill='x',pady=(5,0))
        self.song_controls=base.ttk.Frame(self.right)
        base.ttk.Button(self.song_controls,text="导出当前歌曲动作",command=self._song_current,style="Accent.TButton").pack(fill="x")
        base.ttk.Button(self.song_controls,text="导出已选歌曲动作",command=self._song_selected).pack(fill="x",pady=(5,0))
        self.listen_btn=base.ttk.Button(self.right,text="试听当前音频",command=self._listen_current,style="Accent.TButton")
        self.audio_controls=base.ttk.Frame(self.right)
        base.ttk.Button(self.audio_controls,text='导出当前音频 WAV',command=self._audio_current,style='Accent.TButton').pack(fill='x')
        base.ttk.Button(self.audio_controls,text='导出已选音频 WAV',command=self._audio_selected).pack(fill='x',pady=(5,0))
        self.image_controls=base.ttk.Frame(self.right)
        base.ttk.Button(self.image_controls,text='导出当前图片 PNG',command=lambda:self._export_images([self.current_item] if self.current_item else []),style='Accent.TButton').pack(fill='x')
        base.ttk.Button(self.image_controls,text='导出已选图片 PNG',command=lambda:self._export_images(list(self.selected.values()))).pack(fill='x',pady=(5,0))
        self._refresh_scene_controls()
        # Extra filter bar appears only in new semantic libraries. Original toolbar remains unchanged.
        content=self.canvas.master;center=content.master
        content.grid_configure(row=2);center.grid_rowconfigure(1,weight=0);center.grid_rowconfigure(2,weight=1)
        self.semantic_bar=base.tk.Frame(center,bg=base.PANEL,padx=10,pady=5)
        self.semantic_bar.grid(row=1,column=0,sticky='ew',pady=(0,6));self.semantic_bar.grid_remove()
        base.tk.Label(self.semantic_bar,text='细分分类',bg=base.PANEL,fg=base.TEXT).pack(side='left',padx=(0,8))
        self.semantic_var=base.tk.StringVar(value='全部细分分类');self.semantic_choice={}
        self.semantic_combo=base.ttk.Combobox(self.semantic_bar,textvariable=self.semantic_var,state='readonly',width=32,style='Filter.TCombobox')
        self.semantic_combo.pack(side='left');self.semantic_combo.bind('<<ComboboxSelected>>',lambda e:self._apply_filters())
        base.tk.Label(self.semantic_bar,text='角色筛选依据：索引名称候选（未知归属不匹配）',bg=base.PANEL,fg=base.MUTED).pack(side='left',padx=10)
        self.accessory_bar=base.tk.Frame(center,bg=base.PANEL,padx=10,pady=5)
        self.accessory_bar.grid(row=1,column=0,sticky='ew',pady=(0,6));self.accessory_bar.grid_remove()
        base.tk.Label(self.accessory_bar,text='饰品种类',bg=base.PANEL,fg=base.TEXT).pack(side='left',padx=(0,8))
        self.accessory_subtype_var=base.tk.StringVar(value='所有饰品种类')
        self.accessory_subtype_choice={'所有饰品种类':''}
        self.accessory_subtype_combo=base.ttk.Combobox(self.accessory_bar,textvariable=self.accessory_subtype_var,state='readonly',width=24,style='Filter.TCombobox')
        self.accessory_subtype_combo.pack(side='left')
        self.accessory_subtype_combo.bind('<<ComboboxSelected>>',lambda e:self._apply_filters())
        base.tk.Label(self.accessory_bar,text='按官方主数据饰品 subtype 分类；未识别类型归入其他饰品。',bg=base.PANEL,fg=base.MUTED).pack(side='left',padx=10)
        self.image_subtype_var=base.tk.StringVar(value=ALL_IMAGES)
        self.image_subtype_choice=image_choices(self.image_groups)
        self._build_all_filters()
        self.wheel_tag='SCSPWheel'+str(id(self))
        for event in ('<MouseWheel>','<Button-4>','<Button-5>'):self.bind_class(self.wheel_tag,event,self._route_wheel)
        self._register_wheel(self)
        self.canvas.configure(yscrollincrement=1)
        self.canvas.bind("<Button-1>",self._canvas_click)
        self.canvas.bind("<Double-Button-1>",self._canvas_double_click)
        self.scrollbar.configure(command=self._scrollbar_move)
    def _build_all_filters(self):
        tk,ttk=base.tk,base.ttk
        self.toolbar=self.search_entry.master
        self.toolbar_original=[(w,dict(w.pack_info())) for w in self.toolbar.pack_slaves()]
        self.all_filter_row=tk.Frame(self.toolbar,bg=base.PANEL)
        self.all_category_var=tk.StringVar(value='所有分类');self.all_type_var=tk.StringVar(value='所有文件类型');self.all_sort_var=tk.StringVar(value='名称排序')
        self.all_category_choice={'所有分类':''};self.all_type_choice={'所有文件类型':''}
        self.all_category_combo=ttk.Combobox(self.all_filter_row,textvariable=self.all_category_var,state='readonly',width=1,style='Filter.TCombobox')
        self.all_owner_combo=ttk.Combobox(self.all_filter_row,textvariable=self.character_var,state='readonly',width=1,style='Filter.TCombobox',values=['所有角色编号'])
        self.all_type_combo=ttk.Combobox(self.all_filter_row,textvariable=self.all_type_var,state='readonly',width=1,style='Filter.TCombobox')
        self.all_sort_combo=ttk.Combobox(self.all_filter_row,textvariable=self.all_sort_var,state='readonly',width=1,style='Filter.TCombobox',values=['名称排序','体积从大到小'])
        self.all_combos=(self.all_category_combo,self.all_owner_combo,self.all_type_combo,self.all_sort_combo)
        for i,w in enumerate(self.all_combos):
            self.all_filter_row.grid_columnconfigure(i,weight=1,uniform='allfilter');w.grid(row=0,column=i,sticky='ew',padx=(0,5) if i<3 else 0)
            w.bind('<<ComboboxSelected>>',lambda e:self._schedule_filter())
        self.all_layout_active=False;self._refresh_all_choices();self._refresh_all_layout()

    def _refresh_all_choices(self):
        counts=(self.index or {}).get('semantic_counts',{})
        self.all_category_choice={'所有分类':''}
        for key,(label,_) in semantic.tax.CATEGORY_INFO.items():self.all_category_choice[f'{label} · {counts.get(key,0):,}']=key
        self.all_type_choice={'所有文件类型':''}
        if self.db:
            for kind,n in self.db.execute('SELECT type,count(*) FROM resource GROUP BY type ORDER BY type COLLATE NOCASE,type'):
                self.all_type_choice[f'{kind} · {n:,}']=kind
        self.all_category_combo.configure(values=list(self.all_category_choice));self.all_type_combo.configure(values=list(self.all_type_choice))
        self.all_category_var.set('所有分类');self.all_type_var.set('所有文件类型')

    def _refresh_all_layout(self):
        active=self.category=='all'
        if self.character_var.get() in ('全部角色','所有角色编号'):
            self.character_var.set('所有角色编号' if active else '全部角色')
        self._refresh_image_filter()
        if active==self.all_layout_active:return
        self.all_layout_active=active
        if active:
            self.right.pack_propagate(False);self.right.configure(width=300);self.detail_text.configure(height=1)
            for w,_ in self.toolbar_original:w.pack_forget()
            self.search_entry.grid(row=0,column=0,columnspan=3,sticky='ew',pady=(0,6))
            self.all_filter_row.grid(row=1,column=0,columnspan=3,sticky='ew',pady=(0,6))
            controls=[w for w,_ in self.toolbar_original if w not in (self.search_entry,self.character_combo)]
            controls=controls[:3]+list(reversed(controls[3:]))
            for i,w in enumerate(controls):w.grid(row=2+i//3,column=i%3,sticky='ew',padx=2,pady=2)
            for i in range(3):self.toolbar.grid_columnconfigure(i,weight=1,uniform='allcontrols')
        else:
            self.right.pack_propagate(True);self.detail_text.configure(height=18)
            for w,_ in self.toolbar_original:w.grid_forget()
            self.all_filter_row.grid_remove()
            for i in range(3):self.toolbar.grid_columnconfigure(i,weight=0,uniform='')
            for w,opts in self.toolbar_original:w.pack(**opts)

    def _register_wheel(self,widget):
        tags=widget.bindtags()
        if self.wheel_tag not in tags:widget.bindtags((self.wheel_tag,*tags))
        for child in widget.winfo_children():self._register_wheel(child)
    @staticmethod
    def _within(widget,parent):
        while widget is not None:
            if widget==parent:return True
            widget=getattr(widget,'master',None)
        return False
    def _route_wheel(self,event):
        # Windows may dispatch wheel to focus rather than hover. Route by pointer.
        try:target=self.winfo_containing(event.x_root,event.y_root)
        except (KeyError,base.tk.TclError):return None # native combobox popup
        if target is None:return 'break'
        delta=getattr(event,'delta',0);num=getattr(event,'num',None)
        step=-1 if num==4 else 1 if num==5 else -max(1,abs(int(delta/120))) if delta>0 else max(1,abs(int(delta/120))) if delta<0 else 0
        if not step:return 'break'
        if not (self._within(target,self.canvas) or self._within(target,self.scrollbar)):self._stop_wheel()
        if self._within(target,self.sidebar_outer):self.sidebar_canvas.yview_scroll(step*3,'units')
        elif self._within(target,self.canvas) or self._within(target,self.scrollbar):
            self._smooth_wheel(84*step if num in (4,5) else -84*delta/120)
        elif self._within(target,self.right):self.detail_text.yview_scroll(step*3,'units')
        elif target in (self.character_combo,self.semantic_combo,self.accessory_subtype_combo,*self.all_combos):
            values=target.cget('values');i=target.current()
            if values:
                target.current(max(0,min(len(values)-1,i+step)));target.event_generate('<<ComboboxSelected>>')
        return 'break'
    ROW_HEIGHT=250
    def _stop_wheel(self):
        if self.wheel_after is not None:self.after_cancel(self.wheel_after);self.wheel_after=None
        self.wheel_target=None
    def _scrollbar_move(self,*args):
        self._stop_wheel()
        if len(args)==3 and args[0]=='scroll' and args[2]=='units':self.canvas.yview_scroll(int(args[1])*28,'units')
        else:self.canvas.yview(*args)
    def _scroll_extent(self):
        return max(self.canvas.winfo_height(),ceil(len(self.filtered_items)/self.columns)*self.ROW_HEIGHT,1)
    def _smooth_wheel(self,pixels):
        if not self.filtered_items:return
        current=max(0,self.canvas.canvasy(0));limit=max(0,self._scroll_extent()-self.canvas.winfo_height())
        target=current if self.wheel_target is None else self.wheel_target
        # Reverse from the displayed position, never from a pending opposite target.
        if (target-current)*pixels<0:
            self._stop_wheel();target=current
        # Bound accumulated animation debt during a long sequence of wheel input.
        target=current+max(-3*self.ROW_HEIGHT,min(3*self.ROW_HEIGHT,target-current+pixels))
        self.wheel_target=max(0,min(limit,target))
        if self.wheel_after is None:self._wheel_tick()
    def _wheel_tick(self):
        self.wheel_after=None
        if self.wheel_target is None or self.closing:return
        current=self.canvas.canvasy(0);distance=self.wheel_target-current
        next_y=self.wheel_target if abs(distance)<=2 else current+distance*.48
        self.canvas.yview_moveto(next_y/self._scroll_extent())
        if abs(distance)<=2:self.wheel_target=None
        else:self.wheel_after=self.after(16,self._wheel_tick)
    def _resize_resource_canvas(self,event):
        if self.empty_item is not None:self.canvas.coords(self.empty_item,event.width/2,100)
        if self.filtered_items:
            cols=self._grid_columns()
            if cols!=self.columns:
                self._stop_wheel();y=max(0,self.canvas.canvasy(0));first=int(y//self.ROW_HEIGHT)*self.columns
                offset=y%self.ROW_HEIGHT;self.columns=cols;self.window_range=None;self._update_scrollregion()
                self.canvas.yview_moveto((first//cols*self.ROW_HEIGHT+offset)/self._scroll_extent())
            else:self._update_scrollregion()
            self._queue_virtual()
    def _update_scrollregion(self):
        self.canvas.configure(scrollregion=(0,0,max(1,self.canvas.winfo_width()),self._scroll_extent()))
    def _on_canvas_scroll(self,*args):
        self.scrollbar.set(*args)
        if self.filtered_items:self._queue_virtual()
    def _queue_virtual(self):
        if self.virtual_after is None and not self.closing:self.virtual_after=self.after_idle(self._render_window)
    def _render_window(self):
        self.virtual_after=None
        if not self.filtered_items or not self.db or self.filter_busy:return
        total=len(self.filtered_items);visible=max(0,int(self.canvas.canvasy(0)//self.ROW_HEIGHT));bottom=int(self.canvas.canvasy(self.canvas.winfo_height())//self.ROW_HEIGHT)+1
        total_rows=ceil(total/self.columns)
        span=ceil(self.canvas.winfo_height()/self.ROW_HEIGHT)+5
        # Shift in two-row blocks to keep a stable buffer in both directions.
        first=min(max(0,((visible-2)//2)*2),max(0,total_rows-span));last=min(total_rows,first+span)
        start=first*self.columns;end=min(total,last*self.columns);window=(start,end,self.columns)
        width=max(1,self.canvas.winfo_width());geometry=(window,width)
        if getattr(self,'window_geometry',None)==geometry:
            self._prioritize_window(visible,bottom,first);return
        unchanged=self.window_range==window
        items=[self.card_widgets[k]['item'] for k in self.window_keys] if unchanged else self._window_items(start,end)
        if items is None:return
        self.window_range=window;self.window_geometry=geometry
        self.window_keys=[it['key'] for it in items];keys=set(self.window_keys);self.active_card_keys=keys
        self._prioritize_window(visible,bottom,first)
        for k in list(self.card_widgets):
            if k not in keys:
                slot=self.card_widgets.pop(k)['slot'];slot.hide();self.free_cards.append(slot)
        order=sorted(range(len(items)),key=lambda i:0 if visible<=first+i//self.columns<bottom else 1)
        fresh=[]
        for i in order:
            item=items[i];key=item['key']
            if key not in self.card_widgets:
                rid=item.get('icon_entry')
                if self.free_cards:slot=self.free_cards.pop();self.card_reused+=1
                else:slot=CanvasCard(self.canvas);self.card_created+=1
                status='角色资料' if item['kind']=='character' else self._status_text(item)
                placeholder='正在读取预览…' if rid else '无图标映射' if item['kind'] in ('wardrobe','set','character') else '暂无图片预览'
                slot.bind_item(item,key in self.selected,status,placeholder)
                self.card_widgets[key]={'item':item,'slot':slot};fresh.append(item)
                if rid:self._request_preview(rid,key,'card')
                elif item['kind'] in ('wardrobe','set','character'):self._log_preview_issue(key,item.get('cover_info',{}).get('source','no_icon_mapping'),None)
            row,col=divmod(i,self.columns);left=col*width//self.columns;right=(col+1)*width//self.columns
            w=self.card_widgets[key];pos=(left+6,(first+row)*self.ROW_HEIGHT+6,max(1,right-left-12),self.ROW_HEIGHT-12)
            w['slot'].place(*pos);w['position']=pos
        # Keep only a small spare pool when the window shrinks.
        while len(self.free_cards)>self.columns*2:self.free_cards.pop().destroy()
        self.rendered=len(self.card_widgets)
        if fresh:self._request_status_batch(fresh)
        self._pump_preview()
    def _prioritize_window(self,visible,bottom,first):
        if visible!=self.last_visible_row:self.scroll_direction=1 if visible>self.last_visible_row else -1
        self.last_visible_row=visible
        self.visible_card_keys=set(self.window_keys[max(0,(visible-first)*self.columns):max(0,(bottom-first)*self.columns)])
        self._prune_previews();self._pump_preview()
    def _window_items(self,start,end):
        epoch=(self.generation,self.filter_seq)
        for token in reversed(self.page_cache):
            cached_epoch,lo=token;items=self.page_cache[token]
            if cached_epoch==epoch and lo<=start and end<=lo+len(items):
                self.page_cache.move_to_end(token);return items[start-lo:end-lo]
        request=(epoch,start,end)
        if self.page_failed==request or self.page_busy:return None
        self.page_busy=True;source=self.filtered_items;path=self.db_path
        self.visible_card_keys=set()
        lo=max(0,(start//128)*128-64);hi=min(len(source),max(end+64,lo+256))
        spec=(source.category,source.owner,source.query,len(source),source.options,source.ordered_ids) if isinstance(source,QueryItems) else None
        def worker():
            try:
                with closing(connect(path)) as db:
                    if spec:
                        category,owner,q,n,options,ordered_ids=spec;items=QueryItems(db,category,owner,q,n,self._make_item,ordered_ids=ordered_ids,**options)[lo:hi]
                    else:items=[dict(it) for it in source[lo:hi]]
                    owners=[it['character'] for it in items if it['kind']=='character']
                    portraits=portrait_catalog(db,owners) if owners else {}
                    music=music_cover_candidates(db,[it['record'] for it in items if it['kind']=='resource']+[song_spec for it in items if it['kind']=='song' and (song_spec:=song_request(it['record']))])
                    for it in items:
                        it['icon_entry'],it['cover_info']=self._item_cover(db,it,portraits,music)
                self.events.put(('page',(request,lo,items,None)))
            except Exception as exc:self.events.put(('page',(request,lo,[],str(exc))))
        self.page_executor.submit(worker);return None
    def _finish_page(self,request,lo,items,error):
        self.page_busy=False
        if request[0]!=(self.generation,self.filter_seq):
            if self.filtered_items:self._queue_virtual()
            return
        if error:self.page_failed=request;self.footer_var.set('资源分页查询失败：'+error)
        else:
            token=(request[0],lo);self.page_cache[token]=items;self.page_cache.move_to_end(token)
            while len(self.page_cache)>8:self.page_cache.popitem(last=False)
            self.page_failed=None
        self._queue_virtual()
    def _clear_card_host(self):
        self._stop_wheel();self.window_range=None;self.window_geometry=None;self.host_geometry=None;self.window_keys=[];self.active_card_keys=set();self.visible_card_keys=set();self.page_cache.clear();self.page_failed=None
        self._prune_previews();self.status_waiting.clear()
        if self.photo_epoch!=self.generation:
            self.photo_cache.clear();self.photo_sizes.clear();self.photo_bytes=0;self.scaled_cache.clear();self.status_cache.clear();self.photo_epoch=self.generation
        if self.virtual_after is not None:
            self.after_cancel(self.virtual_after);self.virtual_after=None
        self.canvas.delete('resource-card');self.card_widgets.clear();self.free_cards.clear()
        if self.empty_item is not None:self.canvas.delete(self.empty_item);self.empty_item=None
        self.canvas.configure(scrollregion=(0,0,max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())))
        self.canvas.yview_moveto(0)
    def _empty_message(self,text):
        if self.empty_item is not None:self.canvas.delete(self.empty_item)
        self.empty_item=self.canvas.create_text(max(1,self.canvas.winfo_width())/2,100,text=text,fill=base.MUTED,font=('Microsoft YaHei UI',11),justify='center',anchor='n')
    def _canvas_double_click(self,event):
        if self.category!='图片/贴图':
            return self._canvas_click(event)
        if self.closing or self._loading or self.filter_busy or not self.db_path:
            return 'break'
        x=self.canvas.canvasx(event.x);y=self.canvas.canvasy(event.y)
        for w in self.card_widgets.values():
            l,t,width,height=w['position']
            if l<=x<=l+width and t<=y<=t+height:
                if l+4<=x<=l+27 and t+4<=y<=t+27:
                    return self._canvas_click(event)
                item=w['item']
                if item.get('kind')=='resource' and item.get('group')=='图片/贴图':
                    # Double-click the actual card, not the previous detail or selection.
                    self._show_detail(item)
                    self._open_image_viewer(item)
                return 'break'

    def _open_image_viewer(self,item):
        sequence=image_sequence(self.filtered_items)
        if self.image_loader is None:self.image_loader=LatestImageLoader()
        if self.image_viewer is None:
            self.image_viewer=create_image_viewer(self,self.image_loader,self._image_viewer_closed)
        r=item['record']
        self.image_viewer.open(self.db_path,self.cache.root,sequence,r['id'],r['name'])

    def _image_viewer_closed(self):
        self.image_viewer=None

    def _close_image_viewer(self):
        if self.image_viewer is not None:self.image_viewer.close()

    def _canvas_click(self,event):
        x=self.canvas.canvasx(event.x);y=self.canvas.canvasy(event.y)
        for key,w in self.card_widgets.items():
            l,t,width,height=w['position']
            if l<=x<=l+width and t<=y<=t+height:
                if l+4<=x<=l+27 and t+4<=y<=t+27:self._toggle_selected(key,key not in self.selected,w['item'])
                else:self._show_detail(w['item'])
                return 'break'
    def _toggle_selected(self,key,checked,item):
        super()._toggle_selected(key,checked,item)
        if key in self.card_widgets:self.card_widgets[key]['slot'].set_checked(checked)
    def _select_all_visible(self):
        for item in self.filtered_items:self.selected[item['key']]=item
        for w in self.card_widgets.values():w['slot'].set_checked(True)
        self.footer_var.set(f'已选择当前筛选结果 {len(self.filtered_items):,} 项。')
    def _clear_selection(self):
        self.selected.clear()
        for w in self.card_widgets.values():w['slot'].set_checked(False)
        self.footer_var.set('已清空选择。')
    def _show_preview_image(self,path,item_key,target):
        from PIL import Image,ImageTk
        if target=='card' and item_key not in self.card_widgets:return
        if target=='detail' and (not self.current_item or self.current_item['key']!=item_key):return
        try:
            if isinstance(path,Image.Image):im=path
            else:
                with Image.open(path) as src:im=src.convert('RGBA');im.thumbnail((260,216) if target=='detail' else (156,114))
            photo=ImageTk.PhotoImage(im)
            if target=='card':
                self.card_widgets[item_key]['slot'].set_image(photo)
                self.photo_bytes-=self.photo_sizes.pop(item_key,0)
                self.photo_sizes[item_key]=photo.width()*photo.height()*4;self.photo_bytes+=self.photo_sizes[item_key]
                self.photo_cache[item_key]=photo;self.photo_cache.move_to_end(item_key)
                while len(self.photo_cache)>768 or self.photo_bytes>48*1024*1024:
                    old,_=self.photo_cache.popitem(last=False);self.photo_bytes-=self.photo_sizes.pop(old,0)
            else:self.detail_preview.configure(image=photo,text='');self.detail_preview.image=photo
        except Exception:pass
    def _open_output(self):
        try:
            path=self.output_root.resolve()
            # Do not create a directory in or above any active source data.
            for source in (self.cache.root,self.index_path,self.master_dir,self.db_path):
                if source:separate(source,path)
            path.mkdir(parents=True,exist_ok=True)
            if os.name=='nt':os.startfile(str(path))
            elif sys.platform=='darwin':subprocess.Popen(['open',str(path)])
            else:subprocess.Popen(['xdg-open',str(path)])
            self.footer_var.set(f'已请求打开导出目录：{path}')
        except (OSError,ValueError) as e:messagebox.showerror('无法打开导出目录',str(e))
    def _choose_wardrobe(self):
        if self._loading or self.exporting:return
        if not self.index_path:
            messagebox.showwarning('缺少索引','请先导入资源索引。');return
        p=filedialog.askdirectory(title='选择 V0.3.3-dev 完整主数据输出目录')
        if p:self._start_import(self.index_path,Path(p))
    def _choose_characters(self):self._choose_wardrobe()
    def _load_index_async(self,path):
        # New index import starts an index-only session; never reuses prior master data.
        self._start_import(Path(path),None)
    def _start_import(self,index,master):
        if self._loading or self.exporting:return
        self._loading=True;self.footer_var.set('正在后台校验并构建资源数据库；旧会话保持可用。')
        snapshot=self.index_snapshot if master else None;folder=cache_storage_path()/'catalog-cache';root=self.cache.root
        def worker():
            try:
                if root:separate(root,folder)
                dbfile,report=cached_import(index,master,folder,snapshot)
                with closing(connect(dbfile)) as db:
                    report=dict(report,official_music_names=load_music_names(db,master,report),image_groups=build_image_groups(db))
                self.events.put(('import',(index,master,dbfile,report,None)))
            except Exception as e:self.events.put(('import',(index,master,None,None,str(e))))
        threading.Thread(target=worker,daemon=True).start()
    def _finish_import(self,index,master,dbfile,report,error):
        self._loading=False
        if error:
            self.footer_var.set('导入失败；保留原会话。');messagebox.showerror('导入失败',error);return
        self._close_image_viewer()
        self.image_groups=report.get('image_groups',{})
        report={k:v for k,v in report.items() if k!='image_groups'}
        self.image_subtype_var.set(ALL_IMAGES)
        self.official_music_names=report.get('official_music_names',{})
        if self.db:self.db.close()
        self.db=connect(dbfile);self.db_path=dbfile;self.index_path=index;self.master_dir=master;self.index=report
        if master is None:self.index_snapshot=dbfile
        self.image_cache.clear()
        self.catalog=True;self.wardrobe=master is not None;self.generation+=1;self.filter_seq+=1
        self.filtered_items=[];self.items=[];self.rendered=0;self.card_widgets.clear();self._clear_card_host()
        self.characters=dict(self.db.execute('SELECT code,name FROM character'));self.selected.clear();self.current_item=None
        self.outfit.clear()
        self._refresh_scene_controls()
        if self.outfit_window:self.outfit_window.refresh()
        self._refresh_outfit_controls()
        self.detail_title.configure(text='尚未选择资源');self.detail_preview.configure(image='',text='暂无预览');self.detail_preview.image=None
        self.detail_text.configure(state='normal');self.detail_text.delete('1.0','end');self.detail_text.configure(state='disabled')
        self.character_var.set('所有角色编号' if self.category=='all' else '全部角色');self._update_character_combo();self._refresh_all_choices();self._update_status();self._update_category_labels()
        if self.category in META_CATEGORIES and master is None:self._set_category('all')
        else:self._apply_filters()
    def _update_status(self):
        if self.index:
            self.index_status.set(f"游戏 {self.index['game_version']} · 资源 {self.index['resource_version'].split('@')[0]} · {self.index['resources']:,} 条")
            self.wardrobe_status.set(f"装扮 {self.index['wardrobe']:,} / 套装 {self.index['outfits']:,} · 契约通过" if self.master_dir else '主数据未导入')
            self.wardrobe_status_label.configure(fg=base.GOOD if self.master_dir else base.WARN)
        self.cache_status.set(f'本地缓存：{self.cache.root}')
    def _update_character_combo(self):
        values=['全部角色']+[f'{c}  {n or "角色 "+c}' for c,n in sorted(self.characters.items())]
        self.all_owner_combo.configure(values=['所有角色编号',*values[1:]])
        self._refresh_image_filter()
    def _refresh_image_filter(self):
        # Reuse the original combobox slot, not the character filter state.
        if self.category=='图片/贴图':
            self.image_subtype_choice=image_choices(self.image_groups)
            if self.image_subtype_var.get() not in self.image_subtype_choice:self.image_subtype_var.set(ALL_IMAGES)
            self.character_combo.configure(textvariable=self.image_subtype_var,values=list(self.image_subtype_choice),width=24)
        else:
            values=['全部角色']+[f'{c}  {n or "角色 "+c}' for c,n in sorted(self.characters.items())]
            self.character_combo.configure(textvariable=self.character_var,values=values,width=18)
    def _refresh_semantic_filter(self):
        if self.category=='accessory':
            self.semantic_bar.grid_remove()
            self.accessory_subtype_choice={'所有饰品种类':''}
            self.accessory_subtype_choice.update({label:key for key,label in ACCESSORY_CATEGORIES})
            self.accessory_subtype_combo.configure(values=list(self.accessory_subtype_choice))
            if self.accessory_subtype_var.get() not in self.accessory_subtype_choice:
                self.accessory_subtype_var.set('所有饰品种类')
            self.accessory_bar.grid()
            return
        self.accessory_bar.grid_remove()
        if not self.category.startswith('scope:'):
            self.semantic_bar.grid_remove();return
        scope=self.category.split(':',1)[1];counts=(self.index or {}).get('semantic_counts',{})
        self.semantic_choice={'全部细分分类':self.category}
        for key,(label,kind) in semantic.tax.CATEGORY_INFO.items():
            if kind==scope:self.semantic_choice[f'{label} · {counts.get(key,0):,}']='semantic:'+key
        self.semantic_combo.configure(values=list(self.semantic_choice));self.semantic_var.set('全部细分分类');self.semantic_bar.grid()
    def _refresh_set_head_option(self):
        if self.category=='sets':
            self.include_set_head_check.pack(fill='x',pady=(5,0),before=self.fbx_current_btn)
        else:self.include_set_head_check.pack_forget()
    def _set_category(self,category):
        self.category=category
        if hasattr(self,'semantic_bar'):self._refresh_semantic_filter()
        if hasattr(self,'all_filter_row'):self._refresh_all_layout()
        super()._set_category(category)
        if hasattr(self,'outfit_controls'):self._refresh_outfit_controls()
        if hasattr(self,'scene_controls'):self._refresh_scene_controls()
        # Restore the FBX packing anchor before placing the set-only Head option.
        if hasattr(self,'include_set_head_check'):self._refresh_set_head_option()
    def _update_category_labels(self):
        counts={}
        if self.db:
            counts={'all':self.index['resources'],'wardrobe':self.index['wardrobe'],'sets':self.index['outfits'],'角色':self.index['characters']}
            for group in ('wardrobe','dress','hair','accessory'):counts[group]=query_count(self.db,group)
            counts.update(self.index['category_counts'])
            counts.update({'scope:'+k:v for k,v in self.index.get('semantic_scopes',{}).items()});counts['song-families']=self.index.get('song_families',0)
            self._refresh_semantic_filter()
        for k,l in base.CATEGORIES:self.category_buttons[k].configure(text=l+(f' · {counts[k]:,}' if k in counts else ''))
    def _render_empty(self):
        self._clear_card_host();self._empty_message('请手动导入资源索引，再导入同版本主数据输出目录。\n未导入主数据时仅可浏览原始资源。')
    def _make_item(self,db,category,r,name):
        if category in ('wardrobe','dress','hair','accessory'):
            kind='wardrobe';group=r['group'];c=r['character'];label={'dress':'服装','hair':'发型','accessory':'饰品'}.get(group,group)
            if group=='accessory':label=accessory_category_label(r)
            title=str(r.get('localized_name') or r.get('name') or r.get('official_name') or f'{label} #{r["id"]}');sub=f'{name or c} · {label} · ID {r["id"]}';key=item_key(kind,group,r['id'],c)
        elif category=='sets':
            kind='set';group='sets';c=r['character'];title=str(r.get('name') or f'套装 #{r["id"]}');sub=f'{name or c} · ID {r["id"]}';key=item_key(kind,r['id'],c)
        elif category=='角色':
            kind='character';group=category;c=r['character'];title=name or f'角色 {c}';sub=f'角色 ID {c}';key=item_key(kind,c)
        elif category=='song-families':
            kind='song';group=category;c='';title=r.get('title') or r['code'];status={'ready':'资源族已关联','missing_companions':'缺少配套资源','ambiguous_or_invalid':'资源歧义'}.get(r['plan']['status'],'待核验');sub=f'{r["code"]} · {status} · 原始资源';key=item_key(kind,r['code'])
        else:
            kind='resource';group=classify_type(r);c='';title=r.get('display_name') or r['name'];sub=f'{r["type"]} · {r["size"]:,} bytes';key=item_key(kind,r['id'])
            if r.get('semantic_category'):sub=f'{semantic.tax.CATEGORY_INFO[r["semantic_category"]][0]} · {r["name"]}'
        return dict(key=key,kind=kind,group=group,character=c,title=title,subtitle=sub,record=r,icon_entry=None)
    def _apply_filters(self):
        if not self.db_path:self._render_empty();return
        self.filter_seq+=1;self._prune_previews();seq=self.filter_seq;generation=self.generation;category=self.semantic_choice.get(self.semantic_var.get(),self.category) if self.category.startswith('scope:') else self.category;path=self.db_path;root=self.cache.root
        q=self.search_var.get().strip();q='' if q=='搜索名称、资源 ID、角色…' else q
        owner=self.character_var.get().split('  ',1)[0] if self.character_var.get() not in ('全部角色','所有角色编号') else '';local=self.local_only_var.get()
        if self.category=='all':
            options=dict(semantic_category=self.all_category_choice.get(self.all_category_var.get(),''),file_type=self.all_type_choice.get(self.all_type_var.get(),''),sort='size' if self.all_sort_var.get()=='体积从大到小' else 'name')
        elif category=='accessory':
            options=dict(accessory_subtype=self.accessory_subtype_choice.get(self.accessory_subtype_var.get(),''))
        elif category=='图片/贴图':
            key=self.image_subtype_choice.get(self.image_subtype_var.get(),'')
            options={'image_ids':self.image_groups.get(key,())} if key else {}
            owner=''
        else:options={}
        if self.official_music_names:options['official_names']=self.official_music_names
        request=(seq,generation,category,path,root,q,owner,local,options)
        if self.filter_busy:self.pending_filter=request;return
        self._start_filter(request)
    def _start_filter(self,request):
        self.filter_busy=True;self.footer_var.set('正在查询资源……')
        seq,generation,category,path,root,q,owner,local,options=request
        def worker():
            try:
                with closing(connect(path)) as db:
                    if not local:
                        ordered_ids=sorted_resource_ids(db,owner,q,**options) if category=='all' else sorted_image_ids(db,q,**options) if category=='图片/贴图' and 'image_ids' in options else None
                        n=len(ordered_ids) if ordered_ids is not None else query_count(db,category,owner,q,**options)
                        self.events.put(('filter',(seq,generation,('paged',category,owner,q,n,options,ordered_ids),None)));return
                    items=[]
                    n=query_count(db,category,owner,q,**options)
                    portraits=portrait_catalog(db,[c for c, in db.execute('SELECT code FROM character')]) if category=='角色' else {}
                    for item in QueryItems(db,category,owner,q,n,self._make_item,**options):
                        if seq!=self.filter_seq or generation!=self.generation:break
                        r=item['record']
                        if local:
                            ids,_=references(db,item['kind'],r)
                            if item['kind']=='character':ids=[e['id'] for e in portraits.get(r['character'],[])]
                            if not root or not any(cache_status(root,payload(db,rid)).status in ('cached','candidate') for rid in ids):continue
                        items.append(item)
                self.events.put(('filter',(seq,generation,items,None)))
            except Exception as e:self.events.put(('filter',(seq,generation,[],str(e))))
        threading.Thread(target=worker,daemon=True).start()
    def _finish_filter(self,seq,generation,items,error):
        self.filter_busy=False
        if seq==self.filter_seq and generation==self.generation:
            if isinstance(items,tuple) and items[0]=='paged':
                _,category,owner,q,n,options,ordered_ids=items;items=QueryItems(self.db,category,owner,q,n,self._make_item,ordered_ids=ordered_ids,**options) if n else []
            self.items=self.filtered_items=items;self.rendered=0;self.card_widgets.clear();self._clear_card_host();self.columns=self._grid_columns();self._update_scrollregion();self._load_more_cards();self.footer_var.set(error or f'当前结果：{len(items):,} 项 · 已选择：{len(self.selected):,} 项'+(f" · {'复用本地库' if self.index.get('persistent_cache_hit') else '已校验'} {self.index.get('import_seconds',0):.2f} 秒" if self.index else ''))
        if self.pending_filter:
            pending=self.pending_filter;self.pending_filter=None;self._start_filter(pending)
    def _load_more_cards(self):
        if not self.filtered_items:
            if self.index:self._empty_message('没有符合条件的资源；装扮分类需要导入主数据。')
            return
        if self.virtual_after is not None:self.after_cancel(self.virtual_after);self.virtual_after=None
        self._render_window()
    def _item_root_entries(self,item):
        ids,_=references(self.db,item['kind'],item['record']);return [payload(self.db,rid) for rid in ids]
    def _status_text(self,item):
        return '检测中…' if self.cache.root else '未设置缓存'
    def _request_status_batch(self,items):
        now=time.monotonic()
        for it in items:
            key=it['key']
            if it['kind']=='character':continue
            cached=self.status_cache.get(key)
            if cached and now-cached[0]<15:self._finish_status(self.generation,self.filter_seq,{key:cached[1]},remember=False)
            else:self.status_waiting[key]=it
        self._pump_status()
    def _pump_status(self):
        self.status_waiting={k:v for k,v in self.status_waiting.items() if k in self.active_card_keys}
        if self.status_running or self.closing or not self.status_waiting:return
        items=list(self.status_waiting.values());self.status_waiting.clear()
        root=self.cache.root;path=self.db_path;gen=self.generation;seq=self.filter_seq;self.status_running=True
        def worker():
            statuses={};results={}
            try:
                with closing(connect(path)) as db:
                    for item in items:
                        if gen!=self.generation or seq!=self.filter_seq:break
                        if item['key'] not in self.active_card_keys:continue
                        if not root or not root.is_dir():label='未设置缓存'
                        else:
                            ids,_=references(db,item['kind'],item['record']);states=[]
                            for rid in ids:
                                if rid not in statuses:statuses[rid]=cache_status(root,payload(db,rid)).status
                                states.append(statuses[rid])
                            label=('无资源映射' if not states else '大小匹配' if all(x=='cached' for x in states) else '部分/候选缓存' if any(x in ('cached','candidate') for x in states) else '大小异常' if 'size_mismatch' in states else '未缓存')
                        results[item['key']]=label
            except Exception:results.update({it['key']:'检测失败' for it in items})
            self.events.put(('status',(gen,seq,results)))
        self.status_executor.submit(worker)
    def _finish_status(self,gen,seq,results,remember=True):
        if gen!=self.generation or seq!=self.filter_seq:return
        for key,label in results.items():
            if remember and label!='检测失败':
                self.status_cache[key]=(time.monotonic(),label);self.status_cache.move_to_end(key)
                while len(self.status_cache)>4096:self.status_cache.popitem(last=False)
            w=self.card_widgets.get(key)
            if w:w['slot'].set_status(label,base.GOOD if label=='大小匹配' else base.WARN if label in ('部分/候选缓存','大小异常','检测失败') else base.MUTED)
    def _item_cover(self,db,item,portraits=None,music_candidates=None):
        e,info=cover_info(db,item['kind'],item['record'],portraits,music_candidates)
        return set_cover(db,item['record'],e,info) if item['kind']=='set' else (e,info)
    def _refresh_outfit_controls(self):
        if self.category in ('wardrobe','dress','hair','accessory','sets'):
            # Let the expandable JSON body yield vertical space to the new controls.
            self.detail_text.configure(height=1)
            self.outfit_controls.pack(fill='x',pady=(4,0),before=self.detail_export_btn)
        else:
            self.outfit_controls.pack_forget()
            if self.category!='all':self.detail_text.configure(height=18)
        self.outfit_open.configure(text=f'当前搭配 ({len(self.outfit.parts)})')
    def _open_outfit(self):
        if self.outfit_window:self.outfit_window.win.lift()
        else:self.outfit_window=OutfitWindow(self)
    def _add_outfit_current(self):
        item=self.current_item
        if not self.db or not item or item['kind'] not in ('wardrobe','set'):
            messagebox.showinfo('当前搭配','请先点击服装、发型、饰品或套装封面。');return
        try:
            if item['kind']=='wardrobe' and self.category not in ('wardrobe',item['record']['group']):raise ValueError('请先点击当前分类中的装扮封面。')
            if item['kind']=='set' and self.category!='sets':raise ValueError('请先点击当前分类中的套装封面。')
            self.outfit.pick(self.db,item['kind'],item['record'])
        except ValueError as exc:messagebox.showwarning('当前搭配',str(exc));return
        self._refresh_outfit_controls();self._open_outfit();self.outfit_window.refresh()
    def _show_detail(self,item):
        if 'cover_info' not in item:
            item['icon_entry'],item['cover_info']=self._item_cover(self.db,item)
        if item['kind']=='character':
            super()._show_detail(item)
            self.current_item=item;self.detail_title.configure(text=item['title'])
            row=self.db.execute('SELECT payload FROM character WHERE code=?',(item['character'],)).fetchone()
            data={'角色':item['record'],'主数据资料':json.loads(row[0]) if row else {},'封面关联':item['cover_info'],'说明':'角色卡片用于筛选装扮；头像为同角色文件名候选，不代表官方默认头像或完整人物模型。'}
            self._write_detail(data)
            self.detail_preview.configure(image='',text='正在读取预览…' if item.get('icon_entry') else '暂无可靠头像候选');self.detail_preview.image=None
            if item.get('icon_entry'):self._request_preview(item['icon_entry'],item['key'],'detail')
            self._refresh_scene_controls()
            return
        if item['kind']=='resource':item['record']=payload(self.db,item['record']['id'])
        self.detail_preview.configure(image='',text='正在读取预览…' if item.get('icon_entry') else '暂无原版预览');self.detail_preview.image=None
        super()._show_detail(item)
        if item['kind']=='resource':
            data=dict(item['record']);extra=semantic.info(self.db,data['id'])
            evidence=item.get('cover_info',{})
            image_detail=self.category=='图片/贴图' and classify_type(data)=='图片/贴图'
            if extra or evidence.get('source','').startswith('music_cover_') or item.get('official_song_name') or image_detail:
                details=json.loads(self.detail_text.get('1.0','end'))
                if extra:details['语义关联']=extra
                if image_detail:
                    details['图片细分分类']=dict(IMAGE_CATEGORIES)[image_subtype(data['name'])]
                    details['图片分类依据']='资源文件命名规则（非官方内容分类）'
                if evidence.get('source','').startswith('music_cover_'):details['封面关联']=evidence
                if item.get('official_song_name'):details['官方歌曲名称']=item['official_song_name']['title'];details['歌曲名称关联']=item['official_song_name']
                self._write_detail(details)
        if item['kind']=='song':
            self._write_detail({'歌曲动作文件族':item['record'],'封面关联':item.get('cover_info',{}),'说明':'原始资源分组；成员配置不是已验证动作槽绑定。组合导出使用专用按钮，保留缺项与歧义。'})
        if item['kind']=='wardrobe':
            self.detail_text.configure(state='normal');self.detail_text.delete('1.0','end')
            data=dict(item['record']);data['封面关联']=item['cover_info']
            if data.get('group')=='accessory':data['饰品分类显示名称']=accessory_category_label(data)
            data['说明']='索引候选，不代表模型已经在游戏运行时验证';self.detail_text.insert('1.0',json.dumps(data,ensure_ascii=False,indent=2));self.detail_text.configure(state='disabled')
        if item['kind']=='set':
            self.detail_text.configure(state='normal');self.detail_text.delete('1.0','end')
            data=dict(item['record']);data['封面关联']=item['cover_info'];data['validated_links']=[dict(zip(('role','position','group','requested_id','target_id','status'),r)) for r in self.db.execute('SELECT role,position,grp,requested_id,target_id,status FROM outfit_link WHERE set_id=? AND owner=?',(str(data['id']),data['character']))];self.detail_text.insert('1.0',json.dumps(data,ensure_ascii=False,indent=2));self.detail_text.configure(state='disabled')
        self._refresh_scene_controls()
    def _write_detail(self,data):
        self.detail_text.configure(state='normal');self.detail_text.delete('1.0','end');self.detail_text.insert('1.0',json.dumps(data,ensure_ascii=False,indent=2));self.detail_text.configure(state='disabled')
    def _preview_current(self,key):
        gen,seq,item,target=key
        return gen==self.generation and seq==self.filter_seq and (item in self.active_card_keys if target=='card' else bool(self.current_item and self.current_item['key']==item))
    def _prune_previews(self):
        for key in list(self.preview_waiting):
            if not self._preview_current(key):self.preview_waiting.pop(key);self.preview_pending.discard(key)
    def _preview_priority(self,key):
        _,_,item,target=key
        if target=='detail':return (0,0)
        if item in self.visible_card_keys:return (1,0)
        try:row=self.window_keys.index(item)//self.columns+self.window_range[0]//self.columns
        except (ValueError,TypeError):return (3,0)
        delta=row-self.last_visible_row
        return (2 if delta*self.scroll_direction>=0 else 3,abs(delta))
    def _request_preview(self,entry,item_key,target):
        if target=='card' and item_key in self.photo_cache and item_key in self.card_widgets:
            photo=self.photo_cache[item_key];self.photo_cache.move_to_end(item_key);self.card_widgets[item_key]['slot'].set_image(photo);return
        if target=='card' and item_key in self.scaled_cache and item_key in self.card_widgets:
            im=self.scaled_cache.pop(item_key);self._show_preview_image(im,item_key,target);return
        root=self.cache.root;key=(self.generation,self.filter_seq,item_key,target)
        if not root or not entry or key in self.preview_pending:return
        self.preview_pending.add(key);self.preview_waiting[key]=(root,entry)
        if target=='detail':self._prune_previews();self._pump_preview()
    def _preview_limit(self):
        # Wider windows expose more images; keep small windows conservative.
        return min(max(2,(self.columns+1)//2),4,max(2,(os.cpu_count() or 2)//2))
    def _pump_preview(self):
        if self.closing:return
        self._prune_previews()
        while self.preview_waiting and len(self.preview_running)<self._preview_limit():
            key=min(self.preview_waiting,key=self._preview_priority);root,entry=self.preview_waiting.pop(key);self.preview_running.add(key)
            def worker(key=key,root=root,entry=entry):
                try:
                    if not self._preview_current(key):self.events.put(('preview',(key,None,'stale')));return
                    from PIL import Image
                    if entry.get('_set_cover'):
                        im=compose_set_preview(root,entry,self.image_cache,key[3]=='detail',lambda:self._preview_current(key))
                        self.events.put(('preview',(key,im,None,None)));return
                    alternatives=entry.get('_portrait_alternatives')
                    if alternatives:
                        failures=[];selected=None;all_missing=True
                        for candidate in alternatives:
                            if not self._preview_current(key):self.events.put(('preview',(key,None,'stale')));return
                            try:data=self.image_cache.get(root,candidate);selected=candidate;break
                            except Exception as exc:
                                failures.append(f'{candidate["id"]}: {exc}');all_missing=all_missing and str(exc)=='missing'
                        if selected is None:raise ValueError(('portrait_all_missing: ' if all_missing else 'portrait_candidates_failed: ')+'; '.join(failures))
                    else:data=self.image_cache.get(root,entry);selected=None
                    with Image.open(io.BytesIO(data)) as src:
                        im=src.convert('RGBA');im.thumbnail((260,216) if key[3]=='detail' else (156,114),Image.Resampling.LANCZOS)
                    self.events.put(('preview',(key,im,None,selected)))
                except Exception as e:self.events.put(('preview',(key,None,str(e))))
            self.preview_executor.submit(worker)
    def _poll_preview_queue(self):pass # unified main-thread queue
    def _finish_preview(self,key,data,error,selected=None):
        self.preview_pending.discard(key);self.preview_running.discard(key);gen,seq,item_key,target=key
        # A valid decoded card that just left the window can be used on reversal.
        if gen==self.generation and target=='card' and data is not None and (seq!=self.filter_seq or item_key not in self.card_widgets):
            from PIL import Image
            if isinstance(data,Image.Image):
                self.scaled_cache[item_key]=data;self.scaled_cache.move_to_end(item_key)
                while len(self.scaled_cache)>192:self.scaled_cache.popitem(last=False)
        if gen==self.generation and seq==self.filter_seq:
            if error and error!='stale':
                current=self.card_widgets.get(item_key,{}).get('item') if target=='card' else self.current_item
                self._log_preview_issue(item_key,error,current.get('icon_entry') if current and current.get('key')==item_key else None)
            if data is not None:
                self._show_preview_image(io.BytesIO(data) if isinstance(data,bytes) else data,item_key,target)
                if selected and target=='detail' and self.current_item and self.current_item['key']==item_key:
                    details=json.loads(self.detail_text.get('1.0','end'));details['实际显示头像']=selected['id'];self._write_detail(details)
            elif target=='card' and item_key in self.card_widgets:
                if error=='stale':
                    it=self.card_widgets[item_key]['item'];self._request_preview(it['icon_entry'],item_key,'card')
                else:self.card_widgets[item_key]['slot'].set_image(None,'本地图片未缓存' if str(error)=='missing' or str(error).startswith('portrait_all_missing:') else '预览不可用')
            elif target=='detail' and self.current_item and self.current_item['key']==item_key:self.detail_preview.configure(image='',text='预览不可用\n'+str(error)[:150]);self.detail_preview.image=None
        self._pump_preview()
    def _log_preview_issue(self,item_key,error,entry):
        stamp=(item_key,str(error))
        if len(self.preview_errors)>=200 or stamp in self.preview_errors:return
        self.preview_errors.add(stamp)
        try:
            folder=self.config_path.parent/'logs';folder.mkdir(exist_ok=True)
            info={'version':APP_VERSION,'item':item_key,'error':str(error)[:1000]}
            if entry:info['resource']={k:entry.get(k) for k in ('id','name','file','size','resource_type')}
            with (folder/'preview-diagnostics.jsonl').open('a',encoding='utf-8') as log:log.write(json.dumps(info,ensure_ascii=False)+'\n')
        except OSError:pass
    def _refresh_local_status(self):
        self._close_image_viewer()
        self.generation+=1;self.image_cache.clear();self._apply_filters();self._update_status()
        self.current_item=None;self._refresh_scene_controls();self.detail_title.configure(text='尚未选择资源');self.detail_preview.configure(image='',text='暂无预览');self.detail_preview.image=None
        self.detail_text.configure(state='normal');self.detail_text.delete('1.0','end');self.detail_text.configure(state='disabled')
    def _fbx_current(self):
        if not self.current_item:messagebox.showinfo('提示','请先选择人物部件。');return
        self._export_fbx([self.current_item])
    def _fbx_selected(self):
        if not self.selected:messagebox.showinfo('提示','请先勾选人物部件。');return
        self._export_fbx(list(self.selected.values()))
    def _export_fbx(self,items):
        if self.exporting or self._loading:return
        if not self.db_path or not self.cache.root or not self.cache.root.is_dir():
            messagebox.showwarning('无法导出','请先导入资源索引并选择本地缓存。');return
        self.exporting=True;path=self.db_path;index_path=self.index_path;master_dir=self.master_dir;root=self.cache.root;dest=self.output_root
        include_set_head=bool(self.include_set_head_var.get())
        # Only a multi-selection consisting entirely of outfit-set cards is split.
        # Other multi-item selections keep the legacy combined-export behavior.
        split_selected_sets=len(items)>1 and all(it.get('kind')=='set' for it in items)
        self.footer_var.set('正在后台准备 FBX 导出（自动包含模型依赖）……')
        def worker():
            if split_selected_sets:
                results=[]
                try:
                    from .model_job import run_job
                    separate(root,dest);separate(path,dest);separate(index_path,dest)
                    if master_dir:separate(master_dir,dest)
                    with closing(connect(path)) as db:
                        for index,item in enumerate(items,1):
                            job=_new_fbx_batch_path(dest)
                            title=item.get('title') or f'套装 {index}'
                            self.events.put(('progress',f'正在独立导出套装 {index}/{len(items)}：{title}'))
                            try:
                                def progress(msg,i=index,t=title):
                                    self.events.put(('progress',f'套装 {i}/{len(items)} · {t}：{msg}'))
                                report=run_job(db,root,job,[item],progress,include_set_head=include_set_head)
                            except Exception as exc:
                                report={'status':'FAIL','fbx_count':0,'error':f'{type(exc).__name__}: {exc}'}
                                _write_fbx_failure_report(job,report)
                            results.append(_fbx_batch_result(title,report,job))
                            self.events.put(('progress',f'套装独立导出完成 {index}/{len(items)}：{title} · {report.get("status","FAIL")}'))
                except Exception as exc:
                    # A connection/preflight failure must not prevent each selected outfit
                    # from receiving its own isolated failure report.
                    for item in items[len(results):]:
                        title=item.get('title') or '未命名套装'
                        job=_new_fbx_batch_path(dest)
                        report={'status':'FAIL','fbx_count':0,'error':f'{type(exc).__name__}: {exc}'}
                        _write_fbx_failure_report(job,report)
                        results.append(_fbx_batch_result(title,report,job))
                self.events.put(('fbx_batch',results))
                return
            job=dest/('fbx-job-'+uuid.uuid4().hex[:12])
            try:
                from .model_job import run_job
                separate(root,dest);separate(path,dest);separate(index_path,dest)
                if master_dir:separate(master_dir,dest)
                with closing(connect(path)) as db:r=run_job(db,root,job,items,lambda msg:self.events.put(('progress',msg)),include_set_head=include_set_head)
                self.events.put(('fbx',(r,str(job))))
            except Exception as e:self.events.put(('fbx',({'status':'FAIL','fbx_count':0,'error':str(e)},str(job))))
        threading.Thread(target=worker,daemon=True).start()
    def _finish_fbx(self,report,path):
        self.exporting=False
        msg=f"{report['status']} · FBX 文件 {report['fbx_count']} 个\n{path}"
        if report.get('error') or report.get('message'):msg+='\n'+str(report.get('error') or report.get('message'))[:1500]
        msg+='\n模型按部件导出，未自动组装整个人物。详情见 fbx-job-report.json。'
        self.footer_var.set(msg.replace('\n','  '));(messagebox.showinfo if report['status']=='PASS' else messagebox.showwarning)('人物 FBX 导出结果',msg)
    def _finish_fbx_batch(self,results):
        self.exporting=False
        passed=sum(r.get('status')=='PASS' for r in results)
        partial=sum(r.get('status')=='PARTIAL' for r in results)
        failed=sum(r.get('status')=='FAIL' for r in results)
        lines=[f'独立套装导出任务：{len(results)} 个',f'PASS：{passed} · PARTIAL：{partial} · FAIL：{failed}']
        for i,result in enumerate(results,1):
            lines.append(f"\n{i}. {result.get('title','套装')} · {result.get('status','FAIL')} · FBX {result.get('fbx_count',0)} 个")
            if result.get('path'):lines.append(str(result['path']))
            if result.get('error'):lines.append(str(result['error'])[:1000])
        lines.append('\n每个套装均有独立目录和 fbx-job-report.json；成功准备模型任务后，各自生成 model-task/models。没有合并到共享目录。')
        msg='\n'.join(lines)
        self.footer_var.set(msg.replace('\n','  '))
        (messagebox.showinfo if failed==0 and partial==0 else messagebox.showwarning)('套装独立 FBX 导出结果',msg)
    def _refresh_scene_controls(self):
        # Both specialized libraries replace, rather than duplicate, model controls.
        self.scene_controls.pack_forget()
        self.motion_controls.pack_forget()
        self.mouth_controls.pack_forget()
        self.audio_controls.pack_forget()
        self.song_controls.pack_forget()
        self.image_controls.pack_forget()
        self.listen_btn.pack_forget()
        from .mouth_job import native_candidate
        current=self.current_item or {}
        mouth=bool(self.category in ('all','其他','scope:other') and self.db is not None and current.get('kind')=='resource' and native_candidate(self.db,current.get('record')))
        if self.category in ('scope:scene','scope:motion','scope:audio','song-families','图片/贴图') or mouth:
            self.detail_text.configure(height=1)
            self.fbx_current_btn.pack_forget()
            self.fbx_selected_btn.pack_forget()
            controls=self.image_controls if self.category=='图片/贴图' else self.mouth_controls if mouth else self.scene_controls if self.category=='scope:scene' else self.audio_controls if self.category=='scope:audio' else self.song_controls if self.category=='song-families' else self.motion_controls
            controls.pack(fill='x',pady=(5,0),after=self.detail_export_btn)
            if self.category=='scope:audio' and not mouth:self.listen_btn.pack(fill='x',pady=(5,0),before=self.detail_export_btn)
        else:
            if not self.fbx_current_btn.winfo_manager():
                self.fbx_current_btn.pack(fill='x',pady=(5,0),after=self.detail_export_btn)
            if not self.fbx_selected_btn.winfo_manager():
                self.fbx_selected_btn.pack(fill='x',pady=(5,0),after=self.fbx_current_btn)

    def _export_images(self,items):
        if self.exporting or self._loading:return
        if self.category!='图片/贴图':return
        if not self.db or not self.db_path or not self.cache.root or not self.cache.root.is_dir():
            messagebox.showwarning('无法导出','请先导入资源索引并选择本地缓存。');return
        from . import image_job
        try:
            ids=image_job.image_ids(self.db,items)
            from PIL import Image
        except Exception as exc:messagebox.showwarning('无法导出图片',str(exc));return
        if not messagebox.askyesno('PNG 导出确认',f'导出 {len(ids):,} 张原分辨率 PNG？保留透明通道、原始资源及解码文件。'):
            return
        self.exporting=True;path=self.db_path;index_path=self.index_path;master_dir=self.master_dir;root=self.cache.root;dest=self.output_root;deps=self.include_dependencies_var.get()
        self.footer_var.set('正在后台导出 PNG 图片……')
        def worker():
            job=dest
            try:
                separate(root,dest);separate(path,dest);separate(index_path,dest)
                if master_dir:separate(master_dir,dest)
                job=image_job.new_job_path(dest)
                with closing(connect(path)) as db:
                    report=image_job.run_job(db,root,job,ids,deps,lambda text:self.events.put(('progress',text)))
            except Exception as exc:report={'status':'FAIL','png_count':0,'error':str(exc)}
            self.events.put(('image_job',(report,str(job))))
        threading.Thread(target=worker,daemon=True).start()

    def _finish_image_job(self,report,path):
        self.exporting=False
        msg=f"{report['status']} · PNG 图片 {report['png_count']} 张\\n{path}"
        if report.get('error'):msg+='\\n'+str(report['error'])
        if report.get('failures'):
            msg+='\\n失败图片：'+str(len(report['failures']))+' 张，详见 image-job-report.json。'
        if report.get('extraction_status') and report['extraction_status']!='PASS':
            msg+='\\n原始资源提取存在缺项或警告，详见 export-manifest.json。'
        self.footer_var.set(msg.replace('\\n','  '))
        (messagebox.showinfo if report['status']=='PASS' else messagebox.showwarning)('PNG 图片导出结果',msg)

    def _listen_current(self):
        if self.exporting or self._loading:return
        if self.listen_window is not None:
            self.listen_window.lift();return
        if not self.db or not self.db_path or not self.cache.root or not self.cache.root.is_dir():
            messagebox.showwarning('无法试听','请先导入资源索引并选择本地缓存。');return
        from . import audio_job
        from .listen_backend import check_player
        from .listen_ui import ListenWindow
        try:
            rid=audio_job.audio_ids(self.db,[self.current_item] if self.current_item else [])[0]
            plan=audio_job.plan(self.db,rid);audio_job.check_runtime();check_player()
            self.listen_window=ListenWindow(self,rid,plan['entries'][0]['name'])
        except Exception as e:messagebox.showwarning('无法试听',str(e))

    def _audio_current(self):
        self._export_audio([self.current_item] if self.current_item else [])

    def _audio_selected(self):
        self._export_audio(list(self.selected.values()))

    def _export_audio(self,items):
        if self.exporting or self._loading:return
        if not self.db or not self.db_path or not self.cache.root or not self.cache.root.is_dir():
            messagebox.showwarning('无法导出','请先导入资源索引并选择本地缓存。');return
        from . import audio_job
        try:
            ids=audio_job.audio_ids(self.db,items);plans=[audio_job.plan(self.db,rid) for rid in ids]
            names=[p['entries'][0]['name'] for p in plans]
            files=sum(p['unique_files'] for p in plans);size=sum(p['total_bytes'] for p in plans)
            issues=sum(len(p['unresolved_dependencies']) for p in plans)
            audio_job.check_runtime()
        except Exception as exc:messagebox.showwarning('无法导出音频',str(exc));return
        summary=f'音频包：{len(ids)} 个（每个独立任务）\n'+', '.join(names[:4])+(' …' if len(names)>4 else '')
        summary+=f'\n按任务累计：{files:,} 个文件 · {size/1048576:.2f} MiB · 索引缺项 {issues:,}\n自动配对 ACB/AWB，同组只执行一次任务。\n导出全部音轨为 PCM WAV，保留原始资源及中间文件；本地缓存缺失不会联网下载。'
        if not messagebox.askyesno('音频导出确认',summary):return
        self.exporting=True;path=self.db_path;index_path=self.index_path;master_dir=self.master_dir;root=self.cache.root;dest=self.output_root
        self.footer_var.set('正在导出音频……')
        def worker():
            results=[]
            try:
                separate(root,dest);separate(path,dest);separate(index_path,dest)
                if master_dir:separate(master_dir,dest)
                with closing(connect(path)) as db:
                    for i,rid in enumerate(ids,1):
                        job=audio_job.new_job_path(dest)
                        try:r=audio_job.run_job(db,root,job,rid,lambda text:self.events.put(('progress',f'音频 {i}/{len(ids)} · {text}')))
                        except Exception as exc:r=dict(status='FAIL',error=str(exc),wav_count=0)
                        results.append(dict(title=names[i-1],path=str(job),**{k:r.get(k) for k in ('status','error','wav_count','unverified_wav_count')}))
            except Exception as exc:results.append(dict(title='音频任务',path=str(dest),status='FAIL',error=str(exc),wav_count=0))
            self.events.put(('audio_jobs',results))
        threading.Thread(target=worker,daemon=True).start()

    def _finish_audio_jobs(self,results):
        self.exporting=False
        counts={s:sum(r.get('status')==s for r in results) for s in ('PASS','PARTIAL','FAIL')}
        headline='音频任务：'+ ' / '.join(f'{k} {v}' for k,v in counts.items())
        lines=[headline]
        for r in results[:12]:
            lines.append(f"{r['title']} · {r['status']} · WAV {r.get('wav_count') or 0} 个\n{r['path']}"+('\n未验证 WAV：'+str(r['unverified_wav_count']) if r.get('unverified_wav_count') else '')+('\n'+r['error'] if r.get('error') else ''))
        if len(results)>12:lines.append(f'其余 {len(results)-12} 项请查看各自 audio-job-report.json。')
        lines.append('PASS 表示 WAV 文件及报告校验通过，尚未验证实际听感。')
        self.footer_var.set(headline)
        (messagebox.showwarning if counts['PARTIAL'] or counts['FAIL'] else messagebox.showinfo)('音频导出结果','\n'.join(lines))

    def _song_current(self):
        self._export_songs([self.current_item] if self.current_item else [])

    def _song_selected(self):
        self._export_songs(list(self.selected.values()))

    def _export_songs(self,items):
        if self.exporting or self._loading:return
        if self.category!='song-families' or not self.db or not self.db_path or not self.cache.root or not self.cache.root.is_dir():
            messagebox.showwarning('无法导出歌曲动作','请进入歌曲动作，导入资源索引并选择本地缓存。');return
        from . import song_job
        from .song_ui import SongDialog
        from PIL import Image,ImageTk
        requests=[]
        try:
            codes=song_job.selection(self.db,items)
            for code in codes:
                record=song_job.song_record(self.db,code)
                if record['plan']['status']=='ambiguous_or_invalid':
                    if not messagebox.askyesno('歌曲资源歧义',code+'：'+record['plan'].get('error','资源歧义')+'\n保留失败任务报告并继续其他歌曲？'):return
                    requests.append((code,{}));continue
                cover,_=cover_info(self.db,'song',record);photo=None
                # Only one preview per settings dialog; existing cache, no network.
                if cover:
                    try:
                        im=Image.open(io.BytesIO(self.image_cache.get(self.cache.root,cover)));im.thumbnail((96,96));photo=ImageTk.PhotoImage(im,master=self)
                    except Exception:pass
                dialog=SongDialog(self,record,photo)
                if dialog.result is None:return
                song_job.plan(self.db,code,**dialog.result)
                requests.append((code,dialog.result))
            if not messagebox.askyesno('歌曲动作导出确认',f'{len(requests)} 首歌曲，各自独立任务。\n保留全部中间文件；不导出 WAV 或场景。\n确认开始？'):return
        except Exception as exc:messagebox.showwarning('无法导出歌曲动作',str(exc));return
        self.exporting=True;path=self.db_path;index_path=self.index_path;master_dir=self.master_dir;root=self.cache.root;dest=self.output_root
        self.footer_var.set('正在后台导出歌曲动作……')
        def worker():
            try:
                separate(root,dest);separate(path,dest);separate(index_path,dest)
                if master_dir:separate(master_dir,dest)
                with closing(connect(path)) as db:
                    results=song_job.run_batch(db,root,dest,requests,lambda text:self.events.put(('progress',text)))
            except Exception as exc:results=[dict(title='歌曲动作',path=str(dest),status='FAIL',error=str(exc))]
            self.events.put(('song_jobs',results))
        threading.Thread(target=worker,daemon=True).start()

    def _finish_song_jobs(self,results):
        self.exporting=False
        counts={s:sum(r.get('status')==s for r in results) for s in ('PASS','PARTIAL','FAIL')}
        headline='歌曲动作任务：'+' / '.join(f'{k} {v}' for k,v in counts.items());self.footer_var.set(headline)
        lines=[headline]
        for r in results[:12]:
            lines.append(f"{r['title']} · {r['status']} · anim {r.get('clip_count',0)}（合并 {r.get('merged_clip_count',0)}） · 口型 JSON {r.get('mouth_count',0)}\n{r['path']}"+('\n'+r['error'] if r.get('error') else ''))
        lines.append('详见各任务 song-job-report.json；PASS 不表示 Unity 或人物播放已经验证。')
        (messagebox.showwarning if counts['PARTIAL'] or counts['FAIL'] else messagebox.showinfo)('歌曲动作导出结果','\n'.join(lines))

    def _motion_current(self):
        self._export_motions([self.current_item] if self.current_item else [])

    def _motion_selected(self):
        self._export_motions(list(self.selected.values()))

    def _export_motions(self,items,*,mouth_assets=False):
        if self.exporting or self._loading:return
        if not self.db or not self.db_path or not self.cache.root or not self.cache.root.is_dir():
            messagebox.showwarning('无法导出','请先导入资源索引并选择本地缓存。');return
        from . import motion_job,mouth_job
        try:
            ids=mouth_job.native_ids(self.db,items) if mouth_assets else motion_job.motion_ids(self.db,items)
            plans=[motion_job.plan(self.db,rid) for rid in ids]
            names=[p['entries'][0]['name'] for p in plans]
            files=sum(p['unique_files'] for p in plans);size=sum(p['total_bytes'] for p in plans)
            issues=sum(len(p['unresolved_dependencies']) for p in plans)
            if mouth_assets:mouth_job.check_runtime()
            else:motion_job.check_runtime()
        except Exception as exc:messagebox.showwarning('无法导出动作',str(exc));return
        summary=f'动作：{len(ids)} 个（每个独立任务）\n'+', '.join(names[:4])+(' …' if len(names)>4 else '')
        summary+=f'\n基础动作按任务累计：{files:,} 个文件 · {size/1048576:.2f} MiB · 索引缺项 {issues:,}\n本地缓存完整性将在提取时检查。\n恢复独立 Unity .anim；保留中间文件。\n唯一关联且兼容的根位移将自动追加合并版（额外提取），歧义或失败保留原动作。'
        if mouth_assets:
            summary=f'口型资源：{len(ids)} 个（每个独立任务）\n'+', '.join(names[:4])+(' …' if len(names)>4 else '')+f'\n{files:,} 个文件 · {size/1048576:.2f} MiB · 索引缺项 {issues:,}\n仅从有效原始五元音采样导出 JSON；不猜测口型、保留原资源。'
        else:summary+='\n符合原版精确元音绑定的动作自动追加 _mouth.json。'
        if not messagebox.askyesno('口型导出确认' if mouth_assets else '动作导出确认',summary):return
        self.exporting=True;path=self.db_path;index_path=self.index_path;master_dir=self.master_dir;root=self.cache.root;dest=self.output_root
        self.footer_var.set('正在后台导出动作……')
        def worker():
            results=[]
            try:
                separate(root,dest);separate(path,dest);separate(index_path,dest)
                if master_dir:separate(master_dir,dest)
                with closing(connect(path)) as db:
                    for i,rid in enumerate(ids,1):
                        job=motion_job.new_job_path(dest)
                        try:
                            r=motion_job.run_job(db,root,job,rid,lambda text:self.events.put(('progress',f'动作 {i}/{len(ids)} · {text}')))
                        except Exception as exc:r={'status':'FAIL','error':str(exc),'clip_count':0}
                        results.append(dict(title=names[i-1],path=str(job),**{k:r.get(k) for k in ('status','error','clip_count','merged_clip_count','mouth_count')},root_merge=r.get('root_merge',{}),mouth_export=r.get('mouth_export',{})))
            except Exception as exc:results.append(dict(title='动作任务',path=str(dest),status='FAIL',error=str(exc),clip_count=0))
            self.events.put(('motion_jobs',results))
        threading.Thread(target=worker,daemon=True).start()

    def _finish_motion_jobs(self,results):
        self.exporting=False
        counts={s:sum(r.get('status')==s for r in results) for s in ('PASS','PARTIAL','FAIL')}
        headline='动作任务：'+ ' / '.join(f'{k} {v}' for k,v in counts.items())
        lines=[headline]
        for r in results[:12]:
            lines.append(f"{r['title']} · {r['status']} · anim {r.get('clip_count') or 0} 个（合并 {r.get('merged_clip_count') or 0}） · 口型 JSON {r.get('mouth_count') or 0} 个\n{r['path']}"+('\n根位移：'+r['root_merge']['reason'] if r.get('root_merge',{}).get('status') in ('failed','ambiguous') else '')+('\n口型：'+ '; '.join(r['mouth_export']['warnings']) if r.get('mouth_export',{}).get('warnings') else '')+('\n'+r['error'] if r.get('error') else ''))
        if len(results)>12:lines.append(f'其余 {len(results)-12} 项请查看各自 motion-job-report.json。')
        lines.append('PASS 仅表示动作文件及报告校验通过，尚未验证 Unity 导入及播放效果。')
        self.footer_var.set(headline)
        (messagebox.showwarning if counts['PARTIAL'] or counts['FAIL'] else messagebox.showinfo)('动作导出结果','\n'.join(lines))

    def _scene_current(self):
        self._export_scenes([self.current_item] if self.current_item else [])

    def _scene_selected(self):
        self._export_scenes(list(self.selected.values()))

    def _export_scenes(self,items):
        if self.exporting or self._loading:return
        if not self.db or not self.db_path or not self.cache.root or not self.cache.root.is_dir():
            messagebox.showwarning('无法导出','请先导入资源索引并选择本地缓存。');return
        from . import scene_job
        from .scene_ui import SceneDialog
        try:
            ids=scene_job.scene_ids(self.db,items)
            files=0;size=0;issues=0;names=[]
            for rid in ids:
                p=scene_job.plan(self.db,rid);files+=p['unique_files'];size+=p['total_bytes'];issues+=len(p['unresolved_dependencies'])
                names.append(p['entries'][0]['name'])
            summary=f'场景：{len(ids)} 个（每个独立任务）\n'+', '.join(names[:4])+(' …' if len(names)>4 else '')
            summary+=f'\n按任务累计：{files:,} 个文件 · {size/1048576:.2f} MiB · 索引缺项 {issues:,}\n本地缓存完整性将在提取时检查。'
        except Exception as exc:messagebox.showwarning('无法导出场景',str(exc));return
        choice=SceneDialog(self,summary).result
        if not choice:return
        fmt,allow=choice
        try:scene_job.check_runtime(fmt)
        except Exception as exc:messagebox.showwarning('缺少场景运行组件',str(exc));return
        self.exporting=True;path=self.db_path;index_path=self.index_path;master_dir=self.master_dir;root=self.cache.root;dest=self.output_root
        self.footer_var.set('正在后台导出场景……')
        def worker():
            results=[]
            try:
                separate(root,dest);separate(path,dest);separate(index_path,dest)
                if master_dir:separate(master_dir,dest)
                with closing(connect(path)) as db:
                    for i,rid in enumerate(ids,1):
                        job=scene_job.new_job_path(dest)
                        try:
                            r=scene_job.run_job(db,root,job,rid,fmt,allow,lambda text:self.events.put(('progress',f'场景 {i}/{len(ids)} · {text}')))
                        except Exception as exc:
                            r={'status':'FAIL','error':str(exc),'scene_count':0}
                        results.append(dict(title=names[i-1],path=str(job),**{k:r.get(k) for k in ('status','error','scene_count')}))
            except Exception as exc:results.append(dict(title='场景任务',path=str(dest),status='FAIL',error=str(exc),scene_count=0))
            self.events.put(('scene_jobs',results))
        threading.Thread(target=worker,daemon=True).start()

    def _finish_scene_jobs(self,results):
        self.exporting=False
        counts={s:sum(r.get('status')==s for r in results) for s in ('PASS','PARTIAL','FAIL')}
        headline='场景任务：'+ ' / '.join(f'{k} {v}' for k,v in counts.items())
        lines=[headline]
        for r in results[:12]:
            lines.append(f"{r['title']} · {r['status']}\n{r['path']}"+('\n'+r['error'] if r.get('error') else ''))
        if len(results)>12:lines.append(f'其余 {len(results)-12} 项请查看各自 scene-job-report.json。')
        lines.append('PASS 仅表示导出文件及报告校验通过，尚未验证 Unity / Blender 导入完整性。')
        self.footer_var.set(headline)
        (messagebox.showwarning if counts['PARTIAL'] or counts['FAIL'] else messagebox.showinfo)('场景导出结果','\n'.join(lines))

    def _export_items(self,items):
        if self.exporting or self._loading:return
        if not self.db_path or not self.cache.root or not self.cache.root.is_dir():messagebox.showwarning('无法导出','请先导入索引并选择本地缓存。');return
        self.exporting=True;path=self.db_path;index_path=self.index_path;master_dir=self.master_dir;root=self.cache.root;dest=self.output_root;deps=self.include_dependencies_var.get();self.footer_var.set('正在后台校验并导出……')
        def worker():
            try:
                separate(root,dest);separate(path,dest);separate(index_path,dest)
                if master_dir:separate(master_dir,dest)
                job=dest/('job-'+uuid.uuid4().hex[:12]);job.mkdir(parents=True,exist_ok=False);results=[]
                with closing(connect(path)) as db:
                    for i,it in enumerate(items,1):
                        try:
                            ids,issues=references(db,it['kind'],it['record']);folder=job/f'{i:03d}_{safe_name(it["title"])}';report=export_job(db,root,folder,ids,deps)
                            report['unresolved_wardrobe_references']=issues
                            if it['kind']=='song':report['song_association']=it['record'];report['unresolved_song_references']=issues
                            if issues and report['status']=='PASS':report['status']='PARTIAL'
                            # GUI-level report includes validated outfit reference issues without rewriting inner report.
                            write_new(folder/'item-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode());results.append({'title':it['title'],'status':report['status'],'copied_count':report['copied_count'],'folder':folder.name})
                        except Exception as e:results.append(dict(title=it['title'],status='FAIL',copied_count=0,error=str(e)))
                        self.events.put(('progress',f'导出进度：{i}/{len(items)}'))
                total=sum(r['copied_count'] for r in results);status='FAIL' if not total else 'PASS' if all(r['status']=='PASS' for r in results) else 'PARTIAL'
                write_new(job/'job-report.json',json.dumps(dict(status=status,items=results),ensure_ascii=False,indent=2).encode());self.events.put(('export',(status,total,str(job),None)))
            except Exception as e:self.events.put(('export',('FAIL',0,str(dest),str(e))))
        threading.Thread(target=worker,daemon=True).start()
    def _finish_export(self,status,total,path,error):
        self.exporting=False;msg=f'{status} · 成功资源 {total:,}\n{path}'+('\n'+error if error else '');self.footer_var.set(msg.replace('\n','  '));(messagebox.showinfo if status=='PASS' else messagebox.showwarning)('导出结果',msg)
    def _poll_events(self):
        if self.closing:return
        try:
            deadline=time.perf_counter()+.008
            for _ in range(40):
                if time.perf_counter()>deadline:break
                kind,value=self.events.get_nowait()
                if kind=='import':self._finish_import(*value)
                elif kind=='filter':self._finish_filter(*value)
                elif kind=='preview':self._finish_preview(*value)
                elif kind=='status':self.status_running=False;self._finish_status(*value);self._pump_status()
                elif kind=='page':self._finish_page(*value)
                elif kind=='export':self._finish_export(*value)
                elif kind=='fbx':self._finish_fbx(*value)
                elif kind=='fbx_batch':self._finish_fbx_batch(value)
                elif kind=='scene_jobs':self._finish_scene_jobs(value)
                elif kind=='motion_jobs':self._finish_motion_jobs(value)
                elif kind=='song_jobs':self._finish_song_jobs(value)
                elif kind=='audio_jobs':self._finish_audio_jobs(value)
                elif kind=='image_job':self._finish_image_job(*value)
                elif kind=='progress':self.footer_var.set(value)
        except queue.Empty:pass
        self._events_after=self.after(8 if self.preview_pending or self.page_busy or not self.events.empty() else 40,self._poll_events)
    def _on_close(self):
        if self.listen_window is not None:messagebox.showinfo("试听进行中","请先关闭音频试听窗口。");return
        if self._loading or self.exporting or self.filter_busy or self.preview_pending or self.page_busy:messagebox.showinfo('任务进行中','请在当前任务结束后关闭窗口。');return
        self._close_image_viewer()
        if self.image_loader is not None:self.image_loader.close()
        self.closing=True;self.generation+=1
        for ident in (self._events_after,self._legacy_preview_after,self._filter_after,self.virtual_after,self.wheel_after):
            if ident:
                try:self.after_cancel(ident)
                except base.tk.TclError:pass
        try:self._save_settings()
        finally:
            self.preview_executor.shutdown(wait=False,cancel_futures=True)
            self.status_executor.shutdown(wait=True,cancel_futures=True)
            self.page_executor.shutdown(wait=True,cancel_futures=True)
            if self.db:self.db.close()
            shutil.rmtree(self.session,ignore_errors=True);self.destroy()

def run():App().mainloop()
