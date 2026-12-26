#!/usr/bin/env python3
"""Build the Thaumaturgy - An Enchanting Overhaul zh_CN ESP translation FOMOD.

只声明本模组的组件布局与文案；解包、DSD 校验/回写、暂存、打包与命令解析
都由 ``fomod_io`` 完成。用法：``uv run tools/build_thaumaturgy_fomod.py --build``，
另支持 ``--check`` / ``--changed`` / ``--sync --yes`` / ``--accept-source``。
"""

from __future__ import annotations

import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "esp_translation" / "thaumaturgy"
MOD_TITLE = "Thaumaturgy - An Enchanting Overhaul"
MOD_URL = "https://www.nexusmods.com/skyrimspecialedition/mods/57138"


def write_module_config(root: Path, manifest: dict) -> None:
    plugins = [
        fomod_io.render_plugin(
            f"核心插件（{plugin}）",
            f"汉化版核心插件。请先安装原版 {MOD_TITLE}，再用本汉化覆盖对应 ESP。",
            [(folder, 0)],
            fomod_io.type_required("Required"),
        )
        for plugin, folder in manifest["translated"].items()
    ]
    fomod_io.write_config(
        root,
        manifest["module_name"],
        "安装汉化 ESP",
        [fomod_io.render_group("核心文件", "SelectAll", plugins)],
    )


def write_info(root: Path, manifest: dict) -> None:
    fomod_io.write_info(
        root,
        manifest["display_name"],
        manifest["version"],
        website=MOD_URL,
        description=f"{MOD_TITLE} 简体中文 ESP 汉化。请先安装原版模组，再用本汉化覆盖对应 ESP。",
    )


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    return fomod_io.build_esp_fomod(
        manifest, dsd_path, manifest["translated"], write_xml, label="thaumaturgy"
    )


def main() -> int:
    return fomod_io.run_cli(PROJECT, build, label="thaumaturgy")


if __name__ == "__main__":
    sys.exit(main())
