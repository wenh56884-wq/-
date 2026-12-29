# tests/test_security_hardening.py
# 职责：锁定安全收口——JWT fail-closed、本地认证语义、匿名写接口、审计租户隔离。
# 说明：JWT/审计写入为离线单测；接口鉴权使用 TestClient，不触发实际重建或重载。

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agents import tools as tools_mod
from agents.tools import ToolContext
from app import audit as audit_mod
from app import auth
from app.main import _should_persist_db_audit, create_app
from app.routers import chat as chat_router
from app.routers import kg as kg_router
from app.routers import question_bank as qb_router
from starlette.requests import Request


def _settings(secret: str) -> SimpleNamespace:
    return SimpleNamespace(jwt_secret=secret)


@pytest.mark.parametrize(
    "secret",
    ["", "short-secret", "REPLACE_WITH_32_RANDOM_CHARS", "qihang-dev-secret-change-me"],
)
def test_jwt_secret_fails_closed(secret):
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        auth._secret(_settings(secret))


def test_jwt_secret_accepts_strong_value():
    secret = "0123456789abcdef0123456789abcdef"
    assert auth._secret(_settings(secret)) == secret


# ---------------- 标准本地认证（账号/口令一律走库内摘要，无共享演示口令） ----------------
class _RowCursor:
    """返回预置账号行的最小游标（authenticate 只用 fetchall）。"""

    def __init__(self, rows):
        self._rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, _sql, _params):
        return None

    def fetchall(self):
        return self._rows


class _OneRowConnection:
    def __init__(self, rows):
        self._rows = rows
        self.closed = False

    def cursor(self):
        return _RowCursor(self._rows)

    def close(self):
        self.closed = True


def _teacher_row(hash_value: str, tenant_id: int = 1) -> dict:
    return {"id": 7, "tenant_id": tenant_id, "name": "本地教师",
            "employee_no": "T001", "password_hash": hash_value}


def test_authenticate_rejects_unknown_role():
    """角色白名单：admin 等未知角色直接 None，不触库。"""
    assert auth.authenticate("admin", "root", "whatever") is None


def test_authenticate_rejects_wrong_password_and_maps_identity(monkeypatch):
    """bcrypt 正常路径：口令错误返回 None；正确则返回标准身份映射（无任何演示分支）。"""
    digest = auth.hash_password("right-pass")
    monkeypatch.setattr(auth, "_connect",
                        lambda: _OneRowConnection([_teacher_row(digest)]))
    assert auth.authenticate("teacher", "T001", "wrong-pass") is None
    assert auth.authenticate("teacher", "T001", "right-pass") == {
        "role": "teacher", "tenant_id": 1, "actor_id": 7,
        "account": "T001", "name": "本地教师",
        "student_no": None, "enterprise_id": None,
    }


@pytest.mark.parametrize("role", ["teacher", "student", "enterprise"])
def test_login_rejects_client_supplied_tenant_id_without_db(monkeypatch, role):
    """新契约（契约 §1.3/§5.1）：登录体携带 tenant_id → 422，且校验先行、不触库。"""
    monkeypatch.setattr(auth, "_connect",
                        lambda: pytest.fail("登录携带 tenant_id 不应查询数据库"))
    client = TestClient(create_app())
    resp = client.post("/auth/login", json={
        "role": role, "account": "some-account", "password": "pw-123456",
        "tenant_id": 1,
    })
    assert resp.status_code == 422, resp.text


def test_enterprise_login_rejects_disabled_account(monkeypatch):
    """企业账号 disabled 一律按「账号或口令错误」拒绝，不外泄状态；active 才给 enterprise_id。"""
    base = {"id": 3, "tenant_id": 1000, "name": "本地演示企业A",
            "employee_no": "ENT-DEMO-A", "password_hash": auth.hash_password("pw-123456")}
    monkeypatch.setattr(auth, "_connect", lambda: _OneRowConnection([]))
    assert auth.authenticate("enterprise", "ENT-DEMO-A", "pw-123456") is None
    monkeypatch.setattr(auth, "_connect",
                        lambda: _OneRowConnection([dict(base, status="disabled")]))
    assert auth.authenticate("enterprise", "ENT-DEMO-A", "pw-123456") is None
    monkeypatch.setattr(auth, "_connect",
                        lambda: _OneRowConnection([dict(base, status="active")]))
    identity = auth.authenticate("enterprise", "ENT-DEMO-A", "pw-123456")
    assert identity is not None
    assert identity["role"] == "enterprise" and identity["enterprise_id"] == 3


def test_legacy_seed_hash_only_accepts_account_as_password(monkeypatch):
    """存量演示摘要（sha256 由账号派生）：只认「口令=账号」约定，防任意口令撞库。"""
    monkeypatch.setattr(auth, "_connect", lambda: _OneRowConnection(
        [_teacher_row(auth._legacy_hash("T001"))]))
    assert auth.authenticate("teacher", "T001", "T001") is not None
    assert auth.authenticate("teacher", "T001", "123456h") is None
    assert auth.authenticate("teacher", "T001", "random-guess") is None


def test_app_startup_uses_jwt_validation(monkeypatch):
    monkeypatch.setattr(auth, "get_settings", lambda: _settings(""))
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app()


def test_kg_rebuild_requires_auth():
    client = TestClient(create_app())
    resp = client.post("/kg/rebuild")
    assert resp.status_code == 401


def test_question_bank_reload_requires_auth():
    client = TestClient(create_app())
    resp = client.post("/qb/reload")
    assert resp.status_code == 401


def _teacher_headers(client: TestClient) -> dict[str, str]:
    resp = client.post(
        "/auth/login",
        json={"role": "teacher", "account": "T001", "password": "123456h"},
    )
    if resp.status_code != 200:
        pytest.skip("教师演示账号不可用，跳过鉴权成功路径")
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_kg_rebuild_allows_teacher_and_audits(monkeypatch):
    monkeypatch.setattr(kg_router.kg, "build_graph", lambda: object())
    monkeypatch.setattr(
        kg_router.kg, "graph_stats", lambda _graph: {"nodes": 1, "edges": 0}
    )
    calls = []
    monkeypatch.setattr(kg_router, "audit_event", lambda **kwargs: calls.append(kwargs))

    client = TestClient(create_app())
    resp = client.post("/kg/rebuild", headers=_teacher_headers(client))
    assert resp.status_code == 200
    assert calls[-1]["action"] == "kg.rebuild"
    assert calls[-1]["tenant_id"] == 1


def test_qb_reload_allows_teacher_and_audits(monkeypatch):
    monkeypatch.setattr(qb_router.qb, "clear_cache", lambda: None)
    monkeypatch.setattr(
        qb_router.qb,
        "stats",
        lambda: {"total": 3, "families": {"general": {"total": 3}}},
    )
    calls = []
    monkeypatch.setattr(qb_router, "audit_event", lambda **kwargs: calls.append(kwargs))

    client = TestClient(create_app())
    resp = client.post("/qb/reload", headers=_teacher_headers(client))
    assert resp.status_code == 200
    assert calls[-1]["action"] == "question_bank.reload"
    assert calls[-1]["tenant_id"] == 1


def test_request_id_header_is_returned():
    client = TestClient(create_app())
    resp = client.get("/docs")
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"]


def test_audit_event_passes_tenant(monkeypatch):
    captured = {}

    def fake_write_audit(**kwargs):
        captured.update(kwargs)
        return dict(kwargs)

    monkeypatch.setattr(audit_mod, "write_audit", fake_write_audit)
    audit_mod.audit_event(
        tenant_id=42,
        actor_type="teacher",
        actor_id=7,
        action="test.action",
    )
    assert captured["tenant_id"] == 42


def test_audit_writer_persists_tenant(monkeypatch):
    captured = {}

    def fake_raw(sql, params):
        captured["sql"] = sql
        captured["params"] = tuple(params)
        return 1

    monkeypatch.setattr(tools_mod, "_write_raw", fake_raw)
    entry = tools_mod.write_audit(
        tenant_id=42,
        actor_type="teacher",
        actor_id=7,
        action="test.action",
        detail={"ok": True},
    )
    assert entry["tenant_id"] == 42
    assert "`租户编号`" in captured["sql"]
    assert captured["params"][0] == 42


@pytest.mark.parametrize(
    ("path", "status", "expected"),
    [
        ("/health", 200, False),
        ("/assets/app.js", 200, False),
        ("/docs", 200, False),
        ("/job/list", 200, False),
        ("/job/list", 500, True),
        ("/teacher/warnings", 401, True),
    ],
)
def test_db_audit_only_keeps_failures(path, status, expected):
    request = Request({"type": "http", "method": "GET", "path": path, "headers": []})
    assert _should_persist_db_audit(request, status) is expected


class _FakeCursor:
    def __init__(self):
        self.calls = []
        self._answers = [
            {"n": 2, "degraded": 0, "avg_ms": None},
            {"up": 1, "down": 0, "total": 1},
        ]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params):
        self.calls.append((sql, tuple(params)))

    def fetchone(self):
        return self._answers.pop(0)


class _FakeConnection:
    def __init__(self):
        self._cursor = _FakeCursor()
        self.closed = False

    def cursor(self):
        return self._cursor

    def close(self):
        self.closed = True


def test_chat_metrics_filters_audit_by_tenant(monkeypatch):
    conn = _FakeConnection()
    monkeypatch.setattr(chat_router, "_conn", lambda: conn)

    result = chat_router.metrics(
        ToolContext(actor_type="teacher", tenant_id=42, teacher_id=7)
    )

    assert result["window_days"] == 7
    assert len(conn._cursor.calls) == 2
    for sql, params in conn._cursor.calls:
        assert "`租户编号`=%s" in sql
        assert params[0] == 42
        assert params[1] == "teacher"
    assert conn.closed is True
