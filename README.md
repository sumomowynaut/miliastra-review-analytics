# 千星奇域评论分析工具

输入一个奇域 ID，输出一份玩家体验分析报告（Excel + 单文件 HTML 看板）。

[![CI](https://github.com/sumomowynaut/miliastra-review-analytics/actions/workflows/ci.yml/badge.svg)](https://github.com/sumomowynaut/miliastra-review-analytics/actions/workflows/ci.yml)

米游社评论区有一半是玩家勾选标签时自动附带的默认文案，用户一个字都没打。直接统计这些数据，得到的差评率会被系统性压低。本项目的做法是先剥离模板再分析，并把过程中遇到的问题整理成六份方法论文档。

---

## 一个例子

奇域 `50105539813`（中国象棋纯 UI），1532 条评论：

| 指标 | 表观（含模板） | 真实（剥离后） | 差异 |
|---|---|---|---|
| 好评率 | 79.2% | 69.3% | −9.9pt |
| 差评率 | 20.8% | 30.7% | +9.9pt |
| 近 30 天差评率 | 27.4% | 42.0% | +14.6pt |

1532 条里有 829 条（54.1%）是系统模板。官方公布的 79.2% 用的也是含模板口径，和本地计算结果一致，可以用来校验抓取完整性，但不能用来判断体验。

剥离后再聚类，问题集中在规则设计上（玩家原话）：

```
规则与玩法 · 98 条 (45.4%)
  · 能不能加一个长将犯规啊，本来我必赢的，但是对面一直将
  · 点进去之后一脸懵逼，怎么开始游戏啊开始按钮都没有
```

通用词典给不出这个结论——它认不出「长将」「开始按钮」这类领域词。所以项目支持外挂领域词典，象棋案例加入后覆盖率从 31.5% 提到 75.5%。

---

## 快速开始

用样例数据跑一遍，不需要网络：

```bash
git clone https://github.com/sumomowynaut/miliastra-review-analytics.git
cd miliastra-review-analytics
pip install -r requirements.txt
python src/analyze.py --fixture fixtures/sample_chess_30.json --outdir out
```

产出在 `out/50105539813/`：Excel 报告、HTML 看板、`analysis.json`。

抓真实数据：

```bash
python src/crawl.py <LEVEL_ID> --out data/raw.json
python src/analyze.py --raw data/raw.json --outdir out
```

请求数随评论量增长，1532 条约 90 次请求。**不要并发，也不要调高频率**，默认 0.35s 间隔是实测可用的值。

补领域词典：

```bash
cp templates/domain_example.json my_domain.json
# 编辑后指定
python src/analyze.py --level-id <LEVEL_ID> --domain-lexicon my_domain.json
```

不传这个参数时只用通用词典，不会自动套用象棋示例；路径写错会直接报错，不会静默回退。

---

## 产出

| 文件 | 说明 |
|---|---|
| `千星奇域<ID>_数据报告.xlsx` | 7 个工作表 |
| `千星奇域<ID>_看板.html` | 单文件，断网可用，双击即可打开 |
| `analysis.json` | 结构化结果，便于二次处理 |
| `raw_public.json` | 脱敏后的完整数据 |
| `raw.json` | 原始数据，已被 `.gitignore` 排除 |

**产出默认脱敏**：UID 哈希、昵称替换为「用户A/B/C」、行级 IP 移除，生成后会自检产出目录里有没有残留身份。评论正文保留原话，对外分享前请自行评估场景。

需要真实身份做本地排查时加 `--keep-identities`，终端会警告，此时产出不可外传。

看板包含：双口径 KPI（带 95% 置信区间）、模板剥离前后对比、绝对量与占比双轴趋势、趋势检验、痛点聚类（含共现类别与未命中聚类）、高赞评论、地域分布。

---

## 方法论

六份文档在 [`methodology/`](methodology/)，是项目的主要产出：

| 文档 | 讲什么 |
|---|---|
| [01 数据完整性](methodology/01-data-integrity.md) | 单趟排序漏约 10% 且不报错；单页失败会中断整趟 |
| [02 模板语剥离](methodology/02-template-stripping.md) | 54% 的评论是模板，不剥离结论会偏 |
| [03 痛点聚类](methodology/03-topic-clustering.md) | 词典召回、否定剔除、泛词处理、类别粒度 |
| [04 趋势陷阱](methodology/04-trend-pitfalls.md) | 分母稀释、置信区间、趋势检验 |
| [05 结论的写法](methodology/05-verify-before-concluding.md) | 结论要可推翻；三类陈述分开标注；不确定就说不确定 |
| [06 交付物检查](methodology/06-delivery-checklist.md) | 文件生成不等于可交付；脱敏检查 |

几条核心规则：

1. **抓两趟再合并**。`FLOOR_DESC` 和 `HOT` 各跑一遍。单趟会漏约 10%，而且不报错。
2. **单页失败不中断**。每页重试 3 次；整趟失败要标记 `degraded`，产物里明示。
3. **校验有三态**。通过 / 失败 / 未验证。拿不到官方好评率时，这条证据算「未验证」，不能当通过。
4. **比率要带区间**。n=30 时，50% 的 95% 区间是 33%–67%，宽 34pt，不能拿来比较两个月。
5. **绝对量和占比并排**。差评占比降 12pt，可能只是评论总量减少了。
6. **泛词不决定类别**。「没有」「不能」只说明有缺失，不指向具体问题。

---

## 项目结构

```
├── src/
│   ├── crawl.py            抓取命令行入口
│   ├── crawler.py          接口封装（重试 / 双趟合并 / 完整性校验）
│   ├── analyze.py          主流程：模板剥离 → 聚类 → 趋势 → 产出
│   ├── strip_templates.py  模板探测与剥离、双口径统计、趋势检验
│   ├── domain_lexicon.py   领域词典扩展
│   ├── schema.py           字段映射（多数据源统一）
│   ├── anonymize.py        脱敏
│   ├── excel_report.py     Excel 生成与校验
│   └── dashboard.py        HTML 看板生成与自包含校验
├── methodology/            六份方法论文档
├── templates/              领域词典模板
├── fixtures/               脱敏样例数据
├── examples/               完整案例与 200 条公开样本
├── scripts/
│   ├── build_example.py    生成可公开的案例
│   └── check_leaks.py      提交前脱敏检查
├── tests/                  75 项单元测试
└── .github/workflows/      CI
```

## 开发

```bash
python -m unittest discover tests/ -v        # 单元测试
python src/analyze.py --fixture fixtures/sample_chess_30.json --outdir out
python scripts/check_leaks.py data/raw.json  # 脱敏检查
bash scripts/ci.sh                            # 本地跑完整 CI
```

CI 在每次 push 时执行：单元测试 → 端到端 → 产出校验 → 看板自包含检查 → 脱敏泄漏检查 → 确认数据产出没被提交。

---

## 公开接口

抓取使用米游社公开接口（2026-10-19 实测）：

```
POST https://bbs-api.miyoushe.com/community/ugc_community/web/api/reply/list?lang=zh-cn
Content-Type: application/json;charset=UTF-8
必要头：X-Rpc-Language / Origin / Referer / x-rpc-client_type / x-rpc-device_id

body  {"uid":"", "region":"cn_gf01", "level_id":"<ID>",
        "cursor":{"next":"", "size":20, "sort_type":"SORT_TYPE_FLOOR_DESC"}}

响应  data.reply_list[] · data.total · data.cursor{next, has_more, sort_type}
```

几个容易踩的点：`uid` 和昵称在 `user_info` 里，不在顶层；`created_at` 是 Unix 秒；`client_ip` 只到省级；`like_count` 是字符串。

元信息（热度 / 官方好评率 / 关卡名）走 `/community/ugc_community/web/api/level/full/info`，请求体的键是 `agg_req_list`，写成 `api_name_list` 会返回空 `resp_map`。

接口变了要改代码，但方法论文档不受影响——它们讨论的是怎么判断数据可不可信，与具体接口无关。

## 使用约束

- 通过米游社公开接口获取公开数据，仅供技术研究。请遵守[米游社用户协议](https://www.miyoushe.com/agreement)。
- 不要并发，不要提高请求频率。
- 评论正文版权归原作者；奇域相关美术、文本与商标归上海米哈游影铁科技有限公司。本项目不隶属于也不代表 miHoYo。
- 仓库中不含真实 UID、昵称、IP 属地，数据产出目录均已 gitignore。Git 历史不可撤回，误提交后需要 `git filter-repo` 重写。
- 案例数据只对身份信息脱敏，评论正文是玩家原话，未做改写。
- UID 哈希用的是源码内的固定 salt，属于去标识化而非强匿名化。低熵数字 UID 仍可能被枚举反查，对外发布前请评估是否需要随机 salt。

### 第三方

接口契约的整理参考了 [Octavia](https://github.com/kj415j45/octavia)（MIT），仓库内不含其源码。

本项目原创部分：全量抓取方法、模板剥离方法论、痛点聚类框架、领域词典机制、可视化方案、字段映射层与交付校验。

---

## License

[MIT](LICENSE)
