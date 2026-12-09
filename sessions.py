"""세션 · 경기를 돌린 시간 · 연패 끊는 패턴(97단계 조각 1 — docs/ROADMAP "## 97단계"). 화면 없음 · 순수 계산 · 화면은 core_api 로.

| 함수 | 화면 | 메모 |
|---|---|---|
| `split_sessions(matches)` | [흐름 › 플레이 기록 › 세션] | 세션 = `SESSION_GAP_MIN` 분 넘게 쉬거나 **KST 0시를 넘으면 끊는다** |
| `session_rows(sessions, mixed, points)` · `size_bins` · `session_luck` | 〃 | 줄(날짜·시각·판 수·승무패·승률·점수 변화) · 판 수 구간별 승률 · 운 범위 밖 세션 수 대 기대 |
| `play_time(sessions)` · `period_totals` | [플레이 기록 › 경기 시간] | "경기를 돌린 시간(추정)" — 앉아 있던 시간이 아니다 |
| `match_context(details, ouid)` · `streak_break(matches, ctx)` | [플레이 기록 › 연패] | 연패 뒤 다음 판을 끊음(승) 대 이어짐으로 — 조건 셋 고정 |
| `season_spans(seasons, now)` · `season_pace(…)` | [흐름 › 시즌 돌아보기] 맨 위 X1 줄·그래프 | 시즌 시작부터 경과 일수로 맞춘 지난 시즌 같은 시점과의 비교 |
| `elo_pace(rows, spans, now)` · `elo_pace_span(curve, lo, hi, ranks)` · `elo_pace_summary(p, span, season_days, estimated)` | [승률 그래프 › 점수·예측] [지난 시즌과 견주기] | 고른 구간에서 두 시즌 오르내림·같은 날 평균 차이 · 경과 일수마다 이번·지난 시즌 점수(그날 마지막 값 · 하루 경계는 시즌 시작 시각) · 점수는 그날 값이라 지난 시즌 기록이 중간부터만 있어도 그린다(`prev_from`) |
| `season_review(…)` · `top_scorer(…)` | 〃 카드 열둘 | 고른 시즌 한 장 — 늘 저장된 경기에서 그때그때 계산(얼리지 않는다 · U7) |
| `streak_note(matches, ctx, now)` | 대시보드 머리 칸 한 줄(Y1) | 지금 `Y1_MIN_LOSS` 연패 이상이고 마지막 경기가 `Y1_RECENT_H` 시간 안일 때만 |

규칙(근거 ROADMAP 97 F1·F2·U6):
- 감독모드는 켜 두면 혼자 돌아 30분 끊기만으로는 126시간짜리 세션이 나온다(실측) — 그래서 0시에서도 끊는다.
- **경기를 돌린 시간** = 세션마다 (마지막 판 시작 − 첫 판 시작 + 한 판 길이). 한 판 길이는 그 계정 세션 안 간격의 중앙값
  (간격이 `Y2_MIN_GAPS` 개 미만이면 `Y2_GAME_MIN_FALLBACK`). 세션이 0시에서 끊기므로 하루 합은 24시간을 못 넘는다(0시를 넘겨
  끝나는 마지막 한 판 길이만큼은 넘을 수 있어 `DAY_CAP_MIN` 으로 자른다).
- **연패 뒤 다음 판**: 연패는 세션·날짜와 무관하게 이어 센다(F2 와 같다). 무승부·오류는 연패를 끊는다.
  끊음 = 승 / 이어짐 = 무·패 — 승률 규칙과 같은 두 갈래(`habits._chi_table`). 표 셋 = 검정 셋이라 문턱은 `N20_ALPHA / N1_TESTS`.
  연패가 다음 판을 망친다는 근거는 이 자료에 없었다(F2) — 그래서 이 모듈은 좋음·나쁨을 말하지 않고 표만 만든다.
- 승률은 이 모듈이 클래스를 만들지 않는다 — `rate` 는 부르는 쪽이 정한 `mixed` 로 `win_pct` 를 한 번 낸 값이다
  (`habits.HabitBin` 꼴 · RATE_CLASSES 에 안 넣는 이유).
"""
from __future__ import annotations

import math
import statistics
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import config
import habits
import matchtime
import records
from analysis import MIN_COND
from models import MatchSummary, drop_ids, is_mixed, is_weak, longest_streaks, parse_match, rated, wdl, win_pct
from stats import _me_opp, _num, _played, formation_of, win_rewards

DAY_CAP_MIN = 24 * 60
_NO_FORMATION = formation_of([])   # 선발을 못 읽은 경기(몰수 등)의 표기 — 포메이션을 모르는 것으로 본다


def _wdl(ms: list[MatchSummary]) -> tuple[int, int, int]:
    w = d = l = 0
    for m in ms:
        v = habits._result_value(m.result)
        w += v == "승"
        d += v == "무"
        l += v == "패"
    return w, d, l


# ── Y3 세션 ─────────────────────────────────────────────────────────────────
@dataclass
class Session:
    matches: list[MatchSummary] = field(default_factory=list)   # 시각 순
    ongoing: bool = False   # 마지막 세션만 — 아직 이어지는 중일 수 있다(경기는 1~2시간마다·검색할 때 받아 온다)

    @property
    def start(self) -> datetime:
        return self.matches[0].match_date

    @property
    def end(self) -> datetime:
        return self.matches[-1].match_date

    @property
    def day(self) -> date:
        return self.start.date()

    @property
    def games(self) -> int:
        return len(self.matches)

    @property
    def wdl(self) -> tuple[int, int, int]:
        return _wdl(self.matches)


def _game_length(sessions: list[Session]) -> tuple[float, bool, int]:
    """(한 판 길이 분, 기본값을 썼나, 간격 수) — 세션 안 간격의 중앙값. 간격이 `Y2_MIN_GAPS` 개 미만이면 기본값."""
    gaps = [(b.match_date - a.match_date).total_seconds() / 60
            for s in sessions for a, b in zip(s.matches, s.matches[1:])]
    if len(gaps) >= config.Y2_MIN_GAPS:
        return statistics.median(gaps), False, len(gaps)
    return float(config.Y2_GAME_MIN_FALLBACK), True, len(gaps)


def split_sessions(matches: list[MatchSummary], now: datetime | None = None) -> list[Session]:
    """오래된 세션부터. 앞 판 시작과의 간격이 `SESSION_GAP_MIN` 분을 넘거나(`habits.habit_tables` 와 같은 '넘게') 날짜(KST)가
    바뀌면 새 세션. 날짜 없는 경기는 뺀다.
    now 를 주면 마지막 세션의 `ongoing` 을 정한다: 마지막 판 시작에서 now 까지가 `SESSION_GAP_MIN` + 한 판 길이 이내이고
    같은 날이면 참(날이 바뀌었으면 이어 해도 새 세션이라 아니다)."""
    dated = sorted((m for m in matches if m.match_date is not None), key=lambda m: m.match_date)
    out: list[Session] = []
    prev: datetime | None = None
    for m in dated:
        if (prev is None or (m.match_date - prev).total_seconds() / 60 > config.SESSION_GAP_MIN
                or m.match_date.date() != prev.date()):
            out.append(Session())
        out[-1].matches.append(m)
        prev = m.match_date
    if now is not None and out:
        game_min = _game_length(out)[0]
        last = out[-1].end
        out[-1].ongoing = (now.date() == last.date()
                           and (now - last).total_seconds() / 60 <= config.SESSION_GAP_MIN + game_min)
    return out


@dataclass
class SessionRow:
    start: datetime
    end: datetime
    games: int
    win: int
    draw: int
    lose: int
    rate: float                    # win_pct(%) — 부르는 쪽이 정한 mixed
    delta: float | None = None     # 그날 점수 변화 — 그날 세션이 하나뿐이고 점수 점이 있을 때만
    ongoing: bool = False          # 아직 이어지는 중일 수 있다(판 수가 덜 셌다)


def session_rows(sessions: list[Session], mixed: bool, points: list[tuple[date, float]] | None = None) -> list[SessionRow]:
    """세션마다 한 줄(오래된 것부터). points = ELO 하루 점 (날짜, 점수) — 하루 점은 세션을 못 가르므로
    그날 세션이 **하나뿐일 때만** `habits.day_delta` 를 싣는다(둘 이상이면 어느 세션 몫인지 모른다)."""
    per_day: dict[date, int] = {}
    for s in sessions:
        per_day[s.day] = per_day.get(s.day, 0) + 1
    out = []
    for s in sessions:
        w, d, l = s.wdl
        delta = habits.day_delta(points, s.day) if points and per_day[s.day] == 1 else None
        out.append(SessionRow(s.start, s.end, s.games, w, d, l, win_pct(w, d, l, mixed), delta, s.ongoing))
    return out


@dataclass
class SizeBin:
    label: str
    sessions: int = 0
    win: int = 0
    draw: int = 0
    lose: int = 0


def size_bins(sessions: list[Session]) -> list[SizeBin]:
    """세션 판 수 구간(`SESSION_SIZE_EDGES`)별 — 그 구간 세션들에서 친 모든 판의 승무패. 이어지는 중인 세션은 뺀다(판 수가 덜 셌다)."""
    se = config.SESSION_SIZE_EDGES
    labels = [f"1~{se[0] - 1}판"] + [f"{lo}~{hi - 1}판" for lo, hi in zip(se, se[1:])] + [f"{se[-1]}판 넘게"]
    out = [SizeBin(lb) for lb in labels]
    for s in sessions:
        if s.ongoing:
            continue
        b = out[sum(s.games >= e for e in se)]
        w, d, l = s.wdl
        b.sessions += 1
        b.win, b.draw, b.lose = b.win + w, b.draw + d, b.lose + l
    return out


@dataclass
class SessionLuck:
    judged: int = 0          # 판정한 세션 수(승률 분모가 `D1_MIN_GAMES` 이상)
    outside: int = 0         # 그중 승률이 운 범위 띠 밖
    expected: float = 0.0    # 운만이면 띠 밖일 세션 수(세션마다 이항 정확히 더함)
    p: float = 0.0           # 범위 전체 승률(0~1) — 띠의 가운데


def session_luck(sessions: list[Session], mixed: bool) -> SessionLuck:
    """세션 승률이 운 범위(`habits.luck_band` — N16·달력과 같은 식) 밖인 세션 수 대 운만일 때의 기대. 띠 가운데는 범위 전체 승률."""
    out = SessionLuck()
    sessions = [s for s in sessions if not s.ongoing]   # 이어지는 중인 세션은 판 수가 덜 셌다
    tw = td = tl = 0
    for s in sessions:
        w, d, l = s.wdl
        tw, td, tl = tw + w, td + d, tl + l
    n_all = (tw + tl) if mixed else (tw + td + tl)
    if not n_all:
        return out
    out.p = tw / n_all
    for s in sessions:
        w, d, l = s.wdl
        n = (w + l) if mixed else (w + d + l)
        if n < config.D1_MIN_GAMES:
            continue
        lo, hi = habits.luck_band(out.p, n)
        rate = w / n
        out.judged += 1
        out.outside += rate > hi + 1e-9 or rate < lo - 1e-9
        out.expected += habits._binom_outside_prob(n, out.p, lo, hi)
    return out


# ── Y2 경기를 돌린 시간(추정) ───────────────────────────────────────────────
@dataclass
class PlayTime:
    game_min: float = float(config.Y2_GAME_MIN_FALLBACK)   # 한 판 길이(분)
    estimated: bool = True        # 참이면 간격이 모자라 기본값을 썼다
    gaps: int = 0                 # 중앙값을 낸 세션 안 간격 수
    days: dict = field(default_factory=dict)   # 날 → 분(24시간 상한)

    @property
    def total_min(self) -> float:
        return sum(self.days.values())

    @property
    def average_day_min(self) -> float:
        """경기가 있던 날의 하루 평균(분)."""
        return self.total_min / len(self.days) if self.days else 0.0

    @property
    def longest_day(self) -> tuple[date, float] | None:
        return max(self.days.items(), key=lambda kv: kv[1]) if self.days else None


def play_time(sessions: list[Session]) -> PlayTime:
    game_min, estimated, gaps = _game_length(sessions)
    out = PlayTime(game_min=game_min, estimated=estimated, gaps=gaps)
    for s in sessions:
        length = (s.end - s.start).total_seconds() / 60 + out.game_min
        out.days[s.day] = min(out.days.get(s.day, 0.0) + length, float(DAY_CAP_MIN))
    return out


def period_totals(pt: PlayTime, unit: str) -> list[tuple[date, float]]:
    """일·주·월 합(분) — 오래된 것부터. 주는 월요일, 월은 1일이 키. 경기가 없던 기간은 줄이 없다."""
    acc: dict[date, float] = {}
    for d, minutes in pt.days.items():
        key = d if unit == "일" else (d - timedelta(days=d.weekday()) if unit == "주" else d.replace(day=1))
        acc[key] = acc.get(key, 0.0) + minutes
    return sorted(acc.items())


# ── N1 연패 끊는 패턴 ───────────────────────────────────────────────────────
def match_context(details: list[dict], ouid: str) -> dict[str, tuple[int | None, str | None]]:
    """경기마다 (그 경기 때 내 등급, 내 포메이션) — {match_id: …}. 등급은 `stats.win_divisions` 와 같은 `matchInfo.division`
    (경기 당시 값 · 작을수록 높다) — WinDivision 은 match_id 가 없어 경기와 못 짝지어 같은 필드를 id 로 다시 읽는다.
    선발을 못 읽은 경기의 포메이션은 None."""
    out: dict[str, tuple[int | None, str | None]] = {}
    for d in details:
        me = next((p for p in d.get("matchInfo") or [] if p.get("ouid") == ouid), None)
        if me is None:
            continue
        div = me.get("division")
        form = formation_of(me.get("player") or [])
        out[d.get("matchId", "")] = (div if isinstance(div, int) else None, None if form == _NO_FORMATION else form)
    return out


DIVISION_LABELS = ("상대가 더 높음", "같은 등급", "상대가 더 낮음")
FORMATION_LABELS = ("같은 포메이션", "포메이션 바꿈")


@dataclass
class StreakBreak:
    min_loss: int = 0
    games: int = 0                              # 범위 전체 경기(승·무·패)
    base: tuple = (0, 0, 0)                     # 범위 전체 승·무·패
    after: tuple = (0, 0, 0)                    # 연패 뒤 다음 판 승·무·패
    mixed: bool = False
    alpha: float = 0.0                          # 표마다 유의 문턱
    tables: list = field(default_factory=list)  # HabitTable 셋 — 직전 간격 · 포메이션 · 상대 등급


def streak_break(matches: list[MatchSummary], ctx: dict, mixed: bool | None = None) -> StreakBreak:
    """`N1_MIN_LOSS` 연패 뒤 다음 판 — 맨 위 사실(연패 뒤 승률 대 범위 전체)과 조건 셋 표(직전 간격 · 포메이션 바꿈 · 상대 등급).
    ctx = `match_context`. 조건을 모르는 경기(포메이션·등급 없음)는 그 표에서만 빠진다."""
    dated = sorted((m for m in matches if m.match_date is not None), key=lambda m: m.match_date)
    flags = [m.draw_possible for m in dated]
    out = StreakBreak(min_loss=config.N1_MIN_LOSS, mixed=is_mixed(flags) if mixed is None else mixed,
                      alpha=config.N20_ALPHA / config.N1_TESTS)
    out.base = _wdl(dated)
    out.games = sum(out.base)
    gap_rows, form_rows, div_rows, targets = [], [], [], []
    run = 0
    prev: MatchSummary | None = None
    for m in dated:
        v = habits._result_value(m.result)
        if v and run >= config.N1_MIN_LOSS and prev is not None:
            targets.append(m)
            gap = (m.match_date - prev.match_date).total_seconds() / 60
            gap_rows.append((habits._bin_index(gap - 1e-9, config.N20_GAP_EDGES), m))
            pf, mf = ctx.get(prev.match_id, (None, None))[1], ctx.get(m.match_id, (None, None))[1]
            if pf is not None and mf is not None:
                form_rows.append((int(pf != mf), m))
            mine = ctx.get(m.match_id, (None, None))[0]
            if mine is not None and isinstance(m.opp_division, int):
                div_rows.append((0 if m.opp_division < mine else (1 if m.opp_division == mine else 2), m))
        run = run + 1 if v == "패" else 0
        prev = m
    out.after = _wdl(targets)
    for name, labels, rows in (("직전 경기와의 간격", habits.gap_labels(), gap_rows),
                               ("포메이션 바꿈", list(FORMATION_LABELS), form_rows),
                               ("상대 등급", list(DIVISION_LABELS), div_rows)):
        out.tables.append(habits._chi_table(name, labels, rows, is_mixed(m.draw_possible for _, m in rows), out.alpha))
    return out


# ── X1 지난 시즌 같은 시점 · F5 시즌 돌아보기 ───────────────────────────────
# 근거: ROADMAP 97 F3(시즌 길이 42~70일로 들쭉날쭉 · 진행 중 시즌은 끝 날을 모른다 → 진행률이 아니라 시작부터 경과 일수로 맞춘다 — U2)
@dataclass(frozen=True)
class SeasonSpan:
    label: str
    start: datetime            # `Season.start_at`(경계 시각 8시 — seasons.py 주의 2)
    end: datetime | None       # None = 진행 중(시즌표엔 진행 중 시즌이 없다 — 마지막 끝난 시즌의 경계가 시작)

    @property
    def ongoing(self) -> bool:
        return self.end is None

    @property
    def key(self) -> str:
        """`predict_final` 이 쓰는 시즌 시작 날짜(시즌표 start · iso) — 시각이 아니라 날짜."""
        return self.start.date().isoformat()


def season_spans(seasons, now: datetime) -> list[SeasonSpan]:
    """시즌표 → 시즌 구간(최신부터). 이미 시작한 시즌만 — 끝나지 않았으면 진행 중. 시즌표에 진행 중 시즌이 없으면
    마지막 끝난 시즌의 경계에서 시작하는 "지금 시즌" 을 하나 더한다. 시즌표가 비면 빈 목록(웹 데이터 꺼짐)."""
    out = [SeasonSpan(s.label, s.start_at, s.end_at if s.end_at <= now else None) for s in seasons if s.start_at <= now]
    if out and not any(sp.ongoing for sp in out):
        out.append(SeasonSpan("지금 시즌", max(s.end_at for s in seasons), None))
    out.sort(key=lambda sp: sp.start, reverse=True)
    return out


def stored_spans(spans: list[SeasonSpan], matches: list[MatchSummary]) -> list[SeasonSpan]:
    """저장된 경기가 하나라도 속한 시즌만(칩 목록 — 시즌표엔 2018년부터 89개가 있다). 순서는 그대로."""
    dates = sorted(m.match_date for m in matches if m.match_date is not None)
    return [sp for sp in spans
            if bisect_left(dates, sp.start) < (len(dates) if sp.end is None else bisect_left(dates, sp.end))]


def _in(ms: list[MatchSummary], lo: datetime, hi: datetime | None) -> list[MatchSummary]:
    return [m for m in ms if m.match_date is not None and lo <= m.match_date and (hi is None or m.match_date < hi)]


def _elo_marks(rows: list[dict] | None) -> list[tuple[datetime, float]]:
    """내 점수 기록 → (시각, 점수) 시각 순. 읽을 수 없는 줄은 뺀다."""
    out = []
    for r in rows or []:
        try:
            t = datetime.fromisoformat(r["taken_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if isinstance(r.get("elo"), (int, float)):
            out.append((t, float(r["elo"])))
    out.sort(key=lambda x: x[0])
    return out


def _ctx_div(ctx: dict, m: MatchSummary) -> int | None:
    return ctx.get(m.match_id, (None, None))[0]


@dataclass
class PaceSide:
    games: int = 0
    win: int = 0
    draw: int = 0
    lose: int = 0
    rate: float = 0.0
    best_div: int | None = None     # 그 구간에서 가장 높은 등급(id 가 가장 작은 것)
    elo: float | None = None        # 구간 안 마지막 점수 기록
    fc: int | None = None           # 승리 보상 합(보상이 나온 승리가 있을 때만)


def _side(ms: list[MatchSummary], wins: list, ctx: dict, marks: list, lo: datetime, hi: datetime | None, mixed: bool,
          exclude: frozenset = frozenset()) -> PaceSide:
    shown = drop_ids(ms, exclude)   # 승·무·패·판 수만 표시한 판을 뺀다 — 등급·점수·FC 는 넥슨 기록이라 그대로(109 J2)
    w, d, l = _wdl(shown)
    divs = [x for x in (_ctx_div(ctx, m) for m in ms) if x is not None]
    got = [v for t, v in marks if lo <= t and (hi is None or t < hi)]
    rw = win_rewards([x for x in wins if lo <= x.when and (hi is None or x.when < hi)])
    return PaceSide(len(shown), w, d, l, win_pct(w, d, l, mixed), min(divs) if divs else None,
                    got[-1] if got else None, rw.fc if rw.rewarded_wins else None)


def _cum_rates(ms: list[MatchSummary], start: datetime, days: int, mixed: bool) -> list[tuple[float | None, int]]:
    """날 1~days 끝까지 쌓은 (승률 | None(그때까지 판정할 경기 없음), 판 수)."""
    per = [[0, 0, 0] for _ in range(days)]
    for m in ms:
        k = int((m.match_date - start).total_seconds() // 86400)
        v = habits._result_value(m.result)
        if 0 <= k < days and v:
            per[k]["승무패".index(v)] += 1
    out, w, d, l = [], 0, 0, 0
    for a, b, c in per:
        w, d, l = w + a, d + b, l + c
        out.append((win_pct(w, d, l, mixed) if rated(w, d, l, mixed) else None, w + d + l))
    return out


@dataclass
class SeasonPace:
    span: SeasonSpan
    prev_span: SeasonSpan | None
    days: float                     # 경과 일수(진행 중이면 지금까지 · 끝난 시즌이면 전체 길이)
    mixed: bool
    cur: PaceSide
    prev: PaceSide | None = None
    prev_state: str = "ok"          # ok · none(지난 시즌이 시즌표에 없다) · empty(지난 시즌 경기가 없다) · late(저장이 시즌 일부만)
    prev_from: date | None = None   # late 일 때 지난 시즌 저장이 시작된 날
    prev_days: int | None = None    # 지난 시즌이 이 경과 일수보다 일찍 끝났으면 그 길이(일) — "비교 끝"
    curve: list = field(default_factory=list)   # [(날 k, 이 시즌 누적 승률 | None, 지난 시즌 누적 승률 | None)] — 지난 시즌 끝난 뒤는 None


def season_pace(matches: list[MatchSummary], wins: list, ctx: dict, elo_rows: list[dict] | None,
                spans: list[SeasonSpan], index: int, now: datetime, exclude: frozenset = frozenset()) -> SeasonPace:
    """(exclude = 109 J2 섞임 — 표시한 경기 번호. 승·무·패·판 수·승률 곡선에서만 빼고 등급·점수·FC·저장 범위 판정은 그대로.)
    spans[index] 의 시작부터 경과 d 일 대 바로 앞(이전) 시즌의 시작~d 일. 승률 식(mixed)은 두 구간을 합쳐 한 번 정한다.
    지난 시즌은 저장이 시작부터 있을 때만(첫 경기 ≤ 시작 + `N12_START_DAYS` — records ③ 과 같은 식) · d 가 지난 시즌 길이를 넘으면
    끝난 곳까지만 견준다(`prev_days`)."""
    span = spans[index]
    hi = span.end
    days = ((hi - span.start) if hi is not None else max(now - span.start, timedelta(0))).total_seconds() / 86400
    cur_ms = _in(matches, span.start, hi)
    prev_span = spans[index + 1] if index + 1 < len(spans) else None
    prev_all: list[MatchSummary] = []
    prev_ms: list[MatchSummary] = []
    cutoff = None
    if prev_span is not None:
        cutoff = prev_span.start + timedelta(days=days)
        if prev_span.end is not None and cutoff > prev_span.end:
            cutoff = prev_span.end
        prev_all = _in(matches, prev_span.start, prev_span.end)
        prev_ms = _in(prev_all, prev_span.start, cutoff)
    cur_f, prev_f = drop_ids(cur_ms, exclude), drop_ids(prev_ms, exclude)
    mixed = is_mixed(m.draw_possible for m in cur_f + prev_f)
    marks = _elo_marks(elo_rows)
    out = SeasonPace(span, prev_span, days, mixed, _side(cur_ms, wins, ctx, marks, span.start, hi, mixed, exclude))
    if prev_span is None:
        out.prev_state = "none"
        return out
    if not prev_all:
        out.prev_state = "empty"
        return out
    first = min(m.match_date for m in prev_all)
    if first > prev_span.start + timedelta(days=config.N12_START_DAYS):
        out.prev_state, out.prev_from = "late", first.date()
        return out
    out.prev = _side(prev_ms, wins, ctx, marks, prev_span.start, cutoff, mixed, exclude)
    if prev_span.end is not None and prev_span.start + timedelta(days=days) > prev_span.end:
        out.prev_days = round((prev_span.end - prev_span.start).total_seconds() / 86400)
    k_count = max(math.ceil(days), 1)
    cur_c = _cum_rates(cur_f, span.start, k_count, mixed)
    prev_c = _cum_rates(prev_f, prev_span.start, k_count, mixed)
    prev_len = (cutoff - prev_span.start).total_seconds() / 86400
    for k in range(k_count):
        out.curve.append((k + 1, cur_c[k][0], prev_c[k][0] if k < prev_len else None))
    return out


@dataclass
class EloPace:
    span: SeasonSpan
    prev_span: SeasonSpan | None
    days: int                           # 이번 시즌 경과 일 수(오늘 포함 · 1부터)
    curve: list = field(default_factory=list)   # [(날 k, 이번 점수 | None, 지난 시즌 같은 날 점수 | None)] k = 1..days
    state: str = "ok"                   # ok · none(지난 시즌이 시즌표에 없다) · empty(지난 시즌 점수 기록이 없다)
    prev_from: int | None = None        # 지난 시즌 기록이 있는 첫 날 k(1 이면 시작부터 있다)
    prev_from_date: date | None = None
    prev_final: float | None = None     # 지난 시즌 마지막 점수 기록
    prev_days: int | None = None        # 지난 시즌 길이(일)
    ranks: list = field(default_factory=list)   # [(날 k, 이번 순위 | None, 지난 시즌 같은 날 순위 | None)] — curve 와 같은 날 · 같은 기록
    prev_by_day: dict = field(default_factory=dict)   # 지난 시즌 전체 {날 k: (점수, 순위 | None)} — 진행률 칸은 이번 경과일 뒤 날도 본다


def _rank_marks(rows: list[dict] | None) -> list[tuple[datetime, int | None]]:
    """내 점수 기록 → (시각, 순위) 시각 순. `_elo_marks` 와 같은 줄만(점수가 있는 줄) · 순위가 없거나 0 이하면 None(1만 위 밖)."""
    out = []
    for r in rows or []:
        try:
            t = datetime.fromisoformat(r["taken_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if not isinstance(r.get("elo"), (int, float)):
            continue
        rank = r.get("rank")
        out.append((t, int(rank) if isinstance(rank, (int, float)) and rank > 0 else None))
    out.sort(key=lambda x: x[0])
    return out


def _daily_marks(marks: list, start: datetime, end: datetime | None) -> dict[int, float]:
    """구간 안 (시각, 점수) → {날 k: 그날 마지막 점수}. 날은 시작 시각부터 24시간씩(1부터)."""
    out: dict[int, float] = {}
    for t, v in marks:                  # 시각 순 — 늦은 값이 덮는다
        if t < start or (end is not None and t >= end):
            continue
        out[int((t - start).total_seconds() // 86400) + 1] = v
    return out


def elo_pace(elo_rows: list[dict] | None, spans: list[SeasonSpan], now: datetime) -> EloPace | None:
    """가장 최근 시작한 시즌(spans[0] — `season_spans` 순서) 의 날 k 점수 대 바로 앞 시즌 날 k 점수.
    승률(season_pace)과 달리 지난 시즌 저장이 늦게 시작해도 견준다 — 누적이 아니라 그날 값이라서. 시즌표가 비면 None."""
    if not spans:
        return None
    span = spans[0]
    hi = span.end if span.end is not None else now
    days = max(math.ceil((hi - span.start).total_seconds() / 86400), 1)
    marks = _elo_marks(elo_rows)
    rmarks = _rank_marks(elo_rows)
    cur = _daily_marks(marks, span.start, span.end)
    cur_r = _daily_marks(rmarks, span.start, span.end)
    prev_span = spans[1] if len(spans) > 1 else None
    out = EloPace(span, prev_span, days)
    prev: dict[int, float] = {}
    prev_r: dict[int, int | None] = {}
    if prev_span is None:
        out.state = "none"
    else:
        prev = _daily_marks(marks, prev_span.start, prev_span.end)
        prev_r = _daily_marks(rmarks, prev_span.start, prev_span.end)
        out.prev_by_day = {k: (v, prev_r.get(k)) for k, v in prev.items()}
        if prev_span.end is not None:
            out.prev_days = round((prev_span.end - prev_span.start).total_seconds() / 86400)
        if not prev:
            out.state = "empty"
        else:
            out.prev_from = min(prev)
            out.prev_from_date = (prev_span.start + timedelta(days=out.prev_from - 1)).date()
            out.prev_final = prev[max(prev)]
    out.curve = [(k, cur.get(k), prev.get(k)) for k in range(1, days + 1)]
    out.ranks = [(k, cur_r.get(k), prev_r.get(k)) for k in range(1, days + 1)]
    return out


@dataclass
class EloSpan:
    lo: int                                  # 고른 구간 첫 날 k
    hi: int                                  # 마지막 날 k
    cur: tuple[float, float] | None = None   # 이번 시즌 (구간 첫 기록, 마지막 기록) — 기록이 둘 이상일 때만
    prev: tuple[float, float] | None = None  # 지난 시즌 같은 구간 (첫, 마지막)
    gap: float | None = None                 # 같은 날끼리(둘 다 기록이 있는 날) 이번 − 지난 평균
    pairs: int = 0                           # 그 날 수
    cur_rank: tuple[int, int] | None = None  # 이번 시즌 구간 (첫, 마지막) 순위 — 1만 위 안 기록이 둘 이상일 때만
    prev_rank: tuple[int, int] | None = None


def _ends(vals: list):
    got = [v for v in vals if v is not None]
    return (got[0], got[-1]) if len(got) >= 2 else None


def elo_pace_span(curve: list, lo: int, hi: int, ranks: list | None = None) -> EloSpan:
    """`EloPace.curve` 의 날 lo~hi(양끝 포함) 를 두 시즌이 각각 얼마나 오르내렸나 · 같은 날끼리 평균 차이로.
    오르내림은 구간 안 첫 기록과 마지막 기록 — 시즌마다 기록이 있는 날이 달라 양끝 날이 다를 수 있다."""
    rows = [(k, a, b) for k, a, b in curve if lo <= k <= hi]
    out = EloSpan(lo, hi)
    cur = [a for _k, a, _b in rows if a is not None]
    prev = [b for _k, _a, b in rows if b is not None]
    if len(cur) >= 2:
        out.cur = (cur[0], cur[-1])
    if len(prev) >= 2:
        out.prev = (prev[0], prev[-1])
    both = [a - b for _k, a, b in rows if a is not None and b is not None]
    if both:
        out.gap, out.pairs = sum(both) / len(both), len(both)
    rr = [(k, a, b) for k, a, b in (ranks or []) if lo <= k <= hi]
    out.cur_rank = _ends([a for _k, a, _b in rr])
    out.prev_rank = _ends([b for _k, _a, b in rr])
    return out


def share_pct(k: int, length: int) -> int:
    """날 k 의 진행률을 화면에 적는 정수 %(0.5 올림 · 100 상한). 정수 식이라 부동소수 반올림이 끼지 않는다."""
    return min((200 * k + length) // (2 * length), 100)


def progress_day(k: int, season_days: int, prev_days: int) -> tuple[float, int]:
    """이번 시즌 날 k → (진행률 0~1, 같은 진행률의 지난 시즌 날). 3.16.3 P3 — 요약 표 "같은 진행률" 줄과 견주기 그래프가 같이 쓴다.
    지난 날은 k ÷ 이번 길이 × 지난 길이를 0.5 올림(파이썬 round 는 짝수 쪽이라 56 대 49 의 12일째가 10일째가 된다 · 검토 R3),
    1 이상 지난 길이 이하. 이번 길이를 넘은 날(공지보다 늦게 이어진 시즌)은 100% · 지난 시즌 마지막 날."""
    kk = min(k, season_days)
    kp = (2 * kk * prev_days + season_days) // (2 * season_days)
    return kk / season_days, max(kp, 1)          # kk ≤ 이번 길이라 kp ≤ 지난 길이는 식에서 나온다(위 상한을 따로 두지 않는다)


@dataclass
class ProgressPair:
    """견주기 진행률 짝 한 칸 — 이번 시즌 날 k 대 같은 진행률의 지난 시즌 날 k_prev. 기록이 없는 쪽은 None."""
    k: int
    share: float
    k_prev: int
    cur: float | None = None
    cur_rank: int | None = None
    prev: float | None = None
    prev_rank: int | None = None


def elo_progress_pairs(p: EloPace | None, season_days: int | None, through: int | None = None) -> list[ProgressPair]:
    """`EloPace.curve` 의 날마다(1..경과일) 진행률 짝. 이번·지난 시즌 길이 중 하나라도 모르면 [] — 화면은 일수 기준으로 돌아간다(P4).
    지난 값은 시즌 전체 `prev_by_day` 에서 — 지난 시즌이 짧으면 이번 경과일보다 뒤 날과도 짝지어진다.
    through 를 주면 경과일 뒤 그 날까지 이어 간다(3.16.4 — 이번 값은 None, 지난 시즌 선만 100% 까지 그리려고)."""
    if p is None or not season_days or season_days <= 0 or not p.prev_days:
        return []
    rk = {k: r for k, r, _rb in p.ranks}
    days = [(k, a) for k, a, _b in p.curve]
    last = days[-1][0] if days else 0
    days += [(k, None) for k in range(last + 1, (through or 0) + 1)]
    out = []
    for k, a in days:
        share, kp = progress_day(k, season_days, p.prev_days)
        b, rb = p.prev_by_day.get(kp, (None, None))
        out.append(ProgressPair(k, share, kp, a, rk.get(k), b, rb))
    return out


@dataclass
class Milestone:
    """점수별 도달 한 줄 — score 점에 처음 닿은 날 k. before 면 기록이 그날부터라 그 전에 이미 닿았을 수 있다(실제 날을 모른다)."""
    score: int
    cur: int | None = None                   # None — 이번 시즌은 아직
    cur_before: bool = False
    prev: int | None = None                  # None — 지난 시즌은 끝까지 못 닿음(또는 기록 없음)
    prev_before: bool = False
    cur_pct: int | None = None               # 진행률(화면 정수 %) — 두 시즌 길이를 알 때만(3.16.3)
    prev_pct: int | None = None

    @property
    def gap(self) -> int | None:
        """이번 − 지난(일) — 양수면 이번 시즌이 늦다. 한쪽이라도 모르거나 기록 전이면 None."""
        if self.cur is None or self.prev is None or self.cur_before or self.prev_before:
            return None
        return self.cur - self.prev

    @property
    def gap_pp(self) -> int | None:
        """이번 − 지난(%p) — 화면에 적은 두 정수 % 의 차이(검토 R10). 일수 차이와 같은 조건에서만."""
        if self.gap is None or self.cur_pct is None or self.prev_pct is None:
            return None
        return self.cur_pct - self.prev_pct


def _first_reach(days: dict[int, float], score: float) -> tuple[int | None, bool]:
    """{날 k: 점수} 에서 score 이상인 첫 날 · 그 날이 기록 첫 날이고 1일째가 아니면 before(그 전에 닿았을 수 있다)."""
    if not days:
        return None, False
    first = min(days)
    k = next((kk for kk in sorted(days) if days[kk] >= score), None)
    return k, (k is not None and k == first and first > 1)


def elo_milestones(p: EloPace | None, step: int = config.ELO_MILESTONE_STEP,
                   season_days: int | None = None) -> list[Milestone]:
    """[점수별 도달] — step 점마다 두 시즌이 처음 닿은 날(높은 점수부터). 점수는 두 시즌 기록 안 step 배수만.
    지난 시즌은 시즌 전체(`prev_by_day`) · 이번 시즌은 오늘까지. 머문 날 수가 아니라 처음 닿은 날 — 하루에도 수십 점
    오르내려 구간을 들락날락한다(11-30 사용자 "점수 달성").
    season_days(이번 시즌 길이)와 지난 시즌 길이를 둘 다 알면 날마다 진행률 %(`share_pct`)도 채운다(3.16.3 P6)."""
    if p is None:
        return []
    pct = bool(season_days and season_days > 0 and p.prev_days)
    cur = {k: a for k, a, _b in p.curve if a is not None}
    prev = {k: v for k, (v, _r) in p.prev_by_day.items()}
    vals = list(cur.values()) + list(prev.values())
    if not vals:
        return []
    lo, hi = math.ceil(min(vals) / step) * step, math.floor(max(vals) / step) * step
    out = []
    for s in range(hi, lo - 1, -step):
        ck, cb = _first_reach(cur, s)
        pk, pb = _first_reach(prev, s)
        m = Milestone(s, ck, cb, pk, pb)
        if pct:
            m.cur_pct = share_pct(ck, season_days) if ck is not None else None
            m.prev_pct = share_pct(pk, p.prev_days) if pk is not None else None
        out.append(m)
    return out


@dataclass
class PaceRow:
    """비교 요약 표 한 줄 — 이번 시즌 k 일째 대 지난 시즌 k_prev 일째. 기록이 없는 쪽은 None."""
    kind: str                                # same_day · progress
    k: int
    k_prev: int
    elo: float
    rank: int | None = None
    prev_elo: float | None = None
    prev_rank: int | None = None
    share: float | None = None               # progress — 이번 시즌 진행률(0~1)
    estimated: bool = False                  # progress — 이번 시즌 길이가 추정


@dataclass
class PaceSummary:
    same_day: PaceRow | None = None          # 마지막 기록 날 대 지난 시즌 같은 일수
    progress: PaceRow | None = None          # 같은 진행률 — 못 내면 None(까닭은 progress_why)
    progress_why: str = ""                   # no_length(이번 시즌 길이 모름) · no_prev(지난 시즌 길이 모름)
    span: EloSpan | None = None              # 고른 구간 — elo_pace_span 그대로


def elo_pace_summary(p: EloPace | None, span: EloSpan | None, season_days: int | None,
                     estimated: bool = False) -> PaceSummary:
    """[지난 시즌과 견주기] 비교 요약 — 같은 일수 · 같은 진행률 · 고른 구간.
    진행률 = 이번 시즌 마지막 기록 날 k ÷ 이번 시즌 길이(공지 · 없으면 추정 — `estimated`). 지난 시즌 길이에 곱해 반올림한 날과
    견준다. 두 시즌 길이가 다르면 같은 일수로는 막판끼리 못 견준다(11-30: 56일 대 49일 · 사용자 제안).
    그날 기록이 없으면 그 칸만 비운다(가까운 날로 메우지 않는다 — 같은 일수 칸과 같은 규칙)."""
    out = PaceSummary(span=span)
    if p is None:
        return out
    got = [(k, a) for k, a, _b in p.curve if a is not None]
    if not got:
        return out
    k, a = got[-1]
    rank = dict((kk, r) for kk, r, _rb in p.ranks).get(k)
    b, rb = p.prev_by_day.get(k, (None, None))
    out.same_day = PaceRow("same_day", k, k, a, rank, b, rb)
    if not season_days or season_days <= 0:
        out.progress_why = "no_length"
        return out
    if p.prev_days is None:
        out.progress_why = "no_prev"
        return out
    share, kp = progress_day(k, season_days, p.prev_days)
    b, rb = p.prev_by_day.get(kp, (None, None))
    out.progress = PaceRow("progress", k, kp, a, rank, b, rb, share, estimated)
    return out


@dataclass
class SeasonReview:
    span: SeasonSpan
    games: int = 0
    win: int = 0
    draw: int = 0
    lose: int = 0
    mixed: bool = False
    rate: float = 0.0
    best_div: int | None = None
    final_div: int | None = None            # 그 시즌 마지막 경기 때 내 등급
    peak_elo: float | None = None
    longest_win: int = 0
    formation: tuple[str, int] | None = None   # 가장 많이 쓴 포메이션 (이름, 판 수)
    scorer: tuple[int, int, int] | None = None  # 득점 1위 (spId, 골, 뛴 경기)
    final_rank: int | None = None
    achievements: int = 0
    play_min: float = 0.0
    rival: records.Rival | None = None
    from_day: date | None = None            # 저장이 시즌 시작 `N12_START_DAYS` 넘게 늦게 시작했으면 그 첫 경기 날짜


def top_scorer(details: list[dict], ouid: str, match_ids: set) -> tuple[int, int, int] | None:
    """match_ids 안 경기에서 내 선수 중 골 1위 (spId, 골, 뛴 경기) — 같으면 덜 뛴 쪽 · 골이 0 이면 None."""
    acc: dict[int, list[int]] = {}
    for d in details:
        if d.get("matchId") not in match_ids:
            continue
        me, _opp = _me_opp(d, ouid)
        if me is None:
            continue
        for p in me.get("player") or []:
            sp = p.get("spId")
            if not isinstance(sp, int) or not _played(p):
                continue
            a = acc.setdefault(sp, [0, 0])
            a[0] += int(_num(p.get("status") or {}, "goal"))
            a[1] += 1
    best = max(((g, -n, sp) for sp, (g, n) in acc.items()), default=None)
    return (best[2], best[0], -best[1]) if best and best[0] > 0 else None


def season_review(matches: list[MatchSummary], details: list[dict], ouid: str, ctx: dict, elo_rows: list[dict] | None,
                  span: SeasonSpan, finals: dict | None = None, ach_times: list[datetime] | None = None,
                  exclude: frozenset = frozenset()) -> SeasonReview:
    """(exclude = 109 J2 섞임 — 표시한 경기 번호. 판 수·승·무·패·연승·득점 1위·시간·라이벌에서만 빼고 등급·포메이션·점수·업적 수는 그대로.)
    고른 시즌 한 장. matches·details 는 저장 전체(시즌 필터와 무관) · 시즌 경계는 `Season.start_at`/`end_at`.
    finals = {시즌 시작 날짜 iso: 최종 순위}(`predict_final` 의 found 만) · ach_times = 업적 시각(records)."""
    ms = _in(matches, span.start, span.end)
    out = SeasonReview(span)
    shown = drop_ids(ms, exclude)
    out.games = len(shown)
    if not ms:
        return out
    out.win, out.draw, out.lose = _wdl(shown)
    out.mixed = is_mixed(m.draw_possible for m in shown)
    out.rate = win_pct(out.win, out.draw, out.lose, out.mixed)
    order = sorted(ms, key=lambda m: m.match_date)
    known = [d for d in (_ctx_div(ctx, m) for m in order) if d is not None]
    out.best_div = min(known) if known else None
    out.final_div = known[-1] if known else None
    marks = [v for t, v in _elo_marks(elo_rows) if span.start <= t and (span.end is None or t < span.end)]
    out.peak_elo = max(marks) if marks else None
    out.longest_win = longest_streaks(shown)[0]
    forms = Counter(f for f in (ctx.get(m.match_id, (None, None))[1] for m in ms) if f is not None)
    out.formation = forms.most_common(1)[0] if forms else None
    out.scorer = top_scorer(details, ouid, {m.match_id for m in shown})
    out.final_rank = (finals or {}).get(span.key)
    out.achievements = sum(span.start <= t and (span.end is None or t < span.end) for t in ach_times or [])
    out.play_min = play_time(split_sessions(shown)).total_min
    out.rival = records.rival(list(reversed(sorted(shown, key=lambda m: m.match_date))))
    if order[0].match_date > span.start + timedelta(days=config.N12_START_DAYS):
        out.from_day = order[0].match_date.date()
    return out


# ── 143 주별 카드 ─────────────────────────────────────────────────────────────
# 근거: ROADMAP "## 143·144단계" 1 · [중] 1. 시즌 시작(8시 경계)부터 WEEK_DAYS 씩 자른다 — 달로는 칸이 두세 개뿐이다.
# 승률은 시즌 묶음에서 mixed 를 한 번 정해 주마다 win_pct 로 낸 값(SessionRow 꼴 — RATE_CLASSES 밖).
def week_band(rate: float) -> int:
    """승률 → 5단계(0 = 가장 낮음 … 4 = 가장 높음). 경계값은 위 단계로(60% 는 4)."""
    return bisect_right(config.WEEK_BAND_EDGES, rate)


@dataclass
class WeekCard:
    index: int                 # 0 = 시즌 첫 주
    start: datetime
    end: datetime              # 이 칸의 끝(다음 주 시작 · 시즌 끝 · 지금 중 이른 것)
    win: int = 0
    draw: int = 0
    lose: int = 0
    gf: int = 0
    ga: int = 0
    rate: float = 0.0
    weak: bool = True          # 승률 표본(rated)이 WEEK_MIN_GAMES 밑 — 흐리고 가장 좋았던·힘들었던 주에서 뺀다
    band: int | None = None    # 승률 5단계 · 판정할 판이 없으면 None
    full: bool = True          # 7일을 다 채운 칸인가(마지막 · 진행 중인 주는 짧다)

    @property
    def games(self) -> int:
        return self.win + self.draw + self.lose


@dataclass
class WeekReview:
    weeks: list[WeekCard] = field(default_factory=list)
    mixed: bool = False
    best: int | None = None    # 승률이 가장 높은 주 번호(표본 모자란 주는 뺀다 · 같으면 앞 주)
    worst: int | None = None   # 가장 낮은 주 — 판정할 주가 하나뿐이면 None(best 와 같은 칸이라)


def week_cards(matches: list[MatchSummary], span: SeasonSpan, now: datetime) -> WeekReview:
    """고른 시즌을 주로 나눈 칸들. matches 는 저장 전체(시즌 필터와 무관) · 진행 중 시즌의 끝은 now.
    저장이 늦게 시작한 시즌은 앞 주가 빈 칸으로 남는다(지우지 않는다 — 시즌 속 몇째 주인지가 칸 번호라서)."""
    end = span.end if span.end is not None else now
    out = WeekReview()
    if end <= span.start:
        return out
    ms = _in(matches, span.start, end)
    out.mixed = is_mixed(m.draw_possible for m in ms)
    step = timedelta(days=config.WEEK_DAYS)
    n = math.ceil((end - span.start) / step)
    for k in range(n):
        lo = span.start + k * step
        hi = min(lo + step, end)
        week = [m for m in ms if lo <= m.match_date < hi]
        c = WeekCard(k, lo, hi, full=hi - lo == step)
        c.win, c.draw, c.lose = _wdl(week)
        c.gf = sum(m.my_goals for m in week)
        c.ga = sum(m.opp_goals for m in week)
        n_rated = rated(c.win, c.draw, c.lose, out.mixed)
        if n_rated:
            c.rate = win_pct(c.win, c.draw, c.lose, out.mixed)
            c.band = week_band(c.rate)
        c.weak = is_weak(n_rated, config.WEEK_MIN_GAMES)
        out.weeks.append(c)
    judged = [c for c in out.weeks if not c.weak]
    if judged:
        out.best = max(judged, key=lambda c: (c.rate, -c.index)).index
        worst = min(judged, key=lambda c: (c.rate, c.index)).index
        out.worst = worst if worst != out.best else None
    return out


# ── Y1 연패 때 흐름 표시 ────────────────────────────────────────────────────
@dataclass
class StreakNote:
    run: int                       # 지금 연패 수
    min_loss: int                  # "이 연패 이상 뒤" 의 기준(`Y1_MIN_LOSS`)
    after: tuple = (0, 0, 0)       # 이 계정이 min_loss 연패 이상 뒤 치른 다음 판 승·무·패(저장 전체)
    base: tuple = (0, 0, 0)        # 저장 전체 승·무·패
    mixed: bool = False
    weak: bool = True              # 다음 판 표본이 모자라다(`is_weak(rated, MIN_COND)`) — 화면이 흐리게
    significant: bool = False      # [연패] 표 셋 중 하나라도 유의하다 — 화면이 이때만 흐리지 않게(E1: 경고색은 없다)


def streak_note(matches: list[MatchSummary], ctx: dict, now: datetime) -> StreakNote | None:
    """검색한 계정이 지금 `Y1_MIN_LOSS` 연패 이상이고 마지막 경기가 `Y1_RECENT_H` 시간 안이면 사실 한 줄의 재료, 아니면 None.
    범위는 저장 전체(시즌 필터와 무관) — 평소·연패 뒤 승률이 범위 따라 달라지면 한 줄이 계정 사실이 아니게 된다.
    연패는 `streak_break` 와 같이 센다(무승부·오류는 연패를 끊는다). ctx 는 dict 이거나 그것을 돌려주는 함수 — 조건을 통과했을 때만
    부른다(대시보드는 연패가 아닐 때가 대부분이라 전 경기 `match_context` 를 매번 짓지 않게)."""
    dated = sorted((m for m in matches if m.match_date is not None), key=lambda m: m.match_date)
    run = 0
    for m in reversed(dated):
        if habits._result_value(m.result) != "패":
            break
        run += 1
    if run < config.Y1_MIN_LOSS or (now - dated[-1].match_date).total_seconds() > config.Y1_RECENT_H * 3600:
        return None
    after, streak, prev = [], 0, None
    for m in dated:
        v = habits._result_value(m.result)
        if v and streak >= config.Y1_MIN_LOSS and prev is not None:
            after.append(m)
        streak = streak + 1 if v == "패" else 0
        prev = m
    mixed = is_mixed(m.draw_possible for m in dated)
    out = StreakNote(run, config.Y1_MIN_LOSS, _wdl(after), _wdl(dated), mixed)
    out.weak = is_weak(rated(*out.after, mixed), MIN_COND)
    out.significant = any(t.significant for t in streak_break(dated, ctx() if callable(ctx) else ctx, mixed).tables)
    return out


def today_wdl(details: list[dict], ouid: str, *, exclude: frozenset = frozenset(),
              now: datetime | None = None) -> tuple[int, int, int]:
    """내 계정의 오늘(KST) 승·무·패 — 트레이 한 줄(109 J10). now 는 UTC aware(없으면 지금).
    경기별 승패는 `models.wdl` 그대로라 몰수도 승패로 센다(화면과 같은 기준). 오늘이 아닌 경기·내 경기가 아닌 것은 건너뛴다.
    exclude = 표시한 경기 번호 — 창이 없는 트레이에는 `core_api` 전역이 비어 있으니 호출자가 직접 넘긴다."""
    today = matchtime.today(now)
    ms = []
    for d in details:
        m = parse_match(d, ouid)
        if m is not None and m.match_date is not None and m.match_date.date() == today:
            ms.append(m)
    return wdl(drop_ids(ms, exclude))
