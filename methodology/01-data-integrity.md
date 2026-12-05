# 01 数据完整性校验

> 完整性校验在分析之前执行。残缺数据比缺失数据更危险，因为它在格式上与完整数据没有区别。

## 问题

采集失败通常不抛出异常，只是返回数量不足的数据。1532 条评论可能只返回 178 条，而报告本身不呈现任何异常。

实测案例：`FLOOR_DESC` 首页瞬时失败导致整趟返回 0 条，`reachable=178/1532`。`HOT` 趟仍有数据，因此除 `complete=false` 之外没有其他信号。

## 七项校验

```python
c = crawl(level_id, region)

# 1. 条数与接口声明一致
assert len(c.rows) == c.total

# 2. 回复 ID 唯一（合并主键）
reply_ids = {r["reply_id"] for r in c.rows}
assert len(reply_ids) == len(c.rows)

# 3. 楼层恒等式
floors = sorted(r["floor_id"] for r in c.rows if r["floor_id"] is not None)
assert floors, "没有任何楼层号"
span = floors[-1] - floors[0] + 1
holes = sum(floors[i] - floors[i-1] - 1 for i in range(1, len(floors)))
assert span - holes == len(floors), "跨度减空洞应等于存活条数"

# 4. 各趟均正常
assert not c.degraded

# 5. 每趟均有产出
for p in c.passes:
    assert p.pages > 0 and not p.error

# 6. 楼层号完整（缺失会削弱合并去重能力）
assert c.missing_floor == 0

# 7. 好评率与官方一致（口径对齐证据）
rec = sum(1 for r in c.rows if r["is_recommend"])
official = meta.get("goodRate")
if official is None:
    raise AssertionError("官方好评率未获取，无法完成口径对齐校验")
assert abs(rec / len(c.rows) * 100 - float(str(official).rstrip("%"))) < 0.5
```

调用 `ok, checks = c.integrity()` 可一次执行上述七项。

**校验结果有三种状态**：`True` 通过、`False` 不通过、`None` 未验证。`integrity()` 仅在全部为 `True` 时返回通过，`None` 项列入 `c.unverified()`，由调用方提示。

meta 接口失败时无法获取官方好评率，该项记为未验证。将未验证计为通过，会使不完整数据通过校验。

> 中间产物一致性（`raw.json` → `analysis.json`）不属于七项校验，需人工核对：
> `sum(d["like"] for d in detail) == sum(to_int(r["reply_stat"]["like_count"]) for r in raw["rows"])`

## 双趟排序

单一排序会遗漏数据，且两趟遗漏的部分互补。实测 `total=1280`：

| 排序 | 单独执行的结果 |
|---|---|
| `SORT_TYPE_FLOOR_DESC` | 1157 / 1280（遗漏 123） |
| `SORT_TYPE_HOT` | 143 / 1280 |
| **两者合并** | **1280 / 1280** |
| `SORT_TYPE_FLOOR_ASC` | 服务端降级为 DESC，无额外收益 |
| `TIME` / `NEW` / `OLD` | `retcode -502`，不可用 |

单趟执行会将约 90% 的数据作为全量使用。

## 单页失败重试

接口存在瞬时失败。单页失败若直接退出循环，整趟采集中断。

```python
for attempt in range(3):
    try:
        d = fetch_page(...)
        break
    except Exception:
        if attempt < 2:
            time.sleep(0.8 * (attempt + 1))
```

## 合并取最大值

```python
# 后到的记录覆盖先到的，两趟不一致时会丢失数据
uniq[reply_id] = r

# 点赞数取两趟最大值，正文保留首次出现的记录
uniq[reply_id].like = max(uniq[reply_id].like, r.like)
```

采用后者之前，有 71 条评论的点赞数在两次采集之间发生跳变，37 条归零。

## has_more 提前返回 false

接近末尾时接口先返回 `has_more=false`，随后游标会反向回扫已读取的区间（1256 → 1232 → 1208）。

首次遇到 `false` 时不应终止，需额外请求 2 页确认游标成环（`tailConfirm=2`）。

## 检查清单

- [ ] 七项校验全部通过
- [ ] 回复 ID 唯一、楼层号完整
- [ ] `passes` 中每趟 `pages > 0`
- [ ] `degraded == false`
- [ ] 好评率与官方对齐（±0.5pt）；无法获取官方值时标注「未验证」
- [ ] 楼层恒等式成立（跨度 − 空洞 == 条数）
- [ ] 中间产物逐条一致

任一项未通过时，先排查翻页逻辑，暂不交付。
