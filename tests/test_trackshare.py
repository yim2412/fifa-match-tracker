"""노트북 주고받기(138 조각 ②) — trackshare(파일·가져오기·명단 견주기·SshLink) + LaptopSyncScheduler · [정보] 줄 · 셸 배선.

가짜 링크·가짜 ssh 프로세스로 돈다(네트워크 없음 · 노트북 없음 · offscreen). 실제 받기 바퀴는 test_laptop_track.py.
보호 장치마다 "막지 않았으면 무엇이 일어났을까" 를 먼저 단언합니다(2판 [상] 1~3).

    python tests/test_trackshare.py
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)

import watchdog  # noqa: E402 — config 보다 먼저(FIFA_NO_CRED)
import app_main  # noqa: E402
import config  # noqa: E402
import store  # noqa: E402
import trackhourly  # noqa: E402
import trackshare as ts  # noqa: E402
import tray  # noqa: E402

NOW = datetime(2026, 12, 9, 5, 52)
HOST = "laptop"
_KEYS = ("ENV_PATH", "DB_PATH", "SETTINGS_PATH", "DATA_DIR", "DEMO", "TRACK_HOURLY_ON", "WEB_DATA", "NOTICE_ACCEPTED")


class Env:
    """임시 데이터 폴더 · .env(host 를 주면 FIFA_LAPTOP_HOST) · fifa.db."""

    def __init__(self, host: str | None = HOST):
        self.host = host

    def __enter__(self):
        self._d = tempfile.TemporaryDirectory()
        p = Path(self._d.name)
        self._saved = {k: getattr(config, k) for k in _KEYS}
        config.ENV_PATH, config.DB_PATH, config.SETTINGS_PATH, config.DATA_DIR = p / ".env", p / "fifa.db", p / "settings.ini", p
        config.DEMO, config.TRACK_HOURLY_ON = False, ""
        self.set_host(self.host)
        app_main.CLEARING.clear()
        app_main._GAME["on"] = False
        self.conn = store.open_db(config.DB_PATH)
        return self

    def set_host(self, host):
        config.ENV_PATH.write_text(f"{config.LAPTOP_HOST_VAR}={host}\n" if host else "", encoding="utf-8")

    def track(self, *ouids):
        for o in ouids:
            store.track_add(self.conn, o, None, o.upper())

    def __exit__(self, *exc):
        self.conn.close()
        app_main.CLEARING.clear()
        app_main._GAME["on"] = False
        for k, v in self._saved.items():
            setattr(config, k, v)
        self._d.cleanup()


class FakeLink:
    def __init__(self, export=None, why="ok", push_ok=True):
        self.export, self.why, self.push_ok = export, why, push_ok
        self.pushed: list[dict] = []

    def pull_export(self):
        return (self.export, self.why) if self.export is not None else (None, self.why)

    def push_roster(self, roster):
        self.pushed.append(roster)
        return (True, "ok") if self.push_ok else (False, "timeout")


def _export(tracked=("a",), notice=None, rows=(), cuts=()):
    return {"format": ts.FORMAT, "written_at": NOW.isoformat(), "rows": list(rows), "cuts": list(cuts),
            "tracked": [{"ouid": o} for o in tracked], "status": {}, "off": None, "season_notice": notice}


ROW = {"ouid": "a", "taken_at": "2026-01-09T01:00:00", "season_from": "2026-12-04T11:00:00", "elo": 1500.0, "rank": 300,
       "team_value": 1, "win": 1, "draw": 0, "lose": 0}
CUT = {"taken_at": "2026-01-09T01:00:00", "rank": 200, "season_from": "2026-12-04T11:00:00", "elo": 1700.0}


# ── 명단 견주기 · 보내기 ───────────────────────────────────────────────

def test_same_roster_not_pushed_and_changed_roster_pushed():
    with Env() as e:
        e.track("a")
        link = FakeLink(_export(("a",)))
        r = ts.sync(e.conn, link, None, NOW)
        assert link.pushed == [] and not r.pushed, "노트북이 같은 명단을 들고 있는데 다시 보냈다"
        e.track("b")
        r = ts.sync(e.conn, link, None, NOW)
        assert [a["ouid"] for a in link.pushed[0]["accounts"]] == ["a", "b"] and r.pushed, "바뀐 명단을 안 보냈다"


def test_push_failure_retries_next_round():
    with Env() as e:
        e.track("a", "b")
        link = FakeLink(_export(("a",)), push_ok=False)
        r = ts.sync(e.conn, link, None, NOW)
        assert not r.pushed and r.push_why == "timeout"
        ts.sync(e.conn, link, None, NOW)
        assert len(link.pushed) == 2, "보내기에 실패했는데 다음 바퀴에 다시 보내지 않았다"


def test_empty_roster_is_never_pushed():
    """2판 [상]1 — 빈 명단이 가면 노트북 apply_roster 가 명단을 다 뺀다."""
    with Env() as e:
        roster = ts.build_roster(e.conn, None, NOW)
        assert ts.roster_differs(roster, _export(("a",))), "전제: 빈 명단과 노트북 명단은 다르다(막지 않으면 보낸다)"
        link = FakeLink(_export(("a",)))
        r = ts.sync(e.conn, link, None, NOW)
        assert link.pushed == [] and r.push_why == "empty", "빈 명단을 노트북에 보냈다"


def test_clear_elo_keeps_track_while_laptop_host_set():
    """2판 [상]1 — 이 PC 토글은 꺼 두라고 하니(U2), 랭킹 [수집 기록 지우기]가 명단을 비우면 안 된다."""
    with Env(host=None) as e:
        e.track("a")
        store.clear_elo(e.conn)
        assert store.track_list(e.conn) == [], "전제: 호스트도 토글도 없으면 지우기가 명단을 비운다"
        e.set_host(HOST)
        e.track("a")
        store.clear_elo(e.conn)
        assert [t["ouid"] for t in store.track_list(e.conn)] == ["a"], "노트북이 받는 중인데 명단을 비웠다"


def test_roster_compared_with_laptop_not_with_saved_hash():
    """2판 [상]3 — 복원으로 이 PC 명단이 옛 값으로 돌아가도 노트북 명단과 견주니 다시 맞춘다. 해시를 DB 에 두지 않는다."""
    with Env() as e:
        e.track("a")
        link = FakeLink(_export(("a", "b")))   # 노트북은 더 새 명단을 들고 있다(복원 뒤)
        ts.sync(e.conn, link, None, NOW)
        assert [a["ouid"] for a in link.pushed[0]["accounts"]] == ["a"], "어긋난 명단을 다시 맞추지 않았다"
        keys = [k for (k,) in e.conn.execute("SELECT key FROM trade_state")]
        assert not any("roster" in k for k in keys), f"명단 해시를 DB 에 두었다: {keys}"


def test_pull_failure_skips_push_and_missing_file_pushes():
    with Env() as e:
        e.track("a")
        for why in ("broken", "format", "timeout", "노트북에 연결하지 못했습니다: x"):
            link = FakeLink(None, why=why)
            r = ts.sync(e.conn, link, None, NOW)
            assert link.pushed == [] and r.why == why, f"{why} — 견줄 것이 없는데 보냈다"
        link = FakeLink(None, why="missing")
        ts.sync(e.conn, link, None, NOW)
        assert len(link.pushed) == 1, "노트북에 기록 파일이 아직 없는데 명단을 안 보냈다(처음 켤 때)"


def test_season_notice_compared_as_iso_strings():
    pair = (date(2026, 12, 24), date(2026, 12, 4))
    assert ts.notice_list(pair) == ["2026-12-24", "2026-12-04"]
    assert ts.notice_list(None) is None
    with Env() as e:
        e.track("a")
        link = FakeLink(_export(("a",), notice=["2026-12-24", "2026-12-04"]))
        ts.sync(e.conn, link, pair, NOW)
        assert link.pushed == [], "같은 공지인데 date 와 문자열을 견줘 다르다고 봤다"
        link = FakeLink(_export(("a",), notice=None))
        ts.sync(e.conn, link, pair, NOW)
        assert link.pushed and link.pushed[0]["season_notice"] == ["2026-12-24", "2026-12-04"], "바뀐 공지를 안 보냈다"
        old = _export(("a",))
        del old["season_notice"]
        link = FakeLink(old)
        ts.sync(e.conn, link, None, NOW)
        assert link.pushed, "옛 수집기 파일(공지 칸 없음)인데 안 보냈다"


def test_updated_at_does_not_count_as_change():
    with Env() as e:
        e.track("a")
        r1 = ts.build_roster(e.conn, None, NOW)
        r2 = ts.build_roster(e.conn, None, datetime(2027, 1, 1))
        assert r1["updated_at"] != r2["updated_at"]
        assert not ts.roster_differs(r2, _export(("a",))), "만든 시각이 달라 매번 보낸다"


# ── 가져오기 · 지운 시각 ───────────────────────────────────────────────

def test_cleared_rows_do_not_come_back():
    """2판 [상]2 — [기록 지우기] 뒤 다음 가져오기가 노트북 60일치를 되살리면 안 된다."""
    with Env() as e:
        data = _export(rows=[ROW], cuts=[CUT])
        with e.conn:
            got = ts.import_export(e.conn, data)
        assert got["rows_new"] == 1 and got["cuts_new"] == 1
        trackhourly.clear(e.conn)
        assert e.conn.execute("SELECT COUNT(*) FROM elo_hourly").fetchone()[0] == 0
        with e.conn:
            e.conn.execute("DELETE FROM trade_state WHERE key = ?", (ts.CLEARED_KEY,))
            again = ts.import_export(e.conn, data)
        assert again["rows_new"] == 1, "전제: 지운 시각이 없으면 지운 줄이 되살아난다"
        trackhourly.clear(e.conn)
        with e.conn:
            again = ts.import_export(e.conn, data)
        assert again["rows_new"] == 0 and again["cuts_new"] == 0 and again["skipped"] == 2, "지운 기록이 되살아났다"
        later = dict(ROW, taken_at="2099-01-01T01:00:00")
        with e.conn:
            got = ts.import_export(e.conn, _export(rows=[later]))
        assert got["rows_new"] == 1, "지운 뒤 새로 생긴 기록까지 걸렀다"


def test_sync_reports_changed_rows():
    with Env() as e:
        e.track("a")
        r = ts.sync(e.conn, FakeLink(_export(("a",), rows=[ROW])), None, NOW)
        assert r.got["changed"] == 1
        r = ts.sync(e.conn, FakeLink(_export(("a",), rows=[ROW])), None, NOW)
        assert r.got["changed"] == 0, "같은 기록인데 바뀌었다고 해 그래프를 30분마다 다시 읽는다"


# ── SshLink ────────────────────────────────────────────────────────────

class FakeProc:
    def __init__(self, args, cwd, script):
        self.args, self.cwd = args, cwd
        self.returncode, self._out, self._hang, self._write = script
        self.killed = False

    def communicate(self, timeout=None):
        if self._hang and not self.killed:
            raise subprocess.TimeoutExpired(self.args, timeout)
        if self._write:
            Path(self.cwd, self._write[0]).write_text(self._write[1], encoding="utf-8")
        return self._out, None

    def kill(self):
        self.killed = True


class FakePopen:
    def __init__(self, *scripts, missing=False):
        self.scripts, self.missing = list(scripts), missing
        self.calls: list[tuple[list, dict]] = []
        self.procs: list[FakeProc] = []

    def __call__(self, args, **kw):
        self.calls.append((args, kw))
        if self.missing:
            raise FileNotFoundError("ssh")
        p = FakeProc(args, kw["cwd"], self.scripts.pop(0))
        self.procs.append(p)
        return p


def _link(popen, d):
    return ts.SshLink(HOST, ts.LAPTOP_DIR, Path(d), timeout_s=5, connect_s=7, popen=popen)


def test_ssh_push_sends_temp_then_moves_hidden_and_batch():
    with tempfile.TemporaryDirectory() as d:
        fp = FakePopen((0, "", False, None), (0, "", False, None))
        ok, why = _link(fp, d).push_roster({"format": 1, "accounts": [{"ouid": "a"}]})
        assert ok and why == "ok"
        (scp, kw1), (ssh, kw2) = fp.calls
        assert scp[0] == "scp" and scp[-2] == ts.ROSTER_NAME + ".tmp" and scp[-1].endswith(f"/{ts.ROSTER_NAME}.tmp"), scp
        assert ssh[0] == "ssh" and "powershell" in ssh and "Move-Item" in ssh[-1] and ssh[-1].index(".tmp") < ssh[-1].index("-Destination"), ssh
        for args, kw in fp.calls:
            assert "BatchMode=yes" in args and "ConnectTimeout=7" in args, "비밀번호 묻기로 멈출 수 있다"
            assert kw["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0) and kw["encoding"] == "utf-8"
            assert not any(a[1:3] == ":\\" or a.startswith(d) for a in args), "로컬 절대 경로를 넘겼다(scp 가 C: 를 호스트로 읽는다)"
            assert Path(kw["cwd"]).parent == Path(d), "임시 폴더를 cwd 로 두지 않았다"


def test_ssh_push_stops_when_copy_fails():
    with tempfile.TemporaryDirectory() as d:
        fp = FakePopen((1, "Connection refused", False, None))
        ok, why = _link(fp, d).push_roster({"format": 1})
        assert not ok and "Connection refused" in why and len(fp.calls) == 1, "복사에 실패했는데 바꿔 놓기를 했다"


def test_ssh_pull_reads_file_and_reasons():
    with tempfile.TemporaryDirectory() as d:
        body = '{"format": %d, "rows": [], "tracked": []}' % ts.FORMAT
        data, why = _link(FakePopen((0, "", False, (ts.EXPORT_NAME, body))), d).pull_export()
        assert why == "ok" and data["format"] == ts.FORMAT
        assert _link(FakePopen((1, "scp: AppData/x: No such file or directory", False, None)), d).pull_export() == (None, "missing")
        assert _link(FakePopen(missing=True), d).pull_export() == (None, "no_ssh")
        fp = FakePopen((0, "", True, None))
        assert _link(fp, d).pull_export() == (None, "timeout") and fp.procs[0].killed, "시간 제한을 넘긴 ssh 를 안 죽였다"
        assert list(Path(d).iterdir()) == [], "임시 폴더가 남았다"


def test_ssh_cancel_kills_running_and_blocks_next():
    with tempfile.TemporaryDirectory() as d:
        fp = FakePopen((0, "", True, None))
        link = _link(fp, d)
        orig = FakeProc.communicate

        def comm(self, timeout=None):
            link.cancel()          # 도는 중에 지우기·종료가 멈춤을 요청
            return orig(self, timeout)
        FakeProc.communicate = comm
        try:
            assert link.pull_export() == (None, "cancelled")
        finally:
            FakeProc.communicate = orig
        assert fp.procs[0].killed, "멈춤 요청에 ssh 를 안 죽였다"
        assert link.push_roster({"format": 1}) == (False, "cancelled") and len(fp.calls) == 1, "멈춘 뒤에 또 띄웠다"


# ── 예약 · 화면 ────────────────────────────────────────────────────────

class _Sig:
    def __init__(self):
        self.cbs = []

    def connect(self, f):
        self.cbs.append(f)

    def emit(self, *a):
        for f in list(self.cbs):
            f(*a)


class FakeLoader:
    made: list = []

    def __init__(self, host, now):
        self.host, self.now = host, now
        self.done, self.finished = _Sig(), _Sig()
        self.running = self.cancelled = False
        FakeLoader.made.append(self)

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running

    def cancel(self):
        self.cancelled = True

    def wait(self, ms=0):
        return True

    def finish(self, res):
        self.running = False
        self.done.emit(res)
        self.finished.emit()


class Sched:
    def __enter__(self):
        self._keep = app_main.LaptopSyncLoader
        app_main.LaptopSyncLoader = FakeLoader
        FakeLoader.made = []
        self.s = app_main.LaptopSyncScheduler(now_fn=lambda: NOW)
        return self.s

    def __exit__(self, *exc):
        app_main.LaptopSyncLoader = self._keep


def test_tick_needs_host_and_runs_one_at_a_time():
    with Env(host=None) as e, Sched() as s:
        s.tick()
        assert FakeLoader.made == [], "호스트가 없는데 ssh 를 띄웠다(배포판 사용자)"
        e.set_host(HOST)
        s.tick()
        assert len(FakeLoader.made) == 1 and FakeLoader.made[0].host == HOST
        s.tick()
        assert len(FakeLoader.made) == 1, "도는 중에 하나 더 띄웠다"
        FakeLoader.made[0].finish(ts.SyncResult())
        assert s._soon.isActive(), "도는 중에 부른 것을 끝난 뒤 다시 돌지 않는다(검토 [하])"


def test_demo_never_reads_host():
    with Env() as e, Sched() as s:
        config.DEMO = True
        assert config.read_laptop_host() is None
        s.tick()
        assert FakeLoader.made == [], "둘러보기에서 ssh 를 띄웠다"
        config.DEMO = False
        assert config.read_laptop_host() == HOST


def test_game_pauses_and_resume_catches_up():
    with Env(), Sched() as s:
        sh = tray.AppShell(_app, laptop_sched=s)
        s.tick()
        app_main.on_game_changed(sh, True)
        assert FakeLoader.made[0].cancelled, "게임이 켜졌는데 도는 주고받기를 안 멈췄다(U1)"
        FakeLoader.made[0].finish(ts.SyncResult(why="cancelled"))
        s.tick()
        assert len(FakeLoader.made) == 1, "게임 중에 주고받았다"
        app_main.on_game_changed(sh, False)
        assert s._soon.isActive(), "게임이 끝났는데 미룬 바퀴를 다시 안 돈다"
        app_main._GAME["on"] = True
        s2 = app_main.LaptopSyncScheduler(now_fn=lambda: NOW)
        s2.tick()
        assert len(FakeLoader.made) == 1, "켤 때 이미 게임 중인데 돌았다(pause 신호가 오기 전)"


def test_clearing_and_shutdown_block_tick():
    with Env(), Sched() as s:
        app_main.CLEARING.add("all")
        s.tick()
        assert FakeLoader.made == []
        app_main.CLEARING.clear()
        s.tick()
        left = s.shutdown(fast=True)
        assert left == [FakeLoader.made[0]] and FakeLoader.made[0].cancelled, "끝낼 때 도는 ssh 를 안 멈췄다"
        s.tick()
        s.request_soon()
        assert len(FakeLoader.made) == 1 and not s._soon.isActive(), "끝낸 뒤에 또 돈다"


def test_synced_only_when_rows_changed_and_cancel_keeps_line():
    with Env(), Sched() as s:
        got = []
        s.synced.connect(got.append)
        s.tick()
        FakeLoader.made[0].finish(ts.SyncResult(got={"changed": 0}))
        assert got == [] and s.last is not None
        keep = s.last
        s.tick()
        FakeLoader.made[1].finish(ts.SyncResult(why="cancelled"))
        assert s.last is keep, "끊긴 바퀴가 상태 줄을 덮었다"
        s.tick()
        FakeLoader.made[2].finish(ts.SyncResult(got={"changed": 3}))
        assert len(got) == 1, "기록이 바뀌었는데 그래프를 다시 읽으라고 안 했다"


def test_window_reloads_graph_and_button_requests_soon():
    calls = []

    class W:
        _ouid, _quitting = "me", False

        def _load_elo(self, ouid):
            calls.append(ouid)
        _on_laptop_synced = app_main.MainWindow._on_laptop_synced
    w = W()
    with Env(), Sched() as s:
        app_main.MainWindow.attach_laptop_sched(w, s)
        s.synced.emit(ts.SyncResult())
        assert calls == ["me"], "기록을 가져왔는데 그래프를 다시 읽지 않았다"
    src = Path(_ROOT, "app_main.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "_on_elo_track_clicked")
    assert "request_soon" in ast.get_source_segment(src, fn), "[따라가기] 를 눌러도 명단을 곧 보내지 않는다"
    main = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "main")
    assert "laptop_sched=LaptopSyncScheduler()" in ast.get_source_segment(src, main), "main 이 셸에 노트북 예약을 안 넘긴다"


def test_shell_attaches_starts_and_shuts_down():
    with Env(), Sched() as s:
        sh = tray.AppShell(_app, laptop_sched=s)
        got = []
        sh.attach_window(type("W", (), {"attach_laptop_sched": lambda self, x: got.append(x)})())
        assert got == [s], "셸이 창에 노트북 예약을 안 붙였다"
        sh.window = None   # 가짜 창은 종료 길을 모른다 — 예약만 잰다
        sh.app = type("A", (), {"quit": lambda self: None, "windowIcon": lambda self: _app.windowIcon()})()
        sh.start(tray_mode=True)
        assert s._first.isActive() and s._timer.isActive(), "셸이 노트북 예약을 시작하지 않았다"
        s.tick()
        sh._tray_timer.stop()
        sh.quit_app()
        assert FakeLoader.made[0].cancelled and not s._timer.isActive(), "종료(quit_app)가 노트북 예약·도는 ssh 를 안 멈췄다"


class _Parent(QWidget):
    def __init__(self, laptop):
        super().__init__()
        self._track_sched = None
        self._laptop_sched = laptop
        self._owner_sched = type("S", (), {"sync": lambda _s, start=False: None})()


def test_about_dialog_laptop_line():
    with Env(host=None) as e, Sched() as s:
        par = _Parent(s)
        dlg = app_main.AboutDialog(par)
        assert dlg.lb_laptop.isHidden(), "호스트가 없는데 노트북 줄이 보인다"
        e.set_host(HOST)
        dlg._refresh_track_row()
        assert not dlg.lb_laptop.isHidden() and "아직" in dlg.lb_laptop.text()
        s.tick()
        FakeLoader.made[0].finish(ts.SyncResult(why="no_ssh"))
        assert "ssh 를 찾지 못했습니다" in dlg.lb_laptop.text(), "바퀴가 끝났는데 열린 창의 줄이 그대로다"
        config.TRACK_HOURLY_ON, config.WEB_DATA, config.NOTICE_ACCEPTED = str(config.TRACK_HOURLY_NOTICE_VERSION), True, config.NOTICE_VERSION
        dlg._refresh_track_row()
        assert "꺼 주세요" in dlg.lb_laptop.text(), "이 PC 토글이 켜졌는데 안내가 없다(U2)"
        config.TRACK_HOURLY_ON = ""
        s.last = ts.SyncResult(export=_export(), push_why="empty")
        dlg._refresh_track_row()
        assert "비어 있어" in dlg.lb_laptop.text()
        dlg.close()
        dlg.deleteLater()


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
