# CONTEXT.md — auto-chrm-py

## 项目定位

这是一个**代替 AdsPower 的本地 Chrome 多开指纹浏览器管理工具**，用于 Web3 空投多账号操作。每个 Chrome 实例拥有独立的缓存、代理、指纹配置，通过 CDP（Chrome DevTools Protocol）连接实现自动化脚本控制。

**桌面端 GUI**（tkinter），跨平台支持 Windows / macOS。

---

## 架构总览

```
main.py                         # 入口：创建目录 → 启动 GUI
├── app/gui/app.py              # tkinter 桌面界面（~1200 行，环境管理 + 任务执行）
├── app/runtime/                # 🔥 核心：Chrome 生命周期 + 指纹 + 代理 + 扩展
│   ├── browser_runtime.py      # Chrome 启动/停止、CDP 连接、指纹扩展注入
│   ├── fingerprint_manager.py  # 指纹数据生成（目前非常简陋）
│   ├── profile_manager.py      # Profile CRUD、索引维护、磁盘持久化
│   ├── proxy_manager.py        # 代理规范化（HTTP/SOCKS5）
│   └── extension_manager.py    # 扩展模板解析（从 app_config.json 读取路径）
├── app/scheduler/              # 任务调度
│   ├── task_runner.py          # 动态加载并执行 scripts/<name>.py
│   └── worker_pool.py          # 线程池
├── app/services/               # 服务层
│   ├── env_service.py          # 桥接 ProfileManager + BrowserRuntime 给 GUI
│   ├── config_service.py       # config/app_config.json 读写
│   ├── script_registry.py      # config/script_catalog.json 加载
│   ├── import_service.py       # XLSX 批量导入环境
│   ├── log_service.py          # 日志
│   └── script_execution_service.py  # 脚本执行编排（启动浏览器 → 运行脚本 → 返回结果）
├── app/common/                 # 工具
│   ├── paths.py                # 所有路径常量
│   ├── runtime_utils.py        # JSON 原子写、CDP 端口探测、查找空闲端口
│   ├── window_layout.py        # 多窗口自动平铺布局
│   ├── constants.py            # 默认值
│   ├── errors.py               # 自定义异常
│   └── types.py                # 类型定义
├── scripts/                    # 业务脚本目录
│   └── sample_chrome_task.py   # 示例：通过 Playwright CDP 连接 Chrome
├── config/
│   ├── app_config.json         # Chrome 路径、扩展模板、窗口布局参数
│   └── script_catalog.json     # 脚本注册表（名称、分类、路径）
├── data/                       # 运行时数据（gitignored）
│   ├── profiles/               # 每个 profile 的持久化目录
│   │   └── pf_<id>/
│   │       ├── profile.json    # 元数据
│   │       ├── proxy.json      # 代理配置
│   │       ├── fingerprint.json # 指纹配置
│   │       ├── runtime.json    # 运行时状态（pid, debug_port, ws_url）
│   │       ├── user_data/      # Chrome --user-data-dir（缓存、Cookie 等）
│   │       └── extensions/     # 动态生成的指纹扩展
│   ├── cache/                  # 历史缓存（兼容旧版 AdsPower 迁移）
│   └── ...
├── log/                        # 运行日志（gitignored）
└── requirements.txt            # 5 个核心依赖
```

---

## Chrome Profile 启动流程

以下是 `BrowserRuntime.start_profile()` 的完整链路：

```
1. ProfileManager.get_profile(profile_id)
   → 从磁盘加载 profile.json + proxy.json + fingerprint.json + runtime.json

2. 检查 runtime.json 中的 pid 是否存活
   → 存活则直接返回已有 ws_url（复用实例）
   → 已死则清理

3. 查找 Chrome 可执行文件
   → 先查 config/app_config.json 的 chrome_path
   → 再按系统默认路径搜索（google-chrome → chrome → chromium → msedge）

4. 构建 Chrome 命令行参数：
   --user-data-dir=<per-profile-dir>     ← 隔离的核心
   --remote-debugging-port=<free-port>   ← CDP 端口
   --window-size / --window-position     ← 布局
   --proxy-server                        ← 代理
   --user-agent                          ← UA
   --force-webrtc-ip-handling-policy     ← WebRTC policy
   --lang                                ← 语言
   --disable-extensions-except / --load-extension  ← 加载指纹扩展

5. 动态生成指纹扩展（见下一节）→ 写入 profile_dir/extensions/fingerprint_guard/

6. subprocess.Popen 启动 Chrome

7. wait_for_cdp(debug_port) → 轮询 http://127.0.0.1:<port>/json/version
   → 获取 webSocketDebuggerUrl

8. 通过 CDP 调整窗口位置（Browser.setWindowBounds）

9. 写入 runtime.json → 返回 ws_url 给调用方
```

---

## 指纹系统详解

### 两层指纹设置

**第一层：Chrome 命令行参数**（在浏览器启动前设置）
- `--user-agent`
- `--lang`
- `--force-webrtc-ip-handling-policy`
- `--window-size`

**第二层：动态生成 Chrome 扩展**（`browser_runtime.py:_ensure_fingerprint_extension`）

每个 profile 启动时，在 `profiles/<id>/extensions/fingerprint_guard/` 下动态生成一个 Manifest V3 扩展：
- `manifest.json` — content_scripts 注入所有页面，run_at: document_start, all_frames: true
- `content.js` — `_build_fingerprint_content_script()` 生成的 JS 代码

这个注入脚本会覆盖以下 JS 属性：

| 类别 | 覆盖的属性 |
|---|---|
| Navigator | webdriver, userAgent, platform, language, languages, hardwareConcurrency, deviceMemory, maxTouchPoints, doNotTrack |
| Screen | width, height, availWidth, availHeight, colorDepth, pixelDepth |
| WebGL | UNMASKED_VENDOR_WEBGL (37445), UNMASKED_RENDERER_WEBGL (37446) |
| Timezone | Intl.DateTimeFormat.prototype.resolvedOptions |
| Permissions | navigator.permissions.query (notifications 拦截) |

### 指纹数据来源

`FingerprintManager.build_fingerprint()` 生成的指纹 JSON：
- WebGL vendor/renderer：从 3 组预设随机选（Intel / NVIDIA / AMD）
- hardwareConcurrency：4/6/8/12 随机
- deviceMemory：4/8/16 随机
- noiseSeed：随机 UUID 前 12 位（**未被注入脚本使用**）
- UA：当前为空字符串（**留空时由命令行参数控制**）
- geolocation：空对象（**未实际注入**）

---

## 缓存隔离现状

**已实现：Chrome 原生隔离**
- 每个 profile 拥有独立的 `--user-data-dir`（`profiles/<id>/user_data/`）
- 这意味着 Cookie、localStorage、IndexedDB、Service Worker、Cache API 在 profile 之间天然隔离

**未实现：**
- 跨 session 的缓存清理机制（上一次启动的缓存不会自动清除）
- Service Worker 注销/清理
- JS 层拦截（例如伪装 localStorage 内容、阻止特定 storage 写入）
- 启动前后的 user_data 快照/回滚

---

## 已知局限与待办事项（协作者重点）

### 🔴 高优先级 — 指纹增强

1. **Canvas 指纹防护** — 当前完���缺失
   - 需要对 `CanvasRenderingContext2D.prototype` 的 `toDataURL` / `getImageData` 等注入噪声
   - 参考方案：在 `_build_fingerprint_content_script` 中添加 Canvas hook，使用 `noise_seed` 作为随机种子

2. **AudioContext 指纹防护** — 当前完全缺失
   - 需要 hook `AudioContext.prototype.createAnalyser` 等相关方法
   - 对 `getChannelData`、`getByteFrequencyData` 等添加微量噪声

3. **WebRTC IP 泄露** — 仅有命令行级别
   - 当前 `--force-webrtc-ip-handling-policy` 设为 `default_public_interface_only`
   - JS 层未 hook `RTCPeerConnection`，真实本地 IP 仍可能通过 JS API 泄露
   - 需要 hook `RTCPeerConnection.prototype.createDataChannel` 等

### 🟡 中优先级 — 指纹增强

4. **字体枚举防护** — 未处理
5. **ClientRects / 几何指纹** — 未处理
6. **Geolocation** — fingerprint.json 有字段但注入脚本未使用，需要注入 `navigator.geolocation` 覆盖
7. **WebGL 高级参数** — 仅 vendor/renderer，shader precision、extensions 列表等未处理

### 🔴 高优先级 — 缓存隔离增强

8. **Session 间缓存清理** — 关闭 profile 时可选择清除/保留缓存
9. **user_data 快照管理** — 创建模板化的干净 user_data 用于快速克隆

### 🟡 中优先级 — 其他

10. **FingerprintManager 模板系统** — 当前只有硬编码的 Intel/NVIDIA/AMD 三选一，应支持可配置模板（如 JSON 文件定义完整的指纹 profiles）
11. **指纹随机化可配置** — 每次启动是否重新随机？哪些字段要固定？

---

## 修改指南

### 要改指纹注入逻辑 → `browser_runtime.py`
- 第 27-86 行 `_build_fingerprint_content_script()` — 这是注入浏览器的 JS 代码
- 第 239-257 行 `_ensure_fingerprint_extension()` — 扩展生成逻辑

### 要改指纹数据结构 → `fingerprint_manager.py`
- 第 18-42 行 `build_fingerprint()` — 扩展指纹字段

### 要改缓存清理 → 新建文件或改 `browser_runtime.py`
- 在 `stop_profile()` 或新增方法中实现
- 可能需要新建 `cache_manager.py`

### 要改 WebRTC → `browser_runtime.py` + `fingerprint_manager.py`
- 命令行参数在 `start_profile()` 第 155-157 行
- JS 层需要加在 `_build_fingerprint_content_script()` 中

---

## 开发环境

```bash
# 安装依赖
python3 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 安装 Playwright 浏览器（如需要）
python -m playwright install chromium

# 运行
python main.py
# 或
./start.sh           # macOS/Linux
./start.command      # macOS Finder 双击
start.bat            # Windows

# 配置 Chrome 路径（如果自动检测失败）
# 编辑 config/app_config.json → chrome_path
```

### 依赖

| 包 | 用途 |
|---|---|
| `requests` | HTTP 请求（CDP 探测、IP 查询） |
| `psutil` | 进程管理（查活、杀进程） |
| `openpyxl` | XLSX 批量导入环境 |
| `playwright` | CDP 连接、窗口布局调整 |
| `pyautogui` | 获取屏幕尺寸（多窗口布局） |

---

## 关键设计决策

- **不用 Selenium**：使用 Playwright CDP 模式，更轻量
- **不用 AdsPower API**：完全本地化，没有云依赖
- **Manifest V3 扩展**：指纹注入使用 Chrome 扩展而非 `--disable-web-security` 或 `page.evaluate`，因为扩展注入在 `document_start` 之前，更彻底
- **per-profile 扩展目录**：每个 profile 都有自己的 `extensions/fingerprint_guard/`，指纹参数硬编码在 `content.js` 中，而非通过扩展消息传递（简单、可靠）
- **原子写 JSON**：`atomic_write_json` 使用 tmp 文件 + rename，防止写入中断导致数据损坏
