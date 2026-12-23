"""训练数据库：首次启动时生成确定性种子数据，供慢 SQL 工单真实执行。"""
import json
import os
import random
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .config import DATA_DIR, TRAINING_DB

SEED_VERSION = "seed-v1-120k"
USERS_N = 20000
PRODUCTS_N = 2000
ORDERS_N = 120000

STATUS_DIST = [("PAID", 0.70), ("PENDING", 0.08), ("CANCELLED", 0.12), ("REFUNDED", 0.10)]
CITIES = ["杭州", "上海", "北京", "成都", "广州", "武汉", "南京", "西安", "苏州", "长沙"]
CATEGORIES = ["生鲜", "乳品", "零食", "粮油", "个护", "家居", "数码", "饮品"]

SLOW_SQL = """SELECT o.id, o.status, o.total_amount, i.product_name, i.qty
FROM orders o
JOIN order_items i ON i.order_id = o.id
WHERE o.user_id = :user_id
  AND o.status = 'PAID'
  AND o.created_at >= :since
ORDER BY o.created_at DESC
LIMIT 20;"""

_init_lock = threading.Lock()


def get_connection(path: Path | str = TRAINING_DB, timeout: float = 5.0) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=timeout, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def _weighted_status(rng: random.Random) -> str:
    x = rng.random()
    acc = 0.0
    for name, weight in STATUS_DIST:
        acc += weight
        if x < acc:
            return name
    return STATUS_DIST[-1][0]


def _build_seed(path: Path) -> None:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(
            """
            PRAGMA synchronous = OFF;
            PRAGMA journal_mode = MEMORY;
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                nickname TEXT NOT NULL,
                city TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE products (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                price REAL NOT NULL
            );
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                total_amount REAL NOT NULL,
                created_at TEXT NOT NULL,
                merchant_id INTEGER NOT NULL
            );
            CREATE TABLE order_items (
                id INTEGER PRIMARY KEY,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                qty INTEGER NOT NULL,
                price REAL NOT NULL
            );
            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        rng = random.Random(20261111)

        users = []
        base_user_dt = datetime(2024, 1, 1)
        for uid in range(1, USERS_N + 1):
            created = base_user_dt + timedelta(seconds=rng.randrange(0, 520 * 86400))
            users.append((uid, f"用户{uid:05d}", rng.choice(CITIES), created.strftime("%Y-%m-%d %H:%M:%S")))
        conn.executemany("INSERT INTO users(id, nickname, city, created_at) VALUES (?,?,?,?)", users)

        products = []
        product_names = []
        product_prices = []
        for pid in range(1, PRODUCTS_N + 1):
            price = round(rng.uniform(9.9, 699.0), 2)
            name = f"云杉{pid:04d}号商品"
            products.append((pid, name, rng.choice(CATEGORIES), price))
            product_names.append(name)
            product_prices.append(price)
        conn.executemany("INSERT INTO products(id, name, category, price) VALUES (?,?,?,?)", products)

        start_dt = datetime(2025, 6, 1)
        span_seconds = int((datetime(2026, 12, 1) - start_dt).total_seconds())
        item_choices = [1, 2, 3, 4]
        item_weights = [0.35, 0.35, 0.20, 0.10]

        order_batch = []
        item_batch = []
        item_id = 1
        for oid in range(1, ORDERS_N + 1):
            uid = rng.randint(1, USERS_N)
            merchant_id = int((rng.random() ** 1.8) * 200) + 1
            created_dt = start_dt + timedelta(seconds=rng.randrange(0, span_seconds))
            created_at = created_dt.strftime("%Y-%m-%d %H:%M:%S")
            status = _weighted_status(rng)
            n_items = rng.choices(item_choices, weights=item_weights, k=1)[0]
            total = 0.0
            for _ in range(n_items):
                pid = rng.randint(1, PRODUCTS_N)
                qty = rng.randint(1, 3)
                price = product_prices[pid - 1]
                total += price * qty
                item_batch.append((item_id, oid, pid, product_names[pid - 1], qty, price))
                item_id += 1
            order_batch.append((oid, uid, status, round(total, 2), created_at, merchant_id))
            if len(order_batch) >= 5000:
                conn.executemany(
                    "INSERT INTO orders(id, user_id, status, total_amount, created_at, merchant_id) VALUES (?,?,?,?,?,?)",
                    order_batch,
                )
                conn.executemany(
                    "INSERT INTO order_items(id, order_id, product_id, product_name, qty, price) VALUES (?,?,?,?,?,?)",
                    item_batch,
                )
                order_batch.clear()
                item_batch.clear()
        if order_batch:
            conn.executemany(
                "INSERT INTO orders(id, user_id, status, total_amount, created_at, merchant_id) VALUES (?,?,?,?,?,?)",
                order_batch,
            )
            conn.executemany(
                "INSERT INTO order_items(id, order_id, product_id, product_name, qty, price) VALUES (?,?,?,?,?,?)",
                item_batch,
            )

        # 选取 4 组隐藏评测参数：这些用户在 2026-01-01 之后至少有 3 笔 PAID 订单
        rows = conn.execute(
            """
            SELECT o.user_id AS uid, COUNT(*) AS c
            FROM orders o
            WHERE o.status = 'PAID' AND o.created_at >= '2026-01-01'
            GROUP BY o.user_id
            HAVING c >= 3
            ORDER BY o.user_id
            LIMIT 200
            """
        ).fetchall()
        params = []
        if len(rows) >= 4:
            picked = [rows[0], rows[len(rows) // 3], rows[2 * len(rows) // 3], rows[-1]]
            for r in picked:
                params.append({"user_id": int(r["uid"]), "since": "2026-01-01"})
        else:
            params = [{"user_id": 1, "since": "2026-01-01"}]

        count_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        count_items = conn.execute("SELECT COUNT(*) FROM order_items").fetchone()[0]
        status_rows = conn.execute("SELECT status, COUNT(*) AS c FROM orders GROUP BY status").fetchall()
        stats = {
            "orders": count_orders,
            "order_items": count_items,
            "users": USERS_N,
            "products": PRODUCTS_N,
            "status_dist": {r["status"]: int(r["c"]) for r in status_rows},
        }
        meta = {
            "seed_version": SEED_VERSION,
            "test_params": json.dumps(params, ensure_ascii=False),
            "stats": json.dumps(stats, ensure_ascii=False),
            "slow_sql": SLOW_SQL,
        }
        conn.executemany("INSERT INTO meta(key, value) VALUES (?,?)", list(meta.items()))
        conn.commit()
    finally:
        conn.close()


def init_training_db(force: bool = False) -> None:
    with _init_lock:
        if not force and TRAINING_DB.exists():
            try:
                conn = get_connection(TRAINING_DB)
                row = conn.execute("SELECT value FROM meta WHERE key = 'seed_version'").fetchone()
                conn.close()
                if row and row["value"] == SEED_VERSION:
                    return
            except Exception:
                pass
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = TRAINING_DB.with_suffix(".db.tmp")
        _build_seed(tmp)
        os.replace(tmp, TRAINING_DB)


def load_meta() -> dict:
    conn = get_connection(TRAINING_DB)
    try:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
        raw = {r["key"]: r["value"] for r in rows}
        return {
            "test_params": json.loads(raw.get("test_params", "[]")),
            "stats": json.loads(raw.get("stats", "{}")),
            "slow_sql": raw.get("slow_sql", SLOW_SQL),
        }
    finally:
        conn.close()
