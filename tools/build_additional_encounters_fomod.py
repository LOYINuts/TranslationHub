#!/usr/bin/env python3
"""Build the Additional Encounters zh_CN ESP translation FOMOD.

单核心插件 Additional Encounters.esp。解包、DSD 校验/回写、暂存、打包与
命令解析都由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "esp_translation" / "additional-encounters"


def write_module_config(root: Path, manifest: dict) -> None:
    core = fomod_io.render_plugin(
        "Additional Encounters（核心插件）",
        "汉化版核心插件（Additional Encounters.esp）。请先安装原版 Additional Encounters，再用本汉化覆盖对应 ESP。",
        [("core", 0)],
        fomod_io.type_required("Required"),
    )
    fomod_io.write_config(
        root,
        manifest["module_name"],
        "安装汉化 ESP",
        [fomod_io.render_group("核心文件", "SelectAll", [core])],
    )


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
    layout = {plugin: "core" for plugin in manifest["plugins"]}
    return fomod_io.build_esp_fomod(
        manifest, dsd_path, layout, write_xml, label="additional-encounters"
    )


def main() -> int:
    return fomod_io.run_cli(PROJECT, build, label="additional-encounters")


if __name__ == "__main__":
    sys.exit(main())
