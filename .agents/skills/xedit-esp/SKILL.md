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

## 新模组 ESP 汉化 + FOMOD：一次性完整工作流

参考实现：`build_provenance_fomod.py`、`build_vagrants_fomod.py`，数据在
`other_translation/<mod>/`（`manifest.json` / `units.json` / `translations.zh.json`）。
照抄这两个脚本，只改 `PROJECT`、`manifest`、XML 文案。**不要从零分析**：先跑一次
批量导出，再一次性统计缺口，全程只起 2 次 xEdit 进程（导出 1 次、构建 1 次）。

### 1. 解压与 staging（导出、构建必须是同一份 load order）

- 解压档案到独立 temp；`manifest.log[0].json`/`mods.toml` 的 `archive`/上游 7z 路径看项目惯例。
- staging 平铺所有文件：base ESMs 从游戏 Data 硬链接（不行就复制）→ 真实外部 master
  （Data 里有的硬链接，如 ESL master）→ 其余外部 master 写 stub → 各插件从解压目录按
  `manifest["plugins"]` 的 folder 复制。stub 绝不进最终包。
- `plugins.txt` 每行 `*名字`，顺序决定 ESL 光索引（FE xxx）：
  `base → 外部 master（按插件名排序后首次出现顺序）→ 主插件 → 其余插件按名排序`。
  **导出和构建必须用同一顺序**；否则 `units.json` 里的 `path` 对不上。

### 2. 导出锁子键：忽略 FormID / 光索引

- 导出 JSON 每条 `{plugin, rec, edid, field, path, value}`（`edid` 是记录行的
  `[表单ID]` 前标签；`field` 取 `tail[-1]`）。
- **稳定键 = `plugin|rec|edid|field`**（`field` 用 `FULL`/`SHRT`/`DNAM` 短码）。
  不要用 FormID：ESL/ESL 化插件换加载顺序或单独加载时，FormID 前缀 `FE xxx` 会变
  （参考 ESP 单独加载是 `FE000800`，实际 15 插件加载是 `FE001800`）。
- 上游改名（如 HDPT `00KLH_MaleHeadOrc` → `Ivy_MaleHeadOrc`）时，新旧键匹配不上，
  但原文 `value` 相同：按（rec, 字段, 原文）配对即可；先确认文本内容是否真的变了。

### 3. 哪些翻、哪些不翻

- 可翻译字段只取 `FULL - Name`、`SHRT - Short Name`、`DNAM - Magic Item Description`。
- **默认不翻**：`HDPT`（头模内部网格名，如 `MaleHeadOrc`）、`VMAD`（ScriptName /
  propertyName，根本不在可翻译字段里）、`CLAS` 职业名——用户明确要求时跳过；
  这些不算 unit，导入脚本不碰它们。
- `seen`（导入时扫描到的非空字符串）必然大于 `matched`（unit 数）；在 manifest 写
  `untranslated_expected`（= 总字符串数 − len(units)），校验
  `seen == matched + untranslated_expected`。

### 4. 复用参考译文（参考 ESP / dsd）

- 参考 ESP 导出时单独加载，但只取 `value`，按（plugin, rec, edid, field）对齐；
  参考 ESP 与目标同名插件即可；不必关心它的路径/FormID。
- 同一原文多种译文：用多数票（并在 `bdd.tsv` 对得上的为准）；参考 ESP 里个别
  异常（如 Reaver Lord 模板被译成别的兵种名）按多数/bdd 修正；需要保留原始
  逐条差异时用 `translations.zh.json` 的 `overrides`（键是 unit key）。
- 补丁只有部分有参考：其余用 DSD 术语表（原始→译文，多数票）+ 人工补 25 条左右
  新词，对照 `bdd.tsv`（`rg -N` 查专名）。参考 ESP 里保持英文的字段尊重原样。
- `translations.zh.json` = `{"values": {source: 译文}, "overrides": {...}}`；
  `units.json` = `{"module","version","units":[{key,plugin,rec,edid,field,path,source}]}`。
  校验：无重复 key、每个 unit 的 source 有译文。

### 5. 构建脚本（照 provenance）

复用 `write_stub_master`、`read_plugin_header`、`prepare_staging`、
`make_import_script`、`write_import_json`；去掉 app_traits 等无关步骤：

- `make_import_script` 生成一次性 .pas：在 `Initialize` 里把 entries 的
  `path→translation` 读进 `TJsonObject`，只扫描 `manifest["plugins"]` 目标文件的
  `RecordCount`/`RecordByIndex`（别用 `Process`）；对每个非空 `dtLString`/`dtLenString`
  若 `PathName(e)` 在 map 里就 `SetEditValue` 并回读比对，输出 seen/matched/mismatch。
- xEdit 参数固定带 `-cp-trans:utf-8`；staging 放 xEdit 同目录的 `_<mod>_build_stage`，
  结束后 finally 清掉 stage/work/extracted。
- 通过条件：`matched == len(units)`、`mismatch == 0`、
  `seen == matched + manifest["untranslated_expected"]`。
- 输出：只复制有译文的插件（`manifest["translated"]` 映射 plugin→输出文件夹），
  `translated` 里的未翻译插件不要打包；复制前用 `read_plugin_header` 比对原/新
  flags 与 masters 必须一致。写 `fomod/info.xml` + `ModuleConfig.xml`（结构镜像上游
  分组与 `fileDependency` 依赖，SelectExactlyOne/SelectAny），最后 `7z a -t7z`。
- 产物目录 `output_fomod` 在 `F:/archive/FOMOD/<name>`，先删旧目录再生成。

### 6. Pascal/JSON 小坑

- 数组追加用 `AddObject`（`Add` 会报 `VarType 276 is not supported`）。
- 读写 JSON：`j := TJsonObject.Create; j.LoadFromFile(F); arr := j.A['entries'];
  arr.O[i].S['path']; res.SaveToFile(F, False, TEncoding.UTF8, True);`
- 临时脚本放独立 temp 目录，用 `uv run python -I` 跑；不要把脚本/译文中间文件放模组目录。
- 完成后：`uv run ruff format .` → `uv run check_all.py` 全量门禁 → 只 `git add` 本次
  文件 → `git push`。
