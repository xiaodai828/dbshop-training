"""工单 2：秒杀库存扣减与并发事务方案。

学习者在真实 SQLite 上以多种事务编排模式并发回放 200 个下单请求，
后端统计超卖、锁冲突、重试、吞吐与 P95 延迟。
"""
import math
import os
import random
import re
import sqlite3
import statistics
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..config import (
    BENCH_BUSY_TIMEOUT_MS,
    BENCH_INITIAL_STOCK,
    BENCH_TOTAL_REQUESTS,
    BENCH_WORKERS,
)
from .common import ValidationError

SKU_ID = 1001
QTY = 1
PERF_TARGET_RPS = 200.0

PATTERNS = [
    {
        "value": "single",
        "label": "单条 SQL 自动提交",
        "desc": "不显式开启事务，直接执行扣减 UPDATE（原子条件更新时最简洁）。",
        "steps": ["UPDATE 库存", "自动提交"],
    },
    {
        "value": "read_then_write",
        "label": "应用层先读后写",
        "desc": "先 SELECT 读取库存（:stock_before），模拟应用层思考 1~4ms 后再执行 UPDATE。",
        "steps": ["SELECT stock", "业务处理", "UPDATE"],
    },
    {
        "value": "tx_deferred",
        "label": "BEGIN DEFERRED 事务",
        "desc": "先读后写放在同一个延迟事务里；读锁升级为写锁时易触发 SQLITE_BUSY。",
        "steps": ["BEGIN DEFERRED", "SELECT", "UPDATE", "COMMIT"],
    },
    {
        "value": "tx_immediate",
        "label": "BEGIN IMMEDIATE 事务",
        "desc": "进入事务即申请写锁，模拟悲观锁串行扣减；持锁期间其他请求排队或失败。",
        "steps": ["BEGIN IMMEDIATE", "UPDATE", "COMMIT"],
    },
    {
        "value": "optimistic",
        "label": "乐观锁 + 版本号重试",
        "desc": "先读 stock 与 version（:version_before），带版本条件更新；失败时按重试参数重试。",
        "steps": ["SELECT stock, version", "业务处理", "UPDATE ... WHERE version = :version_before", "冲突重试"],
    },
]

SQL_PLACEHOLDERS = [
    {"name": ":sku_id", "desc": "商品 SKU，固定为 1001"},
    {"name": ":qty", "desc": "购买数量，固定为 1"},
    {"name": ":order_id", "desc": "本次请求的订单号，如 ORD-0001"},
    {"name": ":stock_before", "desc": "读取到的库存快照（read_then_write / tx_deferred / optimistic 可用，其余模式为 NULL）"},
    {"name": ":version_before", "desc": "读取到的版本号（仅 optimistic 可用，其余模式为 NULL）"},
]


def task_meta() -> dict:
    return {
        "task": "concurrency",
        "title": "秒杀库存扣减的并发方案",
        "subtitle": "工单 02 · 压测出现超卖与锁冲突",
        "scenario": {
            "sku_id": SKU_ID,
            "initial_stock": BENCH_INITIAL_STOCK,
            "total_requests": BENCH_TOTAL_REQUESTS,
            "workers": BENCH_WORKERS,
            "qty_per_request": QTY,
            "busy_timeout_ms": BENCH_BUSY_TIMEOUT_MS,
        },
        "targets": [
            "0 超卖：成功下单数不能超过初始库存，库存不能为负",
            "成功售罄：40 件库存应全部卖出，不能因为条件写错少卖",
            "稳定性：锁冲突/版本冲突导致的最终失败数尽可能为 0，并控制重试开销",
        ],
        "patterns": PATTERNS,
        "placeholders": SQL_PLACEHOLDERS,
        "initial_pattern": "single",
        "initial_sql": "UPDATE inventory SET stock = stock - :qty WHERE sku_id = :sku_id AND stock >= :qty",
        "initial_reason": "",
    }


def _validate_payload(payload: dict) -> dict:
    pattern = (payload.get("pattern") or "").strip()
    valid_patterns = {p["value"] for p in PATTERNS}
    if pattern not in valid_patterns:
        raise ValidationError("请选择合法的并发编排模式。")
    sql_text = (payload.get("deduct_sql") or "").strip()
    if not sql_text:
        raise ValidationError("请填写库存扣减 SQL。")
    statements = [s.strip() for s in sql_text.split(";") if s.strip()]
    if len(statements) != 1:
        raise ValidationError("库存扣减 SQL 只能是单条 UPDATE 语句。")
    sql = statements[0]
    if not re.match(r"^\s*(UPDATE|WITH)\b", sql, re.IGNORECASE):
        raise ValidationError("库存扣减 SQL 必须以 UPDATE 开头。")
    try:
        max_retries = int(payload.get("max_retries", 0))
        backoff_ms = int(payload.get("backoff_ms", 0))
    except (TypeError, ValueError):
        raise ValidationError("重试次数与退避时间必须是整数。")
    if not (0 <= max_retries <= 10):
        raise ValidationError("重试次数需在 0~10 之间。")
    if not (0 <= backoff_ms <= 200):
        raise ValidationError("退避时间需在 0~200ms 之间。")
    reason = (payload.get("reason") or "").strip()
    if not reason:
        raise ValidationError("请填写决策理由，说明为什么选择该编排模式与重试参数。")
    return {
        "pattern": pattern,
        "deduct_sql": sql,
        "max_retries": max_retries,
        "backoff_ms": backoff_ms,
        "reason": reason,
    }


def _init_bench_db(db_path: str, initial_stock: int) -> None:
    conn = sqlite3.connect(db_path, isolation_level=None, timeout=5)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute(
            "CREATE TABLE inventory (sku_id INTEGER PRIMARY KEY, stock INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 0)"
        )
        conn.execute(
            "INSERT INTO inventory(sku_id, stock, version) VALUES (?, ?, 0)", (SKU_ID, initial_stock)
        )
    finally:
        conn.close()


def _open_conn(db_path: str) -> sqlite3.Connection:
    timeout = BENCH_BUSY_TIMEOUT_MS / 1000.0
    conn = sqlite3.connect(db_path, timeout=timeout, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BENCH_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def _is_busy_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "locked" in text or "busy" in text


def _binds(order_id: str, stock_before=None, version_before=None) -> dict:
    return {
        "sku_id": SKU_ID,
        "qty": QTY,
        "order_id": order_id,
        "stock_before": stock_before,
        "version_before": version_before,
    }


def _execute_request(conn: sqlite3.Connection, sql: str, pattern: str, order_id: str, jitter: random.Random, max_retries: int, backoff_ms: int) -> dict:
    t0 = time.perf_counter()
    attempts = 0
    last_error = None
    while attempts <= max_retries:
        attempts += 1
        try:
            if pattern == "single":
                cur = conn.execute(sql, _binds(order_id))
                if cur.rowcount > 0:
                    return {"status": "success", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                stock = conn.execute("SELECT stock FROM inventory WHERE sku_id = ?", (SKU_ID,)).fetchone()["stock"]
                if stock <= QTY:
                    return {"status": "sold_out", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                return {
                    "status": "error",
                    "attempts": attempts,
                    "latency_ms": (time.perf_counter() - t0) * 1000,
                    "error": "SQL 未更新任何行（条件不匹配或版本/快照参数不适用）",
                }

            if pattern == "read_then_write":
                row = conn.execute("SELECT stock FROM inventory WHERE sku_id = ?", (SKU_ID,)).fetchone()
                stock_before = row["stock"]
                time.sleep(jitter.uniform(0.001, 0.004))
                cur = conn.execute(sql, _binds(order_id, stock_before=stock_before))
                if cur.rowcount > 0:
                    return {"status": "success", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                stock = conn.execute("SELECT stock FROM inventory WHERE sku_id = ?", (SKU_ID,)).fetchone()["stock"]
                if stock <= QTY:
                    return {"status": "sold_out", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                return {
                    "status": "error",
                    "attempts": attempts,
                    "latency_ms": (time.perf_counter() - t0) * 1000,
                    "error": "SQL 未更新任何行（条件不匹配）",
                }

            if pattern == "tx_deferred":
                conn.execute("BEGIN DEFERRED")
                try:
                    row = conn.execute("SELECT stock FROM inventory WHERE sku_id = ?", (SKU_ID,)).fetchone()
                    stock_before = row["stock"]
                    time.sleep(jitter.uniform(0.001, 0.003))
                    cur = conn.execute(sql, _binds(order_id, stock_before=stock_before))
                    updated = cur.rowcount
                    conn.execute("COMMIT")
                except Exception:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
                if updated > 0:
                    return {"status": "success", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                stock = conn.execute("SELECT stock FROM inventory WHERE sku_id = ?", (SKU_ID,)).fetchone()["stock"]
                if stock <= QTY:
                    return {"status": "sold_out", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                return {
                    "status": "error",
                    "attempts": attempts,
                    "latency_ms": (time.perf_counter() - t0) * 1000,
                    "error": "SQL 未更新任何行（条件不匹配）",
                }

            if pattern == "tx_immediate":
                conn.execute("BEGIN IMMEDIATE")
                try:
                    cur = conn.execute(sql, _binds(order_id))
                    updated = cur.rowcount
                    time.sleep(0.0015)
                    conn.execute("COMMIT")
                except Exception:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
                if updated > 0:
                    return {"status": "success", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                stock = conn.execute("SELECT stock FROM inventory WHERE sku_id = ?", (SKU_ID,)).fetchone()["stock"]
                if stock <= QTY:
                    return {"status": "sold_out", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                return {
                    "status": "error",
                    "attempts": attempts,
                    "latency_ms": (time.perf_counter() - t0) * 1000,
                    "error": "SQL 未更新任何行（条件不匹配）",
                }

            if pattern == "optimistic":
                row = conn.execute(
                    "SELECT stock, version FROM inventory WHERE sku_id = ?", (SKU_ID,)
                ).fetchone()
                stock_before, version_before = row["stock"], row["version"]
                time.sleep(jitter.uniform(0.001, 0.003))
                cur = conn.execute(
                    sql, _binds(order_id, stock_before=stock_before, version_before=version_before)
                )
                if cur.rowcount > 0:
                    return {"status": "success", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                now = conn.execute(
                    "SELECT stock FROM inventory WHERE sku_id = ?", (SKU_ID,)
                ).fetchone()["stock"]
                if now <= QTY:
                    return {"status": "sold_out", "attempts": attempts, "latency_ms": (time.perf_counter() - t0) * 1000}
                last_error = "版本冲突（乐观锁更新未命中）"
                # 版本冲突：进入下一轮重试
        except sqlite3.Error as exc:
            if _is_busy_error(exc):
                last_error = f"锁冲突：{exc}"
            else:
                return {
                    "status": "error",
                    "attempts": attempts,
                    "latency_ms": (time.perf_counter() - t0) * 1000,
                    "error": str(exc),
                }
        except Exception as exc:  # pragma: no cover - 防御性兜底
            return {
                "status": "error",
                "attempts": attempts,
                "latency_ms": (time.perf_counter() - t0) * 1000,
                "error": str(exc),
            }

        if attempts <= max_retries:
            delay = backoff_ms / 1000.0 * attempts + jitter.uniform(0, 0.002)
            if delay > 0:
                time.sleep(delay)

    return {
        "status": "error",
        "attempts": attempts,
        "latency_ms": (time.perf_counter() - t0) * 1000,
        "error": last_error or "重试次数耗尽",
    }


def _preflight(spec: dict) -> None:
    fd, path = tempfile.mkstemp(prefix="bench_preflight_", suffix=".db")
    os.close(fd)
    try:
        _init_bench_db(path, 100)
        conn = _open_conn(path)
        try:
            res = _execute_request(
                conn,
                spec["deduct_sql"],
                spec["pattern"],
                "PREFLIGHT",
                random.Random(1),
                max_retries=0,
                backoff_ms=0,
            )
        finally:
            conn.close()
        if res["status"] == "error":
            raise ValidationError(
                "扣减 SQL 预检失败："
                + res.get("error", "未知错误")
                + "。可用参数：:sku_id, :qty, :order_id, :stock_before, :version_before。"
            )
        if res["status"] != "success":
            raise ValidationError(
                "预检时库存为 100、version 为 0，但 SQL 未成功更新库存行。"
                "请检查 WHERE 条件、参数名与所选编排模式（例如 optimistic 模式需使用 :version_before）。"
            )
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
        for suffix in ("-wal", "-shm"):
            try:
                os.unlink(path + suffix)
            except OSError:
                pass


def evaluate(payload: dict) -> dict:
    spec = _validate_payload(payload)
    _preflight(spec)

    fd, path = tempfile.mkstemp(prefix="bench_run_", suffix=".db")
    os.close(fd)
    threads_local = threading.local()
    all_conns: list[sqlite3.Connection] = []
    conns_lock = threading.Lock()

    def get_conn() -> sqlite3.Connection:
        conn = getattr(threads_local, "conn", None)
        if conn is None:
            conn = _open_conn(path)
            threads_local.conn = conn
            with conns_lock:
                all_conns.append(conn)
        return conn

    try:
        _init_bench_db(path, BENCH_INITIAL_STOCK)
        t0 = time.perf_counter()

        def run_one(i: int) -> dict:
            conn = get_conn()
            return _execute_request(
                conn,
                spec["deduct_sql"],
                spec["pattern"],
                f"ORD-{i + 1:04d}",
                random.Random(1000 + i),
                spec["max_retries"],
                spec["backoff_ms"],
            )

        with ThreadPoolExecutor(max_workers=BENCH_WORKERS) as pool:
            results = list(pool.map(run_one, range(BENCH_TOTAL_REQUESTS)))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        check_conn = sqlite3.connect(path, timeout=5, isolation_level=None)
        check_conn.row_factory = sqlite3.Row
        try:
            row = check_conn.execute(
                "SELECT stock, version FROM inventory WHERE sku_id = ?", (SKU_ID,)
            ).fetchone()
            remaining_stock = int(row["stock"])
            final_version = int(row["version"])
        finally:
            check_conn.close()
    finally:
        for conn in all_conns:
            try:
                conn.close()
            except Exception:
                pass
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(path + suffix)
            except OSError:
                pass

    success = sum(1 for r in results if r["status"] == "success")
    sold_out = sum(1 for r in results if r["status"] == "sold_out")
    error_results = [r for r in results if r["status"] == "error"]
    errors = len(error_results)
    retries_used = sum(max(0, r["attempts"] - 1) for r in results)
    latencies = sorted(r["latency_ms"] for r in results)
    p95 = latencies[min(len(latencies) - 1, max(0, int(math.ceil(0.95 * len(latencies))) - 1))]
    median_latency = statistics.median(latencies)
    elapsed_sec = max(elapsed_ms / 1000.0, 0.001)
    throughput = BENCH_TOTAL_REQUESTS / elapsed_sec

    oversell = max(0, success - BENCH_INITIAL_STOCK)
    stock_diff = BENCH_INITIAL_STOCK - remaining_stock
    lost_updates = max(0, success - max(0, stock_diff)) if oversell > 0 else 0
    stock_anomaly = False
    if oversell == 0:
        expected_stock = max(0, BENCH_INITIAL_STOCK - success)
        stock_anomaly = remaining_stock != expected_stock

    error_samples = []
    for r in error_results:
        msg = r.get("error", "")
        if msg and msg not in error_samples:
            error_samples.append(msg)
        if len(error_samples) >= 3:
            break

    if oversell > 0 or stock_anomaly:
        correctness = 0.0
    else:
        correctness = 30.0 + 15.0 * min(1.0, success / BENCH_INITIAL_STOCK)
        if errors == 0:
            correctness += 10.0
    correctness = round(min(55.0, correctness), 1)

    perf_score = round(
        25.0 * max(0.0, min(1.0, math.log1p(throughput) / math.log1p(PERF_TARGET_RPS))), 1
    )
    stability = round(max(0.0, 20.0 - errors - min(4.0, retries_used * 0.05)), 1)
    total = round(correctness + perf_score + stability, 1)
    capped = False
    if oversell == 0 and not stock_anomaly and success < BENCH_INITIAL_STOCK and total > 75.0:
        total = 75.0
        capped = True

    if oversell > 0:
        verdict = f"发生超卖：成功下单 {success} 单，超过初始库存 {BENCH_INITIAL_STOCK} 件。"
    elif stock_anomaly:
        verdict = (
            f"库存账实不一致：成功下单 {success} 单，最终库存应为 "
            f"{max(0, BENCH_INITIAL_STOCK - success)}，实际为 {remaining_stock}。"
        )
    elif success < BENCH_INITIAL_STOCK:
        extra = f"（另有 {errors} 个请求失败）" if errors > 0 else ""
        verdict = (
            f"未超卖，但仅成功 {success}/{BENCH_INITIAL_STOCK} 单{extra}，"
            "检查库存条件是否过于严格（未售罄总分封顶 75）。"
        )
    elif errors > 0:
        verdict = f"未超卖，仍有 {errors} 个请求因锁冲突或重试耗尽失败。"
    elif total >= 85:
        verdict = "方案优秀：售罄、无超卖、无失败请求，并控制了重试开销。"
    else:
        verdict = "一致性通过：无超卖且售罄，可继续优化吞吐与重试开销。"

    return {
        "task": "concurrency",
        "score": total,
        "capped": capped,
        "verdict": verdict,
        "breakdown": [
            {
                "key": "correctness",
                "label": "一致性与正确性",
                "score": correctness,
                "max": 55,
                "hint": "不超卖 + 成功售罄 + 无最终失败请求",
            },
            {
                "key": "performance",
                "label": "吞吐性能",
                "score": perf_score,
                "max": 25,
                "hint": f"吞吐 {round(throughput, 1)} 请求/秒（目标 ≥ {int(PERF_TARGET_RPS)}）",
            },
            {
                "key": "stability",
                "label": "稳定性与重试开销",
                "score": stability,
                "max": 20,
                "hint": f"失败 {errors} 次，累计重试 {retries_used} 次",
            },
        ],
        "metrics": {
            "initial_stock": BENCH_INITIAL_STOCK,
            "total_requests": BENCH_TOTAL_REQUESTS,
            "success": success,
            "sold_out": sold_out,
            "errors": errors,
            "oversell": oversell,
            "stock_anomaly": stock_anomaly,
            "remaining_stock": remaining_stock,
            "lost_updates": lost_updates,
            "retries_used": retries_used,
            "throughput": round(throughput, 1),
            "elapsed_ms": round(elapsed_ms, 1),
            "p95_ms": round(p95, 2),
            "median_ms": round(median_latency, 2),
            "final_version": final_version,
            "error_samples": error_samples,
            "worker_count": BENCH_WORKERS,
        },
    }
