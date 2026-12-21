#!/usr/bin/env python3
"""Build the Provenance - A Race Overhaul zh_CN ESP translation FOMOD.

The original FOMOD layout and dependency flags are mirrored, but every folder
contains only the translated ESP payload. Install the original mod first, then
this translation package on top.

Run ``uv run build_provenance_fomod.py --build``. The builder:
  1. Extracts the upstream archive into a temporary directory.
  2. Builds a disposable xEdit staging directory from base game ESMs, stub
     external masters, and the extracted Provenance ESPs.
  3. Runs one xEdit script that writes the translations from
     ``translations.zh.json`` into the staged ESPs and verifies the counts.
  4. Copies the translated ESPs and Apprentice trait text into the FOMOD output
     tree, writes fomod XML, and creates the final 7z archive.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from config import fomod_archive_path

HERE = Path(__file__).resolve().parent
PROJECT = HERE / "other_translation" / "provenance"
MANIFEST = PROJECT / "manifest.json"
UNITS = PROJECT / "units.json"
TRANSLATIONS = PROJECT / "translations.zh.json"
APP_TRAITS = PROJECT / "app_traits.zh.json"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def find_seven_zip() -> str:
    for cand in (os.environ.get("SEVEN_ZIP"), shutil.which("7z"), shutil.which("7za")):
        if cand and Path(cand).exists():
            return cand
    for cand in (
        r"D:/Scoop/Global/shims/7z.exe",
        r"C:/Program Files/7-Zip/7z.exe",
        r"C:/Program Files (x86)/7-Zip/7z.exe",
    ):
        if Path(cand).exists():
            return cand
    raise SystemExit("找不到 7z；设置 SEVEN_ZIP 环境变量")


def attr(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def write_stub_master(path: Path) -> None:
    hedr = b"HEDR" + struct.pack("<H", 12) + struct.pack("<fII", 1.70, 0, 0x800)
    cnam = b"CNAM" + struct.pack("<H", 5) + b"Dummy"
    data = hedr + cnam
    header = (
        b"TES4"
        + struct.pack("<I", len(data))
        + struct.pack("<I", 0)
        + struct.pack("<I", 0)
        + bytes.fromhex("000000002c000000")
    )
    path.write_bytes(header + data)


def read_plugin_header(path: Path) -> tuple[int, list[str]]:
    b = path.read_bytes()
    size = struct.unpack_from("<I", b, 4)[0]
    flags = struct.unpack_from("<I", b, 8)[0]
    pos, end = 24, 24 + size
    masters: list[str] = []
    while pos + 6 <= end:
        sig = b[pos : pos + 4]
        sz = struct.unpack_from("<H", b, pos + 4)[0]
        data = b[pos + 6 : pos + 6 + sz]
        if sig == b"MAST":
            masters.append(data.rstrip(b"\x00").decode("utf-8", "replace"))
        pos += 6 + sz
    return flags, masters


def prepare_staging(manifest: dict, extracted: Path, stage: Path) -> None:
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    game_data = Path(manifest["game_data"])
    for name in manifest["base_masters"]:
        src = game_data / name
        dst = stage / name
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    for name in manifest["stub_masters"]:
        write_stub_master(stage / name)

    for plugin, folder in manifest["plugins"].items():
        src = extracted / folder / plugin
        if not src.exists():
            raise SystemExit(f"解压目录缺少 {src}")
        shutil.copy2(src, stage / plugin)

    (stage / "plugins.txt").write_text(
        "".join(f"*{name}\n" for name in manifest["load_order"]), encoding="ascii"
    )
    (stage / "Skyrim.ini").write_text(
        "[General]\nsLanguage=ENGLISH\n", encoding="ascii"
    )


def make_import_script(
    manifest: dict, work_dir: Path, trans_file: Path, result_file: Path
) -> Path:
    targets = "|" + "|".join(manifest["plugins"]) + "|"
    script = f"""unit UserScript;

const
  TARGETS = '{targets}';
  TRANSFILE = '{trans_file}';
  RESULTFILE = '{result_file}';

var
  map: TJsonObject;
  seen, matched, mismatch: integer;

function IsTarget(nm: string): boolean;
begin
  Result := Pos('|' + nm + '|', TARGETS) > 0;
end;

procedure Scan(e: IInterface);
var
  i, dt: integer;
  p, expected: string;
begin
  dt := DefType(e);
  if (dt = dtLString) or (dt = dtLenString) then begin
    if GetEditValue(e) <> '' then begin
      Inc(seen);
      p := PathName(e);
      if map.Contains(p) then begin
        expected := map.S[p];
        SetEditValue(e, expected);
        Inc(matched);
        if GetEditValue(e) <> expected then
          Inc(mismatch);
      end;
    end;
  end;
  for i := 0 to Pred(ElementCount(e)) do
    Scan(ElementByIndex(e, i));
end;

function Initialize: integer;
var
  j: TJsonObject;
  arr: TJsonArray;
  i, k: integer;
  f: IInterface;
begin
  map := TJsonObject.Create;
  j := TJsonObject.Create;
  try
    j.LoadFromFile(TRANSFILE);
    arr := j.A['entries'];
    for i := 0 to Pred(arr.Count) do
      map.S[arr.O[i].S['path']] := arr.O[i].S['translation'];
  finally
    j.Free;
  end;
  seen := 0;
  matched := 0;
  mismatch := 0;
  for i := 0 to Pred(FileCount) do begin
    f := FileByIndex(i);
    if IsTarget(GetFileName(f)) then
      for k := 0 to Pred(RecordCount(f)) do
        Scan(RecordByIndex(f, k));
  end;
  Result := 0;
end;

function Finalize: integer;
var
  res: TJsonObject;
begin
  res := TJsonObject.Create;
  res.I['seen'] := seen;
  res.I['matched'] := matched;
  res.I['mismatch'] := mismatch;
  res.SaveToFile(RESULTFILE, False, TEncoding.UTF8, True);
  res.Free;
  map.Free;
  AddMessage('SEEN ' + IntToStr(seen) + ' MATCHED ' + IntToStr(matched) + ' MISMATCH ' + IntToStr(mismatch));
  Result := 0;
end;

end.
"""
    script_path = work_dir / "import_strings.pas"
    script_path.write_text(script, encoding="utf-8")
    return script_path


def write_import_json(units: list[dict], translations: dict, path: Path) -> None:
    values = translations.get("values", {})
    overrides = translations.get("overrides", {})
    entries = []
    missing = []
    for unit in units:
        key = unit["key"]
        if key in overrides:
            translated = overrides[key]
        else:
            translated = values.get(unit["source"])
        if translated is None:
            missing.append(key)
            continue
        entries.append({"path": unit["path"], "translation": translated})
    if missing:
        raise SystemExit(f"缺少 {len(missing)} 条译文，示例：{missing[:5]}")
    path.write_text(
        json.dumps({"entries": entries}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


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
    units = load_json(UNITS)["units"]
    translations = load_json(TRANSLATIONS)
    app_traits = load_json(APP_TRAITS)
    if len({u["key"] for u in units}) != len(units):
        raise SystemExit("units.json 存在重复键")
    missing = [
        u["key"]
        for u in units
        if u["source"] not in translations.get("values", {})
        and u["key"] not in translations.get("overrides", {})
    ]
    if missing:
        raise SystemExit(f"缺少 {len(missing)} 条译文，示例：{missing[:5]}")

    seven = find_seven_zip()
    xedit = Path(manifest["xedit_exe"])
    stage = xedit.parent / "_provenance_build_stage"
    work_dir = xedit.parent / "_provenance_build_work"
    extracted = Path(tempfile.mkdtemp(prefix="provenance_src_"))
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
        prepare_staging(manifest, extracted, stage)
        if work_dir.exists():
            shutil.rmtree(work_dir)
        work_dir.mkdir(parents=True)

        trans_file = work_dir / "translations.json"
        result_file = work_dir / "result.json"
        write_import_json(units, translations, trans_file)
        script = make_import_script(manifest, work_dir, trans_file, result_file)

        args = [
            str(xedit),
            "-sse",
            f"-D:{stage}\\",
            f"-P:{stage}\\plugins.txt",
            f"-I:{stage}\\Skyrim.ini",
            "-cp-trans:utf-8",
            "-autoload",
            "-nobuildrefs",
            f"-script:{script}",
            "-autoexit",
        ]
        proc = subprocess.run(args, check=False)
        if proc.returncode != 0:
            raise SystemExit(f"xEdit 退出码 {proc.returncode}")
        if not result_file.exists():
            raise SystemExit("xEdit 未生成 result.json，检查 SSEScript_log.txt")
        result = load_json(result_file)
        expected = len(units)
        print(
            f"xEdit: seen={result.get('seen')} matched={result.get('matched')} "
            f"mismatch={result.get('mismatch')} expected={expected}"
        )
        if (
            result.get("seen") != expected
            or result.get("matched") != expected
            or result.get("mismatch") != 0
        ):
            raise SystemExit("xEdit 翻译覆盖不完整，终止打包")

        root = Path(manifest["output_fomod"])
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)

        for plugin, folder in manifest["plugins"].items():
            src_orig = extracted / folder / plugin
            src_new = stage / plugin
            if not src_new.exists():
                raise SystemExit(f"staging 缺少输出插件 {plugin}")
            flags_orig, masters_orig = read_plugin_header(src_orig)
            flags_new, masters_new = read_plugin_header(src_new)
            if flags_orig != flags_new or masters_orig != masters_new:
                raise SystemExit(f"{plugin} 头部标记或主文件列表发生变化")
            dst = root / folder / plugin
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_new, dst)

        write_app_traits(extracted, root, app_traits)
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
