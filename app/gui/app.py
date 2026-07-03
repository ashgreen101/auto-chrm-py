from __future__ import annotations

import csv
import json
import threading
import tkinter as tk
from concurrent.futures import Future
from datetime import datetime
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from app.common.paths import env_custom_data_path, logs_dir, project_root, referral_links_path, smart_chat_data_path
from app.common.runtime_utils import atomic_write_json, load_json
from app.common.window_layout import compute_window_layout
from app.services.config_service import ConfigService
from app.services.env_service import EnvService
from app.services.import_service import ImportService
from app.services.log_service import LogService
from app.services.script_execution_service import ScriptExecutionService
from app.services.script_registry import ScriptRegistry
from app.scheduler.worker_pool import WorkerPool


class CheckboxTreeview(ttk.Treeview):
    """带复选框的 Treeview，兼容 auto-ads-py 的选择交互。"""

    def __init__(self, master=None, **kwargs) -> None:
        super().__init__(master, **kwargs)
        self.bind("<Button-1>", self.on_click)

    def on_click(self, event):
        item_id = self.identify_row(event.y)
        if not item_id:
            return None
        column = self.identify_column(event.x)
        first_column_width = 80
        columns = self["columns"]
        if columns:
            first_column_width = int(self.column(columns[0], "width") or first_column_width)
        if column not in {"#0", "#1"} and event.x > first_column_width:
            return None
        self.toggle_check(item_id)
        self.event_generate("<<CheckboxChanged>>")
        return "break"

    def toggle_check(self, item_id: str) -> None:
        values = self.item(item_id, "values")
        if not values:
            return
        checked = values[0] == "☑"
        self.item(item_id, values=("☐" if checked else "☑",) + tuple(values[1:]))

    def get_checked_items(self) -> list[str]:
        checked = []
        for item_id in self.get_children():
            values = self.item(item_id, "values")
            if values and values[0] == "☑":
                checked.append(item_id)
        return checked

    def check_all(self) -> None:
        for item_id in self.get_children():
            values = self.item(item_id, "values")
            if values:
                self.item(item_id, values=("☑",) + tuple(values[1:]))

    def uncheck_all(self) -> None:
        for item_id in self.get_children():
            values = self.item(item_id, "values")
            if values:
                self.item(item_id, values=("☐",) + tuple(values[1:]))


class ReorderableCheckboxTreeview(CheckboxTreeview):
    """可拖拽排序的脚本选择列表。"""

    def __init__(self, master=None, **kwargs) -> None:
        super().__init__(master, **kwargs)
        self.drag_item = None
        self.bind("<Button-1>", self.on_press, add=True)
        self.bind("<B1-Motion>", self.on_drag, add=True)
        self.bind("<ButtonRelease-1>", self.on_drop, add=True)

    def on_press(self, event) -> None:
        if self.identify_column(event.x) == "#1":
            return
        self.drag_item = self.identify_row(event.y)

    def on_drag(self, event) -> None:
        if not self.drag_item:
            return
        target = self.identify_row(event.y)
        if target and target != self.drag_item:
            self.move(self.drag_item, self.parent(self.drag_item), self.index(target))

    def on_drop(self, event) -> None:
        self.drag_item = None


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("海纳Web3空投助手5.0版本 - 本地Chrome版")
        self._center_window(1400, 950)
        self.root.minsize(980, 640)

        self.env_service = EnvService()
        self.import_service = ImportService(self.env_service)
        self.config_service = ConfigService()
        self.script_registry = ScriptRegistry()
        self.app_config = self.config_service.load_app_config()
        self.logger = LogService().get_logger()

        self.profile_cache: list[dict] = []
        self.current_group_name = "全部环境"
        self.script_trees: dict[str, ReorderableCheckboxTreeview] = {}
        self.running_futures: list[tuple[str, str, Future, str, list[str]]] = []
        self.env_custom_data = load_json(env_custom_data_path(), {})
        self.stats_counts = {"total": 0, "success": 0, "fail": 0}
        self.task_log_rows: dict[str, dict] = {}

        self.wallet_pwd_var = tk.StringVar(value=self.app_config.get("wallet_password", ""))
        self.max_workers_var = tk.IntVar(value=int(self.app_config.get("max_workers", 4)))
        self.current_max_workers = max(1, min(self.max_workers_var.get(), 9))
        self.script_execution_service = ScriptExecutionService(
            self.env_service,
            worker_pool=WorkerPool(max_workers=self.current_max_workers),
        )
        self.announcement_var = tk.StringVar(value="本地 Chrome 版本开发中：界面已对齐 AdsPower 版本，底层使用本地 profile 和 Chrome 进程。")
        self.auto_retry_var = tk.BooleanVar(value=False)

        self.setup_styles()
        self.setup_ui()
        self.refresh_all_data(silent=True)

    def _center_window(self, width: int, height: int) -> None:
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(width, max(screen_width - 80, 980))
        height = min(height, max(screen_height - 80, 640))
        x = max(int((screen_width / 2) - (width / 2)), 0)
        y = max(int((screen_height / 2) - (height / 2)), 0)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def setup_styles(self) -> None:
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.BG_COLOR = "#f0f8ff"
        self.FG_COLOR = "#333333"
        self.INPUT_BG = "white"
        self.PRIMARY_COLOR = "#1890ff"
        self.SUCCESS_COLOR = "#52c41a"
        self.WARNING_COLOR = "#faad14"
        self.ERROR_COLOR = "#ff4d4f"

        self.root.configure(bg=self.BG_COLOR)
        self.style.configure(".", background=self.BG_COLOR, foreground=self.FG_COLOR, font=("微软雅黑", 9))
        self.style.configure("TFrame", background=self.BG_COLOR)
        self.style.configure("TLabelframe", background=self.BG_COLOR, relief="solid", borderwidth=1)
        self.style.configure("TLabelframe.Label", background=self.BG_COLOR, foreground=self.PRIMARY_COLOR, font=("微软雅黑", 10, "bold"))
        self.style.configure("TButton", padding=(10, 5), relief="raised", background="#e6f7ff", foreground=self.FG_COLOR)
        self.style.map("TButton", background=[("active", "#bae7ff"), ("pressed", "#91d5ff")])
        self.style.configure("Primary.TButton", background=self.PRIMARY_COLOR, foreground="white", font=("微软雅黑", 9, "bold"))
        self.style.configure("Success.TButton", background=self.SUCCESS_COLOR, foreground="white", font=("微软雅黑", 10, "bold"))
        self.style.configure("Warning.TButton", background=self.WARNING_COLOR, foreground="white", font=("微软雅黑", 9, "bold"))
        self.style.configure("TEntry", fieldbackground=self.INPUT_BG, foreground="black", insertcolor="black")
        self.style.configure("TSpinbox", fieldbackground=self.INPUT_BG, foreground="black", arrowsize=20, arrowcolor=self.PRIMARY_COLOR)
        self.style.configure("TCombobox", fieldbackground=self.INPUT_BG, foreground="black", arrowcolor=self.PRIMARY_COLOR)
        self.style.configure("Treeview", background="white", foreground=self.FG_COLOR, fieldbackground="white", rowheight=30, font=("微软雅黑", 11))
        self.style.configure("Treeview.Heading", background="#fafafa", foreground=self.FG_COLOR, font=("微软雅黑", 10, "bold"), relief="raised")
        self.style.map("Treeview", background=[("selected", "#e6f7ff")], foreground=[("selected", "black")])
        self.style.configure("Horizontal.TProgressbar", background=self.PRIMARY_COLOR, troughcolor="#f0f0f0")
        self.style.configure("TNotebook.Tab", padding=[8, 2], font=("微软雅黑", 9))

    def setup_ui(self) -> None:
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.tab_console = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_console, text=" 任务控制台 ")
        self.setup_task_console(self.tab_console)

        self.tab_stats = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_stats, text=" 任务统计 ")
        self.setup_task_stats(self.tab_stats)

        self.tab_chat = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_chat, text=" 智能聊天数据 ")
        self.setup_smart_chat_data(self.tab_chat)

        self.tab_env_data = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_env_data, text=" 环境数据 ")
        self.setup_env_data_management(self.tab_env_data)

        self.tab_referral = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_referral, text=" 项目推荐链接分配 ")
        self.setup_referral_allocation(self.tab_referral)

    def setup_task_console(self, parent: ttk.Frame) -> None:
        left_frame = ttk.Frame(parent, width=300)
        left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(10, 5), pady=10)
        left_frame.pack_propagate(False)

        op_frame = ttk.LabelFrame(left_frame, text="脚本更新与公告", padding=10)
        op_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Button(op_frame, text="↻ 刷新本地脚本", command=self.reload_script_lists, width=16).pack(fill=tk.X)
        ttk.Label(op_frame, textvariable=self.announcement_var, foreground=self.ERROR_COLOR, font=("微软雅黑", 9, "bold"), wraplength=270).pack(fill=tk.X, pady=(6, 0))

        script_frame = ttk.LabelFrame(left_frame, text="任务脚本选择", padding=10)
        script_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        ttk.Label(script_frame, text="(提示: 可拖拽调整执行顺序)", font=("微软雅黑", 8), foreground="#888").pack(pady=(0, 5))
        self.script_notebook = ttk.Notebook(script_frame)
        self.script_notebook.pack(fill=tk.BOTH, expand=True)
        self.reload_script_lists()

        setting_frame = ttk.LabelFrame(left_frame, text="运行设置", padding=10)
        setting_frame.pack(fill=tk.X)
        tk.Label(setting_frame, text="请根据电脑配置调整运行的窗口数量(最大为9)", font=("微软雅黑", 9, "bold"), fg=self.ERROR_COLOR, bg=self.BG_COLOR).pack(anchor="w", pady=(0, 5))
        ttk.Label(setting_frame, text="同时运行窗口数:").pack(anchor="w", pady=(0, 5))
        ttk.Spinbox(setting_frame, from_=1, to=9, textvariable=self.max_workers_var, font=("微软雅黑", 12), width=15).pack(fill=tk.X, pady=(0, 10), ipady=5)

        right_frame = ttk.Frame(parent)
        right_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(5, 10), pady=10)

        top_frame = ttk.LabelFrame(right_frame, text="全局配置", padding=10)
        top_frame.pack(anchor="w", fill=tk.X, pady=(0, 10))
        ttk.Label(top_frame, text="运行模式:").grid(row=0, column=0, padx=5, sticky="e")
        ttk.Label(top_frame, text="本地 Chrome Runtime", foreground=self.PRIMARY_COLOR, font=("微软雅黑", 10, "bold")).grid(row=0, column=1, padx=5, sticky="w")
        ttk.Button(top_frame, text="保存配置", command=self.save_current_config, style="Primary.TButton").grid(row=0, column=3, padx=5, sticky="w")
        ttk.Label(top_frame, text="钱包密码:").grid(row=1, column=0, padx=5, pady=5, sticky="e")
        self.wallet_entry = ttk.Entry(top_frame, textvariable=self.wallet_pwd_var, show="*", width=40)
        self.wallet_entry.grid(row=1, column=1, padx=5, pady=5, sticky="w")
        self.show_wallet_btn = ttk.Button(top_frame, text="显示", width=6, command=self.toggle_wallet_visibility)
        self.show_wallet_btn.grid(row=1, column=2, padx=5, pady=5)
        ttk.Button(top_frame, text="清空", width=6, command=self.clear_wallet_password).grid(row=1, column=3, padx=5, pady=5, sticky="w")
        ttk.Button(top_frame, text="❌ 关闭程序", command=self.root.destroy, style="Warning.TButton", width=12).grid(row=0, column=4, rowspan=2, padx=20, sticky="e")
        top_frame.columnconfigure(1, weight=1)

        main_paned = ttk.PanedWindow(right_frame, orient=tk.VERTICAL)
        main_paned.pack(fill=tk.BOTH, expand=True)

        env_frame = ttk.LabelFrame(main_paned, text="环境列表", padding=10)
        self.setup_env_toolbar(env_frame)
        self.setup_env_tree(env_frame)
        main_paned.add(env_frame, weight=4)

        bottom_container = ttk.Frame(main_paned)
        header_frame = ttk.Frame(bottom_container)
        header_frame.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(header_frame, text="执行控制台", font=("微软雅黑", 10, "bold"), foreground=self.PRIMARY_COLOR).pack(side=tk.LEFT)
        ttk.Button(header_frame, text="清空日志", command=self.clear_console_log, width=8).pack(side=tk.RIGHT, padx=5)
        content_frame = ttk.Frame(bottom_container, style="TLabelframe", padding=1)
        content_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = scrolledtext.ScrolledText(content_frame, height=8, font=("Consolas", 9), state="disabled", bg="#2b2b2b", fg="#e0e0e0", relief="flat")
        self.log_text.pack(fill=tk.BOTH, expand=True)
        main_paned.add(bottom_container, weight=1)

    def setup_env_toolbar(self, parent: ttk.LabelFrame) -> None:
        filter_bar = ttk.Frame(parent)
        filter_bar.pack(fill=tk.X, pady=5)
        row1 = ttk.Frame(filter_bar)
        row1.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(row1, text="环境分组:").pack(side=tk.LEFT, padx=5)
        self.group_combo = ttk.Combobox(row1, state="readonly", width=15)
        self.group_combo.pack(side=tk.LEFT, padx=5)
        self.group_combo.bind("<<ComboboxSelected>>", self.on_group_selected)
        ttk.Button(row1, text="刷新", command=self.refresh_all_data, style="Primary.TButton", width=6).pack(side=tk.LEFT, padx=5)
        ttk.Separator(row1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10)
        ttk.Label(row1, text="范围选择:").pack(side=tk.LEFT, padx=5)
        self.range_start = ttk.Entry(row1, width=5)
        self.range_start.pack(side=tk.LEFT)
        ttk.Label(row1, text="-").pack(side=tk.LEFT)
        self.range_end = ttk.Entry(row1, width=5)
        self.range_end.pack(side=tk.LEFT)
        ttk.Button(row1, text="选中", command=self.select_range, width=6).pack(side=tk.LEFT, padx=5)
        ttk.Separator(row1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10)
        ttk.Button(row1, text="全选", command=self.select_all_envs, width=6).pack(side=tk.LEFT, padx=5)
        ttk.Button(row1, text="全不选", command=self.unselect_all_envs, width=6).pack(side=tk.LEFT, padx=5)
        self.selection_label = ttk.Label(row1, text="已选中: 0", font=("微软雅黑", 10, "bold"), foreground=self.PRIMARY_COLOR)
        self.selection_label.pack(side=tk.RIGHT, padx=10)

        row2 = ttk.Frame(filter_bar)
        row2.pack(fill=tk.X, pady=(0, 5))
        ttk.Button(row2, text="新建环境", command=self.create_env_action, width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(row2, text="修改环境", command=self.modify_env_action, width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(row2, text="删除环境", command=self.delete_env_action, style="Warning.TButton", width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(row2, text="导入XLSX", command=self.import_profiles, width=10).pack(side=tk.LEFT, padx=5)
        ttk.Separator(row2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=15)
        ttk.Button(row2, text="打开浏览器", command=self.open_selected_browsers, width=12).pack(side=tk.LEFT, padx=5)
        ttk.Button(row2, text="关闭所有环境", command=self.close_all_browsers, style="Warning.TButton", width=12).pack(side=tk.LEFT, padx=5)

        row3 = ttk.Frame(filter_bar)
        row3.pack(fill=tk.X)
        ttk.Button(row3, text="▶ 开始执行任务", command=self.run_rpa_task, style="Success.TButton", width=15).pack(side=tk.LEFT, padx=5)
        ttk.Button(row3, text="⏹ 停止任务", command=self.close_selected_browsers, style="Warning.TButton", width=12).pack(side=tk.LEFT, padx=5)
        ttk.Button(row3, text="🗑 清空队列", command=self.clear_pending_tasks, width=12).pack(side=tk.LEFT, padx=5)
        self.retry_chk_label = ttk.Label(row3, text="☐ 任务完成后自动重试失败任务", cursor="hand2", font=("微软雅黑", 12, "bold"))
        self.retry_chk_label.pack(side=tk.LEFT, padx=10)
        self.retry_chk_label.bind("<Button-1>", self.toggle_auto_retry)

    def setup_env_tree(self, parent: ttk.LabelFrame) -> None:
        tree_frame = ttk.Frame(parent)
        tree_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        tree_scroll = ttk.Scrollbar(tree_frame)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        columns = ("checked", "seq", "name", "id", "group", "proxy", "status")
        self.tree = CheckboxTreeview(tree_frame, columns=columns, show="headings", yscrollcommand=tree_scroll.set, selectmode="none")
        headings = {"checked": "选择", "seq": "编号", "name": "环境名称", "id": "环境 ID", "group": "分组名称", "proxy": "代理", "status": "状态"}
        widths = {"checked": 60, "seq": 0, "name": 200, "id": 140, "group": 120, "proxy": 180, "status": 100}
        for column in columns:
            self.tree.heading(column, text=headings[column])
            if column == "seq":
                self.tree.column(column, width=0, minwidth=0, stretch=False, anchor="center")
            else:
                self.tree.column(column, width=widths[column], anchor="center")
        self.tree.pack(fill=tk.BOTH, expand=True)
        tree_scroll.config(command=self.tree.yview)
        self.tree.bind("<<CheckboxChanged>>", lambda _event: self.update_selection_count())

    def setup_task_stats(self, parent: ttk.Frame) -> None:
        stats_notebook = ttk.Notebook(parent)
        stats_notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        detail_page = ttk.Frame(stats_notebook)
        stats_notebook.add(detail_page, text=" 详细执行记录 ")
        self.setup_stats_detail_ui(detail_page)

        failed_page = ttk.Frame(stats_notebook)
        stats_notebook.add(failed_page, text=" 失败任务归集 ")
        toolbar = ttk.Frame(failed_page)
        toolbar.pack(fill=tk.X, pady=8)
        ttk.Button(toolbar, text="🔄 重新执行全部失败任务", command=self.retry_failed_tasks, style="Primary.TButton", width=22).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="清空列表", command=lambda: self.failed_tree.delete(*self.failed_tree.get_children()), width=10).pack(side=tk.RIGHT)
        cols = ("time", "env_name", "user_id", "status", "info")
        self.failed_tree = ttk.Treeview(failed_page, columns=cols, show="headings", selectmode="extended")
        for col, text in zip(cols, ["时间", "环境名称", "环境 ID", "状态", "待执行剩余脚本"]):
            self.failed_tree.heading(col, text=text)
            self.failed_tree.column(col, width=160 if col != "info" else 420, anchor="center")
        self.failed_tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

    def setup_stats_detail_ui(self, parent: ttk.Frame) -> None:
        stats_header = ttk.Frame(parent, padding=5)
        stats_header.pack(fill=tk.X, padx=5, pady=(5, 0))
        self.stats_vars = {
            "total": tk.StringVar(value="0"),
            "success": tk.StringVar(value="0"),
            "fail": tk.StringVar(value="0"),
            "rate": tk.StringVar(value="0%"),
        }

        def create_card(title: str, value_var: tk.StringVar, color: str) -> None:
            frame = ttk.LabelFrame(stats_header, text=title, padding=10)
            frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5)
            ttk.Label(frame, textvariable=value_var, font=("Arial", 24, "bold"), foreground=color, anchor="center").pack(fill=tk.BOTH, expand=True)

        create_card("脚本执行次数", self.stats_vars["total"], self.PRIMARY_COLOR)
        create_card("成功次数", self.stats_vars["success"], self.SUCCESS_COLOR)
        create_card("失败次数", self.stats_vars["fail"], self.ERROR_COLOR)
        create_card("成功率", self.stats_vars["rate"], "#333333")

        detail_frame = ttk.LabelFrame(parent, text="执行详情列表", padding=10)
        detail_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        toolbar = ttk.Frame(detail_frame)
        toolbar.pack(fill=tk.X, pady=(0, 5))
        ttk.Button(toolbar, text="清空记录", command=self.clear_stats, width=10).pack(side=tk.RIGHT)

        tree_container = ttk.Frame(detail_frame)
        tree_container.pack(fill=tk.BOTH, expand=True)
        cols = ("time", "env_name", "user_id", "script", "status", "info")
        self.stats_tree = ttk.Treeview(tree_container, columns=cols, show="headings", selectmode="browse", height=8)
        headings = {
            "time": "时间",
            "env_name": "环境名称",
            "user_id": "环境 ID",
            "script": "脚本名称",
            "status": "状态",
            "info": "详细信息",
        }
        widths = {"time": 100, "env_name": 140, "user_id": 130, "script": 160, "status": 80, "info": 420}
        for col in cols:
            self.stats_tree.heading(col, text=headings[col])
            self.stats_tree.column(col, width=widths[col], anchor="center" if col != "info" else "w")
        scroll = ttk.Scrollbar(tree_container, orient=tk.VERTICAL, command=self.stats_tree.yview)
        self.stats_tree.configure(yscrollcommand=scroll.set)
        self.stats_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        detail_viewer_frame = ttk.LabelFrame(parent, text="选中行详情面板", padding=5)
        detail_viewer_frame.pack(fill=tk.X, padx=10, pady=(0, 10))
        self.row_detail_text = tk.Text(detail_viewer_frame, height=4, font=("微软雅黑", 9), wrap=tk.WORD, bg="#f9f9f9", fg="#333333", padx=10, pady=5)
        self.row_detail_text.pack(fill=tk.X, expand=True)
        self.row_detail_text.config(state=tk.DISABLED)

        self.stats_tree.tag_configure("success", foreground=self.SUCCESS_COLOR)
        self.stats_tree.tag_configure("fail", foreground=self.ERROR_COLOR)
        self.stats_tree.bind("<<TreeviewSelect>>", self.on_stats_tree_select)

    def setup_simple_json_tab(self, parent: ttk.Frame, file_name: str, title: str) -> None:
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill=tk.X, padx=10, pady=10)
        path = project_root() / file_name
        ttk.Label(toolbar, text=f"{title} ({file_name})", font=("微软雅黑", 10, "bold"), foreground=self.PRIMARY_COLOR).pack(side=tk.LEFT)
        text = scrolledtext.ScrolledText(parent, font=("Consolas", 10), bg="white")
        text.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        payload = load_json(path, {})
        text.insert("1.0", json.dumps(payload, ensure_ascii=False, indent=2))

        def save() -> None:
            try:
                atomic_write_json(path, json.loads(text.get("1.0", "end")))
                messagebox.showinfo("成功", f"{title}已保存")
            except Exception as exc:
                messagebox.showerror("错误", str(exc))

        ttk.Button(toolbar, text="💾 保存所有数据", command=save, style="Primary.TButton").pack(side=tk.RIGHT, padx=5)

    def setup_smart_chat_data(self, parent: ttk.Frame) -> None:
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill=tk.X, padx=10, pady=10)
        ttk.Label(toolbar, text="智能聊天数据 (双击内容进行编辑)", font=("微软雅黑", 10, "bold"), foreground=self.PRIMARY_COLOR).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="添加内容", command=self.add_chat_data).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="编辑选中", command=self.edit_chat_data).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="删除选中", command=self.delete_chat_data).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="清空所有", command=self.clear_chat_data).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="导入文件", command=self.import_chat_data).pack(side=tk.LEFT, padx=(15, 5))
        ttk.Button(toolbar, text="导出文件", command=self.export_chat_data).pack(side=tk.LEFT, padx=5)
        self.chat_count_label = ttk.Label(toolbar, text="(共 0 条数据)", foreground="#666666")
        self.chat_count_label.pack(side=tk.RIGHT, padx=10)

        table_frame = ttk.Frame(parent)
        table_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        self.chat_tree = ttk.Treeview(table_frame, columns=("seq", "content"), show="headings", selectmode="extended")
        self.chat_tree.heading("seq", text="序号")
        self.chat_tree.heading("content", text="内容")
        self.chat_tree.column("seq", width=70, anchor="center")
        self.chat_tree.column("content", width=760, anchor="w")
        scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.chat_tree.yview)
        self.chat_tree.configure(yscrollcommand=scroll.set)
        self.chat_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.chat_tree.bind("<Double-1>", lambda _event: self.edit_chat_data())
        self.refresh_chat_list()

    def chat_data_path(self):
        return smart_chat_data_path()

    def load_chat_data(self) -> list[str]:
        data = load_json(self.chat_data_path(), [])
        if not isinstance(data, list):
            return []
        return [str(item.get("content", "")) if isinstance(item, dict) else str(item) for item in data]

    def save_chat_data(self, data: list[str]) -> None:
        atomic_write_json(self.chat_data_path(), data)

    def refresh_chat_list(self) -> None:
        if not hasattr(self, "chat_tree"):
            return
        self.chat_tree.delete(*self.chat_tree.get_children())
        data = self.load_chat_data()
        for index, content in enumerate(data, start=1):
            self.chat_tree.insert("", tk.END, iid=str(index - 1), values=(index, content))
        self.chat_count_label.config(text=f"(共 {len(data)} 条数据)")

    def add_chat_data(self) -> None:
        content = simpledialog.askstring("添加内容", "请输入聊天/评论内容:", parent=self.root)
        if content:
            data = self.load_chat_data()
            data.append(content)
            self.save_chat_data(data)
            self.refresh_chat_list()

    def edit_chat_data(self) -> None:
        selection = self.chat_tree.selection()
        if not selection:
            messagebox.showwarning("提示", "请先选择要编辑的行")
            return
        item_id = selection[0]
        values = self.chat_tree.item(item_id, "values")
        old_content = values[1] if len(values) > 1 else ""
        new_content = simpledialog.askstring("编辑内容", "修改内容:", initialvalue=old_content, parent=self.root)
        if new_content is None:
            return
        data = self.load_chat_data()
        index = int(item_id)
        if 0 <= index < len(data):
            data[index] = new_content
            self.save_chat_data(data)
            self.refresh_chat_list()

    def delete_chat_data(self) -> None:
        selection = self.chat_tree.selection()
        if not selection:
            messagebox.showwarning("提示", "请先选择要删除的行")
            return
        if not messagebox.askyesno("确认", f"确定要删除选中的 {len(selection)} 条数据吗？"):
            return
        data = self.load_chat_data()
        for index in sorted((int(item) for item in selection), reverse=True):
            if 0 <= index < len(data):
                del data[index]
        self.save_chat_data(data)
        self.refresh_chat_list()

    def clear_chat_data(self) -> None:
        if messagebox.askyesno("危险操作", "确定要清空所有智能聊天数据吗？"):
            self.save_chat_data([])
            self.refresh_chat_list()

    def import_chat_data(self) -> None:
        file_path = filedialog.askopenfilename(title="导入智能聊天数据", filetypes=[("Text/JSON", "*.txt *.json"), ("All Files", "*.*")])
        if not file_path:
            return
        try:
            if file_path.endswith(".json"):
                with open(file_path, "r", encoding="utf-8") as file:
                    payload = json.load(file)
                new_data = [str(item.get("content", "")) if isinstance(item, dict) else str(item) for item in payload if str(item).strip()] if isinstance(payload, list) else []
            else:
                with open(file_path, "r", encoding="utf-8") as file:
                    new_data = [line.strip() for line in file if line.strip()]
        except Exception as exc:
            messagebox.showerror("错误", f"导入失败: {exc}")
            return
        data = self.load_chat_data()
        data.extend(new_data)
        self.save_chat_data(data)
        self.refresh_chat_list()
        messagebox.showinfo("成功", f"成功导入 {len(new_data)} 条数据")

    def export_chat_data(self) -> None:
        file_path = filedialog.asksaveasfilename(title="导出智能聊天数据", defaultextension=".txt", filetypes=[("Text Files", "*.txt"), ("JSON Files", "*.json")])
        if not file_path:
            return
        data = self.load_chat_data()
        try:
            if file_path.endswith(".json"):
                with open(file_path, "w", encoding="utf-8") as file:
                    json.dump(data, file, ensure_ascii=False, indent=2)
            else:
                with open(file_path, "w", encoding="utf-8") as file:
                    file.write("\n".join(data))
        except Exception as exc:
            messagebox.showerror("错误", f"导出失败: {exc}")
            return
        messagebox.showinfo("成功", "导出成功")

    def setup_referral_allocation(self, parent: ttk.Frame) -> None:
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill=tk.X, padx=10, pady=10)
        ttk.Label(toolbar, text="项目推荐链接分配 (双击推荐链接进行编辑)", font=("微软雅黑", 10, "bold"), foreground=self.PRIMARY_COLOR).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="保存所有数据", command=self.save_referral_data, style="Primary.TButton").pack(side=tk.RIGHT, padx=5)
        ttk.Button(toolbar, text="刷新列表", command=self.refresh_referral_list).pack(side=tk.RIGHT, padx=5)

        table_frame = ttk.Frame(parent)
        table_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        self.referral_tree = ttk.Treeview(table_frame, columns=("script_name", "referral_link"), show="headings", selectmode="browse")
        self.referral_tree.heading("script_name", text="项目名称")
        self.referral_tree.heading("referral_link", text="推荐链接")
        self.referral_tree.column("script_name", width=240, anchor="w")
        self.referral_tree.column("referral_link", width=720, anchor="w")
        y_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.referral_tree.yview)
        x_scroll = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=self.referral_tree.xview)
        self.referral_tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.referral_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)
        self.referral_tree.bind("<Double-1>", self.on_referral_double_click)
        self.refresh_referral_list()

    def referral_data_path(self):
        return referral_links_path()

    def load_referral_rows(self) -> tuple[dict, dict]:
        name_reflect = load_json(project_root() / "scripts_name_reflect.json", {})
        script_categories = load_json(project_root() / "scripts" / "script_categories.json", {})
        if not isinstance(name_reflect, dict):
            name_reflect = {}
        if not isinstance(script_categories, dict):
            script_categories = {}
        return name_reflect, script_categories

    def refresh_referral_list(self) -> None:
        if not hasattr(self, "referral_tree"):
            return
        self.referral_tree.delete(*self.referral_tree.get_children())
        name_reflect, script_categories = self.load_referral_rows()
        referral_data = load_json(self.referral_data_path(), {})
        if not isinstance(referral_data, dict):
            referral_data = {}
        self.display_to_module = {}
        for display_name in sorted(script_categories.get("初次任务脚本", [])):
            module_name = name_reflect.get(display_name, display_name)
            self.display_to_module[display_name] = module_name
            link = referral_data.get(module_name, referral_data.get(display_name, ""))
            self.referral_tree.insert("", tk.END, values=(display_name, link))
        self.gui_log("推荐链接列表已刷新")

    def save_referral_data(self) -> None:
        data = load_json(self.referral_data_path(), {})
        if not isinstance(data, dict):
            data = {}
        count = 0
        for item_id in self.referral_tree.get_children():
            values = self.referral_tree.item(item_id, "values")
            if len(values) < 2:
                continue
            display_name, link = values[0], str(values[1]).strip()
            module_name = self.display_to_module.get(display_name, display_name)
            data[module_name] = link
            count += 1
        atomic_write_json(self.referral_data_path(), data)
        messagebox.showinfo("成功", f"推荐链接数据已保存 ({count} 条更新)")

    def on_referral_double_click(self, event) -> None:
        if self.referral_tree.identify_region(event.x, event.y) != "cell":
            return
        if self.referral_tree.identify_column(event.x) != "#2":
            return
        item_id = self.referral_tree.identify_row(event.y)
        if not item_id:
            return
        values = list(self.referral_tree.item(item_id, "values"))
        old_link = values[1] if len(values) > 1 else ""
        new_link = simpledialog.askstring("编辑推荐链接", values[0], initialvalue=old_link, parent=self.root)
        if new_link is None:
            return
        values[1] = new_link
        self.referral_tree.item(item_id, values=values)

    def setup_env_data_management(self, parent: ttk.Frame) -> None:
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill=tk.X, padx=10, pady=10)
        ttk.Label(toolbar, text="环境自定义数据管理 (双击单元格进行编辑)", font=("微软雅黑", 10, "bold"), foreground=self.PRIMARY_COLOR).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="💾 保存所有数据", command=self.save_env_custom_data, style="Primary.TButton").pack(side=tk.RIGHT, padx=5)
        ttk.Button(toolbar, text="🔄 刷新列表", command=self.refresh_env_data_list).pack(side=tk.RIGHT, padx=5)
        table_frame = ttk.Frame(parent)
        table_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        x_scroll = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL)
        y_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL)
        self.env_data_cols = ["env_id", "env_name"] + [f"data{i}" for i in range(1, 14)]
        self.env_data_tree = ttk.Treeview(table_frame, columns=self.env_data_cols, show="headings", xscrollcommand=x_scroll.set, yscrollcommand=y_scroll.set)
        x_scroll.config(command=self.env_data_tree.xview)
        y_scroll.config(command=self.env_data_tree.yview)
        x_scroll.pack(side=tk.BOTTOM, fill=tk.X)
        y_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        for col in self.env_data_cols:
            self.env_data_tree.heading(col, text="环境 ID" if col == "env_id" else "环境名称" if col == "env_name" else col)
            self.env_data_tree.column(col, width=130, anchor="center")
        self.env_data_tree.pack(fill=tk.BOTH, expand=True)
        self.env_data_tree.bind("<Double-1>", self.edit_env_data_cell)

    def reload_script_lists(self) -> None:
        if not hasattr(self, "script_notebook"):
            return
        for tab_id in self.script_notebook.tabs():
            self.script_notebook.forget(tab_id)
        self.script_trees.clear()
        categories = ["每日脚本", "初次任务脚本", "登陆脚本", "白名单项目", "暂停项目"]
        catalog = self.script_registry.load_catalog()
        grouped = {category: [] for category in categories}
        for module_name, meta in sorted(catalog.items()):
            if not meta.get("enabled", True) or meta.get("hidden_in_gui", False):
                continue
            category = self.normalize_script_category(module_name, meta.get("category", ""))
            grouped.setdefault(category, []).append((module_name, meta.get("display_name") or module_name))
        for category in categories:
            tab = ttk.Frame(self.script_notebook)
            self.script_notebook.add(tab, text=category)
            tree = ReorderableCheckboxTreeview(tab, columns=("checked", "name"), show="headings", selectmode="none")
            tree.heading("checked", text="选择")
            tree.heading("name", text="脚本名称")
            tree.column("checked", width=40, anchor="center")
            tree.column("name", width=170)
            scroll = ttk.Scrollbar(tab, orient=tk.VERTICAL, command=tree.yview)
            tree.configure(yscrollcommand=scroll.set)
            tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            scroll.pack(side=tk.RIGHT, fill=tk.Y)
            for module_name, display_name in grouped.get(category, []):
                tree.insert("", tk.END, iid=module_name, values=("☐", display_name))
            self.script_trees[category] = tree
        self.gui_log("脚本列表已刷新")

    @staticmethod
    def normalize_script_category(module_name: str, category: str) -> str:
        if category in {"Login", "Wallet Import", "登陆脚本"} or module_name.startswith(("login_", "import_")):
            return "登陆脚本"
        if category == "初次任务脚本" or module_name.endswith("_first"):
            return "初次任务脚本"
        if category in {"白名单项目", "暂停项目"}:
            return category
        return "每日脚本"

    def gui_log(self, message: str, level: str = "info") -> None:
        self.logger.info(message)
        if not hasattr(self, "log_text"):
            return
        prefix = {"info": "[INFO]", "success": "[OK]", "warning": "[WARN]", "error": "[ERROR]"}.get(level, "[INFO]")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{prefix} {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def profile_display_name(self, profile_id: str) -> str:
        for profile in self.profile_cache:
            if profile.get("profile_id") == profile_id:
                return profile.get("name") or profile_id
        try:
            return self.env_service.get_profile(profile_id).get("profile", {}).get("name") or profile_id
        except Exception:
            return profile_id

    def append_csv_log(self, file_name: str, headers: list[str], row: list[str]) -> None:
        log_dir = logs_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        file_path = log_dir / file_name
        should_write_header = not file_path.exists() or file_path.stat().st_size == 0
        with open(file_path, "a", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            if should_write_header:
                writer.writerow(headers)
            writer.writerow(row)

    def record_task_log(self, task_id: str, env_name: str, profile_id: str, scripts: list[str], status: str, detail: str = "") -> None:
        row = {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "task_id": task_id,
            "env_name": env_name,
            "profile_id": profile_id,
            "scripts": " -> ".join(scripts),
            "status": status,
            "detail": detail,
        }
        self.task_log_rows[task_id] = row
        self.append_csv_log(
            "task_list.csv",
            ["时间", "任务ID", "环境名称", "环境ID", "脚本列表", "状态", "说明"],
            [row["time"], row["task_id"], row["env_name"], row["profile_id"], row["scripts"], row["status"], row["detail"]],
        )

    def record_detail_log(self, profile_id: str, script_name: str, status: str, detail: str) -> None:
        self.append_csv_log(
            "execution_detail.csv",
            ["时间", "环境名称", "环境ID", "脚本名称", "状态", "详细信息"],
            [datetime.now().strftime("%Y-%m-%d %H:%M:%S"), self.profile_display_name(profile_id), profile_id, script_name, status, detail],
        )

    def add_stats_record(self, profile_id: str, script_name: str, status: str, detail: str, tag: str) -> None:
        if not hasattr(self, "stats_tree"):
            return
        env_name = self.profile_display_name(profile_id)
        now = datetime.now().strftime("%H:%M:%S")
        values = (now, env_name, profile_id, script_name, status, detail)
        self.stats_tree.insert("", tk.END, values=values, tags=(tag,))
        self.record_detail_log(profile_id, script_name, status, detail)
        self.stats_counts["total"] += 1
        if tag == "success":
            self.stats_counts["success"] += 1
        elif tag == "fail":
            self.stats_counts["fail"] += 1
        self.refresh_stats_summary()

    def refresh_stats_summary(self) -> None:
        if not hasattr(self, "stats_vars"):
            return
        total = self.stats_counts["total"]
        success = self.stats_counts["success"]
        fail = self.stats_counts["fail"]
        rate = f"{(success / total * 100):.1f}%" if total else "0%"
        self.stats_vars["total"].set(str(total))
        self.stats_vars["success"].set(str(success))
        self.stats_vars["fail"].set(str(fail))
        self.stats_vars["rate"].set(rate)

    def on_stats_tree_select(self, _event=None) -> None:
        if not hasattr(self, "stats_tree") or not hasattr(self, "row_detail_text"):
            return
        selection = self.stats_tree.selection()
        detail = ""
        if selection:
            values = self.stats_tree.item(selection[0], "values")
            if values:
                detail = str(values[-1])
        self.row_detail_text.config(state=tk.NORMAL)
        self.row_detail_text.delete("1.0", tk.END)
        self.row_detail_text.insert("1.0", detail)
        self.row_detail_text.config(state=tk.DISABLED)

    def clear_stats(self) -> None:
        if hasattr(self, "stats_tree"):
            self.stats_tree.delete(*self.stats_tree.get_children())
        self.stats_counts = {"total": 0, "success": 0, "fail": 0}
        self.refresh_stats_summary()
        if hasattr(self, "row_detail_text"):
            self.row_detail_text.config(state=tk.NORMAL)
            self.row_detail_text.delete("1.0", tk.END)
            self.row_detail_text.config(state=tk.DISABLED)

    def refresh_all_data(self, silent: bool = False) -> None:
        self.profile_cache = self.env_service.list_profiles()
        groups = ["全部环境"] + sorted({item.get("group_name") or "default" for item in self.profile_cache})
        self.group_combo["values"] = groups
        if self.current_group_name not in groups:
            self.current_group_name = "全部环境"
        self.group_combo.set(self.current_group_name)
        self.render_profile_tree()
        if hasattr(self, "env_data_tree"):
            self.refresh_env_data_list()
        if not silent:
            self.gui_log(f"已加载 {len(self.profile_cache)} 个本地环境")

    def render_profile_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        filtered = [
            profile for profile in self.profile_cache
            if self.current_group_name == "全部环境" or profile.get("group_name") == self.current_group_name
        ]
        for index, profile in enumerate(filtered, start=1):
            profile_id = profile["profile_id"]
            bundle = self.env_service.get_profile(profile_id)
            proxy = bundle.get("proxy", {})
            runtime = self.env_service.get_profile_runtime(profile_id)
            proxy_summary = self.format_proxy(proxy)
            self.tree.insert(
                "",
                tk.END,
                iid=profile_id,
                values=("☐", index, profile["name"], profile_id, profile.get("group_name", "default"), proxy_summary, "运行中" if runtime.get("running") else "空闲"),
            )
        self.update_selection_count()

    @staticmethod
    def format_proxy(proxy: dict) -> str:
        if not proxy or not proxy.get("host"):
            return "noproxy"
        return f'{proxy.get("proxy_type") or "http"}://{proxy.get("host")}:{proxy.get("port") or ""}'

    def on_group_selected(self, _event=None) -> None:
        self.current_group_name = self.group_combo.get() or "全部环境"
        self.render_profile_tree()

    def update_selection_count(self, _event=None) -> None:
        self.selection_label.config(text=f"已选中: {len(self.tree.get_checked_items())}")

    def select_all_envs(self) -> None:
        self.tree.check_all()
        self.update_selection_count()

    def unselect_all_envs(self) -> None:
        self.tree.uncheck_all()
        self.update_selection_count()

    def select_range(self) -> None:
        try:
            start = int(self.range_start.get())
            end = int(self.range_end.get())
        except ValueError:
            messagebox.showwarning("提示", "请输入有效的编号范围")
            return
        if start > end:
            start, end = end, start
        for item_id in self.tree.get_children():
            values = self.tree.item(item_id, "values")
            if values and start <= int(values[1]) <= end:
                self.tree.item(item_id, values=("☑",) + tuple(values[1:]))
        self.update_selection_count()

    def get_selected_profile_ids(self) -> list[str]:
        return self.tree.get_checked_items()

    def get_selected_scripts(self) -> list[str]:
        selected = []
        for tree in self.script_trees.values():
            selected.extend(tree.get_checked_items())
        return selected

    def selected_profile_id_for_edit(self) -> str | None:
        selected = self.get_selected_profile_ids()
        if len(selected) != 1:
            messagebox.showwarning("提示", "请选择一个（且仅一个）环境")
            return None
        return selected[0]

    def create_env_action(self) -> None:
        self.open_env_dialog()

    def modify_env_action(self) -> None:
        profile_id = self.selected_profile_id_for_edit()
        if profile_id:
            self.open_env_dialog(profile_id)

    def open_env_dialog(self, profile_id: str | None = None) -> None:
        existing = self.env_service.get_profile(profile_id) if profile_id else None
        profile = existing.get("profile", {}) if existing else {}
        proxy = existing.get("proxy", {}) if existing else {}
        dialog = tk.Toplevel(self.root)
        dialog.title("新建环境" if profile_id is None else "修改环境")
        dialog.geometry("500x520")
        dialog.configure(bg=self.BG_COLOR)
        frame = ttk.Frame(dialog, padding=20)
        frame.pack(fill=tk.BOTH, expand=True)

        fields = {
            "name": tk.StringVar(value=profile.get("name", "")),
            "group": tk.StringVar(value=profile.get("group_name", "default")),
            "proxy_type": tk.StringVar(value=proxy.get("proxy_type") or "noproxy"),
            "proxy_host": tk.StringVar(value=proxy.get("host", "")),
            "proxy_port": tk.StringVar(value=str(proxy.get("port") or "")),
            "proxy_user": tk.StringVar(value=proxy.get("username", "")),
            "proxy_password": tk.StringVar(value=proxy.get("password", "")),
            "remark": tk.StringVar(value=profile.get("remark", "")),
        }
        labels = [
            ("环境名称:", "name"),
            ("所属分组:", "group"),
            ("代理类型:", "proxy_type"),
            ("代理主机:", "proxy_host"),
            ("代理端口:", "proxy_port"),
            ("代理账号:", "proxy_user"),
            ("代理密码:", "proxy_password"),
            ("备注:", "remark"),
        ]
        for row, (label, key) in enumerate(labels):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="e", pady=8)
            if key == "proxy_type":
                widget = ttk.Combobox(frame, textvariable=fields[key], values=["noproxy", "http", "socks5"], state="readonly", width=30)
            else:
                widget = ttk.Entry(frame, textvariable=fields[key], width=32, show="*" if key == "proxy_password" else "")
            widget.grid(row=row, column=1, sticky="w", pady=8)

        def save() -> None:
            name = fields["name"].get().strip()
            if not name:
                messagebox.showwarning("提示", "环境名称不能为空", parent=dialog)
                return
            proxy_payload = {
                "proxy_type": "" if fields["proxy_type"].get() == "noproxy" else fields["proxy_type"].get(),
                "host": fields["proxy_host"].get().strip(),
                "port": int(fields["proxy_port"].get() or 0),
                "username": fields["proxy_user"].get().strip(),
                "password": fields["proxy_password"].get(),
            }
            try:
                if profile_id:
                    self.env_service.update_profile(profile_id, name=name, group_name=fields["group"].get().strip() or "default", remark=fields["remark"].get(), proxy=proxy_payload)
                else:
                    self.env_service.create_profile(name=name, group_name=fields["group"].get().strip() or "default", remark=fields["remark"].get(), proxy=proxy_payload)
            except Exception as exc:
                messagebox.showerror("错误", str(exc), parent=dialog)
                return
            dialog.destroy()
            self.refresh_all_data()

        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=len(labels), column=0, columnspan=2, sticky="e", pady=20)
        ttk.Button(btn_frame, text="取消", command=dialog.destroy).pack(side=tk.RIGHT, padx=10)
        ttk.Button(btn_frame, text="保存", command=save, style="Primary.TButton").pack(side=tk.RIGHT)

    def delete_env_action(self) -> None:
        profile_ids = self.get_selected_profile_ids()
        if not profile_ids:
            messagebox.showwarning("提示", "请至少选择一个环境")
            return
        if not messagebox.askyesno("危险操作确认", f"确定要删除 {len(profile_ids)} 个环境数据吗？"):
            return
        self.env_service.delete_profiles(profile_ids)
        self.refresh_all_data()
        self.gui_log(f"已删除 {len(profile_ids)} 个环境", level="warning")

    def import_profiles(self) -> None:
        file_path = filedialog.askopenfilename(title="导入环境", filetypes=[("Excel Files", "*.xlsx"), ("All Files", "*.*")])
        if not file_path:
            return
        try:
            result = self.import_service.import_profiles_from_xlsx(file_path)
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc))
            return
        self.refresh_all_data()
        self.gui_log(f"导入完成: 新建 {result['created']}，更新 {result['updated']}", level="success")

    def open_selected_browsers(self) -> None:
        profile_ids = self.get_selected_profile_ids()
        if not profile_ids:
            messagebox.showwarning("提示", "请先选择至少一个环境")
            return
        total = len(profile_ids)
        for index, profile_id in enumerate(profile_ids, start=1):
            try:
                layout = self.compute_profile_window_layout(total, index)
                result = self.env_service.start_profile(profile_id, launch_args=layout)
                self.gui_log(f"环境 {profile_id} 打开成功 pid={result.get('pid')} port={result.get('debug_port')}", level="success")
            except Exception as exc:
                self.gui_log(f"环境 {profile_id} 打开失败: {exc}", level="error")
        self.refresh_all_data(silent=True)

    def close_selected_browsers(self) -> None:
        profile_ids = self.get_selected_profile_ids()
        if not profile_ids:
            messagebox.showwarning("提示", "请先选择至少一个环境")
            return
        self.stop_profiles(profile_ids)

    def close_all_browsers(self) -> None:
        self.stop_profiles([profile["profile_id"] for profile in self.env_service.list_profiles()])

    def stop_profiles(self, profile_ids: list[str]) -> None:
        for profile_id in profile_ids:
            try:
                self.env_service.stop_profile(profile_id)
                self.gui_log(f"环境 {profile_id} 已关闭")
            except Exception as exc:
                self.gui_log(f"关闭环境 {profile_id} 失败: {exc}", level="error")
        self.refresh_all_data(silent=True)

    def run_rpa_task(self) -> None:
        profile_ids = self.get_selected_profile_ids()
        scripts = self.get_selected_scripts()
        if not profile_ids:
            messagebox.showwarning("提示", "请先选择至少一个环境")
            return
        if not scripts:
            messagebox.showwarning("提示", "请选择至少一个要执行的脚本")
            return
        self.save_current_config(show_message=False)
        self.gui_log(f"加入任务队列: {', '.join(scripts)}")
        self.gui_log(f"目标环境 ({len(profile_ids)}): {', '.join(profile_ids)}")

        def submit() -> None:
            total = len(profile_ids)
            for index, profile_id in enumerate(profile_ids, start=1):
                layout = self.compute_profile_window_layout(total, index)
                task_id = f"{datetime.now().strftime('%Y%m%d%H%M%S')}-{profile_id}"
                self.record_task_log(task_id, self.profile_display_name(profile_id), profile_id, scripts, "已提交")
                future = self.script_execution_service.run_scripts_for_profile(
                    profile_id,
                    scripts,
                    self.wallet_pwd_var.get(),
                    launch_args=layout,
                )
                self.running_futures.append((profile_id, " -> ".join(scripts), future, task_id, list(scripts)))
            self.root.after(300, self.poll_running_futures)

        threading.Thread(target=submit, daemon=True).start()

    def compute_profile_window_layout(self, total_windows: int, slot_index: int) -> dict[str, int]:
        return compute_window_layout(
            total_windows=total_windows,
            slot_index=slot_index,
            screen_width=self.root.winfo_screenwidth(),
            screen_height=self.root.winfo_screenheight(),
            margin=int(self.app_config.get("default_window_margin", 12)),
            reserved_taskbar_height=int(self.app_config.get("reserved_taskbar_height", 56)),
        )

    def poll_running_futures(self) -> None:
        pending = []
        for profile_id, script_name, future, task_id, task_scripts in self.running_futures:
            if not future.done():
                pending.append((profile_id, script_name, future, task_id, task_scripts))
                continue
            env_name = self.profile_display_name(profile_id)
            failed_count = 0
            success_count = 0
            try:
                result = future.result()
                if isinstance(result, list):
                    for item in result:
                        item_script_name = item.get("script_name", script_name)
                        if item.get("ok"):
                            success_count += 1
                            detail = str(item.get("result") or "执行成功")
                            self.gui_log(f"{profile_id} 执行 {item_script_name} 完成: {detail}", level="success")
                            self.add_stats_record(profile_id, item_script_name, "成功", detail, "success")
                        else:
                            failed_count += 1
                            error = str(item.get("error") or "未知错误")
                            self.gui_log(f"{profile_id} 执行 {item_script_name} 失败: {error}", level="error")
                            self.add_stats_record(profile_id, item_script_name, "失败", error, "fail")
                            self.failed_tree.insert("", tk.END, values=(datetime.now().strftime("%H:%M:%S"), env_name, profile_id, "失败", item_script_name))
                else:
                    success_count += 1
                    detail = str(result)
                    self.gui_log(f"{profile_id} 执行 {script_name} 完成: {detail}", level="success")
                    self.add_stats_record(profile_id, script_name, "成功", detail, "success")
                final_status = "失败" if failed_count else "成功"
                self.record_task_log(task_id, env_name, profile_id, task_scripts, final_status, f"成功 {success_count}，失败 {failed_count}")
            except Exception as exc:
                detail = str(exc)
                self.gui_log(f"{profile_id} 执行 {script_name} 失败: {detail}", level="error")
                self.add_stats_record(profile_id, script_name, "失败", detail, "fail")
                self.failed_tree.insert("", tk.END, values=(datetime.now().strftime("%H:%M:%S"), env_name, profile_id, "失败", script_name))
                self.record_task_log(task_id, env_name, profile_id, task_scripts, "失败", detail)
        self.running_futures = pending
        if pending:
            self.root.after(500, self.poll_running_futures)
        else:
            self.gui_log("所有任务执行完毕", level="success")

    def clear_pending_tasks(self) -> None:
        self.running_futures.clear()
        self.gui_log("已清空本地界面中的等待任务记录", level="warning")

    def retry_failed_tasks(self) -> None:
        messagebox.showinfo("提示", "本地 Chrome 版本暂未实现失败任务自动重试，请在任务控制台重新选择环境和脚本执行。")

    def save_current_config(self, show_message: bool = True) -> None:
        self.app_config["wallet_password"] = self.wallet_pwd_var.get()
        self.app_config["max_workers"] = self.max_workers_var.get()
        self.config_service.save_app_config(self.app_config)
        next_max_workers = max(1, min(int(self.max_workers_var.get()), 9))
        if next_max_workers != self.current_max_workers:
            self.script_execution_service.worker_pool.shutdown()
            self.script_execution_service = ScriptExecutionService(
                self.env_service,
                worker_pool=WorkerPool(max_workers=next_max_workers),
            )
            self.current_max_workers = next_max_workers
        if show_message:
            messagebox.showinfo("成功", "配置已保存")
        self.gui_log("配置已保存")

    def toggle_wallet_visibility(self) -> None:
        if self.wallet_entry.cget("show") == "*":
            self.wallet_entry.config(show="")
            self.show_wallet_btn.config(text="隐藏")
        else:
            self.wallet_entry.config(show="*")
            self.show_wallet_btn.config(text="显示")

    def clear_wallet_password(self) -> None:
        if messagebox.askyesno("确认", "确定要清空钱包密码吗？"):
            self.wallet_pwd_var.set("")
            self.save_current_config(show_message=False)

    def toggle_auto_retry(self, _event=None) -> None:
        self.auto_retry_var.set(not self.auto_retry_var.get())
        if self.auto_retry_var.get():
            self.retry_chk_label.config(text="☑ 任务完成后自动重试失败任务", foreground=self.SUCCESS_COLOR)
        else:
            self.retry_chk_label.config(text="☐ 任务完成后自动重试失败任务", foreground="black")

    def clear_console_log(self) -> None:
        if not messagebox.askyesno("确认", "确定要清空界面日志和 log 目录下的日志文件内容吗？"):
            return
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        cleared_count, skipped_count = self.clear_log_files()
        messagebox.showinfo("成功", f"日志已清空\n\n- 清空了 {cleared_count} 个日志文件\n- 跳过 {skipped_count} 个不存在的日志文件")

    def clear_log_files(self) -> tuple[int, int]:
        log_dir = logs_dir()
        targets = [
            log_dir / "app.log",
            log_dir / "task_list.csv",
            log_dir / "execution_detail.csv",
        ]
        env_log_dir = log_dir / "env_logs"
        if env_log_dir.exists():
            targets.extend(path for path in env_log_dir.iterdir() if path.is_file() and path.suffix.lower() in {".txt", ".log", ".csv"})
        cleared_count = 0
        skipped_count = 0
        for path in targets:
            if path.exists():
                path.write_text("", encoding="utf-8")
                cleared_count += 1
            else:
                skipped_count += 1
        return cleared_count, skipped_count

    def refresh_env_data_list(self) -> None:
        if not hasattr(self, "env_data_tree"):
            return
        self.env_custom_data = load_json(env_custom_data_path(), {})
        self.env_data_tree.delete(*self.env_data_tree.get_children())
        for profile in self.env_service.list_profiles():
            profile_id = profile["profile_id"]
            data = self.env_custom_data.get(profile_id, {})
            values = [profile_id, profile["name"]] + [data.get(f"data{i}", "") for i in range(1, 14)]
            self.env_data_tree.insert("", tk.END, iid=profile_id, values=values)

    def edit_env_data_cell(self, event) -> None:
        item_id = self.env_data_tree.identify_row(event.y)
        column_id = self.env_data_tree.identify_column(event.x)
        if not item_id or column_id in {"#1", "#2"}:
            return
        column_index = int(column_id[1:]) - 1
        column_name = self.env_data_cols[column_index]
        values = list(self.env_data_tree.item(item_id, "values"))
        current = values[column_index] if column_index < len(values) else ""
        new_value = simpledialog.askstring("编辑环境数据", column_name, initialvalue=current, parent=self.root)
        if new_value is None:
            return
        values[column_index] = new_value
        self.env_data_tree.item(item_id, values=values)

    def save_env_custom_data(self) -> None:
        payload = {}
        for item_id in self.env_data_tree.get_children():
            values = self.env_data_tree.item(item_id, "values")
            payload[item_id] = {f"data{i}": values[i + 1] if len(values) > i + 1 else "" for i in range(1, 14)}
        atomic_write_json(env_custom_data_path(), payload)
        self.env_custom_data = payload
        messagebox.showinfo("成功", "环境自定义数据已保存")


def launch_app() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()
