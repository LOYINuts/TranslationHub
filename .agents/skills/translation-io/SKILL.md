---
name: translation-io
description: Inspect and process translation text files safely, including UTF-16 BOM and UTF-8, in configured or new mod folders.
---

# Translation File I/O

## Configured mods

Edit only `translations.json`, then build. `descriptionmods` uses
`descriptionmods/translations.json` with `uv run build_all.py descriptionmods`.

## mods.toml fields

- `[[line]]`: `dir`, `source`, `output`, `sep`, `encoding`, `output_sep`,
  `value_field`, `trim_trailing_fields`, `package`, `deploy`, `upstream`.
  `sep` ∈ `"\t"` (default), `"="`, `" = "`, `"|"`, or `""` (any whitespace; pair with
  `output_sep = "\t"`). `encoding` ∈ `utf-8`, `utf-8-bom`, `utf16-le-bom` (default last).
- `[[json]]`: `dir`, `source`, `output` (default `<source stem>_zh<ext>`),
  `translation_section`, `upstream`, `package`. No `sep` / `encoding`; `translation_section` picks a
  section when `translations.json` nests them.
- `[[qt]]`: `dir`, `source`, `output`, `qm`, `package`, `deploy`, `upstream`. `qm` makes the build run `lrelease`
  after the TS; `package` must then point at the qm (packing the TS under a `.qm` name
  produces a file QTranslator rejects silently).
- `upstream` (any type): source of truth for the mod's English file, used by
  `uv run check_upstream.py <mod>` (workflow and proxy in `AGENTS.md`). Either a URL or a
  local path: an absolute path is used as is, a relative one is joined against
  `[upstream] local_roots` in `mods.toml` (MO2 mods folder) and the first hit wins.
  A `.bsa` / `.ba2` target is read with bethkit's `Archive` (no `BSARCH_EXE` needed);
  the member at the entry's own `source` path is compared.
- `deploy` (any type): where `package.py` copies the built files inside MO2. A directory
  name pins the 汉化 folder; `false` skips deploying (self-maintained FOMOD, mod not
  installed). Omitted, the folder is derived from the `upstream` MO2 directory name.
- Glob `source` (e.g. `*.ini`): output lands flat in `output` with a `_zh` suffix, keys are
  `<relative path>::<key>#<occurrence>`, `value_field` chooses the column to replace,
  `trim_trailing_fields = true` strips the fields after it.
- Layout: the mod dir mirrors the game tree, so `source` / `output` / `package` coincide and
  `package` can be omitted.

```text
<mod>/interface/translations/X_english.txt   ← source
<mod>/interface/translations/X_chinese.txt   ← output
<mod>/SKSE/Plugins/<plugin>/Y_EN.txt         ← source
<mod>/SKSE/Plugins/<plugin>/Y_ZH.txt         ← output
```

## New or unconfigured folders

1. List files with `rg --files <mod-dir>`.
2. For likely text files, run:
   `uv run locale_utils.py detect PATH`
   `uv run locale_utils.py dump PATH`
3. `detect` checks BOMs only. `dump` strictly decodes BOM-less files as UTF-8.
   A successful decode does not prove the original encoding.
4. Inspect the file structure and compare source and target files. Parse JSON
   and XML as structured data.
5. Stop and ask if the encoding, file type, source/target roles, or output
   encoding is unclear. Do not try random encodings, and do not edit the source
   to make parsing succeed.
6. Register the mod in `mods.toml` (fields above). Run
   `uv run sync_translation.py <mod> --sync --yes` to create `translations.json`
   with English placeholders and translate every value. A run with untranslated keys
   (including sentences whose translation still equals the English source) leaves the
   baseline unwritten on purpose: finish the keys and rerun, then build, verify, and
   package per the `AGENTS.md` gate.

## Format

Use the separator and encoding in `mods.toml`; do not assume all files use `=`.
The generated output keeps the configured encoding; line outputs are written
with CRLF. For `descriptionmods`, preserve every `key|description|metadata...` record.
Preserve keys, sections, order, comments, placeholders, tags, and escaped `\n`.
Line `translations.json` keys may carry a section prefix (`Section.key`); a legacy
bare key (`key`) is still matched when the section name contains dots.
