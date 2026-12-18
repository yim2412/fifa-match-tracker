"""따라가기 1시간 기록(137 조각 ①)의 받기 — 한 바퀴를 도는 순수 모듈입니다. 정본은 DONE.md "## 3.20.1" 아래 "### 12-02" 절(U5 · R2 · R11 · R17 · 7회차 M).

화면·예약·토글·동의 관문은 조각 ② 의 몫이라 여기에 없습니다. 넥슨 요청 함수는 전부 인자로 받아서(기본값은 `ranker`·`nexon_api`)
가짜로 바꿔 끼울 수 있고, 예외는 올리지 않고 `RunResult.state` 로 돌려줍니다. 화면 스레드에서 부르지 않습니다.

| 길 | 규칙 |
|---|---|
| 확인 `probe` | 정각 뒤 `TRACK_PROBE_FROM_MIN` 분부터 10분 틱마다. 그 시간 몫을 이미 처리했으면 아니오(실패 계정 재시도가 남았으면 예) |
| 기준 시각 | 컷 1쪽의 `ref_time`. `trade_state` `track_hourly_ref` 의 처리한 시각과 같거나 이르면 그 시간은 끝 — 실패한 계정만 한 번 더(그 시간 최대 두 번 · R2 · N5) |
| 쪽 | 신호 쪽(`TRACK_SIG_RANK`)과 `RANK_CUT_RANKS` 쪽. 쪽마다 자기 `ref_time` 이 1쪽과 다르면 그 쪽은 버립니다(R11). 컷은 받은 쪽 안의 정확한 순위만이고 없으면 그 순위는 빈칸 |
| 시즌 | `trackseason.backfill`(소급) → `trackseason.judge`. 적지 않는 시간(`wait`)이면 그 시간 줄을 하나도 안 씁니다 |
| 사람 | 저장된 닉네임으로 검색 → `profile_sn` 이 같으면 기록. 다르면 그때만 오픈API 로 지금 닉네임을 확인해 다시(M6). 저장값이 비면 오픈API 로 확인하고 첫 응답 값을 받아들입니다(M5·N3). 랭킹 밖·기준 시각 없음·1쪽과 다른 기준 시각은 그 계정만 실패(M1·N5) |
| 요청 | 차례로 보내고 사이에 `TRACK_REQ_GAP_S`(M4). 보내기 직전마다 하루 계수 `store.BUDGET_TRACK`(상한 `TRACK_DAILY_CAP` · M2). 요청 시각은 `RunResult.requests` |
| 막힘 | 403·429·Cloudflare → 그 바퀴 끝 + 그날 `track_hourly_block`(`store.card_block_kinds` 에 있어 다른 웹 길도 같이 쉽니다). 이 길 자신은 그날 내내가 아니라 막힌 시각(`BLOCK_AT_KEY`)부터 `TRACK_BLOCK_PAUSE_H` 만 쉽니다(12-18 — 한 시간을 놓치면 되찾을 수 없어서). 다른 웹 길의 막힘이면 그날 쉽니다. 막힘 문구는 `RunResult.detail`. 이어진 날이 `TRAIT_BLOCK_DAYS` 이면 `should_turn_off` — 끄는 쪽(.env 쓰기)은 화면 스레드 몫(N7) |

기록 시각은 컴퓨터 시계가 아니라 데이터센터 기준 시각입니다. 줄은 `INSERT OR IGNORE`(N17 — 같은 시각이 겹쳐도 한 줄).
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

import config
import ranker
import store
import trackseason
import trackshare

REF_KEY = "track_hourly_ref"          # JSON {"ref", "round", "failed", "season_from"} — 처리한 기준 시각(R2)
STATUS_KEY = "track_hourly_status"    # JSON — [정보] 상태 한 줄 재료(M11)
BLOCK_AT_KEY = "track_hourly_block_at"   # 이 길이 마지막으로 막힌 시각(ISO) — 그 뒤 `TRACK_BLOCK_PAUSE_H` 만 쉰다
KIND = store.BUDGET_TRACK
NICK_DAY_PREFIX = "track_nick_day:"   # + ouid — 랭킹 밖 계정의 닉네임 확인을 한 날(하루 한 번 · [기록 지우기] 가 같이 지운다)
MAX_ROUNDS = 2                        # 같은 기준 시각에 실패한 계정을 다시 받는 것까지(R2)

# 실패 사유 — [정보] 상태 줄이 그대로 글로 바꾼다
FAIL_UNRANKED = "unranked"            # 랭킹 밖(1만 위 밖)
FAIL_NO_REF = "no_ref"                # 응답에 기준 시각이 없음(점검·막힘 페이지가 랭킹 밖처럼 보이는 길 · M1)
FAIL_REF_DIFF = "ref_diff"            # 계정 검색의 기준 시각이 1쪽과 다름(N5)
FAIL_SN = "sn_differs"                # 닉네임을 확인해 다시 찾아도 profile_sn 이 저장값과 다름
FAIL_NO_NICK = "no_nick"              # 오픈API 로 닉네임을 못 확인함(키 없음·오류)
FAIL_ERROR = "error"                  # 검색 실패(점검·네트워크 · 구조)
FAIL_CAP = "cap"                      # 하루 상한
FAIL_STOP = "stopped"                 # 막힘·연결 끊김으로 바퀴가 끝나 못 받음


@dataclass
class RunResult:
    state: str = "ok"                 # ok · off · none · blocked · offline · cap · error · no_ref · same · wait · cancelled · idle
    ref: str | None = None            # 이번에 본 1쪽 기준 시각
    wrote: bool = False               # 줄을 적었나(컷이든 사람이든)
    reason: str = ""                  # 시즌 판정 사유(`trackseason.Decision.reason`)
    cuts: int = 0
    ok: int = 0
    total: int = 0
    failed: dict[str, str] = field(default_factory=dict)      # ouid → 사유
    detail: str = ""                 # 막힘 문구(HTTP 상태 코드) — 12-17 막힘은 코드가 안 남아 까닭을 못 갈랐다
    requests: list[tuple[str, str]] = field(default_factory=list)   # (종류, 보낸 시각 ISO) — 강제 종료가 나면 맞대 본다(M4)
    renamed: list[str] = field(default_factory=list)          # 닉네임을 고친 ouid


def _kst_day(now: datetime) -> str:
    return now.date().isoformat()


def load_ref_state(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT value FROM trade_state WHERE key = ?", (REF_KEY,)).fetchone()
    if not row:
        return None
    try:
        v = json.loads(row[0])
        return v if isinstance(v, dict) and v.get("ref") else None
    except (ValueError, TypeError):
        return None


def probe(now: datetime, state: dict | None) -> bool:
    """10분 틱에서 컷 1쪽으로 기준 시각을 볼 때인가(U5 · M7 — `now` 는 부르는 쪽이 준다).
    다음 기준 시각(처리한 것 + 1시간)이 보일 만한 때(그 정각 + `TRACK_PROBE_FROM_MIN` 분)부터 **바뀔 때까지** 틱마다 예.
    그 전에는 실패 재시도가 남았을 때만 예. 처리한 것이 없으면 늘 예.
    매시 50~59분에만 보면 안 된다 — 갱신이 :53~:60 에 붙어(12-08 노트북 실측) :51 틱이 놓치면 한 시간 뒤에 보고,
    그때 넥슨이 다음 시간으로 넘어가 있으면 그 사이 기준 시각 하나를 통째로 건너뛴다(diff 리뷰에서 찾음)."""
    if not state or not state.get("ref"):
        return True
    try:
        due = datetime.fromisoformat(state["ref"]) + timedelta(hours=1, minutes=config.TRACK_PROBE_FROM_MIN)
    except ValueError:
        return True
    if now >= due:
        return True
    return bool(state.get("failed")) and int(state.get("round", 1)) < MAX_ROUNDS


def should_turn_off(conn: sqlite3.Connection, on_at: str) -> bool:
    """켠 날 뒤로 막힌 날이 `TRAIT_BLOCK_DAYS` 번 이어졌나 — 끄는 쪽(.env 쓰기)은 화면 스레드가(N7)."""
    return bool(on_at) and store.card_block_streak(conn, KIND, on_at[:10]) >= config.TRAIT_BLOCK_DAYS


def load_tracked(conn: sqlite3.Connection) -> list[dict]:
    """따라가기 계정 — `elo_track` 줄을 그대로(ouid · nickname · profile_sn)."""
    return [dict(r) for r in conn.execute("SELECT ouid, nickname, profile_sn FROM elo_track ORDER BY added_at, ouid")]


def default_fetch_nickname() -> Callable[[str], str | None] | None:
    """오픈API 로 계정 번호 → 지금 닉네임. 키가 없으면 None(그 길은 없는 것으로 · 저장된 닉네임으로만 검색)."""
    key = config.API_KEY
    if not key or config.KEY_STATE != "ok":
        return None
    import nexon_api
    api = nexon_api.FCOnlineAPI(key)

    def fetch(ouid: str) -> str | None:
        return (api.get_user_basic(ouid) or {}).get("nickname") or None
    return fetch


def _fetch_person(nickname: str):
    """`ranker.fetch_manager_rank` — 단 403·429 는 막힘으로 올린다(그 함수는 `raise_for_status` 라 RankerError 로만 나온다 · M1·M3)."""
    try:
        return ranker.fetch_manager_rank(nickname)
    except ranker.RankerError as e:
        status = getattr(getattr(e.__cause__, "response", None), "status_code", None)
        if status in ranker._BLOCK_STATUS:
            raise ranker.RankBlocked(str(e)) from e
        raise


def _pages() -> tuple[int, list[int]]:
    """(신호 쪽, 받을 쪽 번호들 — 1쪽 포함 · 오름차순). 1쪽은 컷이면서 기준 시각 확인용이다."""
    size = ranker.RANK_PAGE_SIZE
    sig = (config.TRACK_SIG_RANK - 1) // size + 1
    return sig, sorted({(r - 1) // size + 1 for r in config.RANK_CUT_RANKS} | {sig, 1})


class _Stop(Exception):
    def __init__(self, state: str):
        super().__init__(state)
        self.state = state


class _Run:
    """한 바퀴의 요청 도우미 — 계수·간격·시각 기록·막힘 표시를 한곳에서(요청 직전에만 센다)."""

    def __init__(self, conn, day, out, sleep, clock, cancel=lambda: False, now=None):
        self.conn, self.day, self.out, self.sleep, self.clock, self.cancel = conn, day, out, sleep, clock, cancel
        self.now = now
        self.sent = 0

    def call(self, kind: str, fn, *args):
        if self.cancel():
            raise _Stop("cancelled")          # 끄기·지우기·종료 — 요청 직전에만 본다(보낸 요청은 끝까지 · 게임은 멈춤 이유가 아니다 U4)
        if not store.budget_take(self.conn, self.day, KIND, config.TRACK_DAILY_CAP):
            raise _Stop("cap")
        if self.sent:
            self.sleep(config.TRACK_REQ_GAP_S)
            if self.cancel():
                raise _Stop("cancelled")
        self.sent += 1
        self.out.requests.append((kind, self.clock().isoformat(timespec="seconds")))
        try:
            return fn(*args)
        except ranker.RankBlocked as e:
            self.out.detail = str(e)
            store.budget_mark_429(self.conn, self.day, f"{KIND}_block")
            if self.now is not None:
                with self.conn:
                    self.conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)",
                                      (BLOCK_AT_KEY, self.now.isoformat(timespec="seconds")))
            raise _Stop("blocked")
        except ranker.RankOffline:
            raise _Stop("offline")


def run(conn: sqlite3.Connection, tracked: list[dict], now: datetime, *, fetch_rows=None, fetch_person=None,
        fetch_nickname=None, planned_end: str | None = None, ends=(), sleep: Callable[[float], object] = time.sleep,
        clock: Callable[[], datetime] = datetime.now, cancel: Callable[[], bool] = lambda: False) -> RunResult:
    """한 바퀴. `tracked` = [{ouid, nickname, profile_sn}] · `now` = 날짜(하루 계수) 기준 · `ends` = 시즌표의 끝난 시즌 종료일 ·
    `planned_end` = 공지된 이번 시즌 끝 예정 시각(`trackseason.end_at` 꼴). 예외는 올리지 않는다."""
    out = RunResult(total=len(tracked))
    if not config.WEB_DATA:
        out.state = "off"
        return out
    if not tracked:
        out.state = "none"
        return out
    fetch_rows = fetch_rows or ranker.fetch_rank_rows
    fetch_person = fetch_person or _fetch_person
    if fetch_nickname is None:
        fetch_nickname = default_fetch_nickname()
    day = _kst_day(now)
    if _resting(conn, day, now):
        out.state = "blocked"
        return out
    r = _Run(conn, day, out, sleep, clock, cancel, now)
    try:
        return _run(conn, tracked, now, r, out, fetch_rows, fetch_person, fetch_nickname, planned_end, ends)
    except _Stop as e:
        out.state = e.state
    except Exception:  # noqa: BLE001 — 한 바퀴의 어떤 실패도 앱을 죽이지 않는다
        out.state = "error"
    try:
        _save_status(conn, out, now)
        conn.commit()
    except sqlite3.Error:
        pass
    return out


def _resting(conn: sqlite3.Connection, day: str, now: datetime) -> bool:
    """쉬는 중인가 — 다른 웹 길의 막힘은 그날 내내, 이 길의 막힘은 막힌 시각부터 `TRACK_BLOCK_PAUSE_H` 만.
    시각이 없는 옛 막힘 표시는 그날 내내로 본다."""
    own = f"{KIND}_block"
    if store.budget_hit_429(conn, day, tuple(k for k in store.card_block_kinds() if k != own)):
        return True
    if not store.budget_hit_429(conn, day, (own,)):
        return False
    row = conn.execute("SELECT value FROM trade_state WHERE key = ?", (BLOCK_AT_KEY,)).fetchone()
    try:
        at = datetime.fromisoformat(row[0]) if row else None
    except (TypeError, ValueError):
        at = None
    if at is None or _kst_day(at) != day:
        return True
    return now < at + timedelta(hours=config.TRACK_BLOCK_PAUSE_H)


def _run(conn, tracked, now, r, out, fetch_rows, fetch_person, fetch_nickname, planned_end, ends) -> RunResult:
    first = _page(r, fetch_rows, 1)
    if first is None:
        out.state = "error"
        return out
    ref = out.ref = first.ref_time
    if not ref:
        out.state = "no_ref"
        return out
    prev = load_ref_state(conn)
    retry_ids: set[str] | None = None
    if prev and ref < prev["ref"]:
        out.state = "same"
        return out
    if prev and ref == prev["ref"]:
        failed = list(prev.get("failed") or ())
        if not failed or int(prev.get("round", 1)) >= MAX_ROUNDS:
            out.state = "same"
            return out
        retry_ids = set(failed)
        season_from, round_no = prev.get("season_from"), int(prev.get("round", 1)) + 1
    else:
        round_no = 1
    trackseason.backfill(conn, list(ends or ()))
    conn.commit()                     # 다음 요청 직전의 계수(BEGIN IMMEDIATE)가 열린 트랜잭션에 걸리지 않게
    if retry_ids is None:
        cuts = _cuts(r, fetch_rows, first, ref)
        sig_rows = cuts[1]
        dec = trackseason.judge(conn, ref, trackseason.sig_from_rows(sig_rows), planned_end)
        out.reason = dec.reason
        if not dec.write:
            conn.commit()
            _save_ref(conn, ref, round_no, [], None)
            out.state = "wait"
            _save_status(conn, out, now)
            conn.commit()
            return out
        season_from = dec.season_from
        for rank, elo in cuts[0].items():
            conn.execute("INSERT OR IGNORE INTO elo_cut_hourly (taken_at, rank, season_from, elo) VALUES (?, ?, ?, ?)",
                         (ref, rank, season_from, elo))
        out.cuts = len(cuts[0])
        out.wrote = bool(cuts[0])
        conn.commit()
    todo = [t for t in tracked if retry_ids is None or t["ouid"] in retry_ids]
    out.total = len(todo)
    stop: str | None = None
    for t in todo:
        if stop:
            out.failed[t["ouid"]] = FAIL_STOP
            continue
        try:
            why = _person(conn, r, t, ref, season_from, fetch_person, fetch_nickname, out)
        except _Stop as e:
            stop = e.state
            why = FAIL_CAP if e.state == "cap" else FAIL_STOP
        conn.commit()
        if why:
            out.failed[t["ouid"]] = why
        else:
            out.ok += 1
            out.wrote = True
    if stop:
        out.state = stop
    _save_ref(conn, ref, round_no, list(out.failed), season_from)
    _save_status(conn, out, now)
    conn.commit()
    return out


def _page(r: _Run, fetch_rows, page: int):
    """한 쪽 받기. 막힘·끊김·상한은 _Stop, 그 밖의 실패는 None(그 쪽은 빈칸)."""
    try:
        return r.call("page", fetch_rows, page)
    except ranker.RankerError:
        return None


def _cuts(r: _Run, fetch_rows, first, ref: str) -> tuple[dict[int, float], list]:
    """(컷 {순위: 점수}, 신호 쪽 줄들). 쪽의 기준 시각이 1쪽과 다르면 그 쪽은 버린다(R11). 받는 중 막히면 바퀴째 _Stop."""
    sig_page, pages = _pages()
    got: dict[int, list] = {}
    for p in pages:
        res = first if p == 1 else _page(r, fetch_rows, p)
        if res is not None and res.ref_time == ref:
            got[p] = res.rows
    size = ranker.RANK_PAGE_SIZE
    cuts: dict[int, float] = {}
    for rank in config.RANK_CUT_RANKS:
        for row in got.get((rank - 1) // size + 1, ()):
            if row.rank == rank and row.elo is not None:
                cuts[rank] = row.elo
                break
    return cuts, got.get(sig_page, [])


def _person(conn, r: _Run, t: dict, ref: str, season_from: str, fetch_person, fetch_nickname, out: RunResult) -> str | None:
    """계정 하나 → 실패 사유(성공이면 None). 기록은 `INSERT OR IGNORE`."""
    ouid, nick, sn = t["ouid"], t.get("nickname") or "", t.get("profile_sn")

    def search(name: str):
        try:
            return r.call("person", fetch_person, name), None
        except ranker.RankerError:
            return None, FAIL_ERROR

    def usable(info) -> str | None:
        if info is None:
            return FAIL_ERROR
        if not info.ranked:
            return FAIL_NO_REF if info.ref_time is None else FAIL_UNRANKED
        if info.ref_time is None:
            return FAIL_NO_REF
        if info.ref_time != ref:
            return FAIL_REF_DIFF
        return None

    info, err = search(nick) if nick else (None, None)
    if err:
        return err
    bad = usable(info) if nick else FAIL_UNRANKED
    if bad not in (None, FAIL_UNRANKED):
        return bad
    if bad is None and sn and info.profile_sn == sn:
        pass
    else:
        # 랭킹 밖도 여기로 — 닉네임을 바꾸면 옛 닉네임 검색은 "랭킹 밖" 으로 온다(diff 리뷰에서 찾음 · 그대로 끝내면 M6 을 못 탄다)
        # 닉네임이 바뀌었거나(M6) 저장된 번호가 비었다(M5·N3) — 오픈API 로 지금 닉네임을 확인해 다시 찾는다
        if fetch_nickname is None:
            return bad or FAIL_NO_NICK
        if bad == FAIL_UNRANKED:
            # 랭킹 밖인 계정은 하루 한 번만 확인한다 — 1만 위 밖 따라가기 10명이 매시간 확인하면 하루 240번이 상한(M2)을 먹는다
            day_key = NICK_DAY_PREFIX + ouid
            row = conn.execute("SELECT value FROM trade_state WHERE key = ?", (day_key,)).fetchone()
            if row and row[0] == r.day:
                return bad
            conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)", (day_key, r.day))
            conn.commit()                 # 다음 요청의 하루 계수(BEGIN IMMEDIATE)가 열린 트랜잭션에 걸리지 않게
        try:
            now_nick = r.call("nickname", fetch_nickname, ouid)
        except _Stop:
            raise
        except Exception:  # noqa: BLE001 — 오픈API 오류(429 포함)는 그 계정만 실패
            return FAIL_NO_NICK
        if not now_nick:
            return FAIL_NO_NICK
        if now_nick != nick:
            info, err = search(now_nick)
            if err:
                return err
            bad = usable(info)
        if bad:
            return bad                    # 닉네임 그대로인데 랭킹 밖 · 새 닉네임도 못 씀
        if sn and info.profile_sn != sn:
            return FAIL_SN
        if not sn and info.profile_sn is None:
            return FAIL_SN
        conn.execute("UPDATE elo_track SET profile_sn = ?, nickname = ? WHERE ouid = ?",
                     (info.profile_sn, now_nick, ouid))
        if now_nick != nick:
            out.renamed.append(ouid)
    conn.execute("INSERT OR IGNORE INTO elo_hourly (ouid, taken_at, season_from, elo, rank, team_value, win, draw, lose)"
                 " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (ouid, ref, season_from, info.elo, info.rank, info.team_value, info.win, info.draw, info.lose))
    return None


def _save_ref(conn, ref: str, round_no: int, failed: list[str], season_from: str | None) -> None:
    conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)",
                 (REF_KEY, json.dumps({"ref": ref, "round": round_no, "failed": failed, "season_from": season_from})))


def _save_status(conn, out: RunResult, now: datetime) -> None:
    """[정보] 한 줄 재료 — 마지막 기록 시각 · 몇 명 중 몇 명 · 사유별 수(닉네임은 안 적는다)."""
    last = None
    try:
        old = conn.execute("SELECT value FROM trade_state WHERE key = ?", (STATUS_KEY,)).fetchone()
        last = json.loads(old[0]).get("last_ref") if old else None
    except (ValueError, TypeError, AttributeError):
        last = None
    reasons: dict[str, int] = {}
    for why in out.failed.values():
        reasons[why] = reasons.get(why, 0) + 1
    conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)",
                 (STATUS_KEY, json.dumps({"last_ref": out.ref if out.wrote else last, "checked": now.isoformat(timespec="seconds"),
                                          "state": out.state, "reason": out.reason, "ok": out.ok, "total": out.total,
                                          "reasons": reasons})))


def planned_end(notice, ends: list[str]) -> str | None:
    """N12 — 공지된 이번 시즌 끝 예정 시각(`trackseason.end_at` 꼴). notice = (종료일, 시작일) 날짜 쌍 또는 None(settings
    season/end·start). 시즌표의 지금 시즌 시작과 대조해(`predict.resolve_notice`) 버려지면 None — 추정으로는 대기 창을 두지 않는다."""
    if notice is None:
        return None
    import predict
    from datetime import date
    try:
        table_start = date.fromisoformat(str(max(ends))[:10]) if ends else None
    except ValueError:
        table_start = None
    end, _ = predict.resolve_notice(notice, table_start)
    return trackseason.end_at(end.isoformat()) if end else None


def load_status(conn: sqlite3.Connection) -> dict | None:
    """[정보] 상태 한 줄 재료(M11 — 켤 때도 보이게 저장한 것). 없거나 깨졌으면 None."""
    row = conn.execute("SELECT value FROM trade_state WHERE key = ?", (STATUS_KEY,)).fetchone()
    try:
        v = json.loads(row[0]) if row else None
    except (ValueError, TypeError):
        return None
    return v if isinstance(v, dict) else None


def clear(conn: sqlite3.Connection) -> None:
    """[기록 지우기](U8 · N6 · N15) — 두 표 · 신호 키 · 상태 줄 · 닉네임 확인 날. 처리한 기준 시각은 **남기되** 재시도를 비워,
    지운 뒤 같은 시간 몫이 바로 다시 생기지 않게 한다(다음 기준 시각부터 새로 쌓인다). 따라가기 명단(elo_track)은 안 건드린다."""
    trackseason.clear(conn)
    conn.execute("DELETE FROM trade_state WHERE key = ?", (STATUS_KEY,))
    conn.execute("DELETE FROM trade_state WHERE key LIKE ?", (NICK_DAY_PREFIX + "%",))
    prev = load_ref_state(conn)
    if prev:
        _save_ref(conn, prev["ref"], MAX_ROUNDS, [], None)
    trackshare.mark_cleared(conn, datetime.now())   # 노트북 기록을 가져올 때 지운 줄이 되살아나지 않게(138 조각 ② 2판 [상]2)
    conn.commit()


__all__ = ["RunResult", "probe", "run", "should_turn_off", "load_tracked", "load_ref_state", "load_status", "clear", "planned_end",
           "REF_KEY", "STATUS_KEY", "BLOCK_AT_KEY", "KIND"]
