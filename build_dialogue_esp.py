#!/usr/bin/env python3
"""构建 / 刷新 dialogue_mod_translation 下的 ESP 对话模组。

每个模组目录（``dialogue_mod_translation/<dir>/``）维护三份文件：

  manifest.json          上游英文 ESP 路径、加载顺序、发布包落点；可选 ``fomod`` 块
  units.json             从上游英文 ESP 导出的原文单元（可重建）
  translations.zh.json   ``{"values": {原文: 译文}, "overrides": {插件: {原文: 译文}}}``

用法：

  uv run build_dialogue_esp.py <module> --refresh   # 重导原文，生成 pending.json
  uv run build_dialogue_esp.py <module> --build     # 把译文写回 ESP 并打包 7z
  uv run build_dialogue_esp.py <module>             # refresh 后 build

更新流程：模组更新后先 ``--refresh``，按 ``pending.json`` 补译并写进
``translations.zh.json``，再 ``--build``。发布包直接放到 ``output_archive``。
manifest 写了 ``fomod`` 块时，``--build`` 会把本体插件放 ``Base/``、可选补丁放各自
子目录，生成 ``fomod/ModuleConfig.xml`` + ``info.xml`` 到 ``fomod.output_dir`` 再压 7z
（补丁按 manifest 的 ``dependency`` 用 ``fileDependency state="Active"`` 默认推荐）。
xEdit staging / 导入导出模板 / 校验都在 ``xedit_esp.py``。
"""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from config import repo_root, setup_cli_logging
from xedit_esp import (
    build_units,
    check_import_result,
    check_plugin_header,
    dump_json,
    find_seven_zip,
    load_json,
    make_export_script,
    make_import_script,
    prepare_staging,
    resolve_translation,
    run_xedit,
    write_import_json,
)

log = logging.getLogger(__name__)
ROOT = Path(repo_root())
MODULES = ROOT / "dialogue_mod_translation"


def plugin_sources(manifest: dict) -> dict[str, Path]:
    return {plugin: Path(raw) for plugin, raw in manifest["plugins"].items()}


def export_strings(
    manifest: dict, module: str, work_dir: Path
) -> tuple[list[dict], int]:
    xedit = Path(manifest["xedit_exe"])
    stage = xedit.parent / f"_{module}_export_stage"
    out_json = work_dir / "export.json"
    try:
        prepare_staging(manifest, stage, plugin_sources(manifest))
        script = make_export_script(manifest["plugins"], work_dir, out_json)
        run_xedit(manifest, stage, script)
        if not out_json.exists():
            raise SystemExit("xEdit 未生成 export.json，检查 SSEScript_log.txt")
        data = load_json(out_json)
        return data["entries"], int(data["count"])
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def cmd_refresh(module_dir: Path, manifest: dict, module: str) -> int:
    old_units = []
    if (module_dir / "units.json").exists():
        old_units = load_json(module_dir / "units.json").get("units", [])

    work_dir = Path(manifest["xedit_exe"]).parent / f"_{module}_export_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    try:
        entries, total = export_strings(manifest, module, work_dir)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    units = build_units(entries)
    keys = [unit["key"] for unit in units]
    if len(set(keys)) != len(keys):
        raise SystemExit("units.json 存在重复键")

    dump_json(
        module_dir / "units.json",
        {
            "module": manifest["module"],
            "version": manifest["version"],
            "strings_total": total,
            "units": units,
        },
    )

    translations = load_json(module_dir / "translations.zh.json")
    pending = [
        unit for unit in units if resolve_translation(unit, translations) is None
    ]
    dump_json(
        module_dir / "pending.json",
        {
            "module": manifest["module"],
            "version": manifest["version"],
            "count": len(pending),
            "pending": pending,
        },
    )

    old_sources = {unit["source"] for unit in old_units}
    new_sources = {unit["source"] for unit in units}
    log.info(
        "[刷新] %s: 原文 %d 条（总字符串 %d），待译 %d 条",
        module,
        len(units),
        total,
        len(pending),
    )
    if old_units:
        log.info(
            "[刷新] %s: 新增原文 %d 条，消失 %d 条",
            module,
            len(new_sources - old_sources),
            len(old_sources - new_sources),
        )
    if pending:
        log.info("[刷新] %s: 待译见 %s", module, module_dir / "pending.json")
    return 0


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
    units_data = load_json(module_dir / "units.json")
    units = units_data["units"]
    translations = load_json(module_dir / "translations.zh.json")

    missing = [
        unit for unit in units if resolve_translation(unit, translations) is None
    ]
    if missing:
        log.error(
            "[构建] %s: 缺少 %d 条译文，先跑 --refresh 并补译", module, len(missing)
        )
        return 1

    seven = find_seven_zip()
    xedit = Path(manifest["xedit_exe"])
    stage = xedit.parent / f"_{module}_build_stage"
    work_dir = xedit.parent / f"_{module}_build_work"
    fomod = manifest.get("fomod")
    temp_out: Path | None = None
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    try:
        prepare_staging(manifest, stage, plugin_sources(manifest))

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
        total = int(units_data.get("strings_total", expected))
        log.info(
            "[构建] %s: seen=%s matched=%s mismatch=%s expected=%d",
            module,
            result.get("seen"),
            result.get("matched"),
            result.get("mismatch"),
            expected,
        )
        check_import_result(result, expected, total)

        if fomod:
            root = Path(fomod["output_dir"])
            if root.exists():
                shutil.rmtree(root)
            root.mkdir(parents=True)
            layout = fomod_layout(manifest)
        else:
            temp_out = xedit.parent / f"_{module}_build_out"
            if temp_out.exists():
                shutil.rmtree(temp_out)
            temp_out.mkdir(parents=True)
            root = temp_out
            layout = dict.fromkeys(manifest["plugins"], "")

        for plugin, raw in manifest["plugins"].items():
            src_new = stage / plugin
            if not src_new.exists():
                raise SystemExit(f"staging 缺少输出插件 {plugin}")
            check_plugin_header(plugin, Path(raw), src_new)
            dst = root / layout[plugin] / plugin
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_new, dst)

        if fomod:
            module_config, info = fomod_xml(manifest)
            (root / "fomod").mkdir(parents=True, exist_ok=True)
            (root / "fomod" / "ModuleConfig.xml").write_text(
                module_config, encoding="utf-8"
            )
            (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")

        archive = Path(manifest["output_archive"])
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.unlink(missing_ok=True)
        packed = ["*"] if fomod else list(manifest["plugins"])
        subprocess.run(
            [seven, "a", "-t7z", str(archive), *packed],
            cwd=root,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if fomod:
            log.info("[完成] %s: FOMOD %s", module, root)
        log.info(
            "[完成] %s: %s (%d KB)", module, archive, archive.stat().st_size // 1024
        )
        return 0
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)
        if temp_out is not None:
            shutil.rmtree(temp_out, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("module", help="dialogue_mod_translation 下的模块目录名")
    parser.add_argument(
        "--refresh", action="store_true", help="重导原文并生成 pending.json"
    )
    parser.add_argument("--build", action="store_true", help="把译文写回 ESP 并打包 7z")
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")
    args = parser.parse_args()
    setup_cli_logging(verbose=args.verbose)

    module = args.module.replace("\\", "/").rstrip("/").split("/")[-1]
    module_dir = MODULES / module
    if not module_dir.is_dir():
        log.error("找不到模块目录 %s", module_dir)
        return 1
    manifest = load_json(module_dir / "manifest.json")
    if not args.refresh and not args.build:
        args.refresh = args.build = True
    if args.refresh and cmd_refresh(module_dir, manifest, module) != 0:
        return 1
    if args.build and cmd_build(module_dir, manifest, module) != 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
