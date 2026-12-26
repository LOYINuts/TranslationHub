#!/usr/bin/env python3
"""构建 / 维护 dialogue_mod_translation 下的 ESP 对话模组。

每个模组目录（``dialogue_mod_translation/<dir>/``）维护：

  manifest.json              上游英文 ESP 路径、发布包落点；可选 ``fomod`` 块
  translations.dsd.json      DSD 导出格式的原文+译文（唯一可编辑源）

用法：

  uv run tools/build_dialogue_esp.py <module> --check          # 只读检查译文库
  uv run tools/build_dialogue_esp.py <module> --changed        # 列出原文变更（只读）
  uv run tools/build_dialogue_esp.py <module> --sync --yes     # 新条目补空译文
  uv run tools/build_dialogue_esp.py <module> --accept-source  # 接受上游原文变更
  uv run tools/build_dialogue_esp.py <module> --build          # 写回 ESP 并打包 7z

发布包直接放到 ``output_archive``。manifest 写了 ``fomod`` 块时，``--build`` 会把
本体插件放 ``Base/``、可选补丁放各自子目录，生成 ``fomod/ModuleConfig.xml`` +
``info.xml`` 到 ``fomod.output_dir`` 再压 7z（补丁按 manifest 的 ``dependency`` 用
``fileDependency state="Active"`` 默认推荐）。ESP 解析 / 写回 / 校验都在
``tools/esp_io.py``（bethkit，不需要 xEdit 与前置文件）。
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from config import repo_root, setup_cli_logging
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
ROOT = Path(repo_root())
MODULES = ROOT / "dialogue_mod_translation"


def plugin_sources(manifest: dict) -> dict[str, Path]:
    return {plugin: Path(raw) for plugin, raw in manifest["plugins"].items()}


def attr(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def fomod_layout(manifest: dict) -> dict[str, str]:
    """插件 → FOMOD 输出子目录；optional 之外的插件放 base_folder。"""
    fomod = manifest["fomod"]
    base_folder = fomod.get("base_folder", "Base")
    layout = {item["plugin"]: item["folder"] for item in fomod.get("optional", [])}
    extra = set(layout) - set(manifest["plugins"])
    if extra:
        raise SystemExit(f"fomod.optional 引用了不存在的插件：{sorted(extra)}")
    for plugin in manifest["plugins"]:
        layout.setdefault(plugin, base_folder)
    return layout


def fomod_xml(manifest: dict) -> tuple[str, str]:
    """返回 (ModuleConfig.xml, info.xml)。"""
    fomod = manifest["fomod"]
    base_folder = fomod.get("base_folder", "Base")
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
        '        xsi:noNamespaceSchemaLocation="http://qconsulting.ca/fo3/ModConfig5.0.xsd">',
        f"\t<moduleName>{escape(fomod['module_name'])}</moduleName>",
        "\t<requiredInstallFiles>",
        f'\t\t<folder source="{attr(base_folder)}" destination="" priority="0"/>',
        "\t</requiredInstallFiles>",
        '\t<installSteps order="Explicit">',
        f'\t\t<installStep name="{attr(fomod.get("step_name", "汉化选项"))}">',
        '\t\t\t<optionalFileGroups order="Explicit">',
        f'\t\t\t\t<group name="{attr(fomod["base_group"])}" type="SelectExactlyOne">',
        '\t\t\t\t\t<plugins order="Explicit">',
        f'\t\t\t\t\t\t<plugin name="{attr(fomod["base_plugin"])}">',
        f"\t\t\t\t\t\t\t<description>{escape(fomod['base_description'])}</description>",
        "\t\t\t\t\t\t\t<files>",
        f'\t\t\t\t\t\t\t\t<folder source="{attr(base_folder)}" destination="" priority="0"/>',
        "\t\t\t\t\t\t\t</files>",
        "\t\t\t\t\t\t\t<typeDescriptor>",
        '\t\t\t\t\t\t\t\t<type name="Required"/>',
        "\t\t\t\t\t\t\t</typeDescriptor>",
        "\t\t\t\t\t\t</plugin>",
        "\t\t\t\t\t</plugins>",
        "\t\t\t\t</group>",
    ]
    for item in fomod.get("optional", []):
        lines += [
            f'\t\t\t\t<group name="{attr(item["group"])}" type="SelectAny">',
            '\t\t\t\t\t<plugins order="Explicit">',
            f'\t\t\t\t\t\t<plugin name="{attr(item["name"])}">',
            f"\t\t\t\t\t\t\t<description>{escape(item['description'])}</description>",
            "\t\t\t\t\t\t\t<files>",
            f'\t\t\t\t\t\t\t\t<folder source="{attr(item["folder"])}" destination="" priority="0"/>',
            "\t\t\t\t\t\t\t</files>",
            "\t\t\t\t\t\t\t<typeDescriptor>",
            "\t\t\t\t\t\t\t\t<dependencyType>",
            '\t\t\t\t\t\t\t\t\t<defaultType name="Optional"/>',
            "\t\t\t\t\t\t\t\t\t<patterns>",
            "\t\t\t\t\t\t\t\t\t\t<pattern>",
            '\t\t\t\t\t\t\t\t\t\t\t<dependencies operator="And">',
            f'\t\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="{attr(item["dependency"])}" state="Active"/>',
            "\t\t\t\t\t\t\t\t\t\t\t</dependencies>",
            '\t\t\t\t\t\t\t\t\t\t\t<type name="Recommended"/>',
            "\t\t\t\t\t\t\t\t\t\t</pattern>",
            "\t\t\t\t\t\t\t\t\t</patterns>",
            "\t\t\t\t\t\t\t\t</dependencyType>",
            "\t\t\t\t\t\t\t</typeDescriptor>",
            "\t\t\t\t\t\t</plugin>",
            "\t\t\t\t\t</plugins>",
            "\t\t\t\t</group>",
        ]
    lines += [
        "\t\t\t</optionalFileGroups>",
        "\t\t</installStep>",
        "\t</installSteps>",
        "</config>",
        "",
    ]
    info = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<fomod>\n"
        f"\t<Name>{escape(fomod['module_name'])}</Name>\n"
        "\t<Author>汉化</Author>\n"
        f"\t<Version>{escape(manifest['version'])}</Version>\n"
        f"\t<Description>{escape(fomod['description'])}</Description>\n"
        "</fomod>\n"
    )
    return "\n".join(lines), info


def cmd_build(module_dir: Path, manifest: dict, module: str) -> int:
    dsd_path = module_dir / DSD_FILENAME
    entries = load_dsd(dsd_path)
    live = extract_dsd_entries(plugin_sources(manifest))
    report = dsd_report(live, entries)
    if report["missing"] or report["changed"] or report["untranslated"]:
        log.error(
            "[构建] %s: 译文库未就绪（缺条目 %d，原文变更 %d，空译文 %d）",
            module,
            len(report["missing"]),
            len(report["changed"]),
            len(report["untranslated"]),
        )
        return 1

    seven = find_seven_zip()
    fomod = manifest.get("fomod")
    work_dir = Path(tempfile.mkdtemp(prefix=f"{module}_build_"))
    out_dir = work_dir / "out"
    out_dir.mkdir()
    stage = work_dir / "stage"
    stage.mkdir()
    try:
        layout = (
            fomod_layout(manifest) if fomod else dict.fromkeys(manifest["plugins"], "")
        )

        seen = matched = mismatch = 0
        expected = 0
        for plugin, path in plugin_sources(manifest).items():
            plugin_expected = sum(1 for entry in live if dsd_plugin(entry) == plugin)
            expected += plugin_expected
            result = write_translated_plugin(plugin, path, out_dir, entries)
            check_import_result(result, plugin_expected)
            seen += result["seen"]
            matched += result["matched"]
            mismatch += result["mismatch"]
            dst = stage / layout[plugin] / plugin
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out_dir / plugin, dst)

        log.info(
            "[构建] %s: seen=%d matched=%d mismatch=%d expected=%d",
            module,
            seen,
            matched,
            mismatch,
            expected,
        )

        if fomod:
            module_config, info = fomod_xml(manifest)
            (stage / "fomod").mkdir(parents=True, exist_ok=True)
            (stage / "fomod" / "ModuleConfig.xml").write_text(
                module_config, encoding="utf-8"
            )
            (stage / "fomod" / "info.xml").write_text(info, encoding="utf-8")

        archive = Path(manifest["output_archive"])
        packed = ["*"] if fomod else list(manifest["plugins"])
        pack_7z(seven, stage, archive, *packed)

        if fomod:
            root = Path(fomod["output_dir"])
            publish_dir(stage, root)
            log.info("[完成] %s: FOMOD %s", module, root)
        log.info(
            "[完成] %s: %s (%d KB)", module, archive, archive.stat().st_size // 1024
        )
        return 0
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("module", help="dialogue_mod_translation 下的模块目录名")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="只读检查译文库")
    actions.add_argument("--changed", action="store_true", help="列出原文变更（只读）")
    actions.add_argument("--sync", action="store_true", help="新条目补空译文")
    actions.add_argument("--accept-source", action="store_true", help="接受原文变更")
    actions.add_argument(
        "--build", action="store_true", help="把译文写回 ESP 并打包 7z"
    )
    parser.add_argument("--yes", action="store_true", help="配合 --sync 非交互写入")
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")
    args = parser.parse_args()
    setup_cli_logging(verbose=args.verbose)

    if args.yes and not args.sync:
        parser.error("--yes 只能与 --sync 一起使用")
    if not any((args.check, args.changed, args.sync, args.accept_source, args.build)):
        args.check = True

    module = args.module.replace("\\", "/").rstrip("/").split("/")[-1]
    module_dir = MODULES / module
    if not module_dir.is_dir():
        log.error("找不到模块目录 %s", module_dir)
        return 1
    manifest = load_json(module_dir / "manifest.json")
    dsd_path = module_dir / DSD_FILENAME

    if args.build:
        return cmd_build(module_dir, manifest, module)
    if args.changed:
        live = extract_dsd_entries(plugin_sources(manifest))
        return dsd_changed_command(live, dsd_path, log, module)
    if args.sync:
        live = extract_dsd_entries(plugin_sources(manifest))
        return dsd_sync_command(live, dsd_path, log, assume_yes=args.yes, label=module)
    if args.accept_source:
        live = extract_dsd_entries(plugin_sources(manifest))
        return dsd_accept_command(live, dsd_path, log, module)
    live = extract_dsd_entries(plugin_sources(manifest))
    return dsd_check_command(live, dsd_path, log, module)


if __name__ == "__main__":
    sys.exit(main())
