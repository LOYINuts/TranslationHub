# TranslationHub 项目规范

英文源文件是全部输入，`translations.json`（ESP 模组为 `translations.dsd.json`）是唯一可编辑源；产物与英文源只读，
`.translations.source.json` 由 `sync_translation.py` 维护。风格见 `game-translation`，
字段、编码与 `upstream` 见 `translation-io`。ESP/ESL 的 bethkit 字符串读写见 `esp-bethkit`。

## 翻译一个模组

`<name>` = `mods.toml` 的 `dir` 或目录 basename；类型只由 `mods.toml` 条目决定。

```bash
uv run sync_translation.py <name> --check       # 已有：缺键 / 原文变更 / 无基线 / 译文仍等于原文，命中非零
uv run sync_translation.py <name> --sync --yes  # 新模组：生成英文骨架（缺键未补齐不写基线）
uv run build_all.py <name> && uv run verify_translation.py <name>
uv run package.py <name>                        # dist/ + 部署到 MO2 汉化目录
```

| 源 | 只改这里 |
|---|---|
| line / json / qt | 模组目录 `translations.json`（qt 源文本即键，无基线） |
| Description | `descriptionmods/translations.json` |

上游改文案：`--check` → `--changed` 核对 → `--sync` 补新键 → `--accept-source` 接受新英文；
`--changed` 不能与其他写命令同用。新模组在 `mods.toml` 加 `[[line]]` / `[[json]]` / `[[qt]]`，
不要在模组目录放脚本，不要在 Python 里维护模组列表，字段白名单见 `translation-io`。
专有名词查全局表，**优先级：`withlight-bdd.tsv` → `packrat-bdd.jsonl`**：

- `withlight-bdd.tsv`（原 `bdd.tsv` 改名，TSV `grup / original / traduit`，只读）：
  `rg -N "\tX\t" withlight-bdd.tsv`；**命中即以其译法为准，即使 packrat 给出不同写法也
  不得改用 packrat 的变体**（专名常出现在长句条目里，注意别只按整行精确匹配就误判为“没有”）。
- `packrat-bdd.jsonl`（JSONL `term / translation / note`，含大量异世界地名）：
  `rg -N '"term": "X"' packrat-bdd.jsonl`；**仅在 withlight 无命中时使用**，同形多义按 `note` 区分。
两者都无给定译法时按上下文判断。人名、地名、装备、技能、派系属专名；通用 UI 词（Opacity、Ladder 之类）
按语义自己定，不硬套词典里的整串条目。键名含 `_Title` / `_ConfigTitle`
且原文就是模组名的，保留英文不译（如 `$QTY_ConfigTitle`）。

## 上游更新

`uv run check_upstream.py <name> [--dry]` 拉上游覆盖本地英文源，再自动跑 `--check`。
退出码：0 无差异、1 有差异、2 网络/路径/失败；`--dry` 只比字节不写。
URL 走 `UPSTREAM_PROXY`（默认 127.0.0.1:7897，空 = 直连）；`.bsa` / `.ba2` 用 bethkit 的
`Archive` 直接读成员（不再需要 `BSARCH_EXE`）。
变化落地后按上面「上游改文案」流程核对。

## 提交前

只改译文（单模组）：`sync_translation.py <name> --check` → `build_all.py <name>` →
`verify_translation.py <name>` → `package.py <name>`，退出码 0 即可提交。
改了工具（`*.py`）、`mods.toml` 或跨多个模组时，改跑全量 `uv run check_all.py`。
Python 代码统一用 `uv run ruff format .` 格式化，门禁会检查格式。
只改文档或名词表（`*.md`、`terms.tsv`）不用跑门禁。
提交信息 `type(scope): 中文描述`：type 取 feat/fix/chore/docs/refactor，scope 用模组短名或工具名
（package/upstream/agents），一句话讲清变更，带数量更好（如「跟进上游 17 条新词条」）。
只暂存本次相关文件；禁止强推，远端正分叉先整合。
完成任一模组的翻译或上游更新后，必须提交并推送到远端（`git push`），
不能只留工作区或只做本地提交；检查确认无更新时无需提交。

## 打包与部署

落点取 `mods.toml` 的 `package`；未写时按 `output` 推导：带 `interface/` / `SKSE/` 前缀沿用，
否则拼 `interface/translations/`。`interface/translations/` 英中同名都打，`SKSE/Plugins/`
只打英文名（内容都是中文）；插件自解析文本（如 dMenu 的 `translations.txt`）产物加 `_zh`，
`package` 写回源文件名。更新译文后必须重跑 `package.py`；`dist/` 不入库；`[[qt]]` 配了 `qm` 时打包 qm。

部署默认把 `dist/<name>/` 覆盖到由 `upstream` 推导的 `<目录> 汉化`（或 `和光汉化`），
例外写 `deploy = "<目录名>"` / `deploy = false`，推不出且没写报错退出（`--list` 只警告）。
部署后把汉化目录直接压成 `<archive_root>/<dir>.7z`（排除 `meta.ini`，`--no-archive` 可关），
`archive_root` 只取 `[upstream] archive_root`，没配就不归档。
部署内容有变化时，才把汉化目录 `meta.ini` 的 `version=` 跟本体对齐；内容未变则保留原版本号。

## ESP 汉化（other_translation）

所有 ESP 读写与校验（提取原文、写回、回读、头部校验、7z 查找）只在 `esp_io.py` 实现
（基于 bethkit 直接解析插件，不需要 xEdit、masters、staging 或 load order），构建脚本直接
import，不要再复制。新模组 ESP 汉化 + 翻译 FOMOD：数据放 `other_translation/<mod>/`，
构建脚本 `build_<mod>_fomod.py`，照抄 `vagrants` 实现；流程与坑见 skill `esp-bethkit`。
要点：manifest 只需 `archive`、`output_fomod`、`plugins`（插件→解压子目录），只打包部分插件时
另写 `translated`（插件→输出目录）；译文库是 `translations.dsd.json`（DSD 导出格式 JSON 数组，
唯一可编辑源，只改 `string`）：每条含 `original` / `string` / `status` / `form_id`（`FormID|插件`）/
`type`（`记录 字段`，如 `INFO NAM1`）/ `index` / `editor_id`，键为 `(form_id, type, index)`，
`index` 在同记录同字段只出现一次时为 `null`、重复时按 bethkit 枚举顺序 0 起编号；
`status` 仅按 `string` 是否为空推导（`TranslationRequired` / `TranslationComplete`），不参与构建；
构建实时枚举插件原文，不再维护 `units.json` / `pending.json`（`--check` / `--changed` /
`--sync --yes` / `--accept-source` / `--build` 五个子命令，和对话模组一致）；
写回必须显式 `inline_encoding="utf-8"`（插件内联串默认按 Windows-1252 解码）；
原文保留尾部空白，精确匹配；空串/纯空白视为缺译；译文与原文相同视为保留英文（不阻止构建，
`--check` 仅警告）；`HDPT`/`CLAS` 不翻（VMAD 不在 bethkit 文本枚举内）；
只打包有译文的 ESP；构建先写暂存目录，成功后 `pack_7z` / `publish_dir` 落位（失败不毁旧产物）；
FOMOD 工作目录在 `F:/archive/FOMOD/<name>`，发布用 7z 统一放
`<archive_root>/<name>.7z`（`archive_root` 只取 `[upstream] archive_root`）；完成后
`uv run ruff format .` → `uv run check_all.py` → 实跑构建脚本 → 提交并 `git push`。

## 对话模组 ESP（dialogue_mod_translation 下的可构建模块）

角色对话类模组一般没有 FOMOD，直接覆盖 ESP：在 `dialogue_mod_translation/<dir>/` 放
`manifest.json`、`translations.dsd.json`，用 `build_dialogue_esp.py` 维护与构建
（原文译文库，不改 ESP 源）：

```bash
uv run build_dialogue_esp.py <dir> --check          # 只读检查；缺条目/原文变更/空译文非零
uv run build_dialogue_esp.py <dir> --changed        # 列出原文变更（只读，可打印原文）
uv run build_dialogue_esp.py <dir> --sync --yes     # 新条目补空译文
uv run build_dialogue_esp.py <dir> --accept-source  # 接受上游原文变更（保留译文）
uv run build_dialogue_esp.py <dir> --build          # 写回译文、校验回读 → output_archive 的 7z
```

更新流程：模组更新后 `--check` → `--changed` 核对 → `--sync --yes` 补新键 →
补译 `translations.dsd.json` 的 `string` → `--accept-source` 接受新英文 → `--build`。
带可选补丁（如 Auri patch）的模块在 manifest 写 `fomod` 块，`--build` 生成
`Base/` + 补丁子目录 + `fomod/` 到 `fomod.output_dir` 再压 7z；不需要写 masters/load_order。

## 约定

目录名小写连字符；`menu_translation/` 下 MCM 与 SKSE Menu Framework 的区别只看 `mods.toml` 条目，
换框架只改路径与字段，目录不动。CLI 走 `config.setup_cli_logging`，`print` 只用于表格，
不打印译文值（`--changed` 除外）。

三类不接构建流程的目录：

| 目录 | 内容 | 规则 |
|---|---|---|
| `dsd/` | DSD 导出的 ESP 字符串 JSON | 只改 `string` 字段 |
| `xml/` | xTranslator 导出的 SST XML | 只改 `<Dest>`，保留 BOM、缩进与 `&apos;` |
| `dialogue_mod_translation/` | 角色理解文档 + `terms.tsv`；带 `manifest.json` 的是可构建对话 ESP 模块 | 每模组一个目录；Tab 分隔四列（原文/译文/类别/备注），别名、全名单独成行 |

三者都不建 `mods.toml` 条目、不跑门禁，但翻完必须提交推送，不能只留工作区；
`terms.tsv` 与全局表（`withlight-bdd.tsv`、`packrat-bdd.jsonl`）重叠时以全局表为准。类别只用：人名、地名、组织、称号、技能、物品、名词、玩家名；
查词：`rg -N "^X\t" dialogue_mod_translation/*/terms.tsv`。
