#!/usr/bin/env python3
"""Build translated-ESP FOMODs for the CC "Tweaks and Enhancements" mods.

用法：
    uv run tools/build_cc_tweaks_fomod.py <dir> [--check|--changed|--sync --yes|--accept-source|--build]

``<dir>`` 是 ``esp_translation/`` 下含 ``manifest.json`` 与 ``translations.dsd.json``
的目录。manifest 用 ``archives`` 列出一个或多个上游 7z、用 ``plugins`` 指向包内插件，
可把本体与可选补丁打进同一个 FOMOD（补丁按 ``dependency`` 生成依赖感知的可选组件）。
只输出汉化后的 ESP 载荷；先装原版，再用本包覆盖。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent


def write_module_config(root: Path, manifest: dict) -> None:
    required = [
        fomod_io.render_plugin(
            manifest["display_name"],
            "汉化版核心插件。请先安装原版模组，再用本汉化覆盖对应 ESP。",
            [("core", 0)],
            fomod_io.type_required("Required"),
        )
    ]
    groups = [fomod_io.render_group("核心文件", "SelectAll", required)]

    optional = []
    for index, item in enumerate(manifest.get("optional", []), start=1):
        folder = item.get("folder") or f"optional{index}"
        dependency = item.get("dependency")
        descriptor = (
            fomod_io.type_dependency(
                "Optional", [("And", [("file", dependency)], "Recommended")]
            )
            if dependency
            else fomod_io.type_required("Optional")
        )
        optional.append(
            fomod_io.render_plugin(
                item["name"], item["description"], [(folder, 0)], descriptor
            )
        )
    if optional:
        groups.append(fomod_io.render_group("可选补丁", "SelectAny", optional))

    fomod_io.write_config(root, manifest["module_name"], "安装汉化 ESP", groups)


def write_info(root: Path, manifest: dict) -> None:
    fomod_io.write_info(
        root,
        manifest["display_name"],
        manifest["version"],
        website=f"https://www.nexusmods.com/skyrimspecialedition/mods/{manifest['nexus_id']}",
        description=manifest["description"],
    )


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    folder_of: dict[str, str] = {}
    for plugin in manifest.get("required", manifest["plugins"].keys()):
        folder_of[plugin] = "core"
    for index, item in enumerate(manifest.get("optional", []), start=1):
        folder_of[item["plugin"]] = item.get("folder") or f"optional{index}"
    layout = {plugin: folder_of[plugin] for plugin in manifest["plugins"]}
    return fomod_io.build_esp_fomod(
        manifest, dsd_path, layout, write_xml, label="cc-tweaks"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dir", help="esp_translation 下的模组目录名")
    fomod_io.add_action_arguments(parser)
    args = parser.parse_args()
    fomod_io.validate_action_args(parser, args)
    project = ROOT / "esp_translation" / args.dir
    return fomod_io.dispatch(project, args, build, args.dir)


if __name__ == "__main__":
    sys.exit(main())
