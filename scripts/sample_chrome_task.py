from __future__ import annotations

import threading

from playwright.sync_api import sync_playwright

from scripts.log_message import log_message


def sample_chrome_task_actions(ws_url: str, stop_event: threading.Event | None = None) -> dict:
    """Example business task for a running local Chrome profile.

    The runtime starts Chrome and passes its CDP websocket URL into this function.
    Real business scripts should keep this same signature and return a small
    serializable result for the GUI/logs.
    """
    if stop_event and stop_event.is_set():
        return {"ok": False, "reason": "stopped before connecting"}

    log_message("Sample Chrome task connecting to local profile")
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(ws_url)
        try:
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("about:blank")
            title = page.title()
            log_message(f"Sample Chrome task completed, page title: {title!r}", level="success")
            return {"ok": True, "title": title, "url": page.url}
        finally:
            browser.close()
