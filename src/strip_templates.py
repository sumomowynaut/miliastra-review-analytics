"""
模板语探测与剥离 —— methodology/02-template-stripping.md 的实现

核心问题：UGC 评论区存在"用户勾选即自动附带"的默认文案。
不剥离会让所有体验结论失真（实测差评率被低估 9.9pt）。

设计要点：
  · 模板从数据里自动探测，不硬编码任何平台文案
  · 支持用户补充（同一平台不同内容模板可能不同）
  · 剥离后自动验证，未命中率与重复率都会报告
"""

import re
from collections import Counter

# 归一化时剥离的标点与空白（抓"带/不带 ~"的变体）
_PUNCT = re.compile(r"""[~～。，,！!？?、；;：:""''（）()\[\]【】\s·…—\-]""")


def normalize(text):
    """归一化：去掉标点空白，用于识别同一句话的变体"""
    return _PUNCT.sub("", text or "")


def detect_templates(details, min_count=8, max_len=60, min_len=6, top_n=50):
    """
    自动探测疑似模板文案。

    启发式依据：
      · 模板重复率接近 100%（实测 725 条同一句）
      · 真实评论重复率很低（703 条 → 670 种唯一，重复率 4.7%）

    返回 [(归一化文本, 命中次数), ...]，按次数降序
    """
    counter = Counter(normalize(d.get("content", "")) for d in details)
    templates = []
    for text, n in counter.most_common(top_n):
        if n < min_count:
            break
        if not (min_len <= len(text) <= max_len):
            continue
        templates.append((text, n))
    return templates


def classify_templates(details, extra_templates=None, min_count=8,
                       min_len=6, max_len=60, verbose=True):
    """
    把评论分为「模板」和「真实」两类。

    extra_templates : 用户手动补充的模板（补充而非替换自动探测结果）
    返回 (template_set, stats)
    """
    auto = detect_templates(details, min_count=min_count,
                            min_len=min_len, max_len=max_len)
    template_set = {t for t, _ in auto}
    auto_counts = dict(auto)

    user_added = []
    user_added_samples = {}
    for t in (extra_templates or []):
        key = normalize(t)
        if key and key not in template_set:
            template_set.add(key)
            user_added.append(key)
            user_added_samples[key] = t

    for d in details:
        d["is_template"] = normalize(d.get("content", "")) in template_set

    real = [d for d in details if not d["is_template"]]
    template_rows = [d for d in details if d["is_template"]]

    # 验证：真实评论里应该几乎没有重复了
    uniq = len({normalize(d.get("content", "")) for d in real})
    dup_rate = 100 - (uniq / len(real) * 100) if real else 0.0

    # 归一化文本用于匹配，展示时用一条原始文案（保留标点）
    sample_by_key = {}
    for d in template_rows:
        sample_by_key.setdefault(normalize(d.get("content", "")),
                                 d.get("content", ""))
    templates = [
        {
            "text": t,
            "sample": sample_by_key.get(t, t),
            "count": n,
            "pct_of_templates": n / len(template_rows) * 100 if template_rows else 0,
        }
        for t, n in auto
    ]

    stats = {
        "total": len(details),
        "template_count": len(template_rows),
        "template_pct": len(template_rows) / len(details) * 100 if details else 0,
        "real_count": len(real),
        "real_unique": uniq,
        "real_dup_rate": dup_rate,
        "auto_detected": auto_counts,
        "user_added": user_added,
        "user_added_samples": user_added_samples,
        "user_added_counts": {
            t: sum(1 for d in template_rows
                   if normalize(d.get("content", "")) == t)
            for t in user_added
        },
        "templates": templates,
        "top_templates": templates[:5],
    }

    if verbose:
        print(f"模板 {stats['template_count']}/{stats['total']} "
              f"({stats['template_pct']:.1f}%) | "
              f"真实 {stats['real_count']} → {uniq} 种唯一, 重复率 {dup_rate:.1f}%")
        for t in stats["templates"]:
            print(f"  · [{t['count']}次, {t['pct_of_templates']:.1f}%] {t['sample']}")
        if user_added:
            print(f"  用户补充 {len(user_added)} 条")
        if dup_rate > 15:
            print(f"  [WARN] 真实评论重复率 {dup_rate:.1f}% 偏高，可能还有模板变体未探测到")

    return template_set, stats


def wilson_ci(k, n, z=1.96):
    """
    Wilson 95% 置信区间，返回 (下界%, 上界%)。

    为什么需要：单个比率是点估计。n=30 时，一个 50% 的比率
    95% 区间是 33%~67% —— 宽 34pt，几乎无法支撑任何比较。
    报告里给出区间，读者才能判断"两个月的差评率是否真的有差别"。
    """
    import math
    if not n:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - m) * 100, 1), round(min(1.0, c + m) * 100, 1))


def dual_rates(details):
    """
    双口径统计 —— 表观（对齐官方）与真实（用于结论）。
    报告时两个都要给，并附 95% 置信区间。
    """
    def rate(rows, key):
        if not rows:
            return 0.0
        return sum(1 for r in rows if r.get(key)) / len(rows) * 100

    apparent_good = rate(details, "is_recommend")
    real = [d for d in details if not d.get("is_template")]
    real_good = rate(real, "is_recommend")

    real_good_n = sum(1 for r in real if r.get("is_recommend"))
    app_good_n = sum(1 for r in details if r.get("is_recommend"))

    return {
        "apparent": {
            "total": len(details),
            "good_rate": apparent_good,
            "bad_rate": 100 - apparent_good,
            "good_ci": wilson_ci(app_good_n, len(details)),
            "bad_ci": wilson_ci(len(details) - app_good_n, len(details)),
        },
        "real": {
            "total": len(real),
            "good_rate": real_good,
            "bad_rate": 100 - real_good,
            "good_ci": wilson_ci(real_good_n, len(real)),
            "bad_ci": wilson_ci(len(real) - real_good_n, len(real)),
        },
        "delta_bad_rate": (100 - real_good) - (100 - apparent_good),
    }


def cochran_armitage(counts, totals):
    """
    Cochran-Armitage 趋势检验（等间距得分）。

    用于判断「差评率是否随月份单调变化」，比首末两点相减稳健得多：
    它把中间月份的信息也用上，且给出显著性。

    返回 (z, p)。样本不足或比例退化时返回 (0.0, 1.0)。
    """
    import math
    k = len(counts)
    if k < 2 or sum(totals) == 0:
        return (0.0, 1.0)
    scores = list(range(k))
    N = sum(totals)
    R = sum(counts)
    p = R / N
    if p in (0.0, 1.0):
        return (0.0, 1.0)
    num = sum(s * (c - t * p) for s, c, t in zip(scores, counts, totals))
    var = p * (1 - p) * (
        sum(t * s * s for t, s in zip(totals, scores))
        - sum(t * s for t, s in zip(totals, scores)) ** 2 / N
    )
    if var <= 0:
        return (0.0, 1.0)
    z = num / math.sqrt(var)
    pval = math.erfc(abs(z) / math.sqrt(2))
    return (round(z, 2), float(f"{pval:.3g}"))


def group_by_month(details, real_only=True):
    """
    按月分组，返回双口径的绝对量与占比，并附 95% 置信区间。

    绝对量与占比必须并排 —— 占比会被分母稀释（见 04-trend-pitfalls.md）。
    CI 也必须给 —— 没有区间时，读者无法判断两个月的差异是否真实。
    """
    buckets = {}
    for d in details:
        if real_only and d.get("is_template"):
            continue
        date = d.get("date", "")
        month = date[:7] if len(date) >= 7 else "unknown"
        b = buckets.setdefault(month, {"total": 0, "good": 0, "bad": 0})
        b["total"] += 1
        if d.get("is_recommend"):
            b["good"] += 1
        else:
            b["bad"] += 1

    rows = []
    # 缺日期的行归到 unknown，排在最前 —— 不能让它冒充「最近一个月」
    for month in sorted(buckets, key=lambda m: (m != "unknown", m)):
        b = buckets[month]
        lo, hi = wilson_ci(b["bad"], b["total"])
        rows.append({
            "month": month,
            "total": b["total"],
            "good": b["good"],
            "bad": b["bad"],
            "bad_pct": b["bad"] / b["total"] * 100 if b["total"] else 0,
            "bad_ci": (lo, hi),
            "good_pct": b["good"] / b["total"] * 100 if b["total"] else 0,
            "sample_note": "" if b["total"] >= 30 else f"样本不足({b['total']})",
        })

    # 相邻月 CI 是否重叠 —— 全部重叠时不能说「逐月恶化」
    for i in range(1, len(rows)):
        prev, cur = rows[i - 1], rows[i]
        if prev["month"] == "unknown" or cur["month"] == "unknown":
            cur["ci_overlap_prev"] = None
            continue
        cur["ci_overlap_prev"] = not (cur["bad_ci"][0] > prev["bad_ci"][1]
                                      or prev["bad_ci"][0] > cur["bad_ci"][1])
    return rows


def monthly_trend_test(monthly_rows):
    """
    对月度真实差评率做趋势检验，返回 {z, p, note}。

    只看首末两点的差值不足以支撑「在恶化」——中间可能反复。
    趋势检验把每个月都用上，给出一个显著性水平。
    """
    rows = [r for r in monthly_rows if r.get("month") != "unknown"]
    if len(rows) < 2:
        return {"z": 0.0, "p": 1.0, "note": "月份不足，未做趋势检验"}
    z, p = cochran_armitage([r["bad"] for r in rows], [r["total"] for r in rows])
    overlaps = [r for r in rows[1:] if r.get("ci_overlap_prev")]
    if p < 0.05:
        note = (f"Cochran-Armitage 趋势检验 z={z}, p={p}：趋势显著")
    else:
        note = (f"Cochran-Armitage 趋势检验 z={z}, p={p}：趋势不显著，"
                f"不宜表述为「持续恶化」")
    if overlaps:
        note += f"；但相邻月 95% 置信区间有 {len(overlaps)} 处重叠，逐月比较不足以单独下结论"
    return {"z": z, "p": p, "note": note}
