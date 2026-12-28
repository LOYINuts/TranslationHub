# TranslationHub 项目规范

英文源文件是全部输入，`translations.json`（ESP 模组为 `translations.dsd.json`）是唯一可编辑源；产物与英文源只读，
`.translations.source.json` 由 `tools/sync_translation.py` 维护。风格见 `game-translation`，
字段、编码与 `upstream` 见 `translation-io`。ESP/ESL 的 bethkit 字符串读写见 `esp-bethkit`。
所有 Python 工具集中在 `tools/`，命令一律 `uv run tools/<script>.py`。

## 翻译一个模组

`<name>` = `mods.toml` 的 `dir` 或目录 basename；类型只由 `mods.toml` 条目决定。

```bash
uv run tools/sync_translation.py <name> --check       # 已有：缺键 / 原文变更 / 无基线 / 译文仍等于原文，命中非零
uv run tools/sync_translation.py <name> --sync --yes  # 新模组：生成英文骨架（缺键未补齐不写基线）
uv run tools/build_all.py <name> && uv run tools/verify_translation.py <name>
uv run tools/package.py <name>                        # dist/ + 部署到 MO2 汉化目录
```

| 源 | 只改这里 |
|---|---|
| line / json / qt | 模组目录 `translations.json`（qt 源文本即键，无基线） |
| Description | `descriptionmods/translations.json` |

上游改文案：`--check` → `--changed` 核对 → `--sync` 补新键 → `--accept-source` 接受新英文；
`--changed` 不能与其他写命令同用。新模组在 `mods.toml` 加 `[[line]]` / `[[json]]` / `[[qt]]`，
不要在模组目录放脚本，不要在 Python 里维护模组列表，字段白名单见 `translation-io`。
专有名词查全局表，**优先级：`bdd-loyi-withlight-1-7.jsonl` → `bdd-packrat.jsonl`**：

- `bdd-loyi-withlight-1-7.jsonl`（JSONL `term / translation / grup`，只读）：
  `rg -N '"term":\s*"X"' bdd-loyi-withlight-1-7.jsonl`；**命中即以其译法为准，即使 packrat 给出不同写法也
  不得改用 packrat 的变体**（专名常出现在长句条目里，注意别只按整行精确匹配就误判为“没有”）。
- `bdd-packrat.jsonl`（JSONL `term / translation / note`，含大量异世界地名）：
  `rg -N '"term":\s*"X"' bdd-packrat.jsonl`；**仅在 withlight 无命中时使用**，同形多义按 `note` 区分。
两者都无给定译法时按上下文判断。人名、地名、装备、技能、派系属专名；通用 UI 词（Opacity、Ladder 之类）
按语义自己定，不硬套词典里的整串条目。键名含 `_Title` / `_ConfigTitle`
且原文就是模组名的，保留英文不译（如 `$QTY_ConfigTitle`）。

## 上游更新

`uv run tools/check_upstream.py <name> [--dry]` 拉上游覆盖本地英文源，再自动跑 `--check`。
退出码：0 无差异、1 有差异、2 网络/路径/失败；`--dry` 只比字节不写。
URL 走 `UPSTREAM_PROXY`（默认 127.0.0.1:7897，空 = 直连）；`.bsa` / `.ba2` 用 bethkit 的
`Archive` 直接读成员（不再需要 `BSARCH_EXE`）。
变化落地后按上面「上游改文案」流程核对。

## 提交前

只改译文（单模组）：`tools/sync_translation.py <name> --check` → `tools/build_all.py <name>` →
`tools/verify_translation.py <name>` → `tools/package.py <name>`，退出码 0 即可提交。
改了工具（`tools/*.py`）、`mods.toml` 或跨多个模组时，改跑全量 `uv run tools/check_all.py`。
Python 代码统一用 `uv run ruff format .` 格式化，门禁会检查格式。
只改文档或名词表（`*.md`、`terms.jsonl`）不用跑门禁。
提交信息 `type(scope): 中文描述`：type 取 feat/fix/chore/docs/refactor，scope 用模组短名或工具名
（package/upstream/agents），一句话讲清变更，带数量更好（如「跟进上游 17 条新词条」）。
只暂存本次相关文件；禁止强推，远端正分叉先整合。
完成任一模组的翻译或上游更新后，必须提交并推送到远端（`git push`），
不能只留工作区或只做本地提交；检查确认无更新时无需提交。

## 打包与部署

落点取 `mods.toml` 的 `package`；未写时按 `output` 推导：带 `interface/` / `SKSE/` 前缀沿用，
否则拼 `interface/translations/`。`interface/translations/` 英中同名都打，`SKSE/Plugins/`
只打英文名（内容都是中文）；插件自解析文本（如 dMenu 的 `translations.txt`）产物加 `_zh`，
`package` 写回源文件名。更新译文后必须重跑 `tools/package.py`；`dist/` 不入库；`[[qt]]` 配了 `qm` 时打包 qm。
要附带字体/图片等原样拷贝的资源，写在条目的 `assets = [...]`（相对模组目录，落点同路径）；
`package` 的每一项都是同一个译文产物的落点，不能用来列附加文件。

部署默认把 `dist/<name>/` 覆盖到由 `upstream` 推导的 `<目录> 汉化`（或 `和光汉化`），
例外写 `deploy = "<目录名>"` / `deploy = false`，推不出且没写报错退出（`--list` 只警告）。
部署后把汉化目录直接压成 `<archive_root>/<dir>.7z`（排除 `meta.ini`，`--no-archive` 可关），
`archive_root` 只取 `[upstream] archive_root`，没配就不归档。
部署内容有变化时，才把汉化目录 `meta.ini` 的 `version=` 跟本体对齐；内容未变则保留原版本号。

## ESP 汉化（esp_translation）

ESP 读写校验在 `tools/esp_io.py`，FOMOD 组装（解包→写回→暂存→`pack_7z`/`publish_dir`、XML、CLI）在
`tools/fomod_io.py`，都直接 import，不要复制。新模组照抄 `vagrants`：数据放 `esp_translation/<mod>/`，
`tools/build_<mod>_fomod.py` 只声明 manifest 路径 + `write_module_config`/`write_info`（布局与文案），
其余调 `fomod_io`（`veldun-ui` 在 `custom_fomod/`、对话 ESP 均为另类流程，不套此模板）。唯一可编辑源 `translations.dsd.json`（DSD 数组，只改 `string`）；键、`index`
派生规则、`status` 等细节见 skill `esp-bethkit`。manifest 用 `archive` + `output_fomod` + `plugins`
（插件→解压子目录），部分打包另写 `translated`（插件→输出目录）；多归档用 `archives` +
`required`/`optional`（见 `cc_tweaks`）；同名插件有多份二进制用 `variants`（每项
`folder`/`stage`，可加 `archive`，共用一套译文，见 `paths-of-empyrean` 的 Spears）。
非 ESP 文本由构建脚本的 `mirror` 拷进对应插件暂存目录：`interface/`、`files/` 下的
`*_DESC.ini`、SKSE 插件 ini/json（见 `paths-of-empyrean`，CC 补丁 DESC 随各自补丁插件）。
命令 `--check` / `--changed` / `--sync --yes` / `--accept-source` / `--build`；写回必须
`inline_encoding="utf-8"`，保留原文尾部空白，空串/纯空白为缺译，译文等于原文视为保留英文（仅警告），
`FACT`/`HDPT`/`CLAS`/`EXPL` 不翻。产物先写暂存目录再 `pack_7z`/
`publish_dir`；FOMOD 落 `F:/archive/FOMOD/<name>`，7z 落 `<archive_root>/<name>.7z`。完成后
`uv run ruff format .` → `uv run tools/check_all.py` → 实跑构建脚本 → 提交并 `git push`。

## 参考汉化快照（reference/）

别人做的参考汉化只导出一次：`uv run tools/export_reference.py [项目…]` 读 `mods.toml` 的
`[reference.<dir>]`（`sources` 为 `[upstream] local_roots` 下的目录），把参考 ESP 的当前文本导到
`reference/<dir>.json`。键 `form_id` / `type` / `index` / `editor_id` 与 `translations.dsd.json` 对齐，
`reference` 字段即参考译文。对比/复查直接读快照，不必再解包参考 ESP；参考更新后重跑即可。

## 对话模组 ESP（dialogue_mod_translation 下的可构建模块）

`dialogue_mod_translation/<dir>/` 放 `manifest.json` + `translations.dsd.json`，用
`tools/build_dialogue_esp.py <dir>` 维护（不改 ESP 源）：

```bash
uv run tools/build_dialogue_esp.py <dir> --check          # 缺条目/原文变更/空译文非零
uv run tools/build_dialogue_esp.py <dir> --changed        # 看原文变更（可打印原文）
uv run tools/build_dialogue_esp.py <dir> --sync --yes     # 新条目补空译文
uv run tools/build_dialogue_esp.py <dir> --accept-source  # 接受新英文
uv run tools/build_dialogue_esp.py <dir> --build          # 写回校验 → output_archive 的 7z
```

更新：`--check` → `--changed` → `--sync --yes` → 补译 → `--accept-source` → `--build`。
带可选补丁时 manifest 写 `fomod` 块，`--build` 生成 `Base/`+补丁目录+`fomod/` 到 `fomod.output_dir`。

## 约定

目录名小写连字符；`menu_translation/` 下 MCM 与 SKSE Menu Framework 的区别只看 `mods.toml` 条目，
换框架只改路径与字段，目录不动。CLI 走 `config.setup_cli_logging`，`print` 只用于表格，
不打印译文值（`--changed` 除外）。

两类不接构建流程的目录：

| 目录 | 内容 | 规则 |
|---|---|---|
| `dsd/` | DSD 导出的 ESP 字符串 JSON | 只改 `string` 字段 |
| `dialogue_mod_translation/` | 角色理解文档 + `terms.jsonl`；带 `manifest.json` 的是可构建对话 ESP 模块 | 每模组一个目录；JSONL 四字段 `term` / `translation` / `category` / `note`，别名、全名单独成行 |

两者都不建 `mods.toml` 条目、不跑门禁，但翻完必须提交推送，不能只留工作区；
`terms.jsonl` 与全局表（`bdd-loyi-withlight-1-7.jsonl`、`bdd-packrat.jsonl`）重叠时以全局表为准。`category` 只用：人名、地名、组织、称号、技能、物品、名词、玩家名；
查词：`rg -N '"term":\s*"X"' dialogue_mod_translation/*/terms.jsonl`。
