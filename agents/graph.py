# agents/graph.py
# 职责：LangGraph 状态机编排——plan → tool → draft → critic → (retry | fallback)
# 依赖：langgraph.StateGraph / agents.critic / agents.tools / app.audit
# 说明：Critic 不过就带 mismatches 重写草稿，最多重试 MAX_RETRY 次；
#       仍不过则走「无数字」降级模板并在审计里标 degraded；每次核对都写 audit_log。

from __future__ import annotations

import json
import os
import re
import time
import uuid
from collections.abc import Iterator
from queue import Queue
from threading import Thread
from typing import Any, Callable, Mapping, Sequence, TypedDict

from langgraph.graph import END, StateGraph

from agents import llm as llm_client
from agents import campus_insight as campus_agent
from agents import intents as intents_cfg
from agents import student_agent
from agents import teacher_agent
from agents import tools, auto_plan
from agents.critic import (
    MAX_RETRY,
    CRITIC_VERSION,
    Verdict,
    extract_numbers,
    render_fallback,
    verify,
)
from agents.tools import ToolContext
from app.audit import audit_event
from engine import rag as rag_engine

GRAPH_VERSION = "graph-v5"

# 教师端预警名单的固定免责声明：不参与数值核对，但每次输出都必须带上。
WARNING_REVIEW_NOTE = "预警清单由教师复核后跟进；引擎只做风险提示，不替代人工判断。"

# AGENT_LLM_DRAFT=0 可关闭「大模型润色」，退回机械直引（演示/对比用）
def _llm_draft_enabled() -> bool:
    return str(os.getenv("AGENT_LLM_DRAFT", "1")).strip().lower() not in ("0", "false", "off", "no")


def _is_brain_candidate(query: str,
                        history: Sequence[Mapping[str, str]] | None,
                        force: bool = False) -> bool:
    """问题是否交给自主大脑：寒暄不接；其余由 AGENT_BRAIN 的模式决定。

    force=True（前端「深度思考」开关）时跳过关键词判定，只要不是寒暄就走多步规划。
    寒暄仍短路——对「你好」跑一遍规划只浪费一次调用，没有信息增量。
    """
    if _is_chitchat(query):
        return False
    if force:
        return True
    from agents import brain       # 延迟导入：brain 会反过来调用本模块的工具分发

    return brain.should_run(query, history)


# 寒暄 / 关于助手本身的提问：不该触发任何取数
# 词表已配置化（rules/agent_intents.json 可覆盖）：商业化时实施方按客户问法增词，改完即生效
_CHITCHAT_KEYS = lambda: tuple(intents_cfg.section("chitchat"))  # noqa: E731

# 知识库（RAG）：问制度/流程/文档内容 → 走 kb_search，不碰校园数据
_KB_KEYS = lambda: tuple(intents_cfg.section("kb"))  # noqa: E731

# 联网搜索：只有明确要「网上/实时」才触发，避免「最新的预警名单」被误判到网上
_WEB_KEYS = lambda: tuple(intents_cfg.section("web"))  # noqa: E731

_EXTERNAL_TOOLS = ("kb_search", "web_search")

# 工作流：一句话触发已定义的多步流程
_WF_KEYS = lambda: tuple(intents_cfg.section("workflow"))  # noqa: E731
_WF_PREFIX = lambda: tuple(intents_cfg.section("workflow_prefix"))  # noqa: E731

# 引导式追问：答完后给用户 2~3 条「接下来可以问什么」（商业化产品化关键交互）
# 铁律：句子里不许出现数字（与降级话术同一红线），只描述可问的能力
_FOLLOWUP_BY_TOOL: dict[str, tuple[str, ...]] = {
    "class_overview": ("这个班这学期预警名单有哪些人",
                       "看下某个学生的四维画像（直接说姓名或学号）",
                       "这个班和岗位要求的能力差距在哪"),
    "class_list": ("看下其中一个班的整体情况", "哪个班预警人数最多"),
    "warning_list": ("这些学生里谁的风险最集中", "看下某个学生的画像（直接说姓名或学号）",
                     "这个班的预警阈值是怎么定的"),
    "student_profile": ("这个学生和目标岗位的差距在哪", "这个班整体情况怎么样"),
    # 追问文案本身就是给用户看的：不用「就业意向」这种会被读成就业结果的措辞
    "career_gap": ("班级侧哪个维度最容易补上来", "这个班这学期学生自填的职业意向分布"),
    "warning_thresholds": ("这个班的预警名单有哪些人", "阈值调整要走哪个功能页面"),
    "my_warning": ("我的岗位推荐有哪些", "知识库里有没有帮扶相关的制度"),
    "my_recommendations": ("我最近有没有学业预警", "这些岗位要求的证书知识库里有吗"),
    "my_elective_advice": ("我的岗位推荐有哪些", "掌握这些技能能胜任哪些岗位",
                           "知识库里有没有选课管理办法"),
    "kb_search": ("换一种说法再查一次", "这个问题校园数据里能不能看"),
    "web_search": ("这个问题知识库里有没有规定", "回到校园数据里继续查"),
    "run_workflow": ("看看刚才跑出来的名单", "帮我跑一遍另一个工作流"),
    "navigate": ("这个页面能帮我做什么", "换个板块看看"),
    "student_campus_insight": ("这个学生的成绩怎么样", "这个班整体的投入画像如何"),
    "class_roster": ("看看其中某个学生的校园行为洞察", "这个班的整体情况怎么样"),
    "class_campus_insight": ("看看班里某个学生的行为明细（直接说姓名或学号）",
                             "这个班的预警名单有哪些人"),
    "mark_notices_read": ("现在还有哪些没读的通知", "有什么竞赛可以参加"),
    "cert_guide": ("普通话在哪报名", "我该先考四级还是软考"),
    "save_career_intent": ("按这个目标我的竞争力怎么样", "给我推荐能补技能的选修课"),
}
_FOLLOWUP_DEFAULT: tuple[str, ...] = ("换个说法再问一次", "看看别的班级或学生的情况")

# Graph 状态
class AgentState(TypedDict, total=False):
    ctx: ToolContext
    query: str
    term: str | None
    history: list[dict[str, str]]
    plan: dict[str, Any]
    tool_result: dict[str, Any]
    tool_name: str
    planner: str      # "graph"=确定性路由 / "auto"=模型自主选工具（AGENT_MODE=auto）
    last_tool: str | None
    draft_fn: Callable[..., str]
    draft: str
    draft_mode: str
    feedback: str
    attempts: int
    verdict: dict[str, Any]
    answer: str
    degraded: bool
    trace_id: str


# ----------------------------------------------------------------
# 1. 计划：根据角色与提问关键词选工具（学生端只能选本人工具）
# ----------------------------------------------------------------
def _intent_text(state: AgentState, query: str) -> str:
    """意图判定的依据：追问（如「为什么」「那他呢」）要带上最近一轮用户原话，
    否则「那些人怎么了」这类追问会因为没关键词而落到默认工具上。"""
    last_user = ""
    for turn in reversed(list(state.get("history") or [])):
        if str(turn.get("role") or "") == "user":
            last_user = str(turn.get("text") or "")
            break
    joined = f"{last_user} {query}".strip()
    # 追问占全长一半以上时才拼上下文，避免长句被无关历史污染
    if last_user and len(query) <= max(8, len(last_user) // 2):
        return joined
    return query


def _is_chitchat(query: str) -> bool:
    """寒暄 / 询问助手能力：不取数，直接对话。"""
    text = query.strip().lower()
    if len(text) <= 12 and any(key in text for key in _CHITCHAT_KEYS()):
        return True
    return any(key in text for key in _CHITCHAT_KEYS()) and len(text) <= 20


# ----------------------------------------------------------------
# 页面导航：「打开校园洞察」这类操作请求 → 确定性定位到前端路由
# 只认强动词（打开/进入/跳转…）或「弱动词 + 页面/板块」，
# 避免「我想去考公」这类数据问法被导航劫走。hint 里不许出现数字。
# ----------------------------------------------------------------
_NAV_PAGES: dict[str, tuple[tuple[str, str, tuple[str, ...], str], ...]] = {
    "teacher": (
        ("/teacher", "班级总览", ("班级总览", "总览页", "工作台", "教师首页", "首页"),
         "这里能看任教班级的整体情况、预警分布与关键指标。"),
        ("/teacher/students", "学生档案", ("学生档案", "档案页", "学生列表页"),
         "这里能按姓名或学号查任意学生的四维画像与成绩趋势。"),
        ("/teacher/career", "生涯规划", ("生涯规划", "职业规划页", "生涯档案页"),
         "这里能看全班生涯档案，也能按考公、考研、考编、就业方向过滤。"),
        ("/teacher/campus", "校园洞察", ("校园洞察", "校园行为", "行为洞察"),
         "这里能看全班投入画像，也能按姓名或学号定位到每个学生的行为明细。"),
        ("/teacher/grades", "成绩单", ("成绩单", "成绩页", "成绩分析页"),
         "这里能看班级成绩排名与每个学生的成绩单。"),
        ("/teacher/jobs", "岗位库", ("岗位库", "岗位页", "岗位搜索页"),
         "这里能按关键词、城市、学历搜索岗位库。"),
        ("/teacher/exams", "招考信息", ("招考信息", "招考页", "招考公告页"),
         "这里能检索真实招考公告与国考职位表，都带原文来源。"),
        ("/teacher/approvals", "工作流审批", ("工作流审批", "审批页", "审批"),
         "这里能审批智能体发起的多步工作流。"),
        ("/teacher/kg", "知识图谱", ("知识图谱", "图谱页"),
         "这里能查专业、课程、技能、岗位之间的关联路径。"),
        ("/teacher/assistant", "AI 助手", ("ai 助手", "ai助手", "助手页", "智能助手"),
         "这里能用大白话调度全系统能力，问数据、跑流程都可以。"),
        ("/teacher/agent-quality", "智能体质量", ("智能体质量", "质量页", "质量看板"),
         "这里能看智能体回答的数值回查与降级统计。"),
    ),
    "student": (
        ("/student", "我的画像", ("我的画像", "画像首页", "学生首页", "首页"),
         "这里汇总你的预警、岗位推荐与生涯规划入口。"),
        ("/student/grades", "成绩单", ("成绩单", "成绩页"),
         "这里能看你各学期的均分、学分与挂科情况。"),
        ("/student/jobs", "岗位库", ("岗位库", "岗位页", "岗位搜索页"),
         "这里能按关键词、城市、学历搜索岗位库。"),
        ("/student/interview", "模拟面试", ("模拟面试", "面试页", "面试间"),
         "这里能和 AI 面试官逐轮演练，结束后有总分与点评。"),
        ("/student/exams", "招考信息", ("招考信息", "招考页", "招考公告页"),
         "这里能检索真实招考公告与国考职位表，都带原文来源。"),
        ("/student/kg", "知识图谱", ("知识图谱", "图谱页"),
         "这里能查专业、课程、技能、岗位之间的关联路径。"),
        ("/student/forecast", "学业预测", ("学业预测", "预测页"),
         "这里能看你下学期的均分预测、挂科风险与预警走向。"),
        ("/student/campus", "校园洞察", ("校园洞察", "校园行为", "行为洞察"),
         "这里能看你的图书馆、消费、活动、出勤与学习投入画像。"),
        ("/student/assessment", "职业测评", ("职业测评", "测评页", "软技能测评"),
         "这里完成量表测评后生成五维复合能力画像。"),
        ("/student/career", "报考分析", ("报考分析", "报考页", "竞争力分析"),
         "这里能看考公、考研、考编的硬门槛、综合分与提分杠杆。"),
        ("/student/elective", "选课推荐", ("选课推荐", "选课页", "选修推荐"),
         "这里按技能缺口推荐能补短板的选修课。"),
        ("/student/assistant", "AI 助手", ("ai 助手", "ai助手", "助手页", "智能助手"),
         "这里能用大白话查本人数据、问制度、跑流程。"),
    ),
}
_NAV_STRONG = ("打开", "进入", "跳转", "带我去", "切换到", "前往", "进到")
_NAV_WEAK = ("去", "到", "看看", "想看", "要看", "看下", "看一下", "逛逛")
_NAV_SUFFIX = ("页面", "页", "板块", "界面")


def _navigate_target(ctx: ToolContext, query: str) -> dict[str, str] | None:
    """操作型问法 → 页面定位 payload；不是导航意图返回 None（不劫持数据问法）。"""
    text = str(query or "").strip().lower()
    if not text or len(text) > 40:
        return None
    strong = any(v in text for v in _NAV_STRONG)
    weak_with_suffix = (any(v in text for v in _NAV_WEAK)
                        and any(s in text for s in _NAV_SUFFIX))
    if not (strong or weak_with_suffix):
        return None
    for route, title, keywords, hint in _NAV_PAGES.get(ctx.actor_type, ()):
        if any(k in text for k in keywords):
            return {"route": route, "title": title, "hint": hint}
    return None


# 联网检索词里的动作词：用户说的是「联网查一下 XXX」，搜索引擎要的是「XXX」。
# 带着「联网」去搜，容易被召回一堆「什么是联网搜索」之类的页面。
_WEB_NOISE = ("联网", "上网", "网上", "帮我", "给我", "我想", "请问",
              "查一下", "查一查", "搜一下", "搜一搜", "搜索一下", "搜索", "查查", "看看")


def _web_query(text: str) -> str:
    """把「联网查一下最新的公开招聘信息」洗成「最新的公开招聘信息」。"""
    raw = str(text or "").strip()
    out = raw
    for word in _WEB_NOISE:
        out = out.replace(word, "")
    out = re.sub(r"\s+", " ", out).strip(" ，,。?？、")
    # 洗过头（比如整句就是「联网查一下」）就退回原句，别给搜索引擎发空词
    return out if len(out) >= 2 else raw


# 显式联网信号：句子里出现这些词，说明用户点名要搜外部网页，
# 即使同时命中领域名词（「联网查…公开招聘信息」含「招聘信息」）也不让位。
_WEB_EXPLICIT = ("联网", "上网", "网上", "网页", "互联网", "外网",
                 "百度", "必应", "搜狗", "谷歌")


def _web_defers_to_domain(intent: str) -> bool:
    """通用动作词撞上领域名词时，领域工具优先于联网搜索。

    「搜一下重庆的岗位」是岗位检索（search_jobs），不是让搜索引擎搜网页；
    而「联网查一下最新的公开招聘信息」带着显式联网信号，必须仍归 web_search
    （「公开招聘信息」含 exam_notices 词表里的「招聘信息」，不能因此让位）。
    只看数据面工具的词表（岗位/招考），不看概览/画像这类页面级意图。
    """
    if any(k in intent for k in _WEB_EXPLICIT):
        return False
    keywords = dict(intents_cfg.tool_keywords())
    for name in ("search_jobs", "exam_positions", "exam_notices"):
        if any(k in intent for k in (keywords.get(name) or ())):
            return True
    return False


def plan_node(state: AgentState) -> dict[str, Any]:
    """按提问关键词挑工具；学生端强制映射到本人工具，忽略一切学号提取结果。"""
    ctx: ToolContext = state["ctx"]
    query = str(state.get("query") or "")
    term = state.get("term")

    if _is_chitchat(query):
        return {"plan": {"tool": "chitchat", "args": {}}, "tool_name": "chitchat"}

    # 操作型问法（打开/进入某页面）：确定性导航，不取数、不进模型
    nav = _navigate_target(ctx, query)
    if nav:
        return {"plan": {"tool": "navigate", "args": nav}, "tool_name": "navigate"}

    # 外部事实：知识库优先于联网（有内部制度就先查内部，别去网上找）
    intent = _intent_text(state, query)
    last_tool = str(state.get("last_tool") or "")

    # 自主规划（可切换，AGENT_MODE=auto）：模型自己从工具清单里选。
    # 只替换「选哪个工具」，执行与校验仍走下面的确定性节点；
    # 模型不可用/选不出来/选了越权工具 → 返回 None，自动退回确定性路由。
    if auto_plan.auto_mode_enabled():
        picked = auto_plan.plan_with_llm(ctx, query, term, list(state.get("history") or []))
        if picked:
            return {"plan": {"tool": picked["tool"], "args": picked.get("args") or {}},
                    "tool_name": picked["tool"], "planner": "auto"}
    followup = _looks_like_followup(query)
    # 追问时把上一轮问题拼进检索串：「那超标了怎么办」单独检索是查不到东西的
    search_query = query
    if followup:
        prev = _last_user_text(state)
        if prev and prev not in query:
            search_query = f"{prev} {query}"

    # 学生端「本人数据」意图要排在知识库**之前**：否则「我的成绩」「我的学分」
    # 会被知识库词表里的「学分」这类制度词抢走，答出一堆管理办法而不是本人数据。
    if ctx.actor_type == "student":
        # 复合规则只看当前问句（raw=query），关键词路由看合并意图（含上一轮），
        # 两者口径分离：「那我的成绩怎么样」跟在职位表后面仍归成绩而非职位表。
        personal = student_agent.personal_tool(intent, raw=query)
        if personal:
            return {"plan": {"tool": personal,
                             "args": student_agent.tool_args(personal, query)},
                    "tool_name": personal}

        # 校园行为洞察（本人数据补充路由）：词表在 intents.student_tools，
        # 命中知识库制度词时让位（「考勤管理规定」仍走 kb_search，不查个人数据）。
        campus = _student_campus_tool(intent)
        if campus:
            return {"plan": {"tool": campus, "args": _campus_term_args(query)},
                    "tool_name": campus}

        # 学生端数据追问：「里面/其中/还有硕士的吗」这类短追问指上一轮的数据面
        #（「里面有哪些是本科就可以考的」= 职位表按学历过滤），沿用同一数据工具。
        # 追问残词不可信（「我知道我和要求」当关键词只会查空）→ 不带检索词，
        # 只让学历/地点/政治面貌/年度这类结构化过滤从当前追问里生效。
        if followup and last_tool in ("exam_positions", "exam_notices"):
            args = student_agent.tool_args(last_tool, query)
            args.pop("keyword", None)
            args.pop("query", None)
            return {"plan": {"tool": last_tool, "args": args},
                    "tool_name": last_tool}

    # 教师端校园行为前置路由：「全班考勤怎么样」含知识库词「考勤」，
    # 但问的是行为数据不是制度——先于知识库分支判定，机构词问法仍让位 kb。
    if ctx.actor_type == "teacher":
        campus_plan = _teacher_campus_tool(ctx, intent, query)
        if campus_plan:
            return campus_plan

    if any(k in intent for k in _KB_KEYS()):
        return {"plan": {"tool": "kb_search", "args": {"query": search_query}},
                "tool_name": "kb_search"}

    # 追问：短句 + 指代词，且上一轮就在查知识库/联网 → 沿用同一能力
    if last_tool in ("kb_search", "web_search") and followup:
        return {"plan": {"tool": last_tool, "args": {"query": search_query}},
                "tool_name": last_tool}

    if any(k in intent for k in _WF_KEYS()):
        return {"plan": {"tool": "run_workflow", "args": {"name": _workflow_name(query)}},
                "tool_name": "run_workflow"}
    if any(k in intent for k in _WEB_KEYS()) and not _web_defers_to_domain(intent):
        return {"plan": {"tool": "web_search", "args": {"query": _web_query(search_query)}},
                "tool_name": "web_search"}

    if ctx.actor_type == "student":
        tool_name = student_agent.default_tool(intent)
        return {"plan": {"tool": tool_name}, "tool_name": tool_name}

    # 教师端：意图路由与参数抠取全部下沉到 teacher_agent 能力层
    return dict(teacher_agent.plan_teacher(ctx, intent, query, term))


def _extract_class_name(query: str) -> str | None:
    """从提问里抠班级名（形如 AI2201 / RJ2201）。"""
    import re

    match = re.search(r"\b([A-Za-z]{2,4}\d{3,4})\b", query)
    return match.group(1) if match else None


# 机构词：问「制度/规定/办法」才让位知识库；「考勤/图书馆」本身是行为数据词，
# 学生问「我的考勤怎么样」、教师问「全班出勤情况」都应查行为洞察而非制度文档。
_KB_INSTITUTION_MARKERS = ("规定", "制度", "管理办法", "流程", "手册", "细则",
                           "政策", "条例", "sop", "faq")


def _student_campus_tool(intent: str) -> str | None:
    """学生端校园行为洞察意图：命中返回工具名，未命中返回 None。

    「考勤 / 证书」这类词同时出现在制度问法里（考勤管理规定 / 资格证书管理办法），
    意图串含机构词（规定/管理办法…）就不走个人数据，留给后面的 kb_search 分支；
    纯行为问法（我的考勤怎么样）不再被知识库词表里的「考勤」误抢。
    """
    if any(k in intent for k in _KB_INSTITUTION_MARKERS):
        return None
    for name, keywords in intents_cfg.student_tool_keywords():
        if any(k in intent for k in keywords):
            return name
    return None


def _teacher_campus_tool(ctx: ToolContext, intent: str,
                         query: str) -> dict[str, Any] | None:
    """教师端校园行为前置路由：点名到学生 → 逐生洞察；点名到班 → 班级洞察。

    只在行为词命中且无机构词时接管；其余问法原样走后续路由，不改变既有口径。
    """
    if any(k in intent for k in _KB_INSTITUTION_MARKERS):
        return None
    kws = dict(intents_cfg.tool_keywords())
    behavior = tuple(kws.get("class_campus_insight") or ()) + \
        tuple(kws.get("student_campus_insight") or ())
    if not any(k in intent for k in behavior):
        return None
    term_args = _campus_term_args(query)
    named = teacher_agent.resolve_student_no(ctx, query)
    if named:
        return {"plan": {"tool": "student_campus_insight",
                         "args": {"student_no": named, **term_args}},
                "tool_name": "student_campus_insight"}
    class_name = _extract_class_name(query) or _extract_class_name(intent)
    class_signal = bool(class_name) or any(
        k in intent for k in ("全班", "班级", "班里", "班上", "这个班", "我们班", "本班"))
    if class_signal:
        return {"plan": {"tool": "class_campus_insight",
                         "args": {"class_name": class_name or _default_class(ctx),
                                  **term_args}},
                "tool_name": "class_campus_insight"}
    return None


def _campus_term_args(query: str) -> dict[str, Any]:
    """从问句抠显式学期号（如 2025-2026-1）；抠不到留空，由工具回落最新学期。"""
    match = re.search(r"\d{4}-\d{4}-[12]", str(query or ""))
    return {"term": match.group(0)} if match else {}


def _last_user_text(state: AgentState) -> str:
    for turn in reversed(list(state.get("history") or [])):
        if str(turn.get("role") or "") == "user" and str(turn.get("text") or "").strip():
            return str(turn["text"]).strip()
    return ""


def _looks_like_followup(query: str) -> bool:
    """短句 + 指代/追加词 → 视为追问（长句自成问题，不沿用上一轮能力）。"""
    text = str(query or "").strip()
    if not text or len(text) > 24:
        return False
    markers = ("那", "这个", "那个", "它", "还有", "再", "呢", "为什么", "怎么算",
               "具体", "里面", "其中", "这些", "上面", "刚才")
    return any(m in text for m in markers)


def _workflow_name(query: str) -> str:
    """从「帮我跑一遍求职体检」里剥出工作流名。

    只剥固定前缀词，剥不干净就带着残余去匹配——匹配失败会返回「没找到」，
    不会瞎猜一个流程去执行。
    """
    name = str(query or "").strip()
    for token in _WF_PREFIX():
        name = name.replace(token, "")
    return name.strip(" ：:，,。.帮我想请")


def _default_class(ctx: ToolContext) -> str:
    """没点名班级时取本租户第一个有成绩的班（避免全班扫库）。"""
    rows = tools._query(
        "SELECT s.`班级` AS class_name FROM `学生` s "
        "JOIN `成绩` sc ON sc.`学生编号` = s.`编号` "
        "WHERE s.`租户编号` = %s GROUP BY s.`班级` ORDER BY s.`班级` LIMIT 1",
        (ctx.tenant_id,),
    )
    return str(rows[0]["class_name"]) if rows else ""


def _extract_student_no(ctx: ToolContext, query: str) -> str:
    """提问里带学号就用它，否则取本人/本班第一个学生（教师端允许查任意本班学生）。"""
    import re

    match = re.search(r"\b([A-Za-z]{2}\d{6,8})\b", query)
    if match:
        return match.group(1)
    rows = tools._query(
        "SELECT s.`学号` AS student_no FROM `学生` s "
        "JOIN `成绩` sc ON sc.`学生编号` = s.`编号` AND sc.`学期` = %s "
        "WHERE s.`租户编号` = %s ORDER BY s.`学号` LIMIT 1",
        (state_term(ctx), ctx.tenant_id),
    )
    return str(rows[0]["student_no"]) if rows else ""


def state_term(ctx: ToolContext) -> str:
    """回落到该租户最新有成绩的学期（供 SQL 兜底使用）。"""
    return tools._resolve_term(ctx, None)


# ----------------------------------------------------------------
# 2. 调工具
# ----------------------------------------------------------------
def _dispatch(ctx: ToolContext, name: str, args: Mapping[str, Any]) -> dict[str, Any]:
    """工具名 → 实际调用。身份一律只用 ctx，args 里只放业务参数（班级、学期、关键词）。

    学生端工具（my_*）内部强制用 ctx.student_id 取本人数据，所以即便 args 里
    被塞进别人的学号也无效——这是铁律 2（身份只来自后端登录态）的兜底。
    未知工具名兜底到 class_overview，保持改造前的行为。
    """
    a = args
    if name == "class_list":
        return tools.class_list(ctx)
    if name == "warning_thresholds":
        return tools.get_warning_thresholds(ctx, str(a.get("class_name") or ""))
    if name == "warning_list":
        return tools.warning_list(ctx, a.get("class_name", ""), a.get("term", ""),
                                  level=a.get("level"))
    if name == "student_profile":
        return tools.student_profile(ctx, a.get("student_no", ""), a.get("term", ""))
    if name == "career_gap":
        return tools.career_gap(ctx, a.get("class_name", ""), a.get("term", ""))
    if name == "teacher_career_search":
        return tools.teacher_career_search(ctx, a.get("class_name", ""),
                                           a.get("term", ""), a.get("intent"),
                                           int(a.get("limit") or 20))
    if name == "class_campus_insight":
        return tools.class_campus_insight(ctx, **(a or {}))
    if name == "student_campus_insight":
        return tools.student_campus_insight(ctx, str(a.get("student_no") or ""),
                                            str(a.get("term") or ""))
    if name == "class_roster":
        return tools.class_roster(ctx, str(a.get("class_name") or ""))
    if name == "student_grades":
        return tools.student_grades(ctx, a.get("student_no", ""))
    if name == "class_grades_rank":
        return tools.class_grades_rank(ctx, a.get("class_name", ""),
                                       a.get("term") or None)
    if name == "student_forecast":
        return tools.student_forecast(ctx, a.get("student_no", ""))
    if name == "my_grades":
        return tools.my_grades(ctx)
    if name == "my_forecast":
        return tools.my_forecast(ctx)
    if name == "my_career_forecast":
        return tools.my_career_forecast(ctx, a.get("goal", ""))
    if name == "my_warning":
        return tools.my_warning(ctx, a.get("term") or None)
    if name == "my_recommendations":
        return tools.my_recommendations(ctx, a.get("term") or None)
    if name == "my_elective_advice":
        return tools.my_elective_advice(ctx, a.get("term") or None,
                                        top_n=int(a.get("top_n") or 8))
    if name == "my_campus_insight":
        return tools.my_campus_insight(ctx, **(a or {}))
    if name == "my_notices":
        return tools.my_notices(ctx, limit=int(a.get("limit") or 20))
    if name == "mark_notices_read":
        return tools.mark_notices_read(ctx)
    if name == "save_career_intent":
        return tools.save_career_intent(ctx, str(a.get("intent") or ""))
    if name == "my_career_guide":
        return tools.my_career_guide(ctx, a.get("term") or None)
    if name == "competition_guide":
        return tools.competition_guide(ctx, str(a.get("track") or "就业"),
                                       str(a.get("direction") or ""))
    if name == "cert_guide":
        return tools.cert_guide(ctx, limit=int(a.get("limit") or 6))
    if name == "search_jobs":
        return tools.search_jobs(ctx, a.get("query") or "", limit=int(a.get("limit") or 20))
    if name == "job_facets":
        return tools.job_facets(ctx)
    if name == "kg_major_skills":
        return tools.kg_major_skills(ctx, a.get("major", ""))
    if name == "kg_skill_jobs":
        return tools.kg_skill_jobs(ctx, a.get("skill", ""), limit=int(a.get("limit") or 10))
    if name == "kg_path":
        return tools.kg_path(ctx, int(a.get("job_id") or 0), str(a.get("major") or ""))
    if name == "exam_positions":
        return tools.exam_positions(ctx, keyword=str(a.get("keyword") or ""),
                                    dept=str(a.get("dept") or ""),
                                    education=str(a.get("education") or ""),
                                    political=str(a.get("political") or ""),
                                    place=str(a.get("place") or ""),
                                    year=int(a.get("year") or 0) or None,
                                    limit=int(a.get("limit") or 8))
    if name == "exam_notices":
        return tools.exam_notices(ctx, keyword=str(a.get("keyword") or ""),
                                  exam_type=str(a.get("exam_type") or ""),
                                  only_open=bool(a.get("only_open")),
                                  limit=int(a.get("limit") or 6))
    # 面试失分归因：session_id 缺省时工具层自己取最近一场已完成（不在这里猜场次）。
    # 脏参数（非数字）按缺省处理，交给工具层走「最近一场」——不因入参错误让整轮对话 500。
    if name == "my_interview_attribution":
        raw_sid = a.get("session_id")
        try:
            sid = int(raw_sid) if raw_sid not in (None, "", 0) else None
        except (TypeError, ValueError):
            sid = None
        return tools.my_interview_attribution(ctx, session_id=sid)
    if name == "my_interviews":
        return tools.my_interviews(ctx, limit=int(a.get("limit") or 8))
    # 岗位就绪度 / 能力护照：只读本人数据，数值来自 engine.readiness / engine.passport。
    # job_id 脏参数（空串/非数字）按「未指定」处理，交给工具层取最近一场面试的岗位。
    if name == "my_readiness":
        jid = str(a.get("job_id") or "").strip() or None
        return tools.my_readiness(ctx, job_id=jid)
    if name == "my_passport":
        return tools.my_passport(ctx)
    if name == "my_assessment":
        return tools.my_assessment(ctx)
    if name == "question_bank_lookup":
        return tools.question_bank_lookup(ctx, query=str(a.get("query") or ""),
                                          family=str(a.get("family") or ""),
                                          qtype=str(a.get("qtype") or ""),
                                          limit=int(a.get("limit") or 5))
    if name == "kb_search":
        # 多跳：单跳不足以回答时改写检索词再补一跳（AGENT_KB_MULTIHOP=0 可退回单跳）
        return tools.kb_search_deep(ctx, a.get("query") or "", top_k=4)
    if name == "web_search":
        return tools.web_search(ctx, a.get("query") or "", top_k=5)
    if name == "run_workflow":
        return tools.run_workflow(ctx, a.get("name") or "")
    # 班级风险排序：与 class_overview 同一份 engine.warning.compute_class，但保留
    # 触发原因并排除数据不足的学生（灰档不参与排名）
    if name == "class_risk_rank":
        return tools.class_risk_rank(ctx, a.get("class_name", ""), a.get("term"),
                                     int(a.get("limit") or 5))
    return tools.class_overview(ctx, a.get("class_name", ""), a.get("term", ""))


def tool_node(state: AgentState) -> dict[str, Any]:
    """调工具层的对应工具；越权按「无权限」处理，不抛给上层。

    PermissionError / ValueError 分开呈现；其余运行时异常宽兜底成
    「服务暂不可用」话术，并把工具名与异常类型写进审计——不让单个
    工具故障拖垮整轮对话，排障时也能直接定位到是哪个工具出的错。
    """
    ctx: ToolContext = state["ctx"]
    plan = state.get("plan") or {}
    name = str(plan.get("tool") or "")
    args: Mapping[str, Any] = plan.get("args") or {}
    if name == "chitchat":
        # 纯对话：不碰任何数据
        return {"tool_result": {"mode": "chitchat"}, "tool_name": "chitchat"}
    if name == "navigate":
        # 页面定位：不碰任何数据，payload 原样透传给前端渲染「前往」按钮
        return {"tool_result": {"mode": "navigate", "navigate": dict(args)},
                "tool_name": "navigate"}
    try:
        result = _dispatch(ctx, name, args)
    except PermissionError as exc:
        return {"tool_result": {"error": str(exc)}, "tool_name": name}
    except ValueError as exc:
        # 参数错（班级不存在等）与越权分开呈现，不吓唬用户
        return {"tool_result": {"error": str(exc), "error_kind": "bad_request"},
                "tool_name": name}
    except Exception as exc:
        # 宽兜底：工具内部异常（断库/坏数据等）原样话术不含内部细节；
        # 审计记工具名+异常类型，不再靠顶层 api.chat.failed 反推定位
        audit_event(
            tenant_id=ctx.tenant_id, actor_type=ctx.actor_type,
            actor_id=ctx.student_id or ctx.teacher_id or 0,
            action="agent.tool.failed", target=name,
            detail={"error": str(exc)[:200], "error_type": type(exc).__name__},
        )
        return {"tool_result": {"error": "数据服务暂时不可用，请稍后再试",
                                "error_kind": "unavailable"},
                "tool_name": name}
    return {"tool_result": dict(result), "tool_name": name}


# ----------------------------------------------------------------
# 3. 草稿（默认模板直引；可注入 LLM 版用于演示/幻觉复现）
# ----------------------------------------------------------------
def _template_draft(result: Mapping[str, Any], feedback: str = "") -> str:
    """把工具结果「原样直引」成一段话：不归纳、不估算、不换算。"""
    if not result:
        return "未查到相关数据。"
    if "error" in result:
        # 越权、参数错（班级写错等）、服务故障三种分开说话，
        # 不把技术故障说成越权，也不把输错名字说成服务不可用
        if result.get("error_kind") == "bad_request":
            return f"这个数据查不了：{result.get('error')}"
        if result.get("error_kind") == "unavailable":
            return "这个数据暂时查不了，可能是数据服务忙，请稍后再试。"
        return f"该数据你没有访问权限：{result.get('error')}"
    parts: list[str] = []
    # 成绩排名结果同时带 classes / headcount，形状与 class_overview 撞车：
    # 不先认出来，下面两个分支会把它当成班级概览，输出「None 个班 / 平均绩点 None」。
    is_rank = "class_rank_in_major" in result and isinstance(result.get("students"), list)
    if is_rank:
        scope = "任教班级" if result.get("scope") == "assigned" else "本租户全部班级"
        mine_class = str(result.get("class_name") or "")
        cur_class = next((c for c in (result.get("classes") or [])
                          if str(c.get("class_name")) == mine_class), None)
        if cur_class:
            parts.append(
                f"班级 {mine_class} 在 {result.get('term') or '当前学期'} 学期："
                f"{cur_class.get('graded_cnt')} 人有成绩（在册 {result.get('headcount')} 人），"
                f"个人加权均分 {cur_class.get('weighted_avg')}，"
                f"平均分 {cur_class.get('avg_score')}，"
                f"最高 {cur_class.get('max_weighted_avg')} / "
                f"最低 {cur_class.get('min_weighted_avg')}。"
            )
        for row in (result.get("class_rank_in_major") or []):
            if str(row.get("class_name")) != mine_class:
                continue
            parts.append(
                f"同专业（{row.get('major')}）班级排名：第 {row.get('rank')} / "
                f"{row.get('rank_total')}（比较范围：{scope}）。"
            )
        students = result.get("students") or []
        if students:
            parts.append("个人排名（按加权均分）：" + "；".join(
                f"{s.get('name')} {s.get('weighted_avg')}，"
                f"班内第 {s.get('class_rank')}/{s.get('class_rank_total')}，"
                f"同专业第 {s.get('major_rank')}/{s.get('major_rank_total')}"
                for s in students[:3]) + "。")
            if len(students) > 3:
                parts.append(f"其余 {len(students) - 3} 人未逐条列出。")
        parts.append("名次并列后跳号；无成绩者不参与排名。")
    if "classes" in result and not is_rank:
        parts.append(
            f"本租户共 {result.get('class_cnt')} 个班、{result.get('student_cnt')} 名学生。"
        )
        colleges: dict[str, list[Any]] = {}
        for row in (result.get("classes") or []):
            colleges.setdefault(str(row.get("college") or "未分配学院"), []).append(row)
        for college, rows in colleges.items():
            names = "、".join(str(row.get("class_name") or "") for row in rows)
            parts.append(f"{college}：{names} 共 {len(rows)} 个班。")
        parts.append("各班人数：" + "、".join(
            f"{row.get('class_name')} {row.get('headcount')} 人"
            for row in (result.get("classes") or [])) + "。")
    if "headcount" in result and not is_rank:
        parts.append(
            f"班级 {result.get('class_name')} 在 {result.get('term')} 学期共 "
            f"{result.get('headcount')} 人有成绩记录，平均绩点写实值 {result.get('avg_gpa')}，"
            f"挂科率 {result.get('fail_rate')}。"
        )
        dist = dict(result.get("warning_distribution") or {})
        if dist:
            parts.append("预警分布：" + "、".join(f"{k} {v} 人" for k, v in dist.items()) + "。")
        # 教师端补充：职业意向与岗位浏览关注度（口径与 class_overview 工具一致）。
        # 措辞必须写明「自填 / 浏览行为」：这两项都不是就业统计，
        # 写成「就业意向 / 就业方向」会被读成就业结果或去向落实。
        ci = dict((result.get("career_intent") or {}).get("distribution") or {})
        if ci:
            parts.append("学生自填职业意向分布（自填志愿，不是就业结果）："
                         + "、".join(f"{k} {v} 人" for k, v in ci.items()) + "。")
        ei = (result.get("employment_intent") or {}).get("top_directions") or []
        if ei:
            parts.append("本班岗位浏览关注的方向前几位（浏览行为，不等于投递或录用）：" + "、".join(
                f"{row.get('direction')}（浏览 {row.get('views')} 次）" for row in ei[:3]) + "。")
        if ci or ei:
            parts.append("口径说明：以上均为意向与关注度，不是就业率或去向落实数据。")
    if "thresholds" in result:
        parts.append(f"班级 {result.get('class_name')} 的预警阈值配置如下（空值表示沿用上一级默认）。")
        for row in result.get("thresholds") or []:
            parts.append(
                f"{row.get('label')}（来源 {row.get('source')}）："
                f"黄色 {row.get('yellow_value')}，橙色 {row.get('orange_value')}，"
                f"红色 {row.get('red_value')}"
                + (f"，权重 {row.get('weight')}" if row.get("weight") is not None else "") + "。"
            )
        policy = result.get("handbook_policy") or {}
        if policy:
            parts.append(
                f"学业警示按{policy.get('source')}执行："
                f"不及格课程学分达到 {policy.get('warning_credit_limit')} 学分触发，"
                f"累计 {policy.get('max_warning_count')} 次原则上作退学处理；"
                "风险分仅用于排序参考。"
            )
    if str(result.get("engine_version") or "").startswith("cert-") and "items" in result:
        # 考证推荐：日期/理由/差距全部直引引擎输出，不换算不补充；
        # 标「预计」的批次必须保留「预计」字样，不把推算说成官方日期
        who = "、".join(str(x) for x in (result.get("grade"), result.get("major")) if x)
        parts.append(
            f"按你的情况（{who or '档案信息不全'}，目标 "
            f"{result.get('intent') or '未设定'}）推荐考证："
        )
        for it in (result.get("items") or [])[:4]:
            reasons = "；".join(it.get("match_reasons") or [])[:160]
            gap = "；".join(it.get("gaps") or [])[:120]
            parts.append(
                f"{it.get('name')}（{it.get('level')}，主办方 {it.get('org')}，"
                f"考试 {it.get('exam_text')}）：{it.get('status_note')}。"
                f"为什么推荐它：{reasons}。差什么：{gap}。"
                f"能获得：{str(it.get('benefits') or '')[:80]}。"
                f"报名：{str(it.get('how_to_apply') or '')[:100]}"
                f"（官网 {it.get('apply_url')}）。"
            )
        parts.append(str(result.get("note") or ""))
    elif "items" in result:
        # 名单是全班的（含「正常」档），直接说「共命中 N 人」会被读成「N 人被预警」。
        # 有分布就报分布，把真正需要关注的人数说清楚。
        dist = result.get("distribution") or {}
        if dist:
            parts.append(
                f"预警名单覆盖 {result.get('count')} 人："
                f"红色 {int(dist.get('red') or 0)} 人、橙色 {int(dist.get('orange') or 0)} 人、"
                f"黄色 {int(dist.get('yellow') or 0)} 人、正常 {int(dist.get('none') or 0)} 人。"
            )
        else:
            parts.append(f"预警名单共命中 {result.get('count')} 人。")
        for item in (result.get("items") or [])[:3]:
            parts.append(
                f"{item.get('name')}（{item.get('student_no')}）风险分 {item.get('risk_score')}，"
                f"等级 {item.get('level')}；归因：{'；'.join(item.get('reasons') or []) or '无'}。"
            )
            handbook = item.get("handbook") or {}
            if handbook:
                parts.append(f"手册判定：{handbook.get('status')}。")
    if "gaps" in result:
        if result.get("target_direction"):
            parts.append(f"目标岗位方向：{result.get('target_direction')}。")
        for gap in (result.get("gaps") or [])[:3]:
            parts.append(
                f"差距维度 {gap.get('dimension')}：岗位侧 {gap.get('demand_rate')}，"
                f"班级侧 {gap.get('class_rate')}，缺口 {gap.get('shortfall')}。"
            )
    # 画像的 dimensions 是 {维度: 分数}；报考分析的 dimensions 是列表，由 composite 分支处理。
    # 不区分类型会直接 dict(list) 抛错，整轮草稿失败。
    if "dimensions" in result and isinstance(result.get("dimensions"), Mapping):
        dims = dict(result.get("dimensions") or {})
        parts.append("四维得分：" + "、".join(
            f"{k} {v}" for k, v in dims.items()) + "。")
        parts.append("标签：" + "、".join(result.get("tags") or []) + "。")
    if "risk_score" in result:
        parts.append(
            f"本人预警：风险分 {result.get('risk_score')}，等级 {result.get('level')}；"
            f"归因：{'；'.join(result.get('reasons') or []) or '无'}。"
        )
        handbook = result.get("handbook") or {}
        if handbook:
            parts.append(f"按学生手册判定：{handbook.get('status')}。")
    # ---- 统一入口能力层模板稿（agent-entry）：原样直引，不归纳不估算 ----
    if "summary" in result and "years" in result:
        s = result.get("summary") or {}
        parts.append(
            f"{(result.get('student') or {}).get('name') or '该生'} 共 "
            f"{s.get('term_count')} 个学期 {s.get('record_count')} 条成绩记录，"
            f"加权均分 {s.get('weighted_avg')}，挂科 {s.get('failed_count')} 门。"
        )
        for year in (result.get("years") or [])[-2:]:
            for t in (year.get("terms") or [])[-2:]:
                parts.append(
                    f"{t.get('term')}：均分 {t.get('avg_score')}，挂科 {t.get('failed_count')} 门。"
                )
    if "gpa_forecast" in result:
        if not result.get("available"):
            parts.append(str(result.get("reason") or "历史学期不足，无法做确定性预测。"))
        else:
            gpa = result.get("gpa_forecast") or {}
            fail = result.get("fail_forecast") or {}
            lvl = result.get("level_forecast") or {}
            parts.append(
                f"下学期（{result.get('next_term')}）均分预测 {gpa.get('predicted')}，"
                f"95% 区间 {gpa.get('low')}~{gpa.get('high')}，趋势 {gpa.get('trend')}；"
                f"挂科门次预测 {fail.get('predicted')}；"
                f"预警走向 {lvl.get('level') or lvl.get('level_text') or '见数据'}。"
                f"（{gpa.get('confidence')}）"
            )
    if "composite" in result:
        comp = result.get("composite") or {}
        parts.append(
            f"报考分析（{result.get('goal_label') or result.get('goal')}）："
            f"综合分 {comp.get('score')}，档位 {comp.get('tier_label') or comp.get('tier')}。"
            f"这是规则分，不是录取概率。"
        )
        for d in (result.get("dimensions") or [])[:4]:
            parts.append(f"维度 {d.get('key')}：{d.get('score')}（{d.get('level_text') or d.get('level')}）。")
    if "needs_intent" in result and result.get("needs_intent"):
        parts.append(str(result.get("reason") or "请先选定方向。"))
    if "notice_total" in result:
        parts.append(f"招考公告共命中 {result.get('notice_total')} 条。")
        for it in (result.get("items") or [])[:3]:
            link = f"，原文：{it.get('detail_url')}" if it.get("detail_url") else ""
            parts.append(
                f"{it.get('title')}（{it.get('org_name') or '单位未标注'}，"
                f"截止 {it.get('signup_end') or '未标注'}）{link}。"
            )
        if not result.get("items"):
            parts.append("没有命中任何公告——库里实抓的就这些，不拿往年凑数。")
    if "position_total" in result:
        parts.append(
            f"{result.get('year') or '最新年度'} 国考职位共命中 "
            f"{result.get('position_total')} 个，"
            f"招录 {result.get('total_headcount')} 人。"
        )
        for idx, p in enumerate((result.get("positions") or [])[:8], start=1):
            parts.append(
                f"{idx}. {p.get('dept_name') or '部门未标注'}"
                + (f"·{p.get('bureau')}" if p.get("bureau") else "")
                + f"：{p.get('position_name')}"
                + (f"（代码 {p.get('position_code')}）" if p.get("position_code") else "")
                + f"，招 {p.get('headcount') or '未标注'} 人，"
                f"学历 {p.get('education') or '未标注'}，"
                f"学位 {p.get('degree') or '未标注'}，"
                f"工作地点 {p.get('work_place') or '未标注'}。"
            )
        if not result.get("positions"):
            parts.append(str(result.get("note") or "没有命中职位。"))
    if "bank_total" in result:
        parts.append(f"题库共 {result.get('bank_total')} 题，命中 {len(result.get('hits') or [])} 条。")
        for h in (result.get("hits") or [])[:3]:
            parts.append(
                f"《{h.get('question')}》（{h.get('family')}/{h.get('qtype')}），"
                f"出处：{h.get('source_name') or h.get('source_url') or '模板题'}。"
            )
    if "finished_count" in result and "best_total" in result:
        parts.append(
            f"模拟面试共 {result.get('count')} 场，完成 {result.get('finished_count')} 场"
            + (f"，最高总分 {result.get('best_total')}。" if result.get("best_total") is not None else "。")
        )
        for it in (result.get("items") or [])[:3]:
            parts.append(
                f"{it.get('job_title') or '未标注岗位'}：{it.get('status')}，"
                f"进度 {it.get('cur_round')}/{it.get('max_round')}"
                + (f"，总分 {it.get('total')}" if it.get("total") is not None else "") + "。"
            )
    if "recommendations" in result and "target" in result:
        target = result.get("target") or {}
        if target.get("source"):
            if target.get("title"):
                parts.append(
                    f"目标岗位：{target.get('title')}（{target.get('company') or '未知企业'}）。")
            else:
                parts.append("目标技能：按你的选修方向聚合的岗位高频技能要求。")
        required = result.get("required") or []
        covered = result.get("covered") or []
        if required:
            parts.append(f"技能覆盖 {len(covered)}/{len(required)}。")
        gaps = result.get("skill_gaps") or []
        if gaps:
            parts.append("当前缺口：" + "、".join(str(g) for g in gaps) + "。")
        for rec in (result.get("recommendations") or [])[:3]:
            parts.append(
                f"建议选修「{rec.get('name')}」（{rec.get('direction')}方向，"
                f"{rec.get('credit')}学分，得分 {rec.get('score')}）：{rec.get('reason')}。")
        if result.get("note"):
            parts.append(str(result.get("note")))
    if "headline" in result and "all_steps" in result:
        # 生涯指南：标题/首阶段行动直引；选课联动块全部引自引擎事实
        if not result.get("needs_intent"):
            parts.append(str(result.get("headline")))
            direction = result.get("direction") or {}
            if direction.get("name"):
                parts.append(f"当前方向：{direction['name']}。")
            steps = result.get("steps") or []
            if steps:
                first = steps[0]
                parts.append(f"{first.get('阶段')}：{first.get('目标')}。行动："
                             + "；".join(str(a) for a in (first.get("行动") or [])) + "。")
        linked = result.get("elective") or {}
        if linked.get("available"):
            for rec in (linked.get("recommendations") or [])[:3]:
                parts.append(
                    f"选课联动：建议选修「{rec.get('name')}」（{rec.get('direction')}方向，"
                    f"{rec.get('credit')}学分，得分 {rec.get('score')}）。")
            gened = linked.get("gened") or {}
            if gened.get("applicable") and gened.get("uncovered"):
                parts.append(f"{gened.get('required_cohort')}级毕业前必修选修模块尚未覆盖："
                             + "、".join(str(m) for m in gened["uncovered"])
                             + "（课池未含通识课程，以教务处通知为准）。")
            credits = linked.get("credits") or {}
            if credits:
                parts.append(f"毕业最低总学分 {credits.get('total_required')}，"
                             f"已修 {credits.get('earned')}，已选 {credits.get('elected')}，"
                             f"剩余 {credits.get('remaining')} 学分。{credits.get('note')}")
            window = linked.get("window") or {}
            if window.get("text"):
                parts.append(str(window["text"]))
            entry = linked.get("entry") or {}
            if entry.get("url"):
                parts.append(f"选课入口：{entry.get('path')}（{entry['url']}）。")
        elif linked.get("note"):
            parts.append(str(linked["note"]))
    if result.get("has_assessment") is False and result.get("note"):
        parts.append(str(result.get("note")))
    elif "abilities" in result and "total_score" in result:
        # 软技能测评画像：五维复合能力原样直引，不换算、不排序、不补 0
        _a_labels = {
            "professional_skills": "专业技能", "learning_ability": "学习能力",
            "innovation_ability": "创新能力", "stress_resistance": "抗压能力",
            "communication_ability": "沟通能力",
        }
        abilities = result.get("abilities") or {}
        parts.append(
            f"最近一次软技能测评（{result.get('create_time') or '时间未标注'}）："
            f"总分 {result.get('total_score')}/{result.get('total_max')}。"
        )
        parts.append("五维复合能力：" + "、".join(
            f"{_a_labels.get(k, k)} {v}" for k, v in abilities.items()) + "。")
    if "roster" in result and "total" in result:
        # 全班名册：只直引人数与姓名，学号明细留给页面定位器
        names = "、".join(str(r.get("name") or r.get("student_no") or "")
                          for r in (result.get("roster") or [])[:15])
        parts.append(f"班级 {result.get('class_name')} 名册共 {result.get('total')} 人：{names}。")
        if len(result.get("roster") or []) > 15:
            parts.append("其余学生可在校园洞察页按姓名或学号搜索定位，逐个查看行为洞察。")
        if result.get("note"):
            parts.append(str(result.get("note")))
    if result.get("marked") is True and "last_notice_id" in result:
        parts.append("已把竞赛通知的已读水位推到最新，之后发布的新通知才会再提醒你。")
    if "saved" in result and "intent" in result and "options" in result:
        parts.append(f"已把职业目标保存为「{result.get('intent')}」，"
                     "生涯规划与选课推荐会按这个方向联动。")
    if "study_style" in result and "library" in result:
        # 校园行为洞察（个人）：复用表达层纯函数模板，数值全部直引引擎
        parts.append(campus_agent._template_student(result))
    if "class_summary" in result and "study_style_distribution" in (result.get("class_summary") or {}):
        # 校园行为洞察（班级）：按 study_style_distribution 与 teacher_career 的
        # class_summary 区分，必须先认出来，否则会落进生涯规划分支输出 None
        parts.append(campus_agent._template_class(result))
    elif "class_summary" in result and isinstance(result.get("students"), list):
        # 班级生涯规划：班级摘要直引，学生档案按方向过滤后计数（数值全部来自引擎）
        cs = result.get("class_summary") or {}
        parts.append(
            f"班级 {result.get('class_name')} 在 {result.get('term') or '当前学期'}："
            f"共 {cs.get('student_total')} 人，预警 {cs.get('warning_count')} 人"
            f"（占比 {cs.get('warning_rate')}），班级均分 {cs.get('avg_grade')}，"
            f"整体风险 {cs.get('risk_level')}。"
        )
        dist = dict(cs.get("intent_distribution") or {})
        if dist:
            parts.append("方向分布：" + "、".join(f"{k} {v} 人" for k, v in dist.items()) + "。")
        top = cs.get("grade_rank_top") or []
        if top:
            parts.append("成绩前列：" + "、".join(
                f"{s.get('name')}（{s.get('gpa')}，第 {s.get('rank')} 名）"
                for s in top[:3]) + "。")
        jobs = cs.get("job_match_top") or []
        if jobs:
            parts.append("班级高匹配岗位：" + "、".join(
                f"{j.get('title')}（{j.get('company')}，匹配分 {j.get('final_score')}）"
                for j in jobs[:3]) + "。")
        if result.get("intent"):
            parts.append(f"按「{result.get('intent')}」方向过滤后学生档案 "
                         f"{result.get('filtered_total')} 人。")
        else:
            parts.append(f"学生档案共 {result.get('filtered_total')} 人（全班）。")
    if not parts:
        parts.append("已获取结构化结果，详见对应列表。")
    draft = "\n".join(parts)
    return draft


# ---- LLM 润色提示词：把「只能直引」讲成模型听得懂的话 ----
_DRAFT_SYSTEM = (
    "你是「启航 · 生涯与岗位匹配系统」的智能助手，面对高校师生做学业预警、岗位匹配类答疑。\n"
    "你说话要像一个靠谱、干练的辅导员：先给结论，再补 1~2 句依据，必要时给一句可执行的建议。\n"
    "中文口语表达，不用 Markdown 标题、不用项目符号堆砌、不要说「根据工具返回结果」。\n"
    "\n"
    "## 铁律（违反即回答作废）\n"
    "1. 只能陈述给定事实里存在的内容，禁止补充任何数据、背景或推测。\n"
    "2. 所有数值必须**原样照抄**「允许引用的数值」列表里的写法："
    "不得换算单位、不得换算百分比、不得四舍五入、不得改写成中文数字（如「六门」「三成」）。\n"
    "3. 不得出现「约 / 大概 / 估计 / 大约 / 差不多 / 左右 / 似乎」这类模糊词。\n"
    "4. 不要臆造名单里没有的人名、班级名或岗位名。\n"
    "5. 给建议时同样禁止出现任何数字（如「前 5 名」「重点盯 3 个人」），"
    "改用「名单里风险最高的几位」这类不带数字的说法。\n"
    "6. 正文控制在 200 字以内，句子短，别写公文腔。\n"
    "7. **禁止在答案里出现任何英文字段名、变量名或键名**"
    "（如 total_score、missed_share_weak、source_table、job_skills）。"
    "给定事实里的英文键名只是给你看的定位用，不是给用户看的文案；"
    "要表达的意思一律换成中文说法（「失分占比」「知识层面失分」「来源表」）。\n"
    "8. 涉及「职业意向 / 就业方向 / 去向」时，必须说明这是学生自填志愿或岗位浏览行为，"
    "不得表述为「就业率」「就业去向落实」「就业结果」，也不得据此推算任何比例。"
    "岗位浏览的方向占比只是「该方向浏览数占全部浏览数的比例」，"
    "它是关注度而不是就业率；要么用「关注度」这个词并带上浏览占比的限定，要么干脆不引这个比例。"
)

_CHAT_SYSTEM = (
    "你是「启航 · 生涯与岗位匹配系统」的智能助手，面对高校师生做学业预警、岗位匹配、"
    "企业制度与流程答疑。\n"
    "当前是闲聊或关于你自身能力的提问，没有查询任何数据。\n"
    "要求：中文口语、简短友好（120 字以内）。可以说明你能做的事——"
    "查班级概貌与预警名单、看学生画像、分析班级与岗位的能力差距、"
    "从企业知识库里查制度与流程（会给出文档与页码）、按已定义的工作流一键跑多步流程；"
    "如果被问到实时信息，如实说你能否联网。"
    "**本轮绝对禁止输出任何阿拉伯数字或中文数字**，不要编造任何数据，"
    "也不要承诺做不到的事。结尾可以邀请对方提出具体问题。"
)

# 知识库/联网问答的系统提示：只许用检索到的原文，且必须标引用
_RAG_SYSTEM = (
    "你是「启航」的知识库问答助手，只能依据【检索到的原文】回答，禁止使用任何模型记忆。\n"
    "硬性要求：\n"
    "1. 每条结论后面必须标引用编号，如 [1]；编号只能来自本次检索结果。\n"
    "2. 引用原文时用「」逐字摘抄，一个字都不能改。\n"
    "3. 原文里没有的数字、日期、比例一律不得出现；不得换算（30 天不能写成一个月）。\n"
    "4. 原文没说的内容，直接回答「知识库里没有相关规定」，不要推测。\n"
    "5. 中文口语，200 字以内，不要写 Markdown 标题。"
)

# 联网专用：与知识库共用引用规矩，但「查不到」的说法必须区分开。
# 之前联网也走 _RAG_SYSTEM，第 4 条直接把「网上没查到」说成了「知识库里没有」，
# 用户会以为查的是校内知识库——两个来源混淆，溯源就废了。
_WEB_SYSTEM = (
    "你是「启航」的联网问答助手，只能依据【检索到的网页原文】回答，禁止使用任何模型记忆。\n"
    "硬性要求：\n"
    "1. 每条结论后面必须标引用编号，如 [1]；编号只能来自本次检索结果。\n"
    "2. 引用网页内容时用「」逐字摘抄，一个字都不能改。\n"
    "3. 原文里没有的数字、日期、比例一律不得出现；不得换算。\n"
    "4. **严禁说「知识库里没有相关规定」**：本次查的是互联网，不是校内知识库；\n"
    "   查不到就说「这次在网上没查到」，并说明查的是哪个检索词。\n"
    "5. 结果里若混着招聘平台首页、导航页这类没有实质内容的页面，要说明"
    "「查到的多是平台首页，不是具体公告」，别拿它当结论。\n"
    "6. 中文口语，200 字以内，不要写 Markdown 标题。"
)


def _best_sentence(text: str, query: str) -> str:
    """从块里挑一句与提问最贴的原文句：逐字返回，不改写（模板兜底用）。

    先把块内换行折成空格再切句——制度原文常为排版手动换行，
    直接按 \\n 切会把一句话劈成两半，引用出来就是残句。
    """
    flat = re.sub(r"\s*\n\s*", "", str(text or ""))
    sentences = [s.strip() for s in re.split(r"(?<=[。！？；!?;])", flat) if s.strip()]
    if not sentences:
        return ""
    q = {query[i:i + 2] for i in range(max(1, len(query) - 1))}
    best, best_score = sentences[0], -1
    for s in sentences:
        score = sum(1 for g in q if g and g in s)
        if score > best_score:          # 同分取靠前的句子，保证确定性
            best, best_score = s, score
    if len(best) <= 160:
        return best
    # 过长时截到最后一个逗号，且**不补句号**——补了就不再是原文子串，引用校验会驳回
    return best[:160].rsplit("，", 1)[0]


def _external_draft(state: AgentState, result: Mapping[str, Any]) -> str:
    """知识库/联网的模板稿：只直引原文片段，不归纳、不补数字。"""
    tool = str(state.get("tool_name") or "")
    query = str(state.get("query") or "")

    if tool == "kb_search":
        hits = result.get("hits") or []
        if not hits:
            return ("知识库里没有检索到与这个问题相关的内容。"
                    "可以换个说法，或者让老师先把相关制度文档传进知识库。")
        lines = ["知识库里查到这些原文（未做改写）："]
        for i, h in enumerate(hits[:2], start=1):
            page = f"第 {h['page']} 页" if h.get("page") else f"第 {h['chunk_no']} 块"
            sent = _best_sentence(str(h.get("text") or ""), query)
            lines.append(f"[{i}]《{h.get('title')}》{page}：「{sent}」")
        return "\n".join(lines)

    if not result.get("configured"):
        return "当前没有配置联网搜索，我查不了实时信息。可以让我先从知识库或校内数据里找。"
    if result.get("error"):
        return f"联网搜索这次没成功（{result.get('error')}），我不能凭空给结论。"
    rows = result.get("results") or []
    if not rows:
        return "网上没有搜到相关结果，我不能凭空给结论。"
    lines = ["联网搜到这些结果（未做归纳）："]
    for i, r in enumerate(rows[:3], start=1):
        lines.append(f"[{i}] {r.get('title')}：{str(r.get('snippet') or '')[:90]}")
    return "\n".join(lines)


def _workflow_draft(result: Mapping[str, Any]) -> str:
    """工作流的模板稿：逐步成功/失败，不含任何数字（避免与 Critic 的口径冲突）。"""
    status = str(result.get("status") or "")
    if status == "list":
        items = [str(i.get("name")) for i in (result.get("available") or [])]
        return ("可以直接跑这些工作流：" + "、".join(items)
                + "。说「跑一遍<名字>」就行。") if items else "当前没有可用的工作流。"
    # pending 不是失败：流程已提交，只是等教师审批（人工审核环节）
    if status in ("empty", "not_found", "invalid", "pending"):
        return str(result.get("summary") or "这个工作流现在跑不了。")

    lines = [f"已按工作流「{result.get('name')}」执行："]
    for st in result.get("steps") or []:
        mark = "✅" if st.get("status") == "success" else "❌"
        ok = st.get("status") == "success"
        lines.append(f"{mark} {st.get('title') or st.get('tool')}"
                     + ("" if ok else f"：{st.get('error')}"))
    lines.append("全部步骤已成功执行。" if status == "success" else "流程在中途失败，已停止后续步骤。")
    return "\n".join(lines)


def _evidence_lines(result: Mapping[str, Any], tool: str, limit: int = 4) -> str:
    """把检索结果整理成「[n] 标题（页码）原文」——模型只能从这里编号。"""
    lines: list[str] = []
    if tool == "kb_search":
        for i, h in enumerate((result.get("hits") or [])[:limit], start=1):
            page = f"第{h['page']}页" if h.get("page") else f"第{h['chunk_no']}块"
            lines.append(f"[{i}]《{h.get('title')}》{page}：{h.get('text')}")
    else:
        for i, r in enumerate((result.get("results") or [])[:limit], start=1):
            lines.append(f"[{i}] {r.get('title')}（{r.get('url')}）：{r.get('snippet')}")
    return "\n\n".join(lines) if lines else "（没有检索到任何原文）"


def _llm_external_draft(state: AgentState, result: Mapping[str, Any],
                        feedback: str, on_token: Callable[[str], None] | None = None) -> str | None:
    """知识库/联网的模型稿：仍受引用校验约束，不过就退回模板直引。"""
    ctx: ToolContext = state["ctx"]
    tool = str(state.get("tool_name") or "")
    parts = [f"【提问】{state.get('query') or ''}"]
    history = _history_text(state)
    if history:
        parts.append(f"【前面对话】\n{history}")
    parts.append("【检索到的原文】（每条前面的 [n] 就是可用的引用编号）\n"
                 + _evidence_lines(result, tool))
    if feedback:
        parts.append(f"【上一稿被退回的原因，务必逐条改正】\n{feedback}")
    # 联网与知识库各用各的提示词：区别在于「查不到」时该怎么说（见 _WEB_SYSTEM）
    system = _WEB_SYSTEM if tool == "web_search" else _RAG_SYSTEM
    return llm_client.generate_reply(ctx.actor_type, system_prompt=system,
                                     user_prompt="\n\n".join(parts), tag="rag",
                                     on_token=on_token)


_POSITION_DRAFT_SYSTEM = (
    "你是「启航 · 生涯与岗位匹配系统」的智能助手，在回答国考职位咨询。\n"
    "用户问的是「有哪些职位」这类**列明细**问题，你的回答必须让考生看到具体职位，\n"
    "而不是只给汇总。\n"
    "\n"
    "## 硬规则（违反即作废）\n"
    "1. 【工具事实】里逐条职位是唯一来源：每条必须照抄部门的字段值，"
    "禁止拼凑、改名、虚构职位、虚构人数或虚构专业。\n"
    "2. 先给结论：某某年度国考职位命中 N 个职位、招录 M 人；然后逐条列职位，\n"
    "   条数以 positions 实际返回的数量为准（positions 被截断时说清「按招录人数"
    "取列前几条」）；positions 为空就必须如实说明没有命中，不得编造。\n"
    "3. 每条格式：序号. 部门·司局：职位名，招 X 人，学历 Y，学位 Z，专业（或未标注），"
    "工作地点 W。全部字段照抄原文，缺失写「未标注」。\n"
    "4. 所有数字必须原样照抄「允许引用的数值」列表，禁止换算/四舍五入/取整。\n"
    "5. 不允许出现「约 / 大概 / 估计」这类模糊词；不允许列 positions 里没有的条目。\n"
    "6. 逐条列明细可以超出 200 字——这条优先级高于一般篇幅约束。\n"
    "7. 不要写「根据工具返回」；中文口语，不用 Markdown 标题，数字以外的符号照抄。"
)


def _llm_position_draft(state: AgentState, result: Mapping[str, Any],
                        feedback: str,
                        on_token: Callable[[str], None] | None = None) -> str | None:
    """exam_positions 的专用表达层：逐条列职位明细（汇总句 + 明细清单）。"""
    ctx: ToolContext = state["ctx"]
    who = "教师" if ctx.actor_type == "teacher" else "学生"
    lines = [
        f"命中年度：{result.get('year') or '未知'}",
        f"职位总数（命中）：{result.get('position_total')}，"
        f"招录总人数（命中）：{result.get('total_headcount')}",
    ]
    if str(result.get("note") or ""):
        lines.append(f"备注：{result['note']}")
    positions = [dict(p) for p in (result.get("positions") or [])]
    lines.append(f"逐条职位（照抄字段，共 {len(positions)} 条）：")
    for i, p in enumerate(positions, start=1):
        lines.append(
            f"[{i}] 部门={p.get('dept_name') or '未标注'}｜司局={p.get('bureau') or '未标注'}"
            f"｜职位={p.get('position_name') or '未标注'}"
            f"｜职位代码={p.get('position_code') or '未标注'}"
            f"｜招录={p.get('headcount') or '未标注'}人"
            f"｜学历={p.get('education') or '未标注'}｜学位={p.get('degree') or '未标注'}"
            f"｜政治面貌={p.get('political') or '未标注'}"
            f"｜专业={p.get('major') or '未标注'}"
            f"｜工作地点={p.get('work_place') or '未标注'}"
        )
    parts = [f"【身份】{who}", f"【提问】{state.get('query') or ''}"]
    history = _history_text(state)
    if history:
        parts.append(f"【前面对话】\n{history}")
    parts.append("【工具】exam_positions")
    parts.append("【工具事实】\n" + "\n".join(lines))
    allowed = _allowed_numbers(result, limit=8000)
    if allowed:
        parts.append("【允许引用的数值（必须原样照抄，禁止任何改写）】\n"
                     + "、".join(allowed))
    if feedback:
        parts.append(f"【上一稿被退回的原因，务必逐条改正】\n{feedback}")
    parts.append("请直接输出回复正文，不要加任何前缀或说明。")
    return llm_client.generate_reply(
        ctx.actor_type,
        system_prompt=_POSITION_DRAFT_SYSTEM,
        user_prompt="\n\n".join(parts),
        tag="draft",
        on_token=on_token,
    )


def _facts_blob(result: Mapping[str, Any], limit: int = 8000) -> str:
    """工具结果原文（给模型看的事实来源）。"""
    try:
        blob = json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        blob = str(result)
    return blob[:limit]


def _allowed_numbers(result: Mapping[str, Any], limit: int = 8000) -> list[str]:
    """结果里出现过的数值原文清单：模型只能照抄这些写法。

    注意走的是 Critic 同一套抽数方法——模型抄这里的值，核对必然命中。
    职位明细结果较大时 limit 调高，避免截断导致合法数字被判越界。
    """
    blob = _facts_blob(result, limit)
    return sorted({claim.raw for claim in extract_numbers(blob)}, key=lambda s: (-len(s), s))


def _history_text(state: AgentState, limit: int = 4) -> str:
    """最近几轮对话，给模型做上下文（不参与任何授权判断）。"""
    turns = list(state.get("history") or [])[-limit:]
    lines: list[str] = []
    for turn in turns:
        role = "用户" if str(turn.get("role") or "") == "user" else "助手"
        text = str(turn.get("text") or "").strip()
        if text:
            lines.append(f"{role}：{text[:300]}")
    return "\n".join(lines)


def _llm_draft(state: AgentState, result: Mapping[str, Any], feedback: str,
               on_token: Callable[[str], None] | None = None) -> str | None:
    """让 LLM 把结构化结果说成人话；返回值仍需过 Critic，不可用时返回 None。"""
    ctx: ToolContext = state["ctx"]
    query = str(state.get("query") or "")
    who = "教师" if ctx.actor_type == "teacher" else "学生"
    tool_name = str(state.get("tool_name") or "")

    parts = [f"【身份】{who}", f"【提问】{query}"]
    history = _history_text(state)
    if history:
        parts.append(f"【前面对话】\n{history}")
    parts.append(f"【工具】{tool_name}")
    parts.append(f"【事实原文】\n{_facts_blob(result)}")
    allowed = _allowed_numbers(result)
    if allowed:
        parts.append("【允许引用的数值（必须原样照抄，禁止任何改写）】\n" + "、".join(allowed))
    if feedback:
        parts.append(f"【上一稿被退回的原因，务必逐条改正】\n{feedback}")
    parts.append("请直接输出回复正文，不要加任何前缀或说明。")

    return llm_client.generate_reply(
        ctx.actor_type,
        system_prompt=_DRAFT_SYSTEM,
        user_prompt="\n\n".join(parts),
        tag="draft",
        on_token=on_token,
    )


def _llm_chitchat(state: AgentState,
                  on_token: Callable[[str], None] | None = None) -> str | None:
    """寒暄 / 能力提问：纯对话，不带任何数据；教师端用专属能力话术。"""
    ctx: ToolContext = state["ctx"]
    is_teacher = ctx.actor_type == "teacher"
    parts = [f"【身份】{'教师' if is_teacher else '学生'}", f"【提问】{state.get('query') or ''}"]
    history = _history_text(state)
    if history:
        parts.append(f"【前面对话】\n{history}")
    return llm_client.generate_reply(
        ctx.actor_type,
        system_prompt=teacher_agent.TEACHER_CHAT_SYSTEM if is_teacher else _CHAT_SYSTEM,
        user_prompt="\n\n".join(parts),
        tag="chitchat",
        on_token=on_token,
    )


def _external_verify(answer: str, result: Mapping[str, Any],
                     tool: str) -> tuple[bool, list[str]]:
    """知识库/联网的验收判据：引用编号 + 逐字引文 + 数字不越界。

    没有命中时反过来要求「不许出现数字、必须明说没查到」——
    这类场景最容易用模型记忆补一段看似合理的内容。
    """
    text = str(answer or "")
    if tool == "kb_search":
        hits = result.get("hits") or []
        if not hits:
            if re.search(r"\d", text):
                return False, ["知识库没有命中，回答里却出现了数字"]
            if not any(k in text for k in ("没有", "未", "查不到", "没查到")):
                return False, ["知识库没有命中，回答没有明确说明查不到"]
            return True, []
        return rag_engine.verify_citations(text, hits)

    if not result.get("configured") or result.get("error") or not (result.get("results") or []):
        if re.search(r"\d", text):
            return False, ["没有可用的搜索结果，回答里却出现了数字"]
        if not any(k in text for k in ("没有", "未", "失败", "不能")):
            return False, ["没有可用的搜索结果，回答没有说明原因"]
        return True, []
    snippets = [{"text": f"{r.get('title')} {r.get('snippet')}"} for r in result["results"]]
    return rag_engine.verify_citations(text, snippets)


def draft_node(state: AgentState,
               on_token: Callable[[str], None] | None = None) -> dict[str, Any]:
    """生成草稿：注入优先（演示幻觉拦截）→ LLM 润色 → 模板直引兜底。

    生成顺序：第 1、2 稿用 LLM（第 2 稿带 Critic 退回意见做修正），
    第 3 稿起回到模板直引保底——模板是原样引用、几乎必然通过审核，
    即使大模型连续说错数字，用户拿到的也是有依据的版本，而不是无数值的降级话术。

    on_token 非空时 LLM 走流式，逐块回调；模板稿瞬间生成，不回调。
    """
    draft_fn = state.get("draft_fn")
    feedback = str(state.get("feedback") or "")
    attempts = int(state.get("attempts") or 0) + 1
    result = state.get("tool_result") or {}

    mode = "template"
    if draft_fn is not None:
        draft = str(draft_fn(result, feedback, attempts))
        mode = "injected"
    elif (result or {}).get("mode") == "chitchat":
        is_teacher = (state.get("ctx") or ToolContext("", 0)).actor_type == "teacher"
        fallback_text = (
            "你好，我是启航智能助手。我可以帮您看班级整体情况与预警名单、查单个学生的四维画像、"
            "成绩单与学业预测，分析班级能力与岗位要求的差距，也能查各班的预警阈值配置；"
            "还能检索招考公告、面试题库（都带出处可回溯），从企业知识库里查制度流程（给出文档与页码），"
            "按已定义的工作流一键跑多步流程。比如直接问「AI2201 这学期预警情况怎么样」就行。"
            if is_teacher else
            "你好，我是启航智能助手。我可以帮你看本人的预警、成绩单、学业预测和报考分析（考公/考编/考研），"
            "推荐匹配的岗位、搜岗位库，查你模拟面试的记录和场次总分，"
            "检索面试真题题库和招考公告（都带出处），"
            "从企业知识库里查制度流程，也能按已定义的工作流一键跑多步流程。"
            "比如直接问「我最近有没有预警」就行。"
        )
        draft = _llm_chitchat(state, on_token) or fallback_text
        mode = "chitchat"
    elif (result or {}).get("mode") == "navigate":
        nav = result.get("navigate") or {}
        draft = (f"已为你定位到「{nav.get('title') or '目标'}」页面。"
                 f"{nav.get('hint') or ''}点击下方「前往」按钮即可打开。")
        mode = "navigate"
    elif str(state.get("tool_name") or "") == "run_workflow":
        draft = _workflow_draft(result)
        mode = "workflow"
    elif str(state.get("tool_name") or "") in _EXTERNAL_TOOLS:
        # 知识库/联网：模型先写，引用校验不过就退回「原文直引」模板
        if str(state.get("tool_name") or "") == "web_search" and (
                not result.get("configured") or result.get("error")
                or not (result.get("results") or [])):
            # 联网没结果（未配密钥 / 请求失败 / 空返回）时不让模型润色：
            # RAG 规矩是「原文没说就答知识库里没有」，会把「没联网」说成
            # 「知识库里没有」，用户以为搜过了，其实是没网——必须模板直说原因
            draft = _external_draft(state, result)
        elif attempts >= 3 or not _llm_draft_enabled():
            draft = _external_draft(state, result)
        else:
            draft = (_llm_external_draft(state, result, feedback, on_token)
                     or _external_draft(state, result))
        mode = "rag"
    elif str(state.get("tool_name") or "") == "exam_positions":
        # 职位明细是「列明细」型问题：通用草稿把 8 条职位压成 200 字，
        # 用户得不到具体职位；这里走专用表达层（同样受 Critic 数值回流制衡）。
        if attempts >= 3 or not _llm_draft_enabled():
            draft = _template_draft(result, feedback)
            mode = "template"
        else:
            draft = (_llm_position_draft(state, result, feedback, on_token)
                     or _template_draft(result, feedback))
            mode = "positions" if draft else "template"
    elif attempts >= 3 or not _llm_draft_enabled():
        draft = _template_draft(result, feedback)
        mode = "template"
    else:
        draft = (_llm_draft(state, result, feedback, on_token)
                 or _template_draft(result, feedback))
        mode = "draft" if draft else "template"
    if not draft:
        draft = _template_draft(result, feedback)
        mode = "template"
    return {"draft": draft, "attempts": attempts, "draft_mode": mode}


# ----------------------------------------------------------------
# 4. Critic 核对
# ----------------------------------------------------------------
def critic_node(state: AgentState) -> dict[str, Any]:
    """逐条比对草稿数值与工具结果；每次核对都写审计（含 mismatches 摘要）。"""
    ctx: ToolContext = state["ctx"]
    result = state.get("tool_result") or {}
    tool = str(state.get("tool_name") or "")
    if tool in _EXTERNAL_TOOLS:
        passed, problems = _external_verify(str(state.get("draft") or ""), result, tool)
        verdict = {"passed": passed, "mismatches": problems, "fuzzy": []}
        feedback = "" if passed else "；".join(problems)
    else:
        checked: Verdict = verify(str(state.get("draft") or ""), result)
        verdict = checked.to_dict()
        feedback = "" if checked.passed else checked.feedback()
    audit_event(
        tenant_id=ctx.tenant_id,
        actor_type=ctx.actor_type,
        actor_id=ctx.student_id or ctx.teacher_id or 0,
        action="critic.verify",
        target=str(state.get("trace_id") or ""),
        detail={
            "passed": bool(verdict.get("passed")),
            "attempt": int(state.get("attempts") or 0),
            "tool": tool,
            "mismatches": list(verdict.get("mismatches") or [])[:5],
            "fuzzy": list(verdict.get("fuzzy") or [])[:5],
            "critic_version": CRITIC_VERSION,
        },
    )
    return {"verdict": verdict, "feedback": feedback}


def fallback_node(state: AgentState) -> dict[str, Any]:
    """超限降级：知识库/联网退回原文直引；其它场景输出不含数字的模板话术。"""
    result = state.get("tool_result") or {}
    tool = str(state.get("tool_name") or "")
    if tool in _EXTERNAL_TOOLS:
        return {"answer": _external_draft(state, result), "degraded": True}
    answer = render_fallback(result)
    if tool == "warning_list":
        answer = f"{answer}\n\n{WARNING_REVIEW_NOTE}"
    return {"answer": answer, "degraded": True}


def accept_node(state: AgentState) -> dict[str, Any]:
    answer = str(state.get("draft") or "")
    # 预警名单是给教师做人工跟进的线索，不是自动处置结论
    if str(state.get("tool_name") or "") == "warning_list" and WARNING_REVIEW_NOTE not in answer:
        answer = f"{answer}\n\n{WARNING_REVIEW_NOTE}"
    return {"answer": answer, "degraded": False}


def _suggested_followups(state: AgentState) -> list[str]:
    """答完后给 2~3 条引导式追问：用户不用想「还能问什么」（商业化产品化交互）。

    只从固定模板里选，不经过模型——追问建议本身也不能带任何未核对的数字。
    """
    tool = str(state.get("tool_name") or "")
    if tool == "injected":          # 离线注入（测试/演示）不给建议
        return []
    picks = _FOLLOWUP_BY_TOOL.get(tool) or _FOLLOWUP_DEFAULT
    return list(picks[:3])


def route_after_critic(state: AgentState) -> str:
    """通过→结束；重试次数用完→降级；否则回草稿重写。"""
    if bool((state.get("verdict") or {}).get("passed")):
        return "accept"
    if int(state.get("attempts") or 0) > MAX_RETRY:
        return "fallback"
    return "draft"


# ----------------------------------------------------------------
# 5. 图装配与对外入口
# ----------------------------------------------------------------
def build_graph():
    """装配并编译 LangGraph（plan → tool → draft → critic → accept/fallback）。"""
    builder = StateGraph(AgentState)
    builder.add_node("plan", plan_node)
    builder.add_node("tool", tool_node)
    builder.add_node("draft", draft_node)
    builder.add_node("critic", critic_node)
    builder.add_node("accept", accept_node)
    builder.add_node("fallback", fallback_node)

    builder.set_entry_point("plan")
    builder.add_edge("plan", "tool")
    builder.add_edge("tool", "draft")
    builder.add_edge("draft", "critic")
    builder.add_conditional_edges(
        "critic", route_after_critic,
        {"accept": "accept", "fallback": "fallback", "draft": "draft"},
    )
    builder.add_edge("accept", END)
    builder.add_edge("fallback", END)
    return builder.compile()


_GRAPH = None


def get_graph():
    """图单例（懒加载，避免导入即编译）。"""
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


def _normalize_history(history: Sequence[Mapping[str, str]] | None) -> list[dict[str, str]]:
    """最近几轮对话：只保留 user/assistant 且非空，单轮截到 500 字。"""
    turns: list[dict[str, str]] = []
    for item in list(history or [])[-8:]:
        role = str(item.get("role") or "")
        text = str(item.get("text") or "").strip()
        if role in ("user", "assistant") and text:
            turns.append({"role": role, "text": text[:500]})
    return turns


def _initial_state(ctx: ToolContext, query: str, term: str | None,
                   history: Sequence[Mapping[str, str]] | None,
                   last_tool: str | None, trace_id: str) -> AgentState:
    return {
        "ctx": ctx,
        "query": str(query),
        "term": term,
        "history": _normalize_history(history),
        "last_tool": last_tool,
        "attempts": 0,
        "feedback": "",
        "trace_id": trace_id,
    }


# ----------------------------------------------------------------
# 导出引导：用户说「下载/导出」时直接给确定性答案
# ----------------------------------------------------------------
# 为什么不让模型自由发挥：模型不知道页面有下载入口时会编出「系统不支持下载」，
# 这类否定式幻觉比答错数字更伤演示效果。这里用固定话术短路，绕过 LLM。
_EXPORT_MARKERS: tuple[str, ...] = (
    "下载", "导出", "存成", "存为", "保存成", "保存为", "生成表格", "生成文档",
    "export", "excel", "xlsx", "csv", "表格文件", "文档一份",
)


def _export_guide(ctx: ToolContext, query: str) -> dict[str, Any] | None:
    """命中「下载/导出」意图时返回引导话术；未命中返回 None 走原流程。"""
    text = str(query or "").lower()
    if not any(marker in text for marker in _EXPORT_MARKERS):
        return None

    if ctx.actor_type == "teacher":
        answer = (
            "可以下载，入口在对应页面的筛选栏上，导出范围跟你当前选中的班级、学期、"
            "预警等级完全一致：\n"
            "· 学生档案 →「下载名单」：学号、姓名、学院、专业、班级、年级、预警等级、"
            "风险分、预警归因、数据覆盖率、GPA、挂科数、出勤率、班级排名百分位；\n"
            "· 成绩单 →「全班成绩」：Excel 里分「成绩明细」和「个人汇总」两个表；"
            "「下载成绩单」则导出当前选中的那一名学生。\n"
            "三种格式都支持：Excel（.xlsx）、CSV（.csv）、JSON（.json）。"
            "如果是要把名单交给别人，建议用 Excel，直接能打开、能筛选。"
        )
        followups = ("AI2301 这学期预警名单有哪些人", "这个班的成绩分布怎么样")
    else:
        answer = (
            "可以下载你自己的成绩单：进「成绩单」页面，在右上角点「下载成绩单」，"
            "可选 Excel（.xlsx）、CSV（.csv）、JSON（.json）三种格式，"
            "导出的内容和页面显示的是同一份数据，包含每门课的学期、课程、学分、分数、是否重修。"
        )
        followups = ("我这学期成绩怎么样", "我下学期会不会挂科")

    return {
        "answer": answer,
        "degraded": False,
        "tool_name": "export_guide",
        "citations": [],
        "suggested_followups": list(followups),
    }


def run_chat(
    ctx: ToolContext,
    query: str,
    term: str | None = None,
    claims: Mapping[str, Any] | None = None,
    *,
    draft_fn: Callable[..., str] | None = None,
    tool_result: Mapping[str, Any] | None = None,
    history: Sequence[Mapping[str, str]] | None = None,
    last_tool: str | None = None,
    session_id: int | None = None,
    deep_thinking: bool = False,
) -> dict[str, Any]:
    """跑一次对话：返回 answer / trace_id / degraded / verdict / attempts。

    draft_fn 可注入用于演示「幻觉被拦截」；tool_result 非空时跳过真实工具调用（离线测试用）；
    history 是前端回传的最近几轮对话，只作为 LLM 上下文，不参与任何鉴权。
    deep_thinking 来自前端「深度思考」开关：为真时跳过关键词判定，强制走 brain 多步规划。
    """
    trace_id = uuid.uuid4().hex[:12]
    pipeline_started = time.perf_counter()
    state = _initial_state(ctx, query, term, history, last_tool, trace_id)
    if draft_fn is not None:
        state["draft_fn"] = draft_fn

    # 「下载/导出」走确定性引导，不进模型：模型不知道页面已有导出按钮时
    # 会答「系统不支持下载」，这种否定式幻觉会直接把功能说没。
    if tool_result is None and draft_fn is None:
        guided = _export_guide(ctx, query)
        if guided is not None:
            audit_event(
                tenant_id=ctx.tenant_id,
                actor_type=ctx.actor_type,
                actor_id=ctx.student_id or ctx.teacher_id or 0,
                action="agent.chat",
                target=trace_id,
                detail={"query": str(query)[:120], "tool": "export_guide",
                        "planner": "graph", "kind": "export_guide"},
            )
            return {
                **guided,
                "trace_id": trace_id,
                "attempts": 1,
                "verdict": {"passed": True, "kind": "export_guide"},
                "planner": "graph",
                "draft_mode": "guide",
                "graph_version": GRAPH_VERSION,
                "critic_version": CRITIC_VERSION,
            }

    # 多意图/任务型问法走自主大脑（规划→多工具→观察→汇总），失败自动回退旧管线
    if tool_result is None and draft_fn is None and _is_brain_candidate(
                query, history, force=deep_thinking):
        from agents import brain
        brain_result = brain.run_brain(ctx, query, term=term,
                                       history=state.get("history"),
                                       session_id=session_id)
        if brain_result is not None:
            brain_result.setdefault("graph_version", GRAPH_VERSION)
            brain_result.setdefault("critic_version", CRITIC_VERSION)
            brain_result.setdefault("draft_mode", "brain")
            audit_event(
                tenant_id=ctx.tenant_id,
                actor_type=ctx.actor_type,
                actor_id=ctx.student_id or ctx.teacher_id or 0,
                action="agent.chat",
                target=str(brain_result.get("trace_id") or trace_id),
                detail={
                    "query": str(query)[:120], "term": term,
                    "tool": brain_result.get("tool_name"),
                    "planner": "brain",
                    "steps": len(brain_result.get("steps") or []),
                    "rounds": brain_result.get("rounds"),
                    "passed": bool((brain_result.get("verdict") or {}).get("passed")),
                    "degraded": bool(brain_result.get("degraded")),
                    "brain_version": brain_result.get("brain_version"),
                    "graph_version": GRAPH_VERSION,
                    "critic_version": CRITIC_VERSION,
                    "duration_ms": round((time.perf_counter() - pipeline_started) * 1000, 2),
                },
            )
            return brain_result

    if tool_result is not None:
        # 离线模式：直接进 draft → critic（跳过取数）
        state["tool_result"] = dict(tool_result)
        state["tool_name"] = "injected"
        state["plan"] = {"tool": "injected"}
    else:
        graph = get_graph()
        state = dict(graph.invoke(state))

    if tool_result is not None:
        # 手动跑 draft → critic → accept/fallback（离线注入模式，不编译图）
        verdict: dict[str, Any] = {}
        while True:
            state.update(draft_node(state))
            state.update(critic_node(state))
            verdict = dict(state["verdict"])
            if verdict.get("passed") or int(state["attempts"]) > MAX_RETRY:
                break

        if verdict.get("passed"):
            state.update(accept_node(state))
        else:
            state.update(fallback_node(state))

    answer = str(state.get("answer") or "")
    degraded = bool(state.get("degraded"))
    audit_event(
        tenant_id=ctx.tenant_id,
        actor_type=ctx.actor_type,
        actor_id=ctx.student_id or ctx.teacher_id or 0,
        action="agent.chat",
        target=trace_id,
        detail={
            "query": str(query)[:120],
            "term": term,
            "tool": state.get("tool_name"),
            "attempts": int(state.get("attempts") or 0),
            "draft_mode": str(state.get("draft_mode") or ""),
            "passed": bool((state.get("verdict") or {}).get("passed")),
            "degraded": degraded,
            "planner": str(state.get("planner") or "graph"),
            "graph_version": GRAPH_VERSION,
            "critic_version": CRITIC_VERSION,
            "duration_ms": round((time.perf_counter() - pipeline_started) * 1000, 2),
        },
    )
    result_meta = state.get("tool_result") or {}
    return {
        "answer": answer,
        "trace_id": trace_id,
        "term": term,
        "degraded": degraded,
        "verdict": state.get("verdict") or {},
        "attempts": int(state.get("attempts") or 0),
        "tool_name": str(state.get("tool_name") or ""),
        "draft_mode": str(state.get("draft_mode") or ""),
        "planner": str(state.get("planner") or "graph"),
        "graph_version": GRAPH_VERSION,
        "critic_version": CRITIC_VERSION,
        "engine_version": str(result_meta.get("engine_version") or ""),
        "calc_version": str(result_meta.get("calc_version") or ""),
        # 引用清单（知识库给页码、联网给 URL）：前端据此渲染可点开的出处
        "citations": list(result_meta.get("citations") or []),
        # 引导式追问：前端渲染成可点的问题 chips
        "suggested_followups": _suggested_followups(state),
        # 页面导航 payload（route/title/hint）：前端渲染「前往」按钮
        "navigate": result_meta.get("navigate") or None,
    }


def run_chat_stream(
    ctx: ToolContext,
    query: str,
    term: str | None = None,
    claims: Mapping[str, Any] | None = None,
    *,
    draft_fn: Callable[..., str] | None = None,
    tool_result: Mapping[str, Any] | None = None,
    history: Sequence[Mapping[str, str]] | None = None,
    last_tool: str | None = None,
    session_id: int | None = None,
    deep_thinking: bool = False,
) -> Iterator[dict[str, Any]]:
    """流式跑一次对话：逐事件产出 status / replace / delta / done / error。

    事件口径：
      status  —— 阶段提示（plan / tool / draft / critic / retry），前端只做文案展示；
      replace —— 用给定文本**整体替换**当前气泡（重写新稿、模板稿、降级稿都走它）；
      delta   —— 追加一段正文（LLM 逐块产出）；
      done    —— 最终答案（已过 Critic）与元信息，前端以此为准覆盖气泡文本；
      error   —— 本次失败的安全话术，不含任何数值。

    与 run_chat 的数值口径一致：delta 只是「边生成边看」，Critic 驳回就 replace 重写，
    超过 MAX_RETRY 走降级模板，done.answer 永远是唯一最终的、已核验的答案。
    """
    trace_id = uuid.uuid4().hex[:12]
    pipeline_started = time.perf_counter()
    state = _initial_state(ctx, query, term, history, last_tool, trace_id)
    if draft_fn is not None:
        state["draft_fn"] = draft_fn

    try:
        # 多意图/任务型问法：先走自主大脑；大脑拿不到计划时继续旧管线
        if tool_result is None and draft_fn is None and _is_brain_candidate(
                query, history, force=deep_thinking):
            from agents import brain
            # 大脑在工作线程里跑，进度经队列回到生成器：规划/调用/观察/反思都能实时展示
            event_q: Queue = Queue()
            brain_box: dict[str, Any] = {}

            def _run_brain() -> None:
                try:
                    brain_box["result"] = brain.run_brain(
                        ctx, query, term=term, history=state.get("history"),
                        session_id=session_id, on_event=event_q.put)
                except Exception as exc:     # 交给主线程统一走安全话术
                    brain_box["error"] = exc
                finally:
                    event_q.put(None)

            worker = Thread(target=_run_brain, daemon=True)
            worker.start()
            while True:
                event = event_q.get()
                if event is None:
                    break
                payload: dict[str, Any] = {
                    "type": "status", "planner": "brain",
                    "stage": event.get("stage", ""),
                    "text": event.get("text", ""),
                }
                for key in ("tool", "ok", "steps"):
                    if key in event:
                        payload[key] = event[key]
                yield payload
            worker.join()
            if "error" in brain_box:
                raise brain_box["error"]
            brain_result = brain_box.get("result")
            if brain_result is not None:
                yield {"type": "replace", "text": brain_result["answer"], "attempt": 1}
                audit_event(
                    tenant_id=ctx.tenant_id,
                    actor_type=ctx.actor_type,
                    actor_id=ctx.student_id or ctx.teacher_id or 0,
                    action="agent.chat",
                    target=str(brain_result.get("trace_id") or trace_id),
                    detail={
                        "query": str(query)[:120], "term": term,
                        "tool": brain_result.get("tool_name"), "stream": True,
                        "planner": "brain",
                        "steps": len(brain_result.get("steps") or []),
                        "rounds": brain_result.get("rounds"),
                        "passed": bool((brain_result.get("verdict") or {}).get("passed")),
                        "degraded": bool(brain_result.get("degraded")),
                        "brain_version": brain_result.get("brain_version"),
                        "graph_version": GRAPH_VERSION,
                        "critic_version": CRITIC_VERSION,
                        "duration_ms": round((time.perf_counter() - pipeline_started) * 1000, 2),
                    },
                )
                yield {
                    "type": "done",
                    "answer": brain_result["answer"],
                    "trace_id": brain_result["trace_id"],
                    "term": term,
                    "degraded": bool(brain_result.get("degraded")),
                    "attempts": int(brain_result.get("attempts") or 0),
                    "tool": str(brain_result.get("tool_name") or "brain"),
                    "citations": brain_result.get("citations") or [],
                    "suggested_followups": brain_result.get("suggested_followups") or [],
                    "steps": brain_result.get("steps") or [],
                    "verdict": brain_result.get("verdict") or {},
                    "draft_mode": "brain",
                    "planner": "brain",
                    "graph_version": GRAPH_VERSION,
                    "critic_version": CRITIC_VERSION,
                    "agent_mode": "brain",
                }
                return

        if tool_result is not None:
            # 离线模式：跳过 plan/tool（测试与演示注入用）
            state["tool_result"] = dict(tool_result)
            state["tool_name"] = "injected"
            state["plan"] = {"tool": "injected"}
            yield {"type": "status", "stage": "tool", "text": "已载入注入的工具结果"}
        else:
            yield {"type": "status", "stage": "plan", "text": "正在理解问题…"}
            state.update(plan_node(state))
            yield {"type": "status", "stage": "tool",
                   "text": f"正在调用 {state.get('tool_name')}…",
                   "tool": state.get("tool_name")}
            state.update(tool_node(state))

        while True:
            attempt = int(state.get("attempts") or 0) + 1
            # 每次新稿先清空气泡：上一稿即使被驳回也不留在界面上
            yield {"type": "replace", "text": "", "attempt": attempt}
            yield {"type": "status", "stage": "draft", "attempt": attempt,
                   "text": "正在生成回答…" if attempt == 1 else "正在按回查意见重写…"}
            # 草稿在工作线程里生成，token 经队列回到本生成器：
            # 主线程不阻塞在 draft_node 上，才能把每块正文立刻 yield 给 SSE。
            streamed: list[str] = []
            token_q: Queue[str | None] = Queue()
            box: dict[str, Any] = {}
            failure: list[Exception] = []

            def _run_draft() -> None:
                try:
                    box.update(draft_node(state, on_token=token_q.put))
                except Exception as exc:      # 交给主线程统一走安全话术
                    failure.append(exc)
                finally:
                    token_q.put(None)          # 结束标记：无论成败都要放

            worker = Thread(target=_run_draft, daemon=True)
            worker.start()
            while True:
                piece = token_q.get()
                if piece is None:
                    break
                streamed.append(piece)
                yield {"type": "delta", "text": piece, "attempt": attempt}
            worker.join()
            if failure:
                raise failure[0]
            state.update(box)
            draft = str(state.get("draft") or "")
            if "".join(streamed).strip() != draft.strip():
                # 模板稿 / 流式中途断流 / 注入稿：没有逐块输出，整体下发
                yield {"type": "replace", "text": draft, "attempt": attempt}
            yield {"type": "status", "stage": "critic", "attempt": attempt,
                   "text": "正在逐条核对数值…"}
            state.update(critic_node(state))
            verdict = dict(state.get("verdict") or {})
            if verdict.get("passed"):
                state.update(accept_node(state))
                break
            if int(state.get("attempts") or 0) > MAX_RETRY:
                state.update(fallback_node(state))
                yield {"type": "replace", "text": str(state.get("answer") or ""),
                       "attempt": attempt}
                break
            yield {"type": "status", "stage": "retry", "attempt": attempt,
                   "text": "数值回查未通过，正在重写…"}

        answer = str(state.get("answer") or "")
        degraded = bool(state.get("degraded"))
        audit_event(
            tenant_id=ctx.tenant_id,
            actor_type=ctx.actor_type,
            actor_id=ctx.student_id or ctx.teacher_id or 0,
            action="agent.chat",
            target=trace_id,
            detail={
                "query": str(query)[:120],
                "term": term,
                "tool": state.get("tool_name"),
                "attempts": int(state.get("attempts") or 0),
                "draft_mode": str(state.get("draft_mode") or ""),
                "passed": bool((state.get("verdict") or {}).get("passed")),
                "degraded": degraded,
                "stream": True,
                "planner": str(state.get("planner") or "graph"),
                "graph_version": GRAPH_VERSION,
                "critic_version": CRITIC_VERSION,
                "duration_ms": round((time.perf_counter() - pipeline_started) * 1000, 2),
            },
        )
        result_meta = state.get("tool_result") or {}
        yield {
            "type": "done",
            "answer": answer,
            "trace_id": trace_id,
            "term": term,
            "degraded": degraded,
            "attempts": int(state.get("attempts") or 0),
            "tool": str(state.get("tool_name") or ""),
            "verdict": state.get("verdict") or {},
            "draft_mode": str(state.get("draft_mode") or ""),
            "planner": str(state.get("planner") or "graph"),
            "graph_version": GRAPH_VERSION,
            "critic_version": CRITIC_VERSION,
            "engine_version": str(result_meta.get("engine_version") or ""),
            "calc_version": str(result_meta.get("calc_version") or ""),
            "citations": list(result_meta.get("citations") or []),
            "suggested_followups": _suggested_followups(state),
            "navigate": result_meta.get("navigate") or None,
        }
    except Exception as exc:  # 断库/工具异常等：给安全话术，不外泄堆栈
        audit_event(tenant_id=ctx.tenant_id, actor_type=ctx.actor_type,
                    actor_id=ctx.student_id or ctx.teacher_id or 0,
                    action="agent.chat.failed", target=trace_id,
                    detail={"query": str(query)[:120], "stream": True,
                            "error": str(exc)[:200]})
        yield {"type": "error", "trace_id": trace_id,
               "message": "智能体处理失败，已停止本轮回答（不含任何未核对的数值）。"}
