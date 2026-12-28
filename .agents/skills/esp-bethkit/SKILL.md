---
name: esp-bethkit
description: Export, translate, and write back embedded strings in Skyrim ESP/ESM/ESL plugins with bethkit (no xEdit), including carrying an existing translation over to a new upstream version and building a translated-ESP FOMOD. Use for ESP translation, upstream bumps, or ESP plugin automation.
---

# bethkit ESP String Workflow

用 `bethkit` 直接解析/写回 Skyrim SE 插件；不需要 xEdit、masters、staging、load order 或 Data 目录。

## 唯一实现：`tools/esp_io.py`

| 函数 | 作用 |
|---|---|
| `extract_dsd_entries(plugins)` | `{插件名: Path}` → DSD 骨架（`string` 空） |
| `load_dsd` / `dsd_key` / `dsd_plugin` / `is_translated` / `entry_status` | 读校验译文库、键、插件名、空译文判断、推导 `status` |
| `dsd_report` / `sync_dsd` / `accept_source_dsd` | 对比 live/stored；新条目补空译文；接受原文变更 |
| `dsd_check_command` / `dsd_changed_command` / `dsd_sync_command` / `dsd_accept_command` | 共用 CLI 实现（`--check`/`--changed`/`--sync`/`--accept-source`） |
| `write_translated_plugin(plugin, src, out_dir, entries)` | 写回译文、`save_bundle`、回读校验、头部校验 |
| `check_import_result(result, expected)` | 要求 `matched == expected` 且 `mismatch == 0` |
| `check_plugin_header` / `pack_7z` / `publish_dir` | 头部校验；临时包替换；暂存目录替换 dest |
| `load_json` / `dump_json` / `find_seven_zip` | 小工具；`find_seven_zip(required=False)` 返回 `None` |

脚本只 import `esp_io`/`fomod_io`，不要复制解析/写回/打包代码；产物先写暂存目录，成功后才 `pack_7z`/`publish_dir`。

## 参考汉化快照

`tools/export_reference.py` 把参考汉化 ESP 导出成 `reference/<dir>.json`（`reference` 字段即参考译文，
键 `form_id`/`type`/`index`/`editor_id` 与 `translations.dsd.json` 对齐），来源配在 `mods.toml`
`[reference.<dir>]`。review 时直接读快照，别每次重新解包参考 ESP；参考更新后重跑即可。

## FOMOD 组装：`tools/fomod_io.py`

`tools/build_<mod>_fomod.py` 只留差异（`PROJECT` 与 `write_module_config`/`write_info` 的布局、文案），
解包/校验/写回/暂存/打包/CLI 都在 `fomod_io.py`：

- XML：`attr` / `type_required` / `type_dependency` / `render_plugin` / `render_group` / `config_xml` / `info_xml`（及 `write_*`）；`render_plugin(files=[(source, priority)] | None, flags=…)`
- 构建：`build_esp_fomod(manifest, dsd_path, layout, write_xml, label, mirror=None)`，`layout` 为 `{插件: 暂存子目录}`，`mirror(folder, stage)` 复制静态树（missives 的 `interface/`）
- 非 ESP 文本同样走 `mirror`：`paths-of-empyrean` 把 `interface/translations`、`files/*_DESC.ini`、SKSE 插件 ini/json 按插件分落到 `plugins/<nnn>/`（CC 补丁 DESC 随补丁插件）
- 源 / CLI：`resolve_sources` / `live_entries`；`run_cli(PROJECT, build, label)`，带 `<dir>` 的 `cc_tweaks` 自 parse 后调 `dispatch`
- manifest 两种：单归档 `archive`+`plugins`；多归档 `archives`+`required`/`optional`（见 `cc_tweaks`）
- 同名插件有多份二进制用 `variants`（每项 `folder`/`stage`，多归档时加 `archive`），共用一套译文，见 `paths-of-empyrean` 的 Spears
- 例外：`tools/build_veldun_ui_fomod.py`（tab/ini/DSD/tween 多文件）与 `tools/build_dialogue_esp.py`（独立对话流程）自建 FOMOD XML，不走 `fomod_io`

## DSD 译文库（`translations.dsd.json`）

DSD 数组，每模块一份，只改 `string`：

```json
{"original": "英文", "string": "中文", "status": "TranslationRequired",
 "form_id": "00045457|FDE Camilla.esp", "type": "INFO NAM1", "index": 1,
 "editor_id": "FDE_Camilla_Dialogue"}
```

- 键 `(form_id, type, index)`；`type` 为 `记录 字段`。
- `index` 对齐 DSD：`QUST NNAM`/`MESG ITXT`/`PERK EPF2`/`PERK EPFD`/`INFO NAM1` 取记录内派生值（目标编号/按钮序号/响应号，由 `esp_io.StringIndexes` 计算），其余类型按同字段出现序号 0 起、单值 `null`（DSD 会忽略这些 index），译文库因此可直接被 DSD 读取；`QUST CNAM` 靠 `original` 匹配，仍用序号。
- `status` 只看 `string` 是否为空（空 → `TranslationRequired`），不参与构建；`original` 由 `--sync`/`--accept-source` 维护。
- `FACT`/`HDPT`/`CLAS`/`EXPL` 不翻也不入库；同类记录按条独立，不按原文合并。

## 约定

- 仅支持非本地化插件，本地化直接 `SystemExit`。
- 原文保留尾部空白并精确匹配；空串/纯空白为缺译；译文等于原文视为保留英文，构建允许、`--check` 仅警告。
- 写回必须 `inline_encoding="utf-8"`（否则 Windows-1252 解码抛 `UnsupportedEditError`）。
- 构建实时枚举原文；`write_translated_plugin` 在写回前拦截缺条目/原文变更/空译文并 `SystemExit`。
- 专名：`bdd-loyi-withlight-1-7.jsonl`（命中即用，即使 packrat 不同）→ `bdd-packrat.jsonl` → 模组 `terms.jsonl`。
- 插件旁 `<插件名去后缀>.cpoverride` 自动采用；`check_plugin_header` 自动执行。

## CLI

对话模组 `tools/build_dialogue_esp.py <dir> <action>`；FOMOD `tools/build_<mod>_fomod.py <action>`；`cc_tweaks`
多模组 `tools/build_cc_tweaks_fomod.py <dir> <action>`。动作互斥，默认 `--check`，`--yes` 仅配 `--sync`，
非 `--changed` 不打印译文值：

- `--check` 缺条目/原文变更/空译文时非零；`--changed` 只读列新旧原文
- `--sync --yes` 新条目补空译文；`--accept-source` 接受新英文保留译文
- `--build` 写回并校验回读；7z 落 `<archive_root>/<name>.7z`，FOMOD 落 `F:/archive/FOMOD/<name>`

## 落地

**A. 对话模组**（`dialogue_mod_translation/<dir>/`）：`manifest.json`（`module`、`version`、
`plugins` 插件→源路径、`output_archive`，可选 `fomod` 块含 `output_dir`/`module_name`/`description`/
`base_folder`/`base_group`/`base_plugin`/`base_description`/`optional[...]`）+ `translations.dsd.json`。
带 `fomod` 时 `--build` 输出 `Base/`+补丁目录+`fomod/` 到 `fomod.output_dir` 再压 7z。

**B. 新模组 FOMOD**（`esp_translation/<mod>/`）：照抄 `vagrants`/`provenance`。脚本只写 `PROJECT`、
`write_module_config`/`write_info`/`write_xml`、`build`（`build_esp_fomod`）、`main`（`run_cli`）；
解包/校验/写回/打包都在 `fomod_io`。manifest：`archive`、`output_fomod`、`plugins`（插件→解压子目录），
部分打包加 `translated`；多归档用 `archives`+`required`/`optional`。

## 排错

- `write_translated_plugin` 报缺条目/原文变更/空译文：`--sync --yes` / `--changed`+`--accept-source` / 补译 `string`。
- 回读不一致由 `check_import_result` 列 rec/field/expected/actual 前 10 条。
- 完成后：`uv run ruff format .` → `uv run tools/check_all.py`（改工具/mods.toml）→ 实跑构建 → 提交并 `git push`。
