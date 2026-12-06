# tests/test_enterprise_contract.py
# 职责：企业端 B2B API 契约门禁——401/403/404/409 错误语义、PII 不出域、确定性、空池如实报。
# 说明：离线测试靠 dependency_overrides 注入 JWT 身份 + monkeypatch 数据层，不依赖 MySQL 行内容；
#       引擎与路由的真实行为已在 test_candidate_search.py 覆盖，这里锁的是契约 §1/§4。

from __future__ import annotations

import pymysql
import pytest
from fastapi.testclient import TestClient

from agents.tools import ToolContext
from app.auth import get_current_ctx
from app.main import create_app
from app.routers import enterprise
from engine import candidate_search as cs
from engine import recommend

pytest.importorskip("fastapi")

_ENT = ToolContext(actor_type="enterprise", tenant_id=7, enterprise_id=3)

# 六端点的无 token 探针（契约 §4：未登录一律 401）
_ENDPOINTS: list[tuple[str, str, dict | None]] = [
    ("POST", "/enterprise/jobs/parse", {"jd_text": "Java 后端开发工程师"}),
    ("POST", "/enterprise/jobs", {"title": "后端开发工程师", "jd_text": "Java 后端开发工程师"}),
    ("GET", "/enterprise/jobs", None),
    ("POST", "/enterprise/candidates/search", {"jd_text": "Java 后端开发工程师"}),
    ("GET", "/enterprise/candidates/K1?job_id=1", None),
    ("POST", "/enterprise/candidates/K1/contact", {"job_id": 1, "message": "您好"}),
]


def _client_with(ctx: ToolContext | None):
    app = create_app()
    if ctx is not None:
        app.dependency_overrides[get_current_ctx] = lambda: ctx
    return TestClient(app)


# ---------------- 一、错误语义 §4：401 / 403 ----------------
@pytest.mark.parametrize("method,path,body", _ENDPOINTS)
def test_enterprise_endpoints_require_auth(method: str, path: str, body: dict | None):
    resp = _client_with(None).request(method, path, json=body)
    assert resp.status_code == 401, resp.text


@pytest.mark.parametrize("method,path,body", _ENDPOINTS)
@pytest.mark.parametrize("role,extra", [("student", {"student_id": 11}),
                                        ("teacher", {"teacher_id": 3})])
def test_enterprise_endpoints_reject_non_enterprise_roles(
        method: str, path: str, body: dict | None,
        role: str, extra: dict):
    """学生/教师访问企业端一律 403（契约 §2：企业端只认 enterprise 角色）。"""
    ctx = ToolContext(actor_type=role, tenant_id=7, **extra)
    resp = _client_with(ctx).request(method, path, json=body)
    assert resp.status_code == 403, resp.text


def test_enterprise_token_missing_enterprise_id_is_403():
    """角色是 enterprise 但 token 无 enterprise_id：无法确定企业身份，403。"""
    ctx = ToolContext(actor_type="enterprise", tenant_id=7, enterprise_id=None)
    resp = _client_with(ctx).post(
        "/enterprise/candidates/search", json={"jd_text": "Java 后端开发工程师"})
    assert resp.status_code == 403
    assert "enterprise_id" in resp.json()["detail"]


# ---------------- 二、伪造身份字段一律 422（铁律 2） ----------------
def test_forged_identity_fields_on_all_write_models():
    """JobParseIn / JobCreateIn / ContactIn 出现 tenant_id/student_no 等 422。"""
    client = _client_with(_ENT)
    cases: list[tuple[str, str, dict]] = [
        ("POST", "/enterprise/jobs/parse",
         {"jd_text": "Java 后端开发工程师", "tenant_id": 9}),
        ("POST", "/enterprise/jobs",
         {"title": "后端开发工程师", "jd_text": "Java 后端开发工程师",
          "enterprise_id": 88}),
        ("POST", "/enterprise/candidates/K1/contact",
         {"job_id": 1, "message": "您好", "student_no": "AI20230001"}),
    ]
    for method, path, payload in cases:
        resp = client.request(method, path, json=payload)
        assert resp.status_code == 422, (path, resp.text)


# ---------------- 三、404：跨租户资源不泄露存在性（契约 §4） ----------------
class _QueueCursor:
    """按 execute 次序弹出预置答案；答案可为行列表或异常实例。"""

    def __init__(self, answers: list):
        self.answers = answers
        self.executed: list[tuple[str, tuple]] = []
        self.current: list = []
        self.lastrowid = 0

    def execute(self, sql: str, params: tuple = ()) -> None:
        self.executed.append((sql, tuple(params)))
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


class _QueueConnection:
    def __init__(self, answers: list):
        self.cursor_object = _QueueCursor(answers)
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return self.cursor_object

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def _job_row(status: str = "open") -> dict:
    return {
        "job_id": 5, "title": "Java 后端开发工程师", "status": status,
        "parsed_jd": cs.parse_jd("Java 后端开发工程师，要求本科"),
        "created_at": None,
    }


def _grant_row() -> dict:
    return {
        "grant_id": 11, "grant_level": "contact", "school_tenant_id": 7,
        "student_no": "S001", "full_name": "学生S001",
        "college": "信息学院", "major": "数据科学与大数据技术", "grade": "大三",
    }


def _patch_pipeline(monkeypatch, profiles: list[dict] | None = None) -> None:
    """屏蔽池/画像/学期/审计四类外呼；profiles 缺省给一个带成绩与技能的画像。"""
    monkeypatch.setattr(cs, "authorized_pool", lambda tenant_id: [_grant_row()])
    monkeypatch.setattr(recommend, "load_student",
                        lambda tenant_id, student_no, term: profiles[0]
                        if profiles else {
                            "student_no": student_no, "term": term,
                            "major": "数据科学与大数据技术", "gpa": 3.6,
                            "skills": ["Java程序设计"], "directions": [],
                            "abilities": None})
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "2025-2026-1")
    monkeypatch.setattr(enterprise, "_audit", lambda *a, **k: None)


def test_search_with_job_from_other_tenant_is_404(monkeypatch):
    """job_id 不属于本企业（跨租户）：404 且文案不泄露他租户存在性。"""
    monkeypatch.setattr(enterprise, "_conn", lambda: _QueueConnection([[]]))
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search", json={"job_id": 999})
    assert resp.status_code == 404, resp.text
    assert "不属于当前企业" in resp.json()["detail"]


def test_candidate_detail_with_invalid_key_is_404(monkeypatch):
    """候选人键无效/授权失效：404「候选人不存在或授权已失效」。"""
    monkeypatch.setattr(enterprise, "_conn", lambda: _QueueConnection([[]]))
    resp = _client_with(_ENT).get(
        "/enterprise/candidates/not-a-real-key", params={"job_id": 5})
    assert resp.status_code == 404, resp.text
    assert "候选人不存在或授权已失效" in resp.json()["detail"]


# ---------------- 四、409：岗位状态与重复联系（契约 §4/§5.7） ----------------
def test_contact_closed_job_is_409(monkeypatch):
    conn = _QueueConnection([[_grant_row()], [_job_row(status="closed")]])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/K1/contact", json={"job_id": 5, "message": "您好"})
    assert resp.status_code == 409, resp.text
    assert "岗位已关闭" in resp.json()["detail"]


def test_contact_duplicate_request_is_409(monkeypatch):
    """唯一键 uk_contact_job_candidate 冲突（errno 1062）→ 409，且事务已回滚。"""
    dup = pymysql.err.IntegrityError(1062, "Duplicate entry '5-11'")
    conn = _QueueConnection([[_grant_row()], [_job_row()], dup])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/K1/contact", json={"job_id": 5, "message": "您好"})
    assert resp.status_code == 409, resp.text
    assert "已对该岗位发起过联系请求" in resp.json()["detail"]
    assert conn.rolled_back and not conn.committed


# ---------------- 五、空池如实报（契约 §1：查无即空，不凑数） ----------------
def test_search_empty_pool_returns_empty_items(monkeypatch):
    monkeypatch.setattr(cs, "authorized_pool", lambda tenant_id: [])
    monkeypatch.setattr(recommend, "load_student",
                        lambda *_a: pytest.fail("空授权池不应读取画像"))
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "")
    monkeypatch.setattr(enterprise, "_audit", lambda *a, **k: None)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search", json={"jd_text": "Java 后端开发工程师"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["items"] == []
    assert body["candidate_cnt"] == 0
    assert body["note"] == "该企业暂无有效授权候选人"


# ---------------- 六、确定性：同输入两次响应完全一致（铁律 1） ----------------
def test_search_is_deterministic(monkeypatch):
    _patch_pipeline(monkeypatch)
    client = _client_with(_ENT)
    payload = {"jd_text": "Java 后端开发工程师，要求本科，平均分 80", "top_n": 10}
    first = client.post("/enterprise/candidates/search", json=payload)
    second = client.post("/enterprise/candidates/search", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


# ---------------- 七、PII 不出域：响应树里永不出现学号/姓名/联系方式 ----------------
_PII_KEYS = {"student_no", "student_ref", "name", "full_name", "phone",
             "mobile", "email", "学号", "姓名", "手机", "邮箱"}


def _assert_no_pii(node) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            assert str(key).lower() not in _PII_KEYS, f"PII 键泄露: {key}"
            _assert_no_pii(value)
    elif isinstance(node, list):
        for value in node:
            _assert_no_pii(value)


def test_search_response_has_no_pii(monkeypatch):
    _patch_pipeline(monkeypatch)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search",
        json={"jd_text": "Java 后端开发工程师", "top_n": 10})
    assert resp.status_code == 200, resp.text
    _assert_no_pii(resp.json())
    item = resp.json()["items"][0]
    assert item["contact_allowed"] is True  # grant_level=contact
    assert item["display_name"].endswith("*")


def test_detail_response_has_no_pii_and_labels_sources(monkeypatch):
    """详情：三段式证据齐备；source_labels 只列真实存在的数据来源（契约 §5.6）。"""
    conn = _QueueConnection([[_grant_row()], [_job_row()]])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    _patch_pipeline(monkeypatch)
    resp = _client_with(_ENT).get(
        "/enterprise/candidates/K1", params={"job_id": 5})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    _assert_no_pii(body)
    assert body["evidence"]["source_labels"] == ["学生成绩", "课程记录"]
    assert body["evidence"]["term"] == "2025-2026-1"
    assert body["candidate"]["candidate_key"] == "K1"  # 不透明令牌原样回显，非 PII
    assert body["candidate"]["final_score"] >= 0
