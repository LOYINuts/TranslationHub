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
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from config import repo_root, setup_cli_logging

log = logging.getLogger(__name__)
ROOT = Path(repo_root())
MODULES = ROOT / "dialogue_mod_translation"

EXPORT_PAS = r"""unit UserScript;

const
  TARGETS = '@TARGETS@';
  OUTFILE = '@OUTFILE@';

var
  root: TJsonObject;
  arr: TJsonArray;
  cnt: integer;

function IsTarget(nm: string): boolean;
begin
  Result := Pos('|' + nm + '|', TARGETS) > 0;
end;

procedure Scan(e: IInterface; plugin, recSig, recEdid: string);
var
  i: integer;
  item: TJsonObject;
  dt: integer;
  val: string;
begin
  dt := DefType(e);
  if (dt = dtLString) or (dt = dtLenString) then begin
    val := GetEditValue(e);
    if val <> '' then begin
      item := arr.AddObject;
      item.S['plugin'] := plugin;
      item.S['rec'] := recSig;
      item.S['edid'] := recEdid;
      item.S['field'] := Signature(e);
      item.S['path'] := PathName(e);
      item.S['value'] := val;
      Inc(cnt);
    end;
  end;
  for i := 0 to Pred(ElementCount(e)) do
    Scan(ElementByIndex(e, i), plugin, recSig, recEdid);
end;

function Initialize: integer;
var
  i, k: integer;
  f, e: IInterface;
  recEdid, pn: string;
  edidElem: IInterface;
begin
  root := TJsonObject.Create;
  arr := root.A['entries'];
  cnt := 0;
  for i := 0 to Pred(FileCount) do begin
    f := FileByIndex(i);
    pn := GetFileName(f);
    if not IsTarget(pn) then Continue;
    for k := 0 to Pred(RecordCount(f)) do begin
      e := RecordByIndex(f, k);
      recEdid := '';
      edidElem := ElementBySignature(e, 'EDID');
      if edidElem <> nil then
        recEdid := GetEditValue(edidElem);
      Scan(e, pn, Signature(e), recEdid);
    end;
  end;
  Result := 0;
end;

function Finalize: integer;
begin
  root.I['count'] := cnt;
  root.SaveToFile(OUTFILE, False, TEncoding.UTF8, True);
  root.Free;
  AddMessage('EXPORTED ' + IntToStr(cnt));
  Result := 0;
end;

end.
"""

IMPORT_PAS = r"""unit UserScript;

const
  TARGETS = '@TARGETS@';
  TRANSFILE = '@TRANSFILE@';
  RESULTFILE = '@RESULTFILE@';

var
  map: TJsonObject;
  res: TJsonObject;
  bad: TJsonArray;
  seen, matched, mismatch: integer;

function IsTarget(nm: string): boolean;
begin
  Result := Pos('|' + nm + '|', TARGETS) > 0;
end;

procedure Scan(e: IInterface);
var
  i, dt: integer;
  p, expected: string;
  item: TJsonObject;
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
        if GetEditValue(e) <> expected then begin
          Inc(mismatch);
          item := bad.AddObject;
          item.S['path'] := p;
          item.S['expected'] := expected;
          item.S['actual'] := GetEditValue(e);
        end;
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
  res := TJsonObject.Create;
  bad := res.A['mismatches'];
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
begin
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


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, data) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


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


def link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def prepare_staging(manifest: dict, stage: Path) -> None:
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    game_data = Path(manifest["game_data"])
    for name in manifest["base_masters"]:
        src = game_data / name
        if not src.exists():
            raise SystemExit(f"游戏 Data 缺少 {src}")
        link_or_copy(src, stage / name)
    for name, raw in manifest.get("real_masters", {}).items():
        src = Path(raw)
        if not src.exists():
            raise SystemExit(f"真实前置缺失 {src}")
        link_or_copy(src, stage / name)
    for name in manifest.get("stub_masters", []):
        write_stub_master(stage / name)

    for plugin, raw in manifest["plugins"].items():
        src = Path(raw)
        if not src.exists():
            raise SystemExit(f"英文源缺失 {src}")
        shutil.copy2(src, stage / plugin)

    (stage / "plugins.txt").write_text(
        "".join(f"*{name}\n" for name in manifest["load_order"]), encoding="ascii"
    )
    (stage / "Skyrim.ini").write_text(
        "[General]\nsLanguage=ENGLISH\n", encoding="ascii"
    )


def target_list(manifest: dict) -> str:
    return "|" + "|".join(manifest["plugins"]) + "|"


def run_xedit(manifest: dict, stage: Path, script: Path) -> None:
    args = [
        manifest["xedit_exe"],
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


def unit_ident(rec: str, edid: str, path: str) -> str:
    if rec == "INFO":
        match = re.search(r"\[INFO:([0-9A-Fa-f]{8})\]", path)
        if match:
            return match.group(1).upper()
    return edid


def build_units(entries: list[dict]) -> list[dict]:
    counters: dict[str, int] = {}
    units = []
    for entry in entries:
        if not entry["field"]:
            # VMAD 脚本属性等非文本字段，不进入译文库
            continue
        base = "|".join(
            (
                entry["plugin"],
                entry["rec"],
                unit_ident(entry["rec"], entry["edid"], entry["path"]),
                entry["field"],
            )
        )
        n = counters.get(base, 0)
        counters[base] = n + 1
        units.append(
            {
                "key": f"{base}|{n}",
                "plugin": entry["plugin"],
                "rec": entry["rec"],
                "edid": entry["edid"],
                "field": entry["field"],
                "path": entry["path"],
                "source": entry["value"],
            }
        )
    return units


def export_strings(
    manifest: dict, module: str, work_dir: Path
) -> tuple[list[dict], int]:
    xedit = Path(manifest["xedit_exe"])
    stage = xedit.parent / f"_{module}_export_stage"
    out_json = work_dir / "export.json"
    script = work_dir / "export.pas"
    try:
        prepare_staging(manifest, stage)
        script.write_text(
            EXPORT_PAS.replace("@TARGETS@", target_list(manifest)).replace(
                "@OUTFILE@", str(out_json)
            ),
            encoding="utf-8",
        )
        run_xedit(manifest, stage, script)
        if not out_json.exists():
            raise SystemExit("xEdit 未生成 export.json，检查 SSEScript_log.txt")
        data = load_json(out_json)
        return data["entries"], int(data["count"])
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def resolve(unit: dict, translations: dict) -> str | None:
    overrides = translations.get("overrides", {}).get(unit["plugin"], {})
    if unit["source"] in overrides:
        return overrides[unit["source"]]
    return translations.get("values", {}).get(unit["source"])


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
    pending = [unit for unit in units if resolve(unit, translations) is None]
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


def write_import_json(units: list[dict], translations: dict, path: Path) -> None:
    entries = []
    for unit in units:
        translated = resolve(unit, translations)
        if translated is None:
            raise SystemExit(f"缺少译文：{unit['key']}")
        entries.append({"path": unit["path"], "translation": translated})
    path.write_text(
        json.dumps({"entries": entries}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def cmd_build(module_dir: Path, manifest: dict, module: str) -> int:
    units_data = load_json(module_dir / "units.json")
    units = units_data["units"]
    translations = load_json(module_dir / "translations.zh.json")

    missing = [unit for unit in units if resolve(unit, translations) is None]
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
        prepare_staging(manifest, stage)

        trans_file = work_dir / "translations.json"
        result_file = work_dir / "result.json"
        write_import_json(units, translations, trans_file)
        script = work_dir / "import.pas"
        script.write_text(
            IMPORT_PAS.replace("@TARGETS@", target_list(manifest))
            .replace("@TRANSFILE@", str(trans_file))
            .replace("@RESULTFILE@", str(result_file)),
            encoding="utf-8",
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
        if (
            result.get("matched") != expected
            or result.get("mismatch") != 0
            or result.get("seen") != total
        ):
            mismatches = result.get("mismatches") or []
            if isinstance(mismatches, dict):
                mismatches = list(mismatches.values())
            for item in mismatches[:10]:
                log.error(
                    "[构建] %s: 回读不一致 %s expected=%r actual=%r",
                    module,
                    item.get("path"),
                    item.get("expected"),
                    item.get("actual"),
                )
            raise SystemExit("xEdit 译文覆盖不完整，终止打包")

        for plugin in manifest["plugins"]:
            src_new = stage / plugin
            if not src_new.exists():
                raise SystemExit(f"staging 缺少输出插件 {plugin}")
            flags_orig, masters_orig = read_plugin_header(
                Path(manifest["plugins"][plugin])
            )
            flags_new, masters_new = read_plugin_header(src_new)
            if flags_orig != flags_new or masters_orig != masters_new:
                raise SystemExit(f"{plugin} 头部标记或主文件列表发生变化")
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
