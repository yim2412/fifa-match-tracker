"""trackhourly.py — 137 조각 ① 1시간 기록 받기(가짜 넥슨 · 네트워크 없음).
보호 장치마다 "막지 않았으면 무엇이 일어났나" 를 먼저 단언한다. 설정 배선은 기본값이 아닌 값으로 잰다.

    python tests/test_trackhourly.py
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import watchdog  # noqa: E402 — config 보다 먼저(FIFA_NO_CRED)
import config  # noqa: E402
import ranker  # noqa: E402
import store  # noqa: E402
import trackhourly as th  # noqa: E402
from ranker import RankerInfo, RankRow  # noqa: E402

REF = "2026-12-09T05:00:00"
NOW = datetime(2026, 12, 9, 5, 52)
DAY = "2026-12-09"
CUT_ELO = {1: 5200.0, 10: 5100.0, 50: 4900.0, 100: 4700.0, 200: 4500.0, 500: 4300.0, 1000: 4000.0, 2000: 3500.0,
           5000: 3000.0, 10000: 2000.0}


@contextlib.contextmanager
def cfg(**kw):
    keep = {k: getattr(config, k) for k in kw}
    for k, v in kw.items():
        setattr(config, k, v)
    try:
        yield
    finally:
        for k, v in keep.items():
            setattr(config, k, v)


def _db():
    return store.open_db(os.path.join(tempfile.mkdtemp(prefix="trackhourly-"), "fifa.db"))


def _track(conn, ouid, nick, sn=None):
    conn.execute("INSERT INTO elo_track (ouid, profile_sn, nickname, added_at) VALUES (?, ?, ?, '2026-12-01')", (ouid, sn, nick))
    conn.commit()


def _tracked(conn):
    return th.load_tracked(conn)


class World:
    """가짜 넥슨 — 쪽 · 계정 검색 · 오픈API 닉네임. 요청마다 기록한다."""

    def __init__(self, ref=REF):
        self.ref = ref
        self.page_ref: dict[int, str | None] = {}      # 쪽별로 다른 기준 시각(없으면 self.ref)
        self.cuts = dict(CUT_ELO)
        self.missing: set[int] = set()                 # 쪽에 없는 순위
        self.people: dict[str, RankerInfo] = {}
        self.nicks: dict[str, str] = {}                # ouid → 지금 닉네임(오픈API)
        self.pages_asked: list[int] = []
        self.persons_asked: list[str] = []
        self.nick_asked: list[str] = []
        self.block_page: int | None = None
        self.block_person: str | None = None
        self.nick_error = False

    def rows(self, page, **_):
        self.pages_asked.append(page)
        if page == self.block_page:
            raise ranker.RankBlocked("막힘")
        size = ranker.RANK_PAGE_SIZE
        rows = [RankRow(rank=r, profile_sn=r, nickname=f"n{r}", elo=e)
                for r, e in self.cuts.items() if (r - 1) // size + 1 == page and r not in self.missing]
        return ranker.RankPageResult(page, rows, "", self.page_ref.get(page, self.ref))

    def person(self, nick, **_):
        self.persons_asked.append(nick)
        if nick == self.block_person:
            raise ranker.RankBlocked("막힘")
        info = self.people.get(nick)
        if info is None:
            return RankerInfo(nickname=nick, ref_time=self.ref)          # 랭킹 밖
        return info

    def nickname(self, ouid):
        self.nick_asked.append(ouid)
        if self.nick_error:
            raise RuntimeError("openapi")
        return self.nicks.get(ouid, ouid.upper())     # 따로 안 정하면 닉네임은 그대로(테스트 계정은 "a" → "A" 꼴)

    def add(self, nick, sn, rank=300, elo=4400.0, ref=None, value=10**15, wdl=(30, 5, 20)):
        self.people[nick] = RankerInfo(nickname=nick, rank=rank, elo=elo, team_value=value, win=wdl[0], draw=wdl[1],
                                       lose=wdl[2], profile_sn=sn, ref_time=ref or self.ref)


def _go(conn, w, now=NOW, tracked=None, **kw):
    kw.setdefault("sleep", lambda s: None)
    kw.setdefault("fetch_nickname", w.nickname)
    return th.run(conn, _tracked(conn) if tracked is None else tracked, now, fetch_rows=w.rows, fetch_person=w.person, **kw)


def _n(conn, table="elo_hourly"):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _status(conn):
    return json.loads(conn.execute("SELECT value FROM trade_state WHERE key = ?", (th.STATUS_KEY,)).fetchone()[0])


def test_one_round_writes_cuts_and_people():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11, rank=300, elo=4400.5, wdl=(30, 5, 20))
    out = _go(c, w)
    assert (out.state, out.ok, out.total, out.wrote, out.ref) == ("ok", 1, 1, True, REF), out
    assert out.cuts == 10 and _n(c, "elo_cut_hourly") == 10, out
    row = c.execute("SELECT * FROM elo_hourly").fetchone()
    assert (row["ouid"], row["taken_at"], row["season_from"], row["elo"], row["rank"], row["team_value"], row["win"],
            row["draw"], row["lose"]) == ("a", REF, REF, 4400.5, 300, 10**15, 30, 5, 20), dict(row)
    assert sorted(set(w.pages_asked)) == [1, 3, 5, 10, 25, 50, 100, 250, 500], w.pages_asked   # 9쪽(1위·10위는 같은 쪽)
    assert w.pages_asked.count(1) == 1, "1쪽은 기준 시각 확인과 컷이 한 번의 요청"
    assert [k for k, _ in out.requests].count("page") == 9 and len(out.requests) == 10


def test_same_ref_second_probe_sends_one_request_and_writes_nothing():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    _go(c, w)
    n_pages, n_people = len(w.pages_asked), len(w.persons_asked)
    # 막지 않았다면: 두 번째도 컷 9쪽과 사람을 다시 받는다(R2) — 처리한 기준 시각 키가 그것을 막는다
    assert n_pages == 9 and n_people == 1
    out = _go(c, w)
    assert out.state == "same" and not out.wrote
    assert len(w.pages_asked) - n_pages == 1 and len(w.persons_asked) == n_people
    assert _n(c) == 1 and _n(c, "elo_cut_hourly") == 10


def test_older_ref_is_ignored():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    _go(c, w)
    w2 = World(ref="2026-12-09T04:00:00")
    w2.add("A", 11, ref="2026-12-09T04:00:00")
    out = _go(c, w2)
    assert out.state == "same" and _n(c) == 1 and w2.persons_asked == []


def test_failed_account_retried_once_in_the_same_hour_only_that_account():
    c = _db()
    _track(c, "a", "A", 11)
    _track(c, "b", "B", 22)
    w = World()
    w.add("A", 11)                                   # B 는 아직 랭킹 밖으로 보인다
    out = _go(c, w)
    assert out.ok == 1 and out.failed == {"b": th.FAIL_UNRANKED}, out
    st = th.load_ref_state(c)
    assert st["failed"] == ["b"] and st["round"] == 1, st
    w.add("B", 22)
    w.persons_asked.clear()
    out = _go(c, w)
    assert w.persons_asked == ["B"], "실패한 계정만 다시"
    assert out.ok == 1 and out.total == 1 and _n(c) == 2, out
    assert th.load_ref_state(c)["round"] == 2
    w.persons_asked.clear()
    out = _go(c, w)
    assert out.state == "same" and w.persons_asked == []


def test_retry_stops_after_two_rounds():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()                                      # A 가 계속 랭킹 밖
    _go(c, w)
    _go(c, w)
    assert w.persons_asked == ["A", "A"]
    out = _go(c, w)                                  # 막지 않았다면 틱마다 한 번씩 더 받는다
    assert out.state == "same" and w.persons_asked == ["A", "A"] and _n(c) == 0


def test_probe_from_next_ref_until_it_changes():
    """처리한 기준 시각 05:00 → 다음(06:00)은 06:50 부터 보이니 그때부터 바뀔 때까지 틱마다 본다."""
    done = {"ref": REF, "round": 1, "failed": []}
    assert th.probe(datetime(2026, 12, 9, 5, 7), None)                     # 처리한 것이 없으면 늘
    assert not th.probe(datetime(2026, 12, 9, 6, 40), done)
    assert th.probe(datetime(2026, 12, 9, 6, 50), done)                    # 경계(>=)
    # 매시 50~59분에만 보던 판이 놓친 자리: 06:51 에 아직 안 바뀌었으면 07:01·07:11 … 에도 본다
    assert th.probe(datetime(2026, 12, 9, 7, 1), done) and th.probe(datetime(2026, 12, 9, 7, 31), done)
    # 넥슨이 밤에 건너뛰어도(22:00 다음 01:00) 계속 본다
    night = {"ref": "2026-12-08T22:00:00", "round": 1, "failed": []}
    assert th.probe(datetime(2026, 12, 9, 0, 21), night)
    assert th.probe(datetime(2026, 12, 9, 6, 0), {**done, "failed": ["b"]})        # 실패 재시도가 남음
    assert not th.probe(datetime(2026, 12, 9, 6, 0), {**done, "failed": ["b"], "round": 2})
    with cfg(TRACK_PROBE_FROM_MIN=20):                                      # 배선 — 기본값이 아닌 값
        assert th.probe(datetime(2026, 12, 9, 6, 20), done) and not th.probe(datetime(2026, 12, 9, 6, 19), done)


def test_matching_sn_needs_no_openapi():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    _go(c, w)
    assert w.nick_asked == []                        # M6 — 저장된 닉네임 검색의 번호가 같으면 오픈API 를 안 부른다


def test_sn_differs_confirms_nickname_and_fixes_it():
    c = _db()
    _track(c, "a", "Old", 11)
    w = World()
    w.add("Old", 999)                                # 옛 닉네임을 다른 사람이 가졌다
    w.add("New", 11, rank=77)
    w.nicks["a"] = "New"
    out = _go(c, w)
    assert w.nick_asked == ["a"] and w.persons_asked == ["Old", "New"], (w.nick_asked, w.persons_asked)
    assert out.ok == 1 and out.renamed == ["a"], out
    assert c.execute("SELECT rank FROM elo_hourly").fetchone()[0] == 77            # 남의 점수가 아니라 내 점수
    r = c.execute("SELECT nickname, profile_sn FROM elo_track").fetchone()
    assert (r["nickname"], r["profile_sn"]) == ("New", 11)


def test_sn_differs_and_name_unchanged_writes_nothing():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 999)
    w.nicks["a"] = "A"
    out = _go(c, w)
    assert out.failed == {"a": th.FAIL_SN} and _n(c) == 0, out        # 남의 줄을 내 기록으로 적지 않는다
    assert c.execute("SELECT profile_sn FROM elo_track").fetchone()[0] == 11


def test_sn_differs_without_openapi_is_a_failure_not_a_guess():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 999)
    real = th.default_fetch_nickname
    th.default_fetch_nickname = lambda: None          # 키가 없는 PC
    try:
        out = th.run(c, _tracked(c), NOW, fetch_rows=w.rows, fetch_person=w.person, sleep=lambda s: None)
    finally:
        th.default_fetch_nickname = real
    assert out.failed == {"a": th.FAIL_NO_NICK} and _n(c) == 0, out
    assert w.nick_asked == []


def test_empty_profile_sn_is_filled_from_first_response():
    c = _db()
    _track(c, "a", "A", None)
    w = World()
    w.add("A", 55)
    w.nicks["a"] = "A"
    out = _go(c, w)
    assert w.nick_asked == ["a"], "N3 — 빈 번호는 오픈API 로 확인"
    assert out.ok == 1 and c.execute("SELECT profile_sn FROM elo_track").fetchone()[0] == 55


def test_empty_profile_sn_with_nickname_change_fixes_name():
    c = _db()
    _track(c, "a", "Old", None)
    w = World()
    w.add("Old", 1234)
    w.add("New", 55)
    w.nicks["a"] = "New"
    out = _go(c, w)
    assert out.ok == 1 and out.renamed == ["a"]
    r = c.execute("SELECT nickname, profile_sn FROM elo_track").fetchone()
    assert (r["nickname"], r["profile_sn"]) == ("New", 55)


def test_empty_profile_sn_and_no_sn_in_response_is_a_failure():
    c = _db()
    _track(c, "a", "A", None)
    w = World()
    w.add("A", None)                                  # 번호를 못 읽은 응답을 첫 값으로 받아들이면 빈 번호가 굳는다
    w.nicks["a"] = "A"
    out = _go(c, w)
    assert out.failed == {"a": th.FAIL_SN} and _n(c) == 0, out
    assert c.execute("SELECT profile_sn FROM elo_track").fetchone()[0] is None


def test_default_nickname_fetch_needs_a_usable_key():
    import nexon_api
    real_api = nexon_api.FCOnlineAPI

    class Fake:
        def __init__(self, key, **_):
            self.key = key

        def get_user_basic(self, ouid):
            return {"nickname": f"nick-{ouid}-{self.key}"}
    nexon_api.FCOnlineAPI = Fake
    try:
        with cfg(API_KEY="", KEY_STATE="ok"):
            assert th.default_fetch_nickname() is None
        with cfg(API_KEY="k", KEY_STATE="fail"):
            assert th.default_fetch_nickname() is None
        with cfg(API_KEY="k", KEY_STATE="ok"):
            assert th.default_fetch_nickname()("a") == "nick-a-k"
    finally:
        nexon_api.FCOnlineAPI = real_api


def test_openapi_error_fails_only_that_account():
    c = _db()
    _track(c, "a", "A", None)
    _track(c, "b", "B", 22)
    w = World()
    w.add("A", 55)
    w.add("B", 22)
    w.nick_error = True
    out = _go(c, w)
    assert out.failed == {"a": th.FAIL_NO_NICK} and out.ok == 1, out


def test_no_ref_in_person_search_is_a_failure():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.people["A"] = RankerInfo(nickname="A", ref_time=None)       # 점검·챌린지 페이지는 랭킹 밖처럼 읽힌다(M1)
    out = _go(c, w)
    assert out.failed == {"a": th.FAIL_NO_REF} and _n(c) == 0, out


def test_person_ref_older_than_page_one_is_failure_then_retried():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11, ref="2026-12-09T04:00:00", elo=1.0)           # 검색 응답이 아직 지난 시간 것(N5)
    out = _go(c, w)
    assert out.failed == {"a": th.FAIL_REF_DIFF} and _n(c) == 0, out     # 막지 않았다면 지난 시간 값이 이 시간에 적힌다
    w.add("A", 11, elo=4444.0)
    out = _go(c, w)
    assert out.ok == 1 and c.execute("SELECT elo FROM elo_hourly").fetchone()[0] == 4444.0


def test_page_with_other_ref_is_dropped():
    w2 = World()
    w2.add("A", 11)
    c2 = _db()
    _track(c2, "a", "A", 11)
    _go(c2, w2)
    assert _n(c2, "elo_cut_hourly") == 10                # 대조: 어긋남이 없으면 열 줄
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    w.page_ref[25] = "2026-12-09T04:00:00"           # 500위 쪽이 아직 지난 시간(R11)
    out = _go(c, w)
    ranks = sorted(r[0] for r in c.execute("SELECT rank FROM elo_cut_hourly"))
    assert 500 not in ranks and len(ranks) == 9 and out.cuts == 9, ranks


def test_cut_rank_missing_in_its_page_is_blank_not_neighbour():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    w.missing = {200}
    # 200위 쪽에 이웃 줄이 있어도(201위) 그 점수를 200위로 적지 않는다
    orig = w.rows

    def rows(page, **kw):
        res = orig(page, **kw)
        if page == 10:
            res.rows.append(RankRow(rank=201, profile_sn=201, nickname="n201", elo=4499.0))
        return res
    w.rows = rows
    out = _go(c, w)
    ranks = sorted(r[0] for r in c.execute("SELECT rank FROM elo_cut_hourly"))
    assert 200 not in ranks and out.cuts == 9, ranks
    assert c.execute("SELECT elo FROM elo_cut_hourly WHERE rank = 500").fetchone()[0] == 4300.0


def test_season_wait_writes_nothing_and_marks_the_hour_done():
    ref2 = "2026-12-09T09:00:00"
    # 대조: 공지된 끝 예정이 없으면 이 시간도 적힌다
    c2 = _db()
    _track(c2, "a", "A", 11)
    wc = World(ref="2026-12-09T04:00:00")
    wc.add("A", 11)
    _go(c2, wc)
    wc.ref = ref2
    wc.add("A", 11, ref=ref2)
    _go(c2, wc)
    assert _n(c2) == 2
    c = _db()
    _track(c, "a", "A", 11)
    w = World(ref="2026-12-09T04:00:00")
    w.add("A", 11)
    _go(c, w)
    assert _n(c) == 1
    w.ref = ref2
    w.add("A", 11, ref=ref2)
    w.pages_asked.clear()
    w.persons_asked.clear()
    out = _go(c, w, planned_end="2026-12-09T08:00:00")
    assert out.state == "wait" and out.reason == "wait" and not out.wrote, out
    assert _n(c) == 1 and _n(c, "elo_cut_hourly") == 10 and w.persons_asked == []      # 사람도 안 부른다
    w.pages_asked.clear()
    out = _go(c, w, planned_end="2026-12-09T08:00:00")
    assert out.state == "same" and len(w.pages_asked) == 1          # 그 시간은 끝 — 확인 한 번만


def test_season_drop_in_signal_page_opens_new_season_for_all_rows():
    c = _db()
    _track(c, "a", "A", 11)
    w = World(ref="2026-10-28T07:00:00")
    w.add("A", 11)
    w.cuts[1000] = 4324.04
    _go(c, w, now=datetime(2026, 10, 28, 7, 55))
    w.ref = "2026-10-29T09:00:00"
    w.cuts[1000] = 2370.23
    w.add("A", 11, ref=w.ref)
    out = _go(c, w, now=datetime(2026, 10, 29, 9, 55))
    assert out.reason == "drop", out
    assert {r[0] for r in c.execute("SELECT season_from FROM elo_hourly WHERE taken_at = ?", (w.ref,))} == {w.ref}
    assert {r[0] for r in c.execute("SELECT season_from FROM elo_cut_hourly WHERE taken_at = ?", (w.ref,))} == {w.ref}


def test_backfill_runs_before_judging_each_round():
    c = _db()
    _track(c, "a", "A", 11)
    w = World(ref="2026-12-07T10:00:00")
    w.add("A", 11)
    _go(c, w, now=datetime(2026, 12, 7, 10, 55))
    w.ref = "2026-12-08T10:00:00"                    # 시즌표가 늦게 와서 12-08 08시 경계를 모르고 적은 줄
    w.add("A", 11, ref=w.ref)
    _go(c, w, now=datetime(2026, 12, 8, 10, 55))
    w.ref = "2026-12-09T05:00:00"
    w.add("A", 11)
    _go(c, w, ends=["2026-12-08"])                   # 이제 시즌표가 안다 — 소급이 12-08 10시를 새 시즌으로
    got = dict(c.execute("SELECT taken_at, season_from FROM elo_hourly ORDER BY taken_at").fetchall())
    assert got["2026-12-08T10:00:00"] == "2026-12-08T10:00:00", got
    assert got["2026-12-09T05:00:00"] == "2026-12-08T10:00:00", got   # 소급이 먼저여야 새 줄이 새 시즌에 선다
    assert got["2026-12-07T10:00:00"] == "2026-12-07T10:00:00"


def test_blocked_page_ends_the_round_marks_the_day_and_next_run_sends_nothing():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    w.block_page = 10
    out = _go(c, w)
    assert out.state == "blocked" and _n(c) == 0 and _n(c, "elo_cut_hourly") == 0, out
    assert store.budget_hit_429(c, DAY, (f"{th.KIND}_block",))
    assert th.load_ref_state(c) is None                # 처리한 시간으로 치지 않는다
    assert out.detail == "막힘", out.detail            # 막힘 문구가 로그까지 간다(12-17 은 코드가 안 남았다)
    asked = len(w.pages_asked)
    w.block_page = None
    out = _go(c, w, now=datetime(2026, 12, 9, 6, 2))   # 막지 않았다면 10분 뒤 틱이 다시 받는다
    assert out.state == "blocked" and len(w.pages_asked) == asked and out.requests == []
    out = _go(c, w, now=datetime(2026, 12, 10, 5, 52))
    assert out.state == "ok" and out.wrote, out        # 다음 날은 다시 받는다


def test_own_block_rests_only_pause_hours_not_the_whole_day():
    """12-17: 03:10 막힘 한 번에 24시까지 쉬어 20시간을 잃었다 — 이 길 자신의 막힘은 TRACK_BLOCK_PAUSE_H 만 쉰다.
    기본값(2)이 아닌 3 으로 재서 상수 배선까지 본다."""
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    w.block_page = 1
    with cfg(TRACK_BLOCK_PAUSE_H=3):
        assert _go(c, w).state == "blocked"            # NOW 05:52 에 막힘
        w.block_page = None
        asked = len(w.pages_asked)
        out = _go(c, w, now=datetime(2026, 12, 9, 8, 51))
        assert out.state == "blocked" and len(w.pages_asked) == asked, out   # 2시간 59분 — 아직 쉰다
        out = _go(c, w, now=datetime(2026, 12, 9, 8, 52))
        assert out.state == "ok" and out.wrote, out    # 3시간 — 같은 날 다시 받는다
    assert store.budget_hit_429(c, DAY, (f"{th.KIND}_block",)), "날짜 막힘 표시는 남아야 끄기 셈이 그대로다"


def test_own_block_without_time_rests_the_whole_day():
    c = _db()
    _track(c, "a", "A", 11)
    store.budget_mark_429(c, DAY, f"{th.KIND}_block")   # 시각을 적기 전의 옛 표시
    w = World()
    w.add("A", 11)
    out = _go(c, w, now=datetime(2026, 12, 9, 23, 50))
    assert out.state == "blocked" and w.pages_asked == [], out


def test_yesterdays_block_time_does_not_shorten_todays_mark():
    c = _db()
    _track(c, "a", "A", 11)
    store.budget_mark_429(c, DAY, f"{th.KIND}_block")
    c.execute("INSERT INTO trade_state (key, value) VALUES (?, ?)", (th.BLOCK_AT_KEY, "2026-12-08T23:30:00"))
    c.commit()
    w = World()
    w.add("A", 11)
    out = _go(c, w, now=datetime(2026, 12, 9, 22, 0))
    assert out.state == "blocked" and w.pages_asked == [], out   # 오늘 막힌 시각을 모르니 그날 내내


def test_other_web_road_block_still_rests_the_whole_day_after_pause():
    c = _db()
    _track(c, "a", "A", 11)
    store.budget_mark_429(c, DAY, "specup_block")
    c.execute("INSERT INTO trade_state (key, value) VALUES (?, ?)", (th.BLOCK_AT_KEY, "2026-12-09T01:00:00"))
    c.commit()
    w = World()
    w.add("A", 11)
    out = _go(c, w, now=datetime(2026, 12, 9, 23, 50))
    assert out.state == "blocked" and w.pages_asked == [], out


def test_other_web_road_blocked_today_means_no_request():
    c = _db()
    _track(c, "a", "A", 11)
    store.budget_mark_429(c, DAY, "specup_block")
    w = World()
    w.add("A", 11)
    out = _go(c, w)
    assert out.state == "blocked" and w.pages_asked == [] and _n(c) == 0


def test_own_block_makes_other_web_roads_rest():
    c = _db()
    store.budget_mark_429(c, DAY, f"{th.KIND}_block")
    assert store.budget_hit_429(c, DAY, store.card_block_kinds())


def test_person_block_stops_the_round_keeps_written_and_lists_rest_as_failed():
    c = _db()
    for o, n, sn in (("a", "A", 1), ("b", "B", 2), ("c", "C", 3)):
        _track(c, o, n, sn)
    w = World()
    for n, sn in (("A", 1), ("B", 2), ("C", 3)):
        w.add(n, sn)
    w.block_person = "B"
    out = _go(c, w)
    assert out.state == "blocked" and out.ok == 1, out
    assert out.failed == {"b": th.FAIL_STOP, "c": th.FAIL_STOP}, out.failed
    assert w.persons_asked == ["A", "B"], "막힌 뒤엔 더 보내지 않는다"
    assert _n(c) == 1 and store.budget_hit_429(c, DAY, (f"{th.KIND}_block",))


def test_http_429_on_person_search_counts_as_block():
    import requests
    resp = requests.Response()
    resp.status_code = 429

    def fake(nick, **_):
        try:
            raise requests.HTTPError("429", response=resp)
        except requests.HTTPError as e:
            raise ranker.RankerError("랭킹 조회 실패") from e

    real = ranker.fetch_manager_rank
    ranker.fetch_manager_rank = fake
    try:
        try:
            th._fetch_person("A")
            raise AssertionError("막힘으로 안 올렸다")
        except ranker.RankBlocked:
            pass
        resp.status_code = 500
        try:
            th._fetch_person("A")
            raise AssertionError("예외가 없다")
        except ranker.RankBlocked:
            raise AssertionError("500 은 막힘이 아니다")
        except ranker.RankerError:
            pass
    finally:
        ranker.fetch_manager_rank = real


def test_should_turn_off_counts_days_after_on_day_with_nondefault_days():
    c = _db()
    for d in ("2026-12-05", "2026-12-06"):
        store.budget_mark_429(c, d, f"{th.KIND}_block")
    with cfg(TRAIT_BLOCK_DAYS=2):
        assert th.should_turn_off(c, "2026-12-04T10:00:00")
        assert not th.should_turn_off(c, "2026-12-05T10:00:00")      # 켠 날 자체는 안 센다
        assert not th.should_turn_off(c, "")
    with cfg(TRAIT_BLOCK_DAYS=3):
        assert not th.should_turn_off(c, "2026-12-04T10:00:00")


def test_daily_cap_stops_the_day_and_writes_nothing_half():
    c2 = _db()
    _track(c2, "a", "A", 11)
    w2 = World()
    w2.add("A", 11)
    with cfg(TRACK_DAILY_CAP=600):
        out = _go(c2, w2)
    assert out.state == "ok" and store.budget_used(c2, DAY, th.KIND) == 10     # 대조: 상한이 없었다면 컷 9 + 사람 1
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    with cfg(TRACK_DAILY_CAP=3):
        out = _go(c, w)
    assert out.state == "cap" and len(out.requests) == 3 and _n(c) == 0 and _n(c, "elo_cut_hourly") == 0, out
    assert store.budget_used(c, DAY, th.KIND) == 3


def test_cap_during_people_phase_keeps_cuts_and_marks_rest_failed():
    c = _db()
    _track(c, "a", "A", 1)
    _track(c, "b", "B", 2)
    w = World()
    w.add("A", 1)
    w.add("B", 2)
    with cfg(TRACK_DAILY_CAP=10):                    # 컷 9 + 사람 1
        out = _go(c, w)
    assert out.state == "cap" and out.ok == 1 and out.failed == {"b": th.FAIL_CAP}, out
    assert _n(c, "elo_cut_hourly") == 10


def test_web_data_off_sends_nothing():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    with cfg(WEB_DATA=False):
        out = _go(c, w)
    assert out.state == "off" and w.pages_asked == [] and w.persons_asked == [] and out.requests == []
    with cfg(WEB_DATA=True):
        assert _go(c, w).state == "ok"               # 대조: 켜면 받는다


def test_zero_tracked_sends_nothing():
    c = _db()
    w = World()
    out = _go(c, w)
    assert out.state == "none" and w.pages_asked == [] and out.requests == []


def test_requests_are_sequential_with_gap_and_stamped():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    sleeps, stamps = [], iter(range(100))
    with cfg(TRACK_REQ_GAP_S=7.5):
        out = _go(c, w, sleep=sleeps.append, clock=lambda: datetime(2026, 12, 9, 5, 52, next(stamps)))
    assert sleeps == [7.5] * (len(out.requests) - 1) and len(out.requests) == 10, (sleeps, out.requests)
    assert out.requests[0] == ("page", "2026-12-09T05:52:00") and out.requests[-1][0] == "person"
    assert [t for _, t in out.requests] == sorted(t for _, t in out.requests)


def test_signal_page_follows_config_rank():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    with cfg(TRACK_SIG_RANK=3000):
        _go(c, w)
    assert 150 in w.pages_asked and 50 in w.pages_asked, w.pages_asked      # 신호 쪽 150(3000위) + 컷 1000위 쪽 50


def test_page_one_without_ref_or_failing_writes_nothing():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    w.page_ref[1] = None
    out = _go(c, w)
    assert out.state == "no_ref" and _n(c) == 0 and _n(c, "elo_cut_hourly") == 0 and len(w.pages_asked) == 1

    def boom(page, **_):
        raise ValueError("깨진 응답")
    out = th.run(c, _tracked(c), NOW, fetch_rows=boom, fetch_person=w.person, fetch_nickname=w.nickname, sleep=lambda s: None)
    assert out.state == "error" and _n(c) == 0                      # 예외를 올리지 않는다

    def broken(page, **_):
        raise ranker.RankerError("점검")
    out = th.run(c, _tracked(c), NOW, fetch_rows=broken, fetch_person=w.person, fetch_nickname=w.nickname, sleep=lambda s: None)
    assert out.state == "error"


def test_rename_found_when_old_name_reads_unranked():
    """닉네임을 바꾸면 옛 닉네임 검색은 "랭킹 밖" 으로 온다 — 거기서 끝내지 않고 오픈API 로 새 닉네임을 찾아 적는다."""
    c = _db()
    _track(c, "a", "Old", 11)
    w = World()
    w.add("New", 11)                                  # "Old" 는 이제 아무도 아니다(랭킹 밖으로 읽힘)
    w.nicks["a"] = "New"
    out = _go(c, w)
    assert out.failed == {} and out.renamed == ["a"] and _n(c) == 1, out
    assert w.persons_asked == ["Old", "New"] and w.nick_asked == ["a"]
    assert c.execute("SELECT nickname FROM elo_track WHERE ouid = 'a'").fetchone()[0] == "New"


def test_unranked_checks_nickname_once_a_day():
    """1만 위 밖 계정은 닉네임 확인을 하루 한 번만 — 매시간 하면 10명이 하루 240번을 쓴다."""
    c = _db()
    _track(c, "a", "A", 11)
    w = World()                                       # A 는 랭킹 밖 · 닉네임 그대로
    out = _go(c, w)
    assert out.failed == {"a": th.FAIL_UNRANKED} and w.nick_asked == ["a"], (out, w.nick_asked)
    w.ref = "2026-12-09T06:00:00"
    out = _go(c, w, now=datetime(2026, 12, 9, 6, 52))
    assert out.failed == {"a": th.FAIL_UNRANKED} and w.nick_asked == ["a"], "같은 날 두 번째는 묻지 않는다"
    w.ref = "2026-12-10T06:00:00"
    _go(c, w, now=datetime(2026, 12, 10, 6, 52))
    assert w.nick_asked == ["a", "a"], "다음 날은 다시 묻는다"


def test_status_line_material_keeps_last_record_time():
    c = _db()
    _track(c, "a", "A", 11)
    _track(c, "b", "B", 22)
    w = World()
    w.add("A", 11)
    _go(c, w)
    st = _status(c)
    assert (st["last_ref"], st["ok"], st["total"], st["reasons"], st["state"]) == (REF, 1, 2, {"unranked": 1}, "ok"), st
    assert '"A"' not in json.dumps(st) and '"B"' not in json.dumps(st), "닉네임은 상태에 안 적는다"
    w.ref = "2026-12-09T06:00:00"
    w.add("A", 11, ref=w.ref)
    w.block_page = 3
    _go(c, w, now=datetime(2026, 12, 9, 6, 52))
    st = _status(c)
    assert st["state"] == "blocked" and st["last_ref"] == REF, st    # 못 적은 시간은 마지막 기록 시각을 안 바꾼다


def test_duplicate_row_for_same_time_is_ignored():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11, elo=1.0)
    _go(c, w)
    c.execute("DELETE FROM trade_state WHERE key = ?", (th.REF_KEY,))         # 처리 표시가 사라진 길(복원 등)
    c.commit()
    w.add("A", 11, elo=2.0)
    _go(c, w)
    assert _n(c) == 1 and c.execute("SELECT elo FROM elo_hourly").fetchone()[0] == 1.0     # N17


def test_load_tracked_reads_elo_track():
    c = _db()
    _track(c, "a", "A", 11)
    assert th.load_tracked(c) == [{"ouid": "a", "nickname": "A", "profile_sn": 11}]


# ── 조각 ② 가 쓰는 것: 멈춤 · 기록 지우기 · 공지 끝 시각 · 상태 줄 재료 ─────────────

def test_cancel_before_first_request_sends_nothing():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    res = _go(c, w, cancel=lambda: True)
    assert res.state == "cancelled", f"멈춤이 상태로 안 왔다: {res.state}"
    assert w.pages_asked == [] and w.persons_asked == [], "멈췄는데 요청을 보냈다"
    assert c.execute("SELECT COUNT(*) FROM api_budget").fetchone()[0] == 0, "멈췄는데 하루 계수를 썼다"


def test_cancel_during_gap_stops_before_next_request():
    c = _db()
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    flag = []
    res = _go(c, w, sleep=lambda s: flag.append(s), cancel=lambda: bool(flag))
    assert res.state == "cancelled", f"간격 중 멈춤이 상태로 안 왔다: {res.state}"
    assert len(w.pages_asked) == 1 and w.persons_asked == [], f"간격 뒤에도 보냈다: {w.pages_asked} {w.persons_asked}"


def _seed_full(c):
    _track(c, "a", "A", 11)
    w = World()
    w.add("A", 11)
    assert _go(c, w).wrote
    c.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, '2026-12-09')", (th.NICK_DAY_PREFIX + "a",))
    c.commit()
    return w


def test_clear_wipes_records_and_keys_but_keeps_list_and_this_hour():
    c = _db()
    _seed_full(c)
    assert _n(c) and _n(c, "elo_cut_hourly") and th.load_status(c) is not None
    th.clear(c)
    assert _n(c) == 0 and _n(c, "elo_cut_hourly") == 0, "두 표를 안 지웠다"
    keys = {k for (k,) in c.execute("SELECT key FROM trade_state")}
    assert th.STATUS_KEY not in keys, "상태 줄 키가 남았다(N6)"
    assert not any(k.startswith(th.NICK_DAY_PREFIX) for k in keys), "닉네임 확인 날이 남았다"
    assert not any(k.startswith("track_season") for k in keys), "시즌 신호 키가 남았다(M3)"
    st = th.load_ref_state(c)
    assert st and st["ref"] == REF, "이번 시간 기준 시각을 지웠다 — 지운 뒤 같은 시간 몫이 바로 다시 생긴다(N15)"
    assert st["round"] >= th.MAX_ROUNDS and st["failed"] == [], "재시도가 남아 같은 시간을 다시 받는다"
    assert not th.probe(NOW, st), "지운 직후 틱이 같은 시간을 다시 확인한다"
    assert th.load_tracked(c), "따라가기 명단까지 지웠다(U8)"


def test_clear_then_next_hour_writes_again_as_first_record():
    c = _db()
    _seed_full(c)
    th.clear(c)
    w = World(ref="2026-12-09T06:00:00")
    w.add("A", 11, ref="2026-12-09T06:00:00")
    res = _go(c, w, now=datetime(2026, 12, 9, 6, 55))
    assert res.wrote and _n(c) == 1, f"지운 뒤 다음 시간이 안 쌓인다: {res.state}"


def test_clear_without_any_record_is_fine():
    c = _db()
    th.clear(c)
    assert th.load_ref_state(c) is None


def test_planned_end_uses_notice_only_when_it_matches_the_table():
    from datetime import date
    n = (date(2026, 12, 24), date(2026, 11, 26))
    assert th.planned_end(None, ["2026-11-26"]) is None, "공지가 없으면 대기 창을 두면 안 된다(N12)"
    want = f"2026-12-24T{config.SEASON_CUTOFF_H:02d}:00:00"
    assert th.planned_end(n, ["2026-10-29", "2026-11-26"]) == want, "시즌표와 맞는 공지를 버렸다"
    assert th.planned_end(n, []) == want, "시즌표가 없으면 공지를 믿는다"
    assert th.planned_end(n, ["2026-11-20"]) == want, "시즌표가 늦으면 공지를 믿는다"
    assert th.planned_end(n, ["2026-11-26", "2026-12-24"]) is None, "끝난 시즌의 옛 공지를 썼다"
    assert th.planned_end(n, ["엉터리"]) == want


def test_load_status_broken_or_missing_is_none():
    c = _db()
    assert th.load_status(c) is None
    c.execute("INSERT INTO trade_state (key, value) VALUES (?, '{깨짐')", (th.STATUS_KEY,))
    assert th.load_status(c) is None
    c.execute("UPDATE trade_state SET value = '[1]' WHERE key = ?", (th.STATUS_KEY,))
    assert th.load_status(c) is None


def _two_tracked():
    c = _db()
    _track(c, "a", "A", 11)
    _track(c, "b", "B", 12)
    return c


def test_clear_elo_keeps_track_list_only_when_hourly_on():
    for on, kept in (("1", True), ("", False)):
        c = _two_tracked()
        with cfg(TRACK_HOURLY_ON=on):
            store.clear_elo(c, None)
        n = c.execute("SELECT COUNT(*) FROM elo_track").fetchone()[0]
        assert (n == 2) == kept, f"토글 {on!r} 인데 명단 {n}줄 (R13)"
        c2 = _two_tracked()
        with cfg(TRACK_HOURLY_ON=on):
            store.clear_elo(c2, "a")
        n = c2.execute("SELECT COUNT(*) FROM elo_track").fetchone()[0]
        assert n == (2 if kept else 1), f"keep_ouid 길: 토글 {on!r} 인데 명단 {n}줄"


def _marker_db():
    from pathlib import Path as _P
    d = _P(tempfile.mkdtemp(prefix="trackclr-")) / "fifa.db"
    c = store.open_db(d)
    _track(c, "a", "A", 11)
    c.close()
    return d


def _track_rows(d):
    c = store.open_db(d)
    try:
        return c.execute("SELECT COUNT(*) FROM elo_track").fetchone()[0]
    finally:
        c.close()


def test_deferred_clear_uses_the_toggle_at_press_time():
    for at_press, later, kept in (("1", "", True), ("", "1", False)):
        d = _marker_db()
        with cfg(TRACK_HOURLY_ON=at_press):
            store.mark_clear_elo(d, None)
        with cfg(TRACK_HOURLY_ON=later):
            assert store.clear_elo_pending(d)
        n = _track_rows(d)
        assert (n == 1) == kept, f"누른 때 {at_press!r} · 지울 때 {later!r} → 명단 {n}줄(N10 — 누른 때 값이어야)"


def test_old_one_line_marker_reads_as_toggle_off():
    d = _marker_db()
    store._clear_marker(d).write_text("", encoding="utf-8")   # 옛 버전이 남긴 한 줄 표시
    with cfg(TRACK_HOURLY_ON="1"):
        assert store.clear_elo_pending(d)
    assert _track_rows(d) == 0, "옛 표시를 켜짐으로 읽었다"


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            keep, config.WEB_DATA = config.WEB_DATA, True
            try:
                with watchdog.limit(t.__name__):
                    t()
            finally:
                config.WEB_DATA = keep
            print(f"[OK]   {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"[FAIL] {t.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[ERR]  {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
