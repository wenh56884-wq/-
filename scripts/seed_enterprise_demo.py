# scripts/seed_enterprise_demo.py
# 职责：灌入校企 B2B 演示数据（合成，标注见下）——2 家企业账号、企业岗位、
#       候选人授权行；全部走真实库表 db/enterprise_b2b.sql，不绕过 API 语义。
# 合成声明（门禁 G6）：本脚本写入的企业/岗位/授权全部是演示用合成数据，
#       不得作为真实商业成果表述；岗位 JD 为模板化示例文本，非任何真实企业招聘。
# 口令：与 seed_mock 同口径——统一口令取 settings.demo_password（.env DEMO_PASSWORD），
#       bcrypt 摘要入库（app.auth.hash_password），明文不入库不入日志（铁律 6）。
# 幂等：企业/岗位/授权按唯一键先查后插，重复执行不产生脏数据；
#       candidate_key 已存在则原样保留（不透明令牌不轮换，避免演示中途链接失效）。
# 复位：复跑时把演示租户内被撤销/过期的授权恢复 active、清空演示企业的联系记录，
#       让门禁 G6 证据链（④撤权消失 ⑤创建联系请求）每次演练都能从干净状态走起；
#       复位范围仅限企业租户 1000/1001 的演示数据，不触碰学校租户真实业务行。
# 用法：./.venv/Scripts/python.exe scripts/seed_enterprise_demo.py

from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path

import pymysql

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.auth import hash_password  # noqa: E402
from app.config import get_settings  # noqa: E402

# ----------------------------------------------------------------
# 演示企业（合成，名称含「演示」字样以示区分，不冒充真实客户）
# ----------------------------------------------------------------
# 租户编号：企业租户号从 1000 起，避开学校租户 1 与未来可能新增的学校租户。
_TENANT_A = 1000
_TENANT_B = 1001

ENTERPRISES = [
    {
        "tenant_id": _TENANT_A,
        "name": "演示企业A（合成数据）",
        "account": "ENT-DEMO-A",
    },
    {
        "tenant_id": _TENANT_B,
        "name": "演示企业B（合成数据）",
        "account": "ENT-DEMO-B",
    },
]

# 企业岗位（合成 JD，仅作演示；创建时解析结果由 engine 现算，这里只备 JD 原文）
JOBS = {
    "ENT-DEMO-A": [
        {
            "title": "数据分析师（演示岗位）",
            "jd_text": (
                "岗位名称：数据分析师\n"
                "岗位职责：\n"
                "1. 基于业务数据完成日常报表与专题分析，输出结论与建议；\n"
                "2. 参与用户行为数据的清洗、建模与可视化；\n"
                "3. 与产品、运营协作，把数据洞察落地为业务动作。\n"
                "任职要求：\n"
                "1. 本科及以上学历，统计学、数据科学、计算机相关专业优先；\n"
                "2. 熟悉 SQL 与 Python 数据分析，了解常用可视化方法；\n"
                "3. 具备良好的沟通表达与逻辑思维能力。"
            ),
        }
    ],
    "ENT-DEMO-B": [
        {
            "title": "Python 后端开发（演示岗位）",
            "jd_text": (
                "岗位名称：Python 后端开发工程师\n"
                "岗位职责：\n"
                "1. 参与公司服务端功能的设计与开发；\n"
                "2. 编写接口文档与单元测试，保障服务稳定性。\n"
                "任职要求：\n"
                "1. 本科及以上学历，计算机相关专业；\n"
                "2. 掌握 Python，了解 Web 框架与数据库基本操作；\n"
                "3. 有学习意愿与团队协作意识。"
            ),
        }
    ],
}

# 授权：企业 A 授权 8 名候选人（数据方向为主，2 名可联系）；企业 B 授权 4 名。
# 学生取租户 1 的真实画像数据（成绩/课程/意向来自既有演示库），人本身仍按合成口径标注。
# student_no 来自 seed_mock 的学号段，查询时按专业就近挑选。
GRANTS = {
    "ENT-DEMO-A": {
        "profile": [
            "AI20230001", "AI20230002", "AI20230003", "AI20230005",
            "AI20250001", "AI20250002", "AI20260001",
        ],
        "contact": [
            "AI20230004",
        ],
    },
    "ENT-DEMO-B": {
        "profile": [
            "AI20230006", "AI20230007", "AI20250003",
        ],
        "contact": [
            "AI20230008",
        ],
    },
}


def _ensure_enterprise_tenant(cur: pymysql.cursors.Cursor, tenant_id: int) -> None:
    """企业租户：不存在才插入（幂等），名称标注演示。"""
    cur.execute("SELECT `编号` FROM `租户` WHERE `编号` = %s", (tenant_id,))
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO `租户` (`编号`, `名称`) VALUES (%s, %s)",
            (tenant_id, f"企业演示租户{tenant_id}（合成数据）"),
        )


def _upsert_enterprise(cur: pymysql.cursors.Cursor, spec: dict,
                       digest: str) -> int:
    """企业主体：存在则跳过（不覆盖口令/名称），返回企业编号。"""
    cur.execute("SELECT `编号` FROM `企业` WHERE `账号` = %s", (spec["account"],))
    row = cur.fetchone()
    if row:
        return int(row["编号"])
    cur.execute(
        "INSERT INTO `企业` (`租户编号`, `企业名称`, `账号`, `口令摘要`) "
        "VALUES (%s, %s, %s, %s)",
        (spec["tenant_id"], spec["name"], spec["account"], digest),
    )
    return int(cur.lastrowid)


def _upsert_job(cur: pymysql.cursors.Cursor, tenant_id: int, enterprise_id: int,
                job: dict, parse_fn) -> int:
    """企业岗位：同名同企已存在则跳过；否则用 engine 现算解析结果入库。"""
    cur.execute(
        "SELECT `编号` FROM `企业岗位` WHERE `企业编号` = %s AND `租户编号` = %s "
        "AND `岗位名称` = %s LIMIT 1",
        (enterprise_id, tenant_id, job["title"]),
    )
    row = cur.fetchone()
    if row:
        return int(row["编号"])
    parsed = parse_fn(job["jd_text"])
    cur.execute(
        "INSERT INTO `企业岗位` (`租户编号`, `企业编号`, `岗位名称`, `JD原文`, "
        "`解析结果`, `引擎版本`) VALUES (%s, %s, %s, %s, %s, %s)",
        (tenant_id, enterprise_id, job["title"], job["jd_text"],
         json.dumps(parsed, ensure_ascii=False), str(parsed.get("engine_version") or "")),
    )
    return int(cur.lastrowid)


def _upsert_grant(cur: pymysql.cursors.Cursor, ent_tenant: int, school_tenant: int,
                  student_id: int, grant_level: str, existing_keys: set[str]) -> tuple[int, bool]:
    """候选人授权：同(企业租户,学生)已存在则复用其 candidate_key；否则生成新令牌。

    candidate_key 用 secrets.token_hex(16) 安全随机生成（契约 §7.3），
    不由学号派生、不可反推；已存在的令牌不轮换。
    """
    cur.execute(
        "SELECT `编号`, `候选人键` FROM `候选人授权` "
        "WHERE `企业租户编号` = %s AND `学生编号` = %s LIMIT 1",
        (ent_tenant, student_id),
    )
    row = cur.fetchone()
    if row:
        return int(row["编号"]), False
    candidate_key = secrets.token_hex(16)
    while candidate_key in existing_keys:  # 32 位十六进制撞库概率趋近 0，兜底防御
        candidate_key = secrets.token_hex(16)
    cur.execute(
        "INSERT INTO `候选人授权` (`候选人键`, `企业租户编号`, `学校租户编号`, "
        "`学生编号`, `授权级别`, `状态`, `授权时间`) "
        "VALUES (%s, %s, %s, %s, %s, 'active', NOW())",
        (candidate_key, ent_tenant, school_tenant, student_id, grant_level),
    )
    return int(cur.lastrowid), True


def _reset_demo_state(cur: pymysql.cursors.Cursor) -> tuple[int, int]:
    """演示复位：只动企业租户 1000/1001 的行——授权恢复 active、联系记录清空。

    G6 证据链要求「撤销一条授权后该候选人从结果消失」「创建联系请求并回查状态」，
    上一次演练留下的 revoked 授权与既有联系记录（409 防重）会卡死这两步。
    """
    tenants = tuple({spec["tenant_id"] for spec in ENTERPRISES})
    cur.execute(
        "UPDATE `候选人授权` SET `状态` = 'active', `撤销时间` = NULL, `到期时间` = NULL "
        "WHERE `企业租户编号` IN (%s) AND (`状态` <> 'active' OR `撤销时间` IS NOT NULL)"
        % ", ".join(["%s"] * len(tenants)),
        tenants,
    )
    grants_restored = int(cur.rowcount)
    cur.execute(
        "DELETE FROM `候选人联系记录` WHERE `企业租户编号` IN (%s)"
        % ", ".join(["%s"] * len(tenants)),
        tenants,
    )
    contacts_removed = int(cur.rowcount)
    return grants_restored, contacts_removed


def main() -> int:
    settings = get_settings()
    demo_password = str(settings.demo_password or "").strip()
    if not demo_password:
        raise SystemExit("DEMO_PASSWORD 未配置：请先在 .env 设置本地演示账号统一口令")
    digest = hash_password(demo_password)

    # engine JD 解析延迟导入：保持脚本只读引擎、不反向影响引擎加载
    from engine.candidate_search import parse_jd

    conn = pymysql.connect(
        host=settings.mysql_host, port=settings.mysql_port,
        user=settings.mysql_user, password=settings.mysql_password,
        database=settings.mysql_db, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )
    n_jobs = n_grants = 0
    try:
        with conn.cursor() as cur:
            # 演示复位：清掉上一轮演练残留（撤销/联系记录），G6 链路可反复走
            grants_restored, contacts_removed = _reset_demo_state(cur)
            print(f"  复位：恢复授权 {grants_restored} 行 / 清除联系记录 {contacts_removed} 行")

            # 学生实际存在性校验：学号不存在即报错退出，不静默造授权行
            all_nos = sorted({n for g in GRANTS.values()
                              for nos in g.values() for n in nos})
            cur.execute(
                "SELECT `编号`, `学号` FROM `学生` WHERE `租户编号` = 1 AND `学号` IN (%s)"
                % ", ".join(["%s"] * len(all_nos)),
                tuple(all_nos),
            )
            found = {str(r["学号"]): int(r["编号"]) for r in cur.fetchall()}
            missing = [n for n in all_nos if n not in found]
            if missing:
                raise SystemExit(f"学生学号不存在（租户1）：{missing}，请先运行 scripts/seed_mock.py")

            # 已有令牌集合：防 candidate_key 唯一键冲突（理论不可能，防御性兜底）
            cur.execute("SELECT `候选人键` FROM `候选人授权`")
            existing_keys = {str(r["候选人键"]) for r in cur.fetchall()}

            for spec in ENTERPRISES:
                account = spec["account"]
                _ensure_enterprise_tenant(cur, spec["tenant_id"])
                ent_id = _upsert_enterprise(cur, spec, digest)
                for job in JOBS[account]:
                    _upsert_job(cur, spec["tenant_id"], ent_id, job, parse_jd)
                    n_jobs += 1
                grants = GRANTS[account]
                for level, nos in (("profile", grants["profile"]),
                                   ("contact", grants["contact"])):
                    for no in nos:
                        _, created = _upsert_grant(
                            cur, spec["tenant_id"], 1, found[no], level, existing_keys)
                        if created:
                            n_grants += 1
        conn.commit()
    finally:
        conn.close()

    print(f"演示数据灌入完成（合成数据，门禁 G6 口径）：")
    print(f"  企业 2 家：ENT-DEMO-A（租户{_TENANT_A}）/ ENT-DEMO-B（租户{_TENANT_B}）")
    print(f"  企业岗位：本次处理 {n_jobs} 个（同名已存在则跳过）")
    print(f"  候选人授权：本次新增 {n_grants} 行（已存在则复用原 candidate_key）")
    print("  登录页演示按钮账号：VITE_DEMO_ENTERPRISE_ACCOUNT（web/.env.local，不入库）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
