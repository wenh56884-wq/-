# tests/test_startup_launcher_contract.py
# 职责：scripts/start_qihang.bat 一键启动器最终契约——--check 预检模式（成功/失败路径）、
#       仅绑 127.0.0.1、venv/.env 缺失 fail-fast、前端缺失先构建且构建失败拒绝 API-only
#       放行、全非交互、端口参数口。
# 说明：启动器轮询 /health 直到 status/db/duckdb 全 ok（有界 ~60s），该契约也在本文件断言；
#       test_local_startup_acceptance.py 对真实服务另做端到端断言。
# 执行：结构契约离线；执行类用例把启动器复制到 pytest tmp_path 构造缺失环境（.venv 用
#       sys.executable 及其 pyvenv.cfg 复制，保证 python --version 可跑），全部机器无关，
#       不硬编码任何路径或口令。
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS = _ROOT / "scripts"
_NON_LAUNCHER = re.compile(r"smoke|test|verify|patch|shot|watch|init|build", re.I)


def _discover_launcher() -> Path | None:
    """服务启动器 = scripts/ 下含 uvicorn 启动命令的 .bat/.ps1（排除冒烟/校验类脚本）。"""
    if not _SCRIPTS.is_dir():
        return None
    for path in sorted(_SCRIPTS.iterdir()):
        if path.suffix.lower() not in (".bat", ".ps1"):
            continue
        if _NON_LAUNCHER.search(path.name):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "app.main:app" in text and "uvicorn" in text:
            return path
    return None


LAUNCHER = _discover_launcher()
launcher_missing = pytest.mark.skipif(
    LAUNCHER is None,
    reason="启动器尚未落位（scripts/ 下无含 uvicorn 启动命令的 .bat/.ps1）")


def _read_launcher() -> str:
    assert LAUNCHER is not None
    return LAUNCHER.read_text(encoding="utf-8", errors="ignore")


def _node_ok() -> bool:
    return bool(shutil.which("node")) and bool(shutil.which("npm"))


requires_node = pytest.mark.skipif(not _node_ok(), reason="本机无 node/npm")


def _sandbox(tmp_path: Path, *, with_venv: bool, with_env: bool,
             with_node_modules: bool, with_dist: bool) -> Path:
    """构造 tmp 沙箱：复制启动器，按需伪造 .venv（python + pyvenv.cfg）/.env/web 产物。

    venv 的 python.exe 是桩，必须连同 pyvenv.cfg 一起复制才能 --version 通过；
    node_modules 与 dist 分开控制，分别隔离 npm install 与前端构建两条路径。
    """
    sub = tmp_path / "app"
    (sub / "scripts").mkdir(parents=True)
    bat = sub / "scripts" / LAUNCHER.name
    shutil.copy2(LAUNCHER, bat)
    # 启动器构建路径会调用 scriptsuild_web.ps1，沙箱一并复制（沙箱内无 web    # 目录，构建必然失败——正是「前端缺失拒绝 API-only 放行」要验证的路径）
    build_ps1 = _ROOT / "scripts" / "build_web.ps1"
    if build_ps1.is_file():
        shutil.copy2(build_ps1, sub / "scripts" / "build_web.ps1")
    if with_venv:
        venv_py = sub / ".venv" / "Scripts" / "python.exe"
        venv_py.parent.mkdir(parents=True)
        shutil.copy2(sys.executable, venv_py)
        venv_cfg = Path(sys.executable).parent.parent / "pyvenv.cfg"
        if venv_cfg.is_file():
            shutil.copy2(venv_cfg, sub / ".venv" / "pyvenv.cfg")
    if with_env:
        (sub / ".env").write_text("# test sandbox\n", encoding="utf-8")
    if with_node_modules:
        (sub / "web" / "node_modules").mkdir(parents=True)
    if with_dist:
        (sub / "web" / "dist").mkdir(parents=True)
        (sub / "web" / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    return sub


def _run(sub: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(["cmd", "/c", str(sub / "scripts" / LAUNCHER.name), *args],
                          cwd=str(sub), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=120)
    out = (proc.stdout or b"") + (proc.stderr or b"")
    return proc.returncode, out.decode("gbk", errors="ignore")


# ---------------- 1. 结构契约（离线，秒级） ----------------
@launcher_missing
def test_launcher_structure_contract():
    """最终契约不变量：--check 预检且不启动服务、仅绑 127.0.0.1、venv 缺失 fail-fast、
    前端缺失拒绝 API-only 放行、全非交互、端口参数口、本地 URL only。"""
    text = _read_launcher()

    # --check 预检模式：识别标志；check 分支必须先于启动 uvicorn 退出
    assert "--check" in text and "CHECKMODE" in text, "缺少 --check 预检模式"
    i_check = text.index('if "%CHECKMODE%"=="1"')
    i_start = text.find("app.main:app")  # 启动命令（整串或分参形式均可）
    assert i_start >= 0, "未找到 uvicorn 启动命令"
    assert i_check < i_start, "--check 分支必须先于 uvicorn 启动"
    assert "Nothing started" in text, "--check 不得启动服务"

    # 仅绑本机：127.0.0.1 必须出现，0.0.0.0 / 局域网模式一律不得出现
    assert "127.0.0.1" in text, "必须绑定 127.0.0.1"
    assert "0.0.0.0" not in text, "不得出现 0.0.0.0（仅本机契约）"

    # 健康检查契约：轮询 /health 直到 status/db/duckdb 全 ok，且等待有界
    assert "/health" in text and "status" in text and "duckdb" in text,         "启动器必须检查 /health 的 status/db/duckdb"
    assert re.search(r"for\s*\(\s*\$i\s*=\s*0\s*;\s*\$i\s*-\s*lt\s*\d+", text),         "健康等待必须有界循环"
    assert "[FAIL] backend did not pass /health check" in text,         "健康检查失败必须有明确失败路径"

    # venv 缺失 fail-fast：venv 检查在启动之前，ENV_OK 归零即非零退出
    assert ".venv" in text and "ENV_OK" in text, "venv 检查与 ENV_OK 机制缺失"
    i_venv = text.index(".venv")
    assert i_venv < i_start, "venv 检查必须先于 uvicorn 启动"
    assert "exit /b 1" in text, "环境缺失必须非零退出"

    # 前端缺失：构建失败必须拒绝 API-only 放行，且不得残留放行话术
    assert "refusing to start API-only" in text, "前端构建失败必须拒绝 API-only 放行"
    assert "仅 API" not in text, "不得存在 API-only 放行话术"

    # 全非交互：无 set /p、无 Read-Host（stdin 关闭不挂起）
    assert "set /p" not in text and "Read-Host" not in text, "启动器必须全非交互"

    # 端口参数口：%~1 校验、默认 8000、未知参数 exit /b 2
    assert "%~1" in text and "8000" in text, "端口参数口缺失"
    assert "exit /b 2" in text, "未知参数必须非零退出"

    # 启动命令分参形式（'uvicorn','app.main:app','--host','127.0.0.1'）或整串形式
    # 均可：按片段断言，且后端必须以分离子进程启动（启动器本身不阻塞）
    assert "app.main:app" in text and "uvicorn" in text and "127.0.0.1" in text,         "uvicorn 启动命令契约"
    assert ("Start-Process" in text or "start \"qihang-backend-%PORT%\"" in text
            or "start /min" in text),         "后端应以分离子进程启动（启动器本身不阻塞）"
    for url in re.findall(r"https?://[^\s'\"]+", text):
        assert url.startswith(("http://127.0.0.1", "http://localhost")), url


# ---------------- 2. venv 缺失 fail-fast（真实执行） ----------------
@launcher_missing
def test_launcher_missing_venv_fails_fast(tmp_path):
    """缺 .venv：其余环境齐备时非零退出并明确指出 .venv（fail-fast 契约真实成立）。"""
    sub = _sandbox(tmp_path, with_venv=False, with_env=True,
                   with_node_modules=True, with_dist=True)
    rc, out = _run(sub, "8099")
    assert rc == 1, f"应 exit 1，实际 {rc}: {out[-300:]}"
    assert "[MISSING] .venv" in out, f"应指出 .venv 缺失: {out[-300:]}"
    assert "[RESULT] environment check FAILED" in out, "应汇总失败结果"


# ---------------- 3. --check 失败路径（真实执行） ----------------
@launcher_missing
def test_launcher_check_mode_detects_missing_env(tmp_path):
    """--check 预检：venv 可用但 .env 缺失 → 非零退出并指出缺失项，不启动服务。"""
    sub = _sandbox(tmp_path, with_venv=True, with_env=False,
                   with_node_modules=True, with_dist=True)
    rc, out = _run(sub, "--check")
    assert rc == 1, f"--check 检出缺失环境应 exit 1，实际 {rc}: {out[-300:]}"
    assert "[MISSING] .env" in out, f"应指出 .env 缺失: {out[-300:]}"
    assert "[START]" not in out and "-m uvicorn" not in out, "--check 不得启动服务"


# ---------------- 4. --check 成功路径（真实执行） ----------------
@launcher_missing
@requires_node
def test_launcher_check_mode_passes_when_complete(tmp_path):
    """--check 预检：venv/.env/web 产物齐备 → 零退出并给出 PASSED，不启动服务。"""
    sub = _sandbox(tmp_path, with_venv=True, with_env=True,
                   with_node_modules=True, with_dist=True)
    rc, out = _run(sub, "--check")
    assert rc == 0, f"环境齐备 --check 应 exit 0，实际 {rc}: {out[-300:]}"
    assert "PASSED" in out, f"应给出 PASSED: {out[-300:]}"
    assert "[START]" not in out, "--check 成功路径也不得启动服务"


# ---------------- 5. 前端缺失拒绝 API-only 放行（真实执行） ----------------
@launcher_missing
@requires_node
def test_launcher_missing_dist_refuses_api_only(tmp_path):
    """前端产物缺失：node_modules 在位、dist 缺失 → 启动器尝试构建；
    沙箱内构建必然失败 → 必须拒绝 API-only 放行（非零退出且不启动服务）。"""
    sub = _sandbox(tmp_path, with_venv=True, with_env=True,
                   with_node_modules=True, with_dist=False)
    rc, out = _run(sub, "8099")
    assert rc != 0, f"前端缺失且构建失败必须非零退出，实际 {rc}: {out[-300:]}"
    assert "refusing to start API-only" in out, \
        f"必须明确拒绝 API-only 放行: {out[-300:]}"
    assert "[START]" not in out and "uvicorn" not in out, \
        "拒绝放行后不得启动服务"
