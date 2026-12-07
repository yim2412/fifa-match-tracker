"""랭커 메타 ② 스냅숏 읽기(rankmeta.py · 2.4.1) 테스트 — 지어낸 rank.db 로, 네트워크 없이.

pytest 없이 `python tests/test_rankmeta.py`. 구단주·닉네임·프로필 번호는 전부 지어낸 값이다.
"""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import statistics
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import watchdog  # noqa: E402 — 109 J8 · config 보다 먼저(FIFA_NO_CRED)
import config
import predict
import rankcollect as rc
import rankmeta as M
from seasons import Season

T0 = datetime(2026, 10, 1, 9, 0, 0)


class DB:
    """지어낸 rank.db — snap(...) 로 스냅숏을 하나씩 더한다."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rankmeta_"))
        self.path = self.dir / "rank.db"
        self.conn = rc.open_rank_db(self.path)
        self.sid = 0
        M.clear_cache()

    def snap(self, at: datetime, rows: list[dict], *, ref: datetime | None = None, seq: int = 1,
             cuts: dict | None = None) -> int:
        """rows: [{sn, rank, nick, elo, w, d, l, color, form, grade, value}] — 빠진 칸은 기본값."""
        self.sid += 1
        sid = self.sid
        with self.conn:
            self.conn.execute("INSERT INTO snapshots (id, taken_at, row_count, dup_count, top_elo, season_seq, new_season,"
                              " ended_season) VALUES (?, ?, ?, 0, NULL, ?, 0, 90)",
                              (sid, at.isoformat(timespec="seconds"), len(rows), seq))
            self.conn.executemany(
                "INSERT INTO snapshot_rows VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(sid, r["rank"], r["sn"], r.get("nick", f"n{r['sn']}"), 1, r.get("value", 1_000_000_000),
                  r.get("elo", 3000.0), r.get("w", 0), r.get("d", 0), r.get("l", 0), r.get("color", "A"), r.get("count", 11),
                  r.get("form", "4-2-3-1"), r.get("grade", 2), 2, 2) for r in rows])
            self.conn.execute("INSERT INTO snapshot_meta (snapshot_id, ref_time) VALUES (?, ?)",
                              (sid, ref.isoformat(timespec="seconds") if ref else None))
            self.conn.executemany("INSERT INTO cut_elo VALUES (?,?,?)", [(sid, k, v) for k, v in (cuts or {}).items()])
        return sid

    def ro(self):
        return rc.open_rank_db_ro(self.path)

    def close(self):
        self.conn.close()
        shutil.rmtree(self.dir, ignore_errors=True)


def using(fn):
    db = DB()
    try:
        fn(db)
    finally:
        db.close()


def person(sn, rank, **kw):
    return {"sn": sn, "rank": rank, **kw}


# ── 공통 ─────────────────────────────────────────────────────────────────

def test_latest_pair_gap_and_ref_time():
    def body(db):
        db.snap(T0, [person(1, 1)])
        db.snap(T0 + timedelta(hours=37), [person(1, 1)])
        p = M.latest_pair(db.conn)
        assert p is not None and not p.ok and round(p.hours) == 37, p
        assert "37시간" in M.pair_text(p)
        # 수집 시각은 40시간 떨어졌지만 넥슨 기준 시각은 24시간 — 기준 시각으로 잰다
        db.snap(T0 + timedelta(hours=77), [person(1, 1)], ref=T0 + timedelta(hours=61))
        p = M.latest_pair(db.conn)
        assert p.ok and round(p.hours) == 24, p
    using(body)


def test_latest_pair_only_current_season():
    def body(db):
        db.snap(T0, [person(1, 1)], seq=1)
        db.snap(T0 + timedelta(hours=24), [person(1, 1)], seq=2)
        assert M.latest_pair(db.conn) is None
        assert "둘 이상" in M.pair_text(None)
    using(body)


def test_pair_without_raw_rows_is_skipped():
    def body(db):
        db.snap(T0, [person(1, 1)])
        db.snap(T0 + timedelta(hours=24), [person(1, 1)])
        db.snap(T0 + timedelta(hours=48), [person(1, 1)])
        with db.conn:
            db.conn.execute("DELETE FROM snapshot_rows WHERE snapshot_id = 3")   # 원본이 지워진 스냅숏(집계만 남음)
        p = M.latest_pair(db.conn)
        assert (p.a["id"], p.b["id"]) == (1, 2), p
    using(body)


def test_formation_group():
    g = M.formation_group
    assert g("4-1-2-3", "raw") == "4-1-2-3" and g("-", "raw") == "" and g("", "back") == ""
    assert g("4-1-2-3", "back") == "4백" and g("4-1-2-3", "front") == "앞줄 3명"
    assert g("5-2-1-2", "back") == "5백" and g("4-2-4", "front") == "앞줄 4명"
    assert g("1-1-4-1-3", "back") == "" and g("4-x-3", "front") == "" and g("-", "front") == ""
    assert M.blank_label("formation", "back") == M.BLANK_GROUP and M.blank_label("formation") == M.BLANK_FORMATION


def test_group_meta_regroups_and_recomputes():
    t = rc.MetaTrend("2026-10-08T09:00:00", "2026-10-01T09:00:00", 7.0, {
        "team_color": [rc.MetaRow("A", 10, 100.0, 10, 100.0, 0.0, False)],
        "formation": [rc.MetaRow("4-2-3-1", 3, 30.0, 1, 10.0, 20.0, True),
                      rc.MetaRow("4-1-2-3", 3, 30.0, 1, 10.0, 20.0, True),
                      rc.MetaRow("5-2-1-2", 4, 40.0, 8, 80.0, -40.0, True)]}, False)
    g = M.group_meta(t, "back")
    rows = {r.key: r for r in g.rows["formation"]}
    assert set(rows) == {"4백", "5백"}, rows
    assert rows["4백"].now_n == 6 and rows["4백"].then_n == 2 and abs(rows["4백"].now_pct - 60) < 1e-9
    assert abs(rows["4백"].diff_pp - 40) < 1e-9
    assert not rows["4백"].thin and not rows["5백"].thin   # 묶은 인원으로 다시(각 줄은 흐림이었다)
    assert g.rows["team_color"] is t.rows["team_color"]
    assert M.group_meta(t, "raw") is t


def test_is_champ_one_place():
    assert rc.is_champ(0) and rc.is_champ(1) and not rc.is_champ(2) and not rc.is_champ(None)
    src = Path(rc.__file__).read_text(encoding="utf-8")
    assert '"grade"] <= 1' not in src and '"grade"] == 0' not in src
    # 첫 달성(N12 챔스 · 55 슈챔)은 판정 함수를 받아 같은 코드로 돈다 — 챔스 쪽이 is_champ 를 넘기는지
    assert '_first_reach(conn, "champ_watch", "champ_first", is_champ,' in src
    assert rc.is_top20_mark(0) and not rc.is_top20_mark(1) and not rc.is_top20_mark(None)


# ── B2 하루 승률 ─────────────────────────────────────────────────────────

def _day_world(db):
    a = [person(1, 1, w=10, l=10, color="A"), person(2, 2, w=10, l=10, color="A"),
         person(3, 150, w=10, l=10, color="B"),
         person(4, 300, w=10, l=10, color="B"),          # 앞 순위 300 → 상위 200 밖(뒤에서 150 이어도)
         person(5, 5, w=10, l=10, color="A"),            # 그 사이 팀컬러를 바꿈 → 팀컬러 표에서 뺌
         person(6, 6, w=10, l=10, color="A"),            # 승이 줄었음(넥슨 보정) → 뺌
         person(7, 7, w=10, l=10, color="C")]            # 1만 위 밖으로 빠짐
    b = [person(1, 1, w=16, d=1, l=14, color="A"), person(2, 3, w=12, l=18, color="A"),
         person(3, 140, w=13, l=12, color="B"), person(4, 150, w=40, l=10, color="B"),
         person(5, 4, w=15, l=10, color="B"), person(6, 8, w=8, l=11, color="A")]
    db.snap(T0, a)
    db.snap(T0 + timedelta(hours=24), b)


def test_day_winrate_rules():
    def body(db):
        _day_world(db)
        r = M.day_winrate(db.conn, top=200)
        assert r.ready
        assert r.users == 4 and r.negative == 1, (r.users, r.negative)   # 1·2·3·5 (4 는 앞 순위로 밖 · 6 음수 · 7 빠짐)
        assert (r.win, r.draw, r.lose) == (6 + 2 + 3 + 5, 1, 4 + 8 + 2 + 0)
        assert r.changed["team_color"] == 1 and r.changed["formation"] == 0
        colors = {x.key: x for x in r.tables["team_color"]}
        assert set(colors) == {"A", "B"} and colors["A"].users == 2 and colors["B"].users == 1, colors
        assert colors["A"].win == 8 and colors["A"].lose == 12
        assert abs(colors["A"].rate - 8 * 100 / 20) < 1e-9
        assert colors["A"].thin and colors["A"].no_diff        # 2명 · 21판 — 구간이 넓다
        # 전체(구간 무관 · 남은 사람): 1·2·3·4·5 — 6 은 음수
        assert abs(r.all_rate - (6 + 2 + 3 + 30 + 5) * 100 / (46 + 4 + 8 + 2 + 0 + 0)) < 1e-9, r.all_rate
        assert sum(x.users for x in r.tables["formation"]) == 4
    using(body)


def test_day_winrate_not_ready_when_gap_too_long():
    def body(db):
        db.snap(T0, [person(1, 1, w=1)])
        db.snap(T0 + timedelta(hours=40), [person(1, 1, w=3)])
        r = M.day_winrate(db.conn)
        assert not r.ready and r.tables == {}
    using(body)


def test_wilson():
    lo, hi = M.wilson(150, 300)
    assert abs((hi - lo) / 2 - 0.0560) < 0.002, (lo, hi)    # R6: 300판 ±5.6%p
    assert M.wilson(0, 0) == (0.0, 1.0)


# ── B3 가성비 ────────────────────────────────────────────────────────────

def _team(sn0, color, n, elo, w, lose, value, champs):
    return [person(sn0 + i, sn0 + i, color=color, elo=elo, w=w, l=lose, value=value,
                   grade=1 if i < champs else 3) for i in range(n)]


def _people(sn0, color, elos, value):
    """elos 한 줄에 한 사람 — 순위는 sn 그대로(모두 1만 위 안)."""
    return [person(sn0 + i, sn0 + i, color=color, elo=e, value=value) for i, e in enumerate(elos)]


def test_value_score_residual_by_hand():
    """134 — 구단가치 칸 평균 대비 잔차의 팀컬러 평균 · ± 95% 폭 · 흐림. 손으로 센 값(ROADMAP "134 설계" 골든)."""
    e = config.B4_EDGES

    def body(db):
        rows = (_people(1000, "A", [3100.0] * 10 + [3200.0] * 10, e[0] - 1)     # 칸 0(경계 바로 아래)
                + _people(2000, "", [3000.0] * 10, e[0] - 1)                    # 빈 이름 — 칸 0 기준선에 든다
                + _people(3000, "B", [3000.0] * 10 + [3100.0] * 10, e[0])       # 정확히 경계 → 칸 1
                + [person(3100, 3100, color="B", elo=9999.0, value=None)]       # 구단가치 없음 — n 에서 빠짐(인원 칸엔 든다)
                + _people(4000, "", [3300.0] * 10, e[0])                        # 빈 이름 — 칸 1
                + _people(5000, "C", [3500.0 + i for i in range(19)], e[1])     # 19명 — 없음
                + _people(6000, "D", [3400.0] * 20, e[2])                       # 칸 혼자 · 모두 같음 → 0 · 폭 0 · 흐림
                + _people(7000, "E", [3000.0] * 20, e[3])                       # sd 0 · 잔차 −100 → 흐리지 않음
                + _people(8000, "", [3200.0] * 20, e[3]))
        db.snap(T0, rows)
        s = M.value_score(db.conn)
        by = {r.key: r for r in s.rows}
        assert s.scored and s.eligible == 4, (s.scored, s.eligible)
        # 칸 0: A 20명(합 63,000) + 빈 이름 10명(30,000) → 평균 3,100 · A 잔차 0 ×10, +100 ×10
        sd = math.sqrt(20 * 50 ** 2 / 19)
        ci = 1.96 * sd / math.sqrt(20)
        assert abs(by["A"].score - 50.0) < 1e-9 and abs(by["A"].score_ci - ci) < 1e-9 and by["A"].score_sig, by["A"]
        # 칸 1: B 20명(61,000) + 빈 이름 10명(33,000) → 평균 3,133.33 · B 평균 3,050 → −83.33(경계값이 칸 0 에 들면 다른 값)
        assert abs(by["B"].score - (3050.0 - 94000 / 30)) < 1e-9 and abs(by["B"].score_ci - ci) < 1e-9, by["B"]
        assert by["B"].users == 21, "인원 칸은 구단가치가 빈 사람도 센다"
        assert by["C"].score is None and by["C"].score_ci is None and not by["C"].score_sig
        assert by["D"].score == 0.0 and by["D"].score_ci == 0.0 and not by["D"].score_sig, "|0| > 0 은 거짓이라 흐려야 한다"
        assert abs(by["E"].score + 100.0) < 1e-9 and by["E"].score_ci == 0.0 and by["E"].score_sig
        assert by[""].score is None, "빈 이름은 기준선에만 든다"
        assert [r.key for r in s.rows][:4] == ["A", "D", "B", "E"], [r.key for r in s.rows]
    using(body)


def test_value_score_two_teams_and_none():
    """옛 B3_MIN_TEAMS 는 없다 — 2종이어도 20명이면 낸다 · 20명 넘는 팀컬러가 없으면 scored 거짓."""
    def body(db):
        db.snap(T0, _team(1000, "P", 20, 4000.0, 6, 4, 5, 20) + _team(2000, "Q", 20, 3900.0, 5, 5, 4, 1))
        s = M.value_score(db.conn)
        assert s.scored and s.eligible == 2 and all(r.score is not None for r in s.rows)
    using(body)

    def body2(db):
        db.snap(T0, _team(1000, "P", 19, 4000.0, 6, 4, 5, 19) + _team(2000, "Q", 3, 3900.0, 5, 5, 4, 1))
        s = M.value_score(db.conn)
        assert not s.scored and s.eligible == 0 and all(r.score is None for r in s.rows)
    using(body2)


def test_value_score_champ_dim_edge():
    """134 U4 — 구간 안 챔스 이상이 B3_CHAMP_DIM_PCT(95) 이상이면 흐림. 949/1000 = 94.9 거짓 · 950/1000 = 95.0 참."""
    assert config.B3_CHAMP_DIM_PCT == 95
    for champs, dim in ((949, False), (950, True)):
        def body(db, champs=champs, dim=dim):
            rows = _team(1, "P", 1000, 3000.0, 1, 1, 5, champs)
            rows[-1]["value"] = None   # 구단가치가 빈 사람도 챔스 분모에 든다
            db.snap(T0, rows + [person(5000, 5000, grade=3)])   # 구간(top=1000) 밖 — 안 센다
            s = M.value_score(db.conn, 1000)
            assert abs(s.champ_all - champs / 10) < 1e-9 and s.champ_dim is dim, (s.champ_all, s.champ_dim)
            b = M.team_color_board(db.conn, 1000)
            assert (b.champ_all, b.champ_dim) == (s.champ_all, s.champ_dim)
        using(body)


def test_team_color_board_bundles_by_hand():
    """67 R1 — 가성비·하루 승률을 팀컬러 하나로 묶기만 · 빈 이름·"-" 뺌(점유율 분모도) · 겹치는 이름은 "(구분 전)" 키."""
    dup = sorted(config.TEAMCOLOR_DUP_NAMES)[0]

    def body(db):
        def snap(w, dup_lose):
            return (_team(1000, "P", 20, 4000.0, w, 10, 5_000_000_000, 20) + _team(2000, dup, 10, 3900.0, w // 2, dup_lose, 4, 1)
                    + _team(3000, "-", 5, 3000.0, 1, 1, 1, 0) + _team(4000, "", 5, 3000.0, 1, 1, 1, 0))
        db.snap(T0, snap(10, 10))
        db.snap(T0 + timedelta(hours=24), snap(30, 20))         # P: 하루 +20승 0패 · dup: +10승 +10패
        b = M.team_color_board(db.conn)
        assert [r.key for r in b.rows] == ["P", f"{dup} (구분 전)"], [r.key for r in b.rows]
        assert b.total == 30 and [round(r.share, 4) for r in b.rows] == [round(2000 / 30, 4), round(1000 / 30, 4)]
        assert b.day_ready
        p = b.rows[0]
        assert (p.name, p.users, p.day_rate) == ("P", 20, 100.0), p        # 하루 20승 0패 — 승÷(승+패)
        vs = {r.key: r for r in M.value_score(db.conn).rows}
        assert (p.elo, p.rate, p.value, p.champ) == (vs["P"].elo, vs["P"].rate, vs["P"].value, vs["P"].champ)
        assert (p.score, p.score_ci, p.score_sig) == (vs["P"].score, vs["P"].score_ci, vs["P"].score_sig)
        assert p.score is not None and b.rows[1].score is None   # 겹치는 이름 팀컬러는 10명
        assert b.rows[1].name == dup and abs(b.rows[1].day_rate - 50.0) < 1e-9   # 10승 10패
        assert M.team_color_board(db.conn) is b, "같은 rank.db 인데 캐시를 안 썼다"
    using(body)


def test_tc_detail_week_change_bins_owners():
    """67 R2 — 지난주 시점 묶음(snap_id)이 지금과 다른 값(시점 인자가 빠지거나 캐시 키에 없으면 둘이 같아진다 · 2회차 [상] 1) ·
    구간별 줄 = value_bins.cross 의 그 줄 · 대표 구단주 = 그 팀컬러 안에서 점수 높은 순 셋(다른 팀컬러의 더 높은 사람은 안 든다)."""
    def body(db):
        def rows(p_elo, p_w):
            return (_team(1000, "P", 20, p_elo, p_w, 10, 5_000_000_000, 10) + _team(2000, "Q", 20, 3900.0, 50, 50, 4_000_000_000, 20)
                    + _team(3000, "R", 20, 3800.0, 50, 50, 3_000_000_000, 20) + _team(4000, "S", 20, 3700.0, 45, 55, 2_000_000_000, 20)
                    + _team(5000, "U", 20, 3600.0, 40, 60, 1_000_000_000, 20))
        first = db.snap(T0, rows(3500.0, 10))
        last = rows(4000.0, 30)
        last[0]["elo"], last[1]["elo"] = 4500.0, 4400.0     # P 안 점수 순 — n1000 · n1001 이 위
        last[20]["elo"] = 4450.0                              # Q 의 한 사람이 P 둘째보다 높다 — 팀컬러 거르기를 잰다
        db.snap(T0 + timedelta(days=6, hours=12), rows(3900.0, 20))   # 하루 안 짝 — 지금 쪽엔 하루 승률이 있어야 아래 단언이 잰다
        db.snap(T0 + timedelta(days=7), last)
        d = M.tc_detail(db.conn, "P")
        assert d.now is not None and d.then is not None and d.then_at[:10] == T0.date().isoformat(), d.then_at
        assert abs(d.then.elo - 3500.0) < 1e-9 and d.now.elo > 4000.0, (d.then.elo, d.now.elo)
        assert d.then.rate == 50.0 and d.now.rate == 75.0, (d.then.rate, d.now.rate)   # 10승 10패 → 30승 10패
        assert [o.nickname for o in d.owners] == ["n1000", "n1001", "n1002"], d.owners
        assert (d.owners[0].rank, d.owners[0].win, d.owners[0].lose) == (1000, 30, 10)
        cross = {c: cells for c, _n, cells in M.value_bins(db.conn).cross}
        assert d.bins and [c for _b, c in d.bins] == cross["P"]
        assert M.tc_detail(db.conn, "없음").now is None
        assert M.team_color_board(db.conn).day_ready and d.now.day_rate is not None
        assert M.team_color_board(db.conn, snap_id=first).day_ready is False, "지난 시점에 오늘 하루 승률을 붙였다"
        assert d.then.day_rate is None
        assert M.value_score(db.conn, snap_id=first).at[:10] == T0.date().isoformat()
    using(body)


# ── B4 구단가치 · B6 구간 평균 ────────────────────────────────────────────

def test_value_bins():
    def body(db):
        rng = random.Random(3)
        rows = []
        for i in range(800):
            color = "X" if i % 2 else ("Y" if i % 4 == 0 else "Z")
            rows.append(person(i + 1, i + 1, value=int(rng.uniform(1e9, 4e10)), elo=4000 - i, color=color,
                               grade=1 if i < 300 else 3, w=10, l=10))
        db.snap(T0, rows)
        b = M.value_bins(db.conn)
        assert len(b.bins) == len(config.B4_EDGES) + 1 and sum(x.users for x in b.bins) == 800
        assert [x.hi for x in b.bins[:-1]] == list(config.B4_EDGES), [x.hi for x in b.bins]
        assert b.bins[0].lo is None and b.bins[-1].hi is None
        assert {c for c, _n, _cells in b.cross} == {"X", "Y", "Z"}
        for _c, n, cells in b.cross:
            assert abs(sum(c.share for c in cells if c) - 100) < 1e-6 or any(c is None for c in cells)
        assert all(len(best) <= 3 for best in b.best)
    using(body)


def test_value_bins_edges_do_not_follow_the_snapshot():
    """3.16.6 — 경계는 config 고정이다. 값이 전부 열 배가 돼도 경계는 그대로이고 사람만 다른 칸으로 간다.
    분위로 자르던 때는 경계가 값을 따라 열 배가 돼 칸 인원이 그대로였다(먼저 그 차이를 단언한다)."""
    def body(db):
        rows = [person(i + 1, i + 1, value=(i + 1) * 20_000_000) for i in range(800)]   # 0.2억~160억
        db.snap(T0, rows)
        low = M.value_bins(db.conn)
        assert low.bins[0].users != 80, "8분위처럼 칸마다 100명씩 갈리면 고정 경계를 못 잰다"
        assert low.bins[0].users == sum(1 for r in rows if r["value"] < config.B4_EDGES[0])
        assert low.bins[-1].users == 0 and low.bins[-1].elo is None   # 빈 칸도 자리를 지킨다
    using(body)
    def body10(db):
        rows = [person(i + 1, i + 1, value=(i + 1) * 200_000_000) for i in range(800)]  # 2억~1,600억
        db.snap(T0, rows)
        high = M.value_bins(db.conn)
        assert [x.hi for x in high.bins[:-1]] == list(config.B4_EDGES)
        assert high.bins[-1].users == sum(1 for r in rows if r["value"] >= config.B4_EDGES[-1]) > 0
    using(body10)


def test_value_bins_cells_and_best():
    """칸 인원 5 미만은 빈칸 · 팀컬러 안 씀("")은 구간 상위에 안 나옴 · 구간 값이 채워짐(변이 생존 3줄)."""
    def body(db):
        rows = []
        for i in range(400):                      # 3억~1,200억 — 고정 경계(config.B4_EDGES) 칸이 전부 찬다
            rows.append(person(i + 1, i + 1, value=(i + 1) * 300_000_000, elo=3000.0 + i, color="X", w=10, l=10))
        for i in range(20):                       # W 20명 — 맨 위 구간에 16 · 맨 아래에 4(빈칸)
            rows.append(person(1000 + i, 1000 + i, value=(1100 + i) * 100_000_000 if i < 16 else 100_000_000 + i,
                               elo=2000.0, color="W"))
        for i in range(10):                       # 팀컬러 안 씀 — ELO 가 가장 높아도 상위 목록엔 없다
            rows.append(person(2000 + i, 2000 + i, value=(1105 + i) * 100_000_000, elo=9999.0, color=""))
        db.snap(T0, rows)
        b = M.value_bins(db.conn)
        assert all(x.elo is not None and x.users for x in b.bins), b.bins
        cross = {c: cells for c, _n, cells in b.cross}
        assert cross["W"][0] is None and cross["W"][-1] is not None and cross["W"][-1].users == 16, cross["W"]
        assert all(c != "" for best in b.best for c, _e, _n in best)
        assert b.best[-1][0][0] == "X"
    using(body)


def test_winrate_peers_band():
    steps = sorted([(60.0, 3500.0 + (i % 50), 10.0) for i in range(400)]
                   + [(60.0, 4500.0, -50.0) for _ in range(400)])
    res = M.WinrateElo(pairs=3, steps=steps)
    p = M.winrate_peers(res, 60.0, 3520.0)
    assert p.band == 100 and p.median == 10.0 and p.n == 400, p
    p = M.winrate_peers(res, 60.0, None)
    assert p.band is None and p.n == 800
    assert M.winrate_peers(res, 20.0, 3500.0) is None


def test_tier_means_tier_cut_and_grouping():
    def body(db):
        db.snap(T0, [person(1, 1, elo=4000.0, form="4-2-3-1"), person(2, 2, elo=3800.0, form="4-1-2-3"),
                     person(3, 300, elo=3000.0, form="5-3-2")])
        m = M.tier_means(db.conn, top=200, how="back")
        f = {x.key: x for x in m.tables["formation"]}
        assert set(f) == {"4백"} and f["4백"].users == 2 and f["4백"].elo == 3900.0
    using(body)


# ── N10 승률 → 하루 점수 ──────────────────────────────────────────────────

def test_winrate_to_elo_uses_taken_at_gap():
    """수집 시각 간격 29시간 · 데이터 시각 간격 26시간 → N10 은 빼고(예측과 같이) B2 는 쓴다(2회차 [중])."""
    def body(db):
        rows = [person(i, i, w=0, l=0) for i in range(1, 6)]
        db.snap(T0, rows, ref=T0)
        db.snap(T0 + timedelta(hours=29), [person(i, i, w=10, l=10) for i in range(1, 6)],
                ref=T0 + timedelta(hours=26))
        assert M.winrate_to_elo(db.conn).pairs == 0
        assert M.day_winrate(db.conn).ready
    using(body)


def _wr_world(db, days=4, people=400, seed=5):
    rng = random.Random(seed)
    elo = {i: 3500.0 + rng.uniform(-300, 300) for i in range(people)}
    w = {i: 0 for i in range(people)}
    lose = {i: 0 for i in range(people)}
    for d in range(days):
        order = sorted(elo, key=lambda i: -elo[i])
        db.snap(T0 + timedelta(hours=24 * d), [person(i, r + 1, elo=elo[i], w=w[i], l=lose[i])
                                                for r, i in enumerate(order)])
        for i in elo:
            g = rng.choice((0, 5, 20, 30))
            k = sum(1 for _ in range(g) if rng.random() < 0.3 + 0.4 * (i % 10) / 9)
            w[i] += k
            lose[i] += g - k
            elo[i] += (k - (g - k)) * 10          # 이기면 +10 · 지면 −10 → 손익분기 50%


def test_winrate_to_elo_bins_and_breakeven():
    def body(db):
        _wr_world(db)
        r = M.winrate_to_elo(db.conn)
        assert r.ready and r.pairs == 3
        assert r.few > 0                                   # 5판 걸음은 뺐다
        assert all(s[0] >= 0 for s in r.steps)
        assert r.breakeven is not None and 45 <= r.breakeven <= 55, r.breakeven
        assert len(r.bins) == len(config.N10_BINS) + 1
        low, high = r.bins[0], r.bins[-1]
        assert low.median < 0 < high.median
        p = M.winrate_peers(r, 70.0, 3500.0)
        assert p is not None and p.median > 0 and p.band is None   # 걸음이 300 미만 → 점수대 없이
    using(body)


def test_winrate_to_elo_collecting_and_negative():
    def body(db):
        db.snap(T0, [person(1, 1, w=50, l=50), person(2, 2, w=0, l=0)])
        db.snap(T0 + timedelta(hours=24), [person(1, 1, w=40, l=70), person(2, 2, w=10, l=10)])
        r = M.winrate_to_elo(db.conn)
        assert not r.ready and r.negative == 1 and len(r.steps) == 1
    using(body)


def test_winrate_to_elo_tier_by_front_rank():
    def body(db):
        db.snap(T0, [person(1, 300, w=0, l=0), person(2, 10, w=0, l=0)])
        db.snap(T0 + timedelta(hours=24), [person(1, 5, w=20, l=0, elo=3500.0), person(2, 20, w=10, l=10)])
        r = M.winrate_to_elo(db.conn, top=200)
        assert len(r.steps) == 1 and r.steps[0][0] == 50.0     # 뒤에서만 상위 200 인 1 은 안 셈
    using(body)


def test_winrate_to_elo_step_values_and_edges_107():
    """107 — 짝 맞추기를 SQL 조인으로 옮긴 뒤: 걸음 값(승률 · 시작 점수 · 점수 차)이 정확하고, 순위가 top 과 같은 사람은
    들고, 앞이나 뒤 회차 점수가 빈 사람은 뺀다(변이 셋 — `<=`→`<` · 뒤 점수 거르기 빼기 · 차 +1 — 이 전엔 다 초록이었다)."""
    def body(db):
        db.snap(T0, [person(1, 200, elo=3400.0), person(2, 7, elo=3300.0), person(3, 8, elo=None),
                     person(4, 9, elo=3200.0)])
        db.snap(T0 + timedelta(hours=24), [person(1, 150, elo=3460.0, w=15, d=1, l=5),
                                           person(2, 7, elo=None, w=10, l=10),
                                           person(3, 8, elo=3000.0, w=10, l=10),
                                           person(4, 9, elo=3150.0, w=4, d=2, l=6)])
        r = M.winrate_to_elo(db.conn, top=200)
        # 1 은 앞 순위 200 = top 이라 든다 · 2·3 은 점수가 빈 회차가 있어 빠진다(음수·적은 판으로도 안 센다)
        assert r.steps == [(40.0, 3200.0, -50.0), (75.0, 3400.0, 60.0)], r.steps
        assert (r.pairs, r.negative, r.few) == (1, 0, 0), (r.pairs, r.negative, r.few)
    using(body)


# ── 135 하루 승률 기대 대비 ─────────────────────────────────────────────

class _Patch:
    """config 값을 잠깐 바꾼다 — 손으로 셀 수 있게 칸 하한·인원 하한을 낮춘다."""

    def __init__(self, **kw):
        self.kw, self.old = kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(config, k)
            setattr(config, k, v)
        M.clear_cache()

    def __exit__(self, *_):
        for k, v in self.old.items():
            setattr(config, k, v)
        M.clear_cache()


def _gap_world(db, snaps=4):
    """사람 아홉 · 짝 셋(S1→S2 · S2→S3 · S3→S4). 칸 폭 200 · 칸 하한 2 · 인원 하한 2 로 손으로 센다.
    짝 1: 칸 15(3,000점대) p1·p2·p3 → 판당 30/40 = 0.75 · 칸 20 p4·p5 → 20/20 = 1.0 ·
          칸 21 p6 혼자(p9 는 같은 칸이지만 판 0 이라 안 센다) → 가장 가까운 칸 20 값 1.0.
    짝 2: 칸 15 p7·p8 → 0/20 = 0 · p7 은 팀컬러를 A → B 로 바꿈(이 짝에서만 팀컬러 표에서 빠짐).
    짝 3: 칸 15 p7·p8 → 50/20 = 2.5."""
    # sn: (순위, 팀컬러 [S1..S4], 포메이션, 점수 [S1..S4], 승 [S1..S4], 패 [S1..S4])
    P = {1: (7, "AAAA", "4-1-2-3", (3000, 3040, 3040, 3040), (0, 7, 7, 7), (0, 3, 3, 3)),
         2: (6, "AAAA", "4-2-3-1", (3100, 3110, 3110, 3110), (0, 5, 5, 5), (0, 5, 5, 5)),
         3: (5, "BBBB", "4-2-3-1", (3150, 3130, 3130, 3130), (0, 8, 8, 8), (0, 12, 12, 12)),
         4: (4, "AAAA", "4-2-3-1", (4000, 3990, 3990, 3990), (0, 4, 4, 4), (0, 6, 6, 6)),
         5: (3, "BBBB", "4-2-3-1", (4100, 4130, 4130, 4130), (0, 7, 7, 7), (0, 3, 3, 3)),
         6: (1, "BBBB", "4-2-3-1", (4250, 4300, 4300, 4300), (0, 8, 8, 8), (0, 2, 2, 2)),
         7: (9, "AABB", "4-2-3-1", (3000, 3000, 3010, 3030), (0, 0, 6, 12), (0, 0, 4, 8)),
         8: (8, "AAAA", "4-2-3-1", (3050, 3050, 3040, 3070), (0, 0, 4, 11), (0, 0, 6, 9)),
         9: (2, "AAAA", "4-2-3-1", (4300, 4300, 4300, 4300), (0, 0, 0, 0), (0, 0, 0, 0)),
         # 승이 줄었다(넥슨 보정) — 어디에도 안 들어간다. 넣으면 칸 20 기대와 B 가 바뀐다
         10: (10, "BBBB", "4-2-3-1", (4050, 4550, 4550, 4550), (10, 5, 5, 5), (0, 10, 10, 10))}
    for i in range(snaps):
        db.snap(T0 + timedelta(hours=24 * i), [
            person(sn, rk, color=cs[i], form=f, elo=float(es[i]), w=ws[i], l=ls[i])
            for sn, (rk, cs, f, es, ws, ls) in P.items()])


def _cluster_se(per):
    """사람 단위로 묶은 비율 추정의 표준오차(100판당) — 테스트가 따로 센다."""
    rs, gs = sum(r for r, _ in per), sum(g for _, g in per)
    v = rs / gs
    n = len(per)
    return math.sqrt(n / (n - 1) * sum((r - v * g) ** 2 for r, g in per) / (gs * gs)) * 100


def test_expected_gap_by_hand_135():
    def body(db):
        _gap_world(db)
        with _Patch(DX_MIN_CELL=2, META_MIN_USERS=2):
            r = M.expected_gap(db.conn)
            assert r.ready and r.pairs == 3 and r.users == 8, (r.pairs, r.users)   # p9 는 판이 없어 안 센다
            tc = r.tables["team_color"]
            # A: p1 +32.5 · p2 +2.5 · p4 −20 (짝 1) · p8 −10(짝 2) +5(짝 3). p7 의 짝 2 는 팀컬러를 바꿔 빠진다
            a = tc["A"]
            assert a.users == 4 and a.games == 50, a
            assert abs(a.value - 10 / 50 * 100) < 1e-9, a.value
            per_a = [(32.5, 10), (2.5, 10), (-20, 10), (-5, 20)]
            assert abs(a.se - _cluster_se(per_a)) < 1e-9, (a.se, _cluster_se(per_a))
            # 날마다 따로 센 표준오차와는 다르다(묶음이 실제로 돈다)
            assert abs(a.se - _cluster_se([(32.5, 10), (2.5, 10), (-20, 10), (-10, 10), (5, 10)])) > 1e-3
            assert not a.sig
            # B: p3 −35 · p5 +20 · p6 +40(칸 21 은 혼자라 칸 20 값) · p7 −5(짝 3)
            b = tc["B"]
            assert b.users == 4 and b.games == 50 and abs(b.value - 20 / 50 * 100) < 1e-9, b
            fm = r.tables["formation"]
            assert fm["4-1-2-3"].value is None and fm["4-1-2-3"].users == 1   # 인원 하한 밑이면 비움
            assert fm["4-2-3-1"].users == 7 and fm["4-2-3-1"].value is not None
            # 순위 구간은 사람만 거른다 — 기대는 그대로 1만 명 전체(E5). 구간 안에서 기대를 내면 B 가 0 이 된다
            t = M.expected_gap(db.conn, top=3)
            assert set(t.tables["team_color"]) == {"B"} and t.users == 2
            assert abs(t.tables["team_color"]["B"].value - 60 / 20 * 100) < 1e-9, t.tables["team_color"]["B"]
    using(body)


def test_expected_gap_formation_keys_match_day_table_135():
    def body(db):
        _gap_world(db)
        with _Patch(DX_MIN_CELL=2, META_MIN_USERS=2):
            for how in ("raw", "back", "front", "minor"):
                eg = M.expected_gap(db.conn, 10000, how)
                day = M.day_winrate(db.conn, 10000, how)
                assert set(eg.tables["formation"]) == {x.key for x in day.tables["formation"]}, how
            assert set(M.expected_gap(db.conn, 10000, "back").tables["formation"]) == {"4백"}
            assert set(M.expected_gap(db.conn, 10000, "minor").tables["formation"]) == {M.MINOR_LABEL}
    using(body)


def test_expected_gap_collecting_135():
    def body(db):
        _gap_world(db, snaps=3)                                         # 짝 2 < PREDICT_MIN_PAIRS
        r = M.expected_gap(db.conn)
        assert not r.ready and r.pairs == 2 and r.tables == {}
    using(body)


def test_expected_gap_cell_rules_135():
    """칸 하한 · 가까운 칸 · 판 0 · 앞 점수 — 기대 값을 직접 본다."""
    sums = {15: [30.0, 40, 3], 20: [20.0, 20, 2], 21: [50.0, 10, 1]}
    with _Patch(DX_MIN_CELL=2):
        e = M._cell_expect(sums)
        assert e == {15: 0.75, 20: 1.0, 21: 1.0}, e                     # 21 은 가장 가까운 20
        e = M._cell_expect({15: [30.0, 40, 3], 17: [10.0, 10, 3], 16: [5.0, 5, 1]})
        assert e[16] == 0.75, e                                         # 같은 거리면 아래 칸
    with _Patch(DX_MIN_CELL=5):
        e = M._cell_expect(sums)                                        # 넘는 칸이 없으면 짝 전체 값
        assert all(abs(v - 100 / 70) < 1e-12 for v in e.values()), e

    def body(db):
        _gap_world(db)
        with _Patch(DX_MIN_CELL=2, META_MIN_USERS=2):
            gp = M._gap_people(db.conn)
            res = {(sn, round(r, 6)) for sn, _rk, _ca, _cb, _fa, _fb, _g, r in gp.recs}
            # p6 은 칸 20 값으로 +40 · p4 는 앞 점수 4,000(칸 20)이라 −20(뒤 점수 3,990 이면 칸 19)
            assert (6, 40.0) in res and (4, -20.0) in res, res
            assert all(sn != 9 for sn, *_ in gp.recs)                    # 판 0 은 빠진다
    using(body)


def test_my_day_rate():
    from models import MatchSummary

    def m(h, res):
        return MatchSummary("x", T0 + timedelta(hours=h), 52, "me", "o", res, 0, 0, 50, 0, 0, 0, 0, 0.0)
    ms = [m(30, "승")] * 7 + [m(29, "패")] * 3 + [m(28, "무")] * 5 + [m(1, "승")] * 50
    rate, n = M.my_day_rate(ms)
    assert n == 10 and rate == 70.0
    assert M.my_day_rate([m(30, "승")] * 9) is None


# ── N8·N9 ────────────────────────────────────────────────────────────────

def test_judge_order():
    j = M.judge
    a = M.Row(1, 100, "n", 1, 3000.0, 10, 0, 10, "A", "4-2-3-1", 2)
    assert j(a, a, 40)[0] == M.V_GAP
    assert j(a, None, 24)[0] == M.V_OUT and j(None, a, 24)[0] == M.V_OUT
    assert j(a, a._replace(win=12, color="B"), 24)[0] == M.V_GAME_SQUAD
    assert j(a, a._replace(win=12, value=999), 24)[0] == M.V_GAME          # 구단가치는 안 본다
    assert j(a, a._replace(formation="4-1-2-3"), 24)[0] == M.V_SQUAD
    assert j(a, a._replace(rank=300, elo=2970.0), 24)[0] == M.V_ELO       # 0판에 둘 다 바뀜 → 점수만 바뀜
    assert j(a, a._replace(rank=300), 24)[0] == M.V_PUSHED
    assert j(a, a._replace(grade=1), 24)[0] == M.V_SAME                    # 등급은 안 본다
    assert j(a, a._replace(win=5), 24)[0] == M.V_ODD


def test_rank_moves_middle_missing_and_history():
    def body(db):
        others = [person(9, 1)]
        db.snap(T0, others + [person(7, 50, nick="old", form="4-2-3-1")])
        db.snap(T0 + timedelta(hours=24), others)                         # 가운데에서 빠짐
        db.snap(T0 + timedelta(hours=48), others + [person(7, 60, nick="new", form="4-1-2-3", w=5)])
        r = M.rank_moves(db.conn, 7)
        assert r.found
        assert [m.verdict for m in r.moves] == [M.V_OUT, M.V_OUT], [m.verdict for m in r.moves]
        assert [h.row is None for h in r.history] == [False, True, False]
        assert r.history[2].changed == {"nickname", "formation"}
        assert not M.rank_moves(db.conn, 12345).found
        assert M.rank_moves(db.conn, None).moves == []
    using(body)


def test_find_sn():
    def body(db):
        db.snap(T0, [person(5, 1, nick="old5")])
        db.snap(T0 + timedelta(hours=24), [person(5, 1, nick="new5")])
        assert M.find_sn(db.conn, 77, "아무개") == 77
        assert M.find_sn(db.conn, None, "new5") == 5
        assert M.find_sn(db.conn, None, "old5") is None              # 마지막 스냅숏에서만
        assert M.find_sn(db.conn, None, None) is None
    using(body)


def test_tactic_target_tells_outside_from_no_raw_110():
    def body(db):
        assert M.tactic_target(db.conn, 5, "new5") == ("noraw", None, None), "원본이 없다"
        db.snap(T0, [person(5, 1, nick="old5"), person(6, 2, nick="old6")])
        db.snap(T0 + timedelta(hours=24), [person(5, 3, nick="new5")])
        assert M.tactic_target(db.conn, 5, "아무개") == ("ok", 5, 3), "번호가 먼저 · 순위는 마지막 스냅숏"
        assert M.tactic_target(db.conn, None, "new5") == ("ok", 5, 3)
        for sn, nick in ((6, "new5"), (None, "old5"), (None, "old6"), (None, None), (0, ""), (99, None)):
            assert M.tactic_target(db.conn, sn, nick) == ("outside", None, None), (sn, nick)
    using(body)


def test_ranked_nicknames():
    def body(db):
        db.snap(T0, [person(1, 1, nick="a")], seq=1)
        db.snap(T0 + timedelta(hours=24), [person(2, 1, nick="b")], seq=2)
        db.snap(T0 + timedelta(hours=48), [person(3, 1, nick="c")], seq=2)
        assert M.ranked_nicknames(db.conn) == {"b", "c"}             # 지난 시즌 것은 안 본다
    using(body)


# ── N13 주간 요약 ─────────────────────────────────────────────────────────

def test_weekly():
    def body(db):
        cuts0 = {200: 4400.0, 1000: 4000.0, 10000: 3000.0}
        cuts1 = {200: 4450.0, 1000: 4020.0, 10000: 3010.0}
        db.snap(T0, [person(1, 10, elo=4000.0, w=10), person(2, 20, elo=3900.0), person(3, 30, elo=3800.0)], cuts=cuts0)
        for d in range(1, 7):
            db.snap(T0 + timedelta(days=d), [person(1, 10, elo=4000.0, w=10), person(2, 20, elo=3900.0)], cuts=cuts0)
        last = [person(1, 5, elo=4100.0, w=10, color="A", value=100),     # 0판 · 200위 안 → 주차
                person(2, 15, elo=3950.0, w=7, l=0, color="A", value=50),  # 하루 7승
                person(4, 25, elo=3990.0, color="A", value=70),            # 7일 전 없음 → 급상승에 없음
                person(5, 26, color="A", value=60), person(6, 27, color="A", value=80)]
        db.snap(T0 + timedelta(days=7), last, cuts=cuts1)
        w = M.weekly(db.conn, my_sn=2, end_days=3)
        assert round(w.cut_days) == 7 and w.cuts[0] == (200, 4400.0, 4450.0)
        assert [r[0] for r in w.risers] == ["n1", "n2"], w.risers
        assert w.risers[0][1:] == (10, 5, 100.0)
        assert w.day_wins[0][0] == "n2" and w.day_wins[0][2] == 7
        assert w.park_state == "shown" and [p[0] for p in w.parked] == ["n1"]
        assert w.extremes[0][0] == "A" and w.extremes[0][2][0] == "n1" and w.extremes[0][3][0] == "n2"
        assert w.my_value == (5, 5)
        assert M.weekly(db.conn, None, 30).park_state == "far"
        assert M.weekly(db.conn, None, None).park_state == "unknown"
    using(body)


def test_weekly_short_history():
    def body(db):
        db.snap(T0, [person(1, 1)])
        db.snap(T0 + timedelta(days=1), [person(1, 1, w=3)])
        w = M.weekly(db.conn, None, None)
        assert w.risers == [] and w.rise_at is None and w.day_wins      # 급상승만 모으는 중
    using(body)


def test_season_end_estimate_shared():
    seasons = [Season(90, "시즌 9", date(2026, 7, 9), date(2026, 9, 10)),
               Season(89, "시즌 8", date(2026, 5, 7), date(2026, 7, 9))]
    e = predict.season_end_estimate(seasons, None, date(2026, 10, 20))
    assert e.start == date(2026, 9, 10) and e.guess.source == "estimate" and e.days_left() == 23, e
    e = predict.season_end_estimate(seasons, (date(2026, 10, 25), date(2026, 9, 10)), date(2026, 10, 20))
    assert e.guess.source == "notice" and e.days_left() == 5
    assert predict.season_end_estimate([], None, date(2026, 10, 20)).days_left() is None


# ── 캐시 · 예산 ──────────────────────────────────────────────────────────

def test_cache_follows_new_snapshot():
    def body(db):
        db.snap(T0, [person(1, 1, w=0, l=0)])
        db.snap(T0 + timedelta(hours=24), [person(1, 1, w=2, l=0)])
        a = M.day_winrate(db.conn)
        assert M.day_winrate(db.conn) is a                               # 같은 원본 → 캐시
        db.snap(T0 + timedelta(hours=48), [person(1, 1, w=2, l=2)])
        b = M.day_winrate(db.conn)
        assert b is not a and b.win == 0 and b.lose == 2
    using(body)


def make_big(db, people=10000, days=14, seed=11):
    rng = random.Random(seed)
    colors = [f"C{i}" for i in range(60)] + [""]
    forms = ["4-2-3-1", "4-1-2-3", "4-4-2", "5-2-1-2", "-"]
    st = {i: [3000.0 + rng.random() * 1600, 0, 0, 0, rng.choice(colors), rng.choice(forms),
              int(rng.uniform(3e9, 3e11)), rng.choice((0, 1, 2, 3))] for i in range(people)}
    for d in range(days):
        order = sorted(st, key=lambda i: -st[i][0])
        h = 24 + (5 if d % 5 == 4 else 0)                                 # 간격 섞음
        db.snap(T0 + timedelta(hours=h * d), [
            person(i, r + 1, elo=st[i][0], w=st[i][1], d=st[i][2], l=st[i][3], color=st[i][4], form=st[i][5],
                   value=st[i][6], grade=st[i][7], nick=f"p{i}") for r, i in enumerate(order)],
            cuts={200: 4400.0, 1000: 4100.0, 10000: 3000.0})
        for i, s in st.items():
            g = rng.choice((0, 10, 30, 60))
            k = rng.randint(0, g)
            s[1] += k
            s[3] += g - k
            s[0] += (2 * k - g) * 4.0
            s[6] = int(s[6] * rng.uniform(0.98, 1.02))


def test_budget_first_call_cpu():
    """지어낸 1만 행 × 14스냅숏 — 첫 계산(캐시 없음)이 함수마다 CPU 0.3초 안(⑦ · 넘으면 RankMetaLoader 로)."""
    def body(db):
        make_big(db)
        at = "2026-09-29T09:00:00"                    # 67 R5 — 첫 챔스 판수 1만 줄(이 PC 실측 1,339줄의 여러 배)
        rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": "2026-09-28", "at": at}))
        rng = random.Random(3)
        with db.conn:
            db.conn.executemany("INSERT INTO champ_first VALUES (?, ?, ?, ?, 0)",
                                [(at, rng.randint(100, 4000), int(rng.uniform(3e9, 3e11)), at) for _ in range(10000)])
        conn = db.ro()
        try:
            out = {}
            last = M.last_raw_id(conn)
            for name, fn in (("day_winrate", lambda: M.day_winrate(conn, 10000)),
                             ("value_score", lambda: M.value_score(conn, 10000)),
                             ("team_color_board", lambda: M.team_color_board(conn, 10000)),   # 67 R1 — 위 둘을 처음부터
                             ("tc_detail", lambda: M.tc_detail(conn, "C1")),   # 67 R2 — 지금·지난주 묶음 + 구간 + 대표 셋(창을 열 때 화면 스레드)
                             ("value_bins", lambda: M.value_bins(conn)),
                             ("tier_means", lambda: M.tier_means(conn, 10000)),
                             ("winrate_to_elo", lambda: M.winrate_to_elo(conn, 10000)),
                             ("expected_gap", lambda: M.expected_gap(conn, 10000)),   # 135 — 짝 전부의 사람별 잔차를 처음부터
                             ("weekly", lambda: M.weekly(conn, 5, 3)),
                             ("rank_moves", lambda: M.rank_moves(conn, 5)),
                             ("ranked_nicknames", lambda: M.ranked_nicknames(conn)),
                             ("champ_games", lambda: M.champ_games(conn)),     # 67 R5 — 캐시 없음(메뉴를 열 때마다)
                             ("rank_cut", lambda: [M.rank_cut(conn, r, last) for r in (20, 200, 1000)])):   # R4·R8
                # 세 번 재서 가장 빠른 값 — 한 번만 재면 CI 기계가 잠깐 바쁜 순간을 함수 비용으로 읽는다
                # (2026-11-08 하루에 두 번: winrate_to_elo 평소 0.17~0.22초가 0.31·0.41초로 · 함수 코드는 안 바뀜).
                # 함수가 정말 느려지면 세 번 다 느려 그대로 잡힌다(되돌리는 변이로 확인).
                runs = []
                for _ in range(BUDGET_TRIES):
                    M.clear_cache()
                    t = time.process_time()
                    fn()
                    runs.append(time.process_time() - t)
                out[name] = min(runs)
            print("      CPU 초:", " · ".join(f"{k} {v:.3f}" for k, v in out.items()))
            # 기계가 이 PC 보다 느리면 그만큼 예산을 늘린다 — 11-08 CI 가 세 번 다 0.34초(평소 0.17~0.22)로 기계째 느렸다
            scale = max(1.0, min(_calib() for _ in range(3)) / CALIB_REF_S)
            print(f"      기계 속도 배율 {scale:.2f}")
            slow = {k: v for k, v in out.items() if v > BUDGET_S.get(k, 0.3) * scale}
            assert not slow, slow
        finally:
            conn.close()
    using(body)


# 함수마다 예외 예산 — 지금은 없다(전부 0.3초 안 · 2026-10-07 이 PC 최대 0.16초라 작업 스레드를 안 둔다)
BUDGET_S: dict = {}
BUDGET_TRIES = 3   # 함수마다 이만큼 재서 가장 빠른 값으로 판정
CALIB_REF_S = 0.156   # 아래 _calib() 의 이 PC 값(2026-11-08 · 7번 중 최솟값) — 예산 0.3초가 맞춰진 기계


def _calib() -> float:
    """정해진 순수 파이썬 계산의 CPU 초 — 기계 속도를 잰다."""
    t = time.process_time()
    acc = 0
    for i in range(3_000_000):
        acc += i * i % 7
    return time.process_time() - t


def test_rankmeta_behind_core_api():
    import core_api
    for name in ("day_winrate", "value_score", "team_color_board", "tc_detail", "tc_top_owners", "value_bins", "tier_means", "formation_group", "group_meta", "is_champ",
                 "winrate_to_elo", "weekly", "rank_moves", "find_sn", "ranked_nicknames", "season_end_estimate",
                 "champ_games", "rank_cut", "last_raw_id", "expected_gap"):
        assert hasattr(core_api, name) and name in core_api.__all__, name


# ── N23 상대 순위 구간(2.9.1) — 구간 이름 · 손으로 센 표 ────────────────────────────────────────────────

def _opp_detail(mid, result, my_div=1000, opp_div=1000):
    return {"matchId": mid, "matchType": 52, "matchDate": "2026-10-10T08:00:00",
            "matchInfo": [{"ouid": "me", "nickname": "나", "division": my_div, "matchDetail": {"matchResult": result}},
                          {"ouid": "x", "nickname": "상대", "division": opp_div, "matchDetail": {"matchResult": "패"}}]}


def test_opp_labels_follow_config_edges():
    assert [M.opp_rank_label(b) for b in config.OPP_RANK_BANDS] == ["1~200위", "201~1,000위", "1,001~3,000위", "3,001~10,000위"]
    labels = [M.opp_gap_label(i) for i in range(len(config.OPP_GAP_EDGES) + 1)]
    assert labels[0].startswith("-300 미만") and labels[-1].startswith("+300 이상") and labels[3] == "-50 ~ +50", labels
    assert len(set(labels)) == len(labels) == 7


def test_opp_rank_table_counts_by_hand():
    # a~e: 순위 구간 200 에 승 2·패 1 · 1000 에 무 1 · 모름 1(승). 격차 칸: a·b 는 칸 6, c 칸 2, d 칸 0, 나머지 모름
    rows = {"a": (200, 6), "b": (200, 6), "c": (200, 2), "d": (1000, 0), "e": (None, None)}
    ds = [_opp_detail("a", "승"), _opp_detail("b", "승"), _opp_detail("c", "패"), _opp_detail("d", "무"), _opp_detail("e", "승"),
          _opp_detail("f", "승")]                     # f 는 줄이 없다 — 분모에도 안 들어간다(아직 안 채움)
    t = M.opp_rank_table(ds, "me", rows)
    assert (t.games, t.known, t.unknown, t.gap_known) == (5, 4, 1, 4), t
    assert [(b.win, b.draw, b.lose) for b in t.by_rank] == [(2, 0, 1), (0, 1, 0), (0, 0, 0), (0, 0, 0)], t.by_rank
    assert [(b.win, b.draw, b.lose) for b in t.by_gap] == [(0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 0, 0), (0, 0, 0), (0, 0, 0),
                                                           (2, 0, 0)], t.by_gap
    assert t.mixed is False and all(b.mixed is False for b in t.by_rank + t.by_gap), "챔스 아래끼리면 무승부 분모 한 집단"


def _a6(fn):
    """A6 섞임 규칙 자체를 잰다 — 앱은 2026-10-19 부터 승÷전체(config.WIN_RATE_DRAWS_IN)라 스위치를 끈 채로."""
    def run():
        keep = config.WIN_RATE_DRAWS_IN
        config.WIN_RATE_DRAWS_IN = False
        try:
            fn()
        finally:
            config.WIN_RATE_DRAWS_IN = keep
    run.__name__ = fn.__name__
    return run


@_a6
def test_opp_rank_table_mixed_is_one_value_for_the_whole_table():
    # 한 판이라도 양쪽 챔스 이상(무승부 불가)이면 섞인 묶음 — 두 표가 같은 식을 쓴다
    rows = {"a": (200, 6), "b": (1000, 3)}
    ds = [_opp_detail("a", "승", my_div=900, opp_div=900), _opp_detail("b", "승")]
    t = M.opp_rank_table(ds, "me", rows)
    assert t.mixed is True and all(b.mixed is True for b in t.by_rank + t.by_gap), t


def test_opp_scores_nearest_snapshot_same_season_not_saved():
    """57 K3 — 가장 가까운 스냅숏(±24시간)의 점수·순위 · 시즌 경계 앞 경기는 새 시즌 스냅숏과 짝짓지 않는다 · 없는 상대·시각 없음은 빠진다."""
    db = DB()
    try:
        assert M.opp_scores(db.conn, [("m", T0, "가")]) == {}, "사람별 처리 전(person_season 없음)인데 짝을 지었다"
        db.snap(datetime(2026, 9, 30, 23, 0), [person(1, 99, nick="가", elo=9999.0)], seq=1)   # 지난 시즌 마지막 스냅숏
        s1 = db.snap(T0, [person(1, 1, nick="가", elo=4100.0), person(2, 5, nick="나", elo=3900.0)])
        db.snap(T0 + timedelta(days=2), [person(1, 3, nick="가", elo=4000.0)])
        rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": "2026-10-01", "at": "2026-10-01T09:00:00",
                                                         "via": "init"}))
        before = db.conn.total_changes
        got = M.opp_scores(db.conn, [
            ("m1", T0 + timedelta(hours=1), "가"),                       # 첫 스냅숏 쪽이 가깝다
            ("m2", T0 + timedelta(days=2, hours=-3), "가"),              # 둘째 쪽이 가깝다 — 순위가 바뀐 값
            ("m3", T0 + timedelta(days=4, hours=1), "가"),               # 가장 가까운 것도 24시간 밖
            ("m4", T0, "모르는 상대"),
            ("m5", None, "가"),
            ("m6", datetime(2026, 9, 30, 20, 0), "나"),                  # 시즌 경계(10-01) 앞 — 13시간 거리여도 안 짝짓는다
            ("m7", T0 - timedelta(hours=2), "나"),
            ("m8", datetime(2026, 10, 1, 0, 30), "가"),                  # 지난 시즌 스냅숏이 더 가깝지만 이번 시즌 것과
        ])
        assert db.conn.total_changes == before, "보여 주기만 해야 하는데 rank.db 에 썼다"
        assert set(got) == {"m1", "m2", "m7", "m8"}, got
        assert got["m8"].rank == 1, ("시즌 경계 앞 스냅숏과 짝지었다", got["m8"])
        assert (got["m1"].elo, got["m1"].rank) == (4100.0, 1) and (got["m2"].elo, got["m2"].rank) == (4000.0, 3), got
        assert (got["m7"].rank, got["m1"].at[:10]) == (5, "2026-10-01"), got
        assert s1 == 2
    finally:
        db.close()


def test_bin_of_value_uses_the_same_edges_as_value_bins():
    def body(db):
        rows = [person(i + 1, i + 1, value=(i + 1) * 100_000_000) for i in range(800)]
        db.snap(T0, rows)
        b = M.value_bins(db.conn)
        assert len(b.bins) == 8
        for r in rows:   # 칸 인원 세기(_value_bins)와 칸 번호(bin_of_value)가 같은 경계
            i = M.bin_of_value(b.bins, r["value"])
            lo, hi = b.bins[i].lo, b.bins[i].hi
            assert (lo is None or lo <= r["value"]) and (hi is None or r["value"] < hi), (r["value"], lo, hi)
        assert sum(1 for r in rows if M.bin_of_value(b.bins, r["value"]) == 0) == b.bins[0].users
        assert M.bin_of_value(b.bins, None) is None and M.bin_of_value([], 5) is None
    using(body)


def test_opp_rank_rows_reads_only_my_account():
    db = DB()
    try:
        with db.conn:
            db.conn.executemany("INSERT INTO match_opp_rank VALUES (?, ?, ?, ?, ?)",
                                [("a", "me", 200, 6, "2026-10-10"), ("b", "me", None, None, "2026-10-10"),
                                 ("c", "other", 200, 1, "2026-10-10")])
        assert M.opp_rank_rows(db.conn, "me") == {"a": (200, 6), "b": (None, None)}
    finally:
        db.conn.close()


# ── 55 구단 머리 줄 · 낙폭 구간 ─────────────────────────────────────────────────

def _club_db(db, *, start="2026-09-28", season_at=None, fc_started=None):
    """시즌 시작 start · 사람별 처리 시작 season_at(기본 = 시즌 시작 하루 뒤) · FC 첫 쓰기 fc_started."""
    season_at = season_at or "2026-09-29T09:00:00"
    db.snap(T0, [person(1, 1, value=900), person(2, 2, value=500), person(7, 3, value=700), person(3, 4)],
            cuts={200: 4400.0, 1000: 4100.0})
    rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": start, "at": season_at, "via": "init"}))
    if fc_started:
        rc._set_state(db.conn, **{rc.FC_STARTED + season_at: fc_started})
    with db.conn:
        db.conn.executemany("INSERT INTO fc_season VALUES (?, ?, ?, ?, 0, 1, ?, 0)",
                            [(season_at, sn, lo, hi, season_at) for sn, lo, hi in ((1, 300, 400), (2, 100, 900), (7, 50, 60))])
        db.conn.executemany("INSERT INTO elo_season VALUES (?, ?, ?, ?, ?, 0, ?)",
                            [(season_at, sn, pk, "2026-10-01T09:00:00", dd, season_at)
                             for sn, pk, dd in ((1, 4500.0, 300.0), (2, 4450.0, 100.0), (7, 4520.0, 900.0))])
        db.conn.executemany("INSERT INTO champ_first VALUES (?, ?, 0, ?, 0)",
                            [(season_at, g, season_at) for g in (100, 300, 500)])


def test_club_head_others_only_and_my_row_excluded():
    def body(db):
        _club_db(db, fc_started="2026-09-29T09:00:00")
        h = M.club_head(db.conn, 7)
        assert h.cut == 4400.0, h.cut
        assert h.values == [500, 900, 1_000_000_000] and h.my_value == 700, (h.values, h.my_value)  # 내 줄(7) 뺌
        assert h.fc_lo == [100, 300] and h.fc_hi == [400, 900] and h.me_in_fc, (h.fc_lo, h.fc_hi)
        assert (h.peak, h.peak_at) == (4520.0, "2026-10-01T09:00:00") and h.peaks_dd == [(4450.0, 100.0), (4500.0, 300.0)]
        assert (h.champ_n, h.champ_median) == (3, 300) and not h.champ_hidden and not h.fc_hidden, h
        h2 = M.club_head(db.conn, None)               # 번호를 모르면 아무도 안 빼고 내 최고점도 없다
        assert len(h2.values) == 4 and h2.peak is None and not h2.me_in_fc and len(h2.fc_lo) == 3
        assert h.me_known and not h2.me_known, "번호를 모르는 것과 1만 위 밖을 못 가른다"
    using(body)


def test_club_head_hides_late_seasons():
    """U7·U9 — 시즌 시작 N12_START_DAYS 넘어 시작한 기록은 남들 비교를 숨긴다. FC 는 fc_started 로 따로(3회차 [상]1)."""
    def body(db):       # 업그레이드 경로: 2.11.1 이 시즌 시작부터 사람별 처리 · 2.12.1 의 FC 는 원본 14일부터
        _club_db(db, fc_started="2026-10-10T09:00:00")
        h = M.club_head(db.conn, 7)
        assert not h.champ_hidden and h.fc_hidden, ("업그레이드 경로에서 FC 등수가 보인다", h.champ_hidden, h.fc_hidden)
    using(body)

    def body(db):       # 사람별 처리부터 늦게 시작
        _club_db(db, season_at="2026-10-05T16:28:11", fc_started="2026-10-05T16:28:11")
        h = M.club_head(db.conn, 7)
        assert h.champ_hidden and h.fc_hidden
    using(body)

    def body(db):       # 시즌 시작을 모름(via fallback) — 엄밀한 쪽
        _club_db(db, start=None, fc_started="2026-09-29T09:00:00")
        h = M.club_head(db.conn, 7)
        assert h.champ_hidden and h.fc_hidden
    using(body)

    def body(db):       # 경계 — 정확히 N12_START_DAYS 뒤는 보인다
        late = (datetime(2026, 9, 28) + timedelta(days=config.N12_START_DAYS)).isoformat(timespec="seconds")
        _club_db(db, season_at=late, fc_started=late)
        h = M.club_head(db.conn, 7)
        assert not h.champ_hidden and not h.fc_hidden, late
    using(body)


def test_club_head_without_person_processing_and_old_db():
    def body(db):
        db.snap(T0, [person(1, 1, value=900)], cuts={200: 4400.0})
        h = M.club_head(db.conn, None)
        assert h.cut == 4400.0 and h.values == [900] and h.fc_hidden and h.champ_hidden and h.fc_lo == []
        with db.conn:
            db.conn.execute("DROP TABLE fc_season")       # 옛 DB 흉내(사람별 처리 상태만 있고 55 표 없음)
        rc._set_state(db.conn, person_season='{"seq": 1, "start": "2026-09-28", "at": "2026-09-29T09:00:00"}')
        assert M.club_head(db.conn, None) is None
    using(body)


def test_dd_band_window_and_minimum():
    pairs = sorted([(4000.0 + i, float(i)) for i in range(config.R2_BAND_MIN)] + [(4500.0, 999.0)])
    got = M.dd_band(pairs, 4000.0 + config.R2_BAND)          # 창 ±R2_BAND 의 양끝 포함 · 4500 은 밖
    assert got == (statistics.median(range(config.R2_BAND_MIN)), config.R2_BAND_MIN), got
    assert M.dd_band(pairs[1:], 4000.0 + config.R2_BAND) is None, "R2_BAND_MIN 미만인데 냈다"
    top = 4000.0 + config.R2_BAND_MIN - 1
    assert M.dd_band(pairs, top - config.R2_BAND) is not None, "창 위 끝(최고점 + R2_BAND)을 뺐다"
    assert M.dd_band(pairs, 4500.0 + config.R2_BAND + 1) is None and M.dd_band(pairs, None) is None


def test_rank_of_and_fc_rank_range():
    assert M.rank_of([1, 2, 3], 3) == 1 and M.rank_of([1, 2, 3], 2) == 2 and M.rank_of([1, 2, 3], 0) == 4
    h = M.ClubHead(fc_lo=sorted([100, 300]), fc_hi=sorted([400, 900]))
    assert M.fc_rank_range(h, 350) == (1, 3, 3), M.fc_rank_range(h, 350)     # 300 은 확실히 아래 · 400·900 은 위일 수 있다
    assert M.fc_rank_range(h, 1000) == (1, 1, 3)


# ── 57 K7 상위 랭커 카드 · K11 보상판 ─────────────────────────────────────────────

def test_top3_games_per_day_fc_and_rate():
    def body(db):
        db.snap(T0, [person(1, 1, w=10, d=0, l=0), person(2, 2, w=5, d=1, l=4), person(9, 50)])
        db.snap(T0 + timedelta(days=2), [person(1, 2, w=30, d=2, l=8, nick="첫째"), person(2, 1, w=9, d=1, l=10),
                                         person(5, 3, w=6, d=0, l=4), person(9, 4, w=99)])
        rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": "2026-09-28", "at": "2026-09-28T09:00:00"}),
                      **{rc.FC_STARTED + "2026-09-28T09:00:00": "2026-09-28T09:00:00"})
        with db.conn:
            db.conn.execute("INSERT INTO fc_season VALUES ('2026-09-28T09:00:00', 1, 450, 600, 0, 1, '2026-09-28T09:00:00', 0)")
        cards = M.top3(db.conn, person=True)
        assert [c.rank for c in cards] == [1, 2, 3] and cards[1].nickname == "첫째", cards
        two, one, three = cards[1], cards[0], cards[2]
        assert two.games_per_day == (40 - 10) / 2, two.games_per_day       # 2일 사이 30판
        assert one.games_per_day == (20 - 10) / 2
        assert three.games_per_day is None, "한 번만 본 사람에게 하루 판수를 냈다"
        days = (T0 + timedelta(days=2) - datetime(2026, 9, 28)).total_seconds() / 86400
        assert abs(two.fc_lo - 450 / days) < 1e-9 and abs(two.fc_hi - 600 / days) < 1e-9, (two.fc_lo, days)
        assert one.fc_lo is None, "fc_season 에 없는 사람에게 FC 를 냈다"
        assert two.win_pct == 30 * 100 / 40, "승률은 승÷전체(앱 규칙)"
        M.clear_cache()
        assert all(c.fc_lo is None for c in M.top3(db.conn, person=False)), "관문 밖인데 사람별 표를 읽었다"
        rc._set_state(db.conn, **{rc.FC_STARTED + "2026-09-28T09:00:00": "2026-10-05T09:00:00"})
        M.clear_cache()
        assert M.top3(db.conn, person=True)[1].fc_lo is None, "늦게 시작한 시즌 FC 를 냈다"
    using(body)


def test_minor_formations_and_colors_use_the_whole_snapshot():
    """57 K8 — 비주류 = 마지막 스냅숏 1만 명 전체에서 MINOR_USERS 미만. 순위 구간(top)을 좁혀도 같은 기준."""
    def body(db):
        n = config.MINOR_USERS
        rows = [person(i, i, form="4-2-3-1", color="큰팀") for i in range(1, n + 1)]
        rows += [person(n + i, n + i, form="5-3-2", color="작은팀") for i in range(1, n)]     # 하나 모자람
        db.snap(T0, rows)
        assert M.minor_formations(db.conn) == frozenset({"5-3-2"}), M.minor_formations(db.conn)
        counts = M.usage_counts(db.conn)["team_color"]
        assert not M.is_minor_color(counts, "큰팀") and M.is_minor_color(counts, "작은팀")
        assert M.is_minor_color(counts, "아무도안씀"), "1만 명 중 0명인 팀컬러는 비주류다"
        assert M.formation_group("5-3-2", "minor", M.minor_formations(db.conn)) == M.MINOR_LABEL
        assert M.formation_group("4-2-3-1", "minor", M.minor_formations(db.conn)) == "4-2-3-1"
        assert M.formation_group("", "minor", frozenset({""})) == "" and M.blank_label("formation", "minor") == M.BLANK_FORMATION
        tm = M.tier_means(db.conn, n + 50, "minor")       # 위 n+50명만 봐도(그 안 5-3-2 는 50명) —  5-3-2 는 비주류로 묶인다(기준은 전체)
        keys = {r.key: r.users for r in tm.tables["formation"]}
        assert keys == {"4-2-3-1": n, M.MINOR_LABEL: 50}, keys
    using(body)


def _reward_db(db, people, *, fc_started="2026-09-28T09:00:00", fcg_started="2026-09-28T09:00:00"):
    """people: [(sn, rank, fc_lo, fc_hi, g_lo, g_hi)] — rank None 은 마지막 스냅숏에 없음."""
    at = "2026-09-28T09:00:00"
    db.snap(T0, [person(sn, rk) for sn, rk, *_ in people if rk is not None])
    st = {"person_season": json.dumps({"seq": 1, "start": "2026-09-28", "at": at})}
    if fc_started:
        st[rc.FC_STARTED + at] = fc_started
    if fcg_started:
        st[rc.FCG_STARTED + at] = fcg_started
    rc._set_state(db.conn, **st)
    with db.conn:
        db.conn.executemany("INSERT INTO fc_season VALUES (?, ?, ?, ?, 0, 1, ?, 0)",
                            [(at, sn, fl, fh, at) for sn, _r, fl, fh, _gl, _gh in people])
        db.conn.executemany("INSERT INTO fc_games VALUES (?, ?, ?, ?, 0, 1, ?, 0)",
                            [(at, sn, gl, gh, at) for sn, _r, _fl, _fh, gl, gh in people])


def test_reward_board_spans_bands_and_min_games():
    n = config.K11_MIN_PER_BAND
    people = [(i, i, 1500, 2000, 100, 200) for i in range(1, n + 1)]           # 1~200위 · 범위 [750, 2000] 가운데 1375
    people += [(500 + i, 500 + i, 3000, 3000, 200, 200) for i in range(n - 1)]   # 201~1,000위 · 한 명 모자람
    people += [(900, None, 1, 1, 99, 500)]                                     # g_lo < 100 — 대상 밖
    people += [(950, 5, 9000, 9000, 500, 500)]                                 # 시즌 중간에 처음 잡힘 — 아래에서 깃발

    def body(db):
        _reward_db(db, people)
        with db.conn:
            db.conn.execute("UPDATE fc_games SET first_seen_late = 1 WHERE profile_sn = 950")   # 한쪽 표만 깃발이어도 뺀다
        b = M.reward_board(db.conn)
        assert b.state == "ok" and b.seen == len(people) and b.late == 1, (b.state, b.seen, b.late)
        assert b.users == len(people) - 2, ("늦게 잡힌 사람(fc_hi 가 시즌 전체 승리)을 넣었다 — 100판당이 부푼다", b.users)
        top = b.by_rank[0]
        assert top.users == n and top.median == (1500 * 100 / 200 + 2000 * 100 / 100) / 2, top
        assert (top.lo, top.hi) == (750.0, 2000.0), (top.lo, top.hi)
        assert b.by_rank[1].users == n - 1 and b.by_rank[1].median is None, "인원 미달 칸에 중앙값을 냈다"
        assert b.by_rank[-1].users == 0, "대상 밖(g_lo<100)을 셌다"
        assert b.overall.users == 2 * n - 1 and b.overall.median is not None
        assert sum(x.users for x in b.by_value) == b.users, "구단가치 칸 합이 대상 수와 다르다"
    using(body)


def test_reward_board_hidden_by_later_of_two_starts():
    """3판 G3 — FC 는 일찍 · 판수는 늦게 시작했으면 숨긴다(판수가 늦은 사람의 100판당이 부푼다)."""
    people = [(i, i, 10, 20, 100, 100) for i in range(1, 20)]
    for fc, fcg, want in (("2026-09-28T09:00:00", "2026-10-10T09:00:00", "hidden"),
                          ("2026-10-10T09:00:00", "2026-09-28T09:00:00", "hidden"),
                          ("2026-09-28T09:00:00", None, "hidden"),
                          ("2026-09-28T09:00:00", "2026-09-29T09:00:00", "ok")):
        def body(db, fc=fc, fcg=fcg, want=want):
            _reward_db(db, people, fc_started=fc, fcg_started=fcg)
            assert M.reward_board(db.conn).state == want, (fc, fcg, want)
        using(body)

    def body(db):       # 사람별 처리 전 · 옛 rank.db(fc_games 없음)
        db.snap(T0, [person(1, 1)])
        assert M.reward_board(db.conn).state == "no_season"
        rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": "2026-09-28", "at": "2026-09-28T09:00:00"}),
                      **{rc.FC_STARTED + "2026-09-28T09:00:00": "2026-09-28T09:00:00",
                         rc.FCG_STARTED + "2026-09-28T09:00:00": "2026-09-28T09:00:00"})
        with db.conn:
            db.conn.execute("DROP TABLE fc_games")
        M.clear_cache()
        assert M.reward_board(db.conn).state == "no_table"
    using(body)


# ── 67 조각 ③ — 20위 컷 · 달성 판수 · 팀컬러별 100판당 · top3 칸 ─────────────────────────────────────

def test_rank_cut_same_rule_as_saved_cut():
    """저장 컷과 같은 규칙 — 그 순위가 빠졌으면 바로 아래 사람(위 사람을 쓰면 컷이 부푼다) · 목록이 안 가면 None ·
    원본이 지워졌으면 None. 같은 목록을 수집 쪽 집계(rankcollect)에 넣어 둘이 같은 값인지도 본다."""
    def body(db):
        ranks = [r for r in range(1, 23) if r != 20]                  # 20위 빠짐(쪽 경계 이동)
        sid = db.snap(T0, [person(r, r, elo=5000.0 - r) for r in ranks])
        assert M.rank_cut(db.conn, 20, sid) == 5000.0 - 21, "20위가 빠졌는데 21위 값이 아니다"
        assert M.rank_cut(db.conn, 19, sid) == 5000.0 - 19
        assert M.rank_cut(db.conn, 1, sid) == 4999.0
        assert M.rank_cut(db.conn, 23, sid) is None, "목록이 그 순위까지 안 가는데 값을 냈다"
        assert M.rank_cut(db.conn, 20, None) is None
        import ranker
        rows = [ranker.RankRow(rank=r, profile_sn=r, nickname=f"n{r}", elo=5000.0 - r) for r in ranks]
        keep = config.RANK_CUT_RANKS
        try:
            config.RANK_CUT_RANKS = (20,)
            _c, _v, cut_rows = rc.aggregate(rows)
        finally:
            config.RANK_CUT_RANKS = keep
        assert cut_rows == [(20, M.rank_cut(db.conn, 20, sid))], (cut_rows, "저장 컷 규칙과 갈렸다")
        assert M.last_raw_id(db.conn) == sid
        with db.conn:
            db.conn.execute("DELETE FROM snapshot_rows WHERE snapshot_id = ?", (sid,))
        assert M.rank_cut(db.conn, 20, sid) is None and M.last_raw_id(db.conn) is None
    using(body)


def test_weekly_carries_the_two_cut_snapshot_ids():
    """R4 20위 카드는 200위 카드와 같은 두 스냅숏을 읽는다(2회차 [상] 2) — weekly 가 그 id 를 넘긴다."""
    def body(db):
        first = db.snap(T0, [person(1, 1)], cuts={200: 4400.0})
        for d in range(1, 7):
            db.snap(T0 + timedelta(days=d), [person(1, 1)], cuts={200: 4400.0})
        last = db.snap(T0 + timedelta(days=7), [person(1, 1)], cuts={200: 4450.0})
        w = M.weekly(db.conn, None, None)
        assert (w.base_id, w.cmp_id) == (last, first), (w.base_id, w.cmp_id)
        assert M.last_raw_id(db.conn) == last, "R8 카드가 마지막이 아닌 원본을 읽는다"
        assert M.weekly(db.conn, None, None).cuts[0][1:] == (4400.0, 4450.0)
    using(body)


def test_champ_games_same_rows_as_club_head():
    """R5 = 대시보드 H5 와 같은 행 · 같은 중앙값 · 같은 숨김(1회차 [상] 1) · 캐시 없음 · 철회(fc_games 지움)에도 그대로(3회차 M1)."""
    def body(db):
        _club_db(db, fc_started="2026-09-29T09:00:00")
        h, cg = M.club_head(db.conn, 7), M.champ_games(db.conn)
        assert cg.state == "ok" and cg.n == h.champ_n == 3 and cg.p50 == h.champ_median == 300, (cg, h.champ_median)
        assert cg.hidden == h.champ_hidden is False
        w = config.R5_HIST_BIN
        assert cg.hist == [(100, 1), (200, 0), (300, 1), (400, 0), (500, 1)] if w == 100 else cg.hist
        assert sum(n for _b, n, _m in cg.by_value) == cg.n, "구단가치 칸 합이 사람 수와 다르다"
        with db.conn:                                   # 동의 철회 — 지워지는 건 fc_games 뿐(champ_first 는 익명)
            db.conn.execute("DELETE FROM fc_games")
            db.conn.execute("INSERT INTO champ_first VALUES (?, 700, 0, ?, 1)", ("2026-09-29T09:00:00", "2026-09-29T09:00:00"))
        h, cg = M.club_head(db.conn, 7), M.champ_games(db.conn)
        assert cg.n == h.champ_n == 4 and cg.p50 == h.champ_median == 400, "캐시했거나(새 행을 못 봄) H5 와 갈렸다"
    using(body)

    def body(db):       # 늦게 시작한 시즌 — H5 와 같이 숨김
        _club_db(db, season_at="2026-10-05T16:28:11", fc_started="2026-10-05T16:28:11")
        assert M.champ_games(db.conn).hidden and M.club_head(db.conn, 7).champ_hidden
    using(body)

    def body(db):       # 사람별 처리 전 · 옛 rank.db
        db.snap(T0, [person(1, 1)])
        assert M.champ_games(db.conn).state == "no_season"
        rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": "2026-09-28", "at": "2026-09-29T09:00:00"}))
        with db.conn:
            db.conn.execute("DROP TABLE champ_first")
        assert M.champ_games(db.conn).state == "no_table"
    using(body)


def test_champ_games_percentile_edges_and_tail():
    """빠른·느린 10% 는 _pct 그대로(s[int(q·n)]) — 20명 1..20×10 이면 30·190. R5_HIST_MAX 넘는 사람은 마지막 칸 하나에."""
    def body(db):
        at = "2026-09-29T09:00:00"
        db.snap(T0, [person(i, i, value=100 * i) for i in range(1, 41)])   # 구단가치 칸이 생길 만큼
        rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": "2026-09-28", "at": at}))
        assert M.value_bins(db.conn).bins, "구단가치 칸이 없다 — 아래 '모름' 검사가 빈다"
        games = [10 * i for i in range(1, 21)]
        with db.conn:
            db.conn.executemany("INSERT INTO champ_first VALUES (?, ?, ?, ?, 0)", [(at, g, 100, at) for g in games])
        cg = M.champ_games(db.conn)
        assert (cg.p10, cg.p50, cg.p90) == (30, 105.0, 190), (cg.p10, cg.p50, cg.p90)
        top, w = config.R5_HIST_MAX, config.R5_HIST_BIN
        with db.conn:
            db.conn.executemany("INSERT INTO champ_first VALUES (?, ?, NULL, ?, 0)", [(at, top + 5 * w, at), (at, top, at)])
        cg = M.champ_games(db.conn)
        assert cg.hist[-1] == (top, 2), ("꼬리를 마지막 칸에 안 모았다", cg.hist[-1])
        assert sum(n for _lo, n in cg.hist) == cg.n == 22
        assert len(cg.hist) == top // w + 1, len(cg.hist)
        assert cg.by_value[-1][0] is None and cg.by_value[-1][1] == 2, "구단가치 모르는 사람이 '모름' 칸에 없다"
    using(body)


def test_reward_board_by_team_color_and_withdrawal():
    """R6 팀컬러별 100판당 — 마지막 스냅숏 팀컬러 · 빈 이름·"-"·스냅숏에 없는 사람은 뺀다 · 인원 하한 K11_MIN_PER_BAND ·
    동의 철회(fc_games 지움) 뒤 바로 빈다(캐시 없음 — 3회차 M1)."""
    n = config.K11_MIN_PER_BAND
    at = "2026-09-28T09:00:00"

    def body(db):
        rows = [person(i, i, color="A") for i in range(1, n + 1)]
        rows += [person(100 + i, 100 + i, color="B") for i in range(n - 1)]
        rows += [person(300, 300, color="-"), person(301, 301, color="")]
        db.snap(T0, rows)
        rc._set_state(db.conn, person_season=json.dumps({"seq": 1, "start": "2026-09-28", "at": at}),
                      **{rc.FC_STARTED + at: at, rc.FCG_STARTED + at: at})
        sns = [r["sn"] for r in rows] + [999]                         # 999 = 마지막 스냅숏에 없음
        with db.conn:
            db.conn.executemany("INSERT INTO fc_season VALUES (?, ?, 1500, 2000, 0, 1, ?, 0)", [(at, sn, at) for sn in sns])
            db.conn.executemany("INSERT INTO fc_games VALUES (?, ?, 100, 200, 0, 1, ?, 0)", [(at, sn, at) for sn in sns])
        b = M.reward_board(db.conn)
        got = [(x.label, x.users, x.median) for x in b.by_team_color]
        assert got == [("A", n, 1375.0), ("B", n - 1, None)], got
        with db.conn:
            db.conn.execute("DELETE FROM fc_games")
        b = M.reward_board(db.conn)
        assert b.by_team_color == [] and b.state == "empty", "철회 뒤에도 옛 값 — 캐시했다"
    using(body)


def test_top3_carries_formation_color_value():
    def body(db):
        db.snap(T0, [person(1, 1, form="4-1-2-3", color="맨유", value=12345), person(2, 2), person(3, 3)])
        c = M.top3(db.conn)[0]
        assert (c.formation, c.team_color, c.value) == ("4-1-2-3", "맨유", 12345), c
    using(body)


import watchdog  # noqa: E402 — 테스트 하나마다 시간 한도(멈추면 실패 + 호출 스택)


# ── 110 L1 막판 상승폭 — 종료 N일 전 200위 컷 → 최종 컷까지 오른 점수 ─────────────────────────────────────────────

S91 = Season(no=91, name="시즌 5", start=date(2026, 9, 10), end=date(2026, 10, 29))      # 종료 경계 = 10-29 08:00
S90 = Season(no=90, name="시즌 4", start=date(2026, 7, 30), end=date(2026, 9, 10))


def _final_cuts(db, no, cut200):
    with db.conn:
        db.conn.executemany("INSERT INTO season_cuts (season_no, rank, elo, fetched_at) VALUES (?, ?, ?, ?)",
                            [(no, r, cut200 + (200 - r) if r != 200 else cut200, "2026-10-30T09:00:00")
                             for r in config.RANK_CUT_RANKS])


def _before(season, days, hours_taken_later=0.0):
    """종료 경계 days 일 전의 데이터 시각(ref) · 같은 스냅숏의 받은 시각(taken)."""
    ref = season.end_at - timedelta(days=days)
    return ref, ref + timedelta(hours=hours_taken_later)


def _late_snap(db, season, days, cut, taken_later_h=1.0):
    ref, taken = _before(season, days, taken_later_h)
    return db.snap(taken, [person(1, 1), person(2, 200)], ref=ref, cuts={200: cut})


def _cell(res, season_no, row_days):
    row = next(r for r in res.rows if r.days == row_days)
    return row.cells.get(season_no)


def test_late_rise_picks_rows_by_days_before_end():
    """종료 10·7·5·4·3·2·1·0.5일 전 행마다 ±0.5일 안 가장 가까운 스냅숏의 200위 컷 → 최종 컷까지 오른 점수.
    칸에 실제 몇 일 전인지(0.6일 전 …)가 같이 온다 · 0.5일 안에 스냅숏이 없는 행은 빈칸."""
    def t(db):
        _final_cuts(db, 91, 4500.0)
        for days, cut in ((10.2, 4300.0), (7.0, 4350.0), (5.1, 4400.0), (3.9, 4420.0), (3.0, 4440.0), (2.1, 4460.0),
                          (0.6, 4480.0)):
            _late_snap(db, S91, days, cut)
        res = M.late_rise(db.ro(), [S91, S90])
        assert [s.no for s in res.seasons] == [91], "최종 컷이 없는 시즌 90 은 열이 아니다"
        assert [r.days for r in res.rows] == [10, 7, 5, 4, 3, 2, 1, 0.5], [r.days for r in res.rows]
        got = {r.days: (None if r.cells.get(91) is None else (r.cells[91].rise, round(r.cells[91].days_before, 1)))
               for r in res.rows}
        assert got == {10: (200.0, 10.2), 7: (150.0, 7.0), 5: (100.0, 5.1), 4: (80.0, 3.9), 3: (60.0, 3.0),
                       2: (40.0, 2.1), 1: None, 0.5: (20.0, 0.6)}, got
    using(t)


def test_late_rise_snapshot_is_used_by_one_row_only_and_closer_wins():
    """스냅숏 하나는 가장 가까운 행 하나에만 쓴다(1일 행과 0.5일 행이 같은 스냅숏을 고르면 안 된다) ·
    두 스냅숏이 같은 행을 고르면 더 가까운 쪽 · 같으면 늦은 쪽(종료에 더 가까운 것)."""
    def t(db):
        _final_cuts(db, 91, 4500.0)
        _late_snap(db, S91, 0.75, 4480.0)             # 1일 행·0.5일 행과 똑같이 0.25 떨어졌다 — 한 행에만
        res = M.late_rise(db.ro(), [S91])
        used = [r.days for r in res.rows if r.cells.get(91) is not None]
        assert used == [0.5], ("동점이면 종료에 가까운 행", used)
    using(t)

    def t2(db):
        _final_cuts(db, 91, 4500.0)
        _late_snap(db, S91, 2.25, 4400.0)
        _late_snap(db, S91, 1.75, 4450.0)               # 2일 행에서 똑같이 0.25 — 늦은 쪽
        res = M.late_rise(db.ro(), [S91])
        c = _cell(res, 91, 2)
        assert c is not None and c.rise == 50.0 and c.days_before == 1.75, c
        assert _cell(res, 91, 1) is None, "남은 스냅숏이 1일 행으로 새면 안 된다(0.75일 떨어졌다)"
    using(t2)

    def t3(db):
        _final_cuts(db, 91, 4500.0)
        _late_snap(db, S91, 2.4, 4400.0)
        _late_snap(db, S91, 1.9, 4450.0)                # 더 가까운 쪽
        c = _cell(M.late_rise(db.ro(), [S91]), 91, 2)
        assert c.rise == 50.0 and round(c.days_before, 1) == 1.9, c
    using(t3)


def test_late_rise_uses_data_time_and_ignores_after_end():
    """짝은 받은 시각이 아니라 데이터 시각(snapshot_meta.ref_time)으로 — 받은 시각을 쓰면 하루 가까이 어긋난다.
    ref_time 이 없는 옛 스냅숏은 받은 시각 · 종료 경계 뒤 스냅숏은 안 쓴다."""
    def t(db):
        _final_cuts(db, 91, 4500.0)
        _late_snap(db, S91, 7.0, 4350.0, taken_later_h=20.0)      # 받은 시각으로는 6.17일 전 → 7일 행 밖
        db.snap(S91.end_at - timedelta(days=5), [person(1, 1), person(2, 200)], ref=None, cuts={200: 4400.0})  # ref 없음
        db.snap(S91.end_at + timedelta(hours=3), [person(1, 1), person(2, 200)], ref=None, cuts={200: 4490.0})  # 경계 뒤
        _late_snap(db, S91, 8.6, 4310.0)                           # 7일 행과 10일 행에서 1.4일 이상 — ±0.5일 밖이라 어느 행도 안 쓴다
        db.snap(S91.end_at, [person(1, 1), person(2, 200)], ref=S91.end_at, cuts={200: 4495.0})   # 경계와 같은 시각 — 쓰지 않는다
        res = M.late_rise(db.ro(), [S91])
        assert _cell(res, 91, 7).rise == 150.0, "데이터 시각으로 못 짝지었다"
        assert _cell(res, 91, 10) is None, "허용 폭 밖 스냅숏을 썼다"
        assert _cell(res, 91, 5).rise == 100.0, "ref_time 이 없는 스냅숏은 받은 시각으로"
        assert all(r.cells.get(91) is None for r in res.rows if r.days in (0.5, 1)), "경계 뒤 스냅숏을 썼다"
    using(t)


def test_late_rise_columns_and_empty():
    """열 = 최종 컷이 있고 스냅숏이 하나라도 짝지어진 끝난 시즌(최근 먼저) · 없으면 빈 결과('모으는 중' 그대로)."""
    def t(db):
        res = M.late_rise(db.ro(), [S91, S90])
        assert res.seasons == [] and res.rows == [], "스냅숏도 최종 컷도 없는데 표가 나왔다"
        _final_cuts(db, 91, 4500.0)
        _final_cuts(db, 90, 4300.0)
        _late_snap(db, S91, 3.0, 4440.0)
        _late_snap(db, S90, 3.0, 4200.0)                          # 시즌 90 스냅숏은 있지만 최종 컷은 아직 없다 — 열이 아니다
        with db.conn:
            db.conn.execute("DELETE FROM season_cuts WHERE season_no = 90")
        res = M.late_rise(db.ro(), [S90, S91])
        assert [s.no for s in res.seasons] == [91], "최종 컷이 없는 시즌 90 이 열로 들어갔다"
        _final_cuts(db, 90, 4300.0)
        s88 = Season(no=88, name="시즌 2", start=date(2026, 6, 1), end=date(2026, 7, 30))
        _final_cuts(db, 88, 4000.0)                               # 최종 컷은 있지만 스냅숏이 하나도 없는 시즌
        res = M.late_rise(db.ro(), [s88, S90, S91])
        assert [s.no for s in res.seasons] == [91, 90], "스냅숏이 하나도 없는 시즌 88 이 열로 들어갔다"
        res = M.late_rise(db.ro(), [S90, S91])
        assert [s.no for s in res.seasons] == [91, 90], "최근 시즌이 앞"
        assert _cell(res, 90, 3).rise == 100.0 and _cell(res, 91, 3).rise == 60.0
    using(t)


# ── 110 U10 [메타 변화] 쓰는 사람 평균 점수 차 ──────────────────────────────────────────────────────────────

def _avg_people(elos, colors=("A", "A", "B", "B"), forms=("4-2-3-1", "4-2-3-1", "4-4-2", "4-4-2")):
    rows = [person(i + 1, i + 1, elo=e, color=c, form=f) for i, (e, c, f) in enumerate(zip(elos, colors, forms))]
    rows.append(person(99, 500, elo=1000.0, color="A", form="4-4-2"))      # 201~1,000위 구간 — 1~200위 구간 계산에 안 들어간다
    return rows


def _avg_trend(now_id, then_id, split=False):
    return rc.MetaTrend("n", "t", 7.0, {}, False, now_id=now_id, then_id=then_id, split=split)


def test_meta_avg_elo_is_user_average_minus_band_average():
    """쓰는 사람 평균 점수 − 그 순위 구간 전체 평균 · 지난주와 지금 각각 · 다른 구간 사람은 안 센다 · 포메이션 묶음도 같은 키 규칙."""
    def t(db):
        then = db.snap(T0, _avg_people((3950.0, 3850.0, 3800.0, 3700.0)), seq=1)
        now = db.snap(T0 + timedelta(days=7), _avg_people((4000.0, 3900.0, 3800.0, 3700.0)), seq=1)
        res = M.meta_avg_elo(db.ro(), _avg_trend(now, then), 200)
        assert res.now_ok and res.then_ok
        assert res.now[("team_color", "A")] == 100.0 and res.now[("team_color", "B")] == -100.0, res.now
        assert res.then[("team_color", "A")] == 75.0 and res.then[("team_color", "B")] == -75.0, res.then
        assert res.now[("formation", "4-2-3-1")] == 100.0
        res = M.meta_avg_elo(db.ro(), _avg_trend(now, then), 200, how="front")
        assert res.now[("formation", "앞줄 1명")] == 100.0 and res.now[("formation", "앞줄 2명")] == -100.0, res.now
    using(t)


def test_meta_avg_elo_other_season_or_missing_raw_blanks_that_side():
    """지난주 회차가 다른 시즌(season_seq)이면 지난주 칸을 비운다(지금 칸은 그대로) · 원본이 지워진 회차는 그쪽만 비운다 ·
    비교할 회차가 아직 없으면(모으는 중) 빈 결과."""
    def t(db):
        then = db.snap(T0, _avg_people((3950.0, 3850.0, 3800.0, 3700.0)), seq=1)
        now = db.snap(T0 + timedelta(days=7), _avg_people((4000.0, 3900.0, 3800.0, 3700.0)), seq=2)
        res = M.meta_avg_elo(db.ro(), _avg_trend(now, then), 200)
        assert res.now_ok and not res.then_ok and res.then == {}, (res.now_ok, res.then_ok, res.then)
        assert res.now[("team_color", "A")] == 100.0
        db.conn.execute("UPDATE snapshots SET season_seq = 2 WHERE id = ?", (then,))
        db.conn.commit()
        assert M.meta_avg_elo(db.ro(), _avg_trend(now, then), 200).then_ok, "같은 시즌이면 지난주 칸이 있다"
        with db.conn:
            db.conn.execute("DELETE FROM snapshot_rows WHERE snapshot_id = ?", (then,))
        res = M.meta_avg_elo(db.ro(), _avg_trend(now, then), 200)
        assert res.now_ok and not res.then_ok and res.then == {}, "원본이 지워진 회차를 읽은 것으로 쳤다"
        with db.conn:
            db.conn.execute("DELETE FROM snapshot_rows WHERE snapshot_id = ?", (now,))
        res = M.meta_avg_elo(db.ro(), _avg_trend(now, then), 200)
        assert not res.now_ok and res.now == {}, "지금 회차 원본이 없는데 값을 냈다"
        empty = M.meta_avg_elo(db.ro(), rc.MetaTrend(), 200)
        assert not empty.now_ok and not empty.then_ok and empty.now == {}, empty
    using(t)


def test_meta_avg_elo_splits_duplicate_names_like_the_trend_rows():
    """meta_trend 가 겹치는 이름을 엠블럼으로 갈랐으면(split) 평균 점수도 같은 키(teamcolor.label)로, 아니면 이름 하나로."""
    import teamcolor

    def t(db):
        rows = [person(i + 1, i + 1, elo=e, color="Spartan") for i, e in enumerate((4000.0, 3900.0, 3800.0, 3700.0))]
        sid = db.snap(T0, rows, seq=1)
        with db.conn:
            db.conn.executemany("INSERT INTO snapshot_emblems (snapshot_id, profile_sn, emblem) VALUES (?, ?, ?)",
                                [(sid, 1, "teamcolorboost/b7.png"), (sid, 2, "teamcolorboost/b7.png"),
                                 (sid, 3, "crests/l7.png"), (sid, 4, "crests/l7.png")])
        boost, crest = teamcolor.label("Spartan", "teamcolorboost/b7.png"), teamcolor.label("Spartan", "crests/l7.png")
        res = M.meta_avg_elo(db.ro(), _avg_trend(sid, None, split=True), 200)
        assert res.now[("team_color", boost)] == 100.0 and res.now[("team_color", crest)] == -100.0, res.now
        res = M.meta_avg_elo(db.ro(), _avg_trend(sid, None, split=False), 200)
        assert res.now[("team_color", "Spartan")] == 0.0 and ("team_color", boost) not in res.now, res.now
        assert not res.then_ok, "지난주 회차가 없다"
    using(t)


def test_group_meta_regroups_the_spark_series_too_110():
    """포메이션을 묶으면 7일 추이 선 재료도 같은 묶음 키로 더해진다(줄과 선이 어긋나지 않게)."""
    tr = rc.MetaTrend("n", "t", 7.0, {"formation": [rc.MetaRow("4-2-3-1", 5, 50.0, 4, 40.0, 10.0, False),
                                                    rc.MetaRow("4-1-4-1", 5, 50.0, 6, 60.0, -10.0, False)]},
                      False, series={"formation": {"4-2-3-1": [4, 5], "4-1-4-1": [6, 5]}},
                      totals={"formation": [10, 10]})
    g = M.group_meta(tr, "back")
    assert g.series["formation"] == {"4백": [10, 10]} and g.totals == tr.totals, g.series
    assert [r.key for r in g.rows["formation"]] == ["4백"]


# ── 110 R1 비슷한 랭커 ──────────────────────────────────────────────────────────────────────────────

# 지어낸 단계표: 팀컬러 "A"(id 1)는 3·6·8·11명에 1~4단계, "B"(id 2)는 2단계까지만, "Spartan" 은 이름이 같은 둘(강화·클럽)
_SIM_META = [{"id": 1, "name": "A", "emblem": "crests/l1.png"}, {"id": 2, "name": "B", "emblem": "crests/l2.png"},
             {"id": 3, "name": "Spartan", "emblem": "teamcolorboost/b7.png"}, {"id": 4, "name": "Spartan", "emblem": "crests/l7.png"},
             {"id": 5, "name": "빈 단계표", "emblem": "crests/l9.png"}]
_SIM_STEPS = [(1, 1, 3), (1, 2, 6), (1, 3, 8), (1, 4, 11), (2, 1, 2), (2, 2, 4),
              (3, 1, 3), (3, 2, 6), (4, 1, 3), (4, 2, 6)]


def _sim_table():
    return M.step_table(_SIM_META, _SIM_STEPS)


def _sim_people():
    """순위를 일부러 섞어 넣는다(정렬을 안 하면 순위순이 안 나온다). 내 sn 은 99."""
    f, g = "4-1-2-3", "4-2-4"
    return [
        person(5, 5, color="A", count=6, form=f), person(1, 1, color="A", count=11, form=g),
        person(3, 3, color="A", count=3, form=f),    # 1단계뿐 — 같은 팀컬러 목록에서 빠진다(포메이션 목록엔 남는다)
        person(2, 2, color="B", count=2, form=f), person(4, 4, color="A", count=8, form="-"),   # 포메이션을 못 읽은 사람
        person(99, 9, color="A", count=11, form=f, nick="나"),
        person(7, 7, color="미등록", count=11, form=f),
        person(6, 6, color="A", count=6, form=g),
    ]


def test_snapshot_formation_drops_zero_lines_golden():
    """앱 5칸 표기에서 0 인 칸을 빼면 홈페이지 표기 — 대응표 없이 이 규칙 하나(110 R1 · 11-15 실측 97.2% 일치). 못 읽은 값은 어디와도 안 같다."""
    for app, home in (("4-1-2-3-0", "4-1-2-3"), ("4-1-4-0-1", "4-1-4-1"), ("4-2-4-0-0", "4-2-4"), ("4-1-2-1-2", "4-1-2-1-2"),
                      ("4-0-5-0-1", "4-5-1"), ("0-0-0-0-0", ""), ("", ""), (None, ""), ("-", "")):
        assert M.snapshot_formation(app) == home, (app, M.snapshot_formation(app), home)
    assert M.snapshot_formation("4-1-2-3") == "4-1-2-3", "홈페이지 표기를 다시 거쳐도 그대로"


def test_step_table_and_step_reached():
    t = _sim_table()
    assert t.thresholds("A", "crests/l1.png") == (3, 6, 8, 11) and t.thresholds("A") == (3, 6, 8, 11), "이름이 하나뿐이면 이름으로도 찾는다"
    assert t.thresholds("Spartan") is None, "이름이 겹치는데 엠블럼을 모르면 모른다"
    assert t.thresholds("Spartan", "crests/l7.png") == (3, 6) and t.thresholds("없는 팀컬러") is None
    assert t.thresholds("빈 단계표") is None, "단계 줄이 없는 팀컬러는 모른다"
    assert [M.step_reached((3, 6, 8, 11), n) for n in (None, 0, 2, 3, 5, 6, 10, 11, 12)] == [0, 0, 0, 1, 1, 2, 3, 4, 4]
    assert M.step_table(_SIM_META, [(1, 1, None), (1, 2, 6)]).thresholds("A") == (6,), "인원을 모르는 단계는 뺀다"


def test_similar_rankers_two_lists_are_not_an_intersection():
    """같은 포메이션과 같은 팀컬러는 각각 따로 순위순으로 · 나는 뺀다 · 같은 팀컬러는 단계 2 이상 · 포메이션 '-' 는 안 같다."""
    def t(db):
        db.snap(T0, _sim_people())
        res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3-0", "A", me_sn=99)
        assert res.formation == "4-1-2-3" and res.at is not None and not res.no_steps
        assert [r.rank for r in res.same_formation] == [2, 3, 5, 7], [r.rank for r in res.same_formation]   # 순위순 · 나(9위) 뺌
        assert [r.rank for r in res.same_color] == [1, 4, 5, 6], [r.rank for r in res.same_color]      # 3위는 1단계라 빠지고 포메이션 '-' 인 4위는 팀컬러 쪽엔 있다
        assert 3 in {r.rank for r in res.same_formation} and 3 not in {r.rank for r in res.same_color}, "교집합이 아니다"
        assert 2 in {r.rank for r in res.same_formation} and 2 not in {r.rank for r in res.same_color}, "팀컬러가 다른 사람은 포메이션 쪽에만"
        assert all(r.formation == "4-1-2-3" for r in res.same_formation)
        assert (res.n_formation, res.n_color) == (4, 4)
        by = {r.rank: r for r in res.same_color}
        assert by[1].step == 4 and by[5].step == 2 and by[1].nick == "n1" and by[1].elo == 3000.0
    using(t)


def test_similar_rankers_min_step_wiring_uses_config_at_call_time():
    """단계 문턱·보이는 수는 호출 때 config 를 읽는다 — 기본값(2·20)이 아닌 값으로 재서 배선이 끊기면 FAIL."""
    def t(db):
        db.snap(T0, _sim_people())
        keep = (config.R1_MIN_STEP, config.R1_SHOW)
        try:
            config.R1_MIN_STEP = 3
            res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3-0", "A", me_sn=99)
            assert [r.rank for r in res.same_color] == [1, 4], [r.rank for r in res.same_color]   # 3단계(8명) 이상
            config.R1_MIN_STEP, config.R1_SHOW = 2, 2
            res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3-0", "A", me_sn=99)
            assert [r.rank for r in res.same_formation] == [2, 3] and res.n_formation == 4, "R1_SHOW 로 자르고 전체 수는 따로 센다"
            assert len(res.same_color) == 2 and res.n_color == 4
            assert len(M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3-0", "A", me_sn=99, show=3).same_formation) == 3
        finally:
            config.R1_MIN_STEP, config.R1_SHOW = keep
    using(t)


def test_similar_rankers_leaves_me_out_by_nickname_when_sn_unknown():
    def t(db):
        db.snap(T0, _sim_people())
        res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3", "A", me_nick="나")
        assert 9 not in {r.rank for r in res.same_formation + res.same_color}, "닉네임으로도 나를 뺀다"
        res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3", "A")
        assert 9 in {r.rank for r in res.same_formation}, "나를 모르면 뺄 수 없다"
        res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3", "A", me_sn=1, me_nick="나")
        assert 1 not in {r.rank for r in res.same_color} and 9 in {r.rank for r in res.same_formation}, "프로필 번호가 있으면 그것이 이긴다"
    using(t)


def test_similar_rankers_no_steps_keeps_everyone_of_the_color():
    """단계표 캐시가 비면(새 설치) 단계 조건이 아무도 안 거르고 사유 표시가 선다(U11) · 내 팀컬러만 캐시에 없어도 같다."""
    def t(db):
        db.snap(T0, _sim_people())
        res = M.similar_rankers(db.ro(), M.StepTable(), "4-1-2-3", "A", me_sn=99)
        assert res.no_steps and [r.rank for r in res.same_color] == [1, 3, 4, 5, 6], [r.rank for r in res.same_color]
        assert all(r.step is None for r in res.same_color)
        assert [r.rank for r in res.same_formation] == [2, 3, 5, 7], "포메이션 목록은 단계표와 무관"
        res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3", "미등록", me_sn=99)
        assert res.no_steps and [r.rank for r in res.same_color] == [7]
        res = M.similar_rankers(db.ro(), None, "4-1-2-3", "A", me_sn=99)
        assert res.no_steps and res.n_color == 5, "단계표 자체가 없어도(None) 죽지 않는다"
        res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3", "A", me_sn=99)
        assert not res.no_steps
    using(t)


def test_similar_rankers_duplicate_names_follow_my_emblem():
    """이름이 겹치는 팀컬러는 내 엠블럼을 알면 엠블럼이 같은 사람만 · 모르면 이름이 같은 사람 전부(거르지 않는다) · 단계는 그 엠블럼의 단계표로."""
    def t(db):
        rows = [person(1, 1, color="Spartan", count=6, form="4-2-4"), person(2, 2, color="Spartan", count=6, form="4-2-4"),
                person(3, 3, color="Spartan", count=3, form="4-2-4"), person(4, 4, color="Spartan", count=6, form="4-2-4"),
                person(5, 5, color="Spartan", count=6, form="4-2-4")]
        sid = db.snap(T0, rows)
        with db.conn:   # 5번은 엠블럼 줄이 없다
            db.conn.executemany("INSERT INTO snapshot_emblems (snapshot_id, profile_sn, emblem) VALUES (?, ?, ?)",
                                [(sid, 1, "teamcolorboost/b7.png"), (sid, 2, "crests/l7.png"), (sid, 3, "crests/l7.png"),
                                 (sid, 4, "teamcolorboost/b7.png")])
        assert config.TEAMCOLOR_DUP_NAMES and "Spartan" in config.TEAMCOLOR_DUP_NAMES
        res = M.similar_rankers(db.ro(), _sim_table(), "", "Spartan", "teamcolorboost/b7.png")
        assert [r.rank for r in res.same_color] == [1, 4], [r.rank for r in res.same_color]
        res = M.similar_rankers(db.ro(), _sim_table(), "", "Spartan", "crests/l7.png")
        assert [r.rank for r in res.same_color] == [2], "3번은 1단계, 엠블럼이 없는 5번은 내 엠블럼과 같다고 볼 수 없다"
        res = M.similar_rankers(db.ro(), _sim_table(), "", "Spartan", "")
        assert res.no_steps and [r.rank for r in res.same_color] == [1, 2, 4, 5], \
            "내 엠블럼을 모르면 이름으로만 모은다 · 사유는 서고 · 3번은 자기 엠블럼의 단계표로 1단계라 빠지고 엠블럼 줄이 없는 5번은 거르지 않는다"
    using(t)


def test_similar_rankers_without_raw_or_conn():
    def t(db):
        assert M.similar_rankers(None, _sim_table(), "4-1-2-3", "A").at is None
        res = M.similar_rankers(db.ro(), _sim_table(), "4-1-2-3", "A")
        assert res.at is None and res.same_formation == [] and res.same_color == [], "원본이 없으면 빈 결과"
        db.snap(T0, _sim_people())
        res = M.similar_rankers(db.ro(), _sim_table(), "", "")
        assert res.at is not None and res.same_formation == [] and res.same_color == [], "내 포메이션·팀컬러를 모르면 목록이 비어 있다"
    using(t)


def test_my_emblem_source_order_row_then_label_then_none():
    """내 엠블럼 출처 셋의 순서(3회차 [중]7): 내 행 → 팀컬러 목록 라벨 → 없음. 1만 위 밖이면 첫째가 없다."""
    def t(db):
        sid = db.snap(T0, [person(1, 1, color="Spartan"), person(2, 2, color="Spartan")])
        with db.conn:
            db.conn.execute("INSERT INTO snapshot_emblems (snapshot_id, profile_sn, emblem) VALUES (?, 1, 'teamcolorboost/b7.png')", (sid,))
        table = _sim_table()
        label_club = M.teamcolor.label("Spartan", "crests/l7.png")
        assert M.my_emblem(db.ro(), 1, label_club, table) == "teamcolorboost/b7.png", "내 행이 라벨보다 앞"
        assert M.my_emblem(db.ro(), 2, label_club, table) == "crests/l7.png", "내 행에 엠블럼이 없으면 라벨로"
        assert M.my_emblem(db.ro(), None, label_club, table) == "crests/l7.png", "1만 위 밖(프로필 번호를 모름)"
        assert M.my_emblem(db.ro(), 77, label_club, table) == "crests/l7.png", "원본에 없는 사람"
        assert M.my_emblem(db.ro(), 2, "Spartan", table) == "", "겹치는 이름이 라벨에 꼬리표가 없으면 어느 쪽인지 모른다"
        assert M.my_emblem(db.ro(), 2, "", table) == "" and M.my_emblem(db.ro(), 2, None, None) == ""
        assert M.my_emblem(None, None, "A", table) == "crests/l1.png", "이름이 하나뿐이면 목록 엠블럼이 곧 내 것"
        assert M.my_emblem(None, None, "없는 팀컬러", table) == ""
    using(t)


def test_my_emblem_ignores_old_snapshot_rows():
    """원본이 남은 마지막 스냅숏의 내 행만 본다 — 옛 스냅숏의 엠블럼은 지금 팀컬러가 아닐 수 있다."""
    def t(db):
        old = db.snap(T0, [person(1, 1, color="Spartan")])
        db.snap(T0 + timedelta(days=1), [person(1, 1, color="Spartan")])
        with db.conn:
            db.conn.execute("INSERT INTO snapshot_emblems (snapshot_id, profile_sn, emblem) VALUES (?, 1, 'crests/l7.png')", (old,))
        assert M.my_emblem(db.ro(), 1, None, None) == ""
    using(t)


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
