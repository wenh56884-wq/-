# tests/test_enterprise_deep_link.py
# 职责：/enterprise/jobs 的 HTML 深链与 API 鉴权分流——浏览器直达返回 SPA 壳，API 请求仍走 401。
# 说明：tmp_path 伪造前端构建产物，不依赖真实 web/dist、MySQL 或个人路径；审计打桩不触库。

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.config import get_settings

pytest.importorskip("fastapi")

_INDEX_HTML = ("<!doctype html><html><head><title>qihang-deeplink-probe</title>"
               "</head><body>spa-shell</body></html>")


def _client_with_dist(monkeypatch, tmp_path, *, hosting: bool = True) -> TestClient:
    dist = tmp_path / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text(_INDEX_HTML, encoding="utf-8")
    settings = get_settings().model_copy(
        update={"frontend_dist": str(dist) if hosting else ""})
    monkeypatch.setattr(main_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(main_mod, "audit_event", lambda **kwargs: None)
    return TestClient(main_mod.create_app())


def test_html_deep_link_returns_spa_shell(monkeypatch, tmp_path):
    """浏览器直达（GET + Accept: text/html + 无 Authorization）→ index.html 原样返回。"""
    client = _client_with_dist(monkeypatch, tmp_path)
    resp = client.get("/enterprise/jobs", headers={"Accept": "text/html"})
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.text == _INDEX_HTML


def test_api_json_get_still_requires_auth(monkeypatch, tmp_path):
    """API 口径（Accept: application/json 或默认 */*）无 token → 401 JSON，绝不回页面。"""
    client = _client_with_dist(monkeypatch, tmp_path)
    for headers in ({"Accept": "application/json"}, {}):
        resp = client.get("/enterprise/jobs", headers=headers)
        assert resp.status_code == 401, resp.text
        assert resp.headers["content-type"].startswith("application/json")
        assert "detail" in resp.json()


def test_html_with_bearer_token_goes_through_auth(monkeypatch, tmp_path):
    """带 Authorization 头即按 API 处理：无效 token → 401 JSON，而不是 SPA 壳。"""
    client = _client_with_dist(monkeypatch, tmp_path)
    resp = client.get("/enterprise/jobs", headers={
        "Accept": "text/html", "Authorization": "Bearer not-a-valid-token"})
    assert resp.status_code == 401, resp.text
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.text != _INDEX_HTML


def test_post_jobs_with_html_accept_is_api_not_deep_link(monkeypatch, tmp_path):
    """深链只对 GET/HEAD 生效：POST 即使 Accept: text/html 仍走鉴权 → 401。"""
    client = _client_with_dist(monkeypatch, tmp_path)
    resp = client.post("/enterprise/jobs",
                       json={"title": "后端开发工程师", "jd_text": "Java 后端开发，要求 Java"},
                       headers={"Accept": "text/html"})
    assert resp.status_code == 401, resp.text
    assert resp.headers["content-type"].startswith("application/json")


def test_without_hosting_html_get_is_401(monkeypatch, tmp_path):
    """纯 API 托管（frontend_dist 为空）不挂深链中间件：HTML GET 也按 API 401。"""
    client = _client_with_dist(monkeypatch, tmp_path, hosting=False)
    resp = client.get("/enterprise/jobs", headers={"Accept": "text/html"})
    assert resp.status_code == 401, resp.text
    assert resp.headers["content-type"].startswith("application/json")


def test_known_frontend_page_routes_return_spa_shell(monkeypatch, tmp_path):
    """已知前端页面（各角色首页及静态子路由）GET + text/html 无 token 返回 SPA 壳。"""
    client = _client_with_dist(monkeypatch, tmp_path)
    for path in (
        "/", "/login", "/assistant",
        "/teacher", "/teacher/career", "/teacher/approvals",
        "/student", "/student/academic", "/student/plan",
        "/enterprise", "/enterprise/jobs", "/enterprise/talent", "/enterprise/candidate",
    ):
        resp = client.get(path, headers={"Accept": "text/html"})
        assert resp.status_code == 200, (path, resp.status_code, resp.text)
        assert resp.headers["content-type"].startswith("text/html")
        assert resp.text == _INDEX_HTML, path


def test_spa_page_whitelist_matches_frontend_static_routes():
    """白名单与 web/src/router/index.js 静态路由一致，且不含通配或 API/资源路径。"""
    router_js = (
        Path(__file__).resolve().parent.parent / "web" / "src" / "router" / "index.js"
    ).read_text(encoding="utf-8")
    assert "/:pathMatch(.*)*" in router_js
    for required in ("/login", "/teacher", "/student", "/enterprise",
                     "/enterprise/jobs", "/enterprise/talent", "/enterprise/candidate"):
        assert required in main_mod._SPA_PAGE_PATHS
    for forbidden in ("/health", "/docs", "/redoc", "/openapi.json",
                      "/assets", "/fonts", "/teacher/classes", "/student/warning",
                      "/enterprise/contacts"):
        assert forbidden not in main_mod._SPA_PAGE_PATHS
    assert all(not p.startswith("/assets") and ":" not in p
               for p in main_mod._SPA_PAGE_PATHS)
    # 解析 routes 块中的 path 字段，确认顶层非通配静态路由均在白名单内
    routes_block = router_js.split("const routes = [", 1)[1].split(
        "const router = createRouter(", 1)[0]
    routes_block = re.sub(r"//[^\n]*", "", routes_block)
    for raw in re.findall(r"\bpath:\s*['\"]([^'\"]+)['\"]", routes_block):
        if raw.startswith("/") and ":" not in raw:
            assert raw in main_mod._SPA_PAGE_PATHS, raw


def test_unknown_html_get_does_not_bypass_business_api(monkeypatch, tmp_path):
    """非白名单业务 GET 即使带 Accept: text/html + 无 token，也走鉴权 401 JSON 而非 SPA 壳。"""
    client = _client_with_dist(monkeypatch, tmp_path)
    for path in (
        "/teacher/warnings",
        "/teacher/classes",
        "/teacher/career-search",
        "/student/warning",
        "/student/recommendations",
        "/student/jobs/search",
        "/enterprise/contacts",
        "/enterprise/candidates/some-candidate-key",
        "/enterprise/candidates/some-candidate-key/contact-status",
        "/applications/mine",
        "/notifications/push/status",
    ):
        resp = client.get(path, headers={"Accept": "text/html"})
        assert resp.status_code == 401, (path, resp.status_code, resp.text)
        assert resp.headers["content-type"].startswith("application/json"), path
        assert resp.text != _INDEX_HTML, path
        assert "detail" in resp.json(), path


def test_health_docs_openapi_and_unknown_api_not_intercepted(monkeypatch, tmp_path):
    """/health、/docs、/openapi.json 与未知 /api 路径不被深链中间件截成 index.html。"""
    monkeypatch.setattr(main_mod, "_check_mysql", lambda: "ok")
    monkeypatch.setattr(main_mod, "_check_duckdb", lambda: "ok")
    client = _client_with_dist(monkeypatch, tmp_path)

    health = client.get("/health", headers={"Accept": "text/html"})
    assert health.status_code == 200
    assert health.headers["content-type"].startswith("application/json")
    assert health.json()["status"] == "ok"

    openapi = client.get("/openapi.json", headers={"Accept": "text/html"})
    assert openapi.status_code == 200
    assert openapi.headers["content-type"].startswith("application/json")
    assert "openapi" in openapi.json()

    docs = client.get("/docs", headers={"Accept": "text/html"})
    assert docs.status_code == 200
    assert docs.text != _INDEX_HTML
    assert "Swagger UI" in docs.text

    unknown_api = client.get("/api/definitely-not-exist", headers={"Accept": "text/html"})
    assert unknown_api.status_code == 404
    assert unknown_api.headers["content-type"].startswith("application/json")
    assert unknown_api.json() == {"detail": "Not Found"}


def test_static_files_and_unknown_paths_follow_original_fallback(monkeypatch, tmp_path):
    """静态资源文件原样返回；未知路径不在深链短路，未开托管时仍走原 404 JSON。"""
    client = _client_with_dist(monkeypatch, tmp_path)
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(exist_ok=True)
    (dist / "assets" / "app.js").write_text("console.log('real-asset')", encoding="utf-8")
    (dist / "fonts").mkdir(exist_ok=True)
    (dist / "fonts" / "font.woff2").write_bytes(b"real-font-bytes")
    (dist / "robots.txt").write_text("User-agent: *", encoding="utf-8")

    for path, expected in (
        ("/assets/app.js", "console.log('real-asset')"),
        ("/fonts/font.woff2", "real-font-bytes"),
        ("/robots.txt", "User-agent: *"),
    ):
        resp = client.get(path, headers={"Accept": "text/html"})
        assert resp.status_code == 200, path
        assert resp.text != _INDEX_HTML, path
        assert expected in resp.text, path

    # 纯 API 模式下未知路径保持原 404 JSON，不返回 index.html
    api_only = _client_with_dist(monkeypatch, tmp_path, hosting=False)
    unknown = api_only.get("/definitely-not-exist", headers={"Accept": "text/html"})
    assert unknown.status_code == 404
    assert unknown.headers["content-type"].startswith("application/json")
    assert unknown.json() == {"detail": "Not Found"}
