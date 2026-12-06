# tests/test_applications_api.py
# 职责：真实投递与录用接口契约——建表幂等、增删改查、越权/不存在、白名单回落、漏斗计数、班级接口角色。
# 方法：TestClient + 覆盖 get_current_ctx 注入身份；数据层用真实 MySQL（只清理测试学生的记录）。
# 铁律：身份只从 ctx 取；数值只做条目计数，不计算任何比率。

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pytest  # noqa: E402

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from agents.tools import ToolContext  # noqa: E402
from app.auth import get_current_ctx  # noqa: E402
from app.main import create_app  # noqa: E402
from app.routers import applications as applications_router  # noqa: E402
from scripts.add_apply_record_table import main as create_table  # noqa: E402


def _db_rows(sql: str, params: tuple = ()) -> list[dict]:
    conn = applications_router._conn()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def _db_ready() -> bool:
    try:
        _db_rows("SELECT 1 AS ok")
        return True
    except Exception:
        return False


if not _db_ready():
    pytest.skip("MySQL 不可用，跳过投递接口集成测试", allow_module_level=True)

TENANT = 1
_students = _db_rows(
    "SELECT `编号`,`学号`,`班级` FROM `学生` WHERE `租户编号`=%s ORDER BY `编号` LIMIT 2",
    (TENANT,))
if len(_students) < 2:
    pytest.skip("缺少测试学生数据，跳过投递接口集成测试", allow_module_level=True)

STUDENT_A_ID = int(_students[0]["编号"])
STUDENT_A_NO = str(_students[0]["学号"])
CLASS_A = str(_students[0]["班级"])
STUDENT_B_ID = int(_students[1]["编号"])
STUDENT_B_NO = str(_students[1]["学号"])

CTX_A = ToolContext(actor_type="student", tenant_id=TENANT, student_id=STUDENT_A_ID)
CTX_B = ToolContext(actor_type="student", tenant_id=TENANT, student_id=STUDENT_B_ID)
CTX_TEACHER = ToolContext(actor_type="teacher", tenant_id=TENANT, teacher_id=1)
CTX_TEACHER_OTHER = ToolContext(actor_type="teacher", tenant_id=TENANT + 1, teacher_id=1)

TODAY = date.today().strftime("%Y-%m-%d")
ZERO_FUNNEL = {"applied": 0, "written": 0, "interview": 0,
               "offer": 0, "rejected": 0, "silent": 0}


def _client(ctx: ToolContext) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_current_ctx] = lambda: ctx
    return TestClient(app)


def _purge() -> None:
    """只清理两个测试学生的记录，不碰其他学生/租户的数据。"""
    conn = applications_router._conn()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM `投递记录` WHERE `租户ID`=%s AND `学号` IN (%s,%s)",
                        (TENANT, STUDENT_A_NO, STUDENT_B_NO))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def _clean_records():
    create_table()
    _purge()
    yield
    _purge()


def _create(client: TestClient, **overrides) -> int:
    payload = {"company": "启航科技", "title": "数据分析师", "channel": "校招",
               "applied_on": TODAY, "status": "已投递"}
    payload.update(overrides)
    resp = client.post("/applications", json=payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    return int(body["id"])


# ----------------------------------------------------------------
# 1. 建表幂等
# ----------------------------------------------------------------
def test_create_table_is_idempotent(capsys):
    create_table()
    first = capsys.readouterr().out
    assert ("已创建" in first) or ("已存在，跳过" in first)

    create_table()
    second = capsys.readouterr().out
    assert "已存在，跳过" in second, "第二次执行必须跳过，不允许重建/清空"


def test_table_columns_match_contract():
    rows = _db_rows(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s", ("投递记录",))
    cols = {str(r["COLUMN_NAME"]) for r in rows}
    assert {"编号", "租户ID", "学号", "岗位编号", "公司名称", "岗位名称", "渠道",
            "投递日期", "状态", "状态更新日期", "备注", "创建时间", "更新时间"} <= cols


# ----------------------------------------------------------------
# 2. 空数据 = 真实的 0
# ----------------------------------------------------------------
def test_empty_list_returns_true_zero():
    body = _client(CTX_A).get("/applications/mine").json()
    assert body["items"] == []
    assert body["total"] == 0
    assert body["funnel"] == ZERO_FUNNEL
    assert body["updated_at"] is None


# ----------------------------------------------------------------
# 3. 录入 → 列表 → 改状态 → 删除
# ----------------------------------------------------------------
def test_create_list_update_delete_flow():
    client = _client(CTX_A)
    rid = _create(client, note="内推人：王学长", job_id="JOB-001")

    body = client.get("/applications/mine").json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == rid
    assert item["company"] == "启航科技" and item["title"] == "数据分析师"
    assert item["channel"] == "校招"
    assert item["applied_on"] == TODAY
    assert item["status"] == "已投递" and item["status_on"] is None
    assert item["note"] == "内推人：王学长" and item["job_id"] == "JOB-001"
    assert body["updated_at"] is not None

    resp = client.patch(f"/applications/{rid}", json={"status": "已面试"})
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "id": rid, "status": "已面试"}

    item = client.get("/applications/mine").json()["items"][0]
    assert item["status"] == "已面试"
    assert item["status_on"] == TODAY, "状态变更必须同步写状态更新日期=今天"

    assert client.delete(f"/applications/{rid}").json() == {"ok": True}
    after = client.get("/applications/mine").json()
    assert after["total"] == 0 and after["funnel"] == ZERO_FUNNEL


def test_status_on_only_written_when_status_actually_changes():
    client = _client(CTX_A)
    rid = _create(client)
    client.patch(f"/applications/{rid}", json={"status": "已投递"})  # 同值，不算变更
    assert client.get("/applications/mine").json()["items"][0]["status_on"] is None
    client.patch(f"/applications/{rid}", json={"status": "已录用"})
    assert client.get("/applications/mine").json()["items"][0]["status_on"] == TODAY


def test_patch_any_subset_keeps_other_fields():
    client = _client(CTX_A)
    rid = _create(client, note="原备注")
    client.patch(f"/applications/{rid}", json={"company": "新公司"})
    item = client.get("/applications/mine").json()["items"][0]
    assert item["company"] == "新公司"
    assert item["title"] == "数据分析师" and item["note"] == "原备注"


# ----------------------------------------------------------------
# 4. 身份只来自 ctx：body 里塞学号/租户也不认
# ----------------------------------------------------------------
def test_post_ignores_identity_in_body():
    client_a = _client(CTX_A)
    client_a.post("/applications", json={
        "company": "身份测试公司", "title": "岗位", "student_no": STUDENT_B_NO,
        "tenant_id": 999, "学号": STUDENT_B_NO,
    })
    assert client_a.get("/applications/mine").json()["total"] == 1
    assert _client(CTX_B).get("/applications/mine").json()["total"] == 0


# ----------------------------------------------------------------
# 5. 白名单与校验
# ----------------------------------------------------------------
def test_invalid_channel_falls_back_to_other():
    client = _client(CTX_A)
    _create(client, channel="朋友圈")
    assert client.get("/applications/mine").json()["items"][0]["channel"] == "其他"


def test_invalid_status_is_422():
    resp = _client(CTX_A).post("/applications", json={
        "company": "公司", "title": "岗位", "status": "已上岸"})
    assert resp.status_code == 422


def test_blank_company_or_title_is_422():
    client = _client(CTX_A)
    assert client.post("/applications", json={"company": "   ", "title": "岗位"}).status_code == 422
    assert client.post("/applications", json={"company": "公司", "title": "  "}).status_code == 422


def test_invalid_applied_on_is_422():
    resp = _client(CTX_A).post("/applications", json={
        "company": "公司", "title": "岗位", "applied_on": "2025/01/01"})
    assert resp.status_code == 422


def test_applied_on_defaults_to_today():
    client = _client(CTX_A)
    client.post("/applications", json={"company": "公司", "title": "岗位"})
    assert client.get("/applications/mine").json()["items"][0]["applied_on"] == TODAY


# ----------------------------------------------------------------
# 6. 漏斗计数
# ----------------------------------------------------------------
def test_funnel_counts_each_status():
    client = _client(CTX_A)
    for status in ("已投递", "已笔试", "已面试", "已录用", "已拒绝", "无回音"):
        _create(client, status=status)
    body = client.get("/applications/mine").json()
    assert body["total"] == 6
    assert body["funnel"] == {"applied": 1, "written": 1, "interview": 1,
                              "offer": 1, "rejected": 1, "silent": 1}


def test_list_sorted_by_applied_on_desc_then_id_desc():
    client = _client(CTX_A)
    old_id = _create(client, applied_on="2025-01-01")
    new_id = _create(client, applied_on="2025-06-01")
    same_day_id = _create(client, applied_on="2025-06-01")
    ids = [item["id"] for item in client.get("/applications/mine").json()["items"]]
    assert ids == [same_day_id, new_id, old_id]


# ----------------------------------------------------------------
# 7. 越权 403 / 不存在 404
# ----------------------------------------------------------------
def test_patch_and_delete_other_student_is_403():
    other_id = _create(_client(CTX_B))
    client_a = _client(CTX_A)
    assert client_a.patch(f"/applications/{other_id}", json={"status": "已面试"}).status_code == 403
    assert client_a.delete(f"/applications/{other_id}").status_code == 403
    assert _client(CTX_B).get("/applications/mine").json()["total"] == 1


def test_missing_record_is_404():
    client = _client(CTX_A)
    assert client.patch("/applications/999999999", json={"status": "已面试"}).status_code == 404
    assert client.delete("/applications/999999999").status_code == 404


# ----------------------------------------------------------------
# 8. 班级接口：教师可用 / 学生被拒 / 租户隔离
# ----------------------------------------------------------------
def test_class_endpoint_teacher_counts_and_student_forbidden():
    client_a = _client(CTX_A)
    _create(client_a, status="已投递")
    _create(client_a, status="已面试")
    _create(client_a, status="已录用")
    _create(_client(CTX_B), status="已拒绝")

    teacher = _client(CTX_TEACHER)
    resp = teacher.get("/applications/class")
    assert resp.status_code == 200
    body = resp.json()
    assert body["caveat"] == "仅统计学生自行录入的投递记录，不代表学校就业统计"
    assert body["sample_size"] == len(body["rows"]) == 2
    assert body["funnel"] == {"applied": 1, "written": 0, "interview": 1,
                              "offer": 1, "rejected": 1, "silent": 0}
    row_a = next(r for r in body["rows"] if r["student_no"] == STUDENT_A_NO)
    assert row_a["applied"] == 1 and row_a["interview"] == 1 and row_a["offer"] == 1

    # class_id 过滤 + term 只接收不参与过滤（不报错）
    filtered = teacher.get("/applications/class",
                           params={"class_id": CLASS_A, "term": "2025-2026-1"})
    assert filtered.status_code == 200
    assert any(r["student_no"] == STUDENT_A_NO for r in filtered.json()["rows"])

    # 学生访问教师端聚合必须 403
    assert client_a.get("/applications/class").status_code == 403


def test_class_endpoint_is_tenant_scoped():
    _create(_client(CTX_A))
    body = _client(CTX_TEACHER_OTHER).get("/applications/class").json()
    assert body["rows"] == []
    assert body["sample_size"] == 0
    assert body["funnel"] == ZERO_FUNNEL
