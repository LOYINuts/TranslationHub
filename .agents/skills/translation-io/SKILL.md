---
name: translation-io
description: Inspect and process translation text files safely, including UTF-16 BOM and UTF-8, in configured or new mod folders.
---

# 翻译文件读写

## 已配置模组
只改 `translations.json` 再构建；`descriptionmods` 用 `descriptionmods/translations.json`（`uv run tools/build_all.py descriptionmods`）。

## mods.toml 字段
- `[[line]]`：`dir`、`source`、`output`、`sep`、`encoding`、`output_sep`、`value_field`、`trim_trailing_fields`、`package`、`assets`、`deploy`、`upstream`。`sep` ∈ `\t`(默认)/`=`/` = `/`|`/`""`（任意空白，配 `output_sep="\t"`）；`encoding` ∈ `utf-8`/`utf-8-bom`/`utf16-le-bom`(默认)。
- `[[json]]`：`dir`、`source`、`output`(默认 `<stem>_zh<ext>`)、`translation_section`、`upstream`、`package`、`assets`；无 `sep`/`encoding`，`translation_section` 用于嵌套分段。
- `[[qt]]`：`dir`、`source`、`output`、`qm`、`package`、`assets`、`deploy`、`upstream`；配 `qm` 会在 TS 后跑 `lrelease`，此时 `package` 须指向 qm（把 TS 当 qm 打包会被 QTranslator 静默拒绝）。
- `assets`(任意类型)：原样进包的静态资源（字体/图片等），路径相对模组目录、落点同路径；`package` 的每一项只是同一个译文产物的落点，不能用来列附件。
- `upstream`(任意类型)：英文源，`uv run tools/check_upstream.py <mod>` 用（流程/代理见 `AGENTS.md`）。URL 或本地路径：绝对路径直接用，相对路径拼 `[upstream] local_roots`（取首个命中）；`.bsa`/`.ba2` 用 bethkit `Archive` 读条目自身 `source` 路径。
- `deploy`(任意类型)：`tools/package.py` 在 MO2 的落点；目录名固定汉化目录，`false` 不部署，省略则按 `upstream` 目录名推导。
- 通配 `source`（如 `*.ini`）：产物平铺进 `output` 加 `_zh`，键 `<相对路径>::<key>#<occurrence>`，`value_field` 定替换列，`trim_trailing_fields=true` 去掉其后字段。
- 布局：模组目录镜像游戏树时 `source`/`output`/`package` 同构、`package` 可省：`<mod>/interface/translations/X_english.txt → X_chinese.txt`、`<mod>/SKSE/Plugins/<plugin>/Y_EN.txt → Y_ZH.txt`。

## 新/未配置目录
1. `rg --files <mod-dir>` 列文件；疑似文本用 `uv run tools/locale_utils.py detect PATH` 与 `dump PATH`（`detect` 只看 BOM；`dump` 对无 BOM 一律按 UTF-8 严格解码，解码成功不代表原编码）。
2. 按结构化数据解析 JSON/XML，比对源与目标文件。
3. 编码/类型/源目标角色/输出编码不清就停下问，别试随机编码，也别改源文件迁就解析。
4. 登记 `mods.toml` 后 `uv run tools/sync_translation.py <mod> --sync --yes` 生成英文占位、逐条译完再 build/verify/package（未译完不写基线属正常）。

## 格式
分隔符与编码取 `mods.toml`，别默认 `=`；产物沿用配置编码，line 输出 CRLF；`descriptionmods` 保留每条 `key|description|metadata...`；保留键、段、顺序、注释、占位符、标签与转义 `\n`。line 的键可带段前缀 `Section.key`，段名含点时旧式裸键 `key` 仍匹配。
