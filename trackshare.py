"""노트북 1시간 기록 주고받기(138) — 파일 둘(명단 · 기록)의 형식과 읽고 쓰기, 가져오기, 주고받는 길(`SshLink`), 한 바퀴 `sync`.

계산과 파일만 다루고 화면은 모릅니다. 노트북 수집기(`tools/laptop_track.py`)와 메인 PC 앱(`app_main.LaptopSyncLoader`)이 같이 씁니다.
**모듈 맨 위에서 이 저장소의 다른 모듈을 import 하지 않습니다** — 노트북 수집기는 config 를 import 하기 전에 환경 변수를 정해야 해서,
이 모듈을 먼저 불러도 config 가 따라 올라오면 안 됩니다.

| 무엇 | 규칙 |
|---|---|
| 명단 `track_roster.json` | 메인 PC 만 씁니다. `{"format", "updated_at", "accounts": [{ouid, nickname, profile_sn}], "season_notice": [끝, 시작] \\| null}` |
| 기록 `track_export.json` | 노트북만 씁니다. `{"format", "written_at", "rows", "cuts", "tracked", "status", "off", "season_notice"}` |
| 쓰기 | 늘 임시 이름으로 다 쓴 뒤 바꿔 놓습니다. 읽는 쪽은 정한 이름만 읽습니다 |
| 가져오기 | 노트북 값이 정본입니다(같은 계정·기준 시각이면 덮음 · `season_from` 소급을 따라오게). 이 PC 에만 있는 줄은 지우지 않습니다. 지운 시각(`CLEARED_KEY`) 이하의 줄은 거릅니다(2판 [상]2 — 안 그러면 [기록 지우기] 뒤 60일치가 되살아납니다) |
| 명단 보내기 | 해시를 두지 않고 노트북 기록 파일의 `tracked`·`season_notice` 와 견줍니다(2판 [상]3 — 복원으로 해시가 같이 돌아가면 어긋남이 안 보입니다). 받기가 실패하면 보내지 않고, 빈 명단은 보내지 않습니다(2판 [상]1 — 노트북 명단을 다 지웁니다) |
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

FORMAT = 1                                  # 파일 형식 판 — 모르는 판은 읽지 않는다
ROSTER_NAME = "track_roster.json"           # 메인 PC 가 쓰고 노트북이 읽는다
EXPORT_NAME = "track_export.json"           # 노트북이 쓰고 메인 PC 가 읽는다
CLEARED_KEY = "track_hourly_cleared_at"     # trade_state — 이 PC 에서 1시간 기록을 지운 시각(가져오기가 그 이하 줄을 거른다)
LAPTOP_DIR = "AppData/Local/fifa-laptop-track"   # 노트북 사용자 폴더 기준 — 수집기의 데이터 · 소스(src) · 로그 · 파일 둘
STALE_H = 3                                 # 기록 파일이 이보다 오래면 "꺼졌을 수 있음"(OneDrive 를 쓰게 되면 동기화 지연보다 길게)

WHY_TEXT = {"missing": "노트북 기록 파일이 아직 없습니다", "broken": "노트북 기록 파일을 읽지 못했습니다",
            "format": "노트북 기록 파일의 형식 판을 모릅니다(수집기와 이 PC 의 판이 다릅니다)",
            "no_ssh": "ssh 를 찾지 못했습니다(Windows 설정 › 선택적 기능 › OpenSSH 클라이언트)",
            "timeout": "노트북 응답이 너무 늦어 끊었습니다", "cancelled": "멈췄습니다"}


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


# ---- 명단 ---------------------------------------------------------------------------------------------------------

def notice_list(pair) -> list | None:
    """(종료일, 시작일) date 쌍 → 파일에 싣는 ISO 문자열 [끝, 시작] · 없으면 None."""
    if not pair:
        return None
    try:
        end, start = pair
        return [end.isoformat() if isinstance(end, date) else str(end), start.isoformat() if isinstance(start, date) else str(start)]
    except (TypeError, ValueError):
        return None


def build_roster(conn: sqlite3.Connection, notice_pair, now: datetime) -> dict:
    accounts = [{"ouid": r[0], "nickname": r[1], "profile_sn": r[2]}
                for r in conn.execute("SELECT ouid, nickname, profile_sn FROM elo_track ORDER BY added_at, ouid")]
    return {"format": FORMAT, "updated_at": now.isoformat(timespec="seconds"), "accounts": accounts,
            "season_notice": notice_list(notice_pair)}


def roster_differs(roster: dict, export: dict | None) -> bool:
    """노트북이 들고 있는 명단(기록 파일의 tracked · season_notice)이 이 PC 명단과 다른가. 견주는 것은 계정 번호 집합과 공지뿐입니다
    (닉네임은 노트북이 바뀜을 따라가 고치고, updated_at 은 매번 달라서). 기록 파일이 없으면 다릅니다."""
    if export is None:
        return True
    mine = {str(a.get("ouid")) for a in roster.get("accounts") or []}
    theirs = {str(a.get("ouid")) for a in export.get("tracked") or [] if isinstance(a, dict)}
    if mine != theirs:
        return True
    return "season_notice" not in export or export.get("season_notice") != roster.get("season_notice")


# ---- 가져오기 -----------------------------------------------------------------------------------------------------

def mark_cleared(conn: sqlite3.Connection, now: datetime) -> None:
    """1시간 기록을 지웠다 — 그 시각 이하의 노트북 줄은 다시 가져오지 않는다. 트랜잭션은 부르는 쪽이."""
    conn.execute("INSERT OR REPLACE INTO trade_state (key, value) VALUES (?, ?)", (CLEARED_KEY, now.isoformat(timespec="seconds")))


def import_export(conn: sqlite3.Connection, data: dict) -> dict:
    """노트북 기록 → 이 PC fifa.db. → {rows_new, cuts_new, changed(덮어쓴 줄 포함), bad, skipped(지운 시각 이하)}. 트랜잭션은 부르는 쪽이."""
    row = conn.execute("SELECT value FROM trade_state WHERE key = ?", (CLEARED_KEY,)).fetchone()
    floor = str(row[0]) if row and row[0] else ""
    before_h = conn.execute("SELECT COUNT(*) FROM elo_hourly").fetchone()[0]
    before_c = conn.execute("SELECT COUNT(*) FROM elo_cut_hourly").fetchone()[0]
    before_t = conn.total_changes
    bad = skipped = 0
    for r in data.get("rows") or []:
        try:
            if floor and str(r.get("taken_at") or "") <= floor:
                skipped += 1
                continue
            conn.execute(
                "INSERT INTO elo_hourly (ouid, taken_at, season_from, elo, rank, team_value, win, draw, lose) "
                "VALUES (:ouid, :taken_at, :season_from, :elo, :rank, :team_value, :win, :draw, :lose) "
                "ON CONFLICT (ouid, taken_at) DO UPDATE SET season_from = excluded.season_from, elo = excluded.elo, "
                "rank = excluded.rank, team_value = excluded.team_value, win = excluded.win, draw = excluded.draw, lose = excluded.lose "
                "WHERE elo_hourly.season_from IS NOT excluded.season_from OR elo_hourly.elo IS NOT excluded.elo "
                "OR elo_hourly.rank IS NOT excluded.rank OR elo_hourly.team_value IS NOT excluded.team_value "
                "OR elo_hourly.win IS NOT excluded.win OR elo_hourly.draw IS NOT excluded.draw OR elo_hourly.lose IS NOT excluded.lose",
                {k: r.get(k) for k in ("ouid", "taken_at", "season_from", "elo", "rank", "team_value", "win", "draw", "lose")})
        except (sqlite3.IntegrityError, AttributeError):
            bad += 1      # 한 줄이 깨져도 나머지는 넣는다
    for c in data.get("cuts") or []:
        try:
            if floor and str(c.get("taken_at") or "") <= floor:
                skipped += 1
                continue
            conn.execute(
                "INSERT INTO elo_cut_hourly (taken_at, rank, season_from, elo) VALUES (:taken_at, :rank, :season_from, :elo) "
                "ON CONFLICT (taken_at, rank) DO UPDATE SET season_from = excluded.season_from, elo = excluded.elo "
                "WHERE elo_cut_hourly.season_from IS NOT excluded.season_from OR elo_cut_hourly.elo IS NOT excluded.elo",
                {k: c.get(k) for k in ("taken_at", "rank", "season_from", "elo")})
        except (sqlite3.IntegrityError, AttributeError):
            bad += 1
    return {"rows_new": conn.execute("SELECT COUNT(*) FROM elo_hourly").fetchone()[0] - before_h,
            "cuts_new": conn.execute("SELECT COUNT(*) FROM elo_cut_hourly").fetchone()[0] - before_c,
            "changed": conn.total_changes - before_t, "bad": bad, "skipped": skipped}


def status_line(data: dict | None, why: str, now: datetime, stale_h: float = STALE_H) -> str:
    if data is None:
        return WHY_TEXT.get(why, why)
    st = data.get("status") or {}
    last = max((r.get("taken_at") or "" for r in data.get("rows") or []), default="")
    parts = [f"파일 {data.get('written_at')}", f"마지막 기록 {last or '없음'}", f"기록 {len(data.get('rows') or [])}줄",
             f"따라가기 {len(data.get('tracked') or [])}명"]
    if st:
        parts.append(f"마지막 바퀴 {st.get('state')} {st.get('ok')}/{st.get('total')}")
    if data.get("off"):
        parts.append(f"스스로 멈춤({data['off']})")
    try:
        if now - datetime.fromisoformat(str(data.get("written_at"))) > timedelta(hours=stale_h):
            parts.append(f"{stale_h:g}시간 넘게 새 파일이 없습니다. 꺼졌을 수 있습니다")
    except ValueError:
        pass
    return " · ".join(parts)


# ---- 주고받는 길 --------------------------------------------------------------------------------------------------

class SshLink:
    """ssh·scp 로 노트북 폴더와 파일 둘을 주고받습니다. 예외는 올리지 않고 (내용, 사유)·(성공, 사유)로 돌려줍니다.
    `cancel()` 은 도는 ssh 프로세스를 죽입니다(종료·지우기가 시간 제한만큼 기다리지 않게 · 검토 [중]).
    로컬 쪽 경로는 cwd 를 임시 폴더로 두고 상대 이름만 넘깁니다(scp 가 `C:` 를 원격 호스트로 읽고, 한글 경로도 피하려고)."""

    def __init__(self, host: str, remote_dir: str, work_dir: Path, *, timeout_s: float = 60, connect_s: int = 10,
                 popen=subprocess.Popen):
        self.host, self.remote_dir, self.work_dir = host, remote_dir.strip("/"), Path(work_dir)
        self.timeout_s, self.connect_s, self._popen = timeout_s, connect_s, popen
        self._lock = threading.Lock()
        self._proc = None
        self._cancelled = False

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            p = self._proc
        if p is not None:
            try:
                p.kill()
            except OSError:
                pass

    def _opts(self) -> list[str]:
        return ["-o", "BatchMode=yes", "-o", f"ConnectTimeout={self.connect_s}"]

    def _run(self, args: list[str], cwd: Path) -> tuple[int, str]:
        """→ (종료 코드, 출력). 코드 -1 = ssh 없음 · -2 = 시간 초과 · -3 = 멈춤."""
        with self._lock:
            if self._cancelled:
                return -3, ""
            try:
                p = self._popen(args, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except FileNotFoundError:
                return -1, ""
            except OSError as e:
                return 1, str(e)
            self._proc = p
        try:
            out, _ = p.communicate(timeout=self.timeout_s)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            return -2, ""
        finally:
            with self._lock:
                self._proc = None
        if self._cancelled:
            return -3, ""
        return p.returncode, out or ""

    @staticmethod
    def _why(code: int, out: str) -> str:
        if code == -1:
            return "no_ssh"
        if code == -2:
            return "timeout"
        if code == -3:
            return "cancelled"
        return "노트북에 연결하지 못했습니다: " + (out.strip().splitlines() or [""])[-1][:200]

    def _remote_win(self, name: str) -> str:
        return "$env:USERPROFILE\\" + self.remote_dir.replace("/", "\\") + "\\" + name

    def pull_export(self) -> tuple[dict | None, str]:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(self.work_dir)) as td:
            code, out = self._run(["scp", "-q", *self._opts(), f"{self.host}:{self.remote_dir}/{EXPORT_NAME}", EXPORT_NAME], Path(td))
            if code != 0:
                if code > 0 and ("No such file" in out or "not found" in out.lower()):
                    return None, "missing"
                return None, self._why(code, out)
            return read_file(Path(td) / EXPORT_NAME)

    def push_roster(self, roster: dict) -> tuple[bool, str]:
        """임시 이름으로 보낸 뒤 노트북에서 바꿔 놓습니다(노트북이 반쯤 온 명단을 읽지 않게)."""
        self.work_dir.mkdir(parents=True, exist_ok=True)
        tmp_name = ROSTER_NAME + ".tmp"
        with tempfile.TemporaryDirectory(dir=str(self.work_dir)) as td:
            write_atomic(Path(td) / tmp_name, roster)
            code, out = self._run(["scp", "-q", *self._opts(), tmp_name, f"{self.host}:{self.remote_dir}/{tmp_name}"], Path(td))
            if code != 0:
                return False, self._why(code, out)
            ps = (f"Move-Item -Force -LiteralPath \"{self._remote_win(tmp_name)}\" -Destination \"{self._remote_win(ROSTER_NAME)}\"")
            code, out = self._run(["ssh", *self._opts(), self.host, "powershell", "-NoProfile", "-Command", ps], Path(td))
            if code != 0:
                return False, self._why(code, out)
        return True, "ok"


# ---- 한 바퀴 ------------------------------------------------------------------------------------------------------

@dataclass
class SyncResult:
    why: str = "ok"               # 받기 사유(ok · missing · broken · format · no_ssh · timeout · cancelled · 연결 실패 글)
    export: dict | None = None
    got: dict = field(default_factory=dict)     # import_export 결과
    pushed: bool = False
    push_why: str = ""            # 보내기 사유 — 빈 명단이면 "empty"
    accounts: int = 0             # 이 PC 명단 수


def sync(conn: sqlite3.Connection, link, notice_pair, now: datetime) -> SyncResult:
    """받기 → 더하기(한 트랜잭션) → 견주기 → 다르면 보내기. 예외는 DB 오류만 올라갑니다(부르는 쪽이 받습니다)."""
    res = SyncResult()
    export, why = link.pull_export()
    res.export, res.why = export, why
    if export is not None:
        with conn:
            res.got = import_export(conn, export)
    roster = build_roster(conn, notice_pair, now)
    res.accounts = len(roster["accounts"])
    if export is None and why != "missing":
        return res                      # 견줄 것이 없다 — 보내지 않는다(2판 [상]3)
    if not roster["accounts"]:
        res.push_why = "empty"          # 2판 [상]1 — 빈 명단은 노트북 명단을 다 지운다
        return res
    if roster_differs(roster, export):
        res.pushed, res.push_why = link.push_roster(roster)
    return res
