"""조회한 경기를 SQLite에 누적 — API가 오래된 경기를 버리기 때문.

넥슨 API는 한 번에 100경기씩(offset 페이징) 주지만, 일정 기간이 지난 경기는
아예 안 준다(2026-09-05 실측: 3,024경기·약 한 달까지. 같은 시점 DB 는 7,859경기).
한동안 조회를 걸러 그 범위를 벗어난 경기는 영영 못 가져온다(과거 조회 수단이 없다).
그래서 조회할 때마다 여기에 쌓아 두고, 화면은 API가 아니라 이 DB를 본다.
(예전에 여기 "최근 100경기만 준다"고 적혀 있었다 — 100은 한 번에 받는 상한이다.)

저장 기준은 닉네임이 아니라 ouid — 구단주명은 바뀌어도 ouid는 안 바뀐다.


규칙·함정 (CLAUDE.md 파일 표에서 옮김 — 2026-10-07):
SQLite 누적(`fifa.db`) — 경기·계정·최근 검색·팀컬러/시즌 캐시(TTL — 팀컬러는 넥슨 이름 + `emblem` 열 "읽은 시각\\t엠블럼 키", 시각이 `fetched_at` 과 다르면 옛 버전이 이름만 바꾼 줄이라 엠블럼 없음 ·
화면 글자가 아니라 로더 원값 `_teamcolor_raw` 를 저장)·팀컬러 효과 캐시(`teamcolor_meta`·`teamcolor_steps` 7일)·검색한 구단주 ELO(`elo_history` — 55 부터 구단가치 열 `team_value` 도 · 메인 검색 로더만 `record_elo=True`, 비교 로더는 안 적는다 ·
따라가기 계정은 수집이 snapshot 줄을 더한다 ·
같은 (계정, 시각, 출처)는 `ux_elo_src` 가 막는다)·따라가기 목록(`elo_track`, 최대 `config.ELO_TRACK_MAX`)·거래(`trades`·`trade_state`·카드 시세 `card_prices` — 1.4.1, 받는 규칙은 `tradecollect`)·카드 정보(`card_info` — 급여·1강 OVR, 30일)·하루 요청 계수(`api_budget` — `budget_take` 는 BEGIN IMMEDIATE 로 읽고-더하기, 재시작해도 남는다 ·
`hit_429` 는 그날 랭커 픽을 막는 표시)·선수 색인(`match_squads` + `squad_owner`·`squad_match` — 2.1.1 ·
정수 키, `matches.rowid` 를 안 가리킨다.
새 경기는 `save_matches` 안에서 `index_squads`(SAVEPOINT — 한 경기 실패는 그 경기만, 그래도 `squad_match` 줄은 남겨 다시 안 훑는다) ·
옛 경기는 `backfill_squads`(1,000경기 · PK 순 정렬해 넣기 — 경기마다 넣으면 2배) ·
찾기 `owners_using_card`)·랭커 픽(`ranker_squads`·`ranker_matches` · 지우기 `purge_ranker_data` · 출처는 저장 때 순위로 `source_for_rank`)·포지션 특성(`trait_squads` — 전부 지우기는 `purge_ranker_data` · 켤 때 정리 `prune_trait_squads`).
**모든 연결이 `secure_delete=ON`** — 지우는 연결에서만 켜면 그 전 삽입·재배치로 페이지 빈칸에 남은 다른 구단주 닉네임이 그대로였다(2026-10-06 테스트가 파일 바이트로 잡음).
**화면은 API 가 아니라 이 DB 를 본다**. 검색 결과는 바탕(화면이 가진 목록 · 미리 읽은 것 ·
새로 읽은 것) + DB 에만 있는 경기(`known_ids` 대조 — 시각으로 자르면 이어 받은 옛 경기를 빠뜨린다)를 `merge_details`.
열 때 `PRAGMA optimize` 로 통계를 갱신하는데, **통계가 생기면 SQLite 가 계획을 바꾼다** — `load_details` 는 본문을 통째로 임시 정렬하는 계획을 골라 SQL 이 3배가 됐다(2026-10-04).
그래서 `(종류, 날짜)` 인덱스를 직접 지정한다. 새 쿼리를 붙이면 `EXPLAIN QUERY PLAN` 에 `TEMP B-TREE` 가 없는지 본다.
해석은 `orjson`(없으면 json, 배포판엔 `release.py` 가 확인)
"""
from __future__ import annotations

import hashlib
import json
import random
import sqlite3
import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

# 경기 기록 해석 — orjson 이 있으면 그걸로. 실데이터 1만 경기 2.05초 → 0.87초(중앙값 2.37배,
# 2026-10-02, 결과 동일 확인). "2배 이상일 때만 넣는다"는 합의를 넘어 들였다. 없으면(소스 실행) json.
# 배포판에 빠지면 조용히 느려지기만 하니 tools/release.py 가 들어갔는지 확인한다.
try:
    import orjson
    _loads = orjson.loads
    JSON_ENGINE = "orjson"
except ImportError:  # pragma: no cover — 설치 안 된 환경
    _loads = json.loads
    JSON_ENGINE = "json"

import config
import matchtime
import trackshare
from seasons import Season

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    match_id   TEXT PRIMARY KEY,
    match_type INTEGER,
    match_date TEXT,
    payload    TEXT NOT NULL
);
-- 한 경기에 두 명이 나온다. 원본을 사람마다 복사하지 않으려고 관계를 분리한다.
CREATE TABLE IF NOT EXISTS match_players (
    match_id TEXT NOT NULL,
    ouid     TEXT NOT NULL,
    PRIMARY KEY (match_id, ouid)
);
CREATE INDEX IF NOT EXISTS idx_players_ouid ON match_players(ouid);
CREATE INDEX IF NOT EXISTS idx_matches_type_date ON matches(match_type, match_date);
CREATE TABLE IF NOT EXISTS accounts (
    ouid      TEXT PRIMARY KEY,
    nickname  TEXT,
    last_seen TEXT
);
-- 상대 팀컬러(넥슨 데이터센터 감독모드 랭킹 스크래핑, top 10,000 안에서만
-- 잡히는 근사치·"지금" 값). 매번 다시 긁으면 느리니 fetched_at 기준
-- TTL(TEAM_COLOR_TTL_DAYS, 7일) 안에서는 재사용한다 — 그 이상 지나면 상대가 팀컬러를
-- 바꿨을 수 있어 다시 조회한다.
CREATE TABLE IF NOT EXISTS team_colors (
    nickname   TEXT PRIMARY KEY,
    team_color TEXT NOT NULL,
    team_value INTEGER,
    fetched_at TEXT NOT NULL
);
-- 감독모드 랭킹 시즌표(데이터센터 스크래핑, seasons.py). 확정된 과거 시즌은
-- 안 변하지만 새 시즌이 시작되면 목록에 한 줄이 붙으므로 TTL 안에서만 쓴다.
CREATE TABLE IF NOT EXISTS seasons (
    no         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date   TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
-- 카톡 봇(2026-10-05 삭제)이 쓰던 표 — 채팅방·보낸 사람 이름이 들어 있어 남기지 않는다.
DROP TABLE IF EXISTS bot_users;
-- 구단주 ELO(랭킹 점수) 기록 — source "search": 메인 검색 때 한 줄(구단주 비교는 안 적는다) ·
-- "snapshot": 사용자가 고른 따라가기 계정(elo_track, 최대 5명)만 수집 스냅숏에서 옮겨 적는다(1.3.1 —
-- 원본이 14일 뒤 지워져도 남게). 다른 구단주 1만 명분은 rank.db 에만 — 두 DB 에 걸친 트랜잭션이 없게.
CREATE TABLE IF NOT EXISTS elo_history (
    ouid       TEXT NOT NULL,
    profile_sn INTEGER,
    nickname   TEXT,
    taken_at   TEXT NOT NULL,
    elo        REAL NOT NULL,
    rank       INTEGER,
    source     TEXT NOT NULL,
    team_value INTEGER
);
CREATE INDEX IF NOT EXISTS idx_elo_ouid_taken ON elo_history(ouid, taken_at);
-- ELO 따라가기 목록(1.3.1) — 수집 스레드·다른 실행본도 읽어야 해서 settings.ini 가 아니라 DB
CREATE TABLE IF NOT EXISTS elo_track (
    ouid       TEXT PRIMARY KEY,
    profile_sn INTEGER,
    nickname   TEXT,
    added_at   TEXT NOT NULL
);
-- 따라가기 1시간 기록(137) — elo_history 에 넣지 않는다(출처를 안 가리는 일별 소비처가 바뀐다 · R3). 시각은 넥슨 기준 시각.
-- season_from = 그 줄이 든 시즌을 연 기준 시각(trackseason 이 정한다 · 소급하면 바뀐다) · 지우는 길은 [기록 지우기] 하나
CREATE TABLE IF NOT EXISTS elo_hourly (
    ouid        TEXT NOT NULL,
    taken_at    TEXT NOT NULL,
    season_from TEXT NOT NULL,
    elo         REAL,
    rank        INTEGER,
    team_value  INTEGER,
    win         INTEGER,
    draw        INTEGER,
    lose        INTEGER,
    PRIMARY KEY (ouid, taken_at)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS elo_cut_hourly (
    taken_at    TEXT NOT NULL,
    rank        INTEGER NOT NULL,
    season_from TEXT NOT NULL,
    elo         REAL,
    PRIMARY KEY (taken_at, rank)
) WITHOUT ROWID;
-- 시즌 말 순위 예측 기록(1.3.1) — 계정마다 하루 한 줄(그날 마지막). 원본이 14일 뒤 지워져 시즌 중 예측을 나중에 다시
-- 만들 수 없으므로 남겨 두고, 시즌이 끝나면 tools/check_predictions.py 가 실제 최종 순위와 대조한다
CREATE TABLE IF NOT EXISTS predictions (
    ouid         TEXT NOT NULL,
    day          TEXT NOT NULL,
    made_at      TEXT NOT NULL,
    profile_sn   INTEGER,
    season_start TEXT,
    end_source   TEXT,
    p200 REAL, p1000 REAL, lo INTEGER, hi INTEGER,
    PRIMARY KEY (ouid, day)
);
-- 거래 기록(1.4.1) — 넥슨은 검색 계정이 아니라 **API 키 주인**의 거래만 준다(docs/DONE.md 1.4.1 R1·R2). 그래서 ouid 열이 없다:
-- 이 표는 "지금 키 주인의 거래"이고, 키가 바뀌면 tradecollect 가 trades_prev 로 옮기고 새 주인 것을 다시 받는다.
-- 같은 saleSn 이 완전히 같은 줄로 두 번 오는 일이 있다(R5 — 같은 초 일괄 판매) → 하나만 남긴다.
CREATE TABLE IF NOT EXISTS trades (
    kind       TEXT NOT NULL,
    sale_sn    TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    spid       INTEGER,
    grade      INTEGER,
    value      INTEGER,
    PRIMARY KEY (kind, sale_sn)
);
CREATE INDEX IF NOT EXISTS idx_trades_spid ON trades(spid, trade_date);
CREATE INDEX IF NOT EXISTS idx_trades_kind_date ON trades(kind, trade_date);
-- 옛 키 주인의 거래(키 지문별) — 지우지 않는다. 넥슨이 옛 거래를 기간이 지나면 버리는지 모르므로(docs/DONE.md 1.4.1
-- "재지 않은 것"), 키가 바뀔 때 옮겨 두고 그 키로 돌아와 다시 받기를 끝내면 넥슨이 더는 안 주는 줄만 되돌린다
CREATE TABLE IF NOT EXISTS trades_prev (
    key_fp     TEXT NOT NULL,
    kind       TEXT NOT NULL,
    sale_sn    TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    spid       INTEGER,
    grade      INTEGER,
    value      INTEGER,
    PRIMARY KEY (key_fp, kind, sale_sn)
);
-- 받기 상태 · 키 지문 · 내 계정 — 키는 남기지 않고 지문(sha256 앞 16자)만
CREATE TABLE IF NOT EXISTS trade_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);
-- 카드 시세(공용 부품 B — 1.4.1 은 시세만) — 홈페이지 선수 페이지 한 번에 그 카드 모든 강화 단계. 하루 캐시
CREATE TABLE IF NOT EXISTS card_prices (
    spid       INTEGER NOT NULL,
    grade      INTEGER NOT NULL,
    price      INTEGER NOT NULL,
    fetched_on TEXT NOT NULL,
    PRIMARY KEY (spid, grade)
);
-- 카드 정보(B · 2.1.1) — 카드 하나에 하나. 급여는 강화와 무관하고(2026-10-06 실측 1강·8강 같음), OVR 은 1강·카드 기본
-- 포지션 값만 둔다(강화별은 config.GRADE_OVR_BONUS). 시세는 강화마다라 card_prices 에 따로
CREATE TABLE IF NOT EXISTS card_info (
    spid       INTEGER PRIMARY KEY,
    name       TEXT,
    position   TEXT,
    base_ovr   INTEGER,
    salary     INTEGER,
    fetched_on TEXT NOT NULL
);
-- 하루 요청 계수(2.1.1) — 실제로 HTTP 요청을 보내기 직전에만 1 더한다. 재시작해도 남아 하루 상한을 지킨다.
-- kind: card_ledger(가계부 시세) · card_chip(축구장 칩) · specup(스펙업 순서) · ranker_pick · openapi(16단계)
CREATE TABLE IF NOT EXISTS api_budget (
    day      TEXT NOT NULL,
    kind     TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    hit_429  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, kind)
);
-- 랭커 기록(13단계 · 오픈API ranker-stats) 하루 캐시. 넥슨이 응답에서 뺀 쌍(데이터 없음)도 payload NULL 로 그날
-- 기억한다 — 안 그러면 화면을 열 때마다 같은 쌍을 다시 묻는다
CREATE TABLE IF NOT EXISTS ranker_stats (
    spid       INTEGER NOT NULL,
    po         INTEGER NOT NULL,
    matchtype  INTEGER NOT NULL,
    fetched_on TEXT NOT NULL,
    payload    TEXT,
    PRIMARY KEY (spid, po, matchtype)
);
-- 선수 색인(2.1.1 · 12 "선수로 구단주 찾기") — 카드 → 그 카드를 선발로 쓴 구단주. 정수 키라 2만 경기에 12MB 대
-- (텍스트 키는 90MB — ROADMAP R2). matches.rowid 를 가리키지 않는다(TEXT PK 표의 rowid 는 VACUUM 때 바뀔 수 있다 — R12).
-- day = 경기 KST 날짜의 date.toordinal()(63 전 줄은 UTC 날 — fix_squad_days 가 한 번 다시 센다). 감독모드 경기만 줄을 쓰고, 다른 종류·선발 0명 경기도 squad_match 줄은 쓴다(다시 안 훑게)
CREATE TABLE IF NOT EXISTS squad_owner (
    id       INTEGER PRIMARY KEY,
    ouid     TEXT UNIQUE NOT NULL,
    nickname TEXT,
    last_day INTEGER
);
CREATE TABLE IF NOT EXISTS squad_match (
    id       INTEGER PRIMARY KEY,
    match_id TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS match_squads (
    spid  INTEGER NOT NULL,
    day   INTEGER NOT NULL,
    match INTEGER NOT NULL,
    owner INTEGER NOT NULL,
    po    INTEGER NOT NULL,
    grade INTEGER,
    PRIMARY KEY (spid, day, match, owner, po)
) WITHOUT ROWID;
-- 랭커 픽(2.1.1 · 6) — 상위 200(pick)·추천 후보(recommend, 17단계)의 마지막 경기. 경기 본문은 matches 에(save_matches 그대로),
-- 랭커 픽으로 들어온 경기는 ranker_matches 에 표시 — 14일·지우기의 범위(ROADMAP "보관·지우기")
CREATE TABLE IF NOT EXISTS ranker_squads (
    profile_sn INTEGER PRIMARY KEY,
    nickname   TEXT,
    ouid       TEXT,
    rank       INTEGER,
    match_id   TEXT,
    match_day  TEXT,
    fetched_at TEXT,
    fail       TEXT,
    source     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ranker_matches (
    match_id   TEXT PRIMARY KEY,
    fetched_on TEXT NOT NULL
);
-- 구단주 분포 v2(49단계 · ownerdist.py) — 바퀴(round) 하나가 1~3000위 구단주 150명의 최근 1000판 요약이다. owner_dist 는 사람 한 명당 한 줄인
-- "이름 없는 구단주별 요약"(닉네임·ouid·profile_sn 없음 — 익명 집계가 아니다). 지표 열은 habits.paired_diff 의 diff(나 − 같은 경기 상대), 못 재면 NULL.
-- owner_dist_done 의 h = sha256(profile_sn + 그 바퀴의 소금) — 이어 받기 표시. 바퀴가 어떤 결과로든 끝나면 해시·소금은 지운다.
-- 보관: 최신 done 바퀴 + 진행 중 바퀴만. 옛 버전이 열어도 새 표라 안 깨진다
-- 50단계(open_db 가 ALTER 로 늘린다): owner_dist.pos_json(C4 칸별 재료 — v2 바퀴만) · owner_dist_state.v2(바퀴 시작 때 한 번)·mixed(V1 섞기 표시).
-- done 때 줄은 무작위 순서로 다시 넣고 last_match 는 날짜만(owner_dist_mix)
CREATE TABLE IF NOT EXISTS owner_dist_state (
    round_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    seed       INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    result     TEXT,
    salt       TEXT,
    req_count  INTEGER NOT NULL DEFAULT 0,
    snap_id    INTEGER,
    snap_taken TEXT
);
CREATE TABLE IF NOT EXISTS owner_dist_done (
    round_id INTEGER NOT NULL,
    h        TEXT NOT NULL,
    PRIMARY KEY (round_id, h)
);
CREATE TABLE IF NOT EXISTS owner_dist (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id            INTEGER NOT NULL,
    stratum             INTEGER NOT NULL,
    n_games             INTEGER NOT NULL,
    last_match          TEXT,
    finish              REAL,
    goals_per_on_target REAL,
    tackle_rate         REAL,
    long_through_rate   REAL,
    possession          REAL,
    shots               REAL
);
CREATE INDEX IF NOT EXISTS ix_owner_dist_round ON owner_dist (round_id);
-- 포지션 특성(32단계 · traitcollect.py) — 랭커 한 사람 한 줄(덮어씀). body = JSON [[spid, 자리, 강화, [특성3], [코치3]|null], …].
-- 지우기: 전부(purge_ranker_data everything) · 14일·500위 밖·켠 시각이 다름(prune_trait_squads). 옛 버전이 열어도 새 표라 그대로
CREATE TABLE IF NOT EXISTS trait_squads (
    profile_sn    INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,
    rank          INTEGER,
    match_id      TEXT,
    formation     TEXT,
    team          TEXT,
    body          TEXT,
    state         TEXT NOT NULL,
    collect_on_at TEXT,
    match_day     TEXT,
    checked_at    TEXT NOT NULL,
    fail          TEXT
);
-- 팀컬러 효과(2.2.1 · teamcolor.py) — 넥슨 데이터센터 목록·단계. 개인 정보가 아니라 지우기 대상이 아니다.
-- 목록 801개는 한 번에 바꾼다(save_teamcolor_meta). effects 는 줄바꿈으로 이은 글자
CREATE TABLE IF NOT EXISTS teamcolor_meta (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    emblem     TEXT NOT NULL,
    emblem_url TEXT,
    max_step   INTEGER,
    members    INTEGER,
    effects    TEXT,
    fetched_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS teamcolor_steps (
    id         INTEGER NOT NULL,
    step       INTEGER NOT NULL,
    members    INTEGER,
    effects    TEXT,
    fetched_on TEXT NOT NULL,
    PRIMARY KEY (id, step)
) WITHOUT ROWID;
-- 카드 정보 자동 채우기(51단계 · cardcollect.py) — 사람과 이어지지 않아 끄기·지우기 대상이 아니다(G3).
-- card_info 에 열을 더하지 않는다: 옛 버전의 save_card_info(INSERT OR REPLACE)가 줄을 지우고 넣으면 새 열이 NULL 인데
-- fetched_on 은 새것이라 "신선" 으로 보고 다시 안 읽는다. 페이지 쪽(page_on)·시뮬레이터 쪽(sim_on)은 따로 채운다(G4).
-- pos_ovr = JSON {"ST": 105, …}(시뮬레이터 1강 16칸) · club_tc·rel_tc = JSON [[id, 이름], …] · c6_grade = C6 표본의 고정 강화
CREATE TABLE IF NOT EXISTS card_extra (
    spid     INTEGER PRIMARY KEY,
    height   INTEGER,
    weight   INTEGER,
    body     TEXT,
    page_on  TEXT,
    pos_ovr  TEXT,
    club_tc  TEXT,
    rel_tc   TEXT,
    sim_on   TEXT,
    c6_grade INTEGER
) WITHOUT ROWID;
-- 시도 기록(51단계 3판) — key: c:<spid>:page · c:<spid>:sim · t:<팀컬러 id> · p:<spid>(칩·가계부 길). 그날 시도한 대상은
-- 성공·실패 모두 그날 다시 안 고른다 · fails 는 형식 실패만 센다(막힘·점검은 안 센다) · CARD_TRY_MAX 면 CARD_TRY_REST_DAYS 쉰다
CREATE TABLE IF NOT EXISTS card_tries (
    key   TEXT PRIMARY KEY,
    day   TEXT NOT NULL,
    fails INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;
-- 날짜별 시세(51단계 U4) — src 비트: 1 내 카드(C5) · 2 C6 표본. price NULL = 그날 읽었는데 그 강화 매물이 없었다(관측은 했다).
-- 보관 CARD_PRICE_KEEP_DAYS(출처와 무관) — 켤 때 정리(prune_card_price_days). [수집 기록 지우기]는 안 지운다(남의 기록이 아니다)
CREATE TABLE IF NOT EXISTS card_price_days (
    spid  INTEGER NOT NULL,
    grade INTEGER NOT NULL,
    day   TEXT NOT NULL,
    price INTEGER,
    src   INTEGER NOT NULL,
    PRIMARY KEY (spid, grade, day)
) WITHOUT ROWID;
-- 카드 수요(cardcollect.demand) — 구단주 → 그 경기 · 경기 → 양쪽 선발. match_squads PK 가 spid 로 시작해 이 둘로는 못 찾는다
CREATE INDEX IF NOT EXISTS ix_ms_owner_day ON match_squads (owner, day);
CREATE INDEX IF NOT EXISTS ix_ms_match ON match_squads (match);
-- 내 계정 카드별 포지션 특성·코치(57 K12 — 스쿼드메이커 · 하루 한 번 덮어씀). trait_squads(랭커 · 켤 때 500위 밖을 지운다)와 따로.
-- body = [[spid, 자리, 강화, [특성3], [코치3]|None], …] (trait_squads 와 같은 꼴) · sn 은 다음 날 구단주 번호를 다시 묻지 않으려고
CREATE TABLE IF NOT EXISTS my_traits (
    ouid       TEXT PRIMARY KEY,
    sn         INTEGER,
    match_id   TEXT,
    team       TEXT,
    state      TEXT NOT NULL,
    body       TEXT,
    fetched_at TEXT NOT NULL
);
-- 상세를 못 받은 경기(96 W2) — 나머지는 저장되니 다음 검색의 목록 확인이 첫 쪽에서 멈춰 이 경기를 영영 안 받았다.
-- 다음 검색이 todo 앞에 붙인다 · tries 가 config.DETAIL_RETRY_MAX 면 더 안 묻고 known 에 합친다(첫 쪽 "다 아는 경기" 판정이 서게)
-- day = tries 를 마지막으로 올린 날 — 네트워크 끊김은 하루 한 번만 센다(끊긴 채 몇 번 검색해도 포기하지 않게)
CREATE TABLE IF NOT EXISTS detail_retry (
    ouid       TEXT NOT NULL,
    match_type INTEGER NOT NULL,
    match_id   TEXT NOT NULL,
    reason     TEXT NOT NULL,
    tries      INTEGER NOT NULL DEFAULT 0,
    day        TEXT NOT NULL,
    PRIMARY KEY (ouid, match_type, match_id)
) WITHOUT ROWID;
-- 내 메모(109 U2·L2·F1) — 표 하나를 셋이 같이 쓴다. kind 'match': key = match_id · mark = 끊김/연습 코드(config.MATCH_MARKS) · memo = 한 줄 메모.
-- kind 'opp': key = 상대 ouid(닉네임은 바뀐다 · J4) · memo = 한 줄 메모 · tags = JSON 배열. 셋이 다 비면 줄을 지운다(save_note).
-- 계정과 무관하다 — 경기 번호·상대 ouid 가 이미 사람을 가린다. [내 기록 전부 지우기] 때 같이 지운다(RESET_WIPE · U3)
CREATE TABLE IF NOT EXISTS notes (
    kind       TEXT NOT NULL,
    key        TEXT NOT NULL,
    mark       TEXT,
    memo       TEXT,
    tags       TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (kind, key)
) WITHOUT ROWID;
"""

# [정보 › 저장 공간] 내 기록 전부(57 K9 ⑤) — fifa.db 를 바꿔 끼울 때 새 파일로 옮기는 표와 거르는 조건. 나머지 표는 전부 버린다
# (RESET_WIPE — 스키마의 모든 표가 둘 중 하나에 있어야 한다: test_store 가 대조 · 새 표를 만들면 여기서 고른다).
# api_budget 은 하루 계수라 지우면 상한이 풀린다 · 시즌표·팀컬러 효과표는 남의 자료가 아니고 웹 데이터가 꺼지면 다시 못 받는다.
# trade_state 는 키 지문과 같은 OVR 누적 요청 수만 — my_ouid(사람)·predict_final:*(지우면 predictions 를 되살리는 정본)·거래 커서 done_*·top_stop_* 는 버린다.
RESET_KEEP = {"api_budget": "", "seasons": "", "teamcolor_meta": "", "teamcolor_steps": "",
              "trade_state": "WHERE key IN ('key_fp', 'squad_cmp_req')"}   # 누적을 잃으면 서비스 키의 429 를 개발 키로 잘못 읽는다(122)
RESET_WIPE = ("matches", "match_players", "accounts", "team_colors", "elo_history", "elo_track", "predictions",
              "trades", "trades_prev", "card_prices", "card_info", "ranker_stats", "squad_owner", "squad_match",
              "match_squads", "ranker_squads", "ranker_matches", "owner_dist_state", "owner_dist_done", "owner_dist",
              "trait_squads", "card_extra", "card_tries", "card_price_days", "my_traits", "detail_retry", "notes",
              "elo_hourly", "elo_cut_hourly")
# [저장 공간] 의 카드 정보(51 — K9 ②) · 구단주 분포·랭커 픽(K9 ⑥ — 크기만 · 지우기는 기존 purge 함수)
CARD_TABLES = ("card_extra", "card_tries", "card_price_days")
DIST_TABLES = ("owner_dist_state", "owner_dist_done", "owner_dist", "ranker_squads", "ranker_matches", "trait_squads")

# 같은 (계정, 시각, 출처) 를 두 번 안 적는다 — 두 진입점(수집 회차 끝 · 팀컬러 목록 저장)이 차례 밖에서 겹쳐도
# DB 가 막는다(확인 뒤 쓰기는 그 사이에 끼인다). 옛 DB 에 이미 겹친 줄이 있으면 만들기가 실패하므로 먼저 하나만 남긴다.
ELO_UNIQUE_INDEX = "ux_elo_src"


# 팀컬러는 잘 안 바뀌지만 팀가치(구단가치)는 강화로 계속 오르는 값이라
# 같이 저장하는 이상 짧게 간다 — 2026-07-23 사용자와 합의(둘 다 7일).
TEAM_COLOR_TTL_DAYS = 7

# 시즌은 두 달에 한 번꼴로 바뀐다. 하루에 한 번만 확인해도 새 시즌을 늦게
# 알아차릴 일이 없고, 조회 실패해도 지난 캐시를 계속 쓴다(load_seasons).
SEASON_TTL_DAYS = 1

# 열 때마다 PRAGMA optimize 에 줄 값 — 0x10000(필요한 표만 다시 재기) | 0x02(재는 행 수에 상한).
# SQLite 문서가 "연결을 열 때" 권하는 값이다.
OPTIMIZE_ON_OPEN = 0x10002

# 다른 연결이 쓰는 중이면 이만큼 기다린다(초) — 다른 프로세스(check_api 등)가 같은 DB 를 열 때.
OPEN_TIMEOUT_S = 15
# 스키마 판 번호(109 J9) — PRAGMA user_version. 이 앱이 아는 가장 높은 판이다. 열 때 낮으면 올리고(open_db), 백업 복원은 이보다 높은
# 판을 거부한다(새 앱이 만든 백업을 옛 앱에 되돌리면 모르는 열·표가 남는다). 0 = 판 번호를 두기 전 파일(받는다). 표·열을 새로 만들어
# 옛 앱이 열면 안 되는 모양이 되면 이 수를 올린다.
SCHEMA_VERSION = 1
# 여는 순간의 설정(WAL 전환 · 표 만들기 · 통계 갱신)은 쓰기라, 같은 프로세스의 두 스레드가 동시에 하면 한쪽이
# "database is locked" 로 죽었다 — 검색이 넥슨 조회와 DB 읽기를 나란히 돌리면서(03eeb08) 생겼다. 새 DB 를
# 세 스레드가 동시에 열면 60번 중 56번(2026-10-04 실측). WAL 전환은 잠금 대기(timeout)를 안 거쳐서 기다려도 안 된다.
_OPEN_LOCK = threading.Lock()


def open_db(path: Path | str, *, close_elsewhere: bool = False) -> sqlite3.Connection:
    """DB를 열고 없으면 만든다. 스레드마다 따로 열 것 — 커넥션 공유 금지.
    close_elsewhere: 작업 스레드가 연 연결을 끝에 다른 스레드가 닫아야 할 때(구단주 분포 게이트) — 쓰는 건 여전히 한 스레드뿐."""
    conn = sqlite3.connect(str(path), timeout=OPEN_TIMEOUT_S, check_same_thread=not close_elsewhere)
    conn.row_factory = sqlite3.Row
    with _OPEN_LOCK:
        # 조회(UI)와 저장(워커)이 겹칠 수 있어 WAL 로 둔다.
        conn.execute("PRAGMA journal_mode=WAL")
        # 지운 행·옮겨진 셀의 바이트를 0 으로 — 지우는 연결에서만 켜면 그 전에 삽입·재배치로 페이지 빈칸에 남은 조각
        # (다른 구단주 닉네임)이 그대로였다(2026-10-06 test_clear_removes_ranker_pick_data). fifa.db 는 VACUUM 을 안 한다(R12)
        conn.execute("PRAGMA secure_delete=ON")
        conn.executescript(SCHEMA)
        # team_value 열은 나중에 생겼다 — 그 전에 만들어진 DB 는 여기서 늘려준다.
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(team_colors)")}
        if "team_value" not in cols:
            conn.execute("ALTER TABLE team_colors ADD COLUMN team_value INTEGER")
        if "emblem" not in cols:   # 2.2.1 — 값은 "읽은 시각\t엠블럼 키"(load_team_colors 가 시각을 대조한다)
            conn.execute("ALTER TABLE team_colors ADD COLUMN emblem TEXT")
        # snap_id(바퀴를 시작한 rank.db 스냅숏) 는 49단계 리뷰에서 생겼다 — 없으면 이어 받을 때 표본이 새 스냅숏의 다른 사람들로 바뀐다
        # snap_taken(그 스냅숏의 taken_at)은 id 와 짝으로 대조한다 — snapshots.id 는 AUTOINCREMENT 가 아니라 rank.db 를 지웠다 다시
        # 만들면 1부터 재사용되고, 그러면 같은 번호에 다른 사람들이 선 새 스냅숏이 이어 받기에 그대로 걸린다
        have = {r["name"] for r in conn.execute("PRAGMA table_info(owner_dist_state)")}
        # mixed(50단계 V1) — done 바퀴 줄을 무작위 순서로 다시 넣고 last_match 를 날짜로 자른 표시(owner_dist_mix)
        # v2(50단계 C4) — 바퀴를 시작할 때 한 번 정한다: 1 이면 그 바퀴의 모든 구단주가 pos_json 을 계산한다(도중 동의로 섞이지 않게 · T2)
        for col, typ in (("snap_id", "INTEGER"), ("snap_taken", "TEXT"), ("mixed", "INTEGER"), ("v2", "INTEGER")):
            if col not in have:
                conn.execute(f"ALTER TABLE owner_dist_state ADD COLUMN {col} {typ}")
        # pos_json — 구단주 한 명의 C4 칸별 재료(habits.PosTotals.summary · 카드 번호 없음). v2 바퀴가 아니거나 계산이 실패하면 NULL
        if "pos_json" not in {r["name"] for r in conn.execute("PRAGMA table_info(owner_dist)")}:
            conn.execute("ALTER TABLE owner_dist ADD COLUMN pos_json TEXT")
        # 예측 되짚기(50단계 B8) — 정본은 trade_state 의 predict_final:* 키, 이 열은 화면용 사본(옛 save_prediction 의 REPLACE 가 비워도 다시 채운다)
        have = {r["name"] for r in conn.execute("PRAGMA table_info(predictions)")}
        for col, typ in (("final_rank", "INTEGER"), ("final_state", "TEXT"), ("final_checked_at", "TEXT")):
            if col not in have:
                conn.execute(f"ALTER TABLE predictions ADD COLUMN {col} {typ}")
        # team_value(55 V1 — 넥슨 데이터센터 구단가치 · 원 단위) — 점수와 같은 순간·같은 출처라 새 표 대신 열 하나.
        # 지우기(clear_elo)·중복 막기(ux_elo_src)가 그대로 따라온다. 옛 버전은 열 이름을 적어 넣어 이 열을 비워 둔다
        if "team_value" not in {r["name"] for r in conn.execute("PRAGMA table_info(elo_history)")}:
            conn.execute("ALTER TABLE elo_history ADD COLUMN team_value INTEGER")
        _ensure_elo_unique(conn)
        if conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        conn.commit()
        # 통계가 없거나 낡았으면 다시 잰다(아니면 거의 0초). 통계가 없을 때 SQLite 는 계정별 경기 수를 셀 때
        # 감독모드 경기 2만 개를 매번 다 훑었다 — 계정 11개에 0.79초 → 0.07초(2026-10-04 실측).
        # 빈 DB 에서 쌓인 경우도 다시 잰다(같은 날 실측 0.88초 → 0.08초).
        conn.execute(f"PRAGMA optimize={OPTIMIZE_ON_OPEN}")
    return conn


def _ensure_elo_unique(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?",
                    (ELO_UNIQUE_INDEX,)).fetchone():
        return
    conn.execute("DELETE FROM elo_history WHERE rowid NOT IN"
                 " (SELECT MIN(rowid) FROM elo_history GROUP BY ouid, taken_at, source)")
    conn.execute(f"CREATE UNIQUE INDEX {ELO_UNIQUE_INDEX} ON elo_history(ouid, taken_at, source)")


def _match_ouids(detail: dict) -> list[str]:
    return [p.get("ouid") for p in (detail.get("matchInfo") or [])
            if isinstance(p.get("ouid"), str)]


def save_matches(conn: sqlite3.Connection, details: list[dict]) -> int:
    """새로 저장한 경기 수를 돌려준다. 이미 있는 경기는 건너뛴다.

    matchInfo 에 있는 모든 ouid 를 연결해 둔다 — 상대를 검색할 때도 재활용된다.
    """
    new = 0
    for d in details:
        mid = d.get("matchId")
        if not isinstance(mid, str) or not mid:
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO matches (match_id, match_type, match_date, payload)"
            " VALUES (?, ?, ?, ?)",
            (mid, d.get("matchType"), d.get("matchDate"),
             json.dumps(d, ensure_ascii=False)),
        )
        new += cur.rowcount
        for ouid in _match_ouids(d):
            conn.execute(
                "INSERT OR IGNORE INTO match_players (match_id, ouid) VALUES (?, ?)",
                (mid, ouid),
            )
        if cur.rowcount:
            index_squads(conn, mid, d)  # 같은 커밋에서 — 한 경기 색인 실패는 그 경기만(저장 전체를 롤백시키지 않게)
    conn.commit()
    return new


# ── 선수 색인(12) ────────────────────────────────────────────────────────
SQUAD_SUB_POSITION = 28   # 교체 명단 — 출전이 아니라 색인에 안 넣는다(stats.SUB_POSITION 과 같은 값)
SQUAD_BATCH = 1000        # 백필 한 트랜잭션 — 끊겨도 다음 실행이 잇는다


def match_day(match_date) -> int:
    """넥슨 matchDate 원문 → 색인의 day(KST 날의 date.toordinal — 63). 깨졌으면 ValueError."""
    d = matchtime.day(match_date)
    if d is None:
        raise ValueError(f"경기 시각을 못 읽음: {match_date!r}")
    return d.toordinal()


SQUAD_DAY_FIX_KEY = "squad_day_t0"   # trade_state — 63 이전 버전이 UTC 날로 쓴 match_squads.day 를 KST 날로 다시 셌다는 표시
SQUAD_DAY_FIX_BATCH = 20000          # 한 트랜잭션에 옮기는 줄 — 사본 실측(docs/DONE.md 63 조각 ②)으로 묶음 하나가 다른 쓰기의 대기(OPEN_TIMEOUT_S) 한참 안


def fix_squad_days(conn: sqlite3.Connection, stop: Callable[[], bool] = lambda: False,
                   batch: int = SQUAD_DAY_FIX_BATCH) -> bool:
    """63 조각 ② — match_squads.day · squad_owner.last_day 를 KST 날로 한 번 다시 센다 → 끝났으면 True(표시를 남긴다).

    날은 matches.match_date 원문에서 다시 세니 몇 번 돌아도 같은 값이다 — 묶음 사이에서 멈추면 다음 실행이 처음부터 다시 훑고,
    이미 옮긴 줄은 건너뛴다. 바꿔 끼우기(새 표)는 기각: 그사이 index_squads 가 옛 표에 넣은 줄이 영구로 사라진다(M3).
    줄을 읽은 뒤 지워진 경기(랭커 픽 지우기)는 UPDATE 가 아무것도 안 해 되살아나지 않는다.
    last_day 는 match_squads 줄이 있는 구단주만 — 줄 없이 남은 검색 계정은 옛 값 그대로(M2)."""
    if conn.execute("SELECT 1 FROM trade_state WHERE key = ?", (SQUAD_DAY_FIX_KEY,)).fetchone():
        return True
    days: dict[int, int] = {}
    for sid, raw in conn.execute("SELECT s.id, m.match_date FROM squad_match s JOIN matches m ON m.match_id = s.match_id"):
        d = matchtime.day(raw)
        if d is not None:
            days[sid] = d.toordinal()
    moves: list[tuple] = []
    owner_max: dict[int, int] = {}
    for spid, day, match, owner, po in conn.execute("SELECT spid, day, match, owner, po FROM match_squads"):
        new = days.get(match, day)   # 경기 본문이 없으면 옛 날 그대로
        if new != day:
            moves.append((new, spid, day, match, owner, po))
        if new > owner_max.get(owner, -1):
            owner_max[owner] = new
    for i in range(0, len(moves), batch):
        if stop():
            return False
        # OR REPLACE — 옛 버전과 번갈아 써서 새 날 줄이 이미 있으면 하나로 합친다(같은 경기·같은 자리)
        conn.executemany("UPDATE OR REPLACE match_squads SET day = ?"
                         " WHERE spid = ? AND day = ? AND match = ? AND owner = ? AND po = ?", moves[i:i + batch])
        conn.commit()
    if stop():
        return False
    conn.executemany("UPDATE squad_owner SET last_day = ? WHERE id = ? AND last_day IS NOT ?",
                     [(d, o, d) for o, d in owner_max.items()])
    conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)",
                 (SQUAD_DAY_FIX_KEY, datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return True


_SQUAD_INSERT = "INSERT OR IGNORE INTO match_squads (spid, day, match, owner, po, grade) VALUES (?, ?, ?, ?, ?, ?)"


def index_squads(conn: sqlite3.Connection, match_id: str, detail: dict) -> bool:
    """한 경기를 색인한다 — 이미 했으면 아무것도 안 한다. 실패하면 그 경기 줄만 되돌리고 False(예외를 안 올린다)."""
    rows = _squad_rows(conn, match_id, detail)
    if rows:
        conn.executemany(_SQUAD_INSERT, rows)
    return rows is not None


def _squad_rows(conn: sqlite3.Connection, match_id: str, detail: dict) -> list | None:
    """squad_match·squad_owner 줄을 쓰고 match_squads 에 넣을 줄을 돌려준다(실패면 그 경기 줄을 되돌리고 None).

    SAVEPOINT 라 바깥 트랜잭션(save_matches · 백필 묶음)을 끝내지 않는다. 넣기를 부르는 쪽에 맡기는 건 백필이 묶음을
    PK 순으로 정렬해 한 번에 넣으려고 — 경기마다 넣으면 b-tree 곳곳에 끼워 2.1만 경기에 4.2초였다(2026-10-06 사본 실측)."""
    rows: list = []
    conn.execute("SAVEPOINT squad")
    try:
        cur = conn.execute("INSERT OR IGNORE INTO squad_match (match_id) VALUES (?)", (match_id,))
        if cur.rowcount and detail.get("matchType") == config.DEFAULT_MATCH_TYPE:
            mrow = cur.lastrowid
            day = match_day(detail.get("matchDate"))
            for side in detail.get("matchInfo") or []:
                ouid = side.get("ouid")
                if not isinstance(ouid, str) or not ouid:
                    continue
                players = [p for p in side.get("player") or []
                           if isinstance(p.get("spId"), int) and isinstance(p.get("spPosition"), int)
                           and p.get("spPosition") != SQUAD_SUB_POSITION]
                if not players:
                    continue
                owner = conn.execute(
                    "INSERT INTO squad_owner (ouid, nickname, last_day) VALUES (?, ?, ?)"
                    " ON CONFLICT(ouid) DO UPDATE SET"
                    " nickname = CASE WHEN excluded.last_day >= last_day THEN excluded.nickname ELSE nickname END,"
                    " last_day = MAX(last_day, excluded.last_day) RETURNING id",
                    (ouid, side.get("nickname"), day)).fetchone()[0]
                rows.extend((p["spId"], day, mrow, owner, p["spPosition"], p.get("spGrade")) for p in players)
        conn.execute("RELEASE squad")
        return rows
    except Exception:
        conn.execute("ROLLBACK TO squad")
        conn.execute("RELEASE squad")
        # 훑었다는 줄만은 남긴다 — 없으면 백필이 매 묶음 같은 경기를 다시 집어 끝나지 않는다
        try:
            conn.execute("INSERT OR IGNORE INTO squad_match (match_id) VALUES (?)", (match_id,))
        except sqlite3.Error:
            pass
        return None


def unindexed_count(conn: sqlite3.Connection) -> tuple[int, int]:
    """(아직 색인 안 된 경기 수, 전체 경기 수) — 찾기 화면의 "색인 중 N/M"."""
    total = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    done = conn.execute("SELECT COUNT(*) FROM squad_match").fetchone()[0]
    return max(0, total - done), total


def backfill_squads(conn: sqlite3.Connection, stop: Callable[[], bool] = lambda: False,
                    on_batch: Callable[[int], None] | None = None, batch: int = SQUAD_BATCH) -> int:
    """색인 안 된 경기를 batch 개씩 한 트랜잭션으로 → 이번에 색인한 경기 수. stop 이 참이면 묶음 사이에서 멈춘다.

    "어디까지 했나"를 따로 적지 않고 매 묶음 LEFT JOIN 으로 찾는다 — 옛 버전으로 내려가 저장한 경기도 다음 실행이 잡는다."""
    done = 0
    seen: set[str] = set()
    while not stop():
        rows = conn.execute(
            "SELECT m.match_id, m.payload FROM matches m"
            " LEFT JOIN squad_match s ON s.match_id = m.match_id WHERE s.id IS NULL LIMIT ?", (batch,)).fetchall()
        if not rows or all(r[0] in seen for r in rows):
            break  # 다 했거나, 줄을 못 쓰는 경기만 남았다(같은 걸 다시 집으면 끝나지 않는다)
        seen.update(r[0] for r in rows)
        # 바깥 트랜잭션을 먼저 연다 — 없으면 index_squads 의 SAVEPOINT 가 바깥이 돼 RELEASE 가 경기마다 커밋한다
        if not conn.in_transaction:
            conn.execute("BEGIN")
        squads: list = []
        for r in rows:
            try:
                d = _loads(r[1])
            except Exception:
                d = {}  # 깨진 본문 — 줄만 써 두고 다시 안 훑는다
            if not isinstance(d, dict):
                d = {}
            squads.extend(_squad_rows(conn, r[0], d) or ())
        squads.sort()
        conn.executemany(_SQUAD_INSERT, squads)
        conn.commit()
        done += len(rows)
        if on_batch is not None:
            on_batch(done)
    return done


PLAYER_ID_MOD = 1_000_000   # spid = 시즌 × 1,000,000 + 선수 번호(pid) — 같은 선수의 시즌 카드는 pid 가 같다


def card_ids_of_player(names, spid: int) -> list[int]:
    """spid 와 같은 선수(pid)인 모든 시즌 카드 — names 는 메타의 {spid: 이름}. 자기 자신은 메타에 없어도 넣는다.
    메타 8만 건을 매번 훑지만 한 번의 클릭이라 색인을 따로 두지 않는다(0.01초대)."""
    pid = spid % PLAYER_ID_MOD
    return sorted({s for s in names if isinstance(s, int) and s % PLAYER_ID_MOD == pid} | {spid})


def owners_using_cards(conn: sqlite3.Connection, spids: list[int], since_day: int,
                       grade: int | None = None) -> list[dict]:
    """그 카드들(같은 선수의 시즌 카드 묶음)을 since_day(toordinal) 이후 선발로 쓴 구단주 — 마지막 사용일 최신순.
    [{ouid, nickname, last_day, games, positions: {po: n}, grades: {grade: n}, cards: {spid: {games, grades: {grade: n}}}}]
    games 는 구단주가 그 카드들을 쓴 서로 다른 경기 수(같은 경기에 두 카드를 세울 수는 없지만 같은 카드를 두 자리에
    세운 줄은 한 경기로 센다). 카드가 58장인 선수도 IN 이 58개라 나눠 읽을 필요가 없다(측정 E · 10-18)."""
    q = ",".join("?" * len(spids))   # 빈 목록이면 IN () — SQLite 는 오류 없이 빈 결과를 준다
    sql = f"SELECT spid, owner, day, match, po, grade FROM match_squads WHERE spid IN ({q}) AND day >= ?"
    args: list = [*spids, since_day]
    if grade is not None:
        sql += " AND grade = ?"
        args.append(grade)
    by: dict[int, dict] = {}
    for spid, owner, day, match, po, gr in conn.execute(sql, args):
        o = by.setdefault(owner, {"last_day": day, "matches": set(), "positions": {}, "grades": {}, "cards": {}})
        o["last_day"] = max(o["last_day"], day)
        o["matches"].add(match)
        o["positions"][po] = o["positions"].get(po, 0) + 1
        o["grades"][gr] = o["grades"].get(gr, 0) + 1
        c = o["cards"].setdefault(spid, {"matches": set(), "grades": {}})
        c["matches"].add(match)
        c["grades"][gr] = c["grades"].get(gr, 0) + 1
    if not by:
        return []
    names = {}
    ids = list(by)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        q = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT id, ouid, nickname FROM squad_owner WHERE id IN ({q})", chunk):
            names[r[0]] = (r[1], r[2])
    out = []
    for owner, o in by.items():
        ouid, nick = names.get(owner, (None, None))
        if ouid is None:
            continue
        out.append({"ouid": ouid, "nickname": nick, "last_day": o["last_day"], "games": len(o["matches"]),
                    "positions": o["positions"], "grades": o["grades"],
                    "cards": {s: {"games": len(c["matches"]), "grades": c["grades"]} for s, c in o["cards"].items()}})
    out.sort(key=lambda o: (o["last_day"], o["games"]), reverse=True)
    return out


def owners_using_card(conn: sqlite3.Connection, spid: int, since_day: int, grade: int | None = None) -> list[dict]:
    """한 카드만 — owners_using_cards 의 [spid] 한 장짜리(구단주 찾기 [카드])."""
    return owners_using_cards(conn, [spid], since_day, grade)


def card_usage(owners: list[dict]) -> list[dict]:
    """구단주 목록 → 카드별 사용자 수·경기 수·강화별 사용자 수 (사용자 많은 카드부터).
    [{spid, owners, games, grades: {grade: 사용자 수}}] — 강화별은 "그 강화로 그 카드를 쓴 구단주 수"(한 구단주가
    여러 강화를 쓰면 각각에 센다)."""
    by: dict[int, dict] = {}
    for o in owners:
        for spid, c in (o.get("cards") or {}).items():
            u = by.setdefault(spid, {"spid": spid, "owners": 0, "games": 0, "grades": {}})
            u["owners"] += 1
            u["games"] += c["games"]
            for gr in c["grades"]:
                u["grades"][gr] = u["grades"].get(gr, 0) + 1
    return sorted(by.values(), key=lambda u: (-u["owners"], -u["games"], u["spid"]))


def known_ids(conn: sqlite3.Connection, ouid: str,
              match_type: int | None = None) -> set[str]:
    """이 계정으로 이미 저장해 둔 매치 id 전체 — '새 경기까지만' 받기용."""
    sql = ("SELECT p.match_id FROM match_players p"
           " JOIN matches m ON m.match_id = p.match_id"
           " WHERE p.ouid = ?")
    args: list = [ouid]
    if match_type is not None:
        sql += " AND m.match_type = ?"
        args.append(match_type)
    return {r["match_id"] for r in conn.execute(sql, args)}


# detail_retry.reason — 화면 문구는 app_main.MISSED_TEXT(같은 이름을 키로)
RETRY_NETWORK = "network"   # 응답을 못 받음 — 하루 한 번만 tries 를 올린다
RETRY_ERROR = "error"       # 넥슨 오류 응답(404·400·500·상세 중 키 거절 등)
RETRY_FORMAT = "format"     # 응답이 JSON 이 아니었다


def load_detail_retry(conn: sqlite3.Connection, ouid: str, match_type: int) -> dict[str, tuple[str, int]]:
    """다시 물을 경기 {match_id: (이유, tries)} — 다른 길(상대 검색·랭커 픽·옛 버전)로 이미 저장된 경기는 지우고 뺀다."""
    rows = conn.execute("SELECT r.match_id, r.reason, r.tries, m.match_id IS NOT NULL AS have"
                        " FROM detail_retry r LEFT JOIN matches m ON m.match_id = r.match_id"
                        " WHERE r.ouid = ? AND r.match_type = ?", (ouid, match_type)).fetchall()
    done = [r["match_id"] for r in rows if r["have"]]
    if done:
        clear_detail_retry(conn, ouid, match_type, done)
    return {r["match_id"]: (r["reason"], r["tries"]) for r in rows if not r["have"]}


def record_detail_failures(conn: sqlite3.Connection, ouid: str, match_type: int,
                           failures: dict[str, str], day: str) -> None:
    """이번 검색에서 상세를 못 받은 경기 {match_id: 이유} — tries 를 하나 올린다(네트워크는 그날 이미 셌으면 안 올린다)."""
    with conn:
        for mid, reason in failures.items():
            row = conn.execute("SELECT reason, tries, day FROM detail_retry"
                               " WHERE ouid = ? AND match_type = ? AND match_id = ?",
                               (ouid, match_type, mid)).fetchone()
            if row is None:
                conn.execute("INSERT INTO detail_retry (ouid, match_type, match_id, reason, tries, day)"
                             " VALUES (?, ?, ?, ?, 1, ?)", (ouid, match_type, mid, reason, day))
            elif reason == RETRY_NETWORK and row["day"] == day:
                continue
            else:
                conn.execute("UPDATE detail_retry SET reason = ?, tries = tries + 1, day = ?"
                             " WHERE ouid = ? AND match_type = ? AND match_id = ?",
                             (reason, day, ouid, match_type, mid))


def clear_detail_retry(conn: sqlite3.Connection, ouid: str, match_type: int, ids) -> None:
    """받은(저장한) 경기는 줄에서 뺀다."""
    with conn:
        conn.executemany("DELETE FROM detail_retry WHERE ouid = ? AND match_type = ? AND match_id = ?",
                         [(ouid, match_type, i) for i in ids])


def load_details(conn: sqlite3.Connection, ouid: str,
                 match_type: int | None = None,
                 limit: int | None = None,
                 stop: Callable[[], bool] | None = None) -> list[dict]:
    """저장된 경기를 최신순으로. 깨진 행은 건너뛴다(하나 때문에 전체가 죽지 않게).
    stop 이 참을 돌려주면 거기서 멈추고 읽은 데까지만 — 미리 읽기를 버릴 때(1만 경기 약 2초)."""
    # 종류가 정해지면 (종류, 날짜) 인덱스 순서로 읽는다 — 이미 최신순이라 정렬이 없다. 통계(open_db 의
    # PRAGMA optimize)가 생기자 SQLite 는 계정 인덱스부터 고르고 본문(1만 경기 212MB)을 통째로 임시
    # 정렬했다: SQL 0.7~1.0초 → 1.5~2.3초(2026-10-04 실측). 계정 쪽은 (경기, 계정) 키로 바로 찾으니
    # 경기가 적은 계정도 다른 계정 경기의 인덱스만 훑고 지나간다.
    table = "matches m INDEXED BY idx_matches_type_date" if match_type is not None else "matches m"
    sql = (f"SELECT m.payload FROM {table}"
           " JOIN match_players p ON p.match_id = m.match_id"
           " WHERE p.ouid = ?")
    args: list = [ouid]
    if match_type is not None:
        sql += " AND m.match_type = ?"
        args.append(match_type)
    sql += " ORDER BY m.match_date DESC"
    if limit:
        sql += " LIMIT ?"
        args.append(limit)

    out = []
    for row in conn.execute(sql, args):
        if stop is not None and stop():
            break
        try:
            out.append(_loads(row["payload"]))
        except Exception:
            continue
    return out


def today_payloads(conn: sqlite3.Connection, ouid: str, match_type: int, lo: str, hi: str) -> list[dict]:
    """한 계정의 [lo, hi) 사이 경기 원본(UTC 원문 경계 — `matchtime.raw_bound`). 트레이 "오늘 전적"(109 J10) 용이라 순서 없음.
    CROSS JOIN 으로 (종류, 날짜) 색인을 먼저 타게 고정한다 — 계정 색인을 먼저 타면 35~44ms, 이쪽은 1~4ms(11-15 실측 · 1만 5천 판 계정).
    깨진 행은 건너뛴다."""
    out = []
    for row in conn.execute("SELECT m.payload FROM matches m CROSS JOIN match_players p ON p.match_id = m.match_id"
                            " WHERE m.match_type = ? AND m.match_date >= ? AND m.match_date < ? AND p.ouid = ?",
                            (match_type, lo, hi, ouid)):
        try:
            out.append(_loads(row["payload"]))
        except Exception:
            continue
    return out


def all_match_ids(conn: sqlite3.Connection) -> set[str]:
    """저장된 경기 id 전부(계정 무관) — 디스크 캐시 정리용."""
    return {r["match_id"] for r in conn.execute("SELECT match_id FROM matches")}


def load_details_by_ids(conn: sqlite3.Connection, match_ids) -> list[dict]:
    """그 경기들만(순서 없음) — 같은 계정을 다시 검색할 때 새로 생긴 경기만 읽으려고.

    전부 읽으면 1만 경기에 3.6초(그중 JSON 해석 2.8초)였다(2026-10-02 실측)."""
    ids = list(match_ids)
    out = []
    for i in range(0, len(ids), 500):  # SQLite 변수 개수 상한 회피
        chunk = ids[i:i + 500]
        q = ",".join("?" * len(chunk))
        for row in conn.execute(f"SELECT payload FROM matches WHERE match_id IN ({q})", chunk):
            try:
                out.append(_loads(row["payload"]))
            except Exception:
                continue
    return out


def merge_details(old: list[dict], new: list[dict]) -> list[dict]:
    """이미 가진 목록 + 새로 읽은 것 → load_details 와 같은 순서(matchDate 내림차순)의 새 목록.

    옛 목록은 건드리지 않는다(화면이 아직 쓰고 있다). 같은 경기가 양쪽에 있으면 한 번만.
    새 경기가 늘 앞이라고 가정하지 않는다 — 처음 검색이 한도에 걸렸다 이어 받으면 옛 경기가 새로 온다."""
    seen = {d.get("matchId") for d in old}
    merged = list(old) + [d for d in new if d.get("matchId") not in seen]
    merged.sort(key=lambda d: d.get("matchDate") or "", reverse=True)
    return merged


def match_count(conn: sqlite3.Connection, ouid: str,
                match_type: int | None = None) -> int:
    sql = ("SELECT COUNT(*) AS n FROM matches m"
           " JOIN match_players p ON p.match_id = m.match_id"
           " WHERE p.ouid = ?")
    args: list = [ouid]
    if match_type is not None:
        sql += " AND m.match_type = ?"
        args.append(match_type)
    return conn.execute(sql, args).fetchone()["n"]


def date_range(conn: sqlite3.Connection, ouid: str,
               match_type: int | None = None) -> tuple[str | None, str | None]:
    """쌓인 기간 — 화면에 '언제부터 언제까지'를 보여주려고."""
    sql = ("SELECT MIN(m.match_date) AS a, MAX(m.match_date) AS b FROM matches m"
           " JOIN match_players p ON p.match_id = m.match_id"
           " WHERE p.ouid = ?")
    args: list = [ouid]
    if match_type is not None:
        sql += " AND m.match_type = ?"
        args.append(match_type)
    r = conn.execute(sql, args).fetchone()
    return r["a"], r["b"]


# ── 등록 계정(즐겨찾기 겸 수집 대상) ────────────────────────────────────
def upsert_account(conn: sqlite3.Connection, ouid: str, nickname: str) -> None:
    conn.execute(
        "INSERT INTO accounts (ouid, nickname, last_seen) VALUES (?, ?, ?)"
        " ON CONFLICT(ouid) DO UPDATE SET nickname=excluded.nickname,"
        " last_seen=excluded.last_seen",
        (ouid, nickname, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()


def list_accounts(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT ouid, nickname, last_seen FROM accounts ORDER BY nickname")]


def recent_searches(conn: sqlite3.Connection, limit: int = 5) -> list[dict]:
    """최근 검색 기록 — 조회할 때마다 upsert_account 가 last_seen 을 갱신하므로
    그 최신순이 곧 검색 기록이다."""
    return [dict(r) for r in conn.execute(
        "SELECT ouid, nickname, last_seen FROM accounts"
        " ORDER BY last_seen DESC LIMIT ?", (limit,))]


def remove_account(conn: sqlite3.Connection, ouid: str) -> None:
    """목록에서만 뺀다 — 쌓아 둔 경기는 지우지 않는다."""
    conn.execute("DELETE FROM accounts WHERE ouid = ?", (ouid,))
    conn.commit()


# ── 상대 팀컬러·팀가치 캐시 ──────────────────────────────────────────────
def _emblem_of(row) -> str:
    """emblem 열("읽은 시각\t키")에서 키 — 시각이 지금 fetched_at 과 다르면 "". 옛 버전(2.1.1 이하)의 저장은
    ON CONFLICT 에서 emblem 을 그대로 두고 이름·시각만 바꾸므로(같은 이름의 강화↔클럽 바뀜 포함) 그 줄의 엠블럼은 남의 것이다."""
    when, sep, key = (row["emblem"] or "").partition("\t")
    return key if sep and when == row["fetched_at"] else ""


def load_team_colors(conn: sqlite3.Connection, nicknames: list[str],
                     ttl_days: int = TEAM_COLOR_TTL_DAYS
                     ) -> dict[str, tuple[str, int | None, str]]:
    """TTL 안에 있는 캐시만 {닉네임: (팀컬러, 팀가치, 엠블럼 키 — 모르면 "")} 로 돌려준다.

    팀컬러는 있는데 팀가치가 NULL 인 행(팀가치 저장 이전 버전이 남긴 것)은
    빼고 돌려준다 — 없는 셈 쳐야 호출부가 다시 긁어서 팀가치까지 채운다."""
    if not nicknames:
        return {}
    cutoff = (datetime.now() - timedelta(days=ttl_days)).isoformat(timespec="seconds")
    out: dict[str, tuple[str, int | None, str]] = {}
    for i in range(0, len(nicknames), 500):  # SQLite 변수 개수 상한 회피
        chunk = nicknames[i:i + 500]
        q = ",".join("?" * len(chunk))
        for row in conn.execute(
            f"SELECT nickname, team_color, team_value, emblem, fetched_at FROM team_colors"
            f" WHERE nickname IN ({q}) AND fetched_at >= ?", (*chunk, cutoff)):
            if row["team_color"] and row["team_value"] is None:
                continue  # 구버전 캐시 — 팀가치 백필을 위해 재조회 대상으로 남긴다
            out[row["nickname"]] = (row["team_color"], row["team_value"], _emblem_of(row))
    return out


def load_seasons(conn: sqlite3.Connection) -> list[Season]:
    """캐시된 시즌표를 최신순으로. 오래됐어도 그대로 준다 — 지난 시즌 구간은
    변하지 않으므로, 네트워크가 안 될 때 빈 목록을 주는 것보다 낫다.
    (새 시즌이 붙었는지는 seasons_stale 로 따로 판단한다.)"""
    out = []
    for r in conn.execute("SELECT no, name, start_date, end_date FROM seasons"
                          " ORDER BY start_date DESC"):
        try:
            out.append(Season(no=r["no"], name=r["name"],
                              start=date.fromisoformat(r["start_date"]),
                              end=date.fromisoformat(r["end_date"])))
        except ValueError:
            continue
    return out


def seasons_stale(conn: sqlite3.Connection,
                  ttl_days: int = SEASON_TTL_DAYS) -> bool:
    """다시 긁어와야 하는지. 비어 있으면 당연히 True."""
    row = conn.execute("SELECT MAX(fetched_at) AS t FROM seasons").fetchone()
    if not row or not row["t"]:
        return True
    cutoff = (datetime.now() - timedelta(days=ttl_days)).isoformat(timespec="seconds")
    return row["t"] < cutoff


def save_seasons(conn: sqlite3.Connection, items: list[Season]) -> None:
    if not items:
        return
    now = datetime.now().isoformat(timespec="seconds")
    for s in items:
        conn.execute(
            "INSERT INTO seasons (no, name, start_date, end_date, fetched_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(no) DO UPDATE SET name=excluded.name,"
            " start_date=excluded.start_date, end_date=excluded.end_date,"
            " fetched_at=excluded.fetched_at",
            (s.no, s.name, s.start.isoformat(), s.end.isoformat(), now))
    conn.commit()


def save_team_colors(conn: sqlite3.Connection,
                     colors: dict[str, tuple],
                     fetched_at: datetime | None = None) -> None:
    """colors: {닉네임: (넥슨 팀컬러 이름, 팀가치[, 엠블럼 키])} — 화면 글자(teamcolor.label)가 아니라 원값.

    team_color 가 빈 문자열("찾지 못함")이어도 저장한다 — TTL 안에는
    없는 상대를 매번 다시 조회하지 않게. 팀가치는 랭커로 찾아진 상대만
    있고(top 10,000 밖이면 None) 팀컬러와 항상 같이 갱신된다.
    fetched_at: 값을 실제로 읽은 시각 — 랭킹 스냅숏에서 채웠으면 스냅숏 시각(지금 시각을 넣으면
    7일 유효기간이 최대 8일이 된다). 엠블럼은 "시각\t키" 로 — 옛 버전이 이름만 바꾼 줄을 가려내려고(_emblem_of)."""
    if not colors:
        return
    now = (fetched_at or datetime.now()).isoformat(timespec="seconds")
    for nickname, v in colors.items():
        color, value = v[0], v[1]
        emblem = v[2] if len(v) > 2 else ""
        conn.execute(
            "INSERT INTO team_colors (nickname, team_color, team_value, fetched_at, emblem)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(nickname) DO UPDATE SET team_color=excluded.team_color,"
            " team_value=excluded.team_value, fetched_at=excluded.fetched_at, emblem=excluded.emblem",
            (nickname, color, value, now, f"{now}\t{emblem}" if emblem else None))
    conn.commit()


# ── ELO 기록 (1.1.1 — 그래프는 1.3.1) ─────────────────────────────────────────

def save_elo(conn: sqlite3.Connection, ouid: str, elo: float, rank: int | None,
             profile_sn: int | None = None, nickname: str = "", source: str = "search",
             taken_at: datetime | None = None, team_value: int | None = None) -> bool:
    """검색 때 받은 ELO 를 한 줄 — 마지막 줄과 점수·순위·구단가치가 같으면 안 적는다(같은 날 재검색이 줄을 불리지 않게).
    → 적었나."""
    # 같은 출처의 마지막 줄과만 비교한다 — 마지막 줄이 스냅숏 출처면 같은 검색 값이 매번 새 줄이 됐다(1.3.1 검토 B 2-12)
    last = conn.execute("SELECT elo, rank, team_value FROM elo_history WHERE ouid = ? AND source = ?"
                        " ORDER BY taken_at DESC LIMIT 1", (ouid, source)).fetchone()
    if last is not None and last["elo"] == elo and last["rank"] == rank and last["team_value"] == team_value:
        return False
    cur = conn.execute("INSERT OR IGNORE INTO elo_history (ouid, profile_sn, nickname, taken_at, elo, rank, source,"
                       " team_value) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (ouid, profile_sn, nickname, (taken_at or datetime.now()).isoformat(timespec="seconds"),
                        elo, rank, source, team_value))
    conn.commit()
    return cur.rowcount > 0


def save_elo_snapshots(conn: sqlite3.Connection, ouid: str, rows: list[tuple]) -> int:
    """따라가기 계정의 스냅숏 점들 — rows: (taken_at ISO, elo, rank, profile_sn, nickname, team_value). 이미 있으면
    빈 구단가치만 채운다(ux_elo_src — 14일치를 매번 다시 넘겨도 멱등 · 55 전에 넣은 줄도 다음 회차에 찬다).
    한 계정 한 트랜잭션(수집을 끊을 때 잠금이 오래 안 남게). → 새로 넣은 줄 수(구단가치만 채운 줄은 안 센다)."""
    count = "SELECT COUNT(*) FROM elo_history WHERE ouid = ?"
    with conn:
        before = conn.execute(count, (ouid,)).fetchone()[0]
        conn.executemany("INSERT INTO elo_history (ouid, profile_sn, nickname, taken_at, elo, rank, source, team_value)"
                         " VALUES (?, ?, ?, ?, ?, ?, 'snapshot', ?)"
                         " ON CONFLICT(ouid, taken_at, source) DO UPDATE SET"
                         " team_value = COALESCE(elo_history.team_value, excluded.team_value)",
                         [(ouid, sn, nick, t, elo, rank, tv) for t, elo, rank, sn, nick, tv in rows])
        return conn.execute(count, (ouid,)).fetchone()[0] - before


def _clear_marker(db_path: Path | str) -> Path:
    p = Path(db_path)
    return p.with_name(p.name + ".elo-clear-pending")


def mark_clear_elo(db_path: Path | str, keep_ouid: str | None) -> None:
    """ELO 지우기가 잠김 등으로 실패했다 — 표시를 남겨 다음에 켤 때(clear_elo_pending) 지운다.
    조용히 넘기면 사용자에겐 지웠다고 보인다(1.3.1 검토 A 마지막 7). 둘째 줄은 **누른 때의** 1시간 기록 토글(137 N10 —
    켜져 있었으면 따라가기 명단을 남긴다 · 옛 표시는 한 줄이라 꺼짐으로 읽는다)."""
    try:
        _clear_marker(db_path).write_text(f"{keep_ouid or ''}{chr(10)}track={1 if _keep_track_now() else 0}", encoding="utf-8")
    except OSError:
        pass


def clear_elo_pending(db_path: Path | str) -> bool:
    """켤 때 — 지난번에 못 지운 ELO 기록이 있으면 지금 지운다. → 지울 게 있었나."""
    m = _clear_marker(db_path)
    if not m.exists():
        return False
    lines = m.read_text(encoding="utf-8", errors="replace").splitlines() or [""]
    keep = lines[0].strip() or None
    keep_track = any(x.strip() == "track=1" for x in lines[1:])
    conn = open_db(db_path)
    try:
        clear_elo(conn, keep, keep_track=keep_track)
    finally:
        conn.close()
    m.unlink(missing_ok=True)
    return True


# ── ELO 따라가기 목록 (1.3.1 — 최대 config.ELO_TRACK_MAX 명) ────────────────────

class TrackFull(Exception):
    """따라가기 목록이 이미 가득 찼다."""


def track_list(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT ouid, profile_sn, nickname, added_at FROM elo_track ORDER BY added_at")]


def track_add(conn: sqlite3.Connection, ouid: str, profile_sn: int | None, nickname: str,
              limit: int | None = None) -> None:
    """목록에 넣는다(이미 있으면 프로필 번호·닉네임만 고침). 가득 차면 TrackFull."""
    limit = config.ELO_TRACK_MAX if limit is None else limit
    with conn:
        have = conn.execute("SELECT 1 FROM elo_track WHERE ouid = ?", (ouid,)).fetchone()
        if have:
            conn.execute("UPDATE elo_track SET profile_sn = COALESCE(?, profile_sn), nickname = ? WHERE ouid = ?",
                         (profile_sn, nickname, ouid))
            return
        if conn.execute("SELECT COUNT(*) FROM elo_track").fetchone()[0] >= limit:
            raise TrackFull()
        conn.execute("INSERT INTO elo_track (ouid, profile_sn, nickname, added_at) VALUES (?, ?, ?, ?)",
                     (ouid, profile_sn, nickname, datetime.now().isoformat(timespec="seconds")))


def track_remove(conn: sqlite3.Connection, ouid: str) -> None:
    """목록에서만 뺀다 — 이미 쌓인 점은 남는다(지우기는 [수집 기록 지우기])."""
    with conn:
        conn.execute("DELETE FROM elo_track WHERE ouid = ?", (ouid,))


def elo_history(conn: sqlite3.Connection, ouid: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT taken_at, elo, rank, profile_sn, nickname, source, team_value FROM elo_history"
        " WHERE ouid = ? ORDER BY taken_at", (ouid,))]


def elo_hourly_rows(conn: sqlite3.Connection, ouid: str, season_from: str) -> list[dict]:
    """1시간 기록(137 [시간별]) — 한 계정의 한 시즌(`season_from`) 줄, 오래된 것부터. 시각은 넥슨 기준 시각."""
    return [dict(r) for r in conn.execute(
        "SELECT taken_at, elo, rank, team_value, win, draw, lose FROM elo_hourly"
        " WHERE ouid = ? AND season_from = ? ORDER BY taken_at", (ouid, season_from))]


def elo_cut_hourly_rows(conn: sqlite3.Connection, season_from: str, ranks) -> dict[int, list[tuple[str, float]]]:
    """1시간 순위 컷(137) — {순위: [(기준 시각, 점수)]} 한 시즌 · 고른 순위만. 그 시간에 그 순위가 쪽에 없었으면 줄이 없다(R11)."""
    want = {int(r) for r in ranks}
    out: dict[int, list[tuple[str, float]]] = {}
    for t, rank, elo in conn.execute("SELECT taken_at, rank, elo FROM elo_cut_hourly WHERE season_from = ?"
                                     " ORDER BY taken_at, rank", (season_from,)):
        if rank in want and elo is not None:
            out.setdefault(rank, []).append((t, elo))
    return out


PREDICT_FINAL_PREFIX = "predict_final:"      # trade_state 키 predict_final:<ouid>:<season_start> = JSON {rank, state, first, last}


def _keep_track_now() -> bool:
    """1시간 기록 토글이 켜져 있나(.env 값 — 웹 데이터와 무관하게 사용자가 켜 둔 것) — 그러면 랭킹 수집 지우기가 명단을 남긴다(R13).
    노트북이 1시간 기록을 받는 중(.env FIFA_LAPTOP_HOST)이어도 남긴다 — 이 PC 토글은 꺼 두는 게 맞고, 비운 명단이 노트북에 가면
    노트북 따라가기가 조용히 멈춘다(138 조각 ② 2판 [상]1)."""
    return bool(config.TRACK_HOURLY_ON) or config.read_laptop_host() is not None


def clear_elo(conn: sqlite3.Connection, keep_ouid: str | None = None, keep_track: bool | None = None) -> int:
    """ELO 기록 지우기 — keep_ouid 가 있으면 그 계정 것만 남긴다. → 지운 줄 수.
    따라가기 명단(elo_track)은 1시간 기록 토글이 켜져 있으면 남긴다(137 R13 · N10 — 명단은 사용자가 고른 것이고, 비우면 1시간 기록이
    조용히 멈춘다). 판정은 여기 한 곳 · keep_track 을 주면 그 값(미뤄 지우는 길이 누른 때의 값을 넘긴다). 1시간 기록 표는 안 건드린다."""
    if keep_track is None:
        keep_track = _keep_track_now()
    # 따라가기 목록도 같은 규칙 — 남길 계정 외에는 같이 빠진다(지운 사람이 다음 회차에 다시 쌓이지 않게)
    if keep_ouid:
        cur = conn.execute("DELETE FROM elo_history WHERE ouid <> ?", (keep_ouid,))
        if not keep_track:
            conn.execute("DELETE FROM elo_track WHERE ouid <> ?", (keep_ouid,))
        conn.execute("DELETE FROM predictions WHERE ouid <> ?", (keep_ouid,))
        conn.execute("DELETE FROM trade_state WHERE key LIKE ? AND key NOT LIKE ?",
                     (PREDICT_FINAL_PREFIX + "%", f"{PREDICT_FINAL_PREFIX}{keep_ouid}:%"))
    else:
        cur = conn.execute("DELETE FROM elo_history")
        if not keep_track:
            conn.execute("DELETE FROM elo_track")
        conn.execute("DELETE FROM predictions")
        conn.execute("DELETE FROM trade_state WHERE key LIKE ?", (PREDICT_FINAL_PREFIX + "%",))
    conn.commit()
    return cur.rowcount


# ── 시즌 말 순위 예측 (1.3.1) ────────────────────────────────────────────────

def match_dates(conn: sqlite3.Connection, ouid: str, since: str, match_type: int = config.DEFAULT_MATCH_TYPE) -> list[datetime]:
    """그 계정의 since(KST · ISO 또는 날짜) 뒤 경기 시각(KST) — 예측의 내 하루 경기 수. 몰수·오류 경기도 넥슨 ELO 에
    들어가므로 다 센다. 원문 열은 UTC 라 경계를 원문 꼴로 바꿔 비교한다(열을 SQL 안에서 고치면 색인을 못 쓴다)."""
    out = []
    for r in conn.execute("SELECT m.match_date FROM matches m INDEXED BY idx_matches_type_date"
                          " JOIN match_players p ON p.match_id = m.match_id"
                          " WHERE m.match_type = ? AND m.match_date >= ? AND p.ouid = ?",
                          (match_type, matchtime.raw_bound(since), ouid)):
        when = matchtime.parse(r["match_date"])
        if when is not None:
            out.append(when)
    return out


def save_prediction(conn: sqlite3.Connection, ouid: str, made_at: datetime, *, profile_sn, season_start, end_source,
                    p200: float, p1000: float, lo: int | None, hi: int | None) -> None:
    """계정마다 하루 한 줄 — 같은 날 다시 계산하면 그날 마지막 것으로(PRIMARY KEY 가 지킨다)."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO predictions (ouid, day, made_at, profile_sn, season_start, end_source,"
                     " p200, p1000, lo, hi) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (ouid, made_at.date().isoformat(), made_at.isoformat(timespec="seconds"), profile_sn,
                      season_start, end_source, p200, p1000, lo, hi))


def set_prediction_final(conn: sqlite3.Connection, ouid: str, season_start: str, *, rank: int | None, state: str,
                         checked_at: str) -> int:
    """그 계정·시즌의 예측 줄 중 결과가 비어 있는(또는 다른) 것에 최종 순위 사본을 채운다 → 바꾼 줄 수."""
    with conn:
        cur = conn.execute("UPDATE predictions SET final_rank = ?, final_state = ?, final_checked_at = ?"
                           " WHERE ouid = ? AND season_start = ? AND (final_state IS NOT ? OR final_rank IS NOT ?)",
                           (rank, state, checked_at, ouid, season_start, state, rank))
    return cur.rowcount


def predictions(conn: sqlite3.Connection, ouid: str | None = None) -> list[dict]:
    """예측 기록(날짜순) — tools/check_predictions.py · check_api."""
    if ouid is None:
        return [dict(r) for r in conn.execute("SELECT * FROM predictions ORDER BY ouid, day")]
    return [dict(r) for r in conn.execute("SELECT * FROM predictions WHERE ouid = ? ORDER BY day", (ouid,))]


# ── 거래 기록 (1.4.1 — 키 주인 것만, 받는 규칙은 tradecollect.py) ─────────────────────

# 키가 바뀌면 지우는 상태 — 받기 진행(done·top_stop)과 하루 제한(fetched_at). my_ouid 는 지우지 않고 '확인 전'으로 옮긴다
TRADE_PROGRESS_PREFIXES = ("done_", "top_stop_")


def key_fingerprint(api_key: str) -> str:
    """키 지문 — 키 자체는 DB 에 안 남긴다."""
    return hashlib.sha256((api_key or "").strip().encode("utf-8")).hexdigest()[:16]


def trade_state(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM trade_state")}


def _put_state(conn: sqlite3.Connection, items: dict) -> None:
    for k, v in items.items():
        if v is None:
            conn.execute("DELETE FROM trade_state WHERE key = ?", (k,))
        else:
            conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)", (k, str(v)))


def set_trade_state(conn: sqlite3.Connection, **items) -> None:
    """값이 None 이면 그 줄을 지운다. 한 트랜잭션."""
    with conn:
        _put_state(conn, items)


def my_account(conn: sqlite3.Connection, match_type: int) -> dict | None:
    """[가계부] 띠에서 정한 내 계정 {ouid, nickname} — 계정 목록에 그 줄이 있고 저장된 경기가 1판 이상일 때만(108 C).
    키 지문은 안 본다 — 키가 바뀌면 거래 받기가 my_ouid 를 비운다(reset_trades_for_key · J5)."""
    mine = trade_state(conn).get("my_ouid")
    if not mine:
        return None
    row = conn.execute("SELECT ouid, nickname FROM accounts WHERE ouid = ?", (mine,)).fetchone()
    if row is None or not match_count(conn, mine, match_type):
        return None
    return {"ouid": row["ouid"], "nickname": row["nickname"] or ""}


def reset_trades_for_key(conn: sqlite3.Connection, fp: str) -> None:
    """키가 바뀌었다 — 거래는 옛 지문으로 trades_prev 에 옮기고, 받기 상태를 비우고 새 지문으로. 한 트랜잭션
    (docs/DONE.md 1.4.1 키 바뀜). 내 계정은 '확인 전'으로 옮긴다. 확인 전에 키가 또 바뀌었으면(my_ouid 가 비었다) 확인 전 값을 그대로 둔다."""
    with conn:
        st = trade_state(conn)
        conn.execute("INSERT OR IGNORE INTO trades_prev (key_fp, kind, sale_sn, trade_date, spid, grade, value)"
                     " SELECT ?, kind, sale_sn, trade_date, spid, grade, value FROM trades", (st.get("key_fp") or "",))
        conn.execute("DELETE FROM trades")
        for k in st:
            if k.startswith(TRADE_PROGRESS_PREFIXES) or k == "fetched_at":
                conn.execute("DELETE FROM trade_state WHERE key = ?", (k,))
        mine = st.get("my_ouid")
        _put_state(conn, {"key_fp": fp, "my_ouid": None,
                          "my_ouid_unconfirmed": mine if mine else st.get("my_ouid_unconfirmed")})


def restore_prev_trades(conn: sqlite3.Connection, fp: str) -> int:
    """이 지문으로 옮겨 둔 옛 거래를 되돌린다 → 새로 들어간 줄 수. 다시 받기를 끝낸 뒤에만 부른다(tradecollect) —
    받는 도중에 넣으면 아래쪽 이어 받기의 시작 쪽(저장 줄 수 − 100)이 넥슨 목록보다 커져 옛 거래를 건너뛴다."""
    with conn:
        before = conn.total_changes
        conn.execute("INSERT OR IGNORE INTO trades (kind, sale_sn, trade_date, spid, grade, value)"
                     " SELECT kind, sale_sn, trade_date, spid, grade, value FROM trades_prev WHERE key_fp = ?", (fp,))
        added = conn.total_changes - before
        conn.execute("DELETE FROM trades_prev WHERE key_fp = ?", (fp,))
        return added


def save_trades(conn: sqlite3.Connection, kind: str, rows: list[dict]) -> int:
    """거래 한 쪽을 한 트랜잭션으로 → 새로 들어간 줄 수. 필드가 빠진 줄만 버린다(나머지는 넣는다)."""
    vals = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        sn, when = r.get("saleSn"), r.get("tradeDate")
        if not sn or not isinstance(when, str):
            continue
        vals.append((kind, str(sn), when, _int_or_none(r.get("spid")), _int_or_none(r.get("grade")),
                     _int_or_none(r.get("value"))))
    with conn:
        before = conn.total_changes
        conn.executemany("INSERT OR IGNORE INTO trades (kind, sale_sn, trade_date, spid, grade, value)"
                         " VALUES (?, ?, ?, ?, ?, ?)", vals)
        return conn.total_changes - before


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def trade_count(conn: sqlite3.Connection, kind: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM trades WHERE kind = ?", (kind,)).fetchone()[0]


def trade_latest(conn: sqlite3.Connection, kind: str | None = None) -> str | None:
    """저장된 가장 최근 거래 시각(ISO) — kind 가 없으면 두 종류 중."""
    if kind is None:
        return conn.execute("SELECT MAX(trade_date) FROM trades").fetchone()[0]
    return conn.execute("SELECT MAX(trade_date) FROM trades WHERE kind = ?", (kind,)).fetchone()[0]


def load_trades(conn: sqlite3.Connection) -> list[dict]:
    """거래 전부(순서 없음 — 정렬은 squad_timeline.parse_trades 가. ORDER BY 는 임시 정렬을 만든다, test_rules)."""
    return [dict(r) for r in conn.execute(
        "SELECT kind, sale_sn, trade_date, spid, grade, value FROM trades")]


def bought_cards(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """산 적 있는 (카드, 강화) — 내 계정 힌트(R2 · (카드, 강화) 단위)."""
    # DISTINCT 는 SQL 대신 집합으로 — 임시 정렬(TEMP B-TREE)을 안 만든다(test_rules)
    return {(r[0], r[1]) for r in conn.execute(
        "SELECT spid, grade FROM trades WHERE kind = 'buy' AND spid IS NOT NULL")}


def account_nickname(conn: sqlite3.Connection, ouid: str) -> str | None:
    row = conn.execute("SELECT nickname FROM accounts WHERE ouid = ?", (ouid,)).fetchone()
    return row[0] if row else None


# ── 카드 시세 캐시 (공용 부품 B — 1.4.1 은 시세만) ─────────────────────────────

def save_card_prices(conn: sqlite3.Connection, spid: int, prices: dict[int, int], day: str) -> None:
    """그 카드 강화 단계 전부를 한 트랜잭션으로(day = 로컬 날짜 ISO)."""
    with conn:
        conn.executemany("INSERT OR REPLACE INTO card_prices (spid, grade, price, fetched_on) VALUES (?, ?, ?, ?)",
                         [(spid, g, p, day) for g, p in prices.items()])


def card_price_fresh(conn: sqlite3.Connection, spid: int, day: str) -> bool:
    return conn.execute("SELECT 1 FROM card_prices WHERE spid = ? AND fetched_on = ? LIMIT 1",
                        (spid, day)).fetchone() is not None


def save_card_info(conn: sqlite3.Connection, spid: int, name, position, base_ovr, salary, day: str) -> None:
    with conn:
        conn.execute("INSERT OR REPLACE INTO card_info (spid, name, position, base_ovr, salary, fetched_on)"
                     " VALUES (?, ?, ?, ?, ?, ?)", (spid, name, position, base_ovr, salary, day))


def save_card_salary(conn: sqlite3.Connection, spids_salaries) -> None:
    """급여 열만 — 팀컬러 선수 목록(2.2.1)이 두 번째 출처. 그 JSON 의 OVR 은 선수 페이지 1강 OVR 과 달라(2026-10-06 실측
    122 vs 125) 안 쓴다. 줄이 없으면 base_ovr·position NULL · fetched_on "" 로 넣어 card_info_fresh 가 낡은 것으로 본다
    (칩 로더가 OVR 을 다시 읽는다). 이미 있는 줄의 name·position·base_ovr·fetched_on 은 건드리지 않는다."""
    rows = [(s, pay) for s, pay in spids_salaries if s is not None and pay is not None]
    if not rows:
        return
    with conn:
        conn.executemany("INSERT INTO card_info (spid, salary, fetched_on) VALUES (?, ?, '')"
                         " ON CONFLICT(spid) DO UPDATE SET salary = excluded.salary", rows)


def card_info_fresh(conn: sqlite3.Connection, spid: int, day: str, ttl_days: int) -> bool:
    """읽은 지 ttl_days 안인가(day = 오늘 ISO). 날짜가 깨졌으면 낡은 것으로."""
    r = conn.execute("SELECT fetched_on FROM card_info WHERE spid = ?", (spid,)).fetchone()
    if r is None:
        return False
    try:
        return (date.fromisoformat(day) - date.fromisoformat(r[0])).days < ttl_days
    except (TypeError, ValueError):
        return False


def load_card_info(conn: sqlite3.Connection, spids) -> dict[int, dict]:
    """카드 → {name, position, base_ovr, salary, fetched_on}. 없는 카드는 키가 없다."""
    out = {}
    for spid in set(spids):
        r = conn.execute("SELECT name, position, base_ovr, salary, fetched_on FROM card_info WHERE spid = ?",
                         (spid,)).fetchone()
        if r is not None:
            out[spid] = dict(r)
    return out


# ── 팀컬러 효과 캐시(2.2.1) ──────────────────────────────────────────────────

def _cache_fresh(fetched_on: str | None, today: date, days: int) -> bool:
    try:
        return (today - date.fromisoformat(fetched_on or "")).days < days
    except ValueError:
        return False


def save_teamcolor_meta(conn: sqlite3.Connection, items, day: str) -> None:
    """목록 전부를 한 트랜잭션으로 바꾼다(넥슨이 뺀 팀컬러는 사라진다). items: teamcolor.TeamColorMeta."""
    with conn:
        conn.execute("DELETE FROM teamcolor_meta")
        conn.executemany(
            "INSERT OR REPLACE INTO teamcolor_meta (id, name, emblem, emblem_url, max_step, members, effects, fetched_on)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(m.id, m.name, m.emblem, m.emblem_url, m.max_step, m.members, "\n".join(m.effects), day) for m in items])


def load_teamcolor_meta(conn: sqlite3.Connection, today: date | None = None, days: int = 7) -> tuple[list[dict], bool]:
    """→ (목록 [{id, name, emblem, emblem_url, max_step, members, effects(list), fetched_on}], days 안인가).
    낡았어도 준다 — 웹 데이터가 꺼졌거나 실패하면 옛 값과 날짜를 보인다. 비었으면 ([], False)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, name, emblem, emblem_url, max_step, members, effects, fetched_on FROM teamcolor_meta")]
    for r in rows:
        r["effects"] = [e for e in (r["effects"] or "").split("\n") if e]
    if not rows:
        return [], False
    return rows, _cache_fresh(min(r["fetched_on"] for r in rows), today or date.today(), days)


def save_teamcolor_steps(conn: sqlite3.Connection, teamcolor_id: int, steps, day: str) -> None:
    """한 팀컬러의 단계 전부를 바꾼다. steps: teamcolor.Step."""
    with conn:
        conn.execute("DELETE FROM teamcolor_steps WHERE id = ?", (teamcolor_id,))
        conn.executemany("INSERT OR REPLACE INTO teamcolor_steps (id, step, members, effects, fetched_on)"
                         " VALUES (?, ?, ?, ?, ?)",
                         [(teamcolor_id, s.step, s.members, "\n".join(s.effects), day) for s in steps])


def load_teamcolor_steps(conn: sqlite3.Connection, teamcolor_id: int, today: date | None = None,
                         days: int = 7) -> tuple[list[dict], str, bool]:
    """→ (단계 [{step, members, effects(list)}] 단계 순, 받은 날, days 안인가). 없으면 ([], "", False)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT step, members, effects, fetched_on FROM teamcolor_steps WHERE id = ?", (teamcolor_id,))]
    if not rows:
        return [], "", False
    rows.sort(key=lambda r: r["step"])
    for r in rows:
        r["effects"] = [e for e in (r["effects"] or "").split("\n") if e]
    day = min(r["fetched_on"] for r in rows)
    return rows, day, _cache_fresh(day, today or date.today(), days)


def load_step_members(conn: sqlite3.Connection) -> list[tuple[int, int, int | None]]:
    """팀컬러 단계표 전부 → [(id, 단계, 그 단계에 필요한 인원)] — 110 R1 이 랭커 팀컬러 인원을 단계로 바꾸는 재료. 낡아도 준다(단계표는 안 바뀐다)."""
    return [(r[0], r[1], r[2]) for r in conn.execute("SELECT id, step, members FROM teamcolor_steps")]


def budget_take(conn: sqlite3.Connection, day: str, kind: str, cap: int | None) -> bool:
    """그날 그 종류 요청을 하나 쓴다 — 상한(cap)에 닿았으면 안 쓰고 False. 요청을 보내기 직전에만 부른다.

    읽고-더하기를 한 쓰기 트랜잭션으로(BEGIN IMMEDIATE) — 같은 종류 로더 둘(비교 화면의 축구장 둘)이 겹쳐도 상한을 안 넘는다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT attempts FROM api_budget WHERE day = ? AND kind = ?", (day, kind)).fetchone()
        used = r[0] if r else 0
        if cap is not None and used >= cap:
            conn.rollback()
            return False
        conn.execute("INSERT INTO api_budget (day, kind, attempts) VALUES (?, ?, 1)"
                     " ON CONFLICT(day, kind) DO UPDATE SET attempts = attempts + 1", (day, kind))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return True


def squad_take(conn: sqlite3.Connection, day: str, cap: int, on_at: str) -> int | None:
    """같은 OVR 비교 자료(122) 요청 하나 — 하루 계수와 "켠 뒤 누적"(trade_state squad_cmp_req)을 **한 트랜잭션**에서 올린다 → 누적.
    상한이면 안 쓰고 None. 켠 시각이 달라지면 누적은 1부터다(키를 바꿔 다시 켠 사람의 옛 키 몫이 안 섞이게)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT attempts FROM api_budget WHERE day = ? AND kind = ?", (day, BUDGET_SQUAD)).fetchone()
        if (r[0] if r else 0) >= cap:
            conn.rollback()
            return None
        conn.execute("INSERT INTO api_budget (day, kind, attempts) VALUES (?, ?, 1)"
                     " ON CONFLICT(day, kind) DO UPDATE SET attempts = attempts + 1", (day, BUDGET_SQUAD))
        n = squad_req(conn, on_at) + 1
        _put_state(conn, {SQUAD_REQ_KEY: json.dumps({"on": on_at, "n": n}, separators=(",", ":"))})
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return n


def squad_req(conn: sqlite3.Connection, on_at: str) -> int:
    """켠 시각 on_at 뒤로 보낸 요청 수(다른 시각에 켠 것이면 0)."""
    r = conn.execute("SELECT value FROM trade_state WHERE key = ?", (SQUAD_REQ_KEY,)).fetchone()
    try:
        d = json.loads(r[0]) if r else {}
        return int(d["n"]) if d.get("on") == on_at else 0
    except (ValueError, TypeError, KeyError, AttributeError):
        return 0


def budget_used(conn: sqlite3.Connection, day: str, kind: str) -> int:
    r = conn.execute("SELECT attempts FROM api_budget WHERE day = ? AND kind = ?", (day, kind)).fetchone()
    return r[0] if r else 0


BUDGET_OPENAPI = "openapi"          # 다른 로더(검색·거래·랭커 기록)의 최종 429 표시만
BUDGET_RANKER_PICK = "ranker_pick"
BUDGET_OWNER_DIST = "owner_dist"    # 구단주 분포(49단계) — 자기 429 는 BUDGET_OPENAPI 에도 남겨 다른 로더가 같이 멈춘다
BUDGET_SQUAD = "squad_cmp"          # 같은 OVR 비교 자료(122) — 429 는 개발 키로 보이면 여기만, 아니면 BUDGET_OPENAPI 에도
BUDGET_SQUAD_CARD = "squad_card"    # 그 선발의 카드 시뮬레이터(웹 · 조각 ②) — 막힘 squad_card_block · 형식 squad_card_format
SQUAD_REQ_KEY = "squad_cmp_req"     # trade_state — 켠 시각과 그 뒤 누적 요청 수(JSON)
# 포지션 특성(32단계) — 오픈API 는 ranker_pick 한 장부(429 도)에 더해 201~500 몫만 따로 센다(trait_share · 429 는 안 적는다).
# 웹(스쿼드메이커)은 trait_web 이 하루 요청 · 그날 멈춤 표시는 hit_429 칸에: 막힘(403·429·Cloudflare)은 trait_web_block,
# 응답 구조 바뀜은 trait_web_format — 막힘 날짜가 이어진 수(trait_block_streak)로 스스로 끈다
BUDGET_TRAIT_SHARE = "trait_share"
BUDGET_TRAIT_WEB = "trait_web"
BUDGET_TRAIT_WEB_BLOCK = "trait_web_block"
BUDGET_TRAIT_WEB_FORMAT = "trait_web_format"
# 저장 전술(110 ④) — 웹은 특성과 따로 세고 막힘·형식도 따로. 막힘은 같은 주소라 특성·카드·스펙업이 같이 쉰다(card_block_kinds)
BUDGET_TACTIC_WEB = "tactic_web"
BUDGET_TACTIC_WEB_BLOCK = "tactic_web_block"
BUDGET_TACTIC_WEB_FORMAT = "tactic_web_format"
BUDGET_TACTIC_API = "tactic_api"
BUDGET_TRACK = "track_hourly"       # 따라가기 1시간 기록(137) — 홈페이지 요청 + 닉네임 확인 · 막힘은 track_hourly_block
BUDGET_TRAIT_MINE_NOUSER = "trait_mine_nouser"   # 57 K12 — 내 닉네임을 스쿼드메이커에서 못 찾은 날(그날 다시 안 묻는다)


def budget_mark_429(conn: sqlite3.Connection, day: str, kind: str) -> None:
    """그날 그 종류가 최종 429 를 받았다 — 랭커 픽은 그날 다시 시작하지 않는다(내 검색이 먼저)."""
    with conn:
        conn.execute("INSERT INTO api_budget (day, kind, attempts, hit_429) VALUES (?, ?, 0, 1)"
                     " ON CONFLICT(day, kind) DO UPDATE SET hit_429 = 1", (day, kind))


def budget_hit_429(conn: sqlite3.Connection, day: str,
                   kinds=(BUDGET_OPENAPI, BUDGET_RANKER_PICK, BUDGET_OWNER_DIST)) -> bool:
    q = ",".join("?" * len(kinds))
    return conn.execute(f"SELECT 1 FROM api_budget WHERE day = ? AND kind IN ({q}) AND hit_429 = 1 LIMIT 1",
                        (day, *kinds)).fetchone() is not None


def trait_block_streak(conn: sqlite3.Connection) -> int:
    """특성 웹이 막힌 날이 몇 번 이어졌나 — 웹을 쓴 날(trait_web)을 최근부터 보며 막힘 표시가 있는 날을 센다.
    막힘 없이 받은 날이 나오면 거기서 끊는다(안 연 날은 세지도 끊지도 않는다 — "서로 다른 날")."""
    days: dict[str, bool] = {}
    for day, kind in conn.execute("SELECT day, kind FROM api_budget WHERE kind IN (?, ?) AND (attempts > 0 OR hit_429 = 1)",
                                  (BUDGET_TRAIT_WEB, BUDGET_TRAIT_WEB_BLOCK)):
        days[day] = days.get(day, False) or kind == BUDGET_TRAIT_WEB_BLOCK
    n = 0
    for day in sorted(days, reverse=True):
        if not days[day]:
            break
        n += 1
    return n


# 카드 정보 자동 채우기(51단계) — 앱은 card_backfill, 개발 PC 측정 도구는 card_backfill_dev(앱 장부를 인자로 우회하지 않게).
# 그날 멈춤 표시는 hit_429 칸에: <kind>_block(403·429·Cloudflare) · <kind>_format(구조 바뀜). 팀컬러 상세 몫은 <kind>_tc
BUDGET_CARD = "card_backfill"
BUDGET_CARD_DEV = "card_backfill_dev"


BUDGET_SPECUP = "specup"   # 스펙업 순서(121) — 화면이 보이는 동안 후보 카드의 선수 페이지·시뮬레이터·팀컬러 목록(specupcollect)


def card_block_kinds() -> tuple[str, ...]:
    """같은 IP 의 웹 길 막힘 표시 — 하나라도 그날 있으면 카드 백필(앱·측정 도구 둘 다)과 스펙업 받기는 그날 시작하지 않는다
    (B[중]11 · 5판 · 121 M3 이 카드 페이지를 읽는 쓰임 셋 — 가계부·축구장 칩·스펙업 — 을, 110 ④ 가 저장 전술을, 122 가 같은 OVR 카드를 더했다)."""
    return (BUDGET_TRAIT_WEB_BLOCK, BUDGET_TACTIC_WEB_BLOCK, f"{BUDGET_CARD}_block", f"{BUDGET_CARD_DEV}_block",
            "card_ledger_block", "card_chip_block", f"{BUDGET_SPECUP}_block", f"{BUDGET_SQUAD_CARD}_block",
            f"{BUDGET_TRACK}_block")


def card_block_streak(conn: sqlite3.Connection, kind: str, since_day: str) -> int:
    """카드 백필이 막힌 날이 몇 번 이어졌나 — trait_block_streak 와 같은 셈이되 since_day(토글을 켠 날) **뒤** 날만.
    켠 날 자체는 안 센다 — 막힘 기록이 날짜 단위라 켜기 전 막힘과 못 가른다(5판 · 대가: 하루 늦게 꺼진다)."""
    days: dict[str, bool] = {}
    block = f"{kind}_block"
    for day, k in conn.execute("SELECT day, kind FROM api_budget WHERE kind IN (?, ?) AND day > ?"
                               " AND (attempts > 0 OR hit_429 = 1)", (kind, block, since_day)):
        days[day] = days.get(day, False) or k == block
    n = 0
    for day in sorted(days, reverse=True):
        if not days[day]:
            break
        n += 1
    return n


def try_skip(conn: sqlite3.Connection, key: str, day: str) -> bool:
    """오늘 이미 시도했거나(성공·실패 모두) 형식 실패가 쌓여 쉬는 중이면 참 — 그 대상은 이번에 고르지 않는다."""
    r = conn.execute("SELECT day, fails FROM card_tries WHERE key = ?", (key,)).fetchone()
    if r is None:
        return False
    if r[0] == day:
        return True
    if r[1] >= config.CARD_TRY_MAX:
        try:
            return (date.fromisoformat(day) - date.fromisoformat(r[0])).days < config.CARD_TRY_REST_DAYS
        except ValueError:
            return False
    return False


def try_failed(conn: sqlite3.Connection, key: str) -> bool:
    """마지막 시도가 형식 실패였나(성공하면 fails 가 0 으로 돌아간다)."""
    r = conn.execute("SELECT fails FROM card_tries WHERE key = ?", (key,)).fetchone()
    return r is not None and r[0] > 0


def try_record(conn: sqlite3.Connection, key: str, day: str, ok: bool) -> None:
    """시도 하나를 적는다 — 성공이면 fails 0, 형식 실패면 1 더한다(쉼이 끝난 뒤의 첫 실패는 1 부터)."""
    with conn:
        r = conn.execute("SELECT day, fails FROM card_tries WHERE key = ?", (key,)).fetchone()
        fails = 0
        if not ok:
            prev = r[1] if r is not None else 0
            fails = 1 if prev >= config.CARD_TRY_MAX else prev + 1
        conn.execute("INSERT OR REPLACE INTO card_tries (key, day, fails) VALUES (?, ?, ?)", (key, day, fails))


SQL_IN_CHUNK = 500   # IN (…) 한 번에 넣는 수 — SQLite 변수 상한 안


def load_card_extras(conn: sqlite3.Connection, spids) -> dict[int, dict]:
    """카드 정보(card_extra) — 카드 → {height, weight, body, pos_ovr, club_tc, rel_tc, sim_on}. 없는 카드는 안 든다.
    화면 재료(`cardviews` · `teamcolor_calc`). sim_on 이 없으면 시뮬레이터를 안 읽은 반쪽 카드다."""
    ids = sorted(set(spids))
    out: dict[int, dict] = {}
    for i in range(0, len(ids), SQL_IN_CHUNK):
        part = ids[i:i + SQL_IN_CHUNK]
        marks = ",".join("?" * len(part))
        for sp, h, w, b, po, club, rel, sim in conn.execute(
                "SELECT spid, height, weight, body, pos_ovr, club_tc, rel_tc, sim_on FROM card_extra"
                f" WHERE spid IN ({marks})", part):
            out[sp] = {"height": h, "weight": w, "body": b, "pos_ovr": po, "club_tc": club, "rel_tc": rel, "sim_on": sim}
    return out


def save_card_price_days(conn: sqlite3.Connection, rows) -> None:
    """rows: (spid, grade, day, price 또는 None, src 비트). 같은 날 같은 강화를 두 쓰임이 적으면 비트를 합친다."""
    rows = list(rows)
    if not rows:
        return
    with conn:
        conn.executemany("INSERT INTO card_price_days (spid, grade, day, price, src) VALUES (?, ?, ?, ?, ?)"
                         " ON CONFLICT(spid, grade, day) DO UPDATE SET price = excluded.price,"
                         " src = src | excluded.src", rows)


def card_price_rows(conn: sqlite3.Connection, src_bit: int, cards=None) -> list[tuple[int, int, str, int | None]]:
    """날짜별 시세 (spid, 강화, 날, 시세 또는 None) — src 비트(1 내 카드 C5 · 2 C6 표본)가 선 줄만.
    cards: {(spid, 강화)} 를 주면 그 카드만(C5 — 내 선발 몇십 장). 표가 보관 70일이라 크지 않다."""
    rows = conn.execute("SELECT spid, grade, day, price FROM card_price_days WHERE (src & ?) != 0",
                        (src_bit,)).fetchall()
    out = [(r[0], r[1], r[2], r[3]) for r in rows]
    if cards is not None:
        out = [r for r in out if (r[0], r[1]) in cards]
    return out


def prune_card_price_days(conn: sqlite3.Connection, today: date) -> int:
    """보관(CARD_PRICE_KEEP_DAYS)이 지난 날짜별 시세를 지운다 — 출처·관문과 무관(꺼 둬도 안내문의 날 수가 거짓이 안 되게)."""
    cut = (today - timedelta(days=config.CARD_PRICE_KEEP_DAYS)).isoformat()
    with conn:
        return conn.execute("DELETE FROM card_price_days WHERE day < ?", (cut,)).rowcount


def mark_final_429(day: str, db_path: Path | str | None = None) -> None:
    """오픈API 로더(검색·거래·랭커 기록)가 재시도 끝에 429 로 실패했다 — 실패해도 조용히(표시 하나 때문에 로더가 죽지 않게)."""
    try:
        conn = open_db(db_path or config.DB_PATH)
        try:
            budget_mark_429(conn, day, BUDGET_OPENAPI)
        finally:
            conn.close()
    except sqlite3.Error:
        pass


# ── 랭커 픽(6) ───────────────────────────────────────────────────────────
PICK = "pick"
TRAIT = "trait"
RECOMMEND = "recommend"
SOURCE_TOP = {PICK: config.RANKER_PICK_TOP, TRAIT: config.TRAIT_TOP, RECOMMEND: config.RANKER_RECOMMEND_TOP}


def source_for_rank(rank, fallback: str) -> str:
    """그 순위를 담는 가장 좁은 구간(≤200 pick · ≤500 trait · 그 밖 recommend). 순위가 없으면 fallback.
    "pick 이 이긴다"였던 때는 150→300위로 내려간 사람이 pick 으로 남아 켤 때 정리가 "pick 인데 200 초과"로 지우고
    다음 날 처음 보는 사람으로 3요청을 다시 썼다(32단계 검토 A)."""
    if rank is None:
        return fallback
    for src, top in sorted(SOURCE_TOP.items(), key=lambda kv: kv[1]):
        if rank <= top:
            return src
    return RECOMMEND


def ranker_squads(conn: sqlite3.Connection) -> dict[int, dict]:
    return {r["profile_sn"]: dict(r) for r in conn.execute("SELECT * FROM ranker_squads")}


def save_ranker_squad(conn: sqlite3.Connection, profile_sn: int, *, nickname, ouid, rank, match_id, match_day,
                      fetched_at: str, fail, source: str) -> None:
    """한 랭커 줄. 출처는 저장 때 순위로 정한다(source_for_rank — source 는 순위가 없을 때만) · 정리 기준이 된다."""
    with conn:
        conn.execute(
            "INSERT INTO ranker_squads (profile_sn, nickname, ouid, rank, match_id, match_day, fetched_at, fail, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(profile_sn) DO UPDATE SET nickname=excluded.nickname,"
            " ouid=excluded.ouid, rank=excluded.rank, match_id=excluded.match_id, match_day=excluded.match_day,"
            " fetched_at=excluded.fetched_at, fail=excluded.fail, source=excluded.source",
            (profile_sn, nickname, ouid, rank, match_id, match_day, fetched_at, fail, source_for_rank(rank, source)))


def trait_squads(conn: sqlite3.Connection) -> dict[int, dict]:
    """특성 줄 전부 — body 는 풀어서(깨진 줄은 빈 목록 — 한 줄 때문에 집계가 죽지 않게)."""
    out = {}
    for r in conn.execute("SELECT * FROM trait_squads"):
        d = dict(r)
        try:
            body = _loads(d["body"]) if d["body"] else []
        except Exception:
            body = []
        d["body"] = body if isinstance(body, list) else []
        out[d["profile_sn"]] = d
    return out


def save_trait_squad(conn: sqlite3.Connection, profile_sn: int, *, source: str, rank, match_id, formation, team,
                     body: list | None, state: str, collect_on_at, match_day, checked_at: str, fail=None) -> None:
    """한 사람 한 줄(덮어씀) — 한 트랜잭션(저장 중 종료돼도 반쪽 줄이 안 남는다)."""
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")) if body is not None else None
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO trait_squads (profile_sn, source, rank, match_id, formation, team, body, state,"
            " collect_on_at, match_day, checked_at, fail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (profile_sn, source, rank, match_id, formation, team, raw, state, collect_on_at, match_day, checked_at, fail))


def touch_trait_squad(conn: sqlite3.Connection, profile_sn: int, *, rank, checked_at: str) -> None:
    """경기가 그대로인 다시 확인(요청 0) — checked_at·순위만 새로. 안 그러면 경기를 안 한 랭커의 줄이 14일 정리에 지워진다(검토 B)."""
    with conn:
        conn.execute("UPDATE trait_squads SET checked_at = ?, rank = ? WHERE profile_sn = ?", (checked_at, rank, profile_sn))


def prune_trait_squads(conn: sqlite3.Connection, *, on_at: str | None, keep: set[int] | None = None,
                       today: date | None = None) -> int:
    """켤 때 정리(D3·D5 ②) → 지운 줄 수. ① checked_at 이 RANK_RAW_KEEP_DAYS 지난 줄 ② keep(지금 스냅숏 TRAIT_TOP 안)에 없는 줄 —
    keep 이 None 이거나 비면 건너뛴다(스냅숏 없음·rank.db 못 엶에 전부 지우지 않게) ③ 저장 때 켠 시각이 on_at 과 다른 줄
    (옛 버전에서 껐다 다시 켠 경우 — 꺼짐 판정만으론 놓친다 · 둘 다 None 이면 같음). 수집이 꺼져 있을 때 전부 지우기는
    purge_ranker_data(everything) 쪽."""
    today = today or date.today()
    cutoff = (today - timedelta(days=config.RANK_RAW_KEEP_DAYS)).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        n = conn.execute("DELETE FROM trait_squads WHERE checked_at < ? OR IFNULL(collect_on_at, '') != ?",
                         (cutoff, on_at or "")).rowcount
        if keep:
            drop = [r[0] for r in conn.execute("SELECT profile_sn FROM trait_squads") if r[0] not in keep]
            for i in range(0, len(drop), 500):
                chunk = drop[i:i + 500]
                n += conn.execute(f"DELETE FROM trait_squads WHERE profile_sn IN ({','.join('?' * len(chunk))})",
                                  chunk).rowcount
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    if n:
        _checkpoint_quiet(conn)
    return n


def _checkpoint_quiet(conn: sqlite3.Connection) -> None:
    """WAL 에 지우기 전 페이지가 남는다 — 본 파일로 옮기고 비운다(다른 연결이 읽는 중이면 다음 기회에, 실패해도 조용히)."""
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass


def mark_ranker_match(conn: sqlite3.Connection, match_id: str, day: str) -> None:
    """랭커 픽으로 받은(또는 다시 확인한) 경기 — fetched_on 을 오늘로. 활동 중인 랭커 경기가 14일 정리에 지워지지 않게."""
    with conn:
        conn.execute("INSERT INTO ranker_matches (match_id, fetched_on) VALUES (?, ?)"
                     " ON CONFLICT(match_id) DO UPDATE SET fetched_on = excluded.fetched_on", (match_id, day))


def has_match(conn: sqlite3.Connection, match_id: str) -> bool:
    return conn.execute("SELECT 1 FROM matches WHERE match_id = ?", (match_id,)).fetchone() is not None


def load_match(conn: sqlite3.Connection, match_id: str) -> dict | None:
    r = conn.execute("SELECT payload FROM matches WHERE match_id = ?", (match_id,)).fetchone()
    if r is None:
        return None
    try:
        d = _loads(r[0])
    except Exception:
        return None
    return d if isinstance(d, dict) else None


def purge_ranker_data(conn: sqlite3.Connection, *, everything: bool, today: date | None = None,
                      cache_dir: Path | None = None) -> int:
    """랭커 픽 데이터 지우기 → 지운 경기 수. everything 이면 전부([수집 기록 지우기] · 수집 끄기), 아니면 14일 정리
    (ranker_matches.fetched_on · ranker_squads.fetched_at 이 RANK_RAW_KEEP_DAYS 지난 것 · 출처 범위 밖 랭커).

    지우는 경기는 **검색한 계정(accounts)이 안 나온** 랭커 픽 경기만 — 그 경기의 matches · match_players · .cache ·
    squad_match · match_squads 줄, 그 뒤 아무 색인도 안 가리키는 squad_owner(검색한 계정은 남김), 그 경기를 가리키던
    ranker_squads 줄. 지운 바이트가 파일에 안 남는 건 open_db 의 secure_delete. 한 트랜잭션."""
    today = today or date.today()
    cutoff = (today - timedelta(days=config.RANK_RAW_KEEP_DAYS)).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if everything:
            stale = [r[0] for r in conn.execute("SELECT match_id FROM ranker_matches")]
        else:
            stale = [r[0] for r in conn.execute("SELECT match_id FROM ranker_matches WHERE fetched_on < ?",
                                                (cutoff,))]
        # 검색한 계정이 나온 경기는 그 계정의 기록이다 — 표시만 지우고 경기는 남긴다
        gone = [m for m in stale if conn.execute(
            "SELECT 1 FROM match_players p JOIN accounts a ON a.ouid = p.ouid WHERE p.match_id = ? LIMIT 1",
            (m,)).fetchone() is None]
        for i in range(0, len(stale), 500):
            chunk = stale[i:i + 500]
            conn.execute(f"DELETE FROM ranker_matches WHERE match_id IN ({','.join('?' * len(chunk))})", chunk)
        owners: set[int] = set()
        for i in range(0, len(gone), 500):
            chunk = gone[i:i + 500]
            q = ",".join("?" * len(chunk))
            mids = [r[0] for r in conn.execute(f"SELECT id FROM squad_match WHERE match_id IN ({q})", chunk)]
            for j in range(0, len(mids), 500):
                mc = mids[j:j + 500]
                mq = ",".join("?" * len(mc))
                owners.update(r[0] for r in conn.execute(
                    f"SELECT owner FROM match_squads WHERE match IN ({mq})", mc))
                conn.execute(f"DELETE FROM match_squads WHERE match IN ({mq})", mc)
            conn.execute(f"DELETE FROM squad_match WHERE match_id IN ({q})", chunk)
            conn.execute(f"DELETE FROM match_players WHERE match_id IN ({q})", chunk)
            conn.execute(f"DELETE FROM matches WHERE match_id IN ({q})", chunk)
            conn.execute(f"DELETE FROM ranker_squads WHERE match_id IN ({q})", chunk)
        if owners:
            ol = list(owners)
            still: set[int] = set()
            for i in range(0, len(ol), 500):
                oc = ol[i:i + 500]
                still.update(r[0] for r in conn.execute(
                    f"SELECT owner FROM match_squads WHERE owner IN ({','.join('?' * len(oc))})", oc))
            drop = [o for o in ol if o not in still]
            for i in range(0, len(drop), 500):
                dc = drop[i:i + 500]
                conn.execute(f"DELETE FROM squad_owner WHERE id IN ({','.join('?' * len(dc))})"
                             " AND ouid NOT IN (SELECT ouid FROM accounts)", dc)
        traits = 0
        if everything:
            conn.execute("DELETE FROM ranker_squads")  # 하루 계수(api_budget)는 남긴다 — 지우고 다시 켜도 상한은 그대로
            traits = conn.execute("DELETE FROM trait_squads").rowcount   # 포지션 특성(32단계 D1·D2)도 같은 길
        else:
            conn.execute("DELETE FROM ranker_squads WHERE fetched_at < ?", (cutoff,))
            for src, top in SOURCE_TOP.items():
                conn.execute("DELETE FROM ranker_squads WHERE source = ? AND (rank IS NULL OR rank > ?)",
                             (src, top))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    if gone or traits:
        _checkpoint_quiet(conn)
    if cache_dir is not None:
        for mid in gone:
            safe = "".join(c for c in mid if c.isalnum())
            try:
                (cache_dir / f"{safe}.json").unlink(missing_ok=True)
            except OSError:
                pass
    return len(gone)


def load_card_prices(conn: sqlite3.Connection, spids) -> dict[tuple[int, int], tuple[int, str]]:
    """(카드, 강화) → (시세, 읽은 날)."""
    out = {}
    for spid in set(spids):
        for r in conn.execute("SELECT grade, price, fetched_on FROM card_prices WHERE spid = ?", (spid,)):
            out[(spid, r[0])] = (r[1], r[2])
    return out


# ── 랭커 기록 캐시(13단계) ─────────────────────────────────────────────────
def load_ranker_stats(conn: sqlite3.Connection, pairs, matchtype: int,
                      day: str) -> dict[tuple[int, int], dict | None]:
    """그날 받아 둔 쌍만 — (spid, po) → 응답 한 줄, 넥슨에 데이터가 없던 쌍은 None. 없는 키 = 아직 안 물음."""
    out: dict[tuple[int, int], dict | None] = {}
    for spid, po in set(pairs):
        r = conn.execute("SELECT payload FROM ranker_stats WHERE spid = ? AND po = ? AND matchtype = ?"
                         " AND fetched_on = ?", (spid, po, matchtype, day)).fetchone()
        if r is None:
            continue
        try:
            out[(spid, po)] = json.loads(r[0]) if r[0] is not None else None
        except ValueError:
            continue  # 깨진 줄은 안 물은 것으로 — 다시 받는다
    return out


def save_ranker_stats(conn: sqlite3.Connection, asked, rows: list[dict], matchtype: int, day: str) -> None:
    """물은 쌍 전부를 한 트랜잭션으로 — 응답에 없는 쌍은 payload NULL(그날 다시 안 묻는다)."""
    got: dict[tuple[int, int], dict] = {}
    for row in rows:
        spid = row.get("spid", row.get("spId"))
        po = row.get("spPosition")
        if isinstance(spid, int) and isinstance(po, int):
            got[(spid, po)] = row
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO ranker_stats (spid, po, matchtype, fetched_on, payload) VALUES (?, ?, ?, ?, ?)",
            [(s, p, matchtype, day, json.dumps(got[(s, p)], ensure_ascii=False) if (s, p) in got else None)
             for s, p in set(asked) | set(got)])


# ── 구단주 분포 v2(49단계) ───────────────────────────────────────────────────

OWNER_METRICS = ("finish", "goals_per_on_target", "tackle_rate", "long_through_rate", "possession", "shots")
OWNER_RESULTS = ("done", "thin", "dropped", "aborted", "off")


def owner_round_running(conn: sqlite3.Connection) -> dict | None:
    """끝나지 않은 바퀴(이어 받을 수 있다) — 없으면 None."""
    # v2 를 같이 읽는다 — 빠지면 재시작 뒤 이어 받는 구단주에 재료가 빠져 한 바퀴에 섞인다(3회차 V3)
    r = conn.execute("SELECT round_id, seed, started_at, salt, req_count, snap_id, snap_taken, v2 FROM owner_dist_state"
                     " WHERE result IS NULL ORDER BY round_id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


def owner_round_last_end(conn: sqlite3.Connection, results=None) -> dict | None:
    """가장 최근에 끝난 바퀴 (round_id, ended_at, result, v2) — results 로 결과를 좁힐 수 있다."""
    q = "SELECT round_id, ended_at, result, v2 FROM owner_dist_state WHERE result IS NOT NULL"
    args: tuple = ()
    if results:
        q += f" AND result IN ({','.join('?' * len(results))})"
        args = tuple(results)
    r = conn.execute(q + " ORDER BY round_id DESC LIMIT 1", args).fetchone()
    return dict(r) if r else None


def owner_round_start(conn: sqlite3.Connection, seed: int, started_at: str, salt: str,
                      snap_id: int | None = None, snap_taken: str | None = None, v2: bool = False) -> int:
    with conn:
        cur = conn.execute("INSERT INTO owner_dist_state (seed, started_at, salt, snap_id, snap_taken, v2) VALUES (?, ?, ?, ?, ?, ?)",
                           (seed, started_at, salt, snap_id, snap_taken, 1 if v2 else None))
    return cur.lastrowid


def owner_round_add_req(conn: sqlite3.Connection, round_id: int, n: int) -> None:
    if n:
        with conn:
            conn.execute("UPDATE owner_dist_state SET req_count = req_count + ? WHERE round_id = ?", (n, round_id))


def owner_done_hashes(conn: sqlite3.Connection, round_id: int) -> set[str]:
    return {r[0] for r in conn.execute("SELECT h FROM owner_dist_done WHERE round_id = ?", (round_id,))}


OWNER_ROW_COLS = ("stratum", "n_games", "last_match") + OWNER_METRICS + ("pos_json",)
_OWNER_INSERT = (f"INSERT INTO owner_dist (round_id, {', '.join(OWNER_ROW_COLS)})"
                 f" VALUES (?, {', '.join('?' * len(OWNER_ROW_COLS))})")


def _day_only(last_match):
    """마지막 경기는 날짜만 남긴다(50단계 V1) — 시각까지 두면 rank.db 원본과 맞대 줄 ↔ 사람을 좁히는 재료가 된다."""
    return last_match[:10] if isinstance(last_match, str) else last_match


def owner_dist_add(conn: sqlite3.Connection, round_id: int, h: str, row: dict) -> None:
    """구단주 한 명이 끝났다 — 요약 줄과 이어 받기 표시를 한 트랜잭션으로. row: stratum · n_games · last_match · OWNER_METRICS
    · pos_json(v2 바퀴의 C4 재료 JSON 글자 — 없으면 NULL).
    last_match 는 넣을 때부터 날짜만 — done 판정(run_round)과 읽기(build_dist)가 같은 저장값을 본다(4회차 W1)."""
    with conn:
        conn.execute(_OWNER_INSERT, (round_id, *[_day_only(row.get(c)) if c == "last_match" else row.get(c)
                                                 for c in OWNER_ROW_COLS]))
        conn.execute("INSERT OR IGNORE INTO owner_dist_done (round_id, h) VALUES (?, ?)", (round_id, h))


def owner_dist_rows(conn: sqlite3.Connection, round_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        f"SELECT {', '.join(OWNER_ROW_COLS)} FROM owner_dist WHERE round_id = ?", (round_id,))]


def owner_dist_mix(conn: sqlite3.Connection, round_id: int) -> None:
    """done 바퀴의 줄을 무작위 순서로 다시 넣고(새 id) last_match 를 날짜로 자른 뒤 mixed=1 — **부르는 쪽의 트랜잭션 안에서**.
    id 가 받은 순서 그대로면, 시드(바퀴 시작 날짜)로 표본 명단을 다시 만들 수 있는 rank.db 원본 14일 동안 줄 ↔ 사람이
    맞대진다(50단계 V1 — 49 에 있던 위험). 순서는 SystemRandom — 시드로 다시 만들 수 없게. 값은 그대로라 분포가 안 바뀐다."""
    rows = [tuple(r) for r in conn.execute(
        f"SELECT {', '.join(OWNER_ROW_COLS)} FROM owner_dist WHERE round_id = ?", (round_id,))]
    random.SystemRandom().shuffle(rows)
    at = OWNER_ROW_COLS.index("last_match")
    conn.execute("DELETE FROM owner_dist WHERE round_id = ?", (round_id,))
    conn.executemany(_OWNER_INSERT, [(round_id, *r[:at], _day_only(r[at]), *r[at + 1:]) for r in rows])
    conn.execute("UPDATE owner_dist_state SET mixed = 1 WHERE round_id = ?", (round_id,))


def owner_dist_mix_pending(conn: sqlite3.Connection) -> int:
    """옛 버전(2.10.1)이 끝낸 done 바퀴 중 아직 안 섞은 것(줄이 남은 것만)을 섞는다 — 자기 트랜잭션. → 섞은 바퀴 수.
    부르는 자리는 구단주 분포 예약(로더가 안 돌 때 · 토글·전제 분기 **앞** — 6회차 Y2). 섞을 것이 없으면 쓰지 않는다."""
    q = ("SELECT round_id FROM owner_dist_state s WHERE result = 'done' AND mixed IS NULL"
         " AND EXISTS (SELECT 1 FROM owner_dist d WHERE d.round_id = s.round_id)")
    if conn.execute(q).fetchone() is None:
        return 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        ids = [r[0] for r in conn.execute(q)]
        for rid in ids:
            owner_dist_mix(conn, rid)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    _checkpoint_quiet(conn)
    return len(ids)


def owner_round_end(conn: sqlite3.Connection, round_id: int, result: str, ended_at: str) -> None:
    """바퀴를 끝낸다 — 어떤 결과든 해시·소금을 지운다. done 이면 이전 바퀴 줄을 지우고(분포는 최신 done 하나),
    그 밖(thin·dropped·aborted·off)은 이 바퀴 줄을 지운다(이미 있는 done 분포는 그대로)."""
    if result not in OWNER_RESULTS:
        raise ValueError(f"바퀴 결과 {result!r}")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if result == "done":
            conn.execute("DELETE FROM owner_dist WHERE round_id <> ?", (round_id,))
            owner_dist_mix(conn, round_id)
        else:
            conn.execute("DELETE FROM owner_dist WHERE round_id = ?", (round_id,))
        conn.execute("DELETE FROM owner_dist_done WHERE round_id = ?", (round_id,))
        conn.execute("UPDATE owner_dist_state SET result = ?, ended_at = ?, salt = NULL WHERE round_id = ?",
                     (result, ended_at, round_id))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    _checkpoint_quiet(conn)


def purge_owner_dist(conn: sqlite3.Connection, *, everything: bool, now: str) -> None:
    """돌던 바퀴를 off 로 끝내고(진행 줄·해시·소금 삭제), everything 이면 완료된 분포까지 지운다.
    바퀴 기록(state)은 남긴다 — 하루 계수(api_budget)와 같이 "직전 종료" 기준점이다."""
    run = owner_round_running(conn)
    if run:
        owner_round_end(conn, run["round_id"], "off", now)
    if everything:
        with conn:
            conn.execute("DELETE FROM owner_dist")
            conn.execute("DELETE FROM owner_dist_done")
            conn.execute("UPDATE owner_dist_state SET salt = NULL")
        _checkpoint_quiet(conn)


def owner_done_add(conn: sqlite3.Connection, round_id: int, h: str) -> None:
    """요약 줄 없이 이어 받기 표시만 — 닉네임이 바뀌었거나 경기를 못 받은 구단주를 이어 받을 때 다시 안 묻게."""
    with conn:
        conn.execute("INSERT OR IGNORE INTO owner_dist_done (round_id, h) VALUES (?, ?)", (round_id, h))


def owner_req_since(conn: sqlite3.Connection, since: str) -> int:
    """since(토글을 켠 시각) 이후 시작한 바퀴들이 보낸 요청 합 — 개발 키 오신고 판정 재료.
    하루 계수(api_budget)는 날짜 단위라 키를 바꿔 같은 날 다시 켜면 옛 키의 요청이 섞인다 — 바퀴 계수로 센다."""
    r = conn.execute("SELECT COALESCE(SUM(req_count), 0) FROM owner_dist_state WHERE started_at >= ?",
                     (since,)).fetchone()
    return int(r[0])


def owner_round_results(conn: sqlite3.Connection, since: str = "") -> list[str]:
    """since(토글을 켠 시각) 이후 시작해 끝난 바퀴의 결과 — 오래된 것부터. 연속 실패 판정 재료."""
    return [r[0] for r in conn.execute(
        "SELECT result FROM owner_dist_state WHERE result IS NOT NULL AND started_at >= ? ORDER BY round_id", (since,))]


def owner_dist_has_data(conn: sqlite3.Connection) -> bool:
    """지울 것이 있나(진행 바퀴 · 분포 줄 · 이어 받기 표시) — 꺼진 동안 틱마다 빈 지우기(쓰기·체크포인트)를 하지 않게."""
    return conn.execute("SELECT EXISTS(SELECT 1 FROM owner_dist_state WHERE result IS NULL)"
                        " OR EXISTS(SELECT 1 FROM owner_dist) OR EXISTS(SELECT 1 FROM owner_dist_done)").fetchone()[0] == 1


# ── 내 계정 특성(57 K12) ──────────────────────────────────────────────

def my_traits(conn: sqlite3.Connection, ouid: str) -> dict | None:
    """그 계정의 내 특성 줄 — body 는 풀어서. 없으면 None."""
    r = conn.execute("SELECT * FROM my_traits WHERE ouid = ?", (ouid,)).fetchone()
    if r is None:
        return None
    d = dict(r)
    try:
        d["body"] = json.loads(d["body"]) if d.get("body") else None
    except ValueError:
        d["body"] = None
    return d


def save_my_traits(conn: sqlite3.Connection, ouid: str, *, sn: int | None, match_id: str | None, team: str | None,
                   state: str, body: list | None, fetched_at: str) -> None:
    """하루 한 번 덮어쓴다 — 다른 계정 줄은 지운다(내 계정은 하나 · 키를 바꾸면 남의 줄이 남지 않게)."""
    with conn:
        conn.execute("DELETE FROM my_traits WHERE ouid != ?", (ouid,))
        conn.execute("INSERT OR REPLACE INTO my_traits (ouid, sn, match_id, team, state, body, fetched_at)"
                     " VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (ouid, sn, match_id, team, state, json.dumps(body) if body is not None else None, fetched_at))


def prune_my_traits(conn: sqlite3.Connection, keep_ouid: str | None) -> int:
    """keep_ouid 밖 줄을 지운다(None = 전부) — 관문이 꺼졌거나 내 계정·키가 바뀌었을 때. → 지운 줄 수."""
    if keep_ouid is None:
        if conn.execute("SELECT 1 FROM my_traits LIMIT 1").fetchone() is None:
            return 0   # 꺼진 동안 켤 때마다 빈 쓰기를 하지 않게
        with conn:
            return conn.execute("DELETE FROM my_traits").rowcount
    if conn.execute("SELECT 1 FROM my_traits WHERE ouid != ? LIMIT 1", (keep_ouid,)).fetchone() is None:
        return 0
    with conn:
        return conn.execute("DELETE FROM my_traits WHERE ouid != ?", (keep_ouid,)).rowcount


# ── 내 메모(109 U2·L2·F1) ────────────────────────────────────────────

NOTE_MATCH, NOTE_OPP = "match", "opp"


class Notes(NamedTuple):
    """notes 표를 화면이 쥐는 꼴 — 값 객체(바꾸지 않는다 · 새로 만들어 갈아 끼운다). 로더가 읽어 Signal(object) 로 넘긴다(M1)."""
    marks: dict      # match_id → 표시 코드(config.MATCH_MARKS)
    memos: dict      # match_id → 한 줄 메모
    opp: dict        # 상대 ouid → (메모, 태그 튜플)

    @property
    def shown(self) -> frozenset:
        """표시한 경기 번호 — 스위치가 켜져 있으면 core_api.set_excluded 로 넘어가는 묶음."""
        return frozenset(self.marks)


EMPTY_NOTES = Notes({}, {}, {})


def clean_memo(text) -> str:
    """한 줄 메모 — 줄바꿈·탭은 공백으로, 앞뒤 공백을 떼고 상한(config.NOTE_MEMO_MAX)에서 자른다."""
    s = " ".join(str(text or "").split())
    return s[:config.NOTE_MEMO_MAX]


def clean_tags(tags) -> tuple[str, ...]:
    """태그 — 하나씩 정리해 빈 것·겹친 것을 빼고 개수·길이 상한(config.NOTE_TAGS_MAX · NOTE_TAG_MAX)을 지킨다."""
    out: list[str] = []
    for t in tags or ():
        t = " ".join(str(t or "").split())[:config.NOTE_TAG_MAX]
        if t and t not in out:
            out.append(t)
    return tuple(out[:config.NOTE_TAGS_MAX])


def load_notes(conn: sqlite3.Connection) -> Notes:
    """표 전부(작다 · 읽을 때 정렬 없음). 읽지 못할 줄(깨진 JSON·모르는 표시 코드)은 그 줄만 건너뛴다."""
    marks, memos, opp = {}, {}, {}
    ok_marks = {code for code, _t in config.MATCH_MARKS}
    for r in conn.execute("SELECT kind, key, mark, memo, tags FROM notes"):
        if r["kind"] == NOTE_MATCH:
            if r["mark"] in ok_marks:
                marks[r["key"]] = r["mark"]
            if r["memo"]:
                memos[r["key"]] = r["memo"]
        elif r["kind"] == NOTE_OPP:
            try:
                tags = tuple(json.loads(r["tags"])) if r["tags"] else ()
            except (ValueError, TypeError):
                tags = ()
            if r["memo"] or tags:
                opp[r["key"]] = (r["memo"] or "", tags)
    return Notes(marks, memos, opp)


def save_note(conn: sqlite3.Connection, kind: str, key: str, *, mark: str | None = None, memo: str = "",
              tags=()) -> None:
    """줄 하나를 통째로 바꾼다(부분 갱신 없음 — 화면이 지금 값을 쥐고 있다). 표시·메모·태그가 다 비면 줄을 지운다."""
    if kind not in (NOTE_MATCH, NOTE_OPP):
        raise ValueError(f"notes 종류가 아닙니다: {kind!r}")
    mark = mark if kind == NOTE_MATCH and mark in {c for c, _t in config.MATCH_MARKS} else None
    memo = clean_memo(memo)
    tags = clean_tags(tags) if kind == NOTE_OPP else ()
    with conn:
        if not (mark or memo or tags):
            conn.execute("DELETE FROM notes WHERE kind = ? AND key = ?", (kind, key))
            return
        conn.execute("INSERT OR REPLACE INTO notes (kind, key, mark, memo, tags, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (kind, key, mark, memo or None, json.dumps(list(tags), ensure_ascii=False) if tags else None,
                      datetime.now().isoformat(timespec="seconds")))


def notes_with(notes: Notes, kind: str, key: str, *, mark: str | None = None, memo: str = "", tags=()) -> Notes:
    """save_note 와 같은 규칙으로 값 객체에서 줄 하나를 바꾼 새 Notes — 쓰기가 끝난 뒤 화면이 쥔 값을 맞춘다."""
    marks, memos, opp = dict(notes.marks), dict(notes.memos), dict(notes.opp)
    memo, tags = clean_memo(memo), clean_tags(tags)
    if kind == NOTE_MATCH:
        marks.pop(key, None)
        memos.pop(key, None)
        if mark in {c for c, _t in config.MATCH_MARKS}:
            marks[key] = mark
        if memo:
            memos[key] = memo
    elif kind == NOTE_OPP:
        opp.pop(key, None)
        if memo or tags:
            opp[key] = (memo, tags)
    return Notes(marks, memos, opp)


# ── 저장 공간(57 K9) ─────────────────────────────────────────────────

def table_bytes(conn: sqlite3.Connection, tables) -> int:
    """표들의 값 바이트 합(근사 — 숫자는 자릿수로 센다). 이 PC 의 SQLite 에 dbstat 이 없어(57 P7) 파일 안 크기를 직접 못 잰다.
    큰 본문 표(matches)에는 쓰지 않는다 — 600MB 를 다 읽는다."""
    total = 0
    for t in tables:
        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({t})")]
        if not cols:
            continue
        expr = " + ".join(f"COALESCE(LENGTH({c}), 0)" for c in cols)
        total += int(conn.execute(f"SELECT COALESCE(SUM({expr}), 0) FROM {t}").fetchone()[0])
    return total


def clear_tables(conn: sqlite3.Connection, tables) -> int:
    """표들을 비운다(한 트랜잭션 · secure_delete) → 지운 줄 수."""
    n = 0
    with conn:
        for t in tables:
            n += conn.execute(f"DELETE FROM {t}").rowcount
    _checkpoint_quiet(conn)
    return n


def copy_kept(src_path: Path | str, dst_path: Path | str) -> int:
    """내 기록 전부 지우기(K9 ⑤)의 새 파일 — dst 에 스키마를 만들고 src 에서 RESET_KEEP 만 옮긴다 → 옮긴 줄 수.
    열은 이름으로 맞춘다(옛 DB 는 ALTER 로 늘린 열 순서가 다를 수 있다). 다 옮기면 dst 를 한 파일(-wal 없음)로 닫는다."""
    dst = open_db(dst_path)
    try:
        dst.execute("ATTACH DATABASE ? AS old", (str(src_path),))
        n = 0
        with dst:
            for t, where in RESET_KEEP.items():
                have = {r["name"] for r in dst.execute(f"PRAGMA old.table_info({t})")}
                cols = [r["name"] for r in dst.execute(f"PRAGMA main.table_info({t})") if r["name"] in have]
                if not cols:
                    continue   # 옛 파일에 없는 표
                col = ", ".join(cols)
                n += dst.execute(f"INSERT INTO main.{t} ({col}) SELECT {col} FROM old.{t} {where}").rowcount
            # 1시간 기록을 지운 시각 — 노트북 기록을 가져올 때 이 앞 줄이 되살아나지 않게(138 조각 ② 2판 [상]2)
            trackshare.mark_cleared(dst, datetime.now())
        dst.execute("DETACH DATABASE old")
        dst.execute("PRAGMA journal_mode=DELETE")   # WAL 을 본 파일에 합치고 -wal 을 없앤다 — 바꿔 끼울 파일은 하나여야
        return n
    finally:
        dst.close()
