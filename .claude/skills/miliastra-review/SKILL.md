---
name: miliastra-review
description: |
  分析《原神·千星奇域》关卡的玩家评论：采集米游社公开接口的评论数据，
  剥离系统默认模板后做双口径统计、痛点聚类与趋势分析，输出 Excel 报告与 HTML 看板。
  当用户要求分析某个奇域的评价、导出评论数据、生成评论看板或日报，
  或给出奇域 ID（9-11 位数字）要求查看玩家反馈时使用。
  不适用于原神本体数据、其他游戏或需要登录凭证的数据源。
---

# 奇域评论分析

输入一个奇域 ID，输出评论分析报告。

## 前置检查

确认工作目录是本项目根目录（存在 `src/analyze.py` 与 `src/crawl.py`）。
依赖仅 `openpyxl`，缺失时执行 `pip install -r requirements.txt`。

## 执行流程

### 1. 采集

```bash
python src/crawl.py <LEVEL_ID> --out data/raw.json
```

采集完成后检查终端输出：

- `degraded` 必须为 `false`
- `count_matches_total` 必须通过
- 好评率与官方对齐（`goodrate_aligned`）

任一项不通过时停止，向用户报告具体是哪项失败，不要继续分析。

采集耗时与评论量成正比（1500 条约 90 次请求，1–3 分钟）。不要并发执行多次采集。

### 2. 首轮分析

```bash
python src/analyze.py --raw data/raw.json --outdir out
```

读取终端输出的覆盖率。低于 70% 时进入第 3 步；达到 70% 可直接跳到第 4 步。

### 3. 补充领域词典

```bash
python scripts/suggest_lexicon.py out/<LEVEL_ID>/analysis.json
```

脚本输出候选词与例句。据此判断哪些是领域术语，写入词典：

```bash
cp templates/domain_example.json my_domain.json
```

编辑后复跑：

```bash
python src/analyze.py --raw data/raw.json --outdir out --domain-lexicon my_domain.json
```

筛选规则：

- 收录：区分度 ≥ 2 且为完整词（如「手柄」「判输」「每回合」）
- 排除：单字词、纯情绪词（放入 `ignore`）、通用虚词
- 目标：覆盖率 ≥ 70%，且最大类别不超过已分类评论的 50%

最多重复两轮。仍达不到 70% 时，如实告知用户词典方法已接近上限，剩余未命中需要人工阅读。

### 4. 交付

产出位于 `out/<LEVEL_ID>/`：

| 文件 | 用途 |
|---|---|
| `千星奇域<ID>_数据报告.xlsx` | Excel 报告，7 个工作表 |
| `千星奇域<ID>_看板.html` | 单文件看板，可直接发给他人 |
| `analysis.json` | 结构化结果 |
| `raw_public.json` | 脱敏后的完整数据 |

产出默认脱敏（UID 哈希、昵称替换、行级 IP 移除），可直接对外分享。评论正文保留原文。

## 结论表述

向用户汇报时遵循以下规则：

1. **双口径并列**。同时给出表观好评率（与官方一致）与真实差评率（剥离模板后）。
2. **比率附区间**。月度比率给出 95% 置信区间；区间重叠时不说「逐月恶化」。
3. **样本量标注**。分组样本低于 30 时明确说明，不据此下结论。
4. **区分陈述类型**。官方数据、玩家原话、分析推断分开表述。
5. **不预设结论**。覆盖率低于 70% 时，先说明「词典覆盖不足，以下结论可能不完整」。

## 常见误操作

| 误操作 | 后果 |
|---|---|
| 用表观好评率评价体验 | 系统模板会掩盖真实差评率，低估可达 10pt 以上 |
| 单趟排序采集 | 遗漏约 10% 数据且不报错 |
| 把纯情绪词加入功能类别 | 挤占真实问题的排序位置 |
| 领域词典放单字词 | 覆盖率虚高，分类质量下降 |
| 只看差评占比不看绝对量 | 占比下降可能只是评论总量减少 |

## 详细文档

- [调研新关卡](../../../docs/new-stage-guide.md)
- [01 数据完整性](../../../methodology/01-data-integrity.md)
- [02 模板语剥离](../../../methodology/02-template-stripping.md)
- [03 痛点聚类](../../../methodology/03-topic-clustering.md)
- [04 趋势分析](../../../methodology/04-trend-pitfalls.md)
- [05 结论的写法](../../../methodology/05-verify-before-concluding.md)
- [06 交付物检查](../../../methodology/06-delivery-checklist.md)
