from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from ..core import ROOT, relative


MARKDOWN_LINK_PATTERN = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
IGNORED_TEXT_DIRECTORIES = frozenset(
    {
        ".git",
        ".harness-migrations",
        ".hypothesis",
        ".pytest_cache",
        ".venv",
        "__pycache__",
        "htmlcov",
    }
)


def ignored_text_path(path: Path) -> bool:
    return any(part in IGNORED_TEXT_DIRECTORIES for part in path.parts)


def markdown_link_errors(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    for path in sorted(root.rglob("*.md")):
        if ignored_text_path(path) or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for match in MARKDOWN_LINK_PATTERN.finditer(line):
                raw_target = match.group(1).strip()
                if not raw_target or raw_target.startswith("#"):
                    continue
                if raw_target.startswith("<") and raw_target.endswith(">"):
                    raw_target = raw_target[1:-1]
                parsed = urlparse(raw_target)
                if parsed.scheme or raw_target.startswith("//"):
                    continue
                path_part = unquote(raw_target.split("#", 1)[0])
                if not path_part:
                    continue
                target = (path.parent / path_part).resolve()
                if not target.exists():
                    errors.append(
                        f"Markdown 链接不存在：{relative(path)}:{lineno} "
                        f"-> {raw_target}"
                    )
    return errors


def text_quality_errors(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    text_names = {
        "Makefile",
        ".coveragerc",
        ".gitattributes",
        ".gitignore",
    }
    text_suffixes = {
        ".cfg",
        ".ini",
        ".json",
        ".jsonl",
        ".md",
        ".py",
        ".sh",
        ".toml",
        ".txt",
        ".yaml",
        ".yml",
    }
    for path in sorted(root.rglob("*")):
        if ignored_text_path(path) or not path.is_file():
            continue
        if path.name not in text_names and path.suffix.lower() not in text_suffixes:
            continue
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"文本文件不是 UTF-8：{relative(path)}")
            continue
        if b"\r\n" in raw:
            errors.append(f"文本文件必须使用 LF 换行：{relative(path)}")
        if text and not text.endswith("\n"):
            errors.append(f"文本文件末尾缺少换行：{relative(path)}")
        if raw.endswith(b"\n\n"):
            errors.append(f"文本文件末尾存在多余空行：{relative(path)}")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if line.endswith((" ", "\t")):
                errors.append(f"行尾存在空白：{relative(path)}:{lineno}")
    for executable in (root / "init.sh", root / "scripts" / "harness.py"):
        if executable.exists() and not os.access(executable, os.X_OK):
            errors.append(f"脚本缺少可执行权限：{relative(executable)}")
    errors.extend(markdown_link_errors(root))
    return errors
