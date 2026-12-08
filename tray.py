"""트레이 상주(1.1.1) — 트레이 아이콘 · 종료 진입점 하나(`AppShell.quit_app`) · 한 번만 실행 · 숨긴 창 기록 내려놓기.

종료 진입점 표(ROADMAP 1.1.1 P1) — 모든 "종료"는 quit_app 하나를 거친다:

| 진입점 | 창 보임 | 창 숨김 |
|---|---|---|
| X — 숨김 조건(should_hide) | 숨김 | — |
| X — 그 밖(트레이 없음 포함) | quit_app() | — |
| 트레이 [종료] | quit_app() | quit_app() |
| 앱 안 [업데이트] | quit_app() | (숨긴 상태엔 버튼 없음) |
| 윈도우 종료·로그오프·설치기 | commitDataRequest → quit_app(fast=True) | 같음 |
| 제거기(`--quit` → 한 번만 실행 통로의 quit) | quit_requested → quit_app(fast=True) | 같음 |
| 처리 안 된 예외 | 기록 + 안내 창(app_main) | 기록만, 창을 열 때 안내(트레이 알림 없음) |

⚠ app.quit() 은 보이는 창의 closeEvent 를 한 번 더 부른다(PyQt 6.11 실측) → 창은 `_quitting` 이면 숨김·정리 없이 받기만.
정리는 closeEvent 가 아니라 quit_app 에서 한다 — 숨긴 상태로 끝낼 때도 돌게.


규칙·함정 (CLAUDE.md 파일 표에서 옮김 — 2026-10-07):
트레이 상주(1.1.1) — `AppShell`(트레이 · 수집 예약 · 6시간 업데이트 확인(트레이에서 열 때도 — 10분 간격 · 74) ·
숨긴 30분 뒤 내려놓기)과 **종료 진입점 하나 `quit_app(fast)`** (파일 머리말 표 — 새 종료 경로는 여기를 거친다).
창(`MainWindow`)은 정리를 `shutdown(fast)` 로 내주고, closeEvent 는 `_quitting` 이면 받기만(`app.quit()` 이 다시 부른다).
한 번만 실행(`SingleInstance`)은 **뮤텍스로 판정** — 윈도우에선 같은 이름 `QLocalServer` 의 두 번째 listen 도 성공한다(2026-10-04 실측).
파이프는 "창 앞으로"와 **종료 부탁(`--quit` — 제거기가 부른다. 제거기는 설치기와 달리 떠 있는 앱을 안 닫아 폴더가 통째로 남았다, 1.1.1 실측)**만.
`--quit` 은 떠 있는 게 없으면 아무것도 켜지 않는다(`.iss` `QuitArg` 와 같아야 — 테스트가 대조).
**트레이 풍선 알림은 없다**(2026-10-05 사용자 — exe 실측 중 뜬 알림을 보고 "알림 자체는 안 보내도록").
숨긴 중 생긴 일은 창을 열 때 — `test_no_tray_balloon_from_any_path` 가 `showMessage` 호출을 소스에서 막는다
"""
from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import autostart
import config

_MSG_SHOW, _MSG_OK, _MSG_QUITTING = b"show", "ok", "quitting"
_MSG_QUIT = b"quit"
# 떠 있는 실행본에 종료를 부탁한다 — 제거기(.iss InitializeUninstall)가 부른다. 제거기는 설치기와 달리
# 떠 있는 앱을 닫지 않아, 트레이에 남은 앱이 돌고 설치 폴더가 통째로 남았다(1.1.1 exe 실측).
QUIT_ARG = "--quit"


# ── 한 번만 실행 ──────────────────────────────────────────────────────
DEMO_SUFFIX = "-demo"   # 둘러보기(96 O2) — 보통 실행과 서로 막지 않게. 제거기의 --quit 은 두 이름 다 알린다(app_main.main)


def instance_name(user: str | None = None, exe: str | None = None, demo: bool | None = None) -> str:
    """윈도우 사용자 + 실행 파일 경로의 해시 — 네임드 파이프·뮤텍스는 PC 전체에 하나라 사용자를 넣는다.
    설치판·포터블·소스 실행은 경로가 달라 서로 막지 않는다(서로 다른 실행본은 collect_lock 이 지킨다).
    demo: None 이면 이 프로세스(config.DEMO). 파이프·뮤텍스가 같은 이름을 쓰니 창 부르기도 데모끼리만 닿는다."""
    user = user or os.environ.get("USERNAME") or os.environ.get("USER") or "?"
    if exe is None:
        exe = sys.executable if getattr(sys, "frozen", False) else f"{sys.executable}|{Path(__file__).resolve()}"
    h = hashlib.sha1(f"{user.lower()}|{str(exe).lower()}".encode("utf-8")).hexdigest()[:16]
    return f"FifaMatchTracker-{h}" + (DEMO_SUFFIX if (config.DEMO if demo is None else demo) else "")


def _win_mutex(name: str):
    """이름 있는 뮤텍스를 만든다 → (핸들, 이미 있었나). 윈도우가 아니면 (None, False).

    윈도우에선 같은 이름 QLocalServer 의 두 번째 listen 도 성공한다(2026-10-04 실측) — 그래서 '이미 떠 있나'는
    파이프가 아니라 뮤텍스로 판정한다. 핸들은 프로세스가 끝나면 OS 가 닫는다."""
    if sys.platform != "win32":
        return None, False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    h = k32.CreateMutexW(None, False, f"Local\\{name}")
    existed = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    if existed and h:
        k32.CloseHandle(h)
        h = None
    return h, existed


def _win_mutex_exists(name: str) -> bool:
    """만들지 않고 있는지만 — 종료 부탁 뒤 앞 실행본이 정말 끝났는지 볼 때."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    h = k32.OpenMutexW(0x00100000, False, f"Local\\{name}")  # SYNCHRONIZE
    if h:
        k32.CloseHandle(h)
        return True
    return False


def request_quit(name: str, wait_s: float | None = None, exists=_win_mutex_exists, send=None,
                 sleep=time.sleep, clock=time.monotonic) -> str:
    """떠 있는 실행본에 종료를 부탁하고 끝날 때까지 기다린다 → "none"(떠 있지 않음) · "done" · "timeout".
    떠 있지 않으면 아무것도 켜지 않는다 — --quit 실행이 앱을 새로 띄우면 제거기가 그걸 못 지운다."""
    wait_s = config.QUIT_REQUEST_WAIT_S if wait_s is None else wait_s
    if not exists(name):
        return "none"
    (send or _send_quit)(name)
    deadline = clock() + wait_s
    while exists(name):
        if clock() >= deadline:
            return "timeout"
        sleep(0.2)
    return "done"


def _send_quit(name: str) -> None:
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(1000):
        return
    sock.write(_MSG_QUIT + b"\n")
    sock.flush()
    sock.waitForReadyRead(2000)
    sock.disconnectFromServer()


def _allow_foreground() -> None:
    """두 번째 프로세스가 앞 실행본에게 '창을 앞으로 가져와도 된다'고 넘긴다(윈도우 포그라운드 제한)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
    except Exception:
        pass


def ping(name: str, timeout_ms: int = 2000) -> str | None:
    """떠 있는 실행본에 '창 앞으로' → "ok" · "quitting" · "busy"(답이 늦음) · None(연결 안 됨)."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(500):
        return None
    _allow_foreground()
    sock.write(_MSG_SHOW + b"\n")
    sock.flush()
    reply = ""
    if sock.waitForReadyRead(timeout_ms):
        reply = bytes(sock.readAll()).decode("utf-8", "replace").strip()
    sock.disconnectFromServer()
    return reply or "busy"


class SingleInstance(QObject):
    """한 번만 실행 — claim() 이 True 면 이 프로세스가 주인, False 면 앞 실행본을 앞으로 불렀으니 끝내면 된다."""

    activated = Signal()
    quit_requested = Signal()  # --quit(제거기) — AppShell 이 quit_app 으로 받는다

    def __init__(self, name: str, is_quitting: Callable[[], bool] = lambda: False,
                 mutex=_win_mutex, ping_fn=ping, sleep=time.sleep, clock=time.monotonic):
        super().__init__()
        self.name = name
        self.is_quitting = is_quitting
        self._mutex, self._ping, self._sleep, self._clock = mutex, ping_fn, sleep, clock
        self._handle = None
        self.server: QLocalServer | None = None

    def claim(self, wait_s: float | None = None) -> bool:
        """앞 실행본이 '끝나는 중'이거나 답이 늦으면(업데이트 직후 재실행 — 옛 프로세스가 정리 중) 그것이 끝날 때까지
        wait_s 까지 기다렸다 주인이 된다. 그래도 남아 있으면 끝낸다(둘이 같이 뜨는 것보다 낫다)."""
        wait_s = config.SINGLE_WAIT_OLD_S if wait_s is None else wait_s
        deadline = self._clock() + wait_s
        while True:
            handle, existed = self._mutex(self.name)
            if not existed:
                self._handle = handle
                self._listen()
                return True
            if self._ping(self.name) == _MSG_OK:
                return False
            if self._clock() >= deadline:
                return False
            self._sleep(0.5)

    def _listen(self) -> None:
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_connection)
        if not self.server.listen(self.name):
            QLocalServer.removeServer(self.name)  # 유닉스에서 죽은 소켓 파일 — 윈도우는 해당 없음
            self.server.listen(self.name)  # 그래도 안 되면 '앞으로 부르기'만 안 된다

    def _on_connection(self) -> None:
        while self.server is not None and self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._on_message(s))
            sock.disconnected.connect(sock.deleteLater)

    def _on_message(self, sock: QLocalSocket) -> None:
        data = bytes(sock.readAll())
        if _MSG_QUIT in data:
            sock.write(_MSG_OK.encode())
            sock.flush()
            self.quit_requested.emit()
            return
        if _MSG_SHOW not in data:
            return
        quitting = self.is_quitting()
        sock.write((_MSG_QUITTING if quitting else _MSG_OK).encode())
        sock.flush()
        if not quitting:
            self.activated.emit()


# ── 스레드 마무리 ─────────────────────────────────────────────────────
def finish_threads(threads, budget_ms: int) -> None:
    """멈춤 요청을 보낸 스레드들을 합계 budget_ms 만 기다리고, 남은 것은 terminate.
    남긴 채 끝내면 "Destroyed while thread is still running" 으로 비정상 종료될 수 있다."""
    deadline = time.monotonic() + budget_ms / 1000
    alive = [t for t in threads if t is not None]
    for t in alive:
        t.wait(max(0, int((deadline - time.monotonic()) * 1000)))
    for t in alive:
        if t.isRunning():
            t.terminate()
            t.wait(100)


# ── 앱 껍데기 ─────────────────────────────────────────────────────────
class AppShell(QObject):
    """창 밖에서 사는 것들 — 트레이 · 랭킹 수집 예약 · 구단주 분포 예약 · 같은 OVR 예약 · 카드 정보 자동 채우기 예약 · 1시간 기록 예약 · 상주 중 업데이트 확인 · 종료 · 숨긴 창 내려놓기.
    창(MainWindow)은 없을 수도 있다(--tray 로 켰는데 안내 동의·키가 필요할 때 — 열 때 만든다)."""

    def __init__(self, app: QApplication, open_window: Callable[[], object] | None = None, sched=None,
                 single: SingleInstance | None = None, owner_sched=None, card_sched=None,
                 today_line: Callable[[], str | None] | None = None, squad_sched=None, track_sched=None, laptop_sched=None):
        super().__init__()
        self._today_line = today_line   # 메뉴를 열 때마다 부르는 오늘 전적 글(109 J10) - None 을 돌려주면 줄을 숨긴다
        self.app = app
        self._open_window = open_window
        self.sched = sched
        self.owner_sched = owner_sched   # 구단주 분포 예약(49단계) — 랭킹 수집 예약처럼 창 밖에서 산다
        self.card_sched = card_sched     # 카드 정보 자동 채우기 예약(51단계) — 같은 식
        self.squad_sched = squad_sched   # 같은 OVR 비교 자료 예약(122) — 같은 식
        self.track_sched = track_sched   # 따라가기 1시간 기록 예약(137) — 같은 식 · 게임 멈춤(on_game_changed)에는 일부러 안 잇는다(U4)
        self.laptop_sched = laptop_sched   # 노트북 주고받기 예약(138 조각 ②) — 같은 식 · 게임 중엔 쉰다
        if squad_sched is not None and sched is not None:
            sched.outcome.connect(squad_sched.on_rank_outcome)   # 수집 회차가 끝나면 바로 — 창이 없어도(--tray)
        if squad_sched is not None and card_sched is not None:   # 카드 줄의 둘째 몫이 같은 OVR 비교 자료다(122 W5)
            card_sched.squad_off.connect(squad_sched.on_card_blocked)
            squad_sched.switched_off.connect(self._on_squad_off)
        self.window = None
        self.tray: QSystemTrayIcon | None = None
        self._quitting = False
        self._pending_crash = None
        self.crash_modal: Callable[[object], None] | None = None  # app_main 이 건다 — 창을 열 때 미뤄 둔 오류 안내
        self._tray_waited_s = 0
        self.clock = time.monotonic   # 테스트가 가짜 시계로 바꿔 끼운다(74 — 10분·30분 경계)
        self._hidden_at: float | None = None   # hide_window 시각 — 다시 열 때 오래 숨겼는지(74 ②)
        self._update_at: float | None = None   # 마지막 업데이트 확인 시각 — 켤 때·6시간·트레이에서 열 때(74 ①)
        app.setQuitOnLastWindowClosed(False)  # 창을 숨겨도 앱은 산다 — 끝내는 건 quit_app 만
        self._release_timer = QTimer(self)
        self._release_timer.setSingleShot(True)
        self._release_timer.timeout.connect(self._release_due)
        self._update_timer = QTimer(self)
        self._update_timer.setInterval(config.UPDATE_CHECK_EVERY_H * 3600 * 1000)
        self._update_timer.timeout.connect(self._update_due)
        self._tray_timer = QTimer(self)
        self._tray_timer.timeout.connect(self._retry_tray)
        app.commitDataRequest.connect(self._on_commit_data)
        if single is not None:
            single.is_quitting = lambda: self._quitting
            single.activated.connect(self.show_window)
            # 제거기 — 윈도우 종료·설치기와 같은 빠른 종료(제거기가 기다리고 있다)
            single.quit_requested.connect(lambda: self.quit_app(fast=True))

    def _on_squad_off(self, _reason: str) -> None:
        self.card_sched.sync()   # 개발 키 등으로 스스로 껐다 — 카드 줄의 그 몫도 끊는다

    # ── 시작 ──
    def attach_window(self, win) -> None:
        self.window = win
        win.shell = self
        if self.sched is not None:
            win.attach_rank_sched(self.sched)
        if self.owner_sched is not None:
            win.attach_owner_sched(self.owner_sched)
        if self.card_sched is not None:
            win.attach_card_sched(self.card_sched)
        if self.squad_sched is not None:
            win.attach_squad_sched(self.squad_sched)
        if self.track_sched is not None:
            win.attach_track_sched(self.track_sched)
        if self.laptop_sched is not None:
            win.attach_laptop_sched(self.laptop_sched)

    def start(self, tray_mode: bool = False) -> None:
        """tray_mode(--tray): 트레이가 아직 없으면(부팅 직후) TRAY_WAIT_S 까지 다시 보고, 끝내 없으면 창을 활성화하지 않고
        최소화로 띄운다. 동의·키가 필요해 창이 없으면 띄우지 않고 TRAY_RETRY_MIN 마다 계속 본다(게임 위에 막는 창 금지)."""
        if not self._ensure_tray() and tray_mode:
            self._tray_timer.start(config.TRAY_POLL_S * 1000)
        if self.sched is not None:
            self.sched.start()   # 도는 조건(동의·웹 데이터·토글)은 예약이 매번 본다
        if self.owner_sched is not None:
            self.owner_sched.start()   # 같은 식 — 틱마다 .env 를 다시 읽는다(창이 없어도 돈다)
        if self.card_sched is not None:
            self.card_sched.start()
        if self.squad_sched is not None:
            self.squad_sched.start()
        if self.track_sched is not None:
            self.track_sched.start()   # 첫 틱은 TRACK_FIRST_S 뒤(U1 — 켤 때 넥슨 요청 0)
        if self.laptop_sched is not None:
            self.laptop_sched.start()  # 첫 바퀴는 LAPTOP_FIRST_S 뒤 · 호스트가 없으면 틱마다 아무것도 안 한다
        if config.UPDATE_CHECK:
            self._update_timer.start()

    def _ensure_tray(self) -> bool:
        if self.tray is not None:
            return True
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        tray = QSystemTrayIcon(self.app.windowIcon(), self)
        tray.setToolTip(config.APP_NAME)
        menu = QMenu()
        self._today_act = None
        self._today_sep = None
        if self._today_line is not None:
            self._today_act = menu.addAction("")
            self._today_act.setEnabled(False)   # 보기만 - 누를 수 없다
            self._today_sep = menu.addSeparator()
            self._today_act.setVisible(False)
            self._today_sep.setVisible(False)
            menu.aboutToShow.connect(self._refresh_today)
        menu.addAction("열기", self.show_window)
        menu.addSeparator()
        menu.addAction("종료", self.quit_app)
        tray.setContextMenu(menu)
        self._menu = menu  # 메뉴는 부모가 없어 쥐고 있어야 산다
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray = tray
        return True

    def _refresh_today(self) -> None:
        """메뉴를 열 때 맨 위 줄을 새로 읽는다. 글이 없거나 예외면 줄을 숨긴다 - 메뉴는 반드시 열려야 [종료] 를 누른다."""
        if self._today_act is None:
            return
        try:
            text = self._today_line()
        except Exception:
            text = None
        if text:
            self._today_act.setText(text)
        self._today_act.setVisible(bool(text))
        self._today_sep.setVisible(bool(text))

    def _retry_tray(self) -> None:
        if self._ensure_tray():
            self._tray_timer.stop()
            return
        self._tray_waited_s += self._tray_timer.interval() // 1000
        if self._tray_waited_s < config.TRAY_WAIT_S:
            return
        if self.window is not None:
            self._tray_timer.stop()
            self.show_inactive()
        else:
            self._tray_timer.setInterval(config.TRAY_RETRY_MIN * 60 * 1000)

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    # ── 창 보이기·숨기기 ──
    def window_visible(self) -> bool:
        return self.window is not None and self.window.isVisible() and not self.window.isMinimized()

    def should_hide(self) -> bool:
        """D1 — 트레이가 있고, 수집이 실제로 돌 수 있거나(토글·웹 데이터) 자동 실행이 켜져 있을 때만 X 가 숨긴다.
        1시간 기록(137)도 수집과 같다 — 앱이 켜져 있는 동안만 기록하므로 X 로 꺼지면 그 시간이 빈다(M11)."""
        if self.tray is None or not self.tray.isVisible():
            return False
        if config.RANK_COLLECT and config.WEB_DATA:
            return True
        if config.track_hourly_allowed():
            return True
        try:
            return autostart.is_enabled()
        except OSError:
            return False

    def hide_window(self) -> None:
        w = self.window
        w.hide()
        self._hidden_at = self.clock()
        self._release_timer.start(config.RELEASE_AFTER_HIDE_MIN * 60 * 1000)

    def show_window(self) -> None:
        if self._quitting:
            return
        if self.window is None:
            if self._open_window is None or self._open_window() is None:
                return  # 동의·키 창에서 취소 — 트레이로 남는다
        self._release_timer.stop()
        hidden_at, self._hidden_at = self._hidden_at, None
        w = self.window
        # 74 ② — 메모리 내려놓기와 같은 기준. 잠깐 숨긴 건 보던 화면 그대로. 다시 읽기보다 먼저(그게 보던 메뉴로 되돌린다)
        if hidden_at is not None and self.clock() - hidden_at >= config.RELEASE_AFTER_HIDE_MIN * 60:
            go = getattr(w, "go_home_after_long_hide", None)
            if go is not None:
                go()
        if getattr(w, "_released", False):
            w.reload_after_release()
        if not getattr(w, "_shown_once", True):
            w.show_initial()
        elif w.isMinimized():
            w.showNormal()
        else:
            w.show()
        w.raise_()
        w.activateWindow()
        ask = getattr(w, "ask_notice_update_once", None)
        if ask is not None:
            QTimer.singleShot(0, ask)  # 옛 동의자에게 바뀐 안내 — 보인 **뒤**(트레이 [열기] · 두 번째 실행)
        # 게임·숨김 때문에 미룬 새 경기 확인(다시 읽기가 돌면 그 finished 가 다시 부른다)
        resume = getattr(w, "resume_startup_check", None)
        if resume is not None:
            resume()
        # 74 ① — 상주 중엔 6시간마다라 새 판을 받으려면 껐다 켜야 했다. 연달아 열 때 GitHub 에 매번 묻지 않게 간격을 둔다
        self._check_update(min_gap_s=config.UPDATE_ON_SHOW_MIN * 60)
        path, self._pending_crash = self._pending_crash, None
        if path is not None and self.crash_modal is not None:
            self.crash_modal(path)

    def show_inactive(self) -> None:
        """트레이를 끝내 못 찾았을 때 — 게임 중일 수 있으니 초점을 빼앗지 않고 최소화로."""
        w = self.window
        w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        w.showMinimized()
        w._shown_once = True

    # 트레이 풍선 알림은 없다(2026-10-05 사용자 — "알림 자체는 안 보내도록"). 숨긴 동안 생긴 일은 창을 열 때 안내한다.
    def crash_while_hidden(self, path) -> None:
        self._pending_crash = path

    # ── 주기 일 ──
    def _update_due(self) -> None:
        self._check_update()

    def note_update_check(self) -> None:
        """켤 때 main 이 창에서 직접 확인했다 — 그 직후 트레이에서 열어도 다시 묻지 않게 시각만 적는다."""
        self._update_at = self.clock()

    def _check_update(self, min_gap_s: float | None = None) -> None:
        w = self.window
        if w is None or not config.UPDATE_CHECK or config.notice_needed():
            return
        now = self.clock()
        if min_gap_s is not None and self._update_at is not None and now - self._update_at < min_gap_s:
            return
        self._update_at = now
        w.start_update_check()

    def _release_due(self) -> None:
        w = self.window
        if w is None or self._quitting or w.isVisible():
            return
        if w.busy_for_release() or (self.sched is not None and self.sched.running()):
            self._release_timer.start(config.RELEASE_RETRY_MIN * 60 * 1000)
            return
        w.release_memory()

    # ── 종료 ──
    def _on_commit_data(self, _manager) -> None:
        self.quit_app(fast=True)

    def quit_app(self, fast: bool = False) -> None:
        """모든 종료가 거치는 한 곳. fast: 윈도우 종료·로그오프 — 멈춤 요청만 하고 합계 FAST_QUIT_WAIT_S 만 기다린다."""
        if self._quitting:
            return
        self._quitting = True
        for t in (self._release_timer, self._update_timer, self._tray_timer):
            t.stop()
        w = self.window
        left = []
        if w is not None:
            w._quitting = True
            left += w.shutdown(fast=fast) or []   # 설정 저장이 멈춤 요청보다 먼저
        if self.sched is not None:
            left += self.sched.shutdown(fast=fast) or []
        if self.owner_sched is not None:
            left += self.owner_sched.shutdown(fast=fast) or []   # 진행 바퀴는 running 으로 남는다(다음 실행이 이어 받는다)
        if self.card_sched is not None:
            left += self.card_sched.shutdown(fast=fast) or []    # 한 요청 = 한 트랜잭션 — 다음 실행이 날짜 열로 이어 받는다
        if self.squad_sched is not None:
            left += self.squad_sched.shutdown(fast=fast) or []   # 한 명 = 한 트랜잭션 — 다음 실행이 이어 받는다
        if self.track_sched is not None:
            left += self.track_sched.shutdown(fast=fast) or []   # 계정 하나 = 한 트랜잭션 — 다음 실행이 같은 시간 재시도로 잇는다
        if self.laptop_sched is not None:
            left += self.laptop_sched.shutdown(fast=fast) or []  # 도는 ssh 를 죽인다 — 가져오기는 한 트랜잭션이라 반쪽이 안 남는다
        if fast:
            finish_threads(left, config.FAST_QUIT_WAIT_S * 1000)
        if self.tray is not None:
            self.tray.hide()
        if w is not None and w.isVisible():
            w.close()  # _quitting 이라 closeEvent 는 받기만 한다
        self.app.quit()
