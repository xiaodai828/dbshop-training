"""工单 3：大表扩容与分片沙盘。

基于企业访问模式与 12 个月后的数据规模，估算不同“归档 + 分片 + 读写分离 + 异构索引”组合的
P99、跨分片比例、DDL 时长、资源成本与运维风险。所有结果均为公开模型估算，便于教学解释。
"""
import math

from .common import ValidationError

YEAR_END_ROWS = 150_000_000
MONTHLY_ROWS = 6_250_000
BASE_DDL_HOURS_AT_80M = 4.0
BASE_COST_UNITS = 4.0

TARGETS = {"user": 80.0, "merchant": 300.0, "order": 40.0, "write": 120.0}
WEIGHTS = {"user": 15.0, "merchant": 10.0, "order": 7.0, "write": 8.0}
BASE_LATENCY = {"user": 120.0, "merchant": 800.0, "order": 60.0, "write": 180.0}
ONLINE_READ_WEIGHTS = {"user": 40.0, "merchant": 20.0, "order": 10.0}
PATH_LABELS = {"user": "用户查单", "merchant": "商家查单", "order": "订单号精确查", "write": "下单写入"}

ARCHIVE_OPTIONS = [
    {"value": 0, "label": "不归档", "desc": "24 个月订单全部留在在线表"},
    {"value": 6, "label": "保留近 6 个月", "desc": "在线表 3750 万行，历史查询回查冷存储"},
    {"value": 12, "label": "保留近 12 个月", "desc": "在线表 7500 万行，历史查询回查冷存储"},
    {"value": 24, "label": "保留近 24 个月", "desc": "在线表 1.5 亿行，冷热不分离"},
]

SHARD_MODES = [
    {"value": "none", "label": "不分片", "desc": "维持单表，仅依赖归档 / 读写分离优化"},
    {"value": "hash_user", "label": "按 user_id 哈希分片", "desc": "用户查单单分片命中；商家/订单号查询需异构路由"},
    {"value": "hash_order", "label": "按 order_id 哈希分片", "desc": "订单号查询单分片命中；用户/商家查询需异构路由"},
    {"value": "time_month", "label": "按 created_at 月分区", "desc": "时间范围查询可裁剪分区；写入集中最新分区，精确查询跨分区"},
]

SHARD_COUNTS = [4, 8, 12, 16, 32]

ACCESS_PATTERNS = [
    {"key": "user", "label": "用户查单", "share": 40, "filter": "user_id + 近 12 个月时间范围", "target": "P99 ≤ 80ms"},
    {"key": "merchant", "label": "商家查单", "share": 20, "filter": "merchant_id + 近 12 个月时间范围", "target": "P99 ≤ 300ms"},
    {"key": "order", "label": "订单号精确查", "share": 10, "filter": "order_id（任意 24 个月内订单）", "target": "P99 ≤ 40ms"},
    {"key": "report", "label": "运营报表聚合", "share": 10, "filter": "时间范围全量聚合", "target": "允许离线 / 归档库"},
    {"key": "write", "label": "下单写入", "share": 20, "filter": "INSERT 订单与明细", "target": "P99 ≤ 120ms"},
]


def task_meta() -> dict:
    return {
        "task": "sharding",
        "title": "大表扩容与分片沙盘",
        "subtitle": "工单 03 · 订单表 12 个月后达到 1.5 亿行",
        "scenario": {
            "current_rows": 80_000_000,
            "year_end_rows": YEAR_END_ROWS,
            "monthly_rows": MONTHLY_ROWS,
            "retention_months": 24,
            "current_ddl_hours": 4.0,
            "peak_write_tps": 2500,
            "peak_read_qps": 30000,
            "constraints": [
                "业务要求订单历史保留 24 个月可查，大促期间 0 停服窗口",
                "在线链路 SLA：用户查单 P99 ≤ 80ms、商家查单 ≤ 300ms、订单号精确查 ≤ 40ms、下单写入 ≤ 120ms",
                "运营报表允许走离线任务或归档库，不计入在线 SLA",
                "资源成本以“资源成本指数”衡量，基准单表 = 4.0",
            ],
        },
        "archive_options": ARCHIVE_OPTIONS,
        "shard_modes": SHARD_MODES,
        "shard_counts": SHARD_COUNTS,
        "access_patterns": ACCESS_PATTERNS,
        "initial_payload": {
            "archive_months": 0,
            "shard_mode": "none",
            "shard_count": 8,
            "hetero_index": False,
            "read_write_split": False,
        },
    }


def _validate(payload: dict) -> dict:
    try:
        archive_months = int(payload.get("archive_months", 0))
    except (TypeError, ValueError):
        raise ValidationError("归档保留时长不合法。")
    if archive_months not in (0, 6, 12, 24):
        raise ValidationError("归档选项只能是 不归档 / 6 / 12 / 24 个月。")
    mode = (payload.get("shard_mode") or "").strip()
    if mode not in {m["value"] for m in SHARD_MODES}:
        raise ValidationError("请选择合法的分片 / 分区策略。")
    try:
        shard_count = int(payload.get("shard_count", 8))
    except (TypeError, ValueError):
        raise ValidationError("分片数量不合法。")
    if shard_count not in SHARD_COUNTS:
        raise ValidationError("分片数量只能从 4 / 8 / 12 / 16 / 32 中选择。")
    hetero_index = bool(payload.get("hetero_index", False))
    read_write_split = bool(payload.get("read_write_split", False))
    reason = (payload.get("reason") or "").strip()
    if not reason:
        raise ValidationError("请填写决策理由，说明分片键与归档、成本之间的权衡。")
    return {
        "archive_months": archive_months,
        "shard_mode": mode,
        "shard_count": shard_count,
        "hetero_index": hetero_index,
        "read_write_split": read_write_split,
        "reason": reason,
    }


def _scale(rows: float) -> float:
    return max(0.12, math.sqrt(max(rows, 1.0) / YEAR_END_ROWS))


def _single(base: float, rows: float) -> float:
    return base * _scale(rows)


def _broadcast(base: float, rows: float) -> float:
    return _single(base, rows) * 2.2 + 25.0


def _simulate(spec: dict) -> dict:
    archive_months = spec["archive_months"]
    mode = spec["shard_mode"]
    hetero = spec["hetero_index"]
    rw = spec["read_write_split"]

    if archive_months == 0 or archive_months == 24:
        online_rows = YEAR_END_ROWS
    else:
        online_rows = MONTHLY_ROWS * archive_months

    # 冷存储回查惩罚：保留窗口小于查询所需的 12 个月时，商家/用户查询需要回查冷数据
    cold_user_penalty = 30.0 if archive_months < 12 else 0.0
    cold_merchant_penalty = 200.0 if archive_months < 12 else 0.0
    cold_order_penalty = 15.0 if archive_months < 24 else 0.0

    broadcast_paths: set[str] = set()
    partitions = None

    if mode == "none":
        shards_effective = 1
        table_rows = online_rows
        user_lat = _single(BASE_LATENCY["user"], table_rows)
        merchant_lat = _single(BASE_LATENCY["merchant"], table_rows)
        order_lat = _single(BASE_LATENCY["order"], table_rows)
        write_lat = _single(BASE_LATENCY["write"], table_rows)
        max_shard_rows = online_rows
    elif mode in ("hash_user", "hash_order"):
        shards_effective = spec["shard_count"]
        shard_rows = online_rows / shards_effective
        max_shard_rows = shard_rows
        table_rows = shard_rows
        if mode == "hash_user":
            user_lat = _single(BASE_LATENCY["user"], shard_rows)
            if hetero:
                order_lat = _single(BASE_LATENCY["order"], shard_rows) + 6.0
                merchant_lat = _single(BASE_LATENCY["merchant"], shard_rows) * 1.1 + 8.0
            else:
                order_lat = _broadcast(BASE_LATENCY["order"], shard_rows)
                merchant_lat = _broadcast(BASE_LATENCY["merchant"], shard_rows)
                broadcast_paths.update({"order", "merchant"})
        else:
            order_lat = _single(BASE_LATENCY["order"], shard_rows)
            if hetero:
                user_lat = _single(BASE_LATENCY["user"], shard_rows) + 6.0
                merchant_lat = _single(BASE_LATENCY["merchant"], shard_rows) * 1.1 + 8.0
            else:
                user_lat = _broadcast(BASE_LATENCY["user"], shard_rows)
                merchant_lat = _broadcast(BASE_LATENCY["merchant"], shard_rows)
                broadcast_paths.update({"user", "merchant"})
        write_lat = _single(BASE_LATENCY["write"], shard_rows) * (1.1 if hetero else 1.0)
    else:  # time_month
        if archive_months in (6, 12):
            partitions = archive_months
        else:
            partitions = 24
        shards_effective = partitions
        table_rows = MONTHLY_ROWS
        max_shard_rows = MONTHLY_ROWS
        user_lat = _single(BASE_LATENCY["user"], MONTHLY_ROWS) * 1.5 + 8.0
        merchant_lat = _single(BASE_LATENCY["merchant"], MONTHLY_ROWS) * 1.2 + 5.0
        if hetero:
            order_lat = _single(BASE_LATENCY["order"], MONTHLY_ROWS) + 6.0
        else:
            order_lat = _broadcast(BASE_LATENCY["order"], MONTHLY_ROWS)
            broadcast_paths.add("order")
        write_lat = _single(BASE_LATENCY["write"], MONTHLY_ROWS) * 1.8 * (1.1 if hetero else 1.0)

    user_lat += cold_user_penalty
    merchant_lat += cold_merchant_penalty
    order_lat += cold_order_penalty

    if rw:
        user_lat *= 0.72
        merchant_lat *= 0.72
        order_lat *= 0.72

    latencies = {
        "user": round(user_lat, 1),
        "merchant": round(merchant_lat, 1),
        "order": round(order_lat, 1),
        "write": round(write_lat, 1),
    }

    # 跨分片比例：只统计在线读流量（用户 40 / 商家 20 / 订单号 10）
    cross_weight = sum(ONLINE_READ_WEIGHTS[k] for k in broadcast_paths)
    total_read_weight = sum(ONLINE_READ_WEIGHTS.values())
    cross_ratio = cross_weight / total_read_weight if mode != "none" else 0.0

    ddl_hours = BASE_DDL_HOURS_AT_80M * (max_shard_rows / 80_000_000)
    cost_units = BASE_COST_UNITS
    if mode in ("hash_user", "hash_order"):
        cost_units += spec["shard_count"] * 0.25
    elif mode == "time_month":
        cost_units += 3.0
    if hetero:
        cost_units += 3.0
    if rw:
        cost_units += 2.5
    if archive_months > 0:
        cost_units += 1.0

    # 评分：SLA 40 + 跨分片 15 + 成本 20 + 运维风险 25
    paths = []
    sla_score = 0.0
    sla_failed = []
    for key in ("user", "merchant", "order", "write"):
        lat = latencies[key]
        target = TARGETS[key]
        met = lat <= target
        ratio = min(1.0, target / max(lat, 0.001))
        factor = 1.0 if met else 0.3 * (ratio ** 2)
        sla_score += WEIGHTS[key] * factor
        if not met:
            sla_failed.append(key)
        paths.append(
            {
                "key": key,
                "label": PATH_LABELS[key],
                "latency_ms": lat,
                "target_ms": target,
                "weight": WEIGHTS[key],
                "met": met,
                "routed_single": key not in broadcast_paths,
            }
        )
    sla_score = round(sla_score, 1)
    efficiency_score = round(15.0 * (1.0 - cross_ratio), 1)
    cost_score = round(20.0 * max(0.12, min(1.0, math.sqrt(BASE_COST_UNITS / cost_units))), 1)

    risks = []

    def add_risk(deduction: float, text: str, level: str = "medium"):
        risks.append({"text": text, "deduction": round(deduction, 1), "level": level})

    if archive_months == 0:
        add_risk(2.0, "未做冷热归档，在线数据持续膨胀到 1.5 亿行", "medium")
    elif archive_months == 6:
        add_risk(2.0, "热数据仅保留近 6 个月，12 个月内的历史查询需回查冷存储", "medium")
    if mode == "none":
        if online_rows >= 100_000_000:
            add_risk(8.0, f"单表仍有 {online_rows / 1e8:.1f} 亿行，读写集中在单库，缺少水平扩展能力", "high")
        elif online_rows >= 50_000_000:
            add_risk(6.0, f"单表仍有 {online_rows / 1e8:.2f} 亿行，读写集中在单库", "medium")
        elif online_rows >= 25_000_000:
            add_risk(4.0, "单表读写集中，缺少水平扩展能力", "medium")
        else:
            add_risk(2.0, "单表读写集中，后续增长仍需二次改造", "low")
    if mode == "time_month":
        add_risk(5.0, "按创建时间分区后写入集中在最新分区，存在写入热点", "high")
    if mode in ("hash_user", "hash_order"):
        if spec["shard_count"] >= 32:
            add_risk(3.0, "32 个分片的运维、备份与扩容管理成本偏高", "medium")
        elif spec["shard_count"] >= 16:
            add_risk(1.0, "16 个分片带来额外的运维与监控成本", "low")
    if mode != "none":
        add_risk(2.0, "从单表迁移到分片/分区需要双写、校验与灰度切流", "medium")
    if hetero:
        add_risk(3.0, "异构路由索引存在同步延迟与额外维护成本", "medium")
    if rw:
        add_risk(3.0, "读写分离存在主从延迟：下单后立即查询可能读到旧数据", "medium")
    if archive_months > 0:
        add_risk(1.0, "归档任务、冷存储与历史查询改造带来持续运维成本", "low")
    ddl_deduction = min(10.0, max(0.0, (ddl_hours - 2.0) * 2.5))
    if ddl_deduction > 0:
        add_risk(ddl_deduction, f"单表/单分片 DDL 预计 {ddl_hours:.1f} 小时，超过大促变更窗口", "high")

    total_deduction = sum(r["deduction"] for r in risks)
    risk_score = round(max(0.0, 25.0 - total_deduction), 1)

    raw_total = round(sla_score + efficiency_score + cost_score + risk_score, 1)
    sla_all_met = len(sla_failed) == 0
    total = raw_total if sla_all_met else min(raw_total, 78.0)
    capped = (not sla_all_met) and raw_total > 78.0

    if sla_all_met and total >= 85:
        verdict = "演练方案优秀：在线链路 SLA 全部达标，路由、成本与运维风险较为均衡。"
    elif sla_all_met:
        verdict = "演练方案合格：在线链路 SLA 全部达标，可继续优化成本或运维复杂度。"
    elif capped:
        verdict = "存在未达标在线链路，触发 SLA 硬约束封顶 78 分；请优先处理不达标链路。"
    else:
        verdict = "演练方案待改进：12 个月后规模下仍有明显 SLA、路由或运维风险。"

    return {
        "task": "sharding",
        "score": total,
        "raw_score": raw_total,
        "capped": capped,
        "verdict": verdict,
        "sla_all_met": sla_all_met,
        "breakdown": [
            {
                "key": "sla",
                "label": "在线链路 SLA",
                "score": sla_score,
                "max": 40,
                "hint": (
                    "全部达标"
                    if sla_all_met
                    else "未达标：" + "、".join(PATH_LABELS[k] for k in sla_failed)
                ),
            },
            {
                "key": "efficiency",
                "label": "跨分片路由效率",
                "score": efficiency_score,
                "max": 15,
                "hint": f"在线读流量跨分片占比 {round(cross_ratio * 100, 1)}%",
            },
            {
                "key": "cost",
                "label": "资源成本控制",
                "score": cost_score,
                "max": 20,
                "hint": f"资源成本指数 {round(cost_units, 1)}（基准 {BASE_COST_UNITS}）",
            },
            {
                "key": "risk",
                "label": "运维与变更风险",
                "score": risk_score,
                "max": 25,
                "hint": f"风险项累计扣分 {round(total_deduction, 1)}",
            },
        ],
        "metrics": {
            "online_rows": online_rows,
            "max_shard_rows": round(max_shard_rows),
            "shards_effective": shards_effective,
            "partitions": partitions,
            "ddl_hours": round(ddl_hours, 2),
            "cost_units": round(cost_units, 1),
            "cross_shard_ratio": round(cross_ratio, 3),
            "broadcast_paths": sorted(broadcast_paths),
            "latencies": latencies,
            "targets": TARGETS,
            "paths": paths,
            "sla_failed": sla_failed,
            "risks": sorted(risks, key=lambda r: -r["deduction"]),
        },
    }


def evaluate(payload: dict) -> dict:
    spec = _validate(payload)
    return _simulate(spec)
