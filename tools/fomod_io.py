#!/usr/bin/env python3
"""FOMOD 组装公共实现（所有 ``build_<mod>_fomod.py`` 共用）。

每个模组脚本只保留真正的差异：

  * ``PROJECT``（``esp_translation/<mod>``）与 manifest 路径
  * ``write_module_config`` / ``write_info`` 里的组件布局、描述文案

其余解包 → 抽取 DSD 条目 → 校验译文库 → 写回译文 → 暂存 → 拼 XML →
``pack_7z`` → ``publish_dir`` 的流水线，以及命令行解析，都在这里实现，
避免逐脚本复制同一套 ``esp_io`` 调用。FOMOD XML 的片段函数签名保持稳定，
各脚本在此基础上拼自己的分组与条件安装。

manifest 支持两种归档布局：

  * 单归档：``archive`` + ``plugins``（``插件 -> 解压子目录``）
  * 多归档：``archives``（``键 -> 7z``）+ ``plugins``（``插件 -> {archive, folder}``）

同名插件的多份二进制可用 ``variants`` 声明：每项含 ``archive`` / ``folder`` /
``stage``，构建时共用同一套译文、分别写回并放入对应的暂存目录。
"""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

from config import fomod_archive_path, setup_cli_logging
from esp_io import (
    DSD_FILENAME,
    check_import_result,
    dsd_accept_command,
    dsd_changed_command,
    dsd_check_command,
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

MODCONFIG_SCHEMA = (
    "https://raw.githubusercontent.com/Cutleast/FOMOD-Creation-Kit/"
    "master/res/schemas/ModConfig5.0.xsd"
)
INFO_SCHEMA = (
    "https://raw.githubusercontent.com/Cutleast/FOMOD-Creation-Kit/"
    "master/res/schemas/info.xsd"
)
LEGACY_SCHEMA = "http://qconsulting.ca/fo3/ModConfig5.0.xsd"


# ── XML 片段 ────────────────────────────────────────────────────────────────


def attr(text: str) -> str:
    """转义 XML 属性值（含双引号）。"""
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
    """``patterns``：``(operator, [(kind, value)...], result_type)``。

    ``kind`` 为 ``file`` / ``file_missing`` 时生成 ``fileDependency``，``value`` 是文件名；
    其它情况下 ``kind`` 是取值（如 ``On``/``Off``）、``value`` 是 flag 名，生成 ``flagDependency``。
    """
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
    files: list[tuple[str, int]] | None,
    descriptor: str,
    flags: dict[str, str] | None = None,
) -> str:
    """``files``：``[(source, priority)]``，``None``/空表示不安装文件。"""
    lines = [
        f'\t\t\t\t\t\t<plugin name="{attr(name)}">',
        f"\t\t\t\t\t\t\t<description>{escape(description)}</description>",
    ]
    if files:
        lines.append("\t\t\t\t\t\t\t<files>")
        for source, priority in files:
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


def config_xml(
    module_name: str,
    step_name: str,
    groups: list[str],
    *,
    conditional: list[str] | None = None,
    schema: str = MODCONFIG_SCHEMA,
) -> str:
    """拼 ``ModuleConfig.xml``；``groups`` 为已渲染好的 ``<group>`` 块。"""
    body = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f'xsi:noNamespaceSchemaLocation="{schema}">\n'
        f"\t<moduleName>{escape(module_name)}</moduleName>\n"
        '\t<installSteps order="Explicit">\n'
        f'\t\t<installStep name="{attr(step_name)}">\n'
        '\t\t\t<optionalFileGroups order="Explicit">\n'
        + "\n".join(groups)
        + "\n\t\t\t</optionalFileGroups>\n"
        "\t\t</installStep>\n"
        "\t</installSteps>\n"
    )
    if conditional is not None:
        body += (
            "\t<conditionalFileInstalls>\n"
            "\t\t<patterns>\n" + "\n".join(conditional) + "\n\t\t</patterns>\n"
            "\t</conditionalFileInstalls>\n"
        )
    return body + "</config>\n"


def info_xml(
    display_name: str,
    version: str,
    *,
    website: str | None = None,
    description: str | None = None,
    author: str = "LOYINuts",
) -> str:
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        (
            '<fomod xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            f'xsi:noNamespaceSchemaLocation="{INFO_SCHEMA}">'
        ),
        f"\t<Name>{escape(display_name)}</Name>",
        f"\t<Author>{escape(author)}</Author>",
        f"\t<Version>{escape(version)}</Version>",
    ]
    if website:
        lines.append(f"\t<Website>{escape(website)}</Website>")
    if description:
        lines.append(f"\t<Description>{escape(description)}</Description>")
    lines.append("</fomod>")
    return "\n".join(lines) + "\n"


def write_config(
    root: Path,
    module_name: str,
    step_name: str,
    groups: list[str],
    *,
    conditional: list[str] | None = None,
    schema: str = MODCONFIG_SCHEMA,
) -> None:
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "ModuleConfig.xml").write_text(
        config_xml(
            module_name, step_name, groups, conditional=conditional, schema=schema
        ),
        encoding="utf-8",
    )


def write_info(
    root: Path,
    display_name: str,
    version: str,
    *,
    website: str | None = None,
    description: str | None = None,
    author: str = "LOYINuts",
) -> None:
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(
        info_xml(
            display_name,
            version,
            website=website,
            description=description,
            author=author,
        ),
        encoding="utf-8",
    )


# ── 源解析 ──────────────────────────────────────────────────────────────────


def _extract(seven: str, archive: str, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [seven, "x", str(archive), f"-o{dest}", "-y"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _unpack_archives(
    manifest: dict, seven: str, extracted_root: Path
) -> dict[str, Path]:
    if "archives" in manifest:
        group_dirs: dict[str, Path] = {}
        for key, archive in manifest["archives"].items():
            group_dirs[key] = extracted_root / key
            _extract(seven, archive, group_dirs[key])
        return group_dirs
    base = extracted_root / "src"
    _extract(seven, manifest["archive"], base)
    return {"": base}


def _source_path(group_dirs: dict[str, Path], info: dict, plugin: str) -> Path:
    archive = info.get("archive", "")
    if archive not in group_dirs:
        raise SystemExit(f"{plugin}: 未知归档键 {archive!r}")
    return group_dirs[archive] / info.get("folder", "") / plugin


def _sources_from_dirs(manifest: dict, group_dirs: dict[str, Path]) -> dict[str, Path]:
    if "archives" in manifest:
        return {
            plugin: _source_path(group_dirs, info, plugin)
            for plugin, info in manifest["plugins"].items()
        }
    base = group_dirs[""]
    return {
        plugin: base / folder / plugin for plugin, folder in manifest["plugins"].items()
    }


def _variants_from_dirs(
    manifest: dict, group_dirs: dict[str, Path]
) -> dict[str, list[tuple[str, Path]]]:
    variants: dict[str, list[tuple[str, Path]]] = {}
    for plugin, specs in manifest.get("variants", {}).items():
        targets: list[tuple[str, Path]] = []
        for spec in specs:
            stage = spec.get("stage")
            if not isinstance(stage, str) or not stage:
                raise SystemExit(f"{plugin}: variant 缺少 stage")
            targets.append((stage, _source_path(group_dirs, spec, plugin)))
        variants[plugin] = targets
    return variants


def _entries_by_source(
    sources: dict[str, Path],
    variants: dict[str, list[tuple[str, Path]]],
) -> dict[Path, list[dict]]:
    result: dict[Path, list[dict]] = {}
    for plugin, source in sources.items():
        targets = variants.get(plugin) or [("", source)]
        for _, target in targets:
            result[target] = extract_dsd_entries({plugin: target})
    return result


def resolve_sources(
    manifest: dict, seven: str, extracted_root: Path
) -> dict[str, Path]:
    """解包 manifest 的归档，返回 ``插件 -> 解压后的 ESP 路径``。"""
    group_dirs = _unpack_archives(manifest, seven, extracted_root)
    return _sources_from_dirs(manifest, group_dirs)


def live_entries(manifest: dict) -> list[dict]:
    """解包并枚举当前插件的 DSD 条目（供只读动作使用）。"""
    seven = find_seven_zip()
    extracted_root = Path(tempfile.mkdtemp(prefix="fomod_src_"))
    try:
        group_dirs = _unpack_archives(manifest, seven, extracted_root)
        sources = _sources_from_dirs(manifest, group_dirs)
        variants = _variants_from_dirs(manifest, group_dirs)
        by_source = _entries_by_source(sources, variants)
        return [entry for rows in by_source.values() for entry in rows]
    finally:
        shutil.rmtree(extracted_root, ignore_errors=True)


# ── 构建流水线 ──────────────────────────────────────────────────────────────


def _check_ready(live: list[dict], entries: list[dict]) -> bool:
    report = dsd_report(live, entries)
    if report["missing"] or report["changed"] or report["untranslated"]:
        log.error(
            "译文库未就绪（缺条目 %d，原文变更 %d，空译文 %d）",
            len(report["missing"]),
            len(report["changed"]),
            len(report["untranslated"]),
        )
        return False
    return True


def build_esp_fomod(
    manifest: dict,
    dsd_path: Path,
    layout: dict[str, str],
    write_xml: Callable[[Path, dict], None],
    *,
    label: str,
    mirror: Callable[[str, Path], None] | None = None,
) -> int:
    """通用 DSD ESP → FOMOD 构建。

    ``layout``：``{插件: 暂存子目录}``，只写这些插件（可少于 manifest 全部）。
    ``write_xml``：``(stage, manifest) -> None``，落 ``fomod/*.xml``。
    ``mirror``：可选 ``(folder, stage) -> None``，每个 folder 首次出现时复制静态树。
    """
    entries = load_dsd(dsd_path)
    seven = find_seven_zip()
    work_dir = Path(tempfile.mkdtemp(prefix=f"{label}_out_"))
    extracted_root = Path(tempfile.mkdtemp(prefix=f"{label}_src_"))
    out_dir = work_dir / "out"
    out_dir.mkdir()
    stage = work_dir / "stage"
    stage.mkdir()
    try:
        group_dirs = _unpack_archives(manifest, seven, extracted_root)
        sources = _sources_from_dirs(manifest, group_dirs)
        variants = _variants_from_dirs(manifest, group_dirs)
        entries_by_source = _entries_by_source(sources, variants)
        live = [entry for rows in entries_by_source.values() for entry in rows]
        if not _check_ready(live, entries):
            return 1

        seen = matched = mismatch = expected = 0
        mirrored: set[str] = set()
        for plugin, folder in layout.items():
            targets = variants.get(plugin) or [(folder, sources[plugin])]
            for target_folder, source in targets:
                plugin_expected = len(entries_by_source[source])
                expected += plugin_expected
                result = write_translated_plugin(plugin, source, out_dir, entries)
                check_import_result(result, plugin_expected)
                seen += result["seen"]
                matched += result["matched"]
                mismatch += result["mismatch"]
                dst = stage / target_folder / plugin
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out_dir / plugin, dst)
                if mirror and target_folder not in mirrored:
                    mirror(target_folder, stage)
                    mirrored.add(target_folder)

        log.info(
            "bethkit: seen=%d matched=%d mismatch=%d expected=%d",
            seen,
            matched,
            mismatch,
            expected,
        )

        write_xml(stage, manifest)

        archive = fomod_archive_path(manifest["output_fomod"])
        if archive is None:
            raise SystemExit(
                "mods.toml 没配 [upstream] archive_root，无法确定发布包落点"
            )
        pack_7z(seven, stage, Path(archive))
        root = Path(manifest["output_fomod"])
        publish_dir(stage, root)
        log.info("FOMOD 已生成: %s", root)
        log.info("压缩包已生成: %s", archive)
        return 0
    finally:
        shutil.rmtree(extracted_root, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)


# ── CLI ─────────────────────────────────────────────────────────────────────


def add_action_arguments(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="只读检查译文库")
    actions.add_argument("--changed", action="store_true", help="列出原文变更（只读）")
    actions.add_argument("--sync", action="store_true", help="新条目补空译文")
    actions.add_argument("--accept-source", action="store_true", help="接受原文变更")
    actions.add_argument("--build", action="store_true", help="生成汉化 FOMOD 与 7z")
    parser.add_argument("--yes", action="store_true", help="配合 --sync 非交互写入")
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")
    return parser


def validate_action_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    if args.yes and not args.sync:
        parser.error("--yes 只能与 --sync 一起使用")
    if not any((args.check, args.changed, args.sync, args.accept_source, args.build)):
        args.check = True


def dispatch(
    project_dir: Path,
    args: argparse.Namespace,
    build_fn: Callable[[dict, Path], int],
    label: str,
) -> int:
    """按动作分派：``--build`` 走 ``build_fn``，其余走 DSD 检查/同步命令。"""
    setup_cli_logging(verbose=args.verbose)
    project_dir = Path(project_dir)
    manifest = load_json(project_dir / "manifest.json")
    dsd_path = project_dir / DSD_FILENAME
    if args.build:
        return build_fn(manifest, dsd_path)
    live = live_entries(manifest)
    if args.changed:
        return dsd_changed_command(live, dsd_path, log, label)
    if args.sync:
        return dsd_sync_command(live, dsd_path, log, assume_yes=args.yes, label=label)
    if args.accept_source:
        return dsd_accept_command(live, dsd_path, log, label)
    return dsd_check_command(live, dsd_path, log, label)


def run_cli(
    project_dir: Path,
    build_fn: Callable[[dict, Path], int],
    *,
    label: str | None = None,
) -> int:
    """项目目录固定的脚本共用的命令行入口。"""
    project_dir = Path(project_dir)
    label = label or project_dir.name
    parser = argparse.ArgumentParser(
        description=f"构建 / 维护 {label} 的 ESP 汉化 FOMOD。"
    )
    add_action_arguments(parser)
    args = parser.parse_args()
    validate_action_args(parser, args)
    return dispatch(project_dir, args, build_fn, label)
