from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..core import (
    ADMISSION_MONITORING_PATH,
    LEARNING_RECORDS_PATH,
    PROGRAMS_PATH,
    ROOT,
    SOURCES_PATH,
    STUDY_LOGS_PATH,
    TASKS_PATH,
    HarnessError,
    admission_monitoring_enabled,
    atomic_write_text,
    file_lock,
    format_table,
    load_json,
    load_jsonl,
    parse_date,
    project_config,
    relative,
    required_text,
    today,
)
from ..domain import (
    criterion_progress,
    slugify,
    sorted_tasks,
    unresolved_blockers,
    weekly_minutes,
    write_status_report,
)
from ..validation import (
    annual_material_status,
    collect_validation_errors,
    derive_monitor_status,
    external_source_reference_ids,
)


PUBLIC_PROJECTION_VALIDATION_ENV = "HARNESS_PUBLIC_PROJECTION_VALIDATION"
ABSOLUTE_USER_PATH_PATTERN = re.compile(
    r"(?:/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+|"
    r"[A-Za-z]:\\Users\\[^\\\s]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProjectionEntry:
    content: bytes
    mode: int


@dataclass(frozen=True)
class ProjectionPlan:
    target: Path
    engine: dict[str, ProjectionEntry]
    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[str, ...]
    mode_changed: tuple[str, ...]

    @property
    def has_drift(self) -> bool:
        return bool(
            self.added
            or self.removed
            or self.changed
            or self.mode_changed
        )


def command_status(_: argparse.Namespace) -> None:
    with file_lock():
        config = project_config()
        tasks = load_jsonl(TASKS_PATH)
        sources = load_jsonl(SOURCES_PATH)
        logs = load_jsonl(STUDY_LOGS_PATH)
        learning_records = load_jsonl(LEARNING_RECORDS_PATH)
        programs = load_json(PROGRAMS_PATH)
        monitoring = (
            load_json(ADMISSION_MONITORING_PATH)
            if admission_monitoring_enabled(config)
            else None
        )
    task_map = {task.get("id"): task for task in tasks}
    open_tasks = [task for task in tasks if task.get("status") != "done"]
    overdue = [
        task
        for task in open_tasks
        if task.get("due") and parse_date(task["due"], "due") < today()
    ]
    week_minutes = weekly_minutes(logs, today())
    cycle = config["exam_cycle"]
    target_year = cycle["admission_year"]
    current_programs = [
        program
        for program in programs.get("programs", [])
        if program.get("applicable_year") == target_year
        and program.get("verification_status") == "confirmed_current"
    ]
    baseline_programs = [
        program
        for program in programs.get("programs", [])
        if program.get("verification_status") == "baseline_previous"
    ]
    withdrawn_programs = [
        program
        for program in programs.get("programs", [])
        if program.get("verification_status") == "withdrawn"
    ]
    print(config["project"])
    print(
        f"目标：{cycle['initial_exam_year']} 年底阶段一 / "
        f"{cycle['admission_year']} 级归档 / "
        f"{' + '.join(config['required_subjects'])}"
    )
    print()
    print(f"未完成任务：{len(open_tasks)}（逾期 {len(overdue)}）")
    print(
        f"来源记录：{len(sources)}（verified "
        f"{sum(source.get('status') == 'verified' for source in sources)} / "
        f"captured {sum(source.get('status') == 'captured' for source in sources)} / "
        f"registered {sum(source.get('status') == 'registered' for source in sources)}）"
    )
    print(
        f"实体：目标年度已确认 {len(current_programs)} / "
        f"往年基线 {len(baseline_programs)} / "
        f"已撤销 {len(withdrawn_programs)}"
    )
    if monitoring is not None:
        monitor_rows = derive_monitor_status(monitoring, today())
        due_count = sum(
            row.get("due_status") == "due" for row in monitor_rows.values()
        )
        overdue_count = sum(
            row.get("due_status") == "overdue"
            for row in monitor_rows.values()
        )
        print(
            "正式招生材料门："
            f"{annual_material_status(monitoring, today())}"
            f"（due {due_count} / overdue {overdue_count}）"
        )
    print(f"本周学习：{week_minutes} 分钟 / {week_minutes / 60:.1f} 小时")
    print(f"结构化学习记录：{len(learning_records)} 条")
    print()

    rows = []
    for task in sorted_tasks(open_tasks)[:10]:
        rows.append(
            [
                task["id"],
                task.get("status", "-"),
                task.get("priority", "-"),
                task.get("due") or "-",
                criterion_progress(task),
                "、".join(unresolved_blockers(task, task_map)) or "-",
                task.get("title", ""),
            ]
        )
    if rows:
        print("任务队列")
        print(
            format_table(
                ["ID", "状态", "优先级", "截止", "验收", "未完成依赖", "任务"],
                rows,
            )
        )
    else:
        print("当前没有未完成任务。")


def command_report(_: argparse.Namespace) -> None:
    with file_lock():
        write_status_report()
    print("已生成 docs/generated/status.md")


def command_note_new(args: argparse.Namespace) -> None:
    template_path = ROOT / "templates" / f"{args.template}.md"
    if not template_path.exists():
        raise HarnessError(f"模板不存在：{relative(template_path)}")
    note_date = parse_date(args.date, "date") if args.date else today()
    title = required_text(args.title, "title")
    body = template_path.read_text(encoding="utf-8")
    body = body.replace("{{ title }}", title).replace(
        "{{ date }}", note_date.isoformat()
    )
    directory = ROOT / (
        "notes/daily" if args.template == "daily-note" else "notes"
    )
    output = directory / f"{note_date.isoformat()}_{slugify(title)}.md"
    with file_lock():
        if output.exists():
            raise HarnessError(f"笔记已存在，不覆盖：{relative(output)}")
        atomic_write_text(output, body)
    print(f"已创建 {relative(output)}")


def command_check(args: argparse.Namespace) -> None:
    profile = getattr(args, "profile", "local")
    with file_lock():
        errors = collect_validation_errors(profile=profile)
        if not errors:
            task_count = len(load_jsonl(TASKS_PATH))
            sources = load_jsonl(SOURCES_PATH)
            source_count = len(sources)
            log_count = len(load_jsonl(STUDY_LOGS_PATH))
            learning_record_count = len(load_jsonl(LEARNING_RECORDS_PATH))
            program_count = len(load_json(PROGRAMS_PATH)["programs"])
            external_count = len(external_source_reference_ids(sources))
    if errors:
        print("检查失败：")
        for error in errors:
            print(f"- {error}")
        raise SystemExit(1)
    print(
        f"检查通过：{task_count} 个任务，{source_count} 条来源，"
        f"{log_count} 条时长日志，{learning_record_count} 条结构化学习记录，"
        f"{program_count} 个实体。"
    )
    if profile == "remote":
        print(
            "校验 profile：remote；"
            f"{external_count} 条仓库外引用仅校验元数据，未验证文件 bytes。"
        )
    else:
        print(
            "校验 profile：local/full；"
            f"{external_count} 条仓库外引用已验证文件 bytes、sha256 与大小。"
        )


def git_output(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def git_path_set(*args: str) -> set[str]:
    result = git_output(*args)
    if result.returncode != 0:
        return set()
    return {path for path in result.stdout.split("\0") if path}


def projection_process(
    cwd: Path,
    *args: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args),
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def projection_git(
    cwd: Path,
    *args: str,
) -> subprocess.CompletedProcess[str]:
    return projection_process(cwd, "git", *args)


def projection_git_paths(cwd: Path) -> set[str]:
    result = projection_git(
        cwd,
        "ls-files",
        "--cached",
        "--others",
        "--exclude-standard",
        "-z",
    )
    if result.returncode != 0:
        raise HarnessError(
            f"无法读取公开投影文件集合：{result.stderr.strip()}"
        )
    deleted = projection_git(cwd, "ls-files", "--deleted", "-z")
    if deleted.returncode != 0:
        raise HarnessError(
            f"无法读取公开投影已删除文件：{deleted.stderr.strip()}"
        )
    deleted_paths = {
        path for path in deleted.stdout.split("\0") if path
    }
    return {
        path
        for path in result.stdout.split("\0")
        if path and path not in deleted_paths
    }


def safe_projection_path(raw_path: str, label: str) -> PurePosixPath:
    if (
        not isinstance(raw_path, str)
        or not raw_path
        or raw_path != raw_path.strip()
        or "\\" in raw_path
    ):
        raise HarnessError(f"{label} 必须是规范的仓库相对路径")
    path = PurePosixPath(raw_path)
    if (
        path.is_absolute()
        or not path.parts
        or any(part in {"", ".", ".."} for part in path.parts)
        or ".git" in path.parts
        or str(path) != raw_path
    ):
        raise HarnessError(f"{label} 不允许绝对路径、路径穿越或 .git")
    return path


def regular_projection_file(
    root: Path,
    relative_path: PurePosixPath,
    label: str,
) -> Path:
    current = root
    for part in relative_path.parts:
        current = current / part
        if current.is_symlink():
            raise HarnessError(f"{label} 不允许符号链接：{relative_path}")
    try:
        current.relative_to(root)
    except ValueError as exc:
        raise HarnessError(f"{label} 越出仓库边界：{relative_path}") from exc
    try:
        file_mode = current.stat().st_mode
    except FileNotFoundError as exc:
        raise HarnessError(f"{label} 不存在：{relative_path}") from exc
    if not stat.S_ISREG(file_mode):
        raise HarnessError(f"{label} 必须是普通文件：{relative_path}")
    return current


def projection_file_mode(path: Path) -> int:
    return 0o755 if path.stat().st_mode & 0o111 else 0o644


def source_projection_entries(
    projection: dict[str, object],
) -> dict[str, ProjectionEntry]:
    tracked_result = git_output("ls-files", "-z")
    if tracked_result.returncode != 0:
        raise HarnessError("无法读取私有仓 tracked 文件集合")
    tracked = {path for path in tracked_result.stdout.split("\0") if path}
    entries: dict[str, ProjectionEntry] = {}
    raw_paths = projection.get("engine_paths")
    if not isinstance(raw_paths, list):
        raise HarnessError("public_projection.engine_paths 配置无效")
    for raw_path in raw_paths:
        if not isinstance(raw_path, str):
            raise HarnessError("public_projection.engine_paths 必须是字符串数组")
        relative_path = safe_projection_path(
            raw_path,
            "public_projection.engine_paths",
        )
        if raw_path not in tracked:
            raise HarnessError(f"engine allowlist 路径未被 Git 跟踪：{raw_path}")
        source_path = regular_projection_file(
            ROOT,
            relative_path,
            "engine allowlist",
        )
        entries[raw_path] = ProjectionEntry(
            content=source_path.read_bytes(),
            mode=projection_file_mode(source_path),
        )
    return entries


def resolve_projection_target(
    projection: dict[str, object],
) -> Path:
    raw_target = projection.get("target_sibling")
    if not isinstance(raw_target, str):
        raise HarnessError("public_projection.target_sibling 配置无效")
    candidate = ROOT / raw_target
    if candidate.is_symlink():
        raise HarnessError("公开投影目标不允许是符号链接")
    try:
        target = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise HarnessError(f"公开投影目标不存在：{raw_target}") from exc
    if not target.is_dir() or target.parent != ROOT.resolve().parent:
        raise HarnessError("public_projection.target_sibling 必须指向同级目录")

    top_level = projection_git(target, "rev-parse", "--show-toplevel")
    if (
        top_level.returncode != 0
        or Path(top_level.stdout.strip()).resolve() != target
    ):
        raise HarnessError("公开投影目标不是独立 Git 仓库根目录")

    marker_path = regular_projection_file(
        target,
        PurePosixPath("config/project.json"),
        "公开投影 project marker",
    )
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError("公开投影 project marker 不是有效 UTF-8 JSON") from exc
    expected_project = projection.get("target_project")
    if (
        not isinstance(marker, dict)
        or marker.get("project") != expected_project
        or not isinstance(marker.get("public_projection"), dict)
        or marker["public_projection"].get("mode") != "fixture"
    ):
        raise HarnessError(
            "公开投影目标 project marker 不匹配，或目标不是 fixture 模式"
        )

    remote = projection_git(target, "remote", "get-url", "origin")
    expected_remote = projection.get("target_remote")
    if (
        remote.returncode != 0
        or remote.stdout.strip() != expected_remote
    ):
        raise HarnessError("公开投影目标 origin remote 与配置不一致")
    return target


def target_projection_entries(target: Path) -> dict[str, ProjectionEntry]:
    entries: dict[str, ProjectionEntry] = {}
    for raw_path in sorted(projection_git_paths(target)):
        relative_path = safe_projection_path(raw_path, "公开投影目标路径")
        target_path = regular_projection_file(
            target,
            relative_path,
            "公开投影目标文件",
        )
        entries[raw_path] = ProjectionEntry(
            content=target_path.read_bytes(),
            mode=projection_file_mode(target_path),
        )
    return entries


def managed_projection_path(path: str, engine_paths: set[str]) -> bool:
    if path in engine_paths:
        return True
    managed_directories = {
        str(PurePosixPath(engine_path).parent)
        for engine_path in engine_paths
        if PurePosixPath(engine_path).parent != PurePosixPath(".")
    }
    return any(
        path.startswith(f"{directory}/")
        for directory in managed_directories
    )


def scan_projection_entries(
    entries: dict[str, ProjectionEntry],
    forbidden_terms: object,
) -> None:
    if not isinstance(forbidden_terms, list):
        raise HarnessError("public_projection.forbidden_terms 配置无效")
    normalized_terms = [
        term.casefold()
        for term in forbidden_terms
        if isinstance(term, str) and term
    ]
    for raw_path, entry in sorted(entries.items()):
        candidates = [raw_path]
        try:
            candidates.append(entry.content.decode("utf-8"))
        except UnicodeDecodeError:
            pass
        for candidate in candidates:
            folded = candidate.casefold()
            leaked = next(
                (
                    forbidden_terms[index]
                    for index, term in enumerate(normalized_terms)
                    if term in folded
                ),
                None,
            )
            if leaked is not None:
                raise HarnessError(
                    f"公开投影泄漏扫描失败：{raw_path} 包含禁止项 {leaked!r}"
                )
            if ABSOLUTE_USER_PATH_PATTERN.search(candidate):
                raise HarnessError(
                    f"公开投影泄漏扫描失败：{raw_path} 包含绝对用户路径"
                )


def write_projection_tree(
    destination: Path,
    entries: dict[str, ProjectionEntry],
) -> None:
    for raw_path, entry in entries.items():
        path = destination.joinpath(*PurePosixPath(raw_path).parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(entry.content)
        path.chmod(entry.mode)


def validate_projection_tree(
    entries: dict[str, ProjectionEntry],
) -> None:
    with tempfile.TemporaryDirectory(
        prefix="harness-public-projection-"
    ) as directory:
        staged = Path(directory) / "public"
        staged.mkdir()
        write_projection_tree(staged, entries)
        initialized = projection_git(staged, "init", "-q")
        if initialized.returncode != 0:
            raise HarnessError("无法初始化临时公开投影 Git 仓库")
        added = projection_git(staged, "add", "-A")
        if added.returncode != 0:
            raise HarnessError(
                f"无法暂存临时公开投影：{added.stderr.strip()}"
            )
        committed = projection_git(
            staged,
            "-c",
            "user.name=Harness Projection",
            "-c",
            "user.email=harness-projection@example.invalid",
            "commit",
            "-qm",
            "validate public projection",
        )
        if committed.returncode != 0:
            raise HarnessError(
                f"无法提交临时公开投影：{committed.stderr.strip()}"
            )
        if not sys.executable:
            raise HarnessError("无法确定启动 harness 的 Python 解释器")
        quality_env = os.environ.copy()
        for variable in (
            "PYTHON",
            "MAKEFLAGS",
            "GNUMAKEFLAGS",
            "MAKEFILES",
            "MAKEOVERRIDES",
        ):
            quality_env.pop(variable, None)
        quality_env[PUBLIC_PROJECTION_VALIDATION_ENV] = "1"
        quality = projection_process(
            staged,
            "make",
            f"PYTHON={sys.executable}",
            "quality-repo",
            env=quality_env,
        )
        if quality.returncode != 0:
            details = (quality.stdout + "\n" + quality.stderr).strip()
            raise HarnessError(
                "公开投影临时 quality-repo 失败：\n"
                + details[-6000:]
                + "\n请确认启动 harness 的 Python 已安装 "
                "requirements-dev.txt。"
            )


def build_projection_plan() -> ProjectionPlan:
    config = project_config()
    projection = config.get("public_projection")
    if (
        not isinstance(projection, dict)
        or projection.get("mode") != "source"
    ):
        raise HarnessError("当前项目不是 public_projection source 模式")
    engine = source_projection_entries(projection)
    target = resolve_projection_target(projection)
    actual = target_projection_entries(target)
    engine_paths = set(engine)
    actual_managed = {
        path
        for path in actual
        if managed_projection_path(path, engine_paths)
    }
    removed = tuple(sorted(actual_managed - engine_paths))
    added = tuple(sorted(engine_paths - set(actual)))
    common = engine_paths & set(actual)
    changed = tuple(
        sorted(
            path
            for path in common
            if engine[path].content != actual[path].content
        )
    )
    mode_changed = tuple(
        sorted(
            path
            for path in common
            if engine[path].mode != actual[path].mode
        )
    )
    expected = {
        path: entry
        for path, entry in actual.items()
        if path not in removed
    }
    expected.update(engine)
    scan_projection_entries(
        expected,
        projection.get("forbidden_terms"),
    )
    validate_projection_tree(expected)
    return ProjectionPlan(
        target=target,
        engine=engine,
        added=added,
        removed=removed,
        changed=changed,
        mode_changed=mode_changed,
    )


def print_projection_drift(plan: ProjectionPlan) -> None:
    groups = (
        ("新增", "+", plan.added),
        ("删除", "-", plan.removed),
        ("内容变化", "~", plan.changed),
        ("权限变化", "^", plan.mode_changed),
    )
    for label, marker, paths in groups:
        if paths:
            print(f"{label}（{len(paths)}）")
            for path in paths:
                print(f"  {marker} {path}")


def atomic_projection_write(path: Path, entry: ProjectionEntry) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.public-projection-",
        dir=path.parent,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(entry.content)
            file.flush()
            os.fsync(file.fileno())
        temporary_path.chmod(entry.mode)
        os.replace(temporary_path, path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def command_public_projection_check(_: argparse.Namespace) -> None:
    plan = build_projection_plan()
    if plan.has_drift:
        print("公开 engine 投影存在漂移：")
        print_projection_drift(plan)
        raise SystemExit(1)
    print("公开 engine 投影：同步，临时 quality-repo 已通过。")


def command_public_projection_sync(_: argparse.Namespace) -> None:
    plan = build_projection_plan()
    if not plan.has_drift:
        print("公开 engine 投影：已同步，无需写入。")
        return
    for raw_path in plan.removed:
        target_path = plan.target.joinpath(*PurePosixPath(raw_path).parts)
        target_path.unlink()
    for raw_path, entry in plan.engine.items():
        atomic_projection_write(
            plan.target.joinpath(*PurePosixPath(raw_path).parts),
            entry,
        )
    print_projection_drift(plan)
    print(
        "公开 engine 投影已同步；未提交、未推送，"
        "请审阅目标仓库 diff。"
    )


def git_readiness_issues() -> list[str]:
    if git_output("rev-parse", "--is-inside-work-tree").returncode != 0:
        return ["当前目录不是 Git 仓库"]
    issues: list[str] = []
    top_level = git_output("rev-parse", "--show-toplevel")
    if (
        top_level.returncode != 0
        or top_level.stdout.strip() != str(ROOT.resolve())
    ):
        issues.append("项目根目录不是当前 Git 仓库的顶层目录")
    has_head = git_output("rev-parse", "--verify", "HEAD").returncode == 0
    if not has_head:
        issues.append("仓库没有 Git HEAD，当前文件无法从提交基线恢复")
    project_paths = git_path_set(
        "ls-files",
        "--cached",
        "--others",
        "--exclude-standard",
        "-z",
    )
    tracked_paths = git_path_set("ls-files", "-z")
    untracked_paths = sorted(project_paths - tracked_paths)
    if untracked_paths:
        issues.append(
            "未忽略的项目文件尚未被 Git 跟踪："
            + ", ".join(untracked_paths)
        )
    if has_head:
        head_paths = git_path_set(
            "ls-tree",
            "-r",
            "--name-only",
            "-z",
            "HEAD",
        )
        absent_from_head = sorted(project_paths - head_paths)
        if absent_from_head:
            issues.append(
                "未忽略的项目文件尚未进入 HEAD："
                + ", ".join(absent_from_head)
            )
    return issues


def command_git_readiness(_: argparse.Namespace) -> None:
    issues = git_readiness_issues()
    if issues:
        print("Git 可恢复性检查失败：")
        for issue in issues:
            print(f"- {issue}")
        raise SystemExit(1)
    status = git_output("status", "--short")
    changes = len([line for line in status.stdout.splitlines() if line.strip()])
    print(f"Git 可恢复性：通过（当前有 {changes} 个未提交路径）")


def command_doctor(_: argparse.Namespace) -> None:
    print(f"项目根目录：{ROOT}")
    print(f"Python：{sys.version.split()[0]}")
    if sys.version_info < (3, 11):
        raise HarnessError("需要 Python 3.11 或更高版本")
    if git_output("rev-parse", "--is-inside-work-tree").returncode != 0:
        raise HarnessError("当前目录不是 Git 仓库")
    print("Git：仓库可用")
    git_status = git_output("status", "--short")
    changes = len([line for line in git_status.stdout.splitlines() if line.strip()])
    print(f"Git 工作区：{changes} 个未提交路径")
    readiness_issues = git_readiness_issues()
    if readiness_issues:
        print("Git 可恢复性：失败")
        for issue in readiness_issues:
            print(f"- {issue}")
    else:
        print("Git 可恢复性：通过")
    with file_lock():
        errors = collect_validation_errors()
    if errors:
        print("数据与代码基线检查失败：")
        for error in errors:
            print(f"- {error}")
        raise SystemExit(1)
    print("数据与代码基线：通过")
    if readiness_issues:
        raise SystemExit(1)
    print("下一步：运行 `python3 scripts/harness.py task-list` 选择一个任务。")
