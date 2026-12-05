# 方法论 · 02 模板语剥离

> UGC 评论区普遍有「勾选即自动附带」的默认文案。不剥离，所有体验结论都会失真。

## 问题

玩家提交评论时先勾「好评 / 差评」，再选择性填文字。平台在勾选时就自动附上一段固定文案，用户一个字没打。

这些没有信息量的评论混在数据里，把好评率和差评率都往中间拉。

## 实测影响

奇域 `50105539813`，1532 条：

| 模板文案 | 条数 | 占比 |
|---|---|---|
| `非常优秀的奇域，推荐大家游玩~` | 725 | 占全部好评 59.8% |
| `奇域仍有待打磨，期待作者的更新~` | 104 | 占全部差评 32.6% |
| **合计** | **829** | **占总评论 54.1%** |

剥离前后：

| 指标 | 表观（含模板） | 真实（剥离后） | 差异 |
|---|---|---|---|
| 好评率 | 79.2% | 69.3% | −9.9pt |
| 差评率 | 20.8% | 30.7% | +9.9pt |
| 近 30 天差评率 | 27.4% | 42.0% | +14.6pt（滚动窗口，见 04） |
| 5月 → 10月差评率 | 7.9% → 26.7% | 13.9% → 42.2% | 从「缓升」变「翻三倍」 |

官方公布的 79.2% 也是含模板口径，和本地计算结果一致（可以用来校验抓取完整性），但不能用来判断体验。

## 基本原则

1. 不要预设文案，从数据里识别
2. 剥离后要验证：检查真实评论的唯一文本数
3. 双口径都报：表观对齐官方，真实用于结论
4. 代表评论只从真实评论里选
5. 所有分布类统计都用真实评论
6. 报告里写明已剥离，否则读者会以为算错了

## 自动探测模板

```python
import re
from collections import Counter

def normalize(s):
    """归一化标点，能抓到带/不带 ~ 的变体"""
    return re.sub(r'[~～。，,！!？?、\s]', '', s or '')

def detect_templates(details, min_count=8, max_len=60):
    """高频完全重复视为疑似模板"""
    counter = Counter(normalize(d["content"]) for d in details)
    templates = []
    for text, n in counter.most_common(50):
        if n < min_count: break
        if len(text) > max_len: continue
        if len(text) < 6: continue      # 模板通常是完整句子
        templates.append((text, n))
    return templates
```

依据：模板的重复率接近 100%（725 条全是同一句），而真实评论重复率很低（703 条 → 670 种唯一文本，4.7%）。

局限性：

- 短词会误判（「好玩」「好」重复 7–9 次）
- 只抓完全一致，措辞不同的变体需要人工补
- `min_count=8` 是绝对阈值，评论总量很小时会漏，用 `--extra-templates` 补
- 只处理长度 6–60 的文本

## 剥离

```python
# 用户补充的模板与自动探测结果合并（同一平台不同奇域模板可能不同）
TEMPLATES = {t for t, _ in detect_templates(details)} | set(user_supplied_templates)

def is_template(text):
    return normalize(text) in TEMPLATES

for d in details:
    d["is_template"] = is_template(d["content"])

raw  = details                                          # 表观：对齐官方口径
real = [d for d in details if not d["is_template"]]     # 真实：用于一切结论
```

## 验证剥干净了

```python
uniq = len({normalize(d["content"]) for d in real})
dup_rate = 100 - uniq / len(real) * 100
print(f"{len(real)} 条真实评论 → {uniq} 种唯一文本，重复率 {dup_rate:.1f}%")
# 实测 703 → 670，重复率 4.7%
```

真实评论仍有大量重复，说明还有变体没识别出来，继续补探测。

## 必须同步改造的下游

| 位置 | 改法 | 漏了会怎样 |
|---|---|---|
| 主题聚类 | 代表评论、排序只用 `real_neg` | 榜单被模板占满 |
| 痛点占比 | 分母从 `len(neg)` 换成 `len(real_neg)` | 占比虚高 |
| 时段 / 星期 / IP / 用户分布 | 全部基于 `real` | 分布被冲淡 |
| 高赞好评 TOP | 排除模板 | 被同一句话占满 |
| 月度趋势 | 双口径并列 | 看不出真实恶化 |

只剥离模板、不改下游，等于白剥。上面每一处都要跟着改。
