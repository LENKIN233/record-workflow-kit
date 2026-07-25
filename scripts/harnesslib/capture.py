from __future__ import annotations

import ipaddress
import mimetypes
import socket
from pathlib import Path
from typing import Any, Collection
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import (
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from .core import HarnessError, normalized_exact_host, validate_url


DEFAULT_MAX_BYTES = 20 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 30
MAX_REDIRECTS = 5
PUBLIC_HTTP_PORTS = frozenset({80, 443})
USER_AGENT = "MA-SM-Codex-Harness/0.3 (+local research capture)"

CONTENT_TYPE_EXTENSIONS = {
    "application/json": ".json",
    "application/pdf": ".pdf",
    "application/xml": ".xml",
    "text/csv": ".csv",
    "text/html": ".html",
    "text/plain": ".txt",
    "text/xml": ".xml",
}
SAFE_URL_EXTENSIONS = {".csv", ".htm", ".html", ".json", ".pdf", ".txt", ".xml"}


def normalized_content_type(value: str | None) -> str:
    return (value or "application/octet-stream").split(";", 1)[0].strip().lower()


def file_content_metadata(path: Path) -> dict[str, Any]:
    guessed, _ = mimetypes.guess_type(path.name)
    return {
        "content_type": normalized_content_type(guessed),
        "content_length": path.stat().st_size,
    }


def snapshot_extension(content_type: str, final_url: str) -> str:
    mapped = CONTENT_TYPE_EXTENSIONS.get(normalized_content_type(content_type))
    if mapped:
        return mapped
    suffix = Path(urlparse(final_url).path).suffix.lower()
    if suffix in SAFE_URL_EXTENSIONS:
        return ".html" if suffix == ".htm" else suffix
    return ".bin"


def ensure_safe_network_target(
    url: str,
    *,
    private_host_allowlist: Collection[str] = (),
    allowed_host_suffixes: Collection[str] = (),
) -> None:
    validate_url(url)
    parsed = urlparse(url)
    hostname = normalized_exact_host(parsed.hostname)
    if hostname is None:
        raise HarnessError(f"无效来源主机：{parsed.hostname}")
    normalized_suffixes: list[str] = []
    for suffix in allowed_host_suffixes:
        normalized = normalized_exact_host(suffix)
        if normalized is None:
            raise HarnessError(f"无效允许域名后缀：{suffix}")
        normalized_suffixes.append(normalized)
    if normalized_suffixes and not any(
        hostname == suffix or hostname.endswith(f".{suffix}")
        for suffix in normalized_suffixes
    ):
        raise HarnessError(f"抓取目标跳出允许域名范围：{hostname}")
    allowlist = {
        normalized
        for host in private_host_allowlist
        if (normalized := normalized_exact_host(host)) is not None
    }
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if hostname not in allowlist and port not in PUBLIC_HTTP_PORTS:
        raise HarnessError(
            "公网抓取只允许 80 或 443 端口；"
            "本地测试服务必须使用私网主机精确白名单"
        )
    if hostname in allowlist:
        return
    try:
        addresses = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except (OSError, ValueError) as exc:
        raise HarnessError(f"无法解析来源主机：{hostname}") from exc
    resolved = {
        address[4][0].split("%", 1)[0] for address in addresses
    }
    if not resolved:
        raise HarnessError(f"来源主机没有可用地址：{hostname}")
    unsafe = sorted(
        address
        for address in resolved
        if not ipaddress.ip_address(address).is_global
    )
    if unsafe:
        raise HarnessError(
            "拒绝抓取非公网地址；如确有需要，请在 "
            "source_capture_private_host_allowlist 中精确登记主机："
            + ", ".join(unsafe)
        )


class SafeRedirectHandler(HTTPRedirectHandler):
    def __init__(
        self,
        private_host_allowlist: Collection[str] = (),
        *,
        allowed_host_suffixes: Collection[str] = (),
        initial_url: str | None = None,
        max_redirects: int = MAX_REDIRECTS,
    ) -> None:
        super().__init__()
        self.private_host_allowlist = tuple(private_host_allowlist)
        self.allowed_host_suffixes = tuple(allowed_host_suffixes)
        self.max_redirects = max_redirects
        self.redirect_chain = [initial_url] if initial_url else []

    def _validate_target(self, url: str) -> None:
        ensure_safe_network_target(
            url,
            private_host_allowlist=self.private_host_allowlist,
            allowed_host_suffixes=self.allowed_host_suffixes,
        )

    def _record_redirect(self, url: str) -> None:
        self._validate_target(url)
        self._append_redirect(url)

    def _append_redirect(self, url: str) -> None:
        if len(self.redirect_chain) - 1 >= self.max_redirects:
            raise HarnessError(
                f"来源重定向次数超过上限 {self.max_redirects}"
            )
        self.redirect_chain.append(url)

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        if not self.redirect_chain:
            self.redirect_chain.append(req.full_url)
        redirected = super().redirect_request(
            req,
            fp,
            code,
            msg,
            headers,
            newurl,
        )
        if redirected is None:
            return None
        self._record_redirect(redirected.full_url)
        return redirected

    def record_final_url(self, url: str) -> None:
        self._validate_target(url)
        if not self.redirect_chain or self.redirect_chain[-1] != url:
            self._append_redirect(url)


def fetch_url(
    url: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    private_host_allowlist: Collection[str] = (),
    allowed_redirect_host_suffixes: Collection[str] = (),
) -> dict[str, Any]:
    ensure_safe_network_target(
        url,
        private_host_allowlist=private_host_allowlist,
        allowed_host_suffixes=allowed_redirect_host_suffixes,
    )
    request = Request(
        url,
        headers={
            "Accept": "text/html,application/pdf,application/json,text/plain,*/*;q=0.5",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        redirect_handler = SafeRedirectHandler(
            private_host_allowlist,
            allowed_host_suffixes=allowed_redirect_host_suffixes,
            initial_url=url,
        )
        opener = build_opener(
            ProxyHandler({}),
            redirect_handler,
        )
        with opener.open(request, timeout=timeout_seconds) as response:
            declared_length = response.headers.get("Content-Length")
            if declared_length:
                try:
                    if int(declared_length) > max_bytes:
                        raise HarnessError(
                            f"来源内容超过上限 {max_bytes} 字节"
                        )
                except ValueError:
                    pass
            final_url = response.geturl()
            redirect_handler.record_final_url(final_url)
            chunks: list[bytes] = []
            total = 0
            while chunk := response.read(min(1024 * 1024, max_bytes + 1 - total)):
                total += len(chunk)
                if total > max_bytes:
                    raise HarnessError(
                        f"来源内容超过上限 {max_bytes} 字节"
                    )
                chunks.append(chunk)
            content = b"".join(chunks)
            if not content:
                raise HarnessError("来源返回空内容")
            return {
                "content": content,
                "content_type": normalized_content_type(
                    response.headers.get("Content-Type")
                ),
                "content_length": len(content),
                "final_url": final_url,
                "redirect_chain": list(redirect_handler.redirect_chain),
            }
    except HarnessError:
        raise
    except HTTPError as exc:
        raise HarnessError(f"抓取来源失败：HTTP {exc.code}") from exc
    except URLError as exc:
        raise HarnessError(f"抓取来源失败：{exc.reason}") from exc
    except TimeoutError as exc:
        raise HarnessError("抓取来源超时") from exc
