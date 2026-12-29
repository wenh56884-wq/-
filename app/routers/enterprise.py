# app/routers/enterprise.py
# 职责：企业端 B2B API——JD 解析、岗位管理、按岗找人、候选人详情与联系请求（契约 §5.2–§5.7）
# 边界：企业/租户身份只从 JWT 取（require_enterprise）；候选人池唯一来源是 候选人授权 表（契约 §1/§3）
# 说明：错误语义按契约 §4；库故障原样上抛转 5xx，绝不静默返回空列表（门禁 §2）；
#       审计覆盖搜索/发布/联系，JD 原文是企业商业信息、默认不入审计（门禁 G4）

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Mapping, Sequence

import pymysql
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from agents.tools import ToolContext
from app.audit import RequestTimer, audit_event
from app.auth import require_enterprise
from engine import candidate_search, recommend

# 伪造身份字段黑名单：身份只来自 JWT，出现在查询串一律 422（铁律 2，契约 §4/§11）
_FORGED_IDENTITY_KEYS = frozenset(
    ("tenant_id", "enterprise_id", "teacher_id", "student_id", "student_no"))


def _reject_forged_identity(request: Request,
                            ctx: ToolContext = Depends(require_enterprise)) -> None:
    """拒绝查询串里的身份字段；命中即 422，绝不进入查询。

    依赖链上串 require_enterprise：无 token 仍先 401、角色不符仍先 403（契约 §11），
    鉴权通过后才判伪造字段；写接口的请求体另有 extra="forbid" 兜底。
    """
    hits = sorted({str(k).strip().lower() for k in request.query_params
                   if str(k).strip().lower() in _FORGED_IDENTITY_KEYS})
    if hits:
        raise HTTPException(
            status_code=422,
            detail=f"身份字段不允许出现在请求中：{', '.join(hits)}",
        )


router = APIRouter(prefix="/enterprise", tags=["企业端"],
                   dependencies=[Depends(_reject_forged_identity)])

# 契约 §5.2 parsed_jd 的固定七字段（engine_version/warnings 平级在外）
_PARSED_JD_KEYS = ("title", "direction", "skill_tags", "education",
                   "min_academic_score", "min_gpa", "jd_keywords")


# ----------------------------------------------------------------
# 请求模型：extra="forbid"——伪造身份字段（tenant_id/enterprise_id/teacher_id/
# student_id/student_no）一律 422，身份只来自 JWT（铁律 2，契约 §4）
# ----------------------------------------------------------------
class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JobParseIn(_StrictModel):
    jd_text: str = Field(min_length=4, max_length=4000, description="岗位 JD 文本")


class JobCreateIn(_StrictModel):
    title: str = Field(min_length=2, max_length=200, description="岗位名称")
    jd_text: str = Field(min_length=4, max_length=4000, description="岗位 JD 文本")


class CandidateSearchIn(_StrictModel):
    job_id: int | None = Field(default=None, ge=1, description="本企业岗位，与 jd_text 二选一")
    jd_text: str | None = Field(default=None, min_length=4, max_length=4000)
    term: str | None = Field(default=None, max_length=20)
    top_n: int = Field(default=20, ge=1, le=100)
    major: str | None = Field(default=None, max_length=80, description="专业精确过滤")
    skill_tags: list[str] | None = Field(default=None, max_length=50,
                                         description="附加筛选，不覆盖 JD 技能")
    direction: str | None = Field(default=None, max_length=80)


class ContactIn(_StrictModel):
    job_id: int = Field(ge=1, description="本企业已发布岗位")
    message: str = Field(min_length=1, max_length=500, description="企业联系说明")


# ----------------------------------------------------------------
# GET 查询的身份闸门：写接口靠 extra="forbid" 挡住伪造身份字段，GET 没有请求体，
# 只能显式扫描 query——出现身份字段即 422（铁律 2，契约 §4），绝不静默忽略
# ----------------------------------------------------------------
_FORGED_IDENTITY_KEYS = frozenset({
    "tenant_id", "enterprise_id", "teacher_id", "student_id", "student_no",
    "租户编号", "企业编号", "教师编号", "学生编号", "学号", "工号",
})


def require_enterprise_query(
    request: Request,
    ctx: ToolContext = Depends(require_enterprise),
) -> ToolContext:
    """企业端 GET 专用依赖：先过角色/企业身份闸门（401/403 优先），再拒绝伪造身份参数。"""
    forged = sorted({str(k).strip().lower() for k in request.query_params
                     if str(k).strip().lower() in _FORGED_IDENTITY_KEYS})
    if forged:
        raise HTTPException(
            status_code=422,
            detail=f"查询参数不得携带身份字段（{', '.join(forged)}）；身份只来自 JWT",
        )
    return ctx


# ----------------------------------------------------------------
# 基础设施：连接、审计、序列化
# ----------------------------------------------------------------
def _conn():
    from app.config import get_settings

    s = get_settings()
    return pymysql.connect(
        host=s.mysql_host, port=s.mysql_port, user=s.mysql_user,
        password=s.mysql_password, database=s.mysql_db, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )


def _audit(ctx: ToolContext, request: Request, action: str, target: str = "",
           detail: Mapping[str, Any] | None = None,
           duration_ms: float | None = None) -> None:
    """企业端业务审计：请求ID/角色/租户/动作/资源/耗时；写失败不影响主流程。"""
    payload = dict(detail or {})
    payload["request_id"] = str(getattr(request.state, "request_id", "") or "")
    audit_event(
        tenant_id=ctx.tenant_id, actor_type="enterprise",
        actor_id=ctx.enterprise_id, action=action, target=target,
        detail=payload, duration_ms=duration_ms,
    )


def _iso(value: Any) -> str:
    """DATETIME → ISO 8601 字符串；缺失给空串，不编造时间。"""
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    return str(value or "")


def _parsed_jd_view(spec: Mapping[str, Any]) -> dict[str, Any]:
    """按契约 §5.2 抽出 parsed_jd 七字段视图，其余键（引擎版本等）平级返回。"""
    return {key: spec.get(key) for key in _PARSED_JD_KEYS}


def _load_spec(raw: Any) -> dict[str, Any]:
    """企业岗位.解析结果（JSON 列）→ dict；损坏即上抛 500，不静默降级（门禁 §2）。"""
    if isinstance(raw, Mapping):
        return dict(raw)
    return json.loads(str(raw))


# ----------------------------------------------------------------
# 取数辅助：全部带租户过滤（铁律 3），查无即 404 不泄露他租户存在性（契约 §4）
# ----------------------------------------------------------------
def _latest_term(school_tenant_ids: Sequence[int]) -> str:
    """按授权学校租户集合查库内最新学期；空集合不查库、返回空串（查无如实报）。"""
    ids = sorted({int(t) for t in school_tenant_ids if t})
    if not ids:
        return ""
    placeholders = ", ".join(["%s"] * len(ids))
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT sc.`学期` AS term FROM `成绩` sc "
                "JOIN `学生` s ON s.`编号` = sc.`学生编号` "
                f"AND s.`租户编号` IN ({placeholders}) "
                "WHERE sc.`学期` IS NOT NULL ORDER BY sc.`学期` DESC LIMIT 1",
                tuple(ids),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    return str(row["term"]) if row and row.get("term") else ""


def _fetch_job(ctx: ToolContext, job_id: int) -> dict[str, Any]:
    """读本企业岗位：租户过滤来自 JWT；跨租户/不存在一律 404。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT `编号` AS job_id, `岗位名称` AS title, `状态` AS status, "
                "       `解析结果` AS parsed_jd, `创建时间` AS created_at "
                "FROM `企业岗位` WHERE `编号` = %s AND `租户编号` = %s LIMIT 1",
                (int(job_id), ctx.tenant_id),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="岗位不存在或不属于当前企业")
    return dict(row)


def _fetch_grant(ctx: ToolContext, candidate_key: str) -> dict[str, Any]:
    """候选人键 + 企业租户 + 有效授权三重校验（契约 §4/§7.3）；JOIN 学生绑定归属。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT g.`编号` AS grant_id, g.`授权级别` AS grant_level, "
                "       g.`学校租户编号` AS school_tenant_id, "
                "       s.`学号` AS student_no, s.`姓名` AS full_name, "
                "       s.`学院` AS college, s.`专业` AS major, s.`年级` AS grade "
                "FROM `候选人授权` g "
                "JOIN `学生` s ON s.`编号` = g.`学生编号` AND s.`租户编号` = g.`学校租户编号` "
                "WHERE g.`候选人键` = %s AND g.`企业租户编号` = %s AND g.`状态` = 'active' "
                "  AND (g.`到期时间` IS NULL OR g.`到期时间` > NOW()) LIMIT 1",
                (candidate_key, ctx.tenant_id),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="候选人不存在或授权已失效")
    return dict(row)


def _merge_candidate(grant: Mapping[str, Any],
                     profile: Mapping[str, Any]) -> dict[str, Any]:
    """授权行在先、画像在后合并（契约 §3）：授权侧给键/级别/院系年级，画像侧给学业数据。

    student_no/full_name 仅供引擎内部读数与脱敏，输出层（rank_candidates）不含。
    """
    return {
        "student_no": grant.get("student_no"),
        "name": grant.get("full_name"),
        "full_name": grant.get("full_name"),
        "candidate_key": str(grant.get("candidate_key") or ""),
        "grant_level": str(grant.get("grant_level") or "profile"),
        "college": str(grant.get("college") or ""),
        "major": profile.get("major") or grant.get("major") or "",
        "grade": str(grant.get("grade") or ""),
        "gpa": profile.get("gpa"),
        "skills": list(profile.get("skills") or []),
        "directions": list(profile.get("directions") or []),
        "abilities": profile.get("abilities"),
    }


# ----------------------------------------------------------------
# §5.2 JD 解析（不落库、不查学生）
# ----------------------------------------------------------------
@router.post("/jobs/parse")
def parse_job_description(inp: JobParseIn, request: Request,
                          ctx: ToolContext = Depends(require_enterprise)) -> dict[str, Any]:
    """JD 规则解析：纯 engine 规则匹配，无模型参与、无任何学生数据。"""
    with RequestTimer() as timer:
        spec = candidate_search.parse_jd(inp.jd_text)
    _audit(ctx, request, "enterprise.jobs.parse",
           detail={"direction": spec["direction"]}, duration_ms=timer.elapsed_ms)
    return {
        "parsed_jd": _parsed_jd_view(spec),
        "engine_version": spec["engine_version"],
        "warnings": spec["warnings"],
    }


# ----------------------------------------------------------------
# §5.3 创建并发布岗位（解析结果与引擎版本同一事务落库，门禁 G4）
# ----------------------------------------------------------------
@router.post("/jobs")
def create_job(inp: JobCreateIn, request: Request,
               ctx: ToolContext = Depends(require_enterprise)) -> dict[str, Any]:
    """创建岗位：企业、租户均取 JWT；创建即 open；半状态由事务防止。"""
    with RequestTimer() as timer:
        spec = candidate_search.parse_jd(inp.jd_text)
        conn = _conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO `企业岗位` (`租户编号`, `企业编号`, `岗位名称`, `JD原文`, "
                    "`解析结果`, `引擎版本`, `状态`) VALUES (%s, %s, %s, %s, %s, %s, 'open')",
                    (ctx.tenant_id, ctx.enterprise_id, inp.title, inp.jd_text,
                     json.dumps(spec, ensure_ascii=False), spec["engine_version"]),
                )
                job_id = int(cur.lastrowid)
                cur.execute(
                    "SELECT `创建时间` AS created_at FROM `企业岗位` "
                    "WHERE `编号` = %s AND `租户编号` = %s",
                    (job_id, ctx.tenant_id),
                )
                row = cur.fetchone()
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        job = {
            "job_id": job_id,
            "title": inp.title,
            "status": "open",
            "parsed_jd": _parsed_jd_view(spec),
            "engine_version": spec["engine_version"],
            "created_at": _iso(row.get("created_at")) if row else "",
        }
    _audit(ctx, request, "enterprise.jobs.create", target=str(job_id),
           detail={"status": "open"}, duration_ms=timer.elapsed_ms)
    return job


# ----------------------------------------------------------------
# §5.4 本企业岗位列表（分页 + 状态过滤；total 由后端 COUNT，不由 Vue 计算）
# ----------------------------------------------------------------
@router.get("/jobs")
def list_jobs(request: Request,
              status: str | None = Query(default=None, pattern="^(open|closed)$"),
              page: int = Query(default=1, ge=1),
              page_size: int = Query(default=20, ge=1, le=100),
              ctx: ToolContext = Depends(require_enterprise_query)) -> dict[str, Any]:
    """岗位分页列表：数据层按 JWT 租户过滤；状态非法值由校验层 422。"""
    with RequestTimer() as timer:
        where = "`租户编号` = %s"
        params: list[Any] = [ctx.tenant_id]
        if status:
            where += " AND `状态` = %s"
            params.append(status)
        conn = _conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM `企业岗位` WHERE {where}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])
                cur.execute(
                    "SELECT `编号` AS job_id, `岗位名称` AS title, `状态` AS status, "
                    "       `解析结果` AS parsed_jd, `创建时间` AS created_at "
                    f"FROM `企业岗位` WHERE {where} "
                    "ORDER BY `编号` DESC LIMIT %s OFFSET %s",
                    tuple(params) + (page_size, (page - 1) * page_size),
                )
                rows = [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
        # parsed_jd 与 parse/create 同形状：七字段视图 + engine_version/warnings 平级，
        # 不把库里的完整解析结果整包吐出去（契约 §5.2）
        items: list[dict[str, Any]] = []
        for r in rows:
            spec = _load_spec(r["parsed_jd"])
            items.append({
                "job_id": int(r["job_id"]),
                "title": str(r["title"] or ""),
                "status": str(r["status"] or ""),
                "parsed_jd": _parsed_jd_view(spec),
                "engine_version": str(spec.get("engine_version") or ""),
                "warnings": list(spec.get("warnings") or []),
                "created_at": _iso(r["created_at"]),
            })
        result = {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    _audit(ctx, request, "enterprise.jobs.list",
           detail={"status": status or "", "total": total}, duration_ms=timer.elapsed_ms)
    return result


# ----------------------------------------------------------------
# §5.5 按岗找人 / 人才检索（先授权过滤→再读画像→再评分，契约 §3）
# ----------------------------------------------------------------
@router.post("/candidates/search")
def search_candidates(inp: CandidateSearchIn, request: Request,
                      ctx: ToolContext = Depends(require_enterprise)) -> dict[str, Any]:
    """按 JD 或已发岗位检索授权候选人；job_id 与 jd_text 必须且只能提供一个。"""
    if (inp.job_id is None) == (inp.jd_text is None):
        raise HTTPException(status_code=422, detail="job_id 与 jd_text 必须且只能提供一个")
    with RequestTimer() as timer:
        if inp.job_id is not None:
            job = _fetch_job(ctx, inp.job_id)
            jd = _load_spec(job["parsed_jd"])
        else:
            jd = candidate_search.parse_jd(str(inp.jd_text))
        pool = candidate_search.authorized_pool(ctx.tenant_id)
        term = inp.term or _latest_term([g.get("school_tenant_id") for g in pool])
        profiles = candidate_search.load_profiles(pool, term)
        candidates: list[dict[str, Any]] = []
        missing_profile = False
        for grant in pool:
            key = (int(grant.get("school_tenant_id") or 0),
                   str(grant.get("student_no") or ""))
            profile = profiles.get(key) or {}
            if profile.get("gpa") is None and not profile.get("skills"):
                missing_profile = True  # 授权有效但画像缺失：跳过并在 note 说明（门禁 §2）
                continue
            candidates.append(_merge_candidate(grant, profile))
        result = candidate_search.rank_candidates(
            jd, candidates, top_n=inp.top_n, major=inp.major,
            skill_tags=inp.skill_tags, direction=inp.direction)
        result["job_id"] = inp.job_id
        result["term"] = term
        if missing_profile:
            suffix = "部分授权候选人暂无画像数据，已跳过"
            result["note"] = (result["note"] + "；" + suffix) if result["note"] else suffix
    _audit(ctx, request, "enterprise.candidates.search",
           target=f"job:{inp.job_id}" if inp.job_id else "jd_text",
           detail={"top_n": inp.top_n, "candidate_cnt": result["candidate_cnt"]},
           duration_ms=timer.elapsed_ms)
    return result


# ----------------------------------------------------------------
# §5.6 候选人详情（指定岗位由 engine 重算，不接收前端回传分数）
# ----------------------------------------------------------------
@router.get("/candidates/{candidate_key}")
def candidate_detail(candidate_key: str, request: Request,
                     job_id: int = Query(..., ge=1, description="本企业岗位"),
                     term: str | None = Query(default=None, max_length=20),
                     ctx: ToolContext = Depends(require_enterprise_query)) -> dict[str, Any]:
    """候选人详情：候选人键 + 企业租户 + 有效授权校验，数字出处随 evidence 返回。"""
    with RequestTimer() as timer:
        grant = _fetch_grant(ctx, candidate_key)
        grant["candidate_key"] = candidate_key
        job = _fetch_job(ctx, job_id)
        jd = _load_spec(job["parsed_jd"])
        term_value = term or _latest_term([grant["school_tenant_id"]])
        profile = recommend.load_student(
            int(grant["school_tenant_id"]), str(grant["student_no"]), term_value) or {}
        # 画像缺失（无成绩且无课程技能）一律不进引擎：score_job 会把空画像算成 0 分，
        # 那是「无数据」不是「零匹配」，如实 404 而不是给企业一个假分数（门禁 §2）
        if profile.get("gpa") is None and not profile.get("skills"):
            raise HTTPException(status_code=404, detail="候选人画像暂不可用")
        ranked = candidate_search.rank_candidates(
            jd, [_merge_candidate(grant, profile)], top_n=1)
        if not ranked["items"]:
            raise HTTPException(status_code=404, detail="候选人画像暂不可用")
        # 固定来源标签：画像里真有哪类数据就列哪类，不预编造（契约 §5.6）
        source_labels: list[str] = []
        if profile.get("gpa") is not None:
            source_labels.append("学生成绩")
        if profile.get("skills"):
            source_labels.append("课程记录")
        if profile.get("abilities"):
            source_labels.append("测评记录")
        result = {
            "candidate": ranked["items"][0],
            "profile": {
                "skills": list(profile.get("skills") or []),
                "directions": list(profile.get("directions") or []),
            },
            "evidence": {
                "term": term_value,
                "engine_version": ranked["engine_version"],
                "score_engine": ranked["score_engine"],
                "source_labels": source_labels,
            },
        }
    _audit(ctx, request, "enterprise.candidates.detail",
           target=candidate_key, detail={"job_id": job_id}, duration_ms=timer.elapsed_ms)
    return result


# ----------------------------------------------------------------
# §5.7 联系候选人（防重靠库唯一键 409；绝不返回任何联系方式）
# ----------------------------------------------------------------
@router.post("/candidates/{candidate_key}/contact")
def contact_candidate(candidate_key: str, inp: ContactIn, request: Request,
                      ctx: ToolContext = Depends(require_enterprise)) -> dict[str, Any]:
    """创建联系请求：候选人与岗位双重租户校验；重复请求由唯一键约束转 409。"""
    with RequestTimer() as timer:
        grant = _fetch_grant(ctx, candidate_key)
        if str(grant.get("grant_level") or "") != "contact":
            level = str(grant.get("grant_level") or "未知")
            raise HTTPException(
                status_code=403,
                detail=f"候选人未授权联系：当前授权级别为 {level}，未获得 contact 级联系授权",
            )
        job = _fetch_job(ctx, inp.job_id)
        if str(job.get("status") or "") != "open":
            raise HTTPException(status_code=409, detail="岗位已关闭，无法发起联系请求")
        conn = _conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO `候选人联系记录` (`企业租户编号`, `学校租户编号`, "
                    "`企业岗位编号`, `候选人授权编号`, `留言`, `状态`) "
                    "VALUES (%s, %s, %s, %s, %s, 'requested')",
                    (ctx.tenant_id, int(grant["school_tenant_id"]), int(inp.job_id),
                     int(grant["grant_id"]), inp.message),
                )
                request_id = int(cur.lastrowid)
                cur.execute(
                    "SELECT `创建时间` AS created_at FROM `候选人联系记录` "
                    "WHERE `编号` = %s",
                    (request_id,),
                )
                row = cur.fetchone()
            conn.commit()
        except pymysql.err.IntegrityError as exc:
            conn.rollback()
            errno = exc.args[0] if exc.args else 0
            if errno == 1062:  # uk_contact_job_candidate：同一岗位同一候选人防重
                raise HTTPException(
                    status_code=409,
                    detail="已对该岗位发起过联系请求，请勿重复提交",
                ) from exc
            raise
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        result = {
            "request_id": request_id,
            "status": "requested",
            "created_at": _iso(row.get("created_at")) if row else "",
            "note": "联系请求已创建，待学校或学生处理",
        }
    _audit(ctx, request, "enterprise.candidates.contact",
           target=f"job:{inp.job_id}/{candidate_key}",
           detail={"request_id": request_id}, duration_ms=timer.elapsed_ms)
    return result


# ----------------------------------------------------------------
# §5.8 联系状态回查（按企业身份 + 租户隔离；只返回状态字段，不返回留言/PII）
# ----------------------------------------------------------------
_CONTACT_NOTES = {
    "requested": "联系请求已创建，待学校或学生处理",
    "accepted": "联系请求已通过",
    "rejected": "联系请求已拒绝",
    "cancelled": "联系请求已取消",
}


def _contact_view(row: Mapping[str, Any]) -> dict[str, Any]:
    """联系记录对外视图：仅状态/时间/资源 ID，不含留言与学生任何个人信息。"""
    return {
        "request_id": int(row.get("request_id") or 0),
        "job_id": int(row.get("job_id") or 0),
        "status": str(row.get("status") or ""),
        "created_at": _iso(row.get("created_at")),
        "handled_at": _iso(row.get("handled_at")),
    }


def _contact_note(status: str) -> str:
    return _CONTACT_NOTES.get(str(status or ""), "暂无联系请求")


def _fetch_contact_rows(
    ctx: ToolContext, grant_id: int, job_id: int | None = None
) -> list[dict[str, Any]]:
    """读本企业租户下指定授权的联系记录；租户条件来自 JWT，跨租户不可见。"""
    sql = (
        "SELECT `编号` AS request_id, `企业岗位编号` AS job_id, "
        "       `状态` AS status, `创建时间` AS created_at, "
        "       `处理时间` AS handled_at "
        "FROM `候选人联系记录` "
        "WHERE `企业租户编号` = %s AND `候选人授权编号` = %s"
    )
    params: list[Any] = [ctx.tenant_id, int(grant_id)]
    if job_id is not None:
        sql += " AND `企业岗位编号` = %s"
        params.append(int(job_id))
    sql += " ORDER BY `创建时间` DESC, `编号` DESC"
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    return rows


@router.get("/candidates/{candidate_key}/contact")
@router.get("/candidates/{candidate_key}/contact-status")
def contact_status(
    candidate_key: str,
    request: Request,
    job_id: int | None = Query(default=None, ge=1, description="可选：只看某岗位下的联系状态"),
    ctx: ToolContext = Depends(require_enterprise_query),
) -> dict[str, Any]:
    """联系状态回查：候选人键 + 企业租户校验；无记录返回 status=none，不泄露他租户。"""
    with RequestTimer() as timer:
        grant = _fetch_grant(ctx, candidate_key)
        if job_id is not None:
            _fetch_job(ctx, job_id)
        rows = _fetch_contact_rows(ctx, int(grant["grant_id"]), job_id)
        items = [_contact_view(row) for row in rows]
        latest = items[0] if items else None
        status = str(latest["status"]) if latest else "none"
        result = {
            "candidate_key": candidate_key,
            "job_id": int(job_id) if job_id is not None else (latest["job_id"] if latest else None),
            "request_id": latest["request_id"] if latest else None,
            "status": status,
            "created_at": latest["created_at"] if latest else "",
            "handled_at": latest["handled_at"] if latest else "",
            "has_contact": bool(latest),
            "contact": latest,
            "items": items,
            "note": _contact_note(status),
        }
    _audit(ctx, request, "enterprise.candidates.contact_status",
           target=f"job:{job_id}/{candidate_key}" if job_id is not None else candidate_key,
           detail={"status": status, "count": len(items)}, duration_ms=timer.elapsed_ms)
    return result


@router.get("/contacts/{request_id}")
def contact_request_status(
    request_id: int,
    request: Request,
    ctx: ToolContext = Depends(require_enterprise_query),
) -> dict[str, Any]:
    """按请求 ID 回查联系状态：限定本企业租户，跨租户/不存在统一 404。"""
    with RequestTimer() as timer:
        conn = _conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT c.`编号` AS request_id, c.`企业岗位编号` AS job_id, "
                    "       c.`状态` AS status, c.`创建时间` AS created_at, "
                    "       c.`处理时间` AS handled_at, "
                    "       g.`候选人键` AS candidate_key "
                    "FROM `候选人联系记录` c "
                    "JOIN `候选人授权` g ON g.`编号` = c.`候选人授权编号` "
                    "  AND g.`企业租户编号` = c.`企业租户编号` "
                    "WHERE c.`编号` = %s AND c.`企业租户编号` = %s LIMIT 1",
                    (int(request_id), ctx.tenant_id),
                )
                row = cur.fetchone()
        finally:
            conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="联系请求不存在或无权查看")
        view = _contact_view(row)
        result = {
            **view,
            "candidate_key": str(row.get("candidate_key") or ""),
            "note": _contact_note(view["status"]),
        }
    _audit(ctx, request, "enterprise.contacts.status",
           target=f"request:{request_id}",
           detail={"status": view["status"]}, duration_ms=timer.elapsed_ms)
    return result


@router.get("/contacts")
def list_contact_records(
    request: Request,
    job_id: int | None = Query(default=None, ge=1),
    candidate_key: str | None = Query(default=None, max_length=64),
    status: str | None = Query(
        default=None, pattern="^(requested|accepted|rejected|cancelled)$"),
    limit: int = Query(default=50, ge=1, le=100),
    ctx: ToolContext = Depends(require_enterprise_query),
) -> dict[str, Any]:
    """企业租户内联系记录列表（回查/审计用）：只返回状态字段，不含留言与 PII。"""
    with RequestTimer() as timer:
        where = "c.`企业租户编号` = %s"
        params: list[Any] = [ctx.tenant_id]
        if job_id is not None:
            where += " AND c.`企业岗位编号` = %s"
            params.append(int(job_id))
        if candidate_key:
            where += " AND g.`候选人键` = %s"
            params.append(candidate_key)
        if status:
            where += " AND c.`状态` = %s"
            params.append(status)
        conn = _conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT c.`编号` AS request_id, c.`企业岗位编号` AS job_id, "
                    "       c.`状态` AS status, c.`创建时间` AS created_at, "
                    "       c.`处理时间` AS handled_at, "
                    "       g.`候选人键` AS candidate_key "
                    "FROM `候选人联系记录` c "
                    "JOIN `候选人授权` g ON g.`编号` = c.`候选人授权编号` "
                    "  AND g.`企业租户编号` = c.`企业租户编号` "
                    f"WHERE {where} "
                    "ORDER BY c.`创建时间` DESC, c.`编号` DESC LIMIT %s",
                    tuple(params) + (limit,),
                )
                rows = [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
        items = [
            {**_contact_view(row), "candidate_key": str(row.get("candidate_key") or "")}
            for row in rows
        ]
        result = {"items": items, "total": len(items)}
    _audit(ctx, request, "enterprise.contacts.list",
           detail={"total": len(items), "status": status or ""},
           duration_ms=timer.elapsed_ms)
    return result
