# tests/test_interview_rubric_fidelity.py
# 本文件钉的是评分保真度契约：好答案必须高于敷衍答案，焦点不能被岗位标签劫持。
# 评分仍由 engine.interview 确定性计算；这里只断言考点覆盖与分差，不为凑分数改实现。

from itertools import combinations

from engine.interview import _RUBRIC_KEYWORDS, rubric_of, score_answer

EV = ["Python", "数据分析", "项目", "校园二手平台", "MySQL"]
SKILLS = ["Python", "SQL", "Excel", "Tableau"]

GOOD_MAJOR = (
    "我学过数据结构、数据库原理和计算机网络，都拿了不错的成绩。"
    "课程设计里用B+树做过索引优化，能自己写SQL排查慢查询。"
)
VAGUE_MAJOR = "掌握Python和SQL，熟悉数据分析，做过课程设计。"
IRRELEVANT = "这个我不太清楚。"

GOOD_STRESS = (
    "您说的确实是我目前的短板，我承认经验不多。"
    "但我做过两个真实上线的项目，其中一次线上事故是我定位并修掉的。"
    "后面我也在补这块，每周复盘一次。"
)
POOR_STRESS = "我觉得我还行吧，没什么压力。"

GOOD_COUNTER = "我想了解这个岗位前三个月的考核标准，以及团队现在最缺的能力是什么。"
NO_QUESTION = "没有问题。"
PERK_QUESTION = "我想了解一下薪资和假期。"

MAJOR_GROUPS = ("掌握", "课程", "实验", "应用")
STRESS_GROUPS = ("承认", "事实", "调整")
COUNTER_GROUPS = ("岗位", "请问", "目前")
FORBIDDEN_SINGLE_CHARS = {"补", "但", "先", "有", "会", "是", "的"}


def _score(qtype: str, skills: list[str], answer: str) -> dict:
    rubric = rubric_of(qtype, skills)
    result = score_answer(answer, rubric, EV)
    assert result is not None
    return result


def test_major_without_skills_not_degenerate():
    """防 major 无技能标签时退化成两个硬词，把同一份好答案打到 0.7 分。"""
    rubric = rubric_of("major", [])
    assert len(rubric["keywords"]) >= 4
    assert rubric["keywords"] != ["课程", "掌握"]
    assert _score("major", [], GOOD_MAJOR)["score"] >= 30


def test_major_good_beats_vague():
    """防带岗位标签时答案焦点被技能词劫持：扎实答案必须高于堆技能的空泛答案。"""
    good = _score("major", SKILLS, GOOD_MAJOR)["score"]
    vague = _score("major", SKILLS, VAGUE_MAJOR)["score"]
    assert good >= vague
    assert good >= 30


def test_major_irrelevant_answer_gets_no_keyword():
    """防无关键词考点时给底分：没答到任何考点必须 keyword_score=0 且总分极低。"""
    result = _score("major", SKILLS, IRRELEVANT)
    assert result["keyword_score"] == 0.0
    assert result["score"] < 10


def test_stress_rewards_acknowledge_and_evidence():
    """防抗压题「承认+证据+调整」三组被敷衍回答混过去。"""
    good = _score("stress", [], GOOD_STRESS)
    poor = _score("stress", [], POOR_STRESS)
    assert good["keyword_score"] >= 20
    assert good["score"] >= 40
    assert poor["keyword_score"] <= 10
    assert good["score"] > poor["score"] + 15


def test_counter_rewards_real_question():
    """防反问题默认给底分：问岗位实质要得分，「没有问题」和只问待遇要低分。"""
    good = _score("counter", [], GOOD_COUNTER)
    silent = _score("counter", [], NO_QUESTION)
    perk = _score("counter", [], PERK_QUESTION)
    assert good["keyword_score"] >= 20
    assert good["score"] >= 30
    assert silent["score"] <= 10
    assert perk["keyword_score"] < good["keyword_score"]


def test_keyword_groups_no_cross_substring():
    """防一个词同时命中两个考点造成重复计分（组内同义词不算跨组）。

    直接读引擎里的真实分组，不抄一份字面量——否则引擎改了词表、测试仍绿，
    断言就失去意义。跨题型不必互斥：同义词展开按 rubric.type 作用域生效。
    """
    for qtype, expect_groups in (("major", 4), ("stress", 3), ("counter", 3)):
        groups = _RUBRIC_KEYWORDS[qtype]
        assert len(groups) == expect_groups, f"{qtype} 考点组数变了：{len(groups)}"
        firsts = [g[0] for g in groups]
        assert tuple(firsts) == (MAJOR_GROUPS, STRESS_GROUPS, COUNTER_GROUPS)[
            ("major", "stress", "counter").index(qtype)
        ], f"{qtype} 考点首词偏离契约：{firsts}"
        for a, b in combinations(firsts, 2):
            assert a not in b and b not in a, f"{qtype} 首词互为子串：{a} / {b}"
        for g in groups:
            # 每组至少 3 个表达，否则同义扩展退化成硬匹配
            assert len(g) >= 3, f"{qtype} 的「{g[0]}」组同义词不足 3 个"
            for word in g:
                assert word not in FORBIDDEN_SINGLE_CHARS, f"{qtype} 出现泛字：{word}"


def test_no_collapse_between_absent_and_present_skills():
    """防同一份好答案在「无技能」和「有技能」两组 rubric 之间分数崩塌。"""
    without = _score("major", [], GOOD_MAJOR)["score"]
    with_skills = _score("major", SKILLS, GOOD_MAJOR)["score"]
    assert abs(without - with_skills) <= 12
