# 千星奇域评论分析

采集米游社公开接口的奇域评论，剥离系统默认模板后做双口径统计、痛点聚类与趋势分析，输出 Excel 报告与自包含 HTML 看板。

[![CI](https://github.com/sumomowynaut/miliastra-review-analytics/actions/workflows/ci.yml/badge.svg)](https://github.com/sumomowynaut/miliastra-review-analytics/actions/workflows/ci.yml)

## 背景

米游社评论区约半数内容由系统生成：玩家勾选好评或差评时，前端自动附带一段固定文案，用户未输入文字。这类评论计入统计会压缩差评率的分布区间。

奇域 `50105539813`（中国象棋）的 1532 条评论中，829 条（54.1%）属于此类：

| 指标 | 含模板 | 剥离后 | 差值 |
|---|---|---|---|
| 好评率 | 79.2% | 69.3% | −9.9pt |
| 差评率 | 20.8% | 30.7% | +9.9pt |
| 近 30 天差评率 | 27.4% | 42.0% | +14.6pt |

官方公布的 79.2% 采用含模板口径，与本地计算一致，可用于校验采集完整性，不适用于评估体验。

模板剥离后按词典聚类，该奇域的主要问题集中在规则设计（「规则与玩法」98 条，占差评 45.4%）。通用词典对领域词汇的覆盖率为 31.5%，补充领域词典后提升至 75.5%。

## 安装

需要 Python 3.9 及以上版本。

```bash
git clone https://github.com/sumomowynaut/miliastra-review-analytics.git
cd miliastra-review-analytics
pip install -r requirements.txt
```

## 使用

用内置样例运行，不需要网络：

```bash
python src/analyze.py --fixture fixtures/sample_chess_30.json --outdir out
```

采集真实数据：

```bash
python src/crawl.py <LEVEL_ID> --out data/raw.json
python src/analyze.py --raw data/raw.json --outdir out
```

指定领域词典：

```bash
cp templates/domain_example.json my_domain.json
python src/analyze.py --level-id <LEVEL_ID> --domain-lexicon my_domain.json
```

未传入 `--domain-lexicon` 时仅使用通用词典，不加载示例词典。路径无效时直接报错，不回退到默认值。

### 参数

| 参数 | 说明 |
|---|---|
| `--level-id` | 奇域 ID，从接口采集 |
| `--fixture` | 读取脱敏样例，不发起网络请求 |
| `--raw` | 读取 `crawl.py` 的产出 |
| `--outdir` | 输出目录，默认 `out` |
| `--domain-lexicon` | 领域词典 JSON 路径 |
| `--extra-templates` | 补充模板文案，逗号分隔 |
| `--keep-identities` | 保留真实 UID、昵称与 IP 属地 |

采集间隔默认 0.35 秒，低于 0.2 秒会被强制提升。1532 条评论约需 90 次请求。

## 输出

```
out/<LEVEL_ID>/
├── 千星奇域<ID>_数据报告.xlsx   7 个工作表
├── 千星奇域<ID>_看板.html       单文件，无外部依赖
├── analysis.json                结构化分析结果
└── raw_public.json              脱敏后的完整数据
```

Excel 包含概览、模板剥离分析、评论明细、月度趋势、痛点聚类、地域分布、方法论与日志七个工作表。

看板包含双口径 KPI、模板剥离前后对比、绝对量与占比双轴趋势、趋势检验、痛点聚类、高赞评论、地域分布。

### 脱敏

输出默认脱敏：UID 经 SHA-256 哈希，昵称替换为「用户A」「用户B」，行级 IP 移除。生成后会扫描输出目录，检查是否残留真实身份。

评论正文保留原文，对外发布前需评估使用场景。需要真实身份时传入 `--keep-identities`，终端会输出警告，此时产出不适用于分享。

## 调研新关卡

分析一个此前未接触的奇域，通常需要先补充领域词典。完整流程见 [docs/new-stage-guide.md](docs/new-stage-guide.md)，简化为五步：

```bash
python src/crawl.py <LEVEL_ID> --out data/raw.json
python src/analyze.py --raw data/raw.json --outdir out
python scripts/suggest_lexicon.py out/<LEVEL_ID>/analysis.json
# 按候选词补充 my_domain.json
python src/analyze.py --raw data/raw.json --outdir out --domain-lexicon my_domain.json
```

首轮分析的覆盖率低于 70% 时，痛点聚类不完整，需补充词典后复跑。`suggest_lexicon.py` 按区分度列出未命中评论中的高频片段与例句，供人工筛选。

判断标准：

| 指标 | 目标 |
|---|---|
| 覆盖率 | 70% 以上 |
| 最大类别占比 | 不超过已分类评论的 50% |
| 未命中聚类 | 没有集中的方向 |

领域词典按关卡维护，不跨关卡复用。同为棋类，中国象棋的「长将」、五子棋的「禁手」、国际象棋的「王车易位」互不通用。

## 接入 AI 助手

项目提供两种接入方式，用于让 AI 助手直接执行分析流程。

### Claude Code

`.claude/skills/miliastra-review/` 是一个 skill，在项目目录内启动 Claude Code 后可直接调用：

```
/miliastra-review 分析奇域 50105539813
```

skill 中定义了前置检查、采集、覆盖率判断、词典补充、结论表述规则与常见误操作。

### 其他助手

`AGENTS.md` 描述了命令、硬性约束与代码结构，Codex 等支持该文件约定的工具会自动读取。其他助手可将其作为任务说明。

两种方式共用同一套脚本，约束一致：采集不可并发、校验未通过不继续、结论需双口径。

## 方法论

六份文档位于 [`methodology/`](methodology/)：

| 文档 | 内容 |
|---|---|
| [01 数据完整性](methodology/01-data-integrity.md) | 单趟排序漏约 10%；单页失败中断整趟；楼层恒等式 |
| [02 模板语剥离](methodology/02-template-stripping.md) | 模板探测与剥离；双口径统计；下游改造清单 |
| [03 痛点聚类](methodology/03-topic-clustering.md) | 词典召回；否定剔除；泛词处理；类别粒度 |
| [04 趋势陷阱](methodology/04-trend-pitfalls.md) | 分母稀释；Wilson 置信区间；趋势检验 |
| [05 结论的写法](methodology/05-verify-before-concluding.md) | 结论可推翻；三类陈述分离；不确定性标注 |
| [06 交付物检查](methodology/06-delivery-checklist.md) | 交付前验证；脱敏检查 |

主要规则：

1. **双趟排序合并**。`FLOOR_DESC` 与 `HOT` 各执行一趟，单趟遗漏约 10% 且不报错。
2. **单页失败重试**。每页重试 3 次；整趟失败标记 `degraded` 并在输出中提示。
3. **校验三态**。通过、失败、未验证。无法获取官方好评率时记为未验证，不计为通过。
4. **比率附置信区间**。样本量 30 时，50% 的 95% 区间为 33%–67%，不足以支撑月度比较。
5. **绝对量与占比并排**。占比受分母影响，差评占比下降可能来自评论总量减少。
6. **泛词不参与分类**。「没有」「不能」表示存在缺失，不指向具体类别。

## 配置

领域词典为 JSON 文件，用于扩展通用词典未覆盖的术语：

```json
{
  "category": "规则与玩法",
  "keywords": ["将军", "照脸", "炮", "马", "卒", "怎么玩"],
  "ignore": ["**", "***"]
}
```

`keywords` 追加到指定类别，`ignore` 中的内容归入纯情绪评论，不参与痛点排序。

## 项目结构

```
├── src/
│   ├── crawl.py            采集命令行入口
│   ├── crawler.py          接口封装、重试、双趟合并、完整性校验
│   ├── analyze.py          主流程
│   ├── strip_templates.py  模板探测、双口径统计、趋势检验
│   ├── domain_lexicon.py   领域词典
│   ├── schema.py           字段映射
│   ├── anonymize.py        脱敏
│   ├── excel_report.py     Excel 生成与校验
│   └── dashboard.py        看板生成与校验
├── methodology/            方法论文档
├── docs/                   使用指南
├── .claude/skills/         Claude Code skill
├── templates/              领域词典模板
├── fixtures/               脱敏样例
├── examples/               完整案例
├── scripts/
│   ├── build_example.py    生成公开案例
│   ├── check_leaks.py      脱敏泄漏检查
│   └── suggest_lexicon.py  词典候选词提取
├── tests/                  75 项单元测试
└── .github/workflows/      CI
```

## 开发

```bash
python -m unittest discover tests/ -v
python src/analyze.py --fixture fixtures/sample_chess_30.json --outdir out
python scripts/check_leaks.py data/raw.json
bash scripts/ci.sh
```

CI 在每次推送时依次执行单元测试、端到端流程、产出校验、看板自包含检查、脱敏泄漏检查，并确认数据目录未被提交。

## 接口

采集使用米游社公开接口，契约于 2026-10-19 实测确认。

```
POST https://bbs-api.miyoushe.com/community/ugc_community/web/api/reply/list?lang=zh-cn
Content-Type: application/json;charset=UTF-8
Headers: X-Rpc-Language, Origin, Referer, x-rpc-client_type, x-rpc-device_id

body  {"uid":"", "region":"cn_gf01", "level_id":"<ID>",
       "cursor":{"next":"", "size":20, "sort_type":"SORT_TYPE_FLOOR_DESC"}}

resp  data.reply_list[] · data.total · data.cursor{next, has_more, sort_type}
```

响应字段说明：

| 字段 | 位置 | 说明 |
|---|---|---|
| `uid`、`nickname` | `user_info` 内 | 不在顶层 |
| `created_at` | 顶层 | Unix 秒 |
| `client_ip` | 顶层 | 省级 |
| `like_count` | `reply_stat` 内 | 字符串 |

元信息（热度、官方好评率、关卡名）来自 `/community/ugc_community/web/api/level/full/info`，请求体的键为 `agg_req_list`。

## 限制

- 系统模板通过高频重复文本识别，措辞差异较大的变体需人工补充。
- 通用词典的领域词汇覆盖率有限，跨关卡使用需配置对应词典。
- 单月样本量低于 30 时，月度比率仅作参考。
- 接口变更需同步修改代码，方法论文档不受影响。

## 使用约束

本项目通过米游社公开接口获取公开数据，仅用于技术研究，使用时需遵守[米游社用户协议](https://www.miyoushe.com/agreement)。请勿并发请求或提高请求频率。

评论正文版权归原作者所有；奇域相关美术、文本与商标归上海米哈游影铁科技有限公司。本项目与 miHoYo 无隶属关系。

仓库不包含真实 UID、昵称或 IP 属地，数据输出目录已加入 `.gitignore`。案例数据仅对身份信息脱敏，评论正文保留原文。Git 历史无法撤销，误提交真实数据后需使用 `git filter-repo` 重写历史。

UID 哈希使用源码内的固定 salt，属于去标识化处理，不构成强匿名化。低熵数字 UID 仍可能被枚举反查，对外发布前需评估是否需要随机 salt。

### 第三方

接口契约整理参考 [Octavia](https://github.com/kj415j45/octavia)（MIT License），仓库不包含其源码。

## License

[MIT](LICENSE)
