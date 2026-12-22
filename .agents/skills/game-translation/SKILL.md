---
name: game-translation
description: Translate English game text into natural Simplified Chinese. Use for dialogue, UI, quests, descriptions, and proofreading.
---

# English-to-Chinese Game Translation

Read the file workflow in `AGENTS.md`. Write changes to repository files, not
only to chat.

## Translate

- Read the speaker or user, purpose, tone, and context first. Preserve meaning,
  logic, scope, conditions, tense, modality, and attitude: omit and invent
  nothing.
- Make dialogue sound spoken, keep UI concise, preserve imagery and voice in
  literary text. Use natural Chinese grammar, not literal English syntax or
  redundant pronouns and articles.
- Terminology: reuse wording already in the same `translations.json` first.
  Proper nouns follow the global-table rule in `AGENTS.md` — check
  `bdd-loyi-withlight-1-7.jsonl` first and keep its wording even when
  `bdd-packrat.jsonl` differs; fall back to packrat only when withlight has no
  entry. If neither has it, decide from context. Plain words, UI strings and
  descriptions need no lookup.
- Perk names: use the `PERK` entry in `bdd-loyi-withlight-1-7.jsonl` when
  present; otherwise translate from context.
- Mod names, framework names, and tool names stay English (SimpleIME, Frostfall,
  AddItemMenu); translate their descriptions instead.
- Never leave an English sentence as the Chinese value; `sync_translation.py --check`
  treats translations identical to the source as untranslated.

## Do not translate

Keys, code, links, paths, numbers, units, comments, and structural fields.
Preserve placeholders and markup exactly, unless the source format translates
them: `{name}`, `{0}`, `%s`, `%llu`, Qt `%1`, `$PLAYER$`, `<color>`, `[br]`,
and literal `\n`.

## Before finishing

Re-read the Chinese for naturalness and register consistency, confirm every
placeholder and tag survived, resolve ambiguity from context, then finish with
the `AGENTS.md` gate. Report only ambiguity that context cannot resolve.
