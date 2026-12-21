#!/usr/bin/env python3
"""Build the Vagrants - A Bandit Overhaul zh_CN ESP translation FOMOD.

The original FOMOD layout and dependency flags are mirrored, but every folder
contains only the translated ESP payload. Install the original mod first, then
this translation package on top.

Run ``uv run build_vagrants_fomod.py --build``. The builder:
  1. Extracts the upstream archive into a temporary directory.
  2. Writes the translations from ``translations.zh.json`` directly into the
     extracted ESPs with bethkit (``esp_io.write_translated_plugin``) and
     verifies the readback counts and plugin headers.
  3. Copies the translated ESPs into the FOMOD output tree, writes fomod XML,
     and creates the final 7z archive.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from config import fomod_archive_path
from esp_io import (
    check_import_result,
    find_seven_zip,
    load_json,
    resolve_translation,
    write_translated_plugin,
)

HERE = Path(__file__).resolve().parent
PROJECT = HERE / "other_translation" / "vagrants"
MANIFEST = PROJECT / "manifest.json"
UNITS = PROJECT / "units.json"
TRANSLATIONS = PROJECT / "translations.zh.json"


def attr(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def type_required(name: str) -> str:
    return (
        "\t\t\t\t\t\t\t<typeDescriptor>\n"
        f'\t\t\t\t\t\t\t\t<type name="{attr(name)}"/>\n'
        "\t\t\t\t\t\t\t</typeDescriptor>"
    )


def type_dependency(
    default: str, patterns: list[tuple[str, list[tuple[str, str]], str]]
) -> str:
    lines = [
        "\t\t\t\t\t\t\t<typeDescriptor>",
        "\t\t\t\t\t\t\t\t<dependencyType>",
        f'\t\t\t\t\t\t\t\t\t<defaultType name="{attr(default)}"/>',
        "\t\t\t\t\t\t\t\t\t<patterns>",
    ]
    for operator, deps, result in patterns:
        lines.append("\t\t\t\t\t\t\t\t\t\t<pattern>")
        lines.append(
            f'\t\t\t\t\t\t\t\t\t\t\t<dependencies operator="{attr(operator)}">'
        )
        for kind, value in deps:
            if kind == "file":
                lines.append(
                    f'\t\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="{attr(value)}" state="Active"/>'
                )
            elif kind == "file_missing":
                lines.append(
                    f'\t\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="{attr(value)}" state="Missing"/>'
                )
            else:
                lines.append(
                    f'\t\t\t\t\t\t\t\t\t\t\t\t<flagDependency flag="{attr(value)}" value="{attr(kind)}"/>'
                )
        lines.append("\t\t\t\t\t\t\t\t\t\t\t</dependencies>")
        lines.append(f'\t\t\t\t\t\t\t\t\t\t\t<type name="{attr(result)}"/>')
        lines.append("\t\t\t\t\t\t\t\t\t\t</pattern>")
    lines.extend(
        [
            "\t\t\t\t\t\t\t\t\t</patterns>",
            "\t\t\t\t\t\t\t\t</dependencyType>",
            "\t\t\t\t\t\t\t</typeDescriptor>",
        ]
    )
    return "\n".join(lines)


def render_plugin(
    name: str,
    description: str,
    folder: str | None,
    descriptor: str,
) -> str:
    lines = [
        f'\t\t\t\t\t\t<plugin name="{attr(name)}">',
        f"\t\t\t\t\t\t\t<description>{escape(description)}</description>",
    ]
    if folder:
        lines.append("\t\t\t\t\t\t\t<files>")
        lines.append(
            f'\t\t\t\t\t\t\t\t<folder source="{attr(folder.replace("/", chr(92)))}" destination="" priority="0"/>'
        )
        lines.append("\t\t\t\t\t\t\t</files>")
    lines.append(descriptor)
    lines.append("\t\t\t\t\t\t</plugin>")
    return "\n".join(lines)


def render_group(name: str, group_type: str, plugins: list[str]) -> str:
    return (
        f'\t\t\t\t<group name="{attr(name)}" type="{attr(group_type)}">\n'
        '\t\t\t\t\t<plugins order="Explicit">\n'
        + "\n".join(plugins)
        + "\n\t\t\t\t\t</plugins>\n"
        "\t\t\t\t</group>"
    )


def write_module_config(root: Path, manifest: dict) -> None:
    main = render_plugin(
        "核心插件（Vagrants - Bandit Overhaul.esp）",
        "汉化版核心插件。请先安装原版 Vagrants - A Bandit Overhaul，再用本汉化覆盖对应 ESP。",
        "main",
        type_required("Required"),
    )

    group_patches = [
        render_plugin(
            "None（不安装）",
            "不安装技能/法术大修补丁的 ESP 汉化。",
            None,
            type_required("Optional"),
        ),
        render_plugin(
            "Mysticism Standalone",
            "Mysticism 补丁汉化（Vagrants - Mysticism Patch.esp）。需要 MysticismMagic.esp；安装 Hand to Hand 时请改用 Simonrim 补丁。",
            "patches/mysticism",
            type_dependency(
                "Optional",
                [
                    ("And", [("file", "HandtoHand.esp")], "NotUsable"),
                    ("And", [("file", "MysticismMagic.esp")], "Recommended"),
                ],
            ),
        ),
        render_plugin(
            "Simonrim",
            "Simonrim 整合补丁汉化（Vagrants - Simonrim.esp）。需要 Hand to Hand 与 Mysticism。",
            "patches/simonrim",
            type_dependency(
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
        render_plugin(
            "Paths of Empyrean - Lost Grimoire",
            "Paths of Empyrean - Lost Grimoire 整合补丁汉化（Vagrants - PoE - Lost Grimoire Patch.esp）。需要 LostGrimoire.esp 与 PathsOfEmpyrean.esp。",
            "patches/poe",
            type_dependency(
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
        render_plugin(
            "Beyond Skyrim Bruma",
            "Bruma 补丁汉化（Vagrants - Bruma Patch.esp）。需要 BSHeartland.esm。",
            "patches/bruma",
            type_dependency(
                "Optional", [("And", [("file", "BSHeartland.esm")], "Recommended")]
            ),
        ),
        render_plugin(
            "Embershard",
            "Embershard 补丁汉化（Vagrants - Embershard Patch.esp）。需要 Embershard.esp。",
            "patches/embershard",
            type_dependency(
                "Optional", [("And", [("file", "Embershard.esp")], "Recommended")]
            ),
        ),
        render_plugin(
            "Skyrim Cut Content Restoration",
            "Skyrim Cut Content Restoration 补丁汉化（Vagrants - Skyrim Cut Content Restoration Patch.esp）。需要 CutContentRestoration.esp。",
            "patches/skyrimcutcontentrestoration",
            type_dependency(
                "Optional",
                [("And", [("file", "CutContentRestoration.esp")], "Recommended")],
            ),
        ),
        render_plugin(
            "Valtheim",
            "Valtheim 补丁汉化（Vagrants - Valtheim Patch.esp）。需要 Valtheim.esp。",
            "patches/valtheim",
            type_dependency(
                "Optional", [("And", [("file", "Valtheim.esp")], "Recommended")]
            ),
        ),
    ]

    config = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/Cutleast/FOMOD-Creation-Kit/master/res/schemas/ModConfig5.0.xsd">\n'
        f"\t<moduleName>{escape(manifest['module_name'])}</moduleName>\n"
        '\t<installSteps order="Explicit">\n'
        '\t\t<installStep name="安装汉化 ESP">\n'
        '\t\t\t<optionalFileGroups order="Explicit">\n'
        + render_group("核心文件", "SelectAll", [main])
        + "\n"
        + render_group("技能与法术大修补丁", "SelectExactlyOne", group_patches)
        + "\n"
        + render_group("其他补丁", "SelectAny", group_others)
        + "\n\t\t\t</optionalFileGroups>\n"
        "\t\t</installStep>\n"
        "\t</installSteps>\n"
        "</config>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "ModuleConfig.xml").write_text(config, encoding="utf-8")


def write_info(root: Path, manifest: dict) -> None:
    info = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<fomod xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/Cutleast/FOMOD-Creation-Kit/master/res/schemas/info.xsd">\n'
        f"\t<Name>{escape(manifest['display_name'])}</Name>\n"
        "\t<Author>LOYINuts</Author>\n"
        f"\t<Version>{escape(manifest['version'])}</Version>\n"
        "\t<Website>https://www.nexusmods.com/skyrimspecialedition/mods/188917</Website>\n"
        "\t<Description>Vagrants - A Bandit Overhaul 简体中文 ESP 汉化。请先安装原版模组，再用本汉化覆盖对应文件；仅包含有文本改动的插件。</Description>\n"
        "</fomod>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")


def cmd_build(manifest: dict) -> int:
    units = load_json(UNITS)["units"]
    translations = load_json(TRANSLATIONS)
    if len({u["key"] for u in units}) != len(units):
        raise SystemExit("units.json 存在重复键")
    missing = [u["key"] for u in units if resolve_translation(u, translations) is None]
    if missing:
        raise SystemExit(f"缺少 {len(missing)} 条译文，示例：{missing[:5]}")

    seven = find_seven_zip()
    extracted = Path(tempfile.mkdtemp(prefix="vagrants_src_"))
    work_dir = Path(tempfile.mkdtemp(prefix="vagrants_out_"))
    out_dir = work_dir / "out"
    out_dir.mkdir()
    try:
        subprocess.run(
            [seven, "x", str(manifest["archive"]), f"-o{extracted}", "-y"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        root = Path(manifest["output_fomod"])
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)

        seen = matched = mismatch = 0
        expected = 0
        for plugin, folder in manifest["translated"].items():
            src_orig = extracted / manifest["plugins"][plugin] / plugin
            plugin_expected = sum(1 for unit in units if unit["plugin"] == plugin)
            expected += plugin_expected
            result = write_translated_plugin(
                plugin, src_orig, out_dir, units, translations
            )
            check_import_result(result, plugin_expected)
            seen += result["seen"]
            matched += result["matched"]
            mismatch += result["mismatch"]
            dst = root / folder / plugin
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out_dir / plugin, dst)

        print(
            f"bethkit: seen={seen} matched={matched} "
            f"mismatch={mismatch} expected={expected}"
        )

        write_info(root, manifest)
        write_module_config(root, manifest)

        archive = fomod_archive_path(manifest["output_fomod"])
        if archive is None:
            raise SystemExit(
                "mods.toml 没配 [upstream] archive_root，无法确定发布包落点"
            )
        archive = Path(archive)
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.unlink(missing_ok=True)
        subprocess.run(
            [seven, "a", "-t7z", str(archive), "*"],
            cwd=root,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print(f"FOMOD 已生成: {root}")
        print(f"压缩包已生成: {archive}")
        return 0
    finally:
        shutil.rmtree(extracted, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--build", action="store_true", help="生成汉化 FOMOD 与 7z 压缩包"
    )
    args = parser.parse_args()
    manifest = load_json(MANIFEST)
    if args.build:
        return cmd_build(manifest)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
