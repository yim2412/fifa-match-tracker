"""136단계 관문 측정 도구(tools/measure_136.py) 테스트 — 지어낸 장부 · 작은 git 저장소 · 지어낸 판만 씁니다(네트워크 없음).

pytest 없이 `python tests/test_measure_136.py`. numpy 가 필요해 이 PC 에서만 돕니다(112 · 51 측정 테스트와 같습니다).
근거는 ROADMAP "## 136단계 › 관문 측정" 10판과 8회차 검토 뒤 사용자 결정(장부는 표 하나 · 칸마다 테스트 · 칸 변이가 전부 빨개짐).

| 묶음 | 재는 것 |
|---|---|
| 장부 표 | 시작 칸마다 `begin` 이 그 칸에 닿아 표의 할 일(같은 T0 로 돎 · 새 T0 · 거부)을 하는지 · 끝 칸마다 `run_stage` 가 적는 상태 · 환경 칸 둘 |
| 표 변이 | `TABLE` 의 칸 하나를 다른 값으로 바꾼 모든 변이에서 위 이야기 중 하나가 빨개지는지(못 잡은 칸이 있으면 FAIL) |
| 실행 순서 | 시작 줄 푸시 → 계산 → 끝 줄 푸시 → 결과 내기 · 거부 · 게임 · 어긋남이면 장부에 아무것도 안 씀 |
| git | 임시 저장소(맨 원격 + 사본) — 그 파일만 커밋 · 푸시 거절이면 그 커밋만 되돌림 · 미리 보기 조건 |
| 통계 | 쌍 방향 · 보정값 · 잔차 가운데 맞추기 · 칸 하한 경계 · BH 의 m · 반 나누기 · J4 경계를 느린 참조 구현 · 손 계산과 대조 |
| 재료 | 판 고르기(끝 종류 · 일관성 · 대상 · OVR 차 경계) · 주력 팀컬러 · 실효 OVR · 얼리기 시각 창 |
| 작은 세계 | 심은 상성 한 쌍을 판정이 잡고, 심지 않은 세계에서는 통과가 없는지 · 가짜 넷이 끝까지 도는지 |
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import numpy as np  # noqa: E402

import watchdog  # noqa: E402 — config 보다 먼저(FIFA_NO_CRED)
import dev_matches  # noqa: E402
import measure_136 as M  # noqa: E402
import store  # noqa: E402

T1, T2, T3 = "2026-12-11", "2026-12-12", "2026-12-13"
NOW = M.t0_epoch("2026-12-14") + 3600          # 12-14 01시 KST → 새 T0 = 12-12
FROZEN_BYTES = b"frozen-136"
H = hashlib.sha256(FROZEN_BYTES).hexdigest()


def _tmp() -> Path:
    return Path(tempfile.mkdtemp(prefix="m136-"))


# ── 장부 줄 만들기 ───────────────────────────────────────────────────────────

def row(t0, stage, event, state=None, tool="A", data=None, rule=None) -> dict:
    return {"t0": t0, "stage": stage, "event": event, "state": state, "tool": tool, "data": data,
            "rule": M.RULE_COMMIT if rule is None else rule, "why": "", "at": "-"}


def done(t0, stage, state, tool="A", data=None) -> list[dict]:
    return [row(t0, stage, "start", tool=tool, data=data), row(t0, stage, "end", state, tool=tool, data=data)]


def frozen(t0, tool="A") -> list[dict]:
    return [row(t0, "freeze", "start", tool=tool), row(t0, "freeze", "end", "ok", tool=tool, data=H)]


def to_fake(t0, tool="A") -> list[dict]:
    """얼림 · 세기 · 가짜까지 ok — 판정 바로 앞."""
    return frozen(t0, tool) + done(t0, "counts", "ok", tool, H) + done(t0, "fake", "ok", tool, H)


def passed(t0, tool="A") -> list[dict]:
    return to_fake(t0, tool) + done(t0, "judge", "pass", tool, H)


def fold_row(t0, rule=None) -> dict:
    return row(t0, "fold", "end", "fold", rule=rule)


# ── 시작 칸 이야기 ───────────────────────────────────────────────────────────
#
# 칸마다 (열쇠, 장부, 도구 해시, 기대): 기대 = ("run", 그 T0) · ("new", 새 T0) · "refuse".
# 계획 절의 문장을 칸으로 옮긴 것입니다. 각 줄의 까닭은 TABLE 옆 주석과 같습니다.

def _begin_cases() -> list[tuple]:
    C = []
    add = C.append
    # 얼리기 — 앞 상태는 가장 늦은 T0 의 얼리기(판정이 났으면 판정)
    add((("freeze", "none", "begin"), [], "A", ("new", T1)))                                   # 첫 관문은 FIRST_T0
    add((("freeze", "start", "begin_same"), [row(T1, "freeze", "start")], "A", ("run", T1)))   # 강제 종료 · 같은 해시
    add((("freeze", "start", "begin_other"), [row(T1, "freeze", "start")], "B", "refuse"))
    add((("freeze", "stop", "begin"), done(T1, "freeze", "stop"), "B", ("run", T1)))          # 결과 전 예외 · 고친 코드
    add((("freeze", "ok", "begin"), frozen(T1), "A", "refuse"))                                 # 한 T0 는 한 번만 얼림
    add((("freeze", "nofreeze", "begin"), done(T1, "freeze", "nofreeze"), "A", ("new", T2)))  # 대신 받는 T0 는 실행일 − 2일
    add((("freeze", "pass", "begin"), passed(T1), "A", ("new", T2)))                            # 공개마다 새 T0
    add((("freeze", "fail", "begin"), _failed_later(), "A", ("new", T3), NOW + M.DAY_S))      # 떨어진 T0 다음 공개
    add((("freeze", "fold", "begin"), frozen(T1) + [fold_row(T1)], "A", "refuse"))
    # 세기
    add((("counts", "none", "begin"), frozen(T1), "A", ("run", T1)))
    add((("counts", "start", "begin_same"), frozen(T1) + [row(T1, "counts", "start", data=H)], "A", ("run", T1)))
    add((("counts", "start", "begin_other"), frozen(T1) + [row(T1, "counts", "start", data=H)], "B", "refuse"))
    add((("counts", "stop", "begin"), frozen(T1) + done(T1, "counts", "stop", data=H), "B", ("run", T1)))
    add((("counts", "ok", "begin"), frozen(T1) + done(T1, "counts", "ok", data=H), "B", ("run", T1)))
    add((("counts", "pass", "begin"), passed(T1), "A", "refuse"))
    add((("counts", "fail", "begin"), _failed_later(), "A", "refuse"))
    add((("counts", "fold", "begin"), frozen(T1) + [fold_row(T1)], "A", "refuse"))
    add((("counts", "judging", "begin"), to_fake(T1) + [row(T1, "judge", "start", data=H)], "A", "refuse"))
    # 가짜
    add((("fake", "none", "begin"), frozen(T1) + done(T1, "counts", "ok", data=H), "A", ("run", T1)))
    add((("fake", "start", "begin_same"), frozen(T1) + done(T1, "counts", "ok", data=H) + [row(T1, "fake", "start", data=H)],
         "A", ("run", T1)))
    add((("fake", "start", "begin_other"), frozen(T1) + done(T1, "counts", "ok", data=H) + [row(T1, "fake", "start", data=H)],
         "B", "refuse"))
    add((("fake", "stop", "begin"), frozen(T1) + done(T1, "counts", "ok", data=H) + done(T1, "fake", "stop", data=H),
         "B", ("run", T1)))
    add((("fake", "ok", "begin"), to_fake(T1), "B", ("run", T1)))
    add((("fake", "pass", "begin"), passed(T1), "A", "refuse"))
    add((("fake", "fail", "begin"), _failed_later(), "A", "refuse"))
    add((("fake", "fold", "begin"), frozen(T1) + done(T1, "counts", "ok", data=H) + [fold_row(T1)], "A", "refuse"))
    add((("fake", "judging", "begin"), to_fake(T1) + [row(T1, "judge", "start", data=H)], "A", "refuse"))
    # 판정
    add((("judge", "none", "begin"), to_fake(T1), "A", ("run", T1)))
    add((("judge", "start", "begin_same"), to_fake(T1) + [row(T1, "judge", "start", data=H)], "A", ("run", T1)))
    add((("judge", "start", "begin_other"), to_fake(T1, "B") + [row(T1, "judge", "start", tool="A", data=H)],
         "B", "refuse"))
    add((("judge", "stop", "begin"), to_fake(T1) + done(T1, "judge", "stop", data=H), "A", ("run", T1)))
    add((("judge", "pass", "begin"), passed(T1), "A", "refuse"))
    add((("judge", "fail", "begin"), _failed_later(), "A", "refuse"))
    add((("judge", "fold", "begin"), to_fake(T1) + [fold_row(T1)], "A", "refuse"))
    return C


def _failed_later() -> list[dict]:
    """T1 통과 뒤 T2 가 뒤 관문에서 떨어짐."""
    return passed(T1) + to_fake(T2) + done(T2, "judge", "fail", data=H)


def _check_begin(key, L, tool, want, now=NOW) -> None:
    stage = key[0]
    if want == "refuse":
        try:
            p = M.begin(L, stage, now, tool)
        except M.Refuse as e:
            assert e.by == "table", (key, "표가 아니라 다른 검사가 막았습니다", str(e))
            return
        raise AssertionError(f"{key}: 거부해야 하는데 {p}")
    kind, t0 = want
    p = M.begin(L, stage, now, tool)
    assert p.prev == key[1], (key, p)
    assert p.t0 == t0, (key, kind, p)


def _begin_story(case):
    def story():
        _check_begin(*case)
    story.__name__ = "시작 " + "·".join(case[0])
    return story


# ── 끝 칸 이야기(run_stage 를 지나 장부에 적힌 상태) ─────────────────────────────

class FakeGit:
    """원격 장부를 목록으로 — 푸시 차례 `reject_at` 이면 GitStop."""

    def __init__(self, L, reject_at=None):
        self.remote, self.reject_at, self.pushes, self.log = list(L), reject_at, 0, []

    def precheck(self):
        self.log.append("precheck")

    def remote_ledger(self):
        return list(self.remote)

    def append_push(self, e):
        self.pushes += 1
        if self.pushes == self.reject_at:
            self.log.append("reject")
            raise M.GitStop("거절")
        self.remote.append(dict(e))
        self.log.append(("push", e["event"], e.get("state")))
        return list(self.remote)


def _out_dir(*t0s) -> Path:
    d = _tmp()
    for t in t0s:
        (d / t).mkdir(parents=True)
        (d / t / "data.npz").write_bytes(FROZEN_BYTES)
    return d


def _compute_for(outcome, log=None):
    def go(plan, L):
        if log is not None:
            log.append("compute")
        if outcome == "exception":
            raise RuntimeError("일부러")
        if outcome in ("guard", "nofreeze"):
            raise M.M112.Stop("일부러 멈춤")
        return M.Outcome(outcome, {}, data=H if plan.stage == "freeze" else None)
    return go


def _run(stage, L, outcome, tool="A", now=NOW):
    d = _out_dir(T1, T2, T3)
    try:
        g = FakeGit(L)
        rc = M.run_stage(stage, _compute_for(outcome), git=g, now=now, tool=tool, game=lambda: False,
                         log=lambda *_: None, out_dir=d)
        return g, rc
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _end_cases() -> list[tuple]:
    """(열쇠, 단계, 앞 장부, 결과, 기대 상태)."""
    later = passed(T1)
    C = []
    add = C.append
    # 얼리기 — 첫 관문은 빈 장부 · 뒤 관문은 T1 통과 뒤
    add((("freeze", "first", "ok"), "freeze", [], "ok", "ok"))
    add((("freeze", "later", "ok"), "freeze", later, "ok", "ok"))
    add((("freeze", "first", "nofreeze"), "freeze", [], "nofreeze", "nofreeze"))
    add((("freeze", "first", "nofreeze2"), "freeze", done(T1, "freeze", "nofreeze"), "nofreeze", "fold"))
    # 뒤 관문은 앞에 얼리지 못함이 있어도 접지 않습니다(한 번만 대신 받는 규칙은 첫 관문 것)
    add((("freeze", "later", "nofreeze"), "freeze", done("2026-12-09", "freeze", "nofreeze") + passed(T1), "nofreeze",
         "nofreeze"))
    add((("freeze", "first", "exception"), "freeze", [], "exception", "stop"))
    add((("freeze", "later", "exception"), "freeze", later, "exception", "stop"))
    for stage, pre_first, pre_later in (
            ("counts", frozen(T1), later + frozen(T2)),
            ("fake", frozen(T1) + done(T1, "counts", "ok", data=H), later + frozen(T2) + done(T2, "counts", "ok", data=H)),
            ("judge", to_fake(T1), later + to_fake(T2))):
        outs = {"counts": ("ok", "guard", "exception"),
                "fake": ("ok", "guard", "exception", "assert_stop", "assert_fold"),
                "judge": ("pass", "fail", "guard", "exception", "assert_stop")}[stage]
        for o in outs:
            for gate, pre in (("first", pre_first), ("later", pre_later)):
                add(((stage, gate, o), stage, pre, o, M_EXPECT_END[(stage, gate, o)]))
    return C


# 끝 칸의 기대 — 계획 절 "상태 다섯" 을 옮긴 것(멈춤 = 결과 전에 섬 · 접음 = 첫 관문 실패 · 버그 아닌 가짜 FAIL · 떨어짐 = 뒤 관문 실패)
M_EXPECT_END = {
    ("counts", "first", "ok"): "ok", ("counts", "later", "ok"): "ok",
    ("counts", "first", "guard"): "stop", ("counts", "later", "guard"): "stop",
    ("counts", "first", "exception"): "stop", ("counts", "later", "exception"): "stop",
    ("fake", "first", "ok"): "ok", ("fake", "later", "ok"): "ok",
    ("fake", "first", "guard"): "stop", ("fake", "later", "guard"): "stop",
    ("fake", "first", "exception"): "stop", ("fake", "later", "exception"): "stop",
    ("fake", "first", "assert_stop"): "stop", ("fake", "later", "assert_stop"): "stop",
    ("fake", "first", "assert_fold"): "fold", ("fake", "later", "assert_fold"): "fold",
    ("judge", "first", "pass"): "pass", ("judge", "later", "pass"): "pass",
    ("judge", "first", "fail"): "fold", ("judge", "later", "fail"): "fail",
    ("judge", "first", "guard"): "stop", ("judge", "later", "guard"): "stop",
    ("judge", "first", "exception"): "stop", ("judge", "later", "exception"): "stop",
    ("judge", "first", "assert_stop"): "stop", ("judge", "later", "assert_stop"): "stop",
}


def _end_story(case):
    key, stage, L, outcome, want = case

    def story():
        g, rc = _run(stage, L, outcome)
        ends = [x for x in g.log if isinstance(x, tuple) and x[1] == "end"]
        assert len(ends) == 1, (key, g.log)
        assert ends[0][2] == want, (key, ends[0], want)
        assert g.remote[-1]["stage"] == stage and g.remote[-2]["event"] == "start", (key, g.remote[-2:])
        assert rc == (0 if want in ("ok", "pass") else 2), (key, rc)
    story.__name__ = "끝 " + "·".join(key)
    return story


# ── 환경 칸 이야기 ───────────────────────────────────────────────────────────

def story_mismatch():
    """결과 폴더의 얼린 파일이 장부 해시와 다르면 시작 줄도 안 씁니다(다시 얼리지 않습니다)."""
    d = _tmp()
    try:
        (d / T1).mkdir()
        (d / T1 / "data.npz").write_bytes(b"other")
        g = FakeGit(frozen(T1))
        try:
            M.run_stage("counts", _compute_for("ok"), git=g, now=NOW, tool="A", game=lambda: False,
                        log=lambda *_: None, out_dir=d)
        except M.Refuse:
            pass
        else:
            raise AssertionError("어긋난 얼린 파일로 돌았습니다")
        assert g.pushes == 0, g.log
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Repo:
    """임시 맨 원격 + 사본(master) — 사용자 git 설정과 섞이지 않게 사본에 이름 · 훅 폴더를 둡니다."""

    def __init__(self):
        self.base = _tmp()
        self.origin = self.base / "origin.git"
        self.work = self.base / "work"
        self.sh("init", "--bare", "-q", "-b", "master", str(self.origin), cwd=self.base)
        self.sh("clone", "-q", str(self.origin), str(self.work), cwd=self.base)
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("core.hooksPath", ".nohooks"),
                     ("commit.gpgsign", "false"), ("core.autocrlf", "false")):
            self.sh("config", k, v)
        self.sh("checkout", "-q", "-b", "master")
        (self.work / "README").write_text("x\n", encoding="utf-8")
        self.sh("add", "README")
        self.sh("commit", "-q", "-m", "처음")
        self.sh("push", "-q", "origin", "master")
        self.git = M.Git(self.work, rel="docs/ledger.json", branch="master")

    def sh(self, *args, cwd=None) -> str:
        r = subprocess.run(["git", *args], cwd=str(cwd or self.work), capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise AssertionError(f"git {args}: {r.stderr}")
        return r.stdout

    def reject_pushes(self, on: bool):
        hook = self.origin / "hooks" / "pre-receive"
        if on:
            hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
            os.chmod(hook, 0o755)
        else:
            hook.unlink(missing_ok=True)

    def remote_rows(self) -> list[dict]:
        r = subprocess.run(["git", "show", "origin/master:docs/ledger.json"], cwd=str(self.work), capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        return json.loads(r.stdout) if r.returncode == 0 else []

    def close(self):
        shutil.rmtree(self.base, ignore_errors=True)


def story_push_reject():
    """푸시가 거절되면 장부 커밋만 되돌리고 원격을 받습니다 — 로컬에 결과 줄이 남지 않아 같은 해시로 다시 돕니다."""
    r = Repo()
    try:
        r.reject_pushes(True)
        try:
            r.git.append_push(row(T1, "freeze", "start"))
        except M.GitStop:
            pass
        else:
            raise AssertionError("거절된 푸시가 통과했습니다")
        # 막지 않았으면: 로컬 master 가 원격보다 한 커밋 앞서고 장부 파일이 남습니다
        assert r.sh("rev-parse", "HEAD") == r.sh("rev-parse", "origin/master"), "첫 장부 커밋이 로컬에 남았습니다"
        assert not (r.work / "docs" / "ledger.json").exists(), "첫 장부 파일이 남았습니다"
        assert r.sh("status", "--porcelain") == "", r.sh("status", "--porcelain")
        r.reject_pushes(False)
        r.git.append_push(row(T1, "freeze", "start"))
        r.reject_pushes(True)
        try:
            r.git.append_push(row(T1, "freeze", "end", "ok", data=H))
        except M.GitStop:
            pass
        else:
            raise AssertionError("거절된 푸시가 통과했습니다")
        assert r.sh("rev-parse", "HEAD") == r.sh("rev-parse", "origin/master"), "결과 줄 커밋이 로컬에 남았습니다"
        local = json.loads((r.work / "docs" / "ledger.json").read_text(encoding="utf-8"))
        assert local == r.remote_rows() and len(local) == 1, local
        assert r.sh("status", "--porcelain") == "", r.sh("status", "--porcelain")
    finally:
        r.close()


def all_stories() -> list:
    """빠른 것 먼저 — 표 변이는 첫 빨강에서 멈추므로 git 이야기는 환경 칸에서만 돕니다."""
    return ([_begin_story(c) for c in _begin_cases()] + [_end_story(c) for c in _end_cases()]
            + [story_mismatch, story_push_reject])


def _kind(key) -> tuple:
    if key[0] == "all":
        return M.ENV_ACTIONS
    if key[2] in ("begin", "begin_same", "begin_other"):
        return M.BEGIN_ACTIONS
    return M.END_STATES


def _first_red(stories) -> str | None:
    for s in stories:
        try:
            s()
        except Exception as e:  # noqa: BLE001 — 빨강이면 무엇이든
            return f"{s.__name__}: {type(e).__name__}"
    return None


# ── 표 테스트 ────────────────────────────────────────────────────────────────

def test_table_stories_all_green():
    """기준선 — 변이 전 원본에서 이야기가 전부 초록이어야 변이 결과를 믿습니다."""
    for s in all_stories():
        s()


def test_every_table_cell_has_a_story():
    """이야기가 닿는 칸과 표의 칸이 같아야 합니다(표에만 있는 칸 · 이야기에만 있는 칸 둘 다 FAIL)."""
    told = {c[0] for c in _begin_cases()} | {c[0] for c in _end_cases()} | {("all", "push_reject", "-"), ("all", "mismatch", "-")}
    assert told == set(M.TABLE), (sorted(set(M.TABLE) - told), sorted(told - set(M.TABLE)))


def test_every_table_cell_mutation_turns_red():
    """칸 하나를 다른 값으로 바꾼 변이마다 이야기 중 하나가 빨개져야 합니다(8회차 뒤 사용자 결정)."""
    stories = all_stories()
    survived, n = [], 0
    for key in list(M.TABLE):
        orig = M.TABLE[key]
        for alt in _kind(key):
            if alt == orig:
                continue
            n += 1
            M.TABLE[key] = alt
            try:
                red = _first_red(stories)
            finally:
                M.TABLE[key] = orig
            if red is None:
                survived.append((key, alt))
    assert n > 2 * len(M.TABLE), n
    assert not survived, f"못 잡은 변이 {len(survived)}/{n}: {survived[:8]}"


def test_fold_blocks_until_rule_changes_then_new_first_gate():
    """지금 규칙으로 적힌 접음은 모든 단계를 막고, 규칙 커밋이 바뀐 접음 뒤에는 장부의 모든 T0 보다 늦은 새 T0 의 첫 관문입니다."""
    L = to_fake(T1) + done(T1, "judge", "fail", data=H)[:1] + [fold_row(T1)]
    for stage in M.STAGES:
        try:
            M.begin(L, stage, NOW, "A")
        except M.Refuse:
            continue
        raise AssertionError(f"{stage}: 접음 뒤에 돌았습니다")
    old = to_fake(T1) + [fold_row(T1, rule="old-rule")]
    p = M.begin(old, "freeze", NOW, "A")
    assert (p.t0, p.prev, p.gate) == (T2, "none", "first"), p
    try:
        M.begin(old + frozen(T2), "freeze", NOW, "A")
    except M.Refuse:
        pass
    else:
        raise AssertionError("풀린 뒤 같은 날 두 번째 T0")


def test_new_t0_must_be_later_than_every_ledger_t0():
    """새 T0 는 실행일 − 2일 — 장부의 어느 T0 보다 늦지 않으면 거부(다음 날 다시)."""
    L = passed(T2)
    try:
        M.begin(L, "freeze", NOW, "A")
    except M.Refuse:
        pass
    else:
        raise AssertionError("같은 T0 를 다시 받았습니다")
    assert M.begin(L, "freeze", NOW + M.DAY_S, "A").t0 == T3


def test_freeze_waits_two_days_after_first_t0():
    edge = M.t0_epoch(T1) + M.FREEZE_MARGIN_D * M.DAY_S
    try:
        M.begin([], "freeze", edge - 1, "A")
    except M.Refuse:
        pass
    else:
        raise AssertionError("T0 + 2일 전에 얼렸습니다")
    assert M.begin([], "freeze", edge, "A").t0 == T1


def test_later_stages_read_open_t0_from_ledger_not_today():
    """얼린 뒤 단계는 오늘이 아니라 장부의 열린 T0 로 돕니다(8회차 [중]3) — 얼리지 못한 더 늦은 T0 가 있어도."""
    L = passed(T1) + frozen(T2) + done(T3, "freeze", "nofreeze")
    p = M.begin(L, "counts", NOW + 30 * M.DAY_S, "A")
    assert p.t0 == T2 and p.gate == "later", p


def test_judge_needs_fake_ok_with_same_tool():
    L = to_fake(T1, tool="A")
    for tool in ("B",):
        try:
            M.begin(L, "judge", NOW, tool)
        except M.Refuse:
            continue
        raise AssertionError("다른 해시의 가짜 통과로 판정했습니다")
    try:
        M.begin(frozen(T1), "fake", NOW, "A")
    except M.Refuse:
        pass
    else:
        raise AssertionError("세기 없이 가짜를 돌았습니다")


# ── 실행 순서 ────────────────────────────────────────────────────────────────

def _ordered_compute(g):
    def go(plan, L):
        g.log.append("compute")
        return M.Outcome("ok", {}, finish=lambda st: g.log.append(("finish", st)))
    return go


def test_run_stage_order_start_compute_end_finish():
    d = _out_dir(T1)
    try:
        g = FakeGit(frozen(T1))
        rc = M.run_stage("counts", _ordered_compute(g), git=g, now=NOW, tool="A", game=lambda: False,
                         log=lambda *_: None, out_dir=d)
        assert rc == 0
        assert g.log == ["precheck", ("push", "start", None), "compute", ("push", "end", "ok"), ("finish", "ok")], g.log
        start, end = g.remote[-2:]
        assert start["data"] == H and end["data"] == H and start["tool"] == end["tool"] == "A", (start, end)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_run_stage_end_push_rejected_shows_nothing():
    """끝 줄 푸시가 거절되면 결과를 내지 않습니다 — 장부엔 시작만 남아 같은 해시로만 다시 돕니다."""
    d = _out_dir(T1)
    try:
        g = FakeGit(frozen(T1), reject_at=2)
        try:
            M.run_stage("counts", _ordered_compute(g), git=g, now=NOW, tool="A", game=lambda: False,
                        log=lambda *_: None, out_dir=d)
        except M.GitStop:
            pass
        else:
            raise AssertionError("거절 뒤에도 끝났습니다")
        assert g.log == ["precheck", ("push", "start", None), "compute", "reject"], g.log
        assert M.begin(g.remote, "counts", NOW, "A").t0 == T1
        try:
            M.begin(g.remote, "counts", NOW, "B")
        except M.Refuse:
            pass
        else:
            raise AssertionError("다른 해시로 다시 돌았습니다")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_run_stage_refusals_write_nothing():
    d = _out_dir(T1)
    try:
        for L, stage, game in ((frozen(T1), "freeze", False), (frozen(T1), "counts", True), ([], "counts", False)):
            g = FakeGit(L)
            try:
                M.run_stage(stage, _ordered_compute(g), git=g, now=NOW, tool="A", game=lambda: game,
                            log=lambda *_: None, out_dir=d)
            except M.Refuse:
                pass
            else:
                raise AssertionError((stage, game))
            assert g.pushes == 0 and "compute" not in g.log, (stage, g.log)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_freeze_end_carries_frozen_hash_and_later_stages_check_it():
    g, rc = _run("freeze", [], "ok")
    assert rc == 0 and g.remote[-1]["data"] == H and g.remote[0]["data"] is None, g.remote
    assert M.frozen_hash(M.regime(g.remote), T1) == H


def test_frozen_ok_swaps_in_tmp_only_when_hash_matches():
    d = _tmp()
    try:
        (d / "data.tmp.npz").write_bytes(b"wrong")
        assert not M.frozen_ok(d, H) and not (d / "data.npz").exists()
        (d / "data.tmp.npz").write_bytes(FROZEN_BYTES)
        assert M.frozen_ok(d, H) and (d / "data.npz").exists() and not (d / "data.tmp.npz").exists()
        assert not M.frozen_ok(d, None)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ── git ──────────────────────────────────────────────────────────────────────

def test_git_commits_only_the_ledger_and_pushes():
    r = Repo()
    try:
        (r.work / "other.txt").write_text("staged\n", encoding="utf-8")
        r.sh("add", "other.txt")
        L = r.git.append_push(row(T1, "freeze", "start"))
        assert L == r.remote_rows() and len(L) == 1, L
        files = r.sh("show", "--name-only", "--format=", "origin/master").split()
        assert files == ["docs/ledger.json"], files
        assert "A  other.txt" in r.sh("status", "--porcelain"), "다른 파일의 스테이지가 풀렸습니다"
        r.sh("reset", "-q", "other.txt")
        (r.work / "other.txt").unlink()
        L = r.git.append_push(row(T1, "freeze", "end", "ok", data=H))
        assert [e["event"] for e in r.remote_rows()] == ["start", "end"]
    finally:
        r.close()


def test_git_precheck_refusals():
    r = Repo()
    try:
        r.sh("checkout", "-q", "-b", "side")
        _expect_gitstop(r.git.precheck, "다른 브랜치")
        r.sh("checkout", "-q", "master")
        (r.work / "x.txt").write_text("1\n", encoding="utf-8")
        r.sh("add", "x.txt")
        r.sh("commit", "-q", "-m", "앞선 커밋")
        _expect_gitstop(r.git.precheck, "origin 앞 커밋")
        r.sh("push", "-q", "origin", "master")
        (r.work / "docs").mkdir()
        (r.work / "docs" / "ledger.json").write_text("[]\n", encoding="utf-8")
        _expect_gitstop(r.git.precheck, "장부에 커밋 안 한 변경")
    finally:
        r.close()


def test_git_precheck_fast_forwards_when_remote_ahead():
    r = Repo()
    try:
        other = r.base / "other"
        r.sh("clone", "-q", str(r.origin), str(other), cwd=r.base)
        for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("core.hooksPath", ".nohooks")):
            r.sh("config", k, v, cwd=other)
        (other / "y.txt").write_text("1\n", encoding="utf-8")
        r.sh("add", "y.txt", cwd=other)
        r.sh("commit", "-q", "-m", "다른 세션", cwd=other)
        r.sh("push", "-q", "origin", "master", cwd=other)
        r.git.append_push(row(T1, "freeze", "start"))
        assert (r.work / "y.txt").exists()
        assert r.sh("rev-parse", "HEAD") == r.sh("rev-parse", "origin/master")
    finally:
        r.close()


def _expect_gitstop(fn, what):
    try:
        fn()
    except M.GitStop:
        return
    raise AssertionError(f"{what}: GitStop 이 아닙니다")


# ── 통계 ─────────────────────────────────────────────────────────────────────

def _slow_pair_stats(G, D, R1, phat, tc1, tc2) -> dict:
    """`pair_stats` 의 느린 참조 — 판 하나씩 파이썬으로(쌍 방향 · 보정값 · 사람 단위 묶음 분산)."""
    cells: dict[tuple, list] = {}
    for i in range(len(R1)):
        if not (D["base"][i] and tc1[i] >= 0 and tc2[i] >= 0 and tc1[i] != tc2[i]):
            continue
        a1 = tc1[i] < tc2[i]
        A, B = (int(tc1[i]), int(tc2[i])) if a1 else (int(tc2[i]), int(tc1[i]))
        ya = int(R1[i]) if a1 else -int(R1[i])
        pa = float(phat[i]) if a1 else 1 - float(phat[i])
        oa, ob = (int(G["o1"][i]), int(G["o2"][i])) if a1 else (int(G["o2"][i]), int(G["o1"][i]))
        cells.setdefault((A, B), []).append((ya, pa, oa, ob, int(D["day"][i]) % 2 == 1))
    out = {}
    for k, rows in cells.items():
        dec = [r for r in rows if r[0] != 0]
        nd = len(dec)
        v = sum(r[0] == 1 for r in dec) / nd if nd else float("nan")
        a = sum((r[0] == 1) - r[1] for r in dec) / nd if nd else float("nan")
        var_v = var_a = 0.0
        for side in (2, 3):
            sv, sa = {}, {}
            for r in dec:
                sv[r[side]] = sv.get(r[side], 0.0) + ((r[0] == 1) - v)
                sa[r[side]] = sa.get(r[side], 0.0) + ((r[0] == 1) - r[1] - a)
            var_v += sum(x * x for x in sv.values()) / max(nd, 1) ** 2
            var_a += sum(x * x for x in sa.values()) / max(nd, 1) ** 2
        odd = [r for r in dec if r[4]]
        out[k] = {"n_games": len(rows), "n_dec": nd, "v": v, "a": a, "se_v": var_v ** 0.5, "se_a": var_a ** 0.5,
                  "owners": len({r[2] for r in rows} | {r[3] for r in rows}), "owners_a": len({r[2] for r in rows}),
                  "owners_b": len({r[3] for r in rows}),
                  "v_odd": (sum(r[0] == 1 for r in odd) / len(odd)) if odd else float("nan")}
    return out


def test_pair_stats_tiny_by_hand():
    """색 3 대 7 네 판 — 7 쪽이 1쪽인 판은 결과 · p̂ · 구단주가 뒤집혀 3 쪽으로 셉니다.
    결정 판: 3 승(p̂ .6) · 3 패(1쪽 7 이 이김 · 3 쪽 p̂ = 1 − .7) · 3 승(1쪽 7 이 짐 · 3 쪽 p̂ = 1 − .4) → v = 2/3 · a = (.4 − .3 + .4)/3."""
    G = {"o1": np.array([1, 2, 1, 2]), "o2": np.array([2, 1, 2, 1])}
    D = {"base": np.ones(4, bool), "day": np.array([1, 1, 2, 2])}
    R1 = np.array([1, 1, 0, -1], np.int8)
    phat = np.array([0.6, 0.7, 0.5, 0.4])
    tc1, tc2 = np.array([3, 7, 3, 7]), np.array([7, 3, 7, 3])
    r = M.pair_stats(G, D, R1, phat, tc1, tc2)
    assert r["A"].tolist() == [3] and r["B"].tolist() == [7]
    assert r["n_games"].tolist() == [4] and r["n_dec"].tolist() == [3]
    assert abs(r["v"][0] - 2 / 3) < 1e-12 and abs(r["a"][0] - 0.5 / 3) < 1e-12, (r["v"], r["a"])
    assert r["owners"].tolist() == [2] and r["owners_a"].tolist() == [1] and r["owners_b"].tolist() == [1]
    # 홀수 날(판 0 · 1): 3 쪽 승 · 패 → 1/2 · 짝수 날(판 2 무승부 · 판 3): 3 쪽 승 → 1
    assert abs(r["v_odd"][0] - 0.5) < 1e-12 and abs(r["v_even"][0] - 1.0) < 1e-12, (r["v_odd"], r["v_even"])
    assert abs(r["a_even"][0] - 0.4) < 1e-12, r["a_even"]


def test_pair_stats_matches_slow_reference():
    rng = np.random.default_rng(7)
    n = 600
    G = {"o1": rng.integers(0, 25, n), "o2": rng.integers(25, 50, n)}
    D = {"base": rng.random(n) < 0.85, "day": rng.integers(100, 110, n)}
    R1 = rng.choice(np.array([-1, 0, 1], np.int8), n, p=[0.45, 0.1, 0.45])
    phat = rng.uniform(0.2, 0.8, n)
    tc1 = rng.choice(np.array([-1, 4, 9, 13]), n, p=[0.1, 0.3, 0.3, 0.3])
    tc2 = rng.choice(np.array([-2, 4, 9, 13]), n, p=[0.1, 0.3, 0.3, 0.3])
    r = M.pair_stats(G, D, R1, phat, tc1, tc2)
    ref = _slow_pair_stats(G, D, R1, phat, tc1, tc2)
    assert len(r["key"]) == len(ref) == 3, (len(r["key"]), sorted(ref))
    for j in range(len(r["key"])):
        k = (int(r["A"][j]), int(r["B"][j]))
        want = ref[k]
        for f in ("n_games", "n_dec", "owners", "owners_a", "owners_b"):
            assert int(r[f][j]) == want[f], (k, f, r[f][j], want[f])
        for f in ("v", "a", "se_v", "se_a", "v_odd"):
            assert abs(float(r[f][j]) - want[f]) < 1e-12, (k, f, float(r[f][j]), want[f])


def test_pair_se_residuals_are_centered():
    """잔차를 평균에서 뺀 묶음 분산 — 모두 이기는 쌍은 표준오차 0(가운데 안 맞추면 0 이 아님)."""
    G = {"o1": np.arange(10), "o2": np.arange(10, 20)}
    D = {"base": np.ones(10, bool), "day": np.arange(10)}
    r = M.pair_stats(G, D, np.ones(10, np.int8), np.full(10, 0.7), np.full(10, 1), np.full(10, 2))
    assert r["v"][0] == 1.0 and abs(r["a"][0] - 0.3) < 1e-12
    assert r["se_v"][0] == 0.0 and abs(r["se_a"][0]) < 1e-12, (r["se_v"], r["se_a"])


def _ps(**over):
    """판정 단계 재료 — 쌍 하나는 모든 단계를 통과하는 값."""
    base = {"owners": 51, "owners_a": 16, "owners_b": 16, "n_dec": 100, "z_a": 5.0, "p_a": 1e-6, "z_v": 5.0, "p_v": 1e-6,
            "v": 0.6, "a": 0.05, "v_odd": 0.6, "v_even": 0.6, "a_odd": 0.05, "a_even": 0.05}
    base.update(over)
    return {k: np.atleast_1d(np.asarray(v, float)) for k, v in base.items()}


def test_judge_steps_boundaries():
    ok = M.judge_steps(_ps())
    assert ok["full"].tolist() == [True] and ok["fail_step"].tolist() == [""] and ok["m"] == 1
    cases = [
        ({"owners": 50}, "1"),                       # 합친 구단주 > 50
        ({"owners_a": 15}, "1"),                      # 쪽마다 > 15
        ({"owners_b": 15}, "1"),
        ({"p_v": 0.2, "z_v": 1.0}, "2v"),
        ({"p_a": 0.2, "z_a": 1.0}, "2a"),
        ({"a_even": -0.01}, "3"),                    # 보정값 두 반 부호 어긋남
        ({"v_odd": 0.4}, "3"),                       # 원값 두 반 부호 어긋남
        ({"v_odd": 0.6, "v_even": 0.6, "a_odd": -0.05, "a_even": -0.05, "a": -0.05}, "3"),   # 원값과 보정값 방향 어긋남
        ({"a": 0.0499}, "4"),                        # |a| ≥ 0.5 · |v − 0.5| = 0.05 경계 아래
    ]
    for over, step in cases:
        r = M.judge_steps(_ps(**over))
        assert r["fail_step"].tolist() == [step] and not r["full"][0], (over, r["fail_step"])
    edge = M.judge_steps(_ps(a=0.05, v=0.6))
    assert edge["j4"][0], "J4 경계(같음)는 통과"
    raw = M.judge_steps(_ps(a_even=-0.01))
    assert raw["raw"][0] and not raw["adj"][0], "원값 길만"


def test_judge_steps_bh_m_counts_only_eligible_pairs():
    """BH 의 m 은 칸 하한을 넘은 쌍 수 — 하한 밑 쌍의 p 는 문턱을 바꾸지 않습니다."""
    two = M.judge_steps(_ps(owners=[51, 51], owners_a=[16, 16], owners_b=[16, 16], p_a=[0.03, 0.9], p_v=[0.03, 0.9],
                            z_a=[2.2, 0.1], z_v=[2.2, 0.1], n_dec=[100, 100], v=[0.6, 0.6], a=[0.05, 0.05],
                            v_odd=[0.6, 0.6], v_even=[0.6, 0.6], a_odd=[0.05, 0.05], a_even=[0.05, 0.05]))
    assert two["m"] == 2 and two["bh_a"].tolist() == [False, False], two["bh_a"]       # 0.03 > 0.05 · 1/2
    one = M.judge_steps(_ps(owners=[51, 10], owners_a=[16, 16], owners_b=[16, 16], p_a=[0.03, 0.9], p_v=[0.03, 0.9],
                            z_a=[2.2, 0.1], z_v=[2.2, 0.1], n_dec=[100, 100], v=[0.6, 0.6], a=[0.05, 0.05],
                            v_odd=[0.6, 0.6], v_even=[0.6, 0.6], a_odd=[0.05, 0.05], a_even=[0.05, 0.05]))
    assert one["m"] == 1 and one["bh_a"].tolist() == [True, False], one["bh_a"]


def test_fit_k_recovers_planted_slope():
    rng = np.random.default_rng(3)
    x = rng.normal(0, 1, 40_000)
    y = (rng.random(len(x)) < M.logistic(1.7 * x)).astype(float)
    assert abs(M.fit_k(x, y) - 1.7) < 0.06, M.fit_k(x, y)


def test_calibration_flags_shifted_half():
    rng = np.random.default_rng(4)
    n = 600_000                     # 칸마다 3만 판 — 6만이면 잡음만으로 1%p 를 넘었습니다(실제는 수백만 판)
    x = rng.normal(0, 1, n)
    half = (np.arange(n) % 2).astype(np.int8)
    y = (rng.random(n) < M.logistic(1.2 * x)).astype(float)
    good = M.calibration(x, y, half)
    assert good["ok"] and abs(good["k_half"] - 1.2) < 0.1, good
    shift = y.copy()
    b = (half == 1) & (x > np.quantile(x, 0.9)) & (shift == 0)
    shift[np.nonzero(b)[0][: int(b.sum() * 0.3)]] = 1.0       # 다른 절반 맨 위 10분위만 승을 늘림
    bad = M.calibration(x, shift, half)
    assert not bad["ok"] and max(abs(r) for r in bad["resid"]) > M.CALIB_MAX_RESID, bad["resid"]


# ── 재료(지어낸 G) ───────────────────────────────────────────────────────────

POS11 = [0, 3, 5, 6, 7, 10, 12, 14, 23, 24, 27]
CELLS = sorted(set(M.config.SIM_POS_OF.values()))


def _card(color, ovr=100, sim=True, pos=True):
    return {"sim": "x" if sim else "", "club": json.dumps([[color, f"c{color}"]]), "rel": "[]",
            "pos": json.dumps({c: ovr for c in CELLS}) if pos else ""}


def make_world(n_games, n_owners, colors, *, seed=1, effect=None, days=20, ovr_of=None, draw=0.0, loyal=0.0):
    """지어낸 G — 판마다 양쪽이 팀컬러를 고르게 고르고(선발 하나 = 그 팀컬러 카드 11장) 결과는 실력 차 + 심은 상성.
    effect: {(색 A, 색 B): 로짓} — A 가 B 를 만나면 A 쪽에 더합니다. loyal: 이 확률로 구단주가 늘 쓰는 팀컬러를 고릅니다."""
    rng = np.random.default_rng(seed)
    cards, lu = {}, []
    for ci, c in enumerate(colors):
        sp = [c * 1000 + k for k in range(11)]
        for s in sp:
            cards[s] = _card(c, (ovr_of or {}).get(c, 100))
        lu.append((ci + 1, sp))
    skill = rng.normal(0, 0.6, n_owners)
    o1 = rng.integers(0, n_owners, n_games)
    o2 = (o1 + rng.integers(1, n_owners, n_games)) % n_owners
    c1 = rng.integers(0, len(colors), n_games)
    c2 = rng.integers(0, len(colors), n_games)
    if loyal:
        fav = rng.integers(0, len(colors), n_owners)
        c1 = np.where(rng.random(n_games) < loyal, fav[o1], c1)
        c2 = np.where(rng.random(n_games) < loyal, fav[o2], c2)
    logit = skill[o1] - skill[o2]
    for (ca, cb), e in (effect or {}).items():
        ia, ib = colors.index(ca), colors.index(cb)
        logit = logit + np.where((c1 == ia) & (c2 == ib), e, 0.0) - np.where((c1 == ib) & (c2 == ia), e, 0.0)
    u = rng.random(n_games)
    r1 = np.where(rng.random(n_games) < draw, 0, np.where(u < M.logistic(logit), 1, -1)).astype(np.int8)
    at = M.t0_epoch(T1) - days * M.DAY_S + np.sort(rng.integers(0, days * M.DAY_S, n_games))
    ks = sorted(cards)
    G = {"at": at.astype(np.int64), "et": np.zeros(n_games, np.int8), "o1": o1.astype(np.int32), "o2": o2.astype(np.int32),
         "r1": r1, "r2": (-r1).astype(np.int8), "l1": (c1 + 1).astype(np.int32), "l2": (c2 + 1).astype(np.int32),
         "lu_id": np.array([x[0] for x in lu], np.int64), "lu_n": np.full(len(lu), 11, np.int16),
         "lu_sp": np.array([x[1] for x in lu], np.int64), "lu_pos": np.tile(np.array(POS11, np.int16), (len(lu), 1)),
         "lu_gr": np.ones((len(lu), 11), np.int16), "tgt": np.ones(n_owners, bool),
         "half": (np.arange(n_owners) % 2).astype(np.int8),
         "c_sp": np.array(ks, np.int64), "c_sim": np.array([cards[k]["sim"] for k in ks]),
         "c_club": np.array([cards[k]["club"] for k in ks]), "c_rel": np.array([cards[k]["rel"] for k in ks]),
         "c_pos": np.array([cards[k]["pos"] for k in ks]),
         "st_id": np.array(colors, np.int64), "st_step": np.ones(len(colors), np.int64), "st_mem": np.full(len(colors), 5, np.int64),
         "tm_id": np.array(colors, np.int64), "tm_name": np.array([f"c{c}" for c in colors]),
         "tm_emblem": np.array(["" for _ in colors]), "rk_name": np.array([], str), "rk_n": np.array([], np.int64)}
    return G


def test_lineup_values_main_color_unknown_and_ovr():
    G = make_world(10, 4, [101, 102])
    # 선발 3: 한 장의 시뮬레이터를 안 읽음 → 주력 모름 · OVR 모름 / 선발 4: 10장뿐 / 선발 5: 한 장 자리 OVR 없음
    sp3 = [101 * 1000 + k for k in range(10)] + [999_001]
    sp5 = [102 * 1000 + k for k in range(10)] + [999_002]
    extra = {999_001: _card(101, sim=False), 999_002: _card(102, pos=False)}
    G["lu_id"] = np.append(G["lu_id"], [3, 4, 5])
    G["lu_n"] = np.append(G["lu_n"], [11, 10, 11]).astype(np.int16)
    G["lu_sp"] = np.vstack([G["lu_sp"], sp3, np.zeros(11, np.int64), sp5])
    G["lu_pos"] = np.tile(np.array(POS11, np.int16), (5, 1))
    G["lu_gr"] = np.ones((5, 11), np.int16)
    G["lu_gr"][1, 0] = 5                                  # 선발 2 의 한 장은 5강(+6)
    for k, v in extra.items():
        G["c_sp"] = np.append(G["c_sp"], k)
        G["c_sim"], G["c_club"] = np.append(G["c_sim"], v["sim"]), np.append(G["c_club"], v["club"])
        G["c_rel"], G["c_pos"] = np.append(G["c_rel"], v["rel"]), np.append(G["c_pos"], v["pos"])
    tc, ovr = M.lineup_values(G, log=lambda *_: None)
    per = 100 + M.config.ADAPT_OVR
    assert tc.tolist() == [101, 102, M.TC_UNKNOWN, M.TC_LINEUP, 102], tc
    assert ovr.tolist()[:2] == [11 * per, 11 * per + M.config.GRADE_OVR_BONUS[5]], ovr
    assert ovr[3] == -1 and ovr[4] == -1, ovr


def test_derive_base_mask_rules():
    G = make_world(8, 6, [101, 102], ovr_of={101: 100, 102: 101})
    G["l1"][:], G["l2"][:] = 1, 2                    # 101 대 102 · 합 OVR 차 11(평균 1) — 경계 안
    G["r1"][:], G["r2"][:] = 1, -1
    G["o1"][:], G["o2"][:] = 0, 1
    G["et"][1] = 1                                   # 끝 종류
    G["r2"][2] = 1                                   # 결과 어긋남(둘 다 승)
    G["o2"][3] = 5                                   # 상대가 1만 위 대상이 아님
    G["tgt"][5] = False
    G["l2"][4] = 77                                  # 없는 선발
    G["r1"][5], G["r2"][5] = 0, 0                    # 무승부는 고르기에 남음
    D = M.derive(G, log=lambda *_: None)
    assert D["base"].tolist() == [True, False, False, False, False, True, True, True], D["base"]
    assert D["tc1"].tolist()[0] == 101 and D["tc2"].tolist()[0] == 102 and D["tc2"][4] == M.TC_LINEUP
    assert int(D["ov2"][0] - D["ov1"][0]) == 11
    G2 = make_world(4, 2, [101, 102], ovr_of={101: 100, 102: 102})
    G2["l1"][:], G2["l2"][:] = 1, 2
    assert not M.derive(G2, log=lambda *_: None)["base"].any(), "평균 OVR 차 2 가 들어왔습니다"


# ── 얼리기(작은 DB) ──────────────────────────────────────────────────────────

def _lineup_body(sp, color_pos=POS11):
    return dev_matches.lineup_body([{"spId": s, "spPosition": p, "spGrade": 1} for s, p in zip(sp, color_pos)])


def test_freeze_window_and_columns():
    d = _tmp()
    try:
        dev = sqlite3.connect(d / "dev.db")
        dev.executescript(dev_matches.SCHEMA)
        dev.execute("INSERT INTO owners(id, ouid, profile_sn) VALUES (1, 'a', 11), (2, 'b', NULL), (3, 'c', 33)")
        sp = [101 * 1000 + k for k in range(11)]
        dev.execute("INSERT INTO lineups(id, h, body) VALUES (5, 1, ?), (6, 2, ?)", (_lineup_body(sp), _lineup_body(sp)))
        start, t0 = M.t0_epoch("2026-12-01"), M.t0_epoch(T1)
        rows = [("m0", start - 1, 0, 1, 1, 5, 3, -1, 5), ("m1", t0 - 5, 0, 1, 1, 5, None, None, 5),
                ("m2", start, 0, 3, -1, 5, 1, 1, 5), ("m3", t0, 0, 1, 1, 6, 3, -1, 6)]
        dev.executemany("INSERT INTO games(match_id, at, end_type, o1, r1, l1, o2, r2, l2) VALUES (?,?,?,?,?,?,?,?,?)", rows)
        dev.commit()
        dev.close()
        f = store.open_db(d / "fifa.db")
        f.executemany("INSERT INTO card_extra(spid, pos_ovr, club_tc, rel_tc, sim_on) VALUES (?,?,?,?,?)",
                      [(s, json.dumps({c: 100 for c in CELLS}), json.dumps([[101, "c101"]]), "[]", "x") for s in sp])
        f.commit()
        f.close()
        G = M.freeze(d / "dev.db", d / "fifa.db", d / "없는 rank.db", start, t0, log=lambda *_: None)
        assert G["at"].tolist() == [start, t0 - 5], G["at"]          # [start, t0) · 시각 순
        assert G["o2"].tolist() == [1, 0] and G["r2"].tolist() == [1, M.NONE], (G["o2"], G["r2"])   # 상대 모름 = 0 번
        assert G["lu_id"].tolist() == [5], G["lu_id"]                  # 창 밖 판의 선발은 안 얼림
        assert G["tgt"].tolist() == [False, True, False, True], G["tgt"]
        assert len(G["c_sp"]) == 11 and len(G["rk_name"]) == 0
        assert not any(isinstance(v, np.ndarray) and v.dtype.kind in "US" and any("a" == x for x in v.tolist())
                       for v in G.values()), "ouid 가 얼린 재료에 들어갔습니다"
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ── 작은 세계 ────────────────────────────────────────────────────────────────

class NoGuard:
    def start(self, *_):
        pass

    def check(self, *_):
        pass


def _pair(r, a, b):
    j = M.pair_index(r, (min(a, b) << 20) | max(a, b))
    assert j is not None, (a, b)
    return j


def test_small_world_planted_pair_found_and_null_quiet():
    """심은 상성(101 이 102 를 만나면 로짓 +0.5)은 전체 길을 통과하고, 같은 세계의 다른 쌍과 심지 않은 세계는 조용해야 합니다.
    막지 않았으면(보정이 실력 차를 못 빼면) 심지 않은 세계에서도 통과가 나옵니다 — 그 꼴은 아래 null 단언이 잡습니다."""
    colors = [101, 102, 103, 104]
    planted = make_world(60_000, 240, colors, seed=11, effect={(101, 102): 0.5}, draw=0.1)
    Dp = M.derive(planted, log=lambda *_: None)
    rp = M.judge_core(planted, Dp, planted["r1"].astype(np.int8))
    j = _pair(rp, 101, 102)
    assert rp["full"][j] and rp["a"][j] > 0.05, (rp["fail_step"][j], rp["a"][j])
    assert int(rp["full"].sum()) == 1, rp["fail_step"]
    assert rp["calib"]["ok"], rp["calib"]
    null = make_world(60_000, 240, colors, seed=12, draw=0.1)
    Dn = M.derive(null, log=lambda *_: None)
    rn = M.judge_core(null, Dn, null["r1"].astype(np.int8))
    assert int(rn["full"].sum()) == 0 and rn["m"] == 6, (rn["fail_step"], rn["m"])
    assert rn["calib"]["ok"], rn["calib"]


def test_small_world_counts_and_fakes_run_to_the_end():
    colors = [101, 102, 103]
    G = make_world(9_000, 120, colors, seed=21, draw=0.1)
    D = M.derive(G, log=lambda *_: None)
    c = M.counts(G, D, log=lambda *_: None)
    assert c["games"] == 9_000 and c["picked"] == int((D["tc1"] != D["tc2"]).sum()) and c["pairs"] == 3, c
    out = M.run_fakes(G, D, NoGuard(), log=lambda *_: None)
    assert out["outcome"] in ("ok", "assert_stop", "assert_fold"), out["outcome"]
    assert set(out) >= {"fake0", "confound", "strength", "lift"} and out["lift"]["verdict"] in ("ok", "stop", "fold")
    j = M.judge(G, D, NoGuard(), log=lambda *_: None)
    assert j["outcome"] in ("pass", "fail", "assert_stop") and j["m"] == len(j["pairs"])


def test_skill_s_loo_drops_own_game():
    """가짜를 뽑는 p̂ 는 그 판을 뺀 그날 값 — 하루 한 판뿐인 사람은 시즌 값 그대로입니다."""
    G = make_world(3, 6, [101, 102])
    G["o1"][:] = [0, 2, 4]
    G["o2"][:] = [1, 3, 5]
    G["at"][:] = M.t0_epoch(T1) + np.array([0, 1, 2]) * M.DAY_S
    G["r1"][:] = [1, 1, -1]
    G["r2"][:] = [-1, -1, 1]
    D = {"cons": np.ones(3, bool)}
    sl = M.skill_s_loo(G, D, G["r1"])
    S = M.M112.FAKE_SHRINK
    p_win = (1 + S) / (1 + 2 * S)                    # 시즌 값(1승) — 그날 값에서 자기 판을 빼면 시즌 값만 남음
    assert abs(sl[0] - np.log(p_win / (1 - p_win))) < 1e-12, sl
    s = M.M112.skill_s({**G, "r2": -G["r1"]})
    assert abs(s[0] - sl[0]) > 1e-3, "자기 판이 그대로 들어갔습니다"


def test_fake_lift_is_partly_absorbed_by_reestimated_skill():
    """판정 함수가 s 를 결과 배열에서 다시 내는지 — 구단주가 팀컬러를 거의 안 바꾸면 심은 승률의 일부를 실력 값이 가져갑니다.
    s 를 실제 결과로 내면(바깥 p̂ 를 쓰는 꼴) 잡힌 a 가 심은 만큼 그대로 오릅니다(계획 절 · 1회차 B[상]2)."""
    G = make_world(40_000, 160, [101, 102, 103], seed=31, loyal=0.9, draw=0.1)
    D = M.derive(G, log=lambda *_: None)
    R = G["r1"].astype(np.int8)
    before = M.judge_core(G, D, R)
    n = len(R)
    Gs, _ = M.skill_inputs(G, D, R)
    s = M.M112.skill_s(Gs)
    phat0 = M.logistic(before["k"] * (s[:n] - s[n:]))
    j = _pair(before, 101, 102)
    size = 0.05
    gm = D["base"] & (((D["tc1"] == 101) & (D["tc2"] == 102)) | ((D["tc1"] == 102) & (D["tc2"] == 101)))
    q = np.where(gm, min(1.0, size / (1 - float(before["v"][j]))), 0.0)
    u = np.random.default_rng(5).random(n)
    dm = M.dec_mask(G, D)
    RL = M.flip_losses(R, gm & dm & (D["tc1"] == 101), gm & dm & (D["tc2"] == 101), q, u)
    after = M.judge_core(G, D, RL)
    fixed = M.pair_stats(G, D, RL, phat0, D["tc1"], D["tc2"])
    got = float(after["a"][_pair(after, 101, 102)] - before["a"][j])
    raw = float(fixed["a"][_pair(fixed, 101, 102)] - before["a"][j])
    assert raw > 0.8 * size, ("심은 크기가 안 들어갔습니다", raw)
    assert got < raw - 0.1 * size, ("다시 낸 s 가 아무것도 흡수하지 않았습니다", got, raw)
    assert got > 0, got


# ── 가르는 규칙 · 진입점 ─────────────────────────────────────────────────────

def test_judge_outcome_boundaries():
    assert M.judge_outcome(True, M.TC_MIN_PASS) == "pass"
    assert M.judge_outcome(True, M.TC_MIN_PASS - 1) == "fail"
    assert M.judge_outcome(False, 99) == "assert_stop"


def _conf(raw_n, adj_n, cal=True):
    return [{"raw": i < raw_n, "adj": i < adj_n, "calib_ok": cal} for i in range(M.CONF_PAIRS)]


def _fk(f0_adj=0, f0_cal=True, raw_n=6, adj_n=0, conf_cal=True, st_full=0, st_adj=0, st_cal=True, lift="ok"):
    return {"fake0": {"full": 0, "raw": 0, "adj": f0_adj, "calib": {"ok": f0_cal}},
            "confound": {"pairs": _conf(raw_n, adj_n, conf_cal)},
            "strength": {"all": {"full": st_full, "raw": 0, "adj": st_adj}, "calib_ok": st_cal},
            "lift": {"verdict": lift, "why": "w"}}


def test_classify_fakes_branches():
    def cls(**kw):
        o = M.classify_fakes(_fk(**kw))
        return o["outcome"], o["stop"], o["fold"]
    assert cls() == ("ok", [], [])
    assert cls(f0_adj=M.FAKE0_MAX_PASS) == ("ok", [], [])
    assert cls(f0_adj=M.FAKE0_MAX_PASS + 1)[1] == ["가짜 0"]
    assert cls(f0_cal=False)[1] == ["가짜 0"]
    assert cls(raw_n=M.CONF_MIN_RAW) == ("assert_stop", ["가짜 혼동 ①"], [])
    assert cls(raw_n=M.CONF_MIN_RAW, adj_n=5) == ("assert_stop", ["가짜 혼동 ①"], []), "① 이 멈추면 ② 는 안 봅니다"
    assert cls(conf_cal=False) == ("assert_stop", ["가짜 혼동 보정 어긋남"], [])
    assert cls(adj_n=M.CONF_MAX_ADJ) == ("ok", [], [])
    assert cls(adj_n=M.CONF_MAX_ADJ + 1) == ("assert_fold", [], ["가짜 혼동 ②"])
    assert cls(st_full=M.STRONG_MAX_PASS, st_adj=M.STRONG_MAX_PASS) == ("ok", [], [])
    assert cls(st_full=M.STRONG_MAX_PASS + 1) == ("assert_fold", [], ["가짜 전체 강약"])
    assert cls(st_adj=M.STRONG_MAX_PASS + 1) == ("assert_fold", [], ["가짜 전체 강약"])
    assert cls(st_cal=False, st_full=5) == ("assert_stop", ["가짜 전체 강약 보정 어긋남"], [])
    assert cls(lift="stop") == ("assert_stop", ["가짜 효과(w)"], [])
    assert cls(lift="fold") == ("assert_fold", [], ["가짜 효과(w)"])
    assert cls(lift="fold", f0_cal=False)[0] == "assert_stop", "멈춤이 접음보다 앞"


def _bin(lo, hi, n, full, a_bad=0.01):
    rows = [{"full": True, "a": 0.05}] * full + [{"full": False, "a": a_bad}] * (n - full)
    return {"lo": lo, "hi": hi, "n": n, "full": full, "rows": rows}


def _lift(big, small=None, cal_big=True, cal_small=True):
    small = small or [(0, 0)] * 3
    mk = lambda spec: [_bin(lo, hi, n, f) for (lo, hi), (n, f) in zip(M.LIFT_BINS, spec)]  # noqa: E731
    return {"sizes": {str(M.LIFT_SIZES[1]): {"bins": mk(big), "calib_ok": cal_big},
                      str(M.LIFT_SIZES[0]): {"bins": mk(small), "calib_ok": cal_small}}}


def test_lift_verdict_branches():
    V = M.lift_verdict
    assert V(_lift([(4, 4)] * 3, cal_small=False))["verdict"] == "stop"
    assert V(_lift([(4, 4)] * 3, cal_big=False))["verdict"] == "stop"
    assert V(_lift([(4, 4), (4, 4), (0, 0)] * 1))["bin"] == 1, "10만 넘음이 비면 1만~10만"
    assert V(_lift([(0, 0)] * 3)) == {"verdict": "fold", "why": "단언할 구간이 없음"}
    ok = V(_lift([(4, 2), (4, 2), (4, 3)], small=[(0, 0), (0, 0), (4, 3)]))
    assert ok["verdict"] == "ok" and ok["bin"] == 2 and ok["table"] == "2%p" and ok["conclusion_min_games"] == 1_000, ok
    assert V(_lift([(4, 2), (4, 2), (4, 3)], small=[(0, 0), (0, 0), (4, 2)]))["table"] == "5%p"
    assert V(_lift([(4, 2), (4, 2), (4, 3)], small=[(0, 0), (0, 0), (0, 0)]))["table"] == "5%p", "작은 구간 n 0 은 2%p 아님"
    assert V(_lift([(4, 2), (4, 1), (4, 3)]))["conclusion_min_games"] == 100_000, "바로 아래 구간이 모자라면 거기서 멈춤"
    assert V(_lift([(4, 1), (4, 2), (4, 3)]))["conclusion_min_games"] == 10_000
    assert V(_lift([(4, 2), (0, 0), (4, 3)]))["conclusion_min_games"] == 100_000, "빈 구간에서 멈춤"
    weak = _lift([(0, 0), (0, 0), (4, 2)])
    assert V(weak)["verdict"] == "fold" and "검정력" in V(weak)["why"], V(weak)
    weak["sizes"][str(M.LIFT_SIZES[1])]["bins"][2]["rows"][-1]["a"] = -0.01
    assert V(weak)["verdict"] == "stop" and "부호" in V(weak)["why"], V(weak)


def test_check_season_and_last_game_boundaries():
    t0 = M.t0_epoch(T1)
    M.check_season(t0, t0 - M.MIN_SEASON_DAYS * M.DAY_S)
    _expect_stop(lambda: M.check_season(t0, t0 - M.MIN_SEASON_DAYS * M.DAY_S + 1))
    M.check_last_game(np.array([t0 - M.LAST_GAME_GAP_S]), t0)
    _expect_stop(lambda: M.check_last_game(np.array([t0 - M.LAST_GAME_GAP_S - 1]), t0))
    _expect_stop(lambda: M.check_last_game(np.array([], np.int64), t0))


def _expect_stop(fn):
    try:
        fn()
    except M.M112.Stop:
        return
    raise AssertionError("Stop 이 아닙니다")


def test_load_frozen_refuses_other_file():
    d = _tmp()
    try:
        (d / "data.npz").write_bytes(b"other")
        try:
            M.load_frozen(d, H)
        except M.Mismatch:
            return
        raise AssertionError("다른 얼린 파일을 읽었습니다")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _small_dbs(d: Path, start: int, last_at: int):
    dev = sqlite3.connect(d / "dev.db")
    dev.executescript(dev_matches.SCHEMA)
    dev.execute("INSERT INTO owners(id, ouid, profile_sn) VALUES (1, 'a', 11), (2, 'b', 22)")
    sp = [101 * 1000 + k for k in range(11)]
    dev.execute("INSERT INTO lineups(id, h, body) VALUES (5, 1, ?)", (_lineup_body(sp),))
    dev.executemany("INSERT INTO games(match_id, at, end_type, o1, r1, l1, o2, r2, l2) VALUES (?,?,?,?,?,?,?,?,?)",
                    [("m1", start + 10, 0, 1, 1, 5, 2, -1, 5), ("m2", last_at, 0, 2, 1, 5, 1, -1, 5)])
    dev.commit()
    dev.close()
    f = store.open_db(d / "fifa.db")
    f.close()


def test_compute_freeze_swaps_file_only_on_ok():
    t0 = M.t0_epoch(T1)
    start = t0 - 15 * M.DAY_S
    for state in ("ok", "stop"):
        d = _tmp()
        try:
            _small_dbs(d, start, t0 - 5)
            go = M._compute("freeze", NoGuard(), lambda *_: None, out_dir=d / "out", dev_db=d / "dev.db",
                            fifa_db=d / "fifa.db", rank_db=d / "없음.db", season=lambda _t: (start, 202612))
            oc = go(M.Plan(T1, "freeze", "none", "first"), [])
            tmp = d / "out" / T1 / "data.tmp.npz"
            assert oc.kind == "ok" and oc.data == M.sha_file(tmp) and oc.result["games"] == 2, oc.result
            oc.finish(state)
            final = d / "out" / T1 / "data.npz"
            if state == "ok":
                assert final.exists() and not tmp.exists() and M.frozen_ok(d / "out" / T1, oc.data)
                info = json.loads((d / "out" / T1 / "freeze.json").read_text(encoding="utf-8"))
                assert info["season_id"] == 202612 and info["sha256"] == oc.data
            else:
                assert not final.exists() and not tmp.exists(), "멈춤인데 얼린 파일이 남았습니다"
        finally:
            shutil.rmtree(d, ignore_errors=True)
    d = _tmp()
    try:
        _small_dbs(d, start, t0 - M.LAST_GAME_GAP_S - 1)
        go = M._compute("freeze", NoGuard(), lambda *_: None, out_dir=d / "out", dev_db=d / "dev.db",
                        fifa_db=d / "fifa.db", rank_db=d / "없음.db", season=lambda _t: (start, 202612))
        _expect_stop(lambda: go(M.Plan(T1, "freeze", "none", "first"), []))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _frozen_world(d: Path) -> str:
    G = make_world(9_000, 120, [101, 102, 103], seed=41, draw=0.1)
    G.update({"start": np.array(M.t0_epoch(T1) - 20 * M.DAY_S), "t0": np.array(M.t0_epoch(T1)),
              "season_id": np.array(202612), "frozen_at": np.array(1)})
    tmp, h = M.save_frozen_tmp(G, d / T1)
    os.replace(tmp, d / T1 / "data.npz")
    return h


def test_compute_later_stages_dispatch_and_write():
    d = _tmp()
    try:
        h = _frozen_world(d)
        L = [row(T1, "freeze", "start"), row(T1, "freeze", "end", "ok", data=h)]
        want = {"counts": {"ok"}, "fake": {"ok", "assert_stop", "assert_fold"}, "judge": {"pass", "fail", "assert_stop"}}
        def no_freeze(_t):
            raise AssertionError("얼리기 길로 갔습니다")
        for stage in ("counts", "fake", "judge"):
            # 경로를 다 넘깁니다 — 단계 나누기가 틀려 얼리기 길로 가도 이 PC 의 진짜 dev_matches.db 를 읽지 않게(2회차 변이에서 읽다 시간 초과)
            go = M._compute(stage, NoGuard(), lambda *_: None, out_dir=d, dev_db=d / "없음.db", fifa_db=d / "없음.db",
                            rank_db=d / "없음.db", season=no_freeze)
            oc = go(M.Plan(T1, stage, "none", "first"), L)
            assert oc.kind in want[stage], (stage, oc.kind)
            oc.finish("ok")
            got = json.loads((d / T1 / f"{stage}.json").read_text(encoding="utf-8"))
            assert got["season_id"] == 202612 and got["state"] == "ok" and "mem_check" in got, (stage, sorted(got))
        assert "picked" in json.loads((d / T1 / "counts.json").read_text(encoding="utf-8"))
        assert "lift" in json.loads((d / T1 / "fake.json").read_text(encoding="utf-8"))
        assert "full" in json.loads((d / T1 / "judge.json").read_text(encoding="utf-8"))
        bad = [row(T1, "freeze", "end", "ok", data="0" * 64)]
        try:
            M._compute("counts", NoGuard(), lambda *_: None, out_dir=d)(M.Plan(T1, "counts", "none", "first"), bad)
        except M.Mismatch:
            pass
        else:
            raise AssertionError("장부와 다른 얼린 파일로 셌습니다")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_main_fold_and_status():
    out = []
    assert M.main(["--fold", "까닭"], git=FakeGit([]), log=out.append) == 2, "접을 T0 없음"
    g = FakeGit(to_fake(T1))
    assert M.main(["--fold", "버그 아님"], git=g, log=out.append) == 0
    last = g.remote[-1]
    assert (last["t0"], last["stage"], last["state"], last["rule"], last["why"]) == (T1, "fold", "fold", M.RULE_COMMIT, "버그 아님")
    assert M.main(["--fold", "또"], git=g, log=out.append) == 2 and g.pushes == 1, "이미 접힘"
    out.clear()
    assert M.main(["--status"], git=g, log=out.append) == 0
    assert any("접음(지금 규칙): 있음" in x for x in out), out
    out.clear()
    assert M.main(["--status"], git=FakeGit(frozen(T1)), log=out.append) == 0
    assert any("접음(지금 규칙): 없음" in x for x in out), out


def test_tool_files_match_plan():
    """도구 해시가 덮는 파일은 계획 절의 다섯 · 하나라도 바뀌면 해시가 바뀝니다(1회차 A[상]3)."""
    assert M.TOOL_FILES == ("tools/measure_136.py", "tools/measure_112.py", "teamcolor_calc.py", "cardstats.py", "config.py")
    hs = M.file_hashes()
    assert set(hs) == set(M.TOOL_FILES)
    for k in M.TOOL_FILES:
        assert M.tool_hash({**hs, k: "0" * 64}) != M.tool_hash(hs), k


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    if os.environ.get("M136_FAST"):     # 소스 변이(mutate.js)를 돌릴 때만 — 표 변이 하네스(13초)를 건너뜁니다
        tests = [t for t in tests if "mutation" not in t.__name__]
    failed = 0
    for t in tests:
        try:
            with watchdog.limit(t.__name__, 600 if "mutation" in t.__name__ else None):
                t()
            print(f"[OK]   {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"[FAIL] {t.__name__}: {e}")
        except Exception as e:
            failed += 1
            print(f"[ERR]  {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
