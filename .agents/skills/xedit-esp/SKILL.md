---
name: xedit-esp
description: Export, translate, and write back embedded strings in Skyrim ESP/ESM/ESL plugins using command-line xEdit Pascal scripts, including carrying an existing translation over to a new upstream version and building a translated-ESP FOMOD. Use for ESP translation, upstream bumps, or any xEdit automation.
---

# xEdit ESP String Workflow

Use headless xEdit (`xTESEdit.exe`) for Skyrim SE plugins. Never automate the
xTranslator GUI: its BatchProcessor has no XML export command (`SaveCurrentXml`
is GUI-only).

## 唯一实现：`xedit_esp.py`

所有 xEdit 管道（staging、Pascal 导出/导入模板、参数、回读校验、7z 查找）都在仓库根的
`xedit_esp.py`，构建脚本只 import，**不要在脚本里复制粘贴 xEdit 代码**；缺能力就扩展
`xedit_esp.py`。

| 函数 | 作用 |
|---|---|
| `prepare_staging(manifest, stage, plugin_sources)` | base/game masters 硬链接、真实前置、stub（`.get` 可选）、目标插件、`plugins.txt`、`Skyrim.ini` |
| `make_export_script` / `make_import_script` / `run_xedit` | 写 `.pas` 并以固定参数跑 xEdit |
| `build_units(entries)` | 导出 entries → units，跳过空字段 |
| `resolve_translation` / `write_import_json` | 按 `overrides[插件][原文]` → `values[原文]` 取译文，生成导入 JSON |
| `check_import_result` / `check_plugin_header` | 校验 matched/mismatch/seen 与插件 flags/masters |
| `load_json` / `dump_json` / `find_seven_zip` | 通用小工具 |

固定参数：`-sse -D:<stage>\ -P:<stage>\plugins.txt -I:<stage>\Skyrim.ini
-cp-trans:utf-8 -autoload -nobuildrefs -script:<abs .pas> -autoexit`。
`-cp-trans:utf-8` 必带，否则中文变 `?????`。

## 约定

- **只用 staging**：xEdit 退出时会自动保存修改过的插件，绝不加载原插件或真实 Data。
  stub 前置只存在于 staging，绝不打包。输出前用 `check_plugin_header` 确认 flags 与 masters 未变。
- **Pascal 只遍历目标插件**：`FileCount`/`FileByIndex` + `RecordCount`/`RecordByIndex`，不用
  `Process`（会走遍 118 万条冰霜天际记录，慢且卡）。注意 `RecordCount` 只覆盖顶层记录，
  目标插件若有嵌套组内文本需自行递归组。
- **只翻非空 `dtLString` / `dtLenString`**：`dtString` 是 EDID/模型路径/枚举名。
  `HDPT`、`VMAD`、`CLAS` 不翻。
- **units 键**：`插件|rec|ident|field|n`。`ident`：`INFO` 取 path 里的 `[INFO:XXXXXXXX]`
  FormID（INFO 无 EDID），其余取 EDID；`n` 为同基出现序号（0 起）。不用裸 FormID
  （ESL 的 `FE xxx` 随加载顺序变）。
- **译文库**：`translations.zh.json` = `{"values": {原文: 译文}, "overrides": {插件: {原文: 译文}}}`。
  同原文不同插件译法用 `overrides`。专名查全局表：先 `withlight-bdd.tsv`（原 `bdd.tsv`，只读；
  命中即用其译法，即使 `packrat-bdd.jsonl` 不同也不用后者），无命中再查 packrat，最后才看模组 `terms.tsv`。
- **path 只在当次导出/构建的加载顺序下有效**（xEdit 保存会重排子记录），不能当长期键；
  上游更新后重导重建 units.json。
- **Pascal 小坑**：JSON 追加用 `AddObject`（`Add` 报 `VarType 276`）；用
  `TJsonObject.LoadFromFile` / `SaveToFile(F, False, TEncoding.UTF8, True)`（带 BOM）。
  临时脚本放独立 temp 目录，用 `uv run python -I` 跑，避免 cwd 污染。

## 落地流程（二选一）

**A. 对话模组直接覆盖 ESP**（`dialogue_mod_translation/<dir>/`，无 FOMOD）：
`manifest.json`（`module`、`plugins` 插件→源 ESP 路径、`load_order`、`output_archive`）、
`units.json`、`translations.zh.json`、`pending.json`。

```bash
uv run build_dialogue_esp.py <dir> --refresh   # 重导原文 → units.json + pending.json
uv run build_dialogue_esp.py <dir> --build     # 写回译文、校验、打包到 output_archive
```

更新：`--refresh` → 按 `pending.json` 补译进 `values`/`overrides` → `--build`。
带可选补丁（如 Auri patch）的模块在 manifest 写 `fomod` 块：`output_dir`、`module_name`、
`description`、`base_folder`、`base_group`、`base_plugin`、`base_description`、
`optional[{folder, plugin, group, name, description, dependency}]`。`--build` 把本体放
`Base/`、补丁放各自目录并生成 `fomod/` XML，补丁按 `dependency` 自动推荐；补丁外部前置
写 `real_masters` 并加进 `load_order`。

**B. 新模组 ESP 汉化 + FOMOD**（`other_translation/<mod>/`）：
照抄 `vagrants` / `provenance`（三份 JSON：`manifest.json`、`units.json`、
`translations.zh.json`），构建脚本 `build_<mod>_fomod.py`。
全程只起 2 次 xEdit（导出 1 次、构建 1 次）：

1. 解压上游压缩包到临时目录，`prepare_staging`，导出 → `build_units` → `units.json`。
2. 合并参考译文（ESP/DSD 只按原文取 `value`，同原文多译文取多数，并以 `withlight-bdd.tsv` / `packrat-bdd.jsonl` 为准）。
3. manifest 写 `untranslated_expected = 总字符串数 − len(units)`；构建校验
   `check_import_result(result, len(units), len(units) + untranslated_expected)`。
   manifest 还需 `plugins`（插件→解压后子目录）、`translated`（只打包有译文的插件）、
   `load_order`、`archive`、`output_fomod`、`xedit_exe`、`game_data`、`base_masters`
   （外部前置分 `game_masters` / `real_masters` / `stub_masters`）。
4. 写 `fomod/info.xml` + `ModuleConfig.xml`（镜像上游分组与依赖）。FOMOD 工作目录
   `F:/archive/FOMOD/<name>`，发布压缩包统一放 `<archive_root>/<name>.7z`
   （`mods.toml` 的 `[upstream] archive_root`，用 `config.fomod_archive_path()`）。

## 排错

- `SSEScript_log.txt` 在 `xTESEdit.exe` 旁边，看加载错误、编码、`EXPORTED` / `SEEN` 计数。
- 回读不一致会由 `check_import_result` 列出 path/expected/actual 前 10 条。
- 完成后：`uv run ruff format .` → `uv run check_all.py`（改了工具或 `mods.toml` 时）→
  构建脚本本身不在门禁内，改动了要实跑一次对应 build → 提交并 `git push`。
