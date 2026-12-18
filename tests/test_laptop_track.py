"""tools/laptop_track.py — 노트북 1시간 수집기(가짜 넥슨 · 네트워크 없음 · 노트북 없음).
임시 폴더 둘(노트북 · 메인 PC)을 두고 명단 → 노트북 바퀴 → 기록 파일 → 메인 PC 가져오기를 흉내 냅니다.

    python tests/test_laptop_track.py
"""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import watchdog  # noqa: E402 — config 보다 먼저(FIFA_NO_CRED)
import config  # noqa: E402
import store  # noqa: E402
import laptop_track as L  # noqa: E402
from test_trackhourly import REF, World  # noqa: E402

NOW = datetime(2026, 12, 9, 5, 52)


@contextlib.contextmanager
def laptop():
    """노트북 흉내 — 데이터 폴더 하나와 그 안 fifa.db 를 config 가 보게."""
    d = Path(tempfile.mkdtemp(prefix="laptop-"))
    keep = (config.DB_PATH, config.WEB_DATA)
    config.DB_PATH, config.WEB_DATA = d / "fifa.db", True
    try:
        yield d
    finally:
        config.DB_PATH, config.WEB_DATA = keep


def _roster(d: Path, accounts, notice=None, fmt=L.FORMAT):
    L.write_atomic(d / L.ROSTER_NAME, {"format": fmt, "updated_at": "x", "accounts": accounts, "season_notice": notice})


def _tick(d, w, now=NOW):
    return L.tick(d, now, sleep=lambda s: None, fetch_rows=w.rows, fetch_person=w.person, fetch_seasons=False)


def _q(path, sql):
    c = sqlite3.connect(str(path))
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_roster_then_round_writes_rows_and_export():
    with laptop() as d:
        w = World()
        w.add("A", 11, rank=300, elo=4400.5)
        # 막지 않았다면: 명단 파일이 없으면 따라가기 0명이라 요청 0 · 줄 0
        state, _ = _tick(d, w)
        assert state == "none" and not w.pages_asked, (state, w.pages_asked)
        _roster(d, [{"ouid": "a", "nickname": "A", "profile_sn": 11}], ["2026-12-24", "2026-10-29"])
        state, note = _tick(d, w)
        assert state == "ok" and note["ok"] == 1 and note["roster"] == "+1 -0", (state, note)
        assert _q(config.DB_PATH, "SELECT ouid, taken_at, elo FROM elo_hourly") == [("a", REF, 4400.5)]
        data, why = L.read_file(d / L.EXPORT_NAME)
        assert why == "ok" and len(data["rows"]) == 1 and len(data["cuts"]) == 10 and data["tracked"][0]["ouid"] == "a", data
        assert data["status"]["state"] == "ok", data["status"]
        c = store.open_db(config.DB_PATH)
        try:
            assert L.load_notice(c) is not None and str(L.load_notice(c)[0]) == "2026-12-24"
        finally:
            c.close()


def test_roster_removes_and_keeps_laptop_nickname():
    with laptop() as d:
        c = store.open_db(config.DB_PATH)
        try:
            with c:
                L.apply_roster(c, {"accounts": [{"ouid": "a", "nickname": "A"}, {"ouid": "b", "nickname": "B"}]}, NOW)
                c.execute("UPDATE elo_track SET nickname = 'A새이름' WHERE ouid = 'a'")   # 노트북이 바뀐 닉네임을 따라감
            with c:
                got = L.apply_roster(c, {"accounts": [{"ouid": "a", "nickname": "A"}]}, NOW)
            assert got == (0, 1), got
            assert [tuple(r) for r in c.execute("SELECT ouid, nickname FROM elo_track")] == [("a", "A새이름")], "메인 PC 옛 닉네임으로 덮으면 안 된다"
        finally:
            c.close()


def test_bad_roster_keeps_previous():
    with laptop() as d:
        w = World()
        w.add("A", 11)
        _roster(d, [{"ouid": "a", "nickname": "A", "profile_sn": 11}])
        _tick(d, w)
        for bad in ("broken", "format"):
            if bad == "broken":
                (d / L.ROSTER_NAME).write_text('{"format": 1, "accounts": [', encoding="utf-8")   # 반쯤 쓴 파일
            else:
                _roster(d, [], fmt=L.FORMAT + 1)                                                  # 모르는 판 — 빈 명단이 실려 와도
            _, note = _tick(d, w)
            assert note.get("roster") == bad, note
            assert _q(config.DB_PATH, "SELECT ouid FROM elo_track") == [("a",)], f"{bad}: 앞 명단이 지워졌다"


def test_import_twice_adds_once_and_follows_backfill():
    with laptop() as d:
        w = World()
        w.add("A", 11)
        _roster(d, [{"ouid": "a", "nickname": "A", "profile_sn": 11}])
        _tick(d, w)
        data, _ = L.read_file(d / L.EXPORT_NAME)
    main = store.open_db(Path(tempfile.mkdtemp(prefix="main-")) / "fifa.db")
    try:
        with main:
            main.execute("INSERT INTO elo_hourly (ouid, taken_at, season_from, elo) VALUES ('z', '2026-12-01T01:00:00', 'x', 1)")
            got = L.import_export(main, data)
        assert got == {"rows_new": 1, "cuts_new": 10, "changed": 11, "bad": 0, "skipped": 0}, got
        with main:
            again = L.import_export(main, data)
        assert again == {"rows_new": 0, "cuts_new": 0, "changed": 0, "bad": 0, "skipped": 0}, again   # 같은 값 덮어쓰기는 바뀜이 아니다
        assert main.execute("SELECT COUNT(*) FROM elo_hourly WHERE ouid = 'z'").fetchone()[0] == 1, "메인 PC 의 다른 줄은 지우지 않는다"
        # 노트북이 나중에 시즌을 소급해 season_from 이 바뀌면 메인 PC 도 따라온다
        data["rows"][0]["season_from"] = "2026-12-05T01:00:00"
        data["cuts"][0]["season_from"] = "2026-12-05T01:00:00"
        with main:
            got = L.import_export(main, data)
        assert got["rows_new"] == 0 and got["changed"] == 2, got   # 소급만 바뀌어도 화면이 다시 읽게(138 ② 2판 [중])
        assert main.execute("SELECT season_from FROM elo_hourly WHERE ouid = 'a'").fetchone()[0] == "2026-12-05T01:00:00"
        assert main.execute("SELECT COUNT(*) FROM elo_cut_hourly WHERE season_from = '2026-12-05T01:00:00'").fetchone()[0] == 1
        # 깨진 한 줄이 나머지를 막지 않는다
        data["rows"].append({"ouid": None, "taken_at": "t"})
        data["rows"].append({"ouid": "b", "taken_at": "2026-12-09T06:00:00", "season_from": REF, "elo": 1.0})
        with main:
            got = L.import_export(main, data)
        assert got["bad"] == 1 and got["rows_new"] == 1, got
    finally:
        main.close()


def test_read_file_reasons_and_atomic_write():
    d = Path(tempfile.mkdtemp(prefix="files-"))
    assert L.read_file(d / "x.json") == (None, "missing")
    (d / "x.json").write_text("[1]", encoding="utf-8")
    assert L.read_file(d / "x.json") == (None, "broken")
    L.write_atomic(d / "x.json", {"format": L.FORMAT + 1})
    assert L.read_file(d / "x.json") == (None, "format")
    L.write_atomic(d / "x.json", {"format": L.FORMAT, "한글": "닉네임"})
    assert L.read_file(d / "x.json")[0]["한글"] == "닉네임"
    assert sorted(p.name for p in d.iterdir()) == ["x.json"], "임시 파일이 남았다"


def test_blocked_three_days_turns_off_and_stays_off():
    with laptop() as d:
        w = World()
        w.add("A", 11)
        w.block_page = 1
        _roster(d, [{"ouid": "a", "nickname": "A", "profile_sn": 11}])
        states = []
        for day in (9, 10, 11, 12):   # 처음 켠 날(9일)은 안 센다(store.card_block_streak) — 그 뒤 사흘
            state, note = _tick(d, w, datetime(2026, 12, day, 5, 52))
            states.append(state)
            if day == 9:
                assert note.get("detail"), note   # 막힘 문구(HTTP 코드)가 로그 줄에 실린다 — 12-17 은 없어서 까닭을 못 갈랐다
        assert states == ["blocked", "blocked", "blocked", "off"], states
        w.block_page = None
        asked = len(w.pages_asked)
        state, note = _tick(d, w, datetime(2026, 12, 13, 5, 52))
        # 막지 않았다면: 막힘이 풀린 날 다시 넥슨에 요청한다 — 멈춤 표시가 그것을 막는다
        assert state == "off" and len(w.pages_asked) == asked, (state, w.pages_asked)
        data, _ = L.read_file(d / L.EXPORT_NAME)
        assert data["off"] == "blocked"
        L.resume(d)
        state, _ = _tick(d, w, datetime(2026, 12, 13, 5, 52))
        assert state == "ok" and len(w.pages_asked) > asked, state


def test_idle_tick_sends_nothing():
    with laptop() as d:
        w = World()
        w.add("A", 11)
        _roster(d, [{"ouid": "a", "nickname": "A", "profile_sn": 11}])
        _tick(d, w)
        n = len(w.pages_asked)
        state, _ = _tick(d, w, datetime(2026, 12, 9, 6, 10))     # 다음 시간의 확인 시작 분 전
        assert state == "idle" and len(w.pages_asked) == n, (state, w.pages_asked)


def test_status_line():
    assert "아직 없습니다" in L.status_line(None, "missing", NOW)
    assert "형식 판" in L.status_line(None, "format", NOW)
    data = {"written_at": "2026-12-09T01:00:00", "rows": [{"taken_at": "2026-12-09T00:00:00"}], "tracked": [{}],
            "status": {"state": "ok", "ok": 1, "total": 1}, "off": None}
    line = L.status_line(data, "ok", datetime(2026, 12, 9, 3, 59))
    assert "2026-12-09T00:00:00" in line and "꺼졌을 수" not in line, line
    assert "꺼졌을 수" in L.status_line(data, "ok", datetime(2026, 12, 9, 4, 1))


def test_build_roster_reads_main_db_and_settings():
    d = Path(tempfile.mkdtemp(prefix="mainpc-"))
    c = store.open_db(d / "fifa.db")
    c.execute("INSERT INTO elo_track (ouid, profile_sn, nickname, added_at) VALUES ('a', 11, 'A', '2026-12-01')")
    c.commit()
    c.close()
    (d / "settings.ini").write_text("[season]\nend=2026-12-24\nstart=2026-10-29\n", encoding="utf-8")
    r = L.build_roster(d / "fifa.db", d / "settings.ini", NOW)
    assert r["accounts"] == [{"ouid": "a", "nickname": "A", "profile_sn": 11}] and r["season_notice"] == ["2026-12-24", "2026-10-29"], r
    assert L.build_roster(d / "fifa.db", d / "없음.ini", NOW)["season_notice"] is None


def test_deploy_files_cover_imports():
    """노트북에는 DEPLOY_FILES 만 갑니다 — --once 가 실제로 부르는 모듈이 그 밖에 있으면 노트북에서 ImportError."""
    code = ("import sys, os; sys.path[:0] = [r'%s', r'%s']; import laptop_track as L; L._prepare_laptop_env(__import__('pathlib').Path(r'%s'));"
            "import trackhourly, trackseason, rankcollect, store, config, predict;"
            "print('\\n'.join(sorted(m.__file__ for m in list(sys.modules.values()) if getattr(m, '__file__', None))))"
            % (ROOT, os.path.join(ROOT, "tools"), tempfile.mkdtemp(prefix="dep-")))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    assert out.returncode == 0, out.stderr
    root = os.path.normcase(ROOT)
    used = {os.path.relpath(p, ROOT).replace("\\", "/") for p in out.stdout.split("\n")
            if p and os.path.normcase(p).startswith(root) and "tests" not in p}
    missing = used - set(L.DEPLOY_FILES)
    assert not missing, f"노트북에 안 보내는 모듈: {sorted(missing)}"
    for rel in L.DEPLOY_FILES:
        assert os.path.exists(os.path.join(ROOT, rel)), rel
    assert "PySide6" not in out.stdout and "shiboken6" not in out.stdout, "노트북 수집기가 Qt 를 끌어온다"


class FakeLaptop:
    """laptop.js 흉내 — 노트북 사용자 폴더를 로컬 폴더 하나로. push · pull 만(exec 는 기록만)."""

    def __init__(self):
        self.home = Path(tempfile.mkdtemp(prefix="laptop-home-"))
        self.calls = []

    def __call__(self, *args, check=True):
        self.calls.append(args)
        rc, out = 0, ""
        if args[0] == "push":
            dst = self.home / args[2]
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(Path(args[1]).read_bytes())
        elif args[0] == "pull":
            src = self.home / args[1]
            if src.exists():
                Path(args[2]).write_bytes(src.read_bytes())
            else:
                rc, out = 1, "원격 파일이 없습니다"
        if check and rc:
            raise SystemExit(out)
        return subprocess.CompletedProcess(args, rc, out, "")


@contextlib.contextmanager
def main_pc(fake):
    d = Path(tempfile.mkdtemp(prefix="mainpc-"))
    keep = (config.DB_PATH, config.SETTINGS_PATH, L._laptop)
    config.DB_PATH, config.SETTINGS_PATH, L._laptop = d / "fifa.db", d / "settings.ini", fake
    try:
        yield d
    finally:
        config.DB_PATH, config.SETTINGS_PATH, L._laptop = keep


def test_commands_roster_status_import_end_to_end():
    fake = FakeLaptop()
    with main_pc(fake) as m:
        c = store.open_db(config.DB_PATH)
        c.execute("INSERT INTO elo_track (ouid, profile_sn, nickname, added_at) VALUES ('a', 11, 'A', '2026-12-01')")
        c.commit()
        c.close()
        assert L.main(["--status"]) == 1, "기록 파일이 없으면 실패 코드"
        assert L.main(["--import"]) == 1
        assert L.main(["--roster"]) == 0
        lap = fake.home / L.LAPTOP_DIR
        assert L.read_file(lap / L.ROSTER_NAME)[0]["accounts"][0]["ouid"] == "a"
        # 노트북 한 바퀴 — 받은 명단으로
        keep = config.DB_PATH
        with laptop():
            w = World()
            w.add("A", 11)
            assert L.tick(lap, NOW, sleep=lambda s: None, fetch_rows=w.rows, fetch_person=w.person, fetch_seasons=False)[0] == "ok"
        config.DB_PATH = keep
        assert L.main(["--status"]) == 0
        assert _q(config.DB_PATH, "SELECT COUNT(*) FROM elo_hourly") == [(0,)], "--status 는 가져오지 않는다"
        assert L.main(["--import"]) == 0
        assert _q(config.DB_PATH, "SELECT ouid, taken_at FROM elo_hourly") == [("a", REF)]


def test_commands_laptop_side_and_deploy():
    d = Path(tempfile.mkdtemp(prefix="laptop-cli-"))
    seen = []
    keep = (L.tick, L.deploy, {k: os.environ.get(k) for k in ("LAPTOP_TRACK_DIR", "FIFA_DATA_DIR", "FIFA_WEB_DATA")})
    L.tick = lambda dd, now: (seen.append(dd), ("ok", {}))[1]
    L.deploy = lambda: seen.append("deploy")
    os.environ["LAPTOP_TRACK_DIR"] = str(d)
    try:
        assert L.main(["--once"]) == 0 and seen == [d], seen
        assert os.environ["FIFA_DATA_DIR"] == str(d) and os.environ["FIFA_WEB_DATA"] == "1"
        assert L.main(["--deploy"]) == 0 and seen[-1] == "deploy"
        L.tick = lambda dd, now: ("off", {"why": "blocked"})
        assert L.main(["--once"]) == 4
        assert L.main(["--resume"]) == 0 and "멈춤을 풀었습니다" in (d / L.LOG_NAME).read_text(encoding="utf-8")
    finally:
        L.tick, L.deploy = keep[0], keep[1]
        for k, v in keep[2].items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_run_loop_once_logs_lock_and_errors():
    import msvcrt
    d = Path(tempfile.mkdtemp(prefix="loop-"))
    log = lambda: (d / L.LOG_NAME).read_text(encoding="utf-8")   # noqa: E731
    assert L.run_loop(d, once=True, tick_fn=lambda dd, now: ("idle", {})) == 0
    assert "idle" not in log(), "확인할 때가 아닌 틱은 로그에 안 남긴다(10분마다 한 줄씩 쌓인다)"
    assert L.run_loop(d, once=True, tick_fn=lambda dd, now: ("ok", {"ok": 1})) == 0 and 'ok {"ok": 1}' in log()
    assert L.run_loop(d, once=True, tick_fn=lambda dd, now: ("idle", {"roster": "+1 -0"})) == 0 and "+1 -0" in log()

    def boom(dd, now):
        raise RuntimeError("넥슨")
    assert L.run_loop(d, once=True, tick_fn=boom) == 0 and "RuntimeError: 넥슨" in log()
    assert L.run_loop(d, once=True, tick_fn=lambda dd, now: ("off", {})) == 4 and "스스로 멈췄습니다" in log()
    with open(d / L.LOCK_NAME, "a+b") as f:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        ran = []
        assert L.run_loop(d, once=True, tick_fn=lambda dd, now: (ran.append(1), ("ok", {}))[1]) == 2 and not ran
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def test_log_without_console():
    d = Path(tempfile.mkdtemp(prefix="log-"))
    keep = sys.stdout
    sys.stdout = None          # pythonw 로 띄우면 이렇다
    try:
        L._log(d, "한 줄")
    finally:
        sys.stdout = keep
    assert "한 줄" in (d / L.LOG_NAME).read_text(encoding="utf-8")


def test_failed_reasons_in_note_and_status_parts():
    with laptop() as d:
        w = World()
        w.add("A", 11)
        _roster(d, [{"ouid": "a", "nickname": "A", "profile_sn": 11}, {"ouid": "b", "nickname": "B", "profile_sn": 12}])
        state, note = _tick(d, w)
        assert note["ok"] == 1 and note["failed"] == ["unranked"], note
        _, note = _tick(d, World(ref="2026-12-09T06:00:00"), datetime(2026, 12, 9, 6, 52))
    data = {"written_at": "2026-12-09T01:00:00", "rows": [], "tracked": [], "status": {"state": "cap", "ok": 0, "total": 2},
            "off": "blocked"}
    line = L.status_line(data, "ok", datetime(2026, 12, 9, 1, 30))
    assert "마지막 바퀴 cap 0/2" in line and "스스로 멈춤(blocked)" in line, line
    data.update(status=None, off=None)
    line = L.status_line(data, "ok", datetime(2026, 12, 9, 1, 30))
    assert "마지막 바퀴" not in line and "멈춤" not in line, line


def test_laptop_call_failure_and_missing_file():
    keep = L.subprocess.run
    L.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 255, "", "ssh: connect to host laptop: timed out")
    try:
        try:
            L._laptop("push", "x", "y")
        except SystemExit as e:
            assert "timed out" in str(e)
        else:
            raise AssertionError("노트북 호출 실패가 조용히 지나갔다")
        assert L._laptop("exec", check=False).returncode == 255
        data, why = L._pull_export(Path(tempfile.mkdtemp()))
        assert data is None and "연결하지 못했습니다" in why, why
        L.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "원격 파일이 없습니다")
        assert L._pull_export(Path(tempfile.mkdtemp())) == (None, "missing")
        L.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
        assert L._laptop("exec").returncode == 0
    finally:
        L.subprocess.run = keep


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
    raise SystemExit(main())
