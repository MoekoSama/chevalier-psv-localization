# PCSG01281 翻译与审核状态总览（Status & Review Dashboard）

本仓库中的所有文本分片（`translations/nsor/chunks/`、`translations/nsoa/chunks/`、`translations/shared/param_sfo.json`）均已在每条记录上附带机读状态字段，便于协作认领与自动化验收：

- **`translation_status`**：
  - `pending_translation` — **等待翻译**（`zh` 为空，未锁定）
  - `translated` — **已填写译文**（`zh` 非空）
  - `locked` — **锁定不翻**（内部英文代号、开发源码路径或内部诊断日志，详见 `meta.lock_reason`）
- **`review_status`**：
  - `pending_translation` — **等待翻译**（暂无特殊前置复审标记，翻译完成后转为 `needs_review`）
  - `needs_review` — **等待审核**（高优先人工复审队列：含多译法分歧、平台按键/符号提示、假名谜题、3 字节道具变量 `@i\x1f`、新解锁玩家可见程序消息、无参考匹配需手翻项及仅提取项）
  - `approved` — **审核通过**
  - `not_applicable` — 锁定不翻项，无需审核
- **`review_flags`**：列出该条进入「等待审核」队列的具体标签（仅保留 PSV 记录 ID 与标签，不含第三方译文）。

---

## 全局统计（共 75,444 条 / 152 个分片 + 共享 SFO）

| 归属模块 | 分片路径 | 总条数 | 等待翻译 (`pending_translation`) | 等待审核 (`needs_review`) | 锁定不翻 (`locked`) | 说明 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| **`nsor`《蒼き翼のシュバリエ》（苍翼的骑士主篇）** | `translations/nsor/chunks/chunk_001..102.json` | 50,789 | **50,770** | **72** | 19 | 全部 50,770 条可编辑正文等待翻译；其中 72 条标记 `needs_review`（2 条新解锁程序提示 `0x202778`/`0x203124` + 70 条仅提取奖杯 `NPWR18000_00`） |
| **`nsoa`《新釈・剣の街の異邦人》（同捆篇）** | `translations/nsoa/chunks/chunk_001..050.json` | 24,653 | **24,627** | **3,135** | 26 | 全部 24,627 条可编辑正文等待翻译；其中 **3,135 条**（加 26 条锁定共对应独立审校并集 3,161 处）已预先标记 `needs_review` 复审标签 |
| **`shared`（共享系统元数据）** | `translations/shared/param_sfo.json` | 2 | **2** | **2** | 0 | `TITLE` / `STITLE`（`extract_only`） |
| **合计** | — | **75,444** | **75,399** | **3,209** | **45** | **当前已翻译 0 条（洁净日文基线）** |

---

## `review_flags` 标签速查

| 标签 | 含义与审核重点 |
| --- | --- |
| `item_marker_40_69_1f` | 含 3 字节道具变量 `@i\x1f`（`nsoa` 共 14 处），严禁删改、重复或调序 |
| `newly_unlocked_eboot_ui` | 从原调试过滤解锁的 4 条玩家可见提示（寻路失败/记忆存档/排行榜），待结合游戏画面确认 |
| `audit_multi_translation_variants` | 同日文存在多种候选译法（如口吻差异或术语不统一），需按说话人与语境审核 |
| `audit_platform_review` | 含主机按键/触摸/平台关键词（如 ○/△/SELECT/L/R），须按 PS Vita 实机键位核对 |
| `audit_kana_review` | 含假名谜题提示或疑似假名残留，严禁误删谜题答案，需逐条核对 |
| `audit_no_reference_match` / `audit_manual_translation_required` | PSV 专属或无参考对应项，需人工翻译与审核 |
| `audit_ambiguous_match` | 场景内同文歧义定位，需按上下文审核 |
| `extract_only` | 奖杯 XML（`TROPHY.TRP`）或 `param.sfo`，当前回写器暂不处理 |

---

## 协作者快速命令

```powershell
# 查看实时翻译与审核进度
python scripts/sync_translations.py status --game all

# 提交前校验（重复 ID、原文防篡改、控制符含 @i\x1f、锁定保护与状态枚举校验）
python scripts/sync_translations.py validate --game all

# 合并回本地完整 JSON 供 rebuild_text.py 使用
python scripts/sync_translations.py merge --game nsor --out outputs/text_json/nsor_all_text_zh_jp.json --strip-workflow-fields
python scripts/sync_translations.py merge --game nsoa --out outputs/text_json/nsoa_all_text_zh_jp.json --strip-workflow-fields
```
