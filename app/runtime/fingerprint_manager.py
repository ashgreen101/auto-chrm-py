from __future__ import annotations

import random
import uuid

from app.common.constants import DEFAULT_FINGERPRINT_TEMPLATE


DEFAULT_VIEWPORT = {"width": 1280, "height": 900}
WEBGL_RENDERERS = [
    ("Google Inc. (Intel)", "ANGLE (Intel, Intel(R) UHD Graphics Direct3D11 vs_5_0 ps_5_0)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 Direct3D11 vs_5_0 ps_5_0)"),
    ("Google Inc. (AMD)", "ANGLE (AMD, AMD Radeon(TM) Graphics Direct3D11 vs_5_0 ps_5_0)"),
]


class FingerprintManager:
    def build_fingerprint(self, template_name: str | None = None, overrides: dict | None = None) -> dict:
        template = template_name or DEFAULT_FINGERPRINT_TEMPLATE
        webgl_vendor, webgl_renderer = random.choice(WEBGL_RENDERERS)
        fingerprint = {
            "ua": "",
            "locale": "en-US",
            "languages": ["en-US", "en"],
            "timezone": "Asia/Shanghai",
            "viewport": DEFAULT_VIEWPORT.copy(),
            "screen": {"width": 1920, "height": 1080, "color_depth": 24, "pixel_depth": 24},
            "platform": "Win32",
            "hardware_concurrency": random.choice([4, 6, 8, 12]),
            "device_memory": random.choice([4, 8, 16]),
            "max_touch_points": 0,
            "do_not_track": None,
            "webgl_vendor": webgl_vendor,
            "webgl_renderer": webgl_renderer,
            "geolocation": {},
            "webrtc_policy": "default_public_interface_only",
            "noise_seed": uuid.uuid4().hex[:12],
            "template_name": template,
        }
        if overrides:
            fingerprint.update(overrides)
        return fingerprint
