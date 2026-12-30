# app/db_common.py
# 职责：路由与服务层共享的基础设施工具（MySQL 连接、游标取值、统一异常翻译）。
# 边界：只做连接创建与异常到 HTTP 状态码的映射，不含任何业务规则与数值计算。

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pymysql
from fastapi import HTTPException, status

from agents.tools import ToolContext
from app.audit import audit_event


def mysql_conn() -> pymysql.connections.Connection:
    """按全局配置创建 DictCursor MySQL 连接。"""
    from app.config import get_settings

    s = get_settings()
    return pymysql.connect(
        host=s.mysql_host, port=s.mysql_port, user=s.mysql_user,
        password=s.mysql_password, database=s.mysql_db, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )


def fetch_one(cur: Any, sql: str, params: tuple = ()) -> dict[str, Any] | None:
    cur.execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row else None


def fetch_all(cur: Any, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


def json_list(raw: Any) -> list:
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def actor_id(ctx: ToolContext) -> int:
    return int((ctx.teacher_id if ctx.actor_type == "teacher" else ctx.student_id) or 0)


def guard_tool_call(call: Callable[[], Any]) -> Any:
    """PermissionError→403、ValueError→422，其余异常原样抛出。"""
    try:
        return call()
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def student_action_guard(
    ctx: ToolContext, action_prefix: str, action: str, call: Callable[[], Any]
) -> Any:
    """学生智能体接口守卫：校验身份、翻译异常并记录审计耗时。"""
    if not ctx.student_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="缺少学生身份")
    started = time.perf_counter()
    try:
        return call()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=f"模型调用失败：{exc}")
    finally:
        audit_event(
            tenant_id=ctx.tenant_id, actor_type=ctx.actor_type,
            actor_id=ctx.student_id,
            action=f"{action_prefix}.{action}", target=str(ctx.student_id),
            duration_ms=(time.perf_counter() - started) * 1000,
        )


@contextmanager
def http_errors(value_status: int | None = None) -> Iterator[None]:
    """把 PermissionError 译为 403；给定 value_status 时把 ValueError 译为对应状态码。"""
    try:
        yield
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        if value_status is None:
            raise
        raise HTTPException(status_code=value_status, detail=str(exc))
