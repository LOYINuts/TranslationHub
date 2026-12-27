#!/usr/bin/env python3
"""Build the Paths of Empyrean and official Patch Hub zh_CN ESP FOMODs.

用法：
    uv run tools/build_paths_of_empyrean_fomod.py <dir> [--check|--changed|
        --sync --yes|--accept-source|--build]

``<dir>`` 为 ``esp_translation/`` 下的 ``paths-of-empyrean`` 或
``paths-of-empyrean-patches``。脚本读取 manifest 中的 ``fomod_steps`` 生成
与原版一致的安装分组和文件依赖；解包、校验、写回和打包由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent


def layout_for(manifest: dict) -> dict[str, str]:
    return {
        plugin: f"plugins/{index:03d}"
        for index, plugin in enumerate(manifest["plugins"])
    }


def write_module_config(root: Path, manifest: dict) -> None:
    layout = layout_for(manifest)
    groups: list[str] = []
    for step in manifest["fomod_steps"]:
        for group in step["groups"]:
            plugins: list[str] = []
            for item in group["plugins"]:
                plugin = item["plugin"]
                stage = item.get("stage", layout[plugin])
                requires = item.get("requires", [])
                if requires:
                    descriptor = fomod_io.type_dependency(
                        "Optional",
                        [
                            (
                                "And",
                                [("file", filename) for filename in requires],
                                "Recommended",
                            )
                        ],
                    )
                elif group["type"] == "SelectAll":
                    descriptor = fomod_io.type_required("Required")
                else:
                    descriptor = fomod_io.type_required("Optional")
                prefix = item.get("description_note", "")
                description = f"{prefix}汉化版插件（{plugin}）。"
                if requires:
                    description += "需要已安装：" + "、".join(requires) + "。"
                plugins.append(
                    fomod_io.render_plugin(
                        item["name"],
                        description,
                        [(stage, 0)],
                        descriptor,
                    )
                )
            groups.append(fomod_io.render_group(group["name"], group["type"], plugins))
    fomod_io.write_config(
        root,
        manifest["module_name"],
        "安装汉化 ESP",
        groups,
    )


def write_info(root: Path, manifest: dict) -> None:
    fomod_io.write_info(
        root,
        manifest["display_name"],
        manifest["version"],
        website=(
            "https://www.nexusmods.com/skyrimspecialedition/mods/"
            f"{manifest['nexus_id']}"
        ),
        description=manifest["description"],
    )


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    return fomod_io.build_esp_fomod(
        manifest,
        dsd_path,
        layout_for(manifest),
        write_xml,
        label="paths-of-empyrean",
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
