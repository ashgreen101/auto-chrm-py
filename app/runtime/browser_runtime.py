from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

from app.common.constants import APP_NAME
from app.common.errors import ChromeNotFoundError, RuntimeStartError
from app.common.runtime_utils import find_free_port, now_iso, wait_for_cdp
from app.runtime.extension_manager import ExtensionManager
from app.runtime.profile_manager import ProfileManager
from app.runtime.proxy_manager import ProxyManager
from app.services.config_service import ConfigService

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None


def _build_fingerprint_content_script(fingerprint_data: dict) -> str:
    payload = json.dumps(fingerprint_data, ensure_ascii=False)
    return f"""(() => {{
  const fp = {payload};
  const defineGetter = (target, key, value) => {{
    try {{
      Object.defineProperty(target, key, {{ get: () => value, configurable: true }});
    }} catch (error) {{}}
  }};

  const navigatorProto = Navigator.prototype;
  defineGetter(navigatorProto, "webdriver", undefined);
  if (fp.ua) defineGetter(navigatorProto, "userAgent", fp.ua);
  if (fp.platform) defineGetter(navigatorProto, "platform", fp.platform);
  if (fp.locale) defineGetter(navigatorProto, "language", fp.locale);
  if (Array.isArray(fp.languages)) defineGetter(navigatorProto, "languages", fp.languages);
  if (fp.hardware_concurrency) defineGetter(navigatorProto, "hardwareConcurrency", fp.hardware_concurrency);
  if (fp.device_memory) defineGetter(navigatorProto, "deviceMemory", fp.device_memory);
  if (Number.isInteger(fp.max_touch_points)) defineGetter(navigatorProto, "maxTouchPoints", fp.max_touch_points);
  if (fp.do_not_track !== undefined) defineGetter(navigatorProto, "doNotTrack", fp.do_not_track);

  const screen = fp.screen || {{}};
  if (screen.width) defineGetter(Screen.prototype, "width", screen.width);
  if (screen.height) defineGetter(Screen.prototype, "height", screen.height);
  if (screen.width) defineGetter(Screen.prototype, "availWidth", screen.width);
  if (screen.height) defineGetter(Screen.prototype, "availHeight", screen.height);
  if (screen.color_depth) defineGetter(Screen.prototype, "colorDepth", screen.color_depth);
  if (screen.pixel_depth) defineGetter(Screen.prototype, "pixelDepth", screen.pixel_depth);

  if (fp.timezone && window.Intl && Intl.DateTimeFormat) {{
    const originalResolvedOptions = Intl.DateTimeFormat.prototype.resolvedOptions;
    Intl.DateTimeFormat.prototype.resolvedOptions = function() {{
      const options = originalResolvedOptions.call(this);
      options.timeZone = fp.timezone;
      return options;
    }};
  }}

  const patchWebGL = (proto) => {{
    if (!proto || !proto.getParameter) return;
    const originalGetParameter = proto.getParameter;
    proto.getParameter = function(parameter) {{
      if (parameter === 37445 && fp.webgl_vendor) return fp.webgl_vendor;
      if (parameter === 37446 && fp.webgl_renderer) return fp.webgl_renderer;
      return originalGetParameter.call(this, parameter);
    }};
  }};
  patchWebGL(window.WebGLRenderingContext && WebGLRenderingContext.prototype);
  patchWebGL(window.WebGL2RenderingContext && WebGL2RenderingContext.prototype);

  if (navigator.permissions && navigator.permissions.query) {{
    const originalQuery = navigator.permissions.query.bind(navigator.permissions);
    navigator.permissions.query = (parameters) => (
      parameters && parameters.name === "notifications"
        ? Promise.resolve({{ state: Notification.permission }})
        : originalQuery(parameters)
    );
  }}
}})();
"""


class BrowserRuntime:
    def __init__(self) -> None:
        self.profile_manager = ProfileManager()
        self.config_service = ConfigService()
        self.proxy_manager = ProxyManager()
        self.extension_manager = ExtensionManager(self.config_service)

    def start_profile(self, profile_id: str, launch_args: dict | None = None) -> dict:
        payload = self.profile_manager.get_profile(profile_id)
        profile_data = payload["profile"]
        proxy_data = payload["proxy"]
        fingerprint_data = payload["fingerprint"]
        profile_dir = self.profile_manager.get_profile_dir(profile_id)

        existing_runtime = payload.get("runtime", {})
        if self._runtime_is_alive(existing_runtime):
            return {
                "profile_id": profile_id,
                "pid": existing_runtime.get("pid"),
                "debug_port": existing_runtime.get("debug_port"),
                "ws_url": existing_runtime.get("ws_url", ""),
                "already_running": True,
            }
        if existing_runtime.get("running") or existing_runtime.get("pid") or existing_runtime.get("debug_port"):
            self._clear_runtime_state(profile_id, existing_runtime)

        chrome_path = self._find_chrome_executable()
        debug_port = find_free_port()

        user_data_dir = self._resolve_user_data_dir(profile_data, profile_dir)
        user_data_dir.mkdir(parents=True, exist_ok=True)

        args = [
            chrome_path,
            f"--user-data-dir={user_data_dir}",
            "--remote-debugging-address=127.0.0.1",
            f"--remote-debugging-port={debug_port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-blink-features=AutomationControlled",
            "--disable-features=Translate,MediaRouter,OptimizationHints",
            "--disable-component-update",
            "--metrics-recording-only",
            "--password-store=basic",
            "--use-mock-keychain",
            "--new-window",
            "about:blank",
        ]

        layout = launch_args or {}
        if layout:
            args.append(f'--window-position={layout.get("x", 0)},{layout.get("y", 0)}')
            args.append(f'--window-size={layout.get("width", 1280)},{layout.get("height", 900)}')
        elif fingerprint_data.get("viewport"):
            viewport = fingerprint_data["viewport"]
            args.append(f'--window-size={viewport.get("width", 1280)},{viewport.get("height", 900)}')

        proxy_arg = self.proxy_manager.to_chrome_proxy_arg(proxy_data)
        if proxy_arg:
            args.append(f"--proxy-server={proxy_arg}")

        if fingerprint_data.get("ua"):
            args.append(f'--user-agent={fingerprint_data["ua"]}')

        if fingerprint_data.get("webrtc_policy"):
            policy = fingerprint_data["webrtc_policy"]
            args.append(f"--force-webrtc-ip-handling-policy={policy}")

        fingerprint_extension_path = self._ensure_fingerprint_extension(profile_dir, fingerprint_data)
        extension_paths = self.extension_manager.resolve_template(profile_data["extension_template"])
        extension_paths = [fingerprint_extension_path] + extension_paths
        if extension_paths:
            joined_paths = ",".join(extension_paths)
            args.append(f"--disable-extensions-except={joined_paths}")
            args.append(f"--load-extension={joined_paths}")

        if fingerprint_data.get("locale"):
            args.append(f'--lang={fingerprint_data["locale"]}')

        process = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        try:
            cdp_payload = wait_for_cdp(debug_port, timeout=15.0)
        except Exception as exc:
            self._terminate_pid(process.pid)
            raise RuntimeStartError(f"Failed to start profile {profile_id}: {exc}") from exc

        ws_url = cdp_payload["webSocketDebuggerUrl"]
        if layout:
            self._apply_window_layout(ws_url, layout)

        runtime_state = {
            "pid": process.pid,
            "debug_port": debug_port,
            "ws_url": ws_url,
            "last_start_time": now_iso(),
            "last_stop_time": payload["runtime"].get("last_stop_time"),
            "last_known_ip": self._probe_public_ip(proxy_data),
            "running": True,
        }
        self.profile_manager.save_runtime_state(profile_id, runtime_state)
        self.profile_manager.set_profile_status(profile_id, "running")

        return {
            "profile_id": profile_id,
            "pid": process.pid,
            "debug_port": debug_port,
            "ws_url": ws_url,
        }

    def stop_profile(self, profile_id: str) -> dict:
        runtime_state = self.profile_manager.get_profile_runtime(profile_id)
        pid = runtime_state.get("pid")
        stopped = self._terminate_pid(pid)
        runtime_state.update(
            {
                "pid": None,
                "debug_port": None,
                "ws_url": "",
                "last_stop_time": now_iso(),
                "running": False,
            }
        )
        self.profile_manager.save_runtime_state(profile_id, runtime_state)
        self.profile_manager.set_profile_status(profile_id, "idle")
        return {"profile_id": profile_id, "stopped": stopped}

    def get_profile_runtime(self, profile_id: str) -> dict:
        runtime_state = self.profile_manager.get_profile_runtime(profile_id)
        if self._runtime_is_alive(runtime_state):
            runtime_state["running"] = True
            return runtime_state
        if runtime_state.get("running") or runtime_state.get("pid") or runtime_state.get("debug_port") or runtime_state.get("ws_url"):
            runtime_state = self._clear_runtime_state(profile_id, runtime_state)
        return runtime_state

    @staticmethod
    def _resolve_user_data_dir(profile_data: dict, profile_dir: Path) -> Path:
        configured = str(profile_data.get("user_data_path") or "").strip()
        if configured:
            return Path(configured).expanduser()
        return profile_dir / "user_data"

    @staticmethod
    def _ensure_fingerprint_extension(profile_dir: Path, fingerprint_data: dict) -> str:
        extension_dir = profile_dir / "extensions" / "fingerprint_guard"
        extension_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "manifest_version": 3,
            "name": "Auto Chrome Fingerprint Guard",
            "version": "1.0.0",
            "content_scripts": [
                {
                    "matches": ["<all_urls>"],
                    "js": ["content.js"],
                    "run_at": "document_start",
                    "all_frames": True,
                }
            ],
        }
        (extension_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        (extension_dir / "content.js").write_text(_build_fingerprint_content_script(fingerprint_data), encoding="utf-8")
        return str(extension_dir)

    def _find_chrome_executable(self) -> str:
        app_config = self.config_service.load_app_config()
        configured = app_config.get("chrome_path", "").strip()
        if configured and Path(configured).exists():
            return configured

        candidates = [
            shutil.which("google-chrome"),
            shutil.which("chrome"),
            shutil.which("chromium"),
            shutil.which("msedge"),
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
        for candidate in candidates:
            if candidate and Path(candidate).exists():
                return str(candidate)
        raise ChromeNotFoundError(
            f"{APP_NAME} could not find a local Chrome executable. Set config/app_config.json:chrome_path"
        )

    @staticmethod
    def _apply_window_layout(ws_url: str, layout: dict) -> None:
        if not layout:
            return
        bounds = {
            "left": int(layout.get("x", 0)),
            "top": int(layout.get("y", 0)),
            "width": int(layout.get("width", 1280)),
            "height": int(layout.get("height", 900)),
            "windowState": "normal",
        }
        try:
            with sync_playwright() as p:
                browser = p.chromium.connect_over_cdp(ws_url)
                context = browser.contexts[0] if browser.contexts else browser.new_context(no_viewport=True)
                page = context.pages[0] if context.pages else context.new_page()
                session = context.new_cdp_session(page)
                window_info = session.send("Browser.getWindowForTarget")
                session.send(
                    "Browser.setWindowBounds",
                    {
                        "windowId": window_info["windowId"],
                        "bounds": bounds,
                    },
                )
                browser.disconnect()
        except Exception:
            pass

    def _pid_exists(self, pid: int | None) -> bool:
        if not pid:
            return False
        if psutil:
            return psutil.pid_exists(pid)
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _runtime_is_alive(self, runtime_state: dict) -> bool:
        pid = runtime_state.get("pid")
        debug_port = runtime_state.get("debug_port")
        if not pid or not debug_port or not self._pid_exists(pid):
            return False
        try:
            response = requests.get(
                f"http://127.0.0.1:{debug_port}/json/version",
                timeout=0.8,
                proxies={"http": None, "https": None},
            )
            response.raise_for_status()
            return bool(response.json().get("webSocketDebuggerUrl"))
        except Exception:
            return False

    def _clear_runtime_state(self, profile_id: str, runtime_state: dict) -> dict:
        self._terminate_pid(runtime_state.get("pid"))
        cleaned_state = {
            **runtime_state,
            "pid": None,
            "debug_port": None,
            "ws_url": "",
            "running": False,
        }
        self.profile_manager.save_runtime_state(profile_id, cleaned_state)
        self.profile_manager.set_profile_status(profile_id, "idle")
        return cleaned_state

    def _terminate_pid(self, pid: int | None) -> bool:
        if not pid:
            return False
        if psutil:
            try:
                process = psutil.Process(pid)
                process.terminate()
                process.wait(timeout=5)
                return True
            except Exception:
                try:
                    process.kill()
                    return True
                except Exception:
                    return False
        try:
            os.kill(pid, signal.SIGTERM)
            return True
        except OSError:
            return False

    @staticmethod
    def _probe_public_ip(proxy_config: dict) -> str | None:
        try:
            proxy_arg = ProxyManager().to_chrome_proxy_arg(proxy_config)
            proxies = None
            if proxy_arg:
                proxies = {"http": proxy_arg, "https": proxy_arg}
            response = requests.get("https://api.ipify.org?format=json", timeout=6, proxies=proxies)
            response.raise_for_status()
            return response.json().get("ip")
        except Exception:
            return None
