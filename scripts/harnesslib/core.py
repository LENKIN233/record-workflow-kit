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
from urllib.parse import urlparse
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]
HARNESS_VERSION = "0.5.0"
CONFIG_PATH = ROOT / "config" / "project.json"
SOURCES_PATH = ROOT / "data" / "sources.jsonl"
TASKS_PATH = ROOT / "data" / "tasks.jsonl"
STUDY_LOGS_PATH = ROOT / "data" / "study_logs.jsonl"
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
HOST_LABEL_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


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
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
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


def validate_url(url: str) -> None:
    if not isinstance(url, str):
        raise HarnessError(f"URL 必须是字符串：{url}")
    if any(ord(character) <= 32 for character in url):
        raise HarnessError(f"无效 URL：{url}")
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise HarnessError(f"无效 URL：{url}") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or normalized_exact_host(hostname) is None
        or port == 0
    ):
        raise HarnessError(f"无效 URL：{url}")
    if parsed.username is not None or parsed.password is not None:
        raise HarnessError("URL 不允许包含用户名或密码")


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
