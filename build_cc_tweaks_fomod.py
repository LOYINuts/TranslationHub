#!/usr/bin/env python3
"""Build translated-ESP FOMODs for the CC "Tweaks and Enhancements" mods.

Usage:
    uv run build_cc_tweaks_fomod.py <dir> [--check|--changed|--sync --yes|--accept-source|--build]

``<dir>`` is a directory under ``other_translation/`` holding ``manifest.json``
and ``translations.dsd.json``. The manifest lists one or more upstream ``.7z``
archives (``archives``) plus the plugins found inside them (``plugins``), so a
base mod and its optional patches are packaged into a single FOMOD with the
patch ESPs as dependency-aware optional components.

Only the translated ESP payload is emitted; install the original mod first and
apply this package on top.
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


def attr(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def extract_archives(manifest: dict, seven: str) -> tuple[Path, dict[str, Path]]:
    """Extract every archive into its own folder; return temp root and plugin paths."""
    tmp = Path(tempfile.mkdtemp(prefix="cc_tweaks_src_"))
    group_dirs: dict[str, Path] = {}
    for key, archive in manifest["archives"].items():
        target = tmp / key
        target.mkdir()
        subprocess.run(
            [seven, "x", str(archive), f"-o{target}", "-y"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        group_dirs[key] = target
    sources = {
        plugin: group_dirs[info["archive"]] / info.get("folder", "") / plugin
        for plugin, info in manifest["plugins"].items()
    }
    return tmp, sources


def live_entries(manifest: dict) -> list[dict]:
    seven = find_seven_zip()
    tmp, sources = extract_archives(manifest, seven)
    try:
        return extract_dsd_entries(sources)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def type_required(name: str) -> str:
    return (
        "\t\t\t\t\t\t\t<typeDescriptor>\n"
        f'\t\t\t\t\t\t\t\t<type name="{attr(name)}"/>\n'
        "\t\t\t\t\t\t\t</typeDescriptor>"
    )


def type_dependency(default: str, dependency: str | None) -> str:
    if not dependency:
        return type_required(default)
    return (
        "\t\t\t\t\t\t\t<typeDescriptor>\n"
        "\t\t\t\t\t\t\t\t<dependencyType>\n"
        f'\t\t\t\t\t\t\t\t\t<defaultType name="{attr(default)}"/>\n'
        "\t\t\t\t\t\t\t\t\t<patterns>\n"
        "\t\t\t\t\t\t\t\t\t\t<pattern>\n"
        '\t\t\t\t\t\t\t\t\t\t\t<dependencies operator="And">\n'
        f'\t\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="{attr(dependency)}" state="Active"/>\n'
        "\t\t\t\t\t\t\t\t\t\t\t</dependencies>\n"
        '\t\t\t\t\t\t\t\t\t\t\t<type name="Recommended"/>\n'
        "\t\t\t\t\t\t\t\t\t\t</pattern>\n"
        "\t\t\t\t\t\t\t\t\t</patterns>\n"
        "\t\t\t\t\t\t\t\t</dependencyType>\n"
        "\t\t\t\t\t\t\t</typeDescriptor>"
    )


def render_plugin(name: str, description: str, folder: str, descriptor: str) -> str:
    lines = [
        f'\t\t\t\t\t\t<plugin name="{attr(name)}">',
        f"\t\t\t\t\t\t\t<description>{escape(description)}</description>",
        "\t\t\t\t\t\t\t<files>",
        f'\t\t\t\t\t\t\t\t<folder source="{attr(folder)}" destination="" priority="0"/>',
        "\t\t\t\t\t\t\t</files>",
        descriptor,
        "\t\t\t\t\t\t</plugin>",
    ]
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
    groups = []
    required = [
        render_plugin(
            manifest["display_name"],
            "汉化版核心插件。请先安装原版模组，再用本汉化覆盖对应 ESP。",
            "core",
            type_required("Required"),
        )
    ]
    groups.append(render_group("核心文件", "SelectAll", required))
    optional = []
    for index, item in enumerate(manifest.get("optional", []), start=1):
        folder = item.get("folder") or f"optional{index}"
        optional.append(
            render_plugin(
                item["name"],
                item["description"],
                folder,
                type_dependency("Optional", item.get("dependency")),
            )
        )
    if optional:
        groups.append(render_group("可选补丁", "SelectAny", optional))
    config = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/Cutleast/FOMOD-Creation-Kit/master/res/schemas/ModConfig5.0.xsd">\n'
        f"\t<moduleName>{escape(manifest['module_name'])}</moduleName>\n"
        '\t<installSteps order="Explicit">\n'
        '\t\t<installStep name="安装汉化 ESP">\n'
        '\t\t\t<optionalFileGroups order="Explicit">\n'
        + "\n".join(groups)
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
        f"\t<Website>https://www.nexusmods.com/skyrimspecialedition/mods/{escape(str(manifest['nexus_id']))}</Website>\n"
        f"\t<Description>{escape(manifest['description'])}</Description>\n"
        "</fomod>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")


def cmd_build(manifest: dict, project: Path) -> int:
    entries = load_dsd(project / DSD_FILENAME)
    seven = find_seven_zip()
    work_dir = Path(tempfile.mkdtemp(prefix="cc_tweaks_out_"))
    out_dir = work_dir / "out"
    out_dir.mkdir()
    stage = work_dir / "stage"
    stage.mkdir()
    try:
        extracted, sources = extract_archives(manifest, seven)
        try:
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

            folder_of: dict[str, str] = {}
            for plugin in manifest.get("required", manifest["plugins"].keys()):
                folder_of[plugin] = "core"
            for index, item in enumerate(manifest.get("optional", []), start=1):
                folder_of[item["plugin"]] = item.get("folder") or f"optional{index}"

            seen = matched = mismatch = expected = 0
            for plugin in manifest["plugins"]:
                src = sources[plugin]
                plugin_expected = sum(1 for e in live if dsd_plugin(e) == plugin)
                expected += plugin_expected
                result = write_translated_plugin(plugin, src, out_dir, entries)
                check_import_result(result, plugin_expected)
                seen += result["seen"]
                matched += result["matched"]
                mismatch += result["mismatch"]
                dst = stage / folder_of[plugin] / plugin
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
            publish_dir(stage, Path(manifest["output_fomod"]))
            log.info("FOMOD 已生成: %s", manifest["output_fomod"])
            log.info("压缩包已生成: %s", archive)
            return 0
        finally:
            shutil.rmtree(extracted, ignore_errors=True)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dir", help="other_translation 下的模组目录名")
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

    project = HERE / "other_translation" / args.dir
    manifest = load_json(project / "manifest.json")
    if args.build:
        return cmd_build(manifest, project)

    live = live_entries(manifest)
    dsd = project / DSD_FILENAME
    if args.changed:
        return dsd_changed_command(live, dsd, log, args.dir)
    if args.sync:
        return dsd_sync_command(live, dsd, log, assume_yes=args.yes, label=args.dir)
    if args.accept_source:
        return dsd_accept_command(live, dsd, log, args.dir)
    return dsd_check_command(live, dsd, log, args.dir)


if __name__ == "__main__":
    sys.exit(main())
