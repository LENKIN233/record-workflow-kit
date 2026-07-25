from __future__ import annotations

import argparse

from ..capture import fetch_url, file_content_metadata, snapshot_extension
from ..core import (
    SOURCES_PATH,
    HarnessError,
    atomic_write_bytes,
    existing_snapshot,
    file_lock,
    format_table,
    load_jsonl,
    next_id,
    now,
    official_publisher_allowed,
    official_url_allowed,
    parse_date,
    project_config,
    required_text,
    resolve_data_path,
    sha256_file,
    today,
    validate_url,
    write_jsonl,
)
from ..domain import source_content_path, source_issues, write_status_report
from ..validation import source_validation_errors


def find_source(
    sources: list[dict[str, object]], identifier: str
) -> dict[str, object]:
    source = next(
        (item for item in sources if item.get("id") == identifier),
        None,
    )
    if source is None:
        raise HarnessError(f"找不到来源：{identifier}")
    return source


def ensure_sources_valid(sources: list[dict[str, object]]) -> None:
    errors = source_validation_errors(sources)
    if errors:
        raise HarnessError("；".join(errors))


def command_source_add(args: argparse.Namespace) -> None:
    if not args.url and not args.local_path:
        raise HarnessError("--url 和 --local-path 至少填写一个")
    if args.kind == "official" and not args.url:
        raise HarnessError("official 来源必须提供 --url")
    if args.kind == "official" and args.local_path:
        raise HarnessError(
            "official 来源不能用 --local-path 代替快照；"
            "请先登记 URL，再使用 source-capture 或 source-attach"
        )
    if args.url:
        validate_url(args.url)
        if args.kind == "official" and not official_url_allowed(args.url):
            raise HarnessError(
                "official 来源 URL 不在 config/project.json 的官方域名范围内"
            )
    if args.local_path:
        local_path = resolve_data_path(args.local_path)
        if not local_path.is_file():
            raise HarnessError(f"本地文件不存在：{args.local_path}")
    if args.year is not None and args.year <= 0:
        raise HarnessError("--year 必须为正整数")
    target_year = int(project_config()["exam_cycle"]["admission_year"])
    if args.year is not None and args.year > target_year:
        raise HarnessError(f"--year 不能晚于目标适用年份 {target_year}")
    title = required_text(args.title, "title")
    publisher = required_text(args.publisher, "publisher")
    claim = required_text(args.claim, "claim")
    checked = (
        parse_date(args.checked, "checked").isoformat()
        if args.checked
        else today().isoformat()
    )
    published = (
        parse_date(args.published, "published").isoformat()
        if args.published
        else None
    )
    if published and parse_date(published, "published") > parse_date(
        checked, "checked"
    ):
        raise HarnessError("--published 不能晚于 --checked")
    with file_lock():
        sources = load_jsonl(SOURCES_PATH)
        timestamp = now().isoformat(timespec="seconds")
        record = {
            "id": next_id(sources, "SRC"),
            "title": title,
            "publisher": publisher,
            "kind": args.kind,
            "url": args.url,
            "final_url": None,
            "redirect_chain": [],
            "local_path": args.local_path,
            "snapshot_path": None,
            "published_at": published,
            "publication_note": None,
            "applicable_year": args.year,
            "checked_at": checked,
            "captured_at": None,
            "verified_at": None,
            "content_type": None,
            "content_length": None,
            "sha256": None,
            "claim": claim,
            "status": "registered",
            "status_reason": None,
            "status_changed_at": timestamp,
            "created_at": timestamp,
        }
        content_path = source_content_path(record)
        if content_path:
            record.update(file_content_metadata(content_path))
            record["sha256"] = sha256_file(content_path)
            record["captured_at"] = timestamp
            record["status"] = "captured"
            record["status_changed_at"] = timestamp
        sources.append(record)
        ensure_sources_valid(sources)
        write_jsonl(SOURCES_PATH, sources)
        write_status_report()
    print(
        f"已登记 {record['id']}：{record['title']}（{record['status']}）"
    )


def command_source_list(args: argparse.Namespace) -> None:
    sources = load_jsonl(SOURCES_PATH)
    if not args.all:
        sources = [
            source
            for source in sources
            if source.get("status") not in {"superseded"}
        ]
    rows = [
        [
            source.get("id", "-"),
            source.get("status", "-"),
            source.get("kind", "-"),
            source.get("applicable_year") or "-",
            source.get("checked_at") or "-",
            source.get("publisher", "-"),
            source.get("title", ""),
        ]
        for source in sources
    ]
    if rows:
        print(
            format_table(
                ["ID", "状态", "类型", "适用年", "核验日", "发布主体", "标题"],
                rows,
            )
        )
    else:
        print("没有符合条件的来源。")


def command_source_show(args: argparse.Namespace) -> None:
    source = find_source(load_jsonl(SOURCES_PATH), args.id)
    fields = (
        ("标题", "title"),
        ("状态", "status"),
        ("状态原因", "status_reason"),
        ("类型", "kind"),
        ("发布主体", "publisher"),
        ("适用年份", "applicable_year"),
        ("原始 URL", "url"),
        ("最终 URL", "final_url"),
        ("重定向链", "redirect_chain"),
        ("本地路径", "local_path"),
        ("快照", "snapshot_path"),
        ("发布日期", "published_at"),
        ("发布日期说明", "publication_note"),
        ("核验日期", "checked_at"),
        ("取证时间", "captured_at"),
        ("核验时间", "verified_at"),
        ("内容类型", "content_type"),
        ("内容字节数", "content_length"),
        ("SHA-256", "sha256"),
        ("支持结论", "claim"),
    )
    print(source["id"])
    for label, field in fields:
        value = source.get(field)
        if field == "redirect_chain" and isinstance(value, list):
            value = " → ".join(value) if value else "-"
        print(f"{label}：{value if value is not None else '-'}")


def command_source_capture(args: argparse.Namespace) -> None:
    sources = load_jsonl(SOURCES_PATH)
    source = find_source(sources, args.id)
    if source.get("status") != "registered":
        raise HarnessError(f"{args.id} 当前状态不是 registered")
    original_url = source.get("url")
    if not isinstance(original_url, str) or not original_url:
        raise HarnessError(f"{args.id} 没有可抓取的 URL")
    config = project_config()
    fetched = fetch_url(
        original_url,
        max_bytes=int(config.get("source_capture_max_bytes", 20 * 1024 * 1024)),
        timeout_seconds=int(config.get("source_capture_timeout_seconds", 30)),
        private_host_allowlist=config.get(
            "source_capture_private_host_allowlist",
            [],
        ),
        allowed_redirect_host_suffixes=(
            config.get("official_domain_suffixes", [])
            if source.get("kind") == "official"
            else ()
        ),
    )
    final_url = fetched["final_url"]
    redirect_chain = fetched.get("redirect_chain")
    if (
        not isinstance(redirect_chain, list)
        or not redirect_chain
        or redirect_chain[0] != original_url
        or redirect_chain[-1] != final_url
        or not all(isinstance(item, str) for item in redirect_chain)
    ):
        raise HarnessError("抓取结果的重定向链无效")
    validate_url(final_url)
    if source.get("kind") == "official" and not official_url_allowed(final_url):
        raise HarnessError("official 来源重定向后跳出官方域名范围")
    extension = snapshot_extension(fetched["content_type"], final_url)
    snapshot_path = f"snapshots/sources/{today().isoformat()}_{args.id}{extension}"
    destination = resolve_data_path(snapshot_path, snapshot_only=True)

    with file_lock():
        sources = load_jsonl(SOURCES_PATH)
        current = find_source(sources, args.id)
        if (
            current.get("status") != "registered"
            or current.get("url") != original_url
        ):
            raise HarnessError(f"{args.id} 在抓取期间已被修改，请重试")
        if destination.exists():
            raise HarnessError(f"快照已存在，不覆盖：{snapshot_path}")
        atomic_write_bytes(destination, fetched["content"])
        timestamp = now().isoformat(timespec="seconds")
        current["final_url"] = final_url
        current["redirect_chain"] = redirect_chain
        current["snapshot_path"] = snapshot_path
        current["captured_at"] = timestamp
        current["checked_at"] = today().isoformat()
        current["content_type"] = fetched["content_type"]
        current["content_length"] = fetched["content_length"]
        current["sha256"] = sha256_file(destination)
        current["status"] = "captured"
        current["status_reason"] = None
        current["status_changed_at"] = timestamp
        try:
            ensure_sources_valid(sources)
            write_jsonl(SOURCES_PATH, sources)
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        write_status_report()
    print(f"已取证 {args.id}：{snapshot_path}")


def command_source_attach(args: argparse.Namespace) -> None:
    snapshot = existing_snapshot(args.snapshot)
    redirect_chain = list(args.observed_url)
    if len(redirect_chain) > 6:
        raise HarnessError("--observed-url 最多记录 5 次重定向")
    for observed_url in redirect_chain:
        validate_url(observed_url)
    with file_lock():
        sources = load_jsonl(SOURCES_PATH)
        source = find_source(sources, args.id)
        if source.get("status") not in {"registered", "captured"}:
            raise HarnessError(f"{args.id} 当前状态不能附加快照")
        if source.get("snapshot_path"):
            raise HarnessError(f"{args.id} 已有快照，不允许覆盖")
        if source.get("local_path"):
            raise HarnessError(
                f"{args.id} 已有 local_path 取证内容，不能再附加第二份快照"
            )
        original_url = source.get("url")
        if redirect_chain[0] != original_url:
            raise HarnessError("--observed-url 首项必须等于来源原始 URL")
        final_url = redirect_chain[-1]
        if (
            source.get("kind") == "official"
            and any(
                not official_url_allowed(observed_url)
                for observed_url in redirect_chain
            )
        ):
            raise HarnessError("official 来源观察链跳出官方域名范围")
        timestamp = now().isoformat(timespec="seconds")
        source["final_url"] = final_url
        source["redirect_chain"] = redirect_chain
        source["snapshot_path"] = args.snapshot
        source["captured_at"] = timestamp
        source["checked_at"] = today().isoformat()
        source.update(file_content_metadata(snapshot))
        source["sha256"] = sha256_file(snapshot)
        source["status"] = "captured"
        source["status_reason"] = None
        source["status_changed_at"] = timestamp
        ensure_sources_valid(sources)
        write_jsonl(SOURCES_PATH, sources)
        write_status_report()
    print(f"已附加快照并取证 {args.id}：{args.snapshot}")


def command_source_verify(args: argparse.Namespace) -> None:
    publisher = required_text(args.publisher, "publisher")
    claim = required_text(args.claim, "claim")
    if publisher == "待核验":
        raise HarnessError("verified 来源不能使用“待核验”作为发布主体")
    if "待核验" in claim:
        raise HarnessError("verified 来源的 claim 不能包含“待核验”")
    if args.year <= 0:
        raise HarnessError("--year 必须为正整数")
    target_year = int(project_config()["exam_cycle"]["admission_year"])
    if args.year > target_year:
        raise HarnessError(f"--year 不能晚于目标适用年份 {target_year}")
    if not args.published and not args.publication_note:
        raise HarnessError("--published 和 --publication-note 至少提供一个")
    published = (
        parse_date(args.published, "published").isoformat()
        if args.published
        else None
    )
    if published and parse_date(published, "published") > today():
        raise HarnessError("--published 不能晚于今天")
    publication_note = (
        required_text(args.publication_note, "publication-note")
        if args.publication_note
        else None
    )
    with file_lock():
        sources = load_jsonl(SOURCES_PATH)
        source = find_source(sources, args.id)
        if source.get("status") not in {"captured", "conflict"}:
            raise HarnessError(
                f"{args.id} 当前状态不是 captured 或 conflict"
            )
        if source.get("kind") == "official" and not official_publisher_allowed(
            publisher
        ):
            raise HarnessError(
                "official 来源发布主体不在 config/project.json 的官方主体范围内"
            )
        candidate_url = source.get("url")
        if source.get("kind") == "official" and (
            not isinstance(candidate_url, str)
            or not candidate_url
            or not official_url_allowed(candidate_url)
        ):
            raise HarnessError(
                "official 来源 URL 不在 config/project.json 的官方域名范围内"
            )
        if source.get("kind") == "official" and not source.get("snapshot_path"):
            raise HarnessError("official 来源必须先附加或抓取快照")
        content_path = source_content_path(source)
        if not content_path or not content_path.is_file():
            raise HarnessError(f"{args.id} 缺少可读取的取证内容")
        if sha256_file(content_path) != source.get("sha256"):
            raise HarnessError(f"{args.id} 取证内容哈希不一致")
        timestamp = now().isoformat(timespec="seconds")
        source["publisher"] = publisher
        source["applicable_year"] = args.year
        source["checked_at"] = today().isoformat()
        source["status"] = "verified"
        source["status_reason"] = None
        source["status_changed_at"] = timestamp
        source["verified_at"] = timestamp
        source["claim"] = claim
        source["published_at"] = published
        source["publication_note"] = publication_note
        ensure_sources_valid(sources)
        write_jsonl(SOURCES_PATH, sources)
        write_status_report()
    print(f"已核验 {args.id}：{source['title']}")


def command_source_mark(args: argparse.Namespace) -> None:
    reason = required_text(args.reason, "reason")
    with file_lock():
        sources = load_jsonl(SOURCES_PATH)
        source = find_source(sources, args.id)
        if source.get("status") == "superseded":
            raise HarnessError(f"{args.id} 已是 superseded 终态")
        if source.get("status") == args.status:
            raise HarnessError(f"{args.id} 已是 {args.status}")
        if args.status == "superseded" and not source.get("verified_at"):
            raise HarnessError(
                f"{args.id} 从未 verified，不能标记为 superseded"
            )
        if (
            args.status == "conflict"
            and source.get("status") not in {"captured", "verified"}
        ):
            raise HarnessError(
                f"{args.id} 尚无已取证内容，不能标记为 conflict"
            )
        timestamp = now().isoformat(timespec="seconds")
        source["status"] = args.status
        source["status_reason"] = reason
        source["status_changed_at"] = timestamp
        ensure_sources_valid(sources)
        write_jsonl(SOURCES_PATH, sources)
        write_status_report()
    print(f"已将 {args.id} 标记为 {args.status}：{reason}")


def command_source_audit(_: argparse.Namespace) -> None:
    config = project_config()
    sources = load_jsonl(SOURCES_PATH)
    stale_days = int(config.get("source_stale_after_days", 120))
    issues = [
        issue
        for source in sources
        for issue in source_issues(source, stale_days)
    ]
    if issues:
        print("来源审计发现以下问题：")
        for issue in issues:
            print(f"- {issue}")
        raise SystemExit(1)
    print(f"来源审计通过：{len(sources)} 条记录。")
