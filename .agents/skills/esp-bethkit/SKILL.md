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
| `extract_dsd_entries(plugins)` | `plugins: {插件名: Path}` → DSD 条目骨架（`string` 为空，按插件顺序） |
| `load_dsd(path, missing_ok=False)` | 读取并校验 DSD 译文库（数组、字段、唯一键） |
| `dsd_key` / `dsd_plugin` / `is_translated` / `entry_status` | 键 `(form_id, type, index)`、取插件名、空译文判断、推导 `status` |
| `dsd_report(live, stored)` | 对比实时原文与译文库，返回 `missing/extra/changed/untranslated/equal` 与映射 |
| `sync_dsd(stored, live)` / `accept_source_dsd(stored, live)` | 新条目补空译文 / 接受原文变更（保留译文） |
| `extract_archive_entries(archive, plugin_folders)` | 解压上游 7z 后枚举 DSD 条目（供 FOMOD 脚本检查/同步） |
| `dsd_check_command` / `dsd_changed_command` / `dsd_sync_command` / `dsd_accept_command` | 各构建脚本共用的 `--check` / `--changed` / `--sync` / `--accept-source` 实现 |
| `write_translated_plugin(plugin, src, out_dir, entries)` | 按 DSD 写回译文、`save_bundle` 到 `out_dir/plugin`、回读校验、校验插件头 |
| `check_import_result(result, expected)` | 要求 `matched == expected` 且 `mismatch == 0` |
| `check_plugin_header(plugin, orig, new)` | 确认 flags 与 masters 未变 |
| `pack_7z(seven, source, archive, *names)` | 压 7z；先写临时包再 `os.replace`，失败不毁旧包 |
| `publish_dir(stage, dest)` | 构建完成后用暂存目录替换 dest，失败不毁旧产物 |
| `load_json` / `dump_json` / `find_seven_zip` | 通用小工具；`find_seven_zip(required=False)` 找不到返回 `None` |

构建脚本只 import `esp_io`，**不要在脚本里复制解析/写回代码**；缺能力就扩展 `esp_io.py`。
构建顺序：全部产物先写到临时暂存目录，成功后才 `pack_7z` / `publish_dir` 落到最终位置，
**不要先删旧 FOMOD/7z 再构建**（中途失败会毁掉上一份好产物）。

## DSD 译文库格式（`translations.dsd.json`）

DSD 导出格式的 JSON 数组，每个 ESP 模块一份，多插件共用一个文件：

```json
{
  "original": "英文原文",
  "string": "中文译文",
  "status": "TranslationRequired",
  "form_id": "00045457|FDE Camilla.esp",
  "type": "INFO NAM1",
  "index": null,
  "editor_id": "FDE_Camilla_Dialogue"
}
```

- `form_id` 为 `FormID(8 位十六进制)|插件名`；`type` 为 `记录 字段`。
- **键**是 `(form_id, type, index)`，唯一确定一条字符串。
- **`index`（Plan A）**：只按同一记录内同一字段的出现次数决定——只出现一次为 `null`，
  重复出现时按 bethkit 枚举顺序 0 起编号。不使用 DSD 导出里各字段各自的编号规则。
- `status` 只按 `string` 是否为空推导（空/纯空白 → `TranslationRequired`，否则
  `TranslationComplete`），不参与构建判断；装载时缺省自动补齐。
- 唯一可编辑源：只改 `string` 字段（`original` 等由 `--sync` / `--accept-source` 维护）。
- `HDPT` / `CLAS` 不落进 DSD（不翻）；不区分原文完全相同的多插件条目，各条独立。

## 约定

- 只支持非本地化插件（`is_localized=False`）；本地化插件有外部 `.strings` 表，
  `esp_io` 直接 `SystemExit`。
- 只翻非空文本；`HDPT` / `CLAS` 不翻（`IGNORED_RECORDS`；VMAD 不在 bethkit 的
  schema 文本枚举里，无需处理）。
- 原文保留原始尾部空白（尾部空格可能有语义，如 Provenance 的 MGEF 文本）；查译文精确匹配
  存储的 `original`。空串/纯空白一律视为未译（回读会跳过空串，构建前报「空译文」而非
  「回读不一致」）。译文与原文相同视为保留英文（如内部 ID），构建允许，`--check` 仅警告。
- 写回中文必须 `inline_encoding="utf-8"`：bethkit 把内联字符串按 Windows-1252 解码，
  直接 `replace` 中文会抛 `UnsupportedEditError`（对齐旧流程 `-cp-trans:utf-8`）。
- 构建时实时枚举插件原文，不再维护 `units.json` / `pending.json` 快照；上游原文变化导致
  键缺失/原文变更/空译文时，`write_translated_plugin` 会在写回前 `SystemExit` 并提示对应命令。
- 专名查全局表：先 `withlight-bdd.tsv`（只读；命中即用其译法，即使 packrat 不同也不用后者），
  无命中再查 `packrat-bdd.jsonl`，最后才看模组 `terms.tsv`。
- 插件旁有 `<插件名去后缀>.cpoverride` 时 bethkit 自动采用（SSE-AT 约定）。
- 插件头校验 `check_plugin_header` 在保存后自动执行；bethkit 无改动保存与原始插件逐字节一致。

## CLI（对话模组与 FOMOD 脚本共用语义）

```bash
uv run build_dialogue_esp.py <dir> --check          # 缺条目/原文变更/空译文非零
uv run build_dialogue_esp.py <dir> --changed        # 列出原文变更（只读，可打印原文）
uv run build_dialogue_esp.py <dir> --sync --yes     # 新条目补空译文（不加 --yes 非交互报错）
uv run build_dialogue_esp.py <dir> --accept-source  # 接受上游原文变更（保留译文）
uv run build_dialogue_esp.py <dir> --build          # 写回译文、校验回读 → output_archive 的 7z
```

FOMOD 脚本（`build_missives_fomod.py` / `build_provenance_fomod.py` /
`build_vagrants_fomod.py`）同样支持上述五个参数（无模块名，从 manifest 取路径），
不传参数默认 `--check`。`--check` / `--changed` / `--sync` / `--accept-source` /
`--build` 互斥；`--yes` 只能配 `--sync`；非 `--changed` 命令不打印译文值。

## 落地流程（二选一）

**A. 对话模组直接覆盖 ESP**（`dialogue_mod_translation/<dir>/`）：

- `manifest.json`：`module`、`version`、`plugins`（插件→源 ESP 路径）、`output_archive`，
  可选 `fomod` 块（`output_dir`、`module_name`、`description`、`base_folder`、`base_group`、
  `base_plugin`、`base_description`、`optional[{folder, plugin, group, name, description, dependency}]`）。
  不需要 xEdit 路径、masters 或 load order。
- `translations.dsd.json`（唯一可编辑源）。

带 `fomod` 时 `--build` 把本体放 `Base/`、补丁放各自目录并生成 `fomod/` XML 到
`fomod.output_dir` 再压 7z。

**B. 新模组 ESP 汉化 + FOMOD**（`other_translation/<mod>/`）：

照抄 `vagrants` / `provenance`（`manifest.json`、`translations.dsd.json`），
构建脚本 `build_<mod>_fomod.py`。

- manifest：`archive`、`output_fomod`、`plugins`（插件→解压后子目录）；只打包部分插件时
  另写 `translated`（插件→输出目录）。不再需要 `xedit_exe` / `game_data` / masters /
  `load_order` / `untranslated_expected`。
- 检查/同步：`extract_archive_entries(archive, manifest["plugins"])` 得 live，交给
  `dsd_*_command`。
- 构建：解压上游 → `extract_dsd_entries` 校验译库与上游一致 → `write_translated_plugin`
  写回每个插件，`check_import_result` 校验后复制到暂存目录；`write_info` /
  `write_module_config` 生成 XML；`pack_7z` 压到
  `config.fomod_archive_path(manifest["output_fomod"])`（`<archive_root>/<name>.7z`），
  最后 `publish_dir` 才替换 `output_fomod`。
- 首次迁移或合并既有参考译文：可用 DSD 导出条目按键填充 `string`，同原文多候选时
  以 `withlight-bdd.tsv` / `packrat-bdd.jsonl` 为准。

## 排错

- `UnsupportedEditError`：确认 `replace(..., inline_encoding="utf-8")` 且插件非本地化。
- `write_translated_plugin` 报「缺条目 / 原文变更 / 空译文」：分别用 `--sync --yes`、
  `--changed` + `--accept-source`、补译 `translations.dsd.json` 的 `string`。
- 回读不一致会由 `check_import_result` 列出 rec/field/expected/actual 前 10 条。
- 完成后：`uv run ruff format .` → `uv run check_all.py`（改了工具或 `mods.toml` 时）→
  实跑对应构建脚本 → 提交并 `git push`。
