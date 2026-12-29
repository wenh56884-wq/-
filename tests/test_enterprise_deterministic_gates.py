# tests/test_enterprise_deterministic_gates.py
# 职责：企业端 B2B 六项确定性门禁——绩点型 JD 成绩维不参与、GET 伪造身份 422、
#       失败审计 enterprise_id、HTTPException headers 保留、画像缺失不返回 0 分、list_jobs 解析形状一致。
# 说明：全部离线（monkeypatch 数据层，不连 MySQL、不调 LLM、不写死口令/机器路径）；
#       断言只写契约与数学不变量（docs/校企B2B-MVP架构契约-v1.md §4/§5.2/§5.4/§5.5/§6/§11），不断言现状。

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from agents.tools import ToolContext
from app import main as app_main
from app.auth import create_access_token, get_current_ctx
from app.routers import enterprise
from engine import candidate_search as cs
from engine import recommend
from engine.rules import RECOMMEND_WEIGHTS

_ENT = ToolContext(actor_type="enterprise", tenant_id=7, enterprise_id=3)
_TENANT_ID = 7
_ENTERPRISE_ID = 3
_TERM = "2025-2026-1"

# 契约 §11：伪造身份字段一律 422，且不得进入查询
_IDENTITY_FIELDS = ("tenant_id", "enterprise_id", "teacher_id", "student_id", "student_no")


# ----------------------------------------------------------------
# 基础设施：离线连接桩、客户端、审计记录器
# ----------------------------------------------------------------
class _QueueCursor:
    """按 execute 次序弹出预置答案；答案可为行列表或异常实例。"""

    def __init__(self, answers: Sequence[Any]) -> None:
        self.answers = list(answers)
        self.executed: list[tuple[str, tuple]] = []
        self.current: list = []
        self.lastrowid = 0

    def execute(self, sql: str, params: tuple = ()) -> None:
        self.executed.append((sql, tuple(params)))
        answer = self.answers.pop(0) if self.answers else []
        if isinstance(answer, Exception):
            raise answer
        self.current = answer

    def fetchone(self):
        return self.current[0] if self.current else None

    def fetchall(self):
        return list(self.current)

    def __enter__(self) -> "_QueueCursor":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class _QueueConnection:
    def __init__(self, answers: Sequence[Any]) -> None:
        self.cursor_object = _QueueCursor(answers)
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self) -> _QueueCursor:
        return self.cursor_object

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


def _no_db(monkeypatch: pytest.MonkeyPatch) -> None:
    """任何触库都算失败：用于证明闸门在数据层之前生效。"""

    def _boom() -> None:
        raise AssertionError("闸门未生效：请求已进入数据层")

    monkeypatch.setattr(enterprise, "_conn", _boom)
    monkeypatch.setattr(cs, "authorized_pool",
                        lambda *_a, **_k: pytest.fail("闸门未生效：已读取授权池"))


@pytest.fixture(autouse=True)
def _audit_recorder(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """拦下请求级审计（失败请求会落库），测试全程不碰 MySQL。"""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(app_main, "audit_event", lambda **kw: calls.append(dict(kw)))
    monkeypatch.setattr(enterprise, "_audit", lambda *a, **k: None)
    return calls


def _client(ctx: ToolContext | None = _ENT) -> TestClient:
    app = app_main.create_app()
    if ctx is not None:
        app.dependency_overrides[get_current_ctx] = lambda: ctx
    return TestClient(app)


def _enterprise_token() -> str:
    """签一个企业 token（走真实 JWT 通道，不写死任何口令）。"""
    token, _expires = create_access_token({
        "role": "enterprise", "account": "gate-probe",
        "tenant_id": _TENANT_ID, "actor_id": _ENTERPRISE_ID,
    })
    return token


def _candidate(no: str, key: str, avg: float | None, skills: Sequence[str],
               directions: Sequence[str] = ("后端",),
               major: str = "软件工程") -> dict[str, Any]:
    """授权行 + 画像合并形状（契约 §3）；gpa 键承载百分制平均分（契约 §6）。"""
    return {
        "student_no": no, "full_name": "学生" + no, "name": "学生" + no,
        "candidate_key": key, "grant_level": "profile",
        "college": "信息学院", "major": major, "grade": "大三",
        "gpa": avg, "skills": list(skills), "directions": list(directions),
        "abilities": None,
    }


def _renormalized(dims: Mapping[str, float], available: Sequence[str]) -> float:
    """按 RECOMMEND_WEIGHTS 在可用维度内重归一——期望分由权重数学预推，非现状断言。"""
    total = sum(RECOMMEND_WEIGHTS[k] for k in available)
    return sum(RECOMMEND_WEIGHTS[k] * dims[k] for k in available) / total


def _by_key(ranked: Mapping[str, Any], key: str) -> dict[str, Any]:
    return {i["candidate_key"]: i for i in ranked["items"]}[key]


# ----------------------------------------------------------------
# 一、绩点型 JD（无百分制门槛）：gpa_gate 不参与 dims / 权重 / 理由（契约 §6.3）
# ----------------------------------------------------------------
_GPA_ONLY_JD = "后端开发工程师，要求 Java，绩点 3.2，本科"
_PERCENT_JD = "后端开发工程师，要求 Java，平均分 85，本科"
_BOTH_JD = "后端开发工程师，要求 Java，绩点 3.2，平均分 85，本科"

# 成绩维度相关话术：绩点型 JD 下三段式理由里一处都不许出现
_SCORE_WORDS = ("成绩", "门槛", "均分", "绩点")


def test_gpa_only_jd_parses_as_display_only():
    """「绩点 3.2」只进展示与 warnings，百分制门槛为空（契约 §5.2/§6.3）。"""
    spec = cs.parse_jd(_GPA_ONLY_JD)
    assert spec["min_gpa"] == 3.2
    assert spec["min_academic_score"] is None
    assert spec["warnings"], spec
    assert any("绩点" in w for w in spec["warnings"]), spec["warnings"]


def test_gpa_only_jd_drops_gpa_gate_dim_and_reason():
    """绩点型 JD：dims 无 gpa_gate、理由无成绩话术、分数等于剩余维度重归一。"""
    jd = cs.parse_jd(_GPA_ONLY_JD)
    ranked = cs.rank_candidates(jd, [_candidate("A", "KA", 55.0, ["Java程序设计"])],
                                top_n=5)
    item = ranked["items"][0]
    assert "gpa_gate" not in item["dims"], item["dims"]
    for section in ("命中", "缺口", "建议"):
        for text in item[section]:
            assert not any(word in text for word in _SCORE_WORDS), (section, text)
    # 权重数学预判：major 0.35 + skill 0.30 + interest 0.10，重归一后与引擎分一致
    available = ("major_match", "skill_cover", "interest_fit")
    assert item["final_score"] == pytest.approx(
        _renormalized(item["dims"], available), abs=1e-4)
    # 门槛仍在 JD 视图里如实展示，不参与打分
    assert ranked["jd"]["min_gpa"] == 3.2
    assert ranked["jd"]["min_academic_score"] is None


def test_gpa_only_jd_score_is_independent_of_academic_score():
    """绩点型 JD 下均分高低不得改变任何数值：两人仅均分不同 → 分数与维度完全一致。"""
    jd = cs.parse_jd(_GPA_ONLY_JD)
    pool = [_candidate("HI", "KHI", 95.0, ["Java程序设计"]),
            _candidate("LO", "KLO", 41.0, ["Java程序设计"])]
    ranked = cs.rank_candidates(jd, pool, top_n=5)
    hi, lo = _by_key(ranked, "KHI"), _by_key(ranked, "KLO")
    assert hi["final_score"] == lo["final_score"]
    assert hi["dims"] == lo["dims"]
    assert hi["命中"] == lo["命中"] and hi["缺口"] == lo["缺口"]
    # 同分按 candidate_key 升序稳定排序（确定性）
    assert [i["candidate_key"] for i in ranked["items"]] == ["KHI", "KLO"]
    # 均分仍如实回显为百分制 academic_score，不被换成 4 分制
    assert hi["academic_score"] == 95.0 and lo["academic_score"] == 41.0


def test_percent_gate_still_participates_in_scoring():
    """反向守卫：百分制门槛必须仍进 gpa_gate，防止把成绩维整体删掉。"""
    jd = cs.parse_jd(_PERCENT_JD)
    pool = [_candidate("HI", "KHI", 90.0, ["Java程序设计"]),
            _candidate("LO", "KLO", 60.0, ["Java程序设计"])]
    ranked = cs.rank_candidates(jd, pool, top_n=5)
    hi, lo = _by_key(ranked, "KHI"), _by_key(ranked, "KLO")
    assert "gpa_gate" in hi["dims"] and "gpa_gate" in lo["dims"]
    assert hi["dims"]["gpa_gate"] == pytest.approx(min(1.0, 90.0 / 85.0), abs=1e-4)
    assert lo["dims"]["gpa_gate"] == pytest.approx(60.0 / 85.0, abs=1e-4)
    assert hi["final_score"] > lo["final_score"]
    assert any("成绩" in text for text in lo["缺口"]), lo["缺口"]


def test_both_gates_score_on_percent_scale_only():
    """同时含绩点与百分制门槛：只按百分制算，不做「均分÷20」换算（契约 §6.3）。"""
    jd = cs.parse_jd(_BOTH_JD)
    assert jd["min_gpa"] == 3.2 and jd["min_academic_score"] == 85.0
    ranked = cs.rank_candidates(jd, [_candidate("LO", "KLO", 60.0, ["Java程序设计"])],
                                top_n=5)
    item = ranked["items"][0]
    assert item["dims"]["gpa_gate"] == pytest.approx(60.0 / 85.0, abs=1e-4)
    assert item["dims"]["gpa_gate"] != pytest.approx(min(1.0, 60.0 / 20.0 / 3.2), abs=1e-4)


def test_gpa_only_jd_score_matches_direct_score_job():
    """铁律 1：rank_candidates 的数值必须等于直接调 score_job（引擎是唯一真相源）。"""
    jd = cs.parse_jd(_GPA_ONLY_JD)
    candidate = _candidate("A", "KA", 55.0, ["Java程序设计"])
    ranked = cs.rank_candidates(jd, [candidate], top_n=1)
    direct = recommend.score_job(candidate, cs._虚拟岗位(jd))
    item = ranked["items"][0]
    assert item["final_score"] == direct["final_score"]
    assert item["dims"] == direct["dims"]
    assert item["命中"] == direct["hit_items"]
    assert item["缺口"] == direct["gap_items"]


# ----------------------------------------------------------------
# 二、企业端 GET 伪造身份字段一律 422，且不进入查询（铁律 2，契约 §4/§11）
# ----------------------------------------------------------------
_GET_ENDPOINTS: list[tuple[str, dict[str, Any]]] = [
    ("/enterprise/jobs", {}),
    ("/enterprise/candidates/K1", {"job_id": 5}),
    ("/enterprise/candidates/K1/contact", {}),
    ("/enterprise/candidates/K1/contact-status", {}),
    ("/enterprise/contacts", {}),
    ("/enterprise/contacts/9", {}),
]


@pytest.mark.parametrize("path,base_params", _GET_ENDPOINTS)
@pytest.mark.parametrize("field", _IDENTITY_FIELDS)
def test_enterprise_get_rejects_forged_identity_fields(
        monkeypatch: pytest.MonkeyPatch, path: str, base_params: dict[str, Any],
        field: str) -> None:
    """GET 查询串携带身份字段：422，且数据层一次都不能碰。"""
    _no_db(monkeypatch)
    resp = _client().get(path, params={**base_params, field: 999})
    assert resp.status_code == 422, (path, field, resp.text)


def test_enterprise_get_legit_params_still_work(monkeypatch: pytest.MonkeyPatch) -> None:
    """反向守卫：合法查询参数不得被闸门误伤（岗位列表正常 200）。"""
    spec = cs.parse_jd(_PERCENT_JD)
    row = {"job_id": 5, "title": "后端开发工程师", "status": "open",
           "parsed_jd": json.dumps(spec, ensure_ascii=False), "created_at": None}
    conn = _QueueConnection([[{"total": 1}], [row]])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    resp = _client().get("/enterprise/jobs", params={"status": "open", "page": 1,
                                                     "page_size": 20})
    assert resp.status_code == 200, resp.text
    assert resp.json()["total"] == 1


# ----------------------------------------------------------------
# 三、企业失败审计必须带正确的 enterprise_id（门禁：失败留痕可追责）
# ----------------------------------------------------------------
def test_enterprise_failure_audit_records_enterprise_id(
        monkeypatch: pytest.MonkeyPatch, _audit_recorder: list[dict[str, Any]]) -> None:
    """企业 token 触发失败请求：请求级审计 actor_id 必须是 enterprise_id，不是 0。"""
    monkeypatch.setattr(enterprise, "_conn", lambda: _QueueConnection([[]]))
    resp = _client(ctx=None).get(
        "/enterprise/candidates/K1", params={"job_id": 5},
        headers={"Authorization": f"Bearer {_enterprise_token()}"})
    assert resp.status_code == 404, resp.text
    assert _audit_recorder, "失败请求必须落审计"
    record = _audit_recorder[-1]
    assert record["actor_type"] == "enterprise", record
    assert record["actor_id"] == _ENTERPRISE_ID, record
    assert record["tenant_id"] == _TENANT_ID, record
    assert int(record["detail"]["status"]) == 404, record


def test_enterprise_failure_audit_on_forged_identity(
        monkeypatch: pytest.MonkeyPatch, _audit_recorder: list[dict[str, Any]]) -> None:
    """伪造身份被拒同样留痕，actor_id 仍取 JWT 的 enterprise_id（不因 422 变成 0）。"""
    _no_db(monkeypatch)
    resp = _client(ctx=None).get(
        "/enterprise/jobs", params={"tenant_id": 999},
        headers={"Authorization": f"Bearer {_enterprise_token()}"})
    assert resp.status_code in (401, 422), resp.text
    assert _audit_recorder, "被拒请求必须落审计"
    record = _audit_recorder[-1]
    assert record["actor_type"] == "enterprise", record
    assert record["actor_id"] == _ENTERPRISE_ID, record
    assert record["tenant_id"] == _TENANT_ID, record


# ----------------------------------------------------------------
# 四、HTTPException 的 headers 必须原样透出（401 的 WWW-Authenticate 等协议头）
# ----------------------------------------------------------------
def test_unauthenticated_401_keeps_www_authenticate_header() -> None:
    """无 token：401 且保留 WWW-Authenticate: Bearer（客户端据此刷新令牌）。"""
    resp = _client(ctx=None).get("/enterprise/jobs")
    assert resp.status_code == 401, resp.text
    assert resp.headers.get("WWW-Authenticate") == "Bearer", dict(resp.headers)


def test_custom_http_exception_headers_survive_handler() -> None:
    """任意带 headers 的 HTTPException 都不得被统一异常处理器吞掉。"""

    def _raise() -> ToolContext:
        raise HTTPException(status_code=429, detail="请求过于频繁",
                            headers={"Retry-After": "5", "X-Gate": "kept"})

    app = app_main.create_app()
    app.dependency_overrides[get_current_ctx] = _raise
    resp = TestClient(app).get("/enterprise/jobs")
    assert resp.status_code == 429, resp.text
    assert resp.headers.get("Retry-After") == "5", dict(resp.headers)
    assert resp.headers.get("X-Gate") == "kept", dict(resp.headers)


# ----------------------------------------------------------------
# 五、候选人画像缺失不得返回 0 分（门禁 §2：无数据 ≠ 零匹配）
# ----------------------------------------------------------------
def _grant(no: str, key: str) -> dict[str, Any]:
    return {"grant_id": 11, "candidate_key": key, "grant_level": "contact",
            "school_tenant_id": _TENANT_ID, "student_no": no,
            "full_name": "学生" + no, "college": "信息学院",
            "major": "软件工程", "grade": "大三"}


def _empty_profile(no: str) -> dict[str, Any]:
    return {"student_no": no, "term": _TERM, "major": "", "gpa": None,
            "skills": [], "directions": [], "abilities": None}


def _patch_search(monkeypatch: pytest.MonkeyPatch, grants: list[dict[str, Any]],
                  profiles: dict[tuple[int, str], dict[str, Any]]) -> None:
    monkeypatch.setattr(cs, "authorized_pool", lambda _tenant: list(grants))
    monkeypatch.setattr(cs, "load_profiles", lambda _pool, _term: dict(profiles))
    monkeypatch.setattr(enterprise, "_latest_term", lambda _ids: _TERM)
    monkeypatch.setattr(enterprise, "_conn",
                        lambda: pytest.fail("检索路径不应直连数据库"))


def test_search_skips_candidate_without_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """授权有效但画像缺失：跳过、note 说明，绝不返回 0 分或 academic_score=null 的条目。"""
    _patch_search(monkeypatch,
                  [_grant("S001", "K1"), _grant("S002", "K2")],
                  {(_TENANT_ID, "S001"): {
                      "student_no": "S001", "major": "软件工程", "gpa": 90.0,
                      "skills": ["Java程序设计"], "directions": [], "abilities": None}})
    resp = _client().post("/enterprise/candidates/search",
                          json={"jd_text": _PERCENT_JD, "top_n": 10})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [i["candidate_key"] for i in body["items"]] == ["K1"]
    assert body["candidate_cnt"] == 1
    assert "画像" in body["note"], body["note"]
    for item in body["items"]:
        assert item["academic_score"] is not None, item
        assert item["final_score"] > 0, item


def test_search_all_profiles_missing_returns_empty_not_zero(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """整池画像缺失：items=[]、candidate_cnt=0、非空 note（查无如实报）。"""
    _patch_search(monkeypatch, [_grant("S001", "K1")], {})
    resp = _client().post("/enterprise/candidates/search",
                          json={"jd_text": _PERCENT_JD, "top_n": 10})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["items"] == []
    assert body["candidate_cnt"] == 0
    assert body["note"], body


def test_candidate_detail_without_profile_is_404_not_zero_score(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """详情画像缺失：404「画像暂不可用」，响应里不得出现任何分数。"""
    grant = _grant("S001", "K1")
    job = {"job_id": 5, "title": "后端开发工程师", "status": "open",
           "parsed_jd": cs.parse_jd(_PERCENT_JD), "created_at": None}
    conn = _QueueConnection([[grant], [job]])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    monkeypatch.setattr(enterprise, "_latest_term", lambda _ids: _TERM)
    monkeypatch.setattr(recommend, "load_student",
                        lambda _t, no, _term: _empty_profile(no))
    resp = _client().get("/enterprise/candidates/K1", params={"job_id": 5})
    assert resp.status_code == 404, resp.text
    body = resp.json()
    assert "画像" in str(body.get("detail", "")), body
    assert "candidate" not in body and "final_score" not in json.dumps(body, ensure_ascii=False)


# ----------------------------------------------------------------
# 六、list_jobs 的解析字段形状与 parse/create 一致（契约 §5.2/§5.4）
# ----------------------------------------------------------------
def _job_row(parsed: Any) -> dict[str, Any]:
    return {"job_id": 5, "title": "后端开发工程师", "status": "open",
            "parsed_jd": parsed, "created_at": None}


@pytest.mark.parametrize("stored_as", ["json_text", "mapping"])
def test_list_jobs_parsed_jd_shape_matches_parse_endpoint(
        monkeypatch: pytest.MonkeyPatch, stored_as: str) -> None:
    """列表项 parsed_jd 与 /jobs/parse 同形状同取值；引擎版本与 warnings 平级不嵌套。"""
    spec = cs.parse_jd(_PERCENT_JD)
    stored: Any = json.dumps(spec, ensure_ascii=False) if stored_as == "json_text" else spec
    conn = _QueueConnection([[{"total": 1}], [_job_row(stored)]])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)

    client = _client()
    listed = client.get("/enterprise/jobs")
    parsed = client.post("/enterprise/jobs/parse", json={"jd_text": _PERCENT_JD})
    assert listed.status_code == 200, listed.text
    assert parsed.status_code == 200, parsed.text

    item = listed.json()["items"][0]
    parse_body = parsed.json()
    assert set(item["parsed_jd"]) == set(parse_body["parsed_jd"]), item["parsed_jd"]
    assert item["parsed_jd"] == parse_body["parsed_jd"], item["parsed_jd"]
    # engine_version / warnings 不得塞进 parsed_jd（契约 §5.2 平级在外）
    assert "engine_version" not in item["parsed_jd"]
    assert "warnings" not in item["parsed_jd"]
    assert item["engine_version"] == parse_body["engine_version"]
    assert item["warnings"] == parse_body["warnings"]


def test_list_jobs_is_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    """同一份数据两次列表响应完全一致（铁律 1，无随机、无时间抖动）。"""
    spec = cs.parse_jd(_PERCENT_JD)
    rows = [_job_row(json.dumps(spec, ensure_ascii=False))]
    monkeypatch.setattr(enterprise, "_conn",
                        lambda: _QueueConnection([[{"total": 1}], rows]))
    client = _client()
    first = client.get("/enterprise/jobs").json()
    second = client.get("/enterprise/jobs").json()
    assert first == second
