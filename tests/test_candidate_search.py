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


def test_parse_jd_missing_fields_are_empty_not_fabricated():
    spec = cs.parse_jd("岗位描述很短")
    assert spec["min_gpa"] == 0.0
    assert spec["education"] == ""
    assert isinstance(spec["skill_tags"], list)


def _学生(no, gpa, courses, directions=None):
    return {
        "student_no": no, "name": f"学生{no}", "major": "数据科学与大数据技术",
        "gpa": gpa, "skills": courses, "directions": directions or [], "abilities": None,
    }


def test_rank_candidates_score_comes_from_engine():
    """三段式里的数值必须与直接调 score_job 一致——证明引擎是唯一真相源。"""
    students = [
        _学生("S1", 3.6, ["Java程序设计", "数据结构"]),
        _学生("S2", 2.8, ["大学英语"]),
    ]
    jd = cs.parse_jd("后端开发，要求 Java、Go，绩点 3.0")
    ranked = cs.rank_candidates(jd, students, top_n=2)

    assert ranked["candidate_cnt"] == 2
    assert len(ranked["items"]) == 2
    # 排名第一应是分数更高的 S1
    assert ranked["items"][0]["student_no"] == "S1"

    # 关键断言：排名结果里的分数 == 直接调 score_job 的分数（未二次编造）
    direct = recommend.score_job(students[0], cs._虚拟岗位(jd))
    assert ranked["items"][0]["final_score"] == direct["final_score"]
    assert ranked["items"][0]["dims"] == direct["dims"]

    # 三段式齐备
    first = ranked["items"][0]
    assert "命中" in first and "缺口" in first and "建议" in first
    assert first["命中"] == direct["hit_items"]


def test_rank_candidates_is_deterministic():
    students = [_学生("S3", 3.4, ["Python"]), _学生("S4", 3.4, ["Python"])]
    jd = cs.parse_jd("数据分析，要求 Python")
    a = cs.rank_candidates(jd, students, top_n=2)
    b = cs.rank_candidates(jd, students, top_n=2)
    assert [x["student_no"] for x in a["items"]] == [x["student_no"] for x in b["items"]]


def test_rank_candidates_empty_pool_has_note():
    ranked = cs.rank_candidates(cs.parse_jd("Java 后端开发"), [], top_n=10)
    assert ranked["items"] == []
    assert ranked["note"] == "未找到符合检索条件的候选人"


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
    assert body["items"][0]["name"] == "学生S001"
    assert all(key in body["items"][0] for key in ("命中", "缺口", "建议"))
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
