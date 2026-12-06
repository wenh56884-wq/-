# tests/test_assistant_routing_fidelity.py
# 职责：把「面试失分归因」钉成两条契约——
#   契约 A（可达）：学生问「我上次面试为什么低分」这类失分归因问法，必须路由到
#          my_interview_attribution，不许被 my_grades（词表含「分数」）劫成课程成绩，
#          也不许掉进 my_warning 兜底答成学业预警；工具要在 函数 / auto_plan 工具壳 /
#          EXECUTABLE / 分发 四处接通，载荷必须 engine/attribution.py 原生
#          （助手说的和面试实验室页面说的是同一份计算，助手不许自己重算）。
#   契约 B（回归红线）：为了接归因路由而新增的词，不许吃掉既有路由——
#          成绩 / 绩点 / 学业预测 / 知识库制度问法 / 面试记录清单，一根汗毛都不能动。
#
# 测试 1-6 是纯路由与接线，不碰库；测试 7-8 走真库（需要 MySQL，DB_OK 标记）。

from __future__ import annotations

import pymysql
import pytest

from agents import auto_plan
from agents import graph as agent_graph
from agents import tools as agent_tools
from agents.tools import ToolContext
from app.config import get_settings
from engine import attribution as attribution_engine

ATTRIBUTION = "my_interview_attribution"

# engine/attribution.py 的分型契约（TYPE_LABELS 的键，注释写明「契约固定四值，不得增删」）。
# 注意：引擎实际枚举是 foundation / expression / mixed / unknown——
# 「基础薄弱」在引擎里叫 foundation，「证据不足」叫 unknown，与口头叫法不同。
ATTRIBUTION_TYPES = {"foundation", "expression", "mixed", "unknown"}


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


# 真库测试标记：MySQL 不可用环境自动跳过（与 test_agent_entry 的 DB_OK 同语义）
DB_OK = pytest.mark.skipif(not _mysql_ok(), reason="需要 MySQL")


def _student() -> ToolContext:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT `编号`,`租户编号` FROM `学生` ORDER BY `编号` LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    return ToolContext(actor_type="student", tenant_id=int(row["租户编号"]),
                       student_id=int(row["编号"]))


def _student_with_finished_interview() -> ToolContext | None:
    """库里有没有「已完成且总分非空」面试的学生：有才具备校验归因载荷的数据条件。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT `学生编号` AS sid, `租户编号` AS tid FROM `面试会话` "
                "WHERE `状态` = 'finished' AND `总分` IS NOT NULL "
                "ORDER BY `编号` DESC LIMIT 1")
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return ToolContext(actor_type="student", tenant_id=int(row["tid"]),
                       student_id=int(row["sid"]))


def _plan(ctx: ToolContext, query: str) -> str:
    return agent_graph.plan_node({"ctx": ctx, "query": query, "history": []})["tool_name"]


# ----------------------------------------------------------------
# 契约 A：失分归因问法必须路由到 my_interview_attribution
# ----------------------------------------------------------------
def test_interview_low_score_routes_to_attribution():
    """「面试为什么低分 / 扣分在哪 / 失分原因」必须命中归因，不许掉进预警兜底。"""
    assert _plan(_student(), "我上次面试为什么低分") == ATTRIBUTION
    assert _plan(_student(), "面试扣分在哪") == ATTRIBUTION
    assert _plan(_student(), "面试失分原因是什么") == ATTRIBUTION


def test_interview_score_not_hijacked_by_grades():
    """最致命的劫持：「为什么我的面试分数低」含「分数」，不许被 my_grades 抢走答成课程成绩。"""
    assert _plan(_student(), "为什么我的面试分数低") == ATTRIBUTION


# ----------------------------------------------------------------
# 契约 B：既有路由回归红线——新增归因词不许破坏任何既有问法
# ----------------------------------------------------------------
def test_existing_grades_routes_intact():
    """回归红线：成绩 / 绩点 / 学业预测 / 知识库制度问法的原路由，不许被归因新词吃掉。"""
    assert _plan(_student(), "我的成绩怎么样") == "my_grades"
    assert _plan(_student(), "我的绩点是多少") == "my_grades"
    assert _plan(_student(), "预测一下我下学期的绩点") == "my_forecast"
    assert _plan(_student(), "实习管理办法里实习多少周") == "kb_search"


def test_existing_interview_list_route_intact():
    """「面试记录 / 我面过几场」问的是历史清单，仍归 my_interviews，不被归因抢走。"""
    assert _plan(_student(), "我的面试记录") == "my_interviews"
    assert _plan(_student(), "我面过几场") == "my_interviews"


# ----------------------------------------------------------------
# 契约 A：接线四处同步（函数 / EXECUTABLE / 副作用名单 / 学生工具壳）
# ----------------------------------------------------------------
def test_attribution_tool_wired_everywhere():
    """防「能路由但没接线」：tools 函数、EXECUTABLE、副作用名单、auto_plan 学生工具壳都要到位。"""
    assert hasattr(agent_tools, ATTRIBUTION)
    assert ATTRIBUTION in auto_plan.EXECUTABLE
    assert ATTRIBUTION not in auto_plan._SIDE_EFFECT_TOOLS, "只读工具不许被当副作用拦掉"
    assert any(t.name == ATTRIBUTION for t in auto_plan._STUDENT_TOOLS)


def test_dispatch_reaches_attribution(monkeypatch):
    """graph._dispatch 必须真的能调到工具（名字写错会静默兜底成 class_overview，必须测）。"""
    seen: dict = {}

    def fake(ctx, session_id=None):
        seen["calls"] = seen.get("calls", 0) + 1
        seen["session_id"] = session_id
        return {"tool": ATTRIBUTION}

    monkeypatch.setattr(agent_tools, ATTRIBUTION, fake, raising=True)
    agent_graph._dispatch(_student(), ATTRIBUTION, {"session_id": None})
    assert seen.get("calls") == 1
    assert seen["session_id"] is None


# ----------------------------------------------------------------
# 契约 A：真库行为——诚实降级 + engine 原生载荷
# ----------------------------------------------------------------
@DB_OK
def test_attribution_degrades_honestly():
    """无论该生有没有已完成面试：不许崩；查无要给非空 reason，不许拿 total=0 冒充缺失。"""
    r = agent_tools.my_interview_attribution(_student())
    if r.get("available") is True:
        assert isinstance(r["session_id"], int)
        assert isinstance(r["attribution"], dict)
        assert r["total"] is None or isinstance(r["total"], (int, float))
    else:
        assert isinstance(r.get("reason"), str) and r["reason"].strip(), \
            "available=False 必须给非空 reason"
        assert r.get("total") != 0, "available=False 却 total=0：用 0 冒充缺失"


@DB_OK
def test_attribution_payload_is_engine_native():
    """助手与页面同一份计算：载荷带 engine/attribution.py 契约字段，分型四值不走样。"""
    assert set(attribution_engine.TYPE_LABELS) == ATTRIBUTION_TYPES, \
        "engine 分型枚举漂移：同步 ATTRIBUTION_TYPES 与归因契约"
    ctx = _student_with_finished_interview()
    if ctx is None:
        pytest.skip("库里没有已完成且总分非空的面试，载荷契约无从校验")
    r = agent_tools.my_interview_attribution(ctx)
    if r.get("available") is not True:
        pytest.skip(f"该生归因不可用（reason={r.get('reason')!r}），载荷契约无从校验")
    attribution = r["attribution"]
    for field in ("version", "type", "items", "narrative", "actions"):
        assert field in attribution, f"归因载荷缺契约字段 {field}：{sorted(attribution)}"
    assert attribution["type"] in ATTRIBUTION_TYPES
