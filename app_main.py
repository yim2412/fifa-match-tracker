"""감독모드 전적 분석(예전 이름 피파 전적관리) — PySide6 앱.

첫 화면은 검색창 하나. 구단주명을 넣으면 왼쪽 메뉴 + 대시보드 화면으로 전환된다.


규칙·함정 (CLAUDE.md 파일 표에서 옮김 — 2026-10-07):
PySide6 UI — 랭킹 추이는 탭 셋(추이 · 메타 변화 · 점수 분포 — 2.3.1).
rank.db 정리는 `RankMaintWorker`(예약기 `RankCollectScheduler.maintain` — 켤 때 VACUUM 포함 · 1시간 확인마다 ·
끄는 길 `sync_ranker_pick_data` · 겹치면 끝난 뒤 한 번 · 수집과 겹치면 수집이 기다림).
검색 화면 → 왼쪽 메뉴(`NAV` 표) + 위쪽 바 + 메뉴별 페이지(대시보드 포함), 조회 워커 스레드(`MatchLoader`).
메뉴를 늘리려면 `NAV` 에 한 줄 — 한 메뉴 안의 구획은 `Tabs`(페이지 안 탭, 2.1.1 · 보던 탭은 `view/tab/<sid>`) ·
아직 빈 메뉴는 `config.HIDDEN_NAV_UNTIL_READY`(남아 있으면 `release.py` 가 멈춘다) · 1.x 메뉴 이름 복원은 `OLD_PAGE_NAMES`.
ELO 그래프(1.3.1)는 `EloLoader`(작업 스레드 — fifa.db `elo_history`·`elo_track` + rank.db 컷 읽기 전용)가 읽고 창은 `self._elo[ouid]` 로 그리기만 — 띄우는 곳은 `_on_loaded`(모든 열기)·로더 `elo_saved`·수집 회차 끝 셋, 요청 번호로 늦은 읽기를 버린다.
옛 동의자 다시 묻기는 `ask_notice_update_once`(창이 **보일 때** — 일반 실행·트레이 [열기]·두 번째 실행).
로더는 계정 확인 뒤 저장된 경기 읽기(`load_saved`)·랭킹·메타를 넥슨 조회와 **나란히** 돌리고, 켤 때 마지막 계정을 미리 읽어 둔다(`SavedPrefetch` — 화면엔 안 그림).
랭킹이 늦으면 `rank_ready` 로 카드만 뒤따른다
"""
from __future__ import annotations

import gc
import html
import sqlite3
import sys
import tempfile
import threading
import time
import weakref
from collections import Counter
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urlencode

from PySide6.QtCore import QEvent, QObject, QSettings, QStringListModel, Qt, QSize, QThread, QTimer, QUrl, Signal
import shiboken6
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QFontMetrics, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
    QTableWidget, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

import demo  # 표준 라이브러리만 — config 보다 먼저: --demo 면 임시 데이터 폴더·표지를 env 에(96 O2 · 판정은 그 뒤 config.DEMO 하나)
demo.prepare()
import autostart  # noqa: E402 — 위 준비가 config import 보다 먼저여야 한다(autostart → updatecheck → config)
import boostcollect
import cardcollect
import charts
import check_api
import config
import core_api as core
import crashlog
import images
import glossary
import matchtime
import methods
import notice
import gameguard
import ownerdist
import playerinfo
import rankcollect
import rankerpick
import rankerstats
import ranker
import seasons as sn
import specupcollect
import storage
import squadcmp
import store
import tactic_codes
import tactics
import teamcolor
import theme as T
import tradecollect
import trait_codes
import traitcollect
import tray
import updatecheck
from core_api import (
    MatchSummary, current_streak, longest_streaks, opponent_stats, parse_match,
    PeriodStat, period_stats, summarize,
)
from nexon_api import (
    ATTRIBUTION, KEY_INVALID_CODE, KEY_ISSUE_URL, NETWORK_CODE, QUOTA_CODE, SERVER_CODES, FCOnlineAPI,
    NexonAPIError,
    check_key, read_meta_on_disk,
)
from dashboard import DashboardInput, DashboardPage, ScoreParts
from widgets import (
    ICON_KEY_ROLE, NA, NAME_ROLE, Card, CenteredMax, ClickLabel, Collapsible, FitLabel, PairBox, FitTableWidget, DivisionBandDelegate, GradeBadgeDelegate, GradeStepDelegate, GridPickCombo, IconCell, IconCombo, NoScrollComboBox, NoScrollSpinBox,
    CalCell, CalendarGrid, PageTabs, PitchCard, PitchWidget, RankerCard, RowBorderDelegate, ShotMapWidget,
    Segmented, SortableItem, StatCard, StepBar, VersionCard, VScrollArea, WdlBar, WrapBar, ZoomBar, delta_item, sample_note, short_bp, price_bp, SpecCell, SpecupGrid,
    ROW_ROLE, CardListView, GoalTimeline, MatchCard, MatchCardList, Tag, VersusBar,
    RATE_SORTS, RateRow, RateRowList, ShotTypeRows, sort_rate_rows, MeterBar, ScorerList, ScorerRow, delta_color, BoldColumnDelegate, SPARK_ROLE, SparkDelegate,
    sample_text, tag_qss, wdl_text, wdl_rate_bar, win_rate_note, key_number_html, win_rate_text, formation_key, formation_pixmap,
    ChoiceChips, MetricCell, MetricRow, MetricRowList, chip_toggle, AvgBar, AvgBarList, pct_text, pill_radius, EmptyState,
    set_grade_holo, GradeBadge, BASIS_FETCHED, BASIS_NEXON, FindBar, basis_text, stamp, install_keyboard_aid,
)

PAGE_SIZE = config.MAX_MATCH_LIMIT  # API 가 한 번에 주는 최대치(100)
# 1.2.1 에서 몰수 판정을 종료 유형으로 바꿨다 — 업데이트한 사람이 "정상 종료 수가 왜 줄었나"를 여기서 본다.
FORFEIT_TIP = ("넥슨 경기 종료 유형으로 셉니다. 상대나 내가 나가서 끝난 경기입니다.\n"
               "내 쪽 기록이 '오류'로 남은 몰수패도 승률에서 패로 셉니다.")
# 2.9.1 에서 xG 를 격자 표로 바꿨다 — 지난 경기 값도 한꺼번에 바뀌므로 xG 를 보여 주는 자리에 같이 적는다(43 B[중]3)
XG_METHOD_NOTE = "xG는 넥슨이 주지 않는 추정치 · 2.9.1부터 실제 경기 슛으로 세운 표로 계산(지난 경기 값도 바뀜)"
# 새 경기 상세를 동시에 몇 개 받나. 2026-10-04 서비스 키 실측(250건씩): 6 → 초당 27~30건, 12 → 55,
# 24 → 97, 48 → 124(응답 상위 10% 가 235 → 427ms 로 늘어남). 처음 보는 계정 3천 경기가 113초 → 약 32초.
# 429(호출 한도)를 한 번이라도 받으면 그 검색은 THROTTLED 로 내린다 — 개발 단계 키는 초당 5건이다.
DETAIL_WORKERS = 24
DETAIL_WORKERS_THROTTLED = 2
# 창을 이보다 작게 못 줄인다 — 이 크기에서 글자가 잘리지 않는 것이 기준이다. 화면 반 분할(960)은 18열짜리
# 선수 지표 표가 의미가 없어 지원하지 않는다. ⚠ "1366x768 노트북에도 들어간다"고 적혀 있었지만 제목줄(약 31)과
# 작업 표시줄을 빼면 높이가 모자라 안 들어갔다 — FHD 150% 배율(논리 1280x720)도 같다(2026-10-04).
# 그래서 그런 화면에선 최대화로 열고 최소 높이만 MIN_HEIGHT_SMALL 로 낮춘다(페이지는 세로 스크롤이 된다).
MIN_WINDOW = (1280, 720)
DEFAULT_WINDOW = (1600, 900)  # 선수 지표 표가 스크롤 없이 다 들어차는 실측 크기 근사
MIN_HEIGHT_SMALL = 480  # 레이아웃 하한 434(실측) 위 여유 — 434~640 안에서 잘림 없음 테스트로 정함(434 도 통과)
# 창을 띄우기 전엔 실제 테두리 크기를 모른다 — 판정할 땐 이만큼 더해 보고, 띄운 뒤 실제 값으로 한 번 더 확인한다.
# 윈도우 11 의 제목줄 약 31 + 위아래 테두리, 좌우 테두리.
FRAME_ALLOWANCE = (16, 40)
# 넓은 화면(QHD 100%·125% · 4K 150% 등)의 기본 — 테두리까지 1920x1080(2026-10-26 사용자). 안쪽 크기로 정하면
# 흔한 QHD 125%(쓸 수 있는 높이 약 1114)에 제목줄까지 안 들어가 1600x900 으로 떨어진다. 판정은 해상도가 아니라
# 쓸 수 있는 넓이로(배율 반영) — 해상도로 정하면 배율 큰 화면에서 넘친다(1.0.3).
LARGE_WINDOW_OUTER = (1920, 1080)
LARGE_WINDOW = (LARGE_WINDOW_OUTER[0] - FRAME_ALLOWANCE[0], LARGE_WINDOW_OUTER[1] - FRAME_ALLOWANCE[1])
NARROW_SCREEN_MSG = ("화면 배율이 커서 일부가 잘릴 수 있습니다. 윈도우 디스플레이 설정에서 배율을 125% 이하로 "
                     "낮추면 전부 보입니다.")


class Tabs(NamedTuple):
    """메뉴 하나의 페이지 안 탭(2.1.1) — sid 는 보던 탭을 기억하는 설정 키(ASCII), tabs 는 ((탭 이름, 빌더 이름), …)."""
    sid: str
    tabs: tuple


class Top3Slot(NamedTuple):
    """[랭킹 추이 › 추이] 위 상위 랭커 카드 한 장(57 K7 · 67 R9)의 부품."""
    card: QWidget
    body: QLabel
    wdl: QWidget          # WdlBar(compact) — 표본 흐림은 property("weak"/"games")
    rate: QLabel
    emblem: QLabel
    pitch: QLabel


@dataclass(frozen=True)
class WindowPlan:
    size: tuple[int, int]      # 보통 상태 크기(최대화하면 풀었을 때 이 크기)
    maximized: bool
    min_size: tuple[int, int]
    narrow: bool               # 폭조차 MIN_WINDOW 가 안 됨 — 일부가 잘릴 수 있다고 한 번 알린다


def initial_window(avail_w: int, avail_h: int) -> WindowPlan:
    """쓸 수 있는 화면 크기(배율 반영 · 작업 표시줄 뺀 것)로 창을 어떻게 열지 정한다.
    모니터 해상도로 정하면 FHD 150% 노트북에서 1600x900 이 화면 밖으로 넘친다."""
    fw, fh = FRAME_ALLOWANCE
    if avail_w >= LARGE_WINDOW[0] + fw and avail_h >= LARGE_WINDOW[1] + fh:
        return WindowPlan(LARGE_WINDOW, False, MIN_WINDOW, False)
    if avail_w >= DEFAULT_WINDOW[0] + fw and avail_h >= DEFAULT_WINDOW[1] + fh:
        return WindowPlan(DEFAULT_WINDOW, False, MIN_WINDOW, False)
    if avail_w >= MIN_WINDOW[0] + fw and avail_h >= MIN_WINDOW[1] + fh:
        return WindowPlan(MIN_WINDOW, False, MIN_WINDOW, False)
    # 최대화로 연다. 최소 폭은 '최대화를 풀어도 테두리까지 화면에 들어가는' 폭으로 — 화면 폭 그대로(1280)면
    # FHD 150% 에서 최대화를 풀 때 테두리만큼 넘쳤다(실측 2px). 그 폭에서도 표가 안 잘리는지는 스모크가 잰다.
    min_w = min(MIN_WINDOW[0], avail_w - fw)
    min_h = min(MIN_HEIGHT_SMALL, avail_h - fh)
    size = (min_w, max(min_h, min(MIN_WINDOW[1], avail_h - fh)))
    return WindowPlan(size, True, (min_w, min_h), avail_w < MIN_WINDOW[0])


def fit_to_screen(widget: QWidget, w: int, h: int) -> None:
    """대화상자를 (w, h)로 열되 화면보다 크면 화면에 맞춘다 — 선수 카드 560x720 · 스쿼드 600x760 이
    FHD 150% 노트북(창 안쪽 높이 약 657)에서 아래가 잘렸다."""
    ref = _parent_ref(widget)
    screen = ((QApplication.screenAt(ref.center()) if ref is not None else None)
              or widget.screen() or QApplication.primaryScreen())
    if screen is None:
        widget.resize(w, h)
        return
    avail = screen.availableGeometry()
    fw, fh = FRAME_ALLOWANCE
    rw, rh = min(w, avail.width() - fw), min(h, avail.height() - fh)
    widget.resize(rw, rh)
    place_over_parent(widget)


def place_over_parent(widget: QWidget) -> None:
    """대화상자를 메인 창 위 가운데로 — Qt 에 맡기지 않고 직접(화면 밖으로 나가면 그 모니터 안으로).
    띄울 때(fit_to_screen)와 메인 창이 움직일 때(MainWindow.moveEvent) 부른다 — 메인 창만 다른 모니터로 옮겨져
    안내 창이 주 모니터(게임 중)에 홀로 남았다(2026-10-06 사용자 · 실제 윈도우 실측)."""
    ref = _parent_ref(widget)
    if ref is None:
        return
    screen = QApplication.screenAt(ref.center()) or widget.parentWidget().window().screen() \
        or QApplication.primaryScreen()
    if screen is None:
        return
    avail = screen.availableGeometry()
    fw, fh = FRAME_ALLOWANCE
    widget.setScreen(screen)
    x, y = dialog_origin((ref.x(), ref.y(), ref.width(), ref.height()),
                         (avail.x(), avail.y(), avail.width(), avail.height()),
                         widget.width() + fw, widget.height() + fh)
    widget.move(x, y)


def _parent_ref(widget: QWidget):
    """부모 창의 자리(테두리 포함) — 최소화돼 있으면 윈도우가 좌표를 화면 밖(-32000)으로 보내므로 돌아올 자리. 없으면 None."""
    parent = widget.parentWidget()
    win = parent.window() if parent is not None else None
    if win is None:
        return None
    ref = win.normalGeometry() if win.isMinimized() else win.frameGeometry()
    return ref if ref.isValid() and not ref.isEmpty() else None


def dialog_origin(ref: tuple, avail: tuple, fw: int, fh: int) -> tuple[int, int]:
    """테두리 포함 (fw, fh) 크기 대화상자의 왼쪽 위 — ref(메인 창) 가운데에 맞추고 avail(그 모니터) 안으로 민다."""
    rx, ry, rw, rh = ref
    ax, ay, aw, ah = avail
    x = rx + (rw - fw) // 2
    y = ry + (rh - fh) // 2
    x = max(ax, min(x, ax + aw - fw))
    y = max(ay, min(y, ay + ah - fh))
    return x, y


ETA_MIN_DONE = 30  # 이만큼 끝나기 전엔 남은 시간을 안 낸다 — 첫 몇 건은 연결 준비로 느려 크게 틀린다


def eta_text(done: int, total: int, elapsed: float) -> str:
    """" · 남음 약 N분" — 지금까지 실제로 걸린 시간으로만 낸다(상수 없음). 표본이 적거나 끝났으면 빈 글."""
    if done < ETA_MIN_DONE or done >= total or elapsed <= 0:
        return ""
    left = elapsed / done * (total - done)
    if left < 60:
        return f" · 남음 약 {max(int(round(left)), 1)}초"
    return f" · 남음 약 {int(round(left / 60))}분"


class _Slots:
    """동시에 도는 상세 요청 수의 상한 — 도중에 낮출 수 있다(스레드 수는 그대로, 남는 스레드는 기다린다)."""

    def __init__(self, limit: int):
        self.limit = limit
        self.active = 0
        self.peak = 0  # 테스트·측정용 — 실제로 동시에 돈 최대 수
        self._cond = threading.Condition()

    def __enter__(self):
        with self._cond:
            while self.active >= self.limit:
                self._cond.wait()
            self.active += 1
            self.peak = max(self.peak, self.active)

    def __exit__(self, *exc):
        with self._cond:
            self.active -= 1
            self._cond.notify_all()

    def shrink(self, limit: int) -> None:
        with self._cond:
            self.limit = min(self.limit, limit)


def load_saved(ouid: str, match_type: int, stop=None) -> tuple[list, list]:
    """DB 에 저장된 경기 — (최신순 [MatchSummary], 최신순 [detail]). 넥슨을 부르지 않는다.
    1만 경기 약 2초(대부분 JSON 해석)라 검색할 때 넥슨 조회와 나란히 돌리고, 켤 때 미리 읽는다.
    자기 DB 연결을 연다 — 어느 스레드에서 불러도 된다."""
    conn = store.open_db(config.DB_PATH)
    try:
        details = store.load_details(conn, ouid, match_type, stop=stop)
    finally:
        conn.close()
    matches = [m for m in (parse_match(d, ouid) for d in details) if m]
    matches.sort(key=lambda m: m.match_date or 0, reverse=True)
    return matches, details


class SavedPrefetch:
    """켤 때 마지막으로 검색한 계정의 저장된 경기를 뒤에서 미리 읽어 둔다 — 화면엔 아무것도 안 그린다.
    그 계정을 검색하면 DB 읽기(1만 경기 약 2초)를 건너뛴다. 한 번 쓰면 끝, 다른 계정이면 멈추고 버린다."""

    def __init__(self, ouid: str, match_type: int):
        self.ouid, self.match_type = ouid, match_type
        self._stop = False
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="prefetch")
        self._future = pool.submit(load_saved, ouid, match_type, lambda: self._stop)
        pool.shutdown(wait=False)

    def take(self, ouid: str, match_type: int):
        """같은 계정이면 그 Future(끝났으면 바로, 아니면 기다리면 된다), 아니면 멈추고 None."""
        if ouid == self.ouid and match_type == self.match_type and not self._stop:
            return self._future
        self.discard()
        return None

    def discard(self) -> None:
        self._stop = True  # 읽던 중이면 다음 행에서 멈춘다 — 창을 닫을 때 종료를 붙잡지 않게


def _mark_final_429() -> None:
    """오픈API 로더가 재시도 끝에 429 로 실패했다 — 그날 랭커 픽은 시작하지 않는다(store.api_budget 'openapi' 줄 · E13).
    재시도로 넘어간 초당 429(api.throttled)는 안 적는다 — 개발 단계 키의 큰 검색에서 늘 나 그날 랭커 픽이 꺼진다."""
    store.mark_final_429(datetime.now().date().isoformat())


# ── 지우는 중 걸쇠(57 K9) ─────────────────────────────────────────────
# [정보 › 저장 공간] 의 지우기가 도는 동안 지우는 저장소 이름이 들어 있다("all" = 전부). 모달이어도 이벤트 루프가 돌아 예약 틱·
# 끝난 로더의 다음 로더가 지우는 도중 새 로더를 띄웠다(2회차 S1) → 띄우는 자리마다 확인하는 대신 모든 작업 스레드의 바탕(Worker)
# 에서 start 를 막는다. 제자리로만 바꾼다(재할당 금지 — 다른 모듈이 이름으로 읽어도 같은 집합).
CLEARING: set[str] = set()
STORE_FIFA, STORE_CARDS, STORE_IMAGES, STORE_DETAILS, STORE_RANK = "fifa", "cards", "images", "details", "rank"
STORE_SQUADS = "squads"   # 같은 OVR 비교 자료(122) — squads.db
CLEARING_WAIT_MSG = "저장 공간을 지우는 중입니다. 끝난 뒤 다시 눌러 주세요."
BACKUP_BUSY_MSG = "백업을 만들거나 확인하는 중입니다. 끝난 뒤 다시 눌러 주세요."


def clearing_blocks(writes: frozenset) -> bool:
    """그 저장소들에 쓰는 작업을 지금 띄우면 안 되나 — 아무것도 안 쓰는 작업(writes 빔)은 늘 띄운다."""
    return bool(writes) and ("all" in CLEARING or bool(writes & CLEARING))


def read_exclude_switch() -> bool:
    """[표시한 판 빼고 보기] 스위치 값(settings.ini · 기본 꺼짐) — 읽지 못하면 꺼짐. 창과 트레이 한 줄(J10)이 같이 쓴다."""
    try:
        s = QSettings(str(config.SETTINGS_PATH), QSettings.Format.IniFormat)
        return str(s.value(config.EXCLUDE_SHOWN_KEY, "false")).lower() in ("true", "1")
    except Exception:
        return False


def value_money_text(score: float) -> str:
    """134 가성비 글자 — 반올림해 0이면 "0점"("+0점"·"-0점" 금지), 나머지는 부호를 붙인다("+12점" · "-7점")."""
    return "0점" if round(score) == 0 else f"{score:+,.0f}점"


def today_line(now: datetime | None = None) -> str | None:
    """트레이 메뉴 맨 위 "오늘 3승 1무 2패"(109 J10) — 메뉴를 열 때마다 fifa.db 를 읽기 전용으로 직접 센다(창·작업 스레드·요청 0).
    줄을 못 만들면(동의 전 · 지우는 중 · DB 없음 · 내 계정 없음 · 시간 초과 · 어떤 예외든) None.
    `clearing_blocks` 를 쓰지 않는다 - 빈 WRITES 면 거짓이라 걸쇠가 안 걸린다(W5). 연결은 finally 로 반드시 닫는다(안 닫으면 바꿔 끼우기가 busy)."""
    conn = None
    try:
        if not config.NOTICE_ACCEPTED:
            return None
        if STORE_FIFA in CLEARING or "all" in CLEARING:
            return None
        if not config.DB_PATH.exists():
            return None
        now = now if now is not None else datetime.now(timezone.utc)
        conn = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True, timeout=config.TODAY_LINE_TIMEOUT_S)
        conn.row_factory = sqlite3.Row
        t0 = time.monotonic()
        limit_s = config.TODAY_LINE_BUDGET_MS / 1000

        def _over() -> int:
            return 1 if time.monotonic() - t0 > limit_s else 0
        conn.set_progress_handler(_over, config.TODAY_LINE_PROGRESS_OPS)
        mine = store.trade_state(conn).get("my_ouid")
        if not mine or conn.execute("SELECT 1 FROM accounts WHERE ouid = ?", (mine,)).fetchone() is None:
            return None
        day = matchtime.today(now)
        lo = matchtime.raw_bound(datetime.combine(day, datetime.min.time()))
        hi = matchtime.raw_bound(datetime.combine(day + timedelta(days=1), datetime.min.time()))
        details = store.today_payloads(conn, mine, config.DEFAULT_MATCH_TYPE, lo, hi)
        marks: frozenset = frozenset()
        if read_exclude_switch():
            try:
                marks = frozenset(store.load_notes(conn).marks)
            except Exception:
                marks = frozenset()   # notes 표가 없는 옛 DB(읽기 전용 연결은 스키마를 안 올린다)
        w, d, l = core.today_wdl(details, mine, exclude=marks, now=now)
        return f"오늘 {w}승 {d}무 {l}패" if w + d + l else "오늘 경기 없음"
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


class Worker(QThread):
    """앱의 모든 작업 스레드 바탕 — WRITES(쓰는 저장소)가 지우는 중이면 start 를 하지 않는다(blocked 가 선다 · 신호 없음).
    띄운 스레드는 LIVE 에 남아(약한 참조) 지우기가 손 목록 없이 도는 것 전부를 멈추고 기다린다(test_rules 가 새 QThread 를 잡는다)."""

    WRITES: frozenset = frozenset()
    LIVE: "weakref.WeakSet" = None   # 아래에서 채운다(클래스 몸체에서 weakref 를 안 부르려고)
    blocked = False

    def start(self, *args) -> None:
        if clearing_blocks(self.WRITES):
            self.blocked = True
            return
        Worker.LIVE.add(self)
        super().start(*args)

    def request_stop(self) -> None:
        """멈춤 요청만 — 로더마다 이름이 달라(cancel · requestInterruption) 한 자리에서 고른다. 멈춤이 없는 것(GET 한 번)은 끝나기를 기다린다."""
        stop = getattr(self, "cancel", None)
        if callable(stop):
            stop()
        else:
            self.requestInterruption()


Worker.LIVE = weakref.WeakSet()


def running_writers(stores: set[str]) -> list[Worker]:
    """그 저장소("all" = 전부)에 쓰는, 지금 도는 작업 — 지우기 전에 멈추고 기다릴 대상."""
    out = []
    for t in list(Worker.LIVE):
        try:
            alive = t.isRunning()
        except RuntimeError:   # C++ 쪽이 이미 지워졌다
            continue
        if alive and t.WRITES and ("all" in stores or t.WRITES & stores):
            out.append(t)
    return out


# 96 W2 — 받지 못한 경기의 이유(키) → (무슨 일, 할 일). detail_retry 에 남는 셋은 store.RETRY_* 와 같은 이름.
# 할 일은 이유마다 다음 검색이 이어 받는지에 따라 다르다(ROADMAP 96 "W2 이유별" 표)
MISSED_QUOTA, MISSED_SERVER, MISSED_GAVE_UP, MISSED_UNREADABLE = "quota", "server", "gave_up", "unreadable"
MISSED_TEXT = {
    MISSED_QUOTA: ("호출 한도에 닿았습니다.", "내일 다시 검색하면 이어 받습니다."),
    MISSED_SERVER: ("중앙 서버와 넥슨 모두 응답이 없었습니다.", "잠시 뒤 다시 검색하면 이어 받습니다."),
    store.RETRY_NETWORK: ("넥슨 응답을 받지 못했습니다.", "다음 검색 때 다시 받습니다."),
    store.RETRY_ERROR: ("넥슨이 오류로 답했습니다.", "다음 검색 때 다시 받습니다."),
    store.RETRY_FORMAT: ("넥슨 응답의 형식이 맞지 않았습니다.", "다음 검색 때 다시 받습니다."),
    MISSED_GAVE_UP: (f"{config.DETAIL_RETRY_MAX}번 시도했지만 받지 못했습니다.", "넥슨이 계속 오류를 내서 더 묻지 않습니다."),
    MISSED_UNREADABLE: ("저장은 됐지만 내 경기로 읽지 못했습니다.", "화면에는 나오지 않습니다."),
}


@dataclass
class SearchOutcome:
    """검색 하나가 끝난 모양(96 W2) — 끝나는 길(성공·한도·실패·키 거절·취소) 모두 MatchLoader.outcome 으로 하나씩.
    stop: "" 끝까지 · "quota" · "server" · "failed" · "key" · "cancel"."""
    listed: int = 0                 # 넥슨 목록에서 본 경기 수
    saved: int = 0                  # 새로 저장한 수
    missed: dict | None = None      # 이유 → 못 받은 경기 수
    stop: str = "cancel"

    def __post_init__(self):
        if self.missed is None:
            self.missed = {}

    @property
    def missed_total(self) -> int:
        return sum(self.missed.values())


def missed_tip(outcome: SearchOutcome) -> str:
    """상태 줄 칸의 말풍선 — 이유마다 한 줄(무슨 일 · 할 일)."""
    lines = []
    for key, (what, todo) in MISSED_TEXT.items():
        n = outcome.missed.get(key, 0)
        if n:
            lines.append(f"{n:,}경기: {what} {todo}")
    return "\n".join(lines)


class MatchLoader(Worker):
    """API 호출은 전부 여기서 — UI 스레드가 멈추지 않게."""
    WRITES = frozenset({STORE_FIFA, STORE_DETAILS, STORE_IMAGES})   # 경기 저장 · 상세 캐시 · 등급 배지

    progress = Signal(int, int, str)
    # [MatchSummary], [원본 detail], ouid, basic, spId→이름, 포지션코드→이름,
    # 새로 저장된 수, 이번에 API 로 받은 수, RankerInfo|None(넥슨 데이터센터 랭킹),
    # 등급이름(감독모드 최고 등급), is_champion(챔피언스 이상인지), 등급 배지 로컬 경로,
    # seasonId→{className,seasonImg}, divisionId→등급이름(등급 추이 그래프용)
    # 컨테이너는 list/dict 가 아니라 object 로 선언한다 — list/dict 면 PyQt 가 1만 경기 기록(중첩 dict)을
    # Qt 형식으로 통째로 깊은 복사했다 되돌려, 직접 읽으면 786MB 인 것이 앱에선 2.7~4.5GB 까지 올랐고
    # 로더가 끝난 뒤 화면까지 약 6초 걸렸다(2026-10-02 실측). object 는 참조만 넘긴다.
    finished_ok = Signal(object, object, str, object, object, object, int, int, object,
                             str, bool, str, object, object)
    failed = Signal(str)
    key_invalid = Signal(str)  # 넥슨이 키를 거절했다 — 키 입력 창으로 보낸다
    quota_hit = Signal(str)    # 호출 한도(429) — 저장 없이 멈췄다. 서비스 단계 키로 바꾸게 한다
    rank_ready = Signal(str, object)  # finished_ok 때 랭킹이 아직이었으면 뒤따라 — ouid, RankerInfo|None
    # 역대 최고 등급(user/maxdivision) — ouid, dict|{}(그 종류 기록 없음)|None(실패). finished_ok 뒤에 보내지만
    # 순서에 기대지 않는다: 화면이 ouid 별로 담아서, 먼저 와도 _on_loaded 가 그 계정을 그릴 때 보인다(7단계 변이로 확인)
    max_division_ready = Signal(str, object)
    # 이번 검색의 ELO 를 새 줄로 적었다(1.3.1) — 랭킹이 finished_ok 보다 늦게 와도 ELO 그래프가 이번 점을 넣게
    elo_saved = Signal(str)
    # 76 U14 — 받는 중간 결과(최신순 [MatchSummary], [원본 detail], ouid). 저장된 경기가 하나도 없는 계정만 —
    # 저장분이 있으면 최신 몇 판과 옛 기록 사이에 구멍이 생겨 "최근 N판"이 실제와 달라진다. 구단주 비교만 켠다
    partial = Signal(object, object, str)
    # 109 M1 — 내 메모(store.Notes)를 경기 목록과 같이 넘긴다. finished_ok 바로 앞에 온다(화면이 그리기 전에 표시 묶음을 받게).
    # 화면 스레드는 fifa.db 를 읽지 않는다 — 처음 열 때·메모리를 내려놓았다 다시 열 때(offline 로더)도 같은 길
    notes_ready = Signal(object)
    # 96 W2 — 넥슨에 물은 검색이 끝날 때마다 한 번(SearchOutcome) · 저장본만 읽는 길(offline)은 안 보낸다
    outcome = Signal(object)

    def __init__(self, api: FCOnlineAPI, nickname: str, match_type: int, prev=None,
                 offline_ouid: str | None = None, prefetch: SavedPrefetch | None = None,
                 record_elo: bool = False, want_max_division: bool = False, emit_partial: bool = False,
                 track_missed: bool = False, auto: bool = False, rank: bool = True, known_ouid: str | None = None):
        """prev: 화면이 이미 가진 (ouid, matches, details) — 같은 계정이면 새 경기만 DB 에서 읽는다.
        목록은 읽기만 하고 고치지 않는다(UI 스레드가 쓰고 있다).
        offline_ouid: 넥슨에 묻지 않고 DB 에 저장된 것만 읽는다 — 켤 때 마지막 계정을 바로 보여 줄 때.
        prefetch: 켤 때 미리 읽어 둔 저장 경기 — 같은 계정이면 DB 를 다시 안 읽는다.
        record_elo: 받은 ELO 를 fifa.db elo_history 에 — 메인 검색만. 구단주 비교도 같은 클래스라
        기본은 꺼 둔다(비교 상대의 이력을 쌓지 않는다).
        track_missed: 상세를 못 받은 경기를 detail_retry 에 남기고 다음 검색에서 다시 묻는다(96 W2) — 메인 검색만.
        auto: 앱이 스스로 띄운 로더(켤 때 · 다시 읽기 — 108 C). 게임 중이면 메타를 넥슨에 묻지 않고 디스크 캐시로(_meta).
        사용자가 누른 검색은 False — 게임 중에도 지금처럼 받는다(84 G3 "사용자가 누른 것은 그대로").
        rank: 넥슨 홈페이지 순위를 묻나 — 켤 때 확인만 False(홈페이지 0 · U5).
        known_ouid: 이미 아는 ouid(경기 상세의 상대 · 110 R3). 닉네임으로 ouid 를 묻는 get_ouid 한 번만 건너뛴다. 나머지는 같은 길이라
        닉네임을 바꾼 상대도 찾고 요청은 늘지 않는다."""
        super().__init__()
        self._known_ouid = known_ouid
        self.auto = auto
        self._rank_on = rank
        self.startup = False          # 창이 켤 때 확인으로 띄웠다 — 게임이 켜지면 이 로더만 멈춘다(pause_startup_check)
        self.game_cancelled = False   # 게임 때문에 멈췄다 — finished 에서 남은 확인으로 되돌린다
        self.last_outcome: SearchOutcome | None = None   # outcome 신호와 같은 값 — finished 에서 끝난 모양을 본다
        self._track_missed = track_missed
        self._failures: dict[str, str] = {}   # match_id → 이유(store.RETRY_*) — 상세 스레드들이 채운다
        self._fail_lock = threading.Lock()
        self._record_elo = record_elo
        self._want_max_division = want_max_division  # 메인 검색만 — 구단주 비교 로더는 안 부른다
        self._emit_partial = emit_partial
        self._tail: ThreadPoolExecutor | None = None  # 상세 받기가 끝난 뒤 maxdivision 한 건
        self._api = api
        self._nickname = nickname
        self._match_type = match_type
        self._prev = prev
        self._offline_ouid = offline_ouid
        self._prefetch = prefetch
        self._cancel = False
        self._quota_hit = False
        # 중앙 서버도 직접도 응답을 못 줬다(nexon_api.SERVER_CODES) — 한도처럼 저장 없이 멈추되 키 창·랭커 픽 끄기는 안 한다
        self._server_fail = False
        self._pool: ThreadPoolExecutor | None = None
        self._side: ThreadPoolExecutor | None = None  # 넥슨 조회와 나란히 도는 DB 읽기·랭킹·메타
        self._slots = _Slots(DETAIL_WORKERS)
        self._throttled_base = 0  # 상세를 받기 직전에 잰다(run) — DB 만 읽는 경로에선 API 를 건드리지 않는다

    def cancel(self) -> None:
        """즉시 취소 — 대기 중인 상세 요청을 버리고 진행 중인 것만 끝낸다.

        pool 을 그냥 두면 제출된 수천 건이 다 끝날 때까지 기다려서, 창을
        닫아도 워커가 안 죽고 프로세스가 좀비로 남았다(onefile exe 라 부트로더
        까지 함께 남는다).
        """
        self._cancel = True
        for pool in (self._pool, self._side, self._tail):
            if pool is not None:
                pool.shutdown(wait=False, cancel_futures=True)
        if self._prefetch is not None:
            self._prefetch.discard()

    def _new_match_ids(self, ouid: str, known) -> list[str]:
        """새로 저장할 매치 id 를 모은다.

        API 는 한 번에 최대 100개만 준다. 최신순으로 오므로, 한 페이지가
        전부 이미 DB 에 있으면 그 뒤는 볼 필요가 없다 — 새 경기는 늘 맨 앞이다.
        이 덕에 이미 받아 둔 계정은 3천 개를 다시 훑지 않고 첫 페이지에서 끝난다
        (12초 → 0.4초). 처음 보는 계정만 전량을 받는다.
        """
        ids: list[str] = []
        offset = 0
        while not self._cancel:
            chunk = self._api.get_match_ids(ouid, self._match_type,
                                            offset, PAGE_SIZE)
            if not chunk:
                break
            ids.extend(chunk)
            self.progress.emit(0, 0, f"경기 목록 확인 중… {len(ids)}경기")
            if all(i in known for i in chunk):  # 이 페이지가 전부 이미 있음
                break
            if len(chunk) < PAGE_SIZE:           # 마지막 페이지
                break
            offset += PAGE_SIZE
        return ids

    def _emit_notes(self) -> None:
        """fifa.db notes 표를 읽어 넘긴다 — 못 읽으면(잠김 등) 안 보내고 화면이 쥔 값을 그대로 둔다."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                notes = store.load_notes(conn)
            finally:
                conn.close()
        except (sqlite3.Error, OSError):
            return
        self.notes_ready.emit(notes)

    def _run_offline(self) -> None:
        """DB 만 — 넥슨 API·웹을 부르지 않는다(메타는 디스크 캐시가 있으면 그걸로). 순위는 비워 두고,
        뒤이은 새 경기 확인(정상 검색)이 채운다."""
        ouid = self._offline_ouid
        self.progress.emit(0, 0, "저장된 전적 불러오는 중…")
        matches, details = load_saved(ouid, self._match_type, lambda: self._cancel)
        if not details or self._cancel:
            return  # 보여 줄 게 없으면 검색 화면 그대로
        grade_name, is_champion, badge_path, division_names = self._current_grade(details, ouid)
        names = self._safe_meta("spid", "id", "name")
        positions = self._safe_meta("spposition", "spposition", "desc")
        seasons = self._safe_meta_raw("seasonid", "seasonId")
        self._emit_notes()
        self.finished_ok.emit(matches, details, ouid, {"nickname": self._nickname}, names,
                              positions, 0, 0, None, grade_name, is_champion, badge_path,
                              seasons, division_names)

    def run(self) -> None:
        if self._offline_ouid:
            try:
                self._run_offline()
            except Exception as e:
                self.failed.emit(f"저장된 전적을 읽지 못했습니다: {e}")
            return
        out = SearchOutcome()
        try:
            self._run_search(out)
        finally:
            self.last_outcome = out
            self.outcome.emit(out)

    def _run_search(self, out: SearchOutcome) -> None:
        try:
            self.progress.emit(0, 0, f"'{self._nickname}' 계정 조회 중…")
            ouid = self._known_ouid or self._api.get_ouid(self._nickname)
            # 넥슨 조회(기본 정보·새 경기)를 기다리는 동안 나머지를 나란히 — 차례로 돌 때 1만 경기 검색이
            # 5.3초였고 그중 DB 읽기 1.9초·랭킹 1.0초가 서로를 기다릴 이유가 없었다(2026-10-04 실측).
            # 저장된 경기의 바탕: 화면이 가진 목록(같은 계정 재검색) > 켤 때 미리 읽은 것 > 지금 DB 에서.
            # 바탕을 읽은 뒤 저장된 경기는 아래에서 id 대조로 채운다 — 바탕이 언제 읽혔든 빠지는 경기가 없다.
            self._side = ThreadPoolExecutor(max_workers=3, thread_name_prefix="loader-side")
            if self._prev and self._prev[0] == ouid:
                base_f = None
            else:
                base_f = self._prefetch.take(ouid, self._match_type) if self._prefetch else None
                if base_f is None:
                    base_f = self._side.submit(load_saved, ouid, self._match_type, lambda: self._cancel)
            rank_f = self._side.submit(self._safe_rank) if self._rank_on else None
            if self._record_elo and rank_f is not None:
                # 받는 즉시 로더 쪽에서 적는다 — 화면(_on_rank_ready)은 그사이 다른 계정을 열면 늦게 온 값을 버린다
                rank_f.add_done_callback(lambda f, o=ouid: self._save_elo(o, f))
            meta_f = self._side.submit(lambda: (self._safe_meta("spid", "id", "name"),
                                                self._safe_meta("spposition", "spposition", "desc"),
                                                self._safe_meta_raw("seasonid", "seasonId")))
            self._side.shutdown(wait=False)  # 더 넣지 않는다 — 끝난 스레드는 알아서 내려간다
            basic = self._api.get_user_basic(ouid)

            conn = store.open_db(config.DB_PATH)  # DB 는 스레드마다 따로 연다
            try:
                store.upsert_account(conn, ouid, basic.get("nickname") or self._nickname)

                # 이미 가진 경기는 목록 확인도, 상세 조회도 다시 하지 않는다.
                known = store.known_ids(conn, ouid, self._match_type)
                # 지난 검색에서 못 받은 경기(96 W2) — 다시 물을 것은 맨 앞에, 포기한 것은 아는 경기로(안 그러면 첫 쪽에 있을 때
                # "다 아는 쪽" 판정이 영영 거짓이라 매번 전부 훑는다)
                retry = store.load_detail_retry(conn, ouid, self._match_type) if self._track_missed else {}
                gave_up = {i for i, (_r, t) in retry.items() if t >= config.DETAIL_RETRY_MAX}
                again = [i for i in retry if i not in gave_up and i not in known]
                seen = known | set(retry)   # 다시 물을 것도 목록 넘기기에선 아는 경기 — 이미 todo 맨 앞에 있다
                ids = self._new_match_ids(ouid, seen)
                if self._cancel:
                    return
                got = len(ids)
                out.listed = got
                todo = again + [i for i in ids if i not in seen]

                fresh: list[dict] = []
                fresh_m: list[MatchSummary] = []   # partial 용 — 받은 순서(= 최신순, pool.map 은 순서를 지킨다)
                partial_on = self._emit_partial and not known
                done = 0
                if todo:
                    # 이 검색 전까지의 429 수 — API 객체는 앱이 켜져 있는 동안 계속 세므로, 지난 검색의 429 로
                    # 이번 검색까지 내리지 않게 이것과 비교한다
                    self._throttled_base = getattr(self._api, "throttled", 0)
                    self._pool = ThreadPoolExecutor(max_workers=DETAIL_WORKERS)
                    started = time.monotonic()
                    try:
                        for detail in self._pool.map(self._safe_detail, todo):
                            if self._cancel:
                                return
                            if self._quota_hit or self._server_fail:
                                break
                            done += 1
                            self.progress.emit(done, len(todo),
                                               f"새 경기 받는 중… {done:,}/{len(todo):,}"
                                               + eta_text(done, len(todo), time.monotonic() - started))
                            if detail is not None:
                                fresh.append(detail)
                                if partial_on:
                                    m = parse_match(detail, ouid)
                                    if m is not None:
                                        fresh_m.append(m)
                            if partial_on and done % config.COMPARE_PARTIAL_EVERY == 0 and done < len(todo):
                                self.partial.emit(list(fresh_m), list(fresh), ouid)   # 사본 — 이 스레드가 계속 붙인다
                    except (RuntimeError, CancelledError):
                        return  # cancel()이 pool 을 내려 map 이 끊긴 경우
                    finally:
                        self._pool.shutdown(wait=False, cancel_futures=True)
                        self._pool = None
                if self._quota_hit or self._server_fail:
                    # 저장하지 않으니 다음 검색이 목록부터 다시 본다 — 이 회차의 개별 실패는 tries 에 안 센다
                    out.stop = "quota" if self._quota_hit else "server"
                    out.missed = {MISSED_QUOTA if self._quota_hit else MISSED_SERVER: len(todo)}
                if self._quota_hit:
                    _mark_final_429()  # 재시도 끝의 429 — 그날 랭커 픽은 시작하지 않는다(내 검색이 먼저 · E13)
                    # 듬성듬성한 결과를 DB 에 넣으면 그 구멍은 영영 안 메워진다 — 다음 검색의
                    # _new_match_ids 는 첫 페이지가 다 아는 경기면 멈추기 때문이다. 대신 받은
                    # 상세는 이미 디스크 캐시에 있어(get_match_detail) 다시 검색하면 거기서 읽고
                    # 나머지만 API 로 받는다 — 이어 받기가 따로 필요 없다.
                    self.quota_hit.emit(
                        f"넥슨 조회 한도에 닿아 받기를 멈췄습니다({done}/{len(todo)}경기). "
                        "받은 경기는 남아 있어 다시 검색하면 나머지만 받습니다.\n\n"
                        "개발 단계 키는 하루 1,000건까지라 처음 검색(수천 건)을 끝내지 못합니다. "
                        "넥슨 오픈API에서 애플리케이션을 '서비스 단계'로 등록하고 새 키를 넣어 주세요.")
                    return
                if self._server_fail:
                    # 한도와 같은 이유로 저장하지 않는다(듬성듬성한 결과는 안 메워진다) — 서버 사정이라 키 창은 안 띄운다
                    self.failed.emit(
                        f"중앙 서버와 넥슨 모두 답하지 않아 받기를 멈췄습니다({done}/{len(todo)}경기). "
                        "받은 경기는 남아 있어 다시 검색하면 나머지만 받습니다.")
                    return
                new = store.save_matches(conn, fresh)
                out.saved = new
                if self._track_missed:
                    self._note_missed(conn, ouid, fresh, out)
                # DB 에 들어간 경기의 디스크 캐시는 지운다 — DB 가 정본이고, 캐시는 한도에 걸려
                # 아직 DB 에 못 넣은 경기를 이어 받을 때만 필요하다(2026-10-02: 2만 개·407MB 중복)
                self._api.forget_details([d.get("matchId") for d in fresh])
                # 상세 받기가 다 끝난 뒤에 — 그 중에 부르면 이 요청의 429 가 api.throttled 를 올려 같은 검색의
                # 상세 슬롯을 줄인다(_safe_detail)
                maxdiv_f = self._start_max_division(ouid)

                self.progress.emit(0, 0, "저장된 전적 불러오는 중…")
                if base_f is None:
                    # 같은 계정 다시 검색 — 화면이 이미 가진 것은 다시 읽지 않는다(재검색 3.6초 → 거의 0)
                    base_matches, base_details = self._prev[1], self._prev[2]
                else:
                    base_matches, base_details = base_f.result()  # 아직이면 여기서 기다린다
                if self._cancel:
                    return
                # 바탕에 없는데 DB 에 있는 것 전부 — 방금 저장한 새 경기, 바탕을 읽은 뒤 다른 프로세스(check_api 등)가 넣은 경기,
                # 한도에 걸렸다 이어 받은 옛 경기. id 로 대조한다(시각으로 자르면 이어 받은 옛 경기를 빠뜨린다).
                have = {d.get("matchId") for d in base_details}
                missing = [i for i in store.known_ids(conn, ouid, self._match_type) if i not in have]
                new_details = store.load_details_by_ids(conn, missing)
                details = store.merge_details(base_details, new_details)
            finally:
                conn.close()

            # 넥슨 데이터센터의 감독모드 랭킹(순위·구단가치·ELO). 오픈API 엔 없는 값이라 받는다(위에서
            # 나란히 시작). 아직이면 기다리지 않고 먼저 그린다 — 미리 읽은 계정이면 검색 2.0초 중 1.1초가
            # 이 기다림이었다(2026-10-04 실측). 쓰는 곳은 랭커 카드뿐이라 오면 rank_ready 로 카드만 다시.
            # 실패해도 전적 조회는 살린다.
            rank = rank_f.result() if rank_f is not None and rank_f.done() else None
            rank_pending = rank_f is not None and rank is None and not rank_f.done()
            grade_name, is_champion, badge_path, division_names = \
                self._current_grade(details, ouid)

            if not details:
                out.stop = ""
                self._emit_notes()
                self.finished_ok.emit([], [], ouid, basic, {}, {}, 0, got,
                                      rank, grade_name, is_champion, badge_path,
                                      {}, division_names)
                self._send_max_division(maxdiv_f, ouid)
                return

            have_m = {m.match_id for m in base_matches}
            matches = list(base_matches) + [
                m for m in (parse_match(d, ouid) for d in new_details) if m and m.match_id not in have_m]
            matches.sort(key=lambda m: m.match_date or 0, reverse=True)

            self.progress.emit(0, 0, "선수 정보 조회 중…")
            names, positions, seasons = meta_f.result()

            out.stop = ""
            self._emit_notes()
            self.finished_ok.emit(matches, details, ouid, basic, names,
                                  positions, new, got, rank, grade_name,
                                  is_champion, badge_path, seasons, division_names)
            self._send_max_division(maxdiv_f, ouid)
            if rank_pending:
                # 여기서 기다리지 않는다 — 스레드가 살아 있으면 그동안 새 검색이 막힌다(_api_search 의 isRunning).
                # 끝나면 그 스레드에서 신호만 보낸다(받는 쪽은 UI 스레드로 줄 세워진다).
                rank_f.add_done_callback(
                    lambda f, o=ouid: None if self._cancel else self.rank_ready.emit(o, f.result()))

        except NexonAPIError as e:
            if e.code == QUOTA_CODE or e.status == 429:
                _mark_final_429()
            if e.code == KEY_INVALID_CODE:
                out.stop = "key"
                self.key_invalid.emit(e.message)
            else:
                out.stop = "quota" if e.code == QUOTA_CODE else "failed"
                self.failed.emit(e.message)
        except CancelledError:
            return  # cancel()이 나란히 돌던 일을 내렸다 — 창을 닫는 중이라 알릴 곳이 없다
        except Exception as e:
            out.stop = "failed"
            self.failed.emit(f"예기치 못한 오류: {e}")

    def _note_missed(self, conn, ouid: str, fresh: list[dict], out: SearchOutcome) -> None:
        """저장 뒤 — 못 받은 것은 tries 를 올리고, 이유별 수를 out 에(96 W2). 받은 것은 아래 load_detail_retry 가
        matches 와 대조해 지운다(따로 지우는 줄을 두면 변이가 못 잡는 겹친 장치가 된다)."""
        with self._fail_lock:
            failures = dict(self._failures)
        store.record_detail_failures(conn, ouid, self._match_type, failures, datetime.now().date().isoformat())
        missed: Counter = Counter()
        for mid, (reason, tries) in store.load_detail_retry(conn, ouid, self._match_type).items():
            if tries >= config.DETAIL_RETRY_MAX:
                missed[MISSED_GAVE_UP] += 1
            elif mid in failures:
                missed[reason] += 1
        unreadable = sum(1 for d in fresh if parse_match(d, ouid) is None)
        if unreadable:
            missed[MISSED_UNREADABLE] = unreadable
        out.missed = dict(missed)

    def _fail(self, match_id: str, reason: str) -> None:
        with self._fail_lock:
            self._failures[match_id] = reason

    def _start_max_division(self, ouid: str):
        """역대 최고 등급 요청을 따로 한 스레드에서 시작 — 꺼져 있으면 None."""
        if not self._want_max_division or self._cancel:
            return None
        self._tail = ThreadPoolExecutor(max_workers=1, thread_name_prefix="loader-maxdiv")
        fut = self._tail.submit(self._safe_max_division, ouid)
        self._tail.shutdown(wait=False)
        return fut

    def _safe_max_division(self, ouid: str):
        """감독모드 줄 하나 → {"division", "date", "at"}. 그 종류 줄이 없으면 {} · 실패면 None(검색은 안 죽인다).
        at 은 achievementDate 전체(초까지) — 슈챔 달성 기록이 목록의 진입 시각과 ±60초로 대조한다."""
        try:
            rows = self._api.get_max_division(ouid)
        except Exception:
            return None
        row = next((r for r in rows if isinstance(r, dict)
                    and r.get("matchType") == config.DEFAULT_MATCH_TYPE), None)
        if row is None or row.get("division") is None:
            return {}
        # KST 로 바꿔 담는다 — 넥슨 원문은 경기 시각과 같은 UTC 라, 경기(KST)와 ±60초 대조가 원문으로는 한 번도 안 맞는다
        at = matchtime.parse(row.get("achievementDate"))
        return {"division": row.get("division"), "date": f"{at:%Y-%m-%d}" if at else "",
                "at": at.isoformat() if at else ""}

    def _send_max_division(self, fut, ouid: str) -> None:
        """끝났으면 지금, 아니면 끝나는 스레드에서. 여기서 기다리지 않는다(스레드가 살아 있으면 새 검색이 막힌다)."""
        if fut is None:
            return
        send = lambda f: None if self._cancel or f.cancelled() else \
            self.max_division_ready.emit(ouid, f.result())  # noqa: E731
        if fut.done():
            send(fut)
        else:
            fut.add_done_callback(send)

    def _safe_detail(self, match_id: str):
        """한 경기가 실패해도 전체 조회를 죽이지 않는다."""
        if self._cancel or self._quota_hit or self._server_fail:
            return None
        try:
            with self._slots:
                if self._cancel or self._quota_hit or self._server_fail:  # 자리를 기다리는 사이 멈췄을 수 있다
                    return None
                try:
                    return self._api.get_match_detail(match_id)
                finally:
                    if getattr(self._api, "throttled", 0) > self._throttled_base:
                        self._slots.shrink(DETAIL_WORKERS_THROTTLED)
        except NexonAPIError as e:
            # 재시도(_get)까지 거친 429 — 개발 단계 키(초당 5·하루 1,000건)일 때 난다
            if e.code == QUOTA_CODE:
                self._quota_hit = True
            elif e.code in SERVER_CODES:
                self._server_fail = True
            else:
                # 네트워크·404/400/500·상세 중 키 거절 — 나머지는 저장되니 남겨 두지 않으면 영영 안 받는다(96 W2)
                self._fail(match_id, store.RETRY_NETWORK if e.code == NETWORK_CODE else store.RETRY_ERROR)
            return None
        except ValueError:
            # 200 인데 JSON 이 아니다(_get_direct 의 res.json) — 전엔 여기서 올라가 pool.map 이 검색 전체를 죽였다
            self._fail(match_id, store.RETRY_FORMAT)
            return None

    def _meta(self, name: str) -> list[dict]:
        """메타를 읽는 한 곳 — 앱이 스스로 띄운 로더(auto)는 게임 중이면 넥슨에 묻지 않고 디스크 캐시를 날짜와 무관하게
        (없으면 빈 목록 = 이름 대신 코드 · 108 3회차 S1). 판정은 읽는 그 순간에 — 로더가 도는 사이 게임이 켜질 수 있다.
        get_meta 의 주간 캐시(_meta_read)는 갱신일 전 파일을 None 으로 줘 그걸로는 못 막는다."""
        if self.auto and game_paused():
            return read_meta_on_disk(config.CACHE_DIR, name) or []
        return self._api.get_meta(name)

    def _safe_meta(self, name: str, key: str, val: str) -> dict:
        """메타를 못 받아도 전적은 보여준다 — 이름 대신 코드가 뜰 뿐."""
        try:
            return {m[key]: m[val] for m in self._meta(name)
                    if key in m and val in m}
        except Exception:
            return {}

    def _safe_meta_raw(self, name: str, key: str) -> dict:
        """_safe_meta 와 달리 항목 전체(dict)를 key 로 묶어 돌려준다 —
        seasonid 처럼 여러 필드(className·seasonImg)가 다 필요할 때."""
        try:
            return {m[key]: m for m in self._meta(name) if key in m}
        except Exception:
            return {}

    def _current_grade(self, details: list[dict],
                       ouid: str) -> tuple[str, bool, str, dict]:
        """'지금' 등급 이름·챔피언스 이상 여부·등급 배지 아이콘 로컬 경로.

        오픈API user/maxdivision 은 '역대 최고' 등급이라 지금 등급과 다를 수
        있다(예: 예전에 슈퍼챔피언스를 찍었지만 지금은 챔피언스로 내려온 경우).
        대신 매치 상세에 그 경기 당시의 division 필드가 있으므로, 이미 받아
        둔 경기 중 가장 최근 것(details[0], store.load_details 가 최신순으로
        준다)의 값을 쓴다 — 우리가 실제로 확인한 최신 상태에 가장 가깝다.
        """
        raw = []
        try:
            raw = self._meta("division")
        except NexonAPIError:
            pass
        names = {d.get("divisionId"): d.get("divisionName") for d in raw
                if "divisionId" in d and "divisionName" in d}

        if not details:
            return "-", False, "", names
        me = next((p for p in details[0].get("matchInfo") or []
                  if p.get("ouid") == ouid), None)
        div_id = me.get("division") if me else None
        if div_id is None:
            return "-", False, "", names
        grade_name = names.get(div_id, str(div_id))

        # division.json 은 배열 순서 그대로가 등급 배지 CDN 번호다(0=슈퍼
        # 챔피언스 … 17=프로3, 실제 응답으로 확인). 실패해도 이름·랭커
        # 여부는 살린다 — 배지는 있으면 좋은 장식이다.
        badge_path = ""
        idx = next((i for i, d in enumerate(raw)
                   if d.get("divisionId") == div_id), None)
        if idx is not None:
            path = images.fetch_division_icon(idx, config.CACHE_DIR / "division_icons")
            if path:
                badge_path = str(path)
        return grade_name, core.is_champion_or_above(div_id), badge_path, names

    def _save_elo(self, ouid: str, fut) -> None:
        """ELO 한 줄(store.save_elo). 창을 닫는 중(_cancel)이면 버리고, 실패는 조용히 — 기록 하나 때문에 검색이
        죽지 않게. 다른 스레드(나란히 돌던 일)에서 불린다 — DB 는 여기서 따로 연다."""
        if self._cancel or fut.cancelled():
            return
        try:
            info = fut.result()
            if info is None or getattr(info, "elo", None) is None:
                return  # 랭킹 밖·못 받음
            conn = store.open_db(config.DB_PATH)
            try:
                wrote = store.save_elo(conn, ouid, info.elo, info.rank, profile_sn=info.profile_sn,
                                       nickname=info.nickname or self._nickname,
                                       team_value=getattr(info, "team_value", 0) or None)   # 0 = 못 읽음
            finally:
                conn.close()
            if wrote and not self._cancel:   # 같은 값이라 안 적었거나 실패면 안 낸다(rank_ready 와 같은 규칙)
                self.elo_saved.emit(ouid)
        except Exception:
            pass

    def _safe_rank(self):
        """랭킹(데이터센터 스크래핑)이 깨져도 전적은 보여준다."""
        if self._cancel:
            return None
        try:
            return ranker.fetch_manager_rank(self._nickname)
        except ranker.RankerError:
            return None


class ImageLoader(Worker):
    """선수 지표 표에 쓸 얼굴 이미지를 백그라운드로 받는다.

    UI 스레드에서 네트워크 대기를 하면 표를 그린 직후 창이 잠깐 얼어서,
    받는 족족 loaded 시그널로 하나씩 넘긴다 — 표는 이미지 없이 먼저 뜨고
    받아지는 대로 채워진다."""
    WRITES = frozenset({STORE_IMAGES})

    loaded = Signal(int, str)  # spId, 로컬 파일 경로

    def __init__(self, sp_ids: list[int], cache_dir):
        super().__init__()
        self._sp_ids = sp_ids
        self._cache_dir = cache_dir
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def cancelled(self) -> bool:
        return self._cancel

    def sp_ids(self) -> list[int]:
        return list(self._sp_ids)

    def run(self) -> None:
        for sp_id in self._sp_ids:
            if self._cancel:
                return
            path = images.fetch(sp_id, self._cache_dir)
            if path and not self._cancel:
                self.loaded.emit(sp_id, str(path))


class IconLoader(Worker):
    """표 칸 그림(엠블럼·특성·등급·시즌 배지)을 백그라운드로 받는다 — 표는 글자로 먼저 뜨고 받아지는 대로 그림이 붙는다.

    entries: (종류, 키, 주소). 같은 주소는 한 번만 받는다(엠블럼은 수십 행이 같은 그림). 표 칸을 직접 읽지 않는다 —
    화면 스레드가 _fill 뒤에 칸을 훑어 만든 평범한 목록만 받는다. 403·404 는 images.fetch_icon 이 세션 안에 기억한다."""
    WRITES = frozenset({STORE_IMAGES})

    loaded = Signal(str, object, str)  # 종류, 키, 로컬 파일 경로

    def __init__(self, entries: list[tuple[str, object, str]], cache_dir):
        super().__init__()
        self._entries = entries
        self._cache_dir = cache_dir
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        paths: dict[str, object] = {}
        for kind, key, url in self._entries:
            if self._cancel:
                return
            if url not in paths:
                paths[url] = images.fetch_icon(url, self._cache_dir, kind)
            path = paths[url]
            if path and not self._cancel:
                self.loaded.emit(kind, key, str(path))


class PlayerInfoLoader(Worker):
    """선수 카드 상세(playerinfo.fetch_player_info)를 백그라운드로 받는다.

    스쿼드 화면에서 선수를 클릭할 때마다 하나씩 조회하는 일회성 요청이라
    (팀컬러처럼 수백 건을 한 번에 훑지 않는다) 풀 없이 스레드 하나로 충분하다.
    받은 시세·급여·OVR 은 카드 캐시(card_prices · card_info)에도 넣는다 — 화면 스레드에서 DB 를 쓰지 않으려고 여기서.
    사용자가 직접 연 카드라 하루 상한은 없다(계수도 안 한다 — ROADMAP 2.1.1 B)."""
    WRITES = frozenset({STORE_FIFA, STORE_CARDS})

    loaded = Signal(object)   # playerinfo.PlayerInfo
    failed = Signal(str)

    def __init__(self, sp_id: int):
        super().__init__()
        self._sp_id = sp_id

    def run(self) -> None:
        try:
            info = playerinfo.fetch_player_info(self._sp_id)
        except playerinfo.PlayerInfoError as e:
            self.failed.emit(str(e))
            return
        self.loaded.emit(info)
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                playerinfo.save_card(conn, info, datetime.now().date().isoformat())
            finally:
                conn.close()
        except sqlite3.Error:
            pass  # 캐시 실패가 카드 창을 막으면 안 된다 — 다음에 다시 읽는다


@dataclass(frozen=True)
class EnhanceResult:
    """강화 비용 한 번의 결과 — 로더 → 화면."""
    name: str
    est: object                # Estimate
    alt: object = None         # 반대쪽(보호 안 함 ↔ 전부 보호) · 평균만 · 못 내면 None
    holo: object = None        # 11~13강 바탕 그림 경로 · 못 받으면 None
    best: tuple | None = None  # (평균이 가장 싼 보호 시작, Estimate)
    priced_at: str = ""        # 카드 시세를 읽은 시각(글자)


class EnhanceLoader(Worker):
    """강화 비용(83) — 카드 시세 → 재료 시세(하루 캐시 · OVR 마다 요청) → 계산. 사용자가 [계산]을 눌렀을 때만."""
    WRITES = frozenset({STORE_FIFA, STORE_CARDS})

    progress = Signal(int, int, int)   # 요청 번호, 받은 수, 전체
    loaded = Signal(int, object)       # 요청 번호, EnhanceResult
    failed = Signal(int, str)

    def __init__(self, req: int, sp_id: int, start_grade: int, target: int, protect_from: int | None, pct: int | None):
        super().__init__()
        self._req, self._sp_id, self._start, self._target = req, sp_id, start_grade, target
        self._protect_from, self._pct = protect_from, pct
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            info = playerinfo.fetch_player_info(self._sp_id)
            today = datetime.now().date().isoformat()
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    playerinfo.save_card(conn, info, today)
                finally:
                    conn.close()
            except sqlite3.Error:
                pass   # 캐시 실패가 계산을 막으면 안 된다
            if not info.ovr:
                raise core.EnhanceError("카드 OVR 을 읽지 못했습니다.")
            season = core.season_id_of(self._sp_id)
            # 켠 값·끈 값을 늘 같이 낸다 — 끈 쪽은 1강까지 떨어질 수 있어 재료도 1강부터 본다
            mats = boostcollect.material_prices(
                self._sp_id, core.enhance_levels(info.ovr, list(range(1, self._target))), today,
                progress=lambda i, n: self.progress.emit(self._req, i, n), cancel=lambda: self._cancel)
            if self._cancel:
                return
            prices = playerinfo.prices_as_int(info)
            priced_at = datetime.now().isoformat(timespec="minutes")
            est = core.enhance_estimate(info.ovr, season, self._start, self._target, prices, mats, self._protect_from, self._pct)
            other = None if self._protect_from is not None else core.ENHANCE_PROTECT_FROM
            try:
                alt = core.enhance_estimate(info.ovr, season, self._start, self._target, prices, mats, other, self._pct, simulate=False)
            except core.EnhanceError:
                alt = None    # 반대쪽만 못 내는 경우(그 단계 시세 없음) — 고른 쪽 결과는 보여 준다
        except (playerinfo.PlayerInfoError, core.EnhanceError) as e:
            self.failed.emit(self._req, str(e))
            return
        holo = images.fetch_icon(images.GRADE_HOLO_URL, config.CACHE_DIR / config.ICON_CACHE_SUBDIR, "grade")   # 실패해도 예외 없음 — 그러데이션으로
        best = None if est.protect_excluded else core.enhance_cheapest_protect(
            info.ovr, season, self._start, self._target, prices, mats, self._pct)
        self.loaded.emit(self._req, EnhanceResult(info.name, est, alt, holo, best, priced_at))


class TradeLoader(Worker):
    """거래 기록 받기(tradecollect.collect — 키 주인 것만). 한 번에 하나.

    다른 오픈API 로더(새 검색·구단주 비교)가 시작되면 화면이 cancel()로 양보시킨다 — 쪽 사이에서 멈추고 다음 기회에
    이어 받는다. 쪽마다 한 트랜잭션이라 끊겨도 반쪽이 안 남아 terminate 하지 않는다(shutdown 표)."""
    WRITES = frozenset({STORE_FIFA})

    wiped = Signal()        # 키가 바뀌어 옛 주인 거래를 지웠다(커밋 뒤) — 화면이 들고 있던 걸 버린다
    done = Signal(object)   # tradecollect.TradeResult

    def __init__(self, api: FCOnlineAPI):
        super().__init__()
        self._api = api
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        conn = None
        try:
            conn = store.open_db(config.DB_PATH)
            # 키는 모듈 경유 — 키 바꾸는 길 셋(키 창 둘 · .env 손 수정)을 여기 한 자리에서 지문으로 잡는다
            res = tradecollect.collect(self._api, conn, config.API_KEY, cancel=lambda: self._cancel,
                                       on_wiped=self.wiped.emit)
        except Exception as e:  # DB 잠김 등 — 거래 받기 실패가 앱을 죽이지 않게. 상태는 그대로라 다음에 이어 받는다
            res = tradecollect.TradeResult(error=f"{type(e).__name__}: {e}")
        finally:
            if conn is not None:
                conn.close()
        if res.quota:
            _mark_final_429()  # get_trades 의 재시도 끝 429(E13)
        self.done.emit(res)


class PriceLoader(Worker):
    """가계부 평가용 카드 시세를 하루 캐시로(playerinfo.collect_prices). 띄우는 곳은 12단계 가계부 —
    config.price_auto_allowed() 뒤에서만. 카드 사이마다 cancel 을 본다(한 장 = 한 트랜잭션)."""
    WRITES = frozenset({STORE_FIFA, STORE_CARDS})

    done = Signal(int, int)  # 이번에 읽은 카드 수, 상한에 걸려 못 읽은 카드 수

    def __init__(self, spids: list[int]):
        super().__init__()
        self._spids = list(spids)
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        got = skipped = 0
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                got, skipped = playerinfo.collect_prices(conn, self._spids, datetime.now().date().isoformat(),
                                                         config.PRICE_FETCH_MAX, cancel=lambda: self._cancel)
            finally:
                conn.close()
        except sqlite3.Error:
            pass
        self.done.emit(got, skipped)


class CardInfoLoader(Worker):
    """축구장 칩의 카드 정보(시세·급여·OVR) — playerinfo.collect_cards(쓰임 card_chip · 하루 CHIP_FETCH_MAX).
    오늘 시세가 있고 카드 정보가 CARD_INFO_TTL_DAYS 안이면 안 읽는다. 띄우는 곳은 _start_card_info(chip_auto_allowed 뒤).
    카드 사이마다 cancel · 한 장 = 한 트랜잭션이라 terminate 하지 않는다(shutdown 표)."""
    WRITES = frozenset({STORE_FIFA, STORE_CARDS})

    card = Signal(object)    # playerinfo.PlayerInfo — 읽는 대로 칩에
    done = Signal(int, int)  # 읽은 카드 수, 상한에 걸려 못 읽은 카드 수

    def __init__(self, spids: list[int]):
        super().__init__()
        self._spids = list(spids)
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        got = skipped = 0
        day = datetime.now().date().isoformat()
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                def need(s):
                    return not (store.card_price_fresh(conn, s, day)
                                and store.card_info_fresh(conn, s, day, config.CARD_INFO_TTL_DAYS))
                got, skipped = playerinfo.collect_cards(
                    conn, self._spids, day, playerinfo.KIND_CHIP, config.CHIP_FETCH_MAX,
                    cancel=lambda: self._cancel, need=need,
                    on_card=lambda info: None if self._cancel else self.card.emit(info))
            finally:
                conn.close()
        except sqlite3.Error:
            pass
        if not self._cancel:
            self.done.emit(got, skipped)


class RankerStatsLoader(Worker):
    """랭커 기록(rankerstats.collect — 하루 캐시 우선) — N1 메뉴 "랭커와 비교"와 N2 선수 카드 [랭커 기록]이 같이 쓴다.
    요청은 묶음(RANKER_STATS_BATCH)마다 하나 · 묶음마다 한 트랜잭션이라 terminate 하지 않는다(shutdown 표)."""
    WRITES = frozenset({STORE_FIFA})

    done = Signal(object)   # (spid, po) → 응답 한 줄 | None
    failed = Signal(str)

    def __init__(self, api: FCOnlineAPI, pairs, matchtype: int):
        super().__init__()
        self._api = api
        self._pairs = list(pairs)
        self._matchtype = matchtype
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                res = rankerstats.collect(self._api, conn, self._pairs, self._matchtype,
                                          datetime.now().date().isoformat(), cancel=lambda: self._cancel)
            finally:
                conn.close()
        except NexonAPIError as e:  # 429 도 여기 — 키 입력 창으로 보내지 않는다(부가 기능)
            if e.code == QUOTA_CODE or e.status == 429:
                _mark_final_429()  # 재시도 끝 429(E13)
            if not self._cancel:
                self.failed.emit(e.message)
            return
        except Exception as e:  # DB 잠김 등 — 화면 하나가 비는 것으로 끝나게
            if not self._cancel:
                self.failed.emit(f"{type(e).__name__}: {e}")
            return
        if not self._cancel:
            self.done.emit(res)


class SquadBackfillWorker(Worker):
    """선수 색인 백필(store.backfill_squads — 2.1.1 · 12). 낮은 우선순위 · 묶음(1,000경기 · 한 트랜잭션) 사이에서 멈춘다.
    끊겨도 다음 실행이 LEFT JOIN 으로 이어서 찾아 terminate 하지 않는다(shutdown 표)."""
    WRITES = frozenset({STORE_FIFA})

    progress = Signal(int, int)   # 남은 경기, 전체 경기

    def __init__(self):
        super().__init__()
        self._cancel = False
        self.day_fix_left = False   # 63 — 옛 줄 날 다시 세기(store.fix_squad_days)가 양보로 멈췄다

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        rankcollect.lower_thread_priority()  # 게임 중에도 돈다 — 핸들 형은 rankcollect 가 적어 둔다
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                # 색인보다 먼저 — 한 번만(표시가 있으면 바로 끝) · 사본 실측 5초
                self.day_fix_left = not store.fix_squad_days(conn, stop=lambda: self._cancel)
                left, total = store.unindexed_count(conn)
                self.progress.emit(left, total)
                store.backfill_squads(conn, stop=lambda: self._cancel,
                                      on_batch=lambda done: self.progress.emit(max(0, left - done), total))
            finally:
                conn.close()
        except sqlite3.Error:
            pass  # DB 잠김 등 — 다음 실행이 잇는다


class RankerPickLoader(Worker):
    """랭커 픽 받기(rankerpick.collect) — 마지막 스냅숏 상위 RANKER_PICK_TOP 명. 화면(랭커 픽)이 보이는 동안만 돈다.
    랭커 사이에서 멈추고(받은 만큼은 남는다), 429 대기도 1초씩 cancel 을 본다. 랭커마다 저장이 끝나 terminate 하지 않는다."""
    WRITES = frozenset({STORE_FIFA, STORE_DETAILS, STORE_RANK})

    ranker = Signal()        # 한 명 끝 — 화면이 집계를 다시 그린다
    done = Signal(object)    # rankerpick.PickResult

    @property
    def recommend(self) -> tuple | None:
        return self._recommend

    def __init__(self, api: FCOnlineAPI, recommend: tuple | None = None):
        """recommend = (내 팀컬러, 내 닉네임) — [추천] 탭이 보일 때만. 주면 ③(후보가 모자랄 때 1,000위 안에서
        더 받기)를 상위 200보다 먼저 한다 — 200명은 하루 상한(300)을 혼자 다 쓰는 크기라 뒤에 두면 ③이 며칠 밀린다."""
        super().__init__()
        self._api = api
        self._recommend = recommend
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def _stopped(self, res) -> bool:
        return self._cancel or res.limit or res.quota or res.cancelled or bool(res.error)

    def run(self) -> None:
        res = rankerpick.PickResult()
        try:
            rconn = rankcollect.open_rank_db_ro()
            try:
                _taken, rows = rankerpick.top_rankers(rconn, limit=config.RANK_TIERS[-1])
            finally:
                if rconn is not None:
                    rconn.close()
            targets = [r for r in rows if r["rank"] <= config.RANKER_PICK_TOP]
            if targets:
                conn = store.open_db(config.DB_PATH)
                try:
                    if self._recommend is not None:
                        color, me = self._recommend
                        have = rankerpick.recommend_candidates(conn, rows, color, me)
                        more = rankerpick.recommend_targets(rows, color, len(have), me)
                        if more:
                            res = rankerpick.collect(self._api, conn, more, source=store.RECOMMEND,
                                                     cancel=lambda: self._cancel, on_ranker=self.ranker.emit)
                    if not self._stopped(res):
                        first = res
                        res = rankerpick.collect(self._api, conn, targets, cancel=lambda: self._cancel,
                                                 on_ranker=self.ranker.emit)
                        res.checked += first.checked
                        res.requests += first.requests
                        if not (self._cancel or res.cancelled):
                            self._record_days(conn, targets)
                finally:
                    conn.close()
        except Exception as e:  # DB 잠김 등 — 랭커 픽 하나 때문에 앱이 죽지 않게. 다음 기회에 이어서
            res.error = f"{type(e).__name__}: {e}"
        self.done.emit(res)

    @staticmethod
    def _record_days(conn, targets) -> None:
        """한 바퀴 끝 — 그날 아는 픽을 rank.db 날짜별 익명 집계로(N15). 만들지 않는 열기([수집 기록 지우기] 직후 끝나도
        파일이 되살아나지 않게) · 쓰기 직전 켜짐을 디스크에서 다시 · 짧은 트랜잭션(수집 잠금 아님). 실패는 다음 바퀴."""
        config.read_env_switches()
        if not config.ranker_pick_allowed():
            return
        rconn = rankcollect.open_rank_db_existing()
        if rconn is None:
            return
        try:
            rankerpick.record_pick_days(rconn, conn, targets)
        except sqlite3.Error:
            pass
        finally:
            rconn.close()


class TraitLoader(Worker):
    """포지션 특성 받기(32단계 · traitcollect.run) — 스냅숏 상위 TRAIT_TOP. [포지션 특성] 탭과 창이 보이는 동안만 돈다.
    사람 사이에서 멈추고(받은 만큼은 남는다) 한 사람 = 한 트랜잭션이라 terminate 하지 않는다. 오픈API 는 랭커 픽과 한 장부."""
    WRITES = frozenset({STORE_FIFA, STORE_DETAILS, STORE_RANK})

    person = Signal()        # 한 명 끝 — 화면이 다시 그린다
    done = Signal(object)    # traitcollect.TraitRun

    def __init__(self, api: FCOnlineAPI, mine: bool = False):
        super().__init__()
        self._api = api
        self._cancel = False
        self._mine = mine   # 57 K12 내 스쿼드 특성도 — 관문(config.my_trait_allowed)은 화면 스레드가 띄울 때 본다

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        out = traitcollect.TraitRun()
        mine = ""
        try:
            rconn = rankcollect.open_rank_db_ro()
            try:
                _taken, rows = rankerpick.top_rankers(rconn, limit=config.TRAIT_TOP)
            finally:
                if rconn is not None:
                    rconn.close()
            if rows or self._mine:
                conn = store.open_db(config.DB_PATH)
                session = traitcollect.new_session()
                try:
                    if self._mine:   # 먼저 — 하루 한 번 · 최대 7요청. 내 계정 = my_ouid + 키 지문(N23 · fill_opp_rank 와 같은 정의)
                        ts = store.trade_state(conn)
                        ouid = ts.get("my_ouid")
                        if ouid and ts.get("key_fp") == store.key_fingerprint(config.API_KEY):
                            mine = traitcollect.collect_mine(session, conn, ouid, cancel=lambda: self._cancel)
                    if rows and not self._cancel:
                        out = traitcollect.run(self._api, session, conn, rows, on_at=config.read_rank_on_at(),
                                               cancel=lambda: self._cancel, on_person=self.person.emit,
                                               record_days=lambda ts: RankerPickLoader._record_days(conn, ts))
                finally:
                    session.close()
                    conn.close()
        except Exception as e:  # DB 잠김 등 — 특성 하나 때문에 앱이 죽지 않게. 다음 기회에 이어서
            out.error = f"{type(e).__name__}: {e}"
        out.mine = mine
        self.done.emit(out)


class TacticLoader(Worker):
    """110 ④ 한 구단주의 저장 전술 받기(tactics.collect) — [전술 보기]를 누를 때만. 요청 사이 간격은 취소 이벤트의 wait 라 닫으면 바로 돌아온다.
    하루 계수만 fifa.db 에 쓴다(한 줄 = 한 트랜잭션) — terminate 하지 않는다. 결과는 어디에도 저장하지 않는다."""
    WRITES = frozenset({STORE_FIFA})
    progress = Signal(int, object)   # 받은 칸, 전체 칸(6칸을 받기 전에는 None)
    done = Signal(object)            # tactics.TacticResult

    def __init__(self, api: FCOnlineAPI, target: tactics.Target, known: dict):
        super().__init__()
        self.target = target
        self.day = date.today()
        self._api = api
        self._known = known   # 이 실행 동안 받아 둔 결과의 사본 — (프로필 번호, 경기 번호, 날짜) → TacticResult
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @staticmethod
    def _note(e: BaseException) -> None:
        if not getattr(TacticLoader, "_noted", False):
            TacticLoader._noted = True      # crash.log 에 실행당 한 번만
            crashlog.note("tactic", e)

    def run(self) -> None:
        res = tactics.TacticResult()
        try:
            conn = store.open_db(config.DB_PATH)
            session = traitcollect.new_session()
            try:
                res = tactics.collect(session, conn, self.target, self._api, cancel=self._cancel.is_set, wait=self._cancel.wait,
                                      cached=lambda mid: self._known.get((self.target.sn, mid, self.day)),
                                      progress=self.progress.emit, on_error=self._note)
            finally:
                session.close()
                conn.close()
        except Exception as e:  # noqa: BLE001 — DB 를 못 여는 등
            res = tactics.TacticResult(state=tactics.state_of(e))
            if res.state == "error":
                self._note(e)
        self.done.emit(res)


class AbilitySimLoader(Worker):
    """능력치 시뮬레이터(playerinfo.fetch_player_ability)를 백그라운드로 받는다.

    강화·팀컬러 콤보박스를 바꿀 때마다 PC 데이터센터에 새로 물어봐야 해서
    (서버가 직접 계산 — 로컬 근사 없음) 조작할 때마다 새로 띄운다."""

    loaded = Signal(object)   # playerinfo.AbilitySim
    failed = Signal(str)

    def __init__(self, sp_id: int, strong: int, adapt: int,
                 teamcolor_id: int, teamcolor_lv: int,
                 teamcolor_id_enhance: int, teamcolor_lv_enhance: int,
                 teamcolor_id_feature: int):
        super().__init__()
        self._args = (sp_id, strong, adapt, teamcolor_id, teamcolor_lv,
                      teamcolor_id_enhance, teamcolor_lv_enhance, teamcolor_id_feature)

    def run(self) -> None:
        try:
            sim = playerinfo.fetch_player_ability(
                self._args[0], strong=self._args[1], adapt=self._args[2],
                teamcolor_id=self._args[3], teamcolor_lv=self._args[4],
                teamcolor_id_enhance=self._args[5], teamcolor_lv_enhance=self._args[6],
                teamcolor_id_feature=self._args[7])
            self.loaded.emit(sim)
        except playerinfo.PlayerInfoError as e:
            self.failed.emit(str(e))


class TeamColorLoader(Worker):
    """상대 닉네임별 팀컬러를 백그라운드로 조회한다(넥슨 데이터센터 스크래핑,
    ranker.fetch_manager_rank 재사용).

    top 10,000 감독모드 랭커 밖이면 팀컬러가 빈 문자열로 온다 — 그 상대는
    통계에서 자연히 빠진다. MatchLoader 가 매치 상세를 받을 때와 같은 이유로
    (닉네임이 많으면 순차 요청은 너무 느림) ThreadPoolExecutor 로 몇 개씩
    동시에 돈다 — 다만 이건 공식 API 가 아니라 스크래핑이라 매치 상세(6)보다
    약간 많은 정도로만 예의를 지킨다. ranker._session 이 연결을 재사용해서
    스레드 수를 늘려도 서버가 받는 연결 자체는 늘 새로 여는 것보다 적다.

    nicknames 는 호출부(app_main._on_fetch_team_colors)에서 이미 "많이 만난
    상대 먼저" 순으로 정렬해서 넘겨준다 — ThreadPoolExecutor.map 은 제출
    순서대로 작업을 집어가므로, 정말 다 받기 전에 취소해도(또는 화면을
    먼저 봐도) 값어치 큰 상대부터 채워진다.

    TIMEOUT 을 짧게 잡은 이유: 실측 정상 응답이 평균 0.2초대라 5초면 이미
    넉넉하고, 응답 없는 상대 하나가 스레드를 오래 붙잡아 나머지를 늦추는
    걸 막는다."""
    WRITES = frozenset({STORE_FIFA})

    MAX_WORKERS = 8
    TIMEOUT = 5

    progress = Signal(int, int)   # done, total
    # {닉네임: (넥슨 팀컬러 이름("" 이면 랭킹 밖), 구단가치(원 단위 int, 못 찾으면 None), 엠블럼 키)} — RankListLoader 와 같은 모양
    loaded_many = Signal(object)  # dict — 이유는 MatchLoader.finished_ok
    finished_all = Signal()

    def __init__(self, nicknames: list[str]):
        super().__init__()
        self._nicknames = nicknames
        self.total = len(nicknames)
        self._cancel = False
        self._pool: ThreadPoolExecutor | None = None

    def cancel(self) -> None:
        self._cancel = True
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)

    def _fetch_one(self, nick: str) -> tuple[str, str, int | None, str] | None:
        try:
            info = ranker.fetch_manager_rank(nick, timeout=self.TIMEOUT)
            # 팀가치는 랭킹에 잡힌 상대만 의미 있다 — 못 찾으면 None
            return (nick, info.team_color, (info.team_value if info.team_color else None),
                    info.team_color_emblem if info.team_color else "")
        except ranker.RankerError:
            # 조회 실패(넥슨 웹 점검·타임아웃 등)는 "랭킹 밖"("")과 다르다 —
            # emit 하지 않아 캐시에 안 남고, 다음 조회 때 다시 시도된다.
            return None

    def run(self) -> None:
        total = len(self._nicknames)
        done = 0
        self._pool = ThreadPoolExecutor(max_workers=self.MAX_WORKERS)
        try:
            for result in self._pool.map(self._fetch_one, self._nicknames):
                if self._cancel:
                    return
                if result is not None:
                    nick, color, value, emblem = result
                    self.loaded_many.emit({nick: (color, value, emblem)})
                done += 1
                self.progress.emit(done, total)
        except (RuntimeError, CancelledError):
            return  # cancel()이 pool 을 내려 map 이 끊긴 경우
        finally:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None
        if not self._cancel:
            self.finished_all.emit()


class RankListLoader(Worker):
    """감독모드 랭킹 1만 위 목록(ranker.RANK_PAGES 쪽)을 통째로 읽어 wanted 의 팀컬러를 찾는다.

    상대가 많을 때 TeamColorLoader(상대마다 검색) 대신 쓴다 — 찾을 수 있는 범위(1만 위 안)는
    같고 요청은 500번으로 고정이다. 1만 위 목록에 없는 상대는 '랭킹 밖'("")으로 내보낸다.
    단 **한 쪽이라도 못 읽었으면 그러지 않는다** — 그 쪽에 있었을 상대를 7일(store.TEAM_COLOR_TTL_DAYS) 동안 '랭킹 밖'으로
    캐시하게 되므로, 못 찾은 상대는 비워 두고 다음 조회 때 다시 찾는다.
    읽는 동안 순위가 움직여 쪽 경계에서 한두 명이 빠질 수 있다 — 그 사람은 '랭킹 밖'으로
    저장돼 캐시가 만료되면 다시 찾는다(빠지는 수가 작아 받아들인다).

    **읽는 곳은 랭킹 수집(rankcollect)과 하나다**(1.1.1): 간격 안의 스냅숏이 있으면 거기서 읽고(요청 0),
    수집이 지금 돌고 있으면 끝나기를 기다렸다 그 스냅숏을 쓴다. 스스로 500쪽을 다 읽었으면 수집이 켜져 있을 때만
    스냅숏으로도 남긴다. 실패 규칙은 쓰는 쪽마다 — 여기는 못 읽은 쪽만 빼고 쓰고, 스냅숏은 한 쪽이라도 빠지면 버린다.
    """
    WRITES = frozenset({STORE_FIFA, STORE_RANK})

    MAX_WORKERS = TeamColorLoader.MAX_WORKERS  # 같은 페이지·같은 예의
    TIMEOUT = 10  # 목록 한 쪽은 검색 결과보다 크다(약 50KB)

    progress = Signal(int, int)   # 읽은 쪽, 전체 쪽
    loaded_many = Signal(object)  # {닉네임: (팀컬러, 구단가치, 엠블럼 키)} — object 인 이유는 MatchLoader.finished_ok
    finished_all = Signal()
    waiting = Signal()            # 랭킹 수집이 같은 목록을 읽는 중이라 기다린다

    def __init__(self, wanted: set[str]):
        super().__init__()
        self._wanted = wanted
        self.total = ranker.RANK_PAGES
        self.failed_pages = 0
        self.fetched_at = None   # 스냅숏에서 채웠으면 그 시각 — 팀컬러 캐시 유효기간을 거기서 센다
        self.saved_snapshot = None  # 스스로 읽은 목록을 스냅숏으로 남겼으면 rankcollect.Outcome
        self._cancel = False
        self._pool: ThreadPoolExecutor | None = None

    def cancel(self) -> None:
        self._cancel = True
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)

    def _page(self, page: int):
        try:
            return ranker.fetch_rank_rows(page, timeout=self.TIMEOUT)
        except ranker.RankerError:
            return None

    def _from_snapshot(self) -> bool:
        try:
            got = rankcollect.snapshot_colors(self._wanted)
        except Exception:
            return False  # rank.db 를 못 읽으면 넥슨에서 읽는다
        if got is None:
            return False
        colors, self.fetched_at = got
        if colors and not self._cancel:
            self.loaded_many.emit(colors)
        self.progress.emit(self.total, self.total)
        return True

    def run(self) -> None:
        if self._from_snapshot():
            self.finished_all.emit()
            return
        got, waited = rankcollect.acquire_list_read(lambda: self._cancel, on_wait=self.waiting.emit)
        if not got:
            return
        try:
            if waited and self._from_snapshot():   # 기다린 수집이 남긴 스냅숏
                self.finished_all.emit()
                return
            self._read_pages()
        finally:
            rankcollect.release_list_read()

    def _read_pages(self) -> None:
        found: set[str] = set()
        results: dict[int, ranker.RankPageResult] = {}
        done = 0
        taken = datetime.now()
        self._pool = ThreadPoolExecutor(max_workers=self.MAX_WORKERS)
        try:
            for res in self._pool.map(self._page, range(1, self.total + 1)):
                if self._cancel:
                    return
                rows = ranker._color_rows(res.rows) if res is not None else []
                if not rows:  # 빈 쪽을 "아무도 없음"으로 읽으면 상대 수백 명이 '랭킹 밖'으로 캐시된다
                    self.failed_pages += 1
                else:
                    results[res.page] = res
                    batch = {n: (c, v, e) for n, c, v, e in rows if n in self._wanted and n not in found}
                    if batch:
                        found.update(batch)
                        self.loaded_many.emit(batch)
                done += 1
                self.progress.emit(done, self.total)
        except (RuntimeError, CancelledError):
            return
        finally:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None
        if self._cancel:
            return
        if not self.failed_pages:
            rest = {n: ("", None, "") for n in self._wanted - found}
            if rest:
                self.loaded_many.emit(rest)
            try:
                self.saved_snapshot = rankcollect.save_from_pages(
                    results, taken, pages=self.total, ended_season=_ended_season())
            except Exception:
                pass  # 스냅숏 저장 실패가 팀컬러까지 막지 않는다 — 수집이 다음 확인에 다시 읽는다
        self.finished_all.emit()


def _ended_season() -> int | None:
    """시즌표(fifa.db 캐시)에서 마지막으로 끝난 시즌 번호 — 랭킹 스냅숏의 시즌 경계 판정용. 모르면 None."""
    try:
        conn = store.open_db(config.DB_PATH)
        try:
            items = store.load_seasons(conn)
        finally:
            conn.close()
    except Exception:
        return None
    today = datetime.now().date()
    nos = [s.no for s in items if s.end <= today]
    return max(nos) if nos else None


# ── 팀컬러 효과 창(2.2.1 · 7) — 받기는 TeamColorEffectLoader(작업 스레드), 그리기는 TeamColorDialog ──────────

@dataclass
class TeamColorView:
    """효과 창 한 번 열기(또는 [더 보기])의 결과. 요청 번호로 늦은 결과를 버린다."""
    req: int
    label: str
    meta: dict | None = None                 # store.load_teamcolor_meta 한 줄 — 못 찾으면 None
    candidates: list = None                  # "(구분 전)" 이면 고를 두 줄
    message: str = ""                        # 목록·단계 쪽 안내(못 찾음·꺼짐·오류 — 옛 값을 보이면 날짜와 같이)
    steps: list = None                       # [{step, members, effects}]
    steps_day: str = ""
    players: list = None                     # [teamcolor.TeamColorPlayer] — 이번에 받은 것(더 보기면 새로 받은 것만)
    players_done: bool = True
    players_message: str = ""
    emblem_path: str = ""
    more: bool = False                       # [더 보기] 결과(이어 붙인다)


class TeamColorEffectLoader(Worker):
    """효과 창 — 목록(7일 캐시 · 없는 (이름, 엠블럼)이면 그날 한 번 다시) → 단계(7일 캐시) → 선수 첫 100명.
    [더 보기]는 선수만(have 를 주면). 요청은 사용자가 누른 이 한 번뿐이고 웹 데이터가 꺼져 있으면 0 —
    캐시가 있으면 그걸 날짜와 같이 보인다. 받은 선수의 급여·시세는 카드 캐시(B)에 — 급여 열만·0 시세는 안 쓴다."""
    WRITES = frozenset({STORE_FIFA, STORE_CARDS, STORE_IMAGES})

    loaded = Signal(object)   # TeamColorView

    def __init__(self, req: int, label: str, meta_id: int | None = None, have: list | None = None):
        super().__init__()
        self.req, self.label, self.meta_id, self.have = req, label, meta_id, have
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    @staticmethod
    def _error_text(e: teamcolor.TeamColorError) -> str:
        return teamcolor.MESSAGES.get(e.kind, str(e))

    def _find(self, rows: list[dict]) -> tuple[dict | None, list]:
        if self.meta_id is not None:
            return next((r for r in rows if r["id"] == self.meta_id), None), []
        name = teamcolor.name_of(self.label)
        same = [r for r in rows if r["name"] == name]
        if teamcolor.is_unsplit(self.label):
            return None, same
        hits = [r for r in same if teamcolor.label(r["name"], r["emblem"]) == self.label]
        return (hits[0] if hits else None), []

    def run(self) -> None:
        view = TeamColorView(self.req, self.label, more=self.have is not None)
        try:
            conn = store.open_db(config.DB_PATH)
        except sqlite3.Error as e:
            view.message = f"저장된 팀컬러를 읽지 못했습니다: {e}"
            self.loaded.emit(view)
            return
        try:
            self._run(conn, view)
        finally:
            conn.close()
        if not self._cancel:
            self.loaded.emit(view)

    def _run(self, conn, view: TeamColorView) -> None:
        today = datetime.now().date()
        day = today.isoformat()
        rows, fresh = store.load_teamcolor_meta(conn, today, config.TEAMCOLOR_CACHE_DAYS)
        meta, view.candidates = self._find(rows)
        # 목록이 없거나 낡았거나, 그 (이름, 엠블럼)이 없는데 오늘 받은 게 아니면 — 한 번 받는다
        refetch_ok = not rows or not fresh or (meta is None and not view.candidates
                                               and min(r["fetched_on"] for r in rows) != day)
        if refetch_ok and config.WEB_DATA and not self._cancel:
            try:
                items = teamcolor.fetch_list()
                store.save_teamcolor_meta(conn, items, day)
                rows, fresh = store.load_teamcolor_meta(conn, today, config.TEAMCOLOR_CACHE_DAYS)
                meta, view.candidates = self._find(rows)
            except teamcolor.TeamColorError as e:
                if rows:
                    view.message = f"{self._error_text(e)}. 저장된 목록({rows[0]['fetched_on']})을 보여 줍니다."
                else:
                    view.message = self._error_text(e)
                    return
        elif not rows:
            view.message = config.WEB_DATA_OFF_MSG   # 목록이 없고 꺼져 있다
            return
        elif not fresh and not config.WEB_DATA:
            view.message = f"웹 데이터가 꺼져 있어 저장된 값({rows[0]['fetched_on']})을 보여 줍니다"
        if view.candidates:
            return   # 고르면 meta_id 로 다시 연다
        if meta is None:
            view.message = "넥슨 팀컬러 목록에 없는 팀컬러입니다"
            return
        view.meta = meta
        if meta.get("emblem_url"):
            path = images.fetch_url(meta["emblem_url"], config.CACHE_DIR / "teamcolor_emblems")
            view.emblem_path = str(path) if path else ""
        if self.have is None:
            self._steps(conn, view, meta["id"], today)
        self._players(conn, view, meta["id"], day)

    def _steps(self, conn, view: TeamColorView, tid: int, today: date) -> None:
        steps, sday, fresh = store.load_teamcolor_steps(conn, tid, today, config.TEAMCOLOR_CACHE_DAYS)
        if (not steps or not fresh) and config.WEB_DATA and not self._cancel:
            try:
                _desc, got = teamcolor.fetch_detail(tid)   # 설명 한 줄은 캐시하지 않아 창에도 안 쓴다(열 때마다 달라 보이지 않게)
                store.save_teamcolor_steps(conn, tid, got, today.isoformat())
                steps, sday, fresh = store.load_teamcolor_steps(conn, tid, today, config.TEAMCOLOR_CACHE_DAYS)
            except teamcolor.TeamColorError as e:
                note = self._error_text(e)
                view.message = (f"{note}. 저장된 단계({sday})를 보여 줍니다." if steps else note)
        elif steps and not fresh:
            view.message = f"웹 데이터가 꺼져 있어 저장된 값({sday})을 보여 줍니다"
        view.steps, view.steps_day = steps, sday

    def _players(self, conn, view: TeamColorView, tid: int, day: str) -> None:
        if not config.WEB_DATA:
            view.players, view.players_message = [], config.WEB_DATA_OFF_MSG   # 선수 목록은 캐시가 없다(시세가 매일 바뀐다)
            return
        if self._cancel:
            return
        try:
            got, view.players_done = teamcolor.more_players(tid, self.have or [])
        except teamcolor.TeamColorError as e:
            view.players, view.players_message = [], self._error_text(e)
            return
        view.players = got
        try:   # 카드 캐시(B)의 두 번째 출처 — 실패해도 창은 그린다
            store.save_card_salary(conn, [(p.spid, p.pay) for p in got])
            for p in got:
                if p.prices:
                    store.save_card_prices(conn, p.spid, p.prices, day)
        except sqlite3.Error:
            pass


# ── ELO 그래프 (1.3.1 · 13) — 읽기는 EloLoader(작업 스레드), 그리기는 들고 있는 값으로 ────────────

@dataclass
class EloSeries:
    """EloLoader 가 한 번에 읽은 것 — 계정의 ELO 기록 전부 · 순위 컷 시계열 · 따라가기 상태."""
    req: int                                  # 창이 띄울 때 준 요청 번호 — 늦게 끝난 옛 읽기를 거른다
    rows: list[dict]                          # elo_history(오래된 것부터) — 계정별로 거르지 않고 시즌은 그릴 때
    cuts: dict                                # {순위: [(taken_at ISO, elo)]} — rank.db 가 없으면 {}
    snap_season_start: str | None = None      # 시즌표가 없을 때 쓸 시작(마지막 season_seq 의 첫 스냅숏)
    tracked: bool = False
    track_names: tuple = ()                   # 지금 따라가는 닉네임들(버튼 툴팁)
    club: object = None                       # 55 머리 줄·리포트의 남들 값(core.ClubHead) — rank.db 없음·못 읽음이면 None
    # 57 K3 경기 목록의 상대 점수 — 관문 미달·내 계정 아님·rank.db 없음이면 None(열을 숨긴다). 저장 안 하고 들고만 있는다
    opp_scores: dict | None = None            # {match_id: core.OppScore} — 원본이 남은 14일 경기
    opp_bands: dict | None = None             # {match_id: 순위 구간 상한 | None} — N23 줄(그보다 옛 경기)


class EloLoader(Worker):
    """fifa.db elo_history·elo_track 과 rank.db cut_elo 를 읽는다. rank.db 는 읽기 전용 — 없으면 만들지 않는다.
    opp(57 K3): [(match_id, 경기 시각, 상대)] — 주면 내 계정(trade_state my_ouid + 키 지문)일 때만 상대 점수·N23 구간을 같이 읽는다."""
    WRITES = frozenset({STORE_FIFA})
    elo_ready = Signal(str, object)   # ouid, EloSeries — object 인 이유는 PyQt 규칙 8

    def __init__(self, ouid: str, req: int, opp: list | None = None):
        super().__init__()
        self._ouid, self._req, self._opp = ouid, req, opp
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        rows, tl, cuts, snap, club = [], [], {}, None, None
        scores = bands = None
        mine = False
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                rows = store.elo_history(conn, self._ouid)
                tl = store.track_list(conn)
                if self._opp is not None:
                    ts = store.trade_state(conn)   # N23 과 같은 판정(M3 — 키가 바뀐 확인 전엔 내 계정으로 안 본다)
                    mine = ts.get("my_ouid") == self._ouid and ts.get("key_fp") == store.key_fingerprint(config.API_KEY)
            finally:
                conn.close()
        except Exception:
            pass   # 못 읽으면 빈 그래프 — 다음 신호 때 다시 읽는다
        if self._cancel:
            return
        try:
            r = rankcollect.open_rank_db_ro()
            if r is not None:
                try:
                    cuts = rankcollect.cut_series(r)
                    snap = rankcollect.season_start_by_snapshots(r)
                    # 55 — 내 줄을 남들 목록에서 빼려고 검색 기록의 프로필 번호(없으면 빼지 않고 내 최고점도 안 낸다)
                    my_sn = next((x["profile_sn"] for x in reversed(rows) if x.get("profile_sn")), None)
                    club = core.club_head(r, my_sn)
                    if mine:
                        scores = core.opp_scores(r, self._opp)
                        bands = {k: v[0] for k, v in core.opp_rank_rows(r, self._ouid).items()}
                finally:
                    r.close()
        except Exception:
            pass
        if self._cancel:
            return
        self.elo_ready.emit(self._ouid, EloSeries(
            self._req, rows, cuts, snap, any(t["ouid"] == self._ouid for t in tl),
            tuple(t["nickname"] or t["ouid"][:8] for t in tl), club, scores, bands))


class PredictWorker(Worker):
    """시즌 말 순위 예측(1.3.1 · predict.py) — EloLoader 가 끝난 뒤 그 계정으로. rank.db 는 읽기 전용(없으면 만들지 않음).
    숫자를 내면 fifa.db predictions 에 그날 한 줄(시즌 뒤 대조용). 계산 예외는 그 구역만 "계산하지 못했습니다"."""
    WRITES = frozenset({STORE_FIFA})
    pred_ready = Signal(str, object)   # ouid, (요청 번호, Prediction)

    FAILED = "예측을 계산하지 못했습니다"

    def __init__(self, ouid: str, req: int, elo_rows: list, seasons: list, notice):
        super().__init__()
        self._ouid, self._req = ouid, req
        self._rows, self._seasons, self._notice = elo_rows, list(seasons), notice
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        now = datetime.now()
        try:
            since = (now - timedelta(days=config.PREDICT_RECENT_DAYS + 31)).isoformat(timespec="seconds")
            conn = store.open_db(config.DB_PATH)
            try:
                dates = store.match_dates(conn, self._ouid, since)
            finally:
                conn.close()
            if self._cancel:
                return
            r = rankcollect.open_rank_db_ro()
            try:
                pr = core.predict_for(elo_rows=self._rows, match_dates=dates, rank_conn=r, seasons=self._seasons,
                                      notice=self._notice, now=now)
            finally:
                if r is not None:
                    r.close()
        except Exception as e:  # noqa: BLE001 — 예측 하나 때문에 화면이 죽지 않게
            if not getattr(PredictWorker, "_noted", False):
                PredictWorker._noted = True     # crash.log 에 실행당 한 번만
                crashlog.note("predict", e)
            pr = core.Prediction(False, self.FAILED)
        if self._cancel:
            return
        if pr.ok:
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    store.save_prediction(conn, self._ouid, now, profile_sn=pr.profile_sn,
                                          season_start=pr.season_start.isoformat() if pr.season_start else None,
                                          end_source=pr.end_source, p200=pr.p.get(200, 0.0),
                                          p1000=pr.p.get(1000, 0.0), lo=pr.lo, hi=pr.hi)
                finally:
                    conn.close()
            except sqlite3.Error:
                pass      # 기록 실패는 화면과 무관 — 다음 계산이 그날 줄을 다시 쓴다
        if not self._cancel:
            self.pred_ready.emit(self._ouid, (self._req, pr))


class SquadCmpWorker(Worker):
    """같은 OVR 대비 계산(122 ③ · squadcmp.load_compare) — 1만 명 × 11장이라 약 0.5초(이 PC 실측)로 화면 스레드 예산을 넘는다.
    EloLoader 에 얹지 않는다(_on_elo_ready 는 화면 12곳과 예측 저장까지 다시 한다). rank.db·squads.db 는 읽고 바로 닫는다.
    읽기만 하지만 지우는 동안 squads.db·fifa.db 를 열지 않게 WRITES 로 걸쇠를 본다(DONE.md 3.15.1(122단계) 걸쇠 이름 표)."""
    WRITES = frozenset({STORE_FIFA, STORE_SQUADS})
    ready = Signal(object)   # (요청 번호, 열쇠, SquadCompare | None)

    def __init__(self, req: int, key: tuple, ouid: str | None, nickname: str | None, table_start: datetime | None):
        super().__init__()
        self._req, self._key = req, key
        self._ouid, self._nick, self._table_start = ouid, nickname, table_start
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        out = None
        try:
            fconn = store.open_db(config.DB_PATH)
            try:
                my_sn = None
                if self._ouid:   # EloLoader 와 같은 방법 — 검색 기록의 프로필 번호, 없으면 스냅숏 닉네임
                    rows = store.elo_history(fconn, self._ouid)
                    my_sn = next((x["profile_sn"] for x in reversed(rows) if x.get("profile_sn")), None)
                rconn = rankcollect.open_rank_db_ro()
                try:
                    out = core.squad_compare_load(rconn, config.squads_db_path(), fconn, ouid=self._ouid, my_sn=my_sn,
                                                  nickname=self._nick, table_start=self._table_start, now=datetime.now())
                finally:
                    if rconn is not None:
                        rconn.close()
            finally:
                fconn.close()
        except Exception as e:  # noqa: BLE001 — 한 구역 때문에 화면이 죽지 않게(None = 아무것도 안 낸다)
            if not getattr(SquadCmpWorker, "_noted", False):
                SquadCmpWorker._noted = True
                crashlog.note("squadcmp", e)
        if not self._cancel:
            self.ready.emit((self._req, self._key, out))


class HabitsWorker(Worker):
    """연승·연패 우연 기준(A3 · habits.streak_baseline) — 순서를 200번 섞어 1만 판이면 0.5~0.8초라 화면 스레드 예산
    (0.3초)을 넘는다. 새 검색·범위·시즌이 바뀐 직후 한 번 띄운다(_launch_streak). 요청 번호로 늦은 결과를 버린다.
    계산 예외는 그 구역만 "계산하지 못했습니다"(결과 None)."""
    streak_ready = Signal(object)   # (요청 번호, 캐시 키, StreakBaseline | None, 시작 때 거르기 판본) — object 인 이유는 PyQt 규칙 8

    def __init__(self, req: int, key: tuple, matches: list, fv: int = 0):
        super().__init__()
        self._req, self._key, self._matches = req, key, matches
        # 109 M13 — 시작 때 거르기 판본. core.streak_baseline 은 F 라 도는 동안 표시가 바뀌면 반쯤 다른 묶음으로 센다 →
        # 받는 쪽(_on_streak_ready)이 지금 판본과 다르면 이 결과를 버리고 다시 띄운다
        self._fv = fv
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            out = core.streak_baseline(self._matches, cancelled=lambda: self._cancel)
        except Exception as e:  # noqa: BLE001 — 한 구역 때문에 화면이 죽지 않게
            if not getattr(HabitsWorker, "_noted", False):
                HabitsWorker._noted = True      # crash.log 에 실행당 한 번만
                crashlog.note("habits", e)
            out = None
        if not self._cancel:
            self.streak_ready.emit((self._req, self._key, out, self._fv))


class NotesWriter(Worker):
    """내 메모 쓰기(109 M3) — 줄 하나를 통째로 바꾼다. fifa.db 에 쓰므로 WRITES 를 두어, 저장 공간을 지우는 중이면 start 가 막는다
    (blocked). 화면 스레드는 fifa.db 에 쓰지 않는다. 끝나면 (edit, ok) — 화면이 쥔 값은 성공했을 때만 바꾼다."""
    WRITES = frozenset({STORE_FIFA})
    done = Signal(object)

    def __init__(self, edit: tuple):
        super().__init__()
        self._edit = edit        # (종류, 키, 표시 코드 | None, 메모, 태그)

    def run(self) -> None:
        kind, key, mark, memo, tags = self._edit
        ok = False
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                store.save_note(conn, kind, key, mark=mark, memo=memo, tags=tags)
                ok = True
            finally:
                conn.close()
        except (sqlite3.Error, OSError, ValueError):
            pass
        self.done.emit((self._edit, ok))


class ChipPreviewLoader(Worker):
    """U2 최근 검색 칩 미리보기(109) - 계정마다 최근 config.CHIP_PREVIEW_N 판의 승·무·패. fifa.db 를 읽기 전용으로만 열어 WRITES 가 비었다
    (쓰지 않으니 저장 공간 지우기가 이 스레드를 기다리지 않는다 - 대신 지우는 중이면 스스로 빈 결과를 낸다). 승·무·패는 core F 함수라
    표시한 판 거르기를 따른다. 결과는 (시작 때 거르기 판본, {ouid: (판 수, 승, 무, 패, 섞임)}).
    쓰지는 않지만 WRITES 에 fifa 를 둔다 - 연결을 쥔 채 지우기·복원의 바꿔 끼우기가 시작되면 "busy" 가 된다. WRITES 가 비면
    running_writers 가 못 찾아 기다려 주지 않고 clearing_blocks 도 start 를 막지 않는다(J10 W5 와 같은 함정 · 109 리뷰)."""
    WRITES = frozenset({STORE_FIFA})
    ready = Signal(object)

    def __init__(self, ouids: list, fv: int):
        super().__init__()
        self._ouids, self._fv = list(ouids), fv
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        out: dict = {}
        conn = None
        try:
            if STORE_FIFA in CLEARING or "all" in CLEARING or not config.DB_PATH.exists():
                return
            conn = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True, timeout=config.CHIP_PREVIEW_TIMEOUT_S)
            conn.row_factory = sqlite3.Row
            for ouid in self._ouids:
                if self._cancel or STORE_FIFA in CLEARING or "all" in CLEARING:
                    return
                ms = [m for m in (core.parse_match(d, ouid) for d in
                                  store.load_details(conn, ouid, config.DEFAULT_MATCH_TYPE, config.CHIP_PREVIEW_N)) if m]
                w, d, l = core.wdl(ms)
                out[ouid] = (w + d + l, w, d, l, core.mixed_of_matches(ms))
        except Exception:
            out = {}
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            if not self._cancel:
                self.ready.emit((self._fv, out))


class SimilarLoader(Worker):
    """110 R1 [비슷한 랭커] 재료 — fifa.db 의 팀컬러 단계표(teamcolor_meta·teamcolor_steps)와 랭커 픽이 받아 둔 ouid(ranker_squads)를 읽는다.
    화면 스레드는 fifa.db 를 안 열어서 여기서 읽어 넘긴다. 읽기 전용이지만 연결을 쥔 채 지우기·복원이 시작되면 "busy" 라 WRITES 에 fifa 를 둔다
    (ChipPreviewLoader 와 같은 이유). 지우는 중이면 빈 결과를 낸다 — 화면은 단계 정보 없음으로 그린다. 결과는 (StepTable, {profile_sn: ouid})."""
    WRITES = frozenset({STORE_FIFA})
    ready = Signal(object)

    def __init__(self):
        super().__init__()
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        table, ouids = core.StepTable(), {}
        conn = None
        try:
            if not (STORE_FIFA in CLEARING or "all" in CLEARING or not config.DB_PATH.exists()):
                conn = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True, timeout=config.R1_READ_TIMEOUT_S)
                conn.row_factory = sqlite3.Row
                meta, _fresh = store.load_teamcolor_meta(conn)
                table = core.step_table(meta, store.load_step_members(conn))
                ouids = {sn: r["ouid"] for sn, r in store.ranker_squads(conn).items() if r.get("ouid")}
        except Exception:
            table, ouids = core.StepTable(), {}
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            if not self._cancel:
                self.ready.emit((table, ouids))


class SpecupLoader(Worker):
    """121 [스펙업 순서] 재료 — 내 계정 기준 팀컬러·선발·같은 팀컬러 랭커 선발·저장된 시세와 카드 정보(요청 0 · 읽기만). 상한 없이 랭커 경기 본문을
    읽어 화면 스레드 예산(0.3초)을 넘을 수 있어 작업 스레드에서 돈다. 읽기만 하지만 바꿔 끼우는 동안 연결을 쥐지 않게 WRITES 를 둔다(SimilarLoader 와 같다).
    지우는 중이거나 못 읽으면 None. 결과는 (시작 때 거르기 판본, core.SpecInputs | None) — 받는 쪽은 판본이 다르면 버린다(109 M13)."""
    WRITES = frozenset({STORE_FIFA, STORE_RANK})
    ready = Signal(object)

    def __init__(self, fv: int = 0, manual: tuple[int, ...] = ()):
        super().__init__()
        self._fv = fv
        self._manual = manual
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        out = None
        conn = rconn = None
        try:
            if not (clearing_blocks(self.WRITES) or not config.DB_PATH.exists()):
                conn = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True, timeout=config.R1_READ_TIMEOUT_S)
                conn.row_factory = sqlite3.Row
                rconn = rankcollect.open_rank_db_ro()
                out = core.specup_load(conn, rconn, pick=core.specup_lineup, manual=self._manual)
        except Exception as e:  # noqa: BLE001 — 한 화면 때문에 앱이 죽지 않게
            if not getattr(SpecupLoader, "_noted", False):
                SpecupLoader._noted = True      # crash.log 에 실행당 한 번만
                crashlog.note("specup", e)
            out = None
        finally:
            for c in (conn, rconn):
                if c is not None:
                    c.close()
        if not self._cancel:
            self.ready.emit((self._fv, out))


class SpecupFetchLoader(Worker):
    """121 [스펙업 순서] 받기(specupcollect.run) — 화면이 보이는 동안만. 요청 사이 간격은 취소 이벤트의 wait 라 끊으면 바로 돌아온다
    (끊긴 뒤 기다림 ≤ 도는 요청 하나의 타임아웃). 안내·웹 데이터는 요청마다 다시 본다. 한 요청 = 한 트랜잭션이라 terminate 하지 않는다."""
    WRITES = frozenset({STORE_FIFA, STORE_CARDS})
    progress = Signal(int, int)   # 끝까지 본 카드, 받을 카드
    done = Signal(object)         # specupcollect.Result

    def __init__(self, data, today: date):
        super().__init__()
        self.data = data   # 띄울 때의 재료(core.SpecInputs) — 받는 동안 재료가 바뀌었는지 본다
        self._today = today
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:
        try:
            res = specupcollect.run(config.DB_PATH, self.data.fetch_order, self._today,
                                    cancel=lambda: self._cancel.is_set() or not config.specup_allowed(),
                                    on_progress=self.progress.emit, wait=self._cancel.wait)
        except Exception as e:  # noqa: BLE001 — DB 를 못 여는 등. 다음에 열 때 다시
            res = specupcollect.Result(error=type(e).__name__)
        self.done.emit(res)


def season_span(rank_seasons, snap_start: str | None, now: datetime) -> tuple[datetime, bool]:
    """ELO 그래프의 "지금 시즌" 시작 — 시즌표의 마지막 끝난 시즌 종료 경계(그날 `config.SEASON_CUTOFF_H` 시 · seasons 주의 2) ·
    시즌표가 없으면 스냅숏 season_seq 가 마지막 것과 같은 첫 스냅숏 · 둘 다 없으면 최근 ELO_FALLBACK_DAYS 일.
    → (시작, 시즌을 아는가). 마지막 대체 길이면 False — 화면은 그 70일을 "시즌" 이라 부르지 않는다(66 R2)."""
    ended = [s.end_at for s in rank_seasons if s.end_at <= now]
    if ended:
        return max(ended), True
    if snap_start:
        try:
            return datetime.fromisoformat(snap_start), True
        except ValueError:
            pass
    return now - timedelta(days=config.ELO_FALLBACK_DAYS), False


def elo_season_start(rank_seasons, snap_start: str | None, now: datetime) -> datetime:
    return season_span(rank_seasons, snap_start, now)[0]


def season_title(start: datetime, known: bool) -> str:
    """그래프 제목 꼬리 — "지금 시즌 (MM/DD~)" · 시즌을 모르면 "최근 70일"(66 R2)."""
    return f"지금 시즌 ({start:%m/%d}~)" if known else f"최근 {config.ELO_FALLBACK_DAYS}일"


def elo_pace_text(p) -> str:
    """[지난 시즌과 견주기] 표 아래 글 — 지난 시즌 저장 범위 · 지난 시즌 마지막 점수(날마다 견준 값은 표 `elo_pace_rows`)."""
    if p is None:
        return "시즌표가 없어 시즌끼리 견줄 수 없습니다."
    lines = []
    if not any(a is not None for _k, a, _b in p.curve):
        lines.append("이번 시즌 점수 기록이 아직 없습니다.")
    if p.state == "none":
        lines.append("견줄 지난 시즌이 시즌표에 없습니다.")
    elif p.state == "empty":
        lines.append("지난 시즌 점수 기록이 없습니다. 점수는 검색하거나 따라가기로 수집한 날만 남습니다.")
    else:
        if p.prev_from and p.prev_from > 1:
            d = p.prev_from_date
            lines.append(f"지난 시즌 점수는 {d.month}월 {d.day}일({p.prev_from}일째)부터 저장되어 있습니다.")
        if p.prev_days is not None and p.prev_final is not None:
            lines.append(f"지난 시즌({p.prev_span.label})은 {p.prev_days}일 동안 이어졌고 마지막 점수는 {p.prev_final:,.2f}점입니다.")
    return "<br>".join(lines)


def prediction_line(pr) -> str:
    """[점수·예측] 그래프 아래 예측 한 줄 — 예상 200위 컷(80% 범위)과 내 점수까지의 차이. 컷을 못 냈으면 빈 글."""
    cut = pr.cuts.get(200)
    if cut is None:
        return ""
    m, a, b = cut
    text = f"시즌 말 예상 200위 컷은 {m:,.0f}점(80% 범위 {a:,.0f}~{b:,.0f}점)입니다."
    if pr.need is not None:
        gap = pr.need                        # 표본 문턱이 아니라 점수 차 — test_rules WEAK_ALLOW 에 이유
        mine = m - gap                       # 예측에 쓴 지금 점수(predict.need = 예상 컷 중앙값 − 그 점수)
        text += (f" 내 점수 {mine:,.0f}점에서 <b>{gap:,.0f}점 더 필요</b>합니다." if gap > 0
                 else f" 내 점수 {mine:,.0f}점으로 <b>{-gap:,.0f}점 여유</b>가 있습니다.")
    return text


ELO_PACE_COLUMNS = ["견주는 기준", "이번 시즌", "지난 시즌", "차이"]


def _pace_cell(elo, rank, day: int | None = None) -> str:
    """요약 표 한 칸 — 점수 · 순위(점수는 있는데 순위가 없으면 1만 위 밖). 기록이 없으면 "기록 없음"."""
    if elo is None:
        return "기록 없음" if day is None else f"{day}일째 기록 없음"
    head = f"{day}일째 " if day is not None else ""
    return f"{head}{elo:,.2f}점 · " + (f"{rank:,}위" if rank is not None else "1만 위 밖")


def _rank_gap(cur, prev) -> str:
    """순위 차 — 숫자가 작을수록 앞이다."""
    d = prev - cur
    return f"{d:,}위 앞섭니다" if d > 0 else (f"{-d:,}위 뒤집니다" if d < 0 else "순위가 같습니다")


def _pace_gap(r) -> str:
    if r.prev_elo is None:
        return "—"
    out = f"{r.elo - r.prev_elo:+,.2f}점"
    if r.rank is not None and r.prev_rank is not None:
        out += f" · {_rank_gap(r.rank, r.prev_rank)}"
    return out


def _span_move(pair, rank_pair) -> str:
    if pair is None:
        return "기록이 하루 이하"
    a, b = pair
    out = f"{a:,.0f} → {b:,.0f}점({b - a:+,.0f})"
    if rank_pair is not None:
        out += f" · {rank_pair[0]:,} → {rank_pair[1]:,}위"
    return out


ELO_REACH_COLUMNS = ["점수", "이번 시즌", "지난 시즌", "차이"]
ELO_DIFF_FMT = {"점수": "{:+,.0f}점", "순위": "{:+,.0f}위"}   # 차이 막대 위 끝 글자


@dataclass
class CmpDay:
    """견주기 그래프 한 점(3.16.3) — 이번 시즌 날 k 대 지난 시즌 날 k_prev. 일수 기준이면 k_prev == k 이고 pct 는 None.
    그래프·차이 막대·툴팁·고른 구간·빠른 구간이 모두 이 목록 하나를 본다(검토 R1·R2 — 따로 짝지으면 서로 어긋났다)."""
    k: int
    cur: float
    prev: float | None
    k_prev: int
    rank: int | None = None
    prev_rank: int | None = None
    pct: int | None = None
    label: str = ""


ELO_AXES = ("진행률", "일수")   # 견주기 가로축(3.16.3) — 이름으로 저장한다


def elo_cmp_days(p, length: int | None, by_pct: bool) -> list[CmpDay]:
    """`EloPace` → 이번 시즌 기록이 있는 날마다 견줄 짝. by_pct 면 같은 진행률의 지난 시즌 날(`elo_progress_pairs`), 아니면 같은 날째.
    100% 를 넘은 날(공지보다 늦게 이어진 시즌)은 글자가 모두 "100%" 로 겹치지 않게 넘은 날 수를 붙인다(검토 R8)."""
    if p is None:
        return []
    today = p.curve[-1][0] if p.curve else 0   # 오늘 = 경과일 · 그 뒤 날은 지난 시즌 값만(3.16.4)
    if by_pct:
        out = []
        for x in core.elo_progress_pairs(p, length, through=length):   # 100% 까지 — 사용자 "지난시즌은 100퍼까지"
            if x.cur is None and x.k <= today:
                continue
            pct = core.share_pct(x.k, length)
            label = f"{pct}%" if x.k <= length else f"100%+{x.k - length}일"
            out.append(CmpDay(x.k, x.cur, x.prev, x.k_prev, x.cur_rank, x.prev_rank, pct, label))
    else:
        rk = {k: (r, rb) for k, r, rb in p.ranks}
        out = [CmpDay(k, a, b, k, *rk.get(k, (None, None)), None, f"{k}일") for k, a, b in p.curve if a is not None]
        for k in range(today + 1, (p.prev_days or 0) + 1):              # 일수는 지난 시즌 마지막 날까지
            b, rb = p.prev_by_day.get(k, (None, None))
            out.append(CmpDay(k, None, b, k, None, rb, None, f"{k}일"))
    while out and out[-1].cur is None and out[-1].prev is None:      # 지난 기록도 없는 끝은 그릴 것이 없다
        out.pop()
    return out


def cmp_last_cur(days: list) -> int:
    """이번 시즌 값이 있는 마지막 칸(오늘) — 3.16.4 부터 뒤에 지난 시즌만 있는 칸이 붙는다. 없으면 마지막 칸."""
    return next((i for i in range(len(days) - 1, -1, -1) if days[i].cur is not None), len(days) - 1)


def elo_axis_note(p, length: int | None) -> str:
    """진행률을 골랐는데 일수로 돌아갈 때 한 줄(P4 · R5). 지난 시즌이 시즌표에 없으면 표 아래 글이 이미 말해서 비운다."""
    if p is None or p.state == "none":
        return ""
    if not length:
        return "이번 시즌 종료일을 몰라 진행률 대신 시즌 시작부터 며칠째로 견줍니다."
    if not p.prev_days:
        return "지난 시즌 길이를 몰라 진행률 대신 시즌 시작부터 며칠째로 견줍니다."
    return ""


def elo_cmp_tip(view: str, k: int, v: float, m: float | None, d: float | None, r: int | None, rb: int | None,
                cur_day: date | None = None, prev_day: date | None = None, k_prev: int | None = None,
                pct: int | None = None, estimated: bool = False) -> str:
    """견주기 그래프·차이 막대의 그날 한 줄 — 두 시즌의 실제 날짜와 실제 값 · 차이 · 두 시즌 순위. 순위 칩의 v·m 은 −순위다.
    3.16.2 사용자 "실제 점수로 표기되어서 그 점수를 비교" — 날짜를 붙여 'N일째' 가 두 시즌에서 언제였는지 보인다.
    pct 를 주면(3.16.3 진행률 기준) 머리가 진행률이고 두 시즌의 날째를 따로 적는다 — 짝지은 날이 서로 다르다."""
    def when(day):
        return f"{day.month}/{day.day} " if day is not None else ""
    if v is None:                            # 오늘 뒤 칸(3.16.4) — 지난 시즌 값만 있다
        cur, gap = "아직", ""
        prev = (f"{-m:,.0f}위" if view == "순위" else f"{m:,.2f}점") if m is not None else "기록 없음"
    elif view == "순위":
        cur, prev = f"{-v:,.0f}위", (f"{-m:,.0f}위" if m is not None else "기록 없음")
        gap = _rank_gap(int(-v), int(-m)) if m is not None else ""
    else:
        cur, prev = f"{v:,.2f}점", (f"{m:,.2f}점" if m is not None else "기록 없음")
        gap = f"차이 {d:+,.2f}점" if d is not None else ""
    if pct is not None:                      # 글자(가로축과 같은 "100%+1일")를 받으면 그대로 · 숫자면 "N%"
        head = pct if isinstance(pct, str) else f"{pct}%"
        out = (f"{head}{' (추정 길이)' if estimated else ''} · 이번 시즌 {k}일째 {when(cur_day)}{cur}"
               f" · 지난 시즌 {k_prev}일째 {when(prev_day)}{prev}")
    else:
        out = f"{k}일째 · 이번 시즌 {when(cur_day)}{cur} · 지난 시즌 {when(prev_day)}{prev}"
    out += f" · {gap}" if gap else ""
    if view != "순위" and v is None:
        out += f" · 지난 시즌 순위 {rb:,}위" if rb is not None else ""
    elif view != "순위" and (r is not None or rb is not None):
        prev_rank = f"{rb:,}위" if rb is not None else ("1만 위 밖" if m is not None else "—")   # 기록은 있는데 순위가 없으면 밖
        out += f" · 순위 {f'{r:,}위' if r is not None else '1만 위 밖'} / {prev_rank}"
    return out


def _reach_cell(k, before: bool, missing: str, pct: int | None = None) -> str:
    if k is None:
        return missing
    if pct is not None:                      # 기록 첫날이면 % 도 확정이 아니다
        return f"진행률 {pct}% 이전({k}일째 이전)" if before else f"진행률 {pct}%({k}일째)"
    return f"{k}일째 이전" if before else f"{k}일째"


def elo_reach_rows(ms, prev_known: bool = True, by_pct: bool = False) -> list[list[str]]:
    """[점수별 도달] 표(`sessions.elo_milestones`) — 높은 점수부터. 기록이 그날부터라 실제 날을 모르면 "N일째 이전".
    지난 시즌 기록이 아예 없으면(prev_known 거짓) "닿지 못함" 이 아니라 "기록 없음".
    by_pct(3.16.3 P6)면 "진행률 N%(k일째)" 로 적고 차이는 화면에 적은 두 % 의 차이(%p · 검토 R10)."""
    rows = []
    for m in ms:
        g, unit, same = (m.gap_pp, "%p", "같은 진행률입니다") if by_pct else (m.gap, "일", "같은 날입니다")
        gap = "—" if g is None else (f"{g}{unit} 늦습니다" if g > 0 else f"{-g}{unit} 빠릅니다" if g < 0 else same)
        cp, pp = (m.cur_pct, m.prev_pct) if by_pct else (None, None)
        rows.append([f"{m.score:,}점", _reach_cell(m.cur, m.cur_before, "아직", cp),
                     _reach_cell(m.prev, m.prev_before, "닿지 못함" if prev_known else "기록 없음", pp), gap])
    return rows


def elo_pace_rows(s, by_pct: bool = False) -> list[list[str]]:
    """[지난 시즌과 견주기] 비교 요약 표(`sessions.elo_pace_summary`) — 같은 일수 · 같은 진행률 · 고른 구간. 낼 줄이 없으면 빈 목록.
    by_pct 면 고른 구간의 평균 차이가 진행률 짝끼리라 글도 그렇게(검토 R1)."""
    rows = []
    if s.same_day is not None:
        r = s.same_day
        rows.append([f"같은 일수({r.k}일째)", _pace_cell(r.elo, r.rank), _pace_cell(r.prev_elo, r.prev_rank), _pace_gap(r)])
    if s.progress is not None:
        r = s.progress
        label = f"같은 진행률({r.share * 100:.0f}%{', 추정' if r.estimated else ''})"
        rows.append([label, _pace_cell(r.elo, r.rank, r.k), _pace_cell(r.prev_elo, r.prev_rank, r.k_prev), _pace_gap(r)])
    if s.span is not None:
        sp = s.span
        gap = f"{'같은 진행률' if by_pct else '같은 날'} 평균 {sp.gap:+,.0f}점({sp.pairs}일)" if sp.pairs else "—"
        rows.append([f"고른 구간({sp.lo}~{sp.hi}일째)", _span_move(sp.cur, sp.cur_rank), _span_move(sp.prev, sp.prev_rank), gap])
    return rows


BAND_NOTE = "띠는 검색하거나 수집할 때 적은 값 사이입니다. 실제 하루 폭보다 좁을 수 있습니다."


def day_band(lo: float, hi: float, n: int) -> tuple[float, float] | None:
    """그날 적은 점들의 최저~최고(66 U3) — 점이 둘 이상이고 폭이 있는 날만(점 하나면 폭 0 띠가 선과 겹친다)."""
    return (lo, hi) if n >= 2 and hi > lo else None


def enhance_row(step, total: float) -> list[str]:
    """강화 비용 표 한 줄 — 게이지를 못 채운 조합은 재료 칸에 적는다."""
    mats = step.materials
    text = " + ".join(f"OVR {c.ovr} × {c.count}" for c in mats.cards)
    if mats.gauge < 100:
        text += f" (게이지 {mats.gauge:.0f}%)"
    return [f"{step.grade}강 → {step.grade + 1}강", f"{step.success_pct:g}%", text, enhance_won(mats.cost),
            enhance_won(step.protect_cost) if step.protected else "-", enhance_won(step.attempt_cost),
            enhance_won(step.mean_cost), enhance_share(step.mean_cost, total)]


def enhance_share(part: float, total: float) -> str:
    share = 100 * part / total if total else 0.0
    return "1% 미만" if 0 < share < 0.5 else f"{share:.0f}%"


def enhance_chance_text(chance: float) -> str:
    """이 금액으로 끝날 확률 글 — 흉내의 끝을 넘겨도 "100%" 라고 적지 않는다(천장이 없다)."""
    if chance >= 0.995:
        return "99% 넘게"
    if chance < 0.005:
        return "1% 미만"
    return f"{chance * 100:.0f}%"


def enhance_guard_text(est) -> str:
    """제목 줄의 보호 글 — 일부 구간만 보호면 어디부터인지 적는다."""
    guarded = [s.grade for s in est.steps if s.protected]
    if not guarded:
        return "보호 없음"
    fell = any(not s.protected and s.grade >= core.ENHANCE_PROTECT_FROM for s in est.steps)
    return f"100% 보호({guarded[0]}강 도전부터 · 시세의 {est.protect_pct}%)" if fell else f"100% 보호(시세의 {est.protect_pct}%)"


def enhance_good(text: str) -> str:
    """긍정 강조(사용자 2026-11-06 — 긍정 초록 · 부정 빨강). 글 자체로도 뜻이 읽히게 쓴다."""
    return f"<span style='color:{T.GOOD}'>{text}</span>"


def enhance_bad(text: str) -> str:
    return f"<span style='color:{T.BAD}'>{text}</span>"


def enhance_head_html(name: str, est, priced_at: str = "") -> str:
    """맨 위 — 누구·어디까지 · 시세 시각 + 준비 기준 금액(좋고 나쁨이 아니라 색 없이 굵게)."""
    q = core.ENHANCE_EXPECT_Q
    budget = est.budget_at(q)
    if not est.costs:
        big = f"평균 <b>{enhance_won(est.mean_cost)}</b> · 시도가 너무 많아 확률별 금액은 낼 수 없습니다"
    elif budget is None:
        big = f"평균 <b>{enhance_won(est.mean_cost)}</b> · {q}% 금액은 낼 수 없습니다"
    else:
        big = f"약 <b>{enhance_won(budget)}</b>이면 {q}% 확률로 붙습니다"
    when = f" · 시세 {basis_text(BASIS_FETCHED, priced_at)}" if priced_at else ""
    return (f"<b>{html.escape(name)}</b> {est.start}강 → {est.target}강 · {enhance_guard_text(est)}{when}"
            f"<br><span style='font-size: {T.PX_XL}px;'>{big}</span>")


def enhance_compare_line(est, alt) -> str:
    """보호 켠 값과 끈 값 — 더 싼 결론은 초록, 더 비싼 쪽 금액은 빨강. 보호가 안 걸리는 구간·클래스면 같은 값이라 빈 글."""
    if alt is None or abs(alt.mean_attempts - est.mean_attempts) < 1e-9:
        return ""
    on, off = (est, alt) if any(s.protected for s in est.steps) else (alt, est)
    label = "보호 안 하면" if alt is off else "100% 보호하면"
    gap = off.mean_cost - on.mean_cost
    verdict = f"보호하는 쪽이 평균 {enhance_rough(gap)} 싸다" if gap > 0 else f"보호 안 하는 쪽이 평균 {enhance_rough(-gap)} 싸다"
    amount = enhance_rough(alt.mean_cost)
    amount = enhance_bad(amount) if alt.mean_cost > est.mean_cost else enhance_good(amount)
    return f"{label} 평균 {amount} · 평균 {enhance_count_text(alt.mean_attempts)}: <b>{enhance_good(verdict)}</b>"


def enhance_top_step_line(est) -> str:
    """돈이 가장 많이 드는 강화 한 줄 — 표를 다 안 읽어도 보이게. 단계가 하나면 뻔해서 안 적는다."""
    if len(est.steps) < 2 or est.mean_cost <= 0:
        return ""
    top = max(est.steps, key=lambda s: s.mean_cost)
    return f"비용의 <b>{enhance_share(top.mean_cost, est.mean_cost)}</b>가 {top.grade}강 → {top.grade + 1}강에서 나옵니다"


def enhance_best_line(est, best) -> str:
    """평균이 가장 싼 보호 시작 — 지금 고른 값과 평균이 같으면 안 적는다. 평균만 본 값이라 횟수를 같이 적는다."""
    if best is None or est.mean_cost - best[1].mean_cost < 1:
        return ""
    pf, cheap = best
    label = f"{pf}강부터" if pf is not None else "보호 안 함"
    return (f"평균이 가장 싼 보호 시작: <b>{enhance_good(label)}</b>(평균 {enhance_rough(cheap.mean_cost)}"
            f" · 평균 {enhance_count_text(cheap.mean_attempts)})")


def enhance_summary_html(est, alt=None, best=None) -> str:
    """맨 위 금액 아래 글 — 평균(몇 % 자리인지)·횟수 · 기준 안과 넘긴 쪽 · 가장 비싼 강화 · 비율 범위 · 보호 켠/끈 값 · 가장 싼 보호 · 참고 시세."""
    chance = est.chance_within(round(est.mean_cost))
    at = f"({enhance_chance_text(chance)} 확률)" if chance is not None else ""
    lines = [f"평균 <b>{enhance_won(est.mean_cost)}</b>{at} · 평균 {enhance_count_text(est.mean_attempts)}"
             f" · 재료 {enhance_won(est.mean_material)} · 보호 {enhance_won(est.mean_protect)}"]
    q = core.ENHANCE_EXPECT_Q
    inside, tail = est.within_mean(q), est.tail_mean(q)
    if tail is not None:
        lines.append(f"{q}% 안에 끝나면 평균 {enhance_good(enhance_won(inside))} · 넘긴 {100 - q}%는 평균 {enhance_bad(enhance_won(tail))}")
    for extra in (enhance_top_step_line(est),):
        if extra:
            lines.append(extra)
    if est.rate_range is not None:
        low, high = core.ENHANCE_RANGE_PCTS
        lines.append(f"7강까지 보호 비율이 {low}~{high}%면 평균 {enhance_won(est.rate_range[0])} ~ {enhance_won(est.rate_range[1])}")
    for extra in (enhance_compare_line(est, alt), enhance_best_line(est, best)):
        if extra:
            lines.append(extra)
    if est.path_total is not None and est.target_price is not None:
        # 어느 쪽이 싸다고 판정하지 않는다 — 앱은 매물이 있는지 모르고, 매물이 없어서 강화하는 사람이 많다(사용자 2026-11-06)
        lines.append(f"{est.start}강 시세 + 강화 {enhance_won(est.path_total)} · 참고: {est.target}강 시세 {enhance_won(est.target_price)}")
    return "<br>".join(lines)


def enhance_won(v: float) -> str:
    """강화 비용 금액 — 1의 자리까지(사용자 2026-11-06). "3만 9,210" · "1억 9,900만" · "1,000" · "359조 4,350억". 줄여 적으면 표에서 재료비 + 보호비 ≠ 1회 비용이 됐다."""
    n = round(v)
    jo, rest = divmod(n, 10 ** 12)
    eok, rest = divmod(rest, 10 ** 8)
    man, one = divmod(rest, 10 ** 4)
    parts = [f"{jo:,}조"] if jo else []
    if eok:
        parts.append(f"{eok:,}억")
    if man:
        parts.append(f"{man:,}만")
    if one or not parts:
        parts.append(f"{one:,}")
    return " ".join(parts)


def enhance_rough(v: float) -> str:
    """보호 안 한 평균처럼 아주 큰 금액 — 1조부터는 조까지만. 끝자리는 믿을 수 없는 숫자다(실측: 분수로 풀면 3,594억 회 중 앞 다섯 자리까지만 같다)."""
    return f"약 {round(v / 10 ** 12):,}조" if v >= 10 ** 12 else enhance_won(v)


def enhance_count_text(v: float) -> str:
    """평균 시도 수 — 1억 회부터는 억까지만."""
    return f"약 {round(v / 10 ** 8):,}억 회" if v >= 10 ** 8 else f"{v:,.0f}회"


def enhance_tries_text(n: int) -> str:
    """시도 횟수 칸(87 V3) — "30회" · "200만 회" · "10억 회"(표 칸은 1·2·3·5 × 10^k 라 끝자리가 없다)."""
    for unit, name in ((10 ** 8, "억"), (10 ** 4, "만")):
        if n >= unit and n % unit == 0:
            return f"{n // unit:,}{name} 회"
    return f"{n:,}회"


def enhance_try_chance_text(p: float) -> str:
    """닿을 수 없는 횟수(시작에서 목표까지 칸 수보다 적다)는 "0%" — "1% 미만" 과 갈라 적는다."""
    return "0%" if p <= 0 else enhance_chance_text(p)


def enhance_chance_html(amount: int, chance: float) -> str:
    """예산 칸 결과 — 기준 이상이면 초록, 절반 아래면 빨강."""
    text = f"{enhance_won(amount)}이면 {enhance_chance_text(chance)} 확률로 붙습니다"
    if chance * 100 >= core.ENHANCE_EXPECT_Q:
        return enhance_good(text)
    return enhance_bad(text) if chance * 100 < core.ENHANCE_BUDGET_QS[0] else text


def combo_index(cb, data) -> int:
    """콤보에서 이 값(==)의 줄 번호 · 없으면 -1. 날짜·시즌처럼 파이썬 객체를 담은 콤보는 findData 로 찾지 않는다 — 값이 아니라
    같은 객체인지로 견줘, 값이 같은 새 객체를 못 찾는다(가계부에 두 번째 들어가면 날짜 칸이 비었다 · 3.11.1 까지)."""
    return next((i for i in range(cb.count()) if cb.itemData(i) == data), -1)


def won_text(v: int) -> str:
    """구단가치 큰 글자 — "134억 5,440만"(만 아래는 버림 · 1억 밑이면 "5,440만")."""
    eok, man = divmod(int(v) // 10 ** 4, 10 ** 4)
    if not eok:
        return f"{man:,}만"
    return f"{eok:,}억" + (f" {man:,}만" if man else "")


def elo_daily_points(rows: list[dict], start: datetime) -> list[dict]:
    """시작 이후 줄을 하루 한 점으로 — 같은 날 둘이면 늦은 것(검색·스냅숏 출처 무관). 오래된 것부터.
    점마다 그날 적은 값들의 lo·hi·n 도 싣는다(66 U3 띠 — 선은 그대로 그날 마지막 값)."""
    by_day: dict = {}
    vals: dict = {}
    for r in rows:
        try:
            t = datetime.fromisoformat(r["taken_at"])
        except (TypeError, ValueError):
            continue
        if t < start or r.get("elo") is None:
            continue
        vals.setdefault(t.date(), []).append(r["elo"])
        cur = by_day.get(t.date())
        if cur is None or t >= cur["at"]:
            by_day[t.date()] = {**r, "at": t}
    return [{**by_day[d], "lo": min(vals[d]), "hi": max(vals[d]), "n": len(vals[d])} for d in sorted(by_day)]


def team_value_daily(rows: list[dict], start: datetime) -> list[tuple[date, int, int, int, int]]:
    """55 V1 — 시작 이후 elo_history.team_value 를 하루 한 점(그날 마지막 값)으로. 값이 빈 줄(옛 버전·못 읽음)은 건너뛴다.
    → (날, 마지막, 그날 최저, 최고, 점 수) — 뒤 셋은 66 U3 띠."""
    by_day: dict = {}
    vals: dict = {}
    for r in rows:
        v = r.get("team_value")
        try:
            t = datetime.fromisoformat(r["taken_at"])
        except (TypeError, ValueError, KeyError):
            continue
        if t < start or not v:
            continue
        vals.setdefault(t.date(), []).append(int(v))
        cur = by_day.get(t.date())
        if cur is None or t >= cur[0]:
            by_day[t.date()] = (t, int(v))
    return [(d, by_day[d][1], min(vals[d]), max(vals[d]), len(vals[d])) for d in sorted(by_day)]


def team_value_spikes(vals: list[float]) -> set[int]:
    """구단가치에서 앞뒤 날과 견주어 혼자 튀는 점의 번호(3.16.5). 양쪽 이웃보다 모두 낮고 작은 쪽의 (1−비율)배 밑이거나,
    모두 높고 큰 쪽의 (1+비율)배 위인 점만 — "작은 이웃보다 비율 넘게 벗어나면" 은 튀는 점의 이웃까지 걸었다(12-06 실데이터).
    양 끝 점은 이웃이 하나라 안 본다(마지막 날 진짜로 크게 바뀐 값을 숨기지 않게)."""
    r = config.TEAM_VALUE_SPIKE_RATIO
    out = set()
    for i in range(1, len(vals) - 1):
        a, v, b = vals[i - 1], vals[i], vals[i + 1]
        if v < min(a, b) * (1 - r) or v > max(a, b) * (1 + r):
            out.add(i)
    return out


def team_value_series(pts: list[tuple]) -> tuple[list[tuple], list[str] | None]:
    """team_value_daily 의 점 → (그릴 점, 튀는 값이 있으면 점마다 말풍선 · 없으면 None).
    튀는 점은 선·축·띠에서 빼고, 그 날짜를 덮는 가장 가까운 남은 점의 말풍선 끝에 붙인다(그래프가 값 None 을 못 받는다).
    말풍선 앞부분은 tips 를 안 줄 때 그래프가 쓰는 글과 같게 만든다 — 축 글자는 그리기 쪽에서 채운다(fmt 자리)."""
    spikes = team_value_spikes([t[1] for t in pts])
    kept = [t for i, t in enumerate(pts) if i not in spikes]
    if not spikes:
        return kept, None
    notes: dict[int, list[str]] = {}
    for i in sorted(spikes):
        d = pts[i][0]
        k = min(range(len(kept)), key=lambda j: abs((kept[j][0] - d).days))
        notes.setdefault(k, []).append(f"{d:%m/%d} 튀는 값 {won_text(pts[i][1])}(그리지 않음)")
    return kept, [" · ".join(notes.get(j, [])) for j in range(len(kept))]


def _step_decimals(step: float) -> int:
    """눈금 간격을 겹치지 않게 적을 소수 자리(최대 3) — 구단가치는 한 시즌 폭이 몇 억 안 되면 간격이 0.25억 같은 값이라
    정수로 적으면 "12,345억" 이 두 번 찍힌다(55 조각 ③ 리뷰)."""
    frac = f"{step:.3f}".rstrip("0").split(".")[1]
    return len(frac)


def group_formation_stats(stats: list, how: str) -> list:
    """상대 포메이션별 승패(stats.FormationStat)를 랭커 화면과 같은 묶기(rankmeta.formation_group)로 합친다(55 F1).
    묶은 줄은 자리 그림이 없다(positions 빔) · 경기 많은 순."""
    acc: dict[str, object] = {}
    for f in stats:
        key = core.formation_group(f.formation, how) or core.blank_label("formation", how)
        g = acc.get(key)
        if g is None:
            acc[key] = replace(f, formation=key, positions=())
        else:
            g.games += f.games
            g.win += f.win
            g.draw += f.draw
            g.lose += f.lose
    return sorted(acc.values(), key=lambda s: -s.games)


# ── 55 구단 머리 줄(대시보드 맨 위 — H1~H6) · 점수 리포트(점수·예측 탭 — R1~R3) ─────────────────────────────
# 남들 값은 EloLoader 가 rank.db 에서 읽어 EloSeries.club 에(J4) · 내 값은 여기서 · 늘 이번 시즌(대시보드 빠른 범위와 무관).
# 둘 중 늦게 온 신호(경기 받기 끝 · elo_ready)가 대시보드를 다시 그린다 — 그 전엔 그 칸만 "—".

CLUB_LATE = "다음 시즌부터(이번 시즌은 수집이 늦게 시작)"
CLUB_NO_SN = "내 프로필을 아직 모릅니다. 검색하면 채워집니다"


def _peak_rank(rows: list[dict], at) -> int | None:
    """그 시각(±1시간) 내 점수 기록의 순위 — elo_season 엔 순위 열이 없다(H4)."""
    best = None
    for r in rows:
        try:
            gap = abs((datetime.fromisoformat(r["taken_at"]) - at).total_seconds())
        except (TypeError, ValueError):
            continue
        if gap <= 3600 and r.get("rank") and (best is None or gap < best[0]):
            best = (gap, r["rank"])
    return best[1] if best else None


def season_rows(wins: list, season_start: datetime) -> tuple[list, bool]:
    """이번 시즌 줄과 "시즌 첫 경기부터 저장됐나" — 머리 줄 H6 과 FC 카드(66 G5 · M3·M15)가 같은 줄·같은 판정을 쓴다."""
    season = [w for w in wins if w.when >= season_start]
    return season, bool(season) and season[0].when <= season_start + timedelta(days=config.N12_START_DAYS)


def season_word(known: bool) -> str:
    """시즌을 모를 때(시즌표·스냅숏 없음 — 66 R2) "시즌" 대신 쓰는 말."""
    return "이번 시즌" if known else f"최근 {config.ELO_FALLBACK_DAYS}일"


def rank_reward(pts: list[dict], today: date) -> tuple[int | None, int | None]:
    """지금 등수로 본 시즌 말 순위 보상 — (등수 | None(1만 위 밖·모름), FC | None(보상권 밖))."""
    rank = pts[-1].get("rank") if pts else None
    if not rank:
        return None, None
    return rank, next((fc for cap, fc in core.reward_brackets(today) if rank <= cap), None)


def club_cells(*, wins: list, rows: list[dict], pts: list[dict], club, season_start: datetime, today: date,
               mixed: bool, known: bool) -> list[tuple[str, str, str, str]]:
    """머리 칸 여덟 — (제목, 큰 글자, 작은 글자, 툴팁). 대시보드는 순서가 아니라 제목으로 찾는다(65 M1 배치). wins = 저장 경기(core.win_divisions) · rows = 내 elo_history ·
    pts = 지금 시즌 하루 점(elo_daily_points) · club = core.ClubHead 또는 None(rank.db 없음·아직 안 읽음)."""
    out = []
    season, from_start = season_rows(wins, season_start)
    saved_note = "" if from_start else " · 저장 시작 뒤부터"
    # 시즌을 모르면(R2 · M16) 최근 70일을 "시즌" 이라 부르지 않는다 — 제목은 대시보드가 찾는 열쇠라 그대로 두고 작은 글에
    span_note = "" if known else f" · {season_word(False)}(시즌 모름)"
    no_club = "랭킹 수집을 켜면 보입니다" if not config.RANK_COLLECT else "다음 수집 뒤부터"
    # H1 어제
    yday = today - timedelta(days=1)
    ds = core.club_day(wins, yday)
    delta = core.day_delta([(p["at"].date(), p["elo"]) for p in pts], yday)
    out.append(("어제", f"{delta:+,.0f}점" if delta is not None else "—",
                f"{ds.win}승 {ds.draw}무 {ds.lose}패 · {ds.rate(mixed):.1f}% · {ds.fc:,} FC" if ds.games else "어제 경기 없음",
                f"어제({yday:%m-%d}, 이 PC 날짜 0~24시) 기준입니다. 점수 변화는 어제 마지막 기록에서 그 앞 마지막 기록을 뺀 값입니다."))
    # H2 지금 200위까지
    cut, me = (club.cut if club else None), (pts[-1] if pts else None)
    if cut is None or me is None:
        out.append((f"지금 {config.HEAD_TOP_CUT}위까지", "—", no_club if cut is None else "내 점수 기록이 없습니다", ""))
    else:
        gap = cut - me["elo"]
        out.append((f"지금 {config.HEAD_TOP_CUT}위까지", f"+{gap:,.2f}점" if gap > 0 else f"{config.HEAD_TOP_CUT}위 안",
                    f"{config.HEAD_TOP_CUT}위 {cut:,.2f} · 내 {me['elo']:,.2f}({me['at']:%m/%d})",
                    "마지막 수집의 순위 점수 − 내 마지막 점수 기록(예측 탭의 시즌 말 컷과 다른 '지금' 값)"))
    # H3 구단가치 등수
    mine_tv = next(((r["team_value"], "검색 때") for r in reversed(rows) if r.get("team_value")), None)
    if mine_tv is None and club is not None and club.my_value:
        mine_tv = (club.my_value, "마지막 수집")
    src_tip = "넥슨 데이터센터 구단가치입니다. 실제로 뛴 11명 시세 합으로 다시 센 값과는 다릅니다."
    if club is None or not club.values:
        out.append(("구단가치 등수", "—", no_club, src_tip))
    elif not club.me_known:
        out.append(("구단가치 등수", "—", CLUB_NO_SN, src_tip))
    elif club.my_value is None:
        out.append(("구단가치 등수", "—", f"{config.RANK_TIERS[-1]:,}위 밖(등수 없음)", src_tip))
    elif mine_tv is None:
        out.append(("구단가치 등수", "—", "내 구단가치 기록이 없습니다", src_tip))
    else:
        n = len(club.values) + 1
        out.append(("구단가치 등수", f"{core.rank_of(club.values, mine_tv[0]):,}등",
                    f"{n:,}명 중 · {short_bp(mine_tv[0])}({mine_tv[1]})", src_tip))
    # H4 시즌 최고점 — 내 기록과 수집 기록 중 높은 쪽
    best = None
    for r in rows:
        try:
            t = datetime.fromisoformat(r["taken_at"])
        except (TypeError, ValueError):
            continue
        if t >= season_start and r.get("elo") is not None and (best is None or r["elo"] > best[0]):
            best = (r["elo"], t, r.get("rank"))
    if club is not None and club.peak is not None and club.peak_at and (best is None or club.peak > best[0]):
        at = datetime.fromisoformat(club.peak_at)
        best = (club.peak, at, _peak_rank(rows, at))
    if best is None:
        out.append(("시즌 최고점", "—", "점수 기록이 없습니다", ""))
    else:
        out.append(("시즌 최고점", f"{best[0]:,.2f}", (f"#{best[2]:,} " if best[2] else "") + f"({best[1]:%m.%d})" + span_note,
                    "검색·따라가기 기록과 랭킹 수집(하루 한 번) 중 높은 쪽입니다. 하루 안 최고점은 놓칠 수 있습니다."))
    # H5 챔스·슈챔 달성 판수
    ch = core.first_reach(wins, season_start, core.CHAMPION_DIVISION_ID)
    sc = core.first_reach(wins, season_start, core.SUPER_CHAMPION_DIVISION_ID)
    big = " · ".join(f"{name} {f.games:,}판" for name, f in (("챔스", ch), ("슈챔", sc)) if f) or "챔스 아직"
    small = []
    # 저장이 시즌 처음부터가 아니면 내 판수는 덜 센 값 — 넥슨 누적인 남들과 견주면 '빠르게' 로 기운다(조각 ② 리뷰 [중])
    if club is not None and ch is not None and ch.from_start:
        if club.champ_hidden or club.champ_median is None:
            small.append("남들 비교는 " + CLUB_LATE if club.champ_hidden else "남들 기록 없음")
        else:
            d = ch.games - club.champ_median
            small.append(f"남들 중앙 {club.champ_median:,.0f}판보다 {abs(d):,.0f}판 {'느리게' if d > 0 else '빠르게'}")
    if ch is not None and not ch.from_start:
        small.append("저장 시작 뒤부터" + (" · 남들 비교 없음" if club is not None else ""))
    elif ch is not None and ch.gap:
        small.append("중간에 빈 곳 있음")
    out.append(("챔스·슈챔 달성", big, (" · ".join(small) or "이번 시즌 첫 경기부터 센 판수") + span_note,
                "시즌 첫 경기부터 그 등급 첫 경기까지 친 판수(그 경기 포함) · 슈챔은 경기 기록의 등급으로만"
                " · 남들 값은 첫 달성을 확인한 수집 시각의 누적이라 최대 하루치 많다"))
    # H6 시즌 FC
    wr = core.win_rewards(season)
    if club is None:
        small = "등수는 " + no_club
    elif club.fc_hidden:
        small = "등수는 " + CLUB_LATE
    elif not from_start:
        small = "등수 없음(내 FC 를 덜 셌다)"   # 남들은 넥슨 누적 — 견주면 등수가 실제보다 나쁘게 나온다(조각 ② 리뷰 [중])
    elif not club.me_known:
        small = CLUB_NO_SN
    elif not club.me_in_fc:
        small = f"{config.RANK_TIERS[-1]:,}위 밖(등수 없음)"
    else:
        lo, hi, n = core.fc_rank_range(club, wr.fc)
        small = (f"{lo:,}등" if lo == hi else f"{lo:,}~{hi:,}등") + f" / {n:,}명"
    out.append(("시즌 FC", f"{wr.fc:,} FC", small + saved_note + span_note,
                "내 FC 는 저장 경기의 등급으로 센 값 · 남들은 랭킹 화면 칸으로 추정한 범위(챔스 이상 승리 15~20)라 등수도 범위"))
    # 65 M1 — 오늘(H1 과 같은 식을 오늘 날짜로) · 랭킹 점수(내 마지막 점수 기록 — H2 의 "내" 값을 큰 글자로)
    ts = core.club_day(wins, today)
    tdelta = core.day_delta([(p["at"].date(), p["elo"]) for p in pts], today)
    out.append(("오늘", f"{tdelta:+,.0f}점" if tdelta is not None else "—",
                f"{ts.win}승 {ts.draw}무 {ts.lose}패 · {ts.rate(mixed):.1f}% · {ts.fc:,} FC" if ts.games else "오늘 경기 없음",
                f"오늘({today:%m-%d}, 이 PC 날짜 0시부터) 기준입니다. 점수 변화는 오늘 마지막 기록에서 그 앞 마지막 기록을 뺀 값입니다."))
    out.append(("랭킹 점수", f"{me['elo']:,.2f}" if me else "—",
                f"{me['at']:%m/%d %H:%M} 기록" if me else "내 점수 기록이 없습니다",
                "검색·따라가기·랭킹 수집 중 마지막 점수 기록"))
    return out


def season_score_report(pts: list[dict], rows: list[dict], season_start: datetime):
    """하루 점(pts)과 elo_history 줄로 점수 리포트(habits.score_report) — 점수 탭 리포트와 대시보드 총평(57 K6)이 같이 쓴다."""
    # 첫날 0시부터 — 하루 점의 시각(그날 마지막 기록)부터 자르면 첫날 앞 기록의 최고점을 놓친다(무승부 뺀 승률과 같은 시작)
    since = datetime.combine(pts[0]["at"].date(), datetime.min.time()) if pts else season_start
    marks = []
    for r in rows:
        try:
            t = datetime.fromisoformat(r["taken_at"])
        except (TypeError, ValueError):
            continue
        if t >= since and r.get("elo") is not None:
            marks.append((t.date(), r["elo"]))
    return core.score_report([(p["at"].date(), p["elo"]) for p in pts], marks)


def drawdown_headline(rep, club) -> str | None:
    """57 K6 의 낙폭 자리 — 내 최대 낙폭이 같은 구간(최고점 ±R2_BAND) 사람들 중앙보다 깊을 때만(55 R2 재료 그대로)."""
    if rep is None or club is None or not rep.max_dd or rep.dd_peak is None:
        return None
    band = core.dd_band(club.peaks_dd, rep.peak)
    if band is None or rep.max_dd <= band[0]:
        return None
    return (f"한때 {rep.dd_peak:,.0f}점에서 {rep.dd_peak - rep.max_dd:,.0f}점까지 떨어진 적이 있습니다."
            f" 같은 구간 {band[1]:,}명의 중앙 낙폭 −{band[0]:,.0f}점보다 깊습니다.")


def score_report_lines(pts: list[dict], rows: list[dict], wins: list, club, season_start: datetime) -> list[str]:
    """점수·예측 탭 그래프 아래 리포트(R1~R3) — 하루 점이 R_MIN_POINTS 미만이면 빈 목록(침묵). 무승부 뺀 승률은
    점수 기록과 같은 구간(첫 점부터)으로 — 시즌 전체 승률과 기록 뒤 점수 변화를 견주면 서로 다른 기간이다."""
    rep = season_score_report(pts, rows, season_start)
    if rep is None:
        return []
    lines = [f"<b>시즌 평균 {rep.avg:,.0f}점</b> · 지금 {rep.now:,.0f}점({rep.now - rep.avg:+,.0f})"]
    if rep.dd_peak is not None and rep.dd_day is not None:
        dd = (f"{rep.dd_peak:,.0f}점에서 {rep.dd_peak - rep.max_dd:,.0f}점까지 −{rep.max_dd:,.0f}점({rep.dd_day:%m.%d} 바닥)"
              f" · 시즌 최고 {rep.peak:,.0f}점({rep.peak_day:%m.%d})")
    else:
        dd = f"하락 없음 · 시즌 최고 {rep.peak:,.0f}점({rep.peak_day:%m.%d})"
    band = core.dd_band(club.peaks_dd, rep.peak) if club is not None else None
    if band is not None:
        dd += f" · 같은 구간(최고점 ±{config.R2_BAND}) {band[1]:,}명 중앙 −{band[0]:,.0f}점"
    lines.append(f"<b>가장 깊었던 하락은?</b> {dd}. 하루에 한 점만 남겨서 하루 안의 낙폭은 작게 나옵니다.")
    up = f"오른 날 {rep.up_days / rep.steps * 100:.0f}%" if rep.steps else ""
    dr = core.decisive_rate(wins, datetime.combine(rep.first_day, datetime.min.time()))
    verdict = ""
    if dr is not None:
        verdict = (f" · 무승부 뺀 승률 {dr[0]:.1f}%({dr[1]:,}판) → "
                   + ("오르는 구간" if dr[0] > 50 else "내리는 구간" if dr[0] < 50 else "제자리"))
    lines.append(f"<b>점수가 오르는 구간인가?</b> 하루 평균 {rep.day_avg:+,.1f}점 · {up}{verdict}"
                 ". 점수는 승패로만 움직여서, 무승부를 뺀 승률 50%가 오르고 내리는 경계입니다.")
    if rep.first_day > (season_start + timedelta(days=config.N12_START_DAYS)).date():
        lines.append(f"기록 시작 {rep.first_day:%m-%d} 부터")
    return lines


SQUAD_CMP_TONE = {"good": T.GOOD, "bad": T.BAD}


def squad_cmp_lines(res) -> list[str]:
    """같은 OVR 대비(122 ③) — 점수 탭 묶음의 글 줄. 자료가 없으면(토글 꺼짐·지움) 빈 목록 → 묶음째 숨긴다.
    못 견주면 숫자 대신 까닭 한 줄. 색은 둘째 줄(판수가 비슷한 사람) 안 백분위로만(SquadCompare.tone)."""
    if res is None or res.state == squadcmp.NO_DATA:
        return []
    st = res.state
    if st == squadcmp.NO_SNAP:
        return ["랭킹 수집 자료가 없어 견주지 않습니다."]
    if st == squadcmp.NOT_RANKED:
        return ["1만 위 안에 있을 때만 견줄 수 있습니다."]
    if st == squadcmp.SEASON:
        return [f"시즌이 시작한 지 {config.SQUAD_CMP_SEASON_DAYS}일이 지나면 보입니다."]
    if st == squadcmp.GATE:
        return [f"자료를 모으는 중입니다. 선발 {res.lineup_pct:.0f}%, 카드 정보 {res.card_pct:.0f}%를 모았습니다."]
    if st == squadcmp.NO_LINEUP:
        return ["내 선발에 아직 정보가 없는 카드가 있어 견주지 않습니다." if res.lineup_why == "cards"
                else f"최근 {config.SQUAD_CMP_KEEP_DAYS}일 안에 감독모드 경기가 없어 견주지 않습니다."]
    mine = f"내 스쿼드 OVR(마지막 경기) {res.my_ovr:.1f}"
    if st == squadcmp.FEW:
        return [f"{mine}. 같은 OVR {res.my_cell} 구간에 {res.n:,}명뿐이라 견주지 않습니다."]
    col = SQUAD_CMP_TONE.get(res.tone, T.TEXT)
    first = (f"<b>1만 위 안 같은 OVR {res.n:,}명 평균 {res.mean:,.0f}점보다 {res.delta:+,.0f}점</b>"
             f", 위에서 {res.top_pct}%입니다.")
    if res.mean2 is None:
        first += " 판수 차이가 섞인 값입니다."
    lines = [first]
    if res.mean2 is not None:
        lo = res.my_games * config.SQUAD_CMP_GAMES_LO
        hi = res.my_games * config.SQUAD_CMP_GAMES_HI
        lines.append(f"판수가 비슷한({lo:,.0f}~{hi:,.0f}판) {res.n2:,}명과 견주면 "
                     f"<b style='color:{col}'>{res.delta2:+,.0f}점</b>, 그 안에서 위 {res.top2}%입니다.")
    tail = basis_text(BASIS_FETCHED, res.snap_at)
    lines.append(f"<span style='color:{T.TEXT_DIM}'>{mine}, OVR {res.my_cell} 구간"
                 + (f", 점수는 랭킹 수집 {tail}" if tail else "") + "</span>")
    return lines


def squad_cmp_dash(res) -> str:
    """대시보드 리포트 카드 아래 한 줄 — 견준 값이 있을 때만(까닭 글은 점수 탭에만)."""
    if res is None or res.state != squadcmp.OK:
        return ""
    col = SQUAD_CMP_TONE.get(res.tone, T.TEXT)
    second = (f", 판수가 비슷한 {res.n2:,}명보다 <b style='color:{col}'>{res.delta2:+,.0f}점</b>"
              if res.mean2 is not None else "")
    return (f"<span style='color:{T.TEXT_DIM}'>같은 OVR</span> 1만 위 안 OVR {res.my_cell} 구간 {res.n:,}명 평균보다 "
            f"<b>{res.delta:+,.0f}점</b>{second}")


def rank_tier_index(rank: int | None) -> int:
    """순위 → RANK_TIERS 구간 번호(0 이 맨 위). 1만 위 밖·모름은 len(RANK_TIERS)."""
    if rank is None:
        return len(config.RANK_TIERS)
    for i, t in enumerate(config.RANK_TIERS):
        if rank <= t:
            return i
    return len(config.RANK_TIERS)


def rank_tier_label(idx: int) -> str:
    tiers = config.RANK_TIERS
    if idx >= len(tiers):
        return f"{tiers[-1] // 10000}만 위 밖" if tiers[-1] % 10000 == 0 else f"{tiers[-1]:,}위 밖"
    lo = 1 if idx == 0 else tiers[idx - 1] + 1
    return f"{lo:,}~{tiers[idx]:,}위"


def rank_tier_change_text(points: list[dict]) -> str:
    """순위 구간 변화 한 줄 — 지금 구간 + 바로 앞 기록 하나와 비교(알림이 아니라 지난 값 표시).
    points 는 지금 시즌 안의 점이라 하나뿐이면(새 시즌 첫 기록) 비교하지 않는다."""
    if not points:
        return ""
    now_i = rank_tier_index(points[-1].get("rank"))
    text = f"지금 {rank_tier_label(now_i)} 구간"
    if now_i >= len(config.RANK_TIERS):
        text = f"지금 {rank_tier_label(now_i)}"
    if len(points) < 2:
        return text
    prev = points[-2]
    prev_i = rank_tier_index(prev.get("rank"))
    when = prev["at"].strftime("%m/%d")
    if prev_i == now_i:
        return f"{text} · 지난 기록({when})과 같은 구간"
    way = "올라옴" if now_i < prev_i else "내려옴"
    return f"{text} · 지난 기록({when}) {rank_tier_label(prev_i)}에서 {way}"


class SeasonLoader(Worker):
    """감독모드 랭킹 시즌표를 백그라운드로 받아 온다(데이터센터 스크래핑).

    한 번의 GET 이라 금방 끝나지만, 넥슨이 느리거나 점검 중이면 몇 초씩
    걸릴 수 있어 UI 스레드에서 부르면 안 된다. 실패해도 조용히 지나간다 —
    시즌 기능만 못 쓰고 판수 기준 화면은 그대로 돌아가야 한다.
    """
    WRITES = frozenset({STORE_FIFA})

    loaded = Signal(object)  # list[sn.Season] — object 인 이유는 MatchLoader.finished_ok

    def run(self) -> None:
        try:
            items = sn.fetch_seasons()
        except sn.SeasonError:
            return
        try:
            conn = store.open_db(config.DB_PATH)  # DB 는 스레드마다 따로
            try:
                store.save_seasons(conn, items)
            finally:
                conn.close()
        except Exception:
            pass  # 캐시 저장 실패가 이번 화면까지 막을 이유는 없다
        self.loaded.emit(items)


class RankCollectWorker(Worker):
    """랭킹 수집 한 회차(rankcollect.collect)를 UI 스레드 밖에서."""
    WRITES = frozenset({STORE_FIFA, STORE_RANK})
    progress = Signal(int, int)  # 읽은 쪽, 전체 쪽
    done = Signal(object)        # rankcollect.Outcome

    def __init__(self):
        super().__init__()
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            out = rankcollect.collect(cancel=self._cancel, progress=self.progress.emit,
                                      ended_season=_ended_season())
        except Exception as e:  # DB 를 못 여는 등 — 수집 하나 때문에 크래시 로그가 쌓이면 안 된다
            out = rankcollect.Outcome("failed", f"수집 중 오류: {e}")
        self.done.emit(out)


class RankMaintWorker(Worker):
    """rank.db 정리 한 번(rankcollect.maintenance) — 지우기 조건 · 메타 처리 · 원본 정리 · (켤 때) VACUUM · WAL 비우기.
    **화면 스레드는 rank.db 에 쓰지 않는다**(2.3.1 — 메타 처리의 긴 트랜잭션 뒤에서 창이 15초 굳었다): 토글의 켜짐 사본도 여기서."""
    WRITES = frozenset({STORE_RANK})
    done = Signal(object)   # dict — maintenance 결과

    def __init__(self, vacuum: bool = False, enabled: tuple | None = None):
        super().__init__()
        self.vacuum, self.enabled = vacuum, enabled   # enabled = (켬, 이유) — 토글이 준다
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            if self.enabled is not None:
                rankcollect.sync_enabled_copy(*self.enabled)
            out = rankcollect.maintenance(vacuum=self.vacuum, cancel=self._cancel)
        except Exception as e:  # rank.db 를 못 여는 등 — 정리 하나 때문에 크래시 로그가 쌓이지 않게(다음 확인에 다시)
            out = {"error": f"{type(e).__name__}: {e}"}
        self.done.emit(out)


def collect_outcome_text(out) -> tuple[str, bool]:
    """수집 결과 → (상태줄 글, 오래 보여야 하나). 알릴 게 없으면 ("", False)."""
    k = out.kind
    if k == "ok":
        return f"랭킹 수집 완료: {out.rows:,}명", False
    if out.disabled_by_block:
        return "넥슨이 랭킹 목록 요청을 계속 막아 랭킹 수집을 껐습니다. [정보]에서 다시 켤 수 있습니다", True
    if out.fail_notice:
        return f"랭킹 수집이 여러 번 연속 실패했습니다. {out.message} · 간격을 늘려 다시 시도합니다", True
    if k in ("failed", "blocked"):
        return f"랭킹 수집 실패: {out.message}. 나중에 다시 시도합니다", False
    if k == "offline":
        return "랭킹 수집: 연결이 안 돼 다음 확인 때 다시 합니다", False
    if k in ("straddle", "locked"):
        return f"랭킹 수집: {out.message}", False
    return "", False  # disabled · cancelled · fresh · same(멈춰 있음은 [정보] 에만)


# 84 G3 — 게임이 켜져 있으면 앱이 스스로 하는 넥슨 요청을 쉰다: 예약 셋(랭킹 수집 · 구단주 분포 · 카드 정보) · 보이는 오픈API 로더
# (랭커 픽 · 특성) · 매시간 정리. 사용자가 누른 것(검색 · 팀컬러 창 · [계산] · 업데이트)은 막지 않는다. 근거는 gameguard 머리말
# (11-06 강제 종료 — 개발 도구가 초당 40번 요청하던 때 · 원인은 확인 못 했다). 판정은 이름 목록만, 못 읽으면 켜짐.
GAME_CHECK = gameguard.game_running   # 테스트가 바꿔 끼운다
_GAME = {"on": False}                 # 감시가 고친다 — 재할당 전역 대신 dict(이름 import 해도 같은 값을 본다)


MY_ACCOUNT_CHIP = "내 계정"   # 최근 검색 칩 맨 앞(108 C)
GAME_SKIP_CHECK_MSG = "게임이 켜져 있어 새 경기 확인을 쉬었습니다."
GAME_STOP_CHECK_MSG = "게임이 켜져 있어 새 경기 확인을 멈췄습니다."


def game_paused() -> bool:
    return _GAME["on"]


class GameWatch(QObject):
    """GAME_CHECK_S 마다 게임이 켜졌나 본다(화면 스레드 · 이름 목록 한 번이라 싸다). 바뀔 때만 changed."""

    changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(config.GAME_CHECK_S * 1000)
        self._timer.timeout.connect(self.poll)

    def start(self) -> None:
        self.poll()
        self._timer.start()

    def poll(self) -> None:
        try:
            on = bool(GAME_CHECK())
        except Exception:  # noqa: BLE001 — 모르면 켜짐(쉬는 쪽)
            on = True
        if on != _GAME["on"]:
            _GAME["on"] = on
            self.changed.emit(on)


def on_game_changed(shell, on: bool) -> None:
    """게임이 켜졌다 → 도는 자동 요청을 멈춘다(각자 이어 받게 돼 있다). 꺼졌다 → 미룬 것을 다시 본다."""
    for s in (shell.sched, shell.owner_sched, shell.card_sched, shell.squad_sched):
        if s is not None:
            (s.pause if on else s.resume)()
    win = shell.window
    if win is not None and not getattr(win, "_quitting", False):
        if on:
            win.stop_api_loaders()
            win.pause_startup_check()    # 108 C — 도는 켤 때 확인만(사용자 검색 · DB 읽기는 그대로)
        else:
            win.start_visible_api_loader()
            win.resume_startup_check()


class RankCollectScheduler(QObject):
    """랭킹 수집 예약(1.1.1) — 켤 때와 RANK_CHECK_EVERY_MIN 마다 간격이 지났는지 보고, 지났으면 그 시각
    +5~50분(rankcollect.pick_start) 무작위에 한 번 돌린다. 예약은 하나만(planned) — 1시간 확인이 겹쳐 두 번 잡지 않게.
    타이머가 늦게 터지면(절전 복귀) 그 자리에서 시작하지 않고 지금 기준으로 다시 고른다.
    도는 조건은 매번 본다: 안내 동의 · 웹 데이터 · 수집 토글(rankcollect.collect 도 .env 를 다시 읽어 한 번 더 막는다)."""

    status = Signal(str, bool)   # 상태줄 글, 오래 보여야 하나
    outcome = Signal(object)     # 끝난 회차(rankcollect.Outcome)
    maintained = Signal(object)  # 끝난 정리(rankcollect.maintenance 결과 dict) — 창이 rank.db 화면을 무효화

    def __init__(self, parent=None, now_fn=datetime.now):
        super().__init__(parent)
        self._now = now_fn
        self._check_timer = QTimer(self)
        self._check_timer.setInterval(config.RANK_CHECK_EVERY_MIN * 60 * 1000)
        self._check_timer.timeout.connect(self.check)
        self._start_timer = QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.timeout.connect(self._fire)
        self.planned: datetime | None = None
        self.worker: RankCollectWorker | None = None
        # 정리(2.3.1) — 켤 때 한 번(VACUUM 포함) · 1시간 확인마다 · 끄는 길 · 동의 직후. 하나씩 — 돌 때 온 요청은 끝난 뒤 한 번
        self.maint: RankMaintWorker | None = None
        self._maint_next: dict | None = None
        self._run_after_maint = False
        self._vacuum_after_game = False   # 켤 때 게임 중이라 미룬 VACUUM — 게임이 꺼지면(resume)

    @staticmethod
    def can_run() -> bool:
        return not config.notice_needed() and config.WEB_DATA and config.RANK_COLLECT and not game_paused()

    def running(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def maint_running(self) -> bool:
        return self.maint is not None and self.maint.isRunning()

    def start(self) -> None:
        self._check_timer.start()
        if game_paused():
            self._vacuum_after_game = True   # 정리 안에 예측 되짚기 요청이 있다(B8) — 게임이 꺼지면
            return
        self.maintain(vacuum=True)   # 앱 켤 때 — 메타 따라잡기 · 원본 정리(수집이 꺼져 있어도 — R12) · 옛 흔적 VACUUM
        self.check(maint=False)

    def pause(self) -> None:
        """게임이 켜졌다(84 G3) — 예약을 지우고 도는 회차를 멈춘다(그 회차는 버린다 · 게임이 꺼지면 다시). 정리는 끊지 않는다."""
        self._start_timer.stop()
        self.planned = None
        self._run_after_maint = False
        if self.running():
            self.worker.cancel()

    def resume(self) -> None:
        vacuum, self._vacuum_after_game = self._vacuum_after_game, False
        self.maintain(vacuum=vacuum)   # 끝나면 _on_maint_done 이 예약을 다시 본다

    def maintain(self, vacuum: bool = False, enabled: tuple | None = None) -> None:
        """작업 스레드에서 rank.db 정리. 지우기 조건은 상태로 판정하므로(rankcollect.purge_person_if_needed) 놓친 요청은
        다음 1시간 확인이 그대로 잡는다 — 여기선 겹쳐 돌지 않게만."""
        if self.maint_running():
            nxt = self._maint_next or {"vacuum": False, "enabled": None}
            self._maint_next = {"vacuum": nxt["vacuum"] or vacuum,
                                "enabled": enabled if enabled is not None else nxt["enabled"]}
            return
        w = RankMaintWorker(vacuum, enabled)
        w.done.connect(self._on_maint_done)
        self.maint = w
        w.start()

    def _on_maint_done(self, out) -> None:
        self.maintained.emit(out)
        nxt, self._maint_next = self._maint_next, None
        if nxt is not None:
            self.maintain(**nxt)
            return
        if self._run_after_maint:
            self._run_after_maint = False
            self.run_now()
        else:
            self.check(maint=False)   # 켜짐 사본이 바뀌었을 수 있다(토글) — 예약을 다시 본다

    def check(self, maint: bool = True) -> None:
        if maint and not game_paused():
            self.maintain()
        if not self.can_run() or self.planned is not None or self.running():
            return
        try:
            # 읽기 전용 — 화면 스레드는 rank.db 에 쓰지 않는다(스키마도). 아직 없으면 첫 수집 차례
            conn = rankcollect.open_rank_db_ro()
            if conn is None:
                due = True
            else:
                try:
                    due = rankcollect.is_due(conn, self._now())
                finally:
                    conn.close()
        except Exception:
            return  # rank.db 를 못 열면 다음 확인에
        if due:
            self._plan()

    def _plan(self) -> None:
        now = self._now()
        self.planned = rankcollect.pick_start(now)
        self._start_timer.start(max(0, int((self.planned - now).total_seconds() * 1000)))

    def _fire(self) -> None:
        planned, self.planned = self.planned, None
        if planned is None or not self.can_run() or self.running():
            return
        if not rankcollect.start_still_valid(planned, self._now()):
            self.check()  # 늦게 터졌다 — 지금 시각 기준으로 다시 고른다
            return
        self.run_now()

    def run_now(self) -> None:
        if self.maint_running():
            self._run_after_maint = True   # 같은 잠금을 다툰다 — 정리가 끝난 뒤 바로(잠김으로 한 시간 밀리지 않게)
            return
        self.worker = RankCollectWorker()
        self.worker.progress.connect(lambda d, n: self.status.emit(f"랭킹 수집 {d} / {n}쪽…", False))
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _on_done(self, out) -> None:
        text, important = collect_outcome_text(out)
        if text:
            self.status.emit(text, important)
        self.outcome.emit(out)

    def stop(self, wait_ms: int = 3000) -> None:
        """예약을 지우고 도는 회차를 멈춘다(토글 끔·기록 지우기). 1시간 확인은 그대로 — 다시 켜면 거기서 잡는다."""
        self._start_timer.stop()
        self.planned = None
        self._run_after_maint = False
        w = self.worker
        if w is not None and w.isRunning():
            w.cancel()
            if not w.wait(wait_ms):
                w.terminate()
                w.wait(1000)
        m = self.maint
        if m is not None and m.isRunning():
            # 정리는 끊지 않는다(terminate 금지 — VACUUM·트랜잭션 도중일 수 있다). 스냅숏 사이에서 멈추고 기다린다
            m.cancel()
            m.wait(wait_ms * 3)

    def shutdown(self, fast: bool = False) -> list:
        """끝낼 때(quit_app). fast 면 기다리지 않고 멈춤 요청만 → 아직 도는 스레드(호출부가 합계 시간만 기다린다)."""
        self._check_timer.stop()
        self._maint_next = None
        if not fast:
            self.stop()
            return []
        self._start_timer.stop()
        self.planned = None
        left = []
        for w in (self.worker, self.maint):
            if w is not None and w.isRunning():
                w.cancel()  # 한 트랜잭션이라 끊겨도 반쪽 스냅숏·반쪽 처리가 안 남는다
                left.append(w)
        return left


class OwnerDistLoader(Worker):
    """구단주 분포 바퀴 한 호출(ownerdist.run_round)을 UI 스레드 밖에서 — 몇 시간 걸린다. 끊으면 도는 한 명만 버리고
    바퀴는 running 으로 남는다(다음 틱에 이어 받는다). rank.db 는 표본을 뽑는 동안만 연다(rank_open)."""
    WRITES = frozenset({STORE_FIFA, STORE_RANK})
    done = Signal(object)   # ownerdist.RoundResult

    def __init__(self):
        super().__init__()
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        key = config.API_KEY   # 시작 때 키 — 키가 바뀌면 save_api_key 가 토글을 끄고 예약이 이 로더를 멈춘다
        try:
            res = ownerdist.run_round(config.DB_PATH, None, lambda: FCOnlineAPI(key, cache_dir=config.CACHE_DIR),
                                      cancel=self._cancel.is_set, rank_open=rankcollect.open_rank_db_ro)
        except Exception as e:  # noqa: BLE001 — DB 를 못 여는 등. 메시지엔 남의 닉네임이 URL 로 실릴 수 있어 종류만
            res = ownerdist.RoundResult(error=type(e).__name__)
        self.done.emit(res)


class OwnerDistScheduler(QObject):
    """구단주 분포 예약(49단계 ③) — 셸 수명(tray.AppShell 이 쥔다): --tray 로 창 없이도 돌고, 로더가 창 밖이라 숨긴 창의
    메모리 내려놓기(busy_for_release)와 무관하다. 랭커 픽·특성·검색·거래 로더와 **엮지 않는다** — 양보·우선순위 사슬 없음
    (서비스 키 초당 약 20 ≪ 한도 500 · 검색마다 끊으면 한 명분을 버려 바퀴 상한에 닿는다. ROADMAP "조각 ③ 설계").

    OWNER_DIST_TICK_S 마다 tick = sync(start=True): .env 를 디스크에서 다시 읽어(손 수정·다른 실행본)
    - 전제(동의 10·웹 데이터·랭킹 수집)가 꺼졌으면 로더를 멈추고 **받은 분포까지** 지운다
    - 토글·키가 꺼졌으면 로더를 멈추고 진행 바퀴만 off(받아 둔 분포는 남는다)
    - 켜져 있고 ownerdist.should_run 이면 로더 시작(화면 스레드의 fifa.db 읽기 한 번).
    지우기는 로더가 돌면 그 끝(_on_done)에서 — 돌던 저장과 겹치지 않게. 상태로 판정하므로 놓친 지우기는 다음 틱이 잡는다."""

    round_done = Signal(object)   # ownerdist.RoundResult
    dist_changed = Signal()       # 새 done 분포 — 창이 칩·문장을 다시 그린다(③b)
    switched_off = Signal(str)    # 스스로 껐다 — 사유(ownerdist.OFF_REASON_TEXT 의 키)

    def __init__(self, parent=None, now_fn=datetime.now):
        super().__init__(parent)
        self._now = now_fn
        self._timer = QTimer(self)
        self._timer.setInterval(config.OWNER_DIST_TICK_S * 1000)
        self._timer.timeout.connect(self.tick)
        self.loader: OwnerDistLoader | None = None
        self._purge: bool | None = None   # 로더가 끝난 뒤 지울 것 — True 전부 · False 진행 바퀴만 · None 없음
        self._quitting = False
        self._mixed = False   # 옛 done 바퀴 섞기(_mix_pending)를 마쳤나

    def running(self) -> bool:
        return self.loader is not None and self.loader.isRunning()

    def start(self) -> None:
        self._timer.start()

    def tick(self) -> None:
        if not self._quitting and not CLEARING:   # 지우는 중엔 화면 스레드의 fifa.db 열기도 미룬다(57 K9 — 다음 틱에)
            self.sync(start=True)

    def sync(self, start: bool = False) -> None:
        """설정이 바뀌었다(전제 꺼짐 길 sync_ranker_pick_data · [정보] 토글 · 키 바꿈) — 바로 맞춘다.
        start 면 받을 차례일 때 로더도 띄운다(틱 · 토글을 켰을 때)."""
        if not self._mixed and not self.running():
            self._mix_pending()   # 토글·전제 분기 앞 — 토글을 끈 사용자에게 남은 옛 분포도 섞는다(50단계 6회차 Y2)
        gate = config.read_owner_dist()
        if gate is None:
            return   # .env 를 못 읽었다 — 모르는 상태에서 지우지 않는다
        prereq, on = gate
        if not (prereq and on):
            self._stop_and_purge(everything=not prereq)
            return
        if start and not self.running() and not self._quitting and not game_paused():
            self._maybe_start()

    def pause(self) -> None:
        """게임이 켜졌다(84 G3) — 도는 한 명분만 버리고 바퀴는 running 으로 남는다(게임이 꺼지면 이어 받는다)."""
        if self.running():
            self.loader.cancel()

    def resume(self) -> None:
        self.tick()

    def _mix_pending(self) -> None:
        """옛 버전이 끝낸 done 바퀴를 한 번 섞는다(store.owner_dist_mix_pending) — 성공하면 이 프로세스에서 다시 안 본다.
        새 버전이 끝내는 바퀴는 owner_round_end 가 그 자리에서 섞는다."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                store.owner_dist_mix_pending(conn)
            finally:
                conn.close()
        except sqlite3.Error:
            return   # 잠김 — 다음 틱에
        self._mixed = True

    def _stop_and_purge(self, everything: bool) -> None:
        if self.running():
            self._purge = everything if self._purge is None else (self._purge or everything)
            self.loader.cancel()
            return
        self._do_purge(everything)

    def _do_purge(self, everything: bool) -> None:
        try:
            ownerdist.purge(config.DB_PATH, everything=everything, now=self._now())
        except sqlite3.Error:
            pass   # 잠김 — 지울 것은 상태로 남아 다음 틱이 다시 본다

    def _maybe_start(self) -> None:
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                due = ownerdist.should_run(conn, self._now())
            finally:
                conn.close()
        except sqlite3.Error:
            return   # 다음 틱에
        if not due:
            return
        w = OwnerDistLoader()
        w.done.connect(self._on_done)
        self.loader = w
        w.start()

    def _on_done(self, res) -> None:
        self.round_done.emit(res)
        pending, self._purge = self._purge, None
        if pending is not None:
            self._do_purge(pending)
            return
        if self._quitting:
            return
        on_at = config.OWNER_DIST_ON
        reason = ""
        if on_at:
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    reason = ownerdist.off_reason_after(conn, res, on_at)
                finally:
                    conn.close()
            except sqlite3.Error:
                reason = ""   # 다음 바퀴 끝에 다시 본다
        if reason:
            try:
                config.set_owner_dist(False, reason)
            except OSError:
                reason = ""   # .env 를 못 썼다 — 켜진 채, 다음 바퀴 끝에 다시
            else:
                self._do_purge(False)   # 끈 것과 같다 — 429 로 멈춘 진행 바퀴는 off
                self.switched_off.emit(reason)
        if res.result == "done":
            self.dist_changed.emit()

    def purge_all(self) -> None:
        """[정보 › 저장 공간]의 구단주 분포 지우기(57 K9 ⑥) — 진행 바퀴와 받은 분포 전부. 로더가 돌면 그 끝에서(겹치지 않게).
        토글은 그대로 — 켜져 있으면 다음 틱이 새 바퀴를 시작한다."""
        self._stop_and_purge(everything=True)

    def halt_for_delete(self) -> None:
        """[수집 기록 지우기]가 rank.db 파일을 지우기 **전에**(수집을 끈 뒤) — 전제 꺼짐으로 멈추고(분포 지우기는 로더 끝에서)
        잠깐 기다린다. 로더는 표본을 뽑는 몇 ms 동안만 rank.db 를 열고, 멈춤 요청 뒤 첫 확인에서 돌아온다 — 그 사이에 지우면
        윈도우가 삭제를 막아 "다른 실행본이 열고 있어"로 잘못 안내했다(③a 리뷰). 도는 요청(타임아웃 10초)까지 다 기다리지는
        않는다 — 그때는 rank.db 가 이미 닫혀 있다.
        .env 를 못 읽으면 sync 가 아무것도 안 한다 — 수집은 이 프로세스에서 이미 껐으니 멈춤만은 직접(지우기는 다음 틱)."""
        self.sync()
        w = self.loader
        if w is not None and w.isRunning():
            w.cancel()
            w.wait(config.OWNER_DIST_HALT_WAIT_MS)

    def shutdown(self, fast: bool = False) -> list:
        """끝낼 때(quit_app) — 진행 바퀴는 running 으로 남는다(다음 실행이 이어 받는다). fast 면 멈춤 요청만 → 아직 도는 스레드."""
        self._quitting = True
        self._timer.stop()
        self._purge = None   # 지울 것은 상태로 남아 다음 실행의 첫 틱이 지운다
        w = self.loader
        if w is None or not w.isRunning():
            return []
        w.cancel()
        if fast:
            return [w]
        if not w.wait(3000):   # 도는 요청(타임아웃 10초)이 끝나기를 다 기다리지 않는다 — 버리는 건 한 명분
            w.terminate()
            w.wait(1000)
        return []


class SquadCmpLoader(Worker):
    """같은 OVR 비교 자료(122) 한 실행(squadcmp.collect)을 UI 스레드 밖에서 — 첫 번은 3만 요청. 끊으면 도는 사람 최대 8명분만 버린다.
    rank.db 는 명단을 읽는 동안만 연다. 중앙 서버 주소가 있어도 늘 직접(서버를 켜는 생성 자리는 둘뿐)."""
    WRITES = frozenset({STORE_SQUADS, STORE_FIFA})
    done = Signal(object)   # squadcmp.Result

    def __init__(self, tries: dict):
        super().__init__()
        self._cancel = threading.Event()
        self._tries = tries

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        key = config.API_KEY   # 시작 때 키 — 키가 바뀌면 save_api_key 가 토글을 끄고 예약이 이 로더를 멈춘다
        try:
            res = squadcmp.collect(config.squads_db_path(), config.DB_PATH, rankcollect.open_rank_db_ro, lambda: FCOnlineAPI(key),
                                   cancel=self._cancel.is_set, tries=self._tries)
        except Exception as e:  # noqa: BLE001 — DB 를 못 여는 등. 메시지엔 남의 닉네임이 URL 로 실릴 수 있어 종류만
            res = squadcmp.Result(stop="error", error=type(e).__name__)
        self.done.emit(res)


class SquadCmpScheduler(QObject):
    """같은 OVR 비교 자료 예약(122 W3·W4) — 셸 수명(tray.AppShell 이 쥔다): --tray 로 창 없이도 돈다. 다른 로더와 엮지 않는다.

    SQUAD_CMP_TICK_S 마다(그리고 수집 회차가 끝나면 · 게임이 끝나면) tick = 14일 정리 + sync(start=True):
    - 14일 정리는 **설정과 무관하게** 돈다(.env 를 못 읽어도) — 로더가 도는 동안은 로더가 시작할 때 한 것으로 친다
    - .env 를 못 읽었거나 키를 못 읽은 상태면 받기도 지우기도 안 한다
    - 전제(동의·웹 데이터·랭킹 수집)나 토글·키가 꺼졌으면 로더를 멈추고 **받은 선발을 전부** 지운다(구단주 분포와 달리 토글만 꺼도)
    - 켜져 있고 squadcmp.should_run 이면 로더 시작.
    지우기는 로더가 돌면 그 끝(_on_done)에서. 상태로 판정하므로 놓친 지우기는 다음 틱이 잡는다."""

    finished = Signal(object)     # squadcmp.Result
    switched_off = Signal(str)    # 스스로 껐다 — 사유(squadcmp.OFF_REASON_TEXT 의 키)
    purged = Signal()             # 받은 것을 지웠다 — 창이 쥔 값을 버린다(조각 ③)

    def __init__(self, parent=None, now_fn=datetime.now):
        super().__init__(parent)
        self._now = now_fn
        self._timer = QTimer(self)
        self._timer.setInterval(config.SQUAD_CMP_TICK_S * 1000)
        self._timer.timeout.connect(self.tick)
        self._first = QTimer(self)
        self._first.setSingleShot(True)
        self._first.setInterval(config.SQUAD_CMP_FIRST_S * 1000)
        self._first.timeout.connect(self.tick)
        self.loader: SquadCmpLoader | None = None
        self._purge = False       # 로더가 끝난 뒤 지울 것이 있나
        self._quitting = False
        self._tries: dict[int, int] = {}   # 저장하지 않은 실패로 그날 물은 횟수
        self._tries_day: date | None = None

    def running(self) -> bool:
        return self.loader is not None and self.loader.isRunning()

    def start(self) -> None:
        self._timer.start()
        self._first.start()

    def tick(self) -> None:
        if self._quitting or CLEARING:   # 지우는 중엔 화면 스레드의 DB 열기도 미룬다(57 K9 — 다음 틱에)
            return
        if not self.running():
            self._guard(lambda: squadcmp.prune(config.squads_db_path(), self._now(), config.SQUAD_CMP_UI_TIMEOUT_S))
        self.sync(start=True)

    def on_rank_outcome(self, out) -> None:
        """수집 회차가 끝났다 — 새 명단으로 바로(셸이 잇는다 · 창이 없어도)."""
        if getattr(out, "kind", None) in ("ok", "fresh"):
            self.tick()

    def sync(self, start: bool = False) -> None:
        """설정이 바뀌었다(전제 꺼짐 길 sync_ranker_pick_data · [정보] 토글 · 키 바꿈) — 바로 맞춘다.
        start 면 받을 차례일 때 로더도 띄운다(틱 · 토글을 켰을 때)."""
        on = config.read_squad_cmp()
        if on is None:
            return   # 모르는 상태에서 받지도 지우지도 않는다
        if not on:
            self._stop_and_purge()
            return
        if start and not self.running() and not self._quitting and not game_paused():
            if self._guard(lambda: squadcmp.should_run(config.DB_PATH, config.squads_db_path(), self._now())):
                self._start_loader()

    def _start_loader(self) -> None:
        day = self._now().date()
        if self._tries_day != day:
            self._tries, self._tries_day = {}, day
        w = SquadCmpLoader(self._tries)
        w.done.connect(self._on_done)
        self.loader = w
        w.start()

    @staticmethod
    def _guard(fn):
        """화면 스레드의 DB 일 하나 — 잠김이면 다음 틱에(None) · squads.db 가 깨졌으면 지우고 다음 틱에."""
        try:
            return fn()
        except sqlite3.DatabaseError as e:
            if squadcmp.is_corrupt(e):
                squadcmp.drop_if_corrupt(config.squads_db_path())
            return None
        except OSError:
            return None

    def pause(self) -> None:
        """게임이 켜졌다(84 G3) — 도는 사람만 버린다. 게임이 꺼지면 이어서."""
        if self.running():
            self.loader.cancel()

    def resume(self) -> None:
        self.tick()

    def _stop_and_purge(self) -> None:
        if self.running():
            self._purge = True
            self.loader.cancel()
            return
        self._do_purge()

    def _do_purge(self) -> None:
        if self._guard(lambda: squadcmp.purge(config.squads_db_path(), config.SQUAD_CMP_UI_TIMEOUT_S)):
            self.purged.emit()

    def _on_done(self, res) -> None:
        pending, self._purge = self._purge, False
        if pending:
            self._do_purge()
        elif not self._quitting and getattr(res, "devkey", False) and config.SQUAD_CMP_ON:
            try:
                config.set_squad_cmp(False, "devkey")
            except OSError:
                pass   # .env 를 못 썼다 — 켜진 채, 그날 표시(api_budget squad_cmp)가 다시 시작을 막는다
            else:
                self._do_purge()
                self.switched_off.emit("devkey")
        self.finished.emit(res)

    def on_card_blocked(self) -> None:
        """카드 줄의 같은 OVR 몫이 이어서 막혀 토글을 껐다(CardBackfillScheduler.squad_off) — 받은 선발을 지우고 알린다."""
        self.sync()
        self.switched_off.emit("blocked")

    def halt_for_delete(self) -> None:
        """[수집 기록 지우기]가 rank.db 를 지우기 **전에**(수집을 끈 뒤) — 멈추고 잠깐 기다린다(로더는 명단을 읽는 동안만 rank.db 를 연다).
        .env 를 못 읽으면 sync 가 아무것도 안 하니 멈춤만은 직접(지우기는 다음 틱)."""
        self.sync()
        w = self.loader
        if w is not None and w.isRunning():
            w.cancel()
            w.wait(config.SQUAD_CMP_HALT_WAIT_MS)

    def shutdown(self, fast: bool = False) -> list:
        """끝낼 때(quit_app) — 받은 것은 남는다(다음 실행이 이어 받는다). fast 면 멈춤 요청만 → 아직 도는 스레드."""
        self._quitting = True
        self._timer.stop()
        self._first.stop()
        self._purge = False   # 지울 것은 상태로 남아 다음 실행의 첫 틱이 지운다
        w = self.loader
        if w is None or not w.isRunning():
            return []
        w.cancel()
        if fast:
            return [w]
        if not w.wait(3000):   # 도는 요청(타임아웃 10초)이 끝나기를 다 기다리지 않는다 — 한 명 = 한 트랜잭션
            w.terminate()
            w.wait(1000)
        return []


class CardBackfillLoader(Worker):
    """넥슨 홈페이지 카드 요청 한 바퀴를 UI 스레드 밖에서 — 자동 채우기 몫(cardcollect.run) 뒤에 같은 OVR 몫(squadcmp.fill_cards · 122)을
    이어서. 요청이 늘 한 줄이라 시각이 안 겹친다(W5). 몫마다 취소 사건이 따로고 자기 관문을 몫 시작 직전과 요청 직전마다 본다 —
    자동 채우기 몫이 막힘·점검으로 끝나면 같은 OVR 몫은 안 한다. 간격은 취소 이벤트의 wait — 끊으면 기다림 없이 돌아온다."""
    WRITES = frozenset({STORE_FIFA, STORE_CARDS})   # squads.db 는 읽고 바로 닫는다
    done = Signal(object)   # cardcollect.RunResult

    def __init__(self, today: date, card: bool = True, squad: bool = False):
        super().__init__()
        self._today, self._card, self._squad = today, card, squad
        self._stop_card, self._stop_squad = threading.Event(), threading.Event()

    def cancel(self) -> None:
        """두 몫 모두 — 게임 · 지우기 · 종료."""
        self._stop_card.set()
        self._stop_squad.set()

    def cancel_card(self) -> None:
        self._stop_card.set()

    def cancel_squad(self) -> None:
        self._stop_squad.set()

    def run(self) -> None:
        res = cardcollect.RunResult()
        if self._card and not self._stop_card.is_set() and config.card_backfill_allowed():
            try:
                res = cardcollect.run(config.DB_PATH, self._today, config.CARD_BACKFILL_DAILY_REQ,
                                      lambda: self._stop_card.is_set() or not config.card_backfill_allowed(), sleep=self._stop_card.wait)
            except Exception as e:  # noqa: BLE001 — DB 를 못 여는 등. 다음 틱이 다시 본다
                res = cardcollect.RunResult(error=type(e).__name__)
        if self._squad and not (res.blocked or res.down):
            if res.requests:
                self._stop_squad.wait(config.CARD_BACKFILL_GAP_S)   # 몫이 바뀌어도 요청 사이 간격은 지킨다
            if not self._stop_squad.is_set():
                try:
                    res.squad = squadcmp.fill_cards(config.squads_db_path(), config.DB_PATH, self._today,
                                                    cancel=self._stop_squad.is_set, wait=self._stop_squad.wait)
                except Exception as e:  # noqa: BLE001 — 위와 같다
                    res.squad = squadcmp.FillResult(error=type(e).__name__)
                res.done += res.squad.done
        self.done.emit(res)


class CardBackfillScheduler(QObject):
    """카드 정보 자동 채우기 예약(51단계 G2) — 셸 수명(tray.AppShell 이 쥔다): --tray 로 창 없이도 돈다. 화면 로더(랭커 픽·특성·검색)와
    **엮지 않는다** — 요청을 하나씩 + 간격으로 보내 web_get 동시 칸을 하나만 쓴다(⑧).

    CARD_BACKFILL_TICK_S 마다 tick = sync(start=True): .env 를 디스크에서 **한 번** 읽어 두 관문을 같이 본다(read_card_row — 손 수정·다른 실행본)
    - 못 읽으면 아무것도 안 한다(켜지도 끄지도 않음)
    - 꺼진 몫만 끊는다 — 지우기는 없다(G3 · 카드 정보는 사람과 이어지지 않는다). 같은 OVR 쪽이 모름(키 상태)이면 도는 것은 두고 새로 안 한다
    - 하나라도 켜져 있으면 로더 시작. 바퀴 끝에 켠 날 뒤로 **그 몫의** 막힘이 TRAIT_BLOCK_DAYS 이어졌으면 그 토글을 스스로 끈다(사유 blocked)."""

    finished = Signal(object)     # cardcollect.RunResult — 창이 [정보] 상태 줄·카드 화면을 다시
    idle = Signal()               # 바퀴의 스레드가 끝났다 — 기다리던 스펙업 받기가 잇는다(finished 는 아직 도는 중에 온다)
    switched_off = Signal(str)    # 스스로 껐다 — 사유(cardcollect.OFF_REASON_TEXT 의 키)
    squad_off = Signal()          # 같은 OVR 비교 자료(122)를 스스로 껐다(그 몫의 막힘) — 셸이 SquadCmpScheduler 에 이어 받은 선발을 지운다

    def __init__(self, parent=None, now_fn=datetime.now):
        super().__init__(parent)
        self._now = now_fn
        self._timer = QTimer(self)
        self._timer.setInterval(config.CARD_BACKFILL_TICK_S * 1000)
        self._timer.timeout.connect(self.tick)
        self._first = QTimer(self)
        self._first.setSingleShot(True)
        self._first.setInterval(config.CARD_BACKFILL_FIRST_S * 1000)
        self._first.timeout.connect(self.tick)
        self.loader: CardBackfillLoader | None = None
        self.yield_to = lambda: False   # 참이면 이번 틱은 건너뛴다 — 창이 스펙업 받기(121)를 끼운다. 다음 틱이 잇는다
        self._quitting = False
        # 마지막 바퀴의 상태(cardcollect.Status) — [정보] 줄이 이걸 읽는다. 화면 스레드에서 수요를 세면 0.4초 멈춘다(51 조각 ① 리뷰)
        self.last = None

    def running(self) -> bool:
        return self.loader is not None and self.loader.isRunning()

    def start(self) -> None:
        self._timer.start()
        self._first.start()   # 첫 틱은 켠 뒤 조금 있다가 — 앱을 10분 안 쓰고 닫는 날에도 조금은 채우게(첫 화면엔 안 끼게)

    def tick(self) -> None:
        if not self._quitting and not CLEARING:   # 지우는 중엔 화면 스레드의 fifa.db 열기도 미룬다(57 K9 — 다음 틱에)
            self.sync(start=True)

    def sync(self, start: bool = False) -> None:
        """설정이 바뀌었다(두 토글 · 웹 데이터 · 랭킹 수집 · 동의 · 다시 묻는 창) — 바로 맞춘다. start 면 켜져 있을 때 로더도 띄운다."""
        card, squad = config.read_card_row()
        if card is None:
            return   # .env 를 못 읽었다 — 모르는 상태
        if self.running():
            if not card:
                self.loader.cancel_card()
            if squad is False:
                self.loader.cancel_squad()
            return
        if start and (card or squad) and not self._quitting and not game_paused() and not self.yield_to():
            w = CardBackfillLoader(self._now().date(), card=card, squad=squad is True)
            w.done.connect(self._on_done)
            w.finished.connect(self._on_thread_end)
            self.loader = w
            w.start()

    def _on_thread_end(self) -> None:
        self.idle.emit()

    def _on_done(self, res) -> None:
        if getattr(res, "status", None) is not None:   # 자동 채우기 몫을 안 했으면 None — 앞 값을 둔다
            self.last = res.status
        if not self._quitting:
            if getattr(res, "blocked", False) and self._blocked_for_days(config.CARD_BACKFILL_ON, store.BUDGET_CARD):
                self._switch_off(config.set_card_backfill, lambda: self.switched_off.emit("blocked"))
            if getattr(getattr(res, "squad", None), "blocked", False) \
                    and self._blocked_for_days(config.SQUAD_CMP_ON, store.BUDGET_SQUAD_CARD):
                self._switch_off(config.set_squad_cmp, self.squad_off.emit)
        self.finished.emit(res)

    @staticmethod
    def _blocked_for_days(on_at: str, kind: str) -> bool:
        """그 토글이 켜져 있고 켠 날 뒤로 그 몫의 막힘이 TRAIT_BLOCK_DAYS 이어졌나."""
        if not on_at:
            return False
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                return cardcollect.should_turn_off(conn, on_at, kind)
            finally:
                conn.close()
        except sqlite3.Error:
            return False   # 다음 바퀴 끝에 다시 본다

    @staticmethod
    def _switch_off(set_fn, then) -> None:
        try:
            set_fn(False, "blocked")
        except OSError:
            return   # .env 를 못 썼다 — 켜진 채, 다음 바퀴 끝에 다시
        then()

    def yield_squad(self) -> None:
        """스펙업 받기가 기다린다 — 같은 OVR 몫만 끊는다(자동 채우기 몫은 하던 대로 · 한 요청 = 한 트랜잭션). 끝나면 idle 이 잇는다."""
        if self.running():
            self.loader.cancel_squad()

    def pause(self) -> None:
        """게임이 켜졌다(84 G3) — 한 요청 = 한 트랜잭션이라 끊어도 반쪽이 안 남는다. 게임이 꺼지면 이어서."""
        if self.running():
            self.loader.cancel()

    def resume(self) -> None:
        self.tick()

    def halt_for_delete(self) -> None:
        """[정보 › 저장 공간]이 카드 정보를 지우기 전에 — 도는 바퀴에 멈춤 요청만(기다리기는 지우기 작업 스레드가 · 57 K9 ②).
        토글은 그대로라 지운 뒤 다음 틱이 다시 채운다."""
        if self.running():
            self.loader.cancel()

    def shutdown(self, fast: bool = False) -> list:
        """끝낼 때(quit_app) — 한 요청 = 한 트랜잭션이라 끊겨도 반쪽이 안 남는다. fast 면 멈춤 요청만 → 아직 도는 스레드."""
        self._quitting = True
        self._timer.stop()
        self._first.stop()
        w = self.loader
        if w is None or not w.isRunning():
            return []
        w.cancel()
        if fast:
            return [w]
        w.wait(config.RANK_PAGE_TIMEOUT_S * 1000 + 2000)   # 도는 요청 하나(타임아웃 10초)까지 — terminate 안 함(저장 도중일 수 있다)
        return []


class MainWindow(QMainWindow):
    notes_changed = Signal()    # 109 — 내 메모·표시가 바뀌었다(열려 있는 경기 상세의 단추가 따라 바뀐다)
    # 57 K3 — 상대 정보 넷(팀컬러·구단가치는 상대의 **지금** 값 · 맞대결은 이 PC 저장분 · 상대 점수는 내 계정 경기만).
    # 65 M2 부터 경기 목록은 카드라 머리글이 없다 — 같은 글을 카드 조각 툴팁(MATCH_CARD_TIPS)과 상세 창 구단가치에 쓴다
    MATCH_COLUMN_HELP = {
        "팀컬러": "상대의 지금 팀컬러입니다(팀컬러를 조회한 상대만). 그 경기 때 팀컬러가 아닐 수 있습니다.",
        "구단가치": glossary.tip("club_value", "여기 값은 상대의 지금 구단가치입니다(팀컬러와 같이 조회). 그 경기 때 값이 아닐 수 있습니다."),
        "맞대결": "고른 시즌 안에서 이 상대와 붙은 전적(이 PC 에 저장된 경기).",
        "상대 점수": (f"그날 수집 원본에서 읽은 상대 점수·순위(경기 시각 ±{config.OPP_SNAP_WINDOW_H}시간의 스냅숏 · 원본은 "
                    f"{config.RANK_RAW_KEEP_DAYS}일 보관). 저장하지 않고 보여 주기만 합니다. 그보다 옛 경기는 순위 구간. "
                    "1만 위 밖이거나 닉네임이 바뀐 상대는 빈칸 · 내 계정 경기만."),
    }
    MATCH_CARD_TIPS = {   # 카드 조각 이름(MatchCardDelegate.layout) → 툴팁
        "color": MATCH_COLUMN_HELP["팀컬러"], "emblem": MATCH_COLUMN_HELP["팀컬러"],
        "value": MATCH_COLUMN_HELP["구단가치"], "h2h": MATCH_COLUMN_HELP["맞대결"],
        "oppscore": MATCH_COLUMN_HELP["상대 점수"], "badge": "그 경기 때 상대 등급",
        "pad": "상대 입력 장치: 패드(키보드면 아이콘이 없습니다)",
        "stat": "점유율 · 슛(유효/전체) · 패스 성공률 · 평점(내 기록)",
    }
    PLAYER_COLUMNS = ["포지션", "선수", "강화", "출전", "승률",
                      "공격력", "수비력", "기대득점률", "공격P", "골", "어시",
                      "패스%", "드리블%", "공중볼%", "가로채기", "태클%",
                      "블록%", "선방력", "평점", "실효 OVR", "키", "체형"]
    # 78 ③b — 선수 지표 열 묶음. 늘 보이는 열 + 칩으로 고르는 묶음(열 이름으로 — 열 순서가 바뀌어도 안 깨진다).
    # 22열 각각이 늘 보임 또는 묶음 넷 중 정확히 하나여야 한다(test_ui_smoke). 열은 숨기기만 한다 — 데이터·정렬·색 그대로.
    PLAYER_ALWAYS_COLUMNS = ("포지션", "선수", "강화", "출전", "승률", "공격력", "수비력", "평점")
    PLAYER_GROUPS = (("공격", ("기대득점률", "공격P", "골", "어시")),
                     ("패스", ("패스%", "드리블%", "공중볼%")),
                     ("수비", ("가로채기", "태클%", "블록%", "선방력")),
                     ("카드", ("실효 OVR", "키", "체형")))
    PLAYER_GROUP_KEY = "view/player_group"   # 고른 묶음 이름 — 다른 탭처럼 다시 켜도 그 칩
    PLAYER_CARD_TIP = "저장된 카드 정보입니다. [정보]에서 카드 정보 자동 채우기를 켜면 채워지고, 아직 모르는 카드는 비어 있습니다."
    # 선수별 결정력 랭킹 — shootDetail(슛 좌표)만으로 낸 값. xG는 추정치(stats.shot_xg).
    FINISHING_COLUMNS = ["선수", "슛", "유효슛", "골", "전환율", "xG", "골−xG", "어시스트"]
    # 각 열 헤더에 마우스를 올렸을 때 보여줄 설명 — stats.py 의 계산식 주석을 그대로 옮김.
    # 공격력/수비력/기대득점률/가로채기/선방력은 오픈API가 안 주는 값이라 직접 만든
    # 파생 지표라, 이름만 보고는 계산 기준이 안 보여서 필요하다.
    PLAYER_COLUMN_HELP = {
        "포지션": "이 선수가 가장 많이 선 자리(출전 빈도 기준).",
        "강화": "이 선수의 여러 경기 중 가장 높았던 강화 단계.",
        "출전": "이 계정으로 이 선수가 실제로 뛴 경기 수(교체 투입 포함).",
        "승률": "이 선수가 출전한 경기만 기준으로 한 승률.",
        "공격력": "10×기대득점률 + 패스% + 드리블% + 5×(승률/출전)\n"
                 "+ 필드 플레이어면 공중볼%.",
        "수비력": "패스% + 가로채기 + 태클% + 2×선방력 + 블록% + 5×(승률/출전)\n"
                 "+ 필드 플레이어면 공중볼%.",
        "기대득점률": "경기당 평균 (골+어시) × 100.\n"
                    "이름과 달리 유효 슛 대비 득점률이 아닙니다.",
        "공격P": "골 + 어시 합계(공격 포인트).",
        "가로채기": "경기당 가로채기 평균 × 100(누적 합계가 아님).",
        "선방력": "defending 스탯의 경기당 평균 × 100.\n"
                 "GK는 실제 선방, 필드 플레이어는 수비 기여도로 볼 수 있음.",
        "평점": "이 선수가 출전한 경기들의 평균 평점.",
        "실효 OVR": glossary.tip("effective_ovr"),
    }
    POSITION_OPP_COLUMNS = ["포지션", "선수", "만난 횟수", "비율"]
    # [상대 팀컬러] 는 승률 줄 목록 하나(77 B — 옛 [팀컬러 승률]·[팀컬러 랭킹] 을 합쳤다 · 팀가치는 줄 보조 글 · 범위 막대는 뺐다).
    # 한 번 누름 = 고르기 · 두 번 = 그 팀컬러 상대들이 쓴 선수 · 팀컬러 창은 위 [팀컬러 정보] 단추(옛 "효과" 열)
    # 정렬 — 묶음 줄엔 최근 경기가 없다 · 팀가치 높은 순은 옛 [팀컬러 랭킹] 의 평균 팀가치 열 자리
    TC_SORTS = (*((k, t) for k, t in RATE_SORTS if k != "recent"), ("value", "팀가치 높은 순"))
    # 강화 숫자 칸 = 배지(64 P8) — {칸을 채우는 함수: (표, 열)}. test_rules 가 강화 하나만 든 칸을 만드는 함수를 세어 이 표와 대조한다
    GRADE_BADGE_COLUMNS = {"_render_players": ("tbl_players", (2,)), "_render_timeline": ("tbl_timeline", (3,)),
                           "_render_ledger": ("tbl_ledger", (3, 5)), "_render_my_traits": ("tbl_my_traits", (2,)),
                           "_fill_price_moves": ("tbl_price_week", (1,))}
    # 기간은 시즌 칸 말풍선 · 점유율은 뺐다(80 — 13열이 1280 에서 글씨 하한까지 줄었다)
    SEASON_COLUMNS = ["시즌", "경기", "승", "무", "패", "승률", "지난 시즌 대비", "등급",
                      "평균 득점", "평균 실점", "평균 평점"]

    def __init__(self, api: FCOnlineAPI):
        super().__init__()
        self._api = api
        self._loader: MatchLoader | None = None
        self._prefetch: SavedPrefetch | None = None  # start_prefetch — 첫 검색이 가져간다
        self._quiet_search = False  # 켤 때 자동 새 경기 확인 — 실패를 상태줄로만
        self._img_cache_dir = config.CACHE_DIR / "player_images"
        self._ouid = ""
        self._nick = ""
        self._basic: dict = {}
        self._rank = None   # ranker.RankerInfo | None — 넥슨 데이터센터 랭킹
        self._max_division: dict[str, dict] = {}  # ouid → {"division","date"} | {} — 역대 최고 등급(_on_max_division)
        # ELO 그래프(1.3.1) — 계정별로 들고 그리는 건 늘 self._ouid 칸. 요청 번호는 계정별 마지막 것만 받는다.
        # 내려놓기(release_memory)도 안 비운다(작다 — _max_division 과 같은 규칙).
        self._elo: dict[str, EloSeries] = {}
        self._elo_req: dict[str, int] = {}
        self._elo_workers: list[EloLoader] = []
        self._pred: dict = {}                       # ouid → Prediction (EloLoader 뒤 PredictWorker 가 채운다)
        self._pred_req: dict[str, int] = {}
        self._pred_workers: list[PredictWorker] = []
        # 연승·연패 우연 기준(A3) — 마지막으로 끝난 (캐시 키, 결과). 키가 지금 경기 목록과 같을 때만 쓴다
        self._streak_req = 0
        self._streak_done: tuple | None = None     # (키, StreakBaseline | None(계산 실패))
        self._habits_workers: list[HabitsWorker] = []
        # 122 ③ 같은 OVR 대비 — 마지막으로 끝난 (열쇠, SquadCompare | None). 열쇠가 지금 것과 같을 때만 쓴다.
        # 선발 판본(_squad_cmp_rev)은 새 선발 저장·지움·새 스냅숏에서 오른다(열쇠에 _card_rev 도 들어 카드 저장도 잡는다)
        self._squad_cmp: tuple | None = None
        self._squad_cmp_rev = 0
        self._squad_cmp_req = 0
        self._squad_cmp_workers: list[SquadCmpWorker] = []
        # 109 내 메모·표시 — 로더가 notes_ready 로 넘긴 값(M1) · [표시한 판 빼고 보기] 스위치(settings.ini · J4) · 쓰기 줄 세우기(M3)
        self._notes: store.Notes = store.EMPTY_NOTES
        self._exclude_on = self._read_exclude_switch()
        self._notes_queue: list[tuple] = []
        # U2 최근 검색 칩 미리보기 - 계정별 캐시(키에 거르기 판본) · 칩 단추 · 도는 로더
        self._chip_cache: dict[tuple, tuple] = {}
        self._chip_btns: dict[str, QPushButton] = {}
        self._chip_workers: list[ChipPreviewLoader] = []
        self._chip_again = False
        # 110 R1 [비슷한 랭커] — 단계표·ouid 는 작업 스레드가 읽어 넘긴 값(None = 아직 · 무효화 때 비운다) · 도는 로더
        self._dash_emblem_loader: IconLoader | None = None   # 110 B3 대시보드 머리 줄 엠블럼
        self._sim_inputs: tuple | None = None
        self._sim_loader: SimilarLoader | None = None
        self._sim_workers: list[SimilarLoader] = []   # 띄운 로더 전부 — 끝날 때까지 쥔다(도는 QThread 를 놓으면 프로세스가 죽는다 · _retire_loaders)
        self.similar: core.Similar | None = None   # 테스트가 본다
        # 121 [스펙업 순서] — 읽어 둔 재료(None = 아직 · 무효화 때 비운다) · 읽는 로더(띄운 것 전부는 끝날 때까지 쥔다) · 받는 로더와 그 결과
        self._specup_data: core.SpecInputs | None = None
        self._specup_loader: SpecupLoader | None = None
        self._specup_workers: list[SpecupLoader] = []
        self._specup_fetch: SpecupFetchLoader | None = None
        self._specup_result: specupcollect.Result | None = None
        self._specup_progress: tuple[int, int] | None = None
        self._specup_face_loader: ImageLoader | None = None
        self._specup_faces_tried: set[int] = set()   # 이번 실행에 물어본 얼굴 — 넥슨에 없는 그림을 다시 그릴 때마다 되묻지 않게
        self._notes_writer: NotesWriter | None = None
        self._notes_eff: store.Notes | None = None   # 줄에 올린 쓰기까지 얹은 값 — 쓰기 둘이 이어질 때 뒤 것이 앞 것을 되돌리지 않게(없으면 None)
        self._opp_ouid_cache: tuple | None = None   # (키, {닉네임: 상대 ouid}) — 상대 메모가 있을 때만 짓는다
        # 지난 notes_ready 뒤에 끝난 쓰기. 쓰기 전에 표를 읽은 로더 값이 늦게 와도 방금 쓴 메모가 화면에서 되돌아가지 않게 다시 얹는다
        self._notes_applied: list[tuple] = []
        self._notice_asked = False   # ask_notice_update_once — 실행당 한 번
        self._notice_after_restore = False  # 최소화 중이라 미뤘다 — 창이 돌아오면 묻는다
        # 켤 때 저장된 계정을 여는 길(open_last_account · 둘러보기) — 대시보드로 · 팀컬러는 캐시만 ·
        # 게임·숨김 때문에 미룬 새 경기 확인 (ouid, 닉네임). 내 계정을 켤 때 저절로 여는 길(108 C)은 3.15.2 에서 뺐습니다
        self._startup_auto = False
        self._startup_check_pending: tuple[str, str] | None = None
        # 거래 기록(1.4.1) — 받기는 한 번에 하나. 도는 중에 다시 띄우라는 요청(키 바꿈 등)이 오면 끝난 뒤 한 번 더
        self._trade_loader: TradeLoader | None = None
        self._trade_again = False
        self._trade_result: tradecollect.TradeResult | None = None  # 마지막 받기 결과 — 거래 화면 상태 줄
        self._price_loader: PriceLoader | None = None  # 가계부를 그릴 때 — 보유·최근 구매 카드 시세(하루 캐시)
        self._price_tried_on: str | None = None        # 오늘 이미 띄웠다 — 다 그린 뒤 다시 그려도 또 띄우지 않게
        self._timeline_cache: tuple | None = None      # (키, Timeline) — 타임라인·가계부가 같이 쓴다
        self._history_cache: tuple | None = None       # (키, [HistoryRun], ComboTable, 엠블럼) — 57 K4 이력 · 113 K2
        self._card_rev = 0   # 카드 재료 판본(113) — 카드·단계표·이름표가 바뀔 때 오른다. 카드로 세는 캐시의 키에 넣는다
        self._so_split_cache = None   # (키, 줄들, 승부차기 경기 수) — 113 N21
        self.shootout_splits: list = []
        self._records_cache: tuple | None = None       # (키, [Achievement]) — 88 업적 · [내 기록]·경기 카드 태그·대시보드 칩이 같이
        self._fun_cache: dict = {}                     # 이름 → (키, 값) — 88 F4 라이벌 · Q2 오늘의 선수(저장 전체 · 그릴 때마다 60~80ms)
        self._reward_cache: tuple | None = None        # (키, WinRewards) — 57 K11 이 계정 100판당
        # 랭커 기록(13단계) — N1 메뉴 로더와 N2 카드 탭 로더는 따로(카드 창이 메뉴 로더를 끊지 않게)
        self._ranker_loader: RankerStatsLoader | None = None
        self._ranker_day: str | None = None   # _ranker_data 를 받은 날 — 바뀌면 비운다(하루 캐시)
        self._ranker_data: dict = {}          # (spid, po) → 응답 한 줄 | None — 오늘 받은 것
        self._ranker_note = ""                # 실패 문구(있으면 표 위에)
        self._ranker_failed: tuple | None = None  # 실패한 쌍 — 같은 쌍을 다시 그릴 때마다 묻지 않게(새 데이터면 풀린다)
        self._scout_loader: RankerStatsLoader | None = None
        self._grade_name = "-"     # 감독모드 최고 등급 이름 (division 메타)
        self._division_names: dict[int, str] = {}  # divisionId -> 등급 이름
        self._is_champion = False  # 감독모드 최고 등급 챔피언스 이상 — 랭커 카드 표시 여부
        self._badge_path = ""      # 등급 배지 아이콘 로컬 캐시 경로
        self._seasons: dict = {}   # seasonId -> {className, seasonImg} (get_meta("seasonid"))
        # 등급 배지 번호 = get_meta("division") 원본 목록의 순서(이름 dict 로는 못 낸다) — 검색 전에 연 화면도 배지가 나오게
        # 켤 때 디스크 캐시에서 읽는다(날짜와 무관 · 파일이 없는 새 설치는 글자만 — 40단계 I6)
        self._division_meta: list[dict] = []
        self._load_meta_from_disk()
        # 팀컬러 라벨 → 엠블럼 키. _team_colors 는 라벨 글자만 들고 엠블럼을 버려서, 읽는 자리(team_colors 행)에서 따로 적어 둔다.
        self._emblem_label: dict[str, str] = {}
        self._emblem_cache: dict[str, str] | None = None   # 세 출처를 합친 지도 — 바뀌는 길에서만 None 으로 비운다
        self._icon_dir = config.CACHE_DIR / config.ICON_CACHE_SUBDIR   # 표 칸 그림(IconLoader)
        self._icon_loaders: list[IconLoader] = []   # 도는 것 + 물러난 것 — 종료 표가 전부 기다린다(finished 때 빠진다)
        # _matches/_details 는 "지금 보고 있는 것" — 시즌 필터가 걸리면 그 시즌
        # 경기만 담긴다. _matches_all/_details_all 이 누적 전체(원본)다.
        self._matches: list[MatchSummary] = []
        self._details: list[dict] = []
        self._matches_all: list[MatchSummary] = []
        self._details_all: list[dict] = []
        # 감독모드 랭킹 시즌표(seasons.py). 선수 카드 시즌(self._seasons)과 다르다.
        self._rank_seasons: list[sn.Season] = []
        self._season_loader: SeasonLoader | None = None
        # 사용자가 콤보를 직접 건드리기 전까지는 기본값(현재 시즌)을 고른다.
        # "전체"도 data 가 None 이라 prev 만으로는 첫 조회와 구분되지 않는다.
        self._season_picked = False
        self._names: dict = {}
        self._positions: dict = {}
        self._div_runs: list = []       # 등급 계단(66 G1) — 이번 시즌 구간(habits.DivisionRun) · 시작·시즌을 아는가
        self._div_span: tuple = (None, False)
        self._div_badges: dict = {}     # 등급 id → QPixmap(받은 것) · 한 번 시도한 등급은 이 실행에서 다시 안 받는다
        self._div_badge_tried: set = set()
        self._tv_points: list = []      # 구단가치 일별(55 V1) — (날짜, 원)
        # 상대 닉네임 -> 팀컬러 글자(teamcolor.label — 이름이 겹치는 두 팀컬러만 "이름 · 강화"/"이름 · 클럽", "" = 못 찾음).
        # 표·콤보·더블클릭 대조가 전부 이 글자로 돈다. DB 에 쓸 원값(넥슨 이름·팀가치·엠블럼 키)은 _teamcolor_raw 에 따로
        self._team_colors: dict[str, str] = {}
        self._team_values: dict[str, int | None] = {}  # 상대 닉네임 -> 구단가치(원)
        self._teamcolor_raw: dict[str, tuple] = {}     # 이번 실행에 로더가 준 (이름, 팀가치, 엠블럼 키) — 저장은 여기서
        self._teamcolor_dialog: TeamColorDialog | None = None   # 팀컬러 효과 창(하나만 — U3)
        # 110 ④ 저장 전술 — 로더는 창이 아니라 여기가 끝날 때까지 쥔다 · 창의 사람 하나 · 앞 로더를 기다리는 중인가 · 이 실행 동안 받아 둔 것
        self._tactic_dialog: TacticDialog | None = None
        self._tactic_workers: list[TacticLoader] = []
        self._tactic_loader: TacticLoader | None = None   # 지금 창의 사람을 받는 로더(멈춘 것은 아니다)
        self._tactic_target: tactics.Target | None = None
        self._tactic_wait = False
        self._tactic_cache: dict[tuple, tactics.TacticResult] = {}   # (프로필 번호, 경기 번호, 날짜) → 끝까지 받은 결과
        self._sim_pick: tuple | None = None                # [비슷한 랭커]에서 고른 (프로필 번호, 닉네임)
        self._compare_tactic: tuple | None = None          # [구단주 비교] 상대 (core.tactic_target 상태, 지금 닉네임) · 비교가 끝난 뒤에만
        self._tc_effect_loaders: list[TeamColorEffectLoader] = []  # 효과 창의 로더(도는 것 + 물러난 것) — 종료 표가 기다린다
        self._teamcolor_loader: TeamColorLoader | None = None
        self._teamcolor_pending: list[str] = []  # 이번 라운드에 조회 요청한 닉네임
        self._teamcolor_loaded_count = 0
        self._teamcolor_rendered_at = 0.0  # 중간 갱신 간격(TEAMCOLOR_RENDER_INTERVAL_S)용
        self._teamcolor_progress_fmt = "{done} / {total} 조회 중…"
        self._teamcolor_retry_pending = False  # 조회 중 범위가 넓어져 재시도가 필요함
        self._dirty: set[str] = set()  # 낡은 화면 키(VIEW_OF_KEY) — 열 때 그린다
        self._narrate_key = None       # 흐름 분석 결과 캐시 — 대시보드·흐름 분석 메뉴가 같이 쓴다
        self._narrate_found: list = []
        self._dist_key = None          # 구단주 분포 판정 재료 캐시(_dist_basis) — 칩·문장이 같이 쓴다
        self._dist_val = None
        self._poslevel_key = None      # C4 내 1000판 판정 캐시(_render_poslevel)
        self._poslevel_val = None
        self._distcmp_key = None       # 97 X3 내 1000판 side_totals 캐시(_render_distcmp)
        self._distcmp_val = None
        self._rank_sched: RankCollectScheduler | None = None  # 랭킹 수집 예약 — 창 밖(tray.AppShell)이 쥐고 붙여 준다
        self._owner_sched: OwnerDistScheduler | None = None   # 구단주 분포 예약 — 같은 셸이 붙여 준다
        self._card_sched: CardBackfillScheduler | None = None  # 카드 정보 자동 채우기 예약 — 같은 셸이 붙여 준다
        self._squad_sched: SquadCmpScheduler | None = None     # 같은 OVR 비교 자료 예약(122) — 같은 셸이 붙여 준다
        self._maint_workers: list[RankMaintWorker] = []       # 예약이 없을 때만(테스트 창) — _maintain_rank
        self.shell = None          # tray.AppShell — 없으면(테스트) X 가 예전처럼 정리하고 닫는다
        self._quitting = False     # quit_app 이 세운다 — closeEvent 는 받기만
        self._released = False     # 숨긴 지 오래돼 경기 기록을 내려놓았다(release_memory) — 열 때 다시 읽는다
        self._shown_once = False   # show_initial 을 한 번 거쳤나(--tray 로 숨긴 채 만든 창은 처음 열 때 거친다)
        self._compare_loader: MatchLoader | None = None  # 구단주 비교 — 상대 계정 조회용
        self._compare_last = None   # (닉네임, 경기 전부, ouid, 상세, 받는 중) — 위쪽 바를 바꾸면 이걸로 다시 그린다(76)
        self._compare_squad_loaders: list = []  # 구단주 비교 스쿼드 이미지/시즌아이콘 로더
        self._pitch_card_loaders: list = []     # 축구장 칩 카드 정보(CardInfoLoader) — 대화상자가 닫혀도 종료 표가 기다린다
        self._live_pitches: list = []           # 카드 정보를 쓰는 축구장 — 동의 직후 막혔던 것을 다시 읽는다
        self._position_pitch_loaders: list = [] # ⑨ 축구장의 얼굴·시즌 아이콘
        self._retired_loaders: list = []        # 갈아 끼운 축구장의 로더 — 끝날 때까지 쥔다(_retire_loaders)
        self._gk_face_loader: ImageLoader | None = None   # 승부차기 상대 GK 카드 얼굴(65 M6) — 앞 것은 _retire_loaders 로
        self._gk_faces: dict[int, QPixmap] = {}
        self._gk_face_labels: dict[int, QLabel] = {}
        self.shootout_cards: list = []
        self._ability_sim_loader: AbilitySimLoader | None = None
        self._position_ovr_loader: AbilitySimLoader | None = None
        # 선수 색인 백필(12) — schedule_backfill 이 첫 화면 뒤에 띄운다. 남은 수는 찾기 화면의 "색인 중 N/M"
        self._backfill_worker: SquadBackfillWorker | None = None
        self._backfill_left: tuple[int, int] | None = None   # (남은 경기, 전체) — None 이면 아직 모름
        self._backfill_timer = QTimer(self)
        self._backfill_timer.setSingleShot(True)
        self._backfill_timer.timeout.connect(self._start_backfill)
        # 랭커 픽(6) — 화면이 보이는 동안만. 지우기 요청이 로더가 도는 중에 오면 끝난 뒤(finished) 지운다
        self._pick_loader: RankerPickLoader | None = None
        self._pick_result: rankerpick.PickResult | None = None
        self._pick_purge_pending = False
        self._pick_restart = False   # [픽]으로 띄운 로더가 도는 중에 [추천]을 열었다 — 끝나면 ③ 을 실어 다시 띄운다
        # 포지션 특성(32단계) — [포지션 특성] 탭이 보이는 동안만. 랭커 픽 로더와 하나씩(같은 오픈API 장부) · 지우기는 둘 다 끝난 뒤
        self._trait_loader: TraitLoader | None = None
        self._trait_result: traitcollect.TraitRun | None = None
        # [정보 › 저장 공간](57 K9) — 지우기·크기 재기 스레드의 주인은 창(대화상자가 닫혀도 산다 · 종료 표가 기다린다)
        self._clear_worker: ClearWorker | None = None
        self._size_workers: list[StorageSizeWorker] = []
        # 내 기록 백업·복원(109 J9) — 백업 만들기·백업 검사는 한 번에 하나(_backup_worker) · 검사를 마친 백업(풀어 둔 임시 파일)은 창이 쥔다
        self._backup_worker: BackupWorker | RestoreInspectWorker | None = None
        self._restore_pending: storage.BackupInfo | None = None
        self._check_worker: ConnectionCheckWorker | None = None   # [정보 › 연결 점검](96 W3) — 창 수명(대화상자가 닫혀도 끝까지)

        # 랭커/분석 두 페이지가 각각 갖는 상단 바 위젯들. 함께 갱신·잠금한다.
        self._nick_edits: list[QLineEdit] = []
        self._search_btns: list[QPushButton] = []
        # 왼쪽 아래 버전·업데이트 상태 줄 — 검색 화면·사이드바에 하나씩, 함께 갱신한다
        self._version_cards: list[VersionCard] = []   # 왼쪽 아래 버전 카드 — 검색 화면 · 사이드바(3.7.2)

        self.setWindowTitle(config.APP_NAME)  # 버전은 왼쪽 아래(_version_bar) — 사용자 요청 2026-10-02
        self._start_maximized = False  # 작은 화면 첫 실행 — main 이 showMaximized 로 띄운다
        self._watched_screen = None    # 배율·작업 표시줄 변경 신호를 잇고 있는 화면
        self._apply_plan(QApplication.primaryScreen())  # 크기·최소 크기 — 저장값 복원(_load_settings)보다 먼저
        self._build_ui()
        self._refresh_tactic_buttons()
        self._refresh_recent()
        self._load_season_cache()  # 시즌 콤보·시즌별 성적 탭이 쓸 시즌표
        # 지난번 창 크기·위치·메뉴·시즌(사용자 요청 2026-10-02). 메뉴·시즌은 첫 계정을 그릴 때 한 번 쓴다
        self._restore = self._load_settings()

    # ── 설정 기억(settings.ini) ────────────────────────────────────────
    def _settings(self) -> QSettings:
        return QSettings(str(config.SETTINGS_PATH), QSettings.Format.IniFormat)

    def _read_exclude_switch(self) -> bool:
        return read_exclude_switch()

    def _write_exclude_switch(self, on: bool) -> None:
        """쓰는 자리에서 바로 sync — 닫을 때 _save_settings 만 믿으면 강제 종료에 값이 사라진다(109 J10 소항목)."""
        try:
            s = self._settings()
            s.setValue(config.EXCLUDE_SHOWN_KEY, "true" if on else "false")
            s.sync()
        except Exception:
            pass

    def _season_key(self, data) -> str:
        if data is None:
            return "all"
        if data == self.ONGOING:
            return "ongoing"
        return f"s{getattr(data, 'no', '')}"

    def _save_settings(self) -> None:
        """닫을 때 — 실패해도 닫기는 막지 않는다(설정 파일 하나 때문에 창이 안 닫히면 안 된다)."""
        try:
            s = self._settings()
            s.setValue("window/geometry", self.saveGeometry())
            page = self._current_page_name() if self.stack.currentIndex() == self.PAGE_MAIN else None
            if page:
                s.setValue("view/page", page)
            for menu, tabs in self._page_tabs.items():  # 메뉴마다 보던 탭 — 키는 ASCII sid, 탭 이름(한글)은 값으로만
                if tabs.current_name():
                    s.setValue(f"view/tab/{self._tab_sid[menu]}", tabs.current_name())
            if self._matches_all:
                s.setValue("view/season", self._season_key(self.cb_season.currentData()))
            s.sync()
        except Exception:
            pass

    def _load_settings(self) -> dict:
        """창 크기·위치는 바로, 메뉴·시즌은 돌려줘서 첫 계정을 그릴 때 쓴다.

        restoreGeometry 는 화면보다 큰 저장값을 화면에 맞게 줄이고 화면 밖이면 보이는 곳으로 옮긴다(Qt 동작) —
        단, 최소 크기가 그보다 크게 먼저 걸려 있으면 줄임이 무시돼 넘친다(실측). 그래서 __init__ 에서 화면 판정과
        최소 크기를 먼저 정해 두고, 복원한 뒤 창이 실제로 놓인 화면 기준으로 다시 맞춘다."""
        try:
            s = self._settings()
            geo = s.value("window/geometry")
            restored = geo is not None and self.restoreGeometry(geo)
            if restored:
                screens = QApplication.screens()
                if screens and not any(sc.availableGeometry().intersects(self.frameGeometry())
                                       for sc in screens):
                    restored = False  # 그 모니터가 없다 — 처음 실행처럼
            if restored:
                self._apply_plan(self._screen_of_window(), keep_size=True)
            else:
                self._apply_plan(QApplication.primaryScreen(), center=True)
            # 켤 때는 늘 대시보드(2026-10-11 사용자) — 보던 메뉴는 복원하지 않는다. 탭·시즌은 그대로.
            # (보던 메뉴를 쓰는 자리는 메모리를 내려놓았다 다시 열 때 — _release 의 _restore)
            out = {k: s.value(f"view/{k}") for k in ("season",) if s.value(f"view/{k}")}
            tabs = {sid: s.value(f"view/tab/{sid}") for sid in self._tab_sid.values() if s.value(f"view/tab/{sid}")}
            if tabs:
                out["tabs"] = tabs
            return out
        except Exception:
            return {}

    # ── 창 크기 — 화면에 맞추기(1.0.3) ──────────────────────────────────
    def _screen_of_window(self):
        """창 가운데가 있는 모니터 — 없으면 주 모니터."""
        return (QApplication.screenAt(self.frameGeometry().center())
                or self.screen() or QApplication.primaryScreen())

    def _apply_plan(self, screen, keep_size: bool = False, center: bool = False) -> WindowPlan | None:
        """그 화면에 맞는 최소 크기를 걸고, 창이 화면보다 크면 줄인다.
        keep_size: 저장된 크기를 살린다(화면보다 클 때만 줄임). 아니면 규칙의 기본 크기로."""
        if screen is None:
            self.resize(*DEFAULT_WINDOW)  # 화면을 모를 땐 넘치지 않을 쪽(큰 창은 넓이를 잰 뒤에만)
            self.setMinimumSize(*MIN_WINDOW)
            return None
        avail = screen.availableGeometry()
        plan = initial_window(avail.width(), avail.height())
        self.setMinimumSize(*plan.min_size)
        fw, fh = FRAME_ALLOWANCE
        if keep_size:
            w = min(self.width(), max(plan.min_size[0], avail.width() - fw))
            h = min(self.height(), max(plan.min_size[1], avail.height() - fh))
            if (w, h) != (self.width(), self.height()):
                self.resize(w, h)
        else:
            self.resize(*plan.size)  # 최대화로 열어도 풀었을 때 이 크기 — 화면을 넘는 1600x900 으로 돌아가지 않게
            self._start_maximized = plan.maximized
        self._center_on_show = center
        if center:
            self._move_inside(avail, center=True)
        self._narrow_screen = plan.narrow
        return plan

    def show_initial(self) -> None:
        """main 에서 — 작은 화면이면 최대화로 띄우고, 띄운 뒤 실제 테두리로 한 번 더 확인한다."""
        self._shown_once = True
        if self._start_maximized:
            self.showMaximized()
        else:
            self.show()
        QApplication.processEvents()
        if not self.isMaximized():
            # 띄우기 전엔 제목줄이 없어, 그때 맞춘 가운데는 띄운 뒤 제목줄만큼 아래로 밀려 화면 아래를 넘었다
            # (실화면 실측: 쓸 수 있는 높이 688 에서 1px 넘침). 실제 테두리로 다시 맞춘다.
            screen = self._screen_of_window()
            if screen is not None:
                self._move_inside(screen.availableGeometry(), center=getattr(self, "_center_on_show", False))
        self._check_fits()
        self._notify_narrow_once()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        # 최대화를 풀면 띄우기 전에 정한(제목줄 없던) 위치로 돌아가 아래가 넘쳤다 — 풀린 뒤 화면 안으로.
        # 상태 신호가 올 땐 창이 아직 최대화 자리에 있고, 윈도우가 원래 위치로 되돌리는 건 그 뒤라(실화면 실측
        # 1.875초 신호 → 1.934초 이동) 신호에서 바로 맞추면 헛돈다 → 그 뒤 첫 이동·크기 변경에서 맞춘다.
        if e.type() == QEvent.Type.WindowStateChange:
            self._settle_after_restore = not (self.isMaximized() or self.isMinimized())
            # 랭커 픽 멈춤·재개는 여기 두지 않는다 — 최소화·복원은 spontaneous hide/show 이벤트로도 와서(Qt 문서 ·
            # offscreen 실측) hideEvent·showEvent 가 이미 한다. 여기 두었던 줄은 지워도 테스트가 그대로였다(16단계 변이 #24)
            if getattr(self, "_notice_after_restore", False) and not self.isMinimized():  # __init__ 중에도 온다
                self._notice_after_restore = False
                # 상태가 바뀐 직후엔 창이 아직 제자리가 아니다 — 한 바퀴 뒤 그 창 위에
                QTimer.singleShot(0, self.ask_notice_update_once)

    def moveEvent(self, e) -> None:
        super().moveEvent(e)
        self._settle_if_restored()
        self._follow_dialogs()

    def _follow_dialogs(self) -> None:
        """열린 대화상자(안내·정보·선수 카드 등)가 메인 창을 따라온다 — 메인 창만 다른 모니터로 옮겨져 안내 창이 주
        모니터에 홀로 남았다(2026-10-06 실측). 모달이 떠 있는 동안 사용자는 메인 창을 못 끌므로, 여기 오는 건 윈도우·
        다른 프로그램이 옮긴 경우뿐이다."""
        for d in self.findChildren(QDialog, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if d.isVisible():
                place_over_parent(d)

    # resizeEvent 는 아래(업데이트 카드 자리 잡기)에 하나만 — 두 번 정의하면 뒤의 것만 남는다
    def _settle_if_restored(self) -> None:
        if getattr(self, "_settle_after_restore", False):
            self._settle_after_restore = False
            QTimer.singleShot(0, self._keep_on_screen)

    def _keep_on_screen(self) -> None:
        if self.isMaximized() or self.isMinimized() or not self.isVisible():
            return
        screen = self._screen_of_window()
        if screen is not None and not screen.availableGeometry().contains(self.frameGeometry()):
            self._move_inside(screen.availableGeometry())

    def _move_inside(self, avail, center: bool = False) -> None:
        """창(테두리 포함)을 쓸 수 있는 영역 안으로 — center 면 가운데로."""
        fg = self.frameGeometry()
        if center:
            fg.moveCenter(avail.center())
        x = min(max(fg.left(), avail.left()), avail.right() - fg.width() + 1)
        y = min(max(fg.top(), avail.top()), avail.bottom() - fg.height() + 1)
        if (x, y) != (self.frameGeometry().left(), self.frameGeometry().top()):
            self.move(x, y)

    def _check_fits(self) -> None:
        """띄운 뒤 — 실제 테두리 포함 크기가 쓸 수 있는 영역을 넘으면 최대화(FRAME_ALLOWANCE 추정이 틀렸을 때)."""
        if self.isMaximized() or self.isFullScreen():
            return
        screen = self._screen_of_window()
        if screen is None:
            return
        avail, fg = screen.availableGeometry(), self.frameGeometry()
        if fg.width() > avail.width() or fg.height() > avail.height():
            self.showMaximized()

    def _notify_narrow_once(self) -> None:
        """폭조차 1280 이 안 되는 화면 — 막는 창 대신 상태줄로, 처음 한 번만."""
        if not getattr(self, "_narrow_screen", False):
            return
        try:
            s = self._settings()
            if s.value("window/narrow_hinted"):
                return
            s.setValue("window/narrow_hinted", 1)
        except Exception:
            pass
        self.statusBar().showMessage(NARROW_SCREEN_MSG, 30000)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        if hasattr(self, "_pick_loader"):
            self.stop_api_loaders()  # X(트레이 숨김)·최소화 둘 다 여기로 온다 — 안 보는 동안 받지 않게(U2 · 1회차 A·B)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if hasattr(self, "_pick_loader"):
            QTimer.singleShot(0, self.start_visible_api_loader)  # 트레이 [열기] · 다시 보임 — 그 화면이면 잇는다(E9b)
        handle = self.windowHandle()
        if handle is not None and not getattr(self, "_screen_hooked", False):
            self._screen_hooked = True
            handle.screenChanged.connect(self._on_screen_changed)
            self._watch_screen(handle.screen())

    def _watch_screen(self, screen) -> None:
        """그 화면의 배율·작업 표시줄 변경도 같은 재판정으로 — 모니터 이동(screenChanged)과 다른 신호다."""
        old = self._watched_screen
        if old is not None:
            for sig in (old.availableGeometryChanged, old.logicalDotsPerInchChanged):
                try:
                    sig.disconnect(self._on_screen_metrics_changed)
                except (TypeError, RuntimeError):
                    pass
        self._watched_screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self._on_screen_metrics_changed)
            screen.logicalDotsPerInchChanged.connect(self._on_screen_metrics_changed)

    def _on_screen_changed(self, screen) -> None:
        self._watch_screen(screen)
        # 한 바퀴 뒤에 — 모니터를 옮기는 순간 Qt 가 배율에 맞춰 크기를 다시 정하며 여기서 맞춘 크기를 덮어썼다(실측)
        QTimer.singleShot(0, lambda: self._refit(screen))

    def _on_screen_metrics_changed(self, *_) -> None:
        QTimer.singleShot(0, lambda: self._refit(self._watched_screen))

    def _refit(self, screen) -> None:
        """창이 다른 화면으로 갔거나 화면이 바뀌었다 — 최소 크기를 다시 정하고, 넘치면 맞춘다."""
        if screen is None:
            return
        if self.isMaximized() or self.isFullScreen():
            self.setMinimumSize(*initial_window(screen.availableGeometry().width(),
                                                screen.availableGeometry().height()).min_size)
            return
        self._apply_plan(screen, keep_size=True)
        avail, fg = screen.availableGeometry(), self.frameGeometry()
        if not avail.contains(fg):  # 크기는 맞췄는데 일부가 화면 밖 — 안으로 옮긴다
            self._move_inside(avail)

    # ── UI ────────────────────────────────────────────────────────────
    PAGE_SEARCH, PAGE_MAIN = 0, 1

    def _build_ui(self) -> None:
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_search_page())  # 0
        self.stack.addWidget(self._build_main_page())    # 1
        if config.DEMO:
            box = QWidget()
            lay = QVBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)
            lay.addWidget(self._build_demo_band())
            lay.addWidget(self.stack, 1)
            self.setCentralWidget(box)
        else:
            self.setCentralWidget(self.stack)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setMaximumHeight(14)
        # 96 W2 — 마지막 검색에서 받지 못한 경기(0 이면 숨김 · 이유별 수와 할 일은 말풍선) · 검색창에서 시작한 검색만 고친다
        self.lb_missed = QLabel("")
        self.lb_missed.setVisible(False)
        self.statusBar().addPermanentWidget(self.lb_missed)
        self.statusBar().addPermanentWidget(self.progress, 1)
        self._release: updatecheck.Release | None = None
        self._update_worker: UpdateCheckWorker | None = None
        self._update_click_at: float | None = None
        self._download_worker: UpdateDownloadWorker | None = None
        self.statusBar().showMessage("구단주명을 입력하세요.")

    def _build_demo_band(self) -> QWidget:
        """둘러보기(96 O2) 창 맨 위 띠 — 지어낸 자료라는 것과 [키 넣고 시작]."""
        band = QFrame()
        band.setObjectName("demoBand")
        band.setStyleSheet(f"#demoBand {{ background: {T.ACCENT_SOFT}; }}")
        row = QHBoxLayout(band)
        row.setContentsMargins(16, 8, 16, 8)
        lb = QLabel("둘러보기 화면입니다. 보이는 경기와 구단주는 모두 지어낸 자료입니다.")
        row.addWidget(lb, 1)
        self.btn_demo_start = QPushButton("키 넣고 시작")
        self.btn_demo_start.setToolTip("둘러보기를 닫고 API 키를 넣는 창으로 앱을 다시 켭니다.")
        self.btn_demo_start.clicked.connect(self.start_real_app)
        row.addWidget(self.btn_demo_start)
        return band

    def start_real_app(self) -> None:
        """[키 넣고 시작] — 데모 전 원래 env 로 진짜 앱을 띄우고 자기는 끝난다(같은 뮤텍스가 아니라 둘이 잠깐 겹쳐도 된다)."""
        sess = demo.session()
        env = demo.restart_env(sess) if sess is not None else demo.child_env(())
        try:
            demo.spawn(demo.launch_cmd(False), env)
        except OSError as e:
            self.statusBar().showMessage(f"앱을 다시 켜지 못했습니다: {e}")
            return
        if self.shell is not None:
            self.shell.quit_app()
        else:
            self.close()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._settle_if_restored()

    def start_update_check(self) -> None:
        """켤 때 한 번 + 트레이 상주 중 UPDATE_CHECK_EVERY_H 마다(tray.AppShell) — 테스트·스크린샷이 네트워크를
        안 타게 main·껍데기에서만 부른다. 앞 확인이 아직 돌거나 내려받는 중이면 건너뛴다."""
        if (self._update_worker and self._update_worker.isRunning()) or \
                (self._download_worker and self._download_worker.isRunning()):
            return
        self._update_worker = UpdateCheckWorker()
        self._update_worker.found.connect(self._on_update_found)
        self._update_worker.latest.connect(self._on_update_latest)
        self._update_worker.unknown.connect(self._on_update_unknown)
        self._update_worker.season_notice.connect(self._on_season_notice)
        self._set_update_status("업데이트 확인 중…")
        self._update_worker.start()

    def check_update_now(self) -> None:
        """버전 칸을 눌렀다(75 U10) — 창을 계속 띄워 두면 새 판을 최대 UPDATE_CHECK_EVERY_H 늦게 안다. 켜는 확인과 같은
        조건(끄는 설정 · 첫 동의 전)을 따르고, 연달아 눌러도 UPDATE_ON_CLICK_MIN_S 안에는 한 번만 묻는다."""
        if not config.UPDATE_CHECK or config.notice_needed():
            return
        now = time.monotonic()
        if self._update_click_at is not None and now - self._update_click_at < config.UPDATE_ON_CLICK_MIN_S:
            return
        self._update_click_at = now
        self.start_update_check()

    def _on_season_notice(self, notice) -> None:
        """릴리스 본문의 시즌 종료일 공지를 저장 — 받을 때는 형식·범위만 봤고, 지금 시즌과의 대조는 쓸 때
        (predict.resolve_notice). 공지가 빠진 릴리스가 와도 마지막 저장값을 쓴다 — 그 시즌 동안만(대조가 버린다)."""
        end, start = notice
        s = self._settings()
        if s.value("season/end") == end.isoformat() and s.value("season/start") == start.isoformat():
            return
        s.setValue("season/end", end.isoformat())
        s.setValue("season/start", start.isoformat())
        s.sync()
        self._load_predict(self._ouid)

    def _season_notice(self):
        s = self._settings()
        try:
            return (datetime.fromisoformat(str(s.value("season/end"))).date(),
                    datetime.fromisoformat(str(s.value("season/start"))).date())
        except (TypeError, ValueError):
            return None

    def ask_notice_update_once(self) -> None:
        """옛 동의자에게 바뀐 안내를 다시 묻는다 — 창이 **사용자에게 보일 때** 실행당 한 번(숨긴 창에서 띄우면 게임 중
        초점을 뺏는다). 일반 실행 · 트레이 [열기] · 두 번째 실행의 "창 앞으로"가 부른다. 취소하면 옛 동의 그대로."""
        if self._notice_asked or not config.notice_update_pending() or not self.isVisible():
            return
        if self.isMinimized():
            # isVisible 은 최소화돼도 참이다. 그대로 띄우면 부모 자리를 몰라 주 모니터(게임 중) 가운데에 떴다
            # (2026-10-06 사용자 — exe 를 최소화로 켜 2번 모니터로 옮기는 사이) → 창이 돌아오면 그때(changeEvent)
            self._notice_after_restore = True
            return
        self._notice_asked = True
        self.ask_notice_update()

    def show_changes_once(self, fresh: bool) -> None:
        """업데이트 뒤 처음 보일 때 한 번 "바뀐 점"(84 H2). fresh = 이번 실행에서 처음 동의했다(새로 깐 사람 — 기록만).
        숨김·최소화면 적지 않고 넘긴다(다음 실행에 보인다 — 게임 중 초점을 뺏지 않게, ask_notice_update_once 와 같은 까닭)."""
        if not self.isVisible() or self.isMinimized():
            return
        s = self._settings()
        seen = str(s.value(updatecheck.SEEN_VERSION_KEY, "") or "")
        if seen == config.APP_VERSION:
            return
        s.setValue(updatecheck.SEEN_VERSION_KEY, config.APP_VERSION)
        s.sync()
        if fresh:
            return   # 새로 깔았다 — 옛 버전으로 내려온 경우는 changes_between 이 빈 글을 준다
        text = updatecheck.changes_between(updatecheck.read_changelog(), seen, config.APP_VERSION)
        if text:
            ChangesDialog(text, self).exec()

    def ask_notice_update(self, parent: QWidget | None = None) -> bool:
        """다시 묻는 창 + 뒷처리 한 곳 — 창이 보일 때 · 빈 탭 [안내 보고 동의] · [정보] 수집 켜기(parent = 그 창)가 같이 쓴다."""
        ok = NoticeDialog(parent or self, reask=True).exec() == QDialog.DialogCode.Accepted
        self._render_elo()   # 따라가기 버튼 툴팁이 동의 여부를 따른다
        self._refresh_pitch_cards()   # 동의 직후 — 막혀 있던 축구장 칩이 바로 읽기 시작(ROADMAP 2.1.1 3회차)
        # 다시 묻는 창에서 웹 데이터를 끄면 수집도 꺼진다 — 그 길로도 랭커 픽 데이터를 지운다. 동의했으면 바로 받기 시작(E9b)
        self.sync_ranker_pick_data()
        self.start_visible_api_loader()
        self._sync_card_backfill(start=ok)   # 안내 12 수락 직후 — 토글이 켜져 있을 때만 받기 시작(꺼져 있으면 아무것도 안 함)
        return ok

    def attach_rank_sched(self, sched: RankCollectScheduler) -> None:
        """랭킹 수집 예약은 창 밖(tray.AppShell)에 산다 — 창을 숨기거나 기록을 내려놓아도 돌게. 창은 상태만 받는다."""
        self._rank_sched = sched
        sched.status.connect(self._on_rank_collect_status)
        sched.outcome.connect(self._on_rank_collect_outcome)
        sched.maintained.connect(self._on_rank_maintained)   # 길 ③ 정리 끝(바뀐 게 있을 때만)

    def attach_owner_sched(self, sched: OwnerDistScheduler) -> None:
        """구단주 분포 예약도 창 밖(tray.AppShell)에 산다. 창은 끄는 길을 알려 주고(_sync_owner_dist) 알림만 받는다."""
        self._owner_sched = sched
        sched.switched_off.connect(self._on_owner_dist_off)
        sched.dist_changed.connect(self.refresh_owner_dist_views)   # 새 done 분포 — 칩·문장 다시(PyQt 7: _invalidate)

    def attach_squad_sched(self, sched: SquadCmpScheduler) -> None:
        """같은 OVR 비교 자료 예약(122)도 창 밖(tray.AppShell)에 산다. 창은 끄는 길을 알려 주고(_sync_squad_cmp) 알림만 받는다."""
        self._squad_sched = sched
        sched.switched_off.connect(self._on_squad_cmp_off)
        sched.finished.connect(self._on_squad_cmp_round)
        sched.purged.connect(lambda: self._squad_cmp_changed(drop=True))

    # 같은 OVR 대비를 쓰는 화면 키(122 ③) — [점수·예측] 묶음은 키 밖(_render_elo 가 늘 그린다)이라 직접 다시 칠한다
    SQUAD_CMP_VIEW_KEYS = ("dashboard", "ranktrend")

    def _on_squad_cmp_round(self, res) -> None:
        """받기 한 실행이 끝났다 — 새로 저장한 선발이 있을 때만 낡음 표시(보이는 화면을 그 자리에서 다시 그리지 않는다)."""
        if getattr(res, "saved", 0) > 0:
            self._squad_cmp_changed()

    def _squad_cmp_changed(self, drop: bool = False) -> None:
        """선발·스냅숏이 바뀌었다 → 판본을 올리고 쓰는 화면에 낡음 표시. drop(지웠다) = 쥔 값을 바로 버리고 보이는 자리도 거둔다
        — 지운 남의 선발 값이 화면에 남지 않게. 도는 계산의 늦은 결과는 열쇠(판본)가 달라 버려진다."""
        self._squad_cmp_rev += 1
        if drop:
            self._squad_cmp = None
            self._render_squad_cmp()
            if self.top3_data:
                self._invalidate("ranktrend")
            self._invalidate("dashboard")
            return
        self._dirty.update(self.SQUAD_CMP_VIEW_KEYS)

    def _squad_cmp_key(self) -> tuple:
        now = datetime.now()
        ended = [s.end_at for s in self._rank_seasons if s.end_at <= now]
        return (self._ouid, self._nick, self._squad_cmp_rev, self._card_rev, max(ended) if ended else None, now.date())

    def _squad_cmp_value(self):
        """쓰는 화면이 부른다 → 지금 열쇠의 SquadCompare(못 냈으면 None). 열쇠가 낡았으면 계산을 띄우고 None — 끝나면 다시 그린다.
        squads.db 가 없으면(토글을 켠 적 없음·지움·둘러보기) 띄우지 않는다."""
        if config.DEMO:
            import demodata   # 둘러보기만 — 지어낸 값(요청 0 · 파일 0)
            return demodata.squad_compare() if self._ouid else None
        key = self._squad_cmp_key()
        if self._squad_cmp is not None and self._squad_cmp[0] == key:
            return self._squad_cmp[1]
        if not config.squads_db_path().exists() or self._released or self._quitting:
            return None
        if any(w.isRunning() and w._key == key for w in self._squad_cmp_workers):
            return None
        for w in self._squad_cmp_workers:
            w.cancel()
        self._squad_cmp_workers = [w for w in self._squad_cmp_workers if w.isRunning()]
        self._squad_cmp_req += 1
        w = SquadCmpWorker(self._squad_cmp_req, key, self._ouid, self._nick, key[4])
        w.ready.connect(self._on_squad_cmp_ready)
        self._squad_cmp_workers.append(w)
        w.start()
        return None

    def _on_squad_cmp_ready(self, payload) -> None:
        req, key, res = payload
        if req != self._squad_cmp_req or key != self._squad_cmp_key():
            return   # 늦은 결과(사람·판본이 바뀌었다) — 지금 열쇠로는 다음 그리기가 다시 띄운다
        self._squad_cmp = (key, res)
        self._render_squad_cmp()
        for k in self.SQUAD_CMP_VIEW_KEYS:
            self._invalidate(k)

    def attach_card_sched(self, sched: CardBackfillScheduler) -> None:
        """카드 정보 자동 채우기 예약도 창 밖(tray.AppShell)에 산다. 창은 끄는 길을 알려 주고(_sync_card_backfill) 알림만 받는다."""
        self._card_sched = sched
        sched.switched_off.connect(self._on_card_backfill_off)
        sched.finished.connect(self._on_card_round_done)
        sched.yield_to = self._specup_fetching
        sched.idle.connect(self._on_card_sched_idle)

    CARD_VIEW_KEYS = ("history", "trades", "pricew", "tactics", "players", "luck")   # 카드 정보·시세를 쓰는 화면(113)

    def _on_card_round_done(self, res) -> None:
        """카드 백필 한 바퀴가 끝났다(10분마다 · 할 일이 없거나 막힌 날에도 온다) — 새로 저장한 것이 있을 때만 낡음 표시.
        지금 보이는 화면을 그 자리에서 다시 그리지 않는다(고른 줄·스크롤·펼친 날짜 칸이 날아간다 · 2회차 N7) — 다음에 들어올 때 새 값.
        표시만 하고 fifa.db 를 열지 않아 지우는 중에도 괜찮다."""
        if getattr(res, "done", 0) <= 0:
            return
        self._card_data_changed()
        self._specup_reset()

    def _card_data_changed(self) -> None:
        """저장된 카드 정보·시세·팀컬러 목록이 바뀌었다(카드 자동 채우기 · 스펙업 받기) — 판본을 올리고 쓰는 화면에 낡음 표시."""
        self._card_rev += 1
        if not self._ouid or self._released or self._quitting:
            return
        self._dirty.update(self.CARD_VIEW_KEYS)

    def _on_card_sched_idle(self) -> None:
        """카드 자동 채우기 한 바퀴가 끝났다 — 그동안 미룬 스펙업 받기가 있으면 잇는다."""
        if self._specup_visible():
            self.start_visible_api_loader()

    def tc_data_changed(self) -> None:
        """팀컬러 창이 이름표·단계표를 새로 받았을 수 있다 — [이력] 이 다음에 다시 센다."""
        self._card_rev += 1
        self._specup_reset()   # 121 — 팀컬러 번호를 이 목록에서 찾는다
        if self._ouid:
            self._dirty.add("history")

    def _card_state(self, conn):
        """카드 정보 화면의 빈 화면 사유 — 예약이 들고 있는 마지막 상태로만(화면 스레드에서 수요를 세지 않는다)."""
        return core.card_screen_state(conn, datetime.now().date(), getattr(self._card_sched, "last", None))

    def _on_card_backfill_off(self, reason: str) -> None:
        self.statusBar().showMessage(f"카드 정보 자동 채우기: {cardcollect.OFF_REASON_TEXT.get(reason, reason)}", 0)

    def _sync_card_backfill(self, start: bool = False) -> None:
        """끄는 길(웹 데이터·동의·다시 묻는 창)과 안내 12 수락에서 — 예약이 .env 를 다시 읽어 맞춘다(창만 있는 테스트에선 없음)."""
        if self._card_sched is not None:
            self._card_sched.sync(start=start)

    def _on_owner_dist_off(self, reason: str) -> None:
        self.statusBar().showMessage(f"구단주 분포 받기: {ownerdist.OFF_REASON_TEXT.get(reason, reason)}", 0)
        self.refresh_owner_dist_views()   # 꺼졌다 — 분포 판정을 거둔다

    def _sync_owner_dist(self) -> None:
        """끄는 길(수집·웹 데이터·동의·지우기·키)에서 — 예약이 .env 를 다시 읽어 멈추고 지운다(창만 있는 테스트에선 없음).
        분포 판정도 거둔다(허용이 꺼졌으면 _dist_basis 가 None) — 예약이 없는 창에서도."""
        if self._owner_sched is not None:
            self._owner_sched.sync()
        self.refresh_owner_dist_views()

    def _on_squad_cmp_off(self, reason: str) -> None:
        self.statusBar().showMessage(f"같은 OVR 비교 자료: {squadcmp.OFF_REASON_TEXT.get(reason, reason)}", 0)

    def _sync_squad_cmp(self) -> None:
        """끄는 길(수집·웹 데이터·동의·지우기·키)에서 — 예약이 .env 를 다시 읽어 멈추고 전부 지운다(창만 있는 테스트에선 없음)."""
        if self._squad_sched is not None:
            self._squad_sched.sync()
        self._sync_card_backfill()   # 카드 요청 줄의 둘째 몫이 같은 관문이다

    def _on_rank_collect_outcome(self, out) -> None:
        """수집 회차가 끝났다(UI 스레드) — 따라가기 점·컷이 새로 생겼을 수 있으니 지금 계정 ELO 를 다시 읽는다(작업 스레드).
        D6(스스로 끔)이면 랭커 픽 데이터를 여기서 지운다 — 수집 스레드에서 지우면 돌던 로더의 저장과 겹친다(3회차 A)."""
        if getattr(out, "disabled_by_block", False):
            config.read_env_switches()  # 수집 스레드가 .env 에 껐다 — 이 프로세스 전역도 맞춘다
            self.sync_ranker_pick_data()
        if getattr(out, "kind", None) in ("ok", "fresh") and self._ouid:
            self._load_elo(self._ouid)
        if getattr(out, "kind", None) in ("ok", "fresh"):
            self._invalidate_rank_views()   # 새 스냅숏 — 대상·후보·추이·메타가 바뀌었다(길 ① 회차 끝)

    def _on_rank_collect_status(self, text: str, important: bool) -> None:
        # 검색이 돌 땐 그쪽 진행이 상태줄 주인이다 — 중요한 알림(스스로 꺼짐·연속 실패)만 덮는다
        if important or not (self._loader and self._loader.isRunning()):
            self.statusBar().showMessage(text, 0 if important else 15000)

    def start_cache_prune(self) -> None:
        """켤 때 한 번 — main 에서만 부른다(테스트가 실제 캐시 폴더를 건드리지 않게)."""
        self._prune_worker = CachePruneWorker(self._api)
        self._prune_worker.start()

    def start_grade_holo(self) -> None:
        """켤 때 한 번 — 11~13강 배지 바탕(넥슨 그림 한 장). 한 번 받으면 캐시라 다음부터 요청이 없다. 못 받으면 그러데이션."""
        loader = IconLoader([("grade", 11, images.GRADE_HOLO_URL)], self._icon_dir)
        loader.loaded.connect(lambda _k, _key, path: self._on_grade_holo(path))
        loader.finished.connect(lambda ld=loader: self._icon_loaders.remove(ld) if ld in self._icon_loaders else None)
        self._icon_loaders.append(loader)
        loader.start()

    def _on_grade_holo(self, path) -> None:
        if set_grade_holo(path):
            for w in self.findChildren(QWidget):   # 이미 그려진 배지(표·줄 목록·축구장)도 바꾼다 — 켤 때 한 번뿐
                w.update()

    def start_prefetch(self) -> None:
        """켤 때 한 번 — 마지막으로 검색한 계정의 저장된 경기를 뒤에서 읽어 둔다(화면은 검색 화면 그대로).
        그 계정을 검색하면 DB 읽기를 건너뛴다. main 과, 검색 전에 내려놓았다 다시 열 때(reload_after_release) 부른다."""
        last = self._last_account()
        if last:
            self._prefetch = SavedPrefetch(last[0], config.DEFAULT_MATCH_TYPE)

    def _set_update_status(self, text: str, button: str = "") -> None:
        """왼쪽 아래 버전 카드(두 화면) — 늘 보이는 한 자리. 떠 있는 카드는 3.7.2 에 없앴다(같은 말을 두 곳에서 했다)."""
        for c in self._version_cards:
            c.set_status(text, button)

    def _on_update_latest(self) -> None:
        self._set_update_status("최신 버전입니다")

    def _on_update_unknown(self) -> None:
        # 확인을 못 했는데 '최신'이라 하면 거짓말 — 그렇다고 말한다
        self._set_update_status("업데이트 확인 못 함")

    def _on_update_found(self, rel) -> None:
        self._release = rel
        installed = updatecheck.install_dir() is not None and bool(rel.setup_url)
        self._set_update_status(f"새 버전 {rel.tag}", "업데이트" if installed else "받으러 가기")

    def _on_update_clicked(self) -> None:
        rel = self._release
        if rel is None:
            return
        if updatecheck.install_dir() is None or not rel.setup_url:
            # 포터블·소스 실행 — 설치 위치를 앱이 관리하지 않으니 페이지만 연다
            QDesktopServices.openUrl(QUrl(rel.page_url))
            return
        if UpdateConfirmDialog(rel, self).exec() != QDialog.DialogCode.Accepted:
            return
        for c in self._version_cards:
            c.set_busy(True, "내려받는 중…")
        self._download_worker = UpdateDownloadWorker(rel)
        for c in self._version_cards:
            self._download_worker.progress.connect(c.set_progress)
        self._download_worker.done.connect(self._on_update_downloaded)
        self._download_worker.failed.connect(self._on_update_failed)
        self._download_worker.start()

    def _on_update_downloaded(self, path: str) -> None:
        try:
            updatecheck.launch_installer(Path(path))
        except OSError as e:
            self._on_update_failed(f"설치 파일을 실행하지 못했습니다: {e}")
            return
        self._quit_app()  # 파일이 잠기지 않게 바로 끝낸다 — 설치 파일이 끝나면 다시 켠다(트레이로 숨기면 안 된다)

    def _quit_app(self) -> None:
        if self.shell is not None:
            self.shell.quit_app()
        else:
            self.close()

    def _on_update_failed(self, msg: str) -> None:
        for c in self._version_cards:
            c.set_busy(False)
        page = self._release.page_url if self._release else config.RELEASES_URL
        QMessageBox.warning(self, "업데이트 실패", f"{msg}\n\n직접 받기: {page}")

    def _build_search_page(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.addStretch(1)

        # 검은 배경에 텍스트/입력창만 떠 있으면 휑해 보여서, 제목·검색창·최근
        # 검색을 부드러운 카드형 박스 하나로 감싼다.
        centering = QHBoxLayout()
        centering.addStretch(1)
        box = QFrame()
        box.setMaximumWidth(760)
        box.setStyleSheet(
            f"QFrame {{ background: {T.PANEL}; border: 1px solid {T.CARD_BORDER};"
            f" border-radius: {T.RADIUS_CARD}px; }}")
        box_v = QVBoxLayout(box)
        box_v.setContentsMargins(40, 36, 40, 32)
        box_v.setSpacing(0)

        title = QLabel(config.APP_NAME)
        title.setObjectName("searchTitle")
        f = QFont()
        f.setPointSize(T.PT_TITLE)
        f.setBold(True)
        title.setFont(f)
        title.setStyleSheet(f"color: {T.ACCENT}; border: none;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box_v.addWidget(title)

        sub = QLabel("넥슨·EA 와 무관한 비공식 프로그램")
        sub.setStyleSheet(f"color: {T.TEXT_DIM}; border: none; font-size: {T.PX_L}px;")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box_v.addWidget(sub)
        box_v.addSpacing(24)

        row = QHBoxLayout()
        row.addStretch(1)
        self.ed_search = QLineEdit()
        self.ed_search.setObjectName("bigSearch")
        self.ed_search.setPlaceholderText("구단주명을 입력해주세요.")
        self.ed_search.setFixedWidth(580)
        self.ed_search.setFixedHeight(56)
        ef = QFont()
        ef.setPointSize(T.PT_L)
        self.ed_search.setFont(ef)
        self.ed_search.returnPressed.connect(self._on_search)
        btn = QPushButton("🔍")
        btn.setObjectName("primary")
        btn.setFixedSize(64, 56)
        btn.clicked.connect(self._on_search)
        row.addWidget(self.ed_search)
        row.addWidget(btn)
        row.addStretch(1)
        box_v.addLayout(row)

        self.lb_search_msg = QLabel("")
        self.lb_search_msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lb_search_msg.setStyleSheet(f"color: {T.ERROR}; border: none;")
        box_v.addSpacing(8)
        box_v.addWidget(self.lb_search_msg)

        # 최근 검색 기록 — 클릭하면 바로 재검색.
        box_v.addSpacing(20)
        lb_recent = QLabel("최근 검색")
        lb_recent.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")
        lb_recent.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box_v.addWidget(lb_recent)

        self.row_recent = QHBoxLayout()
        self.row_recent.addStretch(1)
        box_v.addLayout(self.row_recent)

        centering.addWidget(box)
        centering.addStretch(1)
        outer.addLayout(centering)

        outer.addStretch(2)
        outer.addWidget(self._attribution_label(), 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(self._about_button(), 0, Qt.AlignmentFlag.AlignHCenter)
        ver = self._version_bar()
        ver.setFixedWidth(VersionCard.WIDTH)
        outer.addWidget(ver, 0, Qt.AlignmentFlag.AlignLeft)  # 왼쪽 아래 구석
        return w

    def _version_bar(self) -> QWidget:
        """버전 카드 — 창 제목 대신 왼쪽 아래(검색 화면 구석 · 메인 화면 사이드바 맨 아래). 업데이트 상태 · [업데이트] ·
        내려받기 진행이 이 카드에만 있다(3.7.2 사용자: 오른쪽 아래 떠 있던 카드를 없애고 이 칸을 그 크기로).
        상태줄 왼쪽은 안 쓴다 — showMessage 가 늘 덮어 가려진다(2026-10-02)."""
        card = VersionCard(config.APP_VERSION)
        card.version_clicked.connect(self.check_update_now)
        card.update_clicked.connect(self._on_update_clicked)
        self._version_cards.append(card)
        return card

    def _about_button(self) -> QPushButton:
        """[정보] — 이용 안내·개인정보·라이선스, 넥슨 홈페이지 데이터 켜고 끄기. 두 화면에 하나씩."""
        btn = QPushButton("정보 · 이용 안내")
        btn.setObjectName("aboutButton")
        btn.setFlat(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f"color: {T.TEXT_DIM}; font-size: {T.PX_XS}px; border: none;"
                          " text-decoration: underline; padding: 0;")
        btn.clicked.connect(self._open_about)
        return btn

    def _open_about(self) -> None:
        AboutDialog(self).exec()

    @staticmethod
    def _attribution_label() -> QLabel:
        """넥슨 오픈API 약관 제6조④ 출처 표기 — API 데이터가 보이는 화면마다 둔다."""
        lb = QLabel(ATTRIBUTION)
        lb.setObjectName("attribution")
        lb.setStyleSheet(f"color: {T.TEXT_DIM}; font-size: {T.PX_XS}px; border: none;")
        return lb

    RECENT_SEARCH_LIMIT = 5
    RECENT_LIST_LIMIT = 10   # 위쪽 이름 칸 목록(76)

    def _refresh_recent(self) -> None:
        """검색 화면의 '최근 검색' 칩을 최신순 5개로 다시 그린다."""
        while self.row_recent.count() > 1:  # 맨 앞 stretch 는 남긴다
            item = self.row_recent.takeAt(1)
            if item.widget():
                item.widget().deleteLater()

        mine = None
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                rows = store.recent_searches(conn, max(self.RECENT_SEARCH_LIMIT, self.RECENT_LIST_LIMIT))
                try:
                    mine = store.my_account(conn, config.DEFAULT_MATCH_TYPE)
                except Exception:
                    mine = None   # 내 계정을 못 읽어도 최근 검색 칩은 남긴다(108 리뷰)
            finally:
                conn.close()
        except Exception:
            rows = []
        if mine is not None:
            # 108 C — 내 계정은 맨 앞에 고정(칩 수는 그대로 · 폭 예산을 안 늘린다)
            rows = [mine] + [r for r in rows if r["ouid"] != mine["ouid"]]
        # 위쪽 이름 칸 목록(76) — 칩보다 길게(칩은 시작 화면 한 줄이라 5개)
        self._recent_model.setStringList([r["nickname"] or r["ouid"][:8] for r in rows[:self.RECENT_LIST_LIMIT]])
        rows = rows[:self.RECENT_SEARCH_LIMIT]

        self._chip_btns = {}
        for r in rows:
            nick = r["nickname"] or r["ouid"][:8]
            chip = QPushButton(f"{MY_ACCOUNT_CHIP} · {nick}" if r is mine else nick)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, n=nick: self._search_recent(n))
            self._chip_btns[r["ouid"]] = chip
            self.row_recent.addWidget(chip)
        self.row_recent.addStretch(1)
        self._chip_apply()

    def _chip_tip(self, ouid: str) -> str:
        v = self._chip_cache.get((ouid, core.filter_version()))
        if v is None or not v[0]:
            return ""
        n, w, d, l, mixed = v
        return f"최근 {n}판 {w}승 {d}무 {l}패 승률 {win_rate_text(w, d, l, mixed, short=True)}"

    def _chip_apply(self) -> None:
        """지금 있는 칩에 캐시된 미리보기를 달고, 없는 계정은 로더로 읽는다. 메모리를 내려놓은 상태·지우는 중에는 빈 줄(M10)."""
        if not self._chip_btns:
            return
        if self._released or STORE_FIFA in CLEARING or "all" in CLEARING:
            for chip in self._chip_btns.values():
                chip.setToolTip("")
            return
        fv = core.filter_version()
        for k in [k for k in self._chip_cache if k[1] != fv]:
            del self._chip_cache[k]        # 지난 판본 값은 버린다(쌓이지 않게)
        missing = []
        for ouid, chip in self._chip_btns.items():
            chip.setToolTip(self._chip_tip(ouid))
            if (ouid, fv) not in self._chip_cache:
                missing.append(ouid)
        if not missing:
            return
        self._chip_workers = [w for w in self._chip_workers if w.isRunning()]
        if self._chip_workers:
            self._chip_again = True      # 도는 로더가 끝나면 모자란 것을 다시 읽는다
            return
        w = ChipPreviewLoader(missing, fv)
        w.ready.connect(self._on_chip_preview)
        self._chip_workers.append(w)
        w.start()

    def _on_chip_preview(self, payload) -> None:
        fv, out = payload
        if fv == core.filter_version():
            for ouid, v in out.items():
                self._chip_cache[(ouid, fv)] = v
        again, self._chip_again = self._chip_again or fv != core.filter_version(), False
        for ouid, chip in self._chip_btns.items():
            if shiboken6.isValid(chip):
                chip.setToolTip(self._chip_tip(ouid))
        if again:
            QTimer.singleShot(0, self._chip_apply)

    def _search_recent(self, nickname: str) -> None:
        # 시작 화면 칩·위쪽 이름 칸 목록 둘 다 — _on_search 는 보이는 화면의 칸을 읽으므로 둘 다 채운다
        self.ed_search.setText(nickname)
        for ed in self._nick_edits:
            ed.setText(nickname)
        self._on_search()

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.InputMethod and obj in getattr(self, "_name_ime_edits", ()):
            self._on_name_ime(obj, event)
        # 위쪽 이름 칸 — 누르면 최근 검색 전부를 펼친다(치면 QCompleter 가 알아서 거른다). 포커스만으로는 안 연다 —
        # 창이 뜨거나 검색이 끝나 포커스가 돌아올 때마다 목록이 튀어나온다. 이름이 차 있어도 누르면 연다(늘 이름이 있다)
        if (obj is getattr(self, "_recent_edit", None)
                and event.type() == QEvent.Type.MouseButtonPress
                and self._recent_model.rowCount()):
            comp = obj.completer()
            comp.setCompletionPrefix("")
            comp.complete()
        return super().eventFilter(obj, event)

    def _top_bar(self) -> QFrame:
        """상단 바 — 재검색 + 시즌·빠른 범위·새 경기 확인(75 — "등록" 콤보는 안 써서 뺐다 · 2026-11-02 사용자).

        어느 메뉴에 있든 같은 필터가 걸린다. 예전엔 랭커/분석 두 페이지가 바를
        하나씩 가져서 리스트(_nick_edits 등)로 묶었는데, 이제 하나뿐이어도
        조작 코드는 그대로 리스트를 돈다.
        """
        def group() -> tuple[QWidget, QHBoxLayout]:
            g = QWidget()
            lay = QHBoxLayout(g)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            return g, lay

        left, h = group()
        # 76 — "← 검색" 은 이름 칸과 겹쳐 뺐다(사용자 26). 시작 화면에만 있던 최근 검색은 이 칸의 목록으로:
        # 빈 칸을 누르면 전부 · 치면 걸러진다(QCompleter — 모달이 아니라 화면 스모크 차단 목록이 안 는다)
        ed = QLineEdit()
        ed.setPlaceholderText("구단주명")
        ed.setFixedWidth(170)
        ed.returnPressed.connect(self._on_search)
        self._recent_model = QStringListModel(self)
        comp = QCompleter(self._recent_model, ed)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.activated.connect(self._search_recent)
        ed.setCompleter(comp)
        ed.installEventFilter(self)
        self._recent_edit = ed
        btn = QPushButton("조회")
        btn.setObjectName("primary")
        btn.clicked.connect(self._on_search)
        for x in (ed, btn):
            h.addWidget(x)
        self._nick_edits.append(ed)
        self._search_btns.append(btn)

        sep = QFrame()
        sep.setFixedSize(1, 26)
        sep.setStyleSheet(f"background: {T.BORDER}; border: none;")

        middle, h = group()
        # 시즌 필터가 먼저 걸리고, 그 안에서 빠른 범위(cb_range)가 판수·날수를 자른다.
        lb_season = QLabel("시즌")
        lb_season.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.cb_season = NoScrollComboBox()
        self.cb_season.addItem("전체", None)
        self.cb_season.currentIndexChanged.connect(self._on_season_changed)
        h.addWidget(lb_season)
        h.addWidget(self.cb_season)
        h.addSpacing(8)

        # 빠른 범위(76) — 시즌으로 거른 뒤 최신 N판 / 최근 N일. 옛 "1 ~ 100 [적용]" 자리. 자르는 화면은
        # RANGE_KEYS 뿐이다(U11). 검색 때 이미 전량을 받아 두므로 "새 경기 확인"은 그 사이 새 경기만 다시 묻는다.
        self.cb_range = ChoiceChips(self.RANGE_ITEMS)
        self.cb_range.setToolTip("경기 목록 · 선수 지표 · 전술 · 슛 맵 · 결정력 · 랭커 비교 · 구단주 비교 · 대시보드 경기 결과를 자릅니다.\n"
                                 "날 범위는 마지막 경기 날부터 셉니다. 상대 전적·팀컬러 등은 시즌 전체 그대로입니다.")
        self.cb_range.currentIndexChanged.connect(self._on_range_changed)
        self.lb_total = QLabel("")
        self.lb_total.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.btn_more = QPushButton("⟳  새 경기 확인")
        self.btn_more.setObjectName("primary")
        self.btn_more.setToolTip(
            "검색할 때 이미 받을 수 있는 만큼 전부 받아 둡니다.\n"
            "이 버튼은 그 사이 새로 생긴 경기가 있는지 다시 확인합니다.")
        self.btn_more.clicked.connect(self._on_search)
        h.addWidget(self.cb_range)
        h.addSpacing(4)
        h.addWidget(self.lb_total)
        # 109 U7 — 기본 꺼짐(지금 숫자 그대로). 켜면 끊김·연습으로 표시한 판을 모든 숫자·문장에서 빼고, 막대에 몇 판을 뺐는지 늘 보인다
        self.chk_exclude = QCheckBox("표시한 판 빼고 보기")
        self.chk_exclude.setToolTip("끊김·연습으로 표시한 경기를 승률 등 모든 숫자와 문장에서 뺍니다. 경기 목록에는 흐리게 남습니다.\n"
                                    "등급·보상·스쿼드처럼 넥슨이 기록한 값은 그대로입니다.")
        self.chk_exclude.setChecked(self._exclude_on)
        self.chk_exclude.toggled.connect(self._on_exclude_toggled)
        self.lb_excluded = QLabel("")
        self.lb_excluded.setStyleSheet(f"color: {T.WARN};")
        self.lb_excluded.setVisible(False)
        # 가운데 묶음은 두 줄 배치에서도 한 줄이라 거기 더하면 창 최소 폭이 밀린다 — 오른쪽(새 경기 확인 옆)에 둔다
        right, rh = group()
        rh.addWidget(self.chk_exclude)
        rh.addWidget(self.lb_excluded)
        rh.addWidget(self.btn_more)
        self.top_bar = WrapBar(left, middle, right, sep=sep)
        return self.top_bar

    # 왼쪽 메뉴 — (묶음 제목, [(메뉴 이름, 페이지 빌더 이름 또는 Tabs)]). 묶음 제목이
    # None 이면 제목 없이 바로 메뉴. 페이지 순서는 이 표의 순서다.
    # 2.1.1 — 한 메뉴 안의 구획은 페이지 안 탭(Tabs). sid 는 보던 탭을 기억하는 설정 키(view/tab/<sid>) —
    # 메뉴 이름(한글)을 설정 키로 쓰지 않는다. 탭 하나 = 예전 구획 위젯 그대로(그리기 코드는 안 바꿨다).
    NAV = [
        (None, [("대시보드", "_build_dashboard_page")]),
        ("경기", [("경기 목록", "_build_matches_tab"),
                 ("상대 전적", Tabs("opps", (("전적", "_build_opponents_tab"),
                                            ("상대 순위", "_build_opp_rank_tab")))),
                 ("상대 팀컬러", "_build_teamcolor_tab"),   # 77 B — 옛 [팀컬러 승률]·[팀컬러 랭킹]
                 ("구단주 비교", "_build_compare_tab")]),
        ("흐름", [("흐름 분석", "_build_analysis_tab"),
                 ("승률 그래프", Tabs("trend", (("등급", "_build_grade_tab"),   # 77 C — "최근 N일 승률" 은 [기간별 성적]으로
                                              ("점수·예측", "_build_elo_tab"),
                                              ("일별 기록", "_build_calendar_tab"),
                                              ("순위 변동", "_build_rank_move_tab")))),
                 ("기간별 성적", "_build_period_tab"),   # 77 A — 옛 [기간별 추이]·[시즌별 성적]
                 ("내 기록", "_build_records_tab"),   # 88 U1 — 업적(늘 저장 전체라 범위 버튼이 붙는 [기간별 성적] 밖에)
                 ("플레이 기록", Tabs("playlog", (("세션", "_build_sessions_tab"),   # 97 — 세션·경기를 돌린 시간·연패 끊는 패턴
                                              ("경기 시간", "_build_playtime_tab"),
                                              ("연패", "_build_streakbreak_tab")))),
                 ("시즌 돌아보기", "_build_review_tab")]),   # 97 조각 2 — 시즌 하나를 한 장으로(X1 지난 시즌 같은 시점 · F5 카드)
        ("경기력", [("승부처 분석", Tabs("clutch", (("선제골·역전", "_build_clutch_tab"),
                                              ("리드·골 흐름", "_build_goal_flow_tab")))),
                   ("성적 진단", Tabs("diagnosis", (("상대·점유율", "_build_diagnosis_tab"),
                                                ("규율·불운", "_build_discipline_tab"),
                                                ("등급 체류", "_build_divstay_tab"),
                                                ("운 범위", "_build_luck_tab"),
                                                ("경기 습관", "_build_habits_tab"),
                                                ("FC 보상", "_build_rewards_tab"),
                                                ("자리별 수준", "_build_poslevel_tab"),
                                                ("분포 대비", "_build_distcmp_tab")))),   # 97 X3
                   ("전술·경기 결과", Tabs("tactics", (("전술", "_build_tactics_tab"),
                                                   ("경기 결과", "_build_results_tab"),
                                                   ("패스 스타일", "_build_pass_style_tab")))),
                   ("슛 맵", Tabs("shotmap", (("슛 맵", "_build_shotmap_tab"),
                                            ("공격 루트", "_build_attack_route_tab"))))]),
        ("선수", [("선수 지표", Tabs("players", (("지표", "_build_players_tab"),
                                             ("결정력", "_build_finishing_tab"),   # 77 E — 옛 메뉴 [선수별 결정력]
                                             ("랭커 비교", "_build_ranker_compare_tab")))),
                 ("포지션별 최다 상대", Tabs("posopp", (("축구장", "_build_position_opp_tab"),
                                                     ("카드별", "_build_opp_cards_tab")))),
                 ("스쿼드·이적", Tabs("squad", (("타임라인", "_build_timeline_tab"),
                                             ("가계부", "_build_ledger_tab"),
                                             ("이력", "_build_history_tab"),
                                             ("영입 전후", "_build_arrivals_tab"),
                                             ("주간 시세", "_build_price_week_tab")))),
                 ("강화 비용", "_build_enhance_tab")]),
        # 2.1.1 새 묶음 — 아직 빈 메뉴는 config.HIDDEN_NAV_UNTIL_READY 에 이름을 넣어 숨긴다(16·17단계가 채웠다)
        ("랭커", [("랭킹 추이", Tabs("ranktrend", (("추이", "_build_rank_trend_tab"),
                                              ("메타 변화", "_build_meta_trend_tab"),
                                              ("점수 분포", "_build_elo_dist_tab"),
                                              ("주간 요약", "_build_weekly_tab"),
                                              ("보상", "_build_reward_board_tab"),
                                              ("예측 되짚기", "_build_predict_check_tab")))),
                 ("메타 분석", Tabs("rankmeta", (("팀컬러", "_build_tc_board_tab"),   # 67 R1 — 옛 [가성비]를 합쳤다(U1)
                                              ("하루 승률", "_build_day_wr_tab"),
                                              ("구단가치", "_build_value_bins_tab"),
                                              ("구간 평균", "_build_tier_means_tab"),
                                              ("승률→점수", "_build_wr_elo_tab"),
                                              ("포지션 특성", "_build_position_trait_tab")))),
                 ("랭커 픽", Tabs("rankerpick", (("픽", "_build_ranker_pick_tab"),
                                              ("추천", "_build_recommend_tab"),
                                              ("비슷한 랭커", "_build_similar_tab"),
                                              ("스펙업 순서", "_build_specup_tab")))),   # 121
                 ("선수로 구단주 찾기", "_build_card_owner_tab")]),
        ("도움말", [("산출 방법", "_build_methods_page"),    # 2.9.1 D2 — 정적 글(methods.py)
                   ("소개", "_build_intro_page")]),        # 96 O3 — 처음 켤 때 본 소개 세 장을 다시
    ]
    # 1.x 메뉴 이름 → 2.1.1 의 (메뉴, 탭). settings.ini 의 view/page 가 옛 이름이면 새 자리로 연다(U4 — 알림 띠는 없다)
    OLD_PAGE_NAMES = {
        "랭커와 비교": ("선수 지표", "랭커 비교"),
        "스쿼드 타임라인": ("스쿼드·이적", "타임라인"),
        "이적시장 가계부": ("스쿼드·이적", "가계부"),
        "선수별 결정력": ("선수 지표", "결정력"),   # 77 E
        "팀컬러 승률": ("상대 팀컬러", None),        # 77 B
        "팀컬러 랭킹": ("상대 팀컬러", None),
        "기간별 추이": ("기간별 성적", None),       # 77 A
        "시즌별 성적": ("기간별 성적", None),
    }
    # 지운 탭 → 새 탭(메뉴별). settings.ini 의 보던 탭이 옛 이름이면 새 자리로 연다
    OLD_TAB_NAMES = {"메타 분석": {"가성비": "팀컬러"},   # 67 R1 — [가성비]는 [팀컬러] 목록의 한 칸이 됐다(U1)
                     "승률 그래프": {"승률·등급": "등급"}}    # 77 C — 승률 부분은 [기간별 성적]으로 갔다

    def _build_main_page(self) -> QWidget:
        """검색 이후 화면 — 왼쪽 메뉴 + (상단 바 / 메뉴별 페이지)."""
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(T.SIDEBAR_W)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 20, 0, 12)
        sv.setSpacing(4)
        brand = QLabel("감독모드")  # config.APP_NAME 을 두 줄로 — 사이드바 폭에 한 줄로 안 들어간다
        brand.setObjectName("brand")
        brand_sub = QLabel("전적 분석 · 비공식")
        brand_sub.setObjectName("brandSub")
        for lb in (brand, brand_sub):
            lb.setContentsMargins(24, 0, 0, 0)
            sv.addWidget(lb)
        sv.addSpacing(12)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sv.addWidget(self.nav, 1)

        prof = QFrame()
        prof.setObjectName("profileBox")
        pv = QVBoxLayout(prof)
        pv.setContentsMargins(12, 8, 12, 8)
        pv.setSpacing(4)
        self.lb_profile = QLabel("-")
        pf = QFont()
        pf.setPointSize(T.PT_M)
        pf.setBold(True)
        self.lb_profile.setFont(pf)
        self.lb_sub = QLabel("-")
        self.lb_sub.setWordWrap(True)
        self.lb_sub.setStyleSheet(f"color: {T.TEXT_DIM}; font-size: {T.PX_S}px;")
        pv.addWidget(self.lb_profile)
        pv.addWidget(self.lb_sub)
        pwrap = QHBoxLayout()
        pwrap.setContentsMargins(12, 0, 12, 0)
        pwrap.addWidget(prof)
        sv.addLayout(pwrap)
        sv.addSpacing(8)
        attr = self._attribution_label()
        attr.setWordWrap(True)  # 사이드바 폭이 고정이라 넘치면 접는다
        attr.setContentsMargins(24, 0, 12, 0)
        sv.addWidget(attr)
        about = QHBoxLayout()
        about.setContentsMargins(24, 0, 12, 0)
        about.addWidget(self._about_button())
        about.addStretch(1)
        sv.addLayout(about)
        ver_row = QHBoxLayout()
        ver_row.setContentsMargins(12, 4, 12, 0)   # 카드라 사이드바 폭을 거의 다 쓴다(글줄 들여쓰기 24 대신 12)
        ver_row.addWidget(self._version_bar())
        sv.addLayout(ver_row)
        h.addWidget(side)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(20, 16, 20, 12)
        rv.setSpacing(12)
        rv.addWidget(self._top_bar())
        self.pages = QStackedWidget()
        rv.addWidget(self.pages, 1)
        self._content = right   # 78 ③a — 넓은 창에서 본문이 끝에서 끝까지 늘어 가운데가 비지 않게(최대 폭 · 가운데)
        self._content_box = CenteredMax(right, config.CONTENT_MAX_W)
        h.addWidget(self._content_box, 1)

        # 팀컬러 두 탭이 빌드 중에 채우는 목록 — 빌더보다 먼저 있어야 한다.
        self._teamcolor_fetch_btns: list[QPushButton] = []
        self._teamcolor_status_labels: list[QLabel] = []
        self._teamcolor_note_labels: list[QLabel] = []
        self._teamcolor_min_spins: list[QSpinBox] = []
        self._teamcolor_min_units: list[QLabel] = []   # "경기 이상만" — 섞인 식이면 "승패 판 이상만"(거르기도 rated)
        # 57 K8 팀컬러 종류·비주류 거르기 — 팀컬러 표 다섯이 같은 값(한쪽을 바꾸면 다 같이)
        self._tc_filters: list[tuple] = []   # (라벨, 고르기, 켜기) — 콤보 꼴 (QLabel, NoScrollComboBox, QCheckBox) · 칩 꼴 (ChoiceChips ×2, 칩)
        self._tc_kind: str | None = None
        self._tc_minor_only = False
        self._page_index: dict[str, int] = {}
        self._page_tabs: dict[str, PageTabs] = {}   # 메뉴 이름 → 페이지 안 탭(Tabs 인 메뉴만)
        self._tab_sid: dict[str, str] = {}          # 메뉴 이름 → 보던 탭 설정 키(view/tab/<sid>)
        for section, entries in self.NAV:
            if section:
                head = QListWidgetItem(section)
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                f = QFont()
                f.setPointSize(T.PT_XS)
                f.setBold(True)
                head.setFont(f)
                self.nav.addItem(head)
                # 묶음의 메뉴가 전부 숨김이면 제목도 숨긴다
                head.setHidden(all(n in config.HIDDEN_NAV_UNTIL_READY for n, _b in entries))
            for name, builder in entries:
                if isinstance(builder, Tabs):
                    tabs = PageTabs()
                    for tab_name, tab_builder in builder.tabs:
                        tabs.add_tab(tab_name, getattr(self, tab_builder)())
                    tabs.changed.connect(lambda _i, n=name: self._on_tab_changed(n))
                    self._page_tabs[name], self._tab_sid[name] = tabs, builder.sid
                    page = self._wrap_page(name, tabs)
                    page.add_to_title_row(tabs.take_bar())
                else:
                    page = getattr(self, builder)()
                    if builder != "_build_dashboard_page":
                        page = self._wrap_page(name, page)
                idx = self.pages.addWidget(VScrollArea(page))
                self._page_index[name] = idx
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, idx)
                self.nav.addItem(item)
                item.setHidden(name in config.HIDDEN_NAV_UNTIL_READY)
        self.nav.currentItemChanged.connect(self._on_nav_changed)
        self.nav.setCurrentRow(0)
        return w

    @staticmethod
    def _wrap_page(title: str, body: QWidget) -> QWidget:
        """기존 탭 내용을 제목 달린 흰 카드 하나로 감싼다(내용은 그대로)."""
        card = Card(title)
        card.body.addWidget(body, 1)
        return card

    def _on_nav_changed(self, cur, _prev=None) -> None:
        if cur is None:
            return
        idx = cur.data(Qt.ItemDataRole.UserRole)
        if idx is not None:
            self.pages.setCurrentIndex(idx)
            self._on_view_opened()

    def _on_tab_changed(self, menu: str) -> None:
        """탭 클릭(E2) — 그 메뉴가 지금 보이는 메뉴일 때만. 메뉴 클릭과 같은 길(_on_view_opened)."""
        if self._current_page_name() == menu:
            self._on_view_opened()

    def _on_view_opened(self) -> None:
        """메뉴나 탭으로 한 자리(메뉴, 탭)를 열었다 — 낡았으면 지금 그린다(_render_all 은 보이는 것만 그린다)."""
        key = self.KEY_OF_VIEW.get(self._current_view())
        if key == "trades":
            self._dirty.add("trades")  # 상태는 DB 에 있다 — 열 때마다 다시 읽는다(키 확인 중 · 받는 중)
            self.start_trades()
        if key in self.PICK_DATA_KEYS or key == "predcheck":
            self._dirty.add(key)  # 받은 만큼이 DB 에 있다 — 열 때마다 다시 읽는다(예측 되짚기는 내 계정 확정·새 예측 줄에 달려 작은 표 둘)
        if key in self.PICK_KEYS or key in (self.TRAIT_KEY, self.SPECUP_KEY):
            self.start_visible_api_loader()  # 다른 쪽 로더는 거기서 멈추게 하고, 그게 끝나면(finished) 이쪽이 뜬다
        else:
            self.stop_api_loaders()  # 다른 자리로 갔다 — 사람 사이에서 멈춘다(받은 만큼은 남는다 · U2)
        self._render_current_page()

    def _go_page(self, name: str, tab: str | None = None) -> None:
        """그 메뉴(와 탭)로 — 탭이 None 이면 그 메뉴의 **첫 탭**(기억된 탭이 아니라 — 대시보드 카드가 늘 같은 자리로).
        없는 이름·숨긴 메뉴·없는 탭이면 아무것도 안 한다(예전엔 idx=None 이 묶음 제목 줄과 같다고 판정돼 제목 줄로 갔다)."""
        idx = self._page_index.get(name)
        if idx is None or name in config.HIDDEN_NAV_UNTIL_READY:
            return
        tabs = self._page_tabs.get(name)
        if tabs is not None:
            if tab is not None and tab not in tabs.names():
                return
            # 메뉴를 바꾸기 전에 탭을 먼저 — 바꾼 뒤에 고르면 옛 탭을 한 번 그리고 다시 그린다
            tabs.set_current(tab if tab is not None else 0, emit=self._current_page_name() == name)
        elif tab is not None:
            return
        for row in range(self.nav.count()):
            if self.nav.item(row).data(Qt.ItemDataRole.UserRole) == idx:
                self.nav.setCurrentRow(row)
                return

    def _go_target(self, target: tuple[str, str | None]) -> None:
        """대시보드 카드 대상 (메뉴, 탭 또는 None)."""
        self._go_page(*target)

    def _current_view(self) -> tuple[str | None, str | None]:
        """(지금 메뉴, 그 메뉴의 지금 탭 — 탭 없는 메뉴면 None)."""
        menu = self._current_page_name()
        tabs = self._page_tabs.get(menu or "")
        return menu, (tabs.current_name() if tabs is not None else None)

    def _build_pending_page(self) -> QWidget:
        """아직 빈 메뉴(config.HIDDEN_NAV_UNTIL_READY) — 숨겨 두므로 보통은 안 보인다."""
        lb = QLabel("준비 중입니다.")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        return lb

    def _build_dashboard_page(self) -> QWidget:
        """대시보드 — 카드 배치·채우기는 dashboard.DashboardPage. 랭커 카드만
        여기서 만들어 넘긴다(_render_ranker 가 데이터센터 값으로 채운다)."""
        self.card_ranker = RankerCard()
        self.dashboard = DashboardPage(self.card_ranker)
        self.dashboard.navigate.connect(self._go_target)
        return self.dashboard

    def _build_teamcolor_fetch_row(self) -> tuple[QHBoxLayout, QPushButton, QLabel]:
        """상대 팀컬러 조회 단추·상태 줄(77 B 전엔 두 탭에 하나씩 — 목록은 그 흔적. 지금은 한 벌)."""
        row = QHBoxLayout()
        btn = QPushButton("상대 팀컬러 불러오기")
        btn.setStyleSheet(T.OUTLINE_BUTTON_QSS)
        btn.clicked.connect(lambda: self._on_fetch_team_colors())   # clicked 의 checked 가 web 으로 가지 않게
        lb = QLabel("")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        row.addWidget(btn)
        row.addSpacing(8)
        row.addWidget(lb)
        row.addStretch(1)
        self._teamcolor_fetch_btns.append(btn)
        self._teamcolor_status_labels.append(lb)
        return row, btn, lb

    def _teamcolor_note(self) -> QLabel:
        """팀컬러 목록 위 상태 줄 — 줄이 빠진 이유(아는 상대 없음 · 숨긴 종류 수)만(78 ①)."""
        note = self._note_label()
        note.hide()
        self._teamcolor_note_labels.append(note)
        return note

    def _teamcolor_min_row(self) -> QHBoxLayout:
        """최소 경기 수 필터. 기본 = 흐림 기준(config.TEAMCOLOR_MIN_GAMES)."""
        row = QHBoxLayout()
        lb = QLabel("최소")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        sp = QSpinBox()
        sp.setRange(1, 999)
        sp.setValue(config.TEAMCOLOR_MIN_GAMES)
        sp.setFixedWidth(64)
        sp.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        sp.valueChanged.connect(self._on_teamcolor_min_changed)
        lb2 = QLabel("경기 이상만")
        lb2.setStyleSheet(f"color: {T.TEXT_DIM};")
        row.addWidget(lb)
        row.addWidget(sp)
        row.addWidget(lb2)
        row.addSpacing(16)
        row.addWidget(self._tc_filter_box())
        row.addStretch(1)
        self._teamcolor_min_spins.append(sp)
        self._teamcolor_min_units.append(lb2)
        return row

    # 57 K8 — 종류는 엠블럼 경로의 앞 칸(teamcolor.KIND_LABEL) · 비주류 = 1만 명 중 MINOR_USERS 미만(순위 구간과 무관)
    TC_FILTER_KEYS = ("teamcolor", "daywr", "tcboard", "tiermeans")

    def _tc_filter_box(self) -> QWidget:
        """[팀컬러 종류 ▾] [□ 비주류만] — 재료가 없으면 그 부품만 숨긴다(_tc_keep)."""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        lb = QLabel("팀컬러 종류")
        cb = NoScrollComboBox()
        cb.addItem("전체", None)
        for kind, name in (("countries", "국가"), ("crests", "클럽"), ("teamcolorboost", "강화")):
            cb.addItem(name, kind)
        cb.setToolTip("팀컬러 엠블럼 종류로 거릅니다. 엠블럼을 모르는 팀컬러는 '전체' 에서만 보입니다")
        chk = QCheckBox("비주류만")
        chk.setToolTip(f"랭킹 1만 명 중 {config.MINOR_USERS}명 미만이 쓰는 팀컬러만 보여 줍니다. 순위 구간을 좁혀도 기준은 1만 명 전체입니다.")
        cb.currentIndexChanged.connect(lambda _i, c=cb: self._on_tc_filter(c.currentData(), self._tc_minor_only))
        chk.toggled.connect(lambda on: self._on_tc_filter(self._tc_kind, on))
        for x in (lb, cb, chk):
            h.addWidget(x)
        self._tc_filters.append((lb, cb, chk))
        return box

    def _tc_filter_chips(self) -> QWidget:
        """67 R1 [전체 | 국가 | 클럽 | 강화] [비주류] — 콤보 꼴(_tc_filter_box)과 같은 상태(_tc_kind · _tc_minor_only)를 같은
        (라벨, 고르기, 켜기) 셋으로 쓴다(U4). [전체] = 종류 전체 + 비주류 끔 · [비주류]는 종류와 같이 켤 수 있다."""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        chips = ChoiceChips([("전체", None), ("국가", "countries"), ("클럽", "crests"), ("강화", "teamcolorboost")])
        chips.setToolTip("팀컬러 엠블럼 종류로 거릅니다. 엠블럼을 모르는 팀컬러(이름이 겹쳐 '구분 전' 인 것 포함)는 '전체' 에서만 보입니다")
        minor = chip_toggle("비주류")
        minor.setToolTip(f"랭킹 1만 명 중 {config.MINOR_USERS}명 미만이 쓰는 팀컬러만 보여 줍니다. 순위 구간을 좁혀도 기준은 1만 명 전체입니다.")
        chips.currentIndexChanged.connect(
            lambda _i, c=chips: self._on_tc_filter(c.currentData(), self._tc_minor_only if c.currentData() is not None else False))
        chips.buttons[0].clicked.connect(lambda: self._tc_minor_only and self._on_tc_filter(None, False))   # 이미 [전체] 일 때도 비주류를 끈다
        minor.toggled.connect(lambda on: self._on_tc_filter(self._tc_kind, on))
        h.addWidget(chips)
        h.addWidget(minor)
        self._tc_filters.append((chips, chips, minor))
        return box

    def _on_tc_filter(self, kind, minor: bool) -> None:
        """두 값을 늘 같이 받는다 — 한쪽만 받던 첫 판은 (None, False)로 '초기화' 하면 종류가 그대로 남았다."""
        self._tc_kind, self._tc_minor_only = kind, bool(minor)
        for _lb, cb, chk in self._tc_filters:
            cb.blockSignals(True)
            chk.blockSignals(True)
            cb.setCurrentIndex(max(0, cb.findData(self._tc_kind)))
            chk.setChecked(self._tc_minor_only)
            cb.blockSignals(False)
            chk.blockSignals(False)
        for key in self.TC_FILTER_KEYS:
            self._invalidate(key)

    def _tc_keep(self):
        """팀컬러 라벨 → 남기나. 거르기가 꺼져 있으면 None(전부). 쓸 재료가 없으면 그 거르기는 숨기고 안 건다."""
        emblems = self._emblem_map()
        counts = (self._rank_read(core.usage_counts) or {}).get("team_color", {})
        for lb, cb, chk in self._tc_filters:
            lb.setVisible(bool(emblems))
            cb.setVisible(bool(emblems))
            chk.setVisible(bool(counts))
        kind = self._tc_kind if emblems else None
        minor = self._tc_minor_only and bool(counts)
        if kind is None and not minor:
            return None

        def keep(label: str) -> bool:
            if not label:
                return False
            if kind is not None and (emblems.get(label) or "").split("/", 1)[0] != kind:
                return False
            return not minor or core.is_minor_color(counts, teamcolor.name_of(label))
        return keep

    def _on_teamcolor_min_changed(self, value: int) -> None:
        for sp in self._teamcolor_min_spins:
            if sp.value() != value:
                sp.blockSignals(True)
                sp.setValue(value)
                sp.blockSignals(False)
        self._invalidate("teamcolor")

    def _teamcolor_min_games(self) -> int:
        return self._teamcolor_min_spins[0].value() if self._teamcolor_min_spins else config.TEAMCOLOR_MIN_GAMES

    TC_INFO_TIP = "고른 팀컬러의 랭커 1만 명 숫자와 넥슨 데이터센터의 단계별 효과·적용 선수"

    def _teamcolor_pick_row(self, min_row: QHBoxLayout) -> tuple[QHBoxLayout, QPushButton]:
        """최소 경기 줄 + 오른쪽 [팀컬러 정보](고른 줄이 없으면 꺼짐 — ⑥). 한 번 누름이 두 번 누름 앞에 오는 함정을 피해
        창은 단추로만 연다(1·2회차 [중])."""
        btn = QPushButton("팀컬러 정보")
        btn.setStyleSheet(T.OUTLINE_BUTTON_QSS)
        btn.setToolTip(self.TC_INFO_TIP)
        btn.setEnabled(False)
        min_row.addWidget(btn)
        return min_row, btn

    def _build_teamcolor_tab(self) -> QWidget:
        """[상대 팀컬러](77 B) — 옛 [팀컬러 승률] 줄 목록에 [팀컬러 랭킹]의 팀가치(보조 글 · 정렬)를 얹었다."""
        w = QWidget()
        v = QVBoxLayout(w)
        row, _, _ = self._build_teamcolor_fetch_row()
        v.addLayout(row)
        v.addWidget(self._teamcolor_note())
        min_row = self._teamcolor_min_row()
        self.cb_tc_rate_sort = NoScrollComboBox()
        for key, text in self.TC_SORTS:
            self.cb_tc_rate_sort.addItem(text, key)
        self.cb_tc_rate_sort.currentIndexChanged.connect(lambda _i: self._show_tc_rate_rows())
        min_row.insertWidget(min_row.count() - 1, self.cb_tc_rate_sort)   # 늘어남 앞
        min_row, self.btn_tc_rate_info = self._teamcolor_pick_row(min_row)
        v.addLayout(min_row)
        self.tc_rate_list = RateRowList()
        self.tc_rate_list.activated.connect(
            lambda idx: self._show_teamcolor_players(idx.data(ROW_ROLE).key) if idx.isValid() else None)
        self.tc_rate_list.selectionModel().currentChanged.connect(
            lambda cur, _p: self.btn_tc_rate_info.setEnabled(cur.isValid()))
        self.btn_tc_rate_info.clicked.connect(
            lambda: self._open_teamcolor_effect(self.tc_rate_list.current().key) if self.tc_rate_list.current() else None)
        self._tc_rate_rows: list[RateRow] = []
        v.addWidget(self.tc_rate_list, 1)
        return w

    def _build_grade_tab(self) -> QWidget:
        """승률 그래프 [등급] 탭(77 C — 옛 [승률·등급]에서 승률 부분을 [기간별 성적]으로 뺐다) — 등급 계단 · 슈퍼 챔피언스."""
        w = QWidget()
        v = QVBoxLayout(w)

        # 등급 계단(66 G1) — 매 경기 당시 division 이 상세에 저장돼 있어 추가 조회 없음. 범위는 점수 그래프와 같은
        # 이번 시즌(U1) · 시즌 콤보도 안 본다(R1 — 저장된 전체에서 시즌 시작으로 자른다).
        self.gb_division = QGroupBox("등급")
        dv = QVBoxLayout(self.gb_division)
        self.division_chart = charts.DivisionRunChart()
        dv.addWidget(self.division_chart)
        self.zoom_division = ZoomBar()   # 구간 단위로 좁힌다(55 G1)
        self.zoom_division.range_changed.connect(lambda _a, _b: self._draw_division())
        dv.addWidget(self.zoom_division)
        v.addWidget(self.gb_division, 1)

        # 슈퍼 챔피언스 달성 기록 — 시즌 필터 무시(평생 기록). _render_sc_records 가 채운다.
        self.gb_sc = QGroupBox("슈퍼 챔피언스 달성 기록")
        sv = QVBoxLayout(self.gb_sc)
        self.lb_sc_list = QLabel("")
        self.lb_sc_list.setWordWrap(True)
        self.lb_sc_list.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lb_sc_nexon = QLabel("")
        self.lb_sc_nexon.setWordWrap(True)
        self.lb_sc_nexon.setStyleSheet(f"color: {T.TEXT_DIM};")
        for lb in (self.lb_sc_list, self.lb_sc_nexon):
            sv.addWidget(lb)
        v.addWidget(self.gb_sc)
        return w

    # 견주기 보기 칩(3.16.1) — 3.16.2 에 [구간 시작 대비] 를 뺐다(사용자 "실제 점수로 표기되어서 그 점수를 비교" ·
    # 두 시즌의 0점 기준 날이 달라 +1,682 대 +555 처럼 서로 다른 구간을 견줬다)
    ELO_VIEWS = ("점수", "순위", "점수별 도달")

    @classmethod
    def elo_view_index(cls, saved) -> int:
        """저장된 칩 이름 → 번호. 이름으로 저장한다(3.16.2) — 3.16.1 은 번호로 저장해서 칩을 하나 빼면 "1"(구간 시작 대비)이
        [순위] 로 열렸다. 모르는 값(옛 번호 포함)은 [점수]."""
        return cls.ELO_VIEWS.index(saved) if saved in cls.ELO_VIEWS else 0
    ELO_VIEW_KEY = "elo/cmp_view"
    ELO_AXIS_KEY = "elo/cmp_axis"   # 3.16.3 — 없으면 진행률

    @staticmethod
    def elo_axis_index(saved) -> int:
        return ELO_AXES.index(saved) if saved in ELO_AXES else 0

    def _build_elo_tab(self) -> QWidget:
        """승률 그래프 [점수·예측] 탭 — ELO(랭킹 점수) 지금 시즌만(시즌 필터와 무관). 읽기는 EloLoader,
        그리기는 _render_elo 가 들고 있는 값으로."""
        w = QWidget()
        v = QVBoxLayout(w)
        self._elo_title = "ELO(랭킹 점수, 지금 시즌)"
        self.gb_elo = QGroupBox(self._elo_title)
        self.gb_elo.setToolTip(glossary.tip("elo"))
        ev = QVBoxLayout(self.gb_elo)
        top = QHBoxLayout()
        self.lb_elo_tier = QLabel("")
        self.lb_elo_tier.setWordWrap(True)
        self.lb_elo_tier.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
        top.addWidget(self.lb_elo_tier, 1)
        self.btn_elo_track = QPushButton("")
        self.btn_elo_track.setStyleSheet(T.OUTLINE_BUTTON_QSS)
        self.btn_elo_track.clicked.connect(self._on_elo_track_clicked)
        self.seg_elo = self._day_hour_switch()
        # 지난 시즌과 견주기 — 가로축을 시즌 시작부터 N일째로 바꿔 두 시즌 점수를 겹친다(sessions.elo_pace)
        self.seg_elo_cmp = Segmented(["이번 시즌", "지난 시즌과 견주기"])
        self.seg_elo_cmp.changed.connect(lambda _i: self._on_elo_cmp_changed())
        top.addWidget(self.seg_elo_cmp, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.seg_elo, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.btn_elo_track)
        ev.addLayout(top)
        self.lb_elo_note = QLabel("")
        self.lb_elo_note.setWordWrap(True)
        self.lb_elo_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        ev.addWidget(self.lb_elo_note)
        # 비교 요약 표(3.16.1) — 같은 일수 · 같은 진행률 · 고른 구간. 두 선 높이를 눈으로 재지 않게
        self.tbl_elo_cmp = self._make_table(ELO_PACE_COLUMNS)
        self.tbl_elo_cmp.setVisible(False)
        ev.addWidget(self.tbl_elo_cmp)
        self.elo_pace_summary_shown = None   # 테스트가 읽는다(표에 쓴 PaceSummary)
        self.lb_elo_cmp = QLabel("")
        self.lb_elo_cmp.setWordWrap(True)
        self.lb_elo_cmp.setStyleSheet(f"color: {T.TEXT};")
        self.lb_elo_cmp.setVisible(False)
        ev.addWidget(self.lb_elo_cmp)
        self.elo_pace_shown = None   # 테스트가 읽는다(견주기 모드에서 그린 EloPace)
        self.elo_span_shown = None   # 〃 고른 구간의 EloSpan
        # 견주기 보기(3.16.1 조각 2) — 견주기 모드에서만 보인다 · 고른 칸은 다음에 켤 때도
        self.seg_elo_view = Segmented(list(self.ELO_VIEWS), self.elo_view_index(self._settings().value(self.ELO_VIEW_KEY)))
        self.seg_elo_view.changed.connect(self._on_elo_view_changed)
        self.seg_elo_view.setVisible(False)
        # 가로축 기준(3.16.3) — [진행률 | 일수] · 길이를 모르면 진행률 칸을 잠그고 일수로 그린다(저장 값은 그대로)
        self.seg_elo_axis = Segmented(list(ELO_AXES), self.elo_axis_index(self._settings().value(self.ELO_AXIS_KEY)))
        self.seg_elo_axis.changed.connect(self._on_elo_axis_changed)
        self.seg_elo_axis.setVisible(False)
        self.elo_cmp_by_pct = False   # 테스트가 읽는다(마지막으로 그린 기준)
        vrow = QHBoxLayout()
        vrow.addWidget(self.seg_elo_axis)
        vrow.addWidget(self.seg_elo_view)
        vrow.addStretch(1)
        ev.addLayout(vrow)
        self.elo_chart = charts.AreaTrendChart()
        self.elo_chart.setMinimumHeight(config.ELO_CHART_MIN_H)   # 3.16.1 — 두 시즌 선을 가르기 쉽게 크게
        ev.addWidget(self.elo_chart)
        # 차이 막대(3.16.1 조각 3) — 날마다 이번 − 지난(칩이 그린 값의 차이) · 앞서면 초록 위로, 뒤지면 빨강 아래로
        self.elo_diff_chart = charts.SignedBarChart()
        self.elo_diff_chart.setMinimumHeight(config.ELO_DIFF_MIN_H)
        self.elo_diff_chart.setVisible(False)
        ev.addWidget(self.elo_diff_chart)
        self.tbl_elo_reach = self._make_table(ELO_REACH_COLUMNS)   # [점수별 도달] — 그래프 자리에
        self.tbl_elo_reach.setVisible(False)
        ev.addWidget(self.tbl_elo_reach)
        self.elo_milestones_shown = None   # 테스트가 읽는다
        self.lb_elo_band = self._note_label()
        self.lb_elo_band.setText(BAND_NOTE)
        ev.addWidget(self.lb_elo_band)
        self.zoom_elo = ZoomBar()   # 55 G1
        self.zoom_elo.range_changed.connect(lambda _a, _b: self._draw_elo_chart())
        ev.addWidget(self.zoom_elo)
        # 견주기 모드 구간 고르기 — 이름이 "N일" 이라 날짜 막대와 따로 둔다(한 막대를 번갈아 쓰면 바꿀 때마다 고른 구간이 풀린다)
        self.zoom_elo_cmp = ZoomBar()
        self.zoom_elo_cmp.range_changed.connect(lambda _a, _b: self._draw_elo_chart())
        self.zoom_elo_cmp.setVisible(False)
        ev.addWidget(self.zoom_elo_cmp)
        # 빠른 구간(3.16.1 조각 3) — 누르면 구간 막대 양끝을 옮긴다(고른 상태를 쥐지 않아 막대를 끌어도 어긋나지 않는다)
        self.elo_quick_row = QWidget()
        qrow = QHBoxLayout(self.elo_quick_row)
        qrow.setContentsMargins(0, 0, 0, 0)
        self.elo_quick_buttons = {}
        for kind, text in (("overlap", "겹친 날"), ("recent", f"최근 {config.ELO_QUICK_DAYS}일"), ("all", "전체")):
            b = QPushButton(text)
            b.setStyleSheet(T.OUTLINE_BUTTON_QSS)
            b.clicked.connect(lambda _c=False, k=kind: self._on_elo_quick(k))
            qrow.addWidget(b)
            self.elo_quick_buttons[kind] = b
        qrow.addStretch(1)
        self.elo_quick_row.setVisible(False)
        ev.addWidget(self.elo_quick_row)
        self._elo_cmp_days: list = []   # 견주기 구간 막대의 날 [CmpDay] — 빠른 구간이 읽는다
        # 55 점수 리포트(R1~R3) — 하루 점이 R_MIN_POINTS 미만이면 숨김
        self.lb_elo_report = QLabel("")
        self.lb_elo_report.setWordWrap(True)
        self.lb_elo_report.setStyleSheet(f"color: {T.TEXT};")
        ev.addWidget(self.lb_elo_report)
        # 시즌 말 순위 예측(1.3.1) — 숫자를 못 내면 원인 문구. 계산은 PredictWorker(작업 스레드)
        self.lb_elo_predict = QLabel("")
        self.lb_elo_predict.setWordWrap(True)
        self.lb_elo_predict.setStyleSheet(f"color: {T.TEXT};")
        ev.addWidget(self.lb_elo_predict)
        v.addWidget(self.gb_elo)
        # 122 ③ 같은 OVR 대비 — 글 줄 + 칸별 표. 자료가 없으면(토글을 켠 적 없음·지움) 묶음째 숨긴다
        self.gb_squad_cmp = QGroupBox("같은 OVR 대비")
        sv = QVBoxLayout(self.gb_squad_cmp)
        self.lb_squad_cmp = QLabel("")
        self.lb_squad_cmp.setWordWrap(True)
        self.lb_squad_cmp.setTextFormat(Qt.TextFormat.RichText)
        self.lb_squad_cmp.setStyleSheet(f"color: {T.TEXT};")
        self.lb_squad_cmp.setToolTip(glossary.tip("squad_cmp"))
        sv.addWidget(self.lb_squad_cmp)
        self.lb_squad_cells = self._title_label()
        sv.addWidget(self.lb_squad_cells)
        self.tbl_squad_cells = self._make_table(["스쿼드 OVR", "사람 수", "평균 점수"])
        sv.addWidget(self.tbl_squad_cells)
        self.gb_squad_cmp.setVisible(False)
        self.squad_cmp_shown: list[str] = []   # 테스트가 읽는다
        v.addWidget(self.gb_squad_cmp)
        # 55 V1 — 구단가치 일별(검색·따라가기 때 점수와 같이 적은 값 · elo_history.team_value)
        self.gb_team_value = QGroupBox("구단가치(지금 시즌)")
        tv = QVBoxLayout(self.gb_team_value)
        self.lb_team_value_note = self._note_label()
        self.seg_team_value = self._day_hour_switch()
        row = QHBoxLayout()
        row.addWidget(self.lb_team_value_note, 1)
        row.addWidget(self.seg_team_value, 0, Qt.AlignmentFlag.AlignTop)
        tv.addLayout(row)
        self.team_value_chart = charts.AreaTrendChart()
        self.team_value_chart.setMinimumHeight(config.TEAM_VALUE_CHART_MIN_H)
        tv.addWidget(self.team_value_chart)
        self.lb_team_value_band = self._note_label()
        self.lb_team_value_band.setText(BAND_NOTE)
        tv.addWidget(self.lb_team_value_band)
        self.zoom_team_value = ZoomBar()
        self.zoom_team_value.range_changed.connect(lambda _a, _b: self._draw_team_value_chart())
        tv.addWidget(self.zoom_team_value)
        v.addWidget(self.gb_team_value)
        v.addStretch(1)
        return w

    @staticmethod
    def _day_hour_switch() -> Segmented:
        """[일별 | 시간별] — 시간별은 자리만(66 E6 · 10-25 사용자 "추천대로"): 하루 몇 점뿐이라 시간별이라 부르면 거짓."""
        seg = Segmented(["일별", "시간별"])
        seg.set_option_enabled(1, False, "시간별 기록은 아직 모으지 않습니다")
        return seg

    def _build_calendar_tab(self) -> QWidget:
        """승률 그래프 [일별 기록] 탭(55 D1) — 한 달 달력. 저장된 전체(시즌 필터 무시) · 그리기는 _render_calendar."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.cal_fc_cards = self._make_fc_reward_cards(v)   # 66 G5 — FC 보상량 + 카드 셋(늘 이번 시즌)
        bar = QHBoxLayout()
        self.btn_cal_prev = QPushButton("◀")
        self.btn_cal_next = QPushButton("▶")
        self.btn_cal_now = QPushButton("최근 달")
        for b, step in ((self.btn_cal_prev, -1), (self.btn_cal_next, 1), (self.btn_cal_now, 0)):
            b.setStyleSheet(T.OUTLINE_BUTTON_QSS)
            b.clicked.connect(lambda _=False, s=step: self._on_cal_step(s))
        self.lb_cal_month = self._title_label("")
        bar.addWidget(self.btn_cal_prev)
        bar.addWidget(self.lb_cal_month)
        bar.addWidget(self.btn_cal_next)
        bar.addWidget(self.btn_cal_now)
        self.lb_cal_month_sum = QLabel("")
        bar.addWidget(self.lb_cal_month_sum)
        bar.addStretch(1)
        v.addLayout(bar)
        body = QHBoxLayout()
        self.cal_grid = CalendarGrid()
        body.addWidget(self.cal_grid, 1)
        side = QVBoxLayout()
        # 오른쪽 작은 표(66 G5) — 줄 = 하루 판수·승률·하루 FC·날 수 · 열 = 이 달·시즌
        self.tbl_cal_summary = self._make_table(["", "이 달", "시즌"])
        side.addWidget(self.tbl_cal_summary)
        side.addStretch(1)
        body.addLayout(side)
        v.addLayout(body, 1)
        self.lb_cal_note = self._note_label()
        v.addWidget(self.lb_cal_note)
        self._cal_month: tuple[int, int] | None = None   # None = 마지막 경기가 있는 달
        self._cal_ouid = ""
        return w

    def _on_cal_step(self, step: int) -> None:
        y, m = self._cal_month or self._cal_default_month()
        if step == 0:
            self._cal_month = None
        else:
            m += step
            y, m = (y - 1, 12) if m < 1 else ((y + 1, 1) if m > 12 else (y, m))
            self._cal_month = (y, m)
        self._render_calendar()

    def _cal_default_month(self) -> tuple[int, int]:
        wins = self._season_wins()
        d = max(w_.when for w_ in wins).date() if wins else date.today()
        return d.year, d.month

    def _cal_season_key(self, d):
        """날짜·시각 → 시즌 — 경기마다 시즌표를 훑으면 1만 경기 167ms(실측)라 날짜마다 한 번만. 시각이면 경계 시각(8시) 앞뒤 둘로
        나눠 잰다(시즌은 그 시각에 바뀐다 · 76). 시즌 맵(시즌표 · 저장 경기)이 바뀌면 비운다.
        시즌표가 모르는 시즌(108 B DataSeason)의 경계는 첫 경기 시각이라 그날만은 캐시하지 않는다.
        돌려주는 값: Season · DataSeason · None(진행 중) · sn.OUTSIDE(저장 범위 밖 — "이번 시즌" 이 아니다)."""
        smap = self._season_map()
        cache = self.__dict__.setdefault("_cal_key_cache", {})
        if cache.get("_map") is not smap:
            cache.clear()
            cache["_map"] = smap
            cache["_odd"] = smap.odd_boundary_days
        if isinstance(d, datetime):
            if d.date() in cache["_odd"]:
                return smap.at(d)
            k = (d.date(), d.hour < config.SEASON_CUTOFF_H)
        else:
            k = d
        if k not in cache:
            cache[k] = smap.at(d)
        return cache[k]

    def _render_calendar(self) -> None:
        if self._cal_ouid != self._ouid:   # 계정이 바뀌면 마지막 경기 달로
            self._cal_ouid, self._cal_month = self._ouid, None
        y, m = self._cal_month or self._cal_default_month()
        wins = self._season_wins()
        first = date(y, m, 1)
        last = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
        mixed = core.mixed_of_matches(self._matches_all)
        days = core.calendar_days(wins, first, last, self._cal_season_key, mixed, exact_key=self._cal_season_key)
        # 시즌표가 없으면(홈페이지 데이터 꺼짐 · 받은 적 없음) 모든 날이 한 묶음 — 기준선은 시즌이 아니라 저장된 전체다
        no_table = not self._season_map().known   # 시즌표도 경기 시즌 번호도 없으면 저장된 전체 한 묶음(108 B)
        base_name = "저장된 전체" if no_table else "시즌"
        cells = {}
        for d in days:
            if d.judged:
                judge = (f"{base_name} 승률 {d.base:.1f}% · {d.n}판이면 우연 범위 {d.lo:.0f}~{d.hi:.0f}%"
                         + (" · 범위 위" if d.arrow > 0 else (" · 범위 아래" if d.arrow < 0 else " · 범위 안")))
            else:
                judge = f"{config.D1_MIN_GAMES}판 미만이라 좋고 나쁨을 안 잽니다"
            cells[d.day.day] = CalCell(
                f"{d.rate:.0f}%", f"{d.games}판 · {d.fc:,} FC" if d.fc else f"{d.games}판", d.arrow,
                f"{d.day:%Y-%m-%d} · {d.win}승 {d.draw}무 {d.lose}패 · 승률 {d.rate:.1f}% · {d.fc:,} FC\n{judge}",
                weak=not d.judged, fc=d.fc)
        self.lb_cal_month.setText(f"{y}년 {m}월")
        # 진하기는 이 달 최대 FC 대비 — 미달 날은 진하기 0 이라 최대에서도 뺀다(M11)
        self.cal_grid.set_data(y, m, cells, date.today(), fc_max=max((d.fc for d in days if d.judged), default=0))
        self._fill_fc_reward_cards(self.cal_fc_cards)
        self.btn_cal_next.setEnabled((y, m) < (date.today().year, date.today().month))
        oldest = min(w_.when for w_ in wins).date() if wins else None
        self.btn_cal_prev.setEnabled(oldest is not None and (y, m) > (oldest.year, oldest.month))

        month_rows = [w_ for w_ in wins if first <= w_.when.date() <= last]
        anchor = min(last, date.today())
        season = self._cal_season_key(anchor)
        in_season = [w_ for w_ in wins if self._cal_season_key(w_.when) == season]
        season_name = "저장된 전체" if no_table else (season.label if season else "이번 시즌")
        ms, ss = core.cal_summary(month_rows), core.cal_summary(in_season)
        self.lb_cal_month_sum.setText(f"  {ms.days}일 · {ms.fc:,} FC" if ms.days else "  경기 없음")
        self.tbl_cal_summary.setHorizontalHeaderLabels(["", "이 달", season_name])
        cell = lambda s, text: text if s.days else "—"   # noqa: E731
        self._fill(self.tbl_cal_summary, [
            ["하루 판수", cell(ms, f"{ms.per_day:.1f}판"), cell(ss, f"{ss.per_day:.1f}판")],
            ["승률", cell(ms, f"{ms.rate(mixed):.1f}%"), cell(ss, f"{ss.rate(mixed):.1f}%")],
            ["하루 FC", cell(ms, f"{ms.fc_per_day:,.0f}"), cell(ss, f"{ss.fc_per_day:,.0f}")],
            ["날 수", cell(ms, f"{ms.days}일"), cell(ss, f"{ss.days}일")]], enable_sort=False)
        self._set_status(self.lb_cal_note,
                         "시즌표가 없어(홈페이지 데이터 꺼짐) 시즌을 나누지 못했습니다" if no_table else "")

    # 77 A — 칩 순서 = 막혔을 때 내려가는 순서(왼쪽으로). 일·주·월은 시즌 범위 · 시즌은 늘 누적 전체(시즌끼리 견주려면)
    PERIOD_UNITS = ["일", "주", "월", "시즌"]
    PERIOD_DAYS = {"일": 1, "주": 7, "월": 30}
    PERIOD_SCOPE_TEXT = {"일": "하루 단위", "주": "주 단위", "월": "달 단위", "시즌": "시즌 단위"}
    PERIOD_COLUMNS = ["기간", "경기", "승", "무", "패", "승률", "평균 대비",
                      "평균득점", "평균실점"]
    PERIOD_HEAT_FULL_PP = 15.0  # 평균 대비 이만큼(%p) 벌어지면 가장 진한 색

    def _build_period_tab(self) -> QWidget:
        """[기간별 성적](77 A) — 위 칩(일·주·월·시즌) · 카드(최고·평균·최저·경기수) · 그래프 · 표.
        옛 [기간별 추이]·[시즌별 성적]·승률 그래프의 "최근 N일 승률" 을 합쳤다. 칩은 기억하지 않는다(켤 때 일)."""
        w = QWidget()
        v = QVBoxLayout(w)
        ctrl = QHBoxLayout()
        self.seg_period = Segmented(self.PERIOD_UNITS, 0)
        self.seg_period.changed.connect(self._on_period_unit)
        ctrl.addWidget(self.seg_period)
        ctrl.addSpacing(12)
        self.lb_streaks = QLabel("")
        self.lb_streaks.setStyleSheet(f"color: {T.TEXT_DIM};")
        ctrl.addWidget(self.lb_streaks)
        ctrl.addStretch(1)
        v.addLayout(ctrl)

        trow = QHBoxLayout()
        self.card_period_max = StatCard("최고 승률", T.GOOD)
        self.card_period_avg = StatCard("평균 승률")
        self.card_period_min = StatCard("최저 승률", T.BAD)
        self.card_period_games = StatCard("경기수")
        for c in (self.card_period_max, self.card_period_avg, self.card_period_min, self.card_period_games):
            trow.addWidget(c)
        v.addLayout(trow)

        self.lb_season_note = QLabel("")   # 시즌 단위에서만 보인다
        self.lb_season_note.setWordWrap(True)
        self.lb_season_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(self.lb_season_note)
        # 표와 같은 묶음 단위의 승률 그래프(오래된 것부터) · 50% 기준선 · 일 단위만 7일 이동평균(달력 7일, 표본 미달이면 끊김)
        self.period_chart = charts.AreaTrendChart()
        v.addWidget(self.period_chart, 1)
        self.tbl_period = self._make_table(self.PERIOD_COLUMNS)
        v.addWidget(self.tbl_period, 1)
        self.tbl_seasons = self._make_table(self.SEASON_COLUMNS, icons={self.SEASON_COLUMNS.index("등급"): "division"})
        v.addWidget(self.tbl_seasons, 1)
        self._period_unit = "일"
        return w

    def _period_series(self, unit: str) -> list[PeriodStat]:
        """단위 하나의 묶음 — 최신부터. [기간별 성적]과 대시보드 승률 흐름이 이 하나를 같이 쓴다(U16 — 카드와 페이지가 같은 점).
        일·주·월 = 시즌 범위(self._matches) · 시즌 = 누적 전체(_matches_all — 시즌 콤보 무시). 승률 식은 묶음 전체로 한 번."""
        if unit == "시즌":
            mixed = core.mixed_of_matches(self._matches_all)
            out = []
            for season, group in self._season_groups():
                s = summarize(group, mixed)
                out.append(PeriodStat(label="진행 중" if season is None else season.label,
                                      win=s.win, draw=s.draw, lose=s.lose, mixed=mixed,
                                      start=season.start if season is not None else None))
            return out
        dated = [m for m in self._matches if m.match_date is not None]
        return period_stats(dated, days=self.PERIOD_DAYS[unit], mixed=core.mixed_of_matches(dated))

    def _period_unit_now(self) -> tuple[str, dict, dict]:
        """고른 단위가 점이 모자라면(config.PERIOD_MIN_POINTS 미만) 왼쪽으로 내린다 — 일은 막지 않는다.
        돌려주는 것: (쓸 단위, 단위 → 점 수, 단위 → 고를 수 있나). 페이지 칩과 대시보드가 이 판정 하나를 쓴다."""
        counts = {u: len(self._period_series(u)) for u in self.PERIOD_UNITS}
        usable = {u: k == 0 or counts[u] >= config.PERIOD_MIN_POINTS for k, u in enumerate(self.PERIOD_UNITS)}
        i = self.PERIOD_UNITS.index(self._period_unit)
        while not usable[self.PERIOD_UNITS[i]]:
            i -= 1
        return self.PERIOD_UNITS[i], counts, usable

    @staticmethod
    def _period_points(unit: str, old: list[PeriodStat]) -> list[tuple[str, float, int]]:
        """그래프 점(오래된 것부터) — 페이지와 대시보드가 같은 것(U16). 일은 축 글자가 길어 월/일만(표는 연도까지)."""
        return [(f"{p.start:%m/%d}" if unit == "일" else p.label, p.win_rate, p.games) for p in old]

    def _on_period_unit(self, i: int) -> None:
        self._period_unit = self.PERIOD_UNITS[i]
        self._render_period_page()
        self._invalidate("dashboard")   # 대시보드 승률 흐름이 같은 단위(U16)

    def _render_period_page(self) -> None:
        unit, counts, usable = self._period_unit_now()
        self._period_unit = unit
        for k, u in enumerate(self.PERIOD_UNITS):
            ok = usable[u]
            self.seg_period.set_option_enabled(k, ok, "" if ok else f"점이 {counts[u]}개뿐입니다. {config.PERIOD_MIN_POINTS}개부터 고를 수 있습니다.")
        self.seg_period.set_current(self.PERIOD_UNITS.index(unit))
        periods = self._period_series(unit)
        mixed = periods[0].mixed if periods else False
        old = list(reversed(periods))
        ma = None
        if unit == "일":   # 창 앞 6일도 시즌 범위 안에서만
            ma = core.moving_win_rate(self._matches, [p.start for p in old], min_n=core.MIN_COND, mixed=mixed)
        self.period_chart.set_data(self._period_points(unit, old), counts=True, baseline=50, ma=ma,
                                   axis=charts.Axis.fit_pct([p.win_rate for p in old if p.rated] + (ma or [])),
                                   avg_weights=[p.rated for p in old], weak=[p.rated == 0 for p in old])
        self.period_chart.setToolTip(win_rate_note(mixed))
        self._show_period_cards(periods, mixed)
        season = unit == "시즌"
        self.tbl_period.setVisible(not season)
        self.tbl_seasons.setVisible(season)
        if not season:
            self.lb_season_note.hide()   # 시즌 단위에서는 _render_seasons 가 상태 글일 때만 띄운다
        if season:
            self._render_seasons()
            scope_matches = self._matches_all
        else:
            self._fill_period_table(periods, mixed)
            scope_matches = self._matches
        best_win, best_lose = longest_streaks(scope_matches)
        kind, n = current_streak(scope_matches)
        now_text = f"현재 {n}{kind}" if kind else "현재 -"
        self.lb_streaks.setText(f"{now_text} · 최장 연승 {best_win} · 최장 연패 {best_lose}"
                                f" ({'누적 전체' if season else self._scope_text()} 기준)")

    def _show_period_cards(self, periods: list[PeriodStat], mixed: bool) -> None:
        """최고·평균·최저·경기수 — 최고·최저는 표 굵게와 같은 기준(rated ≥ core.MIN_COND 인 기간만 · 4판짜리 주가 최고가 되지 않게)."""
        rates = [p.win_rate for p in periods if not core.is_weak(p.rated, core.MIN_COND)]
        wdl = [sum(p.win for p in periods), sum(p.draw for p in periods), sum(p.lose for p in periods)]
        total_games = sum(wdl)
        star = "*" if mixed else ""
        self.card_period_max.set(f"{max(rates):.1f}%{star}" if rates else NA)
        self.card_period_avg.set(win_rate_text(*wdl, mixed, short=True) if total_games else NA)
        self.card_period_min.set(f"{min(rates):.1f}%{star}" if rates else NA)
        for card in (self.card_period_max, self.card_period_avg, self.card_period_min):
            card.setToolTip(win_rate_note(mixed))
        avg = core.win_pct(*wdl, mixed) if core.rated(*wdl, mixed) else None   # 평균 카드와 같은 값
        self.card_period_max.set_delta(max(rates) if rates else None, avg, label="평균 대비")
        self.card_period_min.set_delta(min(rates) if rates else None, avg, label="평균 대비")
        self.card_period_games.set(f"{total_games:,}경기")
        self.card_period_games.set_sub(wdl_text(*wdl) if total_games else "")

    def _fill_period_table(self, periods: list[PeriodStat], mixed: bool) -> None:
        overall = core.win_pct(sum(p.win for p in periods), sum(p.draw for p in periods),
                               sum(p.lose for p in periods), mixed)
        rows = [[p.label, (str(p.games), p.games), (str(p.win), p.win),
                (str(p.draw), p.draw), (str(p.lose), p.lose),
                (win_rate_text(p.win, p.draw, p.lose, mixed, short=True), p.win_rate),
                (f"{p.win_rate - overall:+.1f}%p", p.win_rate - overall),
                (f"{p.avg_gf:.2f}", p.avg_gf), (f"{p.avg_ga:.2f}", p.avg_ga)]
               for p in periods]
        # 색·굵게를 채운 순서대로 붙인 뒤에 정렬을 켠다(표 함정 1번 — 다시 그릴 때 헤더 정렬이 남아 있다)
        self._fill(self.tbl_period, rows, enable_sort=False)
        self._tint_period_rows(periods, overall)
        self.tbl_period.setSortingEnabled(True)

    def _tint_period_rows(self, periods: list, overall: float) -> None:
        """승률·평균 대비 칸 — 평균보다 높으면 HEAT_GOOD(초록), 낮으면 HEAT_BAD(빨강) 쪽으로(79)(불투명, 표 함정 2번).
        최고·최저 기간은 굵게 — 후보는 경기 ≥ MIN_COND 인 기간만(4판짜리 주가 최고가 되지 않게).
        미달 기간은 칠하지 않고 흐리게 + 툴팁. 행 r = periods[r] 이어야 한다(정렬은 이 뒤에 켠다)."""
        t = self.tbl_period
        rate_col = self.PERIOD_COLUMNS.index("승률")
        vs_col = self.PERIOD_COLUMNS.index("평균 대비")
        few = core.MIN_COND
        enough = [i for i, p in enumerate(periods) if not core.is_weak(p.rated, few)]
        best = max(enough, key=lambda i: periods[i].win_rate, default=None)
        worst = min(enough, key=lambda i: periods[i].win_rate, default=None)
        if best is not None and worst is not None and periods[best].win_rate == periods[worst].win_rate:
            best = worst = None  # 전부 같은 승률 — 최고·최저가 없다
        self._period_marks = {"best": best, "worst": worst}
        for r, p in enumerate(periods):
            cells = [t.item(r, rate_col), t.item(r, vs_col)]
            if core.is_weak(p.rated, few):
                for it in cells:
                    if it:
                        it.setForeground(QColor(T.TEXT_DIM))
                        it.setToolTip(sample_note(p.rated, few, p.mixed))
                continue
            for it in cells:
                if it:
                    it.setToolTip(win_rate_text(p.win, p.draw, p.lose, p.mixed) + "\n" + win_rate_note(p.mixed))
            diff = p.win_rate - overall
            frac = min(abs(diff) / self.PERIOD_HEAT_FULL_PP, 1.0)
            for it in cells:
                self._heat(it, frac, T.HEAT_GOOD if diff > 0 else T.HEAT_BAD)
            for kind, idx in (("최고", best), ("최저", worst)):
                if r == idx:
                    for it in cells:
                        if it:
                            f = it.font()
                            f.setBold(True)
                            it.setFont(f)
                            it.setToolTip(f"이 범위에서 승률이 가장 {'높은' if kind == '최고' else '낮은'} 기간"
                                          f"(경기 {few}판 이상 중)")

    def _build_analysis_tab(self) -> QWidget:
        """흐름 분석 — 집계를 문장으로. 최근 흐름 / 이기는 · 지는 패턴."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)

        self.box_chips = QHBoxLayout()   # N19 칩 줄 — 같은 경기 상대와 견줘 뚜렷한 강점·약점(그리기: _render_chips)
        self.box_chips.setSpacing(4)
        v.addLayout(self.box_chips)

        gb_dots = QGroupBox(f"최근 {core.WINDOW}경기 결과")
        dl = QVBoxLayout(gb_dots)
        self.analysis_dots = charts.ResultDots()
        dl.addWidget(self.analysis_dots)
        v.addWidget(gb_dots)

        self.box_analysis: dict[str, QVBoxLayout] = {}
        for sec in core.SECTIONS:
            gb = QGroupBox(sec)
            box = QVBoxLayout(gb)
            box.setSpacing(4)
            self.box_analysis[sec] = box
            v.addWidget(gb)

        gb_streak = QGroupBox("연승·연패 직후 승률")
        self.box_streak = QVBoxLayout(gb_streak)
        self.box_streak.setSpacing(4)
        v.addWidget(gb_streak)

        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _analysis_row(self, ins, color: str) -> QWidget:
        row = QWidget()
        col = QVBoxLayout(row)
        col.setContentsMargins(4, 4, 4, 4)
        col.setSpacing(0)
        # 결론 한 줄(P9) — 글은 TEXT, 핵심 숫자만 섹션 색(67 R11 · 줄 전체를 칠하면 숫자가 안 튄다)
        head = QLabel(key_number_html(f"· {ins.headline}", color))
        head.setTextFormat(Qt.TextFormat.RichText)
        head.setWordWrap(True)
        head.setStyleSheet("font-weight: bold;")
        col.addWidget(head)
        if ins.detail:
            sub = QLabel(f"   {ins.detail}")
            sub.setWordWrap(True)
            sub.setStyleSheet(f"color: {T.TEXT_DIM};")
            col.addWidget(sub)
        return row

    def _narrate_scope(self) -> list:
        """시즌 범위의 흐름 분석 — 대시보드 '흐름 분석 3줄'과 흐름 분석 메뉴가 같은 결과를 쓴다.

        둘이 각자 계산하던 게 누적 전체 그리기의 55%였다(2026-10-02 프로파일). 범위가 바뀌면
        (시즌 전환·새 경기·다른 계정) 키가 달라져 다시 계산한다 — 목록을 갈아끼우든(id) 앞에
        이어 붙이든(길이·맨 앞 경기) 잡히게."""
        m, d = self._matches, self._details
        basis = self._dist_basis()
        key = (self._ouid, id(m), len(m), m[0].match_id if m else None, id(d), len(d), self._dist_key if basis else None,
               core.filter_version())      # 109 J6 — 표시한 판을 빼고 센 문장이라 거르기 판본이 바뀌면 다시
        if key != self._narrate_key:
            self._narrate_found = core.narrate(m, d, self._ouid, basis=basis)
            self._narrate_key = key
        return self._narrate_found

    def _dist_basis(self):
        """구단주 분포 판정 재료(49단계 ③b) — 칩(_render_chips)·문장(_narrate_scope)이 같이 쓴다. 허용(동의·웹·수집·토글·키)이
        아니거나 분포·내 감독모드 최신 OWNER_DIST_MATCHES 판이 없으면 None(같은 경기 상대 판정 그대로).

        분포는 매번 fifa.db 에서 읽는다(최신 done 바퀴 한 줄 + 구단주 150줄) — 지우기·새 바퀴·45일 낡음이 다른 신호 없이 잡히게.
        비싼 쪽(내 1000판 side_totals)만 캐시: 키 = 분포 바퀴 · 계정 · _details_all(시즌 범위 무관 — 내 값은 늘 최신 1000판)의
        id·길이·맨 앞 경기. 감독모드 밖 매치 종류면 dist_basis 의 matchType 거르기가 None 을 낸다."""
        if not self._ouid or not config.owner_dist_allowed():
            return None
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                dist = core.load_owner_dist(conn, datetime.now())
            finally:
                conn.close()
        except sqlite3.Error:
            return None   # 잠김 등 — 이번 그리기만 같은 경기 상대 판정
        if dist is None:
            return None
        d = self._details_all
        key = (dist.round_id, dist.ended_at, self._ouid, id(d), len(d), d[0].get("matchId") if d else None)
        if key != self._dist_key:
            self._dist_val = core.dist_basis(dist, d, self._ouid)
            self._dist_key = key
        return self._dist_val

    OWNER_DIST_VIEW_KEYS = ("analysis", "dashboard", "poslevel", "distcmp")   # 구단주 분포가 바뀌는 길이 같이 무효화하는 키

    def refresh_owner_dist_views(self) -> None:
        """분포가 바뀌었다(새 바퀴 · 지움 · 토글 · 전제 꺼짐) — 분포를 쓰는 화면(흐름 분석·대시보드 칩·문장 · 자리별 수준)을 낡음으로."""
        if not self._ouid:
            return
        for key in self.OWNER_DIST_VIEW_KEYS:
            self._invalidate(key)

    def _render_chips(self) -> None:
        """흐름 분석 맨 위 칩 줄(N19) — 시즌 범위, 같은 경기 상대 대비. 칩이 없어도 한 줄은 남겨 이유를 말한다.
        구단주 분포(49단계)를 쓸 수 있으면 결정력·태클은 분포 속 내 위치(내 최근 1000판 — 시즌 범위 무관)로 판정한다."""
        self._clear(self.box_chips)
        totals = core.side_totals(self._details, self._ouid) if self._ouid else None
        basis = self._dist_basis() if totals else None
        chips = core.strength_chips(totals, basis) if totals else []
        top_rank = config.OWNER_DIST_STRATA[-1]
        dist_chips = any(c.basis == "dist" for c in chips)
        head = QLabel(f"1~{top_rank:,}위 구단주 분포 · 같은 경기 상대와 견주면" if dist_chips else "같은 경기 상대와 견주면")
        head.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.box_chips.addWidget(head)
        for c in chips:
            color = T.GOOD if c.strong else T.BAD
            lb = QLabel(("강점 " if c.strong else "약점 ") + c.text)
            chip_qss = (f"color: {color}; font-weight: bold; border: 1px solid {color}; border-radius: %dpx;"
                        f" padding: 2px 12px;")
            lb.setStyleSheet(chip_qss % 9)
            lb.setStyleSheet(chip_qss % pill_radius(lb))   # 알약(86 A2)
            d = c.diff
            if c.basis == "dist":
                dist = basis.dist
                top = 100 - c.pct if c.strong else c.pct
                lb.setToolTip(f"{c.label}: 1~{top_rank:,}위 구단주 {dist.n_owners}명 대비 "
                              f"{'상위' if c.strong else '하위'} {max(1, round(top))}%\n"
                              f"(내 최근 {d.n:,}판 · 나 − 같은 경기 상대 {d.diff:+.1f}%p)\n"
                              f"분포 기준일 {dist.ended_at[:10]} · 경향이며 확정이 아닙니다")
            else:
                lb.setToolTip(f"{c.label}: 나 {d.mine:.1f}% 대 같은 경기 상대 {d.opp:.1f}% (경기 {d.n:,}판)\n"
                              f"차이 {d.diff:+.1f}%p · 95% 구간 {d.lo:+.1f} ~ {d.hi:+.1f}%p")
            lb.setProperty("chip", c.diff.metric.key)
            self.box_chips.addWidget(lb)
        if not chips:
            gap = f"차이 {config.N19_MIN_GAP:g}%p 이상, 95% 구간이 0 을 안 품을 때만 띄웁니다"
            # 층 표본이 모자라 분포에서 빠진 지표는 같은 경기 상대로 판정된다 — 문구도 판정과 같은 조건(dist_judged)으로
            by_dist = core.dist_judged(basis)
            if by_dist:
                label = {k: core.HABIT_METRICS[k].label for k, _ in core.N19_CHIP_KEYS}
                rest = [label[k] for k in label if k not in by_dist]
                gap = (f"{'·'.join(label[k] for k in by_dist)}은 1~{top_rank:,}위 구단주 분포의 양 끝 "
                       f"{config.OWNER_DIST_CHIP_P}%일 때만" + (f", {'·'.join(rest)}은 {gap}" if rest else ""))
            none = QLabel(f"뚜렷한 강점·약점 없음 ({gap})" if totals and totals.games else "경기가 없습니다")
            none.setStyleSheet(f"color: {T.TEXT_DIM};")
            none.setProperty("chip", "none")
            self.box_chips.addWidget(none)
        self.box_chips.addStretch(1)

    def _render_analysis(self) -> None:
        self._render_chips()
        found = self._narrate_scope()
        recent = core.recent_games(self._matches, core.WINDOW)   # F — 표시한 판을 뺀 뒤 최근 WINDOW 판(오래된 것부터)
        self.analysis_dots.set_data([(m.result, f"{m.date_text} · {m.opponent} · {m.score} {m.result}")
                                     for m in recent])
        colors = {core.SEC_FLOW: T.ACCENT,   # 결론 줄의 숫자 색(글은 TEXT — _analysis_row)
                  core.SEC_WIN: T.GOOD,
                  core.SEC_LOSE: T.BAD}
        for sec, box in self.box_analysis.items():
            self._clear(box)
            rows = [i for i in found if i.section == sec]
            if not rows:
                box.addWidget(EmptyState("표본이 모자라 아직 말할 수 있는 게 없습니다."))
                continue
            for ins in rows:
                box.addWidget(self._analysis_row(ins, colors[sec]))
            bars = self._basis_bars(rows)
            if bars is not None:
                box.addWidget(bars)
        self._render_streak_after(self._matches)

    @staticmethod
    def _same_width(labels: list) -> int:
        """줄 이름 칸 폭 — 목록 안 가장 긴 이름(글자 폭 + 여백). 고정 px 은 글씨가 커지면 이름을 잘랐다(79 실화면)."""
        return max((lb.fontMetrics().horizontalAdvance(lb.text()) for lb in labels), default=0) + 8

    @staticmethod
    def _basis_bars(rows: list) -> QWidget | None:
        """섹션 문장 중 조건부 승률(basis)이 있는 것만 줄로 — 승·무·패 세 칸 막대(색마다 %) + 기준 대비 %p(79 U2).

        한 색 막대(옛 charts.HBarList)는 승률 하나만 보여 줬다. 흐림은 basis.min_n(문장을 낸 표본 기준과 같은 값 —
        wdl_rate_bar 가 rated(wdl)로 다시 재는데 Basis.n 이 그 값이다 · test_analysis 가 짝을 지킨다).
        테스트는 돌려준 위젯의 basis_rows[(이름, 줄 위젯, 툴팁)]를 읽는다."""
        items = [ins.basis for ins in rows if ins.basis is not None and ins.basis.wdl is not None]
        if not items:
            return None
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(4)
        box.basis_rows = []
        names = [QLabel(b.label) for b in items]
        same_w = MainWindow._same_width(names)
        for b, name in zip(items, names):
            gap = b.rate - b.base_rate
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(4, 4, 4, 4)
            name.setStyleSheet(f"color: {T.TEXT_DIM};")
            name.setFixedWidth(same_w)
            h.addWidget(name)
            star = "*" if b.mixed else ""
            bar = wdl_rate_bar(*b.wdl, f"{b.base_label} {b.base_rate:.1f}%{star} 대비 {gap:+.1f}%p", b.min_n, b.mixed)
            tip = (f"{b.label}: 승률 {b.rate:.1f}%\n"
                   f"{b.base_label} {b.base_rate:.1f}% 대비 {gap:+.1f}%p\n{win_rate_note(b.mixed)}")
            line.setToolTip(tip)
            h.addWidget(bar, 1)
            v.addWidget(line)
            box.basis_rows.append((b.label, bar, tip))
        return box

    def _render_streak_after(self, matches: list) -> None:
        """연승·연패 1·2·3+ 직후 다음 경기 승률 — 막대 + 전체 승률 대비 ±%p.

        흐림 기준은 흐름 분석 문장과 같다(streak_min_n) — 막대는 굵은데 문장은 침묵하는 엇갈림을 없앤다."""
        box = self.box_streak
        self._clear(box)
        s = summarize(matches)
        if not s.total:
            box.addWidget(EmptyState("경기가 없습니다."))
            return
        need = core.streak_min_n(s.rated)
        base = s.win_rate
        # 묶음 = 시즌 범위 한 번 — 줄마다 "기준 대비 ±%p" 가 같은 식끼리 되게
        for r in core.after_streak_rates(matches, core.STREAK_MAX, mixed=s.mixed):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            plus = "+" if r.length == core.STREAK_MAX else ""
            a = QLabel(f"{r.length}{plus}연{r.kind} 뒤")
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            a.setFixedWidth(90)
            h.addWidget(a)
            if r.games:
                gap = r.win_rate - base
                h.addWidget(wdl_rate_bar(r.win, r.draw, r.lose, f"기준 대비 {gap:+.1f}%p", need, r.mixed), 1)
            else:
                none = QLabel("경기 없음")
                none.setStyleSheet(f"color: {T.TEXT_DIM};")
                h.addWidget(none, 1)
            box.addWidget(row)

    def _build_clutch_tab(self) -> QWidget:
        """승부처 분석 — 선제골 승률·역전, 시간 구간별 득실, 시각대별 승률."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)

        gb_first = QGroupBox("선제골 승률")
        self.box_clutch_first = QVBoxLayout(gb_first)
        self.box_clutch_first.setSpacing(4)
        v.addWidget(gb_first)

        gb_min = QGroupBox("시간 구간별 득실 (정규시간 15분 단위)")
        self.box_clutch_minute = QVBoxLayout(gb_min)
        self.box_clutch_minute.setSpacing(4)
        v.addWidget(gb_min)

        gb_tod = QGroupBox("시각대별 승률 (경기 시작 시각 기준)")
        self.box_clutch_tod = QVBoxLayout(gb_tod)
        self.box_clutch_tod.setSpacing(4)
        v.addWidget(gb_tod)

        gb_heat = QGroupBox("시간대 × 요일 승률")
        hl = QVBoxLayout(gb_heat)
        self.clutch_heat = charts.HeatmapChart()
        hl.addWidget(self.clutch_heat)
        v.addWidget(gb_heat)

        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _build_goal_flow_tab(self) -> QWidget:
        """승부처 분석 [리드·골 흐름](N17) — 최대 리드별 결과 · 내 골의 성격 · 지고 있을 때 다음 골 · 골 사이 시간."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.box_goalflow = {}
        for key, title in (("lead", "최대 리드별 결과 (한 번이라도 이만큼 앞섰던 경기)"),
                           ("kind", "내 골의 성격 (넣기 직전 점수 차)"),
                           ("next", "지고 있을 때 · 앞서 있을 때 다음 골"),
                           ("gap", "골 사이 시간 (정규시간, 양쪽 골 합쳐서)")):
            gb = QGroupBox(title)
            box = QVBoxLayout(gb)
            box.setSpacing(4)
            self.box_goalflow[key] = box
            v.addWidget(gb)
        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    @staticmethod
    def _goal_flow_lead_rows(box: QVBoxLayout, gf) -> None:
        """최대 리드별 결과 줄들 — [리드·골 흐름]과 구단주 비교(D1)가 같이 쓴다."""
        dim = f"color: {T.TEXT_DIM};"
        names = [QLabel(f"{f'{r.lead}골 이상 리드' if r.lead >= core.MAX_LEAD else f'최대 {r.lead}골 리드'} ({r.games:,})")
                 for r in gf.leads]
        same_w = MainWindow._same_width(names)
        for r, a in zip(gf.leads, names):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            a.setStyleSheet(dim)
            a.setFixedWidth(same_w)
            h.addWidget(a)
            if r.games:
                h.addWidget(wdl_rate_bar(r.win, r.draw, r.lose, "", core.MIN_COND, gf.mixed), 1)
            else:
                none = QLabel("경기 없음")
                none.setStyleSheet(dim)
                h.addWidget(none, 1)
            box.addWidget(row)

    @staticmethod
    def _goal_flow_kind_bars(box: QVBoxLayout, gf) -> None:
        """내 골의 성격 막대 — 위와 같은 이유로 한 곳."""
        total = sum(gf.kinds.values())
        bars = charts.HBarList()
        bars.set_data([(k, core.pct(n, total), f"{n:,}골 · {n / total:.0%}" if total else "0골",
                        f"{k}: {core.GOAL_KIND_NOTE[k]}") for k, n in gf.kinds.items()])
        box.addWidget(bars)

    def _render_goal_flow(self, details: list[dict]) -> None:
        gf = core.goal_flow(details, self._ouid) if self._ouid else core.GoalFlow()
        dim = f"color: {T.TEXT_DIM};"

        def line(box, text: str, tip: str = "") -> QLabel:
            lb = QLabel(text)
            lb.setWordWrap(True)
            lb.setStyleSheet(dim)
            if tip:
                lb.setToolTip(tip)
            box.addWidget(lb)
            return lb

        for box in self.box_goalflow.values():
            self._clear(box)
        self.next_goal_bars = {}
        if not gf.replayed:
            line(self.box_goalflow["lead"], "골 순서를 되짚을 수 있는 경기가 없습니다.")
            return

        box = self.box_goalflow["lead"]
        self._goal_flow_lead_rows(box, gf)
        line(box, f"한 번도 앞서지 못한 경기 {gf.never_led:,}판은 위에 없습니다.")

        self._goal_flow_kind_bars(self.box_goalflow["kind"], gf)

        box = self.box_goalflow["next"]
        # 79 — 글 두 줄 대신 나/상대 두 색 막대(색마다 %) · 막대는 테스트가 next_goal_bars 로 읽는다
        for key, total, mine, label, tip in (
                ("trail", gf.trail_goals, gf.trail_mine, "지고 있을 때 나온 골", "뒤진 채로는 다음 골을 누가 넣는가"),
                ("lead", gf.lead_goals, gf.lead_goals - gf.lead_theirs, "앞서 있을 때 나온 골",
                 "지고 있는 쪽(상대)이 다음 골을 넣는 비율")):
            if not total:
                continue
            bar = VersusBar(f"{label} {total:,}개 · 나 vs 상대", T.OPP_FILL)
            bar.set_values(mine, total - mine, "{:,.0f}", "골", shares=True)
            bar.setToolTip(tip)
            box.addWidget(bar)
            self.next_goal_bars[key] = bar
        if not (gf.trail_goals or gf.lead_goals):
            line(box, "점수 차가 난 상태에서 나온 골이 없습니다.")

        box = self.box_goalflow["gap"]
        edges = config.N17_GAP_EDGES
        names = [f"{edges[0]}분 안"] + [f"{lo}~{hi}분" for lo, hi in zip(edges, edges[1:])] + [f"{edges[-1]}분 넘게"]
        gaps_total = sum(gf.gap_bins)
        if gaps_total:
            bars = charts.HBarList()
            bars.set_data([(nm, core.pct(n, gaps_total), f"{n:,}번 · {n / gaps_total:.0%}", f"앞 골과 {nm} 간격으로 나온 골")
                           for nm, n in zip(names, gf.gap_bins)])
            box.addWidget(bars)
            line(box, f"골과 골 사이 중앙값 {gf.gap_median:.1f}분 · 연장 골은 뺍니다.")
        else:
            line(box, "한 경기에 두 골 이상 나온 경기가 없습니다.")

    def _render_clutch(self, details: list[dict],
                       matches: list[MatchSummary]) -> None:
        cs = core.clutch_summary(details, self._ouid)
        self._clear(self.box_clutch_first)
        for label, wdl, color in (
                ("내가 선제골", cs.first_scored, T.GOOD),
                ("선제 실점", cs.first_conceded, T.BAD)):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            a = QLabel(label)
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            n = core.rated(*wdl, cs.mixed)
            weak = core.is_weak(n, core.MIN_COND)
            b = WdlBar(*wdl, weak=weak)  # 표본 흐림 규칙 — 글자만 있는 칸도 색 + "표본 N"
            text = win_rate_text(*wdl, cs.mixed)
            c = QLabel(f"({text} · {sample_text(n, cs.mixed)})" if weak else f"({text})")
            c.setStyleSheet(f"color: {T.TEXT_DIM if weak else color}; font-weight: bold;")
            c.setProperty("weak", weak)
            c.setProperty("games", n)
            c.setToolTip(sample_note(n, core.MIN_COND, cs.mixed) + "\n" + win_rate_note(cs.mixed)
                         if weak else win_rate_note(cs.mixed))
            h.addWidget(a)
            h.addStretch(1)
            h.addWidget(b)
            h.addWidget(c)
            self.box_clutch_first.addWidget(row)
        skipped = f"무득점·동시각 {cs.goalless}경기"
        if cs.unreplayable:
            skipped += f" · 자책골 등으로 골 순서를 모르는 {cs.unreplayable}경기"
        cb = QLabel(f"역전승 {cs.comeback_win}회 · 역전패 {cs.comeback_lose}회    ({skipped} 제외)")
        cb.setStyleSheet(f"color: {T.TEXT_DIM}; padding-top: 3px;")
        self.box_clutch_first.addWidget(cb)

        buckets = core.goal_minute_buckets(details, self._ouid)
        # "연장"은 연장까지 간 경기가 있을 때(득실 하나라도 있을 때)만 보여준다.
        if buckets and buckets[-1].label == "연장" \
                and not (buckets[-1].scored or buckets[-1].conceded):
            buckets = buckets[:-1]
        peak = max((max(b.scored, b.conceded) for b in buckets), default=0)
        self._clear(self.box_clutch_minute)
        for bk in buckets:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            a = QLabel(bk.label if bk.label == "연장" else f"{bk.label}분")
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            a.setFixedWidth(64)
            gbar = QProgressBar()
            gbar.setRange(0, max(peak, 1))
            gbar.setValue(bk.scored)
            gbar.setFormat(f"{bk.scored}득")
            gbar.setFixedHeight(16)
            gbar.setStyleSheet(
                f"QProgressBar{{background:{T.PANEL_2};border:none;border-radius:3px;"
                f"color:{T.TEXT};text-align:right;padding-right:4px;}}"
                f"QProgressBar::chunk{{background:{T.WIN_BAR};border-radius:3px;}}")
            rbar = QProgressBar()
            rbar.setRange(0, max(peak, 1))
            rbar.setValue(bk.conceded)
            rbar.setFormat(f"{bk.conceded}실")
            rbar.setFixedHeight(16)
            rbar.setStyleSheet(
                f"QProgressBar{{background:{T.PANEL_2};border:none;border-radius:3px;"
                f"color:{T.TEXT};text-align:left;padding-left:4px;}}"
                f"QProgressBar::chunk{{background:{T.LOSE_BAR};border-radius:3px;}}")
            h.addWidget(a)
            h.addWidget(gbar, 1)
            h.addWidget(rbar, 1)
            self.box_clutch_minute.addWidget(row)

        self._clear(self.box_clutch_tod)
        for band in core.time_of_day_rates(matches):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            a = QLabel(f"{band.label} ({band.span})")
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            a.setFixedWidth(120)
            if band.games:
                h.addWidget(a)
                h.addWidget(wdl_rate_bar(band.win, band.draw, band.lose, "", core.MIN_COND, band.mixed), 1)
            else:
                none = QLabel("경기 없음")
                none.setStyleSheet(f"color: {T.TEXT_DIM};")
                h.addWidget(a)
                h.addWidget(none, 1)
            self.box_clutch_tod.addWidget(row)
        self._render_clutch_heat(matches)

    def _render_clutch_heat(self, matches: list[MatchSummary]) -> None:
        """시간대 × 요일 히트맵 — 칸 경기가 MIN_COND 미만이면 색 없이 "표본 N"(소표본 100% 가 가장 진하지 않게)."""
        grid = core.time_weekday_rates(matches)
        few = core.MIN_COND
        cells = []
        for row in grid:
            out = []
            for c in row:
                if not c.games:
                    out.append((None, "—", f"{c.label} ({c.span}시): 경기 없음", True))
                    continue
                weak = core.is_weak(c.rated, few)
                tip = (f"{c.label} ({c.span}시): 승률 {win_rate_text(c.win, c.draw, c.lose, c.mixed)}"
                       f" ({wdl_text(c.win, c.draw, c.lose)})")
                if weak:
                    tip += f"\n{sample_note(c.rated, few, c.mixed)}"
                out.append((c.win_rate, sample_text(c.rated, c.mixed) if weak
                            else win_rate_text(c.win, c.draw, c.lose, c.mixed, digits=0, short=True), tip, weak))
            cells.append(out)
        self.clutch_heat.set_data([f"{name} {lo:02d}~{hi:02d}" for name, lo, hi in core.TIME_BANDS],
                                  list(core.WEEKDAYS), cells)

    # ── 성적 진단 ─────────────────────────────────────────────────────────
    def _build_diagnosis_tab(self) -> QWidget:
        """성적 진단 — 상대 등급별·점유율 구간별 승률과 평균 득실."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)

        # 둘 다 내 승·무·패 — 묶는 기준만 다르다. 제목이 "상대 등급별 성적"뿐일 땐 상대가 오른 등급으로 읽혔다(2026-10-07 사용자)
        gb_mine = QGroupBox("내 등급별 성적 (그 경기 때 내 등급)")
        self.box_diag_my_division = QVBoxLayout(gb_mine)
        self.box_diag_my_division.setSpacing(4)
        v.addWidget(gb_mine)

        gb_div = QGroupBox("상대 등급별 내 성적 (그 경기 상대의 등급)")
        self.box_diag_division = QVBoxLayout(gb_div)
        self.box_diag_division.setSpacing(4)
        v.addWidget(gb_div)

        gb_pos = QGroupBox("점유율 구간별 승률")
        self.box_diag_possession = QVBoxLayout(gb_pos)
        self.box_diag_possession.setSpacing(4)
        v.addWidget(gb_pos)

        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _build_discipline_tab(self) -> QWidget:
        """성적 진단 [규율·불운] 탭 — 채우기는 _render_diagnosis 가 [상대·점유율]과 같이 한다(키 diagnosis)."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        gb_disc = QGroupBox("규율·불운 (경기당 평균 · 나 / 상대)")
        self.box_diag_discipline = QVBoxLayout(gb_disc)
        self.box_diag_discipline.setSpacing(4)
        v.addWidget(gb_disc)
        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    DIVSTAY_COLUMNS = ["등급", "머문 경기", "머문 날", "들어온 횟수"]

    def _build_divstay_tab(self) -> QWidget:
        """성적 진단 [등급 체류](2.6.1 N2) — 등급마다 머문 경기·날·들어온 횟수 + 승격·강등 횟수."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_divstay_note = self._note_label()
        v.addWidget(self.lb_divstay_note)
        self.tbl_divstay = self._make_table(self.DIVSTAY_COLUMNS, icons={0: "division"})
        self.tbl_divstay.setItemDelegateForColumn(0, DivisionBandDelegate(self.tbl_divstay))   # 110 B2 — 등급 칸 왼쪽 3px 띠
        v.addWidget(self.tbl_divstay, 1)
        return w

    def _render_divstay(self, details: list[dict]) -> None:
        st = core.division_stays(core.division_trend(details, self._ouid) if self._ouid else [],
                                 name_of=lambda i: self._division_names.get(i, str(i)))
        # 등급 id 가 작을수록 상위 — 정렬값을 음수로 둬 "높은 등급부터"가 내림차순과 같게
        self._fill(self.tbl_divstay, [[IconCell(r.name, -r.division, self._division_icon_key(r.division)), (f"{r.games:,}", r.games), (f"{r.days:,}", r.days),
                                       (f"{r.entries:,}", r.entries)] for r in st.rows])
        self._set_status(self.lb_divstay_note, "" if st.rows else "등급 정보가 있는 경기가 없습니다.")

    REWARD_COLUMNS = ["등급", "이긴 판", "FC 합계"]

    def _build_rewards_tab(self) -> QWidget:
        """성적 진단 [FC 보상](43단계 A2) — 이긴 경기의 그 당시 등급 × 승리당 FC 표(config.FC_REWARDS)."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.rewards_cards = self._make_fc_reward_cards(v)   # 66 G5b — 이번 시즌 카드 · 아래 등급별 표는 지금 범위 그대로
        self.lb_rewards_summary = QLabel("")
        self.lb_rewards_summary.setWordWrap(True)
        v.addWidget(self.lb_rewards_summary)
        self.tbl_rewards = self._make_table(self.REWARD_COLUMNS, icons={0: "division"})
        v.addWidget(self.tbl_rewards, 1)
        return w

    def _reward_rule_text(self) -> str:
        """보상 규칙 글 — 표(config.FC_REWARDS)에서 만든다. 값이 바뀌면 글도 같이 바뀐다."""
        latest: dict[int, int] = {}
        for start, div, fc in sorted(config.FC_REWARDS, key=lambda r: r[0]):
            latest[div] = fc
        return " · ".join(f"{self._division_names.get(d, str(d))} {fc} FC"
                          for d, fc in sorted(latest.items(), reverse=True))

    def _make_fc_reward_cards(self, v: QVBoxLayout) -> tuple[QLabel, list[StatCard]]:
        """FC 보상량 줄 + 카드 셋(66 G5·G5b — 달력 탭과 FC 보상 탭이 같은 것) · 채우기는 `_fill_fc_reward_cards`."""
        rule = QLabel("")
        rule.setWordWrap(True)
        rule.setStyleSheet(f"color: {T.TEXT_DIM};")
        rule.setToolTip(glossary.tip("fc"))
        v.addWidget(rule)
        row = QHBoxLayout()
        cards = [StatCard("이번 시즌 매치 보상", T.ACCENT), StatCard("예상 순위 보상"), StatCard("합계")]
        for c in cards:
            row.addWidget(c, 1)
        v.addLayout(row)
        return rule, cards

    def _fill_fc_reward_cards(self, box: tuple[QLabel, list[StatCard]]) -> None:
        """재료는 늘 이번 시즌(표시 범위와 무관) — 머리 줄 H6 과 같은 `season_rows`(M3·M15) · 시즌을 모르면 최근 70일(R2)."""
        rule, (match, rank_c, total) = box
        rule.setText(f"FC 보상량: 이긴 판마다 {self._reward_rule_text()}")
        data = self._elo.get(self._ouid) if self._ouid else None
        start, known = season_span(self._rank_seasons, data.snap_season_start if data else None, datetime.now())
        season, from_start = season_rows(self._season_wins(), start)
        wr = core.win_rewards(season)
        match.set_title(f"{season_word(known)} 매치 보상")
        match.set(f"{wr.fc:,} FC")
        wins = " · ".join(f"{self._division_names.get(d, str(d))} {n:,}승"
                          for d, (n, fc) in sorted(wr.by_division.items()) if fc)
        match.set_sub((wins or "보상 등급에서 이긴 판 없음") + ("" if from_start else " · 저장 시작 뒤부터"))
        pts = self._elo_points()
        rank, fc = rank_reward(pts, date.today())
        if data is None or not pts:
            rank_c.set("—")
            rank_c.set_sub((self._elo_note(data, pts) if self._ouid else "") or "점수 기록이 없습니다")
        elif not rank:
            rank_c.set("0 FC")
            rank_c.set_sub(f"지금 {config.RANK_TIERS[-1]:,}위 밖(또는 모름) · 보상권 밖")
        else:
            rank_c.set(f"{fc or 0:,} FC")
            rank_c.set_sub(f"현재 {rank:,}등 · " + ("이대로 끝나면" if fc else "보상권 밖"))
        total.set(f"{wr.fc + (fc or 0):,} FC")
        total.set_sub("순위 보상은 예상치")

    def _render_rewards(self, details: list[dict]) -> None:
        self._fill_fc_reward_cards(self.rewards_cards)
        rows = core.win_divisions(details, self._ouid) if self._ouid else []
        r = core.win_rewards(rows)
        # 높은 등급부터(id 작은 것 — 정렬값을 음수로, 등급 체류 표와 같다)
        self._fill(self.tbl_rewards, [[IconCell(self._division_names.get(d, str(d)), -d, self._division_icon_key(d)),
                                       (f"{n:,}", n), (f"{fc:,}", fc)]
                                      for d, (n, fc) in sorted(r.by_division.items())])
        if not r.games:
            self.lb_rewards_summary.setText("이긴 경기를 셀 경기가 없습니다.")
            return
        if not r.rewarded_wins:
            self.lb_rewards_summary.setText(f"이긴 {r.wins:,}판 중 FC 를 주는 등급({self._reward_rule_text()})에서 이긴 판이 없습니다.")
        else:
            self.lb_rewards_summary.setText(
                f"이긴 {r.wins:,}판 중 {r.rewarded_wins:,}판에서 FC {r.fc:,} · 100판당 {r.per_100:,.0f} FC")

    # ── 성적 진단 [자리별 수준] (50단계 C4) ─────────────────────────────────────
    POSLEVEL_COLUMNS = ["자리", "판정", "백분위", "90% 범위", "출전"]
    POSLEVEL_NAMES = {("MF", "atk"): "미드필더 · 공격", ("DF", "atk"): "수비수 · 공격", ("DF", "def"): "수비수 · 수비"}
    POSLEVEL_METRIC_NAMES = {"goal": "골", "effectiveShoot": "유효슛", "assist": "어시스트", "dribbleSuccess": "드리블 성공",
                             "tackle": "태클", "block": "블록", "intercept": "인터셉트"}
    # 빈 화면 문구 — 켜는 길을 숨기지 않고 말한다(계획 B[중] · 테스트가 문구를 고정)
    POSLEVEL_OFF = "구단주 분포를 받으면 볼 수 있습니다. [정보] 창에서 '구단주 분포 받기'를 켜면(서비스 단계 키 필요) 다음 바퀴부터 채워집니다."
    POSLEVEL_NO_ROUND = "아직 쓸 수 있는 구단주 분포가 없습니다. 받는 바퀴가 끝나면 채워집니다."
    POSLEVEL_NEED_NOTICE = "최근 분포에 자리 재료가 없습니다. 창을 열어 새 이용 안내에 동의하면 다음 바퀴부터 받습니다."
    POSLEVEL_NEXT_ROUND = "최근 분포는 자리 재료가 없는 바퀴입니다(업그레이드 직후이거나 이전 버전이 받은 바퀴). 다음 바퀴부터 채워집니다."
    POSLEVEL_THIN = f"자리 재료가 있는 구단주가 층마다 {config.OWNER_DIST_MIN_PER_STRATUM}명이 안 돼 판정하지 않습니다. 다음 바퀴를 기다립니다."

    def _build_poslevel_tab(self) -> QWidget:
        """성적 진단 [자리별 수준](50단계 C4) — 미드필더·수비수 줄의 공격·수비가 상위 구단주 분포 안 몇 분위인가 → 5단계 또는 보류."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_poslevel_summary = QLabel("")
        self.lb_poslevel_summary.setWordWrap(True)
        v.addWidget(self.lb_poslevel_summary)
        self.tbl_poslevel = self._make_table(self.POSLEVEL_COLUMNS)
        v.addWidget(self.tbl_poslevel, 1)
        return w

    def _poslevel_in_pop(self) -> bool | None:
        """내 계정이 분포 모집단(1~OWNER_DIST_STRATA[-1]위) 안인가 — 가장 최근 ELO 기록의 순위로. 기록이 없으면 None(모른다).
        5단계 이름은 안일 때만 낸다(계획 ⓗ — 밖이면 백분위 숫자만).
        DB 를 직접 읽지 않고 EloLoader 가 읽어 둔 self._elo 를 본다 — 이번 검색의 순위는 _save_elo 가 늦게 적고,
        그 뒤 _on_elo_ready 가 poslevel 을 다시 그린다(직접 읽으면 저장 전 값으로 굳는다 · ③ 리뷰 [중])."""
        rank = self._my_rank()
        return None if rank is None else rank <= config.OWNER_DIST_STRATA[-1]

    def _my_rank(self) -> int | None:
        """가장 최근 ELO 기록의 순위 — 없으면 None. 자리별 수준(ⓗ)과 분포 대비(97 X3)가 같이 쓴다."""
        data = self._elo.get(self._ouid)
        rows = data.rows if data is not None else []
        return next((r["rank"] for r in reversed(rows) if r.get("rank")), None)

    def _render_poslevel(self) -> None:
        """분포는 매번 fifa.db 에서(지우기·새 바퀴·낡음이 다른 신호 없이 잡히게 — _dist_basis 와 같다), 내 1000판 판정만 캐시.
        계획은 작업 스레드였지만 1000판 짝짓기가 실측 0.06~0.08초라(2026-10-18 개발 PC) 화면 스레드 + 캐시로 — _dist_basis 와 같은 꼴."""
        self._fill(self.tbl_poslevel, [], enable_sort=False)
        say = self.lb_poslevel_summary.setText
        if not self._ouid:
            say("검색한 계정이 없습니다.")
            return
        if not config.owner_dist_allowed():
            say(self.POSLEVEL_OFF)
            return
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                pd, why = core.load_pos_dist(conn, datetime.now())
            finally:
                conn.close()
        except sqlite3.Error:
            say("구단주 분포를 읽지 못했습니다. 잠시 뒤 다시 엽니다.")
            return
        if pd is None:
            if why == "v1":
                say(self.POSLEVEL_NEED_NOTICE if config.NOTICE_ACCEPTED < config.OWNER_DIST_V2_NOTICE_VERSION
                    else self.POSLEVEL_NEXT_ROUND)
            else:
                say(self.POSLEVEL_THIN if why == "thin" else self.POSLEVEL_NO_ROUND)
            return
        d = self._details_all
        key = (pd.round_id, pd.ended_at, self._ouid, id(d), len(d), d[0].get("matchId") if d else None)
        if key != self._poslevel_key:
            self._poslevel_val = core.pos_level(pd, d, self._ouid)
            self._poslevel_key = key
        lv = self._poslevel_val
        if not lv.games:
            say("감독모드 경기가 없습니다.")
            return
        in_pop = self._poslevel_in_pop()
        top = config.OWNER_DIST_STRATA[-1]
        rows, judged = [], []
        for c in lv.cells:
            name = self.POSLEVEL_NAMES.get((c.line, c.side), f"{c.line} · {c.side}")
            if c.why == "dist":
                verdict = "분포 부족"
            elif c.why == "games":
                verdict = f"판정 보류 (출전 {config.C4_MIN_LINE_GAMES}판 미만)"
            elif c.why == "range":
                verdict = "판정 보류 (범위가 단계 경계에 걸침)"
            elif in_pop:
                verdict = config.C4_STAGES[c.stage]
                judged.append(f"{name} {verdict}")
            else:
                verdict = "—"
            rows.append([name, verdict,
                         ("—", -1.0) if c.pct is None else (f"{c.pct:.0f}", c.pct),
                         "—" if c.lo is None else f"{c.lo:.0f} ~ {c.hi:.0f}",
                         (f"{c.n:,}판", c.n)])
        self._fill(self.tbl_poslevel, rows, enable_sort=False)
        if in_pop:
            say(" · ".join(judged) if judged else
                "판정이 난 자리가 없습니다. " + " · ".join(f"{self.POSLEVEL_NAMES.get((c.line, c.side), c.line)} {r[1]}"
                                                        for c, r in zip(lv.cells, rows)))
        else:
            say(f"상위 {top:,}위 구단주들과 견준 값입니다. "
                + ("내 순위 기록이 없어" if in_pop is None else f"{top:,}위 밖이라")
                + " 단계 이름 없이 백분위만 보여 줍니다.")

    # ── 성적 진단 [분포 대비] (97 X3) ─────────────────────────────────────────
    # 여섯 지표 전부 한 표 — 칩(N19)은 양 끝만 띄워서 나머지가 안 보인다. 칩과 같은 재료(내 최신 OWNER_DIST_MATCHES 판 · 같은 분포 ·
    # 같은 백분위)이고, 내 층 평균만 `load_strata` 로 새로 읽는다. "같은 등급대" 가 아니라 분포의 **순위 층**이다(U3).
    DISTCMP_COLUMNS = ["지표", "내 값(나 − 상대)", "내 층 평균", "백분위", "양 끝"]
    DISTCMP_SIDE = {1: "상위 끝", -1: "하위 끝", 0: "—"}
    DISTCMP_NEED = "감독모드 경기가 {n:,}판 미만이라 견줄 수 없습니다. 구단주 분포와 같은 {n:,}판이 쌓이면 열립니다."
    DISTCMP_STRATUM_TIP = "구간은 {bands}위이고, 내 순위가 속한 구간 하나만 평균을 냅니다."   # 정의는 glossary("dist_compare") 뒤에 붙는다
    DISTCMP_SIDE_TIP = ("백분위가 양 끝({p}% 이내)이고 오차 범위까지 보아도 안쪽일 때 표시합니다. "
                        "칩은 결정력과 태클 성공만 띄우고, 나머지 지표는 이 표에서만 볼 수 있습니다.")

    def _build_distcmp_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_distcmp_summary = QLabel("")
        self.lb_distcmp_summary.setWordWrap(True)
        self.lb_distcmp_summary.setToolTip(glossary.tip("dist_compare"))
        v.addWidget(self.lb_distcmp_summary)
        self.tbl_distcmp = self._make_table(self.DISTCMP_COLUMNS)
        cols = self.DISTCMP_COLUMNS
        bands, lo = [], 1
        for top in config.OWNER_DIST_STRATA:
            bands.append(f"{lo:,}~{top:,}")
            lo = top + 1
        self.tbl_distcmp.horizontalHeaderItem(cols.index("내 층 평균")).setToolTip(
            glossary.tip("dist_compare", self.DISTCMP_STRATUM_TIP.format(bands=" · ".join(bands))))
        self.tbl_distcmp.horizontalHeaderItem(cols.index("양 끝")).setToolTip(
            self.DISTCMP_SIDE_TIP.format(p=config.OWNER_DIST_CHIP_P))
        v.addWidget(self.tbl_distcmp, 1)
        return w

    def _render_distcmp(self) -> None:
        """분포는 매번 fifa.db 에서(지우기·새 바퀴·낡음이 다른 신호 없이 잡히게 — _dist_basis 와 같다), 내 1000판 짝짓기만 캐시."""
        tbl, say = self.tbl_distcmp, self.lb_distcmp_summary.setText
        self._fill(tbl, [], enable_sort=False)
        layer = self.DISTCMP_COLUMNS.index("내 층 평균")
        tbl.setColumnHidden(layer, True)
        if not self._ouid:
            say("검색한 계정이 없습니다.")
            return
        if not config.owner_dist_allowed():
            say(self.POSLEVEL_OFF)
            return
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                sd = core.load_strata(conn, datetime.now())
            finally:
                conn.close()
        except sqlite3.Error:
            say("구단주 분포를 읽지 못했습니다. 잠시 뒤 다시 엽니다.")
            return
        if sd is None:
            say(self.POSLEVEL_NO_ROUND)
            return
        d = self._details_all
        key = (sd.dist.round_id, sd.dist.ended_at, self._ouid, id(d), len(d), d[0].get("matchId") if d else None)
        if key != self._distcmp_key:
            self._distcmp_val = core.dist_basis(sd.dist, d, self._ouid)
            self._distcmp_key = key
        basis = self._distcmp_val
        if basis is None:
            say(self.DISTCMP_NEED.format(n=config.OWNER_DIST_MATCHES))
            return
        rank = self._my_rank()
        top = config.OWNER_DIST_STRATA[-1]
        stratum = core.stratum_of(rank) if rank else None
        table = core.dist_table(sd, basis.my, stratum, store.OWNER_METRICS)
        self.distcmp_table = table   # 테스트가 본다
        rows = []
        for r in table.rows:
            mean = ("—", -1.0) if r.stratum_mean is None else (f"{r.stratum_mean:+.1f}{r.unit}", r.stratum_mean)
            rows.append([r.label, (f"{r.diff:+.1f}{r.unit}", r.diff), mean,
                         ("—", -1.0) if r.pct is None else (f"{r.pct:.0f}", r.pct),
                         self.DISTCMP_SIDE[r.side] if r.pct is not None else "분포 부족"])
        self._fill(tbl, rows, enable_sort=False)
        tbl.setColumnHidden(layer, stratum is None)
        head = (f"상위 {top:,}위 구단주 {table.n_owners:,}명(기준일 {table.ended_at[:10]})의 분포 안에서 "
                f"내 최근 {basis.my.games:,}판의 위치입니다.")
        if stratum is None:
            head += (" 내 순위 기록이 없어" if rank is None else f" {top:,}위 밖이라") + " 층 평균 없이 전체 백분위만 보여 줍니다."
        else:
            lo = config.OWNER_DIST_STRATA[stratum - 2] + 1 if stratum > 1 else 1
            head += f" 내 층은 {lo:,}~{config.OWNER_DIST_STRATA[stratum - 1]:,}위 구간입니다."
        say(head)

    # ── 성적 진단 [운 범위] · [경기 습관] (2.7.1 N16·A3·N20) ───────────────────────
    def _launch_streak(self) -> None:
        """연승·연패 섞기(A3)를 띄운다 — 검색 결과·범위·시즌이 바뀐 직후(_render_all) 한 번. 같은 경기 목록이면 들고 있는 값을 쓴다.
        요청 번호를 올려 두고 streak_ready 는 마지막 번호만 받는다(늦게 끝난 옛 계산이 새 값을 덮지 않게)."""
        key = core.streak_key(self._matches)
        if self._streak_done is not None and self._streak_done[0] == key:
            return
        self._streak_done = None
        for w in self._habits_workers:
            w.cancel()      # 앞 계산은 필요 없다 — 섞기 한 번 사이에서 멈춘다
        self._habits_workers = [w for w in self._habits_workers if w.isRunning()]
        self._streak_req += 1
        w = HabitsWorker(self._streak_req, key, list(self._matches), core.filter_version())
        w.streak_ready.connect(self._on_streak_ready)
        self._habits_workers.append(w)
        w.start()

    def _on_streak_ready(self, payload) -> None:
        req, key, result, fv = payload
        if req != self._streak_req:
            return
        if fv != core.filter_version():
            # 109 M13 — 도는 동안 표시한 판이 바뀌었다(F 함수가 반쯤 다른 묶음으로 셌을 수 있다) → 버리고 새 묶음으로 다시
            self._streak_done = None
            self._launch_streak()
            return
        self._streak_done = (key, result)
        self._invalidate("luck")

    SQUAD_OVR_TIP = ("선발 11장의 그 자리 OVR + 강화 보너스 + 적응도 5 평균입니다(팀컬러 제외). ± 는 판마다 흔들린 폭(표준편차)입니다. "
                     "저장된 카드 정보로 세고, 모르는 카드가 있는 판은 뺍니다.")

    def _show_squad_ovr(self) -> None:
        """운 범위 카드(68) — 지금 시즌 범위의 내 선발 11장. 다 아는 판이 적으면 값을 안 낸다."""
        details = self._details
        r = core.squad_ovr(details, self._ouid, self._card_extras(core.lineup_cards(details, self._ouid)))
        self.squad_ovr_data = r   # 테스트가 본다
        card = self.card_squad_ovr
        if core.is_weak(r.known, config.SQUAD_OVR_MIN_GAMES):
            card.set("-")
            card.set_sub(f"카드 정보를 아는 판 {r.known:,} / {r.games:,}" if r.games else "경기가 없습니다")
            return
        card.set(f"{r.avg:.1f}")
        # 둘째 자리까지 — 스쿼드를 거의 안 바꾸는 계정은 실제로 0.05 언저리라 ±0.0 으로 보이면 고장처럼 읽힌다
        spread = f"변동 ±{r.sd:.2f} · " if r.sd is not None else ""
        card.set_sub(f"{spread}{r.known:,} / {r.games:,}판")

    def _build_luck_tab(self) -> QWidget:
        """성적 진단 [운 범위](N16·A3) — 하루 승률이 평균 ± 2σ 밖인 날 수 · 몇 판부터 실력 차이로 읽나 · 최장 연승·연패의 우연 기준."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        gb = QGroupBox("하루 승률은 운만으로 얼마나 흔들리나")
        box = QVBoxLayout(gb)
        cards = QHBoxLayout()
        self.card_luck_base = StatCard("시즌 평균")
        self.card_luck_out = StatCard("범위 밖 날")
        self.card_squad_ovr = StatCard("시즌 평균 스쿼드 OVR")
        self.card_squad_ovr.setToolTip(self.SQUAD_OVR_TIP)
        for c in (self.card_luck_base, self.card_luck_out, self.card_squad_ovr):
            cards.addWidget(c, 1)
        box.addLayout(cards)
        self.luck_dots = charts.LuckDotRows()
        box.addWidget(self.luck_dots)
        v.addWidget(gb)
        gb = QGroupBox("몇 판부터 실력 차이로 읽나 (두 계정의 승률 차를 2σ 로 가르려면)")
        box = QVBoxLayout(gb)
        self.tbl_luck_required = self._make_table(["승률 차", "각 계정 승률 분모", "실제 경기 수"])
        self.tbl_luck_required.setMinimumHeight(140)
        box.addWidget(self.tbl_luck_required)
        v.addWidget(gb)
        gb = QGroupBox("최장 연승·연패는 우연으로 나올 길이인가")
        self.box_luck_streak = QVBoxLayout(gb)
        v.addWidget(gb)
        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _luck_days(self, matches: list[MatchSummary]) -> tuple[list, bool]:
        """운 범위 날(66 G4 · U2) — 성적 진단 범위(matches 의 첫~마지막 경기 날) 안의 날을 달력과 같은 `calendar_days` 로.
        재료는 저장된 전체의 `_season_wins()` · 묶음은 달력과 같은 `_matches_all` 값(M14) — 같은 날이면 달력과 같은 판정."""
        dated = [m.match_date for m in matches if m.match_date is not None]
        mixed = core.mixed_of_matches(self._matches_all)
        if not dated:
            return [], mixed
        lo, hi = min(dated), max(dated)
        # 범위의 첫~끝 경기 시각으로 자른다 — 날짜로 자르면 시즌 경계일의 다른 시즌 경기가 섞인다(이번 시즌 589판 대 583 · 11-04)
        self._luck_rows = [w_ for w_ in self._season_wins() if lo <= w_.when <= hi]
        return core.calendar_days(self._luck_rows, lo.date(), hi.date(), self._cal_season_key, mixed,
                                  exact_key=self._cal_season_key), mixed

    def _fill_luck_cards(self, days: list, mixed: bool, no_table: bool) -> None:
        """G4 카드 둘 — 기준(한 시즌이면 그 시즌 승률 · 여러 시즌이면 "시즌마다" · 시즌표가 없으면 저장된 전체 · M12) ·
        범위 밖 날 대 운만이면 나올 날 수(`luck_expected` — 날마다 그 시즌 기준)."""
        base, out = self.card_luck_base, self.card_luck_out
        if not days:
            for c, t in ((base, "시즌 평균"), (out, "범위 밖 날")):
                c.set_title(t)
                c.set("-")
                c.set_sub("경기가 없습니다")
            out.set_color(T.TEXT)
            return
        keys = {self._cal_season_key(w.when) for w in self._luck_rows}
        if no_table or len(keys) == 1:
            key = next(iter(keys))
            n = len(self._luck_rows)
            base.set_title("저장된 전체 승률" if no_table else "시즌 평균")
            base.set(f"{days[0].base:.1f}%")
            # 진행 중인 시즌은 시즌표에 없어 키가 None(seasons.season_of)
            base.set_sub(f"{n:,}판" if no_table else f"{key.label if key else '이번 시즌'} · {n:,}판")
        else:
            base.set_title("시즌 평균")
            base.set("시즌마다")
            base.set_sub(f"{len(keys)}개 시즌 · 날마다 그 시즌 승률이 기준(흰 세로선)")
        judged = sum(1 for d in days if d.judged)
        outside = sum(1 for d in days if d.arrow)
        out.set_title("범위 밖 날")
        out.set(f"{outside}일")
        out.set_color(T.WARN if outside else T.TEXT)
        out.set_sub(f"운이면 {core.luck_expected(days):.1f}일 · 판정한 {judged}일 중" if judged
                    else f"하루 {config.D1_MIN_GAMES}판 이상인 날이 없어 안 잽니다")

    def _render_luck(self, matches: list[MatchSummary]) -> None:
        days, mixed = self._luck_days(matches)
        no_table = not self._season_map().known   # 시즌표도 경기 시즌 번호도 없으면 저장된 전체 한 묶음(108 B)
        self._fill_luck_cards(days, mixed, no_table)
        self._show_squad_ovr()
        rows = []
        for d in reversed(days):
            verdict = ("판수 미달(재지 않음)" if not d.judged else
                       ("범위 위: 평소보다 잘함" if d.arrow > 0 else ("범위 아래: 평소보다 못함" if d.arrow < 0 else "범위 안")))
            rows.append(charts.LuckRow(
                f"{d.day:%m/%d}", d.games, d.rate, d.lo, d.hi, d.base, d.judged, d.arrow,
                f"{d.day:%Y-%m-%d} · {d.games}판 · 승률 {win_rate_text(d.win, d.draw, d.lose, mixed, short=True)}"
                f" · 운만이면 {d.lo:.1f}% ~ {d.hi:.1f}%(기준 {d.base:.1f}%) · {verdict}"))
        self.luck_dots.set_data(rows)
        # "몇 판부터" 는 범위 전체 승률 기준(M8) — 일수를 넘기지 않으면 win_rate_trend 기본 30일이 조용히 들어간다(M1)
        dated = [m.match_date for m in matches if m.match_date is not None]
        span = (max(dated).date() - min(dated).date()).days + 1 if dated else 1
        lk = core.daily_luck(core.win_rate_trend(matches, days=span))
        dim = f"color: {T.TEXT_DIM};"
        self._fill(self.tbl_luck_required,
                   [[f"{r.diff:g}%p", (f"{r.n:,}판", r.n), (f"{r.games:,}판", r.games)] for r in lk.required] if dated else [],
                   enable_sort=False)
        box = self.box_luck_streak
        self._clear(box)

        def line(text: str, bold: bool = False) -> None:
            lb = QLabel(text)
            lb.setWordWrap(True)
            lb.setStyleSheet("font-weight: bold;" if bold else dim)
            box.addWidget(lb)

        done = self._streak_done
        if done is None or done[0] != core.streak_key(self._matches):
            line("계산 중… (순서를 섞어 기준을 만드는 중입니다)")
            return
        sb = done[1]
        if sb is None:
            line("계산하지 못했습니다.")
            return
        if sb.games < 2:
            line("경기가 모자랍니다.")
            return
        for name, run, cut, med, longer, outside in (
                ("연승", sb.win_run, sb.win_cut, sb.win_median, sb.win_longer, sb.win_outside),
                ("연패", sb.lose_run, sb.lose_cut, sb.lose_median, sb.lose_longer, sb.lose_outside)):
            verdict = (f"섞은 순서 {sb.shuffles}번 중 이보다 긴 경우가 {longer}번뿐이라 우연으로 보기 어렵습니다" if outside
                       else "순서를 섞어도 이 정도 길이는 흔히 나옵니다")
            line(f"최장 {name} {run} · 섞은 순서의 가운데 {med} · 상위 {(1 - config.A3_QUANTILE) * 100:.1f}% 문턱 {cut}  →  {verdict}",
                 bold=outside)
        line(f"무승부가 날 수 있는 경기와 없는 경기(챔피언스 이상끼리)는 따로 섞었습니다. 모두 {sb.games:,}경기입니다. "
             f"연승과 연패를 각각 문턱과 견주므로, 우연만으로도 둘 중 하나가 문턱을 넘을 확률이 약 5%입니다.")

    HABIT_COLUMNS = ["구간", "경기", "승률", "무승부 가능 경기 비중", "무승부 가능 경기 중 무승부"]

    def _build_habits_tab(self) -> QWidget:
        """성적 진단 [경기 습관](N20) — 직전 경기와의 간격 · 세션 안 몇 번째 판 · 시간대별 승률. 표마다 한 번 판정(카이제곱)."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.habit_boxes = []
        for title in ("직전 경기와의 간격", "세션 안 몇 번째 판", "시간대", "요일"):
            gb = QGroupBox(title)
            box = QVBoxLayout(gb)
            tbl = self._make_table(self.HABIT_COLUMNS)
            tbl.horizontalHeaderItem(3).setToolTip("양쪽 다 챔피언스 이상이 아니라 무승부가 날 수 있던 경기의 비중")
            tbl.horizontalHeaderItem(4).setToolTip("무승부가 날 수 있던 경기만 놓고 센 무승부 비율입니다. 전체 대비 무 %와 분모가 다릅니다.")
            tbl.setMinimumHeight(60 + 30 * {"시간대": 8, "요일": 7}.get(title, 4))
            box.addWidget(tbl)
            verdict = QLabel("")
            verdict.setWordWrap(True)
            box.addWidget(verdict)
            self.habit_boxes.append((tbl, verdict))
            v.addWidget(gb)
        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _render_habits(self, matches: list[MatchSummary]) -> None:
        tables = core.habit_tables(matches)
        dim = f"color: {T.TEXT_DIM};"
        for (tbl, verdict), t in zip(self.habit_boxes, tables):
            rows = []
            for b in t.bins:
                has = b.games > 0
                rows.append([b.label, (f"{b.games:,}", b.games),
                             (win_rate_text(b.win, b.draw, b.lose, t.mixed, short=True) if has else "—",
                              core.win_pct(b.win, b.draw, b.lose, t.mixed) if has else -1.0),
                             (f"{core.pct(b.possible, b.games):.0f}%" if has else "—", core.pct(b.possible, b.games)),
                             (f"{core.pct(b.possible_draw, b.possible):.1f}%" if b.possible else "—",
                              core.pct(b.possible_draw, b.possible))])
            self._fill(tbl, rows, enable_sort=False)
            for r, b in enumerate(t.bins):
                if b.flag:
                    for c in range(tbl.columnCount()):
                        tbl.item(r, c).setForeground(QColor(T.GOOD if b.flag > 0 else T.BAD))
            if not t.tested:
                verdict.setText(f"{t.note or '표본이 모자라 판정하지 않습니다'} ({t.games:,}경기)")
                verdict.setStyleSheet(dim)
                continue
            form = "승 대 패(무승부 뺌)" if t.mixed else "승 대 (무+패)"
            tail = (f" · 무승부 가능 경기와 아닌 경기를 따로 견줘 합쳤고 칸이 모자라 뺀 층 {t.dropped_strata}개"
                    if t.dropped_strata else " · 무승부 가능 경기와 아닌 경기를 따로 견줘 합쳤습니다")
            stat = f"카이제곱 {t.stat:.1f}, 자유도 {t.df}, p = {t.p:.3f} · {form}{tail}"
            if t.significant:
                verdict.setText(f"차이가 뚜렷합니다. 색이 칠해진 구간(초록 = 평소보다 잘 이김, 빨강 = 못 이김). {stat}")
                verdict.setStyleSheet("font-weight: bold;")
            else:
                verdict.setText(f"차이가 안 보입니다. {stat}")
                verdict.setStyleSheet(dim)

    # ── 97 플레이 기록 — [흐름 › 플레이 기록] 세션 · 경기 시간 · 연패 (시즌 범위 · 요청 0) ──
    SESSION_COLUMNS = ["날짜", "시각", "판 수", "승·무·패", "승률", "점수 변화", "비고"]
    SIZE_COLUMNS = ["세션 판 수", "세션", "승률"]
    BREAK_COLUMNS = ["구간", "경기", "승률", "무승부 비율"]
    PLAYTIME_UNITS = ("일", "주", "월")
    PLAYTIME_ROWS = {"일": 60, "주": 52, "월": 24}   # 막대는 최근 이만큼만

    def _build_sessions_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.lb_sessions_note = self._note_label()
        v.addWidget(self.lb_sessions_note)
        gb = QGroupBox("세션 판 수별 승률")
        gb.setToolTip(glossary.tip("session"))
        box = QVBoxLayout(gb)
        self.tbl_session_sizes = self._make_table(self.SIZE_COLUMNS)
        self.tbl_session_sizes.setMinimumHeight(60 + 30 * (len(config.SESSION_SIZE_EDGES) + 1))
        box.addWidget(self.tbl_session_sizes)
        self.lb_session_luck = QLabel("")
        self.lb_session_luck.setWordWrap(True)
        self.lb_session_luck.setStyleSheet(f"color: {T.TEXT_DIM};")
        box.addWidget(self.lb_session_luck)
        v.addWidget(gb)
        gb = QGroupBox("세션 목록")
        gb.setToolTip(glossary.tip("session"))
        box = QVBoxLayout(gb)
        self.tbl_sessions = self._make_table(self.SESSION_COLUMNS)
        self.tbl_sessions.setMinimumHeight(360)
        self.tbl_sessions.horizontalHeaderItem(6).setToolTip("가장 최근 세션은 경기를 1~2시간마다, 또는 검색할 때 받아 오므로 아직 이어지는 중일 수 있습니다.")
        box.addWidget(self.tbl_sessions)
        v.addWidget(gb)
        v.addStretch(1)
        scroll.setWidget(w)
        self.session_rows: list = []   # 표 줄 순서 그대로(최근 것부터) — 테스트가 읽는다
        return scroll

    def _build_playtime_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.lb_playtime_note = self._note_label()
        v.addWidget(self.lb_playtime_note)
        cards = QHBoxLayout()
        self.card_play_avg = StatCard("하루 평균")
        self.card_play_longest = StatCard("가장 오래 돌린 날")
        self.card_play_game = StatCard("한 판 길이")
        for c in (self.card_play_avg, self.card_play_longest, self.card_play_game):
            cards.addWidget(c, 1)
        v.addLayout(cards)
        gb = QGroupBox("경기를 돌린 시간(추정)")
        gb.setToolTip(glossary.tip("play_time"))
        box = QVBoxLayout(gb)
        self.seg_playtime = Segmented(list(self.PLAYTIME_UNITS))
        self.seg_playtime.changed.connect(lambda _i: self._render_playtime_bars())
        top = QHBoxLayout()
        top.addWidget(self.seg_playtime)
        top.addStretch(1)
        box.addLayout(top)
        self.playtime_bars = charts.HBarList()
        box.addWidget(self.playtime_bars)
        v.addWidget(gb)
        v.addStretch(1)
        scroll.setWidget(w)
        self._playtime = None
        return scroll

    def _build_streakbreak_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.lb_break_fact = QLabel("")
        self.lb_break_fact.setWordWrap(True)
        self.lb_break_fact.setStyleSheet("font-weight: bold;")
        v.addWidget(self.lb_break_fact)
        self.break_boxes = []
        for title, rows in (("직전 경기와의 간격", 4), ("포메이션 바꿈", 2), ("상대 등급", 3)):
            gb = QGroupBox(title)
            gb.setToolTip(glossary.tip("after_losses"))
            box = QVBoxLayout(gb)
            tbl = self._make_table(self.BREAK_COLUMNS)
            tbl.setMinimumHeight(60 + 30 * rows)
            tbl.horizontalHeaderItem(3).setToolTip("그 구간 경기 중 무승부로 끝난 비율입니다. 무승부는 이어짐(안 이김)에 들어갑니다.")
            box.addWidget(tbl)
            verdict = QLabel("")
            verdict.setWordWrap(True)
            box.addWidget(verdict)
            self.break_boxes.append((tbl, verdict))
            v.addWidget(gb)
        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _render_playlog(self, matches: list[MatchSummary], details: list[dict]) -> None:
        mixed = core.mixed_of_matches(matches)
        sessions = core.split_sessions(matches, now=datetime.now())
        self._render_sessions(sessions, mixed)
        self._playtime = core.play_time(sessions)
        self._render_playtime(sessions)
        self._render_streakbreak(matches, details)

    def _render_sessions(self, sessions: list, mixed: bool) -> None:
        points = [(p["at"].date(), p["elo"]) for p in self._elo_points()]
        rows = core.session_rows(sessions, mixed, points)
        self.session_rows = list(reversed(rows))[:config.SESSION_MAX_ROWS]
        dim = f"color: {T.TEXT_DIM};"
        out = []
        for r in self.session_rows:
            out.append([(f"{r.start:%Y-%m-%d}", r.start.timestamp()),
                        (f"{r.start:%H:%M} ~ {r.end:%H:%M}", r.start.timestamp()),
                        (f"{r.games:,}", r.games),
                        (f"{r.win}승 {r.draw}무 {r.lose}패", r.games),
                        (win_rate_text(r.win, r.draw, r.lose, mixed, short=True), r.rate),
                        (f"{r.delta:+,.0f}" if r.delta is not None else "—", r.delta if r.delta is not None else 0.0),
                        ("이어지는 중일 수 있습니다" if r.ongoing else "", int(r.ongoing))])
        self._fill(self.tbl_sessions, out, enable_sort=False)
        bins = core.size_bins(sessions)
        self._fill(self.tbl_session_sizes,
                   [[b.label, (f"{b.sessions:,}", b.sessions),
                     (win_rate_text(b.win, b.draw, b.lose, mixed, short=True) if b.sessions else "—",
                      core.win_pct(b.win, b.draw, b.lose, mixed) if b.sessions else -1.0)] for b in bins],
                   enable_sort=False)
        lk = core.session_luck(sessions, mixed)
        self.lb_session_luck.setText(
            f"세션 승률이 운 범위 밖인 세션은 {lk.outside}개입니다. 운만이면 {lk.expected:.1f}개가 나옵니다(판정한 {lk.judged}개 중, "
            f"세션 {config.D1_MIN_GAMES}판 이상). 이어지는 중일 수 있는 세션은 뺐습니다." if lk.judged
            else f"판정할 세션이 없습니다. 세션 {config.D1_MIN_GAMES}판 이상이 필요합니다.")
        self.lb_session_luck.setStyleSheet(dim)
        self._set_status(self.lb_sessions_note,
                         f"세션 {len(sessions):,}개 · {config.SESSION_GAP_MIN}분 넘게 쉬거나 0시를 넘으면 끊습니다" if sessions
                         else "경기가 없어 세션을 낼 수 없습니다.")

    def _render_playtime(self, sessions: list) -> None:
        pt = self._playtime

        def hm(minutes: float) -> str:
            h, m = divmod(round(minutes), 60)
            return f"{h}시간 {m}분" if h else f"{m}분"

        if not pt.days:
            for c in (self.card_play_avg, self.card_play_longest, self.card_play_game):
                c.set("-")
                c.set_sub("경기가 없습니다")
        else:
            self.card_play_avg.set(hm(pt.average_day_min))
            self.card_play_avg.set_sub(f"경기가 있던 {len(pt.days):,}일 평균")
            day, minutes = pt.longest_day
            self.card_play_longest.set(hm(minutes))
            self.card_play_longest.set_sub(f"{day:%Y-%m-%d}")
            self.card_play_game.set(f"{pt.game_min:.1f}분")
            self.card_play_game.set_sub(f"기본값 {config.Y2_GAME_MIN_FALLBACK}분을 썼습니다(세션 안 간격 {pt.gaps}개)" if pt.estimated
                                        else f"세션 안 간격 {pt.gaps:,}개의 중앙값")
        self._set_status(self.lb_playtime_note,
                         "경기를 돌린 시간은 추정입니다. 앉아 있던 시간이 아니라 세션의 첫 판부터 마지막 판 끝까지를 셉니다." if pt.days
                         else "경기가 없어 시간을 낼 수 없습니다.")
        self._render_playtime_bars()

    def _render_playtime_bars(self) -> None:
        pt = self._playtime
        if pt is None:
            return
        unit = self.PLAYTIME_UNITS[self.seg_playtime.current()]
        rows = core.period_totals(pt, unit)[-self.PLAYTIME_ROWS[unit]:]
        top = max((m for _, m in rows), default=0.0)
        fmt = {"일": "%m-%d", "주": "%m-%d 주", "월": "%Y-%m"}[unit]
        out = []
        for d, m in reversed(rows):
            h, mm = divmod(round(m), 60)
            out.append((f"{d.strftime(fmt)}", m / top * 100 if top else 0.0, f"{h}시간 {mm}분" if h else f"{mm}분",
                        f"{d:%Y-%m-%d}부터 · {m:.0f}분" if unit != "일" else f"{d:%Y-%m-%d} · {m:.0f}분"))
        self.playtime_bars.set_data(out)

    def _render_streakbreak(self, matches: list[MatchSummary], details: list[dict]) -> None:
        ctx = core.match_context(details, self._ouid) if self._ouid else {}
        sb = core.streak_break(matches, ctx)
        n = sum(sb.after)
        if n:
            self.lb_break_fact.setText(
                f"{sb.min_loss}연패 뒤 다음 판 승률 {win_rate_text(*sb.after, sb.mixed, short=True)}({n:,}번). 이 범위 전체는 "
                f"{win_rate_text(*sb.base, sb.mixed, short=True)}입니다.")
        else:
            self.lb_break_fact.setText(f"{sb.min_loss}연패 뒤의 판이 없습니다.")
        dim = f"color: {T.TEXT_DIM};"
        for (tbl, verdict), t in zip(self.break_boxes, sb.tables):
            rows = []
            for b in t.bins:
                has = b.games > 0
                rows.append([b.label, (f"{b.games:,}", b.games),
                             (win_rate_text(b.win, b.draw, b.lose, t.mixed, short=True) if has else "—",
                              core.win_pct(b.win, b.draw, b.lose, t.mixed) if has else -1.0),
                             (f"{core.pct(b.draw, b.games):.1f}%" if has else "—", core.pct(b.draw, b.games))])
            self._fill(tbl, rows, enable_sort=False)
            for r, b in enumerate(t.bins):
                if b.flag:
                    for c in range(tbl.columnCount()):
                        tbl.item(r, c).setForeground(QColor(T.GOOD if b.flag > 0 else T.BAD))
            if not t.tested:
                verdict.setText(f"{t.note or '표본이 모자라 판정하지 않습니다'} ({t.games:,}경기)")
                verdict.setStyleSheet(dim)
                continue
            stat = (f"카이제곱 {t.stat:.1f}, 자유도 {t.df}, p = {t.p:.3f} · 표 셋을 함께 보므로 문턱은 p < {sb.alpha:.4f}"
                    f" · {'승 대 패(무승부 뺌)' if t.mixed else '승 대 (무+패)'}")
            if t.significant:
                verdict.setText(f"차이가 뚜렷합니다. 색이 칠해진 구간(초록 = 평소보다 잘 끊음, 빨강 = 못 끊음). {stat}")
                verdict.setStyleSheet("font-weight: bold;")
            else:
                verdict.setText(f"차이가 안 보입니다. {stat}")
                verdict.setStyleSheet(dim)

    # ── 97 조각 2 — [흐름 › 시즌 돌아보기] 시즌 하나를 한 장으로 ──
    # 늘 저장된 경기에서 그때그때 계산한다(얼리지 않는다 · U7 — 늦게 들어오는 경기와 규칙 정정이 숫자를 안 갈라놓게) ·
    # 시즌 필터·빠른 범위와 무관(시즌을 칩으로 직접 고른다 — [내 기록] 과 같다) · 시즌표가 있어야 선다(웹 데이터)
    REVIEW_PACE_COLUMNS = ["지표", "고른 시즌", "지난 시즌 같은 시점"]
    REVIEW_PACE_ROWS = ("판 수", "승률", "최고 등급", "점수", "FC")

    def _build_review_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.lb_review_note = self._note_label()
        v.addWidget(self.lb_review_note)
        self.review_chip_box = QHBoxLayout()
        v.addLayout(self.review_chip_box)
        self.review_chips: ChoiceChips | None = None
        self._review_chip_keys: list = []
        self._review_pick: str | None = None   # 고른 시즌의 시작 날짜(SeasonSpan.key) — 다시 그려도 유지
        gb = QGroupBox("지난 시즌 같은 시점")
        gb.setToolTip(glossary.tip("elapsed_days"))
        box = QVBoxLayout(gb)
        self.lb_review_pace_head = QLabel("")
        self.lb_review_pace_head.setWordWrap(True)
        self.lb_review_pace_head.setStyleSheet("font-weight: bold;")
        box.addWidget(self.lb_review_pace_head)
        self.tbl_review_pace = self._make_table(self.REVIEW_PACE_COLUMNS)
        self.tbl_review_pace.setMinimumHeight(60 + 30 * len(self.REVIEW_PACE_ROWS))
        box.addWidget(self.tbl_review_pace)
        self.review_chart = charts.AreaTrendChart()
        self.review_chart.setMinimumHeight(220)
        box.addWidget(self.review_chart)
        self.lb_review_pace_note = self._note_label()
        box.addWidget(self.lb_review_pace_note)
        v.addWidget(gb)
        self.lb_review_partial = self._note_label()
        v.addWidget(self.lb_review_partial)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.review_cards: dict[str, StatCard] = {}
        for i, title in enumerate(("판 수", "승무패", "최고 등급", "최종 등급", "최고 점수", "최장 연승", "주 포메이션",
                                   "득점 1위 선수", "최종 순위", "업적", "경기를 돌린 시간", "라이벌")):
            card = StatCard(title)
            card.sub.setWordWrap(True)
            grid.addWidget(card, i // 4, i % 4)
            self.review_cards[title] = card
        for c in range(4):
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)
        v.addStretch(1)
        scroll.setWidget(w)
        self.review_pace = None     # 테스트가 읽는다 — 마지막으로 그린 SeasonPace
        self.review_data = None     # 마지막으로 그린 SeasonReview
        return scroll

    def _match_ctx(self) -> dict:
        """경기마다 (내 등급, 내 포메이션) — 저장 전체(시즌 돌아보기·대시보드 연패 줄이 같이). 같은 계정·같은 저장이면 다시 안 짓는다."""
        if not self._ouid:
            return {}
        return self._saved_calc("match_ctx", lambda: core.match_context(self._details_all, self._ouid))

    def _predict_finals(self) -> dict:
        """내 계정의 끝난 시즌 최종 순위 {시즌 시작 날짜: 순위}(예측 되짚기가 확인해 둔 것 · found 만). 검색한 계정이 내 계정이 아니면 비운다."""
        out: dict = {}
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                st = store.trade_state(conn)
                mine = st.get("my_ouid")
                if mine and mine == self._ouid and st.get("key_fp") == store.key_fingerprint(config.API_KEY):
                    for res in core.predict_final_results(conn, mine):
                        if res["state"] == "found" and res.get("rank"):
                            out[res["season_start"]] = res["rank"]
            finally:
                conn.close()
        except sqlite3.Error:
            pass
        return out

    def _div_text(self, division: int | None) -> str:
        return self._division_names.get(division, str(division)) if division is not None else "—"   # 이름표(메타)를 못 받았으면 번호 — 다른 화면과 같다

    @staticmethod
    def _hm_text(minutes: float) -> str:
        h, m = divmod(round(minutes), 60)
        return f"{h}시간 {m}분" if h else f"{m}분"

    def _review_set_chips(self, spans: list) -> None:
        keys = [sp.key for sp in spans]
        if self.review_chips is not None and keys == self._review_chip_keys:
            return
        if self.review_chips is not None:
            self.review_chip_box.removeWidget(self.review_chips)
            self.review_chips.deleteLater()
            self.review_chips = None
        while self.review_chip_box.count():
            self.review_chip_box.takeAt(0)
        self._review_chip_keys = keys
        if not spans:
            return
        if self._review_pick not in keys:
            self._review_pick = keys[0]
        self.review_chips = ChoiceChips([(sp.label, sp.key) for sp in spans], keys.index(self._review_pick))
        self.review_chips.currentIndexChanged.connect(self._on_review_pick)
        self.review_chip_box.addWidget(self.review_chips)
        self.review_chip_box.addStretch(1)

    def _on_review_pick(self, i: int) -> None:
        if self.review_chips is None:
            return
        self._review_pick = self.review_chips.itemData(i)
        self._render_review()

    def _render_review(self) -> None:
        """시즌표가 없으면 빈 이유 한 줄 · 있으면 칩(저장된 경기가 있는 시즌만) → 지난 시즌 같은 시점 → 카드 열둘."""
        now = datetime.now()
        all_spans = core.season_spans(self._rank_seasons, now) if self._rank_seasons else []
        spans = core.stored_spans(all_spans, self._matches_all)
        self._review_set_chips(spans)
        self.review_pace = self.review_data = None
        empty_text = ""
        if not self._matches_all or not self._ouid:
            empty_text = "경기가 없어 시즌을 돌아볼 수 없습니다."
        elif not self._rank_seasons:
            empty_text = "시즌표가 없어 시즌을 나눌 수 없습니다. " + config.WEB_DATA_OFF_MSG
        elif not spans:
            empty_text = "저장된 경기가 속한 시즌이 없습니다."
        self._set_status(self.lb_review_note, empty_text)
        for w in (self.tbl_review_pace, self.lb_review_pace_head):
            w.setVisible(not empty_text)
        for c in self.review_cards.values():
            c.setVisible(not empty_text)
        if empty_text:
            for lb in (self.lb_review_pace_note, self.lb_review_partial):
                self._set_status(lb, "")
            self.review_chart.set_data([])
            self.review_chart.setVisible(False)
            return
        span = next(sp for sp in spans if sp.key == self._review_pick)
        data = self._elo.get(self._ouid)
        elo_rows = data.rows if data else []
        ctx = self._match_ctx()
        pace = core.season_pace(self._matches_all, self._season_wins(), ctx, elo_rows, all_spans, all_spans.index(span), now)
        review = core.season_review(self._matches_all, self._details_all, self._ouid, ctx, elo_rows, span,
                                    finals=self._predict_finals(), ach_times=[a.when for a in self._records()])
        self.review_pace, self.review_data = pace, review
        self._render_review_pace(pace)
        self._render_review_cards(review)

    def _render_review_pace(self, p) -> None:
        d = int(p.days) if p.span.ongoing else round(p.days)
        prev = p.prev_span.label if p.prev_span is not None else None
        head = f"{p.span.label} 시작부터 {d}일째입니다." if p.span.ongoing else f"{p.span.label}은 {d}일 동안 이어졌습니다."
        if prev:
            head += f" {prev}의 시작부터 같은 일수와 견줍니다."
        self.lb_review_pace_head.setText(head)

        def side(s, text_of):
            return text_of(s) if s is not None else "—"
        mixed = p.mixed
        cols = {
            "판 수": lambda s: f"{s.games:,}",
            "승률": lambda s: win_rate_text(s.win, s.draw, s.lose, mixed, short=True) if s.games else "—",
            "최고 등급": lambda s: self._div_text(s.best_div),
            "점수": lambda s: f"{s.elo:,.2f}" if s.elo is not None else "—",
            "FC": lambda s: f"{s.fc:,} FC" if s.fc is not None else "—",
        }
        rows = [[name, side(p.cur, fn), side(p.prev, fn)] for name, fn in cols.items()]
        self._fill(self.tbl_review_pace, rows, enable_sort=False)
        # 경과 일수 축 누적 승률 두 줄 — 이 시즌에 판정할 경기가 아직 없는 날은 점을 건너뛴다
        pts = [(f"{k}일", a, None) for k, a, _b in p.curve if a is not None]
        ma = [b for _k, a, b in p.curve if a is not None]
        if len(pts) >= 2:
            vals = [x[1] for x in pts] + [m for m in ma if m is not None]
            self.review_chart.set_data(pts, axis=charts.Axis.fit_pct(vals), avg=False, baseline=50, ma=ma, ma_name="지난 시즌",
                                       legend=[("이 시즌", T.CHART_LINE, False), ("지난 시즌", T.CHART_NEUTRAL, False)])
            self.review_chart.setToolTip(win_rate_note(mixed))
            self.review_chart.setVisible(True)
        else:
            self.review_chart.set_data([])
            self.review_chart.setVisible(False)
        notes = []
        if p.prev_state == "none":
            notes.append("견줄 지난 시즌이 시즌표에 없습니다.")
        elif p.prev_state == "empty":
            notes.append("지난 시즌 경기가 저장되어 있지 않습니다.")
        elif p.prev_state == "late":
            notes.append(f"지난 시즌은 {p.prev_from.month}월 {p.prev_from.day}일부터 저장되어 있어 견주지 않습니다.")
        if p.prev_days is not None:
            notes.append(f"지난 시즌은 {p.prev_days}일에 끝났습니다. 그 뒤는 견주지 않습니다.")
        self._set_status(self.lb_review_pace_note, " ".join(notes))

    def _render_review_cards(self, r) -> None:
        c = self.review_cards
        has = r.games > 0
        none = "—"

        def put(title: str, big: str, sub: str = "") -> None:
            c[title].set(big)
            c[title].set_sub(sub)

        put("판 수", f"{r.games:,}" if has else none, "저장된 경기가 없습니다" if not has else "")
        put("승무패", win_rate_text(r.win, r.draw, r.lose, r.mixed, short=True) if has else none,
            f"{r.win:,}승 {r.draw:,}무 {r.lose:,}패" if has else "")
        put("최고 등급", self._div_text(r.best_div))
        put("최종 등급", self._div_text(r.final_div), "마지막 경기 때" if r.final_div is not None else "")
        put("최고 점수", f"{r.peak_elo:,.2f}" if r.peak_elo is not None else none, "점수 기록 기준" if r.peak_elo is not None else "")
        put("최장 연승", f"{r.longest_win}연승" if has else none)
        put("주 포메이션", r.formation[0] if r.formation else none, f"{r.formation[1]:,}판" if r.formation else "")
        if r.scorer is not None:
            sp, goals, games = r.scorer
            put("득점 1위 선수", self._names.get(sp, str(sp)), f"{goals:,}골 {games:,}경기")
        else:
            put("득점 1위 선수", none)
        if r.final_rank is not None:
            put("최종 순위", f"{r.final_rank:,}위", "시즌이 끝난 뒤 확인한 순위")
        else:
            put("최종 순위", none, "시즌이 끝나면 확인합니다" if r.span.ongoing else "확인한 기록이 없습니다")
        put("업적", f"{r.achievements:,}개" if has else none)
        put("경기를 돌린 시간", self._hm_text(r.play_min) if has else none, "추정" if has else "")
        if r.rival is not None:
            put("라이벌", r.rival.nickname, f"{r.rival.games:,}판 {r.rival.win:,}승 {r.rival.draw:,}무 {r.rival.lose:,}패")
        else:
            put("라이벌", none, f"{config.RIVAL_MIN_GAMES}판 이상 만난 상대가 없습니다" if has else "")
        self._set_status(self.lb_review_partial,
                         f"이 시즌은 {r.from_day.month}월 {r.from_day.day}일부터 저장되어 있습니다" if r.from_day is not None else "")

    def _rate_list(self, rows: list[RateRow], mixed: bool) -> RateRowList:
        """스크롤 페이지 안 승률 줄 목록(65 P4) — 줄 수만큼 높이 고정 · 그림은 목록 로더로."""
        lst = RateRowList(fixed=True, tips={"rate": win_rate_note(mixed)})
        lst.set_rows(rows)
        self._start_list_icons(lst)
        return lst

    def _render_diagnosis(self, details: list[dict]) -> None:
        # 묶음은 그대로(내 등급 · 상대 등급 · 점유율 구간) · 꼴만 줄 목록으로(65 M4 — 위 필터 줄은 상대 전적에만)
        for box, mine, none_text in (
                (self.box_diag_my_division, True, "등급 정보가 있는 경기가 없습니다."),
                (self.box_diag_division, False, "상대 등급 정보가 있는 경기가 없습니다.")):
            self._clear(box)
            divs = core.division_stats(
                details, self._ouid,
                name_of=lambda i: self._division_names.get(i, str(i)), by_mine=mine)
            if divs:
                box.addWidget(self._rate_list([
                    self._rate_row(s.name, s.win, s.draw, s.lose, s.mixed, None,
                                   sub=f"득 {s.avg_gf:.2f} · 실 {s.avg_ga:.2f}",
                                   icon=("division", self._division_icon_key(s.division_id)), key=s.division_id)
                    for s in divs], bool(divs[0].mixed)))
            else:
                box.addWidget(EmptyState(none_text))

        self._clear(self.box_diag_possession)
        bands = core.possession_stats(details, self._ouid)
        self.box_diag_possession.addWidget(self._rate_list([
            self._rate_row(f"{b.label} ({b.span}%)", b.win, b.draw, b.lose, b.mixed, None,
                           sub=f"득 {b.avg_gf:.2f} · 실 {b.avg_ga:.2f}")
            for b in bands], bool(bands and bands[0].mixed)))
        self._render_discipline(details)

    def _render_discipline(self, details: list[dict]) -> None:
        """규율·불운 — 나/상대 경기당 평균, 골대·퇴장이 있던 경기의 승률, 종료 유형별 경기 수."""
        box = self.box_diag_discipline
        self._clear(box)
        ds = core.discipline_stats(details, self._ouid)
        if not ds.games:
            box.addWidget(EmptyState("경기가 없습니다."))
            return
        for ax in ds.axes:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            a = QLabel(ax.name)
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            a.setFixedWidth(90)
            if ax.name == "퇴장":
                # 경기당 0.001 수준이라 평균은 "0.00" 으로만 보인다(실DB 1만 경기 14회) — 횟수로
                mine, opp = f"{round(ax.mine * ds.games)}회", f"{round(ax.opp * ds.games)}회"
            else:
                mine, opp = f"{ax.mine:.2f}", f"{ax.opp:.2f}"
            b = QLabel(f"나 {mine}")
            b.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            c = QLabel(f"상대 {opp}")
            c.setStyleSheet(f"color: {T.TEXT_DIM};")
            h.addWidget(a)
            h.addWidget(b)
            h.addSpacing(16)
            h.addWidget(c)
            h.addStretch(1)
            box.addWidget(row)

        sep = QLabel("이런 경기의 승률")
        sep.setStyleSheet(f"color: {T.ACCENT}; font-weight: bold; padding-top: 3px;")
        box.addWidget(sep)
        for label, wdl in (("골대 맞힌 경기", ds.post_hit), ("내가 퇴장당한 경기", ds.my_red),
                           ("상대가 퇴장당한 경기", ds.opp_red)):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            a = QLabel(f"{label} ({sum(wdl)})")
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            a.setFixedWidth(170)
            h.addWidget(a)
            if sum(wdl):
                h.addWidget(wdl_rate_bar(*wdl, "", core.MIN_COND, ds.mixed), 1)
            else:
                none = QLabel("경기 없음")
                none.setStyleSheet(f"color: {T.TEXT_DIM};")
                h.addWidget(none, 1)
            box.addWidget(row)

        ends = QLabel("종료 유형: " + " · ".join(f"{k} {ds.end_kinds.get(k, 0)}" for k in core.END_KINDS))
        ends.setStyleSheet(f"color: {T.TEXT_DIM}; padding-top: 3px;")
        ends.setToolTip(FORFEIT_TIP)
        box.addWidget(ends)

    def _build_shotmap_tab(self) -> QWidget:
        """슛 맵 — 슛 좌표를 하프 피치 위에 점으로. 내 슛/상대 슛 토글."""
        w = QWidget()
        v = QVBoxLayout(w)

        ctrl = QHBoxLayout()
        self.cb_shotmap_side = NoScrollComboBox()
        self.cb_shotmap_side.addItem("내 슛", True)
        self.cb_shotmap_side.addItem("상대 슛 (실점 위치)", False)
        self.cb_shotmap_side.currentIndexChanged.connect(self._render_shotmap)
        ctrl.addWidget(QLabel("표시"))
        ctrl.addWidget(self.cb_shotmap_side)
        ctrl.addSpacing(16)
        # 결과 종류별 표시 토글(범례 겸용). result 코드로 필터한다.
        self.chk_shotmap_result: dict[int, QCheckBox] = {}
        for result, text, color in ((core.SHOT_GOAL, "● 골", T.GOOD),
                                    (core.SHOT_ON_TARGET, "● 유효슛", T.WARN),
                                    (core.SHOT_OFF_TARGET, "● 빗나감", T.TEXT_DIM)):
            chk = QCheckBox(text)
            chk.setChecked(True)
            chk.setStyleSheet(f"QCheckBox {{ color: {color}; font-weight: bold; }}")
            chk.toggled.connect(self._render_shotmap)
            self.chk_shotmap_result[result] = chk
            ctrl.addWidget(chk)
        ctrl.addSpacing(16)
        # 1.4.1 N6 — 골에 어시 위치 → 슛 위치 선. 넥슨이 준 골의 90%에 있다(R11)
        self.chk_shotmap_assist = QCheckBox("─ 어시스트")
        self.chk_shotmap_assist.setToolTip("골이 된 슛에 어시스트한 위치에서 슛 위치까지 선을 긋습니다.\n"
                                           "삼각형은 하프라인 뒤에서 온 어시스트(아래 경계에 붙여 그림).")
        self.chk_shotmap_assist.setStyleSheet(f"QCheckBox {{ color: {T.PITCH_ASSIST}; font-weight: bold; }}")
        self.chk_shotmap_assist.toggled.connect(self._render_shotmap)
        ctrl.addWidget(self.chk_shotmap_assist)
        ctrl.addStretch(1)
        v.addLayout(ctrl)
        # 요약은 따로 한 줄 — [어시스트]가 들어오며 한 줄이 창 최소 폭(1280)을 넘었다
        self.lb_shotmap_summary = QLabel("")
        self.lb_shotmap_summary.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
        self.lb_shotmap_summary.setWordWrap(True)
        v.addWidget(self.lb_shotmap_summary)

        # 좌: 슛 좌표 산점도 / 우: 슈팅 분석(65 M8 — 슛 요약 · 최다 득점/실점 경기 · 슛 타입 분포 · 박스 안/밖 · 골·어시스트 순위).
        # 한 화면에 둬야 "먼 거리 효율이 낮다"와 "그 점들이 여기 몰려 있다"가 같이 읽힌다. 위쪽 콤보(내 슛/상대 슛)는
        # 그림·타입·거리에 걸리고, 요약·최다 경기·순위는 양쪽(또는 내 선수)을 늘 같이 보인다.
        body = QHBoxLayout()
        self.shotmap = ShotMapWidget()
        body.addWidget(self.shotmap, 3)

        side = QScrollArea()
        side.setWidgetResizable(True)
        side.setFrameShape(QScrollArea.Shape.NoFrame)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.setMinimumWidth(340)
        self.shotmap_side = side
        host = QWidget()
        sv = QVBoxLayout(host)
        sv.setSpacing(8)

        gb_sum = QGroupBox("슛 요약")
        sumv = QVBoxLayout(gb_sum)
        self.grid_shot_sum = QGridLayout()   # 칸만 — 다시 그릴 때 통째로 지운다(이 안에 오래 사는 위젯을 두면 다음 그리기가 지워진 라벨을 만진다)
        sumv.addLayout(self.grid_shot_sum)
        self.grid_shot_sum.setHorizontalSpacing(12)
        self.grid_shot_sum.setVerticalSpacing(4)
        sv.addWidget(gb_sum)

        gb_best = QGroupBox("최다 득점 · 최다 실점 경기")
        bv = QVBoxLayout(gb_best)
        self.btn_shot_best, self.btn_shot_worst = QPushButton(), QPushButton()
        for b, which in ((self.btn_shot_best, "best"), (self.btn_shot_worst, "worst")):
            b.setFlat(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ text-align: left; padding: 3px 4px; color: {T.TEXT}; }}"
                            f"QPushButton:hover {{ background: {T.PANEL_2}; }}")
            b.setToolTip("눌러서 경기 상세")
            b.clicked.connect(lambda _=False, k=which: self._open_shot_extreme(k))
            bv.addWidget(b)
        sv.addWidget(gb_best)

        gb_type = QGroupBox("슛 타입 분포")
        tv = QVBoxLayout(gb_type)
        self.shotmap_types = ShotTypeRows(stacked=True)
        tv.addWidget(self.shotmap_types)
        sv.addWidget(gb_type)

        gb_dist = QGroupBox("박스 안 · 밖")
        dv = QVBoxLayout(gb_dist)
        self.shotmap_dist = ShotTypeRows(stacked=True)
        dv.addWidget(self.shotmap_dist)
        sv.addWidget(gb_dist)

        gb_rank = QGroupBox("골 · 어시스트 순위 (내 선수)")
        rv = QVBoxLayout(gb_rank)
        self.shot_scorers = ScorerList()
        rv.addWidget(self.shot_scorers)
        self.lb_shot_rank_note = QLabel("")
        self.lb_shot_rank_note.setStyleSheet(f"color: {T.TEXT_DIM}; font-size: {T.PX_M}px;")
        rv.addWidget(self.lb_shot_rank_note)
        sv.addWidget(gb_rank)

        sv.addStretch(1)
        side.setWidget(host)
        body.addWidget(side, 2)
        v.addLayout(body, 1)
        self._shot_sum_key = None
        self.shot_sum = None
        return w

    def _render_shotmap(self) -> None:
        _, details = self._slice()
        mine = bool(self.cb_shotmap_side.currentData())
        sm = core.shot_map(details, self._ouid, mine=mine)
        self._render_shot_buckets(sm, mine)
        self._render_shot_summary(details)
        # 체크된 결과 종류만 화면에 찍는다(요약 수치는 전체 기준 유지).
        shown = {r for r, chk in self.chk_shotmap_result.items() if chk.isChecked()}
        shots = [s for s in sm.shots if s.result in shown]
        # 상대 슛 좌표는 상대 공격 기준이라 좌우(y)가 내 시점과 뒤집혀 있다 —
        # 같은 골문(위)에 그리되 y 를 뒤집어 내 시점으로 통일한다(x=골문은 동일).
        if not mine:
            shots = [replace(s, y=1.0 - s.y, assist_y=None if s.assist_y is None else 1.0 - s.assist_y)
                     for s in shots]
        assists = self.chk_shotmap_assist.isChecked()
        self.shotmap.set_shots(shots, assists=assists)
        who = "내" if mine else "상대"
        text = (f"{who} 슛 {sm.total} · 골 {sm.goals} · "
                f"유효슛 {sm.effective} ({sm.effective_rate:.0f}%) · "
                f"전환율 {sm.conversion:.0f}% · 기대골(xG) {sm.xg:.1f}")
        if assists:
            text += f" · 어시 있는 골 {sum(1 for s in sm.shots if s.result == core.SHOT_GOAL and s.assist_x is not None)}"
        self.lb_shotmap_summary.setText(text)

    def _render_shot_buckets(self, sm, mine: bool) -> None:
        """슛 타입 분포·박스 안/밖(65 M8) — [경기 결과] 득점/실점 유형과 같은 부품(ShotTypeRows). 내 슛 좋음 색 · 상대 슛 나쁨 색."""
        tone = T.GOOD_FILL if mine else T.BAD_FILL
        for rows, buckets in ((self.shotmap_types, core.shot_type_breakdown(sm)),
                              (self.shotmap_dist, core.shot_distance_breakdown(sm))):
            rows.tone = tone
            rows.set_data(buckets, core.MIN_BUCKET_SHOTS)

    def _render_shot_summary(self, details: list[dict]) -> None:
        """슛 요약 · 최다 득점/실점 경기 · 골·어시스트 순위 — 콤보(내/상대)와 무관해 구간이 같으면 다시 세지 않는다
        (그리기는 매번 — 선수 이름이 늦게 와도 따라가게)."""
        # 구간 목록은 부를 때마다 새로 짓는다(_slice) — id 대신 원본 목록·길이·양 끝 경기로 잰다(_narrate_scope 와 같은 꼴)
        key = (self._ouid, id(self._details), len(self._details), len(details),
               details[0].get("matchId") if details else None, details[-1].get("matchId") if details else None,
               core.filter_version())     # 109 J6
        if key != self._shot_sum_key or self.shot_sum is None:
            self._shot_sum_key = key
            self.shot_sum = core.shot_summary(details, self._ouid or "")
        ss = self.shot_sum
        g = self.grid_shot_sum
        self._clear(g)
        self.shot_sum_cells: dict[str, str] = {}   # 테스트가 읽는다(라벨 → 값 글)
        if not ss.games:
            lb = QLabel("슛 기록이 있는 경기가 없습니다.")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            g.addWidget(lb, 0, 0)
        else:
            m, o = ss.mine, ss.opp
            xg_for, xg_against = m.goals - m.xg, o.goals - o.xg
            cells = (
                ("경기당 골", f"{ss.per_game(m.goals):.2f}", T.GOOD, ""),
                ("경기당 실점", f"{ss.per_game(o.goals):.2f}", T.BAD, ""),
                ("결정력", f"{core.pct(m.goals, m.shots):.1f}%", T.TEXT, "골 ÷ 슛"),
                ("상대 결정력", f"{core.pct(o.goals, o.shots):.1f}%", T.TEXT, "상대 골 ÷ 상대 슛"),
                ("기대 골 대비", f"{xg_for:+.1f}", delta_color(xg_for), f"골 {m.goals:,} − 기대 골 {m.xg:.1f} (+면 기대보다 더 넣음)"),
                ("내준 기대 골 대비", f"{xg_against:+.1f}", delta_color(-xg_against),
                 f"실점 {o.goals:,} − 내준 기대 골 {o.xg:.1f} (−면 기대보다 덜 먹음)"),
                ("경기당 슛", f"{ss.per_game(m.shots):.1f}", T.TEXT, f"상대 {ss.per_game(o.shots):.1f}"),
                ("유효슛 비율", f"{core.pct(m.on_target, m.shots):.0f}%", T.TEXT,
                 f"유효슛(골 포함) ÷ 슛 · 상대 {core.pct(o.on_target, o.shots):.0f}%"),
            )
            for i, (label, val, color, tip) in enumerate(cells):
                r, c = divmod(i, 2)
                lb = QLabel(label)
                lb.setStyleSheet(f"color: {T.TEXT_DIM};")
                vl = QLabel(val)
                vl.setStyleSheet(f"color: {color}; font-weight: bold; font-size: {T.PX_XL}px;")
                for x in (lb, vl):
                    x.setToolTip(tip)
                g.addWidget(lb, 2 * r, c)
                g.addWidget(vl, 2 * r + 1, c)
                self.shot_sum_cells[label] = val

        for btn, d, head in ((self.btn_shot_best, ss.best, "최다 득점"), (self.btn_shot_worst, ss.worst, "최다 실점")):
            ms = core.parse_match(d, self._ouid) if d is not None else None
            btn.setEnabled(ms is not None)
            # 두 줄 — 한 줄이면 긴 닉네임·날짜가 1280 폭의 오른쪽 패널(약 365px)을 넘는다
            btn.setText(f"{head}  {ms.my_goals} : {ms.opp_goals}\nvs {ms.opponent} · {ms.date_text}"
                        if ms is not None else f"{head}  —")

        rows = []
        for i, s in enumerate(ss.scorers[:config.SHOT_RANK_MAX], 1):
            name = self._names.get(s.sp_id, str(s.sp_id))
            rows.append(ScorerRow(i, name, s.goals, s.assists, s.grade, core.season_id_of(s.sp_id),
                                  tip=f"{name} ({self._season_name(s.sp_id)}): {s.games}경기 {s.goals}골 {s.assists}어시"
                                      f" · 강화는 그 카드로 나선 경기 중 가장 높은 값"))
        self.shot_scorers.set_rows(rows)
        self._start_list_icons(self.shot_scorers)
        self.lb_shot_rank_note.setText(
            f"골 + 어시 많은 순 {len(rows)}명 · 카드(시즌)마다 따로" if rows else "골·어시스트 기록이 없습니다.")

    def _open_shot_extreme(self, which: str) -> None:
        """최다 득점/실점 경기 → 경기 상세 창 요약 탭(4판 A2 — 상세 창은 하나로)."""
        d = getattr(self.shot_sum, which, None) if self.shot_sum is not None else None
        if d is not None:
            self._show_match_detail(d, tab="요약")

    ROUTE_COLUMNS = ["루트", "내 슛", "내 골", "내 결정력", "상대 슛", "상대 결정력", "차이 (나 − 상대)", "판정"]
    ROUTE_NOTE = {
        "세트피스": "프리킥·페널티킥", "헤더": "헤더로 찬 슛(세트피스 헤더 포함)", "중거리": "박스 밖에서 찬 슛(헤더·세트피스 제외)",
        "크로스": "어시스트가 박스 폭 밖(측면)에서 온 박스 안 슛입니다. 컷백은 뺍니다.", "컷백": "측면 골라인 쪽에서 뒤로 내준 공을 받은 박스 안 슛입니다.",
        "중앙 연계": "어시스트가 박스 폭 안(중앙)에서 온 박스 안 슛입니다.", "어시 없음": "어시스트 기록이 없는 박스 안 슛입니다(개인 돌파 등).",
        "기타": "넥슨이 이름을 붙이지 않은 슛 종류입니다. 헤더나 세트피스로 추측하지 않고 따로 둡니다.",
    }

    def _build_attack_route_tab(self) -> QWidget:
        """슛 맵 [공격 루트](N18) — 슛을 만들어진 길(세트피스·헤더·중거리·크로스·컷백·중앙 연계·어시 없음)로 나눠 같은 경기 상대와 견준다."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_route_note = self._note_label()
        v.addWidget(self.lb_route_note)
        self.tbl_route = self._make_table(self.ROUTE_COLUMNS)
        v.addWidget(self.tbl_route, 1)
        return w

    def _render_attack_route(self, details: list[dict]) -> None:
        ar = core.attack_routes(details, self._ouid) if self._ouid else core.AttackRoutes()
        scope = f"{self._range_name()} · {ar.games:,}경기"
        if not ar.enough:
            self._fill(self.tbl_route, [], enable_sort=False)
            self._set_status(self.lb_route_note,
                f"슛이 {ar.mine_total:,}개라 아직 루트별로 나누지 못합니다. 내 슛이 {config.N18_MIN_SHOTS}개는 있어야 합니다({scope}).")
            return
        rows, verdicts = [], []
        for r in ar.rows:
            d = r.diff
            if min(r.mine_shots, r.opp_shots) < config.N18_MIN_ROUTE:
                verdict = "표본 부족"
            elif d.lo > 0:
                verdict = "▲ 상대보다 잘 넣음"
            elif d.hi < 0:
                verdict = "▼ 상대보다 못 넣음"
            else:
                verdict = "차이 안 보임"
            verdicts.append(verdict)
            share = core.pct(r.mine_shots, ar.mine_total)
            rows.append([r.route,
                         (f"{r.mine_shots:,} ({share:.0f}%)", r.mine_shots), (f"{r.mine_goals:,}", r.mine_goals),
                         (f"{r.mine_finish:.1f}%", r.mine_finish),
                         (f"{r.opp_shots:,}", r.opp_shots), (f"{r.opp_finish:.1f}%", r.opp_finish),
                         (f"{d.diff:+.1f}%p ({d.lo:+.1f} ~ {d.hi:+.1f})" if d.se != float("inf") else NA, d.diff),
                         verdict])
        self._fill(self.tbl_route, rows, enable_sort=False)
        for i, verdict in enumerate(verdicts):
            self.tbl_route.item(i, 0).setToolTip(self.ROUTE_NOTE[ar.rows[i].route])
            color = {"▲": T.GOOD, "▼": T.BAD, "표": T.TEXT_DIM}.get(verdict[0])
            if color:
                for c in range(self.tbl_route.columnCount()):
                    self.tbl_route.item(i, c).setForeground(QColor(color))
        self._set_status(self.lb_route_note)

    # ── 거래 기록 · 내 계정(1.4.1 — 11단계는 띠와 받기 상태, 표는 12단계) ─────────────────────
    def _build_ledger_tab(self) -> QWidget:
        """이적시장 가계부 — 넥슨은 API 키 주인 계정의 거래만 주므로(docs/DONE.md 1.4.1 R1·R2) 위에 '내 계정' 띠(모달 아님)."""
        w = QWidget()
        v = QVBoxLayout(w)
        band = Card()
        row = QHBoxLayout()
        self.lb_trade_banner = QLabel("-")
        self.lb_trade_banner.setWordWrap(True)
        row.addWidget(self.lb_trade_banner, 1)
        self.btn_trade_mine = QPushButton("내 계정으로")
        self.btn_trade_yes = QPushButton("맞음")
        self.btn_trade_change = QPushButton("바꾸기")
        self.btn_trade_mine.clicked.connect(self._on_trade_mine)
        self.btn_trade_yes.clicked.connect(self._on_trade_yes)
        self.btn_trade_change.clicked.connect(self._on_trade_change)
        for b in (self.btn_trade_mine, self.btn_trade_yes, self.btn_trade_change):
            b.setStyleSheet(T.OUTLINE_BUTTON_QSS)
            row.addWidget(b)
        band.body.addLayout(row)
        self.lb_trade_hint = QLabel("")
        self.lb_trade_hint.setWordWrap(True)
        self.lb_trade_hint.setStyleSheet(f"color: {T.TEXT_DIM};")
        band.body.addWidget(self.lb_trade_hint)
        v.addWidget(band)
        self.lb_trade_status = QLabel("")
        self.lb_trade_status.setWordWrap(True)
        v.addWidget(self.lb_trade_status)
        # 가계부 본문 — 내 계정으로 확정되고 지금 키의 거래일 때만 보인다
        self.box_ledger = QWidget()
        lv = QVBoxLayout(self.box_ledger)
        lv.setContentsMargins(0, 0, 0, 0)
        sums = Card()
        grid = QGridLayout()
        self.lb_ledger = {}
        for r, (key, name) in enumerate(self.LEDGER_ROWS):
            a = QLabel(name)
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            b = QLabel("-")
            b.setWordWrap(True)
            b.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            grid.addWidget(a, r, 0)
            grid.addWidget(b, r, 1)
            self.lb_ledger[key] = b
        grid.setColumnStretch(1, 1)
        sums.body.addLayout(grid)
        lv.addWidget(sums)
        self.tbl_ledger = self._make_table(self.LEDGER_COLUMNS, icons={0: "season"})
        self._grade_badges("_render_ledger")
        lv.addWidget(self.tbl_ledger, 1)
        v.addWidget(self.box_ledger, 1)
        v.addWidget(self._build_value_change_card())
        return w

    LEDGER_ROWS = [
        ("spent", "지출"), ("income", "수입"), ("net", "순지출"),
        ("realized", "실현 손익(판 카드)"), ("no_cost", "취득가 없음 판매"),
        ("held", "평가 손익 · 보유 중"), ("recent", "최근 구매 · 아직 안 씀"),
        ("never", "미출전 · 보유 여부 모름"), ("not_recent", "최근 경기에 안 씀 · 보유 여부 모름"),
    ]
    LEDGER_COLUMNS = ["선수", "상태", "산 날", "산 강화", "산 값", "지금 강화", "오늘 시세", "평가 손익"]
    TIMELINE_COLUMNS = ["날짜", "선수", "사건", "강화", "금액",
                        f"앞 {config.TIMELINE_WINDOW}경기", f"뒤 {config.TIMELINE_WINDOW}경기"]
    TIMELINE_KINDS = {"buy": "구매", "sell": "판매", "first": "첫 출전", "last": "마지막 출전", "grade": "강화 변화"}

    def _trade_mode(self, st: dict) -> str:
        """거래 화면의 상태 — checking(키 바뀜, 로더 전) · other(내 계정이 다른 계정) · unconfirmed · unset · mine."""
        if st.get("key_fp") != store.key_fingerprint(config.API_KEY):
            return "checking"
        mine = st.get("my_ouid")
        if mine and mine != self._ouid:
            return "other"
        if not mine:
            return "unconfirmed" if st.get("my_ouid_unconfirmed") else "unset"
        return "mine"

    def _invalidate_trades(self) -> None:
        """거래를 쓰는 화면 전부 — 가계부·타임라인 · 상대 순위(내 계정 확정에 달렸다)."""
        self._invalidate("trades")
        self._invalidate("timeline")
        self._invalidate("opprank")
        self._invalidate("history")   # 닉네임 줄은 내 계정 확정에 달렸다

    @staticmethod
    def _bp(v: int | None, sign: bool = False) -> str:
        """큰 금액 — 단위 표는 ranker.format_team_value 하나(억·조)를 쓴다."""
        if v is None:
            return "-"
        head = "-" if v < 0 else ("+" if sign and v > 0 else "")
        return f"{head}{ranker.format_team_value(abs(v))} BP"

    def _timeline_for_screen(self):
        """(Timeline, 거래 상태) — 타임라인·가계부가 같이 쓴다. 거래는 내 계정으로 확정된 때만 붙인다(남의 경기에 내 거래 금지).
        1만 경기 계산이 약 0.1초라 화면 스레드에서 하되, 같은 입력이면 다시 안 한다."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                st = store.trade_state(conn)
                mode = self._trade_mode(st)
                extra = None
                if mode == "mine":
                    extra = (st.get("key_fp"), store.trade_count(conn, "buy"), store.trade_count(conn, "sell"),
                             store.trade_latest(conn))
                key = (id(self._details_all), len(self._details_all), self._ouid, mode, extra,
                       datetime.now().date(), core.filter_version())   # 109 J6 — build_timeline 은 F
                if self._timeline_cache is not None and self._timeline_cache[0] == key:
                    return self._timeline_cache[1], st
                rows = store.load_trades(conn) if mode == "mine" else None
            finally:
                conn.close()
        except sqlite3.Error:
            return None, None
        trades = core.parse_trades(rows) if rows is not None else None
        tl = core.build_timeline(self._details_all, self._ouid, trades)
        self._timeline_cache = (key, tl)
        return tl, st

    # ── 이력(57 K4) — 닉네임·포메이션이 바뀐 구간 ──
    HISTORY_COLUMNS = ["종류", "값", "기간", "경기", "잠깐 바뀜"]
    HISTORY_KINDS = {"nickname": "닉네임", "formation": "포메이션", "teamcolor": "팀컬러"}
    TC_COMBO_TIP = ("켜진 소속 팀컬러마다 성적입니다. 선발 11장의 카드 정보로 계산합니다.\n"
                    "쓴 시기가 달라서 팀컬러끼리의 차이를 팀컬러의 효과로 읽으면 안 됩니다.")

    def _build_history_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_tc_combo_note = self._note_label()
        v.addWidget(self.lb_tc_combo_note)
        self.tc_combo_list = RateRowList(fixed=True)
        self.tc_combo_list.setToolTip(self.TC_COMBO_TIP)
        v.addWidget(self.tc_combo_list)
        self.lb_history_note = self._note_label()
        v.addWidget(self.lb_history_note)
        self.tbl_history = self._make_table(self.HISTORY_COLUMNS)
        v.addWidget(self.tbl_history, 1)
        self.history_runs: list = []   # 테스트가 본다
        return w

    def _details_key(self) -> tuple:
        """누적 전체 경기 목록의 캐시 키 — id·길이에 맨 앞·뒤 경기 번호(해제된 목록 주소에 같은 길이 새 목록이 와도 안 맞게)."""
        d = self._details_all
        # 109 J6 — 끝에 거르기 판본. 이 키를 쓰는 캐시(이력·업적·저장 전체 계산·영입 전후·가계부·보상)가 한꺼번에 따라온다
        return (id(d), len(d), (d[0].get("matchId") if d else None), (d[-1].get("matchId") if d else None),
                core.filter_version())

    def _history_mine(self) -> bool:
        """닉네임 이력은 내 계정일 때만(1회차 B[중] — 남의 옛 닉네임을 이어 보이지 않게) — 거래 화면과 같은 판정(키 지문까지)."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                return self._trade_mode(store.trade_state(conn)) == "mine"
            finally:
                conn.close()
        except sqlite3.Error:
            return False

    def _render_history(self) -> None:
        mine = self._history_mine()
        kinds = ("nickname", "formation", "teamcolor") if mine else ("formation", "teamcolor")
        # 1만 2천 경기 첫 계산 약 80ms(2026-10-20 이 PC) — 같은 입력이면 다시 안 한다(타임라인 캐시 꼴)
        key = (self._details_key(), self._ouid, kinds, self._card_rev)
        if self._history_cache is None or self._history_cache[0] != key:
            details = self._details_all if self._ouid else []
            lines = core.tc_lineups(details, self._ouid)
            mat, emblems = self._tc_material({i for ids in set(lines.values()) for i in ids})
            got = core.history_runs(details, self._ouid, kinds,
                                    {"teamcolor": core.club_values(lines, mat) if mat is not None else {}})
            hit = (key, sorted(got, key=lambda r: r.start, reverse=True),
                   core.combo_rows(details, self._ouid, lines, mat) if mat is not None else None, emblems)
            # 카드 정보를 못 읽은 셈(DB 잠김)은 캐시하지 않는다 — 다음에 들어오면 다시 읽는다
            self._history_cache = hit if mat is not None else None
        else:
            hit = self._history_cache
        runs = hit[1]
        self._show_tc_combos(*hit[2:])
        self.history_runs = runs
        rows = []
        for r in runs:
            span = f"{r.start:%Y-%m-%d %H:%M} ~ {r.end:%Y-%m-%d %H:%M}"
            blip = " · ".join([f"{v} {n}경기" for v, n in r.blips] + ([f"모름 {r.unknown}판"] if r.unknown else []))
            rows.append([(self.HISTORY_KINDS[r.kind], r.kind), (r.value, r.value), (span, r.start.timestamp()),
                         (f"{r.games:,}", r.games), (blip, sum(n for _v, n in r.blips) + r.unknown)])
        self._fill(self.tbl_history, rows, enable_sort=False)
        # 78 ① — 평소 설명은 지웠고 빈 이유(경기 없음 · 닉네임 줄이 없는 까닭)만
        notes = [] if runs else ["경기가 없어 이력을 낼 수 없습니다."]
        if not mine:
            notes.append("닉네임 이력은 내 계정(API 키 주인)일 때만 보입니다")
        self._set_status(self.lb_history_note, " · ".join(notes))

    def _tc_material(self, spids) -> tuple:
        """팀컬러를 세는 재료(저장된 것만 · 요청 0) → (core.tc_material, {팀컬러 id: 엠블럼 키}). 못 읽으면 (None, {})."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                extras = store.load_card_extras(conn, spids)
                steps = store.load_step_members(conn)
                meta, _fresh = store.load_teamcolor_meta(conn)
            finally:
                conn.close()
        except sqlite3.Error:
            return None, {}
        named = [{"id": m["id"], "name": teamcolor.label(m["name"], m["emblem"])} for m in meta]
        return core.tc_material(extras, steps, named), {m["id"]: m["emblem"] for m in meta}

    TC_READ_FAIL = "카드 정보를 읽지 못했습니다. 다른 프로그램이 데이터 파일을 쓰는 중일 수 있습니다."

    def _tc_unknown_text(self, table) -> str:
        """아는 판이 0 일 때 이유. 채우기 안내는 채우는 범위(최근 CARD_BACKFILL_DAYS 일) 안에 경기가 있을 때만 — 그 밖의 경기는 켜도 안 채운다."""
        if not table.total:
            return ""
        if table.steps_only:
            return "팀컬러 단계를 아직 몰라 셀 수 없습니다."
        last = max((m.match_date for m in self._matches_all if m.match_date), default=None)
        if last is None or (datetime.now() - last).days >= config.CARD_BACKFILL_DAYS:
            return "이 경기들의 카드 정보가 없어 팀컬러를 셀 수 없습니다."
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                return f"팀컬러를 아직 모릅니다. {notice.card_empty_text(self._card_state(conn))}".strip()
            finally:
                conn.close()
        except sqlite3.Error:
            return self.TC_READ_FAIL

    def _show_tc_combos(self, table, emblems: dict) -> None:
        """113 K2 — 켜진 소속 팀컬러마다 성적(저장된 전체). 아는 판이 없으면 이유만."""
        self.tc_combos = table   # 테스트가 본다
        if table is None:
            self._set_status(self.lb_tc_combo_note, self.TC_READ_FAIL)
        elif not table.known:
            self._set_status(self.lb_tc_combo_note, self._tc_unknown_text(table))
        else:
            self._set_status(self.lb_tc_combo_note,
                             f"저장된 전체, 팀컬러를 아는 경기 {table.known:,}/{table.total:,}판"
                             + (f", 많이 쓴 {config.TC_COMBO_MAX}종만" if len(table.rows) > config.TC_COMBO_MAX else ""))
        rows = []
        for r in (table.rows if table is not None else [])[:config.TC_COMBO_MAX]:
            span = f"{r.first:%Y-%m-%d} ~ {r.last:%Y-%m-%d}" if r.first and r.last else ""
            emb = emblems.get(r.ids[0], "") if r.ids else ""
            rows.append(self._rate_row(r.label, r.win, r.draw, r.lose, r.mixed, None, r.games, sub=span, key=r.ids,
                                       icon=("emblem", emb) if emb else (), tip=self.TC_COMBO_TIP))
        self.tc_combo_list.setVisible(bool(rows))
        self.tc_combo_list.set_rows(rows)
        self._start_list_icons(self.tc_combo_list)

    # ── 88 내 기록(업적) — [흐름 › 내 기록] · 경기 카드 태그 · 대시보드 칩이 같은 캐시를 읽는다 ──
    RECORD_COLUMNS = ["기록", "횟수", "처음", "마지막", "마지막 기록"]
    RECORD_PEAK_TIP = "점수 기록(검색·따라가기 때 적은 점) 기준입니다. 대시보드 시즌 최고점은 랭킹 수집 값과 높은 쪽이라 다를 수 있습니다."

    def _records_seasons(self) -> tuple[datetime | None, bool]:
        """지금 시즌 시작과 아는가 — 대시보드 머리 줄과 같은 season_span(2회차 [중] — 머리 줄은 보이는데 업적만 숨지 않게)."""
        data = self._elo.get(self._ouid) if self._ouid else None
        return season_span(self._rank_seasons, data.snap_season_start if data else None, datetime.now())

    def _records(self) -> list:
        """저장 전체 업적(시각 순) — 키 = 계정 · 저장 목록 · 점수 묶음 id · 시즌표 id(2회차 [상] — 같은 길이 새 점수도 다시 센다).
        1만 4천 경기 첫 계산 약 160~200ms(2026-11-09 이 PC) — 작업 스레드 없이 같은 입력이면 다시 안 한다."""
        if not self._ouid:
            return []
        data = self._elo.get(self._ouid)
        key = (self._ouid, self._details_key(), id(data), id(self._rank_seasons))
        if self._records_cache is None or self._records_cache[0] != key:
            start, known = self._records_seasons()
            got = core.record_achievements(self._details_all, self._ouid, seasons=self._rank_seasons,
                                           current_start=start, current_known=known,
                                           elo_rows=data.rows if data else [])
            self._records_cache = (key, got)
        return self._records_cache[1]

    def _records_known(self) -> bool:
        """②③ 줄을 보일까 — 끝난 시즌표가 있거나 지금 시즌을 알 때."""
        return bool(self._rank_seasons) or self._records_seasons()[1]

    def _saved_calc(self, name: str, fn):
        """저장 전체에서 세는 작은 계산(88 F4·Q2) — 같은 계정·같은 저장 목록이면 다시 안 센다."""
        key = (self._ouid, self._details_key())
        hit = self._fun_cache.get(name)
        if hit is None or hit[0] != key:
            hit = self._fun_cache[name] = (key, fn())
        return hit[1]

    def _rival(self):
        """F4 라이벌 — 저장 전체(시즌 필터·[전적] 필터 무관)."""
        return self._saved_calc("rival", lambda: core.rival(self._matches_all)) if self._ouid else None

    def _day_player(self):
        """Q2 오늘의 선수 — (DayPlayer, 이름) · 오늘 경기가 없으면 마지막으로 경기한 날(U4)."""
        if not self._ouid:
            return None
        details = self._details_all
        dp = self._saved_calc("day_player", lambda: core.latest_day_player(details, self._ouid))
        return (dp, self._names.get(dp.sp_id, str(dp.sp_id))) if dp is not None else None

    def _build_records_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_records_note = self._note_label()
        v.addWidget(self.lb_records_note)
        self.tbl_records = self._make_table(self.RECORD_COLUMNS)
        self.tbl_records.itemActivated.connect(self._on_record_double_clicked)
        v.addWidget(self.tbl_records, 1)
        self.record_rows: list = []   # 표 줄 순서 그대로(정렬 없음) — 더블클릭·테스트가 읽는다
        return w

    def _record_note(self, a) -> str:
        if a is None:
            return ""
        if a.key == "hattrick" and a.sp_id is not None:
            return f"{self._names.get(a.sp_id, str(a.sp_id))} {a.note}"
        return a.note

    def _render_records(self) -> None:
        achs = self._records()
        self.record_rows = core.record_summary(achs, seasons_known=self._records_known())
        last_of = {}
        for a in achs:
            last_of[a.key] = a
        rows = []
        for r in self.record_rows:
            rows.append([(r.title, r.title), (f"{r.count:,}", r.count),
                         (f"{r.first:%Y-%m-%d}" if r.first else "—", r.first.timestamp() if r.first else 0),
                         (f"{r.last:%Y-%m-%d %H:%M}" if r.last else "—", r.last.timestamp() if r.last else 0),
                         (self._record_note(last_of.get(r.key)), r.count)])
        self._fill(self.tbl_records, rows, enable_sort=False)
        for i, r in enumerate(self.record_rows):
            item = self.tbl_records.item(i, 0)
            if item is not None:
                item.setToolTip(self.RECORD_PEAK_TIP if r.key == "peak" else
                                ("누르면 마지막 경기를 엽니다" if r.last_match_id else ""))
        ms = self._matches_all   # 최신순 — 맨 끝이 저장 시작
        first = min((m.match_date for m in ms if m.match_date is not None), default=None)
        self._set_status(self.lb_records_note, (f"저장한 {len(ms):,}경기 기준" + (f" ({first:%Y-%m-%d}부터)" if first else ""))
                         if ms else "경기가 없어 기록을 낼 수 없습니다.")

    def _on_record_double_clicked(self, item) -> None:
        row = item.row() if item is not None else -1
        if not 0 <= row < len(self.record_rows):
            return
        self._open_saved_match(self.record_rows[row].last_match_id)

    def _open_saved_match(self, match_id: str | None) -> None:
        """업적 경기 → 상세 창. 저장 전체(_details_all)에서 찾는다 — 시즌 필터에 갇히지 않게(1회차 [중])."""
        if not match_id:
            return
        detail = next((d for d in self._details_all if d.get("matchId") == match_id), None)
        if detail is not None:
            self._show_match_detail(detail, tab="요약")

    # ── 스쿼드 타임라인 ──
    # [스쿼드·이적 › 영입 전후](82) — 기록이지 효과가 아니다. 선수 한 명을 바꾼 시점의 차이는 우연과 구분이 안 됐다(ROADMAP "## 82단계")
    ARRIVAL_COLUMNS = ["첫 선발", "선수", "자리", "앞 선수", "판수(앞/뒤)", "승률", "경기당 득실", "같이 바뀜", "득실 차이"]
    MOVE_COLUMNS = ["바뀐 날", "선수", "자리", "판수(앞/뒤)", "승률", "경기당 득실", "같이 바뀜", "득실 차이"]
    FORMATION_COLUMNS = ["바뀐 날", "포메이션", "판수(앞/뒤)", "승률", "경기당 득실", "같이 바뀜", "득실 차이"]
    ARRIVAL_VIEWS = ("새로 쓴 선수", "자리를 옮긴 선수", "포메이션을 바꾼 전후")   # 97 X2 — 세 번째
    ARRIVAL_DIFF_TIP = ("경기당 득실차의 앞뒤 차이가 표준오차의 {z:g}배를 넘으면 '범위 밖'입니다. 승률보다 덜 흔들리는 득실차로 판단합니다. "
                        "범위 밖이어도 우연일 수 있고, 이 선수 덕분이라는 뜻도 아닙니다. 같이 바뀐 선수, 시즌, 상대 수준이 함께 달라지기 때문입니다.")
    ARRIVAL_TOGETHER_TIP = "같은 판에 함께 새로 든 선수 수입니다. {n}명 이상이면 스쿼드 교체로 표시합니다."
    ARRIVAL_EMPTY = "앞뒤를 {n}판씩 견줄 수 있는 선수가 아직 없습니다."
    FORMATION_TOGETHER_TIP = "새 포메이션으로 처음 뛴 판의 선발 중 직전 {n}판에 없던 선수 수입니다. 포메이션을 바꾸면 선수도 같이 바뀌는 일이 많습니다."
    FORMATION_EMPTY = "앞뒤를 {n}판씩 견줄 수 있는 포메이션 변경이 아직 없습니다. 바꾼 뒤 그 포메이션으로 {n}판 이상 뛰어야 줄이 생깁니다."
    ARRIVAL_DIFF_IN, ARRIVAL_DIFF_OUT = "우연 범위 안", "범위 밖"

    def _build_arrivals_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.seg_arrivals = Segmented(list(self.ARRIVAL_VIEWS))   # 한 표씩 — 둘을 쌓으면 1280×720 에서 첫 표가 5줄이었다
        self.seg_arrivals.changed.connect(self._on_arrival_view)
        top = QHBoxLayout()
        top.addWidget(self.seg_arrivals)
        top.addStretch(1)
        v.addLayout(top)
        self.lb_arrivals_note = self._note_label()
        v.addWidget(self.lb_arrivals_note)
        self.tbl_arrivals = self._make_table(self.ARRIVAL_COLUMNS, icons={1: "season", 3: "season"})
        v.addWidget(self.tbl_arrivals, 1)
        self.tbl_moves = self._make_table(self.MOVE_COLUMNS, icons={1: "season"})
        v.addWidget(self.tbl_moves, 1)
        self.tbl_formations = self._make_table(self.FORMATION_COLUMNS)
        v.addWidget(self.tbl_formations, 1)
        self._on_arrival_view(0)
        tips = {"득실 차이": self.ARRIVAL_DIFF_TIP.format(z=config.ARRIVAL_Z),
                "같이 바뀜": self.ARRIVAL_TOGETHER_TIP.format(n=config.ARRIVAL_SQUAD_SWAP)}
        for tbl, cols in ((self.tbl_arrivals, self.ARRIVAL_COLUMNS), (self.tbl_moves, self.MOVE_COLUMNS)):
            for name, tip in tips.items():
                tbl.horizontalHeaderItem(cols.index(name)).setToolTip(tip)
        fcols = self.FORMATION_COLUMNS
        self.tbl_formations.horizontalHeaderItem(fcols.index("득실 차이")).setToolTip(tips["득실 차이"])
        self.tbl_formations.horizontalHeaderItem(fcols.index("같이 바뀜")).setToolTip(
            self.FORMATION_TOGETHER_TIP.format(n=config.ARRIVAL_RECENT))
        self._arrivals_cache = None
        self._fmchange_cache = None
        return w

    def _on_arrival_view(self, i: int) -> None:
        self.tbl_arrivals.setVisible(i == 0)
        self.tbl_moves.setVisible(i == 1)
        self.tbl_formations.setVisible(i == 2)
        self._show_arrival_note()

    def _show_arrival_note(self) -> None:
        """빈 이유는 보이는 칩 기준 — 이동만 없을 때 그 칩이 이유 없이 비지 않게."""
        view = self.seg_arrivals.current()
        if view == 2:
            frep = self._fmchange_cache[1] if getattr(self, "_fmchange_cache", None) else None
            self._set_status(self.lb_arrivals_note, "" if frep is None or frep.rows
                             else self.FORMATION_EMPTY.format(n=config.X2_MIN_GAMES))
            return
        rep = self._arrivals_cache[1] if getattr(self, "_arrivals_cache", None) else None
        rows = (rep.moves if view == 1 else rep.arrivals) if rep is not None else [1]
        self._set_status(self.lb_arrivals_note, "" if rows else self.ARRIVAL_EMPTY.format(n=config.ARRIVAL_MIN_GAMES))

    def _arrival_cells(self, row) -> list:
        """판수 · 승률 · 득실 — 두 표가 같이 쓴다. 정렬 값은 앞뒤 차이."""
        b, a = row.before, row.after
        rate = lambda w: win_rate_text(w.win, w.draw, w.lose, w.mixed, short=True)   # noqa: E731
        gd = lambda w: (w.gf - w.ga) / w.games   # noqa: E731
        return [(f"{b.games:,} / {a.games:,}", a.games),
                (f"{rate(b)} → {rate(a)}", a.win_rate - b.win_rate),
                (f"{gd(b):+.2f} → {gd(a):+.2f}", gd(a) - gd(b))]

    def _arrival_diff(self, tbl: FitTableWidget, rows: list, col: int) -> None:
        """차이 칸 — 범위 밖만 굵게. 좋음/나쁨 색은 안 쓴다(방향은 옆 칸에 있고, 좋고 나쁨의 판정이 아니다)."""
        for r, row in enumerate(rows):
            item = tbl.item(r, col)
            if item is None:
                continue
            item.setToolTip(self.ARRIVAL_DIFF_TIP.format(z=config.ARRIVAL_Z))
            f = item.font()
            f.setBold(row.outside)
            item.setFont(f)
            item.setForeground(QColor(T.TEXT if row.outside else T.TEXT_DIM))

    def _render_arrivals(self) -> None:
        key = (self._details_key(), self._ouid)
        if self._arrivals_cache is None or self._arrivals_cache[0] != key:
            self._arrivals_cache = (key, core.arrival_report(self._details_all, self._ouid))
        rep = self._arrivals_cache[1]
        self.arrival_report = rep   # 테스트가 본다
        if self._fmchange_cache is None or self._fmchange_cache[0] != key:
            self._fmchange_cache = (key, core.formation_report(self._details_all, self._ouid))
        self.formation_report = self._fmchange_cache[1]   # 테스트가 본다
        self._show_arrival_note()
        name = lambda sp: IconCell(self._names.get(sp, str(sp)), None, core.season_id_of(sp))   # noqa: E731
        pos = lambda p: self._positions.get(p, str(p))   # noqa: E731
        diff = lambda r: self.ARRIVAL_DIFF_OUT if r.outside else self.ARRIVAL_DIFF_IN   # noqa: E731
        rows = []
        for r in rep.arrivals:
            together = f"{r.together}명" + (" · 스쿼드 교체" if r.squad_swap else "")
            rows.append([(f"{r.at:%y-%m-%d}", r.at.timestamp()), name(r.sp_id), pos(r.pos),
                         name(r.prev_sp) if r.prev_sp is not None else "—", *self._arrival_cells(r),
                         (together, r.together), diff(r)])
        self._fill(self.tbl_arrivals, rows, enable_sort=False)   # 차이 칸을 채운 순서대로 꾸민 뒤 정렬을 켠다(PyQt 1)
        self._arrival_diff(self.tbl_arrivals, rep.arrivals, self.ARRIVAL_COLUMNS.index("득실 차이"))
        together_col = self.ARRIVAL_COLUMNS.index("같이 바뀜")
        for i, r in enumerate(rep.arrivals):
            self.tbl_arrivals.item(i, together_col).setToolTip(f"앞뒤 기간 양끝의 선발을 견주면 다른 선수 {r.window_changed}명")
        self.tbl_arrivals.setSortingEnabled(True)
        rows = [[(f"{r.at:%y-%m-%d}", r.at.timestamp()), name(r.sp_id), f"{pos(r.from_pos)} → {pos(r.to_pos)}",
                 *self._arrival_cells(r), (f"{r.together}명", r.together), diff(r)] for r in rep.moves]
        self._fill(self.tbl_moves, rows, enable_sort=False)
        self._arrival_diff(self.tbl_moves, rep.moves, self.MOVE_COLUMNS.index("득실 차이"))
        self.tbl_moves.setSortingEnabled(True)
        frows = self.formation_report.rows
        rows = [[(f"{r.at:%y-%m-%d}", r.at.timestamp()), f"{r.from_form} → {r.to_form}", *self._arrival_cells(r),
                 (f"{r.together}명", r.together), diff(r)] for r in frows]
        self._fill(self.tbl_formations, rows, enable_sort=False)
        self._arrival_diff(self.tbl_formations, frows, self.FORMATION_COLUMNS.index("득실 차이"))
        self.tbl_formations.setSortingEnabled(True)

    # ── 선발 11장 시세 변화(68 C5) — [가계부] 아래 절 ──
    VALUE_CHANGE_TIP = ("고른 두 날의 선발 11장(그날 마지막 경기) 시세를 견줍니다. 넥슨 구단가치와 다릅니다. 구단가치는 보유 카드 전체, "
                        "여기는 선발 11장만입니다.\n가격 효과 = 두 날 다 쓴 카드의 시세 변화 · 보강 효과 = 새로 쓴 카드 − 뺀 카드"
                        "(강화만 올린 것도 보강) · 시세를 모르는 카드는 셈에서 빼고 장수만 적습니다.\n"
                        "그래프는 날마다 그날 쓰던 선발 11장의 시세 합입니다. 11장의 시세를 다 아는 날만 그립니다.")
    VALUE_CHANGE_ROWS = (("total", "선발 11장 변화"), ("price", "가격 효과"), ("squad", "보강 효과"), ("unknown", "시세 모름"))

    def _build_value_change_card(self) -> QWidget:
        card = Card("선발 11장 시세 변화")
        card.setToolTip(self.VALUE_CHANGE_TIP)
        top = QHBoxLayout()
        self.cb_value_from, self.cb_value_to = NoScrollComboBox(), NoScrollComboBox()
        top.addWidget(self.cb_value_from)
        top.addWidget(QLabel("→"))
        top.addWidget(self.cb_value_to)
        top.addStretch(1)
        for cb in (self.cb_value_from, self.cb_value_to):
            cb.currentIndexChanged.connect(lambda _i: self._redraw_value_change())
        self.lb_value_series = self._note_label()
        card.body.addWidget(self.lb_value_series)
        self.chart_value_series = charts.AreaTrendChart()   # 113 M3
        card.body.addWidget(self.chart_value_series)
        card.body.addLayout(top)
        self.lb_value_note = self._note_label()
        card.body.addWidget(self.lb_value_note)
        grid = QGridLayout()
        self.lb_value = {}
        for r, (key, name) in enumerate(self.VALUE_CHANGE_ROWS):
            a = QLabel(name)
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            b = QLabel("-")
            b.setTextFormat(Qt.TextFormat.RichText)
            grid.addWidget(a, r, 0)
            grid.addWidget(b, r, 1)
            self.lb_value[key] = b
        grid.setColumnStretch(1, 1)
        self.box_value = QWidget()
        self.box_value.setLayout(grid)
        card.body.addWidget(self.box_value)
        self.value_card = card
        self._value_input = None   # (날마다 선발, 시세) — 날짜를 바꾸면 요청·DB 없이 다시 센다
        return card

    def _signed_bp(self, v: int) -> str:
        """오름 초록 · 내림 빨강(사용자 11-06 — 긍정 초록·부정 빨강)."""
        text = self._bp(v, sign=True)
        color = T.GOOD if v > 0 else T.BAD if v < 0 else T.TEXT
        return f'<span style="color:{color}; font-weight:bold;">{text}</span>'

    def _render_value_change(self, st: dict | None) -> None:
        mine = (st or {}).get("my_ouid")
        self.value_card.setVisible(not mine or mine == self._ouid)   # 남의 계정을 볼 때는 숨긴다(내 시세만 모은다)
        self._value_input = None
        today = datetime.now().date()
        if not mine:
            return self._value_empty(notice.card_empty_text("mine_unset"))
        if mine != self._ouid:
            return
        squads = core.squads_by_day(self._details_all, mine)
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                rows = store.card_price_rows(conn, 1, set().union(*squads.values()))
                state = self._card_state(conn)
            finally:
                conn.close()
        except sqlite3.Error:
            return self._value_empty("시세 기록을 읽지 못했습니다. 다른 프로그램이 데이터 파일을 쓰는 중일 수 있습니다.")
        prices: dict[tuple[int, int], dict[str, int | None]] = {}
        for spid, grade, day, price in rows:
            prices.setdefault((spid, grade), {})[day] = price
        days = core.price_days(prices)
        if len(days) < 2:
            if not isinstance(state, tuple) and not (state == "first_round" and days):   # 관측이 있으면 "모으는 중"이 먼저(N5)
                return self._value_empty(notice.card_empty_text(state))
            return self._value_empty(notice.card_empty_text(("collecting_days", len(days), 2)))
        self._value_input = (squads, prices)
        self._draw_value_series(core.value_series(squads, prices))
        keep = (self.cb_value_from.currentData(), self.cb_value_to.currentData())
        for cb in (self.cb_value_from, self.cb_value_to):
            cb.blockSignals(True)
            cb.clear()
            for d in reversed(days):
                cb.addItem(f"{d:%m-%d}", d)
        want_from = keep[0] if keep[0] in days else max([d for d in days
                                                         if d <= days[-1] - timedelta(days=config.C5_DEFAULT_GAP_DAYS)]
                                                        or [days[0]])
        want_to = keep[1] if keep[1] in days else days[-1]
        self.cb_value_from.setCurrentIndex(combo_index(self.cb_value_from, want_from))
        self.cb_value_to.setCurrentIndex(combo_index(self.cb_value_to, want_to))
        for cb in (self.cb_value_from, self.cb_value_to):
            cb.blockSignals(False)
        self._redraw_value_change()

    def _draw_value_series(self, vs) -> None:
        """113 M3 — 점이 둘 이상일 때만 선. 못 그리면 까닭 한 줄(시세를 모르는 카드 때문이면 그 말, 아니면 모으는 중)."""
        self.value_series = vs   # 테스트가 본다
        pts = vs.days
        self.chart_value_series.setVisible(len(pts) >= 2)
        if len(pts) < 2:
            self.chart_value_series.set_data([])
            self._set_status(self.lb_value_series,
                             f"시세를 모르는 카드가 있어 {vs.skipped:,}일을 뺐습니다." if vs.skipped
                             else notice.card_empty_text(("collecting_days", len(pts), 2)))
            return
        self._set_status(self.lb_value_series, "")
        vals = [v / 1e8 for _d, v in pts]   # 억 단위 — 축 글자가 원 단위면 13자리
        axis = charts.Axis.fit(vals, "{:,.0f}억", "시세 합")
        axis = replace(axis, fmt=f"{{:,.{max(1, _step_decimals(axis.ticks[1] - axis.ticks[0]))}f}}억")
        self.chart_value_series.set_data([(f"{d:%m/%d}", x, None) for (d, _v), x in zip(pts, vals)], axis=axis, avg=False,
                                         x_dates=[d for d, _v in pts], color=T.CHART_VALUE, headline=won_text(pts[-1][1]))

    def _value_empty(self, text: str) -> None:
        self._set_status(self.lb_value_series, "")
        self.chart_value_series.setVisible(False)
        self._set_status(self.lb_value_note, text)
        self.box_value.setVisible(False)
        for cb in (self.cb_value_from, self.cb_value_to):
            cb.setVisible(False)
        self.value_breakdown = None   # 테스트가 본다

    def _redraw_value_change(self) -> None:
        if self._value_input is None:
            return
        d1, d2 = self.cb_value_from.currentData(), self.cb_value_to.currentData()
        if d1 is None or d2 is None:
            return
        if d1 > d2:
            d1, d2 = d2, d1
        squads, prices = self._value_input
        vb = core.value_breakdown(squads, prices, d1, d2)
        self.value_breakdown = vb
        for cb in (self.cb_value_from, self.cb_value_to):
            cb.setVisible(True)
        if vb.game1 is None or vb.game2 is None:
            self._value_empty_keep_dates("고른 날까지 선발 기록이 없습니다.")
            return
        self._set_status(self.lb_value_note, "")
        self.box_value.setVisible(True)
        L = self.lb_value
        L["total"].setText(f"{self._signed_bp(vb.total)} · {self._bp(vb.v1)} → {self._bp(vb.v2)}")
        L["price"].setText(self._signed_bp(vb.price) + f" · 그대로 쓴 {vb.kept}장")
        L["squad"].setText(self._signed_bp(vb.squad) + f" · 새로 {vb.added}장 · 뺀 {vb.removed}장")
        L["unknown"].setText(f"{vb.unknown}장" if vb.unknown else "없음")

    def _value_empty_keep_dates(self, text: str) -> None:
        self._set_status(self.lb_value_note, text)
        self.box_value.setVisible(False)

    # ── 주간 시세 변화(68 C6) — [스쿼드·이적] 탭 ──
    PRICE_WEEK_VIEWS = ("많이 오른 카드", "많이 내린 카드")
    PRICE_WEEK_COLUMNS = ["선수", "강화", "직전 시세", "지금 시세", "변화", "날"]
    PRICE_WEEK_TIP = ("날마다 그날 시세를 읽은 표본 카드가 직전 관측({lo}~{hi}일 전)보다 몇 % 변했는지의 중앙값입니다. "
                      "날마다 다른 카드라 막대를 이어 누적으로 읽으면 안 됩니다.\n표본은 최근 내 경기·상대에 많이 나온 카드라 "
                      "지금 많이 쓰이는 카드 쪽으로 치우칠 수 있습니다.")

    def _build_price_week_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_price_week_note = self._note_label()
        v.addWidget(self.lb_price_week_note)
        self.chart_price_week = charts.SignedBarChart("시세 관측 없음")
        self.chart_price_week.setToolTip(self.PRICE_WEEK_TIP.format(lo=config.C6_GAP_MIN, hi=config.C6_GAP_MAX))
        v.addWidget(self.chart_price_week)
        self.seg_price_week = Segmented(list(self.PRICE_WEEK_VIEWS))
        self.seg_price_week.changed.connect(lambda _i: self._fill_price_moves())
        top = QHBoxLayout()
        top.addWidget(self.seg_price_week)
        top.addStretch(1)
        v.addLayout(top)
        self.tbl_price_week = self._make_table(self.PRICE_WEEK_COLUMNS, icons={0: "season"})
        self._grade_badges("_fill_price_moves")
        v.addWidget(self.tbl_price_week, 1)
        self.price_index = None   # 테스트가 본다
        return w

    def _render_price_week(self) -> None:
        today = datetime.now().date()
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                rows = store.card_price_rows(conn, 2)
                state = self._card_state(conn)
            finally:
                conn.close()
        except sqlite3.Error:
            self._set_status(self.lb_price_week_note, "시세 기록을 읽지 못했습니다. 다른 프로그램이 데이터 파일을 쓰는 중일 수 있습니다.")
            self.price_index = None
            self.chart_price_week.set_data([], [])
            self._fill(self.tbl_price_week, [])
            return
        idx = core.price_index(rows, today)
        self.price_index = idx
        if idx.ready:
            self._set_status(self.lb_price_week_note, "")
        elif isinstance(state, tuple) or (state == "first_round" and rows):
            self._set_status(self.lb_price_week_note, notice.card_empty_text(
                ("collecting", idx.recent, config.C6_MIN_CARDS, idx.wait_days)))
        else:
            self._set_status(self.lb_price_week_note, notice.card_empty_text(state))
        shown = idx.days if idx.ready else []
        self.chart_price_week.set_data([f"{d:%m-%d}" for d, _m, _n in shown], [m for _d, m, _n in shown],
                                       [f"{d:%m-%d} · 중앙값 {m:+.1f}% · {n:,}장" for d, m, n in shown])
        self._fill_price_moves()

    def _fill_price_moves(self) -> None:
        idx = self.price_index
        moves = [] if idx is None or not idx.ready else (idx.up if self.seg_price_week.current() == 0 else idx.down)
        rows = [[IconCell(self._names.get(m.spid, str(m.spid)), None, core.season_id_of(m.spid)),
                 (str(m.grade), m.grade), (self._bp(m.before), m.before), (self._bp(m.after), m.after),
                 (f"{m.pct:+.1f}%", m.pct), (f"{m.day:%m-%d}", m.day.toordinal())] for m in moves]
        self._fill(self.tbl_price_week, rows, enable_sort=False)
        col = self.PRICE_WEEK_COLUMNS.index("변화")
        for r, m in enumerate(moves):
            self.tbl_price_week.item(r, col).setForeground(QColor(T.GOOD if m.pct > 0 else T.BAD))
        self.tbl_price_week.setSortingEnabled(True)

    def _build_timeline_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_timeline_note = self._note_label()
        v.addWidget(self.lb_timeline_note)
        self.tbl_timeline = self._make_table(self.TIMELINE_COLUMNS, icons={1: "season"})
        self._grade_badges("_render_timeline")
        v.addWidget(self.tbl_timeline, 1)
        return w

    @staticmethod
    def _window_cell(w) -> tuple[str, float]:
        if not w.games:
            return "-", -1.0
        text = f"{win_rate_text(w.win, w.draw, w.lose, w.mixed, digits=0, short=True)} · 득실 {w.gf - w.ga:+d}"
        if w.weak:
            text += f" · {sample_text(w.rated, w.mixed)}"
        return text, w.win_rate

    def _render_timeline(self) -> None:
        tl, _st = self._timeline_for_screen()
        if tl is None:
            self._set_status(self.lb_timeline_note, "거래 기록을 읽지 못했습니다. 다른 프로그램이 데이터 파일을 쓰는 중일 수 있습니다.")
            self._fill(self.tbl_timeline, [])
            return
        # 78 ① — 평소 설명은 지웠고 빠진 것의 이유(거래가 안 붙음 · 줄을 잘랐음)만
        notes = [] if tl.has_trades else ["거래 기록은 내 계정에서만 붙음(지금은 출전 기록만)"]
        events = tl.events[:config.TIMELINE_MAX_ROWS]
        if len(tl.events) > len(events):
            notes.append(f"최근 {len(events):,}건만 (전체 {len(tl.events):,}건)")
        self._set_status(self.lb_timeline_note, " · ".join(notes))
        rows = []
        for e in events:
            kind = self.TIMELINE_KINDS.get(e.kind, e.kind)
            if e.estimated:
                kind += " (추정)"
            if e.grade_from is not None:
                grade = (f"{e.grade_from} → {e.grade_to}", e.grade_to)
            else:
                grade = (str(e.grade_to) if e.grade_to is not None else "-", e.grade_to or 0)
            rows.append([(e.date.strftime("%Y-%m-%d %H:%M"), e.date.timestamp()),
                         IconCell(self._names.get(e.spid, str(e.spid)), None, core.season_id_of(e.spid)), kind, grade,
                         (self._bp(e.value), e.value or 0), self._window_cell(e.before), self._window_cell(e.after)])
        self._fill(self.tbl_timeline, rows, enable_sort=False)
        min_n = config.TIMELINE_MIN_GAMES
        for r, e in enumerate(events):
            for c, w in ((5, e.before), (6, e.after)):
                item = self.tbl_timeline.item(r, c)
                if item is None or not w.games:
                    continue
                item.setToolTip(f"{w.games}경기 {w.win}승 {w.draw}무 {w.lose}패 · 득점 {w.gf} 실점 {w.ga}"
                                f"\n{win_rate_text(w.win, w.draw, w.lose, w.mixed)}"
                                + (f"\n{sample_note(w.rated, min_n, w.mixed)}" if w.weak else ""))
                if w.weak:  # 표본 흐림 규칙(1.2.1) — 색 + "표본 N"
                    item.setForeground(QColor(T.TEXT_DIM))
                    item.setData(Qt.ItemDataRole.UserRole + 1, True)
        self.tbl_timeline.setSortingEnabled(True)

    # ── 가계부 ──
    @staticmethod
    def _valued_text(v, label_cost: str = "산 값") -> str:
        """평가 묶음 한 줄 — 일부만 시세가 있으면 '보유 N장 중 M장 평가'(부분합을 전체처럼 보이지 않게)."""
        if not v.count:
            return "없음"
        head = f"{v.count}장 · {label_cost} {MainWindow._bp(v.cost)}"
        if v.gain is None:
            return head + " · 시세 없음"
        part = f" · {v.count}장 중 {v.priced}장 평가" if v.priced < v.count else ""
        return f"{head}{part} · 평가 {MainWindow._bp(v.gain, sign=True)}"

    def _render_ledger(self, st: dict) -> None:
        self._render_value_change(st)   # 거래가 없어도 그린다 — 내 계정 선발만 쓴다
        tl, st2 = self._timeline_for_screen()
        if tl is None or not tl.has_trades:
            self.box_ledger.setVisible(False)
            return
        self.box_ledger.setVisible(True)
        complete = tradecollect.is_complete(st2 or st)
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                prices = store.load_card_prices(conn, [h.trade.spid for h in tl.holdings])
            finally:
                conn.close()
        except sqlite3.Error:
            prices = {}
        selected = self.cb_season.currentData()
        scope = None if selected is None else (lambda d: self._in_selected_season(d, selected))
        lg = core.ledger(tl, prices, in_scope=scope, complete=complete)
        L = self.lb_ledger
        L["spent"].setText(f"{self._bp(lg.spent)} (구매 {lg.spent_n:,}건)")
        L["income"].setText(f"{self._bp(lg.income)} (판매 {lg.income_n:,}건)")
        L["net"].setText(self._bp(lg.net, sign=True))
        if lg.realized is None:
            L["realized"].setText("거래 기록을 받는 중입니다. 옛 거래를 다 받으면 나옵니다.")
            L["no_cost"].setText("거래 기록을 받는 중")
        else:
            L["realized"].setText(f"{self._bp(lg.realized, sign=True)} (짝 맞은 판매 {lg.realized_n:,}건)")
            L["no_cost"].setText(f"{self._bp(lg.no_cost)} ({lg.no_cost_n:,}건 · 팩·보상·기록 전 구매)")
        running = self._price_loader is not None and self._price_loader.isRunning()
        held = self._valued_text(lg.held)
        if lg.held.count and lg.held.priced < lg.held.count:
            if not config.WEB_DATA:
                held += " · 시세 없음(홈페이지 데이터 꺼짐)"
            elif running:
                held += " · 시세 읽는 중…"
        L["held"].setText(held)
        L["recent"].setText(self._valued_text(lg.recent) + " (합계에 안 넣음)")
        for key, status in (("never", core.NEVER_PLAYED), ("not_recent", core.NOT_RECENT)):
            n, cost = lg.unknown.get(status, (0, 0))
            L[key].setText(f"{n:,}장 · 산 값 {self._bp(cost)} (평가 안 함)" if n else "없음")
        rows = []
        for group, status in ((lg.held, "보유 중"), (lg.recent, "최근 구매")):
            for h, price in group.rows:
                t = h.trade
                now_grade = h.cur_grade if h.cur_grade is not None else t.grade
                gain = None if price is None or t.value is None else price - t.value
                rows.append([IconCell(self._names.get(t.spid, str(t.spid)), None, core.season_id_of(t.spid)), status,
                             (t.date.strftime("%Y-%m-%d"), t.date.timestamp()), (str(t.grade or "-"), t.grade or 0),
                             (self._bp(t.value), t.value or 0), (str(now_grade or "-"), now_grade or 0),
                             (self._bp(price), price or 0), (self._bp(gain, sign=True), gain or 0)])
        self._fill(self.tbl_ledger, rows)
        self._maybe_start_prices(tl)

    def _maybe_start_prices(self, tl) -> None:
        """가계부를 그릴 때 하루 한 번 — 보유·최근 구매 카드 시세(동의 4 + 웹 데이터 뒤). 거래 받기가 돌면 그 끝(다시 그림) 뒤로."""
        if not config.price_auto_allowed() or self._quitting:
            return
        if any(t is not None and t.isRunning() for t in (self._price_loader, self._trade_loader)):
            return
        today = datetime.now().date().isoformat()
        targets = core.price_targets(tl)
        if self._price_tried_on == today or not targets:
            return
        self._price_tried_on = today
        ld = PriceLoader(targets)
        ld.finished.connect(lambda: self._invalidate("trades"))
        self._price_loader = ld
        ld.start()

    def _trade_snapshot(self) -> dict | None:
        """거래 화면이 그릴 상태 — 작은 표 몇 줄이라 화면 스레드에서 읽는다(거래 본문은 힌트용 (카드, 강화)만)."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                st = store.trade_state(conn)
                ids = [o for o in (st.get("my_ouid"), st.get("my_ouid_unconfirmed")) if o]
                return {
                    "state": st,
                    "counts": {k: store.trade_count(conn, k) for k in tradecollect.TRADE_KINDS},
                    "latest": store.trade_latest(conn),
                    "names": {o: store.account_nickname(conn, o) or o[:8] for o in ids},
                    "bought": store.bought_cards(conn) if tradecollect.is_complete(st) else None,
                }
            finally:
                conn.close()
        except sqlite3.Error:
            return None

    def _render_trades(self) -> None:
        snap = self._trade_snapshot()
        buttons = {"mine": False, "yes": False, "change": False}
        hint = status = ""
        if snap is None:
            banner = "거래 기록을 읽지 못했습니다. 다른 프로그램이 데이터 파일을 쓰는 중일 수 있습니다."
        else:
            st, names = snap["state"], snap["names"]
            mine, unconf = st.get("my_ouid"), st.get("my_ouid_unconfirmed")
            running = self._trade_loader is not None and self._trade_loader.isRunning()
            mode = self._trade_mode(st)
            if mode == "checking":
                # 로더가 아직 새 키를 못 봤다 — 옛 주인 거래를 새 주인 것으로 읽지 않게 아무것도 안 붙인다
                banner = "API 키 확인 중입니다. 거래 기록을 이 키 주인 것으로 다시 맞추고 있습니다."
            elif mode == "other":
                banner = f"거래 기록은 내 계정({names.get(mine)})에서만 볼 수 있습니다."
                buttons["change"] = True
            else:
                if mode == "unconfirmed":
                    banner = f"API 키가 바뀌었습니다. 내 계정이 {names.get(unconf)} 맞나요?"
                    buttons["yes"] = buttons["change"] = True
                    hint = self._trade_hint_text(snap["bought"], unconf, again=True)
                elif mode == "unset":
                    banner = (f"거래 기록은 API 키 주인 계정 것만 나옵니다. 이 계정({self._nick})이 내 계정인가요?")
                    buttons["mine"] = True
                    hint = self._trade_hint_text(snap["bought"], self._ouid, again=False)
                else:
                    banner = f"내 계정: {names.get(mine)}"
                    buttons["change"] = True
                status = self._trade_status_text(snap, running)
        self.lb_trade_banner.setText(banner)
        self.btn_trade_mine.setVisible(buttons["mine"])
        self.btn_trade_yes.setVisible(buttons["yes"])
        self.btn_trade_change.setVisible(buttons["change"])
        self.lb_trade_hint.setText(hint)
        self.lb_trade_hint.setVisible(bool(hint))
        self.lb_trade_status.setText(status)
        self.lb_trade_status.setVisible(bool(status))
        if snap is not None:
            self._render_ledger(snap["state"])  # 내 계정이 아니면 그 안에서 숨긴다(거래를 붙이는 판정이 한 곳에)
        else:
            self.box_ledger.setVisible(False)

    def _trade_hint_text(self, bought, ouid: str, again: bool) -> str:
        """R2 점수 — (카드, 강화) 단위. 판정이 아니라 참고. 옛 거래를 다 못 받았으면 숫자를 안 낸다."""
        if bought is None:
            return ("거래 기록을 다시 받는 중입니다. 끝나면 힌트가 나옵니다." if again
                    else "거래 기록을 받는 중입니다. 끝나면 힌트가 나옵니다.")
        if ouid != self._ouid:
            return "그 계정을 검색하면 힌트가 나옵니다."
        hit, total = core.trade_hint(self._details_all, ouid, bought)
        if not total:
            return ""
        return (f"참고: 최근 {core.TRADE_HINT_GAMES}경기에 쓴 (카드, 강화) 중 이 키의 구매 기록에 있는 것 "
                f"{hit / total:.0%} ({hit}/{total}). 판정이 아니라 참고용입니다.")

    def _trade_status_text(self, snap: dict, running: bool) -> str:
        counts, latest, st = snap["counts"], snap["latest"], snap["state"]
        if not latest:
            if running or not tradecollect.is_complete(st):
                return "거래 기록을 받는 중…"
            return "거래 기록이 없습니다. 넥슨이 이 API 키 주인의 거래를 주지 않았습니다."
        try:
            d = datetime.fromisoformat(latest)
            last = f"{d.month}월 {d.day}일"
        except ValueError:
            last = latest[:10]
        parts = [f"구매 {counts.get('buy', 0):,} · 판매 {counts.get('sell', 0):,}건",
                 f"넥슨 반영 기준 · 마지막 거래 {last}"]
        if running:
            parts.append("받는 중…")
        elif not tradecollect.is_complete(st):
            parts.append("옛 거래를 아직 다 못 받음(다음 검색 때 이어 받음)")
        r = self._trade_result
        if r is not None and not running:
            if r.quota:
                parts.append("넥슨 호출 한도에 걸려 멈춤(다음 검색 때 이어 받음)")
            elif r.error:
                parts.append(f"받기 실패({r.error}, 다음 검색 때 다시)")
        return " · ".join(parts)

    def _set_my_account(self, mine: str | None) -> None:
        """띠 버튼 — 화면 스레드가 trade_state 한 줄만 쓴다(받기와 무관 — 답을 안 해도 받기는 계속)."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                store.set_trade_state(conn, my_ouid=mine, my_ouid_unconfirmed=None)
            finally:
                conn.close()
        except sqlite3.Error as e:
            self.statusBar().showMessage(f"내 계정을 저장하지 못했습니다: {e}", 5000)
        self._invalidate_trades()
        self._specup_reset()     # 121 — 기준 한 사람이 바뀐다
        self._refresh_recent()   # 108 C — 칩 맨 앞 "내 계정" 이 바로 따라온다

    def _on_trade_mine(self) -> None:
        if self._ouid:
            self._set_my_account(self._ouid)

    def _on_trade_yes(self) -> None:
        snap = self._trade_snapshot()
        if snap and snap["state"].get("my_ouid_unconfirmed"):
            self._set_my_account(snap["state"]["my_ouid_unconfirmed"])

    def _on_trade_change(self) -> None:
        self._set_my_account(None)

    def _search_busy(self) -> bool:
        return any(t is not None and t.isRunning() for t in (self._loader, self._compare_loader))

    def _api_loader_busy(self) -> bool:
        """검색 · 비교 · 저장 전술(110 ④) — 거래 받기와 색인 백필은 이것들이 끝난 뒤."""
        return self._search_busy() or self._tactic_running()

    def start_trades(self) -> None:
        """거래 기록 받기 — 검색·비교가 끝난 뒤 · 키를 바꾼 직후 · 거래 화면을 열 때. 키가 있으면 계정과 무관하게
        (지정 전에 받아야 힌트가 나온다). 하루 제한은 로더 안에서(키가 바뀌었으면 무관하게 받는다)."""
        if not config.API_KEY or self._quitting:
            return
        if self._trade_loader is not None and self._trade_loader.isRunning():
            self._trade_again = True  # 끝난 뒤 한 번 더 — 화면 스레드에서 wait() 하지 않는다
            return
        if self._api_loader_busy():
            return  # 그 로더가 끝나면(finished) 다시 여기로 온다 — 상세 동시 요청·키 한도를 나눠 쓰지 않게
        self._trade_again = False
        self.stop_api_loaders()  # 오픈API 백그라운드는 하나씩 — 거래가 먼저, 끝나면(finished) 랭커 픽·특성이 잇는다
        ld = TradeLoader(self._api)
        ld.wiped.connect(self._on_trades_wiped)
        ld.done.connect(self._on_trades_done)
        ld.finished.connect(self._on_trade_thread_finished)
        self._trade_loader = ld
        ld.start()

    def _yield_trades(self) -> bool:
        """다른 오픈API 로더가 시작된다 — 쪽 사이에서 멈추게만(기다리지 않는다). 그 로더가 끝나면 이어 받는다.
        랭커 픽도 같이 양보한다(랭커 사이에서) — 끝나면 거래 → 랭커 픽 순으로 잇는다. 거래 로더를 멈췄으면 True."""
        stopped = self._trade_loader is not None and self._trade_loader.isRunning()
        if stopped:
            self._trade_loader.cancel()
        self.stop_api_loaders()
        self._yield_backfill()  # 같은 DB 쓰기 — 검색 저장이 1,000경기 묶음 뒤에 줄 서지 않게
        return stopped

    def _on_trades_wiped(self) -> None:
        self._invalidate_trades()  # 지연 그리기가 들고 있던 옛 주인 거래가 남지 않게
        self._specup_reset()       # 121 — 내 계정이 비워졌다
        self._refresh_recent()     # 키가 바뀌어 내 계정이 비워졌다(reset_trades_for_key) — 칩에서도 뺀다(108 3회차 M5)

    def _on_trades_done(self, res) -> None:
        self._trade_result = res  # 그리기는 스레드가 끝난 뒤(finished) — 여기선 아직 isRunning 이라 "받는 중"으로 남는다

    def _on_trade_thread_finished(self) -> None:
        self._invalidate_trades()
        if self._trade_again:
            self.start_trades()
        else:
            self.start_visible_api_loader()  # 오픈API 백그라운드는 하나씩 — 거래 → 랭커 픽·특성 순(E9b)

    # ── 랭커 픽(2.1.1 · 6) — 받기 ─────────────────────────────────────
    def _ranker_pick_visible(self) -> bool:
        return (self.KEY_OF_VIEW.get(self._current_view()) in self.PICK_KEYS
                and self.stack.currentIndex() == self.PAGE_MAIN
                and self.isVisible() and not self.isMinimized())

    def _api_background_busy(self) -> bool:
        """오픈API 를 쓰는 다른 로더(검색·비교·거래·랭커 기록·특성·저장 전술)가 도는 중 — 랭커 픽은 그 뒤(양보).
        특성 로더도 넣는다 — 안 그러면 특성 탭 → 랭커 픽 탭으로 옮길 때 두 로더가 같은 장부로 동시에 돌아 간격이
        무력화되고 같은 대상을 두 번 받는다(32단계 검토 4회차)."""
        return self._trait_running() or self._tactic_running() or any(
            t is not None and t.isRunning()
            for t in (self._loader, self._compare_loader, self._trade_loader, self._ranker_loader))

    @staticmethod
    def _bg_running(ld) -> bool:
        """돌고 있나 — finished 처리를 마친 로더는 isRunning 이 잠깐 참이어도 끝난 것으로 본다(지우기 차례 판정)."""
        return ld is not None and ld.isRunning() and not getattr(ld, "ended", False)

    def _pick_running(self) -> bool:
        return self._bg_running(self._pick_loader)

    def _trait_running(self) -> bool:
        return self._bg_running(self._trait_loader)

    def start_visible_api_loader(self) -> None:
        """보이는 쪽 로더를 켠다 — 백그라운드 받기(랭커 픽·특성·스펙업)를 다시 켜는 자리는 전부 여기를 거친다(32단계 검토 3회차:
        랭커 픽 → 특성 탭으로 옮기면 랭커 픽 로더가 아직 돌아 특성이 못 뜨는데, 끝난 뒤 다시 켜는 자리들이 랭커 픽만 켰다).
        안 보이는 쪽이 돌고 있으면 멈추게만 한다 — 그게 끝나면(finished) 다시 여기로 온다."""
        if self._ranker_pick_visible():
            self._stop_trait()
            self._stop_specup()
            self.start_ranker_pick()
        elif self._trait_visible():
            self._stop_ranker_pick()
            self._stop_specup()
            self.start_trait()
        elif self._specup_visible():
            self._stop_ranker_pick()
            self._stop_trait()
            self.start_specup()
            self._specup_refresh_note()   # 게임이 꺼짐 · 안내에 동의함 · 홈페이지 데이터를 켬

    def stop_api_loaders(self) -> None:
        """랭커 픽·특성·스펙업 전부 멈춤 요청만(기다리지 않는다) — 숨김·다른 자리·게임·다른 오픈API 로더에 양보."""
        self._stop_ranker_pick()
        self._stop_trait()
        self._stop_specup()
        if self._specup_visible():
            self._specup_refresh_note()   # 게임이 켜짐

    # ── 스펙업 순서(121) — 재료 읽기(요청 0) → 모자란 것 받기(홈페이지) ─────────
    def _specup_visible(self) -> bool:
        return (self.KEY_OF_VIEW.get(self._current_view()) == self.SPECUP_KEY
                and self.stack.currentIndex() == self.PAGE_MAIN
                and self.isVisible() and not self.isMinimized())

    def _specup_fetching(self) -> bool:
        return self._bg_running(self._specup_fetch)

    def start_specup(self) -> None:
        """보이면 재료를 읽고(관문·게임과 무관 — 저장된 것만), 읽어 두었으면 모자란 것을 받는다."""
        if self._quitting or not self._specup_visible():
            return
        if self._specup_data is None:
            self._start_specup_load()
        else:
            self._start_specup_fetch()

    def _start_specup_load(self) -> None:
        if self._specup_loader is not None and self._specup_loader.isRunning():
            return
        w = SpecupLoader(core.filter_version(), self._specup_manual)
        w.ready.connect(lambda payload, w=w: self._on_specup_ready(w, payload))
        self._specup_loader = w   # start 전에 — 신호가 바로 와도(테스트가 run 으로 바꿔 끼운다)
        self._specup_workers = [x for x in self._specup_workers if x.isRunning()] + [w]
        w.start()
        if w.blocked:   # 지우는 중 — 끝나면 _on_storage_cleared 가 다시
            self._specup_loader = None

    def _on_specup_ready(self, w, payload) -> None:
        if w is not self._specup_loader:
            return   # 무효화로 놓은 로더 — 멈춤을 부탁하기 직전에 낸 결과
        fv, data = payload
        self._specup_loader = None
        if fv != core.filter_version():   # 읽는 동안 표시한 판이 바뀌었다(109 M13)
            self.start_specup()
            return
        self._specup_data = data          # 못 읽었으면 None — 다시 열 때 다시(여기서 되풀이하지 않는다)
        if data is not None:
            self._start_specup_fetch()
        self._invalidate(self.SPECUP_KEY)

    def _specup_reset(self) -> None:
        """재료가 낡았다(스냅숏 · 랭커 선발 · 내 계정 · 새 경기 · 표시한 판 · 카드 정보) — 버리고, 보이면 다시 읽는다. 받는 중인 것은 그대로 둔다."""
        ld, self._specup_loader = self._specup_loader, None
        if ld is not None and ld.isRunning():
            ld.cancel()
        self._specup_data = None
        if not self._quitting and not self._released and self._specup_visible():
            self._start_specup_load()
        self._invalidate(self.SPECUP_KEY)

    def _start_specup_fetch(self) -> None:
        """켜는 조건: 안내 17(웹 데이터 포함) · 탭과 창이 보임 · 게임 꺼짐 · 카드 자동 채우기가 안 돎(둘이 같은 카드를 읽지 않게) ·
        다른 오픈API 로더 없음(저장이 줄 서지 않게). 하루 상한·막힘은 로더 안에서 — 요청 없이 바로 끝난다."""
        data = self._specup_data
        if (self._quitting or game_paused() or not config.specup_allowed() or not self._specup_visible()
                or data is None or not data.fetchable):
            return
        if self._specup_fetching() or self._api_background_busy():
            return  # 그 로더가 끝나면(finished) start_visible_api_loader 로 다시 여기로
        if self._card_sched is not None and self._card_sched.running():
            self._card_sched.yield_squad()
            return  # 바퀴가 끝나면(idle) 다시 여기로
        ld = SpecupFetchLoader(data, date.today())
        ld.progress.connect(self._on_specup_progress)
        ld.done.connect(self._on_specup_done)
        ld.finished.connect(self._on_specup_fetch_finished)
        self._specup_fetch, self._specup_result, self._specup_progress = ld, None, None
        ld.start()

    def _stop_specup(self) -> None:
        if self._specup_fetch is not None and self._specup_fetch.isRunning():
            self._specup_fetch.cancel()

    def _on_specup_progress(self, n: int, m: int) -> None:
        self._specup_progress = (n, m)
        self._specup_refresh_note()

    def _on_specup_done(self, res) -> None:
        self._specup_result = res

    def _on_specup_fetch_finished(self) -> None:
        """받은 것이 있으면 재료를 다시 읽는다(그 끝에서 남은 것을 이어 받는다 — 새로 받은 것이 없으면 거기서 멈춘다)."""
        ld, res = self._specup_fetch, self._specup_result
        if ld is None:
            return
        ld.ended = True
        self._specup_progress = None
        if res is not None and res.saved:
            self._card_data_changed()
            self._specup_reset()
        elif ld.cancelled() or self._specup_data is not ld.data:
            self.start_visible_api_loader()   # 멈췄다 다시 온 탭 · 받는 동안 재료가 바뀌었다
        self._specup_refresh_note()

    def _trait_visible(self) -> bool:
        return (self.KEY_OF_VIEW.get(self._current_view()) == self.TRAIT_KEY
                and self.stack.currentIndex() == self.PAGE_MAIN
                and self.isVisible() and not self.isMinimized())

    def _trait_off_reason(self) -> str:
        """특성 받기를 스스로 껐나(막힘이 TRAIT_BLOCK_DAYS 이어짐) — settings.ini trait/off_reason. 못 읽으면 켜짐."""
        try:
            return str(self._settings().value("trait/off_reason", "") or "")
        except Exception:
            return ""

    def set_trait_off(self, reason: str) -> None:
        """reason "" = 다시 켜기([다시 켜기] — 탭 단계) · "blocked" = 스스로 끔. 쓰기는 화면 스레드에서만."""
        try:
            s = self._settings()
            s.setValue("trait/off_reason", reason)
            s.sync()
        except Exception:
            pass

    def start_trait(self) -> None:
        """켜는 조건: 특성 동의(수집 켜짐 포함) · 탭과 창이 보임 · 스스로 끄지 않음 · 지우기 대기 아님 ·
        랭커 픽·다른 오픈API 로더 없음(하나씩). 하루 상한·막힘·429 는 로더 안에서 — 요청 없이 바로 끝난다."""
        if (self._quitting or game_paused() or not config.API_KEY or not config.trait_allowed() or not self._trait_visible()
                or self._pick_purge_pending or self._trait_off_reason()):
            return
        if self._trait_running() or self._pick_running() or self._api_background_busy():
            return  # 그 로더가 끝나면(finished) start_visible_api_loader 로 다시 여기로
        ld = TraitLoader(self._api, mine=config.my_trait_allowed())
        ld.person.connect(self._on_trait_person)
        ld.done.connect(self._on_trait_done)
        ld.finished.connect(self._on_trait_finished)
        self._trait_loader = ld
        ld.start()

    def _stop_trait(self) -> None:
        if self._trait_loader is not None and self._trait_loader.isRunning():
            self._trait_loader.cancel()

    def _on_trait_person(self) -> None:
        self._invalidate_pick()   # 특성 탭 + 1~200 의 마지막 경기는 랭커 픽과 같은 줄이다(PICK_DATA_KEYS)

    def _on_trait_done(self, out) -> None:
        self._trait_result = out
        if out.block_streak >= config.TRAIT_BLOCK_DAYS:
            self.set_trait_off("blocked")   # 랭킹 수집은 안 끈다 — 특성 받기만(계획 "막힘")
        self._invalidate(self.TRAIT_KEY)   # 멈춘 까닭 문구

    def _on_trait_finished(self) -> None:
        if self._trait_loader is not None:
            self._trait_loader.ended = True
        if self._pick_purge_pending:   # 랭커 픽 로더가 아직 돌면 purge_ranker_pick_data 가 다시 미룬다(D4)
            self._pick_purge_pending = False
            self._pick_restart = False
            self.purge_ranker_pick_data(everything=True)
        self._invalidate_pick()   # 스펙업 탭으로 옮겨 기다리던 쪽은 이 안의 _specup_reset 이 다시 읽으며 잇는다
        if self._ranker_pick_visible():
            self.start_visible_api_loader()   # 특성 → 랭커 픽 탭으로 옮겨 기다리던 쪽. 특성 탭이면 다시 켜지 않는다(끝없이 다시 뜬다)

    def start_ranker_pick(self) -> None:
        """E9 — 켜는 조건을 전부 본다: 랭킹 수집 켜짐 + 그 안내 동의 · 화면과 창이 보임 · 다른 오픈API 로더 없음.
        하루 상한·429 는 로더 안(rankerpick.collect)에서 — 요청 없이 바로 끝난다."""
        if (self._quitting or game_paused() or not config.API_KEY or not config.ranker_pick_allowed()
                or not self._ranker_pick_visible() or self._pick_purge_pending):
            return
        recommend = (self._recommend_args()
                     if self.KEY_OF_VIEW.get(self._current_view()) == "recommend" else None)
        if self._pick_loader is not None and self._pick_loader.isRunning():
            if recommend is not None and self._pick_loader.recommend is None:
                self._pick_restart = True  # 랭커 사이에서 멈추고 finished 에서 ③ 을 실어 다시
                self._pick_loader.cancel()
            return
        if self._api_background_busy():
            return  # 그 로더가 끝나면(finished) 다시 여기로
        ld = RankerPickLoader(self._api, recommend)
        ld.ranker.connect(self._invalidate_pick)
        ld.done.connect(self._on_ranker_pick_done)
        ld.finished.connect(self._on_ranker_pick_finished)
        self._pick_loader = ld
        ld.start()

    def _stop_ranker_pick(self) -> None:
        """멈춤 요청만 — 화면 스레드에서 기다리지 않는다(랭커 사이 · 429 대기는 1초 안에 멈춘다)."""
        if self._pick_loader is not None and self._pick_loader.isRunning():
            self._pick_loader.cancel()

    def _on_ranker_pick_done(self, res) -> None:
        self._pick_result = res

    def _on_ranker_pick_finished(self) -> None:
        if self._pick_loader is not None:
            self._pick_loader.ended = True
        if self._pick_purge_pending:   # 특성 로더가 아직 돌면 purge_ranker_pick_data 가 다시 미룬다(D4)
            self._pick_purge_pending = False
            self._pick_restart = False
            self.purge_ranker_pick_data(everything=True)
        self._invalidate_pick()
        # 계획은 "끝에서 무조건 start_visible_api_loader" 였으나 그러면 랭커 픽 탭에선 받을 게 없어도 끝나자마자 다시 뜬다
        # (끝없는 반복) — 다시 켜기는 ③ 을 실을 때만, 그 밖엔 기다리던 특성 쪽만
        if self._pick_restart:
            self._pick_restart = False
            self.start_visible_api_loader()
        elif self._trait_visible():
            self.start_trait()

    def purge_ranker_pick_data(self, everything: bool = True) -> int | None:
        """랭커 픽 데이터 지우기(E12) — 화면 스레드의 한 함수. 로더가 돌면 멈추게 하고 끝난 뒤(finished) 이어서 지운다
        (돌던 로더의 저장과 겹치면 반쯤 지워지거나 다시 생긴다). → 지운 경기 수 · 미뤘거나 실패면 None."""
        if self._pick_running() or self._trait_running():
            # D4 — 둘 다 멈추게 하고 둘 다 끝난 뒤(각 finished 가 남은 쪽을 본다) 이어서. 특성 로더도 collect 로
            # ranker_squads·matches 에 쓴다(32단계 검토 A [상])
            self._pick_purge_pending = self._pick_purge_pending or everything
            self.stop_api_loaders()
            return None
        keep = None if everything else self._trait_keep()
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                n = store.purge_ranker_data(conn, everything=everything, cache_dir=config.CACHE_DIR)
                if not everything:   # 포지션 특성 켤 때 정리(32단계 D3·D5 ②) — 전부 지우기는 위 everything 이 같이 한다
                    store.prune_trait_squads(conn, on_at=config.read_rank_on_at(), keep=keep)
                # 57 K12 내 특성 — 지우는 조건 = 받는 관문의 부정(어긋나면 지우고 다시 받기를 되풀이) + 내 계정·키가 바뀐 줄
                ts = store.trade_state(conn)
                mine = ts.get("my_ouid") if ts.get("key_fp") == store.key_fingerprint(config.API_KEY) else None
                store.prune_my_traits(conn, mine if config.my_trait_allowed() else None)
            finally:
                conn.close()
        except sqlite3.Error:
            return None  # 잠김 — 다음에 켤 때 정리가 다시 본다(수집이 꺼져 있으면 그때 전부)
        if everything:
            self._pick_result = None
        if n:
            self._invalidate_pick()
        return n

    def _trait_keep(self) -> set[int] | None:
        """지금 스냅숏 상위 TRAIT_TOP 의 profile_sn — 스냅숏이 없거나 rank.db 를 못 열면 None(순위 정리를 건너뛴다)."""
        rows = self._rank_read(lambda r: rankerpick.top_rankers(r, limit=config.TRAIT_TOP)[1])
        return {r["profile_sn"] for r in rows} if rows else None

    # ── 선수 색인 백필(2.1.1 · 12) ───────────────────────────────────
    BACKFILL_RETRY_S = 30   # 검색·로더가 돌고 있으면 이만큼 뒤에 다시 본다

    def schedule_backfill(self, delay_s: float) -> None:
        """켤 때 한 번(main) — 첫 화면 뒤 delay_s 초. 1만 경기 첫 화면 시간(공통 기준 3)에 끼지 않게."""
        if not self._quitting:
            self._backfill_timer.start(int(delay_s * 1000))

    def _start_backfill(self) -> None:
        if self._quitting or (self._backfill_worker is not None and self._backfill_worker.isRunning()):
            return
        if self._api_loader_busy() or (self._teamcolor_loader is not None and self._teamcolor_loader.isRunning()):
            self._backfill_timer.start(self.BACKFILL_RETRY_S * 1000)  # 검색이 먼저 — 그 저장과 쓰기 차례를 다투지 않게
            return
        w = SquadBackfillWorker()
        w.progress.connect(self._on_backfill_progress)
        w.finished.connect(self._on_backfill_finished)
        self._backfill_worker = w
        w.start()

    def _yield_backfill(self) -> None:
        """검색이 시작된다 — 묶음 사이에서 멈추고 BACKFILL_RETRY_S 뒤 다시(남았으면)."""
        if self._backfill_worker is not None and self._backfill_worker.isRunning():
            self._backfill_worker.cancel()

    def _on_backfill_progress(self, left: int, total: int) -> None:
        self._backfill_left = (left, total)
        self._show_backfill_note()

    def _on_backfill_finished(self) -> None:
        left = self._backfill_left[0] if self._backfill_left else 0
        w = self._backfill_worker
        if (left or (w is not None and w.day_fix_left)) and not self._quitting:
            self._backfill_timer.start(self.BACKFILL_RETRY_S * 1000)  # 양보로 멈췄다 — 이어서
        self._show_backfill_note()

    def sync_ranker_pick_data(self) -> None:
        """수집이 꺼져 있으면 랭커 픽 데이터를 전부 지운다 — 끄는 길(토글 · 웹 데이터 끄기 · D6 · 다시 묻는 창 · .env 손 수정)
        어디서 왔든 이 한 자리를 거친다. 켜져 있으면 14일 정리만(켤 때).
        rank.db 쪽(사람별 표 · 14일 원본 · 동의 직후 따라잡기 — 2.3.1)은 작업 스레드의 정리 한 번으로 — 조건은 거기서 상태로 판정."""
        self.purge_ranker_pick_data(everything=not (config.WEB_DATA and config.RANK_COLLECT))
        self._sync_owner_dist()   # 구단주 분포 — 전제가 꺼졌으면 로더 멈춤 + 분포까지 지움(양보 사슬과 무관하게 따로)
        # 같은 OVR 비교 자료(122) — 전제가 꺼졌으면 로더 멈춤 + 전부 지움. 카드 정보 자동 채우기도 이 안에서 — 웹 데이터·동의가 꺼졌으면
        # 멈춤만(지우기 없음 · 수집과 무관)
        self._sync_squad_cmp()
        if config.tactic_block() not in ("", "notice"):
            self._tactic_drop()   # 저장 전술(110 ④) — 안내 동의 전은 빼야 한다(이 함수는 동의 직후에도 불려 연 창이 닫힌다)
        self._refresh_tactic_buttons()
        self._invalidate_pick()
        self._invalidate_rank_views()   # 길 ④ 끄기·[수집 기록 지우기] — 전부 이 함수를 거친다
        self._maintain_rank()

    def _maintain_rank(self, enabled: tuple | None = None) -> None:
        """rank.db 정리를 작업 스레드에서 — 예약(창 밖)이 있으면 거기로(겹쳐 돌지 않게), 없으면(테스트 창) 직접."""
        if self._quitting:
            return
        sched = self._rank_sched
        if sched is not None:
            sched.maintain(enabled=enabled)
            return
        self._maint_workers = [w for w in self._maint_workers if w.isRunning()]
        w = RankMaintWorker(enabled=enabled)
        w.done.connect(self._on_rank_maintained)
        self._maint_workers.append(w)
        w.start()

    # ── 랭커 픽(6) — 화면 ─────────────────────────────────────────────
    PICK_TOP_SHARES = 10

    def _build_ranker_pick_tab(self) -> QWidget:
        """마지막 랭킹 스냅숏 상위 200명 — 팀컬러·포메이션(스냅숏, 요청 0) · 줄별 많이 쓴 카드(최근 경기 — 오픈API) ·
        내 최근 선발에 그 카드의 랭커 픽률."""
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.lb_pick_status = QLabel("")
        self.lb_pick_status.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.lb_pick_status.setWordWrap(True)
        self.btn_pick_notice = QPushButton("안내 보기")
        self.btn_pick_notice.clicked.connect(self.ask_notice_update)
        self.btn_pick_notice.setVisible(False)
        row.addWidget(self.lb_pick_status, 1)
        row.addWidget(self.btn_pick_notice)
        v.addLayout(row)
        self.lb_pick_summary = QLabel("")
        self.lb_pick_summary.setWordWrap(True)
        v.addWidget(self.lb_pick_summary)

        # 67 R10 — 팀컬러·포메이션 상위 10 · 줄별 카드를 줄 목록으로(비율만큼 바탕 채움 · 많은 순이 정보라 정렬 없음)
        shares = QHBoxLayout()
        self.pick_colors_list = MetricRowList(fixed=True)
        self.pick_forms_list = MetricRowList(fixed=True)
        for title, lst in (("팀컬러", self.pick_colors_list), ("포메이션", self.pick_forms_list)):
            box = QVBoxLayout()
            box.addWidget(self._title_label(title))
            box.addWidget(lst)
            box.addStretch(1)
            shares.addLayout(box, 1)
        v.addLayout(shares)

        v.addWidget(self._title_label("줄별 많이 쓴 카드"))
        self.pick_line_chips = self._line_chips(lambda: self._apply_line_filter(self.pick_cards_list, self.pick_line_chips))
        v.addWidget(self.pick_line_chips)
        self.pick_cards_list = MetricRowList(fixed=True)
        self.pick_cards_list.activated.connect(self._on_card_row_double_clicked)
        v.addWidget(self.pick_cards_list)

        lb = QLabel("내 스쿼드 vs 랭커: 최근 경기 선발 · 칩 아래는 그 카드를 선발로 쓴 랭커 비율")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(lb)
        self.box_pick_pitch = QVBoxLayout()
        v.addLayout(self.box_pick_pitch, 1)
        self._pick_pitch_loaders: list = []
        self.pick_summary: core.PickSummary | None = None  # 테스트가 집계를 본다
        return w

    def _ranker_pick_gate(self) -> tuple[str, bool]:
        """막힌 이유 한 줄과 [안내 보기]를 보일지 — 안 막혔으면 ("", False)."""
        if not (config.WEB_DATA and config.RANK_COLLECT):
            return ("랭킹 수집을 켜면 상위 200명이 쓰는 선발 카드를 모읍니다. [정보]에서 켤 수 있습니다"
                    " (이 화면을 열어 둔 동안만 넥슨 오픈API 로 받습니다).", False)
        if config.NOTICE_ACCEPTED < config.RANKER_PICK_NOTICE_VERSION:
            return "새 이용 안내에 동의해야 켜집니다.", True
        return "", False

    def _render_ranker_pick(self) -> None:
        gate, button = self._ranker_pick_gate()
        self.btn_pick_notice.setVisible(button)
        taken, targets = None, []
        try:
            rconn = rankcollect.open_rank_db_ro()
            if rconn is not None:
                try:
                    taken, targets = rankerpick.top_rankers(rconn)
                finally:
                    rconn.close()
        except sqlite3.Error:
            pass
        summary = None
        if targets:
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    summary = core.ranker_pick_summary(conn, taken, targets)
                finally:
                    conn.close()
            except sqlite3.Error:
                summary = None
        self.pick_summary = summary
        running = self._pick_loader is not None and self._pick_loader.isRunning()
        res = self._pick_result
        if gate:
            status = gate
        elif not targets:
            status = "랭킹 스냅숏이 아직 없습니다. 랭킹 수집 첫 회차가 끝나면(하루 안) 보입니다."
        elif res is not None and res.quota:
            status = "넥슨 호출 한도에 걸려 오늘은 멈췄습니다. 내일 이어서 받습니다."
        elif res is not None and res.limit:
            status = (f"오늘 한도({config.RANKER_PICK_DAILY_REQ}요청 · [포지션 특성] 탭과 나눠 씀)에 닿았습니다. "
                      f"{summary.used if summary else 0}/{len(targets)}명을 받았고, 내일 이어서 받습니다.")
        elif running:
            status = f"랭커 경기를 받는 중… (받은 랭커 {(summary.total - summary.pending) if summary else 0}/{len(targets)})"
        elif res is not None and res.error:
            status = f"받다가 멈췄습니다. {res.error} · 이 화면을 다시 열면 이어서 받습니다."
        else:
            status = ""
        self.lb_pick_status.setText(status)
        self.lb_pick_status.setVisible(bool(status))
        if summary is None:
            self.lb_pick_summary.setText("")
            for lst in (self.pick_colors_list, self.pick_forms_list, self.pick_cards_list):
                lst.set_rows([])
            self._render_pick_pitch(None)
            return
        parts = [f"{summary.total}명 중 {summary.used}명 · 최근 {config.RANKER_PICK_MAX_AGE_DAYS}일 경기"]
        if summary.old:
            parts.append(f"마지막 경기가 오래된 {summary.old}명은 뺐습니다")
        if summary.refetch:
            parts.append(f"{summary.refetch}명 다시 받는 중")
        if summary.used < config.RANKER_PICK_MIN_RANKERS:
            parts.append(f"{config.RANKER_PICK_MIN_RANKERS}명 미만이라 카드 비율은 흐리게 표시(참고만)")
        parts.append(basis_text(BASIS_FETCHED, taken))   # 96 W1 — 기준 시각은 맨 오른쪽
        self.lb_pick_summary.setText(" · ".join(p for p in parts if p))
        for lst, counter, kind in ((self.pick_colors_list, summary.colors, "emblem"),
                                   (self.pick_forms_list, summary.formations, "formation")):
            total = sum(counter.values()) or 1
            top = counter.most_common(self.PICK_TOP_SHARES)
            peak = max((n for _name, n in top), default=0) or 1
            lst.set_rows([MetricRow(name, "", (MetricCell(f"{n:,}명", "인원"), MetricCell(pct_text(n / total * 100), "비율", T.ACCENT)),
                                    rank=i, icon=self._emblem_icon(name) if kind == "emblem" else
                                    (("formation", formation_key(name)) if formation_key(name) else ()),
                                    fill=n / peak, key=name)
                          for i, (name, n) in enumerate(top, 1)])
            self._start_list_icons(lst)
        few = summary.used < config.RANKER_PICK_MIN_RANKERS
        self._set_card_rows(self.pick_cards_list, self.pick_line_chips,
                            [(line, c, c.users / summary.used if summary.used else 0.0, None)
                             for line, cards in summary.lines for c in cards], few)
        self._render_pick_pitch(summary)

    # ── 67 R10 줄별 카드 목록(랭커 픽 [픽] · [추천] 같이) ──
    def _line_chips(self, on_change) -> ChoiceChips:
        """[전체 | 공격 | 공미 | 미드 | 수미 | 수비 | GK] — 줄 이름은 축구장 줄(PITCH_ROWS) 그대로."""
        chips = ChoiceChips([("전체", None)] + [(name, name) for name, _rng in core.PITCH_ROWS])
        chips.currentIndexChanged.connect(lambda _i: on_change())
        return chips

    @staticmethod
    def _apply_line_filter(lst: MetricRowList, chips: ChoiceChips) -> None:
        line = chips.currentData()
        lst.set_filter(None if line is None else (lambda r, ln=line: r.sort.get("line") == ln))

    def _set_card_rows(self, lst: MetricRowList, chips: ChoiceChips, cards: list, few: bool, who: str = "랭커") -> None:
        """cards = [(줄, PickCard|RecCard, 비율 0~1, 시세 글 | None)] — 줄 순서(공격 → GK) 그대로. 순위는 줄 안에서.
        그림은 카드 시즌 배지 · 줄은 보조 글 · 강화는 가장 많은 단계 하나(툴팁에 셋)."""
        peak = max((rate for _l, _c, rate, _p in cards), default=0) or 1
        rows, seen = [], Counter()
        for line, c, rate, price in cards:
            seen[line] += 1
            grade = next((g for g, _n in c.grades.most_common() if isinstance(g, int)), None)
            grades = " · ".join(f"{g}강 {k}명" for g, k in c.grades.most_common(3) if isinstance(g, int))
            cells = [MetricCell(f"{c.users:,}명", who), MetricCell(pct_text(rate * 100), "비율", T.ACCENT),
                     MetricCell(str(grade) if grade is not None else NA, "많이 쓴 강화", None, grades,
                                grade if grade is not None and grade >= 1 else None)]
            if price is not None:
                cells.append(MetricCell(price, "시세"))
            rows.append(MetricRow(f"{self._names.get(c.spid, str(c.spid))} ({self._season_name(c.spid)})", line,
                                  tuple(cells), rank=seen[line], icon=("season", core.season_id_of(c.spid)),
                                  fill=rate / peak, dim=few, key=c.spid, sort={"line": line},
                                  tip="랭커 수가 적어 참고만 하세요." if few else ""))
        lst.set_rows(rows)
        self._apply_line_filter(lst, chips)
        self._start_list_icons(lst)

    def _on_card_row_double_clicked(self, index) -> None:
        row = index.data(ROW_ROLE) if index.isValid() else None
        if row is not None and isinstance(row.key, int):
            self._show_player_info(row.key)

    def _render_pick_pitch(self, summary) -> None:
        """내 최근 경기 선발 — 칩에 그 카드의 랭커 픽률(같은 카드를 어느 자리든 선발로 쓴 비율)."""
        self._retire_loaders(self._pick_pitch_loaders)
        self._pick_pitch_loaders = []
        self._clear(self.box_pick_pitch)
        me = None
        if self._details and self._ouid:
            me = next((p for p in self._details[0].get("matchInfo") or [] if p.get("ouid") == self._ouid), None)
        if summary is None or me is None:
            lb = QLabel("랭커 기록과 내 최근 경기가 있으면 여기에 내 선발과 랭커 픽률을 겹쳐 보여 줍니다.")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            lb.setWordWrap(True)
            self.box_pick_pitch.addWidget(lb)
            return
        cards = []
        for p in me.get("player") or []:
            pos, sp_id = p.get("spPosition"), p.get("spId")
            if not isinstance(pos, int) or pos == core.SUB_POSITION or not isinstance(sp_id, int):
                continue
            rate = summary.rate.get(sp_id, 0.0)
            grade = p.get("spGrade")
            cards.append(PitchCard(pos, self._positions.get(pos, str(pos)), self._names.get(sp_id, str(sp_id)), sp_id,
                                   grade if isinstance(grade, int) else None, note=f"랭커 {pct_text(rate * 100)}"))
        pitch = PitchWidget(self._pitch_rows(cards), band=False)
        pitch.player_clicked.connect(lambda sid: self._show_player_info(sid))
        self.box_pick_pitch.addWidget(pitch)
        self._pick_pitch_loaders = self._start_pitch_loaders(pitch, card_info=False)  # 칩 카드 정보 요청 0 — 픽률이 본론

    # ── 11-lite 추천(17단계) — 랭커 픽 [추천] 탭 ─────────────────────────
    TRAIT_KEY = "traits"   # [메타 분석 › 포지션 특성] — PICK_KEYS 에 넣지 않는다: 그건 랭커 픽 로더를 켜는 조건이다
    PICK_KEYS = ("rankerpick", "recommend")  # 랭커 픽 로더를 띄우는 자리 — 둘 다 같은 데이터(ranker_squads)를 본다
    SPECUP_KEY = "specup"  # [랭커 픽 › 스펙업 순서] — PICK_KEYS 에 넣지 않는다(U16 · 랭커 픽 받기를 켜지 않는다)
    PICK_DATA_KEYS = PICK_KEYS + (TRAIT_KEY,)  # 무효화 목록 — 랭커 픽·특성 로더 진행 · 끄기/지우기 · 정리 끝
    REC_STAND_COLUMNS = ["항목", "나", "후보 중앙값", "내 위치"]
    REC_SOURCE_NAMES = {core.SRC_PICK: "상위 200", core.SRC_OPP: "내 상대", core.SRC_RECOMMEND: "1,000위 안 더 받음"}

    def _invalidate_pick(self) -> None:
        self._sim_reset()   # 110 R1 — 랭커 픽이 받아 둔 ouid 도 같이 바뀐다(지웠으면 메모리에도 안 남긴다)
        self._specup_reset()   # 121 — 랭커 선발(후보)이 바뀐다
        for key in self.PICK_DATA_KEYS:
            self._invalidate(key)

    def _my_latest_starters(self) -> list[dict]:
        """지금 계정의 가장 최근 경기 선발(교체 28 제외) — 랭커 픽 축구장 · 추천이 같이 쓴다."""
        if not (self._details and self._ouid):
            return []
        me = next((p for p in self._details[0].get("matchInfo") or [] if p.get("ouid") == self._ouid), None)
        return [p for p in (me or {}).get("player") or []
                if isinstance(p.get("spId"), int) and isinstance(p.get("spPosition"), int)
                and p.get("spPosition") != core.SUB_POSITION]

    def _recommend_args(self) -> tuple | None:
        """로더에 실을 (내 팀컬러, 내 닉네임) — 검색 전이거나 팀컬러를 모르면 None(③ 을 안 받는다)."""
        color = self._my_color(None) if self._ouid else None
        return (color, self._nick) if color else None

    def _my_color(self, rows: list[dict] | None) -> str | None:
        """마지막 스냅숏의 내 행 → 검색 때 읽은 데이터센터 내 팀컬러 → 상대 팀컬러 캐시. rows 가 None 이면 스냅숏을 읽는다."""
        if rows is None:
            rows = []
            try:
                rconn = rankcollect.open_rank_db_ro()
                if rconn is not None:
                    try:
                        rows = rankerpick.top_rankers(rconn, limit=config.RANK_TIERS[-1])[1]
                    finally:
                        rconn.close()
            except sqlite3.Error:
                pass
        # 랭커 쪽은 넥슨 이름 — 상대 팀컬러 글자("이름 · 강화")는 이름으로 되돌려 맞댄다
        cached = getattr(self._rank, "team_color", "") or teamcolor.name_of(self._team_colors.get(self._nick or "") or "")
        return core.my_team_color(rows, self._nick, cached)

    def _build_recommend_tab(self) -> QWidget:
        """내 팀컬러 랭커가 많이 쓰는데 내가 안 쓰는 카드(줄별) · 내 스쿼드가 그 랭커들 사이 어디쯤인지."""
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.lb_rec_status = QLabel("")
        self.lb_rec_status.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.lb_rec_status.setWordWrap(True)
        self.btn_rec_notice = QPushButton("안내 보기")
        self.btn_rec_notice.clicked.connect(self.ask_notice_update)
        self.btn_rec_notice.setVisible(False)
        row.addWidget(self.lb_rec_status, 1)
        row.addWidget(self.btn_rec_notice)
        v.addLayout(row)
        self.lb_rec_summary = QLabel("")
        self.lb_rec_summary.setWordWrap(True)
        v.addWidget(self.lb_rec_summary)
        lb = QLabel("내 스쿼드 위치(같은 팀컬러 후보 사이에서)")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(lb)
        self.tbl_rec_stand = self._make_table(self.REC_STAND_COLUMNS)
        self.tbl_rec_stand.setSortingEnabled(False)
        self.tbl_rec_stand.setMinimumHeight(130)
        v.addWidget(self.tbl_rec_stand)
        lb = QLabel(f"줄별 대체 후보: 후보가 그 줄에 많이 쓰는데 내 최근 선발에 없는 카드"
                    f" (후보 {config.RECOMMEND_MIN_USERS}명 이상이 쓴 것만 · 시세는 받아 둔 것만)")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        lb.setWordWrap(True)
        v.addWidget(lb)
        self.rec_line_chips = self._line_chips(lambda: self._apply_line_filter(self.rec_cards_list, self.rec_line_chips))
        v.addWidget(self.rec_line_chips)
        self.rec_cards_list = MetricRowList()   # 67 R10 — 줄 순서(공격 → GK)가 정보다 · 두 번 누르면 선수 카드
        self.rec_cards_list.setMinimumHeight(260)
        self.rec_cards_list.activated.connect(self._on_card_row_double_clicked)
        v.addWidget(self.rec_cards_list, 1)
        self.rec: core.Recommend | None = None  # 테스트가 집계를 본다
        return w

    def _render_recommend(self) -> None:
        gate, button = self._ranker_pick_gate()
        self.btn_rec_notice.setVisible(button)
        rows: list[dict] = []
        try:
            rconn = rankcollect.open_rank_db_ro()
            if rconn is not None:
                try:
                    rows = rankerpick.top_rankers(rconn, limit=config.RANK_TIERS[-1])[1]
                finally:
                    rconn.close()
        except sqlite3.Error:
            pass
        color = self._my_color(rows) if self._ouid else None
        rec = None
        mine = self._my_latest_starters()
        if rows and color:
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    cands = core.recommend_candidates(conn, rows, color, self._nick)
                    rec = core.recommend(cands, color, mine, getattr(self._rank, "team_value", None) or None)
                    prices = store.load_card_prices(conn, [c.spid for _ln, cs in rec.lines for c in cs])
                finally:
                    conn.close()
            except sqlite3.Error:
                rec = None
        self.rec = rec
        running = self._pick_loader is not None and self._pick_loader.isRunning()
        if not self._ouid:
            status = "구단주를 검색하면 그 구단주의 팀컬러로 추천합니다."
        elif not rows:
            status = gate or "랭킹 스냅숏이 아직 없습니다. 랭킹 수집 첫 회차가 끝나면(하루 안) 보입니다."
        elif not color:
            status = ("팀컬러를 모릅니다. 1만 위 안이거나 데이터센터에서 팀컬러를 읽을 수 있을 때만 추천합니다"
                      " (최근 스쿼드로 짐작하지 않습니다).")
        elif rec is not None and not rec.enough:
            status = (f"'{color}' 후보가 {rec.total}명뿐이라 추천하지 않습니다. {config.RECOMMEND_MIN_RANKERS}명부터."
                      + (f" {gate}" if gate else (" 이 화면을 열어 두면 1,000위 안 랭커를 더 받습니다." if running else "")))
        else:
            status = gate if gate else ("랭커 경기를 받는 중…" if running else "")
        self.lb_rec_status.setText(status)
        self.lb_rec_status.setVisible(bool(status))
        if rec is None or not rec.enough:
            self.lb_rec_summary.setText(self._rec_sources_text(rec) if rec is not None and rec.total else "")
            self._fill(self.tbl_rec_stand, [], enable_sort=False)
            self.rec_cards_list.set_rows([])
            return
        self.lb_rec_summary.setText(self._rec_sources_text(rec))
        stand = []
        for s in rec.standings:
            money = s.name == "구단가치"
            fmt = (lambda x: ranker.format_team_value(int(x))) if money else (lambda x: f"{x:.1f}강")
            where = "-" if s.above is None else f"상위 {max(s.above * 100, 1):.0f}%"
            stand.append([s.name, fmt(s.mine) if s.mine is not None else "모름",
                          fmt(s.median) if s.median is not None else "-", where])
        form, same, n = rec.formation
        stand.append(["포메이션", form or "모름", "-", f"후보 {n}명 중 {same}명이 같은 배치" if form else "-"])
        self._fill(self.tbl_rec_stand, stand, enable_sort=False)
        few = rec.total < config.RANKER_PICK_MIN_RANKERS
        cards = []
        for line, cs in rec.lines:
            for c in cs:
                grade = next((g for g, _n in c.grades.most_common() if isinstance(g, int)), None)
                price = prices.get((c.spid, grade)) if grade is not None else None
                cards.append((line, c, c.rate, self._bp(price[0]) if price else NA))   # 시세 = 가장 많이 쓴 강화의 받아 둔 값
        self._set_card_rows(self.rec_cards_list, self.rec_line_chips, cards, few, "후보")

    def _rec_sources_text(self, rec) -> str:
        """후보 출처별 인원 — ②(내가 만난 상대)는 ①과 뽑힌 방식이 달라 섞이면 편향된다(ROADMAP 11-lite)."""
        parts = [f"{self.REC_SOURCE_NAMES[k]} {rec.by_source[k]}" for k in self.REC_SOURCE_NAMES if rec.by_source[k]]
        text = f"내 팀컬러 '{rec.color}' 후보 {rec.total}명(" + " · ".join(parts) + ")"
        if rec.ranks:
            text += f" · 순위 {rec.ranks[0]:,}~{rec.ranks[1]:,}위"
        if rec.total < config.RANKER_PICK_MIN_RANKERS:
            text += f" · {config.RANKER_PICK_MIN_RANKERS}명 미만이라 흐리게 표시(참고만)"
        return text

    # ── 랭킹 추이(P2 · 17단계) ─────────────────────────────────────────
    TREND_TIERS = [("1~200위", 200), ("201~1,000위", 1000), ("1,001~1만 위", 10000)]
    TREND_LINES = 5   # 비율 그래프 — 실선 하나 + 점선 넷(CHART_CATS 다섯 색)
    TREND_MIN_SHARE = 1.0  # % — 이보다 작은 계열은 안 긋는다

    def _build_rank_trend_tab(self) -> QWidget:
        """rank.db 영구 집계(스냅숏마다) — 순위 컷 ELO · 구단가치 · 포메이션 · 팀컬러. 새 요청 없음(R3)."""
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.lb_rtrend_note = self._note_label()
        top.addWidget(self.lb_rtrend_note, 1)
        top.addStretch(0)   # 글이 숨어도 콤보가 오른쪽에 남게
        top.addWidget(QLabel("순위 구간"))
        self.cb_rtrend_tier = NoScrollComboBox()
        for label, tier in self.TREND_TIERS:
            self.cb_rtrend_tier.addItem(label, tier)
        self.cb_rtrend_tier.currentIndexChanged.connect(lambda _i: self._invalidate("ranktrend"))
        top.addWidget(self.cb_rtrend_tier)
        v.addLayout(top)
        # 57 K7 — 마지막 스냅숏 1~3위 카드 · 67 R9 랭킹 줄 꼴(엠블럼 · 미니 축구장 · 점수 · 구단가치 · 승무패 막대)
        cards = QHBoxLayout()
        self.top3_cards: list[Top3Slot] = []
        for _ in range(config.K7_TOP_N):
            card = Card(margin=12)
            icons = QHBoxLayout()
            icons.setSpacing(8)
            emblem, pitch = QLabel(), QLabel()
            for lb in (emblem, pitch):
                lb.setVisible(False)
                icons.addWidget(lb)
            icons.addStretch(1)
            body = QLabel("")
            body.setWordWrap(True)
            wdl = WdlBar(compact=True)
            rate = QLabel("")
            rate.setStyleSheet(f"color: {T.TEXT_DIM};")
            card.body.addLayout(icons)
            for w_ in (body, wdl, rate):
                card.body.addWidget(w_)
            cards.addWidget(card, 1)
            self.top3_cards.append(Top3Slot(card, body, wdl, rate, emblem, pitch))
        self.top3_box = QWidget()
        self.top3_box.setLayout(cards)
        cards.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.top3_box)
        self.top3_data: list = []   # 테스트가 본다
        self._top3_icon_loader = None
        # 67 R5 — 챔피언스 달성 판수(히스토그램 + 빠른 10%·중앙값·느린 10% · 구단가치 구간별 중앙값). 대시보드 H5 와 같은 행
        self.champ_box = QWidget()
        cg = QHBoxLayout(self.champ_box)
        cg.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        self.lb_champ_title = self._title_label("챔피언스 달성 판수")
        self.lb_champ_note = self._note_label()
        self.champ_hist = charts.HistogramChart()
        self.champ_hist.setMinimumHeight(160)
        for w_ in (self.lb_champ_title, self.lb_champ_note, self.champ_hist):
            left.addWidget(w_)
        right = QVBoxLayout()
        right.addWidget(self._title_label("구단가치 구간별 (판수 중앙값 · 적을수록 빠름)"))
        self.champ_value_list = AvgBarList(higher_better=False)
        right.addWidget(self.champ_value_list)
        right.addStretch(1)
        cg.addLayout(left, 3)
        cg.addLayout(right, 2)
        v.addWidget(self.champ_box)
        self.champ_data: core.ChampGames | None = None   # 테스트가 본다
        grid = QGridLayout()
        self.rtrend_titles: dict[str, QLabel] = {}
        self.rtrend_charts: dict[str, charts.AreaTrendChart] = {}
        for i, key in enumerate(("cut", "value", "formation", "team_color")):
            box = QVBoxLayout()
            title = QLabel("")
            title.setWordWrap(True)
            title.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            chart = charts.AreaTrendChart()
            box.addWidget(title)
            box.addWidget(chart, 1)
            grid.addLayout(box, i // 2, i % 2)
            self.rtrend_titles[key], self.rtrend_charts[key] = title, chart
        v.addLayout(grid, 1)
        self.rank_trend: rankcollect.RankTrend | None = None  # 테스트가 본다
        return w

    def _render_rank_trend(self) -> None:
        trend = rankcollect.RankTrend()
        try:
            rconn = rankcollect.open_rank_db_ro()
            if rconn is not None:
                try:
                    trend = core.rank_trend_series(rconn)
                finally:
                    rconn.close()
        except sqlite3.Error:
            pass
        self.rank_trend = trend
        self._render_top3()
        self._render_champ_games()
        n = len(trend.taken)
        if n < 2:
            if not (config.WEB_DATA and config.RANK_COLLECT) and not n:
                note = "랭킹 수집을 켜면 하루 한 번 1만 명 순위를 모아 추이를 그립니다. [정보]에서 켤 수 있습니다."
            else:
                note = f"모으는 중입니다({n}/2). 하루 한 번 수집하며, 스냅숏이 이틀치 쌓이면 그립니다."
            self._set_status(self.lb_rtrend_note, note)
            for key, chart in self.rtrend_charts.items():
                chart.set_data([])
                self.rtrend_titles[key].setText("")
            return
        self._set_status(self.lb_rtrend_note)
        dates = [date.fromisoformat(t[:10]) for t in trend.taken]
        tier = self.cb_rtrend_tier.currentData() or 200
        tier_name = self.cb_rtrend_tier.currentText()
        cuts = [(f"{r:,}위", trend.cuts.get(r) or []) for r in config.RANK_TREND_CUTS]
        self._draw_trend("cut", "순위 컷 ELO", cuts, dates, "{:,.0f}", "ELO")
        value = [("평균", [None if x is None else x / 1e8 for x in trend.value_avg.get(tier) or []]),
                 ("중앙값", [None if x is None else x / 1e8 for x in trend.value_median.get(tier) or []])]
        self._draw_trend("value", f"구단가치({tier_name}, 억)", value, dates, "{:,.0f}억", "구단가치")
        for key, title, blank in (("formation", "포메이션 비율", "모름"), ("team_color", "팀컬러 비율", "안 씀")):
            shares = trend.shares.get((tier, key)) or {}
            # 한 번도 TREND_MIN_SHARE 에 못 미친 계열은 뺀다 — 0%대 점선 글자가 바닥에 겹쳐 읽히지 않았다(17단계 실화면)
            top_keys = sorted((k for k in shares if max(shares[k]) >= self.TREND_MIN_SHARE),
                              key=lambda k: (-shares[k][-1], k))[:self.TREND_LINES]
            series = [(k or blank, shares[k]) for k in top_keys]
            self._draw_trend(key, f"{title}({tier_name} 상위 {len(series)})", series, dates, "{:.1f}%", "비율")

    @staticmethod
    def _champ_fc_text() -> str:
        """챔스 이상 승리당 FC 범위 글 — 랭킹 화면 칸이 챔스 이상일 때의 하한~상한(rankcollect.grade_fc_range · 보상표 한 곳)."""
        lo, hi = rankcollect.grade_fc_range(0, date.today())
        return f"{lo}~{hi}"

    def _render_top3(self) -> None:
        """57 K7 — 카드 셋. 하루 FC 는 사람별 표(안내 6) 뒤 · 이번 시즌 늦게 시작했으면 빈칸(55 U9 와 같은 판정)."""
        person = config.meta_person_allowed()
        cards = self._rank_read(lambda c: core.top3(c, person)) or []
        self.top3_data = cards
        self.top3_box.setVisible(bool(cards))
        old = self._top3_icon_loader
        if old is not None and old.isRunning():
            old.cancel()   # 물러난 로더는 _icon_loaders 에 남아 종료 표가 기다린다
        self._top3_icon_loader = None
        emblems = []
        # 122 ③ — 그 사람이 "남들" 조건(선발 14일·받은 지 9일·11장을 다 앎)을 채우면 스쿼드 OVR. 관문 A·B·C 는 안 거친다
        sq = self._squad_cmp_value() if cards else None
        ovr_of = sq.ovr_of if sq is not None else {}
        for i, s in enumerate(self.top3_cards):
            c = cards[i] if i < len(cards) else None
            s.card.setVisible(c is not None)
            if c is None:
                continue
            s.card.title.setText(f"{c.rank}위 {c.nickname}")
            s.card.title.setVisible(True)
            gpd = f"하루 {c.games_per_day:,.1f}판" if c.games_per_day is not None else "하루 판수 모름"
            if c.fc_lo is None:
                fc = "하루 FC 모름"
            elif round(c.fc_lo) == round(c.fc_hi):
                fc = f"하루 {c.fc_lo:,.0f} FC"
            else:
                fc = f"하루 {c.fc_lo:,.0f}~{c.fc_hi:,.0f} FC"
            elo = f"{c.elo:,.0f}점" if c.elo is not None else ""
            value = f"구단가치 {self._won(c.value)}" if c.value is not None else ""
            ovr = ovr_of.get(c.sn)
            squad = f"스쿼드 OVR(마지막 경기) {ovr:.1f}" if ovr is not None else ""
            s.body.setText(" · ".join(t for t in (elo, value, squad, gpd, fc, basis_text(BASIS_NEXON, c.ref_time)) if t))
            # 67 R9 — 승무패 세 칸 막대(승률 한 값 막대 대신) · 표본 흐림 규칙은 그대로 · 앱 규칙 승÷전체
            n = core.rated(c.win, c.draw, c.lose, False)
            weak = core.is_weak(n, core.MIN_COND)
            s.wdl.set_counts(c.win, c.draw, c.lose, weak)
            s.wdl.setProperty("weak", weak)
            s.wdl.setProperty("games", n)
            s.rate.setText((f"시즌 승률 {c.win_pct:.1f}% · 승÷전체" if c.win_pct is not None else "시즌 승률 -")
                           + (f" · {sample_text(n, False)}" if weak else ""))
            key = formation_key(c.formation) if c.formation else ""
            pm = formation_pixmap(key) if key else QPixmap()
            s.pitch.setPixmap(pm)
            s.pitch.setToolTip(c.formation if not pm.isNull() else "")
            s.pitch.setVisible(not pm.isNull())
            label = teamcolor.label(c.team_color, None) if c.team_color else ""
            icon = self._emblem_icon(label) if label else ()
            s.emblem.clear()
            s.emblem.setVisible(False)
            s.emblem.setToolTip(label)
            if icon:
                emblems.append((i, icon[1], images.icon_url(*icon)))
            s.card.setToolTip("하루 판수 = 원본(14일) 안 처음 본 수집 → 마지막 수집 사이 (승+무+패) 증가 ÷ 날 수 · "
                              f"하루 FC = 시즌 FC 추정 범위(챔스 이상 승리 {self._champ_fc_text()}) ÷ 시즌 시작부터 날 수 · 승률 = 시즌 승÷전체"
                              + (f" · 팀컬러 {label}" if label else "") + (f" · 포메이션 {c.formation}" if c.formation else ""))
        if emblems:
            loader = IconLoader([("emblem", key, url) for _i, key, url in emblems], self._icon_dir)
            slots = {key: [self.top3_cards[i].emblem for i, k, _u in emblems if k == key] for _i, key, _u in emblems}
            loader.loaded.connect(lambda _k, key, path, m=slots: self._put_top3_emblem(m.get(key, []), path))
            loader.finished.connect(lambda ld=loader: self._icon_loaders.remove(ld) if ld in self._icon_loaders else None)
            self._top3_icon_loader = loader
            self._icon_loaders.append(loader)
            loader.start()

    @staticmethod
    def _put_top3_emblem(labels: list, path: str) -> None:
        pm = QPixmap(path) if path else QPixmap()
        for lb in labels:
            if not pm.isNull():
                lb.setPixmap(pm.scaledToHeight(config.EMBLEM_HEAD_PX, Qt.TransformationMode.SmoothTransformation))
            lb.setVisible(not pm.isNull())

    def _render_champ_games(self) -> None:
        """67 R5 — 챔피언스 달성 판수. 대시보드 H5(club_head.champ_median)와 같은 행·같은 숨김 — 관문 없음(익명 표 · H5 와 같게)."""
        cg = self._rank_read(core.champ_games)
        self.champ_data = cg
        show = cg is not None and cg.state == "ok" and cg.n > 0
        self.champ_box.setVisible(cg is not None and cg.state != "no_table")
        if cg is None or cg.state == "no_table":
            return
        if not show:
            self.lb_champ_note.setText("모으는 중입니다. 랭킹 수집의 사람별 처리가 돌면 이 시즌 첫 챔피언스까지의 판수를 셉니다.")
            self.champ_hist.set_data([], 1, [])
            self.champ_value_list.set_rows([])
            return
        if cg.hidden:
            self.lb_champ_note.setText("이번 시즌은 판수 기록이 시즌 시작보다 늦게 시작돼 보이지 않습니다. 다음 시즌부터 처음부터 셉니다.")
            self.champ_hist.set_data([], 1, [])
            self.champ_value_list.set_rows([])
            return
        self.lb_champ_note.setText(
            f"이번 시즌 챔피언스에 처음 닿기까지 판수 · {cg.n:,}명 · 빠른 10% {cg.p10:,.0f}판 · 중앙값 {cg.p50:,.0f}판 · "
            f"느린 10% {cg.p90:,.0f}판 · {config.R5_HIST_MAX:,}판 넘으면 마지막 칸")
        bins = [lo for lo, _n in cg.hist]
        marks = [(cg.p10, "빠른 10%", T.CHART_NEUTRAL, True),
                 (cg.p50, "중앙값", T.CHART_LINE, False), (cg.p90, "느린 10%", T.CHART_NEUTRAL, True)]
        self.champ_hist.set_data(bins, config.R5_HIST_BIN, [n for _lo, n in cg.hist], "구단주",
                                 marks=[m for m in marks if m[0] <= config.R5_HIST_MAX + config.R5_HIST_BIN],
                                 open_last=True)
        rows = []
        for b, n, med in cg.by_value:
            name = self._bin_label(b) if b is not None else "모름"
            rows.append(AvgBar(name, med, f"{med:,.0f}판" if med is not None else "—", f"{n:,}명", key=name))
        self.champ_value_list.set_rows(rows, base=cg.p50)
        self.champ_value_list.setToolTip("구단가치는 챔피언스에 닿은 때 값 · 칸 경계는 마지막 수집의 구단가치 분포(구단가치 탭과 같은 칸) · "
                                         "가운데 점선 = 전체 중앙값 · 막대 길이 = 중앙값과의 차이 · 적을수록(왼쪽) 빨리 닿았다")

    def _draw_trend(self, key: str, title: str, series: list[tuple[str, list]], dates: list, fmt: str,
                    axis_name: str) -> None:
        """첫 계열은 실선(면), 나머지는 점선 — 이름은 제목 줄(실선)과 점선 오른쪽 끝 글자로."""
        chart = self.rtrend_charts[key]
        series = [(name, vals) for name, vals in series if any(x is not None for x in vals)]
        if not series:
            chart.set_data([])
            self.rtrend_titles[key].setText(title)
            return
        main_name, main = series[0]
        pts = [(d.strftime("%m/%d"), x, None) for d, x in zip(dates, main) if x is not None]
        xd = [d for d, x in zip(dates, main) if x is not None]
        colors = list(T.CHART_CATS)
        refs = [(name, [(d, x) for d, x in zip(dates, vals) if x is not None], colors[i % len(colors)])
                for i, (name, vals) in enumerate(series[1:])]
        allv = [x for _n, vals in series for x in vals if x is not None]
        axis = (charts.Axis.share(allv) if axis_name == "비율"
                else charts.Axis.fit(allv, fmt=fmt, name=axis_name))
        chart.set_data(pts, axis=axis, avg=False, x_dates=xd, ref_series=refs)
        self.rtrend_titles[key].setText(f"{title} · 실선 {main_name}")

    # ── 랭킹 추이 [메타 변화](2.3.1 B1) · [점수 분포](B5) — rank.db 영구 집계, 요청 0 ─────────────
    # 67 R7 — 표 둘 → 사용 증가 순 줄 목록 둘(변화 색 · 사람 수 증감은 보조 글)
    def _build_meta_trend_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.lb_meta_note = self._note_label()
        top.addWidget(self.lb_meta_note, 1)
        top.addStretch(0)   # 글이 숨어도(78 ①) 콤보가 오른쪽에 남게
        top.addWidget(QLabel("순위 구간"))
        self.cb_meta_tier = NoScrollComboBox()
        for label, tier in self.TREND_TIERS:
            self.cb_meta_tier.addItem(label, tier)
        self.cb_meta_tier.currentIndexChanged.connect(lambda _i: self._invalidate("metatrend"))
        top.addWidget(self.cb_meta_tier)
        top.addWidget(QLabel("포메이션"))
        self.cb_meta_form = self._formation_combo("metatrend")   # N6 묶기(2.4.1)
        top.addWidget(self.cb_meta_form)
        v.addLayout(top)
        row = QHBoxLayout()
        self.meta_lists: dict[str, MetricRowList] = {}
        self.meta_titles: dict[str, QLabel] = {}
        for kind, name in (("team_color", "팀컬러"), ("formation", "포메이션")):
            box = QVBoxLayout()
            title = QLabel(name)
            title.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            lst = MetricRowList()
            box.addWidget(title)
            box.addWidget(lst, 1)
            row.addLayout(box, 1)
            self.meta_lists[kind], self.meta_titles[kind] = lst, title
        v.addLayout(row, 1)
        self.meta_trend: rankcollect.MetaTrend | None = None   # 테스트가 본다
        return w

    @staticmethod
    def meta_rise_order(rows: list) -> list:
        """사용 증가 순(변화 %p 큰 것부터) — 같으면 지금 인원 순."""
        return sorted(rows, key=lambda r: (-r.diff_pp, -r.now_n, r.key or ""))

    def _meta_icon(self, kind: str, label: str) -> tuple:
        if kind == "team_color":
            return self._emblem_icon(label)
        key = formation_key(label)
        return ("formation", key) if key else ()

    @staticmethod
    def meta_avg_cell(avg, key: tuple) -> MetricCell:
        """110 U10 — 쓰는 사람 평균 점수 − 구간 전체 평균. 칸에는 지금 값, 말풍선에 지난주 → 지금. 두 칸을 따로 두면 1280 폭에서
        두 목록이 나란히 선 자리에 이름이 안 들어가서 한 칸으로 합쳤습니다. 원본이 없거나 지난주가 다른 시즌이면 그쪽을 비웁니다."""
        def one(diffs, ok):
            if not ok:
                return "—"
            d = diffs.get(key)
            return "—" if d is None else f"{d:+,.0f}점"
        now, then = one(avg.now, avg.now_ok), one(avg.then, avg.then_ok)
        why = "" if avg.then_ok else " 지난주는 원본 보관 기간이 지났거나 지난 시즌이라 비웠습니다."
        if not avg.now_ok:
            why = " 원본 보관 기간이 지났습니다."
        return MetricCell(now, "점수 차", tip=f"쓰는 사람 평균 점수에서 같은 순위 구간 전체 평균을 뺀 값입니다. 지난주 {then} → 지금 {now}.{why}")

    @staticmethod
    def meta_spark(trend, kind: str, key: str) -> tuple:
        """110 U10 — 비교 창 안 스냅숏마다 이 칸을 쓰는 사람 비율(%) — 7일 추이 선. 점이 둘 미만이면 빈 튜플."""
        counts, totals = trend.series.get(kind, {}).get(key), trend.totals.get(kind)
        if not counts or not totals:
            return ()
        return tuple(n * 100 / t if t else 0.0 for n, t in zip(counts, totals))

    def _render_meta_trend(self) -> None:
        trend = rankcollect.MetaTrend()
        tier = self.cb_meta_tier.currentData() or 200
        try:
            rconn = rankcollect.open_rank_db_ro()
            if rconn is not None:
                try:
                    trend = core.meta_trend(rconn, tier)
                finally:
                    rconn.close()
        except sqlite3.Error:
            pass
        how = self.cb_meta_form.currentData() or "raw"
        minor = self._minor_formations() if how == "minor" else frozenset()
        trend = core.group_meta(trend, how, minor)
        self.meta_trend = trend
        avg = core.MetaAvg()
        if not trend.collecting:    # 110 U10 — 원본 두 회차를 같은 읽기 연결에서(14일 보관 안일 때만 값이 있다)
            try:
                rconn = rankcollect.open_rank_db_ro()
                if rconn is not None:
                    try:
                        avg = core.meta_avg_elo(rconn, trend, tier, how, minor)
                    finally:
                        rconn.close()
            except sqlite3.Error:
                pass
        self.meta_avg = avg          # 테스트가 본다
        if trend.collecting:
            self._set_status(self.lb_meta_note,
                "모으는 중입니다. 하루 한 번 수집하며, 같은 시즌 스냅숏이 3일치 넘게 쌓이면 비교합니다." if config.RANK_COLLECT else
                self.rank_off_note("메타 변화를 보여 줍니다"))
            for kind, lst in self.meta_lists.items():
                lst.set_rows([])
                self.meta_titles[kind].setText("팀컬러" if kind == "team_color" else "포메이션")
            return
        days = round(trend.days or 0)
        self._set_status(self.lb_meta_note)   # 78 ① 리뷰 — 50줄 표 밖이었던 같은 꼴의 설명(실측 날엔 "모으는 중"이었다)
        for kind, lst in self.meta_lists.items():
            self.meta_titles[kind].setText(f"{'팀컬러' if kind == 'team_color' else '포메이션'}: {days}일 전 대비")
            rows = self.meta_rise_order(trend.rows.get(kind) or [])
            out = []
            for r in rows:
                name = r.key or core.blank_label(kind, how if kind == "formation" else "raw")
                out.append(MetricRow(name, f"{r.now_n - r.then_n:+,}명 ({r.then_n:,} → {r.now_n:,})", (
                    MetricCell(f"{r.now_pct:.1f}%", "지금"),
                    MetricCell(f"{r.then_pct:.1f}%", "그때"),
                    MetricCell(f"{r.diff_pp:+.1f}%p", "변화", delta_color(r.diff_pp)),
                    self.meta_avg_cell(avg, (kind, r.key))),
                    icon=self._meta_icon(kind, name), dim=r.thin, key=r.key,
                    spark=self.meta_spark(trend, kind, r.key)))
            lst.set_rows(out)
            self._start_list_icons(lst)

    ELO_DIST_COMPARE = [("7일 전", "7d"), ("시즌 첫 스냅숏", "season"), ("비교 없음", "none")]

    def _build_elo_dist_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.lb_edist_note = self._note_label()
        top.addWidget(self.lb_edist_note, 1)
        top.addStretch(0)
        top.addWidget(QLabel("비교"))
        self.cb_edist_cmp = NoScrollComboBox()
        for label, key in self.ELO_DIST_COMPARE:
            self.cb_edist_cmp.addItem(label, key)
        self.cb_edist_cmp.currentIndexChanged.connect(lambda _i: self._invalidate("elodist"))
        top.addWidget(self.cb_edist_cmp)
        v.addLayout(top)
        self.edist_chart = charts.HistogramChart()
        v.addWidget(self.edist_chart, 1)
        self.elo_dist: rankcollect.EloHist | None = None   # 테스트가 본다
        self.elo_dist_marker: tuple | None = None
        return w

    def _render_elo_dist(self) -> None:
        hist = rankcollect.EloHist()
        try:
            rconn = rankcollect.open_rank_db_ro()
            if rconn is not None:
                try:
                    hist = core.elo_hist_series(rconn, self.cb_edist_cmp.currentData() or "7d")
                finally:
                    rconn.close()
        except sqlite3.Error:
            pass
        self.elo_dist = hist
        if not hist.bins:
            self._set_status(self.lb_edist_note,
                "모으는 중입니다. 다음 랭킹 수집부터 점수 분포를 그립니다." if config.RANK_COLLECT else
                "랭킹 수집을 켜면 하루 한 번 1만 명 점수 분포를 그립니다. [정보]에서 켤 수 있습니다.")
            self.edist_chart.set_data([], 1, [])
            self.elo_dist_marker = None
            return
        width = hist.bin_width
        keys = sorted(set(hist.bins) | set(hist.cmp))
        bins = list(range(int(keys[0]), int(keys[-1]) + width, width))
        main = [hist.bins.get(b, 0) for b in bins]
        cmp = [hist.cmp.get(b, 0) for b in bins] if hist.cmp else None
        marks = [(e, f"{r:,}위", T.CHART_AXIS, True) for r, e in sorted(hist.cuts.items())]
        series = self._elo.get(self._ouid) if self._ouid else None
        marker = core.elo_marker(series.rows if series is not None else [], hist)
        self.elo_dist_marker = marker
        note = []   # 78 ① — 상태(비교 스냅숏 없음 · 1만 위 밖)만
        if cmp is None and self.cb_edist_cmp.currentData() != "none":
            note.append("비교할 스냅숏이 아직 없습니다")
        if marker is not None:
            elo, _when = marker
            name = self._nick or "검색한 계정"
            marks.append((elo, f"{name} {elo:,.0f}", T.CHART_CATS[1], False))
            if elo < bins[0]:
                note.append(f"{name} 은 1만 위 밖")
        self._set_status(self.lb_edist_note, " · ".join(note))
        self.edist_chart.set_data(bins, width, main, "지금", cmp, self.cb_edist_cmp.currentText(), marks,
                                  faint_first=True)

    # ── 110 R1 [랭커 픽 › 비슷한 랭커] — 같은 포메이션 · 같은 팀컬러 두 목록(산출 기준 화면과 같은 꼴 · 교집합이 아니다) ─────
    SIM_TITLES = {"formation": "같은 포메이션", "color": "같은 팀컬러"}

    # ── 110 ④ 랭커의 저장 전술 — 누를 때만 · 저장하지 않는다(tactics 머리말) ─────────
    def _tactic_running(self) -> bool:
        return any(self._bg_running(w) for w in self._tactic_workers)

    def _tactic_lookup(self, sn: int | None, nick: str) -> tuple:
        """랭킹 1만 위 안에서 찾기 → core.tactic_target 의 (상태, 번호, 순위). 첫 수집 전(파일 없음)과 잠김은 글이 다르다."""
        return (self._rank_read(lambda c: core.tactic_target(c, sn, nick))
                or ("dbbusy" if config.RANK_DB_PATH.exists() else "noraw", None, None))

    def _open_tactic(self, nick: str, sn: int | None = None, ouid: str | None = None, details=None) -> None:
        """창을 여는 한 길([비슷한 랭커]는 번호로 · [구단주 비교]는 닉네임과 받은 상세로). 받는 중인 같은 사람이면 창을 앞으로만."""
        dlg = self._tactic_dialog
        if dlg is None:
            dlg = self._tactic_dialog = TacticDialog(self)
            dlg.finished.connect(self._on_tactic_closed)
        if self._held_by_clearing(TacticLoader):
            found = ("clearing", None, None)
        else:
            found = self._tactic_lookup(sn, nick)
        state, sn, rank = found
        now = self._tactic_target
        if state == "ok" and now is not None and now.sn == sn and (self._tactic_wait or self._tactic_loader is not None):
            dlg.front()
            return
        self._tactic_halt()
        dlg.open_for(nick, rank)
        if state == "ok":
            self._tactic_target = tactics.Target(sn, nick, ouid, details)
            self._start_tactic()
        else:
            dlg.show_state(state)
        dlg.front()

    def _start_tactic(self) -> bool:
        """지금 창의 사람으로 받기 시작 → 로더를 띄웠나. 앞 로더가 아직 돌면 표시만 하고, 끝나면(finished) 다시 여기로 온다(동시에 하나)."""
        self._tactic_wait = False
        target, dlg = self._tactic_target, self._tactic_dialog
        if target is None or self._quitting:
            return False
        if self._held_by_clearing(TacticLoader):
            why = "clearing"
        elif self._search_busy():
            why = "busy"
        elif target.details is None and not config.API_KEY:
            why = "nokey"
        else:
            why = config.tactic_block()
        if why:
            dlg.show_state(why)
            return False
        if self._tactic_running():
            self._tactic_wait = True
            dlg.show_waiting()
            return False
        self._yield_trades()
        ld = TacticLoader(self._api, target, dict(self._tactic_cache))
        ld.progress.connect(lambda n, m, ld=ld: self._on_tactic_progress(ld, n, m))
        ld.done.connect(lambda res, ld=ld: self._on_tactic_done(ld, res))
        ld.finished.connect(lambda ld=ld: self._on_tactic_finished(ld))
        self._tactic_loader = ld   # start 전에 — 신호가 바로 와도(테스트가 run 으로 바꿔 끼운다)
        # 창을 닫거나 다른 사람을 열어도 run 이 끝날 때까지는 여기서 쥔다(도는 QThread 를 놓으면 프로세스가 죽는다)
        self._tactic_workers = [x for x in self._tactic_workers if x.isRunning()] + [ld]
        dlg.show_progress(0, None)
        ld.start()
        if ld.blocked:
            self._tactic_loader = None
            dlg.show_state("clearing")
            return False
        return True

    def _on_tactic_progress(self, ld, n: int, m) -> None:
        if ld is self._tactic_loader:
            self._tactic_dialog.show_progress(n, m)

    def _on_tactic_done(self, ld, res) -> None:
        if ld is not self._tactic_loader:
            return   # 닫았거나 다른 사람으로 바꾼 뒤 늦게 온 결과 — 화면에도 기억에도 쓰지 않는다
        if res.state in tactics.FINAL_STATES and res.match_id:
            self._tactic_cache[(ld.target.sn, res.match_id, ld.day)] = res
        self._tactic_dialog.show_result(res)

    def _on_tactic_finished(self, ld) -> None:
        ld.ended = True
        if self._tactic_loader is ld:
            self._tactic_loader = None
        if self._quitting:
            return
        if self._tactic_wait and self._start_tactic():
            return
        self.start_trades()               # 양보시킨 것들을 잇는다(비교가 끝날 때와 같은 차례)
        self.start_visible_api_loader()

    def _tactic_halt(self) -> None:
        """창의 사람을 놓는다 — 도는 것에 멈춤 요청 · 기다리던 것 취소(기다리지 않는다). 대상은 비교한 상대의 경기 상세를 쥔다."""
        self._tactic_wait, self._tactic_target = False, None
        ld, self._tactic_loader = self._tactic_loader, None
        if ld is not None:
            ld.cancel()

    def _on_tactic_closed(self, *_args) -> None:
        self._tactic_halt()
        self._tactic_dialog.clear_body()

    def _tactic_drop(self) -> None:
        """받아 둔 것·도는 것·열린 창을 모두 놓는다(수집·홈페이지 데이터 끔 · 기록 지우기 · 메모리 내려놓기)."""
        self._tactic_halt()
        self._tactic_cache.clear()
        dlg = self._tactic_dialog
        if dlg is not None and shiboken6.isValid(dlg):
            dlg.done(0)                   # 숨은 창도 비운다(close 는 숨은 창에 finished 를 내지 않는다)

    def _on_tactic_notice(self) -> None:
        """창의 [안내 보기] — 동의했으면 그 자리에서 이어 받고, 거절했으면 같은 글이 남는다."""
        self.ask_notice_update(parent=self._tactic_dialog)
        self._start_tactic()

    def _refresh_tactic_buttons(self) -> None:
        """단추 둘 — 홈페이지 데이터나 수집이 꺼졌으면 끄고 말풍선에 까닭(안내 동의 전이면 켜 두고 창에서 묻는다 · U7)."""
        why = config.tactic_block()
        off = notice.TACTIC_TEXTS[why] if why in ("off_web", "off_collect") else ""
        picked = self._sim_pick is not None
        self.btn_sim_tactic.setEnabled(picked and not off)
        self.btn_sim_tactic.setToolTip(off or ("" if picked else "목록에서 랭커를 먼저 고르세요."))
        state = self._compare_tactic[0] if self._compare_tactic else ""
        self.btn_compare_tactic.setEnabled(state == "ok" and not off)
        self.btn_compare_tactic.setToolTip(off or ("" if state in ("", "ok") else notice.TACTIC_TEXTS[state]))

    def _on_similar_selected(self, kind: str) -> None:
        """한쪽 목록에서 고르면 다른 쪽 선택을 지운다 — 어느 랭커를 여는지 하나뿐이게."""
        idx = self.sim_lists[kind].selectionModel().selectedIndexes()
        row = idx[0].data(ROW_ROLE) if idx else None
        self._sim_pick = row.key if row is not None and isinstance(row.key, tuple) else None
        if self._sim_pick is not None:
            for other, lst in self.sim_lists.items():
                if other != kind:
                    sm = lst.selectionModel()
                    sm.blockSignals(True)
                    sm.clear()            # 선택과 지금 줄(키보드) 둘 다
                    sm.blockSignals(False)
                    lst.viewport().update()
        self._refresh_tactic_buttons()

    def _sim_unpick(self) -> None:
        """줄을 다시 채웠다 — 고른 줄이 사라졌다(모델을 다시 채우면 선택 신호가 오지 않는다)."""
        self._sim_pick = None
        self._refresh_tactic_buttons()

    def _on_similar_tactic(self) -> None:
        if self._sim_pick is not None:
            sn, nick = self._sim_pick
            self._open_tactic(nick, sn=sn)

    def _refresh_compare_tactic(self, nick: str = "") -> None:
        """비교 상대의 저장 전술을 볼 수 있나 — nick 은 넥슨이 준 지금 닉네임(입력한 글자가 아니다 · 옛 닉네임이면 남의 번호다)."""
        self._compare_tactic = None
        if nick:
            self._compare_tactic = (self._tactic_lookup(None, nick)[0], nick)
        self._refresh_tactic_buttons()

    def _on_compare_tactic(self) -> None:
        last = self._compare_last
        if self._compare_tactic is None or last is None or last[4]:
            return
        _nick, _matches, ouid, details, _state = last
        # 앞 몇 판만 — 대상이 비교 상세 전부(수백 MB)를 쥐지 않게
        self._open_tactic(self._compare_tactic[1], ouid=ouid, details=tuple(details[:config.TACTIC_RECENT]))

    def _build_similar_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        head = QHBoxLayout()
        self.lb_sim_note = self._note_label()
        head.addWidget(self.lb_sim_note, 1)
        head.addStretch(0)
        self.btn_sim_tactic = QPushButton("전술 보기")
        self.btn_sim_tactic.setStyleSheet(T.OUTLINE_BUTTON_QSS)
        self.btn_sim_tactic.clicked.connect(self._on_similar_tactic)
        head.addWidget(self.btn_sim_tactic)
        v.addLayout(head)
        row = QHBoxLayout()
        self.sim_lists: dict[str, MetricRowList] = {}
        self.sim_titles: dict[str, QLabel] = {}
        for kind, name in self.SIM_TITLES.items():
            box = QVBoxLayout()
            title = QLabel(name)
            title.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            lst = MetricRowList()
            lst.activated.connect(self._on_similar_activated)   # 두 번 누르면 그 랭커로 구단주 비교(R3 와 같은 길)
            lst.selectionModel().selectionChanged.connect(lambda _on, _off, k=kind: self._on_similar_selected(k))
            box.addWidget(title)
            box.addWidget(lst, 1)
            row.addLayout(box, 1)
            self.sim_lists[kind], self.sim_titles[kind] = lst, title
        v.addLayout(row, 1)
        return w

    def _sim_reset(self) -> None:
        """읽어 둔 단계표·ouid 를 버린다. 읽는 중이던 로더는 결과를 안 내게 멈춘다(낡은 ouid 가 지운 뒤에 들어오지 않게)."""
        self._sim_inputs = None
        ld, self._sim_loader = self._sim_loader, None
        if ld is not None and ld.isRunning():
            ld.cancel()

    def _start_similar_loader(self) -> bool:
        """작업 스레드로 단계표를 읽는다 → False 면 지우는 중이라 못 띄웠다."""
        w = SimilarLoader()
        w.ready.connect(self._on_similar_inputs)
        self._sim_loader = w   # start 전에 — 신호가 바로 와도(테스트가 run 으로 바꿔 끼운다) 끝난 로더를 다시 쥐지 않게
        # _sim_reset·_on_similar_inputs 가 _sim_loader 를 놓아도 run 이 끝날 때까지는 여기서 쥔다
        self._sim_workers = [x for x in self._sim_workers if x.isRunning()] + [w]
        w.start()
        if w.blocked:
            self._sim_loader = None
            return False
        return True

    def _on_similar_inputs(self, payload) -> None:
        self._sim_inputs = payload
        self._sim_loader = None
        self._invalidate("similar")

    def _sim_clear(self, note: str) -> None:
        self.similar = None
        self._set_status(self.lb_sim_note, note)
        for kind, lst in self.sim_lists.items():
            lst.set_rows([])
            self.sim_titles[kind].setText(self.SIM_TITLES[kind])
        self._sim_unpick()

    @staticmethod
    def _sim_count_text(n: int, shown: int) -> str:
        return f"{n:,}명" if n <= shown else f"{n:,}명 중 {shown:,}명"

    def _my_color_emblem(self, c, table) -> tuple:
        """내 (프로필 번호, 주 팀컬러 이름, 엠블럼 키) — [비슷한 랭커]와 대시보드 머리 줄(110 B3)이 같은 출처를 쓴다(rankmeta.my_emblem 순서).
        rank.db 연결 c 로 읽고 fifa.db 는 열지 않는다. table 이 None 이면 단계표 둘째 출처만 빠진다."""
        sn = core.find_sn(c, getattr(self._rank, "profile_sn", None), self._nick)
        color = self._my_color(rankerpick.top_rankers(c, limit=config.RANK_TIERS[-1])[1]) or ""
        label = self._team_colors.get(self._nick or "") or ""
        if teamcolor.name_of(label) != color:
            label = color   # 라벨(이름 · 강화)이 스냅숏 이름과 다른 팀컬러면 라벨로 엠블럼을 찾지 않는다
        return sn, color, core.my_emblem(c, sn, label, table)

    def _dash_emblem(self) -> tuple[str, str]:
        """대시보드 머리 줄 내 팀컬러 (엠블럼 키, 팀컬러 이름) — 못 찾으면 ("", 이름 또는 ""). 요청 0 · fifa.db 0(rank.db 읽기 전용만).
        1만 위 밖이면 rank.db 에 내 줄이 없어 읽어 둔 단계표(_sim_inputs)와 지금까지 본 팀컬러 지도(_emblem_label)만 남는다."""
        if not self._ouid:
            return "", ""
        table = self._sim_inputs[0] if self._sim_inputs else None
        got = self._rank_read(lambda c: self._my_color_emblem(c, table))
        color, key = (got[1], got[2]) if got else ("", "")
        if not color:
            color = teamcolor.name_of(self._team_colors.get(self._nick or "") or "")
        if not key and color:
            label = self._team_colors.get(self._nick or "") or color
            key = self._emblem_label.get(label) or self._emblem_label.get(color) or ""
        return key, color

    def _render_similar(self) -> None:
        if not config.RANK_COLLECT:
            self._sim_clear(self.rank_off_note("나와 비슷한 랭커를 보여 줍니다"))
            return
        if not self._ouid:
            self._sim_clear("먼저 내 계정을 검색해 주세요.")
            return
        inputs = self._sim_inputs
        if inputs is None:
            busy = (self._sim_loader is not None and self._sim_loader.isRunning()) or self._start_similar_loader()
            inputs = self._sim_inputs   # 로더가 바로 끝났으면(테스트) 이미 있다
            if inputs is None:
                if busy:
                    self._sim_clear("팀컬러 단계 정보를 읽는 중입니다.")
                    return
                inputs = (core.StepTable(), {})   # 기록을 지우는 중이라 못 읽었다 — 단계 정보 없이 그린다(저장하지 않는다)
        table = inputs[0]
        starters = self._my_latest_starters()
        form = core.formation_of(starters) if starters else ""

        def read(c):
            sn, color, emblem = self._my_color_emblem(c, table)
            return core.similar_rankers(c, table, form, color, emblem, me_sn=sn, me_nick=self._nick)

        res = self._rank_read(read)
        if res is None or res.at is None:
            self._sim_clear("랭킹 원본이 없습니다. 랭킹 수집이 켜져 있으면 다음 수집부터 보입니다.")
            return
        self.similar = res
        notes = []
        if not res.formation:
            notes.append("내 최근 경기를 찾지 못해 같은 포메이션 목록은 비어 있습니다.")
        if not res.color:
            notes.append("내 팀컬러를 알 수 없어 같은 팀컬러 목록은 비어 있습니다.")
        elif res.no_steps:
            notes.append("이 팀컬러의 단계 정보가 아직 없어 단계와 상관없이 보여 줍니다.")
        self._set_status(self.lb_sim_note, " ".join(notes))
        lists = {"formation": (res.same_formation, res.n_formation), "color": (res.same_color, res.n_color)}
        heads = {"formation": f"같은 포메이션 {res.formation}" if res.formation else self.SIM_TITLES["formation"],
                 "color": (f"같은 팀컬러 {res.color}" + ("" if res.no_steps else f" {config.R1_MIN_STEP}단계 이상")
                           if res.color else self.SIM_TITLES["color"])}
        for kind, (rows, n) in lists.items():
            self.sim_titles[kind].setText(f"{heads[kind]}: {self._sim_count_text(n, len(rows))}" if (res.formation if kind == "formation" else res.color)
                                          else heads[kind])
            self.sim_lists[kind].set_rows([self._similar_row(r, kind) for r in rows])
            self._start_list_icons(self.sim_lists[kind])
        self._sim_unpick()

    def _similar_row(self, r, kind: str) -> MetricRow:
        step_tip = f"{r.color} {r.step}단계" if r.step else ""
        cells = (MetricCell(f"{r.elo:,.0f}" if r.elo is not None else "—", "점수"),
                 MetricCell(f"{r.color_count}명" if r.color_count else "—", "팀컬러", tip=step_tip),
                 MetricCell(short_bp(r.value), "구단가치"))
        icon = self._emblem_icon(r.color) if kind == "formation" else self._meta_icon("formation", r.formation)
        return MetricRow(r.nick, r.color if kind == "formation" else r.formation, cells, rank=r.rank, icon=icon, key=(r.sn, r.nick))

    def _on_similar_activated(self, index) -> None:
        """두 번 누르면 그 랭커로 구단주 비교. 스냅숏에는 ouid 가 없어(snapshot_rows 열) 랭커 픽이 받아 둔 ranker_squads 에 있으면 그것으로
        열고(닉네임을 묻는 요청 0), 없으면 스냅숏 닉네임으로 지금 길(get_ouid 한 번)로 연다."""
        row = index.data(ROW_ROLE) if index.isValid() else None
        if row is None or not isinstance(row.key, tuple):
            return
        sn, nick = row.key
        ouid = self._sim_inputs[1].get(sn) if self._sim_inputs else None
        if not self.open_compare_for(nick, ouid):
            self._set_status(self.lb_sim_note, "구단주 비교를 받는 중입니다. 끝난 뒤 다시 눌러 주세요." if self.compare_busy()
                             else "먼저 내 계정을 검색해 주세요.")

    # ── 121 [랭커 픽 › 스펙업 순서] 화면 — 순서는 core.specup_plan(0.02초)이라 설정을 바꾸면 다시 세기만 한다(요청 0 · 다시 읽기 0) ──
    SPECUP_LINES = (("공격", "FW"), ("미드", "MF"), ("수비", "DF"), ("GK", "GK"))
    SPECUP_WHY = {"same_player": "선발의 다른 자리에 있는 선수", "color_unknown": "팀컬러를 아직 모름", "color_out": "팀컬러를 받지 못함",
                  "salary_unknown": "급여를 아직 모름", "ovr_pos": "그 자리 OVR을 모름", "ovr_none": "그 자리 OVR을 모름",
                  "ovr_grade": "강화 단계를 모름", "price": "시세를 모름"}
    SPECUP_MANUAL_SETTING = "specup/manual"

    def _build_specup_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.lb_specup_note = self._note_label()
        self.btn_specup_notice = QPushButton("안내 보기")
        self.btn_specup_notice.clicked.connect(lambda _c=False: self.ask_notice_update())
        self.btn_specup_notice.setVisible(False)
        row.addWidget(self.lb_specup_note, 1)
        row.addWidget(self.btn_specup_notice)
        v.addLayout(row)
        self.lb_specup_base = QLabel("")
        self.lb_specup_base.setWordWrap(True)
        v.addWidget(self.lb_specup_base)

        row = QHBoxLayout()
        self.specup_lines: dict[str, QPushButton] = {}
        for name, line in self.SPECUP_LINES:
            chip = chip_toggle(name)
            chip.setChecked(True)
            chip.setToolTip("끄면 이 줄의 카드는 순서에서 뺍니다.")
            chip.toggled.connect(lambda _on: self._specup_redraw())
            self.specup_lines[line] = chip
            row.addWidget(chip)
        row.addSpacing(8)
        self.chip_specup_more = chip_toggle("12·13강 포함")
        self.chip_specup_more.toggled.connect(lambda _on: self._specup_redraw())
        row.addWidget(self.chip_specup_more)
        row.addSpacing(8)
        row.addWidget(QLabel("묶음"))
        self.cb_specup_chunk = ChoiceChips(list(config.SPECUP_CHUNK.items()))
        self.cb_specup_chunk.setToolTip("많이로 두면 싼 카드를 거치는 걸음을 건너뛰고 뒤 카드를 바로 사는 칸으로 더 묶습니다.")
        self.cb_specup_chunk.currentIndexChanged.connect(lambda _i: self._specup_redraw())
        row.addWidget(self.cb_specup_chunk)
        row.addSpacing(8)
        self.chip_specup_mine = chip_toggle("내 구단가치 구간만 진하게")
        self.chip_specup_mine.toggled.connect(lambda _on: self._specup_redraw())
        row.addWidget(self.chip_specup_mine)
        self.chip_specup_legend = chip_toggle("?")
        self.chip_specup_legend.setToolTip("테두리 색이 뜻하는 구단가치 구간을 보여 줍니다.")
        self.chip_specup_legend.setAccessibleName("테두리 색 범례")
        self.chip_specup_legend.toggled.connect(lambda on: self.lb_specup_legend.setVisible(on))
        row.addWidget(self.chip_specup_legend)
        row.addStretch(1)
        v.addLayout(row)

        row = QHBoxLayout()
        self.ed_specup_budget = QLineEdit()
        self.ed_specup_budget.setPlaceholderText("예산(예: 30억)")
        self.ed_specup_budget.setMaximumWidth(180)
        self.ed_specup_budget.setToolTip("순서대로 사다가 예산이 모자라 멈추는 칸까지 진하게 보여 줍니다. 쓰던 카드를 판 값은 더하지 않습니다.\n"
                                         "그 예산으로 낼 수 있는 가장 좋은 조합을 찾은 것은 아닙니다.")
        self.ed_specup_budget.textChanged.connect(lambda _t: self._specup_redraw())
        row.addWidget(self.ed_specup_budget)
        self.lb_specup_budget = QLabel("")
        self.lb_specup_budget.setWordWrap(True)
        row.addWidget(self.lb_specup_budget, 1)
        v.addLayout(row)
        row = QHBoxLayout()
        self.ed_specup_name = QLineEdit()
        self.ed_specup_name.setPlaceholderText("선수 이름")
        self.ed_specup_name.setMaximumWidth(180)
        self.cb_specup_card = IconCombo(config.SPECUP_COMBO_CHARS)
        self.ed_specup_name.textChanged.connect(lambda _t: self._refresh_card_candidates(self.ed_specup_name, self.cb_specup_card))
        self._watch_name_ime(self.ed_specup_name, self.cb_specup_card)
        self.btn_specup_add = QPushButton("넣기")
        self.btn_specup_add.setToolTip(f"랭커 {config.SPECUP_MIN_USERS}명 넘게 쓰지 않는 카드도 순서에 넣습니다. 팀컬러와 급여는 그대로 봅니다.")
        self.btn_specup_add.clicked.connect(lambda _c=False: self._on_specup_add())
        self.cb_specup_manual = IconCombo(config.SPECUP_COMBO_CHARS)
        self.btn_specup_drop = QPushButton("빼기")
        self.btn_specup_drop.clicked.connect(lambda _c=False: self._on_specup_drop())
        for wd in (self.ed_specup_name, self.cb_specup_card, self.btn_specup_add, self.cb_specup_manual, self.btn_specup_drop):
            row.addWidget(wd)
        row.addStretch(1)
        v.addLayout(row)
        self.cb_specup_manual.setVisible(False)
        self.btn_specup_drop.setVisible(False)

        self.lb_specup_legend = QLabel(self._specup_legend_html())
        self.lb_specup_legend.setTextFormat(Qt.TextFormat.RichText)
        self.lb_specup_legend.setWordWrap(True)
        self.lb_specup_legend.setToolTip(glossary.tip("specup_band"))
        self.lb_specup_legend.setVisible(False)
        v.addWidget(self.lb_specup_legend)
        self.specup_grid = SpecupGrid()
        self.specup_grid.setAccessibleName("스펙업 순서")
        self.specup_grid.setMinimumHeight(2 * self.specup_grid.cell_delegate.cell_size(self.specup_grid.font()).height())
        self.specup_grid.activated.connect(self._on_specup_activated)
        v.addWidget(self.specup_grid, 1)
        self._specup_manual = self._load_specup_manual()
        self._specup_plan: core.SpecPlan | None = None   # 테스트가 본다
        return w

    @staticmethod
    def _specup_band_text(band: int) -> str:
        edges = config.SPECUP_VALUE_EDGES
        if band == 0:
            return f"{ranker.format_team_value(edges[0])} 미만"
        if band >= len(edges):
            return f"{ranker.format_team_value(edges[-1])} 이상"
        return f"{ranker.format_team_value(edges[band - 1])}~{ranker.format_team_value(edges[band])}"

    @classmethod
    def _specup_legend_html(cls) -> str:
        return " ".join(f'<span style="white-space:nowrap;"><span style="color:{c};">■</span>&nbsp;{cls._specup_band_text(i)}&nbsp;&nbsp;</span>'
                        for i, c in enumerate(T.SPECUP_BAND))

    def _load_specup_manual(self) -> tuple[int, ...]:
        try:
            raw = str(self._settings().value(self.SPECUP_MANUAL_SETTING, "") or "")
        except Exception:  # noqa: BLE001 — 설정을 못 읽어도 화면은 떠야 한다
            return ()
        got = [int(x) for x in raw.split(",") if x.strip().isdigit()]
        return tuple(dict.fromkeys(got))[:config.SPECUP_MANUAL_MAX]

    def _set_specup_manual(self, ids: tuple[int, ...]) -> None:
        self._specup_manual = ids
        s = self._settings()
        s.setValue(self.SPECUP_MANUAL_SETTING, ",".join(str(x) for x in ids))

    def _on_specup_add(self) -> None:
        sp = self.cb_specup_card.currentData()
        if not isinstance(sp, int):
            self.lb_specup_budget.setText("선수 이름을 넣고 카드를 고르세요.")
            return
        if sp in self._specup_manual:
            return
        if len(self._specup_manual) >= config.SPECUP_MANUAL_MAX:
            self.lb_specup_budget.setText(f"직접 넣은 카드는 {config.SPECUP_MANUAL_MAX}장까지입니다.")
            return
        self._set_specup_manual(self._specup_manual + (sp,))
        self.ed_specup_name.clear()
        self._specup_reset()   # 그 카드의 시세·카드 정보까지 다시 읽고, 모자라면 받는다

    def _on_specup_drop(self) -> None:
        sp = self.cb_specup_manual.currentData()
        self._set_specup_manual(tuple(x for x in self._specup_manual if x != sp))
        self._specup_redraw()   # 재료에 남은 시세는 다음에 읽을 때 빠진다

    def _on_specup_activated(self, index) -> None:
        cell = index.data(ROW_ROLE) if index.isValid() else None
        if cell is not None:
            self._show_player_info(cell.spid, cell.grade)

    def _specup_note(self) -> tuple[str, bool]:
        """(맨 위 상태 글, [안내 보기]를 보일지). 관문은 받기만 막는다 — 저장된 것으로 그린 순서표 위에 '새로 안 받는 까닭'을 한 줄."""
        texts = notice.SPECUP_TEXTS
        data, res = self._specup_data, self._specup_result
        if data is None:
            return texts["reading" if self._specup_loader is not None and self._specup_loader.isRunning() else "unread"], False
        parts = []
        if data.reason:
            if not config.RANK_COLLECT and data.reason in ("no_snapshot", "no_color", "few_rankers"):
                return texts["collect_off"], False
            parts.append(texts[data.reason])
            if not data.fetchable:
                return parts[0], False
        elif self._specup_plan is not None:
            if not self._specup_plan.steps:
                parts.append(texts["empty"])
            if (not self.chip_specup_more.isChecked()
                    and sum(s.state == core.SPECUP_SLOT_EMPTY for s in self._specup_plan.slots) >= config.SPECUP_HINT_EMPTY):
                parts.append(texts["more_grades"])
        button = False
        if config.notice_needed() or not config.WEB_DATA:
            parts.append(texts["web_off"])
        elif config.NOTICE_ACCEPTED < config.SPECUP_NOTICE_VERSION:
            parts.append(texts["notice"])
            button = True
        elif game_paused():
            parts.append(texts["game"])
        elif self._specup_fetching():
            parts.append(notice.specup_collecting(*self._specup_progress) if self._specup_progress else texts["checking"])
        elif res is not None and (res.error or res.stop in texts):
            parts.append(texts["error" if res.error else res.stop])
        return " ".join(parts), button

    def _specup_refresh_note(self) -> None:
        text, button = self._specup_note()
        self._set_status(self.lb_specup_note, text)
        self.btn_specup_notice.setVisible(button)

    def _specup_clear(self) -> None:
        """화면에 남은 닉네임·카드까지 비운다(지우기 · 메모리 내려놓기)."""
        self._specup_plan = None
        self.specup_grid.set_rows([])
        self.lb_specup_base.setText("")
        self.lb_specup_base.setToolTip("")
        self.lb_specup_budget.setText("")
        self._specup_refresh_note()

    def _render_specup(self) -> None:
        data = self._specup_data
        if data is None:
            if self._specup_loader is not None and self._specup_loader.isRunning():
                self._specup_refresh_note()   # 다시 읽는 동안은 보던 순서를 둔다(한 바퀴 받을 때마다 비었다 차지 않게)
            else:
                self._specup_clear()
            return
        self._specup_redraw()

    def _specup_redraw(self) -> None:
        """재료(_specup_data)로 순서를 다시 세우고 그린다 — 설정을 바꿀 때마다 여기로."""
        data = self._specup_data
        if data is None:
            return
        plan = None
        if not data.reason:
            grades = config.SPECUP_GRADES + (config.SPECUP_GRADES_MORE if self.chip_specup_more.isChecked() else ())
            lines = {ln for ln, chip in self.specup_lines.items() if chip.isChecked()}
            plan = core.specup_plan(data, grades=grades, ratio=self.cb_specup_chunk.currentData(), lines=lines,
                                    manual=self._specup_manual)
        self._specup_plan = plan
        self._specup_base_line(data, plan)
        self._specup_budget_line(plan)
        self._specup_manual_combo(plan)
        self.specup_grid.set_rows(self._specup_cells(data, plan) if plan is not None else [])
        self._specup_refresh_note()
        self._start_specup_faces()

    def _specup_base_line(self, data, plan) -> None:
        parts = [f"기준: {data.nickname}"] if data.nickname else []
        if data.color:
            parts.append(data.color)
        if data.value:
            parts.append(f"구단가치 {ranker.format_team_value(data.value)} BP")
        tips = []
        if data.taken_at:
            tips.append(f"팀컬러·구단가치·랭커: {basis_text(BASIS_FETCHED, data.taken_at)}")
        if plan is not None:
            parts.append(f"후보 랭커 {data.rankers:,}명")
            parts.append(f"카드 {len({c.spid for c in data.cands}):,}장")
            if plan.salary_now is not None:
                parts.append(f"급여 {plan.salary_now}/{config.SPECUP_SALARY_CAP}")
            if plan.why:
                parts.append(f"뺀 카드 {len(plan.why):,}장")
                by = Counter(self.SPECUP_WHY.get(why, why) for why in plan.why.values())
                tips.append("뺀 카드: " + ", ".join(f"{name} {n:,}장" for name, n in by.most_common()))
        self.lb_specup_base.setText(" · ".join(parts))
        self.lb_specup_base.setToolTip("\n".join(tips))

    def _specup_budget(self) -> tuple[int | None, bool]:
        """(예산 BP, 글이 있는데 못 읽었나)."""
        text = self.ed_specup_budget.text().strip()
        amount = core.enhance_parse_money(text) if text else None
        return amount, bool(text) and amount is None

    def _specup_budget_line(self, plan) -> None:
        amount, bad = self._specup_budget()
        if bad:
            self.lb_specup_budget.setText("금액을 읽지 못했습니다")
        elif amount is None or plan is None or not plan.steps:
            self.lb_specup_budget.setText("")
        else:
            cut = core.specup_budget_cut(plan.steps, amount)
            spent = plan.steps[cut - 1].spent if cut else 0
            self.lb_specup_budget.setText(f"{cut}번까지 {self._bp(spent)}, OVR +{sum(s.ovr_gain for s in plan.steps[:cut])}"
                                          if cut else f"첫 칸이 {self._bp(plan.steps[0].price)}라 예산이 모자랍니다")

    def _specup_manual_combo(self, plan) -> None:
        keep = self.cb_specup_manual.currentData()
        items = []
        for sp in self._specup_manual:
            state = self._specup_manual_state(sp, plan)
            name = f"{self._names.get(sp, str(sp))} {self._season_name(sp).split(' ')[0]}"
            items.append((f"{state}: {name}" if state else name, sp, ("season", core.season_id_of(sp))))   # 상태가 앞 — 칸이 좁아 뒤가 잘린다
        self.cb_specup_manual.set_icon_items(items)
        self.cb_specup_manual.setCurrentIndex(max(0, self.cb_specup_manual.findData(keep)) if items else -1)
        for i, (text, *_r) in enumerate(items):
            self.cb_specup_manual.setItemData(i, text, Qt.ItemDataRole.ToolTipRole)
        self.cb_specup_manual.setVisible(bool(items))
        self.btn_specup_drop.setVisible(bool(items))
        if items:
            self._start_list_icons(self.cb_specup_manual)

    def _specup_manual_state(self, sp: int, plan) -> str:
        if plan is None:
            return ""
        at = [i for i, s in enumerate(plan.steps, 1) if s.spid == sp]
        if at:
            return f"{at[0]}번"
        why = plan.why.get(sp)
        return self.SPECUP_WHY.get(why, why) if why else "순서 밖"

    def _specup_card_name(self, sp: int) -> str:
        return f"{self._names.get(sp, str(sp))} ({self._season_name(sp)})"

    def _specup_cells(self, data, plan) -> list[SpecCell]:
        amount, _bad = self._specup_budget()
        cut = core.specup_budget_cut(plan.steps, amount) if amount is not None else None
        value = data.value or 0
        mine = core.specup_value_band(value)
        only_mine = self.chip_specup_mine.isChecked()
        cells = []
        for i, s in enumerate(plan.steps, 1):
            slot = data.lineup[s.slot]
            band = core.specup_value_band(core.specup_band_value(s, value))
            cells.append(SpecCell(s.spid, s.grade, self._names.get(s.spid, str(s.spid)), i,
                                  self._positions.get(slot.po, str(slot.po)), slot.line, f"OVR +{s.ovr_gain}", price_bp(s.price), band,
                                  (cut is not None and i > cut) or (only_mine and band != mine),
                                  self._specup_tip(data, s, i, slot, band, i > 1 and s.per_eok > plan.steps[i - 2].per_eok)))
        for st in plan.slots:
            why = {core.SPECUP_SLOT_NO_OVR: "계산할 수 없음", core.SPECUP_SLOT_EMPTY: "살 카드 없음"}.get(st.state)
            if why is None or (st.slot.line in self.specup_lines and not self.specup_lines[st.slot.line].isChecked()):
                continue   # 꺼 둔 줄은 살 카드가 없는 것이 아니다
            pos = self._positions.get(st.slot.po, str(st.slot.po))
            tip = f"{pos} {self._specup_card_name(st.slot.spid)}" + (f" {st.slot.grade}강" if st.slot.grade else "")
            tip += ("\n이 카드의 OVR을 몰라 계산할 수 없습니다." if st.ovr is None
                    else f"\n지금 OVR {st.ovr}\n이보다 OVR이 높은 후보를 찾지 못했습니다.")
            cells.append(SpecCell(st.slot.spid, st.slot.grade, self._names.get(st.slot.spid, str(st.slot.spid)), None, pos,
                                  st.slot.line, "", why, None, False, tip))
        return cells

    def _specup_tip(self, data, s, order: int, slot, band: int, freed: bool) -> str:
        lines = [f"{order}번 · {self._positions.get(slot.po, str(slot.po))}", f"{self._specup_card_name(s.spid)} {s.grade}강"]
        was = self._specup_card_name(s.from_spid) + (f" {s.from_grade}강" if s.from_grade else "")
        lines.append(f"바꾸는 카드: {was}")
        lines.append(f"시세 {self._bp(s.price)}" + (f" ({s.price_on[5:10]} 기준)" if len(s.price_on) >= 10 else ""))
        lines.append(f"OVR +{s.ovr_gain}, 1억당 +{s.per_eok:.3f}")
        lines.append(f"여기까지 {self._bp(s.spent)}")
        lines.append(f"추천 구단가치 {self._specup_band_text(band)}")
        if s.salary_sum is not None:
            lines.append(f"산 뒤 팀 급여 {s.salary_sum}/{config.SPECUP_SALARY_CAP}")
        if freed:   # 앞 칸보다 1억당 OVR 이 높은데 뒤에 있다 — 급여나 같은 선수에 막혀 있던 칸(순서가 틀린 것처럼 보인다)
            lines.append("앞 칸을 사서 급여나 선수 자리가 나야 살 수 있습니다.")
        if s.chunk:
            lines.append(f"바로 사기: 싼 카드 {len(s.chunk)}장을 거치지 않습니다.")
        users = max((c.users for c in data.cands if c.spid == s.spid), default=0)
        if users:
            lines.append(f"같은 팀컬러 랭커 {users:,}명이 씁니다.")
        got = core.ranker_values(data.records.get((s.spid, slot.po)))
        if got is not None:
            n, _day, vals = got
            lines.append(f"랭커 경기당 골 {vals['골']:.2f}, 어시 {vals['어시']:.2f}, 태클 {vals['태클']:.2f} ({n:,}경기)")
        lines.append("사는 값만 셌습니다. OVR은 강화와 적응도 5까지 더하고 팀컬러와 특성을 뺀 값입니다.")
        return "\n".join(lines)

    def _start_specup_faces(self) -> None:
        """칸 얼굴 — 받은 것·이번 실행에 해 본 것은 다시 안 묻는다. 앞 로더는 물러나 종료 표(_retired_loaders)가 기다린다."""
        need = [sp for sp in dict.fromkeys(c.spid for c in self.specup_grid.rows())
                if self.specup_grid.icon("face", sp) is None and sp not in self._specup_faces_tried]
        if not need:
            return
        old = self._specup_face_loader
        if old is not None:
            self._retire_loaders([old])
        ld = ImageLoader(need, self._img_cache_dir)
        ld.loaded.connect(self._on_specup_face)
        ld.finished.connect(lambda ld=ld: self._on_specup_faces_end(ld))
        self._specup_face_loader = ld
        ld.start()

    def _on_specup_face(self, spid: int, path: str) -> None:
        self.specup_grid.put_face(spid, path)

    def _on_specup_faces_end(self, ld) -> None:
        if not ld.cancelled():
            self._specup_faces_tried.update(ld.sp_ids())

    # ── 랭커 메타 ② 스냅숏 읽기(2.4.1) — rank.db 원본 14일 · 영구 집계, 요청 0 · 쓰기 0 ───────────────
    # rank.db 가 바뀌는 길 넷(수집 회차 끝 · 팀컬러 목록 저장 · 정리 끝 · 끄기/지우기)이 같이 무효화하는 키
    RANK_VIEW_KEYS = ("rankerpick", "recommend", "similar", "ranktrend", "metatrend", "elodist",
                      "daywr", "tcboard", "valuebins", "tiermeans", "wrelo", "weekly", "rankmove", "oppcards",
                      "traits", "opprank", "predcheck", "rewards_rank", "review")   # review: 최종 순위(predict_final)가 이 길로 들어온다

    def _invalidate_rank_views(self) -> None:
        self._emblem_cache = None   # 엠블럼 지도의 셋째 출처(스냅숏)가 바뀐다 — 첫째(팀컬러 목록 저장)는 효과 창이 _refresh_emblems 로
        self._sim_reset()           # 110 R1 — 팀컬러 목록 저장으로 단계표가 바뀐다
        self._specup_reset()        # 121 — 내 팀컬러·구단가치와 랭커 줄이 스냅숏에서 온다
        self._squad_cmp_changed()   # 122 ③ — 점수·판수와 1만 명이 새 스냅숏에서 온다
        for key in self.RANK_VIEW_KEYS:
            self._invalidate(key)
        dlg = self._teamcolor_dialog
        if dlg is not None and shiboken6.isValid(dlg) and dlg.isVisible():
            dlg.refresh_rank()   # 67 3회차 M11 — 열어 둔 팀컬러 창은 무효화 표 밖이라 여기서 1만 명 칸만
        if self._tc_minor_only:
            self._invalidate("teamcolor")   # 57 K8 비주류 기준(마지막 스냅숏 1만 명)이 바뀐다

    @staticmethod
    def maint_changed(out) -> bool:
        """정리 결과에 화면이 읽는 것을 바꾼 일이 있나 — 1시간 확인마다 돌아서, 없으면 다시 그리지 않는다."""
        if not isinstance(out, dict):
            return False
        pc = out.get("predict_check")
        return bool(out.get("pruned") or out.get("anon") or out.get("person") or out.get("purged") or out.get("rolled")
                    or out.get("opp") or (isinstance(pc, dict) and pc.get("asked")))

    def _on_rank_maintained(self, out) -> None:
        if self.maint_changed(out):
            self._invalidate_rank_views()

    @staticmethod
    def rank_off_note(what: str) -> str:
        """랭킹 수집이 꺼졌거나 rank.db 가 없을 때 새 탭마다 같은 한 줄."""
        return f"랭킹 수집을 켜면 하루 한 번 1만 명 순위를 모아 {what}. [정보]에서 켤 수 있습니다."

    @staticmethod
    def _rank_read(fn):
        """rank.db 를 읽기 전용으로 열어 fn(conn) — 없거나 잠김·손상이면 None(창이 안 죽는다 ⑥)."""
        try:
            rconn = rankcollect.open_rank_db_ro()
            if rconn is None:
                return None
            try:
                return fn(rconn)
            finally:
                rconn.close()
        except sqlite3.Error:
            return None

    def _build_methods_page(self) -> QWidget:
        """도움말 › 산출 방법(2.9.1 D2) — 글은 methods.py 가 만든다(수치는 config·xg_grid·analysis 에서 읽음)."""
        self._methods_html = methods.page_html(self._division_names)
        tb = _notice_browser(self._methods_html)
        self.tb_methods = tb
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.methods_find = FindBar(tb)   # 96 T1 — 페이지 안 검색
        v.addWidget(self.methods_find)
        v.addWidget(tb, 1)
        return w

    def _build_intro_page(self) -> QWidget:
        """도움말 › 소개(96 O3) — 처음 켤 때 본 소개 창과 같은 세 장."""
        return VScrollArea(IntroView())

    def _refresh_methods_page(self) -> None:
        """등급 이름을 늦게 알게 되면(첫 실행 — 메타 캐시 없음) 산출 방법 글의 번호를 이름으로. 글이 같으면 안 건드린다(스크롤 유지)."""
        tb = getattr(self, "tb_methods", None)
        if tb is None:
            return
        html = methods.page_html(self._division_names)
        if html != self._methods_html:
            self._methods_html = html
            tb.setHtml(html)
            self.methods_find.refind()   # 다시 그리면 옛 검색 위치·칠하기가 사라진다(96 2회차 [중])

    # ── 상대 전적 [상대 순위](43단계 N23) — 내 경기 × rank.db match_opp_rank(그 시즌 동안만) ─────────────────────
    OPP_RANK_COLUMNS = ["상대 순위", "경기", "승", "무", "패", "승률"]
    OPP_GAP_COLUMNS = ["점수 격차 (상대 − 나)", "경기", "승", "무", "패", "승률"]

    def _build_opp_rank_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.lb_opprank_note = self._note_label()   # 상태(빈 이유)만 — 평소엔 숨는다(78 ②)
        v.addWidget(self.lb_opprank_note)
        gb = QGroupBox("상대가 그날 몇 위였나")
        box = QVBoxLayout(gb)
        self.tbl_opprank = self._make_table(self.OPP_RANK_COLUMNS)
        self.tbl_opprank.setSortingEnabled(False)   # 순위 순서가 정보다
        self.tbl_opprank.setMinimumHeight(170)
        box.addWidget(self.tbl_opprank)
        v.addWidget(gb)
        gb = QGroupBox("점수가 나보다 얼마나 높았나")
        box = QVBoxLayout(gb)
        self.lb_oppgap_note = self._note_label()
        box.addWidget(self.lb_oppgap_note)
        self.tbl_oppgap = self._make_table(self.OPP_GAP_COLUMNS)
        self.tbl_oppgap.setSortingEnabled(False)
        self.tbl_oppgap.setMinimumHeight(220)
        box.addWidget(self.tbl_oppgap)
        v.addWidget(gb)
        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _opp_rank_block(self) -> str:
        """[상대 순위]를 못 그리는 이유 한 줄 — 안 막혔으면 "". 순서: 수집 꺼짐 → 동의 → 내 계정(거래 화면과 같은 판정)."""
        if not (config.WEB_DATA and config.RANK_COLLECT):
            return self.rank_off_note("내 경기마다 상대가 그날 몇 위였는지를 붙입니다")
        if config.NOTICE_ACCEPTED < config.OPP_RANK_NOTICE_VERSION:
            return "새 이용 안내(상대 순위 구간)에 동의해야 모읍니다. 창을 다시 열면 안내가 보입니다."
        snap = self._trade_snapshot()
        if snap is None:
            return "내 계정을 읽지 못했습니다. 다른 프로그램이 데이터 파일을 쓰는 중일 수 있습니다."
        st = snap["state"]
        mode = self._trade_mode(st)
        if mode == "checking":
            return "API 키 확인 중입니다. 끝나면 내 계정을 다시 맞춥니다."
        if mode == "other":
            return f"상대 순위는 내 계정({snap['names'].get(st.get('my_ouid'))})의 경기에서만 볼 수 있습니다."
        if mode != "mine":
            return "내 계정이 확인되지 않았습니다. [스쿼드·이적 › 가계부]에서 이 계정이 내 계정이라고 알려 주세요."
        return ""

    def _opp_table_rows(self, bands) -> list:
        rows = []
        for b in bands:
            n = b.rated
            text = win_rate_text(b.win, b.draw, b.lose, b.mixed, short=True) if b.games else "—"
            if b.games and core.is_weak(n, config.OPP_ROW_MIN):
                text += f" · {sample_text(n, b.mixed)}"
            rows.append([b.label, (f"{b.games:,}", b.games), (f"{b.win:,}", b.win), (f"{b.draw:,}", b.draw),
                         (f"{b.lose:,}", b.lose), (text, b.win_rate if b.games else -1.0)])
        return rows

    def _render_opp_rank(self) -> None:
        why = self._opp_rank_block()
        tr = None
        if not why:
            rows = self._rank_read(lambda c: core.opp_rank_rows(c, self._ouid))
            if rows is None:
                why = self.rank_off_note("내 경기마다 상대가 그날 몇 위였는지를 붙입니다")
            elif not rows:
                why = ("아직 채운 경기가 없습니다. 수집 정리가 돌 때마다 이 시즌 안 최근 "
                       f"{config.RANK_RAW_KEEP_DAYS}일 경기를 채웁니다(시즌이 바뀌면 지난 시즌 구간은 지워집니다).")
            else:
                tr = core.opp_rank_table(self._details, self._ouid, rows)
                if core.is_weak(tr.known, config.OPP_MIN_KNOWN):
                    why = (f"상대 순위를 알아낸 경기가 {tr.known:,}판입니다. {config.OPP_MIN_KNOWN}판부터 표를 냅니다"
                           f"(줄이 있는 내 경기 {tr.games:,}판 · 1만 위 밖이거나 닉네임이 바뀐 상대는 모릅니다).")
        self._set_status(self.lb_opprank_note, why or "")
        if why:
            self.lb_oppgap_note.setText("")
            self._fill(self.tbl_opprank, [], enable_sort=False)
            self._fill(self.tbl_oppgap, [], enable_sort=False)
            return
        self._fill(self.tbl_opprank, self._opp_table_rows(tr.by_rank), enable_sort=False)
        if not core.is_weak(tr.gap_known, config.OPP_MIN_KNOWN):
            self._fill(self.tbl_oppgap, self._opp_table_rows(tr.by_gap), enable_sort=False)
            self.lb_oppgap_note.setText(f"내 점수도 1만 위 안인 {tr.gap_known:,}판 기준입니다. 상대 점수에서 내 점수를 뺀 값입니다(그날 스냅숏).")
        else:
            self._fill(self.tbl_oppgap, [], enable_sort=False)
            self.lb_oppgap_note.setText(
                f"점수 격차는 내 점수도 1만 위 안일 때만 잴 수 있습니다. 알아낸 경기는 {tr.gap_known:,}판입니다"
                f"({config.OPP_MIN_KNOWN}판부터 표를 냅니다).")

    @staticmethod
    def _note_label() -> QLabel:
        lb = QLabel("")
        lb.setWordWrap(True)
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        return lb

    @staticmethod
    def _set_status(lb: QLabel, text: str = "") -> None:
        """흐린 글 칸 — 상태(빈 화면의 이유·켜는 법·읽기 실패)일 때만 보이고 평소엔 숨는다(78 ① · 사용자 11-02
        "설명 글은 보고 싶은 정보가 아니다"). 칸은 그리기 전에 레이아웃에 붙어 있어야 한다 — 부모 없이 보이면 창으로 뜬다."""
        lb.setText(text)
        lb.setHidden(not text)

    @staticmethod
    def _title_label(text: str = "") -> QLabel:
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
        return lb

    def _tier_combo(self, key: str) -> NoScrollComboBox:
        cb = NoScrollComboBox()
        for n in config.META_TOP_TIERS:
            cb.addItem(f"상위 {n:,}명" if n < 10000 else "상위 1만 명", n)
        cb.setCurrentIndex(len(config.META_TOP_TIERS) - 1)
        cb.currentIndexChanged.connect(lambda _i: self._invalidate(key))
        return cb

    def _minor_formations(self) -> frozenset:
        """57 K8 비주류 포메이션(1만 명 중 MINOR_USERS 미만) — rank.db 가 없으면 빈 집합(묶지 않고 그대로)."""
        return self._rank_read(core.minor_formations) or frozenset()

    def _formation_combo(self, key: str, minor: bool = True) -> NoScrollComboBox:
        """minor=False — 경기 기록 포메이션(다섯 칸 "수비-수미-미드-공미-공격")은 데이터센터 이름과 글자가 달라
        1만 명 기준 비주류 집합에 안 맞는다(57 K8 — 넣으면 아무것도 안 묶이는 항목이 된다)."""
        cb = NoScrollComboBox()
        for label, how in core.FORMATION_HOWS:
            if how == "minor" and not minor:
                continue
            cb.addItem(label, how)
        cb.currentIndexChanged.connect(lambda _i: self._invalidate(key))
        return cb

    @staticmethod
    def _dim_rows(table: QTableWidget, rows: list[int], skip: tuple = ()) -> None:
        """줄 흐림 — skip 열은 건드리지 않는다(135 기대 대비는 칸마다 따로 흐린다 · 하루 no_diff 가 유의한 값까지 흐리지 않게)."""
        for i in rows:
            for c in range(table.columnCount()):
                if c in skip:
                    continue
                it = table.item(i, c)
                if it is not None:
                    it.setForeground(QColor(T.TEXT_DIM))

    @staticmethod
    def _won(v) -> str:
        if v is None:
            return NA
        if v >= 1e8:
            return f"{v / 1e8:,.0f}억"
        # 75 — 1억 미만을 원 단위로 다 쓰면 "1,234억" 옆에 "31,357,040원" 이 섞여 읽기 어렵다(2026-11-02 사용자)
        return f"{v / 1e4:,.0f}만" if v >= 1e4 else f"{v:,.0f}원"

    def _meta_top(self, v: QVBoxLayout, note: QLabel, *pairs) -> None:
        """안내 줄(늘어남) + (이름, 콤보) 들."""
        top = QHBoxLayout()
        top.addWidget(note, 1)
        top.addStretch(0)   # 안내 줄이 숨어도(78 ①) 콤보가 오른쪽에 남게
        for name, cb in pairs:
            if name:
                top.addWidget(QLabel(name))
            top.addWidget(cb)
        v.addLayout(top)

    # [메타 분석 › 포지션 특성] 32단계 — 상위 랭커가 카드에 넣어 둔 특성·코치(스쿼드메이커). 받기는 이 탭이 보일 때만(TraitLoader)
    TRAIT_COLUMNS = ["포지션", "일반 (5강~)", "신규 (8강~)", "훈련 (11강~)", "훈련 코치"]
    TRAIT_KIND_COLUMNS = ("normal", "new", "train", "coach")   # 위 표 1~4열
    TRAIT_KIND_SHORT = ("일반", "신규", "훈련", "코치")          # 자리 줄 칸 라벨(67 R7) — 위 순서 그대로
    MY_TRAIT_COLUMNS = ["포지션", "선수", "강화", "일반", "신규", "훈련", "훈련 코치"]
    MY_TRAIT_MAX_H = 220   # 내 스쿼드 표 — 11줄을 다 보이려 하면 랭커 표가 1280×720 에서 눌린다(넘치면 표 안 스크롤)

    def _build_position_trait_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.lb_trait_status = self._note_label()
        self.btn_trait_action = QPushButton("")
        self.btn_trait_action.clicked.connect(self._on_trait_action)
        self.btn_trait_action.setVisible(False)
        row.addWidget(self.lb_trait_status, 1)
        row.addWidget(self.btn_trait_action)
        v.addLayout(row)
        self.lb_trait_note = self._note_label()
        self.cb_trait_tier = NoScrollComboBox()
        for n in config.TRAIT_TIERS:
            self.cb_trait_tier.addItem(f"상위 {n:,}명", n)
        self.cb_trait_tier.setCurrentIndex(len(config.TRAIT_TIERS) - 1)
        self.cb_trait_tier.currentIndexChanged.connect(lambda _i: self._invalidate(self.TRAIT_KEY))
        self.cb_trait_form = NoScrollComboBox()   # 항목은 그릴 때 — 모인 포메이션(사람 수 순)
        self.cb_trait_form.currentIndexChanged.connect(lambda _i: self._invalidate(self.TRAIT_KEY))
        # 57 K12 내 스쿼드(지금) — 스쿼드메이커의 내 계정 팀 칸(검색한 계정의 옛 경기가 아니다). 관문이 꺼졌으면 줄만
        self.lb_my_trait = self._note_label()
        v.addWidget(self.lb_my_trait)
        self.tbl_my_traits = self._make_table(self.MY_TRAIT_COLUMNS, icons={3: "trait", 4: "trait", 5: "train"})
        self.tbl_my_traits.setSortingEnabled(False)   # 자리 순서(공격 → GK)
        self._grade_badges("_render_my_traits")
        self.tbl_my_traits.setMaximumHeight(self.MY_TRAIT_MAX_H)
        v.addWidget(self.tbl_my_traits)
        self._meta_top(v, self.lb_trait_note, ("순위 구간", self.cb_trait_tier), ("포메이션", self.cb_trait_form))
        # 칸 = 특성 그림(육각 판 포함) + 아래 % (TraitIconDelegate) — 일반·신규는 traits/, 훈련·코치는 trainingTrait/ (같은 표)
        # 67 R7 — 자리마다 종류별 1위 한 줄(칸 = % + 아래 특성 이름) · 상위 N개 표는 접기 아래
        self.trait_slots = MetricRowList()
        v.addWidget(self.trait_slots, 1)
        self.tbl_traits = self._make_table(self.TRAIT_COLUMNS, icons={1: "trait", 2: "trait", 3: "train", 4: "train"})
        self.tbl_traits.setSortingEnabled(False)   # 포지션 순서(공격 → GK)가 정보다
        self.tbl_traits.setMinimumHeight(260)
        self.trait_table_box = Collapsible(f"자리별 상위 {config.TRAIT_TOP_NAMES}개 표", self.tbl_traits)
        v.addWidget(self.trait_table_box)
        self.trait_usage: core.TraitUsage | None = None   # 테스트가 본다
        return w

    @staticmethod
    def _trait_cell(kind: str, name: str, _n: int, ratio: float):
        """특성 칸 — 글자는 "NN%" 만(이름은 툴팁·그림이 없을 때 대신). 이름 → 코드는 trait_codes 역표, "코드 N" 은 그림 없음."""
        return IconCell(pct_text(ratio * 100), ratio, trait_codes.code_of(kind, name), name)

    def trait_status(self, has_targets: bool = True) -> tuple[str, str]:
        """탭 위 한 줄과 버튼("notice" 안내 보고 동의 · "reenable" 다시 켜기 · "" 없음) — 원인마다 문구 하나(계획 "빈 상태")."""
        if not config.WEB_DATA:
            return ("웹 데이터가 꺼져 있어 포지션 특성을 모으지 않습니다. [정보]에서 켤 수 있습니다.", "")
        if not config.RANK_COLLECT:
            return (f"랭킹 수집을 켜면 상위 {config.TRAIT_TOP}명이 카드에 넣은 특성·코치를 모읍니다. [정보]에서 켤 수 있습니다"
                    " (이 탭을 열어 둔 동안만 받습니다).", "")
        if config.notice_needed() or config.NOTICE_ACCEPTED < config.TRAIT_NOTICE_VERSION:
            return ("새 이용 안내에 동의해야 포지션 특성을 모읍니다.", "notice")
        if self._trait_off_reason():
            return ("넥슨이 여러 날 이어서 막아 특성 받기를 스스로 껐습니다(랭킹 수집은 그대로).", "reenable")
        if not has_targets:
            return ("랭킹 스냅숏이 아직 없습니다. 랭킹 수집 첫 회차가 끝나면(하루 안) 모읍니다.", "")
        res = self._trait_result
        webs = res.web if res is not None else []
        pick = res.pick if res is not None else None
        for why in ("format", "rate"):   # 그날 멈춤
            if any(w.stop == why for w in webs):
                return (traitcollect.MESSAGES[why] + ". 내일 다시 봅니다.", "")
        if pick is not None and pick.quota:
            return ("넥슨 호출 한도에 걸려 오늘은 멈췄습니다. 내일 이어서 받습니다.", "")
        if any(w.limit for w in webs):
            return (f"오늘 넥슨 웹 상한({config.TRAIT_WEB_DAILY_REQ:,}요청)에 닿았습니다. 내일 이어서 받습니다.", "")
        if pick is not None and pick.limit:
            return (f"오늘 한도({config.RANKER_PICK_DAILY_REQ}요청, 랭커 픽과 나눠 씀)에 닿았습니다. 내일 이어서 받습니다.", "")
        if pick is not None and pick.share_spent:
            return ("오늘 특성 몫을 다 썼습니다(랭커 픽과 나눠 씀). 201위 아래는 내일 이어서 받습니다.", "")
        if self._trait_running():
            return ("특성을 받는 중입니다. 이 탭을 열어 둔 동안만 받습니다.", "")
        err = next((w.error for w in webs if w.stop), "") or (res.error if res is not None else "") \
            or (pick.error if pick is not None else "")
        if err:
            return (f"받다가 멈췄습니다. {err} · 이 탭을 다시 열면 이어서 받습니다.", "")
        return ("", "")

    def _on_trait_action(self) -> None:
        kind = self.btn_trait_action.property("kind")
        if kind == "notice":
            self.ask_notice_update()
        elif kind == "reenable":
            self.set_trait_off("")
            self._trait_result = None   # 막혔던 바퀴의 문구를 지운다 — 다시 막히면 로더가 다시 알린다
            self.start_visible_api_loader()
        self._invalidate(self.TRAIT_KEY)

    def _trait_left_text(self) -> str:
        day = date.today().isoformat()
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                web = store.budget_used(conn, day, store.BUDGET_TRAIT_WEB)
                api = store.budget_used(conn, day, store.BUDGET_RANKER_PICK)
            finally:
                conn.close()
        except sqlite3.Error:
            return ""
        return (f"오늘 남은 요청: 넥슨 웹 {max(0, config.TRAIT_WEB_DAILY_REQ - web):,} · "
                f"오픈API {max(0, config.RANKER_PICK_DAILY_REQ - api)}(랭커 픽과 나눠 씀)")

    def _fill_trait_forms(self, usage) -> None:
        """포메이션 고르기 — 모인 포메이션을 사람 수 순으로 · 표본 TRAIT_MIN_PEOPLE 미만은 흐림 · 고른 값은 이어서."""
        cb = self.cb_trait_form
        cb.blockSignals(True)   # 다시 채우는 동안 currentIndexChanged → _invalidate 가 다시 그리기를 부르지 않게
        try:
            cb.clear()
            for i, (form, n) in enumerate(usage.formations if usage else []):
                cb.addItem(f"{form or '모름'} ({n}명)", form)
                if n < config.TRAIT_MIN_PEOPLE:
                    cb.setItemData(i, QColor(T.TEXT_DIM), Qt.ItemDataRole.ForegroundRole)
            idx = cb.findData(usage.formation) if usage and usage.formation is not None else -1
            cb.setCurrentIndex(idx)
        finally:
            cb.blockSignals(False)

    def my_trait_status(self, row: dict | None) -> str:
        """내 스쿼드 줄 위 한 줄 — 관문·내 계정·받은 상태마다 문구 하나."""
        if not config.my_trait_allowed():
            if config.trait_allowed():
                return "내 스쿼드의 특성·코치는 새 이용 안내에 동의하면 보입니다(내 닉네임으로 넥슨 스쿼드메이커를 읽습니다)."
            return ""   # 랭커 쪽 상태 줄(trait_status)이 까닭을 말한다
        if row is None:
            mine = (self._trait_result.mine if self._trait_result is not None else "")
            text = traitcollect.MINE_STATES.get(mine) or traitcollect.MESSAGES.get(mine, "")
            return text or "내 스쿼드(지금): 내 계정(내 계정 띠)을 정하면 이 탭을 열 때 하루 한 번 읽습니다."
        when = basis_text(BASIS_FETCHED, row.get("fetched_at"))
        if row.get("state") != "ok" or not row.get("body"):
            return f"내 스쿼드(지금): {traitcollect.MINE_STATES['stale']} ({when})"
        return f"내 스쿼드(지금): 넥슨 스쿼드메이커의 내 팀 칸 · 최근 경기 선발 중 강화가 같은 카드만 · {when}"

    def _my_trait_row(self) -> dict | None:
        if not config.my_trait_allowed():
            return None
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                ts = store.trade_state(conn)
                ouid = ts.get("my_ouid")
                if not ouid or ts.get("key_fp") != store.key_fingerprint(config.API_KEY):
                    return None
                return store.my_traits(conn, ouid)
            finally:
                conn.close()
        except sqlite3.Error:
            return None

    def _render_my_traits(self) -> None:
        row = self._my_trait_row()
        status = self.my_trait_status(row)
        self.lb_my_trait.setText(status)
        self.lb_my_trait.setVisible(bool(status))
        body = row.get("body") if row and row.get("state") == "ok" else None
        rows = []
        for raw in body or []:
            if not isinstance(raw, list) or len(raw) != 5 or not isinstance(raw[3], list) or len(raw[3]) != 3:
                continue   # 모양이 틀린 카드만 뺀다(trait_usage 와 같은 규칙)
            spid, pos, grade, traits, coach = raw
            cells = [(self._positions.get(pos, str(pos)), traitcollect._slot_order(pos)),
                     (self._names.get(spid) or str(spid), spid), (f"+{grade}" if grade else "-", grade or 0)]
            for kind, code in zip(("normal", "new", "train"), traits):
                name = trait_codes.name_of(kind, code)   # 잠김·빈칸은 None → "-"
                cells.append(IconCell(name, name, trait_codes.code_of(kind, name), name) if name else ("-", ""))
            names = [n for n in (trait_codes.name_of("coach", c) for c in coach or []) if n]
            cells.append((" · ".join(names) or "-", len(names)))
            rows.append(cells)
        rows.sort(key=lambda r: r[0][1])
        self._fill(self.tbl_my_traits, rows, enable_sort=False)
        self.tbl_my_traits.setVisible(bool(rows))

    def _render_position_traits(self) -> None:
        self._render_my_traits()
        targets = self._rank_read(lambda r: rankerpick.top_rankers(r, limit=config.TRAIT_TOP)[1]) or []
        status, button = self.trait_status(bool(targets))
        self.lb_trait_status.setText(status)
        self.lb_trait_status.setVisible(bool(status))
        self.btn_trait_action.setProperty("kind", button)
        self.btn_trait_action.setText({"notice": "안내 보고 동의", "reenable": "다시 켜기"}.get(button, ""))
        self.btn_trait_action.setVisible(bool(button))
        usage = None
        if targets:
            top = self.cb_trait_tier.currentData() or config.TRAIT_TOP
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    usage = core.trait_usage(conn, targets, top=top, formation=self.cb_trait_form.currentData())
                finally:
                    conn.close()
            except sqlite3.Error:
                usage = None
        self.trait_usage = usage
        self._fill_trait_forms(usage)
        if usage is None:
            self.lb_trait_note.setText("")
            self._fill(self.tbl_traits, [], enable_sort=False)
            self.trait_slots.set_rows([])
            return
        cover = " · ".join(f"상위 {t:,}: {usage.cover.get(t, 0)}/{min(t, len(targets))}" for t in config.TRAIT_TIERS)
        notes = [f"특성을 본 구단주 {usage.used}명 / 낡은 값 {usage.stale}명 / 대상 {usage.targets}명",
                 f"확보 {cover}"]
        if usage.old:
            notes.append(f"마지막 경기가 오래된 {usage.old}명 뺌")
        if usage.thin:
            notes.append(f"아직 모으는 중(위 순위부터 차서 지금은 상위 {usage.reach}위까지)" if usage.reach
                         else "아직 모으는 중")
        if usage.formation is not None and usage.few:
            notes.append(f"이 포메이션은 {config.TRAIT_MIN_PEOPLE}명 미만이라 흐리게 표시(참고만)")
        left = self._trait_left_text()
        if left:
            notes.append(left)
        notes.append("이 탭을 열어 둔 동안만 모읍니다")
        self.lb_trait_note.setText(" · ".join(notes))
        rows = []
        for s in usage.slots:
            tops = [s.top(kind, config.TRAIT_TOP_NAMES) for kind in self.TRAIT_KIND_COLUMNS]
            for i in range(max(1, max(len(t) for t in tops))):
                head = f"{self._positions.get(s.position, str(s.position))} · {s.players}명" if i == 0 else ""
                rows.append([head] + [self._trait_cell(kind, *t[i]) if i < len(t) else "" for kind, t in zip(self.TRAIT_KIND_COLUMNS, tops)])
        self._fill(self.tbl_traits, rows, enable_sort=False)
        if usage.thin or usage.few:
            self._dim_rows(self.tbl_traits, list(range(len(rows))))
        cards = []
        for s in usage.slots:
            cells = []
            for kind, short in zip(self.TRAIT_KIND_COLUMNS, self.TRAIT_KIND_SHORT):
                t = s.top(kind, 1)
                cells.append(MetricCell(f"{t[0][2] * 100:.0f}%", f"{short} · {t[0][0]}", None, t[0][0]) if t
                             else MetricCell(NA, short))
            cards.append(MetricRow(self._positions.get(s.position, str(s.position)), f"{s.players}명", tuple(cells),
                                   dim=usage.thin or usage.few, key=s.position))
        self.trait_slots.set_rows(cards)

    # [메타 분석 › 하루 승률] B2
    DAYWR_COLUMNS = ["이름", "인원", "승·무·패", "승률", "95% 구간", "전체 대비", "기대 대비"]
    DAYWR_GAP_COL = 6   # 135 — 최근 짝을 합친 100판당 기대 대비(core.expected_gap) · 기간·인원은 표 제목에

    def _build_day_wr_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_daywr_note = self._note_label()
        self.cb_daywr_tier = self._tier_combo("daywr")
        self.cb_daywr_form = self._formation_combo("daywr")
        self._meta_top(v, self.lb_daywr_note, ("순위 구간", self.cb_daywr_tier), ("포메이션", self.cb_daywr_form),
                       ("", self._tc_filter_box()))
        self.daywr_pair = PairBox()   # 75 — 좁으면 위아래로(1280×720 실제 창에서 팀컬러 표가 가로 스크롤)
        self.daywr_tables: dict[str, FitTableWidget] = {}
        self.daywr_titles: dict[str, QLabel] = {}
        for kind, name in (("team_color", "팀컬러"), ("formation", "포메이션")):
            box = QVBoxLayout()
            title = self._title_label(name)
            table = self._make_table(self.DAYWR_COLUMNS, icons={0: self.NAME_ICON[kind]})
            box.addWidget(title)
            box.addWidget(table, 1)
            self.daywr_pair.add(box, table)
            self.daywr_tables[kind], self.daywr_titles[kind] = table, title
        v.addWidget(self.daywr_pair, 1)
        self.day_wr: core.DayWinrate | None = None   # 테스트가 본다
        self.day_gap: core.ExpectedGap | None = None   # 135 — 테스트가 본다
        return w

    def _render_day_wr(self) -> None:
        top, how = self.cb_daywr_tier.currentData() or 10000, self.cb_daywr_form.currentData() or "raw"
        res = self._rank_read(lambda c: core.day_winrate(c, top, how))
        self.day_wr = res
        if res is None or not res.ready:
            self._set_status(self.lb_daywr_note, self.rank_off_note("팀컬러·포메이션의 하루 승률을 보여 줍니다")
                                       if res is None and not config.RANK_COLLECT else
                                       core.pair_text(res.pair if res else None))
            for t in self.daywr_tables.values():
                self._fill(t, [])
            return
        self._set_status(self.lb_daywr_note)
        gap = self._rank_read(lambda c: core.expected_gap(c, top, how))
        self.day_gap = gap
        if gap is None:
            gap_head = ""
        elif gap.ready:
            gap_head = f" · 기대 대비는 최근 {gap.pairs}일 · 서로 다른 사람 {gap.users:,}명"
        else:
            gap_head = f" · 기대 대비는 모으는 중({gap.pairs}/{config.PREDICT_MIN_PAIRS}일)"
        keep = self._tc_keep()
        col = self.DAYWR_GAP_COL
        for kind, table in self.daywr_tables.items():
            rows = res.tables.get(kind) or []
            if kind == "team_color" and keep is not None:
                rows = [r for r in rows if keep(r.key)]
            gaps = gap.tables.get(kind, {}) if gap is not None and gap.ready else {}
            cells = [gaps.get(r.key) for r in rows]
            base = f" · 이 구간 {res.rate:.1f}%" if res.rate is not None else ""
            self.daywr_titles[kind].setText(f"{'팀컬러' if kind == 'team_color' else '포메이션'}{base}{gap_head}")
            how_ = how if kind == "formation" else "raw"
            self._fill(table, [[self._name_cell(kind, r.key or core.blank_label(kind, how_)), (f"{r.users:,}", r.users),
                                (f"{r.win:,}·{r.draw:,}·{r.lose:,}", r.games),
                                (NA if r.rate is None else f"{r.rate:.1f}%", r.rate if r.rate is not None else -1),
                                NA if r.lo is None else f"{r.lo:.1f}~{r.hi:.1f}%",
                                (NA if r.diff_pp is None else f"{r.diff_pp:+.1f}%p",
                                 r.diff_pp if r.diff_pp is not None else 0),
                                # 값 없음은 맨 아래로(−1e9) — 부호 있는 값이라 0·−1 이면 가운데 섞인다(R10)
                                (NA if g is None or g.value is None else f"100판당 {g.value:+.0f}점",
                                 -1e9 if g is None or g.value is None else g.value)]
                               for r, g in zip(rows, cells)], enable_sort=False)
            for i, (r, g) in enumerate(zip(rows, cells)):
                diff = table.item(i, 5)
                if not r.no_diff and r.diff_pp is not None:
                    delta_item(diff, r.diff_pp)
                it = table.item(i, col)
                if it is None or g is None or g.value is None:
                    continue
                it.setToolTip(f"±{1.96 * g.se:.0f}점(95%) · 서로 다른 사람 {g.users:,}명 · {g.games:,}판")
                if g.sig:
                    delta_item(it, g.value)
                else:
                    it.setForeground(QColor(T.TEXT_DIM))
            self._dim_rows(table, [i for i, r in enumerate(rows) if r.thin or r.no_diff], skip=(col,))
            table.setSortingEnabled(True)
        self.daywr_pair.relayout()

    # [메타 분석 › 팀컬러] 67 R1 — 1만 명 팀컬러 목록(옛 [가성비] B3 를 한 칸으로 합침 · U1). 묶기는 rankmeta.team_color_board
    TC_BOARD_SORTS = (("share", "점유율 순"), ("elo", "평균 점수 순"), ("day", "하루 승률 순(어제 순위 기준)"), ("score", "가성비 순"))

    def _build_tc_board_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_tcboard_note = self._note_label()
        self.cb_tcboard_tier = self._tier_combo("tcboard")   # 3회차 M3 — 옛 [가성비]의 순위 구간 콤보를 남긴다
        self._meta_top(v, self.lb_tcboard_note, ("순위 구간", self.cb_tcboard_tier))
        bar = QHBoxLayout()
        bar.addWidget(self._tc_filter_chips())
        bar.addStretch(1)
        self.ed_tcboard = QLineEdit()
        self.ed_tcboard.setPlaceholderText("팀컬러 이름 검색")
        self.ed_tcboard.setClearButtonEnabled(True)
        self.ed_tcboard.textChanged.connect(lambda _t: self._apply_tc_board_filter())
        bar.addWidget(self.ed_tcboard)
        self.cb_tcboard_sort = NoScrollComboBox()
        for key, label in self.TC_BOARD_SORTS:
            self.cb_tcboard_sort.addItem(label, key)
        self.cb_tcboard_sort.currentIndexChanged.connect(lambda _i: self._invalidate("tcboard"))
        bar.addWidget(self.cb_tcboard_sort)
        v.addLayout(bar)
        self.tc_board_list = MetricRowList()
        self.tc_board_list.setToolTip("두 번 누르면 팀컬러 효과 창")
        self.tc_board_list.activated.connect(self._on_tc_board_activated)
        v.addWidget(self.tc_board_list, 1)
        self.tc_board: core.TcBoard | None = None   # 테스트가 본다
        self._tc_board_keep = None
        return w

    @staticmethod
    def tc_board_sort(rows: list, how: str) -> list:
        """줄 순서 — 값이 없는 줄(하루 승률 쌍 없음 · 가성비 표본 미달)은 늘 아래로, 같으면 인원 순."""
        val = {"elo": lambda r: r.elo, "day": lambda r: None if r.day_thin else r.day_rate,
               "score": lambda r: r.score}.get(how, lambda r: r.share)
        return sorted(rows, key=lambda r: (val(r) is None, -(val(r) or 0), -r.users, r.key))

    def _emblem_icon(self, label: str) -> tuple:
        """줄 목록의 엠블럼 (종류, 키) — 표 칸(_emblem_cell)과 같은 지도. 모르면 ()."""
        key = self._emblem_map().get(label, "")
        return ("emblem", key) if key and images.icon_url("emblem", key) else ()

    def _render_tc_board(self) -> None:
        top = self.cb_tcboard_tier.currentData() or 10000
        res = self._rank_read(lambda c: core.team_color_board(c, top))
        self.tc_board = res
        if res is None or res.at is None:
            self._set_status(self.lb_tcboard_note, self.rank_off_note("1만 명이 쓰는 팀컬러 목록을 보여 줍니다") if not config.RANK_COLLECT
                                         else "모으는 중입니다. 다음 랭킹 수집부터 보입니다.")
            self.tc_board_list.set_rows([])
            return
        note = []   # 78 ① — 빈 칸의 이유만(가성비 · 하루 승률이 안 나오는 까닭)
        if not res.scored:
            note.append(f"{config.B3_MIN_USERS}명 이상 쓰는 팀컬러가 없어 가성비를 안 냅니다")
        if not res.day_ready:
            note.append("하루 승률은 하루 간격 스냅숏 둘이 쌓이면 나옵니다")
        self._set_status(self.lb_tcboard_note, " · ".join(note))
        rows = self.tc_board_sort(res.rows, self.cb_tcboard_sort.currentData() or "share")
        top_share = max((r.share for r in rows), default=0) or 1
        champ_dim = res.champ_dim
        champ_tip = (f"이 구간은 {res.champ_all:.0f}%가 챔스 이상이라 팀컬러 사이 차이가 거의 없습니다" if champ_dim else "")
        out = []
        for i, r in enumerate(rows, 1):
            day = NA if r.day_thin or r.day_rate is None else f"{r.day_rate:.1f}%"
            money = (MetricCell(NA, "가성비", None, glossary.tip("value_money")) if r.score is None else
                     MetricCell(value_money_text(r.score), "가성비", None if r.score_sig else T.TEXT_DIM,
                                glossary.tip("value_money", f"±{r.score_ci:,.0f}점(95%) · 같은 구단가치 칸 기준")))
            out.append(MetricRow(
                r.key, f"{r.users:,}명", (
                    money,
                    MetricCell(NA if r.elo is None else f"{r.elo:,.0f}", "평균 점수"),
                    MetricCell(NA if r.rate is None else f"{r.rate:.1f}%", "시즌 승÷(승+패)"),
                    MetricCell(day, "하루 승÷(승+패)", None,
                               "어제 순위로 가른 하루 승률입니다. 인원이 적거나 쌍이 없으면 비워 둡니다."),
                    MetricCell(self._won(r.value), "구단가치 중앙값"),
                    MetricCell(NA if r.champ is None else f"{r.champ:.0f}%", "챔스 이상",
                               T.TEXT_DIM if champ_dim else None, champ_tip),
                    MetricCell(f"{r.share:.1f}%", "점유율", T.ACCENT)),
                rank=i, icon=self._emblem_icon(r.key), fill=r.share / top_share, dim=r.score is None, key=r.key))
        self._tc_board_keep = self._tc_keep()
        self.tc_board_list.set_rows(out)
        self._apply_tc_board_filter()
        self._start_list_icons(self.tc_board_list)

    def _apply_tc_board_filter(self) -> None:
        keep, q = self._tc_board_keep, self.ed_tcboard.text().strip().lower()
        if keep is None and not q:
            self.tc_board_list.set_filter(None)
            return
        self.tc_board_list.set_filter(lambda r: (keep is None or keep(r.key)) and (not q or q in r.key.lower()))

    def _on_tc_board_activated(self, index) -> None:
        row = self.tc_board_list.row(index.row()) if index.isValid() and index.row() < self.tc_board_list.rowCount() else None
        if row is not None and row.key:
            self._open_teamcolor_effect(row.key)

    # [메타 분석 › 구단가치] B4 — 67 R7: 구간 줄 목록 + 고른 구간의 팀컬러(옛 구간 × 팀컬러 표를 구간 하나씩)
    def _build_value_bins_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_vbins_note = self._note_label()
        v.addWidget(self.lb_vbins_note)
        self.vbins_list = MetricRowList(fixed=True)   # 구간 순서가 정보다 — 정렬 없음
        self.vbins_list.setToolTip("구간을 누르면 아래에 그 구간의 팀컬러")
        self.vbins_list.selectionModel().currentChanged.connect(lambda cur, _prev: self._show_vbin(cur.row()))
        v.addWidget(self.vbins_list)
        self.lb_vcross_title = self._title_label()
        v.addWidget(self.lb_vcross_title)
        self.vcross_list = MetricRowList()
        v.addWidget(self.vcross_list, 1)
        self.value_bin_data: core.ValueBins | None = None
        self._vbin_sel = 0
        return w

    def _bin_label(self, b) -> str:
        if b.lo is None:
            return f"~{self._won(b.hi)}"
        if b.hi is None:
            return f"{self._won(b.lo)}~"
        return f"{self._won(b.lo)}~{self._won(b.hi)}"

    def _render_value_bins(self) -> None:
        res = self._rank_read(core.value_bins)
        self.value_bin_data = res
        if res is None or not res.bins:
            self._set_status(self.lb_vbins_note, self.rank_off_note("구단가치 분포를 보여 줍니다") if not config.RANK_COLLECT
                                       else "모으는 중입니다. 다음 랭킹 수집부터 보입니다.")
            self.vbins_list.set_rows([])
            self.vcross_list.set_rows([])
            self.lb_vcross_title.setText("")
            return
        self._set_status(self.lb_vbins_note)
        top_share = max((b.share for b in res.bins), default=0) or 1
        self.vbins_list.set_rows([MetricRow(
            self._bin_label(b), f"{b.users:,}명", (
                MetricCell(f"{b.share:.1f}%", "점유"),
                MetricCell(NA if b.elo is None else f"{b.elo:,.0f}", "평균 점수"),
                MetricCell(NA if b.rate is None else f"{b.rate:.1f}%", "시즌 승÷(승+패)"),
                MetricCell(NA if b.champ is None else f"{b.champ:.0f}%", "챔스 이상")),
            fill=b.share / top_share, key=i) for i, b in enumerate(res.bins)])
        sel = min(self._vbin_sel, len(res.bins) - 1)
        self.vbins_list.setCurrentIndex(self.vbins_list.model().index(sel, 0))
        self._show_vbin(sel)

    def _show_vbin(self, i: int) -> None:
        """고른 구간의 팀컬러 — 그 팀컬러 인원 중 이 구간 비율 · 챔스 이상(색 = 윌슨 하한의 구간 평균 대비 ±5%p 넘을 때)."""
        res = self.value_bin_data
        if res is None or not 0 <= i < len(res.bins):
            return
        self._vbin_sel = i
        best = " · ".join(f"{c} {e:,.0f}" for c, e, _n in res.best[i]) or "-"
        self.lb_vcross_title.setText(f"{self._bin_label(res.bins[i])} 구간의 팀컬러(평균 점수 상위: {best})")
        rows = []
        for color, n, cells in res.cross:
            c = cells[i]
            if c is None:
                continue
            tone = delta_color(c.vs_bin) if c.vs_bin is not None and abs(c.vs_bin) >= 5 else None
            rows.append(MetricRow(color, f"{n:,}명 중 {c.users:,}명", (
                MetricCell(pct_text(c.share), "이 구간 비율"),
                MetricCell(f"{c.champ:.0f}%", "챔스 이상", tone,
                           f"{c.users}명 · 챔스 이상 {c.champ:.0f}% (윌슨 하한 {c.champ_lo:.0f}% · 구간 평균 대비 "
                           f"{0 if c.vs_bin is None else c.vs_bin:+.0f}%p)")),
                icon=self._emblem_icon(color), key=color, sort={"users": c.users}))
        rows.sort(key=lambda r: (-r.sort["users"], r.key))
        self.vcross_list.set_rows(rows)
        self._start_list_icons(self.vcross_list)

    # [메타 분석 › 구간 평균] B6
    TIER_MEAN_COLUMNS = ["이름", "인원", "평균 ELO", "구단가치 중앙값"]

    def _build_tier_means_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_tmeans_note = self._note_label()
        self.cb_tmeans_tier = self._tier_combo("tiermeans")
        self.cb_tmeans_form = self._formation_combo("tiermeans")
        self._meta_top(v, self.lb_tmeans_note, ("순위 구간", self.cb_tmeans_tier), ("포메이션", self.cb_tmeans_form),
                       ("", self._tc_filter_box()))
        row = QHBoxLayout()
        self.tmeans_tables: dict[str, FitTableWidget] = {}
        for kind, name in (("team_color", "팀컬러"), ("formation", "포메이션")):
            box = QVBoxLayout()
            box.addWidget(self._title_label(name))
            table = self._make_table(self.TIER_MEAN_COLUMNS, icons={0: self.NAME_ICON[kind]})
            box.addWidget(table, 1)
            row.addLayout(box, 1)
            self.tmeans_tables[kind] = table
        v.addLayout(row, 1)
        self.tier_mean_data: core.TierMeans | None = None
        return w

    def _render_tier_means(self) -> None:
        top, how = self.cb_tmeans_tier.currentData() or 10000, self.cb_tmeans_form.currentData() or "raw"
        res = self._rank_read(lambda c: core.tier_means(c, top, how))
        self.tier_mean_data = res
        if res is None or res.at is None:
            self._set_status(self.lb_tmeans_note, self.rank_off_note("구간 평균을 보여 줍니다") if not config.RANK_COLLECT
                                        else "모으는 중입니다. 다음 랭킹 수집부터 보입니다.")
            for t in self.tmeans_tables.values():
                self._fill(t, [])
            return
        self._set_status(self.lb_tmeans_note)
        keep = self._tc_keep()
        for kind, table in self.tmeans_tables.items():
            rows = res.tables.get(kind) or []
            if kind == "team_color" and keep is not None:
                rows = [r for r in rows if keep(r.key)]
            how_ = how if kind == "formation" else "raw"
            self._fill(table, [[self._name_cell(kind, r.key or core.blank_label(kind, how_)), (f"{r.users:,}", r.users),
                                (NA if r.elo is None else f"{r.elo:,.0f}", r.elo or 0),
                                (self._won(r.value_median), r.value_median or 0)] for r in rows], enable_sort=False)
            for i, r in enumerate(rows):
                it = table.item(i, 3)
                if it is not None:
                    it.setToolTip(f"평균 {self._won(r.value_mean)}")
            self._dim_rows(table, [i for i, r in enumerate(rows) if r.thin])
            table.setSortingEnabled(True)

    # [메타 분석 › 승률→점수] N10
    WRELO_COLUMNS = ["하루 승률", "걸음", "평균", "중앙값", "오른 날", "5~95%"]

    def _build_wr_elo_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_wrelo_note = self._note_label()
        self.cb_wrelo_tier = self._tier_combo("wrelo")
        self._meta_top(v, self.lb_wrelo_note, ("순위 구간", self.cb_wrelo_tier))
        self.lb_wrelo_me = self._title_label()
        v.addWidget(self.lb_wrelo_me)
        self.tbl_wrelo = self._make_table(self.WRELO_COLUMNS)
        self.tbl_wrelo.setSortingEnabled(False)
        v.addWidget(self.tbl_wrelo, 1)
        self.wr_elo: core.WinrateElo | None = None
        self.wr_elo_peers = None
        return w

    def _my_elo_now(self, conn) -> float | None:
        """내 ELO — 마지막 스냅숏의 내 줄 → EloLoader 의 마지막 값 → None."""
        sn = core.find_sn(conn, getattr(self._rank, "profile_sn", None), self._nick)
        if sn is not None:
            hist = core.rank_moves(conn, sn).history
            if hist and hist[-1].row is not None and hist[-1].row.elo is not None:
                return hist[-1].row.elo
        data = self._elo.get(self._ouid) if self._ouid else None
        rows = getattr(data, "rows", None) or []
        return rows[-1].get("elo") if rows else None

    def _render_wr_elo(self) -> None:
        top = self.cb_wrelo_tier.currentData() or 10000
        got = self._rank_read(lambda c: (core.winrate_to_elo(c, top), self._my_elo_now(c) if self._ouid else None))
        res, my_elo = got if got else (None, None)
        self.wr_elo, self.wr_elo_peers = res, None
        if res is None or not res.ready:
            self._set_status(self.lb_wrelo_note,
                self.rank_off_note("하루 승률과 점수 변화의 관계를 보여 줍니다") if res is None and not config.RANK_COLLECT
                else f"모으는 중입니다. 하루 간격 스냅숏 쌍이 {config.PREDICT_MIN_PAIRS}개 쌓이면 계산합니다."
                     f"(지금 {res.pairs if res else 0}개 · 예측과 같은 조건).")
            self.lb_wrelo_me.setText("")
            self._fill(self.tbl_wrelo, [], enable_sort=False)
            return
        # 78 ① — 설명은 지우고 이 화면의 결과값인 손익분기만 남긴다
        self._set_status(self.lb_wrelo_note,
                         f"손익분기 약 {res.breakeven:.1f}%" if res.breakeven is not None else "")
        mine = core.my_day_rate(self._matches) if self._ouid else None
        if mine is None:
            self.lb_wrelo_me.setText("")
        else:
            rate, n = mine
            peers = core.winrate_peers(res, rate, my_elo)
            self.wr_elo_peers = peers
            if peers is None:
                self.lb_wrelo_me.setText(f"{self._nick} 최근 하루 {rate:.1f}%({n}판)입니다. 비슷한 승률의 걸음이 없습니다")
            else:
                band = f"같은 점수대(±{peers.band})" if peers.band else "점수대 없이(기록이 적어)"
                self.lb_wrelo_me.setText(
                    f"{self._nick} 최근 하루 {rate:.1f}%({n}판)입니다. 하루 승률이 비슷한(±{config.N10_PEER_RATE}%p) "
                    f"{band} 사람들은 하루 중앙값 {peers.median:+,.0f}점(걸음 {peers.n:,}개)")

        def rng(b):
            return f"{b.lo:.0f}% 미만" if b.lo == 0 else f"{b.lo:.0f}% 이상" if b.hi == 100 else f"{b.lo:.0f}~{b.hi:.0f}%"
        self._fill(self.tbl_wrelo, [[
            rng(b), f"{b.n:,}", NA if b.mean is None else f"{b.mean:+,.0f}",
            NA if b.median is None else f"{b.median:+,.0f}", NA if b.up is None else f"{b.up:.0f}%",
            NA if b.p5 is None else f"{b.p5:+,.0f} ~ {b.p95:+,.0f}"] for b in res.bins], enable_sort=False)
        for i, b in enumerate(res.bins):
            it = self.tbl_wrelo.item(i, 3)
            if b.median:
                delta_item(it, b.median, eps=0.5)   # 칸은 정수로 적는다

    # [랭킹 추이 › 주간 요약] N13
    WEEKLY_FULL_LISTS = ("risers", "wins")   # 줄 수만큼 높이를 고정하는 주간 요약 목록(10명)

    def _build_weekly_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_weekly_note = self._note_label()
        self.cb_weekly_tier = self._tier_combo("weekly")
        self._meta_top(v, self.lb_weekly_note, ("순위 구간(팀컬러 구단가치)", self.cb_weekly_tier))
        # 67 R4 — "지금 메타" 카드 일곱(컷 둘 · 점수 상승 · 하루 최다 승 · 사용 증가 둘 · 최다 보상 구간). 컷 변화는 색 없이 ▲▼
        # (컷이 오르면 나에게 불리 — 좋고 나쁨이 없다 · 2회차 [중]) · "연승" 카드는 없다(재료 없음 — E4)
        cards = QGridLayout()
        cards.setSpacing(8)
        self.weekly_cards: dict[str, StatCard] = {}
        for i, (key, title) in enumerate((("cut_top", f"{config.R4_CUT_TOP}위 컷"), ("cut_200", "200위 컷"),
                                          ("riser", "점수 상승 1위"), ("day_win", "하루 최다 승"),
                                          ("tc_rise", "사용 증가 팀컬러"), ("form_rise", "사용 증가 포메이션"),
                                          ("reward", "100판당 보상 최고 구간"))):
            card = StatCard(title)
            card.value.setWordWrap(True)
            card.sub.setWordWrap(True)
            cards.addWidget(card, i // 4, i % 4)
            self.weekly_cards[key] = card
        for c in range(4):
            cards.setColumnStretch(c, 1)
        v.addLayout(cards)
        grid = QGridLayout()
        self.weekly_titles: dict[str, QLabel] = {}
        # 컷 변화는 표 그대로(순위 셋 × 그때·지금·변화 — 3회차 M6) · 나머지는 줄 목록
        self.weekly_tables: dict[str, FitTableWidget] = {}
        self.weekly_lists: dict[str, MetricRowList] = {}
        spec = (("cuts", "컷 변화"), ("risers", "급상승 10명"), ("wins", "하루 최다 승 10명"),
                ("extremes", "팀컬러별 최고·최저 구단가치"), ("parked", "주차 중"))
        for i, (key, name) in enumerate(spec):
            box = QVBoxLayout()
            title = self._title_label(name)
            box.addWidget(title)
            if key == "cuts":
                self.weekly_tables[key] = self._make_table(["순위", "그때", "지금", "변화"])
                box.addWidget(self.weekly_tables[key], 1)
            else:
                # 10명 목록은 끝까지 보이게(78 ③c — 4줄 상자 안에서 스크롤했다) · 팀컬러별(58줄)·주차는 남는 높이 안에서
                self.weekly_lists[key] = MetricRowList(fixed=key in self.WEEKLY_FULL_LISTS)
                box.addWidget(self.weekly_lists[key], 1)
            grid.addLayout(box, i // 2, i % 2)
            self.weekly_titles[key] = title
        self.lb_weekly_me = self._title_label()
        grid.addWidget(self.lb_weekly_me, 2, 1)
        v.addLayout(grid, 1)
        self.weekly_data: core.Weekly | None = None
        self.weekly_meta_top: dict = {}   # 사용 증가 카드가 고른 줄(테스트가 [메타 변화] 첫 줄과 대조 — 3회차 M5)
        return w

    def _weekly_cut_card(self, card: StatCard, now: float | None, then: float | None, days: float | None) -> None:
        card.set(f"{now:,.0f}점" if now is not None else "—")
        card.set_sub(f"{days:.0f}일 전 {then:,.0f}점" if then is not None and days is not None else
                     ("비교할 원본이 없습니다(14일 밖)" if now is not None else "원본이 없거나 그 순위까지 목록이 안 갑니다"))
        card.set_delta(now, then, unit="점", digits=0, neutral=True)

    def _render_weekly_cards(self, res, rc) -> None:
        """R4 카드 — 20위는 원본에서(rank_cut · 200위 카드와 같은 두 스냅숏 id), 메타 변화 1위는 [메타 변화] 탭 기본값(구간 첫 칸 ·
        그대로)으로 core.meta_trend 를 직접(그 탭을 안 열면 self.meta_trend 가 None — PyQt 7), 최다 보상은 reward_board 한 길(R6 과 같은 수)."""
        cards = self.weekly_cards
        for c in cards.values():
            c.set("—")
            c.set_sub("")
            c.set_delta(None, None)
        if res is None or res.base_at is None:
            return
        days = res.cut_days
        top_now = top_then = None
        if rc is not None:
            top_now = core.rank_cut(rc, config.R4_CUT_TOP, res.base_id)
            top_then = core.rank_cut(rc, config.R4_CUT_TOP, res.cmp_id)
        self._weekly_cut_card(cards["cut_top"], top_now, top_then, days)
        c200 = next(((a, b) for r, a, b in res.cuts if r == 200), (None, None))
        self._weekly_cut_card(cards["cut_200"], c200[1], c200[0], days)
        if res.risers:
            n, a, b, d = res.risers[0]
            cards["riser"].set(n)
            cards["riser"].set_sub(f"점수 {d:+,.0f} · {a:,}위 → {b:,}위 · {res.rise_days:.0f}일 전 대비")
        if res.pair is not None and res.pair.ok and res.day_wins:
            n, r, w_, d, lo = res.day_wins[0]
            cards["day_win"].set(n)
            cards["day_win"].set_sub(f"{w_:,}승 {d:,}무 {lo:,}패 · {r:,}위 · {res.pair.hours:.0f}시간 사이")
        self.weekly_meta_top = {}
        if rc is not None:
            trend = core.group_meta(core.meta_trend(rc, self.TREND_TIERS[0][1]), "raw", frozenset())
            if not trend.collecting:
                for kind, key in (("team_color", "tc_rise"), ("formation", "form_rise")):
                    rows = self.meta_rise_order(trend.rows.get(kind) or [])
                    if not rows:
                        continue
                    r = rows[0]
                    self.weekly_meta_top[kind] = r.key
                    cards[key].set(r.key or core.blank_label(kind))
                    cards[key].set_sub(f"{r.diff_pp:+.1f}%p · {r.now_n - r.then_n:+,}명 · {self.TREND_TIERS[0][0]}")
        if rc is not None and config.fc_games_view_allowed():
            board = core.reward_board(rc)
            cand = [b for b in board.by_value if b.bin is not None and b.median is not None] if board.state == "ok" else []
            if cand:
                best = max(cand, key=lambda b: b.median)
                cards["reward"].set(self._bin_label(best.bin))
                cards["reward"].set_sub(f"100판당 {best.median:,.0f} FC · {best.users:,}명 · 구간 중앙값")

    def _render_weekly(self) -> None:
        top = self.cb_weekly_tier.currentData() or 10000
        end = core.season_end_estimate(self._rank_seasons, self._season_notice(), date.today())
        end_days = end.days_left()
        sn = getattr(self._rank, "profile_sn", None)

        def read(c):
            got = core.weekly(c, core.find_sn(c, sn, self._nick) if self._ouid else None, end_days, top)
            self._render_weekly_cards(got, c)
            return got
        res = self._rank_read(read)
        if res is None:
            self._render_weekly_cards(None, None)
        self.weekly_data = res
        tbl, ttl, lst = self.weekly_tables, self.weekly_titles, self.weekly_lists
        if res is None or res.base_at is None:
            self._set_status(self.lb_weekly_note, self.rank_off_note("주간 요약을 보여 줍니다") if not config.RANK_COLLECT
                                        else "모으는 중입니다. 다음 랭킹 수집부터 보입니다.")
            for t in tbl.values():
                self._fill(t, [])
            for x in lst.values():
                x.set_rows([])
            self.lb_weekly_me.setText("")
            return
        self._set_status(self.lb_weekly_note)
        if res.cut_at:
            ttl["cuts"].setText(f"컷 변화: {res.cut_days:.0f}일 전({stamp(res.cut_at)}) 대비")
            self._fill(tbl["cuts"], [[f"{r:,}위", NA if a is None else f"{a:,.0f}", NA if b is None else f"{b:,.0f}",
                                      NA if a is None or b is None else f"{b - a:+,.0f}"] for r, a, b in res.cuts],
                       enable_sort=False)
        else:
            ttl["cuts"].setText("컷 변화: 모으는 중(같은 시즌 스냅숏이 3일치 넘게 쌓이면)")
            self._fill(tbl["cuts"], [])
        if res.rise_at:
            ttl["risers"].setText(f"급상승 10명: {res.rise_days:.0f}일 전 대비 ELO · 두 시점 다 1만 위 안이던 사람만")
            lst["risers"].set_rows([MetricRow(n, f"{a:,}위 → {b:,}위", (MetricCell(f"{d:+,.0f}", "점수 변화", delta_color(d)),),
                                              rank=i + 1) for i, (n, a, b, d) in enumerate(res.risers)])
        else:
            ttl["risers"].setText("급상승 10명: 모으는 중(원본이 3일치 넘게 쌓이면)")
            lst["risers"].set_rows([])
        if res.pair is not None and res.pair.ok:
            ttl["wins"].setText(f"하루 최다 승 10명: 넥슨 데이터 시각 {res.pair.hours:.1f}시간 사이")
            lst["wins"].set_rows([MetricRow(n, f"{r:,}위", (MetricCell(f"{w_:,}", "승", T.GOOD), MetricCell(f"{d:,}", "무"),
                                                           MetricCell(f"{lo:,}", "패", T.LOSE)), rank=i + 1)
                                  for i, (n, r, w_, d, lo) in enumerate(res.day_wins)])
        else:
            ttl["wins"].setText(f"하루 최다 승: {core.pair_text(res.pair)}")
            lst["wins"].set_rows([])
        ttl["extremes"].setText(f"팀컬러별 최고·최저 구단가치: {self.cb_weekly_tier.currentText()} · "
                                f"{config.META_MIN_USERS}명 이상")
        lst["extremes"].set_rows([MetricRow(c, f"{n:,}명", (MetricCell(self._won(hi[2]), "최고"), MetricCell(self._won(lo[2]), "최저")),
                                            icon=self._emblem_icon(c), key=c,
                                            tip=f"최고 {hi[0]} {hi[1]:,}위 {self._won(hi[2])} · 최저 {lo[0]} {lo[1]:,}위 {self._won(lo[2])}")
                                  for c, n, hi, lo in res.extremes])
        self._start_list_icons(lst["extremes"])
        if res.park_state == "shown":
            ttl["parked"].setText(f"주차 중: {config.WEEKLY_PARK_RANK}위 안 · 이웃 쌍 사이 0판 · 시즌 종료 {end.guess.text}")
            lst["parked"].set_rows([MetricRow(n, "", (MetricCell(f"{r:,}위", "순위"),
                                                      MetricCell(NA if e is None else f"{e:,.0f}", "점수"))) for n, r, e in res.parked])
        else:
            ttl["parked"].setText("주차 중: " + (f"시즌 끝 {config.WEEKLY_PARK_DAYS}일 전부터 보입니다"
                                                 if res.park_state == "far" else "종료일을 몰라 안 냅니다"))
            lst["parked"].set_rows([])
        if res.my_value is not None:
            n, total = res.my_value
            self.lb_weekly_me.setText(f"{self._nick} 구단가치 {n:,}등 / {total:,}(상위 {n * 100 / total:.1f}%)")
        else:
            self.lb_weekly_me.setText("")

    # [랭킹 추이 › 보상] 57 K11 — 100판당 보상(챔스 이상 판만) · 구간별 중앙값 + 이 계정 자리(U8 — 사람 줄·닉네임 없음)
    REWARD_BOARD_COLUMNS = ["구간", "인원", "100판당 (중앙값)", "범위 (하한~상한)"]
    REWARD_BOARD_STATES = {
        "no_season": "모으는 중입니다. 랭킹 수집의 사람별 처리가 한 번 돌면 이 시즌부터 셉니다.",
        "hidden": "이번 시즌은 판수·FC 기록이 시즌 시작보다 늦게 시작돼 보이지 않습니다. 다음 시즌부터 처음부터 셉니다.",
        "no_table": "이 기록은 2.12.2 부터 쌓입니다. 다음 수집부터 셉니다.",
        "empty": f"챔스 이상에서 {config.K11_MIN_GAMES}판 넘게 뛴 구단주가 아직 없습니다. 수집이 쌓이면 보입니다.",
    }

    # 79 — 막대 색 뜻(피드백 18). 화면 글로 안 늘리고 제목 말풍선으로(78 설명 글 빼기)
    RBOARD_COLOR_TIP = "가운데 점선 = 전체 중앙값 · 초록(오른쪽) = 중앙값 이상 · 빨강(왼쪽) = 중앙값 아래 · 막대 길이 = 중앙값과의 차이"

    def _build_reward_board_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_rboard_summary = QLabel("")
        self.lb_rboard_summary.setWordWrap(True)
        v.addWidget(self.lb_rboard_summary)
        # 67 R6 — 카드 둘(참여 인원 · 100판당 중앙값 — "시즌 총 보상" 은 사람마다 범위라 합이 안 선다 · 1회차 [중]) ·
        # 구단가치 구간별 · 팀컬러별 평균 막대(점선 = 전체 중앙값) · 순위 구간 표는 접기 아래
        cards = QHBoxLayout()
        self.rboard_cards = {"users": StatCard("보상 참여 인원"), "median": StatCard("100판당 보상 (중앙값)", T.ACCENT),
                             "mine": StatCard("이 계정 100판당")}
        for c in self.rboard_cards.values():
            cards.addWidget(c, 1)
        cards.addStretch(1)
        v.addLayout(cards)
        grid = QHBoxLayout()
        left = QVBoxLayout()
        value_title = self._title_label("구단가치 구간별 100판당 (지금 값)")
        value_title.setToolTip(self.RBOARD_COLOR_TIP)
        left.addWidget(value_title)
        self.rboard_value_list = AvgBarList()
        left.addWidget(self.rboard_value_list)
        left.addStretch(1)
        right = QVBoxLayout()
        self.lb_rboard_tc_title = self._title_label("팀컬러별 100판당")
        self.lb_rboard_tc_title.setToolTip(self.RBOARD_COLOR_TIP)
        right.addWidget(self.lb_rboard_tc_title)
        self.rboard_tc_list = AvgBarList()
        right.addWidget(self.rboard_tc_list)
        self.rboard_tc_all = AvgBarList()
        self.rboard_tc_more = Collapsible("전체 보기", self.rboard_tc_all)
        right.addWidget(self.rboard_tc_more)
        right.addStretch(1)
        grid.addLayout(left, 1)
        grid.addLayout(right, 1)
        v.addLayout(grid)
        self.tbl_rboard_rank = self._make_table(self.REWARD_BOARD_COLUMNS)
        self.rboard_rank_box = Collapsible("순위 구간별 표", self.tbl_rboard_rank)
        v.addWidget(self.rboard_rank_box)
        v.addStretch(1)
        self.reward_board: core.RewardBoard | None = None   # 테스트가 본다
        return w

    def _my_reward(self, season_start: str | None):
        """이 계정의 100판당(정확값 — 저장 경기 중 이 시즌 챔스 이상 등급 판만). 계정·시즌을 모르면 None."""
        if not self._ouid or not season_start:
            return None
        start = date.fromisoformat(season_start[:10])
        key = (self._details_key(), self._ouid, start)
        if self._reward_cache is None or self._reward_cache[0] != key:
            # 누적 전체에서 이 시즌만 — 시즌 필터(_details)로 지난 시즌을 골라 두면 이번 시즌 판이 없다고 나온다
            rows = [w for w in core.win_divisions(self._details_all, self._ouid)
                    if w.when >= sn.boundary_at(start) and w.division is not None and w.division <= core.CHAMPION_DIVISION_ID]
            self._reward_cache = (key, core.win_rewards(rows))
        return self._reward_cache[1]

    def _show_my_reward(self, r) -> str:
        """이 계정 카드(80 — 피드백 18 "내 값 표시" · 중앙값과 나란히)를 채우고 요약 줄 글을 돌려준다."""
        card = self.rboard_cards["mine"]
        if r is None or not r.games:
            card.set("—")
            card.set_sub("")
            return "이 계정: 이번 시즌 챔스 이상 판이 이 PC 에 없습니다" if r is not None else ""
        card.set(f"{r.per_100:,.0f} FC")
        card.set_sub(f"챔스 이상 {r.games:,}판")
        return f"이 계정: 100판당 {r.per_100:,.0f} FC (이번 시즌 챔스 이상 {r.games:,}판 · 저장 경기로 센 정확값)"

    def _rank_reward_text(self) -> str:
        """지금 등수로 본 시즌 말 순위 보상(시즌 중엔 지금 등수 기준 예상)."""
        data = self._elo.get(self._ouid) if self._ouid else None
        pts = self._elo_points()          # 이번 시즌 하루 한 점 — 마지막 점이 지금
        if data is None or not pts:
            return ""
        rank, got = rank_reward(pts, date.today())
        if not rank:
            return f"지금 {config.RANK_TIERS[-1]:,}위 밖(또는 모름), 순위 보상 구간 밖"
        if got is None:
            return f"지금 {rank:,}위, 순위 보상 구간 밖"
        return f"지금 {rank:,}위입니다. 이대로 끝나면 순위 보상 {got:,} FC"

    def _render_reward_board(self) -> None:
        board = self._rank_read(core.reward_board) if config.fc_games_view_allowed() else None
        self.reward_board = board
        rows = []
        for i, b in enumerate(board.by_rank if board else []):
            if b.median is None:
                mid = (f"표본 {b.users}" if b.users else "-", -1)
                span = ("", -1)
            else:
                mid = (f"{b.median:,.0f} FC", b.median)
                span = (f"{b.lo:,.0f}~{b.hi:,.0f}", b.lo)
            rows.append([(b.label, i), (f"{b.users:,}", b.users), mid, span])
        self._fill(self.tbl_rboard_rank, rows, enable_sort=False)   # 구간 순서 그대로(순위 오름차순)
        self._render_reward_bars(board if board is not None and board.state == "ok" else None)
        mine = " · ".join(t for t in (self._show_my_reward(self._my_reward(board.season_start if board else None)),
                                      self._rank_reward_text()) if t)
        if board is None:
            gate = config.fc_games_view_allowed()
            if gate:
                head = "랭킹 수집 기록을 읽지 못했습니다. 다음 수집 뒤에 다시 보입니다."
            elif config.WEB_DATA and config.RANK_COLLECT:
                head = "남들의 100판당 보상은 새 이용 안내(판수 기록)에 동의한 뒤부터 보입니다. [정보] 창에서 안내를 볼 수 있습니다."
            else:
                head = self.rank_off_note("남들의 100판당 보상을 구간별로 보여 줍니다")
            self.lb_rboard_summary.setText(
                head + (f"\n{mine}" if mine else ""))
            return
        if board.state != "ok":
            self.lb_rboard_summary.setText(self.REWARD_BOARD_STATES.get(board.state, "") + (f"\n{mine}" if mine else ""))
            return
        o = board.overall
        head = (f"전체 {board.users:,}명 · 100판당 중앙값 {o.median:,.0f} FC (하한~상한 {o.lo:,.0f}~{o.hi:,.0f})"
                if o is not None and o.median is not None else f"전체 {board.users:,}명이라 중앙값을 낼 만큼 모이지 않았습니다")
        self.lb_rboard_summary.setText(head + (f"\n{mine}" if mine else ""))

    @staticmethod
    def _reward_bar(name: str, b, icon: tuple = ()) -> AvgBar:
        return AvgBar(name, b.median, f"{b.median:,.0f} FC" if b.median is not None else "—",
                      f"{b.users:,}명" if b.median is not None else f"표본 {b.users:,}명", icon=icon, key=name,
                      tip=(f"{name} · 하한~상한 중앙값 {b.lo:,.0f}~{b.hi:,.0f} FC · {b.users:,}명" if b.median is not None
                           else f"{name} · {config.K11_MIN_PER_BAND}명 미만이라 중앙값을 안 냅니다"))

    def _render_reward_bars(self, board) -> None:
        """67 R6 카드 둘 · 평균 막대 셋. 가운데 점선(기준) = 전체 중앙값 — 이상은 오른쪽 초록, 아래는 왼쪽 빨강(79·80)."""
        cards = self.rboard_cards
        o = board.overall if board is not None else None
        cards["users"].set(f"{board.users:,}명" if board is not None else "—")
        cards["median"].set(f"{o.median:,.0f} FC" if o is not None and o.median is not None else "—")
        cards["median"].set_sub(f"하한~상한 {o.lo:,.0f}~{o.hi:,.0f}" if o is not None and o.median is not None else "")
        base = o.median if o is not None else None
        vals = [self._reward_bar(self._bin_label(b.bin) if b.bin is not None else b.label, b)
                for b in (board.by_value if board is not None else []) if b.bin is not None or b.users]
        self.rboard_value_list.set_rows(vals, base=base)
        tcs = board.by_team_color if board is not None else []
        named = [b for b in tcs if b.median is not None]
        named.sort(key=lambda b: (-b.median, b.label))
        k = config.R6_TC_SHOW
        pick = named if len(named) <= 2 * k else named[:k] + named[-k:]
        self.rboard_tc_list.set_rows([self._reward_bar(b.label, b, self._emblem_icon(b.label)) for b in pick], base=base)
        everything = named + sorted((b for b in tcs if b.median is None), key=lambda b: (-b.users, b.label))
        self.rboard_tc_all.set_rows([self._reward_bar(b.label, b, self._emblem_icon(b.label)) for b in everything], base=base)
        self.lb_rboard_tc_title.setText(
            f"팀컬러별 100판당(높은 {k} · 낮은 {k})" if len(named) > 2 * k else "팀컬러별 100판당")
        self.rboard_tc_more.head.setText(f"전체 {len(everything):,}개 보기")
        self.rboard_tc_more.setVisible(len(everything) > len(pick))
        for lst in (self.rboard_tc_list, self.rboard_tc_all):
            self._start_list_icons(lst)

    # [랭킹 추이 › 예측 되짚기] B8 — 끝난 시즌마다 그 시즌에 낸 예측과 내 계정의 실제 최종 순위(내 계정 하나)
    PREDICT_CHECK_COLUMNS = ["시즌", "예측한 날", "200위 안", "1,000위 안", "예상 순위 80% 범위", "최종 순위", "판정"]

    def _build_predict_check_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_pcheck_note = self._note_label()
        v.addWidget(self.lb_pcheck_note)
        self.tbl_pcheck = self._make_table(self.PREDICT_CHECK_COLUMNS)
        v.addWidget(self.tbl_pcheck, 1)
        return w

    def _render_predict_check(self) -> None:
        """남겨 둔 예측 × 최종 순위. 내 계정이 확인 전(키 바뀜·미지정)이면 새로 받지 않고 지난 기록만 보여 준다 — 문구로 알린다."""
        rows, note, unconfirmed = [], "", False
        kinds: list[str] = []
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                st = store.trade_state(conn)
                mine = st.get("my_ouid")
                if st.get("key_fp") != store.key_fingerprint(config.API_KEY) or not mine:
                    unconfirmed = True
                    mine = mine or st.get("my_ouid_unconfirmed")
                seasons = {s.start.isoformat(): s for s in store.load_seasons(conn)}
                results = core.predict_final_results(conn, mine) if mine else []
            finally:
                conn.close()
        except sqlite3.Error:
            results = []
        for res in results:
            season = seasons.get(res["season_start"])
            label = season.label if season else (res["season_start"] or "-")
            rank = res["rank"] if res["state"] == "found" else None
            for r in res["days"]:
                in_top, in_range = core.judge_predict_row(r, rank)
                p200, p1000 = r.get("p200"), r.get("p1000")
                lo, hi = r.get("lo"), r.get("hi")
                if res["state"] == "found":
                    final = f"{rank:,}위"
                    verdict = " · ".join((("실제 200위 안" if in_top else "실제 200위 밖") if in_top is not None else "",
                                          ("범위 안" if in_range else "범위 밖") if in_range is not None else "")).strip(" ·")
                elif res["state"] == "not_found" and res.get("pending"):
                    final, verdict = "확인 중", "못 찾았습니다. 며칠 더 다시 확인합니다"
                elif res["state"] == "not_found":
                    final, verdict = "확인 불가", "1만 위 밖이거나 닉네임을 바꿨을 수 있습니다"
                elif season is not None and season.end <= date.today():
                    final, verdict = "확인 전", "끝난 시즌입니다. 아직 최종 순위를 확인하지 않았습니다(웹 데이터·수집·안내 동의 필요)."
                else:
                    final, verdict = "시즌 진행 중", ""
                rows.append([label, r["day"],
                             NA if p200 is None else f"{p200 * 100:.0f}%", NA if p1000 is None else f"{p1000 * 100:.0f}%",
                             NA if lo is None or hi is None else f"{lo:,}~{hi:,}위", final, verdict])
                # 67 R8 판정 칸 태그 꼴 — 범위 안 = 맞음 · 범위 밖 = 빗나감 · 그 밖(확인 전·진행 중)은 흐림
                kinds.append("good" if res["state"] == "found" and in_range else
                             "warn" if res["state"] == "found" and in_range is False else "muted")
        if not rows:
            note = ("아직 남은 예측이 없습니다. 예측 카드가 숫자를 내면 하루 한 줄씩 남습니다." if config.WEB_DATA
                    else "넥슨 홈페이지 데이터가 꺼져 있어 최종 순위를 확인하지 못합니다. 남아 있는 예측만 보입니다.")
        else:
            notes = []
            if unconfirmed:
                notes.append("내 계정 확인 전입니다. 지난 기록은 남아 있습니다. [스쿼드·이적]에서 내 계정을 정하면 이어집니다.")
            if not config.WEB_DATA:
                notes.append("넥슨 홈페이지 데이터가 꺼져 있어 최종 순위를 확인하지 못합니다.")
            if not notes:
                notes.append("끝난 시즌의 내 최종 순위는 넥슨 홈페이지에서 한 번 확인해 같이 둡니다(안내에 동의한 뒤부터).")
            note = " ".join(notes)
        self.lb_pcheck_note.setText(note)
        self._fill(self.tbl_pcheck, rows, enable_sort=False)
        for i, kind in enumerate(kinds):
            item = self.tbl_pcheck.item(i, len(self.PREDICT_CHECK_COLUMNS) - 1)
            if item is not None and item.text():
                color = getattr(T, Tag.KINDS[kind])
                item.setForeground(QColor(color))
                item.setBackground(QColor(T.blend(T.PANEL, color, 0.10)))   # tag_qss 와 같은 10% 바탕

    # [승률 그래프 › 순위 변동] N8 · N9 (검색 계정)
    RANK_MOVE_COLUMNS = ["날짜", "순위", "ELO", "승·무·패", "기록된 경기", "판정"]
    RANK_HIST_COLUMNS = ["날짜", "순위", "ELO", "포메이션", "팀컬러", "닉네임"]

    def _build_rank_move_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_rmove_note = self._note_label()
        v.addWidget(self.lb_rmove_note)
        v.addWidget(self._title_label("순위 변동 원인(스냅숏 사이마다)"))
        self.tbl_rmove = self._make_table(self.RANK_MOVE_COLUMNS)
        self.tbl_rmove.setSortingEnabled(False)
        v.addWidget(self.tbl_rmove, 1)
        v.addWidget(self._title_label("변동 이력(바뀐 칸은 굵게)"))
        self.tbl_rhist = self._make_table(self.RANK_HIST_COLUMNS, icons={3: "formation", 4: "emblem"})
        self.tbl_rhist.setSortingEnabled(False)
        v.addWidget(self.tbl_rhist, 1)
        self.rank_move_data: core.RankMoves | None = None
        return w

    def _games_between(self, a: str, b: str) -> int:
        ta, tb = datetime.fromisoformat(a), datetime.fromisoformat(b)
        return sum(1 for m in self._matches_all if m.match_date is not None and ta < m.match_date <= tb)

    def _render_rank_move(self) -> None:
        sn0 = getattr(self._rank, "profile_sn", None)
        res = self._rank_read(lambda c: core.rank_moves(c, core.find_sn(c, sn0, self._nick))) if self._ouid else None
        self.rank_move_data = res
        if res is None or not res.found:
            self._set_status(self.lb_rmove_note,
                self.rank_off_note("검색한 계정의 순위 변동 원인을 보여 줍니다") if not config.RANK_COLLECT else
                "최근 14일 안 1만 위 안에 없거나 랭킹 수집이 꺼져 있습니다.")
            self._fill(self.tbl_rmove, [], enable_sort=False)
            self._fill(self.tbl_rhist, [], enable_sort=False)
            return
        self._set_status(self.lb_rmove_note)
        moves = list(reversed(res.moves))

        def diff(a, b, fmt, invert=False):
            if a is None or b is None:
                return NA if b is None else fmt.format(b)
            d = b - a
            return fmt.format(b) + (f" ({d:+,.0f})" if d else "")
        rows = []
        for m in moves:
            a, b = m.a, m.b
            rows.append([f"{stamp(m.at_a)} → {stamp(m.at_b)}",
                         diff(a.rank if a else None, b.rank if b else None, "{:,}"),
                         diff(a.elo if a else None, b.elo if b else None, "{:,.0f}"),
                         "-" if m.wdl is None else "·".join(str(x) for x in m.wdl),
                         str(self._games_between(m.at_a, m.at_b)), m.verdict])
        self._fill(self.tbl_rmove, rows, enable_sort=False)
        hist = list(reversed(res.history))
        self._fill(self.tbl_rhist, [[stamp(h.at)] + (["1만 위 밖", "", "", "", ""] if h.row is None else [
            f"{h.row.rank:,}", NA if h.row.elo is None else f"{h.row.elo:,.0f}", self._formation_cell(h.row.formation or "-"),
            self._emblem_cell(h.row.color or core.blank_label("team_color")), "닉네임 바뀜" if "nickname" in h.changed else ""])
            for h in hist], enable_sort=False)
        cols = {"formation": 3, "color": 4, "nickname": 5}
        for i, h in enumerate(hist):
            for k in h.changed:
                it = self.tbl_rhist.item(i, cols[k])
                if it is not None:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)

    # [포지션별 최다 상대 › 카드별] N7
    OPP_CARD_COLUMNS = ["카드", "사용률", "만난 판", "내 승·무·패", "승률"]

    def _build_opp_cards_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("자리"))
        self.cb_oppcard_pos = NoScrollComboBox()
        self.cb_oppcard_pos.setMinimumWidth(90)
        self.cb_oppcard_pos.currentIndexChanged.connect(lambda _i: self._invalidate("oppcards"))
        row.addWidget(self.cb_oppcard_pos)
        lb = QLabel("팀컬러")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.ed_oppcard_color = QLineEdit()
        self.ed_oppcard_color.setPlaceholderText("팀컬러 찾기")
        self.ed_oppcard_color.setClearButtonEnabled(True)
        self.ed_oppcard_color.textChanged.connect(lambda _t: self._refresh_color_combo(self.cb_oppcard_color,
                                                                                       self.ed_oppcard_color))
        self.cb_oppcard_color = self._color_grid_combo(self.ed_oppcard_color)
        self.cb_oppcard_color.addItem(self.POSITION_COLOR_ALL)
        self.cb_oppcard_color.currentIndexChanged.connect(lambda _i: self._invalidate("oppcards"))
        self.chk_oppcard_ranked = QCheckBox("1만 위 안 상대만")
        self.chk_oppcard_ranked.toggled.connect(lambda _on: self._invalidate("oppcards"))
        for x in (lb, self.cb_oppcard_color, self.chk_oppcard_ranked):
            row.addWidget(x)
        row.addStretch(1)
        v.addLayout(row)
        self.tbl_oppcard = self._make_table(self.OPP_CARD_COLUMNS, icons={0: "season"})
        self.tbl_oppcard.itemActivated.connect(self._on_oppcard_double_clicked)
        v.addWidget(self.tbl_oppcard, 1)
        self.opp_cards: dict = {}
        return w

    def _on_oppcard_double_clicked(self, item) -> None:
        it = self.tbl_oppcard.item(item.row(), 0)
        sp = it.data(Qt.ItemDataRole.UserRole) if it else None
        if isinstance(sp, int):
            self._show_player_info(sp)

    def _render_opp_cards(self) -> None:
        self._refresh_color_combo(self.cb_oppcard_color, self.ed_oppcard_color)
        _matches, details = self._teamcolor_scope()
        nicknames = None
        color = self.cb_oppcard_color.currentText()
        if color and color != self.POSITION_COLOR_ALL:
            nicknames = {n for n, c in self._team_colors.items() if c == color}
        ranked = self._rank_read(core.ranked_nicknames)
        self.chk_oppcard_ranked.setEnabled(ranked is not None)
        self.chk_oppcard_ranked.setToolTip("" if ranked is not None else
                                           "랭킹 수집 기록이 없어 쓸 수 없습니다. [정보]에서 랭킹 수집을 켜면 하루 뒤부터")
        if ranked is not None and self.chk_oppcard_ranked.isChecked():
            nicknames = set(ranked) if nicknames is None else nicknames & ranked
        cards = core.opponent_cards(details, self._ouid, nicknames) if self._ouid else {}
        self.opp_cards = cards
        cur = self.cb_oppcard_pos.currentData()
        self.cb_oppcard_pos.blockSignals(True)
        self.cb_oppcard_pos.clear()
        for pos in cards:
            self.cb_oppcard_pos.addItem(self._positions.get(pos, str(pos)), pos)
        i = self.cb_oppcard_pos.findData(cur)
        self.cb_oppcard_pos.setCurrentIndex(max(0, i))
        self.cb_oppcard_pos.blockSignals(False)
        rows = cards.get(self.cb_oppcard_pos.currentData()) or []
        self._fill(self.tbl_oppcard, [[
            IconCell(f"{self._names.get(c.sp_id, str(c.sp_id))} ({self._season_name(c.sp_id)})",
                     None, core.season_id_of(c.sp_id)),
            (f"{c.usage:.0f}%", c.usage), (f"{c.met:,}", c.met), (f"{c.win}·{c.draw}·{c.lose}", c.win),
            (win_rate_text(c.win, c.draw, c.lose, c.mixed, digits=0, short=True), c.win_rate)] for c in rows],
            enable_sort=False)
        for i, c in enumerate(rows):
            it = self.tbl_oppcard.item(i, 0)
            if it is not None:
                it.setData(Qt.ItemDataRole.UserRole, c.sp_id)
        self._dim_rows(self.tbl_oppcard, [i for i, c in enumerate(rows) if core.is_weak(c.rated, config.OPP_CARD_MIN)])
        self.tbl_oppcard.setSortingEnabled(True)

    # ── 선수로 구단주 찾기(12) — 화면 ────────────────────────────────
    CARD_OWNER_COLUMNS = ["구단주", "마지막 사용", "경기", "포지션", "강화", "팀컬러", "순위"]
    CARD_USAGE_COLUMNS = ["카드", "사용자", "경기", "강화별 사용자"]
    CARD_OWNER_MAX_CANDIDATES = 50   # 이름 후보 콤보에 이만큼
    OWNER_SCOPE_CARD, OWNER_SCOPE_PLAYER = "card", "player"

    def _build_card_owner_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        lb = QLabel("선수")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.ed_owner_name = QLineEdit()
        self.ed_owner_name.setPlaceholderText("선수 이름")
        self.ed_owner_name.setMaximumWidth(180)
        self.ed_owner_name.textChanged.connect(lambda _t: self._refresh_owner_candidates())
        self.cb_owner_card = IconCombo(config.OWNER_CARD_COMBO_CHARS)
        self._watch_name_ime(self.ed_owner_name, self.cb_owner_card)
        # [카드 / 선수](50단계 N30) — 선수면 고른 카드와 pid 가 같은 모든 시즌 카드를 한꺼번에 본다
        self.cb_owner_scope = NoScrollComboBox()
        self.cb_owner_scope.addItem("이 카드만", self.OWNER_SCOPE_CARD)
        self.cb_owner_scope.addItem("선수(모든 시즌 카드)", self.OWNER_SCOPE_PLAYER)
        self.cb_owner_grade = NoScrollComboBox()
        self.cb_owner_grade.addItem("강화 전체", None)
        for g in range(1, 14):
            self.cb_owner_grade.addItem(f"{g}강", g)
        self.cb_owner_color = NoScrollComboBox()
        self.cb_owner_color.setMinimumWidth(140)
        self.btn_owner_find = QPushButton("찾기")
        self.btn_owner_find.setObjectName("primary")
        self.btn_owner_find.clicked.connect(self._on_owner_find)
        for wd in (lb, self.ed_owner_name, self.cb_owner_card, self.cb_owner_scope, self.cb_owner_grade,
                   self.cb_owner_color, self.btn_owner_find):
            row.addWidget(wd)
        row.addStretch(1)
        v.addLayout(row)
        self.lb_owner_status = self._note_label()   # 처음엔 비어 있다(78 ① — 쓰는 법 안내는 지웠다) · 찾은 뒤 결과 줄
        self.lb_owner_status.hide()
        v.addWidget(self.lb_owner_status)
        self.lb_owner_backfill = QLabel("")
        self.lb_owner_backfill.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.lb_owner_backfill.setVisible(False)
        v.addWidget(self.lb_owner_backfill)
        # 선수 모드에서만 — 카드별·강화별 사용자 수(어느 시즌 카드를 많이 쓰나)
        self.tbl_owner_cards = self._make_table(self.CARD_USAGE_COLUMNS, icons={0: "season"})
        self.fold_owner_cards = Collapsible("카드별 · 강화별 사용자", self.tbl_owner_cards, opened=True)
        self.fold_owner_cards.setVisible(False)
        v.addWidget(self.fold_owner_cards)
        self.tbl_owner = self._make_table(self.CARD_OWNER_COLUMNS, icons={5: "emblem", 6: "division"})
        self.tbl_owner.itemActivated.connect(self._on_owner_double_clicked)
        v.addWidget(self.tbl_owner, 1)
        self.owner_rows: list[dict] = []   # 테스트가 결과를 본다
        self._refresh_owner_colors()
        return w

    def _refresh_owner_colors(self) -> None:
        cur = self.cb_owner_color.currentData()
        self.cb_owner_color.blockSignals(True)
        self.cb_owner_color.clear()
        self.cb_owner_color.addItem("팀컬러 전체", None)
        for c in sorted({c for c in self._team_colors.values() if c}):
            self.cb_owner_color.addItem(c, c)
        i = self.cb_owner_color.findData(cur)
        self.cb_owner_color.setCurrentIndex(max(0, i))
        self.cb_owner_color.blockSignals(False)

    def _refresh_owner_candidates(self) -> None:
        """입력 config.CARD_NAME_MIN_CHARS 글자부터(조합 중인 글자도 센다) 메타 이름(spid 8만 건)에서 후보 — 같은 이름의 시즌 카드가 여럿이라 시즌을 같이 적는다."""
        self._refresh_card_candidates(self.ed_owner_name, self.cb_owner_card)

    def _name_suggestions(self, edit: QLineEdit, names: list[str]) -> None:
        """이름 칸 자동완성 — 서로 다른 이름 앞 N 개(들어온 순서 그대로). 시즌은 옆 콤보가 고른다. 칸마다 처음 쓸 때 붙인다.
        textChanged 가 키 입력의 자동완성보다 먼저라, 치는 글자에 맞는 목록이 그 자리에서 뜬다."""
        comp = edit.completer()
        if comp is None:
            comp = QCompleter(QStringListModel(edit), edit)
            comp.setFilterMode(Qt.MatchFlag.MatchContains)   # 후보를 이름 중간까지 찾으니 — 기본(앞부터)이면 "흥민" 으로 찾은 줄이 팝업에서 사라진다
            edit.setCompleter(comp)
        comp.model().setStringList(list(dict.fromkeys(names))[:config.CARD_NAME_SUGGESTIONS])
        if not names:
            comp.popup().hide()   # 코드로 칸을 비우면 Qt 가 안 닫아 빈 네모가 남는다(실측 2026-11-06)

    def _watch_name_ime(self, edit: QLineEdit, combo: IconCombo) -> None:
        """한글 조합 중인 글자도 후보에 센다 — 조합 중 글자는 text()에 없고 textChanged 도 안 낸다(2026-11-08 사용자:
        "민만 치면 아무것도 안 나온다"). 입력기 이벤트는 eventFilter 가 받아 조합 글자를 칸에 적어 둔다."""
        if not hasattr(self, "_name_ime_edits"):
            self._name_ime_edits: dict[QLineEdit, IconCombo] = {}
        self._name_ime_edits[edit] = combo
        edit.installEventFilter(self)

    def _on_name_ime(self, edit: QLineEdit, event) -> None:
        edit.setProperty("ime_preedit", event.preeditString())
        if event.commitString():
            edit.setProperty("ime_commit", True)   # 확정 글자가 들어가면 textChanged 가 뒤따른다 — 거기서 다시 센다
        else:
            self._refresh_card_candidates(edit, self._name_ime_edits[edit], from_ime=True)

    def _refresh_card_candidates(self, edit: QLineEdit, combo: IconCombo, from_ime: bool = False) -> None:
        if not from_ime and not edit.property("ime_commit"):
            edit.setProperty("ime_preedit", "")    # 키보드·코드로 바뀐 글 — 남아 있던 조합 글자는 이미 없다
        edit.setProperty("ime_commit", False)
        text, cur = edit.text(), edit.cursorPosition()
        needle = (text[:cur] + (edit.property("ime_preedit") or "") + text[cur:]).strip()
        if len(needle) < config.CARD_NAME_MIN_CHARS:
            self._name_suggestions(edit, [])
            combo.set_icon_items([])
            return
        hits = [(name, sp) for sp, name in self._names.items() if isinstance(name, str) and needle in name]
        hits.sort(key=lambda x: (x[0] != needle, len(x[0]), x[0], -x[1]))
        self._name_suggestions(edit, [name for name, _sp in hits])
        if from_ime and hits and edit.hasFocus():
            # 조합만 바뀌면 Qt 가 팝업을 안 연다 — 걸러 둔 목록은 이미 needle 에 맞으니 칸 글자로 연다. 초점이 없을 때 열면
            # QLineEdit 이 고르기 신호를 안 이어 둔 채라 골라도 칸에 안 들어간다(offscreen 실측 2026-11-08)
            comp = edit.completer()
            comp.setCompletionPrefix(edit.text())
            comp.complete()
        combo.set_icon_items([(f"{name} ({self._season_name(sp)})", sp, ("season", core.season_id_of(sp)))
                              for name, sp in hits[:self.CARD_OWNER_MAX_CANDIDATES]])
        self._start_list_icons(combo)

    # ── 강화 비용(83) — 화면 ────────────────────────────────
    ENHANCE_COLUMNS = ["강화 단계", "성공 확률", "재료", "재료비", "보호비", "1회 비용", "평균 비용", "비중"]
    ENHANCE_BUDGET_COLUMNS = ["붙을 확률", "금액"]
    ENHANCE_TRY_COLUMNS = ["시도 횟수", "붙을 확률"]
    ENHANCE_TRY_TIP = ("이 횟수만큼 도전했을 때 목표 강화에 닿을 확률입니다. 실패해서 떨어진 뒤 다시 오르는 시도까지 셉니다. "
                       "보호를 건 한 단계만 남았으면 1 − (1 − 성공 확률)^횟수 와 같습니다.")
    ENHANCE_RATES = (95, 80, 60, 40, 30)   # 보호 비율 고르기 — 40% 구간은 넥슨이 최대 10%p 낮출 수 있다
    ENHANCE_BUDGET_W = 240                 # 금액 구간 칸 폭 — 나머지는 그래프가 쓴다
    ENHANCE_COLUMN_TIPS = {
        "성공 확률": "넥슨 공지 확률 × 재료 게이지. 게이지를 다 못 채우면 그만큼 낮아집니다.",
        "재료": "게이지를 채우는 가장 싼 재료 조합. 최대 5장입니다.",
        "재료비": "재료 조합의 값. OVR마다 낮은 시세 10장의 평균이라, 매물이 적으면 실제로는 더 들 수 있습니다.",
        "보호비": "시도 한 번마다 내는 돈 = 그 강화 시세 × 보호 비율. 성공해도 냅니다.",
        "1회 비용": "한 번 도전할 때 나가는 돈 = 재료비 + 보호비.",
        "평균 비용": "목표까지 가는 동안 이 강화에 드는 평균 금액 = 1회 비용 × 평균 시도 수. 떨어져 다시 지나는 횟수까지 넣습니다.",
        "비중": "전체 평균 비용 중 이 강화가 차지하는 몫.",
    }

    def _build_enhance_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.ed_enh_name = QLineEdit()
        self.ed_enh_name.setPlaceholderText("선수 이름")
        self.ed_enh_name.setMaximumWidth(180)
        self.ed_enh_name.textChanged.connect(lambda _t: self._refresh_card_candidates(self.ed_enh_name, self.cb_enh_card))
        self.cb_enh_card = IconCombo(config.OWNER_CARD_COMBO_CHARS)
        self._watch_name_ime(self.ed_enh_name, self.cb_enh_card)
        self.cb_enh_start, self.cb_enh_target = NoScrollComboBox(), NoScrollComboBox()
        for g in range(1, 14):
            if g < 13:
                self.cb_enh_start.addItem(f"{g}강", g)
            if g > 1:
                self.cb_enh_target.addItem(f"→ {g}강", g)
        self.cb_enh_target.setCurrentIndex(self.cb_enh_target.findData(config.ENHANCE_DEFAULT_TARGET))
        self.cb_enh_protect = NoScrollComboBox()
        self.cb_enh_protect.addItem("보호 안 함", None)
        for g in range(core.ENHANCE_PROTECT_FROM, core.ENHANCE_GRADES_MAX):
            self.cb_enh_protect.addItem(f"{g}강부터 보호", g)
        self.cb_enh_protect.setCurrentIndex(self.cb_enh_protect.findData(core.ENHANCE_PROTECT_FROM))
        self.cb_enh_rate = NoScrollComboBox()
        # 비율은 넥슨이 정한다 — 이 칸은 앱의 값이 틀렸을 때(선수별 조정 · 7강까지 추정) 고치는 자리다
        self.cb_enh_rate.addItem("보호비 공지 기준", None)
        for pct in self.ENHANCE_RATES:
            self.cb_enh_rate.addItem(f"실제 비율 {pct}%로 계산", pct)
        self.cb_enh_protect.currentIndexChanged.connect(
            lambda _i: self.cb_enh_rate.setEnabled(self.cb_enh_protect.currentData() is not None))
        self.btn_enh_calc = QPushButton("계산")
        self.btn_enh_calc.setObjectName("primary")
        self.btn_enh_calc.clicked.connect(self._on_enhance_calc)
        for wd in (self.ed_enh_name, self.cb_enh_card, self.cb_enh_start, self.cb_enh_target,
                   self.cb_enh_protect, self.cb_enh_rate, self.btn_enh_calc):
            row.addWidget(wd)
        row.addStretch(1)
        v.addLayout(row)
        self.lb_enh_status = self._note_label()
        self.lb_enh_status.hide()
        v.addWidget(self.lb_enh_status)

        self.enh_result_box = QWidget()
        box = QVBoxLayout(self.enh_result_box)
        box.setContentsMargins(0, 0, 0, 0)
        self.lb_enh_head = QLabel("")
        self.lb_enh_head.setWordWrap(True)
        self.lb_enh_head.setTextFormat(Qt.TextFormat.RichText)
        box.addWidget(self.lb_enh_head)
        self.lb_enh_result = QLabel("")
        self.lb_enh_result.setWordWrap(True)
        self.lb_enh_result.setTextFormat(Qt.TextFormat.RichText)
        box.addWidget(self.lb_enh_result)

        mid = QHBoxLayout()
        self.enh_budget_panel = QWidget()
        self.enh_budget_panel.setFixedWidth(self.ENHANCE_BUDGET_W)
        side = QVBoxLayout(self.enh_budget_panel)
        side.setContentsMargins(0, 0, 0, 0)
        self.tbl_enh_budget = self._make_table(self.ENHANCE_BUDGET_COLUMNS)
        self.tbl_enh_budget.setSortingEnabled(False)
        self.tbl_enh_budget.set_fit_rows(keep_all=True)
        side.addWidget(self.tbl_enh_budget)
        self.ed_enh_budget = QLineEdit()
        self.ed_enh_budget.setPlaceholderText("예산(예: 3000만, 1.5억)")
        self.ed_enh_budget.textChanged.connect(lambda _t: self._enh_redraw())
        side.addWidget(self.ed_enh_budget)
        self.lb_enh_chance = QLabel("")
        self.lb_enh_chance.setWordWrap(True)
        self.lb_enh_chance.setTextFormat(Qt.TextFormat.RichText)
        side.addWidget(self.lb_enh_chance)
        self.tbl_enh_tries = self._make_table(self.ENHANCE_TRY_COLUMNS)
        self.tbl_enh_tries.setSortingEnabled(False)
        self.tbl_enh_tries.set_fit_rows(keep_all=True)
        for c in range(len(self.ENHANCE_TRY_COLUMNS)):
            self.tbl_enh_tries.horizontalHeaderItem(c).setToolTip(self.ENHANCE_TRY_TIP)
        side.addWidget(self.tbl_enh_tries)
        side.addStretch(1)
        mid.addWidget(self.enh_budget_panel)
        self.chart_enh_budget = charts.BudgetCurveChart()
        mid.addWidget(self.chart_enh_budget, 1)
        mid.addStretch(0)   # 그래프를 숨기면(시도 횟수 표만) 남는 폭을 받는다 — 없으면 왼쪽 칸이 가운데로 간다
        box.addLayout(mid)

        self.tbl_enhance = self._make_table(self.ENHANCE_COLUMNS)
        self.tbl_enhance.setSortingEnabled(False)
        self.tbl_enhance.set_fit_rows(keep_all=True)
        self.tbl_enhance.setItemDelegateForColumn(0, GradeStepDelegate(self.tbl_enhance))
        for c, title in enumerate(self.ENHANCE_COLUMNS):
            if title in self.ENHANCE_COLUMN_TIPS:
                self.tbl_enhance.horizontalHeaderItem(c).setToolTip(self.ENHANCE_COLUMN_TIPS[title])
        box.addWidget(self.tbl_enhance)
        self.enh_result_box.hide()
        v.addWidget(self.enh_result_box)
        v.addStretch(1)
        self._enh_req = 0
        self._enh_worker: EnhanceLoader | None = None
        self._enh_shown: EnhanceResult | None = None   # 예산을 바꾸면 요청 없이 다시 그린다
        return w

    def _on_enhance_calc(self) -> None:
        sp = self.cb_enh_card.currentData()
        if not isinstance(sp, int):
            self._set_status(self.lb_enh_status, "선수 이름을 넣고 카드를 고르세요.")
            return
        start, target = self.cb_enh_start.currentData(), self.cb_enh_target.currentData()
        if target <= start:
            self._set_status(self.lb_enh_status, "목표 강화는 현재 강화보다 높아야 합니다.")
            return
        if self._enh_worker is not None:
            self._enh_worker.cancel()
        self._enh_req += 1
        worker = EnhanceLoader(self._enh_req, sp, start, target, self.cb_enh_protect.currentData(), self.cb_enh_rate.currentData())
        worker.progress.connect(self._on_enhance_progress)
        worker.loaded.connect(self._on_enhance_loaded)
        worker.failed.connect(self._on_enhance_failed)
        self._enh_worker = worker
        self._enh_shown = None
        self.enh_result_box.hide()
        self._set_status(self.lb_enh_status, "시세를 확인하는 중입니다…")
        worker.start()

    def _on_enhance_progress(self, req: int, done: int, total: int) -> None:
        if req == self._enh_req:
            self._set_status(self.lb_enh_status, f"재료 시세를 대조하는 중입니다 {done}/{total}")

    def _on_enhance_failed(self, req: int, msg: str) -> None:
        if req == self._enh_req:
            self._set_status(self.lb_enh_status, msg)

    def _on_enhance_loaded(self, req: int, payload) -> None:
        if req != self._enh_req:
            return
        est = payload.est
        set_grade_holo(payload.holo)
        self.tbl_enhance.viewport().update()
        self._set_status(self.lb_enh_status, "보호 제외 클래스라 보호 없이 계산했습니다." if est.protect_excluded else "")
        self.lb_enh_result.setText(enhance_summary_html(est, payload.alt, payload.best))
        budgets = est.budgets
        self._fill(self.tbl_enh_budget, [[f"{q}%", enhance_won(b)] for q, b in budgets], enable_sort=False)
        self._fill(self.tbl_enhance, [enhance_row(s, est.mean_cost) for s in est.steps], enable_sort=False)
        self._fill(self.tbl_enh_tries, [[enhance_tries_text(n), enhance_try_chance_text(p)] for n, p in est.tries], enable_sort=False)
        # 시도 횟수 표는 정확히 풀어서 금액 흉내를 못 돌린 구간(평균 시도 수백만 번)에도 나온다
        for wd in (self.tbl_enh_budget, self.ed_enh_budget, self.lb_enh_chance, self.chart_enh_budget):
            wd.setVisible(bool(budgets))
        self.tbl_enh_tries.setVisible(bool(est.tries))
        self.enh_budget_panel.setVisible(bool(budgets) or bool(est.tries))
        self._enh_shown = payload
        self._enh_redraw()
        self.enh_result_box.show()

    def _enh_redraw(self) -> None:
        """맨 위 금액 · 예산 확률 · 그래프 세로선 — 예산 칸이 바뀔 때도 이 길로(요청 없음)."""
        if self._enh_shown is None:
            return
        est = self._enh_shown.est
        q = core.ENHANCE_EXPECT_Q
        self.lb_enh_head.setText(enhance_head_html(self._enh_shown.name, est, self._enh_shown.priced_at))
        marks = []
        budget = est.budget_at(q)
        if budget is not None:
            marks.append((budget, f"{q}% {enhance_won(budget)}", T.TEXT_DIM, True))
        text = self.ed_enh_budget.text().strip()
        amount = core.enhance_parse_money(text)
        chance = None if amount is None else est.chance_within(amount)
        if chance is not None:
            self.lb_enh_chance.setText(enhance_chance_html(amount, chance))
            marks.append((amount, f"예산 {enhance_won(amount)}", T.CHART_RANK, False))
        else:
            self.lb_enh_chance.setText("금액을 읽지 못했습니다" if text else "")
        self.chart_enh_budget.set_data(est.curve, marks, enhance_won)

    def _show_backfill_note(self) -> None:
        if not hasattr(self, "lb_owner_backfill"):
            return
        left = self._backfill_left
        busy = self._backfill_worker is not None and self._backfill_worker.isRunning()
        text = ""
        if left and left[0]:
            done = left[1] - left[0]
            text = (f"색인 중 {done:,}/{left[1]:,} 경기. 결과가 덜 나올 수 있습니다" if busy else
                    f"색인 대기 중 {done:,}/{left[1]:,} 경기. 결과가 덜 나올 수 있습니다")
        self.lb_owner_backfill.setText(text)
        self.lb_owner_backfill.setVisible(bool(text))

    def _on_owner_find(self) -> None:
        self._refresh_owner_colors()
        sp = self.cb_owner_card.currentData()
        if not isinstance(sp, int):
            self._set_status(self.lb_owner_status, "선수 이름을 넣고 카드를 고르세요.")
            return
        grade, color = self.cb_owner_grade.currentData(), self.cb_owner_color.currentData()
        player = self.cb_owner_scope.currentData() == self.OWNER_SCOPE_PLAYER
        spids = store.card_ids_of_player(self._names, sp) if player else [sp]
        since = datetime.now().date().toordinal() - config.CARD_OWNER_DAYS
        snap: dict = {}
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                owners = store.owners_using_cards(conn, spids, since, grade=grade)
                left = store.unindexed_count(conn)
            finally:
                conn.close()
            rconn = rankcollect.open_rank_db_ro()
            if rconn is not None:
                try:
                    snap = rankerpick.snapshot_index(rconn)
                finally:
                    rconn.close()
        except sqlite3.Error as e:
            self._set_status(self.lb_owner_status, f"읽지 못했습니다: {e}")
            return
        self._backfill_left = left
        self._show_backfill_note()
        rows, shown, unknown = [], [], 0
        for o in owners:
            rank, tc, grade_icon, emblem = snap.get(o["nickname"], (None, "", None, ""))
            tc = tc or self._team_colors.get(o["nickname"] or "") or ""
            if color is not None and tc != color:
                unknown += not tc
                continue
            pos = max(o["positions"], key=o["positions"].get)
            grades = " · ".join(f"{g}강" for g, _n in sorted(o["grades"].items(), key=lambda x: -x[1])
                                if isinstance(g, int))
            day = datetime.fromordinal(o["last_day"]).date().isoformat()
            rows.append([o["nickname"] or "-", (day, o["last_day"]), (str(o["games"]), o["games"]),
                         self._positions.get(pos, str(pos)), grades,
                         # 스냅숏에 있으면 그 줄의 엠블럼, 없으면 팀컬러 표와 같은 출처 순서(M4 — 수집 끈 사용자는 전부 후자)
                         self._emblem_cell(tc, emblem=emblem) if tc else "모름",
                         IconCell(f"{rank:,}" if rank else "-", rank or 10 ** 6, grade_icon if rank else None)])
            shown.append(o)
        self.owner_rows = shown
        self._fill(self.tbl_owner, rows)
        self._fill_card_usage(shown if player else [])
        if player:
            who = self._names.get(sp) or self.cb_owner_card.currentText()
            name = f"{who}: 시즌 카드 {len(spids)}장 합쳐서"
        else:
            name = self.cb_owner_card.currentText()
        note = f"{name}: 구단주 {len(rows)}명(최근 {config.CARD_OWNER_DAYS}일 선발)"
        if color is not None:
            note += f" · 팀컬러를 모르는 구단주 {unknown}명은 빠졌습니다(랭킹 1만 명 안이거나 팀컬러를 불러온 상대만 압니다)"
        self._set_status(self.lb_owner_status, note)

    def _fill_card_usage(self, owners: list[dict]) -> None:
        """선수 모드의 카드별·강화별 사용자 표 — 카드 모드(owners 비어 있음)에서는 접어 숨긴다."""
        self.fold_owner_cards.setVisible(bool(owners))
        rows = []
        for u in store.card_usage(owners):
            grades = " · ".join(f"{g}강 {n}명" for g, n in sorted((g, n) for g, n in u["grades"].items() if isinstance(g, int)))
            rows.append([IconCell(f"{self._names.get(u['spid'], str(u['spid']))} ({self._season_name(u['spid'])})",
                                  None, core.season_id_of(u["spid"])),
                         (f"{u['owners']:,}", u["owners"]), (f"{u['games']:,}", u["games"]), grades or "-"])
        self._fill(self.tbl_owner_cards, rows)

    def _on_owner_double_clicked(self, item) -> None:
        name_item = self.tbl_owner.item(item.row(), 0)
        nick = name_item.text() if name_item else ""
        if nick and nick != "-":
            for ed in self._nick_edits:
                ed.setText(nick)
            self._api_search(nick)

    # ── 랭커와 비교(1.4.1 N1) ─────────────────────────────────────────
    RANKER_COLUMNS = ["포지션", "선수", "출전", *[name for name, _ in core.RANKER_METRICS], "랭커 표본", "기준일"]

    def _build_ranker_compare_tab(self) -> QWidget:
        """내 카드(가장 많이 선 자리) vs 그 카드를 그 자리에 쓴 상위 랭커들의 경기당 평균 — 넥슨 오픈API ranker-stats."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.lb_ranker_status = QLabel("")
        self.lb_ranker_status.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(self.lb_ranker_status)
        self.tbl_ranker = self._make_table(self.RANKER_COLUMNS, icons={1: "season"})
        self.tbl_ranker.itemActivated.connect(self._on_ranker_double_clicked)
        v.addWidget(self.tbl_ranker, 1)
        return w

    def _render_ranker_compare(self, details: list[dict]) -> None:
        today = datetime.now().date().isoformat()
        if self._ranker_day != today:  # 하루 캐시 — 날이 바뀌면 다시 받는다
            self._ranker_day, self._ranker_data, self._ranker_failed = today, {}, None
        pairs = core.ranker_targets(details, self._ouid, config.RANKER_COMPARE_MAX)
        missing = [p for p in pairs if p not in self._ranker_data]
        busy = self._ranker_loader is not None and self._ranker_loader.isRunning()
        # 받는 중이면 새로 띄우지 않는다 — 끝나면(finished) 지금 범위로 다시 그리며 남은 쌍을 묻는다
        if missing and not busy and config.API_KEY and self._ranker_failed != tuple(missing):
            self._start_ranker_loader(missing)
            busy = True
        rows_data = core.ranker_compare(details, self._ouid, self._ranker_data, config.RANKER_COMPARE_MAX)
        self.ranker_rows = rows_data  # 테스트가 계산 결과를 본다
        if self._ranker_note:
            self.lb_ranker_status.setText(self._ranker_note)
        elif busy:
            self.lb_ranker_status.setText(f"랭커 기록을 받는 중… ({len(missing)}장)")
        else:
            self.lb_ranker_status.setText("" if pairs else "이 범위에 선발로 뛴 카드가 없습니다.")
        few_r, few_me = config.RANKER_MIN_MATCHES, core.MIN_PLAYER_GAMES
        rows = []
        for r in rows_data:
            row = [self._positions.get(r.pos, str(r.pos)),
                   IconCell(self._names.get(r.sp_id, str(r.sp_id)), None, core.season_id_of(r.sp_id)), (f"{r.games}", r.games)]
            for name, f in core.RANKER_METRICS:
                pct = isinstance(f, tuple)
                fmt = "{:.0f}" if pct else "{:.2f}"
                mine = r.mine.get(name, 0.0)
                if r.ranker:
                    theirs = r.ranker[name]
                    row.append((f"{fmt.format(mine)} / {fmt.format(theirs)}", mine - theirs))
                else:
                    row.append((f"{fmt.format(mine)} / {NA}", -1e9))
            row.append((f"{r.ranker_games}" if r.ranker_games else ("받는 중" if (r.sp_id, r.pos) in missing and busy
                                                                    else "기록 없음"), r.ranker_games))
            row.append(r.ranker_date or NA)
            rows.append(row)
        self._fill(self.tbl_ranker, rows, enable_sort=False)
        for i, r in enumerate(rows_data):
            weak = r.ranker_games < few_r or r.games < few_me
            name_item = self.tbl_ranker.item(i, 1)
            if name_item:
                name_item.setData(Qt.ItemDataRole.UserRole, r.sp_id)
            pos_item = self.tbl_ranker.item(i, 0)
            line = core.position_line(r.pos)
            if pos_item and line and not weak:
                pos_item.setForeground(QColor(T.POS_COLORS[line]))
            if weak:  # 표본 흐림 규칙(1.2.1) — 색 + 툴팁
                tip = (f"랭커 표본 {r.ranker_games}경기(기준 {few_r})" if r.ranker_games < few_r
                       else f"내 출전 {r.games}경기(기준 {few_me})") + ". 차이가 크게 흔들립니다."
                for c in range(self.tbl_ranker.columnCount()):
                    item = self.tbl_ranker.item(i, c)
                    if item:
                        item.setForeground(QColor(T.TEXT_DIM))
                        item.setToolTip(tip)
                        item.setData(Qt.ItemDataRole.UserRole + 1, True)
        self.tbl_ranker.setSortingEnabled(True)

    def _start_ranker_loader(self, pairs: list) -> None:
        self._ranker_note = ""
        self.stop_api_loaders()  # 사용자가 연 화면이 먼저 — 끝나면(finished) 랭커 픽·특성이 잇는다
        ld = RankerStatsLoader(self._api, pairs, config.DEFAULT_MATCH_TYPE)
        ld.done.connect(self._on_ranker_done)
        ld.failed.connect(lambda msg, key=tuple(pairs): self._on_ranker_failed(key, msg))
        ld.finished.connect(self._on_ranker_finished)
        self._ranker_loader = ld
        ld.start()

    def _on_ranker_done(self, res: dict) -> None:
        self._ranker_data.update(res)

    def _on_ranker_failed(self, key: tuple, msg: str) -> None:
        self._ranker_failed = key  # 같은 쌍을 같은 화면에서 되풀이해 묻지 않는다 — 다음 검색·다음 날 다시
        self._ranker_note = f"랭커 기록을 받지 못했습니다. ({msg})"

    def _on_ranker_finished(self) -> None:
        # finished 에서 — done 은 스레드 안에서 나와 그 순간 isRunning 이 참이다(TradeLoader 와 같은 이유)
        self._invalidate("rankercmp")
        self.start_visible_api_loader()

    def _on_ranker_double_clicked(self, item) -> None:
        name_item = self.tbl_ranker.item(item.row(), 1)
        sp_id = name_item.data(Qt.ItemDataRole.UserRole) if name_item else None
        if isinstance(sp_id, int):
            self._show_player_info(sp_id)

    def _build_finishing_tab(self) -> QWidget:
        """선수별 결정력 — 슈터별 슛·골·전환율·xG·어시스트. xG는 추정치(stats.shot_xg)."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.tbl_finishing = self._make_table(self.FINISHING_COLUMNS, icons={0: "season"})
        self.tbl_finishing.itemActivated.connect(
            self._on_finishing_double_clicked)
        v.addWidget(self.tbl_finishing, 1)
        return w

    def _render_finishing(self, details: list[dict]) -> None:
        players = core.finishing_ranking(
            details, self._ouid, name_of=lambda i: self._names.get(i, str(i)))
        rows = []
        for p in players:
            rows.append([
                IconCell(p.name, None, core.season_id_of(p.sp_id)), (f"{p.shots}", p.shots), (f"{p.on_target}", p.on_target),
                (f"{p.goals}", p.goals), (f"{p.conversion:.0f}%", p.conversion),
                (f"{p.xg:.1f}", p.xg), (f"{p.xg_diff:+.1f}", p.xg_diff),
                (f"{p.assists}", p.assists)])
        self._fill(self.tbl_finishing, rows, enable_sort=False)
        # 골−xG(6열)에 색: +면 초록(해결력↑), −면 빨강. spId 는 선수명(0열)에.
        peak = max((abs(p.xg_diff) for p in players), default=1) or 1
        for r, p in enumerate(players):
            self._tint(self.tbl_finishing.item(r, 6), abs(p.xg_diff), peak,
                       T.GOOD if p.xg_diff >= 0 else T.BAD)
            name_item = self.tbl_finishing.item(r, 0)
            if name_item:
                name_item.setData(Qt.ItemDataRole.UserRole, p.sp_id)
        self.tbl_finishing.sortByColumn(3, Qt.SortOrder.DescendingOrder)
        self.tbl_finishing.setSortingEnabled(True)

    def _on_finishing_double_clicked(self, item) -> None:
        """결정력 표에서 선수 더블클릭 → 선수 카드. spId 는 0열 UserRole."""
        name_item = item.tableWidget().item(item.row(), 0)
        sp_id = name_item.data(Qt.ItemDataRole.UserRole) if name_item else None
        if isinstance(sp_id, int):
            self._show_player_info(sp_id)

    @staticmethod
    def _make_table(columns: list[str], icons: dict[int, str] | None = None) -> FitTableWidget:
        """모든 표 — 열은 글자 폭 기준으로 잡고 남는 폭은 비율대로 나누며, 창이
        좁으면 글꼴을 줄여 맞춘다(FitTableWidget). 예전엔 첫 열만 내용 맞춤이고
        나머지는 균등 분할(Stretch)이라, 둘째 열 이후가 길면 "…" 로 잘렸다
        (선수 조합 '선수 B' 191 < 317px, 시즌별 '기간', 1280 폭에서 경기 목록
        '스코어'(승부차기)·팀컬러 이름). 폭은 _fill 이 채운 뒤 다시 잰다."""
        t = FitTableWidget(0, len(columns))
        t.setHorizontalHeaderLabels(columns)
        for c, name in enumerate(columns):   # 96 T2 — 용어 머리글은 어느 표든 같은 말풍선(glossary.HEADERS)
            tip = glossary.header_tip(name)
            item = t.horizontalHeaderItem(c)
            if tip and item is not None:
                item.setToolTip(tip)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        t.setAlternatingRowColors(True)
        t.setSortingEnabled(True)
        t.setItemDelegate(RowBorderDelegate(t))
        hdr = t.horizontalHeader()
        hdr.setMinimumSectionSize(0)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        t.set_base_font_px(T.BASE_FONT_PX, T.BASE_FONT_PX)
        t.set_fit_rows()   # 높이는 줄 수만큼(78 ③c) — 남는 높이는 레이아웃의 다른 칸·아래 빈 곳으로
        if icons:
            t.set_icon_columns(icons)   # 표를 만들 때 한 번 — 열 폭을 그림이 오기 전부터 잡는다
        return t

    def _build_players_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.seg_player_group = Segmented([n for n, _cols in self.PLAYER_GROUPS], self._saved_player_group())
        self.seg_player_group.changed.connect(self._on_player_group)
        chips = QHBoxLayout()
        chips.addWidget(self.seg_player_group)
        chips.addStretch(1)
        v.addLayout(chips)
        self.tbl_players = self._make_table(self.PLAYER_COLUMNS, icons={1: "season"})
        self.tbl_players.setItemDelegateForColumn(4, BoldColumnDelegate(self.tbl_players))   # 승률 굵게(65 M9 · E7)
        # 88 Q1 — 평점 칸 글자 왼쪽에 최근 평점 꺾은선(새 열 아님 · 값은 칸의 SPARK_ROLE)
        self._spark = SparkDelegate(self.tbl_players)
        self.tbl_players.setItemDelegateForColumn(self.PLAYER_COLUMNS.index("평점"), self._spark)
        # 19개 열이라 전역 폰트(BASE_FONT_PX)로는 스크롤 없이 한눈에 안 들어온다.
        # 이 표만 폰트·여백을 줄인 기본 크기(TABLE_CELL_PX/TABLE_HEADER_PX)에서 시작한다 — 창이
        # 좁아지면 FitTableWidget._fit() 이 이보다 더 줄여가며 맞춘다.
        # QSS 에 font-size 를 박아두면 그려질 때 그 값이 항상 이기고
        # setFont() 로 준 크기는 QFontMetrics 측정에만 쓰여서, 축소해도
        # 화면엔 그대로 큰 글씨가 남아 잘림이 재발한다 — 그래서 폰트 크기는
        # QSS 가 아니라 setFont() 하나로만 관리한다.
        # 좌우 padding 은 13 → 7px. 왼쪽 메뉴(230px)가 생겨 표 폭이 줄었는데,
        # 19열 × 좌우 26px 이 여백으로만 나가 글자가 11px 까지 줄었다.
        self.tbl_players.setStyleSheet(
            f"QTableWidget::item {{ padding: 12px 7px; margin: 0px; }}"
            f"QHeaderView::section {{ padding: 8px 6px; }}")
        cell_font = QFont()
        cell_font.setPixelSize(T.TABLE_CELL_PX)
        self.tbl_players.setFont(cell_font)
        hdr = self.tbl_players.horizontalHeader()
        header_font = QFont()
        header_font.setPixelSize(T.TABLE_HEADER_PX)
        header_font.setBold(True)
        hdr.setFont(header_font)
        hdr.setMinimumSectionSize(0)
        self.tbl_players.set_base_font_px(T.TABLE_CELL_PX, T.TABLE_HEADER_PX)
        # Fixed — _render_players 에서 데이터가 채워진 뒤 _fit_columns_to_content
        # 가 "헤더 글자 폭·값 글자 폭 중 큰 쪽" 기준으로 직접 너비를 잡는다.
        # Interactive 로 두면 사용자가 드래그로 너비를 바꿀 수 있는데, 그러면
        # 창 크기 변경 때 자동으로 다시 맞추는 로직과 계속 충돌하니 아예
        # 사용자 조절은 막는다(Fixed 라도 setColumnWidth 호출로 코드에서
        # 너비를 바꾸는 건 그대로 된다).
        for c in range(len(self.PLAYER_COLUMNS)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        # 헤더 위에 마우스를 올리면 지표 계산 기준을 보여준다 — 공격력/수비력처럼
        # 오픈API에 없어 역산한 지표는 이름만으로는 기준이 안 보이기 때문.
        for c, name in enumerate(self.PLAYER_COLUMNS):
            help_text = self.PLAYER_COLUMN_HELP.get(name)
            if name in self.PLAYER_GROUPS[-1][1]:
                help_text = (f"{help_text} " if help_text else "") + self.PLAYER_CARD_TIP
            if help_text:
                item = self.tbl_players.horizontalHeaderItem(c)
                if item:
                    item.setToolTip(help_text)
        self.tbl_players.setIconSize(QSize(18, 18))
        self._grade_badges("_render_players")
        # "선수" 열(1번)에 spId 를 UserRole 로 붙여두고(_render_players)
        # 더블클릭하면 상대 스쿼드 화면과 같은 선수 카드 다이얼로그를 연다.
        self.tbl_players.itemActivated.connect(self._on_player_cell_double_clicked)
        self._apply_player_group()
        v.addWidget(self.tbl_players, 1)
        return w

    def _apply_content_max(self) -> None:
        self._content_box.set_max_width(config.CONTENT_MAX_W)

    def _saved_player_group(self) -> int:
        """저장된 선수 지표 묶음의 칩 번호 — 없거나 모르는 이름이면 첫 칩."""
        names = [n for n, _cols in self.PLAYER_GROUPS]
        try:
            saved = str(self._settings().value(self.PLAYER_GROUP_KEY, "") or "")
        except Exception:
            return 0
        return names.index(saved) if saved in names else 0

    def _apply_player_group(self) -> None:
        """고른 묶음의 열만 보인다(늘 보이는 열은 그대로). 숨기기만 — 값·정렬·색은 안 건드린다."""
        shown = set(self.PLAYER_GROUPS[self.seg_player_group.current()][1])
        grouped = {n for _g, cols in self.PLAYER_GROUPS for n in cols}
        for c, name in enumerate(self.PLAYER_COLUMNS):
            self.tbl_players.setColumnHidden(c, name in grouped and name not in shown)

    def _on_player_group(self, i: int) -> None:
        self._apply_player_group()
        try:
            s = self._settings()
            s.setValue(self.PLAYER_GROUP_KEY, self.PLAYER_GROUPS[i][0])
            s.sync()
        except Exception:
            pass
        if self.tbl_players.rowCount():
            self._fit_columns_to_content(self.tbl_players, extra=getattr(self, "_player_fit_extra", None))

    MATCH_FILTER_KINDS = (("승", T.GOOD), ("무", T.TEXT_DIM), ("패", T.LOSE))

    def _build_matches_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        row = QHBoxLayout()
        lb = QLabel("결과 필터")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        row.addWidget(lb)
        self._match_filter_btns: dict[str, QPushButton] = {}
        for kind, color in self.MATCH_FILTER_KINDS:
            btn = QPushButton(kind)
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setFixedWidth(48)
            # 태그 꼴(S1) — 꽉 칠한 좋음/나쁨 위 글자는 대비가 안 나온다. 켜짐 = 그 색 글자·10% 바탕·그 색 테두리·굵게,
            # 꺼짐 = 흐린 글자. 켜진 "무"(TEXT_DIM 글자)가 꺼진 칸과 갈리는 건 테두리·굵기·바탕이다
            btn.setStyleSheet(
                f"QPushButton {{ color: {T.TEXT_DIM}; border: 1px solid {T.BORDER};"
                f" border-radius: {T.RADIUS_CTRL}px; padding: 4px; }}"
                + tag_qss(color, "QPushButton:checked",
                          f"border-color: {color}; border-radius: {T.RADIUS_CTRL}px; padding: 4px; font-weight: bold; "))
            btn.clicked.connect(self._apply_match_filter)
            row.addWidget(btn)
            self._match_filter_btns[kind] = btn
        # 55 F2 — 상대 팀컬러로 거르기 · 57 K13 — 같은 찾기 칸이 닉네임도(닉네임이나 팀컬러에 글자가 들어 있는 줄만 · J6).
        # 콤보 목록은 조회된 상대 팀컬러(_team_colors)
        row.addSpacing(16)
        lb_c = QLabel("상대")
        lb_c.setStyleSheet(f"color: {T.TEXT_DIM};")
        row.addWidget(lb_c)
        self.ed_match_color = QLineEdit()
        self.ed_match_color.setPlaceholderText("닉네임·팀컬러 찾기")
        self.ed_match_color.setClearButtonEnabled(True)
        self.ed_match_color.setMaximumWidth(160)
        self.ed_match_color.textChanged.connect(lambda _t: self._on_match_search_changed())
        row.addWidget(self.ed_match_color)
        self.cb_match_color = NoScrollComboBox()
        self.cb_match_color.addItem(self.POSITION_COLOR_ALL)
        self.cb_match_color.setToolTip("상대의 지금 팀컬러(팀컬러를 조회한 상대만) 기준입니다. 그 경기 때 팀컬러가 아닐 수 있습니다")
        self.cb_match_color.currentIndexChanged.connect(lambda _i: self._apply_match_filter())
        row.addWidget(self.cb_match_color)
        row.addSpacing(16)
        # 57 K3 — 상대 정보(카드 셋째 줄). 표일 때는 1280 폭에 열 13개가 안 들어가 저절로 접었지만, 카드는 줄이 따로라
        # 폭 때문에 접을 일이 없다(65 M2 — 1280 에서 긴 글로 잰다 · test_match_list_opponent_columns_k3). 끄면 줄 높이가 준다
        self.chk_match_extra = QCheckBox("상대 정보")
        self.chk_match_extra.setChecked(True)
        self.chk_match_extra.setToolTip("팀컬러 · 구단가치 · 맞대결 · 상대 점수 줄")
        self.chk_match_extra.toggled.connect(lambda on: self.match_list.set_show_extra(on))
        row.addWidget(self.chk_match_extra)
        row.addSpacing(16)
        # 정렬(U1) — 표의 열 정렬 대신 콤보 하나. 고른 값은 settings.ini 에 남는다(없거나 모르는 값이면 최신순)
        lb_s = QLabel("정렬")
        lb_s.setStyleSheet(f"color: {T.TEXT_DIM};")
        row.addWidget(lb_s)
        self.cb_match_sort = NoScrollComboBox()
        for label, key in self.MATCH_SORTS:
            self.cb_match_sort.addItem(label, key)
        try:
            saved = str(self._settings().value("view/match_sort", "") or "")
        except Exception:
            saved = ""
        self.cb_match_sort.setCurrentIndex(max(0, self.cb_match_sort.findData(saved)))
        self.cb_match_sort.currentIndexChanged.connect(lambda _i: self._on_match_sort_changed())
        row.addWidget(self.cb_match_sort)
        row.addStretch(1)
        v.addLayout(row)

        self.match_list = MatchCardList(self.MATCH_CARD_TIPS)
        self._match_cards: list[MatchCard] = []   # 정렬 전(최신순) — 정렬을 바꿀 때 다시 만들지 않는다
        self.match_list.activated.connect(self._on_match_double_clicked)
        self._add_profile_action(self.match_list, lambda: getattr(self.match_list.current(), "opponent", ""))
        self._add_match_note_actions()
        v.addWidget(self.match_list, 1)
        return w

    MATCH_SORTS = (("최신순", "recent"), ("점수 차", "diff"), ("평점", "rating"))

    def _on_match_sort_changed(self) -> None:
        try:
            s = self._settings()
            s.setValue("view/match_sort", self.cb_match_sort.currentData())
            s.sync()
        except Exception:
            pass   # 설정 파일 하나 때문에 정렬이 안 바뀌면 안 된다
        self._show_match_cards()

    def _sorted_match_cards(self) -> list[MatchCard]:
        """최신순(넥슨 순서) → 고른 정렬. 같은 값이면 최신이 앞(정렬은 안정적)."""
        key = self.cb_match_sort.currentData()
        cards = list(self._match_cards)
        if key == "diff":
            cards.sort(key=lambda c: -c.goal_diff)
        elif key == "rating":
            cards.sort(key=lambda c: -c.rating)
        return cards

    def _show_match_cards(self) -> None:
        self.match_list.set_rows(self._sorted_match_cards())

    @staticmethod
    def _set_header_help(table: QTableWidget, columns: list[str], help_: dict[str, str]) -> None:
        for c, name in enumerate(columns):
            item = table.horizontalHeaderItem(c)
            if item and name in help_:
                item.setToolTip(help_[name])

    def _add_profile_action(self, view: QWidget, nick_of) -> None:
        """57 K13 — 줄 오른쪽 클릭 [넥슨에서 보기]. 메뉴는 Qt 가 띄운다(ActionsContextMenu — 모달 exec 를 부르지 않는다 PyQt 6).
        여는 것은 사용자 브라우저라 앱의 넥슨 요청이 아니다(웹 데이터 스위치 밖). nick_of() → 고른 줄의 닉네임(표·카드 목록 공용)."""
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        act = QAction("넥슨 데이터센터에서 보기", view)
        act.triggered.connect(lambda _=False, f=nick_of: self._open_profile(f()))
        view.addAction(act)

    def _add_match_note_actions(self) -> None:
        """경기 카드 오른쪽 클릭 — 끊김·연습 표시 · 떼기 · 한 줄 메모(109 U2·L2). 메뉴는 Qt 가 띄운다(위 _add_profile_action 과 같다)."""
        def cur_id() -> str:
            return getattr(self.match_list.current(), "match_id", "")

        self.match_note_actions: dict[str, QAction] = {}
        for code, text in config.MATCH_MARKS:
            act = QAction(f"{text}으로 표시", self.match_list)
            act.triggered.connect(lambda _=False, c=code: self._set_match_mark(cur_id(), c))
            self.match_list.addAction(act)
            self.match_note_actions[code] = act
        act = QAction("표시 떼기", self.match_list)
        act.triggered.connect(lambda _=False: self._set_match_mark(cur_id(), None))
        self.match_list.addAction(act)
        self.match_note_actions["clear"] = act
        act = QAction("메모 쓰기…", self.match_list)
        act.triggered.connect(lambda _=False: self._ask_match_memo(cur_id()))
        self.match_list.addAction(act)
        self.match_note_actions["memo"] = act

    def _ask_match_memo(self, match_id: str) -> None:
        if not match_id:
            return
        dlg = NoteDialog(self, "경기 메모", self._notes.memos.get(match_id, ""))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._set_match_memo(match_id, dlg.memo())

    def _ask_opp_note(self) -> None:
        """상대 전적에서 고른 상대의 메모·태그(109 F1) — 상대 ouid 를 모르면(저장된 경기 상세가 없다) 열지 않는다."""
        ouid = self._opp_ouid_of(self._opp_row_nick())
        if not ouid:
            return
        memo, tags = self._notes.opp.get(ouid, ("", ()))
        dlg = NoteDialog(self, "상대 메모·태그", memo, tags=tags, with_tags=True)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._set_opp_note(ouid, dlg.memo(), dlg.tags())

    def _refresh_opp_note_button(self) -> None:
        """상대 메모 단추 — 구단주 묶음에서 줄을 골랐고 그 닉네임의 상대 ouid 를 찾을 때만 켠다(J4 · 못 찾으면 흐림)."""
        nick = self._opp_row_nick()
        self.btn_opp_note.setEnabled(bool(nick) and bool(self._opp_ouid_of(nick)))

    @staticmethod
    def _table_nick(table: QTableWidget, col: int) -> str:
        item = table.item(table.currentRow(), col) if table.currentRow() >= 0 else None
        return item.text() if item else ""

    def _open_profile(self, nick: str) -> None:
        nick = (nick or "").strip()
        if nick and nick != "-":
            QDesktopServices.openUrl(QUrl(ranker.RANK_PAGE_URL.format(nick=quote(nick))))

    def _on_match_search_changed(self) -> None:
        self._refresh_match_color_options()
        self._apply_match_filter()

    def _apply_match_filter(self) -> None:
        """체크한 결과만 남긴다 — 카드는 그대로 두고 모델의 보이는 줄만 거른다(필터를 풀면 바로 되돌아온다).
        찾기 칸(57 K13)은 상대 닉네임이나 그 상대의 팀컬러에 글자가 들어 있는 줄만 — 팀컬러를 찾던 사용자의 줄은 그대로 남는다."""
        active = {k for k, b in self._match_filter_btns.items() if b.isChecked()}
        color = self.cb_match_color.currentText()
        color = "" if color == self.POSITION_COLOR_ALL else color
        needle = self.ed_match_color.text().strip().lower()
        colors = self._team_colors

        def keep(c: MatchCard) -> bool:
            kind = next((k for k, _ in self.MATCH_FILTER_KINDS if k in c.result), None)
            if kind is not None and kind not in active:
                return False
            if color and colors.get(c.opponent) != color:
                return False
            return not needle or needle in c.opponent.lower() or needle in (colors.get(c.opponent) or "").lower()
        self.match_list.set_filter(keep)

    def _refresh_match_color_options(self) -> None:
        """경기 목록의 상대 팀컬러 콤보 — 고른 색이 새 목록에도 있으면 유지(_refresh_color_combo)."""
        before = self.cb_match_color.currentText()
        self._refresh_color_combo(self.cb_match_color, self.ed_match_color)
        if self.cb_match_color.currentText() != before:
            self._apply_match_filter()

    def _build_opponents_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        row = QHBoxLayout()
        lb = QLabel("상대 검색")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.ed_opponent_filter = QLineEdit()
        self.ed_opponent_filter.setPlaceholderText("이름 일부만 입력해도 찾습니다")
        self.ed_opponent_filter.setFixedWidth(240)   # 옆에 묶음·정렬 콤보가 붙어 늘어나지 않으면 안내 글이 잘린다(실화면)
        self.ed_opponent_filter.textChanged.connect(self._apply_opponent_filter)
        row.addWidget(lb)
        row.addWidget(self.ed_opponent_filter)
        row.addSpacing(12)
        row.addWidget(self._dim_label("묶음"))
        self.cb_opp_group = NoScrollComboBox()
        for key, text in self.OPP_GROUPS:
            self.cb_opp_group.addItem(text, key)
        self.cb_opp_group.setToolTip("상대 팀컬러는 그 상대의 지금 팀컬러입니다(조회한 상대만). 그 경기 때 팀컬러가 아닐 수 있습니다")
        self.cb_opp_group.currentIndexChanged.connect(lambda *_: self._invalidate("opponents"))
        row.addWidget(self.cb_opp_group)
        row.addSpacing(12)
        row.addWidget(self._dim_label("정렬"))
        self.cb_opp_sort = NoScrollComboBox()
        self.cb_opp_sort.currentIndexChanged.connect(lambda *_: self._show_opp_rows())
        row.addWidget(self.cb_opp_sort)
        row.addSpacing(12)
        self.btn_opp_note = QPushButton("상대 메모·태그")
        self.btn_opp_note.setToolTip("고른 상대에게 한 줄 메모와 태그를 답니다. 이 PC 에만 저장됩니다.")
        self.btn_opp_note.setEnabled(False)
        self.btn_opp_note.clicked.connect(self._ask_opp_note)
        row.addWidget(self.btn_opp_note)
        row.addStretch(1)
        v.addLayout(row)
        v.addLayout(self._build_opp_filter_row())

        # 승률 카드(매치업 꼴) — 필터에 걸린 경기 전체(줄의 "(±차)" 기준과 같은 값)
        top = QHBoxLayout()
        self.card_opp_rate = StatCard("승률 · 필터에 걸린 경기")
        self.card_opp_rate.setToolTip(win_rate_note(False))
        self.opp_rate_bar = WdlBar()
        self.card_opp_rate.layout().insertWidget(3, self.opp_rate_bar)
        self.card_opp_rate.setMinimumWidth(260)
        top.addWidget(self.card_opp_rate)
        # 88 F4 라이벌 — 저장 전체에서 가장 많이 만난 상대(필터·시즌과 무관 · 제목에 범위) · RIVAL_MIN_GAMES 밑이면 숨김
        self.card_rival = StatCard("라이벌 · 저장 전체")
        self.card_rival.sub.setTextFormat(Qt.TextFormat.RichText)
        self.card_rival.sub.setWordWrap(True)
        self.card_rival.setMinimumWidth(260)
        self.card_rival.hide()
        top.addWidget(self.card_rival)
        # 범위 글은 카드 옆 — 위 줄(찾기·묶음·정렬)에 두면 1280 폭에서 찾기 칸이 눌려 안내 글이 "…" 로 잘렸다(실화면)
        self.lb_opponent_note = self._note_label()
        self.lb_opponent_note.hide()   # 필터가 걸렸을 때만(_render_opponents)
        top.addWidget(self.lb_opponent_note, 1, Qt.AlignmentFlag.AlignBottom)
        top.addStretch(0)   # 글이 숨어도 카드가 늘어나지 않게
        v.addLayout(top)

        self.opp_list = RateRowList(tips={
            "rate": win_rate_note(False),
            "diff": ("이 줄 승률 − 필터에 걸린 경기 전체 승률(%p). "
                     f"{core.MIN_COND}판 미만이면 비웁니다. 몇 판짜리 큰 차이가 가장 눈에 띄지 않게 하려는 것입니다.")})
        self.opp_list.activated.connect(self._on_opponent_double_clicked)
        self._add_profile_action(self.opp_list, self._opp_row_nick)
        act = QAction("메모·태그 쓰기…", self.opp_list)
        act.triggered.connect(lambda _=False: self._ask_opp_note())
        self.opp_list.addAction(act)
        self.opp_list.selectionModel().currentChanged.connect(lambda *_: self._refresh_opp_note_button())
        self._opp_rows: list[RateRow] = []
        self._opp_picked_details: list[dict] = []
        v.addWidget(self.opp_list, 1)
        return w

    # 상대 전적 묶음(65 M4) — 구단주 줄만 더블클릭(그 상대와의 최근 경기)·프로필 메뉴가 있다. 내 팀컬러 조합별은 58(3판 S1)
    OPP_GROUPS = (("owner", "구단주"), ("formation", "상대 포메이션"), ("color", "상대 팀컬러"))

    @staticmethod
    def _dim_label(text: str) -> QLabel:
        lb = QLabel(text)
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        return lb

    def _opp_row_nick(self) -> str:
        row = self.opp_list.current()
        return row.key if row is not None and self.cb_opp_group.currentData() == "owner" else ""

    OPP_FILTER_ALL = "전체"
    OPP_FILTER_CUSTOM = "직접 지정"
    OPP_VALUE_UNKNOWN = "모름"

    def _build_opp_filter_row(self) -> QHBoxLayout:
        """57 K1 매치업 필터 — 경기 수(최근 N) · 표본(상대마다 판수) · 내 포메이션 · 상대 구단가치(지금 값의 분위 칸 — U3).
        값은 저장하지 않는다(검색마다 처음으로 — 계획 K1). 바꾸면 _invalidate("opponents")(PyQt 7)."""
        row = QHBoxLayout()

        def dim(text: str) -> QLabel:
            lb = QLabel(text)
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            return lb

        redraw = lambda *_: self._invalidate("opponents")  # noqa: E731
        row.addWidget(dim("경기 수"))
        self.cb_opp_games = NoScrollComboBox()
        self.cb_opp_games.addItem(self.OPP_FILTER_ALL, None)
        for n in config.K1_GAME_COUNTS:
            self.cb_opp_games.addItem(f"최근 {n}", n)
        self.cb_opp_games.addItem(self.OPP_FILTER_CUSTOM, -1)
        self.cb_opp_games.currentIndexChanged.connect(self._on_opp_games_changed)
        row.addWidget(self.cb_opp_games)
        self.sp_opp_games = NoScrollSpinBox()
        self.sp_opp_games.setRange(1, config.K1_CUSTOM_MAX)
        self.sp_opp_games.setValue(config.K1_GAME_COUNTS[0])
        self.sp_opp_games.setFixedWidth(64)
        self.sp_opp_games.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.sp_opp_games.setVisible(False)
        self.sp_opp_games.valueChanged.connect(redraw)
        row.addWidget(self.sp_opp_games)
        row.addSpacing(12)
        self.chk_opp_min = QCheckBox("표본")
        self.chk_opp_min.toggled.connect(lambda on: (self.cb_opp_min.setEnabled(on), redraw()))
        row.addWidget(self.chk_opp_min)
        self.cb_opp_min = NoScrollComboBox()
        for n in config.K1_SAMPLE_MINS:
            self.cb_opp_min.addItem(f"{n}판", n)
        self.cb_opp_min.setCurrentIndex(min(1, self.cb_opp_min.count() - 1))
        self.cb_opp_min.setEnabled(False)
        self.cb_opp_min.currentIndexChanged.connect(redraw)
        row.addWidget(self.cb_opp_min)
        row.addWidget(dim("미만 빼기"))
        row.addSpacing(12)
        row.addWidget(dim("내 포메이션"))
        self.cb_opp_form = NoScrollComboBox()
        self.cb_opp_form.addItem(self.OPP_FILTER_ALL, None)
        self.cb_opp_form.currentIndexChanged.connect(redraw)
        row.addWidget(self.cb_opp_form)
        row.addSpacing(12)
        self.lb_opp_value = dim("상대 구단가치")
        row.addWidget(self.lb_opp_value)
        self.cb_opp_value = NoScrollComboBox()
        self.cb_opp_value.addItem(self.OPP_FILTER_ALL, None)
        self.cb_opp_value.setToolTip("상대의 지금 구단가치입니다(팀컬러를 조회한 상대만). 칸은 마지막 랭킹 스냅숏의 분위 · "
                                     "'모름' = 1만 위 밖이거나 아직 조회하지 않은 상대")
        self.cb_opp_value.currentIndexChanged.connect(redraw)
        row.addWidget(self.cb_opp_value)
        row.addStretch(1)
        return row

    def _reset_opp_filter(self) -> None:
        for w in (self.cb_opp_games, self.cb_opp_form, self.cb_opp_value, self.chk_opp_min, self.cb_opp_group):
            w.blockSignals(True)
        self.cb_opp_group.setCurrentIndex(0)
        self.cb_opp_games.setCurrentIndex(0)
        self.sp_opp_games.setVisible(False)
        self.cb_opp_form.setCurrentIndex(0)
        self.cb_opp_value.setCurrentIndex(0)
        self.chk_opp_min.setChecked(False)
        self.cb_opp_min.setEnabled(False)
        for w in (self.cb_opp_games, self.cb_opp_form, self.cb_opp_value, self.chk_opp_min, self.cb_opp_group):
            w.blockSignals(False)

    def _on_opp_games_changed(self, _i: int) -> None:
        self.sp_opp_games.setVisible(self.cb_opp_games.currentData() == -1)
        self._invalidate("opponents")

    def _opp_game_count(self) -> int | None:
        n = self.cb_opp_games.currentData()
        return self.sp_opp_games.value() if n == -1 else n

    def _match_formations(self) -> dict[str, str]:
        """시즌 범위 경기마다 내 포메이션 — 범위·계정이 같으면 다시 안 센다(⑦ 화면 스레드 50ms)."""
        key = (self._ouid, len(self._details), self._details[0].get("matchId") if self._details else None,
               core.filter_version())     # 109 J6
        if getattr(self, "_formation_cache", (None, None))[0] != key:
            self._formation_cache = (key, core.match_formations(self._details, self._ouid or ""))
        return self._formation_cache[1]

    @staticmethod
    def _refill_combo(cb: NoScrollComboBox, items: list[tuple[str, object]]) -> None:
        """맨 앞 '전체'는 그대로 두고 나머지를 갈아 끼운다 — 고른 값(data)이 새 목록에도 있으면 유지, 없으면 '전체'."""
        keep = cb.currentData()
        cb.blockSignals(True)
        while cb.count() > 1:
            cb.removeItem(1)
        for text, data in items:
            cb.addItem(text, data)
        i = cb.findData(keep) if keep is not None else 0
        cb.setCurrentIndex(i if i >= 0 else 0)
        cb.blockSignals(False)

    def _opp_value_bins(self) -> list:
        res = self._rank_read(core.value_bins)
        return res.bins if res is not None else []

    def _apply_opponent_filter(self) -> None:
        """찾기 칸 — 줄 이름(닉네임 · 포메이션 · 팀컬러)에 글자가 들어 있는 줄만. 모델 안 목록에서 거른다(65 대응표)."""
        needle = self.ed_opponent_filter.text().strip().lower()
        self.opp_list.set_filter((lambda r: needle in r.label.lower()) if needle else None)

    POSITION_COLOR_ALL = "전체"
    POSITION_COLOR_NONE = "팀컬러를 고르세요"
    POSITION_HINT_EMPTY = ""   # 78 ① — 쓰는 법 안내는 지웠다(팀컬러를 안 골랐을 때 글 없이 빈 칸)
    POSITION_NEED_COLORS = "[상대 팀컬러]에서 상대 팀컬러를 먼저 불러와야 목록이 채워집니다."

    def _build_position_opp_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        row = QHBoxLayout()
        lb = QLabel("팀컬러")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        # 팀컬러가 수십 개라 — 입력하면 목록이 걸러진다(고른 것은 걸러도 남는다). 찾기 칸은 펼친 격자 안에
        self.ed_position_color = QLineEdit()
        self.ed_position_color.setPlaceholderText("팀컬러 찾기")
        self.ed_position_color.setClearButtonEnabled(True)
        self.ed_position_color.textChanged.connect(lambda _t: self._refresh_position_color_options())
        self.cb_position_color = self._color_grid_combo(self.ed_position_color)
        self.cb_position_color.addItem(self.POSITION_COLOR_NONE)   # 열었을 때는 빈 축구장 — 팀컬러를 골라야 그린다
        self.cb_position_color.addItem(self.POSITION_COLOR_ALL)
        self.cb_position_color.currentIndexChanged.connect(
            self._on_position_color_changed)
        row.addWidget(lb)
        row.addWidget(self.cb_position_color)
        row.addStretch(1)
        v.addLayout(row)

        # 포메이션 칩 — 고른 팀컬러 상대가 많이 쓴 순서로 최대 POSITION_OPP_FORMATIONS 개(하나를 고르면 그 11자리만 그린다)
        self._posopp_formation: str | None = None
        self.row_position_forms = QHBoxLayout()
        v.addLayout(self.row_position_forms)
        self.lb_position_hint = self._note_label()
        self.lb_position_hint.hide()
        v.addWidget(self.lb_position_hint)

        # 축구장 — 고른 포메이션의 11자리마다 그 자리에서 가장 많이 만난 상대 카드(칩에 만난 횟수·비율). _render_position_opponents 가 갈아 끼운다
        self.box_position_pitch = QVBoxLayout()
        v.addLayout(self.box_position_pitch, 1)

        self.tbl_position_opp = self._make_table(self.POSITION_OPP_COLUMNS, icons={1: "season"})
        # 이 표는 순서 자체가 정보다(공격→미들→수비→GK, 줄별 색상) — 헤더
        # 클릭 정렬을 허용하면 그 순서·색상 의미가 깨지니 꺼 둔다.
        self.tbl_position_opp.setSortingEnabled(False)
        self.tbl_position_opp.itemActivated.connect(self._on_player_cell_double_clicked)
        self.tbl_position_opp.setMinimumHeight(260)
        self.fold_position_opp = Collapsible("표로 보기", self.tbl_position_opp)
        v.addWidget(self.fold_position_opp)
        return w

    def _color_grid_combo(self, search: QLineEdit) -> GridPickCombo:
        """팀컬러 고르기(81) — 펼치면 창 안 격자 · 그림은 펼칠 때 받는다(줄 목록과 같은 길 — 이미 붙은 것은 안 받는다)."""
        cb = GridPickCombo(search)
        cb.setMinimumWidth(160)
        cb.icon_of = self._emblem_icon
        cb.needIcons.connect(lambda c=cb: self._start_list_icons(c.picker))
        return cb

    def _refresh_position_color_options(self) -> None:
        """알려진 팀컬러 목록(self._team_colors 값)으로 필터 콤보를 다시 채운다.

        팀컬러가 새로 조회될 때마다(_render_teamcolor_tabs)와 찾기 칸을 고칠 때 불린다. 사용자가
        고른 색이 새 목록에도 있으면 선택을 유지하고(찾기 칸에 안 맞아도 남긴다), 없어졌으면 [축구장]은
        "— 팀컬러를 고르세요 —"(빈 화면)로, [카드별]은 '전체'로 되돌린다 — 표를 다시 그릴 때마다 필터가
        조용히 풀리면 안 되니까.
        [카드별](2.4.1 N7)의 콤보도 같이 — 고른 값은 탭마다 따로.
        """
        self._refresh_color_combo(self.cb_position_color, self.ed_position_color, self.POSITION_COLOR_NONE)
        if hasattr(self, "cb_oppcard_color"):
            self._refresh_color_combo(self.cb_oppcard_color, self.ed_oppcard_color)

    def _refresh_color_combo(self, cb: NoScrollComboBox, ed: QLineEdit, placeholder: str | None = None) -> None:
        """placeholder: 맨 앞 "고르세요" 항목 — 있으면 기본이 그것이고(고른 색이 사라져도 거기로) "전체"는 그 다음."""
        current = cb.currentText()
        colors = sorted({c for c in self._team_colors.values() if c})
        needle = ed.text().strip().lower()
        shown = [c for c in colors if needle in c.lower() or c == current]
        cb.blockSignals(True)
        cb.clear()
        if placeholder:
            cb.addItem(placeholder)
        cb.addItem(self.POSITION_COLOR_ALL)
        cb.addItems(shown)
        keep = current if current in colors or current == self.POSITION_COLOR_ALL else (placeholder or self.POSITION_COLOR_ALL)
        cb.setCurrentText(keep)
        cb.blockSignals(False)
        if isinstance(cb, GridPickCombo):   # 경기 목록 콤보는 보통 콤보다 — 그쪽 입력칸은 경기 찾기를 겸해 펼침 안으로 못 옮긴다
            cb.sync_popup()

    def _on_position_color_changed(self, _index: int) -> None:
        self._posopp_formation = None   # 팀컬러가 바뀌면 그 팀컬러에서 가장 많이 쓴 포메이션부터
        _, details = self._teamcolor_scope()
        self._render_position_opponents(details)

    def _on_position_formation_clicked(self, formation: str) -> None:
        self._posopp_formation = formation
        _, details = self._teamcolor_scope()
        self._render_position_opponents(details)

    COMPARE_ROWS = [
        # (라벨, Stats 속성, 표시 포맷, 값이 클수록 좋음인지)
        ("승률", "win_rate", "{:.1f}%", True),
        ("평균 득점", "avg_goals_for", "{:.2f}", True),
        ("평균 실점", "avg_goals_against", "{:.2f}", False),
        ("평균 점유율", "avg_possession", "{:.1f}%", True),
        ("평균 평점", "avg_rating", "{:.2f}", True),
    ]
    # 경기 상세에서 나오는 줄 — (라벨, team_profile 축 이름, 포맷, 클수록 좋음). 축이 없으면 그 줄을 뺀다
    COMPARE_PROFILE_ROWS = [
        ("경기당 슛", "슈팅", "{:.1f}", True),
        ("유효슛 비율", "유효슈팅률", "{:.1f}%", True),
        ("패스 성공률", "패스 성공률", "{:.1f}%", True),
        ("태클 성공률", "태클 성공률", "{:.1f}%", True),
    ]

    COMPARE_SHOTMAP_MIN = (380, 330)
    COMPARE_LINE_COLUMNS = ["자리", "구단주", "선수", "경기"] + [name for name, _ in core.RANKER_METRICS]
    COMPARE_LINE_NAME = {"FW": "공격", "MF": "미드필더", "DF": "수비", "GK": "골키퍼"}

    @staticmethod
    def _details_of(details: list[dict], matches: list) -> list[dict]:
        """그 경기들의 상세만(순서는 details 그대로 — 최신순)."""
        ids = {m.match_id for m in matches}
        return [d for d in details if d.get("matchId") in ids]

    def _key_players_html(self, nick: str, details: list[dict], ouid: str) -> str:
        kp = core.key_players(details, ouid, name_of=lambda i: self._names.get(i, str(i)),
                              pos_name=lambda p: self._positions.get(p, str(p)))
        esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731 — 닉네임·선수명에 < 가 올 수 있다
        goal = " · ".join(f"{esc(p.name)} {p.goal}골" for p in kp.by_goal) or "-"
        rating = " · ".join(f"{esc(p.name)} {p.rating:.2f}" for p in kp.by_rating) or "-"
        return (f"<b>{esc(nick)}</b> 키플레이어<br>득점 상위: {goal}<br>"
                f"평점 상위({kp.min_games}경기 이상): {rating}")

    def _build_compare_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        row = QHBoxLayout()
        lb = QLabel("상대 닉네임")
        lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.ed_compare_nick = QLineEdit()
        self.ed_compare_nick.setPlaceholderText("비교할 구단주명")
        self.ed_compare_nick.setMaximumWidth(220)
        self.ed_compare_nick.returnPressed.connect(self._on_compare_search)
        # 76 — 옛 "최근 [30] 경기" 칸은 뺐다. 범위는 위쪽 바(시즌 + 빠른 범위)를 두 사람에게 똑같이 건다(Q1)
        self.btn_compare = QPushButton("비교")
        self.btn_compare.setObjectName("primary")
        self.btn_compare.clicked.connect(self._on_compare_search)
        self.lb_compare_status = QLabel("")
        self.lb_compare_status.setStyleSheet(f"color: {T.TEXT_DIM};")

        row.addWidget(lb)
        row.addWidget(self.ed_compare_nick)
        row.addSpacing(8)
        row.addWidget(self.btn_compare)
        row.addSpacing(8)
        row.addWidget(self.lb_compare_status)
        row.addStretch(1)
        v.addLayout(row)

        # 탭 셋(50단계 D1) — [지표·스쿼드](지금까지 화면 + 차이 요약) · [슛·골 흐름] · [자리별]
        self.pt_compare = PageTabs()
        v.addWidget(self.pt_compare, 1)
        # 비교하기 전엔 숨긴다(78 ③c — 빈 카드·빈 표·빈 스쿼드 상자 셋만 보였다) · 처음 그릴 때 _render_compare 가 연다
        self.pt_compare.setVisible(False)
        v.addStretch(0)
        page_main = QWidget()
        pv = QVBoxLayout(page_main)
        pv.setContentsMargins(0, 0, 0, 0)
        # 머리 숫자 카드(67 R11 · P5) — COMPARE_ROWS 앞 넷 · 큰 숫자 = 나 · 보조 = 상대 · ▲▼ = 나 − 상대
        cards = QHBoxLayout()
        self.compare_cards = {}
        for label, _attr, _fmt, _better in self.COMPARE_ROWS[:4]:
            self.compare_cards[label] = StatCard(label)
            cards.addWidget(self.compare_cards[label], 1)
        pv.addLayout(cards)
        self.lb_compare_summary = QLabel("")
        self.lb_compare_summary.setWordWrap(True)
        self.lb_compare_summary.setTextFormat(Qt.TextFormat.RichText)
        self.lb_compare_summary.setStyleSheet(f"color: {T.TEXT_DIM};")
        pv.addWidget(self.lb_compare_summary)

        # 지표 카드(접었다 폄) — 지표 표 + 키플레이어(양쪽 골·평점 상위)
        metrics = QWidget()
        mv = QVBoxLayout(metrics)
        mv.setContentsMargins(0, 0, 0, 0)
        self.tbl_compare = self._make_table(["지표", "내 계정", "상대 계정"])
        self.tbl_compare.setSortingEnabled(False)  # 지표 순서 자체가 정보라 정렬 고정
        mv.addWidget(self.tbl_compare)
        keys = QHBoxLayout()
        self.lb_compare_keys = (QLabel(""), QLabel(""))
        for lb in self.lb_compare_keys:
            lb.setWordWrap(True)
            lb.setTextFormat(Qt.TextFormat.RichText)
            lb.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            keys.addWidget(lb, 1)
        mv.addLayout(keys)
        self.fold_compare_metrics = Collapsible("지표 · 키플레이어", metrics, opened=True)
        pv.addWidget(self.fold_compare_metrics)

        # 각 구단주가 가장 최근 경기에 낸 스쿼드를 나란히 — 축구장 v2 는 폭에 맞춰 칩을 줄여서
        # 1280×720 창에도 가로 스크롤 없이 둘이 들어간다(test_compare_two_pitches_fit_min_window).
        squad_row = QHBoxLayout()
        self.box_compare_my_squad = QVBoxLayout()
        gb_my = QGroupBox("내 스쿼드 (최근 경기)")
        gb_my.setLayout(self.box_compare_my_squad)
        self.box_compare_opp_squad = QVBoxLayout()
        gb_opp = QGroupBox("상대 스쿼드 (최근 경기)")
        gb_opp.setLayout(self.box_compare_opp_squad)
        squad_row.addWidget(gb_my, 1)
        squad_row.addWidget(gb_opp, 1)
        pv.addLayout(squad_row, 1)
        # 저장 전술(110 ④) — 상자 안은 다시 그릴 때마다 지워져(_clear) 아래 한 줄에 둔다
        tactic_row = QHBoxLayout()
        tactic_row.addStretch(1)
        self.btn_compare_tactic = QPushButton("상대 저장 전술 보기")
        self.btn_compare_tactic.setStyleSheet(T.OUTLINE_BUTTON_QSS)
        self.btn_compare_tactic.clicked.connect(self._on_compare_tactic)
        tactic_row.addWidget(self.btn_compare_tactic)
        pv.addLayout(tactic_row)
        self.pt_compare.add_tab("지표·스쿼드", page_main)

        # [슛·골 흐름] — 두 사람의 슛 지도와 골 흐름을 좌우로. 폭이 모자라 둘이 들어가도록 슛 지도를 작게 둔다
        page_shot, sv = self._tactics_scroll()
        self.lb_compare_shot_note = QLabel("")
        self.lb_compare_shot_note.setWordWrap(True)
        self.lb_compare_shot_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        sv.addWidget(self.lb_compare_shot_note)
        shot_row = QHBoxLayout()
        self.gb_compare_shot = []
        self.lb_compare_shot_sum, self.shotmap_compare, self.box_compare_flow = [], [], []
        for _ in range(2):
            gb = QGroupBox("")
            gv = QVBoxLayout(gb)
            lb = QLabel("")
            lb.setWordWrap(True)
            lb.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            gv.addWidget(lb)
            sm = ShotMapWidget(self.COMPARE_SHOTMAP_MIN)
            gv.addWidget(sm)
            flow = QVBoxLayout()
            flow.setSpacing(4)
            gv.addLayout(flow)
            self.gb_compare_shot.append(gb)
            self.lb_compare_shot_sum.append(lb)
            self.shotmap_compare.append(sm)
            self.box_compare_flow.append(flow)
            shot_row.addWidget(gb, 1)
        sv.addLayout(shot_row)
        sv.addStretch(1)
        self.pt_compare.add_tab("슛·골 흐름", page_shot)

        # [자리별] — 줄(공격·미드·수비·GK)마다 가장 많이 세운 카드끼리 경기당 값
        page_line = QWidget()
        lv = QVBoxLayout(page_line)
        lv.setContentsMargins(0, 0, 0, 0)
        self.lb_compare_line_note = QLabel("")
        self.lb_compare_line_note.setWordWrap(True)
        self.lb_compare_line_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        lv.addWidget(self.lb_compare_line_note)
        self.tbl_compare_lines = self._make_table(self.COMPARE_LINE_COLUMNS)
        self.tbl_compare_lines.setSortingEnabled(False)   # 줄 순서(공격→GK)와 나·상대 짝이 정보다
        lv.addWidget(self.tbl_compare_lines, 1)
        self.pt_compare.add_tab("자리별", page_line)
        return w

    def _on_compare_search(self) -> None:
        if not self._ouid:
            QMessageBox.information(self, "구단주 비교", "먼저 내 계정을 검색해주세요.")
            return
        nick = self.ed_compare_nick.text().strip()
        if not nick:
            return
        if self._compare_loader and self._compare_loader.isRunning():
            return
        self._start_compare(nick)

    def compare_busy(self) -> bool:
        return bool(self._compare_loader and self._compare_loader.isRunning())

    def open_compare_for(self, nick: str, ouid: str | None) -> bool:
        """110 R1 줄 · R3 경기 상세 단추 — 구단주 비교 탭으로 가서 그 사람으로 연다. 모달 없이 못 열면 False(내 계정이 없다 · 비교를 받는 중).
        ouid 를 알면 닉네임으로 ouid 를 묻지 않는다(MatchLoader known_ouid). 모르면 지금 길 그대로(닉네임 → get_ouid 한 번)."""
        if not self._ouid or not nick or self.compare_busy():
            return False
        self.ed_compare_nick.setText(nick)
        self._go_page("구단주 비교")
        self._start_compare(nick, ouid)
        return True

    def _start_compare(self, nick: str, ouid: str | None = None) -> None:
        if self._held_by_clearing(MatchLoader):
            self.lb_compare_status.setText(CLEARING_WAIT_MSG)
            return
        self.btn_compare.setEnabled(False)
        self.lb_compare_status.setText(f"'{nick}' 조회 중…")
        # 내 계정과 같은 방식(MatchLoader) 재사용 — 이미 DB 캐시·중복 방지가 있어
        # 같은 상대를 다시 비교하면 거의 즉시 끝난다.
        self._yield_trades()
        self._compare_last = None   # 다른 상대 — 바를 바꿔도 옛 상대를 다시 그리지 않게
        self._refresh_compare_tactic()
        self._compare_loader = MatchLoader(self._api, nick, config.DEFAULT_MATCH_TYPE, emit_partial=True, known_ouid=ouid)
        self._compare_loader.progress.connect(
            lambda done, total, msg, n=nick: self.lb_compare_status.setText(f"'{n}' {msg}"))
        self._compare_loader.partial.connect(
            lambda ms, ds, ouid, n=nick: self._on_compare_partial(n, ms, ds, ouid))
        self._compare_loader.finished.connect(self.start_trades)  # 끝나면 거래 받기를 잇는다
        self._compare_loader.finished.connect(self.start_visible_api_loader)
        self._compare_loader.finished_ok.connect(self._on_compare_loaded)
        self._compare_loader.failed.connect(self._on_compare_failed)
        self._compare_loader.key_invalid.connect(self._on_compare_key_invalid)
        self._compare_loader.quota_hit.connect(self._on_compare_key_invalid)  # 키를 바꾸는 게 답이라 같은 길
        self._compare_loader.start()

    def _on_compare_loaded(self, matches: list, details: list, ouid: str,
                           basic: dict, names: dict, positions: dict,
                           new: int, got: int, rank, grade_name: str,
                           is_champion: bool, badge_path: str,
                           seasons: dict) -> None:
        self.btn_compare.setEnabled(True)
        nick = basic.get("nickname") or self.ed_compare_nick.text().strip()
        if not matches:
            self._compare_last = None
            self.lb_compare_status.setText(f"{nick}: 감독모드 기록이 없습니다.")
            return
        self._compare_last = (nick, matches, ouid, details, "")
        self._rerender_compare()
        self._refresh_compare_tactic(basic.get("nickname") or "")

    def _on_compare_partial(self, nick: str, matches: list, details: list, ouid: str) -> None:
        """U14 — 처음 보는 상대를 받는 동안 받은 만큼(최신부터) 먼저 그린다. 끝나면 _on_compare_loaded 가 덮는다."""
        if not matches:
            return
        self._compare_last = (nick, matches, ouid, details, "receiving")
        self._rerender_compare()

    def _compare_window(self, matches: list[MatchSummary]) -> list[MatchSummary]:
        """위쪽 바 범위를 상대 목록에 — 내 쪽 _slice()와 같은 규칙(시즌 → 빠른 범위). 최신순으로 받는다."""
        selected = self.cb_season.currentData()
        if selected is not None:
            matches = [m for m in matches if self._match_in_season(m, selected)]
        return core.window_of(matches, *self._range_spec())

    def _range_start(self):
        """고른 시즌의 시작 시각(KST) — 전체면 None. ⚠(기록이 그보다 늦게 시작) 판정용.
        DataSeason 이면 None — 저장된 첫 경기가 곧 시작이라 판정할 것이 없다."""
        selected = self.cb_season.currentData()
        if selected is None or isinstance(selected, sn.DataSeason):
            return None
        if selected == self.ONGOING:
            return self._season_map().ongoing_start
        return selected.start_at

    def _cut_note(self, all_matches: list[MatchSummary], shown: list[MatchSummary]) -> str:
        """범위가 그 사람의 가장 오래된 기록까지 닿았는데 기록이 범위 시작보다 늦게 시작하면 — 넥슨이 주는 기록은
        최근 약 한 달이라 그 앞은 셀 수 없다. 말풍선 글(없으면 ""). 늦게 시작한 계정이어도 문장은 참이다."""
        dated = [m.match_date for m in all_matches if m.match_date is not None]
        if not dated or not shown:
            return ""
        oldest = min(dated)
        if min((m.match_date for m in shown if m.match_date is not None), default=None) != oldest:
            return ""   # 범위가 기록 끝까지 안 갔다 — 더 옛날 경기가 남아 있다
        start = self._range_start()
        if start is None or oldest <= start:
            return ""   # 시즌을 모르면(전체 · 시즌표 없음) 판정 안 함 — 늘 ⚠ 가 붙는다(리뷰 [하]4)
        return f"받아 둔 기록은 {oldest:%Y-%m-%d} 경기부터입니다. 그 앞은 셀 수 없습니다(넥슨은 최근 약 한 달만 줍니다)."

    def _rerender_compare(self) -> None:
        """마지막으로 비교한 상대를 지금 위쪽 바 범위로 다시(다시 받지 않는다)."""
        last = getattr(self, "_compare_last", None)
        if last is None or not self._matches_all:
            return
        nick, matches, ouid, details, state = last
        shown = self._render_compare(nick, matches, ouid, details, state)
        tail = (f" · 받는 중(지금까지 {len(matches):,}경기)" if state == "receiving"
                else f" · {len(matches):,}경기까지만 받음({state})" if state else "")
        self.lb_compare_status.setText(f"{nick}: {self._range_name()} 비교 · 상대 {len(shown):,}경기{tail}")

    def _on_compare_failed(self, msg: str) -> None:
        self.btn_compare.setEnabled(True)
        last = getattr(self, "_compare_last", None)
        if last is not None and last[4] == "receiving":
            # 받은 만큼 먼저 그린 것은 둔다 — 멈춘 이유를 상태로 들고 있어 바를 바꿔 다시 그려도 남는다(다시 누르면 캐시에서 이어 받는다)
            self._compare_last = (*last[:4], (msg.splitlines()[0] if msg else "") or "멈춤")
            self._rerender_compare()
            return
        self.lb_compare_status.setText(msg)

    def _on_compare_key_invalid(self, msg: str) -> None:
        self._on_compare_failed(msg)
        self._ask_new_key(msg)

    def _on_key_invalid(self, msg: str) -> None:
        self._on_failed(msg)
        self._ask_new_key(msg)

    def _ask_new_key(self, reason: str) -> None:
        """넥슨이 키를 거절했다(만료·폐기 등) — 앱을 끄지 않고 새 키를 받는다."""
        dlg = ApiKeyDialog(self, reason=reason)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._api.set_key(config.API_KEY)
            self._sync_owner_dist()   # 키가 바뀌면 save_api_key 가 구단주 분포를 껐다 — 옛 키로 돌던 로더를 멈춘다
            self._sync_squad_cmp()    # 같은 까닭 — 받은 선발도 지운다(122)
            self.statusBar().showMessage("API 키를 바꿨습니다. 다시 검색하세요.")
            # 거래는 키 주인 것 — 새 키로 바로 다시 맞춘다("API 키 확인 중"이 다음 검색까지 안 풀리지 않게)
            self._yield_trades()
            self.start_trades()
            self._invalidate_trades()

    def _render_compare(self, opp_nick: str, opp_all: list[MatchSummary],
                        opp_ouid: str, opp_details: list[dict], state: str = "") -> list[MatchSummary]:
        """두 사람 모두 위쪽 바 범위(시즌 → 빠른 범위)로 자른 경기끼리. 그린 상대 경기 목록을 돌려준다.
        state — "" 다 받음 · "receiving" 처음 보는 상대를 받는 중 · 그 밖 글 = 받다가 멈춘 이유(둘 다 받은 최신 경기만 있다)."""
        self.pt_compare.setVisible(True)
        my_matches = self._slice()[0]
        opp_matches = self._compare_window(opp_all)
        # 나 대 상대 — 두 계정 경기를 합친 범위로 식 한 번(같은 식끼리 견준다)
        mixed = core.mixed_of_matches(list(my_matches) + list(opp_matches))
        my_stats = summarize(my_matches, mixed)
        opp_stats = summarize(opp_matches, mixed)
        # 슛·패스·태클 줄과 키플레이어는 경기 상세에서 — 비교하는 그 경기들만(표 위 숫자와 같은 범위)
        my_details = self._details_of(self._details, my_matches)
        opp_details = self._details_of(opp_details, opp_matches)
        my_prof = {a.name: a.mine for a in core.team_profile(my_details, self._ouid).axes}
        opp_prof = {a.name: a.mine for a in core.team_profile(opp_details, opp_ouid).axes}

        # 경기 수 옆 ⚠ + 말풍선(76) — 범위가 기록 끝에 닿았거나 아직 받는 중. 설명 줄은 새로 안 둔다(Q3)
        notes = [self._cut_note(self._matches_all, my_matches), self._cut_note(opp_all, opp_matches)]
        if state:
            notes[1] = (f"아직 받는 중(지금까지 받은 최근 {len(opp_all):,}경기만 셈)" if state == "receiving"
                        else f"받다가 멈춤({state}, 받은 최근 {len(opp_all):,}경기만 셈)")
        heads = [f"{nick} ({len(ms):,}경기){' ⚠' if note else ''}"
                 for nick, ms, note in ((self._nick, my_matches, notes[0]), (opp_nick, opp_matches, notes[1]))]
        self.tbl_compare.setHorizontalHeaderLabels(["지표", *heads])
        for col, note in enumerate(notes, start=1):
            self.tbl_compare.horizontalHeaderItem(col).setToolTip(note)

        rows = [("경기수", str(len(my_matches)), str(len(opp_matches)),
                len(my_matches), len(opp_matches), None)]
        for label, attr, fmt, higher_is_better in self.COMPARE_ROWS:
            mine_val = getattr(my_stats, attr)
            opp_val = getattr(opp_stats, attr)
            if attr == "win_rate":
                rows.append((label, *(win_rate_text(s.win, s.draw, s.lose, mixed, short=True)
                                      for s in (my_stats, opp_stats)), mine_val, opp_val, higher_is_better))
                continue
            rows.append((label, fmt.format(mine_val), fmt.format(opp_val),
                        mine_val, opp_val, higher_is_better))
        for label, axis, fmt, higher_is_better in self.COMPARE_PROFILE_ROWS:
            if axis in my_prof and axis in opp_prof:
                rows.append((label, fmt.format(my_prof[axis]), fmt.format(opp_prof[axis]),
                             my_prof[axis], opp_prof[axis], higher_is_better))
        self.lb_compare_keys[0].setText(self._key_players_html(self._nick, my_details, self._ouid))
        self.lb_compare_keys[1].setText(self._key_players_html(opp_nick, opp_details, opp_ouid))

        self.tbl_compare.setRowCount(len(rows))
        for r, (label, mine_txt, opp_txt, mine_val, opp_val,
               higher_is_better) in enumerate(rows):
            self.tbl_compare.setItem(r, 0, self._cell(label))
            item_mine = self._cell(mine_txt)
            item_opp = self._cell(opp_txt)
            self.tbl_compare.setItem(r, 1, item_mine)
            self.tbl_compare.setItem(r, 2, item_opp)
            if label == "승률":
                for it, s in ((item_mine, my_stats), (item_opp, opp_stats)):
                    it.setToolTip(win_rate_text(s.win, s.draw, s.lose, mixed) + "\n" + win_rate_note(mixed))
            if higher_is_better is not None and mine_val != opp_val:
                mine_wins = (mine_val > opp_val) == higher_is_better
                # 79 — 좋은 쪽 초록 · 나쁜 쪽 빨강(같으면 둘 다 보통 글자)
                item_mine.setForeground(QColor(T.GOOD if mine_wins else T.BAD))
                item_opp.setForeground(QColor(T.BAD if mine_wins else T.GOOD))
        self.tbl_compare.refit()  # _fill 을 안 거치는 표
        units = {"평균 득점": ("", 2), "평균 실점": ("", 2)}
        for label, mine_txt, opp_txt, mine_val, opp_val, higher_is_better in rows:
            card = self.compare_cards.get(label)
            if card is None:
                continue
            unit, digits = units.get(label, ("%p", 1))
            card.set(mine_txt)
            card.set_sub(f"{opp_nick} {opp_txt}")
            card.set_delta(mine_val, opp_val, unit, "상대 대비", digits, lower_better=not higher_is_better)

        self._render_compare_extra(opp_nick, my_details, opp_details, opp_ouid, mixed,
                                   {r[0]: (r[3], r[4]) for r in rows if r[5] is not None and r[0] != "승률"})

        self._retire_loaders(self._compare_squad_loaders)
        self._compare_squad_loaders = []
        self._fill_compare_squad(self.box_compare_my_squad, self._ouid, self._details,
                                 self._nick)
        self._fill_compare_squad(self.box_compare_opp_squad, opp_ouid, opp_details,
                                 opp_nick)
        return opp_matches

    def _render_compare_extra(self, opp_nick: str, my_details: list[dict], opp_details: list[dict],
                              opp_ouid: str, mixed: bool, table: dict) -> None:
        """D1 — 차이 요약 · 슛 지도 둘 · 골 흐름 둘 · 같은 자리 선수. 새 요청 0 (이미 받은 상세만 쓴다).

        상대 상세가 일부 못 받아졌으면 그 경기만큼 적다 — 두 탭 위에 경기 수를 적는다."""
        esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
        fmt = {label: f for label, _a, f, _h in self.COMPARE_ROWS}
        fmt.update({label: f for label, _a, f, _h in self.COMPARE_PROFILE_ROWS})

        # ① 차이 요약 — 고르기는 z, 보이는 숫자와 방향은 표 값
        if min(len(my_details), len(opp_details)) < core.COMPARE_MIN_GAMES:
            self.lb_compare_summary.setText(
                f"차이 요약은 양쪽 모두 상세가 {core.COMPARE_MIN_GAMES}경기 이상일 때 냅니다"
                f"(지금 내 {len(my_details)} · 상대 {len(opp_details)}경기).")
        else:
            diffs = core.compare_summary(my_details, self._ouid, opp_details, opp_ouid, table)
            if not diffs:
                self.lb_compare_summary.setText("두 사람 사이에 뚜렷한 차이 없음")
            else:
                lines = []
                for d in diffs:
                    f = fmt.get(d.label, "{:.2f}")
                    who = "내가" if d.mine > d.opp else "상대가"
                    tone = "좋음" if d.mine_better else "아쉬움"
                    lines.append(f"<b>{esc(d.label)}</b> {esc(self._nick)} {f.format(d.mine)} · {esc(opp_nick)} {f.format(d.opp)}"
                                 f", {who} 더 {'높음' if d.mine > d.opp else '낮음'}"
                                 f"({'내게 ' + tone})")
                self.lb_compare_summary.setText("차이가 큰 지표<br>" + "<br>".join(lines))

        basis = f"내 {len(my_details)}경기 · 상대 {len(opp_details)}경기 기준(받은 상세만)"

        # ② 슛 지도 둘 · 골 흐름 둘
        self.lb_compare_shot_note.setText(basis)
        for i, (nick, details, ouid) in enumerate(((self._nick, my_details, self._ouid),
                                                   (opp_nick, opp_details, opp_ouid))):
            sm = core.shot_map(details, ouid, mine=True)
            self.gb_compare_shot[i].setTitle(nick)
            self.lb_compare_shot_sum[i].setText(
                f"슛 {sm.total} · 골 {sm.goals} · 유효슛 {sm.effective} ({sm.effective_rate:.0f}%) · "
                f"전환율 {sm.conversion:.0f}% · xG {sm.xg:.1f}")
            self.shotmap_compare[i].set_shots(sm.shots)
            self._fill_goal_flow_compact(self.box_compare_flow[i], core.goal_flow(details, ouid, mixed))

        # ③ 같은 자리 줄에서 가장 많이 세운 카드끼리
        self.lb_compare_line_note.setText(
            f"{basis} · 줄마다 가장 많이 세운 카드 하나씩, 경기당 값(비율은 %)")
        pairs = core.line_pairs(my_details, self._ouid, opp_details, opp_ouid)
        t = self.tbl_compare_lines
        t.setRowCount(0)
        rows = []
        for pair in pairs:
            for nick, card in ((self._nick, pair.mine), (opp_nick, pair.opp)):
                rows.append((pair.line, nick, card))
        t.setRowCount(len(rows))
        for r, (line, nick, card) in enumerate(rows):
            t.setItem(r, 0, self._cell(self.COMPARE_LINE_NAME.get(line, line)))
            t.setItem(r, 1, self._cell(nick))
            if card is None:
                t.setItem(r, 2, self._cell("-"))
                for c in range(3, len(self.COMPARE_LINE_COLUMNS)):
                    t.setItem(r, c, self._cell("-"))
                continue
            t.setItem(r, 2, self._cell(self._names.get(card.sp_id, str(card.sp_id))))
            t.setItem(r, 3, self._cell(str(card.games)))
            for c, (name, field_) in enumerate(core.RANKER_METRICS, start=4):
                v = card.values.get(name, 0.0)
                t.setItem(r, c, self._cell(f"{v:.0f}%" if isinstance(field_, tuple) else f"{v:.2f}"))
        t.refit()

    def _fill_goal_flow_compact(self, box: QVBoxLayout, gf) -> None:
        """비교 탭용 골 흐름 — 최대 리드별 결과 · 내 골의 성격만(전체는 승부처 분석의 [리드·골 흐름])."""
        self._clear(box)
        dim = f"color: {T.TEXT_DIM};"
        head = QLabel(f"골 흐름: 되짚은 {gf.replayed:,}경기" if gf.replayed else "골 순서를 되짚을 수 있는 경기가 없습니다.")
        head.setStyleSheet(dim)
        box.addWidget(head)
        if not gf.replayed:
            return
        self._goal_flow_lead_rows(box, gf)
        self._goal_flow_kind_bars(box, gf)

    def _fill_compare_squad(self, box: QVBoxLayout, ouid: str, details: list[dict],
                            label: str) -> None:
        self._clear(box)
        found = core.own_squad(details, ouid)
        if found is None:
            lb = QLabel("표시할 스쿼드가 없습니다.")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            box.addWidget(lb)
            return
        players, match_date, result = found
        formation = core.formation_of(players)
        title = QLabel(f"{label}  ·  {formation}  ·  {result}  ·  {match_date}")
        title.setStyleSheet(f"color: {T.TEXT_DIM};")
        title.setWordWrap(True)
        box.addWidget(title)

        pitch, _sp_ids = self._make_pitch_from_players(players)
        box.addWidget(pitch)
        self._compare_squad_loaders += self._start_pitch_loaders(pitch)

    @staticmethod
    def _tactics_scroll() -> tuple[QScrollArea, QVBoxLayout]:
        """전술·경기 결과 탭 셋의 틀 — 채우기는 _render_tactics 하나가 셋을 같이 한다(키 tactics)."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        scroll.setWidget(w)
        return scroll, v

    def _build_tactics_tab(self) -> QWidget:
        # 그룹박스·행 사이 여백을 기본값보다 눌러뒀다 — 값이 없어서가 아니라 순전히 세로 공간 절약용.
        scroll, v = self._tactics_scroll()

        gb_f = QGroupBox("전술 분석")
        vf = QVBoxLayout(gb_f)
        vf.setSpacing(4)

        # 대표 포메이션 카드(65 M5) — 미니 축구장 크게 · 포메이션 · 승률 · 승무패 막대 · 경기 수
        card = QFrame()
        card.setObjectName("myFormationCard")
        card.setStyleSheet(f"QFrame#myFormationCard {{ background: {T.PANEL}; border: 1px solid {T.BORDER};"
                           f" border-radius: {T.RADIUS_CTRL}px; }}")
        row_f = QHBoxLayout(card)
        row_f.setContentsMargins(12, 8, 12, 8)
        self.lb_my_formation_pitch = QLabel()
        row_f.addWidget(self.lb_my_formation_pitch)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(self._dim_label("가장 많이 쓴 내 포메이션"))
        self.lb_my_formation = QLabel("-")
        mf = QFont()
        mf.setPointSize(T.PT_2XL)
        mf.setBold(True)
        self.lb_my_formation.setFont(mf)
        col.addWidget(self.lb_my_formation)
        self.lb_my_formation_rate = QLabel("")
        self.lb_my_formation_rate.setStyleSheet("font-weight: bold;")
        col.addWidget(self.lb_my_formation_rate)
        self.my_formation_bar = WdlBar()
        col.addWidget(self.my_formation_bar)
        self.lb_my_formation_sub = self._dim_label("")
        col.addWidget(self.lb_my_formation_sub)
        col.addStretch(1)
        row_f.addLayout(col, 1)
        row_card = QHBoxLayout()
        row_card.addWidget(card)
        row_card.addStretch(1)
        vf.addLayout(row_card)

        # 55 F1 — 상대 포메이션 묶기. 랭커 화면과 같은 콤보·같은 함수(rankmeta.formation_group · J5)
        row_g = QHBoxLayout()
        row_g.addWidget(QLabel("상대 포메이션 묶기"))
        self.cb_tactics_form = self._formation_combo("tactics", minor=False)
        row_g.addWidget(self.cb_tactics_form)
        row_g.addStretch(1)
        vf.addLayout(row_g)
        self.lb_tactics_form_note = self._note_label()
        self.lb_tactics_form_note.setText(
            "경기 기록의 포메이션은 수비, 수비형 미드필더, 미드필더, 공격형 미드필더, 공격의 다섯 칸으로 나뉩니다. "
            "그래서 측면 공격수(LW, RW)도 앞줄로 셉니다. 같은 전술이라도 데이터센터 이름과 앞줄 수가 다를 수 있습니다"
            "(예: 4-2-3-1은 앞줄 1명). 앞줄이 0명이면 순수 공격수 없이 2선으로 공격하는 전술이고, "
            "수비가 3~5명이 아니면 '기타·모름'으로 셉니다.")
        self.lb_tactics_form_note.setVisible(False)
        vf.addWidget(self.lb_tactics_form_note)
        self.box_opp = QVBoxLayout()
        self.box_opp.setSpacing(4)
        vf.addLayout(self.box_opp)
        v.addWidget(gb_f)
        v.addStretch(1)
        return scroll

    def _build_results_tab(self) -> QWidget:
        """경기 결과(65 M6) — 위: 결과 줄(정규·연장·승부차기·몰수) + 시간대별 득실 · 가운데: 득점·실점 유형(슛 타입 분포 꼴) ·
        아래: 승부차기에서 만난 상대 GK 카드."""
        scroll, v = self._tactics_scroll()
        gb_r = QGroupBox("경기 결과")
        self.box_result = QVBoxLayout(gb_r)
        self.box_result.setSpacing(4)
        v.addWidget(gb_r)
        row = QHBoxLayout()
        self.shot_types, self.shot_type_notes = {}, {}
        for key, title, tone in (("gf", "득점 유형(내 슛)", T.GOOD_FILL), ("ga", "실점 유형(상대 슛)", T.BAD_FILL)):
            gb = QGroupBox(title)
            box = QVBoxLayout(gb)
            self.shot_types[key] = ShotTypeRows(tone)
            box.addWidget(self.shot_types[key])
            note = self._note_label()
            box.addWidget(note)
            box.addStretch(1)
            self.shot_type_notes[key] = note
            row.addWidget(gb, 1)
        v.addLayout(row)
        gb_k = QGroupBox("승부차기에서 만난 상대 골키퍼")
        kv = QVBoxLayout(gb_k)
        self.box_so_split = QWidget()   # 113 N21 — 상대 GK 값으로 나눈 줄(낼 줄이 없으면 숨김)
        self.box_so_split.setToolTip(self.SO_SPLIT_TIP)
        self.grid_so_split = QGridLayout(self.box_so_split)
        self.grid_so_split.setContentsMargins(0, 0, 0, 4)
        self.grid_so_split.setHorizontalSpacing(24)
        self.grid_so_split.setVerticalSpacing(4)
        self.grid_so_split.setColumnStretch(4, 1)
        kv.addWidget(self.box_so_split)
        self.lb_shootout_note = self._note_label()
        kv.addWidget(self.lb_shootout_note)
        self.grid_shootout = QGridLayout()
        self.grid_shootout.setHorizontalSpacing(8)
        self.grid_shootout.setVerticalSpacing(8)
        kv.addLayout(self.grid_shootout)
        v.addWidget(gb_k)
        v.addStretch(1)
        return scroll

    def _build_pass_style_tab(self) -> QWidget:
        scroll, v = self._tactics_scroll()
        # 1.4.1 N5 — 경기 상세의 패스 종류 6가지(R10) · 65 M7 종류마다 카드(성공률 크게 · 경기당 시도·성공 · 막대) — 칸은 config.PASS_CARD_COLS
        gb_p = QGroupBox("패스 스타일")
        pv = QVBoxLayout(gb_p)
        self.grid_pass = QGridLayout()
        self.grid_pass.setHorizontalSpacing(8)
        self.grid_pass.setVerticalSpacing(8)
        pv.addLayout(self.grid_pass)
        v.addWidget(gb_p)
        v.addStretch(1)
        return scroll

    # ── 조회 ──────────────────────────────────────────────────────────
    def _go_search(self) -> None:
        self.stack.setCurrentIndex(self.PAGE_SEARCH)
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def _on_search(self) -> None:
        if self.stack.currentIndex() == self.PAGE_SEARCH:
            nick = self.ed_search.text().strip()
        else:
            src = self.sender()
            # 상단 바의 조회 버튼/입력창 중 어느 페이지에서 눌렸든 그 입력값을 쓴다.
            nick = ""
            for ed in self._nick_edits:
                if ed.text().strip():
                    nick = ed.text().strip()
                    break
        if not nick:
            self.lb_search_msg.setText("구단주명을 입력해주세요.")
            return
        self.lb_search_msg.setText("")
        self._api_search(nick)

    def _api_search(self, nick: str, quiet: bool = False, startup: bool = False) -> bool:
        """quiet: 켤 때 자동으로 하는 새 경기 확인 — 실패해도 경고 창 없이 상태줄에만(화면은 DB 로 이미 떠 있다).
        키가 거절된 경우만은 그래도 묻는다(사용자가 해야 할 일이 있다).
        startup: 켤 때 내 계정 확인(108 C) — 오픈API 새 경기만(순위 0 · 메타는 게임 중 디스크) · 거래는 멈춘 것만 다시.
        로더를 띄웠으면 True — 미룬 확인을 지울지 resume_startup_check 가 이걸로 정한다(3회차 M3)."""
        if self._loader and self._loader.isRunning():
            return False
        if self._held_by_clearing(MatchLoader):
            if not quiet:
                self.lb_search_msg.setText(CLEARING_WAIT_MSG)
                self.statusBar().showMessage(CLEARING_WAIT_MSG)
            return False
        self._nick = nick
        self._quiet_search = quiet
        self._set_busy(True)
        # 지금 화면의 계정을 넘긴다 — 같은 계정이면(로더가 ouid 로 판단) 새 경기만 DB 에서 읽는다
        prev = (self._ouid, self._matches_all, self._details_all) if self._ouid else None
        # 미리 읽은 것은 한 번만 넘긴다 — 다른 계정이면 로더가 멈추고 버린다
        prefetch, self._prefetch = self._prefetch, None
        trades_stopped = self._yield_trades()  # 거래 받기는 쪽 사이에서 멈추고, 이 검색이 끝나면(finished) 이어 받는다
        ld = MatchLoader(self._api, nick, config.DEFAULT_MATCH_TYPE, prev=prev,
                         prefetch=prefetch, record_elo=True, want_max_division=True, track_missed=True,
                         auto=startup, rank=not startup)
        ld.startup = startup
        self._loader = ld
        self._loader.outcome.connect(self._on_search_outcome)
        if not startup or trades_stopped:
            # 켤 때 확인은 새 거래 받기를 시작하지 않는다(J7) — 이 검색이 멈춘 것만 되살린다
            self._loader.finished.connect(self.start_trades)
        # 켤 때 확인도 잇는다 — _yield_trades 가 랭커 픽·특성을 멈췄고 다시 켜는 짝은 이것뿐이다(5회차 S1).
        # 보이는 화면만 · game_paused() 를 보는 함수라 켤 때 대시보드면 요청 0
        self._loader.finished.connect(self.start_visible_api_loader)  # 거래가 시작됐으면 그쪽이 끝난 뒤
        if startup:
            self._loader.finished.connect(lambda ld=ld: self._on_startup_check_finished(ld))
        self._loader.progress.connect(self._on_progress)
        self._loader.notes_ready.connect(self._on_notes_ready)
        self._loader.finished_ok.connect(self._on_loaded)
        self._loader.failed.connect(self._on_failed)
        self._loader.key_invalid.connect(self._on_key_invalid)
        self._loader.quota_hit.connect(self._on_quota_hit)  # 키를 바꾸는 게 답이라 같은 길
        self._loader.rank_ready.connect(self._on_rank_ready)
        self._loader.max_division_ready.connect(self._on_max_division)
        self._loader.elo_saved.connect(self._load_elo)
        self._loader.start()
        if not startup:
            # 사용자가 연 검색이 실제로 시작됐다 — 켤 때 길 표시를 끄고 미룬 확인은 버린다(3회차 M7 — 돌아가는 앞 길에선 안 끈다)
            self._startup_auto = False
            self._startup_check_pending = None
        return True

    def _on_rank_ready(self, ouid: str, rank) -> None:
        """랭킹이 첫 화면보다 늦게 왔다 — 랭커 카드만. 그사이 다른 계정을 열었으면 버린다."""
        if ouid != self._ouid:
            return
        self._rank = rank
        self._render_ranker()
        for key in ("rankmove", "wrelo", "weekly"):   # 프로필 번호가 늦게 왔다 — 검색 계정 줄
            self._invalidate(key)

    def _on_max_division(self, ouid: str, info) -> None:
        """역대 최고 등급. None(실패)이면 보던 값을 둔다(순위와 같은 규칙), {} 면 기록 없음.

        ouid 별로 들고 카드는 지금 계정 것만 읽는다 — 그래서 다른 계정의 늦은 신호는 따로 거를 필요가 없다
        (거르는 줄을 둬 봤는데 빼도 결과가 같았다, 7단계 변이). 내려놓기(release_memory)도 안 비운다 —
        다시 열기는 저장본 경로라 maxdivision 을 다시 부르지 않는다."""
        if info is not None:
            self._max_division[ouid] = info
        self._render_ranker()
        self._render_sc_records()  # 이 신호는 finished_ok 뒤에 온다 — 승률 그래프의 넥슨 줄도 다시

    def _on_search_outcome(self, out: SearchOutcome) -> None:
        """상태 줄 [받지 못한 경기 N] — 마지막 검색 것만(저장 안 함). 취소된 검색은 보던 값을 둔다."""
        self._search_outcome = out
        if out.stop == "cancel":
            return
        n = out.missed_total
        self.lb_missed.setText(f"받지 못한 경기 {n:,}" if n else "")
        self.lb_missed.setToolTip(missed_tip(out))
        self.lb_missed.setVisible(bool(n))

    def _on_quota_hit(self, msg: str) -> None:
        if getattr(self, "_quiet_search", False):
            self._on_failed(msg)  # 켤 때 자동 확인 — 키 창을 갑자기 띄우지 않는다(다음 직접 검색 때 묻는다)
        else:
            self._on_key_invalid(msg)

    def _last_account(self) -> tuple[str, str] | None:
        """마지막으로 검색한 계정 (ouid, 닉네임) — 저장된 감독모드 경기가 없거나 DB 를 못 열면 None."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                last = store.recent_searches(conn, 1)
                if not last or not store.match_count(conn, last[0]["ouid"], config.DEFAULT_MATCH_TYPE):
                    return None
            finally:
                conn.close()
        except Exception:
            return None
        return last[0]["ouid"], last[0]["nickname"]

    def open_last_account(self) -> bool:
        """켤 때 — 마지막으로 본 계정을 DB 에서 바로 그리고, 끝나면 새 경기를 조용히 확인한다.
        OPEN_LAST_ACCOUNT 와 둘러보기에서만 부른다. 열 계정이 없으면 False(검색 화면 그대로)."""
        last = self._last_account()
        if not last:
            return False
        self._open_saved(*last, check=True)
        return True

    def open_startup(self) -> None:
        """켤 때 무엇을 열지 한 곳에서. 늘 검색 화면입니다(3.15.2 사용자 — 내 계정을 저절로 열던 108 C 를 뺐습니다).
        OPEN_LAST_ACCOUNT 면 마지막 계정, 아니면 미리 읽기(요청 0)."""
        if config.OPEN_LAST_ACCOUNT:
            self.open_last_account()
        else:
            self.start_prefetch()

    def _open_saved(self, ouid: str, nick: str, check: bool) -> None:
        """저장된 경기로 바로 그린다(넥슨 0) → 스레드가 끝난 뒤 check 이고 그때도 게임이 꺼져 있으면 새 경기 확인."""
        self._nick = nick
        self._startup_auto = True   # 대시보드로 · 팀컬러는 캐시만(J8 · U5) — 확인이 끝나거나 사용자 검색이 시작되면 끈다
        self._set_busy(True)
        ld = MatchLoader(self._api, nick, config.DEFAULT_MATCH_TYPE, offline_ouid=ouid, auto=True)
        ld.progress.connect(self._on_progress)
        ld.notes_ready.connect(self._on_notes_ready)
        ld.finished_ok.connect(self._on_loaded)
        ld.failed.connect(self._on_failed)
        # finished_ok 가 아니라 스레드가 끝난 뒤(finished) — 그 전엔 isRunning 이라 새 검색이 막힌다
        ld.finished.connect(lambda o=ouid, n=nick, c=check: self._after_offline_open(o, n, c))
        self._loader = ld
        ld.start()

    def _after_offline_open(self, ouid: str, nick: str, check: bool = True) -> None:
        if self._ouid != ouid:   # 그리지 못했다(저장된 경기 없음 · 읽기 실패) — 검색 화면 그대로
            self._set_busy(False)
            self._startup_auto = False
            return
        if not check or game_paused():
            # 여는 순간 또는 DB 를 읽는 사이 게임이 켜졌다 — 그리기만 하고 확인은 남긴다(3회차 S2)
            self._startup_check_pending = (ouid, nick)
            self._set_busy(False)
            self.statusBar().showMessage(GAME_SKIP_CHECK_MSG)
            return
        self.statusBar().showMessage(f"{nick}: 저장된 기록을 보여 주면서 새 경기를 확인하는 중…")
        if not self._api_search(nick, quiet=True, startup=True):
            self._startup_check_pending = (ouid, nick)
            self._set_busy(False)

    def pause_startup_check(self) -> None:
        """게임이 켜졌다 — 도는 **켤 때 확인**만 멈추고 남겨 둔다. DB 읽기(오프라인 로더)와 사용자 검색은 그대로(4회차 M · G3)."""
        ld = self._loader
        if ld is None or not ld.isRunning() or not getattr(ld, "startup", False) or ld.game_cancelled:
            return
        ld.game_cancelled = True
        ld.cancel()
        self._startup_check_pending = (self._ouid, self._nick)

    def resume_startup_check(self) -> None:
        """미룬 켤 때 확인을 한 번 — 게임이 꺼졌고 · 그 계정이 화면에 있고 · 창이 보이고 내려놓지 않았을 때만.
        못 띄웠으면 남긴다(트레이 열기 · 다시 읽기의 finished · 취소한 로더의 finished 에서 다시 부른다)."""
        pend = self._startup_check_pending
        if pend is None or game_paused() or self._quitting:
            return
        if self._ouid != pend[0]:
            self._startup_check_pending = None   # 다른 계정을 열었다
            return
        if not self.isVisible() or self.isMinimized() or self._released:
            return
        self.statusBar().showMessage(f"{pend[1]}: 저장된 기록을 보여 주면서 새 경기를 확인하는 중…")
        if self._api_search(pend[1], quiet=True, startup=True):
            self._startup_check_pending = None

    def _on_startup_check_finished(self, ld: "MatchLoader") -> None:
        """켤 때 확인 로더의 스레드가 끝났다(finished — 이 로더를 묶어 받는다 · 5회차 M3)."""
        out = ld.last_outcome
        if ld.game_cancelled and (out is None or out.stop == "cancel"):
            # 게임 때문에 멈췄다 — 취소된 검색은 신호 없이 끝나 _set_busy(True) 가 남는다(4회차 S2). 표시는 켜 둔다
            if self._loader is ld:
                self._set_busy(False)
            self.statusBar().showMessage(GAME_STOP_CHECK_MSG)
            if self._released:
                self.reload_after_release()   # 도는 사이 내려놓고 다시 보였다 — 그때 못 한 다시 읽기(5회차 M5)
            else:
                self.resume_startup_check()   # 끝나기 전에 게임이 꺼졌으면 여기서 한 번(4회차 M)
            return
        if ld.game_cancelled:
            self._startup_check_pending = None   # 마지막 취소 검사 뒤에 닿았다 — 끝까지 돌았다(5회차 M1)
        self._startup_auto = False   # 끝까지 돌았다(성공 · 실패 · 키 거절 · 한도)

    # ── 빠른 범위(76) ─────────────────────────────────────────────────
    RANGE_ITEMS = ([("전체", ("all", 0))]
                   + [(f"{n}경기", ("games", n)) for n in config.RANGE_GAMES]
                   + [(f"{n}일", ("days", n)) for n in config.RANGE_DAYS])
    # 빠른 범위가 자르는 그리기 키(U11) — _slice() 를 쓰는 것과 같아야 한다(test_range_keys_match_slice_users).
    # 나머지(상대 전적·팀컬러·승부처 …)는 시즌 범위라 범위를 바꿔도 다시 그리지 않는다 — 팀컬러 다시 조회도 안 한다.
    RANGE_KEYS = frozenset({"dashboard", "matches", "players", "tactics", "shotmap", "route", "finishing", "rankercmp"})

    def _range_spec(self) -> tuple[str, int]:
        return self.cb_range.currentData() or ("all", 0)

    def _range_name(self) -> str:
        """개수 없는 범위 이름 — "현재 시즌" · "현재 시즌 · 최근 100경기" · "현재 시즌 · 최근 3일"."""
        kind, k = self._range_spec()
        suffix = {"games": f" · 최근 {k}경기", "days": f" · 최근 {k}일"}.get(kind, "")
        return self._scope_text() + suffix

    def _range_text(self, n: int) -> str:
        """잘린 범위 이름 + 개수(옛 "표시 구간 N경기") — "현재 시즌 1,234경기" · "현재 시즌 · 최근 100경기" ·
        "현재 시즌 · 최근 3일 41경기". 시즌에 N판이 안 되면 자른 게 아니라 시즌 전부라 그렇게 적는다."""
        kind, k = self._range_spec()
        scope = self._scope_text()
        if kind == "games" and n >= k:
            return f"{scope} · 최근 {k}경기"
        if kind == "days":
            return f"{scope} · 최근 {k}일 {n:,}경기"
        return f"{scope} {n:,}경기"

    def _on_range_changed(self) -> None:
        if not self._matches_all:
            return
        self._refresh_range_labels()
        for key in sorted(self.RANGE_KEYS):
            self._invalidate(key)
        self._rerender_compare()   # 구단주 비교도 같은 범위(Q1) — 그리기 표 밖이라 따로

    def _refresh_range_labels(self) -> None:
        n = len(self._slice()[0])
        self.lb_total.setText(f"{n:,}경기" if self._range_spec()[0] != "all" else "")
        self.lb_sub.setText(f"Lv.{self._basic.get('level', '-')}  ·  {self._grade_name}  ·  "
                            f"감독모드 {self._range_text(n)}")
        self._refresh_filter_badge()

    # ── 109 내 메모·표시 · 표시한 판 거르기 ──────────────────────────────────
    def _excluded_in_view(self) -> int:
        """지금 계정의 저장된 경기 중 표시한 판 수 — 막대 "표시한 N판 뺌" 의 N."""
        shown = self._notes.shown
        return sum(1 for m in self._matches_all if m.match_id in shown) if shown else 0

    def _refresh_filter_badge(self) -> None:
        on = self._exclude_on
        self.lb_excluded.setText(f"표시한 {self._excluded_in_view():,}판 뺌" if on else "")
        self.lb_excluded.setVisible(on)

    def _apply_excluded(self) -> bool:
        """스위치와 표시 묶음에서 core 의 거를 묶음을 맞춘다 — 바뀌었으면 거르기 판본을 올리고 True. 그리지는 않는다."""
        ex = self._notes.shown if self._exclude_on else frozenset()
        if ex == core.excluded():
            return False
        core.set_excluded(ex)
        core.bump_filter_version()
        return True

    def _on_notes_ready(self, notes) -> None:
        """로더가 넘긴 메모 묶음(M1) — finished_ok 가 바로 뒤따라 그리므로 여기서는 묶음과 판본만 맞춘다(스위치를 켠 채 켜질 때도 같은 길)."""
        for kind, key, mark, memo, tags in self._notes_applied:   # 같은 값을 순서대로 다시 얹으므로 이미 읽힌 쓰기여도 결과가 같다
            notes = store.notes_with(notes, kind, key, mark=mark, memo=memo, tags=tags)
        self._notes_applied = []
        self._notes = notes
        if self._notes_writer is None and not self._notes_queue:
            self._notes_eff = None
        self._apply_excluded()

    def _notes_now(self) -> store.Notes:
        """지금 기준 메모 — 쓰는 중인 것까지 얹은 값(없으면 화면이 쥔 값). 줄 하나를 바꿀 때 나머지 칸은 여기서 읽는다."""
        return self._notes_eff if self._notes_eff is not None else self._notes

    def _on_exclude_toggled(self, on: bool) -> None:
        self._exclude_on = bool(on)
        self._write_exclude_switch(self._exclude_on)
        self._refilter()

    def _refilter(self) -> None:
        """표시나 스위치를 바꾼 뒤 지나는 길 하나(109 J7). 거를 묶음 → 거르기 판본 올림 → 화면 키 전부 낡음 → 보이는 것만 바로.
        경기 목록은 안 바뀌므로 _on_loaded·_apply_season·_rebuild_season_combo 는 부르지 않는다(시즌 콤보 옛 값이 안 생긴다).
        판본을 올리는 줄은 무조건이다 — 같은 묶음이어도 한 번 지난 뒤 캐시가 남지 않게."""
        core.set_excluded(self._notes.shown if self._exclude_on else frozenset())
        core.bump_filter_version()
        self._refresh_filter_badge()
        self._chip_apply()             # 칩 미리보기도 새 판본으로(U2)
        self._specup_reset()           # 121 — 기준 선발이 표시한 판을 건너뛴다(M6)
        if not self._matches_all:      # 아직 그릴 경기가 없다 — 다음 _render_all 이 새 묶음으로 그린다
            return
        self._launch_streak()      # 연승·연패 섞기는 작업 스레드 — 새 묶음으로 다시(M13)
        for key in self._renderers():
            self._invalidate(key)
        self._rerender_compare()

    def _queue_note(self, kind: str, key: str, *, mark: str | None = None, memo: str = "", tags=()) -> None:
        """메모 줄 하나를 바꾸라고 쓰기 줄에 올린다(M3) — 하나가 도는 동안은 쌓아 두었다 차례로(스레드 둘이 같은 줄을 뒤바꾸지 않게)."""
        edit = (kind, key, mark, store.clean_memo(memo), store.clean_tags(tags))
        self._notes_eff = store.notes_with(self._notes_now(), kind, key, mark=edit[2], memo=edit[3], tags=edit[4])
        self._notes_queue.append(edit)
        self._pump_notes()

    def _pump_notes(self) -> None:
        if self._notes_writer is not None or not self._notes_queue:
            return
        w = NotesWriter(self._notes_queue.pop(0))
        w.done.connect(self._on_note_written)
        w.finished.connect(self._on_notes_writer_finished)
        self._notes_writer = w
        w.start()
        if w.blocked:              # 저장 공간을 지우는 중 — 그동안은 못 쓴다
            self._notes_writer, self._notes_queue, self._notes_eff = None, [], None
            self.statusBar().showMessage(CLEARING_WAIT_MSG)

    def _on_notes_writer_finished(self) -> None:
        self._notes_writer = None      # finished 슬롯 안에서는 isRunning 이 아직 참일 수 있다 — 상태는 내가 쥔다
        if not self._notes_queue:
            self._notes_eff = None
        self._pump_notes()

    def _on_note_written(self, payload) -> None:
        (kind, key, mark, memo, tags), ok = payload
        if not ok:
            self.statusBar().showMessage("메모를 저장하지 못했습니다. 잠시 뒤 다시 해 주세요.")
            self._notes_queue, self._notes_eff = [], None     # 뒤따르던 쓰기는 이 쓰기를 전제로 만든 값이라 같이 버린다
            self.notes_changed.emit()      # 단추가 옛 값으로 돌아가게
            return
        old = self._notes
        self._notes = store.notes_with(old, kind, key, mark=mark, memo=memo, tags=tags)
        self._notes_applied.append((kind, key, mark, memo, tags))
        self._opp_ouid_cache = None
        if self._notes.shown != old.shown and self._exclude_on:
            self._refilter()               # 숫자를 내는 화면 전부 — 카드도 이 안에서 다시 그려진다
        else:
            self._refresh_filter_badge()
            for k in ("matches", "opponents"):   # 표시 알약·메모·태그가 그려지는 곳
                self._invalidate(k)
        self.notes_changed.emit()

    def _set_match_mark(self, match_id: str, mark: str | None) -> None:
        """경기 표시 붙이기·떼기(mark=None) — 한 줄 메모는 그대로 둔다."""
        if match_id:
            self._queue_note(store.NOTE_MATCH, match_id, mark=mark, memo=self._notes_now().memos.get(match_id, ""))

    def _set_match_memo(self, match_id: str, memo: str) -> None:
        if match_id:
            self._queue_note(store.NOTE_MATCH, match_id, mark=self._notes_now().marks.get(match_id), memo=memo)

    def _set_opp_note(self, ouid: str, memo: str, tags) -> None:
        if ouid:
            self._queue_note(store.NOTE_OPP, ouid, memo=memo, tags=tags)

    def _opp_ouids(self) -> dict[str, str]:
        """닉네임 → 상대 ouid(그 닉네임의 가장 최근 경기 상세의 상대 쪽 — 109 J4). 상대 메모가 있을 때만 짓는다.
        MatchSummary 에는 상대 ouid 가 없다. 저장 목록(원본 — 표시한 판도 들어 있다)에서 찾는다."""
        d = self._details_all
        key = (self._ouid, id(d), len(d))
        if self._opp_ouid_cache is None or self._opp_ouid_cache[0] != key:
            out: dict[str, str] = {}
            for det in d:                       # 최신순 — 닉네임마다 처음 나온 판이 가장 최근
                _me, opp = core.match_sides(det, self._ouid or "")
                nick, oid = (opp or {}).get("nickname"), (opp or {}).get("ouid")
                if nick and oid and nick not in out:
                    out[nick] = oid
            self._opp_ouid_cache = (key, out)
        return self._opp_ouid_cache[1]

    def _opp_ouid_of(self, nickname: str) -> str:
        """한 닉네임의 상대 ouid — 한 판 찾는 것이라 지도를 안 짓는다. 못 찾으면 "" (메모 단추를 흐리게 둔다)."""
        if not nickname or not self._ouid:
            return ""
        det = core.latest_match_with(self._details_all, self._ouid, nickname)
        _me, opp = core.match_sides(det, self._ouid) if det is not None else (None, {})
        return str((opp or {}).get("ouid") or "")

    def _note_suffix(self, ouid: str) -> str:
        memo, tags = self._notes.opp.get(ouid, ("", ()))
        parts = ([" ".join(f"#{t}" for t in tags)] if tags else []) + ([memo] if memo else [])
        return " · " + " · ".join(parts) if parts else ""

    # ── 시즌 ──────────────────────────────────────────────────────────
    ONGOING = sn.ONGOING  # 콤보 항목 데이터 — 시즌표에 아직 안 올라온 진행 중 시즌

    def _load_season_cache(self) -> None:
        """캐시된 시즌표를 즉시 쓰고, 오래됐으면 백그라운드로 다시 받는다."""
        stale = True
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                self._rank_seasons = store.load_seasons(conn)
                stale = store.seasons_stale(conn)   # 창을 만들 때 한 번 — 업적 캐시 키가 id(_rank_seasons) 라 따로 무효화 안 함(88)
            finally:
                conn.close()
        except Exception:
            pass  # 시즌표가 없어도 판수 기준 화면은 그대로 돈다
        if stale and not (self._season_loader and self._season_loader.isRunning()):
            self._season_loader = SeasonLoader()
            self._season_loader.loaded.connect(self._on_seasons_loaded)
            self._season_loader.start()

    def _on_seasons_loaded(self, items: list) -> None:
        self._rank_seasons = items
        self._render_elo()   # 지금 시즌 시작이 바뀐다 — 들고 있는 값으로 다시 그림(읽기 없음)
        self._render_division()   # 등급 계단도 같은 시즌 시작(66 M2)
        self._invalidate("calendar")   # 달력 기준선(그날 시즌 승률)이 시즌표를 쓴다
        self._invalidate("luck")       # 운 범위도 같은 기준선(66 M2)
        self._invalidate("rewards")    # FC 카드의 시즌 시작(66 R2)
        self._invalidate_records()     # 88 ②③ 은 시즌표로 센다 — 경기 카드 태그·대시보드 칩도
        self._invalidate("review")     # 97 시즌 돌아보기는 시즌표가 있어야 서고, 시즌 경계가 곧 시즌표다
        self._load_predict(self._ouid)   # 예측은 시즌 길이·종료일 추정에 시즌표를 쓴다
        if self._matches_all:
            # 조회가 이미 끝난 뒤에 시즌표가 도착한 경우 — 콤보를 다시 채운다. 고른 줄이 바뀌었으면(DataSeason → Season ·
            # 기본 선택이 "전체" → 현재 시즌) 화면도 그 줄로 다시 거른다 — 안 그러면 콤보와 화면이 갈린다(108 3회차 M6).
            before = self._season_key(self.cb_season.currentData())
            self._rebuild_season_combo()
            if self._season_key(self.cb_season.currentData()) != before:
                self._apply_season(web=not self._startup_auto)   # 켤 때 길이면 팀컬러는 캐시만(108 U5)
            self._invalidate("period")      # 시즌 단위 점·표(칩 판정도)
            self._invalidate("dashboard")   # 승률 흐름이 시즌 단위일 수 있다

    def _invalidate_records(self) -> None:
        """업적을 보이는 화면 셋 — [내 기록] · 경기 목록 카드 태그 · 대시보드 칩(88 · 같은 캐시 `_records`)."""
        for key in ("records", "matches", "dashboard"):
            self._invalidate(key)

    def _season_map(self) -> sn.SeasonMap:
        """누적 전체를 시즌으로 나눈 것(108 B — 경기의 시즌 번호로) — 창 캐시. 목록을 새로 만들면 id 가 재사용될 수 있어
        _narrate_scope 와 같이 길이·맨 앞 경기 id 도 키에 넣는다."""
        ms, t = self._matches_all, self._rank_seasons
        key = (id(ms), len(ms), ms[0].match_id if ms else None, id(t), len(t))
        if getattr(self, "_season_map_key", None) != key:
            self._season_map_obj = sn.SeasonMap(t, ms)
            self._season_map_key = key
        return self._season_map_obj

    def _season_groups(self) -> list[tuple[object, list[MatchSummary]]]:
        """누적 전체를 시즌별로 묶은 것 — 콤보와 시즌별 성적 표가 같이 쓴다."""
        return self._season_map().groups

    def _rebuild_season_combo(self) -> None:
        """경기가 실제로 있는 시즌만 콤보에 올린다 — 2018년까지 89개가 다
        떠 있으면 고르기만 번거롭다. 재검색이어도 고르고 있던 시즌을 유지하고,
        아직 안 고른 상태면 현재 시즌을 기본으로 잡는다.

        항목에 기간을 붙이는 건, 끝난 시즌 이름("2026 시즌 3")이 현재 시즌으로
        읽혀서 지난 시즌 기록을 보고 있는 줄 모르는 일이 실제로 있었기 때문이다."""
        prev = self.cb_season.currentData()
        smap = self._season_map()
        if isinstance(prev, sn.DataSeason):
            # 시즌표가 뒤늦게 오면 같은 번호가 Season 이나 진행 중으로 바뀐다 — 같은 시즌 줄로 옮긴다(3회차 M6)
            if smap.has_sid(prev.sid):
                moved = smap.by_sid(prev.sid)
                prev = self.ONGOING if moved is None else moved
        start = smap.ongoing_start
        self.cb_season.blockSignals(True)
        self.cb_season.clear()
        self.cb_season.addItem(f"전체 ({len(self._matches_all)}경기)", None)
        for season, group in self._season_groups():
            if season is None:
                span = f"{start:%m-%d}~" if start else "최신"
                self.cb_season.addItem(
                    f"현재 시즌 (진행 중) · {span} ({len(group)}경기)", self.ONGOING)
            elif isinstance(season, sn.DataSeason):
                self.cb_season.addItem(
                    f"{season.label} · 저장된 경기 {season.start:%m-%d}~{season.end:%m-%d}"
                    f" ({len(group)}경기)", season)
            else:
                self.cb_season.addItem(
                    f"{season.label} · {season.start:%m-%d}~{season.end:%m-%d}"
                    f" ({len(group)}경기)", season)
        saved = self._restore.pop("season", None) if hasattr(self, "_restore") else None
        if self._season_picked:
            idx = combo_index(self.cb_season, prev)
        elif saved is not None:  # 지난번에 보던 시즌 — 이번 데이터에 그 시즌이 없으면 기본(현재 시즌)
            idx = next((i for i in range(self.cb_season.count())
                        if self._season_key(self.cb_season.itemData(i)) == saved), -1)
            if idx < 0:
                idx = self.cb_season.findData(self.ONGOING)
            else:
                self._season_picked = True  # 다음 재검색에도 그대로
        else:
            idx = self.cb_season.findData(self.ONGOING)  # 없으면 -1 → "전체"
        self.cb_season.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_season.blockSignals(False)
        # 가장 긴 항목이 다 들어가는 폭 밑으로는 안 눌리게 — 최소 150 이던 때
        # 창을 줄이면 "현재 시즌 (진행" 까지만 보였다.
        self.cb_season.setMinimumWidth(self.cb_season.sizeHint().width())
        self.top_bar.relayout()

    def _in_selected_season(self, when, selected) -> bool:
        """시각(경기가 아닌 것 — 거래) 이 고른 시즌에 드나. 경기는 _match_in_season(번호로)."""
        if when is None:
            return False
        got = self._season_map().at(when)
        return got is None if selected == self.ONGOING else (got is not sn.OUTSIDE and got == selected)

    def _match_in_season(self, m: MatchSummary, selected) -> bool:
        """경기가 고른 시즌에 드나 — 경기의 시즌 번호로(108 B). 상대 계정 경기도 답한다(SeasonMap.has)."""
        return self._season_map().has(m, selected)

    def _scope_text(self) -> str:
        """빠른 범위에 안 갇히는 탭들이 실제로 쓰는 범위 이름.

        시즌을 고르면 그 탭들도 그 시즌 안에서만 계산되므로, 안내 문구를
        "누적 전체"로 박아 두면 화면에 틀린 말이 뜬다."""
        selected = self.cb_season.currentData()
        if selected is None:
            return "누적 전체"
        if selected == self.ONGOING:
            return "현재 시즌"
        return selected.label

    @staticmethod
    def _opponent_note_text(picked: int | None = None, total: int | None = None) -> str:
        """상대 전적 머리 글 — 필터가 걸렸을 때의 경기 수만(57 K1 · 78 ① 평소엔 숨김)."""
        if picked is None or picked == total:
            return ""
        return f"필터에 걸린 {picked:,}경기 / {total:,}경기" if picked else "조건에 맞는 경기가 없습니다"

    def _on_season_changed(self) -> None:
        self._season_picked = True
        self._apply_season()

    def _apply_season(self, render: bool = True, web: bool = True) -> None:
        """콤보에서 고른 시즌만 남긴다. web: 다시 그린 뒤 팀컬러를 홈페이지에 물어도 되나(시즌표 도착은 켤 때 길이면 False).

        _matches/_details 자체를 갈아끼우므로, "누적 전체 기준"으로 그리는
        탭들(승률 그래프·기간별 추이·승부처 등)도 자연히 그 시즌 안에서만
        계산된다 — 시즌을 골랐다면 그게 기대하는 동작이다.
        """
        selected = self.cb_season.currentData()
        if selected is None:
            self._matches, self._details = self._matches_all, self._details_all
        else:
            self._matches = [m for m in self._matches_all if self._match_in_season(m, selected)]
            ids = {m.match_id for m in self._matches}
            self._details = [d for d in self._details_all
                             if d.get("matchId") in ids]

        # 빠른 범위(cb_range)는 시즌을 바꿔도 그대로 — 고른 시즌 안에서 다시 자른다(_slice)
        if render and self._matches_all:
            self._render_all()
            self._on_fetch_team_colors(web=web)
            self._rerender_compare()

    def _set_busy(self, busy: bool) -> None:
        for w in (*self._search_btns, *self._nick_edits, self.ed_search):
            w.setEnabled(not busy)
        self.btn_more.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(0)

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        # total==0 이면 총계를 모르는 단계(목록 수집 등) — 물결 막대로 둔다.
        self.progress.setMaximum(total if total > 0 else 0)
        self.progress.setValue(done)
        self.statusBar().showMessage(msg)

    def _on_failed(self, msg: str) -> None:
        self._set_busy(False)
        self.statusBar().showMessage("조회 실패")
        if getattr(self, "_quiet_search", False) and self.stack.currentIndex() == self.PAGE_MAIN:
            first = msg.splitlines()[0] if msg else ""
            self.statusBar().showMessage("새 경기를 확인하지 못해 저장된 기록을 보여 줍니다." + (f" ({first})" if first else ""))
            return
        if self.stack.currentIndex() == self.PAGE_SEARCH:
            self.lb_search_msg.setText(msg)
        else:
            QMessageBox.warning(self, "조회 실패", msg)

    def _on_loaded(self, matches: list, details: list, ouid: str, basic: dict,
                   names: dict, positions: dict, new: int, got: int,
                   rank, grade_name: str, is_champion: bool,
                   badge_path: str, seasons: dict, division_names: dict) -> None:
        self._set_busy(False)
        self._chip_cache.clear()   # 새 경기가 저장됐을 수 있다
        self._refresh_recent()
        switched = ouid != self._ouid
        if switched:
            self._reset_opp_filter()          # 57 K1 — 필터는 계정마다 처음부터(남의 포메이션이 고른 채로 남지 않게)
        self._ouid = ouid
        self._basic = basic
        if rank is not None or switched:
            # 같은 계정 재검색에서 None 이면 대개 '아직'(rank_ready 가 뒤따른다) — 카드가 비었다 차는 깜빡임 대신
            # 보던 값을 둔다. 다른 계정이면 옛 계정 순위를 남기지 않는다.
            self._rank = rank
        self._grade_name = grade_name
        self._is_champion = is_champion
        self._badge_path = badge_path
        if seasons:
            self._seasons = seasons
        if division_names:
            self._division_names = division_names
        self._load_meta_from_disk()   # 방금 받은 원본 목록(등급 배지 번호) — 이름 dict 만 넘어와서
        self._nick = basic.get("nickname") or self._nick
        for ed in self._nick_edits:
            ed.setText(self._nick)
        if names:
            self._names, self._positions = names, positions
        self._matches_all, self._details_all = matches, details
        # 시즌 콤보를 먼저 다시 채우고(이전 선택은 그대로 있으면 유지),
        # 그 선택대로 _matches/_details 를 맞춘다(빠른 범위는 그대로).
        self._rebuild_season_combo()
        self._apply_season(render=False)

        # 사용자가 연 검색(조회·[새 경기 확인]·등록 계정·더블클릭)은 같은 계정이어도 대시보드부터(2026-10-11 사용자).
        # 켤 때 자동으로 하는 새 경기 확인(quiet)만 — 그사이 사용자가 옮겨 간 메뉴를 빼앗지 않게 — 보던 메뉴를 유지한다.
        self.stack.setCurrentIndex(self.PAGE_MAIN)
        if switched or not getattr(self, "_quiet_search", False):
            # 이번에 켜고 처음 그리는 계정이면 지난번에 보던 메뉴·탭으로(settings.ini), 아니면 대시보드
            # 켤 때는 _load_settings 가 page 를 안 돌려줘(2026-10-11 사용자) 켤 때 내 계정도 대시보드다(108 J8) — 따로 막지 않는다
            self._go_page(*self._restore_view(self._restore.pop("page", None), self._restore.pop("tabs", None)))
        self._render_ranker()
        # ELO — 검색·저장본 열기·내려놓은 뒤 다시 열기가 전부 여기를 지난다(경기 0 이어도 ELO 는 있을 수 있다)
        self._load_elo(ouid)

        if not matches:
            self.statusBar().showMessage(f"{self._nick}: 감독모드 기록이 없습니다.")
            return

        self._render_all()
        # DB 캐시(TTL store.TEAM_COLOR_TTL_DAYS · 7일)로 채우고, 모자란 것만 백그라운드 조회 — 켤 때 길은 캐시만(홈페이지 0 · U5)
        self._on_fetch_team_colors(web=not self._startup_auto)
        self.statusBar().showMessage(
            f"{self._nick}: 누적 {len(matches)}경기(감독모드 전체)"
            + (f" · 새 경기 {new}건 저장" if new else ""))

    def _restore_view(self, page, saved_tabs) -> tuple[str, str | None]:
        """저장된 보기 → (메뉴, 탭). 다른 메뉴의 보던 탭도 여기서 한 번 되살린다(신호 없이 — 그리기는 열 때).
        1.x 이름은 OLD_PAGE_NAMES 로 새 자리에 · 없는 이름·숨긴 메뉴·없는 탭은 대시보드(E5)."""
        for menu, tabs in self._page_tabs.items():
            name = (saved_tabs or {}).get(self._tab_sid[menu])
            if isinstance(name, str):
                name = self.OLD_TAB_NAMES.get(menu, {}).get(name, name)
                tabs.set_current(name, emit=False)
        if not isinstance(page, str):
            return "대시보드", None
        if page in self.OLD_PAGE_NAMES:
            return self.OLD_PAGE_NAMES[page]
        if page not in self._page_index or page in config.HIDDEN_NAV_UNTIL_READY:
            return "대시보드", None
        tabs = self._page_tabs.get(page)
        return page, (tabs.current_name() if tabs is not None else None)

    # ── 렌더 ──────────────────────────────────────────────────────────
    def _slice(self) -> tuple[list[MatchSummary], list[dict]]:
        """빠른 범위(76)로 자른 시즌 경기 — RANGE_KEYS 화면만 쓴다. 표시 순서는 최신순 그대로다."""
        shown = core.window_of(self._matches, *self._range_spec())
        if len(shown) == len(self._matches):
            # 전체 — 상세를 id 로 다시 거르지 않는다(1만 판에서 매번 집합 대조). 옛 슬라이스처럼 새 목록으로(제자리 정렬 대비)
            return shown, list(self._details)
        ids = {m.match_id for m in shown}
        return shown, [d for d in self._details if d.get("matchId") in ids]

    # ── 보이는 화면만 그린다 ────────────────────────────────────────────
    # 예전엔 _render_all 이 메뉴 18개를 매번 다 그려 시즌 "전체"(1만 경기) 전환에 3.2~3.5초 동안
    # 창이 굳었다(2026-10-02 실측). 지금은 전부 '낡음'으로 표시하고 보이는 페이지만 그린 뒤,
    # 나머지는 그 메뉴를 열 때 그린다. 같은 그리기를 쓰는 메뉴는 같은 키를 쓴다(한 번 그리면 같이 깨끗).
    # 2.1.1 — 그리기 단위는 (메뉴, 탭). 키 → 그 키가 그리는 자리들. 한 키를 여러 자리가 쓰면(teamcolor · 한 함수가
    # 탭 여럿을 채우는 diagnosis·tactics) 자리를 여럿 적는다 — 그중 하나가 보이면 그린다.
    VIEW_OF_KEY = {
        "dashboard": [("대시보드", None)], "matches": [("경기 목록", None)], "opponents": [("상대 전적", "전적")],
        "opprank": [("상대 전적", "상대 순위")],
        "analysis": [("흐름 분석", None)], "period": [("기간별 성적", None)], "records": [("내 기록", None)],
        "playlog": [("플레이 기록", "세션"), ("플레이 기록", "경기 시간"), ("플레이 기록", "연패")],
        "review": [("시즌 돌아보기", None)],
        "clutch": [("승부처 분석", "선제골·역전")], "goalflow": [("승부처 분석", "리드·골 흐름")],
        "diagnosis": [("성적 진단", "상대·점유율"), ("성적 진단", "규율·불운")],
        "divstay": [("성적 진단", "등급 체류")],
        "luck": [("성적 진단", "운 범위")], "habits": [("성적 진단", "경기 습관")],
        "rewards": [("성적 진단", "FC 보상")], "poslevel": [("성적 진단", "자리별 수준")],
        "distcmp": [("성적 진단", "분포 대비")],
        "tactics": [("전술·경기 결과", "전술"), ("전술·경기 결과", "경기 결과"), ("전술·경기 결과", "패스 스타일")],
        "shotmap": [("슛 맵", "슛 맵")], "route": [("슛 맵", "공격 루트")],
        "players": [("선수 지표", "지표")], "rankercmp": [("선수 지표", "랭커 비교")],
        "finishing": [("선수 지표", "결정력")],
        "teamcolor": [("포지션별 최다 상대", "축구장"), ("상대 팀컬러", None)],
        "oppcards": [("포지션별 최다 상대", "카드별")], "rankmove": [("승률 그래프", "순위 변동")],
        "calendar": [("승률 그래프", "일별 기록")],
        "timeline": [("스쿼드·이적", "타임라인")], "trades": [("스쿼드·이적", "가계부")],
        "history": [("스쿼드·이적", "이력")], "arrivals": [("스쿼드·이적", "영입 전후")],
        "pricew": [("스쿼드·이적", "주간 시세")],
        "rankerpick": [("랭커 픽", "픽")], "recommend": [("랭커 픽", "추천")], "similar": [("랭커 픽", "비슷한 랭커")],
        "specup": [("랭커 픽", "스펙업 순서")],
        "ranktrend": [("랭킹 추이", "추이")], "metatrend": [("랭킹 추이", "메타 변화")],
        "elodist": [("랭킹 추이", "점수 분포")], "weekly": [("랭킹 추이", "주간 요약")],
        "predcheck": [("랭킹 추이", "예측 되짚기")], "rewards_rank": [("랭킹 추이", "보상")],
        "daywr": [("메타 분석", "하루 승률")], "tcboard": [("메타 분석", "팀컬러")],
        "valuebins": [("메타 분석", "구단가치")], "tiermeans": [("메타 분석", "구간 평균")],
        "wrelo": [("메타 분석", "승률→점수")], "traits": [("메타 분석", "포지션 특성")],
    }
    KEY_OF_VIEW = {view: key for key, views in VIEW_OF_KEY.items() for view in views}
    # 위 표 밖의 자리 — 이유 없이 빠진 자리는 조용히 안 그려진다(test_every_nav_page_has_a_renderer)
    VIEW_EXEMPT = {
        ("구단주 비교", None): "사용자가 [비교]를 눌러야 그립니다. 검색 결과에 묶이지 않습니다",
        ("승률 그래프", "등급"): "_render_all 이 늘 그린다(_render_grade_tab: 등급 계단·SC 기록, [점수·예측]의 _render_elo 도 거기서)",
        ("승률 그래프", "점수·예측"): "_render_elo 가 EloLoader·PredictWorker 결과로 그린다(검색 결과에 안 묶인다)",
        ("선수로 구단주 찾기", None): "사용자가 [찾기]를 눌러야 그립니다. 검색 결과에 묶이지 않습니다(구단주 비교와 같음)",
        ("산출 방법", None): "정적 글. 만들 때 한 번 채우고(methods.page_html) 검색 결과에 안 묶인다",
        ("소개", None): "정적 그림·글(INTRO_PAGES). 만들 때 한 번 채우고 검색 결과에 안 묶인다",
        ("강화 비용", None): "사용자가 [계산]을 눌러야 그립니다. 검색 결과에 묶이지 않습니다(구단주 비교와 같음)",
    }
    LAZY_RENDER = True  # 테스트가 "다 그려진 상태"를 볼 때만 끈다

    def _renderers(self) -> dict:
        """키 → 그리기. 범위 주석은 예전 _render_all 그대로 — 빠른 범위(_slice)에 갇히는 것과
        시즌 범위(self._matches)를 쓰는 것이 메뉴마다 다르다."""
        return {
            "dashboard": self._render_dashboard,
            "matches": lambda: self._render_matches(self._slice()[0]),
            "players": lambda: self._render_players(self._slice()[1]),
            "tactics": lambda: self._render_tactics(self._slice()[1]),
            # 시즌 범위 — 빠른 범위(100경기) 안에선 상대 대부분이 1번씩이라 상성이 안 드러난다.
            "opponents": lambda: self._render_opponents(self._matches),
            "opprank": self._render_opp_rank,   # 시즌 범위(self._details) × rank.db 의 N23 줄 — 그 시즌 동안만 있다
            # 팀컬러·포지션별 최다 상대도 시즌 범위 — 100경기면 팀컬러마다 1~2경기라 승률이 안 된다
            "teamcolor": lambda: self._render_teamcolor_tabs(*self._teamcolor_scope()),
            "period": self._render_period_page,   # 일·주·월 = 시즌 범위 · 시즌 = 누적 전체(시즌 필터 무시)
            "records": self._render_records,      # 88 — 늘 저장 전체(시즌 필터·빠른 범위 무관)
            "playlog": lambda: self._render_playlog(self._matches, self._details),   # 97 — 시즌 범위(경기 습관과 같다)
            "review": self._render_review,        # 97 조각 2 — 저장 전체에서 고른 시즌을 자른다(시즌 필터·빠른 범위 무관 · [내 기록] 과 같다)
            "clutch": lambda: self._render_clutch(self._details, self._matches),
            "goalflow": lambda: self._render_goal_flow(self._details),   # 시즌 범위(clutch 와 같다)
            "diagnosis": lambda: self._render_diagnosis(self._details),
            "divstay": lambda: self._render_divstay(self._details),   # 시즌 범위(diagnosis 와 같다)
            "luck": lambda: self._render_luck(self._matches),         # 시즌 범위 · 날 판정은 달력과 같은 calendar_days(66 U2)
            "habits": lambda: self._render_habits(self._matches),     # 시즌 범위
            "rewards": lambda: self._render_rewards(self._details),   # 시즌 범위(diagnosis 와 같다)
            "poslevel": self._render_poslevel,   # 50단계 C4 — 시즌 범위 무관(내 감독모드 최신 1000판 · 49 칩과 같은 창)
            "distcmp": self._render_distcmp,      # 97 X3 — 같은 창(칩과 같은 1000판) · 분포는 매번 fifa.db 에서
            "shotmap": self._render_shotmap,  # 빠른 범위
            "route": lambda: self._render_attack_route(self._slice()[1]),   # 빠른 범위(슛 맵과 같다)
            "finishing": lambda: self._render_finishing(self._slice()[1]),
            "rankercmp": lambda: self._render_ranker_compare(self._slice()[1]),  # 빠른 범위 — 랭커 요청은 카드 수만큼
            "analysis": self._render_analysis,  # 패턴 규칙이 표본을 크게 잡아야 한다 — 시즌 범위
            # 시즌 필터 무관 — 거래는 키 주인 것 전체, 힌트는 누적 최근 300경기. 가계부 합계만 시즌 범위(짝은 전체로 맞춘 뒤)
            "trades": self._render_trades,
            "timeline": self._render_timeline,  # 누적 전체 — 짝·보유 상태는 전체 이력으로 맞춘다
            "arrivals": self._render_arrivals,  # 누적 전체 — 앞뒤 판이 시즌을 넘는다
            "pricew": self._render_price_week,  # 검색 계정과 무관 — 표본 카드 시세(68 C6)
            "history": self._render_history,    # 57 K4 — 누적 전체(시즌 필터 무관) · 닉네임 줄은 내 계정만
            "rankerpick": self._render_ranker_pick,  # 랭커 쪽은 DB(받은 만큼) · "내 스쿼드"는 최근 경기
            "recommend": self._render_recommend,     # 후보는 DB(랭커 픽 · 내 상대) · "내 스쿼드"는 최근 경기
            "similar": self._render_similar,         # 110 R1 — rank.db 원본 × 단계표(작업 스레드가 읽어 넘김) · 내 포메이션은 최근 경기
            "specup": self._render_specup,           # 121 — 내 계정 기준 재료(작업 스레드가 읽어 넘김) · 검색 결과에 안 묶인다
            "ranktrend": self._render_rank_trend,    # rank.db 영구 집계 — 검색 결과에 안 묶인다
            "metatrend": self._render_meta_trend,    # rank.db 영구 집계(tier_counts) — 같은 이유
            "elodist": self._render_elo_dist,        # rank.db elo_hist + 검색 계정 ELO 선(EloLoader 결과)
            # 2.4.1 — rank.db 원본 14일(검색 결과에 안 묶임) · weekly·wrelo 는 검색 계정 한 줄을 더한다
            "daywr": self._render_day_wr, "tcboard": self._render_tc_board, "valuebins": self._render_value_bins,
            "tiermeans": self._render_tier_means, "wrelo": self._render_wr_elo, "weekly": self._render_weekly,
            "rankmove": self._render_rank_move,      # 검색 계정 · rank.db 원본
            "calendar": self._render_calendar,       # 55 D1 — 저장된 전체(시즌 필터 무시) · 기준선은 날마다 그 시즌
            "oppcards": self._render_opp_cards,      # 시즌 범위(팀컬러와 같다)
            "rewards_rank": self._render_reward_board,   # 57 K11 — rank.db fc_season × fc_games(남들) + 저장 경기(이 계정)
            "predcheck": self._render_predict_check,  # 50단계 B8 — fifa.db predictions × trade_state(내 계정 하나 · 검색 결과에 안 묶인다)
            "traits": self._render_position_traits,  # 32단계 — rank.db 대상 × fifa.db trait_squads(검색 결과에 안 묶인다)
        }

    def _render_all(self) -> None:
        self.lb_profile.setText(self._nick)
        self._refresh_range_labels()
        self._render_ranker()
        # 등급 탭은 늘 — 같이 부르는 _render_elo 가 [점수·예측] 을 채운다(빠뜨리면 그 탭이 조용히 빈다). 가볍다.
        self._render_grade_tab()
        self._ranker_failed, self._ranker_note = None, ""  # 새 데이터면 실패했던 랭커 요청도 다시 해 본다
        self._specup_reset()   # 121 — 새 경기면 지금 선발이 바뀔 수 있다
        self._dirty = set(self._renderers())
        self._launch_streak()
        if self.LAZY_RENDER:
            self._render_current_page()
        else:
            self._render_everything()

    def _current_page_name(self) -> str | None:
        idx = self.pages.currentIndex()
        return next((n for n, i in self._page_index.items() if i == idx), None)

    def _render_key(self, key: str | None) -> None:
        if key and key in self._dirty:
            self._dirty.discard(key)  # 먼저 지운다 — 그리다 예외가 나도 같은 화면에서 무한 반복하지 않게
            self._renderers()[key]()

    def _render_current_page(self) -> None:
        self._render_key(self.KEY_OF_VIEW.get(self._current_view()))

    def _render_everything(self) -> None:
        for key, fn in self._renderers().items():
            if key in self._dirty:
                self._dirty.discard(key)
                fn()

    def _invalidate(self, key: str) -> None:
        """그 키의 화면이 낡았다 — 그 키의 자리 중 하나가 보이고 있으면 바로, 아니면 열 때 그린다."""
        self._dirty.add(key)
        if not self.LAZY_RENDER or self._current_view() in self.VIEW_OF_KEY.get(key, ()):
            self._render_key(key)

    def _max_division_text(self) -> str | None:
        """지금 계정의 최고 티어 줄 — 기록이 없거나 등급 이름을 모르면(메타 실패) None.
        숫자("800")를 이름 대신 내지 않는다.

        넥슨 achievementDate 는 '처음'이 아니라 **가장 최근에** 그 티어로 올라선 경기의 시작 시각이고, 시즌마다
        초기화되지 않는다(2026-10-05 실측 9계정: 하루 네 번 슈챔 승급한 계정은 네 번째 경기 시각과 초 단위까지 같았고,
        2026 시즌엔 챔피언스인 계정의 값이 2025 시즌 5 날짜였다) — 그래서 '최근 달성일'이라고 쓴다."""
        info = self._max_division.get(self._ouid) if self._ouid else None
        name = self._division_names.get(info.get("division")) if info else None
        if not name:
            return None
        day = info.get("date") or ""
        if info.get("division") == core.SUPER_CHAMPION_DIVISION_ID:
            # 넥슨 값이 늦게 갱신된다(2026-10-19 실측: 10-18 에 일곱 번 올랐는데 넥슨은 07-05 그대로) — 저장된 경기의
            # 마지막 슈챔 진입이 더 늦으면 그 날짜(같은 정의 — division_entries 가 achievementDate 와 초 단위로 맞았다)
            entries = self._sc_entries()[0]
            if entries and f"{entries[-1]:%Y-%m-%d}" > day:
                day = f"{entries[-1]:%Y-%m-%d}"
        date = f" {day}" if day else ""
        return f"최고티어 최근 달성일{date}  [ {name} ]"

    def _render_ranker(self) -> None:
        """랭커 카드 — 챔피언스 이상일 때만 순위·구단가치·ELO 를 보여준다.

        그 등급 미만은 넥슨 데이터센터 1만 위 랭킹에도 거의 안 잡히고 값도
        의미가 약해서, 카드를 수수한 '구단주 정보'로 바꾸고 전적·등급만 보여준다.
        데이터센터가 감독모드 통산(오픈API 의 최근 3천 경기보다 많다)을 주므로
        랭커면 그 전적을 쓰고, 아니면(또는 조회 실패) 우리 집계로 대체한다.
        """
        c = self.card_ranker
        r = self._rank
        c.set_mode(self._is_champion, self._grade_name)
        lv = (r.level if r and r.level else self._basic.get("level", "-"))
        c.set_name(self._nick, lv)
        c.set_badge(self._badge_path or None)
        c.set_best(self._max_division_text())
        self._render_head_icons()

        if self._is_champion and r and r.ranked:
            c.set("순위", f"{r.rank:,}위", T.ACCENT)
            c.set("전적", r.record_text)   # 승률은 제목 줄로(값 줄이 길면 카드가 1280 폭을 넘긴다)
            c.set_caption("전적", r.win_rate)
            c.set("구단가치", r.team_value_text or NA)
            c.set("점수", f"{r.elo:g}" if r.elo is not None else NA)
            self._set_status(c.note)   # 78 ① — 출처 설명은 말풍선에만
            c.setToolTip("순위·구단가치·점수·통산전적은 넥슨 공식 데이터센터에서\n"
                         "가져옵니다(감독모드 랭킹, 매시각 갱신).")
        else:
            # 챔피언스 미만이거나, 랭커인데 랭킹 조회에 실패한 경우 — 우리 집계로.
            full = summarize(self._matches)
            c.set("전적", wdl_text(full.win, full.draw, full.lose))
            c.set_caption("전적", win_rate_text(full.win, full.draw, full.lose, full.mixed, short=True))
            # 챔피언스인데 여기로 왔다 = 넥슨 순위를 못 쓴다 — 출처가 바뀐 것을 한 줄로(78 ① 리뷰)
            self._set_status(c.note, "넥슨 순위에 없거나 읽지 못해 앱이 받은 경기로 셉니다" if self._is_champion else "")
            c.setToolTip("챔피언스 이상 등급에서만 넥슨 데이터센터 순위·구단가치·\n"
                         "점수를 보여줍니다. 전적은 앱이 받은 경기 기준입니다.\n" + win_rate_note(full.mixed))

    def _render_head_icons(self) -> None:
        """대시보드 머리(구단주 카드)의 주 포메이션 축구장 · 내 팀컬러 엠블럼 — 이미 아는 값에 그림만 붙인다.
        포메이션은 받지 않고 그리고, 엠블럼만 로더로 받는다(받기 전·실패면 숨김 — 빈 네모를 두지 않는다)."""
        c = self.card_ranker
        old = getattr(self, "_head_icon_loader", None)
        if old is not None and old.isRunning():
            old.cancel()   # 물러난 로더는 _icon_loaders 에 남아 종료 표가 기다린다
        self._head_icon_loader = None
        mine = core.formation_stats(self._details, self._ouid, of_opponent=False) if self._details and self._ouid else []
        if mine:
            t = mine[0]
            c.set_formation(formation_pixmap(t.formation, config.FORMATION_HEAD_PX, positions=t.positions),
                            f"주 포메이션 {t.formation}: {t.games}경기 ({self._scope_text()})")
        else:
            c.set_formation(None)
        label = self._team_colors.get(self._nick or "") or self._my_color(None) or ""
        key = self._emblem_map().get(label, "") if label else ""
        url = images.icon_url("emblem", key) if key else ""
        if not url:
            c.set_emblem(None)
            return
        tip = f"내 팀컬러 {label}"
        loader = IconLoader([("emblem", key, url)], self._icon_dir)
        loader.loaded.connect(lambda _k, _key, path, tp=tip: c.set_emblem(path, tp))
        loader.finished.connect(lambda ld=loader: self._icon_loaders.remove(ld) if ld in self._icon_loaders else None)
        self._head_icon_loader = loader
        self._icon_loaders.append(loader)
        c.set_emblem(None)   # 이전 계정의 엠블럼이 남지 않게 — 받아지면 다시 붙는다
        loader.start()

    def _load_meta_from_disk(self) -> None:
        """검색 전 그림 재료 — 시즌 배지 주소(seasonid)·등급 번호(division 원본 순서). 이미 받은 값이 있으면 덮지 않는다."""
        div = read_meta_on_disk(config.CACHE_DIR, "division")
        if div:
            self._division_meta = div
            if not self._division_names:
                self._division_names = {d["divisionId"]: d.get("divisionName", "") for d in div if "divisionId" in d}
        sea = read_meta_on_disk(config.CACHE_DIR, "seasonid")
        if sea and not self._seasons:
            self._seasons = {m["seasonId"]: m for m in sea if isinstance(m, dict) and "seasonId" in m}
        self._refresh_methods_page()

    def _division_icon_key(self, div_id):
        """등급 id → 등급 배지 키(CDN 번호). 모르면 None = 글자만."""
        return core.division_icon_index(div_id, self._division_meta)

    def _note_emblem(self, label: str, emblem: str) -> None:
        """team_colors 에서 읽은 (라벨, 엠블럼 키)를 적어 둔다 — 새로 알게 됐을 때만 합친 지도를 비운다."""
        if label and emblem and self._emblem_label.get(label) != emblem:
            self._emblem_label[label] = emblem
            self._emblem_cache = None

    def _emblem_map(self) -> dict[str, str]:
        """팀컬러 라벨 → 엠블럼 키. 출처 순서(앞이 이긴다): ① 팀컬러 목록 캐시(웹 데이터를 켜고 효과 창을 연 사람만 있다)
        ② fifa.db team_colors 에서 읽은 엠블럼(기본 설정 사용자의 유일한 출처 · 2.2.1 전에 받은 행은 비어 있다)
        ③ 랭킹 스냅숏(수집을 켠 사람만 — 이름이 겹치는 팀컬러·엠블럼이 둘인 이름은 거기서 이미 빠진다).
        표마다 읽지 않게 한 번 만들어 두고 바뀌는 길(_note_emblem · _invalidate_rank_views)에서만 비운다."""
        if self._emblem_cache is None:
            out: dict[str, str] = {}
            complete = True
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    rows, _fresh = store.load_teamcolor_meta(conn, datetime.now().date(), config.TEAMCOLOR_CACHE_DAYS)
                finally:
                    conn.close()
                for r in rows:
                    if r.get("emblem"):
                        out.setdefault(teamcolor.label(r["name"], r["emblem"]), r["emblem"])
            except Exception:
                complete = False   # 잠김 같은 일시 실패 — 이번엔 이 출처 없이 그리되 지도를 확정하지 않는다(다음에 다시 읽는다)
            for label, emblem in self._emblem_label.items():
                out.setdefault(label, emblem)
            for name, emblem in (self._rank_read(core.emblems_by_name) or {}).items():
                out.setdefault(name, emblem)
            if not complete:
                return out
            self._emblem_cache = out
        return self._emblem_cache

    def _refresh_emblems(self) -> None:
        """팀컬러 목록 캐시(지도의 첫째 출처)가 새로 저장됐을 수 있을 때 — 효과 창이 목록을 받은 뒤. 지도가 실제로 달라졌을 때만
        팀컬러 표를 다시 그린다(효과 창은 '더 보기'로도 여러 번 불려서, 매번 그리면 시즌 범위 표 렌더가 쌓인다)."""
        old = self._emblem_cache
        self._emblem_cache = None
        if self._emblem_map() != (old or {}):
            self._invalidate("teamcolor")

    def _emblem_cell(self, label: str, sort_key=None, emblem: str = ""):
        """팀컬러 칸 — 글자는 그대로 두고 엠블럼 키가 있으면 그림이 붙을 칸으로(IconCell). 모르면 글자만."""
        # 행이 아는 키라도 주소를 못 만드는 종류(rank.db 의 teamcolor/ 13행)면 지도로 넘어간다
        key = (emblem if images.icon_url("emblem", emblem) else "") or self._emblem_map().get(label, "")
        return IconCell(label, sort_key, key) if key else (label if sort_key is None else (label, sort_key))

    NAME_ICON = {"team_color": "emblem", "formation": "formation"}   # 메타 표 이름 칸의 그림 종류

    def _name_cell(self, kind: str, label: str):
        """메타 표 이름 칸 — 팀컬러는 엠블럼, 포메이션은 작은 축구장(묶음 이름 "4백" 등은 글자만)."""
        return self._emblem_cell(label) if kind == "team_color" else self._formation_cell(label)

    @staticmethod
    def _formation_cell(text: str, sort_key=None):
        """포메이션 칸 — 글자는 그대로, 그릴 수 있는 모양이면 작은 축구장이 붙을 칸으로(IconCell). "모름" 등은 글자만."""
        key = formation_key(text)
        return IconCell(text, sort_key, key) if key else (text if sort_key is None else (text, sort_key))

    @staticmethod
    def _cell(text: str, key=None, icon_key=None, name: str = ""):
        item = SortableItem(text, key)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if icon_key is not None:
            item.setData(ICON_KEY_ROLE, icon_key)   # 정렬을 켜기 전에 칸과 같이 — 순서로 짝짓지 않는다(PyQt 1)
        if name:
            item.setData(NAME_ROLE, name)
            item.setToolTip(name)
        return item

    def _fill(self, table: QTableWidget, rows: list[list],
             enable_sort: bool = True) -> None:
        """표를 다시 채운다.

        enable_sort=True 로 끝에서 setSortingEnabled(True)를 부르면, 이 표에
        이미 정렬 상태(헤더의 정렬 컬럼·방향)가 남아 있을 때 Qt 가 그 자리에서
        즉시 재정렬한다(문서화된 동작). 채우자마자 재정렬되면, 채운 직후 행
        순서를 그대로 믿고 색을 칠하거나 데이터를 붙이는 코드(선수 지표의
        _render_players)가 엉뚱한 행을 건드리게 된다 — 그래서 그런 후처리가
        있는 표는 enable_sort=False 로 두고, 후처리가 끝난 뒤 직접
        setSortingEnabled(True)를 불러야 한다.
        """
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                if isinstance(cell, IconCell):
                    table.setItem(r, c, self._cell(cell.text, cell.sort_key, cell.icon_key, cell.name))
                    continue
                text, key = cell if isinstance(cell, tuple) else (cell, None)
                table.setItem(r, c, self._cell(text, key))
        if enable_sort:
            table.setSortingEnabled(True)
        if isinstance(table, FitTableWidget):
            table.refit()
            self._start_icons(table)

    # ── 표 칸 그림(40단계) ──────────────────────────────────────────────
    def _start_icons(self, table: FitTableWidget) -> None:
        """_fill 끝 한 곳 — 등록된 열(set_icon_columns)의 칸 키를 훑어 로더를 띄운다. 표당 로더 하나가 모든 열을 받는다.
        표 칸 읽기는 여기(화면 스레드)서 끝내고 로더엔 평범한 목록만 넘긴다. 받기 전 모양은 글자 그대로(열 폭은 이미 잡혀 있다)."""
        cols = table.icon_columns
        if not cols:
            return
        old = getattr(table, "_icon_loader", None)
        if old is not None and old.isRunning():
            old.cancel()   # 물러난 로더는 _icon_loaders 에 남아 종료 표가 기다린다
        entries: dict[tuple, str] = {}
        drawn: set[str] = set()   # 포메이션은 받지 않고 그 자리에서 그린다(I5)
        for r in range(table.rowCount()):
            for c, kind in cols.items():
                item = table.item(r, c)
                key = item.data(ICON_KEY_ROLE) if item is not None else None
                if key is None or (kind, key) in entries:
                    continue
                if kind == "formation":
                    drawn.add(key)
                    continue
                url = images.icon_url(kind, key, self._seasons)
                if url:
                    entries[(kind, key)] = url
        for key in drawn:
            pm = formation_pixmap(key)
            if not pm.isNull():
                self._put_icon(table, "formation", key, QIcon(pm))
        if not entries:
            table._icon_loader = None
            return
        loader = IconLoader([(k, key, url) for (k, key), url in entries.items()], self._icon_dir)
        loader.loaded.connect(lambda kind, key, path, t=table: self._apply_icon(t, kind, key, path))
        loader.finished.connect(lambda ld=loader: self._icon_loaders.remove(ld) if ld in self._icon_loaders else None)
        table._icon_loader = loader
        self._icon_loaders.append(loader)
        loader.start()

    def _start_list_icons(self, view: CardListView) -> None:
        """줄 카드 목록(65 P4)의 그림 — 표의 _start_icons 와 같은 길(목록당 로더 하나 · 같은 주소 한 번 · 포메이션은 그린다).
        받은 그림은 (종류, 키) 표에 붙어 정렬·거르기가 바뀌어도 제 줄을 따라간다(CardListView)."""
        old = getattr(view, "_icon_loader", None)
        if old is not None and old.isRunning():
            old.cancel()   # 물러난 로더는 _icon_loaders 에 남아 종료 표가 기다린다
        entries = []
        for kind, key in sorted(view.icon_entries(), key=repr):
            if view.icon(kind, key) is not None:
                continue   # 이미 붙었다 — 다시 그릴 때마다 받지 않는다
            if kind == "formation":
                pm = formation_pixmap(key)
                if not pm.isNull():
                    view.put_icon(kind, key, pm)
                continue
            url = images.icon_url(kind, key, self._seasons)
            if url:
                entries.append((kind, key, url))
        if not entries:
            view._icon_loader = None
            return
        loader = IconLoader(entries, self._icon_dir)
        loader.loaded.connect(lambda kind, key, path, v=view: self._apply_list_icon(v, kind, key, path))
        loader.finished.connect(lambda ld=loader: self._icon_loaders.remove(ld) if ld in self._icon_loaders else None)
        view._icon_loader = loader
        self._icon_loaders.append(loader)
        loader.start()

    @staticmethod
    def _apply_list_icon(view: CardListView, kind: str, key, path: str) -> None:
        pm = QPixmap(path)
        if pm.isNull():
            Path(path).unlink(missing_ok=True)   # 깨진 캐시 — 지우고 그림 없이
            return
        if shiboken6.isValid(view):
            view.put_icon(kind, key, pm)

    @staticmethod
    def _apply_icon(table: FitTableWidget, kind: str, key, path: str) -> None:
        """받은 그림을 같은 키의 칸에 붙인다. 정렬 중인 열에 붙이면 매번 재정렬되어 큰 표가 멈춘다(실측 1만 행 1.4초) —
        붙이는 동안 정렬을 끈다. 아이콘은 칸에 붙어 따라가므로 켤 때 재정렬돼도 제 행에 남는다."""
        pm = QPixmap(path)
        if pm.isNull():
            Path(path).unlink(missing_ok=True)   # 깨진 캐시 — 지우고 글자만
            return
        MainWindow._put_icon(table, kind, key, QIcon(pm))

    @staticmethod
    def _put_icon(table: FitTableWidget, kind: str, key, icon: QIcon) -> None:
        try:
            cols = [c for c, k in table.icon_columns.items() if k == kind]
            sort_col = table.horizontalHeader().sortIndicatorSection()
            resort = table.isSortingEnabled() and sort_col in cols
            if resort:
                table.setSortingEnabled(False)
            for r in range(table.rowCount()):
                for c in cols:
                    item = table.item(r, c)
                    if item is not None and item.data(ICON_KEY_ROLE) == key:
                        item.setIcon(icon)
            if resort:
                table.setSortingEnabled(True)
        except RuntimeError:
            pass   # 표가 이미 지워졌다 — 늦게 온 그림은 버린다

    def _grade_badges(self, filler: str) -> None:
        """GRADE_BADGE_COLUMNS 의 표에 배지 대리자 + 열 여백(배지 좌우 PAD — refit 이 계속 쓴다)."""
        attr, cols = self.GRADE_BADGE_COLUMNS[filler]
        table = getattr(self, attr)
        for c in cols:
            table.setItemDelegateForColumn(c, GradeBadgeDelegate(table))
        table.set_content_widths({c: 2 * GradeBadgeDelegate.PAD for c in cols})

    @staticmethod
    def _fit_columns_to_content(table: FitTableWidget,
                                extra: dict[int, int] | None = None) -> None:
        """열별 추가 여백(아이콘이 같이 나오는 열 등)을 주고 다시 맞춘다.
        폭 계산·창 폭에 안 맞을 때 글꼴 축소는 FitTableWidget 이 한다 — 여백이
        없는 표는 _fill 이 끝에서 refit() 하므로 부를 필요가 없다."""
        table.set_content_widths(extra)

    def _opp_score_cell(self, data, match_id: str):
        """57 K3 상대 점수 칸 — 원본이 남은 경기는 정확한 점수·순위, 그보다 옛 경기는 N23 순위 구간, 모르면 "-"."""
        got = (data.opp_scores or {}).get(match_id)
        if got is not None:
            elo = f"{got.elo:,.0f} · " if got.elo is not None else ""   # "점" 없이 — 열 13개가 1280 폭에 들어가게(머리 툴팁이 단위)
            return (f"{elo}{got.rank:,}위", got.rank)
        band = (data.opp_bands or {}).get(match_id)
        if band in config.OPP_RANK_BANDS:
            return (core.opp_rank_label(band), band + 0.5)   # 정확한 순위보다 뒤로(같은 상한이면)
        return ("-", 10 ** 9)

    MARK_TEXT = dict(config.MATCH_MARKS)    # 표시 코드 → 화면 글자(끊김 · 연습)

    def _match_card(self, m: MatchSummary, scores, h2h: dict, tags: dict | None = None) -> MatchCard:
        color = self._team_colors.get(m.opponent) or ""
        value = self._team_values.get(m.opponent)
        s = h2h.get(m.opponent)
        emblem = self._emblem_cell(color, color) if color else None
        return MatchCard(
            match_id=m.match_id, date_text=m.date_text, result=m.result,
            score=f"{m.my_goals} : {m.opp_goals}",
            shootout=f"승부차기 {m.my_shootout}:{m.opp_shootout}" if m.is_shootout else "",
            opponent=m.opponent,
            division_key=self._division_icon_key(m.opp_division),   # 그 경기 때 상대 등급
            opp_pad=m.opp_pad,
            stats=(("점유", f"{m.possession}%"), ("슛", f"{m.shoot_effective}/{m.shoot_total}"),
                   ("패스", f"{m.pass_rate:.0f}%"), ("평점", f"{m.rating:.2f}")),
            color=color, emblem_key=emblem.icon_key if isinstance(emblem, IconCell) else None,
            value_text=short_bp(value) if value else "",   # 짧게(110억) — 정확한 값은 [상대 팀컬러] 줄의 말풍선
            h2h_text=wdl_text(s.win, s.draw, s.lose) if s else "",
            opp_score=self._opp_score_cell(scores, m.match_id)[0] if scores is not None else None,
            when=m.match_date, goal_diff=m.my_goals - m.opp_goals, rating=m.rating,
            records=tuple((tags or {}).get(m.match_id, ())),
            mark=self.MARK_TEXT.get(self._notes.marks.get(m.match_id, ""), ""), memo=self._notes.memos.get(m.match_id, ""))

    def _render_matches(self, matches: list[MatchSummary]) -> None:
        """경기 목록(65 M2) — 카드를 만들고(최신순) 고른 정렬로 보인다. 상대 점수 칸은 점수가 왔을 때만(관문·내 계정)."""
        elo = self._elo.get(self._ouid) if self._ouid else None
        scores = elo if elo is not None and elo.opp_scores is not None else None
        h2h = {s.nickname: s for s in opponent_stats(self._matches)}   # 시즌 범위(상대 전적 탭과 같다)
        tags = core.records_by_match(self._records())   # 88 C1 — 저장 전체 업적(빠른 범위와 무관)
        self._match_cards = [self._match_card(m, scores, h2h, tags) for m in matches]
        self._refresh_match_color_options()
        self._apply_match_filter()        # 거르기 조건을 먼저 — 줄은 아래 한 번만 채운다
        self._show_match_cards()
        self._start_list_icons(self.match_list)

    def _on_match_double_clicked(self, index) -> None:
        card = index.data(ROW_ROLE) if index.isValid() else None
        if card is None:
            return
        detail = next((d for d in self._details if d.get("matchId") == card.match_id), None)
        if detail is not None:
            self._show_match_detail(detail, tab="스쿼드", side="opp")

    @staticmethod
    def _blend(base_hex: str, target_hex: str, mix: float) -> QColor:
        return QColor(T.blend(base_hex, target_hex, mix))

    def _render_rival(self) -> None:
        """F4 라이벌 카드 — 이름 · 전적 · 지금 연속 · 최다 점수 차 · 첫·마지막 만남. 숫자 강조는 좋음 초록 · 나쁨 빨강."""
        r = self._rival()
        self.card_rival.setVisible(r is not None)
        if r is None:
            return
        self.card_rival.value.setText(r.nickname)   # set() 은 숫자가 든 글을 굴린다(86 C3) — 닉네임 숫자가 굴러가면 안 된다
        kind, n = r.streak
        col = T.GOOD if kind == "승" else T.LOSE if kind == "패" else T.TEXT_DIM
        sc = "{}&nbsp;:&nbsp;{}".format   # 점수 안에서 줄이 안 나뉘게(150% 실화면에서 "0 :" / "3" 으로 쪼개졌다)
        lines = [f"{r.games:,}경기 {wdl_text(r.win, r.draw, r.lose)} · 득실 {sc(f'{r.goals_for:,}', f'{r.goals_against:,}')}"]
        bits = [f"지금 <b style='color:{col}'>{n}연{kind}</b>" if kind in ("승", "패") and n > 1
                else f"지난 경기 <b style='color:{col}'>{kind}</b>" if kind else ""]
        if r.best_win:
            bits.append(f"가장 크게 이긴 경기 <b style='color:{T.GOOD}'>{sc(*r.best_win)}</b>")
        if r.worst_loss:
            bits.append(f"가장 크게 진 경기 <b style='color:{T.LOSE}'>{sc(*r.worst_loss)}</b>")
        lines.append(" · ".join(b for b in bits if b))
        if r.first and r.last:
            lines.append(f"처음 만난 날 {r.first:%Y-%m-%d} · 마지막 {r.last:%Y-%m-%d}")
        self.card_rival.set_sub("<br>".join(lines))
        self.card_rival.setToolTip(f"저장한 경기 전체에서 가장 많이 만난 상대입니다. 위 필터와 시즌 선택은 반영하지 않습니다.\n"
                                   f"닉네임이 같은 경기끼리 묶습니다.")

    def _render_opponents(self, matches: list[MatchSummary]) -> None:
        # 57 K1 — 필터 칸을 지금 범위로 다시 채우고(고른 값은 남으면 유지) 경기를 거른 뒤 상대별로 센다
        forms = self._match_formations()
        counts: dict[str, int] = {}
        for m in matches:
            f = forms.get(m.match_id)
            if f is not None:
                counts[f] = counts.get(f, 0) + 1
        self._refill_combo(self.cb_opp_form, [(f"{core.formation_label(f)} ({n})", f)
                                              for f, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))])
        bins = self._opp_value_bins()
        self._refill_combo(self.cb_opp_value, [(self._bin_label(b), i) for i, b in enumerate(bins)]
                           + ([(self.OPP_VALUE_UNKNOWN, -1)] if bins else []))
        self.lb_opp_value.setVisible(bool(bins))   # rank.db 가 없으면 칸을 못 정한다 — 숨김
        self.cb_opp_value.setVisible(bool(bins))
        vbin = self.cb_opp_value.currentData() if bins else None
        picked = core.filter_matches(
            matches, self._opp_game_count(), self.cb_opp_form.currentData(), lambda m: forms.get(m.match_id),
            vbin, lambda nick: core.bin_of_value(bins, self._team_values.get(nick)))
        by_id = {d.get("matchId"): d for d in self._details}
        self._opp_picked_details = [by_id[m.match_id] for m in picked if m.match_id in by_id]   # 최신순 그대로
        # 승률 카드·"(±차)" 기준 — 필터에 걸린 경기 전체(그 줄 포함) · 같은 식(E1 — 승÷전체 그대로)
        mixed = core.mixed_of_matches(picked)
        w, d, lo = core.wdl(picked)
        self.card_opp_rate.set(win_rate_text(w, d, lo, mixed, short=True))
        self.card_opp_rate.set_sub(f"{len(picked):,}경기")
        self.opp_rate_bar.set_counts(w, d, lo, core.is_weak(core.rated(w, d, lo, mixed), core.MIN_COND))
        self._render_rival()
        group = self.cb_opp_group.currentData() or "owner"
        if group == "formation":
            rows = self._opp_formation_rows(self._opp_picked_details, (w, d, lo))
        elif group == "color":
            rows = self._opp_color_rows(picked)
        else:
            rows = self._opp_owner_rows(picked, core.win_pct(w, d, lo, mixed), core.rated(w, d, lo, mixed))
        if self.chk_opp_min.isChecked():
            k = self.cb_opp_min.currentData() or 1
            rows = [r for r in rows if r.games >= k]
        self._opp_rows = rows
        sorts = [s for s in RATE_SORTS if group == "owner" or s[0] != "recent"]   # 묶음 줄엔 최근 경기가 없다
        keep = self.cb_opp_sort.currentData()
        self.cb_opp_sort.blockSignals(True)
        self.cb_opp_sort.clear()
        for key, text in sorts:
            self.cb_opp_sort.addItem(text, key)
        i = self.cb_opp_sort.findData(keep)
        self.cb_opp_sort.setCurrentIndex(max(0, i))
        self.cb_opp_sort.blockSignals(False)
        self._set_status(self.lb_opponent_note, self._opponent_note_text(len(picked), len(matches)))
        self._show_opp_rows()
        self._apply_opponent_filter()
        self._start_list_icons(self.opp_list)

    def _show_opp_rows(self) -> None:
        self.opp_list.set_rows(sort_rate_rows(self._opp_rows, self.cb_opp_sort.currentData() or "games"))
        self._refresh_opp_note_button()

    @staticmethod
    def _rate_row(label: str, win: int, draw: int, lose: int, mixed: bool, base: float | None,
                  games: int | None = None, min_n: int | None = None, **kw) -> RateRow:
        """승률 줄 하나 — 표본 흐림(is_weak · rated 분모) · 기준 대비는 표본이 될 때만(E2).
        games 를 주면 경기 수는 그 값(집계가 "오류" 경기까지 센다 — 표 시절 '전적' 열과 같은 수).
        min_n 은 흐림 기준(기본 core.MIN_COND — [상대 팀컬러]는 config.TEAMCOLOR_MIN_GAMES · 75)."""
        n = core.rated(win, draw, lose, mixed)
        weak = core.is_weak(n, core.MIN_COND if min_n is None else min_n)
        rate = core.win_pct(win, draw, lose, mixed)
        return RateRow(label, win, draw, lose, win_rate_text(win, draw, lose, mixed, short=True), rate,
                       None if weak or base is None else rate - base, weak=weak,
                       sample=sample_text(n, mixed) if weak else "", rated=n,
                       other=max(0, (games or 0) - win - draw - lose), **kw)

    def _opp_owner_rows(self, picked: list[MatchSummary], base: float, base_rated: int) -> list[RateRow]:
        first: dict[str, int] = {}
        for i, m in enumerate(picked):
            first.setdefault(m.opponent, i)
        # 닉네임 없는 상대(NO_NICK)는 서로 다른 사람이 한 줄로 뭉쳐 "한 상대" 처럼 보인다 — 줄에서만 빼고(승률 카드·기준은
        # 그대로 전체) 머리 글에 경기 수를 적는다(67 R12)
        stats = opponent_stats(picked)
        ouids = self._opp_ouids() if self._notes.opp else {}     # 109 F1 — 상대 메모·태그를 줄 글에 붙인다
        return [self._rate_row(s.nickname, s.win, s.draw, s.lose, s.mixed, base if base_rated else None, s.games,
                               sub=(f"득 {s.avg_goals_for:.2f} · 실 {s.avg_goals_against:.2f} · 최근 {s.last_date}"
                                    + self._note_suffix(ouids.get(s.nickname, ""))),
                               icon=("division", self._division_icon_key(s.opp_division)),   # 가장 최근 경기 때 상대 등급
                               key=s.nickname, recent=first.get(s.nickname, 0))
                for s in stats if s.nickname != core.NO_NICK]

    def _opp_formation_rows(self, details: list[dict], wdl: tuple[int, int, int]) -> list[RateRow]:
        stats = core.formation_stats(details, self._ouid or "")
        mixed = stats[0].mixed if stats else False   # 묶음마다 식 한 번 — 기준도 같은 식으로
        base = core.win_pct(*wdl, mixed) if core.rated(*wdl, mixed) else None
        rows = []
        for f in stats:
            pm = formation_pixmap(f.formation, positions=f.positions)
            if not pm.isNull():
                self.opp_list.put_icon("formation", f.formation, pm)   # 자리 점은 이 묶음의 실제 자리 — 받기 전에 붙인다
            rows.append(self._rate_row(core.formation_label(f.formation), f.win, f.draw, f.lose, f.mixed, base,
                                       f.games, icon=("formation", f.formation), key=f.formation))
        return rows

    def _opp_color_rows(self, picked: list[MatchSummary]) -> list[RateRow]:
        """상대 팀컬러별 — [상대 팀컬러]와 같은 근사(상대의 지금 팀컬러 · 찾아진 상대만) · 기준도 같은 함수."""
        mixed = core.team_color_mixed(picked, self._team_color_of)
        base_n, base = core.team_color_baseline(picked, self._team_color_of, mixed)
        rows = []
        for s in core.team_color_stats(picked, self._team_color_of, team_value_of=self._team_values.get, mixed=mixed):
            cell = self._emblem_cell(s.team_color)
            rows.append(self._rate_row(s.team_color, s.win, s.draw, s.lose, s.mixed, base if base_n else None, s.games,
                                       sub=f"상대 {len(s.opponents):,}명",
                                       icon=("emblem", cell.icon_key) if isinstance(cell, IconCell) else (),
                                       key=s.team_color))
        return rows

    def _on_opponent_double_clicked(self, index) -> None:
        row = index.data(ROW_ROLE) if index.isValid() else None
        if row is None or self.cb_opp_group.currentData() != "owner":
            return
        nickname = row.key
        # 목록과 같은 범위 — K1 필터를 거친 경기(5판 [중] — 예전엔 시즌 범위 전체에서 찾았다)
        detail = core.latest_match_with(self._opp_picked_details, self._ouid, nickname)
        if detail is None:
            QMessageBox.information(
                self, "경기 상세",
                f"{self._scope_text()} 안에서 이 상대와 붙은 경기를 찾지 못했습니다.")
            return
        self._show_match_detail(detail, tab="스쿼드", side="opp")   # 지금까지와 같은 첫 화면 — 그 상대 스쿼드

    def _season_name(self, sp_id: int) -> str:
        info = self._seasons.get(core.season_id_of(sp_id))
        return info.get("className", "-") if info else "-"

    def _position_opp_rows(self, players: list[core.PositionOpponent]) -> list[list]:
        return [[p.position, IconCell(f"{p.name} ({self._season_name(p.sp_id)})", None, core.season_id_of(p.sp_id)),
                (str(p.count), p.count), (f"{p.rate:.1f}%", p.rate)]
               for p in players]

    @staticmethod
    def _tint_position_rows(table: QTableWidget,
                            players: list[core.PositionOpponent]) -> None:
        """스쿼드 화면(PitchWidget)과 같은 라인 색상으로 행 전체를 물들인다."""
        for r, p in enumerate(players):
            bg = MainWindow._blend(T.PANEL, PitchWidget._accent_for(p.pos_code), 0.28)
            for c in range(table.columnCount()):
                item = table.item(r, c)
                if item:
                    item.setBackground(bg)
                    item.setForeground(QColor(T.TEXT))
            # "선수"(1번) 열에 spId 를 붙여 더블클릭 시 선수 카드를 열 수 있게 한다.
            name_item = table.item(r, 1)
            if name_item:
                name_item.setData(Qt.ItemDataRole.UserRole, p.sp_id)

    def _on_player_cell_double_clicked(self, item) -> None:
        """선수 지표·포지션별 최다 상대 표 공용 핸들러 — "선수"(1번) 열에
        UserRole 로 붙여둔 spId 를 읽어 상대 스쿼드 화면과 같은 선수 카드
        다이얼로그를 연다."""
        table = item.tableWidget()
        name_item = table.item(item.row(), 1)
        sp_id = name_item.data(Qt.ItemDataRole.UserRole) if name_item else None
        if isinstance(sp_id, int):
            self._show_player_info(sp_id)

    def _position_pick_empty(self, text: str) -> None:
        """팀컬러를 안 골랐거나 상대 기록이 없다 — 칩·축구장·표를 비우고 안내 한 줄만."""
        self._retire_loaders(self._position_pitch_loaders)
        self._position_pitch_loaders = []
        self._clear(self.row_position_forms)
        self._clear(self.box_position_pitch)
        self.box_position_pitch.addStretch(1)   # 빈 칸이 늘어나 위 줄들이 위쪽에 모이게 — 없으면 남는 높이가 줄 사이로 흩어진다
        self._fill(self.tbl_position_opp, [], enable_sort=False)
        self._set_status(self.lb_position_hint, text)

    @staticmethod
    def _formation_names(forms: list[core.FormationUsage]) -> dict[str, str]:
        """{줄 키: 화면 글자} — 빈 줄을 뺀 글자가 같은(줄 구성만 다른: 4-1-4-1-0 · 4-1-4-0-1) 포메이션은 줄 키를 그대로 써서 가른다.
        실데이터 6천 경기에서 같은 글자 묶음이 12개 나왔다(4-1-2-3 은 키 4개)."""
        labels = [f.label for f in forms]
        return {f.formation: (f.label if labels.count(f.label) == 1 else f.formation) for f in forms}

    def _fill_position_chips(self, forms: list[core.FormationUsage]) -> None:
        """사용 많은 순 칩 — 고른 것이 눌린 모양."""
        self._clear(self.row_position_forms)
        names = self._formation_names(forms)
        for f in forms:
            btn = QPushButton(f"{names[f.formation]}  {f.rate:.0f}% · {f.games}경기")
            btn.setObjectName("pageTab")
            btn.setCheckable(True)
            btn.setChecked(f.formation == self._posopp_formation)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, key=f.formation: self._on_position_formation_clicked(key))
            self.row_position_forms.addWidget(btn)
        self.row_position_forms.addStretch(1)

    def _render_position_opponents(self, details: list[dict]) -> None:
        color = self.cb_position_color.currentText()
        if not color or color == self.POSITION_COLOR_NONE:
            # 78 ① — 늘 떠 있던 "※ 먼저 불러와야" 안내를 아는 팀컬러가 하나도 없을 때(빈 이유)로만
            self._position_pick_empty(self.POSITION_NEED_COLORS if not any(self._team_colors.values())
                                      else self.POSITION_HINT_EMPTY)
            return
        nicknames = None
        if color != self.POSITION_COLOR_ALL:
            nicknames = {nick for nick, c in self._team_colors.items() if c == color}
        forms = core.opponent_formations(details, self._ouid, nicknames)[:max(1, config.POSITION_OPP_FORMATIONS)]
        if not forms:
            self._position_pick_empty("표시할 상대 기록이 없습니다.")
            return
        if self._posopp_formation not in {f.formation for f in forms}:
            self._posopp_formation = forms[0].formation   # 가장 많이 쓴 포메이션을 먼저 보여 준다
        self._fill_position_chips(forms)
        players = core.opponent_position_players(
            details, self._ouid,
            name_of=lambda i: self._names.get(i, str(i)),
            pos_name=lambda p: self._positions.get(p, str(p)),
            nicknames=nicknames, formation=self._posopp_formation)
        chosen = next(f for f in forms if f.formation == self._posopp_formation)
        lineup_games = max((p.total for p in players), default=0)
        who = "모든 상대" if color == self.POSITION_COLOR_ALL else "이 팀컬러 상대"
        self._set_status(self.lb_position_hint,
            f"{self._formation_names(forms)[chosen.formation]}: {who} {chosen.total}경기 중 {chosen.games}경기 · "
            f"그중 가장 흔한 자리 구성 {lineup_games}경기 기준")
        # enable_sort=False 로 채우고 이 표는 정렬 자체를 계속 꺼 둔다(위
        # setSortingEnabled(False) 참고) — 공격→미들→수비→GK 순서·줄별 색이
        # 이 표의 핵심이라 헤더 클릭 정렬이 그 순서를 흐트러뜨리면 안 된다.
        self._fill(self.tbl_position_opp, self._position_opp_rows(players),
                  enable_sort=False)
        self._tint_position_rows(self.tbl_position_opp, players)
        self._render_position_pitch(players)

    def _render_position_pitch(self, players: list[core.PositionOpponent]) -> None:
        """⑨ 축구장 — 자리마다 칩 하나(강화는 여러 개가 섞여 비운다 · 시세 줄 자리에 만난 횟수). 카드 정보는 안 읽는다
        (강화가 없어 OVR·시세를 못 정한다 — 요청 0). 얼굴·시즌 아이콘만."""
        self._retire_loaders(self._position_pitch_loaders)
        self._position_pitch_loaders = []
        self._clear(self.box_position_pitch)
        if not players:
            lb = QLabel("표시할 상대 기록이 없습니다.")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            self.box_position_pitch.addWidget(lb)
            return
        cards = [PitchCard(p.pos_code, p.position, f"{p.name} ({self._season_name(p.sp_id)})", p.sp_id,
                           note=f"{p.count}회 · {p.rate:.0f}%") for p in players]
        pitch = PitchWidget(self._pitch_rows(cards), band=False)
        pitch.player_clicked.connect(lambda sid: self._show_player_info(sid))
        self.box_position_pitch.addWidget(pitch)
        self._position_pitch_loaders = self._start_pitch_loaders(pitch, card_info=False)

    # ── 팀컬러 (근사치 — top 10,000 랭커 안에서 찾아지는 상대만) ──────────
    def _team_color_of(self, nickname: str) -> str | None:
        return self._team_colors.get(nickname) or None

    @staticmethod
    def _teamcolor_weak(s) -> str:
        """흐림 사유(빈 문자열 = 흐리지 않음) — 표본 흐림 규칙(1.2.1) + 상대 수(한 사람과의 반복 대전이 승률을 끌고 가지
        않게) + "(구분 전)"(같은 이름의 두 팀컬러를 합친 값이라 해석할 수 없다)."""
        if teamcolor.is_unsplit(s.team_color):
            return "예전에 읽은 상대라 같은 이름의 두 팀컬러를 아직 못 가른 경기입니다. 두 팀컬러를 합친 값입니다."
        if core.is_weak(s.rated, config.TEAMCOLOR_MIN_GAMES) or len(s.opponents) < config.TEAMCOLOR_MIN_OPPONENTS:
            unit = "판" if s.mixed else "경기"
            return (f"{sample_text(s.rated, s.mixed)}{'' if s.mixed else '경기'} · 상대 {len(s.opponents)}명 · "
                    f"기준({config.TEAMCOLOR_MIN_GAMES}{unit} · 상대 {config.TEAMCOLOR_MIN_OPPONENTS}명) 미만이라 크게 흔들립니다.")
        return ""

    def _render_teamcolor_tabs(self, matches: list[MatchSummary],
                               details: list[dict]) -> None:
        # 표 줄과 "평균 대비" 기준이 같은 식 — 팀컬러를 아는 경기 범위로 한 번
        mixed = core.team_color_mixed(matches, self._team_color_of)
        stats_all = core.team_color_stats(matches, self._team_color_of,
                                        team_value_of=self._team_values.get, mixed=mixed)
        base_n, base_rate = core.team_color_baseline(matches, self._team_color_of, mixed)
        min_games = self._teamcolor_min_games()   # 기본 = 흐림 기준(TEAMCOLOR_MIN_GAMES) — 같은 분모(rated)로 걸러야 흐림과 안 갈린다
        stats_list = [s for s in stats_all if not core.is_weak(s.rated, min_games)]
        keep = self._tc_keep()
        shown_n = len(stats_list)
        if keep is not None:
            stats_list = [s for s in stats_list if keep(s.team_color)]
        weak = [self._teamcolor_weak(s) for s in stats_list]
        # 승률 줄(65 매치업 꼴 · 67 R3). 기준 대비는 표본이 될 때만 · 흐린 줄은 어느 정렬이든 아래(옛 표의 sink)
        # 팀가치(77 B — 옛 [팀컬러 랭킹] 열)는 보조 글에 평균 · 최저~최고, 정확한 값은 말풍선
        fv = ranker.format_team_value
        rate_rows = []
        for s, why in zip(stats_list, weak):
            cell = self._emblem_cell(s.team_color)
            if s.avg_value is not None:
                value_sub = f"평균 {fv(s.avg_value)} · {fv(s.min_value)} ~ {fv(s.max_value)}"
                value_tip = (f"팀가치(아는 상대 {len(s.team_values)}명): 평균 {fv(s.avg_value)}"
                             f" · 최저 {fv(s.min_value)} · 최고 {fv(s.max_value)}")
            else:
                value_sub = value_tip = "팀가치 모름"
            r = self._rate_row(s.team_color, s.win, s.draw, s.lose, s.mixed, base_rate if base_n else None, s.games,
                               sub=f"상대 {len(s.opponents):,}명 · {value_sub}", min_n=config.TEAMCOLOR_MIN_GAMES,
                               icon=("emblem", cell.icon_key) if isinstance(cell, IconCell) and cell.icon_key else (),
                               key=s.team_color, value=s.avg_value, tip=value_tip)
            if why:
                r.weak, r.diff, r.tip = True, None, f"{why}\n{value_tip}"
                r.sample = r.sample or ("구분 전" if teamcolor.is_unsplit(s.team_color) else f"상대 {len(s.opponents)}명")
            rate_rows.append(r)
        self._tc_rate_rows = rate_rows
        self._show_tc_rate_rows()
        self._start_list_icons(self.tc_rate_list)
        # 새로 알게 된 팀컬러가 있으면 "포지션별 최다 상대" 필터 목록도 같이 넓힌다.
        self._refresh_position_color_options()
        self._render_position_opponents(details)
        opps = {m.opponent for m in matches if m.opponent}
        known = sum(1 for n in opps if self._team_colors.get(n))
        unit = "판" if mixed else "경기"
        for lb in self._teamcolor_min_units:
            lb.setText("승패 판 이상만" if mixed else "경기 이상만")
            lb.setToolTip(win_rate_note(mixed))
        # 78 ① — 평소 설명(범위·반영 인원·평균 대비 기준·구분 전)은 지웠고 줄이 빠진 이유만
        notes = ["팀컬러를 아는 상대가 없습니다"] if opps and not known else []
        if len(stats_all) > shown_n:
            notes.append(f"최소 {'승패 ' if mixed else ''}{min_games}{unit} 미만 {len(stats_all) - shown_n}종 숨김")
        if shown_n > len(stats_list):
            notes.append(f"종류·비주류 거르기로 {shown_n - len(stats_list)}종 숨김")
        for lb in self._teamcolor_note_labels:
            self._set_status(lb, " · ".join(notes))

    def _show_tc_rate_rows(self) -> None:
        rows = sort_rate_rows(self._tc_rate_rows, self.cb_tc_rate_sort.currentData() or "games")
        rows.sort(key=lambda r: r.weak)   # 흐린 줄은 매치수 순에서도 아래(옛 표 sink — 안정 정렬이라 순서는 그대로)
        self.tc_rate_list.set_rows(rows)
        self.btn_tc_rate_info.setEnabled(False)   # 다시 채우면 고른 줄이 사라진다

    def _open_teamcolor_effect(self, label: str) -> None:
        """팀컬러 정보 창을 여는 한 자리(67 R1 목록 · R3 내 상대 두 탭 — 같은 창 하나)."""
        if self._teamcolor_dialog is None:
            self._teamcolor_dialog = TeamColorDialog(self)
        self._teamcolor_dialog.open_label(label)

    def _invalidate_teamcolor(self, partial: bool = False) -> None:
        """팀컬러를 새로 읽었다 — 팀컬러 화면과 [카드별](팀컬러 필터 목록·걸러진 표).
        partial(받는 중 2초마다)이면 경기 목록·상대 전적은 건너뛴다 — 시즌 '전체' 1만 경기 목록은 한 번 그리는 데 약 2초라
        (57 ① 리뷰 실측) 받는 동안 창이 굳는다. 그 둘은 다 받은 뒤(_on_teamcolor_finished) 한 번."""
        self._invalidate("teamcolor")
        self._invalidate("oppcards")
        if not partial:
            self._invalidate("matches")     # 57 K3 — 상대 팀컬러·구단가치 열
            self._invalidate("opponents")   # 57 K1 — 상대 구단가치 필터
        self._refresh_match_color_options()   # 경기 목록 상대 팀컬러 필터(55 F2) — 가볍다(콤보만)

    def _teamcolor_scope(self) -> tuple[list[MatchSummary], list[dict]]:
        """팀컬러 두 탭·포지션별 최다 상대가 세는 범위 — 빠른 범위가 아니라 시즌 콤보.

        빠른 범위(100경기)면 상대 98명을 거의 한 번씩만 만나 팀컬러마다 1~2경기라
        승률이 안 된다(2026-10-02 실측). 시즌이면 2천 경기가 넘는다."""
        return self._matches, self._details

    def _load_cached_team_colors(self, nicknames: set[str]) -> None:
        missing = sorted(n for n in nicknames if n not in self._team_colors)
        if not missing:
            return
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                for nick, (color, value, emblem) in store.load_team_colors(conn, missing).items():
                    self._team_colors[nick] = teamcolor.label(color, emblem)
                    self._note_emblem(self._team_colors[nick], emblem)
                    self._team_values[nick] = value
            finally:
                conn.close()
        except Exception:
            pass  # DB 캐시를 못 읽어도 네트워크 조회로 계속 진행

    def _on_fetch_team_colors(self, *, web: bool = True) -> None:
        """검색이 끝나면 자동으로도 호출된다(_on_loaded) — DB 캐시(TTL 7일)
        에 있는 상대는 그걸로 채우고, 정말 처음 보거나 캐시가 오래된 상대만
        넥슨 데이터센터에서 새로 긁는다.

        범위는 시즌 콤보(_teamcolor_scope). 새로 읽을 상대가 랭킹 목록 페이지 수
        (ranker.RANK_PAGES)보다 많으면 상대마다 검색하는 대신 1만 위 목록을 통째로
        읽는다 — 요청이 적고(실측 시즌 1,491명 158초 vs 목록 49초), 한 번 읽으면 이 계정의
        다른 시즌 상대까지 다 채워져 시즌을 바꿔도 다시 안 읽는다. 적으면(평소 — 그날
        새로 만난 상대) 그 상대만 검색하는 쪽이 싸다."""
        if self._teamcolor_loader and self._teamcolor_loader.isRunning():
            # 이미 도는 중에 범위가 넓어져 다시 불렸다 — 끝난 뒤(_on_teamcolor_finished)
            # 새로 늘어난 상대까지 마저 조회하도록 재시도를 예약해 둔다.
            self._teamcolor_retry_pending = True
            return
        shown_matches, _ = self._teamcolor_scope()
        all_opps = {m.opponent for m in self._matches_all if m.opponent}
        self._load_cached_team_colors(all_opps)  # DB 만 — 다른 시즌으로 바꿀 때도 바로 그린다
        remaining = {m.opponent for m in shown_matches
                    if m.opponent and m.opponent not in self._team_colors}
        if not remaining or not config.WEB_DATA or not web:
            self._invalidate_teamcolor()  # 보이면 지금, 아니면 열 때
            if remaining and not config.WEB_DATA:  # 꺼져 있다 — 상대마다 실패를 쌓는 대신 이유를 한 번만 보인다
                for lb in self._teamcolor_status_labels:
                    lb.setText(config.WEB_DATA_OFF_MSG)
            return
        if self._held_by_clearing(RankListLoader, TeamColorLoader):
            for lb in self._teamcolor_status_labels:
                lb.setText(CLEARING_WAIT_MSG)
            return
        if len(remaining) > ranker.RANK_PAGES or self._rank_snapshot_fresh():
            # 목록을 읽는 김에 이 계정의 모든 시즌 상대를 같이 찾는다(요청 수는 같다).
            # 하루 안의 랭킹 스냅숏(1.1.1 수집)이 있으면 상대가 몇 명이든 거기서 — 요청 0
            wanted = sorted(n for n in all_opps if n not in self._team_colors)
            self._teamcolor_loader = RankListLoader(set(wanted))
            self._teamcolor_progress_fmt = "랭킹 목록 {done} / {total}쪽 읽는 중…"
            self._teamcolor_loader.waiting.connect(self._on_teamcolor_waiting)
        else:
            # 많이 만난 상대부터 — 값어치 큰 상대가 먼저 채워지고, 진행 중에도
            # 화면을 갱신하니(_on_teamcolor_loaded) 다 끝나기 전에도 유용해진다.
            freq = Counter(m.opponent for m in shown_matches if m.opponent)
            wanted = sorted(remaining, key=lambda n: -freq[n])
            self._teamcolor_loader = TeamColorLoader(wanted)
            self._teamcolor_progress_fmt = "상대 {done} / {total}명 조회 중…"
        for b in self._teamcolor_fetch_btns:
            b.setEnabled(False)
        self._teamcolor_pending = wanted
        self._teamcolor_loaded_count = 0
        self._teamcolor_rendered_at = time.monotonic()
        self._on_teamcolor_progress(0, self._teamcolor_loader.total)
        self._teamcolor_loader.loaded_many.connect(self._on_teamcolor_loaded)
        self._teamcolor_loader.progress.connect(self._on_teamcolor_progress)
        self._teamcolor_loader.finished_all.connect(self._on_teamcolor_finished)
        self._teamcolor_loader.start()

    # 조회 중 표 중간 갱신 간격(초). 개수로 세면 목록 읽기(한 쪽에 여러 명)에서 너무 자주
    # 다시 그린다 — 시즌 범위는 2천 경기라 한 번 그리는 값이 작지 않다.
    TEAMCOLOR_RENDER_INTERVAL_S = 2.0

    def _on_teamcolor_loaded(self, batch: dict) -> None:
        for nick, v in batch.items():
            color, value = v[0], v[1]
            emblem = v[2] if len(v) > 2 else ""
            self._teamcolor_raw[nick] = (color, value, emblem)
            self._team_colors[nick] = teamcolor.label(color, emblem)   # 화면에 넣는 순간 글자 하나 — 그 뒤는 안 바뀐다
            self._note_emblem(self._team_colors[nick], emblem)
            self._team_values[nick] = value
        self._teamcolor_loaded_count += len(batch)
        now = time.monotonic()
        if now - self._teamcolor_rendered_at >= self.TEAMCOLOR_RENDER_INTERVAL_S:
            self._teamcolor_rendered_at = now
            self._invalidate_teamcolor(partial=True)

    def _on_teamcolor_progress(self, done: int, total: int) -> None:
        text = self._teamcolor_progress_fmt.format(done=done, total=total)
        for lb in self._teamcolor_status_labels:
            lb.setText(text)
        # 팀컬러 화면에서만 보이던 진행을 상태줄에도 — 처음 목록 읽기(약 50초)가 어느 화면에서든 보이게.
        # 검색이 돌 땐 그쪽 진행이 상태줄 주인이다
        if not (self._loader and self._loader.isRunning()):
            self.statusBar().showMessage(f"팀컬러: {text}")

    def _rank_snapshot_fresh(self) -> bool:
        try:
            return rankcollect.fresh_snapshot() is not None
        except Exception:
            return False

    def _on_teamcolor_waiting(self) -> None:
        for lb in self._teamcolor_status_labels:
            lb.setText("랭킹 수집이 같은 목록을 읽는 중입니다. 끝나면 그 결과를 씁니다…")

    def _on_teamcolor_finished(self) -> None:
        for b in self._teamcolor_fetch_btns:
            b.setEnabled(True)
        # 저장은 화면 글자가 아니라 로더가 준 원값으로 — DB team_color 는 언제나 넥슨 이름(ROADMAP 2.2.1 3회차 A)
        fetched = {n: self._teamcolor_raw[n] for n in self._teamcolor_pending if n in self._teamcolor_raw}
        if fetched:
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    store.save_team_colors(conn, fetched,
                                           fetched_at=getattr(self._teamcolor_loader, "fetched_at", None))
                finally:
                    conn.close()
            except Exception:
                pass  # DB 저장이 실패해도 이번 세션 캐시(메모리)는 살아 있다
        found = sum(1 for v in fetched.values() if v[0])
        msg = f"상대 {len(self._teamcolor_pending)}명 조회 완료(팀컬러 확인 {found}명)"
        failed = getattr(self._teamcolor_loader, "failed_pages", 0)
        if failed:  # 못 읽은 쪽이 있으면 못 찾은 상대를 '랭킹 밖'으로 저장하지 않았다
            msg += f" · 랭킹 목록 {failed}쪽을 못 읽어 나머지는 다음에 다시 찾습니다"
        for lb in self._teamcolor_status_labels:
            lb.setText(msg)
        if not (self._loader and self._loader.isRunning()):
            self.statusBar().showMessage(f"팀컬러: {msg}")
        self._invalidate_teamcolor()
        saved = getattr(self._teamcolor_loader, "saved_snapshot", None)
        if saved is not None and getattr(saved, "kind", "ok") in ("ok", "fresh"):
            self._invalidate_rank_views()   # 길 ② 팀컬러 목록을 스냅숏으로 남겼다
        if self._teamcolor_retry_pending:
            self._teamcolor_retry_pending = False
            self._on_fetch_team_colors()  # 조회 도중 넓어진 범위 마저 조회

    def _show_teamcolor_players(self, color: str | None) -> None:
        """그 팀컬러 상대들이 포지션별로 주로 쓴 선수 — [상대 팀컬러] 줄의 두 번 누름(R3)."""
        if not color:
            return
        nicknames = {nick for nick, c in self._team_colors.items() if c == color}
        if not nicknames:
            return
        _, details = self._teamcolor_scope()  # 표와 같은 범위
        players = core.opponent_position_players(
            details, self._ouid,
            name_of=lambda i: self._names.get(i, str(i)),
            pos_name=lambda p: self._positions.get(p, str(p)),
            nicknames=nicknames)
        self._show_teamcolor_detail(color, players)

    def _show_teamcolor_detail(self, color: str,
                              players: list[core.PositionOpponent]) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{color} - 포지션별 기용률")
        v = QVBoxLayout(dlg)
        tbl = self._make_table(self.POSITION_OPP_COLUMNS, icons={1: "season"})
        tbl.setSortingEnabled(False)  # 이유는 tbl_position_opp 와 동일
        tbl.itemActivated.connect(self._on_player_cell_double_clicked)
        self._fill(tbl, self._position_opp_rows(players), enable_sort=False)
        self._tint_position_rows(tbl, players)
        v.addWidget(tbl)
        fit_to_screen(dlg, 560, 480)
        dlg.exec()
        ld = getattr(tbl, "_icon_loader", None)   # 창이 닫혔다 — 멈춤만 요청한다. 로더는 self._icon_loaders 에 남아 종료 표가
        if ld is not None:                        # 기다리고, 늦게 온 신호는 _apply_icon 이 삼킨다(최대 2초 UI 멈춤을 없앴다)
            ld.cancel()

    def _pitch_rows(self, cards: list[PitchCard]) -> list[list[PitchCard]]:
        """칩 재료 → 줄 배치(core.pitch_rows — 위=공격 → 아래=GK, 줄 안 왼쪽 → 오른쪽). 줄이 없는 코드는 빠진다."""
        return [[cards[i] for i in row] for row in core.pitch_rows([c.pos_code for c in cards])]

    def _make_pitch_from_players(self, players: list[dict]
                                 ) -> tuple[PitchWidget, list[int]]:
        """매치 상세의 선수 raw 목록(교체 포함) -> 선발만 배치한 축구장(v2).

        스쿼드 창·구단주 비교가 공유하는 조립 — 선수 카드 클릭·[안내 보기] 연결까지 여기서 끝낸다.
        얼굴·시즌 아이콘·카드 정보는 _start_pitch_loaders 가 채운다."""
        cards = []
        for p in players:
            pos = p.get("spPosition")
            sp_id = p.get("spId")
            if not isinstance(pos, int) or pos == core.SUB_POSITION:
                continue
            grade = p.get("spGrade")
            cards.append(PitchCard(pos, self._positions.get(pos, str(pos)),
                                   self._names.get(sp_id, str(sp_id)) if isinstance(sp_id, int) else "-",
                                   sp_id if isinstance(sp_id, int) else None,
                                   grade if isinstance(grade, int) else None))
        pitch = PitchWidget(self._pitch_rows(cards))
        # 선수 카드를 클릭하면 그 카드 상세(오버롤·능력치·시세 등)를 새
        # 다이얼로그로 띄운다 — 이 경기 기록의 spGrade 를 같이 넘겨서
        # "시세" 탭에서 지금 강화 단계를 짚어줄 수 있게 한다.
        grade_by_sp_id = {c.sp_id: c.grade for c in cards if c.sp_id is not None}
        pitch.player_clicked.connect(
            lambda sid: self._show_player_info(sid, grade_by_sp_id.get(sid)))
        return pitch, pitch.sp_ids()

    def _retire_loaders(self, loaders: list) -> None:
        """갈아 끼운 축구장의 로더 — 멈춤만 요청하고 끝날 때까지 참조를 쥔다(도는 QThread 를 놓으면 프로세스가 죽는다).
        예전엔 wait(500) 뒤 놓았는데, 얼굴 한 장이 0.5초를 넘기면 그 길이었다."""
        for ld in loaders:
            ld.cancel()
        self._retired_loaders = [x for x in self._retired_loaders if x.isRunning()] + \
            [x for x in loaders if x.isRunning()]

    def _start_pitch_loaders(self, pitch: PitchWidget, card_info: bool = True) -> list:
        """축구장 하나에 얼굴·시즌 아이콘(+ 카드 정보 — 캐시 먼저, 모자라면 CardInfoLoader). 돌려준 스레드는 부른 쪽이 정리.
        카드 정보 로더는 창 표(self._pitch_card_loaders)에도 넣는다 — 대화상자가 닫혀도 종료 표가 기다린다(E11)."""
        sp_ids = pitch.sp_ids()
        loader = ImageLoader(sp_ids, self._img_cache_dir)
        loader.loaded.connect(pitch.set_face)
        loader.start()
        # 시즌 배지는 시즌마다 한 장 — IconLoader 가 같은 주소를 한 번만 받고, 받은 시즌의 모든 선수에게 붙인다
        season_entries = []
        for season_id in dict.fromkeys(core.season_id_of(sp) for sp in sp_ids):
            url = images.icon_url("season", season_id, self._seasons)
            if url:
                season_entries.append(("season", season_id, url))
        season_loader = IconLoader(season_entries, self._icon_dir)

        def apply_season(_kind, season_id, path, p=pitch):
            try:
                for sp in p.sp_ids():
                    if core.season_id_of(sp) == season_id:
                        p.set_season_icon(sp, path)
            except RuntimeError:
                pass   # 축구장이 이미 지워졌다 — 바운드 메서드와 달리 람다는 자동으로 안 끊겨서 직접 삼킨다
        season_loader.loaded.connect(apply_season)
        season_loader.start()
        out = [loader, season_loader]
        if card_info:
            # [안내 보기]는 게이트를 거는 이 자리에서 잇는다 — 축구장을 만드는 곳마다 잇게 두면 하나를 빠뜨린다
            pitch.notice_requested.connect(self._on_pitch_notice)
            self._live_pitches = [p for p in self._live_pitches if shiboken6.isValid(p)] + [pitch]
            self._fill_pitch_from_cache(pitch)
            ld = self._start_card_info(pitch)
            if ld is not None:
                out.append(ld)
        return out

    def _fill_pitch_from_cache(self, pitch: PitchWidget) -> None:
        """카드 캐시(card_info · card_prices — 날짜 무관)로 칩을 채운다. 화면 스레드에서 읽는다(카드 11장 · 인덱스 조회)."""
        data = {}
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                info = store.load_card_info(conn, pitch.sp_ids())
                prices = store.load_card_prices(conn, pitch.sp_ids())
            finally:
                conn.close()
        except sqlite3.Error:
            info, prices = {}, {}
        for sp_id in pitch.sp_ids():
            row = info.get(sp_id) or {}
            data[sp_id] = {"base_ovr": row.get("base_ovr"), "salary": row.get("salary"),
                           "prices": {g: v[0] for (s, g), v in prices.items() if s == sp_id}}
        pitch.card_data = data
        for sp_id in data:
            self._apply_pitch_card(pitch, sp_id)

    def _apply_pitch_card(self, pitch: PitchWidget, sp_id: int) -> None:
        d = pitch.card_data.get(sp_id) or {}
        pitch.set_card(sp_id, lambda g: core.card_ovr(d.get("base_ovr"), g),
                       lambda g: (d.get("prices") or {}).get(g))
        vals = [((pitch.card_data.get(c.card.sp_id) or {}).get("prices", {}).get(c.card.grade),
                 (pitch.card_data.get(c.card.sp_id) or {}).get("salary")) for c in pitch.chips()]
        sv = core.squad_value(vals)
        text = f"스쿼드 가치 {self._bp(sv.value) if sv.value else '-'}"
        if sv.unknown:
            text += f" ({sv.unknown}장 시세 모름)"
        if sv.salary_unknown == len(vals):
            text += " · 급여 -"
        else:
            text += f" · 급여 {sv.salary}" + (f" ({sv.salary_unknown}장 모름)" if sv.salary_unknown else "")
        pitch.set_value_text(text)

    PITCH_GATE_WEB_OFF = "홈페이지 데이터가 꺼져 있어 시세·급여·OVR 을 읽지 않습니다. [정보]에서 켤 수 있습니다"
    PITCH_GATE_NOTICE = "새 이용 안내에 동의하면 시세·급여·OVR 을 자동으로 읽습니다"

    def _start_card_info(self, pitch: PitchWidget):
        """칩 카드 정보 자동 읽기 — 게이트(chip_auto_allowed) 뒤. 막히면 띠에 이유(동의가 답이면 [안내 보기])."""
        if not config.chip_auto_allowed():
            if not config.WEB_DATA:
                pitch.set_gate(self.PITCH_GATE_WEB_OFF)
            else:
                pitch.set_gate(self.PITCH_GATE_NOTICE, button=True)
            return None
        pitch.set_gate("")
        if self._quitting:
            return None
        ld = CardInfoLoader(pitch.sp_ids())
        ld.card.connect(lambda info, p=pitch: self._on_pitch_card(p, info))
        ld.done.connect(lambda got, skipped, p=pitch: self._on_pitch_card_done(p, skipped))
        self._pitch_card_loaders = [x for x in self._pitch_card_loaders if x.isRunning()] + [ld]
        ld.start()
        return ld

    def _on_pitch_card(self, pitch: PitchWidget, info) -> None:
        if not shiboken6.isValid(pitch):
            return
        d = pitch.card_data.setdefault(info.sp_id, {})
        d["base_ovr"], d["salary"] = info.ovr, info.salary
        d["prices"] = playerinfo.prices_as_int(info)
        self._apply_pitch_card(pitch, info.sp_id)

    def _on_pitch_card_done(self, pitch: PitchWidget, skipped: int) -> None:
        if shiboken6.isValid(pitch) and skipped:
            pitch.set_gate(f"오늘 카드 조회 한도({config.CHIP_FETCH_MAX}장)에 걸려 {skipped}장은 내일 읽습니다")

    def _on_pitch_notice(self) -> None:
        """띠의 [안내 보기] — 다시 묻는 안내. 동의했으면 열린 축구장들의 자동 읽기를 바로 시작한다(ask_notice_update 가)."""
        self.ask_notice_update()

    def _refresh_pitch_cards(self) -> None:
        """동의 직후 — 막혀 있던 축구장의 카드 정보 읽기를 다시 본다(닫힌 대화상자의 것은 버린다)."""
        self._live_pitches = [p for p in self._live_pitches if shiboken6.isValid(p)]
        if not config.chip_auto_allowed():
            return
        for p in self._live_pitches:
            # 닫힌 스쿼드 창(대화상자는 지워지지 않고 숨는다)의 것은 건너뛴다 — 메인 창 안이면 다른 메뉴에 있어도 읽는다
            if p.window().isVisible() and p.btn_notice.isVisibleTo(p):
                self._start_card_info(p)

    # ── 경기 상세 창(65 M3) ────────────────────────────────────────────
    # 여는 자리는 셋 — 경기 목록 더블클릭 · 상대 전적 더블클릭(둘 다 스쿼드 탭의 상대 칸 = 예전 상대 스쿼드 창과 같은 첫 화면)
    # · ④ 슛 맵 최다 득점/실점 매치(요약 탭). 창은 모달(3판 S3) — 로더 정리는 _close_match_detail 한 곳.
    def _show_match_detail(self, detail: dict, tab: str = "요약", side: str = "opp") -> None:
        dlg = self._make_match_detail(detail, tab, side)
        try:
            dlg.exec()
        finally:
            self._close_match_detail(dlg)

    @staticmethod
    def _close_match_detail(dlg: "MatchDetailDialog") -> None:
        if dlg.replay_timer is not None:   # 슛 재생(88 P3) — 닫힌 창에 신호를 보내지 않게
            dlg.replay_timer.stop()
        for ld in dlg.loaders:
            ld.cancel()
        for ld in dlg.loaders:
            if not isinstance(ld, CardInfoLoader):  # 카드 정보는 요청 하나(타임아웃 10초)까지 — 창 표가 종료 때 기다린다
                ld.wait(500)

    def _make_match_detail(self, detail: dict, tab: str = "요약", side: str = "opp") -> "MatchDetailDialog":
        me, opp = core.match_sides(detail, self._ouid)
        m = core.parse_match(detail, self._ouid)
        dlg = MatchDetailDialog(self, m.opponent if m else "-")
        if m is None or me is None:
            dlg.v.addWidget(QLabel("이 경기에서 내 기록을 찾지 못했습니다."))
            return dlg
        dlg.v.addWidget(self._detail_head(m, me, opp))
        dlg.v.addWidget(self._detail_note_row(dlg, m.match_id))
        dlg.v.addWidget(self._detail_compare_row(dlg, m.opponent, (opp or {}).get("ouid")))
        dlg.tabs.addTab(self._detail_summary(dlg, detail, m), "요약")
        dlg.tabs.addTab(self._detail_squads(dlg, me, opp, m), "스쿼드")
        dlg.tabs.addTab(self._detail_shots(dlg, detail), "슛")
        dlg.tabs.addTab(self._detail_h2h(dlg, m), "상대 전적")
        dlg.v.addWidget(dlg.tabs, 1)
        dlg.tabs.setCurrentIndex(max(0, MatchDetailDialog.TABS.index(tab) if tab in MatchDetailDialog.TABS else 0))
        dlg.show_side(side)
        return dlg

    def _detail_compare_row(self, dlg: "MatchDetailDialog", opponent: str, opp_ouid: str | None) -> QWidget:
        """110 R3 — 이 상대로 [구단주 비교] 를 연다. 산출 기준은 감독모드의 상대 분석을 따로 두지 않고 구단 비교로 충분하다고 적었다(U4).
        경기 상세의 상대 ouid 로 열어서 닉네임을 바꾼 상대도 찾고(MatchLoader known_ouid) 새 요청은 없다. 비교를 받는 중이거나 내 계정이
        없으면 모달 없이 단추를 끄고 이유를 옆에 적는다. 게임 중에도 사용자가 누른 것이라 막지 않는다(84 G3)."""
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 0, 4, 4)
        dlg.btn_compare = QPushButton("구단주 비교")
        dlg.btn_compare.setToolTip("이 상대의 기록을 구단주 비교 탭에서 내 기록과 견줍니다.")
        dlg.btn_compare.clicked.connect(lambda _=False: self._compare_from_detail(dlg, opponent, opp_ouid))
        dlg.compare_note = self._dim_label("")
        h.addWidget(dlg.btn_compare)
        h.addWidget(dlg.compare_note)
        h.addStretch(1)   # 이유 글이 숨으면 남는 폭을 단추가 다 받아 창 폭 전체로 늘어났다(110 ② 실화면)
        self._sync_detail_compare(dlg, opp_ouid)
        return w

    def _sync_detail_compare(self, dlg: "MatchDetailDialog", opp_ouid: str | None) -> bool:
        """단추를 켤 수 있나 맞춘다. 끄는 이유는 옆 글에(모달 대신)."""
        why = ("먼저 내 계정을 검색해 주세요." if not self._ouid else "상대 계정 정보가 없습니다." if not opp_ouid
               else "구단주 비교를 받는 중입니다. 끝난 뒤 눌러 주세요." if self.compare_busy() else "")
        dlg.btn_compare.setEnabled(not why)
        dlg.compare_note.setText(why)
        dlg.compare_note.setHidden(not why)
        return not why

    def _compare_from_detail(self, dlg: "MatchDetailDialog", opponent: str, opp_ouid: str | None) -> None:
        if not self._sync_detail_compare(dlg, opp_ouid):
            return   # 창을 연 뒤 비교가 시작됐다 — 단추를 끄고 이유만
        if self.open_compare_for(opponent, opp_ouid):
            dlg.accept()   # 모달 경기 상세를 닫으면 비교 탭이 보인다

    def _detail_note_row(self, dlg: "MatchDetailDialog", match_id: str) -> QWidget:
        """경기 상세 머리 아래 — 끊김·연습 표시 단추 둘과 한 줄 메모 칸(109 U2·L2). 쓰기는 작업 스레드가 하고(_queue_note)
        끝나면 notes_changed 로 단추가 맞춰진다."""
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 0, 4, 4)
        h.addWidget(self._dim_label("표시"))
        dlg.match_id = match_id
        for code, text in config.MATCH_MARKS:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setToolTip(f"이 경기를 {text}으로 표시합니다. [표시한 판 빼고 보기]를 켜면 숫자와 문장에서 빠집니다.")
            b.clicked.connect(lambda checked, c=code: self._set_match_mark(match_id, c if checked else None))
            dlg.mark_buttons[code] = b
            h.addWidget(b)
        h.addSpacing(8)
        dlg.memo_edit = QLineEdit()
        dlg.memo_edit.setPlaceholderText("한 줄 메모")
        dlg.memo_edit.setMaxLength(config.NOTE_MEMO_MAX)
        h.addWidget(dlg.memo_edit, 1)
        save = QPushButton("메모 저장")
        save.setAutoDefault(True)
        save.setDefault(True)           # 글 칸에서 Enter 한 번 = 저장 한 번(returnPressed 를 또 잇지 않는다 — 96 K3)
        save.clicked.connect(lambda _=False: self._set_match_memo(match_id, dlg.memo_edit.text()))
        dlg.btn_memo_save = save
        h.addWidget(save)
        self._sync_detail_notes(dlg)
        # 창이 지워지면 연결도 끊는다. 상세를 열 때마다 연결이 쌓이지 않게
        conn = self.notes_changed.connect(lambda d=dlg: self._sync_detail_notes(d))
        def _drop(*_a, c=conn) -> None:
            try:
                self.notes_changed.disconnect(c)
            except (RuntimeError, TypeError):    # 창이 먼저 지워졌다(종료 중) — 끊을 것이 없다
                pass
        dlg.destroyed.connect(_drop)
        return w

    def _sync_detail_notes(self, dlg: "MatchDetailDialog") -> None:
        if not shiboken6.isValid(dlg) or not dlg.match_id:
            return
        mark = self._notes.marks.get(dlg.match_id)
        for code, b in dlg.mark_buttons.items():
            b.setChecked(code == mark)
        if not dlg.memo_edit.hasFocus():
            dlg.memo_edit.setText(self._notes.memos.get(dlg.match_id, ""))

    def _detail_side(self, p: dict, nickname: str, right: bool, value_tip: str = "") -> QWidget:
        """머리 한쪽 — 작은 축구장 · 닉네임 · 등급 · 평점(+ 상대는 지금 구단가치)."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        align = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
        players = [x for x in p.get("player") or [] if x.get("spPosition") != core.SUB_POSITION]
        pm = formation_pixmap(core.formation_of(players), config.FORMATION_HEAD_PX,
                              positions=tuple(x.get("spPosition") for x in players))
        icon = QLabel()
        if not pm.isNull():
            icon.setPixmap(pm)
            icon.setToolTip(core.formation_label(core.formation_of(players)))
        name = QLabel(nickname)
        name.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
        md = p.get("matchDetail") or {}
        div = p.get("division")
        bits = [self._division_names.get(div, "") if isinstance(div, int) else ""]
        rating = core.team_rating(p)
        if rating > 0:
            bits.append(f"평점 {rating:.2f}")
        sub = QLabel(" · ".join(b for b in bits if b) or "-")
        sub.setStyleSheet(f"color: {T.TEXT_DIM};")
        for x in (icon, name, sub):
            x.setAlignment(align)
            v.addWidget(x, 0, align)
        if right:
            value = self._team_values.get(nickname)
            lb = QLabel(f"구단가치 {short_bp(value)}" if value else "구단가치 -")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            lb.setToolTip(value_tip)
            v.addWidget(lb, 0, align)
        return w

    def _detail_head(self, m: MatchSummary, me: dict, opp: dict) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(4, 4, 4, 8)
        g.addWidget(self._detail_side(me, self._nick or m.my_nickname, False), 0, 0)
        g.addWidget(self._detail_side(opp, m.opponent, True, self.MATCH_COLUMN_HELP["구단가치"]), 0, 2)
        mid = QVBoxLayout()
        mid.setSpacing(4)
        score = QLabel(f"{m.my_goals} : {m.opp_goals}")
        f = score.font()
        f.setPixelSize(round(T.BASE_FONT_PX * 2))
        f.setBold(True)
        score.setFont(f)
        score.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mid.addWidget(score)
        if m.is_shootout:
            so = QLabel(f"승부차기 {m.my_shootout} : {m.opp_shootout}")
            so.setStyleSheet(f"color: {T.TEXT_DIM};")
            so.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mid.addWidget(so)
        tag = Tag(m.result, "good" if "승" in m.result else ("bad" if "패" in m.result else "muted"))
        mid.addWidget(tag, 0, Qt.AlignmentFlag.AlignCenter)
        when = QLabel(m.date_text)
        when.setStyleSheet(f"color: {T.TEXT_DIM};")
        when.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mid.addWidget(when)
        g.addLayout(mid, 0, 1)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(2, 1)
        h2h = QLabel(self._season_h2h_text(m))
        h2h.setObjectName("detailH2h")
        h2h.setStyleSheet(f"color: {T.TEXT_DIM};")
        h2h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h2h.setWordWrap(True)
        g.addWidget(h2h, 1, 0, 1, 3)
        return w

    def _season_h2h_text(self, m: MatchSummary) -> str:
        """머리 "이 시즌 맞대결" — 그 경기가 든 시즌(경기의 시즌 번호 · 108 B) 안 이 상대와의 저장된 경기 전부.
        시즌을 나눌 수 없으면 저장된 전체. 상대 전적 탭(지금 고른 범위)과 범위가 다를 수 있어 범위 이름을 같이 단다."""
        pool = [x for x in self._matches_all if x.opponent == m.opponent]
        smap = self._season_map()
        season = smap.of(m) if smap.known else sn.OUTSIDE
        if season is not sn.OUTSIDE:
            pool = [x for x in pool if smap.of(x) == season]
            scope = season.label if season is not None else "현재 시즌"
        else:
            scope = "저장된 전체"
        w, d, lo = core.wdl(pool)
        return f"이 시즌 맞대결 {len(pool)}판 · {wdl_text(w, d, lo)} ({scope})"

    def _detail_summary(self, dlg: "MatchDetailDialog", detail: dict, m: MatchSummary) -> QWidget:
        body = QWidget()
        v = QVBoxLayout(body)
        v.setSpacing(8)

        def head(text: str) -> None:
            lb = QLabel(text)
            lb.setStyleSheet(f"color: {T.TEXT_DIM}; font-weight: bold;")
            v.addWidget(lb)
        head("경기 흐름")
        goals = core.match_goals(detail, self._ouid)
        dlg.timeline = GoalTimeline()
        dlg.timeline.set_goals([(g.minute, g.mine) for g in goals])
        shots = core.match_shots(detail, self._ouid)
        extra = core.went_to_extra(detail)   # 분(> 90)으로 보면 후반 추가시간이 연장으로 잡힌다
        dlg.timeline.set_extra(extra)
        dlg.timeline.set_shots(shots)
        v.addWidget(dlg.timeline)

        def who(sp) -> str:
            return self._names.get(sp, "?") if sp is not None else "?"
        lines = []
        for mine, label in ((True, "나"), (False, "상대")):
            got = [f"{g.minute:.0f}' {who(g.sp_id)}" for g in goals if g.mine == mine]
            lines.append(f"{label}: " + (", ".join(got) if got else "골 없음"))
        dlg.goal_text = QLabel("\n".join(lines))
        dlg.goal_text.setStyleSheet(f"color: {T.TEXT_DIM};")
        dlg.goal_text.setWordWrap(True)
        v.addWidget(dlg.goal_text)

        head("기대 골(xG)")
        dlg.xg_flow = charts.XgFlowChart()
        dlg.xg_flow.set_data([(s.minute, s.mine, s.xg, s.result == core.SHOT_GOAL) for s in shots], extra=extra)
        v.addWidget(dlg.xg_flow)
        xg = [core.raw.shot_map([detail], self._ouid, mine=s).xg for s in (True, False)]   # 상세 창은 표시한 판도 그린다(J1)
        for label, mine, opp, fmt in (("기대 골", xg[0], xg[1], "{:.2f}"), ("실제 골", m.my_goals, m.opp_goals, "{:.0f}")):
            bar = VersusBar(label, T.OPP_FILL)
            bar.set_values(mine, opp, fmt)
            v.addWidget(bar)
        xg_note = QLabel(XG_METHOD_NOTE)
        xg_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        xg_note.setWordWrap(True)
        v.addWidget(xg_note)

        mvp = core.match_mvp(detail, self._ouid)
        dlg.mvp = QLabel(f"MVP  {who(mvp[1])} ({'나' if mvp[0] else '상대'} · 평점 {mvp[2]:.1f})" if mvp else "MVP  -")
        dlg.mvp.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
        v.addWidget(dlg.mvp)

        head("경기 정보 (나 vs 상대)")
        dlg.versus = []
        for ln in core.match_versus(detail, self._ouid):
            bar = VersusBar(ln.name, T.OPP_FILL)
            bar.set_values(ln.mine, ln.opp, "{:.2f}" if ln.name == "평균 평점" else ("{:.1f}" if ln.unit == "%" and
                           ln.name != "점유율" else "{:.0f}"), ln.unit)
            dlg.versus.append(bar)
            v.addWidget(bar)
        v.addStretch(1)
        return VScrollArea(body)

    def _detail_squads(self, dlg: "MatchDetailDialog", me: dict, opp: dict, m: MatchSummary) -> QWidget:
        """스쿼드 탭 — 나 / 상대 두 칸 전환(나란히 두면 축구장 최소 폭 둘이 600 을 넘는다). 축구장 둘은 지금 만든다 —
        로더 정리 목록(dlg.loaders)이 탭을 눌렀는지와 무관하게 정해진다(5판 [중])."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        grp = QButtonGroup(w)
        grp.setExclusive(True)
        stack = QStackedWidget()
        colors = self._detail_colors({"mine": me, "opp": opp})
        for i, (key, label, p, nick) in enumerate((("mine", "나", me, self._nick or m.my_nickname),
                                                    ("opp", "상대", opp, m.opponent))):
            btn = QPushButton(f"{label} · {nick}")
            btn.setCheckable(True)
            btn.setStyleSheet(T.OUTLINE_BUTTON_QSS)
            btn.clicked.connect(lambda _=False, k=key: dlg.show_side(k))
            grp.addButton(btn)
            row.addWidget(btn)
            dlg.side_buttons[key] = btn
            page = QWidget()
            pv = QVBoxLayout(page)
            players = p.get("player") or []
            title = QLabel(f"{nick}  ·  {core.formation_of(players)}  ·  {m.date_text}")
            title.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            title.setWordWrap(True)
            pv.addWidget(title)
            pitch, _sp_ids = self._make_pitch_from_players(players)
            pv.addWidget(pitch, 1)
            dlg.pitches[key] = pitch
            self._add_detail_colors(dlg, key, pv, colors[key])
            # 얼굴·시즌 아이콘·카드 정보는 백그라운드로 — 모달이어도 이벤트 루프가 돌아 오는 대로 칩에 채워진다.
            # 카드 정보 요청은 예전 상대 스쿼드 창과 같은 관문(chip_auto_allowed) 뒤 — 창 하나에 축구장 둘이라 최대 두 배
            dlg.loaders.extend(self._start_pitch_loaders(pitch))
            stack.addWidget(VScrollArea(page))
            dlg.side_pages[key] = i
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(stack, 1)
        dlg.squad_stack = stack
        return w

    def _detail_colors(self, sides: dict) -> dict:
        """113 N29 — 쪽마다 (core.SideColors, 줄 목록 재료, 안내 글). 저장된 것만 읽는다(요청 0 · 표시한 판도 그린다)."""
        ids = {k: core.lineup_spids(p) or () for k, p in sides.items()}
        mat, emblems = self._tc_material({i for v in ids.values() for i in v})
        if mat is None:
            return {k: (core.SideColors("error"), [], self.TC_READ_FAIL) for k in sides}
        got = {k: core.side_colors(p, mat) for k, p in sides.items()}
        effects: dict[int, dict] = {}
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                for tid in {a.id for c in got.values() for a in c.actives}:
                    effects[tid] = {s["step"]: s["effects"] for s in store.load_teamcolor_steps(conn, tid)[0]}
            finally:
                conn.close()
        except sqlite3.Error:
            pass   # 효과 글만 빈다
        out = {}
        for k, c in got.items():
            rows = []
            for a in c.actives:
                who = ", ".join(self._names.get(c.spids[i], str(c.spids[i])) for i in a.idx)
                rows.append(MetricRow(mat.names[a.id], " · ".join(effects.get(a.id, {}).get(a.step, [])),
                                      (MetricCell(f"{a.members}명", "소속" if a.kind == "club" else "관계 · 계산값"),
                                       MetricCell(f"{a.step}단계", "단계")),
                                      icon=("emblem", emblems[a.id]) if emblems.get(a.id) else (), key=a.id,
                                      tip=f"적용 선수: {who}"))
            notes = []
            if c.state == "unknown":
                notes.append(f"카드 정보를 모르는 선수가 {c.unknown}명이라 팀컬러를 보이지 않습니다.")
            elif c.state == "no_meta":
                notes.append("팀컬러 목록을 아직 받지 못해 팀컬러를 보이지 않습니다.")
            elif c.state == "ok":
                if c.unknown:
                    notes.append(f"카드 정보를 모르는 선수가 {c.unknown}명 있어 실제와 다를 수 있습니다.")
                if c.steps_unknown:
                    notes.append("단계를 아직 모르는 팀컬러가 있어 실제와 다를 수 있습니다.")
                if not rows and not notes:
                    notes.append("켜진 소속·관계 팀컬러가 없습니다.")
            out[k] = (c, rows, " ".join(notes))
        return out

    def _add_detail_colors(self, dlg: "MatchDetailDialog", key: str, box: QVBoxLayout, got: tuple) -> None:
        """스쿼드 탭 축구장 아래 발동 팀컬러(113 N29) — 누르지 않는다(상세가 모달이라 다른 창의 입력이 막힌다 · 1회차 [상]3)."""
        colors, rows, note = got
        dlg.tc_colors[key] = colors
        if colors.state == "lineup":
            return
        head = QLabel("발동 팀컬러")
        head.setStyleSheet(f"color: {T.TEXT_DIM}; font-weight: bold;")
        head.setToolTip("선발 11장의 카드 정보로 계산합니다. 관계 팀컬러는 확인할 자료가 없는 계산값이고, 강화 팀컬러는 셈에서 빠집니다.")
        box.addWidget(head)
        if rows:
            lst = MetricRowList(fixed=True)
            lst.set_rows(rows)
            box.addWidget(lst)
            dlg.tc_lists[key] = lst
            self._start_list_icons(lst)
            if lst._icon_loader is not None:
                dlg.loaders.append(lst._icon_loader)   # 창을 닫으면 엠블럼 받기도 멈춘다
        if note:
            lb = QLabel(note)
            lb.setWordWrap(True)
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            box.addWidget(lb)
            dlg.tc_notes[key] = lb

    def _detail_shots(self, dlg: "MatchDetailDialog", detail: dict) -> QWidget:
        body = QWidget()
        v = QVBoxLayout(body)
        row = QHBoxLayout()
        dlg.cb_shot_side = NoScrollComboBox()
        dlg.cb_shot_side.addItem("내 슛", True)
        dlg.cb_shot_side.addItem("상대 슛", False)
        row.addWidget(dlg.cb_shot_side)
        dlg.btn_replay = QPushButton("재생")
        dlg.btn_replay.setStyleSheet(T.OUTLINE_BUTTON_QSS)
        row.addWidget(dlg.btn_replay)
        dlg.shot_note = QLabel("")
        dlg.shot_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        row.addWidget(dlg.shot_note, 1)
        v.addLayout(row)
        dlg.shot_map = ShotMapWidget()
        v.addWidget(dlg.shot_map, 1)
        # 재생(88 P3) — 그 쪽 슛을 match_shots 시간 순으로 하나씩. 지도에 넘기는 목록이 곧 재생 순서(shot_map 은 원문 순서라 따로 넘긴다).
        dlg.replay_timer = QTimer(dlg)
        dlg.replay_timer.setInterval(config.SHOT_REPLAY_MS)
        dlg.replay_shots = []
        dlg.replay_i = 0

        def side_map():
            return core.raw.shot_map([detail], self._ouid, mine=bool(dlg.cb_shot_side.currentData()))   # 상세 창은 표시한 판도 그린다(J1)

        def note(sm) -> None:
            dlg.shot_note.setText(f"슛 {sm.total} · 유효 {sm.effective} · 골 {sm.goals} · xG {sm.xg:.2f}")

        def show() -> None:
            """전부 보이는 상태 — 재생은 멈춘다(쪽을 바꿔도 여기로 온다)."""
            dlg.replay_timer.stop()
            dlg.btn_replay.setText("재생")
            sm = side_map()
            dlg.shot_map.set_shots(sm.shots)
            note(sm)

        def replay_step() -> None:
            """한 칸 — 슛 하나 더. 다 보였으면 멈추고 전부 보인 상태로(타이머가 부르고, 테스트는 직접 부른다)."""
            dlg.replay_i += 1
            dlg.shot_map.set_upto(dlg.replay_i)
            dlg.shot_note.setText(f"재생 {min(dlg.replay_i, len(dlg.replay_shots))} / {len(dlg.replay_shots)}")
            if dlg.replay_i >= len(dlg.replay_shots):
                dlg.replay_timer.stop()
                dlg.btn_replay.setText("재생")
                dlg.shot_map.set_upto(None)
                note(side_map())

        def replay_toggle() -> None:
            if dlg.replay_timer.isActive():
                show()
                return
            mine = bool(dlg.cb_shot_side.currentData())
            dlg.replay_shots = [s for s in core.match_shots(detail, self._ouid) if s.mine == mine]
            if not dlg.replay_shots:
                return
            dlg.replay_i = 0
            dlg.shot_map.set_shots(dlg.replay_shots)
            dlg.shot_map.set_upto(0)
            dlg.shot_note.setText(f"재생 0 / {len(dlg.replay_shots)}")
            dlg.btn_replay.setText("멈춤")
            dlg.replay_timer.start()
        dlg.replay_step = replay_step
        dlg.replay_toggle = replay_toggle
        dlg.replay_timer.timeout.connect(replay_step)
        dlg.btn_replay.clicked.connect(lambda _=False: replay_toggle())
        dlg.cb_shot_side.currentIndexChanged.connect(lambda _i: show())
        show()
        return VScrollArea(body)

    def _detail_h2h(self, dlg: "MatchDetailDialog", m: MatchSummary) -> QWidget:
        """상대 전적 탭 — 지금 불러온 범위(시즌 필터) 안 이 상대와의 경기. 줄은 보기만(창을 열지 않는다 — 4판 A2: 모달이 겹겹이 쌓인다)."""
        body = QWidget()
        v = QVBoxLayout(body)
        v.setSpacing(4)
        games = [x for x in self._matches if x.opponent == m.opponent]
        w, d, lo = core.wdl(games)
        dlg.h2h_note = QLabel(f"{self._scope_text()} 안 이 상대와 {len(games)}판 · {wdl_text(w, d, lo)}")
        dlg.h2h_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        dlg.h2h_note.setWordWrap(True)
        v.addWidget(dlg.h2h_note)
        dlg.h2h_rows = []
        for x in games:
            row = QHBoxLayout()
            row.addWidget(Tag(x.result, "good" if "승" in x.result else ("bad" if "패" in x.result else "muted")))
            lb = QLabel(f"{x.score}   ·   {x.date_text}" + ("   (이 경기)" if x.match_id == m.match_id else ""))
            if x.match_id == m.match_id:
                lb.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            row.addWidget(lb, 1)
            v.addLayout(row)
            dlg.h2h_rows.append(x.match_id)
        v.addStretch(1)
        return VScrollArea(body)

    PLAYERCARD_IMG_DIR_NAME = "player_card_images"

    def _show_player_info(self, sp_id: int, current_grade=None) -> None:
        """선수 카드 상세(넥슨 데이터센터 스크래핑, playerinfo.py) 다이얼로그.

        네트워크 조회라 절대 UI 스레드에서 안 하고 PlayerInfoLoader 로
        돌린다 — 다이얼로그를 먼저 "불러오는 중" 상태로 띄우고, 조회가
        끝나면(모달이어도 Qt 이벤트 루프는 돌아서 시그널이 도착한다) 내용을
        채운다."""
        dlg = QDialog(self)
        dlg.setWindowTitle("선수 정보")
        fit_to_screen(dlg, 560, 720)
        outer = QVBoxLayout(dlg)
        tabs = QTabWidget()
        outer.addWidget(tabs)
        card = QWidget()
        v = QVBoxLayout(card)
        status = QLabel("불러오는 중…")
        status.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(status)
        body = QWidget()
        v.addWidget(body, 1)
        tabs.addTab(card, "카드 정보")
        # 내 기록 — 이미 가진 경기 기록만 쓴다(넥슨 홈페이지 데이터를 꺼도 보인다)
        tabs.addTab(self._build_my_record(sp_id), "내 기록")
        # 랭커 기록(N2) — 오픈API 라 홈페이지 데이터 스위치와 무관. 탭을 처음 열 때 한 번 묻는다(포지션 28개 = 요청 하나)
        scout = self._build_scout_tab(sp_id)
        scout_idx = tabs.addTab(scout, "랭커 기록")
        tabs.currentChanged.connect(lambda i: i == scout_idx and self._start_scout(scout))
        self._last_player_tabs = tabs  # 테스트가 다이얼로그 안을 본다

        img_dir = config.CACHE_DIR / self.PLAYERCARD_IMG_DIR_NAME
        info_loader = PlayerInfoLoader(sp_id)
        img_loader: IconLoader | None = None

        def on_loaded(info: playerinfo.PlayerInfo) -> None:
            nonlocal img_loader
            status.setText("")
            widgets_by_url = self._fill_player_info(body, info, current_grade)
            urls = [u for u in widgets_by_url if u]
            if urls:
                img_loader = IconLoader([("", u, u) for u in urls], img_dir)   # 사진·국기·특성 — 키 = 주소 그대로
                img_loader.loaded.connect(
                    lambda _kind, url, path: self._set_player_info_image(widgets_by_url, url, path))
                img_loader.start()

        def on_failed(msg: str) -> None:
            status.setText(f"불러오지 못했습니다. {msg}")

        info_loader.loaded.connect(on_loaded)
        info_loader.failed.connect(on_failed)
        info_loader.start()

        dlg.exec()
        info_loader.wait(3000)
        if img_loader is not None:
            img_loader.cancel()
            img_loader.wait(500)
        if self._ability_sim_loader and self._ability_sim_loader.isRunning():
            self._ability_sim_loader.wait(2000)
        if self._position_ovr_loader and self._position_ovr_loader.isRunning():
            self._position_ovr_loader.wait(2000)
        if self._scout_loader and self._scout_loader.isRunning():
            self._scout_loader.cancel()  # 창이 닫혔다 — 끝나도 신호를 안 낸다(지워진 표를 건드리지 않게)
            self._scout_loader.wait(12000)

    SCOUT_COLUMNS = ["포지션", *[name for name, _ in core.RANKER_METRICS], "랭커 표본", "기준일"]

    def _build_scout_tab(self, sp_id: int) -> QWidget:
        """선수 카드 [랭커 기록](N2) — 그 카드를 쓴 상위 랭커들의 포지션별 경기당 평균. 안 쓰는 카드도 된다."""
        w = QWidget()
        v = QVBoxLayout(w)
        status = QLabel("탭을 열면 넥슨 오픈API 에서 받습니다.")
        status.setObjectName("scoutStatus")
        status.setStyleSheet(f"color: {T.TEXT_DIM};")
        status.setWordWrap(True)
        v.addWidget(status)
        table = self._make_table(self.SCOUT_COLUMNS)
        table.setObjectName("scoutTable")
        v.addWidget(table, 1)
        w.sp_id, w.status, w.table, w.started = sp_id, status, table, False
        return w

    def _start_scout(self, tab: QWidget) -> None:
        if tab.started:
            return
        tab.started = True
        if not config.API_KEY:
            tab.status.setText("API 키가 없어 랭커 기록을 받을 수 없습니다.")
            return
        old = self._scout_loader
        if old is not None and old.isRunning():
            old.cancel()  # 앞 카드 창의 것 — 끝나도 신호를 안 낸다
        tab.status.setText("랭커 기록을 받는 중…")
        ld = RankerStatsLoader(self._api, [(tab.sp_id, po) for po in range(core.SUB_POSITION)],
                               config.DEFAULT_MATCH_TYPE)
        ld.done.connect(lambda res, t=tab: self._fill_scout(t, res))
        ld.failed.connect(lambda msg, t=tab: t.status.setText(f"랭커 기록을 받지 못했습니다. {msg}"))
        self._scout_loader = ld
        ld.start()

    def _fill_scout(self, tab: QWidget, res: dict) -> None:
        few = config.RANKER_MIN_MATCHES
        found = []
        for (sp_id, po), r in res.items():
            got = core.ranker_values(r) if sp_id == tab.sp_id else None
            if got is not None:
                found.append((po, *got))
        found.sort(key=lambda t: -t[1])  # 표본 많은 자리부터 — 그 카드를 주로 쓰는 자리
        rows = []
        for po, n, day, vals in found:
            row = [self._positions.get(po, str(po))]
            for name, f in core.RANKER_METRICS:
                v = vals[name]
                row.append((f"{v:.0f}%" if isinstance(f, tuple) else f"{v:.2f}", v))
            row += [(f"{n}", n), day or NA]
            rows.append(row)
        self._fill(tab.table, rows, enable_sort=False)
        for i, (po, n, _day, _vals) in enumerate(found):
            if n < few:  # 표본 흐림 규칙(1.2.1)
                for c in range(tab.table.columnCount()):
                    item = tab.table.item(i, c)
                    if item:
                        item.setForeground(QColor(T.TEXT_DIM))
                        item.setToolTip(f"랭커 표본이 {n}경기라(기준 {few}) 값이 크게 흔들립니다.")
                        item.setData(Qt.ItemDataRole.UserRole + 1, True)
        tab.table.setSortingEnabled(True)
        tab.status.setText(f"이 카드를 쓴 상위 랭커들의 경기당 평균 · 포지션 {len(found)}곳"
                           f" · 흐린 줄은 표본 {few}경기 미만" if found
                           else "이 카드를 쓴 랭커 기록이 없습니다.")

    def _build_my_record(self, sp_id: int) -> QWidget:
        """선수 카드 '내 기록' — 그 카드(spId)만의 슛 맵과 주 단위 결정력 추이. 범위는 위쪽 시즌 콤보.

        같은 선수라도 시즌이 다른 카드는 spId 가 달라 따로 본다(사용자 결정 2026-10-02).
        슛이 stats.PLAYER_TREND_MIN_SHOTS 보다 적으면 추이를 그리지 않는다 — 몇 개로 그린 선은 노이즈다."""
        w = QWidget()
        v = QVBoxLayout(w)
        weeks = core.player_finishing_trend(self._details, self._ouid, sp_id)
        sm = core.shot_map(self._details, self._ouid, mine=True, sp_id=sp_id)
        games = sum(x.games for x in weeks)
        shots = sum(x.shots for x in weeks)
        goals = sum(x.goals for x in weeks)
        xg = sum(x.xg for x in weeks)
        conv = f"{goals / shots * 100:.0f}%" if shots else NA
        summary = QLabel(f"{self._scope_text()} · 출전 {games}경기 · 슛 {shots} · 골 {goals}"
                         f" · 전환율 {conv} · xG {xg:.1f}")
        summary.setObjectName("myRecordSummary")
        summary.setWordWrap(True)
        v.addWidget(summary)
        pitch = ShotMapWidget()
        pitch.set_shots(sm.shots)
        pitch.setMinimumHeight(260)
        v.addWidget(pitch, 2)
        title = QLabel("주 단위 전환율(골 ÷ 슛)")
        title.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(title)
        if shots >= core.PLAYER_TREND_MIN_SHOTS:
            chart = charts.AreaTrendChart()
            chart.setObjectName("myRecordTrend")
            chart.set_data([(x.label, x.conversion, x.shots) for x in weeks])
            chart.setMinimumHeight(160)
            v.addWidget(chart, 1)
        else:
            lb = QLabel(f"표본 부족: 슛 {shots}개(추이는 {core.PLAYER_TREND_MIN_SHOTS}개부터)")
            lb.setObjectName("myRecordTrend")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            v.addWidget(lb, 1)
        # 1.4.1 N9 — 주 단위 평균 평점(spRating 은 출전 기록 전부에 있다, R12). 슛과 달리 수비수·GK 도 나온다
        rweeks = core.rating_trend(self._details, self._ouid, sp_id)
        few = core.PLAYER_RATING_MIN_GAMES
        title = QLabel(f"주 단위 평균 평점 · 빈 고리는 그 주 {few}경기 미만")
        title.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(title)
        if rweeks:
            chart = charts.AreaTrendChart()
            chart.setObjectName("myRecordRating")
            values = [x.rating for x in rweeks]
            chart.set_data([(x.label, x.rating, x.games) for x in rweeks],
                           axis=charts.Axis.fit(values, fmt="{:.2f}", name="평점"),
                           weak=[x.weak for x in rweeks])
            chart.setMinimumHeight(160)
            v.addWidget(chart, 1)
        else:
            lb = QLabel("출전 기록이 없습니다.")
            lb.setObjectName("myRecordRating")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            v.addWidget(lb, 1)
        # 차트가 셋이라 최소 높이가 150% 노트북 대화상자 안쪽(657)을 넘는다 — 세로 스크롤(PyQt6 규칙 9)
        return VScrollArea(w)

    @staticmethod
    def _set_player_info_image(widgets_by_url: dict[str, QLabel], url: str, path: str) -> None:
        lb = widgets_by_url.get(url)
        if lb is None:
            return
        pm = QPixmap(path)
        if not pm.isNull():
            lb.setPixmap(pm)

    def _fill_player_info(self, body: QWidget, info: playerinfo.PlayerInfo,
                          current_grade=None) -> dict[str, QLabel]:
        """body 위젯을 선수 카드 내용으로 채우고, 나중에 이미지가 도착하면
        채울 수 있게 {URL: 그 이미지를 받을 QLabel} 맵을 돌려준다."""
        widgets_by_url: dict[str, QLabel] = {}
        outer = QVBoxLayout(body)

        header = QHBoxLayout()
        photo = QLabel()
        photo.setFixedSize(96, 96)
        photo.setScaledContents(True)
        photo.setStyleSheet(f"background: {T.PANEL_2}; border-radius: {T.RADIUS_CTRL}px;")
        header.addWidget(photo)
        if info.photo_url:
            widgets_by_url[info.photo_url] = photo

        text_col = QVBoxLayout()
        name_row = QHBoxLayout()
        flag = QLabel()
        flag.setFixedSize(20, 14)
        flag.setScaledContents(True)
        name_row.addWidget(flag)
        if info.nation_flag_url:
            widgets_by_url[info.nation_flag_url] = flag
        season = QLabel()
        season.setFixedSize(28, 20)
        season.setScaledContents(True)
        name_row.addWidget(season)
        if info.season_icon_url:
            widgets_by_url[info.season_icon_url] = season
        name_lb = QLabel(f"{info.name}  ·  {info.position}  ·  OVR {info.ovr or NA}")
        nf = QFont()
        nf.setPointSize(T.PT_XL)
        nf.setBold(True)
        name_lb.setFont(nf)
        name_row.addWidget(name_lb)
        name_row.addStretch(1)
        text_col.addLayout(name_row)

        sub_lb = QLabel(f"{info.nation}  ·  {info.height}  ·  {info.weight}  ·  "
                        f"{info.body_type}  ·  주발 {info.strong_foot}(약발 {info.weak_foot})")
        sub_lb.setStyleSheet(f"color: {T.TEXT_DIM};")
        text_col.addWidget(sub_lb)

        stars = "★" * info.skill_moves + "☆" * max(info.skill_moves_max - info.skill_moves, 0)
        fame_lb = QLabel(f"명성 {info.fame}  ·  개인기 {stars}")
        fame_lb.setStyleSheet(f"color: {T.WARN};")
        text_col.addWidget(fame_lb)
        text_col.addStretch(1)
        header.addLayout(text_col, 1)
        outer.addLayout(header)

        tabs = QTabWidget()
        tabs.addTab(self._build_ability_tab(info, current_grade), "능력치")
        tabs.addTab(self._build_trait_tab(info, widgets_by_url), "특징")
        tabs.addTab(self._build_price_tab(info, current_grade), "시세")
        tabs.addTab(self._build_club_history_tab(info), "클럽 경력")
        tabs.addTab(self._build_position_ovr_tab(info), "포지션별 OVR")
        outer.addWidget(tabs, 1)
        return widgets_by_url

    # PC 데이터센터 축구장 그림과 같은 줄 구성(공격 → 골키퍼 순)
    POSITION_OVR_ROWS = [
        ("공격", ["ST", "CF", "LW", "RW"]),
        ("미드필더", ["CAM", "CM", "CDM", "LM", "RM"]),
        ("수비", ["CB", "SW", "LB", "RB", "LWB", "RWB"]),
        ("골키퍼", ["GK"]),
    ]

    def _build_position_ovr_tab(self, info: playerinfo.PlayerInfo) -> QWidget:
        """포지션별 오버롤 — PC 데이터센터 선수 상세의 축구장 그림에 있는
        16개 값. fetch_player_ability 응답의 ovr_set 블록에서 오며, 카드
        기본 상태(1강·적응도 +1) 기준으로 한 번만 조회한다."""
        w = QWidget()
        v = QVBoxLayout(w)
        status = QLabel("불러오는 중…")
        status.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(status)
        grid = QGridLayout()
        grid.setSpacing(8)
        v.addLayout(grid)
        v.addStretch(1)

        def render(sim: playerinfo.AbilitySim) -> None:
            try:
                if not sim.position_ovrs:
                    status.setText("포지션별 OVR 정보가 없습니다.")
                    return
                status.setText("1강 · 적응도 +1 기준")
                for r, (cap_text, codes) in enumerate(self.POSITION_OVR_ROWS):
                    cap = QLabel(cap_text)
                    cap.setStyleSheet(f"color: {T.TEXT_DIM};")
                    grid.addWidget(cap, r, 0)
                    for c, code in enumerate(codes, start=1):
                        val = sim.position_ovrs.get(code)
                        if val is None:
                            continue
                        cell = QLabel(
                            f"<span style='color:{T.TEXT_DIM}'>{code}</span> "
                            f"<b style='color:{playerinfo.stat_color(val)}'>{val}</b>")
                        grid.addWidget(cell, r, c)
            except RuntimeError:
                pass  # 다이얼로그가 닫힌 뒤 응답 도착 — 무시

        def on_failed(msg: str) -> None:
            try:
                status.setText(f"조회 실패: {msg}")
            except RuntimeError:
                pass

        loader = AbilitySimLoader(info.sp_id, 1, playerinfo.ADAPT_DEFAULT,
                                  0, 0, 0, 0, 0)
        self._position_ovr_loader = loader
        loader.loaded.connect(render)
        loader.failed.connect(on_failed)
        loader.start()
        return w

    def _build_ability_tab(self, info: playerinfo.PlayerInfo,
                           current_grade=None) -> QWidget:
        """강화·적응도·팀컬러(소속/강화/관계) 시뮬레이터 — PC 데이터센터의
        "선수 정보 변경" 팝업과 같은 조작을, 그 팝업이 부르는 것과 같은
        엔드포인트(playerinfo.fetch_player_ability)로 그대로 재현한다.
        로컬 계산이 아니라 매 조작마다 넥슨 서버에 다시 물어보므로(팀컬러
        보너스 조합표를 넥슨이 공개하지 않아 근사할 방법이 없다) 콤보를
        바꿀 때마다 짧게 "계산 중…" 이 뜬다."""
        w = QWidget()
        v = QVBoxLayout(w)
        sp_id = info.sp_id

        status = QLabel("")
        status.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(status)

        opt_row = QHBoxLayout()
        opt_row.addWidget(QLabel("강화"))
        cb_strong = NoScrollComboBox()
        for lvl in playerinfo.STRONG_LEVELS:
            cb_strong.addItem(f"{lvl}강", lvl)
        # 기본은 1강(1카) — 홈페이지 첫 화면과 같은 기준으로 보여준다.
        cb_strong.setCurrentIndex(cb_strong.findData(1))
        opt_row.addWidget(cb_strong)
        opt_row.addSpacing(12)
        opt_row.addWidget(QLabel("적응도"))
        cb_adapt = NoScrollComboBox()
        for a in playerinfo.ADAPT_CHOICES:
            cb_adapt.addItem(f"+{a}", a)
        cb_adapt.setCurrentIndex(cb_adapt.findData(playerinfo.ADAPT_DEFAULT))
        opt_row.addWidget(cb_adapt)
        opt_row.addStretch(1)
        v.addLayout(opt_row)

        # 팀컬러 선택지는 fetch_player_ability 응답에 이 선수 전용으로 이미
        # 필터링돼 들어온다(수 개 수준) — 첫 응답이 오기 전까지만 비활성.
        # 레벨 UI는 없다: 소속 팀컬러는 항상 그 팀컬러의 최대 레벨로 자동
        # 조회하고(아래 club_max_lv), 강화 팀컬러는 항목 자체에 레벨이
        # 박혀 있으며("Lv.1 백금빛 물결"), 관계 팀컬러는 레벨 개념이 없다.
        def make_teamcolor_combo() -> NoScrollComboBox:
            combo = NoScrollComboBox()
            combo.addItem("(선택 안 함)", 0)
            combo.setCurrentIndex(0)
            combo.setEnabled(False)
            return combo

        tc_row1 = QHBoxLayout()
        tc_row1.addWidget(QLabel("소속 팀컬러"))
        cb_tc = make_teamcolor_combo()
        tc_row1.addWidget(cb_tc, 1)
        v.addLayout(tc_row1)

        tc_row2 = QHBoxLayout()
        tc_row2.addWidget(QLabel("강화 팀컬러"))
        cb_tc_en = make_teamcolor_combo()
        tc_row2.addWidget(cb_tc_en, 1)
        v.addLayout(tc_row2)

        tc_row3 = QHBoxLayout()
        tc_row3.addWidget(QLabel("관계 팀컬러"))
        cb_tc_feature = make_teamcolor_combo()
        tc_row3.addWidget(cb_tc_feature, 1)
        v.addLayout(tc_row3)

        ovr_lb = QLabel("OVR -")
        ovr_lb.setStyleSheet(f"color: {T.ACCENT}; font-weight: bold;")
        v.addWidget(ovr_lb)

        group_cards: dict[str, StatCard] = {}
        grow_row = QHBoxLayout()
        for name in playerinfo.GROUP_NAMES:
            card = StatCard(name, T.ACCENT)
            group_cards[name] = card
            grow_row.addWidget(card)
        v.addLayout(grow_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setSpacing(4)
        v.addWidget(scroll, 1)
        scroll.setWidget(grid_host)

        # 소속 팀컬러별 최대 레벨 — 팀컬러마다 다르고(대부분 4, Winning
        # Streak 는 3) 범위 밖을 보내면 넥슨이 에러 페이지를 돌려주므로,
        # 모르는 팀컬러는 일단 Lv.1(항상 유효)로 조회하고 응답의 레벨
        # 선택지(sim.club_levels)에서 최대치를 배운 뒤 자동 재조회한다.
        club_max_lv: dict[int, int] = {}

        # 매 응답마다 콤보를 그 선수 전용 목록으로 다시 채운다. 강화 팀컬러
        # 목록이 강화 단계에 따라 달라지므로 "한 번 채우고 끝"이 아니다.
        # blockSignals 로 재채움 중 currentIndexChanged → refresh() 무한루프를
        # 막고, 현재 선택은 새 목록에 남아 있으면 유지한다.
        def rebuild_combo(combo: NoScrollComboBox,
                          options: list[tuple]) -> None:  # (userData, 표시명)
            keep = combo.currentData() or 0
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("(선택 안 함)", 0)
            for data, name in options:
                combo.addItem(name, data)
            # findData 는 튜플 userData 비교가 미덥지 않아 직접 훑는다.
            idx = next((i for i in range(combo.count())
                        if combo.itemData(i) == keep), 0)
            combo.setCurrentIndex(idx)
            combo.setEnabled(True)
            combo.blockSignals(False)

        def render(sim: playerinfo.AbilitySim) -> None:
            try:
                status.setText("")
                rebuild_combo(cb_tc, sim.club_options)
                rebuild_combo(cb_tc_en, [((eid, lv), label)
                                         for eid, lv, label in sim.enhance_options])
                rebuild_combo(cb_tc_feature, sim.feature_options)
                # 선택된 소속 팀컬러의 최대 레벨을 처음 배웠으면 그 레벨로 재조회
                club_id = cb_tc.currentData() or 0
                if club_id and sim.club_levels:
                    best = max(sim.club_levels)
                    if club_max_lv.get(club_id) != best:
                        club_max_lv[club_id] = best
                        refresh()
                        return
                ovr_lb.setText(f"OVR {sim.ovr if sim.ovr is not None else NA}")
                for name, card in group_cards.items():
                    gv = sim.groups.get(name)
                    card.set(str(gv if gv is not None else NA))
                    if gv is not None:
                        card.value.setStyleSheet(
                            f"color: {playerinfo.stat_color(gv)}; border: none;")
                while grid.count():
                    item = grid.takeAt(0)
                    if item.layout():
                        self._clear(item.layout())
                        item.layout().deleteLater()
                cols = 3
                for i, (name, val) in enumerate(sim.abilities.items()):
                    r, c = divmod(i, cols)
                    lb = QLabel(name)
                    lb.setStyleSheet(f"color: {T.TEXT_DIM};")
                    vb = QLabel(str(val))
                    # 홈페이지와 같은 구간 기준으로 값에 색을 입힌다
                    vb.setStyleSheet(
                        f"color: {playerinfo.stat_color(val)}; font-weight: bold;")
                    pair = QHBoxLayout()
                    pair.addWidget(lb)
                    pair.addStretch(1)
                    pair.addWidget(vb)
                    grid.addLayout(pair, r, c)
            except RuntimeError:
                pass  # 다이얼로그가 이미 닫힌 뒤 응답이 도착함 — 무시

        def on_failed(msg: str) -> None:
            try:
                status.setText(f"능력치 계산 실패: {msg}")
            except RuntimeError:
                pass

        def refresh() -> None:
            if self._ability_sim_loader and self._ability_sim_loader.isRunning():
                self._ability_sim_loader.loaded.disconnect()
                self._ability_sim_loader.failed.disconnect()
            status.setText("계산 중…")
            club_id = cb_tc.currentData() or 0
            en = cb_tc_en.currentData() or (0, 0)  # (id, lv) — 항목에 레벨 내장
            loader = AbilitySimLoader(
                sp_id, cb_strong.currentData(), cb_adapt.currentData(),
                club_id, club_max_lv.get(club_id, 1) if club_id else 0,
                en[0], en[1], cb_tc_feature.currentData() or 0)
            self._ability_sim_loader = loader
            loader.loaded.connect(render)
            loader.failed.connect(on_failed)
            loader.start()

        cb_strong.currentIndexChanged.connect(refresh)
        cb_adapt.currentIndexChanged.connect(refresh)
        cb_tc.currentIndexChanged.connect(refresh)
        cb_tc_en.currentIndexChanged.connect(refresh)
        cb_tc_feature.currentIndexChanged.connect(refresh)

        refresh()
        return w

    @staticmethod
    def _build_trait_tab(info: playerinfo.PlayerInfo,
                         widgets_by_url: dict[str, QLabel]) -> QWidget:
        w = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        host = QWidget()
        v = QVBoxLayout(host)
        if not info.traits:
            lb = QLabel("이 카드에 등록된 특성이 없습니다.")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            v.addWidget(lb)
        for trait in info.traits:
            row = QHBoxLayout()
            icon = QLabel()
            icon.setFixedSize(28, 28)
            icon.setScaledContents(True)
            row.addWidget(icon)
            if trait.icon_url:
                widgets_by_url[trait.icon_url] = icon
            text_col = QVBoxLayout()
            name_lb = QLabel(trait.name)
            name_lb.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            text_col.addWidget(name_lb)
            if trait.desc:
                desc_lb = QLabel(trait.desc)
                desc_lb.setWordWrap(True)
                desc_lb.setStyleSheet(f"color: {T.TEXT_DIM};")
                text_col.addWidget(desc_lb)
            row.addLayout(text_col, 1)
            v.addLayout(row)
        v.addStretch(1)
        scroll.setWidget(host)
        outer = QVBoxLayout(w)
        outer.addWidget(scroll)
        return w

    @staticmethod
    def _build_price_tab(info: playerinfo.PlayerInfo, current_grade=None) -> QWidget:
        w = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setSpacing(4)
        cols = 2  # 시세 문자열이 길어서("3,660,000,000,000 BP") 3열이면 가로 스크롤이 생긴다
        for i, grade in enumerate(sorted(info.prices)):
            r, c = divmod(i, cols)
            price = info.prices[grade]
            cell = QFrame()
            cell.setObjectName("priceCell")   # 이름으로만 — "QFrame" 이면 안의 QLabel(QFrame 자식 클래스)까지 테두리가 붙었다
            cell.setStyleSheet(
                f"QFrame#priceCell {{ background: {T.PANEL}; border: 1px solid "
                f"{T.ACCENT if grade == current_grade else T.BORDER}; border-radius: {T.RADIUS_CTRL}px; }}")
            cv = QVBoxLayout(cell)
            cv.setContentsMargins(8, 4, 8, 4)
            if grade:
                grade_lb = GradeBadge(grade)
            else:
                grade_lb = QLabel("기본")
                grade_lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            price_lb = QLabel(price)
            price_lb.setWordWrap(True)
            price_lb.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            cv.addWidget(grade_lb)
            cv.addWidget(price_lb)
            grid.addWidget(cell, r, c)
        scroll.setWidget(host)
        outer = QVBoxLayout(w)
        outer.addWidget(scroll)
        return w

    @staticmethod
    def _build_club_history_tab(info: playerinfo.PlayerInfo) -> QWidget:
        w = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        host = QWidget()
        v = QVBoxLayout(host)
        if not info.club_history:
            lb = QLabel("클럽 경력 정보가 없습니다.")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            v.addWidget(lb)
        for stint in info.club_history:
            row = QHBoxLayout()
            period_lb = QLabel(stint.period)
            period_lb.setFixedWidth(110)
            period_lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            club_lb = QLabel(stint.club + ("  (임대)" if stint.loan else ""))
            club_lb.setStyleSheet(f"color: {T.TEXT};")
            row.addWidget(period_lb)
            row.addWidget(club_lb, 1)
            v.addLayout(row)
        v.addStretch(1)
        scroll.setWidget(host)
        outer = QVBoxLayout(w)
        outer.addWidget(scroll)
        return w

    def _render_grade_tab(self) -> None:
        """승률 그래프 [등급] — 등급 계단 · 슈퍼 챔피언스 기록 · 그리고 [점수·예측](_render_elo). 검색·시즌 전환마다 _render_all 이 부른다."""
        self._render_division()
        self._render_sc_records()
        self._render_elo()

    def _render_division(self) -> None:
        """등급 계단 재료 — 저장된 전체의 등급 이력을 이번 시즌 시작으로 자른다(66 G1 · R1). 시즌 시작은 점수 그래프와 같은
        `season_span` 이라 시즌표·ELO 가 도착할 때도 다시 부른다(M2)."""
        data = self._elo.get(self._ouid) if self._ouid else None
        start, known = season_span(self._rank_seasons, data.snap_season_start if data else None, datetime.now())
        self._div_span = (start, known)
        self._div_runs = core.division_runs(self._div_trend_all(), since=start) if self._ouid else []
        self.zoom_division.set_labels([f"{r.start:%m/%d}" for r in self._div_runs], self._ouid)
        self.zoom_division.setVisible(len(self._div_runs) >= 3)
        self._draw_division()
        self._load_division_badges()

    def _draw_division(self) -> None:
        """등급 계단 — 확대 막대(zoom_division)가 고른 구간만. 머리 줄(현재 · 시즌 최고)은 늘 시즌 전체."""
        lo, hi = self.zoom_division.span()
        runs = self._div_runs[lo:hi + 1]
        start, known = self._div_span
        if runs and not self.zoom_division.is_full():
            tail = f"{runs[0].start:%m/%d}~{runs[-1].end:%m/%d}"
        else:
            tail = season_title(start, known) if start is not None else ""
        self.gb_division.setTitle(f"등급: {tail}" if tail else "등급")
        head = None
        if self._div_runs:
            head = (self._div_runs[-1].division, min(r.division for r in self._div_runs),
                    "시즌 최고" if known else "기간 최고")   # R2 — 시즌을 모르면 그 70일을 시즌이라 부르지 않는다
        entries = set(self._sc_entries()[0])
        self.division_chart.set_bands({div: col for div in {r.division for r in self._div_runs}
                                       if (col := T.division_band(self._division_icon_key(div)))})   # 110 B2 — 시즌 전체 기준이라 확대해도 색이 같다
        self.division_chart.set_data(runs, self._division_names,
                                     markers=[i for i, r in enumerate(runs) if r.start in entries], head=head)

    def _load_division_badges(self) -> None:
        """축·머리 줄 배지 — 표 칸 그림과 같은 길(images.icon_url · IconLoader · 캐시 폴더). 못 받으면 그 등급만 글자."""
        entries = []
        for div in sorted({r.division for r in self._div_runs} - self._div_badge_tried):
            url = images.icon_url("division", self._division_icon_key(div))
            if url:
                self._div_badge_tried.add(div)
                entries.append(("division", div, url))
        if not entries:
            return
        loader = IconLoader(entries, self._icon_dir)
        loader.loaded.connect(lambda _k, div, path: self._on_division_badge(div, path))
        loader.finished.connect(lambda ld=loader: self._icon_loaders.remove(ld) if ld in self._icon_loaders else None)
        self._icon_loaders.append(loader)
        loader.start()

    def _on_division_badge(self, div: int, path: str) -> None:
        pm = QPixmap(path)
        if pm.isNull():
            Path(path).unlink(missing_ok=True)   # 깨진 캐시 — 지우고 글자로
            return
        self._div_badges[div] = pm
        self.division_chart.set_badges(self._div_badges)

    # ── ELO 그래프 (1.3.1 · 13) ──────────────────────────────────────────────
    def _load_elo(self, ouid: str | None = None) -> None:
        """EloLoader 를 띄운다 — 계정을 연 뒤(_on_loaded 전부) · 이번 검색 ELO 를 적은 뒤(elo_saved) · 수집 회차 끝.
        요청 번호를 올려 두고 elo_ready 는 그 계정의 마지막 번호만 받는다(늦게 끝난 옛 읽기가 새 값을 덮지 않게)."""
        ouid = ouid or self._ouid
        if not ouid:
            return
        self._elo_workers = [w for w in self._elo_workers if w.isRunning()]
        req = self._elo_req.get(ouid, 0) + 1
        self._elo_req[ouid] = req
        w = EloLoader(ouid, req, self._opp_score_matches(ouid))
        w.elo_ready.connect(self._on_elo_ready)
        self._elo_workers.append(w)
        w.start()

    def _opp_score_matches(self, ouid: str) -> list | None:
        """57 K3 — EloLoader 에 줄 [(match_id, 경기 시각, 상대)]. 관문 미달·지금 계정이 아니면 None(그 읽기를 안 한다).
        원본(RANK_RAW_KEEP_DAYS) 밖 경기는 줘도 짝이 없다 — 하루 여유를 두고 자른다."""
        if ouid != self._ouid or not config.opp_score_allowed():
            return None
        since = datetime.now() - timedelta(days=config.RANK_RAW_KEEP_DAYS + 1)
        return [(m.match_id, m.match_date, m.opponent) for m in self._matches_all
                if m.match_date is not None and m.match_date >= since]

    def _on_elo_ready(self, ouid: str, data) -> None:
        if data is None or data.req != self._elo_req.get(ouid):
            return
        self._elo[ouid] = data
        if ouid == self._ouid:
            self._invalidate("matches")   # 57 K3 상대 점수 열
            self._render_elo()
            self._render_division()       # 스냅숏 시즌 시작이 바뀔 수 있다(66 M2)
            self._invalidate("elodist")   # 점수 분포의 검색 계정 선
            self._invalidate("wrelo")     # 승률→점수의 내 ELO(마지막 스냅숏에 없을 때)
            self._invalidate("poslevel")  # 자리별 수준의 라벨 조건(ⓗ — 가장 최근 순위)
            self._invalidate("distcmp")   # 분포 대비의 내 층(가장 최근 순위)
            self._invalidate("dashboard")  # 55 머리 줄 — 경기 받기 끝과 둘 중 늦게 온 쪽이 완성(J4)
            self._invalidate("rewards_rank")   # 57 K11 지금 등수로 본 순위 보상
            self._invalidate("calendar")       # 66 G5 카드 — 시즌 시작·예상 순위 보상
            self._invalidate("rewards")        # 66 G5b 같은 카드
            self._invalidate("records")        # 88 ② 시즌 최고 점수 갱신 · 지금 시즌 시작(경기 목록·대시보드는 위에서)
            self._invalidate("review")         # 97 점수·FC 칸과 최고 점수 카드가 점수 기록을 읽는다
        self._load_predict(ouid)    # EloLoader 를 띄우는 모든 경우 뒤에(진입점 표 다섯째 줄)

    def _load_predict(self, ouid: str | None) -> None:
        """PredictWorker 를 띄운다 — 요청 번호 규칙은 EloLoader 와 같다(늦게 끝난 옛 계산이 새 값을 덮지 않게)."""
        data = self._elo.get(ouid) if ouid else None
        if data is None:
            return
        self._pred_workers = [w for w in self._pred_workers if w.isRunning()]
        req = self._pred_req.get(ouid, 0) + 1
        self._pred_req[ouid] = req
        w = PredictWorker(ouid, req, data.rows, self._rank_seasons, self._season_notice())
        w.pred_ready.connect(self._on_pred_ready)
        self._pred_workers.append(w)
        w.start()

    def _on_pred_ready(self, ouid: str, payload) -> None:
        req, pr = payload
        if req != self._pred_req.get(ouid):
            return
        self._pred[ouid] = pr
        if ouid == self._ouid:
            self._render_predict()

    def stop_predict_workers(self) -> None:
        """[수집 기록 지우기] 전에 — cancel → wait(종료 정리와 같은 규칙). 지운 뒤 들고 있던 예측도 버린다."""
        for w in self._pred_workers:
            w.cancel()
            w.wait(3000)
        self._pred_workers = []
        self._pred.clear()
        self._render_predict()

    def _render_predict(self) -> None:
        pr = self._pred.get(self._ouid) if self._ouid else None
        # 3.16.1 사용자: "시즌 말 컷" 묶음(카드·시즌별 최종 컷·막판 상승폭)을 빼고 예측은 한 줄만. 못 냈으면 원인 문구
        line = prediction_line(pr) if pr is not None and pr.ok else ""
        self.lb_elo_predict.setText(line or (core.describe_prediction(pr) if pr is not None and not pr.ok else ""))
        self.lb_elo_predict.setVisible(pr is not None and config.WEB_DATA and bool(self.lb_elo_predict.text()))

    def _elo_points(self) -> list[dict]:
        data = self._elo.get(self._ouid) if self._ouid else None
        if data is None:
            return []
        start = elo_season_start(self._rank_seasons, data.snap_season_start, datetime.now())
        return elo_daily_points(data.rows, start)

    def _render_elo(self) -> None:
        """들고 있는 self._elo[self._ouid] 로만 그린다(읽기 없음 — _render_grade_tab 이 검색·시즌 전환마다 부른다)."""
        data = self._elo.get(self._ouid) if self._ouid else None
        pts = self._elo_points()
        start, known = season_span(self._rank_seasons, data.snap_season_start if data else None, datetime.now())
        self._elo_title = f"ELO(랭킹 점수): {season_title(start, known)}"   # 견주기 모드 제목은 _on_elo_cmp_changed
        self.gb_team_value.setTitle(f"구단가치: {season_title(start, known)}")
        self.lb_elo_tier.setText(rank_tier_change_text(pts))
        self.lb_elo_tier.setVisible(bool(pts))
        self.lb_elo_note.setText(self._elo_note(data, pts))
        self.lb_elo_note.setVisible(bool(self.lb_elo_note.text()))
        self._render_elo_track_button(data)
        self._render_predict()
        report = score_report_lines(pts, data.rows if data else [], self._season_wins(), data.club if data else None, start)
        self.lb_elo_report.setText("<br>".join(report))
        self.lb_elo_report.setVisible(bool(report))
        self.zoom_elo.set_labels([p["at"].strftime("%m/%d") for p in pts], self._ouid)
        has_seasons = bool(self._rank_seasons)
        self.seg_elo_cmp.set_option_enabled(1, has_seasons, "" if has_seasons else "시즌표가 없어 시즌끼리 견줄 수 없습니다")
        if not has_seasons:
            self.seg_elo_cmp.set_current(0)
        self._on_elo_cmp_changed()
        self._render_team_value(data, start)
        self._render_squad_cmp()

    def _render_squad_cmp(self) -> None:
        """[점수·예측] 같은 OVR 대비(122 ③) — 쥔 값으로만 칠한다(낡았으면 계산을 띄우고 끝나면 _on_squad_cmp_ready 가 다시 부른다)."""
        res = self._squad_cmp_value() if self._ouid else None
        lines = squad_cmp_lines(res)
        self.squad_cmp_shown = lines
        self.gb_squad_cmp.setVisible(bool(lines))
        if not lines:
            self._fill(self.tbl_squad_cells, [])
            return
        self.lb_squad_cmp.setText("<br>".join(lines))
        cells = res.cells if res is not None and res.state in (squadcmp.OK, squadcmp.FEW) else []
        self.lb_squad_cells.setText(f"OVR 구간별 평균 점수 · 1만 위 문턱 {res.cut:,.0f}점" if cells and res.cut is not None
                                    else "OVR 구간별 평균 점수")
        self.lb_squad_cells.setVisible(bool(cells))
        self.tbl_squad_cells.setVisible(bool(cells))
        self._fill(self.tbl_squad_cells, [[(f"{c.ovr}" + (" (나)" if c.mine else ""), c.ovr), (f"{c.n:,}", c.n),
                                           (f"{c.mean:,.0f}", c.mean)] for c in cells], enable_sort=False)
        bold = QFont(self.tbl_squad_cells.font())
        bold.setBold(True)
        for r, c in enumerate(cells):
            if c.mine:
                for col in range(self.tbl_squad_cells.columnCount()):
                    item = self.tbl_squad_cells.item(r, col)
                    if item is not None:
                        item.setFont(bold)
        self.tbl_squad_cells.setSortingEnabled(True)

    def _on_elo_cmp_changed(self) -> None:
        """[이번 시즌 | 지난 시즌과 견주기] — 견주기는 가로축이 날짜가 아니라 경과 일수라 확대 막대를 숨긴다."""
        cmp = self.seg_elo_cmp.current() == 1
        if not cmp:                          # 견주기 제목은 기준(진행률·일수)을 아는 _draw_elo_compare 가 단다
            self.gb_elo.setTitle(self._elo_title)
        self.zoom_elo.setVisible(not cmp and len(self._elo_points()) >= 3)
        if not cmp:
            self.zoom_elo_cmp.setVisible(False)   # 견주기면 _draw_elo_compare 가 점 수로 정한다
            self.elo_span_shown = None
            self.elo_pace_summary_shown = None
            self.tbl_elo_reach.setVisible(False)
            self.elo_diff_chart.setVisible(False)
            self.elo_quick_row.setVisible(False)
        self.seg_elo_view.setVisible(cmp)
        self.seg_elo_axis.setVisible(cmp)
        self.lb_elo_cmp.setVisible(cmp)
        self.tbl_elo_cmp.setVisible(cmp)
        self._draw_elo_chart()

    def _draw_elo_chart(self) -> None:
        """ELO 그래프 — 확대 막대(zoom_elo)가 고른 날만(55 G1). 견주기 모드면 _draw_elo_compare."""
        if self.seg_elo_cmp.current() == 1:
            self._draw_elo_compare()
            return
        self.elo_pace_shown = None
        data = self._elo.get(self._ouid) if self._ouid else None
        lo, hi = self.zoom_elo.span()
        pts = self._elo_points()[lo:hi + 1]
        if len(pts) < 2:
            self.elo_chart.set_data([])
            self.elo_chart.setVisible(False)
            self.lb_elo_band.setVisible(False)
            return
        self.elo_chart.setVisible(True)
        band = [day_band(p["lo"], p["hi"], p["n"]) for p in pts]
        vals = [p["elo"] for p in pts] + [v for b in band if b for v in b]   # 축이 띠까지 덮게(M6)
        refs = []
        for i, rank in enumerate(config.ELO_CUT_LINES):
            series = []   # 창 앞 값도 넘긴다 — 계단선이 첫 점 날짜에 유효했던 컷부터 긋는다
            for t, e in (data.cuts.get(rank) or []):
                try:
                    series.append((datetime.fromisoformat(t).date(), e))
                except ValueError:
                    continue
            if series:
                refs.append((f"{rank:,}위", series, T.CHART_NEUTRAL if i else T.CHART_CUT))
        ranks = [p.get("rank") or None for p in pts]
        legend = [("점수", T.CHART_LINE, False)] + ([("순위", T.CHART_RANK, True)] if any(ranks) else [])
        self.elo_chart.set_data(
            [(p["at"].strftime("%m/%d"),
              p["elo"], None) for p in pts],
            axis=charts.Axis.fit_grid(vals), avg=False, x_dates=[p["at"].date() for p in pts], ref_series=refs,
            ranks=ranks,   # 57 K5 — 순위 점선(오른쪽 축) · 1만 위 밖인 날은 끊긴다
            band=band, legend=legend, headline=f"{self._elo_points()[-1]['elo']:,.2f}")
        self.lb_elo_band.setVisible(any(band))
        self.elo_chart.setToolTip(self._elo_cut_tip(data))

    def _draw_elo_compare(self) -> None:
        """지난 시즌과 견주기 — 경과 일수 축 두 줄(시즌 돌아보기 승률 그래프와 같은 꼴). 컷·순위·띠는 그리지 않는다(날짜가 다른 두 시즌)."""
        data = self._elo.get(self._ouid) if self._ouid else None
        now = datetime.now()
        p = core.elo_pace(data.rows if data else [], core.season_spans(self._rank_seasons, now), now)
        self.elo_pace_shown = p
        self.lb_elo_band.setVisible(False)
        self.elo_chart.setToolTip("")
        length, estimated = self._season_length(p)
        # 가로축 기준(3.16.3 P1·P4) — 진행률을 골라도 두 시즌 길이 중 하나를 모르면 일수로 그리고 진행률 칸을 잠근다
        want_pct = self.elo_axis_index(self._settings().value(self.ELO_AXIS_KEY)) == 0
        can_pct = p is not None and bool(length) and bool(p.prev_days)
        by_pct = want_pct and can_pct
        self.elo_cmp_by_pct = by_pct
        self.seg_elo_axis.set_option_enabled(0, can_pct, "" if can_pct else elo_axis_note(p, length))
        self.seg_elo_axis.set_current(0 if by_pct else 1)
        self.gb_elo.setTitle(f"ELO(랭킹 점수): 이번 시즌과 지난 시즌 ({'시즌 진행률' if by_pct else '시즌 시작부터 며칠째'})")
        days = elo_cmp_days(p, length, by_pct)
        zb = self.zoom_elo_cmp
        # 처음엔 전체(3.16.4 사용자 "구간은 정할수 있되 전체 그래프를 보여주는걸로") — 3.16.3 은 겹친 날부터 확대해 열었다
        zb.set_labels([c.label for c in days], self._ouid)
        zb.setVisible(len(days) >= 3)
        lo, hi = zb.span() if len(days) >= 3 else (0, max(len(days) - 1, 0))
        curve = days[lo:hi + 1]
        # 고른 구간 줄은 오늘까지 — 뒤 칸(지난 시즌만)을 골라도 이번 시즌은 오늘 값으로 센다
        hi_k = min(curve[-1].k, days[cmp_last_cur(days)].k) if curve else 0
        self.elo_span_shown = (core.elo_pace_span([(c.k, c.cur, c.prev) for c in days], curve[0].k, hi_k,
                                                  [(c.k, c.rank, c.prev_rank) for c in days])
                               if sum(1 for c in curve if c.k <= hi_k) >= 2 else None)
        summary = core.elo_pace_summary(p, self.elo_span_shown, length, estimated)
        self.elo_pace_summary_shown = summary
        self._fill(self.tbl_elo_cmp, elo_pace_rows(summary, by_pct), enable_sort=False)
        self.tbl_elo_cmp.setVisible(bool(self.tbl_elo_cmp.rowCount()))
        view = self.seg_elo_view.current()
        reach = view == self.ELO_VIEWS.index("점수별 도달")
        self.tbl_elo_reach.setVisible(reach)
        self._elo_cmp_days = days
        self.elo_quick_row.setVisible(len(days) >= 3 and not reach)   # 구간 막대가 보일 때만(점 셋부터)
        self.elo_diff_chart.setVisible(False)    # 그래프를 그린 칩만 아래에서 다시 켠다
        if reach:                            # 그래프 대신 표 — 시즌 전체라 구간 막대도 숨긴다
            ms = core.elo_milestones(p, season_days=length if by_pct else None)
            self.elo_milestones_shown = ms
            self._fill(self.tbl_elo_reach, elo_reach_rows(ms, bool(p and p.prev_by_day), by_pct), enable_sort=False)
            self.tbl_elo_reach.setVisible(bool(ms))
            zb.setVisible(False)
            self.elo_chart.set_data([])
            self.elo_chart.setVisible(False)
        else:
            self.elo_milestones_shown = None
            self._draw_elo_compare_chart(view, curve, p, estimated)
        note = elo_axis_note(p, length) if want_pct and not by_pct else ""
        self.lb_elo_cmp.setText("<br>".join(t for t in (note, elo_pace_text(p)) if t))

    def _on_elo_quick(self, kind: str) -> None:
        """빠른 구간 — 겹친 날(두 시즌 기록이 함께 있는 첫날부터) · 최근 ELO_QUICK_DAYS 일 · 전체. 끝은 늘 마지막 날.
        겹친 날은 그래프와 같은 짝의 지난 값을 본다(진행률 기준이면 진행률 짝 · 검토 R2)."""
        days = self._elo_cmp_days
        if len(days) < 2:
            return
        last = cmp_last_cur(days)            # 겹친 날·최근은 오늘까지 · 전체는 지난 시즌 끝까지(3.16.4)
        if kind == "overlap":
            lo = next((i for i, c in enumerate(days) if c.prev is not None), 0)
        elif kind == "recent":
            lo = next(i for i, c in enumerate(days) if c.k > days[last].k - config.ELO_QUICK_DAYS)
        else:
            lo, last = 0, len(days) - 1
        self.zoom_elo_cmp.set_span(min(lo, last - 1), last)   # 신호로 다시 그린다 · 점 둘은 남긴다

    def _on_elo_view_changed(self, i: int) -> None:
        self._settings().setValue(self.ELO_VIEW_KEY, self.ELO_VIEWS[i])
        self._draw_elo_chart()

    def _on_elo_axis_changed(self, i: int) -> None:
        self._settings().setValue(self.ELO_AXIS_KEY, ELO_AXES[i])
        self._draw_elo_chart()

    def _draw_elo_compare_chart(self, view: int, curve: list, p, estimated: bool = False) -> None:
        """견주기 그래프 — [점수] 두 시즌의 그날 실제 점수 · [순위] 두 시즌 순위(1위가 위).
        curve 는 고른 구간 안 `CmpDay` 목록(이번 시즌 기록이 있는 날). 점이 둘 미만이면 그래프를 숨긴다."""
        name = self.ELO_VIEWS[view]
        tail = [c for c in curve if c.cur is None]           # 오늘 뒤 — 지난 시즌 선만(3.16.4 · 늘 이번 칸 뒤에 온다)
        if name == "순위":
            main = [c for c in curve if c.cur is not None and c.rank is not None]   # 1만 위 밖인 날은 본 선에서 뺀다
            pts = [(c.label, -c.rank, None) for c in main]
            prev = [-c.prev_rank if c.prev_rank is not None else None for c in main + tail]
            axis = charts.RankAxis.fit([c.rank for c in main] + [c.prev_rank for c in main + tail])
            head = f"{main[-1].rank:,}위" if main else ""
        else:
            main = [c for c in curve if c.cur is not None]
            pts = [(c.label, c.cur, None) for c in main]
            prev = [c.prev for c in main + tail]
            axis = charts.Axis.fit_grid([v for _x, v, _g in pts] + [v for v in prev if v is not None])
            head = f"{main[-1].cur:,.2f}" if main else ""
        curve = main + tail
        if len(pts) < 2:
            self.elo_chart.set_data([])
            self.elo_chart.setVisible(False)
            self.elo_diff_chart.setVisible(False)
            return
        has_prev = any(b is not None for b in prev)
        if not has_prev and tail:                # 견줄 지난 값이 없으면 뒤 칸도 그릴 것이 없다
            curve, prev, tail = main, prev[:len(main)], []
        legend = [("이번 시즌", T.CHART_LINE, False)] + ([("지난 시즌", T.CHART_PREV, True)] if has_prev else [])
        # 그날 한 줄(툴팁)과 차이 막대 — 칩이 그린 값끼리의 차이(순위는 −순위라 앞서면 양수)
        vals = [v for _x, v, _g in pts] + [None] * len(tail)
        diffs = [v - m if m is not None and v is not None else None for v, m in zip(vals, prev)]
        tips = []
        for c, v, m, d in zip(curve, vals, prev, diffs):   # 날은 글자에서 다시 읽지 않는다("59%" → 59 · 검토 R4)
            cur_day = (p.span.start + timedelta(days=c.k - 1)).date() if p else None   # 날 k 는 시즌 시작 시각부터 24시간씩
            prev_day = (p.prev_span.start + timedelta(days=c.k_prev - 1)).date() if p and p.prev_span else None
            tips.append(elo_cmp_tip(name, c.k, v, m, d, c.rank, c.prev_rank, cur_day, prev_day,
                                    c.k_prev, c.label if c.pct is not None else None, estimated))
        self.elo_chart.set_data(pts, axis=axis, avg=False, ma=prev if has_prev else None, ma_name="지난 시즌",
                                legend=legend, headline=head, ma_color=T.CHART_PREV, ma_dashed=True,
                                tips=tips, hover_line=True, x_tail=[c.label for c in tail])
        self.elo_chart.setVisible(True)
        self.elo_diff_chart.set_data([c.label for c in curve], diffs, tips, ELO_DIFF_FMT[name], "이번 − 지난")
        self.elo_diff_chart.setVisible(has_prev)

    def _season_length(self, p) -> tuple[int | None, bool]:
        """이번 시즌 길이(일)와 추정 여부 — 공지가 있으면 공지, 없으면 추정 중앙값(`season_end_estimate` · 주간 요약과 같은 값).
        "곧 끝남"(경과가 최근 시즌보다 길다)이거나 추정의 시즌 시작이 견주기 시즌과 다르면 모른다(None)."""
        if p is None:
            return None, False
        today = date.today()
        e = core.season_end_estimate(self._rank_seasons, self._season_notice(), today)
        if e.start is None or e.guess is None or e.start != p.span.start.date():
            return None, False
        if e.guess.source == "notice":
            return (e.notice_end - e.start).days, False
        left = e.days_left()
        if e.guess.source != "estimate" or left is None:
            return None, False
        return (today + timedelta(days=left) - e.start).days, True

    def _render_team_value(self, data, start: datetime) -> None:
        """구단가치 일별(55 V1) — 점수 줄과 같이 적은 값(검색·따라가기). 점 2개 미만이면 그래프 대신 이유 한 줄."""
        self._tv_points = team_value_daily(data.rows if data else [], start)
        n = len(self._tv_points)
        note = ("넥슨 데이터센터의 구단가치입니다. 검색하거나 따라가기로 수집할 때 점수와 함께 적은 값이라, "
                "실제로 뛴 11명의 시세 합과 다를 수 있습니다.")
        if n < 2:
            note = ("아직 점이 모자랍니다. 검색할 때마다 한 점씩 쌓입니다(따라가기는 하루 한 점). " if config.WEB_DATA
                    else "홈페이지 데이터가 꺼져 있어 구단가치를 받지 않습니다. [정보·설정]에서 켤 수 있습니다. ") + note
        self.lb_team_value_note.setText(note)
        self.gb_team_value.setVisible(bool(self._ouid))
        self.zoom_team_value.set_labels([f"{t[0]:%m/%d}" for t in self._tv_points], self._ouid)
        self.zoom_team_value.setVisible(n >= 3)
        self._draw_team_value_chart()

    def _draw_team_value_chart(self) -> None:
        lo, hi = self.zoom_team_value.span()
        pts = self._tv_points[lo:hi + 1]
        self.team_value_chart.setVisible(len(pts) >= 2)
        if len(pts) < 2:
            self.team_value_chart.set_data([])
            self.lb_team_value_band.setVisible(False)
            return
        pts, extra = team_value_series(pts)   # 튀는 값은 선·축·띠에서 빼고 말풍선에만(3.16.5)
        vals = [t[1] / 1e8 for t in pts]   # 억 단위 — 축 글자가 원 단위면 13자리
        band = [day_band(lo / 1e8, hi / 1e8, n) for _d, _v, lo, hi, n in pts]
        axis = charts.Axis.fit_grid(vals + [v for b in band if b for v in b], steps=config.TEAM_VALUE_GRID_STEPS,
                                    max_cells=config.TEAM_VALUE_GRID_MAX_CELLS, fmt="{:,.0f}억", name="구단가치",
                                    floor=0)   # 띠까지(M6) · 0 밑은 없다
        axis = replace(axis, fmt=f"{{:,.{_step_decimals(axis.ticks[1] - axis.ticks[0])}f}}억")
        tips = None
        if extra is not None:   # 그래프 기본 말풍선 글(AreaTrendChart 의 tip)에 튀는 값만 붙인다
            tips = []
            for (d, _v, _lo, _hi, _n), x, b, more in zip(pts, vals, band, extra):
                tip = f"{d:%m/%d} · {axis.name} {axis.text(x)}"
                if b is not None:
                    tip += f" · 그날 {axis.text(b[0])}~{axis.text(b[1])}"
                tips.append(f"{tip} · {more}" if more else tip)
        self.team_value_chart.set_data([(f"{t[0]:%m/%d}", x, None) for t, x in zip(pts, vals)],
                                       axis=axis, avg=False, x_dates=[t[0] for t in pts], band=band,
                                       color=T.CHART_VALUE, headline=won_text(self._tv_points[-1][1]), tips=tips)
        self.lb_team_value_band.setVisible(any(band))

    @staticmethod
    def _elo_cut_tip(data) -> str:
        """그리지 않는 컷(1만 위 등)은 값만 툴팁으로 — 축을 넓혀 그래프를 찌그러뜨린다."""
        last = []
        for rank in config.RANK_CUT_RANKS:
            series = (data.cuts.get(rank) if data else None) or []
            if rank in config.ELO_CUT_LINES or not series:
                continue
            last.append(f"{rank:,}위 {series[-1][1]:,.0f}")
        return ("마지막 수집의 순위 컷: " + " · ".join(last)) if last else ""

    def _elo_note(self, data, pts: list[dict]) -> str:
        """빈 상태·안내는 원인별로(검토 B 8·9). 켜기 버튼은 두지 않는다 — 켜기는 동의 흐름이 있는 [정보·설정] 한 곳."""
        if not config.WEB_DATA:
            return "홈페이지 데이터가 꺼져 있어 ELO 를 받지 않습니다. [정보·설정]"
        out = []
        if pts and rank_tier_index(pts[-1].get("rank")) >= len(config.RANK_TIERS):
            out.append("1만 위 밖은 하루 기록이 없습니다")
        tracked = bool(data and data.tracked)
        if not config.RANK_COLLECT:
            if len(pts) < 2:
                out.append("검색할 때마다 한 점씩 쌓입니다. 랭킹 수집을 켜 두면 하루 한 점")
        elif tracked:
            if len(pts) < 2:
                out.append("다음 수집(하루 한 번) 뒤부터 그려집니다")
        else:
            out.append("검색할 때마다 한 점씩 쌓입니다. [따라가기]를 누르면 하루 한 점")
        return " · ".join(out)

    def _render_elo_track_button(self, data) -> None:
        b = self.btn_elo_track
        names = list(data.track_names) if data else []
        tracked = bool(data and data.tracked)
        b.setVisible(bool(self._ouid) and config.WEB_DATA)
        if tracked:
            b.setText("따라가기 그만")
            b.setEnabled(True)
            b.setToolTip("하루 한 번 기록을 그만 둡니다. 이미 쌓인 점은 남습니다")
            return
        b.setText(f"이 구단주 ELO 따라가기 ({len(names)}/{config.ELO_TRACK_MAX})")
        full = len(names) >= config.ELO_TRACK_MAX
        b.setEnabled(not full)
        if full:
            b.setToolTip(f"{config.ELO_TRACK_MAX}명까지 따라갈 수 있습니다. 지금 목록: " + ", ".join(names))
        elif not config.track_allowed():
            b.setToolTip("이용 안내 동의가 필요합니다. 누르면 안내 창이 열립니다")
        else:
            tip = "랭킹 수집이 켜져 있으면 하루 한 번 ELO·순위를 이어서 기록합니다(지울 때까지)"
            if self._rank is None or getattr(self._rank, "profile_sn", None) is None:
                tip += ". 1만 위 안일 때만 하루 기록이 쌓입니다"
            b.setToolTip(tip)

    def _on_elo_track_clicked(self) -> None:
        if not self._ouid:
            return
        data = self._elo.get(self._ouid)
        if not (data and data.tracked) and not config.track_allowed():
            self.ask_notice_update()
            if not config.track_allowed():
                return
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                if data and data.tracked:
                    store.track_remove(conn, self._ouid)
                else:
                    sn_ = getattr(self._rank, "profile_sn", None) if self._rank is not None else None
                    store.track_add(conn, self._ouid, sn_, self._nick or "")
            finally:
                conn.close()
        except store.TrackFull:
            self.statusBar().showMessage(f"따라가기는 {config.ELO_TRACK_MAX}명까지입니다.", 5000)
        except sqlite3.Error as e:
            self.statusBar().showMessage(f"따라가기 목록을 저장하지 못했습니다: {e}", 5000)
        self._load_elo(self._ouid)

    def _div_trend_all(self) -> list:
        """저장된 전체(_details_all — 시즌 필터 무시)의 경기마다 (일시, 등급) — 캐시.

        _render_grade_tab 은 지연 그리기 밖이라 검색·시즌 전환마다 돈다 — 1만 경기 훑기(약 10ms)를 매번 안 하게
        목록 id·길이·맨 앞 경기로 키를 잡는다(_narrate_scope 와 같은 방식)."""
        d = self._details_all
        key = (self._ouid, id(d), len(d), d[0].get("matchId") if d else None)
        if getattr(self, "_div_all_key", None) != key:
            self._div_all = core.division_trend(d, self._ouid) if self._ouid else []
            self._div_all_key = key
            self._sc_cache = core.division_entries(self._div_all, core.SUPER_CHAMPION_DIVISION_ID)
        return self._div_all

    def _sc_entries(self) -> tuple[list, bool]:
        """슈챔 진입 시각 — 저장된 전체에서(`_div_trend_all` 과 같은 캐시)."""
        self._div_trend_all()
        return self._sc_cache

    def _season_wins(self) -> list:
        """저장된 전체의 경기마다 (일시, 등급, 결과) — 55 머리 줄·리포트용 캐시(_sc_entries 와 같은 키)."""
        d = self._details_all
        key = (self._ouid, id(d), len(d), d[0].get("matchId") if d else None, core.filter_version())   # 109 J6
        if getattr(self, "_wins_cache_key", None) != key:
            self._wins_cache = core.win_divisions(d, self._ouid) if self._ouid else []
            self._wins_cache_key = key
        return self._wins_cache

    def _club_cells(self) -> list | None:
        """대시보드 머리 줄(55 H1~H6) — 계정이 없으면 None. 늘 이번 시즌(빠른 범위와 무관)."""
        if not self._ouid:
            return None
        data = self._elo.get(self._ouid)
        now = datetime.now()
        start, known = season_span(self._rank_seasons, data.snap_season_start if data else None, now)
        return club_cells(wins=self._season_wins(), rows=data.rows if data else [], pts=self._elo_points(),
                          club=data.club if data else None, season_start=start, today=now.date(),
                          mixed=core.mixed_of_matches(self._matches_all), known=known)

    SC_NEXON_MATCH_S = 60  # 넥슨 최근 달성 시각이 목록의 진입과 이만큼 안이면 같은 것으로 본다

    def _render_sc_records(self) -> None:
        """슈퍼 챔피언스 달성 기록 — _render_grade_tab 과 _on_max_division 둘 다 부른다.
        maxdivision 신호는 finished_ok 뒤에 오므로 _render_grade_tab 만 부르면 넥슨 줄이 늘 빠진다."""
        entries, at_start = self._sc_entries()
        dated = [m.match_date for m in self._matches_all if m.match_date is not None]
        first = min(dated).date() if dated else None
        by_day: dict = {}
        for t in entries:
            by_day.setdefault(t.date(), []).append(t)
        lines = [f"{d:%Y-%m-%d} · {len(ts)}번 ({' · '.join(f'{t:%H:%M}' for t in ts)})"
                 for d, ts in sorted(by_day.items(), reverse=True)]
        if at_start and first:
            lines.append(f"기록 시작({first:%Y-%m-%d}) 때 이미 슈퍼 챔피언스")
        self.lb_sc_list.setText("\n".join(lines) if lines else
                                "저장된 경기에는 슈퍼 챔피언스 달성 기록이 없습니다")
        self.lb_sc_nexon.setText(self._sc_nexon_text(entries, first) or "")
        self.lb_sc_nexon.setVisible(bool(self.lb_sc_nexon.text()))

    def _sc_nexon_text(self, entries: list, first) -> str | None:
        """넥슨 기록상 최근 달성이 목록에 없을 때만 한 줄. 최고가 슈챔이 아니면 없다."""
        info = self._max_division.get(self._ouid) if self._ouid else None
        if not info or info.get("division") != core.SUPER_CHAMPION_DIVISION_ID or not info.get("date"):
            return None
        at = None
        try:
            at = datetime.fromisoformat(info["at"]) if info.get("at") else None
        except ValueError:
            at = None
        if at is not None:
            if any(abs((t - at).total_seconds()) <= self.SC_NEXON_MATCH_S for t in entries):
                return None
        elif any(f"{t:%Y-%m-%d}" == info["date"] for t in entries):
            return None  # 옛 값(날짜만) — 날짜로 비교
        where = "저장된 경기 밖" if first is None or info["date"] < f"{first:%Y-%m-%d}" else \
            "저장된 경기에서는 못 찾았습니다. 그 사이 경기가 비었을 수 있습니다"
        return f"넥슨 기록상 최근 달성 {info['date']} ({where})"

    def _render_dashboard(self) -> None:
        """대시보드 — 카드마다 자기 상세 페이지와 같은 범위를 넘긴다."""
        matches, details = self._slice()
        unit, _counts, _usable = self._period_unit_now()
        periods = list(reversed(self._period_series(unit)))   # [기간별 성적] 그래프와 같은 점(U16)
        self.dashboard.render(DashboardInput(
            ouid=self._ouid,
            range_matches=matches, range_details=details,
            scope_matches=self._matches, scope_details=self._details,
            scope_name=self._scope_text(),
            range_label=self._range_text(len(matches)),
            trend_points=self._period_points(unit, periods),
            trend_weights=[p.rated for p in periods],
            trend_scope=("누적 전체" if unit == "시즌" else self._scope_text()) + " · " + self.PERIOD_SCOPE_TEXT[unit],
            story=self._narrate_scope(),
            club_cells=self._club_cells(),
            records=[(a.title, f"{a.when:%m-%d}") for a in core.recent_records(self._records(), datetime.now())],
            day_player=self._day_player(),
            streak_note=self._streak_note(),
            headline=self._headline(),
            report=self._dashboard_report(),
            emblem=self._dash_emblem(),
            squad_cmp=squad_cmp_dash(self._squad_cmp_value() if self._ouid else None)))
        self._load_dash_emblem()

    def _load_dash_emblem(self) -> None:
        """110 B3 — 머리 줄 엠블럼 그림. 표 칸 그림과 같은 길(images.icon_url · IconLoader · 캐시 폴더)만 쓴다.
        주소가 비면(단일 팀 teamcolor/ 엠블럼 · 모르는 종류) 받지 않고 빈칸 그대로."""
        old, self._dash_emblem_loader = self._dash_emblem_loader, None
        if old is not None and old.isRunning():
            old.cancel()   # 물러난 로더는 _icon_loaders 에 남아 종료 표가 기다린다
        key = self.dashboard.emblem_key
        url = images.icon_url("emblem", key) if key else ""
        if not url:
            return
        loader = IconLoader([("emblem", key, url)], self._icon_dir)
        loader.loaded.connect(lambda _k, k, path: self.dashboard.put_emblem(k, path))
        loader.finished.connect(lambda ld=loader: self._icon_loaders.remove(ld) if ld in self._icon_loaders else None)
        self._dash_emblem_loader = loader
        self._icon_loaders.append(loader)
        loader.start()

    def _streak_note(self):
        """97 Y1 — 지금 연패 중일 때만(저장 전체 기준 · 시즌 필터·빠른 범위 무관). 조건 밖이면 None."""
        if not self._ouid or not self._matches_all:
            return None
        return core.streak_note(self._matches_all, self._match_ctx, datetime.now())

    def _dashboard_report(self) -> ScoreParts | None:
        """65 M1 리포트·해설 재료 — 점수·예측 탭 리포트(R1~R3)와 같은 계산(season_score_report)."""
        data = self._elo.get(self._ouid) if self._ouid else None
        if data is None:
            return None
        pts = self._elo_points()
        start = elo_season_start(self._rank_seasons, data.snap_season_start, datetime.now())
        rep = season_score_report(pts, data.rows, start)
        if rep is None:
            return None
        band = core.dd_band(data.club.peaks_dd, rep.peak) if data.club is not None else None
        dr = core.decisive_rate(self._season_wins(), datetime.combine(rep.first_day, datetime.min.time()))
        return ScoreParts(rep, band, dr)

    def _headline(self) -> str | None:
        """57 K6 — 흐름 분석 문장(같은 범위 캐시)과 점수 리포트 낙폭 중 순서표대로 하나."""
        data = self._elo.get(self._ouid) if self._ouid else None
        dd = None
        if data is not None:
            pts = self._elo_points()
            start = elo_season_start(self._rank_seasons, data.snap_season_start, datetime.now())
            dd = drawdown_headline(season_score_report(pts, data.rows, start), data.club)
        return core.headline(self._narrate_scope(), dd)

    def _render_seasons(self) -> None:
        groups = self._season_groups()
        start = self._season_map().ongoing_start   # 진행 중의 시작 — 시즌표가 낡았으면 새 번호 묶음의 첫 경기(M10)
        mixed = core.mixed_of_matches(self._matches_all)   # 시즌끼리 견주므로 표 하나(누적 전체)로 한 번
        sums = [summarize(group, mixed) for _, group in groups]
        divs = core.season_divisions(core.division_trend(self._details_all, self._ouid), groups)
        name = lambda div: self._division_names.get(div, str(div))  # noqa: E731
        rows, tips, diffs, spans = [], [], [], []
        for i, ((season, group), s, dv) in enumerate(zip(groups, sums, divs)):
            if season is None:
                label, span, key = "진행 중", (f"{start:%Y-%m-%d} ~" if start else ""), 99999999
            else:
                label, span = season.label, season.span_text
                key = int(season.start.strftime("%Y%m%d"))
            # 바로 앞 시즌 = 목록에서 다음 것(최신순) — 경기 없는 시즌은 목록에 없어 건너뛴다
            prev = sums[i + 1] if i + 1 < len(sums) else None
            if prev is not None and s.rated and prev.rated:
                diff = s.win_rate - prev.win_rate
                vs = (f"{diff:+.1f}%p", diff)
            else:
                vs, diff = ("—", -1e9), None
            diffs.append(diff)
            # 그림은 시즌을 끝낸 등급(dv[1]) — "A → B" 글자 앞에 B 의 배지
            grade = (IconCell(f"{name(dv[0])} → {name(dv[1])}" if dv[0] != dv[1] else name(dv[0]), -dv[1],
                              self._division_icon_key(dv[1]))
                     if dv else ("—", -1e9))
            tips.append(f"최고 {name(dv[2])}" if dv else "")
            spans.append(span)
            rows.append([
                (label, key),
                (f"{s.total:,}", s.total),
                (f"{s.win:,}", s.win), (f"{s.draw:,}", s.draw),
                (f"{s.lose:,}", s.lose),
                (win_rate_text(s.win, s.draw, s.lose, mixed, short=True), s.win_rate),
                vs, grade,
                (f"{s.avg_goals_for:.2f}", s.avg_goals_for),
                (f"{s.avg_goals_against:.2f}", s.avg_goals_against),
                (f"{s.avg_rating:.2f}", s.avg_rating),
            ])
        self._fill(self.tbl_seasons, rows, enable_sort=False)  # 툴팁을 채운 순서대로 붙인다(표 함정 1번)
        for r, span in enumerate(spans):
            self.tbl_seasons.item(r, self.SEASON_COLUMNS.index("시즌")).setToolTip(span)
        vs_col = self.SEASON_COLUMNS.index("지난 시즌 대비")
        for r, diff in enumerate(diffs):   # 79 — 올랐으면 초록 · 내렸으면 빨강(반올림 0 은 흐림)
            if diff is not None:
                delta_item(self.tbl_seasons.item(r, vs_col), diff)
        grade_col = self.SEASON_COLUMNS.index("등급")
        for r, tip in enumerate(tips):
            item = self.tbl_seasons.item(r, grade_col)
            if item and tip:
                item.setToolTip(tip)
        self.tbl_seasons.setSortingEnabled(True)

        self._set_status(self.lb_season_note,
                         "넥슨 데이터센터에서 시즌표를 받지 못했습니다."
                         " 잠시 후 다시 검색하면 채워집니다. 그동안은 판수 기준을 그대로 씁니다."
                         if not self._season_map().known else "")

    @staticmethod
    def _card_extras(spids) -> dict[int, dict]:
        """카드 정보 — 저장된 것만 읽는다(요청 없음). 못 읽으면 빈칸으로 그린다(열 몇 칸 때문에 표가 죽으면 안 된다)."""
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                return store.load_card_extras(conn, spids)
            finally:
                conn.close()
        except sqlite3.Error:
            return {}

    def _render_players(self, details: list[dict]) -> None:
        players = core.aggregate_players(
            details, self._ouid,
            name_of=lambda i: self._names.get(i, str(i)),
            pos_name=lambda p: self._positions.get(p, str(p)))
        few = core.MIN_PLAYER_GAMES
        enough = [p.games >= few for p in players]
        extras = self._card_extras({p.sp_id for p in players})
        rows = []
        for p, ok in zip(players, enough):
            card = core.player_card(p.sp_id, p.pos_code, p.grade, extras)
            rows.append([
                p.position, IconCell(p.name, None, core.season_id_of(p.sp_id)), (f"{p.grade}", p.grade),
                (f"{p.games} ⚠" if p.games < few else f"{p.games}", p.games),
                # 선수표는 열이 빽빽해 % 없이(예전 그대로) — 섞인 식이면 * 만(1280 폭에서 가로 스크롤이 생겼다)
                (f"{p.win_rate:.1f}" + ("*" if p.mixed else ""), p.win_rate),
                (f"{p.attack_power:.1f}" + (" ▽" if ok and self._g8_floor(p, 0) else ""), p.attack_power),
                (f"{p.defense_power:.1f}" + (" ▽" if ok and self._g8_floor(p, 1) else ""), p.defense_power),
                (f"{p.expected_goal_rate:.1f}", p.expected_goal_rate),
                (f"{p.attack_point}", p.attack_point),
                (f"{p.goal}", p.goal), (f"{p.assist}", p.assist),
                (f"{p.pass_rate:.1f}", p.pass_rate),
                (f"{p.dribble_rate:.1f}", p.dribble_rate),
                (f"{p.aerial_rate:.1f}", p.aerial_rate),
                (f"{p.intercept}", p.intercept),
                (f"{p.tackle_rate:.1f}", p.tackle_rate),
                (f"{p.block_rate:.1f}", p.block_rate),
                (f"{p.save_power:.1f}", p.save_power),
                (f"{p.rating:.2f}", p.rating),
                (f"{card.ovr}", card.ovr) if card.ovr is not None else (NA, -1),
                (f"{card.height}cm", card.height) if card.height else (NA, -1),
                card.body or NA,
            ])
        # enable_sort=False — 재검색(2번째 이후 렌더)에서는 헤더에 이전 정렬
        # 상태(공격력 내림차순)가 남아 있어서, 여기서 정렬을 바로 켜면 Qt가
        # 채우자마자 그 상태로 재정렬해버린다. 그러면 아래 tint/데이터 루프가
        # "채운 순서 = players 순서"라고 믿고 매기는 게 틀어져 엉뚱한 행에
        # 색이 칠해진다(실제로 겪은 버그). 후처리를 다 끝낸 뒤에만 켠다.
        self._fill(self.tbl_players, rows, enable_sort=False)
        # 승률(4열)은 굵게(BoldColumnDelegate) — 폭은 표 글꼴(보통)로 재므로 굵은 글자가 더 쓰는 만큼을 그 열에만 더한다(안 하면 끝이 잘린다)
        bold = QFont(self.tbl_players.font())
        bold.setBold(True)
        fm, fb = QFontMetrics(self.tbl_players.font()), QFontMetrics(bold)
        bold_extra = max((fb.horizontalAdvance(r[4][0]) - fm.horizontalAdvance(r[4][0]) for r in rows), default=0)
        # 강화 열(2)은 배지라 글자 폭 + 배지 여백 — 그 열에만 준다(GradeBadgeDelegate 머리말).
        # 이름 열(1)의 시즌 배지 폭은 set_icon_columns 가 이미 갖고 있다(손으로 26 을 주던 자리)
        rating_col = self.PLAYER_COLUMNS.index("평점")
        self._player_fit_extra = {2: 2 * GradeBadgeDelegate.PAD, 4: bold_extra + 2,
                                  rating_col: self._spark.extra_width(self.tbl_players, rating_col)}
        self._apply_player_group()
        self._fit_columns_to_content(self.tbl_players, extra=self._player_fit_extra)
        # 공격력(5열)·수비력(6열) — 고정 눈금 G8(theme.g8_cell — 표 안 다른 선수와 무관) · 포지션 기준 점수 미만은 "▽"
        # (출전 칸 ⚠ 와 다른 뜻). 승률(4열) — 굵게 + 빠른 범위 팀 승률 대비 좋음/나쁨 색(E7 — 기준 화면처럼 늘 빨강이면
        # 높은 승률이 나쁨으로 읽힌다). 출전 미달 선수는 색·▽ 를 안 붙인다(색은 few 경기부터 — 예전과 같은 규칙).
        self._mark_player_extremes(players, enough, rows)
        # 88 Q1 — 범위는 표와 같은 경기(details) · 칸에 붙여 정렬해도 행을 따라간다 · 말풍선은 최고/최저 뒤에 잇는다
        recent = core.recent_ratings(details, self._ouid)
        for r, p in enumerate(players):
            it = self.tbl_players.item(r, rating_col)
            vals = recent.get(p.sp_id) or []
            if it is None or not vals:
                continue
            it.setData(SPARK_ROLE, vals)
            line = f"최근 {len(vals)}경기 평점: " + " → ".join(f"{v:.1f}" for v in vals)
            it.setToolTip(f"{it.toolTip()}\n{line}" if it.toolTip() else line)
        # 선수별 승률과 같은 판 — 내 선수가 있는 경기(108 M4). 승·무·패는 F 함수 wdl(몰수승·몰수패도 승패 — summarize 와 같은 기준)
        team = core.win_pct(*core.wdl([m for m in self._slice()[0] if not m.no_squad]), players[0].mixed) if players else 0.0
        for r, p in enumerate(players):
            for c, kind, v in ((5, "atk", p.attack_power), (6, "def", p.defense_power)):
                it = self.tbl_players.item(r, c)
                if it is None or not enough[r]:
                    continue
                bg, fg = T.g8_cell(v, kind, config.G8_SCALE)
                if bg is not None:
                    it.setBackground(QColor(bg))
                it.setForeground(QColor(fg))
                cut = self._g8_floor(p, 0 if kind == "atk" else 1)
                if cut:
                    it.setToolTip(f"{p.position} 기준 점수인 {cut}점 미만입니다.")
            rate_item = self.tbl_players.item(r, 4)
            if rate_item is not None:
                if enough[r]:
                    delta_item(rate_item, p.win_rate - team)
                    rate_item.setToolTip(f"이 범위 팀 승률 {team:.1f}% 대비 {p.win_rate - team:+.1f}%p")
            pos_item = self.tbl_players.item(r, 0)
            line = core.position_line(p.pos_code)
            if pos_item and line:
                pos_item.setForeground(QColor(T.POS_COLORS[line]))
            if not enough[r]:
                games_item = self.tbl_players.item(r, 3)
                if games_item:
                    games_item.setToolTip(f"출전이 {p.games}경기라 비율이 크게 흔들립니다"
                                          f"(색은 {few}경기부터)")
            name_item = self.tbl_players.item(r, 1)
            if name_item:
                name_item.setData(Qt.ItemDataRole.UserRole, p.sp_id)
        self.tbl_players.sortByColumn(5, Qt.SortOrder.DescendingOrder)
        self.tbl_players.setSortingEnabled(True)

    @staticmethod
    def _g8_floor(p, i: int) -> int:
        """그 선수(가장 자주 선 자리)의 기준 점수(i 0 공격 · 1 수비) — 칸 값이 그보다 낮을 때만 그 점수, 아니면 0(기준 없는 자리도 0)."""
        floor = config.G8_POS_FLOOR.get(p.position)
        cut = floor[i] if floor else 0
        return cut if (p.attack_power, p.defense_power)[i] < cut else 0

    # 가장 낮은 단계도 바탕과 구분되게 — 0 이면 칠하지 않은 칸과 같아 보인다
    HEAT_FLOOR = 0.12

    # 79 (피드백 12) — 공격력·수비력 오른쪽 지표마다 최고 초록 · 최저 빨강. 선방력은 GK 지표라 빼고(U9 — 출전·승률도
    # 이 규칙 밖) · 전부 높을수록 좋은 지표다. 열 이름으로 고른다(열 순서가 바뀌어도 안 깨진다)
    PLAYER_EXTREME_COLUMNS = ("기대득점률", "공격P", "골", "어시", "패스%", "드리블%", "공중볼%", "가로채기",
                              "태클%", "블록%", "평점")

    @staticmethod
    def player_extremes(values: list[float], eligible: list[bool]) -> tuple[set[int], set[int]]:
        """한 열의 (최고 행들, 최저 행들) — 후보(eligible)가 둘 미만이거나 전부 같은 값이면 둘 다 빈 집합.
        같은 값이 여럿이면 다 칠한다(누구 하나만 고르면 정렬 순서가 색을 정한다)."""
        cand = [i for i, ok in enumerate(eligible) if ok]
        if len(cand) < 2:
            return set(), set()
        hi = max(values[i] for i in cand)
        lo = min(values[i] for i in cand)
        if hi == lo:
            return set(), set()
        return {i for i in cand if values[i] == hi}, {i for i in cand if values[i] == lo}

    def _mark_player_extremes(self, players: list, enough: list[bool], rows: list) -> None:
        """선수 지표 최고·최저 글자색 — 후보는 출전 미달이 아니고 GK 가 아닌 선수. 표시는 글자색만(배경은 공격력·수비력
        G8 칸이 쓴다) · 색만으로 말하지 않게 말풍선에 "이 열 최고/최저". 테스트는 _player_extremes 를 읽는다."""
        eligible = [ok and core.position_line(p.pos_code) != "GK" for p, ok in zip(players, enough)]
        self._player_extremes = {}
        for name in self.PLAYER_EXTREME_COLUMNS:
            c = self.PLAYER_COLUMNS.index(name)
            top, bottom = self.player_extremes([row[c][1] for row in rows], eligible)
            self._player_extremes[name] = (top, bottom)
            for r, color, word in [(r, T.GOOD, "최고") for r in top] + [(r, T.BAD, "최저") for r in bottom]:
                it = self.tbl_players.item(r, c)
                if it is not None:
                    it.setForeground(QColor(color))
                    it.setToolTip(f"{name}: GK와 출전 미달을 뺀 선수 중 {word}")

    @staticmethod
    def _heat(item, frac: float | None, end_hex: str) -> None:
        """단계 frac(0~1) → PANEL 에서 end_hex 쪽으로 섞은 불투명 배경(PyQt 규칙 2번). None 이면 그대로."""
        if item is None or frac is None:
            return
        f = MainWindow.HEAT_FLOOR
        item.setBackground(MainWindow._blend(T.PANEL, end_hex, f + (1 - f) * frac))

    @staticmethod
    def _tint(item, value: float, vmax: float, hexcolor: str) -> None:
        """값이 클수록 진한 배경. 배경은 셀(item)에 붙어 정렬해도 따라간다.

        반투명(alpha) 배경을 쓰면 alternating row 색(짝/홀 행이 다름) 위에
        섞여서 값이 같아도 행마다 진하기가 달라 보였다 — 그래서 알파 대신
        고정 배경색(T.PANEL) 기준으로 직접 섞은 불투명 색을 쓴다.
        """
        if item is None or vmax <= 0:
            return
        frac = max(0.0, min(value / vmax, 1.0))
        # 다크 테마 땐 배경이 워낙 어두워 30%~85% 로 잡았다. 흰 배경에선 그 값이면
        # 높은 쪽이 거의 원색이라 검은 글자가 묻힌다 — 10%~55% 로 낮췄다.
        mix = 0.10 + frac * 0.45
        item.setBackground(MainWindow._blend(T.PANEL, hexcolor, mix))

    @staticmethod
    def _clear(box) -> None:
        while box.count():
            item = box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _render_tactics(self, details: list[dict]) -> None:
        mine = core.formation_stats(details, self._ouid, of_opponent=False)
        if mine:
            t = mine[0]
            total = sum(f.games for f in mine)
            self.lb_my_formation.setText(core.formation_label(t.formation))
            self.lb_my_formation_rate.setText(win_rate_text(t.win, t.draw, t.lose, t.mixed))
            self.lb_my_formation_rate.setToolTip(win_rate_note(t.mixed))
            self.my_formation_bar.set_counts(t.win, t.draw, t.lose, core.is_weak(t.rated, core.MIN_COND))
            self.lb_my_formation_sub.setText(f"{t.games:,}경기 · 전체의 {core.pct(t.games, total):.0f}%")
            pitch = formation_pixmap(t.formation, config.FORMATION_PX * 3, positions=t.positions)
            self.lb_my_formation_pitch.setPixmap(pitch)
            self.lb_my_formation_pitch.setVisible(not pitch.isNull())

        self._clear(self.box_opp)
        few = core.MIN_COND
        opp_stats = core.formation_stats(details, self._ouid)
        mixed = bool(opp_stats[0].mixed) if opp_stats else False
        how = self.cb_tactics_form.currentData() or "raw"
        self.lb_tactics_form_note.setVisible(how != "raw")
        if how != "raw":
            opp_stats = group_formation_stats(opp_stats, how)
        self.opp_formation_list = None
        if opp_stats:
            head = QLabel("상대 포메이션별 내 승률")
            head.setStyleSheet(f"color: {T.TEXT_DIM};")
            self.box_opp.addWidget(head)
            rows = [self._rate_row(core.formation_label(f.formation) if how == "raw" else f.formation,
                                   f.win, f.draw, f.lose, f.mixed, None, f.games,
                                   icon=("formation", f.formation) if how == "raw" else (), key=f.formation,
                                   tip=f"상대 {f.formation}: {f.games}경기 승률 {win_rate_text(f.win, f.draw, f.lose, f.mixed)}"
                                       + (f"\n{sample_note(f.rated, few, f.mixed)}" if core.is_weak(f.rated, few) else ""))
                    for f in opp_stats]
            lst = RateRowList(fixed=True, tips={"rate": win_rate_note(mixed)})
            if how == "raw":
                for f in opp_stats:   # 자리 점은 그 상대들이 실제로 선 자리 — 받기(포메이션 이름만으로 그림) 전에 붙인다
                    pm = formation_pixmap(f.formation, positions=f.positions)
                    if not pm.isNull():
                        lst.put_icon("formation", f.formation, pm)
            lst.set_rows(rows)   # 경기 많은 순 그대로(formation_stats 순서)
            self._start_list_icons(lst)
            self.opp_formation_list = lst
            self.box_opp.addWidget(lst)

        rb = core.result_breakdown(details, self._ouid)
        self._clear(self.box_result)
        rows = [self._rate_row(label, *wdl, bool(rb.mixed), None, tip=FORFEIT_TIP if wdl is rb.forfeit else "")
                for label, wdl in (("전후반", rb.normal), ("연장전", rb.extra), ("승부차기", rb.shootout), ("몰수", rb.forfeit))]
        self.result_list = RateRowList(fixed=True, tips={"rate": win_rate_note(bool(rb.mixed))})
        self.result_list.set_rows(rows)
        self.box_result.addWidget(self.result_list)

        sep = QLabel("시간대별 득실")
        sep.setStyleSheet(f"color: {T.ACCENT}; font-weight: bold; padding-top: 3px;")
        self.box_result.addWidget(sep)
        for k in sorted(rb.periods):
            v = rb.periods[k]
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            a = QLabel(core.PERIODS.get(k, str(k)))
            a.setStyleSheet(f"color: {T.TEXT_DIM};")
            b = QLabel(f"{v.scored}득점")
            b.setStyleSheet(f"color: {T.GOOD}; font-weight: bold;")
            c = QLabel(f"{v.conceded}실점")
            c.setStyleSheet(f"color: {T.BAD}; font-weight: bold;")
            h.addWidget(a)
            h.addStretch(1)
            h.addWidget(b)
            h.addWidget(c)
            self.box_result.addWidget(row)

        # 득점·실점 유형 = 슛 타입 분포(시도·유효·골 + 전환율) — 슛 맵의 유형별 표와 같은 줄(shot_type_counts)
        for key, buckets in zip(("gf", "ga"), core.shot_type_counts(details, self._ouid)):
            self.shot_types[key].set_data(buckets, core.MIN_BUCKET_SHOTS)
            shots = sum(b.shots for b in buckets)
            self._set_status(self.shot_type_notes[key], "" if shots else "슛 기록이 없습니다.")
        self._render_shootout_keepers(details)
        self._render_pass_style(details)

    def _render_shootout_keepers(self, details: list[dict]) -> None:
        """승부차기 상대 GK 카드(65 M6) — 많이 만난 순 SHOOTOUT_GK_MAX 장 · 표본 미달 카드는 흐림 + "표본 N"."""
        self._render_shootout_splits()   # 아래 이른 return 앞 — 이 줄은 화면 범위가 아니라 저장된 전체다
        self._clear(self.grid_shootout)
        keepers = core.shootout_keepers(details, self._ouid or "")
        self.shootout_cards = []
        self._gk_face_labels = {}
        if not keepers:
            self._set_status(self.lb_shootout_note, "승부차기까지 간 경기가 없습니다.")
            return
        shown = keepers[:config.SHOOTOUT_GK_MAX]
        self._set_status(self.lb_shootout_note)
        cols = config.SHOOTOUT_GK_COLS
        for i, k in enumerate(shown):
            card = self._shootout_card(k)
            self.shootout_cards.append(card)
            self.grid_shootout.addWidget(card, i // cols, i % cols)
        self._start_shootout_faces([k.sp_id for k in shown])

    SO_SPLIT_NAMES = {"height": ("키", "cm", "키를"), "ovr": ("OVR", "", "OVR을"), "salary": ("급여", "", "급여를")}
    SO_SPLIT_TIP = ("저장된 전체 승부차기를 상대 선발 골키퍼의 값으로 절반씩 나눈 내 승률입니다.\n"
                    "OVR은 강화와 적응도 5까지 넣고 팀컬러는 뺍니다. 경기 중에 바뀐 골키퍼는 기록으로 가릴 수 없습니다.\n"
                    "색은 세 줄을 함께 봐도 우연으로 보기 어려운 차이일 때만 칠합니다.")

    def _render_shootout_splits(self) -> None:
        """113 N21 — 저장된 전체(시즌·빠른 범위와 무관). 카드 정보를 못 읽은 셈은 캐시하지 않는다."""
        key = (self._ouid, self._details_key(), self._card_rev)
        if self._so_split_cache is None or self._so_split_cache[0] != key:
            rows, total = [], 0
            details = self._details_all if self._ouid else []
            spids = {k.sp_id for k in core.shootout_keepers(details, self._ouid or "")}
            try:
                conn = store.open_db(config.DB_PATH)
                try:
                    extras = store.load_card_extras(conn, spids)
                    salaries = {s: r["salary"] for s, r in store.load_card_info(conn, spids).items()}
                finally:
                    conn.close()
                rows, total = core.shootout_splits(details, self._ouid or "", extras, salaries)
                self._so_split_cache = (key, rows, total)
            except sqlite3.Error:
                self._so_split_cache = None
        else:
            _key, rows, total = self._so_split_cache
        self.shootout_splits = rows   # 테스트가 본다
        self._clear(self.grid_so_split)
        self.box_so_split.setVisible(bool(rows))
        if rows:
            head = QLabel("저장된 전체")
            head.setStyleSheet(f"color: {T.TEXT_DIM};")
            self.grid_so_split.addWidget(head, 0, 0)
        for i, r in enumerate(rows, 1):
            name, unit, name_obj = self.SO_SPLIT_NAMES[r.key]
            cells = [(f"{name} {r.cut:,}{unit}", T.TEXT_DIM)]
            for side, word, (w, lo) in (("low", "이하", r.low), ("high", "초과", r.high)):
                color = T.TEXT if not r.better else T.GOOD if r.better == side else T.BAD
                cells.append((f"{word} {w + lo:,}판 {win_rate_text(w, 0, lo, False, short=True)}", color))
            cells.append((f"{name_obj} 아는 {r.known:,}/{total:,}판", T.TEXT_DIM))
            for c, (text, color) in enumerate(cells):
                lb = QLabel(text)
                lb.setStyleSheet(f"color: {color};")
                self.grid_so_split.addWidget(lb, i, c)

    def _shootout_card(self, k) -> QFrame:
        weak = core.is_weak(k.games, core.MIN_COND)
        card = QFrame()
        card.setObjectName("gkCard")
        card.setStyleSheet(f"QFrame#gkCard {{ background: {T.PANEL}; border: 1px solid {T.BORDER};"
                           f" border-radius: {T.RADIUS_CTRL}px; }}")
        h = QHBoxLayout(card)
        h.setContentsMargins(8, 4, 8, 4)
        face = QLabel()
        face.setFixedSize(config.SHOOTOUT_GK_FACE_PX, config.SHOOTOUT_GK_FACE_PX)
        face.setAlignment(Qt.AlignmentFlag.AlignCenter)
        face.setStyleSheet("border: none;")
        pm = self._gk_faces.get(k.sp_id)
        if pm is not None:
            face.setPixmap(pm)
        h.addWidget(face)
        col = QVBoxLayout()
        col.setSpacing(0)
        # 이름은 길면 글꼴을 줄인다(카드 넷이 1280 폭에 들어가게 — 실화면에서 카드 하나 226px 이 4px 넘쳤다)
        name = FitLabel(self._names.get(k.sp_id, str(k.sp_id)), base_pt=T.SHOOTOUT_GK_NAME_PT[0],
                        min_pt=T.SHOOTOUT_GK_NAME_PT[1])
        name.setStyleSheet(f"color: {T.TEXT_DIM if weak else T.TEXT}; border: none;")
        col.addWidget(name)
        rate = QLabel(win_rate_text(k.win, 0, k.lose, False, short=True)
                      + (f"  {sample_text(k.games, False)}" if weak else ""))
        rate.setStyleSheet(f"color: {T.TEXT_DIM if weak else T.TEXT}; font-weight: bold; border: none;")
        col.addWidget(rate)
        sub = QLabel(f"{k.games}경기 · {k.win}승 {k.lose}패")
        sub.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")
        col.addWidget(sub)
        h.addLayout(col, 1)
        card.setToolTip(f"{self._names.get(k.sp_id, str(k.sp_id))} ({self._season_name(k.sp_id)}): "
                        f"승부차기 {k.games}경기 {k.win}승 {k.lose}패"
                        + (f"\n{sample_note(k.games, core.MIN_COND)}" if weak else ""))
        card.setProperty("weak", weak)
        card.setProperty("sp_id", k.sp_id)
        self._gk_face_labels[k.sp_id] = face
        return card

    def _start_shootout_faces(self, sp_ids: list[int]) -> None:
        """GK 카드 얼굴 — 이미 받은 얼굴은 다시 안 받는다. 앞 로더는 물러나 종료 표(_retired_loaders)가 기다린다."""
        need = [sp for sp in sp_ids if sp not in self._gk_faces]
        if not need:
            return
        self._retire_loaders([ld for ld in (self._gk_face_loader,) if ld is not None])
        loader = ImageLoader(need, self._img_cache_dir)
        loader.loaded.connect(self._on_gk_face)
        self._gk_face_loader = loader
        loader.start()

    def _on_gk_face(self, sp_id: int, path: str) -> None:
        pm = QPixmap(path)
        if pm.isNull():
            return
        px = config.SHOOTOUT_GK_FACE_PX
        pm = pm.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self._gk_faces[sp_id] = pm
        face = self._gk_face_labels.get(sp_id)
        if face is not None and shiboken6.isValid(face):
            face.setPixmap(pm)

    def _render_pass_style(self, details: list[dict]) -> None:
        """패스 종류 6가지(65 M7 — 기준 화면 꼴) — 종류마다 카드: 성공률 크게 · 경기당 시도/성공 · 성공률 막대 · 비중,
        아래 이긴/진 경기 비중·성공률(N5). 원인 단정 없이 숫자만."""
        ps = core.pass_style(details, self._ouid)
        self.pass_style = ps  # 테스트가 계산 결과를 본다
        g = self.grid_pass
        self._clear(g)
        self.pass_cards: list[QFrame] = []
        if not ps.all.games:
            lb = QLabel("패스 종류 기록이 있는 경기가 없습니다.")
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            g.addWidget(lb, 0, 0)
            return
        few, min_tries = core.MIN_COND, core.PASS_MIN_TRIES

        def rate(k) -> str:
            return f"{k.rate:.0f}%" if k.tries >= min_tries else NA

        for i, (k, kw, kl) in enumerate(zip(ps.all.kinds, ps.win.kinds, ps.lose.kinds)):
            card = QFrame()
            card.setObjectName("passCard")
            card.setStyleSheet(f"QFrame#passCard {{ background: {T.PANEL}; border: 1px solid {T.BORDER};"
                               f" border-radius: {T.RADIUS_CTRL}px; }} QLabel {{ border: none; }}")
            v = QVBoxLayout(card)
            v.setContentsMargins(8, 8, 8, 8)
            v.setSpacing(4)
            top = QHBoxLayout()
            name = QLabel(k.name)
            name.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
            top.addWidget(name)
            top.addStretch(1)
            weak = k.tries < min_tries
            big = QLabel(rate(k))
            big.setStyleSheet(f"color: {T.TEXT_DIM if weak else T.TEXT}; font-weight: bold; font-size: {T.PX_XXL}px;")
            big.setToolTip(f"성공 ÷ 시도. 시도가 {min_tries}회 미만이면 숨깁니다." if weak else "성공 ÷ 시도")
            top.addWidget(big)
            v.addLayout(top)
            sub = QLabel(f"경기당 시도 {ps.all.per_game(k):.1f} · 성공 {k.success / ps.all.games:.1f}"
                         f" · 비중 {ps.all.share(k):.0f}%")
            sub.setStyleSheet(f"color: {T.TEXT_DIM};")
            v.addWidget(sub)
            v.addWidget(MeterBar(k.rate / 100 if not weak else 0.0, T.BLUE, weak))
            for grp, kk in ((ps.win, kw), (ps.lose, kl)):
                lb = QLabel(f"{grp.label}({grp.games}판) 비중 {grp.share(kk):.0f}% · 성공 {rate(kk)}" if grp.games
                            else f"{grp.label}: {NA}")
                lb.setStyleSheet(f"color: {T.TEXT_DIM if grp.games < few else T.TEXT}; font-size: {T.PX_M}px;")
                if grp.games < few:  # 표본 흐림 규칙(1.2.1)
                    lb.setToolTip(sample_note(grp.games, few))
                v.addWidget(lb)
            card.setProperty("weak", weak)
            self.pass_cards.append(card)
            g.addWidget(card, i // config.PASS_CARD_COLS, i % config.PASS_CARD_COLS)

    def closeEvent(self, e) -> None:
        if self._quitting:  # quit_app 이 이미 정리했다 — app.quit()이 보이는 창에 한 번 더 부른다(PyQt 6.11 실측)
            super().closeEvent(e)
            return
        sh = self.shell
        if sh is None:  # 껍데기 없이 만든 창(테스트) — 예전처럼 여기서 정리하고 닫는다
            self.shutdown()
            super().closeEvent(e)
            return
        e.ignore()
        if sh.should_hide():
            sh.hide_window()
        else:
            sh.quit_app()

    def shutdown(self, fast: bool = False) -> list:
        """끝낼 때 정리 — 설정 저장이 먼저, 그다음 도는 작업 멈추기.
        fast(윈도우 종료·로그오프): 멈춤 요청만 하고 기다리지 않는다 → 아직 도는 스레드 목록(quit_app 이 합계
        FAST_QUIT_WAIT_S 만 기다리고 남은 것은 terminate). 아니면 예전처럼 하나씩 기다린다 — 최악 합계 약 60초."""
        self._save_settings()
        self._backfill_timer.stop()
        self.discard_restore()   # 검사만 마친 백업의 임시 파일(옛 기록 전부 사본) — 확인 전에 끄면 지운다
        if self._prefetch is not None:
            self._prefetch.discard()  # 읽던 중이면 다음 행에서 멈춘다 — 종료를 2초씩 붙잡지 않게
        prune = getattr(self, "_prune_worker", None)

        def cancel(t):
            return getattr(t, "cancel", None)

        # (스레드, 멈춤 요청, 기다림 ms, 못 끝나면 terminate 하나)
        table = [
            # 파일을 지우는 중 — 하다 만 정리는 다음에 켤 때 이어서 한다
            (prune, prune.requestInterruption if prune else None, 3000, True),
            # requests 는 중간에 못 끊는다 — 타임아웃(5초)까지 기다려야 스레드가 안전히 끝난다
            (self._update_worker, None, 6000, False),
            # 다음 덩어리에서 멈춘다(덩어리 하나는 끝까지 받는다)
            (self._download_worker, cancel(self._download_worker), 20000, False),
            # 진행 중이던 상세 요청이 네트워크 타임아웃까지 갈 수 있어 넉넉히. DB 쓰기는 이 지점 이후라 강제 종료도 안전
            (self._loader, cancel(self._loader), 8000, True),
            (self._teamcolor_loader, cancel(self._teamcolor_loader), 3000, True),
            *[(ld, cancel(ld), 500, False) for ld in self._icon_loaders],
            (self._compare_loader, cancel(self._compare_loader), 8000, True),
            # 쪽 사이에서 멈춘다 — 진행 중인 요청 하나(타임아웃 10초)까지. 쪽마다 한 트랜잭션이라 terminate 하지 않는다
            (self._trade_loader, cancel(self._trade_loader), 12000, False),
            # 카드 사이에서 멈춘다(한 장 = 한 트랜잭션) — 같은 이유로 terminate 하지 않는다
            (self._price_loader, cancel(self._price_loader), 12000, False),
            # 랭커 기록 — 묶음 사이에서 멈춘다(요청 하나 0.3초 · 타임아웃 10초). 묶음마다 한 트랜잭션
            (self._ranker_loader, cancel(self._ranker_loader), 12000, False),
            (self._scout_loader, cancel(self._scout_loader), 12000, False),
            # 랭커 픽 — 랭커 사이에서 멈춘다(요청 하나 타임아웃 10초 · 429 대기는 1초씩 cancel 을 본다). 랭커마다 저장이 끝난다
            (self._pick_loader, cancel(self._pick_loader), 12000, False),
            # 포지션 특성 — 사람 사이에서 멈춘다(웹 요청 하나 타임아웃 TRAIT_TIMEOUT_S · 오픈API 는 랭커 픽과 같다). 한 사람 = 한 트랜잭션
            (self._trait_loader, cancel(self._trait_loader), max(12000, (config.TRAIT_TIMEOUT_S + 2) * 1000), False),
            # 색인 백필 — 묶음(1,000경기 약 0.2초) 사이에서 멈춘다. 끊겨도 다음 실행이 잇는다
            (self._backfill_worker, cancel(self._backfill_worker), 3000, False),
            *[(ld, cancel(ld), 500, False)
              for ld in self._compare_squad_loaders + self._position_pitch_loaders + self._retired_loaders
              + [x for x in (self._gk_face_loader, self._specup_face_loader) if x is not None]],
            # 축구장 칩 카드 정보 — 카드 사이에서 멈춘다(한 장 = 한 트랜잭션 · 요청 하나 타임아웃 10초)
            *[(ld, cancel(ld), 12000, False) for ld in self._pitch_card_loaders],
            # 로컬 DB 읽기 둘 — 금방 끝난다. 끝나면 신호를 안 낸다(cancel)
            *[(ld, cancel(ld), 1000, False) for ld in self._elo_workers],
            *[(ld, cancel(ld), 1000, False) for ld in self._pred_workers],
            # 연승·연패 섞기 — 섞기 한 번(수 ms)마다 취소를 본다
            *[(ld, cancel(ld), 1000, False) for ld in self._habits_workers],
            # 같은 OVR 대비 계산(122 ③) — DB 읽기 한 번(약 0.5초). 끝나면 신호를 안 낸다(cancel)
            *[(ld, cancel(ld), 2000, False) for ld in self._squad_cmp_workers],
            *[(ld, cancel(ld), 1000, False) for ld in self._chip_workers],
            # 스펙업 순서(121) — 읽기는 DB 만 · 받기는 요청 사이에서 멈춘다(요청 하나 타임아웃 10초 · 한 요청 = 한 트랜잭션)
            *[(ld, cancel(ld), 1000, False) for ld in self._specup_workers],
            (self._specup_fetch, cancel(self._specup_fetch), 12000, False),
            # 저장 전술(110 ④) — 칸 사이에서 멈춘다(요청 하나 타임아웃 TRAIT_TIMEOUT_S). 하루 계수 한 줄 = 한 트랜잭션
            *[(ld, cancel(ld), max(12000, (config.TRAIT_TIMEOUT_S + 2) * 1000), False) for ld in self._tactic_workers],
            *[(ld, cancel(ld), 1000, False) for ld in self._sim_workers],   # 110 R1 단계표 읽기 — DB 읽기 한 번 · 무효화로 놓은 것까지
            # rank.db 정리(예약이 없는 창만 직접 띄운다) — 스냅숏 사이에서 멈춘다. VACUUM·트랜잭션 도중일 수 있어 terminate 안 함
            *[(ld, cancel(ld), 10000, False) for ld in self._maint_workers],
            # 팀컬러 효과 창 — 요청 사이에서 멈춘다(요청 하나 타임아웃 teamcolor.TIMEOUT_S 10초). 저장은 표 하나씩 한 트랜잭션
            *[(ld, cancel(ld), (teamcolor.TIMEOUT_S + 2) * 1000, False) for ld in self._tc_effect_loaders],
            # cancel 이 없다 — GET 한 번이라 타임아웃(10초)까지만 붙잡는다
            (self._season_loader, None, 3000, True),
            (self._ability_sim_loader, None, 2000, False),
            (self._position_ovr_loader, None, 2000, False),
            # 저장 공간 지우기(57 K9) — 바꿔 끼우기 전이면 멈추고(옛 파일 그대로), 바꿔 끼우는 중이면 끝까지. 크기 재기는 읽기만
            (self._clear_worker, cancel(self._clear_worker), (config.CLEAR_HALT_WAIT_S + 30) * 1000, False),
            *[(ld, ld.requestInterruption, 2000, False) for ld in self._size_workers],
            # 백업 만들기·검사(109 J9) — SQLite 걸음·복사 덩어리마다 취소를 본다(반쯤 쓴 zip·임시 사본은 스스로 지운다)
            (self._backup_worker, cancel(self._backup_worker), 10000, False),
            # 연결 점검(96 W3) — 점검 사이에서 멈춘다(요청 하나 타임아웃 10초)
            (self._check_worker, cancel(self._check_worker), 12000, False),
        ]
        running = [(t, stop, ms, term) for t, stop, ms, term in table if t is not None and t.isRunning()]
        # 멈춤 요청을 전부 먼저 — 하나씩 "요청 → 기다림"이면 뒤 스레드가 앞의 기다림 동안 계속 돌아 최악이 합이 된다
        # (1.4.1 에 12초짜리 둘이 들어오며 85초를 넘을 뻔했다 · test_shutdown_requests_all_stops_first)
        for _t, stop, _ms, _term in running:
            if stop:
                stop()
        if fast:
            return [t for t, *_ in running]
        for t, _stop, ms, term in running:
            if not t.wait(ms) and term:
                t.terminate()
                t.wait(1000)
        return []

    # ── 숨긴 창 기록 내려놓기(1.1.1) ────────────────────────────────────
    def busy_for_release(self) -> bool:
        """검색·팀컬러·비교 조회 중이면 미룬다 — 도중에 목록을 비우면 끝난 결과가 빈 화면에 쏟아진다.
        저장 공간 지우기(57 K9) 중에도 — 끝나면 창이 들고 있는 목록을 비우는 쪽이 따로 있다."""
        return any(t is not None and t.isRunning()
                   for t in (self._loader, self._teamcolor_loader, self._compare_loader, self._clear_worker))

    # ── 저장 공간(57 K9) ─────────────────────────────────────────────
    storage_measured = Signal(object)   # storage.Sizes — 열린 [저장 공간] 탭이 받는다
    storage_cleared = Signal(object)    # ClearResult
    # 지우는 종류 → 걸쇠에 넣는 저장소. rank·dist 는 기존 길(화면 스레드에서 바로 · 각자 멈춤)이라 여기 없다
    # 복원("restore")은 걸쇠는 "all" 과 같되 종류가 달라 rank.db 를 안 지운다(109 M4)
    CLEAR_STORES = {"cards": {STORE_CARDS}, "images": {STORE_IMAGES}, "details": {STORE_DETAILS}, "squads": {STORE_SQUADS},
                    "all": {"all"}, "restore": {"all"}}
    backup_finished = Signal(object)     # storage.BackupResult — 열린 [저장 공간] 탭이 받는다
    restore_inspected = Signal(object)   # storage.BackupInfo

    def clearing(self) -> bool:
        return self._clear_worker is not None and self._clear_worker.isRunning()

    @staticmethod
    def _held_by_clearing(*classes) -> bool:
        """화면을 '조회 중'으로 바꾸고 띄우는 로더(검색·비교·팀컬러·다시 읽기)는 먼저 묻는다 — 걸쇠에 막힌 start 는 신호가 없어
        버튼이 꺼진 채 영영 안 풀렸다(57 ③ 리뷰 · 지우기는 창을 닫아도 돈다)."""
        return any(clearing_blocks(getattr(c, "WRITES", frozenset())) for c in classes)   # Worker 가 아니면 start 도 안 막힌다

    def start_connection_check(self, nickname: str):
        """[정보 › 연결 점검] 시작 → ConnectionCheckWorker(row 신호를 이어 쓴다) · 시작 못 하면 까닭(글)."""
        if config.DEMO:
            return "둘러보기에서는 연결 점검을 하지 않습니다."   # 점검은 진짜 API 를 새로 만든다 — 가짜 API 밖 길
        if self._check_worker is not None and self._check_worker.isRunning():
            return "이미 점검하는 중입니다."
        if self._quitting:
            return "앱을 끄는 중입니다."
        if self._held_by_clearing(ConnectionCheckWorker):
            return CLEARING_WAIT_MSG
        self._check_worker = ConnectionCheckWorker(self._api, nickname.strip())
        return self._check_worker

    def measure_storage(self) -> None:
        """크기를 작업 스레드에서 재고 storage_measured 로(P7 — fifa.db 667MB · 그림 수천 장)."""
        self._size_workers = [w for w in self._size_workers if w.isRunning()]
        if self._quitting or self._size_workers:
            return
        w = StorageSizeWorker()
        w.done.connect(self.storage_measured.emit)
        self._size_workers.append(w)
        w.start()

    def clear_storage(self, kind: str) -> str | None:
        """[정보 › 저장 공간] 지우기 시작 → 시작 못 한 까닭(글) · None(시작함 — 끝나면 storage_cleared).
        순서: 걸쇠(새로 띄우는 쪽 막기) → 그 저장소에 쓰는 도는 작업에 멈춤 요청 → 작업 스레드가 그들이 끝나기를 기다린 뒤 지운다."""
        if self.clearing():
            return "이미 지우는 중입니다."
        if self.backing_up():
            return BACKUP_BUSY_MSG   # 백업이 fifa.db 를 읽는 동안 바꿔 끼우면 윈도우가 막는다 — 끝난 뒤
        if kind in ("images", "details", "all") and self.busy_for_release():
            return "검색·팀컬러 조회가 끝난 뒤 다시 눌러 주세요."
        stores = self.CLEAR_STORES[kind]
        if kind == "all":
            # 랭킹 수집 기록부터 — ① 과 같은 길(수집 끔 · 예약 멈춤 · 구단주 분포 로더 멈춤 · rank.db). .env 를 못 쓰면 아무것도 안 지운다
            self.stop_predict_workers()
            try:
                clear_rank_records(self._rank_sched, None, self._owner_sched, self._squad_sched)
            except OSError as e:
                return f"설정을 저장하지 못해 지우지 않았습니다: {e}"
            self._backfill_timer.stop()
            if self._prefetch is not None:
                self._prefetch.discard()   # 미리 읽기가 fifa.db 를 열고 있으면 바꿔 끼우기가 "다시" 로 끝난다
                self._prefetch = None
        CLEARING.update(stores)
        if kind in ("cards", "all") and self._card_sched is not None:
            self._card_sched.halt_for_delete()   # 구단주 분포 로더는 위 clear_rank_records 가 멈췄다("all")
        targets = running_writers(stores)
        for t in targets:
            t.request_stop()
        w = ClearWorker(kind, targets)
        w.done.connect(self._on_storage_cleared)
        self._clear_worker = w
        w.start()
        return None

    def _on_storage_cleared(self, res) -> None:
        CLEARING.difference_update(self.CLEAR_STORES[res.kind])
        if res.kind in ("cards", "all", "restore"):
            self._card_rev += 1   # 그리기보다 먼저(2회차 N6) — 아래에서 다시 그리는 화면이 옛 카드 캐시를 쓰지 않게
            self._specup_reset()  # 121 — 보이면 다시 읽고 다시 받는다
        if res.kind in ("squads", "cards", "all", "restore"):
            # 122 ③ — 이 길은 예약의 purged 를 내지 않는다(조각 ① 리뷰). 같은 OVR 값을 바로 거두고 판본을 올린다
            self._squad_cmp_changed(drop=True)
        if res.kind == "restore":
            self._on_restore_ended(res)
        elif res.kind == "all" and res.state == "ok":
            self._forget_everything()
        elif res.kind in ("cards", "images") and res.state == "ok":
            if res.kind == "images":
                self._emblem_cache = None
            self._dirty = set(self._renderers())   # 카드 정보·그림을 쓰는 화면 전부 — 보이는 것은 바로, 나머지는 열 때
            self._render_current_page()
        self.storage_cleared.emit(res)
        if res.kind in ("cards", "all", "restore") and self._card_sched is not None:
            self._card_sched.sync()   # 토글이 켜져 있으면 다음 틱이 다시 채운다(지금 바로 띄우지 않는다)
        if res.kind == "all" or (res.kind == "restore" and res.state == "ok"):
            # "all": 수집이 꺼졌다 — 예약·토글·랭킹 화면을 맞춘다. 복원: 지금은 전제가 꺼져 있는데 백업에는 랭커 픽·구단주 분포가
            # 있을 수 있다 — 한 번 부르면 꺼진 쪽을 지운다(구단주 분포 sync 도 이 안이라 따로 안 부른다 · 109 M67)
            self.sync_ranker_pick_data()
        if self._released and self.isVisible():
            self.reload_after_release()   # 지우는 동안 창을 다시 열었다 — 그때 미룬 다시 읽기

    # ── 내 기록 백업·복원(109 G1 · J9) ───────────────────────────────────
    def backing_up(self) -> bool:
        """백업을 만드는 중이거나 복원할 백업을 검사하는 중(둘은 한 번에 하나)."""
        return self._backup_worker is not None and self._backup_worker.isRunning()

    def _sync_settings_file(self) -> None:
        """백업·복원 전에 settings.ini 를 디스크에 맞춘다(쓰는 자리마다 sync 하지만 창 위치 등은 닫을 때만 쓴다 — 지금 값을 담는다)."""
        try:
            self._settings().sync()
        except Exception:
            pass

    def _backup_gate(self) -> str | None:
        if self._quitting:
            return "앱을 끄는 중입니다."
        if self.clearing():
            return CLEARING_WAIT_MSG   # 지우기·복원이 도는 중 — 백업이 반쯤 지워진 기록을 담지 않게(M4)
        if self.backing_up():
            return BACKUP_BUSY_MSG
        return None

    def start_backup(self, dest: str) -> str | None:
        """[백업] 시작 → 시작 못 한 까닭(글) · None(시작함 — 끝나면 backup_finished)."""
        why = self._backup_gate()
        if why:
            return why
        self._sync_settings_file()
        w = BackupWorker(dest)
        w.done.connect(self.backup_finished.emit)
        self._backup_worker = w
        w.start()
        return None

    def inspect_backup(self, zip_path: str) -> str | None:
        """[복원] 1단계 - 백업 zip 을 작업 스레드에서 풀어 검사하고 양쪽 집계를 낸다(끝나면 restore_inspected · 확인 창은 그 뒤)."""
        why = self._backup_gate()
        if why:
            return why
        self.discard_restore()
        w = RestoreInspectWorker(zip_path)
        w.done.connect(self._on_restore_inspected)
        self._backup_worker = w
        w.start()
        return None

    def _on_restore_inspected(self, info) -> None:
        w = self._backup_worker
        # 검사 도중 [정보] 창을 닫았다(discard_restore 가 멈춤을 요청) — 끝 신호가 늦게 와도 받을 창이 없으니 사본을 쥐지 않는다(②-2 리뷰)
        dropped = isinstance(w, RestoreInspectWorker) and w.cancelled()
        if info.state == "ok":
            if self._quitting or dropped:
                storage.discard(info)
            else:
                self._restore_pending = info   # 사용자가 확인하면 start_restore 가 가져간다 - 아니면 discard_restore
        self.restore_inspected.emit(info)

    def discard_restore(self) -> None:
        """검사만 마친 백업의 임시 파일을 지운다(취소·창 닫음·앱 끔 · 여러 번 불러도 된다). 검사가 아직 돌면 멈춤을 요청한다 —
        안 그러면 창을 닫은 뒤 끝난 검사의 사본(옛 기록 전부)이 앱을 끌 때까지 데이터 폴더에 남는다."""
        w = self._backup_worker
        if isinstance(w, RestoreInspectWorker) and w.isRunning():
            w.cancel()
        info, self._restore_pending = self._restore_pending, None
        if info is not None:
            storage.discard(info)

    def start_restore(self, pre_backup: str | None) -> str | None:
        """[복원] 2단계 - 확인 뒤. 걸쇠(CLEARING)를 잡고 쓰는 로더를 멈추고(clear_storage "all" 갈래와 같은 순서) 작업 스레드가 (복원 전 백업 →)
        바꿔 끼운다 → 시작 못 한 까닭(글) · None(시작함 — 끝나면 storage_cleared 가 kind "restore" 로). rank.db 는 안 건드린다(M4)."""
        info = self._restore_pending
        if info is None:
            return "복원할 백업을 다시 골라 주세요."
        why = self._backup_gate()
        if why:
            return why
        if self.busy_for_release():
            return "검색·팀컬러 조회가 끝난 뒤 다시 눌러 주세요."
        self._restore_pending = None   # 이제 복원 작업이 쥔다(끝나면 스스로 지운다)
        self._sync_settings_file()
        self.stop_predict_workers()
        self._backfill_timer.stop()
        if self._prefetch is not None:
            self._prefetch.discard()   # 미리 읽기가 fifa.db 를 열고 있으면 바꿔 끼우기가 "다시" 로 끝난다
            self._prefetch = None
        CLEARING.update(self.CLEAR_STORES["restore"])
        if self._card_sched is not None:
            self._card_sched.halt_for_delete()
        targets = running_writers(self.CLEAR_STORES["restore"])
        for t in targets:
            t.request_stop()
        w = RestoreWorker(targets, info, Path(pre_backup) if pre_backup else None)
        w.done.connect(self._on_storage_cleared)
        self._clear_worker = w
        w.start()
        return None

    def _on_restore_ended(self, res) -> None:
        """복원 작업이 끝났다(걸쇠는 위에서 풀었다)."""
        if res.state == "ok":
            self._forget_everything()   # 표시 묶음도 이 안에서 비운다(109 M67)
            self._exclude_on = self._read_exclude_switch()   # 설정에서 되돌린 값 - 메모리 쪽도 맞춘다(나머지 키는 다시 켤 때)
            chk = getattr(self, "chk_exclude", None)
            if chk is not None:
                chk.blockSignals(True)
                chk.setChecked(self._exclude_on)
                chk.blockSignals(False)
            self._load_season_cache()   # 백업의 시즌표
        else:
            # 복원 전 백업이 안 됐거나 멈춤 · 바꿔 끼우기 실패 - 옛 기록 그대로. 걸쇠를 풀었으니 멈춘 예약을 다시 세운다
            self._backfill_timer.start(self.BACKFILL_RETRY_S * 1000)
            self._sync_owner_dist()

    def _forget_everything(self) -> None:
        """내 기록 전부를 지운 뒤 — 창이 들고 있는 것도 놓고 검색 화면으로(지운 계정이 화면에 남지 않게)."""
        self._matches_all, self._details_all, self._matches, self._details = [], [], [], []
        self._narrate_found, self._narrate_key = [], None
        self._dist_val, self._dist_key = None, None
        self._poslevel_val, self._poslevel_key = None, None
        self._distcmp_val, self._distcmp_key = None, None
        self._timeline_cache = self._history_cache = self._reward_cache = self._arrivals_cache = self._fmchange_cache = None
        self._value_input = self._so_split_cache = None
        self._specup_reset()   # 121 — 닉네임·선발·랭커 선발에서 만든 후보를 쥔다
        self._specup_result = None
        self._specup_clear()
        self._tactic_drop()    # 110 ④
        self._card_rev += 1
        self._records_cache = None
        self._fun_cache = {}
        self._chip_cache.clear()
        # 109 — notes 표도 같이 지웠다(RESET_WIPE · U3). 창이 쥔 표시 묶음을 여기서 비워야 뒤의 _refilter 류가 옛 표시를 되살리지 않는다
        self._notes, self._notes_queue, self._notes_eff, self._opp_ouid_cache = store.EMPTY_NOTES, [], None, None
        self._notes_applied = []
        core.set_excluded(())
        core.bump_filter_version()
        self._elo.clear()
        self._pred.clear()
        self._max_division.clear()
        self._team_colors, self._team_values, self._teamcolor_raw = {}, {}, {}
        self._emblem_label, self._emblem_cache = {}, None
        self._pick_result = self._trait_result = self._trade_result = None
        self._ouid, self._nick, self._basic, self._rank = "", "", {}, None
        for name in ("_loader", "_compare_loader", "_teamcolor_loader"):
            setattr(self, name, None)
        self._dirty = set(self._renderers())   # 다음 검색의 _render_all 이 다시 그린다
        self._refresh_recent()
        self._go_search()

    def release_memory(self) -> None:
        """숨긴 지 RELEASE_AFTER_HIDE_MIN 지나면 경기 기록을 놓는다(1만 경기면 수백 MB). 붙잡는 곳 전부 —
        하나라도 남으면 gc 가 못 거둔다(test_release_drops_every_reference 가 잰다). 계정(_ouid)은 비우지 않는다 —
        비우면 다시 읽을 때 '다른 계정'으로 보여 승률 그래프 기간이 초기화된다(이미 한 번 고친 버그)."""
        self._tactic_drop()   # 110 ④ — 검색 없이 숨긴 창(아래 이른 return)에서도
        # 검색 없이 숨겨도 켤 때 미리 읽은 마지막 계정(1만 경기면 약 800MB)이 남는다 — 목록만 보면 그걸 놓친다(1.1.1 exe 실측)
        if self._released or (not self._matches_all and self._prefetch is None):
            return
        self._save_settings()  # 메뉴·시즌 — 다시 그릴 때 _restore 로 돌아온다
        try:
            s = self._settings()
            self._restore = {k: s.value(f"view/{k}") for k in ("page", "season") if s.value(f"view/{k}")}
        except Exception:
            self._restore = {}
        self._matches_all, self._details_all = [], []
        self._matches, self._details = [], []
        self._opp_picked_details = []   # 상대 전적 K1 범위 경기(더블클릭 찾기용 — 65 M4)
        self.shot_sum, self._shot_sum_key = None, None   # 슛 맵 최다 득점·실점 경기 원문(65 M8)
        self._narrate_found, self._narrate_key = [], None
        self._dist_val, self._dist_key = None, None
        self._poslevel_val, self._poslevel_key = None, None
        self._distcmp_val, self._distcmp_key = None, None
        self._compare_last = None   # 구단주 비교 상대의 경기·상세 전부(76 — 수천 판이면 수백 MB)
        self._refresh_compare_tactic()
        self._specup_reset()        # 121 — 후보·시세 재료. 읽는 중인 것도 놓는다(늦게 온 결과가 다시 쥐지 않게)
        self._specup_clear()
        self._value_input = None    # 선발 시세 카드가 저장 전체 경기를 쥔다(113 1회차 [중]15 — 가계부를 한 번 열면 메모리가 안 풀렸다)
        self._records_cache = None  # 업적은 match_id 만 들지만 키가 옛 목록 id 를 쥔다
        self._fun_cache = {}
        if self._prefetch is not None:
            self._prefetch.discard()  # discard 는 멈춤 표시만 — 끝난 Future 의 결과는 참조를 놓아야 풀린다
        self._prefetch = None
        for name in ("_loader", "_compare_loader", "_teamcolor_loader"):
            t = getattr(self, name)
            if t is not None and not t.isRunning():
                setattr(self, name, None)  # 끝난 로더가 _prev(화면 목록)·미리 읽기를 쥐고 있다
        self._teamcolor_pending = []
        self._released = True
        gc.collect()

    def go_home_after_long_hide(self) -> None:
        """트레이에 RELEASE_AFTER_HIDE_MIN 넘게 숨겼다가 열 때(74 ②) — 보던 메뉴 대신 대시보드. 검색 화면이면 그대로.
        내려놓은 뒤라면 다시 읽기가 끝날 때 _restore 의 메뉴로 가므로(_on_loaded) 그것도 지운다."""
        if isinstance(getattr(self, "_restore", None), dict):
            self._restore.pop("page", None)
        if self.stack.currentIndex() == self.PAGE_MAIN:
            self._go_page("대시보드")

    def reload_after_release(self) -> None:
        """다시 열 때 — 그 계정의 저장된 경기를 DB 에서 다시 읽는다(1만 경기 약 1~2초). 넥슨에는 묻지 않는다."""
        if not self._released or self._held_by_clearing(MatchLoader):
            return   # 지우는 중이면 놓은 채로 — 끝나면 _on_storage_cleared 가 다시 부른다
        if self._ouid and self._loader and self._loader.isRunning():
            # 놓은 채로 둔다 — 전엔 여기서 _released 를 먼저 풀어 다시 읽기를 영영 건너뛰었다(108 5회차 M5).
            # 도는 로더는 취소된 켤 때 확인뿐이다(숨긴 동안 다른 검색은 없다) — 그 finished 가 다시 부른다
            return
        self._released = False
        if not self._ouid:
            self.start_prefetch()  # 검색 전에 놓은 미리 읽기 — 첫 검색이 다시 빠르게
            return
        self._set_busy(True)
        self.statusBar().showMessage(f"{self._nick}: 저장된 기록을 다시 읽는 중…")
        self._loader = MatchLoader(self._api, self._nick, config.DEFAULT_MATCH_TYPE, offline_ouid=self._ouid, auto=True)
        self._loader.progress.connect(self._on_progress)
        self._loader.notes_ready.connect(self._on_notes_ready)
        self._loader.finished_ok.connect(self._on_loaded)
        self._loader.failed.connect(self._on_failed)
        # 스레드가 끝난 뒤 미룬 켤 때 확인 — _on_loaded(finished_ok) 때는 아직 isRunning 이라 못 띄운다(4회차 S3)
        self._loader.finished.connect(self.resume_startup_check)
        self._loader.start()


class ConnectionCheckWorker(Worker):
    """[정보 › 연결 점검](96 W3) — check_api.USER_CHECKS 를 차례로, 결과는 한 줄씩 row 로. 검색과 같은 API 객체를 받아
    서버 모드면 서버 경로를 잰다. 사용자가 누른 것이라 게임 중에도 돈다(84 G3) · 점검 사이에서 멈춘다."""
    WRITES = frozenset({STORE_DETAILS, STORE_IMAGES})   # 메타 디스크 캐시 · 그림 받기(임시 폴더지만 같은 받기 함수)
    row = Signal(str, str, str)   # 점검 이름, 상태(check_api.OK·WARN·FAIL·SKIP), 글

    def __init__(self, api, nickname: str):
        super().__init__()
        self._api, self._nick = api, nickname
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        ctx = check_api.CheckCtx(nickname=self._nick, api=self._api)
        try:
            check_api.run_checks(check_api.USER_CHECKS, ctx, lambda n, r: self.row.emit(n, r.status, r.text),
                                 stop=lambda: self._cancel)
        except Exception as e:   # 점검 하나가 예상 밖으로 죽어도 표는 이유를 보인다
            self.row.emit("점검", check_api.FAIL, f"예기치 못한 오류가 났습니다. ({type(e).__name__})")


class StorageSizeWorker(Worker):
    """[정보 › 저장 공간] 크기 재기(57 K9) — 읽기만(WRITES 없음 · 지우는 중에도 띄운다)."""
    done = Signal(object)   # storage.Sizes

    def run(self) -> None:
        try:
            res = storage.measure(config.DB_PATH, config.RANK_DB_PATH, config.CACHE_DIR, stop=self.isInterruptionRequested,
                                  squads_path=config.squads_db_path())
        except Exception:   # noqa: BLE001 — 크기 하나 때문에 창이 죽지 않게. 칸은 "?"
            res = storage.Sizes()
        self.done.emit(res)


@dataclass
class ClearResult:
    kind: str
    state: str          # "ok" · "busy"(쓰는 쪽이 안 멈춤 · 파일을 잡고 있음) · "cancelled" · "error"
    removed: int = 0    # 지운 줄·파일·폴더 수
    failed: int = 0     # 못 지운 파일·폴더 수(다른 실행본이 열고 있음)
    detail: str = ""    # 복원: "settings"(기록은 되돌렸으나 설정 일부를 못 되돌림) · 복원 전 백업이 안 된 까닭(storage.BackupResult.state)
    pre_bytes: int = 0  # 복원: 복원 전에 만든 백업 zip 크기
    need: int = 0       # 복원: 복원 전 백업에 모자란 빈 공간


class ClearWorker(Worker):
    """[정보 › 저장 공간] 지우기 한 번(57 K9) — 먼저 멈춤 요청을 받은 쓰는 쪽(targets)이 끝나기를 기다리고, 그 뒤에 지운다.
    주인은 창(대화상자가 닫혀도 산다) · 지우는 동안 새로 띄우는 쪽은 걸쇠(CLEARING)가 막는다. 종료 표가 기다린다 —
    바꿔 끼우기 전이면 cancel 로 멈춰 옛 파일 그대로(reset_db 의 "cancelled")."""
    done = Signal(object)   # ClearResult

    def __init__(self, kind: str, targets: list):
        super().__init__()
        self.kind = kind
        self._targets = targets
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        deadline = time.monotonic() + config.CLEAR_HALT_WAIT_S
        for t in self._targets:
            try:
                t.wait(max(0, int((deadline - time.monotonic()) * 1000)))
            except RuntimeError:
                pass   # C++ 쪽이 이미 지워졌다 — 끝났다
        if any(_alive(t) for t in self._targets):
            self.done.emit(ClearResult(self.kind, "busy"))
            return
        try:
            self.done.emit(self._clear())
        except Exception:   # noqa: BLE001 — DB 잠김·디스크 등. 지운 데까지만 — 다시 누르면 이어서
            self.done.emit(ClearResult(self.kind, "error"))

    def _clear(self) -> ClearResult:
        k = self.kind
        if self._cancel.is_set():
            return ClearResult(k, "cancelled")
        if k == "cards":
            return ClearResult(k, "ok", storage.clear_cards(config.DB_PATH))
        if k == "squads":   # 토글은 그대로 — 다음 틱이 다시 받는다
            return ClearResult(k, "ok", storage.clear_squads(config.squads_db_path()))
        if k in ("images", "details"):
            ok, bad = (storage.clear_images if k == "images" else storage.clear_details)(config.CACHE_DIR)
            return ClearResult(k, "ok", ok, bad)
        state = storage.reset_db(config.DB_PATH, cancel=self._cancel.is_set)   # "all" — 바꿔 끼우기가 먼저(실패면 캐시도 그대로)
        if state != "ok":
            return ClearResult(k, state)
        ok, bad = storage.clear_cache(config.CACHE_DIR)
        with suppress(sqlite3.Error, OSError):   # 잠겨 못 지워도 수집이 꺼졌으니 예약이 다음 틱에 지운다
            storage.clear_squads(config.squads_db_path())
        return ClearResult(k, "ok", ok, bad)


class RestoreWorker(ClearWorker):
    """[정보 › 저장 공간] 복원 한 번(109 J9) — 걸쇠를 잡은 뒤의 작업이라 ClearWorker 꼴이다(WRITES 가 비어 `Worker.start` 가 걸쇠에 안 막힌다 ·
    쓰는 로더가 끝나기를 기다린 뒤 (복원 전 백업 →) 바꿔 끼운다). 종료 표는 `_clear_worker` 로 기다린다 — cancel 은 바꿔 끼우기 전까지 듣는다."""

    def __init__(self, targets: list, info: "storage.BackupInfo", pre_backup: Path | None):
        super().__init__("restore", targets)
        self._info = info
        self._pre_backup = pre_backup

    def _clear(self) -> ClearResult:
        if self._cancel.is_set():
            return ClearResult("restore", "cancelled")
        r = storage.restore(config.DB_PATH, config.SETTINGS_PATH, self._info, self._pre_backup, cancel=self._cancel.is_set)
        return ClearResult("restore", r.state, detail=r.detail, pre_bytes=r.pre_bytes, need=r.need)

    def run(self) -> None:
        try:
            super().run()
        finally:
            storage.discard(self._info)   # 쓰는 쪽이 안 멈춰 busy 로 끝났거나 취소됐어도 풀어 둔 사본은 남기지 않는다(여러 번 불러도 된다)


class BackupWorker(Worker):
    """[정보 › 저장 공간] 백업 만들기(109 J9) — fifa.db 는 읽기만(SQLite backup API)·쓰는 것은 데이터 폴더 임시 사본과 고른 곳의 zip 뿐이라
    WRITES 가 비어 걸쇠가 start 를 안 막는다(지우는 중인지는 MainWindow.start_backup 이 묻는다)."""
    done = Signal(object)   # storage.BackupResult

    def __init__(self, dest: str):
        super().__init__()
        self._dest = Path(dest)
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            res = storage.backup(config.DB_PATH, config.SETTINGS_PATH, self._dest, self._cancel.is_set)
        except Exception as e:   # noqa: BLE001 — 하나 때문에 창이 죽지 않게
            res = storage.BackupResult("error", detail=f"{type(e).__name__}: {e}")
        self.done.emit(res)


class RestoreInspectWorker(Worker):
    """[정보 › 저장 공간] 복원할 백업 검사(109 J9) — zip 을 데이터 폴더 안 임시 파일로 풀어 immutable 로 열어 보고 양쪽 집계를 낸다."""
    done = Signal(object)   # storage.BackupInfo

    def __init__(self, zip_path: str):
        super().__init__()
        self._zip = Path(zip_path)
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:
        try:
            info = storage.inspect_backup(self._zip, config.DB_PATH, self._cancel.is_set)
        except Exception as e:   # noqa: BLE001
            info = storage.BackupInfo("error", reason=f"백업 파일을 확인하지 못했습니다: {type(e).__name__}")
        self.done.emit(info)


def _alive(t) -> bool:
    try:
        return t.isRunning()
    except RuntimeError:
        return False


class CachePruneWorker(Worker):
    """켤 때 한 번 — 이미 DB 에 있는 경기의 디스크 캐시를 지운다(FCOnlineAPI.prune_detail_cache).
    수만 개 파일을 훑으니 UI 스레드에서 하지 않는다. 실패는 조용히 — 다음에 켤 때 다시."""
    WRITES = frozenset({STORE_FIFA, STORE_DETAILS, STORE_CARDS})
    done = Signal(int, int)  # 지운 수, 바이트

    def __init__(self, api: FCOnlineAPI):
        super().__init__()
        self._api = api

    def run(self) -> None:
        try:
            storage.sweep_tmp(config.DB_PATH.parent)   # 복원·백업 도중 죽어 남은 임시 파일(109 M42) — 앱이 막 켜졌으니 도는 복원은 없다
        except Exception:
            pass
        try:
            # 카드 날짜별 시세 보관(51단계) — 관문과 무관한 자리라 꺼 둔 사람도 안내문의 날 수대로 지워진다
            cardcollect.prune(config.DB_PATH, date.today())
        except Exception:
            pass
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                ids = store.all_match_ids(conn)
            finally:
                conn.close()
            self.done.emit(*self._api.prune_detail_cache(ids, stop=self.isInterruptionRequested))
        except Exception:
            pass


class UpdateCheckWorker(Worker):
    """GitHub 최신 릴리스 확인(updatecheck.check)을 UI 스레드 밖에서."""
    found = Signal(object)  # updatecheck.Release — 새 버전이 있을 때만
    latest = Signal()       # 실제로 확인했고 지금이 최신일 때만
    unknown = Signal()      # 확인 못 함(꺼짐·오프라인·릴리스 없음) — '최신'과 다르다
    season_notice = Signal(object)   # (종료일, 시작일) — 릴리스 본문에 공지가 있을 때만(1.3.1)

    def run(self) -> None:
        try:
            r = updatecheck.check_full()
            status, rel = r.status, r.release
            if r.season_notice is not None:
                self.season_notice.emit(r.season_notice)
        except Exception:
            status, rel = updatecheck.UNKNOWN, None  # 알림 하나 때문에 크래시 로그가 쌓이면 안 된다
        if status == updatecheck.NEWER and rel:
            self.found.emit(rel)
        elif status == updatecheck.LATEST:
            self.latest.emit()
        else:
            self.unknown.emit()


class UpdateDownloadWorker(Worker):
    """설치 파일 내려받기 + 체크섬 검증(updatecheck.download_verified)."""
    progress = Signal(int, int)  # (받은 바이트, 전체 바이트 — 모르면 0)
    done = Signal(str)           # 검증을 통과한 설치 파일 경로
    failed = Signal(str)

    def __init__(self, rel):
        super().__init__()
        self._rel = rel
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        dest = Path(tempfile.gettempdir()) / "FifaMatchTracker-update"
        try:
            path = updatecheck.download_verified(
                self._rel, dest, progress=self.progress.emit, cancelled=lambda: self._cancel)
        except updatecheck.UpdateError as e:
            self.failed.emit(str(e))
            return
        except Exception as e:  # 업데이트가 앱을 죽이면 안 된다
            self.failed.emit(f"업데이트 중 오류: {e}")
            return
        self.done.emit(str(path))


class KeyCheckWorker(Worker):
    """키 확인 호출(nexon_api.check_key)을 UI 스레드 밖에서 한다."""
    checked = Signal(str, str)  # (키, 실패 이유 — 통과면 빈 문자열)

    def __init__(self, key: str):
        super().__init__()
        self._key = key

    def run(self) -> None:
        try:
            reason = check_key(self._key, timeout=6) or ""
        except Exception as e:
            reason = f"확인 중 오류: {e}"
        self.checked.emit(self._key, reason)


class TeamColorDialog(QDialog):
    """팀컬러 정보 창(2.2.1 효과 창 · 67 R2 에서 넓힘 — 별도 창 · 모달 아님 · 하나만). 머리(엠블럼 · 이름 · 점유율) +
    탭 둘: [랭커 1만 명](rank.db — 카드 다섯 · 구단가치 구간별 · 대표 구단주 · 요청 0) · [효과 · 적용 선수](넥슨 데이터센터).
    같은 팀컬러를 다시 누르면 요청 없이 앞으로만, 다른 팀컬러면 내용만 바꾼다. 받기는 TeamColorEffectLoader — 도는 로더는
    갈아 끼울 때 cancel 하고 메인 창의 _tc_effect_loaders 에 끝날 때까지 남겨 종료 표가 기다린다(창이 먼저 닫혀도).
    1만 명 칸은 rank.db 가 바뀌면 메인 창의 _invalidate_rank_views 가 다시 읽힌다(3회차 M11)."""

    STEP_COLUMNS = ["단계", "인원", "효과"]
    PLAYER_COLUMNS = ["OVR", "선수", "포지션", "급여", "1강 시세"]
    TABS = ("랭커 1만 명", "효과 · 적용 선수")
    SIZE = (760, 780)
    EMBLEM_PX = 44

    def __init__(self, main: "MainWindow"):
        super().__init__(main)
        self.main = main
        self.setModal(False)
        self._req = 0
        self._label = ""
        self._meta: dict | None = None
        self._players: list = []
        self.detail: core.TcDetail | None = None   # 테스트가 본다
        v = QVBoxLayout(self)
        head = QHBoxLayout()
        self.lb_emblem = QLabel()
        self.lb_emblem.setFixedSize(self.EMBLEM_PX, self.EMBLEM_PX)
        self.lb_title = QLabel("")
        f = self.lb_title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.25)
        self.lb_title.setFont(f)
        self.lb_title.setWordWrap(True)
        head.addWidget(self.lb_emblem)
        head.addWidget(self.lb_title, 1)
        self.card_share = StatCard("1만 명 중 점유율", T.ACCENT)
        self.card_share.setVisible(False)
        head.addWidget(self.card_share)
        v.addLayout(head)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_rank_page(), self.TABS[0])
        eff = QWidget()
        self.tabs.addTab(eff, self.TABS[1])
        v.addWidget(self.tabs, 1)
        v = QVBoxLayout(eff)
        self.lb_status = QLabel("")
        self.lb_status.setWordWrap(True)
        self.lb_status.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(self.lb_status)
        self.box_pick = QHBoxLayout()   # "(구분 전)" — 두 후보 중 고르기
        v.addLayout(self.box_pick)
        self.tbl_steps = main._make_table(self.STEP_COLUMNS)
        self.tbl_steps.setSortingEnabled(False)
        v.addWidget(self.tbl_steps, 2)
        self.lb_players = QLabel("적용 선수(OVR 높은 순)")
        self.lb_players.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(self.lb_players)
        self.tbl_players = main._make_table(self.PLAYER_COLUMNS, icons={1: "season"})
        self.tbl_players.itemActivated.connect(main._on_player_cell_double_clicked)
        v.addWidget(self.tbl_players, 3)
        row = QHBoxLayout()
        self.btn_more = QPushButton(f"더 보기 (+{config.TEAMCOLOR_PLAYERS_PAGE}명)")
        self.btn_more.setStyleSheet(T.OUTLINE_BUTTON_QSS)
        self.btn_more.clicked.connect(self._on_more)
        self.btn_more.setVisible(False)
        self.lb_source = QLabel("")
        self.lb_source.setStyleSheet(f"color: {T.TEXT_DIM};")
        row.addWidget(self.btn_more)
        row.addStretch(1)
        row.addWidget(self.lb_source)
        v.addLayout(row)
        fit_to_screen(self, *self.SIZE)

    # ── 랭커 1만 명 칸(67 R2) ──
    # (제목, TcBoardRow 필드, 단위, 자리수, 좋고 나쁨 없음) — 변화는 지난주 스냅숏 대비(주간 요약과 같은 고르기)
    RANK_CARDS = (("가성비", "score", "점", 0, False), ("평균 점수", "elo", "점", 0, False),
                  ("시즌 승률 승÷(승+패)", "rate", "%p", 1, False), ("구단가치 중앙값", "value", "억", 1, True),
                  ("챔스 이상", "champ", "%p", 1, False))

    def _build_rank_page(self) -> QWidget:
        inner = QWidget()
        v = QVBoxLayout(inner)
        self.lb_rank_note = QLabel("")
        self.lb_rank_note.setWordWrap(True)
        self.lb_rank_note.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(self.lb_rank_note)
        self.rank_body = QWidget()
        b = QVBoxLayout(self.rank_body)
        b.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        self.rank_cards: dict[str, StatCard] = {}
        for i, (title, key, *_rest) in enumerate(self.RANK_CARDS):
            card = StatCard(title)
            self.rank_cards[key] = card
            grid.addWidget(card, i // 3, i % 3)
        b.addLayout(grid)
        self.lb_bins_title = MainWindow._title_label("구단가치 구간별: 이 팀컬러를 쓰는 사람이 어느 구간에 있나")
        b.addWidget(self.lb_bins_title)
        self.bins_list = MetricRowList(fixed=True)
        b.addWidget(self.bins_list)
        self.lb_owners_title = MainWindow._title_label("대표 구단주(이 팀컬러에서 점수 높은 순)")
        b.addWidget(self.lb_owners_title)
        self.owners_list = MetricRowList(fixed=True)
        b.addWidget(self.owners_list)
        v.addWidget(self.rank_body)
        v.addStretch(1)
        return VScrollArea(inner)

    def refresh_rank(self) -> bool:
        """1만 명 칸을 rank.db 에서 다시 — 보일 것이 있으면 True. 맨 이름 단위라 겹치는 이름은 두 종류의 합(안내 줄)."""
        name = teamcolor.name_of(self._label)
        res = self.main._rank_read(lambda c: core.tc_detail(c, name)) if name else None
        self.detail = res
        if res is None or res.at is None:
            self._rank_empty(MainWindow.rank_off_note("1만 명 중 이 팀컬러의 숫자를 보여 줍니다") if not config.RANK_COLLECT
                             else "모으는 중입니다. 다음 랭킹 수집부터 보입니다.")
            return False
        if res.now is None:
            self._rank_empty(f"랭킹 1만 명 중 이 팀컬러를 쓰는 사람이 없습니다({basis_text(BASIS_NEXON, res.at)}).")
            return False
        now, then = res.now, res.then
        note = [f"1만 위 안 {now.users:,}명"]
        note.append(f"변화는 {stamp(res.then_at)} 대비" if then is not None
                    else "지난주 원본 스냅숏이 없어 변화는 숨깁니다")
        if name in config.TEAMCOLOR_DUP_NAMES:
            note.append("같은 이름 팀컬러를 합친 숫자입니다(1만 명 순위표는 이름만 줍니다)")
        if now.score is None:
            note.append(f"가성비는 {config.B3_MIN_USERS}명 이상 쓰는 팀컬러만 냅니다")
        self.lb_rank_note.setText(" · ".join(note))
        self.rank_body.setVisible(True)
        self.card_share.setVisible(True)
        self.card_share.set(f"{now.share:.1f}%")
        self.card_share.set_sub(f"{now.users:,}명")
        self.card_share.set_delta(now.share, then.share if then else None, "%p", "지난주 대비", neutral=True)
        for _title, key, unit, digits, neutral in self.RANK_CARDS:
            card, val = self.rank_cards[key], getattr(now, key)
            old = getattr(then, key) if then is not None else None
            if key == "value":
                card.set(MainWindow._won(val))
                val, old = (None if val is None else val / 1e8), (None if old is None else old / 1e8)
            elif key in ("rate", "champ"):
                card.set(NA if val is None else f"{val:.1f}%" if key == "rate" else f"{val:.0f}%")
            elif key == "score":   # 134 — 같은 구단가치 칸 평균 대비 점수 차 · 목록과 같은 흐림 판정을 글로
                card.set(NA if val is None else value_money_text(val))
                card.set_sub("" if val is None else f"±{now.score_ci:,.0f}점" if now.score_sig
                             else f"±{now.score_ci:,.0f}점 · 보통과 가를 수 없습니다")
                card.setToolTip(glossary.tip("value_money", "1만 명 기준"))
            else:
                card.set(NA if val is None else f"{val:,.0f}")
            card.set_delta(val, old, unit, "지난주 대비", digits, neutral)
        day = NA if now.day_thin or now.day_rate is None else f"{now.day_rate:.1f}%"
        self.rank_cards["rate"].set_sub(f"하루 {day}")
        self.rank_cards["rate"].setToolTip("하루 승률은 어제 순위로 가른 하루 승÷(승+패)입니다. 인원이 적거나 쌍이 없으면 비워 둡니다.")
        rows = []
        for i, (b, c) in enumerate(res.bins):
            label = self.main._bin_label(b)
            if c is None:
                rows.append(MetricRow(label, "", (MetricCell(NA, "이 팀컬러 중"), MetricCell(NA, "챔스 이상")),
                                      dim=True, key=i, tip=f"이 구간 인원 {config.META_MIN_USERS}명 미만"))
                continue
            tone = delta_color(c.vs_bin) if c.vs_bin is not None and abs(c.vs_bin) >= 5 else None
            rows.append(MetricRow(label, f"{c.users:,}명", (
                MetricCell(pct_text(c.share), "이 팀컬러 중"),
                MetricCell(f"{c.champ:.0f}%", "챔스 이상", tone,
                           f"챔스 이상 {c.champ:.0f}% (윌슨 하한 {c.champ_lo:.0f}% · 구간 평균 대비 "
                           f"{0 if c.vs_bin is None else c.vs_bin:+.0f}%p)")),
                fill=c.share / 100, key=i))
        self.lb_bins_title.setVisible(bool(rows))
        self.bins_list.setVisible(bool(rows))
        self.bins_list.set_rows(rows)
        owners = []
        for o in res.owners:
            games = o.win + o.draw + o.lose
            rate = f"{o.win * 100 / games:.1f}%" if games else NA
            fkey = formation_key(o.formation) if o.formation else None
            owners.append(MetricRow(o.nickname, " · ".join(x for x in ("챔스 이상" if o.champ else "", o.formation) if x), (
                MetricCell(NA if o.elo is None else f"{o.elo:,.0f}", "점수"),
                MetricCell(rate, "시즌 승÷전체"),
                MetricCell(wdl_text(o.win, o.draw, o.lose), "승·무·패"),
                MetricCell(MainWindow._won(o.value), "구단가치")),
                rank=o.rank, icon=("formation", fkey) if fkey else (), key=o.nickname))
        self.lb_owners_title.setVisible(bool(owners))
        self.owners_list.setVisible(bool(owners))
        self.owners_list.set_rows(owners)
        self.main._start_list_icons(self.owners_list)
        return True

    def _rank_empty(self, text: str) -> None:
        self.lb_rank_note.setText(text)
        self.rank_body.setVisible(False)
        self.card_share.setVisible(False)
        self.bins_list.set_rows([])
        self.owners_list.set_rows([])

    # ── 열기 ──
    def open_label(self, label: str) -> None:
        if label == self._label and (self._meta is not None or self._busy()):
            self.refresh_rank()
            self.show()
            self.raise_()
            self.activateWindow()
            return
        self._start(label)
        # 1만 명 숫자가 있으면 그 탭부터(목록·내 상대 화면에서 여는 자리) — 없으면 효과 탭(지금까지의 첫 화면)
        self.tabs.setCurrentIndex(0 if self.refresh_rank() else 1)
        self.show()
        self.raise_()
        self.activateWindow()

    def _busy(self) -> bool:
        return any(ld.isRunning() and getattr(ld, "req", None) == self._req for ld in self.main._tc_effect_loaders)

    def _start(self, label: str, meta_id: int | None = None, have: list | None = None) -> None:
        self._req += 1
        for ld in self.main._tc_effect_loaders:
            ld.cancel()
        self.main._tc_effect_loaders = [x for x in self.main._tc_effect_loaders if x.isRunning()]
        if have is None:
            self._label, self._meta, self._players = label, None, []
            self.setWindowTitle(f"{label} - 팀컬러 정보")
            self.lb_title.setText(label)
            self.lb_emblem.clear()
            self._clear_pick()
            self.tbl_steps.setRowCount(0)
            self.tbl_players.setRowCount(0)
            self.btn_more.setVisible(False)
            self.lb_source.setText("")
        self.lb_status.setText("넥슨 데이터센터에서 읽는 중…" if config.WEB_DATA else "")
        self.btn_more.setEnabled(False)
        ld = TeamColorEffectLoader(self._req, label, meta_id, have)
        ld.loaded.connect(self._on_loaded)
        self.main._tc_effect_loaders.append(ld)
        ld.start()

    def _on_more(self) -> None:
        if self._meta is not None:
            self._start(self._label, self._meta["id"], list(self._players))

    def _clear_pick(self) -> None:
        while self.box_pick.count():
            w = self.box_pick.takeAt(0).widget()
            if w is not None:
                w.deleteLater()

    # ── 받은 것 그리기 ──
    def _on_loaded(self, view: TeamColorView) -> None:
        if not view.more:
            self.main.tc_data_changed()   # 갈아 끼운 뒤 늦게 온 결과·후보 고르기도 목록은 저장했다
        if view.req != self._req:
            return   # 갈아 끼운 뒤 늦게 온 옛 결과
        self.btn_more.setEnabled(True)
        if view.meta is not None:
            self.main._refresh_emblems()   # 이 로더가 팀컬러 목록을 막 저장했을 수 있다 — 엠블럼 지도의 첫째 출처
        if view.candidates:
            self._show_pick(view)
            return
        if view.meta is None and not view.more:
            self.lb_status.setText(view.message)
            return
        if not view.more:
            self._meta = view.meta
            self.lb_title.setText(f"{view.meta['name']}  ·  최고 {view.meta.get('max_step') or '-'}단계")
            if view.emblem_path:
                pm = QPixmap(view.emblem_path)
                if not pm.isNull():
                    self.lb_emblem.setPixmap(pm.scaled(self.EMBLEM_PX, self.EMBLEM_PX,
                                                       Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation))
            self.main._fill(self.tbl_steps, [[(f"{s['step']}단계", s["step"]),
                                              (f"{s['members']}명" if s["members"] else "-", s["members"] or 0),
                                              " · ".join(s["effects"]) or "-"]
                                             for s in (view.steps or [])], enable_sort=False)
            if not view.steps:   # 단계를 못 받았으면 목록의 최고 단계 한 줄이라도
                m = view.meta
                self.main._fill(self.tbl_steps, [[(f"{m.get('max_step') or '-'}단계", m.get("max_step") or 0),
                                                  (f"{m.get('members')}명" if m.get("members") else "-", 0),
                                                  " · ".join(m.get("effects") or []) or "-"]], enable_sort=False)
            self.lb_source.setText(" · ".join(t for t in ("넥슨 데이터센터 값", basis_text(BASIS_FETCHED, view.steps_day or view.meta.get("fetched_on"))) if t))
        self._players += view.players or []
        rows = [[(str(p.ovr) if p.ovr is not None else "-", p.ovr or 0),
                 IconCell(p.name, None, core.season_id_of(p.spid)), p.position,
                 (str(p.pay) if p.pay is not None else "-", p.pay or 0),
                 (MainWindow._bp(p.prices.get(1)), p.prices.get(1, -1))] for p in self._players]
        self.main._fill(self.tbl_players, rows, enable_sort=False)
        for i, p in enumerate(self._players):
            item = self.tbl_players.item(i, 1)
            if item:
                item.setData(Qt.ItemDataRole.UserRole, p.spid)   # 더블클릭 → 선수 카드(_on_player_cell_double_clicked)
        self.tbl_players.setSortingEnabled(True)
        self.btn_more.setVisible(bool(self._players) and not view.players_done)
        self.lb_players.setText(f"적용 선수(OVR 높은 순) {len(self._players):,}명"
                                + (f" · {view.players_message}" if view.players_message else ""))
        self.lb_status.setText(view.message)

    def _show_pick(self, view: TeamColorView) -> None:
        self._clear_pick()
        self.lb_status.setText("예전에 읽은 상대라 같은 이름의 두 팀컬러 중 어느 것인지 모릅니다. 고르세요.")
        for r in view.candidates:
            b = QPushButton(teamcolor.label(r["name"], r["emblem"]))
            b.setStyleSheet(T.OUTLINE_BUTTON_QSS)
            b.clicked.connect(lambda _=False, r=r: self._start(teamcolor.label(r["name"], r["emblem"]), r["id"]))
            self.box_pick.addWidget(b)
        self.box_pick.addStretch(1)


class TacticDialog(QDialog):
    """랭커의 저장 전술 창(110 ④ — 모달 아님 · 하나만). 머리(닉네임 · 순위 · 포메이션 · 마지막 경기 시각) + 저장된 전술 묶음.
    받기와 기억은 메인 창의 일이고(_open_tactic · _start_tactic) 여기는 그리기만 한다. 닫으면(finished) 메인 창이 로더를 멈추고 비운다."""

    SIZE = (1160, 780)
    OPEN = 3                              # 이만큼 펴 두고 나머지는 "외 N개" 로 접는다(U4)
    COLUMNS = ["자리", "선수", "개인 전술", "공격 참여도", "수비 참여도"]
    # 넥슨 스쿼드메이커의 팀 전술 배치(수비 · 공격 · 팀 성향)
    TEAM = (("수비", (("defensivestyle", "수비 스타일"), ("defwidth", "폭"), ("defdepth", "깊이"))),
            ("공격", (("offensive_style_buildup", "빌드업 플레이"), ("offensive_style_chancecreation", "기회 만들기"), ("offwidth", "폭"),
                    ("offplayerinbox", "박스 안쪽 선수"), ("offcornerkick", "코너킥"), ("offfreekick", "프리킥"))),
            ("팀 성향", (("teammentality", "성향"),)))
    CODE_OF = {role: code for code, role in tactic_codes.POSITION_ROLE.items()}

    def __init__(self, main: "MainWindow"):
        super().__init__(main)
        self.main = main
        self.setModal(False)
        self._nick, self._rank = "", None
        self.tables: list = []            # 그린 개인 전술 표(테스트가 본다)
        self.fold: Collapsible | None = None
        v = QVBoxLayout(self)
        self.lb_title = QLabel("")
        f = self.lb_title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.25)
        self.lb_title.setFont(f)
        v.addWidget(self.lb_title)
        self.lb_sub = QLabel("")
        self.lb_sub.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.lb_sub.setToolTip(glossary.tip("saved_tactic"))
        v.addWidget(self.lb_sub)
        row = QHBoxLayout()
        self.lb_state = MainWindow._note_label()
        self.btn_notice = QPushButton("안내 보기")
        self.btn_notice.clicked.connect(main._on_tactic_notice)
        row.addWidget(self.lb_state, 1)
        row.addWidget(self.btn_notice)
        v.addLayout(row)
        self.body = QWidget()
        self.box = QVBoxLayout(self.body)
        self.box.setContentsMargins(0, 0, 0, 0)
        v.addWidget(VScrollArea(self.body), 1)
        self._say("")
        fit_to_screen(self, *self.SIZE)

    # ── 메인 창이 부르는 것 ──
    def open_for(self, nick: str, rank: int | None) -> None:
        self._nick, self._rank = nick, rank
        self.setWindowTitle(f"{nick} - 저장된 전술")
        self.lb_title.setText(nick)
        self._head(None)
        self._clear_groups()
        self._say("")

    def front(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def show_progress(self, n: int, total) -> None:
        self._say(f"저장된 전술을 읽는 중 ({n}/{total or tactics.FIRST_REQ})" if n else "마지막 경기를 확인하는 중입니다.")

    def show_waiting(self) -> None:
        self._say("앞에서 고른 구단주를 마치는 중입니다.")

    def show_state(self, state: str) -> None:
        self._say(notice.TACTIC_TEXTS[state], button=state == "notice")

    def show_result(self, res) -> None:
        self._head(res)
        self._clear_groups()
        if res.state != "ok":
            self.show_state(res.state)
            return
        self._say("")
        rest = None
        for i, t in enumerate(res.tactics):
            box = self.box
            if i >= self.OPEN:
                if rest is None:
                    inner = QWidget()
                    rest = QVBoxLayout(inner)
                    rest.setContentsMargins(0, 0, 0, 0)
                    self.fold = Collapsible(f"외 {len(res.tactics) - self.OPEN}개", inner)
                    self.box.addWidget(self.fold)
                box = rest
            box.addWidget(self._group(i + 1, t))
        self.box.addStretch(1)

    def clear_body(self) -> None:
        """남의 닉네임과 전술을 남기지 않는다(닫음 · 내려놓기)."""
        self._nick, self._rank = "", None
        self.setWindowTitle("")
        self.lb_title.setText("")
        self._head(None)
        self._clear_groups()
        self._say("")

    # ── 그리기 ──
    def _say(self, text: str, button: bool = False) -> None:
        MainWindow._set_status(self.lb_state, text)
        self.btn_notice.setVisible(button)

    def _head(self, res) -> None:
        parts = [f"{self._rank:,}위"] if self._rank else []
        if res is not None:
            parts.append(core.formation_label(res.formation))
            if res.match_at is not None:
                parts.append(f"마지막 경기 {stamp(res.match_at)}")
        self.lb_sub.setText(" · ".join(p for p in parts if p))

    def _clear_groups(self) -> None:
        for t in self.tables:
            ld = getattr(t, "_icon_loader", None)
            if ld is not None and ld.isRunning():
                ld.cancel()               # 물러난 로더는 _icon_loaders 에 남아 종료 표가 기다린다
        self.tables, self.fold = [], None
        MainWindow._clear(self.box)

    @staticmethod
    def title_of(no: int, cells) -> str:
        more = f" 외 {len(cells) - 1}칸" if len(cells) > 1 else ""
        return f"전술 {no}: {tactics.cell_label(cells[0])}{more}"

    def _group(self, no: int, t) -> QGroupBox:
        gb = QGroupBox(self.title_of(no, t.cells))
        gb.setToolTip("\n".join(tactics.cell_label(c) for c in t.cells) if len(t.cells) > 1 else "")
        h = QHBoxLayout(gb)
        left = QVBoxLayout()
        left.addLayout(self._team_grid(dict(t.team)))
        left.addStretch(1)
        h.addLayout(left)
        right = QVBoxLayout()
        right.addWidget(self._player_table(t.players))
        right.addStretch(1)
        h.addLayout(right, 1)
        h.setSpacing(20)
        return gb

    def _team_grid(self, team: dict) -> QGridLayout:
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        r = 0
        for head, keys in self.TEAM:
            g.addWidget(MainWindow._title_label(head), r, 0, 1, 3)
            r += 1
            for key, name in keys:
                v = team[key]
                lb = QLabel(name)
                lb.setStyleSheet(f"color: {T.TEXT_DIM};")
                g.addWidget(lb, r, 0)
                value = QLabel(tactic_codes.team_value(key, v))
                bar = tactic_codes.team_bar(key, v)
                if bar is None:
                    g.addWidget(value, r, 1, 1, 2)
                else:
                    value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    g.addWidget(value, r, 1)
                    g.addWidget(StepBar(*bar), r, 2)
                r += 1
        g.setColumnStretch(2, 1)
        return g

    def _player_table(self, players) -> FitTableWidget:
        """개인 전술 — 축구장 줄 순서(공격 → GK). 기본값 그대로 둔 항목은 빈 칸이다."""
        codes = [self.CODE_OF.get(p.role) for p in players]
        order = [i for line in core.pitch_rows(codes) for i in line]
        order += [i for i in range(len(players)) if i not in order]   # 모르는 자리도 버리지 않는다
        tbl = self.main._make_table(self.COLUMNS, icons={1: "season"})
        rows = []
        for i in order:
            p = players[i]
            names = ", ".join(tactic_codes.player_value(p.role, c, lv) for c, lv in p.strategy)
            rows.append([p.role.upper(), IconCell(self.main._names.get(p.spid, str(p.spid)), None, core.season_id_of(p.spid)),
                         names, str(p.part[0]), str(p.part[1])])
        self.main._fill(tbl, rows, enable_sort=False)   # 축구장 순서가 정보라 정렬을 켜지 않는다
        for r, i in enumerate(order):
            item = tbl.item(r, 1)
            if item:
                item.setData(Qt.ItemDataRole.UserRole, players[i].spid)   # 두 번 누르면 선수 카드
        tbl.itemActivated.connect(self.main._on_player_cell_double_clicked)
        self.tables.append(tbl)
        return tbl


# ── 처음 켤 때 소개(96 O3) ─────────────────────────────────────────────
# (제목, 그림 — assets/intro/ 안 이름(둘러보기 자료로 뜬 화면 · 실제 닉네임 없음), 글). 소개 창과 [도움말 › 소개] 가 같이 쓴다
INTRO_PAGES = (
    ("이 앱이 하는 일", "dashboard.png",
     "감독모드 경기 기록을 모아 승률, 흐름, 선수 기록을 한눈에 보여 줍니다. 넥슨이 만든 앱이 아닌 개인이 만든 비공식 앱입니다."),
    ("API 키가 필요한 까닭", "analysis.png",
     "경기 기록은 넥슨 오픈API 에서 받습니다. 이 PC 가 넥슨에 직접 묻습니다. 키는 이 PC 에만 저장합니다. "
     "키 발급은 무료이며 몇 분이면 됩니다."),
    ("처음 검색은 몇 분 걸립니다", "matches.png",
     "처음에는 넥슨에 남아 있는 지난 한 달 정도의 경기를 한 번에 받습니다. 그다음부터는 새 경기만 받아 금방 끝납니다. "
     "키를 넣기 전에 화면을 먼저 보고 싶으면 키 입력 창에서 [키 없이 둘러보기] 를 눌러 보세요."),
)
INTRO_IMAGE_W = 560   # 그림 표시 폭(논리 픽셀) — 원본은 1200 폭이라 150% 화면에서도 줄여 그린다(흐리지 않게)


def intro_needed() -> bool:
    """새 설치 첫 실행에만 — 아직 아무 안내에도 동의하지 않았고(업그레이드한 사람은 이미 동의했다) 소개를 본 표시가 없다.
    본 표시는 settings.ini(창을 만들기 전에도 읽는다)."""
    if config.DEMO or config.NOTICE_ACCEPTED > 0:
        return False
    try:
        s = QSettings(str(config.SETTINGS_PATH), QSettings.Format.IniFormat)
        return str(s.value(config.INTRO_SEEN_KEY, "") or "") != "1"
    except Exception:
        return False


def mark_intro_seen() -> None:
    try:
        s = QSettings(str(config.SETTINGS_PATH), QSettings.Format.IniFormat)
        s.setValue(config.INTRO_SEEN_KEY, "1")
        s.sync()
    except Exception:
        pass   # 못 적으면 다음 실행에 한 번 더 보일 뿐


class IntroView(QWidget):
    """소개 세 장 — 한 장씩 넘긴다. 그림이 없으면(빌드에서 빠짐) 글만."""

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        self.pages = QStackedWidget()
        for title, image, text in INTRO_PAGES:
            p = QWidget()
            pv = QVBoxLayout(p)
            lb_t = QLabel(f"<b>{html.escape(title)}</b>")
            tf = lb_t.font()
            tf.setPointSize(T.PT_2XL)
            lb_t.setFont(tf)
            pv.addWidget(lb_t)
            pic = QLabel()
            pix = QPixmap(str(config.asset_path(f"assets/intro/{image}")))
            if not pix.isNull():
                dpr = max(1.0, self.devicePixelRatioF())
                pix = pix.scaledToWidth(int(INTRO_IMAGE_W * dpr), Qt.TransformationMode.SmoothTransformation)
                pix.setDevicePixelRatio(dpr)
                pic.setPixmap(pix)
            pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pv.addWidget(pic)
            lb = QLabel(text)
            lb.setWordWrap(True)
            pv.addWidget(lb)
            pv.addStretch(1)
            self.pages.addWidget(p)
        v.addWidget(self.pages, 1)
        row = QHBoxLayout()
        self.lb_count = QLabel("")
        row.addWidget(self.lb_count)
        row.addStretch(1)
        self.btn_prev = QPushButton("이전")
        self.btn_prev.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.btn_next = QPushButton("다음")
        self.btn_next.clicked.connect(lambda: self.go(self.pages.currentIndex() + 1))
        row.addWidget(self.btn_prev)
        row.addWidget(self.btn_next)
        v.addLayout(row)
        self.go(0)

    def go(self, i: int) -> None:
        i = max(0, min(self.pages.count() - 1, i))
        self.pages.setCurrentIndex(i)
        self.lb_count.setText(f"{i + 1} / {self.pages.count()}")
        self.btn_prev.setEnabled(i > 0)
        self.btn_next.setEnabled(i < self.pages.count() - 1)

    def at_last(self) -> bool:
        return self.pages.currentIndex() == self.pages.count() - 1


class IntroDialog(QDialog):
    """처음 켤 때 이용 안내 **앞에** 한 번(96 O3) — [건너뛰기] 도 본 것으로 친다. 마지막 장에서 [다음] 자리가 [시작하기]."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} - 소개")
        v = QVBoxLayout(self)
        self.view = IntroView()
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.btn_skip = QPushButton("건너뛰기")
        self.btn_skip.clicked.connect(self.accept)
        row.addWidget(self.btn_skip)
        row.addStretch(1)
        self.btn_start = QPushButton("시작하기")
        self.btn_start.clicked.connect(self.accept)
        row.addWidget(self.btn_start)
        v.addLayout(row)
        self.view.pages.currentChanged.connect(lambda _i: self._sync())
        self._sync()
        fit_to_screen(self, INTRO_IMAGE_W + 80, 620)

    def _sync(self) -> None:
        last = self.view.at_last()
        self.btn_start.setVisible(last)
        self.btn_skip.setVisible(not last)
        # Enter = 다음 장 · 마지막 장에선 [시작하기](96 K3) — 참으로 놓는 쪽을 뒤에(그게 창의 기본 단추가 된다)
        self.view.btn_next.setDefault(False)
        self.btn_start.setDefault(False)
        (self.btn_start if last else self.view.btn_next).setDefault(True)


# 키 발급 단계(96 O1) — (그림 — assets/keyguide/ 안 이름, 한 줄). 그림은 넥슨 오픈API 사이트를 떠서 계정 정보·게임 이름·로고를 가린 것(U1·U6).
# 사이트가 바뀌면 그림만 갈아 끼운다(같은 이름). 원본은 표시 폭의 두 배 이상 — 150% 화면에서 줄여 그려 흐리지 않게
KEY_GUIDE = (
    ("step1.png", f"<a href='{KEY_ISSUE_URL}'>NEXON Open API</a> 에 로그인합니다."),
    ("step2.png", "[애플리케이션 등록] 을 누릅니다."),
    ("step3.png", "<b>서비스 단계</b>를 고르고 등록합니다. 개발 단계 키는 하루 1,000건까지라 처음 검색을 끝내지 못합니다."),
    ("step4.png", "발급된 키를 복사해 아래 칸에 붙여 넣습니다."),
)
KEY_GUIDE_W = 280   # 단계 그림 하나의 표시 폭(논리 픽셀) — 두 칸씩 두 줄


class ApiKeyDialog(QDialog):
    """넥슨 오픈API 키 입력 — 첫 실행, 또는 넥슨이 키를 거절했을 때.

    받은 사람이 숨김 폴더(%LOCALAPPDATA%)에 .env 를 직접 만들 필요가 없게 한다.
    넥슨에 한 번 물어 통과한 키만 config.save_api_key 로 저장한다.
    """
    _running: set = set()  # 창이 먼저 닫혀도 확인 스레드가 끝날 때까지 참조를 쥔다
    DEMO_RESULT = 2        # [키 없이 둘러보기] — 취소(0)·확인(1)과 다른 결과값(_open_window 가 데모를 띄운다)

    def __init__(self, parent=None, reason: str = "", allow_demo: bool = False):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} - API 키")
        v = QVBoxLayout(self)
        intro = QLabel("넥슨 오픈API 키가 필요합니다. 키는 무료로 바로 발급됩니다.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        # 96 O1 — 단계마다 그림 한 장 + 한 줄. 그림이 없으면(사이트가 바뀌어 뺐거나 빌드에서 빠짐) 글만
        grid = QGridLayout()
        grid.setSpacing(8)
        self.guide_pics: list[QLabel] = []
        for i, (image, text) in enumerate(KEY_GUIDE):
            cell = QVBoxLayout()
            pix = QPixmap(str(config.asset_path(f"assets/keyguide/{image}")))
            if not pix.isNull():
                dpr = max(1.0, self.devicePixelRatioF())
                pix = pix.scaledToWidth(int(KEY_GUIDE_W * dpr), Qt.TransformationMode.SmoothTransformation)
                pix.setDevicePixelRatio(dpr)
                pic = QLabel()
                pic.setPixmap(pix)
                cell.addWidget(pic)
                self.guide_pics.append(pic)
            lb = QLabel(f"{i + 1}. {text}")
            lb.setOpenExternalLinks(True)
            lb.setWordWrap(True)
            cell.addWidget(lb)
            cell.addStretch(1)
            grid.addLayout(cell, i // 2, i % 2)
        v.addLayout(grid)
        self.ed_key = QLineEdit()
        self.ed_key.setPlaceholderText("live_… 또는 test_…")
        # Enter 는 기본 단추 [확인] 이 받는다(96 K3) — returnPressed 도 이으면 Enter 한 번에 확인이 두 번
        v.addWidget(self.ed_key)
        self.lb_msg = QLabel(reason)
        self.lb_msg.setWordWrap(True)
        self.lb_msg.setStyleSheet(f"color: {T.ERROR};")
        v.addWidget(self.lb_msg)
        row = QHBoxLayout()
        # 키가 없는 첫 실행에서만 — 넥슨이 키를 거절해 다시 뜬 창(이미 쓰는 사람)엔 없다(96 시작 경로 표)
        self.btn_demo: QPushButton | None = None
        if allow_demo:
            self.btn_demo = QPushButton("키 없이 둘러보기")
            self.btn_demo.setToolTip("지어낸 경기로 화면을 먼저 봅니다. 넥슨에 묻지 않고 아무것도 저장하지 않습니다.")
            self.btn_demo.clicked.connect(lambda: self.done(self.DEMO_RESULT))
            row.addWidget(self.btn_demo)
        row.addStretch(1)
        self.btn_ok = QPushButton("확인")
        self.btn_ok.setDefault(True)   # 정하지 않으면 Qt 가 포커스 다음 단추([키 없이 둘러보기])를 골랐다(96 K3)
        self.btn_ok.clicked.connect(self._on_submit)
        btn_cancel = QPushButton("취소")
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_ok)
        row.addWidget(btn_cancel)
        v.addLayout(row)
        fit_to_screen(self, 2 * KEY_GUIDE_W + 60 if self.guide_pics else 460, self.sizeHint().height())

    def _on_submit(self) -> None:
        key = self.ed_key.text().strip()
        if not key:
            self.lb_msg.setText("키를 입력해 주세요.")
            return
        self.btn_ok.setEnabled(False)
        self.ed_key.setEnabled(False)
        self.lb_msg.setText("넥슨에 확인하는 중…")
        worker = KeyCheckWorker(key)
        self._running.add(worker)
        worker.checked.connect(self._on_checked)
        worker.finished.connect(lambda w=worker: self._running.discard(w))
        worker.start()

    def _on_checked(self, key: str, reason: str) -> None:
        if not self.isVisible():
            return  # 확인 중에 창을 닫았다
        self.btn_ok.setEnabled(True)
        self.ed_key.setEnabled(True)
        if reason:
            self.lb_msg.setText(reason)
            return
        try:
            config.save_api_key(key)
        except OSError as e:
            self.lb_msg.setText(f"키를 저장하지 못했습니다: {e}")
            return
        self.accept()


class KeyReadFailDialog(QDialog):
    """저장해 둔 API 키를 읽지 못했을 때(109 J8 · config.KEY_STATE "fail") — 키 창으로 가기 전에 한 번 묻는다.
    키가 없는 것과 달라서 새 키를 받지 않는다(받으면 읽지 못한 옛 키 위에 덮어쓴다). [다시 읽기] 가 "ok"/"none" 을 얻으면
    accept(그 뒤는 평소 길), [끝내기] 는 QUIT_RESULT, X·Esc 는 reject."""
    QUIT_RESULT = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} - API 키")
        v = QVBoxLayout(self)
        intro = QLabel("저장해 둔 API 키를 읽지 못했습니다. Windows 자격 증명 관리자가 응답하지 않는 것으로 보입니다. "
                       "잠시 뒤 [다시 읽기]를 눌러 주세요. 키는 지워지지 않았습니다.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.lb_msg = QLabel("")
        self.lb_msg.setWordWrap(True)
        self.lb_msg.setStyleSheet(f"color: {T.ERROR};")
        v.addWidget(self.lb_msg)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_retry = QPushButton("다시 읽기")
        self.btn_retry.setDefault(True)
        self.btn_retry.clicked.connect(self._on_retry)
        self.btn_quit = QPushButton("끝내기")
        self.btn_quit.clicked.connect(lambda: self.done(self.QUIT_RESULT))
        row.addWidget(self.btn_retry)
        row.addWidget(self.btn_quit)
        v.addLayout(row)
        fit_to_screen(self, 460, self.sizeHint().height())

    def _on_retry(self) -> None:
        if config.reload_key() == "fail":
            self.lb_msg.setText("아직 읽지 못했습니다. 잠시 뒤 다시 눌러 주세요.")
            return
        self.accept()


def _key_gate(shell: tray.AppShell, from_tray: bool) -> bool:
    """키 관문(109 J8) — 키를 읽지 못한 상태("fail")로는 메인 창·FCOnlineAPI·셸 예약을 만들지 않는다. 넘어가도 되면 True.
    먼저 화면 없이 한 번 다시 읽고(로그온 직후 자동 실행의 일시 실패가 몇 시간 뒤 [열기]에서 까닭 없는 창으로 보이지 않게),
    그래도 "fail" 이면 [다시 읽기]·[끝내기] 창. 일반 시작의 X·Esc 는 [끝내기]와 같고, 트레이 [열기]로 뜬 경우는 트레이에 남는다."""
    if config.KEY_STATE != "fail":
        return True
    config.reload_key()   # 조용히 — save_api_key 를 거치지 않는다(구단주 분포 토글을 "key" 사유로 끄지 않게)
    if config.KEY_STATE != "fail":
        return True
    rc = KeyReadFailDialog().exec()
    if rc == QDialog.DialogCode.Accepted:
        return True
    if rc == KeyReadFailDialog.QUIT_RESULT or not from_tray:
        shell.quit_app()
    return False


def _notice_browser(html: str) -> QTextBrowser:
    tb = QTextBrowser()
    tb.setOpenExternalLinks(True)
    tb.setHtml(html)
    return tb


class ChangesDialog(QDialog):
    """업데이트 뒤 처음 켤 때 한 번 — 그 사이 버전들의 CHANGELOG 절(84 H2). 받는 사람이 읽는 글이라 그대로 보여 준다."""

    def __init__(self, markdown: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} - {config.APP_VERSION} 바뀐 점")
        v = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setMarkdown(markdown)
        v.addWidget(self.browser, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        btn = QPushButton("확인")
        btn.setDefault(True)
        btn.clicked.connect(self.accept)
        row.addWidget(btn)
        v.addLayout(row)
        fit_to_screen(self, 620, 560)


class UpdateConfirmDialog(QDialog):
    """[업데이트] 를 눌렀을 때 묻는 창 — 릴리스 본문(CHANGELOG 절과 같은 마크다운)을 스크롤 안에 그려 보여 준다.
    QMessageBox 였을 때는 `**` 가 글자 그대로 보이고, 본문이 길면 창이 화면보다 커져 단추가 화면 밖으로 나갔다(2026-11-16 사용자 캡처)."""

    def __init__(self, rel, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} - 업데이트")
        v = QVBoxLayout(self)
        self.lb_ask = QLabel(f"{config.APP_VERSION} → {rel.tag} 로 업데이트할까요?\n"
                             "내려받은 뒤 앱이 닫히고, 설치가 끝나면 다시 켜집니다. 전적 기록은 그대로입니다.")
        self.lb_ask.setWordWrap(True)
        v.addWidget(self.lb_ask)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setMarkdown(rel.notes or "")
        self.browser.setVisible(bool(rel.notes))
        v.addWidget(self.browser, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_yes = QPushButton("업데이트")
        self.btn_yes.setDefault(True)
        self.btn_yes.clicked.connect(self.accept)
        self.btn_no = QPushButton("나중에")
        self.btn_no.clicked.connect(self.reject)
        row.addWidget(self.btn_yes)
        row.addWidget(self.btn_no)
        v.addLayout(row)
        fit_to_screen(self, 620, 560 if rel.notes else 180)


class NoticeDialog(QDialog):
    """첫 실행(또는 안내 글이 바뀐 뒤) 이용 안내 동의 + 넥슨 홈페이지 데이터 선택.

    웹 데이터는 **기본 체크 안 됨** — 예전 버전에서 켜져 있었어도 여기서 다시 고른다
    (고지 없이 켜진 채 남지 않게). 동의하지 않고 닫으면 앱을 켜지 않는다.
    """

    def __init__(self, parent=None, reask: bool = False):
        """reask: 이미 동의한 사람에게 바뀐 안내를 다시 묻는다(1.3.1 사용자 ⑤) — 홈페이지 데이터 체크를 **지금 값으로**
        채우고 바뀐 점을 맨 위에. 처음 동의(reask=False)는 지금처럼 빈 칸(D5)."""
        super().__init__(parent)
        self.reask = reask
        self.setWindowTitle(f"{config.APP_NAME} - 이용 안내" + (" (바뀐 점)" if reask else ""))
        v = QVBoxLayout(self)
        v.addWidget(_notice_browser((notice.changes_html(config.NOTICE_ACCEPTED) if reask else "")
                                    + notice.TERMS_HTML + notice.PRIVACY_HTML + notice.WEB_DATA_HTML
                                    + notice.RANK_COLLECT_HTML + notice.TRAY_HTML), 1)
        self.chk_web = QCheckBox(notice.WEB_DATA_CHECK)
        self.chk_web.setChecked(reask and config.WEB_DATA)
        self.chk_agree = QCheckBox(notice.AGREE_CHECK)
        web_row = QHBoxLayout()
        web_row.addWidget(self.chk_web)
        # D5: 처음 동의는 체크를 비워 두되(고지 없이 켜진 채 남지 않게), 켜 둔 사람이 [시작]만 눌러 모르고 끄지 않게 알린다.
        # 다시 묻기는 체크가 이미 지금 값이라 이 글이 필요 없다 — [시작]만 눌러도 홈페이지 데이터·수집이 그대로다.
        on_now = config.WEB_DATA and not reask
        self.lb_web_now = QLabel(notice.WEB_DATA_ON_NOW if on_now else "")
        self.lb_web_now.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.lb_web_now.setVisible(on_now)
        web_row.addWidget(self.lb_web_now)
        web_row.addStretch(1)
        v.addLayout(web_row)
        v.addWidget(self.chk_agree)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_ok = QPushButton("시작")
        self.btn_ok.setDefault(True)   # 96 K3 — 동의 전엔 꺼져 있어 Enter 가 아무것도 안 한다([닫기] 를 누르지 않는다)
        self.btn_ok.setEnabled(False)
        self.btn_ok.clicked.connect(self._on_accept)
        self.chk_agree.toggled.connect(self.btn_ok.setEnabled)
        btn_cancel = QPushButton("닫기")
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_ok)
        row.addWidget(btn_cancel)
        v.addLayout(row)
        fit_to_screen(self, 620, 640)

    def _on_accept(self) -> None:
        if not self.chk_agree.isChecked():
            return
        try:
            config.accept_notice(self.chk_web.isChecked())
        except OSError as e:
            QMessageBox.warning(self, "저장 실패", f"설정을 저장하지 못했습니다: {e}")
            return
        self.accept()


class NoteDialog(QDialog):
    """한 줄 메모(와 상대 태그) 입력 창(109 L2·F1) — 메모는 줄바꿈 없는 한 줄, 태그는 쉼표로 나눈다. 값 정리는 store.clean_memo·clean_tags."""

    def __init__(self, parent: QWidget, title: str, memo: str = "", tags=(), with_tags: bool = False):
        super().__init__(parent)
        self.setWindowTitle(title)
        fit_to_screen(self, 420, 190 if with_tags else 130)
        v = QVBoxLayout(self)
        self.ed_memo = QLineEdit(memo)
        self.ed_memo.setMaxLength(config.NOTE_MEMO_MAX)
        self.ed_memo.setPlaceholderText("한 줄 메모")
        v.addWidget(self.ed_memo)
        self.ed_tags: QLineEdit | None = None
        if with_tags:
            self.ed_tags = QLineEdit(", ".join(tags))
            self.ed_tags.setPlaceholderText(f"태그 (쉼표로 나눔 · 최대 {config.NOTE_TAGS_MAX}개)")
            v.addWidget(self.ed_tags)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_ok = QPushButton("저장")
        self.btn_ok.setObjectName("primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_cancel = QPushButton("취소")
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_ok)
        row.addWidget(self.btn_cancel)
        v.addLayout(row)

    def memo(self) -> str:
        return store.clean_memo(self.ed_memo.text())

    def tags(self) -> tuple[str, ...]:
        return store.clean_tags((self.ed_tags.text() if self.ed_tags is not None else "").replace("，", ",").split(","))


class MatchDetailDialog(QDialog):
    """경기 상세 창(65 M3) — 머리(양쪽 작은 축구장 · 점수 · 결과 · 이 시즌 맞대결) + 탭 넷. 채우기는 MainWindow._make_match_detail,
    닫은 뒤 로더 정리는 MainWindow._close_match_detail(모달 — 3판 S3). 테스트는 아래 속성으로 읽는다."""
    TABS = ("요약", "스쿼드", "슛", "상대 전적")

    def __init__(self, parent: QWidget, opponent: str):
        super().__init__(parent)
        self.setWindowTitle(f"{opponent} 경기 상세")
        fit_to_screen(self, 600, 760)   # 예전 상대 스쿼드 창과 같은 크기 — 탭 안은 세로 스크롤(PyQt 9)
        self.v = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.loaders: list = []
        self.pitches: dict[str, PitchWidget] = {}
        self.side_buttons: dict[str, QPushButton] = {}
        self.side_pages: dict[str, int] = {}
        self.squad_stack: QStackedWidget | None = None
        self.replay_timer: QTimer | None = None   # 슛 탭 재생(88 P3) — 슛 탭을 만들 때 채운다
        self.match_id = ""                        # 109 — 표시·메모 줄이 붙는 경기 번호(머리 아래 줄이 채운다)
        self.mark_buttons: dict[str, QPushButton] = {}
        self.memo_edit: QLineEdit | None = None
        self.btn_memo_save: QPushButton | None = None
        self.btn_compare: QPushButton | None = None   # 110 R3 — [구단주 비교](머리 아래 줄이 채운다)
        self.compare_note: QLabel | None = None
        self.tc_colors: dict = {}                 # 113 N29 — 쪽 → core.SideColors · 줄 목록 · 안내 글
        self.tc_lists: dict = {}
        self.tc_notes: dict = {}

    def show_side(self, key: str) -> None:
        """스쿼드 탭의 나 / 상대 칸."""
        if self.squad_stack is None or key not in self.side_pages:
            return
        self.squad_stack.setCurrentIndex(self.side_pages[key])
        self.side_buttons[key].setChecked(True)

    def side(self) -> str | None:
        if self.squad_stack is None:
            return None
        return next((k for k, i in self.side_pages.items() if i == self.squad_stack.currentIndex()), None)


def open_data_folder() -> bool:
    """[정보] [데이터 폴더 열기](84 S2) — 키·기록·오류 기록이 있는 곳을 탐색기로."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(config.DATA_DIR)))


def issue_url() -> str:
    """[정보] [문제 알리기](84 H1) — 버전·오류 기록 끝을 채운 GitHub 이슈 작성 주소. 보내기는 사용자가 브라우저에서."""
    q = urlencode({"title": f"[{config.APP_VERSION}] ",
                   "body": crashlog.report_body(config.DATA_DIR / "logs", config.APP_VERSION)},
                  quote_via=quote)
    return f"{config.ISSUE_NEW_URL}?{q}"


BACKUP_FILTER = "백업 파일 (*.zip)"


def backup_default_name(prefix: str = "기록백업") -> str:
    """파일 고르기 창이 처음 보여 줄 이름 — 사용자 폴더 안."""
    return str(Path.home() / f"{prefix}_{date.today():%Y%m%d}.zip")


def choose_backup_save(parent, default: str) -> str:
    """백업을 저장할 파일 고르기 → 경로("" = 취소). 고르는 자리를 이 한 곳으로 둬서 테스트가 바꿔 끼운다(109 M7)."""
    path, _ = QFileDialog.getSaveFileName(parent, "백업 파일 저장", default, BACKUP_FILTER)
    if path and not path.lower().endswith(".zip"):
        path += ".zip"
    return path


def choose_backup_open(parent) -> str:
    """복원할 백업 파일 고르기 → 경로("" = 취소)."""
    path, _ = QFileDialog.getOpenFileName(parent, "복원할 백업 파일", str(Path.home()), BACKUP_FILTER)
    return path


class RestoreConfirmDialog(QDialog):
    """복원 확인(109 J9) — 백업과 지금 기록을 나란히 보여 주고, [복원 전에 지금 기록을 백업](기본 켬)을 묻는다.
    Enter 가 복원을 누르지 않게 기본 단추는 [취소]."""

    def __init__(self, info, parent=None):
        super().__init__(parent)
        self.setWindowTitle("내 기록 복원")
        v = QVBoxLayout(self)
        v.addWidget(QLabel("백업 파일의 기록으로 지금 기록을 바꿉니다. 지금 기록은 되돌릴 수 없습니다."))
        grid = QGridLayout()
        for c, head in enumerate(("", "백업 파일", "지금 기록")):
            lb = QLabel(f"<b>{head}</b>")
            grid.addWidget(lb, 0, c)
        rows = (("경기 수", "matches"), ("마지막 경기", "last_match"), ("계정 수", "accounts"))
        for r, (name, attr) in enumerate(rows, start=1):
            grid.addWidget(QLabel(name), r, 0)
            for c, summ in ((1, info.backup), (2, info.current)):
                val = getattr(summ, attr) if summ.exists else ""
                text = f"{val:,}" if isinstance(val, int) and summ.exists else (val or "없음")
                lb = QLabel(text)
                lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(lb, r, c)
        v.addLayout(grid)
        self.chk_pre = QCheckBox("복원 전에 지금 기록을 백업")
        self.chk_pre.setChecked(True)
        v.addWidget(self.chk_pre)
        note = QLabel("랭킹 수집 기록(rank.db)과 API 키는 바뀌지 않습니다. 복원이 끝나면 프로그램을 닫고 다시 켜 주세요.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(note)
        box = QDialogButtonBox()
        self.btn_ok = box.addButton("복원", QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_cancel = box.addButton("취소", QDialogButtonBox.ButtonRole.RejectRole)
        self.btn_cancel.setDefault(True)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        v.addWidget(box)
        fit_to_screen(self, 520, 320)


class AboutDialog(QDialog):
    """[정보] — 버전·이용 안내·개인정보·라이선스, 넥슨 홈페이지 데이터 켜고 끄기."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} - 정보")
        v = QVBoxLayout(self)
        head = QLabel(f"<b>{config.APP_NAME}</b> {config.APP_VERSION}<br>"
                      f"{notice.UNOFFICIAL}<br>"
                      f"<a href='{config.REPO_URL}'>{config.REPO_URL}</a>")
        head.setOpenExternalLinks(True)
        head.setWordWrap(True)
        v.addWidget(head)
        tools = QHBoxLayout()
        self.btn_folder = QPushButton("데이터 폴더 열기")
        self.btn_folder.setToolTip("키·전적 기록·오류 기록이 있는 폴더를 엽니다.")
        self.btn_folder.clicked.connect(open_data_folder)
        self.btn_issue = QPushButton("문제 알리기")
        self.btn_issue.setToolTip("버전과 오류 기록을 채운 GitHub 글쓰기 화면을 브라우저로 엽니다. "
                                  "올리기 전에 내용을 확인할 수 있고, 앱이 직접 보내는 것은 없습니다.")
        self.btn_issue.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(issue_url())))
        tools.addWidget(self.btn_folder)
        tools.addWidget(self.btn_issue)
        tools.addStretch(1)
        v.addLayout(tools)
        tabs = QTabWidget()
        tabs.addTab(_notice_browser(notice.TERMS_HTML), "이용 안내")
        tabs.addTab(_notice_browser(notice.PRIVACY_HTML), "개인정보")
        tabs.addTab(_notice_browser(notice.WEB_DATA_HTML), "넥슨 홈페이지 데이터")
        tabs.addTab(_notice_browser(notice.RANK_COLLECT_HTML), "랭킹 수집")
        tabs.addTab(_notice_browser(notice.TRAY_HTML), "트레이·자동 실행")
        # "오픈소스 라이선스" 였다 — [연결 점검](96 W3) 탭이 늘어 FHD 175% 에서 탭 줄이 49px 넘쳐 ◀ ▶ 가 생겼다(test_window_size)
        tabs.addTab(_notice_browser(notice.licenses_html()), "라이선스")
        tabs.setTabToolTip(tabs.count() - 1, "오픈소스 라이선스")
        tabs.addTab(self._build_storage_tab(), "저장 공간")
        tabs.addTab(self._build_check_tab(), "연결 점검")
        v.addWidget(tabs, 1)
        # 토글 묶음은 세로 스크롤 안에(122 ③) — 같은 OVR 줄이 열리며 FHD 175% 에서 창이 화면보다 53px 커졌다(test_window_size).
        # 넉넉한 화면에서는 묶음이 다 보이는 높이(sizeHint)를 받는다
        settings = QWidget()
        sv = QVBoxLayout(settings)
        sv.setContentsMargins(0, 0, 0, 0)
        self.chk_web = QCheckBox(notice.WEB_DATA_CHECK)
        self.chk_web.setChecked(config.WEB_DATA)
        self.chk_web.toggled.connect(self._on_web_toggled)
        sv.addWidget(self.chk_web)
        # 랭킹 수집 — 웹 데이터가 꺼져 있으면 잠긴다. 켜짐은 .env 와 rank.db 사본 둘 다 봐야 한다(D6 로 꺼졌을 수 있다)
        try:
            st = rankcollect.read_status()
        except Exception:
            st = {}
        rank_row = QHBoxLayout()
        self.chk_rank = QCheckBox(notice.RANK_COLLECT_CHECK)
        self.chk_rank.setChecked(config.WEB_DATA and config.RANK_COLLECT and st.get("enabled") != "0")
        self.chk_rank.setEnabled(config.WEB_DATA)
        self.chk_rank.toggled.connect(self._on_rank_toggled)
        rank_row.addWidget(self.chk_rank)
        rank_row.addStretch(1)
        sv.addLayout(rank_row)
        self.lb_rank = QLabel(rank_status_text(st))
        self.lb_rank.setWordWrap(True)
        self.lb_rank.setStyleSheet(f"color: {T.TEXT_DIM};")
        sv.addWidget(self.lb_rank)
        # 구단주 분포(49단계 ③) — 랭킹 수집 아래. 전제가 꺼져 있으면 비활성 + 이유 한 줄. 상태는 창을 열 때(그리고 토글 뒤) 읽는다
        self.chk_owner = QCheckBox(notice.OWNER_DIST_CHECK)
        self.chk_owner.toggled.connect(self._on_owner_toggled)
        sv.addWidget(self.chk_owner)
        self.lb_owner = QLabel("")
        self.lb_owner.setTextFormat(Qt.TextFormat.PlainText)
        self.lb_owner.setWordWrap(True)
        self.lb_owner.setStyleSheet(f"color: {T.TEXT_DIM};")
        sv.addWidget(self.lb_owner)
        # 같은 OVR 비교 자료(122 U5) — 구단주 분포와 같은 꼴. 안내 번호가 닫혀 있는 동안(조각 ①②)은 줄째 숨긴다
        self.chk_squad = QCheckBox(notice.SQUAD_CMP_CHECK)
        self.chk_squad.toggled.connect(self._on_squad_toggled)
        sv.addWidget(self.chk_squad)
        self.lb_squad = QLabel("")
        self.lb_squad.setTextFormat(Qt.TextFormat.PlainText)
        self.lb_squad.setWordWrap(True)
        self.lb_squad.setStyleSheet(f"color: {T.TEXT_DIM};")
        sv.addWidget(self.lb_squad)
        self._refresh_owner_row()   # 같은 OVR 줄까지
        # 카드 정보 자동 채우기(51단계 U5) — 랭킹 수집과 무관 · 웹 데이터가 꺼졌으면 회색 · 안내 12 전이면 누를 때 묻는다
        self.chk_card = QCheckBox(notice.CARD_BACKFILL_CHECK)
        self.chk_card.toggled.connect(self._on_card_toggled)
        sv.addWidget(self.chk_card)
        self.lb_card = QLabel("")
        self.lb_card.setTextFormat(Qt.TextFormat.PlainText)
        self.lb_card.setWordWrap(True)
        self.lb_card.setStyleSheet(f"color: {T.TEXT_DIM};")
        sv.addWidget(self.lb_card)
        self._refresh_card_row()
        card_round = getattr(getattr(self.parent(), "_card_sched", None), "finished", None)
        if card_round is not None:   # 창을 열어 둔 동안 바퀴가 끝나면 줄을 다시 — 닫을 때 끊는다(예약은 셸 수명)
            card_round.connect(self._on_card_round)
            self.finished.connect(lambda _r: self._drop_card_round(card_round))
        # 자동 실행(D2) — 앱 토글 하나. exe 에서만(소스 실행은 python.exe 를 등록하게 된다)
        self.chk_auto = QCheckBox(notice.AUTOSTART_CHECK)
        avail = autostart.available()
        try:
            self.chk_auto.setChecked(avail and autostart.is_enabled())
        except OSError:
            pass
        self.chk_auto.setEnabled(avail)
        if not avail:
            self.chk_auto.setToolTip("설치판·포터블 실행 파일에서만 켤 수 있습니다")
        self.chk_auto.toggled.connect(self._on_auto_toggled)
        sv.addWidget(self.chk_auto)
        self.lb_msg = QLabel("")
        self.lb_msg.setWordWrap(True)
        self.lb_msg.setStyleSheet(f"color: {T.TEXT_DIM};")
        sv.addWidget(self.lb_msg)
        if config.DEMO:
            # 둘러보기(96 O2) — 켜는 길은 숨긴다(눌러도 config._save_env 가 막지만 누를 것을 보이지 않는다) · 오류 알리기·연결 점검도
            for wd in (self.chk_web, self.chk_rank, self.lb_rank, self.chk_owner, self.lb_owner, self.chk_squad,
                       self.lb_squad, self.chk_card, self.lb_card, self.chk_auto, self.btn_issue):
                wd.setVisible(False)
            self.btn_check.setEnabled(False)
            self.btn_check.setToolTip("둘러보기에서는 넥슨에 묻지 않습니다")
            self.lb_msg.setText("둘러보기 화면입니다. 설정은 바꿀 수 없습니다.")
        v.addWidget(VScrollArea(settings))
        row = QHBoxLayout()
        row.addStretch(1)
        btn = QPushButton("닫기")
        btn.clicked.connect(self.accept)
        row.addWidget(btn)
        v.addLayout(row)
        # 폭은 탭 줄이 원하는 만큼 — 고정 620 이던 때 탭 6개(합 837)가 안 들어가 ◀ ▶ 로 넘겨야 했고
        # 마지막 탭은 아예 안 보였다(2026-10-05). 화면보다 넓으면 fit_to_screen 이 줄인다.
        # 높이 780 — 600 이던 때 [저장 공간] 표(여섯 줄)가 아래 토글 묶음에 밀려 두 줄만 보였다(57 ③ 실화면). 작은 화면은
        # fit_to_screen 이 줄이고 그 탭의 세로 스크롤이 받는다
        m = v.contentsMargins()
        fit_to_screen(self, max(620, tabs.tabBar().sizeHint().width() + m.left() + m.right()), 780)

    def _sched(self):
        return getattr(self.parent(), "_rank_sched", None)

    @staticmethod
    def _owner_block_reason(version: int = config.OWNER_DIST_NOTICE_VERSION) -> str:
        """구단주 분포·같은 OVR 토글을 못 켜는 이유 — 켤 수 있으면 "". version = 그 토글의 안내 번호."""
        if config.notice_needed() or config.NOTICE_ACCEPTED < version:
            return "바뀐 이용 안내에 동의하면 켤 수 있습니다"
        if not (config.WEB_DATA and config.RANK_COLLECT):
            return "랭킹 수집을 켜야 켤 수 있습니다"
        if not config.API_KEY:
            return "API 키가 없습니다"
        return ""

    def _refresh_owner_row(self) -> None:
        why = self._owner_block_reason()
        self.chk_owner.blockSignals(True)
        self.chk_owner.setChecked(not why and bool(config.OWNER_DIST_ON))
        self.chk_owner.blockSignals(False)
        self.chk_owner.setEnabled(not why)
        try:
            conn = store.open_db(config.DB_PATH)
            try:
                status = ownerdist.status_text(conn, datetime.now())
            finally:
                conn.close()
        except sqlite3.Error:
            status = ""
        self.lb_owner.setText(" · ".join(x for x in (why, status) if x))
        self._refresh_squad_row()   # 전제가 같다 — 한 줄이 바뀌는 자리에서 같이

    def _on_owner_toggled(self, on: bool) -> None:
        try:
            config.set_owner_dist(on)   # 켜기 = 서비스 단계 키라는 자가 신고(켠 시각부터 개발 키 오신고를 센다)
        except OSError as e:
            self.lb_msg.setText(f"저장하지 못했습니다: {e}")
            self._refresh_owner_row()
            return
        sched = getattr(self.parent(), "_owner_sched", None)
        if sched is not None:
            sched.sync(start=on)   # 켜면 받을 차례일 때 바로, 끄면 로더 멈춤 + 진행 바퀴만 off
        refresh = getattr(self.parent(), "refresh_owner_dist_views", None)
        if refresh is not None:
            refresh()   # 끄면 남긴 분포를 판정에 안 쓴다 · 켜면 남아 있던 분포를 다시 쓴다
        self.lb_msg.setText(
            "구단주 분포 받기를 켰습니다. 바퀴마다 내 API 키로 많은 요청을 보냅니다(서비스 단계 키)." if on else
            "구단주 분포 받기를 껐습니다. 받던 바퀴는 버리고, 받아 둔 분포는 남깁니다.")
        self._refresh_owner_row()

    def _refresh_squad_row(self) -> None:
        why = self._owner_block_reason(config.SQUAD_CMP_NOTICE_VERSION)
        self.chk_squad.blockSignals(True)
        self.chk_squad.setChecked(not why and bool(config.SQUAD_CMP_ON))
        self.chk_squad.blockSignals(False)
        self.chk_squad.setEnabled(not why)
        try:
            status = squadcmp.status_text(config.squads_db_path(), datetime.now())
        except sqlite3.Error:
            status = ""   # 잠김·깨짐 — 깨진 것은 예약이 지운다
        self.lb_squad.setText(". ".join(x for x in (why, status) if x))
        for wd in (self.chk_squad, self.lb_squad):
            wd.setVisible(config.squad_cmp_open() and not config.DEMO)

    def _on_squad_toggled(self, on: bool) -> None:
        try:
            config.set_squad_cmp(on)   # 켜기 = 서비스 단계 키라는 자가 신고(켠 시각부터 개발 키 판정을 센다)
        except OSError as e:
            self.lb_msg.setText(f"저장하지 못했습니다: {e}")
            self._refresh_squad_row()
            return
        sched = getattr(self.parent(), "_squad_sched", None)
        if sched is not None:
            sched.sync(start=on)   # 켜면 바로, 끄면 로더 멈춤 + 받은 선발을 지움
        cards = getattr(self.parent(), "_card_sched", None)
        if cards is not None:
            cards.sync()           # 카드 줄의 같은 OVR 몫도 — 켰으면 다음 틱부터(아직 받은 선발이 없다)
        self.lb_msg.setText(
            f"같은 OVR 비교 자료 받기를 켰습니다. 하루 최대 {config.SQUAD_CMP_DAILY_REQ:,}번 내 API 키로 묻습니다(서비스 단계 키)."
            if on else "같은 OVR 비교 자료 받기를 껐습니다. 받은 선발은 지웁니다.")   # 도는 로더가 멈춘 뒤라 아직일 수 있다
        self._refresh_squad_row()

    def _refresh_card_row(self) -> None:
        on = config.WEB_DATA and bool(config.CARD_BACKFILL_ON) and config.NOTICE_ACCEPTED >= config.CARD_BACKFILL_NOTICE_VERSION
        self.chk_card.blockSignals(True)
        self.chk_card.setChecked(on)
        self.chk_card.blockSignals(False)
        self.chk_card.setEnabled(config.WEB_DATA)
        why = "" if config.WEB_DATA else "넥슨 홈페이지 데이터를 켜야 켤 수 있습니다"
        if not why and config.CARD_BACKFILL_OFF:
            why = cardcollect.OFF_REASON_TEXT.get(config.CARD_BACKFILL_OFF, config.CARD_BACKFILL_OFF)
        status = ""
        if on or config.CARD_BACKFILL_OFF:
            # 예약이 들고 있는 마지막 바퀴 상태만 — 여기서 cardcollect.status 를 부르면 30일 수요를 화면 스레드에서 센다
            st = getattr(getattr(self.parent(), "_card_sched", None), "last", None)
            if st is not None:
                status = cardcollect.status_text(st)
            elif on:
                status = "카드 정보: 첫 바퀴가 끝나면 채운 장수가 보입니다"
        self.lb_card.setText(" · ".join(x for x in (why, status) if x))

    def _on_card_round(self, _res) -> None:
        self._refresh_card_row()

    def _drop_card_round(self, sig) -> None:
        try:
            sig.disconnect(self._on_card_round)
        except (TypeError, RuntimeError):
            pass

    def _on_card_toggled(self, on: bool) -> None:
        if on and config.NOTICE_ACCEPTED < config.CARD_BACKFILL_NOTICE_VERSION:
            # 수집을 끈 8~11 동의자는 다시 묻는 창을 못 받는다(notice_update_pending) — 회색이면 영영 못 켠다(5판 2회차 A[상]1)
            ask = getattr(self.parent(), "ask_notice_update", None)
            if ask is not None:
                ask(parent=self)
            else:
                NoticeDialog(self, reask=True).exec()
            config.read_env_switches()
            if config.NOTICE_ACCEPTED < config.CARD_BACKFILL_NOTICE_VERSION or not config.WEB_DATA:
                self.lb_msg.setText("이용 안내에 동의하지 않았거나 홈페이지 데이터를 꺼 카드 정보 자동 채우기를 켜지 않았습니다.")
                for chk, val in ((self.chk_web, config.WEB_DATA), (self.chk_rank, config.WEB_DATA and config.RANK_COLLECT)):
                    chk.blockSignals(True)   # 그 창에서 웹 데이터를 껐으면 수집도 꺼졌다 — 체크를 맞춘다(토글 처리는 창이 이미 했다)
                    chk.setChecked(val)
                    chk.blockSignals(False)
                self.chk_rank.setEnabled(config.WEB_DATA)
                self._refresh_card_row()
                self._refresh_owner_row()
                return
        try:
            config.set_card_backfill(on)   # 켜기 = 지금 시각(막힘이 이어진 날은 이 뒤만 센다)
        except OSError as e:
            self.lb_msg.setText(f"저장하지 못했습니다: {e}")
            self._refresh_card_row()
            return
        sched = getattr(self.parent(), "_card_sched", None)
        if sched is not None:
            sched.sync(start=on)   # 켜면 바로 한 바퀴, 끄면 로더 멈춤(받아 둔 카드 정보는 남긴다)
        self.lb_msg.setText(
            f"카드 정보 자동 채우기를 켰습니다. 하루 최대 {config.CARD_BACKFILL_DAILY_REQ}번, 10분마다 조금씩 읽습니다." if on else
            "카드 정보 자동 채우기를 껐습니다. 받아 둔 카드 정보는 남깁니다.")
        self._refresh_card_row()

    def _sync_pick(self) -> None:
        """수집이 꺼졌으면 랭커 픽 데이터를 지운다(E12) — 메인 창의 한 함수로(로더를 먼저 멈춘다)."""
        sync = getattr(self.parent(), "sync_ranker_pick_data", None)
        if sync is not None:
            sync()

    def _on_web_toggled(self, on: bool) -> None:
        try:
            config.set_web_data(on)   # 끄면 수집도 끈다(.env)
        except OSError as e:
            self.lb_msg.setText(f"저장하지 못했습니다: {e}")
            return
        if not on:
            sched = self._sched()
            if sched is not None:
                sched.stop()  # 도는 회차가 남은 쪽을 '꺼짐' 오류로 세지 않게
            self.chk_rank.blockSignals(True)
            self.chk_rank.setChecked(False)
            self.chk_rank.blockSignals(False)
            self._sync_pick()
        self.chk_rank.setEnabled(on)
        self.lb_msg.setText("켰습니다. 다음 조회부터 반영됩니다." if on else
                            "껐습니다. 다음 조회부터 넥슨 홈페이지를 읽지 않습니다.")
        self._refresh_owner_row()
        self._refresh_card_row()   # 끄면 카드 정보 자동 채우기도 꺼졌다(set_web_data) — 예약은 _sync_pick 이 멈췄다
        start = getattr(self.parent(), "start_visible_api_loader", None)
        if on and start is not None:
            start()   # 121 — 뒤에 열려 있는 [스펙업 순서] 가 바로 받는다(끄면 로더가 요청 사이에서 스스로 멈춘다)

    def _on_rank_toggled(self, on: bool) -> None:
        try:
            config.set_rank_collect(on)   # .env 만 — 켜짐 사본(rank.db)은 작업 스레드가(4회차 A: 여기서 쓰면 15초 굳었다)
        except OSError as e:
            self.lb_msg.setText(f"저장하지 못했습니다: {e}")
            return
        sched = self._sched()
        if sched is not None and not on:
            sched.stop()      # 끄기는 수집이 먼저 .env 를 다시 읽으므로 사본 없이도 막힌다
        maintain = getattr(self.parent(), "_maintain_rank", None)
        if maintain is not None:
            maintain(enabled=(on, "" if on else "user"))   # 사본 → 정리(끄면 사람별 지우기) → 예약 다시 보기
        else:
            try:
                rankcollect.sync_enabled_copy(on, "" if on else "user")   # 메인 창 없이 연 창(테스트)
            except sqlite3.Error:
                pass
        if not on:
            self._sync_pick()
        msg = ("랭킹 수집을 켰습니다. 하루 한 번, 정각 뒤 몇십 분 사이에 읽습니다." if on else "랭킹 수집을 껐습니다.")
        if on and config.notice_update_pending():
            msg = self._ask_notice_after_collect_on(maintain) or msg
        self.lb_msg.setText(msg)
        self._refresh_owner_row()

    def _ask_notice_after_collect_on(self, maintain) -> str | None:
        """수집을 켠 6 동의자에게 안내 7 을 묻는다(32단계 U6) — 토글 처리를 다 한 뒤 맨 끝에서. 거절해도 수집은 켜진 채
        특성만 막힌다. 그 창에서 웹 데이터를 끄면 set_web_data 가 수집까지 끈다 → 디스크에서 다시 읽어 체크·정리를 맞춘다.
        → 메시지를 바꿔야 하면 그 글."""
        ask = getattr(self.parent(), "ask_notice_update", None)
        if ask is None:
            return None
        ask(parent=self)
        web, rank = config.read_env_switches()
        if rank:
            return None
        for chk, val in ((self.chk_web, web), (self.chk_rank, False)):
            chk.blockSignals(True)   # 안 감싸면 _on_rank_toggled(False)가 중첩된다
            chk.setChecked(val)
            chk.blockSignals(False)
        self.chk_rank.setEnabled(web)
        sched = self._sched()
        if sched is not None:
            sched.stop()
        if maintain is not None:
            maintain(enabled=(False, "user"))
        return "안내에서 홈페이지 데이터를 꺼 랭킹 수집도 같이 꺼졌습니다."

    def _on_auto_toggled(self, on: bool) -> None:
        try:
            autostart.set_enabled(on)
        except OSError as e:
            self.chk_auto.blockSignals(True)
            self.chk_auto.setChecked(not on)
            self.chk_auto.blockSignals(False)
            self.lb_msg.setText(f"자동 실행을 바꾸지 못했습니다: {e}")
            return
        self.lb_msg.setText("윈도우를 켜면 트레이로 조용히 시작합니다. 창을 닫아도(X) 트레이에 남습니다." if on else
                            "자동 실행을 껐습니다.")

    # ── 연결 점검(96 W3) ─────────────────────────────────────────────
    CHECK_STATUS = {check_api.OK: ("정상", "GOOD"), check_api.WARN: ("확인 필요", "WARN"),
                    check_api.FAIL: ("실패", "BAD"), check_api.SKIP: ("건너뜀", "TEXT_DIM")}

    def _build_check_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        intro = QLabel("넥슨에 닿는지 차례대로 확인합니다. 아무것도 저장하지 않습니다.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel("닉네임"))
        win = self.parent()
        self.ed_check_nick = QLineEdit(getattr(win, "_nick", "") or "")
        self.ed_check_nick.setPlaceholderText("비우면 키만 확인합니다")
        self.ed_check_nick.returnPressed.connect(self._on_check_start)
        row.addWidget(self.ed_check_nick, 1)
        self.btn_check = QPushButton("점검 시작")
        self.btn_check.clicked.connect(self._on_check_start)
        self.btn_check.setEnabled(hasattr(win, "start_connection_check"))
        row.addWidget(self.btn_check)
        v.addLayout(row)
        self.tbl_check = MainWindow._make_table(["점검", "결과", "내용"])
        self.tbl_check.setSortingEnabled(False)   # 점검 차례 그대로 — 줄을 채우는 중 정렬하면 칸이 엉뚱한 줄로 간다(PyQt 1)
        v.addWidget(self.tbl_check, 1)
        self.lb_check = QLabel("")
        self.lb_check.setWordWrap(True)
        v.addWidget(self.lb_check)
        self._check_conn = None
        self.finished.connect(lambda _r: self._drop_check())
        # 표 최소 높이가 정보 창 최소 높이를 밀어 FHD 175% 에서 창이 화면보다 컸다(652 > 617 · test_window_size) — 저장 공간 탭과 같이
        return VScrollArea(w)

    def _on_check_start(self) -> None:
        start = getattr(self.parent(), "start_connection_check", None)
        if start is None or not self.btn_check.isEnabled():
            return
        got = start(self.ed_check_nick.text())
        if isinstance(got, str):
            self.lb_check.setText(got)
            return
        self._drop_check()
        self.tbl_check.setRowCount(0)
        self.lb_check.setText("점검하는 중입니다.")
        self.btn_check.setEnabled(False)
        got.row.connect(self._on_check_row)
        got.finished.connect(self._on_check_done)
        self._check_conn = got
        got.start()
        if got.blocked:   # 걸쇠가 start 를 막았다(지우는 사이 눌림) — 신호가 안 온다
            self._on_check_done()
            self.lb_check.setText(CLEARING_WAIT_MSG)

    def _on_check_row(self, name: str, status: str, text: str) -> None:
        label, color = self.CHECK_STATUS.get(status, (status, "TEXT"))
        r = self.tbl_check.rowCount()
        self.tbl_check.insertRow(r)
        for c, val in enumerate((name, label, text)):
            item = SortableItem(val, r)   # 정렬 키는 점검 차례
            if c == 1:
                item.setForeground(QColor(getattr(T, color)))
            self.tbl_check.setItem(r, c, item)
        self.tbl_check.refit()

    def _on_check_done(self) -> None:
        self.btn_check.setEnabled(True)
        bad = sum(1 for r in range(self.tbl_check.rowCount())
                  if (it := self.tbl_check.item(r, 1)) is not None and it.text() == self.CHECK_STATUS[check_api.FAIL][0])
        self.lb_check.setText("점검을 마쳤습니다." if not bad else f"점검을 마쳤습니다. 실패한 항목이 {bad}개 있습니다.")
        self._drop_check()

    def _drop_check(self) -> None:
        """창을 닫거나 다시 누를 때 — 점검 스레드는 창 수명이라 계속 돌고, 이 탭만 끊는다."""
        w, self._check_conn = self._check_conn, None
        if w is not None:
            self._drop_signal(w.row, self._on_check_row)
            self._drop_signal(w.finished, self._on_check_done)

    # ── 저장 공간(57 K9) ─────────────────────────────────────────────
    # (종류, 이름, 무엇 · 지우면) — 크기는 작업 스레드가 재서 채운다. rank 는 [수집 기록 지우기] 핸들러째(_on_clear_rank)
    STORAGE_ROWS = (
        ("rank", "랭킹 수집 기록", "다른 구단주 1만 명분과 집계 · 구단주 분포 요약 · 검색한 구단주의 ELO 기록. 랭킹 수집이 꺼집니다"),
        ("cards", "카드 정보", "카드 정보 자동 채우기가 읽은 키·체형·자리별 능력치·팀컬러·날짜별 시세. 토글이 켜져 있으면 다시 채웁니다"),
        ("images", "그림 캐시", "선수 얼굴·등급과 시즌 배지·엠블럼·국기·특성 아이콘. 화면을 열 때 다시 받습니다"),
        ("details", "경기 상세 캐시", "넥슨에서 받아 아직 기록에 넣지 않은 경기 상세. 한도에 걸려 못 넣은 경기는 처음부터 다시 받습니다"),
        ("dist", "구단주 분포 · 랭커 픽", "구단주 분포 요약 · 랭커 픽 경기 · 포지션 특성. 토글이 켜져 있어도 다음 바퀴까지 칩·문장이 비어 있습니다"),
        ("squads", "같은 OVR 비교 자료", "1만 위 안 구단주의 마지막 경기 선발. 토글이 켜져 있으면 다시 받습니다"),
        ("all", "내 기록 전부", "위 전부 + 경기 기록·검색 칩·팀컬러·ELO·거래·예측. 백업해 두지 않았다면 되돌릴 수 없습니다"),
    )
    STORAGE_KEEPS = ("지워지지 않는 것: API 키 ·오류 기록(crash.log) · 창 설정(settings.ini) · 하루 요청 계수 · 시즌표 · 팀컬러 효과표 · "
                     "[백업]으로 만든 파일(고른 폴더에 있어 앱이 지우지 못합니다). "
                     "랭킹 수집 기록·카드 정보·구단주 분포를 지워도 fifa.db 파일 크기는 바로 줄지 않습니다(내 기록 전부는 줄어듭니다).")
    BACKUP_NOTE = ("내 기록(경기·메모·표시·ELO·거래 등 fifa.db 전체)과 설정(settings.ini)을 zip 파일 하나로 저장하거나 되돌립니다. "
                   "API 키와 다른 구단주 1만 명분 순위 기록(rank.db)은 담지 않습니다. 백업 파일에는 경기 상대 닉네임과 검색한 구단주의 ELO 기록, "
                   "구단주 분포 요약, 랭커 픽 경기가 들어 있습니다.")

    def _build_storage_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        grid = QGridLayout()
        self._storage_size: dict[str, QLabel] = {}
        self._storage_btn: dict[str, QPushButton] = {}
        win = self.parent()
        for r, (kind, name, what) in enumerate(self.STORAGE_ROWS):
            lb = QLabel(f"<b>{html.escape(name)}</b><br><span style='color:{T.TEXT_DIM}'>{html.escape(what)}</span>")
            lb.setWordWrap(True)
            grid.addWidget(lb, r, 0)
            size = QLabel("…")
            size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(size, r, 1)
            btn = QPushButton("지우기")
            btn.clicked.connect(lambda _=False, k=kind: self._on_clear_kind(k))
            # 창 없이 연 창(테스트)·창이 지우기를 못 하는 종류 — 수집 기록만 예전처럼 직접
            btn.setEnabled(kind == "rank" or hasattr(win, "clear_storage"))
            grid.addWidget(btn, r, 2)
            self._storage_size[kind], self._storage_btn[kind] = size, btn
            if kind == "squads" and not config.squad_cmp_open():   # 아직 안 열린 기능(122 조각 ①②) — 줄째 숨긴다
                for wd in (lb, size, btn):
                    wd.setVisible(False)
        grid.setColumnStretch(0, 1)
        v.addLayout(grid)
        self.lb_backup_note = QLabel(f"<b>내 기록 백업·복원</b><br><span style='color:{T.TEXT_DIM}'>{html.escape(self.BACKUP_NOTE)}</span>")
        self.lb_backup_note.setWordWrap(True)
        v.addWidget(self.lb_backup_note)
        brow = QHBoxLayout()
        self.btn_backup = QPushButton("백업")
        self.btn_backup.clicked.connect(self._on_backup)
        self.btn_restore = QPushButton("복원")
        self.btn_restore.clicked.connect(self._on_restore)
        for b in (self.btn_backup, self.btn_restore):
            b.setEnabled(hasattr(win, "start_backup"))   # 창 없이 연 창(테스트)에서는 못 한다
            brow.addWidget(b)
        brow.addStretch(1)
        v.addLayout(brow)
        self.btn_clear_rank = self._storage_btn["rank"]   # 옛 이름 — [수집 기록 지우기]는 여기로 옮겨 왔다(테스트·안내가 가리킨다)
        self.lb_storage = QLabel("")
        self.lb_storage.setWordWrap(True)
        v.addWidget(self.lb_storage)
        keep = QLabel(self.STORAGE_KEEPS)
        keep.setWordWrap(True)
        keep.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(keep)
        v.addStretch(1)
        self._storage_sizes = None
        for sig, slot in ((getattr(win, "storage_measured", None), self._on_storage_sizes),
                          (getattr(win, "storage_cleared", None), self._on_storage_cleared),
                          (getattr(win, "backup_finished", None), self._on_backup_finished),
                          (getattr(win, "restore_inspected", None), self._on_restore_inspected)):
            if sig is not None:   # 창을 열어 둔 동안만 — 닫을 때 끊는다(작업 스레드는 창 수명)
                sig.connect(slot)
                self.finished.connect(lambda _r, s=sig, f=slot: self._drop_signal(s, f))
        if getattr(win, "discard_restore", None) is not None:   # 확인 전에 창을 닫으면 풀어 둔 백업 사본을 지운다(복원이 시작됐으면 이미 비어 있다)
            self.finished.connect(lambda _r: win.discard_restore())
        if getattr(win, "clearing", None) is not None and win.clearing():
            self._set_storage_busy(True)
            self.lb_storage.setText("지우는 중…")
        self._measure_storage()
        # 여섯 줄 표가 정보 창 최소 높이를 밀어 FHD 150% 에서 창이 화면보다 컸다(774 > 720 · CI test_window_size) — 세로 스크롤 안에
        return VScrollArea(w)

    @staticmethod
    def _drop_signal(sig, slot) -> None:
        try:
            sig.disconnect(slot)
        except (TypeError, RuntimeError):
            pass

    def _measure_storage(self) -> None:
        measure = getattr(self.parent(), "measure_storage", None)
        if measure is not None:
            measure()

    def _on_storage_sizes(self, sizes) -> None:
        self._storage_sizes = sizes
        for kind, lb in self._storage_size.items():
            b = sizes.bytes.get(kind)
            lb.setText("?" if b is None else _size_text(b))

    def _set_storage_busy(self, busy: bool) -> None:
        win = self.parent()
        for kind, btn in self._storage_btn.items():
            btn.setEnabled(not busy and (kind == "rank" or hasattr(win, "clear_storage")))
        for btn in (self.btn_backup, self.btn_restore):   # 지우기·백업·복원은 한 번에 하나
            btn.setEnabled(not busy and hasattr(win, "start_backup"))

    # ── 내 기록 백업·복원(109 G1 · J9) ──
    BACKUP_TEXT = {"nospace": "빈 공간이 모자라 만들지 못했습니다(약 {need} 필요). 다른 드라이브를 고르거나 공간을 비운 뒤 다시 눌러 주세요.",
                   "cancelled": "백업을 멈췄습니다. 반쯤 만든 파일은 지웠습니다.",
                   "error": "백업을 만들지 못했습니다. 반쯤 만든 파일은 지웠습니다. 저장할 폴더에 쓸 수 있는지 확인해 주세요."}
    RESTORE_TEXT = {"busy": "도는 작업이 멈추지 않았거나 다른 창(실행본)이 파일을 쓰고 있어 복원하지 못했습니다. 지금 기록은 그대로입니다. 다른 창을 닫고 다시 눌러 주세요.",
                    "cancelled": "복원을 멈췄습니다. 지금 기록은 그대로입니다.",
                    "error": "복원하지 못했습니다. 지금 기록은 그대로입니다(디스크 등)."}

    def _on_backup(self) -> None:
        path = choose_backup_save(self, backup_default_name())
        if not path:
            return
        self._set_storage_busy(True)
        self.lb_storage.setText("백업을 만드는 중입니다. 기록이 크면 몇 분 걸립니다(창을 닫아도 이어서 만듭니다).")
        why = self.parent().start_backup(path)
        if why:
            self._set_storage_busy(False)
            self.lb_storage.setText(why)

    def _on_backup_finished(self, res) -> None:
        self._set_storage_busy(False)
        if res.state == "ok":
            self.lb_storage.setText(f"백업을 만들었습니다. 파일 크기 {_size_text(res.zip_bytes)}(기록 {_size_text(res.db_bytes)}를 압축). "
                                    "이 파일은 앱이 지우지 못하니 필요 없으면 직접 지워 주세요.")
        else:
            self.lb_storage.setText(self.BACKUP_TEXT.get(res.state, res.state).format(need=_size_text(res.need)))

    def _on_restore(self) -> None:
        path = choose_backup_open(self)
        if not path:
            return
        self._set_storage_busy(True)
        self.lb_storage.setText("백업 파일을 확인하는 중입니다. 기록이 크면 몇 분 걸립니다.")
        why = self.parent().inspect_backup(path)
        if why:
            self._set_storage_busy(False)
            self.lb_storage.setText(why)

    def _on_restore_inspected(self, info) -> None:
        win = self.parent()
        self._set_storage_busy(False)
        if info.state != "ok":
            text = info.reason or "백업 파일을 확인하지 못했습니다."
            if info.state == "nospace":
                text = f"빈 공간이 모자라 복원하지 못했습니다(약 {_size_text(info.need)} 필요). 공간을 비운 뒤 다시 눌러 주세요."
            self.lb_storage.setText(text + (" 지금 기록은 그대로입니다." if info.state != "cancelled" else ""))
            return
        go, pre = self._ask_restore(info)
        if not go:
            win.discard_restore()
            self.lb_storage.setText("복원하지 않았습니다. 지금 기록은 그대로입니다.")
            return
        pre_path = None
        if pre:
            pre_path = choose_backup_save(self, backup_default_name("복원전"))
            if not pre_path:   # 복원 전 백업을 고르지 않았다 — 체크를 켜 놓고 백업 없이 지우지 않는다
                win.discard_restore()
                self.lb_storage.setText("복원 전 백업 위치를 고르지 않아 복원하지 않았습니다. 지금 기록은 그대로입니다.")
                return
        self._set_storage_busy(True)
        self.lb_storage.setText("복원하는 중입니다. 도는 작업을 멈춘 뒤 바꿉니다(창을 닫아도 이어서 합니다).")
        why = win.start_restore(pre_path)
        if why:
            win.discard_restore()
            self._set_storage_busy(False)
            self.lb_storage.setText(why)

    def _ask_restore(self, info) -> tuple[bool, bool]:
        """복원 확인 창 → (복원할까, 복원 전에 지금 기록을 백업할까). 테스트는 이 함수를 바꿔 끼운다(offscreen 에서 모달이 안 닫힌다)."""
        dlg = RestoreConfirmDialog(info, self)
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        return ok, dlg.chk_pre.isChecked()

    def _ask_storage(self, kind: str) -> bool:
        """지우기 확인 — 내 기록 전부는 두 번(U6). 경기 상세 캐시는 아직 못 넣은 경기 수를 적는다."""
        name, what = next((n, w) for k, n, w in self.STORAGE_ROWS if k == kind)
        text = f"{name} 을(를) 지웁니다.\n{what}"
        pend = getattr(self._storage_sizes, "pending", 0)
        if kind == "details" and pend:
            text += f"\n\n아직 기록에 넣지 못한 경기 {pend:,}개도 사라집니다. 넥슨이 아직 주는 경기면 다음 검색 때 다시 받습니다."
        if QMessageBox.question(self, "저장 공간 지우기", text) != QMessageBox.StandardButton.Yes:
            return False
        if kind != "all":
            return True
        return QMessageBox.warning(
            self, "내 기록 전부 지우기",
            "정말 지울까요? 넥슨은 약 한 달치 경기만 다시 줍니다. 그보다 옛 경기는 영영 사라집니다.\n"
            "랭킹 수집도 꺼집니다.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def _on_clear_kind(self, kind: str) -> None:
        if kind == "rank":
            self._on_clear_rank()
            self._measure_storage()
            return
        if not self._ask_storage(kind):
            return
        if kind == "dist":
            self._clear_dist()
            self._measure_storage()
            return
        # 시작 전에 — 끝 신호(_on_storage_cleared)가 먼저 와도 결과 글을 덮지 않게
        self._set_storage_busy(True)
        self.lb_storage.setText("지우는 중입니다. 도는 작업을 멈춘 뒤 지웁니다(창을 닫아도 이어서 지웁니다).")
        why = self.parent().clear_storage(kind)
        if why:
            self._set_storage_busy(False)
            self.lb_storage.setText(why)

    def _clear_dist(self) -> None:
        """구단주 분포·랭커 픽 — 기존 지우기 그대로(로더가 돌면 그 끝에서)."""
        win = self.parent()
        sched = getattr(win, "_owner_sched", None)
        if sched is not None:
            sched.purge_all()
        else:
            try:
                ownerdist.purge(config.DB_PATH, everything=True, now=datetime.now())
            except sqlite3.Error:
                pass
        purge = getattr(win, "purge_ranker_pick_data", None)
        if purge is not None:
            purge(everything=True)
        refresh = getattr(win, "refresh_owner_dist_views", None)
        if refresh is not None:
            refresh()
        self.lb_storage.setText("구단주 분포·랭커 픽을 지웠습니다. 받는 중이던 것은 멈춘 뒤 지웁니다.")
        self._refresh_owner_row()

    CLEAR_TEXT = {"busy": "도는 작업이 멈추지 않았거나 다른 창(실행본)이 파일을 쓰고 있어 지우지 못했습니다. 다른 창을 닫고 다시 눌러 주세요.",
                  "cancelled": "앱을 닫느라 지우기를 멈췄습니다. 아무것도 바뀌지 않았습니다.",
                  "error": "지우다가 멈췄습니다(디스크 등). 다시 눌러 주세요."}

    def _on_restore_ended(self, res) -> None:
        self._set_storage_busy(False)
        if res.state == "ok":
            text = ("복원했습니다. 설정이 모두 적용되도록 프로그램을 닫고 다시 켜 주세요."
                    + (f" 복원 전 기록은 백업 파일({_size_text(res.pre_bytes)})로 저장했습니다." if res.pre_bytes else ""))
            if res.detail == "settings":
                text += " 설정 파일은 일부를 되돌리지 못했습니다."
        elif res.state == "prebackup":
            text = ("복원 전 백업을 만들지 못해 복원하지 않았습니다. 지금 기록은 그대로입니다. "
                    + self.BACKUP_TEXT.get(res.detail, "").format(need=_size_text(res.need)))
        else:
            text = self.RESTORE_TEXT.get(res.state, res.state)
        self.lb_storage.setText(text)
        self._measure_storage()

    def _on_storage_cleared(self, res) -> None:
        if res.kind == "restore":
            self._on_restore_ended(res)
            return
        self._set_storage_busy(False)
        if res.state == "ok":
            text = "지웠습니다." + (f" 다른 실행본이 열고 있는 {res.failed}개는 못 지웠습니다." if res.failed else "")
            if res.kind == "all":
                text += " 랭킹 수집도 꺼졌습니다."
                self.chk_rank.blockSignals(True)
                self.chk_rank.setChecked(False)
                self.chk_rank.blockSignals(False)
                self.lb_rank.setText(rank_status_text({}))
        else:
            text = self.CLEAR_TEXT.get(res.state, res.state)
            if res.kind == "all":   # 수집 기록은 시작할 때 먼저 지웠다(clear_storage)
                text += " 랭킹 수집 기록은 이미 지웠고 수집은 꺼졌습니다."
        self.lb_storage.setText(text)
        self._refresh_owner_row()
        self._refresh_card_row()
        self._measure_storage()

    def _ask_clear(self, keep_ouid: str | None) -> str | None:
        """→ "all" · "keep"(지금 계정 ELO 는 남김) · None(취소)."""
        box = QMessageBox(self)
        box.setWindowTitle("수집 기록 지우기")
        box.setText("랭킹 수집 기록(다른 구단주 1만 명분과 집계)·구단주 분포 요약과 검색한 구단주의 ELO 기록을 지웁니다.\n"
                    "랭킹 수집은 꺼집니다.")
        b_all = box.addButton("전부 지우기", QMessageBox.ButtonRole.DestructiveRole)
        b_keep = box.addButton("지금 계정 ELO 는 남기기", QMessageBox.ButtonRole.AcceptRole) if keep_ouid else None
        box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        hit = box.clickedButton()
        return "all" if hit is b_all else "keep" if (b_keep is not None and hit is b_keep) else None

    def _on_clear_rank(self) -> None:
        keep_ouid = getattr(self.parent(), "_ouid", None) or None
        choice = self._ask_clear(keep_ouid)
        if choice is None:
            return
        stop = getattr(self.parent(), "stop_predict_workers", None)
        if stop is not None:
            stop()      # 예측 작업자가 predictions 에 쓰는 중이면 지운 뒤에 한 줄이 되살아난다
        try:
            done, n = clear_rank_records(self._sched(), keep_ouid if choice == "keep" else None,
                                         getattr(self.parent(), "_owner_sched", None),
                                         getattr(self.parent(), "_squad_sched", None))
        except OSError as e:
            self.lb_msg.setText(f"설정을 저장하지 못해 지우지 않았습니다: {e}")
            return
        self._sync_pick()  # 수집이 꺼졌다 — 랭커 픽 경기·닉네임도 같이(E12)
        self.chk_rank.blockSignals(True)
        self.chk_rank.setChecked(False)
        self.chk_rank.blockSignals(False)
        self.lb_rank.setText(rank_status_text({}))
        elo = (f"ELO 기록 {n}줄을 지웠습니다." if n is not None
               else "ELO 기록은 지금 쓰는 중이라 다음에 켤 때 지웁니다.")
        self.lb_msg.setText(elo if done else
                            f"{elo} 랭킹 수집 기록은 다른 실행본이 열고 있어 다음에 켤 때 지웁니다.")
        self._refresh_owner_row()


def _size_text(n: int) -> str:
    """[저장 공간] 크기 칸 — 약 값이라 자리 하나만."""
    if n < 1024:
        return f"{n} B" if n else "0"
    for unit, div in (("GB", 2**30), ("MB", 2**20), ("KB", 2**10)):
        if n >= div:
            return f"{n / div:.1f} {unit}"
    return f"{n} B"


def rank_status_text(st: dict) -> str:
    """[정보] 창의 랭킹 수집 상태 한 줄(rankcollect.read_status)."""
    if not st or not st.get("snapshots"):
        parts = ["아직 수집한 기록이 없습니다."]
    else:
        parts = [f"마지막 수집 {int(st.get('last_rows') or 0):,}명 · 보관 {st['snapshots']}회"]
    if st.get("enabled") == "0" and st.get("off_reason") == "blocked":
        parts.append("넥슨이 요청을 계속 막아 스스로 껐습니다")
    try:
        fails = int(st.get("fail_count") or 0)
    except ValueError:
        fails = 0
    if fails:
        retry = stamp(st.get("retry_at"))
        parts.append(f"연속 실패 {fails}번 · 다음 시도 {retry} 이후")
    parts.append(basis_text(BASIS_FETCHED, (st or {}).get("last_taken_at")))   # 96 W1 — 맨 오른쪽
    lines = [html.escape(" · ".join(p for p in parts if p))]
    if game_paused():
        lines.append("게임이 켜져 있어 자동 수집을 쉬는 중입니다")
    # 2.3.1 N14 — 넥슨 데이터 기준 시각 · 빈 순위 · 멈춰 있음 · WAL 비우기 실패 · 쌓는 중
    if st.get("meta_ref"):
        gaps = st.get("meta_gaps")
        gap_text = f"빈 순위 {int(gaps or 0):,}"
        if gaps is not None and int(gaps) >= config.RANK_GAPS_WARN:
            gap_text = f"<span style='color:{T.WARN}'>{gap_text}</span>"
        lines.append(f"{gap_text} · {basis_text(BASIS_NEXON, st['meta_ref'])}")
    if st.get("same_since") and st.get("meta_ref"):
        lines.append(f"넥슨 데이터가 <b>{stamp(st['meta_ref'])} 기준</b>(마지막 수집)에서 멈춰 있습니다. "
                     f"{stamp(st['same_since'])} 부터 확인(점검 중일 수 있음)")
    try:
        ckpt = int(st.get("ckpt_fail") or 0)
    except ValueError:
        ckpt = 0
    if ckpt >= config.RANK_CKPT_WARN:
        lines.append(f"지운 기록의 파일 정리가 {ckpt}번 이어서 막혔습니다. 앱을 다시 켜면 다시 시도합니다")
    if st.get("snapshots"):
        if config.meta_person_allowed():
            lines.append(f"쌓는 중: 상위 20 연속 {int(st.get('n_runs') or 0):,}건 · 시즌 최고점 {int(st.get('n_peak') or 0):,}명"
                         f" · 첫 챔스 {int(st.get('n_first') or 0):,}건"
                         f" · 시즌 FC {int(st.get('n_fc') or 0):,}명 · 랭커 픽 날짜 {int(st.get('n_pick_days') or 0):,}일")
        else:
            lines.append(f"쌓는 중: 랭커 픽 날짜 {int(st.get('n_pick_days') or 0):,}일 · 상위 20 연속·시즌 최고점·첫 챔스·시즌 FC는 "
                         "새 안내 동의 뒤부터")
    return "<br>".join(lines)


def clear_rank_records(sched, keep_ouid: str | None, owner_sched=None, squad_sched=None) -> tuple[bool, int | None]:
    """수집 기록 지우기 — 수집을 끄고(.env 를 못 쓰면 OSError — 그러면 아무것도 안 지운다: 켜진 채 지우면 다음
    확인이 곧바로 다시 모은다) 멈춘 뒤 rank.db 를 지우고 fifa.db 의 ELO 기록·따라가기 목록을 지운다.
    구단주 분포·같은 OVR 로더도 rank.db 를 지우기 **전에** 멈춘다(명단을 읽는 동안 rank.db 를 연다 — halt_for_delete).
    → (rank.db 를 다 지웠나, ELO 줄 수 — 못 지웠으면 None: 표시를 남겨 다음에 켤 때 지운다)."""
    config.set_rank_collect(False)
    if sched is not None:
        sched.stop()      # 수집 스레드가 fifa.db 에도 쓴다(따라가기 — 계정마다 cancel 을 본다)
    if owner_sched is not None:
        owner_sched.halt_for_delete()
    if squad_sched is not None:
        squad_sched.halt_for_delete()
    done = rankcollect.delete_db()
    try:
        conn = store.open_db(config.DB_PATH)
        try:
            return done, store.clear_elo(conn, keep_ouid)
        finally:
            conn.close()
    except sqlite3.Error:
        store.mark_clear_elo(config.DB_PATH, keep_ouid)
        return done, None


_SHELL: tray.AppShell | None = None  # main 이 만든다 — 숨긴 창에서 난 오류는 모달 대신 트레이로


def _crash_modal(path) -> None:
    QMessageBox.warning(
        None, "예기치 못한 오류",
        "오류가 나서 기록을 남겼습니다. 앱은 계속 쓸 수 있지만, 화면이 이상하면 "
        "다시 켜 주세요.\n\n"
        f"오류 기록: {path}\n\n이 파일을 보내 주시면 원인을 찾을 수 있습니다. "
        "기록에 PC 의 폴더 경로(사용자 이름 포함)가 들어 있을 수 있으니, 보내기 전에 열어 확인하세요.")


def _notify_crash(path) -> None:
    """첫 오류 안내 — 창이 숨어 있거나 아직 없으면(트레이 상주) 게임 위에 모달을 띄우지 않는다:
    트레이 알림만 하고, 창을 열 때 안내한다(tray.AppShell.show_window)."""
    sh = _SHELL
    if sh is not None and not sh.window_visible():
        sh.crash_while_hidden(path)
        return
    _crash_modal(path)


def _setup_app(app: QApplication) -> None:
    """main()의 창 띄우기 전 준비 — 테스트가 같은 경로를 부를 수 있게 떼어 뒀다."""
    crashlog.install(config.DATA_DIR / "logs", config.APP_VERSION, notify=_notify_crash)
    T.apply(app)
    install_keyboard_aid(app)   # 96 K3 — Tab 포커스 테두리 · 목록 지금 줄 · 정하지 않은 창의 Enter
    icon_path = config.asset_path("app_icon.ico")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))


def _open_window(shell: tray.AppShell, show: bool = True, from_tray: bool = False):
    """안내 동의·키 → 창. 동의·키 창에서 취소하면 None. show=False 는 --tray(숨긴 채 — 미리 읽기도 안 한다).
    키 창에서 [키 없이 둘러보기] 를 고르면 데모 프로세스를 띄우고 셸을 끝낸다 → None(트레이 [열기] 로 뜬 키 창이면 예약 셋이 돌던 중이다)."""
    if config.DEMO:
        return _open_demo_window(shell)
    if intro_needed():
        IntroDialog().exec()   # 새 설치 첫 실행에만 · 안내 동의 **앞에** · 닫는 방법과 무관하게 본 것으로
        mark_intro_seen()
    fresh = config.notice_needed()   # 이번에 처음 동의 — 새로 깐 사람에게 "바뀐 점" 은 안 띄운다(84 H2)
    if fresh:
        if NoticeDialog().exec() != QDialog.DialogCode.Accepted:
            return None
    if not _key_gate(shell, from_tray):
        return None
    new_key = not config.API_KEY   # 다시 읽은 **뒤에** 계산한다(조용한 다시 읽기가 "ok" 면 평소 시작과 같다)
    if new_key:
        rc = ApiKeyDialog(allow_demo=True).exec()
        if rc == ApiKeyDialog.DEMO_RESULT:
            launch_demo()
            shell.quit_app()
            return None
        if rc != QDialog.DialogCode.Accepted:
            return None
    try:
        rankcollect.delete_pending()  # 지난번 [수집 기록 지우기]에서 다른 실행본이 열고 있어 못 지운 것
    except Exception:
        pass
    try:
        store.clear_elo_pending(config.DB_PATH)  # 같은 지우기에서 ELO 기록이 잠겨 못 지운 것
    except Exception:
        pass
    # 서버 모드는 이 자리(검색·랭커 픽·특성·랭커 기록이 같이 쓰는 self._api)만 — 키 확인·구단주 분포는 따로 만들어 늘 직접
    api = FCOnlineAPI(config.API_KEY, cache_dir=config.CACHE_DIR, server=bool(config.SERVER_URL),
                      server_url=config.SERVER_URL, install_id=config.install_id())
    win = MainWindow(api)
    shell.attach_window(win)
    if show:
        win.show_initial()  # 작은 화면이면 최대화로 — 띄운 뒤 실제 테두리로 한 번 더 확인
    win.start_update_check()
    shell.note_update_check()   # 트레이에서 곧 열어도 다시 묻지 않게(74 ①)
    win.start_cache_prune()
    win.start_grade_holo()
    # 랭커 픽 데이터 — 토글과 무관하게 켤 때(14일 · 범위 밖), 수집이 꺼져 있으면 전부(옛 버전으로 내려갔던 동안 남은 것까지)
    win.sync_ranker_pick_data()
    win.schedule_backfill(config.SQUAD_BACKFILL_DELAY_S if show else config.SQUAD_BACKFILL_TRAY_DELAY_S)
    if new_key:
        win.start_trades()  # 키를 막 넣었다 — 거래 기록(키 주인 것)을 받아 둔다(내 계정 힌트가 검색 직후 나오게)
    if show:
        # 창이 그려진 뒤 그 위에 — 다시 묻는 안내(옛 동의자만)를 닫은 다음에 "바뀐 점"(둘이 겹쳐 뜨지 않게 차례로)
        QTimer.singleShot(0, lambda: (win.ask_notice_update_once(), win.show_changes_once(fresh)))
        # OPEN_LAST_ACCOUNT 면 마지막 계정 · 아니면 검색창 그대로 + 미리 읽기(요청 0)
        win.open_startup()
    return win


def launch_demo() -> None:
    """키 창 [키 없이 둘러보기] — 같은 실행 파일을 --demo 로 따로 띄운다. env 에서 실제 키·스위치(config 의 *_VAR)를 뺀다."""
    strip = [v for k, v in vars(config).items() if k.endswith("_VAR") and isinstance(v, str)]
    demo.spawn(demo.launch_cmd(True), demo.child_env(strip))


def _open_demo_window(shell: tray.AppShell):
    """둘러보기 창 — 지어낸 자료를 데모 폴더 fifa.db 에 넣고 그 계정을 바로 연다. 안내·키·소개 창 · 업데이트 확인 · 캐시 정리 ·
    배지 바탕 받기 · 랭커 픽 정리 · 색인 백필 · 거래 · 미리 읽기는 안 한다(O2 진입점 표)."""
    import demodata
    data = demodata.generate()
    demodata.install(data, config.DB_PATH, config.CACHE_DIR)
    win = MainWindow(demodata.DemoAPI(data, cache_dir=config.CACHE_DIR))
    shell.attach_window(win)
    win.show_initial()
    win.open_last_account()   # DB 로 그린 뒤 새 경기 확인도 가짜 API 로(요청 0)
    return win


def main(argv: list[str] | None = None) -> int:
    global _SHELL
    argv = sys.argv if argv is None else argv
    # instance() — 테스트가 이미 만든 앱으로 main 을 부를 수 있게(둘째 QApplication 은 예외)
    app = QApplication.instance() or QApplication(argv)
    if tray.QUIT_ARG in argv[1:]:
        # 제거기 — 떠 있는 실행본만 끝내고 이 실행은 아무것도 띄우지 않는다(창·크래시 기록·한 번만 실행 주인도 안 됨).
        # 둘러보기(이름 끝 -demo)도 — 안 끝내면 설치 폴더의 파일을 쥐고 있다
        tray.request_quit(tray.instance_name(demo=False))
        tray.request_quit(tray.instance_name(demo=True))
        return 0
    if config.DEMO:
        return _demo_main(app)
    try:
        demo.sweep()   # 지난 둘러보기가 남긴 임시 폴더(강제 종료 · 열린 WAL)
    except Exception:
        pass
    _setup_app(app)
    tray_mode = autostart.TRAY_ARG in argv[1:]
    single = None
    if config.SINGLE_INSTANCE:
        single = tray.SingleInstance(tray.instance_name())
        if not single.claim():
            return 0  # 이미 떠 있다 — 그 창을 앞으로 불렀다
    try:
        config.migrate_key_to_cred()   # 109 J5 — 한 번만 떠 있을 실행본이 정해진 **뒤**(앞이면 두 번째 실행도 .env 를 다시 쓴다)
    except Exception:
        pass   # 옮기지 못하면 .env 그대로 — 키는 사라지지 않는다
    # 84 G3 — 창·예약보다 먼저 한 번 본다(켜자마자 도는 로더가 게임 중에 나가지 않게)
    watch = GameWatch(app)
    watch.start()
    # 트레이에서 [열기] 를 눌렀는데 창이 아직 없으면(--tray 로 동의 전에 켬) 그때 안내·키 창부터
    shell = tray.AppShell(app, open_window=lambda: _open_window(shell, from_tray=True),
                          sched=RankCollectScheduler(), single=single, owner_sched=OwnerDistScheduler(),
                          card_sched=CardBackfillScheduler(), squad_sched=SquadCmpScheduler(),
                          today_line=today_line)
    watch.changed.connect(lambda on: on_game_changed(shell, on))
    if tray_mode:
        # 부팅 때 자동 실행 — 창·막는 창·미리 읽기 없이 트레이만. 동의·키가 필요하면 창도 만들지 않는다
        # (창을 만들면 시즌표를 넥슨 웹에 요청한다) — 사용자가 트레이에서 열 때 안내·키 창.
        if not config.notice_needed() and config.API_KEY:
            _open_window(shell, show=False)
    elif _open_window(shell) is None:
        return 0
    _SHELL = shell  # 여기서부터 숨긴 창의 오류는 트레이로(동의를 거절하고 끝난 실행은 껍데기를 남기지 않는다)
    shell.crash_modal = _crash_modal
    try:
        autostart.repair()  # 등록된 exe 가 없어졌으면(폴더를 옮김) 지금 exe 로
    except Exception:
        pass
    shell.start(tray_mode=tray_mode)
    rc = app.exec()
    # 창은 이미 닫혔고 설정도 저장했다. 남은 1만 경기 기록(객체 수백만 개)을 파이썬이 종료하며 하나씩 훑느라
    # 프로세스가 1.7초 더 살아 있었다 — 얼려서 건너뛴다(메모리는 OS 가 회수, 0.05초. 2026-10-04 실측).
    # os._exit 와 달리 atexit·로그 비우기는 그대로 돈다.
    gc.freeze()
    return rc


def _demo_main(app: QApplication) -> int:
    """둘러보기 실행 — 트레이·예약 셋·자동 실행 손질 없음 · X 는 끝내기(트레이가 없으니 should_hide 가 거짓). 닫으면 데모 폴더를 지워 본다."""
    _setup_app(app)
    single = None
    if config.SINGLE_INSTANCE:
        single = tray.SingleInstance(tray.instance_name())   # 이름 끝 -demo — 보통 실행과 서로 막지 않는다
        if not single.claim():
            return 0
    shell = tray.AppShell(app, open_window=lambda: None, single=single, today_line=today_line)
    _open_window(shell)
    shell.crash_modal = _crash_modal
    try:
        return app.exec()
    finally:
        demo.cleanup()


if __name__ == "__main__":
    sys.exit(main())
