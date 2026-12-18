"""예상 컷 되짚기 도구(tools/backtest_cut.py) — 지어낸 시즌·컷으로(네트워크 없음 · rank.db 는 메모리)."""
from __future__ import annotations

import os
import random
import sqlite3
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import watchdog  # noqa: E402 — config 보다 먼저(FIFA_NO_CRED)
import config  # noqa: E402
import backtest_cut as bt  # noqa: E402
from seasons import Season  # noqa: E402

S1 = Season(1, "시즌 1", date(2026, 1, 1), date(2026, 2, 1))
S2 = Season(2, "시즌 2", date(2026, 2, 1), date(2026, 3, 1))
S3 = Season(3, "시즌 3", date(2026, 3, 1), date(2026, 4, 1))
S4 = Season(4, "시즌 4", date(2026, 4, 1), date(2026, 5, 1))


class patch:
    def __init__(self, obj, **kw):
        self.obj, self.kw = obj, kw

    def __enter__(self):
        self.keep = {k: getattr(self.obj, k) for k in self.kw}
        for k, v in self.kw.items():
            setattr(self.obj, k, v)

    def __exit__(self, *a):
        for k, v in self.keep.items():
            setattr(self.obj, k, v)


def test_method_a_floors_at_now_cut_and_uses_only_given_seasons():
    past = [(31, {200: 4500.0, 1000: 4200.0})]
    got = bt.method_a({200: 4600.0, 1000: 4100.0}, past, 31, (200, 1000), random.Random(1), n=50)
    assert got[200] == (4600.0, 4600.0, 4600.0), got     # 지금 컷이 지난 최종 컷보다 높으면 지금 컷
    assert got[1000] == (4200.0, 4200.0, 4200.0), got


def test_method_a_weights_by_length_like_the_app():
    # 길이 31 과 59 — 경로 길이 31 이면 59 쪽 무게는 0.5 ** (28/7) = 1/16
    past = [(31, {200: 4500.0}), (59, {200: 4700.0}), (31, {200: 4500.0}), (31, {200: 4500.0})]
    got = bt.method_a({200: 0.0}, past, 31, (200,), random.Random(2), n=4000)
    assert got[200] == (4500.0, 4500.0, 4500.0), got           # 4700 몫은 2% 라 90% 선에도 안 닿는다
    with patch(config, PREDICT_EQUAL_WEIGHT_SEASONS=10):   # 같은 무게면 4700 이 1/4 — 90% 선이 4700
        got = bt.method_a({200: 0.0}, past, 31, (200,), random.Random(2), n=4000)
    assert got[200][2] == 4700.0, got


def test_curve_rise_picks_closest_left_within_match_days():
    path = [(datetime(2026, 2, 20, 8), {200: 4400.0}), (datetime(2026, 2, 25, 8), {200: 4450.0})]
    final = {200: 4500.0}
    # S2 끝은 3-01 08시 — 2-25 08시는 남은 4일
    assert bt.curve_rise(path, S2, final, 4.4, 200) == 50.0
    assert bt.curve_rise(path, S2, final, 9.0, 200) == 100.0
    assert bt.curve_rise(path, S2, final, 6.6, 200) is None        # 둘 다 1일 넘게 떨어짐
    with patch(bt, CURVE_MATCH_DAYS=3.0):
        assert bt.curve_rise(path, S2, final, 6.6, 200) == 100.0   # 상수를 읽는다(기본값이 아닌 값) · 남은 9일 쪽이 2.4 로 더 가깝다
        assert bt.curve_rise(path, S2, final, 6.4, 200) == 50.0    # 둘 다 3일 안 — 뒤의 것(2.4)이 앞의 것(2.6)보다 가깝다
    assert bt.curve_rise(path, S2, {}, 4.0, 200) is None


def test_method_b_mixes_weighted_mean_and_curve():
    past = [(28, {200: 4500.0}), (28, {200: 4600.0})]
    with patch(bt, B_MIX=0.25):
        got = bt.method_b(4400.0, past, 28, 60.0, 200)
    assert abs(got - (0.25 * 4550.0 + 0.75 * 4460.0)) < 1e-9, got
    assert bt.method_b(4400.0, past, 28, None, 200) is None
    far = [(28, {200: 4500.0}), (35, {200: 4600.0})]               # 길이 차 7일 — 무게 절반
    with patch(config, PREDICT_EQUAL_WEIGHT_SEASONS=0), patch(bt, B_MIX=1.0):
        got = bt.method_b(4400.0, far, 28, 0.0, 200)
    assert abs(got - (4500.0 + 0.5 * 4600.0) / 1.5) < 1e-9, got


def test_past_for_keeps_only_seasons_ended_before_and_latest_first():
    finals = {1: {200: 1.0}, 2: {200: 2.0}, 3: {200: 3.0}, 4: {200: 4.0}}
    got = bt.past_for(S3, [S1, S2, S3, S4], finals)
    assert [c[200] for _L, c in got] == [2.0, 1.0], got             # 3·4 는 아직 안 끝남
    assert got[0][0] == 28
    with patch(config, PREDICT_FETCH_SEASONS=1):
        assert [c[200] for _L, c in bt.past_for(S4, [S1, S2, S3, S4], finals)] == [3.0]


def _rank_db() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE snapshots (id INTEGER PRIMARY KEY, taken_at TEXT)")
    c.execute("CREATE TABLE cut_elo (snapshot_id INTEGER, rank INTEGER, elo REAL)")
    return c


def test_load_paths_groups_by_snapshot_in_time_order_and_filters_ranks():
    c = _rank_db()
    c.executemany("INSERT INTO snapshots VALUES (?, ?)", [(1, "2026-03-05T17:00:00"), (2, "2026-03-02T17:00:00")])
    c.executemany("INSERT INTO cut_elo VALUES (?, ?, ?)", [(1, 200, 10.0), (1, 1000, 5.0), (1, 50, 99.0), (2, 200, 8.0)])
    got = bt.load_paths(c, (200, 1000))
    assert got == [(datetime(2026, 3, 2, 17), {200: 8.0}), (datetime(2026, 3, 5, 17), {200: 10.0, 1000: 5.0})], got


def test_backtest_rows_use_prev_season_curve_and_skip_unfinished():
    finals = {1: {200: 4500.0}, 2: {200: 4520.0}, 3: {200: 4560.0}}
    paths = [(datetime(2026, 2, 26, 8), {200: 4480.0}),      # S2 남은 3일
             (datetime(2026, 3, 29, 8), {200: 4530.0}),      # S3 남은 3일
             (datetime(2026, 4, 20, 8), {200: 4400.0})]      # S4 — 최종 컷 없음
    with patch(config, PREDICT_MIN_SEASONS=1):
        rows = bt.backtest([S1, S2, S3, S4], paths, finals, targets=(200,))
    assert [r["season"] for r in rows] == [2, 3], rows
    r3 = rows[1]
    assert r3["left"] == 3.0 and r3["final"] == 4560.0 and r3["now"] == 4530.0, r3
    # 지난 시즌 2개(31·28일 · 경로 31일) 무게 1 — 평균 4510 · 곡선 4530 + (4520 − 4480)
    assert abs(r3["b"] - (bt.B_MIX * 4510.0 + (1 - bt.B_MIX) * 4570.0)) < 1e-9, r3
    assert rows[0]["b"] is None                               # S1 기록이 없어 곡선 없음
    with patch(config, PREDICT_MIN_SEASONS=2):
        assert [r["season"] for r in bt.backtest([S1, S2, S3, S4], paths, finals, targets=(200,))] == [3]


def _row(left, a, b, final=100.0, lo=None, hi=None, rank=200):
    return {"season": 9, "left": left, "rank": rank, "final": final, "a": a, "b": b,
            "a_lo": a - 5 if lo is None else lo, "a_hi": a + 5 if hi is None else hi}


def test_summarize_buckets_and_cover():
    rows = [_row(3.5, 110, 104), _row(7.9, 120, None), _row(8.0, 90, 98), _row(30, 100, 130, lo=95, hi=99)]
    s = bt.summarize(rows)[200]
    assert s["n"] == 4 and s["both_n"] == 3, s
    assert s["a_all"] == (10 + 20 + 10 + 0) / 4
    assert s["a_cover"] == 0.0, s                              # 마지막 줄은 100 이 95~99 밖
    assert s["buckets"]["0~7"] == {"n": 1, "a": 10.0, "b": 4.0}, s["buckets"]
    assert s["buckets"]["8~21"] == {"n": 1, "a": 10.0, "b": 2.0}
    assert s["buckets"]["22~"] == {"n": 1, "a": 0.0, "b": 30.0}
    assert s["b_err"] == [2.0, 4.0, 30.0]
    assert bt.summarize([_row(3, 100, None, lo=100, hi=104), _row(3, 100, None, lo=96, hi=100)])[200]["a_cover"] == 1.0


def test_verdict_needs_margin_and_bucket_count():
    good = [_row(3, 120, 101), _row(10, 120, 101), _row(30, 120, 130)]
    assert bt.verdict(bt.summarize(good))[0] == "B"
    # 막지 않았다면: 전체는 B 가 작지만 구간 하나에서만 작다 — B 로 바꾸면 안 된다
    one = [_row(3, 140, 101), _row(10, 101, 102), _row(30, 101, 102)]
    s = bt.summarize(one)[200]
    assert s["b_both"] < s["a_both"] * (1 - bt.RULE_MARGIN)
    assert bt.verdict(bt.summarize(one))[0] == "A"
    # 막지 않았다면: 두 구간에서 작지만 차이가 10% 안 — B 로 바꾸면 안 된다
    thin = [_row(3, 110, 109.5), _row(10, 110, 109.5), _row(30, 110, 110.5)]
    s = bt.summarize(thin)[200]
    assert s["b_both"] < s["a_both"]
    assert bt.verdict(bt.summarize(thin))[0] == "A"
    with patch(bt, RULE_MARGIN=0.0):
        assert bt.verdict(bt.summarize(thin))[0] == "B"         # 상수를 읽는다
    assert bt.verdict(bt.summarize([_row(3, 110, None)]))[0] == "모름"
    assert bt.verdict({})[0] == "모름"


def test_rule_constants_are_the_committed_values():
    # 판정 규칙은 결과를 보기 전에 정했다 — 결과를 보고 바꾸면 여기서 빨개진다
    assert (bt.B_MIX, bt.CURVE_MATCH_DAYS, bt.BUCKETS, bt.RULE_RANK, bt.RULE_MARGIN, bt.RULE_BUCKETS) == \
        (0.52, 1.0, ((0, 7), (8, 21), (22, 10_000)), 200, 0.10, 2)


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
    sys.exit(main())
