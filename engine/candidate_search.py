# engine/candidate_search.py
# 职责：企业端「按岗找人」确定性底座——JD 规则解析 + 候选人反向排名（HR 视角三段式）
# 依赖：engine.recommend.score_job（唯一数值真相源）、engine.job_search（分词口径）、rules/direction_keywords.json
# 说明：
#   1) 与 recommend.py 是同一套打分的反向用法：那边「学生→岗位」，这边「JD→学生」。
#      分数、维度、命中/缺口/建议全部由 score_job 计算，本模块只做 JD 解析与结果重组，
#      绝不生成或修改任何数值（铁律 1）。
#   2) parse_jd 是纯规则匹配（关键词表 + 正则），不调模型；查不到就返回空，绝不硬凑（铁律 1/3）。
#   3) 取数全部按 tenant_id 过滤（铁律 3）；身份由路由层从 JWT 注入（铁律 2）。

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from engine import recommend
from engine.job_search import load_directions, parse_keywords

CANDIDATE_SEARCH_VERSION = "candidate-search-v1"

_字典路径 = Path(__file__).resolve().parents[1] / "rules" / "direction_keywords.json"
_GPA_正则 = re.compile(r"(?:绩点|gpa)\s*[:：]?\s*([0-4](?:\.\d+)?)", re.I)
_学历序列 = ("博士", "硕士", "研究生", "本科", "大专", "专科")


# ----------------------------------------------------------------
# 一、JD 规则解析（纯函数：文本 → 结构化岗位要求，不调模型）
# ----------------------------------------------------------------
def parse_jd(jd_text: str) -> dict[str, Any]:
    """从 JD 文本里确定性地抽取技能要求、方向、学历、绩点门槛。

    技能/方向来自规则词典的子串命中（命中即证据，未命中即空），
    绩点来自正则，学历来自固定词表。任何字段查不到都是空/None，不用模型猜。
    """
    text = str(jd_text or "").strip()
    low = text.lower()

    directions = load_directions(_字典路径)
    skill_hits: list[str] = []
    direction_score: dict[str, int] = {}
    for d in directions:
        name = str(d.get("name") or "")
        hit_count = 0
        for kw in d.get("keywords") or []:
            kw = str(kw).strip()
            if kw and kw.lower() in low and kw not in skill_hits:
                skill_hits.append(kw)
                hit_count += 1
        if hit_count:
            direction_score[name] = direction_score.get(name, 0) + hit_count

    direction = ""
    if direction_score:
        direction = sorted(direction_score.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    # 兜底：词典没命中时用 recommend 自带的方向判定（也是规则版）
    if not direction and text:
        direction = recommend.direction_of(text)

    gpa_match = _GPA_正则.search(low)
    min_gpa = float(gpa_match.group(1)) if gpa_match else 0.0

    education = ""
    for edu in _学历序列:
        if edu in text:
            education = edu
            break

    return {
        "title": "",
        "direction": direction,
        "skill_tags": skill_hits,
        "education": education,
        "min_gpa": min_gpa,
        "jd_keywords": parse_keywords(text),
        "engine_version": CANDIDATE_SEARCH_VERSION,
    }


# ----------------------------------------------------------------
# 二、候选人反向排名（数值全部来自 score_job）
# ----------------------------------------------------------------
def _虚拟岗位(jd: Mapping[str, Any]) -> dict[str, Any]:
    """把 JD 解析结果拼成 score_job 需要的 job 结构；缺失即空/None，不编造。"""
    return {
        "id": 0,
        "title": str(jd.get("title") or "企业岗位"),
        "company": str(jd.get("company") or ""),
        "city": str(jd.get("city") or ""),
        "salary_min": jd.get("salary_min"),
        "salary_max": jd.get("salary_max"),
        "education": str(jd.get("education") or ""),
        "exp_min": jd.get("exp_min"),
        "direction": str(jd.get("direction") or ""),
        "skill_tags": list(jd.get("skill_tags") or []),
        "min_gpa": jd.get("min_gpa") or 0.0,
    }


def rank_candidates(
    jd: Mapping[str, Any],
    students: Sequence[Mapping[str, Any]],
    top_n: int = 20,
) -> dict[str, Any]:
    """给一份 JD 排候选人：逐个用 score_job 打分，三段式理由原样引用引擎结果。

    score_job 的 hit_items/gap_items/action_items/advice 均为确定性引擎产出，
    其中的数字（技能覆盖 x/y、均分差距等）都由引擎算好，本函数只搬运不改写（铁律 1）。
    """
    job = _虚拟岗位(jd)
    scored: list[dict[str, Any]] = []
    for s in students:
        result = recommend.score_job(s, job)
        scored.append({
            "student_no": str(s.get("student_no") or ""),
            "name": str(s.get("name") or ""),
            "major": str(s.get("major") or ""),
            "gpa": result.get("gpa") if "gpa" in result else s.get("gpa"),
            "final_score": result["final_score"],
            "dims": result["dims"],
            "命中": result["hit_items"],
            "缺口": result["gap_items"],
            "建议": result["action_items"] + ([result["advice"]] if result.get("advice") else []),
            "cold_start": result["cold_start"],
        })
    scored.sort(key=lambda x: (-x["final_score"], x["student_no"]))
    items = scored[: max(1, int(top_n))]
    note = "未找到符合检索条件的候选人" if not items else "候选人排名已生成"
    return {
        "jd": {
            "direction": job["direction"],
            "skill_tags": job["skill_tags"],
            "education": job["education"],
            "min_gpa": job["min_gpa"],
        },
        "engine_version": CANDIDATE_SEARCH_VERSION,
        "score_engine": recommend.RECOMMEND_ENGINE_VERSION,
        "candidate_cnt": len(scored),
        "items": items,
        "note": note,
    }
