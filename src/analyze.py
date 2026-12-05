"""
主分析流程 —— 输入一个奇域 ID，产出可信的体验分析

用法：
  python analyze.py --level-id 50105539813          # 真实抓取（需网络）
  python analyze.py --fixture fixtures/sample_chess_30.json  # 使用脱敏样例运行
  python analyze.py --level-id xxx --outdir out/xxx

产出：
  out/<id>/raw.json            原始数据（不进 git）
  out/<id>/analysis.json       分析结果
  out/<id>/report.xlsx        Excel 报告
  out/<id>/dashboard.html      自包含看板
"""

import argparse
import json
import os
import sys
import re
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from crawler import crawl
from strip_templates import (classify_templates, dual_rates, group_by_month,
                             monthly_trend_test, wilson_ci)
import anonymize
import schema as schema_mod
import domain_lexicon
from excel_report import build_excel, verify_excel
from dashboard import build_dashboard, verify_dashboard

# 痛点词典 —— 允许重叠，最终由人工裁决（见 03-topic-clustering.md）
# 词典必须按实际数据扩充 —— 象棋案例里最大的盲区是「玩法与规则」
# （超时判负、将军次数限制、开始键缺失），初版没有覆盖。
CATEGORIES = {
    "操作手感": ["卡", "延迟", "掉帧", "失灵", "判定", "碰撞", "操作", "转向", "手感"],
    "性能与稳定性": ["卡顿", "卡死", "闪退", "加载", "崩溃", "黑屏"],
    "内容与深度": ["单调", "无聊", "简单", "重复", "缺少", "太少", "内容", "敷衍", "没做完"],
    "关卡设计": ["难度", "太难", "太简单", "死", "卡关", "地图", "路线", "解法", "无解"],
    "音画体验": ["音", "画质", "贴图", "模型", "特效", "music", "ugly"],
    "ui与交互": ["ui", "界面", "按钮", "菜单", "交互", "开始键", "开始"],
    # ★ 规则与玩法缺陷 —— 竞智/策略类关卡的核心痛点
    "规则与玩法": [
        "规则", "机制", "bug", "错误", "异常", "失效", "不能", "无法", "没法",
        "超时", "判负", "判赢", "自动判", "限制", "禁止", "不允许", "强制",
        "将军", "次数", "计时", "分钟", "退出", "重开", "重连",
        "匹配", "联机", "单人", "多人", "对手", "公平", "作弊", "耍赖",
        "没有", "缺少", "设置", "选项",
        # 棋类通用机制词。这类词在竞智类关卡里指向具体规则缺陷，
        # 不放进领域词典 —— 否则换一个棋类关卡就要重新维护一遍。
        "老将", "将帅", "照脸", "对脸", "王不见王", "怼脸",
        "长将", "长捉", "连将", "认输", "投降", "悔棋",
    ],
    "合规与审核": ["过审", "审核", "违规", "下架", "封", "封号", "封禁", "误封"],
    # ★ 纯情绪吐槽 —— 单独归类，不混入功能类别
    #   这类评论没有可行动的产品信息，混进去会污染痛点排序。
    #   单列出来是为了让"未命中"里剩下的确实是产品问题。
    "情绪化吐槽": ["垃圾", "恶心", "白痴", "脑瘫", "离谱", "依托", "答辩",
                    "rz", "屑", "难看", "烂", "有病", "什么玩意", "做的啥"],
}

# 泛词 —— 跨类别通用，几乎出现在任何负面评论里。
#
# 「没有」「不能」「缺少」本身不代表任何类别，只表示"有缺失"。
# 如果让它们参与类别归属，会出现两类错误：
#   1. 泛词多的类别碾压泛词少的类别（「设置里没有选项，按钮点不动」判成规则问题）
#   2. 泛词单独成类（「这个音效没有」判成规则问题，而不是音画问题）
#
# 处理方式：泛词只作为"有缺陷"的信号，权重记 0，不参与类别竞争；
# 一个类别如果只靠泛词命中，视为未命中。
GENERIC_WORDS = {
    "没有", "不能", "缺少", "无法", "没法", "限制", "设置", "选项",
    "内容", "机制", "错误", "异常", "失效", "次数", "强制",
    # 「简单」在「内容与深度」里指"内容浅"，在「关卡设计」里指"难度低"，
    # 单独出现无法判断是哪一个（「简单人机太难打」说的是人机，不是内容浅）。
    "简单",
}

# 关键词权重：具体词 1.0，短词 0.5（单字词在中文里误命中率高）
SPECIFIC_WEIGHT = 1.0
SHORT_WEIGHT = 0.5

# 否定语境 —— 只否定「缺陷本身」，不能把整句丢掉。
#
# 旧实现只要评论里出现「不错 / 还行 / 没难度」就把整条从类别里删除，
# 导致「画面不错但太卡」这类混合评价被静默丢弃，覆盖率还把这条算作已覆盖。
# 正确做法：只判断关键词所在的那个短语是否被否定成正面表述。
#
# 注意：「没难度」「不好玩」仍然是差评（只是换了维度），不能算正面。
NEGATED_DEFECTS = {
    "不卡", "不卡顿", "不闪退", "不崩溃", "不延迟", "不掉帧",
    "没有卡顿", "没卡顿", "没有闪退", "没闪退",
    "没有崩溃", "没崩溃", "没有延迟", "没延迟",
    "没有掉帧", "没掉帧", "没有bug", "没bug",
    "不无聊", "不单调",
}


def _strip_negated_defects(text):
    """
    先移除「不卡」「没有卡顿」这类正面表述，再做关键词匹配。

    这样「没有卡顿」不会因为包含「卡」而被算成操作手感；
    同一句里别处的「太卡了」仍然会保留下来。
    """
    for phrase in sorted(NEGATED_DEFECTS, key=len, reverse=True):
        text = text.replace(phrase, " ")
    return text


def _match_categories(text, cats):
    """返回 {类别: [命中的关键词, ...]} —— 允许一条评论命中多个类别

    泛词（GENERIC_WORDS）不参与匹配：它们只说明"有缺失"，不指向任何类别。
    """
    text = _strip_negated_defects(text)
    hits = {}
    for cat, kws in cats.items():
        matched = [k for k in kws
                   if k.lower() in text and k not in GENERIC_WORDS]
        if matched:
            hits[cat] = matched
    return hits


def _kw_weight(kw):
    """关键词权重：单字词在中文里误命中率高，权重减半"""
    return SPECIFIC_WEIGHT if len(kw) >= 2 else SHORT_WEIGHT


def _primary_category(hits):
    """
    多类别命中时选一个主类别。

    排序依据（依次）：
      1. 命中词的最高权重（具体词 > 单字词）
      2. 加权得分（权重和，避免"命中词多"碾压"命中词准"）
      3. 最长关键词长度
      4. 词典顺序（稳定排序）

    旧实现用「命中词数量」做次排序，导致泛词多的类别获胜 ——
    「设置里没有选项，按钮点不动」会被判成规则问题，而不是 UI 问题。
    现在泛词不参与匹配，且用权重和而非个数，这条错误不再出现。

    其余命中类别记录在 overlap 里，供人工复核。
    """
    ranked = []
    for order, (cat, matched) in enumerate(hits.items()):
        weights = [_kw_weight(k) for k in matched]
        ranked.append((max(weights), round(sum(weights), 3),
                       max(len(k) for k in matched), -order, cat))
    ranked.sort(reverse=True)
    return ranked[0][4]


EMOTIONAL_CATEGORY = "情绪化吐槽"


def cluster_topics(negative_rows, domain=None, categories=None):
    """痛点聚类：词典召回 + 逐词否定剔除 + 重叠记录 + 未命中率报告

    情绪化吐槽单独统计，不进入痛点排序：
    纯辱骂没有可行动的产品信息，排进痛点榜只会挤掉真实问题。
    """
    cats = categories or CATEGORIES
    if domain:
        cats = domain_lexicon.merge_categories(cats, domain)
    ignore = set(domain.get("ignore", [])) if domain else set()

    matched = {c: [] for c in cats}
    unmatched = []
    emotional = []
    overlap_rows = 0
    overlap_by_row = {}

    for d in negative_rows:
        text = (d.get("content") or "").lower()
        # 纯辱骂/屏蔽词 —— 无产品信息量，不混入功能类别
        if any(w.lower() in text for w in ignore):
            emotional.append(d)
            continue

        hits = _match_categories(text, cats)
        if not hits:
            unmatched.append(d)
            continue

        primary = _primary_category(hits)
        matched[primary].append(d)
        if len(hits) > 1:
            overlap_rows += 1
            overlap_by_row[id(d)] = [c for c in hits if c != primary]

    # 计数与未命中率
    total = len(negative_rows)
    stats = []
    emotional_rows = []
    for cat, rows in matched.items():
        if not rows:
            continue
        item = {
            "category": cat,
            "count": len(rows),
            "pct_of_negative": len(rows) / total * 100 if total else 0,
            "overlap": sorted({
                c for d in rows for c in (overlap_by_row.get(id(d)) or [])
            }),
            "samples": [
                {"date": r.get("date", "")[:10], "text": (r.get("content") or "")[:60]}
                for r in sorted(rows, key=lambda x: -x.get("like", 0))[:3]
            ],
        }
        if cat == EMOTIONAL_CATEGORY:
            emotional_rows.append(item)
        else:
            stats.append(item)
    stats.sort(key=lambda x: -x["count"])

    # 覆盖率 = (全量 − 未命中 − 纯情绪) / 全量
    #
    # 分母用全量（不剔除纯情绪），但纯情绪不计入"已归类"——
    # 它们没有可行动的信息，把它们算成"归类成功"是自欺欺人。
    # 旧实现把纯情绪从分母剔除，等于自己给自己减分母抬分子。
    emotional_n = sum(e["count"] for e in emotional_rows)
    covered = total - len(unmatched) - emotional_n
    coverage = (covered / total * 100) if total else 0
    return stats, {
        "negative_total": total,
        "unmatched": len(unmatched),
        "emotional": emotional_n,
        "emotional_rows": emotional_rows,
        "covered": covered,
        "coverage": coverage,
        "multi_label": overlap_rows,
        "multi_label_pct": (overlap_rows / len(negative_rows) * 100
                            if negative_rows else 0),
        "coverage_note": ("[WARN] 覆盖率偏低，词典需补充"
                          if coverage < 70 else "[OK] 覆盖率可接受"),
        # 未命中样本按语义簇取样，而不是取前 N 条。
        # 前 N 条常常同质，真正的集中问题会藏在后面。
        "unmatched_clusters": _cluster_unmatched(unmatched, top=6),
        "unmatched_samples": [
            {"date": u.get("date", "")[:10], "text": (u.get("content") or "")[:60]}
            for u in unmatched[:5]
        ],
        # 全部未命中原文 —— 供 scripts/suggest_lexicon.py 提取词典候选。
        # 仅保留正文与日期，不含身份字段。
        "unmatched_texts": [
            {"date": u.get("date", "")[:10], "text": u.get("content") or ""}
            for u in unmatched
        ],
    }


# 未命中聚类的锚点词 —— 比类别关键词更细的「具体名词/机制名」。
#
# 这些词故意不进 CATEGORIES：它们太细，进词典会让类别数爆炸。
# 但它们足以把未命中评论按方向聚起来，让读者知道「这 106 条在说什么」。
#
# 维护方式：跑一遍 unclassified 输出，把高频的名词补进来。
UNMATCHED_ANCHORS = [
    # 棋类机制
    "老将", "将帅", "照脸", "对脸", "王不见王", "送将", "长将", "长捉",
    "悔棋", "求和", "认输", "判负", "判输", "绝杀", "蹩马", "马腿", "炮",
    "先手", "红棋", "残局", "棋谱", "复盘",
    # 通用功能
    "手柄", "音效", "表情", "动画", "皮肤", "段位", "排位", "成就",
    "匹配", "人机", "单人", "好友", "举报", "封号", "外挂", "软件",
    "读秒", "计时", "超时", "时间",
]


def _cluster_unmatched(rows, top=6):
    """
    把未命中评论按「具体名词/机制名」分组，每簇给条数与代表。

    未命中的定义是"没命中任何类别词"，但里面往往仍包含可识别的具体名词
    （老将、手柄、读秒……）。用这些锚点分组，能把「106 条未命中」
    压缩成「几个方向」，让读者知道该往哪看。

    没有命中任何锚点的，归入「其它」。
    """
    if not rows:
        return []

    anchors = sorted(UNMATCHED_ANCHORS, key=len, reverse=True)
    clusters = {}
    for d in rows:
        text = (d.get("content") or "").lower()
        hit = [a for a in anchors if a in text]
        key = max(hit, key=len) if hit else "其它"
        clusters.setdefault(key, []).append(d)

    out = []
    for anchor, items in sorted(clusters.items(), key=lambda kv: -len(kv[1]))[:top]:
        best = max(items, key=lambda x: x.get("like", 0))
        out.append({
            "anchor": anchor,
            "count": len(items),
            "sample": (best.get("content") or "")[:60],
            "date": (best.get("date") or "")[:10],
        })
    return out


def analyze(details, extra_templates=None, domain=None):
    """核心分析流程"""
    template_set, tstats = classify_templates(details, extra_templates=extra_templates)
    rates = dual_rates(details)
    monthly = group_by_month(details, real_only=True)
    monthly_apparent = group_by_month(details, real_only=False)
    trend = monthly_trend_test(monthly)

    real_neg = [d for d in details
                if not d.get("is_template") and not d.get("is_recommend")]
    topics, coverage = cluster_topics(real_neg, domain=domain)

    # 高赞评论（排除模板）
    top_liked = sorted(
        [d for d in details if not d.get("is_template")],
        key=lambda x: -x.get("like", 0))[:20]

    # 地域分布
    ip_counter = Counter(d.get("ip") for d in details
                          if not d.get("is_template") and d.get("ip"))

    # 近 30 天口径 —— 与月度口径并列给出。
    # 月末月初时「最后一个自然月」可能只有几天数据，30 天滚动窗口更稳定。
    recent = recent_window_stats(details, days=30)

    return {
        "meta": {
            "total_comments": len(details),
            "template_stats": tstats,
            "rates": rates,
            "data_cutoff": _data_cutoff(details),
        },
        "topics": topics,
        "coverage": coverage,
        "monthly_real": monthly,
        "monthly_apparent": monthly_apparent,
        "trend": trend,
        "recent_window": recent,
        "top_liked": [
            {"date": d.get("date", "")[:10], "user": d.get("user", ""),
             "like": d.get("like", 0), "text": (d.get("content") or "")[:80]}
            for d in top_liked
        ],
        "ip_distribution": ip_counter.most_common(15),
    }


def _data_cutoff(details):
    """数据里最新的日期 —— 用于标注"报告截至哪天"，避免读者误以为是今天"""
    dates = sorted(d.get("date", "")[:10] for d in details if d.get("date"))
    return dates[-1] if dates else ""


def recent_window_stats(details, days=30):
    """
    近 N 天真实差评率（以数据最新日期为终点回溯）。

    为什么要有这个：月度口径在月初会给出"本月只有 3 条评论、差评率 66%"
    这种噪声。滚动窗口按天算，不依赖自然月边界。
    """
    real = [d for d in details if not d.get("is_template") and d.get("date")]
    if not real:
        return {"days": days, "total": 0, "bad": 0, "bad_rate": 0.0,
                "bad_ci": (0.0, 0.0), "start": "", "end": "", "note": "无可用日期"}
    dates = sorted(d.get("date", "")[:10] for d in real)
    end = dates[-1]
    try:
        from datetime import datetime as _dt, timedelta as _td
        end_d = _dt.strptime(end, "%Y-%m-%d")
        start = (end_d - _td(days=days)).strftime("%Y-%m-%d")
    except ValueError:
        return {"days": days, "total": 0, "bad": 0, "bad_rate": 0.0,
                "bad_ci": (0.0, 0.0), "start": "", "end": end, "note": "日期格式异常"}

    window = [d for d in real if d.get("date", "")[:10] > start]
    bad = sum(1 for d in window if not d.get("is_recommend"))
    rate = bad / len(window) * 100 if window else 0.0
    lo, hi = wilson_ci(bad, len(window))
    note = ""
    if len(window) < 30:
        note = f"样本仅 {len(window)} 条，区间过宽，不宜单独下结论"
    return {
        "days": days, "total": len(window), "bad": bad,
        "bad_rate": round(rate, 1), "bad_ci": (lo, hi),
        "start": start, "end": end, "note": note,
    }


def _ip_distribution(original_details, template_flags=None, top=15):
    """
    省份级聚合分布 —— 从**脱敏前**的原始数据算。
    只统计真实评论（template_flags=False），模板评论不参与分布。

    为什么要分开算：
      · 行级 IP（"这条评论来自广东"）= 个人身份，必须移除
      · 省份级聚合（"广东有 111 条评论"）= 统计结果，不指向个人，可以保留

    如果先脱敏再算，这个功能就整个消失了 —— 那是把"删个人信息"做成了"删功能"。
    """
    rows = original_details
    if template_flags is not None:
        if len(template_flags) != len(original_details):
            raise ValueError("template_flags 与 original_details 长度不一致")
        rows = [d for d, is_tpl in zip(original_details, template_flags)
                if not is_tpl]
    c = Counter(d.get("ip") for d in rows if d.get("ip"))
    return c.most_common(top)


def _scan_output_for_identities(outdir, original_details):
    """
    产出自检：确认输出目录里没有残留真实身份。

    ★ 关键：按「字段」检查，不做全文件子串搜索。
      昵称里混着 "404"、"。。。" 这类短串，它们天然会出现在评论正文里；
      全局搜子串会产出上千条误报，一个会误报的检查等于没有检查。

    判定标准：只有「与具体评论绑定的身份」才算泄漏。
      地域分布这类聚合结果（某省 111 条）不视为身份泄漏 —— 它不指向个人。
    """
    # ★ 已脱敏的输入不能再当作「真实身份基准」——
    #   否则伪名（用户AA）会被当成真实昵称，重新运行时稳定产生假泄漏。
    PSEUDO_UID = re.compile(r"^u_[0-9a-f]{10}$")
    PSEUDO_NAME = re.compile(r"^用户[A-Z0-9]+$")

    real_uids = {str(d.get("uid", "")) for d in original_details
                 if d.get("uid") and not PSEUDO_UID.match(str(d.get("uid", "")))}
    real_names = {d.get("user", "") for d in original_details
                  if d.get("user") and not PSEUDO_NAME.match(d.get("user", ""))}
    real_ips = {d.get("ip", "") for d in original_details if d.get("ip")}

    ID_KEYS = ("uid", "user", "ip")
    hits = []
    unchecked = []      # 无法读取/检查的文件 —— 必须显式报告，不能静默跳过

    # Excel 的列名是"用户"，JSON 的键是"user" —— 统一归一化再判定
    KIND_ALIAS = {"用户": "昵称", "user": "昵称", "昵称": "昵称",
                  "uid": "UID", "UID": "UID",
                  "ip": "IP属地", "IP属地": "IP属地"}

    def check_value(value, kind, where):
        if not isinstance(value, str) or not value:
            return
        kind = KIND_ALIAS.get(kind, kind)
        if kind == "UID" and value in real_uids:
            hits.append((where, kind, value))
        elif kind == "昵称" and value in real_names:
            hits.append((where, kind, value))
        elif kind == "IP属地" and value in real_ips:
            hits.append((where, kind, value))

    def walk_json(node, where):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ID_KEYS:
                    check_value(v, {"uid": "UID", "user": "昵称",
                                    "ip": "IP属地"}[k], where)
                else:
                    walk_json(v, where)
        elif isinstance(node, list):
            for item in node:
                walk_json(item, where)

    for root, _, files in os.walk(outdir):
        for fn in files:
            path = os.path.join(root, fn)

            if fn.endswith(".json"):
                try:
                    with open(path, encoding="utf-8") as f:
                        walk_json(json.load(f), path)
                except Exception as e:  # noqa: BLE001
                    # 检查不了 ≠ 没问题。记一条「无法检查」，让调用方显式提示。
                    unchecked.append((path, f"JSON 读取失败: {e}"))
                    continue

            elif fn.endswith(".xlsx"):
                try:
                    from openpyxl import load_workbook
                    wb = load_workbook(path, read_only=True)
                    try:
                        for ws in wb.worksheets:
                            # ★ 聚合表（地域分布）跳过 —— 它的表头也是「IP属地」，
                            #   但内容是省份级计数（广东 232 条），不指向个人。
                            #   与 scripts/check_leaks.py 保持同一套判定。
                            if "地域" in (ws.title or ""):
                                continue
                            rows = list(ws.iter_rows(values_only=True))
                            # ★ 表头不一定在第 1 行 —— 本项目的 Excel 前两行是标题/副标题，
                            #   表头在第 3 行。必须自动定位，否则整个 Excel 检查形同虚设。
                            header = None
                            body_start = 0
                            for i, r in enumerate(rows[:10]):
                                labels = {str(c).strip() for c in (r or []) if c}
                                if labels & {"用户", "UID", "IP属地"}:
                                    header = r
                                    body_start = i + 1
                                    break
                            if not header:
                                continue
                            # 只检查身份列：用户 / UID / IP属地
                            idx = {i: str(h).strip() for i, h in enumerate(header or [])
                                   if h and str(h).strip() in ("用户", "UID", "IP属地")}
                            if not idx:
                                continue
                            for row in rows[body_start:]:
                                for i, kind in idx.items():
                                    if i < len(row):
                                        check_value(row[i], kind, path)
                    finally:
                        wb.close()
                except Exception as e:  # noqa: BLE001
                    unchecked.append((path, f"Excel 读取失败: {e}"))
                    continue

            elif fn.endswith(".html"):
                # 看板把数据嵌在 JS 里，按 "uid"/"user"/"ip" 字段模式定位
                try:
                    with open(path, encoding="utf-8") as f:
                        content = f.read()
                except Exception as e:  # noqa: BLE001
                    unchecked.append((path, f"HTML 读取失败: {e}"))
                    continue
                for key, kind in (("uid", "UID"), ("user", "昵称"), ("ip", "IP属地")):
                    for m in re.finditer(
                            r'"%s"\s*:\s*"([^"]{1,64})"' % key, content):
                        check_value(m.group(1), kind, path)

    # 去重
    seen = set()
    uniq = []
    for path, kind, value in hits:
        k = (os.path.basename(path), kind)
        if k not in seen:
            seen.add(k)
            uniq.append((path, kind, value))
    # 无法检查的文件也一并返回 —— 「检查不了」不能当成「没问题」
    for path, why in unchecked:
        uniq.append((path, "无法检查", why))
    return uniq


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--level-id")
    ap.add_argument("--fixture", help="使用脱敏样例数据（无需网络）")
    ap.add_argument("--raw", help="使用 crawl.py 抓取好的 raw.json（避免重复抓取）")
    ap.add_argument("--outdir", default="out")
    ap.add_argument("--region", default="cn_gf01")
    ap.add_argument("--delay", type=float, default=0.35)
    ap.add_argument("--extra-templates", help="逗号分隔的额外模板文案")
    ap.add_argument("--domain-lexicon", help="领域词典 JSON 路径")
    ap.add_argument("--keep-identities", action="store_true",
                    help="保留真实 UID/昵称/IP 属地（仅本地排查用，默认脱敏）")
    args = ap.parse_args()

    if args.delay < 0.2:
        print("[WARN] delay < 0.2s 可能触发风控，已强制提升至 0.2s")
        args.delay = 0.2

    if not (args.level_id or args.fixture or args.raw):
        ap.error("需要 --level-id / --fixture / --raw 之一")

    extra = [t.strip() for t in (args.extra_templates or "").split(",") if t.strip()]

    if args.raw:
        with open(args.raw, encoding="utf-8") as f:
            blob = json.load(f)
        details = schema_mod.normalize_all(blob["rows"])
        meta = blob.get("meta") or {}
        meta.setdefault("region", args.region)
        level_id = blob.get("level_id", "unknown")
        title = meta.get("title", "") or meta.get("name", "")
        print(f"[LOAD] 载入 {args.raw}: {len(details)} 条")
        if blob.get("degraded"):
            print("[WARN] 该次抓取被标记为 degraded —— 数据可能缺失，结论需谨慎")
        if blob.get("checks"):
            bad = [k for k, v in blob["checks"].items() if v is False]
            if bad:
                print(f"[WARN] 抓取时校验未通过: {bad}")
    elif args.fixture:
        with open(args.fixture, encoding="utf-8") as f:
            blob = json.load(f)
        raw = blob["rows"] if isinstance(blob, dict) and "rows" in blob else blob
        details = schema_mod.normalize_all(raw)
        issues = schema_mod.validate_schema(details)
        if issues:
            print("[WARN] schema 校验:", issues)
        meta = (blob.get("meta") or {}) if isinstance(blob, dict) else {}
        meta.setdefault("region", args.region)
        level_id = blob.get("level_id", "fixture") if isinstance(blob, dict) else "fixture"
        title = blob.get("title", "") if isinstance(blob, dict) else ""
        print(f"[LOAD] 使用 fixture: {len(details)} 条")
    else:
        print(f"[CRAWL] 抓取 {args.level_id} ...（约需 1-3 分钟）")
        res = crawl(args.level_id, args.region, args.delay)
        details = res.rows
        meta = res.meta
        meta.setdefault("region", args.region)
        level_id = args.level_id
        title = meta.get("title", "") or meta.get("name", "")
        ok, checks = res.integrity()
        print(f"抓取 {len(details)}/{res.total} 条 | degraded={res.degraded}")
        for k, v in checks.items():
            print(f"  {'[OK]' if v else '[FAIL]'} {k}")
        if not ok:
            print("[WARN] 完整性校验未通过 —— 数据可能有缺失，分析结果可能不可靠")

    domain = domain_lexicon.load_domain_lexicon(args.domain_lexicon)
    extra_templates = list(extra)
    if meta.get("goodRate"):
        print(f"官方好评率: {meta['goodRate']}（用于口径对齐校验）")

    # ---- 脱敏默认开启 ----
    # methodology/06 交付物检查要求：对外交付的产出不得含真实用户身份。
    # 工具必须强制执行自己的方法论，所以默认脱敏全部产出（Excel / 看板 / analysis.json）。
    # 确需保留身份（本地排查、回复某个用户）时用 --keep-identities 显式关闭。
    if args.keep_identities:
        print("[WARN] 已指定 --keep-identities：产出将包含真实 UID / 昵称 / IP 属地，"
              "仅供本地使用，切勿直接对外分享")
        pub_details = details
    else:
        # ★ 用 anonymize_rows()，它保证「先伪名化再掩码」的顺序
        pub_details = anonymize.anonymize_rows(details, keep_ip=False,
                                                keep_content=True)[0]

    result = analyze(pub_details, extra_templates=extra_templates, domain=domain)

    # 地域分布用脱敏前的原始数据算聚合统计（不指向个人），
    # 覆盖掉 analyze() 基于脱敏数据得到的空结果。
    # ★ 只统计真实评论：模板评论不参与任何分布类统计（methodology/02）。
    if not args.keep_identities:
        template_flags = [d.get("is_template") for d in pub_details]
        result["ip_distribution"] = _ip_distribution(details, template_flags)

    outdir = os.path.join(args.outdir, str(level_id))
    os.makedirs(outdir, exist_ok=True)

    with open(os.path.join(outdir, "analysis.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)

    # Excel
    xlsx_path = os.path.join(outdir, f"千星奇域{level_id}_数据报告.xlsx")
    build_excel(result, pub_details, xlsx_path, level_id=level_id, title=title,
                meta=meta)
    xissues = verify_excel(xlsx_path)
    print(f"[EXCEL] → {xlsx_path}" + (f"  [WARN] {xissues}" if xissues else "  [OK] 校验通过"))

    # 看板
    html_path = os.path.join(outdir, f"千星奇域{level_id}_看板.html")
    build_dashboard(result, pub_details, html_path, level_id=level_id, title=title,
                    meta=meta)
    hissues = verify_dashboard(html_path)
    print(f"[DASH] → {html_path}" + (f"  [WARN] {hissues}" if hissues else "  [OK] 自包含校验通过"))

    # 脱敏后的完整数据
    with open(os.path.join(outdir, "raw_public.json"), "w", encoding="utf-8") as f:
        json.dump({"level_id": level_id, "meta": meta,
                   "note": "UID 已哈希，昵称已替换，IP 属地已移除；评论正文为玩家原话",
                   "rows": pub_details}, f, ensure_ascii=False, indent=2)
    print(f"[MASK] 脱敏数据: {outdir}/raw_public.json")

    if not args.keep_identities:
        # 自检：产出目录里是否还残留真实身份
        leak = _scan_output_for_identities(outdir, details)
        if leak:
            print(f"[WARN] 产出目录检测到 {len(leak)} 处身份残留 —— 请排查")
            for h in leak:
                print("   ", h)
        else:
            print("[OK] 产出自检：未发现真实 UID / 昵称 / IP 属地")

    print(f"\n[DONE] 分析完成 → {outdir}/")

    r = result["meta"]["rates"]
    print(f"\n表观好评率 {r['apparent']['good_rate']:.1f}% "
          f"| 真实好评率 {r['real']['good_rate']:.1f}% "
          f"（差评率被低估 {r['delta_bad_rate']:.1f}pt）")
    print(f"痛点覆盖率 {result['coverage']['coverage']:.1f}% "
          f"{result['coverage']['coverage_note']}")


if __name__ == "__main__":
    main()
