#!/usr/bin/env python3
"""Build the Missives zh_CN ESP translation FOMOD.

The translated ESP and Settings Loader MCM text are overlaid on the original
mod. Install the original Missives mod first, then this translation package on
top.

Run ``uv run build_missives_fomod.py --build``. The builder:
  1. Extracts the upstream archive into a temporary directory.
  2. Writes the translations from ``translations.dsd.json`` directly into the
     extracted ESP with bethkit (``esp_io.write_translated_plugin``) and
     verifies the readback counts and plugin headers.
  3. Mirrors the module's ``interface/`` tree (same layout as the game) into the
     FOMOD output tree, emitting both ``_english.txt`` and ``_chinese.txt`` for
     each MCM text, then writes fomod XML and creates the final 7z archive.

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
PROJECT = HERE / "other_translation" / "missives"
MANIFEST = PROJECT / "manifest.json"
DSD = PROJECT / DSD_FILENAME
INTERFACE_DIR = PROJECT / "interface"
MOD_TITLE = "Missives"
MOD_URL = "https://www.nexusmods.com/skyrimspecialedition/mods/17576"


def attr(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def type_required(name: str) -> str:
    return (
        "\t\t\t\t\t\t\t<typeDescriptor>\n"
        f'\t\t\t\t\t\t\t\t<type name="{attr(name)}"/>\n'
        "\t\t\t\t\t\t\t</typeDescriptor>"
    )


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
    plugins = [
        render_plugin(
            f"核心插件（{plugin}）与 MCM 文本",
            f"汉化版核心插件与 MCM 文本。请先安装原版 {MOD_TITLE}，再用本汉化覆盖对应文件。",
            folder,
            type_required("Required"),
        )
        for plugin, folder in manifest["translated"].items()
    ]
    config = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/Cutleast/FOMOD-Creation-Kit/master/res/schemas/ModConfig5.0.xsd">\n'
        f"\t<moduleName>{escape(manifest['module_name'])}</moduleName>\n"
        '\t<installSteps order="Explicit">\n'
        '\t\t<installStep name="安装汉化文件">\n'
        '\t\t\t<optionalFileGroups order="Explicit">\n'
        + render_group("核心文件", "SelectAll", plugins)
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
        f"\t<Website>{MOD_URL}</Website>\n"
        f"\t<Description>{MOD_TITLE} 简体中文 ESP 与 Settings Loader MCM 文本汉化。请先安装原版模组，再用本汉化覆盖对应文件。</Description>\n"
        "</fomod>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")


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


def cmd_build(manifest: dict) -> int:
    entries = load_dsd(DSD)
    seven = find_seven_zip()
    extracted = Path(tempfile.mkdtemp(prefix="missives_base_src_"))
    work_dir = Path(tempfile.mkdtemp(prefix="missives_base_out_"))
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
        mirrored: set[str] = set()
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
            if folder not in mirrored:
                mirror_static_tree(folder, stage)
                mirrored.add(folder)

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
        return dsd_changed_command(live, DSD, log, "missives")
    if args.sync:
        return dsd_sync_command(live, DSD, log, assume_yes=args.yes, label="missives")
    if args.accept_source:
        return dsd_accept_command(live, DSD, log, "missives")
    return dsd_check_command(live, DSD, log, "missives")


if __name__ == "__main__":
    sys.exit(main())
