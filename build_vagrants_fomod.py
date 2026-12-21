#!/usr/bin/env python3
"""Build the Vagrants - A Bandit Overhaul zh_CN ESP translation FOMOD.

The original FOMOD layout and dependency flags are mirrored, but every folder
contains only the translated ESP payload. Install the original mod first, then
this translation package on top.

Run ``uv run build_vagrants_fomod.py --build``. The builder:
  1. Extracts the upstream archive into a temporary directory.
  2. Builds a disposable xEdit staging directory from base game ESMs, real and
     stub external masters, and the extracted Vagrants ESPs.
  3. Runs one xEdit script that writes the translations from
     ``translations.zh.json`` into the staged ESPs and verifies the counts.
  4. Copies the translated ESPs into the FOMOD output tree, writes fomod XML,
     and creates the final 7z archive.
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
PROJECT = HERE / "other_translation" / "vagrants"
MANIFEST = PROJECT / "manifest.json"
UNITS = PROJECT / "units.json"
TRANSLATIONS = PROJECT / "translations.zh.json"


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
    for name in manifest["base_masters"] + manifest.get("game_masters", []):
        src = game_data / name
        if not src.exists():
            raise SystemExit(f"游戏 Data 缺少 {src}")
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
    main = render_plugin(
        "核心插件（Vagrants - Bandit Overhaul.esp）",
        "汉化版核心插件。请先安装原版 Vagrants - A Bandit Overhaul，再用本汉化覆盖对应 ESP。",
        "main",
        type_required("Required"),
    )

    group_patches = [
        render_plugin(
            "None（不安装）",
            "不安装技能/法术大修补丁的 ESP 汉化。",
            None,
            type_required("Optional"),
        ),
        render_plugin(
            "Mysticism Standalone",
            "Mysticism 补丁汉化（Vagrants - Mysticism Patch.esp）。需要 MysticismMagic.esp；安装 Hand to Hand 时请改用 Simonrim 补丁。",
            "patches/mysticism",
            type_dependency(
                "Optional",
                [
                    ("And", [("file", "HandtoHand.esp")], "NotUsable"),
                    ("And", [("file", "MysticismMagic.esp")], "Recommended"),
                ],
            ),
        ),
        render_plugin(
            "Simonrim",
            "Simonrim 整合补丁汉化（Vagrants - Simonrim.esp）。需要 Hand to Hand 与 Mysticism。",
            "patches/simonrim",
            type_dependency(
                "Optional",
                [
                    (
                        "And",
                        [("file", "MysticismMagic.esp"), ("file", "HandtoHand.esp")],
                        "Recommended",
                    )
                ],
            ),
        ),
        render_plugin(
            "Paths of Empyrean - Lost Grimoire",
            "Paths of Empyrean - Lost Grimoire 整合补丁汉化（Vagrants - PoE - Lost Grimoire Patch.esp）。需要 LostGrimoire.esp 与 PathsOfEmpyrean.esp。",
            "patches/poe",
            type_dependency(
                "Optional",
                [
                    (
                        "And",
                        [("file", "LostGrimoire.esp"), ("file", "PathsOfEmpyrean.esp")],
                        "Recommended",
                    )
                ],
            ),
        ),
    ]

    group_others = [
        render_plugin(
            "Beyond Skyrim Bruma",
            "Bruma 补丁汉化（Vagrants - Bruma Patch.esp）。需要 BSHeartland.esm。",
            "patches/bruma",
            type_dependency(
                "Optional", [("And", [("file", "BSHeartland.esm")], "Recommended")]
            ),
        ),
        render_plugin(
            "Embershard",
            "Embershard 补丁汉化（Vagrants - Embershard Patch.esp）。需要 Embershard.esp。",
            "patches/embershard",
            type_dependency(
                "Optional", [("And", [("file", "Embershard.esp")], "Recommended")]
            ),
        ),
        render_plugin(
            "Skyrim Cut Content Restoration",
            "Skyrim Cut Content Restoration 补丁汉化（Vagrants - Skyrim Cut Content Restoration Patch.esp）。需要 CutContentRestoration.esp。",
            "patches/skyrimcutcontentrestoration",
            type_dependency(
                "Optional",
                [("And", [("file", "CutContentRestoration.esp")], "Recommended")],
            ),
        ),
        render_plugin(
            "Valtheim",
            "Valtheim 补丁汉化（Vagrants - Valtheim Patch.esp）。需要 Valtheim.esp。",
            "patches/valtheim",
            type_dependency(
                "Optional", [("And", [("file", "Valtheim.esp")], "Recommended")]
            ),
        ),
    ]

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
        + render_group("技能与法术大修补丁", "SelectExactlyOne", group_patches)
        + "\n"
        + render_group("其他补丁", "SelectAny", group_others)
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
        "\t<Website>https://www.nexusmods.com/skyrimspecialedition/mods/188917</Website>\n"
        "\t<Description>Vagrants - A Bandit Overhaul 简体中文 ESP 汉化。请先安装原版模组，再用本汉化覆盖对应文件；仅包含有文本改动的插件。</Description>\n"
        "</fomod>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")


def cmd_build(manifest: dict) -> int:
    units = load_json(UNITS)["units"]
    translations = load_json(TRANSLATIONS)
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
    stage = xedit.parent / "_vagrants_build_stage"
    work_dir = xedit.parent / "_vagrants_build_work"
    extracted = Path(tempfile.mkdtemp(prefix="vagrants_src_"))
    try:
        subprocess.run(
            [seven, "x", str(manifest["archive"]), f"-o{extracted}", "-y"],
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
        skip = manifest["untranslated_expected"]
        print(
            f"xEdit: seen={result.get('seen')} matched={result.get('matched')} "
            f"mismatch={result.get('mismatch')} expected={expected} "
            f"(未翻译:{skip})"
        )
        if (
            result.get("matched") != expected
            or result.get("mismatch") != 0
            or result.get("seen") != expected + skip
        ):
            raise SystemExit("xEdit 翻译覆盖不完整，终止打包")

        root = Path(manifest["output_fomod"])
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)

        for plugin, folder in manifest["translated"].items():
            src_orig = extracted / manifest["plugins"][plugin] / plugin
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
