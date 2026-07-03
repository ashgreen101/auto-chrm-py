from __future__ import annotations

from app.common.errors import ValidationError


class ProxyManager:
    DIRECT_TYPES = {"", "NO_PROXY", "NOPROXY", "DIRECT", "NONE"}
    VALID_PROXY_TYPES = {"HTTP", "SOCKS5"}

    def normalize(self, proxy_config: dict | None) -> dict:
        proxy = proxy_config or {}
        proxy_type = str(proxy.get("proxy_type") or "").strip().upper().replace("-", "_")
        if proxy_type in self.DIRECT_TYPES:
            proxy_type = ""

        port = proxy.get("port") or 0
        if isinstance(port, str) and port.isdigit():
            port = int(port)
        if port in {"", None}:
            port = 0
        if not isinstance(port, int):
            raise ValidationError("Proxy port must be a number")

        normalized = {
            "proxy_type": proxy_type,
            "host": proxy.get("host", "").strip(),
            "port": port,
            "username": proxy.get("username", "").strip(),
            "password": proxy.get("password", "").strip(),
        }
        if normalized["proxy_type"] and normalized["proxy_type"] not in self.VALID_PROXY_TYPES:
            raise ValidationError("Proxy type must be HTTP or SOCKS5")
        if normalized["host"] and not normalized["proxy_type"]:
            normalized["proxy_type"] = "HTTP"
        if normalized["host"] and normalized["port"] <= 0:
            raise ValidationError("Proxy port is required when proxy host is set")
        return normalized

    def summary(self, proxy_config: dict | None) -> str:
        proxy = self.normalize(proxy_config)
        if not proxy.get("host"):
            return "-"
        return f'{proxy["proxy_type"] or "DIRECT"}://{proxy["host"]}:{proxy["port"]}'

    def to_chrome_proxy_arg(self, proxy_config: dict | None) -> str | None:
        proxy = self.normalize(proxy_config)
        if not proxy.get("host"):
            return None
        scheme = "http" if proxy["proxy_type"] == "HTTP" else "socks5"
        return f'{scheme}://{proxy["host"]}:{proxy["port"]}'
