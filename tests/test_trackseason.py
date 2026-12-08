"""trackseason.py — 137 1시간 기록의 시즌 가르기(7판 R17 · 7회차 [중] M2·M3·M5 · Q1~Q3). 네트워크 없음.
점수는 rank.db 실측(cut_elo 1000위 · 10-28 4,324.04 → 10-29 2,370.23 → 11-07 3,511.62)을 그대로 쓴다.
보호 장치마다 "그 장치가 없으면 무엇이 일어나는가" 를 먼저 단언한다.

    python tests/test_trackseason.py
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import watchdog  # noqa: E402 — config 보다 먼저(FIFA_NO_CRED)
import config  # noqa: E402
import store  # noqa: E402
import trackseason as ts  # noqa: E402
from ranker import RankRow  # noqa: E402

OLD = 4324.04          # 10-28 1000위(지난 시즌 마지막)
NEW1 = 2370.23         # 10-29 새 시즌 첫날
NEW2 = 2565.18         # 10-30
NEW9 = 3511.62         # 11-07 — 기준 3,459.23 위로 회복
E_DAY = "2026-10-29"
E = "2026-10-29T08:00:00"


def _db():
    d = tempfile.mkdtemp(prefix="trackseason-")
    return store.open_db(os.path.join(d, "fifa.db"))


def _tick(conn, ref, sig, planned_end=None, ouid="a"):
    """한 기준 시각 — 판정하고 적을 때는 컷 한 줄 + 사람 한 줄(trackhourly 가 할 일의 최소판)."""
    d = ts.judge(conn, ref, sig, planned_end)
    if d.write:
        conn.execute("INSERT OR IGNORE INTO elo_cut_hourly (taken_at, rank, season_from, elo) VALUES (?, 1000, ?, ?)",
                     (ref, d.season_from, sig))
        conn.execute("INSERT OR IGNORE INTO elo_hourly (ouid, taken_at, season_from, elo) VALUES (?, ?, ?, 1.0)",
                     (ouid, ref, d.season_from))
    conn.commit()
    return d


def _froms(conn, table="elo_hourly"):
    return dict(conn.execute(f"SELECT taken_at, season_from FROM {table} ORDER BY taken_at").fetchall())


def test_first_record_opens_season():
    c = _db()
    d = _tick(c, "2026-10-20T10:00:00", OLD)
    assert (d.write, d.season_from, d.reason) == (True, "2026-10-20T10:00:00", "first"), d
    d = _tick(c, "2026-10-20T11:00:00", OLD + 3)
    assert (d.season_from, d.reason) == ("2026-10-20T10:00:00", "same"), d


def test_sig_rank_drop_opens_new_season_at_once():
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    d = _tick(c, "2026-10-29T12:00:00", NEW1)
    assert (d.season_from, d.reason) == ("2026-10-29T12:00:00", "drop"), d
    d = _tick(c, "2026-10-29T13:00:00", NEW1 + 5)       # 잠정 없이 바로 이어진다
    assert (d.season_from, d.reason) == ("2026-10-29T12:00:00", "same"), d


def test_drop_threshold_is_strict():
    """정확히 × 0.8 은 떨어짐이 아니다(`<` · Q1 경계)."""
    c = _db()
    _tick(c, "2026-10-20T10:00:00", 1000.0)
    d = _tick(c, "2026-10-20T11:00:00", 1000.0 * config.RANK_SEASON_TOP_DROP)
    assert d.reason == "same", d
    d = _tick(c, "2026-10-20T12:00:00", 800.0 * config.RANK_SEASON_TOP_DROP - 0.01)
    assert d.reason == "drop", d


def test_sig_from_rows_picks_nearest_to_sig_rank():
    rows = [RankRow(rank=r, profile_sn=r, nickname=str(r), elo=float(r)) for r in (981, 999, 1003, 1000 + 20)]
    assert ts.sig_from_rows(rows) == 999.0
    rows.append(RankRow(rank=1000, profile_sn=1, nickname="x", elo=None))   # 점수 없는 줄은 건너뛴다
    assert ts.sig_from_rows(rows) == 999.0
    assert ts.sig_from_rows([]) is None
    # 1위만 떨어진 쪽은 신호에 안 섞인다 — 신호는 1000위 근처 줄만 본다
    assert ts.sig_from_rows([RankRow(rank=1, profile_sn=1, nickname="t", elo=10.0),
                             RankRow(rank=1000, profile_sn=2, nickname="u", elo=OLD)]) == OLD


def test_off_50h_across_boundary_still_drops():
    """6회차 [상] — 1위는 이틀 만에 회복하지만 1000위는 아직 기준 밑이라 돌아온 첫 기록에서 연다."""
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    d = _tick(c, "2026-10-30T09:00:00", NEW2)
    assert d.reason == "drop", d


def test_off_a_week_is_fixed_by_backfill():
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    d = _tick(c, "2026-11-07T10:00:00", NEW9)
    assert d.reason == "same", d                                   # 신호를 놓쳤다 — 막지 않으면 앞 시즌에 붙는다
    assert _froms(c)["2026-11-07T10:00:00"] == "2026-10-28T07:00:00"
    n = ts.backfill(c, [E_DAY])
    assert n == 2, n                                                # 두 표 한 줄씩
    assert _froms(c)["2026-11-07T10:00:00"] == "2026-11-07T10:00:00"
    assert _froms(c, "elo_cut_hourly")["2026-11-07T10:00:00"] == "2026-11-07T10:00:00"
    assert _froms(c)["2026-10-28T07:00:00"] == "2026-10-28T07:00:00"   # 경계 앞 줄은 그대로
    assert ts.backfill(c, [E_DAY]) == 0                             # 다시 불러도 그대로


def test_backfill_ignores_boundary_already_opened_by_signal_near_it():
    """M2 — ① 이 경계 직전(점검 새벽)에 먼저 열었으면 ② 는 다시 열지 않는다. 멀면 연다."""
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    _tick(c, "2026-10-29T05:00:00", NEW1)                           # E 3시간 앞
    _tick(c, "2026-10-29T12:00:00", NEW1 + 9)
    assert ts.backfill(c, [E_DAY]) == 0
    assert _froms(c)["2026-10-29T12:00:00"] == "2026-10-29T05:00:00"

    c = _db()
    _tick(c, "2026-10-20T07:00:00", OLD)
    _tick(c, "2026-10-28T19:00:00", OLD * 0.5)                      # E 13시간 앞 — 거짓 떨어짐으로 본다
    _tick(c, "2026-10-29T12:00:00", OLD * 0.5 + 1)
    assert ts.backfill(c, [E_DAY]) == 2
    assert _froms(c)["2026-10-29T12:00:00"] == "2026-10-29T12:00:00"
    assert _froms(c)["2026-10-28T19:00:00"] == "2026-10-28T19:00:00"   # 줄은 지우지 않는다


def test_near_window_edge():
    """정확히 `TRACK_SEASON_NEAR_H` 앞은 같은 경계(<=)."""
    c = _db()
    _tick(c, "2026-10-20T07:00:00", OLD)
    _tick(c, "2026-10-28T20:00:00", NEW1)                           # E 12시간 앞
    _tick(c, "2026-10-29T12:00:00", NEW1 + 1)
    assert ts.backfill(c, [E_DAY]) == 0


def test_backfill_applies_many_boundaries_in_order():
    """M5 — 오래 꺼져 있다 경계 둘이 한꺼번에 들어와도(순서가 뒤섞여도) 둘 다 선다."""
    c = _db()
    _tick(c, "2026-09-01T10:00:00", OLD)
    _tick(c, "2026-09-20T10:00:00", OLD)
    _tick(c, "2026-11-05T10:00:00", OLD)
    assert ts.backfill(c, [E_DAY, "2026-09-10", "2026-07-30"]) > 0
    f = _froms(c)
    assert f["2026-09-01T10:00:00"] == "2026-09-01T10:00:00"
    assert f["2026-09-20T10:00:00"] == "2026-09-20T10:00:00"
    assert f["2026-11-05T10:00:00"] == "2026-11-05T10:00:00"


def test_wait_window():
    """③ — 공지된 끝 예정 시각부터 신호를 볼 때까지 적지 않는다. 48시간을 넘기면 같은 시즌으로 적는다."""
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    d = _tick(c, "2026-10-29T09:00:00", OLD + 1, planned_end=E)
    assert (d.write, d.reason) == (False, "wait"), d
    d = _tick(c, "2026-10-29T10:00:00", None, planned_end=E)        # 신호 쪽을 못 받은 시간도 ③ 이 먼저
    assert (d.write, d.reason) == (False, "wait"), d
    d = _tick(c, "2026-10-31T08:00:00", OLD + 2, planned_end=E)     # 정확히 48시간은 아직 기다림(<=)
    assert d.reason == "wait", d
    d = _tick(c, "2026-10-31T09:00:00", OLD + 3, planned_end=E)
    assert (d.write, d.season_from, d.reason) == (True, "2026-10-28T07:00:00", "wait_expired"), d
    d = _tick(c, "2026-10-31T10:00:00", NEW1, planned_end=E)
    assert (d.season_from, d.reason) == ("2026-10-31T10:00:00", "drop"), d
    d = _tick(c, "2026-10-31T11:00:00", NEW1 + 1, planned_end=E)    # 새 시즌을 연 뒤엔 창이 닫힌다
    assert d.reason == "same", d
    assert "2026-10-29T09:00:00" not in _froms(c)


def test_wait_window_skipped_without_announced_end():
    """N12 — 끝 예정이 추정뿐이면(None) ③ 창을 두지 않는다."""
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    assert _tick(c, "2026-10-29T09:00:00", OLD + 1).reason == "same"


def test_signal_value_survives_restart_and_missing_page():
    """M3 — 신호 값은 trade_state 에 남아 다시 켜도 비교한다. 신호 쪽을 못 받은 시간은 앞 값을 그대로 둔다."""
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    _tick(c, "2026-10-28T08:00:00", None)
    assert ts.load_sig(c) == {"ref": "2026-10-28T07:00:00", "elo": OLD}
    path = c.execute("PRAGMA database_list").fetchone()[2]
    c.close()
    c = store.open_db(path)
    assert _tick(c, "2026-10-29T12:00:00", NEW1).reason == "drop"


def test_edges_exactly_on_boundary():
    """값이 경계에 딱 걸린 경우 — 신호 동점은 먼저 온 줄 · 끝 예정 시각과 같은 기준 시각은 기다림 ·
    정확히 그 시각에 연 시즌은 창을 닫음 · 소급은 경계 시각과 같은 줄도 옮긴다."""
    tie = [RankRow(rank=999, profile_sn=1, nickname="a", elo=1.0), RankRow(rank=1001, profile_sn=2, nickname="b", elo=2.0)]
    assert ts.sig_from_rows(tie) == 1.0
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    assert _tick(c, E, OLD + 1, planned_end=E).reason == "wait"
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    assert _tick(c, E, NEW1, planned_end=E).season_from == E
    assert _tick(c, "2026-10-29T09:00:00", NEW1 + 1, planned_end=E).reason == "same"
    c = _db()
    _tick(c, "2026-10-20T07:00:00", OLD)
    _tick(c, E, OLD + 1)
    _tick(c, "2026-10-29T09:00:00", OLD + 2)
    assert ts.backfill(c, [E_DAY]) == 4
    assert _froms(c)[E] == E and _froms(c)["2026-10-29T09:00:00"] == E
    # 경계 시각의 줄이 한 표에만 있어도(그 시간 계정 조회만 실패 · 컷만 실패) 첫 기준 시각은 E 다
    for only in ("elo_cut_hourly", "elo_hourly"):
        c = _db()
        _tick(c, "2026-10-20T07:00:00", OLD)
        old = "2026-10-20T07:00:00"
        if only == "elo_cut_hourly":
            c.execute("INSERT INTO elo_cut_hourly VALUES (?, 1000, ?, ?)", (E, old, OLD))
        else:
            c.execute("INSERT INTO elo_hourly (ouid, taken_at, season_from, elo) VALUES ('a', ?, ?, 1.0)", (E, old))
        _tick(c, "2026-10-29T09:00:00", OLD + 2)
        ts.backfill(c, [E_DAY])
        assert _froms(c)["2026-10-29T09:00:00"] == E, (only, _froms(c))


def test_constants_are_wired():
    """배선 — 설정값을 기본값이 아닌 값으로 바꾸면 판정이 따라 바뀐다(숫자를 코드에 박으면 FAIL)."""
    saved = (config.TRACK_SEASON_WAIT_H, config.TRACK_SEASON_NEAR_H, config.TRACK_SIG_RANK,
             config.SEASON_CUTOFF_H, config.RANK_SEASON_TOP_DROP)
    try:
        config.TRACK_SEASON_WAIT_H, config.TRACK_SEASON_NEAR_H, config.TRACK_SIG_RANK = 5, 30, 500
        config.SEASON_CUTOFF_H, config.RANK_SEASON_TOP_DROP = 6, 0.5
        assert ts.end_at("2026-10-29") == "2026-10-29T06:00:00"
        assert ts.sig_from_rows([RankRow(rank=501, profile_sn=1, nickname="a", elo=7.0),
                                 RankRow(rank=1000, profile_sn=2, nickname="b", elo=8.0)]) == 7.0
        c = _db()
        _tick(c, "2026-10-28T07:00:00", 1000.0)
        assert _tick(c, "2026-10-28T08:00:00", 600.0).reason == "same"        # 0.8 였다면 떨어짐
        e6 = "2026-10-29T06:00:00"
        assert _tick(c, "2026-10-29T12:00:00", 1000.0, planned_end=e6).reason == "wait_expired"   # 6시간 > 5
        c = _db()
        _tick(c, "2026-10-20T07:00:00", 1000.0)
        _tick(c, "2026-10-28T02:00:00", 400.0)                                 # 경계 28시간 앞 — 30 안이라 같은 경계
        _tick(c, "2026-10-29T12:00:00", 401.0)
        assert ts.backfill(c, [E_DAY]) == 0
    finally:
        (config.TRACK_SEASON_WAIT_H, config.TRACK_SEASON_NEAR_H, config.TRACK_SIG_RANK,
         config.SEASON_CUTOFF_H, config.RANK_SEASON_TOP_DROP) = saved


def test_clear_removes_rows_and_signal():
    c = _db()
    _tick(c, "2026-10-28T07:00:00", OLD)
    ts.clear(c)
    c.commit()
    assert ts.load_sig(c) is None and ts.latest_from(c) is None
    assert c.execute("SELECT COUNT(*) FROM elo_cut_hourly").fetchone()[0] == 0
    d = _tick(c, "2026-10-29T12:00:00", NEW1)                       # 비교할 앞 값이 없으면 새로 시작
    assert d.reason == "first", d


def test_new_tables_are_wiped_on_reset():
    assert {"elo_hourly", "elo_cut_hourly"} <= set(store.RESET_WIPE)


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
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[ERR]  {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
