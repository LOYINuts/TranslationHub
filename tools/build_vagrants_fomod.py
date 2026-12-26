#!/usr/bin/env python3
"""Build the Vagrants - A Bandit Overhaul zh_CN ESP translation FOMOD.

镜像原版 FOMOD 布局与依赖标记，每个文件夹只放汉化后的 ESP。只声明本模组的
组件布局与文案；解包、DSD 校验/回写、暂存、打包与命令解析都由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "esp_translation" / "vagrants"


def write_module_config(root: Path, manifest: dict) -> None:
    main = fomod_io.render_plugin(
        "核心插件（Vagrants - Bandit Overhaul.esp）",
        "汉化版核心插件。请先安装原版 Vagrants - A Bandit Overhaul，再用本汉化覆盖对应 ESP。",
        [("main", 0)],
        fomod_io.type_required("Required"),
    )

    group_patches = [
        fomod_io.render_plugin(
            "None（不安装）",
            "不安装技能/法术大修补丁的 ESP 汉化。",
            None,
            fomod_io.type_required("Optional"),
        ),
        fomod_io.render_plugin(
            "Mysticism Standalone",
            "Mysticism 补丁汉化（Vagrants - Mysticism Patch.esp）。需要 MysticismMagic.esp；安装 Hand to Hand 时请改用 Simonrim 补丁。",
            [("patches/mysticism", 0)],
            fomod_io.type_dependency(
                "Optional",
                [
                    ("And", [("file", "HandtoHand.esp")], "NotUsable"),
                    ("And", [("file", "MysticismMagic.esp")], "Recommended"),
                ],
            ),
        ),
        fomod_io.render_plugin(
            "Simonrim",
            "Simonrim 整合补丁汉化（Vagrants - Simonrim.esp）。需要 Hand to Hand 与 Mysticism。",
            [("patches/simonrim", 0)],
            fomod_io.type_dependency(
                "Optional",
                [
                    (
                        "And",
                        [("file", "MysticismMagic.esp"), ("file", "HandtoHand.esp")],
                        "Recommended",
                    )
                ],
            ),
        ),
        fomod_io.render_plugin(
            "Paths of Empyrean - Lost Grimoire",
            "Paths of Empyrean - Lost Grimoire 整合补丁汉化（Vagrants - PoE - Lost Grimoire Patch.esp）。需要 LostGrimoire.esp 与 PathsOfEmpyrean.esp。",
            [("patches/poe", 0)],
            fomod_io.type_dependency(
                "Optional",
                [
                    (
                        "And",
                        [("file", "LostGrimoire.esp"), ("file", "PathsOfEmpyrean.esp")],
                        "Recommended",
                    )
                ],
            ),
        ),
    ]

    group_others = [
        fomod_io.render_plugin(
            "Beyond Skyrim Bruma",
            "Bruma 补丁汉化（Vagrants - Bruma Patch.esp）。需要 BSHeartland.esm。",
            [("patches/bruma", 0)],
            fomod_io.type_dependency(
                "Optional", [("And", [("file", "BSHeartland.esm")], "Recommended")]
            ),
        ),
        fomod_io.render_plugin(
            "Embershard",
            "Embershard 补丁汉化（Vagrants - Embershard Patch.esp）。需要 Embershard.esp。",
            [("patches/embershard", 0)],
            fomod_io.type_dependency(
                "Optional", [("And", [("file", "Embershard.esp")], "Recommended")]
            ),
        ),
        fomod_io.render_plugin(
            "Skyrim Cut Content Restoration",
            "Skyrim Cut Content Restoration 补丁汉化（Vagrants - Skyrim Cut Content Restoration Patch.esp）。需要 CutContentRestoration.esp。",
            [("patches/skyrimcutcontentrestoration", 0)],
            fomod_io.type_dependency(
                "Optional",
                [("And", [("file", "CutContentRestoration.esp")], "Recommended")],
            ),
        ),
        fomod_io.render_plugin(
            "Valtheim",
            "Valtheim 补丁汉化（Vagrants - Valtheim Patch.esp）。需要 Valtheim.esp。",
            [("patches/valtheim", 0)],
            fomod_io.type_dependency(
                "Optional", [("And", [("file", "Valtheim.esp")], "Recommended")]
            ),
        ),
    ]

    fomod_io.write_config(
        root,
        manifest["module_name"],
        "安装汉化 ESP",
        [
            fomod_io.render_group("核心文件", "SelectAll", [main]),
            fomod_io.render_group(
                "技能与法术大修补丁", "SelectExactlyOne", group_patches
            ),
            fomod_io.render_group("其他补丁", "SelectAny", group_others),
        ],
    )


def write_info(root: Path, manifest: dict) -> None:
    fomod_io.write_info(
        root,
        manifest["display_name"],
        manifest["version"],
        website="https://www.nexusmods.com/skyrimspecialedition/mods/188917",
        description="Vagrants - A Bandit Overhaul 简体中文 ESP 汉化。请先安装原版模组，再用本汉化覆盖对应文件；仅包含有文本改动的插件。",
    )


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    return fomod_io.build_esp_fomod(
        manifest, dsd_path, manifest["translated"], write_xml, label="vagrants"
    )


def main() -> int:
    return fomod_io.run_cli(PROJECT, build, label="vagrants")


if __name__ == "__main__":
    sys.exit(main())
