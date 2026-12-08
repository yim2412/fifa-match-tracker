"""따라가기 1시간 기록 예약·토글·안내(137 조각 ②) — TrackHourlyScheduler · tray.AppShell · [정보] 토글 · .env 스위치.

로더는 가짜로 바꿔 끼운다(실제 받기는 test_trackhourly.py). 네트워크 없이 offscreen 으로 돈다.
`python tests/test_track_sched.py` 로 실행.
"""
from __future__ import annotations

import ast
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)

import watchdog  # noqa: E402 — config 보다 먼저(FIFA_NO_CRED)
import app_main  # noqa: E402
import config  # noqa: E402
import notice  # noqa: E402
import store  # noqa: E402
import trackhourly as th  # noqa: E402
import tray  # noqa: E402

NOW = datetime(2026, 12, 9, 5, 52)
VER = str(config.TRACK_HOURLY_NOTICE_VERSION)
_KEYS = ("ENV_PATH", "DB_PATH", "SETTINGS_PATH", "WEB_DATA", "NOTICE_ACCEPTED", "TRACK_HOURLY_ON", "TRACK_HOURLY_AT",
         "TRACK_HOURLY_OFF", "TRACK_TICK_S", "TRACK_FIRST_S", "TRACK_HOURLY_NOTICE_VERSION", "DEMO")


class _Sig:
    def __init__(self):
        self.cbs = []

    def connect(self, f):
        self.cbs.append(f)

    def emit(self, *a):
        for f in list(self.cbs):
            f(*a)


class FakeLoader:
    made: list["FakeLoader"] = []

    def __init__(self, now=None):
        self.now = now
        self.done, self.finished = _Sig(), _Sig()
        self.running = self.cancelled = False
        self.waits: list[int] = []
        FakeLoader.made.append(self)

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running

    def cancel(self):
        self.cancelled = True

    def wait(self, ms=0):
        self.waits.append(ms)
        return True

    def finish(self, res):
        self.running = False
        self.done.emit(res)
        self.finished.emit()


class FakeClear:
    made: list["FakeClear"] = []

    def __init__(self):
        self.done = _Sig()
        self.running = self.blocked = False
        FakeClear.made.append(self)

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running

    def wait(self, ms=0):
        return True

    def finish(self, ok=True):
        self.running = False
        self.done.emit(ok)


class Env:
    def __enter__(self):
        self._d = tempfile.TemporaryDirectory()
        p = Path(self._d.name)
        self._saved = {k: getattr(config, k) for k in _KEYS}
        self._mods = (app_main.TrackHourlyLoader, app_main.TrackHourlyClear)
        config.ENV_PATH, config.DB_PATH, config.SETTINGS_PATH = p / ".env", p / "fifa.db", p / "settings.ini"
        config.DEMO = False
        app_main.TrackHourlyLoader, app_main.TrackHourlyClear = FakeLoader, FakeClear
        FakeLoader.made, FakeClear.made = [], []
        app_main.CLEARING.clear()
        self.set()
        self.conn = store.open_db(config.DB_PATH)
        return self

    def set(self, web=True, notice_v=None, on=VER, off="", disk: dict | None = None):
        """이 프로세스 값과 .env 를 같이 맞춘다. disk 로 .env 쪽만 다르게(손 수정·다른 실행본)."""
        notice_v = config.NOTICE_VERSION if notice_v is None else notice_v
        config.WEB_DATA, config.NOTICE_ACCEPTED = web, notice_v
        config.TRACK_HOURLY_ON, config.TRACK_HOURLY_OFF = on, off
        vals = {config.WEB_DATA_VAR: int(web), config.NOTICE_VAR: notice_v, config.TRACK_HOURLY_VAR: on,
                config.TRACK_HOURLY_OFF_VAR: off}
        vals.update(disk or {})
        config.ENV_PATH.write_text("".join(f"{k}={v}\n" for k, v in vals.items()), encoding="utf-8")

    def env_line(self, var):
        for ln in config.ENV_PATH.read_text(encoding="utf-8").splitlines():
            if ln.startswith(f"{var}="):
                return ln.split("=", 1)[1]
        return None

    def __exit__(self, *exc):
        self.conn.close()
        app_main.TrackHourlyLoader, app_main.TrackHourlyClear = self._mods
        app_main.CLEARING.clear()
        for k, v in self._saved.items():
            setattr(config, k, v)
        self._d.cleanup()


def _sched():
    return app_main.TrackHourlyScheduler(now_fn=lambda: NOW)


def _res(state="ok", **kw):
    r = th.RunResult(state=state)
    r.status = kw.pop("status", None)
    r.turn_off = kw.pop("turn_off", False)
    for k, v in kw.items():
        setattr(r, k, v)
    return r


# ── 관문 ───────────────────────────────────────────────────────────────

def test_gate_needs_web_first_notice_and_this_version():
    with Env() as e:
        assert config.track_hourly_allowed(), "대조군 — 다 켜졌는데 막혔다"
        for name, kw in (("웹 데이터 꺼짐", dict(web=False)), ("토글 꺼짐", dict(on="")),
                         ("처음 동의 전", dict(notice_v=0)), ("옛 판에 동의", dict(on="0"))):
            e.set(**kw)
            assert not config.track_hourly_allowed(), f"{name}: 관문이 열렸다"
        e.set()
        config.TRACK_HOURLY_NOTICE_VERSION = 2    # 기본값(1)이 아닌 판 — 판 비교 배선을 잰다(R12 · N13)
        assert not config.track_hourly_allowed() and config.track_hourly_stale(), "판이 올라갔는데 켜진 채다"
        assert app_main.track_hourly_status_text(None) == notice.TRACK_HOURLY_TEXTS["stale"]
        e.set(on="2")
        assert config.track_hourly_allowed() and not config.track_hourly_stale()
        e.set(on="")
        assert not config.track_hourly_stale(), "꺼 둔 사람을 '안내가 바뀌어 꺼졌다' 로 읽었다"
        config.TRACK_HOURLY_NOTICE_VERSION = 1
        e.set()
        assert config.track_hourly_allowed(), "대조군 — 판을 되돌렸는데 막혔다"
        config.DEMO = True
        e.set()
        assert not config.track_hourly_allowed(), "둘러보기에서 열렸다"


def test_gate_does_not_need_rank_collect_or_key():
    with Env():
        keep = (config.RANK_COLLECT, config.API_KEY)
        try:
            config.RANK_COLLECT, config.API_KEY = False, ""
            assert config.track_hourly_allowed(), "랭킹 수집·키에 매였다(따로 켜는 토글 · M6)"
        finally:
            config.RANK_COLLECT, config.API_KEY = keep


def test_set_track_hourly_writes_version_moment_and_reason():
    with Env() as e:
        e.set(on="")
        config.set_track_hourly(True)
        assert e.env_line(config.TRACK_HOURLY_VAR) == VER and config.TRACK_HOURLY_ON == VER
        assert e.env_line(config.TRACK_HOURLY_AT_VAR)[:10] == datetime.now().date().isoformat()
        assert e.env_line(config.TRACK_HOURLY_OFF_VAR) == ""
        config.set_track_hourly(False, "blocked")
        assert e.env_line(config.TRACK_HOURLY_VAR) == "" and config.TRACK_HOURLY_OFF == "blocked"
        assert e.env_line(config.TRACK_HOURLY_OFF_VAR) == "blocked"
        config.set_track_hourly(True)
        assert config.TRACK_HOURLY_OFF == "", "다시 켰는데 막힘 사유가 남았다"
        config.TRACK_HOURLY_NOTICE_VERSION = 3   # 기본값이 아닌 판 — 켤 때 적는 값이 상수와 이어졌나
        config.set_track_hourly(True)
        assert e.env_line(config.TRACK_HOURLY_VAR) == "3" and config.track_hourly_allowed(), "켤 때 지금 판이 아닌 값을 적었다"


# ── 예약 · 셸 ─────────────────────────────────────────────────────────

def test_intervals_follow_config_and_start_sends_nothing():
    with Env():
        config.TRACK_TICK_S, config.TRACK_FIRST_S = 7, 3   # 기본값이 아닌 값 — 배선을 잰다
        s = _sched()
        assert s._timer.interval() == 7000 and s._first.interval() == 3000, "간격이 설정과 이어져 있지 않다"
        assert s._first.isSingleShot()
        sh = tray.AppShell(_app, track_sched=s)
        sh.app = type("A", (), {"quit": lambda self: None, "windowIcon": lambda self: _app.windowIcon()})()
        sh.start(tray_mode=True)
        assert s._timer.isActive() and s._first.isActive(), "셸이 예약 타이머를 안 켰다"
        assert FakeLoader.made == [], "켤 때 바로 받았다(U1 — 켤 때 넥슨 요청 0)"
        s._first.timeout.emit()
        assert len(FakeLoader.made) == 1 and FakeLoader.made[0].now == NOW, "첫 틱이 바퀴를 안 띄웠다"
        sh._tray_timer.stop()
        sh.quit_app()
        assert FakeLoader.made[0].cancelled and not s._timer.isActive(), "종료가 예약을 안 멈췄다"


def test_shell_attaches_to_window_and_main_builds_it():
    with Env():
        s = _sched()
        sh = tray.AppShell(_app, track_sched=s)
        got = []
        sh.attach_window(type("W", (), {"attach_track_sched": lambda self, x: got.append(x)})())
        assert got == [s], "셸이 창에 1시간 기록 예약을 안 붙였다"
    src = Path(_ROOT, "app_main.py").read_text(encoding="utf-8")
    main = ast.get_source_segment(src, next(n for n in ast.parse(src).body
                                            if isinstance(n, ast.FunctionDef) and n.name == "main"))
    assert "track_sched=TrackHourlyScheduler()" in main, "main 이 셸에 1시간 기록 예약을 안 넘긴다"


def test_tick_starts_only_when_allowed_and_disk_agrees():
    cases = [
        ("토글 꺼짐", dict(on="")),
        ("웹 데이터 꺼짐", dict(web=False)),
        ("처음 동의 전", dict(notice_v=0)),
        (".env 손 수정 — 토글 꺼짐", dict(disk={config.TRACK_HOURLY_VAR: ""})),
        (".env 손 수정 — 웹 꺼짐", dict(disk={config.WEB_DATA_VAR: 0})),
        (".env 손 수정 — 옛 판", dict(disk={config.TRACK_HOURLY_VAR: 0})),
    ]
    for name, kw in cases:
        with Env() as e:
            e.set(**kw)
            _sched().tick()
            assert FakeLoader.made == [], f"{name}: 로더를 띄웠다"
    with Env():
        s = _sched()
        s.tick()
        assert len(FakeLoader.made) == 1, "다 켜져 있는데 안 띄웠다(대조군)"
        s.tick()
        assert len(FakeLoader.made) == 1, "도는 중에 로더를 하나 더 띄웠다"
    with Env() as e:
        e.set(disk={config.TRACK_HOURLY_VAR: ""})
        _sched().tick()
        assert config.TRACK_HOURLY_ON == "", "디스크에서 읽은 토글을 이 프로세스에 안 맞췄다"
    with Env():
        keep = config._read_env_disk
        try:
            config._read_env_disk = lambda: None
            _sched().tick()
            assert FakeLoader.made == [], ".env 를 못 읽었는데 띄웠다"
        finally:
            config._read_env_disk = keep


def test_x_hides_to_tray_when_hourly_on():
    """앱이 켜져 있는 동안만 기록하므로 X 가 끄면 그 시간이 빈다 — 1시간 기록이 켜져 있으면 트레이로 숨긴다(M11)."""
    import autostart
    with Env() as e:
        keep = (config.RANK_COLLECT, autostart.is_enabled)
        try:
            config.RANK_COLLECT = False
            autostart.is_enabled = lambda: False
            sh = tray.AppShell(_app, track_sched=_sched())
            sh.tray = type("T", (), {"isVisible": lambda self: True})()
            assert sh.should_hide(), "1시간 기록이 켜졌는데 X 가 앱을 끈다"
            e.set(on="")
            assert not sh.should_hide(), "대조군 — 다 꺼졌는데 숨긴다"
        finally:
            config.RANK_COLLECT, autostart.is_enabled = keep


def test_runs_during_game():
    """게임 중에도 돈다(U4 · 사용자 결정). 게임 멈춤에 잇는 순간 AttributeError(pause 없음) 또는 로더 0 으로 빨개진다."""
    with Env():
        s = _sched()
        sh = tray.AppShell(_app, track_sched=s)
        app_main.on_game_changed(sh, True)
        s.tick()
        assert len(FakeLoader.made) == 1, "게임 중이라고 안 받았다(U4)"
        app_main.on_game_changed(sh, False)
        assert not FakeLoader.made[0].cancelled, "게임이 꺼졌다고 도는 바퀴를 멈췄다"


def test_clearing_lock_blocks_tick():
    with Env():
        app_main.CLEARING.add(app_main.STORE_FIFA)
        _sched().tick()
        assert FakeLoader.made == [], "저장 공간을 지우는 중에 띄웠다"


def test_sync_off_cancels_running_round_and_on_does_not_start_without_start_flag():
    with Env() as e:
        s = _sched()
        s.tick()
        ld = FakeLoader.made[0]
        s.sync()
        assert not ld.cancelled, "켜진 채 sync 가 바퀴를 멈췄다"
        e.set(on="")
        s.sync()
        assert ld.cancelled, "토글을 껐는데 도는 바퀴를 안 멈췄다"
    with Env() as e:
        s = _sched()
        s.tick()
        ld = FakeLoader.made[0]
        e.set(web=False)
        s.sync()
        assert ld.cancelled, "웹 데이터를 껐는데 도는 바퀴를 안 멈췄다(2회차 진입점 표)"
        assert config.TRACK_HOURLY_ON == VER, "웹 데이터를 끄며 1시간 기록 토글까지 지웠다(다시 켜면 이어져야)"
    with Env():
        s = _sched()
        s.sync()
        assert FakeLoader.made == [], "start 없는 sync 가 바퀴를 띄웠다"


def test_done_keeps_status_and_idle_does_not_overwrite_last():
    with Env():
        s = _sched()
        got = []
        s.finished.connect(got.append)
        s._on_done(_res("ok", status={"last_ref": "2026-12-09T05:00:00", "total": 2, "ok": 2}))
        assert s.last.state == "ok" and s.status["total"] == 2 and len(got) == 1
        s._on_done(_res("idle", status={"last_ref": "2026-12-09T05:00:00", "total": 2, "ok": 1}))
        assert s.last.state == "ok", "확인할 때가 아니던 틱이 마지막 바퀴를 덮었다"
        assert s.status["ok"] == 1, "틱마다 읽은 상태 줄을 안 받았다"
        s._on_done(_res("same"))
        assert s.status["ok"] == 1, "상태 재료가 없는 결과가 쥔 상태를 지웠다"
        s.forget()
        assert s.last is None and s.status is None, "바꿔 끼운 DB 뒤에도 옛 상태 줄을 쥐고 있다(N17)"


def test_turn_off_writes_env_on_ui_thread_and_tells_window():
    with Env() as e:
        s = _sched()
        offs = []
        s.switched_off.connect(offs.append)
        s._on_done(_res("blocked"))
        assert offs == [] and e.env_line(config.TRACK_HOURLY_VAR) == VER, "막힘 한 번에 껐다"
        s._on_done(_res("blocked", turn_off=True))
        assert offs == ["blocked"], "스스로 끈 것을 창에 안 알렸다"
        assert e.env_line(config.TRACK_HOURLY_VAR) == "" and e.env_line(config.TRACK_HOURLY_OFF_VAR) == "blocked"
        assert app_main.track_hourly_status_text(s) == notice.TRACK_HOURLY_TEXTS["off_blocked"]
        s._on_done(_res("blocked", turn_off=True))
        assert offs == ["blocked"], "이미 꺼졌는데 또 껐다"


def test_request_clear_waits_for_running_round_then_clears():
    with Env():
        s = _sched()
        s.tick()
        ld = FakeLoader.made[0]
        cleared = []
        s.cleared.connect(cleared.append)
        s.request_clear()
        assert ld.cancelled and FakeClear.made == [], "도는 바퀴가 있는데 같이 지우기 시작했다"
        assert s.clearing(), "지우기를 기다리는 동안 단추가 다시 눌린다"
        s.tick()
        assert len(FakeLoader.made) == 1, "지우기를 기다리는데 새 바퀴를 띄웠다"
        ld.finish(_res("cancelled"))
        assert len(FakeClear.made) == 1 and FakeClear.made[0].running, "바퀴가 끝났는데 지우지 않았다"
        s.status = {"total": 1}
        FakeClear.made[0].finish(True)
        assert cleared == [True] and s.status is None and not s.clearing()
    with Env():
        s = _sched()
        s.request_clear()
        assert len(FakeClear.made) == 1, "도는 바퀴가 없는데 바로 안 지웠다"
        s.tick()
        s.sync(start=True)
        assert FakeLoader.made == [], "지우는 중에 받기를 띄웠다(같은 줄을 지우며 쓴다)"
        FakeClear.made[0].finish(True)
        s.tick()
        assert len(FakeLoader.made) == 1, "대조군 — 지우기가 끝났는데 안 띄웠다"


def test_after_shutdown_nothing_starts():
    with Env():
        s = _sched()
        s.shutdown()
        s.sync(start=True)
        s.request_clear()
        assert FakeLoader.made == [] and FakeClear.made == [], "종료 뒤에 [정보] 토글·지우기가 스레드를 띄웠다"


def test_storage_swap_drops_held_status_line():
    """[저장 공간] 전체 지우기·복원으로 fifa.db 를 바꿔 끼우면 예약이 쥔 옛 상태 줄을 버린다(N17) — 창 쪽 배선."""
    class _Any:
        def __call__(self, *a, **k):
            return None

        def __getattr__(self, n):
            return _Any()

    with Env():
        s = _sched()
        for kind, dropped in (("all", True), ("restore", True), ("cards", False)):
            s.status, s.last = {"total": 1}, _res("ok")
            fake = type("F", (), {"CLEAR_STORES": app_main.MainWindow.CLEAR_STORES, "_card_rev": 0, "_released": False,
                                  "_card_sched": None, "_track_sched": s, "_renderers": lambda self: {},
                                  "__getattr__": lambda self, n: _Any()})()
            res = type("R", (), {"kind": kind, "state": "ok"})()
            app_main.MainWindow._on_storage_cleared(fake, res)
            assert (s.status is None) == dropped, f"{kind}: 상태 줄 {s.status}"


def test_request_clear_during_storage_clearing_reports_failure():
    with Env():
        s = _sched()
        cleared = []
        s.cleared.connect(cleared.append)
        orig = FakeClear.start
        FakeClear.start = lambda self: setattr(self, "blocked", True)
        try:
            s.request_clear()
        finally:
            FakeClear.start = orig
        assert cleared == [False], "저장 공간 지우기 중이라 못 지웠는데 말이 없다"


def test_shutdown_fast_returns_running_and_cancels():
    with Env():
        s = _sched()
        s.tick()
        ld = FakeLoader.made[0]
        assert s.shutdown(fast=True) == [ld] and ld.cancelled
        assert _sched().shutdown(fast=True) == [], "돌지 않는데 기다릴 스레드를 넘겼다"
    with Env():
        s = _sched()
        s.tick()
        ld = FakeLoader.made[0]
        s.shutdown()
        assert ld.cancelled and ld.waits, "느린 종료가 바퀴를 안 기다렸다"
        s.tick()
        assert len(FakeLoader.made) == 1, "종료 뒤에 틱이 바퀴를 띄웠다"


def test_real_loader_tick_without_tracked_sends_nothing():
    """진짜 로더 run — 따라가기 0명이면 확인도 안 한다(요청 0 · 2회차). 처리한 시간이 아직이면 idle."""
    import rankcollect
    with Env():
        got, asked = [], []
        keep = rankcollect.load_season_ends
        rankcollect.load_season_ends = lambda *a, **k: asked.append(1) or []
        try:
            ld = _REAL_LOADER(NOW)
            ld.done.connect(got.append)
            ld.run()
        finally:
            rankcollect.load_season_ends = keep
        assert got and got[-1].state == "none", f"따라가기 0명인데 {got[-1].state}"
        assert asked == [], "따라가기 0명인데 시즌표를 새로 받으러 갔다(요청 0 이어야)"
        c = store.open_db(config.DB_PATH)
        c.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)",
                  (th.REF_KEY, '{"ref": "2026-12-09T05:00:00", "round": 2, "failed": [], "season_from": null}'))
        c.execute("INSERT INTO trade_state (key, value) VALUES (?, ?)", (th.STATUS_KEY, '{"total": 3, "ok": 3}'))
        c.commit()
        c.close()
        ld2 = _REAL_LOADER(NOW)
        ld2.done.connect(got.append)
        ld2.run()
        assert got[-1].state == "idle" and got[-1].status == {"total": 3, "ok": 3}, "확인할 때가 아닌 틱이 상태 재료를 안 실었다"
    with Env():
        got = []
        ld3 = _REAL_LOADER(NOW)   # 처리한 시간이 없어 확인할 때인데(대조군은 위 "none") 멈췄으면 확인도 안 한다
        ld3.done.connect(got.append)
        ld3.cancel()
        ld3.run()
        assert got[-1].state == "idle", f"멈춘 로더가 확인을 했다: {got[-1].state}"


_REAL_LOADER = app_main.TrackHourlyLoader


# ── 상태 한 줄 · [정보] ─────────────────────────────────────────────────

def test_status_text_states():
    t = notice.TRACK_HOURLY_TEXTS
    with Env() as e:
        s = _sched()
        assert app_main.track_hourly_status_text(s).startswith(t["first"]), "첫 확인 전 글이 아니다"
        assert t["while_on"] in app_main.track_hourly_status_text(s), "앱이 켜진 동안만이라는 말이 없다(M11)"
        s.status = {"last_ref": "2026-12-09T05:00:00", "total": 3, "ok": 2, "reasons": {"unranked": 1}, "state": "cap"}
        txt = app_main.track_hourly_status_text(s)
        assert "3명 중 2명" in txt and "랭킹 밖 1명" in txt and t["state_cap"] in txt and "05:00" in txt, txt
        s.last = _res("none")
        assert app_main.track_hourly_status_text(s) == t["none"], "따라가기 0명 글이 아니다(N16)"
        e.set(on="")
        assert app_main.track_hourly_status_text(s) == t["off"]
        e.set(web=False)
        assert app_main.track_hourly_status_text(s) == t["no_web"]


def test_every_fail_reason_and_state_has_text():
    t = notice.TRACK_HOURLY_TEXTS
    reasons = [v for k, v in vars(th).items() if k.startswith("FAIL_") and isinstance(v, str)]
    assert len(reasons) >= 8
    for r in reasons:
        assert "fail_" + r in t, f"실패 사유 {r} 의 글이 없다 — 상태 줄에 코드가 그대로 나온다"
    for st in ("blocked", "offline", "cap", "error", "wait", "no_ref", "cancelled"):
        assert "state_" + st in t, st


class _Parent(QWidget):
    def __init__(self, sched):
        super().__init__()
        self._track_sched = sched
        self._owner_sched = type("S", (), {"sync": lambda _s, start=False: None})()


def test_about_dialog_toggle_confirm_and_clear():
    asks = []
    keep = (app_main.confirm_track_hourly, app_main.confirm_track_clear)
    try:
        with Env() as e:
            e.set(on="")
            s = _sched()
            par = _Parent(s)   # 부모를 쥐고 있어야 창이 안 지워진다
            dlg = app_main.AboutDialog(par)
            assert dlg.chk_track.isEnabled() and not dlg.chk_track.isChecked()
            app_main.confirm_track_hourly = lambda p: asks.append("on") or False
            dlg.chk_track.setChecked(True)
            assert asks == ["on"] and not dlg.chk_track.isChecked() and e.env_line(config.TRACK_HOURLY_VAR) == "", \
                "확인 창에서 취소했는데 켜졌다(U7 — 확인 창이 동의)"
            assert FakeLoader.made == []
            app_main.confirm_track_hourly = lambda p: asks.append("on") or True
            dlg.chk_track.setChecked(True)
            assert e.env_line(config.TRACK_HOURLY_VAR) == VER and dlg.chk_track.isChecked(), "켰는데 판 번호가 안 적혔다"
            assert len(FakeLoader.made) == 1, "켜자마자 한 번 확인하지 않았다"
            dlg.chk_track.setChecked(False)
            assert asks == ["on", "on"], "끌 때도 확인 창을 띄웠다"
            assert e.env_line(config.TRACK_HOURLY_VAR) == "" and FakeLoader.made[0].cancelled, "껐는데 바퀴가 돈다"
            FakeLoader.made[0].finish(_res("cancelled"))
            app_main.confirm_track_clear = lambda p: asks.append("clear") or False
            dlg._on_track_clear()
            assert asks[-1] == "clear" and FakeClear.made == [], "지우기 확인에서 아니오인데 지웠다"
            app_main.confirm_track_clear = lambda p: asks.append("clear") or True
            dlg._on_track_clear()
            assert len(FakeClear.made) == 1 and not dlg.btn_track_clear.isEnabled(), "지우는 동안 단추가 살아 있다"
            dlg._refresh_track_row()
            assert not dlg.btn_track_clear.isEnabled(), "상태 줄을 다시 그리자 지우는 중인데 단추가 살아났다"
            FakeClear.made[0].finish(True)
            assert dlg.lb_msg.text() == notice.TRACK_HOURLY_TEXTS["cleared"] and dlg.btn_track_clear.isEnabled()
            app_main.confirm_track_hourly = lambda p: True
            dlg.chk_track.setChecked(True)
            ld = FakeLoader.made[-1]
            assert ld.running and not ld.cancelled
            dlg.chk_web.setChecked(False)
            assert not dlg.chk_track.isEnabled(), "웹 데이터를 껐는데 토글이 살아 있다"
            assert ld.cancelled, "웹 데이터를 껐는데 도는 1시간 바퀴를 안 멈췄다(2회차 진입점 표)"
            dlg.close()
            dlg.deleteLater()
    finally:
        app_main.confirm_track_hourly, app_main.confirm_track_clear = keep


def test_about_dialog_hides_track_row_in_demo():
    with Env():
        config.DEMO = True
        par = _Parent(_sched())
        dlg = app_main.AboutDialog(par)
        assert dlg.chk_track.isHidden() and dlg.btn_track_clear.isHidden() and dlg.lb_track.isHidden(), "둘러보기에 켜는 길이 보인다"
        dlg.deleteLater()


def test_notice_mentions_game_risk_and_limits():
    assert "게임 중에도" in notice.TRACK_HOURLY_CONFIRM_HTML and "11월 6일" in notice.TRACK_HOURLY_CONFIRM_HTML, "확인 창에 위험 문장이 없다(U6)"
    assert notice.TRACK_HOURLY_HTML in notice.WEB_DATA_HTML, "이용 안내 웹 데이터 절에 1시간 기록이 없다"
    assert str(config.TRACK_DAILY_CAP) in notice.TRACK_HOURLY_CONFIRM_HTML
    assert config.NOTICE_VERSION in notice.CHANGES, "안내 판을 올렸는데 바뀐 점이 없다"
    assert "최대 5명" not in notice.RANK_COLLECT_HTML, "낡은 '최대 5명' 문구가 남았다(M8)"


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            with watchdog.limit(t.__name__):
                t()
            print(f"[OK]   {t.__name__}")
        except AssertionError as ex:
            failed += 1
            print(f"[FAIL] {t.__name__}: {ex}")
        except Exception as ex:  # noqa: BLE001
            failed += 1
            print(f"[ERR]  {t.__name__}: {type(ex).__name__}: {ex}")
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
