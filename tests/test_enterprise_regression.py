# tests/test_enterprise_regression.py
# 职责：企业端六项回归门禁——绩点型 JD 的 gpa_gate 隔离、GET 伪造身份 422、失败审计主体、
#       HTTPException 头保留、画像缺失不出分、list_jobs 解析字段形状一致。
# 说明：全部离线（dependency_overrides 注入身份 + 队列游标替身），不依赖 MySQL 行内容与个人路径；
#       断言只针对契约行为，不绑定具体实现方式，供 engine / 路由修复后回归使用。

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from agents.tools import ToolContext
from app import main as app_main
from app.auth import create_access_token, get_current_ctx
from app.main import create_app
from app.routers import enterprise
from engine import candidate_search as cs
from engine import recommend
from engine.rules import RECOMMEND_WEIGHTS

pytest.importorskip("fastapi")

_TENANT = 7
_ENT_ID = 3
_ENT = ToolContext(actor_type="enterprise", tenant_id=_TENANT, enterprise_id=_ENT_ID)
# 身份字段只认 JWT；任何 GET 带上这些 query 参数都必须 422（铁律 2）
_FORGED_FIELDS = ("tenant_id", "enterprise_id", "teacher_id", "student_id", "student_no")


# ---------------- 替身与夹具 ----------------
class _Cursor:
    """按 execute 次序弹出预置答案的游标替身；答案为行列表或异常。"""

    def __init__(self, answers: list):
        self.answers = answers
        self.current: list = []
        self.lastrowid = 0

    def execute(self, sql: str, params: tuple = ()) -> None:
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        self.current = answer

    def fetchone(self):
        return self.current[0] if self.current else None

    def fetchall(self):
        return list(self.current)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _Conn:
    def __init__(self, answers: list):
        self.cursor_object = _Cursor(answers)
        self.committed = False

    def cursor(self):
        return self.cursor_object

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


def _use_conn(monkeypatch, answers: list) -> _Conn:
    conn = _Conn(answers)
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    return conn


def _client(ctx: ToolContext | None = _ENT) -> TestClient:
    app = create_app()
    if ctx is not None:
        app.dependency_overrides[get_current_ctx] = lambda: ctx
    return TestClient(app)


def _audit_spy(monkeypatch) -> list[dict[str, Any]]:
    """屏蔽企业端业务审计落库，并记录每次调用的 ctx，供断言审计主体。"""
    calls: list[dict[str, Any]] = []

    def spy(ctx: ToolContext, request, action: str, target: str = "",
            detail=None, duration_ms=None) -> None:
        calls.append({"ctx": ctx, "action": action, "target": target,
                      "detail": dict(detail or {})})

    monkeypatch.setattr(enterprise, "_audit", spy)
    return calls


def _grant_row(key: str = "K1", student_no: str = "S001") -> dict:
    return {
        "grant_id": 11, "grant_level": "profile", "candidate_key": key,
        "school_tenant_id": _TENANT, "student_no": student_no,
        "full_name": "测试学生", "college": "信息学院",
        "major": "数据科学与大数据技术", "grade": "大三",
    }


def _job_row(status: str = "open", raw: Any = None) -> dict:
    spec = cs.parse_jd("Java 后端开发工程师，要求本科，平均分 80")
    return {
        "job_id": 5, "title": "Java 后端开发工程师", "status": status,
        "parsed_jd": spec if raw is None else json.dumps(spec, ensure_ascii=False),
        "created_at": None,
    }


def _full_profile(student_no: str = "S001") -> dict:
    return {
        "student_no": student_no, "term": "2025-2026-1",
        "major": "数据科学与大数据技术", "gpa": 88.0,
        "skills": ["Java程序设计", "数据结构"], "directions": ["数据"],
        "abilities": None,
    }


# ---------------- 一、绩点型 JD：gpa_gate 不参与 dims / 权重 / 理由 ----------------
_GPA_JD_TEXT = "数据开发工程师，要求本科，绩点 3.2"


def _gpa_candidate() -> dict:
    return {
        "candidate_key": "K1", "full_name": "测试学生", "grant_level": "profile",
        "college": "信息学院", "major": "数据科学与大数据技术", "grade": "大三",
        "gpa": 70.0, "skills": ["Python程序设计", "Spark"], "directions": ["数据"],
        "abilities": None,
    }


def test_parse_gpa_jd_sets_only_gpa_gate():
    """前置口径：绩点型 JD 解析出 min_gpa，且没有百分制门槛。"""
    jd = cs.parse_jd(_GPA_JD_TEXT)
    assert jd["min_gpa"] == 3.2
    assert jd["min_academic_score"] is None


def test_rank_gpa_jd_excludes_gpa_gate_from_dims_and_weights():
    """绩点型 JD：dims 不含 gpa_gate，总分等于其余维度按权重重归后的加权和。"""
    ranked = cs.rank_candidates(cs.parse_jd(_GPA_JD_TEXT), [_gpa_candidate()])
    item = ranked["items"][0]
    assert "gpa_gate" not in item["dims"], item["dims"]
    dims = item["dims"]
    expected = sum(RECOMMEND_WEIGHTS[k] * v for k, v in dims.items()) \
        / sum(RECOMMEND_WEIGHTS[k] for k in dims)
    assert item["final_score"] == pytest.approx(expected, abs=1e-4)


def test_rank_gpa_jd_excludes_gpa_gate_from_reasons():
    """绩点型 JD：命中/缺口/建议里不得出现成绩门槛话术；绩点门槛本身仍如实展示。"""
    ranked = cs.rank_candidates(cs.parse_jd(_GPA_JD_TEXT), [_gpa_candidate()])
    item = ranked["items"][0]
    reasons = " ".join(item["命中"] + item["缺口"] + item["建议"])
    for word in ("成绩", "门槛", "均分"):
        assert word not in reasons, (word, reasons)
    assert ranked["jd"]["min_gpa"] == 3.2
    assert ranked["jd"]["min_academic_score"] is None


def test_percent_jd_keeps_gpa_gate():
    """对照组：含百分制门槛的 JD，gpa_gate 仍参与打分（防止修复误伤既有口径）。"""
    jd = cs.parse_jd("数据开发工程师，要求本科，平均分 80")
    ranked = cs.rank_candidates(jd, [_gpa_candidate()])
    item = ranked["items"][0]
    assert item["dims"]["gpa_gate"] == pytest.approx(70.0 / 80.0, abs=1e-4)


def test_search_api_gpa_jd_item_has_no_gpa_gate(monkeypatch):
    """接口层同口径：按绩点型 JD 检索，返回条目的 dims 不含 gpa_gate。"""
    monkeypatch.setattr(cs, "authorized_pool", lambda tenant_id: [_grant_row()])
    monkeypatch.setattr(cs, "load_profiles",
                        lambda pool, term: {(_TENANT, "S001"): _full_profile()})
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "2025-2026-1")
    _audit_spy(monkeypatch)
    resp = _client().post("/enterprise/candidates/search",
                          json={"jd_text": _GPA_JD_TEXT, "top_n": 10})
    assert resp.status_code == 200, resp.text
    assert "gpa_gate" not in resp.json()["items"][0]["dims"]


# ---------------- 二、GET 伪造身份字段一律 422（铁律 2） ----------------
def _get_routes() -> list[str]:
    """从路由表取全部企业端 GET 路径，路径参数填占位值，新增端点自动纳入。"""
    paths: list[str] = []
    for route in enterprise.router.routes:
        if "GET" in getattr(route, "methods", set()) and "{" in route.path:
            paths.append(route.path.format(candidate_key="K1", request_id=1))
        elif "GET" in getattr(route, "methods", set()):
            paths.append(route.path)
    return sorted(paths)


def test_get_routes_discovered():
    assert "/enterprise/jobs" in _get_routes()


@pytest.mark.parametrize("field", _FORGED_FIELDS)
@pytest.mark.parametrize("path", _get_routes())
def test_get_with_forged_identity_field_is_422(monkeypatch, path: str, field: str):
    """GET 带伪造身份 query 参数：422，且在到达数据层之前就被拒绝。"""
    monkeypatch.setattr(enterprise, "_conn",
                        lambda: pytest.fail("伪造身份请求不应触达数据层"))
    resp = _client().get(path, params={field: "999", "job_id": 1})
    assert resp.status_code == 422, (path, field, resp.text)


# ---------------- 三、企业失败审计：actor_id 必须是 enterprise_id ----------------
@pytest.mark.parametrize("role,extra,expected_actor", [
    ("enterprise", {"enterprise_id": _ENT_ID}, _ENT_ID),
    ("teacher", {"teacher_id": 21}, 21),
    ("student", {"student_id": 31}, 31),
])
def test_failure_audit_uses_role_actor_id(monkeypatch, role: str, extra: dict,
                                          expected_actor: int):
    """带真实 JWT 的失败请求：请求级审计的 actor_type/actor_id 取自 token 内对应角色字段。"""
    token, _ = create_access_token(
        {"role": role, "tenant_id": _TENANT, "actor_id": expected_actor,
         "account": "acct", "name": "", "student_no": None, **extra})
    captured: list[dict[str, Any]] = []

    def spy(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {}

    monkeypatch.setattr(app_main, "audit_event", spy)
    headers = {"Authorization": f"Bearer {token}"}
    if role == "enterprise":
        # 企业端接口：非法 status 由校验层 422，不触达数据层
        resp = _client(None).get("/enterprise/jobs", params={"status": "bogus"},
                               headers=headers)
    else:
        # 教师/学生进不了企业端（403 角色守卫），改用各角色均可访问的 /chat 校验失败
        resp = _client(None).post("/chat", json={}, headers=headers)
    assert resp.status_code == 422, resp.text
    role_audits = [c for c in captured if c["actor_type"] == role]
    assert role_audits, captured
    for call in role_audits:
        assert call["actor_id"] == expected_actor, call
        assert call["tenant_id"] == _TENANT, call


def test_enterprise_failure_audit_actor_is_not_zero(monkeypatch):
    """企业请求失败时不得把 actor_id 记成 0（丢主体）或租户号（串主体）。"""
    token, _ = create_access_token(
        {"role": "enterprise", "tenant_id": _TENANT, "actor_id": _ENT_ID,
         "account": "acct", "name": "", "student_no": None,
         "enterprise_id": _ENT_ID})
    captured: list[dict[str, Any]] = []

    def spy(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {}

    monkeypatch.setattr(app_main, "audit_event", spy)
    resp = _client(None).get("/enterprise/jobs", params={"status": "bogus"},
                            headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 422, resp.text
    ent = [c for c in captured if c["actor_type"] == "enterprise"]
    assert ent, captured
    assert {c["actor_id"] for c in ent} == {_ENT_ID}


# ---------------- 四、HTTPException 的 headers 必须保留 ----------------
def test_unauthorized_response_keeps_www_authenticate():
    """401 必须带 WWW-Authenticate: Bearer（HTTP 规范要求，前端据此引导重新登录）。"""
    resp = _client(None).get("/enterprise/jobs")
    assert resp.status_code == 401, resp.text
    assert resp.headers.get("www-authenticate") == "Bearer"


def test_http_exception_custom_headers_are_preserved(monkeypatch):
    """任意 HTTPException 自定义头（如 Retry-After / Location）原样透出到响应。"""
    app = create_app()

    def probe() -> None:
        raise HTTPException(status_code=429, detail="稍后再试",
                            headers={"Retry-After": "30", "X-Qihang-Probe": "1"})

    app.add_api_route("/__probe_headers__", probe, methods=["GET"])
    # 构建产物存在时 create_app 末尾挂了 "/" 静态目录，后加的路由会被它抢先匹配，
    # 故把探针挪到路由表最前，保证请求真正打到会抛 HTTPException 的端点。
    app.router.routes.insert(0, app.router.routes.pop())
    resp = TestClient(app).get("/__probe_headers__")
    assert resp.status_code == 429, resp.text
    assert resp.headers.get("retry-after") == "30"
    assert resp.headers.get("x-qihang-probe") == "1"


# ---------------- 五、候选人画像缺失：不得返回 0 分候选人 ----------------
def _patch_detail(monkeypatch, profile: Any) -> list[dict[str, Any]]:
    _use_conn(monkeypatch, [[_grant_row()], [_job_row()]])
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "")
    monkeypatch.setattr(recommend, "load_student",
                        lambda tenant_id, student_no, term: profile)
    return _audit_spy(monkeypatch)


@pytest.mark.parametrize("missing", [
    pytest.param(recommend._empty_profile("S001", ""), id="empty_profile"),
    pytest.param({}, id="no_profile"),
])
def test_candidate_detail_without_profile_is_404(monkeypatch, missing: dict):
    """详情：画像缺失（无成绩、无课程）→ 404「画像暂不可用」，不返回任何分数。"""
    audits = _patch_detail(monkeypatch, missing)
    resp = _client().get("/enterprise/candidates/K1", params={"job_id": 5})
    assert resp.status_code == 404, resp.text
    assert "画像" in resp.json()["detail"]
    assert "candidate" not in resp.json()
    assert not [a for a in audits if a["action"] == "enterprise.candidates.detail"]


def test_candidate_detail_with_real_profile_still_scores(monkeypatch):
    """对照组：画像齐备时详情照常 200 并给分，证明 404 只针对画像缺失。"""
    _patch_detail(monkeypatch, _full_profile())
    resp = _client().get("/enterprise/candidates/K1", params={"job_id": 5})
    assert resp.status_code == 200, resp.text
    assert resp.json()["candidate"]["academic_score"] == 88.0


def test_search_skips_candidate_without_profile(monkeypatch):
    """检索：画像缺失的授权候选人被跳过，不出现在结果里，note 如实说明。"""
    pool = [_grant_row("K1", "S001"), _grant_row("K2", "S002")]
    monkeypatch.setattr(cs, "authorized_pool", lambda tenant_id: pool)
    monkeypatch.setattr(cs, "load_profiles",
                        lambda p, term: {(_TENANT, "S001"): _full_profile()})
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "")
    _audit_spy(monkeypatch)
    resp = _client().post("/enterprise/candidates/search",
                          json={"jd_text": "数据开发工程师，要求本科，平均分 80"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [i["candidate_key"] for i in body["items"]] == ["K1"]
    assert body["candidate_cnt"] == 1
    assert all(i["academic_score"] is not None for i in body["items"])
    assert "已跳过" in body["note"]


# ---------------- 六、list_jobs 的解析字段形状与其他端点一致 ----------------
def _assert_parsed_jd_shape(parsed: Any, where: str) -> None:
    assert isinstance(parsed, dict), (where, parsed)
    assert set(parsed) == set(enterprise._PARSED_JD_KEYS), (where, sorted(parsed))
    for key in ("title", "direction", "education"):
        assert isinstance(parsed[key], str), (where, key)
    for key in ("skill_tags", "jd_keywords"):
        assert isinstance(parsed[key], list), (where, key)
    for key in ("min_academic_score", "min_gpa"):
        assert parsed[key] is None or isinstance(parsed[key], float), (where, key)


def test_list_jobs_parsed_jd_shape_matches_parse_endpoint(monkeypatch):
    """列表项 parsed_jd 与 /jobs/parse 返回的 parsed_jd 键集、形状一致（契约 §5.2）。"""
    rows = [_job_row(raw="json"), _job_row(raw="json")]
    monkeypatch.setattr(enterprise, "_conn", lambda: _Conn(
        [[{"total": 2}], rows]))
    _audit_spy(monkeypatch)
    client = _client()
    listed = client.get("/enterprise/jobs")
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 2
    parsed_ref = client.post("/enterprise/jobs/parse",
                             json={"jd_text": "Java 后端开发工程师，要求本科，平均分 80"}).json()["parsed_jd"]
    for index, item in enumerate(items):
        _assert_parsed_jd_shape(item["parsed_jd"], f"list[{index}]")
        assert item["parsed_jd"] == parsed_ref, index
    _assert_parsed_jd_shape(parsed_ref, "parse")


def test_list_jobs_parsed_jd_shape_matches_create_endpoint(monkeypatch):
    """列表项 parsed_jd 与 POST /jobs 创建返回的 parsed_jd 键集一致。"""
    _use_conn(monkeypatch, [[], [{"created_at": None}]])
    _audit_spy(monkeypatch)
    client = _client()
    created = client.post("/enterprise/jobs", json={
        "title": "Java 后端开发工程师",
        "jd_text": "Java 后端开发工程师，要求本科，平均分 80"})
    assert created.status_code == 200, created.text
    _assert_parsed_jd_shape(created.json()["parsed_jd"], "create")
    _use_conn(monkeypatch, [[{"total": 1}], [_job_row()]])
    listed = client.get("/enterprise/jobs")
    assert listed.status_code == 200, listed.text
    _assert_parsed_jd_shape(listed.json()["items"][0]["parsed_jd"], "list")
    assert set(listed.json()["items"][0]["parsed_jd"]) == set(created.json()["parsed_jd"])


def test_list_jobs_accepts_dict_and_json_spec(monkeypatch):
    """库内解析结果无论存 dict 还是 JSON 字符串，列表输出形状完全相同。"""
    shapes = []
    for raw in (None, "json"):
        _use_conn(monkeypatch, [[{"total": 1}], [_job_row(raw=raw)]])
        _audit_spy(monkeypatch)
        resp = _client().get("/enterprise/jobs")
        assert resp.status_code == 200, resp.text
        shapes.append(resp.json()["items"][0]["parsed_jd"])
    assert shapes[0] == shapes[1]
