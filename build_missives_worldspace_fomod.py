#!/usr/bin/env python3
"""Build the Missives - Worldspace Additions zh_CN ESP translation FOMOD.

The upstream FOMOD layout and per-patch dependency flags are mirrored, but every
folder contains only the translated ESP payload. Install the original mod first,
then this translation package on top.

Run ``uv run build_missives_worldspace_fomod.py --build``. The builder:
  1. Extracts the upstream archive into a temporary directory.
  2. Writes the translations from ``translations.dsd.json`` directly into the
     extracted ESPs with bethkit (``esp_io.write_translated_plugin``) and
     verifies the readback counts and plugin headers.
  3. Copies the translated ESPs into the FOMOD output tree, writes fomod XML,
     and creates the final 7z archive.

Also supports ``--check`` / ``--changed`` / ``--sync --yes`` / ``--accept-source``
for the DSD translation store.
"""

from __future__ import annotations

import argparse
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
PROJECT = HERE / "other_translation" / "missives-worldspace"
MANIFEST = PROJECT / "manifest.json"
DSD = PROJECT / DSD_FILENAME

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
    plugins = []
    for display, folder, esp, dep in MISSIVE_PLUGINS:
        plugins.append(
            render_plugin(
                display,
                f"包含对应世界空间委托任务的汉化 ESP（{esp}）。需要 {dep}。",
                folder,
                type_dependency("Optional", [("And", [("file", dep)], "Recommended")]),
            )
        )

    config = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="http://qconsulting.ca/fo3/ModConfig5.0.xsd">\n'
        f"\t<moduleName>{escape(manifest['module_name'])}</moduleName>\n"
        '\t<installSteps order="Explicit">\n'
        '\t\t<installStep name="Custom">\n'
        '\t\t\t<optionalFileGroups order="Explicit">\n'
        + render_group("Missives - Worldspace Additions 汉化", "SelectAny", plugins)
        + "\n\t\t\t</optionalFileGroups>\n"
        "\t\t</installStep>\n"
        "\t</installSteps>\n"
        "</config>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "ModuleConfig.xml").write_text(config, encoding="utf-8")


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


def cmd_build(manifest: dict) -> int:
    entries = load_dsd(DSD)
    seven = find_seven_zip()
    extracted = Path(tempfile.mkdtemp(prefix="missives_worldspace_src_"))
    work_dir = Path(tempfile.mkdtemp(prefix="missives_worldspace_out_"))
    out_dir = work_dir / "out"
    out_dir.mkdir()
    stage = work_dir / "stage"
    stage.mkdir()
    try:
        subprocess.run(
            [seven, "x", str(manifest["archive"]), f"-o{extracted}", "-y"],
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
        for plugin, folder in manifest["translated"].items():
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
        return dsd_changed_command(live, DSD, log, "missives-worldspace")
    if args.sync:
        return dsd_sync_command(
            live, DSD, log, assume_yes=args.yes, label="missives-worldspace"
        )
    if args.accept_source:
        return dsd_accept_command(live, DSD, log, "missives-worldspace")
    return dsd_check_command(live, DSD, log, "missives-worldspace")


if __name__ == "__main__":
    sys.exit(main())
