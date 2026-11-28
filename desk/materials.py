"""读取并校验本地演练资料。

资料是逐行 UTF-8 JSON。业务编号只在所在文件内唯一，跨文件引用必须显式
经 references.py 解析，不能按行号或位置猜测。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class MaterialError(ValueError):
    """资料缺字段、编号重复或引用不成立时抛出。"""


REQUIRED_COLUMNS = {
    "windows": ("id", "name", "name_en", "info"),
    "guides": (
        "id",
        "topic",
        "authority",
        "window",
        "language",
        "issue",
        "edition",
        "parent",
        "text",
    ),
    "requests": ("id", "time", "language", "text"),
    "handoffs": ("id", "request", "time", "state", "source", "note"),
}


@dataclass(frozen=True)
class Window:
    id: str
    name: str
    name_en: str
    info: tuple[str, ...]


@dataclass(frozen=True)
class Guide:
    id: str
    topic: str
    authority: str
    window: str | None
    language: str
    issue: str
    edition: int
    parent: str | None
    text: str


@dataclass(frozen=True)
class Request:
    id: str
    time: str
    language: str
    text: str


@dataclass(frozen=True)
class Handoff:
    id: str
    request: str
    time: str
    state: str
    source: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class Materials:
    windows: dict[str, Window]
    guides: dict[str, Guide]
    requests: dict[str, Request]
    handoffs: dict[str, Handoff]


def _read_rows(path: Path, name: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise MaterialError(f"{name}.jsonl 第 {number} 行不是合法 JSON：{exc}") from exc
        if not isinstance(row, dict):
            raise MaterialError(f"{name}.jsonl 第 {number} 行不是 JSON 对象")
        missing = [column for column in REQUIRED_COLUMNS[name] if column not in row]
        if missing:
            raise MaterialError(
                f"{name}.jsonl 第 {number} 行缺少字段：{', '.join(missing)}"
            )
        rows.append(row)
    return rows


def _index(rows: list[dict[str, Any]], name: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key:
            raise MaterialError(f"{name}.jsonl 存在空编号")
        if key in indexed:
            raise MaterialError(f"{name}.jsonl 编号重复：{key}")
        indexed[key] = row
    return indexed


def load_materials(root: str | Path) -> Materials:
    """读取 materials/ 下的四个文件并做最低限度的一致性校验。"""

    base = Path(root)
    raw = {
        name: _index(_read_rows(base / "materials" / f"{name}.jsonl", name), name)
        for name in REQUIRED_COLUMNS
    }

    windows = {
        key: Window(
            id=row["id"],
            name=row["name"],
            name_en=row["name_en"],
            info=tuple(row["info"]),
        )
        for key, row in raw["windows"].items()
    }
    guides = {
        key: Guide(
            id=row["id"],
            topic=row["topic"],
            authority=row["authority"],
            window=row["window"],
            language=row["language"],
            issue=row["issue"],
            edition=row["edition"],
            parent=row["parent"],
            text=row["text"],
        )
        for key, row in raw["guides"].items()
    }
    requests = {
        key: Request(
            id=row["id"],
            time=row["time"],
            language=row["language"],
            text=row["text"],
        )
        for key, row in raw["requests"].items()
    }
    handoffs = {
        key: Handoff(
            id=row["id"],
            request=row["request"],
            time=row["time"],
            state=row["state"],
            source=tuple(row["source"]),
            note=row["note"],
        )
        for key, row in raw["handoffs"].items()
    }

    materials = Materials(windows=windows, guides=guides, requests=requests, handoffs=handoffs)
    _check_references(materials)
    return materials


def _check_references(materials: Materials) -> None:
    for guide in materials.guides.values():
        if guide.window is not None and guide.window not in materials.windows:
            raise MaterialError(f"说明 {guide.id} 指向未知窗口 {guide.window}")
        if guide.parent is not None and guide.parent not in materials.guides:
            raise MaterialError(f"说明 {guide.id} 指向未知前版 {guide.parent}")
        if guide.language not in ("zh", "en"):
            raise MaterialError(f"说明 {guide.id} 语言未知：{guide.language}")
        if guide.authority not in ("central", "desk"):
            raise MaterialError(f"说明 {guide.id} 发布方未知：{guide.authority}")
    for handoff in materials.handoffs.values():
        if handoff.request not in materials.requests:
            raise MaterialError(f"交接 {handoff.id} 指向未知留言 {handoff.request}")
        if handoff.state not in ("draft", "sent"):
            raise MaterialError(f"交接 {handoff.id} 状态未知：{handoff.state}")
        for source in handoff.source:
            if source not in materials.guides:
                raise MaterialError(f"交接 {handoff.id} 引用了未知说明 {source}")
            if materials.guides[source].issue > handoff.time:
                raise MaterialError(
                    f"交接 {handoff.id} 早于其引用的说明 {source} 发布时点"
                )
