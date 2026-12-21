#!/usr/bin/env python3
"""构建 / 刷新 dialogue_mod_translation 下的 ESP 对话模组。

每个模组目录（``dialogue_mod_translation/<dir>/``）维护三份文件：

  manifest.json          上游英文 ESP 路径、加载顺序、发布包落点
  units.json             从上游英文 ESP 导出的原文单元（可重建）
  translations.zh.json   ``{"values": {原文: 译文}, "overrides": {插件: {原文: 译文}}}``

用法：

  uv run build_dialogue_esp.py <module> --refresh   # 重导原文，生成 pending.json
  uv run build_dialogue_esp.py <module> --build     # 把译文写回 ESP 并打包 7z
  uv run build_dialogue_esp.py <module>             # refresh 后 build

更新流程：模组更新后先 ``--refresh``，按 ``pending.json`` 补译并写进
``translations.zh.json``，再 ``--build``。发布包直接放到 ``output_archive``。
xEdit staging / 导入导出模板 / 校验都在 ``xedit_esp.py``。
"""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import sys
from pathlib import Path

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
    out_dir = xedit.parent / f"_{module}_build_out"
    for path in (work_dir, out_dir):
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True)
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

        for plugin, raw in manifest["plugins"].items():
            src_new = stage / plugin
            if not src_new.exists():
                raise SystemExit(f"staging 缺少输出插件 {plugin}")
            check_plugin_header(plugin, Path(raw), src_new)
            shutil.copy2(src_new, out_dir / plugin)

        archive = Path(manifest["output_archive"])
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.unlink(missing_ok=True)
        subprocess.run(
            [seven, "a", "-t7z", str(archive), *manifest["plugins"]],
            cwd=out_dir,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        log.info(
            "[完成] %s: %s (%d KB)", module, archive, archive.stat().st_size // 1024
        )
        return 0
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)
        shutil.rmtree(out_dir, ignore_errors=True)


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
