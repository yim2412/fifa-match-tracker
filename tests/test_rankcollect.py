"""랭킹 수집기(rankcollect.py) 테스트 — 가짜 랭킹 목록으로, 네트워크 없이.

pytest 없이 `python tests/test_rankcollect.py`. 실제 넥슨에 붙는 스모크는 `python rankcollect.py --pages 3`.
닉네임·프로필 번호는 전부 지어낸 값이다.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import watchdog  # noqa: E402 — 109 J8 · config 보다 먼저(FIFA_NO_CRED)
import config
import ranker
import rankcollect as rc
import seasons


def _no_season_fetch():
    raise seasons.SeasonError("테스트 — 네트워크 없음")


rc._fetch_seasons = _no_season_fetch   # 메타 처리가 낡은 시즌표를 넥슨에서 다시 받지 않게

DATE = "Sun, 04 Oct 2026 13:42:06 GMT"
NOW = datetime(2026, 10, 4, 22, 42, 0)


def _row(rank, sn=None, elo=None, value=1000, color="", formation="4-2-3-1"):
    return ranker.RankRow(rank=rank, profile_sn=sn if sn is not None else 900000 + rank, nickname=f"n{rank}",
                          elo=elo if elo is not None else 5000.0 - rank, team_value=value,
                          team_color=color, formation=formation)


class World:
    """가짜 랭킹 — people 명을 20명씩. 목록 끝을 넘은 쪽은 마지막 쪽을 되풀이한다(실측: 501쪽 = 500쪽)."""

    def __init__(self, people=200, date=DATE, sleep=0.0):
        self.people, self.date, self.sleep = people, date, sleep
        self.calls, self.fail = [], {}          # fail: 쪽 → 던질 예외 또는 rows 를 바꾸는 함수
        self.dates = {}
        self.ref, self.refs = None, {}        # 넥슨 기준 시각(2.3.1) — 쪽마다 바꿀 수 있다
        self.lock = threading.Lock()
        self.now = self.peak = 0

    def __call__(self, page):
        with self.lock:
            self.calls.append(page)
            self.now += 1
            self.peak = max(self.peak, self.now)
        try:
            if self.sleep:
                time.sleep(self.sleep)
            f = self.fail.get(page)
            if isinstance(f, Exception):
                raise f
            last = max(1, -(-self.people // ranker.RANK_PAGE_SIZE))
            p = min(page, last)
            lo = (p - 1) * ranker.RANK_PAGE_SIZE + 1
            rows = [_row(r) for r in range(lo, min(lo + ranker.RANK_PAGE_SIZE, self.people + 1))]
            if callable(f):
                rows = f(rows)
            return ranker.RankPageResult(page, rows, self.dates.get(page, self.date), self.refs.get(page, self.ref))
        finally:
            with self.lock:
                self.now -= 1


class Env:
    """임시 데이터 폴더 — .env(스위치)·rank.db. 끝나면 config 를 되돌린다."""

    def __init__(self, web="1", collect="1"):
        self.dir = Path(tempfile.mkdtemp(prefix="rankcollect_"))
        self.db = self.dir / "rank.db"
        self.saved = (config.ENV_PATH, config.WEB_DATA, config.RANK_COLLECT, config.NOTICE_ACCEPTED,
                      os.environ.get(config.RANK_COLLECT_VAR), os.environ.get(config.WEB_DATA_VAR))
        self.saved_db = config.DB_PATH
        config.ENV_PATH = self.dir / ".env"
        # 수집이 따라가기 ELO 를 fifa.db 에 옮긴다(1.3.1) — 실제 사용자 DB 를 열지 않게
        config.DB_PATH = self.fifa = self.dir / "fifa.db"
        config.NOTICE_ACCEPTED = config.NOTICE_VERSION
        self.write(web, collect)

    def write(self, web="1", collect="1", notice=None, on_at=None):
        # 사람별 표(2.3.1)는 디스크의 동의 값·켠 시각을 다시 읽는다 — 기본은 지금 안내에 동의, 켠 시각 없음(옛 버전에서 켬)
        notice = config.NOTICE_VERSION if notice is None else notice
        text = f"{config.WEB_DATA_VAR}={web}\n{config.RANK_COLLECT_VAR}={collect}\n{config.NOTICE_VAR}={notice}\n"
        if on_at:
            text += f"{config.RANK_COLLECT_ON_AT_VAR}={on_at}\n"
        config.ENV_PATH.write_text(text, encoding="utf-8")

    def conn(self):
        return rc.open_rank_db(self.db)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        (config.ENV_PATH, config.WEB_DATA, config.RANK_COLLECT, config.NOTICE_ACCEPTED, rc_env, web_env) = self.saved
        config.DB_PATH = self.saved_db
        for var, val in ((config.RANK_COLLECT_VAR, rc_env), (config.WEB_DATA_VAR, web_env)):
            if val is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = val
        shutil.rmtree(self.dir, ignore_errors=True)


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ── 한 회차 ────────────────────────────────────────────────────────────────

def test_collect_saves_snapshot_and_aggregates():
    with Env() as env:
        out = rc.collect(db_path=env.db, fetch=World(200), pages=10, now_fn=lambda: NOW)
        assert (out.kind, out.rows) == ("ok", 200), out
        c = env.conn()
        assert _count(c, "snapshot_rows") == 200
        s = c.execute("SELECT * FROM snapshots").fetchone()
        assert (s["row_count"], s["top_elo"], s["season_seq"], s["new_season"]) == (200, 4999.0, 1, 0), dict(s)
        assert rc.cut_elo(c) == {1: 4999.0, 10: 4990.0, 50: 4950.0, 100: 4900.0, 200: 4800.0}
        assert rc.last_snapshot_at(c) == NOW
        assert rc.get_state(c)["last_success_at"] == NOW.isoformat()
        assert _count(c, "collect_lock") == 0, "끝나고 잠금을 풀지 않았다"
        c.close()


def test_season_cuts_failure_keeps_round_ok():
    """회차 끝에 빠진 지난 시즌 컷을 받는다 — 실패(넥슨 막음 포함)해도 회차는 ok, 다음 회차가 빠진 시즌만 다시."""
    keep = ranker.fetch_season_cut
    calls = []
    try:
        with Env() as env:
            def broken(no, rank):
                calls.append(no)
                raise ranker.RankBlocked("막힘")
            ranker.fetch_season_cut = broken
            out = rc.collect(db_path=env.db, fetch=World(200), pages=10, now_fn=lambda: NOW, ended_season=90)
            assert out.kind == "ok", out
            assert calls and rc.season_cuts(env.conn()) == {}, calls
            assert rc.get_state(env.conn()).get("fail_count") in (None, "0"), "컷 실패가 회차 실패로 셌다"
            ranker.fetch_season_cut = lambda no, rank: 4000.0 + no
            later = NOW + timedelta(days=1, hours=1)
            out = rc.collect(db_path=env.db, fetch=World(200), pages=10, now_fn=lambda: later, ended_season=90)
            assert out.kind == "ok", out
            got = rc.season_cuts(env.conn())
            assert sorted(got) == list(range(90 - config.PREDICT_FETCH_SEASONS + 1, 91)), sorted(got)
    finally:
        ranker.fetch_season_cut = keep


def test_aggregate_values():
    rows = [_row(1, value=100, color="가 FC"), _row(2, value=300, color=""), _row(3, value=None, color="가 FC"),
            _row(250, value=10, formation="4-4-2"), _row(12000)]          # 1만 위 밖은 어느 구간에도 안 든다
    counts, values, cuts = rc.aggregate(rows)
    assert values == [(200, 3, 200, 200), (1000, 1, 10, 10)], values   # 값 없는 행은 평균에서 빠지되 인원엔 든다
    assert (200, "team_color", "", 1) in counts and (200, "team_color", "가 FC", 2) in counts, counts
    assert (1000, "formation", "4-4-2", 1) in counts
    assert not any(t == 10000 for t, *_ in counts)
    # 10위가 빠졌으면 그 아래 사람(250위) — 위 사람(3위)을 쓰면 컷이 부풀려진다
    assert dict(cuts)[10] == 5000.0 - 250, cuts
    assert 20000 not in dict(cuts) and dict(cuts)[10000] == 5000.0 - 12000


def test_overlap_removed_by_profile_number():
    w = World(60)
    # 순위가 움직여 2쪽 첫 사람이 1쪽 끝 사람과 같다
    w.fail[2] = lambda rows: [_row(21, sn=900020)] + rows[1:]
    rows, dups = rc.run_round(w, pages=3)
    assert dups == 1 and len(rows) == 59 and len({r.profile_sn for r in rows}) == 59, (dups, len(rows))


def test_end_of_list_stops_at_repeat():
    with Env() as env:
        out = rc.collect(db_path=env.db, fetch=World(150), pages=12, now_fn=lambda: NOW)
        assert (out.kind, out.rows) == ("ok", 150), out     # 8쪽(10명) 뒤는 되풀이 — 두 번 세지 않는다


def test_first_failure_cancels_the_rest_and_saves_nothing():
    with Env() as env:
        w = World(2000, sleep=0.01)
        w.fail[3] = ranker.RankerError("x")
        out = rc.collect(db_path=env.db, fetch=w, pages=100, now_fn=lambda: NOW)
        assert out.kind == "failed", out
        assert len(w.calls) < 30, f"실패 뒤에도 {len(w.calls)}쪽을 요청했다"
        c = env.conn()
        assert _count(c, "snapshots") == 0 and _count(c, "snapshot_rows") == 0
        c.close()


def test_structure_change_mid_list_is_failure():
    with Env() as env:
        w = World(200)
        w.fail[5] = lambda rows: [ranker.RankRow(rank=r.rank, profile_sn=None, nickname=r.nickname) for r in rows]
        out = rc.collect(db_path=env.db, fetch=w, pages=10, now_fn=lambda: NOW)
        assert out.kind == "failed" and "빠진" in out.message, out
        w2 = World(200)
        w2.fail[4] = lambda rows: []
        with _no_retry_wait():
            assert rc.collect(db_path=env.db, fetch=w2, pages=10, now_fn=lambda: NOW).kind == "failed"
        # 끝까지 비면 다시 받은 뒤에도 실패 — 다시 받기가 구조 변경 보호를 풀지 않는다
        assert w2.calls.count(4) == 1 + config.RANK_EMPTY_RETRIES, w2.calls.count(4)
        c = env.conn()
        assert _count(c, "snapshots") == 0
        c.close()


class _no_retry_wait:
    def __enter__(self):
        self.saved = config.RANK_EMPTY_RETRY_WAIT_S
        config.RANK_EMPTY_RETRY_WAIT_S = 0.0

    def __exit__(self, *exc):
        config.RANK_EMPTY_RETRY_WAIT_S = self.saved


def test_transient_empty_page_is_refetched_alone():
    # 10-05 실측: 500쪽 중 2쪽 하나가 한 번 비어 회차 전체가 실패로 셌다. 그 쪽만 다시 받으면 정상이었다.
    with Env() as env:
        w = World(200)
        hits = {"n": 0}

        def once_empty(rows):
            hits["n"] += 1
            return [] if hits["n"] == 1 else rows
        w.fail[2] = once_empty
        with _no_retry_wait():
            out = rc.collect(db_path=env.db, fetch=w, pages=10, now_fn=lambda: NOW)
        assert (out.kind, out.rows) == ("ok", 200), out
        assert w.calls.count(2) == 2, f"2쪽 요청 {w.calls.count(2)}번 — 한 번만 다시 받아야"
        assert all(w.calls.count(p) == 1 for p in range(1, 11) if p != 2), "빈 쪽 말고 다른 쪽까지 다시 받았다"
        c = env.conn()
        assert rc.get_state(c).get("fail_count", "0") in ("0", ""), "다시 받아 성공했는데 실패로 셌다"
        c.close()


def test_empty_page_retry_waits_and_cancels():
    # 다시 받기 전 대기를 실제로 하고, 취소되면 대기 중에 빠져나온다
    w = World(200)
    w.fail[2] = lambda rows: []
    saved = config.RANK_EMPTY_RETRY_WAIT_S
    config.RANK_EMPTY_RETRY_WAIT_S = 0.3
    try:
        t0 = time.monotonic()
        try:
            rc.run_round(w, pages=3)
        except ranker.RankStructureError:
            pass
        took = time.monotonic() - t0
        assert took >= 0.3 * config.RANK_EMPTY_RETRIES - 0.05, f"대기 없이 바로 다시 받았다({took:.2f}초)"
        cancel = threading.Event()
        threading.Timer(0.1, cancel.set).start()
        config.RANK_EMPTY_RETRY_WAIT_S = 5.0
        t0 = time.monotonic()
        try:
            rc.run_round(w, pages=3, cancel=cancel)
            raise AssertionError("취소했는데 끝까지 돌았다")
        except rc.Cancelled:
            pass
        assert time.monotonic() - t0 < 2.0, "취소가 대기를 끊지 못했다"
    finally:
        config.RANK_EMPTY_RETRY_WAIT_S = saved


def test_failure_kinds_map_to_outcomes():
    for exc, kind in [(ranker.RankBlocked("403"), "blocked"), (ranker.RankOffline("x"), "offline"),
                      (ranker.RankStructureError("x"), "failed"), (ranker.RankerError("x"), "failed")]:
        with Env() as env:
            w = World(200)
            w.fail[2] = exc
            assert rc.collect(db_path=env.db, fetch=w, pages=10, now_fn=lambda: NOW).kind == kind, exc


def test_straddling_the_hour_is_discarded_not_counted():
    with Env() as env:
        w = World(200)
        w.dates[7] = "Sun, 04 Oct 2026 14:00:01 GMT"
        out = rc.collect(db_path=env.db, fetch=w, pages=10, now_fn=lambda: NOW)
        assert out.kind == "straddle", out
        c = env.conn()
        assert _count(c, "snapshots") == 0
        assert rc.get_state(c).get("fail_count") in (None, "0"), "정각 걸침을 실패로 셌다"
        c.close()


def test_workers_capped_by_config():
    w = World(400, sleep=0.02)
    old = config.RANK_COLLECT_WORKERS
    config.RANK_COLLECT_WORKERS = 3          # 기본값(6)이 아닌 값으로 — 배선이 끊겨도 기본값이면 통과한다
    try:
        rc.run_round(w, pages=20)
    finally:
        config.RANK_COLLECT_WORKERS = old
    assert w.peak == 3, w.peak


def test_cancel_leaves_state_and_releases_lock():
    with Env() as env:
        cancel = threading.Event()
        w = World(2000, sleep=0.01)
        out = rc.collect(db_path=env.db, fetch=w, pages=100, now_fn=lambda: NOW, cancel=cancel,
                         progress=lambda d, n: d >= 5 and cancel.set())
        assert out.kind == "cancelled", out
        assert len(w.calls) < 40, len(w.calls)
        c = env.conn()
        assert _count(c, "snapshots") == 0 and _count(c, "collect_lock") == 0
        assert "last_result" not in rc.get_state(c)
        c.close()


def test_workers_run_below_normal_priority():
    # 게임 중에도 돈다 — 작업자는 QThread 가 아니라 우선순위를 직접 낮춘다
    if sys.platform != "win32":
        return
    k = rc._kernel32()
    assert k.GetThreadPriority(k.GetCurrentThread()) == 0, "재는 도구가 틀렸다(주 스레드는 보통 우선순위)"
    seen = []
    w = World(100)

    def fetch(page):
        seen.append(k.GetThreadPriority(k.GetCurrentThread()))
        return w(page)
    rc.run_round(fetch, pages=5)
    assert set(seen) == {-1}, seen      # THREAD_PRIORITY_BELOW_NORMAL


def test_block_outcome_reports_disable():
    with Env() as env:
        outs = []
        for _ in range(config.RANK_BLOCK_ROUNDS):
            w = World(200)
            w.fail[1] = ranker.RankBlocked("429")
            outs.append(rc.collect(db_path=env.db, fetch=w, pages=10, now_fn=lambda: NOW))
        assert [o.disabled_by_block for o in outs] == [False] * (config.RANK_BLOCK_ROUNDS - 1) + [True], outs
        assert outs[-1].fail_notice


def test_heartbeat_every_n_pages():
    beats = []
    rc.run_round(World(3000), pages=120, heartbeat=lambda: beats.append(1))
    assert len(beats) == 120 // config.RANK_LOCK_HEARTBEAT_PAGES, len(beats)


# ── 스위치 ─────────────────────────────────────────────────────────────────

def test_disabled_unless_both_switches_on_in_env():
    for web, on in (("0", "1"), ("1", "0")):
        with Env(web, on) as env:
            config.WEB_DATA = config.RANK_COLLECT = True   # 메모리 값은 켜짐 — 다른 실행본이 .env 에서 껐다
            w = World(200)
            out = rc.collect(db_path=env.db, fetch=w, pages=10)
            assert out.kind == "disabled" and not w.calls, (web, on, out)
            assert not env.db.exists(), "꺼져 있는데 rank.db 를 만들었다"
            assert (config.WEB_DATA, config.RANK_COLLECT) == (web == "1", on == "1"), "다시 읽은 값을 반영 안 함"


def test_disabled_before_notice_accepted():
    # v1(1.0.x) 동의자는 v2 의 수집 안내를 못 봤다 — 막힌다. 처음(0)도 같다
    for accepted in (0, config.NOTICE_BASE_VERSION - 1):
        with Env() as env:
            config.NOTICE_ACCEPTED = accepted
            w = World(200)
            assert rc.collect(db_path=env.db, fetch=w, pages=10).kind == "disabled" and not w.calls, accepted


def test_old_notice_keeps_collecting_but_not_tracking():
    # v2(1.1.1~1.2.1) 동의자는 다시 묻기 전에도 수집이 계속 돈다 — 새로 더한 따라가기 기록만 동의 뒤부터
    import store
    with Env() as env:
        config.NOTICE_ACCEPTED = config.NOTICE_BASE_VERSION
        assert config.notice_update_pending() and not config.notice_needed()
        c = store.open_db(env.fifa)
        store.track_add(c, "o1", 900001, "n1")
        c.close()
        out = rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW)
        assert out.kind == "ok", out
        c = store.open_db(env.fifa)
        assert store.elo_history(c, "o1") == [], "동의 전에 따라가기 기록을 적었다"
        c.close()
        config.NOTICE_ACCEPTED = config.TRACK_NOTICE_VERSION
        rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW + timedelta(days=1, hours=2))
        c = store.open_db(env.fifa)
        assert len(store.elo_history(c, "o1")) == 2, "동의 뒤 회차가 14일치(스냅숏 둘)를 채우지 않았다"
        c.close()


def test_read_env_switches_handles_bom_and_korean():
    with Env() as env:
        # 남의 PC(CP949)에서 메모장으로 고친 .env 가 BOM 을 달고 오는 경우 — 읽기는 utf-8-sig
        # BOM 이 첫 키에 붙는 경우 — utf-8 로 읽으면 키가 '﻿FIFA_WEB_DATA' 가 돼 꺼진 것으로 읽힌다
        config.ENV_PATH.write_bytes("﻿FIFA_WEB_DATA=1\n# 한글 주석\nFIFA_RANK_COLLECT=1\n".encode("utf-8"))
        assert config.read_env_switches() == (True, True)
        config.ENV_PATH.unlink()
        assert config.read_env_switches() == (False, False)


# ── 실패 대기 · D6 ──────────────────────────────────────────────────────────

def test_backoff_doubles_and_resets_on_success():
    with Env() as env:
        c = env.conn()
        waits, notices = [], []
        for _ in range(8):
            flags = rc.record_result(c, "failed", NOW)
            waits.append(datetime.fromisoformat(rc.get_state(c)["retry_at"]) - NOW)
            notices.append(flags["fail_notice"])
        assert [w.total_seconds() / 3600 for w in waits] == [1, 2, 4, 8, 16, 24, 24, 24], waits
        assert notices == [False, False, True, True, True, True, True, True], notices
        for kind in ("offline", "straddle", "locked"):           # 세지 않는 것
            rc.record_result(c, kind, NOW)
        assert rc.get_state(c)["fail_count"] == "8"
        rc.record_result(c, "ok", NOW)
        st = rc.get_state(c)
        assert (st["fail_count"], st["retry_at"]) == ("0", ""), st
        assert rc.record_result(c, "failed", NOW) == {"disabled": False, "fail_notice": False}
        assert rc.get_state(c)["retry_at"] == (NOW + timedelta(hours=1)).isoformat()
        c.close()


def test_three_blocked_rounds_turn_collection_off():
    with Env() as env:
        config.RANK_COLLECT = True
        c = env.conn()
        assert not rc.record_result(c, "blocked", NOW)["disabled"]
        assert not rc.record_result(c, "blocked", NOW)["disabled"]
        rc.record_result(c, "failed", NOW)                        # 차단 아닌 실패가 끼면 연속이 끊긴다
        rc.record_result(c, "offline", NOW)                       # 연결 안 됨은 끊지도 세지도 않는다
        assert not rc.record_result(c, "blocked", NOW)["disabled"]
        assert not rc.record_result(c, "blocked", NOW)["disabled"]
        assert rc.record_result(c, "blocked", NOW)["disabled"]
        assert config.RANK_COLLECT is False and config.read_env_switches()[1] is False, "D6 가 .env 를 안 껐다"
        assert rc.get_state(c)["enabled"] == "0" and rc.get_state(c)["off_reason"] == "blocked"
        assert not rc.is_due(c, NOW + timedelta(days=30))
        c.close()
        # .env 를 누가 다시 켜도 rank.db 사본이 막는다 — 다시 켜기는 앱 토글(set_enabled)로
        env.write("1", "1")
        w = World(200)
        assert rc.collect(db_path=env.db, fetch=w, pages=10).kind == "disabled" and not w.calls
        c = env.conn()
        rc.set_enabled(c, True)
        st = rc.get_state(c)
        assert (st["enabled"], st["block_rounds"], st["fail_count"], st["retry_at"]) == ("1", "0", "0", "")
        c.close()
        assert rc.collect(db_path=env.db, fetch=World(200), pages=10, now_fn=lambda: NOW).kind == "ok"


def test_d6_survives_env_write_failure():
    with Env() as env:
        c = env.conn()
        orig = config._save_env
        config._save_env = lambda *a: (_ for _ in ()).throw(PermissionError("busy"))
        try:
            for _ in range(config.RANK_BLOCK_ROUNDS):
                flags = rc.record_result(c, "blocked", NOW)
        finally:
            config._save_env = orig
        assert flags["disabled"] and rc.get_state(c)["enabled"] == "0"
        c.close()
        w = World(200)
        assert rc.collect(db_path=env.db, fetch=w, pages=10).kind == "disabled" and not w.calls


def test_is_due_follows_interval_and_backoff():
    with Env() as env:
        c = env.conn()
        assert rc.is_due(c, NOW)
        rc.save_snapshot(c, [_row(1)], NOW)
        h = config.RANK_COLLECT_INTERVAL_H
        # 마지막 회차의 정각(22:00)부터 h − 1시간 — 지터(+42분)가 쌓이지 않는다(2.3.1 2회차 A)
        due_at = NOW.replace(minute=0) + timedelta(hours=h - 1)
        assert not rc.is_due(c, due_at - timedelta(seconds=1))
        assert rc.is_due(c, due_at)
        rc.record_result(c, "failed", due_at)
        assert not rc.is_due(c, due_at + timedelta(minutes=59))
        assert rc.is_due(c, due_at + timedelta(hours=1))
        c.close()


def _simulate(on_hours, days, phase_min, start_hour=18, start_min=30, seed=1):
    """수집 예약을 흉내 낸다 — 켜져 있는 시(on_hours)에 앱이 켜질 때 한 번 + RANK_CHECK_EVERY_MIN 마다 is_due 를 보고,
    맞으면 pick_start 에 시작(start_still_valid 가 아니면 다시 고름). → 회차 시각들. 회차는 1분 걸린다고 본다."""
    rng = random.Random(seed)
    with Env() as env:
        c = env.conn()
        t0 = datetime(2026, 10, 1, start_hour, start_min)
        rc.save_snapshot(c, [_row(1)], t0)
        taken, planned = [t0], None
        t = t0.replace(minute=0) + timedelta(hours=1, minutes=phase_min)
        end = t0 + timedelta(days=days)
        was_on = True
        while t < end:
            on = t.hour in on_hours
            if on and not was_on:
                t = t.replace(minute=0)          # 앱을 켠 순간 한 번 확인
            if on:
                if planned is not None and planned <= t + timedelta(minutes=config.RANK_CHECK_EVERY_MIN):
                    if rc.start_still_valid(planned, planned):
                        rc.save_snapshot(c, [_row(1)], planned)
                        taken.append(planned)
                    planned = None
                if planned is None and rc.is_due(c, t):
                    planned = rc.pick_start(t, rng)
                    if planned.hour not in on_hours:
                        planned = None           # 그 시각엔 꺼져 있다
            else:
                planned = None
            was_on = on
            t = t.replace(minute=0) + timedelta(hours=1, minutes=phase_min) if on else t + timedelta(hours=1)
        c.close()
    return taken


def test_evening_only_pc_never_skips_a_day():
    # 매일 18~23시만 켜는 PC 열흘 — 옛 규칙(마지막 + 24시간)은 지터가 쌓여 켜 둔 시간 밖으로 밀려 하루를 건너뛰었다
    for phase in (0, 20, 55):
        taken = _simulate(range(18, 24), 10, phase)
        days = sorted({t.date() for t in taken})
        span = (days[-1] - days[0]).days + 1
        assert len(days) == span and span >= 10, (phase, [str(t) for t in taken])


def test_always_on_pc_misses_no_day_and_doubles_rarely():
    for phase in (0, 10, 30, 49, 51, 59):
        taken = _simulate(range(24), 30, phase, start_hour=12)
        days = [t.date() for t in taken]
        span = (days[-1] - days[0]).days + 1
        assert len(set(days)) == span, (phase, "날짜가 빠졌다")
        doubles = len(days) - len(set(days))
        assert doubles <= 2, (phase, doubles, [str(t) for t in taken])   # 자정을 돌아 넘을 때만


def test_start_hours_do_not_pile_up_across_many_pcs():
    # 상시 PC 1,000대(첫 시각·확인 위상 무작위) 30일 뒤 — 시작 시(時)가 한 시각에 몰리지 않는다(3회차: 0시대로 몰렸다)
    rng = random.Random(7)
    last_hours = Counter()
    for i in range(1000):
        h = rng.randrange(24)
        taken = _simulate_fast(rng.randrange(60), h, 30)
        last_hours[taken.hour] += 1
    assert max(last_hours.values()) < 1000 * 0.12, last_hours


def _simulate_fast(phase, start_hour, days):
    """_simulate 의 상시 켬판 — DB 없이 is_due 규칙만(1,000대를 빠르게). 같은 규칙인지는 위 테스트가 DB 로 잰다."""
    rng = random.Random(phase * 100 + start_hour)
    last = datetime(2026, 10, 1, start_hour, 30)
    t = last.replace(minute=0) + timedelta(hours=1, minutes=phase)
    end = last + timedelta(days=days)
    while t < end:
        if t >= last.replace(minute=0) + timedelta(hours=config.RANK_COLLECT_INTERVAL_H - 1):
            p = rc.pick_start(t, rng)
            last = p
            t = p.replace(minute=0) + timedelta(hours=1, minutes=phase)
        else:
            t += timedelta(hours=1)
    return last


# ── 시작 시각 ───────────────────────────────────────────────────────────────

def test_start_window_constants():
    lo, hi = config.RANK_START_JITTER_MIN
    assert (lo, hi) == (5, 50), "본문(ROADMAP·주석)의 범위와 다르다"
    assert hi + 1.5 < 60, "끝에 시작해도 수집(약 1.5분)이 다음 정각 전에 끝나야 한다"


def test_pick_start_range():
    rng = random.Random(1)
    base = datetime(2026, 10, 4, 14, 0, 0)
    for now, lo, hi in [(base, base + timedelta(minutes=5), base + timedelta(minutes=50)),
                        (base + timedelta(minutes=30), base + timedelta(minutes=30), base + timedelta(minutes=50)),
                        (base + timedelta(minutes=55), base + timedelta(hours=1, minutes=5),
                         base + timedelta(hours=1, minutes=50))]:
        picks = [rc.pick_start(now, rng) for _ in range(300)]
        assert all(lo <= p <= hi for p in picks), (now, min(picks), max(picks))
        assert max(picks) - min(picks) > timedelta(minutes=10), "무작위가 아니다"


def test_late_timer_is_rechosen():
    planned = datetime(2026, 10, 4, 14, 20)
    assert rc.start_still_valid(planned, planned + timedelta(minutes=1))
    assert not rc.start_still_valid(planned, datetime(2026, 10, 4, 15, 21)), "절전 복귀로 늦게 터졌는데 시작했다"
    assert not rc.start_still_valid(planned, datetime(2026, 10, 4, 14, 55)), "창(50분)이 지났는데 시작했다"


# ── 잠금 ───────────────────────────────────────────────────────────────────

def test_lock_blocks_second_and_expires_without_heartbeat():
    with Env() as env:
        t = [NOW]
        a, b = rc.CollectLock(env.conn(), lambda: t[0]), rc.CollectLock(env.conn(), lambda: t[0])
        assert a.acquire() and not b.acquire()
        t[0] += timedelta(minutes=config.RANK_LOCK_STALE_MIN - 1)
        assert a.heartbeat()
        t[0] += timedelta(minutes=config.RANK_LOCK_STALE_MIN - 1)
        assert not b.acquire(), "하트비트가 살아 있는데 뺏었다"
        t[0] += timedelta(minutes=config.RANK_LOCK_STALE_MIN + 1)
        assert b.acquire(), "멈춘 잠금이 영영 남았다"
        assert not a.heartbeat()
        a.release()                                    # 남의 잠금은 안 지운다
        assert not rc.CollectLock(env.conn(), lambda: t[0]).acquire()
        b.release()
        assert rc.CollectLock(env.conn(), lambda: t[0]).acquire()


def test_collect_returns_locked_when_other_instance_collects():
    with Env() as env:
        other = rc.CollectLock(env.conn(), datetime.now)
        assert other.acquire()
        w = World(200)
        out = rc.collect(db_path=env.db, fetch=w, pages=10)
        assert out.kind == "locked" and not w.calls, out
        c = env.conn()
        assert rc.get_state(c).get("fail_count") in (None, "0")
        assert _count(c, "collect_lock") == 1, "남의 잠금을 지웠다"
        c.close()


# ── 시즌 경계 · 원본 보관 ────────────────────────────────────────────────────

def test_season_boundary():
    with Env() as env:
        c = env.conn()
        full = [_row(r) for r in range(1, 101)]
        rc.save_snapshot(c, full, NOW, ended_season=88)
        rc.save_snapshot(c, full[:60], NOW + timedelta(days=1))           # 절반 위 — 같은 시즌
        rc.save_snapshot(c, full[:20], NOW + timedelta(days=2))           # 절반 밑 — 새 시즌
        rc.save_snapshot(c, full, NOW + timedelta(days=3))                # 시즌표 모름 → 앞 값(88) 이어받아 같은 시즌
        rc.save_snapshot(c, full, NOW + timedelta(days=4), ended_season=89)  # 시즌표가 이틀 늦게 따라옴 — 같은 경계(110 F1)
        rc.save_snapshot(c, full, NOW + timedelta(days=40), ended_season=90)  # 다음 경계 — 시즌표 신호만으로
        got = [(r["season_seq"], r["new_season"], r["ended_season"])
               for r in c.execute("SELECT * FROM snapshots ORDER BY id")]
        assert got == [(1, 0, 88), (1, 0, 88), (2, 1, 88), (2, 0, 88), (2, 0, 89), (3, 1, 90)], got
        assert rc.repair_season_seq(c) == 0, "지금 규칙으로 저장한 것은 다시 매겨도 그대로"
        c.close()


def _top(elo, n=100):
    return [_row(r, elo=elo - r) for r in range(1, n + 1)]


def test_season_boundary_by_top_score_110():
    """110 F1 — 10-29 실측 꼴: 새 시즌 첫 스냅숏이 줄 수 그대로(1만) · 시즌표는 아직 옛 번호 · 1위만 4,591 → 2,664.
    다음 날 시즌표가 91 로 따라와도 한 번 더 세지 않는다."""
    with Env() as env:
        c = env.conn()
        rc.save_snapshot(c, _top(4600), NOW, ended_season=90)
        rc.save_snapshot(c, _top(4600 * 0.985), NOW + timedelta(days=1))   # 시즌 안 가장 큰 하루 하락(실측 0.985)
        rc.save_snapshot(c, _top(2665), NOW + timedelta(days=2))           # 새 시즌 첫날
        rc.save_snapshot(c, _top(3213), NOW + timedelta(days=3), ended_season=91)
        got = [(r["season_seq"], r["new_season"]) for r in c.execute("SELECT * FROM snapshots ORDER BY id")]
        assert got == [(1, 0), (1, 0), (2, 1), (2, 0)], got
        c.close()
    with Env() as env:   # 기한 — 점수로 연 뒤 시즌표가 RANK_SEASON_ECHO_DAYS 넘어 오르면 다음 경계(첫날을 못 받은 경우)
        c = env.conn()
        rc.save_snapshot(c, _top(4600), NOW, ended_season=90)
        rc.save_snapshot(c, _top(2665), NOW + timedelta(days=1))
        days = config.RANK_SEASON_ECHO_DAYS
        rc.save_snapshot(c, _top(4000), NOW + timedelta(days=1 + days, hours=-1), ended_season=90)
        rc.save_snapshot(c, _top(4100), NOW + timedelta(days=1 + days, hours=1), ended_season=91)
        got = [(r["season_seq"], r["new_season"]) for r in c.execute("SELECT * FROM snapshots ORDER BY id")]
        assert got == [(1, 0), (2, 1), (2, 0), (3, 1)], got
        c.close()


def test_process_meta_repairs_season_seq_110():
    """배선 — 수집 뒤 처리(앱 켤 때·회차 끝)가 다시 매김을 부른다. 옛 규칙 꼴로 심어 둔 첫날이 처리 뒤 새 시즌이 된다."""
    with Env() as env:
        c = env.conn()
        rc.save_snapshot(c, _top(4600), NOW, ended_season=90)
        sid = rc.save_snapshot(c, _top(2665), NOW + timedelta(days=1), ended_season=90)
        c.execute("UPDATE snapshots SET season_seq = 1, new_season = 0 WHERE id = ?", (sid,))
        c.commit()
        out = rc.process_meta(c, NOW + timedelta(days=2), season_ends=[])
        assert out["seq_repaired"] == 1, out
        assert c.execute("SELECT season_seq FROM snapshots WHERE id = ?", (sid,)).fetchone()[0] == 2
        c.close()


def test_repair_season_seq_moves_old_snapshot_and_person_state_110():
    """옛 규칙으로 저장된 꼴(첫날이 옛 시즌 · 다음 날 시즌표로 넘김)을 다시 매긴다. 줄인 번호는 사람별 상태에도 옮긴다."""
    with Env() as env:
        c = env.conn()
        ids = [rc.save_snapshot(c, _top(e), NOW + timedelta(days=i), ended_season=90)
               for i, e in enumerate((4600, 4590, 2665))]
        # 옛 규칙 결과로 되돌려 놓는다: 첫날(ids[2])은 seq 1, 다음 날이 시즌표로 넘김 → 그 뒤 번호가 하나 더 크다
        c.execute("UPDATE snapshots SET season_seq = 1, new_season = 0 WHERE id = ?", (ids[2],))
        c.commit()
        nxt = rc.save_snapshot(c, _top(3213), NOW + timedelta(days=3), ended_season=91)
        c.execute("UPDATE snapshots SET season_seq = 2, new_season = 1 WHERE id = ?", (nxt,))
        c.commit()
        assert rc.repair_season_seq(c) == 2
        got = [(r["id"], r["season_seq"], r["new_season"]) for r in c.execute("SELECT * FROM snapshots ORDER BY id")]
        assert got == [(ids[0], 1, 0), (ids[1], 1, 0), (ids[2], 2, 1), (nxt, 2, 0)], got
        st = rc.get_state(c)
        assert json.loads(st[rc.SEQ_REPAIRED + str(ids[2])]) == {"old": 1, "new": 2}, st
        assert rc.repair_season_seq(c) == 0, "두 번째는 고칠 것이 없다"

        # 번호가 줄어드는 경우: 줄 수 신호로 연 시즌을 옛 규칙이 시즌표 신호로 한 번 더 셌다(seq 3) · 상태도 3
        c.close()
    with Env() as env:
        c = env.conn()
        full = [_row(r) for r in range(1, 101)]
        rc.save_snapshot(c, full, NOW, ended_season=88)
        rc.save_snapshot(c, full[:20], NOW + timedelta(days=1))
        d = rc.save_snapshot(c, full, NOW + timedelta(days=3), ended_season=89)
        c.execute("UPDATE snapshots SET season_seq = 3, new_season = 1 WHERE id = ?", (d,))
        rc._put_state(c, person_season=json.dumps({"seq": 3, "start": None, "at": "x", "via": "seq"}),
                      person_prev=json.dumps({"sid": d, "at": "x"}))
        c.commit()
        assert rc.repair_season_seq(c) == 1
        assert c.execute("SELECT season_seq FROM snapshots WHERE id = ?", (d,)).fetchone()[0] == 2
        assert json.loads(rc.get_state(c)["person_season"])["seq"] == 2, "상태 번호가 옛 그대로면 다음 처리가 멈춘다"
        c.close()


# ── 110 F1 보강 — 시즌표 먼저 · 점수 하루 튐(ⓒ) · 다시 매김과 실시간이 같은 판정 ──────────────────────────────────

SCHED = "season_sched_open:"


def _pt(top, n=30):
    """사람별 처리까지 도는 줄(_p) — 1위 점수 = top - 1."""
    return [_p(sn, elo=top - sn) for sn in range(1, n + 1)]


def _seqs(c):
    return [(r["season_seq"], r["new_season"]) for r in c.execute("SELECT * FROM snapshots ORDER BY taken_at, id")]


def _keys(c, prefix):
    return {k: v for k, v in rc.get_state(c).items() if k.startswith(prefix)}


def _feed(c, steps, repair_each=True):
    """steps = [(일, 1위 점수, ended)] → 스냅숏 id 목록. 회차마다 수집 뒤 처리가 다시 매기는 것까지 흉내 낸다."""
    ids = []
    for day, top, ended in steps:
        ids.append(rc.save_snapshot(c, _pt(top), NOW + timedelta(days=day), ended_season=ended))
        if repair_each:
            rc.repair_season_seq(c)
    return ids


def test_glitch_then_real_boundary():
    """ⓒ 하루(1위 점수만 튐 · 다음 날 되돌아옴) 뒤 14일 안에 점수 먼저 진짜 경계가 와도 seq 가 한 번만 오른다 —
    취소한 스냅숏이 opener 가 되어 진짜 경계를 늦은 신호로 먹으면 안 된다. 다시 매김을 두 번 불러도 같다."""
    steps = [(0, 4600, 90), (1, 4590, None), (2, 2000, None), (3, 4580, None), (4, 4570, None),
             (5, 2665, None), (6, 3213, 91)]
    want = [(1, 0), (1, 0), (1, 0), (1, 0), (1, 0), (2, 1), (2, 0)]
    for each in (True, False):       # 회차마다 다시 매김 · 몰아서 한 번만
        with Env() as env:
            c = env.conn()
            _feed(c, steps, repair_each=each)
            rc.repair_season_seq(c)
            assert _seqs(c) == want, (each, _seqs(c))
            assert rc.repair_season_seq(c) == 0, "다시 매김을 두 번 불렀더니 또 고쳤다"
            c.close()
    # [중]4 — ⓒ 하루 → 14일 안 시즌표 먼저 경계 → 점수 떨어짐: 취소한 스냅숏이 opener 였다면 시즌표 신호가 늦은 신호로 묻힌다
    steps = [(0, 4600, 90), (1, 2000, None), (2, 4590, None), (3, 4580, 91), (4, 2665, None)]
    for each in (True, False):
        with Env() as env:
            c = env.conn()
            ids = _feed(c, steps, repair_each=each)
            rc.repair_season_seq(c)
            assert _seqs(c) == [(1, 0), (1, 0), (1, 0), (2, 1), (2, 0)], (each, _seqs(c))
            assert set(_keys(c, SCHED)) == {SCHED + str(ids[3]), SCHED + str(ids[3]) + ":late"}, _keys(c, SCHED)
            c.close()


def test_schedule_first_then_score_drop():
    """시즌표 신호가 먼저(B) · 다음 스냅숏에서 점수가 떨어짐(C): seq 는 한 번만 · 표시 키 둘 · 사람별 넘김 한 번 ·
    사람별 처리가 그 시즌으로 넘길 때 표시에 season_at 이 붙는다."""
    for each in (True, False):
        with Env() as env:
            c = env.conn()
            a, b, cc = _feed(c, [(0, 4600, 90), (1, 4590, 91), (2, 2665, None)], repair_each=each)
            rc.repair_season_seq(c)
            assert _seqs(c) == [(1, 0), (2, 1), (2, 0)], (each, _seqs(c))
            marks = _keys(c, SCHED)
            assert set(marks) == {SCHED + str(b), SCHED + str(b) + ":late"}, marks
            assert json.loads(marks[SCHED + str(b) + ":late"])["sid"] == cc, "늦은 점수 신호가 난 스냅숏"
            assert "late_drop" not in marks[SCHED + str(b)], "late 는 별도 키여야 — 먼저 쓴 표시가 뒤 표시를 막는다"
            out = _proc(c, ends=[])
            assert out["person"] == 3, out
            assert _count(c, "elo_season_done") == 30, "사람별 넘김이 한 번이 아니다"
            at = json.loads(_keys(c, SCHED)[SCHED + str(b)]).get("season_at")
            assert at == (NOW + timedelta(days=1)).isoformat(), ("넘긴 시즌의 시작 시각이 표시에 안 붙었다", at)
            c.close()


def test_score_first_unchanged():
    """10-29 꼴(점수 먼저 · 다음 날 시즌표)은 그대로 — 표시 없음 · seq 한 번 · 사람별 넘김 한 번."""
    with Env() as env:
        c = env.conn()
        _feed(c, [(0, 4600, 90), (1, 4590, None), (2, 2665, None), (3, 3213, 91)])
        assert _seqs(c) == [(1, 0), (1, 0), (2, 1), (2, 0)], _seqs(c)
        assert _keys(c, SCHED) == {}, "점수 먼저 경계에 시즌표 표시가 생겼다"
        _proc(c, ends=[])
        assert _count(c, "elo_season_done") == 30
        c.close()


def test_top_drop_one_day_cancel():
    """ⓒ — 다음 스냅숏에서 1위 점수가 되돌아오면 넘김을 취소한다. 취소한 스냅숏은 opener 가 아니다.
    이미 넘긴 사람별 표는 되돌리지 않고 seq_repaired 표시만. 튄 날이 앞 경계 opener 에서 14일 넘게 뒤인 경우와 안인 경우."""
    days = config.RANK_SEASON_ECHO_DAYS
    cases = {
        "14일 밖": [(0, 4600, 90), (1, 4590, 91), (days + 6, 4500, None), (days + 7, 2000, None), (days + 8, 4480, None)],
        "14일 안": [(0, 4600, 90), (1, 2665, None), (5, 2700, None), (6, 1500, None), (7, 2690, None)],
    }
    for name, steps in cases.items():
        with Env() as env:
            c = env.conn()
            ids = []
            for day, top, ended in steps[:4]:
                ids.append(rc.save_snapshot(c, _pt(top), NOW + timedelta(days=day), ended_season=ended))
                rc.repair_season_seq(c)
                _proc(c, now=NOW + timedelta(days=day), ends=[])
            glitch = ids[3]
            seq_glitch = c.execute("SELECT season_seq FROM snapshots WHERE id = ?", (glitch,)).fetchone()[0]
            done_before = _count(c, "elo_season_done")
            day, top, ended = steps[4]
            ids.append(rc.save_snapshot(c, _pt(top), NOW + timedelta(days=day), ended_season=ended))
            _proc(c, now=NOW + timedelta(days=day), ends=[])       # 다시 매김이 취소 → 사람별 처리
            got = _seqs(c)
            assert got[3] == (got[2][0], 0) and got[4] == got[3], (name, got)
            assert got[3][0] == seq_glitch - 1, (name, "튄 날이 넘긴 번호가 취소되지 않았다", got, seq_glitch)
            st = rc.get_state(c)
            assert json.loads(st[rc.SEQ_REPAIRED + str(glitch)]) == {"old": seq_glitch, "new": seq_glitch - 1}, (name, st)
            assert _count(c, "elo_season_done") == done_before, (name, "사람별 표를 되돌리거나 한 번 더 넘겼다")
            assert json.loads(st["person_season"])["seq"] == got[4][0], (name, "상태 번호가 안 따라왔다")
            c.close()


def test_realtime_save_matches_repair_110():
    """실시간(save_snapshot)이 다시 매김과 같은 opener 종류·같은 표시를 쓴다 — 다시 매김을 한 번도 안 돌려도 저장 직후 이미 맞다
    (그래서 다시 매김이 0줄을 고친다). 시즌표가 먼저(B)·점수가 뒤(C)."""
    with Env() as env:
        c = env.conn()
        a, b, cc = _feed(c, [(0, 4600, 90), (1, 4590, 91), (2, 2665, None)], repair_each=False)
        assert _seqs(c) == [(1, 0), (2, 1), (2, 0)], _seqs(c)
        assert set(_keys(c, SCHED)) == {SCHED + str(b), SCHED + str(b) + ":late"}, _keys(c, SCHED)
        assert rc.repair_season_seq(c) == 0, "저장 때 이미 맞았어야 한다"
        c.close()


def test_repair_keeps_person_roll_for_opener_it_opened():
    """ⓐ — 사람별로 마지막에 처리한 스냅숏이 다시 매김이 연 경계 스냅숏이면 상태 번호를 안 옮긴다(옮기면 다음 스냅숏이
    'same' 이라 그 시즌으로 넘기는 일을 잃는다)."""
    with Env() as env:
        c = env.conn()
        _feed(c, [(0, 4600, 90), (1, 2665, None)], repair_each=False)
        c.execute("UPDATE snapshots SET season_seq = 1, new_season = 0 WHERE id = (SELECT MAX(id) FROM snapshots)")
        c.commit()
        for s in rc._pending(c, True):                 # 옛 규칙 번호로 사람별 처리(다시 매김 앞)
            rc._person_one(c, s, [], None)
        assert _count(c, "elo_season_done") == 0
        assert rc.repair_season_seq(c) == 1
        assert _seqs(c) == [(1, 0), (2, 1)]
        assert json.loads(rc.get_state(c)["person_season"])["seq"] == 1, "경계 스냅숏을 연 번호로 상태를 옮겼다"
        rc.save_snapshot(c, _pt(3213), NOW + timedelta(days=2), ended_season=91)
        _proc(c, now=NOW + timedelta(days=2), ends=[])
        assert _count(c, "elo_season_done") == 30, "다음 스냅숏이 새 시즌으로 넘기지 못했다"
        c.close()


def test_repair_marks_sched_opener_without_marks_from_old_db():
    """[중]3 — 3.10.1 이 연 DB(시즌표 신호 opener 에 표시가 없다): 고칠 줄이 없어도 표시를 쓰고, 그 opener 뒤 점수 떨어짐이
    늦은 신호로 묶인다(다시 매김은 표시를 읽지 않고 루프 안에서 opener 종류를 계산한다)."""
    with Env() as env:
        c = env.conn()
        ids = _feed(c, [(0, 4600, 90), (1, 4590, 91)])
        c.execute("DELETE FROM collect_state WHERE key LIKE 'season_sched_open:%'")
        c.commit()
        assert _keys(c, SCHED) == {}
        assert rc.repair_season_seq(c) == 0, "고칠 줄이 없다"
        assert set(_keys(c, SCHED)) == {SCHED + str(ids[1])}, "고친 줄이 없어도 시즌표 신호 opener 마다 표시를 써야 한다"
        # 옛 규칙이 표시 없이 저장한 꼴: 점수 떨어짐이 새 시즌(seq 3)으로 잡혀 있다
        d = rc.save_snapshot(c, _pt(2665), NOW + timedelta(days=2))
        c.execute("DELETE FROM collect_state WHERE key LIKE 'season_sched_open:%'")
        c.execute("UPDATE snapshots SET season_seq = 3, new_season = 1 WHERE id = ?", (d,))
        c.commit()
        assert rc.repair_season_seq(c) == 1
        assert _seqs(c) == [(1, 0), (2, 1), (2, 0)], _seqs(c)
        assert SCHED + str(ids[1]) + ":late" in _keys(c, SCHED)
        c.close()


# ── 110 L2 — 팀컬러를 (이름, 엠블럼)으로 센 옆 표 tier_counts_em ───────────────────────────────────────────────

import teamcolor  # noqa: E402

EMB_BOOST, EMB_CREST = "teamcolorboost/b7.png", "crests/l7.png"
DUP = "Spartan"                      # config.TEAMCOLOR_DUP_NAMES 안(강화 하나 + 클럽 하나)
assert DUP in config.TEAMCOLOR_DUP_NAMES


def _em_rows(n_boost=3, n_crest=2, n_plain=4, n_noemb=2, n_none=1):
    """순위 1~: 겹치는 이름 강화 · 겹치는 이름 클럽 · 안 겹치는 이름(엠블럼 있음) · 이름만 있고 엠블럼 줄이 없는 사람 · 팀컬러 없음."""
    rows, r = [], 0
    for color, emb, k in ((DUP, EMB_BOOST, n_boost), (DUP, EMB_CREST, n_crest), ("리버풀", "crests/l1.png", n_plain),
                          ("리버풀", "", n_noemb), ("", "", n_none)):
        for _ in range(k):
            r += 1
            rows.append(ranker.RankRow(rank=r, profile_sn=700000 + r, nickname=f"e{r}", elo=4000.0 - r, team_value=1000,
                                       team_color=color, team_color_emblem=emb, formation="4-2-3-1"))
    return rows


def _em_table(c, sid):
    return {(t, k, key, e): n for t, k, key, e, n in c.execute(
        "SELECT tier, kind, key, emblem, n FROM tier_counts_em WHERE snapshot_id = ?", (sid,))}


def test_tier_counts_em_matches_old_table_110():
    """(스냅숏, tier, kind, key)마다 옆 표 n 의 합 = 옛 표 n · 겹치는 이름 하나에 엠블럼 둘 · 팀컬러는 있고 엠블럼 줄이 없는 사람은
    emblem "" · 팀컬러 없는 사람(key "")과 포메이션도 emblem ""."""
    with Env() as env:
        c = env.conn()
        sid = rc.save_snapshot(c, _em_rows(), NOW)
        old = {(t, k, key): n for t, k, key, n in c.execute(
            "SELECT tier, kind, key, n FROM tier_counts WHERE snapshot_id = ?", (sid,))}
        new = {}
        for (t, k, key, _e), n in _em_table(c, sid).items():
            new[(t, k, key)] = new.get((t, k, key), 0) + n
        assert new == old and old, (new, old)
        em = _em_table(c, sid)
        tier = config.RANK_TIERS[0]
        assert em[(tier, "team_color", DUP, EMB_BOOST)] == 3 and em[(tier, "team_color", DUP, EMB_CREST)] == 2, em
        assert em[(tier, "team_color", "리버풀", "")] == 2, "엠블럼 줄이 없는 사람을 emblem '' 로 세지 않았다"
        assert em[(tier, "team_color", "", "")] == 1 and em[(tier, "formation", "4-2-3-1", "")] == 12, em
        c.close()


def test_tier_counts_em_old_db_opens_and_backfills_every_start_110():
    """옛 버전이 연 DB(옆 표 없음)가 열리고 · 켤 때마다 '옆 표에 없고 원본이 남은 회차' 를 채운다(두 번째는 0줄) ·
    옛 버전이 그 사이에 쓴 회차가 끼어 있어도 다음 켤 때 채운다 · 원본이 지워진 회차는 못 채운다(이름 줄로 읽는다)."""
    with Env() as env:
        c = env.conn()
        a = rc.save_snapshot(c, _em_rows(), NOW - timedelta(days=3))
        b = rc.save_snapshot(c, _em_rows(), NOW - timedelta(days=2))
        c.execute("DROP TABLE tier_counts_em")          # 3.10.1 이 연 DB
        c.commit()
        c.close()
        c = env.conn()                                    # 다시 열면 표가 생긴다(CREATE IF NOT EXISTS)
        assert _count(c, "tier_counts_em") == 0
        out = rc.process_meta(c, NOW, season_ends=[])
        assert out["tier_em"] == 2 and _em_table(c, a) and _em_table(c, b), out
        assert rc.process_meta(c, NOW, season_ends=[])["tier_em"] == 0, "두 번째는 채울 것이 없다"
        # 3.10.1 로 되돌렸다 다시 켠 사이 쌓인 회차 — 옛 코드는 옛 표만 쓴다
        d = rc.save_snapshot(c, _em_rows(), NOW - timedelta(days=1))
        c.execute("DELETE FROM tier_counts_em WHERE snapshot_id = ?", (d,))
        c.commit()
        assert rc.process_meta(c, NOW, season_ends=[])["tier_em"] == 1 and _em_table(c, d)
        # 원본이 지워진 회차는 그대로(옛 표만)
        e = rc.save_snapshot(c, _em_rows(), NOW - timedelta(days=30))
        c.execute("DELETE FROM tier_counts_em WHERE snapshot_id = ?", (e,))
        rc.prune_raw(c, NOW)
        assert rc.process_meta(c, NOW, season_ends=[])["tier_em"] == 0 and not _em_table(c, e)
        c.close()


def test_tier_em_backfill_runs_before_prune_in_maintenance_110():
    """미리 채우기는 prune_raw 보다 먼저 — 원본이 지워지기 직전 회차도 옆 표가 채워진다."""
    with Env() as env:
        c = env.conn()
        sid = rc.save_snapshot(c, _em_rows(), NOW - timedelta(days=config.RANK_RAW_KEEP_DAYS + 1))
        c.execute("DELETE FROM tier_counts_em WHERE snapshot_id = ?", (sid,))
        c.commit()
        c.close()
        out = rc.maintenance(env.db, now_fn=lambda: NOW, season_ends=[])
        assert out["tier_em"] == 1 and out["pruned"] > 0, out
        c = env.conn()
        assert _em_table(c, sid), "원본이 지워지기 전에 채우지 못했다"
        c.close()


def _trend_env(c, old_days=(5, 4), new_days=(3, 2)):
    """옛 회차(옆 표 없음) + 새 회차(옆 표 있음) — 같은 사람들."""
    ids = []
    for d in old_days:
        sid = rc.save_snapshot(c, _em_rows(), NOW - timedelta(days=d))
        c.execute("DELETE FROM tier_counts_em WHERE snapshot_id = ?", (sid,))
        ids.append(sid)
    for d in new_days:
        ids.append(rc.save_snapshot(c, _em_rows(), NOW - timedelta(days=d)))
    c.commit()
    return ids


def test_rank_trend_series_splits_duplicate_names_and_connects_old_110():
    """화면에는 겹치는 이름만 엠블럼으로 갈라 보이고 나머지는 지금과 같다 · 옆 표 줄이 없는 옛 회차는 이름 줄 ·
    갈라지는 날 '반으로 떨어진' 꼴이 안 되게 이름 줄(옛 점 + 새 두 줄의 합)이 이어진다."""
    with Env() as env:
        c = env.conn()
        _trend_env(c)
        t = rc.rank_trend_series(c)
        tier = config.RANK_TIERS[0]
        sh = t.shares[(tier, "team_color")]
        boost, crest = teamcolor.label(DUP, EMB_BOOST), teamcolor.label(DUP, EMB_CREST)
        assert boost in sh and crest in sh and DUP in sh, sorted(sh)
        assert sh[boost][:2] == [0.0, 0.0] and sh[boost][2] > 0, "옛 회차에는 갈린 줄이 없다"
        assert abs(sh[DUP][0] - 5 * 100 / 12) < 1e-6, "옛 회차 이름 줄 = 두 팀컬러의 합"
        assert all(abs(sh[DUP][i] - (sh[boost][i] + sh[crest][i])) < 1e-6 for i in (2, 3)), "새 회차 이름 줄 = 두 줄의 합"
        assert "리버풀" in sh and not any(k.startswith("리버풀 ·") for k in sh), "겹치지 않는 이름은 그대로"
        assert abs(sum(v[3] for k, v in sh.items() if k != DUP) - 100) < 1e-6, "분모가 이름 줄까지 합쳐 부풀었다"
        # 모두 새 회차면 이름 줄 없이 갈린 줄만
        c.close()
    with Env() as env:
        c = env.conn()
        _trend_env(c, old_days=(), new_days=(3, 2))
        sh = rc.rank_trend_series(c).shares[(config.RANK_TIERS[0], "team_color")]
        assert DUP not in sh and teamcolor.label(DUP, EMB_BOOST) in sh, sorted(sh)
        c.close()


def test_meta_trend_splits_only_when_both_snapshots_have_em_110():
    """[메타 변화]와 주간 요약이 같이 쓰는 meta_trend — 두 회차 다 옆 표가 있으면 겹치는 이름을 갈라 비교하고,
    한쪽이라도 없으면 이름 하나로 합쳐 비교한다(갈라진 줄이 '새로 나타남' 으로 읽히지 않게). 두 읽기 함수가 같은 규칙."""
    with Env() as env:
        c = env.conn()
        _trend_env(c, old_days=(8,), new_days=(1,))          # 7일 전(옛) vs 지금(새)
        mt = rc.meta_trend(c, config.RANK_TIERS[0])
        keys = {r.key for r in mt.rows["team_color"]}
        assert DUP in keys and teamcolor.label(DUP, EMB_BOOST) not in keys, keys
        row = next(r for r in mt.rows["team_color"] if r.key == DUP)
        assert (row.now_n, row.then_n) == (5, 5), row
        c.close()
    with Env() as env:
        c = env.conn()
        _trend_env(c, old_days=(), new_days=(8, 1))
        mt = rc.meta_trend(c, config.RANK_TIERS[0])
        keys = {r.key for r in mt.rows["team_color"]}
        assert teamcolor.label(DUP, EMB_BOOST) in keys and teamcolor.label(DUP, EMB_CREST) in keys and DUP not in keys, keys
        t = rc.rank_trend_series(c)                           # 같은 갈림
        assert teamcolor.label(DUP, EMB_BOOST) in t.shares[(config.RANK_TIERS[0], "team_color")]
        c.close()


def test_meta_trend_window_series_for_spark_110():
    """110 U10 — meta_trend 가 비교 창(then~now) 스냅숏마다 키별 인원과 분모를 같이 낸다(7일 추이 선 재료 · 같은 옆 표 읽기).
    줄의 now_n·then_n 은 창의 양 끝 값과 같다."""
    with Env() as env:
        c = env.conn()
        rc.save_snapshot(c, _em_rows(n_plain=8), NOW - timedelta(days=11))   # 비교 창 앞 — 선에 들어오면 안 된다
        for i in range(8):
            rc.save_snapshot(c, _em_rows(n_plain=4 + i), NOW - timedelta(days=8 - i))
        mt = rc.meta_trend(c, config.RANK_TIERS[0])
        assert not mt.collecting and mt.split and mt.now_id and mt.then_id
        s = mt.series["team_color"]["리버풀"]
        assert s == [6 + i for i in range(8)], s
        assert mt.totals["team_color"] == [12 + i for i in range(8)], mt.totals
        row = next(r for r in mt.rows["team_color"] if r.key == "리버풀")
        assert (row.then_n, row.now_n) == (s[0], s[-1]), row
        assert set(mt.series) == {"team_color", "formation"}
        c.close()


def test_rank_trend_series():
    """랭킹 추이(P2) — 지금 시즌만 · 하루에 둘이면 그날 마지막 · 원본을 지워도(14일) 집계로 그린다 · 비율의 분모는 구간 인원."""
    assert rc.rank_trend_series(None).taken == []
    with Env() as env:
        c = env.conn()
        assert rc.rank_trend_series(c).taken == [], "스냅숏 없음"
        full = [_row(r, color="팀A" if r <= 150 else "", formation="4-4-2" if r % 2 else "4-3-3")
                for r in range(1, 1201)]
        rc.save_snapshot(c, full, NOW - timedelta(days=5))                 # 지난 시즌(아래에서 인원이 절반 밑으로)
        rc.save_snapshot(c, full[:500], NOW - timedelta(days=3))           # 새 시즌 첫 스냅숏
        rc.save_snapshot(c, [_row(r, elo=4990.0 - r) for r in range(1, 501)], NOW - timedelta(days=2, hours=5))  # 같은 날 앞 것 — 버린다
        later = [_row(r, elo=4500.0 - r, color="팀A" if r <= 50 else "팀B") for r in range(1, 501)]
        rc.save_snapshot(c, later, NOW - timedelta(days=2))
        rc.prune_raw(c, NOW + timedelta(days=30))                          # 원본은 다 지워져도
        t = rc.rank_trend_series(c)
        assert [x[:10] for x in t.taken] == [(NOW - timedelta(days=3)).date().isoformat(),
                                            (NOW - timedelta(days=2)).date().isoformat()], t.taken
        assert t.cuts[1] == [4999.0, 4499.0] and t.cuts[200] == [4800.0, 4300.0], t.cuts
        assert 1000 not in t.cuts, "목록이 1,000위까지 안 가면 그 컷은 없다(화면은 빈 계열을 건너뛴다)"
        top = t.shares[(200, "team_color")]
        assert top["팀A"] == [75.0, 25.0] and top[""][0] == 25.0 and top["팀B"] == [0.0, 75.0], top
        assert t.shares[(1000, "team_color")]["팀B"] == [0.0, 100.0], "201~1,000 구간 — 분모는 그 구간 인원(300)"
        assert t.value_avg[200] == [1000, 1000] and t.value_median[1000] == [1000, 1000]
        c.close()


def test_prune_keeps_aggregates():
    with Env() as env:
        c = env.conn()
        keep = config.RANK_RAW_KEEP_DAYS
        old = rc.save_snapshot(c, [_row(1), _row(2)], NOW - timedelta(days=keep, hours=1))
        new = rc.save_snapshot(c, [_row(1), _row(2)], NOW - timedelta(days=keep - 1))
        assert rc.prune_raw(c, NOW) == 2
        left = {r[0] for r in c.execute("SELECT DISTINCT snapshot_id FROM snapshot_rows")}
        assert left == {new}, left
        assert rc.cut_elo(c, old) == {1: 4999.0}, "집계까지 지웠다"
        assert _count(c, "snapshots") == 2
        c.close()


def test_collect_prunes_old_raw():
    with Env() as env:
        c = env.conn()
        old = rc.save_snapshot(c, [_row(1)], NOW - timedelta(days=config.RANK_RAW_KEEP_DAYS + 1))
        c.close()
        assert rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW).kind == "ok"
        c = env.conn()
        assert c.execute("SELECT COUNT(*) FROM snapshot_rows WHERE snapshot_id=?", (old,)).fetchone()[0] == 0
        assert _count(c, "snapshot_rows") == 40
        c.close()


def test_queries_use_indexes():
    # 규칙: 새 쿼리는 TEMP B-TREE(통째 정렬)가 없어야 한다 — 원본이 14일 × 1만 행
    with Env() as env:
        c = env.conn()
        for sql, args in [("SELECT row_count, season_seq, ended_season FROM snapshots "
                           "ORDER BY taken_at DESC, id DESC LIMIT 1", ()),
                          ("SELECT MAX(taken_at) AS t FROM snapshots", ()),
                          ("DELETE FROM snapshot_rows WHERE snapshot_id IN "
                           "(SELECT id FROM snapshots WHERE taken_at < ?)", ("x",)),
                          ("SELECT * FROM snapshot_rows WHERE profile_sn = ?", (1,))]:
            plan = " | ".join(r[3] for r in c.execute("EXPLAIN QUERY PLAN " + sql, args))
            assert "TEMP B-TREE" not in plan and "SCAN snapshot_rows" not in plan, (sql, plan)
        c.close()


# ── 3단계: 앱 연결 ─────────────────────────────────────────────────────────

def _snap(env, when, people=40, color_of=None, emblem_of=None):
    c = env.conn()
    rows = [_row(r, color=(color_of or {}).get(r, "")) for r in range(1, people + 1)]
    for r in rows:
        r.team_color_emblem = (emblem_of or {}).get(r.rank, "")
    sid = rc.save_snapshot(c, rows, when)
    c.close()
    return sid


def test_snapshot_colors_from_fresh_snapshot_only():
    with Env() as env:
        assert rc.snapshot_colors({"n1"}, env.db, NOW) is None, "스냅숏이 없는데 뭔가 줬다"
        assert not env.db.exists(), "없는 rank.db 를 만들었다(수집을 안 켠 사람에게 빈 파일)"
        _snap(env, NOW - timedelta(hours=25), color_of={1: "옛날"})
        assert rc.snapshot_colors({"n1"}, env.db, NOW) is None, "간격(24h) 지난 스냅숏을 썼다"
        _snap(env, NOW - timedelta(hours=2), color_of={1: "네덜란드", 3: "Spartan"},
              emblem_of={1: "countries/14.png", 2: "crests/x.png", 3: "crests/l130634.png"})
        colors, taken = rc.snapshot_colors({"n1", "n2", "n3", "밖"}, env.db, NOW)
        assert taken == NOW - timedelta(hours=2), taken
        # 팀컬러 없는 행은 구단가치·엠블럼 없음 · 목록에 없으면 '랭킹 밖' · 엠블럼은 옆 표에서 붙여 읽는다(2.2.1)
        assert colors == {"n1": ("네덜란드", 1000, "countries/14.png"), "n2": ("", None, ""),
                          "n3": ("Spartan", 1000, "crests/l130634.png"), "밖": ("", None, "")}, colors
        c = env.conn()
        assert _count(c, "snapshot_emblems") == 2, "팀컬러가 없는 행(n2)의 엠블럼까지 적었다"
        rc.prune_raw(c, NOW + timedelta(days=30))   # 원본이 지워진 스냅숏은 못 쓴다
        assert _count(c, "snapshot_emblems") == 0, "원본을 지우면서 엠블럼을 남겼다"
        c.close()
        assert rc.fresh_snapshot(env.db, NOW) is None


def test_snapshot_emblems_beside_rows_old_version_still_writes():
    # 옛 버전(2.1.1 이하)이 새 DB 로 수집해도 된다 — snapshot_rows 는 그대로 16칸(T13) · 옛 버전이 원본만 지우고 남긴
    # 엠블럼 줄은 snapshot_rows 에 없는 snapshot_id 로 지운다(snapshots 는 영구라 날짜로는 안 잡힌다)
    with Env() as env:
        sid = _snap(env, NOW - timedelta(hours=2), color_of={1: "X"}, emblem_of={1: "crests/a.png"})
        c = env.conn()
        assert len(c.execute("PRAGMA table_info(snapshot_rows)").fetchall()) == 16
        c.execute("INSERT INTO snapshot_rows VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (sid, 99, 99, "옛", None, None, None, 0, 0, 0, "", None, "", None, None, None))
        c.execute("DELETE FROM snapshot_rows WHERE snapshot_id = ?", (sid,))   # 옛 prune_raw — 엠블럼은 그대로
        c.commit()
        assert _count(c, "snapshot_emblems") == 1
        rc.prune_raw(c, NOW)   # 날짜 조건엔 안 걸리는 스냅숏
        assert _count(c, "snapshot_emblems") == 0, "옛 버전이 남긴 엠블럼 줄을 안 지웠다"
        c.close()


def test_list_read_is_shared_waiter_uses_collect_snapshot():
    # 수집이 읽는 동안 팀컬러가 오면 기다렸다 그 스냅숏을 쓴다 — 같은 500쪽을 두 번 읽지 않는다
    with Env() as env:
        world = World(200, sleep=0.02)
        res = {}
        t = threading.Thread(target=lambda: res.setdefault(
            "out", rc.collect(db_path=env.db, fetch=world, pages=10, now_fn=lambda: NOW)))
        t.start()
        for _ in range(100):
            if world.calls:
                break
            time.sleep(0.01)
        waited = []
        got, w = rc.acquire_list_read(on_wait=lambda: waited.append(True))
        try:
            assert got and w and waited == [True], (got, w, waited)
            assert res["out"].kind == "ok", "차례를 얻었는데 수집이 아직 안 끝났다"
            assert rc.snapshot_colors({"n1"}, env.db, NOW) is not None
        finally:
            rc.release_list_read()
        t.join(5)
        assert len(world.calls) == 10, world.calls


def test_collect_after_waiting_skips_when_snapshot_appeared():
    with Env() as env:
        got, _ = rc.acquire_list_read()
        assert got
        res = {}
        t = threading.Thread(target=lambda: res.setdefault(
            "out", rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW)))
        t.start()
        time.sleep(0.3)
        assert t.is_alive(), "목록 읽기 차례를 기다리지 않았다"
        _snap(env, NOW)   # 기다리는 사이 팀컬러 쪽이 스냅숏을 남겼다
        rc.release_list_read()
        t.join(5)
        assert res["out"].kind == "fresh", res["out"]
        c = env.conn()
        assert _count(c, "snapshots") == 1
        c.close()
        # 대조군 — 기다리지 않았으면(차례가 비어 있으면) 간격과 무관하게 그대로 읽는다(예약은 부르는 쪽 몫)
        assert rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW).kind == "ok"


def test_collect_waiting_can_be_cancelled():
    with Env() as env:
        got, _ = rc.acquire_list_read()
        try:
            ev = threading.Event()
            threading.Timer(0.2, ev.set).start()
            out = rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW, cancel=ev)
            assert out.kind == "cancelled", out
        finally:
            rc.release_list_read()


def _pages(world, n):
    return {p: world(p) for p in range(1, n + 1)}


def test_save_from_pages_only_when_collect_on_and_due():
    with Env(collect="0") as env:
        pages = _pages(World(40), 2)
        assert rc.save_from_pages(pages, NOW, pages=2, db_path=env.db, now_fn=lambda: NOW) is None
        assert not env.db.exists(), "수집이 꺼졌는데 rank.db 를 만들었다"
        env.write(collect="1")
        out = rc.save_from_pages(pages, NOW, pages=2, db_path=env.db, now_fn=lambda: NOW)
        assert out is not None and (out.kind, out.rows) == ("ok", 40), out
        c = env.conn()
        assert rc.get_state(c)["last_success_at"] == NOW.isoformat()
        assert _count(c, "collect_lock") == 0
        c.close()
        # 간격 안이면 또 저장하지 않는다
        assert rc.save_from_pages(pages, NOW, pages=2, db_path=env.db, now_fn=lambda: NOW) is None
        # 구조 변경은 실패로 센다(저장 안 함)
        later = NOW + timedelta(days=2)
        bad = _pages(World(40), 2)
        bad[2].rows[0].profile_sn = None
        out = rc.save_from_pages(bad, later, pages=2, db_path=env.db, now_fn=lambda: later)
        assert out.kind == "failed", out
        c = env.conn()
        assert _count(c, "snapshots") == 1 and rc.get_state(c)["fail_count"] == "1"
        c.close()
        # 빈 쪽은 일시적일 수 있어 세지 않는다(저장도 안 함) — 수집이 다시 받아 판정한다
        later2 = later + timedelta(days=2)
        empty = _pages(World(40), 2)
        empty[2].rows.clear()
        assert rc.save_from_pages(empty, later2, pages=2, db_path=env.db, now_fn=lambda: later2) is None
        c = env.conn()
        assert _count(c, "snapshots") == 1 and rc.get_state(c)["fail_count"] == "1", "빈 쪽을 실패로 셌다"
        c.close()


def test_set_enabled_at_writes_env_and_rank_db_copy():
    with Env(collect="0") as env:
        c = env.conn()
        rc.set_enabled(c, False, "blocked")       # D6 로 꺼진 사본 — .env 만 켜면 계속 disabled
        c.close()
        rc.set_enabled_at(True, db_path=env.db)
        assert config.RANK_COLLECT and "FIFA_RANK_COLLECT=1" in config.ENV_PATH.read_text(encoding="utf-8")
        c = env.conn()
        assert rc.get_state(c)["enabled"] == "1"
        c.close()
        out = rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW)
        assert out.kind == "ok", out
        rc.set_enabled_at(False, "user", db_path=env.db)
        c = env.conn()
        assert rc.get_state(c)["enabled"] == "0" and not config.RANK_COLLECT
        c.close()
    with Env(collect="0") as env:
        rc.set_enabled_at(False, "user", db_path=env.db)
        assert not env.db.exists(), "끄기만 했는데 rank.db 를 만들었다"


def test_web_data_off_turns_collect_off():
    with Env() as env:
        config.read_env_switches()
        assert config.RANK_COLLECT
        config.set_web_data(False)
        text = config.ENV_PATH.read_text(encoding="utf-8")
        assert "FIFA_RANK_COLLECT=0" in text and not config.RANK_COLLECT, text
        config.set_web_data(True)   # 웹 데이터를 다시 켜도 수집은 꺼진 채(다시 묻는다)
        assert config.read_env_switches() == (True, False)


def test_delete_db_and_pending_marker():
    with Env() as env:
        _snap(env, NOW)
        assert env.db.exists()
        assert rc.delete_db(env.db) is True
        assert not any(env.dir.glob("rank.db*")), list(env.dir.iterdir())
        # 다른 실행본이 열고 있다 — 지우지 못하면 표시를 남기고 다음에 켤 때 지운다
        _snap(env, NOW)
        orig = Path.unlink

        def busy(self, missing_ok=False):
            if self.name == "rank.db":
                raise PermissionError("열려 있음")
            return orig(self, missing_ok=missing_ok)
        Path.unlink = busy
        try:
            assert rc.delete_db(env.db) is False
        finally:
            Path.unlink = orig
        assert env.db.exists() and (env.dir / "rank.db.delete-pending").exists()
        assert rc.delete_pending(env.db) is True
        assert not env.db.exists() and not (env.dir / "rank.db.delete-pending").exists()
        assert rc.delete_pending(env.db) is False   # 표시가 없으면 아무것도 안 한다
        _snap(env, NOW)
        assert rc.delete_pending(env.db) is False and env.db.exists(), "표시 없이 지웠다"


def test_read_status_does_not_create_db():
    with Env() as env:
        assert rc.read_status(env.db) == {} and not env.db.exists()
        _snap(env, NOW, people=30)
        st = rc.read_status(env.db)
        assert (st["snapshots"], st["last_rows"], st["last_taken_at"]) == (1, 30, NOW.isoformat()), st


def test_elo_history_store():
    import store
    d = Path(tempfile.mkdtemp())
    try:
        c = store.open_db(d / "f.db")
        assert store.save_elo(c, "o1", 1500.0, 30, profile_sn=9, nickname="가", taken_at=NOW)
        assert not store.save_elo(c, "o1", 1500.0, 30, taken_at=NOW + timedelta(hours=1)), "같은 값을 또 적었다"
        assert store.save_elo(c, "o1", 1510.0, 28, taken_at=NOW + timedelta(hours=2))
        assert store.save_elo(c, "o2", 1400.0, None, taken_at=NOW)
        h = store.elo_history(c, "o1")
        assert [(r["elo"], r["rank"], r["source"]) for r in h] == [(1500.0, 30, "search"), (1510.0, 28, "search")], h
        assert h[0]["profile_sn"] == 9 and h[0]["nickname"] == "가"
        assert store.clear_elo(c, keep_ouid="o1") == 1 and len(store.elo_history(c, "o1")) == 2
        assert store.clear_elo(c) == 2 and store.elo_history(c, "o1") == []
        plan = " | ".join(r[3] for r in c.execute(
            "EXPLAIN QUERY PLAN SELECT elo, rank FROM elo_history WHERE ouid = ? ORDER BY taken_at DESC LIMIT 1",
            ("o1",)))
        assert "TEMP B-TREE" not in plan and "SCAN" not in plan, plan
        c.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ── 9단계: ELO 따라가기 (1.3.1) ──────────────────────────────────────────────

def _fifa(env):
    import store
    return store.open_db(env.fifa)


def test_track_list_caps_at_five():
    import store
    with Env() as env:
        c = _fifa(env)
        for i in range(config.ELO_TRACK_MAX):
            store.track_add(c, f"o{i}", 900000 + i, f"n{i}")
        store.track_add(c, "o0", None, "새이름")            # 이미 있는 계정은 자리를 안 먹는다(번호는 그대로)
        try:
            store.track_add(c, "ox", 1, "x")
            raise AssertionError(f"{config.ELO_TRACK_MAX + 1}명째를 받았다")
        except store.TrackFull:
            pass
        lst = store.track_list(c)
        assert len(lst) == config.ELO_TRACK_MAX and lst[0]["nickname"] == "새이름" and lst[0]["profile_sn"] == 900000
        store.track_remove(c, "o1")
        store.track_add(c, "ox", 1, "x")                     # 하나 빼면 다시 들어간다
        c.close()


def test_sync_tracked_elo_only_tracked_and_idempotent():
    import store
    with Env() as env:
        _snap(env, NOW - timedelta(days=1), people=40)
        _snap(env, NOW, people=40)
        c = _fifa(env)
        store.track_add(c, "me", 900003, "n3")
        store.save_elo(c, "searched", 4000.0, 7, profile_sn=900007, taken_at=NOW)   # 검색만 한 계정
        c.close()
        r = env.conn()
        assert rc.sync_tracked_elo(r, env.fifa) == 2
        assert rc.sync_tracked_elo(r, env.fifa) == 0, "두 번째에 또 적었다(멱등 아님)"
        r.close()
        c = _fifa(env)
        h = store.elo_history(c, "me")
        assert [(x["rank"], x["elo"], x["source"], x["team_value"]) for x in h] == [(3, 4997.0, "snapshot", 1000)] * 2, h
        assert [x["source"] for x in store.elo_history(c, "searched")] == ["search"], "목록 밖 계정까지 옮겼다"
        c.close()


def test_elo_team_value_fills_old_rows_and_clears_with_elo():
    """55 V1 — 구단가치는 elo_history 의 열. 55 전에 넣은 스냅숏 줄(구단가치 없음)은 다음 회차에 채우고 줄은 안 늘린다 ·
    이미 있는 값은 안 덮는다 · 같은 점수라도 구단가치가 바뀌면 검색 줄을 새로 적는다 · ELO 지우기가 같이 지운다."""
    import store
    d = Path(tempfile.mkdtemp())
    try:
        c = store.open_db(d / "f.db")
        t = NOW.isoformat()
        assert store.save_elo_snapshots(c, "o", [(t, 4100.0, 5, 1, "n", None)]) == 1
        assert store.save_elo_snapshots(c, "o", [(t, 4100.0, 5, 1, "n", 777)]) == 0, "구단가치만 채웠는데 새 줄로 셌다"
        assert store.save_elo_snapshots(c, "o", [(t, 4100.0, 5, 1, "n", 999)]) == 0
        assert [r["team_value"] for r in store.elo_history(c, "o")] == [777], "빈 구단가치를 못 채웠거나 있는 값을 덮었다"
        assert store.save_elo(c, "o", 4000.0, 9, taken_at=NOW, team_value=10)
        assert store.save_elo(c, "o", 4000.0, 9, taken_at=NOW + timedelta(hours=1), team_value=11), \
            "구단가치가 바뀌었는데 같은 값이라 안 적었다"
        assert not store.save_elo(c, "o", 4000.0, 9, taken_at=NOW + timedelta(hours=2), team_value=11)
        store.clear_elo(c)
        assert c.execute("SELECT COUNT(*) FROM elo_history WHERE team_value IS NOT NULL").fetchone()[0] == 0
        c.close()
        # 옛 DB(열 없음)는 열 때 늘린다 — 옛 버전처럼 열 이름을 적어 넣은 줄도 그대로 읽힌다
        old = sqlite3.connect(d / "old.db")
        old.execute("CREATE TABLE elo_history (ouid TEXT NOT NULL, profile_sn INTEGER, nickname TEXT,"
                    " taken_at TEXT NOT NULL, elo REAL NOT NULL, rank INTEGER, source TEXT NOT NULL)")
        old.execute("INSERT INTO elo_history (ouid, profile_sn, nickname, taken_at, elo, rank, source)"
                    " VALUES ('o', 1, 'n', ?, 4000.0, 3, 'search')", (t,))
        old.commit()
        old.close()
        c = store.open_db(d / "old.db")
        assert [(r["elo"], r["team_value"]) for r in store.elo_history(c, "o")] == [(4000.0, None)]
        c.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_sync_survives_prune_and_new_track_gets_14_days():
    import store
    with Env() as env:
        for d in range(3):
            _snap(env, NOW - timedelta(days=2 - d), people=40)
        c = _fifa(env)
        store.track_add(c, "late", 900005, "n5")      # 스냅숏이 쌓인 뒤 넣은 계정 — 다음 회차에 지난 것까지
        c.close()
        r = env.conn()
        assert rc.sync_tracked_elo(r, env.fifa) == 3
        rc.prune_raw(r, NOW + timedelta(days=config.RANK_RAW_KEEP_DAYS + 5))
        assert _count(r, "snapshot_rows") == 0
        r.close()
        c = _fifa(env)
        assert len(store.elo_history(c, "late")) == 3, "원본을 지운 뒤 ELO 기록이 사라졌다(R11)"
        c.close()


def test_sync_finds_profile_by_nickname_when_missing():
    import store
    with Env() as env:
        _snap(env, NOW, people=40)
        c = _fifa(env)
        store.track_add(c, "me", None, "n12")
        c.close()
        r = env.conn()
        assert rc.sync_tracked_elo(r, env.fifa) == 1
        r.close()
        c = _fifa(env)
        assert store.track_list(c)[0]["profile_sn"] == 900012
        c.close()


def test_sync_skips_when_fifa_locked():
    import sqlite3
    import store
    with Env() as env:
        _snap(env, NOW, people=40)
        c = _fifa(env)
        store.track_add(c, "me", 900003, "n3")
        c.close()
        hold = sqlite3.connect(str(env.fifa))
        hold.execute("BEGIN EXCLUSIVE")
        saved = store.OPEN_TIMEOUT_S
        store.OPEN_TIMEOUT_S = 0.2
        try:
            r = env.conn()
            assert rc.sync_tracked_elo(r, env.fifa) == 0
            r.close()
            # 회차 전체도 성공으로 끝난다
            out = rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW + timedelta(days=2))
            assert out.kind == "ok", out
        finally:
            store.OPEN_TIMEOUT_S = saved
            hold.rollback()
            hold.close()


def test_sync_cancel_stops_between_accounts():
    import store
    with Env() as env:
        _snap(env, NOW, people=40)
        c = _fifa(env)
        store.track_add(c, "a", 900001, "n1")
        store.track_add(c, "b", 900002, "n2")
        c.close()
        ev = threading.Event()
        ev.set()
        r = env.conn()
        assert rc.sync_tracked_elo(r, env.fifa, cancel=ev) == 0
        r.close()
        # 끊은 뒤 바로 지우기가 잠금 없이 된다
        c = _fifa(env)
        store.clear_elo(c)
        c.close()


def test_both_entry_points_sync_tracked_elo():
    import store
    with Env() as env:
        c = _fifa(env)
        store.track_add(c, "me", 900003, "n3")
        c.close()
        assert rc.collect(db_path=env.db, fetch=World(40), pages=2, now_fn=lambda: NOW).kind == "ok"
        c = _fifa(env)
        assert len(store.elo_history(c, "me")) == 1, "수집 회차 끝에서 안 옮겼다"
        c.close()
        later = NOW + timedelta(days=1, hours=1)
        w = World(40)
        results = {p: w(p) for p in (1, 2)}
        out = rc.save_from_pages(results, later, pages=2, db_path=env.db, now_fn=lambda: later)
        assert out is not None and out.kind == "ok", out
        c = _fifa(env)
        assert len(store.elo_history(c, "me")) == 2, "팀컬러 목록 저장 끝에서 안 옮겼다"
        c.close()


def test_clear_elo_keeps_mine_including_snapshot_points_and_track():
    import store
    with Env() as env:
        _snap(env, NOW, people=40)
        c = _fifa(env)
        store.track_add(c, "me", 900003, "n3")
        store.track_add(c, "other", 900004, "n4")
        c.close()
        r = env.conn()
        rc.sync_tracked_elo(r, env.fifa)
        r.close()
        c = _fifa(env)
        store.clear_elo(c, keep_ouid="me")
        assert len(store.elo_history(c, "me")) == 1 and store.elo_history(c, "other") == []
        assert [t["ouid"] for t in store.track_list(c)] == ["me"], "지운 계정이 따라가기에 남았다"
        c.close()


def test_save_elo_compares_only_with_last_search_row():
    import store
    d = Path(tempfile.mkdtemp())
    try:
        c = store.open_db(d / "f.db")
        assert store.save_elo(c, "o", 4000.0, 9, taken_at=NOW)
        store.save_elo_snapshots(c, "o", [((NOW + timedelta(hours=1)).isoformat(), 4100.0, 5, 1, "n", None)])
        assert not store.save_elo(c, "o", 4000.0, 9, taken_at=NOW + timedelta(hours=2)), \
            "마지막 줄이 스냅숏이라 같은 검색 값을 또 적었다"
        # 같은 초 같은 출처는 DB 가 막는다 — 예외 없이 False
        assert not store.save_elo(c, "o", 4200.0, 3, taken_at=NOW)
        c.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_old_db_with_duplicate_elo_rows_opens():
    import sqlite3
    import store
    d = Path(tempfile.mkdtemp())
    try:
        p = d / "old.db"
        c = sqlite3.connect(str(p))
        c.execute("CREATE TABLE elo_history (ouid TEXT NOT NULL, profile_sn INTEGER, nickname TEXT,"
                  " taken_at TEXT NOT NULL, elo REAL NOT NULL, rank INTEGER, source TEXT NOT NULL)")
        c.executemany("INSERT INTO elo_history VALUES (?,?,?,?,?,?,?)",
                      [("o", 1, "n", "2026-10-01T00:00:00", 1.0, 1, "search")] * 3)
        c.commit()
        c.close()
        c = store.open_db(p)
        assert len(store.elo_history(c, "o")) == 1
        c.close()
        c = store.open_db(p)          # 두 번째 열기는 정리를 다시 안 한다(인덱스가 있다)
        c.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_open_rank_db_ro_does_not_create_and_reads():
    with Env() as env:
        assert rc.open_rank_db_ro(env.db) is None and not env.db.exists()
        _snap(env, NOW - timedelta(days=1), people=1200)
        _snap(env, NOW, people=1200)
        r = rc.open_rank_db_ro(env.db)
        s = rc.cut_series(r)
        assert [e for _, e in s[200]] == [4800.0, 4800.0] and len(s[1000]) == 2, s
        assert rc.season_start_by_snapshots(r) == (NOW - timedelta(days=1)).isoformat()
        try:
            r.execute("DELETE FROM snapshots")
            raise AssertionError("읽기 전용인데 지워졌다")
        except Exception as e:
            assert "readonly" in str(e).lower() or "read-only" in str(e).lower() or "query_only" in str(e).lower(), e
        r.close()
        assert rc.delete_db(env.db), "읽기 연결을 닫았는데 못 지웠다"

# ── 2.3.1 랭커 메타 — 기준 시각 · 안 바뀐 데이터 · 따라잡기 처리 · 사람별 표 · 지우기 ────────────────

T0 = datetime(2026, 10, 10, 9, 0)
ENDS = ["2026-08-27", "2026-10-01"]       # 끝난 시즌 종료일 — 지금 시즌은 10-01 시작


def _p(sn, grade=2, elo=3000.0, games=10, value=1000, nick=None):
    return ranker.RankRow(rank=sn, profile_sn=sn, nickname=nick or f"p{sn}", elo=elo, grade=grade, win=games,
                          team_value=value)


def _msnap(c, when, rows, ref=None, ended=None):
    return rc.save_snapshot(c, rows, when, ended_season=ended, ref_time=ref)


def _proc(c, now=datetime(2026, 12, 1), ends=ENDS):
    return rc.process_meta(c, now, season_ends=ends)


def _rows_of(c, table):
    return [dict(r) for r in c.execute(f"SELECT * FROM {table}")]


def _res(page, ref, date=DATE):
    return ranker.RankPageResult(page, [_row(page)], date, ref)


def test_parse_ref_time_iso():
    html = '<p class="rank_advice">※ 2026-10-07 07:00:00 기준 데이터로 현재와 다를 수 있으며</p>'
    assert ranker.parse_ref_time(html) == "2026-10-07T07:00:00"       # taken_at 과 같은 꼴(공백 → T)
    assert ranker.parse_ref_time("<p>점검 중</p>") is None and ranker.parse_ref_time("") is None


def test_ref_time_decides_straddle_when_every_page_has_it():
    ref = "2026-10-07T06:00:00"
    h13, h14 = "Sun, 04 Oct 2026 13:59:59 GMT", "Sun, 04 Oct 2026 14:00:01 GMT"
    try:
        rc.rows_from_pages({1: _res(1, ref), 2: _res(2, "2026-10-07T07:00:00")}, 2)
        raise AssertionError("같은 시(時)인데 기준 시각이 달라 두 데이터가 섞였다(R3)")
    except rc.Straddle as e:
        assert "갱신" in str(e)
    rows, _ = rc.rows_from_pages({1: _res(1, ref, h13), 2: _res(2, ref, h14)}, 2)   # 시는 걸쳤지만 데이터는 하나
    assert len(rows) == 2
    try:
        rc.rows_from_pages({1: _res(1, ref, h13), 2: _res(2, None, h14)}, 2)        # 하나라도 없으면 Date 의 시
        raise AssertionError("기준 시각이 빠진 쪽이 있는데 Date 규칙을 안 썼다")
    except rc.Straddle as e:
        assert "정각" in str(e)
    assert rc.round_ref({1: _res(1, ref), 2: _res(2, ref)}) == ref
    assert rc.round_ref({1: _res(1, ref), 2: _res(2, None)}) is None


def test_same_data_reads_one_page_and_is_not_counted():
    with Env() as env:
        w = World(200)
        w.ref = "2026-10-04T21:00:00"
        assert rc.collect(db_path=env.db, fetch=w, pages=10, now_fn=lambda: NOW).kind == "ok"
        later = NOW + timedelta(days=1)
        for i, when in enumerate((later, later + timedelta(hours=1))):
            w2 = World(200)
            w2.ref = w.ref
            out = rc.collect(db_path=env.db, fetch=w2, pages=10, now_fn=lambda: when)
            assert out.kind == "same" and w2.calls == [1], (out, w2.calls)   # 나머지 쪽은 요청 0(U3)
            st = rc.get_state(env.conn())
            assert st.get("fail_count") in (None, "0") and not st.get("retry_at"), "안 바뀐 데이터를 실패로 셌다"
            assert st["same_since"] == later.isoformat(), "처음 같다고 본 시각이 아니다"
            assert rc.is_due(env.conn(), when + timedelta(hours=1)), "다음 확인에 다시 보지 않는다"
        w3 = World(200)
        w3.ref = "2026-10-05T21:00:00"
        assert rc.collect(db_path=env.db, fetch=w3, pages=10, now_fn=lambda: later + timedelta(hours=2)).kind == "ok"
        c = env.conn()
        assert rc.get_state(c)["same_since"] == "", "저장했는데 '멈춰 있음'이 남았다"
        assert [(m["ref_time"], m["rank_gaps"]) for m in _rows_of(c, "snapshot_meta")] == \
            [(w.ref, 0), (w3.ref, 0)]
        # 팀컬러 목록이 읽은 500쪽 — 같은 판정으로 저장 안 함
        results = {p: w3(p) for p in range(1, 11)}
        n = _count(c, "snapshots")
        assert rc.save_from_pages(results, later + timedelta(days=3), pages=10, db_path=env.db,
                                  now_fn=lambda: later + timedelta(days=3)) is None
        assert _count(c, "snapshots") == n
        w3.ref = "2026-10-08T21:00:00"
        results = {p: w3(p) for p in range(1, 11)}
        out = rc.save_from_pages(results, later + timedelta(days=3), pages=10, db_path=env.db,
                                 now_fn=lambda: later + timedelta(days=3), season_ends=ENDS)
        assert out is not None and out.kind == "ok"
        assert rc.last_ref_time(c) == w3.ref and _count(c, "elo_hist") > 0, "save_from_pages 길이 meta·처리를 안 거쳤다"
        c.close()


def test_rank_gaps():
    assert rc.rank_gaps([_p(1), _p(2), _p(4), _p(5)]) == 1 and rc.rank_gaps([]) == 0


def test_process_meta_catches_up_old_version_snapshots_once():
    with Env() as env:
        c = env.conn()
        rows = [_p(i, elo=3000 + i * 10) for i in range(1, 21)]
        a = _msnap(c, T0, rows)
        _msnap(c, T0 + timedelta(days=1), rows)
        c.execute("DELETE FROM snapshot_meta")       # 옛 버전이 쓴 스냅숏 — meta 줄이 없다
        c.commit()
        out = _proc(c)
        assert (out["anon"], out["person"]) == (2, 2), out
        assert all(m["ref_time"] is None and m["anon_done"] == m["person_done"] == 1 for m in _rows_of(c, "snapshot_meta"))
        hist = dict(c.execute("SELECT bin, n FROM elo_hist WHERE snapshot_id = ?", (a,)).fetchall())
        assert hist == {3000: 4, 3050: 5, 3100: 5, 3150: 5, 3200: 1}, hist
        again = _proc(c)
        assert (again["anon"], again["person"]) == (0, 0), "처리한 스냅숏을 다시 셌다"
        c.close()


def test_process_meta_failure_redoes_only_that_snapshot():
    with Env() as env:
        c = env.conn()
        for i, g2 in enumerate((3, 3, 1)):
            _msnap(c, T0 + timedelta(days=i), [_p(1, grade=0), _p(2, grade=g2)])
        orig, calls = rc._person_apply, [0]

        def boom(*a):
            calls[0] += 1
            if calls[0] == 2:
                raise sqlite3.OperationalError("잠김")
            return orig(*a)
        rc._person_apply = boom
        try:
            _proc(c)
            raise AssertionError("심은 실패가 안 올라왔다 — 아래 검사가 공허")
        except sqlite3.OperationalError:
            pass
        finally:
            rc._person_apply = orig
        assert [r[0] for r in c.execute("SELECT person_done FROM snapshot_meta ORDER BY snapshot_id")] == [1, 0, 0]
        _proc(c)
        run = _rows_of(c, "run_open")
        assert [(r["profile_sn"], r["start_at"], r["last_at"]) for r in run] == \
            [(1, T0.isoformat(), (T0 + timedelta(days=2)).isoformat())], run
        assert len(_rows_of(c, "champ_first")) == 1 and _count(c, "elo_season") == 2, "실패한 스냅숏을 두 번 셌다"
        c.close()


def test_runs_follow_elapsed_time_not_calendar_days():
    with Env() as env:
        c = env.conn()
        times = [T0.replace(hour=22) + timedelta(hours=24.5 * i) for i in range(10)]   # 22시 시작 — 나흘째 자정을 넘긴다
        assert len({t.date() for t in times}) == 10 and (times[-1].date() - times[0].date()).days == 10, \
            "달력 날짜가 비는 간격이 아니다 — 아래 검사가 공허"
        rows = [_p(1, grade=0), _p(2)]
        for t in times:
            _msnap(c, t, rows)
        _proc(c)
        assert [(r["profile_sn"], r["start_at"], r["last_at"], r["censored_start"]) for r in _rows_of(c, "run_open")] \
            == [(1, times[0].isoformat(), times[-1].isoformat(), 1)], "24시간 30분 간격이 끊겼다"
        assert _count(c, "run_done") == 0
        gap = times[-1] + timedelta(hours=config.RANK_CONT_MAX_H + 1)
        _msnap(c, gap, rows)
        _proc(c)
        done = _rows_of(c, "run_done")
        assert [(round(d["hours"], 1), d["censored_start"], d["censored_end"]) for d in done] == [(24.5 * 9, 1, 1)], done
        assert [(r["start_at"], r["censored_start"]) for r in _rows_of(c, "run_open")] == [(gap.isoformat(), 1)]
        c.close()


def test_two_snapshots_same_day_count_length_once():
    with Env() as env:
        c = env.conn()
        for h in (0, 3, 24):
            _msnap(c, T0 + timedelta(hours=h), [_p(1, grade=0), _p(2)])
        _proc(c)
        r = _rows_of(c, "run_open")[0]
        assert rc._hours(r["start_at"], r["last_at"]) == 24, r
        c.close()


def test_super_champ_run_censoring():
    with Env() as env:
        c = env.conn()
        t1, t2, t3 = T0, T0 + timedelta(days=1), T0 + timedelta(days=2)
        _msnap(c, t1, [_p(1, grade=0), _p(2, grade=2), _p(3, grade=0)])
        _msnap(c, t2, [_p(1, grade=0), _p(2, grade=0), _p(3, grade=0)])
        _msnap(c, t3, [_p(1, grade=1), _p(2, grade=0), _p(9, grade=2)])   # 3 은 목록에서 빠졌다
        _proc(c)
        opened = {r["profile_sn"]: (r["start_at"], r["censored_start"]) for r in _rows_of(c, "run_open")}
        assert opened == {2: (t2.isoformat(), 0)}, opened                 # 앞에서 2 였다 — 시작을 안다
        done = sorted((d["hours"], d["censored_start"], d["censored_end"]) for d in _rows_of(c, "run_done"))
        assert done == [(24.0, 1, 0), (24.0, 1, 0)], done                 # 1·3 — 첫 처리에 이미 0 이라 시작 잘림
        c.close()


def test_first_champ_states():
    with Env() as env:
        c = env.conn()
        t1, t2, t3 = T0, T0 + timedelta(days=1), T0 + timedelta(days=2)
        _msnap(c, t1, [_p(1, grade=1), _p(2, grade=3, games=40, value=7), _p(3, grade=3), _p(4, grade=3)])
        _msnap(c, t2, [_p(1, grade=1), _p(2, grade=1, games=55, value=8), _p(5, grade=3), _p(4, grade=3)])
        _msnap(c, t3, [_p(1, grade=1), _p(2, grade=1), _p(3, grade=1), _p(4, grade=3)])
        _proc(c, ends=["2026-10-09"])                                  # 시즌 시작 10-09 — 10-10 첫 관측은 3일 안
        states = {r["profile_sn"]: r["state"] for r in _rows_of(c, "champ_watch")}
        assert states == {1: 0, 2: 2, 3: 3, 4: 1, 5: 1}, states        # 3 = 빠졌다 들어와 처음 닿은 때를 모른다
        first = [(f["games"], f["team_value"], f["at"], f["first_seen_late"]) for f in _rows_of(c, "champ_first")]
        assert first == [(55, 8, t2.isoformat(), 0)], first
        c.close()
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_p(2, grade=3)])
        _msnap(c, T0 + timedelta(days=1), [_p(2, grade=1)])
        _proc(c)                                                       # 시즌 시작 10-01 — 열흘 뒤에 처음 봤다
        assert [f["first_seen_late"] for f in _rows_of(c, "champ_first")] == [1]
        c.close()


def test_sc_tables_dropped():
    """55 J1 — 조각 ① 개발판이 만든 sc_watch·sc_first(랭킹 화면 칸 0 = 상위 20 표시를 슈챔으로 읽은 것)는 열 때 지운다."""
    def tables(c):
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    with Env() as env:
        c = env.conn()
        assert "fc_season" in tables(c) and not {"sc_watch", "sc_first"} & tables(c), tables(c)
        with c:                                     # 조각 ① 개발판이 남긴 표 흉내
            c.execute("CREATE TABLE sc_watch (season_at TEXT, profile_sn INTEGER)")
            c.execute("CREATE TABLE sc_first (season_at TEXT, games INTEGER)")
            c.execute("INSERT INTO sc_first VALUES ('2026-10-01', 9)")
        assert {"sc_watch", "sc_first"} <= tables(c), "옛 표 흉내가 안 됐다"
        c.close()
        c = env.conn()
        assert not {"sc_watch", "sc_first"} & tables(c), tables(c)
        assert "sc_watch" not in rc.PERSON_TABLES
        c.close()


def _fc(c):
    return {r["profile_sn"]: (r["fc_lo"], r["fc_hi"], r["first_seen_late"]) for r in _rows_of(c, "fc_season")}


def _fc_started(c):
    return {k: v for k, v in rc.get_state(c).items() if k.startswith(rc.FC_STARTED)}


def test_fc_season_bounds():
    """55 H6·U6·U9 — 칸 0·1(챔스 이상)은 15~20 · 하루 사이 등급이 바뀌면 두 칸 하한 중 작은 쪽·상한 중 큰 쪽 ·
    목록 밖 사이(틈)와 처음 보기 전 승리는 하한 0 · 상한 20."""
    d = T0.date()
    assert rc.grade_fc_range(0, d) == (15, 20) and rc.grade_fc_range(1, d) == (15, 20), "칸 0 을 슈챔으로 읽었다(M1)"
    assert rc.grade_fc_range(2, d) == (0, 0)
    assert rc.grade_fc_range(None, d) == (0, 20), "칸을 못 읽은 줄을 챔스 아래로 봤다 — 상한이 실제보다 작아진다(57 ⓪ [중]2)"
    with Env() as env:
        c = env.conn()
        t1, t2, t3 = T0, T0 + timedelta(days=1), T0 + timedelta(days=2)
        _msnap(c, t1, [_p(1, grade=1, games=10), _p(2, grade=2, games=10), _p(3, grade=1, games=10),
                       _p(4, grade=0, games=10)])
        _msnap(c, t2, [_p(1, grade=1, games=14), _p(2, grade=1, games=12), _p(4, grade=0, games=13)])
        _msnap(c, t3, [_p(1, grade=0, games=15), _p(2, grade=2, games=12), _p(3, grade=1, games=20),
                       _p(4, grade=0, games=13)])
        _proc(c, ends=["2026-10-09"])
        first = 10 * 20                                          # 처음 보기 전 10승 — 등급을 모른다(U9: 0 ~ 20)
        assert _fc(c) == {1: (5 * 15, first + 5 * 20, 0),        # 챔스 4승 + 칸 1→0 1승 — 칸 0 도 15~20
                          2: (0, first + 2 * 20, 0),             # 챔스 아래 → 챔스: 두 칸 하한 0 · 상한 20
                          3: (0, first + 10 * 20, 0),            # t2 에 목록 밖 — 그 사이 10승은 0 ~ 20(앞뒤가 챔스여도)
                          4: (3 * 15, first + 3 * 20, 0)}, _fc(c)
        assert _fc_started(c) == {rc.FC_STARTED + T0.isoformat(): T0.isoformat()}, _fc_started(c)
        c.close()
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=1, games=10)])
        _msnap(c, T0 + timedelta(days=3), [_p(1, grade=1, games=14)])   # RANK_CONT_MAX_H 넘는 틈 — 이어진 게 아니다
        _proc(c)                                                         # 시즌 시작 10-01 — 열흘 뒤 처음 봤다
        assert _fc(c) == {1: (0, 14 * 20, 1)}, _fc(c)
        c.close()
    with Env() as env:                       # 앞뒤 둘 다 챔스 아래인 틈 — 그래도 상한 20(1회차 [중] · 옛 코드는 0)
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=3, games=10)])
        _msnap(c, T0 + timedelta(days=3), [_p(1, grade=3, games=14)])
        _proc(c)
        assert _fc(c)[1][:2] == (0, 14 * 20), _fc(c)
        c.close()
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=1, games=10)])
        _msnap(c, T0 + timedelta(days=1), [_p(1, grade=1, games=8)])    # 넥슨이 승수를 깎았다(보정)
        _msnap(c, T0 + timedelta(days=2), [_p(1, grade=1, games=9)])
        _proc(c)
        assert _fc(c)[1][:2] == (15, 10 * 20 + 20), "승수가 줄어든 날을 음수로 셌다"
        c.close()


def test_fc_season_reward_table_change_inside_interval():
    """보상표가 구간 안에서 바뀌면 앞뒤 날짜 둘 다로 — 상한 20 을 박지 않는다(2회차 [중] · 1회차 [중] 뒤쪽 날짜만 보던 것)."""
    import config as cfg
    old = cfg.FC_REWARDS
    up = ((T0.date() + timedelta(days=1), 800, 30), (T0.date() + timedelta(days=1), 900, 10))     # 하루 뒤 넓어짐
    down = ((T0.date() + timedelta(days=1), 800, 18), (T0.date() + timedelta(days=1), 900, 16))   # 하루 뒤 좁아짐
    try:
        cfg.FC_REWARDS = old + up
        with Env() as env:
            c = env.conn()
            _msnap(c, T0, [_p(1, grade=1, games=10)])
            _msnap(c, T0 + timedelta(days=1), [_p(1, grade=1, games=12)])
            _msnap(c, T0 + timedelta(days=4), [_p(1, grade=1, games=13)])     # 틈 — 그 사이 가장 큰 보상
            _proc(c)
            assert _fc(c)[1][:2] == (2 * 10, 10 * 20 + 2 * 30 + 30), _fc(c)
            c.close()
        cfg.FC_REWARDS = old + down        # 앞 날짜 쪽이 끝값 — 뒤쪽 날짜만 보면 하한이 오르고 상한이 내려간다
        with Env() as env:
            c = env.conn()
            _msnap(c, T0, [_p(1, grade=1, games=10), _p(2, grade=1, games=10)])
            _msnap(c, T0 + timedelta(days=1), [_p(1, grade=1, games=12)])
            _msnap(c, T0 + timedelta(days=4), [_p(2, grade=1, games=13)])     # 2 는 T0 → +4일 틈(앞 날짜 20)
            _proc(c)
            assert _fc(c)[1][:2] == (2 * 15, 10 * 20 + 2 * 20), _fc(c)
            assert _fc(c)[2][:2] == (0, 10 * 20 + 3 * 20), _fc(c)
            c.close()
    finally:
        cfg.FC_REWARDS = old


def _old_version_forgets_55(c):
    """옛 버전이 처리한 것처럼 — 사람별 처리 깃발은 섰는데 55 표·FC 시작 시각은 비었다."""
    with c:
        c.execute("DELETE FROM fc_season")
        c.execute("DELETE FROM collect_state WHERE key LIKE ?", (rc.FC_STARTED + "%",))


def test_backfill_55_replays_kept_snapshots_once():
    days = [[_p(1, grade=1, games=10), _p(2, grade=2, games=5)],
            [_p(1, grade=1, games=14), _p(2, grade=0, games=9, value=3)],
            [_p(1, grade=0, games=15), _p(2, grade=0, games=12)],
            [_p(1, grade=0, games=18), _p(2, grade=1, games=13)]]
    with Env() as env:                                          # 대조군 — 처음부터 새 버전
        c = env.conn()
        for i, rows in enumerate(days):
            _msnap(c, T0 + timedelta(days=i), rows)
        _proc(c, ends=["2026-10-09"])
        want = (_fc(c), _fc_started(c))
        c.close()
    assert want[0][1][:2] == (8 * 15, 10 * 20 + 8 * 20) and want[1], want   # 빈 대조군이면 아래가 비어 있다
    with Env() as env:
        c = env.conn()
        for i, rows in enumerate(days[:3]):
            _msnap(c, T0 + timedelta(days=i), rows)
        _proc(c, ends=["2026-10-09"])
        _old_version_forgets_55(c)
        assert _fc(c) == {}, "옛 버전 흉내가 안 됐다"
        _msnap(c, T0 + timedelta(days=3), days[3])
        out = _proc(c, ends=["2026-10-09"])
        assert out["backfill_55"] == 3, out
        got = (_fc(c), _fc_started(c))
        assert got == want, ("남은 원본으로 다시 채운 값이 처음부터 쌓은 값과 다르다", got, want)
        assert _proc(c, ends=["2026-10-09"])["backfill_55"] == 0
        assert _fc(c) == want[0], "두 번째에 또 훑어 두 번 셌다"
        c.close()


def _55_state(c):
    """이번 시즌 줄만(원본도 이번 시즌만 훑는다) — FC 와 이번 시즌 FC 시작 시각."""
    season = json.loads(rc.get_state(c)["person_season"])["at"]
    return _fc(c), {k: v for k, v in _fc_started(c).items() if k == rc.FC_STARTED + season}


def _backfill_matches_fresh(first, then, ends):
    """first 를 처리한 뒤 옛 버전처럼 55 표를 비우고 then 을 넣어 처리한 결과 == 처음부터 새 버전으로 처리한 결과."""
    with Env() as env:
        c = env.conn()
        for when, rows in first:
            _msnap(c, when, rows)
        _proc(c, ends=ends)
        for when, rows in then:
            _msnap(c, when, rows)
        _proc(c, ends=ends)
        want = _55_state(c)
        c.close()
    with Env() as env:
        c = env.conn()
        for when, rows in first:
            _msnap(c, when, rows)
        _proc(c, ends=ends)
        _old_version_forgets_55(c)
        for when, rows in then:
            _msnap(c, when, rows)
        _proc(c, ends=ends)
        got = _55_state(c)
        c.close()
    return got, want


def test_backfill_55_leaves_out_late_unprocessed_and_old_season():
    a = [_p(1, grade=1, games=10), _p(2, grade=2, games=5)]
    b = [_p(1, grade=1, games=14), _p(2, grade=0, games=9)]
    late = [_p(1, grade=0, games=40), _p(2, grade=0, games=40)]   # 늦게 온 스냅숏 — 사람별 처리는 건너뛴다
    d = [_p(1, grade=0, games=18), _p(2, grade=1, games=13)]
    got, want = _backfill_matches_fresh([(T0, a), (T0 + timedelta(days=1), b)],
                                        [(T0 + timedelta(hours=12), late), (T0 + timedelta(days=2), d)], ["2026-10-09"])
    assert got == want and want[0][1][1] < 40 * 15, (got, want)
    # 시즌이 바뀐 뒤 — 원본에 남은 지난 시즌 스냅숏은 다시 훑지 않는다(이번 시즌 줄에 옛 승리가 섞인다)
    ends = ["2026-10-01", "2026-10-12"]
    got, want = _backfill_matches_fresh(
        [(T0, a), (T0 + timedelta(days=1), b), (T0 + timedelta(days=2, hours=1), b), (T0 + timedelta(days=3), d)],
        [(T0 + timedelta(days=4), [_p(1, grade=0, games=19), _p(2, grade=1, games=14)])], ends)
    assert got == want and want[0], (got, want)


def test_backfill_55_skips_when_new_tables_already_fill():
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=1, games=10)])
        _msnap(c, T0 + timedelta(days=1), [_p(1, grade=1, games=12)])
        _proc(c)                                                       # 새 버전이 처음부터 쌓았다
        before = _fc(c)
        assert _proc(c)["backfill_55"] == 0 and _fc(c) == before == {1: (30, 10 * 20 + 2 * 20, 1)}, (before, _fc(c))
        c.close()


def test_fc_season_rolls_into_done_without_numbers():
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=1, games=10), _p(2, grade=0, games=5)])
        _msnap(c, T0 + timedelta(days=1), [_p(1, grade=1, games=12), _p(2, grade=0, games=6)])
        _proc(c)
        new_ends = ENDS + ["2026-11-20"]
        assert _proc(c, now=datetime(2026, 11, 21, 9), ends=new_ends)["rolled"]
        assert _count(c, "fc_season") == 0, "새 시즌인데 옛 사람별 줄이 남았다"
        assert _fc_started(c) == {}, "옛 시즌 FC 시작 시각이 남아 새 시즌 판정을 흐린다"
        done = sorted((r["fc_lo"], r["fc_hi"], r["first_seen_late"]) for r in _rows_of(c, "fc_season_done"))
        assert done == [(15, 5 * 20 + 20, 1), (30, 10 * 20 + 2 * 20, 1)], done
        assert "profile_sn" not in _rows_of(c, "fc_season_done")[0], "끝난 기록에 번호가 남았다"
        c.close()


def _g(sn, grade, w, d=0, l=0):
    return ranker.RankRow(rank=sn, profile_sn=sn, nickname=f"p{sn}", elo=3000.0, grade=grade, win=w, draw=d, lose=l,
                          team_value=1000)


def _fcg(c):
    return {r["profile_sn"]: (r["g_lo"], r["g_hi"], r["first_seen_late"]) for r in _rows_of(c, "fc_games")}


def _fcg_started(c):
    return {k: v for k, v in rc.get_state(c).items() if k.startswith(rc.FCG_STARTED)}


_FCG_DAYS = [[_g(1, 1, 6, 2, 2), _g(2, 2, 10), _g(3, 1, 10), _g(4, 3, 10)],
             [_g(1, 1, 8, 3, 3), _g(2, 1, 12), _g(4, 3, 13)],
             [_g(1, 0, 8, 4, 3), _g(2, 2, 12), _g(3, 1, 20), _g(4, 3, 13)]]


def test_fc_games_bounds():
    """57 ⓪ — 챔스 이상 판수(승+무+패): 앞뒤 둘 다 챔스 이상이면 하한·상한 · 한쪽만이면 상한만 · 둘 다 아니면 0 ·
    틈·처음 보기 전은 하한 0 · 상한 전부."""
    with Env() as env:
        c = env.conn()
        for i, rows in enumerate(_FCG_DAYS):
            _msnap(c, T0 + timedelta(days=i), rows)
        _proc(c, ends=["2026-10-09"])
        assert _fcg(c) == {1: (4 + 1, 10 + 4 + 1, 0),     # 무·패도 판수 — 승만 세면 (2, 12)
                           2: (0, 10 + 2, 0),             # 챔스 아래 → 챔스: 상한만
                           3: (0, 10 + 10, 0),            # t2 에 목록 밖 — 그 사이 10판은 0 ~ 10
                           4: (0, 10, 0)}, _fcg(c)        # 앞뒤 둘 다 챔스 아래
        assert _fcg_started(c) == {rc.FCG_STARTED + T0.isoformat(): T0.isoformat()}, _fcg_started(c)
        c.close()


def test_fc_and_games_survive_unreadable_cells():
    """57 ⓪ 검토 [중]1·2 — 가운데 스냅숏에서 승무패 칸이 0 으로(못 읽음) 오면, 막지 않았으면 다음 회차에 시즌 판수 전부를
    다시 더해 하한이 실제보다 커진다. 등급 칸을 못 읽은 구간(None)은 모름 — 상한에 들어가야 한다."""
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_g(1, 1, 10, 2, 2), _g(2, 1, 10)])
        _msnap(c, T0 + timedelta(days=1), [_g(1, 1, 0, 0, 0), _g(2, None, 12)])     # 1 은 칸이 비었다 · 2 는 등급을 못 읽음
        _msnap(c, T0 + timedelta(days=2), [_g(1, 1, 12, 2, 2), _g(2, None, 13)])
        _proc(c, ends=["2026-10-09"])
        g, f = _fcg(c), _fc(c)
        # 빈 줄은 건너뛴다 → 그 다음은 틈(하한 0 · 상한은 실제로 늘어난 2판·2승만). 막지 않았으면 (16, 30) · (180, 440)
        assert g[1] == (0, 14 + 2, 0), ("빈 칸 뒤 판수를 다시 더했다", g)
        assert f[1][:2] == (0, 10 * 20 + 2 * 20), ("빈 칸 뒤 승을 다시 더했다", f)
        assert g[2] == (0, 10 + 3, 0), ("등급을 모르는 구간을 상한에서 뺐다", g)     # 1→None 2판 · None→None 1판
        assert f[2][:2] == (0, 10 * 20 + 3 * 20), f
        c.close()


def test_fc_games_drops_rows_of_another_season():
    """57 ⓪ 검토 [중]3 — 2.12.1 로 내려가 있던 사이 시즌이 넘어가면 옛 시즌 fc_games 줄이 번호째 남는다 → 지금 시즌 줄만."""
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, _FCG_DAYS[0])
        _proc(c, ends=["2026-10-09"])
        cur = json.loads(rc.get_state(c)["person_season"])["at"]
        with c:
            c.execute("INSERT INTO fc_games VALUES ('2026-08-27T00:00:00', 99, 1, 2, 2, 1, '2026-08-28T00:00:00', 0)")
            c.execute("INSERT INTO collect_state VALUES (?, 'x')", (rc.FCG_STARTED + "2026-08-27T00:00:00",))
        assert _count(c, "fc_games") == 5                                       # 심은 줄이 들어갔는지 먼저
        assert _proc(c, ends=["2026-10-09"])["purged"]
        assert {r["season_at"] for r in _rows_of(c, "fc_games")} == {cur} and _count(c, "fc_games") == 4
        assert list(_fcg_started(c)) == [rc.FCG_STARTED + cur], _fcg_started(c)
        c.close()


def _fresh_55(ends):
    with Env() as env:
        c = env.conn()
        for i, rows in enumerate(_FCG_DAYS):
            _msnap(c, T0 + timedelta(days=i), rows)
        _proc(c, ends=ends)
        out = (_fc(c), _fcg(c), _fcg_started(c))
        c.close()
    assert out[0] and out[1] and out[2], "대조군이 비었다 — 아래 비교가 공허"
    return out


def test_fc_games_waits_for_notice_13_then_backfills_without_touching_fc_season():
    # 2.12.1 에서 올라온 길 — 사람별 관문(6)은 넘어 fc_season 은 차 있고, 안내 13 전이라 fc_games 는 비었다.
    # 동의하면 남은 원본으로 fc_games 만 다시 훑는다(fc_season 을 또 훑으면 두 번 센다). 철회하면 fc_games 만 지운다.
    want = _fresh_55(["2026-10-09"])
    with Env() as env:
        env.write(notice=config.FC_GAMES_NOTICE_VERSION - 1)
        c = env.conn()
        for i, rows in enumerate(_FCG_DAYS[:2]):
            _msnap(c, T0 + timedelta(days=i), rows)
        out = _proc(c, ends=["2026-10-09"])
        assert out["person"] == 2 and _fc(c), out
        assert _count(c, "fc_games") == 0 and not _fcg_started(c), "안내 13 전에 판수를 쌓았다"
        env.write()                                                    # 동의 13
        _msnap(c, T0 + timedelta(days=2), _FCG_DAYS[2])
        out = _proc(c, ends=["2026-10-09"])
        assert out["backfill_55"] == 2, out
        assert (_fc(c), _fcg(c), _fcg_started(c)) == want, "다시 훑은 값이 처음부터 쌓은 값과 다르다(FC 를 두 번 셌나)"
        assert _proc(c, ends=["2026-10-09"])["backfill_55"] == 0
        env.write(notice=config.FC_GAMES_NOTICE_VERSION - 1)
        out = _proc(c, ends=["2026-10-09"])
        assert out["purged"] and _count(c, "fc_games") == 0 and not _fcg_started(c), "관문 미달인데 판수가 남았다"
        assert _fc(c) == want[0], "판수 관문이 FC 줄까지 지웠다(PERSON_TABLES 에 태우면 이렇게 된다)"
        c.close()


def test_fc_games_purged_when_collection_restarted():
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, _FCG_DAYS[0])
        _proc(c, ends=["2026-10-09"])
        assert _count(c, "fc_games") == 4
        env.write(on_at="2026-10-15T00:00:00")                         # 껐다 켰다 — 그 사이를 이어진 것으로 읽지 않게
        assert _proc(c, ends=["2026-10-09"])["purged"]
        assert _count(c, "fc_games") == 0, "다시 켰는데 옛 판수 줄이 남았다"
        assert rc.get_state(c).get("fcg_epoch") == "2026-10-15T00:00:00", "켠 시각을 안 남겨 다음에 또 지운다"
        c.close()


def test_fc_games_rolls_into_done_paired_with_fc():
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_g(1, 1, 10), _g(2, 0, 5)])
        _msnap(c, T0 + timedelta(days=1), [_g(1, 1, 12), _g(2, 3, 6)])
        _proc(c)
        assert _proc(c, now=datetime(2026, 11, 21, 9), ends=ENDS + ["2026-11-20"])["rolled"]
        assert _count(c, "fc_games") == 0 and not _fcg_started(c), "새 시즌인데 옛 판수 줄이 남았다"
        done = sorted((r["fc_lo"], r["fc_hi"], r["g_lo"], r["g_hi"], r["first_seen_late"])
                      for r in _rows_of(c, "fc_games_done"))
        assert done == [(0, 5 * 20 + 20, 0, 5 + 1, 1), (30, 10 * 20 + 2 * 20, 2, 10 + 2, 1)], done
        assert "profile_sn" not in _rows_of(c, "fc_games_done")[0], "끝난 기록에 번호가 남았다"
        c.close()


def test_season_peak_and_drawdown():
    with Env() as env:
        c = env.conn()
        for i, e in enumerate((3000.0, 3200.0, 3100.0, 3150.0)):
            _msnap(c, T0 + timedelta(days=i), [_p(1, elo=e)])
        _proc(c)
        r = _rows_of(c, "elo_season")[0]
        assert (r["peak"], r["peak_at"], r["max_dd"], r["last_elo"]) == \
            (3200.0, (T0 + timedelta(days=1)).isoformat(), 100.0, 3150.0), r
        c.close()


def test_person_tables_wait_for_consent_then_catch_up():
    with Env() as env:
        env.write(notice=config.META_NOTICE_VERSION - 1)              # 옛 동의자(5)
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=0)])
        _msnap(c, T0 + timedelta(days=1), [_p(1, grade=0)])
        out = _proc(c)
        assert out["anon"] == 2 and out["person"] == 0
        assert all(_count(c, t) == 0 for t in rc.PERSON_TABLES), "동의 전에 사람별 표에 썼다"
        assert [m["person_done"] for m in _rows_of(c, "snapshot_meta")] == [0, 0], "동의 전에 깃발을 올렸다"
        env.write()                                                    # 동의
        assert _proc(c)["person"] == 2
        assert [r["censored_start"] for r in _rows_of(c, "run_open")] == [1], "따라잡기 첫 처리는 잘림으로 연다"
        c.close()


def test_turning_off_mid_processing_stops_and_next_run_purges():
    with Env() as env:
        c = env.conn()
        for i in range(3):
            _msnap(c, T0 + timedelta(days=i), [_p(1, grade=0)])
        orig = rc._person_one

        def once_then_off(*a):
            v = orig(*a)
            env.write(collect="0")
            return v
        rc._person_one = once_then_off
        try:
            assert _proc(c)["person"] == 1, "처리 중 .env 끔을 안 봤다"
        finally:
            rc._person_one = orig
        _proc(c)
        assert all(_count(c, t) == 0 for t in rc.PERSON_TABLES), "꺼졌는데 사람별 줄이 남았다"
        assert not rc.get_state(c).get("person_prev") and not rc.get_state(c).get("person_season")
        c.close()


def test_turning_collect_off_then_on_restarts_runs():
    with Env() as env:
        env.write(on_at="2026-10-10T08:00:00.000001")
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=0)])
        _proc(c)
        assert rc.get_state(c)["person_epoch"] == "2026-10-10T08:00:00.000001"
        env.write(on_at="2026-10-10T20:00:00.000001")                  # 껐다 켰다 — 켠 시각이 바뀐다
        _msnap(c, T0 + timedelta(days=1), [_p(1, grade=0)])
        out = _proc(c)
        assert out["purged"], "껐다 켠 사이를 이어진 것으로 읽었다"
        r = _rows_of(c, "run_open")[0]
        assert (r["start_at"], r["censored_start"]) == ((T0 + timedelta(days=1)).isoformat(), 1), r
        c.close()
    with Env() as env:                                                 # 켠 시각이 둘 다 없음 = 같음(옛 버전에서 켬)
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=0)])
        _proc(c)
        _msnap(c, T0 + timedelta(days=1), [_p(1, grade=0)])
        assert not _proc(c)["purged"], "옛 버전에서 켠 사람의 기록을 매번 지운다"
        assert _rows_of(c, "run_open")[0]["start_at"] == T0.isoformat()
        # ⚠ .env 를 손으로 껐다 확인 전에 다시 켜면 켠 시각이 그대로라 이어진 것으로 읽힌다(앱이 꺼짐을 본 적이 없다) — 받아들임
        env.write(collect="0")
        env.write(collect="1")
        assert not _proc(c)["purged"]
        c.close()


def test_season_verdict_compares_like_with_like():
    v = rc._season_verdict
    ps = {"seq": 9, "start": "2026-10-01", "at": "2026-10-02T09:00:00", "via": "init"}
    assert v(ps, 10, "2026-10-01") == ("roll", "seq"), "seq 10 > 9 를 숫자로 안 봤다"
    assert v(ps, 8, "2026-10-01")[0] == "older" and v(ps, 9, "2026-08-27")[0] == "older"
    assert v(ps, 9, "2026-11-20") == ("roll", "start") and v(ps, 10, "2026-11-20") == ("roll", "both")
    assert v({**ps, "start": None}, 9, "2026-10-01")[0] == "update", "시즌표를 처음 받는 날 넘기거나 건너뛰었다"
    assert v(ps, 9, None)[0] == "same" and v({**ps, "start": None}, 9, None)[0] == "same"
    seq_first = {**ps, "seq": 10, "at": "2026-11-20T09:00:00", "via": "seq"}
    assert v(seq_first, 10, "2026-11-20")[0] == "update" and v(seq_first, 10, "2026-11-21")[0] == "update"
    assert v(seq_first, 10, "2026-11-22")[0] == "roll", "늦은 신호 창(at + 1일)을 넘긴 시작일도 같은 넘김으로 봤다"
    start_first = {**ps, "start": "2026-11-20", "via": "start"}
    assert v(start_first, 10, "2026-11-20")[0] == "update", "시즌표로 넘긴 뒤 따라온 seq 로 한 번 더 넘겼다"


def test_season_rolls_by_table_without_seq_change():
    with Env() as env:
        c = env.conn()
        rows = [_p(1, grade=0, elo=3500), _p(2, elo=3100)]
        _msnap(c, T0, rows)
        _msnap(c, T0 + timedelta(days=1), rows)
        _proc(c)
        new_ends = ENDS + ["2026-11-20"]
        out = _proc(c, now=datetime(2026, 11, 21, 9), ends=new_ends)  # 스냅숏 없이 앱만 켬 — seq 는 그대로
        assert out["rolled"]
        assert all(_count(c, t) == 0 for t in rc.PERSON_TABLES), "새 시즌인데 옛 사람별 줄이 남았다"
        assert _count(c, "elo_season_done") == 2 and _rows_of(c, "run_done")[0]["censored_end"] == 1
        assert _count(c, "elo_hist") > 0
        _msnap(c, datetime(2026, 11, 21, 10), rows)
        _proc(c, now=datetime(2026, 11, 22), ends=new_ends)
        assert _count(c, "elo_season_done") == 2, "같은 넘김을 두 번 옮겼다"
        assert {r["season_at"] for r in _rows_of(c, "elo_season")} == {"2026-11-21T09:00:00"}
        c.close()


def test_no_season_table_keeps_accumulating():
    with Env() as env:
        c = env.conn()
        for i in range(3):
            _msnap(c, T0 + timedelta(days=i), [_p(1, grade=0)])
        _proc(c, ends=[])
        assert [m["person_done"] for m in _rows_of(c, "snapshot_meta")] == [1, 1, 1]
        _msnap(c, T0 + timedelta(days=3), [_p(1, grade=0)])
        _proc(c, ends=ENDS)                                            # 시즌표가 생겼다 — 시작일만 적고 이어 간다
        assert _count(c, "elo_season_done") == 0 and _count(c, "run_done") == 0
        assert _rows_of(c, "run_open")[0]["start_at"] == T0.isoformat()
        c.close()


def test_seq_roll_then_late_table_moves_once():
    for lag in (3, 10):
        with Env() as env:
            c = env.conn()
            full = [_p(i, grade=0 if i == 1 else 2) for i in range(1, 41)]
            _msnap(c, T0, full)
            _msnap(c, T0 + timedelta(days=1), full)
            _proc(c)
            t_roll = datetime(2026, 11, 20, 9)
            _msnap(c, t_roll, full[:10])                                # 행 수 급감 — seq 가 먼저 넘긴다(시즌표는 낡음)
            _proc(c, now=t_roll)
            assert _count(c, "elo_season_done") == 40, lag
            later = t_roll + timedelta(days=lag)
            _proc(c, now=later, ends=ENDS + ["2026-11-20"])            # 앱만 켬(새 스냅숏 없음) — 같은 늦은 신호
            assert _count(c, "elo_season_done") == 40, (lag, "앱 켤 때 늦은 시즌표로 한 번 더 넘겼다")
            _msnap(c, later, full[:10])
            _proc(c, now=later, ends=ENDS + ["2026-11-20"])            # 시즌표가 lag 일 늦게 따라왔다
            assert _count(c, "elo_season_done") == 40, (lag, "늦은 시즌표로 한 번 더 넘겼다")
            c.close()


def test_no_table_falls_back_to_70_days():
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=0)])
        _proc(c, ends=[])
        assert not _proc(c, now=T0 + timedelta(days=config.ELO_FALLBACK_DAYS - 1), ends=[])["rolled"]
        assert _proc(c, now=T0 + timedelta(days=config.ELO_FALLBACK_DAYS + 1), ends=[])["rolled"]
        assert all(_count(c, t) == 0 for t in rc.PERSON_TABLES)
        c.close()


def _secret_rows(n=200, tag="비밀닉"):
    return [ranker.RankRow(rank=i, profile_sn=i, nickname=f"{tag}{i:04d}", elo=3000.0) for i in range(1, n + 1)]


def _has_bytes(env, needle: bytes) -> list[str]:
    return [f.name for f in (env.db, env.db.with_name(env.db.name + "-wal")) if f.exists() and needle in f.read_bytes()]


def test_pruned_nicknames_leave_no_bytes_in_db_or_wal():
    with Env() as env:
        c = env.conn()
        _msnap(c, NOW - timedelta(days=config.RANK_RAW_KEEP_DAYS + 1), _secret_rows())
        _msnap(c, NOW, _secret_rows(tag="남는닉"))
        assert _has_bytes(env, "비밀닉".encode()), "심은 닉네임이 파일에 없다 — 아래 검사가 공허"
        rc.prune_raw(c, NOW)
        assert rc.checkpoint(c)
        c.close()
        assert not _has_bytes(env, "비밀닉".encode()), _has_bytes(env, "비밀닉".encode())
        assert _has_bytes(env, "남는닉".encode())
        c = env.conn()
        assert [m["raw_pruned"] for m in _rows_of(c, "snapshot_meta")] == [1, 0]
        assert not rc.vacuum_if_needed(c, NOW), "새 버전만 지운 DB 를 켤 때마다 VACUUM 한다"
        c.close()


def test_wal_is_emptied_after_prune_while_a_reader_is_open():
    """화면의 읽기 연결이 열려 있으면 마지막 연결이 닫혀도 SQLite 가 WAL 을 안 비운다 — 지운 닉네임이 -wal 프레임에 남는다.
    정리(maintenance)·회차 끝(collect) 둘 다 TRUNCATE 로 비우는지 — 연결 하나를 열어 둔 채로 잰다."""
    for path in ("maintenance", "collect"):
        with Env() as env:
            c = env.conn()
            _msnap(c, NOW - timedelta(days=config.RANK_RAW_KEEP_DAYS + 1), _secret_rows())
            c.close()
            reader = rc.open_rank_db_ro(env.db)                  # 쉬는 읽기 연결(트랜잭션 없음) — 화면이 잠깐 연 것
            reader.execute("SELECT COUNT(*) FROM snapshots").fetchone()
            try:
                assert _has_bytes(env, "비밀닉".encode()), "심은 닉네임이 없다 — 아래 검사가 공허"
                if path == "maintenance":
                    out = rc.maintenance(env.db, lambda: NOW, season_ends=ENDS)
                    assert out["pruned"] == 200, out
                else:
                    w = World(200)
                    w.ref = "2026-10-04T21:00:00"
                    assert rc.collect(db_path=env.db, fetch=w, pages=10, now_fn=lambda: NOW,
                                      season_ends=ENDS).kind == "ok"
                assert not _has_bytes(env, "비밀닉".encode()), (path, _has_bytes(env, "비밀닉".encode()))
            finally:
                reader.close()


def test_load_season_ends_refreshes_stale_table_only_with_web_data():
    import store
    from datetime import date as _d
    calls = []

    def fake():
        calls.append(1)
        return [seasons.Season(no=90, name="시즌 9", start=_d(2026, 10, 1), end=_d(2026, 11, 20))]
    keep = rc._fetch_seasons, config.WEB_DATA
    try:
        rc._fetch_seasons = fake
        with Env() as env:
            config.WEB_DATA = False
            assert rc.load_season_ends(env.fifa) == [] and calls == [], "웹 데이터가 꺼졌는데 넥슨에 물었다"
            config.WEB_DATA = True
            assert rc.load_season_ends(env.fifa) == ["2026-11-20"] and calls == [1], "낡은 시즌표를 다시 안 받았다"
            assert rc.load_season_ends(env.fifa) == ["2026-11-20"] and calls == [1], "새 시즌표를 또 받았다"
            f = store.open_db(env.fifa)
            f.execute("UPDATE seasons SET fetched_at = '2000-01-01T00:00:00'")
            f.commit()
            f.close()
            rc.load_season_ends(env.fifa)
            assert calls == [1, 1], "TTL 이 지났는데 다시 안 받았다"
    finally:
        rc._fetch_seasons, config.WEB_DATA = keep


def test_old_style_prune_is_vacuumed_at_startup():
    with Env() as env:
        c = env.conn()
        _msnap(c, NOW - timedelta(days=20), _secret_rows())
        _msnap(c, NOW, _secret_rows(tag="남는닉"))
        c.close()
        raw = sqlite3.connect(env.db)                                  # 옛 버전 — secure_delete 없이 지웠다
        raw.execute("PRAGMA secure_delete=OFF")
        raw.execute("DELETE FROM snapshot_rows WHERE snapshot_id = 1")
        raw.commit()
        raw.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        raw.close()
        assert _has_bytes(env, "비밀닉".encode()), "옛 방식 지우기가 바이트를 안 남긴다 — 아래 검사가 공허"
        out = rc.maintenance(env.db, lambda: NOW, vacuum=True, season_ends=ENDS)
        assert out.get("vacuumed"), out
        assert not _has_bytes(env, "비밀닉".encode()), _has_bytes(env, "비밀닉".encode())
        assert not rc.maintenance(env.db, lambda: NOW, vacuum=True, season_ends=ENDS).get("vacuumed"), "다시 VACUUM 했다"


def test_maintenance_never_creates_rank_db_and_prunes_when_off():
    with Env() as env:
        missing = env.dir / "없음.db"
        assert rc.maintenance(missing, lambda: NOW) == {"missing": True} and not missing.exists()
        assert rc.open_rank_db_existing(missing) is None and not missing.exists()
        c = env.conn()
        _msnap(c, NOW - timedelta(days=20), [_p(1, grade=0)])
        _msnap(c, NOW - timedelta(days=19), [_p(1, grade=0)])
        _msnap(c, NOW, [_p(1, grade=0)])
        _proc(c)
        assert _count(c, "run_open") == 1
        c.close()
        env.write(collect="0")                                         # 수집을 끔 — 회차는 더 안 돈다(R12)
        out = rc.maintenance(env.db, lambda: NOW, season_ends=ENDS)
        c = env.conn()
        assert out["purged"] and all(_count(c, t) == 0 for t in rc.PERSON_TABLES)
        assert out["pruned"] == 2 and _count(c, "snapshot_rows") == 1, "수집이 꺼졌다고 14일 지난 원본을 안 지웠다"
        assert _count(c, "collect_lock") == 0
        c.close()


def test_maintenance_waits_for_collect_lock():
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, [_p(1, grade=0)])
        other = rc.CollectLock(env.conn(), datetime.now)
        assert other.acquire()
        assert rc.maintenance(env.db, lambda: NOW, season_ends=ENDS) == {"locked": True}
        assert _count(c, "elo_hist") == 0, "남이 잠갔는데 처리했다"
        other.release()
        assert rc.maintenance(env.db, lambda: NOW, season_ends=ENDS)["anon"] == 1
        c.close()


def test_meta_trend_compares_within_season():
    def rows(n_a):
        return [ranker.RankRow(rank=i, profile_sn=i, nickname=f"m{i}", elo=3000.0, team_color="A" if i <= n_a else "B",
                               formation="4-2-3-1" if i <= 3 else "4-4-2") for i in range(1, 101)]
    assert rc.meta_trend(None, 200).collecting
    with Env() as env:
        c = env.conn()
        _msnap(c, T0, rows(20))
        _msnap(c, T0 + timedelta(days=2), rows(30))
        assert rc.meta_trend(c, 200).collecting, "이틀 차로 비교했다(3일 미만은 표 없음)"
        _msnap(c, T0 + timedelta(days=4), rows(40))
        t = rc.meta_trend(c, 200)
        assert not t.collecting and round(t.days) == 4, t                # 7일 전이 없어 시즌 가장 옛것(4일 전)
        _msnap(c, T0 + timedelta(days=9), rows(50))
        t = rc.meta_trend(c, 200)
        assert (t.then_at, round(t.days)) == ((T0 + timedelta(days=2)).isoformat(), 7), t
        a = next(r for r in t.rows["team_color"] if r.key == "A")
        assert (a.now_n, a.then_n, round(a.diff_pp, 1), a.thin) == (50, 30, 20.0, False), a
        f = next(r for r in t.rows["formation"] if r.key == "4-2-3-1")
        assert f.thin and t.rows["team_color"][0].key == "A", "적은 줄 흐림 · 변화 내림차순"
        c.close()


def test_elo_hist_series_and_marker():
    with Env() as env:
        c = env.conn()
        assert not rc.elo_hist_series(c).bins
        rows = [_p(i, elo=3000.0 + i) for i in range(1, 251)]
        first = _msnap(c, T0, rows, ref="2026-10-10T08:00:00")
        _msnap(c, T0 + timedelta(days=7), [_p(i, elo=3100.0 + i) for i in range(1, 251)], ref="2026-10-17T08:00:00")
        _proc(c)
        h = rc.elo_hist_series(c, "7d")
        assert h.now_at == "2026-10-17T08:00:00" and h.cmp_at == "2026-10-10T08:00:00", h
        assert sum(h.bins.values()) == 250 and sum(h.cmp.values()) == 250 and 200 in h.cuts
        assert rc.elo_hist_series(c, "none").cmp == {}
        assert rc.elo_hist_series(c, "season").cmp_at == "2026-10-10T08:00:00"
        elo_rows = [{"taken_at": "2026-10-03T10:00:00", "elo": 2900.0},          # 시즌 전 · 2주 전
                    {"taken_at": "2026-10-16T21:30:00", "elo": 3333.0},          # 막대 데이터 시각 ±1일 안
                    {"taken_at": "2026-10-19T10:00:00", "elo": 3400.0}]          # 이틀 뒤
        assert rc.elo_marker(elo_rows, h) == (3333.0, "2026-10-16T21:30:00")
        assert rc.elo_marker(elo_rows[:1] + elo_rows[2:], h) is None, "몇 주 전·지난 시즌 값을 지금 분포 위에 그렸다"
        assert first == 1
        c.close()


def test_process_meta_budget_10k_rows():
    """⑦ — 1만 행 · 하루 1,156명 바뀜(R8) 스냅숏 30개, 하나 0.5초 이하."""
    rng = random.Random(3)
    with Env() as env:
        c = env.conn()
        people = list(range(1, 10001))
        nxt = 10001
        worst = worst_wall = 0.0
        for d in range(30):
            rows = [_p(sn, grade=rng.choice((0, 1, 1, 1, 2)), elo=3000.0 + rng.random() * 1500, nick=f"n{sn}")
                    for sn in people]
            for i, r in enumerate(rows, 1):
                r.rank = i
            _msnap(c, T0 + timedelta(days=d), rows)
            # CPU 시간 — 벽시계는 CI 러너의 디스크 대기까지 들어가 2.3초가 나왔다(이 PC 0.2초 · 2026-10-07). 백필 예산과 같은 규칙
            t, w0 = time.process_time(), time.perf_counter()
            _proc(c)
            worst = max(worst, time.process_time() - t)
            worst_wall = max(worst_wall, time.perf_counter() - w0)
            for _ in range(1156):
                people[rng.randrange(len(people))] = nxt
                nxt += 1
            people = list(dict.fromkeys(people))
            while len(people) < 10000:
                people.append(nxt)
                nxt += 1
        print(f"       메타 처리 1만 행 최악 CPU {worst:.2f}s(벽시계 {worst_wall:.2f}s) · 사람별 {_count(c, 'elo_season'):,}줄")
        # 이 PC 상한 0.5 그대로 · CI 러너만 1.5배 — 같은 코드가 CI 8회에 0.33~0.58초로 흔들렸고 문서만 바꾼 커밋(c97a1da)도
        # 0.58 로 빨갰다(2026-10-20 · 이 PC 0.38). 러너 CPU 가 회차마다 달라 상한을 이 PC 값으로 두면 코드와 무관하게 빨개진다
        limit = 0.5 * (1.5 if os.environ.get("GITHUB_ACTIONS") else 1)
        assert worst <= limit, (worst, limit)
        c.close()


# ── 2.9.1 N23 상대 순위 구간 — 채우기 · 관문 · 지우기 ────────────────────────────────────────────────

ME = "ouid-me"


def _opp_match(mid, when, opp_nick, my_nick="내닉", opp_ouid=None, result="승"):
    """when 은 KST(스냅숏과 같은 시계) — 넥슨 원문은 UTC 라 9시간 빼서 담는다(63)."""
    raw = (datetime.fromisoformat(when) - timedelta(hours=9)).isoformat(timespec="seconds")
    return {"matchId": mid, "matchType": 52, "matchDate": raw,
            "matchInfo": [{"ouid": ME, "nickname": my_nick, "matchDetail": {"matchResult": result}},
                          {"ouid": opp_ouid or f"ouid-{opp_nick}", "nickname": opp_nick, "matchDetail": {"matchResult": "패"}}]}


class OppEnv:
    """Env + 가짜 fifa.db(경기·내 계정·키 지문) + 스냅숏 하나 — 순위 150 '상대A'(4000) · 500 '상대B'(3500) · 900 '내닉'(3600)."""

    def __init__(self, env, matches, snap_at=T0, key="키-1", mine=ME, rows=None):
        self.env, self.key0 = env, config.API_KEY
        config.API_KEY = key
        f = store.open_db(env.fifa)
        store.save_matches(f, matches)
        store.set_trade_state(f, my_ouid=mine, key_fp=store.key_fingerprint(key))
        f.close()
        self.c = env.conn()
        _msnap(self.c, snap_at, rows or [_p(150, elo=4000.0, nick="상대A", grade=0), _p(500, elo=3500.0, nick="상대B"),
                                         _p(900, elo=3600.0, nick="내닉")])

    def close(self):
        self.c.close()
        config.API_KEY = self.key0


def _opp_rows(c):
    return {r["match_id"]: (r["rank_band"], r["gap_band"], r["snap_day"]) for r in c.execute("SELECT * FROM match_opp_rank")}


def test_opp_rank_fills_bands_gaps_and_unknown_rows():
    # 스냅숏 10-10 09:00. m1 상대A 150위(→ 상한 200) 점수 +400(→ 칸 6) · m2 상대B 500위(→ 1000) −100(→ 칸 2)
    # m3 목록에 없는 상대 → 구간 NULL 이지만 줄은 있다(M2) · m4 하루 넘게 먼 경기·m5 지난 시즌 경기는 줄이 없다
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A"), _opp_match("m2", "2026-10-10T10:00:00", "상대B"),
          _opp_match("m3", "2026-10-10T07:00:00", "유령"), _opp_match("m4", "2026-10-20T09:00:00", "상대A"),
          _opp_match("m5", "2026-09-20T09:00:00", "상대A")]
    with Env() as env:
        w = OppEnv(env, ms)
        try:
            out = _proc(w.c)
            assert out["opp"] == 3, out
            assert _opp_rows(w.c) == {"m1": (200, 6, "2026-10-10"), "m2": (1000, 2, "2026-10-10"),
                                      "m3": (None, None, "2026-10-10")}, _opp_rows(w.c)
            assert _proc(w.c)["opp"] == 0, "두 번째 바퀴에 모름 줄까지 다시 찾았다(M2)"
        finally:
            w.close()


def test_opp_rank_refills_old_pairs_once():
    """63 — 옛 버전이 9시간 이른 시각으로 고른 짝: 원본 스냅숏이 남은 범위의 줄만 한 번 지우고 다시 채운다(opp_rank_t0).
    그보다 오래된 줄(다시 못 채우는 이번 시즌 줄)은 남긴다."""
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A")]
    stale = ("m1", ME, 5000, 0, "2026-10-09")
    for marked, want_m1 in ((True, (5000, 0, "2026-10-09")), (False, (200, 6, "2026-10-10"))):
        with Env() as env:
            w = OppEnv(env, ms)
            try:
                with w.c:
                    w.c.executemany("INSERT INTO match_opp_rank (match_id, my_ouid, rank_band, gap_band, snap_day)"
                                    " VALUES (?, ?, ?, ?, ?)", [stale, ("gone", ME, 200, 3, "2026-09-25")])
                    if marked:   # 표시가 있으면(이미 지운 뒤) 옛 짝이 그대로 남는다 — 아래 단언이 지우기에서 왔다는 증거
                        w.c.execute("INSERT INTO collect_state (key, value) VALUES (?, 'x')", (rc.OPP_RANK_FIX_KEY,))
                _proc(w.c)
                rows = _opp_rows(w.c)
                assert rows["m1"] == want_m1, (marked, rows)
                assert rows["gone"] == (200, 3, "2026-09-25"), "다시 못 채우는 줄을 지웠다 — 영구로 사라진다"
                assert rc.OPP_RANK_FIX_KEY in rc.get_state(w.c)
                if not marked:
                    with w.c:
                        w.c.execute("UPDATE match_opp_rank SET rank_band = 7 WHERE match_id = 'm1'")
                    _proc(w.c)
                    assert _opp_rows(w.c)["m1"][0] == 7, "두 번째 바퀴에 또 지웠다 — 한 번만이어야"
            finally:
                w.close()


def test_opp_snap_window_hours_is_wired_to_config():
    # 스냅숏 09:00 · m1 은 1시간 앞 · m2 는 5시간 뒤. 기본(24시간)이면 둘 다 줄이 생긴다 — 이걸 먼저 단언해야
    # "창이 3시간이라 하나만 남았다"가 설정에서 왔다는 증거가 된다(코드에 24 가 박혀 있어도 첫 단언은 통과하므로 둘 다 본다)
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A"), _opp_match("m2", "2026-10-10T14:00:00", "상대B")]
    saved = config.OPP_SNAP_WINDOW_H
    try:
        for hours, want in ((saved, {"m1", "m2"}), (3, {"m1"})):
            config.OPP_SNAP_WINDOW_H = hours
            with Env() as env:
                w = OppEnv(env, ms)
                try:
                    _proc(w.c)
                    assert set(_opp_rows(w.c)) == want, (hours, _opp_rows(w.c))
                finally:
                    w.close()
    finally:
        config.OPP_SNAP_WINDOW_H = saved


def test_opp_fill_time_cap_is_wired_to_config_and_next_round_continues():
    # 상한이 이미 지난 값(-1)이면 첫 경기 앞에서 멈춘다 — 줄 0. 막지 않았으면(기본 30초) 3줄이 생겼을 것이고, 다음 바퀴가 이어 채운다
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A"), _opp_match("m2", "2026-10-10T10:00:00", "상대B")]
    saved = config.OPP_FILL_MAX_S
    with Env() as env:
        w = OppEnv(env, ms)
        try:
            config.OPP_FILL_MAX_S = -1
            assert _proc(w.c)["opp"] == 0 and _count(w.c, "match_opp_rank") == 0, "상한이 지났는데 채웠다"
            config.OPP_FILL_MAX_S = saved
            assert _proc(w.c)["opp"] == 2 and set(_opp_rows(w.c)) == {"m1", "m2"}, "다음 바퀴가 이어 채우지 못했다"
        finally:
            config.OPP_FILL_MAX_S = saved
            w.close()


def test_opp_rank_waits_for_its_own_consent_and_keeps_person_tables():
    # M4 — 동의 6 으로 쌓은 사람별 줄은 새 관문(9) 미달이어도 그대로. 막지 않았으면(PERSON_TABLES 에 태웠으면) 같이 지워졌을 것이다
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A")]
    with Env() as env:
        env.write(notice=config.OPP_RANK_NOTICE_VERSION - 1)
        w = OppEnv(env, ms)
        try:
            out = _proc(w.c)
            assert out["person"] == 1 and _count(w.c, "run_open") == 1, out
            assert out["opp"] == 0 and _count(w.c, "match_opp_rank") == 0, "새 안내 전에 상대 순위를 채웠다"
            env.write()                                                  # 동의 9
            assert _proc(w.c)["opp"] == 1
            env.write(notice=config.OPP_RANK_NOTICE_VERSION - 1)         # 동의 철회에 가까운 낮은 값
            out = _proc(w.c)
            assert out["purged"] and _count(w.c, "match_opp_rank") == 0, "관문 미달인데 줄이 남았다"
            assert _count(w.c, "run_open") == 1, "상대 순위 관문이 사람별 줄까지 지웠다(M4)"
        finally:
            w.close()


def test_opp_rank_follows_key_and_account():
    # M3 — 키가 바뀐 확인 전(key_fp 불일치)엔 안 채우고, 내 계정이 바뀌면 옛 계정 줄을 지운다
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A")]
    with Env() as env:
        w = OppEnv(env, ms)
        try:
            f = store.open_db(env.fifa)
            store.set_trade_state(f, key_fp=store.key_fingerprint("다른 키"))
            f.close()
            assert _proc(w.c)["opp"] == 0 and _count(w.c, "match_opp_rank") == 0, "키가 바뀐 확인 전에 채웠다"
            f = store.open_db(env.fifa)
            store.set_trade_state(f, key_fp=store.key_fingerprint("키-1"))
            f.close()
            assert _proc(w.c)["opp"] == 1
            f = store.open_db(env.fifa)
            store.set_trade_state(f, my_ouid="ouid-다른계정")
            f.close()
            _proc(w.c)
            assert _count(w.c, "match_opp_rank") == 0, "내 계정이 바뀌었는데 옛 계정 줄이 남았다"
        finally:
            w.close()


def test_opp_rank_untouched_while_key_unreadable_109():
    # 109 J8 — --tray 는 키 관문보다 예약이 먼저 선다. 키를 못 읽은 상태(API_KEY "" · KEY_STATE "fail")로 돌아도
    # 지문이 달라 건너뛰기만 하고, 이미 채운 match_opp_rank 줄을 지우지 않는다(M50·M69)
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A")]
    with Env() as env:
        w = OppEnv(env, ms)
        keep_state = config.KEY_STATE
        try:
            assert _proc(w.c)["opp"] == 1
            before = _opp_rows(w.c)
            # 내 계정 줄을 바꿔 둔다 — 지문 검사를 지나면 옛 계정 줄을 지우는 길(test_opp_rank_follows_key_and_account)이라,
            # 검사가 없으면 여기서 줄이 사라진다
            f = store.open_db(env.fifa)
            store.set_trade_state(f, my_ouid="ouid-다른계정")
            f.close()
            config.API_KEY, config.KEY_STATE = "", "fail"
            assert _proc(w.c)["opp"] == 0
            assert _opp_rows(w.c) == before, "키를 못 읽은 채 돈 예약이 상대 순위 줄을 바꿨다"
        finally:
            config.KEY_STATE = keep_state
            w.close()


def test_opp_rank_season_boundary_is_rank_db_one():
    # M7 — 시즌표가 없으면(ends=[]) rank.db 의 사람별 처리 시각의 날(10-10)이 경계. 그날 00:30 은 들고 전날 23:50 은 뺀다
    ms = [_opp_match("in", "2026-10-10T00:30:00", "상대A"), _opp_match("out", "2026-10-09T23:50:00", "상대A")]
    with Env() as env:
        w = OppEnv(env, ms)
        try:
            _proc(w.c, ends=[])
            assert set(_opp_rows(w.c)) == {"in"}, _opp_rows(w.c)
        finally:
            w.close()


def test_opp_rank_season_boundary_when_seq_rolls_before_the_season_table():
    # M7 — 시즌 초기화로 목록이 줄어 seq 가 먼저 오르고 시즌표(ENDS)는 새 종료일을 아직 모른다. 이때 start 는 옛 시즌 시작일이라
    # 그걸 경계로 쓰면 지난 시즌 마지막 날 밤 경기가 새 시즌 스냅숏 순위로 채워진다
    ms = [_opp_match("old", "2026-10-10T22:00:00", "상대A"), _opp_match("new", "2026-10-11T13:00:00", "상대A")]
    with Env() as env:
        w = OppEnv(env, ms)
        try:
            _proc(w.c)
            _msnap(w.c, datetime(2026, 10, 11, 12, 0), [_p(150, elo=1500.0, nick="상대A", grade=5)])
            _proc(w.c)
            ps = json.loads(rc.get_state(w.c)["person_season"])
            assert ps["via"] == "seq", ps          # 이 테스트가 재려는 경로(시즌표 없이 seq 로 넘김)에 실제로 들어왔다
            assert set(_opp_rows(w.c)) == {"new"}, _opp_rows(w.c)
        finally:
            w.close()


def test_opp_band_edges():
    # 손으로 센 경계 — 순위는 상한 포함(200 은 첫 구간), 격차는 칸의 아래 끝 포함(-300 은 둘째 칸)
    assert [rc.opp_rank_band(r) for r in (1, 200, 201, 1000, 1001, 3000, 3001, 10000, 10001)] == \
        [200, 200, 1000, 1000, 3000, 3000, 10000, 10000, None]
    assert [rc.opp_gap_band(1000 + g, 1000) for g in (-301, -300, -151, -150, -51, -50, 49, 50, 149, 150, 299, 300)] == \
        [0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6]
    assert rc.opp_gap_band(None, 1000) is None and rc.opp_rank_band(None) is None


def test_opp_rank_cleared_when_the_season_rolls():
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A")]
    with Env() as env:
        w = OppEnv(env, ms)
        try:
            assert _proc(w.c)["opp"] == 1
            out = _proc(w.c, ends=ENDS + ["2026-10-11"])        # 10-11 에 새 시즌이 시작 — 앱 켤 때의 넘김
            assert out["rolled"] and _count(w.c, "match_opp_rank") == 0, out
            assert out["opp"] == 0, "지난 시즌 경기를 새 시즌 줄로 다시 채웠다"
        finally:
            w.close()


def test_opp_rank_cleared_when_collection_is_turned_off_and_on():
    ms = [_opp_match("m1", "2026-10-10T08:00:00", "상대A")]
    with Env() as env:
        env.write(on_at="2026-10-10T08:00:00.000001")
        w = OppEnv(env, ms)
        try:
            assert _proc(w.c)["opp"] == 1
            env.write(on_at="2026-10-10T20:00:00.000001")        # 껐다 켰다 — 켠 시각이 달라졌다
            out = _proc(w.c)
            assert out["purged"] and _count(w.c, "match_opp_rank") == 0, "껐다 켠 사이를 이어진 것으로 읽었다"
            # 사람별 처리 상태도 같이 비워져(purge_person_if_needed) 다음 스냅숏부터 다시 시작한다 — 그때 다시 채워진다
            _msnap(w.c, T0 + timedelta(hours=6), [_p(150, elo=4000.0, nick="상대A", grade=0)])
            assert _proc(w.c)["opp"] == 1 and set(_opp_rows(w.c)) == {"m1"}, _opp_rows(w.c)
        finally:
            w.close()


import sqlite3  # noqa: E402
import store  # noqa: E402
import watchdog  # noqa: E402 — 테스트 하나마다 시간 한도(멈추면 실패 + 호출 스택)


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            with watchdog.limit(t.__name__):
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
