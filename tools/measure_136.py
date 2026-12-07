"""136단계 관문 측정 — 랭커끼리 팀컬러 상성을 미리 정한 규칙으로 잽니다(이 PC 전용 · 배포판 밖).

판정 규칙은 ROADMAP "## 136단계 › 관문 측정" 이 정본입니다(기준 커밋 `RULE_COMMIT`). 여기 상수는 그 절을 옮긴 것이고
**결과를 보고 여기 숫자를 바꾸지 않습니다**(바꾸려면 그 절을 먼저 고치는 커밋 · 그 해시를 `RULE_COMMIT` 에).

| 명령 | 하는 일 |
|---|---|
| `--freeze` | 열린 `T0` 의 재료(판 · 선발 · 카드 · 단계표 · 이름표 · 스냅숏 팀컬러 점유율)를 `DATA_DIR/measure_136/<T0>/data.npz` 에 한 번 얼립니다 |
| `--counts` | 판정 전 세기만(결과를 보고 규칙을 안 바꿉니다) |
| `--fake` | 가짜 0 · 가짜 혼동 · 가짜 전체 강약 · 가짜 효과 — 단언과 갈래를 `fake.json` 에 |
| `--judge` | 실제 판정 — 같은 도구 해시로 `--fake` 가 통과했을 때만 |
| `--fold 까닭` | 원인 찾기 끝에 버그가 아니라고 정했을 때 · 강제 종료가 끝내 안 돌 때 — 접음 줄 |
| `--status` | 장부와 결과 폴더 |

**장부**(`docs/measure_136_ledger.json` · 저장소): 단계마다 계산 전에 "시작" 줄을, 계산 뒤 결과를 내기 전에 "끝" 줄을
도구가 직접 그 파일만 커밋 · 푸시합니다(`git commit --only`). 다시 돌 수 있는지는 원격 장부만 보고 `TABLE` 한 표로 정합니다.
상태 · 단계 · 사건마다 할 일은 그 표에만 있고, 칸마다 `tests/test_measure_136.py` 의 이야기 테스트가 있으며
칸 하나를 바꾸는 변이가 전부 빨개지는지 같은 파일이 잽니다(8회차 검토 뒤 사용자 결정).

읽기만 합니다: `dev_matches.db`·`fifa.db`·`rank.db` 는 읽기 전용 URI. 얼린 파일에 닉네임 · ouid · 경기 id 가 없습니다
(구단주는 DB 안 번호 · 절반 나누기용 해시 한 비트만). 게임 중이면 시작하지 않습니다(`gameguard`).

numpy 를 씁니다(이 PC 에만).

    python tools/measure_136.py --status
    python tools/measure_136.py --freeze     # 12-13 0시 뒤(FIRST_T0 + 2일)
    python tools/measure_136.py --counts
    python tools/measure_136.py --fake       # bgrun 으로 감싸 띄웁니다(상태줄)
    python tools/measure_136.py --judge
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import cardstats  # noqa: E402
import config  # noqa: E402
import gameguard  # noqa: E402
import measure_112 as M112  # noqa: E402
import store  # noqa: E402
import teamcolor_calc  # noqa: E402

# ── 판정 규칙(ROADMAP 136 관문 측정 절 · 10판 · 계획 검토 끝) ─────────────────────
RULE_COMMIT = "e298cbc"            # 장부 표(TABLE)가 들어간 조각 ① 커밋 · 판정 숫자는 계획 검토 끝 dcbd7b5 그대로
FIRST_T0 = date(2026, 12, 11)      # 시즌 시작 11-26 08시에서 14일을 넘는 첫 0시 KST
FREEZE_MARGIN_D = 2                # T0 + 2일 전에는 얼리지 않음 · 뒤 T0 = 실행일 − 2일
MIN_SEASON_DAYS = 14
LAST_GAME_GAP_S = 3600             # 얼린 판 at 최댓값이 T0 앞 1시간 안에 없으면 수집 빈틈
OVR_DIFF_MAX = 1                   # |양쪽 평균 실효 OVR 차| ≤ 1 (합으로 ≤ 11)
TC_MIN_OWNERS = 50                 # 양쪽 합친 서로 다른 구단주 > 50
TC_MIN_SIDE_OWNERS = 15            # 쪽마다 > 15
TC_BH_Q = 0.05
TC_MIN_PASS = 5                    # 전체 길 통과가 이보다 적으면 접음(첫 관문) · 떨어짐(뒤 관문)
CALIB_MAX_RESID = 0.01             # 다른 절반 10분위 잔차 평균 절댓값 > 1%p 면 보정 어긋남
CALIB_BINS = 10
J4_SHARE = 0.5                     # |a| ≥ 0.5 · |v − 0.5|

FAKE_SEED = 136_2026               # 고정 · FAIL 이어도 안 바꿉니다
FAKE0_MAX_PASS = 1                 # 가짜 0 보정 길 0~1
CONF_PAIRS = 10
CONF_RENAME_P = 0.7
CONF_MIN_RAW = 5                   # 원값 길 10쌍 중 > 5
CONF_MAX_ADJ = 1                   # 보정 길 0~1
STRONG_COLORS = 5
STRONG_LIFT = 0.03
STRONG_MAX_PASS = 1
LIFT_SIZES = (0.02, 0.05)
LIFT_BINS = ((1_000, 10_000), (10_000, 100_000), (100_000, None))
LIFT_PER_BIN = 4
LIFT_TOP_SHARE = 0.75              # 단언 구간 ⌈0.75 · n⌉
LIFT_LOW_SHARE = 0.5               # 아래 구간 ⌈0.5 · n⌉

MATCH_TYPE = 52
DAY_S = 86_400
KST = timezone(timedelta(hours=9))
NONE = -9

DEV_DB = config.DATA_DIR / "dev_matches.db"
RANK_DB = config.DATA_DIR / "rank.db"
OUT_DIR = config.DATA_DIR / "measure_136"
LEDGER_REL = "docs/measure_136_ledger.json"
TOOL_FILES = ("tools/measure_136.py", "tools/measure_112.py", "teamcolor_calc.py", "cardstats.py", "config.py")
STAGES = ("freeze", "counts", "fake", "judge")


class Refuse(Exception):
    """시작하지 않음 — 장부에 아무것도 안 씁니다. by = "table"(장부 표가 거부) · "check"(그 밖의 검사).
    앞 단계 검사가 표 칸을 대신 막아 주면 칸 변이가 안 보이므로 테스트가 누가 막았는지까지 봅니다."""

    def __init__(self, msg: str, by: str = "check"):
        super().__init__(msg)
        self.by = by


# ── 장부 표(상태 · 단계 · 사건 → 할 일) ─────────────────────────────────────────
#
# 열쇠 셋:
#   시작 (단계, 앞 상태, 사건)   앞 상태 = none · start(시작만 · 강제 종료) · stop(멈춤) · ok · nofreeze · pass · fail · fold
#                               · judging(세기 · 가짜에서 본 그 T0 의 판정이 시작만 남음 — 판정 난 것으로 칩니다)
#                               사건 = begin · begin_same(시작만 남은 줄과 같은 도구 해시) · begin_other
#                               할 일 = run(그 T0 로 돎) · new(새 T0) · refuse
#   끝   (단계, 관문, 결과)     관문 = first(장부에 통과가 없음) · later · 결과 = 계산이 낸 것 → 장부에 적을 상태
#   환경 ("all", 사건, "-")     push_reject → reset(장부 커밋만 되돌리고 원격을 받은 뒤 멈춤) · mismatch(얼린 파일 ≠ 장부) → stop
#
# 단계의 앞 상태는 그 T0 의 판정이 끝났으면(pass · fail) 판정 상태입니다. 얼리기의 앞 상태는 가장 늦은 T0 전체의 상태입니다.
TABLE: dict[tuple[str, str, str], str] = {
    # 얼리기
    ("freeze", "none", "begin"): "new",          # 장부에 T0 가 없음 — FIRST_T0(그 뒤면 실행일 − 2일)
    ("freeze", "start", "begin_same"): "run",    # 강제 종료 — 같은 해시로만 다시
    ("freeze", "start", "begin_other"): "refuse",
    ("freeze", "stop", "begin"): "run",          # 결과 전 예외 — 고친 코드로 같은 T0
    ("freeze", "ok", "begin"): "refuse",         # 한 T0 는 한 번만 얼림
    ("freeze", "nofreeze", "begin"): "new",      # 그 T0 를 버리고 다음 실행일 T0(첫 관문은 한 번만 — 끝 표)
    ("freeze", "pass", "begin"): "new",          # 공개마다 새 T0
    ("freeze", "fail", "begin"): "new",
    ("freeze", "fold", "begin"): "refuse",
    # 세기 · 가짜 — 보고와 단언이라 결과를 본 뒤에도 다시 돌 수 있음(판정은 --judge 만)
    ("counts", "none", "begin"): "run",
    ("counts", "start", "begin_same"): "run",
    ("counts", "start", "begin_other"): "refuse",
    ("counts", "stop", "begin"): "run",
    ("counts", "ok", "begin"): "run",
    ("counts", "pass", "begin"): "refuse",       # 판정 난 T0 는 닫힘
    ("counts", "fail", "begin"): "refuse",
    ("counts", "fold", "begin"): "refuse",
    ("counts", "judging", "begin"): "refuse",    # 판정이 시작만 남음 = 판정 난 것
    ("fake", "none", "begin"): "run",
    ("fake", "start", "begin_same"): "run",
    ("fake", "start", "begin_other"): "refuse",  # 가짜 FAIL 을 보고 고쳐 다시 돌면 "버그가 아니면 접음" 을 건너뜀(8회차 [중]1)
    ("fake", "stop", "begin"): "run",            # 원인 찾기 중 — 판정 쪽 코드를 고쳐 같은 얼린 파일로
    ("fake", "ok", "begin"): "run",              # 판정이 같은 해시의 가짜 통과를 요구하므로 고친 뒤 다시
    ("fake", "pass", "begin"): "refuse",
    ("fake", "fail", "begin"): "refuse",
    ("fake", "fold", "begin"): "refuse",
    ("fake", "judging", "begin"): "refuse",      # 다른 해시로 가짜를 다시 통과시키면 판정을 같은 해시로 다시 못 냅니다
    # 판정
    ("judge", "none", "begin"): "run",
    ("judge", "start", "begin_same"): "run",     # 시작만 남은 판정은 판정 난 것 — 같은 해시로 같은 결과를 다시 내는 길만
    ("judge", "start", "begin_other"): "refuse",
    ("judge", "stop", "begin"): "run",           # 보정 어긋남 · 결과 전 예외 — 고친 코드로 같은 얼린 파일
    ("judge", "pass", "begin"): "refuse",
    ("judge", "fail", "begin"): "refuse",
    ("judge", "fold", "begin"): "refuse",
    # 끝 — 얼리기
    ("freeze", "first", "ok"): "ok",
    ("freeze", "later", "ok"): "ok",
    ("freeze", "first", "nofreeze"): "nofreeze",   # 수집 빈틈 · 게임 · 시즌 14일 미만 · 시즌 번호
    ("freeze", "first", "nofreeze2"): "fold",      # 첫 관문의 두 번째 얼리지 못함
    ("freeze", "later", "nofreeze"): "nofreeze",
    ("freeze", "first", "exception"): "stop",
    ("freeze", "later", "exception"): "stop",
    # 끝 — 세기
    ("counts", "first", "ok"): "ok",
    ("counts", "later", "ok"): "ok",
    ("counts", "first", "guard"): "stop",
    ("counts", "later", "guard"): "stop",
    ("counts", "first", "exception"): "stop",
    ("counts", "later", "exception"): "stop",
    # 끝 — 가짜
    ("fake", "first", "ok"): "ok",
    ("fake", "later", "ok"): "ok",
    ("fake", "first", "guard"): "stop",
    ("fake", "later", "guard"): "stop",
    ("fake", "first", "exception"): "stop",
    ("fake", "later", "exception"): "stop",
    ("fake", "first", "assert_stop"): "stop",      # 원인 찾기(가짜 0 · 혼동 ① · 부호 · 보정 어긋남)
    ("fake", "later", "assert_stop"): "stop",
    ("fake", "first", "assert_fold"): "fold",      # 혼동 ② · 전체 강약 · 검정력
    ("fake", "later", "assert_fold"): "fold",
    # 끝 — 판정
    ("judge", "first", "pass"): "pass",
    ("judge", "later", "pass"): "pass",
    ("judge", "first", "fail"): "fold",            # 첫 관문의 실패는 접음
    ("judge", "later", "fail"): "fail",            # 뒤 관문의 실패는 떨어짐(결론 지운 파일)
    ("judge", "first", "guard"): "stop",
    ("judge", "later", "guard"): "stop",
    ("judge", "first", "exception"): "stop",
    ("judge", "later", "exception"): "stop",
    ("judge", "first", "assert_stop"): "stop",     # 보정 어긋남
    ("judge", "later", "assert_stop"): "stop",
    # 환경
    ("all", "push_reject", "-"): "reset",
    ("all", "mismatch", "-"): "stop",
}
BEGIN_ACTIONS = ("run", "new", "refuse")
END_STATES = ("ok", "stop", "nofreeze", "fold", "pass", "fail")
ENV_ACTIONS = ("reset", "stop", "run")
FINAL = ("pass", "fail")


def t0_str(d: date) -> str:
    return d.isoformat()


def t0_epoch(t0: str) -> int:
    return int(datetime.combine(date.fromisoformat(t0), datetime.min.time(), KST).timestamp())


def kst_today(now: float) -> date:
    return datetime.fromtimestamp(now, KST).date()


def blocking_fold(L: list[dict]) -> dict | None:
    """지금 규칙(`RULE_COMMIT`)으로 적힌 접음 — 있으면 어느 T0 로도 돌지 않음. 규칙 커밋이 바뀐 접음은 풀린 것."""
    return next((e for e in reversed(L) if e.get("state") == "fold" and e.get("rule") == RULE_COMMIT), None)


def regime(L: list[dict]) -> list[dict]:
    """마지막(풀린) 접음 뒤의 줄 — 풀린 뒤에는 새 관문(첫 관문)으로 다시 셉니다."""
    last = max((i for i, e in enumerate(L) if e.get("state") == "fold"), default=-1)
    return L[last + 1:]


def _last(R, t0, stage):
    return next((e for e in reversed(R) if e["t0"] == t0 and e["stage"] == stage), None)


def _entry_status(e) -> str:
    if e is None:
        return "none"
    return "start" if e["event"] == "start" else e["state"]


def status(R, t0, stage) -> str:
    j = _last(R, t0, "judge")
    if j is not None and j["event"] == "end" and j["state"] in FINAL:
        return j["state"]
    if j is not None and j["event"] == "start" and stage in ("counts", "fake"):
        return "judging"
    return _entry_status(_last(R, t0, stage))


def first_gate(R) -> bool:
    return not any(e["stage"] == "judge" and e.get("state") == "pass" for e in R)


def _t0s(R) -> list[str]:
    out: list[str] = []
    for e in R:
        if e["t0"] not in out:
            out.append(e["t0"])
    return out


def _open_t0(R) -> str | None:
    """가장 늦게 얼린(얼리기 끝이 ok) T0."""
    for t in reversed(_t0s(R)):
        f = _last(R, t, "freeze")
        if f is not None and f["event"] == "end" and f["state"] == "ok":
            return t
    return None


def _new_t0(L, now) -> str:
    alls = [e["t0"] for e in L]
    if not alls:
        return t0_str(FIRST_T0)
    t = t0_str(kst_today(now) - timedelta(days=FREEZE_MARGIN_D))
    if t <= max(alls):
        raise Refuse(f"새 T0({t})가 장부의 T0({max(alls)})보다 늦지 않습니다 — 다음 날 다시")
    return t


@dataclass(frozen=True)
class Plan:
    t0: str
    stage: str
    prev: str
    gate: str


def begin(L: list[dict], stage: str, now: float, tool: str) -> Plan:
    """원격 장부 L 로 이 단계를 시작할 수 있는지 — 안 되면 Refuse(장부에 아무것도 안 씀)."""
    R = regime(L)
    if blocking_fold(L) is not None:
        t0, prev = L[-1]["t0"], "fold"
    elif stage == "freeze":
        ts = _t0s(R)
        t0 = ts[-1] if ts else None
        prev = status(R, t0, "freeze") if t0 else "none"
    else:
        t0 = _open_t0(R)
        if t0 is None:
            raise Refuse("얼린 T0 가 없습니다 — --freeze 먼저")
        prev = status(R, t0, stage)
    event = "begin"
    if prev == "start":
        last = _last(R, t0, stage)
        event = "begin_same" if last["tool"] == tool else "begin_other"
    act = TABLE[(stage, prev, event)]
    if act == "refuse":
        raise Refuse(f"{stage}: 앞 상태 {prev} · {event} — 표가 거부합니다(T0 {t0})", by="table")
    if act == "new":
        if stage != "freeze":           # 새 T0 는 얼리기만 받습니다 — 표가 그렇게 적혔으면 표 오류
            raise ValueError(f"장부 표 오류: {stage} 의 ({prev}, {event}) 가 new")
        t0 = _new_t0(L, now)
    if stage == "freeze" and now < t0_epoch(t0) + FREEZE_MARGIN_D * DAY_S:
        raise Refuse(f"T0 {t0} + {FREEZE_MARGIN_D}일 전에는 얼리지 않습니다")
    if stage == "fake" and status(R, t0, "counts") != "ok":
        raise Refuse("--counts 가 끝나지 않았습니다")
    if stage == "judge":
        fk = _last(R, t0, "fake")
        if fk is None or fk["event"] != "end" or fk["state"] != "ok" or fk["tool"] != tool:
            raise Refuse("같은 도구 해시로 --fake 가 통과하지 않았습니다")
    return Plan(t0, stage, prev, "first" if first_gate(R) else "later")


def end_state(L: list[dict], plan: Plan, outcome: str) -> str:
    """계산이 낸 결과 → 장부에 적을 상태. 첫 관문의 두 번째 얼리지 못함은 nofreeze2."""
    R = regime(L)
    if plan.stage == "freeze" and outcome == "nofreeze" and plan.gate == "first" and any(
            e.get("state") == "nofreeze" for e in R):
        outcome = "nofreeze2"
    return TABLE[(plan.stage, plan.gate, outcome)]


def entry(plan: Plan, event: str, tool: str, *, state=None, data=None, why="", now=None) -> dict:
    return {"t0": plan.t0, "stage": plan.stage, "event": event, "state": state, "tool": tool, "data": data,
            "rule": RULE_COMMIT, "why": why,
            "at": datetime.fromtimestamp(now if now is not None else time.time(), KST).isoformat(timespec="seconds")}


def frozen_hash(R, t0) -> str | None:
    f = _last(R, t0, "freeze")
    return f["data"] if f is not None and f["event"] == "end" and f["state"] == "ok" else None


def dump_ledger(L) -> str:
    return "[\n" + ",\n".join(json.dumps(e, ensure_ascii=False, sort_keys=True) for e in L) + ("\n" if L else "") + "]\n"


# ── git(장부 커밋 · 푸시) ──────────────────────────────────────────────────────

class GitStop(Exception):
    """git 조건이 안 맞음 · 푸시 거절 — 결과를 내지 않고 멈춤."""


class Git:
    def __init__(self, root: Path = ROOT, rel: str = LEDGER_REL, branch: str = "master"):
        self.root, self.rel, self.branch = Path(root), rel, branch

    def _g(self, *args, check=True) -> subprocess.CompletedProcess:
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if check and r.returncode != 0:
            raise GitStop(f"git {' '.join(args[:2])} 실패: {(r.stderr or r.stdout).strip()[:300]}")
        return r

    def precheck(self) -> None:
        """master 이고 origin/master 앞에 다른 커밋이 없고 장부에 커밋 안 한 변경이 없을 때만(7회차 [중]3)."""
        br = self._g("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if br != self.branch:
            raise GitStop(f"지금 브랜치가 {br} — {self.branch} 에서만 돕니다")
        self._g("fetch", "origin", self.branch)
        if self._g("status", "--porcelain", "--", self.rel).stdout.strip():
            raise GitStop("장부 파일에 커밋 안 한 변경이 있습니다")
        ahead = self._g("rev-list", f"origin/{self.branch}..HEAD").stdout.split()
        if ahead:
            raise GitStop(f"origin/{self.branch} 앞에 커밋 {len(ahead)}개 — 먼저 푸시하거나 정리하세요")
        if self._g("rev-list", f"HEAD..origin/{self.branch}").stdout.split():
            self._g("merge", "--ff-only", f"origin/{self.branch}")

    def remote_ledger(self) -> list[dict]:
        r = self._g("show", f"origin/{self.branch}:{self.rel}", check=False)
        if r.returncode != 0:
            return []
        try:
            got = json.loads(r.stdout)
        except ValueError as e:
            raise GitStop(f"원격 장부를 못 읽음: {e}") from e
        if not isinstance(got, list):
            raise GitStop("원격 장부가 목록이 아님")
        return got

    def append_push(self, e: dict) -> list[dict]:
        """원격 장부 + 한 줄을 그 파일만 커밋해 푸시 — 거절되면 그 커밋만 되돌리고 원격을 받은 뒤 GitStop."""
        self.precheck()
        L = self.remote_ledger() + [e]
        p = self.root / self.rel
        p.parent.mkdir(parents=True, exist_ok=True)
        existed = self._g("ls-files", "--error-unmatch", self.rel, check=False).returncode == 0
        p.write_text(dump_ledger(L), encoding="utf-8")
        if not existed:
            self._g("add", "--", self.rel)
        self._g("commit", "--only", "-m", f"측정 136 장부: {e['t0']} {e['stage']} {e['event']} {e.get('state') or ''}".strip(),
                "--", self.rel)
        r = self._g("push", "origin", f"HEAD:{self.branch}", check=False)
        if r.returncode != 0:
            self.on_push_reject()
            raise GitStop(f"푸시 거절 · 실패 — 장부 커밋을 되돌렸습니다. 같은 도구로 다시 돌리세요({(r.stderr or '').strip()[:200]})")
        return L

    def on_push_reject(self) -> None:
        act = TABLE[("all", "push_reject", "-")]
        if act == "reset":
            self._g("reset", "--soft", "HEAD~1")
            self._g("restore", "--staged", "--worktree", "--source=HEAD", "--", self.rel, check=False)
            if self._g("cat-file", "-e", f"HEAD:{self.rel}", check=False).returncode != 0:
                self._g("rm", "--cached", "-q", "--", self.rel, check=False)
                try:
                    (self.root / self.rel).unlink()
                except OSError:
                    pass
            self._g("fetch", "origin", self.branch, check=False)
            self._g("merge", "--ff-only", f"origin/{self.branch}", check=False)


# ── 시간 · 해시 ──────────────────────────────────────────────────────────────

def file_hashes() -> dict[str, str]:
    return {rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() for rel in TOOL_FILES}


def tool_hash(hs: dict[str, str] | None = None) -> str:
    hs = hs or file_hashes()
    return hashlib.sha256("".join(f"{k}={hs[k]}\n" for k in TOOL_FILES).encode()).hexdigest()


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ── 얼리기 ───────────────────────────────────────────────────────────────────

def freeze(dev_db: Path, fifa_db: Path, rank_db: Path, start: int, t0: int, log=print) -> dict:
    """[start, t0) 판 + 그 판의 선발 + 카드 · 단계표 · 이름표 + 같은 기간 스냅숏 팀컬러 점유율 → 숫자 · 글자 배열."""
    c = M112._ro(dev_db)
    try:
        n = c.execute("SELECT COUNT(*) FROM games WHERE at >= ? AND at < ?", (start, t0)).fetchone()[0]
        names = ("at", "et", "o1", "r1", "l1", "o2", "r2", "l2")
        dts = (np.int64, np.int8, np.int32, np.int8, np.int32, np.int32, np.int8, np.int32)
        cols = {k: np.empty(n, dt) for k, dt in zip(names, dts)}
        cur = c.execute("SELECT at, end_type, o1, r1, l1, o2, r2, l2 FROM games WHERE at >= ? AND at < ?", (start, t0))
        i = 0
        while True:
            rows = cur.fetchmany(200_000)
            if not rows:
                break
            arr = np.array([[NONE if v is None else v for v in r] for r in rows], dtype=np.int64)
            for j, k in enumerate(names):
                cols[k][i:i + len(rows)] = arr[:, j]
            i += len(rows)
            log(f"  판 {i:,}/{n:,}")
        if i != n:
            raise M112.Stop("판 수가 읽는 도중 바뀜")
        cols["o2"][cols["o2"] < 0] = 0
        order = np.argsort(cols["at"], kind="stable")
        for k in names:
            cols[k] = cols[k][order]
        want = np.unique(np.concatenate([cols["l1"], cols["l2"]]))
        want = want[want >= 0]
        wset = set(want.tolist())
        lu_id, lu_sp, lu_pos, lu_gr, lu_n = [], [], [], [], []
        for lid, body in c.execute("SELECT id, body FROM lineups"):
            if lid not in wset:
                continue
            try:
                ps = M112.lineup_players(body)
            except (ValueError, struct.error):   # 깨진 선발은 선수 0명으로
                ps = []
            row = (ps + [(0, 0, 0)] * 11)[:11] if len(ps) == 11 else [(0, 0, 0)] * 11
            lu_id.append(lid)
            lu_n.append(len(ps))
            lu_sp.append([p[0] for p in row])
            lu_pos.append([p[1] for p in row])
            lu_gr.append([p[2] for p in row])
        maxo = c.execute("SELECT MAX(id) FROM owners").fetchone()[0] or 0
        tgt = np.zeros(maxo + 1, bool)
        half = np.zeros(maxo + 1, np.int8)
        for oid, ouid, sn in c.execute("SELECT id, ouid, profile_sn FROM owners"):
            if sn is not None:
                tgt[oid] = True
                half[oid] = M112._owner_half(ouid)
    finally:
        c.close()
    lo = np.argsort(np.array(lu_id, np.int64), kind="stable")
    G = {**cols, "lu_id": np.array(lu_id, np.int64)[lo], "lu_n": np.array(lu_n, np.int16)[lo],
         "lu_sp": np.array(lu_sp, np.int64).reshape(-1, 11)[lo], "lu_pos": np.array(lu_pos, np.int16).reshape(-1, 11)[lo],
         "lu_gr": np.array(lu_gr, np.int16).reshape(-1, 11)[lo], "tgt": tgt, "half": half}
    spids = sorted({int(s) for s in G["lu_sp"][G["lu_n"] == 11].ravel()})
    f = M112._ro(fifa_db)
    try:
        ex = store.load_card_extras(f, spids)
        steps = store.load_step_members(f)
        meta = [dict(zip(("id", "name", "emblem"), r)) for r in f.execute("SELECT id, name, emblem FROM teamcolor_meta")]
    finally:
        f.close()
    ks = sorted(ex)
    G.update({"c_sp": np.array(ks, np.int64),
              "c_sim": np.array([str(ex[k].get("sim_on") or "") for k in ks]),
              "c_club": np.array([str(ex[k].get("club_tc") or "") for k in ks]),
              "c_rel": np.array([str(ex[k].get("rel_tc") or "") for k in ks]),
              "c_pos": np.array([str(ex[k].get("pos_ovr") or "") for k in ks]),
              "st_id": np.array([s[0] for s in steps], np.int64), "st_step": np.array([s[1] for s in steps], np.int64),
              "st_mem": np.array([-1 if s[2] is None else s[2] for s in steps], np.int64),
              "tm_id": np.array([m["id"] for m in meta], np.int64), "tm_name": np.array([str(m["name"]) for m in meta]),
              "tm_emblem": np.array([str(m["emblem"] or "") for m in meta])})
    rk_name, rk_n = rank_shares(rank_db, start, t0)
    G.update({"rk_name": np.array(rk_name), "rk_n": np.array(rk_n, np.int64)})
    return G


def rank_shares(rank_db: Path, start: int, t0: int) -> tuple[list[str], list[int]]:
    """[start, t0) 스냅숏의 1만 위 팀컬러 사람 수 합(E5 보고용 · 이름 기준)."""
    if not Path(rank_db).exists():
        return [], []
    lo = datetime.fromtimestamp(start, KST).replace(tzinfo=None).isoformat(timespec="seconds")
    hi = datetime.fromtimestamp(t0, KST).replace(tzinfo=None).isoformat(timespec="seconds")
    c = M112._ro(rank_db)
    try:
        rows = c.execute("SELECT t.key, SUM(t.n) FROM tier_counts t JOIN snapshots s ON s.id = t.snapshot_id"
                         " WHERE t.kind = 'team_color' AND t.tier = 10000 AND s.taken_at >= ? AND s.taken_at < ?"
                         " GROUP BY t.key", (lo, hi)).fetchall()
    finally:
        c.close()
    return [r[0] for r in rows], [int(r[1]) for r in rows]


def save_frozen_tmp(G: dict, d: Path) -> tuple[Path, str]:
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "data.tmp.npz"
    np.savez(tmp, **G)
    return tmp, sha_file(tmp)


def frozen_ok(d: Path, want_hash: str | None) -> bool:
    """결과 폴더의 얼린 파일이 장부 해시와 같은가. 푸시 뒤 바꿔 끼우기 전에 끊긴 임시 파일은 해시가 맞을 때만 이어 끼웁니다."""
    p, tmp = d / "data.npz", d / "data.tmp.npz"
    if want_hash is None:
        return False
    if not p.exists() and tmp.exists() and sha_file(tmp) == want_hash:
        os.replace(tmp, p)
    return p.exists() and sha_file(p) == want_hash


def load_frozen(d: Path, want_hash: str) -> dict:
    if not frozen_ok(d, want_hash):
        raise Mismatch(f"얼린 파일이 장부와 다릅니다({d})")
    p = d / "data.npz"
    z = np.load(p, allow_pickle=False)
    return {k: z[k] for k in z.files}


class Mismatch(Exception):
    """결과 폴더 ≠ 장부."""


# ── 얼린 재료 → 판마다 주력 · 실효 OVR ─────────────────────────────────────────

def material_of(G) -> tuple[teamcolor_calc.Material, dict[int, dict]]:
    ex = {int(s): {"sim_on": sim or None, "club_tc": cl or None, "rel_tc": rl or None, "pos_ovr": po or None}
          for s, sim, cl, rl, po in zip(G["c_sp"], G["c_sim"], G["c_club"], G["c_rel"], G["c_pos"])}
    steps = [(int(i), int(s), None if m < 0 else int(m)) for i, s, m in zip(G["st_id"], G["st_step"], G["st_mem"])]
    meta = [{"id": int(i), "name": str(n)} for i, n in zip(G["tm_id"], G["tm_name"])]
    return teamcolor_calc.material(ex, steps, meta), ex


TC_UNKNOWN, TC_NONE, TC_LINEUP = -1, -2, -3


def lineup_values(G, log=print) -> tuple[np.ndarray, np.ndarray]:
    """선발마다 (주력 팀컬러 id · TC_* , 실효 OVR 11장 합 · 모르면 −1)."""
    mat, ex = material_of(G)
    n = len(G["lu_id"])
    tc = np.full(n, TC_LINEUP, np.int64)
    ovr = np.full(n, -1, np.int64)
    memo: dict[tuple, int] = {}
    for i in range(n):
        if G["lu_n"][i] != 11:
            continue
        sp = [int(x) for x in G["lu_sp"][i]]
        key = tuple(sorted(sp))
        got = memo.get(key)
        if got is None:
            lu = teamcolor_calc.active([mat.cards.get(s) for s in sp], mat.need, mat.names)
            got = memo[key] = (lu.main.id if lu.main else TC_NONE) if lu.club_known else TC_UNKNOWN
        tc[i] = got
        total = 0
        for s, po, gr in zip(sp, G["lu_pos"][i], G["lu_gr"][i]):
            v, _why = cardstats.effective_ovr(int(po), int(gr), ex.get(s))
            if v is None:
                total = -1
                break
            total += v
        ovr[i] = total
        if i and i % 100_000 == 0:
            log(f"  선발 {i:,}/{n:,}")
    return tc, ovr


def derive(G, log=print) -> dict:
    """판마다 tc1 · tc2 · ovr1 · ovr2 · 일관성 · 고르기(팀컬러 조건 뺀 것)."""
    tc_l, ovr_l = lineup_values(G, log)
    ids = G["lu_id"]
    out = {}
    for s in ("1", "2"):
        l = G["l" + s]
        if not len(ids):
            out["tc" + s], out["ov" + s] = np.full(len(l), TC_LINEUP, np.int64), np.full(len(l), -1, np.int64)
            continue
        j = np.clip(np.searchsorted(ids, l), 0, len(ids) - 1)
        ok = (l >= 0) & (ids[j] == l)
        out["tc" + s] = np.where(ok, tc_l[j], TC_LINEUP)
        out["ov" + s] = np.where(ok, ovr_l[j], -1)
    r1, r2 = G["r1"], G["r2"]
    cons = ((r1 == 1) & (r2 == -1)) | ((r1 == -1) & (r2 == 1)) | ((r1 == 0) & (r2 == 0))
    tg = G["tgt"]
    base = ((G["et"] == 0) & cons & tg[G["o1"]] & tg[G["o2"]] & (out["ov1"] >= 0) & (out["ov2"] >= 0)
            & (np.abs(out["ov1"] - out["ov2"]) <= 11 * OVR_DIFF_MAX))
    out.update({"cons": cons, "base": base, "day": M112.kst_day(G["at"])})
    return out


# ── 판정 함수(결과 배열만 받고 s · k · p̂ 를 안에서 냅니다) ────────────────────────

def logistic(x):
    return 1.0 / (1.0 + np.exp(-x))


def fit_k(x, y, k0: float = 1.0) -> float:
    """로지스틱(k · x) 최대 우도(뉴턴)."""
    k = k0
    for _ in range(50):
        p = logistic(k * x)
        g = float(((y - p) * x).sum())
        h = float((p * (1 - p) * x * x).sum())
        if h <= 0:
            break
        step = g / h
        k += step
        if abs(step) < 1e-10:
            break
    return k


def calibration(x, y, half) -> dict:
    """1쪽 구단주 해시 절반 0 에서 k 를 맞추고 절반 1 에서 로그 손실 · 실력 차 10분위 잔차 평균."""
    a, b = half == 0, half == 1
    if a.sum() == 0 or b.sum() == 0:
        return {"ok": False, "why": "절반이 빔"}
    k = fit_k(x[a], y[a])
    p = np.clip(logistic(k * x[b]), 1e-12, 1 - 1e-12)
    ll = float(-(y[b] * np.log(p) + (1 - y[b]) * np.log(1 - p)).mean())
    edges = np.quantile(x[b], np.linspace(0, 1, CALIB_BINS + 1))
    bins = np.clip(np.searchsorted(edges, x[b], side="right") - 1, 0, CALIB_BINS - 1)
    res = [float((y[b][bins == i] - p[bins == i]).mean()) if (bins == i).any() else 0.0 for i in range(CALIB_BINS)]
    return {"k_half": k, "logloss": ll, "resid": res, "ok": max(abs(r) for r in res) <= CALIB_MAX_RESID}


def skill_inputs(G, D, R1):
    """일관성 마스크를 실제 r1 · r2 로 고정한 사본 — 가짜는 r2 = −r1(2회차 A[중]2)."""
    R2 = np.where(D["cons"], -R1, R1)
    Gs = {"r1": R1, "r2": R2, "et": G["et"], "at": G["at"], "o1": G["o1"], "o2": G["o2"], "tgt": G["tgt"]}
    return Gs, R2


def judge_core(G, D, R1, tc1=None, tc2=None) -> dict:
    tc1 = D["tc1"] if tc1 is None else tc1
    tc2 = D["tc2"] if tc2 is None else tc2
    Gs, R2 = skill_inputs(G, D, R1)
    s = M112.skill_s(Gs)
    n = len(R1)
    x = s[:n] - s[n:]
    tg = G["tgt"]
    kd = (G["et"] == 0) & D["cons"] & (R1 != 0) & tg[G["o1"]] & tg[G["o2"]]
    y = (R1[kd] == 1).astype(float)
    k = fit_k(x[kd], y)
    cal = calibration(x[kd], y, G["half"][G["o1"][kd]])
    phat = logistic(k * x)
    ps = pair_stats(G, D, R1, phat, tc1, tc2)
    ps.update(judge_steps(ps))
    ps.update({"k": k, "calib": cal})
    return ps


def pair_stats(G, D, R1, phat, tc1, tc2) -> dict:
    m = D["base"] & (tc1 >= 0) & (tc2 >= 0) & (tc1 != tc2)
    idx = np.nonzero(m)[0]
    a1 = tc1[idx] < tc2[idx]
    A = np.where(a1, tc1[idx], tc2[idx]).astype(np.int64)
    B = np.where(a1, tc2[idx], tc1[idx]).astype(np.int64)
    key = (A << 20) | B
    ya = np.where(a1, R1[idx], -R1[idx])
    pa = np.where(a1, phat[idx], 1 - phat[idx])
    own_a = np.where(a1, G["o1"][idx], G["o2"][idx]).astype(np.int64)
    own_b = np.where(a1, G["o2"][idx], G["o1"][idx]).astype(np.int64)
    uc, cinv = np.unique(key, return_inverse=True)
    nc = len(uc)
    dec = ya != 0
    win = (ya == 1).astype(float)
    n_games = np.bincount(cinv, minlength=nc)
    n_dec = np.bincount(cinv, weights=dec, minlength=nc)
    wins = np.bincount(cinv, weights=win * dec, minlength=nc)
    odd = (D["day"][idx] % 2) == 1
    with np.errstate(invalid="ignore", divide="ignore"):
        v = wins / n_dec
        a = np.bincount(cinv, weights=np.where(dec, win - pa, 0.0), minlength=nc) / n_dec
        rv = np.where(dec, win - v[cinv], 0.0)
        ra = np.where(dec, win - pa - a[cinv], 0.0)
        se_v = np.sqrt(M112._cluster_var(cinv, own_a, rv, nc, n_dec) + M112._cluster_var(cinv, own_b, rv, nc, n_dec))
        se_a = np.sqrt(M112._cluster_var(cinv, own_a, ra, nc, n_dec) + M112._cluster_var(cinv, own_b, ra, nc, n_dec))
        z_v = (v - 0.5) / se_v
        z_a = a / se_a
        halves = {}
        for name, h in (("odd", odd), ("even", ~odd)):
            nd = np.bincount(cinv, weights=dec & h, minlength=nc)
            halves["v_" + name] = np.bincount(cinv, weights=win * (dec & h), minlength=nc) / nd
            halves["a_" + name] = np.bincount(cinv, weights=np.where(dec & h, win - pa, 0.0), minlength=nc) / nd
    oa = np.unique(cinv.astype(np.int64) * (1 << 22) + own_a)
    ob = np.unique(cinv.astype(np.int64) * (1 << 22) + own_b)
    owners = np.bincount(np.unique(np.concatenate([oa, ob])) >> 22, minlength=nc)
    return {"key": uc, "A": uc >> 20, "B": uc & ((1 << 20) - 1), "n_games": n_games, "n_dec": n_dec, "v": v, "a": a,
            "se_v": se_v, "se_a": se_a, "z_v": z_v, "z_a": z_a, "p_v": M112.norm_p2(z_v), "p_a": M112.norm_p2(z_a),
            "owners": owners, "owners_a": np.bincount(oa >> 22, minlength=nc), "owners_b": np.bincount(ob >> 22, minlength=nc),
            **halves}


def _sgn(x):
    return np.where(np.isfinite(x), np.sign(np.nan_to_num(x)), 0.0)


def judge_steps(ps) -> dict:
    """판정 1 · 2a · 2v · 3 · 4 와 길 셋(전체 · 원값 · 보정). BH 의 m 은 칸 하한을 넘은 쌍 수."""
    elig = (ps["owners"] > TC_MIN_OWNERS) & (ps["owners_a"] > TC_MIN_SIDE_OWNERS) & (ps["owners_b"] > TC_MIN_SIDE_OWNERS) \
        & (ps["n_dec"] > 0)
    e = np.nonzero(elig)[0]
    bh_a = np.zeros(len(elig), bool)
    bh_v = np.zeros(len(elig), bool)
    pa = np.where(np.isfinite(ps["z_a"]), ps["p_a"], 1.0)
    pv = np.where(np.isfinite(ps["z_v"]), ps["p_v"], 1.0)
    bh_a[e] = M112.bh(pa[e], q=TC_BH_Q)
    bh_v[e] = M112.bh(pv[e], q=TC_BH_Q)
    sv_o, sv_e = _sgn(ps["v_odd"] - 0.5), _sgn(ps["v_even"] - 0.5)
    sa_o, sa_e = _sgn(ps["a_odd"]), _sgn(ps["a_even"])
    h_v = (sv_o == sv_e) & (sv_o != 0)
    h_a = (sa_o == sa_e) & (sa_o != 0)
    h_full = h_v & h_a & (sv_o == sa_o)
    sv, sa = _sgn(ps["v"] - 0.5), _sgn(ps["a"])
    with np.errstate(invalid="ignore"):
        j4 = (sv == sa) & (sa != 0) & (np.abs(np.nan_to_num(ps["a"])) >= J4_SHARE * np.abs(np.nan_to_num(ps["v"] - 0.5)))
    full = elig & bh_a & bh_v & h_full & j4
    raw = elig & bh_v & h_v
    adj = elig & bh_a & h_a
    fail = np.full(len(elig), "", dtype=object)
    for name, ok in (("4", j4), ("3", h_full), ("2v", bh_v), ("2a", bh_a), ("1", elig)):
        fail[~ok] = name           # 뒤에서 앞으로 덮어 가장 앞 단계가 남습니다
    fail[full] = ""
    return {"elig": elig, "bh_a": bh_a, "bh_v": bh_v, "h_full": h_full, "h_v": h_v, "h_a": h_a, "j4": j4,
            "full": full, "raw": raw, "adj": adj, "fail_step": fail, "m": int(elig.sum())}


def pair_index(ps, key) -> int | None:
    j = int(np.searchsorted(ps["key"], key))
    return j if j < len(ps["key"]) and ps["key"][j] == key else None


# ── 가짜 자료 ────────────────────────────────────────────────────────────────

def dec_mask(G, D) -> np.ndarray:
    return (G["et"] == 0) & D["cons"] & (G["r1"] != 0)


def skill_s_loo(G, D, R1) -> np.ndarray:
    """그 판을 뺀 s — 그날 승 · 판수에서 자기 판을 뺍니다(시즌 값은 그대로 · 2회차 A[중]1)."""
    Gs, R2 = skill_inputs(G, D, R1)
    r1, r2 = Gs["r1"], Gs["r2"]
    dec = (G["et"] == 0) & (((r1 == 1) & (r2 == -1)) | ((r1 == -1) & (r2 == 1)))
    day = M112.kst_day(G["at"])
    day = day - day.min()
    person = np.concatenate([G["o1"], G["o2"]]).astype(np.int64)
    win = np.concatenate([r1 == 1, r2 == 1])
    d2 = np.concatenate([dec, dec])
    dd = np.concatenate([day, day])
    no = len(G["tgt"])
    S = M112.FAKE_SHRINK
    w = np.bincount(person, weights=win & d2, minlength=no)
    nn = np.bincount(person, weights=d2, minlength=no)
    P = (w + S) / (nn + 2 * S)
    pk = person * 8192 + dd
    uk, inv = np.unique(pk, return_inverse=True)
    wd = np.bincount(inv, weights=win & d2)[inv] - (win & d2)
    nd = np.bincount(inv, weights=d2)[inv] - d2
    pd = (wd + S * P[person]) / (nd + S)
    return np.log(pd / (1 - pd))


def draw_fake0(G, D, rng) -> tuple[np.ndarray, float]:
    """가짜 0 — 결정 판 전부를 실력 값만으로 다시 뽑습니다(무승부 그대로). k 는 실제로 맞춘 값."""
    R = G["r1"].astype(np.int8)
    Gs, _ = skill_inputs(G, D, R)
    s = M112.skill_s(Gs)
    n = len(R)
    tg = G["tgt"]
    kd = dec_mask(G, D) & tg[G["o1"]] & tg[G["o2"]]
    k = fit_k((s[:n] - s[n:])[kd], (R[kd] == 1).astype(float))
    sl = skill_s_loo(G, D, R)
    p = logistic(k * (sl[:n] - sl[n:]))
    u = rng.random(n)
    dm = dec_mask(G, D)
    R0 = R.copy()
    R0[dm] = np.where(u[dm] < p[dm], 1, -1)
    return R0, k


def flip_losses(R, sel_a1, sel_a2, q, u) -> np.ndarray:
    """sel_a1: 1쪽을 올릴 판 · sel_a2: 2쪽을 올릴 판 — 그쪽 패를 확률 q(판마다)로 승으로."""
    R = R.copy()
    m1 = sel_a1 & (R == -1) & (u < q)
    m2 = sel_a2 & (R == 1) & (u < q)
    R[m1] = 1
    R[m2] = -1
    return R


def _paths(r, idx=None) -> dict:
    sl = slice(None) if idx is None else idx
    return {"full": int(r["full"][sl].sum()), "raw": int(r["raw"][sl].sum()), "adj": int(r["adj"][sl].sum())}


def _pair_row(G, r, j) -> dict:
    return {"A": int(r["A"][j]), "B": int(r["B"][j]), "n_games": int(r["n_games"][j]), "owners": int(r["owners"][j]),
            "v": float(r["v"][j]), "a": float(r["a"][j]), "z_v": float(r["z_v"][j]), "z_a": float(r["z_a"][j]),
            "full": bool(r["full"][j]), "raw": bool(r["raw"][j]), "adj": bool(r["adj"][j]), "fail_step": str(r["fail_step"][j])}


def run_fakes(G, D, guard, log=print) -> dict:
    rng = np.random.default_rng(FAKE_SEED)
    out: dict = {"stop": [], "fold": []}
    guard.start("가짜 0")
    R0, k_real = draw_fake0(G, D, rng)
    r0 = judge_core(G, D, R0)
    guard.check("가짜 0")
    e0 = r0["elig"]
    with np.errstate(invalid="ignore"):
        zshare = float((np.abs(r0["z_a"][e0]) > 1.96).mean()) if e0.any() else None
    out["fake0"] = {**_paths(r0), "m": r0["m"], "z_a_over_196": zshare, "k_real": k_real, "k": r0["k"], "calib": r0["calib"]}
    log(f"가짜 0: 보정 길 {out['fake0']['adj']} · 원값 길 {out['fake0']['raw']} · 전체 길 {out['fake0']['full']} · m {r0['m']}"
        f" · 보정 {'OK' if r0['calib']['ok'] else '어긋남'}")

    # 가짜 혼동 — 판이 많은 쌍 10개(X < Y) · 실력 상위 절반의 Y 판은 0.7 로 X, 하위 절반의 X 판은 0.7 로 Y
    guard.start("가짜 혼동")
    el = np.nonzero(e0)[0]
    pick = el[np.argsort(-r0["n_games"][el], kind="stable")[:CONF_PAIRS]]
    Gs0, _ = skill_inputs(G, D, R0)
    ps = M112.person_skill(Gs0)
    tg = G["tgt"]
    top = ps > (np.median(ps[tg]) if tg.any() else 0.5)
    n = len(R0)
    person = np.concatenate([G["o1"], G["o2"]]).astype(np.int64)
    pd_key = person * 8192 + np.concatenate([D["day"], D["day"]]) - D["day"].min()
    uk, inv = np.unique(pd_key, return_inverse=True)
    conf = []
    for i in pick:
        X, Y = int(r0["A"][i]), int(r0["B"][i])
        flip = (rng.random(len(uk)) < CONF_RENAME_P)[inv]
        tc = np.concatenate([D["tc1"], D["tc2"]]).copy()
        topp = top[person]
        to_x = (tc == Y) & topp & flip
        to_y = (tc == X) & ~topp & flip
        tc[to_x], tc[to_y] = X, Y
        rc = judge_core(G, D, R0, tc[:n], tc[n:])
        j = pair_index(rc, (X << 20) | Y)
        conf.append({"X": X, "Y": Y, **(_pair_row(G, rc, j) if j is not None else {"gone": True, "raw": False, "adj": False}),
                     "calib_ok": rc["calib"]["ok"]})
        guard.check(f"혼동 {len(conf)}/{len(pick)}")
    out["confound"] = {"pairs": conf}
    log(f"가짜 혼동: 원값 {sum(c['raw'] for c in conf)} · 보정 {sum(c['adj'] for c in conf)} / {len(conf)}")

    # 가짜 전체 강약 — 판이 많은 팀컬러 5개에 상대가 누구든 +3%p
    guard.start("가짜 전체 강약")
    pm = D["base"] & (D["tc1"] >= 0) & (D["tc2"] >= 0) & (D["tc1"] != D["tc2"])
    ids, cnt = np.unique(np.concatenate([D["tc1"][pm], D["tc2"][pm]]), return_counts=True)
    strong = ids[np.argsort(-cnt, kind="stable")[:STRONG_COLORS]]
    s1, s2 = np.isin(D["tc1"], strong), np.isin(D["tc2"], strong)
    dm = dec_mask(G, D)
    up1, up2 = dm & s1 & ~s2, dm & s2 & ~s1
    q1 = np.zeros(n)
    q2 = np.zeros(n)
    for c in strong:
        side1, side2 = up1 & (D["tc1"] == c), up2 & (D["tc2"] == c)
        wins = int((R0[side1] == 1).sum() + (R0[side2] == -1).sum())
        tot = int(side1.sum() + side2.sum())
        w = wins / tot if tot else 0.5
        q = min(1.0, STRONG_LIFT / (1 - w)) if w < 1 else 0.0
        q1[side1], q2[side2] = q, q
    u = rng.random(n)
    RS = flip_losses(R0, up1, np.zeros(n, bool), q1, u)
    RS = flip_losses(RS, np.zeros(n, bool), up2, q2, u)
    rs = judge_core(G, D, RS)
    has = np.isin(rs["A"], strong) | np.isin(rs["B"], strong)
    e = rs["elig"]
    out["strength"] = {"colors": strong.tolist(), "all": _paths(rs, e), "with": _paths(rs, e & has),
                       "without": _paths(rs, e & ~has), "a_with": _quant(rs["a"][e & has]), "a_without": _quant(rs["a"][e & ~has]),
                       "calib_ok": rs["calib"]["ok"]}
    log(f"가짜 전체 강약: 전체 길 {out['strength']['all']['full']} · 보정 길 {out['strength']['all']['adj']}")

    # 가짜 효과(검정력)
    guard.start("가짜 효과")
    chosen = {}
    for lo, hi in LIFT_BINS:
        inb = el[(r0["n_games"][el] >= lo) & ((r0["n_games"][el] < hi) if hi else True)]
        chosen[(lo, hi)] = inb[np.argsort(-r0["n_games"][inb], kind="stable")[:LIFT_PER_BIN]].tolist()
    u = rng.random(n)
    lift = {"sizes": {}}
    for size in LIFT_SIZES:
        sel1, sel2 = np.zeros(n, bool), np.zeros(n, bool)
        q = np.zeros(n)
        for idxs in chosen.values():
            for i in idxs:
                A, B = int(r0["A"][i]), int(r0["B"][i])
                gm = pm & (((D["tc1"] == A) & (D["tc2"] == B)) | ((D["tc1"] == B) & (D["tc2"] == A)))
                w0 = float(r0["v"][i])
                qq = min(1.0, size / (1 - w0)) if w0 < 1 else 0.0
                sel1 |= gm & (D["tc1"] == A)
                sel2 |= gm & (D["tc2"] == A)
                q[gm] = qq
        RL = flip_losses(R0, sel1 & dm, sel2 & dm, q, u)
        rl = judge_core(G, D, RL)
        bins = []
        for (lo, hi), idxs in chosen.items():
            rows = []
            for i in idxs:
                key = int(r0["key"][i])
                j = pair_index(rl, key)
                row = _pair_row(G, rl, j)
                row.update({"v0_minus_half": float(r0["v"][i] - 0.5), "a0": float(r0["a"][i]),
                            "absorb": float((rl["a"][j] - r0["a"][i]) / size)})
                rows.append(row)
            bins.append({"lo": lo, "hi": hi, "n": len(rows), "rows": rows, "full": sum(r["full"] for r in rows)})
        lift["sizes"][str(size)] = {"bins": bins, "calib_ok": rl["calib"]["ok"]}
        guard.check(f"효과 {size}")
    lift.update(lift_verdict(lift))
    out["lift"] = lift
    log(f"가짜 효과: {lift['verdict']} · {lift['why']} · 표 {lift.get('table')} · 결론 하한 {lift.get('conclusion_min_games')}")
    classify_fakes(out)
    log(f"가짜 결과: {out['outcome']} · 멈춤 {out['stop']} · 접음 {out['fold']}")
    return out


def classify_fakes(out: dict) -> dict:
    """가짜 넷의 단언 → 멈춤(원인 찾기) · 접음 목록과 결과. 계획 절의 갈래를 한 곳에 모았습니다(조건 변이가 닿게).
    멈춤: 가짜 0 FAIL · 혼동 ① · 보정 어긋남(어느 가짜든) · 효과의 부호 반대. 접음: 혼동 ② · 전체 강약 · 검정력 부족."""
    stop, fold = [], []
    f0 = out["fake0"]
    f0["ok"] = f0["adj"] <= FAKE0_MAX_PASS and f0["calib"]["ok"]
    if not f0["ok"]:
        stop.append("가짜 0")
    cf = out["confound"]
    conf = cf["pairs"]
    cf["a1_raw"] = sum(c["raw"] for c in conf) > CONF_MIN_RAW
    cf["a2_adj"] = sum(c["adj"] for c in conf) <= CONF_MAX_ADJ
    cf["calib_ok"] = all(c["calib_ok"] for c in conf)
    if not cf["a1_raw"] or not cf["calib_ok"]:
        stop.append("가짜 혼동 ①" if not cf["a1_raw"] else "가짜 혼동 보정 어긋남")
    elif not cf["a2_adj"]:
        fold.append("가짜 혼동 ②")
    st = out["strength"]
    st["ok"] = st["all"]["full"] <= STRONG_MAX_PASS and st["all"]["adj"] <= STRONG_MAX_PASS
    if not st["calib_ok"]:
        stop.append("가짜 전체 강약 보정 어긋남")
    elif not st["ok"]:
        fold.append("가짜 전체 강약")
    lift = out["lift"]
    if lift["verdict"] == "stop":
        stop.append("가짜 효과(" + lift["why"] + ")")
    elif lift["verdict"] == "fold":
        fold.append("가짜 효과(" + lift["why"] + ")")
    out["stop"], out["fold"] = stop, fold
    out["outcome"] = "assert_stop" if stop else ("assert_fold" if fold else "ok")
    return out


def _quant(a) -> dict:
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    if not len(a):
        return {"n": 0}
    return {"n": len(a), "mean": float(a.mean()), "q10": float(np.quantile(a, 0.1)), "q50": float(np.quantile(a, 0.5)),
            "q90": float(np.quantile(a, 0.9))}


def lift_verdict(lift) -> dict:
    """단언 구간(10만 넘음 · 그 n 이 0 이면 1만~10만)에서 5%p 전체 길 ⌈0.75 n⌉ — 화면 크기 · 아래 구간 결론."""
    big, small = lift["sizes"][str(LIFT_SIZES[1])], lift["sizes"][str(LIFT_SIZES[0])]
    if not (big["calib_ok"] and small["calib_ok"]):
        return {"verdict": "stop", "why": "보정 어긋남"}
    k = next((i for i in (2, 1) if big["bins"][i]["n"] > 0), None)
    if k is None:
        return {"verdict": "fold", "why": "단언할 구간이 없음"}
    b = big["bins"][k]
    need = math.ceil(LIFT_TOP_SHARE * b["n"])
    if b["full"] < need:
        bad = [r for r in b["rows"] if not r["full"]]
        if any(r["a"] < 0 for r in bad):
            return {"verdict": "stop", "why": "보정값 부호가 반대(버그)", "bin": k}
        return {"verdict": "fold", "why": f"검정력 부족({b['full']} < {need})", "bin": k}
    sb = small["bins"][k]
    table = "2%p" if sb["n"] > 0 and sb["full"] >= math.ceil(LIFT_TOP_SHARE * sb["n"]) else "5%p"
    floor = big["bins"][k]["lo"]
    for lower in reversed(big["bins"][:k]):
        if lower["n"] == 0 or lower["full"] < math.ceil(LIFT_LOW_SHARE * lower["n"]):
            break
        floor = lower["lo"]
    return {"verdict": "ok", "why": "", "bin": k, "table": table, "conclusion_min_games": floor}


# ── 판정 · 세기 ──────────────────────────────────────────────────────────────

def judge(G, D, guard, log=print) -> dict:
    guard.start("판정")
    r = judge_core(G, D, G["r1"].astype(np.int8))
    names = {int(i): str(nm) for i, nm in zip(G["tm_id"], G["tm_name"])}
    pairs = []
    for j in np.nonzero(r["elig"])[0]:
        row = _pair_row(G, r, j)
        row.update({"a_name": names.get(row["A"], ""), "b_name": names.get(row["B"], ""), "se_a": float(r["se_a"][j]),
                    "se_v": float(r["se_v"][j]), "p_a": float(r["p_a"][j]), "p_v": float(r["p_v"][j])})
        pairs.append(row)
    n_full = int(r["full"].sum())
    out = {"m": r["m"], "k": r["k"], "calib": r["calib"], "full": n_full, "raw": int(r["raw"].sum()), "adj": int(r["adj"].sum()),
           "pairs": pairs}
    out["outcome"] = judge_outcome(r["calib"]["ok"], n_full)
    log(f"판정: m {r['m']} · 전체 길 {n_full} · 보정 {'OK' if r['calib']['ok'] else '어긋남'} → {out['outcome']}")
    return out


def judge_outcome(calib_ok: bool, n_full: int) -> str:
    """보정 어긋남이면 멈춤 · 전체 길 통과가 `TC_MIN_PASS` 이상이면 통과 · 아니면 실패(첫 관문은 표가 접음으로)."""
    if not calib_ok:
        return "assert_stop"
    return "pass" if n_full >= TC_MIN_PASS else "fail"


def counts(G, D, log=print) -> dict:
    tg = G["tgt"]
    both = tg[G["o1"]] & tg[G["o2"]]
    known11 = (D["tc1"] >= 0) & (D["tc2"] >= 0)
    pm = D["base"] & known11 & (D["tc1"] != D["tc2"])
    names = {int(i): str(nm) for i, nm in zip(G["tm_id"], G["tm_name"])}
    sides = np.concatenate([D["tc1"][pm], D["tc2"][pm]])
    ids, cnt = np.unique(sides, return_counts=True)
    top = np.argsort(-cnt, kind="stable")[:20]
    rk = dict(zip(G["rk_name"].tolist(), G["rk_n"].tolist()))
    rk_tot = sum(rk.values()) or 1
    e5 = [{"name": names.get(int(ids[i]), str(ids[i])), "game_share": float(cnt[i] / max(len(sides), 1)),
           "rank_share": rk.get(names.get(int(ids[i]), ""), 0) / rk_tot} for i in top]
    r = pair_stats(G, D, G["r1"].astype(np.int8), np.full(len(G["r1"]), 0.5), D["tc1"], D["tc2"])
    st = judge_steps(r)
    e = st["elig"]
    out = {"games": len(G["at"]), "both_target": int(((G["et"] == 0) & both).sum()),
           "both_known": int(((G["et"] == 0) & both & known11).sum()),
           "ovr_within": int(D["base"].sum()), "same_color": int((D["base"] & known11 & (D["tc1"] == D["tc2"])).sum()),
           "picked": int(pm.sum()), "pairs": len(r["key"]), "elig": int(e.sum()), "bins": {},
           "lineups": len(G["lu_id"]), "cards": len(G["c_sp"]), "e5": e5}
    for lo, hi in LIFT_BINS:
        m = e & (r["n_games"] >= lo) & ((r["n_games"] < hi) if hi else True)
        out["bins"][f"{lo}~{hi or ''}"] = int(m.sum())
    log(json.dumps(out, ensure_ascii=False, indent=1, default=M112._jsonable))
    return out


# ── 진입점 ───────────────────────────────────────────────────────────────────

class Progress(M112.Progress):
    def __init__(self):
        super().__init__()
        self.path = M112.PROGRESS_DIR / f"measure-136-{os.getpid()}.txt"

    def set(self, msg: str) -> None:
        try:
            M112.PROGRESS_DIR.mkdir(parents=True, exist_ok=True)
            self.path.write_text(f"136 관문 측정 · {msg} · 경과 {int((time.monotonic() - self.t0) // 60)}분\n", encoding="utf-8")
        except OSError:
            pass


@dataclass
class Outcome:
    kind: str                     # TABLE 끝 열쇠의 결과
    result: dict
    data: str | None = None       # 얼린 파일 해시
    finish: object = None         # 장부 푸시 뒤에 할 일(파일 바꿔 끼우기 · 결과 파일)


def run_stage(stage: str, compute, *, git: Git, now: float | None = None, tool: str | None = None,
              game=gameguard.game_running, log=print, out_dir: Path = OUT_DIR) -> int:
    """시작 줄 푸시 → 계산 → 끝 줄 푸시 → 결과 내기. compute(plan, ledger) → Outcome."""
    now = time.time() if now is None else now
    tool = tool or tool_hash()
    git.precheck()
    L = git.remote_ledger()
    plan = begin(L, stage, now, tool)
    if game():
        raise Refuse("게임이 켜져 있습니다")
    data = None if stage == "freeze" else frozen_hash(regime(L), plan.t0)
    if stage != "freeze" and not frozen_ok(out_dir / plan.t0, data):
        if TABLE[("all", "mismatch", "-")] == "stop":
            raise Refuse(f"얼린 파일이 장부와 다릅니다({out_dir / plan.t0}) — 다시 얼리지 않습니다. 그 T0 는 --fold")
    L = git.append_push(entry(plan, "start", tool, data=data, now=now))
    try:
        oc = compute(plan, L)
    except M112.Stop as e:
        oc = Outcome("nofreeze" if stage == "freeze" else "guard", {"why": str(e)})
    except Exception as e:  # noqa: BLE001 — 결과 전 예외는 멈춤으로 푸시(8회차 [상]1)
        oc = Outcome("exception", {"why": f"{type(e).__name__}: {e}"})
    state = end_state(L, plan, oc.kind)
    git.append_push(entry(plan, "end", tool, state=state, data=oc.data if stage == "freeze" else data,
                          why=str(oc.result.get("why", "")), now=time.time()))
    if callable(oc.finish):
        oc.finish(state)
    log(f"[{state}] {stage} · T0 {plan.t0}" + (f" · {oc.result.get('why')}" if oc.result.get("why") else ""))
    return 0 if state in ("ok", "pass") else 2


def check_season(t0e: int, start: int) -> None:
    if t0e - start < MIN_SEASON_DAYS * DAY_S:
        raise M112.Stop(f"T0 − SEASON_START 가 {MIN_SEASON_DAYS}일 미만")


def check_last_game(at, t0e: int) -> None:
    if not len(at) or int(at.max()) < t0e - LAST_GAME_GAP_S:
        raise M112.Stop("T0 앞 1시간 안에 판이 없음(수집 빈틈)")


def _season(t0e: int) -> tuple[int, int]:
    start = M112.season_start(config.DB_PATH, RANK_DB)
    check_season(t0e, start)
    return start, M112.season_id_of(config.DB_PATH, start, t0e)


def _compute(stage: str, guard, log, *, out_dir: Path | None = None, dev_db: Path | None = None,
             fifa_db: Path | None = None, rank_db: Path | None = None, season=None):
    """경로 · 시즌은 테스트가 바꿔 끼울 수 있게 인자로(기본은 이 PC 의 DATA_DIR)."""
    def go(plan: Plan, L) -> Outcome:
        d = (out_dir or OUT_DIR) / plan.t0
        t0e = t0_epoch(plan.t0)
        head = {"rule_commit": RULE_COMMIT, "tool_sha256": file_hashes(), "t0": plan.t0}
        if stage == "freeze":
            guard.start("얼리기")
            start, sid = (season or _season)(t0e)
            G = freeze(dev_db or DEV_DB, fifa_db or config.DB_PATH, rank_db or RANK_DB, start, t0e, log=log)
            guard.check("얼리기")
            check_last_game(G["at"], t0e)
            G.update({"start": np.array(start), "t0": np.array(t0e), "season_id": np.array(sid),
                      "frozen_at": np.array(int(time.time()))})
            tmp, h = save_frozen_tmp(G, d)
            info = {**head, "season_start": start, "season_id": sid, "games": len(G["at"]), "max_at": int(G["at"].max()),
                    "lineups": len(G["lu_id"]), "cards": len(G["c_sp"]), "sha256": h, "peak_mem": M112.peak_mem()}

            def fin(state):
                if state == "ok":
                    os.replace(tmp, d / "data.npz")
                    M112.save_json(d / "freeze.json", info)
                else:
                    tmp.unlink(missing_ok=True)
            return Outcome("ok", info, data=h, finish=fin)
        G = load_frozen(d, frozen_hash(regime(L), plan.t0))
        guard.start("재료")
        D = derive(G, log=lambda *_: None)
        head.update({"season_start": int(G["start"]), "season_id": int(G["season_id"]), "frozen_at": int(G["frozen_at"])})
        if stage == "counts":
            r = counts(G, D, log=lambda *_: None)
            kind = "ok"
        elif stage == "fake":
            r = run_fakes(G, D, guard, log=lambda *_: None)
            kind = r["outcome"]
        else:
            r = judge(G, D, guard, log=lambda *_: None)
            kind = r["outcome"]
        mem = M112.peak_mem()
        r["peak_mem"] = mem
        r["mem_check"] = "상한 검사 건너뜀(메모리를 못 읽음)" if mem is None else "상한 검사함"

        def fin(state):
            M112.save_json(d / f"{stage}.json", {**head, "state": state, **r})
            log(json.dumps({k: v for k, v in r.items() if k not in ("pairs",)}, ensure_ascii=False, default=M112._jsonable)[:4000])
        return Outcome(kind, {"why": "; ".join(r.get("stop", []) + r.get("fold", []))}, finish=fin)
    return go


def main(argv=None, git=None, log=None) -> int:
    ap = argparse.ArgumentParser(description="136단계 관문 측정")
    g = ap.add_mutually_exclusive_group(required=True)
    for f in ("--freeze", "--counts", "--fake", "--judge", "--status"):
        g.add_argument(f, action="store_true")
    g.add_argument("--fold", metavar="까닭")
    a = ap.parse_args(argv)
    log = log or (lambda m: print(m, flush=True))
    git = git or Git()
    try:
        if a.status:
            git.precheck()
            L = git.remote_ledger()
            for e in L:
                log(f"{e['t0']} {e['stage']:<6} {e['event']:<5} {e.get('state') or '':<8} {e.get('why') or ''}")
            log(f"접음(지금 규칙): {'있음' if blocking_fold(L) else '없음'} · 도구 해시 {tool_hash()[:12]}")
            return 0
        if a.fold is not None:
            git.precheck()
            L = git.remote_ledger()
            R = regime(L)
            ts = _t0s(R)
            if not ts or blocking_fold(L):
                raise Refuse("접을 T0 가 없거나 이미 접혔습니다")
            git.append_push(entry(Plan(ts[-1], "fold", "", ""), "end", tool_hash(), state="fold", why=a.fold))
            log(f"[fold] T0 {ts[-1]} · {a.fold}")
            return 0
        stage = next(s for s in STAGES if getattr(a, s))
        prog = Progress()
        guard = M112.Guard(progress=prog)
        try:
            return run_stage(stage, _compute(stage, guard, log), git=git, log=log)
        finally:
            prog.clear()
    except (Refuse, GitStop) as e:
        log(f"[멈춤] {e}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
