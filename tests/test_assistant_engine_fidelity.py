# tests/test_assistant_engine_fidelity.py
# 职责：把「助手说的是页面那份计算」钉成契约，覆盖 agent-entry-v3 新增的三个能力。
#   契约 A（同源·护照）：agents.tools.my_passport 的载荷必须与
#          app/routers/interview_lab.py 的能力护照接口逐字段一致——
#          场次数 / trend / growth / radar / next_action / badges 一项都不许差。
#          助手拿引擎结果直接透传，不许自己重算，否则页面上 73.6、助手嘴里 71.2。
#   契约 B（同源·就绪度）：my_readiness 的 readiness / level / counts / gaps
#          必须与面试实验室的岗位就绪度接口一致（同一岗位、同一学生）。
#   契约 C（缺失不冒充）：没有可评估的岗位时返回 available=false + 非空 reason，
#          不许自己编一个岗位出来评估，也不许用 0 分冒充「评估失败」。
#   契约 D（口径防回归）：班级概览的「职业意向 / 就业方向」不得把浏览占比
#          （rate）暴露给渲染层——那个数字一旦进答案就会被读成就业率；
#          同时必须带 intent_caveat 明确「自填、不代表就业结果」。
#   契约 E（灰档不排名）：班级风险排序必须排除「数据不足」的学生——
#          没采集到数据不等于风险高，排进干预名单会让教师按错方向做工作。
#
# 全部测试走真库（需要 MySQL，DB_OK 标记）；契约 E 用 monkeypatch 造合成数据。

from __future__ import annotations

import pymysql
import pytest

from agents import tools as agent_tools
from agents.tools import ToolContext
from app.config import get_settings
from app.routers.interview_lab import ReadinessIn
from app.routers.interview_lab import passport as rest_passport
from app.routers.interview_lab import readiness as rest_readiness


def _conn():
    s = get_settings()
    return pymysql.connect(host=s.mysql_host, port=s.mysql_port, user=s.mysql_user,
                           password=s.mysql_password, database=s.mysql_db,
                           charset="utf8mb4", autocommit=True,
                           cursorclass=pymysql.cursors.DictCursor)


def _mysql_ok() -> bool:
    try:
        _conn().close()
        return True
    except Exception:
        return False


DB_OK = pytest.mark.skipif(not _mysql_ok(), reason="需要 MySQL")


def _student_with_sessions() -> ToolContext | None:
    """挑一个有最多「已完成」面试的学生：场次越多，趋势与徽章才越有区分度。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT `学生编号` AS sid, `租户编号` AS tid, COUNT(*) AS n "
                "FROM `面试会话` WHERE `状态`='finished' "
                "GROUP BY `学生编号`,`租户编号` ORDER BY n DESC LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return ToolContext(actor_type="student", tenant_id=int(row["tid"]),
                       student_id=int(row["sid"]))


def _teacher_context() -> ToolContext:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT `编号`,`租户编号` FROM `教师` ORDER BY `编号` LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    return ToolContext(actor_type="teacher", tenant_id=int(row["租户编号"]),
                       teacher_id=int(row["编号"]))


def _one_job_id() -> int:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT `编号` FROM `岗位` ORDER BY `编号` LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    return int(row["编号"])


def _one_class() -> str:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT s.`班级` AS c FROM `学生` s JOIN `成绩` sc ON sc.`学生编号`=s.`编号` "
                "GROUP BY s.`班级` ORDER BY COUNT(*) DESC LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    return str(row["c"])


# ---------------------------------------------------------------- 契约 A
@DB_OK
def test_passport_payload_matches_page():
    """护照载荷与页面接口逐字段一致：场次、趋势、成长、雷达、下一步、徽章。"""
    ctx = _student_with_sessions()
    if ctx is None:
        pytest.skip("库里没有已完成的面试会话")

    page = rest_passport(None, ctx)
    mine = agent_tools.my_passport(ctx)["passport"]

    assert sorted(mine.keys()) == sorted(page.keys())
    assert mine["sessions"] == page["sessions"]
    assert mine["empty"] == page["empty"]

    # trend 逐场比：session_id 与 total 必须一一对上（顺序也一致）
    assert [(t["session_id"], t.get("total")) for t in mine["trend"]] == \
           [(t["session_id"], t.get("total")) for t in page["trend"]]

    assert mine["growth"] == page["growth"]
    assert [(r["key"], r["latest"], r["avg"], r["best"]) for r in mine["radar"]] == \
           [(r["key"], r["latest"], r["avg"], r["best"]) for r in page["radar"]]
    assert mine["next_action"] == page["next_action"]
    assert [(b["title"], b["earned"]) for b in mine["badges"]] == \
           [(b["title"], b["earned"]) for b in page["badges"]]


# ---------------------------------------------------------------- 契约 B
@DB_OK
def test_readiness_payload_matches_page():
    """就绪度载荷与页面接口一致：分数、等级、能力计数、缺口清单。"""
    ctx = _student_with_sessions()
    if ctx is None:
        pytest.skip("库里没有已完成的面试会话")
    job_id = _one_job_id()

    mine = agent_tools.my_readiness(ctx, job_id=str(job_id))
    page = rest_readiness(ReadinessIn(job_id=job_id), ctx)

    assert mine["available"] is True
    body = mine["readiness"]
    for key in ("readiness", "level", "level_label", "counts", "gaps"):
        assert body.get(key) == page.get(key), f"{key} 与页面不一致"


# ---------------------------------------------------------------- 契约 C
@DB_OK
def test_readiness_no_job_degrades_honestly():
    """没有可评估的岗位时如实说没有，不许编一个岗位、也不许给 0 分。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT s.`编号` AS sid, s.`租户编号` AS tid FROM `学生` s "
                "WHERE NOT EXISTS (SELECT 1 FROM `面试会话` q "
                "  WHERE q.`学生编号`=s.`编号` AND q.`状态`='finished') LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        pytest.skip("库里每个学生都有已完成面试，构造不出「无岗位」场景")

    ctx = ToolContext(actor_type="student", tenant_id=int(row["tid"]),
                      student_id=int(row["sid"]))
    out = agent_tools.my_readiness(ctx)
    assert out["available"] is False
    assert isinstance(out.get("reason"), str) and out["reason"]
    assert "readiness" not in out  # 不许用 0 分的空结构冒充


@DB_OK
def test_readiness_unknown_job_degrades_honestly():
    """指定了不存在的岗位：拒绝评估并说明原因，不退化成「随便挑一个岗位」。"""
    ctx = _student_with_sessions()
    if ctx is None:
        pytest.skip("库里没有已完成的面试会话")
    out = agent_tools.my_readiness(ctx, job_id="999999999")
    assert out["available"] is False
    assert "999999999" in str(out.get("reason") or "")


# ---------------------------------------------------------------- 契约 D
@DB_OK
def test_employment_intent_exposes_no_rate():
    """浏览方向只给方向与次数，不给占比——占比会被渲染成就业率。"""
    ctx = _teacher_context()
    out = agent_tools._employment_intent(ctx, _one_class(), "2025-2026-2")
    for row in out.get("top_directions") or []:
        assert "rate" not in row, "top_directions 不得返回 rate（会被读成就业率）"
        assert set(row) == {"direction", "views"}


@DB_OK
def test_class_overview_carries_intent_caveat():
    """班级概览必须带口径说明，且明写「自填」与「不代表就业结果」。"""
    ctx = _teacher_context()
    out = agent_tools.class_overview(ctx, _one_class(), "2025-2026-2")
    caveat = str(out.get("intent_caveat") or "")
    assert caveat
    assert "自填" in caveat
    assert "就业结果" in caveat


# ---------------------------------------------------------------- 契约 E
@DB_OK
def test_risk_rank_excludes_insufficient(monkeypatch):
    """数据不足（灰档）的学生不参与排名，但人数要如实报出来。"""
    ctx = _teacher_context()
    class_name = _one_class()
    fake = [
        # risk_score 同为 30：若只按分数排，灰档会靠学号序挤掉真正的风险学生
        {"student_no": "T0001", "name": "数据不足甲", "risk_score": 30.0,
         "level": "unknown", "reasons": [], "coverage": 1, "metrics": {}},
        {"student_no": "T0002", "name": "正常乙", "risk_score": 30.0, "level": "yellow",
         "reasons": ["本学期出勤率降至 62%"], "coverage": 3,
         "metrics": {"attendance_rate": 0.62}},
        {"student_no": "T0003", "name": "正常丙", "risk_score": 70.0, "level": "red",
         "reasons": ["本学期挂科 3 门"], "coverage": 3, "metrics": {"fail_count": 3}},
    ]
    monkeypatch.setattr(agent_tools.warning, "compute_class", lambda *a, **k: fake)

    out = agent_tools.class_risk_rank(ctx, class_name, "2025-2026-2", limit=5)
    names = [it["name"] for it in out["items"]]
    assert "数据不足甲" not in names
    assert out["evaluated"] == 3
    assert out["ranked"] == 2
    assert out["insufficient_count"] == 1
    assert names == ["正常丙", "正常乙"]  # 按风险分降序
    # reasons 必须是引擎原文，不被改写
    assert out["items"][0]["reasons"] == ["本学期挂科 3 门"]
    assert "不是处分或毕业结论" in out["caveat"]


@DB_OK
def test_risk_rank_all_insufficient_returns_empty(monkeypatch):
    """整班都数据不足：返回空名单 + 如实计数，不许拿灰档凑数。"""
    ctx = _teacher_context()
    class_name = _one_class()
    fake = [{"student_no": f"T{i:04d}", "name": f"灰档{i}", "risk_score": 20.0 + i,
             "level": "unknown", "reasons": [], "coverage": 1, "metrics": {}}
            for i in range(4)]
    monkeypatch.setattr(agent_tools.warning, "compute_class", lambda *a, **k: fake)

    out = agent_tools.class_risk_rank(ctx, class_name, "2025-2026-2")
    assert out["items"] == []
    assert out["evaluated"] == 4
    assert out["ranked"] == 0
    assert out["insufficient_count"] == 4
