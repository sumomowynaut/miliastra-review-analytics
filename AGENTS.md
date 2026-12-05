# 项目说明（供 AI 编码助手）

本文件说明如何在本项目中执行评论分析任务。

## 项目用途

采集《原神·千星奇域》关卡在米游社的公开评论，剥离系统默认模板后做双口径统计、痛点聚类与趋势分析，输出 Excel 报告与 HTML 看板。

## 环境

- Python 3.9+
- 依赖：`pip install -r requirements.txt`（仅 openpyxl）
- 工作目录须为项目根目录

## 命令

```bash
# 采集（约 1-3 分钟，1500 条约 90 次请求）
python src/crawl.py <LEVEL_ID> --out data/raw.json

# 分析
python src/analyze.py --raw data/raw.json --outdir out

# 带领域词典
python src/analyze.py --raw data/raw.json --outdir out --domain-lexicon my_domain.json

# 提取词典候选词
python scripts/suggest_lexicon.py out/<LEVEL_ID>/analysis.json

# 离线验证（不发起网络请求）
python src/analyze.py --fixture fixtures/sample_chess_30.json --outdir out

# 测试
python -m unittest discover tests/ -v
```

## 硬性约束

1. **采集不可并发**。请求间隔默认 0.35 秒，低于 0.2 秒会被强制提升。多关卡采集需串行执行。
2. **校验未通过不继续**。`crawl.py` 输出的七项校验中，`degraded` 为 `true` 或 `count_matches_total` 为 `false` 时，先排查问题，不要进入分析步骤。
3. **不改动脱敏逻辑**。默认产出已脱敏（UID 哈希、昵称替换、行级 IP 移除）。不得为调试方便而提交 `--keep-identities` 的产出。
4. **数据目录不入库**。`out/`、`data/`、`*.xlsx`、`raw*.json` 均在 `.gitignore` 中。不要用 `git add -f` 绕过。
5. **结论需双口径**。任何评价性结论都基于剥离模板后的真实评论，表观口径仅用于校验采集完整性。

## 代码结构

| 文件 | 职责 |
|---|---|
| `src/crawler.py` | 接口封装、重试、双趟合并、七项完整性校验 |
| `src/analyze.py` | 主流程、词典分类、覆盖率统计 |
| `src/strip_templates.py` | 模板探测、双口径统计、Wilson 区间、趋势检验 |
| `src/domain_lexicon.py` | 领域词典加载与合并 |
| `src/schema.py` | 多数据源字段映射 |
| `src/anonymize.py` | 脱敏 |
| `src/excel_report.py` | Excel 生成与校验 |
| `src/dashboard.py` | 看板生成与自包含校验 |

## 修改代码时

- 分类逻辑改动后，运行 `python -m unittest discover tests/ -v`，其中 `TestClassificationRegression` 包含人工标注的分类回归用例。
- 新增字段时同步更新 `tests/test_pipeline.py` 中的 `_analysis_stub()`，否则看板与 Excel 测试会因缺少字段失败。
- 模板与词典的判定规则见 `methodology/02` 与 `methodology/03`，改动前先确认与文档一致。

## 详细文档

- [调研新关卡](docs/new-stage-guide.md)
- [方法论](methodology/)
