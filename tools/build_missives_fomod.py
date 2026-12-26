#!/usr/bin/env python3
"""Build the Missives zh_CN ESP translation FOMOD.

汉化 ESP 与 Settings Loader MCM 文本覆盖原版。只声明本模组的组件布局、静态树
镜像与文案；解包、DSD 校验/回写、暂存、打包与命令解析都由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "esp_translation" / "missives"
INTERFACE_DIR = PROJECT / "interface"
MOD_TITLE = "Missives"
MOD_URL = "https://www.nexusmods.com/skyrimspecialedition/mods/17576"


def write_module_config(root: Path, manifest: dict) -> None:
    plugins = [
        fomod_io.render_plugin(
            f"核心插件（{plugin}）与 MCM 文本",
            f"汉化版核心插件与 MCM 文本。请先安装原版 {MOD_TITLE}，再用本汉化覆盖对应文件。",
            [(folder, 0)],
            fomod_io.type_required("Required"),
        )
        for plugin, folder in manifest["translated"].items()
    ]
    fomod_io.write_config(
        root,
        manifest["module_name"],
        "安装汉化文件",
        [fomod_io.render_group("核心文件", "SelectAll", plugins)],
    )


def write_info(root: Path, manifest: dict) -> None:
    fomod_io.write_info(
        root,
        manifest["display_name"],
        manifest["version"],
        website=MOD_URL,
        description=f"{MOD_TITLE} 简体中文 ESP 与 Settings Loader MCM 文本汉化。请先安装原版模组，再用本汉化覆盖对应文件。",
    )


def mirror_static_tree(folder: str, stage: Path) -> None:
    """把模块里镜像游戏树（``interface/`` 等）的静态文件拷进 ``stage/<folder>``。

    ``interface/translations`` 下游戏按 sLanguage 挑文件，英文名、中文名各要一份，
    内容都是中文：每个 ``*_english.txt`` 额外落一份同名 ``*_chinese.txt``（反之亦然）。
    """
    if not INTERFACE_DIR.is_dir():
        return
    dest_root = stage / folder
    for src in INTERFACE_DIR.rglob("*"):
        if not src.is_file():
            continue
        dest = dest_root / src.relative_to(PROJECT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    translations = dest_root / "interface" / "translations"
    if not translations.is_dir():
        return
    for text in translations.iterdir():
        for suffix, other_suffix in (
            ("_english.txt", "_chinese.txt"),
            ("_chinese.txt", "_english.txt"),
        ):
            if text.name.endswith(suffix):
                pair = text.with_name(text.name[: -len(suffix)] + other_suffix)
                if not pair.exists():
                    shutil.copy2(text, pair)
                break


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    return fomod_io.build_esp_fomod(
        manifest,
        dsd_path,
        manifest["translated"],
        write_xml,
        label="missives",
        mirror=mirror_static_tree,
    )


def main() -> int:
    return fomod_io.run_cli(PROJECT, build, label="missives")


if __name__ == "__main__":
    sys.exit(main())
