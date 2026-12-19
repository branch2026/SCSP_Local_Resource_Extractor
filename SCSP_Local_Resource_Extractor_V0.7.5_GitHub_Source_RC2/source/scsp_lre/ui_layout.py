from __future__ import annotations

import json
import os
import queue
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk
from typing import Any

from .core import (
    CacheLocator, DataError, ResourceCatalog, build_wardrobe_lookup, classify_type,
    export_entries, find_wardrobe_record, load_character_names, load_index,
    load_wardrobe, safe_name, version_match, wardrobe_references,
)
from .preview import PreviewError, PreviewExtractor

APP_NAME = "SCSP Local Resource Extractor"
from . import __version__ as APP_VERSION
APP_ROOT = Path(__file__).resolve().parents[2]

CATEGORIES = [
    ("all", "全部资源"),
    ("wardrobe", "全部装扮"),
    ("角色", "角色"),
    ("dress", "服装"),
    ("hair", "发型"),
    ("accessory", "饰品"),
    ("sets", "套装"),
    ("图片/贴图", "图片 / 贴图"),
    ("模型/Prefab", "模型 / Prefab"),
    ("动作/动画", "动作 / 动画"),
    ("音频", "音频"),
    ("场景/Unity", "场景 / Unity"),
    ("材质/Shader", "材质 / Shader"),
    ("其他", "其他资源"),
    ("scope:motion", "动作库"),
    ("scope:scene", "场景库"),
    ("scope:audio", "音频库"),
    ("scope:model", "人物模型库"),
    ("scope:other", "其他语义资源"),
    ("song-families", "歌曲动作"),
]

DARK = "#17191f"
PANEL = "#20232b"
CARD = "#272b35"
CARD_HOVER = "#303643"
TEXT = "#edf0f5"
MUTED = "#9aa4b2"
ACCENT = "#6da8ff"
GOOD = "#72c69b"
WARN = "#e6b566"
BAD = "#e07b7b"


def default_cache_path() -> Path:
    return Path.home() / "AppData" / "LocalLow" / "BNE" / "imasscprism" / "D"


def default_output_path() -> Path:
    return Path.home() / "Documents" / "SCSP_Local_Resource_Extractor_Exports"


def user_config_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SCSP_Local_Resource_Extractor"
    base.mkdir(parents=True, exist_ok=True)
    return base / "settings.json"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} {APP_VERSION}")
        self.geometry("1450x920")
        self.minsize(1120, 720)
        self.configure(bg=DARK)

        self.config_path = user_config_path()
        self.settings = self._read_settings()
        self.index: dict[str, Any] | None = None
        self.catalog: ResourceCatalog | None = None
        self.wardrobe: dict[str, Any] | None = None
        self.wardrobe_lookup: dict[tuple[str, str], dict[str, Any]] = {}
        self.characters: dict[str, str] = {}
        self.character_version: str | None = None
        self.cache = CacheLocator(self.settings.get("cache_root") or default_cache_path())
        self.output_root = Path(self.settings.get("output_root") or default_output_path())
        
        

        self.category = "wardrobe"
        self.items: list[dict[str, Any]] = []
        self.filtered_items: list[dict[str, Any]] = []
        self.rendered = 0
        self.batch_size = 48
        self.selected: dict[str, dict[str, Any]] = {}
        self.card_widgets: dict[str, dict[str, Any]] = {}
        self.preview_pending: set[str] = set()
        self.preview_queue: queue.Queue[tuple[str, str, str, str | None, str | None]] = queue.Queue()
        self.preview_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="scsp-preview")
        self.current_item: dict[str, Any] | None = None
        self._loading = False
        self._filter_after = None

        self._setup_style()
        self._build_ui()
        self._load_default_data()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._legacy_preview_after = self.after(150, self._poll_preview_queue)

    def _read_settings(self) -> dict[str, Any]:
        try:
            if self.config_path.exists():
                return json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}


    def _setup_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=PANEL)
        style.configure("TLabel", background=PANEL, foreground=TEXT, font=("Microsoft YaHei UI", 9))
        style.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
        style.configure("Title.TLabel", background=DARK, foreground=TEXT, font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("SubTitle.TLabel", background=DARK, foreground=MUTED, font=("Microsoft YaHei UI", 9))
        style.configure("TButton", font=("Microsoft YaHei UI", 9), padding=(10, 6))
        style.configure("Accent.TButton", background="#315d91", foreground="white", padding=(12, 7))
        style.map("Accent.TButton", background=[("active", "#3c75b5")])
        style.configure("TEntry", fieldbackground="#11141a", foreground=TEXT, insertcolor=TEXT)
        style.configure("TCombobox", fieldbackground="#11141a", foreground=TEXT, arrowcolor=TEXT)
        # Only the two filter comboboxes: black normal text on the readonly gray field.
        # Inherit the existing focus/selection colors and all other theme settings.
        style.configure("Filter.TCombobox", foreground="#000000")
        style.configure("Vertical.TScrollbar", background="#343a46", troughcolor="#17191f", arrowcolor=TEXT)
        style.configure("TCheckbutton", background=CARD, foreground=TEXT)
        style.map("TCheckbutton", background=[("active", CARD_HOVER)])
        # Native clam uses X for selected; use an image-based tick instead.
        scale=max(1, round(float(self.tk.call('tk','scaling'))/1.333))
        size=16*scale
        def indicator(selected):
            im=tk.PhotoImage(master=self,width=size,height=size)
            im.put('#8994a2',to=(0,0,size,size))
            im.put('#315d91' if selected else '#161a22',to=(scale,scale,size-scale,size-scale))
            if selected:
                for x,y in [(3,8),(4,9),(5,10),(6,11),(7,10),(8,9),(9,8),(10,7),(11,6),(12,5)]:
                    im.put('#ffffff',to=(x*scale,y*scale,min(size,(x+2)*scale),min(size,(y+2)*scale)))
            return im
        self._check_images=(indicator(False),indicator(True))
        element='SCSP.Check.indicator'
        if element not in style.element_names():
            style.element_create(element,'image',self._check_images[0],('selected',self._check_images[1]),sticky='w')
        def replace_indicator(layout):
            return [(element if name.endswith('.indicator') else name,{**opts, **({'children':replace_indicator(opts['children'])} if 'children' in opts else {})}) for name,opts in layout]
        style.layout('TCheckbutton',replace_indicator(style.layout('TCheckbutton')))


    def _build_ui(self) -> None:
        header = tk.Frame(self, bg=DARK, padx=18, pady=12)
        header.pack(fill="x")
        titlebox = tk.Frame(header, bg=DARK)
        titlebox.pack(side="left", fill="y")
        ttk.Label(titlebox, text="SCSP Local Resource Extractor", style="Title.TLabel").pack(anchor="w")
        ttk.Label(titlebox, text=f"{APP_VERSION}  ·  本地缓存浏览与提取", style="SubTitle.TLabel").pack(anchor="w", pady=(2, 0))
        actions = tk.Frame(header, bg=DARK)
        actions.pack(side="right")
        ttk.Button(actions, text="导入资源索引", command=self._choose_index, style="Accent.TButton").pack(side="left", padx=4)
        ttk.Button(actions, text="装扮数据", command=self._choose_wardrobe).pack(side="left", padx=4)
        ttk.Button(actions, text="角色名称", command=self._choose_characters).pack(side="left", padx=4)
        ttk.Button(actions, text="本地缓存目录", command=self._choose_cache).pack(side="left", padx=4)
        ttk.Button(actions, text="导出目录", command=self._choose_output).pack(side="left", padx=4)
        ttk.Button(actions, text="打开导出目录", command=self._open_output, style="Accent.TButton").pack(side="left", padx=4)

        self.status_frame = tk.Frame(self, bg="#202733", padx=14, pady=8)
        self.status_frame.pack(fill="x", padx=12, pady=(0, 10))
        self.index_status = tk.StringVar(value="尚未导入 scsp-index.json")
        self.wardrobe_status = tk.StringVar(value="装扮数据：未加载")
        self.cache_status = tk.StringVar(value=f"本地缓存：{self.cache.root}")
        tk.Label(self.status_frame, textvariable=self.index_status, bg="#202733", fg=TEXT, anchor="w").pack(side="left", padx=(0, 18))
        self.wardrobe_status_label = tk.Label(self.status_frame, textvariable=self.wardrobe_status, bg="#202733", fg=WARN, anchor="w")
        self.wardrobe_status_label.pack(side="left", padx=(0, 18))
        tk.Label(self.status_frame, textvariable=self.cache_status, bg="#202733", fg=MUTED, anchor="w").pack(side="left", fill="x", expand=True)

        body = tk.Frame(self, bg=DARK)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        sidebar_outer = tk.Frame(body, bg=PANEL, width=190)
        sidebar_outer.grid(row=0, column=0, sticky="nsw", padx=(0, 10))
        sidebar_outer.grid_propagate(False)
        sidebar_outer.grid_rowconfigure(0, weight=1); sidebar_outer.grid_columnconfigure(0, weight=1)
        self.sidebar_canvas = tk.Canvas(sidebar_outer, bg=PANEL, highlightthickness=0, yscrollincrement=32)
        side_scroll = ttk.Scrollbar(sidebar_outer, orient="vertical", command=self.sidebar_canvas.yview)
        self.sidebar_canvas.configure(yscrollcommand=side_scroll.set)
        self.sidebar_canvas.grid(row=0,column=0,sticky="nsew");side_scroll.grid(row=0,column=1,sticky="ns")
        self.sidebar = tk.Frame(self.sidebar_canvas, bg=PANEL, padx=8, pady=12)
        side_window=self.sidebar_canvas.create_window((0,0),window=self.sidebar,anchor="nw")
        self.sidebar.bind("<Configure>",lambda e:self.sidebar_canvas.configure(scrollregion=self.sidebar_canvas.bbox("all")))
        self.sidebar_canvas.bind("<Configure>",lambda e:self.sidebar_canvas.itemconfigure(side_window,width=e.width))
        self.sidebar_outer=sidebar_outer
        tk.Label(self.sidebar, text="资源分类", bg=PANEL, fg=MUTED, font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=8, pady=(0, 8))
        self.category_buttons: dict[str, tk.Button] = {}
        self._build_category_navigation()
        tk.Frame(self.sidebar, bg="#353b46", height=1).pack(fill="x", pady=12)
        tk.Label(self.sidebar, text="数据来源", bg=PANEL, fg=MUTED, font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=8)
        tk.Label(self.sidebar, text="本地 D 缓存\nResource Indexer\nMaster Data 装扮映射", bg=PANEL, fg=MUTED,
                 justify="left", anchor="w", font=("Microsoft YaHei UI", 8), padx=8, pady=8).pack(fill="x")

        center = tk.Frame(body, bg=DARK)
        center.grid(row=0, column=1, sticky="nsew")
        center.grid_rowconfigure(1, weight=1)
        center.grid_columnconfigure(0, weight=1)

        toolbar = tk.Frame(center, bg=PANEL, padx=10, pady=9)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(toolbar, textvariable=self.search_var, width=30)
        self.search_entry.pack(side="left", padx=(0, 8))
        self.search_entry.insert(0, "搜索名称、资源 ID、角色…")
        self.search_entry.bind("<FocusIn>", self._clear_search_placeholder)
        self.search_var.trace_add("write", lambda *_: self._schedule_filter())
        self.character_var = tk.StringVar(value="全部角色")
        self.character_combo = ttk.Combobox(toolbar, textvariable=self.character_var, state="readonly", width=18, values=["全部角色"], style="Filter.TCombobox")
        self.character_combo.pack(side="left", padx=4)
        self.character_combo.bind("<<ComboboxSelected>>", lambda _e: self._schedule_filter())
        self.local_only_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="只显示本地已缓存", variable=self.local_only_var, command=self._apply_filters).pack(side="left", padx=8)
        self.include_dependencies_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="导出时包含依赖", variable=self.include_dependencies_var).pack(side="left", padx=6)
        ttk.Button(toolbar, text="刷新本地状态", command=self._refresh_local_status).pack(side="left", padx=4)
        ttk.Button(toolbar, text="全选当前结果", command=self._select_all_visible).pack(side="right", padx=4)
        ttk.Button(toolbar, text="清空选择", command=self._clear_selection).pack(side="right", padx=4)
        ttk.Button(toolbar, text="导出已选", command=self._export_selected, style="Accent.TButton").pack(side="right", padx=4)

        content = tk.Frame(center, bg=DARK)
        content.grid(row=1, column=0, sticky="nsew")
        content.grid_rowconfigure(0, weight=1)
        content.grid_columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(content, bg=DARK, highlightthickness=0, borderwidth=0)
        self.scrollbar = ttk.Scrollbar(content, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._on_canvas_scroll)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.empty_item = None
        self.canvas.configure(yscrollincrement=1)
        self.canvas.bind("<Configure>", self._resize_resource_canvas)

        self.right = tk.Frame(body, bg=PANEL, width=300, padx=12, pady=12)
        self.right.grid(row=0, column=2, sticky="nse", padx=(10, 0))
        self.right.grid_propagate(False)
        tk.Label(self.right, text="资源详情", bg=PANEL, fg=TEXT, font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w")
        preview_box = tk.Frame(self.right, bg="#14171d", height=220)
        preview_box.pack(fill="x", pady=10);preview_box.pack_propagate(False)
        self.detail_preview = tk.Label(preview_box, text="暂无预览", bg="#14171d", fg=MUTED, bd=0, padx=0, pady=0)
        self.detail_preview.place(relwidth=1,relheight=1)
        self.detail_title = tk.Label(self.right, text="尚未选择资源", bg=PANEL, fg=TEXT, font=("Microsoft YaHei UI", 10, "bold"), wraplength=265, justify="left")
        self.detail_title.pack(anchor="w", pady=(0, 6))
        detail_body = tk.Frame(self.right,bg=PANEL); detail_body.pack(fill="both",expand=True)
        self.detail_text = tk.Text(detail_body, bg="#15181f", fg="#d8dee8", insertbackground=TEXT, relief="flat",
                                   wrap="word", height=18, font=("Consolas", 8), padx=8, pady=8)
        detail_scroll = ttk.Scrollbar(detail_body,orient="vertical",command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side="right",fill="y");self.detail_text.pack(side="left",fill="both", expand=True)
        self.detail_text.configure(state="disabled")
        self.detail_export_btn = ttk.Button(self.right, text="导出当前资源", command=self._export_current, style="Accent.TButton")
        self.detail_export_btn.pack(fill="x", pady=(10, 0))

        footer = tk.Frame(self, bg="#202733", padx=14, pady=7)
        footer.pack(fill="x", side="bottom")
        self.footer_var = tk.StringVar(value="等待导入资源索引。游戏资源目录只读，不会修改或删除原文件。")
        tk.Label(footer, textvariable=self.footer_var, bg="#202733", fg=MUTED, anchor="w").pack(fill="x")

    def _build_category_navigation(self):
        from .navigation import GROUPS
        labels=dict(CATEGORIES)
        self.category_groups={}
        def add(parent,key):
            btn=tk.Button(parent,text=labels[key],command=lambda k=key:self._set_category(k),
                          bg="#34445b" if key==self.category else CARD,fg=TEXT,activebackground=CARD_HOVER,
                          activeforeground=TEXT,relief="flat",bd=0,anchor="w",padx=7,pady=7,
                          font=("Microsoft YaHei UI",9),cursor="hand2")
            btn.pack(fill="x",pady=2);self.category_buttons[key]=btn
        add(self.sidebar,'all')
        for name,keys,opened in GROUPS:
            outer=tk.Frame(self.sidebar,bg=PANEL);outer.pack(fill='x',pady=(5,0))
            header=tk.Button(outer,bg=PANEL,fg=TEXT,activebackground=CARD_HOVER,activeforeground=TEXT,
                             relief='flat',bd=0,anchor='w',padx=5,pady=6,font=('Microsoft YaHei UI',9,'bold'),cursor='hand2')
            header.pack(fill='x');children=tk.Frame(outer,bg=PANEL,padx=3)
            self.category_groups[name]={'header':header,'body':children,'keys':keys,'expanded':opened}
            for key in keys:add(children,key)
            header.configure(command=lambda n=name:self._toggle_category_group(n))
            self._set_group_expanded(name,opened)

    def _set_group_expanded(self,name,expanded):
        group=self.category_groups[name];group['expanded']=expanded
        group['header'].configure(text=('▼  ' if expanded else '▶  ')+name)
        if expanded:group['body'].pack(fill='x')
        else:group['body'].pack_forget()

    def _toggle_category_group(self,name):
        self._set_group_expanded(name,not self.category_groups[name]['expanded'])

    def _clear_search_placeholder(self, _event=None) -> None:
        if self.search_entry.get() == "搜索名称、资源 ID、角色…":
            self.search_entry.delete(0, "end")

    def _schedule_filter(self) -> None:
        if self._filter_after:
            try:
                self.after_cancel(self._filter_after)
            except tk.TclError:
                pass
        self._filter_after = self.after(280, self._apply_filters)

    def _mousewheel(self, event):
        if event.delta:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def _on_canvas_scroll(self, *args):
        self.scrollbar.set(*args)
        try:
            bottom = float(args[1])
        except Exception:
            return
        if bottom > 0.90 and self.rendered < len(self.filtered_items):
            self.after_idle(self._load_more_cards)


    def _choose_index(self) -> None:
        path = filedialog.askopenfilename(title="选择 SCSP Resource Indexer 索引", filetypes=[("SCSP 索引", "scsp-index.json"), ("JSON 文件", "*.json"), ("所有文件", "*.*")])
        if path:
            self._load_index_async(path)





    def _choose_cache(self) -> None:
        path = filedialog.askdirectory(title="选择 SCSP 本地缓存目录 D", initialdir=str(self.cache.root or Path.home()))
        if path:
            self.cache.set_root(path)
            self.settings["cache_root"] = path
            self._save_settings()
            self.cache_status.set(f"本地缓存：{path}")
            self._refresh_local_status()

    def _choose_output(self) -> None:
        path = filedialog.askdirectory(title="选择资源导出目录", initialdir=str(self.output_root))
        if path:
            self.output_root = Path(path)
            self.settings["output_root"] = path
            self._save_settings()
            self.footer_var.set(f"导出目录已设置：{path}")





    def _set_category(self, category: str) -> None:
        self.category = category
        for name,group in self.category_groups.items():
            if category in group['keys'] and not group['expanded']:self._set_group_expanded(name,True)
        for key, btn in self.category_buttons.items():
            btn.configure(bg="#34445b" if key == category else CARD)
        self._apply_filters()






    def _clear_card_host(self) -> None:
        for child in self.card_host.winfo_children():
            child.destroy()
        self.canvas.coords(self.card_window,0,0)
        self.canvas.configure(scrollregion=(0,0,max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())))
        self.canvas.yview_moveto(0)



    def _grid_columns(self) -> int:
        width = max(1, self.canvas.winfo_width())
        return max(1, width // 190)

    def _create_card(self, item, row, col, reuse=None):
        if reuse is None:
            card = tk.Frame(self.card_host,bg=CARD,width=176,height=238,padx=8,pady=8,highlightthickness=1,highlightbackground="#343b48")
            card.pack_propagate(False)
            top=tk.Frame(card,bg=CARD);top.pack(fill="x")
            var=tk.BooleanVar(value=False);w={"frame":card,"var":var,"item":item}
            chk=tk.Checkbutton(top,variable=var,bg=CARD,activebackground=CARD,fg=TEXT,selectcolor="#161a22",command=lambda:self._toggle_selected(w["item"]["key"],w["var"].get(),w["item"]))
            chk.pack(side="left");w["check"]=chk
            status=tk.Label(top,bg=CARD,fg=MUTED,font=("Microsoft YaHei UI",8));status.pack(side="right")
            image_box=tk.Frame(card,bg="#171b22",height=116);image_box.pack(fill="x",pady=(4,6));image_box.pack_propagate(False)
            image=tk.Label(image_box,bg="#171b22",fg="#687486",justify="center",bd=0,padx=0,pady=0);image.place(relwidth=1,relheight=1)
            title=tk.Label(card,bg=CARD,fg=TEXT,font=("Microsoft YaHei UI",9,"bold"),wraplength=158,justify="left",anchor="w");title.pack(fill="x",anchor="w")
            sub=tk.Label(card,bg=CARD,fg=MUTED,font=("Microsoft YaHei UI",8),wraplength=158,justify="left",anchor="w");sub.pack(fill="x",anchor="w",pady=(3,0))
            w.update(image=image,title=title,subtitle=sub,status=status)
            for widget in (card,image,title,sub):
                widget.bind("<Button-1>",lambda _e:self._show_detail(w["item"]))
                widget.bind("<Enter>",lambda _e:card.configure(bg=CARD_HOVER))
                widget.bind("<Leave>",lambda _e:card.configure(bg=CARD))
            self._register_wheel(card)
        else:w=reuse
        key=item["key"];w["item"]=item;w["var"].set(key in self.selected)
        w["frame"].configure(bg=CARD);w["title"].configure(text=item["title"]);w["subtitle"].configure(text=item["subtitle"])
        state="角色资料" if item["kind"]=="character" else self._status_text(item)
        w["status"].configure(text=state,fg=GOOD if state in ("角色资料","大小匹配") else MUTED)
        w["image"].configure(image="",text="正在读取预览…" if item.get("icon_entry") else "无图标映射" if item["kind"] in ("wardrobe","set","character") else "暂无图片预览");w["image"].image=None
        self.card_widgets[key]=w
        if item.get("icon_entry"):self._request_preview(item["icon_entry"],key,"card")

    def _toggle_selected(self, key: str, checked: bool, item: dict[str, Any]) -> None:
        if checked:
            self.selected[key] = item
        else:
            self.selected.pop(key, None)
        self.footer_var.set(f"当前结果：{len(self.filtered_items):,} 项  ·  已选择：{len(self.selected):,} 项")

    def _select_all_visible(self) -> None:
        for item in self.filtered_items:
            self.selected[item["key"]] = item
        for key, widgets in self.card_widgets.items():
            widgets["var"].set(True)
        self.footer_var.set(f"已选择当前筛选结果 {len(self.filtered_items):,} 项。")

    def _clear_selection(self) -> None:
        self.selected.clear()
        for widgets in self.card_widgets.values():
            widgets["var"].set(False)
        self.footer_var.set("已清空选择。")

    def _show_detail(self, item: dict[str, Any]) -> None:
        if item["kind"] == "character":
            cid = item.get("character", "")
            label = f"{cid}  {self.characters.get(cid, '角色 ' + cid)}"
            self.character_var.set(label)
            self._set_category("wardrobe")
            self.footer_var.set(f"已筛选角色 {label} 的服装、发型与饰品。")
            return
        self.current_item = item
        self.detail_title.configure(text=item["title"])
        details = {
            "类型": item["kind"], "分类": item["group"], "说明": item["subtitle"],
            "游戏版本": self.index.get("game_version") if self.index else "未导入",
            "资源版本": self.index.get("resource_version") if self.index else "未导入",
        }
        record = item.get("record", {})
        if item["kind"] == "resource":
            details.update({"资源 ID": record.get("id"), "文件名": record.get("name"), "类型": record.get("type"),
                            "大小": record.get("size"), "Base32 file": record.get("file"), "Catalog": record.get("catalog"),
                            "依赖数": len(record.get("dependencies", []) or [])})
        elif item["kind"] == "wardrobe":
            details.update({"装扮 ID": record.get("id"), "角色 ID": record.get("character"), "资源编号": record.get("resource"),
                            "模型引用": [x.get("id") for x in record.get("models", []) if isinstance(x, dict)],
                            "贴图引用": [x.get("id") for x in record.get("textures", []) if isinstance(x, dict)],
                            "图标引用": record.get("icon"), "绑定证据": record.get("evidence"),
                            "绑定警告": record.get("binding_warning")})
        elif item["kind"] == "set":
            details.update({"套装 ID": record.get("id"), "角色 ID": record.get("character"), "说明": record.get("description"), "部件": record.get("parts")})
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", json.dumps(details, ensure_ascii=False, indent=2, default=str))
        self.detail_text.configure(state="disabled")
        icon = item.get("icon_entry")
        if icon:
            self._request_preview(icon, item["key"], "detail")
        else:
            self.detail_preview.configure(image="", text="暂无原版预览")
            self.detail_preview.image = None



    def _show_preview_image(self, path: Path, item_key: str, target: str) -> None:
        try:
            try:
                from PIL import Image, ImageTk  # type: ignore
                image = Image.open(path).convert("RGBA")
                size = (260, 216) if target == "detail" else (156, 114)
                image.thumbnail(size)
                photo = ImageTk.PhotoImage(image)
            except Exception:
                photo = tk.PhotoImage(file=str(path))
                from math import ceil
                w,h=(260,216) if target=="detail" else (156,114)
                factor=max(1,ceil(photo.width()/w),ceil(photo.height()/h))
                if factor > 1:
                    photo = photo.subsample(factor, factor)
            if target == "card":
                widgets = self.card_widgets.get(item_key)
                if widgets and widgets["frame"].winfo_exists():
                    widgets["image"].configure(image=photo, text="")
                    widgets["image"].image = photo
            elif self.current_item and self.current_item.get("key") == item_key:
                self.detail_preview.configure(image=photo, text="")
                self.detail_preview.image = photo
        except Exception:
            pass

    def _export_current(self) -> None:
        if self.current_item:
            if self.current_item["kind"] == "character":
                messagebox.showinfo("提示", "角色卡片用于筛选装扮，不是可直接导出的资源。")
                return
            self.selected[self.current_item["key"]] = self.current_item
            self._export_items([self.current_item])
        else:
            messagebox.showinfo("提示", "请先选择一项资源。")

    def _export_selected(self) -> None:
        items = [x for x in self.selected.values() if x.get("kind") != "character"]
        if not items:
            messagebox.showinfo("提示", "请先勾选可导出的资源。角色卡片仅用于筛选装扮。")
            return
        self._export_items(items)





def run() -> None:
    app = App()
    app.mainloop()
