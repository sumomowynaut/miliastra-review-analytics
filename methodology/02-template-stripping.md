# 02 模板语剥离

> UGC 评论区普遍存在「勾选即自动附带」的默认文案，不剥离会导致体验类结论失真。

## 问题

玩家提交评论时先勾选「好评 / 差评」，再选择性填写文字。平台在勾选时自动附带一段固定文案，用户未输入内容。

这类评论不含产品信息，会同时抬高好评率、压低差评率，使分布向中间集中。

## 实测影响

奇域 `50105539813`，1532 条：

| 模板文案 | 条数 | 占比 |
|---|---|---|
| `非常优秀的奇域，推荐大家游玩~` | 725 | 占全部好评 59.8% |
| `奇域仍有待打磨，期待作者的更新~` | 104 | 占全部差评 32.6% |
| **合计** | **829** | **占总评论 54.1%** |

剥离前后对比：

| 指标 | 表观（含模板） | 真实（剥离后） | 差异 |
|---|---|---|---|
| 好评率 | 79.2% | 69.3% | −9.9pt |
| 差评率 | 20.8% | 30.7% | +9.9pt |
| 近 30 天差评率 | 27.4% | 42.0% | +14.6pt（滚动窗口，见 04） |
| 5月 → 10月差评率 | 7.9% → 26.7% | 13.9% → 42.2% | 由缓升转为三倍增长 |

官方公布的 79.2% 同样采用含模板口径，与本地计算一致，可用于校验采集完整性，不适用于评估体验。

## 基本原则

1. 模板文案从数据中识别，不做预设
2. 剥离后验证真实评论的唯一文本数
3. 双口径并列：表观口径对齐官方，真实口径用于结论
4. 代表评论仅从真实评论中选取
5. 分布类统计均基于真实评论
6. 报告中说明模板已剥离

## 自动探测

```python
import re
from collections import Counter

def normalize(s):
    """归一化标点，覆盖带或不带 ~ 的变体"""
    return re.sub(r'[~～。，,！!？?、\s]', '', s or '')

def detect_templates(details, min_count=8, max_len=60):
    """高频完全重复视为疑似模板"""
    counter = Counter(normalize(d["content"]) for d in details)
    templates = []
    for text, n in counter.most_common(50):
        if n < min_count: break
        if len(text) > max_len: continue
        if len(text) < 6: continue      # 模板通常为完整句子
        templates.append((text, n))
    return templates
```

判定依据：模板重复率接近 100%（725 条为同一句），真实评论重复率低（703 条对应 670 种唯一文本，4.7%）。

局限性：

- 短词可能误判（「好玩」「好」重复 7–9 次）
- 仅匹配完全一致的文本，措辞不同的变体需人工补充
- `min_count=8` 为绝对阈值，评论总量较小时会遗漏，可通过 `--extra-templates` 补充
- 仅处理长度 6–60 的文本

## 剥离

```python
# 用户补充的模板与自动探测结果合并（同一平台下不同奇域的模板可能不同）
TEMPLATES = {t for t, _ in detect_templates(details)} | set(user_supplied_templates)

def is_template(text):
    return normalize(text) in TEMPLATES

for d in details:
    d["is_template"] = is_template(d["content"])

raw  = details                                          # 表观：对齐官方口径
real = [d for d in details if not d["is_template"]]     # 真实：用于全部结论
```

## 验证

```python
uniq = len({normalize(d["content"]) for d in real})
dup_rate = 100 - uniq / len(real) * 100
print(f"{len(real)} 条真实评论 → {uniq} 种唯一文本，重复率 {dup_rate:.1f}%")
# 实测 703 → 670，重复率 4.7%
```

真实评论重复率偏高时，说明仍存在未识别的变体，需继续补充探测规则。

## 下游改造

模板剥离后，以下位置需同步修改：

| 位置 | 改法 | 未修改的后果 |
|---|---|---|
| 主题聚类 | 代表评论与排序仅使用 `real_neg` | 榜单被模板占满 |
| 痛点占比 | 分母由 `len(neg)` 改为 `len(real_neg)` | 占比偏高 |
| 时段 / 星期 / IP / 用户分布 | 全部基于 `real` | 分布被稀释 |
| 高赞好评 TOP | 排除模板 | 同一句文案占满榜单 |
| 月度趋势 | 双口径并列 | 无法识别真实变化 |

模板剥离而未同步修改下游，剥离本身不产生效果。
