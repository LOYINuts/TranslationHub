#!/usr/bin/env python3
"""把参考汉化的 ESP 导出成本地 JSON 快照，避免每次 review 都重新解包。

用法：
    uv run tools/export_reference.py            # 导出 mods.toml [reference] 里全部项目
    uv run tools/export_reference.py <dir>      # 只导出某个项目（如 lost-grimoire）
    uv run tools/export_reference.py --list     # 只列出配置，不导出

快照落 ``reference/<dir>.json``，结构为 ``{"sources": [...], "plugins": {插件名: [条目]}}``，
每个条目形如 ``{"form_id", "type", "index", "editor_id", "reference"}``：
``reference`` 是参考 ESP 里的当前文本（即参考译文），``form_id``/``type``/``index``
与 ``translations.dsd.json`` 同构，可直接按键对比。参考 ESP 只含中文、没有英文原文，
所以快照不保存英文。

来源在 ``mods.toml`` 的 ``[reference.<dir>]`` 配置，``sources`` 是 ``[upstream] local_roots``
下的相对目录；同一项目可给多个来源目录（如 Lost Grimoire 本体 + 补丁）。
"""

from __future__ import annotations

import argparse
import json
import logging
import tomllib
from pathlib import Path

import esp_io
from config import repo_root, setup_cli_logging

log = logging.getLogger(__name__)

PLUGIN_SUFFIXES = (".esp", ".esl", ".esm")


def load_reference_config(root: Path) -> dict[str, list[str]]:
    """读取 ``mods.toml`` 的 ``[reference]`` 表：项目名 -> 相对来源目录列表。"""
    with (root / "mods.toml").open("rb") as file:
        data = tomllib.load(file)
    table = data.get("reference", {})
    config: dict[str, list[str]] = {}
    for name, entry in table.items():
        sources = entry.get("sources", []) if isinstance(entry, dict) else entry
        config[name] = [str(item) for item in sources]
    return config


def resolve_sources(root: Path, names: list[str]) -> list[Path]:
    """把 ``mods.toml`` 的 ``[upstream] local_roots`` 与来源目录拼接成绝对目录。"""
    with (root / "mods.toml").open("rb") as file:
        data = tomllib.load(file)
    local_roots = [
        Path(item) for item in data.get("upstream", {}).get("local_roots", [])
    ]
    resolved: list[Path] = []
    for name in names:
        for base in local_roots:
            candidate = base / name
            if candidate.is_dir():
                resolved.append(candidate)
                break
        else:
            raise SystemExit(
                f"找不到参考来源目录：{name}（已查 local_roots：{local_roots}）"
            )
    return resolved


def plugin_paths(source_dirs: list[Path]) -> dict[str, Path]:
    """枚举来源目录下的全部 ESP/ESL/ESM，返回 {插件名: 绝对路径}。"""
    plugins: dict[str, Path] = {}
    for directory in source_dirs:
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.suffix.lower() in PLUGIN_SUFFIXES:
                if path.name in plugins:
                    raise SystemExit(
                        f"插件重名：{path.name}（{plugins[path.name]} 与 {path}）"
                    )
                plugins[path.name] = path
    return plugins


def export_project(root: Path, name: str, sources: list[str]) -> dict:
    """导出一个项目的参考快照，返回待写盘的对象。"""
    source_dirs = resolve_sources(root, sources)
    plugins = plugin_paths(source_dirs)
    if not plugins:
        raise SystemExit(f"{name}: 来源目录里没有 ESP/ESL/ESM：{source_dirs}")

    snapshot: dict[str, list[dict]] = {}
    for plugin_name, path in plugins.items():
        entries = esp_io.extract_dsd_entries({plugin_name: path})
        snapshot[plugin_name] = [
            {
                "form_id": entry["form_id"],
                "type": entry["type"],
                "index": entry["index"],
                "editor_id": entry["editor_id"],
                "reference": entry["original"],
            }
            for entry in entries
        ]
        log.info("%s: %s -> %d 条", name, plugin_name, len(entries))

    return {
        "sources": [str(directory) for directory in source_dirs],
        "plugins": snapshot,
    }


def write_snapshot(root: Path, name: str, payload: dict) -> Path:
    out_dir = root / "reference"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / f"{name}.json"
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    with out_path.open("w", encoding="utf-8", newline="\n") as file:
        file.write(text)
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出参考汉化 ESP 为本地 JSON 快照")
    parser.add_argument("projects", nargs="*", help="要导出的项目（默认全部）")
    parser.add_argument("--list", action="store_true", help="只列出已配置的项目")
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")
    args = parser.parse_args(argv)
    setup_cli_logging(verbose=args.verbose)

    root = Path(repo_root())
    config = load_reference_config(root)
    if not config:
        raise SystemExit("mods.toml 没有 [reference] 配置")

    if args.list:
        for name, sources in config.items():
            print(f"{name}: {', '.join(sources)}")
        return 0

    selected = args.projects or list(config)
    unknown = [name for name in selected if name not in config]
    if unknown:
        raise SystemExit(
            f"未配置的项目：{', '.join(unknown)}（可选：{', '.join(config)}）"
        )

    for name in selected:
        payload = export_project(root, name, config[name])
        out_path = write_snapshot(root, name, payload)
        count = sum(len(entries) for entries in payload["plugins"].values())
        print(f"{name}: {len(payload['plugins'])} 个插件 / {count} 条 -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
