# -*- coding: utf-8 -*-
# 职责：对「评委视角」的若干前端页面批量截图 + 基础视觉度量（横向溢出 / 首屏高度 / 控制台错误），
#      供美化前后对照。只读前端产物，不改任何页面文件。
# 用法：
#   .venv\Scripts\python.exe scripts/ui_audit_shots.py
#   QH_ROUTES=/student,/student/opportunity .venv\Scripts\python.exe scripts/ui_audit_shots.py
# 环境变量：QH_BACKEND(默认 8000)、QH_FRONTEND(默认 5173)、QH_ACCOUNT(学生 AI20230001)、
#          QH_PASSWORD(123456h)、QH_ROUTES(逗号分隔)、QH_WIDTHS(逗号分隔，默认 1440x900,1920x1080)、
#          QH_TAG(截图文名前缀，默认 audit)
"""多页面视觉审计截图。

为什么要单独写一个：既有 scripts/innov_shot_check.py 只盯「创新全景」一页，且断言写死
`.innovation-hub`/`.kpi-card`。美化要覆盖登录页、学生首页、机会库、面试、规划等多页，
需要同一套登录注入 + /api 转发能力，但选择器与度量要通用。
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Route, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BACKEND = os.environ.get("QH_BACKEND", "http://127.0.0.1:8000").rstrip("/")
FRONTEND = os.environ.get("QH_FRONTEND", "http://localhost:5173").rstrip("/")
ACCOUNT = os.environ.get("QH_ACCOUNT", "AI20230001")
PASSWORD = os.environ.get("QH_PASSWORD", "123456h")
ROLE = os.environ.get("QH_ROLE", "teacher" if ACCOUNT.startswith("T") else "student")
TAG = os.environ.get("QH_TAG", "audit")
SHOTS = ROOT / "shots"

DEFAULT_ROUTES = (
    "/login",
    "/student",
    "/student/opportunity",
    "/student/interview",
    "/student/plan",
    "/student/innovation",
)
ROUTES = [r.strip() for r in os.environ.get("QH_ROUTES", ",".join(DEFAULT_ROUTES)).split(",") if r.strip()]
WIDTHS: list[tuple[int, int]] = []
for item in os.environ.get("QH_WIDTHS", "1440x900,1920x1080").split(","):
    item = item.strip()
    if not item:
        continue
    w, _, h = item.partition("x")
    WIDTHS.append((int(w), int(h or 900)))


def _host_port(url: str) -> tuple[str, int]:
    parsed = urlparse(url)
    return parsed.hostname or "127.0.0.1", parsed.port or (443 if parsed.scheme == "https" else 80)


def _port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def login() -> dict[str, Any]:
    req = urllib.request.Request(
        BACKEND + "/auth/login",
        data=json.dumps({"role": ROLE, "account": ACCOUNT, "password": PASSWORD}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


def make_api_proxy() -> Any:
    """页面 /api/* 服务端转发到后端（去掉 /api 前缀），绕开 vite 代理与 CORS。"""
    drop_req = {"host", "accept-encoding", "content-length", "connection"}
    drop_resp = {"content-encoding", "content-length", "transfer-encoding", "connection"}

    def handler(route: Route) -> None:
        request = route.request
        parsed = urlparse(request.url)
        path = parsed.path
        path = path[len("/api"):] if path.startswith("/api") else path
        target = BACKEND + (path or "/") + (f"?{parsed.query}" if parsed.query else "")
        headers = {k: v for k, v in request.headers.items() if k.lower() not in drop_req}
        body = request.post_data_buffer
        try:
            req = urllib.request.Request(target, data=body, headers=headers, method=request.method)
            with urllib.request.urlopen(req, timeout=60) as resp:
                rh = {k: v for k, v in resp.headers.items() if k.lower() not in drop_resp}
                route.fulfill(status=resp.status, headers=rh, body=resp.read())
        except urllib.error.HTTPError as exc:
            rh = {k: v for k, v in exc.headers.items() if k.lower() not in drop_resp}
            route.fulfill(status=exc.code, headers=rh, body=exc.read())
        except Exception as exc:  # noqa: BLE001 - 转发失败如实回 502，便于看到报错而非静默
            route.fulfill(status=502, contentType="application/json",
                          body=json.dumps({"detail": f"api proxy error: {exc}"}))

    return handler


def goto_mounted(page: Any, url: str, selector: str = "#app > *", tries: int = 4) -> bool:
    for _ in range(tries):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_selector(selector, state="attached", timeout=20000)
            return True
        except Exception:  # noqa: BLE001 - vite 首次依赖优化会整页重载，重试
            continue
    return False


MEASURE_JS = """() => {
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const cards = Array.from(document.querySelectorAll('.el-card')).filter(vis);
  const canvases = Array.from(document.querySelectorAll('canvas')).filter(vis);
  const h1 = document.querySelector('h1, .el-page-header__content, .page-title');
  const empty = Array.from(document.querySelectorAll('.el-empty')).filter(vis).length;
  return {
    path: location.pathname + location.search,
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
    scrollHeight: document.documentElement.scrollHeight,
    card_count: cards.length,
    canvas_count: canvases.length,
    empty_count: empty,
    title: h1 ? (h1.textContent || '').trim().slice(0, 40) : '',
    body_text_len: (document.body.innerText || '').length,
  };
}"""


def run() -> dict[str, Any]:
    host, port = _host_port(FRONTEND)
    if not _port_open(host, port):
        raise RuntimeError(f"前端 {FRONTEND} 未启动（先 npm run dev）")
    host, port = _host_port(BACKEND)
    if not _port_open(host, port):
        raise RuntimeError(f"后端 {BACKEND} 未启动")

    session = login()
    token = session["access_token"]
    role = session.get("role", ROLE)
    tenant_id = session.get("tenant_id")
    student_no = session.get("student_no")
    SHOTS.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    rows: list[dict[str, Any]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-proxy-server"])
        context = browser.new_context(viewport={"width": WIDTHS[0][0], "height": WIDTHS[0][1]})
        context.route(re.compile(r"^https?://[^/]+/api/"), make_api_proxy())
        page = context.new_page()
        page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        if not goto_mounted(page, FRONTEND + "/login"):
            raise RuntimeError("前端登录页未能挂载（见 vite 终端日志）")
        page.evaluate(
            """([t, r, tid, sno]) => {
              localStorage.setItem('qh_token', t);
              localStorage.setItem('qh_role', r);
              if (tid !== null && tid !== undefined) localStorage.setItem('qh_tenant_id', String(tid));
              if (sno) localStorage.setItem('qh_student_no', String(sno));
            }""",
            [token, role, tenant_id, student_no],
        )

        for route in ROUTES:
            for width, height in WIDTHS:
                page.set_viewport_size({"width": width, "height": height})
                before = len(errors)
                mounted = goto_mounted(page, FRONTEND + route)
                # 等接口与图表落地：先等网络静默，再给 ECharts 一次绘制余量
                try:
                    page.wait_for_load_state("networkidle", timeout=12000)
                except Exception:  # noqa: BLE001 - 长轮询页面可能永不 idle，按超时继续
                    pass
                page.wait_for_timeout(1500)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(700)
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(300)
                metrics = page.evaluate(MEASURE_JS)
                slug = route.strip("/").replace("/", "_").replace("?", "_") or "root"
                shot = SHOTS / f"{TAG}_{slug}_{width}.png"
                page.screenshot(path=str(shot), full_page=True)
                viewport_shot = SHOTS / f"{TAG}_{slug}_{width}_fold.png"
                page.screenshot(path=str(viewport_shot), full_page=False)
                rows.append({
                    "route": route, "width": width, "height": height,
                    "mounted": mounted,
                    "on_route": metrics["path"].startswith(route.split("?")[0]),
                    "scrollWidth": metrics["scrollWidth"], "innerWidth": metrics["innerWidth"],
                    "overflow": metrics["scrollWidth"] > metrics["innerWidth"] + 1,
                    "scrollHeight": metrics["scrollHeight"],
                    "fold_ratio": round(height / max(1, metrics["scrollHeight"]), 2),
                    "cards": metrics["card_count"], "canvas": metrics["canvas_count"],
                    "empty": metrics["empty_count"], "title": metrics["title"],
                    "text_len": metrics["body_text_len"],
                    "new_errors": len(errors) - before,
                    "shot": str(shot.relative_to(ROOT)),
                    "fold_shot": str(viewport_shot.relative_to(ROOT)),
                })
        browser.close()

    return {"backend": BACKEND, "frontend": FRONTEND, "account": ACCOUNT, "role": role,
            "rows": rows, "error_count": len(errors), "errors": errors[:25]}


def main() -> int:
    try:
        result = run()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    bad = [r for r in result["rows"] if r["overflow"] or not r["mounted"] or not r["on_route"]]
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
