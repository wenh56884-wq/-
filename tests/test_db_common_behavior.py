# tests/test_db_common_behavior.py
# 职责：钉住第一轮抽取的共享数据库工具行为（取值、JSON 列表、异常翻译、学生守卫）。
# 说明：全部离线假对象验证，不连接 MySQL；断言外部状态码与审计字段，不检查内部实现。

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from agents.tools import ToolContext  # noqa: E402
from app import db_common  # noqa: E402


class _Cursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.executed: list[tuple[str, tuple[Any, ...]]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.executed.append((sql, params))

    def fetchone(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows


@pytest.mark.parametrize("function", [db_common.fetch_one, db_common.fetch_all])
def test_fetch_helpers_copy_rows_and_pass_sql_params(function) -> None:
    cursor = _Cursor([{"id": 1}, {"id": 1}])
    expected = {"id": 1} if function is db_common.fetch_one else [{"id": 1}, {"id": 1}]
    assert function(cursor, "SELECT 1", (7,)) == expected
    assert cursor.executed == [("SELECT 1", (7,))]


def test_fetch_one_reports_missing_row_as_none() -> None:
    assert db_common.fetch_one(_Cursor([]), "SELECT 1") is None


@pytest.mark.parametrize("raw,expected", [
    (["Java"], ["Java"]),
    ('["Java","SQL"]', ["Java", "SQL"]),
    (None, []),
    ("", []),
    ('{"x":1}', []),
    ("bad-json", []),
])
def test_json_list_accepts_only_lists(raw: Any, expected: list[Any]) -> None:
    assert db_common.json_list(raw) == expected


def test_guard_tool_call_translates_permission_and_value_errors() -> None:
    assert db_common.guard_tool_call(lambda: "ok") == "ok"
    with pytest.raises(HTTPException) as permission:
        db_common.guard_tool_call(lambda: (_ for _ in ()).throw(PermissionError("禁用")))
    assert permission.value.status_code == 403
    assert permission.value.detail == "禁用"
    with pytest.raises(HTTPException) as value:
        db_common.guard_tool_call(lambda: (_ for _ in ()).throw(ValueError("参数错误")))
    assert value.value.status_code == 422
    assert value.value.detail == "参数错误"


@pytest.mark.parametrize("raised,status_code,detail", [
    (ValueError("参数错误"), 422, "参数错误"),
    (PermissionError("无权限"), 403, "无权限"),
    (RuntimeError("超时"), 502, "模型调用失败：超时"),
])
def test_student_action_guard_translates_and_audits(
        raised: BaseException, status_code: int, detail: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = ToolContext(
        actor_type="student", tenant_id=7, student_id=21,
        teacher_id=None, enterprise_id=None)
    audited: list[dict[str, Any]] = []
    monkeypatch.setattr(db_common, "audit_event", lambda **kwargs: audited.append(kwargs))

    def call() -> None:
        raise raised

    with pytest.raises(HTTPException) as exc:
        db_common.student_action_guard(ctx, "career", "forecast", call)
    assert exc.value.status_code == status_code
    assert exc.value.detail == detail
    assert audited == [{
        "tenant_id": 7, "actor_type": "student", "actor_id": 21,
        "action": "career.forecast", "target": "21",
        "duration_ms": audited[0]["duration_ms"],
    }]
    assert audited[0]["duration_ms"] >= 0


def test_student_action_guard_requires_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = ToolContext(
        actor_type="student", tenant_id=7, student_id=None,
        teacher_id=None, enterprise_id=None)
    monkeypatch.setattr(db_common, "audit_event", lambda **kwargs: None)
    with pytest.raises(HTTPException) as exc:
        db_common.student_action_guard(ctx, "career", "forecast", lambda: None)
    assert exc.value.status_code == 403
    assert exc.value.detail == "缺少学生身份"
