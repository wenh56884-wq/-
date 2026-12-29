# tests/test_enterprise_contact_status.py
# 职责：企业端联系授权级别、租户隔离、联系状态回查（§5.8）与前端登录/构建门禁的缺陷证明用例。
# 说明：离线运行（dependency_overrides 注入 JWT 身份 + 队列式假连接），不依赖 MySQL 行内容；
#       断言同时锁定状态码、SQL 谓词/参数、事务行为与响应脱敏，防止只断言现状的假通过。
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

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

_ROOT = Path(__file__).resolve().parent.parent
_ENT = ToolContext(actor_type="enterprise", tenant_id=1000, enterprise_id=3)
_OTHER_TENANT = 2000

_PII_KEYS = {
    "student_no", "student_ref", "name", "full_name", "phone",
    "mobile", "email", "学号", "姓名", "手机", "邮箱", "message", "留言",
}


def _client_with(ctx: ToolContext | None) -> TestClient:
    app = create_app()
    if ctx is not None:
        app.dependency_overrides[get_current_ctx] = lambda: ctx
    return TestClient(app)


class _QueueCursor:
    """按 execute 次序弹出预置答案，并完整记录 SQL 与参数以证明隔离谓词存在。"""

    def __init__(self, answers: list[Any]) -> None:
        self.answers = list(answers)
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self.current: list[Any] = []
        self.lastrowid = 501

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.executed.append((sql, tuple(params)))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        self.current = answer

    def fetchone(self) -> Any:
        return self.current[0] if self.current else None

    def fetchall(self) -> list[Any]:
        return list(self.current)

    def __enter__(self) -> _QueueCursor:
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class _QueueConnection:
    def __init__(self, answers: list[Any]) -> None:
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


def _grant_row(level: str = "contact", grant_id: int = 11,
               school_tenant_id: int = 7, no: str = "AI20230004") -> dict[str, Any]:
    return {
        "grant_id": grant_id, "grant_level": level,
        "school_tenant_id": school_tenant_id,
        "student_no": no, "full_name": "学生" + no,
        "college": "信息学院", "major": "数据科学与大数据技术", "grade": "大三",
    }


def _job_row(status: str = "open") -> dict[str, Any]:
    return {
        "job_id": 5, "title": "数据分析师", "status": status,
        "parsed_jd": cs.parse_jd("数据分析师：熟悉 SQL 与 Python 数据分析，平均分 85"),
        "created_at": None,
    }


def _profile(no: str = "AI20230004") -> dict[str, Any]:
    return {
        "student_no": no, "term": "2025-2026-1",
        "major": "数据科学与大数据技术", "gpa": 92.0,
        "skills": ["SQL", "Python"], "directions": ["数据分析"], "abilities": None,
    }


def _patch_reads(monkeypatch: pytest.MonkeyPatch, conn: _QueueConnection,
                 grant: dict[str, Any] | None = None,
                 profile: dict[str, Any] | None = None) -> None:
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    monkeypatch.setattr(cs, "authorized_pool", lambda tenant_id: [grant or _grant_row()])
    monkeypatch.setattr(recommend, "load_student",
                        lambda tenant_id, student_no, term: profile or _profile(student_no))
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "2025-2026-1")
    monkeypatch.setattr(enterprise, "_audit", lambda *a, **k: None)


def _assert_no_pii(node: Any, forbidden_text: str = "") -> None:
    """递归检查响应树：既不允许 PII/留言键，也不允许原文出现在任意字符串值中。"""
    if isinstance(node, dict):
        for key, value in node.items():
            assert str(key).lower() not in _PII_KEYS, f"响应出现敏感键: {key}"
            _assert_no_pii(value, forbidden_text)
    elif isinstance(node, list):
        for value in node:
            _assert_no_pii(value, forbidden_text)
    elif isinstance(node, str) and forbidden_text:
        assert forbidden_text not in node, "响应泄漏了企业留言原文"


# ----------------------------------------------------------------
# 一、联系授权级别：有效但非 contact 必须拒绝（缺陷证明）
# ----------------------------------------------------------------
@pytest.mark.parametrize("level", ["profile", "unknown"])
def test_contact_rejects_non_contact_grant_with_403(monkeypatch: pytest.MonkeyPatch,
                                                    level: str) -> None:
    """有效授权但级别非 contact → 403，且严禁触达 INSERT。

    若路由只校验「授权有效」而漏掉 grant_level == 'contact'，就会继续查询岗位并
    INSERT 联系记录（200/409），本用例同时以状态码与 SQL 清单戳穿该缺陷。
    """
    conn = _QueueConnection([[_grant_row(level=level)]])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/K1/contact",
        json={"job_id": 5, "message": "邀请参加校招面试"},
    )
    assert resp.status_code == 403, resp.text
    assert "未授权联系" in resp.json()["detail"]
    assert level in resp.json()["detail"]
    sqls = [sql for sql, _ in conn.cursor_object.executed]
    assert len(sqls) == 1 and "INSERT" not in sqls[0].upper()
    assert not conn.committed and not conn.rolled_back


def test_contact_contact_level_grant_succeeds_with_tenant_params_and_no_pii(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """contact 级授权 → 200 requested；SQL 参数全部来自 JWT 与授权行，响应零 PII。"""
    conn = _QueueConnection([[_grant_row(level="contact")], [_job_row()],
                             [], [{"created_at": "2026-12-29 10:00:00"}]])
    _patch_reads(monkeypatch, conn)
    message = "邀请参加数据分析师岗位面试"
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/K1/contact",
        json={"job_id": 5, "message": message},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "requested"
    assert body["request_id"] == 501
    assert body["note"] == "联系请求已创建，待学校或学生处理"
    assert body["created_at"]
    _assert_no_pii(body, message)
    assert "AI20230004" not in resp.text and "学生AI20230004" not in resp.text
    assert conn.committed and conn.closed
    executed = conn.cursor_object.executed
    assert len(executed) == 4
    assert "`企业租户编号` = %s" in executed[0][0] and executed[0][1] == ("K1", _ENT.tenant_id)
    assert "`租户编号` = %s" in executed[1][0] and executed[1][1] == (5, _ENT.tenant_id)
    insert_sql, insert_params = executed[2]
    assert "INSERT INTO `候选人联系记录`" in insert_sql
    assert insert_params == (_ENT.tenant_id, 7, 5, 11, message)


@pytest.mark.parametrize("key", ["K1", _grant_row()["student_no"], "others-key"])
def test_contact_invalid_or_cross_tenant_grant_is_404(monkeypatch: pytest.MonkeyPatch,
                                                      key: str) -> None:
    """候选人键不存在/授权失效/属于他企业 → 404，数据层 SQL 必须带租户与有效期谓词。"""
    conn = _QueueConnection([[]])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).post(
        f"/enterprise/candidates/{key}/contact",
        json={"job_id": 5, "message": "您好"},
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "候选人不存在或授权已失效"
    sql, params = conn.cursor_object.executed[0]
    assert "`企业租户编号` = %s" in sql and "`状态` = 'active'" in sql
    assert "g.`到期时间` IS NULL OR g.`到期时间` > NOW()" in sql
    assert "JOIN `学生` s ON s.`编号` = g.`学生编号`" in sql
    assert params == (key, _ENT.tenant_id)
    assert not conn.committed


def test_contact_job_from_other_tenant_is_404(monkeypatch: pytest.MonkeyPatch) -> None:
    """岗位不属于本企业租户 → 404，不创建联系请求，岗位 SQL 带 JWT 租户条件。"""
    conn = _QueueConnection([[_grant_row()], []])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/K1/contact",
        json={"job_id": 999, "message": "您好"},
    )
    assert resp.status_code == 404, resp.text
    assert "不属于当前企业" in resp.json()["detail"]
    sql, params = conn.cursor_object.executed[1]
    assert "FROM `企业岗位` WHERE `编号` = %s AND `租户编号` = %s" in sql
    assert params == (999, _ENT.tenant_id)
    assert not conn.committed


def test_contact_duplicate_is_409_and_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """唯一键 1062 冲突 → 409，事务回滚；其他完整性错误不得伪装成 409。"""
    dup = pymysql.err.IntegrityError(1062, "Duplicate entry '5-11'")
    conn = _QueueConnection([[_grant_row()], [_job_row()], dup])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/K1/contact",
        json={"job_id": 5, "message": "您好"},
    )
    assert resp.status_code == 409, resp.text
    assert "已对该岗位发起过联系请求" in resp.json()["detail"]
    assert conn.rolled_back and not conn.committed

    other_err = pymysql.err.IntegrityError(1452, "Cannot add or update a child row")
    conn2 = _QueueConnection([[_grant_row()], [_job_row()], other_err])
    _patch_reads(monkeypatch, conn2)
    with pytest.raises(pymysql.err.IntegrityError):
        _client_with(_ENT).post(
            "/enterprise/candidates/K1/contact",
            json={"job_id": 5, "message": "您好"},
        )
    assert conn2.rolled_back


# ----------------------------------------------------------------
# 二、§5.8 联系状态回查：401/403/404/脱敏/最新状态/租户隔离
# ----------------------------------------------------------------
_NEW_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/enterprise/candidates/K1/contact", None),
    ("GET", "/enterprise/candidates/K1/contact-status", None),
    ("GET", "/enterprise/contacts/501", None),
    ("GET", "/enterprise/contacts", None),
]


@pytest.mark.parametrize("method,path,body", _NEW_ENDPOINTS)
def test_contact_status_endpoints_require_auth(method: str, path: str,
                                               body: dict[str, Any] | None) -> None:
    resp = _client_with(None).request(method, path, json=body)
    assert resp.status_code == 401, resp.text


@pytest.mark.parametrize("method,path,body", _NEW_ENDPOINTS)
@pytest.mark.parametrize("role,extra", [("student", {"student_id": 11}),
                                        ("teacher", {"teacher_id": 3})])
def test_contact_status_endpoints_reject_other_roles(
        method: str, path: str, body: dict[str, Any] | None,
        role: str, extra: dict[str, Any]) -> None:
    ctx = ToolContext(actor_type=role, tenant_id=_ENT.tenant_id, **extra)
    resp = _client_with(ctx).request(method, path, json=body)
    assert resp.status_code == 403, resp.text


def test_contact_status_none_when_no_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """无联系记录时如实报 status=none，不编造 request_id/时间。"""
    conn = _QueueConnection([[_grant_row()], []])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).get("/enterprise/candidates/K1/contact-status")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "none" and body["has_contact"] is False
    assert body["request_id"] is None and body["contact"] is None
    assert body["items"] == [] and body["note"] == "暂无联系请求"
    assert body["candidate_key"] == "K1"
    sql, params = conn.cursor_object.executed[1]
    assert "`企业租户编号` = %s AND `候选人授权编号` = %s" in sql
    assert params == (_ENT.tenant_id, 11)


@pytest.mark.parametrize("latest_status,note", [
    ("requested", "联系请求已创建，待学校或学生处理"),
    ("accepted", "联系请求已通过"),
    ("rejected", "联系请求已拒绝"),
    ("cancelled", "联系请求已取消"),
])
def test_contact_status_returns_latest_only_status_fields(
        monkeypatch: pytest.MonkeyPatch, latest_status: str, note: str) -> None:
    """回查只返回状态/时间/资源 ID，最新状态取第一条；留言与 PII 一律不出现。"""
    rows = [
        {"request_id": 501, "job_id": 5, "status": latest_status,
         "created_at": "2026-12-29 10:00:00", "handled_at": "2026-12-29 11:00:00"},
        {"request_id": 499, "job_id": 4, "status": "requested",
         "created_at": "2026-12-28 10:00:00", "handled_at": None},
    ]
    conn = _QueueConnection([[_grant_row()], rows])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).get("/enterprise/candidates/K1/contact")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == latest_status and body["note"] == note
    assert body["has_contact"] is True and body["request_id"] == 501
    assert body["contact"] == rows[0]
    assert [i["request_id"] for i in body["items"]] == [501, 499]
    for item in body["items"]:
        assert set(item) == {"request_id", "job_id", "status", "created_at", "handled_at"}
    _assert_no_pii(body)
    sql, params = conn.cursor_object.executed[1]
    assert "`企业租户编号` = %s" in sql and params == (_ENT.tenant_id, 11)


def test_contact_status_with_job_id_verifies_job_tenant(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """指定 job_id 时必须先通过本企业岗位校验，跨租户岗位一律 404。"""
    conn = _QueueConnection([[_grant_row()], []])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).get(
        "/enterprise/candidates/K1/contact-status", params={"job_id": 999})
    assert resp.status_code == 404, resp.text
    assert len(conn.cursor_object.executed) == 2
    assert conn.cursor_object.executed[1][1] == (999, _ENT.tenant_id)

    conn2 = _QueueConnection([[_grant_row()], [_job_row()], []])
    _patch_reads(monkeypatch, conn2)
    ok = _client_with(_ENT).get(
        "/enterprise/candidates/K1/contact-status", params={"job_id": 5})
    assert ok.status_code == 200, ok.text
    assert ok.json()["job_id"] == 5
    assert "AND `企业岗位编号` = %s" in conn2.cursor_object.executed[2][0]
    assert conn2.cursor_object.executed[2][1] == (_ENT.tenant_id, 11, 5)


@pytest.mark.parametrize("path,answers,expect_status", [
    ("/enterprise/contacts/501", [[{
        "request_id": 501, "job_id": 5, "status": "accepted",
        "created_at": "2026-12-29 10:00:00", "handled_at": "2026-12-29 11:00:00",
        "candidate_key": "K1"}]], 200),
    ("/enterprise/contacts/501", [[]], 404),
])
def test_contact_request_status_by_id_is_tenant_scoped(
        monkeypatch: pytest.MonkeyPatch, path: str,
        answers: list[Any], expect_status: int) -> None:
    """按 request_id 回查：限定本企业租户；命中也只给状态字段，跨租户统一 404。"""
    conn = _QueueConnection(answers)
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).get(path)
    assert resp.status_code == expect_status, resp.text
    sql, params = conn.cursor_object.executed[0]
    assert "WHERE c.`编号` = %s AND c.`企业租户编号` = %s" in sql
    assert params == (501, _ENT.tenant_id)
    if expect_status == 200:
        body = resp.json()
        assert body["status"] == "accepted" and body["candidate_key"] == "K1"
        assert body["note"] == "联系请求已通过"
        _assert_no_pii(body)
    else:
        assert resp.json()["detail"] == "联系请求不存在或无权查看"


def test_contact_records_list_filters_by_tenant_and_status(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """联系列表：租户条件 + 可选过滤真正进入 SQL，响应不含留言与 PII。"""
    conn = _QueueConnection([[{
        "request_id": 501, "job_id": 5, "status": "requested",
        "created_at": "2026-12-29 10:00:00", "handled_at": None,
        "candidate_key": "K1"}]])
    _patch_reads(monkeypatch, conn)
    resp = _client_with(_ENT).get(
        "/enterprise/contacts", params={"job_id": 5, "candidate_key": "K1",
                                       "status": "requested"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1 and len(body["items"]) == 1
    assert body["items"][0]["status"] == "requested"
    _assert_no_pii(body)
    sql, params = conn.cursor_object.executed[0]
    assert "c.`企业租户编号` = %s" in sql
    assert "AND c.`企业岗位编号` = %s" in sql
    assert "AND g.`候选人键` = %s" in sql
    assert "AND c.`状态` = %s" in sql
    assert params == (_ENT.tenant_id, 5, "K1", "requested", 50)


def test_contact_status_from_other_enterprise_tenant_is_404(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """企业 B 用相同候选人键回查：数据层按 B 的 JWT 租户查不到授权，404。"""
    conn = _QueueConnection([[]])
    _patch_reads(monkeypatch, conn)
    other = ToolContext(actor_type="enterprise", tenant_id=_OTHER_TENANT, enterprise_id=9)
    resp = _client_with(other).get("/enterprise/candidates/K1/contact-status")
    assert resp.status_code == 404, resp.text
    assert conn.cursor_object.executed[0][1] == ("K1", _OTHER_TENANT)


# ----------------------------------------------------------------
# 三、匹配分来自 engine；候选人授权池按 JWT 租户取数
# ----------------------------------------------------------------
def test_detail_scores_match_engine_exactly(monkeypatch: pytest.MonkeyPatch) -> None:
    """详情接口的 final_score/dims/三段式必须与直接调用引擎逐项一致（铁律 1）。"""
    grant = _grant_row()
    profile = _profile()
    conn = _QueueConnection([[grant], [_job_row()]])
    _patch_reads(monkeypatch, conn, grant=grant, profile=profile)
    resp = _client_with(_ENT).get("/enterprise/candidates/K1", params={"job_id": 5})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    direct_jd = cs.parse_jd("数据分析师：熟悉 SQL 与 Python 数据分析，平均分 85")
    direct = cs.rank_candidates(
        direct_jd, [enterprise._merge_candidate(grant, profile)], top_n=1)
    expected = direct["items"][0]
    actual = body["candidate"]
    assert actual["final_score"] == expected["final_score"]
    assert actual["academic_score"] == expected["academic_score"]
    assert actual["dims"] == expected["dims"]
    assert actual["命中"] == expected["命中"]
    assert actual["缺口"] == expected["缺口"]
    assert actual["建议"] == expected["建议"]
    assert body["evidence"]["engine_version"] == direct["engine_version"]
    assert body["evidence"]["score_engine"] == recommend.RECOMMEND_ENGINE_VERSION
    assert body["evidence"]["source_labels"] == ["学生成绩", "课程记录"]
    _assert_no_pii(body)


def test_search_pool_comes_from_jwt_tenant_and_scores_from_engine(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """授权池只按 JWT 企业租户读取；搜索结果分数与直接调引擎一致。"""
    grant = _grant_row()
    profile = _profile()
    calls: list[int] = []
    monkeypatch.setattr(cs, "authorized_pool", lambda tenant_id: (
        calls.append(tenant_id) or [grant]))
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "2025-2026-1")
    monkeypatch.setattr(recommend, "load_student",
                        lambda tenant_id, student_no, term: profile)
    monkeypatch.setattr(enterprise, "_audit", lambda *a, **k: None)
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search",
        json={"jd_text": "数据分析师：熟悉 SQL 与 Python 数据分析，平均分 85", "top_n": 10})
    assert resp.status_code == 200, resp.text
    assert calls == [_ENT.tenant_id]
    direct = cs.rank_candidates(
        cs.parse_jd("数据分析师：熟悉 SQL 与 Python 数据分析，平均分 85"),
        [enterprise._merge_candidate(grant, profile)], top_n=10)
    assert resp.json()["items"] == direct["items"]
    assert resp.json()["candidate_cnt"] == direct["candidate_cnt"]
    assert resp.json()["engine_version"] == cs.CANDIDATE_SEARCH_VERSION
    _assert_no_pii(resp.json())


# ----------------------------------------------------------------
# 四、登录页无共享口令 + 前端构建产物存在
# ----------------------------------------------------------------
def test_login_view_has_no_hardcoded_shared_password() -> None:
    """登录页不得预填/硬编码口令或引用服务端演示口令，输入为空由用户填写。"""
    src = (_ROOT / "web" / "src" / "views" / "Login.vue").read_text(encoding="utf-8")
    assert re.search(r"password:\s*['\"]\s*['\"]", src), "口令初始值应为空串"
    assert "DEMO_PASSWORD" not in src, "前端不得读取共享演示口令配置"
    assert "123456h" not in src, "不得硬编码默认演示口令"
    assert not re.search(r"password\s*[:=]\s*['\"][^'\"]+['\"]", src), \
        "口令不得在登录页被赋任何非空默认值"


def test_frontend_build_contains_enterprise_views() -> None:
    """前端构建产物已落地且包含企业四视图 chunk；缺失即阻断放行。"""
    dist = _ROOT / "web" / "dist"
    index = dist / "index.html"
    assert index.is_file(), "web/dist/index.html 未构建"
    html = index.read_text(encoding="utf-8")
    assert "/assets/" in html and "/favicon.svg" in html
    assets = list((dist / "assets").glob("*.js"))
    assert assets, "web/dist/assets 下无构建 JS"
    enterprise_chunks = [p.name for p in assets if "Enterprise" in p.name]
    assert enterprise_chunks, "构建产物缺少企业端视图 chunk"
    assert any("Candidate" in p.name for p in assets), "构建产物缺少候选人详情视图 chunk"
