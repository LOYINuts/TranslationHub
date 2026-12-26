#!/usr/bin/env python3
"""Build the Missives - Worldspace Additions zh_CN ESP translation FOMOD.

可选安装各世界空间补丁的汉化 ESP。只声明本模组的组件布局与文案；解包、DSD
校验/回写、暂存、打包与命令解析都由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import sys
from pathlib import Path
from xml.sax.saxutils import escape

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "esp_translation" / "missives-worldspace"

# (display name, output folder, plugin file, worldspace master it needs)
MISSIVE_PLUGINS = [
    (
        "Missives - Solstheim Patch",
        "Missives - Solstheim Patch",
        "Missives - Solstheim.esp",
        "Dragonborn.esm",
    ),
    (
        "Missives - Bruma Patch",
        "Missives - Bruma Patch",
        "Missives - Heartland.esp",
        "BSHeartland.esm",
    ),
    (
        "Missives - Falskaar Patch",
        "Missives - Falskaar Patch",
        "Missives - Falskaar Patch.esp",
        "Falskaar.esm",
    ),
    (
        "Missives - Wyrmstooth Patch",
        "Missives - Wyrmstooth Patch",
        "Missives - Wyrmstooth.esp",
        "Wyrmstooth.esp",
    ),
    (
        "Missives - Beyond Reach",
        "Missives - Beyond Reach",
        "Missives - Beyond Reach.esp",
        "arnima.esm",
    ),
    (
        "Missives - Midwood Isle Patch",
        "Missives - Midwood Isle Patch",
        "Missives - Midwood Isle.esp",
        "Midwood Isle.esp",
    ),
    (
        "Missives - Northpoint Patch",
        "Missives - Northpoint Patch",
        "Missives - Northpoint Patch.esp",
        "Northpoint.esp",
    ),
    (
        "Missives - Gray Cowl Patch",
        "Missives - Gray Cowl Patch",
        "Missives - Gray Cowl Patch.esp",
        "Gray Fox Cowl.esm",
    ),
]


def write_module_config(root: Path, manifest: dict) -> None:
    plugins = [
        fomod_io.render_plugin(
            display,
            f"包含对应世界空间委托任务的汉化 ESP（{esp}）。需要 {dep}。",
            [(folder, 0)],
            fomod_io.type_dependency(
                "Optional", [("And", [("file", dep)], "Recommended")]
            ),
        )
        for display, folder, esp, dep in MISSIVE_PLUGINS
    ]
    fomod_io.write_config(
        root,
        manifest["module_name"],
        "Custom",
        [
            fomod_io.render_group(
                "Missives - Worldspace Additions 汉化", "SelectAny", plugins
            )
        ],
        schema=fomod_io.LEGACY_SCHEMA,
    )


def write_info(root: Path, manifest: dict) -> None:
    info = (
        "<fomod>\n"
        f"\t<Name>{escape(manifest['display_name'])}</Name>\n"
        "\t<Author>LOYINuts</Author>\n"
        f"\t<Version>{escape(manifest['version'])}</Version>\n"
        "\t<Description>Missives - Worldspace Additions 汉化</Description>\n"
        "\t<Groups>\n"
        "\t\t<element>https://www.nexusmods.com/games/skyrimspecialedition/mods/183305/</element>\n"
        "\t</Groups>\n"
        "</fomod>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def build(manifest: dict, dsd_path: Path) -> int:
    return fomod_io.build_esp_fomod(
        manifest,
        dsd_path,
        manifest["translated"],
        write_xml,
        label="missives-worldspace",
    )


def main() -> int:
    return fomod_io.run_cli(PROJECT, build, label="missives-worldspace")


if __name__ == "__main__":
    sys.exit(main())
