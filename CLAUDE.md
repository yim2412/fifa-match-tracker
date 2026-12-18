# 피파 전적관리 — 프로젝트 규칙

> **공통 규칙(보고·작업 방식·검증·Git·문서·상수 위치·외부 API·Windows/Qt 앱·YAGNI)은
> 전역 `~/.claude/CLAUDE.md` 에 있다.** 여기에는 **이 앱에서 실제로 당한 것**만 적는다.

## 프로젝트 개요

넥슨 오픈API로 EA SPORTS FC 온라인 전적을 조회·집계하는 PySide6 데스크톱 앱(3.2.1 부터 — 그 전엔 PyQt6 · 73단계).

| 파일 | 역할 |
|------|------|
| `app_main.py` | PySide6 UI — 왼쪽 메뉴(`NAV` 표)·페이지·작업 스레드 로더들. 메뉴를 늘리려면 `NAV` 에 한 줄(그리기 표는 PyQt 7) · 세부는 머리말 |
| `theme.py` | 테마 — 어두운·밝은 팔레트(`MODE` 로 선택)·QSS·`apply()`(Fusion + 팔레트 + 기본 글꼴). **색은 여기서만 · 글씨 크기도 여기서만**(78 ② 단계 상수 `PX_*`/`PT_*`/`TABLE_*_PX` · 줄임 하한 `*_FLOOR` 은 안 키운다 — 밖에서 숫자로 박으면 `test_rules`) · 모서리는 `RADIUS_CARD`(카드)·`RADIUS_CTRL`(부품 · 카드 안 작은 카드) · 칩은 `widgets.pill_radius` · 카드 테두리 `CARD_BORDER`(86) · **레이아웃 여백 숫자는 4px 단위**(`test_spacing_on_4px_grid_86`) |
| `nexon_api.py` | 넥슨 오픈API 클라이언트(`FCOnlineAPI`). **엔드포인트 경로·에러코드 상수가 전부 여기 상단에** |
| `models.py` | 매치 상세 JSON → `MatchSummary` 파싱, `Stats`·상대 전적·승률 추이 집계 · **내 경기 승률은 전부 `win_pct`(2026-10-19 사용자: 무승부 포함 승÷전체 — `config.WIN_RATE_DRAWS_IN` 이 `is_mixed` 를 늘 거짓으로 · 끄면 A6 섞임 규칙 · 묶음마다 `mixed` 한 번 · 표본은 `is_weak(rated, …)` · 화면 글자는 `widgets.win_rate_text`)** · **승·무·패를 세는 자리는 `result_of`(108 A — 내 쪽이 "오류"로 남은 몰수패 `forfeit_loss` 도 패) · 경기당 평균은 빈 판(`MatchSummary.blank` = `is_blank` — 한쪽이라도 선수 0명 · 3.16.6 부터 몰수·오류로 끝난 판도)을 뺀다 · 승무패 수·득실 합계는 센다** · 새 승률 집계 클래스는 `RATE_CLASSES` 에(`test_rules` 가 대조) · 세부는 머리말 |
| `matchtime.py` | **넥슨 오픈API 시각(matchDate·achievementDate·tradeDate·createDate)은 UTC** — 읽기는 여기서만(`parse` KST naive · `day` · `label` · SQL 경계 `raw_bound` · `epoch`) · 오프셋 `config.MATCH_DATE_OFFSET_H` · 저장 원문은 안 바꾼다 · 밖에서 직접 파싱하면 `test_rules`(함수 단위 + 도우미 한 단계 · 예외 표 `RAW_TIME_ALLOW`) · 63단계 |
| `habits.py` | 내 경기 습관·기준선(2.6.1) — 계산만(화면은 `core_api`) · N2 등급 체류 `division_stays` · 기준선 `side_totals`·`paired_diff`(나 − 같은 경기 상대, 경기 단위 짝 구간) · N19 칩 `strength_chips`·전반 비중 `half_share_diff` · N17 골 흐름 `goal_flow` · N16 운 범위 `daily_luck` · A3 연승·연패 기준 `streak_baseline`(느려서 `app_main.HabitsWorker`) · 55 머리 줄·점수 리포트 `club_day`·`first_reach`·`score_report` · 55 달력 `calendar_days`(띠는 N16 과 같은 `luck_band`)(남들 값은 `rankmeta.club_head` — `EloLoader` 가 읽어 `EloSeries.club` · 글은 `app_main.club_cells`) · N20 경기 습관 `habit_tables`(카이제곱 `chi2_sf` 직접 구현 — scipy 없음) · N18 공격 루트 `classify_route`·`attack_routes`(상대 슛에도 같은 분류기 · 문턱 `config.N18_*` 에 실측 근거) · C4 자리별 수준 `pos_level`(분포는 `ownerdist.load_pos_dist` — v2 바퀴 · 칸마다 층 하한 · 상수 `config.C4_*` 는 측정 C 판정기와 같은 값) · 57 K4 이력 `history_runs`(깜빡임 `config.K4_MIN_RUN` · 빈 선발은 뺀다) · 97 X3 분포 대비 `dist_table`(여섯 지표 전부 한 표 — 칩과 같은 `dist_side`·`OwnerDist.pct` · 층 평균은 `ownerdist.StrataDist.mean` · 층을 모르면 층 열 없이 전체 백분위만) · 세부는 머리말 |
| `sessions.py` | 세션 · 경기를 돌린 시간 · 연패 끊는 패턴(97 조각 1) — 계산만(화면은 `core_api` · [흐름 › 플레이 기록] 탭 [세션]·[경기 시간]·[연패]) · 세션 = `SESSION_GAP_MIN` 넘게 쉬거나 **KST 0시를 넘으면 끊는다**(감독모드는 켜 두면 126시간 세션이 나온다) · 마지막 세션 `ongoing`(`split_sessions(now=)` — 판 수 구간·운 범위 세기에서 뺀다) · Y2 "경기를 돌린 시간(추정)" = 세션 안 간격 중앙값을 한 판 길이로(`Y2_*`) · N1 연패 뒤 다음 판은 조건 셋 고정·문턱 `N20_ALPHA / N1_TESTS`(`habits._chi_table(alpha=)` 재사용) · 승률 클래스를 안 만든다(`rate` 는 `win_pct` 한 번 낸 값 — RATE_CLASSES 밖) · N3 은 `habits.habit_tables` 의 요일 표(요일×시간대 지도는 [승부처 분석] 에 이미 있어 안 만든다) · **조각 2: X1·F5 [흐름 › 시즌 돌아보기](`season_spans`·`stored_spans`·`season_pace`·`season_review` — 시즌 시작부터 경과 일수로 지난 시즌과 견준다 · 늘 저장 전체에서 그때그때 계산 · 새 표 없음 · 시즌 경계는 `Season.start_at`/`end_at` 8시 · 지난 시즌은 저장이 시작+`N12_START_DAYS` 안부터일 때만 · 무효화는 시즌표·ELO 도착·`RANK_VIEW_KEYS`) · Y1 대시보드 머리 연패 한 줄(`streak_note` — `Y1_MIN_LOSS`·`Y1_RECENT_H` · 저장 전체 · 색은 [연패] 표가 유의하고 표본이 모자라지 않을 때만 · 경고색 없음 · `ctx` 는 함수로 넘겨 조건을 통과한 뒤에만 짓는다)** · **조각 3: 둘러보기 자료(`demodata._session_stamps`)가 하루 몇 번 몰아서 한 꼴이라 데모에서도 세션이 선다(결과·점수는 그대로 — 옛 균등 추첨의 난수를 건너뛴다) · 용어 말풍선은 `glossary`(`session`·`play_time`·`elapsed_days`·`after_losses`)** · 세부는 머리말 |
| `stats.py` | 여러 경기 집계 — 선수 지표·전술·경기 결과·랭커 비교·축구장 배치. 역산 상수가 여기 · 세부는 머리말 |
| `xgmodel.py` · `xg_grid.py` | xG 격자(2.9.1 · 43 A5) — `xgmodel.predict(표, x, y, 종류 코드)` 읽기만(numpy 없음) · `xg_grid.py` 는 **생성물**(`python tools/fit_xg.py --write` — 판정 코드와 안에서 대조, 어긋나면 안 씀 · 손으로 안 고친다). `stats.shot_xg` 는 종류 **코드**를 받는다(이름이면 `TypeError` · payload 값은 `shot_type_code` 로 거른다) · 다시 생성하면 `test_parsing.XG_GOLDEN` 을 새로 옮긴다 |
| `analysis.py` | 집계 → 문장(`narrate`). **임계값·최소 표본 상수가 전부 여기 상단에.** 표본 미달이면 침묵. 조건부 승률 문장은 `Insight.basis`(`Basis` — 화면의 근거 막대)를 싣는다 — **새 규칙 함수는 `BASIS_RULES`/`NO_BASIS_RULES` 둘 중 하나에** 넣는다(test_analysis 가 모듈의 규칙 함수와 대조) · **그리고 `config.K6_ORDER` 에도**(57 K6 한 줄 총평 `headline` 이 `Insight.rule` 로 고른다 — 빠지면 테스트가 FAIL) |
| `predict.py` | 시즌 말 순위 예측 — 상수는 `config.PREDICT_*` · **골든(`test_predict.GOLDEN_VALUE`)이 바뀌면 의도인지 먼저** · 세부는 머리말 |
| `predict_check.py` | 예측 되짚기(50단계 B8) — 끝난 시즌의 **내 계정 하나** 최종 순위를 넥슨 홈페이지에서 한 번 확인(`run` — `rankcollect.process_meta` 끝에서 매 회차 판정) · 정본은 `trade_state` 의 `predict_final:<ouid>:<시즌 시작>` JSON, `predictions.final_*` 는 화면용 사본 · 관문 `config.predict_check_allowed()`(디스크 `.env` — 값 `PREDICT_CHECK_NOTICE_VERSION` = 안내 11(확정 — `COLLECT_ONLY_FROM` 8 은 그대로)) · 요청은 `ranker.fetch_manager_rank` 하나 · 세부는 머리말 |
| `core_api.py` | **화면 ↔ 분석 경계** — 화면 쪽은 analysis·stats·models 를 여기서만. 새 함수는 import 와 `__all__` 에 한 줄, **그리고 `FILTER_PLAN`(표시한 판 거르기 갈래 F·S·MIX·PASS, 109단계. 안 적으면 `test_rules` 가 FAIL)에도** · 화면이 `.result` 로 승·무·패를 직접 세지 않는다(`core.wdl` 등 F 함수로) · **표시한 판 거르기(109)는 `app_main._refilter()` 한 길로: `set_excluded` → `bump_filter_version` → 화면 키 전부 `_invalidate`. 화면 캐시 키를 새로 만들면 `core.filter_version()` 을 더한다(`_details_key` 가 이미 품는다) · 작업 스레드는 시작 때 판본을 들고 가고 끝날 때 다르면 버린다(`HabitsWorker._fv`)** · 테스트에서 바꿔 끼울 땐 `core_api` 쪽을 |
| `dashboard.py` | 대시보드 — 카드 배치·채우기. **카드마다 눌러서 가는 상세 페이지와 같은 범위**를 센다(파일 머리말 표) · 머리 칸은 `club_cells` 의 **제목**으로 찾는다(순서 아님) · 나와 상대는 `stats.versus_profile`(레이더 `team_profile` 은 구단주 비교가 축 이름으로 읽어 따로 둔다) |
| `charts.py` | 그래프(QPainter) — 색은 `theme.CHART_*` · 추이는 `AreaTrendChart` 하나, **기본값 그림은 얼린 사본과 픽셀까지 같아야**(`test_area_chart_defaults_unchanged`) · 세부는 머리말 |
| `widgets.py` | 화면 부품 — 표(`FitTableWidget`)·축구장(`PitchWidget`)·`PageTabs`·`WrapBar`·`VScrollArea`·`FitLabel` · 그래프 확대 막대 `ZoomBar`(그래프는 안 건드리고 쓰는 쪽이 잘라 다시 그린다)·달력 `CalendarGrid` · 승무패 막대 `WdlBar`·평균 대비 `delta_text`·태그 `Tag`(3.1.1) · **승률을 막대로 그리는 곳은 `wdl_rate_bar`**(승·무·패 막대 + 옆 글 · 표본 흐림 — 옛 `win_rate_bar` 는 67 에 지웠고 다시 쓰면 `test_rules.GONE_NAMES` 가 FAIL) · 결론 줄 숫자 색 `key_number_html` · 줄 카드 목록 `CardListView`(65 — 위젯이 아니라 대리자 그림 · 거르기는 모델 안 · 그림은 (종류, 키) 표 — 경기 목록 `MatchCardList` · 승률 줄 `RateRowList`(`RateRow` · 정렬 `sort_rate_rows` · 스크롤 페이지 안은 `fixed=True`) · 지표 줄 `MetricRowList`(67 — 칸 폭은 목록 전체에서 · 바탕 채움 `T.ROW_FILL`) · 평균 막대 `AvgBarList`(`higher_better`)) · **강화 배지는 어디서나 `paint_grade_badge` 하나**(넥슨 공지 꼴 · 색 `theme.GRADE_ICONS` · 11~13강 바탕은 넥슨 그림 `set_grade_holo` — 켤 때 `start_grade_holo` 가 한 번 받는다) · 143 그림: 주별 카드 `WeekStrip` · 전후 카드 `BeforeAfterCard`(정렬하는 표에서 줄은 화면 번호가 아니라 첫 칸 `ROW_KEY_ROLE` 로 찾는다) · 상위 3명 `TopPlayersCard` · 백분위 칸 막대 `PipDelegate` · 표 칸 평점 꺾은선 `SparkDelegate`(88 Q1 — 그림 자리를 빌려 비우고 그 열 폭은 `extra_width` 로 Qt 에 묻는다 · 값은 칸의 `SPARK_ROLE`) · 칩 고르기 `ChoiceChips`(콤보 꼴 — `_tc_filters` 가 콤보와 같이 쓴다) · 팀컬러 고르기 `GridPickCombo`(콤보 그대로 · 펼침만 창 안 격자) · 그림 콤보 `IconCombo` · 슛 타입 분포 `ShotTypeRows` 등 · **기준 시각은 `basis_text(출처, 시각)`·`stamp(시각)` 로만**(96 W1 — 출처 `BASIS_NEXON`/`BASIS_FETCHED` · 앱 쪽에서 `[5:16]`·`_at(` 을 쓰면 `test_rules`) · 글 안 찾기 `FindBar`(96 T1) · **키보드 도우미 `KeyboardAid`(96 K3 — 앱 전체 거르개 하나: Tab 포커스 테두리 `FocusRing` · 목록 지금 줄 · 기본 단추를 정하지 않은 창의 Enter 막기) — 새 대화상자에 주 동작이 있으면 그 단추에 `setDefault(True)` · 글 칸 `returnPressed` 를 같은 동작에 또 잇지 않는다(Enter 한 번에 두 번) · 목록·표를 여는 연결은 `activated`/`itemActivated`(`test_rules`)** · 세부는 머리말 |
| `images.py` | 선수 얼굴·등급 배지·시즌 아이콘 — 넥슨 CDN/메타 기반, 디스크 캐시 · **표 칸 그림(40단계)은 주소 `icon_url(kind, key)` 한 곳 + 받기 `fetch_icon`(Referer · 403·404 부정 캐시 · 임시 파일 뒤 `os.replace`) 한 곳** — 표는 `widgets.FitTableWidget.set_icon_columns`·`app_main.IconLoader` 로 붙인다(세부는 ROADMAP "화면 그림") |
| `ranker.py` | 넥슨 데이터센터 HTML 스크래핑(감독모드 순위·구단가치 — 오픈API엔 없음). 팀컬러 조회는 상대가 적으면 상대마다 검색(`fetch_manager_rank`), 500명보다 많으면 1만 위 목록 500쪽(`fetch_rank_page`) — 목록은 **행 단위로 잘라 읽는다**(팀컬러 빈 행에서 뒤가 밀린다) |
| `teamcolor.py` | 팀컬러 효과표(목록·단계·적용 선수) — `X-Requested-With` 필요 · 이름 같은 팀컬러는 `config.TEAMCOLOR_DUP_NAMES` · 세부는 머리말 |
| `rankcollect.py` | 랭킹 1만 명 수집 · `rank.db`(fifa.db 와 따로) · 기본 꺼짐. **`snapshot_rows`·`snapshots` 의 열·INSERT 는 옛 버전 때문에 안 건드린다(옆 표만)** · **화면 스레드는 rank.db 에 쓰지 않는다** · 세부는 머리말 |
| `rankmeta.py` | 랭커 메타 ② — rank.db **읽기만**(요청 0 · 쓰기 0). rank.db 가 바뀌는 길은 `app_main.RANK_VIEW_KEYS` 를 무효화 · 55 `club_head`(남들 값만 · 내 줄 뺌 · 늦게 시작한 시즌은 숨김 판정 — FC 는 `collect_state` `fc_started:`) · 57 `top3`(K7) · `reward_board`(K11 — 캐시 안 함 · 숨김은 `fc_started:`·`fcg_started:` 중 늦은 쪽) · B4 구단가치 칸 `value_bins` 경계는 `config.B4_EDGES` 고정(3.16.6 · 134 도 같은 경계) · 비주류 `usage_counts`·`minor_formations`(K8 — 늘 1만 명 전체 기준) · 67 `team_color_board`(R1) · `tc_detail`·`tc_top_owners`(R2 팀컬러 창 — 지난주는 `snap_id` · 사람 줄이라 캐시 안 함 · 열어 둔 창은 `_invalidate_rank_views` 가 다시 읽힌다) · `rank_cut`(R4·R8 20위 컷 — 원본에서 저장 컷과 같은 규칙) · `champ_games`(R5 — `club_head` 와 같은 행 · 캐시 안 함) · 135 `expected_gap`([하루 승률] 기대 대비 열 — 사람별 잔차 `_gap_people` 은 top·how 와 무관하게 한 번만 캐시 · 칸은 앞 점수 `DX_BAND_W` · 기대는 늘 1만 명 전체 · 표준오차는 사람 단위 묶음 · 화면은 그 칸만 흐린다(`_dim_rows(skip=)`)) · 세부는 머리말 |
| `trackseason.py` | 따라가기 1시간 기록(137)의 시즌 가르기 · 정본은 DONE.md "## 3.20.1" 아래 "### 12-02" 절 7판 R17 입니다. 1000위 쪽 신호로 바로 열고(`decide`), 며칠 늦게 오는 시즌표로 소급합니다(`backfill`). 공지된 끝 예정 시각부터는 신호를 기다립니다. 표는 `elo_hourly`·`elo_cut_hourly`(`elo_history` 에 넣지 않습니다 · R3)이고 줄마다 `season_from` 을 답니다. 신호 값은 `trade_state` `track_season_sig` 하나입니다. 잠정 장치는 4~6회차에서 [상] 을 거듭 내서 거뒀으니 다시 넣지 않습니다 |
| `trackhourly.py` | 따라가기 1시간 기록(137 조각 ①)의 받기 — 순수 모듈이고 화면·예약·토글은 조각 ② 입니다. 정본은 DONE.md "## 3.20.1" 아래 "### 12-02" 절(U5·R2·R11·M). `probe`(정각 뒤 `TRACK_PROBE_FROM_MIN` 분부터) · `run`(컷 1쪽의 기준 시각 → 처리한 시각이면 끝, 실패 계정만 한 번 더 → 소급 → 컷 쪽과 신호 쪽 받기 · 쪽 기준 시각이 다르면 버림 → `trackseason.judge` → 컷·사람 기록) · 넥슨 요청 함수는 전부 인자로 받습니다 · 요청은 차례로 `TRACK_REQ_GAP_S` 간격, 보내기 직전에 `store.BUDGET_TRACK` 계수 · 막힘은 `track_hourly_block`(`store.card_block_kinds` 에 있어 다른 웹 길도 같이 쉼) · 이 길 자신은 막힌 시각부터 `TRACK_BLOCK_PAUSE_H` 만 쉽니다(`_resting` · 12-18 · 다른 길의 막힘이면 그날 내내 · 막힘 문구는 `RunResult.detail` 로 노트북 로그까지) · `should_turn_off` 는 판정만(.env 쓰기는 화면 스레드) · 예외는 올리지 않고 `RunResult.state` · 상태 한 줄 재료는 `trade_state` `track_hourly_status` |
| `rankerstats.py` | 랭커 기록 받기 — 하루 캐시(`ranker_stats`)에 없는 쌍만 · 한 요청 상한은 URL 길이 |
| `tradecollect.py` | 거래 기록 받기 — 넥슨 거래 API 는 **ouid 를 무시하고 키 주인 것만** 준다(`trades` 에 ouid 열 없음) · 받는 규칙은 머리말 표를 먼저 |
| `rankerpick.py` | 랭커 픽·추천 — 상위 랭커 마지막 경기를 오픈API 로(하루 계수 `api_budget` · 429 · **화면이 보일 때만**) · 지우기는 `purge_ranker_pick_data` 한 곳 · 세부는 머리말 |
| `ownerdist.py` | 구단주 분포 v2(49단계 조각 ①) — 1~3000위 150명의 최근 1000판을 **사용자 서비스 키로** 받아 이름 없는 요약으로 저장(`run_round`) · **예약(③a)은 `app_main.OwnerDistScheduler`(셸 수명 · 10분 틱 · 랭커 픽·검색 로더와 엮지 않는다 — 양보 없음) · 토글 `config.OWNER_DIST_ON`(켠 시각 — 오신고·연속 실패는 그 뒤 시작한 바퀴만)·`OWNER_DIST_OFF`(사유)는 재할당 전역 · 전제 꺼짐 길은 `sync_ranker_pick_data` 한 줄(분포까지 지움) · 토글 끔·키 바뀜은 진행 바퀴만** · 요청 직전에만 하루 계수·바퀴 상한·`attempts=1`·429 전원 쉼 · 상세는 `get_match_detail_nocache` · 구단주 한 명이 끝날 때만 저장 · 분포 읽기 `load_dist`(최신 done · 45일 낡음 · 층마다 `OWNER_DIST_MIN_PER_STRATUM` · **거르기 기준 시각은 바퀴 `ended_at`**)·`OwnerDist.pct`(층 가중 경험 CDF) · 칩 판정은 `habits.dist_side`·`strength_chips(…, basis)` · 문장은 `analysis._creation_rules(…, basis)`(마무리만) · **화면은 `app_main._dist_basis()` 한 곳**(칩·문장이 같이 · 분포는 매번 fifa.db 에서 · 내 1000판만 캐시 · 바뀌는 길은 `refresh_owner_dist_views`) · 97 X3 `load_strata`·`StrataDist`(층 번호를 지킨 읽기 — `OwnerDist.values` 는 층을 버린다 · `dist` 는 `load_dist` 와 같은 분포라 백분위가 칩과 같다 · 층 평균은 층 안 단순 평균 · "같은 등급대" 는 등급이 아니라 이 순위 층) · 화면 [성적 진단 › 분포 대비] `app_main._render_distcmp`(키 `distcmp` 는 `OWNER_DIST_VIEW_KEYS` 에) · 규칙 표는 파일 머리말 |
| `squadcmp.py` | 같은 OVR 비교 자료(122 · 3.15.1 · 안내 19 · 절은 DONE.md "## 3.15.1") — 1만 명의 마지막 감독모드 선발을 사용자 서비스 키로 `squads.db`(fifa.db·rank.db 와 따로 · 백업 밖)에 · **계정 번호·닉네임을 저장하지 않는다** · 토글만 꺼도 전부 지운다(구단주 분포와 다르다) · 14일 정리는 설정과 무관(예약 틱) · 관문 `config.read_squad_cmp()` 셋 값(None = 모름 — 받지도 지우지도 않는다) · 예약 `app_main.SquadCmpScheduler`(셸 수명 · 수집 회차가 끝나면 바로) · 전제·토글·키가 바뀌는 길은 `_sync_squad_cmp` · 요청 관문은 `ownerdist._Gate` 를 인자로 넓혀 같이 쓴다 · 실측 `tools/measure_squadcmp.py`(빈 스크래치 폴더만) · 조각 ③ 대조 준비 `tools/squadcmp_check.py`(선발 다시 받기 + 카드 하루 200장 · 진짜 폴더는 읽기만) · **카드 채우기 `fill_cards` 는 `app_main.CardBackfillLoader` 안에서만 부른다**(카드 요청은 한 줄 · 하루 400 `squad_card` · 시도 기록 "q:" — 자동 채우기의 "c:" 는 읽기만) · **화면 계산은 `compare`(순수 · 상태 8개) · `load_compare`(작업 스레드 `app_main.SquadCmpWorker` 만) — 창은 결과를 열쇠(사람 · 선발 판본 `_squad_cmp_rev` · `_card_rev` · 시즌 시작 · 날짜)로 쥔다(`_squad_cmp`) · 선발·스냅숏이 바뀌거나 지우는 길은 `_squad_cmp_changed`(지움은 `drop=True` 로 바로 거둔다)** · 대조 `tools/squadcmp_check.py --check` · 세부는 머리말 |
| `cardcollect.py` | 카드 정보 자동 채우기(51단계 조각 ①) — 검색한 구단주 경기의 양쪽 선발 카드를 카드 페이지·시뮬레이터 1강·팀컬러 상세로 채운다(`card_extra`·`card_price_days`·`card_tries`) · **관문 `config.card_backfill_allowed`·`read_card_backfill`(웹 데이터·안내 12·토글 — 랭킹 수집은 안 본다)** · 예약 `app_main.CardBackfillScheduler`(셸 수명 · 10분 틱 · 첫 틱 120초 · **두 관문 `config.read_card_row()` 를 .env 한 번 읽어 같이 본다** — 꺼진 몫만 `cancel_card`·`cancel_squad`, 게임·지우기·종료는 둘 다 `cancel` · 같은 OVR 몫은 첫 몫이 막힘·점검이면 안 하고 스펙업에 양보) · 팀컬러 상세는 선수 페이지도 읽은 카드(`page_on` 또는 `card_info`)의 것만 · 요청 직전에만 하루 계수(`card_backfill` 600 · 팀컬러 몫 120) · 막힘·형식·시도 기록 규칙은 파일 머리말 표 · 끄거나 지워도 카드 정보는 안 지운다 · 측정 도구는 kind `card_backfill_dev` + `window` |
| `records.py` | 내 기록 업적(88 C1·U1) — 계산만(화면은 `core_api`) · **늘 저장 전체**(시즌 필터·빠른 범위 무관) · 종류는 `config.RECORD_*` 에서 `kinds()` 가 만든다 · 화면 셋([흐름 › 내 기록]·경기 카드 태그·대시보드 칩)은 창 캐시 `app_main._records` 하나(키에 점수 묶음·시즌표 id) · 무효화는 `_invalidate_records` · F4 라이벌 `rival`·Q2 오늘의 선수 `latest_day_player`(선수가 나오는 가장 늦은 날) 는 창 캐시 `_fun_cache`(키 = 계정 · 저장 목록) · 세부는 머리말 |
| `squad_timeline.py` · `trade_book.py` | 스쿼드 타임라인 · 이적시장 가계부 · 영입 전후 기록 `arrival_report`(82 — 선발 기록만 · 효과라고 부르지 않는다) · 포메이션 바꾼 전후 `formation_report`(97 X2 — 바뀜은 `habits.history_runs` 이웃 구간 · **구간 시각으로 `_lineups` 번호에 맞춘다**(선발 11명 판만 모은 번호 공간) · 뒤 창은 그 구간 안에서만 · 구간 끝 깜빡임 판은 창에서 뺀다(포메이션이 다르다) · 문턱 `config.X2_MIN_GAMES`(실측 근거는 config 주석) · 화면은 [영입 전후] 세 번째 칩) — 계산만(화면은 `core_api`) · 거래는 내 계정일 때만(`app_main._timeline_for_screen`) · 세부는 `squad_timeline.py` 머리말 |
| `enhance.py` · `boostcollect.py` | 강화 비용(83) — `enhance` 는 계산만(공지 표 · 보호 규칙 · 게이지 규칙 `gauge_of` · 재료 조합 `best_materials` · `estimate` — 보호는 `protect_from`(몇 강 도전부터 · None = 안 함) · 금액 분포 `budget_at`·`chance_within`·`within_mean`·`tail_mean`·`curve` · 평균이 가장 싼 보호 `cheapest_protect_from`), `boostcollect` 는 재료 시세 받기(OVR 마다 도우미 목록 · 하루 파일 캐시를 모든 카드가 같이 씀) · 요청은 `playerinfo.fetch_boost_rows` · 화면 [강화 비용]은 [계산] 을 눌렀을 때만(`app_main.EnhanceLoader` — 보호한 값·안 한 값을 같이 낸다 · 예산을 바꾸는 건 `_enh_redraw` 로 요청 없이 · 맨 위 85% 는 고정 `BUDGET_EXPECT_Q`) · 그래프 `charts.BudgetCurveChart` · 단계 칸 `widgets.GradeStepDelegate`(배지는 공용 `paint_grade_badge`) · **게이지 규칙은 도우미 응답 역산**이라 `check_api` 가 넥슨 값과 대조한다 · 넥슨이 보호 범위·제외 클래스를 자주 바꾼다(`PROTECT_*` — 출처는 머리말) · 세부는 머리말 |
| `methods.py` | 산출 방법 페이지(2.9.1 D2) — 글은 정적이고 **수치는 config·xg_grid·analysis 에서 읽는다**(`page_html()` 하나만 부른다 · 색 안 씀) · `XG_TEST_*` 만 손으로 적은 문구라 xG 표를 다시 세우면 같이 고친다 · 세부는 머리말 |
| `glossary.py` | 용어 설명(96 T2) — **정의 문장은 `TERMS` 한 곳에만**(말풍선 `tip(key)` · 산출 방법 [용어] 절 `head_html`) · 표 머리글 이름 → 용어는 `HEADERS`(`app_main._make_table` 이 모든 표에 단다) · 정의 문장을 다른 소스 문자열에 다시 쓰면 `test_rules` FAIL |
| `demo.py` · `demodata.py` | 둘러보기(96 O2) — 키 창 [키 없이 둘러보기] 가 같은 exe 를 `--demo` 로 **새 프로세스**에. `demo` 는 **표준 라이브러리만**(app_main 맨 위 `demo.prepare()` 가 config import 보다 먼저 임시 폴더·`FIFA_DEMO` 를 env 에) · `demodata` 는 지어낸 300판 + 가짜 API `DemoAPI` · 판정은 `config.DEMO` 하나(실제 키·스위치 끔 · `_save_env` 는 OSError · `_read_env_disk` 는 None) · 스펙업 순서 자료는 `demodata.specup_seed`(난수를 따로 뽑아 경기 내용은 그대로) · **새 자동 요청 경로를 만들면 `test_demo` 의 "요청 0" 이 잡는다** · 세부는 `demo.py` 머리말 |
| `tray.py` | 트레이 상주 · **종료 진입점 하나 `quit_app(fast)`**(새 종료 경로는 여기를 거친다) · 한 번만 실행은 뮤텍스 · **트레이 풍선 알림 없음** · 메뉴 맨 위 오늘 전적 한 줄은 `app_main.today_line`(109 J10 — 메뉴를 열 때 화면 스레드가 ro 연결로 바로 읽고 `finally` 로 닫는다 · 걸쇠는 `CLEARING` 을 직접 본다. `clearing_blocks` 는 빈 WRITES 면 거짓) · 세부는 머리말 |
| `autostart.py` | 자동 실행 — HKCU Run 에 `"<exe>" --tray`. exe 에서만 · 값 이름을 설치판(`VALUE_INSTALLED` — `.iss` 제거기와 같아야)·포터블로 나눈다 · 경로는 없어졌을 때만 고친다(`repair`) |
| `tactic_codes.py` · `tactics.py` | 랭커 저장 전술(110 ④ · 화면은 ④-2) — `tactic_codes` 는 스쿼드메이커 번들에서 옮긴 이름표(**팀 전술 여섯 값은 응답이 0부터, 화면은 1부터**), `tactics` 는 칸 해석 `parse_cell`·판정 `match`·받기 `collect`(예외를 안 올리고 상태로 · 예외 → 상태는 `state_of` 하나 · 글은 `notice.TACTIC_TEXTS` 한 곳, 열쇠 = `STATES` 에서 ok 를 뺀 것) · **저장하지 않는다**(새 표 없음 · 상세는 nocache) · 관문 `config.tactic_block()`(까닭 글자 · `TACTIC_NOTICE_VERSION` 18) · **화면(3.14.1)은 `app_main` 의 `_open_tactic` → `_start_tactic` 한 길**(`_start_tactic` 을 부르는 자리는 열기 · 기다리던 것 · 안내 뒤 셋뿐) · 로더 `TacticLoader` 는 창이 아니라 `MainWindow._tactic_workers` 가 끝날 때까지 쥐고 동시에 하나(`_tactic_wait` 한 자리) · 늦은 결과는 `_tactic_loader` 가 아니면 버린다 · 놓는 길은 `_tactic_drop()` 하나(끔·지우기·내려놓기) · 단추 둘은 `_refresh_tactic_buttons` · 받아 둔 것은 `_tactic_cache` 이 실행 동안만 · `_search_busy`(검색·비교)와 `_api_loader_busy`(전술까지)를 섞지 않는다 · 막힘은 `card_block_kinds` 와 특성이 같이 쉬지만 특성의 스스로 끄기(`block_streak`)에는 안 센다 · 볼 수 있는 사람은 `rankmeta.tactic_target` · 이 PC 대조 `tools/measure_110.py --app` · 세부는 머리말 |
| `trait_codes.py` · `traitcollect.py` | 포지션 특성(32단계) — 특성·코치 이름표(번들에서 옮긴 상수 · 모르는 코드 "코드 N") · 스쿼드메이커 팀 칸 요청·해석·맞는 팀 찾기 · 받기 한 바퀴 `run`(웹 → 오픈API → 웹 · 로더 `app_main.TraitLoader`) · 집계 `trait_usage` → 탭 [메타 분석 › 포지션 특성](키 `TRAIT_KEY` — **`PICK_KEYS` 에 넣지 않는다**, 무효화는 `PICK_DATA_KEYS`) · **오픈API 백그라운드(랭커 픽·특성)를 켜는 자리는 `start_visible_api_loader`, 멈추는 자리는 `stop_api_loaders` 하나**(`test_every_api_loader_start_goes_through_one_function`) · 웹 스위치·`web_get`·`_web_calls()` 규칙은 `teamcolor` 와 같다 · 세부는 `traitcollect.py` 머리말 |
| `seasons.py` | 데이터센터 랭킹 시즌표 → 경기를 시즌에 나눠 담기(`season_of`·`group_by_season`). **화면은 `SeasonMap`**(108 B — 경기의 시즌 번호 `MatchSummary.season_id` 로 묶습니다 · 시즌표가 아는 번호는 그 `Season`, 모르는 번호는 `DataSeason` · 창 캐시 `app_main._season_map()`) · 경기를 거를 땐 `_match_in_season`(번호), 시각(거래·달력 칸)은 `_in_selected_season`·`.at` · 함정은 아래 "시즌" |
| `playerinfo.py` | 선수 카드 상세·능력치 시뮬레이터 스크래핑 · 급여·OVR 은 **본 카드 구역에서만** · 세부는 머리말 |
| `store.py` | SQLite 누적(`fifa.db`) — **화면은 API 가 아니라 이 DB 를 본다** · **모든 연결 `secure_delete=ON`** · 새 쿼리는 `EXPLAIN QUERY PLAN` 에 `TEMP B-TREE` 없는지(`test_rules`) · **`notes` 표(109 — 경기 표시 끊김·연습 · 한 줄 메모 · 상대 ouid 메모·태그)는 `Notes` 값 객체로 읽고(`load_notes`) 쓴다(`save_note` — 화면 값 `notes_with` 와 같은 규칙) · 화면은 fifa.db 를 읽지도 쓰지도 않는다: 읽기는 로더 `notes_ready` 신호, 쓰기는 `app_main.NotesWriter`(WRITES) 한 곳 · `RESET_WIPE` 에 있다** · 세부는 머리말 |
| `storage.py` | [정보 › 저장 공간](57 K9) — 종류별 크기·지우기(작업 스레드에서만) · 내 기록 전부는 `store.RESET_KEEP` 행만 새 파일로 옮겨 fifa.db 바꿔 끼우기(**새 표를 만들면 `RESET_KEEP`/`RESET_WIPE` 중 하나에** — `test_storage` 가 스키마와 대조) · **새 작업 스레드는 `app_main.Worker` 를 물려받고 쓰는 저장소를 `WRITES` 에**(지우는 동안 걸쇠 `CLEARING` 이 start 를 막고 `running_writers` 가 멈출 대상을 찾는다 — 손 목록 없음 · `test_storage` 가 QThread 직접 상속·빈 WRITES 를 잡는다) · **내 기록 백업·복원(109 J9)**: `backup`(SQLite backup API 사본 + settings.ini → zip 하나 · 키·rank.db 는 안 넣는다) · `inspect_backup`(데이터 폴더 `restore-*.tmp` 로 풀어 `mode=ro&immutable=1` 검사) · `restore`(복원 전 백업 → `_swap_in` 바꿔 끼우기 → 되돌릴 설정 키 · `SETTINGS_RESTORE_SKIP` 밖) · `sweep_tmp`(켤 때) · 스키마 판 `store.SCHEMA_VERSION`(`PRAGMA user_version` · 높으면 복원 거부) · 파일 고르기는 `app_main.choose_backup_save/open` 한 곳 · `test_backup` · 복원은 kind "restore"(걸쇠 "all" · rank.db 안 지움) |
| `config.py` | API 키 로드·저장(`save_api_key` — **109 ②: Windows 자격 증명 관리자(ctypes) 우선 · `.env` 줄이 있으면 그것이 이기고 켤 때 `migrate_key_to_cred` 가 옮긴다 · 재할당 전역 `KEY_STATE` "ok"/"none"/"fail" 은 `config.KEY_STATE` 로 읽는다 · 기본 위치 `.env`(`DEFAULT_ENV_PATH` — `FIFA_DATA_DIR` 을 안 본 `_default_data_dir()` 기준이라 스크래치 폴더도 기본이 아니다)가 아니거나 `FIFA_NO_CRED=1`(테스트 머리 `tests/watchdog.py`)·둘러보기면 안 건드린다(`cred_allowed`) · "fail" 이면 `app_main._key_gate` 가 창·API·예약 전에 막는다**), 웹 데이터 스위치(`WEB_DATA`)·랭킹 수집 스위치(`RANK_COLLECT`·`RANK_*` 상수 — `read_env_switches` 가 디스크에서 다시 읽는다)·UA, 매치 종류·조회 개수 기본값 |
| `notice.py` | 이용 안내·개인정보·오픈소스 목록. **글을 실질적으로 바꾸면 `config.NOTICE_VERSION` 을 올린다**(문구 골든 `test_notice_text_bumps_version` 이 짝을 지킨다 · 바뀐 점은 `CHANGES` 에 버전별 한 덩이) · 새 패키지는 `THIRD_PARTY` 에 한 줄 · 세부는 머리말 |
| `crashlog.py` | 처리 안 된 예외 → `crash.log`. exe 는 콘솔이 없어 이게 없으면 창이 흔적 없이 사라진다 · 세부는 머리말 |
| `updatecheck.py` | 새 버전 확인 + 앱 안 업데이트(SHA256 대조 후 설치) · 첨부 이름 `SETUP_ASSET` 은 `tools/release.py` 와 같아야 · 세부는 머리말 |
| `check_api.py` | 연결 점검 — 공유 문맥 `CheckCtx` 를 이어 쓰는 점검 목록 · 터미널은 `CHECKS` 전부, 앱 [정보 › 연결 점검]은 사용자용 `USER_CHECKS`(키 글자·DB 를 안 건드린다 · `app_main.ConnectionCheckWorker`) · **새 엔드포인트는 `CHECKS` 에 한 줄** · 터미널 출력은 `tests/test_check_api.py` 골든(바뀌면 의도인지 먼저 · `--write`) |
| `tools/release.py` · `installer/피파전적관리.iss` | 배포판 — 빌드 → zip·설치 파일 → 개인정보 검사 → `gh release` 명령 **출력만**. `.iss` 는 UTF-8 BOM · `AppId` 불변 · 첨부 이름은 영문 · 세부는 `tools/release.py` 머리말 |
| `tests/` | pytest 없이 파일을 직접 실행 · **모든 `main()` 루프는 `watchdog.limit` 안에서**(새 테스트 파일도) · 파일별 범위는 `tests/README.md` |
| `tools/season_notice.py` · `tools/check_predictions.py` | 시즌 종료일 공지(본문 한 줄 바꾼 파일 + `gh release edit` **출력만**) · 시즌 뒤 예측 대조 · 세부는 `tools/season_notice.py` 머리말 |
| `tools/review_kit.py` | 계획 검토 준비(ROADMAP "검토 방법" 11~13) — `bundle`(절이 짚은 코드 조각 · 정의/쓰임만/없음) · `diff`(회차 사이 바뀐 줄 + 진입점 표 행) · `ledger`(주장 장부 빈 표). 검토자에게 파일을 통째로 읽히지 않으려고 |
| `tools/ci_local.py` | **푸시 전에 늘 돌린다** — 워크플로가 돌리는 테스트 전부를 `TZ=UTC0`·파일마다 빈 `FIFA_DATA_DIR` 로(낮은 우선순위 · 2개 동시 — 4개에 변이까지 겹친 11-25 에 PC 가 멈췄다 · 원인은 커밋마다 하는 fsync 로 보고 `tests/watchdog.py` 가 테스트 DB 의 fsync 를 끄고 테스트 프로세스를 이 PC 에서 2개까지만 돌린다 — 겹치면 셋째부터 기다린다) · 상수·공용 함수를 고쳤으면 `--all`(CI 밖 25개까지 — 11-25 첫 실행에서 연결 점검 골든이 깨진 것을 잡았다) · 출력 없이 죽은 것도 종료 코드로 잡는다 · 이 PC 만 초록이던 일 네 번(11-15 · 11-16 · 11-25 둘)의 까닭은 머리말 |
| `tools/dev_archive.py` | **개발용 상시 수집(이 PC 전용 · 배포판 밖)** — 작업 스케줄러 `FifaDevArchive` · `.env` `DEV_NEXON_API_KEY` · ⚠ 공용 fifa.db 를 연다 — store 스키마를 바꾸는 단계에선 `--only 1,2` · 세부는 머리말 |
| `cardviews.py` | 카드 정보 화면 재료(113단계(옛 68) 일부) — 선수 지표 실효 OVR·키·체형 · 내 스쿼드 OVR · C5·M3(`squads_by_day` 를 화면이 한 번만 세어 둘에 넘긴다) · N21 승부차기 상대 GK 나눔 `shootout_splits`(저장된 전체 · 경기 고르기는 `stats.shootout_games` 를 M6 카드와 같이 쓴다 · 화면 캐시 키에 `_card_rev`) · 계산만 |
| `teamcolor_calc.py` | 라인업으로 켜진 팀컬러(113 N29·K2·K4) — 계산만(화면은 `core_api`) · 소속과 관계를 따로 배분(넥슨 시뮬레이터 칸 구조) · 모름은 카드와 단계를 종류별로 가른다 · 배분 식 `greedy` 는 `tools/measure_cards.py` 와 같이 쓴다(51 측정 B 가 잰 식) · 화면 재료는 `app_main._tc_material`(저장된 것만 · 못 읽으면 None, 캐시 안 함) · **카드·단계표·이름표가 바뀌는 길은 `app_main._card_rev` 를 올린다**(카드 백필 바퀴 끝 `_on_card_round_done` · 팀컬러 창 `tc_data_changed` · 지우기) · 화면 사유는 `cardviews.screen_state(conn, 날짜, 예약의 마지막 상태)` — 화면 스레드에서 `cardcollect.status` 를 부르지 않는다(0.7초) · 세부는 머리말 |
| `specup.py` · `specupcollect.py` | 스펙업 순서(121 · 3.13.1) — 읽기는 `load`(작업 스레드 `app_main.SpecupLoader` · 요청 0), 순서는 `plan`(0.02초라 설정을 바꾸면 이것만 다시) · 기준은 검색한 사람이 아니라 내 계정 · 팀컬러는 (이름, 엠블럼) → 목록 번호 `resolve_color`(상수 `TEAMCOLOR_DUP_NAMES` 를 안 본다) · 걸음을 고를 때마다 전체 후보에서 다시 센다(같은 선수·급여로 빠진 칸이 저절로 돌아온다) · 선발 고르기 `core.specup_lineup` 만 F · 못 세우는 사유는 파일 위 상수(글은 notice 에) · **받기는 `specupcollect.run`**(팀컬러 목록 7일 → 카드마다 페이지 → 시뮬레이터 · 계수 `store.BUDGET_SPECUP` 하나 · 막힘·점검·간격은 `playerinfo.WebRun`(카드 페이지를 읽는 쓰임 전부가 같이 쓴다)) · 관문 `config.specup_allowed`(안내 17 — 막는 것은 받기뿐, 재료 읽기는 늘) · 띄우기는 `app_main.start_specup` → `_start_specup_load` → `_start_specup_fetch` 하나(시작·정지는 `start_visible_api_loader`·`stop_api_loaders`) · **재료가 낡는 길은 `_specup_reset()`** · 화면은 `app_main._specup_redraw`(설정을 바꾸면 다시 세기만) · 칸 격자 `widgets.SpecupGrid`(위젯이 아니라 목록 + 대리자) · 상태·빈 화면 글은 `notice.SPECUP_TEXTS` 한 곳(열쇠 = specup 사유 이름 · `WebRun.stop`) · 직접 넣은 카드는 settings `specup/manual` · 지우기·내려놓기 뒤엔 `_specup_clear()` 도 · 카드 자동 채우기와는 번갈아(`CardBackfillScheduler.yield_to`·`idle`) · 세부는 머리말 |
| `cardstats.py` | 카드 정보 계산(51단계) — 계산만 · 지금은 실효 OVR `effective_ovr`(**적응도 5 = `config.ADAPT_OVR` 포함 · 122 U4** — 칩·카드 창의 OVR 은 적응도 1 이라 4 낮다)·선발 평균 `lineup_strength` 만(측정 도구와 앱이 **같은 식**을 쓰게 — 측정 A 가 맞춘 `C1_LOGIT_*` 가 앱의 Δ 와 어긋나지 않게) · C1~C6 집계는 조각 ②③ 에서 |
| `tools/measure_cards.py` | **51단계 측정 A~C(이 PC 전용 · 배포판 밖)** — 판정 규칙 상수는 ROADMAP 측정 절을 옮긴 것(`RULE_COMMIT` · 결과를 보고 안 바꾼다) · `--start` 로 D0 를 잡기 전엔 백필·얼리기가 안 돈다 · **앱 토글이 켜졌으면 거부** · 결과는 `DATA_DIR/measure/`(닉네임 없음) · 명령 표는 머리말 |
| `server/` | **중앙 조회 서버 1단계 ⓐ(배포판 밖 · 정본 `docs/CENTRAL_SERVER.md` 11절)** — 넥슨 경로를 같은 모양으로 받아 대신 묻고 저장(표준 `http.server` · 프로세스 하나) · 상수는 `server/settings.py` 에만 · **`config` 를 import 하지 않는다**(사용자 `.env` 의 키가 서버 환경에 실린다 — `test_server_import_does_not_load_config`) · 키·DB 는 저장소 밖 `%LOCALAPPDATA%\피파전적관리\server\`(`server.env`·`server.db`) · 실행 `python -m server.run_local`(게임·`dev_matches`·`measure_cards` 가 돌면 거부 · **`GAME_PROCESSES` 가 비면 거부**) · 앱은 `.env` `FIFA_SERVER_URL` 이 있을 때만 — **서버를 켜는 생성 자리는 `app_main` 검색 `api` 와 `check_api` 둘뿐**(키 확인·구단주 분포·dev 도구는 늘 직접) · 서버 사정은 `nexon_api.SERVER_CODES`(키 창·`_mark_final_429` 에 안 잡힌다) · 거래는 늘 직접 |
| `gameguard.py` · `tools/run_unless_game.py` | **게임 중엔 개발 PC 수집을 안 한다**(2026-11-08 — 11-06 게임이 "불법 프로그램이 감지되어 게임을 종료합니다" 로 꺼진 09:48 에 `dev_matches` 가 초당 40번 요청 중이었다 · 사용자: 파이썬을 끄거나 수집이 끝나면 안 떴다 · 보안 프로그램 로그는 암호화라 직접 확인은 못 했다) · **게임 프로세스를 열지 않는다**(이름 목록만 · 못 읽으면 켜짐) · `dev_matches`·`dev_archive` 는 시작 검사 + 도중 `cancel` · `measure_cards` 는 해시 때문에 예약 작업이 실행기를 거친다 · 이름 `config.GAME_PROCESSES`(예약 도구 셋은 `DEV_GAME_PROCESSES` — 배그도) · **배포 앱은 `app_main.GameWatch`(84 G3) — 앱이 스스로 하는 요청만 쉰다(예약 셋 · 보이는 오픈API 로더 · 매시간 정리 · 사용자가 누른 것은 그대로) · 새 자동 요청 경로는 `game_paused()` 를 보고 `pause`/`resume` 을 둔다(`on_game_changed`)** |
| `tools/laptop_track.py` | **노트북 1시간 수집기(이 PC 전용 · 배포판 밖 · 12-09)** — 노트북은 24시간 켜져 있고 게임도 24시간 켜져 있어서 137 1시간 기록은 노트북에서만 받습니다. 앱을 깔지 않고 `trackhourly.run` 을 창 없이(pythonw · 작업 스케줄러 `FifaLaptopTrack` · 로그온 때 켜짐) · 노트북 폴더 `~/AppData/Local/fifa-laptop-track` · 오가는 것은 파일 둘(명단 `track_roster.json` · 기록 `track_export.json` · 138 초안과 같은 형식) · 메인 PC 에서 `--roster`(명단 보내기) `--import`(가져오기 · 노트북 값이 정본) `--status` `--deploy`(임시값을 고쳤으면 이것만) · 노트북에 보내는 소스는 `DEPLOY_FILES`(테스트가 실제 import 와 대조 — 받기 쪽 모듈이 새 import 를 하면 여기에) · 앱 쪽 `TrackHourlyLoader.run` 과 같은 순서라 그쪽을 고치면 `tick` 도 · 게임이 강제 종료되면 이것부터 의심 · 노트북 쪽 코드를 고쳤으면 `--deploy` |
| `trackshare.py` | **노트북 주고받기(138 조각 ②)** — 파일 둘의 형식·읽고 쓰기·가져오기 `import_export`(노트북 값이 정본 · 지운 시각 `CLEARED_KEY` 이하는 거름)·명단 견주기 `roster_differs`(해시를 안 둔다 · 노트북 기록 파일의 `tracked`·`season_notice` 와 견준다)·ssh 길 `SshLink`·한 바퀴 `sync`(받기 → 더하기 → 견주기 → 다르면 보내기 · 받기 실패와 빈 명단은 안 보냄) · **모듈 맨 위에서 이 저장소의 다른 모듈을 import 하지 않는다**(노트북 수집기가 config 보다 먼저 부른다) · 앱 쪽은 `app_main.LaptopSyncScheduler`(셸 수명 · `.env` `FIFA_LAPTOP_HOST` 가 있을 때만 · 30분마다 · 게임 중엔 쉼 · [따라가기] 뒤 `request_soon`)·[정보] 노트북 줄 `laptop_status_text` · 1시간 기록을 지우는 길(`trackhourly.clear`·`store.copy_kept`)은 `trackshare.mark_cleared` 를 부른다 · 호스트가 있으면 랭킹 지우기가 따라가기 명단을 남긴다(`store._keep_track_now`) |
| `tools/backtest_cut.py` | **예상 컷 되짚기(12-06 대조 ④ · 이 PC 전용 · 배포판 밖 · 12-18)** — 끝난 시즌마다 그날까지의 자료로 지금 앱 방식(A · `predict.season_weights`·`_monotone`·`cut_summary` 를 그대로 부름)과 기준 방식(B · 지난 최종 컷 평균과 앞 시즌 곡선을 `B_MIX` 로 섞음)을 내 실제 최종 컷과 견줍니다 · rank.db·fifa.db 읽기만 · 판정 규칙 `RULE_*` 는 결과를 보기 전에 커밋했고 `test_rule_constants_are_the_committed_values` 가 지킵니다 · 결과는 `DATA_DIR/measure/backtest_cut.json` |
| `tools/dev_matches.py` | **개발 PC 경기 수집(이 PC 전용 · 배포판 밖)** — 1만 위 랭커 감독모드 경기 요약을 `DATA_DIR/dev_matches.db` 에 · 작업 스케줄러 `FifaDevMatches`(dev_archive 와 따로 — 엮으면 홈페이지 요청이 2시간마다 돈다) · **서비스 키에만**(없으면 요청 0) · fifa.db 에 안 쓴다 · 하루 상한 `next_cap`(×1.5 · 막히면 절반 + 3일 · 제시간은 실제로 돈 시간 `days.run_s`) · 단 1~4(최신 · 새 경기 · 시즌에 1만 위였던 사람 · 거슬러 받기 — 아래 끝은 `cursor.depth`·`base_id`, `games` MIN(at) 아님) · fifa.db·dev_archive 는 읽기 전용 URI 로만 · `--check-fc` 내 계정 빠짐 대조 · 커서 규칙은 머리말 표 · 상수 `config.DEV_MATCH_*` |

```powershell
python check_api.py <닉네임>   # API 점검
python rankcollect.py --pages 3   # 랭킹 수집 실제 3쪽(저장 안 함 — 웹 데이터가 켜져 있어야)
python app_main.py             # 앱 실행
python tests/test_ui_smoke.py  # 화면 배선 스모크(offscreen, 네트워크 없음 — 글꼴 폴더는 테스트가 기본으로 준다)
python tests/test_tray.py      # 트레이·종료 진입점·한 번만 실행·자동 실행(가짜 레지스트리)
python tests/test_startup_108.py   # 켤 때는 늘 검색 화면(3.15.2 — 108 C 를 뺐습니다) · 저장된 계정을 여는 `_open_saved` 길 — **실제 QThread**(스모크는 start 를 막아 신호 순서를 못 본다) · 가짜 오픈API · HTTP 기록기(웹 데이터 켠 채 홈페이지 0) · 게임 진입/DB 읽기/확인 도중 · 최소화 · 트레이 · 내려놓기
python tests/test_keyboard.py  # 키보드만으로(96 K3) — Tab 테두리 픽셀 · 목록 지금 줄 · 대화상자 Enter(키 창·소개·안내·[정보]) · 더블클릭 한 번 = 한 번
python tests/test_demo.py      # 둘러보기(96 O2) — 실제 키를 env 에 둔 채 창·검색·토글을 눌러 HTTP 0 · 다시 띄운 env = 원래 env · 데모 폴더 쓸기
python app_main.py --demo      # 둘러보기 직접 띄우기(지어낸 자료 · 넥슨 요청 0)
python tests/test_trades.py    # 거래 받기(끊김·겹침·429·키 바뀜) · 시세 캐시 하루 상한 · 랭커 기록 캐시 — 가짜 목록(네트워크 없음)
python tests/test_tactics.py   # 랭커 저장 전술(110 ④) — 이름표·칸 해석·판정·요청 수·상한·막힘·관문·429·상태 글(가짜 응답, 네트워크 없음)
python tests/test_tactic_threads.py   # 저장 전술 창 — **실제 QThread**: 사람 바꾸기·닫기·끄기·종료·늦은 결과(느린 가짜 칸, 네트워크 없음 · 창 그리기는 스모크 `_110_tactic_`)
python tests/test_traits.py    # 포지션 특성 — 이름표·팀 칸 해석·팀 찾기·요청 오류 분류 · trait_squads 저장·지우기(가짜 응답·가짜 세션, 네트워크 없음)
python tests/test_habits.py    # 습관·기준선(등급 체류 · 칩 · 전반 비중 · 골 흐름 · 운 범위 · 연승 섞기 · 카이제곱) — 손으로 센 지어낸 입력(네트워크 없음)
python tests/test_icons.py     # 표 칸 그림(40단계) — 주소 틀 · 받기(Referer·부정 캐시·반쯤 쓴 파일) · 열 폭 · 키가 행을 따라가나 · 로더 정리 · 엠블럼 지도(가짜 세션, 네트워크 없음)
python tests/test_timeline.py  # 스쿼드 타임라인 · 가계부(짝·보유 상태·경계·앞뒤 창) — 지어낸 경기·거래(네트워크 없음)
python tests/test_records.py   # 88 업적 — 종류마다 조건이 없으면 안 생기는지 · 시즌 경계 · 몰수 규칙 · 라이벌 · 오늘의 선수(지어낸 경기, 네트워크 없음)
python tests/test_teamcolor_calc.py   # 켜진 팀컬러(113) — 종류별 배분 · 모름(카드·단계) · 이력 끊김 · 조합 묶음(지어낸 카드·경기, 네트워크 없음)
python tests/test_specup.py    # 스펙업 순서(121) — 순서 골든 · 강제 묶음 · 같은 선수 · 급여 · 팀컬러 번호 실측 픽스처 · 요청 0(네트워크 없음)
python tests/test_specupcollect.py   # 스펙업 받기(121 ②) — 캐시 나이·계수·간격·막힘·점검·시도 기록·다른 웹 길과의 막힘 · 칩·가계부의 막힘 멈춤(가짜 넥슨, 네트워크 없음 · 창 쪽은 스모크 `_specup_`)
python tests/test_enhance.py   # 강화 비용(83) — 공지 표 · 기대 시도 골든 · 보호 · 금액 분포 · 재료 조합 · 재료 캐시(가짜 응답, 네트워크 없음)
python tests/test_predict.py   # 시즌 말 예측 — 가짜 스냅숏(네트워크 없음)
python tests/test_predict_check.py   # 예측 되짚기(B8) — 가짜 fifa.db·가짜 순위 조회(관문·키 지문·sn 대조·다시 묻기 3일·취소·지우기 — 네트워크 없음)
python tests/test_compare.py   # 구단주 비교 확장(50단계 D1) — 차이 요약 z·표 값 방향·최소 경기 수 · 자리 줄 대표 카드 짝짓기 — 지어낸 경기 상세(네트워크 없음)
python tests/test_rankmeta.py  # 랭커 메타 ② 스냅숏 읽기(하루 승률·가성비·구단가치·구간 평균·승률→점수·주간 요약·순위 변동) — 지어낸 rank.db(네트워크 없음)
# 팀컬러 효과(2.2.1) 파싱·가르기는 test_parsing(실목록 픽스처 teamcolor_list.html.gz) · 창은 test_ui_smoke · 실제 넥슨은 check_api 의 팀컬러 줄
python tests/test_ownerdist.py    # 구단주 분포 받기 — 계수·상한·429·끊김 이어 받기·nocache·바퀴 상태·지우기(소금·해시가 파일 바이트에 없는지까지) — 가짜 API(네트워크 없음)
python tests/test_ownerdist_sched.py   # 구단주 분포 예약·토글·동의 10·지우기 — 가짜 로더(네트워크 없음 · 창이 로더를 양보시키면 FAIL)
python tests/test_squadcmp.py   # 같은 OVR 비교 자료 받기(122) — 계수·코드별 처리·이어짐·개발 키·14일 정리·지운 바이트·깨짐·예약·토글(가짜 API)
python tests/test_squadcmp_check.py   # 122 대조 준비 도구 — 폴더 거부·하루 200·앱 막힘이면 멈춤·진짜 폴더 무쓰기(가짜 시뮬레이터, 네트워크 없음)
python tests/test_cardcollect.py   # 카드 정보 자동 채우기(51단계) — 순서·계수·시도 기록·막힘·형식·날짜별 시세·예약·토글 · 시뮬레이터 칸 골든(sim_*.html.gz)
python tests/test_storage.py      # 저장 공간(57 K9) 바꿔 끼우기·캐시 지우기·걸쇠 · 내 스쿼드 특성(K12) — 임시 폴더(네트워크 없음)
python tests/test_rankerpick.py   # 선수 색인 · 랭커 픽 받기(상한·429·닉네임 바뀜) · 지우기(파일 바이트까지) — 가짜 API(네트워크 없음)
python tools/season_notice.py 2026-11-12   # 종료일 공지 — 바꾼 본문 파일 + gh 명령 출력(공개는 사람이)
python tests/test_window_size.py  # 창 크기 — FHD 100·125·150%·1366·175% 를 흉내 내 실제 창을 띄워 잰다
# 메뉴별 화면을 PNG 로 떠서 눈으로 볼 때 — 최근 검색 칩에 실제 닉네임이 찍히니 확인 후 지운다
$env:UI_SHOT="<스크래치 폴더>"; python tests/test_ui_smoke.py
python -m PyInstaller --noconfirm 피파전적관리.spec   # exe → dist\피파전적관리\ (확인용)
python tests/test_release.py   # 배포 검사 로직(빌드 없이)
python tests/test_rules.py     # 규칙 검사(정적 + SQL 실행 계획 — 파싱·수집 테스트를 같이 돌려 쿼리를 모은다)
python tools/review_kit.py bundle "## 2.1.1"   # 계획 검토 근거 묶음 (diff <커밋> · ledger <절> 도)
python tools/dev_archive.py --status   # 개발용 상시 수집 현황(이 PC 전용 — 작업 스케줄러 FifaDevArchive 가 로그온·09:00 에 돈다)
python tools/dev_matches.py --status   # 개발 PC 경기 수집 현황(FifaDevMatches — 로그온 5분 뒤 + 10분마다 · 동시 96 · 초당 400) · 시험은 --cap 300 --force
python tools/measure_cards.py --status   # 51 측정 결과(11-23 끝 · A 미달, B 통과, C 통과. ROADMAP "측정 결과" 절) · 예약 FifaMeasureCards 는 껐다
python tools/backtest_cut.py          # 예상 컷 되짚기(끝난 시즌 · 92시즌은 12-24 뒤 랭킹 수집이 최종 컷을 받으면) · 테스트 tests/test_backtest_cut.py
python tools/check_t0.py               # 63 골든 — 내 계정 10-01~10-23 날마다 승·무·패·FC 를 앱 계산으로(이 PC 전용 · 골든은 DATA_DIR/t0_golden.json · --write)
python tests/test_measure_cards.py     # 51 측정 도구 — 일정·고정 수요·방향·뺀 이유·B 짝짓기(가장 가까운·24시간·같은 시즌·한 번만)·절반·C 카드 집합·토글 거부(지어낸 DB)
python tests/test_dev_matches.py       # 경기 수집 — 상한 표·커서 ⓐ~ⓔ·같은 id 동시·429·키 거절·잠금·fifa.db 무쓰기(가짜 API, 네트워크 없음)
python tests/test_check_api.py         # 연결 점검 — 터미널 출력 골든(9경우 · CP949) · 앱 [연결 점검] 묶음(nocache · 키 안 보임 · 저장 0) — 가짜 넥슨
python tests/test_laptop_track.py      # 노트북 1시간 수집기 — 가짜 노트북(로컬 폴더)·가짜 넥슨 · 명단 → 바퀴 → 기록 파일 → 가져오기 · 막힘 사흘 멈춤 · 보낼 소스 목록
python tests/test_trackshare.py        # 노트북 주고받기(138 ②) — 명단 견주기·빈 명단·지운 기록 되살림·ssh 명령 줄(가짜 프로세스)·예약·게임 멈춤·[정보] 줄
python tools/laptop_track.py --status  # 노트북 수집 상태 한 줄(--import 로 진짜 fifa.db 에 더함 · --roster 로 따라가기 명단 보냄)
python tests/test_gameguard.py         # 게임 중 수집 멈춤 — 이름 목록·못 읽음은 켜짐·확인 간격·실행기(건너뜀·도중 내림·콘솔 창 숨김)
python tests/test_server.py            # 중앙 서버 쪽 — 영구 저장·동시 한 번·부정 캐시·허용 목록·서버 코드·IP/전체 몫·키·닉네임 안 샘(가짜 넥슨)
python tests/test_server_mode.py       # 중앙 서버 앱 쪽 — 서버 주소가 비면 요청 바이트 골든 · 키 안 나감 · 거래 직접 · 실패 한 건도 직접 재요청 · 폴백(가짜 어댑터)
python -m server.run_local             # 이 PC 시험 서버(127.0.0.1:8765 · 게임 중이면 거부) — 앱은 스크래치 FIFA_DATA_DIR 의 .env 에 FIFA_SERVER_URL 로만
python tools/release.py        # 배포판 — 커밋된 상태에서만 돈다. 공개 명령은 출력만 (README "빌드·배포")
```

필수 패키지: `pip install -r requirements.txt` (PySide6-Essentials·shiboken6 6.11.2 고정 — 6.11.3·6.12.0 은 QSS 스핀박스 입력칸이 1px(73 ②), requests, python-dotenv, orjson)

---

## 넥슨 API — 이 앱의 배선과 함정

> 외부 API 앱의 일반 규칙(캐싱 우선 · `.get()` 방어 · 에러는 사람 말로 · 터미널 스모크
> 유지)과 비밀 취급은 전역 규칙 7·4번. 아래는 **이 앱에만 해당하는 것**이다.

- **키는 `.env` 에만. 코드에서는 `config.API_KEY` 로만 읽는다.** 견본은 `.env.example` 로
  두고 실제 키 대신 안내 문구만 넣는다. `config.save_api_key()` 가 `API_KEY` 를 **재할당**하므로
  `from config import API_KEY` 는 금지(전역 규칙 8번 — 저장 후 새 키가 안 보인다).
- **키는 첫 실행 창(`ApiKeyDialog`)에서 받는다** — 배포받은 사람이 숨김 폴더에 `.env` 를 직접
  만들 수 없어서(2026-10-02). 판정은 `nexon_api.check_key`: 실측상 맞는 키로 없는 닉네임을
  물으면 `OPENAPI00004`, 틀린 키는 `OPENAPI00005` — **"00005 가 아니면 통과"**(네트워크·429·5xx 는
  모르는 상태라 불통). 조회 중 넥슨이 키를 거절하면 `MatchLoader.key_invalid` 로 같은 창을 띄운다.
- **화면 이름은 `config.APP_NAME`("감독모드 전적 분석"), 내부 이름은 예전 그대로**(데이터 폴더·exe·AppId·
  릴리스 첨부·저장소) — 2026-10-02 상표 때문에 화면에서 FIFA·FC ONLINE 을 뺐다. 내부 이름을 바꾸면 기존
  데이터·자동 업데이트가 끊긴다. `.iss` 의 `AppTitle` 은 `APP_NAME` 과 같아야 한다(테스트가 대조).
  화면에 상표가 다시 들어오면 `test_no_trademark_in_window_names` 가 빨개진다.
- **웹 데이터는 기본 꺼짐 + 첫 실행 동의(`NoticeDialog`) 때 사용자가 고른다**(2026-10-02 결정, 체크 기본 해제).
  `config.WEB_DATA`·`NOTICE_ACCEPTED` 는 재할당 전역(`set_web_data`·`accept_notice`) — 모듈 경유로 읽는다.
- **넥슨 웹(데이터센터) 요청은 전부 `config.WEB_DATA` 스위치 뒤에** — `ranker`·`playerinfo`·`seasons`
  의 fetch 함수 첫 줄에서 막는다. 새 스크래핑 함수를 만들면 같은 검사를 넣고
  `test_web_data_switch_blocks_every_request` 의 `_web_calls()` 에 한 줄 추가한다(안 넣으면 그 검사가 비어 있다).
  **요청은 세션을 직접 부르지 말고 `ranker.web_get(session, url, …)`** — 한 프로세스 동시 요청 상한
  (`config.RANK_MAX_CONCURRENT` = 8)이 거기 있다. 수집(1.1.1)·팀컬러·검색이 겹쳐도 넥슨에 8개를 넘겨 보내지 않게.
  `_web_calls()` 에 넣으면 `test_every_web_request_goes_through_the_concurrency_cap` 이 우회를 잡는다.
  UA 는 `config.WEB_USER_AGENT`(앱 이름) — 2026-10-02 실측으로 브라우저 UA 와 응답이 같았고, **빈 UA 만** playerinfo 가 500.
  CDN 이미지(`images.py`)는 정적 파일이라 스위치 밖.
- **엔드포인트 경로 상수는 `nexon_api.py` 상단에.** 여기서 특히 중요한 이유는
  **공식 문서가 JS 렌더링이라 자동 대조가 안 되기 때문**이다 — 경로가 틀렸을 때
  찾아 고칠 곳이 하나여야 한다. 실제로 자주 겪는다.
- **끝난 경기 상세는 내용이 안 변한다 → `.cache/` 디스크 캐시**(`FCOnlineAPI.get_match_detail`).
  호출량 초과는 **`OPENAPI00007`(429)** 로 돌아온다.
  **캐시는 DB 에 넣기 전까지만 산다** — 저장하면 `forget_details`, 켤 때 `CachePruneWorker` 가 DB 에 있는
  것을 정리한다(v1.0.1 전엔 두 벌로 쌓여 2만 개·407MB). 남는 건 한도에 걸려 아직 못 넣은 경기 — 이어 받기용.
- **방어적 읽기의 이 앱 패턴은 `MatchLoader._safe_detail`.** 한 경기 파싱 실패가
  나머지 조회를 막지 않는다.
- **`matchDetail.averageRating` 을 평점으로 쓰지 않는다 — 벤치까지 18 로 나눈 값이다**(2026-11-04 실측 62,831줄 전부 · 11명 뛰면 선수 평균의 11/18). 경기 평점은 `models.team_rating`.
- **에러 메시지 표는 `nexon_api.ERROR_MESSAGES`.** 새 코드가 생기면 여기에 넣는다.
- **터미널 스모크는 `python check_api.py <닉네임>`.** 새 엔드포인트를 붙이면 여기에도
  한 줄 추가한다.
- **켤 때는 늘 검색 화면이고 넥슨 전적 요청은 0입니다**(3.15.2 사용자: "켜면 닉네임 적는 칸이 나와야 한다" · 3.10.1 의 108 C "켤 때 내 계정 바로 열기" 를 뺐습니다). 진입은 `MainWindow.open_startup` 한 곳(미리 읽기만 · 요청 0)이고 `tests/test_startup_108.py` 가 켤 때·동의 직후·최소화 복원·트레이에서 요청 0 을 잽니다. 저장된 계정을 여는 `_open_saved`(둘러보기 · `OPEN_LAST_ACCOUNT`)는 그대로라 게임 중 멈춤·다시 묻기도 남아 있습니다. 로더 안 메타는 `_meta` 로만(`test_rules`).

### 시즌 (`seasons.py`) — 넥슨 시즌표의 함정

경기 상세 `matchDetail.seasonId`(202606 꼴)에 시즌 번호가 있습니다. 108 B(2026-11-14)부터 화면은 이 번호로 묶고, 시즌표는 이름과 기간을
붙이는 데만 씁니다(11-13 실측 34,659경기 전부 번호가 있고 시즌표 묶음과 어긋남 0 · 이름 "시즌 N" 은 해마다 겹쳐 이름으로는 짝짓지 않습니다).
그 전에는 시즌표 기간으로만 나눴고, 아래 셋은 그 길(`season_of`·번호 없는 경기·달력 칸)에 그대로 남아 있습니다. 셋 다
조용히 틀어지는 종류라 `test_parsing.py` 의 시즌 테스트가 지킨다(2026-10-02 추가 — 그전엔 0개였다).
- **`rt` 에 따라 시즌 번호가 다르다** — 공식경기 91 = 감독모드 89(기간은 같다). 항상 `rt=manager`.
- **앞 시즌 종료일 == 다음 시즌 시작일.** `[시작, 종료)` 반개구간 — 닫힌 구간이면 경계일 경기가 두 시즌에 들어간다.
- **경계 시각은 종료일 0시가 아니라 `config.SEASON_CUTOFF_H`(8)시** — 넥슨은 종료일 새벽까지 옛 시즌 경기를 받고(등급도 옛 값)
  점검 뒤 새 시즌을 연다(2026-11-02 실측 3경계: 옛 마지막 ≤ 03:56 · 새 첫 경기 ≥ 11:36). 0시로 자르면 등급 계단이 챔스부터 시작했다(76).
  시각은 `Season.contains`·`in_ongoing`·`start_at`/`end_at` 으로만 — `s.end` 날짜와 직접 견주지 않는다(날짜 비교는 달력 칸처럼 하루 단위일 때만).
- **진행 중인 시즌은 목록에 없다.** 마지막 종료일 이후 경기는 `None`(진행 중) 그룹으로 맨 앞.
- 이름이 해마다 반복된다("시즌 3") → 화면에는 `Season.label`("2026 시즌 3").

---

## PyQt 규칙 (실수 방지 — 실제로 당한 것들 · 바인딩은 PySide6)

> 일반 Qt 함정(`NoScrollComboBox` · 위젯 import 확인 · 네트워크는 UI 스레드 밖 · 닫을 때 워커 정리 · 재할당 전역은 모듈 경유)은
> 전역 규칙 8번. 아래 번호는 코드·테스트가 "PyQt N" 으로 가리키니 **바꾸지 않는다**. 언제 어떻게 당했나는 `docs/LESSONS.md`.
> **바인딩은 PySide6**(73단계 · 3.2.1 — LGPL). 이름은 옛 그대로 "PyQt N". 옮기며 달라진 것(`test_rules` 가 지킨다): import 는 PySide6 만 ·
> 지워진 위젯 판정 `shiboken6.isValid` · **슬롯 예외는 앱을 안 끝내고 훅으로**(테스트는 `watchdog.slot_errors` 가 실패로 바꾼다) ·
> **표 정렬 `__lt__` 에서 `super().__lt__` 금지**(무한 재귀 — `widgets.qt_item_less`) · Qt 값 객체(`QPixmap`·`QSize`…)를 `if x:` 로
> 판정하지 않는다(bool 이 PyQt6 와 반대) · `connect(lambda *a: …a…)` 금지(내장 신호 인자 0개).

1. **후처리가 있는 표는 `_fill(..., enable_sort=False)` 로 채우고 후처리 뒤에만 `setSortingEnabled(True)`** — 다시 켜는 순간 Qt 가
   이전 정렬로 즉시 재정렬해, "채운 순서 = 원본 순서"로 칠한 색이 엉뚱한 행에 간다(두 번째 렌더부터만 터진다).
2. **값 비례 배경색은 알파 대신 `T.PANEL` 과 섞은 불투명 색** — 알파는 줄무늬 행 색과 섞여 같은 값이 행마다 다르게 보인다.
3. **전역 QSS 에 `font-size`/`font-family` 금지** — QSS 글꼴이 `setFont()` 를 이긴다. 기본 글꼴은 `theme.apply()` 의
   `QApplication.setFont`. `test_setfont_sizes_survive_stylesheet`. **반대로 표 머리글은 QSS 가 꾸미는 한 `setFont` 를 무시한다** —
   크기는 `FitTableWidget._set_header_px`(글꼴 + 표 자신의 QSS 를 같이)로만 · 앱 QSS 머리글 규칙엔 `font-weight` 도 안 둔다(78 ③ — 실제 창에서만 보였다).
   `test_header_paint_size_follows_fit_78`.
4. **`FitTableWidget` 열 여백은 `_measure_pad()` 로 Qt 에 묻는다**(상수 금지 — 표 QSS 의 셀 padding). `test_player_table_cells_not_elided`.
5. **창은 `MIN_WINDOW`(1280×720) 밑으로 안 줄고 그 크기에서 아무것도 안 잘린다** — 모든 표는 `_make_table` → `FitTableWidget`
   (`_fill` 끝 `refit()` · 안 거치는 표는 직접) · 정렬 화살표 자리는 정렬 중인 열에만 · 위쪽 바 `WrapBar` · 페이지 `VScrollArea`(세로만) ·
   큰 숫자 `FitLabel` · 명시적 `setMinimumWidth` 대신 `sizeHint()`. ⚠ 가로 스크롤이 보이면 원인부터 재 본다.
   **표 높이는 줄 수만큼**(78 ③c `set_fit_rows` — `_make_table` 이 켠다 · 최소 `config.TABLE_MIN_ROWS` 줄 · `TABLE_FIT_MAX_ROWS` 넘으면 예전처럼
   남는 높이를 다 쓴다 · 남는 높이는 담은 세로 레이아웃 끝 빈 칸이 받는다). 표 높이를 손으로 박기 전에 이걸 먼저.
6. **offscreen 테스트에서 모달은 안 닫힌다(회귀가 "멈춤"으로 나온다)** — `test_ui_smoke.py` 머리가 `QMessageBox.*`·`QDialog.exec`·
   `QApplication.exec` 를 `ModalCalled` 로 막는다. 새 종류의 모달(`QFileDialog`·`QInputDialog`·`QMenu.exec` 등)을 쓰면 거기 한 줄.
7. **화면은 보이는 자리(메뉴·탭)만 그린다 — 새 메뉴·탭은 `VIEW_OF_KEY`·`_renderers()` 에**(뺄 자리는 `VIEW_EXEMPT` 에 이유와).
   표에 없으면 예외 없이 조용히 안 그려진다(`test_every_nav_page_has_a_renderer`). 다시 그리기는 직접 `_render_x()` 대신 `_invalidate("키")`.
   **날짜·시즌 같은 파이썬 객체를 담은 콤보는 `findData` 로 찾지 않는다 — `combo_index`**(같은 객체만 찾아 값이 같은 새 객체를 놓친다 · 가계부 날짜 칸이 두 번째부터 비었다 · 113).
   `_go_page` 는 없는 이름이면 아무것도 안 한다 — 테스트 안 이름은 `test_go_page_literals_in_tests_exist` 가 대조.
   대시보드·흐름 분석은 `_narrate_scope()` 캐시를 같이 쓴다(키: 목록 id·길이·맨 앞 — 제자리 수정은 안 잡힌다). 테스트는 `LAZY_RENDER = False`.
8. **스레드 → 화면 신호에 큰 데이터는 `Signal(object)`** — `list`·`dict` 선언은 PyQt6 에서 통째로 깊은 복사(1만 경기 4.5GB · 6초),
   PySide6 에선 int 키 dict 가 **빈 `{}`** 로 간다(73 M5). 메모리는 실제 경로(exe 프로세스)로 잰다. `test_loader_signals_pass_objects_without_copying`.
9. **창·대화상자 크기는 화면(배율·작업 표시줄 반영)에 맞춘다** — 새 대화상자는 부모를 주고 `fit_to_screen(dlg, w, h)`
   (메인 창 위 가운데 · 메인 창이 움직이면 따라감 · 내용 최소 높이가 657 넘으면 세로 스크롤 안에). 창은 `initial_window`·`_apply_plan`
   (최소 크기 → 저장 크기 순)·`_check_fits`·`_refit`. `tests/test_window_size.py` 가 흉내 낸 화면 5종에서 잰다.

## 작업 방식 (이 앱 고유분)

> 난이도별 작업 방식·TaskList·Git·문서 규칙은 전역 `~/.claude/CLAUDE.md`.

- **커밋 후 push 까지 자동으로 진행한다** (원격이 붙어 있으면). 이 프로젝트만의 관습이다.
- `.gitignore` 대상 중 이 앱 고유: **`.env`**(API 키) · **`.cache/`**(넥슨 응답 캐시).
- **CSV 로 내보내는 기능을 추가하면 `encoding="utf-8-sig"`** 를 쓴다 — Excel 이 BOM 없는
  UTF-8 을 못 알아본다. 닉네임·구단명·선수명이 전부 한글이라 **첫 사용에서 바로 깨진
  화면을 보게 된다.** (2026-08-15 전수 점검: 이 프로젝트 인코딩 위험 지점 0건 — 유지한다.)

---

## 규칙은 테스트로 (`tests/test_rules.py` — 2026-10-05)

계획 검토 때 검토자가 매번 눈으로 대조하던 규칙을 기계로 옮겼다 — 여기 있는 것은 **검토에서 다시 보지 않는다**.
`QComboBox` 직접 생성 · 대화상자 `fit_to_screen` · 글자 파일·`subprocess(text=True)` 의 `encoding=` · `Signal(list/dict)` ·
앱이 쓰는 모달이 화면 스모크 차단에 있는지 · **색은 `theme.py` 에서만** · **모든 SQL 의 실행 계획에 큰 표 `TEMP B-TREE` 없음** ·
**넥슨 시각 원문(UTC)은 `matchtime` 에서만 파싱**(63 — 테스트에 지어낸 원문을 쓸 땐 KST 로 뜻한 시각에서 **글자 그대로 9시간** 뺀다 ·
`config.MATCH_DATE_OFFSET_H` 로 빼면 오프셋 변이가 초록이 된다) · **화면 글 말투는 `docs/STYLE.md`**(2026-11-08 사용자 "말투가 너무 AI" —
합쇼체 · 줄표(—)로 문장 잇기 금지 · 문장 뒤 가운뎃점 금지 · 쉬운 말 · `test_ui_text_style` 이 해라체·금지어·가운뎃점·표기(오버롤·엘로·퍼센트·소문자 ovr/elo·`50 %` — 86 I3) 0 과 파일별 줄표 상한
`STYLE_DASH_MAX` 를 지킨다 — 줄이면 상한도 내린다).
- **GitHub 공개 글도 같은 말투로 씁니다**(2026-11-14 사용자 "깃허브 글도 AI 티 안 나게"). README와 CHANGELOG는 `tools/check_public_text.py` 가
  지킵니다(`test_public_text_style`, 위반 0, 줄표 상한 `DASH_MAX` 0). 릴리스 본문 틀은 `test_sha256_lines_and_notes` 가 `release_notes()` 결과를 잽니다.
  새로 쓰는 커밋 메시지, `docs/`, 이 파일도 합쇼체로 쓰고 줄표로 문장을 잇지 않습니다. 지난 커밋은 번호가 바뀌므로 고치지 않습니다. 범위 표는 `docs/STYLE.md` 머리에 있습니다.
- 규칙마다 **위반을 심은 가짜 소스를 잡는지** 같이 단언한다(빈 검사 방지). 새 규칙도 그 꼴로.
- SQL 은 파싱·수집 테스트를 그대로 돌리며 trace 로 모은다 — **SELECT 를 품은 함수가 한 번도 안 돌면 FAIL**(검사 밖이 생기지 않게).
  새 읽기 함수를 그 두 테스트가 안 부르면 `_drive_uncovered()` 에 한 줄.
- 예외는 표로만(`COLOR_ALLOW` · `SQL_SMALL_TABLES` · `SQL_TEMP_ALLOW`) — 줄마다 이유. 첫 실행에서 grep 이 놓친 색 13곳이
  나왔다(강화 등급 배지·축구장 선 → `theme.GRADE_BADGES`·`PITCH_LINE`, 값 그대로).

## 알려진 버그 — 해결 이력

2026-07-18 팀컬러 세션의 코드 리뷰 결과(전부 수정)는 `docs/LESSONS.md` 로 옮겼다.

## 나중에 (필요가 생기면 도입 — 지금은 과함)

개발 프로세스·인프라는 일부러 가볍게 뒀다(YAGNI). 아래는 **그 필요가 실제로
생겼을 때** 도입한다. ⚠️ 이건 프로세스 이야기지 **런타임 의존성 규칙이 아니다** —
라이브러리 추가는 그때그때 이득 대비 비용(exe 용량·빌드 실패 위험·기존 코드와의
스타일 충돌)으로 따로 판단한다.

| 항목 | 상태 / 도입 시점 |
|------|-----------------|
| **버전 체계 + changelog** | ✅ 도입됨(2026-10-02, v0.2.0) — 지인·모르는 사람에게 exe 를 주기로 해서 조건 충족. 버전은 `config.APP_VERSION` 한 곳(UA 에도 실린다), 올리면 `CHANGELOG.md` 에 받는 사람이 읽을 말로 한 절. 크래시 로그(`crashlog.py`)도 같은 이유로 같이 들어왔다. **번호 규칙(2026-10-04 사용자)**: `a.b.c` — a 큰 패치(구조가 바뀌어 새로 익혀야 함) · b 중간(새 기능·화면) · c 작은 수정(버그·문구). 올린 자리 아래는 **1로** 돌린다(1.4.2 → 2.1.1). 1.0.x 만 예외로 1.0.3 까지, 다음 기능 패치는 1.1.1. 앞으로의 버전별 계획은 `docs/ROADMAP.md` |
| **회귀 검증(파싱 골든)** | ✅ 도입됨 — `tests/fixtures/`(익명화한 실응답 4경기) + `test_parsing.py`·`test_analysis.py`. 네트워크 없이 `python tests/test_parsing.py`로 실행 |
| **SQLite 누적 저장** | ✅ 도입됨 — `store.py`. **API가 오래된 경기를 버린다**(2026-09-05 실측: `offset` 페이징으로 3,024경기·약 한 달까지만. 같은 시점 DB 는 7,859경기). 화면은 API가 아니라 이 DB를 본다. ⚠️ 여기 오래 *"최근 100경기만 준다"* 라고 적혀 있었다 — 100은 **한 번에 받는 개수 상한**이고, 그 정정(`d872ef5` · 07-18)이 문서까지 오지 않았다 |
| **PyInstaller exe 빌드** | ✅ 도입됨 — `피파전적관리.spec` → `dist/피파전적관리/`(**onedir**, 2026-10-02 onefile 에서 전환 — 프로세스가 하나라 창 찾기에 부트로더를 거를 필요가 없다), 배포는 README "빌드·배포"의 zip. 기본적으로 매 작업마다 빌드해 실행 확인하되, 게임 중 등 사용자가 스모크를 미루라고 하면 offscreen(`QT_QPA_PLATFORM=offscreen`)으로 위젯 생성·렌더 경로만 확인한다 |
