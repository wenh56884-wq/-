# app/routers/applications.py
# 职责：真实投递与录用——学生录入本人投递进展（列表/新增/修改/删除）+ 教师看本租户班级条目计数。
# 鉴权：学生身份只取 JWT 注入的 ctx（学号由后端按 student_id 反查），教师只读本租户。
# 铁律：这里只对条目做确定性计数，不计算任何比率；查无如实返回 0，不用示例数据兜底。

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pymysql
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from agents.tools import ToolContext
from app.auth import require_student, require_teacher
from app.config import get_settings

router = APIRouter(prefix="/applications", tags=["applications"])

# 前端已写死的两个白名单，顺序即下拉顺序
CHANNELS = ("校招", "网申", "内推", "宣讲会", "招聘会", "其他")
STATUSES = ("已投递", "已笔试", "已面试", "已录用", "已拒绝", "无回音")

DEFAULT_CHANNEL = "其他"
DEFAULT_STATUS = "已投递"

# 漏斗字段 → 状态值：只计条目数，不做任何比率
FUNNEL_FIELDS = (
    ("applied", "已投递"),
    ("written", "已笔试"),
    ("interview", "已面试"),
    ("offer", "已录用"),
    ("rejected", "已拒绝"),
    ("silent", "无回音"),
)

CLASS_CAVEAT = "仅统计学生自行录入的投递记录，不代表学校就业统计"


def _conn() -> pymysql.connections.Connection:
    s = get_settings()
    return pymysql.connect(host=s.mysql_host, port=s.mysql_port, user=s.mysql_user,
                           password=s.mysql_password, database=s.mysql_db,
                           charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor)


def _one(cur, sql: str, params: tuple) -> dict[str, Any] | None:
    cur.execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row else None


def _rows(cur, sql: str, params: tuple) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


# ----------------------------------------------------------------
# 身份与取值归一化（身份只在后端解析，前端传了也不认）
# ----------------------------------------------------------------
def _student_no(ctx: ToolContext) -> str:
    """把登录态里的 student_id 反查成本人学号；不属于本租户即 403。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            row = _one(cur, "SELECT `学号` FROM `学生` WHERE `租户编号`=%s AND `编号`=%s",
                       (ctx.tenant_id, ctx.student_id))
        if not row:
            raise HTTPException(403, "登录态中的学生身份不属于当前租户")
        return str(row["学号"])
    finally:
        conn.close()


def _fmt_date(value: Any) -> str | None:
    """日期一律 'YYYY-MM-DD'；缺失给 null，不补默认值。"""
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _fmt_dt(value: Any) -> str | None:
    """时间戳统一 'YYYY-MM-DD HH:MM:SS'；缺失给 null。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def _today() -> str:
    return date.today().strftime("%Y-%m-%d")


def _channel_or_default(value: Any) -> str:
    """不在白名单的渠道落到「其他」，不报错（前端可能传自由文本）。"""
    text = str(value or "").strip()
    return text if text in CHANNELS else DEFAULT_CHANNEL


def _parse_day(value: Any) -> str:
    """投递日期：必须是 YYYY-MM-DD，否则 422。"""
    try:
        return datetime.strptime(str(value or "").strip(), "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise HTTPException(422, "投递日期格式必须是 YYYY-MM-DD")


def _status_or_default(value: Any) -> str:
    text = str(value or "").strip() or DEFAULT_STATUS
    if text not in STATUSES:
        raise HTTPException(422, f"状态只能是 {'/'.join(STATUSES)}")
    return text


def _clean_company(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise HTTPException(422, "公司名称不能为空")
    return text[:120]


def _clean_title(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise HTTPException(422, "岗位名称不能为空")
    return text[:120]


def _clean_note(value: Any) -> str | None:
    text = str(value or "").strip()
    return text[:500] if text else None


def _clean_job_id(value: Any) -> str | None:
    text = str(value or "").strip()
    return text[:64] if text else None


# ----------------------------------------------------------------
# 请求体
# ----------------------------------------------------------------
class ApplyIn(BaseModel):
    """新增投递：租户与学号不在入参里，只从登录态取。"""

    company: str = Field(max_length=120)
    title: str = Field(max_length=120)
    channel: str | None = None
    applied_on: str | None = None
    status: str | None = None
    note: str | None = Field(default=None, max_length=500)
    job_id: str | None = Field(default=None, max_length=64)


class ApplyPatchIn(BaseModel):
    """修改投递：任意子集；未出现在请求体里的字段保持原值。"""

    company: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=120)
    channel: str | None = None
    applied_on: str | None = None
    status: str | None = None
    note: str | None = Field(default=None, max_length=500)
    job_id: str | None = Field(default=None, max_length=64)


# ----------------------------------------------------------------
# 学生端：本人投递
# ----------------------------------------------------------------
@router.get("/mine")
def my_applications(ctx: ToolContext = Depends(require_student)) -> dict[str, Any]:
    """本人投递列表 + 漏斗条目数；无记录时 total=0、funnel 全 0（真实的 0）。"""
    student_no = _student_no(ctx)
    conn = _conn()
    try:
        with conn.cursor() as cur:
            rows = _rows(
                cur,
                "SELECT `编号`,`公司名称`,`岗位名称`,`渠道`,`投递日期`,`状态`,"
                "`状态更新日期`,`备注`,`岗位编号`,`更新时间` FROM `投递记录` "
                "WHERE `租户ID`=%s AND `学号`=%s "
                "ORDER BY `投递日期` DESC, `编号` DESC",
                (ctx.tenant_id, student_no))
    finally:
        conn.close()

    funnel = {key: 0 for key, _label in FUNNEL_FIELDS}
    items: list[dict[str, Any]] = []
    latest: datetime | None = None
    for r in rows:
        status = str(r.get("状态") or "")
        for key, label in FUNNEL_FIELDS:
            if status == label:
                funnel[key] += 1
                break
        ts = r.get("更新时间")
        if isinstance(ts, datetime) and (latest is None or ts > latest):
            latest = ts
        items.append({
            "id": int(r["编号"]),
            "company": r["公司名称"],
            "title": r["岗位名称"],
            "channel": r["渠道"],
            "applied_on": _fmt_date(r["投递日期"]),
            "status": status,
            "status_on": _fmt_date(r["状态更新日期"]),
            "note": r["备注"],
            "job_id": r["岗位编号"],
        })
    return {"items": items, "total": len(items), "funnel": funnel,
            "updated_at": _fmt_dt(latest)}


@router.post("")
def create_application(inp: ApplyIn,
                       ctx: ToolContext = Depends(require_student)) -> dict[str, Any]:
    """录入一条投递；租户/学号强制取登录态，body 里给了也忽略。"""
    student_no = _student_no(ctx)
    company = _clean_company(inp.company)
    title = _clean_title(inp.title)
    channel = _channel_or_default(inp.channel)
    status = _status_or_default(inp.status)
    applied_on = _parse_day(inp.applied_on) if str(inp.applied_on or "").strip() else _today()
    note = _clean_note(inp.note)
    job_id = _clean_job_id(inp.job_id)

    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO `投递记录`(`租户ID`,`学号`,`岗位编号`,`公司名称`,`岗位名称`,"
                "`渠道`,`投递日期`,`状态`,`备注`) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (ctx.tenant_id, student_no, job_id, company, title,
                 channel, applied_on, status, note))
            record_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "id": record_id}


def _owned_row(cur, record_id: int, ctx: ToolContext, student_no: str) -> dict[str, Any]:
    """按编号取记录：不存在 404，非本人 403（先查再判，才能区分两种错）。"""
    row = _one(cur, "SELECT * FROM `投递记录` WHERE `编号`=%s", (record_id,))
    if not row:
        raise HTTPException(404, "投递记录不存在")
    if int(row["租户ID"]) != int(ctx.tenant_id) or str(row["学号"]) != student_no:
        raise HTTPException(403, "无权操作他人的投递记录")
    return row


@router.patch("/{record_id}")
def update_application(record_id: int, inp: ApplyPatchIn,
                       ctx: ToolContext = Depends(require_student)) -> dict[str, Any]:
    """修改本人投递（任意子集）；状态真正变化时同步写状态更新日期=今天。"""
    student_no = _student_no(ctx)
    provided = set(inp.model_fields_set)

    conn = _conn()
    try:
        with conn.cursor() as cur:
            row = _owned_row(cur, record_id, ctx, student_no)
            old_status = str(row.get("状态") or "")

            company = _clean_company(inp.company) if "company" in provided else str(row["公司名称"])
            title = _clean_title(inp.title) if "title" in provided else str(row["岗位名称"])
            channel = _channel_or_default(inp.channel) if "channel" in provided else str(row["渠道"])
            applied_on = _parse_day(inp.applied_on) if "applied_on" in provided \
                else _fmt_date(row["投递日期"])
            if "status" in provided and not str(inp.status or "").strip():
                raise HTTPException(422, f"状态只能是 {'/'.join(STATUSES)}")
            status = _status_or_default(inp.status) if "status" in provided else old_status
            note = _clean_note(inp.note) if "note" in provided else row.get("备注")
            job_id = _clean_job_id(inp.job_id) if "job_id" in provided else row.get("岗位编号")
            status_changed = "status" in provided and status != old_status
            status_on = row.get("状态更新日期")
            if status_changed:
                status_on = _today()

            # 静态 SQL + 全参数化：每个字段用 CASE WHEN 决定是否覆盖，不做字符串拼接
            cur.execute(
                "UPDATE `投递记录` SET "
                "`公司名称`=CASE WHEN %s THEN %s ELSE `公司名称` END,"
                "`岗位名称`=CASE WHEN %s THEN %s ELSE `岗位名称` END,"
                "`岗位编号`=CASE WHEN %s THEN %s ELSE `岗位编号` END,"
                "`渠道`=CASE WHEN %s THEN %s ELSE `渠道` END,"
                "`投递日期`=CASE WHEN %s THEN %s ELSE `投递日期` END,"
                "`状态`=CASE WHEN %s THEN %s ELSE `状态` END,"
                "`状态更新日期`=CASE WHEN %s THEN %s ELSE `状态更新日期` END,"
                "`备注`=CASE WHEN %s THEN %s ELSE `备注` END "
                "WHERE `编号`=%s AND `租户ID`=%s AND `学号`=%s",
                ("company" in provided, company,
                 "title" in provided, title,
                 "job_id" in provided, job_id,
                 "channel" in provided, channel,
                 "applied_on" in provided, applied_on,
                 "status" in provided, status,
                 status_changed, status_on,
                 "note" in provided, note,
                 record_id, ctx.tenant_id, student_no))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "id": record_id, "status": status}


@router.delete("/{record_id}")
def delete_application(record_id: int,
                       ctx: ToolContext = Depends(require_student)) -> dict[str, Any]:
    """删除本人投递；不存在 404，非本人 403。"""
    student_no = _student_no(ctx)
    conn = _conn()
    try:
        with conn.cursor() as cur:
            _owned_row(cur, record_id, ctx, student_no)
            cur.execute("DELETE FROM `投递记录` WHERE `编号`=%s AND `租户ID`=%s AND `学号`=%s",
                        (record_id, ctx.tenant_id, student_no))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


# ----------------------------------------------------------------
# 教师端：本租户班级条目计数（term 只接住不入过滤）
# ----------------------------------------------------------------
@router.get("/class")
def class_applications(class_id: str | None = Query(default=None),
                       term: str | None = Query(default=None),
                       ctx: ToolContext = Depends(require_teacher)) -> dict[str, Any]:
    """本租户学生投递条目计数；class_id 为空不限班级，term 只接收不参与过滤。"""
    where = "a.`租户ID` = %s"
    params: list[Any] = [ctx.tenant_id]
    if class_id and class_id.strip():
        where += " AND s.`班级` = %s"
        params.append(class_id.strip())

    join = (" FROM `投递记录` a JOIN `学生` s "
            "ON s.`学号`=a.`学号` AND s.`租户编号`=a.`租户ID`")

    conn = _conn()
    try:
        with conn.cursor() as cur:
            rows = _rows(
                cur,
                "SELECT s.`学号` AS student_no, s.`姓名` AS name, s.`班级` AS class_name,"
                " SUM(CASE WHEN a.`状态`='已投递' THEN 1 ELSE 0 END) AS applied,"
                " SUM(CASE WHEN a.`状态`='已面试' THEN 1 ELSE 0 END) AS interview,"
                " SUM(CASE WHEN a.`状态`='已录用' THEN 1 ELSE 0 END) AS offer"
                + join + " WHERE " + where +
                " GROUP BY s.`学号`, s.`姓名`, s.`班级` ORDER BY s.`学号`",
                tuple(params))
            status_rows = _rows(
                cur,
                "SELECT a.`状态` AS status, COUNT(*) AS cnt" + join +
                " WHERE " + where + " GROUP BY a.`状态`",
                tuple(params))
    finally:
        conn.close()

    funnel = {key: 0 for key, _label in FUNNEL_FIELDS}
    for r in status_rows:
        status = str(r.get("status") or "")
        for key, label in FUNNEL_FIELDS:
            if status == label:
                funnel[key] = int(r.get("cnt") or 0)
                break

    out_rows = [{
        "student_no": str(r["student_no"]),
        "name": r["name"],
        "class_name": r["class_name"],
        "applied": int(r.get("applied") or 0),
        "interview": int(r.get("interview") or 0),
        "offer": int(r.get("offer") or 0),
    } for r in rows]

    return {"rows": out_rows, "funnel": funnel,
            "sample_size": len(out_rows), "caveat": CLASS_CAVEAT}
