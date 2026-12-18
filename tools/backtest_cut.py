"""예상 컷 되짚기(12-06 산출 기준 대조 ④ · 이 PC 전용 · 배포판 밖) — 끝난 시즌마다 그날까지의 자료만으로 두 방식의 시즌 말 컷을 내고
실제 최종 컷과 견줍니다. rank.db·fifa.db 는 읽기만 하고 넥슨 요청은 없습니다.

| 방식 | 계산 |
|---|---|
| A (지금 앱) | 지난 시즌 최종 컷 하나를 시즌 길이가 비슷할수록 크게 뽑고 그날 컷보다 낮지 않게 올린다 · `predict.season_weights`·`_monotone`·`cut_summary` 를 그대로 부른다 · 경로 수와 씨앗도 앱과 같다 |
| B (기준 방식) | 지난 시즌 최종 컷의 길이 가중 평균 × `B_MIX` + (그날 컷 + 바로 앞 시즌이 같은 남은 날부터 끝까지 오른 폭) × (1 − `B_MIX`) |

- 남은 날은 두 방식 모두 실제 끝 날로 셉니다(끝 날 추정 오차는 이 측정 밖).
- 지난 시즌은 그 시즌보다 앞서 끝난 시즌 가운데 최근 `PREDICT_FETCH_SEASONS` 개(앱이 받아 두는 수)입니다.
- B 의 곡선은 바로 앞 시즌에 남은 날이 `CURVE_MATCH_DAYS` 안으로 같은 기록이 있을 때만 냅니다. 없으면 그 점은 B 를 안 내고, 두 방식 비교에서도 뺍니다.
- 판정 규칙(`RULE_*`)은 12-18 결과를 보기 전에 정해 커밋했습니다. 결과를 보고 바꾸지 않습니다.

    python tools/backtest_cut.py            # 끝난 시즌 전부 · 결과는 DATA_DIR/measure/backtest_cut.json
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import predict  # noqa: E402

B_MIX = 0.52                  # 평균 쪽 몫(기준 방식 대조표 B3 의 52:48)
CURVE_MATCH_DAYS = 1.0        # 앞 시즌에서 남은 날이 이만큼 안으로 같은 기록을 곡선 기준으로 쓴다
BUCKETS = ((0, 7), (8, 21), (22, 10_000))   # 남은 날 구간(정수로 내림한 날)
RULE_RANK = 200               # 판정은 200위 컷으로
RULE_MARGIN = 0.10            # B 의 전체 평균 오차가 A 보다 이 비율 넘게 작고
RULE_BUCKETS = 2              # 구간 가운데 이만큼 이상에서도 작아야 B 로 바꾸는 단계를 뗀다
OUT_NAME = "backtest_cut.json"


def load_paths(rank_conn: sqlite3.Connection, ranks) -> list[tuple[datetime, dict[int, float]]]:
    """스냅숏마다 (찍은 시각, {순위: 컷}) — 시각 순."""
    q = ",".join("?" * len(ranks))
    rows: dict[int, tuple[datetime, dict]] = {}
    for sid, at, rank, elo in rank_conn.execute(
            f"SELECT s.id, s.taken_at, c.rank, c.elo FROM snapshots s JOIN cut_elo c ON c.snapshot_id = s.id"
            f" WHERE c.rank IN ({q}) ORDER BY s.taken_at", tuple(ranks)):
        rows.setdefault(sid, (datetime.fromisoformat(at), {}))[1][rank] = elo
    return sorted(rows.values(), key=lambda r: r[0])


def left_days(season, at: datetime) -> float:
    return (season.end_at - at).total_seconds() / 86400


def past_for(season, seasons: list, finals: dict[int, dict]) -> list[tuple[int, dict]]:
    """그 시즌보다 앞서 끝난 시즌의 (길이, 최종 컷) — 최근 PREDICT_FETCH_SEASONS 개, 최근 것부터(앱과 같은 순서)."""
    ended = sorted((s for s in seasons if s.end <= season.start and s.no in finals), key=lambda s: s.no, reverse=True)
    return [((s.end - s.start).days, finals[s.no]) for s in ended[:config.PREDICT_FETCH_SEASONS]]


def method_a(now_cuts: dict, past: list, path_len: int, targets, rng: random.Random,
             n: int = config.PREDICT_RUNS) -> dict[int, tuple]:
    """앱 `simulate` 의 최종 컷 뽑기만 — 경로마다 지난 시즌 하나 → 지금 컷과 max → 순서 맞춤. {순위: (중앙값, 10%, 90%)}."""
    lens = [L for L, _c in past]
    w = predict.season_weights(lens, path_len)
    got = {t: [] for t in targets}
    for _ in range(n):
        _L, raw = rng.choices(past, weights=w)[0]
        cuts = predict._monotone({r: max(e, now_cuts.get(r, float("-inf"))) for r, e in raw.items()})
        for t in targets:
            if t in cuts:
                got[t].append(cuts[t])
    return {t: predict.cut_summary(v) for t, v in got.items() if v}


def curve_rise(prev_path: list, prev_season, prev_final: dict, left: float, rank: int) -> float | None:
    """앞 시즌에서 남은 날이 `left` 에 가장 가까운 기록부터 끝까지 오른 폭 — CURVE_MATCH_DAYS 밖이면 None."""
    best = None
    for at, cuts in prev_path:
        if rank not in cuts:
            continue
        gap = abs(left_days(prev_season, at) - left)
        if gap <= CURVE_MATCH_DAYS and (best is None or gap < best[0]):
            best = (gap, cuts[rank])
    return None if best is None or rank not in prev_final else prev_final[rank] - best[1]


def method_b(now_cut: float, past: list, path_len: int, rise: float | None, rank: int) -> float | None:
    vals = [(w, c[rank]) for w, (_L, c) in zip(predict.season_weights([L for L, _c in past], path_len), past) if rank in c]
    if rise is None or not vals:
        return None
    mean = sum(w * v for w, v in vals) / sum(w for w, _v in vals)
    return B_MIX * mean + (1 - B_MIX) * (now_cut + rise)


def backtest(seasons: list, paths: list, finals: dict[int, dict], targets=config.PREDICT_TARGETS) -> list[dict]:
    """끝난 시즌(최종 컷이 있고 도중 기록이 있는 시즌)의 기록마다 한 줄."""
    by_no = {s.no: s for s in seasons}
    out = []
    for s in sorted(seasons, key=lambda s: s.no):
        if s.no not in finals:
            continue
        mine = [(at, c) for at, c in paths if s.contains(at)]
        past = past_for(s, seasons, finals)
        if not mine or len(past) < config.PREDICT_MIN_SEASONS:
            continue
        prev = by_no.get(s.no - 1)
        prev_path = [(at, c) for at, c in paths if prev and prev.contains(at)]
        path_len = (s.end - s.start).days
        for at, now_cuts in mine:
            left = left_days(s, at)
            a = method_a(now_cuts, past, path_len, targets, random.Random(config.PREDICT_SEED))
            for t in targets:
                if t not in now_cuts or t not in finals[s.no] or t not in a:
                    continue
                rise = curve_rise(prev_path, prev, finals.get(prev.no, {}), left, t) if prev else None
                b = method_b(now_cuts[t], past, path_len, rise, t)
                med, lo, hi = a[t]
                out.append({"season": s.no, "at": at.isoformat(timespec="seconds"), "left": round(left, 2), "rank": t,
                            "now": now_cuts[t], "final": finals[s.no][t], "a": med, "a_lo": lo, "a_hi": hi, "b": b})
    return out


def _bucket(left: float):
    d = int(left)
    for lo, hi in BUCKETS:
        if lo <= d <= hi:
            return (lo, hi)
    return None


def _mae(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def summarize(rows: list[dict]) -> dict:
    """순위마다: A 전체 오차·범위 적중 · A·B 를 둘 다 낸 점의 오차(전체 · 구간별)."""
    res = {}
    for t in sorted({r["rank"] for r in rows}):
        rs = [r for r in rows if r["rank"] == t]
        both = [r for r in rs if r["b"] is not None]
        part = {}
        for b in BUCKETS:
            inb = [r for r in both if _bucket(r["left"]) == b]
            part[f"{b[0]}~{b[1]}" if b[1] < 10_000 else f"{b[0]}~"] = {
                "n": len(inb), "a": _mae([abs(r["a"] - r["final"]) for r in inb]),
                "b": _mae([abs(r["b"] - r["final"]) for r in inb])}
        res[t] = {"n": len(rs), "a_all": _mae([abs(r["a"] - r["final"]) for r in rs]),
                  "a_cover": (sum(r["a_lo"] <= r["final"] <= r["a_hi"] for r in rs) / len(rs)) if rs else None,
                  "both_n": len(both), "a_both": _mae([abs(r["a"] - r["final"]) for r in both]),
                  "b_both": _mae([abs(r["b"] - r["final"]) for r in both]),
                  "b_err": sorted(abs(r["b"] - r["final"]) for r in both), "buckets": part,
                  "seasons": sorted({r["season"] for r in rs})}
    return res


def verdict(summary: dict) -> tuple[str, str]:
    """("B"|"A"|"모름", 까닭) — 규칙은 RULE_* 그대로."""
    s = summary.get(RULE_RANK)
    if not s or not s["both_n"] or s["a_both"] is None or s["b_both"] is None:
        return "모름", "두 방식을 같이 낸 점이 없습니다"
    better = sum(1 for v in s["buckets"].values() if v["n"] and v["b"] is not None and v["a"] is not None and v["b"] < v["a"])
    if s["b_both"] < s["a_both"] * (1 - RULE_MARGIN) and better >= RULE_BUCKETS:
        return "B", f"B 오차 {s['b_both']:.1f} < A {s['a_both']:.1f} × {1 - RULE_MARGIN:.2f} · 구간 {better}개에서 작음"
    return "A", f"B 오차 {s['b_both']:.1f} · A {s['a_both']:.1f} · B 가 작은 구간 {better}개(규칙: {RULE_MARGIN:.0%} 넘게 · {RULE_BUCKETS}개 이상)"


def _fmt(v) -> str:
    return "-" if v is None else f"{v:.1f}"


def report(summary: dict, rows: list[dict]) -> list[str]:
    lines = []
    for t, s in summary.items():
        lines.append(f"{t}위 컷 · 시즌 {s['seasons']} · 기록 {s['n']}점")
        lines.append(f"  A 전체 평균 오차 {_fmt(s['a_all'])} · 80% 범위 적중 {_fmt(None if s['a_cover'] is None else s['a_cover'] * 100)}%")
        lines.append(f"  둘 다 낸 {s['both_n']}점: A {_fmt(s['a_both'])} · B {_fmt(s['b_both'])}")
        for k, v in s["buckets"].items():
            lines.append(f"    남은 {k}일: {v['n']}점 · A {_fmt(v['a'])} · B {_fmt(v['b'])}")
        if s["b_err"]:
            e = s["b_err"]
            lines.append(f"  B 오차 80% 선 {e[min(len(e) - 1, int(0.8 * len(e)))]:.1f}(B 를 쓰면 범위 폭의 재료)")
    v, why = verdict(summary)
    lines.append(f"판정({RULE_RANK}위): {v} — {why}")
    return lines


def main() -> int:
    import store
    fifa = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    fifa.row_factory = sqlite3.Row
    rank = sqlite3.connect(f"file:{os.path.join(config.DATA_DIR, 'rank.db')}?mode=ro", uri=True)
    rank.row_factory = sqlite3.Row
    try:
        import rankcollect
        seasons = store.load_seasons(fifa)
        finals = rankcollect.season_cuts(rank)
        paths = load_paths(rank, config.PREDICT_TARGETS)
    finally:
        fifa.close()
        rank.close()
    rows = backtest(seasons, paths, finals)
    if not rows:
        print("[FAIL] 되짚을 시즌이 없습니다(최종 컷과 도중 기록이 같이 있는 시즌이 없음)")
        return 1
    summary = summarize(rows)
    for line in report(summary, rows):
        print(line)
    out = os.path.join(config.DATA_DIR, "measure")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, OUT_NAME), "w", encoding="utf-8") as f:
        json.dump({"made_at": datetime.now().isoformat(timespec="seconds"), "verdict": verdict(summary),
                   "summary": {str(k): v for k, v in summary.items()}, "rows": rows}, f, ensure_ascii=False, indent=1)
    print(f"[OK] {os.path.join(out, OUT_NAME)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
