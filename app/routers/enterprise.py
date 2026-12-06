# app/routers/enterprise.py
# 职责：企业端「按岗找人」API——输入 JD 文本，返回本租户内候选人排名（三段式理由）
# 边界：身份与 tenant 只从 JWT（ToolContext）取，绝不读 body/query 里的学号或租户号（铁律 2）
# 说明：企业招聘方在现有账号体系中以「教师/租户管理员」身份承载（不新增角色，遵守铁律 5）。

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from agents.tools import ToolContext
from app.auth import require_teacher
from engine import candidate_search, recommend

router = APIRouter(prefix="/enterprise", tags=["企业端"])

# 单次可检索的候选人上限：按岗找人先看 Top-N，避免全量画像拖垮响应
_MAX_CANDIDATES = 300


class JDIn(BaseModel):
    jd_text: str = Field(min_length=4, max_length=4000, description="岗位 JD 文本")
    term: str | None = Field(default=None, max_length=20, description="学期，默认取库内最新")
    top_n: int = Field(default=20, ge=1, le=100)


def _conn():
    import pymysql

    from app.config import get_settings

    s = get_settings()
    return pymysql.connect(
        host=s.mysql_host, port=s.mysql_port, user=s.mysql_user,
        password=s.mysql_password, database=s.mysql_db, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )


def _student_nos(tenant_id: int, limit: int) -> list[str]:
    """取本租户内的学生学号（数据层 tenant 过滤，铁律 3）。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT `学号` AS student_no FROM `学生` "
                "WHERE `租户编号` = %s ORDER BY `编号` LIMIT %s",
                (tenant_id, limit),
            )
            return [str(r["student_no"]) for r in cur.fetchall() if r.get("student_no")]
    finally:
        conn.close()


def _latest_term(tenant_id: int) -> str:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT sc.`学期` AS term FROM `成绩` sc "
                "JOIN `学生` s ON s.`编号` = sc.`学生编号` AND s.`租户编号` = %s "
                "WHERE sc.`学期` IS NOT NULL ORDER BY sc.`学期` DESC LIMIT 1",
                (tenant_id,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    return str(row["term"]) if row and row.get("term") else ""


@router.post("/candidates/search")
def search_candidates(inp: JDIn, ctx: ToolContext = Depends(require_teacher)) -> dict[str, Any]:
    """JD → 本租户候选人排名。tenant_id 来自 JWT，JD 文本来自 body；无学号入参。"""
    from engine import recommend

    term = inp.term or _latest_term(ctx.tenant_id)
    jd = candidate_search.parse_jd(inp.jd_text)

    students: list[dict[str, Any]] = []
    for no in _student_nos(ctx.tenant_id, _MAX_CANDIDATES):
        try:
            profile = recommend.load_student(ctx.tenant_id, no, term)
        except Exception:
            continue  # 单个学生画像缺失不阻断整批（查无如实报，铁律）
        if profile.get("gpa") is None and not profile.get("skills"):
            continue  # 无成绩无课程的画像不参与排名，避免冷启动噪声充当高分
        students.append(profile)

    result = candidate_search.rank_candidates(jd, students, inp.top_n)
    result["tenant_id"] = ctx.tenant_id
    result["term"] = term
    result["candidate_pool"] = len(students)
    return result
