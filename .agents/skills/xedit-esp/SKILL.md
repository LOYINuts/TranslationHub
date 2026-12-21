---
name: xedit-esp
description: Export, translate, and write back embedded strings in Skyrim ESP/ESM/ESL plugins using command-line xEdit Pascal scripts, including carrying an existing translation over to a new upstream version and building a translated-ESP FOMOD. Use for ESP translation, upstream bumps, or any xEdit automation.
---

# xEdit ESP String Workflow

Use headless xEdit (`xTESEdit.exe`) for Skyrim SE plugins. Never automate the
xTranslator GUI: its BatchProcessor has no XML export command (`SaveCurrentXml`
is GUI-only). xEdit can export to JSON and write back strings from the command
line.

## Paths

- xEdit: `F:\games\MO2TOOLS\xEdit\xTESEdit.exe`
- Game data: read `Installed Path` from
  `HKLM:\SOFTWARE\WOW6432Node\Bethesda Softworks\Skyrim Special Edition`, then
  use its `Data` folder for masters (`Skyrim.esm`, `Update.esm`, DLC ESMs).
- Keep helper scripts and temporary JSON in a separate temp directory.

## Safety

- **Never load the original source plugin.** xEdit auto-saves modified plugins
  back to the directory it loaded them from on exit.
- Build a disposable staging directory for every run. If it is on the same
  drive as game data, hardlink the base masters and copy the target ESP.
- Never edit `.esp` files outside the staging directory.
- Names of the plugins, masters, and record layout must stay unchanged. The
  translated plugin must keep ESL/localized flags and its master list.

## Command line

All paths below must be space-free. Do not wrap `-D:` in quotes when it ends
with a backslash.

```powershell
& 'F:\games\MO2TOOLS\xEdit\xTESEdit.exe' -sse `
  -D:<staging>\ `
  -P:<staging>\plugins.txt `
  -I:<staging>\Skyrim.ini `
  -cp-trans:utf-8 `
  -autoload -nobuildrefs `
  -script:<absolute-path-to-script.pas> `
  -autoexit
```

Staging files:

- `plugins.txt`: one plugin per line in load order, base masters first, target
  ESP last. Prefix each enabled line with `*` (`*Skyrim.esm`,
  `*Provenance.esp`); xEdit's `-autoload` ignores lines without `*`. Include
  `Update.esm` if present for normal SSE load order.
- `Skyrim.ini`: minimal file with `[General]` and `sLanguage=ENGLISH`.

`-cp-trans:utf-8` is mandatory. Without it xEdit writes translatable strings
as code page 1252 and Chinese becomes `?????`. Confirm the log line
`Using translatable string encoding: 65001 (UTF-8)`.

Do not use `Process(e)` to filter: xEdit calls it for every loaded record
(~1.18M records for full SSE). Iterate only the target file's records in
`Initialize` instead:

```pascal
for i := 0 to Pred(FileCount) do begin
  f := FileByIndex(i);
  if not SameText(GetFileName(f), TARGET) then Continue;
  for k := 0 to Pred(RecordCount(f)) do
    Scan(RecordByIndex(f, k));
end;
```

This avoids walking `Skyrim.esm` and every other master. For 15 Provenance
plugins with 434 strings, a full rebuild including archive extraction, one
xEdit pass and 7z packing fell from about two minutes to 35 seconds; the
import still reported `seen=434 matched=434 mismatch=0`. The same pattern works
for export. Caveat: `RecordCount`/`RecordByIndex` cover top-level records; if a
target plugin stores strings only inside nested groups (for example cell
children), fall back to `Process(e)` or recurse into the group manually.

## String filter

Only `dtLString` and `dtLenString` are translatable embedded strings. `dtString`
covers `EDID`, model paths, enum names, `MAST`, etc. Also skip empty values,
which xTranslator omits:

```pascal
dt := DefType(e);
if ((dt = dtLString) or (dt = dtLenString)) and (GetEditValue(e) <> '') then ...
```

Record `Signature(e)`, EDID, field `Signature(e)`, `PathName(e)`, and
`GetEditValue(e)` in the export JSON. `TES4:CNAM` and `TES4:SNAM` (author/mod
title) are `dtString` and are not included by this filter; xTranslator shows them
as `Partial="2"`, and they normally need no translation.

Templates:

- `export_strings.pas` — export non-empty translatable strings to JSON.
- `import_strings.pas` — write `translation` values back using exported
  `path` keys.
- `stub_master.py` — write a minimal `TES4`-only stub master.

Copy a template to the temp script directory and replace `TARGET` and the JSON
path constants. `stub_master.py` is for patches whose external master is not
installed: create a stub with that exact filename in staging. Stub files only
exist in staging and must never be shipped.

## Verification

After import, re-export the staged plugin and compare values. Also verify:

- ESL/localized header flags unchanged
- master list unchanged
- record and string counts unchanged after filtering empties
- Chinese round-trips as UTF-8 (no `?????`)

`SSEScript_log.txt` next to `xTESEdit.exe` records load errors, encoding, and
`EXPORTED` / `TRANSLATED` counts.

## 新模组 ESP 汉化 + FOMOD 工作流

照抄 `build_provenance_fomod.py` / `build_vagrants_fomod.py` 和
`other_translation/vagrants/` 三份 JSON，别从零分析。全程只起 2 次 xEdit（导出 1 次、构建 1 次）。

1. **staging**：base ESMs 硬链接自 Data → Data 里有的外部 master 硬链接 → 其余写 stub
   （只放 staging，不打包）→ 插件按 `manifest["plugins"]` 复制。`plugins.txt` 每行 `*名`，
   顺序 `base → 外部 master → 主插件 → 其余按名排序`；**导出和构建用同一顺序**，否则
   `units.json` 的 `path` 失效。
2. **导出与稳定键**：导出每条 `{plugin, rec, edid, field, path, value}`；键用
   `plugin|rec|edid|FULL/SHRT/DNAM`。**不用 FormID**（ESL 光索引 `FE xxx` 随加载顺序变）。
   上游改名时按（rec, 字段, 原文）配对，先确认文本是否真的变了。
3. **范围**：只取 `FULL - Name` / `SHRT - Short Name` / `DNAM - Magic Item Description`；
   `HDPT` 头模名、`VMAD`、`CLAS` 不翻、不进 units。manifest 写
   `untranslated_expected = 总字符串数 − len(units)`，校验
   `matched == len(units)`、`mismatch == 0`、`seen == matched + untranslated_expected`。
4. **复用参考译文**：参考 ESP/DSD 只取 `value` 按稳定键对齐（不管其 FormID/路径）。同原文
   多译文取多数并以 `bdd.tsv` 为准，个别用 `overrides`。缺的用 DSD 术语表 + `bdd.tsv` 补新词。
   `translations.zh.json` = `{"values": {source: 译文}, "overrides": {unit key: 译文}}`。
5. **构建**：复用 `write_stub_master` / `read_plugin_header` / `prepare_staging` /
   `make_import_script` / `write_import_json`。导入 .pas 在 `Initialize` 读
   `entries` 的 `path→translation`，只扫目标插件的 `RecordCount`/`RecordByIndex`（别用
   `Process`），`PathName(e)` 命中就 `SetEditValue` 并回读比对。参数必带 `-cp-trans:utf-8`。
   只打包有译文的插件（`manifest["translated"]`），复制前比对原/新 flags 与 masters；
   写 `fomod/info.xml` + `ModuleConfig.xml`（镜像上游分组/依赖），`7z a -t7z`。
   FOMOD 工作目录在 `F:/archive/FOMOD/<name>`，发布用 7z 统一放
   `<archive_root>/<name>.7z`（`mods.toml` 的 `[upstream] archive_root`，经 `config.fomod_archive_path`）。
6. **小坑**：Pascal 追加用 `AddObject`（`Add` 报 `VarType 276`）；JSON 用
   `TJsonObject.LoadFromFile` / `SaveToFile(F, False, TEncoding.UTF8, True)`；
   临时脚本放独立 temp 用 `uv run python -I` 跑。完成后 `uv run ruff format .` →
   `uv run check_all.py` → 只 add 本次文件 → `git push`。
