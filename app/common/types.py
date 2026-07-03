from typing import TypedDict


class ProxyConfig(TypedDict, total=False):
    proxy_type: str
    host: str
    port: int
    username: str
    password: str


class FingerprintConfig(TypedDict, total=False):
    ua: str
    locale: str
    timezone: str
    viewport: dict
    geolocation: dict
    webrtc_policy: str
    noise_seed: str


class RuntimeState(TypedDict, total=False):
    pid: int | None
    debug_port: int | None
    ws_url: str
    last_start_time: str | None
    last_stop_time: str | None
    last_known_ip: str | None
    running: bool
