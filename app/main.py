"""FastAPI 入口：静态前端 + 工单评测 / AI 评审 / 裁决定稿接口。"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .ai import llm, reviewer
from .ai.knowledge import all_docs, kb_stats
from .config import WEB_DIR
from .db import init_training_db, load_meta
from .store import (
    get_submission,
    init_state_db,
    latest_submission,
    progress,
    save_adjudication,
    save_review,
    save_submission,
)
from .tasks import concurrency, diagnosis, sharding
from .tasks.common import ValidationError

TASK_META = {
    "diagnosis": diagnosis.task_meta,
    "concurrency": concurrency.task_meta,
    "sharding": sharding.task_meta,
}
TASK_EVAL = {
    "diagnosis": diagnosis.evaluate,
    "concurrency": concurrency.evaluate,
    "sharding": sharding.evaluate,
}
TASK_TITLES = {
    "diagnosis": {"title": "慢 SQL 诊断与索引优化", "code": "01", "focus": "索引设计与执行计划"},
    "concurrency": {"title": "秒杀库存扣减的并发方案", "code": "02", "focus": "事务隔离与并发控制"},
    "sharding": {"title": "大表扩容与分片沙盘", "code": "03", "focus": "容量规划与架构决策"},
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_training_db()
    init_state_db()
    yield


app = FastAPI(title="云杉商城 · 大促数据库实训台", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


def _check_task(task: str) -> None:
    if task not in TASK_META:
        raise HTTPException(status_code=404, detail="未知工单类型。")


def _public_submission(sub: dict) -> dict:
    review_public = reviewer.public_review(sub["review"]) if sub["review"] else None
    return {
        "submission_id": sub["id"],
        "task": sub["task"],
        "payload": sub["payload"],
        "result": sub["result"],
        "base_score": sub["base_score"],
        "review": review_public,
        "adjudication": sub["adjudication"],
        "review_score": sub["review_score"],
        "final_score": sub["final_score"],
        "finalized": sub["finalized"],
        "created_at": sub["created_at"],
        "weights": {"base": 0.8, "review": 0.2},
    }


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/meta")
def api_meta():
    stats = load_meta()["stats"]
    kb = kb_stats()
    llm_state = {
        "configured": llm.is_enabled(),
        "source": (
            f"LLM 评审（{llm.LLM_MODEL}）+ RAG 检索"
            if llm.is_enabled()
            else "本地规则评审 + RAG 检索"
        ),
    }
    return {
        "site": {
            "name": "云杉商城 · 大促数据库实训台",
            "course": "数据库原理与应用 · 企业场景学习与决策训练",
            "company": "云杉商城（虚构电商）",
            "role": "新入职数据库运维工程师（DBA）",
            "countdown": "距双 11 大促 48 小时",
        },
        "dataset": {
            "orders": stats.get("orders"),
            "order_items": stats.get("order_items"),
            "users": stats.get("users"),
            "products": stats.get("products"),
        },
        "llm": llm_state,
        "kb": kb,
        "progress": progress(),
        "tasks": TASK_TITLES,
        "flow": [
            {"step": "01", "title": "承接工单", "desc": "阅读企业场景、约束与访问模式"},
            {"step": "02", "title": "提交决策方案", "desc": "SQL / 索引 DDL / 事务编排 / 分片配置 + 理由"},
            {"step": "03", "title": "真实执行验证", "desc": "真实数据库执行、并发回放、容量模拟得分"},
            {"step": "04", "title": "AI 评审官", "desc": "规则引擎 + RAG 规范检索生成评审单"},
            {"step": "05", "title": "逐条裁决定稿", "desc": "用实测证据采纳或驳回，评审分占 20%"},
        ],
    }


@app.get("/api/kb")
def api_kb():
    return {"docs": all_docs()}


@app.get("/api/tasks/{task}")
def api_task(task: str):
    _check_task(task)
    meta = TASK_META[task]()
    latest = latest_submission(task)
    return {
        "meta": meta,
        "latest": _public_submission(latest) if latest else None,
        "progress": progress().get(task),
    }


@app.post("/api/tasks/{task}/submit")
def api_submit(task: str, payload: dict):
    _check_task(task)
    try:
        result = TASK_EVAL[task](payload)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:  # pragma: no cover - 防御性兜底
        raise HTTPException(status_code=500, detail=f"评测执行异常：{exc}")
    submission_id = save_submission(task, payload, result)
    sub = get_submission(submission_id)
    return _public_submission(sub)


@app.get("/api/submissions/{submission_id}")
def api_submission(submission_id: int):
    sub = get_submission(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="提交记录不存在。")
    return _public_submission(sub)


@app.post("/api/submissions/{submission_id}/review")
def api_review(submission_id: int):
    sub = get_submission(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="提交记录不存在。")
    if sub["review"]:
        return {"submission_id": submission_id, "review": reviewer.public_review(sub["review"])}
    review_private = reviewer.generate_review(sub["task"], sub["payload"], sub["result"])
    save_review(submission_id, review_private)
    sub = get_submission(submission_id)
    return {"submission_id": submission_id, "review": reviewer.public_review(sub["review"])}


@app.post("/api/submissions/{submission_id}/adjudicate")
def api_adjudicate(submission_id: int, body: dict):
    sub = get_submission(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="提交记录不存在。")
    if sub["finalized"]:
        raise HTTPException(status_code=400, detail="本轮评审已定稿，请重新提交方案开始新一轮。")
    if not sub["review"]:
        raise HTTPException(status_code=400, detail="请先送交 AI 评审官生成评审单。")
    decisions = body.get("decisions")
    try:
        scored = reviewer.score_adjudication(sub["review"], decisions)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    review_score = scored["review_score"]
    final_score = round(sub["base_score"] * 0.8 + review_score * 0.2, 1)
    save_adjudication(submission_id, scored, review_score, final_score)
    sub = get_submission(submission_id)
    return _public_submission(sub)
