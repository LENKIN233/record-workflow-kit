from __future__ import annotations

import fcntl
import hashlib
import ipaddress
import json
import os
import re
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Iterator
from urllib.parse import parse_qsl, unquote_plus, urlparse
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = 5
HARNESS_VERSION = "0.6.0"
CONFIG_PATH = ROOT / "config" / "project.json"
ADMISSION_MONITORING_PATH = ROOT / "data" / "admission_monitoring.json"
SOURCES_PATH = ROOT / "data" / "sources.jsonl"
TASKS_PATH = ROOT / "data" / "tasks.jsonl"
STUDY_LOGS_PATH = ROOT / "data" / "study_logs.jsonl"
LEARNING_RECORDS_PATH = ROOT / "data" / "learning_records.jsonl"
SYLLABUS_ATOMS_PATH = ROOT / "data" / "syllabus_atoms.jsonl"
PROGRAMS_PATH = ROOT / "data" / "programs.json"
STATUS_REPORT_PATH = ROOT / "docs" / "generated" / "status.md"
LOCK_PATH = ROOT / ".harness.lock"

TASK_STATUSES = {"pending", "in_progress", "blocked", "done"}
SOURCE_KINDS = {"official", "secondary", "local"}
SOURCE_STATUSES = {
    "registered",
    "captured",
    "verified",
    "superseded",
    "conflict",
}
CRITERION_STATUSES = {"pending", "passed"}
PROGRAM_STATUSES = {"confirmed_current", "baseline_previous", "withdrawn"}
PROGRAM_EVIDENCE_FIELDS = (
    "identity",
    "research_directions",
    "exam_subjects",
    "verification_status",
)
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
TASK_ID_PATTERN = re.compile(r"^TASK-\d{4,}$")
SOURCE_ID_PATTERN = re.compile(r"^SRC-\d{4,}$")
LOG_ID_PATTERN = re.compile(r"^LOG-\d{4,}$")
RUN_ID_PATTERN = re.compile(r"^RUN-\d{4,12}$")
ATTEMPT_ID_PATTERN = re.compile(r"^ATT-\d{4,12}$")
CYCLE_ID_PATTERN = re.compile(r"^CYC-\d{4,12}$")
RETEST_ID_PATTERN = re.compile(r"^RET-\d{4,12}$")
RECALL_ID_PATTERN = re.compile(r"^RCL-\d{4,12}$")
REVIEW_ID_PATTERN = re.compile(r"^REV-\d{4,12}$")
LEARNING_EVIDENCE_ID_PATTERNS = (
    ATTEMPT_ID_PATTERN,
    RETEST_ID_PATTERN,
    RECALL_ID_PATTERN,
)
HOST_LABEL_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
LEGACY_IPV4_HOST_PATTERN = re.compile(
    r"^(?:(?:0x[0-9a-f]+|[0-9]+)\.){0,3}(?:0x[0-9a-f]+|[0-9]+)$",
    re.IGNORECASE,
)
QUERY_KEY_CAMEL_BOUNDARY_PATTERN = re.compile(
    r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])"
)
QUERY_KEY_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9]+")
SECONDARY_CREDENTIAL_QUERY_KEYS = frozenset(
    {
        "access_token",
        "access_key",
        "accesskey",
        "api_key",
        "apikey",
        "auth",
        "authorization",
        "awsaccesskeyid",
        "bearer",
        "client_secret",
        "code",
        "cookie",
        "credential",
        "credentials",
        "exportkey",
        "id_token",
        "jwt",
        "key",
        "oauth_token",
        "passphrase",
        "passwd",
        "pass_ticket",
        "password",
        "private_key",
        "pwd",
        "refresh_token",
        "secret",
        "secret_key",
        "secretkey",
        "session",
        "sessionid",
        "sid",
        "signature",
        "skey",
        "sso_token",
        "ticket",
        "token",
        "x-amz-security-token",
        "x-amz-signature",
        "xsec_token",
        "xsec_source",
    }
)
SECONDARY_CREDENTIAL_QUERY_KEY_FINGERPRINTS = frozenset(
    re.sub(r"[^a-z0-9]", "", key.casefold())
    for key in SECONDARY_CREDENTIAL_QUERY_KEYS
)
SECONDARY_CREDENTIAL_QUERY_KEY_MARKERS = (
    "apikey",
    "accesskey",
    "auth",
    "authorization",
    "bearer",
    "cookie",
    "credential",
    "credentials",
    "jwt",
    "oauth",
    "passphrase",
    "password",
    "passwd",
    "privatekey",
    "pwd",
    "secret",
    "session",
    "signature",
    "token",
    "xsec",
)
SECONDARY_TRACKING_QUERY_KEYS = frozenset(
    {"fbclid", "gclid", "igshid", "mc_cid", "mc_eid", "msclkid"}
)
SECONDARY_LOCAL_HOST_SUFFIXES = frozenset(
    {
        "alt",
        "example",
        "home",
        "home.arpa",
        "internal",
        "invalid",
        "lan",
        "local",
        "localdomain",
        "localhost",
        "onion",
        "test",
    }
)


class HarnessError(Exception):
    """可以直接展示给用户的工作台错误。"""


def relative(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def load_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError as exc:
        raise HarnessError(f"缺少文件：{relative(path)}") from exc
    except json.JSONDecodeError as exc:
        raise HarnessError(
            f"JSON 格式错误：{relative(path)} 第 {exc.lineno} 行第 {exc.colno} 列"
        ) from exc


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise HarnessError(f"缺少文件：{relative(path)}")
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as file:
        for lineno, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise HarnessError(
                    f"JSONL 格式错误：{relative(path)} 第 {lineno} 行：{exc.msg}"
                ) from exc
            if not isinstance(record, dict):
                raise HarnessError(
                    f"JSONL 记录必须是对象：{relative(path)} 第 {lineno} 行"
                )
            records.append(record)
    return records


def project_config() -> dict[str, Any]:
    config = load_json(CONFIG_PATH)
    if not isinstance(config, dict):
        raise HarnessError("config/project.json 的顶层必须是对象")
    return config


def admission_monitoring_enabled(
    config: dict[str, Any] | None = None,
) -> bool:
    """Return whether this repository owns the private annual-monitor artifact.

    The source repository carries institution-specific monitoring data.  Its
    public fixture receives the reusable engine but intentionally has no such
    private artifact, so validation and target-year mutation gates are enabled
    only on the source side of that one-way projection.
    """

    selected = config if config is not None else project_config()
    projection = selected.get("public_projection")
    return isinstance(projection, dict) and projection.get("mode") == "source"


def research_categories() -> frozenset[str]:
    categories = project_config().get("research_categories")
    if not isinstance(categories, list):
        return frozenset()
    return frozenset(
        item
        for item in categories
        if isinstance(item, str) and item.strip() == item and item
    )


def timezone() -> ZoneInfo:
    zone_name = project_config().get("timezone", "Asia/Shanghai")
    try:
        return ZoneInfo(zone_name)
    except Exception as exc:
        raise HarnessError(f"无效时区：{zone_name}") from exc


def now() -> datetime:
    return datetime.now(timezone())


def today() -> date:
    return now().date()


def parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise HarnessError(f"{field} 必须使用 YYYY-MM-DD：{value}") from exc


def parse_datetime(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise HarnessError(f"{field} 必须是 ISO 8601 时间：{value}") from exc
    if parsed.tzinfo is None:
        raise HarnessError(f"{field} 必须包含时区：{value}")
    return parsed


def required_text(value: str, field: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise HarnessError(f"{field} 不能为空")
    return cleaned


@contextmanager
def file_lock(lock_path: Path | None = None) -> Iterator[None]:
    selected_lock_path = lock_path or LOCK_PATH
    selected_lock_path.parent.mkdir(parents=True, exist_ok=True)
    selected_lock_path.touch(exist_ok=True)
    with selected_lock_path.open("r+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    try:
        with temporary.open("xb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> None:
    lines = [
        json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        for record in records
    ]
    atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))


def write_json(path: Path, value: Any) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2)
    atomic_write_text(path, f"{text}\n")


def next_id(records: list[dict[str, Any]], prefix: str) -> str:
    # Bound manual/corrupt suffixes before converting them to ``int``.  Apart
    # from matching the structured-learning schema, this prevents a hostile
    # multi-thousand-digit value from tripping Python's integer digit limit.
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d{{1,12}})$")
    numbers = []
    for record in records:
        match = pattern.match(str(record.get("id", "")))
        if match:
            numbers.append(int(match.group(1)))
    return f"{prefix}-{max(numbers, default=0) + 1:04d}"


def display_width(value: str) -> int:
    return sum(
        2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
        for character in value
    )


def format_table(headers: list[str], rows: list[list[Any]]) -> str:
    string_rows = [[str(cell) for cell in row] for row in rows]
    widths = [
        max(
            display_width(headers[index]),
            *(display_width(row[index]) for row in string_rows),
        )
        for index in range(len(headers))
    ]

    def render(row: list[str]) -> str:
        cells = [
            cell + " " * (widths[index] - display_width(cell))
            for index, cell in enumerate(row)
        ]
        return "  ".join(cells).rstrip()

    return "\n".join(
        [
            render(headers),
            render(["-" * width for width in widths]),
            *(render(row) for row in string_rows),
        ]
    )


def markdown_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def allowed_data_roots() -> list[Path]:
    roots = [ROOT.resolve()]
    for configured in project_config().get("adjacent_material_directories", []):
        path = Path(configured)
        if path.is_absolute():
            raise HarnessError(
                "adjacent_material_directories 只允许项目相对路径"
            )
        roots.append((ROOT / path).resolve())
    return roots


def resolve_data_path(raw_path: str, *, snapshot_only: bool = False) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        raise HarnessError(f"不允许绝对路径：{raw_path}")
    resolved = (ROOT / path).resolve()
    roots = [(ROOT / "snapshots").resolve()] if snapshot_only else allowed_data_roots()
    if not any(resolved.is_relative_to(root) for root in roots):
        scope = "snapshots/" if snapshot_only else "仓库或已配置资料目录"
        raise HarnessError(f"路径必须位于{scope}：{raw_path}")
    return resolved


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalized_exact_host(value: Any) -> str | None:
    if not isinstance(value, str) or not value or value != value.strip():
        return None
    host = value.lower().rstrip(".")
    if not host:
        return None
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        pass
    if len(host) > 253 or any(character in host for character in ":/*@?#[]"):
        return None
    labels = host.split(".")
    if not all(HOST_LABEL_PATTERN.fullmatch(label) for label in labels):
        return None
    return host


def _secondary_query_key_is_credential(key: str) -> bool:
    fingerprint = re.sub(r"[^a-z0-9]", "", key.casefold())
    if fingerprint in SECONDARY_CREDENTIAL_QUERY_KEY_FINGERPRINTS:
        return True

    # Preserve camel/separator boundaries so benign words such as
    # "secretariat" and "tokenomics" are not substring matches.
    separated = QUERY_KEY_CAMEL_BOUNDARY_PATTERN.sub(" ", key)
    tokens = tuple(
        match.group(0).casefold()
        for match in QUERY_KEY_TOKEN_PATTERN.finditer(separated)
    )
    if any(
        token in SECONDARY_CREDENTIAL_QUERY_KEY_MARKERS for token in tokens
    ):
        return True

    for start in range(len(tokens)):
        compound = tokens[start]
        for end in range(start + 1, len(tokens)):
            compound += tokens[end]
            if compound in SECONDARY_CREDENTIAL_QUERY_KEY_FINGERPRINTS:
                return True
    return False


def _url_credential_parameter_labels(parsed: Any) -> list[str]:
    """Return redacted labels for credential-bearing URL parameters."""

    labels: set[str] = set()
    for component_name, raw_component in (
        ("query", parsed.query),
        ("fragment", parsed.fragment),
    ):
        if not raw_component:
            continue
        try:
            pairs = parse_qsl(
                raw_component,
                keep_blank_values=True,
                errors="strict",
            )
        except (UnicodeDecodeError, ValueError) as exc:
            raise HarnessError(
                f"URL {component_name} 编码无效"
            ) from exc
        labels.update(
            f"{component_name}:{json.dumps(key, ensure_ascii=True)}"
            for key, _ in pairs
            if _secondary_query_key_is_credential(key)
        )
    return sorted(labels)


def _validated_url_parts(
    url: str,
    *,
    reject_credential_parameters: bool,
) -> Any:
    if not isinstance(url, str):
        raise HarnessError("URL 必须是字符串")
    if any(ord(character) <= 32 for character in url):
        raise HarnessError("无效 URL：包含空白或控制字符")
    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise HarnessError("无效 URL：无法解析") from exc
    if reject_credential_parameters:
        credential_labels = _url_credential_parameter_labels(parsed)
        if credential_labels:
            raise HarnessError(
                "URL query 或 fragment 不允许包含凭据参数："
                + ", ".join(credential_labels)
            )
    try:
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise HarnessError("无效 URL：主机或端口无效") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or normalized_exact_host(hostname) is None
        or port == 0
    ):
        raise HarnessError("无效 URL：协议、主机或端口无效")
    if parsed.username is not None or parsed.password is not None:
        raise HarnessError("URL 不允许包含用户名或密码")
    return parsed


def validate_url(url: str) -> None:
    _validated_url_parts(url, reject_credential_parameters=True)


def _secondary_platform_url_error(
    url: str,
    parsed: Any,
    hostname: str,
    query_pairs: list[tuple[str, str]],
    query_keys: list[str],
) -> tuple[bool, str | None]:
    """Return an optional private-extension verdict.

    The reusable engine intentionally works without the extension. Import
    failures inside an installed extension remain visible instead of silently
    weakening validation.
    """

    try:
        from .secondary_platforms import secondary_platform_url_error
    except ModuleNotFoundError as exc:
        expected_module = f"{__package__}.secondary_platforms"
        if exc.name != expected_module:
            raise
        return False, None
    return secondary_platform_url_error(
        url,
        parsed,
        hostname,
        query_pairs,
        query_keys,
    )


def validate_secondary_url(url: str) -> None:
    """Validate a public, stable URL suitable for secondary evidence.

    This validator is deliberately pure: it performs no network, filesystem,
    DNS, or project-config access.  Platform-specific rules keep search/share
    URLs and session-bearing URLs out of the durable source ledger.
    """

    try:
        parsed = _validated_url_parts(
            url,
            reject_credential_parameters=False,
        )
    except HarnessError as exc:
        raise HarnessError(
            "secondary URL 无效或包含禁止的认证信息"
        ) from exc
    hostname = normalized_exact_host(parsed.hostname) or ""
    if parsed.scheme != "https":
        raise HarnessError("secondary URL 必须使用 HTTPS")
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        if LEGACY_IPV4_HOST_PATTERN.fullmatch(hostname):
            raise HarnessError("secondary URL 不允许非规范 IPv4 地址")
        if "." not in hostname:
            raise HarnessError("secondary URL 必须使用公开完整域名")
        if any(
            hostname == suffix or hostname.endswith(f".{suffix}")
            for suffix in SECONDARY_LOCAL_HOST_SUFFIXES
        ):
            raise HarnessError("secondary URL 不允许本地或特殊用途域名")
    else:
        if (
            not literal_ip.is_global
            or literal_ip.is_multicast
            or literal_ip.is_reserved
            or literal_ip.is_unspecified
        ):
            raise HarnessError("secondary URL 不允许非全局可路由 IP")
    if "#" in url:
        raise HarnessError("secondary URL 不允许包含 fragment")

    try:
        decoded_query = unquote_plus(parsed.query, errors="strict")
        query_pairs = parse_qsl(
            parsed.query,
            keep_blank_values=True,
            errors="strict",
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise HarnessError("secondary URL query 编码无效") from exc
    if ";" in decoded_query:
        raise HarnessError("secondary URL query 不允许分号分隔或隐藏参数")
    query_keys = [key for key, _ in query_pairs]

    handled, platform_error = _secondary_platform_url_error(
        url,
        parsed,
        hostname,
        query_pairs,
        query_keys,
    )
    if platform_error is not None:
        raise HarnessError(platform_error)
    if handled:
        return

    unsafe_query_keys = sorted(
        {
            key
            for key in query_keys
            if (
                _secondary_query_key_is_credential(key)
                or key.casefold() in SECONDARY_TRACKING_QUERY_KEYS
                or key.casefold().startswith("utm_")
                or key.casefold().startswith("share")
            )
        }
    )
    if unsafe_query_keys:
        raise HarnessError(
            "secondary URL 包含凭据、跟踪或分享 query key："
            + ", ".join(unsafe_query_keys)
        )


def official_url_allowed(url: str) -> bool:
    try:
        hostname = normalized_exact_host(urlparse(url).hostname) or ""
    except ValueError:
        return False
    suffixes = [
        str(suffix).lower().lstrip(".").rstrip(".")
        for suffix in project_config().get("official_domain_suffixes", [])
    ]
    return any(
        hostname == suffix or hostname.endswith(f".{suffix}")
        for suffix in suffixes
    )


def official_publisher_allowed(publisher: str) -> bool:
    allowed = {
        str(item).strip()
        for item in project_config().get("required_official_publishers", [])
    }
    return publisher in allowed


def existing_snapshot(raw_path: str) -> Path:
    path = resolve_data_path(raw_path, snapshot_only=True)
    if not re.match(r"^\d{4}-\d{2}-\d{2}_", path.name):
        raise HarnessError("快照文件名必须以 YYYY-MM-DD_ 开头")
    if not path.is_file():
        raise HarnessError(f"快照不存在：{raw_path}")
    return path
