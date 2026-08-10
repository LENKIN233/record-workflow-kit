from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from ..core import (
    SOURCE_ID_PATTERN,
    SOURCE_KINDS,
    SOURCE_STATUSES,
    SOURCES_PATH,
    HarnessError,
    now,
    official_publisher_allowed,
    official_url_allowed,
    parse_date,
    parse_datetime,
    project_config,
    relative,
    sha256_file,
    validate_secondary_url,
    validate_url,
)
from ..domain import source_content_path
from .common import validate_exact_keys


SOURCE_FIELDS = frozenset(
    {
        "id",
        "title",
        "publisher",
        "kind",
        "url",
        "final_url",
        "redirect_chain",
        "local_path",
        "snapshot_path",
        "published_at",
        "publication_note",
        "applicable_year",
        "checked_at",
        "captured_at",
        "verified_at",
        "content_type",
        "content_length",
        "sha256",
        "claim",
        "status",
        "status_reason",
        "status_changed_at",
        "created_at",
    }
)


def source_validation_errors(
    sources: Any,
) -> list[str]:
    if not isinstance(sources, list):
        return ["data/sources.jsonl 顶层必须是数组"]
    errors: list[str] = []
    current_time = now()
    current_date = current_time.date()
    target_year = int(project_config()["exam_cycle"]["admission_year"])
    identifier_counts = Counter(
        source["id"]
        for source in sources
        if isinstance(source, dict)
        and isinstance(source.get("id"), str)
    )
    duplicate_ids = sorted(
        identifier
        for identifier, count in identifier_counts.items()
        if count > 1
    )
    if duplicate_ids:
        errors.append(f"来源 ID 重复：{', '.join(duplicate_ids)}")
    snapshot_counts = Counter(
        source["snapshot_path"]
        for source in sources
        if isinstance(source, dict)
        and isinstance(source.get("snapshot_path"), str)
        and source["snapshot_path"]
    )
    duplicate_snapshots = sorted(
        snapshot
        for snapshot, count in snapshot_counts.items()
        if count > 1
    )
    if duplicate_snapshots:
        errors.append(
            "来源快照被重复引用：" + ", ".join(duplicate_snapshots)
        )
    for index, source in enumerate(sources, start=1):
        if not isinstance(source, dict):
            errors.append(
                f"data/sources.jsonl 第 {index} 条必须是对象"
            )
            continue
        errors.extend(
            validate_exact_keys(
                source,
                SOURCE_FIELDS,
                SOURCES_PATH,
                index,
            )
        )
        identifier = str(source.get("id", f"第 {index} 条"))
        if not SOURCE_ID_PATTERN.fullmatch(identifier):
            errors.append(f"来源 ID 格式无效：{identifier}")
        kind = source.get("kind")
        if not isinstance(kind, str) or kind not in SOURCE_KINDS:
            errors.append(f"{identifier} 的来源类型无效")
        if kind == "secondary" and source.get("local_path") is not None:
            errors.append(f"{identifier} secondary 来源禁止使用 local_path")
        raw_status = source.get("status")
        if not isinstance(raw_status, str) or raw_status not in SOURCE_STATUSES:
            errors.append(f"{identifier} 的来源状态无效")
        if (
            not isinstance(source.get("title"), str)
            or not source["title"].strip()
        ):
            errors.append(f"{identifier} 缺少标题")
        if (
            not isinstance(source.get("publisher"), str)
            or not source["publisher"].strip()
        ):
            errors.append(f"{identifier} 缺少发布主体")
        if (
            not isinstance(source.get("claim"), str)
            or not source["claim"].strip()
        ):
            errors.append(f"{identifier} 缺少支持的结论")
        if source.get("publication_note") is not None and not isinstance(
            source.get("publication_note"), str
        ):
            errors.append(
                f"{identifier} publication_note 必须是字符串或 null"
            )
        if (
            not source.get("url")
            and not source.get("local_path")
            and not source.get("snapshot_path")
        ):
            errors.append(f"{identifier} 缺少 URL 或 local_path")
        if source.get("local_path") and source.get("snapshot_path"):
            errors.append(
                f"{identifier} local_path 与 snapshot_path 不能同时存在"
            )
        if source.get("url"):
            if not isinstance(source["url"], str):
                errors.append(f"{identifier} url 必须是字符串或 null")
            else:
                try:
                    if kind == "secondary":
                        validate_secondary_url(source["url"])
                    else:
                        validate_url(source["url"])
                except HarnessError as exc:
                    errors.append(f"{identifier} {exc}")
                else:
                    if (
                        kind == "official"
                        and not official_url_allowed(source["url"])
                    ):
                        errors.append(
                            f"{identifier} 的 official URL 不在配置的官方域名范围"
                        )
        if source.get("final_url"):
            if not isinstance(source["final_url"], str):
                errors.append(f"{identifier} final_url 必须是字符串或 null")
            else:
                try:
                    if kind == "secondary":
                        validate_secondary_url(source["final_url"])
                    else:
                        validate_url(source["final_url"])
                except HarnessError as exc:
                    errors.append(f"{identifier} final_url {exc}")
                else:
                    if (
                        kind == "official"
                        and not official_url_allowed(source["final_url"])
                    ):
                        errors.append(
                            f"{identifier} 的 official final_url 跳出官方域名范围"
                        )
        redirect_chain = source.get("redirect_chain")
        if not isinstance(redirect_chain, list):
            errors.append(f"{identifier} redirect_chain 必须是数组")
        else:
            if len(redirect_chain) > 6:
                errors.append(f"{identifier} redirect_chain 超过 5 次重定向上限")
            for redirect_index, redirect_url in enumerate(
                redirect_chain,
                start=1,
            ):
                if not isinstance(redirect_url, str):
                    errors.append(
                        f"{identifier} redirect_chain 第 {redirect_index} 项"
                        "必须是 URL 字符串"
                    )
                    continue
                try:
                    if kind == "secondary":
                        validate_secondary_url(redirect_url)
                    else:
                        validate_url(redirect_url)
                except HarnessError as exc:
                    errors.append(
                        f"{identifier} redirect_chain 第 {redirect_index} 项 {exc}"
                    )
                else:
                    if kind == "official" and not official_url_allowed(
                        redirect_url
                    ):
                        errors.append(
                            f"{identifier} 的 official redirect_chain "
                            f"第 {redirect_index} 项跳出官方域名范围"
                        )
            if redirect_chain:
                if redirect_chain[0] != source.get("url"):
                    errors.append(
                        f"{identifier} redirect_chain 首项必须等于原始 URL"
                    )
                if redirect_chain[-1] != source.get("final_url"):
                    errors.append(
                        f"{identifier} redirect_chain 末项必须等于最终 URL"
                    )
            elif source.get("final_url") is not None:
                errors.append(
                    f"{identifier} 有 final_url 时 redirect_chain 不能为空"
                )
        if (
            isinstance(raw_status, str)
            and raw_status in {"verified", "superseded"}
            and kind == "official"
            and not official_publisher_allowed(str(source.get("publisher", "")))
        ):
            errors.append(f"{identifier} 的 official 发布主体不在配置范围")
        for field in ("checked_at", "published_at"):
            if source.get(field):
                try:
                    parse_date(source[field], field)
                except HarnessError as exc:
                    errors.append(f"{identifier} {exc}")
        parsed_datetimes: dict[str, Any] = {}
        for field in (
            "created_at",
            "captured_at",
            "verified_at",
            "status_changed_at",
        ):
            if not source.get(field):
                continue
            try:
                parsed_datetimes[field] = parse_datetime(source[field], field)
            except HarnessError as exc:
                errors.append(f"{identifier} {exc}")
        for field, value in parsed_datetimes.items():
            if value > current_time:
                errors.append(f"{identifier} {field} 不能晚于当前时间")
        created_at = parsed_datetimes.get("created_at")
        captured_at = parsed_datetimes.get("captured_at")
        verified_at = parsed_datetimes.get("verified_at")
        status_changed_at = parsed_datetimes.get("status_changed_at")
        if created_at and captured_at and captured_at < created_at:
            errors.append(f"{identifier} captured_at 早于 created_at")
        if captured_at and verified_at and verified_at < captured_at:
            errors.append(f"{identifier} verified_at 早于 captured_at")
        if (
            created_at
            and status_changed_at
            and status_changed_at < created_at
        ):
            errors.append(f"{identifier} status_changed_at 早于 created_at")
        checked_at = None
        if source.get("checked_at"):
            try:
                checked_at = parse_date(source["checked_at"], "checked_at")
            except HarnessError:
                pass
        if checked_at and checked_at > current_date:
            errors.append(f"{identifier} checked_at 不能晚于今天")
        if source.get("published_at") and checked_at:
            try:
                if parse_date(source["published_at"], "published_at") > checked_at:
                    errors.append(f"{identifier} published_at 晚于 checked_at")
            except HarnessError:
                pass

        status = raw_status if isinstance(raw_status, str) else None
        if not source.get("status_changed_at"):
            errors.append(f"{identifier} 缺少 status_changed_at")
        if status in {"conflict", "superseded"}:
            if not str(source.get("status_reason") or "").strip():
                errors.append(f"{identifier} {status} 状态缺少 status_reason")
        elif source.get("status_reason") is not None:
            errors.append(f"{identifier} {status} 状态不应有 status_reason")
        if status == "registered":
            if not source.get("url"):
                errors.append(f"{identifier} registered 状态必须有 URL")
            for field in (
                "snapshot_path",
                "final_url",
                "captured_at",
                "verified_at",
                "content_type",
                "content_length",
                "sha256",
            ):
                if source.get(field) is not None:
                    errors.append(
                        f"{identifier} registered 状态不应有 {field}"
                    )
            if redirect_chain != []:
                errors.append(
                    f"{identifier} registered 状态 redirect_chain 必须为空"
                )
        if status in {"captured", "verified", "superseded", "conflict"}:
            if not source.get("captured_at"):
                errors.append(f"{identifier} {status} 状态缺少 captured_at")
            if not source.get("sha256"):
                errors.append(f"{identifier} {status} 状态缺少 sha256")
            if (
                not isinstance(source.get("content_type"), str)
                or not source["content_type"].strip()
            ):
                errors.append(f"{identifier} {status} 状态缺少 content_type")
            length = source.get("content_length")
            if not isinstance(length, int) or isinstance(length, bool) or length <= 0:
                errors.append(f"{identifier} {status} 状态 content_length 必须为正整数")
            if source.get("url") and not redirect_chain:
                errors.append(
                    f"{identifier} {status} URL 来源缺少 redirect_chain"
                )

        if status in {"verified", "superseded"}:
            if source.get("applicable_year") is None:
                errors.append(f"{identifier} {status} 状态缺少 applicable_year")
            if source.get("publisher") == "待核验":
                errors.append(f"{identifier} {status} 状态的发布主体仍为待核验")
            if "待核验" in str(source.get("claim", "")):
                errors.append(
                    f"{identifier} {status} 状态的 claim 仍包含“待核验”"
                )
            if not source.get("verified_at"):
                errors.append(f"{identifier} {status} 状态缺少 verified_at")
            if not source.get("published_at") and not str(
                source.get("publication_note", "")
            ).strip():
                errors.append(
                    f"{identifier} {status} 状态必须有 "
                    "published_at 或 publication_note"
                )
            if source.get("kind") == "official" and not source.get("url"):
                errors.append(f"{identifier} {status} 官方来源缺少原始 URL")
            if source.get("kind") == "official" and not source.get("snapshot_path"):
                errors.append(f"{identifier} {status} 官方来源缺少快照")
            if source.get("kind") == "secondary":
                if not isinstance(source.get("url"), str) or not source["url"]:
                    errors.append(
                        f"{identifier} {status} secondary 来源缺少公开 URL"
                    )
                if not source.get("snapshot_path"):
                    errors.append(
                        f"{identifier} {status} secondary 来源缺少快照"
                    )
        year = source.get("applicable_year")
        if year is not None and (
            not isinstance(year, int) or isinstance(year, bool) or year <= 0
        ):
            errors.append(f"{identifier} applicable_year 必须为正整数或 null")
        elif isinstance(year, int) and year > target_year + 1:
            errors.append(
                f"{identifier} applicable_year 不能晚于下一目标年份 "
                f"{target_year + 1}"
            )
        if not source.get("checked_at"):
            errors.append(f"{identifier} 缺少 checked_at")
        if not source.get("created_at"):
            errors.append(f"{identifier} 缺少 created_at")
        snapshot_path = source.get("snapshot_path")
        if snapshot_path:
            if not isinstance(snapshot_path, str):
                errors.append(
                    f"{identifier} snapshot_path 必须是字符串或 null"
                )
            elif not re.match(
                r"^\d{4}-\d{2}-\d{2}_", Path(snapshot_path).name
            ):
                errors.append(
                    f"{identifier} 快照文件名必须以 YYYY-MM-DD_ 开头"
                )
        try:
            content_path = source_content_path(source)
        except HarnessError as exc:
            errors.append(f"{identifier} {exc}")
            continue
        if content_path and not content_path.is_file():
            errors.append(f"{identifier} 本地文件不存在：{relative(content_path)}")
        elif status in {"captured", "verified", "superseded", "conflict"} and content_path is None:
            errors.append(f"{identifier} {status} 状态缺少可读取内容")
        elif content_path and status in {"captured", "verified", "superseded", "conflict"} and not source.get("sha256"):
            errors.append(f"{identifier} 本地内容缺少 sha256")
        elif source.get("sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(source["sha256"])):
                errors.append(f"{identifier} sha256 格式无效")
            elif content_path and sha256_file(content_path) != source["sha256"]:
                errors.append(f"{identifier} sha256 与本地内容不一致")
        if (
            content_path
            and content_path.is_file()
            and status in {"captured", "verified", "superseded", "conflict"}
            and isinstance(source.get("content_length"), int)
            and source["content_length"] != content_path.stat().st_size
        ):
            errors.append(f"{identifier} content_length 与本地内容不一致")
    return errors
