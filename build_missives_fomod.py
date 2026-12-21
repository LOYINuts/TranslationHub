#!/usr/bin/env python3
"""Build the Missives - Worldspace Additions zh_CN ESP translation FOMOD.

The upstream FOMOD layout and per-patch dependency flags are mirrored, but every
folder contains only the translated ESP payload. Install the original mod first,
then this translation package on top.

Run ``uv run build_missives_fomod.py --build``. The builder:
  1. Extracts the upstream archive into a temporary directory.
  2. Builds a disposable xEdit staging directory from base game masters, real
     external masters (Missives.esp / Wyrmstooth.esp), stub masters for the
     worldspace mods we do not have on disk, and the extracted Missives ESPs.
  3. Runs one xEdit script that writes the translations from
     ``translations.zh.json`` into the staged ESPs and verifies the counts.
  4. Copies the translated ESPs into the FOMOD output tree, writes fomod XML,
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
from xedit_esp import (
    check_import_result,
    check_plugin_header,
    find_seven_zip,
    load_json,
    make_import_script,
    prepare_staging,
    resolve_translation,
    run_xedit,
    write_import_json,
)

HERE = Path(__file__).resolve().parent
PROJECT = HERE / "other_translation" / "missives"
MANIFEST = PROJECT / "manifest.json"
UNITS = PROJECT / "units.json"
TRANSLATIONS = PROJECT / "translations.zh.json"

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
    units = load_json(UNITS)["units"]
    translations = load_json(TRANSLATIONS)
    if len({u["key"] for u in units}) != len(units):
        raise SystemExit("units.json 存在重复键")
    missing = [u["key"] for u in units if resolve_translation(u, translations) is None]
    if missing:
        raise SystemExit(f"缺少 {len(missing)} 条译文，示例：{missing[:5]}")

    seven = find_seven_zip()
    xedit = Path(manifest["xedit_exe"])
    stage = xedit.parent / "_missives_build_stage"
    work_dir = xedit.parent / "_missives_build_work"
    extracted = Path(tempfile.mkdtemp(prefix="missives_src_"))
    try:
        subprocess.run(
            [seven, "x", str(manifest["archive"]), f"-o{extracted}", "-y"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        prepare_staging(
            manifest,
            stage,
            {
                plugin: extracted / folder / plugin
                for plugin, folder in manifest["plugins"].items()
            },
        )
        if work_dir.exists():
            shutil.rmtree(work_dir)
        work_dir.mkdir(parents=True)

        trans_file = work_dir / "translations.json"
        result_file = work_dir / "result.json"
        write_import_json(units, translations, trans_file)
        script = make_import_script(
            manifest["plugins"], work_dir, trans_file, result_file
        )
        run_xedit(manifest, stage, script)
        if not result_file.exists():
            raise SystemExit("xEdit 未生成 result.json，检查 SSEScript_log.txt")
        result = load_json(result_file)
        expected = len(units)
        skip = manifest["untranslated_expected"]
        print(
            f"xEdit: seen={result.get('seen')} matched={result.get('matched')} "
            f"mismatch={result.get('mismatch')} expected={expected} "
            f"(未翻译:{skip})"
        )
        check_import_result(result, expected, expected + skip)

        root = Path(manifest["output_fomod"])
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)

        for plugin, folder in manifest["translated"].items():
            src_orig = extracted / manifest["plugins"][plugin] / plugin
            src_new = stage / plugin
            if not src_new.exists():
                raise SystemExit(f"staging 缺少输出插件 {plugin}")
            check_plugin_header(plugin, src_orig, src_new)
            dst = root / folder / plugin
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_new, dst)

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
        shutil.rmtree(stage, ignore_errors=True)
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
