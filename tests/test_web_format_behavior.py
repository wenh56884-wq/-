# tests/test_web_format_behavior.py
# 职责：钉住第一轮抽取的 Web 展示纯函数契约（数值解析、缺省显示、边界与颜色回退）。
# 说明：通过 importlib 从 web/src 直接加载 ES Module；无 Vue 挂载，不依赖构建产物。

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "web" / "src" / "utils" / "format.js"

_NODE_SCRIPT = """
import { readFileSync } from "node:fs"
const format = await import(process.env.QIHANG_FORMAT_MODULE)
const cases = JSON.parse(readFileSync(0, "utf8"))
const result = {}
for (const [name, args] of Object.entries(cases)) result[name] = format[name](...args)
process.stdout.write(JSON.stringify(result))
"""


def _run_format(cases: dict[str, list[object]]) -> dict[str, object]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to verify the formatting contract")
    environment = {**os.environ, "QIHANG_FORMAT_MODULE": _MODULE_PATH.as_uri()}
    proc = subprocess.run(
        [node, "--input-type=module", "-e", _NODE_SCRIPT],
        input=json.dumps(cases), capture_output=True, text=True, encoding="utf-8",
        check=False, env=environment)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.parametrize("value,expected", [
    (None, None),
    ("", None),
    ("abc", None),
    ("78.46", 78.46),
    (91, 91.0),
])
def test_to_number_only_accepts_finite_values(value, expected):
    assert _run_format({"toNumber": [value]})["toNumber"] == expected


@pytest.mark.parametrize("value,expected", [
    (None, "—"),
    ("", "—"),
    ("nan", "—"),
    (88.44, "88.4"),
    ("88.46", "88.5"),
])
def test_format_score_keeps_missing_as_dash_and_one_decimal(value, expected):
    assert _run_format({"formatScore": [value]})["formatScore"] == expected


@pytest.mark.parametrize("value,expected", [
    (None, None),
    (-1, 0),
    (101, 100),
    ("66", 66.0),
])
def test_clamp_percent_keeps_null_and_clamps_0_100(value, expected):
    assert _run_format({"clampPct": [value]})["clampPct"] == expected


@pytest.mark.parametrize("value,alpha,expected", [
    ("#1e293b", "0.4", "rgba(30, 41, 59, 0.4)"),
    ("bad", 0.3, "rgba(148, 163, 184, 0.3)"),
    ("", 0.2, "rgba(148, 163, 184, 0.2)"),
])
def test_hex_to_rgba_falls_back_to_neutral_gray(value, alpha, expected):
    assert _run_format({"hexToRgba": [value, alpha]})["hexToRgba"] == expected


@pytest.mark.parametrize("value,expected", [
    ({"name": " 数据 "}, "数"),
    ({"title": "岗位画像"}, "岗"),
    ({}, "?"),
    ({"name": ""}, "?"),
])
def test_initial_of_prefer_name_then_title(value, expected):
    assert _run_format({"initialOf": [value]})["initialOf"] == expected
