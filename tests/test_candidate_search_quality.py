# tests/test_candidate_search_quality.py
# 职责：企业端「按岗找人」质量门禁——排序相关性证明、种子数据 E2E 通道守卫、
#       解析器负向泄漏缺陷证明（strict xfail：用例先行，引擎修复后自动转正）。
# 说明：全部离线（不连 MySQL、不调 LLM）；复用 test_enterprise_contract.py 的
#       _QueueConnection 形状与引擎纯函数。准确性断言全部由 RECOMMEND_WEIGHTS
#       数学预判（权重 0.35/0.25/0.30/0.10），不是“现状恰好如此”的偶然断言。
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

_ENT = ToolContext(actor_type="enterprise", tenant_id=1000, enterprise_id=3)


def _client_with(ctx: ToolContext | None):
    app = create_app()
    if ctx is not None:
        app.dependency_overrides[get_current_ctx] = lambda: ctx
    return TestClient(app)


# ----------------------------------------------------------------
# 工具：候选人构造（画像 gpa 键承载百分制平均分，契约 §6）
# ----------------------------------------------------------------
def _stu(no, major, skills, avg, dirs=None, key="", grant_level="profile"):
    return {
        "student_no": no, "name": "学" + no, "full_name": "学" + no,
        "candidate_key": key or ("K" + no), "grant_level": grant_level,
        "college": "信息学院", "major": major, "grade": "大三",
        "gpa": avg, "skills": skills, "directions": dirs or [],
        "abilities": None,
    }


def _by_key(ranked, key):
    return {i["candidate_key"]: i for i in ranked["items"]}[key]


# ----------------------------------------------------------------
# 一、排序相关性（铁律 1：数值全部来自 score_job，权重数学可预判）
# ----------------------------------------------------------------
def test_rank_prioritizes_matched_major_over_higher_score_unrelated():
    """对口专业 92 分必须排在不对口专业 88 分之前：major_match(权重 0.35) 不是摆设。

    口径 P：major 数据科学与大数据技术 ∈ DIR_MAJORS[数据] → 1.0，gpa_gate=92/85 上限 1.0
    口径 H：major 电子商务不对口数据 → 0.0，gpa_gate=88/85 → 1.0
    数学：P = 0.35+0.25+0.075 = 0.675 > H = 0.25 = 0.25
    若 major 维度失效（恒 0 或恒 1），排序反转或并列，本用例即失败。
    """
    jd = cs.parse_jd("数据分析师：熟悉 SQL 与 Python 数据分析，平均分 85")
    ranked = cs.rank_candidates(jd, [
        _stu("H", "电子商务", ["SQL"], 88),
        _stu("P", "数据科学与大数据技术", ["SQL", "Python"], 92),
    ], top_n=10)
    assert [i["candidate_key"] for i in ranked["items"]] == ["KP", "KH"]
    p, h = _by_key(ranked, "KP"), _by_key(ranked, "KH")
    assert p["dims"]["major_match"] == 1.0
    assert h["dims"]["major_match"] == 0.0
    assert p["final_score"] > h["final_score"]


def test_rank_same_direction_higher_avg_beats_lower_avg():
    """同方向下百分制门槛分差必须进入 gpa_gate：87/90 需排在 60/90 之前。

    gpa_gate = clamp(avg/gate, 0, 1)：0.9667 vs 0.6667，权重 0.25 →
    总分差 ≈ 0.075，远大于四位小数舍入，不是撞出来的顺序。
    """
    jd = cs.parse_jd("数据分析师：熟悉 SQL，平均分 90")
    ranked = cs.rank_candidates(jd, [
        _stu("L", "软件工程", ["SQL"], 60),
        _stu("M", "软件工程", ["SQL"], 87),
    ], top_n=10)
    assert [i["candidate_key"] for i in ranked["items"]] == ["KM", "KL"]
    assert _by_key(ranked, "KM")["dims"]["gpa_gate"] == pytest.approx(87 / 90, abs=1e-4)
    assert _by_key(ranked, "KL")["dims"]["gpa_gate"] == pytest.approx(60 / 90, abs=1e-4)


def test_rank_tiebreak_by_candidate_key_is_stable():
    """同分不随机：排序键 (-final_score, candidate_key) 必须可复现。

    三名同分候选按 key 升序；打乱输入顺序，输出顺序必须一致。
    若 tiebreak 丢失，乱序输入即暴露。
    """
    jd = cs.parse_jd("数据分析师：熟悉 SQL")
    pool = [_stu("S7", "统计学", ["SQL"], 88),
            _stu("S2", "统计学", ["SQL"], 88),
            _stu("S5", "统计学", ["SQL"], 88)]
    a = [i["candidate_key"] for i in cs.rank_candidates(jd, pool, top_n=10)["items"]]
    b = [i["candidate_key"] for i in cs.rank_candidates(jd, list(reversed(pool)), top_n=10)["items"]]
    assert a == b == ["KS2", "KS5", "KS7"]


# ----------------------------------------------------------------
# 二、种子数据 E2E 通道（scripts/seed_enterprise_demo.py 口径；离线 mock 数据层）
# ----------------------------------------------------------------
class _QueueCursor:
    """按 execute 次序弹出预置答案（与 test_enterprise_contract 同形状）。"""

    def __init__(self, answers):
        self.answers = answers
        self.executed = []
        self.current = []
        self.lastrowid = 0

    def execute(self, sql, params=()):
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
    def __init__(self, answers):
        self.cursor_object = _QueueCursor(answers)
        self.committed = False
        self.closed = False

    def cursor(self):
        return self.cursor_object

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        self.closed = True


def _job_row(jd_text):
    return {"job_id": 5, "title": "数据分析师（演示岗位）", "status": "open",
            "parsed_jd": cs.parse_jd(jd_text), "created_at": None}


def _grant_row(no, key):
    return {"grant_id": 11, "candidate_key": key, "grant_level": "contact",
            "school_tenant_id": 1, "student_no": no, "full_name": "学" + no,
            "college": "信息学院", "major": "数据科学与大数据技术", "grade": "大三"}


def _patch_demo(monkeypatch, grant_rows, profiles, job_answers):
    """按种子口径 mock 全链路：岗位行 → 授权池 → 画像 → 学期 → 审计。"""
    conn = _QueueConnection(job_answers)
    monkeypatch.setattr(enterprise, "_conn", lambda: conn)
    monkeypatch.setattr(cs, "authorized_pool", lambda tenant_id: grant_rows)
    monkeypatch.setattr(recommend, "load_student",
                        lambda tenant_id, student_no, term: profiles[student_no])
    monkeypatch.setattr(enterprise, "_latest_term", lambda ids: "2025-2026-1")
    monkeypatch.setattr(enterprise, "_audit", lambda *a, **k: None)
    return conn


def test_seed_job_a_ranks_data_student_above_backend_only(monkeypatch):
    """种子岗位A（数据分析师 JD）E2E：数科+SQL+Python 画像必须排在纯后端画像之前。

    通道断言（channel proof）：若种子岗位行/授权池/画像任一环节与路由断链
    （如 job_id 路径漏读 parsed_jd），本用例报 4xx/断键，而不是静默通过。
    相关性断言：K1（数科对口 + Python 命中）> K2（软件工程同属数据对口，
    纯 Java/Spring 后端画像无技能命中）。两者都给方向数据（K1 数据分析、K2 前端，
    对「数据」方向均判不相关），保证兴趣维完备度对齐后比证据质量。
    注：SQL 不在方向词典（第五节 xfail），故 K1 的 SQL 不计分，覆盖差由 Python 给出。
    """
    jd_a = ("岗位名称：数据分析师\n"
            "岗位职责：\n"
            "1. 基于业务数据完成日常报表与专题分析，输出结论与建议；\n"
            "2. 参与用户行为数据的清洗、建模与可视化；\n"
            "3. 与产品、运营协作，把数据洞察落地为业务动作。\n"
            "任职要求：\n"
            "1. 本科及以上学历，统计学、数据科学、计算机相关专业优先；\n"
            "2. 熟悉 SQL 与 Python 数据分析，了解常用可视化方法；\n"
            "3. 具备良好的沟通表达与逻辑思维能力。")
    grants = [_grant_row("AI20230004", "K1"), _grant_row("AI20230006", "K2")]
    profiles = {
        "AI20230004": _stu("AI20230004", "数据科学与大数据技术",
                           ["SQL", "Python"], 92, ["数据分析"]),
        "AI20230006": _stu("AI20230006", "软件工程",
                           ["Java程序设计", "Spring"], 88, ["前端"]),
    }
    _patch_demo(monkeypatch, grants, profiles, [[_job_row(jd_a)]])
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search", json={"job_id": 5, "top_n": 10})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["job_id"] == 5 and body["candidate_cnt"] == 2
    keys = [i["candidate_key"] for i in body["items"]]
    assert keys == ["K1", "K2"]
    assert body["items"][0]["dims"]["major_match"] == 1.0
    assert body["items"][0]["dims"]["skill_cover"] > body["items"][1]["dims"]["skill_cover"]


def test_seed_job_b_backend_jd_ranks_backend_first(monkeypatch):
    """种子岗位B（Python 后端 JD）E2E：后端对口画像排在数科画像之前（跨方向不串）。

    软件工程 ∈ DIR_MAJORS[后端] → major_match 1.0；数据科学与大数据技术不在其中 → 0.0。
    """
    jd_b = ("岗位名称：Python 后端开发工程师\n"
            "岗位职责：\n"
            "1. 参与公司服务端功能的设计与开发；\n"
            "2. 编写接口文档与单元测试，保障服务稳定性。\n"
            "任职要求：\n"
            "1. 本科及以上学历，计算机相关专业；\n"
            "2. 掌握 Python，了解 Web 框架与数据库基本操作；\n"
            "3. 有学习意愿与团队协作意识。")
    grants = [_grant_row("AI20230004", "K1"), _grant_row("AI20230006", "K2")]
    profiles = {
        "AI20230004": _stu("AI20230004", "数据科学与大数据技术",
                           ["SQL", "Python"], 92, ["数据分析"]),
        "AI20230006": _stu("AI20230006", "软件工程",
                           ["Java程序设计", "数据库原理与应用"], 88),
    }
    _patch_demo(monkeypatch, grants, profiles, [[_job_row(jd_b)]])
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search", json={"job_id": 5, "top_n": 10})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["items"][0]["candidate_key"] == "K2"
    assert body["items"][0]["dims"]["major_match"] == 1.0


def test_search_jd_text_path_persists_nothing_and_audits(monkeypatch):
    """jd_text 路径 E2E：不查企业岗位表、不落库；审计记录 candidate_cnt 与引擎版本一致。

    若 jd_text 通道意外触达岗位表/写路径，executed 记录即暴露多余 SQL。
    """
    grants = [_grant_row("AI20230004", "K1")]
    profiles = {"AI20230004": _stu("AI20230004", "数据科学与大数据技术",
                                   ["SQL", "Python"], 92)}
    conn = _patch_demo(monkeypatch, grants, profiles, [])
    audits = []
    monkeypatch.setattr(enterprise, "_audit",
                        lambda ctx, req, action, **k: audits.append((action, k)))
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search",
        json={"jd_text": "数据分析师：熟悉 SQL 与 Python 数据分析", "top_n": 5})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["job_id"] is None and body["term"] == "2025-2026-1"
    assert body["engine_version"] == cs.CANDIDATE_SEARCH_VERSION
    assert body["score_engine"] == recommend.RECOMMEND_ENGINE_VERSION
    assert body["candidate_cnt"] == 1
    assert body["items"][0]["contact_allowed"] is True  # grant_level=contact
    assert conn.cursor_object.executed == []  # jd_text 路径全程不触库
    assert audits and audits[-1][0] == "enterprise.candidates.search"
    assert audits[-1][1]["detail"]["candidate_cnt"] == 1


def test_search_filters_major_and_skill_tags(monkeypatch):
    """附加筛选真过滤：major 精确匹配 + skill_tags 全命中，否则查无如实报。

    skill_tags=["Python","Scala"] 时 K1 的 Python 命中但 Scala 不命中 →
    cover<1.0 被过滤；候选全被筛选过滤（非空池）时 note 必须是
    「未找到符合筛选条件的候选人」，不得拿空池话术「该企业暂无有效授权候选人」掩盖。
    """
    grants = [_grant_row("AI20230004", "K1"), _grant_row("AI20230006", "K2")]
    profiles = {
        "AI20230004": _stu("AI20230004", "数据科学与大数据技术", ["SQL", "Python"], 92),
        "AI20230006": _stu("AI20230006", "软件工程", ["Java程序设计"], 88),
    }
    _patch_demo(monkeypatch, grants, profiles, [])
    resp = _client_with(_ENT).post(
        "/enterprise/candidates/search",
        json={"jd_text": "数据分析师：熟悉 SQL",
              "major": "数据科学与大数据技术", "skill_tags": ["Python"], "top_n": 10})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [i["candidate_key"] for i in body["items"]] == ["K1"]
    assert body["candidate_cnt"] == 1
    assert body["note"] == "候选人排名已生成"
    # 反向：条件过严全军覆没时必须如实报，不得拿空池话术掩盖
    resp2 = _client_with(_ENT).post(
        "/enterprise/candidates/search",
        json={"jd_text": "数据分析师：熟悉 SQL",
              "major": "数据科学与大数据技术", "skill_tags": ["Python", "Scala"],
              "top_n": 10})
    assert resp2.status_code == 200, resp2.text
    body2 = resp2.json()
    assert body2["items"] == [] and body2["candidate_cnt"] == 0
    assert body2["note"] == "未找到符合筛选条件的候选人"


# ----------------------------------------------------------------
# 三、解析器负向泄漏（strict xfail：缺陷证明用例，修复后自动转正）
# ----------------------------------------------------------------
@pytest.mark.xfail(reason="泛化词「数据」经「数据库」泄漏进 skill_tags：后端 JD 的技能覆盖 "
                         "虚增、种子岗位B(掌握Python/了解Web框架与数据库)据此高估数据技能",
                   strict=True)
def test_xfail_jd_skill_tags_do_not_leak_substring_words():
    """「数据库」命中泛化词「数据」→ skill_tags 泄漏；这是确定性规则缺陷，不是巧合。"""
    spec = cs.parse_jd("后端开发：掌握 Python，了解 Web 框架与数据库基本操作")
    assert "数据" not in spec["skill_tags"], spec["skill_tags"]


@pytest.mark.xfail(reason="JD 负向表述（「非数据分析方向」「数据分析经验优先」）按正向命中 "
                         "方向词：解析器无条件做否定语义处理",
                   strict=True)
def test_xfail_jd_negation_does_not_become_direction():
    spec = cs.parse_jd("数据产品经理：负责数据看板建设，非数据分析方向")
    assert spec["direction"] != "数据", (spec["direction"], spec["skill_tags"])


@pytest.mark.xfail(reason="百分制门槛未进入 major 判定：数据方向对口专业不含会计学，"
                         "会计学均分 95 对「数据分析师，平均分 85」JD 判 major_match=0，"
                         "总分反而低于对口专业均分 60 的候选人（门槛不兜底能力外信号）",
                   strict=True)
def test_xfail_academic_gate_alone_cannot_outweigh_major_zero():
    jd = cs.parse_jd("数据分析师：熟悉 SQL，平均分 85")
    ranked = cs.rank_candidates(jd, [
        _stu("L", "软件工程", ["SQL"], 60),
        _stu("I", "会计学", ["SQL"], 95),
    ], top_n=10)
    assert _by_key(ranked, "KI")["final_score"] > _by_key(ranked, "KL")["final_score"]


@pytest.mark.xfail(reason="无技能词 JD 落到兜底方向「其他」，而 DIR_MAJORS 无该键："
                         "学历门槛在引擎里无对应判定维度（仅解析展示），"
                         "岗位B「本科学历」对跨专业候选人无任何区分作用",
                   strict=True)
def test_xfail_education_requirement_has_no_scoring_dim():
    spec = cs.parse_jd("岗位名称：储备工程师。要求：本科学历，学习能力强，能接受轮岗。")
    assert spec["direction"] in recommend.DIR_MAJORS, spec["direction"]


@pytest.mark.xfail(reason="种子岗位A JD 明写「熟悉 SQL」，但 SQL 不在 direction_keywords "
                         "词典：真实具备 SQL 技能的候选人在数据分析师岗上不得任何技能分，"
                         "JD 显式要求被解析器静默丢弃",
                   strict=True)
def test_xfail_explicit_sql_requirement_is_recognized():
    spec = cs.parse_jd("数据分析师：熟悉 SQL 与 Python 数据分析")
    tags_lower = {str(t).lower() for t in spec["skill_tags"]}
    assert "sql" in tags_lower, spec["skill_tags"]
