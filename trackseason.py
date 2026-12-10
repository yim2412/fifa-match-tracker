"""따라가기 1시간 기록(137)의 시즌 가르기 — DONE.md "## 3.20.1" 아래 "### 12-02" 절 7판 R17 이 정본.

1시간 기록은 rank.db 스냅숏(랭킹 수집 토글)을 보지 않고 **자기 기록만으로** 시즌을 가른다(R10). 줄마다 `season_from`
(그 시즌을 연 넥슨 기준 시각)을 달고, 화면은 그 값으로 시즌을 나눈다.

| 길 | 규칙 |
|---|---|
| ① 신호 `decide` | 1000위 쪽(`TRACK_SIG_RANK` 이 든 쪽 · 정확히 없으면 가장 가까운 줄) 점수가 지난 신호 × `RANK_SEASON_TOP_DROP` 밑이면 그 기준 시각에 새 시즌. 잠정 없이 바로(4~6회차가 잠정 장치에서 [상] 을 냈다) |
| ② 소급 `backfill` | 시즌표의 끝난 시즌 경계 E(`SEASON_CUTOFF_H` 시)가 가장 늦은 `season_from` 보다 늦고 E 뒤 줄이 있으면, E 뒤 첫 기준 시각으로 그 줄들을 다시 단다. 며칠 늦게 오는 시즌표도 반드시 바로잡는다. E 앞 `TRACK_SEASON_NEAR_H` 안에서 ① 이 먼저 열었으면 같은 경계(M2 — 그 뒤 줄은 실제로 새 시즌 값) |
| ③ 대기 `decide` | 공지된 끝 예정 시각부터 ① 을 볼 때까지는 적지 않는다(옛 값·빈 랭킹). `TRACK_SEASON_WAIT_H` 를 넘기면 같은 시즌으로 적고 ② 에 맡긴다. 신호 쪽을 못 받은 시간은 ③ 이 먼저(적지 않음) |

신호 값은 `trade_state` `track_season_sig` 하나(M3 — 컷 표는 정확한 순위만 적어서 판정에 쓴 줄 값을 따로 둔다).
[기록 지우기] 는 이 키도 지운다(`clear`). 화면 스레드에서 부르지 않는다(작업 스레드의 연결로만).
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

import config

SIG_KEY = "track_season_sig"     # JSON {"ref": 기준 시각, "elo": 신호 점수}


@dataclass
class Decision:
    write: bool                  # 이 기준 시각의 줄을 적는가
    season_from: str | None      # 적을 때 달 값
    reason: str                  # "first" · "same" · "drop" · "wait" · "wait_expired"


def _hours(a: str, b: str) -> float:
    """b − a 시간."""
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600


def end_at(day: str) -> str:
    """시즌표 종료일(ISO 날짜) → 실제 경계 시각(그날 `SEASON_CUTOFF_H` 시)."""
    return f"{str(day)[:10]}T{config.SEASON_CUTOFF_H:02d}:00:00"


def sig_from_rows(rows) -> float | None:
    """신호 쪽의 줄들(`ranker.RankRow`) → `TRACK_SIG_RANK` 에 가장 가까운 줄의 점수. 점수 있는 줄이 없으면 None."""
    best = None
    for r in rows or ():
        if r.rank is None or r.elo is None:
            continue
        d = abs(r.rank - config.TRACK_SIG_RANK)
        if best is None or d < best[0]:
            best = (d, r.elo)
    return best[1] if best else None


def load_sig(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT value FROM trade_state WHERE key = ?", (SIG_KEY,)).fetchone()
    if not row:
        return None
    try:
        v = json.loads(row[0])
        return v if isinstance(v, dict) and v.get("elo") is not None else None
    except (ValueError, TypeError):
        return None


def save_sig(conn: sqlite3.Connection, ref: str, elo: float) -> None:
    conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)",
                 (SIG_KEY, json.dumps({"ref": ref, "elo": elo})))


def latest_from(conn: sqlite3.Connection) -> str | None:
    """두 표에서 가장 늦은 `season_from`(N18 — 계정별이 아니라 전체)."""
    row = conn.execute("SELECT MAX(f) FROM (SELECT MAX(season_from) AS f FROM elo_cut_hourly"
                       " UNION ALL SELECT MAX(season_from) FROM elo_hourly)").fetchone()
    return row[0] if row else None


def decide(prev_sig: dict | None, cur_from: str | None, ref: str, sig_elo: float | None,
           planned_end: str | None) -> Decision:
    """한 기준 시각을 어느 시즌으로 적을지(순수 함수). planned_end = 공지된 이번 시즌 끝 예정 시각(`end_at` 꼴) ·
    추정이면 None(N12 — 이른 추정으로 48시간을 비우지 않게 ③ 창을 두지 않는다)."""
    if cur_from is None:
        return Decision(True, ref, "first")
    dropped = (sig_elo is not None and prev_sig is not None
               and sig_elo < prev_sig["elo"] * config.RANK_SEASON_TOP_DROP)
    if dropped:
        return Decision(True, ref, "drop")
    if planned_end is not None and cur_from < planned_end <= ref:
        if _hours(planned_end, ref) <= config.TRACK_SEASON_WAIT_H:
            return Decision(False, None, "wait")
        return Decision(True, cur_from, "wait_expired")
    return Decision(True, cur_from, "same")


def judge(conn: sqlite3.Connection, ref: str, sig_elo: float | None, planned_end: str | None) -> Decision:
    """`decide` 에 저장된 값을 넣고, 신호를 본 기준 시각이면 신호 값을 갈아 둔다(적지 않는 시간에도 — 다음 비교의 앞 값)."""
    d = decide(load_sig(conn), latest_from(conn), ref, sig_elo, planned_end)
    if sig_elo is not None:
        save_sig(conn, ref, sig_elo)
    return d


def backfill(conn: sqlite3.Connection, ends: list[str]) -> int:
    """② 소급 — `ends` 는 시즌표의 끝난 시즌 종료일(ISO 날짜). 경계 E 를 오름차순으로 차례로(M5). 바꾼 줄 수."""
    changed = 0
    for e in sorted(end_at(d) for d in ends or ()):
        latest = latest_from(conn)
        if latest is None or e <= latest:
            continue
        if _hours(latest, e) <= config.TRACK_SEASON_NEAR_H:
            continue                      # ① 이 경계 직전에 먼저 열었다 — 같은 경계(M2)
        row = conn.execute("SELECT MIN(t) FROM (SELECT MIN(taken_at) AS t FROM elo_cut_hourly WHERE taken_at >= ?"
                           " UNION ALL SELECT MIN(taken_at) FROM elo_hourly WHERE taken_at >= ?)", (e, e)).fetchone()
        first = row[0] if row else None
        if first is None:
            continue
        for table in ("elo_cut_hourly", "elo_hourly"):
            changed += conn.execute(f"UPDATE {table} SET season_from = ? WHERE taken_at >= ?", (first, e)).rowcount
    return changed


def clear(conn: sqlite3.Connection) -> None:
    """[기록 지우기] — 두 표와 신호 키. 트랜잭션은 부르는 쪽이."""
    conn.execute("DELETE FROM elo_hourly")
    conn.execute("DELETE FROM elo_cut_hourly")
    conn.execute("DELETE FROM trade_state WHERE key = ?", (SIG_KEY,))
