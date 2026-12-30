# tests/test_kb_store_tenant.py
# 职责：钉住知识库取数的多租户外部契约——租户过滤必须落在数据层 SQL、只取 ready 文档、查无如实报空。
# 说明：kb_store 是 /kb/search 路由与 kb_search 智能体工具共用的取数口径（同一条 SQL），此处用内存假库
#      按 SQL 语义过滤验证隔离与结果形状；不连 MySQL、不依赖个人路径，全部参数化避免复制粘贴。

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pytest  # noqa: E402

from agents import tools as agent_tools  # noqa: E402
from agents.tools import ToolContext  # noqa: E402
from app.routers import kb as kb_router  # noqa: E402
from engine import kb_store, rag  # noqa: E402

_POLICY = (
    "学业预警与帮扶管理办法\n"
    "一、预警等级\n学业预警分为红色、橙色、黄色三级。累计挂科 6 门及以上为红色预警，\n"
    "3 至 5 门为橙色预警，1 至 2 门为黄色预警。\n"
    "二、帮扶措施\n红色预警学生须在 15 日内与学业导师面谈并签署帮扶记录。"
)
_INTERNSHIP = (
    "实习实践管理办法\n"
    "一、实习时长\n本科学生须完成不少于 16 周的专业实习，其中专业对口实习不少于 8 周。\n"
    "二、实习学分\n专业实习计 8 学分，未完成的不能毕业。"
)

# 两个租户各有一篇字面几乎相同的「学业预警」文档：跨租户泄漏会直接体现在命中里
_DOCS: list[dict[str, Any]] = [
    {"doc_id": 11, "tenant_id": 1, "status": "ready", "title": "学业预警与帮扶管理办法", "text": _POLICY},
    {"doc_id": 12, "tenant_id": 1, "status": "draft", "title": "学业预警与帮扶管理办法(草稿)", "text": _POLICY},
    {"doc_id": 13, "tenant_id": 1, "status": "ready", "title": "实习实践管理办法", "text": _INTERNSHIP},
    {"doc_id": 21, "tenant_id": 2, "status": "ready", "title": "学业预警与帮扶管理办法", "text": _POLICY},
]


def _split_sql(sql: str) -> tuple[str, str | None]:
    """按 WHERE 拆分：SELECT/FROM/JOIN 投影段与过滤段；无 WHERE 返回 None。"""
    match = re.match(r"(?is)^(.*?\bWHERE\b)(.*)$", sql.strip())
    if not match:
        return sql, None
    return match.group(1), match.group(2)


def _eval_condition(cond: str, doc: dict[str, Any], params: list[Any],
                    param_index: int) -> bool:
    """按内存文档求值单个 WHERE 条件；param_index 是该条件 %s 的参数序号。"""
    cond = cond.strip()
    literal = re.match(r"^d\.`状态`\s*=\s*'([^']*)'$", cond)
    if literal:
        return doc["status"] == literal.group(1)
    param_eq = re.match(r"^d\.`(租户编号|编号)`\s*=\s*%s$", cond)
    if param_eq:
        column = {"租户编号": "tenant_id", "编号": "doc_id"}[param_eq.group(1)]
        assert param_index < len(params), "WHERE 占位符多于绑定参数"
        return doc[column] == params[param_index]
    raise AssertionError(f"出现未识别的 WHERE 条件（契约变化需同步本测试）：{cond}")


class _KbCursor:
    """按真实 SQL 语义过滤内存分块表的游标：只认契约内的投影别名与过滤条件。"""

    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self.docs = docs
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._rows: list[dict[str, Any]] = []

    def __enter__(self) -> "_KbCursor":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.calls.append((sql, tuple(params)))
        projection, where = _split_sql(sql)
        for alias in ("chunk_id", "doc_id", "title", "chunk_no", "page", "text"):
            assert re.search(rf"AS\s+{alias}\b", projection), f"投影缺少 {alias}"
        assert re.search(r"(?i)JOIN\s+`知识库文档`", projection), "必须联文档表才能过滤租户"
        assert where is not None, "取数 SQL 必须带 WHERE（租户过滤在数据层，不能内存过滤）"
        where = re.split(r"(?i)\bORDER\s+BY\b", where)[0].strip()
        conditions = re.split(r"(?i)\s+AND\s+", where)
        next_param = 0
        bound: list[tuple[str, int]] = []
        for cond in conditions:
            if "%s" in cond:
                bound.append((cond, next_param))
                next_param += 1
            else:
                bound.append((cond, -1))
        matched = [
            doc for doc in self.docs
            if all(_eval_condition(cond, doc, list(params), index)
                   for cond, index in bound)
        ]
        assert where.count("%s") == len(params), "占位符与绑定参数数量不一致（过滤条件缺失）"
        order = re.search(r"(?i)ORDER BY\s+c\.`文档编号`\s*,\s*c\.`块号`", sql)
        assert order, "取块必须按 文档编号,块号 稳定排序"
        matched.sort(key=lambda d: d["doc_id"])
        self._rows = [
            {"chunk_id": doc["doc_id"] * 100 + index, "doc_id": doc["doc_id"],
             "title": doc["title"], "chunk_no": index, "page": index, "text": doc["text"]}
            for doc in matched for index in (1,)
        ]

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _KbConn:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self.cursor_obj = _KbCursor(docs)
        self.closed = False

    def cursor(self) -> _KbCursor:
        return self.cursor_obj

    def close(self) -> None:
        self.closed = True


@pytest.fixture()
def conn() -> _KbConn:
    return _KbConn(_DOCS)


@pytest.mark.parametrize("tenant_id, expect_doc_ids", [(1, {11, 13}), (2, {21}), (999, set())])
def test_fetch_chunks_isolates_tenants(conn: _KbConn, tenant_id: int,
                                       expect_doc_ids: set[int]) -> None:
    rows = kb_store.fetch_chunks(conn, tenant_id)
    assert {row["doc_id"] for row in rows} == expect_doc_ids
    sql, params = conn.cursor_obj.calls[-1]
    assert "d.`租户编号`=%s" in sql and params[0] == tenant_id
    assert "d.`状态`='ready'" in sql


def test_fetch_chunks_doc_filter_stays_within_tenant(conn: _KbConn) -> None:
    """doc_id 过滤不能绕开租户：租户 1 指定别租户的文档 → 空。"""
    assert kb_store.fetch_chunks(conn, 1, doc_id=21) == []
    rows = kb_store.fetch_chunks(conn, 1, doc_id=11)
    assert {row["doc_id"] for row in rows} == {11}
    sql, params = conn.cursor_obj.calls[-1]
    assert params == (1, 11)


@pytest.mark.parametrize("query, expect_doc_ids", [
    ("挂科多少门会红色预警", {11}),
    ("专业实习要多少周", {13}),
])
def test_search_hits_only_own_tenant(conn: _KbConn, query: str,
                                     expect_doc_ids: set[int]) -> None:
    hits = kb_store.search(conn, 1, query)
    assert hits, "本租户语料内有明确答案，必须命中"
    assert {hit["doc_id"] for hit in hits} == expect_doc_ids
    for hit in hits:
        assert {"doc_id", "title", "chunk_no", "page", "text", "score"} <= set(hit)


@pytest.mark.parametrize("query", ["", "   ", "量子波动速读结印手势"])
def test_search_reports_empty_honestly(conn: _KbConn, query: str) -> None:
    assert kb_store.search(conn, 1, query) == []


def test_router_and_tool_share_one_sql(conn: _KbConn, monkeypatch: pytest.MonkeyPatch) -> None:
    """/kb/search 与 kb_search 工具必须走同一条取数 SQL、同一个租户参数。"""
    ctx = ToolContext(actor_type="student", tenant_id=1, student_id=7)
    monkeypatch.setattr(kb_router, "_conn", lambda: conn)
    monkeypatch.setattr(agent_tools, "_connect", lambda *a, **k: conn)
    audited: list[dict[str, Any]] = []
    monkeypatch.setattr(agent_tools, "write_audit", lambda **kw: audited.append(kw))

    router_hits = kb_router.search_knowledge(ctx, "挂科多少门会红色预警")
    tool_result = agent_tools.kb_search(ctx, "挂科多少门会红色预警")

    assert router_hits == tool_result["hits"]
    assert tool_result["total"] == len(router_hits)
    assert tool_result["citations"] == rag.as_citations(router_hits)
    calls = conn.cursor_obj.calls
    assert len(calls) == 2 and calls[0] == calls[1]
    assert calls[0][1][0] == ctx.tenant_id
    assert any(entry.get("action") == "tool.kb_search" for entry in audited)
    assert conn.closed, "工具用完必须关连接"


def test_tool_reports_miss_with_note(conn: _KbConn, monkeypatch: pytest.MonkeyPatch) -> None:
    """查无如实报：空 hits + note，绝不返回编造内容。"""
    ctx = ToolContext(actor_type="teacher", tenant_id=2, teacher_id=3)
    monkeypatch.setattr(agent_tools, "_connect", lambda *a, **k: conn)
    monkeypatch.setattr(agent_tools, "write_audit", lambda **kw: None)
    result = agent_tools.kb_search(ctx, "量子波动速读结印手势")
    assert result["hits"] == [] and result["total"] == 0
    assert result["citations"] == [] and result["note"]
    assert conn.cursor_obj.calls[-1][1][0] == 2
