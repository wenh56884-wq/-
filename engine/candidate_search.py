# engine/candidate_search.py
# 职责：企业端「按岗找人」确定性底座——JD 规则解析 + 授权候选人池读取 + 反向排名
# 依赖：engine.recommend（score_job 唯一数值真相源）、engine.job_search（分词口径）、rules/direction_keywords.json
# 说明：
#   1) 与 recommend.py 是同一套打分的反向用法：那边「学生→岗位」，这边「JD→学生」。
#      分数、维度、命中/缺口/建议全部由 score_job 计算，本模块只做解析、授权过滤与结果
#      重组，绝不生成或修改任何数值（铁律 1，契约 §9）。
#   2) parse_jd 是纯规则匹配（关键词表 + 正则），不调模型；查不到就返回 None/空，
#      绝不硬凑（铁律 1/3）；口径问题写进 warnings，不静默吞掉（契约 §5.2/§6）。
#   3) 企业候选人池唯一来源是 候选人授权 表（契约 §1/§7.3）：authorized_pool 按
#      企业租户（JWT）过滤；调用方必须先取授权池、再读画像、最后进 rank_candidates，
#      顺序不得调换（契约 §3）。
#   4) 对外输出不含 学号/姓名/手机/邮箱：candidate_key 是不透明令牌、display_name
#      已脱敏；百分制平均分对外命名 academic_score，引擎内部沿用 gpa 键（契约 §6）。
#   5) MySQL 故障不吞：authorized_pool 的连接/查询异常原样抛出，由路由层转 5xx（门禁 §2）。

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from engine import recommend
from engine.job_search import load_directions, parse_keywords
from engine.rules import to_float

CANDIDATE_SEARCH_VERSION = "candidate-search-v2"

_字典路径 = Path(__file__).resolve().parents[1] / "rules" / "direction_keywords.json"
# 绩点门槛（0–4）：数字后不得紧跟数字，避免「绩点排名前10」被误配成 1.0
_GPA_正则 = re.compile(r"(?:绩点|gpa)[^0-9]{0,4}?([0-4](?:\.\d+)?)(?!\d)", re.I)
# 百分制分数门槛：平均分/平均成绩/均分/成绩 + 8 字内衔接词 + 0–100 数值。
# 衔接词负向排除「绩点/gpa/排名/名次/第」，防止「成绩绩点 3.2」「成绩排名前10%」误配。
_分数门槛_正则 = re.compile(
    r"(?:平均分|平均成绩|均分|成绩)(?:(?!(?:绩点|gpa|排名|名次|第))[^0-9]){0,8}?"
    r"(\d{1,3}(?:\.\d+)?)(?!\d)\s*分?",
    re.I,
)
_学历序列 = ("博士", "硕士", "研究生", "本科", "大专", "专科")
# 授权池单次读取上限：按授权编号升序确定性截断，避免超大批量拖垮响应
_MAX_POOL = 500

# 有效授权查询（db/enterprise_b2b.sql 文末模板原样落地；参数全部来自 JWT，契约 §7.3）
_授权池_SQL = (
    "SELECT g.`编号` AS grant_id, g.`候选人键` AS candidate_key, "
    "       g.`授权级别` AS grant_level, g.`学校租户编号` AS school_tenant_id, "
    "       s.`编号` AS student_ref, s.`学号` AS student_no, "
    "       s.`姓名` AS full_name, s.`学院` AS college, "
    "       s.`专业` AS major, s.`年级` AS grade "
    "FROM `候选人授权` g "
    "JOIN `学生` s ON s.`编号` = g.`学生编号` AND s.`租户编号` = g.`学校租户编号` "
    "WHERE g.`企业租户编号` = %s AND g.`状态` = 'active' "
    "  AND (g.`到期时间` IS NULL OR g.`到期时间` > NOW()) "
    "ORDER BY g.`编号` LIMIT %s"
)


# ----------------------------------------------------------------
# 一、JD 规则解析（纯函数：文本 → 结构化岗位要求，不调模型）
# ----------------------------------------------------------------
def parse_jd(jd_text: str) -> dict[str, Any]:
    """从 JD 文本里确定性地抽取技能、方向、学历与成绩门槛（契约 §5.2）。

    「平均分 80」→ min_academic_score（百分制）；「绩点 3.2」→ min_gpa（0–4，仅展示）。
    两类门槛口径不同、禁止互相换算（契约 §6）；查不到就是 None，不用模型猜。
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

    warnings: list[str] = []
    min_academic_score: float | None = None
    score_match = _分数门槛_正则.search(text)
    if score_match:
        value = float(score_match.group(1))
        if 0 < value <= 100:
            min_academic_score = value
        else:
            warnings.append(f"JD 中解析到分数 {value:g}，超出百分制 0–100 范围，未采信")

    min_gpa: float | None = None
    gpa_match = _GPA_正则.search(low)
    if gpa_match:
        min_gpa = float(gpa_match.group(1))
        warnings.append(
            f"JD 含绩点门槛 {min_gpa:g}：学生画像暂无同口径绩点数据，"
            "绩点门槛仅展示、不参与匹配评分"
        )
        if min_academic_score is not None:
            warnings.append("JD 同时含百分制分数与绩点门槛，两者口径不同、不可直接比较")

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
        "min_academic_score": min_academic_score,
        "min_gpa": min_gpa,
        "jd_keywords": parse_keywords(text),
        "engine_version": CANDIDATE_SEARCH_VERSION,
        "warnings": warnings,
    }


# ----------------------------------------------------------------
# 二、授权候选人池读取（先授权过滤，再读画像，顺序不得调换，契约 §3）
# ----------------------------------------------------------------
def authorized_pool(enterprise_tenant_id: int) -> list[dict[str, Any]]:
    """读取企业租户的全部有效授权候选人（db/enterprise_b2b.sql 文末模板口径）。

    - 有效授权 = 状态='active' 且（到期时间为空或未到期）；撤销/过期即时出池；
    - JOIN 学生时同时校验 学生编号 + 学校租户编号 双归属，授权行指向他校学生即不可见；
    - student_ref / student_no / full_name 仅供内部画像读取与脱敏，永不返回企业侧；
    - MySQL 故障不吞：连接或查询异常原样抛出，由路由层转 5xx（门禁 §2）。
    """
    conn = recommend._connect()
    try:
        with conn.cursor() as cur:
            cur.execute(_授权池_SQL, (int(enterprise_tenant_id), _MAX_POOL))
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    return rows


def load_profiles(
    pool: Sequence[Mapping[str, Any]], term: str
) -> dict[tuple[int, str], dict[str, Any]]:
    """按学校租户分组批量读取授权候选人画像，返回 (学校租户, 学号) → 画像。

    同一企业可授权多个学校租户，故先按授权行上的学校租户分组，再对每个租户
    一次性调用 recommend.load_students 批量取数；不逐人调用 load_student，
    避免 300 人检索形成 N+1 SQL。画像缺失的学生由调用方按既有口径跳过。
    """
    nos_by_tenant: dict[int, list[str]] = {}
    for grant in pool:
        tenant_id = int(grant.get("school_tenant_id") or 0)
        student_no = str(grant.get("student_no") or "")
        if tenant_id and student_no:
            nos_by_tenant.setdefault(tenant_id, []).append(student_no)

    profiles: dict[tuple[int, str], dict[str, Any]] = {}
    for tenant_id, student_nos in nos_by_tenant.items():
        loaded = recommend.load_students(tenant_id, student_nos, term)
        if isinstance(loaded, Mapping):
            for student_no, profile in loaded.items():
                profiles[(tenant_id, str(student_no))] = dict(profile)
        else:
            for profile in loaded or []:
                student_no = str(profile.get("student_no") or "")
                if student_no:
                    profiles[(tenant_id, student_no)] = dict(profile)
    return profiles


def _display_name(full_name: Any) -> str:
    """展示名脱敏：保留首字符、其余以 * 代替；缺失给占位，绝不返回完整姓名。"""
    name = str(full_name or "").strip()
    if not name:
        return "匿名候选人"
    if len(name) == 1:
        return name + "*"
    return name[0] + "*" * (len(name) - 1)


# ----------------------------------------------------------------
# 三、候选人反向排名（数值全部来自 score_job）
# ----------------------------------------------------------------
def _虚拟岗位(jd: Mapping[str, Any]) -> dict[str, Any]:
    """把 JD 解析结果拼成 score_job 需要的 job 结构；缺失即空/None，不编造。

    百分制门槛（min_academic_score）走 gpa_gate 既有路径——引擎内部沿用 min_gpa
    键承载百分制平均分门槛；0–4 绩点门槛仅展示、绝不参与评分（契约 §6）。
    仅有绩点门槛时给岗位打内部禁用标记，score_job 据此剔除整个成绩维度。
    """
    academic_gate = to_float(jd.get("min_academic_score"))
    has_academic_gate = academic_gate is not None and academic_gate > 0
    gpa_only = not has_academic_gate and to_float(jd.get("min_gpa")) is not None
    job = {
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
        "min_gpa": academic_gate or 0.0,
    }
    if gpa_only:
        job[recommend.GPA_GATE_DISABLED] = True
    return job


def rank_candidates(
    jd: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    top_n: int = 20,
    major: str | None = None,
    skill_tags: Sequence[str] | None = None,
    direction: str | None = None,
) -> dict[str, Any]:
    """给一份 JD 排授权候选人：逐个用 score_job 打分，三段式理由原样引用引擎结果。

    candidates 约定（授权行 + 画像合并后的字典，授权在先、画像在后，契约 §3）：
      授权侧：candidate_key / grant_level / full_name / college / major / grade
      画像侧：student_no / major / gpa / skills / directions / abilities
    附加筛选（契约 §5.5）：major 精确相等；direction 需出现在画像 directions；
    skill_tags 必须全部命中技能才保留（附加筛选，不覆盖 JD 技能）。
    candidate_cnt = 授权且通过筛选、实际参与评分的候选人数（由本引擎计算）。

    score_job 的 hit_items/gap_items/action_items/advice 均为确定性引擎产出，
    其中的数字（技能覆盖 x/y、均分差距等）都由引擎算好，本函数只搬运不改写（铁律 1）。
    """
    job = _虚拟岗位(jd)
    major_filter = str(major or "").strip()
    direction_filter = str(direction or "").strip()
    extra_tags = [str(t).strip() for t in (skill_tags or []) if str(t).strip()][:50]

    scored: list[dict[str, Any]] = []
    for c in candidates:
        if major_filter and str(c.get("major") or "").strip() != major_filter:
            continue
        if direction_filter and direction_filter not in {
            str(d).strip() for d in (c.get("directions") or [])
        }:
            continue
        if extra_tags:
            cover, _hits, _gaps = recommend.skill_cover_of(
                [str(s) for s in (c.get("skills") or [])], extra_tags)
            if cover < 1.0:
                continue
        result = recommend.score_job(c, job)
        scored.append({
            "candidate_key": str(c.get("candidate_key") or ""),
            # full_name 来自授权池；兼容旧画像的 name 键（路由层 load_student 形状）
            "display_name": _display_name(c.get("full_name") or c.get("name")),
            "college": str(c.get("college") or ""),
            "major": str(c.get("major") or ""),
            "grade": str(c.get("grade") or ""),
            "academic_score": to_float(c.get("gpa")),
            "final_score": result["final_score"],
            "dims": result["dims"],
            "命中": result["hit_items"],
            "缺口": result["gap_items"],
            "建议": result["action_items"]
                     + ([result["advice"]] if result.get("advice") else []),
            "cold_start": result["cold_start"],
            "contact_allowed": str(c.get("grant_level") or "") == "contact",
        })
    # 稳定排序：分数降序，同分按 candidate_key（不透明令牌）升序，无随机数
    scored.sort(key=lambda x: (-x["final_score"], x["candidate_key"]))
    items = scored[: max(1, int(top_n))]
    if not candidates:
        note = "该企业暂无有效授权候选人"
    elif not scored:
        note = "未找到符合筛选条件的候选人"
    else:
        note = "候选人排名已生成"
    return {
        "jd": {
            "title": str(jd.get("title") or ""),
            "direction": job["direction"],
            "skill_tags": job["skill_tags"],
            "education": job["education"],
            "min_academic_score": to_float(jd.get("min_academic_score")),
            "min_gpa": to_float(jd.get("min_gpa")),
        },
        "engine_version": CANDIDATE_SEARCH_VERSION,
        "score_engine": recommend.RECOMMEND_ENGINE_VERSION,
        "candidate_cnt": len(scored),
        "items": items,
        "note": note,
    }
