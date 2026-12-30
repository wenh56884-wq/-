# tests/test_route_auth_matrix.py
# 职责：全路由鉴权矩阵——受保护路由无 token 一律 401、公开路由不得被鉴权拦截、单角色闸门跨角色一律 403。
# 说明：路由表动态发现（新增路由自动入阵）；token 离线签发；审计打桩不触库；公开清单显式白名单。

from __future__ import annotations

import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import auth
from app import main as main_mod

pytest.importorskip("fastapi")

# 公开路由白名单（方法+路径）：新增公开路由必须显式登记，否则按受保护路由要求 401。
_PUBLIC = frozenset({
    ("GET", "/health"),
    ("POST", "/auth/login"),
    ("GET", "/exam/notices"),
    ("GET", "/exam/notices/{notice_id}"),
    ("GET", "/exam/positions/facets"),
    ("GET", "/exam/positions"),
    ("GET", "/exam/positions/{position_id}"),
    ("GET", "/exam/stats"),
    ("GET", "/cert/list"),
    ("GET", "/job/list"),
    ("GET", "/job/list/{job_id}"),
    ("GET", "/job/stats"),
    ("GET", "/kg/stats"),
    ("GET", "/kg/jobs-by-skill"),
    ("GET", "/kg/skills-by-major"),
    ("GET", "/kg/explain"),
    ("GET", "/kg/facets"),
    ("GET", "/kg/neighborhood"),
    ("GET", "/qb/stats"),
    ("GET", "/qb/sources"),
    ("GET", "/qb/search"),
    ("GET", "/notifications/push/config"),
})


def _walk_routes(routes):
    """递归展开路由表（兼容懒加载 _IncludedRouter 与直接注册的 APIRoute）。"""
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
            continue
        orig = getattr(r, "original_router", None)
        sub = getattr(orig, "routes", None) or getattr(r, "routes", None)
        if sub:
            yield from _walk_routes(sub)


def _role_gate(dep) -> str | None:
    """依赖树里的单角色闸门：require_teacher / require_student（企业闸门由企业回归专测）。"""
    if dep.call is auth.require_teacher:
        return "teacher"
    if dep.call is auth.require_student:
        return "student"
    for d in dep.dependencies:
        gate = _role_gate(d)
        if gate:
            return gate
    return None


def _discover():
    protected: list[tuple[str, str]] = []
    wrong_role: list[tuple[str, str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for r in _walk_routes(main_mod.app.routes):
        for method in sorted(r.methods - {"HEAD", "OPTIONS"}):
            key = (method, r.path)
            if key in seen:
                continue
            seen.add(key)
            if key in _PUBLIC:
                continue
            protected.append(key)
            gate = _role_gate(r.dependant)
            if gate:
                for wrong in ("teacher", "student", "enterprise"):
                    if wrong != gate:
                        wrong_role.append((method, r.path, gate, wrong))
    protected.sort(key=lambda x: (x[1], x[0]))
    wrong_role.sort(key=lambda x: (x[1], x[0], x[3]))
    return protected, wrong_role


_PROTECTED, _WRONG_ROLE = _discover()
_PUBLIC_SORTED = sorted(_PUBLIC, key=lambda x: (x[1], x[0]))


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


@pytest.fixture(scope="module")
def client():
    mp = pytest.MonkeyPatch()
    mp.setattr(main_mod, "audit_event", lambda **kwargs: None)
    yield TestClient(main_mod.create_app())
    mp.undo()


@pytest.fixture(scope="module")
def tokens() -> dict[str, str]:
    identities = {
        "teacher": {"role": "teacher", "tenant_id": 1, "actor_id": 7,
                    "account": "T001", "name": "矩阵教师",
                    "student_no": None, "enterprise_id": None},
        "student": {"role": "student", "tenant_id": 1, "actor_id": 11,
                    "account": "AI20230001", "name": "矩阵学生",
                    "student_no": "AI20230001", "enterprise_id": None},
        "enterprise": {"role": "enterprise", "tenant_id": 1000, "actor_id": 3,
                       "account": "ENT-MATRIX", "name": "矩阵企业",
                       "student_no": None, "enterprise_id": 3},
    }
    return {role: auth.create_access_token(ident)[0]
            for role, ident in identities.items()}


def _request(client: TestClient, method: str, path: str, headers: dict | None = None):
    kwargs: dict = {"headers": headers or {}}
    if method in ("POST", "PUT", "PATCH"):
        kwargs["json"] = {}
    return client.request(method, _concrete(path), **kwargs)


@pytest.mark.parametrize(("method", "path"), _PROTECTED,
                         ids=[f"{m} {p}" for m, p in _PROTECTED])
def test_protected_route_without_token_is_401(client, method, path):
    """默认拒绝：任何受保护路由无 token → 401 JSON（绝不回 SPA 页面、绝不进业务层）。"""
    resp = _request(client, method, path)
    assert resp.status_code == 401, f"{method} {path} → {resp.status_code}: {resp.text[:200]}"
    assert resp.headers["content-type"].startswith("application/json")
    assert "detail" in resp.json()


@pytest.mark.parametrize(("method", "path"), _PUBLIC_SORTED,
                         ids=[f"{m} {p}" for m, p in _PUBLIC_SORTED])
def test_public_route_is_not_auth_gated(client, method, path):
    """公开契约：白名单路由不得被鉴权拦截（数据可用与否不影响本断言）。"""
    resp = _request(client, method, path)
    assert resp.status_code not in (401, 403), \
        f"{method} {path} 被鉴权拦截：{resp.status_code}"


@pytest.mark.parametrize(("method", "path", "gate", "wrong"), _WRONG_ROLE,
                         ids=[f"{m} {p} gate={g} wrong={w}"
                              for m, p, g, w in _WRONG_ROLE])
def test_single_role_gate_rejects_other_roles(client, tokens, method, path, gate, wrong):
    """单角色闸门：require_teacher/require_student 路由对其它角色 token 一律 403 JSON。"""
    resp = _request(client, method, path,
                    {"Authorization": f"Bearer {tokens[wrong]}"})
    assert resp.status_code == 403, \
        f"{method} {path} gate={gate} wrong={wrong} → {resp.status_code}: {resp.text[:200]}"
    assert resp.headers["content-type"].startswith("application/json")