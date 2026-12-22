#!/usr/bin/env python3
"""Build the Provenance - A Race Overhaul zh_CN ESP translation FOMOD.

The original FOMOD layout and dependency flags are mirrored, but every folder
contains only the translated ESP payload. Install the original mod first, then
this translation package on top.

Run ``uv run build_provenance_fomod.py --build``. The builder:
  1. Extracts the upstream archive into a temporary directory.
  2. Writes the translations from ``translations.dsd.json`` directly into the
     extracted ESPs with bethkit (``esp_io.write_translated_plugin``) and
     verifies the readback counts and plugin headers.
  3. Copies the translated ESPs and Apprentice trait text into the FOMOD output
     tree, writes fomod XML, and creates the final 7z archive.

Also supports ``--check`` / ``--changed`` / ``--sync --yes`` / ``--accept-source``
for the DSD translation store.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from config import fomod_archive_path, setup_cli_logging
from esp_io import (
    DSD_FILENAME,
    check_import_result,
    dsd_accept_command,
    dsd_changed_command,
    dsd_check_command,
    dsd_plugin,
    dsd_report,
    dsd_sync_command,
    extract_archive_entries,
    extract_dsd_entries,
    find_seven_zip,
    load_dsd,
    load_json,
    pack_7z,
    publish_dir,
    write_translated_plugin,
)

log = logging.getLogger(__name__)
HERE = Path(__file__).resolve().parent
PROJECT = HERE / "other_translation" / "provenance"
MANIFEST = PROJECT / "manifest.json"
DSD = PROJECT / DSD_FILENAME
APP_TRAITS = PROJECT / "app_traits.zh.json"


def attr(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def write_app_traits(extracted: Path, root: Path, app_traits: dict) -> None:
    mapping = app_traits.get("values", {})
    used: set[str] = set()
    for variant in ("apprentice-simons-cut", "apprentice-standard"):
        src = extracted / "patches" / variant / "SKSE" / "Plugins" / "app_traits.json"
        if not src.exists():
            raise SystemExit(f"解压目录缺少 {src}")
        items = json.loads(src.read_text(encoding="utf-8-sig"))
        for item in items:
            key = item["UniqueKey"]
            translated = mapping.get(key)
            if translated is None:
                raise SystemExit(f"app_traits.zh.json 缺少 {key}")
            item["Name"] = translated["Name"]
            item["Description"] = translated["Description"]
            used.add(key)
        dst = root / "patches" / variant / "SKSE" / "Plugins" / "app_traits.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(
            json.dumps(items, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    unused = sorted(set(mapping) - used)
    if unused:
        raise SystemExit(f"app_traits.zh.json 存在未使用的键：{unused}")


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


def apprentice_dependency(simons_cut: bool) -> str:
    lines = [
        "\t\t\t\t\t\t\t<typeDescriptor>",
        "\t\t\t\t\t\t\t\t<dependencyType>",
        '\t\t\t\t\t\t\t\t\t<defaultType name="Optional"/>',
        "\t\t\t\t\t\t\t\t\t<patterns>",
        "\t\t\t\t\t\t\t\t\t\t<pattern>",
        '\t\t\t\t\t\t\t\t\t\t\t<dependencies operator="And">',
        '\t\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="Apprentice.esp" state="Active"/>',
    ]
    if simons_cut:
        lines.append('\t\t\t\t\t\t\t\t\t\t\t\t<dependencies operator="Or">')
        for name in ("BladeAndBlunt.esp", "Pilgrim.esp", "Gourmet.esp"):
            lines.append(
                f'\t\t\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="{name}" state="Active"/>'
            )
        lines.append("\t\t\t\t\t\t\t\t\t\t\t\t</dependencies>")
    else:
        for name in ("BladeAndBlunt.esp", "Pilgrim.esp", "Gourmet.esp"):
            lines.append(
                f'\t\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="{name}" state="Missing"/>'
            )
    lines.extend(
        [
            "\t\t\t\t\t\t\t\t\t\t\t</dependencies>",
            '\t\t\t\t\t\t\t\t\t\t\t<type name="Recommended"/>',
            "\t\t\t\t\t\t\t\t\t\t</pattern>",
            "\t\t\t\t\t\t\t\t\t</patterns>",
            "\t\t\t\t\t\t\t\t</dependencyType>",
            "\t\t\t\t\t\t\t</typeDescriptor>",
        ]
    )
    return "\n".join(lines)


def render_plugin(
    name: str,
    description: str,
    folders: list[tuple[str, int]],
    descriptor: str,
    flags: dict[str, str] | None = None,
) -> str:
    lines = [
        f'\t\t\t\t\t\t<plugin name="{attr(name)}">',
        f"\t\t\t\t\t\t\t<description>{escape(description)}</description>",
    ]
    if folders:
        lines.append("\t\t\t\t\t\t\t<files>")
        for source, priority in folders:
            source = source.replace("/", "\\")
            lines.append(
                f'\t\t\t\t\t\t\t\t<folder source="{attr(source)}" destination="" priority="{priority}"/>'
            )
        lines.append("\t\t\t\t\t\t\t</files>")
    if flags:
        lines.append("\t\t\t\t\t\t\t<conditionFlags>")
        for flag, value in flags.items():
            lines.append(
                f'\t\t\t\t\t\t\t\t<flag name="{attr(flag)}">{escape(value)}</flag>'
            )
        lines.append("\t\t\t\t\t\t\t</conditionFlags>")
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
        "核心插件（Provenance.esp）",
        "汉化版核心插件（Provenance.esp）。请先安装原版 Provenance - A Race Overhaul，再用本汉化覆盖对应 ESP。",
        [("main", 0)],
        type_required("Required"),
    )

    group_patches = [
        render_plugin(
            "Paths of Empyrean 补丁",
            "可选 ESL 补丁（Provenance - Paths of Empyrean.esp）汉化。需要 PathsOfEmpyrean.esp 及其主文件（包括 LostGrimoire.esp）。",
            [("patches/poe", 1)],
            type_dependency(
                "Optional",
                [("And", [("file", "PathsOfEmpyrean.esp")], "Recommended")],
            ),
        ),
        render_plugin(
            "Adamant & Mysticism 补丁",
            "可选 ESL 补丁（Provenance - Adamant.esp）汉化。需要 Adamant.esp 与 MysticismMagic.esp；同时选择 Apprentice 补丁时会自动安装合并补丁。",
            [("patches/adamant", 1)],
            type_dependency(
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
        render_plugin(
            "Hand to Hand 补丁",
            "可选 ESL 补丁（Provenance - Hand to Hand.esp）汉化。需要 HandtoHand.esp、Adamant.esp，以及上面的 Adamant & Mysticism 补丁；会按 Apprentice 选择自动安装对应种族补丁。",
            [("patches/handtohand", 2)],
            type_dependency(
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
        render_plugin(
            "None（不安装）",
            "不安装 Apprentice - A Class Overhaul 整合补丁的 ESP 与特性文本汉化。",
            [],
            type_dependency(
                "Recommended",
                [("And", [("file", "Apprentice.esp")], "Optional")],
            ),
            {"opt_apprentice": "Off"},
        ),
        render_plugin(
            "Apprentice 补丁（Simon's Cut）",
            "Apprentice - A Class Overhaul 整合汉化（Provenance - Apprentice.esp + Simon's Cut 版 app_traits.json，32 项特性）。若安装 Apprentice 时启用了 Simon's Cut（Simonrim 套件），请选此项。",
            [("patches/apprentice", 3), ("patches/apprentice-simons-cut", 4)],
            apprentice_dependency(True),
            {"opt_apprentice": "On"},
        ),
        render_plugin(
            "Apprentice 补丁（Standard）",
            "Apprentice - A Class Overhaul 整合汉化（Provenance - Apprentice.esp + Standard 版 app_traits.json，27 项特性）。若安装 Apprentice 时未勾选 Simon's Cut，请选此项。",
            [("patches/apprentice", 3), ("patches/apprentice-standard", 4)],
            apprentice_dependency(False),
            {"opt_apprentice": "On"},
        ),
    ]

    group_simonrim = [
        render_plugin(
            "Scion 补丁",
            "可选 ESL 补丁（Provenance - Scion.esp）汉化。需要 Scion.esp。",
            [("patches/scion", 1)],
            type_dependency(
                "Optional", [("And", [("file", "Scion.esp")], "Recommended")]
            ),
        ),
        render_plugin(
            "Stormcrown 补丁",
            "可选 ESL 补丁（Provenance - Stormcrown.esp）汉化（无文本改动，保持原样）。需要 Stormcrown.esp。",
            [("patches/stormcrown", 1)],
            type_dependency(
                "Optional", [("And", [("file", "Stormcrown.esp")], "Recommended")]
            ),
        ),
        render_plugin(
            "Gourmet 补丁",
            "可选 ESL 补丁（Provenance - Gourmet.esp）汉化（无文本改动，保持原样）。需要 Gourmet.esp。",
            [("patches/gourmet", 1)],
            type_dependency(
                "Optional", [("And", [("file", "Gourmet.esp")], "Recommended")]
            ),
        ),
    ]

    group_misc = [
        render_plugin(
            "Disable Racial Load Screens",
            "可选 ESL 补丁（Provenance - Disable Racial Load Screens.esp）汉化。需要 Provenance.esp；启用 LoadScreenCompendium.esp 时会自动推荐。",
            [("patches/disableracialloadscreens", 1)],
            type_dependency(
                "Optional",
                [("And", [("file", "LoadScreenCompendium.esp")], "Recommended")],
            ),
        ),
        render_plugin(
            "Racial Body Morphs 补丁",
            "可选 ESL 补丁（Provenance - Racial Body Morphs.esp）汉化。需要 Racial Body Morphs.esp；会按 Apprentice / Hand to Hand 选择自动安装合并补丁。",
            [("patches/racialbodymorphs", 1)],
            type_dependency(
                "Optional",
                [("And", [("file", "Racial Body Morphs.esp")], "Recommended")],
            ),
            {"opt_rbm": "On"},
        ),
    ]

    conditional_patterns = []
    conditional_patterns.append(
        (
            "And",
            [("On", "opt_adamant"), ("On", "opt_apprentice")],
            [("patches/adamant-apprentice", 5)],
        )
    )
    conditional_patterns.append(
        (
            "And",
            [("On", "opt_h2h"), ("Off", "opt_apprentice")],
            [("patches/handtohand-races", 5)],
        )
    )
    conditional_patterns.append(
        (
            "And",
            [("On", "opt_h2h"), ("On", "opt_apprentice")],
            [("patches/handtohand-apprentice", 5)],
        )
    )
    conditional_patterns.append(
        (
            "And",
            [("On", "opt_rbm"), ("On", "opt_apprentice")],
            [("patches/racialbodymorphs-apprentice", 5)],
        )
    )
    conditional_patterns.append(
        (
            "And",
            [("On", "opt_rbm"), ("On", "opt_h2h"), ("Off", "opt_apprentice")],
            [("patches/racialbodymorphs-handtohand", 5)],
        )
    )

    cond_lines = []
    for operator, flags, folders in conditional_patterns:
        cond_lines.append("\t\t\t<pattern>")
        cond_lines.append(f'\t\t\t\t<dependencies operator="{attr(operator)}">')
        for value, flag in flags:
            cond_lines.append(
                f'\t\t\t\t\t<flagDependency flag="{attr(flag)}" value="{attr(value)}"/>'
            )
        cond_lines.append("\t\t\t\t</dependencies>")
        cond_lines.append("\t\t\t\t<files>")
        for source, priority in folders:
            source = source.replace("/", "\\")
            cond_lines.append(
                f'\t\t\t\t\t<folder source="{attr(source)}" destination="" priority="{priority}"/>'
            )
        cond_lines.append("\t\t\t\t</files>")
        cond_lines.append("\t\t\t</pattern>")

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
        + render_group("技能与专长大修补丁", "SelectAny", group_patches)
        + "\n"
        + render_group(
            "Apprentice - A Class Overhaul", "SelectExactlyOne", group_apprentice
        )
        + "\n"
        + render_group("SimonRim 套件补丁", "SelectAny", group_simonrim)
        + "\n"
        + render_group("杂项", "SelectAny", group_misc)
        + "\n\t\t\t</optionalFileGroups>\n"
        "\t\t</installStep>\n"
        "\t</installSteps>\n"
        "\t<conditionalFileInstalls>\n"
        "\t\t<patterns>\n" + "\n".join(cond_lines) + "\n\t\t</patterns>\n"
        "\t</conditionalFileInstalls>\n"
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
        "\t<Website>https://github.com/Akryllic/Provenance</Website>\n"
        "\t<Description>Provenance - A Race Overhaul 简体中文 ESP 与 Apprentice 特性文本汉化。请先安装原版模组，再用本汉化覆盖对应文件。</Description>\n"
        "</fomod>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")


def cmd_build(manifest: dict) -> int:
    entries = load_dsd(DSD)
    app_traits = load_json(APP_TRAITS)

    seven = find_seven_zip()
    extracted = Path(tempfile.mkdtemp(prefix="provenance_src_"))
    work_dir = Path(tempfile.mkdtemp(prefix="provenance_out_"))
    out_dir = work_dir / "out"
    out_dir.mkdir()
    stage = work_dir / "stage"
    stage.mkdir()
    try:
        subprocess.run(
            [
                seven,
                "x",
                str(manifest["archive"]),
                f"-o{extracted}",
                "-y",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        sources = {
            plugin: extracted / folder / plugin
            for plugin, folder in manifest["plugins"].items()
        }
        live = extract_dsd_entries(sources)
        report = dsd_report(live, entries)
        if report["missing"] or report["changed"] or report["untranslated"]:
            log.error(
                "译文库未就绪（缺条目 %d，原文变更 %d，空译文 %d）",
                len(report["missing"]),
                len(report["changed"]),
                len(report["untranslated"]),
            )
            return 1

        seen = matched = mismatch = 0
        expected = 0
        for plugin, folder in manifest["plugins"].items():
            src_orig = sources[plugin]
            plugin_expected = sum(1 for entry in live if dsd_plugin(entry) == plugin)
            expected += plugin_expected
            result = write_translated_plugin(plugin, src_orig, out_dir, entries)
            check_import_result(result, plugin_expected)
            seen += result["seen"]
            matched += result["matched"]
            mismatch += result["mismatch"]
            dst = stage / folder / plugin
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out_dir / plugin, dst)

        log.info(
            "bethkit: seen=%d matched=%d mismatch=%d expected=%d",
            seen,
            matched,
            mismatch,
            expected,
        )

        write_app_traits(extracted, stage, app_traits)
        write_info(stage, manifest)
        write_module_config(stage, manifest)

        archive = fomod_archive_path(manifest["output_fomod"])
        if archive is None:
            raise SystemExit(
                "mods.toml 没配 [upstream] archive_root，无法确定发布包落点"
            )
        archive = Path(archive)
        pack_7z(seven, stage, archive)
        root = Path(manifest["output_fomod"])
        publish_dir(stage, root)
        log.info("FOMOD 已生成: %s", root)
        log.info("压缩包已生成: %s", archive)
        return 0
    finally:
        shutil.rmtree(extracted, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="只读检查译文库")
    actions.add_argument("--changed", action="store_true", help="列出原文变更（只读）")
    actions.add_argument("--sync", action="store_true", help="新条目补空译文")
    actions.add_argument("--accept-source", action="store_true", help="接受原文变更")
    actions.add_argument("--build", action="store_true", help="生成汉化 FOMOD 与 7z")
    parser.add_argument("--yes", action="store_true", help="配合 --sync 非交互写入")
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")
    args = parser.parse_args()
    if args.yes and not args.sync:
        parser.error("--yes 只能与 --sync 一起使用")
    if not any((args.check, args.changed, args.sync, args.accept_source, args.build)):
        args.check = True
    setup_cli_logging(verbose=args.verbose)
    manifest = load_json(MANIFEST)
    if args.build:
        return cmd_build(manifest)
    live = extract_archive_entries(Path(manifest["archive"]), manifest["plugins"])
    if args.changed:
        return dsd_changed_command(live, DSD, log, "provenance")
    if args.sync:
        return dsd_sync_command(live, DSD, log, assume_yes=args.yes, label="provenance")
    if args.accept_source:
        return dsd_accept_command(live, DSD, log, "provenance")
    return dsd_check_command(live, DSD, log, "provenance")


if __name__ == "__main__":
    sys.exit(main())
