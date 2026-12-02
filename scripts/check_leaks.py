#!/usr/bin/env python3
"""
脱敏泄漏检查 —— 提交前的强制关卡

检查可入库文件中是否残留真实用户信息：
  · 真实 UID（9-11 位数字）
  · 真实昵称
  · 真实 IP 属地（仅在数据上下文中判定，避免误报）

用法：
  python scripts/check_leaks.py [raw_reference.json]

退出码：0 = 通过，1 = 发现泄漏
"""

import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

# 排除目录 —— 数据产出目录不在版本控制内，无需检查
EXCLUDE_DIRS = {".git", "out", "out_test", "out_full", "out_raw_test", "out2",
                 "data", "__pycache__", ".venv", "node_modules"}
# 目录名以 out_ / out 开头的都视为产出目录
EXCLUDE_PREFIX = ("out_", "out")
INCLUDE_EXT = (".json", ".md", ".html", ".py", ".txt", ".csv")

# 地域名 —— 只在"数据上下文"里算泄漏（出现 IP 属地相关关键词时）
REGIONS = {
    "北京", "上海", "天津", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "广西", "海南", "四川", "贵州", "云南", "西藏", "陕西", "甘肃",
    "青海", "宁夏", "新疆", "内蒙古", "中国香港", "中国台湾", "中国澳门",
    "香港", "台湾", "澳门",
}
REGION_CONTEXT = re.compile(r"(IP属地|ip_location|ipLocation|\"ip\"|属地)")


def load_reference(path):
    """载入真实数据作为比对基准"""
    with open(path, encoding="utf-8") as f:
        blob = json.load(f)
    rows = blob["rows"] if isinstance(blob, dict) and "rows" in blob else blob
    uids, names = set(), set()
    # 已脱敏的基准数据不能把伪名/哈希当成真实身份，否则会稳定误报
    PSEUDO_UID = re.compile(r"^u_[0-9a-f]{10}$")
    PSEUDO_NAME = re.compile(r"^用户[A-Z0-9]+$")
    for r in rows:
        u = str(r.get("uid") or r.get("user_id") or "")
        if u and not PSEUDO_UID.match(u):
            uids.add(u)
        n = r.get("user") or r.get("username") or ""
        # ★ 阈值 2 —— 2 字昵称（"张三"）也是真实身份，不能漏。
        #   之前收集阈值 >=3、检查阈值 <4，两头都把 2 字昵称漏掉了。
        if n and len(n) >= 2 and not PSEUDO_NAME.match(n):
            names.add(n)
    return uids, names


def scan_files():
    """
    扫描「会被提交的文件」。

    用 git ls-files 取已跟踪文件 + 未跟踪但未被 .gitignore 排除的文件。
    这样既不会漏掉将要提交的新文件，也不会误报被 gitignore 的本地产出。
    """
    import subprocess
    try:
        out = subprocess.run(
            ["git", "-c", "core.quotepath=false", "ls-files",
             "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, text=True, check=True)
        git_files = [f for f in out.stdout.split("\n") if f.strip()]
        if git_files:
            return [os.path.join(ROOT, f) for f in git_files]
    except Exception:
        pass

    # 非 git 环境：退化为全目录扫描
    found = []
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs
                   if d not in EXCLUDE_DIRS and not d.startswith(EXCLUDE_PREFIX)]
        for fn in files:
            if fn.endswith(INCLUDE_EXT):
                found.append(os.path.join(root, fn))
    return found


def _looks_like_date_or_level_id(value, ctx):
    """
    判断一串 9-11 位数字是不是「日期 / 关卡 ID / 路径片段」而非用户 UID。

    判据（任一成立即视为非 UID）：
      · 紧邻 - 或 / 且形如 20260101 / 2026-01-01
      · 出现在 level_id / out/ / examples/ 这类语境里
      · 年份段在 2000-2099 之间且后面紧跟日期分隔符
    """
    # 日期：整串就是 20260101 / 2026-01-01 / 2026/01/01
    # ⚠️ 必须锚定整串 —— 否则 240771434 的前 8 位会被当成日期
    m = re.fullmatch(r"((?:19|20)\d{2})[-/]?(\d{2})[-/]?(\d{2})", value)
    if m:
        mo, d = int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return True
    # 上下文里出现明确的日期
    if re.search(r"(19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}", ctx):
        return True
    # 关卡 ID / 路径语境
    if re.search(r"(level_id|level-id|out/|out\\\\|examples/|fixtures/|"
                 r"千星奇域|stage_id|奇域)", ctx):
        return True
    # 常见关卡 ID 的形态：以 50 开头的 11 位（国服奇域 GUID 前缀）
    # 这类数字在文档/命令示例里大量出现，且与 9 位用户 UID 位数不同
    if len(value) == 11 and value.startswith("50"):
        return True
    # 形如 2026xxxxx（年份 + 4~5 位序号）—— 只认紧跟在时间语境后的
    if re.match(r"^(19|20)\d{2}", value) and len(value) in (8, 9, 10, 11):
        if re.search(r"(时间|日期|生成|截止|date|time|截止于|updated)", ctx, re.I):
            return True
    return False


def check_xlsx(path, rel, uids, names, leaks):
    """
    检查 Excel 里的行级身份字段。

    ★ 表头不一定在第 1 行（本项目前两行是标题/副标题），
      必须在前 10 行里自动定位，否则整个检查形同虚设。
    """
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True)
    try:
        for ws in wb.worksheets:
            if "地域" in (ws.title or ""):
                continue          # 聚合分布表，合法
            rows = list(ws.iter_rows(values_only=True))
            header = None
            body_start = 0
            for i, r in enumerate(rows[:10]):
                labels = {str(c).strip() for c in (r or []) if c}
                if labels & {"用户", "昵称", "UID", "IP属地"}:
                    header = r
                    body_start = i + 1
                    break
            if not header:
                continue
            idx = {i: str(h).strip() for i, h in enumerate(header)
                   if h and str(h).strip() in ("用户", "昵称", "UID", "IP属地")}
            for row in rows[body_start:]:
                for i, kind in idx.items():
                    if i >= len(row):
                        continue
                    value = row[i]
                    if not isinstance(value, str):
                        value = "" if value is None else str(value)
                    if kind in ("用户", "昵称") and value in names:
                        leaks.append((rel, "昵称", value))
                    elif kind == "UID" and value in uids:
                        leaks.append((rel, "UID", value))
                    elif kind == "IP属地" and value in REGIONS:
                        leaks.append((rel, "IP属地(行级)", value))
    finally:
        wb.close()


def main():
    ref_path = sys.argv[1] if len(sys.argv) > 1 else None
    uids, names = set(), set()
    if ref_path and os.path.exists(ref_path):
        uids, names = load_reference(ref_path)
        print(f"基准数据: {len(uids)} 个 UID, {len(names)} 个昵称")
    else:
        print("[WARN] 未提供基准数据，仅做通用模式检查")

    leaks = []
    checked = 0

    for path in scan_files():
        rel = os.path.relpath(path, ROOT)
        # 测试目录里的地域/昵称是构造的假数据，不是泄漏
        if rel.startswith("tests" + os.sep):
            continue
        fn = os.path.basename(path)
        checked += 1

        # Excel 是二进制（zip），不能按 UTF-8 读；单独逐表检查。
        if fn.endswith(".xlsx"):
            try:
                check_xlsx(path, rel, uids, names, leaks)
            except Exception as e:  # 检查不了也要失败，不能静默跳过
                leaks.append((rel, "无法检查(Excel)", str(e)))
            continue

        try:
            content = open(path, encoding="utf-8").read()
        except Exception:
            continue

        # 1. 真实 UID
        for uid in uids:
            if uid in content:
                leaks.append((rel, "UID", uid))
                break

        # 2. 真实昵称（长度 >= 4，避免"123""emmm"这类噪声误报）
        #    只在"昵称字段"语境下判定，避免命中评论正文
        for nm in names:
            # 只跳过 1 个字符的昵称（几乎必然是噪声）。
            # 检查是按字段位置做的（"user": "X" / Excel 用户列），
            # 出现在这些位置就说明它确实是昵称字段，不会像全文搜子串那样误报。
            if len(nm) < 2:
                continue
            if nm in content:
                # 出现在 user/nickname 字段值里才算泄漏
                if re.search(rf'"(user|username|nickname)"\s*:\s*"{re.escape(nm)}"', content):
                    leaks.append((rel, "昵称", nm))
                    break
                # 或出现在"用户X"式的表格单元格里
                if f"| {nm} |" in content:
                    leaks.append((rel, "昵称", nm))
                    break

        # 3. IP 属地 —— ★ 只判「行级 IP」，不判聚合统计
        #
        #    行级 IP（这条评论来自广东）= 个人身份 → 泄漏
        #    聚合统计（广东 232 条）    = 统计结果，不指向个人 → 合法
        #
        #    之前用"文件里出现地域名 + IP 上下文"来判，把合法的聚合分布
        #    也当成泄漏了 —— 会误报的检查等于没有检查。
        for m in re.finditer(r'"ip"\s*:\s*"([^"]{1,16})"', content):
            val = m.group(1)
            if val in REGIONS:
                leaks.append((rel, "IP属地(行级)", val))
                break

        # 4. 通用模式：裸的 9-11 位数字（可能是 uid）
        #
        # 旧实现用「前缀白名单」跳过年份与关卡 ID（2026/2025/1567/5010）：
        # 2027 年的日期会被误报，真实 UID 若恰好以这些前缀开头会被漏掉。
        # 改成按上下文判断 —— 出现在日期/路径/关卡 ID 语境里的不算 UID。
        for m in re.finditer(r"(?<![0-9a-zA-Z_])([0-9]{9,11})(?![0-9a-zA-Z])", content):
            v = m.group(1)
            ctx = content[max(0, m.start() - 48):m.end() + 48]
            if _looks_like_date_or_level_id(v, ctx):
                continue
            leaks.append((rel, "疑似UID(9-11位)", v))
            break

    print(f"检查 {checked} 个文件\n")
    if leaks:
        print("[FAIL] 发现潜在泄漏：")
        seen = set()
        for rel, kind, val in leaks:
            key = (rel, kind, val)
            if key in seen:
                continue
            seen.add(key)
            print(f"   [{kind}] '{val}'  →  {rel}")
        print("\n处理：把该文件加入 .gitignore，或重新脱敏。")
        print("[WARN] 注意 —— Git 历史不可撤回，误提交后需用 git filter-repo 重写。")
        return 1

    print("[OK] 未发现真实用户信息泄漏")
    return 0


if __name__ == "__main__":
    sys.exit(main())
