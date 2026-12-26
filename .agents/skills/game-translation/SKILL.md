---
name: game-translation
description: Translate English game text into natural Simplified Chinese. Use for dialogue, UI, quests, descriptions, and proofreading.
---

# 英译中游戏文本

文件与工作流见 `AGENTS.md`；结果写进仓库文件，不要只留在对话。

## 翻译
- 先读语境（说话人、用途、语气、上下文），忠实传达语义、逻辑、范围、条件、时态与态度，不增删。
- 对话像口语，UI 从简，文学文本保留意象与语气；用自然中文语序，避免直译腔与多余代词/冠词。
- 术语先复用同一 `translations.json` 的既有译法；专名按 `AGENTS.md` 全局表（withlight → packrat），Perk 名优先取 withlight 的 `PERK` 条目，都没有再按语境定。
- 模组/框架/工具名保留英文（SimpleIME、Frostfall、AddItemMenu），只译其描述。
- 不留整句英文：译文等于原文会被 `tools/sync_translation.py --check` 当作未译。

## 不译
键、代码、链接、路径、数字、单位、注释、结构字段；原样保留占位符与标记（`{name}`、`{0}`、`%s`、`%llu`、`%1`、`$PLAYER$`、`<color>`、`[br]`、`\n`），除非源格式本身要译。

## 收尾
复读中文是否自然、语域一致，核对占位符与标签齐全，结合上下文消歧，然后走 `AGENTS.md` 门禁；只报上下文无法消解的歧义。
