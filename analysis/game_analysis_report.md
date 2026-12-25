# PCSG01281《苍翼的骑士》（含同捆《新释·剑之街的异邦人》）技术分析与本地化管线报告

## 1. 游戏身份与双作合集架构

| 项目 | 实测值 |
| --- | --- |
| 发行标题 | `蒼き翼のシュバリエ`（Savior of Sapphire Wings / 苍翼的骑士） |
| Title ID / Content ID | `PCSG01281` / `JP0091-PCSG01281_00-EXPDRPG2019NSORV` |
| 版本 / SDK | `APP_VER 01.10`（基础 `VERSION 01.00`，PS Vita SDK `03.570`，`PSP2_DISP_VER 03.690`） |
| 只读源目录 | `e:\PSV游戏\苍翼的骑士\PCSG01281` 及 `解密eboot\PCSG01281`（全程未改动） |
| 主篇（`nsor`） | 《蒼き翼のシュバリエ》：主程序 `eboot.bin`（明文 `2,818,040 B`），资源根 `app0:nsor/`，奖杯 `NPWR18000_00` |
| 同捆篇（`nsoa`） | 《新釈・剣の街の異邦人》：子程序 `nsoa.self`（明文 `2,546,932 B`），资源根 `app0:` 根目录，奖杯 `NPWR10902_00` |

> **关键发现（01.10 散落覆盖优先级）**：本镜像为已整合 `01.10` 更新补丁的版本。两部作品均有数个散落文件在目录中直接覆盖 `image.pac` 内旧版同名条目：
> - `nsor`：`nsor/event_script.dat`、`nsor/table_tablepack.hed/.dat`、`nsor/tutorial.dat`、`nsor/graphic_ed_ep_111.exg`
> - `nsoa`：`event_script.dat`、`table_tablepack.hed/.dat`、`graphic_pc_portrait.hed/.dat`
> 全部提取与回写管线均通过 `GameAssetStore` 严格以 **01.10 实际生效文件** 为基线。

---

## 2. 封包、压缩与置换表机制

1. **PSARC v1.4 顶层封包**：全部 4 个 `.pac` 均为 `PSAR v1.4 / zlib / block=65536 / flags=1`（全大写 UTF-8 MD5 路径摘要，全量校验 0 失败）：
   - `nsor/image.pac`（`131,778,673 B`，460 项）与 `nsor/sound.pac`（`109,911,216 B`，188 项）
   - `image.pac`（`351,319,565 B`，508 项）与 `sound.pac`（`162,536,636 B`，2,349 项）
2. **YPAC v2 二级容器（`.hed` + `.dat`）**：`nsor` 含 22 对、`nsoa` 含 30 对，固定 16 字节头 + 72 字节目录项（`char[64] name + u32 size + u32 offset`）。
3. **16-bit Token-LZSS + 256 字节置换表（兼容 `0xFFFFFFFF` 未压缩标志）**：
   - 两份明文可执行文件内嵌**完全一致**的 256 字节加密/解密逆置换表：
     - `eboot.bin`（`nsor`）：加密表 `0x20AB4C..0x20AC4C`，解密表 `0x20AC4C..0x20AD4C`
     - `nsoa.self`（`nsoa`）：加密表 `0x1DE584..0x1DE684`，解密表 `0x1DE684..0x1DE784`
   - 当流头第二 u32（`token_count`）为 `0xFFFFFFFF` 时表示未压缩直存（见 `nsor/alchemy.dat`、`nsoa/pcvoice.dat`、`nsoa/soundTable.dat`）；其余 `event_script.dat` 全部 881 / 577 块及所有数据库表均为标准 16-bit Token-LZSS，4 字节对齐分块，全量解压与重压往返 0 失败。

---

## 3. 全量文本盘点（合计 75,444 条 / 1,193,686 字符）

产物位于 `outputs/text_json/`，按作品严格隔离并提供总表与分卷：
- 主篇总表：`outputs/text_json/nsor_all_text_zh_jp.json` + `nsor_by_source/*.json`
- 同捆篇总表：`outputs/text_json/nsoa_all_text_zh_jp.json` + `nsoa_by_source/*.json`
- 合集总表：`outputs/text_json/all_text_zh_jp.json` + `shared_param_sfo.json`

### 3.1 `nsor`《蒼き翼のシュバリエ》（50,789 条 / 39,682 去重日文 / 841,653 字符）

| 分卷 | 源容器与编码 | 记录数 | 日文字符数 | 关键结构与约束 |
| --- | --- | ---: | ---: | --- |
| `event_script` | `nsor/event_script.dat` (881 块, CP932) | 40,302 | 499,297 | 记录头 `u16 op + u16 line + u32 size`；含 op `121/138/139/140/141`，自动跳过纯 `@y\d+` 占位符 |
| `tablepack_exboard` | `exboard.dat` (stride=668, 2,376 行) | 4,752 | 241,757 | `title(38B @20)` / `desc(610B @58)` |
| `tablepack_item` | `item.dat` (stride=596, 692 行) | 2,076 | 25,158 | `name(38B @149)` / `unid_name(22B @187)` / `desc(387B @209)` |
| `tablepack_enemy` | `enemy.dat` (stride=3088, 125 行) | 746 | 8,343 | `name(28B @168)` / `unid_name(22B @196)` + 35×82B 技能槽 `@218` |
| `tablepack_floor` | `floor.dat` (stride=280, 73 行) | 377 | 1,729 | `floor/terrain1-2/trap1-2/area` (`@140..280`) |
| `tablepack_spell` | `spell.dat` (stride=232, 108 行) | 207 | 3,964 | `name(21B @48)` / `desc(163B @69)` |
| `tablepack_skill` | `skill.dat` (stride=128, 98 行) | 169 | 2,836 | `name(22B @8)` / `desc(98B @30)` |
| `tablepack_board` | `board.dat` (stride=682, 99 行) | 166 | 5,244 | `title(38B @34)` / `desc(610B @72)` |
| `tablepack_chrprof` | `chrprof.dat` (stride=768, 11 行) | 140 | 2,307 | 16 组 `6B header + 42B line` |
| `tablepack_trappoint` | `trappoint.dat` (stride=140, 139 行) | 135 | 2,815 | `desc(72B @68)` |
| `tablepack_class/race/partyskill/chrtbl/towndefault` | 5 张核心小表 (CP932) | 167 | 2,960 | `class.eng_name` / `race.eng_name` 默认锁定防破版 |
| `tutorial` | `nsor/tutorial.dat` (52 页, CP932) | 565 | 15,646 | 变长偏移页表容器 |
| `eboot_ui` | `decrypted/eboot.bin` (UTF-8) | 917 | 28,178 | `.rodata` (`0x1EE000..0x20C000`)，锁定 3 条调试串，按原字节长上限回写 |
| `trophy_sfm` | `NPWR18000_00/TROPHY.TRP` (UTF-8 XML) | 70 | 1,419 | 34 项奖杯 + 标题（仅提取，标注 `rebuild_supported=false`） |

> 内部开发表 `nsor/flag.dat` 与音频调试表 `table_bgm.gpd` / `table_se.gpd`（`DebugText` 列）已隔离，未混入玩家译文表。

### 3.2 `nsoa`《新釈・剣の街の異邦人》（24,653 条 / 18,025 去重日文 / 352,015 字符）

| 分卷 | 源容器与编码 | 记录数 | 日文字符数 | 关键结构与约束 |
| --- | --- | ---: | ---: | --- |
| `event_script` | `event_script.dat` (577 块, CP932) | 17,861 | 222,612 | 含 op `81`（1 或 2 段 4B 对齐男女主角双选项）、`97`（字符串 + 可选 4B `u32` 尾部 ID）、`99/111..114` |
| `tablepack_item` | `item.dat` (stride=248, 713 行) | 2,136 | 24,704 | `name(26B @0)` / `unid_name(26B @26)` / `desc(110B @52)` |
| `tablepack_enemy` | `enemy.dat` (stride=3256, 202 行) | 1,264 | 16,960 | `name(27B @202)` / `unid_name(27B @229)` + 37×81B 技能槽 `@256` |
| `tablepack_board` | `board.dat` (stride=386, 201 行) | 271 | 10,926 | `title(26B @24)` / `desc(336B @50)` |
| `tablepack_floor` | `floor.dat` (stride=544, 90 行) | 264 | 912 | 6 组地名/地形槽 `@394..544` |
| `tablepack_skill/spell/pskill/class/skillTree/race/preset` | 7 张系统表 (CP932) | 726 | 11,189 | 全部 11 张表非空恒等回写 100% 字节一致 |
| `tutorial` | `image.pac/help_tutorial.dat` (81 页, CP932) | 687 | 19,472 | 变长偏移页表容器 |
| `eboot_ui` | `decrypted/nsoa.self` (UTF-8) | 1,344 | 43,699 | `.rodata` (`0x1BB000..0x209000`)，锁定 28 条 `E:\works\...` 等调试串 |
| `trophy_sfm` | `NPWR10902_00/TROPHY.TRP` (UTF-8 XML) | 100 | 1,540 | 49 项奖杯 + 标题（仅提取） |

另提取共享 `sce_sys/param.sfo`（`TITLE`/`STITLE`，2 条，仅提取）。

---

## 4. 图片系统解析与全量提取（共 2,910 张 PNG）

两部作品全部 `2,316` 个 `.exg` 文件均为明文 **`EXGr`** 格式（无 EFC 截断容器，无残尾字节），仅含 `fmt=0`（32-bit BGRA，共 84 帧）与 `fmt=7`（8-bit 调色板自顶向下 BMP，`f2=1` 带 8-bit 调色板 Alpha、`f2=0` 全不透明，共 2,676 帧）：

| 归属 | 散落 `.exg` 帧数 | YPAC 内 `.exg` 帧数 | 原生散落 PNG | 奖杯图标 PNG | 合计 PNG |
| --- | ---: | ---: | ---: | ---: | ---: |
| `nsor`《蒼き翼のシュバリエ》 | 731（406 文件） | 673（19 包 / 672 文件） | 3 | 35 | **1,442** |
| `nsoa`《新釈・剣の街の異邦人》 | 554（436 文件） | 802（26 包 / 802 文件） | 4 | 50 | **1,410** |
| 共享 `sce_sys`（图标/LiveArea/53 页电子手册） | — | — | 58 | — | **58** |
| **总计** | **1,285** | **1,475** | **65** | **85** | **2,910** |

图片详单见 `analysis/image_manifest.json`；回写工具 `scripts/rebuild_exg.py` 已通过全部 84 帧 `fmt=0` 字节级无损、`fmt=7` 局部改图 0 框外像素污染及不透明 Alpha 拒绝校验，并通过目视检视图（世界地图、结局片尾、标题警示）确认通道顺序与透明度正确。

---

## 5. 字库系统与双向映射打通（EXF1 + TBL）

两部作品各自独立维护 2 套 `EXF1` 双层抗锯齿描边字库与 2 张 `11,529` 项双向编码表（`max_code = 0xFBFC`）：
- `nsor`：`fontdata_fontdata01.exp`（`30×30`, 半角 `15`, 原 `7,809` 字）与 `fontdata_fontdata02.exp`（`20×20`, 半角 `10`, 原 `7,809` 字）
- `nsoa`：`fontdata_fontdata01.exp`（`32×32`, 半角 `22`, 原 `7,788` 字 — 原厂略去 21 个半角 ASCII 字形）与 `fontdata_fontdata02.exp`（`24×24`, 半角 `17`, 原 `7,809` 字）

已完成全套简体中文注入实测（输出至 `outputs/font_demo/nsor/` 与 `outputs/font_demo/nsoa/`）：
- **全 GB2312 + 中文标点 + 扩展口语字（6,792 字，含 `啰` U+5570 与 `呣` U+5463）100% 覆盖**：`3,403` 个经标准 CP932 校验的原生槽位 + `3,380` 个空闲合法双字节 Shift-JIS 槽位 + `9` 个全语料未使用的 IBM 扩展槽位，全部位于 `<= 0xFBFC`，**无需修改可执行文件字库解析逻辑**。
- **`u2s -> s2u` 零冲突可逆 + 显式兼容别名记录**：清除原版 Shift_JIS-2004 vs CP932 冲突，确保全部 Unicode 出口往返无冲突（`u2s_asymmetric_entries = 0`），同时在 `table_sjis2uni.tbl` 中保留 `377` 个原版 CP932 多对一兼容别名（已在报告与元数据中单独标注，不夸大为双向严格 1-to-1 双射），100% 保留 `0x8140` 全角空格及全部原文字符（含 `nsor` `1,299` 个、`nsoa` `1,391` 个 UTF-8 语料字符）。
- 全部目标汉字使用微软雅黑常规体（`msyh.ttc`）统一渲染双层抗锯齿描边字形，并已目视检验 `preview_chinese_glyphs_fontdata01.png` 样张（简体与易错字无一错位）。

---

## 6. 端到端验证结果、独立审计闭环修复与剩余范围

### 2026-12-25 独立审计复核与修复落地（详见 `analysis/audit/PCSG01281-Main-Agent-Handoff.md`）
- **R01 防覆盖加固**：`extract_all_text.py` 写入前全量扫描主表、分游戏表、共享表及全部 `*_by_source/*.json`，遇到已有 `zh` 或损坏 JSON 一律中止零写入；`extract_all_images.py` 新增 `--force` 防覆盖保护。
- **R02 道具变量控制符补齐**：`CONTROL_RE` 增补 `@[A-Za-z][\x01-\x1f]`，完整捕获并严格校验 `nsoa` 全部 14 处 3 字节 `@i\x1f`（`40 69 1F`）标记；已重导文本 JSON 刷新 `controls` 字段（75,444 条 ID 与 `jp` 100% 不变）。
- **R03/R04 错版拦截与原子化构建**：`rebuild_text.py` 拒绝错游戏 JSON，支持 `--expect-min-replaced`；全部二进制目标改为内存全量预检 + 同级临时目录暂存读回（输出 `build_manifest.json`）+ 原子替换，失败时目标目录 0 残留文件。
- **R05 满调色板严格报错**：`exg_codec.py` 与 `rebuild_exg.py` 在 256/256 槽位全满且有新色时默认抛出 `ValueError`（杜绝静默偏色），`--allow-nearest-locked` / `--allow-outside-lossy` / `--force-bgra` / `--max-edit-diff` 改为显式可控并输出编辑区最大色差与 Alpha 差。
- **R06 字库扩展与表述修正**：补充 `啰`（U+5570）与 `呣`（U+5463）至双作全套 `EXF1` 与双向表（`6,792` 字，回收 9 个未用 IBM 槽），如实分列 `u2s_asymmetric_entries = 0` 与 `s2u_compat_aliases = 377`。
- **R07 误锁解锁与边界取舍**：收紧 `DEBUG_HINTS`，精准解锁 4 条玩家可见提示（`nsor` `0x202778`/`0x203124`、`nsoa` `0x1D8A08`/`0x1D9CBC`），保留 27 条开发路径/内部诊断与 18 条 `eng_name` 锁定（共 45 条，逐条写入 `lock_reason`）；不盲目扩采 1,800+ 条 ASCII/非日文候选符号。
- **图片无需重导**：审计独立逐像素复核已证实全部 2,910 张已导 PNG 0 像素差异、2,316 个 `EXGr` 原样回封 100% 字节一致，故保留原图集不重复导出。

### 自动化验收与未执行范围
- `scripts/verify_all_pipelines.py` 全量回归结果保存于 `analysis/roundtrip_verification.json`（覆盖 R01–R07 及双作完整负例，全部 PASS）。
- **尚未执行范围**：
  1. 75,444 条文本当前仍为 `zh` 为空的洁净日文基线（未擅自合并外部 Switch 译文，待明确指令后再启动 `nsoa` 迁移与人工精校）；
  2. 尚未执行 Vita3K 模拟器或 PS Vita 实机隔离副本加载顺序（01.10 散落覆盖优先级）、字库/折行渲染与双作切换验收。
