# tests/test_candidate_search.py
# 职责：企业端「按岗找人」——JD 规则解析、候选人三段式排名、tenant 隔离与越权拦截。
# 说明：引擎单测不依赖 MySQL；API 测试在 MySQL 可用时跑，不依赖外部 LLM。

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agents.tools import ToolContext
from app.auth import get_current_ctx
from app.main import create_app
from app.routers import enterprise
from engine import candidate_search as cs
from engine import recommend

pytest.importorskip("fastapi")


# ---------------- 引擎单测（纯函数，无需数据库） ----------------
def test_parse_jd_extracts_skills_and_direction():
    jd = "招聘后端开发工程师：熟悉 Java、Golang，参与服务端研发，要求绩点 3.2 以上，本科。"
    spec = cs.parse_jd(jd)
    assert "后端" in spec["direction"]
    assert "java" in [k.lower() for k in spec["skill_tags"]]
    assert spec["min_gpa"] == 3.2
    assert spec["education"] == "本科"


def test_parse_jd_missing_fields_are_none_not_fabricated():
    spec = cs.parse_jd("岗位描述很短")
    assert spec["min_gpa"] is None
    assert spec["min_academic_score"] is None
    assert spec["education"] == ""
    assert isinstance(spec["skill_tags"], list)
    assert spec["warnings"] == []


def test_parse_jd_percent_score_enters_academic_gate():
    """「平均分 85」→ 百分制 min_academic_score，与绩点口径互不换算（契约 §6）。"""
    spec = cs.parse_jd("数据分析师，要求平均分 85，本科")
    assert spec["min_academic_score"] == 85.0
    assert spec["min_gpa"] is None
    assert spec["warnings"] == []


def test_parse_jd_gpa_is_display_only_with_warning():
    """「绩点 3.2」→ min_gpa 仅展示 + warnings 说明不参与评分（契约 §6）。"""
    spec = cs.parse_jd("后端开发，绩点 3.2")
    assert spec["min_gpa"] == 3.2
    assert spec["min_academic_score"] is None
    assert spec["warnings"], spec
    assert "绩点" in spec["warnings"][0]


def test_parse_jd_percent_score_feeds_gpa_gate_in_rank():
    """百分制门槛要真正参与评分：85 分门槛下，80 分学生 gpa_gate 分值低于 90 分学生。"""
    students = [_学生("S1", 80.0, ["Python"], key="K1"),
                _学生("S2", 90.0, ["Python"], key="K2")]
    jd = cs.parse_jd("数据分析，要求 Python，平均分 85")
    ranked = cs.rank_candidates(jd, students, top_n=10)
    by_key = {i["candidate_key"]: i for i in ranked["items"]}
    assert by_key["K2"]["dims"]["gpa_gate"] > by_key["K1"]["dims"]["gpa_gate"]


def _学生(no, gpa, courses, directions=None, key="", grant_level="profile"):
    """构造「授权行 + 画像」合并后的候选人字典（与路由层组装形状一致）。"""
    return {
        "student_no": no, "name": f"学生{no}", "full_name": f"学生{no}",
        "candidate_key": key, "grant_level": grant_level,
        "college": "信息学院", "major": "数据科学与大数据技术", "grade": "大三",
        "gpa": gpa, "skills": courses, "directions": directions or [], "abilities": None,
    }


def test_rank_candidates_score_comes_from_engine():
    """三段式里的数值必须与直接调 score_job 一致——证明引擎是唯一真相源。"""
    students = [
        _学生("S1", 3.6, ["Java程序设计", "数据结构"], key="K1"),
        _学生("S2", 2.8, ["大学英语"], key="K2"),
    ]
    jd = cs.parse_jd("后端开发，要求 Java、Go，绩点 3.0")
    ranked = cs.rank_candidates(jd, students, top_n=2)

    assert ranked["candidate_cnt"] == 2
    assert len(ranked["items"]) == 2
    # 排名第一应是分数更高的 S1；CandidateItem 契约键齐备且无 student_no/完整姓名
    assert ranked["items"][0]["candidate_key"] == "K1"
    first = ranked["items"][0]
    for key in ("candidate_key", "display_name", "college", "major", "grade",
                "academic_score", "final_score", "dims", "命中", "缺口", "建议",
                "cold_start", "contact_allowed"):
        assert key in first, key
    assert "student_no" not in first and "name" not in first
    # 绩点门槛仅展示：不影响打分维度
    assert "gpa_gate" in first["dims"]

    # 关键断言：排名结果里的分数 == 直接调 score_job 的分数（未二次编造）
    direct = recommend.score_job(students[0], cs._虚拟岗位(jd))
    assert ranked["items"][0]["final_score"] == direct["final_score"]
    assert ranked["items"][0]["dims"] == direct["dims"]
    assert ranked["items"][0]["命中"] == direct["hit_items"]
    assert ranked["items"][0]["缺口"] == direct["gap_items"]

    # 三段式齐备
    assert "命中" in first and "缺口" in first and "建议" in first


def test_rank_candidates_is_deterministic():
    students = [_学生("S3", 3.4, ["Python"], key="K3"),
                _学生("S4", 3.4, ["Python"], key="K4")]
    jd = cs.parse_jd("数据分析，要求 Python")
    a = cs.rank_candidates(jd, students, top_n=2)
    b = cs.rank_candidates(jd, students, top_n=2)
    assert [x["candidate_key"] for x in a["items"]] == \
        [x["candidate_key"] for x in b["items"]]


def test_rank_candidates_empty_pool_has_note():
    ranked = cs.rank_candidates(cs.parse_jd("Java 后端开发"), [], top_n=10)
    assert ranked["items"] == []
    assert ranked["candidate_cnt"] == 0
    assert ranked["note"] == "该企业暂无有效授权候选人"


def test_rank_candidates_contact_flag_follows_grant_level():
    """contact_allowed 只由授权级别决定（契约 §5.5）。"""
    students = [_学生("S1", 3.6, ["Java"], key="K1", grant_level="profile"),
                _学生("S2", 3.6, ["Java"], key="K2", grant_level="contact")]
    ranked = cs.rank_candidates(cs.parse_jd("Java 后端开发"), students, top_n=10)
    by_key = {i["candidate_key"]: i for i in ranked["items"]}
    assert by_key["K1"]["contact_allowed"] is False
    assert by_key["K2"]["contact_allowed"] is True


def test_rank_candidates_non_empty_pool_has_note():
    ranked = cs.rank_candidates(
        cs.parse_jd("Java 后端开发"),
        [_学生("S1", 3.6, ["Java程序设计"])],
        top_n=10,
    )
    assert ranked["items"]
    assert ranked["note"] == "候选人排名已生成"


class _FakeCursor:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.sql = ""
        self.params: tuple = ()

    def execute(self, sql: str, params: tuple) -> None:
        self.sql = sql
        self.params = tuple(params)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeConnection:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.cursor_object = _FakeCursor(rows)
        self.closed = False

    def cursor(self):
        return self.cursor_object

    def close(self):
        self.closed = True


def test_latest_term_filters_by_tenant(monkeypatch):
    conn = _FakeConnection([{"term": "2025-2026-1"}])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)

    assert enterprise._latest_term(9) == "2025-2026-1"
    assert "`租户编号` = %s" in conn.cursor_object.sql
    assert conn.cursor_object.params == (9,)
    assert conn.closed


def test_student_nos_filters_by_tenant(monkeypatch):
    conn = _FakeConnection([{"student_no": "S001"}])
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)

    assert enterprise._student_nos(9, 300) == ["S001"]
    assert "`租户编号` = %s" in conn.cursor_object.sql
    assert conn.cursor_object.params == (9, 300)
    assert conn.closed


def test_search_candidates_uses_jwt_tenant(monkeypatch):
    teacher_ctx = ToolContext(actor_type="teacher", tenant_id=7, teacher_id=3)
    tenant_calls: list[int] = []

    def fake_latest_term(tenant_id: int) -> str:
        tenant_calls.append(tenant_id)
        return "2025-2026-1"

    def fake_student_nos(tenant_id: int, limit: int) -> list[str]:
        tenant_calls.append(tenant_id)
        return ["S001"]

    def fake_load_student(tenant_id: int, student_no: str, term: str) -> dict:
        tenant_calls.append(tenant_id)
        profile = _学生(student_no, 3.6, ["Java程序设计"])
        profile["name"] = f"学生{student_no}"
        return profile

    monkeypatch.setattr(enterprise, "_latest_term", fake_latest_term)
    monkeypatch.setattr(enterprise, "_student_nos", fake_student_nos)
    monkeypatch.setattr(recommend, "load_student", fake_load_student)

    app = create_app()
    app.dependency_overrides[get_current_ctx] = lambda: teacher_ctx
    client = TestClient(app)
    response = client.post(
        "/enterprise/candidates/search",
        json={"jd_text": "Java 后端开发工程师，要求本科，绩点 3.0", "top_n": 10},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert tenant_calls == [7, 7, 7]
    assert body["tenant_id"] == 7
    assert body["term"] == "2025-2026-1"
    assert body["candidate_pool"] == 1, body
    first = body["items"][0]
    assert first["display_name"].startswith("学") and first["display_name"].endswith("*"), first
    assert "student_no" not in first and "name" not in first
    assert all(key in first for key in ("命中", "缺口", "建议"))
    assert tenant_calls == [7, 7, 7]


def test_student_cannot_search_candidates_without_mysql(monkeypatch):
    student_ctx = ToolContext(actor_type="student", tenant_id=7, student_id=11)
    app = create_app()
    app.dependency_overrides[get_current_ctx] = lambda: student_ctx
    client = TestClient(app)

    response = client.post(
        "/enterprise/candidates/search",
        json={"jd_text": "Java 后端开发工程师"},
    )
    assert response.status_code == 403


def test_search_candidates_requires_auth_without_mysql():
    client = TestClient(create_app())
    response = client.post(
        "/enterprise/candidates/search",
        json={"jd_text": "Java 后端开发工程师"},
    )
    assert response.status_code == 401


# ---------------- API 测试（需 MySQL） ----------------
def _mysql_ok() -> bool:
    try:
        import pymysql

        from app.config import get_settings

        s = get_settings()
        conn = pymysql.connect(host=s.mysql_host, port=s.mysql_port, user=s.mysql_user,
                               password=s.mysql_password, database=s.mysql_db, charset="utf8mb4")
        conn.close()
        return True
    except Exception:
        return False


requires_mysql = pytest.mark.skipif(not _mysql_ok(), reason="MySQL 不可用")


@pytest.fixture(scope="module")
def client() -> TestClient:
    from app.main import create_app

    return TestClient(create_app())


def _token(client: TestClient, role: str, account: str, password: str) -> str:
    resp = client.post("/auth/login", json={"role": role, "account": account, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@requires_mysql
def test_search_candidates_requires_auth(client):
    resp = client.post("/enterprise/candidates/search", json={"jd_text": "Java 后端开发工程师"})
    assert resp.status_code == 401


@requires_mysql
def test_student_cannot_search_candidates(client):
    token = _token(client, "student", "AI20230001", "123456h")
    resp = client.post("/enterprise/candidates/search",
                       json={"jd_text": "Java 后端开发工程师"},
                       headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403
