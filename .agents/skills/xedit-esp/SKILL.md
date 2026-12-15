---
name: xedit-esp
description: Export, translate, and write back embedded strings in Skyrim ESP/ESM/ESL plugins using command-line xEdit Pascal scripts. Use for ESP translation when xTranslator GUI export is unavailable or automation is needed.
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

`Process(e)` runs for every loaded record (~1.18M records for full SSE, about
18 seconds with `-nobuildrefs`). Filter to the target plugin first:

```pascal
if not SameText(GetFileName(GetFile(e)), TARGET) then Exit;
```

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
