#!/usr/bin/env python3
"""Build the Provenance - A Race Overhaul zh_CN ESP translation FOMOD.

镜像原版 FOMOD 的布局、依赖标记与条件安装，每个文件夹只放汉化后的 ESP。
Apprentice 的 ``app_traits.json``（特性名/描述）保持原版，仅翻译 ESP。
只声明本模组的组件布局与文案；其余流水线由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "esp_translation" / "provenance"


def _conditional_patterns() -> list[str]:
    patterns = [
        (
            "And",
            [("On", "opt_adamant"), ("On", "opt_apprentice")],
            [("patches/adamant-apprentice", 5)],
        ),
        (
            "And",
            [("On", "opt_h2h"), ("Off", "opt_apprentice")],
            [("patches/handtohand-races", 5)],
        ),
        (
            "And",
            [("On", "opt_h2h"), ("On", "opt_apprentice")],
            [("patches/handtohand-apprentice", 5)],
        ),
        (
            "And",
            [("On", "opt_rbm"), ("On", "opt_apprentice")],
            [("patches/racialbodymorphs-apprentice", 5)],
        ),
        (
            "And",
            [("On", "opt_rbm"), ("On", "opt_h2h"), ("Off", "opt_apprentice")],
            [("patches/racialbodymorphs-handtohand", 5)],
        ),
    ]
    lines: list[str] = []
    for operator, flags, folders in patterns:
        lines.append("\t\t\t<pattern>")
        lines.append(f'\t\t\t\t<dependencies operator="{fomod_io.attr(operator)}">')
        for value, flag in flags:
            lines.append(
                f'\t\t\t\t\t<flagDependency flag="{fomod_io.attr(flag)}" value="{fomod_io.attr(value)}"/>'
            )
        lines.append("\t\t\t\t</dependencies>")
        lines.append("\t\t\t\t<files>")
        for source, priority in folders:
            source = source.replace("/", "\\")
            lines.append(
                f'\t\t\t\t\t<folder source="{fomod_io.attr(source)}" destination="" priority="{priority}"/>'
            )
        lines.append("\t\t\t\t</files>")
        lines.append("\t\t\t</pattern>")
    return lines


def write_module_config(root: Path, manifest: dict) -> None:
    main = fomod_io.render_plugin(
        "核心插件（Provenance.esp）",
        "汉化版核心插件（Provenance.esp）。请先安装原版 Provenance - A Race Overhaul，再用本汉化覆盖对应 ESP。",
        [("main", 0)],
        fomod_io.type_required("Required"),
    )

    group_patches = [
        fomod_io.render_plugin(
            "Paths of Empyrean 补丁",
            "可选 ESL 补丁（Provenance - Paths of Empyrean.esp）汉化。需要 PathsOfEmpyrean.esp 及其主文件（包括 LostGrimoire.esp）。",
            [("patches/poe", 1)],
            fomod_io.type_dependency(
                "Optional",
                [("And", [("file", "PathsOfEmpyrean.esp")], "Recommended")],
            ),
        ),
        fomod_io.render_plugin(
            "Adamant & Mysticism 补丁",
            "可选 ESL 补丁（Provenance - Adamant.esp）汉化。需要 Adamant.esp 与 MysticismMagic.esp；同时选择 Apprentice 补丁时会自动安装合并补丁。",
            [("patches/adamant", 1)],
            fomod_io.type_dependency(
                "Optional",
                [
                    (
                        "And",
                        [
                            ("file", "Adamant.esp"),
                            ("file", "MysticismMagic.esp"),
                            ("file_missing", "PathsOfEmpyrean.esp"),
                        ],
                        "Recommended",
                    )
                ],
            ),
            {"opt_adamant": "On"},
        ),
        fomod_io.render_plugin(
            "Hand to Hand 补丁",
            "可选 ESL 补丁（Provenance - Hand to Hand.esp）汉化。需要 HandtoHand.esp、Adamant.esp，以及上面的 Adamant & Mysticism 补丁；会按 Apprentice 选择自动安装对应种族补丁。",
            [("patches/handtohand", 2)],
            fomod_io.type_dependency(
                "Optional",
                [
                    (
                        "And",
                        [
                            ("file", "HandtoHand.esp"),
                            ("file", "Adamant.esp"),
                            ("file_missing", "PathsOfEmpyrean.esp"),
                        ],
                        "Recommended",
                    )
                ],
            ),
            {"opt_h2h": "On"},
        ),
    ]

    group_apprentice = [
        fomod_io.render_plugin(
            "None（不安装）",
            "不安装 Apprentice - A Class Overhaul 整合补丁的 ESP 汉化。",
            [],
            fomod_io.type_dependency(
                "Recommended",
                [("And", [("file", "Apprentice.esp")], "Optional")],
            ),
            {"opt_apprentice": "Off"},
        ),
        fomod_io.render_plugin(
            "Apprentice 补丁",
            "Apprentice - A Class Overhaul 整合汉化：安装汉化版 Provenance - Apprentice.esp。"
            "app_traits.json（特性名/描述）保持原版不汉化，因为它可能被 Apprentice 插件直接读取。"
            "需要 Apprentice.esp。",
            [("patches/apprentice", 3)],
            fomod_io.type_dependency(
                "Optional",
                [("And", [("file", "Apprentice.esp")], "Recommended")],
            ),
            {"opt_apprentice": "On"},
        ),
    ]

    group_simonrim = [
        fomod_io.render_plugin(
            "Scion 补丁",
            "可选 ESL 补丁（Provenance - Scion.esp）汉化。需要 Scion.esp。",
            [("patches/scion", 1)],
            fomod_io.type_dependency(
                "Optional", [("And", [("file", "Scion.esp")], "Recommended")]
            ),
        ),
        fomod_io.render_plugin(
            "Stormcrown 补丁",
            "可选 ESL 补丁（Provenance - Stormcrown.esp）汉化（无文本改动，保持原样）。需要 Stormcrown.esp。",
            [("patches/stormcrown", 1)],
            fomod_io.type_dependency(
                "Optional", [("And", [("file", "Stormcrown.esp")], "Recommended")]
            ),
        ),
        fomod_io.render_plugin(
            "Gourmet 补丁",
            "可选 ESL 补丁（Provenance - Gourmet.esp）汉化（无文本改动，保持原样）。需要 Gourmet.esp。",
            [("patches/gourmet", 1)],
            fomod_io.type_dependency(
                "Optional", [("And", [("file", "Gourmet.esp")], "Recommended")]
            ),
        ),
    ]

    group_misc = [
        fomod_io.render_plugin(
            "Disable Racial Load Screens",
            "可选 ESL 补丁（Provenance - Disable Racial Load Screens.esp）汉化。需要 Provenance.esp；启用 LoadScreenCompendium.esp 时会自动推荐。",
            [("patches/disableracialloadscreens", 1)],
            fomod_io.type_dependency(
                "Optional",
                [("And", [("file", "LoadScreenCompendium.esp")], "Recommended")],
            ),
        ),
        fomod_io.render_plugin(
            "Racial Body Morphs 补丁",
            "可选 ESL 补丁（Provenance - Racial Body Morphs.esp）汉化。需要 Racial Body Morphs.esp；会按 Apprentice / Hand to Hand 选择自动安装合并补丁。",
            [("patches/racialbodymorphs", 1)],
            fomod_io.type_dependency(
                "Optional",
                [("And", [("file", "Racial Body Morphs.esp")], "Recommended")],
            ),
            {"opt_rbm": "On"},
        ),
    ]

    fomod_io.write_config(
        root,
        manifest["module_name"],
        "安装汉化 ESP",
        [
            fomod_io.render_group("核心文件", "SelectAll", [main]),
            fomod_io.render_group("技能与专长大修补丁", "SelectAny", group_patches),
            fomod_io.render_group(
                "Apprentice - A Class Overhaul", "SelectExactlyOne", group_apprentice
            ),
            fomod_io.render_group("SimonRim 套件补丁", "SelectAny", group_simonrim),
            fomod_io.render_group("杂项", "SelectAny", group_misc),
        ],
        conditional=_conditional_patterns(),
    )


def write_info(root: Path, manifest: dict) -> None:
    fomod_io.write_info(
        root,
        manifest["display_name"],
        manifest["version"],
        website="https://github.com/Akryllic/Provenance",
        description="Provenance - A Race Overhaul 简体中文 ESP 汉化（Apprentice 特性文本 app_traits.json 保持原版）。请先安装原版模组，再用本汉化覆盖对应 ESP。",
    )


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    return fomod_io.build_esp_fomod(
        manifest, dsd_path, manifest["plugins"], write_xml, label="provenance"
    )


def main() -> int:
    return fomod_io.run_cli(PROJECT, build, label="provenance")


if __name__ == "__main__":
    sys.exit(main())
