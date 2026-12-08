"""노트북 1시간 수집기 — 137 따라가기 1시간 기록을 늘 켜 둔 노트북에서만 받습니다(개발 PC 전용 · 배포판 밖).

2026-12-09 사용자: 메인 PC 는 24시간 켜져 있지 않으니 노트북에서만 쌓는다. 노트북은 24시간 켜져 있고 게임도 24시간 켜져 있다.
앱을 통째로 깔지 않고, 앱과 **같은 받기 코드**(`trackhourly.run` · `trackseason`)를 창 없이 돌립니다. 받는 규칙·하루 상한·막힘·
시즌 가르기가 앱과 어긋나지 않게 하려는 것입니다. 게임 중에도 돕니다(137 U4 · 게임 감시에 잇지 않음).
11-06 게임 강제 종료 같은 일이 노트북에서 나면 이것부터 의심합니다(`laptop.js exec -- "Stop-ScheduledTask ..."` · 아래 TASK_NAME).

| 명령 | 어디서 | 하는 일 |
|---|---|---|
| `--run` | 노트북(작업 스케줄러 · pythonw) | 10분마다 한 틱: 명단 파일 반영 → `trackhourly.probe` → 한 바퀴 → 내보낼 파일 다시 쓰기 |
| `--roster` | 메인 PC | 진짜 fifa.db 의 따라가기 명단과 settings 시즌 공지를 파일로 만들어 노트북에 보냄 |
| `--import` | 메인 PC | 노트북 기록 파일을 가져와 진짜 fifa.db 에 더함(같은 계정·기준 시각은 노트북 값으로 덮음 — 노트북이 정본) |
| `--status` | 메인 PC | 노트북 기록 파일의 상태 한 줄 |
| `--deploy` | 메인 PC | 소스 보내기 → 패키지 확인 → 작업 등록(로그온 때 켜짐) → 다시 켜기. 임시값을 고쳤으면 이것만 다시 |
| `--resume` | 노트북 | 막힘이 사흘 이어져 스스로 멈춘 것을 풂(`laptop.js exec` 로) |

노트북 DB 를 네트워크로 열지 않습니다. 오가는 것은 파일 둘(명단 · 기록)이고, 둘 다 임시 이름으로 다 쓴 뒤 바꿔 놓습니다.
파일 형식은 138 초안(ROADMAP "## 12-02" ④)과 같게 둡니다. 나중에 앱 안 연동(조각 ②)이 같은 파일을 읽습니다.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORMAT = 1                                  # 파일 형식 판 — 모르는 판은 읽지 않는다
ROSTER_NAME = "track_roster.json"           # 메인 PC 가 쓰고 노트북이 읽는다
EXPORT_NAME = "track_export.json"           # 노트북이 쓰고 메인 PC 가 읽는다
LOG_NAME = "laptop_track.log"
LOCK_NAME = "laptop_track.lock"
EXPORT_DAYS = 60                            # 기록 파일에 담는 날수 — 메인 PC 가 이보다 오래 안 가져오면 그 앞은 노트북 DB 에만 남는다
STALE_H = 3                                 # 마지막 바퀴가 이보다 오래면 "꺼졌을 수 있음"
LAPTOP_DIR = "AppData/Local/fifa-laptop-track"   # 노트북 사용자 폴더 기준 — 데이터 · 소스(src) · 로그
TASK_NAME = "FifaLaptopTrack"
ON_AT_KEY = "laptop_track_on_at"            # trade_state — 처음 켠 날(막힘 사흘 판정 기준 · should_turn_off)
OFF_KEY = "laptop_track_off"                # trade_state — 스스로 멈춘 사유(있으면 --run 이 돌지 않는다)
NOTICE_KEY = "laptop_track_notice"          # trade_state — 명단 파일에 실려 온 시즌 공지 [종료일, 시작일]
LAPTOP_JS = Path.home() / ".claude" / "tools" / "laptop.js"
# 노트북에 보내는 소스 — `test_laptop_track.test_deploy_files_cover_imports` 가 --run 의 실제 import 와 대조한다
DEPLOY_FILES = ("config.py", "store.py", "ranker.py", "rankcollect.py", "trackhourly.py", "trackseason.py", "predict.py",
                "seasons.py", "matchtime.py", "models.py", "stats.py", "teamcolor.py", "xgmodel.py", "xg_grid.py", "analysis.py", "habits.py",
                "tools/laptop_track.py")
PACKAGES = ("requests", "python-dotenv", "orjson")


def _prepare_laptop_env(data_dir: Path) -> None:
    """config 를 import 하기 전에 — 노트북 전용 폴더 · 자격 증명 안 건드림 · 웹 데이터 켬(이 도구는 그것만 한다)."""
    os.environ["FIFA_DATA_DIR"] = str(data_dir)
    os.environ["FIFA_NO_CRED"] = "1"
    os.environ["FIFA_WEB_DATA"] = "1"


# ---- 파일 ---------------------------------------------------------------------------------------------------------

def write_atomic(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_file(path: Path) -> tuple[dict | None, str]:
    """(내용, 사유) — 사유: ok · missing · broken · format."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError):
        return None, "broken"
    if not isinstance(data, dict):
        return None, "broken"
    if data.get("format") != FORMAT:
        return None, "format"
    return data, "ok"


# ---- 노트북 쪽 ----------------------------------------------------------------------------------------------------

def _state_get(conn, key):
    row = conn.execute("SELECT value FROM trade_state WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def _state_set(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)", (key, value))


def apply_roster(conn: sqlite3.Connection, roster: dict, now: datetime) -> tuple[int, int]:
    """명단 파일 → 노트북 `elo_track`. 없는 계정은 더하고 명단에 없는 계정은 뺍니다. 이미 있는 계정은 그대로 둡니다
    (노트북이 닉네임 바뀜을 따라가 고친 값이 메인 PC 의 옛 닉네임에 덮이지 않게). 시즌 공지도 같이 둡니다. (더함, 뺌)."""
    accounts = [a for a in roster.get("accounts") or [] if isinstance(a, dict) and a.get("ouid")]
    want = {str(a["ouid"]): a for a in accounts}
    have = {r[0] for r in conn.execute("SELECT ouid FROM elo_track")}
    added = removed = 0
    for ouid, a in want.items():
        if ouid not in have:
            conn.execute("INSERT INTO elo_track (ouid, profile_sn, nickname, added_at) VALUES (?, ?, ?, ?)",
                         (ouid, a.get("profile_sn"), a.get("nickname"), now.isoformat(timespec="seconds")))
            added += 1
    for ouid in have - set(want):
        conn.execute("DELETE FROM elo_track WHERE ouid = ?", (ouid,))
        removed += 1
    notice = roster.get("season_notice")
    _state_set(conn, NOTICE_KEY, json.dumps(notice if isinstance(notice, list) and len(notice) == 2 else None))
    return added, removed


def load_notice(conn):
    """노트북에 둔 시즌 공지 → (종료일, 시작일) date 쌍 또는 None(`trackhourly.planned_end` 의 notice)."""
    from datetime import date
    try:
        v = json.loads(_state_get(conn, NOTICE_KEY) or "null")
        return (date.fromisoformat(v[0]), date.fromisoformat(v[1])) if v else None
    except (TypeError, ValueError, IndexError):
        return None


def build_export(conn: sqlite3.Connection, now: datetime, days: int = EXPORT_DAYS) -> dict:
    import trackhourly
    since = (now - timedelta(days=days)).isoformat(timespec="seconds")
    rows = [dict(r) for r in conn.execute(
        "SELECT ouid, taken_at, season_from, elo, rank, team_value, win, draw, lose FROM elo_hourly WHERE taken_at >= ?", (since,))]
    cuts = [dict(r) for r in conn.execute(
        "SELECT taken_at, rank, season_from, elo FROM elo_cut_hourly WHERE taken_at >= ?", (since,))]
    tracked = [dict(r) for r in conn.execute("SELECT ouid, nickname, profile_sn FROM elo_track ORDER BY added_at, ouid")]
    return {"format": FORMAT, "written_at": now.isoformat(timespec="seconds"), "rows": rows, "cuts": cuts,
            "tracked": tracked, "status": trackhourly.load_status(conn), "off": _state_get(conn, OFF_KEY)}


def tick(data_dir: Path, now: datetime, *, sleep=time.sleep, cancel=lambda: False, fetch_rows=None, fetch_person=None,
         fetch_seasons=True) -> tuple[str, dict]:
    """한 틱 — (상태, 기록할 것). 상태: off(스스로 멈춤) · idle(확인할 때가 아님) · 그 밖엔 `RunResult.state`.
    앱의 `TrackHourlyLoader.run` 과 같은 순서입니다(그쪽을 고치면 여기도)."""
    import config
    import rankcollect
    import store
    import trackhourly
    conn = store.open_db(config.DB_PATH)
    note: dict = {}
    try:
        if _state_get(conn, OFF_KEY):
            return "off", {"why": _state_get(conn, OFF_KEY)}
        if _state_get(conn, ON_AT_KEY) is None:
            _state_set(conn, ON_AT_KEY, now.isoformat(timespec="seconds"))
            conn.commit()
        roster, why = read_file(data_dir / ROSTER_NAME)
        if roster is not None:
            with conn:
                a, r = apply_roster(conn, roster, now)
            if a or r:
                note["roster"] = f"+{a} -{r}"
        elif why != "missing":
            note["roster"] = why          # 깨졌거나 모르는 판 — 앞 명단 그대로
        state = "idle"
        if trackhourly.probe(now, trackhourly.load_ref_state(conn)):
            tracked = trackhourly.load_tracked(conn)
            if not tracked:
                state = "none"
            else:
                ends = rankcollect.load_season_ends(config.DB_PATH, refresh=fetch_seasons)
                res = trackhourly.run(conn, tracked, now, ends=ends, fetch_rows=fetch_rows, fetch_person=fetch_person,
                                      planned_end=trackhourly.planned_end(load_notice(conn), ends), sleep=sleep, cancel=cancel)
                state = res.state
                note.update(ref=res.ref, ok=res.ok, total=res.total, cuts=res.cuts, req=len(res.requests))
                if res.failed:
                    note["failed"] = sorted(set(res.failed.values()))
                if res.state == "blocked" and trackhourly.should_turn_off(conn, _state_get(conn, ON_AT_KEY) or ""):
                    _state_set(conn, OFF_KEY, "blocked")
                    conn.commit()
                    state = "off"
                    note["why"] = "blocked"
        if state != "idle" or note:
            write_atomic(data_dir / EXPORT_NAME, build_export(conn, now))
        return state, note
    finally:
        conn.close()


def _log(data_dir: Path, text: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {text}\n"
    try:
        with open(data_dir / LOG_NAME, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    if sys.stdout is not None:
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
        except (OSError, ValueError):
            pass


def run_loop(data_dir: Path, *, once: bool = False, tick_fn=None) -> int:
    import msvcrt
    import config
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / LOCK_NAME, "a+b") as lock:   # 프로세스가 죽으면 잠금도 풀린다
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            _log(data_dir, "이미 돌고 있어 끝냅니다")
            return 2
        _log(data_dir, f"시작 · 틱 {config.TRACK_TICK_S}초 · 확인 시작 {config.TRACK_PROBE_FROM_MIN}분 · 하루 상한 {config.TRACK_DAILY_CAP}")
        if not once:
            time.sleep(config.TRACK_FIRST_S)
        while True:
            try:
                state, note = (tick_fn or tick)(data_dir, datetime.now())
            except Exception as e:  # noqa: BLE001 — 한 틱의 실패가 수집기를 끝내지 않는다(다음 틱이 다시)
                state, note = "error", {"exc": f"{type(e).__name__}: {e}"}
            if state != "idle" or note:
                _log(data_dir, f"{state} {json.dumps(note, ensure_ascii=False)}")
            if state == "off":
                _log(data_dir, "스스로 멈췄습니다 — 메인 PC 에서 --resume 으로 풉니다")
                return 4
            if once:
                return 0
            time.sleep(config.TRACK_TICK_S)


def resume(data_dir: Path) -> None:
    import config
    import store
    conn = store.open_db(config.DB_PATH)
    try:
        with conn:
            conn.execute("DELETE FROM trade_state WHERE key = ?", (OFF_KEY,))
            _state_set(conn, ON_AT_KEY, datetime.now().isoformat(timespec="seconds"))
    finally:
        conn.close()


# ---- 메인 PC 쪽 ---------------------------------------------------------------------------------------------------

def build_roster(main_db: Path, settings_path: Path, now: datetime) -> dict:
    """진짜 fifa.db 를 읽기 전용으로 열어 따라가기 명단 + settings 의 시즌 공지(QSettings ini 꼴 [season] end·start)."""
    import configparser
    conn = sqlite3.connect(f"file:{main_db.as_posix()}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        accounts = [dict(r) for r in conn.execute("SELECT ouid, nickname, profile_sn FROM elo_track ORDER BY added_at, ouid")]
    finally:
        conn.close()
    notice = None
    cp = configparser.ConfigParser()
    try:
        cp.read(settings_path, encoding="utf-8")
        end, start = cp.get("season", "end", fallback=""), cp.get("season", "start", fallback="")
        if end and start:
            notice = [end, start]
    except (configparser.Error, OSError):
        pass
    return {"format": FORMAT, "updated_at": now.isoformat(timespec="seconds"), "accounts": accounts, "season_notice": notice}


def import_export(conn: sqlite3.Connection, data: dict) -> dict:
    """노트북 기록 → 메인 PC fifa.db. 같은 (계정, 기준 시각)·(기준 시각, 순위)는 노트북 값으로 덮습니다 — 시즌 소급(`season_from`)이
    노트북에서 나중에 바뀌어도 따라오게. 메인 PC 의 다른 줄은 지우지 않습니다. 트랜잭션은 부르는 쪽이."""
    before_h = conn.execute("SELECT COUNT(*) FROM elo_hourly").fetchone()[0]
    before_c = conn.execute("SELECT COUNT(*) FROM elo_cut_hourly").fetchone()[0]
    bad = 0
    for r in data.get("rows") or []:
        try:
            conn.execute(
                "INSERT INTO elo_hourly (ouid, taken_at, season_from, elo, rank, team_value, win, draw, lose) "
                "VALUES (:ouid, :taken_at, :season_from, :elo, :rank, :team_value, :win, :draw, :lose) "
                "ON CONFLICT (ouid, taken_at) DO UPDATE SET season_from = excluded.season_from, elo = excluded.elo, "
                "rank = excluded.rank, team_value = excluded.team_value, win = excluded.win, draw = excluded.draw, lose = excluded.lose",
                {k: r.get(k) for k in ("ouid", "taken_at", "season_from", "elo", "rank", "team_value", "win", "draw", "lose")})
        except (sqlite3.IntegrityError, AttributeError):
            bad += 1      # 한 줄이 깨져도 나머지는 넣는다
    for c in data.get("cuts") or []:
        try:
            conn.execute(
                "INSERT INTO elo_cut_hourly (taken_at, rank, season_from, elo) VALUES (:taken_at, :rank, :season_from, :elo) "
                "ON CONFLICT (taken_at, rank) DO UPDATE SET season_from = excluded.season_from, elo = excluded.elo",
                {k: c.get(k) for k in ("taken_at", "rank", "season_from", "elo")})
        except (sqlite3.IntegrityError, AttributeError):
            bad += 1
    return {"rows_new": conn.execute("SELECT COUNT(*) FROM elo_hourly").fetchone()[0] - before_h,
            "cuts_new": conn.execute("SELECT COUNT(*) FROM elo_cut_hourly").fetchone()[0] - before_c, "bad": bad}


def status_line(data: dict | None, why: str, now: datetime) -> str:
    if data is None:
        return {"missing": "노트북 기록 파일이 아직 없습니다", "broken": "노트북 기록 파일을 읽지 못했습니다",
                "format": "노트북 기록 파일의 형식 판을 모릅니다(수집기와 이 PC 의 판이 다릅니다)"}.get(why, why)
    st = data.get("status") or {}
    last = max((r.get("taken_at") or "" for r in data.get("rows") or []), default="")
    parts = [f"파일 {data.get('written_at')}", f"마지막 기록 {last or '없음'}", f"기록 {len(data.get('rows') or [])}줄",
             f"따라가기 {len(data.get('tracked') or [])}명"]
    if st:
        parts.append(f"마지막 바퀴 {st.get('state')} {st.get('ok')}/{st.get('total')}")
    if data.get("off"):
        parts.append(f"스스로 멈춤({data['off']})")
    try:
        if now - datetime.fromisoformat(str(data.get("written_at"))) > timedelta(hours=STALE_H):
            parts.append(f"{STALE_H}시간 넘게 새 파일이 없습니다 — 꺼졌을 수 있습니다")
    except ValueError:
        pass
    return " · ".join(parts)


def _laptop(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["node", str(LAPTOP_JS), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and p.returncode != 0:
        raise SystemExit(f"[FAIL] laptop.js {args[0]}: {(p.stdout + p.stderr).strip()[-400:]}")
    return p


def _pull_export(tmpdir: Path) -> tuple[dict | None, str]:
    local = tmpdir / EXPORT_NAME
    p = _laptop("pull", f"{LAPTOP_DIR}/{EXPORT_NAME}", str(local), check=False)
    if p.returncode != 0:
        return None, "missing" if "없" in (p.stdout + p.stderr) else f"노트북에 연결하지 못했습니다: {(p.stdout + p.stderr).strip()[-200:]}"
    return read_file(local)


def deploy() -> None:
    # 소스는 scp 로 — laptop.js push 는 내용을 명령줄에 실어서 100KB 넘는 파일(config.py 등)이 윈도우 명령줄 한도에 걸렸다(12-09).
    # 노트북 쪽 경로가 영문이라 한글 경로 문제는 없다. 이 PC 쪽은 ROOT 에서 상대 경로로 넘긴다.
    _laptop("exec", "--", f"New-Item -ItemType Directory -Force \"$env:USERPROFILE\\{LAPTOP_DIR.replace('/', chr(92))}\\src\\tools\" | Out-Null")
    for rel in DEPLOY_FILES:
        p = subprocess.run(["scp", "-q", rel, f"laptop:{LAPTOP_DIR}/src/{rel}"], cwd=str(ROOT), capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            raise SystemExit(f"[FAIL] scp {rel}: {p.stderr.strip()[-300:]}")
    print(f"[OK] 소스 {len(DEPLOY_FILES)}개")
    pk = " ".join(PACKAGES)
    p = _laptop("exec", "--", f"python -m pip install --user --disable-pip-version-check --no-warn-script-location -q {pk} 2>$null; "
                "python -c \"import requests, dotenv, orjson; print('packages-ok')\"", check=False)
    if "packages-ok" not in p.stdout:   # pip 경고가 표준 오류로 나와 종료 코드만으로는 못 가른다 — 실제 import 로 판정
        raise SystemExit(f"[FAIL] 패키지: {(p.stdout + p.stderr).strip()[-300:]}")
    print("[OK] 패키지")
    src = f"$env:USERPROFILE\\{LAPTOP_DIR.replace('/', chr(92))}\\src"
    ps = (f"$py = (Get-Command python).Source; $pyw = Join-Path (Split-Path $py) 'pythonw.exe'; if (-not (Test-Path $pyw)) {{ $pyw = $py }}; "
          f"$a = New-ScheduledTaskAction -Execute $pyw -Argument ('\"' + \"{src}\\tools\\laptop_track.py\" + '\" --run') -WorkingDirectory \"{src}\"; "
          "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
          "$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
          "-MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5); "
          "$pr = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive; "
          f"Register-ScheduledTask -TaskName {TASK_NAME} -Action $a -Trigger $t -Settings $s -Principal $pr -Force | Out-Null; "
          f"Stop-ScheduledTask -TaskName {TASK_NAME} -ErrorAction SilentlyContinue; Start-Sleep 2; Start-ScheduledTask -TaskName {TASK_NAME}; "
          f"Start-Sleep 3; (Get-ScheduledTask -TaskName {TASK_NAME}).State")
    print("[OK] 작업 " + _laptop("exec", "--", ps).stdout.strip())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="노트북 1시간 수집기(머리말 표)")
    g = ap.add_mutually_exclusive_group(required=True)
    for flag in ("--run", "--once", "--resume", "--roster", "--import", "--status", "--deploy"):
        g.add_argument(flag, action="store_true")
    args = ap.parse_args(argv)
    if args.run or args.once or args.resume:
        data_dir = Path(os.environ.get("LAPTOP_TRACK_DIR") or (Path.home() / LAPTOP_DIR))
        _prepare_laptop_env(data_dir)
        sys.path.insert(0, str(ROOT))
        if args.resume:
            resume(data_dir)
            _log(data_dir, "멈춤을 풀었습니다")
            return 0
        return run_loop(data_dir, once=args.once)
    sys.path.insert(0, str(ROOT))
    import config
    if args.deploy:
        deploy()
        return 0
    with tempfile.TemporaryDirectory() as td:
        if args.roster:
            roster = build_roster(config.DB_PATH, config.SETTINGS_PATH, datetime.now())
            local = Path(td) / ROSTER_NAME
            write_atomic(local, roster)
            _laptop("push", str(local), f"{LAPTOP_DIR}/{ROSTER_NAME}")
            print(f"[OK] 명단 {len(roster['accounts'])}명 · 시즌 공지 {roster['season_notice']} 를 노트북에 보냈습니다")
            return 0
        data, why = _pull_export(Path(td))
        if args.status or data is None:
            print(status_line(data, why, datetime.now()))
            return 0 if data is not None else 1
        import store
        conn = store.open_db(config.DB_PATH)
        try:
            with conn:
                got = import_export(conn, data)
        finally:
            conn.close()
        print(f"[OK] 가져옴 · 새 기록 {got['rows_new']}줄 · 새 컷 {got['cuts_new']}줄 · 못 읽은 줄 {got['bad']}")
        print(status_line(data, why, datetime.now()))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
