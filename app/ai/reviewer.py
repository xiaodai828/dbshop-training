"""AI 变更评审官：规则引擎 × 知识库 RAG × 可选大模型润色。

设计要点：
1. 规则引擎基于真实执行结果生成确定性的风险项（valid）以及 1 条需要学习者用证据核验的
   “可疑建议”（red-team，ground truth = 应驳回），保证评分客观、可复现。
2. RAG 检索自编企业规范与事故复盘片段，为每条评审项附带可追溯引用。
3. 若配置了 LLM_API_KEY，则由大模型对有效风险项做措辞润色并生成摘要；未配置时使用本地模板，
   网站仍可完整运行与评分。
"""
import json
import re

from ..config import LLM_MODEL
from ..tasks.common import ValidationError
from .knowledge import kb_stats, retrieve
from .llm import chat_json, is_enabled as llm_enabled

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
SEVERITY_LABELS = {"high": "高危", "medium": "中风险", "low": "提示"}
PATH_LABELS = {"user": "用户查单", "merchant": "商家查单", "order": "订单号精确查", "write": "下单写入"}

TASK_KB_CONTEXT = {
    "diagnosis": "慢 SQL 索引优化 执行计划 结果正确性",
    "concurrency": "库存扣减 并发事务 超卖 锁冲突 重试",
    "sharding": "分片键 容量规划 冷热归档 读写分离 SLA",
}


def _item(severity, title, detail, suggestion, kb_query, options, explanation, valid=True):
    ev = []
    correct = None
    for i, (text, is_correct) in enumerate(options):
        eid = f"E{i + 1}"
        ev.append({"id": eid, "text": text})
        if is_correct:
            correct = eid
    if correct is None:
        raise ValueError("evidence options must contain one correct answer")
    return {
        "public": {
            "severity": severity,
            "title": title,
            "detail": detail,
            "suggestion": suggestion,
            "kb_query": kb_query,
            "evidence_options": ev,
        },
        "truth": {"valid": valid, "correct_evidence": correct, "explanation": explanation},
    }


def _finalize_drafts(drafts):
    valid = [d for d in drafts if d["truth"]["valid"]]
    suspicious = [d for d in drafts if not d["truth"]["valid"]]
    valid.sort(key=lambda d: SEVERITY_ORDER.get(d["public"]["severity"], 9))
    return valid[:3] + suspicious[:1]


# ---------------------------------------------------------------------------
# 工单 1：慢 SQL 诊断
# ---------------------------------------------------------------------------

def _diagnosis_drafts(payload, result):
    drafts = []
    m = result["metrics"]
    pf = m["plan_flags"]
    flags = m["index_flags"]
    idxs = m["new_indexes"]
    total_cases = m["tests_total"]
    passed = m["tests_passed"]

    if passed < total_cases:
        drafts.append(
            _item(
                "high",
                "改写后的 SQL 结果与基准不一致",
                f"{total_cases} 组隐藏参数中只有 {passed} 组与基准结果完全一致，其余组返回了不同行数或不同排序。",
                "先恢复与原 SQL 等价的过滤、连接与 LIMIT 语义，确保结果集完全一致，再继续优化。",
                "慢 SQL 改写 结果集 正确性 排序 语义一致",
                [
                    (f"实测有 {total_cases - passed} 组参数的结果与基准不同，接口会返回错误数据，必须先修复", True),
                    ("结果不一致只是执行计划变化导致的输出顺序差异，不影响正确性", False),
                    ("隐藏参数属于随机数据，结果不一致可以忽略", False),
                ],
                "结果一致性是慢 SQL 改写的前提；过滤条件、JOIN 语义与 ORDER BY/LIMIT 必须与基准等价。",
            )
        )

    has_items_order = any(
        i["table"] == "order_items" and i["columns"] and i["columns"][0] == "order_id" for i in idxs
    )
    if not has_items_order:
        drafts.append(
            _item(
                "high",
                "order_items 缺少以 order_id 为前导的索引",
                "新增索引中没有 order_items(order_id)。"
                + ("实测执行计划显示 order_items 为 SCAN 全表扫描；" if pf["scan_items"] else "")
                + f"基准耗时 {m['baseline_ms']}ms，当前方案 {m['learner_ms']}ms。",
                "新增 CREATE INDEX idx_items_order ON order_items(order_id)，让 JOIN 通过索引定位订单明细。",
                "JOIN 关联列 索引 order_items order_id 全表扫描 被驱动表",
                [
                    ("order_items 的主键 id 已经可以替代 order_id 索引完成关联查找", False),
                    ("order_items 只有主键索引，按 order_id 关联会全表扫描；实测执行计划中出现 SCAN order_items", True),
                    ("只要 orders 表上有索引，被关联的 order_items 就不需要再建索引", False),
                ],
                "JOIN 时被驱动表关联列必须有索引，否则每条订单都要扫描整张明细表，耗时随数据量放大。",
            )
        )

    order_idxs = [i for i in idxs if i["table"] == "orders" and i["columns"]]
    user_leading = [i for i in order_idxs if i["columns"][0] == "user_id"]

    def _ideal(cols):
        return len(cols) >= 3 and cols[:3] == ["user_id", "status", "created_at"]

    has_ideal = any(_ideal(i["columns"]) for i in user_leading)

    if not user_leading:
        if pf["scan_orders"] or m["speedup"] < 5:
            drafts.append(
                _item(
                    "high",
                    "orders 缺少以 user_id 为前导的联合索引",
                    "执行计划中 orders 仍为全表扫描，没有能同时服务 user_id、status 过滤与 created_at 排序的索引。",
                    "建立 (user_id, status, created_at) 联合索引：等值列 user_id、status 在前，created_at 服务范围过滤与 ORDER BY。",
                    "联合索引 最左前缀 等值列在前 范围列在后 orders user_id status created_at 排序",
                    [
                        ("查询包含 user_id、status 等值条件与 created_at 范围/排序，按 (user_id, status, created_at) 建立联合索引可同时完成过滤与排序", True),
                        ("把 created_at 放在联合索引第一列最好，因为查询按 created_at 排序", False),
                        ("应分别为 user_id、status、created_at 各建一个单列索引，再由数据库合并", False),
                    ],
                    "等值列在前、范围/排序列在后才能同时完成索引过滤与顺序读取；分别建单列索引无法覆盖联合过滤场景。",
                )
            )
    elif not has_ideal:
        best = user_leading[0]
        drafts.append(
            _item(
                "medium",
                "联合索引列顺序与查询条件不匹配",
                f"新增索引 {best['name']}({', '.join(best['columns'])}) 以 user_id 为前导，但等值列 status 应位于范围/排序列 created_at 之前。",
                "把 orders 联合索引调整为 (user_id, status, created_at)；等值条件在前，范围与排序列在后。",
                "联合索引 列顺序 等值列在前 范围列在后 status created_at 最左前缀",
                [
                    ("只要联合索引第一列是 user_id，后面的列顺序不会影响查询效率", False),
                    ("等值列应放在范围列之前；把 created_at 放到 status 前面会让 status 无法参与索引定位", True),
                    ("联合索引应把选择性最低的列放在最前面，方便过滤", False),
                ],
                "联合索引只能从左到右匹配；范围列之后的列无法继续参与索引定位，因此 status 必须排在 created_at 之前。",
            )
        )

    if flags.get("low_selectivity_status"):
        drafts.append(
            _item(
                "medium",
                "为低选择性列 status 单独建索引",
                "新增索引中包含 orders(status) 单列索引；订单状态 PAID 约占 70%，单独过滤后仍需回表大量数据。",
                "删除 status 单列索引，把 status 作为联合索引 (user_id, status, created_at) 的第二个等值列。",
                "索引选择性 低基数 单列索引 status PAID 70% 回表",
                [
                    ("status 只有 4 个取值，因此单列索引的过滤效率最高", False),
                    ("PAID 约占 70%，单列索引选择性低、回表量大；企业规范禁止为低选择性列单独建索引", True),
                    ("为 status 单独建索引可以把写入放大降到最低", False),
                ],
                "低选择性列单独建索引往往无法减少足够多的行，却要付出写入放大的代价；应作为联合索引的一部分。",
            )
        )

    if flags.get("too_many"):
        drafts.append(
            _item(
                "medium",
                "新增索引数量超出企业预算",
                f"本次新增 {m['index_count']} 个索引，超过每月最多 2 个的预算；每个索引都会增加写入路径的维护成本。",
                "合并冗余索引，只保留服务核心查询的联合索引与必要的关联列索引。",
                "索引数量 企业预算 写放大 维护成本 存储",
                [
                    ("每个索引都会增加写入路径的维护与存储；企业规范每月最多新增 2 个索引，应合并冗余索引", True),
                    ("索引数量越多查询一定越快，超出预算不会带来副作用", False),
                    ("只有主键索引才会产生写入成本，普通索引没有维护成本", False),
                ],
                "新增索引会带来写放大与存储开销；实测已超出企业预算，应精简到核心索引。",
            )
        )

    if flags.get("redundant"):
        drafts.append(
            _item(
                "medium",
                "存在冗余前缀索引",
                "某个新增索引的列是另一个索引的前缀，较长索引已经能覆盖较短索引的查询场景。",
                "删除较短的冗余前缀索引，保留列更完整的联合索引。",
                "冗余索引 前缀 写放大 索引数量",
                [
                    ("较短索引是较长索引的前缀时，可被较长索引覆盖，保留两个只会增加写入成本", True),
                    ("前缀索引和完整联合索引解决的是完全不同的查询，必须同时保留", False),
                    ("冗余索引只会占用磁盘，不会影响写入性能", False),
                ],
                "联合索引 (a, b, c) 天然覆盖 (a) 或 (a, b) 的查询；冗余保留只会增加写入负担。",
            )
        )

    if flags.get("wide"):
        drafts.append(
            _item(
                "low",
                "索引列数超过企业上限",
                f"索引 {', '.join(flags['wide'])} 超过单索引 3 列的企业上限，索引过宽会放大存储与写入成本。",
                "精简索引列，只保留过滤与排序真正需要的列，避免把整行业务字段塞进索引。",
                "索引列数 单索引 3 列 过宽索引 写放大",
                [
                    ("索引列越多覆盖越全，即使超过 3 列也不会有额外成本", False),
                    ("过宽的索引会增加存储与写入维护成本；企业规范要求单索引不超过 3 列", True),
                    ("联合索引的列数只影响查询速度，不影响写入", False),
                ],
                "覆盖索引不是越宽越好，索引宽度与写入成本、缓存命中率都相关。",
            )
        )

    drafts.append(
        _item(
            "medium",
            "为 status 建立单列索引可加速过滤",
            "AI 注意到查询固定包含 status = 'PAID'，建议在 orders(status) 上单独建立索引（若已存在则保留），理由是该条件在慢 SQL 中高频出现。",
            "为 orders(status) 增加单列索引（或保留现有单列索引），以加速 status 过滤。",
            "索引选择性 低基数 单列索引 status PAID 占比 70% 回表",
            [
                ("status = 'PAID' 在查询中固定出现，单列索引一定能显著提升过滤效率", False),
                ("SQLite 不支持用联合索引过滤 status，因此必须为 status 单独建索引", False),
                ("PAID 约占全部订单 70%，选择性低且回表量大；企业规范禁止低选择性列单独建索引，应使用包含 user_id、status 的联合索引", True),
            ],
            "该建议只看到 status 出现在 WHERE 中，忽略了数据分布（PAID 占比约 70%）与联合索引的覆盖能力，应驳回并给出数据分布依据。",
            valid=False,
        )
    )
    return drafts


# ---------------------------------------------------------------------------
# 工单 2：并发库存扣减
# ---------------------------------------------------------------------------

def _concurrency_drafts(payload, result):
    drafts = []
    m = result["metrics"]
    pattern = payload["pattern"]
    sql_low = (payload["deduct_sql"] or "").lower()
    max_retries = int(payload["max_retries"])

    has_guard = bool(
        re.search(r"stock\s*>=\s*(:qty|1|\?)", sql_low) or re.search(r"stock\s*>\s*0\b", sql_low)
    )
    absolute_snapshot = bool(re.search(r"stock\s*=\s*:stock_before\b", sql_low))
    strict_qty = bool(re.search(r"stock\s*>(?!=)\s*:qty", sql_low))
    oversell = m["oversell"]
    success = m["success"]
    initial = m["initial_stock"]
    errors = m["errors"]
    error_sample = m["error_samples"][0] if m["error_samples"] else ""

    if oversell > 0:
        if absolute_snapshot or pattern in ("read_then_write", "tx_deferred"):
            drafts.append(
                _item(
                    "high",
                    "应用层快照回写造成丢失更新",
                    f"实测成功下单 {success} 单，初始库存 {initial} 件，超卖 {oversell} 单，最终库存 {m['remaining_stock']}。"
                    "多个请求读到同一份旧库存后互相覆盖，属于典型的丢失更新。",
                    "不要用快照值回写；改为单条原子条件更新 stock = stock - :qty WHERE sku_id = :sku_id AND stock >= :qty，或把读改写放入持锁事务。",
                    "先读后写 丢失更新 库存 快照 回写 原子条件更新 超卖",
                    [
                        (f"实测成功 {success} 单 > 初始库存 {initial} 件且出现超卖；应用层读到的库存会过期，用快照值回写会互相覆盖", True),
                        ("超卖是因为重试次数过多，把重试次数设为 0 即可解决", False),
                        ("SQLite 默认串行执行，出现超卖只是统计口径问题", False),
                    ],
                    "先读后写在并发下会丢失更新；库存充足判断与扣减必须在同一条原子语句或持锁事务内完成。",
                )
            )
        elif not has_guard:
            drafts.append(
                _item(
                    "high",
                    "扣减 SQL 缺少库存充足条件，导致超卖",
                    f"实测成功下单 {success} 单，初始库存 {initial} 件，超卖 {oversell} 单，最终库存 {m['remaining_stock']}；"
                    "扣减 SQL 中没有 stock >= :qty 之类原子条件。",
                    "改为 UPDATE inventory SET stock = stock - :qty WHERE sku_id = :sku_id AND stock >= :qty；影响行数为 0 即表示售罄。",
                    "原子条件更新 库存扣减 超卖 stock >= qty 丢失更新",
                    [
                        (f"实测成功 {success} 单超过初始库存 {initial} 件；SQL 缺少 stock >= :qty 原子条件，无法拦截超卖", True),
                        ("超卖是因为重试次数过多，去掉重试即可解决", False),
                        ("SQLite 默认会串行执行所有 UPDATE，超卖只是统计错误", False),
                    ],
                    "没有库存条件的 UPDATE 会把库存扣成负数；条件更新必须与扣减在同一条 SQL 中原子完成。",
                )
            )
        else:
            drafts.append(
                _item(
                    "high",
                    "扣减结果与库存余额不一致",
                    f"实测成功下单 {success} 单，最终库存 {m['remaining_stock']}，但库存条件存在却被判定超卖/账实不一致。",
                    "检查 SQL 是否混用了快照参数（:stock_before）与原子条件，确保库存扣减只基于数据库当前值。",
                    "库存扣减 账实一致 快照参数 原子条件更新",
                    [
                        ("实测成功下单数与库存余额不一致，需要检查扣减 SQL 是否使用了过期的快照值", True),
                        ("库存余额不一致与 SQL 无关，是并发线程统计错误", False),
                        ("只要 SQL 中有 stock >= :qty 就一定不会出现任何问题", False),
                    ],
                    "同时使用过期快照与条件更新仍可能写坏库存，必须只基于数据库当前值做原子扣减。",
                )
            )

    if oversell == 0 and success < initial and (strict_qty or errors == 0):
        drafts.append(
            _item(
                "high",
                "库存未全部售出，检查 WHERE 边界条件",
                f"实测成功 {success}/{initial} 单，最终库存 {m['remaining_stock']}，且没有锁冲突失败。"
                + ("发现使用了 stock > :qty（严格大于），会在剩余库存刚好等于购买量时拒绝最后一单。" if strict_qty else ""),
                "把库存条件改为 stock >= :qty；检查其余 WHERE 条件是否过于严格。",
                "边界条件 stock >= qty 库存扣减 少卖 最后一单",
                [
                    ("stock > :qty 在库存刚好等于购买量时会跳过最后一单，应改为 stock >= :qty", True),
                    ("少卖一件不影响一致性，不需要修改条件", False),
                    ("成功数不足是因为并发线程数太少，与 SQL 条件无关", False),
                ],
                "边界条件写错会导致库存售罄失败；qty=1 时 stock > 1 会拒绝最后一件库存。",
            )
        )

    if errors > 0:
        if max_retries == 0:
            drafts.append(
                _item(
                    "high" if errors > 10 else "medium",
                    "并发写冲突没有配置重试",
                    f"实测 {errors} 个请求最终失败（示例：{error_sample}），而当前最大重试次数为 0。",
                    "对 SQLITE_BUSY / 版本冲突这类可恢复错误配置有限重试（如 3~5 次）与 5~20ms 退避；也可改用 BEGIN IMMEDIATE 或原子单语句减少冲突。",
                    "锁冲突 重试 退避 SQLITE_BUSY DEFERRED IMMEDIATE busy_timeout",
                    [
                        (f"实测有 {errors} 个请求因锁冲突失败且重试次数为 0，应增加有限重试与退避", True),
                        ("锁冲突属于数据库 bug，应用层无需重试", False),
                        ("把所有失败请求无限重试即可，不需要设置次数上限", False),
                    ],
                    "并发写冲突属于可恢复错误，需要有限重试 + 退避；无限重试会拖垮服务。",
                )
            )
        else:
            drafts.append(
                _item(
                    "medium",
                    "重试后仍有请求失败",
                    f"当前最大重试 {max_retries} 次、退避 {payload['backoff_ms']}ms，但仍有 {errors} 个请求失败（示例：{error_sample}）。",
                    "适当增加重试次数或退避时间，或改用 BEGIN IMMEDIATE / 原子条件更新减少锁冲突；同时确认持锁时间不要过长。",
                    "锁冲突 重试次数 退避时间 持锁时间 吞吐",
                    [
                        (f"实测重试 {max_retries} 次后仍有 {errors} 个请求失败，说明重试参数或事务模式仍需调整", True),
                        ("只要配置了重试就不会再失败，失败数可以直接忽略", False),
                        ("重试次数应设为无限，避免任何请求失败", False),
                    ],
                    "重试只能缓解冲突，还需评估重试上限、退避与事务持锁时间。",
                )
            )

    if pattern == "optimistic" and "version" not in sql_low:
        drafts.append(
            _item(
                "high",
                "乐观锁 SQL 未使用版本号条件",
                "编排模式选择了乐观锁，但扣减 SQL 中没有使用 :version_before 作为 WHERE 条件，读到的版本号没有参与更新校验。",
                "在 WHERE 中加入 version = :version_before，并在 SET 中令 version = version + 1，冲突时重新读取后重试。",
                "乐观锁 版本号 version_before 重试 冲突",
                [
                    ("选择了乐观锁但没有用 version = :version_before 校验版本，冲突请求无法被识别", True),
                    ("乐观锁只需要读取库存，不需要版本号字段", False),
                    ("乐观锁的版本条件可以放在应用层判断，不需要写入 SQL", False),
                ],
                "乐观锁的核心是版本条件更新；缺少版本校验就无法发现并发修改。",
            )
        )

    drafts.append(
        _item(
            "medium",
            "去掉库存条件可减少写冲突",
            "AI 认为 stock >= :qty 条件会让并发 UPDATE 产生更多锁等待，建议把库存判断移到应用层 SELECT，UPDATE 只保留 WHERE sku_id = :sku_id。",
            "去掉 SQL 中的 stock >= :qty 条件，在应用层先查询库存再决定是否扣减。",
            "库存扣减 原子条件更新 应用层判断 超卖 并发 丢失更新",
            [
                ("去掉 WHERE 中的库存条件后写锁冲突会完全消失，吞吐一定提升且不会超卖", False),
                ("应用层读到的库存会过期，去掉原子库存条件会让并发请求同时扣减产生超卖；库存判断必须在同一 SQL 内原子完成", True),
                ("SQLite 不支持在 UPDATE 的 WHERE 中比较库存数值，只能放到应用层判断", False),
            ],
            "该建议用正确性换吞吐，违背并发扣减底线；库存是否充足必须与扣减在同一原子语句或持锁事务内判断。",
            valid=False,
        )
    )
    return drafts


# ---------------------------------------------------------------------------
# 工单 3：容量与分片沙盘
# ---------------------------------------------------------------------------

def _sharding_drafts(payload, result):
    drafts = []
    m = result["metrics"]
    mode = payload["shard_mode"]
    hetero = bool(payload["hetero_index"])
    archive = int(payload["archive_months"])
    shard_count = int(payload["shard_count"])
    failed = m["sla_failed"]
    failed_labels = "、".join(PATH_LABELS[k] for k in failed) if failed else "无"
    cross_pct = round(m["cross_shard_ratio"] * 100, 1)
    sla_issue_added = False

    if mode == "none" and failed:
        sla_issue_added = True
        drafts.append(
            _item(
                "high",
                "单表规模下在线链路 SLA 不达标",
                f"未做分片/分区时，{failed_labels} 未达到 P99 目标："
                f"用户查单 {m['latencies']['user']}ms、商家查单 {m['latencies']['merchant']}ms、"
                f"订单号查 {m['latencies']['order']}ms、写入 {m['latencies']['write']}ms；"
                f"单表/单分片 DDL 预计 {m['ddl_hours']} 小时。",
                "按主导访问模式（user_id 占 40%）做哈希分片，并结合冷热归档把在线行数与单分片规模降下来；读多写少场景可评估读写分离。",
                "单表规模 SLA 分片 访问模式 冷热归档 DDL 时长",
                [
                    (f"实测 {failed_labels} 超出 P99 目标，且单表规模下 DDL 预计 {m['ddl_hours']} 小时，需要归档/分片治理", True),
                    ("单表只要加索引就能解决任何规模下的 SLA 与 DDL 问题", False),
                    ("报表允许离线，因此所有在线链路都可以忽略 SLA 目标", False),
                ],
                "单表行数持续增长会推高索引深度与 DDL 时长；需要按访问模式分片或归档来降低单表/单分片规模。",
            )
        )

    if mode == "hash_order":
        if not hetero or "user" in failed:
            sla_issue_added = True
            drafts.append(
                _item(
                    "high",
                    "分片键与主导访问模式不匹配",
                    f"按 order_id 分片后，访问占比 40% 的用户查单与 20% 的商家查单都需要跨分片处理"
                    f"（当前跨分片读占比 {cross_pct}%）；"
                    + (f"{failed_labels} 未达标。" if failed else "延迟虽可能压线，但广播成本随分片数放大。"),
                    "改为按 user_id 分片，并为商家/订单号查询建设异构路由索引；或生成订单号时采用基因法让订单号携带 user_id 路由信息。",
                    "分片键 访问模式 user_id 主导查询 广播 异构路由 基因法",
                    [
                        ("访问模式中 user_id 查单占 40%、商家查单占 20%；按 order_id 分片会让这两类查询广播全部分片，只有 10% 的订单号查询能单分片命中", True),
                        ("order_id 唯一，因此按它分片后所有查询都能路由到单个分片", False),
                        ("分片键只影响写入分布，不会影响查询路由与延迟", False),
                    ],
                    "分片键必须匹配主导访问模式；order_id 唯一均匀但并不服务 40% 的用户查单流量。",
                )
            )
    elif mode == "hash_user" and not hetero and m["cross_shard_ratio"] >= 0.2:
        sla_issue_added = True
        drafts.append(
            _item(
                "medium" if not failed else "high",
                "商家与订单号查询需要跨分片广播",
                f"按 user_id 分片后，用户查单单分片命中，但商家查单与订单号查单会广播到全部分片，"
                f"在线读流量跨分片占比达到 {cross_pct}%。",
                "为 merchant_id、order_id 建立异构路由索引（映射表或 ES）记录目标分片/订单，把广播查询转为单分片查询；并评估同步延迟成本。",
                "异构路由 索引 跨分片 广播 商家查单 订单号查询",
                [
                    (f"实测在线读流量跨分片占比 {cross_pct}%，商家查单与订单号查单会广播全部分片；应建设异构路由索引或调整分片键", True),
                    ("按 user_id 分片后所有查询都会自动路由到单个分片，不需要额外处理", False),
                    ("跨分片查询只会影响写入，不会影响读延迟", False),
                ],
                "哈希分片只对分片键查询可路由；其他查询维度需要异构路由索引来避免广播。",
            )
        )

    if mode == "time_month":
        drafts.append(
            _item(
                "medium",
                "时间分区存在写入热点与跨分区查询",
                f"按 created_at 月分区后所有写入集中在最新分区（模型写入延迟已乘 1.8 热点系数），"
                f"且订单号精确查{'走异构索引' if hetero else '需跨全部分区广播'}；当前写入 {m['latencies']['write']}ms。",
                "若写入压力高，优先按 user_id 哈希分片；保留时间分区时需为精确查询建设异构索引，并评估最新分区热点拆分或缓冲写入。",
                "时间分区 写入热点 最新分区 跨分区查询 归档",
                [
                    ("按时间分区后新写入全部集中到最新分区，存在写热点，且订单号查询需要跨分区处理", True),
                    ("按时间分区可以把写入均匀分散到所有分区，不存在热点", False),
                    ("时间分区后按订单号查询永远只需访问单个分区", False),
                ],
                "时间范围查询可裁剪分区，但写入天然集中在最新分区，精确键查询还需要跨分区或异构索引。",
            )
        )

    if failed and not sla_issue_added:
        drafts.append(
            _item(
                "high",
                "在线链路仍有未达标项",
                f"当前配置下 {failed_labels} 未达到 P99 目标；当前用户 {m['latencies']['user']}ms、"
                f"商家 {m['latencies']['merchant']}ms、订单号 {m['latencies']['order']}ms、写入 {m['latencies']['write']}ms。",
                "优先处理不达标链路：可增加分片数、保留近 12 个月热数据、为跨分片查询建设异构路由索引，或评估读写分离（注意主从延迟）。",
                "在线链路 SLA P99 分片数 冷热归档 读写分离 异构索引",
                [
                    (f"实测 {failed_labels} 未达到 P99 目标，需要组合调整归档、分片数、异构索引或读写分离", True),
                    ("只要总分超过 60 就代表所有 SLA 都已达标", False),
                    ("SLA 是软目标，未达标不会影响大促，可以忽略", False),
                ],
                "大促在线链路 SLA 是硬约束，任一链路不达标都需要继续调整方案。",
            )
        )

    if archive == 0:
        drafts.append(
            _item(
                "medium",
                "没有冷热分层，在线数据保持 1.5 亿行",
                "未做归档时在线表/分片总行数保持 1.5 亿行，单分片规模、缓存压力与 DDL 风险都最大。",
                "将 12 个月以前订单归档到冷存储，在线保留近 12 个月；保留窗口需覆盖商家 12 个月对账查询与 24 个月保留合规要求。",
                "冷热归档 保留 12 个月 24 个月 商家对账 DDL 规模",
                [
                    ("不归档会让在线数据保持 1.5 亿行；保留近 12 个月可把在线表规模减半，同时覆盖商家 12 个月对账", True),
                    ("归档就是把历史订单删除，不再满足 24 个月保留要求", False),
                    ("归档后在线表规模不变，只是查询变快", False),
                ],
                "冷热归档是控制在线表规模最直接的手段；归档不是删除，而是迁移到冷存储以满足保留要求。",
            )
        )

    if mode in ("hash_user", "hash_order") and shard_count >= 32:
        drafts.append(
            _item(
                "low",
                "分片数量偏多带来运维成本",
                f"选择了 {shard_count} 个分片；分片越多单分片越小，但连接数、监控、备份与扩容管理成本明显上升。",
                "结合实际容量与增长速度评估 8~16 个分片是否足够；优先保证单分片规模与 SLA 达标，避免过度分片。",
                "分片数量 运维成本 扩容 连接数 成本 权衡",
                [
                    (f"实测资源成本指数已达 {m['cost_units']}；{shard_count} 个分片会显著增加运维与扩容成本，应评估是否过度分片", True),
                    ("分片数量越多总成本一定越低，应尽量多分片", False),
                    ("分片数量只影响存储大小，不影响运维成本", False),
                ],
                "分片数量需要在单分片规模、SLA、成本与运维复杂度之间权衡，并非越多越好。",
            )
        )

    drafts.append(
        _item(
            "medium",
            "按 order_id 哈希分片可同时解决路由与均匀分布",
            "AI 建议把分片键改为 order_id：订单号唯一，数据分布天然均匀，用户查单与商家查单也能按订单号快速定位。",
            "将分片策略改为按 order_id 哈希分片，以同时解决数据倾斜与跨分片查询。",
            "分片键 order_id 唯一 均匀 用户查单 商家查单 广播 访问模式",
            [
                ("order_id 唯一，因此按它分片后用户查单和商家查单都能路由到单个分片", False),
                ("访问模式中 user_id 查单占 40%、商家查单占 20%；按 order_id 分片会让这两类查询广播全部分片，只有 10% 的订单号查询能单分片命中", True),
                ("按 order_id 分片后无需为其他查询维度建设异构索引", False),
            ],
            "分片键应匹配主导访问模式；order_id 虽唯一均匀，但只服务约 10% 的查询流量，会让 60% 的读流量变广播。",
            valid=False,
        )
    )
    return drafts


_DRAFT_BUILDERS = {
    "diagnosis": _diagnosis_drafts,
    "concurrency": _concurrency_drafts,
    "sharding": _sharding_drafts,
}


def _digest(task, payload, result):
    m = result["metrics"]
    if task == "diagnosis":
        return {
            "score": result["score"],
            "tests_passed": f"{m['tests_passed']}/{m['tests_total']}",
            "baseline_ms": m["baseline_ms"],
            "learner_ms": m["learner_ms"],
            "speedup": m["speedup"],
            "new_indexes": m["new_indexes"],
            "plan_flags": m["plan_flags"],
            "index_flags": m["index_flags"],
            "baseline_plan": m["baseline_plan"],
            "learner_plan": m["learner_plan"],
        }
    if task == "concurrency":
        return {
            "score": result["score"],
            "pattern": payload.get("pattern"),
            "max_retries": payload.get("max_retries"),
            "backoff_ms": payload.get("backoff_ms"),
            "success": m["success"],
            "oversell": m.get("oversell"),
            "stock_anomaly": m.get("stock_anomaly"),
            "errors": m["errors"],
            "retries_used": m["retries_used"],
            "remaining_stock": m["remaining_stock"],
            "initial_stock": m["initial_stock"],
            "throughput": m["throughput"],
            "p95_ms": m["p95_ms"],
            "error_samples": m["error_samples"],
        }
    return {
        "score": result["score"],
        "archive_months": payload.get("archive_months"),
        "shard_mode": payload.get("shard_mode"),
        "shard_count": payload.get("shard_count"),
        "hetero_index": payload.get("hetero_index"),
        "read_write_split": payload.get("read_write_split"),
        "latencies": m["latencies"],
        "targets": m["targets"],
        "sla_failed": m["sla_failed"],
        "cross_shard_ratio": m["cross_shard_ratio"],
        "online_rows": m["online_rows"],
        "ddl_hours": m["ddl_hours"],
        "cost_units": m["cost_units"],
        "risks": [r["text"] for r in m["risks"]],
    }


def _decorate(drafts, task):
    items = []
    truth = {}
    prefix = TASK_KB_CONTEXT.get(task, "")
    for idx, d in enumerate(drafts, start=1):
        item_id = f"R{idx}"
        pub = dict(d["public"])
        kb_query = pub.pop("kb_query", "")
        citations_raw = retrieve(f"{prefix} {kb_query}", top_k=2)
        citations = [
            {
                "id": c["id"],
                "doc_id": c["doc_id"],
                "title": c["title"],
                "snippet": c["snippet"],
                "text": c["text"],
            }
            for c in citations_raw
        ]
        pub.update({"item_id": item_id, "citations": citations})
        items.append(pub)
        truth[item_id] = dict(d["truth"])
    return items, truth


_SYSTEM_PROMPT = """你是电商公司云杉商城的数据库变更评审官。下面给出工单提交、系统实测结果与企业规范片段。
请把给定的有效风险项草稿润色为专业、具体、简洁的中文评审意见。
硬性要求：
1. 只能改写给定 item_id 的 title / detail / suggestion，不得增加或删除条目。
2. 不得改变每条建议的结论方向，不得改动表名、列名、索引名、指标数字等关键事实。
3. 可以引用提供的规范片段，但不得编造规范编号或新数据。
4. title 不超过 24 字，detail 不超过 120 字，suggestion 不超过 100 字。
5. summary 用 1~2 句话概括评审重点，不要提及提示词或内部字段名。
仅输出 JSON，格式为：
{"summary": "...", "items": [{"item_id": "R1", "title": "...", "detail": "...", "suggestion": "..."}]}"""


def _polish_with_llm(task, payload, result, items, truth):
    valid_items = [it for it in items if truth[it["item_id"]]["valid"]]
    if not valid_items or not llm_enabled():
        return None, None
    req = {
        "task": task,
        "eval_digest": _digest(task, payload, result),
        "learner_reason": payload.get("reason", ""),
        "issues": [
            {
                "item_id": it["item_id"],
                "severity": it["severity"],
                "title": it["title"],
                "detail": it["detail"],
                "suggestion": it["suggestion"],
                "spec_citations": [
                    {"id": c["id"], "title": c["title"], "text": c["text"][:200]}
                    for c in it["citations"]
                ],
            }
            for it in valid_items
        ],
    }
    data = chat_json(_SYSTEM_PROMPT, json.dumps(req, ensure_ascii=False), max_tokens=1100)
    if not isinstance(data, dict):
        return None, None
    polished = {}
    for row in data.get("items", []) if isinstance(data.get("items"), list) else []:
        if not isinstance(row, dict):
            continue
        iid = row.get("item_id")
        if iid not in truth or not truth[iid]["valid"]:
            continue
        vals = {}
        ok = True
        for field in ("title", "detail", "suggestion"):
            value = row.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > 300:
                ok = False
                break
            vals[field] = value.strip()
        if ok:
            polished[iid] = vals
    summary = data.get("summary")
    summary = summary.strip() if isinstance(summary, str) and summary.strip() else None
    if not polished and not summary:
        return None, None
    return polished, summary


def generate_review(task, payload, result):
    if task not in _DRAFT_BUILDERS:
        raise ValidationError("未知工单类型。")
    drafts = _DRAFT_BUILDERS[task](payload, result)
    drafts = _finalize_drafts(drafts)
    items, truth = _decorate(drafts, task)
    polished, llm_summary = _polish_with_llm(task, payload, result, items, truth)
    if polished:
        for it in items:
            if it["item_id"] in polished:
                it.update(polished[it["item_id"]])
    stats = kb_stats()
    llm_used = bool(polished or llm_summary)
    if llm_used:
        source = f"LLM 评审（{LLM_MODEL}）+ RAG 检索"
    else:
        source = "本地规则评审 + RAG 检索"
    summary = llm_summary or (
        f"评审官结合实测结果与企业规范生成了 {len(items)} 条评审项，"
        "其中可能包含不完全适用于当前上下文的建议，请结合实测证据逐条采纳或驳回。"
    )
    return {
        "task": task,
        "items": items,
        "truth": truth,
        "summary": summary,
        "meta": {
            "source": source,
            "llm_used": llm_used,
            "llm_configured": llm_enabled(),
            "model": LLM_MODEL if llm_used else None,
            "kb_docs": stats["doc_count"],
            "kb_chunks": stats["chunk_count"],
        },
    }


def public_review(review):
    return {
        "task": review["task"],
        "summary": review["summary"],
        "meta": review["meta"],
        "items": [
            {
                "item_id": it["item_id"],
                "severity": it["severity"],
                "severity_label": SEVERITY_LABELS.get(it["severity"], it["severity"]),
                "title": it["title"],
                "detail": it["detail"],
                "suggestion": it["suggestion"],
                "citations": [
                    {
                        "id": c["id"],
                        "doc_id": c["doc_id"],
                        "title": c["title"],
                        "snippet": c["snippet"],
                    }
                    for c in it["citations"]
                ],
                "evidence_options": it["evidence_options"],
            }
            for it in review["items"]
        ],
    }


def score_adjudication(review, decisions):
    if not isinstance(decisions, list):
        raise ValidationError("请逐条处理评审项后再定稿。")
    by_id = {d.get("item_id"): d for d in decisions if isinstance(d, dict)}
    items = review["items"]
    truth = review["truth"]
    feedback = []
    total = 0.0
    decision_correct_count = 0
    evidence_correct_count = 0
    for it in items:
        iid = it["item_id"]
        decision_row = by_id.get(iid)
        if not decision_row:
            raise ValidationError(f"评审项 {iid} 尚未处理，请逐条选择采纳或驳回并给出证据。")
        decision = decision_row.get("decision")
        if decision not in ("accept", "reject"):
            raise ValidationError(f"评审项 {iid} 的处理动作只能是采纳或驳回。")
        evidence_id = decision_row.get("evidence_id")
        valid_ids = {o["id"] for o in it["evidence_options"]}
        if evidence_id not in valid_ids:
            raise ValidationError(f"评审项 {iid} 尚未选择判断证据。")
        note = str(decision_row.get("note") or "").strip()[:500]
        t = truth[iid]
        d_ok = (decision == "accept") == bool(t["valid"])
        e_ok = evidence_id == t["correct_evidence"]
        total += 0.6 * (1.0 if d_ok else 0.0) + 0.4 * (1.0 if e_ok else 0.0)
        if d_ok:
            decision_correct_count += 1
        if e_ok:
            evidence_correct_count += 1
        feedback.append(
            {
                "item_id": iid,
                "title": it["title"],
                "decision": decision,
                "evidence_id": evidence_id,
                "note": note,
                "decision_correct": d_ok,
                "evidence_correct": e_ok,
                "correct_decision": "accept" if t["valid"] else "reject",
                "correct_evidence": t["correct_evidence"],
                "explanation": t["explanation"],
                "valid": bool(t["valid"]),
            }
        )
    n = max(1, len(items))
    review_score = round(100.0 * total / n, 1)
    return {
        "review_score": review_score,
        "items_total": len(items),
        "decision_correct_count": decision_correct_count,
        "evidence_correct_count": evidence_correct_count,
        "feedback": feedback,
    }
