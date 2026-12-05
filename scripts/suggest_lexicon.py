#!/usr/bin/env python3
"""
从分析结果中提取领域词典候选词

未命中的评论通常集中指向若干领域术语（棋子名、机制名、功能名）。
本脚本按「区分度」而非「词频」排序，输出候选词与例句，供人工筛选。

用法：
  python scripts/suggest_lexicon.py out/<LEVEL_ID>/analysis.json
  python scripts/suggest_lexicon.py out/<LEVEL_ID>/analysis.json --top 40
  python scripts/suggest_lexicon.py out/<LEVEL_ID>/analysis.json --emit my_domain.json

设计说明：
  · 不自动生成词典。中文分词需要额外依赖，且自动提取的候选词误报率高，
    最终仍需人工判断（见 methodology/03「词典负责召回，人工负责裁决」）。
  · 排序依据是「在未命中评论中的出现率 ÷ 在已命中评论中的出现率」。
    只在未命中里反复出现的词，更可能是词典缺失的领域术语；
    两边都常见的词（「游戏」「问题」）区分度低，排在后面。
"""

import argparse
import json
import os
import re
import sys
from collections import Counter

# Windows 控制台默认 GBK，输出候选词与例句时会抛 UnicodeEncodeError。
# 这里统一按 UTF-8 输出，无法编码的字符替换而非中断。
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (ValueError, OSError):
        pass

# 常见虚词与泛用词，不参与候选
STOPWORDS = {
    "这个", "那个", "什么", "怎么", "为什么", "可以", "没有", "不是", "就是",
    "还是", "真的", "感觉", "觉得", "我们", "你们", "他们", "自己", "时候",
    "现在", "已经", "应该", "希望", "建议", "一直", "然后", "但是", "所以",
    "因为", "如果", "虽然", "而且", "或者", "还有", "一个", "一次", "一下",
    "有点", "一点", "非常", "特别", "比较", "很多", "一些", "这种", "那种",
    "游戏", "作者", "玩家", "问题", "东西", "情况", "时候", "地方", "功能",
    "能不能", "可不可以", "有没有", "是不是", "要不要", "会不会",
    # 诉求类套话，出现在任何主题里，不构成领域术语
    "希望可以", "希望", "可以", "建议", "感觉", "觉得", "应该", "需要",
    "优化", "改进", "改一下", "加个", "增加", "减少", "调整", "修复",
    "能不能加", "可不可以加", "为什么", "怎么办", "什么时候", "什么玩意",
    "好好玩", "好玩", "不错", "挺好", "还行", "太好玩",
    # 常见虚词片段（n-gram 会切出这些不完整组合）
    "希望可", "望可以", "为什么有", "什么时", "么时候", "不知道",
    "同一", "不过", "永远", "我输了", "没一个", "结束了", "不能走",
    "可以增", "以增加", "玩不了", "打不过", "太慢了", "不好",
}

# 只保留汉字片段
_CJK = re.compile(r"[一-鿿]+")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def split_reviews(analysis, raw):
    """
    区分「已命中」与「未命中」的真实差评。

    优先使用 analysis.json 的 coverage.unmatched_texts（完整未命中原文）。
    该字段由 analyze.py 输出；旧版本产出中没有，此时退回用
    unmatched_samples 与 unmatched_clusters 中的文本近似匹配，
    但只能覆盖未命中集合的一小部分，候选词质量会明显下降。
    """
    cov = analysis.get("coverage", {})

    full = cov.get("unmatched_texts")
    if full:
        unmatched_set = {(u.get("text") or "") for u in full}
        neg = [r for r in raw
               if not r.get("is_recommend") and not r.get("is_template")]
        unmatched = [r for r in neg if (r.get("content") or "") in unmatched_set]
        matched = [r for r in neg if (r.get("content") or "") not in unmatched_set]
        return unmatched, matched, True

    # 旧产出：只能用样本近似
    marked = {s["text"] for s in cov.get("unmatched_samples", [])}
    marked |= {c["sample"] for c in cov.get("unmatched_clusters", [])}
    neg = [r for r in raw
           if not r.get("is_recommend") and not r.get("is_template")]
    unmatched = [r for r in neg if (r.get("content") or "")[:60] in marked]
    matched = [r for r in neg if (r.get("content") or "")[:60] not in marked]
    return unmatched, matched, False


def ngrams(text, lo=2, hi=6):
    """提取 2–4 字候选片段"""
    out = set()
    for seg in _CJK.findall(text or ""):
        for n in range(lo, hi + 1):
            for i in range(len(seg) - n + 1):
                out.add(seg[i:i + n])
    return out


def score_candidates(unmatched_texts, matched_texts, lo=2, hi=6):
    """
    按区分度排序候选词。

    unmatched_rate = 含该词的未命中评论数 / 未命中评论总数
    matched_rate   = 含该词的已命中评论数 / 已命中评论总数
    score          = unmatched_rate / (matched_rate + 0.01) × 词长权重
    """
    n_u = max(1, len(unmatched_texts))
    n_m = max(1, len(matched_texts))

    u_count, m_count = Counter(), Counter()
    for t in unmatched_texts:
        u_count.update(ngrams(t, lo, hi))
    for t in matched_texts:
        m_count.update(ngrams(t, lo, hi))

    scored = []
    for w, uc in u_count.items():
        if uc < 2 or w in STOPWORDS:
            continue
        ur = uc / n_u
        mr = m_count.get(w, 0) / n_m
        # 词长加权：同等区分度下更长的片段信息量更大
        length_w = 1.0 + 0.25 * (len(w) - lo)
        scored.append({
            "word": w,
            "in_unmatched": uc,
            "in_matched": m_count.get(w, 0),
            "score": round(ur / (mr + 0.01) * length_w, 2),
        })

    scored.sort(key=lambda x: (-x["score"], -len(x["word"])))
    return scored


def drop_substrings(scored, texts, min_cover=0.8):
    """
    剔除 n-gram 产生的碎片。

    「手柄没有适配」会被切成「手柄」「柄没」「没有适」等多个片段；
    「突然就输了」会同时产出「突然就输」和「然就输了」两个错位重叠的片段。
    这些碎片单独看都有区分度，但都不是完整词。

    判据：若某个候选词的绝大多数出现，都能被另一个更长的候选覆盖
    （长词是该次出现所在句子的子串），说明它只是长词的一部分。

    覆盖率 = 被长词覆盖的出现次数 / 总出现次数；超过 min_cover 即丢弃。
    """
    kept = []
    for cand in scored:
        w = cand["word"]
        hits = [t for t in texts if w in t]
        if not hits:
            continue

        covered = 0
        for t in hits:
            # 该句中是否存在更长的候选，且包含 w
            for other in scored:
                o = other["word"]
                if len(o) > len(w) and o in t and w in o:
                    covered += 1
                    break
        if hits and covered / len(hits) >= min_cover:
            continue        # 几乎总被更长候选覆盖，视为碎片
        kept.append(cand)
    return kept


def examples(word, texts, limit=2):
    """给出包含该词的例句"""
    out = []
    for t in texts:
        if word in (t or ""):
            out.append((t or "")[:50])
            if len(out) >= limit:
                break
    return out


def main():
    ap = argparse.ArgumentParser(
        description="从分析结果中提取领域词典候选词")
    ap.add_argument("analysis", help="analysis.json 路径")
    ap.add_argument("--raw", help="raw_public.json 路径，默认与 analysis 同目录")
    ap.add_argument("--top", type=int, default=30, help="输出候选词数量")
    ap.add_argument("--category", default="规则与玩法",
                    help="候选词归属的类别，用于 --emit")
    ap.add_argument("--emit", help="写出词典 JSON 的路径（人工筛选后再用）")
    args = ap.parse_args()

    analysis = load(args.analysis)
    raw_path = args.raw or os.path.join(
        os.path.dirname(os.path.abspath(args.analysis)), "raw_public.json")
    if not os.path.exists(raw_path):
        print(f"[ERROR] 找不到 {raw_path}")
        print("        需要 raw_public.json 才能区分已命中与未命中评论。")
        return 1

    raw = load(raw_path)
    rows = raw["rows"] if isinstance(raw, dict) and "rows" in raw else raw

    unmatched, matched, complete = split_reviews(analysis, rows)

    cov = analysis.get("coverage", {})
    print(f"真实差评 {len(unmatched) + len(matched)} 条 | "
          f"词典覆盖率 {cov.get('coverage', 0):.1f}% | "
          f"未命中 {cov.get('unmatched', 0)} 条")
    print(f"可用于分析的未命中样本 {len(unmatched)} 条"
          + ("" if complete else "（旧版产出，仅含部分样本）") + "\n")

    if not complete:
        print("[WARN] analysis.json 缺少 coverage.unmatched_texts，只能使用样本近似。")
        print("       重新运行 analyze.py 可输出完整未命中原文，候选词质量会明显提升。\n")

    if not unmatched:
        print("没有可用的未命中样本。")
        return 0

    u_texts = [r.get("content") or "" for r in unmatched]
    m_texts = [r.get("content") or "" for r in matched]
    scored = score_candidates(u_texts, m_texts)
    cands = drop_substrings(scored, u_texts)[:args.top]

    print(f"{'候选词':<8}{'未命中':>6}{'已命中':>7}{'区分度':>8}  例句")
    print("-" * 72)
    for c in cands:
        ex = examples(c["word"], u_texts, 1)
        print(f"{c['word']:<8}{c['in_unmatched']:>6}{c['in_matched']:>7}"
              f"{c['score']:>8.2f}  {ex[0] if ex else ''}")

    print("\n提示：区分度高的词通常是领域术语；区分度接近 1 的多为通用词，")
    print("      不加入词典也不会显著影响覆盖率。")

    if args.emit:
        picked = [c["word"] for c in cands if c["score"] >= 2.0]
        payload = {
            "_comment": "由 suggest_lexicon.py 生成，需人工筛选后使用",
            "category": args.category,
            "keywords": picked,
            "ignore": [],
        }
        with open(args.emit, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"\n已写出 {args.emit}（{len(picked)} 个候选词，区分度 ≥ 2.0）")
        print("使用前请逐条确认，剔除误报后再运行 analyze.py。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
