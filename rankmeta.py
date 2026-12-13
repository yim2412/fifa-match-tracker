"""랭커 메타 ② 스냅숏 읽기(2.4.1 · ROADMAP 31단계) — rank.db 원본(14일)·영구 집계를 **읽기만** 한다.

새 요청 0 · 쓰기 0. 화면은 core_api 를 거쳐 부른다. 규칙의 근거는 ROADMAP "2.4.1" 절(실측 장부 R1~R17).

| 규칙 | 왜 |
|---|---|
| 스냅숏은 지금 시즌만 · 시각은 `rankcollect.data_time` | 2.3.1 규칙 — 넥슨 기준 시각 |
| 이웃 쌍(`latest_pair`) = 원본이 남은 마지막 둘 · 데이터 시각 차 ≤ `RANK_CONT_MAX_H` | 하루 차이 |
| 하루 걸음(N10)은 `predict._gap_ok`(수집 시각 `taken_at`) | 예측과 같은 판정 — 예측은 "모으는 중"인데 N10 만 숫자를 내지 않게 |
| 승·무·패 차가 음수인 사람은 뺀다 | 시즌 경계·넥슨 보정(R17) |
| 하루 승률·승률→점수는 **앞 스냅숏 순위**로 구간 | 뒤 순위면 이긴 사람이 위로 올라와 부풀린다 |
| 두 스냅숏에 다 있는 사람만 | 1만 위 밖으로 빠진 사람은 안 보인다(R1·R5) — 안내 줄에 |
| 랭커 승률은 승÷(승+패) | 무승부 5.7%(R5) |
| 구단가치는 판정에 안 쓴다 | 매일 모두 바뀐다(R3) |

결과는 (DB 파일, 원본 스냅숏 목록, 인자) 키로 프로세스 안에 캐시한다(predict.day_steps 꼴 · 잠금 하나).


규칙·함정 (CLAUDE.md 파일 표에서 옮김 — 2026-10-07):
랭커 메타 ② 스냅숏 읽기(2.4.1 · 31단계) — rank.db 를 **읽기만**(요청 0 · 쓰기 0). 파일 머리말 표가 규칙: 지금 시즌 · `data_time` ·
이웃 쌍 `latest_pair`(원본 남은 마지막 둘 · ≤ `RANK_CONT_MAX_H`) · **N10 하루 걸음만 `predict._gap_ok`(수집 시각)** · 음수 차 뺌 ·
하루 승률·승률→점수는 **앞 스냅숏 순위**로 구간 · 랭커 승률 승÷(승+패). 함수: `day_winrate`(B2) · `value_score`(134 가성비 — 구단가치 칸(`B4_EDGES`) 평균 점수 대비 잔차의 팀컬러 평균 ·
`B3_MIN_USERS` 미만이면 없음 · ± 95% 폭이 0을 품으면 흐림 · 구간 챔스 비율 `champ_all`) · `team_color_board`(67 R1 — B3·B2 를 팀컬러 하나로 묶기만) · `value_bins`(B4) · `tier_means`(B6) · `formation_group`/`group_meta`(N6 — B1 은 화면이 묶는다) ·
`winrate_to_elo`/`winrate_peers`/`my_day_rate`(N10) · `expected_gap`(135 — 하루 승률 표의 기대 대비 열 · 최근 14일 짝을 합침) · `weekly`(N13) ·
`rank_moves`/`judge`(N8·N9 — 판정 순서는 `judge` 한 곳) · `find_sn` · `ranked_nicknames`(N7 — DISTINCT 대신 파이썬 집합).
결과는 (DB 파일, 지금 시즌 스냅숏, 원본 목록, 인자) 키로 캐시(`clear_cache` — 테스트).
1만 행 × 14스냅숏 첫 계산이 전부 CPU 0.3초 안이라 작업 스레드 없이 화면 스레드에서 읽는다(`test_rankmeta` 예산). 챔스 판정은 `rankcollect.is_champ` 한 곳.
화면은 `core_api` 로만 — rank.db 가 바뀌는 길 넷(회차 끝 · 팀컬러 목록 저장 · 정리 끝 `maintained` ·
끄기/지우기 `sync_ranker_pick_data`)은 `app_main.RANK_VIEW_KEYS` 를 같이 무효화
"""
from __future__ import annotations

import bisect
import dataclasses
import math
import sqlite3
import statistics
import threading
from collections import namedtuple
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import config
import models
import predict
import rankcollect
import teamcolor
from rankcollect import is_champ  # noqa: F401 — core_api 가 여기서도 가져갈 수 있게(정본은 rankcollect)

BLANK_COLOR = "안 씀"
BLANK_FORMATION = "모름"
BLANK_GROUP = "기타·모름"
FORMATION_HOWS = (("그대로", "raw"), ("수비 줄 수", "back"), ("앞줄 수", "front"), ("비주류 묶음", "minor"))
MINOR_LABEL = "비주류"

Row = namedtuple("Row", "sn rank nick value elo win draw lose color formation grade")
_COLS = "profile_sn, rank, nickname, team_value, elo, win, draw, lose, team_color, formation, grade"


# ── 공통 ──────────────────────────────────────────────────────────────────

def formation_group(text: str | None, how: str = "raw", minor: frozenset = frozenset()) -> str:
    """포메이션 묶기(N6) — "" = 모름(그대로) · 기타·모름(묶기). 수비 줄 수 = 첫 숫자, 앞줄 수 = 끝 숫자(R10).
    비주류 묶음(57 K8) = minor(minor_formations — 1만 명 전체 기준) 에 든 것만 "비주류" 한 줄로, 나머지는 그대로."""
    t = (text or "").strip()
    if t in ("", "-"):
        return ""
    if how == "raw":
        return t
    if how == "minor":
        return MINOR_LABEL if t in minor else t
    parts = t.split("-")
    if not all(p.isdigit() for p in parts) or len(parts) < 2 or not 3 <= int(parts[0]) <= 5:
        return ""
    return f"{parts[0]}백" if how == "back" else f"앞줄 {parts[-1]}명"


def blank_label(kind: str, how: str = "raw") -> str:
    if kind == "team_color":
        return BLANK_COLOR
    return BLANK_FORMATION if how in ("raw", "minor") else BLANK_GROUP


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """윌슨 95% 구간(비율 0~1) — 판마다 독립이라고 보는 근사."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, mid - half), min(1.0, mid + half)


def _rate(w: int, lose: int) -> float | None:
    return w / (w + lose) if w + lose else None


def _median(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def _season_raw(conn: sqlite3.Connection) -> list[dict]:
    """지금 시즌 스냅숏 중 원본이 남은 것 — 데이터 시각 순."""
    out = []
    for s in rankcollect._season_snaps(conn):
        if conn.execute("SELECT 1 FROM snapshot_rows WHERE snapshot_id = ? LIMIT 1", (s["id"],)).fetchone():
            out.append(s)
    return out


def _rows(conn: sqlite3.Connection, sid: int) -> dict[int, Row]:
    return {r[0]: Row(*r) for r in conn.execute(f"SELECT {_COLS} FROM snapshot_rows WHERE snapshot_id = ?", (sid,))}


def _hours(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600


def _delta(a: Row, b: Row) -> tuple[int, int, int] | None:
    """쌍 사이 승·무·패 — 음수면 None(시즌 경계·넥슨 보정 R17)."""
    d = ((b.win or 0) - (a.win or 0), (b.draw or 0) - (a.draw or 0), (b.lose or 0) - (a.lose or 0))
    return None if min(d) < 0 else d


# ── 캐시 ──────────────────────────────────────────────────────────────────

_cache: dict = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _db_key(conn: sqlite3.Connection) -> tuple:
    try:
        path = conn.execute("PRAGMA database_list").fetchone()[2]
    except (sqlite3.Error, TypeError, IndexError):
        path = ""
    snaps = rankcollect._season_snaps(conn)
    raw = tuple(s["id"] for s in _season_raw(conn))
    return path, tuple((s["id"], s["taken_at"], s["dt"]) for s in snaps), raw


def _cached(name: str, conn: sqlite3.Connection, args: tuple, make):
    key = _db_key(conn)
    with _cache_lock:
        hit = _cache.get((name, args))
        if hit is not None and hit[0] == key:
            return hit[1]
    val = make()
    with _cache_lock:
        _cache[(name, args)] = (key, val)
    return val


# ── 이웃 쌍 ───────────────────────────────────────────────────────────────

@dataclass
class Pair:
    a: dict
    b: dict
    hours: float                       # 데이터 시각 차
    ok: bool                           # hours ≤ RANK_CONT_MAX_H


def latest_pair(conn: sqlite3.Connection) -> Pair | None:
    """지금 시즌 원본이 남은 마지막 두 스냅숏 — 둘이 안 되면 None. 간격이 넘치면 ok=False(안내 줄에 시간)."""
    raw = _season_raw(conn)
    if len(raw) < 2:
        return None
    a, b = raw[-2], raw[-1]
    h = _hours(a["dt"], b["dt"])
    return Pair(a, b, h, 0 < h <= config.RANK_CONT_MAX_H)


def pair_text(p: Pair | None) -> str:
    if p is None:
        return "하루 차이를 못 냅니다. 원본 스냅숏이 둘 이상 쌓여야 합니다(하루 한 번 수집)"
    if not p.ok:
        return f"하루 차이를 못 냅니다. 마지막 두 수집이 {p.hours:.0f}시간 떨어져 있습니다"
    return ""


# ── B2 하루 승률 ──────────────────────────────────────────────────────────

@dataclass
class DayRow:
    key: str
    users: int
    win: int
    draw: int
    lose: int
    rate: float | None                 # 승÷(승+패) %
    lo: float | None                   # 95% 윌슨 %
    hi: float | None
    diff_pp: float | None              # 구간 전체 대비
    thin: bool                         # 인원 META_MIN_USERS 미만
    no_diff: bool                      # 구간이 전체 값을 품음

    @property
    def games(self) -> int:
        return self.win + self.draw + self.lose


@dataclass
class DayWinrate:
    pair: Pair | None = None
    users: int = 0                     # 구간 안 · 두 스냅숏 다 있음
    win: int = 0
    draw: int = 0
    lose: int = 0
    all_rate: float | None = None      # 1만 위 안에 남은 사람 전체(구간 무관) %
    negative: int = 0                  # 승무패 차가 음수라 뺀 사람
    changed: dict = field(default_factory=dict)   # kind → 그 사이 바꿔 뺀 사람
    tables: dict = field(default_factory=dict)    # kind → [DayRow] 판 수 내림차순

    @property
    def rate(self) -> float | None:
        r = _rate(self.win, self.lose)
        return None if r is None else r * 100

    @property
    def ready(self) -> bool:
        return self.pair is not None and self.pair.ok


def day_winrate(conn: sqlite3.Connection, top: int = 10000, how: str = "raw") -> DayWinrate:
    return _cached("day_winrate", conn, (top, how), lambda: _day_winrate(conn, top, how))


def _day_winrate(conn, top, how) -> DayWinrate:
    out = DayWinrate(pair=latest_pair(conn))
    if not out.ready:
        return out
    ra, rb = _rows(conn, out.pair.a["id"]), _rows(conn, out.pair.b["id"])
    minor = minor_formations(conn) if how == "minor" else frozenset()
    aw = al = 0
    groups: dict[str, dict] = {"team_color": {}, "formation": {}}
    out.changed = {"team_color": 0, "formation": 0}
    for sn, a in ra.items():
        b = rb.get(sn)
        if b is None:
            continue
        d = _delta(a, b)
        if d is None:
            if a.rank <= top:
                out.negative += 1
            continue
        aw, al = aw + d[0], al + d[2]
        if a.rank > top:
            continue
        out.users += 1
        out.win, out.draw, out.lose = out.win + d[0], out.draw + d[1], out.lose + d[2]
        for kind, ka, kb in (("team_color", a.color or "", b.color or ""),
                             ("formation", formation_group(a.formation, how, minor), formation_group(b.formation, how, minor))):
            if ka != kb:
                out.changed[kind] += 1
                continue
            g = groups[kind].setdefault(ka, [0, 0, 0, 0])
            g[0] += 1
            g[1] += d[0]
            g[2] += d[1]
            g[3] += d[2]
    r = _rate(aw, al)
    out.all_rate = None if r is None else r * 100
    base = out.rate
    for kind, gs in groups.items():
        rows = []
        for key, (n, w, dr, lo_) in gs.items():
            rate = _rate(w, lo_)
            lo, hi = wilson(w, w + lo_) if w + lo_ else (None, None)
            rows.append(DayRow(key, n, w, dr, lo_, None if rate is None else rate * 100,
                               None if lo is None else lo * 100, None if hi is None else hi * 100,
                               None if rate is None or base is None else rate * 100 - base,
                               n < config.META_MIN_USERS,
                               rate is None or base is None or lo * 100 <= base <= hi * 100))
        rows.sort(key=lambda x: (-x.games, x.key))
        out.tables[kind] = rows
    return out


# ── B3 가성비 · B6 구간 평균 — 마지막 원본 스냅숏 ────────────────────────────

def usage_counts(conn: sqlite3.Connection) -> dict[str, dict[str, int]]:
    """마지막 원본 스냅숏 1만 명 전체의 팀컬러·포메이션별 인원(57 K8 비주류 기준 — 순위 구간을 좁혀도 이 값). 원본이 없으면 빈 dict."""
    return _cached("usage_counts", conn, (), lambda: _usage_counts(conn))


def _usage_counts(conn) -> dict[str, dict[str, int]]:
    _snap, rows = _last_raw(conn)
    if not rows:
        return {}
    out: dict[str, dict[str, int]] = {"team_color": {}, "formation": {}}
    for r in rows.values():
        for kind, key in (("team_color", (r.color or "").strip()), ("formation", (r.formation or "").strip())):
            if key and key != "-":
                out[kind][key] = out[kind].get(key, 0) + 1
    return out


def minor_formations(conn: sqlite3.Connection) -> frozenset:
    """비주류 포메이션 — 1만 명 중 MINOR_USERS 미만(산출 기준의 팀컬러 정의를 포메이션에 넓힌 것)."""
    return frozenset(k for k, n in usage_counts(conn).get("formation", {}).items() if n < config.MINOR_USERS)


def is_minor_color(counts: dict[str, int], name: str) -> bool:
    """팀컬러 이름이 비주류인가 — 1만 명 중 MINOR_USERS 미만(아무도 안 쓰면 0명이라 비주류). counts = usage_counts()["team_color"]."""
    return counts.get(name, 0) < config.MINOR_USERS


def _last_raw(conn, snap_id: int | None = None) -> tuple[dict | None, dict[int, Row]]:
    """마지막 원본 스냅숏 — snap_id 를 주면 지금 시즌 원본 중 그 스냅숏(67 R2 지난주 대비 · 없으면 빈 값)."""
    raw = _season_raw(conn)
    if snap_id is not None:
        raw = [s for s in raw if s["id"] == snap_id]
    if not raw:
        return None, {}
    return raw[-1], _rows(conn, raw[-1]["id"])


@dataclass
class ValueRow:
    key: str
    users: int                         # 구간 안 전체 인원(점수·구단가치가 빈 사람도 센다)
    elo: float | None                  # 평균 ELO
    rate: float | None                 # 시즌 승÷(승+패) %(사람 합)
    value: float | None                # 구단가치 중앙값(원)
    champ: float | None                # 챔스 이상 비율 %
    score: float | None = None         # 가성비(134) — 같은 구단가치 칸 평균 대비 점수 차의 평균 · n < B3_MIN_USERS 면 None
    score_ci: float | None = None      # ± 95% 폭(1.96 × 표본표준편차 ÷ √n)
    score_sig: bool = False            # |score| > score_ci — 거짓이면 화면이 가성비 칸을 흐린다


@dataclass
class ValueScore:
    at: str | None = None
    rows: list = field(default_factory=list)  # 가성비 내림차순(값 없는 줄은 뒤 · 인원 순)
    scored: bool = False                       # 가성비를 낸 팀컬러가 하나 이상
    eligible: int = 0                          # 가성비를 낸 팀컬러 수
    champ_all: float | None = None             # 구간 안 전체의 챔스 이상 %(점수·구단가치가 빈 사람도 센다)
    champ_dim: bool = False                    # champ_all >= B3_CHAMP_DIM_PCT — 화면이 챔스 칸을 흐린다


def _group_stats(rows) -> tuple:
    w = sum(r.win or 0 for r in rows)
    lose = sum(r.lose or 0 for r in rows)
    rate = _rate(w, lose)
    return (_mean(r.elo for r in rows), None if rate is None else rate * 100, _median(r.value for r in rows),
            sum(1 for r in rows if is_champ(r.grade)) * 100 / len(rows) if rows else None)


def value_score(conn: sqlite3.Connection, top: int = 10000, snap_id: int | None = None) -> ValueScore:
    """snap_id None = 마지막 원본 스냅숏(지금까지 그대로) · 주면 그 시점(67 R2 지난주 대비 — 캐시 키도 따로)."""
    return _cached("value_score", conn, (top, snap_id), lambda: _value_score(conn, top, snap_id))


def _value_score(conn, top, snap_id=None) -> ValueScore:
    """134 가성비 — 구단가치 칸(B4_EDGES · `_value_bins` 와 같은 bisect_right) 평균 점수 대비 잔차를 팀컬러마다 평균한다.
    기준선에는 팀컬러 이름이 빈 사람도 넣는다(그 가격대의 "보통"을 재는 것). 규칙 표는 ROADMAP "134 설계"."""
    snap, rows = _last_raw(conn, snap_id)
    out = ValueScore(at=snap["dt"] if snap else None)
    inside = [r for r in rows.values() if r.rank <= top]
    if inside:
        out.champ_all = sum(1 for r in inside if is_champ(r.grade)) * 100 / len(inside)
        out.champ_dim = out.champ_all >= config.B3_CHAMP_DIM_PCT
    by: dict[str, list[Row]] = {}
    for r in inside:
        by.setdefault(r.color or "", []).append(r)
    base = [(r, bisect.bisect_right(config.B4_EDGES, r.value)) for r in inside if r.elo is not None and r.value is not None]
    sums: dict[int, list[float]] = {}
    for r, c in base:
        sums.setdefault(c, []).append(r.elo)
    cell_mean = {c: sum(v) / len(v) for c, v in sums.items()}
    resid: dict[str, list[float]] = {}
    for r, c in base:
        resid.setdefault(r.color or "", []).append(r.elo - cell_mean[c])
    for key, rs in by.items():
        row = ValueRow(key, len(rs), *_group_stats(rs))
        res = resid.get(key, [])
        n = len(res)
        if key.strip() not in ("", "-") and n >= config.B3_MIN_USERS:
            m = sum(res) / n
            sd = math.sqrt(sum((x - m) ** 2 for x in res) / (n - 1))
            row.score, row.score_ci = m, 1.96 * sd / math.sqrt(n)
            row.score_sig = abs(m) > row.score_ci
        out.rows.append(row)
    out.eligible = sum(1 for r in out.rows if r.score is not None)
    out.scored = out.eligible > 0
    out.rows.sort(key=lambda r: (r.score is None, -(r.score or 0), -r.users, r.key))
    return out


@dataclass
class TcBoardRow:
    key: str                           # 화면 키 teamcolor.label(이름, None) — 겹치는 이름은 "(구분 전)"(1만 명 숫자는 맨 이름 단위)
    name: str                          # rank.db 맨 이름
    users: int
    share: float                       # % — 분모는 이 구간의 빈 이름·"-" 뺀 인원(usage_counts 와 같은 규칙)
    score: float | None                # 가성비(134 — value_score 그대로 · 점)
    score_ci: float | None             # ± 95% 폭
    score_sig: bool                    # 거짓이면 가성비 칸을 흐린다
    elo: float | None
    rate: float | None                 # 시즌 승÷(승+패) %
    value: float | None                # 구단가치 중앙값
    champ: float | None                # 챔스 이상 %
    day_rate: float | None             # 하루 승÷(승+패) % — 앞 스냅숏 순위로 가름(day_winrate) · 쌍이 없으면 None
    day_thin: bool                     # 하루 인원 META_MIN_USERS 미만(그 줄이 없으면 True)


@dataclass
class TcBoard:
    at: str | None = None
    rows: list = field(default_factory=list)   # 인원 내림차순
    scored: bool = False
    eligible: int = 0
    champ_all: float | None = None             # value_score 그대로
    champ_dim: bool = False                    # value_score 그대로 — 챔스 칸 흐림
    day_ready: bool = False
    total: int = 0                             # 점유율 분모


def team_color_board(conn: sqlite3.Connection, top: int = 10000, snap_id: int | None = None) -> TcBoard:
    """67 R1 팀컬러 목록 — 가성비(value_score)·하루 승률(day_winrate)을 팀컬러 하나로 묶기만(새 정의 0).
    빈 이름·"-" 는 뺀다(usage_counts 와 같게). 두 재료가 같은 캐시라 이것도 같은 키로.
    snap_id = 지난 시점(67 R2) — 하루 승률은 그 시점 짝이 없어 비운다(day_ready False)."""
    return _cached("team_color_board", conn, (top, snap_id), lambda: _team_color_board(conn, top, snap_id))


def _team_color_board(conn, top, snap_id=None) -> TcBoard:
    vs = value_score(conn, top, snap_id)
    out = TcBoard(at=vs.at, scored=vs.scored, eligible=vs.eligible, champ_all=vs.champ_all,
                 champ_dim=vs.champ_dim)
    if vs.at is None:
        return out
    dw = day_winrate(conn, top, "raw") if snap_id is None else DayWinrate()
    out.day_ready = dw.ready
    day = {r.key: r for r in dw.tables.get("team_color", [])} if dw.ready else {}
    rows = [r for r in vs.rows if (r.key or "").strip() not in ("", "-")]
    out.total = sum(r.users for r in rows)
    for r in rows:
        d = day.get(r.key)
        out.rows.append(TcBoardRow(teamcolor.label(r.key, None), r.key, r.users, r.users * 100 / out.total if out.total else 0.0,
                                   r.score, r.score_ci, r.score_sig, r.elo, r.rate, r.value, r.champ,
                                   d.rate if d is not None else None, d is None or d.thin))
    out.rows.sort(key=lambda x: (-x.users, x.key))
    return out


@dataclass
class TcQuadrant:
    """사분면 지도 재료(144 12) — 점은 승률이 있는 줄만 · 가운데 선은 인원이 META_MIN_USERS 이상인 줄로만."""
    rows: list = field(default_factory=list)   # 그릴 줄(TcBoardRow)
    thin: set = field(default_factory=set)     # 흐릴 줄의 키
    x_mid: float | None = None                 # 점유율 가운데 값(%)
    y_mid: float | None = None                 # 시즌 승률 가운데 값(%)
    no_rate: int = 0                           # 승 + 패 = 0 이라 뺀 줄 수


def tc_quadrant(rows: list) -> TcQuadrant:
    """team_color_board 의 줄 → 사분면 지도(가로 점유율 · 세로 시즌 승률 · U5). 요청 0 · 읽기 0."""
    out = TcQuadrant()
    for r in rows:
        if r.rate is None or r.share <= 0:
            out.no_rate += 1
            continue
        out.rows.append(r)
        if r.users < config.META_MIN_USERS:
            out.thin.add(r.key)
    full = [r for r in out.rows if r.key not in out.thin]
    if full:
        out.x_mid = statistics.median(r.share for r in full)
        out.y_mid = statistics.median(r.rate for r in full)
    return out


def tc_value_top(rows: list, my_value: float | None, k: int = 3) -> list:
    """가성비 지도 옆 상위 k(144 13) — 가성비가 있고 흐리지 않은(score_sig) 줄 중 구단가치 중앙값이 내 값 이하인 것,
    가성비 높은 순. 내 값을 모르면 구단가치로 거르지 않는다."""
    pool = [r for r in rows if r.score is not None and r.score_sig and r.value is not None
            and (my_value is None or r.value <= my_value)]
    pool.sort(key=lambda r: (-r.score, -r.users, r.key))
    return pool[:k]


@dataclass
class TcOwner:
    rank: int
    nickname: str
    elo: float | None
    value: float | None
    win: int
    draw: int
    lose: int
    formation: str
    champ: bool                        # 챔스 이상(is_champ — 등급 칸은 코드라 이름 대신)


def tc_top_owners(conn: sqlite3.Connection, name: str, k: int = 3) -> list[TcOwner]:
    """67 R2 대표 구단주 — 마지막 원본 스냅숏에서 그 팀컬러(맨 이름) 점수 높은 순 k 명. 관문 없음(top3 와 같다 —
    [랭킹 추이] 가 이미 보이는 원본 14일 범위). 사람 줄을 읽어 캐시하지 않는다(1회차 [상] 2)."""
    raw = _season_raw(conn)
    if not raw or not name:
        return []
    snap = raw[-1]
    rows = [Row(*r) for r in conn.execute(f"SELECT {_COLS} FROM snapshot_rows WHERE snapshot_id = ? AND team_color = ?",
                                          (snap["id"], name))]
    rows.sort(key=lambda r: (r.elo is None, -(r.elo or 0), r.rank if r.rank is not None else 10 ** 9))
    return [TcOwner(r.rank, r.nick or "", r.elo, r.value, r.win or 0, r.draw or 0, r.lose or 0, r.formation or "",
                    is_champ(r.grade)) for r in rows[:k]]


@dataclass
class TcDetail:
    at: str | None = None
    now: TcBoardRow | None = None
    then: TcBoardRow | None = None             # 지난주(주간 요약과 같은 고르기 `_compare_snap`) — 원본이 없으면 None
    then_at: str | None = None
    bins: list = field(default_factory=list)   # [(ValueBin, ValueCell | None)] — value_bins.cross 의 이 팀컬러 줄
    owners: list = field(default_factory=list)


def tc_detail(conn: sqlite3.Connection, name: str) -> TcDetail:
    """67 R2 팀컬러 상세 창의 1만 명 칸 — 목록 줄 · 지난주 줄 · 구단가치 구간별 · 대표 구단주 셋. name 은 rank.db 맨 이름."""
    board = team_color_board(conn)
    out = TcDetail(at=board.at)
    if board.at is None:
        return out
    out.now = next((r for r in board.rows if r.name == name), None)
    cmp = _compare_snap(_season_raw(conn))
    if cmp is not None:
        out.then_at = cmp["dt"]
        out.then = next((r for r in team_color_board(conn, snap_id=cmp["id"]).rows if r.name == name), None)
    vb = value_bins(conn)
    row = next((cells for color, _n, cells in vb.cross if color == name), None)
    if row is not None:
        out.bins = list(zip(vb.bins, row))
    out.owners = tc_top_owners(conn, name)
    return out


@dataclass
class MeanRow:
    key: str
    users: int
    elo: float | None
    value_median: float | None
    value_mean: float | None
    thin: bool


@dataclass
class TierMeans:
    at: str | None = None
    tables: dict = field(default_factory=dict)   # kind → [MeanRow] 인원 내림차순


def tier_means(conn: sqlite3.Connection, top: int = 10000, how: str = "raw") -> TierMeans:
    return _cached("tier_means", conn, (top, how), lambda: _tier_means(conn, top, how))


def _tier_means(conn, top, how) -> TierMeans:
    snap, rows = _last_raw(conn)
    out = TierMeans(at=snap["dt"] if snap else None)
    if snap is None:
        return out
    minor = minor_formations(conn) if how == "minor" else frozenset()
    for kind, keyf in (("team_color", lambda r: r.color or ""),
                       ("formation", lambda r: formation_group(r.formation, how, minor))):
        by: dict[str, list[Row]] = {}
        for r in rows.values():
            if r.rank <= top:
                by.setdefault(keyf(r), []).append(r)
        t = [MeanRow(k, len(rs), _mean(r.elo for r in rs), _median(r.value for r in rs), _mean(r.value for r in rs),
                     len(rs) < config.META_MIN_USERS) for k, rs in by.items()]
        t.sort(key=lambda m: (-m.users, m.key))
        out.tables[kind] = t
    return out


# ── B4 구단가치 분포 ───────────────────────────────────────────────────────

@dataclass
class ValueBin:
    lo: float | None                   # 구간 왼쪽(포함) — 첫 구간은 None
    hi: float | None                   # 오른쪽(제외) — 끝 구간은 None
    users: int = 0
    share: float = 0.0                 # %
    elo: float | None = None
    rate: float | None = None
    champ: float | None = None


@dataclass
class ValueCell:
    users: int
    share: float                       # 그 팀컬러 인원 중 이 구간 %
    champ: float                       # %
    champ_lo: float                    # 윌슨 하한 %
    vs_bin: float | None               # 윌슨 하한 − 구간 평균 챔스 비율(%p) — 색


@dataclass
class ValueBins:
    at: str | None = None
    bins: list = field(default_factory=list)
    cross: list = field(default_factory=list)    # [(팀컬러, 인원, [ValueCell | None] × 구간)]
    best: list = field(default_factory=list)     # 구간마다 [(팀컬러, 평균 ELO, 인원)] 최대 3


def value_bins(conn: sqlite3.Connection) -> ValueBins:
    return _cached("value_bins", conn, (), lambda: _value_bins(conn))


def _value_bins(conn) -> ValueBins:
    snap, rows = _last_raw(conn)
    out = ValueBins(at=snap["dt"] if snap else None)
    rs = sorted((r for r in rows.values() if r.value is not None), key=lambda r: r.value)
    edges = list(config.B4_EDGES)
    if len(rs) < (len(edges) + 1) * config.META_MIN_USERS:
        return out
    members: list[list[Row]] = [[] for _ in range(len(edges) + 1)]
    for r in rs:
        members[bisect.bisect_right(edges, r.value)].append(r)
    for i, ms in enumerate(members):
        b = ValueBin(edges[i - 1] if i else None, edges[i] if i < len(edges) else None, len(ms), len(ms) * 100 / len(rs))
        if ms:
            b.elo, b.rate, _v, b.champ = _group_stats(ms)
        out.bins.append(b)
    totals: dict[str, int] = {}
    for r in rs:
        if r.color:
            totals[r.color] = totals.get(r.color, 0) + 1
    for color in sorted((c for c, n in totals.items() if n >= config.B3_MIN_USERS), key=lambda c: (-totals[c], c)):
        cells = []
        for i, ms in enumerate(members):
            mine = [r for r in ms if r.color == color]
            if len(mine) < config.META_MIN_USERS:
                cells.append(None)
                continue
            ch = sum(1 for r in mine if is_champ(r.grade))
            lo = wilson(ch, len(mine))[0] * 100
            bc = out.bins[i].champ
            cells.append(ValueCell(len(mine), len(mine) * 100 / totals[color], ch * 100 / len(mine), lo,
                                   None if bc is None else lo - bc))
        out.cross.append((color, totals[color], cells))
    for ms in members:
        by: dict[str, list[Row]] = {}
        for r in ms:
            if r.color:
                by.setdefault(r.color, []).append(r)
        ranked = sorted(((c, _mean(r.elo for r in g), len(g)) for c, g in by.items() if len(g) >= config.META_MIN_USERS),
                        key=lambda t: (-(t[1] or 0), t[0]))
        out.best.append(ranked[:3])
    return out


# ── B1 메타 변화의 포메이션 묶기(N6) ──────────────────────────────────────

def group_meta(trend: rankcollect.MetaTrend, how: str, minor: frozenset = frozenset()) -> rankcollect.MetaTrend:
    """메타 변화(B1) 포메이션 줄을 묶음 키로 더하고 비율·차·흐림을 다시 계산한다. raw 면 그대로. minor = minor_formations."""
    if how == "raw" or trend.collecting or "formation" not in trend.rows:
        return trend
    now: dict[str, int] = {}
    then: dict[str, int] = {}
    for r in trend.rows["formation"]:
        k = formation_group(r.key, how, minor)
        now[k] = now.get(k, 0) + r.now_n
        then[k] = then.get(k, 0) + r.then_n
    ta, tb = sum(now.values()), sum(then.values())
    rows = []
    for k in set(now) | set(then):
        na, nb = now.get(k, 0), then.get(k, 0)
        pa = na * 100 / ta if ta else 0.0
        pb = nb * 100 / tb if tb else 0.0
        rows.append(rankcollect.MetaRow(k, na, pa, nb, pb, pa - pb,
                                        na < config.META_MIN_USERS and nb < config.META_MIN_USERS))
    rows.sort(key=lambda r: (-r.diff_pp, r.key))
    series: dict = {}
    for key, v in trend.series.get("formation", {}).items():
        k = formation_group(key, how, minor)
        acc = series.setdefault(k, [0] * len(v))
        for i, n in enumerate(v):
            acc[i] += n
    return dataclasses.replace(trend, rows={**trend.rows, "formation": rows}, series={**trend.series, "formation": series})


# ── N10 승률 → 하루 점수 ──────────────────────────────────────────────────

@dataclass
class WrBin:
    lo: float                          # 칸 왼쪽 %(포함)
    hi: float                          # 오른쪽 %(끝 칸만 포함)
    n: int = 0
    mean: float | None = None
    median: float | None = None
    up: float | None = None            # 오른 걸음 비율 %
    p5: float | None = None
    p95: float | None = None
    x: float | None = None             # 칸 안 승률 평균 — 손익분기 보간에


@dataclass
class WinrateElo:
    pairs: int = 0                     # 쓴 하루 걸음 쌍
    negative: int = 0
    few: int = 0                       # 판 N10_MIN_GAMES 미만이라 뺀 걸음
    bins: list = field(default_factory=list)
    breakeven: float | None = None     # %
    steps: list = field(default_factory=list)   # (하루 승률 %, 시작 ELO, ELO 차) — 승률 순

    @property
    def ready(self) -> bool:
        return self.pairs >= config.PREDICT_MIN_PAIRS


def _pct(s: list[float], q: float) -> float:
    return s[min(len(s) - 1, int(q * len(s)))]


def winrate_to_elo(conn: sqlite3.Connection, top: int = 10000) -> WinrateElo:
    return _cached("winrate_to_elo", conn, (top,), lambda: _winrate_to_elo(conn, top))


def _winrate_to_elo(conn, top) -> WinrateElo:
    out = WinrateElo()
    raw = _season_raw(conn)
    for a, b in zip(raw, raw[1:]):
        if not predict._gap_ok(a["taken_at"], b["taken_at"]):
            continue
        out.pairs += 1
        # 짝 맞추기·차이는 SQLite 안에서(PK 조회) — 두 회차를 파이썬 dict 로 옮기던 것이 함수 시간의 절반이었다
        # (2026-11-11 실측 0.12 / 0.30초 · CI 가 상한 0.3초에 붙어 있었다)
        for e0, e1, dw, dd, dl in conn.execute(
                "SELECT a.elo, b.elo, b.win - a.win, b.draw - a.draw, b.lose - a.lose "
                "FROM snapshot_rows a JOIN snapshot_rows b ON b.snapshot_id = ? AND b.profile_sn = a.profile_sn "
                "WHERE a.snapshot_id = ? AND a.rank <= ? AND a.elo IS NOT NULL AND b.elo IS NOT NULL",
                (b["id"], a["id"], top)):
            if min(dw, dd, dl) < 0:
                out.negative += 1
                continue
            if dw + dd + dl < config.N10_MIN_GAMES or dw + dl == 0:
                out.few += 1
                continue
            out.steps.append((dw * 100 / (dw + dl), e0, e1 - e0))
    out.steps.sort()
    edges = config.N10_BINS
    groups: list[list[tuple]] = [[] for _ in range(len(edges) + 1)]
    for s in out.steps:
        groups[bisect.bisect_right(edges, s[0])].append(s)
    for i, g in enumerate(groups):
        b = WrBin(edges[i - 1] if i else 0.0, edges[i] if i < len(edges) else 100.0, len(g))
        if g:
            ds = sorted(s[2] for s in g)
            b.mean, b.median = sum(ds) / len(ds), statistics.median(ds)
            b.up = sum(1 for d in ds if d > 0) * 100 / len(ds)
            b.p5, b.p95 = _pct(ds, 0.05), _pct(ds, 0.95)
            b.x = sum(s[0] for s in g) / len(g)
        out.bins.append(b)
    full = [b for b in out.bins if b.n]
    for b0, b1 in zip(full, full[1:]):
        if b0.median <= 0 < b1.median:
            t = -b0.median / (b1.median - b0.median)
            out.breakeven = b0.x + t * (b1.x - b0.x)
            break
    return out


# ── 135 하루 승률 기대 대비 ─────────────────────────────────────────────────

@dataclass
class GapPeople:
    pairs: int = 0                     # 쓴 하루 짝(winrate_to_elo 와 같은 판정 predict._gap_ok)
    recs: list = field(default_factory=list)   # (sn, 앞 순위, 앞 팀컬러, 뒤 팀컬러, 앞 포메이션, 뒤 포메이션, 판, 잔차)


@dataclass
class GapRow:
    users: int                         # 서로 다른 사람
    games: int
    value: float | None                # 100판당 (실제 − 기대) 점수 · users < META_MIN_USERS 면 None
    se: float | None                   # 같은 단위 표준오차(사람 단위로 묶음)
    sig: bool                          # |value| > 1.96 × se — 거짓이면 화면이 그 칸만 흐린다


@dataclass
class ExpectedGap:
    pairs: int = 0
    users: int = 0                     # 구간 안 서로 다른 사람(짝을 모두 합친 것)
    tables: dict = field(default_factory=dict)   # kind → {열쇠: GapRow}

    @property
    def ready(self) -> bool:
        return self.pairs >= config.PREDICT_MIN_PAIRS


def _cell_expect(sums: dict[int, list]) -> dict[int, float]:
    """칸 → 판당 기대. 사람이 DX_MIN_CELL 밑인 칸은 그 수를 넘는 가장 가까운 칸 값(같은 거리면 아래 칸) ·
    그런 칸이 없으면 짝 전체 값(R5 — 전체 값으로 돌아가면 꼭대기 칸 기대가 부푼다)."""
    ok = sorted(c for c, s in sums.items() if s[2] >= config.DX_MIN_CELL)
    dsum, gsum = sum(s[0] for s in sums.values()), sum(s[1] for s in sums.values())
    whole = dsum / gsum if gsum else 0.0
    out = {}
    for c in sums:
        src = min(ok, key=lambda k: (abs(k - c), k)) if ok else None
        out[c] = whole if src is None else sums[src][0] / sums[src][1]
    return out


def _gap_people(conn) -> GapPeople:
    """짝마다 사람별 잔차(실제 점수 차 − 판 × 같은 칸 기대) — top·how 와 무관해 한 번만 센다(R9).
    칸은 **앞 스냅숏 점수**로 가르고(E3) 기대는 1만 명 전체로 낸다(E5). 판 0 인 사람은 칸에도 잔차에도 안 넣는다(R4)."""
    return _cached("gap_people", conn, (), lambda: _make_gap_people(conn))


def _make_gap_people(conn) -> GapPeople:
    out = GapPeople()
    raw = _season_raw(conn)
    w = config.DX_BAND_W
    for a, b in zip(raw, raw[1:]):
        if not predict._gap_ok(a["taken_at"], b["taken_at"]):
            continue
        out.pairs += 1
        # 음수 차·판 0 거르기와 칸 번호는 SQLite 안에서 — 파이썬에서 하던 첫 판은 지어낸 1만 명 × 14 예산 테스트에서
        # 0.31초로 상한 0.3초에 붙었다(12-07 · 옮긴 뒤 0.22초)
        rows = conn.execute(
            "SELECT sn, rk, CAST(e0 / ? AS INTEGER), d, dw + dd + dl, ca, cb, fa, fb FROM ("
            "SELECT a.profile_sn sn, a.rank rk, a.elo e0, b.elo - a.elo d, "
            "IFNULL(b.win, 0) - IFNULL(a.win, 0) dw, IFNULL(b.draw, 0) - IFNULL(a.draw, 0) dd, "
            "IFNULL(b.lose, 0) - IFNULL(a.lose, 0) dl, "
            "IFNULL(a.team_color, '') ca, IFNULL(b.team_color, '') cb, a.formation fa, b.formation fb "
            "FROM snapshot_rows a JOIN snapshot_rows b ON b.snapshot_id = ? AND b.profile_sn = a.profile_sn "
            "WHERE a.snapshot_id = ? AND a.elo IS NOT NULL AND b.elo IS NOT NULL) "
            "WHERE dw >= 0 AND dd >= 0 AND dl >= 0 AND dw + dd + dl > 0",
            (w, b["id"], a["id"])).fetchall()
        sums: dict[int, list] = {}
        for _sn, _rk, c, d, g, _ca, _cb, _fa, _fb in rows:
            s = sums.get(c)
            if s is None:
                s = sums[c] = [0.0, 0, 0]
            s[0] += d
            s[1] += g
            s[2] += 1
        exp = _cell_expect(sums)
        out.recs.extend((sn, rk, ca, cb, fa, fb, g, d - g * exp[c]) for sn, rk, c, d, g, ca, cb, fa, fb in rows)
    return out


def expected_gap(conn: sqlite3.Connection, top: int = 10000, how: str = "raw") -> ExpectedGap:
    """[하루 승률] 의 "기대 대비" 열(135) — 원본이 남은 짝(최근 14일)을 합친 팀컬러·포메이션별 100판당 (실제 − 기대) 점수.
    순위 구간은 앞 스냅숏 순위로 사람만 거르고, 포메이션 열쇠는 `_day_winrate` 와 같은 `formation_group(…, how, minor)`.
    그 짝에서 팀컬러·포메이션을 바꾼 사람은 그 짝에서만 뺀다. 규칙 표는 ROADMAP "## 135"."""
    return _cached("expected_gap", conn, (top, how), lambda: _expected_gap(conn, top, how))


def _expected_gap(conn, top, how) -> ExpectedGap:
    gp = _gap_people(conn)
    out = ExpectedGap(pairs=gp.pairs)
    if not out.ready:
        return out
    minor = minor_formations(conn) if how == "minor" else frozenset()
    fg: dict = {}

    def form(t):
        k = fg.get(t)
        if k is None:
            k = fg[t] = formation_group(t, how, minor)
        return k

    acc: dict[str, dict[str, dict[int, list]]] = {"team_color": {}, "formation": {}}
    tc, fm = acc["team_color"], acc["formation"]
    people = set()
    for sn, rank, ca, cb, fa, fb, g, r in gp.recs:
        if rank > top:
            continue
        people.add(sn)
        for to, ka, kb in ((tc, ca, cb), (fm, form(fa), form(fb))):
            if ka != kb:
                continue
            per = to.get(ka)
            if per is None:
                per = to[ka] = {}
            p = per.get(sn)
            if p is None:
                per[sn] = [r, g]
            else:
                p[0] += r
                p[1] += g
    out.users = len(people)
    for kind, keys in acc.items():
        table = {}
        for key, per in keys.items():
            n = len(per)
            rs, gs = sum(p[0] for p in per.values()), sum(p[1] for p in per.values())
            if n < config.META_MIN_USERS or not gs:
                table[key] = GapRow(n, gs, None, None, False)
                continue
            v = rs / gs
            # 비율 추정의 사람 단위 묶음 분산(선형화) — 같은 사람이 여러 날 들어가 날마다 독립이 아니다(E7 · R13)
            var = n / (n - 1) * sum((p[0] - v * p[1]) ** 2 for p in per.values()) / (gs * gs)
            se = math.sqrt(var)
            table[key] = GapRow(n, gs, v * 100, se * 100, abs(v) > 1.96 * se)
        out.tables[kind] = table
    return out


@dataclass
class Peers:
    median: float
    n: int
    band: int | None                   # 점수대 ± — None 이면 점수대 없이


def winrate_peers(res: WinrateElo, rate: float, elo: float | None) -> Peers | None:
    """하루 승률이 비슷한(±N10_PEER_RATE) 같은 점수대 사람들의 하루 ELO 차 중앙값 — 걸음이 없으면 None."""
    lo = bisect.bisect_left(res.steps, (rate - config.N10_PEER_RATE,))
    hi = bisect.bisect_right(res.steps, (rate + config.N10_PEER_RATE, math.inf))
    near = res.steps[lo:hi]
    if not near:
        return None
    if elo is not None:
        for band in config.N10_PEER_BANDS:
            ds = [s[2] for s in near if abs(s[1] - elo) <= band]
            if len(ds) >= config.PREDICT_MIN_STEPS:
                return Peers(statistics.median(ds), len(ds), band)
    return Peers(statistics.median(s[2] for s in near), len(near), None)


def my_day_rate(matches, now: datetime | None = None) -> tuple[float, int] | None:
    """내 마지막 24시간 감독모드 하루 승률(무승부 뺌, %) · 판 수 — 판(승+패) N10_MIN_GAMES 미만이면 None.
    기준은 마지막 경기 시각(트레이에서 검색 없이 지나도 0 이 안 끼게)."""
    dated = [m for m in matches if getattr(m, "match_date", None) is not None]
    if not dated:
        return None
    end = now or max(m.match_date for m in dated)
    start = end - timedelta(hours=24)
    w = lose = 0
    for m in dated:
        if start < m.match_date <= end:
            if "승" in m.result:
                w += 1
            elif "패" in m.result:
                lose += 1
    if w + lose < config.N10_MIN_GAMES:
        return None
    return w * 100 / (w + lose), w + lose


# ── 검색 계정 찾기 · 1만 위 안 닉네임 ─────────────────────────────────────

def find_sn(conn: sqlite3.Connection, sn: int | None, nickname: str | None) -> int | None:
    """프로필 번호 → 없으면 원본이 남은 마지막 스냅숏에서 닉네임으로(sync_tracked_elo 와 같은 순서 R14)."""
    if sn:
        return sn
    if not nickname:
        return None
    raw = _season_raw(conn)
    if not raw:
        return None
    hit = conn.execute("SELECT profile_sn FROM snapshot_rows WHERE snapshot_id = ? AND nickname = ?",
                       (raw[-1]["id"], nickname)).fetchone()
    return hit[0] if hit else None


def tactic_target(conn: sqlite3.Connection, sn: int | None, nickname: str | None) -> tuple[str, int | None, int | None]:
    """저장 전술(110 ④)을 볼 수 있는 구단주인가 → (상태 "ok"·"outside"·"noraw", 프로필 번호, 순위). 원본이 남은 마지막 스냅숏에서
    번호로(없으면 닉네임으로) 찾는다. 원본이 없는 것과 1만 위 밖인 것은 화면 글이 달라 가른다."""
    raw = _season_raw(conn)
    if not raw:
        return "noraw", None, None
    sid = raw[-1]["id"]
    if sn:
        hit = conn.execute("SELECT profile_sn, rank FROM snapshot_rows WHERE snapshot_id = ? AND profile_sn = ?", (sid, sn)).fetchone()
    elif nickname:
        hit = conn.execute("SELECT profile_sn, rank FROM snapshot_rows WHERE snapshot_id = ? AND nickname = ?", (sid, nickname)).fetchone()
    else:
        hit = None
    return ("ok", hit[0], hit[1]) if hit else ("outside", None, None)


def ranked_nicknames(conn: sqlite3.Connection) -> frozenset:
    """원본이 남은 지금 시즌 스냅숏에 한 번이라도 1만 위 안에 든 닉네임(N7). DISTINCT 대신 파이썬 집합 —
    임시 정렬(TEMP B-TREE)을 안 만든다."""
    return _cached("ranked_nicknames", conn, (), lambda: _ranked_nicknames(conn))


def _ranked_nicknames(conn) -> frozenset:
    out: set[str] = set()
    for s in _season_raw(conn):
        out.update(r[0] for r in conn.execute("SELECT nickname FROM snapshot_rows WHERE snapshot_id = ?", (s["id"],)))
    return frozenset(out)


# ── N8 순위 변동 원인 · N9 변동 이력 ───────────────────────────────────────

V_GAP = "수집 빠짐"
V_OUT = "1만 위 밖"
V_GAME_SQUAD = "경기 + 스쿼드"
V_GAME = "경기"
V_SQUAD = "스쿼드만"
V_ELO = "점수만 바뀜"
V_PUSHED = "밀림"
V_SAME = "그대로"
V_ODD = "기록이 줄어듦"


@dataclass
class Move:
    at_a: str
    at_b: str
    hours: float
    a: Row | None
    b: Row | None
    wdl: tuple | None                  # 쌍 사이 승·무·패
    verdict: str


@dataclass
class HistRow:
    at: str
    row: Row | None                    # None = 그 스냅숏에 없음(1만 위 밖)
    changed: frozenset = frozenset()   # 앞 줄과 달라진 칸("formation" · "color" · "nickname")


@dataclass
class RankMoves:
    sn: int | None = None
    moves: list = field(default_factory=list)     # 오래된 것부터
    history: list = field(default_factory=list)   # [HistRow] 오래된 것부터

    @property
    def found(self) -> bool:
        return any(h.row is not None for h in self.history)


def judge(a: Row | None, b: Row | None, hours: float) -> tuple[str, tuple | None]:
    """쌍 하나의 판정 — 위에서부터 처음 맞는 것(ROADMAP N8 "실제 순서"). 구단가치·등급은 안 쓴다."""
    if hours > config.RANK_CONT_MAX_H:
        return V_GAP, None
    if a is None or b is None:
        return V_OUT, None
    d = _delta(a, b)
    if d is None:
        return V_ODD, None
    games = sum(d)
    squad = (a.color or "") != (b.color or "") or (a.formation or "") != (b.formation or "")
    if games > 0:
        return (V_GAME_SQUAD if squad else V_GAME), d
    if squad:
        return V_SQUAD, d
    if a.elo != b.elo:
        return V_ELO, d
    if a.rank != b.rank:
        return V_PUSHED, d
    return V_SAME, d


def rank_moves(conn: sqlite3.Connection, sn: int | None) -> RankMoves:
    if sn is None:
        return RankMoves()
    return _cached("rank_moves", conn, (sn,), lambda: _rank_moves(conn, sn))


def _rank_moves(conn, sn) -> RankMoves:
    out = RankMoves(sn=sn)
    raw = _season_raw(conn)
    if not raw:
        return out
    ids = {s["id"] for s in raw}
    mine = {r[0]: Row(*r[1:]) for r in conn.execute(
        f"SELECT snapshot_id, {_COLS} FROM snapshot_rows WHERE profile_sn = ?", (sn,)) if r[0] in ids}
    prev = None
    for s in raw:
        r = mine.get(s["id"])
        changed = set()
        if r is not None and prev is not None:
            if (r.formation or "") != (prev.formation or ""):
                changed.add("formation")
            if (r.color or "") != (prev.color or ""):
                changed.add("color")
            if r.nick != prev.nick:
                changed.add("nickname")
        out.history.append(HistRow(s["dt"], r, frozenset(changed)))
        if r is not None:
            prev = r
    for a, b in zip(raw, raw[1:]):
        h = _hours(a["dt"], b["dt"])
        ra, rb = mine.get(a["id"]), mine.get(b["id"])
        verdict, d = judge(ra, rb, h)
        out.moves.append(Move(a["dt"], b["dt"], h, ra, rb, d, verdict))
    return out


# ── N13 주간 요약 ─────────────────────────────────────────────────────────

@dataclass
class Weekly:
    base_at: str | None = None
    cut_at: str | None = None          # 컷 비교 시점
    cut_days: float | None = None
    cuts: list = field(default_factory=list)       # [(순위, 그때, 지금)]
    rise_at: str | None = None
    rise_days: float | None = None
    risers: list = field(default_factory=list)     # [(닉네임, 그때 순위, 지금 순위, ELO 차)]
    pair: Pair | None = None
    day_wins: list = field(default_factory=list)   # [(닉네임, 순위, 승, 무, 패)]
    extremes: list = field(default_factory=list)   # [(팀컬러, 인원, (닉, 순위, 가치) 최고, (…) 최저)]
    my_value: tuple | None = None                  # (등수, 전체)
    park_state: str = "unknown"                    # "shown" · "far" · "unknown"
    parked: list = field(default_factory=list)     # [(닉네임, 순위, ELO)]
    base_id: int | None = None                     # 컷 비교의 두 스냅숏 id — 20위 카드(rank_cut)가 200위 카드와 같은 시점을 읽게(67 3회차 M6)
    cmp_id: int | None = None


def _compare_snap(snaps: list[dict]) -> dict | None:
    """기준(마지막) 대비 데이터 시각 7일 전 ±1일 → 없으면 3일 이상 전 가장 옛것(meta_trend 와 같은 규칙)."""
    if len(snaps) < 2:
        return None
    base_t = datetime.fromisoformat(snaps[-1]["dt"])
    older = snaps[:-1]
    hit = rankcollect._nearest(older, base_t - timedelta(days=7), timedelta(days=1))
    if hit is None and base_t - datetime.fromisoformat(older[0]["dt"]) >= timedelta(days=3):
        hit = older[0]
    return hit


def _days(a: str, b: str) -> float:
    return _hours(a, b) / 24


def weekly(conn: sqlite3.Connection, my_sn: int | None, end_days: int | None, top: int = 10000) -> Weekly:
    return _cached("weekly", conn, (my_sn, end_days, top), lambda: _weekly(conn, my_sn, end_days, top))


def _weekly(conn, my_sn, end_days, top) -> Weekly:
    out = Weekly()
    snaps = rankcollect._season_snaps(conn)
    if not snaps:
        return out
    base = snaps[-1]
    out.base_at, out.base_id = base["dt"], base["id"]
    cmp = _compare_snap(snaps)
    if cmp is not None:
        out.cmp_id = cmp["id"]
        out.cut_at, out.cut_days = cmp["dt"], _days(cmp["dt"], base["dt"])
        now_c, then_c = rankcollect.cut_elo(conn, base["id"]), rankcollect.cut_elo(conn, cmp["id"])
        out.cuts = [(r, then_c.get(r), now_c.get(r)) for r in config.WEEKLY_CUTS]
    raw = _season_raw(conn)
    if not raw:
        return out
    last = _rows(conn, raw[-1]["id"])
    rc = _compare_snap(raw)
    if rc is not None:
        out.rise_at, out.rise_days = rc["dt"], _days(rc["dt"], raw[-1]["dt"])
        old = _rows(conn, rc["id"])
        ups = [(b.nick, old[sn].rank, b.rank, b.elo - old[sn].elo) for sn, b in last.items()
               if sn in old and b.elo is not None and old[sn].elo is not None]
        ups.sort(key=lambda t: (-t[3], t[2]))
        out.risers = ups[:config.WEEKLY_TOP_N]
    out.pair = latest_pair(conn)
    if out.pair is not None and out.pair.ok:
        prev = _rows(conn, out.pair.a["id"])
        wins, parked = [], []
        for sn, b in last.items():
            a = prev.get(sn)
            if a is None:
                continue
            d = _delta(a, b)
            if d is None:
                continue
            wins.append((b.nick, b.rank, *d))
            if sum(d) == 0 and b.rank <= config.WEEKLY_PARK_RANK:
                parked.append((b.nick, b.rank, b.elo))
        wins.sort(key=lambda t: (-t[2], t[1]))
        out.day_wins = wins[:config.WEEKLY_TOP_N]
        if end_days is None:
            out.park_state = "unknown"
        elif end_days > config.WEEKLY_PARK_DAYS:
            out.park_state = "far"
        else:
            out.park_state = "shown"
            out.parked = sorted(parked, key=lambda t: t[1])
    by: dict[str, list[Row]] = {}
    for r in last.values():
        if r.color and r.rank <= top and r.value is not None:
            by.setdefault(r.color, []).append(r)
    for color, rs in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(rs) < config.META_MIN_USERS:
            continue
        hi = max(rs, key=lambda r: (r.value, -r.rank))
        lo = min(rs, key=lambda r: (r.value, r.rank))
        out.extremes.append((color, len(rs), (hi.nick, hi.rank, hi.value), (lo.nick, lo.rank, lo.value)))
    me = last.get(my_sn) if my_sn else None
    if me is not None and me.value is not None:
        vals = [r.value for r in last.values() if r.value is not None]
        out.my_value = (1 + sum(1 for v in vals if v > me.value), len(vals))
    return out


def last_raw_id(conn: sqlite3.Connection) -> int | None:
    """지금 시즌 원본이 남은 마지막 스냅숏 id — 67 R8 카드 둘(20위·200위)이 같은 시점을 읽게(3회차 M7)."""
    raw = _season_raw(conn)
    return raw[-1]["id"] if raw else None


def rank_cut(conn: sqlite3.Connection, rank: int, snap_id: int | None) -> float | None:
    """그 스냅숏 원본의 rank 위 컷 점수(67 R4·R8) — 저장 컷(rankcollect.aggregate)과 같은 규칙: 순위가 rank 이상인 첫 사람
    (정확히 그 순위가 빠졌으면 바로 아래 사람). 원본이 지워졌거나(14일 밖) 목록이 그 순위까지 안 가면 None.
    캐시 안 함 — 원본 한 순위만 읽는다."""
    if snap_id is None:
        return None
    got = conn.execute("SELECT MIN(rank) FROM snapshot_rows WHERE snapshot_id = ? AND rank >= ?", (snap_id, rank)).fetchone()
    if got is None or got[0] is None:
        return None
    row = conn.execute("SELECT elo FROM snapshot_rows WHERE snapshot_id = ? AND rank = ? LIMIT 1", (snap_id, got[0])).fetchone()
    return row[0] if row is not None else None


def emblems_by_name(conn: sqlite3.Connection) -> dict[str, str]:
    """팀컬러 이름 → 엠블럼 키(마지막 스냅숏 · 40단계 화면 그림). 랭커 묶음은 팀컬러를 이름으로만 세서(버전 미정 후보
    "랭커 묶음도 (이름, 엠블럼)으로") 이름 하나에 엠블럼이 둘 이상이면 어느 그림인지 모른다 → 넣지 않는다.
    이름이 겹치는 팀컬러(config.TEAMCOLOR_DUP_NAMES)도 같은 이유로 뺀다. 원본이 지워진 옛 스냅숏이면 빈 dict."""
    raw = _season_raw(conn)
    if not raw:
        return {}
    seen: dict[str, set] = {}
    for color, emblem in conn.execute(
            "SELECT r.team_color, e.emblem FROM snapshot_rows r JOIN snapshot_emblems e"
            " ON e.snapshot_id = r.snapshot_id AND e.profile_sn = r.profile_sn WHERE r.snapshot_id = ?",
            (raw[-1]["id"],)):
        if color and emblem and color not in config.TEAMCOLOR_DUP_NAMES:
            seen.setdefault(color, set()).add(emblem)
    return {name: next(iter(keys)) for name, keys in seen.items() if len(keys) == 1}


# ── 110 U10 [메타 변화] 쓰는 사람 평균 점수 차 ────────────────────────────────────

@dataclass
class MetaAvg:
    now: dict = field(default_factory=dict)    # (종류, 키) → 쓰는 사람 평균 점수 − 그 구간 전체 평균(점)
    then: dict = field(default_factory=dict)
    now_ok: bool = False                       # 원본이 남았다 — 아니면 칸을 비우고 "원본 보관 기간이 지났습니다"
    then_ok: bool = False                      # 원본이 남았고 지금과 같은 시즌이다 — 다른 시즌이면 비교가 뜻이 없어 비운다


def _avg_by_key(conn: sqlite3.Connection, sid: int, tier: int, split: bool, how: str, minor: frozenset):
    """회차 하나의 (종류, 키) → 쓰는 사람 평균 점수 − 구간 전체 평균. 원본이 없으면 None. 키는 meta_trend 줄의 키와 같은 규칙."""
    acc: dict[tuple, list] = {}
    for rank, elo, form, color, emblem in conn.execute(
            "SELECT r.rank, r.elo, r.formation, r.team_color, e.emblem FROM snapshot_rows r LEFT JOIN snapshot_emblems e"
            " ON e.snapshot_id = r.snapshot_id AND e.profile_sn = r.profile_sn WHERE r.snapshot_id = ?", (sid,)):
        if elo is None or rankcollect.tier_of(rank) != tier:
            continue
        key = teamcolor.label(color, emblem) if split and color in config.TEAMCOLOR_DUP_NAMES else (color or "")
        for k in (("all", ""), ("formation", formation_group(form, how, minor)), ("team_color", key)):
            a = acc.setdefault(k, [0.0, 0])
            a[0] += elo
            a[1] += 1
    if ("all", "") not in acc:
        return None
    total = acc[("all", "")][0] / acc[("all", "")][1]
    return {k: v[0] / v[1] - total for k, v in acc.items() if k != ("all", "")}


def meta_avg_elo(conn: sqlite3.Connection | None, trend: rankcollect.MetaTrend, tier: int, how: str = "raw",
                 minor: frozenset = frozenset()) -> MetaAvg:
    """[메타 변화] 줄마다 '쓰는 사람 평균 점수가 구간 전체 평균보다 몇 점 높은지' — 지난주와 지금(110 U10 · 산출 기준 방식).
    원본(14일 보관) 두 회차를 읽는다(영구 집계에는 점수가 없다). 지난주 회차가 지금과 다른 시즌(season_seq)이면 지난주 칸은 비운다."""
    out = MetaAvg()
    if conn is None or trend.collecting or trend.now_id is None:
        return out
    now = _avg_by_key(conn, trend.now_id, tier, trend.split, how, minor)
    out.now_ok = now is not None
    out.now = now or {}
    seq = {r[0]: r[1] for r in conn.execute("SELECT id, season_seq FROM snapshots WHERE id IN (?, ?)",
                                            (trend.now_id, trend.then_id or 0))}
    if trend.then_id is not None and seq.get(trend.then_id) == seq.get(trend.now_id):
        then = _avg_by_key(conn, trend.then_id, tier, trend.split, how, minor)
        out.then_ok = then is not None
        out.then = then or {}
    return out


# ── 110 L1 막판 상승폭 ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class LateCell:
    rise: float            # 최종 컷 − 그때 200위 컷
    days_before: float     # 그 스냅숏이 실제로 종료 몇 일 전이었나(행 이름과 다를 수 있다)
    at: str                # 그 스냅숏의 데이터 시각


@dataclass
class LateRow:
    days: float            # 행 이름 = 종료 몇 일 전(config.LATE_RISE_DAYS)
    cells: dict = field(default_factory=dict)   # 시즌 번호 → LateCell — 짝이 없는 시즌은 키가 없다(빈칸)


@dataclass
class LateRise:
    seasons: list = field(default_factory=list)  # 열 — 최종 컷이 있고 칸이 하나라도 찬 끝난 시즌(최근 먼저)
    rows: list = field(default_factory=list)     # 열이 없으면 빈 목록("모으는 중")


def late_rise(conn: sqlite3.Connection | None, seasons) -> LateRise:
    """[시즌 말 컷] 막판 상승폭(110 L1 · 산출 기준 방식) — 행 = 종료 10·7·5·4·3·2·1·0.5일 전, 열 = 끝난 시즌, 칸 = 그때 200위 컷에서 최종 컷
    (`season_cuts` · 홈페이지 시즌 기록)까지 오른 점수. 스냅숏과 시즌은 seq 가 아니라 **데이터 시각**(없으면 받은 시각)과 `Season.end_at`(8시)으로 짝짓는다.
    스냅숏 하나는 가장 가까운 행 하나에만 쓰고(±LATE_RISE_TOL_DAYS 안 · 밖이면 빈칸), 두 스냅숏이 같은 행을 고르면 더 가까운 쪽, 같으면 늦은 쪽.
    하루 한 번 수집이라 1일·0.5일 행이 같은 스냅숏을 고르는 일이 흔해서 한 행에만 준다. 캐시하지 않는다(과거 시즌 스냅숏은 14일 뒤에도 남지만
    최종 컷은 수집 뒤에 따로 들어와 `_db_key` 가 못 본다 · 스냅숏 수백 줄)."""
    out = LateRise()
    if conn is None:
        return out
    finals = rankcollect.season_cuts(conn)
    ended = sorted((s for s in seasons if s.no in finals and config.LATE_RISE_CUT in finals[s.no]),
                   key=lambda s: s.end_at, reverse=True)
    if not ended:
        return out
    snaps = []
    for taken, ref, elo in conn.execute(
            "SELECT s.taken_at, m.ref_time, c.elo FROM snapshots s JOIN cut_elo c ON c.snapshot_id = s.id AND c.rank = ?"
            " LEFT JOIN snapshot_meta m ON m.snapshot_id = s.id WHERE c.elo IS NOT NULL", (config.LATE_RISE_CUT,)):
        snaps.append((datetime.fromisoformat(ref or taken), ref or taken, elo))
    tol = config.LATE_RISE_TOL_DAYS
    rows = [LateRow(d) for d in config.LATE_RISE_DAYS]
    by_days = {r.days: r for r in rows}
    for s in ended:
        best: dict[float, tuple] = {}
        for dt, at, elo in snaps:
            before = (s.end_at - dt).total_seconds() / 86400
            if before <= 0:
                continue
            row = min(config.LATE_RISE_DAYS, key=lambda d: (abs(before - d), d))
            gap = abs(before - row)
            if gap > tol:
                continue
            if row not in best or (gap, before) < best[row][:2]:
                best[row] = (gap, before, at, elo)
        for row, (_gap, before, at, elo) in best.items():
            by_days[row].cells[s.no] = LateCell(finals[s.no][config.LATE_RISE_CUT] - elo, before, at)
        if best:
            out.seasons.append(s)
    if out.seasons:
        out.rows = rows
    return out


# ── N23 상대 순위 구간(2.9.1 · 43단계) — 내 경기 × rank.db match_opp_rank ──────────────────────────────

def opp_rank_rows(conn: sqlite3.Connection, my_ouid: str) -> dict[str, tuple[int | None, int | None]]:
    """내 계정 경기의 {match_id: (순위 구간 상한 | None, 점수 격차 칸 | None)} — None = 모름. 줄이 있다 = 채워 봤다(M2)."""
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT match_id, rank_band, gap_band FROM match_opp_rank WHERE my_ouid = ?", (my_ouid,))}


@dataclass(frozen=True)
class OppScore:
    elo: float | None
    rank: int
    at: str                            # 그 스냅숏의 데이터 시각(ISO)


def opp_scores(conn: sqlite3.Connection, matches) -> dict[str, OppScore]:
    """57 K3 — 경기 시각에 가장 가까운 스냅숏(같은 시즌 · 원본이 남은 14일 · ±OPP_SNAP_WINDOW_H — N23 과 같은 짝짓기)의
    상대 점수·순위. matches = [(match_id, 경기 시각, 상대 닉네임)]. **저장하지 않는다** — 원본이 지워지면 같이 사라진다(안내 9 와 안 부딪힘).
    1만 위 밖·닉네임이 바뀐 상대·가까운 스냅숏이 없는 경기는 빠진다. 관문·내 계정 판정은 부르는 쪽(EloLoader)."""
    got = rankcollect.season_raw_snaps(conn)
    if got is None or not got[1]:
        return {}
    boundary, snaps = got
    by_snap: dict[int, list] = {}
    for mid, when, nick in matches:
        if when is None or not nick or when.isoformat()[:10] < boundary:
            continue
        snap = rankcollect._opp_snap_for(snaps, when)
        if snap is not None:
            by_snap.setdefault(snap[0], []).append((mid, nick))
    at_of = {s[0]: s[1].isoformat(timespec="minutes") for s in snaps}
    out: dict[str, OppScore] = {}
    for sid, wanted in by_snap.items():
        people = {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT nickname, rank, elo FROM snapshot_rows WHERE snapshot_id = ?", (sid,))}
        for mid, nick in wanted:
            got = people.get(nick)
            if got is not None:
                out[mid] = OppScore(got[1], got[0], at_of[sid])
    return out


def bin_of_value(bins: list, value) -> int | None:
    """구단가치 → 칸 번호(value_bins 의 bins 순서 — _value_bins 와 같은 bisect) · 모르면 None. 57 K1 상대 구단가치 필터."""
    if value is None or not bins:
        return None
    return bisect.bisect_right([b.lo for b in bins[1:]], value)


def opp_rank_label(band: int) -> str:
    """순위 구간 이름 — OPP_RANK_BANDS 의 앞 구간 끝 다음부터 이 구간 끝까지."""
    bands = config.OPP_RANK_BANDS
    i = bands.index(band)
    lo = 1 if i == 0 else bands[i - 1] + 1
    return f"{lo:,}~{band:,}위"


def opp_gap_label(i: int) -> str:
    """점수 격차(상대 − 나) 칸 이름 — 음수 = 상대가 약함."""
    e = config.OPP_GAP_EDGES
    if i <= 0:
        return f"{e[0]:+d} 미만 (상대가 훨씬 약함)"
    if i >= len(e):
        return f"{e[-1]:+d} 이상 (상대가 훨씬 강함)"
    return f"{e[i - 1]:+d} ~ {e[i]:+d}"


@dataclass
class OppBand(models.RateMixin):
    label: str
    win: int = 0
    draw: int = 0
    lose: int = 0
    mixed: bool | None = None       # 표 전체가 같은 식(묶음마다 한 번 — models.is_mixed)

    @property
    def games(self) -> int:
        return self.win + self.draw + self.lose


@dataclass
class OppRank:
    games: int = 0                  # 줄이 있는 내 경기 중 승·무·패로 끝난 판(분모)
    known: int = 0                  # 그중 상대 순위를 안 판(1만 위 안)
    gap_known: int = 0              # 그중 점수 격차까지 안 판(내 점수도 1만 위 안)
    mixed: bool = False
    by_rank: list = field(default_factory=list)     # OppBand — OPP_RANK_BANDS 순서, 판 없는 구간도 둔다
    by_gap: list = field(default_factory=list)      # OppBand — 격차 칸 순서

    @property
    def unknown(self) -> int:
        return self.games - self.known


def opp_rank_table(details: list, ouid: str, rows: dict) -> OppRank:
    """내 경기를 상대 순위 구간별·점수 격차 칸별로 가른 전적. rows 에 줄이 없는 경기(아직 안 채움·시즌 넘김)는 분모에도 안 넣는다.
    승률 식은 표 전체가 하나(A6) — 두 표가 같은 경기 집합이 아니어도(격차는 내 점수를 알 때만) 식은 같게."""
    out = OppRank()
    out.by_rank = [OppBand(opp_rank_label(b)) for b in config.OPP_RANK_BANDS]
    out.by_gap = [OppBand(opp_gap_label(i)) for i in range(len(config.OPP_GAP_EDGES) + 1)]
    picked = []
    for d in details:
        got = rows.get(d.get("matchId"))
        if got is None:
            continue
        m = models.parse_match(d, ouid)
        if m is None or not any(k in m.result for k in "승무패"):
            continue
        picked.append((m, got))
    out.mixed = models.is_mixed(m.draw_possible for m, _ in picked)
    for band in out.by_rank + out.by_gap:
        band.mixed = out.mixed
    for m, (rank_band, gap_band) in picked:
        out.games += 1
        field_ = "win" if "승" in m.result else "draw" if "무" in m.result else "lose"
        if rank_band in config.OPP_RANK_BANDS:
            out.known += 1
            b = out.by_rank[config.OPP_RANK_BANDS.index(rank_band)]
            setattr(b, field_, getattr(b, field_) + 1)
        if gap_band is not None and 0 <= gap_band < len(out.by_gap):
            out.gap_known += 1
            b = out.by_gap[gap_band]
            setattr(b, field_, getattr(b, field_) + 1)
    return out


# ── 55 구단 머리 줄(H2·H3·H4·H5·H6)·낙폭(R2) — 남들 값만(J4) ─────────────────────────────────────────
# 내 값과의 등수는 화면이 bisect 로 낸다(EloLoader 엔 경기가 없다 · 1회차 [상]3). 내 줄(my_sn)은 남들 목록에서 뺀다 —
# 스냅숏의 내 값과 검색 때 값이 달라 나를 두 번 센다(1회차 [중]). 시즌 판정은 사람별 처리(person_season) 하나.

@dataclass
class ClubHead:
    season_start: str | None = None          # 사람별 처리가 아는 시즌 시작일(없으면 시즌표를 모름 → 비교는 숨김)
    snap_at: str | None = None               # 마지막 스냅숏 데이터 시각
    cut: float | None = None                 # 지금 HEAD_TOP_CUT 위 점수(H2)
    values: list = field(default_factory=list)     # 마지막 스냅숏 구단가치(내 줄 뺌 · 오름차순 · H3)
    my_value: int | None = None              # 마지막 스냅숏의 내 구단가치(검색 때 값이 없을 때)
    fc_lo: list = field(default_factory=list)      # 시즌 FC 하한·상한(내 줄 뺌 · 오름차순 · H6)
    fc_hi: list = field(default_factory=list)
    fc_hidden: bool = True                   # U9 — 이 시즌 FC 수집이 늦게 시작됐다(또는 시즌 시작을 모름)
    me_in_fc: bool = False                   # 이 시즌 1만 위 안에서 본 적이 있나
    me_known: bool = False                   # 내 프로필 번호를 아나 — 모르면 "1만 위 밖" 이 아니라 모름(내 줄도 못 뺐다)
    peak: float | None = None                # 내 elo_season 최고점·그때(H4 — 검색 기록과 둘 중 높은 쪽은 화면이)
    peak_at: str | None = None
    champ_median: float | None = None        # 남들 첫 챔스 판수 중앙값(H5)
    champ_n: int = 0
    champ_hidden: bool = True                # U7 — 이 시즌 사람별 처리가 늦게 시작됐다
    peaks_dd: list = field(default_factory=list)   # (시즌 최고점, 최대 낙폭) 내 줄 뺌 · 최고점 오름차순(R2)


def _late_start(start: str | None, first_at: str | None) -> bool:
    """그 시즌 기록이 시즌 시작 N12_START_DAYS 넘어 시작됐나 — 시작을 모르면 참(3회차 [중] — 엄밀한 쪽)."""
    if not start or not first_at:
        return True
    return datetime.fromisoformat(first_at) > datetime.fromisoformat(start) + timedelta(days=config.N12_START_DAYS)


def club_head(conn: sqlite3.Connection, my_sn: int | None) -> ClubHead | None:
    """머리 줄의 남들 값 — 읽기만. 사람별 처리가 한 번도 안 돈 DB(수집 꺼짐·동의 전)면 스냅숏 값만 채운다. 표 없음(옛 DB)은 None."""
    try:
        out = ClubHead(me_known=my_sn is not None)
        st = rankcollect.get_state(conn)
        ps = rankcollect._json_state(st, "person_season") or {}
        season_at, out.season_start = ps.get("at"), ps.get("start")
        snap, rows = _last_raw(conn)
        if snap is not None:
            out.snap_at = snap["dt"]
            out.cut = rankcollect.cut_elo(conn, snap["id"]).get(config.HEAD_TOP_CUT)
            mine = rows.pop(my_sn, None) if my_sn is not None else None
            out.my_value = mine.value if mine is not None else None
            out.values = sorted(r.value for r in rows.values() if r.value is not None)
        if not season_at:
            return out
        fc = conn.execute("SELECT profile_sn, fc_lo, fc_hi FROM fc_season WHERE season_at = ?", (season_at,)).fetchall()
        out.me_in_fc = any(r[0] == my_sn for r in fc)
        out.fc_lo = sorted(r[1] for r in fc if r[0] != my_sn)
        out.fc_hi = sorted(r[2] for r in fc if r[0] != my_sn)
        out.fc_hidden = _late_start(out.season_start, st.get(rankcollect.FC_STARTED + season_at))
        pairs = []
        for sn, peak, peak_at, dd in conn.execute(
                "SELECT profile_sn, peak, peak_at, max_dd FROM elo_season WHERE season_at = ?", (season_at,)):
            if sn == my_sn:
                out.peak, out.peak_at = peak, peak_at
            elif peak is not None and dd is not None:
                pairs.append((peak, dd))
        out.peaks_dd = sorted(pairs)
        games = [r[0] for r in conn.execute("SELECT games FROM champ_first WHERE season_at = ?", (season_at,))]
        out.champ_n, out.champ_median = len(games), _median(games)
        out.champ_hidden = _late_start(out.season_start, season_at)
        return out
    except sqlite3.Error:
        return None


# ── 67 R5 챔피언스 달성 판수 — club_head(H5)와 같은 행 · 같은 숨김 ─────────────────────────────────────

@dataclass
class ChampGames:
    state: str = "ok"                        # ok · no_season(사람별 처리 전) · no_table(옛 rank.db)
    season_start: str | None = None
    n: int = 0
    p10: float | None = None                 # 빠른 10%(판수가 적은 쪽)
    p50: float | None = None                 # club_head.champ_median 과 같은 값(같은 행 · 같은 _median)
    p90: float | None = None
    hist: list = field(default_factory=list)       # [(칸 아래 판수, 사람 수)] — 마지막 칸은 R5_HIST_MAX 이상 전부
    by_value: list = field(default_factory=list)   # [(ValueBin | None, 사람 수, 판수 중앙값 | None)] — value_bins 칸 순서 + 모름
    hidden: bool = True                      # 이 시즌 사람별 처리가 늦게 시작됐다(club_head.champ_hidden 과 같은 판정)


def champ_games(conn: sqlite3.Connection) -> ChampGames:
    """첫 챔스(챔피언스 이상)까지 판수 분포. 행 집합은 club_head 와 같다(champ_first 그 시즌 전부 · 사람 단위로 거르지
    않는다 — 늦게 잡힌 사람은 느린 쪽이라 거르면 오히려 빨라 보인다 · 67 1회차 [상] 1). 시즌은 club_head 처럼 안에서
    person_season 으로(화면이 다른 시즌을 넘겨 둘이 갈리지 않게). 캐시 안 함 — 사람별 표를 읽는다(reward_board 와 같은 까닭).
    구단가치 칸은 champ_first.team_value(챔스에 닿은 때 값)를 마지막 스냅숏 칸 경계(value_bins)에 넣는다."""
    out = ChampGames()
    try:
        st = rankcollect.get_state(conn)
        ps = rankcollect._json_state(st, "person_season") or {}
        season_at, out.season_start = ps.get("at"), ps.get("start")
        if not season_at:
            out.state = "no_season"
            return out
        got = conn.execute("SELECT games, team_value FROM champ_first WHERE season_at = ?", (season_at,)).fetchall()
    except sqlite3.Error as e:
        if "no such table" not in str(e):
            raise
        out.state = "no_table"
        return out
    out.hidden = _late_start(out.season_start, season_at)
    games = sorted(g for g, _v in got if g is not None)
    out.n, out.p50 = len(got), _median(g for g, _v in got)
    if games:
        out.p10, out.p90 = _pct(games, 0.1), _pct(games, 0.9)
        w, top = config.R5_HIST_BIN, config.R5_HIST_MAX
        cells: dict[int, int] = {}
        for g in games:
            lo = min(g // w * w, top)
            cells[lo] = cells.get(lo, 0) + 1
        out.hist = [(lo, cells.get(lo, 0)) for lo in range(min(games[0] // w * w, top), min(games[-1] // w * w, top) + 1, w)]
    bins = value_bins(conn).bins
    per: list[list] = [[] for _ in range(len(bins) + 1)]
    for g, v in got:
        if g is None:
            continue
        i = bin_of_value(bins, v)
        per[len(bins) if i is None else i].append(g)
    out.by_value = [(b, len(per[i]), _median(per[i])) for i, b in enumerate(bins)]
    if per[-1]:
        out.by_value.append((None, len(per[-1]), _median(per[-1])))
    return out


def dd_band(peaks_dd: list, peak: float | None) -> tuple[float, int] | None:
    """내 시즌 최고점 ± R2_BAND 안 사람들의 최대 낙폭 중앙값과 사람 수(R2) — R2_BAND_MIN 미만이면 None."""
    if peak is None or not peaks_dd:
        return None
    keys = [p for p, _ in peaks_dd]
    lo = bisect.bisect_left(keys, peak - config.R2_BAND)
    hi = bisect.bisect_right(keys, peak + config.R2_BAND)
    if hi - lo < config.R2_BAND_MIN:
        return None
    return statistics.median(dd for _, dd in peaks_dd[lo:hi]), hi - lo


def rank_of(sorted_vals: list, mine: float) -> int:
    """오름차순 목록에서 나보다 큰 사람 수 + 1(같으면 같은 등수)."""
    return len(sorted_vals) - bisect.bisect_right(sorted_vals, mine) + 1


def fc_rank_range(head: ClubHead, my_fc: int) -> tuple[int, int, int]:
    """시즌 FC 등수 범위(U6) — (가장 좋은 등수, 가장 나쁜 등수, 분모). 남들 하한이 나보다 큰 사람은 확실히 위,
    상한이 나보다 큰 사람은 위일 수 있다. 분모 = 이 시즌 본 사람 + 나."""
    return rank_of(head.fc_lo, my_fc), rank_of(head.fc_hi, my_fc), len(head.fc_hi) + 1


# ── 57 K7 상위 랭커 카드 · K11 보상판 — 읽기만 ─────────────────────────────────────────────────

@dataclass
class TopCard:
    rank: int
    nickname: str
    elo: float | None
    games_per_day: float | None        # 원본 14일 안 처음 본 스냅숏 → 마지막 스냅숏의 (승+무+패) 증가 ÷ 날 수(한 번만 봤으면 None)
    fc_lo: float | None                # 하루 FC 하한·상한 = 시즌 FC 범위 ÷ 시즌 시작부터 날 수(사람별 관문 밖·늦게 시작한 시즌은 None)
    fc_hi: float | None
    win_pct: float | None              # 시즌 승÷전체 %(앱 규칙)
    ref_time: str                      # 마지막 스냅숏 데이터 시각
    win: int = 0                       # 시즌 승·무·패(막대 — widgets.WdlBar)
    draw: int = 0
    lose: int = 0
    formation: str = ""                # 67 R9 랭킹 줄 꼴 — 마지막 스냅숏 그대로(새 요청 0)
    team_color: str = ""
    value: float | None = None         # 구단가치
    sn: int | None = None              # 프로필 번호(122 — 1~3위 카드의 스쿼드 OVR 을 squadcmp 결과에서 찾는다 · 화면에 안 낸다)


def top3(conn: sqlite3.Connection, person: bool = False) -> list[TopCard]:
    """마지막 원본 스냅숏 1~K7_TOP_N 위. person = 사람별 표(fc_season)를 읽어도 되나(안내 6 관문 — 화면이 판정).
    닉네임은 원본 스냅숏(14일)에서만 — [랭킹 추이] 가 이미 보여 주는 범위. 캐시하지 않는다(K11 과 같은 까닭 — 사람별 처리는
    스냅숏 커밋 뒤에 돌고 동의 철회로 지워지는데, 캐시 키(스냅숏 목록)는 둘 다 못 본다 · 57 ② 리뷰 [중] · 이 PC 첫 계산 42ms)."""
    raw = _season_raw(conn)
    if not raw:
        return []
    last = raw[-1]
    rows = _rows(conn, last["id"])
    top = sorted((r for r in rows.values() if r.rank is not None and r.rank <= config.K7_TOP_N), key=lambda r: r.rank)
    if not top:
        return []
    fc: dict[int, tuple[int, int]] = {}
    fc_days = None
    if person:
        try:
            st = rankcollect.get_state(conn)
            ps = rankcollect._json_state(st, "person_season") or {}
            season_at, start = ps.get("at"), ps.get("start")
            if season_at and start and not _late_start(start, st.get(rankcollect.FC_STARTED + season_at)):
                fc_days = (datetime.fromisoformat(last["dt"]) - datetime.fromisoformat(start)).total_seconds() / 86400
                fc = {sn: (lo, hi) for sn, lo, hi in conn.execute(
                    "SELECT profile_sn, fc_lo, fc_hi FROM fc_season WHERE season_at = ?", (season_at,))}
        except sqlite3.Error:
            fc = {}
    firsts: dict[int, tuple[str, int]] = {}
    want = [r.sn for r in top]
    for s in raw[:-1]:
        q = f"SELECT profile_sn, win, draw, lose FROM snapshot_rows WHERE snapshot_id = ? AND profile_sn IN ({','.join('?' * len(want))})"
        for sn, w, d, lose in conn.execute(q, (s["id"], *want)):
            firsts.setdefault(sn, (s["dt"], (w or 0) + (d or 0) + (lose or 0)))
    out = []
    for r in top:
        games = (r.win or 0) + (r.draw or 0) + (r.lose or 0)
        per_day = None
        if r.sn in firsts:
            at0, g0 = firsts[r.sn]
            days = _hours(at0, last["dt"]) / 24
            if days > 0 and games >= g0:
                per_day = (games - g0) / days
        lo = hi = None
        if r.sn in fc and fc_days and fc_days > 0:
            lo, hi = fc[r.sn][0] / fc_days, fc[r.sn][1] / fc_days
        out.append(TopCard(r.rank, r.nick or "", r.elo, per_day, lo, hi,
                           r.win * 100 / games if games and r.win is not None else None, last["dt"],
                           r.win or 0, r.draw or 0, r.lose or 0, r.formation or "", r.color or "", r.value, r.sn))
    return out


@dataclass
class RewardBand:
    label: str
    users: int = 0
    median: float | None = None        # 사람마다 100판당 범위의 가운데 값 → 그 중앙값(인원 K11_MIN_PER_BAND 미만이면 None)
    lo: float | None = None            # 같은 사람들의 하한·상한 중앙값(범위 폭을 같이 보이려고)
    hi: float | None = None
    bin: ValueBin | None = None        # 구단가치 칸이면 그 칸 — 이름은 화면이 다른 구단가치 표와 같은 글로 붙인다


@dataclass
class RewardBoard:
    state: str = "ok"                  # ok · no_season(사람별 처리 전) · hidden(늦게 시작한 시즌) · no_table(옛 rank.db) · empty
    season_start: str | None = None
    snap_at: str | None = None
    users: int = 0                     # 대상(g_lo ≥ K11_MIN_GAMES · 시즌 처음부터 본 사람)
    seen: int = 0                      # 판수를 아는 사람 전부
    late: int = 0                      # 그중 시즌 중간에 처음 잡혀 뺀 사람
    overall: RewardBand | None = None
    by_rank: list = field(default_factory=list)      # RewardBand — OPP_RANK_BANDS 순서 · 마지막 스냅숏에 없는 사람은 "1만 위 밖·모름"
    by_value: list = field(default_factory=list)     # RewardBand — value_bins 칸 순서 + 모름
    by_team_color: list = field(default_factory=list)   # RewardBand(label = teamcolor.label(이름, None)) — 67 R6 · 인원 내림차순


def _reward_band(label: str, spans: list[tuple[float, float]]) -> RewardBand:
    b = RewardBand(label, len(spans))
    if len(spans) >= config.K11_MIN_PER_BAND:
        b.median = statistics.median((lo + hi) / 2 for lo, hi in spans)
        b.lo = statistics.median(lo for lo, _ in spans)
        b.hi = statistics.median(hi for _, hi in spans)
    return b


def reward_board(conn: sqlite3.Connection) -> RewardBoard:
    """100판당 보상(57 K11 · U8 — 구간별 중앙값만, 사람 줄·닉네임 없음). 사람마다 범위 = [fc_lo ÷ g_hi, fc_hi ÷ g_lo] × 100.
    대상 = g_lo ≥ K11_MIN_GAMES. 숨김 = FC_STARTED·FCG_STARTED 중 늦은 쪽이 시즌 시작 N12_START_DAYS 넘어(3판 G3 — 판수가 늦게
    시작한 사람의 100판당이 부푼다). 관문(안내 13 · read_fc_games_allowed)은 화면이 본다.
    캐시하지 않는다 — 캐시 키(스냅숏 목록)는 동의 철회·지우기로 fc_games 가 비는 것을 못 본다."""
    out = RewardBoard()
    try:
        st = rankcollect.get_state(conn)
        ps = rankcollect._json_state(st, "person_season") or {}
        season_at, out.season_start = ps.get("at"), ps.get("start")
        if not season_at:
            out.state = "no_season"
            return out
        firsts = [st.get(rankcollect.FC_STARTED + season_at), st.get(rankcollect.FCG_STARTED + season_at)]
        late = None if None in firsts else max(firsts)
        if _late_start(out.season_start, late):
            out.state = "hidden"
            return out
        got = conn.execute("SELECT f.profile_sn, f.fc_lo, f.fc_hi, g.g_lo, g.g_hi,"
                           " MAX(f.first_seen_late, g.first_seen_late) FROM fc_season f JOIN fc_games g"
                           " ON g.season_at = f.season_at AND g.profile_sn = f.profile_sn WHERE f.season_at = ?",
                           (season_at,)).fetchall()
    except sqlite3.Error as e:
        if "no such table" not in str(e):
            raise           # 잠김·손상은 "옛 버전" 이 아니다. 화면(_rank_read)이 None(못 읽음)으로 받는다
        out.state = "no_table"
        return out
    out.seen = len(got)
    # 시즌 중간에 처음 잡힌 사람(first_seen_late)은 뺀다 — 처음 넣을 때 fc_hi 는 시즌 전체 승리 × 최대 보상인데 g_lo 는
    # 그 뒤 챔스 판수뿐이라 fc_hi ÷ g_lo 가 부푼다(57 ② 리뷰 [상] — 시즌 단위 숨김 G3 로는 못 막는 사람 단위 늦음)
    out.late = sum(1 for r in got if r[5])
    got = [r[:5] for r in got if not r[5]]
    spans = {sn: (fl * 100 / gh, fh * 100 / gl) for sn, fl, fh, gl, gh in got if gl >= config.K11_MIN_GAMES}
    out.users = len(spans)
    if not spans:
        out.state = "empty"
        return out
    out.overall = _reward_band("전체", list(spans.values()))
    snap, rows = _last_raw(conn)
    out.snap_at = snap["dt"] if snap else None
    by_rank: dict = {b: [] for b in config.OPP_RANK_BANDS}
    by_rank[None] = []
    for sn, sp in spans.items():
        r = rows.get(sn)
        band = next((b for b in config.OPP_RANK_BANDS if r is not None and r.rank is not None and r.rank <= b), None)
        by_rank[band].append(sp)
    out.by_rank = [_reward_band(opp_rank_label(b), by_rank[b]) for b in config.OPP_RANK_BANDS]
    out.by_rank.append(_reward_band("1만 위 밖·모름", by_rank[None]))
    bins = value_bins(conn).bins
    cells: list[list] = [[] for _ in range(len(bins) + 1)]
    for sn, sp in spans.items():
        r = rows.get(sn)
        i = bin_of_value(bins, r.value if r is not None else None)
        cells[len(bins) if i is None else i].append(sp)
    for i, b in enumerate(bins):
        band = _reward_band("", cells[i])
        band.bin = b
        out.by_value.append(band)
    out.by_value.append(_reward_band("모름", cells[-1]))
    # 67 R6 — 마지막 스냅숏 팀컬러별(빈 이름·"-"·마지막 스냅숏에 없는 사람은 뺀다 · 인원 하한은 구간 칸과 같은 K11_MIN_PER_BAND)
    by_tc: dict[str, list] = {}
    for sn, sp in spans.items():
        r = rows.get(sn)
        name = (r.color or "").strip() if r is not None else ""
        if name not in ("", "-"):
            by_tc.setdefault(name, []).append(sp)
    out.by_team_color = sorted((_reward_band(teamcolor.label(name, None), sps) for name, sps in by_tc.items()),
                               key=lambda b: (-b.users, b.label))
    return out


# ── 110 R1 비슷한 랭커 — 같은 포메이션 · 같은 팀컬러 두 목록 ─────────────────────────────────────────
# 산출 기준 화면은 두 목록이다(11-15 확인): 교집합이 아니라 줄마다 따로 순위순으로 보이고 본인은 빠진다. 유사도 점수는 없다.

def snapshot_formation(app_text: str | None) -> str:
    """앱 포메이션 표기(5칸 줄 수 "4-1-2-3-0")를 홈페이지(스냅숏) 표기("4-1-2-3")로. 0 인 칸을 빼면 같다
    (11-15 실측: 개발 PC 경기 수집의 마지막 선발 대 스냅숏 9,447명 중 97.2% 같음 · 어긋난 사람은 경기 뒤 포메이션을 바꾼 사람).
    대응표는 두지 않는다. 비었거나 모두 0 이면 "" — 스냅숏의 "-"(포메이션을 못 읽은 사람)와도 절대 같아지지 않는다."""
    parts = [g for g in (app_text or "").split("-") if g and g != "0"]
    return "-".join(parts)


@dataclass
class StepTable:
    """팀컬러 단계표(fifa.db teamcolor_meta·teamcolor_steps) — 작업 스레드가 읽어 넘긴 값. 화면 스레드는 fifa.db 를 안 연다.
    by_key (이름, 엠블럼) → 단계마다 필요한 인원(오름차순) · by_name 은 이름이 하나뿐인 팀컬러만 · labels 는 겹치지 않는 라벨 → 엠블럼."""
    by_key: dict = field(default_factory=dict)
    by_name: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)

    def thresholds(self, name: str, emblem: str = "") -> tuple | None:
        """그 팀컬러의 단계별 필요 인원 — 모르면 None(캐시에 없는 팀컬러 · 이름이 겹치는데 엠블럼을 모름)."""
        got = self.by_key.get((name, emblem or "")) if emblem else None
        return got if got is not None else self.by_name.get(name)


def step_table(meta: list[dict], steps: list[tuple]) -> StepTable:
    """meta: [{id, name, emblem}] · steps: [(id, 단계, 필요 인원)] — 인원을 모르는(None) 단계는 뺀다."""
    need: dict[int, list] = {}
    for tid, step, members in steps:
        if isinstance(members, int):
            need.setdefault(tid, []).append((step, members))
    out = StepTable()
    names: dict[str, list] = {}
    labels: dict[str, set] = {}
    for m in meta:
        th = tuple(n for _s, n in sorted(need.get(m["id"], ())))
        if not th:
            continue   # 단계표가 없는 팀컬러 — 모르는 것으로 둔다(거르지 않고 넣는다 · U11)
        emblem = m.get("emblem") or ""
        out.by_key[(m["name"], emblem)] = th
        names.setdefault(m["name"], []).append(th)
        labels.setdefault(teamcolor.label(m["name"], emblem), set()).add(emblem)
    out.by_name = {n: v[0] for n, v in names.items() if len(v) == 1}
    out.labels = {lb: next(iter(e)) for lb, e in labels.items() if len(e) == 1 and next(iter(e))}
    return out


def step_reached(thresholds: tuple, count: int | None) -> int:
    """그 인원이 켠 단계 — 필요 인원 이상인 단계의 개수(0 = 1단계도 못 켬)."""
    if count is None:
        return 0
    return sum(1 for n in thresholds if n <= count)


def my_emblem(conn: sqlite3.Connection | None, my_sn: int | None, label: str | None, table: StepTable | None) -> str:
    """내 팀컬러 엠블럼 — 출처 셋을 이 순서로(3회차 [중]7): ① 마지막 원본의 내 행 snapshot_emblems ② 내 팀컬러 라벨로 찾은 팀컬러 목록 엠블럼
    ③ 없음(""). 1만 위 밖이면 ①이 없다. ""이면 겹치는 이름도 엠블럼으로 거르지 않는다."""
    if conn is not None and my_sn is not None:
        raw = _season_raw(conn)
        if raw:
            hit = conn.execute("SELECT emblem FROM snapshot_emblems WHERE snapshot_id = ? AND profile_sn = ?",
                               (raw[-1]["id"], my_sn)).fetchone()
            if hit and hit[0]:
                return hit[0]
    if table is not None and label:
        return table.labels.get(label, "")
    return ""


@dataclass(frozen=True)
class SimRow:
    rank: int
    sn: int
    nick: str
    elo: float | None
    value: int | None
    color: str
    color_count: int | None
    formation: str
    step: int | None            # 켠 단계 — 단계표에 없는 팀컬러면 None


@dataclass
class Similar:
    at: str | None = None                # 원본 스냅숏 데이터 시각 — None 이면 원본이 없다(14일 보관 밖 · 수집 꺼짐)
    formation: str = ""                  # 내 포메이션(홈페이지 표기) — 비면 포메이션 목록은 비어 있다
    color: str = ""
    emblem: str = ""
    same_formation: list = field(default_factory=list)   # [SimRow] 순위순 · 최대 R1_SHOW
    same_color: list = field(default_factory=list)
    n_formation: int = 0                 # 자른 뒤가 아니라 조건에 맞는 전체 인원
    n_color: int = 0
    no_steps: bool = False               # 내 팀컬러의 단계표가 캐시에 없어 단계 조건을 못 걸었다(U11 — 같은 팀컬러 전부)


def similar_rankers(conn: sqlite3.Connection | None, table: StepTable | None, formation: str | None, color: str | None,
                    emblem: str = "", *, me_sn: int | None = None, me_nick: str | None = None,
                    show: int | None = None) -> Similar:
    """나와 같은 포메이션 랭커 · 내 팀컬러를 R1_MIN_STEP 단계 이상 켠 랭커 — 마지막 원본 1만 명에서 각각 순위순으로(교집합 아님).
    formation 은 앱 표기를 줘도 된다(snapshot_formation 을 거친다 · 스냅숏의 "-" 는 어디에도 안 같다). 팀컬러는 스냅숏 대표 팀컬러(team_color)가 같은
    사람이고, 이름이 겹치는 팀컬러(config.TEAMCOLOR_DUP_NAMES)는 내 엠블럼을 알면 엠블럼도 같아야 한다. 단계는 인원(color_count)을 단계표로 바꿔
    잰다 — 단계표에 없는 팀컬러(캐시 없음)는 거르지 않고 넣는다(U11). 나는 뺀다(프로필 번호 · 없으면 닉네임)."""
    show = config.R1_SHOW if show is None else show   # 호출 때 읽는다. 정의 때 박으면 설정을 바꿔도 안 따라온다
    out = Similar(formation=snapshot_formation(formation), color=color or "", emblem=emblem or "")
    if conn is None:
        return out
    raw = _season_raw(conn)
    if not raw:
        return out
    snap = raw[-1]
    out.at = snap["dt"]
    table = table or StepTable()
    mine_th = table.thresholds(out.color, out.emblem) if out.color else None
    out.no_steps = bool(out.color) and mine_th is None
    dup = out.color in config.TEAMCOLOR_DUP_NAMES
    fm, tc = [], []
    for sn, rank, nick, value, elo, color_, count, form, em in conn.execute(
            "SELECT r.profile_sn, r.rank, r.nickname, r.team_value, r.elo, r.team_color, r.color_count, r.formation, e.emblem"
            " FROM snapshot_rows r LEFT JOIN snapshot_emblems e ON e.snapshot_id = r.snapshot_id AND e.profile_sn = r.profile_sn"
            " WHERE r.snapshot_id = ?", (snap["id"],)):
        if (me_sn is not None and sn == me_sn) or (me_sn is None and me_nick and nick == me_nick):
            continue
        th = table.thresholds(color_ or "", em or "") if color_ else None
        row = SimRow(rank, sn, nick, elo, value, color_ or "", count, form or "",
                     step_reached(th, count) if th is not None else None)
        if out.formation and row.formation == out.formation:
            fm.append(row)
        if out.color and color_ == out.color and not (dup and out.emblem and em != out.emblem):
            if row.step is None or row.step >= config.R1_MIN_STEP:
                tc.append(row)
    fm.sort(key=lambda r: r.rank)
    tc.sort(key=lambda r: r.rank)
    out.n_formation, out.n_color = len(fm), len(tc)
    out.same_formation, out.same_color = fm[:show], tc[:show]
    return out
