# tests/test_interview_exposure.py
# 职责：钉住「只暴露已算好数据」的响应契约——answer 的 evidence_check/dims、
# evaluation 的逐题 dims 与 comment_mix、peer 的样本量护栏。
# 说明：全部离线；游标替身不连库，不调真实 LLM。

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pytest  # noqa: E402
from agents.tools import ToolContext  # noqa: E402
from app.routers import interview as it  # noqa: E402
from app.routers import interview_lab as lab  # noqa: E402
from engine.interview import build_outline  # noqa: E402

DIM_KEYS = {"content", "structure", "depth", "evidence", "length"}


class FakeCursor:
    rowcount = 0

    def __init__(self, one=None, rows=None):
        self.one = one
        self.rows = rows or []
        self.calls: list[tuple[str, tuple]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, tuple(params)))

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.rows


class FakeConn:
    def __init__(self, one=None, rows=None):
        self.cur = FakeCursor(one, rows)
        self.commits = 0

    def cursor(self):
        return self.cur

    def commit(self):
        self.commits += 1

    def close(self):
        pass


def _ctx() -> ToolContext:
    return ToolContext(actor_type="student", tenant_id=1, student_id=7)


ITEM = {
    "score": 78.5, "keyword_hits": ["Redis", "库存"], "keyword_missed": ["结果"],
    "keyword_score": 12.5, "struct_score": 8.0, "depth_score": 6.0,
    "evidence_score": 4.0, "length": 100,
}
TURN = {
    "comment": "你提到「Redis」，做法清晰。", "comment_version": "comment-v1",
    "quotes_ok": True, "attempts": 1, "bad_quotes": ["编造引文"],
}


# ----------------------------------------------------------------
# 1) answer：evidence_check 与 dims 都是既有数据的重新排列
# ----------------------------------------------------------------
def test_answer_exposes_evidence_check_and_dims(monkeypatch):
    sess = {"租户编号": 1, "学生编号": 7, "状态": "ongoing", "当前轮次": 0,
            "简历编号": 1, "岗位要求快照": json.dumps({"title": "后端", "skill_tags": ["Redis"]}),
            "提纲": json.dumps([{"round": 1, "type": "major", "question": "讲讲 Redis"}],
                               ensure_ascii=False)}
    conn = FakeConn(one=sess)
    monkeypatch.setattr(it, "_conn", lambda: conn)
    monkeypatch.setattr(it, "_load_resume", lambda cur, rid, tid: {"experiences": []})
    monkeypatch.setattr(it, "score_answer", lambda *a, **k: dict(ITEM))
    monkeypatch.setattr(it.interviewer, "run_turn", lambda *a, **k: dict(TURN))
    monkeypatch.setattr(it, "_probe_enabled", lambda: False)
    monkeypatch.setattr(it, "_finish", lambda sid, ctx: {"finished": True})

    out = it.interview_answer(11, it.AnswerIn(expected_round=1, text="我用 Redis 做缓存"), _ctx())

    assert out["evidence_check"] == {
        "quotes_ok": True, "attempts": 1, "bad_quote_count": 1, "quote": "「Redis」",
    }
    assert out["dims"] == {
        "content": 12.5, "structure": 8.0, "depth": 6.0, "evidence": 4.0, "length": 100,
    }
    assert out["finished"] is True, "新增字段不得吞掉收卷响应"


# ----------------------------------------------------------------
# 2) evaluation：逐题 dims + 顶层 comment_mix
# ----------------------------------------------------------------
def test_evaluation_exposes_dims_and_comment_mix():
    resume = {"skills": ["Python"], "certs": [], "experiences": [], "educations": []}
    job = {"title": "后端", "skill_tags": ["Python"]}
    outline = build_outline(job, resume, max_rounds=4, use_bank=False)
    versions = ["comment-v1", "comment-fallback-v1", "comment-v1", None][:len(outline)]
    answers = []
    for i, v in enumerate(versions):
        answered = i % 2 == 0 and v is not None
        answers.append({"学生回答": "我用 Python 做过接口" if answered else None,
                        "点评": "点评" if answered else None, "点评版本": v})

    eva = it._build_evaluation(outline, answers, [], job, resume)

    assert eva["comment_mix"] == {"llm": 2, "fallback": 1}
    for q in eva["per_question"]:
        assert "dims" in q
        if q["answered"]:
            assert set(q["dims"]) == DIM_KEYS
        else:
            assert q["dims"] is None, "未作答题的 dims 必须是 null 而不是 0"


# ----------------------------------------------------------------
# 3) peer：样本量护栏不改分位原值
# --------------------------------
def _patch_peer(monkeypatch, sample_rows: list[dict]):
    monkeypatch.setattr(lab, "_load_session",
                        lambda cur, sid, ctx: {"resume": {}, "snapshot": {},
                                               "pairs": [], "outline": [], "answers": [],
                                               "job_skills": []})
    monkeypatch.setattr(lab, "_one",
                        lambda cur, sql, params=(): {"专业": "软件工程", "年级": "2023"}
                        if "COUNT(*)" not in sql else {"n": 200})
    monkeypatch.setattr(lab, "_rows",
                        lambda cur, sql, params=(): sample_rows if "面试会话" in sql else [])
    monkeypatch.setattr(lab, "_score_pairs", lambda *a, **k: [])
    monkeypatch.setattr(lab, "_dims_of", lambda *a, **k: {})
    monkeypatch.setattr(lab, "aggregate", lambda *a, **k: {"total": 80.0})
    monkeypatch.setattr(lab.peer_engine, "benchmark",
                        lambda *a, **k: {"total": {"score": 80.0, "percentile": 77.7}, "dims": []})


def test_peer_guard_small_sample_keeps_percentile(monkeypatch):
    _patch_peer(monkeypatch, [{"total": 70.0} for _ in range(12)])
    out = lab.peer_bench(11, _ctx())
    assert out["sample_size"] == 12 and out["reliable"] is False
    assert out["total"]["percentile"] == 77.7, "分位原值不许因为护栏改成 null"
    assert "12" in out["caveat"] and "仅供参考" in out["caveat"]


def test_peer_guard_reliable_sample_has_no_caveat(monkeypatch):
    _patch_peer(monkeypatch, [{"total": 70.0} for _ in range(30)])
    out = lab.peer_bench(11, _ctx())
    assert out["sample_size"] == 30 and out["reliable"] is True
    assert "caveat" not in out
    assert out["total"]["percentile"] == 77.7
