# tests/test_local_startup_acceptance.py
# 职责：本地部署启动验收——安全配置门禁、/health 真实连通、本地登录、企业主线 API、
#       前端托管（web/dist 静态契约 + SPA 回落）与 Vite 代理本地化自检。
# 说明：MySQL/演示口令/构建产物不可用时对应用例 skip，不硬写；全部请求走 TestClient，
#       无真实网络外呼；公网演示（PUBLIC_DEMO_*、start_public_demo、dist-cloud）相关
#       用例已删除，并有守卫用例防止测试侧重新引入公网依赖。
from __future__ import annotations

import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pymysql  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

pytest.importorskip("fastapi")

from app.auth import validate_security_config  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _mysql_ok() -> bool:
    try:
        s = get_settings()
        conn = pymysql.connect(host=s.mysql_host, port=s.mysql_port,
                               user=s.mysql_user,
                               password=s.mysql_password,
                               database=s.mysql_db, charset="utf8mb4")
        conn.close()
        return True
    except Exception:
        return False


requires_mysql = pytest.mark.skipif(not _mysql_ok(), reason="本地 MySQL 不可用")


def _has_demo_password() -> bool:
    return bool(str(get_settings().demo_password or "").strip())


requires_demo_password = pytest.mark.skipif(
    not _has_demo_password(), reason="DEMO_PASSWORD 未配置（本地演示账号口令）")


def _dist_is_mounted() -> bool:
    return get_settings().frontend_dist_obj is not None


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


# ---------------- 1. 启动安全门禁（离线） ----------------
def test_security_config_validates_at_startup():
    """强 JWT_SECRET 通过校验；弱密钥 fail-closed（本地启动的第一道闸）。"""
    validate_security_config(Settings(jwt_secret="0" * 32))  # 不抛异常即通过
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_security_config(Settings(jwt_secret="short"))


# ---------------- 2. /health 真实连通（需本地 MySQL） ----------------
@requires_mysql
def test_health_reports_local_stack_ok(client):
    """/health 必须真实检测 MySQL 与 DuckDB：本地全绿才允许 status=ok。"""
    body = client.get("/health").json()
    assert set(body) == {"status", "db", "duckdb", "llm"}, body
    assert body["db"] == "ok" and body["duckdb"] == "ok"
    assert body["status"] == "ok"


# ---------------- 3. 本地登录（需 MySQL + 演示口令） ----------------
def _login(client: TestClient, role: str, account: str):
    password = str(get_settings().demo_password)
    return client.post("/auth/login",
                       json={"role": role, "account": account, "password": password})


@requires_mysql
@requires_demo_password
def test_local_login_all_roles(client):
    """教师/学生/企业三角色用本地库账号 + DEMO_PASSWORD 登录成功；错口令 401。"""
    for role, account in (("teacher", "T001"), ("student", "AI20230001"),
                          ("enterprise", "ENT-DEMO-A")):
        resp = _login(client, role, account)
        assert resp.status_code == 200, (role, resp.text)
        body = resp.json()
        assert body["role"] == role and body["access_token"]
        assert body["tenant_id"] > 0
    # 错口令必须 401（标准认证语义，无共享口令后门）
    resp = client.post("/auth/login", json={
        "role": "student", "account": "AI20230001",
        "password": str(get_settings().demo_password) + "x"})
    assert resp.status_code == 401


@requires_mysql
@requires_demo_password
def test_tokens_hit_role_guards(client):
    """三个角色 token 的角色闸门语义：教师/学生 token 进企业端一律 403，无 token 401。"""
    teacher_token = _login(client, "teacher", "T001").json()["access_token"]
    student_token = _login(client, "student", "AI20230001").json()["access_token"]
    payload = {"jd_text": "数据分析师：熟悉 SQL 与 Python 数据分析"}
    resp_t = client.post("/enterprise/candidates/search", json=payload,
                         headers={"Authorization": f"Bearer {teacher_token}"})
    resp_s = client.post("/enterprise/candidates/search", json=payload,
                         headers={"Authorization": f"Bearer {student_token}"})
    resp_a = client.post("/enterprise/candidates/search", json=payload)
    assert resp_t.status_code == 403 and resp_s.status_code == 403
    assert resp_a.status_code == 401


# ---------------- 4. 企业主线 API（需 MySQL + 演示口令；演示池可空，只锁契约） ----------------
@requires_mysql
@requires_demo_password
def test_enterprise_mainline_apis(client):
    """JD 解析（纯引擎）→ 岗位列表 → 按岗找人：主线全链路契约 + PII 不出域。"""
    token = _login(client, "enterprise", "ENT-DEMO-A").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    parsed = client.post("/enterprise/jobs/parse",
                         json={"jd_text": "数据分析师：熟悉 SQL 与 Python 数据分析，平均分 85"},
                         headers=headers)
    assert parsed.status_code == 200, parsed.text
    spec = parsed.json()["parsed_jd"]
    assert spec["direction"] == "数据"
    assert spec["min_academic_score"] == 85.0

    jobs = client.get("/enterprise/jobs", headers=headers)
    assert jobs.status_code == 200, jobs.text
    assert {"items", "total", "page", "page_size"} <= set(jobs.json())

    search = client.post("/enterprise/candidates/search",
                         json={"jd_text": "数据分析师：熟悉 SQL 与 Python 数据分析",
                               "top_n": 10},
                         headers=headers)
    assert search.status_code == 200, search.text
    body = search.json()
    assert {"job_id", "term", "engine_version", "candidate_cnt", "items", "note"} <= set(body)

    def _no_pii(node) -> None:
        if isinstance(node, dict):
            bad = {"student_no", "student_ref", "name", "full_name", "phone",
                   "mobile", "email"}
            for key, value in node.items():
                assert str(key).lower() not in bad, f"PII 键泄露: {key}"
                _no_pii(value)
        elif isinstance(node, list):
            for value in node:
                _no_pii(value)

    _no_pii(body)
    for item in body["items"]:
        assert item["display_name"].endswith("*")


# ---------------- 5. 前端托管契约（web/dist 存在时） ----------------
@pytest.mark.skipif(not _dist_is_mounted(), reason="web/dist 未构建")
def test_frontend_dist_static_contract(client):
    """dist 托管：index.html 可达、前端路由 SPA 回落、API 不被静态挂载遮蔽。"""
    index = client.get("/index.html")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    spa = client.get("/teacher/career")
    assert spa.status_code == 200
    assert "text/html" in spa.headers["content-type"]
    api = client.post("/enterprise/candidates/search", json={"jd_text": "Java 后端开发"})
    assert api.status_code == 401  # 挂载了静态页也不得吞掉 API 鉴权


# ---------------- 6. Vite 代理本地化（离线，读配置源码） ----------------
def test_vite_proxy_targets_local_only():
    """开发代理 target 只允许指向本地后端：公网演示地址不得回归。"""
    config = (_ROOT / "web" / "vite.config.js").read_text(encoding="utf-8")
    targets = re.findall(r"target:\s*['\"]([^'\"]+)['\"]", config)
    assert targets, "vite.config.js 未找到代理 target"
    for target in targets:
        assert target.startswith(("http://127.0.0.1", "http://localhost")), target
    assert "'/api'" in config, "应保留 /api 代理块（Vite 代理模式）"


# ---------------- 7. 测试侧公网依赖守卫（离线，自检其余测试文件） ----------------
_BANNED_TOKENS = ("start_public_demo", "dist-cloud", "PUBLIC_DEMO_",
                  "public_demo", "fp_backend", "fp_web")
_NETWORK_CALL = re.compile(
    r"(?:\brequests\b|\bhttpx\b)\s*\.\s*(?:get|post|put|delete|head|patch)\s*\("
    r"|urllib\.request|urlopen|socket\.create_connection|telnetlib|ftplib")


def test_no_public_demo_or_remote_dependencies_in_tests():
    """tests/ 内不得再引用公网演示产物，也不得发起真实网络调用（fixture 假数据 URL 除外）。"""
    tests_dir = Path(__file__).resolve().parent
    offenders: list[str] = []
    for path in sorted(tests_dir.glob("test_*.py")):
        if path.name == Path(__file__).name:
            # 本文件以字面量清单自检其余文件，自身不含远程地址与业务调用
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in _BANNED_TOKENS:
            if token in text:
                offenders.append(f"{path.name}: 公网演示残留 {token}")
        for match in _NETWORK_CALL.finditer(text):
            offenders.append(f"{path.name}: 疑似真实网络调用 {match.group(0)!r}")
    assert offenders == [], "\n".join(offenders)
