#!/usr/bin/env python3
"""xEdit ESP 字符串工作流（所有 ESP 汉化构建脚本共用的唯一实现）。

标准流程：
  1. prepare_staging()：一次性 staging（base/game masters 硬链接、真实前置、
     stub 前置、目标插件），写 plugins.txt 与 Skyrim.ini。
  2. 导出：make_export_script() + run_xedit() → entries → build_units() → units.json。
  3. 译文库：translations.zh.json =
     ``{"values": {原文: 译文}, "overrides": {插件: {原文: 译文}}}``。
  4. 导入：write_import_json() + make_import_script() + run_xedit() → result.json。
  5. 校验：check_import_result()、check_plugin_header()。
  6. 打包：find_seven_zip() 压 7z 到 ``mods.toml`` 的 archive_root。

约定：
  - xEdit 参数固定：-sse -D:<stage>\\ -P:<stage>\\plugins.txt -I:<stage>\\Skyrim.ini
    -cp-trans:utf-8 -autoload -nobuildrefs -script:<abs .pas> -autoexit。
  - Pascal 只遍历目标插件的 RecordCount / RecordByIndex，不用 Process。
  - 只处理非空 dtLString / dtLenString。
  - units 键 ``plugin|rec|ident|field|n``：INFO 的 ident 取 path 里的 FormID
    （INFO 没有 EDID），其余取 EDID；n 为同基出现序号。
  - 导入用的 path 只在当次导出的加载顺序下有效（xEdit 保存会重排子记录），
    不能当长期键；上游更新后先导出重建 units.json。
  - stub 前置只存在于 staging，绝不打包。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path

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


def check_plugin_header(plugin: str, orig: Path, new: Path) -> None:
    """输出插件必须保留原插件的 flags 与 master 列表。"""
    if read_plugin_header(orig) != read_plugin_header(new):
        raise SystemExit(f"{plugin} 头部标记或主文件列表发生变化")


def link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def prepare_staging(
    manifest: dict, stage: Path, plugin_sources: dict[str, Path]
) -> None:
    """建一次性 staging：base/game masters 硬链接、真实前置、stub、目标插件。"""
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    game_data = Path(manifest["game_data"])
    for name in manifest["base_masters"] + manifest.get("game_masters", []):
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

    for plugin, src in plugin_sources.items():
        if not src.exists():
            raise SystemExit(f"目标插件缺失 {src}")
        shutil.copy2(src, stage / plugin)

    (stage / "plugins.txt").write_text(
        "".join(f"*{name}\n" for name in manifest["load_order"]), encoding="ascii"
    )
    (stage / "Skyrim.ini").write_text(
        "[General]\nsLanguage=ENGLISH\n", encoding="ascii"
    )


def target_list(plugins) -> str:
    return "|" + "|".join(plugins) + "|"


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


def make_export_script(plugins, work_dir: Path, out_file: Path) -> Path:
    script = work_dir / "export.pas"
    script.write_text(
        EXPORT_PAS.replace("@TARGETS@", target_list(plugins)).replace(
            "@OUTFILE@", str(out_file)
        ),
        encoding="utf-8",
    )
    return script


def make_import_script(
    plugins, work_dir: Path, trans_file: Path, result_file: Path
) -> Path:
    script = work_dir / "import.pas"
    script.write_text(
        IMPORT_PAS.replace("@TARGETS@", target_list(plugins))
        .replace("@TRANSFILE@", str(trans_file))
        .replace("@RESULTFILE@", str(result_file)),
        encoding="utf-8",
    )
    return script


def unit_ident(rec: str, edid: str, path: str) -> str:
    if rec == "INFO":
        match = re.search(r"\[INFO:([0-9A-Fa-f]{8})\]", path)
        if match:
            return match.group(1).upper()
    return edid


def build_units(entries: list[dict]) -> list[dict]:
    """导出 entries → units；空字段（VMAD 等）不进译文库。"""
    counters: dict[str, int] = {}
    units = []
    for entry in entries:
        if not entry["field"]:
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


def resolve_translation(unit: dict, translations: dict) -> str | None:
    overrides = translations.get("overrides", {}).get(unit["plugin"], {})
    if unit["source"] in overrides:
        return overrides[unit["source"]]
    return translations.get("values", {}).get(unit["source"])


def write_import_json(units: list[dict], translations: dict, path: Path) -> None:
    entries = []
    missing = []
    for unit in units:
        translated = resolve_translation(unit, translations)
        if translated is None:
            missing.append(unit["key"])
            continue
        entries.append({"path": unit["path"], "translation": translated})
    if missing:
        raise SystemExit(f"缺少 {len(missing)} 条译文，示例：{missing[:5]}")
    path.write_text(
        json.dumps({"entries": entries}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def check_import_result(result: dict, expected: int, seen_total: int) -> None:
    """校验 xEdit 回读：matched==units、mismatch==0、seen==全部非空字符串。"""
    if (
        result.get("matched") == expected
        and result.get("mismatch") == 0
        and result.get("seen") == seen_total
    ):
        return
    mismatches = result.get("mismatches") or []
    if isinstance(mismatches, dict):
        mismatches = list(mismatches.values())
    detail = "".join(
        f"\n  回读不一致 {item.get('path')} expected={item.get('expected')!r} "
        f"actual={item.get('actual')!r}"
        for item in mismatches[:10]
    )
    raise SystemExit(
        f"xEdit 译文覆盖不完整：seen={result.get('seen')} "
        f"matched={result.get('matched')} mismatch={result.get('mismatch')} "
        f"expected={expected} seen_expected={seen_total}{detail}"
    )
