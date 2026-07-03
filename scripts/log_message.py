import logging
import os
import threading
import queue
import time
from logging.handlers import RotatingFileHandler

# ========================
# 线程上下文
# ========================
_script_context = threading.local()

# ========================
# GUI 日志队列
# ========================
_gui_log_queue = queue.Queue()
_gui_update_interval = 200  # ms

# ========================
# 初始化标记
# ========================
_initialized = False
_original_factory = logging.getLogRecordFactory()

# ========================
# 日志目录
# ========================
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_log_dir = os.path.join(_project_root, "log")
_env_log_dir = os.path.join(_log_dir, "env_logs")
os.makedirs(_env_log_dir, exist_ok=True)

# ========================
# env_name -> FileHandler 映射
# ========================
_env_file_handlers = {}
_env_handler_lock = threading.Lock()

# ========================
# 工具函数
# ========================
def _safe_filename(name: str) -> str:
    if not name:
        return "unnamed"
    for ch in r'<>:"/\|?*':
        name = name.replace(ch, "_")
    return name.strip() or "unnamed"


# ========================
# 上下文设置
# ========================
def set_script_name(script_name: str):
    _script_context.script_name = script_name or "-"


def set_env_id(env_id: str):
    _script_context.env_id = env_id or "-"


def set_env_name(env_name: str):
    _script_context.env_name = env_name or "-"


def set_wallet_password(password: str):
    _script_context.wallet_password = password


def set_browser_pid(pid):
    try:
        _script_context.browser_pid = int(pid) if pid else None
    except Exception:
        _script_context.browser_pid = None


def get_browser_pid():
    return getattr(_script_context, "browser_pid", None)


def clear_browser_pid():
    if hasattr(_script_context, "browser_pid"):
        delattr(_script_context, "browser_pid")


def clear_script_context():
    """清理当前线程的脚本运行上下文，供本地 Chrome 调度器复用线程后重置状态。"""
    for attr in (
        "script_name",
        "env_id",
        "env_name",
        "wallet_password",
        "worker_id",
        "browser_pid",
    ):
        if hasattr(_script_context, attr):
            delattr(_script_context, attr)


# ========================
# LogRecord 注入上下文
# ========================
def _record_factory(*args, **kwargs):
    record = _original_factory(*args, **kwargs)
    record.script_name = getattr(_script_context, "script_name", "-")
    record.env_id = getattr(_script_context, "env_id", "-")
    record.env_name = getattr(_script_context, "env_name", "-")
    record.worker_id = getattr(_script_context, "worker_id", "-")
    return record


# ========================
# env 文件日志 handler
# ========================
class _EnvNameFilter(logging.Filter):
    def __init__(self, env_name: str):
        super().__init__()
        self.env_name = env_name

    def filter(self, record):
        return getattr(record, "env_name", None) == self.env_name


def _ensure_env_file_handler(env_name: str):
    if not env_name or env_name == "-":
        return None

    # 只清洗环境名本体，不包含日期
    safe_env = _safe_filename(env_name)

    # ✅ 时间戳（按天）
    date_str = time.strftime("%Y-%m-%d")

    # ✅ 让“同环境 + 同一天”复用同一个 handler
    handler_key = f"{safe_env}__{date_str}"

    with _env_handler_lock:
        if handler_key in _env_file_handlers:
            return _env_file_handlers[handler_key]
            
        # 简单的清理策略：如果 handler 数量过多，清理旧的
        if len(_env_file_handlers) > 100:
            # 随机清理 20 个，或者按时间清理（这里简单处理）
            keys_to_remove = list(_env_file_handlers.keys())[:20]
            for k in keys_to_remove:
                h = _env_file_handlers.pop(k)
                logging.getLogger().removeHandler(h)
                h.close()

        log_file = os.path.join(_env_log_dir, f"Env- {safe_env}_{date_str}.txt")

        handler = RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,  # 10MB
            backupCount=5,
            encoding="utf-8"
        )

        formatter = logging.Formatter(
            "[%(asctime)s] "
            "[%(levelname)s] "
            "[Worker-%(worker_id)s] "
            "[%(script_name)s] "
            "[env_id=%(env_id)s env_name=%(env_name)s] "
            "%(message)s"
        )
        handler.setFormatter(formatter)

        # 过滤仍按 env_name（安全化后）来匹配
        handler.addFilter(_EnvNameFilter(safe_env))

        logging.getLogger().addHandler(handler)
        _env_file_handlers[handler_key] = handler
        return handler


def remove_env_handler(env_name: str):
    """
    显式移除指定环境的 handler，防止内存泄露
    """
    if not env_name or env_name == "-":
        return

    safe_env = _safe_filename(env_name)
    date_str = time.strftime("%Y-%m-%d")
    handler_key = f"{safe_env}__{date_str}"

    with _env_handler_lock:
        if handler_key in _env_file_handlers:
            handler = _env_file_handlers.pop(handler_key)
            logging.getLogger().removeHandler(handler)
            handler.close()



# ========================
# 对外日志入口
# ========================
def log_message(msg, level="info", exc_info=False, logger_name=None):
    env_name = getattr(_script_context, "env_name", None)
    if env_name:
        _ensure_env_file_handler(env_name)

    logger = logging.getLogger(logger_name)
    level = level.lower()

    lvl_map = {
        "debug": logging.DEBUG,
        "info": logging.INFO,
        "warning": logging.WARNING,
        "error": logging.ERROR,
        "critical": logging.CRITICAL,
        "success": logging.INFO,
    }

    logger.log(lvl_map.get(level, logging.INFO), msg, exc_info=exc_info)


# ========================
# GUI Handler
# ========================
class TkLogHandler(logging.Handler):
    def __init__(self, write_func):
        super().__init__()
        self._write_func = write_func

    def emit(self, record):
        try:
            msg = self.format(record)
            self._write_func(msg)
        except Exception:
            pass


def gui_log_factory(text_widget, root, max_lines=2000):
    try:
        text_widget.tag_config("info", foreground="#cccccc")
        text_widget.tag_config("warning", foreground="#ffcc66")
        text_widget.tag_config("error", foreground="#ff6666")
        text_widget.tag_config("success", foreground="#66ff99")
    except Exception:
        pass

    def _flush_gui_logs():
        if _gui_log_queue.empty():
            root.after(_gui_update_interval, _flush_gui_logs)
            return

        try:
            text_widget.config(state='normal')#临时允许编辑以写入日志
            count = 0
            while not _gui_log_queue.empty() and count < 100:
                msg, level = _gui_log_queue.get()
                text_widget.insert("end", msg + "\n", level)
                count += 1

            if int(text_widget.index("end-1c").split(".")[0]) > max_lines:
                text_widget.delete("1.0", "2.0")

            text_widget.yview("end")
        except Exception:
            pass
        finally:
            try:
                text_widget.config(state='disabled')#恢复只读状态
            except Exception:
                pass

        root.after(_gui_update_interval, _flush_gui_logs)

    if not getattr(gui_log_factory, "_loop_started", False):
        gui_log_factory._loop_started = True
        root.after(_gui_update_interval, _flush_gui_logs)

    def gui_log(msg, level="info"):
        _gui_log_queue.put((msg, level))

    return gui_log


# ========================
# logging 初始化
# ========================
def setup_logging(gui_handler=None, level=logging.INFO):
    global _initialized
    if _initialized:
        return

    logging.setLogRecordFactory(_record_factory)

    root = logging.getLogger()
    root.setLevel(level)

    formatter = logging.Formatter(
        "[%(asctime)s] "
        "[%(levelname)s] "
        "[Worker-%(worker_id)s] "
        "[%(script_name)s] "
        "[env_id=%(env_id)s env_name=%(env_name)s] "
        "%(message)s"
    )

    if gui_handler:
        gui_handler.setFormatter(formatter)
        root.addHandler(gui_handler)

    _initialized = True
# 设置 Worker ID（用于按 Worker 写入对应 txt，子线程需在入口处设置以继承）
def set_worker_id(worker_id):
    """
    worker_id: 当前所属 Worker 编号，用于日志写入 worker_{worker_id}_{run_id}.txt
    """
    _script_context.worker_id = worker_id
