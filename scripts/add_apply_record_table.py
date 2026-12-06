# scripts/add_apply_record_table.py
# 职责：幂等建表——「投递记录」保存学生自行录入的真实投递与进展（只存条目，不做任何比率计算）。
# 用法：手动执行；应用启动时不自动跑，表已存在则直接跳过，不 DROP、不改动既有数据。

from __future__ import annotations

import pymysql

from app.config import get_settings


def _table_exists(cur, table: str) -> bool:
    cur.execute(
        "SELECT COUNT(*) AS n FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s",
        (table,))
    row = cur.fetchone() or {}
    return int(row.get("n") or 0) > 0


def main() -> None:
    settings = get_settings()
    conn = pymysql.connect(
        host=settings.mysql_host, port=settings.mysql_port,
        user=settings.mysql_user, password=settings.mysql_password,
        database=settings.mysql_db, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor)
    try:
        with conn.cursor() as cur:
            if _table_exists(cur, "投递记录"):
                print("`投递记录` 已存在，跳过")
                return
            cur.execute(
                "CREATE TABLE `投递记录` ("
                "`编号` BIGINT NOT NULL AUTO_INCREMENT,"
                "`租户ID` INT NOT NULL,"
                "`学号` VARCHAR(32) NOT NULL,"
                "`岗位编号` VARCHAR(64) NULL,"
                "`公司名称` VARCHAR(120) NOT NULL,"
                "`岗位名称` VARCHAR(120) NOT NULL,"
                "`渠道` VARCHAR(16) NOT NULL DEFAULT '其他',"
                "`投递日期` DATE NOT NULL,"
                "`状态` VARCHAR(16) NOT NULL DEFAULT '已投递',"
                "`状态更新日期` DATE NULL,"
                "`备注` VARCHAR(500) NULL,"
                "`创建时间` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,"
                "`更新时间` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP "
                "ON UPDATE CURRENT_TIMESTAMP,"
                "PRIMARY KEY (`编号`),"
                "KEY `idx_tenant_student` (`租户ID`,`学号`,`投递日期`)"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci "
                "COMMENT='投递记录'")
        conn.commit()
        print("已创建 `投递记录` 表（含 idx_tenant_student 索引）")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
