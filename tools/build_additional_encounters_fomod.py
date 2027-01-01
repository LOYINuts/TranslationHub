#!/usr/bin/env python3
"""Build the Additional Encounters zh_CN ESP translation FOMOD.

核心插件 Additional Encounters.esp，外加 CC Fishing Add-on 补丁与物品描述
（Descriptions，Additional Encounters_DESC.ini）两个可选组件的汉化。解包、
DSD 校验/回写、暂存、打包与命令解析都由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "esp_translation" / "additional-encounters"
FILES = PROJECT / "files"


def write_module_config(root: Path, manifest: dict) -> None:
    core = fomod_io.render_plugin(
        "Additional Encounters（核心插件）",
        "汉化版核心插件（Additional Encounters.esp）。请先安装原版 Additional Encounters，再用本汉化覆盖对应 ESP。",
        [("core", 0)],
        fomod_io.type_required("Required"),
    )
    optional = []
    for item in manifest.get("optional", []):
        descriptor = (
            fomod_io.type_dependency(
                "Optional", [("And", [("file", item["dependency"])], "Recommended")]
            )
            if item.get("dependency")
            else fomod_io.type_required("Optional")
        )
        optional.append(
            fomod_io.render_plugin(
                item["name"], item["description"], [(item["folder"], 0)], descriptor
            )
        )
    descriptions = manifest.get("descriptions")
    if descriptions:
        optional.append(
            fomod_io.render_plugin(
                descriptions["name"],
                descriptions["description"],
                [(descriptions["folder"], 0)],
                fomod_io.type_required("Optional"),
            )
        )
    groups = [fomod_io.render_group("核心文件", "SelectAll", [core])]
    if optional:
        groups.append(fomod_io.render_group("可选组件", "SelectAny", optional))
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
    descriptions = manifest.get("descriptions")
    if descriptions:
        dst = stage / descriptions["folder"] / descriptions["file"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FILES / descriptions["file"], dst)
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    folder_of: dict[str, str] = {}
    for plugin in manifest.get("required", manifest["plugins"].keys()):
        folder_of[plugin] = "core"
    for item in manifest.get("optional", []):
        folder_of[item["plugin"]] = item["folder"]
    layout = {plugin: folder_of[plugin] for plugin in manifest["plugins"]}
    return fomod_io.build_esp_fomod(
        manifest, dsd_path, layout, write_xml, label="additional-encounters"
    )


def main() -> int:
    return fomod_io.run_cli(PROJECT, build, label="additional-encounters")


if __name__ == "__main__":
    sys.exit(main())
