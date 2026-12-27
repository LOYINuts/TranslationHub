#!/usr/bin/env python3
"""Build the Paths of Empyrean and official Patch Hub zh_CN ESP FOMODs.

用法：
    uv run tools/build_paths_of_empyrean_fomod.py <dir> [--check|--changed|
        --sync --yes|--accept-source|--build]

``<dir>`` 为 ``esp_translation/`` 下的 ``paths-of-empyrean`` 或
``paths-of-empyrean-patches``。脚本读取 manifest 中的 ``fomod_steps`` 生成
与原版一致的安装分组和文件依赖；解包、校验、写回和打包由 ``fomod_io`` 完成。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import fomod_io

ROOT = Path(__file__).resolve().parent.parent
CORE_PLUGIN = "PathsOfEmpyrean.esp"

# files/ 下这些 DESC 跟着对应补丁插件走，其余文件（含 SKSE/）跟着核心插件走。
PATCH_FILES = {
    "PoE-CCAdvancedCrossbows-Patch_DESC.ini": "PoE-CCAdvancedCrossbows-Patch.esp",
    "PoE-CCExpandedCrossbowPack-Patch_DESC.ini": "PoE-CCExpandedCrossbowPack-Patch.esp",
}


def layout_for(manifest: dict) -> dict[str, str]:
    return {
        plugin: f"plugins/{index:03d}"
        for index, plugin in enumerate(manifest["plugins"])
    }


def write_module_config(root: Path, manifest: dict) -> None:
    layout = layout_for(manifest)
    groups: list[str] = []
    for step in manifest["fomod_steps"]:
        for group in step["groups"]:
            plugins: list[str] = []
            for item in group["plugins"]:
                plugin = item["plugin"]
                stage = item.get("stage", layout[plugin])
                requires = item.get("requires", [])
                if requires:
                    descriptor = fomod_io.type_dependency(
                        "Optional",
                        [
                            (
                                "And",
                                [("file", filename) for filename in requires],
                                "Recommended",
                            )
                        ],
                    )
                elif group["type"] == "SelectAll":
                    descriptor = fomod_io.type_required("Required")
                else:
                    descriptor = fomod_io.type_required("Optional")
                prefix = item.get("description_note", "")
                description = f"{prefix}汉化版插件（{plugin}）。"
                if requires:
                    description += "需要已安装：" + "、".join(requires) + "。"
                plugins.append(
                    fomod_io.render_plugin(
                        item["name"],
                        description,
                        [(stage, 0)],
                        descriptor,
                    )
                )
            groups.append(fomod_io.render_group(group["name"], group["type"], plugins))
    fomod_io.write_config(
        root,
        manifest["module_name"],
        "安装汉化 ESP",
        groups,
    )


def write_info(root: Path, manifest: dict) -> None:
    fomod_io.write_info(
        root,
        manifest["display_name"],
        manifest["version"],
        website=(
            "https://www.nexusmods.com/skyrimspecialedition/mods/"
            f"{manifest['nexus_id']}"
        ),
        description=manifest["description"],
    )


def write_xml(stage: Path, manifest: dict) -> None:
    write_module_config(stage, manifest)
    write_info(stage, manifest)


def make_mirror(project: Path, manifest: dict):
    interface = project / "interface"
    files = project / "files"
    if not interface.is_dir() and not files.is_dir():
        return None

    core_folder = layout_for(manifest)[CORE_PLUGIN]
    layout = layout_for(manifest)

    def mirror(folder: str, stage: Path) -> None:
        dest_root = stage / folder
        if folder == core_folder and interface.is_dir():
            for src in interface.rglob("*"):
                if not src.is_file():
                    continue
                dest = dest_root / src.relative_to(project)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
            translations = dest_root / "interface" / "translations"
            if translations.is_dir():
                for text in translations.iterdir():
                    for suffix, other_suffix in (
                        ("_english.txt", "_chinese.txt"),
                        ("_chinese.txt", "_english.txt"),
                    ):
                        if text.name.endswith(suffix):
                            pair = text.with_name(
                                text.name[: -len(suffix)] + other_suffix
                            )
                            if not pair.exists():
                                shutil.copy2(text, pair)
                            break
        if not files.is_dir():
            return
        for src in files.rglob("*"):
            if not src.is_file():
                continue
            rel = src.relative_to(files).as_posix()
            owner = PATCH_FILES.get(rel)
            if owner is None:
                if folder != core_folder:
                    continue
            elif layout.get(owner) != folder:
                continue
            dest = dest_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

    return mirror


def build(manifest: dict, dsd_path: Path) -> int:
    project = dsd_path.parent
    return fomod_io.build_esp_fomod(
        manifest,
        dsd_path,
        layout_for(manifest),
        write_xml,
        label="paths-of-empyrean",
        mirror=make_mirror(project, manifest),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dir", help="esp_translation 下的模组目录名")
    fomod_io.add_action_arguments(parser)
    args = parser.parse_args()
    fomod_io.validate_action_args(parser, args)
    project = ROOT / "esp_translation" / args.dir
    return fomod_io.dispatch(project, args, build, args.dir)


if __name__ == "__main__":
    sys.exit(main())
