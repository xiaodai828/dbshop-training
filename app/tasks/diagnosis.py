"""工单 1：慢 SQL 诊断与索引优化。

学习者在真实 SQLite 数据库（12 万订单 / 约 30 万订单明细）上提交改写 SQL 与索引 DDL，
后端真实建索引、跑执行计划、计时并校验结果集。
"""
import math
import re
import sqlite3
import statistics
import threading
import time

from ..config import TRAINING_DB
from ..db import get_connection, load_meta
from .common import ValidationError

_eval_lock = threading.Lock()
_baseline_cache: dict = {}
_baseline_lock = threading.Lock()

INDEX_DDL_RE = re.compile(
    r"^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+(IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][A-Za-z0-9_]*)\s+"
    r"ON\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^;]+)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
READ_ONLY_SQL_RE = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)
FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)


def _split_statements(text: str) -> list[str]:
    return [part.strip() for part in text.split(";") if part.strip()]


def _table_schema() -> list[dict]:
    conn = get_connection(TRAINING_DB)
    try:
        tables = {}
        for table in ("orders", "order_items", "users", "products"):
            cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
            tables[table] = [
                {"name": c["name"], "type": c["type"], "pk": bool(c["pk"])} for c in cols
            ]
        return tables
    finally:
        conn.close()


def task_meta() -> dict:
    meta = load_meta()
    stats = meta["stats"]
    total = max(1, stats.get("orders", 1))
    status_rows = []
    for status in ("PAID", "PENDING", "CANCELLED", "REFUNDED"):
        count = int(stats.get("status_dist", {}).get(status, 0))
        status_rows.append(
            {"status": status, "count": count, "ratio": round(count * 100.0 / total, 1)}
        )
    return {
        "task": "diagnosis",
        "title": "慢 SQL 诊断与索引优化",
        "subtitle": "工单 01 · “我的订单”接口 P99 4.8s",
        "slow_sql": meta["slow_sql"],
        "stats": {
            "orders": stats.get("orders"),
            "order_items": stats.get("order_items"),
            "users": stats.get("users"),
            "products": stats.get("products"),
            "status_rows": status_rows,
        },
        "schema": _table_schema(),
        "params_note": "评测将用 4 组隐藏参数执行，参数为 :user_id 与 :since，请保留命名参数。",
        "rules": [
            "仅允许提交一条 SELECT / WITH 查询，不得修改数据",
            "索引区仅允许 CREATE INDEX 语句，最多新增 2 个索引（评测最多接受 4 条）",
            "评分同时考虑：结果一致性、真实耗时收益、执行计划、索引维护成本",
        ],
        "enterprise_limits": "每月最多新增 2 个索引；单索引不超过 3 列；禁止为低选择性列单独建索引。",
        "initial_sql": meta["slow_sql"],
    }


def _connection_plan(conn: sqlite3.Connection, sql: str, params: dict) -> list[str]:
    rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    return [str(r["detail"]) for r in rows]


def _get_baseline() -> dict:
    with _baseline_lock:
        if "value" in _baseline_cache:
            return _baseline_cache["value"]
        meta = load_meta()
        sql = meta["slow_sql"]
        test_params = meta["test_params"]
        conn = sqlite3.connect(str(TRAINING_DB), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA automatic_index = OFF")
            expected = []
            times = []
            for p in test_params:
                rows = [tuple(r) for r in conn.execute(sql, p).fetchall()]
                expected.append(rows)
                for _ in range(2):
                    t0 = time.perf_counter()
                    conn.execute(sql, p).fetchall()
                    times.append((time.perf_counter() - t0) * 1000.0)
            plan = _connection_plan(conn, sql, test_params[0])
            value = {
                "expected": expected,
                "times": times,
                "median_ms": round(statistics.median(times), 3),
                "plan": plan,
                "test_params": test_params,
            }
            _baseline_cache["value"] = value
            return value
        finally:
            conn.close()


def _parse_index_ddl(ddl_text: str) -> list[dict]:
    statements = _split_statements(ddl_text or "")
    if len(statements) > 4:
        raise ValidationError("索引 DDL 一次最多提交 4 条 CREATE INDEX 语句。")
    parsed = []
    for stmt in statements:
        m = INDEX_DDL_RE.match(stmt)
        if not m:
            raise ValidationError(
                "索引区只允许 CREATE INDEX 语句，示例：CREATE INDEX idx_name ON orders(user_id, status, created_at)"
            )
        name = m.group(3)
        table = m.group(4).lower()
        parsed.append(
            {
                "sql": stmt,
                "name": name,
                "table": table,
                "unique": bool(m.group(1)),
                "raw_columns": m.group(5).strip(),
            }
        )
    return parsed


def analyze_indexes(new_indexes: list[dict]) -> dict:
    """索引成本分析：返回成本分与可读的风险标记。"""
    flags = {
        "low_selectivity_status": False,
        "too_many": False,
        "redundant": False,
        "wide": [],
    }
    score = 15.0
    for idx in new_indexes:
        cols = idx["columns"]
        if idx["table"] == "orders" and cols == ["status"]:
            flags["low_selectivity_status"] = True
            score -= 8.0
        if len(cols) > 3:
            flags["wide"].append(idx["name"])
            score -= 3.0 * (len(cols) - 3)
    if len(new_indexes) > 2:
        flags["too_many"] = True
        score -= 5.0 * (len(new_indexes) - 2)
    reported = set()
    for a in new_indexes:
        for b in new_indexes:
            if a["name"] == b["name"] or a["table"] != b["table"]:
                continue
            ca, cb = a["columns"], b["columns"]
            if len(ca) < len(cb) and cb[: len(ca)] == ca:
                key = tuple(sorted((a["name"], b["name"])))
                if key not in reported:
                    reported.add(key)
                    flags["redundant"] = True
                    score -= 5.0
    return {"score": round(max(0.0, min(15.0, score)), 2), "flags": flags}


def evaluate(payload: dict) -> dict:
    sql_text = (payload.get("sql_text") or "").strip()
    index_ddl = (payload.get("index_ddl") or "").strip()
    reason = (payload.get("reason") or "").strip()
    if not sql_text:
        raise ValidationError("请填写改写后的 SQL。")
    if not reason:
        raise ValidationError("请填写决策理由，说明为什么这样改写 SQL 和设计索引。")
    statements = _split_statements(sql_text)
    if len(statements) != 1:
        raise ValidationError("SQL 区只能提交一条只读查询语句。")
    learner_sql = statements[0]
    if not READ_ONLY_SQL_RE.match(learner_sql) or FORBIDDEN_SQL_RE.search(learner_sql):
        raise ValidationError("只允许提交一条只读的 SELECT / WITH 查询。")

    index_specs = _parse_index_ddl(index_ddl)
    baseline = _get_baseline()
    test_params = baseline["test_params"]

    with _eval_lock:
        admin = sqlite3.connect(str(TRAINING_DB), isolation_level=None, timeout=10)
        admin.row_factory = sqlite3.Row
        created_names: list[str] = []
        try:
            existing = {
                r["name"]
                for r in admin.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            for spec in index_specs:
                if spec["name"] in existing:
                    raise ValidationError(f"索引名 {spec['name']} 已存在，请更换名称。")
            for spec in index_specs:
                try:
                    admin.execute(spec["sql"])
                    created_names.append(spec["name"])
                except sqlite3.Error as exc:
                    raise ValidationError(f"索引 DDL 执行失败：{exc}")

            new_indexes = []
            for name in created_names:
                master = admin.execute(
                    "SELECT tbl_name FROM sqlite_master WHERE type='index' AND name=?", (name,)
                ).fetchone()
                if master is None:
                    continue
                cols_info = admin.execute(f'PRAGMA index_info("{name}")').fetchall()
                new_indexes.append(
                    {
                        "name": name,
                        "table": master["tbl_name"].lower(),
                        "columns": [c["name"] for c in cols_info],
                    }
                )

            eval_conn = sqlite3.connect(str(TRAINING_DB), isolation_level=None, timeout=10)
            eval_conn.row_factory = sqlite3.Row
            try:
                eval_conn.execute("PRAGMA query_only = ON")
                eval_conn.execute("PRAGMA automatic_index = OFF")
                per_case = []
                learner_times = []
                for i, p in enumerate(test_params):
                    try:
                        result_rows = [tuple(r) for r in eval_conn.execute(learner_sql, p).fetchall()]
                    except sqlite3.Error as exc:
                        raise ValidationError(f"SQL 执行失败：{exc}")
                    expected = baseline["expected"][i]
                    matched = result_rows == expected
                    case_times = []
                    for _ in range(5):
                        t0 = time.perf_counter()
                        eval_conn.execute(learner_sql, p).fetchall()
                        dt = (time.perf_counter() - t0) * 1000.0
                        case_times.append(dt)
                        learner_times.append(dt)
                    per_case.append(
                        {
                            "case": i + 1,
                            "matched": matched,
                            "expected_rows": len(expected),
                            "actual_rows": len(result_rows),
                            "median_ms": round(statistics.median(case_times), 3),
                        }
                    )
                learner_plan = _connection_plan(eval_conn, learner_sql, test_params[0])
            finally:
                eval_conn.close()
        finally:
            for name in created_names:
                try:
                    admin.execute(f'DROP INDEX IF EXISTS "{name}"')
                except sqlite3.Error:
                    pass
            admin.close()

    learner_ms = round(statistics.median(learner_times), 3)
    baseline_ms = baseline["median_ms"]
    speedup = round(baseline_ms / max(learner_ms, 0.05), 1)

    passed = sum(1 for c in per_case if c["matched"])
    correctness_score = round(25.0 * passed / len(per_case), 1)

    log_ratio = math.log(max(speedup, 0.01)) / math.log(25.0)
    latency_score = round(40.0 * max(0.0, min(1.0, log_ratio)), 1)

    index_analysis = analyze_indexes(new_indexes)

    plan_text = " | ".join(learner_plan)
    plan_low = plan_text.lower()
    scan_orders = bool(re.search(r"scan\s+(?:o|orders)\b", plan_low))
    scan_items = bool(re.search(r"scan\s+(?:i|order_items)\b", plan_low))
    temp_order = "use temp b-tree for order by" in plan_low
    plan_score = 20.0
    if scan_orders:
        plan_score -= 7.0
    if scan_items:
        plan_score -= 7.0
    if temp_order:
        plan_score -= 6.0
    orders_cols = [idx["columns"] for idx in new_indexes if idx["table"] == "orders"]
    user_leading = [cols for cols in orders_cols if cols and cols[0] == "user_id"]
    ideal_order_index = any(cols[:3] == ["user_id", "status", "created_at"] for cols in orders_cols)
    suboptimal_order_index = bool(user_leading) and not ideal_order_index
    if suboptimal_order_index:
        plan_score -= 6.0
    plan_score = round(max(0.0, plan_score), 1)

    raw_total = round(correctness_score + latency_score + index_analysis["score"] + plan_score, 1)
    index_flags = index_analysis["flags"]
    rule_violation = bool(
        index_flags.get("low_selectivity_status")
        or index_flags.get("too_many")
        or index_flags.get("redundant")
        or index_flags.get("wide")
    )
    capped = rule_violation and raw_total > 78.0
    total = 78.0 if capped else raw_total

    if passed < len(per_case):
        verdict = "结果集与基准不一致，请先修正 SQL 语义。"
    elif capped:
        verdict = "违反企业索引规范或索引预算（低选择性单列索引 / 冗余索引 / 索引过多或过宽），总分封顶 78。"
    elif total >= 85:
        verdict = "方案优秀：结果一致、索引命中，且控制了维护成本。"
    elif total >= 60:
        verdict = "方案合格：可用，但仍存在可优化空间。"
    else:
        verdict = "方案待改进：请结合执行计划与耗时继续迭代。"

    return {
        "task": "diagnosis",
        "score": total,
        "raw_score": raw_total,
        "capped": capped,
        "verdict": verdict,
        "breakdown": [
            {
                "key": "correctness",
                "label": "结果正确性",
                "score": correctness_score,
                "max": 25,
                "hint": f"{passed}/{len(per_case)} 组隐藏参数结果与基准完全一致",
            },
            {
                "key": "latency",
                "label": "实测耗时收益",
                "score": latency_score,
                "max": 40,
                "hint": f"基准 {baseline_ms}ms → 方案 {learner_ms}ms，加速 {speedup}x",
            },
            {
                "key": "plan",
                "label": "执行计划质量",
                "score": plan_score,
                "max": 20,
                "hint": "orders/order_items 避免全表扫描，ORDER BY 尽量利用索引顺序",
            },
            {
                "key": "cost",
                "label": "索引维护成本",
                "score": index_analysis["score"],
                "max": 15,
                "hint": "每新增索引都会增加写入放大与存储成本，禁止低选择性列单独建索引",
            },
        ],
        "metrics": {
            "baseline_ms": baseline_ms,
            "learner_ms": learner_ms,
            "speedup": speedup,
            "tests_passed": passed,
            "tests_total": len(per_case),
            "cases": per_case,
            "new_indexes": new_indexes,
            "index_count": len(new_indexes),
            "baseline_plan": baseline["plan"],
            "learner_plan": learner_plan,
            "plan_flags": {
                "scan_orders": scan_orders,
                "scan_items": scan_items,
                "temp_order": temp_order,
                "suboptimal_order_index": suboptimal_order_index,
            },
            "index_flags": index_analysis["flags"],
        },
    }
