---
name: esp-bethkit
description: Export, translate, and write back embedded strings in Skyrim ESP/ESM/ESL plugins with bethkit (no xEdit), including carrying an existing translation over to a new upstream version and building a translated-ESP FOMOD. Use for ESP translation, upstream bumps, or ESP plugin automation.
---

# bethkit ESP String Workflow

用 PyPI 的 `bethkit` 直接解析/写回 Skyrim SE 插件；不再启动 xEdit，也不需要
masters、staging、load order 或游戏 Data 目录。

## 唯一实现：`esp_io.py`

| 函数 | 作用 |
|---|---|
| `extract_units(plugins)` | `plugins: {插件名: Path}` → `(units, total)`；unit 含 `key/plugin/rec/edid/field/source` |
| `resolve_translation(unit, translations)` | 按 `overrides[插件][原文]` → `values[原文]` 取译文 |
| `write_translated_plugin(plugin, src, out_dir, units, translations)` | 写回译文、`save_bundle` 到 `out_dir/plugin`、回读校验、校验插件头 |
| `check_import_result(result, expected)` | 要求 `matched == expected` 且 `mismatch == 0` |
| `check_plugin_header(plugin, orig, new)` | 确认 flags 与 masters 未变 |
| `pack_7z(seven, source, archive, *names)` | 压 7z；先写临时包再 `os.replace`，失败不毁旧包 |
| `publish_dir(stage, dest)` | 构建完成后用暂存目录替换 dest，失败不毁旧产物 |
| `load_json` / `dump_json` / `find_seven_zip` | 通用小工具；`find_seven_zip(required=False)` 找不到返回 `None` |

构建脚本只 import `esp_io`，**不要在脚本里复制解析/写回代码**；缺能力就扩展 `esp_io.py`。
构建顺序：全部产物先写到临时暂存目录，成功后才 `pack_7z` / `publish_dir` 落到最终位置，
**不要先删旧 FOMOD/7z 再构建**（中途失败会毁掉上一份好产物）。

## 约定

- 只支持非本地化插件（`is_localized=False`）；本地化插件有外部 `.strings` 表，
  `esp_io` 直接 `SystemExit`。
- 只翻非空文本；`HDPT` / `CLAS` 不翻（`IGNORED_RECORDS`；VMAD 不在 bethkit 的
  schema 文本枚举里，无需处理）。
- 原文保留原始尾部空白（尾部空格可能有语义，如 Provenance 的 MGEF 文本）；查译文先精确
  匹配，再回退 `rstrip()`（旧 xEdit units 去掉过尾部空白）；units 对齐比较也按 `rstrip()`。
  空串/纯空白一律视为未译（回读会跳过空串，提前报「缺少译文」而非「回读不一致」）。
- 写回中文必须 `inline_encoding="utf-8"`：bethkit 把内联字符串按 Windows-1252 解码，
  直接 `replace` 中文会抛 `UnsupportedEditError`（对齐旧流程 `-cp-trans:utf-8`）。
- `units` 键：`插件|记录|ident|字段|n`。`INFO` 的 ident 用 bethkit `form_id:08X`，其余用
  EDID；`n` 为同基出现序号（0 起）。构建按 `插件 + 原文` 查译文，重导后键顺序变化
  不影响已有译文；不用 xEdit `path` 当键。旧 xEdit 时代的 `units.json` 带 `path` 字段且
  键序不同，首次重导会重排键并去掉 `path`（正常）；只要原文多重集不变，译文无需改动。
  重导前先比对旧/新原文多重集，确认无上游漂移再写回。
- 译文库：`translations.zh.json` =
  `{"values": {原文: 译文}, "overrides": {插件: {原文: 译文}}}`。同原文不同插件译法用
  `overrides`。专名查全局表：先 `withlight-bdd.tsv`（只读；命中即用其译法，即使 packrat
  不同也不用后者），无命中再查 `packrat-bdd.jsonl`，最后才看模组 `terms.tsv`。
- `write_translated_plugin` 会校验 `units.json` 的原文多重集与当前插件一致；上游改文案
  会报「units.json 与上游插件原文不一致」，先重导 units。
- 插件旁有 `<插件名去后缀>.cpoverride` 时 bethkit 自动采用（SSE-AT 约定）。
- 插件头校验 `check_plugin_header` 在保存后自动执行；bethkit 无改动保存与原始插件逐字节一致。

## 落地流程（二选一）

**A. 对话模组直接覆盖 ESP**（`dialogue_mod_translation/<dir>/`）：

- `manifest.json`：`module`、`version`、`plugins`（插件→源 ESP 路径）、`output_archive`，
  可选 `fomod` 块（`output_dir`、`module_name`、`description`、`base_folder`、`base_group`、
  `base_plugin`、`base_description`、`optional[{folder, plugin, group, name, description, dependency}]`）。
  不需要 xEdit 路径、masters 或 load order。
- `units.json`、`translations.zh.json`、`pending.json`。

```bash
uv run build_dialogue_esp.py <dir> --refresh   # 重导原文 → units.json + pending.json
uv run build_dialogue_esp.py <dir> --build     # 写回译文、校验回读 → output_archive 的 7z
uv run build_dialogue_esp.py <dir>             # refresh 后 build
```

更新：`--refresh` → 按 `pending.json` 把新原文补译进 `translations.zh.json` 的
`values`（同原文不同插件译法用 `overrides`）→ `--build`。带 `fomod` 时 `--build` 把本体放
`Base/`、补丁放各自目录并生成 `fomod/` XML 到 `fomod.output_dir` 再压 7z。

**B. 新模组 ESP 汉化 + FOMOD**（`other_translation/<mod>/`）：

照抄 `vagrants` / `provenance`（`manifest.json`、`units.json`、`translations.zh.json`），
构建脚本 `build_<mod>_fomod.py`。

- manifest：`archive`、`output_fomod`、`plugins`（插件→解压后子目录）；只打包部分插件时
  另写 `translated`（插件→输出目录）。不再需要 `xedit_exe` / `game_data` / masters /
  `load_order` / `untranslated_expected`。
- 导出原文：解压上游后调用
  `extract_units({p: extracted / folder / p for p, folder in manifest["plugins"].items()})`，
  写成 `{"module", "version", "strings_total", "units"}` 结构。
- 构建：`write_translated_plugin` 写回每个插件，`check_import_result` 校验后复制到暂存目录；
  `write_info` / `write_module_config` 生成 XML；`pack_7z` 压到
  `config.fomod_archive_path(manifest["output_fomod"])`（`<archive_root>/<name>.7z`），
  最后 `publish_dir` 才替换 `output_fomod`。
- 合并参考译文（ESP/DSD 只按原文取 `value`，同原文多译文取多数，并以
  `withlight-bdd.tsv` / `packrat-bdd.jsonl` 为准）。

## 排错

- `UnsupportedEditError`：确认 `replace(..., inline_encoding="utf-8")` 且插件非本地化。
- 「units.json 与上游插件原文不一致」：上游文案变了，先重导 units 并补译。
- 回读不一致会由 `check_import_result` 列出 rec/field/expected/actual 前 10 条。
- 完成后：`uv run ruff format .` → `uv run check_all.py`（改了工具或 `mods.toml` 时）→
  实跑对应构建脚本 → 提交并 `git push`。
