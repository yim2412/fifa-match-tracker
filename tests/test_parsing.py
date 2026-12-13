"""파싱·집계 회귀 테스트 — 실제 넥슨 응답 픽스처로 골든값을 고정한다.

넥슨이 필드를 바꾸거나(오픈API는 공식 문서가 JS 렌더라 자동 대조가 안 된다)
파싱·집계 로직을 잘못 건드리면 여기서 값이 어긋나 바로 잡힌다. API 응답
파싱은 회귀가 잘 어울리는 영역이라(CLAUDE.md "나중에" 항목), 실응답을 받은
지금 도입했다.

픽스처는 tests/fixtures/ 의 매치 상세 JSON 4개 + manifest.json(기준 ouid).
네트워크 없이 즉시 돈다. pytest 없이도 `python tests/test_parsing.py` 로 실행.

**픽스처의 식별자는 익명화되어 있다.** 실제 응답을 받아 만들되 ouid·구단주명·matchId·
경기 날짜는 가짜 값으로 바꿨다. 이 저장소는 공개이고, 그 넷은 넥슨 API 로 실제 계정을
되짚을 수 있는 값이다(matchId 하나만 있어도 조회하면 참가자가 그대로 나온다).
반대로 골·점유율·슛 좌표·선수ID 는 **원본 그대로**다 — 회귀 테스트의 의미가 거기 있다.

픽스처를 새로 받으면 같은 방식으로 익명화한 뒤 커밋할 것:
  ouid → 000…0001~0005 · 구단주명 → 테스트구단주/상대구단주N
  matchId → aaa…0001~0004 (파일명도 함께) · matchDate → 순서만 보존한 가짜 날짜

포함된 4경기(다양성 확보): 4:3 승 · 1:1 무 · 1:2 패 · 0:5 "오류"(중단).
"오류" 경기는 승/무/패 문자열이 아니라, 그런 경기를 오집계하지 않는지까지 본다.
"""
from __future__ import annotations

import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import watchdog  # noqa: E402 — 109 J8 · config 보다 먼저(FIFA_NO_CRED)
import config
import models
from models import parse_match
import ranker
import seasons as sn
import stats as st
import xg_grid
import xgmodel

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _load():
    man = json.load(open(os.path.join(_DIR, "manifest.json"), encoding="utf-8"))
    ouid = man["ouid"]
    details = [json.load(open(os.path.join(_DIR, m + ".json"), encoding="utf-8"))
               for m in man["match_ids"]]
    return ouid, man["match_ids"], details


def test_parse_match():
    ouid, mids, details = _load()
    by_id = {d["matchId"]: d for d in details}
    expect = {
        "aaaaaaaaaaaaaaaaaaaa0001": (1, 2, "패", 46, 2),
        "aaaaaaaaaaaaaaaaaaaa0002": (4, 3, "승", 53, 8),
        "aaaaaaaaaaaaaaaaaaaa0003": (1, 1, "무", 58, 7),
        "aaaaaaaaaaaaaaaaaaaa0004": (0, 5, "패", 0, 0),    # 내 "오류" + 상대 몰수승 = 몰수패(108 U1)
    }
    for mid, (gf, ga, res, poss, shoot) in expect.items():
        ms = models.parse_match(by_id[mid], ouid)
        assert ms.my_goals == gf, (mid, "my_goals", ms.my_goals)
        assert ms.opp_goals == ga, (mid, "opp_goals", ms.opp_goals)
        assert res in ms.result, (mid, "result", ms.result)
        assert ms.possession == poss, (mid, "possession", ms.possession)
        assert ms.shoot_total == shoot, (mid, "shoot_total", ms.shoot_total)


def test_summarize():
    ouid, _, details = _load()
    s = models.summarize([models.parse_match(d, ouid) for d in details])
    # 0004 는 내 쪽 "오류" + 상대 몰수승 = 몰수패(108 U1) — 패로 세고 0:5 도 득실 합계에(U7).
    # 내 선수 기록이 빈 판이라 경기당 평균에서는 뺀다(U4) — 평균 득점 6/3 · 평균 실점 6/3(빼지 않으면 6/4 · 11/4).
    assert (s.total, s.win, s.draw, s.lose) == (4, 1, 1, 2), \
        (s.total, s.win, s.draw, s.lose)
    assert (s.goals_for, s.goals_against) == (6, 11), (s.goals_for, s.goals_against)
    assert (s.blank, s.avg_goals_for, s.avg_goals_against) == (1, 2.0, 2.0), (s.blank, s.avg_goals_for, s.avg_goals_against)
    assert round(s.avg_possession, 3) == round((46 + 53 + 58) / 3, 3), s.avg_possession


def test_team_rating_excludes_bench_80():
    """넥슨 averageRating 은 벤치까지 18 로 나눈 값(실측 62,831줄 전부) — 경기 평점은 뛴 선수 평균이어야 한다."""
    def side(rate, played=11, avg=None, result="승"):
        pl = [{"status": {"spRating": rate if i < played else 0}} for i in range(18)]
        return {"ouid": "me", "nickname": "나", "player": pl,
                "matchDetail": {"matchResult": result, "averageRating": rate * played / 18 if avg is None else avg}}
    raw = side(6.0)
    assert abs(raw["matchDetail"]["averageRating"] - 3.667) < 0.01, "입력이 넥슨 꼴이 아니다 — 아래 비교가 비었다"
    assert models.team_rating(raw) == 6.0
    assert models.team_rating(side(7.0, played=13)) == 7.0, "교체로 뛴 선수도 분모에"
    assert models.team_rating({"matchDetail": {"averageRating": 6.5}}) == 6.5, "player 가 빠진 응답"
    assert models.team_rating({"matchDetail": {"averageRating": None}}) == 0.0
    assert models.team_rating({}) == 0.0
    # 배선 — 한 경기 요약 · 상세 줄 · 구단주 비교 표본
    assert models.parse_match({"matchInfo": [raw]}, "me").rating == 6.0
    other = {**side(8.0), "ouid": "opp"}
    line = next(ln for ln in st.match_versus({"matchInfo": [raw, other]}, "me") if ln.name == "평균 평점")
    assert (line.mine, line.opp) == (6.0, 8.0), line
    assert st._per_match([{"matchInfo": [raw, other]}], "me")["평균 평점"] == [6.0]
    # 평점 없는 판(몰수)은 평균을 끌어내리지 않는다 — 전체로 나누면 3.0 이다
    forfeit = {"ouid": "me", "nickname": "나", "matchDetail": {"matchResult": "몰수패"}}
    assert st._per_match([{"matchInfo": [forfeit, other]}], "me")["평균 평점"] == []
    games = [models.parse_match({"matchInfo": [x, other]}, "me") for x in (raw, forfeit)]   # 상대가 없으면 빈 판(108 J1)
    s = models.summarize(games)
    assert s.total == 2 and s.avg_rating == 6.0, (s.total, s.avg_rating)
    assert models.summarize(games[1:]).avg_rating == 0.0


def test_shot_map():
    ouid, _, details = _load()
    sm = st.shot_map(details, ouid, mine=True)
    assert (sm.total, sm.goals, sm.on_target, sm.off_target) == (17, 6, 8, 3), \
        (sm.total, sm.goals, sm.on_target, sm.off_target)
    # 골 수는 매치 요약(goalTotal)과도 일치해야 한다.
    goals_from_summary = sum(models.parse_match(d, ouid).my_goals for d in details)
    assert sm.goals == goals_from_summary, (sm.goals, goals_from_summary)


def test_clutch_summary():
    ouid, _, details = _load()
    cs = st.clutch_summary(details, ouid)
    assert cs.first_scored == [1, 1, 1], cs.first_scored
    assert cs.first_conceded == [0, 0, 0], cs.first_conceded  # "오류"는 승/무/패 아님
    assert (cs.comeback_win, cs.comeback_lose, cs.goalless) == (0, 1, 0), \
        (cs.comeback_win, cs.comeback_lose, cs.goalless)


def test_team_profile():
    # 손계산: 승·무·패 3경기("오류" 제외). 슈팅 2+8+7=17 vs 6+7+3=16, 골 6 vs 6,
    # 점유 46+53+58, 태클 성공 5+3+3/7+4+7 vs 8+9+3/12+11+8 — 비율은 합의 비율.
    ouid, _, details = _load()
    p = st.team_profile(details, ouid)
    assert p.games == 3, p.games
    got = {a.name: (round(a.mine, 2), round(a.opp, 2)) for a in p.axes}
    assert got["슈팅"] == (5.67, 5.33), got["슈팅"]
    assert got["득점"] == (2.0, 2.0), got["득점"]
    assert got["점유율"] == (52.33, 47.67), got["점유율"]
    assert got["태클 성공률"] == (61.11, 64.52), got["태클 성공률"]
    assert [a.name for a in p.axes] == [n for n, _ in st.PROFILE_AXES]
    assert next(a for a in p.axes if a.name == "득점").share == 0.5
    empty = st.team_profile([], ouid)
    assert empty.games == 0 and empty.axes == []


def test_versus_profile():
    # 65 M1 대시보드 "나와 상대" — 손계산(승·무·패 3경기 · 0004 는 오류): 유효슛 결정력 골 6÷유효 14 · 패스 345÷379 vs
    # 268÷309 · 긴 패스 비중 = (긴 + 스루) 92÷379 vs 83÷309 · 드리블 308÷3 vs 234÷3 · 태클 61.11 vs 64.52(−3.41%p → 벌어진 곳)
    ouid, _, details = _load()
    p = st.versus_profile(details, ouid)
    got = {ln.name: (round(ln.mine, 2), round(ln.opp, 2)) for ln in p.lines}
    assert p.games == 3 and [ln.name for ln in p.lines] == [r[0] for r in st.VERSUS_ROWS], (p.games, got)
    assert got == {"점유율": (52.33, 47.67), "경기당 슛": (5.67, 5.33), "유효슛 결정력": (42.86, 42.86),
                   "패스 성공률": (91.03, 86.73), "긴 패스 비중": (24.27, 26.86), "경기당 드리블": (102.67, 78.0),
                   "태클 성공률": (61.11, 64.52)}, got
    assert [ln.name for ln in p.gaps] == ["태클 성공률"], [ln.name for ln in p.gaps]
    # 몰수는 뺀다 — 막지 않았으면 3경기 그대로였다(먼저 단언) · 정상 경기 하나를 몰수승으로 바꾸면 2경기
    forfeit = copy.deepcopy(details)
    me, _opp = st._me_opp(forfeit[0], ouid)
    assert st.end_kind(me, _opp) == "정상"
    me.setdefault("matchDetail", {})["matchEndType"] = st.END_FORFEIT_WIN
    assert st.versus_profile(forfeit, ouid).games == 2
    assert st.versus_profile([], ouid).lines == []
    # 문턱 — 비율 줄은 %p, 횟수 줄은 상대 대비 비율 · 좋고 나쁨이 없는 줄(None)은 벌어진 곳이 아니다
    pp, rel = config.VERSUS_GAP_PCTP, config.VERSUS_GAP_REL
    assert st.VersusLine("a", "%", True, 50 - pp, 50).gap and not st.VersusLine("a", "%", True, 50 - pp + 0.01, 50).gap
    assert st.VersusLine("a", "%", False, 50 + pp, 50).gap, "작을수록 좋은 줄의 방향"
    assert st.VersusLine("a", "회", True, 10 * (1 - rel), 10).gap and not st.VersusLine("a", "회", True, 9.5, 10).gap
    assert not st.VersusLine("a", "%", None, 0, 90).gap and not st.VersusLine("a", "회", True, 0, 0).gap


def _detail_game(mid, opp_nick="가", me=None, opp=None):
    return {"matchId": mid, "matchInfo": [dict({"ouid": "me", "nickname": "나"}, **(me or {})),
                                          dict({"ouid": "op", "nickname": opp_nick}, **(opp or {}))]}


def test_match_detail_stats():
    # 65 M3 경기 상세 창 — 손으로 지은 한 경기
    me = {"shoot": {"shootTotal": 5, "effectiveShootTotal": 3},
          "pass": {"passTry": 100, "passSuccess": 80},
          "matchDetail": {"dribble": 12},
          "shootDetail": [{"result": 3, "goalTime": (1 << 24) + 600, "spId": 11},    # 후반 10분 = 55분
                          {"result": 1, "goalTime": 30, "spId": 11},                 # 골 아님
                          {"result": 3, "goalTime": (2 << 24) + 120, "spId": 12}],   # 연장 전반 2분 = 92분
          "player": [{"spId": 11, "status": {"spRating": 8.0}}, {"spId": 12, "status": {"spRating": 0}}]}
    opp = {"shoot": {"shootTotal": 4, "effectiveShootTotal": 1},
           "pass": {"passTry": 50, "passSuccess": 40},
           "shootDetail": [{"result": 3, "goalTime": 750, "spId": 21}],                # 전반 12.5분
           "player": [{"spId": 21, "status": {"spRating": 8.0}}, {"spId": 22, "status": {"spRating": 7.5}}]}
    d = _detail_game("m", me=me, opp=opp)
    got = {ln.name: (ln.mine, ln.opp) for ln in st.match_versus(d, "me")}
    # 양쪽 다 없는 줄(파울·점유율 …)은 빠진다 · 한쪽만 있으면(드리블) 다른 쪽 0 · 성공률은 % · 순서는 표 그대로
    assert got == {"슈팅": (5, 4), "유효 슈팅": (3, 1), "패스 시도": (100, 50), "패스 성공률": (80.0, 80.0),
                   "드리블": (12, 0)}, got
    assert list(got) == [r[0] for r in st.MATCH_VERSUS_ROWS if r[0] in got]
    assert st.match_versus(d, "없음") == []
    goals = st.match_goals(d, "me")
    assert [(g.minute, g.mine, g.sp_id) for g in goals] == [(12.5, False, 21), (55.0, True, 11), (92.0, True, 12)], goals
    # MVP — 같은 평점이면 내 쪽 · 평점 0 은 안 센다 · 상대가 더 높으면 상대
    assert st.match_mvp(d, "me") == (True, 11, 8.0)
    opp["player"][1]["status"]["spRating"] = 9.1
    assert st.match_mvp(d, "me") == (False, 22, 9.1)
    assert st.match_mvp(_detail_game("z"), "me") is None
    # 그 상대와의 가장 최근 경기 — 목록은 최신순 · 내가 없는 경기는 건너뛴다
    new, old, other = _detail_game("new"), _detail_game("old"), _detail_game("other", "나라")
    stray = {"matchId": "x", "matchInfo": [{"ouid": "a", "nickname": "가"}, {"ouid": "b", "nickname": "가"}]}
    assert st.latest_match_with([stray, other, new, old], "me", "가") is new
    assert st.latest_match_with([new], "me", "다") is None


def test_match_shots_88():
    """88 P1~P3 — match_shots: 양쪽 슛을 시간 순으로 · 골 수 = match_goals · xG 합 = shot_map(같은 거르기·같은 식)."""
    ouid, _, details = _load()
    total = 0
    for d in details:
        shots = st.match_shots(d, ouid)
        total += len(shots)
        assert [s.minute for s in shots] == sorted(s.minute for s in shots), "시간 순이 아니다"
        goals = st.match_goals(d, ouid)
        assert [(s.minute, s.mine, s.sp_id) for s in shots if s.result == st.SHOT_GOAL] \
            == [(g.minute, g.mine, g.sp_id) for g in goals], "골 수·시각이 match_goals 와 다르다"
        for mine in (True, False):
            sm = st.shot_map([d], ouid, mine=mine)
            mine_shots = [s for s in shots if s.mine == mine]
            assert len(mine_shots) == sm.total, (mine, len(mine_shots), sm.total)
            assert abs(sum(s.xg for s in mine_shots) - sm.xg) < 1e-9, (mine, sm.xg)
            assert sorted((s.x, s.y, s.result) for s in mine_shots) == sorted((s.x, s.y, s.result) for s in sm.shots)
    assert total >= 40, total   # 픽스처 4경기 슛 40개(재지 않고 비어 있으면 위 단언이 다 빈다)
    # 손으로 지은 경기 — 섞인 순서·망가진 슛 거르기·연장 분·골대
    me = {"shootDetail": [{"x": 0.9, "y": 0.5, "result": 1, "goalTime": (2 << 24) + 60, "spId": 5, "hitPost": True},   # 91분
                          {"x": 0.9, "y": 0.5, "result": 3, "goalTime": 600, "spId": 6},                              # 10분
                          {"x": "?", "y": 0.5, "result": 3, "goalTime": 5},                                           # 좌표 이상 — 뺀다
                          {"x": 0.8, "y": 0.5, "result": 9, "goalTime": 5}]}                                          # result 이상 — 뺀다
    opp = {"shootDetail": [{"x": 0.7, "y": 0.4, "result": 2, "goalTime": 300, "spId": 21}]}                           # 5분
    got = st.match_shots(_detail_game("m", me=me, opp=opp), "me")
    assert [(s.minute, s.mine, s.result, s.sp_id, s.hit_post) for s in got] \
        == [(5.0, False, 2, 21, False), (10.0, True, 3, 6, False), (91.0, True, 1, 5, True)], got
    assert all(s.xg > 0 for s in got)
    assert st.match_shots(_detail_game("z"), "없음") == []


def test_shot_bins_144():
    """144 8·9 — 칸 매기기 shot_bin: 구간마다 정규 길이에 가둔다(전반 추가시간 ≠ 후반 첫 칸 · 후반 추가시간 ≠ 연장 첫 칸 ·
    연장 전·후반 각각) · 기세 칸 · 15분 막대는 goal_minute_buckets 와 같은 칸(연장 경기 포함)."""
    b = st.shot_bin
    # 막지 않았다면: 분(minute)으로 매기면 전반 47분 슛이 45~50 칸(9)에, 후반 92분 슛이 90~95 칸(18)에 간다
    assert int(47 // 5) == 9 and int(92 // 5) == 18
    assert [b(0, 0, 5), b(0, 299, 5), b(0, 300, 5), b(0, 47 * 60, 5)] == [0, 0, 1, 8]   # 전반 47분 = 전반 마지막 칸
    assert [b(1, 0, 5), b(1, 44 * 60 + 59, 5), b(1, 47 * 60, 5)] == [9, 17, 17]           # 후반 92분 = 후반 마지막 칸
    assert [b(2, 0, 5), b(2, 17 * 60, 5), b(3, 0, 5), b(3, 20 * 60, 5)] == [18, 20, 21, 23]   # 연장 전·후반 각각 15분
    assert b(9, 10, 5) == 21 and b(0, -5, 5) == 0                                          # 이상한 코드·음수 초
    assert [b(0, 47 * 60, 15), b(1, 0, 15), b(1, 47 * 60, 15), b(2, 10, 15), b(3, 10, 15)] == [2, 3, 5, 6, 7]
    assert st.momentum_ticks(5, False) == [(0, "0'"), (9, "45'"), (18, "90'")]
    assert st.momentum_ticks(5, True) == [(0, "0'"), (9, "45'"), (18, "90'"), (21, "105'"), (24, "120'")]

    def shot(period, sec, mine, result=3, xg=0.25):
        return st.TimedShot(0.0, mine, result, xg, 0.9, 0.5, None, False, period, sec)
    shots = [shot(0, 47 * 60, True), shot(1, 0, False, 1, 0.1), shot(1, 47 * 60, True, 1, 0.4), shot(0, 60, False, 2, 0.3)]
    m = st.momentum_bins(shots, False, 5)
    assert len(m) == 18 and m[0].label == "0~5" and m[8].label == "40~45" and m[9].label == "45~50" and m[17].label == "85~90"
    assert (m[8].xg_for, m[8].goals_for, m[8].shots_for) == (0.25, 1, 1), m[8]
    assert (m[9].xg_against, m[9].shots_against, m[9].goals_against) == (0.1, 1, 0), m[9]
    assert m[17].xg_for == 0.4 and abs(m[0].diff + 0.3) < 1e-9, (m[17], m[0])
    assert abs(sum(x.diff for x in m) - (0.25 + 0.4 - 0.1 - 0.3)) < 1e-9
    two = st.momentum_bins([shot(0, 10, True, xg=0.2), shot(0, 20, True, xg=0.3), shot(0, 30, False, xg=0.1),
                            shot(0, 40, False, xg=0.15)], False, 5)[0]   # 한 칸에 슛 둘씩 — 더해야 한다
    assert abs(two.xg_for - 0.5) < 1e-9 and abs(two.xg_against - 0.25) < 1e-9 and (two.shots_for, two.shots_against) == (2, 2)
    m2 = st.momentum_bins(shots + [shot(3, 14 * 60, True)], True, 5)
    assert len(m2) == 24 and m2[18].label == "90~95" and m2[23].label == "115~120" and m2[23].xg_for == 0.25
    assert len(st.momentum_bins([shot(2, 0, True)], False, 5)) == 18   # 연장 아님인데 연장 슛 — 버리지 않고 마지막 칸
    assert st.momentum_bins([shot(2, 0, True)], False, 5)[-1].shots_for == 1
    p = st.period_bins(shots, False)
    assert [x.label for x in p] == ["0~15", "15~30", "30~45", "45~60", "60~75", "75~90"]
    assert (p[2].shots_for, p[3].shots_against, p[5].shots_for, p[0].shots_against) == (1, 1, 1, 1)
    p2 = st.period_bins(shots + [shot(2, 60, True), shot(3, 60, False)], True)
    assert p2[-1].label == "연장" and (p2[-1].shots_for, p2[-1].shots_against) == (1, 1) and len(p2) == 7

    # 같은 경기를 두 함수에 — 골이 같은 칸(연장 경기 · 전반·후반 추가시간 포함)
    gt = lambda q, s: (q << 24) + s   # noqa: E731
    me = {"shootDetail": [{"x": 0.9, "y": 0.5, "result": 3, "goalTime": gt(0, 47 * 60)},
                          {"x": 0.9, "y": 0.5, "result": 3, "goalTime": gt(1, 46 * 60)},
                          {"x": 0.9, "y": 0.5, "result": 3, "goalTime": gt(3, 200)}]}
    opp = {"shootDetail": [{"x": 0.9, "y": 0.5, "result": 3, "goalTime": gt(1, 10)},
                           {"x": 0.9, "y": 0.5, "result": 3, "goalTime": gt(2, 20 * 60)}]}
    d = _detail_game("m", me=me, opp=opp)
    for side in (d["matchInfo"]):
        side["player"] = [{"spId": 1, "status": {"shoot": 1}}]
    want = {x.label: (x.scored, x.conceded) for x in st.goal_minute_buckets([d], "me")}
    got = {x.label: (x.goals_for, x.goals_against) for x in st.period_bins(st.match_shots(d, "me"), st.went_to_extra(d))}
    assert want == got and got["연장"] == (1, 1) and got["30~45"] == (1, 0) and got["75~90"] == (1, 0), (want, got)


def test_pass_ring_144():
    """144 10 — 패스 테두리 판정: 문턱은 config 값(경계값은 위 단계) · 시도가 적거나 0 이면 없음 · 값이 이상해도 안 죽는다."""
    import config
    def ring(ok, tries):
        return st.pass_ring({"status": {"passSuccess": ok, "passTry": tries}})
    assert config.PASS_RING_BAD < config.PASS_RING_GOOD and config.PASS_RING_MIN_TRIES >= 2
    assert ring(9, 10) == ("good", 9, 10) and ring(18, 20) == ("good", 18, 20)   # 90% 정확히는 초록
    assert ring(17, 20)[0] == "mid" and ring(15, 20)[0] == "mid" and ring(14, 20)[0] == "bad"   # 75% 정확히는 회색
    n = config.PASS_RING_MIN_TRIES
    assert ring(0, n)[0] == "bad" and ring(0, n - 1) == ("", 0, n - 1) and ring(0, 0) == ("", 0, 0)
    assert st.pass_ring({}) == ("", 0, 0) and st.pass_ring({"status": {"passTry": None, "passSuccess": "x"}}) == ("", 0, 0)
    # GK 는 테두리 없음(글은 남는다) — 막지 않았으면 같은 기록이 빨강이다
    low = {"passSuccess": 3, "passTry": 10}
    assert st.pass_ring({"spPosition": 5, "status": low})[0] == "bad"
    assert st.pass_ring({"spPosition": st.GK_POSITION, "status": low}) == ("", 3, 10)
    keep = config.PASS_RING_GOOD, config.PASS_RING_BAD, config.PASS_RING_MIN_TRIES
    try:   # 배선 — 기본값이 아닌 문턱으로 바꾸면 판정이 따라 바뀐다
        config.PASS_RING_GOOD, config.PASS_RING_BAD, config.PASS_RING_MIN_TRIES = 99.0, 10.0, 2
        assert ring(9, 10)[0] == "mid" and ring(0, 2)[0] == "bad" and ring(2, 2)[0] == "good"
        config.PASS_RING_MIN_TRIES = 0   # 문턱을 0 으로 둬도 시도 0 은 0 으로 나누지 않고 테두리 없음
        assert ring(0, 0) == ("", 0, 0) and ring(1, 1)[0] == "good"
    finally:
        config.PASS_RING_GOOD, config.PASS_RING_BAD, config.PASS_RING_MIN_TRIES = keep


def test_form_bars_143():
    """143 4 — 최근 경기 득실 막대 재료: 결과 점과 같은 최근 n 판(오래된 것부터 · 빈 판도 칸으로) · xG 는 shot_map 과
    같은 합 · 표시한 판은 F 로 빠진다."""
    import core_api as core
    ouid, _, details = _load()
    ms = sorted((parse_match(d, ouid) for d in details), key=lambda m: m.match_date, reverse=True)
    # 실픽스처의 가장 최근 판(몰수)은 빈 판이다 — 건너뛰지 않고 칸을 남긴다(점과 같은 판 · 조각 ① 리뷰 [중])
    assert [m.blank for m in ms] == [True, False, False, False], [m.blank for m in ms]
    got = st.form_bars(ms, details, ouid, 3)
    assert [b.match.match_id for b in got] == [m.match_id for m in ms[:3]][::-1], "빈 판을 건너뛰어 결과 점과 판이 어긋났다"
    assert [b.match.match_id for b in got] == [m.match_id for m in core.recent_games(ms, 3)]
    assert got[-1].blank and got[-1].xg_for is None and got[-1].xg_against is None, "빈 판에 xG 를 셌다"
    assert not got[0].blank and got[0].xg_for is not None
    for m in ms:   # 아래는 네 판 모두 빈 판이 아니라고 두고 손으로 하나씩 바꾼다
        m.blank = False
    got = st.form_bars(ms, details, ouid, 3)
    assert [b.match.match_id for b in got] == [m.match_id for m in ms[:3]][::-1], "최근 3판을 오래된 것부터가 아니다"
    by_id = {d["matchId"]: d for d in details}
    for b in got:
        d = by_id[b.match.match_id]
        assert abs(b.xg_for - st.shot_map([d], ouid, mine=True).xg) < 1e-9
        assert abs(b.xg_against - st.shot_map([d], ouid, mine=False).xg) < 1e-9
    assert any(b.xg_for > 0 for b in got) and any(b.xg_against > 0 for b in got), "xG 가 전부 0 — 다른 무엇을 재고 있다"
    # 상세가 없는 판은 xG 없이 막대만
    got = st.form_bars(ms, [d for d in details if d["matchId"] != ms[1].match_id], ouid, 3)
    assert got[1].match.match_id == ms[1].match_id and got[1].xg_for is None and got[1].xg_against is None
    assert not got[1].blank and got[0].xg_for is not None
    # F 감싸개 — 표시한 판은 막대에서도 빠진다(옆 결과 점 recent_games 와 같은 판 · 1회차 [상] 3)
    core.set_excluded([ms[0].match_id])
    try:
        assert [b.match.match_id for b in core.form_bars(ms, details, ouid, 2)] == [ms[2].match_id, ms[1].match_id]
        assert [m.match_id for m in core.recent_games(ms, 2)] == [ms[2].match_id, ms[1].match_id]
    finally:
        core.set_excluded(())


def test_result_breakdown():
    ouid, _, details = _load()
    rb = st.result_breakdown(details, ouid)
    assert rb.normal == [0, 1, 1], rb.normal
    assert rb.extra == [1, 0, 0], rb.extra          # 4:3 은 연장까지 간 경기
    assert rb.shootout == [0, 0, 0], rb.shootout
    # 0004 는 내 쪽 matchEndType 4("오류") + 상대 1(몰수승) — 실제로는 몰수패. 1.2.1 전엔 결과 문자열을 봐서 0 이었다.
    assert rb.forfeit == [0, 0, 1], rb.forfeit


def test_shootout_keepers():
    # 65 M6 — 손으로 지은 경기: 승부차기 넷(같은 GK 셋 · 다른 GK 하나) + 승부차기 아님 + 몰수 + GK 없음 + 결과 오류
    def game(mid, res, gk=900, so=(5, 4), my_end=0, opp_end=0):
        players = [{"spId": 7, "spPosition": 25}] + ([{"spId": gk, "spPosition": 0}] if gk else []) \
            + [{"spId": 901, "spPosition": 28}]   # 교체 명단의 골키퍼는 선발이 아니다
        me = {"matchDetail": {"matchResult": res, "matchEndType": my_end}, "shoot": {"shootOutScore": so[0]}}
        opp = {"matchDetail": {"matchEndType": opp_end}, "shoot": {"shootOutScore": so[1]}, "player": players}
        return _detail_game(mid, me=me, opp=opp)
    details = [game("a", "승"), game("b", "패", so=(3, 4)), game("c", "승", so=(0, 2)),   # 내 점수 0 이어도 승부차기
               game("d", "승", gk=800),
               game("e", "승", so=(0, 0)),                    # 승부차기 아님
               game("f", "승", my_end=1),                      # 몰수승 — 승부차기 점수가 있어도 뺀다
               game("g", "승", gk=None),                        # 상대 선발 GK 가 없다
               game("h", "오류")]
    got = [(k.sp_id, k.win, k.lose) for k in st.shootout_keepers(details, "me")]
    assert got == [(900, 2, 1), (800, 1, 0)], got   # 많이 만난 순
    k = st.shootout_keepers(details, "me")[0]
    assert k.games == 3 and abs(k.win_rate - 200 / 3) < 1e-9, (k.games, k.win_rate)
    # 같은 수면 spId 순 · 내가 없는 경기는 건너뛴다
    tie = [game("x", "승", gk=5), game("y", "패", gk=3), _detail_game("z", me={"ouid": "남"})]
    assert [k.sp_id for k in st.shootout_keepers(tie, "me")] == [3, 5]
    # 같은 경기 묶음을 result_breakdown 도 승부차기로 센다(판정이 같은 기준)
    rb = st.result_breakdown(details[:4], "me")
    assert rb.shootout == [3, 0, 1], rb.shootout


def test_shot_type_counts_matches_shot_map_path():
    # 65 M6 빠른 길 — shot_type_breakdown(shot_map(...)) 과 같은 줄(이름·시도·유효·골·순서). 실응답 픽스처 + 거르기 경계
    ouid, _, details = _load()
    for mine, side in zip((True, False), st.shot_type_counts(details, ouid)):
        want = [(b.label, b.shots, b.on_target, b.goals) for b in st.shot_type_breakdown(st.shot_map(details, ouid, mine))]
        got = [(b.label, b.shots, b.on_target, b.goals) for b in side]
        assert got == want and got, (mine, got, want)
    me = {"shootDetail": [{"x": 0.9, "y": 0.5, "result": 3, "type": 1}, {"x": 0.9, "y": 0.5, "result": 1, "type": 1},
                          {"x": None, "y": 0.5, "result": 3, "type": 1},       # 좌표 없음 — 뺀다
                          {"x": 0.9, "y": 0.5, "result": 9, "type": 3},        # 모르는 결과 — 뺀다
                          {"x": 0.8, "y": 0.4, "result": 2, "type": 3}]}
    d = [_detail_game("s", me=me)]
    got = [(b.label, b.shots, b.on_target, b.goals) for b in st.shot_type_counts(d, "me")[0]]
    want = [(b.label, b.shots, b.on_target, b.goals) for b in st.shot_type_breakdown(st.shot_map(d, "me"))]
    assert got == want == [(st.GOAL_TYPES[1], 2, 2, 1), (st.GOAL_TYPES[3], 1, 0, 0)], (got, want)


def test_shot_summary():
    # 65 M8 슛 맵 오른쪽 패널 — 손으로 지은 경기: 정상 셋 + 몰수 + 오류 + 내가 없는 경기
    def shot(r, x=0.9, y=0.5, t=1):
        return {"x": x, "y": y, "result": r, "type": t}

    def game(mid, res, gf, ga, mine=(), theirs=(), players=None, my_end=0):
        me = {"matchDetail": {"matchResult": res, "matchEndType": my_end}, "shoot": {"goalTotal": gf},
              "shootDetail": list(mine), **({} if players is None else {"player": list(players)})}
        return _detail_game(mid, me=me, opp={"shoot": {"goalTotal": ga}, "shootDetail": list(theirs)})

    def pl(sp, goal=0, assist=0, grade=1, pos=25):
        return {"spId": sp, "spPosition": pos, "spGrade": grade, "status": {"goal": goal, "assist": assist}}
    a = game("a", "승", 3, 1, mine=(shot(3), shot(1, 0.8, 0.4), shot(2, 0.7, 0.3, 3)), theirs=(shot(3),),
             players=(pl(11, goal=2, grade=7), pl(12, assist=1, grade=3), pl(14), pl(13, goal=5, pos=28)))
    b = game("b", "패", 0, 4, mine=(shot(2),), theirs=(shot(3), shot(3, 0.85)), players=(pl(11, assist=1, grade=5),))
    c = game("c", "승", 3, 4)                                     # 최다 득점·실점이 앞 경기와 같다 — 앞(최근)이 남는다
    details = [a, b, c, game("f", "승", 9, 0, mine=(shot(3),) * 9, my_end=1),   # 몰수승 — 뺀다
               game("h", "오류", 0, 0, mine=(shot(3),)), _detail_game("z", me={"ouid": "남"})]
    ss = st.shot_summary(details, "me")
    assert ss.games == 3, ss.games
    m, o = ss.mine, ss.opp
    assert (m.shots, m.on_target, m.goals) == (4, 2, 1), m
    assert (o.shots, o.on_target, o.goals) == (3, 3, 3), o
    kept = [a, b, c]   # 같은 경기만 남긴 shot_map 과 xG 가 같다(같은 식 · 같은 거르기)
    for side, mine in ((m, True), (o, False)):
        sm = st.shot_map(kept, "me", mine=mine)
        assert side.shots == sm.total and abs(side.xg - sm.xg) < 1e-9 and side.xg > 0, (side, sm.total, sm.xg)
    assert ss.best is a and ss.worst is b, (ss.best and ss.best["matchId"], ss.worst and ss.worst["matchId"])
    assert ss.per_game(m.goals) == 1 / 3 and st.ShotSummary().per_game(5) == 0.0
    got = [(s.sp_id, s.goals, s.assists, s.grade, s.games) for s in ss.scorers]
    # 11: 2골 1어시 · 강화는 가장 높은 값(앞 경기 7 · 뒤 경기 5 — 마지막 값이 아니다) · 13 은 교체 명단에 기록 없음(안 뛰었다) · 14 는 골·어시 0 이라 뺀다
    assert got == [(11, 2, 1, 7, 2), (12, 0, 1, 3, 1)], got
    # 같은 합이면 골 많은 쪽 → 경기 많은 쪽 → spId
    tie = [game("t", "승", 1, 0, players=(pl(21, assist=1), pl(22, goal=1), pl(20, goal=1)))]
    assert [s.sp_id for s in st.shot_summary(tie, "me").scorers] == [20, 22, 21]
    assert st.shot_summary([], "me").best is None


def _end_game(my_end, my_res, opp_end=0, opp_res="승"):
    return {"matchId": "e", "matchInfo": [
        {"ouid": "me", "matchDetail": {"matchResult": my_res, "matchEndType": my_end}},
        {"ouid": "op", "matchDetail": {"matchResult": opp_res, "matchEndType": opp_end}}]}


def test_end_kind_reads_both_sides():
    ek = lambda d: st.end_kind(d["matchInfo"][0], d["matchInfo"][1])  # noqa: E731
    assert ek(_end_game(0, "승")) == "정상"
    assert ek(_end_game(1, "승", 2, "패")) == "몰수승"
    assert ek(_end_game(2, "패", 1, "승")) == "몰수패"
    assert ek(_end_game(4, "오류", 1, "승")) == "몰수패"      # 내 쪽은 "오류"로 남는 몰수패
    assert ek(_end_game(4, "오류", 4, "오류")) == "중단"
    assert st.end_kind({"matchDetail": {"matchEndType": 4}}, {}) == "중단"   # 상대 기록 없음
    assert st.end_kind({}, {}) == "정상"


def test_result_breakdown_counts_forfeit_by_end_type():
    # 실DB: 종료 유형 1·2 의 matchResult 는 그냥 "승"·"패"다(2026-10-05). 결과 문자열로 가르면 둘 다 정상 종료로 샌다.
    rb = st.result_breakdown([_end_game(1, "승", 2, "패"), _end_game(2, "패", 1, "승"),
                              _end_game(4, "오류", 4, "오류"), _end_game(0, "승")], "me")
    assert rb.forfeit == [1, 0, 1], rb.forfeit
    assert rb.normal == [1, 0, 0], rb.normal               # 중단(4·4)은 어디에도 안 센다


def test_result_breakdown_counts_error_side_forfeit():
    # 몰수패가 내 쪽 "오류"로 남아도 경기 결과 패널과 승률 분모(summarize)가 같이 패로 센다(108 U1 — 그 전엔 4 대 3).
    ouid, _, details = _load()
    rb = st.result_breakdown(details, ouid)
    panel = sum(rb.normal) + sum(rb.extra) + sum(rb.shootout) + sum(rb.forfeit)
    ms = [models.parse_match(d, ouid) for d in details]
    assert (panel, models.summarize(ms).total) == (4, 4), (panel, models.summarize(ms).total)


def test_discipline_stats_fixture_golden():
    # 손으로 셌다(픽스처 matchDetail · shootDetail[].hitPost). 0004("오류")는 평균에서 빠지고 종료 유형에만 센다.
    ouid, _, details = _load()
    ds = st.discipline_stats(details, ouid)
    assert ds.games == 3, ds.games
    got = {a.name: (round(a.mine, 3), round(a.opp, 3)) for a in ds.axes}
    assert got == {"파울": (1.0, 1.333), "경고": (0.333, 0.0), "퇴장": (0.0, 0.0),
                   "오프사이드": (1.333, 2.333), "코너킥": (1.333, 2.667), "골대": (0.0, 0.333)}, got
    assert dict(ds.end_kinds) == {"정상": 3, "몰수패": 1}, ds.end_kinds
    assert (ds.post_hit, ds.my_red, ds.opp_red) == ([0, 0, 0], [0, 0, 0], [0, 0, 0])


def test_discipline_conditional_rates():
    def g(res, post=0, my_red=0, opp_red=0):
        d = _end_game(0, res, 0, {"승": "패", "패": "승"}.get(res, res))
        d["matchInfo"][0]["matchDetail"]["redCards"] = my_red
        d["matchInfo"][0]["shootDetail"] = [{"hitPost": True}] * post + [{"hitPost": False}]
        d["matchInfo"][1]["matchDetail"]["redCards"] = opp_red
        return d
    ds = st.discipline_stats([g("승", post=2), g("패", my_red=1), g("무", opp_red=1),
                              g("오류", post=1, my_red=1)], "me")   # 오류는 조건부 승률에서도 뺀다
    assert (ds.post_hit, ds.my_red, ds.opp_red) == ([1, 0, 0], [0, 0, 1], [0, 1, 0])
    assert next(a for a in ds.axes if a.name == "골대").mine == 2 / 3


def test_after_streak_rates_rules():
    # 날짜 순: 승 승 패 승 무 승 승 승 승 패 오류 승 (손으로 센 다음 경기)
    #   1연승 뒤: m2 승 · m5 무 · m7 승 → 2-1-0 / 2연승 뒤: m3 패 · m8 승 → 1-0-1
    #   3+연승 뒤: m9 승 · m10 패(4연승도 3+) → 1-0-1 / 1연패 뒤: m4 승 · m11 오류(분모 밖) → 1-0-0
    #   무(m5)·오류(m11)는 연속을 끊는다 — m6·m12 앞엔 연속이 없다
    seq = ["승", "승", "패", "승", "무", "승", "승", "승", "승", "패", "오류", "승"]
    ms = [_m(i + 1, r) for i, r in enumerate(seq)][::-1]
    ms.append(models.MatchSummary(**{**ms[0].__dict__, "match_id": "x", "match_date": None}))  # 날짜 없음 — 뺀다
    got = {(r.kind, r.length): (r.win, r.draw, r.lose) for r in st.after_streak_rates(ms, 3)}
    assert got == {("승", 1): (2, 1, 0), ("승", 2): (1, 0, 1), ("승", 3): (1, 0, 1),
                   ("패", 1): (1, 0, 0), ("패", 2): (0, 0, 0), ("패", 3): (0, 0, 0)}, got
    assert [(r.kind, r.length) for r in st.after_streak_rates(ms, 3)] == \
        [("승", 1), ("승", 2), ("승", 3), ("패", 1), ("패", 2), ("패", 3)]
    shuffled = ms[::2] + ms[1::2]
    assert {(r.kind, r.length): (r.win, r.draw, r.lose) for r in st.after_streak_rates(shuffled, 3)} == got


def test_finishing_ranking():
    ouid, _, details = _load()
    fr = st.finishing_ranking(details, ouid)
    top = fr[0]
    assert top.sp_id == 839167198, top.sp_id
    assert (top.shots, top.goals) == (8, 4), (top.shots, top.goals)


def test_goal_minute_buckets_added_time():
    # 전반 추가시간(45분+) 골이 후반 첫 구간(45~60)으로 새면 안 된다 — 30~45 에.
    def gt(period, sec):
        return (period << 24) | sec

    def one(period, sec):
        d = {"matchInfo": [
            {"ouid": "me", "matchDetail": {},
             "shootDetail": [{"result": 3, "goalTime": gt(period, sec), "type": 1}]},
            {"ouid": "op", "matchDetail": {}, "shootDetail": []}]}
        return [b.label for b in st.goal_minute_buckets([d], "me") if b.scored][0]

    assert one(0, 2820) == "30~45", one(0, 2820)   # 전반 47분
    assert one(0, 2000) == "30~45", one(0, 2000)   # 전반 33분
    assert one(1, 300) == "45~60", one(1, 300)     # 후반 50분
    assert one(1, 2820) == "75~90", one(1, 2820)   # 후반 92분(추가시간)


def test_division_stats():
    ouid, _, details = _load()
    ds = st.division_stats(details, ouid)
    by = {s.division_id: s for s in ds}
    # 상대 900 세 경기(승·패 + 0004 몰수패), 상대 1000 한 경기(무). 0004 는 내 "오류" + 상대 몰수승이라
    # 패로 센다(108 U1 — 상대 쪽 division 900 이 남아 있어 900 줄에 든다 · M12) → 총 4경기.
    # 0004 는 내 선수 기록이 빈 판이라 득실 합계에는 들고(0:5) 평균에서는 빠진다(U4).
    assert by[900].games == 3 and [by[900].win, by[900].draw, by[900].lose] == [1, 0, 2]
    assert (by[900].goals_for, by[900].goals_against) == (5, 10)
    assert (by[900].blank, by[900].avg_gf, by[900].avg_ga) == (1, 2.5, 2.5), (by[900].blank, by[900].avg_gf, by[900].avg_ga)
    assert [by[1000].win, by[1000].draw, by[1000].lose] == [0, 1, 0]
    assert sum(s.games for s in ds) == 4, sum(s.games for s in ds)


def test_possession_stats():
    ouid, _, details = _load()
    bands = {b.label: b for b in st.possession_stats(details, ouid)}
    bal = bands["균형"]  # 세 경기 모두 점유율 46~58 → 균형 구간
    assert bal.games == 3 and [bal.win, bal.draw, bal.lose] == [1, 1, 1]
    assert (bal.goals_for, bal.goals_against) == (6, 6)
    # "오류" 경기는 점유율이 null(0)이라 제외 → 열세·우세는 비어 있다.
    assert bands["열세"].games == 0 and bands["우세"].games == 0


# xG 격자 골든(43 A5) — numpy·fifa.db 없이 CI 에서 돈다. 표(xg_grid.py)를 다시 생성하면 값이 바뀐다(의도 —
# fit_xg --write 가 안에서 판정 코드와 대조했으니 여기 값만 새로 옮긴다). 점은 칸 경계 양옆·끝 칸·종류 배선.
def _xy(dx_m, dy_m):
    return 1 - dx_m / 105.0, 0.5 + dy_m / 68.0


XG_GOLDEN = [  # (골라인 거리 m, 중앙 폭 m, 종류 코드, 기대값)
    (4.9, 0.0, 1, 0.8428861777309077),    # 거리 칸 0
    (5.1, 0.0, 1, 0.835614754229821),     # 거리 칸 1 — 4.9 와 달라야 경계 배선이 재진다
    (12, 4.9, 1, 0.829285838042604),      # 폭 칸 0
    (12, 5.1, 1, 0.7291859695480805),     # 폭 칸 1
    (12, 1, 3, 0.22016159132614416),      # 헤더 — 같은 칸 일반의 1/4
    (12, 1, 14, 0.8576146545920343),      # 이름 없는 코드 14 도 자기 칸(그룹)이 있다
    (12, 1, 4, 0.5451277630520646),       # 그룹 밖 → 기타 칸
    (12, 1, None, 0.5451277630520646),    # None → 기타 칸
    (80, 1, 1, 0.4413222788087797),       # 끝 칸(60m 넘음)
    (62, 1, 1, 0.4413222788087797),       # 같은 끝 칸
    (12, 33, 1, 0.5471085030967304),      # 폭 끝 칸(30m 넘음)
    (12, 31, 1, 0.5471085030967304),
]


def test_shot_xg_grid_golden():
    for dx, dy, t, want in XG_GOLDEN:
        got = st.shot_xg(*_xy(dx, dy), False, t)
        assert abs(got - want) < 1e-12, (dx, dy, t, got, want)
    # 페널티킥은 위치와 무관한 상수(표와 같은 학습분의 비율)
    assert st.shot_xg(*_xy(11, 0), True, 9) == st.shot_xg(*_xy(30, 20), False, 9) == xg_grid.PK_RATE
    assert 0.6 < xg_grid.PK_RATE < 0.9
    # 표의 머리 — 판정 커밋·칸 규칙이 표 안에 같이 실려 있어야 xgmodel 이 판정 코드와 같은 칸을 쓴다
    for tbl in (xg_grid.SHOT, xg_grid.ON_TARGET):
        assert tbl["cell"] == (5.0, 5.0, 12, 6) and tbl["pitch"] == (105.0, 68.0), tbl["cell"]
        assert tbl["shots"] > 50_000 and 9 not in tbl["groups"], tbl["groups"]
    # 유효슛 표는 전체 슛 표보다 같은 칸에서 높다(빗나간 슛이 분모에 없다) — 두 표가 뒤바뀌면 깨진다
    x, y = _xy(12, 1)
    assert xgmodel.predict(xg_grid.ON_TARGET, x, y, 1) > xgmodel.predict(xg_grid.SHOT, x, y, 1)
    assert st.decode_goal_time((1 << 24) | 300) == (1, 300)


def test_shot_xg_type_code_guard():
    # 이름을 넘기면 개발 중에 터진다(옛 호출이 남으면 예외 없이 기타 칸 값이 나와 조용히 틀린다)
    try:
        st.shot_xg(0.9, 0.5, True, "헤더")
    except TypeError:
        pass
    else:
        raise AssertionError("이름 문자열이 TypeError 없이 통과했다")
    # 넥슨 값은 호출부가 거른다 — type 이 문자열 "3"·실수·bool 이면 예외 없이 기타 칸(43 M6)
    assert [st.shot_type_code(v) for v in (3, "3", 3.0, True, None)] == [3, None, None, None, None]
    x, y = _xy(12, 1)
    d = {"matchInfo": [{"ouid": "me", "shootDetail": [
        {"x": x, "y": y, "result": st.SHOT_GOAL, "type": "3", "spId": 1},
        {"x": x, "y": y, "result": st.SHOT_GOAL, "type": 3, "spId": 1}], "player": []},
        {"ouid": "op", "shootDetail": [], "player": []}], "matchDate": "2026-10-12T12:00:00"}
    sm = st.shot_map([d], "me")
    assert [s.type_code for s in sm.shots] == [None, 3]
    assert [s.xg for s in sm.shots] == [st.shot_xg(x, y, False, None), st.shot_xg(x, y, False, 3)]
    assert sm.shots[0].xg != sm.shots[1].xg          # 헤더 칸과 기타 칸이 달라야 위 단언이 뭔가를 잰다
    # 주별 카드 xG · 결정력 표도 같은 정규화를 탄다(호출 3곳)
    fin = st.finishing_ranking([d], "me")[0]
    assert abs(fin.xg - sum(s.xg for s in sm.shots)) < 1e-12
    wk = st.player_finishing_trend([d], "me", 1)[0]
    assert abs(wk.xg - fin.xg) < 1e-12


def test_shot_breakdown():
    """유형·거리별 효율 — 쪼갠 합이 원본 슛 수와 맞는지가 핵심."""
    ouid, _, details = _load()
    for mine, total, goals in ((True, 17, 6), (False, 23, 11)):
        sm = st.shot_map(details, ouid, mine=mine)
        types = st.shot_type_breakdown(sm)
        dists = st.shot_distance_breakdown(sm)
        # 어떤 슛도 흘리거나 두 번 세면 안 된다.
        assert sum(b.shots for b in types) == total, (mine, types)
        assert sum(b.shots for b in dists) == total, (mine, dists)
        assert sum(b.goals for b in types) == goals, (mine, types)
        assert sum(b.goals for b in dists) == goals, (mine, dists)
        # 유형은 슛 많은 순, 거리는 가까운 순 고정.
        assert [b.shots for b in types] == sorted(
            (b.shots for b in types), reverse=True)
        assert [b.label for b in dists] == [
            l for l in st._DIST_ORDER if l in {b.label for b in dists}]

    sm = st.shot_map(details, ouid, mine=True)
    got = {b.label: (b.goals, b.shots) for b in st.shot_type_breakdown(sm)}
    assert got["일반(D)"] == (2, 8), got
    assert got["헤더"] == (2, 2), got
    got = {b.label: (b.goals, b.shots) for b in st.shot_distance_breakdown(sm)}
    # 이 4경기의 골은 전부 박스 안에서 나왔다.
    assert got[st.DIST_IN_BOX] == (6, 9), got
    assert got[st.DIST_FAR][0] == 0, got

    # 표본 미달 칸은 비율을 내지 않는다(화면에서 "—"로 나가는 근거).
    small = [b for b in st.shot_type_breakdown(sm) if b.shots < st.MIN_BUCKET_SHOTS]
    assert small and all(not b.enough for b in small)
    assert all(b.enough for b in st.shot_type_breakdown(sm)
               if b.shots >= st.MIN_BUCKET_SHOTS)
    assert st.shot_type_breakdown(st.ShotMap()) == []
    assert st.shot_distance_breakdown(st.ShotMap()) == []


# ── 시즌(seasons.py) ──────────────────────────────────────────────────
# 가짜 시즌표. 실제처럼 앞 시즌 종료일 == 다음 시즌 시작일이고, 마지막 시즌이
# 끝난 뒤(07-30~)는 진행 중이라 목록에 없다.
_S2 = sn.Season(no=88, name="시즌 2", start=date(2026, 4, 2), end=date(2026, 5, 28))
_S3 = sn.Season(no=89, name="시즌 3", start=date(2026, 5, 28), end=date(2026, 7, 30))
_SEASONS = [_S3, _S2]


def test_season_boundary_goes_to_new_season():
    # [시작, 종료) — 경계일 경기는 한 시즌에만. 닫힌 구간이면 두 시즌에 겹친다.
    # 경계 시각은 종료일 0시가 아니라 SEASON_CUTOFF_H(8)시 — 종료일 새벽 경기는 옛 시즌(76 · 2026-11-02 실측 3경계)
    assert config.SEASON_CUTOFF_H == 8
    assert sn.season_of(_SEASONS, datetime(2026, 5, 28, 8, 0)) == _S3
    assert sn.season_of(_SEASONS, datetime(2026, 5, 28, 7, 59)) == _S2, "종료일 새벽 경기가 새 시즌에 들어갔다"
    assert sn.season_of(_SEASONS, datetime(2026, 5, 28, 0, 0)) == _S2
    assert sn.season_of(_SEASONS, datetime(2026, 5, 27, 23, 59)) == _S2
    assert sn.season_of(_SEASONS, date(2026, 4, 2)) == _S2
    # 날짜만 주면(달력 칸) 하루를 쪼갤 수 없어 경계일은 새 시즌
    assert sn.season_of(_SEASONS, date(2026, 5, 28)) == _S3
    assert not _S2.contains(date(2026, 5, 28)), "종료일이 포함됐다"
    assert (_S3.start_at, _S3.end_at) == (datetime(2026, 5, 28, 8), datetime(2026, 7, 30, 8))
    # 진행 중(마지막 종료 경계부터)·날짜 없음·목록 이전은 시즌 없음
    assert sn.season_of(_SEASONS, datetime(2026, 7, 30, 9, 0)) is None
    assert sn.season_of(_SEASONS, datetime(2026, 7, 30, 3, 56)) == _S3
    assert sn.in_ongoing(_SEASONS, datetime(2026, 7, 30, 8)) and not sn.in_ongoing(_SEASONS, datetime(2026, 7, 30, 7, 59))
    assert sn.in_ongoing(_SEASONS, date(2026, 7, 30)) and not sn.in_ongoing(_SEASONS, date(2026, 7, 29))
    assert not sn.in_ongoing([], datetime(2026, 8, 1)) and not sn.in_ongoing(_SEASONS, None)
    assert sn.season_of(_SEASONS, None) is None
    assert sn.season_of(_SEASONS, date(2026, 4, 1)) is None


def test_season_cutoff_follows_config():
    """배선 — 기본값(8)이 아닌 값으로 바꾸면 경계가 따라 움직이나(코드에 8 을 박으면 FAIL)."""
    saved = config.SEASON_CUTOFF_H
    try:
        config.SEASON_CUTOFF_H = 3
        assert sn.season_of(_SEASONS, datetime(2026, 5, 28, 3, 0)) == _S3
        assert sn.season_of(_SEASONS, datetime(2026, 5, 28, 2, 59)) == _S2
        assert sn.in_ongoing(_SEASONS, datetime(2026, 7, 30, 3))
        got = sn.group_by_season(_SEASONS, [datetime(2026, 7, 30, 4)], key=lambda x: x)
        assert [(s.no if s else None) for s, _ in got] == [None], got
    finally:
        config.SEASON_CUTOFF_H = saved


def test_group_by_season_order_and_buckets():
    items = [datetime(2026, 8, 1), datetime(2026, 7, 30, 12),  # 진행 중
             datetime(2026, 7, 30, 3), datetime(2026, 5, 28, 8),  # 시즌 3 — 종료일 새벽은 옛 시즌
             datetime(2026, 5, 28, 1),                         # 시즌 2 — 경계일 8시 전
             datetime(2026, 1, 1),                            # 목록 이전 — 버린다
             None]                                            # 날짜 없음 — 버린다
    got = sn.group_by_season(_SEASONS, items, key=lambda x: x)
    assert [(s.no if s else None, len(v)) for s, v in got] == [(None, 2), (89, 2), (88, 1)], got
    # 진행 중 그룹에 목록 이전·날짜 없는 경기가 섞이면 안 된다
    assert datetime(2026, 1, 1) not in got[0][1] and None not in got[0][1]
    # 입력 순서와 무관하게 최신 시즌이 앞
    got_rev = sn.group_by_season(list(reversed(_SEASONS)), list(reversed(items)), key=lambda x: x)
    assert [s.no if s else None for s, _ in got_rev] == [None, 89, 88]
    assert sn.group_by_season([], items, key=lambda x: x) == []


def test_season_label_has_year():
    # 해마다 "시즌 3" 이 반복되므로 시작 연도로 가른다
    assert _S3.label == "2026 시즌 3", _S3.label
    nxt = sn.Season(no=95, name="시즌 3", start=date(2027, 5, 27), end=date(2027, 7, 29))
    assert nxt.label != _S3.label
    assert _S3.span_text == "2026-05-28 ~ 2026-07-30"


class _SM:
    """SeasonMap 용 지어낸 경기 — 시각·시즌 번호만."""
    def __init__(self, when, sid, mid=""):
        self.match_date, self.season_id, self.match_id = when, sid, mid

    def __repr__(self):
        return f"_SM({self.match_date:%m-%d %H:%M}, {self.season_id})"


def test_parse_match_reads_season_id_108():
    ouid, _mids, details = _load()
    assert {parse_match(d, ouid).season_id for d in details} == {202603}
    d = json.loads(json.dumps(details[0]))
    for side in d["matchInfo"]:
        side["matchDetail"]["seasonId"] = "202603"   # 정수가 아니면 None — 시각으로 간다
    assert parse_match(d, ouid).season_id is None
    for side in d["matchInfo"]:
        del side["matchDetail"]["seasonId"]
    assert parse_match(d, ouid).season_id is None


def test_season_map_matches_table_and_number_wins_108():
    """시즌표가 아는 시즌은 group_by_season 과 같은 묶음 — 다른 것은 시각 경계 반대편에 선 경기 하나뿐(규칙 5)."""
    ms = [_SM(datetime(2026, 8, 3, 12), 202604), _SM(datetime(2026, 7, 30, 12), 202604),
          _SM(datetime(2026, 7, 30, 9), 202603),     # 경계(8시) 뒤인데 번호는 옛 시즌 — 번호가 정본
          _SM(datetime(2026, 6, 10), 202603), _SM(datetime(2026, 5, 28, 9), 202603),
          _SM(datetime(2026, 5, 1), 202602), _SM(datetime(2026, 4, 20), 202602)]
    smap = sn.SeasonMap(_SEASONS, ms)
    got = [(s.no if s else None, len(v)) for s, v in smap.groups]
    assert got == [(None, 2), (89, 3), (88, 2)], got
    old = sn.group_by_season(_SEASONS, ms, key=lambda m: m.match_date)
    assert [(s.no if s else None, len(v)) for s, v in old] == [(None, 3), (89, 2), (88, 2)], "보호가 없을 때의 값이 달라졌다"
    assert smap.of(ms[2]) == _S3 and smap.has(ms[2], _S3) and not smap.has(ms[2], sn.ONGOING)
    assert smap.has(ms[0], sn.ONGOING) and not smap.has(ms[0], _S3)
    assert smap.known and smap.ongoing_start == datetime(2026, 7, 30, 8)
    # 받은 순서 그대로(group_by_season 과 같다)
    assert smap.groups[1][1] == ms[2:5]
    # 시각 → 시즌표가 아는 시즌은 season_of 와 같은 값 · 진행 중 None · 시즌표 앞은 OUTSIDE
    assert smap.at(datetime(2026, 5, 28, 7, 59)) == _S2 and smap.at(date(2026, 5, 28)) == _S3
    assert smap.at(datetime(2026, 7, 30, 8)) is None and smap.at(date(2026, 7, 30)) is None
    assert smap.at(datetime(2026, 1, 1)) is sn.OUTSIDE and smap.at(None) is sn.OUTSIDE
    # 번호가 없는 경기는 지금처럼 시각으로(목록 이전은 버린다)
    nosid = [_SM(datetime(2026, 7, 30, 9), None), _SM(datetime(2026, 6, 1), None), _SM(datetime(2026, 1, 1), None)]
    m2 = sn.SeasonMap(_SEASONS, nosid)
    assert [(s.no if s else None, len(v)) for s, v in m2.groups] == [(None, 1), (89, 1)]
    assert m2.groups == [(s, v) for s, v in sn.group_by_season(_SEASONS, nosid, key=lambda m: m.match_date)]


def test_season_map_without_table_builds_data_seasons_108():
    """시즌표가 없으면(홈페이지 데이터 끔) 번호 묶음마다 DataSeason — 지금은 시즌이 하나도 안 선다."""
    a = [_SM(datetime(2026, 6, 1, 10), 202603), _SM(datetime(2026, 7, 30, 3, 56), 202603)]
    b = [_SM(datetime(2026, 7, 30, 12, 40), 202604), _SM(datetime(2026, 9, 1), 202604)]
    smap = sn.SeasonMap([], b[::-1] + a[::-1])
    assert sn.group_by_season([], a + b, key=lambda m: m.match_date) == [], "보호가 없을 때의 값이 달라졌다"
    (s4, g4), (s3, g3) = smap.groups
    assert isinstance(s4, sn.DataSeason) and isinstance(s3, sn.DataSeason)
    assert (s3.sid, len(g3), s4.sid, len(g4)) == (202603, 2, 202604, 2)
    assert (s3.label, s3.name, s3.no) == ("2026 시즌 3", "시즌 3", -202603)
    assert (s3.start_at, s3.end_at) == (datetime(2026, 6, 1, 10), datetime(2026, 7, 30, 12, 40)), "끝 = 다음 번호의 첫 경기"
    assert (s4.end_at, s3.start, s3.end) == (None, date(2026, 6, 1), date(2026, 7, 30))
    assert s3.span_text == "저장된 경기 2026-06-01 ~ 2026-07-30"
    assert smap.known and smap.ongoing_start is None
    # .at — datetime · date 둘 다(달력은 date 로 부른다) · 저장 시작 전은 OUTSIDE(이번 시즌이 아니다)
    assert smap.at(datetime(2026, 7, 30, 12, 39)) == s3 and smap.at(datetime(2026, 7, 30, 12, 40)) == s4
    assert smap.at(date(2026, 7, 29)) == s3 and smap.at(date(2026, 7, 30)) == s4
    assert smap.at(date(2030, 1, 1)) == s4, "가장 새 번호는 끝이 없다"
    assert smap.at(datetime(2026, 5, 31)) is sn.OUTSIDE and smap.at(date(2026, 5, 31)) is sn.OUTSIDE
    assert smap.odd_boundary_days == {date(2026, 6, 1), date(2026, 7, 30)}
    # 같음·해시는 번호만 — 새 경기 한 판에 last·games 가 바뀌어도 같은 시즌
    more = sn.SeasonMap([], b + [_SM(datetime(2026, 9, 2), 202604)] + a)
    t4 = more.groups[0][0]
    assert t4 == s4 and hash(t4) == hash(s4) and t4.games == 3 != s4.games
    assert s4 != sn.ONGOING and sn.ONGOING != s4 and s4 != _S3 and s4 != sn.OUTSIDE and s3 != s4
    assert s4 is not None and {s4: 1}[t4] == 1
    # 남의 계정 경기 — 번호가 맵에 있으면 번호로, 없으면 고른 시즌의 기간으로
    foe_a = _SM(datetime(2026, 7, 30, 20), 202603)      # 시각은 s4 쪽이지만 번호가 s3
    foe_b = _SM(datetime(2026, 7, 1), 202601)           # 내가 안 뛴 번호
    foe_c = _SM(datetime(2026, 7, 1), None)
    assert smap.has(foe_a, s3) and not smap.has(foe_a, s4)
    assert smap.has(foe_b, s3) and smap.has(foe_c, s3) and not smap.has(foe_c, s4)
    assert not smap.has(foe_c, sn.ONGOING), "진행 중이 없는데 진행 중으로 셌다"
    assert not smap.has(_SM(None, None), s3)
    assert smap.has_sid(202603) and not smap.has_sid(202601) and smap.by_sid(202603) == s3


def test_season_map_stale_table_108():
    """시즌표가 낡았다(07-30 에 끝) — 못 찾은 번호 중 가장 큰 것만 진행 중 · 앞 번호는 DataSeason ·
    진행 중의 시작은 낡은 표의 끝이 아니라 새 묶음의 첫 경기(M10)."""
    ms = [_SM(datetime(2026, 10, 2, 13, 41), 202605), _SM(datetime(2026, 10, 5), 202605),
          _SM(datetime(2026, 8, 1, 11, 36), 202604), _SM(datetime(2026, 9, 1), 202604),
          _SM(datetime(2026, 7, 1), 202603)]
    smap = sn.SeasonMap(_SEASONS, ms)
    got = [(s if s is None else (s.no if isinstance(s, sn.Season) else s.sid), len(v)) for s, v in smap.groups]
    assert got == [(None, 2), (202604, 2), (89, 1)], got
    old = sn.group_by_season(_SEASONS, ms, key=lambda m: m.match_date)
    assert [(s.no if s else None, len(v)) for s, v in old] == [(None, 4), (89, 1)], "보호가 없을 때의 값이 달라졌다"
    d4 = smap.groups[1][0]
    assert d4.end_at == datetime(2026, 10, 2, 13, 41)
    assert smap.ongoing_start == datetime(2026, 10, 2, 13, 41), smap.ongoing_start
    assert smap.at(datetime(2026, 9, 15)) == d4 and smap.at(datetime(2026, 10, 3)) is None
    assert smap.at(date(2026, 10, 2)) is None and smap.at(date(2026, 10, 1)) == d4
    assert smap.at(datetime(2026, 7, 31)) is sn.OUTSIDE, "낡은 표 끝과 새 번호 첫 경기 사이 빈 틈"
    assert smap.has(_SM(datetime(2026, 10, 9), 202606), sn.ONGOING)   # 남의 경기 · 모르는 번호 → 진행 중 시작 뒤
    assert not smap.has(_SM(datetime(2026, 9, 9), 202606), sn.ONGOING)
    # 번호 묶음 둘이 같은 시즌표 줄에 짝지어지면 한 시즌으로 합쳐 보인다
    twin = sn.SeasonMap(_SEASONS, [_SM(datetime(2026, 6, 1), 202603), _SM(datetime(2026, 6, 2), 202699)])
    assert [(s.no, len(v)) for s, v in twin.groups] == [(89, 2)]


class _FakeRes:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _fetch_with(html):
    orig_get, orig_on = ranker._session.get, config.WEB_DATA
    ranker._session.get = lambda *a, **k: _FakeRes(html)
    config.WEB_DATA = True
    try:
        return sn.fetch_seasons()
    finally:
        ranker._session.get, config.WEB_DATA = orig_get, orig_on


def test_fetch_seasons_parses_page():
    # 실제 페이지 모양(seasons.py 머리말) — "전체 시즌"은 기간이 없어 빠져야 하고,
    # 날짜가 깨진 줄 하나 때문에 나머지를 잃으면 안 된다.
    html = """
      <a onclick="ChangeSeason(0);"><span>전체 시즌</span></a>
      <a onclick="ChangeSeason(88);" class="on"><span>시즌  2 (2026-04-02~2026-05-28)</span></a>
      <a onclick="ChangeSeason(89);"><span>시즌 3 (2026-05-28~2026-07-30)</span></a>
      <a onclick="ChangeSeason(90);"><span>시즌 9 (2026-13-01~2026-14-01)</span></a>
    """
    got = _fetch_with(html)
    assert got == [_S3, _S2], got  # 최신순, 공백 정리("시즌  2" → "시즌 2")
    for bad, why in (("<html>점검 진행 중</html>", "점검"), ("<html></html>", "구조")):
        try:
            _fetch_with(bad)
            raise AssertionError(f"{why}: 예외가 없다")
        except sn.SeasonError as e:
            assert why in str(e), (why, e)


def test_player_record_matches_finishing_table():
    # 선수 카드 '내 기록'의 합계는 선수별 결정력 표와 같은 숫자여야 한다(같은 슛을 다르게 세면 안 된다)
    ouid, matches, details = _load()
    table = {p.sp_id: p for p in st.finishing_ranking(details, ouid)}
    assert table, "픽스처에 슛이 없다"
    total_mapped = 0
    for sp, pf in table.items():
        if pf.shots == 0:
            continue
        weeks = st.player_finishing_trend(details, ouid, sp)
        assert sum(w.shots for w in weeks) == pf.shots, (sp, [w.shots for w in weeks], pf.shots)
        assert sum(w.goals for w in weeks) == pf.goals and sum(w.on_target for w in weeks) == pf.on_target
        assert abs(sum(w.xg for w in weeks) - pf.xg) < 1e-9, (sp, pf.xg)
        assert [w.week_start for w in weeks] == sorted(w.week_start for w in weeks)
        assert all(w.week_start.weekday() == 0 for w in weeks), "주 시작이 월요일이 아니다"
        n = len(st.shot_map(details, ouid, mine=True, sp_id=sp).shots)
        assert n <= pf.shots, (sp, n, pf.shots)  # 좌표가 빈 슛은 맵에서만 빠진다
        total_mapped += n
    assert total_mapped == len(st.shot_map(details, ouid, mine=True).shots), "선수별 맵을 합치면 전체 맵이어야 한다"


def test_played_counts_used_subs_only():
    sub_idle = {"spId": 1, "spPosition": st.SUB_POSITION, "status": {}}
    sub_used = {"spId": 1, "spPosition": st.SUB_POSITION, "status": {"passTry": 3}}
    starter = {"spId": 1, "spPosition": 5, "status": {}}
    assert (st._played(sub_idle), st._played(sub_used), st._played(starter)) == (False, True, True)
    d = {"matchDate": "2026-10-01T10:00:00",
         "matchInfo": [{"ouid": "me", "player": [sub_idle], "shootDetail": []}, {"ouid": "x"}]}
    assert st.player_finishing_trend([d], "me", 1) == [], "벤치에만 있던 경기를 출전으로 셌다"
    d["matchInfo"][0]["player"] = [sub_used]
    weeks = st.player_finishing_trend([d], "me", 1)
    assert len(weeks) == 1 and weeks[0].games == 1 and str(weeks[0].week_start) == "2026-09-28", weeks
    # 슛 기록은 있는데 출전 기록이 없는 경기(넥슨이 값을 비운 경우) — 슛은 세되 출전으로는 안 센다
    d["matchInfo"][0]["player"] = [sub_idle]
    d["matchInfo"][0]["shootDetail"] = [{"spId": 1, "result": st.SHOT_GOAL, "x": 0.9, "y": 0.5}]
    weeks = st.player_finishing_trend([d], "me", 1)
    assert [(w.games, w.shots, w.goals) for w in weeks] == [(0, 1, 1)], weeks
    # 경기 순서가 섞여 와도(DB 는 최신순) 주는 오래된 것부터
    later = {"matchDate": "2026-10-08T10:00:00",
             "matchInfo": [{"ouid": "me", "player": [starter], "shootDetail": []}, {"ouid": "x"}]}
    weeks = st.player_finishing_trend([later, d], "me", 1)
    assert [str(w.week_start) for w in weeks] == ["2026-09-28", "2026-10-05"], weeks


def test_store_uses_orjson_and_merge_keeps_db_order():
    # 설치돼 있는데 대체 경로(json)로 돌면 조용히 2배 느려진다 — requirements.txt 에 있다
    import store
    import orjson
    assert store.JSON_ENGINE == "orjson" and store._loads is orjson.loads, (store.JSON_ENGINE, store._loads)
    old = [{"matchId": "b", "matchDate": "2026-01-02"}, {"matchId": "d", "matchDate": "2026-01-01"}]
    new = [{"matchId": "a", "matchDate": "2026-01-03"},          # 더 새 경기
           {"matchId": "c", "matchDate": "2026-01-01T12"},       # 이어 받기로 들어온 옛 경기(가운데)
           {"matchId": "b", "matchDate": "2026-01-02"}]          # 이미 있는 경기 — 한 번만
    merged = store.merge_details(old, new)
    assert [d["matchId"] for d in merged] == ["a", "b", "c", "d"], merged
    assert [d["matchId"] for d in old] == ["b", "d"], "옛 목록을 고쳤다"


def test_formation_of_matches_reference():
    # 한 번만 훑게 바꾼 것(2026-10-02)이 예전 방식(라인마다 전부 훑기)과 같은 답을 내야 한다.
    # 경계(0=GK·28=SUB·각 라인 끝)와 이상한 값(None·문자·실수)까지.
    def reference(players):
        return "-".join(str(sum(1 for p in players if isinstance(p.get("spPosition"), int)
                                and p["spPosition"] in rng)) for _, rng in st._LINES)

    import random
    rnd = random.Random(7)
    odd = [None, "5", 5.0, -1, 0, 28, 29, 100]
    for _ in range(500):
        players = [{"spPosition": rnd.choice(list(range(0, 30)) + odd)} for _ in range(rnd.randint(0, 18))]
        players += [{}]  # 키가 없는 선수
        assert st.formation_of(players) == reference(players), players
    assert st.formation_of([{"spPosition": p} for p in (5, 5, 5, 5, 10, 13, 14, 18, 25, 0, 28)]) == "4-1-2-1-1"


def _rank_row(no, nick, color, value):
    tc = (f'<span class="ico_rank"></span><span class="name"></span>'
          f'<span class="inner">{color} <small>(11명)</small></span>' if color else
          '<span class="ico_rank"> </span> <span class="name"> </span>')
    return (f'<div class="tr"><span class="td rank_no">{no}</span>'
            f'<span class="td rank_coach"><span class="name profile_pointer" data-x="1">{nick}</span>'
            f'<span class="price" alt="{value}">1억</span></span>'
            f'<span class="td team_color">{tc}</span>'
            f'<span class="td formation">-</span><span class="td rank_best"></span></div>')


def test_rank_page_rows_stay_aligned_when_a_color_is_empty():
    # 실측 475페이지: 팀컬러를 안 쓰는 사람이 있다. 페이지 전체에서 따로 뽑아 짝지으면
    # 그 행이 다음 사람 팀컬러를 집어 뒤가 전부 한 칸씩 밀린다.
    html = "<div>" + "".join([_rank_row(1, "가", "네덜란드", "1,000"),
                              _rank_row(2, "나&amp;다", "", "2,000"),
                              _rank_row(3, "라", "잉글랜드", "3,000")]) + "</div>"
    rows = ranker.parse_rank_page(html)
    assert rows == [("가", "네덜란드", 1000, ""), ("나&다", "", None, ""), ("라", "잉글랜드", 3000, "")], rows


def test_fetch_rank_page_refuses_empty_page():
    # 구조가 바뀌어 0행으로 읽히면 상대 수백 명이 '랭킹 밖'으로 30일 캐시된다 — 실패여야 한다
    orig_get, orig_on = ranker._session.get, config.WEB_DATA
    config.WEB_DATA = True
    try:
        ranker._session.get = lambda *a, **k: _FakeRes("<div>바뀐 구조</div>")
        try:
            ranker.fetch_rank_page(1)
            raise AssertionError("빈 페이지를 정상으로 읽었다")
        except ranker.RankerError:
            pass
        ranker._session.get = lambda *a, **k: _FakeRes(_rank_row(1, "가", "네덜란드", "1"))
        assert ranker.fetch_rank_page(1) == [("가", "네덜란드", 1, "")]
    finally:
        ranker._session.get, config.WEB_DATA = orig_get, orig_on


# ── 랭킹 수집(1.1.1) — 행 전체 읽기 · 쪽 판정 · 응답 분류 · 동시 상한 ─────────────────────
# 실제 목록 페이지(2026-10-04)의 마크업 그대로, 값은 전부 바꿨다(닉네임·프로필 번호·순위·구단가치·ELO·승무패).
EMBLEM_CLUB = "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/crests/light/medium/l11.png"
EMBLEM_BOOST = "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/teamcolorboost/icon/medium/4_l999867.png"


def _full_row(no, sn_, nick, color="", count=11, grade=3, best=(5, 7), cls="td rank_no", emblem=EMBLEM_CLUB):
    img = f'<img src="{emblem}" alt="">' if emblem else ""
    tc = (f'<span class="ico_rank">\n{img}\n</span><span class="name">'
          f'<span class="inner">\n{color} <small>({count}명)</small>\n</span></span>' if color else
          '<span class="ico_rank"> </span><span class="name"> </span>')
    sn_attr = f' data-sn="{sn_}"' if sn_ is not None else ""
    return (f'<div class="tr">\n<span class="{cls}">{no:,}</span>\n'
            f'<span class="td rank_coach"><span class="ico_rank"><img src="https://x/ico_rank{grade}_m.png"></span>'
            f'<span class="coach_wrap"><span class="lv"><span class="gage" style="width:20%"></span>'
            f'<span class="txt">1234</span></span>'
            f'<span class="name profile_pointer"{sn_attr}>{nick}</span></span>'
            f'<span class="price" alt="12,345,678,000" title="12,345,678,000">123억 4,567만</span></span>'
            f'<span class="td rank_r_win_point">3210</span>'
            f'<span class="td rank_before"><span class="top">51.5%</span>'
            f'<span class="bottom">100 <em>|</em> 7 <em>|</em> 93</span></span>'
            f'<span class="td team_color">{tc}</span>'
            f'<span class="td formation">4-2-3-1</span>'
            f'<span class="td rank_best"><span class="ico_rank"><img src="https://x/ico_rank{best[0]}_m.png"></span>'
            f'<em></em><span class="ico_rank"><img src="https://x/ico_rank{best[1]}_m.png"></span></span>\n</div>')


def _page(*rows):
    return '<div class="tbody">' + "".join(rows) + "</div>"


def test_parse_rank_rows_reads_every_field():
    rows = ranker.parse_rank_rows(_page(_full_row(1234, 900001, "가나&amp;다", "테스트 FC", 9),
                                        _full_row(1235, 900002, "라마", "")))
    a, b = rows
    assert (a.rank, a.profile_sn, a.nickname, a.level) == (1234, 900001, "가나&다", 1234), a
    assert (a.team_value, a.team_value_text, a.elo) == (12345678000, "123억 4,567만", 3210.0), a
    assert (a.win_rate, a.win, a.draw, a.lose) == ("51.5%", 100, 7, 93), a
    assert (a.team_color, a.color_count, a.formation) == ("테스트 FC", 9, "4-2-3-1"), a
    assert (a.grade, a.best_grade, a.prev_grade) == (3, 5, 7), a       # 지금 등급 ≠ 최고 등급 칸
    assert (b.rank, b.team_color, b.color_count) == (1235, "", None), b  # 팀컬러 빈 행이 앞 행 값을 안 집는다
    # 엠블럼(2.2.1) — 크기·명암 칸을 뺀 "종류/파일". 그림 없는 팀컬러 칸은 같은 행 뒤쪽의 등급 그림(rank_best)을 집지 않는다
    assert a.team_color_emblem == "crests/l11.png" and b.team_color_emblem == "", (a, b)
    c = ranker.parse_rank_rows(_page(_full_row(1, 1, "다", "그림 없음", emblem=None)))[0]
    assert (c.team_color, c.team_color_emblem) == ("그림 없음", ""), c.team_color_emblem
    # 포장 규칙: 팀컬러가 없으면 구단가치·엠블럼 없음
    assert ranker.parse_rank_page(_page(_full_row(1, 1, "가", "X"), _full_row(2, 2, "나"))) == \
        [("가", "X", 12345678000, "crests/l11.png"), ("나", "", None, "")]


def test_emblem_key_forms():
    # 2026-10-06 목록의 네 종류(T17) — 크기 칸(medium/large)·CDN 주소가 달라도 같은 키
    k = ranker.emblem_key
    assert k(EMBLEM_CLUB) == "crests/l11.png" == k(EMBLEM_CLUB.replace("medium", "large").replace("fco.dn", "x"))
    assert k(EMBLEM_BOOST + "?v=3") == "teamcolorboost/4_l999867.png"
    assert k("https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/countries/largeflags/14.png") == "countries/14.png"
    assert k("https://ssl.nexon.com/s2/game/fc/online/obt/datacenter/teamcolor/tc_u_1.png") == "teamcolor/tc_u_1.png"
    assert k("") == "" and k("x.png") == ""


def _rows(*sns, start=1):
    return ranker.parse_rank_rows(_page(*(_full_row(start + i, s, f"n{s}") for i, s in enumerate(sns))))


def test_judge_page_table():
    p1, p2 = _rows(1, 2), _rows(3, 4, start=3)
    assert ranker.judge_page(1, p1, None) == "ok"
    assert ranker.judge_page(2, p2, p1) == "ok"
    assert ranker.judge_page(3, _rows(3, 4, start=3), p2) == "end"        # 앞 쪽 되풀이 = 목록 끝
    for page, rows, prev, err in [(1, [], None, ranker.RankerError),       # 1쪽 0행은 실패로 센다
                                  (7, [], p2, ranker.RankStructureError)]:  # 중간 쪽 0행
        try:
            ranker.judge_page(page, rows, prev)
            raise AssertionError(f"{page}쪽 0행을 정상으로 읽었다")
        except ranker.RankerError as e:
            assert type(e) is err, (page, type(e))   # 1쪽 0행은 '구조 변경'이라 단정하지 않는다(시즌 첫날일 수 있다)


def test_rank_structure_change_is_failure():
    # class 이름이 바뀌거나 data-sn 이 빠지면 행은 있는데 필수 칸이 빈다 — '정상'·'끝'이면 반쪽 스냅숏이 쌓인다
    renamed = ranker.parse_rank_rows(_page(_full_row(1, 1, "가"), _full_row(2, 2, "나")).replace(
        "name profile_pointer", "name profile"))
    no_sn = ranker.parse_rank_rows(_page(_full_row(1, 1, "가"), _full_row(2, None, "나")))
    assert renamed and no_sn, "행 자체를 못 잘랐다 — 아래 검사가 공허하다"
    for rows in (renamed, no_sn):
        try:
            ranker.judge_page(2, rows, _rows(9))
            raise AssertionError("구조가 바뀐 쪽을 정상으로 읽었다")
        except ranker.RankStructureError:
            pass


class _RankRes:
    def __init__(self, text="", status=200, history=(), date="Sun, 04 Oct 2026 13:42:06 GMT"):
        self.text, self.status_code, self.history = text, status, list(history)
        self.headers = {"Date": date}

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


def test_fetch_rank_rows_classifies_responses():
    import requests
    orig_get, orig_on = ranker._session.get, config.WEB_DATA
    config.WEB_DATA = True

    def case(res_or_exc):
        def get(*a, **k):
            if isinstance(res_or_exc, Exception):
                raise res_or_exc
            return res_or_exc
        ranker._session.get = get
        try:
            return ranker.fetch_rank_rows(1)
        except ranker.RankerError as e:
            return e
    try:
        ok = case(_RankRes(_page(_full_row(1, 1, "가"))))
        assert isinstance(ok, ranker.RankPageResult) and len(ok.rows) == 1 and ok.date.startswith("Sun"), ok
        empty = case(_RankRes("<div>바뀐 구조</div>"))
        assert isinstance(empty, ranker.RankPageResult) and empty.rows == [], empty   # 0행 판정은 judge_page
        for res, kind in [(_RankRes(status=403), ranker.RankBlocked), (_RankRes(status=429), ranker.RankBlocked),
                          (_RankRes('<script src="/cdn-cgi/challenge-platform/x"></script>'), ranker.RankBlocked),
                          (requests.ConnectionError("x"), ranker.RankOffline),
                          (_RankRes(status=500), ranker.RankerError),
                          (_RankRes(_page(_full_row(1, 1, "가")), history=[object()]), ranker.RankerError),
                          (_RankRes('<div class="fc_logo_inspection">점검 진행 중</div>'), ranker.RankerError)]:
            got = case(res)
            assert type(got) is kind, (res, got)          # 하위 종류가 섞이면 차단·연결 안 됨 판정이 틀어진다
    finally:
        ranker._session.get, config.WEB_DATA = orig_get, orig_on


def test_web_get_caps_concurrency():
    import threading
    import time as _t
    now = peak = 0
    lock = threading.Lock()

    class _S:
        def get(self, url, **kw):
            nonlocal now, peak
            with lock:
                now += 1
                peak = max(peak, now)
            _t.sleep(0.05)
            with lock:
                now -= 1
            return url
    ts = [threading.Thread(target=ranker.web_get, args=(_S(), "u")) for _ in range(20)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert peak == config.RANK_MAX_CONCURRENT, peak     # 20개를 한꺼번에 불러도 8 — 상한이 없으면 20


def test_save_env_atomic_and_retries():
    import shutil
    import tempfile
    orig_path, orig_replace, orig_retry = config.ENV_PATH, os.replace, config.ENV_WRITE_RETRY
    tmp = Path(tempfile.mkdtemp())
    config.ENV_PATH = tmp / ".env"
    config.ENV_WRITE_RETRY = (3, 0)
    calls = []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) <= fails:
            raise PermissionError("다른 실행본이 열고 있음")
        orig_replace(src, dst)
    try:
        config.ENV_PATH.write_text("KEEP=한글값\nFIFA_X=0\n", encoding="utf-8")
        os.replace, fails = flaky, 2
        config._save_env("FIFA_X", "1")
        assert len(calls) == 3, calls                                     # 두 번 막혔다 세 번째에 바뀜
        assert config.ENV_PATH.read_text(encoding="utf-8").splitlines() == ["KEEP=한글값", "FIFA_X=1"]
        calls.clear()
        fails = 99
        try:
            config._save_env("FIFA_X", "2")
            raise AssertionError("끝내 못 바꿨는데 조용히 넘어갔다")
        except PermissionError:
            pass
        assert len(calls) == 4, calls                                     # 처음 + 다시 3번
        assert "FIFA_X=1" in config.ENV_PATH.read_text(encoding="utf-8")  # 실패해도 원래 파일은 그대로
        assert list(tmp.iterdir()) == [config.ENV_PATH], list(tmp.iterdir())  # 임시 파일이 안 남는다
    finally:
        os.replace, config.ENV_PATH, config.ENV_WRITE_RETRY = orig_replace, orig_path, orig_retry
        os.environ.pop("FIFA_X", None)
        shutil.rmtree(tmp, ignore_errors=True)


# ── 변이 전수 측정 보강(2026-10-02, docs/mutation) ─────────────────────────
# 판정을 뒤집어도 초록이던 줄들. 기대값은 전부 손으로 셌다 — 코드로 다시 계산하면 같은 실수를 같이 한다.
def _m(day, result, opp="가", gf=1, ga=0, hour=12, **kw):
    """합성 경기 하나 — 날짜는 2026-09-xx/10-xx(day 가 30 넘으면 10월로)."""
    d = datetime(2026, 9, day, hour) if day <= 30 else datetime(2026, 10, day - 30, hour)
    return models.MatchSummary(match_id=f"{day}-{hour}-{opp}", match_date=d, match_type=52,
                               my_nickname="나", opponent=opp, result=result, my_goals=gf,
                               opp_goals=ga, possession=50, shoot_total=0, shoot_effective=0,
                               pass_try=0, pass_success=0, rating=0.0, **kw)


def test_score_shows_shootout_only_when_there_was_one():
    assert _m(1, "승", gf=1, ga=1, my_shootout=4, opp_shootout=3).score == "1 : 1 (승부차기 4:3)"
    assert _m(1, "승", gf=2, ga=1).score == "2 : 1"


def test_opponent_stats_counts_each_result():
    ms = [_m(5, "승", "가"), _m(4, "무", "가"), _m(3, "패", "가"), _m(2, "몰수승", "가"), _m(1, "패", "나")]
    got = {o.nickname: (o.games, o.win, o.draw, o.lose) for o in models.opponent_stats(ms)}
    assert got == {"가": (4, 2, 1, 1), "나": (1, 0, 0, 1)}, got
    assert [o.nickname for o in models.opponent_stats(ms)] == ["가", "나"]  # 많이 붙은 순


def test_filter_matches_takes_recent_n_first_then_conditions():
    """57 K1 — 최근 n경기 **안에서** 거른다(거른 뒤 n 이 아니다) · '모름' 칸(-1)은 구단가치를 모르는 상대만 · 순서 그대로."""
    ms = [_m(9 - i, "승", opp) for i, opp in enumerate(["가", "나", "다", "가", "나"])]
    form = {m.match_id: ("4-2-3-1" if m.opponent != "나" else "4-4-2") for m in ms}
    value = {"가": 0, "나": 1}            # 다 = 모름
    f = models.filter_matches
    assert f(ms) == ms and f(ms, None) == ms
    assert f(ms, 2) == ms[:2]
    got = f(ms, 3, "4-2-3-1", lambda m: form[m.match_id])
    assert [m.opponent for m in got] == ["가", "다"], got        # 최근 3경기 중 — 넷째 '가' 는 범위 밖
    assert [m.opponent for m in f(ms, None, None, None, 0, value.get)] == ["가", "가"]
    assert [m.opponent for m in f(ms, None, None, None, -1, value.get)] == ["다"]
    assert [m.opponent for m in f(ms, 4, "4-4-2", lambda m: form[m.match_id], 1, value.get)] == ["나"]


def test_match_formations_reads_my_side_only():
    def side(ouid, positions):
        return {"ouid": ouid, "player": [{"spPosition": p, "spId": 1} for p in positions]}
    d = [{"matchId": "a", "matchInfo": [side("me", [0, 5, 3, 7, 10, 14, 25, 28]), side("op", [0, 25, 24])]},
         {"matchId": "b", "matchInfo": [side("op", [0, 5])]},          # 내 기록 없음 — 빠진다
         {"matchInfo": [side("me", [0])]}]                              # id 없음 — 빠진다
    assert st.match_formations(d, "me") == {"a": "3-1-1-0-1"}, st.match_formations(d, "me")


def test_current_streak_by_kind():
    cs = models.current_streak
    assert cs([_m(3, "패"), _m(2, "패"), _m(1, "승")]) == ("패", 2)
    assert cs([_m(3, "무"), _m(2, "무"), _m(1, "패")]) == ("무", 2)
    assert cs([_m(3, "몰수승"), _m(2, "승"), _m(1, "패")]) == ("승", 2)
    assert cs([]) == ("", 0) and cs([_m(1, "오류")]) == ("", 0)


def test_longest_streaks_draw_breaks_run():
    seq = ["승", "승", "무", "승", "패", "패", "패", "승"]          # 날짜 순서대로
    ms = [_m(i + 1, r) for i, r in enumerate(seq)][::-1]          # 넘겨줄 땐 섞여 있어도 된다
    assert models.longest_streaks(ms) == (2, 3)
    assert models.longest_streaks([_m(1, "패"), _m(2, "승")]) == (1, 1)


def test_period_stats_groups_by_calendar():
    # 09-30(수) 승 · 10-01(목) 무 · 10-05(월) 패 2:3
    ms = [_m(30, "승", gf=2, ga=1), _m(31, "무", gf=1, ga=1), _m(35, "패", gf=2, ga=3)]
    rows = lambda days: [(p.label, p.win, p.draw, p.lose, p.goals_for, p.goals_against)  # noqa: E731
                         for p in models.period_stats(ms, days=days)]
    assert rows(30) == [("2026-10", 0, 1, 1, 3, 4), ("2026-09", 1, 0, 0, 2, 1)], rows(30)
    assert rows(7) == [("10/05~10/11", 0, 0, 1, 2, 3), ("09/28~10/04", 1, 1, 0, 3, 2)], rows(7)
    assert [r[0] for r in rows(1)] == ["2026-10-05", "2026-10-01", "2026-09-30"], rows(1)


def _p(sp, pos, **status):
    return {"spId": sp, "spPosition": pos, "spGrade": 1, "status": status}


def _d(day, res, me_players=None, opp_players=None, opp="상대", me_shots=(), opp_shots=(),
       division=None, hour=12, possession=50):
    """합성 경기 상세 — 내 ouid 는 'me'. res 는 내 결과.
    선수를 안 주면 "player" 키를 안 둔다 — 빈 목록(넥슨이 지운 쪽)은 빈 판이라 평균에서 빠진다(108 J1)."""
    mp = {} if me_players is None else {"player": list(me_players)}
    op = {} if opp_players is None else {"player": list(opp_players)}
    when = datetime(2026, 9, day, hour) if day <= 30 else datetime(2026, 10, day - 30, hour)
    opp_res = {"승": "패", "패": "승"}.get(res, res)
    return {"matchId": f"m{day}-{hour}-{opp}", "matchDate": when.isoformat(),
            "matchInfo": [
                {"ouid": "me", "nickname": "나", "division": division,
                 "matchDetail": {"matchResult": res, "possession": possession},
                 **mp, "shootDetail": list(me_shots)},
                {"ouid": "o", "nickname": opp, "matchDetail": {"matchResult": opp_res},
                 **op, "shootDetail": list(opp_shots)}]}


def test_champion_boundary_and_division_trend_skips_missing():
    assert [st.is_champion_or_above(x) for x in (800, 900, 901, None)] == [True, True, False, False]
    ds = [_d(3, "승", division=900), _d(2, "승"), _d(1, "패", division=1000)]
    ds[1]["matchInfo"][0]["division"] = None
    no_date = _d(4, "승", division=800)
    no_date["matchDate"] = ""
    assert [div for _, div in st.division_trend(ds + [no_date], "me")] == [1000, 900]


def test_opponent_squad_picks_that_opponent():
    ds = [_d(3, "승", opp="가", opp_players=[_p(1, 5)]), _d(2, "패", opp="나", opp_players=[_p(2, 5)]),
          _d(1, "무", opp="나", opp_players=[_p(3, 5)])]
    ds.insert(0, {"matchId": "x", "matchInfo": [{"ouid": "남"}]})  # 내가 없는 경기 — 건너뛴다
    players, _, res = st.opponent_squad(ds, "me", "나")
    assert [p["spId"] for p in players] == [2] and res == "패", (players, res)  # 가장 최근 '나' 경기
    assert st.opponent_squad(ds, "me", "다") is None
    # 내 스쿼드도 — 내가 없는 경기를 건너뛰고 가장 최근 경기
    ds[1]["matchInfo"][0]["player"] = [_p(50, 25)]
    mine, _, res = st.own_squad(ds, "me")
    assert [p["spId"] for p in mine] == [50] and res == "승", (mine, res)
    assert st.own_squad(ds[:1], "me") is None


def test_pitch_rows_top_to_bottom_left_to_right():
    # 4-2-3-1 류: GK · RB RCB LCB LB · RDM LDM · RAM CAM LAM · ST + 교체(28)·모르는 코드(99)는 빠진다
    codes = [0, 3, 4, 6, 7, 9, 11, 17, 18, 19, 25, 28, 99]
    rows = st.pitch_rows(codes)
    by_code = [[codes[i] for i in row] for row in rows]
    assert by_code == [[25], [19, 18, 17], [11, 9], [7, 6, 4, 3], [0]], by_code   # 빈 줄(미드)은 빠진다
    # 같은 줄의 RWB·RB(옛 좌표로 39px 차이) — 같은 줄의 칸 둘로
    assert [[codes2 for codes2 in r] for r in st.pitch_rows([2, 3])] == [[1, 0]]
    assert st.pitch_rows([]) == [] and st.pitch_rows([28, None, "x"]) == []


def test_squad_value_counts_unknown_separately():
    sv = st.squad_value([(100, 10), (None, 20), (50, None), (None, None)])
    assert (sv.value, sv.unknown, sv.salary, sv.salary_unknown) == (150, 2, 30, 2), sv


def test_key_players_goal_and_rating_with_min_games():
    A, B, C, D = 1, 2, 3, 4
    ds = [_d(10 - i, "승", [_p(A, 25, goal=1, spRating=6.0), _p(B, 18, spRating=7.0),
                            *([_p(C, 10, spRating=9.9, goal=3)] if i == 0 else []), _p(D, 5, spRating=8.0)])
          for i in range(10)]
    kp = st.key_players(ds, "me")
    assert kp.min_games == 3, kp.min_games   # 10경기 × 0.3
    assert [p.sp_id for p in kp.by_goal] == [A, C], [p.sp_id for p in kp.by_goal]   # 골 10 > 3, 골 0 은 안 든다
    # C 는 한 경기 9.9 — 문턱(3경기) 밑이라 평점 상위에서 빠진다
    assert [p.sp_id for p in kp.by_rating] == [D, B, A], [p.sp_id for p in kp.by_rating]


def test_aggregate_players_counts_results_position_and_gk():
    X, GK, SUB = 100, 200, 300
    air = {"aerialTry": 4, "aerialSuccess": 2, "passTry": 1}
    ds = [_d(3, "승", [_p(X, 25, **air), _p(GK, 0, **air), _p(SUB, 28)]),
          _d(2, "무", [_p(X, 25, **air), _p(GK, 0, **air)]),
          _d(1, "패", [_p(X, 5, **air), _p(GK, 0, **air)])]
    names = {0: "GK", 5: "CB", 25: "ST"}
    got = {s.sp_id: s for s in st.aggregate_players(ds, "me", pos_name=names.get)}
    assert SUB not in got, "벤치에만 있던 선수를 출전으로 셌다"
    x, gk = got[X], got[GK]
    assert (x.games, x.win, x.draw, x.lose) == (3, 1, 1, 1), (x.games, x.win, x.draw, x.lose)
    assert x.position == "ST" and gk.position == "GK", (x.position, gk.position)  # 가장 자주 선 자리
    # 공중볼%(50)는 필드 선수에게만 더한다 — 같은 기록이면 GK 가 정확히 그만큼 낮다
    assert abs((x.attack_power - gk.attack_power) - x.aerial_rate) < 1e-9 and x.aerial_rate == 50
    assert abs((x.defense_power - gk.defense_power) - x.aerial_rate) < 1e-9


def test_attack_defense_power_do_not_depend_on_sample_size():
    """비율이 같으면 출전 수와 상관없이 같은 값 — 승리 항이 출전 수로 한 번 더 나뉘면 적게 뛴 선수가 부푼다."""
    def stat(n):  # 같은 비율(승 60% · 경기당 골 0.5 · 패스 80% …)을 n 경기로
        return st.PlayerStat(1, "X", "ST", games=n, win=n * 6 // 10, goal=n // 2, assist=n // 10,
                             pass_try=n * 30, pass_success=n * 24, dribble_try=n * 10, dribble_success=n * 7,
                             tackle_try=n * 2, tackle=n, intercept=n, defending=n, block_try=n, block=n // 10 * 2)
    few, many = stat(10), stat(1000)
    assert abs(few.attack_power - many.attack_power) < 1e-6, (few.attack_power, many.attack_power)
    assert abs(few.defense_power - many.defense_power) < 1e-6, (few.defense_power, many.defense_power)
    # 승리 항은 승률을 따라간다(빠지지 않았다) — 승 60% 는 3점
    assert abs(few.attack_power - st.PlayerStat(1, "X", "ST", games=10, win=0, goal=5, assist=1,
               pass_try=300, pass_success=240, dribble_try=100, dribble_success=70).attack_power - 3) < 1e-6


def test_formation_stats_by_opponent_shape():
    four = [_p(i, 5) for i in range(4)] + [_p(9, 13), _p(10, 13), _p(11, 25)]
    ds = [_d(3, "승", opp_players=four), _d(2, "무", opp_players=four), _d(1, "패", opp_players=[])]
    got = {f.formation: (f.games, f.win, f.draw, f.lose) for f in st.formation_stats(ds, "me")}
    assert got == {"4-0-2-0-1": (2, 1, 1, 0), "0-0-0-0-0": (1, 0, 0, 1)}, got


def _shot(period, sec, result=3, sp=None, **kw):
    sd = {"goalTime": (period << 24) + sec, "result": result, "x": 0.9, "y": 0.5, **kw}
    if sp is not None:
        sd["spId"] = sp
    return sd


def test_result_breakdown_extra_time_and_goal_sides():
    ds = [_d(3, "승", me_shots=[_shot(2, 10)]),                       # 연장(구간 2) 골 → 연장 경기
          _d(2, "패", me_shots=[_shot(1, 30, result=1)], opp_shots=[_shot(1, 40)]),  # 유효슛은 골 아님
          _d(1, "무", me_shots=[_shot(0, 5)], opp_shots=[_shot(0, 6)])]
    rb = st.result_breakdown(ds, "me")
    assert (rb.extra, rb.normal) == ([1, 0, 0], [0, 1, 1]), (rb.extra, rb.normal)
    got = {k: (v.scored, v.conceded) for k, v in rb.periods.items()}
    assert got == {2: (1, 0), 1: (0, 1), 0: (1, 1)}, got


def test_clutch_first_goal_ties_and_comebacks():
    ds = [_d(4, "패", me_shots=[_shot(0, 100)], opp_shots=[_shot(0, 200), _shot(1, 5)]),  # 선제골 후 패
          _d(3, "승", me_shots=[_shot(1, 50)], opp_shots=[_shot(0, 300)]),               # 선제 실점 후 승
          _d(2, "무", me_shots=[_shot(0, 60)], opp_shots=[_shot(0, 60)]),                # 같은 시각 — 보류
          _d(1, "무")]                                                                   # 무득점
    cs = st.clutch_summary(ds, "me")
    assert (cs.first_scored, cs.first_conceded) == ([0, 0, 1], [1, 0, 0]), (cs.first_scored, cs.first_conceded)
    assert (cs.comeback_lose, cs.comeback_win, cs.goalless) == (1, 1, 2)


def test_clutch_skips_matches_whose_goal_log_misses_a_goal():
    """자책골은 슛 기록에 없다 — 점수판과 골 수가 다르면 선제골을 되짚지 않는다."""
    own = _d(2, "패", me_shots=[_shot(0, 100)], opp_shots=[_shot(1, 5)])  # 0:00 대의 상대 득점이 내 자책골
    own["matchInfo"][0]["shoot"] = {"goalTotalDisplay": 1, "ownGoal": 1}
    own["matchInfo"][1]["shoot"] = {"goalTotalDisplay": 2, "ownGoal": 0}
    ok = _d(1, "승", me_shots=[_shot(0, 100)])
    ok["matchInfo"][0]["shoot"] = {"goalTotalDisplay": 1}
    ok["matchInfo"][1]["shoot"] = {"goalTotalDisplay": 0}
    # 막지 않았다면: 점수판을 모르는 같은 경기는 '선제골 후 패'로 세어진다
    blind = copy.deepcopy(own)
    for p in blind["matchInfo"]:
        p.pop("shoot")
    assert st.clutch_summary([blind], "me").first_scored == [0, 0, 1]
    cs = st.clutch_summary([own, ok], "me")
    assert (cs.first_scored, cs.comeback_lose, cs.unreplayable) == ([1, 0, 0], 0, 1), \
        (cs.first_scored, cs.comeback_lose, cs.unreplayable)


def test_minute_buckets_extra_and_halves():
    ds = [_d(1, "승", me_shots=[_shot(2, 0), _shot(1, 0), _shot(0, 2999)], opp_shots=[_shot(3, 9)])]
    got = {b.label: (b.scored, b.conceded) for b in st.goal_minute_buckets(ds, "me") if b.scored or b.conceded}
    # 후반 0초 = 45분 → 45~60 · 전반 2999초(49분, 추가시간) → 30~45 에 남는다 · 구간 2·3 → 연장
    assert got == {"45~60": (1, 0), "30~45": (1, 0), "연장": (1, 1)}, got


def test_time_of_day_band_edges():
    ms = [_m(1, "승", hour=5), _m(2, "무", hour=6), _m(3, "패", hour=11), _m(4, "승", hour=12),
          _m(5, "패", hour=23)]
    ms.append(models.MatchSummary(**{**ms[0].__dict__, "match_id": "x", "match_date": None}))
    got = {b.label: (b.win, b.draw, b.lose) for b in st.time_of_day_rates(ms)}
    assert got == {"심야": (1, 0, 0), "오전": (0, 1, 1), "오후": (1, 0, 0), "저녁·밤": (0, 0, 1)}, got


def test_time_weekday_rates_midnight_and_weekday():
    from datetime import datetime as _dt
    base = _m(1, "승", hour=5)

    def at(i, res, when):
        return models.MatchSummary(**{**base.__dict__, "match_id": f"w{i}", "result": res, "match_date": when})
    # 2026-09-13 은 일요일 — 23:59 는 일·저녁, 자정 넘긴 00:00 은 월·심야
    ms = [at(1, "승", _dt(2026, 9, 13, 23, 59)), at(2, "패", _dt(2026, 9, 14, 0, 0)),
          at(3, "무", _dt(2026, 9, 14, 0, 30)), at(4, "승", _dt(2026, 9, 19, 12, 0)),
          at(5, "승", None)]
    grid = st.time_weekday_rates(ms)
    bands = [b[0] for b in st.TIME_BANDS]
    cell = lambda band, wd: (lambda c: (c.win, c.draw, c.lose))(grid[bands.index(band)][st.WEEKDAYS.index(wd)])  # noqa: E731
    assert cell("저녁·밤", "일") == (1, 0, 0) and cell("심야", "월") == (0, 1, 1) and cell("오후", "토") == (1, 0, 0)
    assert sum(c.games for row in grid for c in row) == 4, "날짜 없는 경기를 셌다"
    # 시간대 합이 time_of_day_rates 와 같다(두 화면이 같은 기준)
    assert [sum(c.games for c in row) for row in grid] == [b.games for b in st.time_of_day_rates(ms)]
    assert grid[0][0].label == "심야 월"


def _with(d, me_goals=0, opp_goals=0, opp_div=None):
    d["matchInfo"][0]["shoot"] = {"goalTotal": me_goals}
    d["matchInfo"][1]["shoot"] = {"goalTotal": opp_goals}
    d["matchInfo"][1]["division"] = opp_div
    return d


def test_division_stats_unknown_bucket_and_results():
    ds = [_with(_d(4, "승"), 2, 1, 900), _with(_d(3, "무"), 1, 1, 900), _with(_d(2, "패"), 0, 3),
          _with(_d(1, "오류"), 9, 9, 900)]
    got = {s.name: (s.win, s.draw, s.lose, s.goals_for, s.goals_against)
           for s in st.division_stats(ds, "me", name_of=lambda i: f"등급{i}")}
    assert got == {"등급900": (1, 1, 0, 3, 2), "미상": (0, 0, 1, 0, 3)}, got


def test_division_stats_by_my_division():
    # 내 등급과 상대 등급을 서로 다르게 — 같으면 기준을 바꿔 세도 숫자가 같아 안 잡힌다
    ds = [_with(_d(3, "승"), 2, 0, 800), _with(_d(2, "패"), 0, 1, 800), _with(_d(1, "무"), 1, 1, 900)]
    for d, mine in zip(ds, (900, 900, None)):
        d["matchInfo"][0]["division"] = mine
    name = lambda i: f"등급{i}"  # noqa: E731
    mine = {s.name: (s.win, s.draw, s.lose, s.goals_for, s.goals_against)
            for s in st.division_stats(ds, "me", name_of=name, by_mine=True)}
    assert mine == {"등급900": (1, 0, 1, 2, 1), "미상": (0, 1, 0, 1, 1)}, mine  # 승·무·패·득실은 그대로 내 쪽
    opp = {s.name: (s.win, s.draw, s.lose) for s in st.division_stats(ds, "me", name_of=name)}
    assert opp == {"등급800": (1, 0, 1), "등급900": (0, 1, 0)}, opp


def test_possession_band_edges():
    # 무·패 개수를 다르게(2:1) — 같으면 둘을 바꿔 세도 숫자가 같아 안 잡힌다(재측정에서 실제로 그랬다)
    ds = [_with(_d(i + 1, r, possession=p), 1, 0) for i, (p, r) in enumerate(
        [(39, "승"), (40, "무"), (50, "무"), (60, "패"), (61, "승"), (0, "승")])]
    got = {b.label: (b.win, b.draw, b.lose) for b in st.possession_stats(ds, "me")}
    assert got == {"열세": (1, 0, 0), "균형": (0, 2, 1), "우세": (1, 0, 0)}, got  # 0 은 무기록이라 뺀다


def test_shot_buckets_on_target_distance_and_enough():
    S = st.Shot
    # 막힌 유효슛 2 · 빗나감 1 · 골 1 — 유효슛과 빗나감 개수를 다르게(같으면 바꿔 세도 안 잡힌다)
    shots = [S(0.9, 0.5, st.SHOT_ON_TARGET, "일반", False, False, 0.1),
             S(0.9, 0.5, st.SHOT_ON_TARGET, "일반", False, False, 0.1),
             S(0.9, 0.5, 2, "일반", False, False, 0.1), S(0.9, 0.5, st.SHOT_GOAL, "일반", False, False, 0.1)]
    b = st._bucketize(shots, lambda s: "x")["x"]
    assert (b.shots, b.goals, b.on_target) == (4, 1, 3), (b.shots, b.goals, b.on_target)
    b.shots = st.MIN_BUCKET_SHOTS
    assert b.enough
    b.shots -= 1
    assert not b.enough
    orig = st.shot_distance_m
    try:
        st.shot_distance_m = lambda s: st.FAR_SHOT_M          # 딱 25m 는 먼 쪽
        assert st._distance_label(shots[0]) == st.DIST_FAR
        st.shot_distance_m = lambda s: st.FAR_SHOT_M - 0.01
        assert st._distance_label(shots[0]) == st.DIST_MID
    finally:
        st.shot_distance_m = orig
    # 골대 바로 앞일수록 기대득점이 높다(0.1m 칸 0 · 5.25m 칸 1)
    assert st.shot_xg(0.999, 0.5, True, 1) > st.shot_xg(0.95, 0.5, True, 1) > 0.3


def test_position_group_edges_and_opponent_positions():
    assert [st._position_group_rank(p) for p in (0, 1, 8, 9, 19, 20, 27)] == [3, 2, 2, 1, 1, 0, 0]
    opp_a = [_p(11, 25), _p(12, 5), _p(13, 28), {"spId": "x", "spPosition": 5}]  # SUB·이상한 값 제외
    ds = [_d(3, "승", opp="가", opp_players=opp_a), _d(2, "승", opp="가", opp_players=[_p(11, 25)]),
          _d(1, "승", opp="나", opp_players=[_p(21, 25), _p(22, 0)])]
    got = [(r.pos_code, r.sp_id, r.count, r.total) for r in st.opponent_position_players(ds, "me")]
    # 공격(25) → 수비(5) → GK(0) 순 · 25 자리는 11번이 3경기 중 2번
    assert got == [(25, 11, 2, 3), (5, 12, 1, 1), (0, 22, 1, 1)], got
    only_ga = [(r.pos_code, r.count, r.total) for r in st.opponent_position_players(ds, "me", nicknames={"가"})]
    assert only_ga == [(25, 2, 2), (5, 1, 1)], only_ga


_LU_SYM = [0, 3, 4, 6, 7, 10, 12, 16, 18, 24, 26]    # 4-1-2-1-2 — 좌우 짝이 다 있다(RM·LM · RS·LS …)
_LU_ASYM = [0, 3, 4, 6, 7, 10, 12, 13, 18, 24, 26]   # 같은 4-1-2-1-2 인데 오른쪽 RM·RCM 만 있고 왼쪽 짝이 없다
_LU_424 = [0, 3, 4, 6, 7, 9, 11, 20, 22, 24, 26]     # 4-2-0-0-4
_LU_3142 = [0, 4, 5, 6, 10, 12, 13, 15, 16, 24, 26]  # 3-1-4-0-2
_LU_5032 = [0, 2, 4, 5, 6, 8, 13, 14, 15, 24, 26]    # 5-0-3-0-2


def _lineup(positions, base=1000):
    """선발 11명(카드 번호 = base + 자리 — 같은 base 면 경기가 달라도 같은 카드) + 교체 한 명."""
    return [_p(base + pos, pos) for pos in positions] + [_p(9, 28)]


def test_opponent_formations_order_label_and_scope():
    ds = ([_d(1 + i, "승", opp="가", opp_players=_lineup(_LU_SYM)) for i in range(2)]
          + [_d(3 + i, "승", opp="가", opp_players=_lineup(_LU_ASYM)) for i in range(3)]     # 같은 줄 구성 — 합쳐 센다
          + [_d(6 + i, "승", opp="가", opp_players=_lineup(_LU_424)) for i in range(2)]
          + [_d(8, "승", opp="나", opp_players=_lineup(_LU_424)),
             _d(9, "승", opp="다", opp_players=[])])                                          # 탈주(선발 없음)는 안 센다
    got = [(f.formation, f.games, f.total, f.label) for f in st.opponent_formations(ds, "me")]
    assert got == [("4-1-2-1-2", 5, 8, "4-1-2-1-2"), ("4-2-0-0-4", 3, 8, "4-2-4")], got
    assert abs(st.opponent_formations(ds, "me")[0].rate - 62.5) < 1e-9
    only = [(f.formation, f.games, f.total) for f in st.opponent_formations(ds, "me", nicknames={"가"})]
    assert only == [("4-1-2-1-2", 5, 7), ("4-2-0-0-4", 2, 7)], only
    # 경기 수가 같으면 표기 글자 순 — 순서가 매번 같다
    tie = [_d(1, "승", opp="가", opp_players=_lineup(_LU_5032)), _d(2, "승", opp="가", opp_players=_lineup(_LU_3142))]
    assert [f.formation for f in st.opponent_formations(tie, "me")] == ["3-1-4-0-2", "5-0-3-0-2"]
    assert st.formation_label("4-1-4-0-1") == "4-1-4-1" and st.formation_label("0-0-0-0-0") == "0-0-0-0-0"


def test_formation_lineup_symmetric_and_at_most_eleven():
    """같은 포메이션 안에서 가장 흔한 자리 구성 하나 — 좌우가 맞는 것을 먼저(사용자: RM 과 LAM 처럼 양쪽이 다른 줄이면 안 된다)."""
    sym = [_d(1 + i, "승", opp="가", opp_players=_lineup(_LU_SYM)) for i in range(2)]
    asym = [_d(3 + i, "승", opp="가", opp_players=_lineup(_LU_ASYM, base=2000)) for i in range(3)]   # 더 흔하지만 한쪽뿐
    ds = sym + asym
    assert st.common_lineup(ds, "me", "4-1-2-1-2") == tuple(sorted(_LU_SYM))
    got = st.opponent_position_players(ds, "me", formation="4-1-2-1-2")
    assert {r.pos_code for r in got} == set(_LU_SYM) and len(got) == 11, sorted(r.pos_code for r in got)
    assert all(r.total == 2 and r.count == 2 for r in got), [(r.pos_code, r.count, r.total) for r in got]
    assert 13 not in {r.pos_code for r in got} and 16 in {r.pos_code for r in got}
    # 좌우 맞는 구성이 하나도 없으면 가장 흔한 것(좌우 무시)
    assert st.common_lineup(asym, "me", "4-1-2-1-2") == tuple(sorted(_LU_ASYM))
    # 선발이 11명이 안 되는 경기(탈주)는 구성을 정하지 못한다 — 더 많아도 온전한 쪽
    short = [_d(10 + i, "승", opp="가", opp_players=_lineup(_LU_SYM[1:])) for i in range(3)]   # GK 없는 10명 — 같은 포메이션
    full = [_d(14, "승", opp="가", opp_players=_lineup(_LU_SYM))]
    assert st.common_lineup(short + full, "me", "4-1-2-1-2") == tuple(sorted(_LU_SYM))
    assert st.common_lineup(short, "me", "4-1-2-1-2") == tuple(sorted(_LU_SYM[1:]))             # 그것뿐이면 그 경기라도
    # 없는 포메이션 · 닉네임으로 거른 뒤 없음
    assert st.common_lineup(ds, "me", "9-9-9-9-9") is None
    assert st.opponent_position_players(ds, "me", formation="9-9-9-9-9") == []
    assert st.opponent_position_players(ds, "me", nicknames={"없는"}, formation="4-1-2-1-2") == []
    # 인자를 안 주면 예전 그대로 — 자리 구성이 달라도 모든 자리가 나온다(13 도 16 도)
    assert {r.pos_code for r in st.opponent_position_players(ds, "me")} >= {13, 16}


def test_mirror_pairs_are_mutual_and_same_line():
    for a, b in st._MIRROR.items():
        assert st._MIRROR[b] == a, (a, b)
        assert st._POS_LINE[a] == st._POS_LINE[b], (a, b)
    # 짝이 빠지면 그 자리만 있는 구성이 "좌우 맞음"으로 뽑히는데, 위 두 검사는 짝이 모자란 것을 못 본다(Opus 리뷰 · 변이 7건 통과) —
    # 오른쪽 R·왼쪽 L 짝 10쌍을 손으로 적은 표와 통째로 맞댄다(자리 코드: 2 RWB 3 RB 4 RCB 9 RDM 12 RM 13 RCM 17 RAM 20 RF 23 RW 24 RS)
    right_left = {2: 8, 3: 7, 4: 6, 9: 11, 12: 16, 13: 15, 17: 19, 20: 22, 23: 27, 24: 26}
    assert st._MIRROR == {**right_left, **{v: k for k, v in right_left.items()}}, sorted(st._MIRROR.items())
    # 짝이 없는 자리(SW 1 · CB 5 · CDM 10 · CM 14 · CAM 18 · CF 21 · ST 25 · GK 0)는 홀로 있어도 좌우 맞음
    assert st._symmetric((0, 1, 5, 10, 14, 18, 21, 25))
    assert not st._symmetric((23,)) and not st._symmetric((27,)) and not st._symmetric((12, 19))   # RW 만 · LW 만 · RM+LAM


def test_opponent_cards_usage_and_my_results():
    """N7(2.4.1) — 자리마다 카드 전부 · 사용률 분모 = 그 자리가 나온 판 · 내 승·무·패 · 교체 명단·같은 경기 겹침 뺌."""
    ds = [_d(4, "승", opp="가", opp_players=[_p(11, 25), _p(12, 5), _p(13, 28), _p(11, 25)]),   # 같은 (자리, 카드) 겹침
          _d(3, "패", opp="가", opp_players=[_p(11, 25)]),
          _d(2, "무", opp="나", opp_players=[_p(21, 25), _p(22, 0)]),
          _d(1, "몰수승", opp="나", opp_players=[_p(21, 25)]),
          _d(5, "승", opp="다", opp_players=[_p(21, 25), _p(31, 25)])]    # 같은 자리 둘(투톱) — 자리 판은 한 번
    got = st.opponent_cards(ds, "me")
    assert list(got) == [25, 5, 0], list(got)                    # 공격 → 수비 → GK
    c21, c11, c31 = got[25]                                      # 만난 판 많은 순
    assert (c11.sp_id, c11.met, c11.pos_games, c11.win, c11.draw, c11.lose) == (11, 2, 5, 1, 0, 1), c11
    assert (c21.sp_id, c21.met, c21.win, c21.draw, c21.lose) == (21, 3, 2, 1, 0), c21
    assert c31.met == 1 and c11.usage == 40.0 and c11.win_rate == 50.0
    assert 28 not in got
    only = st.opponent_cards(ds, "me", nicknames={"나"})
    assert [c.sp_id for c in only[25]] == [21] and only[25][0].pos_games == 2


def test_team_color_stats_counts_and_values_once_per_opponent():
    ms = [_m(4, "승", "가"), _m(3, "무", "가"), _m(2, "패", "나"), _m(1, "승", "몰라")]
    colors = {"가": "레알", "나": "레알"}
    values = {"가": 10, "나": 30}
    got = st.team_color_stats(ms, colors.get, team_value_of=values.get)
    assert [(s.team_color, s.games, s.win, s.draw, s.lose) for s in got] == [("레알", 3, 1, 1, 1)]
    assert sorted(got[0].team_values) == [10, 30], "같은 상대 팀가치를 두 번 셌다"
    assert st.team_color_stats(ms, colors.get)[0].team_values == []   # 팀가치 함수가 없으면 비운다


def test_finishing_assists_only_on_goals_with_valid_assister():
    me_shots = [_shot(0, 1, result=3, sp=1, assist=True, assistSpId=2),
                _shot(0, 2, result=3, sp=1, assist=True, assistSpId=None),
                _shot(0, 3, result=1, sp=1, assist=True, assistSpId=2)]
    got = {p.sp_id: (p.goals, p.assists) for p in st.finishing_ranking([_d(1, "승", me_shots=me_shots)], "me")}
    assert got == {1: (2, 0), 2: (0, 1)}, got


def test_shot_assist_position_only_when_flagged_with_coords():
    shots = [_shot(0, 1, result=3, assist=True, assistX=0.7, assistY=0.4),
             _shot(0, 2, result=3, assist=True),                          # 좌표 없음
             _shot(0, 3, result=3, assist=False, assistX=0.6, assistY=0.5),  # 어시 아님 — 좌표가 와도 버린다
             _shot(0, 4, result=1, assist=True, assistX=0.3, assistY=0.2)]   # 유효슛(골 아님)도 값은 싣는다
    got = [(s.assist_x, s.assist_y) for s in st.shot_map([_d(1, "승", me_shots=shots)], "me").shots]
    assert got == [(0.7, 0.4), (None, None), (None, None), (0.3, 0.2)], got


def _with_pass(d, **pas):
    d["matchInfo"][0]["pass"] = pas
    return d


def test_pass_style_shares_rates_and_win_lose():
    ds = [_with_pass(_d(5, "승"), shortPassTry=10, shortPassSuccess=9, throughPassTry=10, throughPassSuccess=5),
          _with_pass(_d(4, "패"), shortPassTry=30, shortPassSuccess=30, longPassTry=10, longPassSuccess=2),
          _with_pass(_d(3, "무"), shortPassTry=20, shortPassSuccess=10),
          _with_pass(_d(2, "승"), passTry=50, passSuccess=40),           # 종류 필드 없음 — 건너뛴다
          _with_pass(_d(1, "오류"), shortPassTry=99, shortPassSuccess=99)]  # 승무패 아님 — 안 센다
    ps = st.pass_style(ds, "me")
    assert (ps.all.games, ps.win.games, ps.lose.games, ps.skipped) == (3, 1, 1, 1), \
        (ps.all.games, ps.win.games, ps.lose.games, ps.skipped)
    short = ps.all.kinds[0]
    assert short.name == "짧은 패스" and (short.tries, short.success) == (60, 49), (short.tries, short.success)
    assert ps.all.total == 80 and abs(ps.all.share(short) - 75.0) < 1e-9   # 6종 합 대비
    assert abs(ps.all.per_game(short) - 20.0) < 1e-9
    through_win = ps.win.kinds[4]
    assert through_win.name == "스루 패스" and through_win.rate == 50.0 and ps.win.share(through_win) == 50.0
    assert ps.lose.kinds[4].tries == 0 and ps.lose.kinds[1].rate == 20.0   # 무승부는 이긴/진 쪽에 안 들어간다
    assert [k.name for k in ps.all.kinds] == [n for n, _ in st.PASS_KINDS]


def test_rating_trend_weeks_and_weak():
    X = 7
    # 9/28(월)~ 주에 세 경기(하나는 교체 대기만 — 안 센다), 10/5~ 주에 한 경기
    ds = [_d(30 + 6, "승", [_p(X, 25, spRating=8.0)]),
          _d(30, "패", [_p(X, 25, spRating=6.0)]),
          _d(29, "승", [_p(X, 25, spRating=7.0)]),
          _d(28, "승", [_p(X, 28)]),
          _d(27, "승", [_p(X, 25, spRating=9.9)])]   # 9/27(일) — 그 앞 주
    weeks = st.rating_trend(ds, "me", X)
    got = [(w.week_start.isoformat(), w.games, round(w.rating, 2)) for w in weeks]
    assert got == [("2026-09-21", 1, 9.9), ("2026-09-28", 2, 6.5), ("2026-10-05", 1, 8.0)], got
    assert all(w.weak for w in weeks)   # 다섯 경기 미만
    # 경계 — 정확히 기준 경기 수인 주는 흐리지 않는다(기준 미만만)
    n = st.PLAYER_RATING_MIN_GAMES
    edge = [_d(28 + i % 7, "승", [_p(X, 25, spRating=7.0)], hour=10 + i // 7) for i in range(n)]
    assert [w.games for w in st.rating_trend(edge, "me", X)] == [n]
    assert not st.rating_trend(edge, "me", X)[0].weak
    assert st.rating_trend(edge[:-1], "me", X)[0].weak
    assert st.rating_trend(ds, "me", 999) == []


def test_recent_ratings_q1():
    # 88 Q1 — 카드마다 뛴 판의 최근 n판 평점(오래된 판부터). 목록은 최신순으로 준다(앱과 같게)
    X, Y = 7, 8
    ds = [_d(5, "승", [_p(X, 25, spRating=8.0), _p(Y, 28)]),          # Y 는 벤치(기록 없음) — 안 센다
          _d(4, "패", [_p(X, 25, spRating=0.0), _p(Y, 28, spRating=6.5)]),   # X 평점 0(몰수·오류) — 뺀다 · Y 는 교체로 뛰었다
          _d(3, "승", [_p(X, 25, spRating=6.0), _p(X, 26, spRating=9.9)]),   # 같은 카드 둘 — 한 판에 한 번(먼저 것)
          _d(2, "승", [_p(X, 25, spRating=7.0)]),
          _d(1, "승", [_p(X, 25, spRating=5.5)])]
    got = st.recent_ratings(ds, "me", 10)
    assert got == {X: [5.5, 7.0, 6.0, 8.0], Y: [6.5]}, got
    # n 판만 — 가장 최근 쪽이 남는다
    assert st.recent_ratings(ds, "me", 2)[X] == [6.0, 8.0], st.recent_ratings(ds, "me", 2)
    assert st.recent_ratings(ds, "me", 0) == {}
    # 시각을 모르는 판은 뺀다 · 들어오는 순서와 무관(시각 순)
    no_time = _d(6, "승", [_p(X, 25, spRating=9.0)])
    no_time["matchDate"] = ""
    assert st.recent_ratings(list(reversed(ds)) + [no_time], "me", 10)[X] == [5.5, 7.0, 6.0, 8.0]
    # 같은 시각이면 목록 뒤(옛것)가 먼저
    a, b = _d(9, "승", [_p(X, 25, spRating=6.0)]), _d(9, "패", [_p(X, 25, spRating=7.0)], opp="둘")
    assert st.recent_ratings([a, b], "me", 10)[X] == [7.0, 6.0]
    # 기본 판 수는 config
    many = [_d(1 + i, "승", [_p(X, 25, spRating=5.0 + i / 10)]) for i in range(config.Q1_SPARK_N + 3)]
    assert len(st.recent_ratings(many, "me")[X]) == config.Q1_SPARK_N


def _ranker(spid, po, **status):
    return {"spid": spid, "spPosition": po, "status": status, "createDate": "2026-10-05T17:30:00"}


def test_ranker_values_are_per_game():
    """랭커 값은 이미 경기당 평균이다(실측 — matchCount 20 이면 0.05 단위) — matchCount 로 또 나누면 조용히 틀린다."""
    r = _ranker(1, 25, shoot=0.75, goal=0.4, passTry=10.0, passSuccess=9.0, dribbleTry=0, matchCount=20)
    n, day, vals = st.ranker_values(r)
    assert (n, day) == (20, "2026-10-06")   # 원문 10-05T17:30 은 UTC(63) = KST 10-06 02:30 — 넥슨 실값 꼴이라 입력은 그대로
    assert vals["슛"] == 0.75 and vals["골"] == 0.4, vals
    assert vals["패스 성공률"] == 90.0 and vals["드리블 성공률"] == 0.0, vals
    assert st.ranker_values(None) is None and st.ranker_values(_ranker(1, 2, shoot=1, matchCount=0)) is None


def test_ranker_compare_uses_most_played_position_only():
    C, D = 11, 22
    ds = [_d(3, "승", [_p(C, 25, shoot=2, passTry=10, passSuccess=8), _p(D, 5, tackle=3)]),
          _d(2, "패", [_p(C, 25, shoot=4, passTry=10, passSuccess=10), _p(D, 28, tackle=9)]),  # D 교체 대기 — 자리 없음
          _d(1, "무", [_p(C, 20, shoot=9)])]                                            # C 의 덜 선 자리
    assert st.ranker_targets(ds, "me") == [(C, 25), (D, 5)]
    assert st.ranker_targets(ds, "me", limit=1) == [(C, 25)]
    rows = st.ranker_compare(ds, "me", {(C, 25): _ranker(C, 25, shoot=1.5, passTry=4, passSuccess=2, matchCount=8),
                                        (D, 5): None})
    c, d = rows
    assert (c.sp_id, c.pos, c.games) == (C, 25, 2)
    assert c.mine["슛"] == 3.0 and c.mine["패스 성공률"] == 90.0, c.mine   # 20 자리 경기(슛 9)는 안 섞인다
    assert c.ranker["슛"] == 1.5 and c.ranker["패스 성공률"] == 50.0 and c.ranker_games == 8, c.ranker
    assert (d.games, d.mine["태클"], d.ranker, d.ranker_games) == (1, 3.0, {}, 0)


def test_match_day_needs_full_date():
    assert st._match_day({"matchDate": "2026-10-02T01:00:00"}).isoformat() == "2026-10-02"   # 원문 UTC(63) = KST 10시
    assert st._match_day({"matchDate": "2026-10-01T15:00:00"}).isoformat() == "2026-10-02"   # KST 자정 딱
    assert st._match_day({"matchDate": "2026-10-02"}) is None   # 날짜만 — 시각 없이는 KST 날을 모른다(63 4판 · 실데이터엔 없다)
    assert st._match_day({"matchDate": "2026-10-0"}) is None and st._match_day({}) is None


# ── 넥슨 API 클라이언트 — 재시도·캐시(변이 4순위, 2026-10-02) ─────────────────────────────
class _Res:
    def __init__(self, status, body=None):
        self.status_code, self._body, self.text = status, body, ""

    def json(self):
        return self._body


class _Seq:
    """session.get 대역 — 정한 순서대로 응답(또는 예외)을 낸다."""

    def __init__(self, *items):
        self.items, self.calls = list(items), 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        it = self.items.pop(0)
        if isinstance(it, Exception):
            raise it
        return it


def _api_with(*items):
    import nexon_api
    api = nexon_api.FCOnlineAPI("k")
    api._session = _Seq(*items)
    return api


def test_api_retries_only_transient_errors():
    import nexon_api
    import requests
    orig = nexon_api.time.sleep
    nexon_api.time.sleep = lambda s: None       # 실제로 기다리지 않는다
    try:
        api = _api_with(_Res(429), _Res(200, {"ok": 1}))
        assert api._get("/x") == {"ok": 1} and api._session.calls == 2
        # 재시도로 넘어간 429 도 센다 — 로더가 이걸 보고 동시 요청을 줄인다(개발 단계 키 초당 5건)
        assert api.throttled == 1, api.throttled
        api = _api_with(_Res(500), _Res(503), _Res(200, [1]))
        assert api._get("/x") == [1] and api._session.calls == 3
        assert api.throttled == 0, "429 가 아닌 오류를 호출 한도로 셌다"
        for items, status in (([_Res(429)] * 3, 429), ([_Res(400, {"error": {"name": "OPENAPI00004"}})], 400)):
            api = _api_with(*items)
            try:
                api._get("/x")
                raise AssertionError("실패인데 통과했다")
            except nexon_api.NexonAPIError as e:
                assert e.status == status and api._session.calls == len(items), (status, api._session.calls)
        err = requests.ConnectionError("끊김 url=/id?nickname=%EA%B5%AC")
        api = _api_with(err, _Res(200, {"ok": 2}))
        assert api._get("/x") == {"ok": 2}                      # 네트워크 오류도 다시 해 본다
        api = _api_with(err, err, err)
        try:
            api._get("/x")
            raise AssertionError("세 번 끊겼는데 통과했다")
        except nexon_api.NexonAPIError as e:
            assert e.code == nexon_api.NETWORK_CODE and api._session.calls == 3
            assert e.message == nexon_api.ERROR_MESSAGES[nexon_api.NETWORK_CODE], e.message
            assert "nickname" not in e.message and "끊김" not in e.message, "requests 원문을 화면 글로 넘겼다"
        api = _api_with(_Res(200, {"ouid": ""}))
        try:
            api.get_ouid("없음")
            raise AssertionError("빈 ouid 를 받아들였다")
        except nexon_api.NexonAPIError:
            pass
    finally:
        nexon_api.time.sleep = orig


def test_api_detail_and_meta_cache():
    import tempfile
    import shutil
    import nexon_api
    tmp = Path(tempfile.mkdtemp())
    try:
        api = nexon_api.FCOnlineAPI("k", cache_dir=tmp)
        api._session = _Seq(_Res(200, {"matchId": "abc"}))
        assert api.get_match_detail("abc") == {"matchId": "abc"}
        assert api.get_match_detail("abc") == {"matchId": "abc"} and api._session.calls == 1, "캐시를 안 썼다"
        (tmp / "bad.json").write_text("{깨짐", encoding="utf-8")
        assert api._cache_read("bad") is None                       # 깨진 캐시는 없는 셈
        no_cache = nexon_api.FCOnlineAPI("k")
        no_cache._session = _Seq(_Res(200, {"a": 1}), _Res(200, {"a": 1}))
        no_cache.get_match_detail("abc"), no_cache.get_match_detail("abc")
        assert no_cache._session.calls == 2                          # 캐시 폴더가 없으면 매번
        # 메타: 이번 주 갱신일 뒤에 쓴 캐시는 쓰고, 그 전 것은 버린다
        api._meta_write("spid", [{"id": 1}])
        assert api._meta_read("spid") == [{"id": 1}]
        # get_meta 도 캐시가 있으면 받지 않는다 — 받으러 가면 실패하게 막아 둔다
        orig_get = nexon_api.requests.get
        nexon_api.requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("캐시가 있는데 받으러 갔다"))
        try:
            assert api.get_meta("spid") == [{"id": 1}]
        finally:
            nexon_api.requests.get = orig_get
        edge = nexon_api._week_boundary().timestamp()                  # 딱 갱신 기준 시각에 쓴 캐시는 유효
        os.utime(tmp / "meta_spid.json", (edge, edge))
        assert api._meta_read("spid") == [{"id": 1}], "갱신 기준 시각에 쓴 캐시를 버렸다"
        old = (nexon_api._week_boundary() - timedelta(seconds=1)).timestamp()
        os.utime(tmp / "meta_spid.json", (old, old))
        assert api._meta_read("spid") is None, "지난 갱신일 이전 메타를 그대로 썼다"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_week_boundary_is_refresh_weekday_midnight():
    import nexon_api
    wd = nexon_api.META_REFRESH_WEEKDAY
    base = datetime(2026, 10, 5)                                   # 월요일
    on_day = base + timedelta(days=(wd - base.weekday()) % 7, hours=15)
    assert nexon_api._week_boundary(on_day) == on_day.replace(hour=0)
    assert nexon_api._week_boundary(on_day - timedelta(days=1)) == (on_day - timedelta(days=7)).replace(hour=0)


# ── 랭킹 한 사람 읽기·구단가치 표기(변이 4순위) ─────────────────────────────────────────
_RANK_HTML = ('<div class="tr"><span class="td rank_no">4,500</span>'
              '<span class="lv"><span class="txt">3823</span></span>'
              '<span class="name profile_pointer" data-sn="777001">닉</span>'
              '<span class="price" alt="9,356,900,000">93억 5,690만</span>'
              '<span class="td rank_r_win_point">3398.92</span>'
              '<span class="top">41.6%</span><span class="bottom">959<em>|</em>395<em>|</em>949</span>'
              '<span class="td team_color"><span class="ico_rank"><img src="https://x/live/externalAssets/common/'
              'crests/light/medium/l11.png" alt=""></span>'
              '<span class="inner">맨체스터  유나이티드 <small>(11명)</small></span></span></div>')


def _rank_from(html):
    orig_get, orig_on = ranker._session.get, config.WEB_DATA
    ranker._session.get = lambda *a, **k: _FakeRes(html)
    config.WEB_DATA = True
    try:
        return ranker.fetch_manager_rank("닉")
    finally:
        ranker._session.get, config.WEB_DATA = orig_get, orig_on


def test_fetch_manager_rank_reads_every_field():
    i = _rank_from(_RANK_HTML)
    assert (i.rank, i.level, i.team_value, i.team_value_text, i.elo) == (4500, 3823, 9356900000, "93억 5,690만", 3398.92)
    assert (i.win_rate, i.win, i.draw, i.lose) == ("41.6%", 959, 395, 949)
    assert i.team_color == "맨체스터 유나이티드" and i.ranked, i.team_color      # 겹친 공백 정리
    assert i.team_color_emblem == "crests/l11.png", i.team_color_emblem          # 검색 한 명 경로에도(T16)
    assert i.profile_sn == 777001, i.profile_sn
    out = _rank_from('<div>순위 내 포함되어 있지 않습니다</div>')
    assert not out.ranked and out.team_color == "" and out.team_value == 0       # 랭킹 밖은 빈 값
    try:
        _rank_from('<div class="fc_logo_inspection">점검 진행 중</div>')
        raise AssertionError("점검 페이지를 '랭킹 밖'으로 읽었다")
    except ranker.RankerError:
        pass


def test_format_team_value_units():
    f = ranker.format_team_value
    assert f(9356900000) == "93억 5,690만"
    assert f(10 ** 16 + 9631 * 10 ** 12) == "1경 9,631조"
    assert f(3 * 10 ** 8) == "3억"                      # 아래 단위가 0이면 붙이지 않는다
    assert f(10 ** 4) == "1만" and f(9999) == "9,999"    # 단위 경계 딱 1만
    assert f(5 * 10 ** 4 + 7) == "5만"                   # 마지막 단위(만) 아래는 없다


# ── DB 필터·시즌표 갱신·이미지 캐시(변이 4순위) ─────────────────────────────────────────
def test_store_match_type_filters_and_season_staleness():
    import tempfile
    import shutil
    import store
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = store.open_db(tmp / "t.db")
        ds = [_d(3, "승"), _d(2, "패"), _d(1, "무")]
        ds[0]["matchType"] = ds[1]["matchType"] = 52
        ds[2]["matchType"] = 50
        store.save_matches(conn, ds)
        assert store.match_count(conn, "me") == 3 and store.match_count(conn, "me", 52) == 2
        assert len(store.load_details(conn, "me")) == 3 and len(store.load_details(conn, "me", 50)) == 1
        assert store.known_ids(conn, "me", 50) == {ds[2]["matchId"]}
        a, b = store.date_range(conn, "me", 52)
        assert (a[:10], b[:10]) == ("2026-09-02", "2026-09-03"), (a, b)    # 50 경기(09-01)는 빠진다
        assert store.date_range(conn, "me")[0][:10] == "2026-09-01"
        # 시즌표: 비어 있으면 낡음 → 방금 저장하면 새것 → TTL 지나면 낡음
        assert store.seasons_stale(conn)
        store.save_seasons(conn, [sn.Season(no=1, name="시즌 1", start=date(2026, 1, 1), end=date(2026, 3, 1))])
        assert not store.seasons_stale(conn)
        conn.execute("UPDATE seasons SET fetched_at = '2000-01-01T00:00:00'")
        assert store.seasons_stale(conn)
        conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_store_open_drops_bot_users():
    """카톡 봇(2026-10-05 삭제)이 남긴 표 — 채팅방·보낸 사람 이름이라 열 때 지운다."""
    import shutil
    import sqlite3
    import tempfile
    import store
    tmp = Path(tempfile.mkdtemp())
    try:
        path = tmp / "old.db"
        old = sqlite3.connect(path)
        old.execute("CREATE TABLE bot_users (room TEXT, sender TEXT, nickname TEXT, PRIMARY KEY (room, sender))")
        old.execute("INSERT INTO bot_users VALUES ('방', '사람', '닉')")
        old.commit()
        old.close()
        probe = sqlite3.connect(path)  # 지우지 않았다면 남아 있을 것 — 먼저 있는 걸 확인한다
        assert probe.execute("SELECT count(*) FROM bot_users").fetchone()[0] == 1
        probe.close()
        conn = store.open_db(path)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        conn.close()
        assert "bot_users" not in names, names
        assert "matches" in names
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_store_open_refreshes_query_stats():
    """통계가 없으면 계정별 경기 수 세기가 감독모드 경기 전체를 계정마다 훑는다(1만 경기·11계정 0.8초).
    open_db 가 PRAGMA optimize 로 통계를 채우는지 — 쌓인 뒤 다시 열 때 잰다."""
    import tempfile
    import shutil
    import sqlite3
    import store
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = store.open_db(tmp / "t.db")
        store.save_matches(conn, [_d(3, "승"), _d(2, "패"), _d(1, "무")])
        conn.close()
        raw = sqlite3.connect(tmp / "t.db")   # 전제: 저장만으로는 통계가 생기지 않는다
        has = lambda c: c.execute("SELECT name FROM sqlite_master WHERE name='sqlite_stat1'").fetchone() and \
            c.execute("SELECT count(*) FROM sqlite_stat1 WHERE tbl='matches'").fetchone()[0]  # noqa: E731
        assert not has(raw), "저장만 했는데 통계가 있다 — 이 테스트가 open_db 를 재지 못한다"
        raw.close()
        conn = store.open_db(tmp / "t.db")
        assert has(conn), "open_db 가 통계를 채우지 않았다"
        conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_store_open_from_threads_at_once():
    """검색은 넥슨 조회와 DB 읽기를 나란히 돌려 두 스레드가 거의 동시에 open_db 한다. 여는 순간의 설정(WAL 전환 ·
    표 만들기 · 통계)이 겹치면 "database is locked" 로 검색이 죽었다 — 새 DB 를 세 스레드가 열면 60번 중 56번."""
    import tempfile
    import shutil
    import sqlite3
    import threading
    import store
    fails = []
    for i in range(12):
        tmp = Path(tempfile.mkdtemp())
        bar = threading.Barrier(3)

        def work():
            bar.wait()
            try:
                store.open_db(tmp / "t.db").close()
            except sqlite3.OperationalError as e:
                fails.append((i, str(e)))

        ts = [threading.Thread(target=work) for _ in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        shutil.rmtree(tmp, ignore_errors=True)
    assert not fails, fails[:3]


def test_load_details_reads_in_date_order_without_sorting_payloads():
    """통계가 생기면 SQLite 는 계정 인덱스부터 골라 본문을 통째로 임시 정렬했다(1만 경기 SQL 0.7초 → 2.3초).
    load_details 가 (종류, 날짜) 인덱스로 읽는지 — 상대가 경기마다 다른 실제 모양으로 잰다."""
    import tempfile
    import shutil
    import store
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = store.open_db(tmp / "t.db")
        ds = []
        for i in range(60):
            d = _d(1 + i % 28, "승", hour=i % 24, opp=f"상대{i}")
            d["matchType"] = 52
            if i >= 20:
                d["matchInfo"][0]["ouid"] = f"x{i % 7}"   # 다른 계정의 경기
            d["matchInfo"][1]["ouid"] = f"opp{i}"         # 상대는 경기마다 다르다
            ds.append(d)
        store.save_matches(conn, ds)
        conn.close()
        conn = store.open_db(tmp / "t.db")                 # 여기서 통계가 생긴다
        plain = ("SELECT m.payload FROM matches m JOIN match_players p ON p.match_id = m.match_id"
                 " WHERE p.ouid = ? AND m.match_type = ? ORDER BY m.match_date DESC")
        plan = lambda sql, args=(): " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))  # noqa: E731
        assert "TEMP B-TREE" in plan(plain, ("me", 52)), "전제: 인덱스를 안 정하면 임시 정렬이 나와야 한다"
        ran = []
        conn.set_trace_callback(ran.append)
        got = store.load_details(conn, "me", 52)
        conn.set_trace_callback(None)
        sql = next(s for s in ran if "payload" in s)
        assert "TEMP B-TREE" not in plan(sql), plan(sql)
        assert len(got) == 20 and [d["matchDate"] for d in got] == sorted(
            (d["matchDate"] for d in ds[:20]), reverse=True)
        # 멈추기 — stop 이 참이면 거기서 끊고 읽은 데까지만(미리 읽기를 버릴 때)
        n = []
        assert store.load_details(conn, "me", 52, stop=lambda: n.append(1) or len(n) > 5) == got[:5]
        conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_image_fetch_cache_and_failures():
    import tempfile
    import shutil
    import images
    import requests

    class _Img:
        def __init__(self, status, content):
            self.status_code, self.content = status, content

    tmp = Path(tempfile.mkdtemp())
    calls = []

    def respond(status, content):
        def get(url, timeout=None, headers=None):
            calls.append(url)
            if status is None:
                raise requests.ConnectionError("끊김")
            return _Img(status, content)
        return get

    orig = images._session.get
    try:
        cases = [  # (함수, 인자)
            (images.fetch, (101,)),
            (images.fetch_division_icon, (3,)),
            (images.fetch_url, ("https://x/a.png",)),
        ]
        for fn, args in cases:
            for status, content in ((404, b"x"), (200, b""), (None, b"")):   # 실패는 전부 None, 파일 없음
                images._session.get = respond(status, content)
                assert fn(*args, tmp) is None, (fn.__name__, status, content)
            images._session.get = respond(200, b"PNG")
            p = fn(*args, tmp)
            assert p is not None and p.read_bytes() == b"PNG", fn.__name__
            n = len(calls)
            images._session.get = respond(500, b"")                        # 캐시가 있으면 묻지 않는다
            assert fn(*args, tmp) == p and len(calls) == n, fn.__name__
        assert images.fetch_url("", tmp) is None
    finally:
        images._session.get = orig
        shutil.rmtree(tmp, ignore_errors=True)


# ── 설정 — exe 로 묶였을 때의 경로·데이터 폴더·옛 위치 이관(변이 4순위) ──────────────────
def test_config_paths_when_frozen_and_data_dir_order():
    import tempfile
    import shutil
    saved = (getattr(sys, "frozen", None), getattr(sys, "_MEIPASS", None), sys.executable,
             os.environ.get("FIFA_DATA_DIR"), os.environ.get("LOCALAPPDATA"))
    tmp = Path(tempfile.mkdtemp())
    try:
        sys.frozen, sys._MEIPASS, sys.executable = True, str(tmp / "_internal"), str(tmp / "app.exe")
        assert config._root() == tmp.resolve(), config._root()                 # exe 옆
        assert config.asset_path("a.ico") == tmp / "_internal" / "a.ico"        # 묶인 리소스는 _MEIPASS
        del sys._MEIPASS
        assert config.asset_path("a.ico") == config.ROOT / "a.ico"
        del sys.frozen
        assert config._root() == Path(config.__file__).resolve().parent         # 소스 실행은 소스 폴더
        os.environ["FIFA_DATA_DIR"] = str(tmp / "d")
        assert config._data_dir() == tmp / "d"                                  # 덮어쓰기가 먼저
        os.environ.pop("FIFA_DATA_DIR")
        os.environ["LOCALAPPDATA"] = str(tmp / "local")
        assert config._data_dir() == tmp / "local" / config.DATA_DIR_NAME
        os.environ.pop("LOCALAPPDATA")
        assert config._data_dir() == Path.home() / f".{config.DATA_DIR_NAME}"   # 윈도우가 아닐 때
    finally:
        for attr, v in (("frozen", saved[0]), ("_MEIPASS", saved[1])):
            if v is None:
                if hasattr(sys, attr):
                    delattr(sys, attr)
            else:
                setattr(sys, attr, v)
        sys.executable = saved[2]
        for k, v in (("FIFA_DATA_DIR", saved[3]), ("LOCALAPPDATA", saved[4])):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


def test_migrate_moves_only_missing_files():
    import tempfile
    import shutil
    tmp = Path(tempfile.mkdtemp())
    saved = config.ROOT, config.DATA_DIR
    try:
        config.ROOT, config.DATA_DIR = tmp / "src", tmp / "data"
        (tmp / "src").mkdir()
        (tmp / "data").mkdir()
        (tmp / "src" / ".env").write_text("옛", encoding="utf-8")
        (tmp / "src" / "fifa.db").write_text("옛db", encoding="utf-8")
        (tmp / "data" / "fifa.db").write_text("정본", encoding="utf-8")   # 이미 있으면 그쪽이 정본
        assert config._migrate_from_source() == [".env"]
        assert (tmp / "data" / ".env").read_text(encoding="utf-8") == "옛" and not (tmp / "src" / ".env").exists()
        assert (tmp / "data" / "fifa.db").read_text(encoding="utf-8") == "정본"
        assert (tmp / "src" / "fifa.db").exists(), "정본이 있는데 옛 DB 를 옮겨 덮었다"
    finally:
        config.ROOT, config.DATA_DIR = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_stat_color_bucket_edges():
    import playerinfo as pi
    floors = [f for f, _ in pi.STAT_COLOR_BUCKETS]
    for i, f in enumerate(floors[:-1]):                     # 딱 하한이면 그 색, 하나 아래면 다음 색
        assert pi.stat_color(f) == pi.STAT_COLOR_BUCKETS[i][1], f
        assert pi.stat_color(f - 1) == pi.STAT_COLOR_BUCKETS[i + 1][1], f - 1
    assert pi.stat_color(-5) == pi.STAT_COLOR_BUCKETS[-1][1]


# ── 선수 카드 파싱 — 실제 페이지(2026-10-03 받음, 슈바인슈타이거 WS)로 고정 ──────────────────
# 지어낸 HTML 은 정규식을 베낀 테스트가 된다 — 넥슨이 페이지를 바꾸면 이 자료를 새로 받는다.
def _pi_parse(kind):
    import playerinfo as pi
    html = (Path(_DIR) / f"{kind}_848121944.html").read_text(encoding="utf-8")

    class _R:
        text = html

        def raise_for_status(self):
            pass

    saved = (pi._session.get, pi._session.post, config.WEB_DATA)
    pi._session.get = pi._session.post = lambda *a, **k: _R()
    config.WEB_DATA = True
    try:
        return pi.fetch_player_info(848121944) if kind == "playerinfo" else pi.fetch_player_ability(848121944)
    finally:
        pi._session.get, pi._session.post, config.WEB_DATA = saved


def test_player_info_real_page():
    i = _pi_parse("playerinfo")
    assert (i.name, i.position, i.ovr, i.nation) == ("슈바인슈타이거", "CM", 119, "독일"), vars(i)
    assert (i.height, i.weight, i.body_type, i.strong_foot, i.weak_foot) == ("183cm", "79kg", "보통", "R5", "L3")
    assert (i.fame, i.skill_moves, i.skill_moves_max) == ("월드클래스", 3, 6)
    assert i.photo_url.startswith("https://") and "848121944" in i.photo_url
    assert i.nation_flag_url.endswith("/21.png") and i.season_icon_url.endswith("/WS.png")
    assert len(i.abilities) >= 30 and i.abilities["속력"] == 115 and i.abilities["슛 파워"] == 124
    assert i.prices[1] == "308,000 BP" and i.prices[0] == "-"
    assert i.traits and i.traits[0].name == "중거리 슛 선호" and i.traits[0].icon_url.endswith(".png")
    assert i.club_history[0].period == "2017 ~ 2019" and i.club_history[0].club == "시카고 파이어 FC"
    assert i.group_stats() == {"스피드": 114, "슛": 114, "패스": 121, "드리블": 118, "수비": 118, "피지컬": 118}


def test_player_ability_real_page():
    s = _pi_parse("playerability")
    assert s.ovr == 119
    # '드리블'은 요약과 개별 능력치에 같은 이름 — 요약은 첫 번째(118), 개별은 120
    assert s.groups == {"스피드": 114, "슛": 115, "패스": 120, "드리블": 118, "수비": 117, "피지컬": 118}, s.groups
    assert s.abilities["드리블"] == 120 and s.abilities["속력"] == 115
    assert (1010, "바이에른 뮌헨") in s.club_options and (0, "") not in s.club_options
    assert s.feature_options == [(20011, "독일 황금세대"), (40189, "바이언 첫번째 트레블")]
    assert s.enhance_options == [] and s.club_levels == []
    assert len(s.position_ovrs) == 16 and s.position_ovrs["CM"] == 119 and s.position_ovrs["GK"] == 33


def test_player_parsing_missing_parts():
    import playerinfo as pi
    assert pi._selector_items("<div>목록 없음</div>", "tdefault_wrap") == []
    # 능력치가 없는 분류는 평균을 내지 않는다(0 으로 나누거나 0 으로 보이지 않게)
    assert pi.PlayerInfo(sp_id=1, abilities={"속력": 100, "가속력": 90}).group_stats() == {"스피드": 95}
    assert pi.PlayerInfo(sp_id=1).group_stats() == {}


# ── 화면 ↔ 분석 경계(19단계, 2026-10-05) — 화면은 계산을 core_api 로만 ─────────────────────
UI_FILES = ("app_main.py", "dashboard.py", "widgets.py", "charts.py", "tray.py", "check_api.py")
CORE_MODULES = {"analysis", "stats", "models", "predict", "squad_timeline", "trade_book", "rankmeta", "habits", "records"}


def test_ui_reaches_analysis_only_through_core_api():
    import ast
    import core_api
    root = Path(__file__).resolve().parent.parent
    exported = set(core_api.__all__)
    # 목록과 실제 이름이 같다 — 지운 이름이 목록에 남거나, 가져오기만 하고 목록에 안 적은 게 없게
    present = {n for n in vars(core_api) if not n.startswith("_") and n != "annotations"}
    assert present == exported, sorted(present ^ exported)
    for f in UI_FILES:
        tree = ast.parse((root / f).read_text(encoding="utf-8"))
        aliases = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    assert a.name.split(".")[0] not in CORE_MODULES, f"{f}: import {a.name} — core_api 를 거친다"
                    if a.name == "core_api":
                        aliases.add(a.asname or a.name)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert mod.split(".")[0] not in CORE_MODULES, f"{f}: from {mod} import … — core_api 를 거친다"
                if mod == "core_api":
                    extra = {a.name for a in node.names} - exported
                    assert not extra, f"{f}: core_api 에 없는 이름 {extra}"
        used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name) and n.value.id in aliases}
        assert used <= exported, f"{f}: core_api 에 없는 이름 {sorted(used - exported)}"


def test_position_line_groups():
    # 선수 지표 포지션 글자색의 묶음 — 경계 코드마다(수미 9~11·공미 17~19 는 MF). SUB 28 은 없음.
    got = {c: st.position_line(c) for c in (0, 1, 8, 9, 11, 12, 16, 17, 19, 20, 27, 28, None, -1)}
    assert got == {0: "GK", 1: "DF", 8: "DF", 9: "MF", 11: "MF", 12: "MF", 16: "MF", 17: "MF",
                   19: "MF", 20: "FW", 27: "FW", 28: None, None: None, -1: None}, got


def test_aggregate_players_keeps_position_code():
    # 포지션 이름만 남기면 색을 못 정한다 — 이름을 고른 그 최빈 코드를 같이 남긴다
    ouid, _, details = _load()
    ps = st.aggregate_players(details, ouid, pos_name=lambda c: f"P{c}")
    assert ps and all(p.position == f"P{p.pos_code}" for p in ps), [(p.position, p.pos_code) for p in ps]


# ── 1.3.1 8단계 — 이동평균 · 하루 등급 · 슈챔 진입 · 시즌별 등급 ─────────────────
def _md(when: datetime, result: str):
    """아무 날짜의 합성 경기 — _m 은 9·10월만 만든다."""
    m = _m(1, result)
    return models.MatchSummary(**{**m.__dict__, "match_id": f"{when:%Y%m%d%H%M}-{result}", "match_date": when})


def test_moving_win_rate_calendar_window():
    mw = models.moving_win_rate
    d = lambda mo, dd, y=2026: date(y, mo, dd)  # noqa: E731
    # 창 경계 — 그날 포함 앞 6일(09-04)은 들고, 7일 전(09-03)은 뺀다
    ms = [_md(datetime(2026, 9, 3, 12), "승"), _md(datetime(2026, 9, 4, 12), "패"),
          _md(datetime(2026, 9, 10, 12), "승")]
    assert mw(ms, [d(9, 10)], min_n=1, mixed=False) == [50.0], mw(ms, [d(9, 10)], min_n=1, mixed=False)  # 3일 들면 66.7 · 4일 빼면 100
    # 가중 — 하루 1승(100%) · 다음 날 3패(0%) → 1/4 = 25%(날짜별 승률의 단순 평균이면 50%)
    ms = [_md(datetime(2026, 9, 1, 12), "승")] + [_md(datetime(2026, 9, 2, h), "패") for h in (10, 11, 12)]
    assert mw(ms, [d(9, 2)], min_n=1, mixed=False) == [25.0]
    # 경기 없는 날도 창으로 잰다 — 09-05 엔 경기가 없지만 09-01~09-05 가 창
    assert mw(ms, [d(9, 5)], min_n=1, mixed=False) == [25.0]
    # 표본 미달이면 None(선이 끊긴다) — min_n 은 부르는 쪽이 준다
    assert mw(ms, [d(9, 2)], min_n=5, mixed=False) == [None]
    assert mw(ms, [d(9, 2)], min_n=4, mixed=False) == [25.0]
    # 창에 경기가 하나도 없으면 None(0% 가 아니다)
    assert mw(ms, [d(9, 20)], min_n=1, mixed=False) == [None]
    # 연도가 바뀌는 창(12/28~01/03) — 12/27 은 빠진다
    ms = [_md(datetime(2025, 12, 27, 9), "승"), _md(datetime(2025, 12, 28, 9), "승"),
          _md(datetime(2026, 1, 3, 9), "패")]
    assert mw(ms, [date(2026, 1, 3)], min_n=1, mixed=False) == [50.0]
    # 오류(중단) 경기는 분모에 안 든다 — PeriodRate.games 와 같은 규칙
    ms = [_md(datetime(2026, 9, 1, 9), "승"), _md(datetime(2026, 9, 1, 10), "오류")]
    assert mw(ms, [d(9, 1)], min_n=1, mixed=False) == [100.0]
    # A6 — 섞인 묶음이면 무승부를 분모에서 뺀다(1승 1무 1패 → 50%, 한 집단이면 33.3%). 표본도 승패 판으로 센다
    ms = [_md(datetime(2026, 9, 1, h), r) for h, r in ((9, "승"), (10, "무"), (11, "패"))]
    assert mw(ms, [d(9, 1)], min_n=1, mixed=True) == [50.0]
    assert round(mw(ms, [d(9, 1)], min_n=1, mixed=False)[0], 1) == 33.3
    assert mw(ms, [d(9, 1)], min_n=3, mixed=True) == [None], "무승부까지 표본으로 셌다"
    assert round(mw(ms, [d(9, 1)], min_n=3, mixed=False)[0], 1) == 33.3


def test_win_rate_trend_counts_and_window_edge():
    # 하루 승·무·패를 따로 센다(섞인 묶음이면 무승부가 분모 밖) · 창은 최신 날 포함 days 일 — 경계 날(cutoff)도 든다
    ms = [_m(1, "승"), _m(2, "패"), _m(3, "승"), _m(3, "무", hour=13), _m(3, "패", hour=14), _m(3, "오류", hour=15)]
    got = models.win_rate_trend(ms, days=2)
    assert [p.day for p in got] == [date(2026, 9, 2), date(2026, 9, 3)], got   # 9/2 = cutoff — '>' 면 빠진다
    assert [(p.win, p.draw, p.lose) for p in got] == [(0, 0, 1), (1, 1, 1)], got
    assert got[-1].games == 3 and got[-1].mixed is False   # 오류는 안 센다 · _m 은 division 없음 → 한 집단


def test_win_rate_trend_points_carry_their_day():
    ms = [_m(1, "승"), _m(3, "패"), _m(3, "승", hour=13)]
    got = models.win_rate_trend(ms, days=30)
    assert [p.day for p in got] == [date(2026, 9, 1), date(2026, 9, 3)], got
    assert [p.label for p in got] == ["09/01", "09/03"]  # 라벨은 그대로


def test_window_of_quick_ranges():
    """76 빠른 범위 — 최신순 목록을 그대로 받아 자른다. 날은 오늘이 아니라 목록의 마지막 경기 날부터(U12)."""
    w = models.window_of
    # 최신순(9/5 → 9/1) · 9/3 엔 두 판(0시·23시 — 날 경계 양끝) · 날짜 없는 경기 하나
    ms = [_m(5, "승"), _m(4, "패"), _m(3, "승", hour=23), _m(3, "무", hour=0), _m(1, "패")]
    nodate = models.MatchSummary(**{**ms[0].__dict__, "match_id": "x", "match_date": None})
    assert w(ms) == ms and w(ms) is not ms                     # 전체 — 새 목록(부르는 쪽이 제자리 정렬해도 원본은 그대로)
    assert w(ms, "games", 2) == ms[:2]
    assert w(ms, "games", 99) == ms                            # 시즌에 N판이 안 되면 전부
    assert w(ms, "games", 0) == [] and w(ms, "games", -1) == []
    # 3일 = 9/5·9/4·9/3 — 9/3 0시 판도 든다('>' 면 빠진다) · 9/1 은 빠진다
    assert w(ms, "days", 3) == ms[:4], [m.match_id for m in w(ms, "days", 3)]
    assert w(ms, "days", 1) == ms[:1]
    # 마지막 경기 날 기준 — 오늘(이 테스트를 도는 날)이 몇 달 뒤여도 비지 않는다
    assert w(ms[2:], "days", 1) == ms[2:4], "오늘 기준으로 셌다"
    assert w([nodate] + ms, "days", 1) == ms[:1]               # 날짜 없는 판은 날 범위에서 뺀다
    assert w([], "days", 3) == [] and w(ms, "days", 0) == []
    assert w(ms, "all", 0) == ms                               # 모르는 종류가 아니라 전체


def test_division_runs_merge_and_season_cut():
    """66 G1 — 같은 등급이 이어진 경기는 한 칸 · 한 판짜리 구간도 한 칸 · since 앞은 뺀다(시즌 경계는 63 matchtime 의 KST)."""
    import habits
    t = lambda dd, h, mi=0: datetime(2026, 9, dd, h, mi)  # noqa: E731
    # 순서 섞임 · 900 사이에 한 판 800(슈챔에 올랐다 내려온 것 — 옛 하루 한 점 그림이 못 보던 것)
    pts = [(t(11, 9), 900), (t(10, 9), 1000), (t(10, 22), 900), (t(11, 10), 800), (t(11, 11), 900), (t(12, 9), 900)]
    got = habits.division_runs(pts)
    assert [(r.division, r.games) for r in got] == [(1000, 1), (900, 2), (800, 1), (900, 2)], got
    assert (got[1].start, got[1].end) == (t(10, 22), t(11, 9)) and got[2].start == got[2].end == t(11, 10)
    assert habits.division_runs([]) == []
    # 시즌 경계 — 원문 UTC 09-09 15:30 = KST 09-10 00:30 → 09-10 시작 시즌 안 · UTC 09-09 14:59 = KST 23:59 → 밖
    det = [{"matchId": "a", "matchDate": "2026-09-09T14:59:00", "matchInfo": [{"ouid": "me", "division": 1000}]},
           {"matchId": "b", "matchDate": "2026-09-09T15:30:00", "matchInfo": [{"ouid": "me", "division": 900}]},
           {"matchId": "c", "matchDate": "2026-09-10T01:00:00", "matchInfo": [{"ouid": "me"}]},          # 등급 없음 — 빠진다(M9)
           {"matchId": "d", "matchDate": "2026-09-10T02:00:00", "matchInfo": [{"ouid": "me", "division": 900}]}]
    got = habits.division_runs(st.division_trend(det, "me"), since=datetime(2026, 9, 10))
    assert [(r.division, r.games, r.start) for r in got] == [(900, 2, datetime(2026, 9, 10, 0, 30))], got


def test_division_entries_counts_each_climb():
    t = lambda h, mi=0: datetime(2026, 7, 5, h, mi)  # noqa: E731
    sc = st.SUPER_CHAMPION_DIVISION_ID
    assert sc == 800
    # R7 모양 — 하루에 오르내림 반복: 진입은 '바로 앞과 다르게 슈챔이 나온 경기'마다
    seq = [900, 900, 800, 800, 900, 800, 900, 900, 800]
    pts = [(t(9, i), div) for i, div in enumerate(seq)]
    entries, at_start = st.division_entries(pts)
    assert entries == [t(9, 2), t(9, 5), t(9, 8)], entries  # '처음 한 번만'이면 1개
    assert at_start is False
    # 입력 순서 무관
    assert st.division_entries(list(reversed(pts)))[0] == entries
    # 첫 경기가 이미 슈챔 — 진입으로 세지 않고 따로 알린다
    pts = [(t(9, 0), 800), (t(9, 1), 800), (t(9, 2), 900), (t(9, 3), 800)]
    entries, at_start = st.division_entries(pts)
    assert entries == [t(9, 3)] and at_start is True, (entries, at_start)
    # 날짜 없는 점은 건너뛴다 · 빈 입력
    assert st.division_entries([(None, 800), (t(9, 1), 900), (t(9, 2), 800)]) == ([t(9, 2)], False)
    assert st.division_entries([]) == ([], False)
    # 다른 등급을 물으면 그 등급으로
    assert st.division_entries([(t(9, 0), 1000), (t(9, 1), 900)], division=900) == ([t(9, 1)], False)


def test_season_divisions_follow_season_boundary():
    # 경계일 8시 경기는 새 시즌(시즌 3)에 · 그 전 새벽은 옛 시즌 — 표의 행과 같은 갈림
    a = _md(datetime(2026, 5, 28, 7, 59), "승")
    b = _md(datetime(2026, 5, 28, 8, 0), "패")
    c = _md(datetime(2026, 6, 10, 12), "승")
    e = _md(datetime(2026, 8, 1, 12), "승")  # 진행 중 — 등급 점 없음
    groups = sn.group_by_season(_SEASONS, [a, b, c, e], key=lambda m: m.match_date)
    pts = [(a.match_date, 1000), (b.match_date, 900), (c.match_date, 800)]
    got = st.season_divisions(pts, groups)
    assert [(s.no if s else None) for s, _ in groups] == [None, 89, 88]
    assert got == [None, (900, 800, 800), (1000, 1000, 1000)], got


# ── 팀컬러 효과표 · 엠블럼(2.2.1) ──────────────────────────────────────────────────────
# 픽스처: 실제 목록(2026-10-06 · 801개, 목록 구역만 공백을 줄여 gzip) · 상세 둘(단계 하나 · 넷 — 선수 검색 양식 앞까지) ·
# 선수 JSON 6명(넥슨 공개 카드 정보 — 개인 정보 없음)

def _tc_list_html() -> str:
    import gzip
    with gzip.open(os.path.join(_DIR, "teamcolor_list.html.gz"), "rt", encoding="utf-8") as f:
        return f.read()


def _tc_fixture(name: str) -> str:
    return Path(_DIR, name).read_text(encoding="utf-8")


class _TcRes:
    def __init__(self, text="", status=200):
        self.text, self.status_code = text, status


def _tc_with(responses):
    """ranker.web_get 을 바꿔 끼운다 — responses(url, params, kw) → _TcRes. 보낸 (url, params, kw) 를 모은다."""
    import contextlib
    import teamcolor
    sent = []

    @contextlib.contextmanager
    def ctx():
        orig, on = ranker.web_get, config.WEB_DATA
        ranker.web_get = lambda s, url, method="get", **kw: (sent.append((url, kw.get("params"), kw)),
                                                            responses(url, kw.get("params") or {}, kw))[1]
        config.WEB_DATA = True
        try:
            yield teamcolor, sent
        finally:
            ranker.web_get, config.WEB_DATA = orig, on
    return ctx()


def test_teamcolor_list_parse():
    import teamcolor
    items = teamcolor.parse_list(_tc_list_html())
    assert len(items) == 801, len(items)
    by_name: dict = {}
    for m in items:
        by_name.setdefault(m.name, []).append(m)
    dups = {n for n, v in by_name.items() if len(v) > 1}
    # 픽스처(10-06) 뒤에 둘로 갈린 두 쌍 — 그때는 클럽 엠블럼 하나뿐이었다(실제 목록과의 대조는 check_api)
    later = {"24 Energetic Player", "Champions of Europe"}
    assert all([m.emblem.split("/")[0] for m in by_name[n]] == ["crests"] for n in later)
    # 상수 = 실제 목록의 겹치는 이름(T3) · 쌍마다 강화 하나 + 클럽 하나(T17) · (엠블럼, 이름)은 전부 고유
    assert dups | later == set(config.TEAMCOLOR_DUP_NAMES) and not dups & later, (dups | later) ^ set(config.TEAMCOLOR_DUP_NAMES)
    for n in dups:
        assert sorted(m.emblem.split("/")[0] for m in by_name[n]) == ["crests", "teamcolorboost"], n
    assert len({(m.name, m.emblem) for m in items}) == 801
    assert len({m.label for m in items}) == 801, "label 이 겹치는 두 팀컬러를 가르지 못한다"
    # 글자 → 이름이 전부 되돌아온다 · 진짜 괄호 이름(T18)은 안 자른다
    assert all(teamcolor.name_of(m.label) == m.name for m in items)
    assert all(teamcolor.name_of(teamcolor.label(m.name, "")) == m.name for m in items)
    assert teamcolor.name_of("20시즌 울산 (ACL 우승)") == "20시즌 울산 (ACL 우승)"
    # 꼬리표 모양이어도 겹치는 이름이 아니면 진짜 이름이다 — 떼지 않는다
    assert teamcolor.name_of("리옹 (구분 전)") == "리옹 (구분 전)" and teamcolor.name_of("리옹 · 강화") == "리옹 · 강화"
    assert teamcolor.label("Spartan", "") == "Spartan (구분 전)" and teamcolor.is_unsplit("Spartan (구분 전)")
    assert teamcolor.label("맨체스터 유나이티드", "") == "맨체스터 유나이티드"   # 겹치지 않으면 엠블럼과 상관없이 이름
    m = next(m for m in items if m.id == 30007)
    assert (m.name, m.max_step, m.members, m.effects) == ("01-03 성남FC 리그3연패 베스트", 1, 5, ["골 결정력 +3", "슛 파워 +2"]), m


def test_teamcolor_list_half_broken_is_error():
    # 절반 넘게 못 읽으면 "형식이 바뀜" — 빈 목록이나 반쪽 목록을 "팀컬러 없음"으로 읽지 않는다
    import teamcolor
    html = _tc_list_html()
    chunks = html.split(teamcolor._ITEM_START)
    broken = teamcolor._ITEM_START.join(chunks[:1] + [c.replace("GetTeamColorDetail(", "X(") if i % 3 else c
                                                      for i, c in enumerate(chunks[1:])])
    for bad in (broken, "<div>바뀐 구조</div>"):
        try:
            teamcolor.parse_list(bad)
            raise AssertionError("반쪽 목록을 정상으로 읽었다")
        except teamcolor.TeamColorError as e:
            assert e.kind == "format", e.kind
    # 한 항목 실패는 그 항목만
    one = teamcolor._ITEM_START.join(chunks[:1] + [chunks[1].replace("GetTeamColorDetail(", "X(")] + chunks[2:])
    assert len(teamcolor.parse_list(one)) == 800


def test_teamcolor_detail_parse():
    import teamcolor
    desc, steps = teamcolor.parse_detail(_tc_fixture("teamcolor_detail_1005.html"))
    assert desc == "맨체스터 유나이티드 선수들로 구성된 팀컬러입니다.", desc
    assert [(s.step, s.members) for s in steps] == [(1, 3), (2, 6), (3, 8), (4, 11)], steps
    assert steps[2].effects == ["전체 능력치 +3", "가속력 +2", "중거리 슛 +1"], steps[2]   # "-" 칸은 빠진다
    _, one = teamcolor.parse_detail(_tc_fixture("teamcolor_detail_30007.html"))   # 단계 하나짜리는 class="level lvs1"
    assert [(s.step, s.members, s.effects) for s in one] == [(1, 5, ["골 결정력 +3", "슛 파워 +2"])], one
    # 강화 팀컬러는 class="level lvu1"(2026-10-19 실응답 — 몰랐을 때 다섯 개 전부 형식 실패)
    desc, enh = teamcolor.parse_detail(_tc_fixture("teamcolor_detail_10001.html"))
    assert desc == "8강 이상의 선수들로 구성된 팀컬러입니다.", desc
    assert [(s.step, s.members, s.effects) for s in enh] == [(1, 5, ["전체 능력치 +3"]), (2, 8, ["전체 능력치 +4"])], enh
    try:
        teamcolor.parse_detail("<div>바뀐 구조</div>")
        raise AssertionError("단계 없는 상세를 정상으로 읽었다")
    except teamcolor.TeamColorError as e:
        assert e.kind == "format"


def test_teamcolor_players_parse():
    import teamcolor
    ps = teamcolor.parse_players(_tc_fixture("teamcolor_players_1005.json"))
    assert len(ps) == 6 and ps[0].spid == 110226764 and ps[0].ovr == 122 and ps[0].pay == 43, ps[0]
    assert ps[0].position == "RW" and ps[0].prices[1] == 150000 and 0 not in ps[0].prices, ps[0]
    # 0번 칸·0·빈 값은 시세가 아니다(모르는 시세는 0 이 아니다) · 칸 번호 = 강화
    assert teamcolor.parse_prices("0|1,000|0||-|5,000") == {1: 1000, 5: 5000}
    for bad in ("<html>", '{"x": 1}', '{"players": 3}'):
        try:
            teamcolor.parse_players(bad)
            raise AssertionError(f"{bad}: 예외가 없다")
        except teamcolor.TeamColorError as e:
            assert e.kind == "format"
    assert [p.spid for p in teamcolor.parse_players('{"players": [{"spid": "x"}, {"spid": 7, "ovr": "9"}]}')] == [7]


def _tc_player(spid, ovr):
    import teamcolor
    return teamcolor.TeamColorPlayer(spid, f"p{spid}", "ST", ovr, 10)


def test_teamcolor_players_continue():
    import teamcolor
    page = config.TEAMCOLOR_PLAYERS_PAGE
    pool = [_tc_player(i, 130 - i // 30) for i in range(250)]   # OVR 마다 30명 — 쪽 경계에서 같은 OVR 이 겹친다
    calls = []

    def fetch(tid, cap):
        calls.append(cap)
        return [p for p in pool if cap is None or p.ovr <= cap][:page]

    have, done = teamcolor.more_players(1, [], fetch)
    assert len(have) == page and not done and calls == [None]
    while not done:
        new, done = teamcolor.more_players(1, have, fetch)
        assert new or done
        have += new
    assert [p.spid for p in have] == list(range(250)), "경계 OVR 에서 겹치거나 빠졌다"
    assert len({p.spid for p in have}) == 250
    # 같은 OVR 이 한 쪽(100명)을 넘으면 — 새 사람이 0 이라 상한을 1 내려 한 번 더(그 OVR 의 나머지는 못 받는다)
    same = [_tc_player(i, 120) for i in range(150)] + [_tc_player(1000 + i, 119) for i in range(5)]
    calls.clear()

    def fetch2(tid, cap):
        calls.append(cap)
        return [p for p in same if cap is None or p.ovr <= cap][:page]

    have, done = teamcolor.more_players(1, [], fetch2)
    new, done = teamcolor.more_players(1, have, fetch2)
    assert calls == [None, 120, 119] and [p.spid for p in new] == [1000 + i for i in range(5)] and done, (calls, new)
    # 받은 수 < 100 이면 끝 · 받은 게 다 겹치고 한 쪽보다 적으면 끝
    assert teamcolor.more_players(1, [], lambda t, c: [_tc_player(1, 100)]) == ([_tc_player(1, 100)], True)
    assert teamcolor.more_players(1, [_tc_player(1, 100)], lambda t, c: [_tc_player(1, 100)]) == ([], True)


def test_teamcolor_requests_header_and_redirect_is_error():
    # 상세·선수는 X-Requested-With 가 있어야 200(T4·T5 · U4) · 302 는 따라가지 않고 오류 · 200 이어도 오류 페이지 표시면 오류
    list_html = _tc_list_html()
    detail = _tc_fixture("teamcolor_detail_1005.html")
    players = _tc_fixture("teamcolor_players_1005.json")

    def ok(url, params, kw):
        import teamcolor
        return _TcRes({teamcolor.LIST_URL: list_html, teamcolor.DETAIL_URL: detail}.get(url, players))

    with _tc_with(ok) as (tc, sent):
        assert len(tc.fetch_list()) == 801
        assert len(tc.fetch_detail(1005)[1]) == 4
        assert len(tc.fetch_players(1005, 119)) == 6
        for url, params, kw in sent:
            assert kw.get("allow_redirects") is False, (url, kw)   # 넘김 주소(bulletin)엔 가지 않는다
        assert sent[0][2].get("headers") is None, "목록은 헤더 없이 된다(T1)"
        for _url, _p, kw in sent[1:]:
            assert kw["headers"] == {"X-Requested-With": "XMLHttpRequest"}, kw
        assert sent[1][1] == {"teamcolorid": 1005} and sent[2][1]["n4OvrMax"] == 119 and sent[2][1]["teamcolorid"] == 1005
        assert sent[2][1]["strPosition"] == "", "포지션 필터는 안 쓴다(T8)"
    for res, kind in ((_TcRes("", 302), "down"), (_TcRes("", 503), "down"), (_TcRes("", 429), "rate"),
                      (_TcRes('<a href="http://bulletin.nexon.com/nxk/error.html">'), "down"),
                      (_TcRes('<div class="fc_logo_inspection">'), "down")):
        with _tc_with(lambda u, p, k, r=res: r) as (tc, sent):
            try:
                tc.fetch_detail(1005)
                raise AssertionError(f"{res.status_code}: 예외가 없다")
            except tc.TeamColorError as e:
                assert e.kind == kind, (res.status_code, e.kind)


def test_team_colors_emblem_saved_with_time_and_old_version_rows():
    import sqlite3
    import tempfile
    import store
    tmp = Path(tempfile.mkdtemp())
    try:
        # 옛 DB(emblem 열 없음)를 열면 늘어난다
        old = sqlite3.connect(tmp / "f.db")
        old.execute("CREATE TABLE team_colors (nickname TEXT PRIMARY KEY, team_color TEXT NOT NULL,"
                    " team_value INTEGER, fetched_at TEXT NOT NULL)")
        old.execute("INSERT INTO team_colors VALUES ('옛', '리옹', 5, ?)", (datetime.now().isoformat(timespec="seconds"),))
        old.commit()
        old.close()
        c = store.open_db(tmp / "f.db")
        assert "emblem" in {r[1] for r in c.execute("PRAGMA table_info(team_colors)")}
        assert store.load_team_colors(c, ["옛"]) == {"옛": ("리옹", 5, "")}
        # 새 저장 — 넥슨 이름 + "시각\t키" · 엠블럼 없는 2칸 튜플도 받는다
        t = datetime.now().replace(microsecond=0)
        store.save_team_colors(c, {"가": ("Spartan", 7, "crests/l130634.png"), "나": ("리옹", 3)}, fetched_at=t)
        row = c.execute("SELECT team_color, emblem FROM team_colors WHERE nickname = '가'").fetchone()
        assert tuple(row) == ("Spartan", f"{t.isoformat()}\tcrests/l130634.png"), tuple(row)
        got = store.load_team_colors(c, ["가", "나"])
        assert got == {"가": ("Spartan", 7, "crests/l130634.png"), "나": ("리옹", 3, "")}, got
        # 옛 버전(2.1.1)의 저장 — emblem 은 그대로 두고 이름·시각만 바꾼다(같은 이름의 강화↔클럽 바뀜 포함) → 엠블럼 없음
        later = (t + timedelta(seconds=5)).isoformat()
        c.execute("INSERT INTO team_colors (nickname, team_color, team_value, fetched_at) VALUES ('가', 'Spartan', 7, ?)"
                  " ON CONFLICT(nickname) DO UPDATE SET team_color=excluded.team_color,"
                  " team_value=excluded.team_value, fetched_at=excluded.fetched_at", (later,))
        c.commit()
        assert store.load_team_colors(c, ["가"]) == {"가": ("Spartan", 7, "")}, "옛 버전이 바꾼 줄에 남의 엠블럼을 붙였다"
        c.close()
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def test_teamcolor_cache_ttl():
    import tempfile
    import store
    import teamcolor
    tmp = Path(tempfile.mkdtemp())
    try:
        c = store.open_db(tmp / "f.db")
        assert store.load_teamcolor_meta(c) == ([], False)
        items = teamcolor.parse_list(_tc_list_html())
        store.save_teamcolor_meta(c, items, "2026-10-01")
        rows, fresh = store.load_teamcolor_meta(c, date(2026, 10, 7))
        assert len(rows) == 801 and fresh, fresh                            # 6일 — 아직
        r = next(r for r in rows if r["id"] == 30007)
        assert r["effects"] == ["골 결정력 +3", "슛 파워 +2"] and r["emblem"] == "teamcolorboost/4_l981.png", r
        assert store.load_teamcolor_meta(c, date(2026, 10, 8))[1] is False  # 7일 — 낡음(그래도 준다)
        store.save_teamcolor_meta(c, items[:5], "2026-10-08")              # 통째로 바꾼다
        assert len(store.load_teamcolor_meta(c, date(2026, 10, 8))[0]) == 5
        assert store.load_teamcolor_steps(c, 1005) == ([], "", False)
        _, steps = teamcolor.parse_detail(_tc_fixture("teamcolor_detail_1005.html"))
        store.save_teamcolor_steps(c, 1005, steps, "2026-10-01")
        got, day, fresh = store.load_teamcolor_steps(c, 1005, date(2026, 10, 7))
        assert [s["step"] for s in got] == [1, 2, 3, 4] and day == "2026-10-01" and fresh
        assert got[3]["effects"] == ["전체 능력치 +4", "가속력 +3", "중거리 슛 +3"], got[3]
        assert store.load_teamcolor_steps(c, 1005, date(2026, 10, 8))[2] is False
        c.close()
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def test_teamcolor_players_feed_card_cache():
    # 급여 열만 — 기존 base_ovr·position·fetched_on 이 남아 칩의 need()(card_info_fresh)가 그대로다.
    # 줄이 없으면 낡은 것으로 넣어 칩이 OVR 을 다시 읽는다
    import tempfile
    import store
    tmp = Path(tempfile.mkdtemp())
    try:
        c = store.open_db(tmp / "f.db")
        store.save_card_info(c, 7, "가", "ST", 120, 30, "2026-10-05")
        store.save_card_salary(c, [(7, 33), (8, 20), (9, None)])
        info = store.load_card_info(c, [7, 8, 9])
        assert info[7] == {"name": "가", "position": "ST", "base_ovr": 120, "salary": 33, "fetched_on": "2026-10-05"}, info[7]
        assert store.card_info_fresh(c, 7, "2026-10-06", 30), "급여만 썼는데 칩이 다시 읽게 됐다"
        assert info[8]["salary"] == 20 and info[8]["base_ovr"] is None and 9 not in info, info
        assert not store.card_info_fresh(c, 8, "2026-10-06", 30), "OVR 없는 줄을 신선하다고 봤다"
        c.close()
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def test_team_color_baseline_and_opponents():
    import dataclasses
    ms = [dataclasses.replace(_md(datetime(2026, 9, 1, h), r), opponent=opp) for h, (r, opp) in enumerate(
        [("승", "가"), ("승", "가"), ("패", "나"), ("승", "다"), ("패", "밖"), ("패", "밖")])]
    colors = {"가": "X", "나": "X", "다": "Y"}
    stats_ = {s.team_color: s for s in st.team_color_stats(ms, colors.get)}   # 팀가치 인자 없이도 상대를 센다
    assert stats_["X"].opponents == {"가", "나"} and stats_["Y"].opponents == {"다"}, stats_
    # 기준 = 팀컬러를 아는 경기만(1만 위 밖 상대의 패가 빠진다)
    assert st.team_color_baseline(ms, colors.get) == (4, 75.0)
    assert st.team_color_baseline([], colors.get) == (0, 0.0)

# ── 2.6.1 A6 무승부 분모 — 섞인 묶음은 승÷(승+패) · 한 집단은 승÷전체 ───────────────────────

def _a6(fn):
    """A6 섞임 규칙 자체를 잰다 — 앱은 2026-10-19 부터 승÷전체(config.WIN_RATE_DRAWS_IN 켜짐)라 스위치를 끈 채로 돌린다."""
    def run():
        keep = config.WIN_RATE_DRAWS_IN
        config.WIN_RATE_DRAWS_IN = False
        try:
            fn()
        finally:
            config.WIN_RATE_DRAWS_IN = keep
    run.__name__ = fn.__name__
    return run


def test_win_rate_counts_draws_app_wide():
    """2026-10-19 사용자: 승률은 전부 무승부 포함(승÷전체). 판정 한 곳(is_mixed)이 스위치를 본다 — 섞인 묶음도 한 집단."""
    assert config.WIN_RATE_DRAWS_IN is True, "사용자가 고른 기본값이 바뀌었다"
    assert models.is_mixed([True, False, None]) is False, "섞인 묶음인데 무승부를 뺐다"
    assert models.win_pct(5, 2, 3, models.is_mixed([True, False])) == 50.0
    keep = config.WIN_RATE_DRAWS_IN
    try:   # 막지 않았으면: 스위치를 끄면 A6 섞임 규칙(승÷(승+패))으로 돌아간다 — 같은 자료가 다른 값
        config.WIN_RATE_DRAWS_IN = False
        assert models.is_mixed([True, False]) is True
        assert models.win_pct(5, 2, 3, models.is_mixed([True, False])) == 62.5
    finally:
        config.WIN_RATE_DRAWS_IN = keep


@_a6
def test_draw_possible_and_mixed_judgement():
    assert models.draw_possible(900, 1000) is True and models.draw_possible(1300, 1300) is True
    assert models.draw_possible(900, 800) is False            # 양쪽 다 챔스 이상 — 연장·승부차기
    assert models.draw_possible(900, None) is None and models.draw_possible(None, 900) is None
    assert models.draw_possible(901, 900) is True              # 경계: 900 은 챔스, 901 은 아래
    # None 은 판정에서 뺀다 — division 없는 한 판이 챔스 아래만 하는 계정의 식을 바꾸지 않게(1회차 [상])
    assert not models.is_mixed([True, True, None]) and not models.is_mixed([False, None])
    assert models.is_mixed([True, False]) and not models.is_mixed([]) and not models.is_mixed([None])
    assert models.win_pct(1, 1, 1, True) == 50.0 and round(models.win_pct(1, 1, 1, False), 1) == 33.3
    assert models.win_pct(0, 3, 0, True) == 0.0 and models.rated(0, 3, 0, True) == 0   # 분모 0
    assert models.rated(1, 1, 1, False) == 3 and models.is_weak(2, 3) and not models.is_weak(3, 3)
    try:
        models.win_pct(1, 0, 0, None)
    except ValueError:
        pass
    else:
        raise AssertionError("mixed 를 안 채운 승률이 조용히 옛 식으로 나왔다")
    # 예전 이름 그대로 stats 에서도(다른 모듈이 st.is_champion_or_above 를 쓴다)
    assert st.is_champion_or_above is models.is_champion_or_above and st.CHAMPION_DIVISION_ID == 900


def _combo_rows(details, ouid):
    """113 K2 — 픽스처 카드가 전부 같은 소속 하나인 재료."""
    import teamcolor_calc as tcc
    lines = tcc.my_lineups(details, ouid)
    spids = {i for ids in lines.values() for i in ids}
    extras = {s: {"sim_on": "2026-11-01", "club_tc": '[[1, "가"]]', "rel_tc": "[]"} for s in spids}
    return tcc.combo_rows(details, ouid, lines, tcc.material(extras, [(1, 1, 3)], [{"id": 1, "name": "가"}])).rows


@_a6
def test_every_rate_aggregate_fills_mixed():
    # 픽스처 4경기: 0003 만 상대가 챔스 아래(무승부 가능) — 섞인 묶음. 집계마다 mixed 가 bool 이고 True,
    # 값을 주면 그대로(견주는 자리가 합친 범위로 정한 값을 넘긴다). RATE_CLASSES 의 클래스를 전부 한 번씩 만든다
    ouid, _, details = _load()
    ms = [m for m in (models.parse_match(d, ouid) for d in details) if m]
    assert [m.draw_possible for m in ms].count(True) == 1, [m.draw_possible for m in ms]
    import rankmeta
    import squad_timeline as tl
    made = {
        "Stats": [models.summarize(ms)],
        "OpponentStat": models.opponent_stats(ms),
        "PeriodRate": models.win_rate_trend(ms, days=3650),
        "PeriodStat": models.period_stats(ms, days=1),
        "PlayerStat": st.aggregate_players(details, ouid),
        "FormationStat": st.formation_stats(details, ouid),
        "TimeBandRate": st.time_of_day_rates(ms),
        "StreakAfter": st.after_streak_rates(ms),
        "DivisionStat": st.division_stats(details, ouid),
        "PossessionBand": st.possession_stats(details, ouid),
        "TeamColorStat": st.team_color_stats(ms, lambda n: "X" if n else None),
        "OppCard": [c for rows in st.opponent_cards(details, ouid).values() for c in rows],
        "ResultBreakdown": [st.result_breakdown(details, ouid)],
        "ClutchSummary": [st.clutch_summary(details, ouid)],
        "Discipline": [st.discipline_stats(details, ouid)],
        "Window": [tl._Games(details, ouid).window(0, len(ms))],
        "OppBand": (lambda t: t.by_rank + t.by_gap)(
            rankmeta.opp_rank_table(details, ouid, {d["matchId"]: (200, 3) for d in details})),
        "ComboRow": _combo_rows(details, ouid),
    }
    assert set(made) == set(models.RATE_CLASSES), set(made) ^ set(models.RATE_CLASSES)
    for name, rows in made.items():
        assert rows, f"{name}: 픽스처로 줄이 안 생겼다 — 이 클래스는 재지 못한다"
        assert all(type(r).__name__ == name for r in rows), name
        assert all(r.mixed is True for r in rows), (name, [r.mixed for r in rows])
    # 주면 그대로 — 섞인 범위여도 False 를 받으면 승÷전체
    # 0004 몰수패가 패로 들어와 1승 1무 2패(108 U1 — 그 전엔 1승 1무 1패라 33.3 · 50.0)
    s = models.summarize(ms, False)
    assert s.mixed is False and s.win_rate == 25.0, s.win_rate
    assert round(models.summarize(ms).win_rate, 1) == 33.3, models.summarize(ms).win_rate
    assert all(r.mixed is False for r in st.division_stats(details, ouid, mixed=False))
    n, rate = st.team_color_baseline(ms, lambda n: "X" if n else None)
    assert (n, round(rate, 1)) == (3, 33.3), (n, rate)   # 섞임 식 승÷(승+패) — 0004 몰수패까지 1승 2패



def test_methods_xg_test_numbers_belong_to_this_grid():
    # XG_TEST_GAIN·CALIB 는 손으로 적은 문구라 xg_grid 를 다시 만들어도 그대로 남는다 — 새 표로 다시 재지 않은 낡은 숫자가
    # "얼마나 맞나" 문장에 실리는 길이다. 잰 격자의 생성일(XG_TEST_FOR)이 지금 격자와 다르면 빨개져 다시 재게 한다
    import methods
    assert methods.XG_TEST_FOR == xg_grid.GENERATED, (
        f"xg_grid 가 {xg_grid.GENERATED} 로 다시 만들어졌다 — tools/fit_xg.py 로 시험 경기 값을 다시 재고 "
        f"methods.XG_TEST_GAIN·XG_TEST_CALIB·XG_TEST_FOR 를 함께 고친다")


def test_methods_page_reads_its_numbers_from_the_constants():
    # 43단계 D2 — 글이 상수와 따로 놀면 거짓말이 된다. 상수를 바꾸면 글이 따라와야 한다(막지 않았으면 글은 그대로였을 것)
    import methods
    base = methods.page_html({900: "챔피언스"})
    assert f"{xg_grid.SHOT['shots']:,}" in base and xg_grid.GENERATED in base
    assert f"{xg_grid.PK_RATE:.0%}" in base and "챔피언스 15 FC" in base
    assert f"{config.OPP_SNAP_WINDOW_H}시간" in base and f"{config.OPP_MIN_KNOWN}판" in base
    saved, saved_min = config.FC_REWARDS, config.OPP_MIN_KNOWN
    try:
        config.FC_REWARDS = saved + ((date(2027, 1, 1), 900, 99),)      # 새 시작일 줄 — 가장 새 값이 글에 나와야
        assert "챔피언스 99 FC" in methods.page_html({900: "챔피언스"}) and "챔피언스 15 FC" not in methods.page_html({900: "챔피언스"})
        config.OPP_MIN_KNOWN = 77
        assert "77판" in methods.page_html()
    finally:
        config.FC_REWARDS = saved
        config.OPP_MIN_KNOWN = saved_min
    assert [t for t, _ in methods.sections()][:2] == ["승률", "기대득점(xG)"]
    # 143 — 주별 성적·그림 표시 절도 상수에서 읽는다
    keep143 = config.SPARK_TREND_GAP, config.DASH_RECENT_N, config.WEEK_BAND_EDGES
    try:
        assert "0.9 이상" not in methods.page_html() and "최근 33판" not in methods.page_html()
        config.SPARK_TREND_GAP, config.DASH_RECENT_N, config.WEEK_BAND_EDGES = 0.9, 33, (41.0, 46.0, 54.0, 59.0)
        page = methods.page_html()
        assert "0.9 이상" in page and "최근 33판" in page and "41%, 46%, 54%, 59%를 경계로" in page
    finally:
        config.SPARK_TREND_GAP, config.DASH_RECENT_N, config.WEEK_BAND_EDGES = keep143
    assert "결정력, 태클 성공, 유효슛당 골 셋" in methods.page_html(), "색 지표 셋이 habits.DIST_COLOR_KEYS 에서 안 왔다"


# ── 63단계: 넥슨 시각은 UTC → 앱은 KST(matchtime) ─────────────────────────────

def _t0_detail(raw: str, result: str = "승") -> dict:
    return {"matchId": raw, "matchType": 52, "matchDate": raw, "matchInfo": [
        {"ouid": "me", "nickname": "나", "division": 900, "matchDetail": {"matchResult": result}, "player": []},
        {"ouid": "op", "nickname": "너", "division": 900, "matchDetail": {"matchResult": "패"}, "player": []}]}


def test_matchtime_reads_nexon_utc_as_kst():
    import matchtime
    # 2026-10-25 실측: 원문 07:54:04 = 기준 화면 16:54:04 KST
    assert matchtime.parse("2026-10-25T07:54:04") == datetime(2026, 10, 25, 16, 54, 4)
    assert matchtime.parse("2026-10-24T15:30:00") == datetime(2026, 10, 25, 0, 30)   # UTC 15시 뒤 = KST 다음 날
    assert matchtime.parse("2026-10-24 15:30:00") == datetime(2026, 10, 25, 0, 30)   # 옛 공백 꼴
    assert matchtime.day("2026-10-24T14:59:59") == date(2026, 10, 24)
    assert matchtime.day("2026-10-24T15:00:00") == date(2026, 10, 25)
    for bad in ("2026-10-24", "", None, "2026-10-2", "x" * 19):   # 날짜만은 KST 날을 모른다(4판)
        assert matchtime.parse(bad) is None and matchtime.day(bad) is None, bad
    assert matchtime.label("2026-10-24T15:30:00") == "2026-10-25 00:30" and matchtime.label(None) == "-"
    assert matchtime.epoch("2026-10-24T15:30:00") == int(datetime(2026, 10, 24, 15, 30, tzinfo=timezone.utc).timestamp())
    # 경계 → 원문 꼴(소수초 없음) — datetime · 날짜만 · 소수초 ISO 셋 다(fill_opp_rank 의 cutoff 가 둘 다 온다)
    assert matchtime.raw_bound(datetime(2026, 10, 25, 0, 30)) == "2026-10-24T15:30:00"
    assert matchtime.raw_bound("2026-10-25") == "2026-10-24T15:00:00"
    assert matchtime.raw_bound(date(2026, 10, 25)) == "2026-10-24T15:00:00"
    assert matchtime.raw_bound("2026-10-25T00:30:00.250000") == "2026-10-24T15:30:00"
    for kst in (datetime(2026, 10, 25, 0, 30), datetime(2026, 1, 1, 8, 59, 59)):
        assert matchtime.parse(matchtime.raw_bound(kst)) == kst
    # 같은 초에서 원문 >= 경계가 참(문자열 비교)
    assert "2026-10-24T15:30:00" >= matchtime.raw_bound(datetime(2026, 10, 25, 0, 30))


def test_kst_day_boundaries_follow_matchtime():
    """화면이 보는 길마다 UTC 15:30 경기가 KST 다음 날로 — 오프셋을 0 으로 되돌리면 전부 FAIL."""
    import habits
    import rankcollect
    late = _t0_detail("2026-10-24T15:30:00")         # KST 10-25 00:30
    early = _t0_detail("2026-10-24T14:30:00", "패")   # KST 10-24 23:30
    m = models.parse_match(late, "me")
    assert m.match_date == datetime(2026, 10, 25, 0, 30) and m.date_text == "2026-10-25 00:30"
    rows = st.win_divisions([late, early], "me")
    assert (habits.club_day(rows, date(2026, 10, 25)).win, habits.club_day(rows, date(2026, 10, 25)).lose) == (1, 0)
    assert (habits.club_day(rows, date(2026, 10, 24)).win, habits.club_day(rows, date(2026, 10, 24)).lose) == (0, 1)
    assert [w for w, _ in st.division_trend([late], "me")] == [datetime(2026, 10, 25, 0, 30)]
    assert st._match_day(late) == date(2026, 10, 25)
    assert st.own_squad([late], "me")[1] == "2026-10-25 00:30"           # 상대 스쿼드 제목 — 원문이 아니라 KST 글
    assert st.opponent_squad([late], "me", "너")[1] == "2026-10-25 00:30"
    # 시즌 첫날 — 새 시즌 경계 5-28 08:00 KST 직전·직후(원문은 5-27 23:00 UTC 앞뒤)
    s_before = models.parse_match(_t0_detail("2026-05-27T22:59:00"), "me").match_date
    s_after = models.parse_match(_t0_detail("2026-05-27T23:01:00"), "me").match_date
    assert sn.season_of(_SEASONS, s_before) == _S2 and sn.season_of(_SEASONS, s_after) == _S3
    # N23 짝 — 스냅숏(KST)이 경기 KST 시각 ±1시간이면 그 스냅숏(원문 그대로 읽으면 9시간 어긋나 창 밖)
    snaps = [(1, datetime(2026, 10, 25, 1, 0), "2026-10-25"), (2, datetime(2026, 10, 24, 15, 0), "2026-10-24")]
    saved = config.OPP_SNAP_WINDOW_H
    try:
        config.OPP_SNAP_WINDOW_H = 2
        assert rankcollect._opp_snap_for(snaps, m.match_date)[0] == 1
    finally:
        config.OPP_SNAP_WINDOW_H = saved


def test_match_dates_bound_is_kst():
    """예측의 하루 경기 수 — 경계(KST)를 원문(UTC) 꼴로 바꿔 SQL 에 넣는다. 원문과 그대로 비교하면 KST 00~09시 경기가 빠진다."""
    import tempfile
    import store
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = store.open_db(tmp / "t.db")
        store.save_matches(conn, [_t0_detail("2026-10-24T15:30:00"), _t0_detail("2026-10-24T14:30:00", "패")])
        assert store.match_dates(conn, "me", "2026-10-25") == [datetime(2026, 10, 25, 0, 30)]
        assert sorted(store.match_dates(conn, "me", "2026-10-24T23:30:00")) == [datetime(2026, 10, 24, 23, 30),
                                                                               datetime(2026, 10, 25, 0, 30)]
        conn.close()
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


# ── 108 A 몰수패를 패로 · 빈 판을 평균에서 ──────────────────────────────────────

def test_forfeit_loss_counts_everywhere_108():
    """픽스처 0004(내 "오류" + 상대 몰수승)가 승무패를 세는 일곱 길에서 똑같이 패다."""
    import records
    import squad_timeline as tl
    ouid, _, details = _load()
    f1 = next(d for d in details if d["matchId"].endswith("0004"))
    me, opp = st._me_opp(f1, ouid)
    # 보호가 없을 때 — 원문으로 세면 이 판은 "오류"라 패가 하나 적다(1). 아래 일곱 길이 전부 2 여야 한다
    raw_lose = sum("패" in st._result_of(st._me_opp(d, ouid)[0]) for d in details)
    assert raw_lose == 1 and models.forfeit_loss(me, opp) and opp.get("division") is not None, raw_lose
    ms = [models.parse_match(d, ouid) for d in details]
    gk = st.opponent_cards(details, ouid).get(st.GK_POSITION) or []
    got = {
        "parse_match": models.summarize(ms).lose,
        "win_divisions": sum(w.outcome == "패" for w in st.win_divisions(details, ouid)),
        "division_stats": sum(s.lose for s in st.division_stats(details, ouid)),
        "records._games": sum(g.outcome == "패" for g in records._games(details, ouid)),
        "_Games": (lambda g: g.window(0, len(g)).lose)(tl._Games(details, ouid)),
        "formation_stats": sum(s.lose for s in st.formation_stats(details, ouid)),
        "opponent_cards": sum(c.lose for c in gk),
    }
    assert set(got.values()) == {2}, got
    # 양쪽 다 "오류"(중단)는 지금처럼 뺀다
    both = json.loads(json.dumps(f1))
    for p in both["matchInfo"]:
        p["matchDetail"]["matchResult"], p["matchDetail"]["matchEndType"] = "오류", 4
    assert models.parse_match(both, ouid).result == "오류"
    assert not st.win_divisions([both], ouid) and not records._games([both], ouid)


def _blank_side(p: dict) -> None:
    """넥슨이 나간 쪽을 지운 꼴(F13) — 선수 0명 · 슛·패스·태클·점유율·파울 0 · 골 기록 없음."""
    p["player"], p["shootDetail"] = [], []
    for k in ("shoot", "pass", "defence"):
        p[k] = {kk: 0 for kk in (p.get(k) or {})}
    md = p["matchDetail"]
    for k, v in list(md.items()):
        if isinstance(v, (int, float)) and k not in ("matchEndType", "seasonId"):
            md[k] = 0


def _blank_mix(details: list, ouid: str) -> list:
    """정상 경기 0002 를 셋으로 — 내 쪽만 · 상대만 · 양쪽 다 빈 판. 결과·종료 유형은 정상 그대로(F13 의 정상 + 빈 판 꼴)."""
    base = next(d for d in details if d["matchId"].endswith("0002"))
    out = []
    for i, sides in enumerate(((True, False), (False, True), (True, True))):
        g = json.loads(json.dumps(base))
        g["matchId"] = f"blank{i}"
        for p in g["matchInfo"]:
            if sides[0 if p.get("ouid") == ouid else 1]:
                _blank_side(p)
        out.append(g)
    return out


def test_blank_games_out_of_averages_108():
    import dataclasses
    import habits
    ouid, _, details = _load()
    base = [d for d in details if not d["matchId"].endswith("0004")]   # 0004 도 빈 판 — 빼야 "섞지 않은 묶음" 이 된다
    mix = base + _blank_mix(details, ouid)

    def plain(x):
        return dataclasses.asdict(x) if dataclasses.is_dataclass(x) else x

    checks = {   # 함수 → 섞은 묶음에서도 같아야 할 값(경기당 평균·짝 비교)
        "team_profile": lambda ds: plain(st.team_profile(ds, ouid)),
        "versus_profile": lambda ds: plain(st.versus_profile(ds, ouid)),
        "discipline_stats": lambda ds: (lambda r: (r.games, [plain(a) for a in r.axes]))(st.discipline_stats(ds, ouid)),
        "pass_style": lambda ds: plain(st.pass_style(ds, ouid)),
        "_per_match": lambda ds: st._per_match(ds, ouid),
        "clutch_summary": lambda ds: plain(st.clutch_summary(ds, ouid)),
        "goal_minute_buckets": lambda ds: [plain(b) for b in st.goal_minute_buckets(ds, ouid)],
        "possession_stats": lambda ds: [plain(b) for b in st.possession_stats(ds, ouid)],
        "shot_summary": lambda ds: (lambda r: (r.games, plain(r.mine), plain(r.opp)))(st.shot_summary(ds, ouid)),
        "goal_flow": lambda ds: plain(habits.goal_flow(ds, ouid)),
        "half_share_diff": lambda ds: plain(habits.half_share_diff(ds, ouid)),
        "side_totals": lambda ds: plain(habits.side_totals(ds, ouid)),
        "attack_routes": lambda ds: plain(habits.attack_routes(ds, ouid)),
        "summarize": lambda ds: (lambda s: (s.avg_goals_for, s.avg_goals_against, s.avg_possession, s.avg_rating))(
            models.summarize([models.parse_match(d, ouid) for d in ds])),
        "opponent_stats": lambda ds: sorted((o.nickname, o.avg_goals_for, o.avg_goals_against) for o in models.opponent_stats(
            [models.parse_match(d, ouid) for d in ds])),
        "period_stats": lambda ds: [(p.avg_gf, p.avg_ga) for p in models.period_stats(
            [models.parse_match(d, ouid) for d in ds], days=3650)],
        "division_stats": lambda ds: [(s.division_id, s.avg_gf, s.avg_ga) for s in st.division_stats(ds, ouid)],
    }
    # 보호가 없을 때 — is_blank 를 늘 거짓으로 바꾸면 함수마다 값이 달라져야 한다(안 달라지면 이 픽스처로는 못 잰다)
    real = models.is_blank
    off = lambda me, opp: False   # noqa: E731
    try:
        for mod in (models, st, habits):
            mod.is_blank = off
        unguarded = {k: f(mix) for k, f in checks.items()}
    finally:
        for mod in (models, st, habits):
            mod.is_blank = real
    clean = {k: f(base) for k, f in checks.items()}
    same = [k for k in checks if unguarded[k] == clean[k]]
    assert not same, f"빈 판이 섞여도 보호 없이 값이 같다 — 픽스처가 못 잰다: {same}"
    diff = [k for k, f in checks.items() if f(mix) != clean[k]]
    assert not diff, f"빈 판이 평균에 섞였다: {diff}"
    # 승무패 수와 득실 합계는 섞은 쪽이 크다(U4)
    s_mix = models.summarize([models.parse_match(d, ouid) for d in mix])
    s_base = models.summarize([models.parse_match(d, ouid) for d in base])
    assert (s_mix.total, s_mix.blank) == (s_base.total + 3, 3) and s_mix.goals_for > s_base.goals_for, (s_mix, s_base)
    # 구단주 분포 길은 108 전 기준 그대로 — 빈 판도 든다(J2)
    assert len(habits.side_totals(mix, ouid, keep_blank=True).rows) == len(habits.side_totals(mix, ouid).rows) + 3
    # 선수 표의 팀 승률 기준 — 내 선수가 없는 판만 no_squad(상대만 빈 판은 아니다)
    flags = [(models.parse_match(d, ouid).blank, models.parse_match(d, ouid).no_squad) for d in _blank_mix(details, ouid)]
    assert flags == [(True, True), (True, False), (True, True)], flags


def test_cut_short_games_out_of_averages_3166():
    """3.16.6 — 기록이 남은 채 몰수·오류로 끝난 판도 경기당 평균에서 뺀다(승무패 수·득실 합계에는 센다).
    먼저 이 판이 108 의 빈 판 규칙(선수 0명)에는 안 걸린다는 것을 단언한다 — 그래야 새 규칙만 잰다."""
    ouid, _, details = _load()
    base = [d for d in details if models.parse_match(d, ouid) and not models.parse_match(d, ouid).blank]
    assert base, "정상 판 픽스처가 없다"
    src = base[0]
    for who, code in (("me", models.END_FORFEIT_WIN), ("opp", models.END_FORFEIT_LOSE), ("me", models.END_ABORT)):
        g = json.loads(json.dumps(src))
        g["matchId"] = f"cut-{who}-{code}"
        for p in g["matchInfo"]:
            if (p.get("ouid") == ouid) == (who == "me"):
                p["matchDetail"]["matchEndType"] = code
        me = next(p for p in g["matchInfo"] if p.get("ouid") == ouid)
        opp = next(p for p in g["matchInfo"] if p.get("ouid") != ouid)
        assert me.get("player") and opp.get("player"), "선수 기록이 남은 판이어야 새 규칙만 잰다"
        assert models.is_blank(me, opp), (who, code)
        s_base = models.summarize([models.parse_match(d, ouid) for d in base])
        s_mix = models.summarize([models.parse_match(d, ouid) for d in base + [g]])
        assert (s_mix.total, s_mix.blank) == (s_base.total + 1, s_base.blank + 1), (who, code, s_mix, s_base)
        assert s_mix.goals_for == s_base.goals_for + models.parse_match(g, ouid).my_goals
    assert not models.is_blank(*[p for p in src["matchInfo"]]), "정상 종료(0)는 빼지 않는다"
    nokey = json.loads(json.dumps(src))
    for p in nokey["matchInfo"]:
        p["matchDetail"].pop("matchEndType", None)
    assert not models.is_blank(*nokey["matchInfo"]), "종료 유형을 모르는 판은 정상으로 둔다"


def test_records_skip_blank_scores_108():
    """점수를 쓰는 업적(무실점 연속·대승)은 빈 판을 건너뛴다 — 몰수패 0:5 가 무실점을 끊거나 상대만 빈 판 9:0 이 대승이 되지 않게(M1)."""
    import records
    ouid, _, details = _load()
    big = next(d for d in details if d["matchId"].endswith("0002"))
    g = json.loads(json.dumps(big))
    g["matchId"] = "blankbig"
    for p in g["matchInfo"]:
        if p.get("ouid") != ouid:
            _blank_side(p)
        else:
            p["shoot"]["goalTotal"], p["matchDetail"]["matchResult"] = config.RECORD_BIG_WIN_GOALS + 3, "승"
    assert records._games([g], ouid)[0].blank and records._games([g], ouid)[0].gf >= config.RECORD_BIG_WIN_GOALS
    assert not [a for a in records.achievements([g], ouid) if a.key == "bigwin"], "상대만 빈 판이 대승이 됐다"
    # 무실점 연속 — 가운데 빈 몰수패(0:5)가 끼어도 끊기지 않는다(그 판은 잇지도 끊지도 않는다)
    f1_raw = next(d for d in details if d["matchId"].endswith("0004"))
    run = []
    for i in range(config.RECORD_CLEAN_RUN):
        w = json.loads(json.dumps(big))
        w["matchId"], w["matchDate"] = f"clean{i}", f"2026-01-{10 + 2 * i:02d}T12:00:00"
        for p in w["matchInfo"]:
            if p.get("ouid") != ouid:
                p["shoot"]["goalTotal"] = 0
        run.append(w)
    gap = json.loads(json.dumps(f1_raw))
    gap["matchId"], gap["matchDate"] = "gap", "2026-01-11T12:00:00"
    keys = [a.key for a in records.achievements(run[:1] + [gap] + run[1:], ouid)]
    assert "clean" in keys, keys
    f1 = models.parse_match(f1_raw, ouid)
    assert f1.blank and f1.result == "패" and (f1.my_goals, f1.opp_goals) == (0, 5)
    r = records.rival([f1] * config.RIVAL_MIN_GAMES)
    assert r is not None and r.lose == config.RIVAL_MIN_GAMES, r   # 전적에는 패로 든다
    assert r.worst_loss is None, "빈 몰수패 0:5 가 최다 점수 차 패가 됐다"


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
        except Exception as e:  # 픽스처 누락 등
            failed += 1
            print(f"[ERR]  {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
