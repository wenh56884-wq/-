# deploy/db_sync.py
# 职责：本地 MySQL <-> 云端 MySQL 的表结构与数据同步，杜绝「本地有云端没有」的坑。
#
# 背景（2026-11-25 两次真实事故固化）：
#   1. 云端缺 `投递记录` 表 → 机会库 500。根因：新功能只落了本地库，云端没跑迁移。
#   2. 云端建表用 docker exec mysql（客户端 latin1），UTF-8 中文表名被双重编码成
#      乱码表名，应用 utf8mb4 连接看不到 → 仍然 500。
#
# 三种用法（在 D:/qihang 下执行）：
#   .venv/Scripts/python.exe deploy/db_sync.py diff            # 只比较结构差异，不动任何数据
#   .venv/Scripts/python.exe deploy/db_sync.py sync            # 本地整库 -> 云端重灌（云端先自动备份）
#   .venv/Scripts/python.exe deploy/db_sync.py apply <xx.sql>  # 云端执行单个 DDL 文件（强制 utf8mb4 + 乱码表名校验）
#
# 固化的防坑措施：
#   - 所有 mysql 客户端一律 --default-character-set=utf8mb4（杜绝 latin1 乱码表名）
#   - 上传后 md5 双端校验（杜绝传坏文件）
#   - 重灌前先把云端库备份到 /opt/qihang_db_backup_<时间戳>.sql.gz（可回滚）
#   - 重灌后逐一比对表名集合 + 探测乱码表名（非 ASCII 名做 latin1<->utf8 双向解码检测）
#   - 校验行数抽样（岗位/学生）与本地一致才放行

from __future__ import annotations

import gzip
import hashlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

# ---------------- 配置（改动环境时只动这里） ----------------
PROJECT = Path(__file__).resolve().parents[1]

LOCAL_MYSQLDUMP = r"D:/mysql/bin/mysqldump.exe"
LOCAL_DB = dict(host="127.0.0.1", port=3306, user="root", password="123456", db="qihang")

CLOUD_HOST = "101.34.254.115"
SSH_KEY = str(Path.home() / ".ssh" / "qihang_deploy")
SSH_USER = "root"
CLOUD_MYSQL_CONTAINER = "qihang-mysql"
CLOUD_MYSQL_ROOT_PWD = "qihang_root_2026"
CLOUD_DB = "qihang"
CLOUD_APP_DIR = "/opt/qihang"
SAMPLE_CHECK = (("岗位", 2900), ("学生", 9000))  # (表, 本地行数下限)

# 乱码探测器：双重编码的中文表名满足「能 latin1 编码 -> 再 utf8 解码得到中文」
def _is_mojibake(name: str) -> bool:
    if all(ord(c) < 128 for c in name):
        return False
    try:
        raw = name.encode("latin1")
    except UnicodeEncodeError:
        return False  # 无法 latin1 编码 => 本来就是正常 utf8 名
    try:
        decoded = raw.decode("utf8")
    except UnicodeDecodeError:
        return False
    return decoded != name and any("\u4e00" <= c <= "\u9fff" for c in decoded)


def _ssh(cmd: str, timeout: int = 300, check: bool = True) -> str:
    """在云端执行 shell 命令，返回 stdout。"""
    r = subprocess.run(
        ["ssh", "-i", SSH_KEY, "-o", "StrictHostKeyChecking=no",
         f"{SSH_USER}@{CLOUD_HOST}", cmd],
        capture_output=True, text=True, timeout=timeout,
    )
    out = r.stdout
    # 滤掉 OpenSSH 的 post-quantum 提示噪音
    out = "\n".join(l for l in out.splitlines()
                    if "post-quantum" not in l and "decrypt later" not in l
                    and "upgraded" not in l)
    if check and r.returncode != 0:
        sys.exit(f"[fail] 云端命令失败(exit={r.returncode}): {cmd}\n{out}\n{r.stderr[-800:]}")
    return out


def _local_tables() -> dict[str, list[tuple[str, str]]]:
    """本地：{表名: [(列名, 类型), ...]}，用 pymysql 直连。"""
    import pymysql
    conn = pymysql.connect(**{k: LOCAL_DB[k] for k in ("host", "port", "user", "password")},
                           database=LOCAL_DB["db"], charset="utf8mb4")
    cur = conn.cursor()
    cur.execute(
        "SELECT table_name, column_name, column_type FROM information_schema.columns "
        "WHERE table_schema=%s ORDER BY table_name, ordinal_position", (LOCAL_DB["db"],))
    tables: dict[str, list[tuple[str, str]]] = {}
    for t, c, ty in cur.fetchall():
        tables.setdefault(t, []).append((c, ty))
    conn.close()
    return tables


def _cloud_tables() -> dict[str, list[tuple[str, str]]]:
    """云端：docker exec mysql（utf8mb4）读 information_schema，TSV 解析。"""
    sql = ("SELECT table_name, HEX(table_name), column_name, column_type "
           "FROM information_schema.columns WHERE table_schema='%s' "
           "ORDER BY table_name, ordinal_position" % CLOUD_DB)
    out = _ssh(
        f"docker exec {CLOUD_MYSQL_CONTAINER} mysql -uroot -p{CLOUD_MYSQL_ROOT_PWD} "
        f"--default-character-set=utf8mb4 -N -e \"{sql}\" 2>/dev/null",
        timeout=120,
    )
    tables: dict[str, list[tuple[str, str]]] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        _raw, hexname, c, ty = parts
        # 表名按 HEX 原样还原，绕开任何客户端转码歧义
        try:
            t = bytes.fromhex(hexname).decode("utf8", "replace")
        except ValueError:
            continue
        tables.setdefault(t, []).append((c, ty))
    return tables


def _report_mojibake(tables: dict[str, list], side: str) -> list[str]:
    bad = [t for t in tables if _is_mojibake(t)]
    for t in bad:
        print(f"  [!!] {side} 检测到乱码表名: {t!r}  <- 需要删除重建")
    return bad


def cmd_diff() -> None:
    print("== 结构对比（只读，不动数据）==")
    local, cloud = _local_tables(), _cloud_tables()
    print(f"本地 {len(local)} 表 / 云端 {len(cloud)} 表")

    only_local = sorted(set(local) - set(cloud))
    only_cloud = sorted(set(cloud) - set(local))
    if only_local:
        print(f"\n[!!] 云端缺 {len(only_local)} 张表（跑 sync 修复）:")
        for t in only_local:
            print(f"  - {t}")
    if only_cloud:
        print(f"\n[!!] 云端多出 {len(only_cloud)} 张表（本地已删，下次 sync 会清掉）:")
        for t in only_cloud:
            print(f"  - {t}")

    diff_cols = []
    for t in sorted(set(local) & set(cloud)):
        if dict(local[t]).keys() != dict(cloud[t]).keys():
            miss = set(local[t]) - set(cloud[t])
            extra = set(cloud[t]) - set(local[t])
            diff_cols.append((t, miss, extra))
    if diff_cols:
        print(f"\n[!!] {len(diff_cols)} 张表列结构不一致:")
        for t, miss, extra in diff_cols:
            if miss:
                print(f"  - {t} 云端缺列: {[c for c, _ in miss]}")
            if extra:
                print(f"  - {t} 云端多列: {[c for c, _ in extra]}")

    bad_l, bad_c = _report_mojibake(local, "本地"), _report_mojibake(cloud, "云端")

    if not (only_local or only_cloud or diff_cols or bad_l or bad_c):
        print("\n[OK] 本地与云端结构完全一致，无乱码表名")


def cmd_sync() -> None:
    t0 = time.time()
    print("== 整库同步：本地 -> 云端 ==")

    # 1) 本地 dump（utf8mb4，含 DROP DATABASE 保证云端干净重建）
    tmp = Path(PROJECT / "logs" / "qihang_sync.sql.gz")
    tmp.parent.mkdir(exist_ok=True)
    print(f"[1/6] 本地导出 {LOCAL_DB['db']} ...")
    dump_raw = tmp.with_suffix("")
    r = subprocess.run(
        [LOCAL_MYSQLDUMP, f"-h{LOCAL_DB['host']}", f"-P{LOCAL_DB['port']}",
         f"-u{LOCAL_DB['user']}", f"-p{LOCAL_DB['password']}",
         "--default-character-set=utf8mb4", "--single-transaction",
         "--add-drop-database", "--databases", LOCAL_DB["db"],
         "--routines", "--triggers"],
        stdout=open(dump_raw, "wb"), stderr=subprocess.PIPE, timeout=600,
    )
    if r.returncode != 0:
        sys.exit(f"[fail] mysqldump 失败: {r.stderr.decode(errors='replace')[-500:]}")
    with open(dump_raw, "rb") as f, gzip.open(tmp, "wb", compresslevel=6) as g:
        shutil.copyfileobj(f, g)
    dump_raw.unlink()
    md5_local = hashlib.md5(tmp.read_bytes()).hexdigest()
    print(f"      {tmp.stat().st_size / 1048576:.1f} MB gz, md5={md5_local[:12]}...")

    # 2) 上传 + md5 校验
    print("[2/6] 上传云端 ...")
    remote_gz = "/tmp/qihang_sync.sql.gz"
    subprocess.run(
        ["scp", "-i", SSH_KEY, "-o", "StrictHostKeyChecking=no",
         str(tmp), f"{SSH_USER}@{CLOUD_HOST}:{remote_gz}"],
        capture_output=True, timeout=600, check=True,
    )
    md5_remote = _ssh(f"md5sum {remote_gz}").split()[0]
    if md5_remote != md5_local:
        sys.exit("[fail] md5 不一致，上传损坏，终止")
    print("      md5 双端一致")

    # 3) 云端先备份（可回滚）
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup = f"/opt/qihang_db_backup_{ts}.sql.gz"
    print(f"[3/6] 云端现状备份 -> {backup} ...")
    _ssh(f"docker exec {CLOUD_MYSQL_CONTAINER} sh -c "
         f"\"mysqldump -uroot -p{CLOUD_MYSQL_ROOT_PWD} --default-character-set=utf8mb4 "
         f"--single-transaction --databases {CLOUD_DB} | gzip > {backup}\"", timeout=600)

    # 4) 重灌（gunzip 管道 + utf8mb4，这次的坑点）
    print("[4/6] 云端重灌 ...")
    _ssh(f"gunzip -c {remote_gz} | docker exec -i {CLOUD_MYSQL_CONTAINER} "
         f"mysql -uroot -p{CLOUD_MYSQL_ROOT_PWD} --default-character-set=utf8mb4",
         timeout=600)

    # 5) 校验：表数 + 表名集合 + 抽样行数 + 乱码探测
    print("[5/6] 校验 ...")
    local, cloud = _local_tables(), _cloud_tables()
    if set(local) != set(cloud):
        miss = sorted(set(local) - set(cloud))
        extra = sorted(set(cloud) - set(local))
        sys.exit(f"[fail] 表集合不一致！云端缺:{miss} 多出:{extra}")
    if _report_mojibake(cloud, "云端"):
        sys.exit("[fail] 存在乱码表名，请检查")

    import pymysql
    conn = pymysql.connect(**{k: LOCAL_DB[k] for k in ("host", "port", "user", "password")},
                           database=LOCAL_DB["db"], charset="utf8mb4")
    cur = conn.cursor()
    for table, min_rows in SAMPLE_CHECK:
        cur.execute(f"SELECT COUNT(*) FROM `{table}`")
        n = cur.fetchone()[0]
        cn = _ssh(f"docker exec {CLOUD_MYSQL_CONTAINER} mysql -uroot -p{CLOUD_MYSQL_ROOT_PWD} "
                  f"--default-character-set=utf8mb4 -N -e \"SELECT COUNT(*) FROM "
                  f"{CLOUD_DB}.{table}\" 2>/dev/null").strip()
        if not cn.isdigit() or int(cn) < min_rows or int(cn) != n:
            sys.exit(f"[fail] 抽样不一致 {table}: 本地={n} 云端={cn}")
        print(f"      {table}: 本地={n} 云端={cn} ✓")
    conn.close()

    _ssh(f"rm -f {remote_gz}")
    print(f"[6/6] 完成，用时 {time.time() - t0:.0f}s。云端备份保留在 {backup}")


def cmd_apply(sql_file: str) -> None:
    """云端执行单个 DDL 文件：强制 utf8mb4 + 执行后乱码表名探测。"""
    p = Path(sql_file)
    if not p.exists():
        sys.exit(f"[fail] 找不到 {p}")
    before = set(_cloud_tables())
    print(f"== 云端执行 {p.name}（utf8mb4）==")
    remote_sql = f"/tmp/{p.name}"
    subprocess.run(["scp", "-i", SSH_KEY, "-o", "StrictHostKeyChecking=no",
                    str(p), f"{SSH_USER}@{CLOUD_HOST}:{remote_sql}"],
                   capture_output=True, timeout=120, check=True)
    _ssh(f"docker cp {remote_sql} {CLOUD_MYSQL_CONTAINER}:/tmp/ && "
         f"docker exec {CLOUD_MYSQL_CONTAINER} mysql -uroot -p{CLOUD_MYSQL_ROOT_PWD} "
         f"--default-character-set=utf8mb4 {CLOUD_DB} < /tmp/{p.name} && "
         f"docker exec {CLOUD_MYSQL_CONTAINER} rm -f /tmp/{p.name} && "
         f"rm -f {remote_sql}", timeout=300)
    after = set(_cloud_tables())
    new_tables = sorted(after - before)
    if new_tables:
        print(f"新增表: {new_tables}")
    if _report_mojibake({t: after[t] for t in new_tables} if new_tables else {}, "云端"):
        sys.exit("[fail] 新表名乱码！检查 SQL 文件编码（必须 UTF-8 无 BOM）")
    print("[OK] 执行完成，无乱码表名")


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "diff":
        cmd_diff()
    elif action == "sync":
        cmd_sync()
    elif action == "apply" and len(sys.argv) > 2:
        cmd_apply(sys.argv[2])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
