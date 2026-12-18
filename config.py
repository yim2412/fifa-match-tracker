"""앱 설정 — API 키 로드와 상수."""
from __future__ import annotations

import os
import shutil
import sys
import time
from datetime import date, datetime
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

# 화면에 보이는 이름 — FIFA·FC ONLINE 상표를 화면에서 뺐다(2026-10-02, notice.UNOFFICIAL).
# 데이터 폴더·exe·설치 AppId·릴리스 첨부·저장소 이름은 예전 그대로 — 바꾸면 기존 데이터·업데이트가 끊긴다.
APP_NAME = "감독모드 전적 분석"
OWNER_CARD_COMBO_CHARS = 18   # 선수로 구단주 찾기 카드 콤보 폭(글자 수)
SQUAD_OVR_MIN_GAMES = 10   # 내 스쿼드 OVR — 11장을 다 아는 판이 이보다 적으면 값을 안 낸다(백필 초반 몇 판이 시즌 값처럼 보이지 않게)
TC_GRID_COLS = 4     # 팀컬러 고르기 격자 칸 수(81 — 피드백 13)
APP_VERSION = "v3.22.1"
DATA_DIR_NAME = "피파전적관리"  # 폴더명이라 공백 없이 — APP_NAME 과 별개로 둔다

# 아직 빈 메뉴 — 왼쪽 메뉴에 안 보이고 열리지도 않는다(2.1.1 "랭커" 묶음을 14단계에 자리만 잡고 16·17단계가 다 뺐다 —
# 새 메뉴의 자리만 먼저 잡을 때 이름을 넣고 빌더는 _build_pending_page). 남아 있으면 배포판을 안 만든다
# (tools/release.py preflight_problems) — 빈 페이지를 내보내지 않게.
HIDDEN_NAV_UNTIL_READY: tuple[str, ...] = ()


def _root() -> Path:
    """개발 중에는 소스 폴더, exe로 묶이면 exe 옆 폴더."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


ROOT = _root()


def asset_path(name: str) -> Path:
    """소스에 같이 들어있는 정적 리소스(app_icon.ico 등)를 찾는다.

    DATA_DIR(사용자 데이터: DB·캐시·.env)과는 다른 개념 — exe 로 묶으면
    이런 리소스는 exe 옆이 아니라 sys._MEIPASS(onedir 은 exe 옆 _internal 폴더)에
    들어가므로 ROOT 를 그대로 쓰면 못 찾는다. spec 파일의
    datas 에 넣어둔 것과 짝이 맞아야 한다.
    """
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass) / name
    return ROOT / name


# 둘러보기(96 O2) — `app_main` 맨 위가 `--demo` 를 보고 세운다(`demo.prepare` — 데이터 폴더도 그때 임시 폴더로). config 는 sys.argv 를
# 읽지 않는다(테스트·check_api·tools 와 엮이지 않게). 켜지면 실제 키·스위치를 env 와 무관하게 끄고(아래 "둘러보기면 끈다"),
# .env 는 읽지도 쓰지도 않는다(_save_env · _read_env_disk). 재할당하지 않는다.
DEMO_VAR = "FIFA_DEMO"
DEMO = os.getenv(DEMO_VAR, "").strip() == "1"
DEMO_SEED = 2026         # 지어낸 경기 — 같은 날이면 같은 자료(demodata.generate)
DEMO_MATCHES = 300
DEMO_OPPONENTS = 40
DEMO_DAYS = 40           # 오늘에서 거꾸로 — 앞 절반은 끝난 시즌, 뒤 절반은 진행 중 시즌
INTRO_SEEN_KEY = "app/intro_seen"   # settings.ini — 처음 켤 때 소개(96 O3)를 본 표시(app_main.intro_needed)


def _data_dir() -> Path:
    """데이터(키·DB·캐시)가 사는 곳.

    소스 폴더에 두면 exe 로 묶었을 때 exe 옆을 보게 돼 DB 가 둘로 갈라진다
    (실제로 겪었다 — exe 가 조용히 빈 DB 를 새로 만들었다). 실행 방식과
    무관한 고정 위치에 두고, 어느 쪽으로 켜든 같은 데이터를 본다.
    """
    override = os.getenv("FIFA_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return _default_data_dir()


def _default_data_dir() -> Path:
    """FIFA_DATA_DIR 을 보지 않은 기본 위치 — 자격 증명 판정(cred_allowed)이 이것과 견준다(109 J8: 스크래치 폴더가 진짜 키를 덮지 않게)."""
    base = os.getenv("LOCALAPPDATA")  # 윈도우 표준 앱 데이터 위치
    if base:
        return Path(base) / DATA_DIR_NAME
    return Path.home() / f".{DATA_DIR_NAME}"  # 윈도우가 아닐 때


DATA_DIR = _data_dir()
CACHE_DIR = DATA_DIR / ".cache"
# 창 크기·위치·마지막 메뉴·시즌 — QSettings 를 레지스트리 대신 이 ini 로(데이터 폴더를 지우면 같이 사라진다)
SETTINGS_PATH = DATA_DIR / "settings.ini"
DB_PATH = DATA_DIR / "fifa.db"  # 조회한 경기 누적 — API는 약 한 달 지난 경기를 버린다(store.py 머리말)


def _migrate_from_source() -> list[str]:
    """예전에 소스 폴더에 두던 파일을 공용 폴더로 한 번만 옮긴다.

    복사가 아니라 이동 — 복사하면 양쪽이 따로 쌓여서 갈라진다.
    공용 폴더에 이미 있으면 그쪽이 정본이므로 건드리지 않는다.
    """
    moved = []
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        for name in (".env", "fifa.db", "fifa.db-wal", "fifa.db-shm", ".cache"):
            src, dst = ROOT / name, DATA_DIR / name
            if src.exists() and not dst.exists():
                shutil.move(str(src), str(dst))
                moved.append(name)
    except Exception:
        pass  # 이관 실패가 앱 실행을 막으면 안 된다
    return moved


MIGRATED = [] if DEMO else _migrate_from_source()   # 둘러보기는 소스 폴더 .env 를 데모 폴더로 옮기지 않는다

ENV_PATH = DATA_DIR / ".env"
# 자격 증명 판정(cred_allowed)의 "기본 위치" — FIFA_DATA_DIR 로 옮긴 폴더(스크래치·서버 시험)도, 테스트가 ENV_PATH 만 바꾼 것도 기본이 아니다
DEFAULT_ENV_PATH = _default_data_dir() / ".env"
API_KEY_VAR = "NEXON_API_KEY"


def _read_env_disk() -> dict | None:
    # import 때 API_KEY 를 정하는 자리가 부르므로 이 위치에 둔다(정의를 뒤에 두면 NameError)
    if DEMO:
        return None   # 모르는 상태 — 부르는 쪽이 전부 "아무것도 안 함 · 끈 쪽" 으로 받는다
    try:
        return dotenv_values(ENV_PATH, encoding="utf-8-sig") if ENV_PATH.exists() else {}
    except (OSError, UnicodeError, ValueError):
        return None


# ── API 키 보관(109 ② C · J5·J8) — Windows 자격 증명 관리자(ctypes · 새 패키지 없음) ──────────────────────────────
# 자격 증명 관리자는 Windows 사용자마다 하나라 FIFA_DATA_DIR 을 모른다. 그래서 기본 위치의 .env 일 때만 건드린다(cred_allowed).
# 이름은 고정 하나 — 지문을 넣지 않는다(제거기 .iss 가 같은 이름을 다시 계산하지 않게).
CRED_TARGET = "피파전적관리/NEXON_API_KEY"
NO_CRED_VAR = "FIFA_NO_CRED"   # 1 이면 자격 증명을 읽지도 쓰지도 않는다 — 테스트 공통 머리(tests/watchdog.py)가 준다


def cred_allowed() -> bool:
    """이 프로세스가 지금 자격 증명 관리자를 건드려도 되나 — 둘러보기 · 기본 위치가 아닌 .env · FIFA_NO_CRED=1 이면 안 된다.
    쓸 때마다 그 시점의 ENV_PATH 로 판정한다(테스트가 ENV_PATH 만 임시로 바꾼 채 save_api_key 를 부르는 길)."""
    if DEMO or os.getenv(NO_CRED_VAR, "").strip() == "1":
        return False
    try:
        return Path(ENV_PATH) == Path(DEFAULT_ENV_PATH)
    except (TypeError, ValueError):
        return False


def _cred_api():
    """(CREDENTIALW 구조체 정의, advapi32) — Windows 가 아니면 OSError."""
    if sys.platform != "win32":
        raise OSError("자격 증명 관리자는 Windows 에만 있습니다")
    import ctypes
    from ctypes import wintypes

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    adv.CredWriteW.restype = wintypes.BOOL
    adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    adv.CredReadW.restype = wintypes.BOOL
    adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    adv.CredDeleteW.restype = wintypes.BOOL
    adv.CredFree.argtypes = [ctypes.c_void_p]
    adv.CredFree.restype = None
    return CREDENTIALW, adv


_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2   # 이 PC 의 이 사용자에게만 — 로밍 안 함
_ERROR_NOT_FOUND = 1168


def _cred_read(target: str | None = None) -> str:
    """저장된 키 — 없으면 ""(정상). 못 읽으면 OSError(그 PC 에서 API 가 막혔거나 실패)."""
    import ctypes
    CREDENTIALW, adv = _cred_api()
    ptr = ctypes.POINTER(CREDENTIALW)()
    if not adv.CredReadW(target or CRED_TARGET, _CRED_TYPE_GENERIC, 0, ctypes.byref(ptr)):
        err = ctypes.get_last_error()
        if err == _ERROR_NOT_FOUND:
            return ""
        raise OSError(f"CredReadW 실패({err})")
    try:
        cred = ptr.contents
        raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize) if cred.CredentialBlobSize else b""
        return raw.decode("utf-8", errors="replace").strip()
    finally:
        adv.CredFree(ptr)


def _cred_write(value: str, target: str | None = None) -> bool:
    """키를 쓴다 — 성공하면 True. 실패는 조용히 False(호출부가 .env 로 둔다)."""
    try:
        import ctypes
        CREDENTIALW, adv = _cred_api()
        blob = value.encode("utf-8")
        buf = (ctypes.c_ubyte * max(1, len(blob))).from_buffer_copy(blob or b"\0")
        cred = CREDENTIALW()
        cred.Type = _CRED_TYPE_GENERIC
        cred.TargetName = target or CRED_TARGET
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = _CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = "NEXON_API_KEY"
        return bool(adv.CredWriteW(ctypes.byref(cred), 0))
    except Exception:
        return False


def _cred_delete(target: str | None = None) -> bool:
    """키를 지운다 — 원래 없었어도 True. 실패는 조용히 False."""
    try:
        import ctypes
        _, adv = _cred_api()
        if adv.CredDeleteW(target or CRED_TARGET, _CRED_TYPE_GENERIC, 0):
            return True
        return ctypes.get_last_error() == _ERROR_NOT_FOUND
    except Exception:
        return False


def _resolve_key() -> tuple[str, str]:
    """(키, 상태) — .env 의 줄(디스크)이 있으면 그것, 없을 때만 자격 증명. 상태: ok(키 있음) · none(없음) · fail(읽지 못함).
    os.environ 은 보지 않는다 — 업데이트 설치기가 물려준 환경의 옛 값이 새 자격 증명을 덮지 않게(M59).
    자격 증명을 안 쓰는 자리(cred_allowed 거짓)는 옛 동작 그대로 .env 만 보고, .env 를 못 읽어도 빈 값이다."""
    if DEMO:
        return "", "none"   # _read_env_disk 가 둘러보기에서 일부러 None 이라 그보다 먼저(M71)
    vals = _read_env_disk()
    use_cred = cred_allowed()
    if vals is None:
        return "", ("fail" if use_cred else "none")
    env_key = (vals.get(API_KEY_VAR) or "").strip()
    if env_key:
        return env_key, "ok"
    if not use_cred:
        return "", "none"
    try:
        stored = _cred_read()
    except OSError:
        return "", "fail"
    return (stored, "ok") if stored else ("", "none")


if not DEMO:
    load_dotenv(ENV_PATH)
API_KEY, KEY_STATE = _resolve_key()   # 둘 다 재할당 전역 — 다른 모듈은 config.API_KEY · config.KEY_STATE 로 읽는다(모듈 경유)

# 중앙 서버(docs/CENTRAL_SERVER.md 11절 · 1단계 ⓐ — 숨은 스위치, 화면·안내 변화 없음). 비면 지금과 같다(직접).
# 설치 ID 는 서버 모드일 때만 만든다(install_id()) — 서버를 안 쓰는 사람에게 식별자가 생기지 않게.
SERVER_URL_VAR = "FIFA_SERVER_URL"
INSTALL_ID_VAR = "FIFA_INSTALL_ID"
SERVER_URL = os.getenv(SERVER_URL_VAR, "").strip()

# 넥슨 웹(데이터센터) 페이지 읽기 — 오픈API 에 없는 랭킹·팀가치·시즌표·선수 능력치.
# 오픈API 약관 밖이라 **기본 꺼짐**이고, 첫 실행 안내 창(또는 [정보])에서 사용자가 켠다
# (.env 의 FIFA_WEB_DATA=1). 끄면 ranker·playerinfo·seasons 가 요청 없이 WebDataOff 계열 예외를 던진다.
# CDN 이미지(images.py)는 페이지가 아니라 정적 파일이라 여기 안 묶는다.
# set_web_data 가 재할당한다 — 다른 모듈은 config.WEB_DATA 로 읽는다.
WEB_DATA_VAR = "FIFA_WEB_DATA"
WEB_DATA = os.getenv(WEB_DATA_VAR, "0").strip() == "1"
WEB_DATA_OFF_MSG = "넥슨 홈페이지 데이터 읽기가 꺼져 있습니다. [정보]에서 켤 수 있습니다"

# 이용 안내 동의 — 첫 실행 때 받는다. notice.py 의 글을 실질적으로 바꾸면 NOTICE_VERSION 을
# 올려 이미 동의한 사람에게도 다시 보인다. v0.3.0 까지는 안내 없이 웹 데이터가 켜져 있었고
# .env 에 이 값이 없으므로, 그 사람들도 업데이트 뒤 한 번 보게 된다.
NOTICE_VAR = "FIFA_NOTICE"
NOTICE_VERSION = 21  # 21 = 137 따라가기 1시간 기록(따로 켜는 토글 · 확인 창이 그 기능의 동의 · NOTICE_COLLECT_ONLY_FROM 은 그대로) · 20 = 3.15.2 켤 때 내 계정 확인(108 C)을 뺀 문장 · 19 = 3.15.1 같은 OVR 비교 자료 받기(122 · 랭킹 수집 안 따로 켜는 토글) · 18 = 3.14.1 [전술 보기]를 누를 때 랭커의 저장 전술 읽기(110 ④) · 17 = 3.13.1 [스펙업 순서] 탭을 연 동안 후보 카드의 시세·능력치 자동 읽기(121) · 16 = 3.10.1 API 키를 Windows 자격 증명 관리자에(109 C) · 2 =1.1.1 랭킹 수집·ELO 기록 안내 · 3 = 1.3.1 고른 구단주 ELO 를 하루 한 번 이어서 기록
#                     4 = 1.4.1 거래 기록(키 주인 것) · 가계부용 시세 자동 읽기
#                     5 = 2.1.1 축구장 칩의 카드 정보(시세·급여·OVR) 자동 읽기 · 랭커 픽(16단계) — 최종 문구는 17단계 공개 직전
#                     6 = 2.3.1 다른 구단주의 사람별 값(프로필 번호만)을 그 시즌 동안 — 슈챔 연속(55 에서 '상위 20 연속' 으로 바로잡음)·최고점·첫 챔스(U1)
#                     7 = 2.5.1 포지션 특성 — 상위 TRAIT_TOP 명의 카드 특성·코치(스쿼드메이커)와 201~500위 경기
#                     8 = 2.6.1 표 칸 그림 — 구단·팀컬러 엠블럼·국기·특성 아이콘·시즌 배지를 넥슨 이미지 서버에서 받는다(수집과 무관)
#                     9 = 2.9.1 내 계정 경기마다 상대의 그날 순위 구간을 그 시즌 동안 붙인다(N23 — 랭킹 수집을 켠 사람만)
#                    10 = 2.10.1 구단주 분포 — 1~3000위 150명의 최근 1000판을 내 키로 받아 이름 없는 구단주별 요약(랭킹 수집 + 따로 켠 사람만)
#                    11 = 2.11.1 시즌 뒤 내 계정 최종 순위 한 번 확인(B8 예측 되짚기) · 구단주 요약에 미드필더·수비수 자리의 공격·수비 값(C4) — 둘 다 랭킹 수집이 켜져야
#                    12 = 2.12.1 카드 정보 자동 채우기(51단계 — 따로 켠 사람만 · 랭킹 수집과 무관)
#                    13 = 2.12.2 다른 구단주의 챔피언스 이상 판수(추정 범위)를 그 시즌 동안(57 ⓪ — 보상 100판당 · 랭킹 수집을 켠 사람만)
#                    14 = 2.13.1 경기 목록의 상대 점수(보여 주기만) · 내 스쿼드 특성(내 닉네임을 스쿼드메이커에) · [정보 › 저장 공간] · 넥슨 페이지 열기
#                    15 = 3.10.1 내 계정을 정해 두면 켤 때 그 계정의 새 경기를 오픈API 에 확인(108 C — 홈페이지에는 안 묻는다)
# 옛 동의로 계속 써도 되는 가장 낮은 버전 — 이보다 낮으면 처음 동의(빈 칸)로, 이상이면 창을 보일 때 다시 묻기만.
# 안내를 또 올릴 땐 "옛 동의자가 모르는 새 기록이 그 사이에 생겼나"로 판단해 고친다(새 기록만 아래처럼 따로 막는다).
NOTICE_BASE_VERSION = 2
TRACK_NOTICE_VERSION = 3   # 따라가기 기록(elo_track 계정의 하루 ELO)은 이 버전 동의 뒤부터
PRICE_NOTICE_VERSION = 4   # 가계부용 시세 자동 읽기(PriceLoader)는 이 버전 동의 뒤부터 — 사용자가 연 [시세] 탭은 그대로
CHIP_NOTICE_VERSION = 5    # 축구장 칩의 카드 정보 자동 읽기(CardInfoLoader)는 이 버전 동의 뒤부터
RANKER_PICK_NOTICE_VERSION = 5  # 랭커 픽(상위 랭커 경기를 오픈API 로 받기)은 이 버전 동의 뒤부터
META_NOTICE_VERSION = 6    # 랭킹 수집의 사람별 표(rank.db run_open·elo_season·champ_watch · 55 fc_season)는 이 버전 동의 뒤부터 — 익명 집계는 그 전부터
TRAIT_NOTICE_VERSION = 7   # 포지션 특성(스쿼드메이커 읽기 · 201~500 경기)은 이 버전 동의 뒤부터
OPP_RANK_NOTICE_VERSION = 9   # 상대 순위 구간(rank.db match_opp_rank — 내 경기마다 상대의 그날 순위 구간)은 이 버전 동의 뒤부터
OWNER_DIST_NOTICE_VERSION = 10   # 구단주 분포(49단계 · ownerdist.py)는 이 버전 동의 뒤부터
CARD_BACKFILL_NOTICE_VERSION = 12   # 카드 정보 자동 채우기(51단계 · cardcollect.py)는 이 버전 동의 뒤부터
FC_GAMES_NOTICE_VERSION = 13   # 사람별 챔스 이상 판수(rank.db fc_games — 57 ⓪)는 이 버전 동의 뒤부터(사람별 관문 6 과 따로 — N23 꼴)
# 57 K3 경기 목록의 상대 점수(그날 수집 원본에서 꺼내 보여 주기만 — 저장 안 함)는 이 버전 동의 뒤부터
OPP_SCORE_NOTICE_VERSION = 14
# 15 = 108 C 켤 때 내 계정의 새 경기 확인. 3.15.2 에서 기능을 뺐고(사용자 — 켤 때는 검색 화면) 안내 20 에서 그 문장을 지웠습니다.
# 번호는 옛 동의 기록을 읽을 때 뜻을 남기려고 둡니다
STARTUP_CHECK_NOTICE_VERSION = 15
# 121 [스펙업 순서] 탭의 홈페이지 자동 읽기(선수 페이지 · 시뮬레이터 · 팀컬러 목록)는 이 버전 동의 뒤부터(U12)
SPECUP_NOTICE_VERSION = 17
# 110 ④ 저장 전술(tactics.py)은 이 버전 동의 뒤부터
TACTIC_NOTICE_VERSION = 18
# 122 같은 OVR 비교 자료(squadcmp.py)는 이 버전 동의 뒤부터. 조각 ①② 동안은 99 로 닫아 두었다가 조각 ③(3.15.1)에서 19 로 열었다.
# NOTICE_VERSION 보다 크면 [정보] 의 토글과 저장 공간 줄도 숨긴다(squad_cmp_open)
SQUAD_CMP_NOTICE_VERSION = 19
# 137 따라가기 1시간 기록의 위험 문구 판 — NOTICE_ACCEPTED 가 아니라 .env TRACK_HOURLY_ON 과 견준다(R12 · 토글의 확인 창이 동의 · U7).
# 이 기능의 위험 문구가 실제로 바뀔 때만 올린다(N13). 올리면 켜 둔 사람도 꺼진 것으로 보고 [정보] 에 "안내가 바뀌어 꺼졌습니다"
TRACK_HOURLY_NOTICE_VERSION = 1
MY_TRAIT_NOTICE_VERSION = 14   # 57 K12 내 스쿼드 특성(내 닉네임을 스쿼드메이커에 보낸다 · fifa.db my_traits)은 이 버전 동의 뒤부터
# 이 버전 이상 동의자에게 남은 바뀐 점은 랭킹 수집을 켠 사람에게만 해당한다 — 수집을 끈 사람에겐 다시 묻지 않고,
# 수집을 켤 때 묻는다(32단계 U6). 수집과 무관한 안내를 또 올리면 이 값도 같이 올린다 — 8 이 그렇다(그림은 수집과 무관하게
# 모두에게 해당 · 2026-10-11 사용자: 2~7 동의자 전원에게 한 번 다시 묻는다).
# 예외 — 12(카드 정보 자동 채우기)는 수집과 무관한데도 안 올렸다: 따로 켜는 토글이라, 수집을 끈 사람은 그 토글을 누를 때
# 안내 12 를 묻는다(51단계 5판 · AboutDialog._on_card_toggled). 올리면 토글을 안 켤 사람까지 업그레이드 때 창을 본다.
# 두 번째 예외 — 14(57 · 2.13.1)도 안 올렸다(U7 사용자 "추천대로"): 새로 모으는 것(상대 점수 보여 주기 · 내 특성)은 수집을 켠 사람
# 몫이고, 수집과 무관한 바뀐 글은 버튼 자리([정보 › 저장 공간])와 넥슨 페이지 열기 안내뿐이라 모두에게 다시 묻지 않는다.
# 15(108 C · 3.10.1)는 수집과 무관해 올렸다(U6 사용자 "추천대로") — 켤 때 요청이 새로 생기는 것이라 수집을 끈 2~14 동의자에게도 묻는다.
# 16(109 C · 3.10.1 · API 키 보관 위치)도 수집과 무관해 올렸다 — 수집을 끈 15 동의자에게도 묻는다.
# 17(121 스펙업 순서)은 수집 몫이라 여기서 멈춘다 — 후보가 랭킹 수집 스냅숏에서 나와 수집을 끈 사람은 받을 카드가 없다(U9 · 켤 때 묻는다).
# 18(110 ④ 저장 전술)도 수집 몫이다 — 수집을 끈 사람에게는 [전술 보기] 단추가 안 켜진다(U7).
# 19(122 같은 OVR 비교 자료)도 수집 몫이다 — 수집을 켠 사람만 쓰는 토글이다(122 U8).
NOTICE_COLLECT_ONLY_FROM = 16
try:
    NOTICE_ACCEPTED = int(os.getenv(NOTICE_VAR, "0").strip() or 0)
except ValueError:
    NOTICE_ACCEPTED = 0
# 브라우저인 척하지 않고 앱 이름을 밝힌다. 2026-10-02 실측: 이 UA 로도 네 페이지가
# 브라우저 UA 와 같은 바이트로 응답했다. UA 를 아예 비우면 playerinfo 가 500 이다.
# 저장소 주소는 여기 한 줄 — 설치기(.iss 의 RepoUrl)는 test_release 가 이 값과 대조한다.
REPO_SLUG = "yim2412/fifa-match-tracker"
REPO_URL = f"https://github.com/{REPO_SLUG}"
WEB_USER_AGENT = f"FifaMatchTracker/{APP_VERSION.lstrip('v')} (+{REPO_URL})"

# 새 버전 알림 — 켤 때 한 번 GitHub 최신 릴리스 태그를 읽는다(GitHub 에 IP 가 남는다).
# 트레이에 상주하면 UPDATE_CHECK_EVERY_H 마다 다시. 끄려면 .env 에 FIFA_UPDATE_CHECK=0.
# 끄면 시즌 종료일 공지(같은 응답에 실림 — 1.3.1)도 못 받아 예측이 최근 시즌 길이로 추정한다.
UPDATE_CHECK = os.getenv("FIFA_UPDATE_CHECK", "1").strip() != "0"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPO_SLUG}/releases/latest"
RELEASES_URL = f"{REPO_URL}/releases/latest"
ISSUE_NEW_URL = f"{REPO_URL}/issues/new"   # [정보] [문제 알리기] — 작성 화면만 연다(84 H1)
UPDATE_CHECK_EVERY_H = 6            # 트레이에 상주하는 동안 다시 확인하는 간격(켤 때 한 번은 그대로)
UPDATE_ON_SHOW_MIN = 10             # 트레이에서 창을 열 때도 확인 — 마지막 확인 뒤 이만큼 지났을 때만(74)
UPDATE_ON_CLICK_MIN_S = 10          # 왼쪽 아래 버전 칸을 눌러 지금 확인(75 U10) — 연달아 눌러도 GitHub 에 매번 묻지 않게

# 트레이 상주(tray.py · 1.1.1)
TRAY_WAIT_S = 60                    # --tray 로 부팅 직후 트레이가 아직 없을 때 기다리는 한도
TRAY_POLL_S = 5                     # 그동안 트레이를 다시 보는 간격
TRAY_RETRY_MIN = 1                  # 동의가 필요해 창을 못 띄우는 동안 트레이를 다시 보는 간격
RELEASE_AFTER_HIDE_MIN = 30         # 창을 숨긴 지 이만큼 지나면 경기 기록을 메모리에서 내려놓는다 · 다시 열 때 대시보드로(74)
RELEASE_RETRY_MIN = 5               # 그때 검색·수집 중이면 이만큼 뒤에 다시
FAST_QUIT_WAIT_S = 1                # 윈도우 종료·로그오프 때 작업을 기다리는 합계 — 길면 "종료를 막고 있습니다"
# [정보 › 저장 공간](57 K9) — 지우기 전 쓰는 쪽이 멈추기를 기다리는 합계(작업 스레드에서 · 넘으면 안 지우고 "다시"). 가장 긴 것이
# 특성 로더의 요청 하나(TRAIT_TIMEOUT_S + 2) · 거래·랭커 기록 12초 — 그보다 넉넉히
CLEAR_HALT_WAIT_S = 30
# 내 기록 백업·복원(109 J9 · storage.py) — 임시 이름 무늬(켤 때 쓸어 지운다 · 데이터 폴더 안), 여유 공간, 압축·복사 단위
BACKUP_TMP_PREFIXES = ("restore-", "backup-")   # 데이터 폴더 안 임시 파일 `<접두어>*.tmp*`
BACKUP_PART_SUFFIX = ".part"                    # zip 을 다 쓰기 전 이름(끝나면 이름 바꾸기)
BACKUP_SPACE_MARGIN = 64 * 1024 * 1024          # 필요한 바이트에 더하는 여유(SQLite 보조 파일·zip 머리말·다른 프로그램)
BACKUP_ZIP_LEVEL = 6                            # deflate 단계 — 실측은 tests/test_storage 의 압축률 줄(아래 docs)
BACKUP_COPY_CHUNK = 1 << 20                     # 풀기·쓰기 단위 — 이만큼마다 취소를 본다
# SQLite backup 한 걸음(페이지) — -1 = 한 번에 전부. 나눠 하면 걸음 사이에 다른 연결이 fifa.db 에 쓸 때마다 SQLite 가 처음부터
# 다시 복사해, 수집 예약이 쓰는 동안 백업이 끝나지 않을 수 있다(109 ②-2 리뷰 · test_backup_finishes_while_another_connection_writes).
# 대신 복사 도중에는 취소를 못 듣고(앞뒤로만) zip 쓰기에서 덩어리마다 듣는다
BACKUP_PAGES_PER_STEP = -1
QUIT_REQUEST_WAIT_S = 15            # --quit(제거기)이 떠 있던 실행본이 끝나기를 기다리는 한도
SINGLE_WAIT_OLD_S = 60            # 앞 실행본이 끝나는 중이면(업데이트 뒤 재실행) 이만큼까지 기다린다
# 테스트·여러 개 띄워 보기용 — FIFA_SINGLE_INSTANCE=0 이면 한 번만 실행 장치를 끈다
SINGLE_INSTANCE = os.getenv("FIFA_SINGLE_INSTANCE", "1").strip() != "0"


# 넥슨 홈페이지 요청 — 한 프로세스 안 동시 요청 상한(ranker.web_get 의 세마포어). 수집·팀컬러·검색·선수 카드가 같이 쓴다.
RANK_MAX_CONCURRENT = 8
RANK_PAGE_TIMEOUT_S = 10

# 랭킹 1만 명 수집(rankcollect.py) — 기본 꺼짐. 넥슨 웹 데이터(WEB_DATA)가 꺼져 있으면 켜져 있어도 잠긴다.
# set_rank_collect 가 재할당한다 — 다른 모듈은 config.RANK_COLLECT 로 읽는다.
RANK_COLLECT_VAR = "FIFA_RANK_COLLECT"
RANK_COLLECT = os.getenv(RANK_COLLECT_VAR, "0").strip() == "1"
# 수집을 켤 때마다 새 시각(set_rank_collect) — 사람별 표가 "끈 사이를 건너 이어진 것"으로 읽히지 않게(rankcollect.person_epoch)
RANK_COLLECT_ON_AT_VAR = "FIFA_RANK_COLLECT_ON_AT"
# 구단주 분포(49단계) — 값은 켠 시각(초까지 · 빈 값 = 꺼짐). 켜기가 "서비스 단계 키다"라는 자가 신고다 — 개발 키 오신고·연속 실패
# 판정은 이 시각 이후 시작한 바퀴만 센다(키를 바꾸면 꺼지고, 다시 켜면 새로 센다). 날짜로 재면 키를 바꿔 같은 날 다시 켤 때
# 옛 키의 그날 요청이 새 키 누적에 섞여 개발 키가 서비스 키로 보인다(③a 리뷰). _OFF 는 앱이 스스로 끈 사유(devkey|fail|key — 사용자가 끄면 빈 값).
# set_owner_dist 가 재할당한다 — 다른 모듈은 config.OWNER_DIST_ON 으로 읽는다.
OWNER_DIST_VAR = "FIFA_OWNER_DIST"
OWNER_DIST_OFF_VAR = "FIFA_OWNER_DIST_OFF"
OWNER_DIST_ON = os.getenv(OWNER_DIST_VAR, "").strip()
OWNER_DIST_OFF = os.getenv(OWNER_DIST_OFF_VAR, "").strip()
# 카드 정보 자동 채우기(51단계 U5) — 구단주 분포와 같은 꼴: 값은 켠 시각(빈 값 = 꺼짐) · _OFF 는 스스로 끈 사유(blocked — 사용자가 끄면 빈 값).
# 랭킹 수집과 무관하다(카드 정보는 사람과 이어지지 않는다). set_card_backfill 이 재할당한다 — 다른 모듈은 config.CARD_BACKFILL_ON 으로 읽는다.
CARD_BACKFILL_VAR = "FIFA_CARD_BACKFILL"
CARD_BACKFILL_OFF_VAR = "FIFA_CARD_BACKFILL_OFF"
CARD_BACKFILL_ON = os.getenv(CARD_BACKFILL_VAR, "").strip()
CARD_BACKFILL_OFF = os.getenv(CARD_BACKFILL_OFF_VAR, "").strip()
# 같은 OVR 비교 자료(122) — 구단주 분포와 같은 꼴: 값은 켠 시각(빈 값 = 꺼짐 · 켜기가 "서비스 단계 키" 자가 신고) · _OFF 는 스스로 끈 사유
# (devkey|key|blocked). 끄면 받은 선발을 바로 지운다. set_squad_cmp 가 재할당한다 — 다른 모듈은 config.SQUAD_CMP_ON 으로 읽는다.
SQUAD_CMP_VAR = "FIFA_SQUAD_CMP"
SQUAD_CMP_OFF_VAR = "FIFA_SQUAD_CMP_OFF"
SQUAD_CMP_ON = os.getenv(SQUAD_CMP_VAR, "").strip()
SQUAD_CMP_OFF = os.getenv(SQUAD_CMP_OFF_VAR, "").strip()
# 따라가기 1시간 기록(137) — 값은 토글을 켤 때 확인 창에서 동의한 판 번호(빈 값 = 꺼짐 · R12 · NOTICE_ACCEPTED 와 따로).
# _AT 은 켠 시각(막힘이 이어진 날은 이 뒤만 센다) · _OFF 는 스스로 끈 사유(blocked — 사용자가 끄면 빈 값).
# 랭킹 수집과 따로 켜고 끈다(138 노트북 수집 전용 모드). set_track_hourly 가 재할당한다 — 다른 모듈은 config.TRACK_HOURLY_ON 으로 읽는다.
TRACK_HOURLY_VAR = "FIFA_TRACK_HOURLY"
TRACK_HOURLY_AT_VAR = "FIFA_TRACK_HOURLY_AT"
TRACK_HOURLY_OFF_VAR = "FIFA_TRACK_HOURLY_OFF"
TRACK_HOURLY_ON = os.getenv(TRACK_HOURLY_VAR, "").strip()
TRACK_HOURLY_AT = os.getenv(TRACK_HOURLY_AT_VAR, "").strip()
TRACK_HOURLY_OFF = os.getenv(TRACK_HOURLY_OFF_VAR, "").strip()
# 둘러보기면 끈다 — 부모가 env 에서 빼고 넘기지만(demo.child_env) 두 겹으로. 동의는 "다 본 것" 으로(관문 함수가 화면을 비우지 않게 —
# 요청은 위 스위치가 다 꺼져 있어 안 나간다)
if DEMO:
    API_KEY = SERVER_URL = ""
    KEY_STATE = "none"
    WEB_DATA = RANK_COLLECT = UPDATE_CHECK = False
    OWNER_DIST_ON = OWNER_DIST_OFF = CARD_BACKFILL_ON = CARD_BACKFILL_OFF = SQUAD_CMP_ON = SQUAD_CMP_OFF = ""
    TRACK_HOURLY_ON = TRACK_HOURLY_AT = TRACK_HOURLY_OFF = ""
    NOTICE_ACCEPTED = NOTICE_VERSION
RANK_DB_PATH = DATA_DIR / "rank.db"  # fifa.db 와 따로 — 지우기가 파일 삭제라 VACUUM 이 필요 없다(ROADMAP 1.1.1)
RANK_COLLECT_INTERVAL_H = 24
RANK_CHECK_EVERY_MIN = 60           # 앱이 켜져 있는 동안 간격이 지났는지 보는 주기
RANK_COLLECT_WORKERS = 6            # RANK_MAX_CONCURRENT 안에서 — 수집 중 검색이 굶지 않게 2칸을 남긴다
RANK_RETRY_BACKOFF_H = (1, 2, 4, 8, 16, 24)   # 실패 회차마다 다음 대기. 성공하면 처음으로
RANK_BLOCK_ROUNDS = 3               # 403·429·Cloudflare 가 서로 다른 회차에 이만큼 이어지면 수집을 스스로 끈다(D6)
RANK_FAIL_NOTICE_ROUNDS = 3         # 실패가 이만큼 이어지면 상태에 알린다
RANK_LOCK_HEARTBEAT_PAGES = 50
RANK_LOCK_STALE_MIN = 10            # 하트비트가 이만큼 끊긴 잠금은 무효(절전으로 멈춘 실행본이 남의 수집을 막지 않게)
RANK_SEASON_DROP_RATIO = 0.5        # 행 수가 앞 스냅숏의 이 비율 밑으로 떨어지면 새 시즌
RANK_SEASON_TOP_DROP = 0.8          # 1위 점수가 앞 스냅숏의 이 비율 밑이면 새 시즌(10-29 실측 4,591 → 2,664 = 0.58 · 시즌 안 하루 최저 0.985 · 이 PC 스냅숏 42회)
RANK_SEASON_ECHO_DAYS = 14          # 줄 수·점수 신호로 연 시즌을 이 안에 시즌표가 따라오면 같은 경계로 본다(시즌 길이는 6주 넘게)
RANK_TIERS = (200, 1000, 10000)     # 집계 구간의 끝 순위 — 1~200 · 201~1,000 · 1,001~10,000
RANK_CUT_RANKS = (1, 10, 50, 100, 200, 500, 1000, 2000, 5000, 10000)
# 110 L1 막판 상승폭 — 종료 N일 전 행(산출 기준 화면과 같은 여덟 행)과, 한 행이 스냅숏을 고르는 허용 폭(이 PC 수집은 하루 한 번이라 ±0.5일)
LATE_RISE_DAYS = (10, 7, 5, 4, 3, 2, 1, 0.5)
LATE_RISE_TOL_DAYS = 0.5
LATE_RISE_CUT = 200                 # 상승폭을 재는 컷 순위
U10_SPARK_W = 48                    # 110 U10 [메타 변화] 줄의 7일 추이 선 폭(px)
U10_NAME_ROOM_PX = 120         # 선을 그리면 이름 자리(그림 뒤)가 이보다 좁아질 때 선을 뺀다. 11-15 실화면 1280 폭에서 팀컬러 이름이 세 글자만 남았다
# 110 R1 [비슷한 랭커] — 두 목록(같은 포메이션 · 같은 팀컬러)이 줄마다 보이는 사람 수. 산출 기준 화면은 칩 6명이고 우리는 탭 한 칸이라 고를 사람이 많은 편이 낫다
R1_SHOW = 20
R1_MIN_STEP = 2                     # 같은 팀컬러 목록의 단계 조건 — 이 단계 이상 켠 랭커만
R1_READ_TIMEOUT_S = 5               # 단계표를 읽는 작업 스레드의 fifa.db 대기(화면 스레드가 아니라 길어도 된다)
RANK_START_JITTER_MIN = (5, 50)     # 간격이 지난 시각의 +5~+50분 — 50분이면 약 1.5분 수집이 다음 정각 전에 끝난다
RANK_RAW_KEEP_DAYS = 14             # 다른 구단주 1만 명분 원본은 이만큼만. 집계는 계속
# 랭커 메타(2.3.1 · rankcollect.process_meta) — 초안 값들. 근거는 ROADMAP 2.3.1 실측 장부
RANK_GAPS_WARN = 50                 # 빈 순위가 이만큼 이상이면 [정보] 에 노란 글자(R4: 지금 0)
RANK_CONT_MAX_H = 36                # 앞 스냅숏과 데이터 시각 차가 이 안이면 이어진 것 — 넘으면 틈(연속·첫 챔스를 자른다)
RANK_ELO_BIN = 50                   # 점수 분포 막대 칸 폭(R9: 2,934~4,538 → 34칸 남짓)
META_MIN_USERS = 5                  # 메타 변화 표 — 두 시점 다 이보다 적은 줄은 흐림
CHAMP_GRADE_MAX = 1                 # 등급 칸 번호 — 0 상위 20 표시 · 1 챔피언스(둘 다 챔스 이상). 판정은 rankcollect.is_champ 한 곳
# 랭킹 화면 등급 칸 0 — 챔피언스 중 상위 20위에 붙는 표시라 슈퍼챔피언스가 **아니다**(55 M1 실측: 칸 0 = 정확히 20명 ·
# 데이터센터 용어 정의). N3 "상위 20 연속"(rankcollect.is_top20_mark)만 쓴다. FC 보상은 칸으로 슈챔을 모르니 범위로(grade_fc_range)
TOP20_MARK_GRADE = 0
# 랭커 메타 ② 스냅숏 읽기(2.4.1 · rankmeta.py) — 근거는 ROADMAP 2.4.1 실측 장부
META_TOP_TIERS = (200, 1000, 2000, 5000, 10000)   # "상위 N명" 누적 구간(추이 탭의 띠 구간 TREND_TIERS 와 다르다 · 1,000 은 12-06 사용자)
B3_MIN_USERS = 20                   # 가성비를 내는 팀컬러 인원(점수·구단가치가 다 있는 사람) · 구단가치 × 팀컬러 표에 넣는 인원(R7)
# 134 — 구간 안 챔스 이상이 이 % 이상이면 챔스 칸을 흐린다. 12-07 실측: 상위 200명 98.5% · 1,000명 96.0% · 2,000명 94.5% · 1만 명 85.8%
B3_CHAMP_DIM_PCT = 95
# 구단가치 구간 경계(원 · 3.16.6) — 고정이라 지난주·지난 시즌과 같은 칸끼리 견준다(예전엔 그날 8분위라 경계가 날마다 움직였다).
# 근거(이 PC rank.db 1만 명): 8분위가 11-25 [61·95·130·173·229·318·522억] → 12-07 [72·113·153·202·268·374·617억](12일에 약 18% 오름).
# 이 경계로 나누면 칸마다 11-25 [9·18·17·13·17·14·9·4]% · 12-07 [6·15·16·13·18·16·11·6]% — 한 칸이 20% 를 넘지 않는다.
# 134 팀컬러 가성비가 같은 경계를 쓴다. 시즌 안에서 값이 계속 오르니, 한 칸이 30% 를 넘으면 다시 잰다
B4_EDGES = tuple(x * 100_000_000 for x in (50, 100, 150, 200, 300, 500, 1000))
N10_MIN_GAMES = 10                  # 하루 판 수가 이보다 적은 걸음은 뺀다 — 승률이 0·50·100% 로 튄다
N10_BINS = (35, 40, 45, 50, 55, 60, 65)   # 하루 승률 칸 경계(%) — 35 밑·65 위는 한 칸씩
N10_PEER_RATE = 2.5                 # 검색 계정 한 줄 — 하루 승률 ±이만큼(%p)
N10_PEER_BANDS = (100, 200)         # 같은 점수대 ±(차례로 넓힌다 — 걸음이 PREDICT_MIN_STEPS 미만이면)
# 135 하루 승률 기대 대비(rankmeta.expected_gap) — 같은 점수대의 판당 점수 차를 기대로 삼는 칸 폭.
# 12-07 이 PC rank.db 원본 짝 14개 실측: 판당 점수 차가 3,000점대 +4.2 · 4,200 −1.1 · 4,400 −3.1 로 점수대마다 크게 다르다.
# 100점 칸과 200점 칸은 사람별 잔차 분산을 13~21% 로 비슷하게 줄이고 팀컬러 순위 상관이 0.97~0.99 라, 칸당 사람이 많은 200 으로 정했다
DX_BAND_W = 200
# 칸 사람이 이보다 적으면 이 수를 넘는 가장 가까운 칸 값을 쓴다. 전체 값으로 돌아가면 꼭대기 4,400점 칸 기대가 −3 에서 +1 로 바뀌어
# 상위 랭커 팀컬러가 음수로 기운다(ROADMAP 135 R5)
DX_MIN_CELL = 30
WEEKLY_CUTS = (200, 1000, 10000)    # 주간 요약 컷 변화
WEEKLY_TOP_N = 10                   # 급상승 · 하루 최다 승 줄 수
WEEKLY_PARK_RANK = 200              # 주차 중 — 이 순위 안 · 시즌 종료 WEEKLY_PARK_DAYS 일 안 · 이웃 쌍 사이 0판
WEEKLY_PARK_DAYS = 7
OPP_CARD_MIN = 5                    # 상대가 쓰는 카드 — 만난 판이 이보다 적으면 흐림
N12_START_DAYS = 3                  # 시즌 시작일보다 이만큼 넘게 뒤에 처음 본 사람은 첫 챔스 판수를 '늦게 봄'으로
RANK_CKPT_WARN = 24                 # WAL 비우기가 이만큼 이어서 막히면 [정보] 에 한 줄
ELO_TRACK_MAX = 10                  # ELO 를 이어서 기록할 구단주 — 사용자가 직접 고른다(1.3.1 사용자 ⑥ · 137 에서 5 → 10)
TRACK_TICK_S = 600                  # 1시간 기록 예약 틱(U5 — 10분마다 컷 1쪽으로 기준 시각을 본다)
TRACK_FIRST_S = 120                 # 켠 뒤 첫 틱(U1 — 켤 때 넥슨 요청 0 · test_startup_108)
# 따라가기 1시간 기록(137) — 값 셋(PROBE·GAP·CAP)은 노트북 72시간 실측(DATA_DIR/measure_137/m137_lag_laptop_72h.jsonl ·
# 12-08 01:49 ~ 12-11 01:51 · 2,126표본)으로 확인해 그대로 둔다. 기준 시각이 바뀐 66번 모두 XX:52~XX:60 에 처음 보였고(중앙 55.7분),
# 밤마다 22:00 다음이 01:00(3시간 건너뜀), 목요일 점검 날 09:00 → 16:00(7시간)이었다. 1시간 되돌아갔다 돌아온 일이 6번(코드가 막는다).
# 노트북 수집기 하루 요청은 344(12-09)·285(12-10 · 점검 날) — 따라가기 3명 기준
TRACK_PROBE_FROM_MIN = 50           # 정각 뒤 이 분부터 10분 틱마다 컷 1쪽으로 기준 시각이 바뀌었는지 본다(U5)
TRACK_GAP_H = 4                     # [시간별] 선을 끊는 빈칸(시간) — 넥슨이 밤에 건너뛴 3시간보다 커야 한다(7회차 Q4)
TRACK_DAILY_CAP = 600               # 하루 요청 상한 — (따라가기 10 + 컷 9) × 24 = 456 + 확인 쪽 · 넘으면 그날 멈춤(M2)
TRACK_BLOCK_PAUSE_H = 2             # 1시간 기록이 스스로 막힌 뒤 쉬는 시간 — 12-17 막힘 한 번에 하루를 쉬어 20시간을 잃었다(그날 막힘 표시는 그대로 · 날 수로 끄는 것도 그대로)
TRACK_REQ_GAP_S = 1.0               # 1시간 기록의 요청 사이 간격(초) — 차례로 보내고 몰지 않는다(7회차 M4)
TRACK_SIG_RANK = 1000               # 새 시즌 신호를 보는 순위(R17 ① — 10-29 경계 뒤 9일 가까이 0.8 밑 · 1위는 이틀 만에 회복)
TRACK_SEASON_WAIT_H = 48            # 끝 예정 시각부터 신호를 기다리는 시간 — 넘으면 같은 시즌으로 적고 시즌표 소급에 맡긴다(R10 ③)
TRACK_SEASON_NEAR_H = 12            # 신호가 시즌표 경계보다 이만큼 안에서 먼저 열었으면 같은 경계로 본다(7회차 M2 · 점검 04~11시)
# 노트북 1시간 기록 주고받기(138 조각 ②) — .env FIFA_LAPTOP_HOST(ssh 호스트 이름)가 있을 때만. 배포판 사용자에게는 안 보인다
LAPTOP_HOST_VAR = "FIFA_LAPTOP_HOST"
LAPTOP_SYNC_S = 1800                # 주고받기 간격 — 노트북은 10분 틱마다 기록 파일을 쓰고 1시간 기록은 1시간 단위라 30분이면 넉넉하다
LAPTOP_FIRST_S = 60                 # 켠 뒤 첫 주고받기
LAPTOP_SOON_S = 10                  # [따라가기] 를 누른 뒤 명단을 보내러 도는 때
LAPTOP_SSH_TIMEOUT_S = 60           # ssh·scp 한 번의 시간 제한 — 넘으면 프로세스를 죽인다
LAPTOP_CONNECT_TIMEOUT_S = 10       # ssh ConnectTimeout
# 노트북 폴더(trackshare.LAPTOP_DIR)와 "꺼졌을 수 있음" 문턱(trackshare.STALE_H)은 trackshare 에 — 노트북 수집기가 config 보다 먼저 읽는다
ELO_CUT_LINES = (200, 1000)       # ELO 그래프에 시계열로 긋는 순위 컷 — 1만 위는 축을 넓혀 그래프를 찌그러뜨려 툴팁만
ELO_FALLBACK_DAYS = 70              # 시즌표도 스냅숏도 없을 때 "지금 시즌"으로 볼 기간 — 최근 시즌 최장(ROADMAP R5)
ELO_CHART_MIN_H = 360               # [점수·예측] 점수 그래프 최소 높이(px) — 3.16.1 사용자 "그래프를 더 크게 해서 구별하기 쉽게"(예전엔 추이 그래프 기본 170)
# 구단가치 그래프(3.16.5 · 12-02 사용자 "0 이하는 갈 수 없으니 0 이상에서만 · 세분화")
TEAM_VALUE_CHART_MIN_H = 260        # 최소 높이(px) — 예전 추이 그래프 기본 170 에서 눈금이 여러 줄 들어가게
TEAM_VALUE_GRID_STEPS = (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500)   # 눈금 간격(억) — 한 시즌 폭이 1억 안 되는 계정도 있다
TEAM_VALUE_GRID_MAX_CELLS = 8       # 눈금 칸 상한 — 점수 그래프(ELO_GRID_MAX_CELLS)와 같은 촘촘함
TEAM_VALUE_SPIKE_RATIO = 0.5        # 튀는 값: 양쪽 이웃보다 모두 낮고 작은 쪽의 (1−이것)배 밑, 또는 모두 높고 큰 쪽의 (1+이것)배 위.
                                    # 12-06 내 계정 74일에서 11/25(3.4억 · 앞뒤 79.7·18.4억) 하나만 걸린다
ELO_MILESTONE_STEP = 100          # [지난 시즌과 견주기 › 점수별 도달] 간격(점) — 3.16.1 사용자 "점수 달성". 시즌 하나가 400점 안팎이라 500 이면 칸이 한두 개
ELO_DIFF_MIN_H = 120               # 견주기 차이 막대 높이(px) — 위 그래프(360)와 합쳐 1280×720 에서 한 화면 반쯤(3.16.1 조각 3)
ELO_QUICK_DAYS = 7                 # 견주기 빠른 구간 [최근 N일]

# 시즌 말 순위 예측(1.3.1 · predict.py) — 같은 점수대 구단주들의 실제 하루 ELO 변화를 이어 붙인다
PREDICT_TARGETS = RANK_TIERS[:2]    # 200 · 1,000위 — 1만 위 컷은 시즌 길이에 따라 크게 움직여(R4) 목표로 안 쓴다
PREDICT_RUNS = 2000                 # 경로 수
PREDICT_SEED = 20261005             # 같은 입력이면 같은 숫자(화면이 다시 그릴 때마다 흔들리지 않게)
PREDICT_STEP_GAP_H = (20, 28)       # 이웃 스냅숏 간격이 이 안일 때만 "하루 걸음"
PREDICT_ELO_BANDS = (50, 100, 200)  # 같은 점수대 — 칸이 얇으면 차례로 넓힌다
PREDICT_MIN_PAIRS = 3               # 이웃 스냅숏 쌍이 이만큼은 있어야
PREDICT_MIN_STEPS = 300             # 내 ELO ±50 안 걸음이 이만큼은 있어야
PREDICT_MIN_CELL = 20               # (점수대, 경기 수 칸, 흐름 3분위) 칸 하나가 이만큼 안 되면 다음 단계로 푼다
PREDICT_MIN_BLOCKS = 50             # 사흘 묶음이 칸에 이만큼 있어야 묶음으로 뽑는다(아니면 하루씩)
PREDICT_MAX_DROP = 0.02             # 그 점수대 1만 위 밖 이탈이 이 비율 이상이면 "기록이 적다" — 남은 사람만 보면 치우친다
PREDICT_RECENT_DAYS = 14            # 내 하루 경기 수를 뽑는 기간(마지막 경기 날까지)
PREDICT_FETCH_SEASONS = 8           # 지난 시즌 최종 컷을 받는 시즌 수(시즌마다 RANK_CUT_RANKS 10쪽)
PREDICT_MIN_SEASONS = 2             # 최종 컷이 이만큼 시즌은 있어야
PREDICT_EQUAL_WEIGHT_SEASONS = 3    # 받은 시즌이 이 이하면 길이 가중 없이 같은 무게
PREDICT_SEASON_WEIGHT_DAYS = 7.0    # 시즌 길이 차가 이만큼이면 무게 절반
PREDICT_RECENT_SEASONS = 12         # 종료일 추정에 쓰는 최근 시즌 길이 수
PREDICT_SOON_DAYS = 14              # 경과일이 최근 시즌 전부보다 길면 "곧 끝남" — 1~이만큼 고르게
PREDICT_WARN_SHARE = 0.10           # 띠를 넓힌 경로 · 지금 컷이 최종 컷을 넘은 경로가 이 비율을 넘으면 경고
PREDICT_RANGE = (0.10, 0.90)        # "예상 순위 80% 범위"
# 순위 보상 FC(50단계 — predict.main_reward) — (적용 시작일, 순위 상한, FC). **넥슨 공식 수치가 아니라 사용자 확인값**(2026-10-13):
# 시즌 말 200위 안만 — 1~10위 8,000 · 11~50위 6,000 · 51~100위 5,000 · 101~200위 4,400. 바뀌면 새 시작일 줄로 더한다(옛 줄은 둔다)
RANK_REWARDS = (
    (date.min, 10, 8000),
    (date.min, 50, 6000),
    (date.min, 100, 5000),
    (date.min, 200, 4400),
)
# B8 예측 되짚기(내 계정의 시즌 최종 순위를 넥슨 홈페이지에서 한 번 확인) — 이 안내 버전 동의 뒤부터.
# 조각 ① 에서는 자리 값(99)으로 두었다가 ④(2026-10-18)에서 NOTICE_VERSION 과 같이 확정 — 값을 되돌려 99 로 두면 아무도 통과 못 한다
PREDICT_CHECK_NOTICE_VERSION = 11
# 구단주 분포 v2 재료(50단계 C4 — owner_dist.pos_json · 자리 줄별 지수 재료) — 바퀴를 시작할 때 이 안내 버전에 동의했으면 그 바퀴가 v2.
# ④ 에서 PREDICT_CHECK_NOTICE_VERSION 과 같이 확정(그 전엔 v2 바퀴가 생기지 않았다)
OWNER_DIST_V2_NOTICE_VERSION = 11
# C4 칸 — 측정 C(2026-10-13 · ROADMAP 50 "측정 C·D 결과")를 통과한 (자리 줄, 쪽)만. 지표는 선수 status 키
C4_CELLS = (("MF", "atk"), ("DF", "atk"), ("DF", "def"))
C4_METRICS = {"atk": ("goal", "effectiveShoot", "assist", "dribbleSuccess"), "def": ("tackle", "block", "intercept")}
# C4 판정 — 측정 C 판정기(tools/step0_owner_dist/analyze50.py)와 같은 값. 바꾸면 측정 C 를 다시 잰다.
# 식은 두 군데 다르다(앱 쪽이 맞는 식 · 강제 v2 바퀴는 129명 전원이 세 칸을 가져 값 차이 0): 같은 값은 반만 센다(판정기는 다 셈) ·
# 층 가중은 칸마다 그 칸 재료가 있는 사람 수로 나눈다(판정기는 구단주 전체 수)
C4_CUTS = (20, 40, 60, 80)          # 5단계 경계 = 구단주 지수의 층 가중 백분위(95 꼬리는 150명 중 약 7명이 정해 흔들린다 — 계획 ⓓ)
C4_STAGES = ("미달", "1인분", "잘함", "에이스", "압도")
C4_MIN_LINE_GAMES = 300             # 내 그 줄 출전이 이보다 적으면 판정 보류(계획 ⓔ)
C4_Z = 1.645                        # 내 지수 ± 이만큼의 se 가 두 단계에 걸치면 판정 보류(90% — 49 SURE_P 와 같은 뜻)
PREDICT_CHECK_RETRY_DAYS = 3        # 처음 물은 날부터 이 기간은 not_found 도 하루 한 번 다시 묻는다
SEASON_NOTICE_MAX_DAYS = 120        # 공지 종료일이 시작일 + 이만큼 안일 때만 받는다
RANK_EMPTY_RETRIES = 2              # 빈 쪽은 그 쪽만 이만큼 다시 받는다 — 10-05 실측: 500쪽 중 빈 쪽 하나가 회차 전체를 버렸다
RANK_EMPTY_RETRY_WAIT_S = 1.0       # 다시 받기 전 대기. 진짜 구조 변경이면 다시 받아도 비어 그대로 실패한다

# 거래 기록(1.4.1 · tradecollect.py) — 넥슨은 API 키 주인 것만 준다
TRADE_OVERLAP_DAYS = 7              # 위쪽(새 거래) 받기를 저장된 최신 날짜보다 이만큼 더 내려가 겹쳐 받는다 — 반영이 늦다(R6)
# 카드 시세 캐시(B · card_prices) — 가계부 평가용 자동 읽기의 하루 상한(카드 수 = 홈페이지 요청 수).
# 2026-10-06 실측(키 주인 계정): 평가 대상 후보 = 최근 50경기 카드 18 + 최근 14일 구매 67 = 최대 76장 → 하루 한 번에 다 읽히게
PRICE_FETCH_MAX = 80
# 카드 정보(B · card_info — 2.1.1) — 선수 페이지 한 요청에 시세·급여·OVR(1강·카드 기본 포지션)이 같이 온다.
# 하루 상한은 쓰임별로 따로 센다(store.api_budget): 사용자가 연 선수 카드 = 없음 · 가계부 = PRICE_FETCH_MAX · 축구장 칩 = 아래.
CHIP_FETCH_MAX = 60                 # 초안 — 스쿼드 창·비교를 하루 몇 번 여는지로 다시 정한다(ROADMAP 2.1.1 "재지 않은 것")
CARD_INFO_TTL_DAYS = 30             # 급여·OVR 은 라이브 패치로만 바뀐다 — 30일인 근거는 아직 없다(재지 않은 것)
# 팀컬러(2.2.1 · teamcolor.py) — 이름이 같은 팀컬러 13쌍(쌍마다 강화 하나 + 클럽 하나 · 2026-10-06 목록 801개에서 11쌍,
# 11-20 목록 844개에서 하나이던 둘이 강화와 클럽으로 갈려 두 쌍 늘었다).
# 상수인 이유: 받은 목록으로 넓히면 효과 창을 열기 전후로 승률 표의 줄이 바뀐다(ROADMAP 2.2.1 U2). check_api 가 실제 목록과 대조한다
TEAMCOLOR_DUP_NAMES = frozenset({
    "24 Energetic Player", "Champions of Europe", "Continental Heroes", "Dramatic Comebacks", "Football Association Champions",
    "Greatest Runner-Ups", "Legend of Europa", "Number 7", "Spartan", "Step Higher", "Untouchable Champions", "Winning Streak", "Wonderboys"})
TEAMCOLOR_CACHE_DAYS = 7            # 효과 목록·단계 캐시 — 30일이면 시즌 업데이트의 효과 조정이 한 달 늦게 보인다
# 75 — [상대 팀컬러](77 B 전엔 팀컬러 승률·랭킹)의 최소 경기(거르기 기본값)와 흐림 기준이 같은 값이다(둘이 갈리면 숨기지 않은 줄이 흐려진다).
# 8 → 10 은 2026-11-02 사용자 요청 — 다른 조건부 승률의 8판(analysis.MIN_COND)은 근거가 따로라 그대로 둔다.
TEAMCOLOR_MIN_GAMES = 10
# 77 [기간별 성적] — 점이 이보다 적은 묶음 단위(주·월·시즌)는 칩을 끈다. 점 셋짜리 꺾은선은 흐름이라 부르기 어렵고,
# 막지 않으면 월을 골라도 점이 모자라 주로 내려가는 엇갈림이 생긴다(일은 막지 않는다)
PERIOD_MIN_POINTS = 4
TEAMCOLOR_MIN_OPPONENTS = 3         # 승률 표에서 상대가 이보다 적은 팀컬러는 흐림 — 한 사람과의 반복 대전이 승률을 끌고 가지 않게(초안)
TEAMCOLOR_PLAYERS_PAGE = 100        # 넥슨 선수 목록 한 요청의 최대 인원(쪽 넘김 없음 — OVR 상한으로 이어 받는다)
POSITION_OPP_FORMATIONS = 3         # [포지션별 최다 상대 › 축구장] 팀컬러마다 칩으로 보이는 포메이션 수(사용 많은 순 · 사용자 2026-10-11)
# 포지션 특성(32단계 · traitcollect.py) — 스쿼드메이커 팀 칸 조회. 팀 = (n1TeamType 1 대표/0 클럽, n1TeamPart 0·1·2 = A·B·C)
# 대표를 먼저 본다(랭커 경기는 대부분 대표 팀 — 맞는 팀을 일찍 찾으면 거기서 멈춘다). 이 단계는 전술 번호 0(= 전술 1) 한 칸만 본다
TRAIT_TEAM_ORDER = ((1, 0), (1, 1), (1, 2), (0, 0), (0, 1), (0, 2))
TRAIT_TACTIC_SEQ = 0
TRAIT_TOP = 500                     # 특성 대상 1~500위(U7) — 추천 범위(RANKER_RECOMMEND_TOP)와 따로. 밖으로 밀린 줄은 켤 때 정리
TRAIT_TIMEOUT_S = 10               # 요청 하나 타임아웃 — 앱 종료 대기 표(TraitLoader)가 이 값 + 2초를 기다린다
TRAIT_STALE_DAYS = 10               # 201~500 의 마지막 경기 다시 묻는 주기(1~200 은 RANKER_PICK_STALE_DAYS) — 14일 정리보다 짧게(예산표)
TRAIT_STALE_RETRY_DAYS = 7          # 낡은 웹 값(stale)인 사람은 경기가 그대로면 이만큼 뒤에만 웹을 다시 본다
TRAIT_WEB_DAILY_REQ = 1000          # 스쿼드메이커 하루 요청 상한(trait_web) — 한 명 최대 6 · 다시 확인은 대개 1(R6 · 약 20MB/일)
TRAIT_BLOCK_DAYS = 3                # 403·429·Cloudflare 가 서로 다른 날 이만큼 이어지면 특성 받기만 스스로 끈다(랭킹 수집은 안 끈다)
TRAIT_RECHECK_MARGIN_DAYS = 2       # 받은 지 RANK_RAW_KEEP_DAYS − 이만큼 지난 랭커는 처음 보는 사람보다 먼저 다시 묻는다(정리에 지워지기 전에)
# [포지션 특성] 탭(단계 4) — 구간은 랭커 픽 범위·특성 범위 둘. 문턱은 초안(첫 2주 채움 실측 뒤 다시)
TRAIT_TIERS = (200, TRAIT_TOP)      # 앞은 RANKER_PICK_TOP 과 같아야 한다 — 그 상수가 아래에 있어 숫자로 두고 test_traits 가 대조
TRAIT_MIN_PEOPLE = 30               # 고른 포메이션 인원이 이보다 적으면 표를 흐림(RANKER_PICK_MIN_RANKERS 와 같은 규칙)
TRAIT_MIN_COVER = 0.5               # 구간 대상 중 특성 줄이 있는 비율이 이보다 낮으면 흐림 — 첫 바퀴엔 위 순위만 차 있다(검토 B)
# 110 ④ 랭커 저장 전술(tactics.py) — [전술 보기]를 누를 때만 스쿼드메이커를 읽는다. 저장하지 않는다
TACTIC_WEB_DAILY_REQ = 600          # 스쿼드메이커 하루 요청 상한(tactic_web — 특성과 따로 · 한 명 6 + 팀마다 9 · 관문 실측 평균 21)
TACTIC_API_DAILY_REQ = 150          # 오픈API 하루 요청 상한(tactic_api) — 한 명 2~5
TACTIC_RECENT = 3                   # 선발 11명을 아는 판을 찾으려고 보는 최근 경기 수(몰수 빈 선발을 건너뛴다)
TACTIC_429_WAIT_S = 3               # 429 를 받으면 쉬는 초 — 사람이 창을 보고 기다린다(랭커 픽의 60초는 안 된다)
MY_TRAIT_RECENT = 5                 # 57 K12 — 내 특성의 기준 경기: 최근 이만큼 중 선발이 있는 첫 경기(몰수 빈 선발 건너뜀)
TRAIT_TOP_NAMES = 3                # 포지션·칸마다 많이 넣은 순 이만큼
# 강화 단계 → OVR 가산(1강 = 0). 2026-10-06 능력치 시뮬레이터(PC PlayerAbility)로 카드 셋(CM·ST·GK, 시즌 셋) × 1~13강을
# 재서 셋이 같았다. check_api.py 가 넥슨과 다시 대조한다. 칩의 OVR 은 카드 기본 포지션 기준(다른 자리에 세우면 게임 값과 다르다)
GRADE_OVR_BONUS = {1: 0, 2: 1, 3: 2, 4: 4, 5: 6, 6: 8, 7: 11, 8: 15, 9: 17, 10: 19, 11: 21, 12: 24, 13: 27}
# 적응도 5 가 적응도 1 보다 더하는 OVR — 2026-11-24 시뮬레이터로 카드 3장 × 16칸 48칸이 모두 같았다(122 R4). 실효 OVR 에 더한다(U4).
# 카드 페이지·시뮬레이터 창·축구장 칩의 OVR 은 적응도 1 이라 그대로다. check_api 가 넥슨과 다시 대조한다
ADAPT_OVR = 4
# 승률에 무승부를 늘 넣는다(승÷전체) — 2026-10-19 사용자("무승부 포함 승률로", 앱 전체). 끄면 A6 규칙(섞인 묶음은 승÷(승+패))으로 돌아간다.
# 판정은 models.is_mixed 한 곳이 이 값을 본다
WIN_RATE_DRAWS_IN = True
# 승률 식(2.6.1 A6 — models.win_pct) — 숫자 옆 표시(widgets.win_rate_text)의 머리·툴팁 설명
WIN_RATE_NOTE_MIXED = "무승부가 나는 경기와 안 나는 경기가 섞여 있어 무승부를 빼고 셉니다(승÷(승+패))."
WIN_RATE_NOTE_SINGLE = "무승부까지 분모에 넣어 셉니다(승÷전체)."
# 등급 체류(2.6.1 N2 — habits.division_stays) — 이웃 경기 사이가 이 날 수를 넘으면 기록 빈 구간
N2_GAP_DAYS = 3
# N23 상대 순위 구간(43단계 — rank.db match_opp_rank). 순위 구간 = 상한 순위(이하) — 모르면(1만 위 밖·못 찾음) NULL.
# 점수 격차(상대 − 나) 구간 = 모서리 사이의 칸 번호(bisect_right) — 0 은 첫 모서리보다 아래, 마지막 번호는 마지막 모서리 이상
OPP_RANK_BANDS = (200, 1000, 3000, 10000)
OPP_GAP_EDGES = (-300, -150, -50, 50, 150, 300)
OPP_SNAP_WINDOW_H = 24             # 경기 시각 ±이 시간 안의 스냅숏만 쓴다(그보다 멀면 상대 순위가 달라졌을 수 있다)
OPP_ROW_MIN = 10                   # 표 한 줄의 승률 분모(rated)가 이보다 적으면 "표본 N" 을 붙여 흐리게
OPP_MIN_KNOWN = 30               # 순위를 아는 경기가 이보다 적으면 표를 안 낸다(빈 화면 문구)
OPP_FILL_MAX_S = 30                # 채우기 한 번의 시간 상한(초) — 넘으면 거기서 멈추고 다음 바퀴가 이어 채운다
# 57 K1 매치업 필터([상대 전적 › 전적]) — 경기 수 고르기 · 표본(상대마다 판수) 문턱 · 직접 지정 상한
K1_GAME_COUNTS = (50, 100, 200, 500)
K1_SAMPLE_MINS = (1, 3, 5, 10)
K1_CUSTOM_MAX = 10000
# 57 K7 [랭킹 추이 › 추이] 위 상위 랭커 카드 — 마지막 스냅숏 1~N위
K7_TOP_N = 3
# 57 K11 [랭킹 추이 › 보상] — 100판당 보상(산출 기준 "효율 랭킹": 챔스 이상에서 100판 넘게 뛴 사람만 · 판수는 하한 g_lo 로 거른다)
K11_MIN_GAMES = 100
K11_MIN_PER_BAND = 10               # 구간 인원이 이보다 적으면 그 칸은 중앙값을 안 낸다(표본 미달 — 칸이 비어 보인다)
# 67 R4 [주간 요약] 컷 카드 — 저장 컷(WEEKLY_CUTS)에 없는 20위는 원본에서(rankmeta.rank_cut) · 200위는 저장 컷
R4_CUT_TOP = 20
# 67 R5 [추이] 챔피언스 달성 판수 히스토그램 — 칸 폭 · 이 판수 넘는 사람은 마지막 한 칸에. 이 PC 10-27 실측(1,339명):
# 126~4,085판 · 10% 319 · 중앙값 603 · 90% 1,913 → 100판 칸이면 3,000판까지 30칸(꼬리 1% 남짓은 마지막 칸)
R5_HIST_BIN = 100
R5_HIST_MAX = 3000
# 67 R6 [보상] 팀컬러별 100판당 — 위·아래 이만큼만 펼쳐 두고 나머지는 [전체 보기] 접기 안
R6_TC_SHOW = 6
# 57 K8 비주류 팀컬러 — 1만 명 중 이 인원 미만(산출 기준 "1% 미만" · 순위 구간을 좁혀도 기준은 전체)
MINOR_USERS = 100
# 57 K4 [스쿼드·이적 › 이력] — 같은 값이 이 경기 수 미만이면 깜빡임으로 보고 앞 구간에 붙인다(habits.history_runs)
K4_MIN_RUN = 3
# 57 K6 대시보드 한 줄 총평 — 이 순서로 처음 나오는 문장 하나(analysis.headline · 새 판정 없음 E3).
# "drawdown" = 점수 리포트의 최대 낙폭이 같은 구간 사람들 중앙보다 깊을 때(55 R2 재료) · 나머지는 analysis 규칙 함수 이름
K6_ORDER = ("drawdown", "_streak_rules", "_opponent_rules", "_finishing_rules", "_flow", "_clutch_rules",
            "_creation_rules", "_possession_rules", "_formation_rules", "_half_rules", "_minute_rules", "_goal_type_rules")
# A2 FC 보상(43단계 — stats.win_rewards) — (적용 시작일, 경기 때 내 division, 승리당 FC). **넥슨 공식 수치가 아니라 사용자 확인값**(2026-10-12):
# 이긴 판마다 챔피언스(900) 15 · 슈퍼챔피언스(800) 20, 그 밖의 등급은 없다. 몰수승(상대 탈주)도 나온다(사용자 확인).
# 넥슨이 바꾸면 사용자가 알려 줘야 한다 — 바뀐 값은 새 시작일 줄로 더한다(옛 줄은 두어 지난 경기가 그때 값으로 센다).
# 첫 줄 시작일은 맨 앞(date.min) — 확인일로 두면 그 전 승리가 조용히 0 이 된다. 900·800 은 models.CHAMPION/SUPER_CHAMPION_DIVISION_ID 와 같아야 한다(test_habits 가 대조)
FC_REWARDS = (
    (date.min, 900, 15),
    (date.min, 800, 20),
)
# 55 구단 머리 줄·점수 리포트(habits.club_day·first_reach·score_report · rankmeta.club_head) — 근거는 ROADMAP 55단계 U1~U10
R_MIN_POINTS = 7                    # 점수 리포트(R1~R3) — 지금 시즌 하루 점이 이보다 적으면 침묵(M5: 계정 하나가 2점)
R2_BAND = 100                       # 낙폭 "같은 구간" = 내 시즌 최고점 ± 이만큼(U2 · 1회차 [중] — 칸이 아니라 창)
R2_BAND_MIN = 20                    # 창 안 사람이 이보다 적으면 중앙값을 안 낸다(M4 — 4600 구간 1명)
H5_GAP_DAYS = 7                     # 내 첫 달성 판수 — 저장 경기 사이가 이보다 길면 "중간이 빔"(API 는 약 한 달만 준다 · 쉬는 날과 못 가른다)
HEAD_TOP_CUT = 200                  # 머리 줄 "지금 N위까지"(H2) — cut_elo 에 있는 순위여야
# 대시보드 "나와 상대"(65 M1)의 "벌어진 곳" — 비율 줄은 이 %p 이상, 횟수 줄은 상대의 이 비율 이상 뒤질 때.
# 같은 계정 기준 화면에서 49% vs 51%(−2.1%p)가 벌어진 곳으로 나왔다(10-26) — 그보다 좁게 잡지 않는다.
VERSUS_GAP_PCTP = 2.0
VERSUS_GAP_REL = 0.10
# [경기 결과] 승부차기 상대 GK 카드(65 M6) — 많이 만난 순 이만큼만(같은 계정 승부차기 484쪽 · GK 카드가 수십 장이라
# 다 띄우면 한두 번 만난 카드가 대부분이다) · 한 줄 칸 수(1280 폭에서 카드 하나 약 220px) · 얼굴 크기
SHOOTOUT_GK_MAX = 12
SHOOTOUT_SPLIT_MIN = 30   # 113 N21 — 상대 GK 값으로 나눈 두 칸이 다 이만큼일 때만 줄을 낸다(51 측정 C 와 같은 값)
SHOOTOUT_GK_COLS = 4
SHOOTOUT_GK_FACE_PX = 44
# [슛 맵] 오른쪽 골·어시스트 순위(65 M8) — 내 선수 이만큼만(골 + 어시 많은 순)
SHOT_RANK_MAX = 10
# [패스 스타일] 종류 카드(65 M7) 한 줄 칸 수 — 여섯 종류가 두 줄(1280 폭에서 카드 하나 약 310px)
PASS_CARD_COLS = 3
# [선수 지표] 공격력·수비력 칸 색(65 M9 · G8) — 표 안 값과 무관한 고정 눈금(이 아래는 안 칠함 · 위 끝부터 끝 색).
# 같은 계정 공격력 최고 808 · GK 수비력 885 가 이 눈금에 그대로 들어온다(ROADMAP 65 "우리 쪽에서 잰 것").
G8_SCALE = (210, 860)
# 포지션 기준 점수(공격력, 수비력) — 그 칸 값이 이보다 낮으면 "▽"(다른 기준 화면 G8 · 같은 계정 11줄로 확인).
# 키는 넥슨 포지션 이름(spposition 메타) — 없는 이름은 기준 없음.
G8_POS_FLOOR = {
    "GK": (0, 0),
    **dict.fromkeys(("SW", "RCB", "CB", "LCB"), (180, 450)),
    **dict.fromkeys(("RB", "LB", "RWB", "LWB"), (200, 400)),
    **dict.fromkeys(("RDM", "CDM", "LDM"), (250, 260)),
    **dict.fromkeys(("RCM", "CM", "LCM"), (500, 220)),
    **dict.fromkeys(("RM", "LM"), (600, 220)),
    **dict.fromkeys(("RAM", "CAM", "LAM", "RF", "CF", "LF", "RW", "LW", "RS", "ST", "LS"), (650, 220)),
}
D1_MIN_GAMES = 5                    # 달력 화살표(D1)·운 범위 점(66 G4) — 그날 승률 분모가 이보다 적으면 안 잰다
# 달력 칸 배경 진하기 상한(66 G5 · 그날 FC ÷ 이 달 최대 FC 에 곱한다) — 두 팔레트에서 칸 위 TEXT 4.5 · ▲▼(GOOD/BAD) 3.0 이상인 최대 섞기.
# 승률 글자를 GOOD/BAD 로 칠하면 BAD 4.5 가 0.05 에서 깨져(진하기를 못 본다) 승률은 TEXT · 색은 ▲▼ 에만(M4 대안) — 테스트가 잰다
CAL_FC_MAX_MIX = 0.24   # 95 — 게임 파랑 ▼(어두운)·진한 초록 ▲(밝은)이 보라 칸 위 3.0 을 지키는 값(0.25 는 밝은 쪽 3.00 · 옛 0.32)
# N19 칩(2.7.1 — habits.paired_diff · Diff.clear) — 같은 경기 상대 대비 차이가 이 %p 이상이어야 띄운다.
# 임시값(2026-10-11 U7): 4계정 × 16범위 실측에서 2.0 은 태클 칩이 범위마다 켜졌다 꺼졌고 2.5 는 계정1 결정력만 늘 떴다.
# 42단계(구단주 분포)에서 백분위 판정으로 바꾼다 — docs/DONE.md 41단계 "크기 문턱 실측"
N19_MIN_GAP = 2.5
# "마무리 vs 창출" 문장의 창출 쪽 — 경기당 유효슛이 같은 경기 상대보다 이 % 이상(상대 평균 대비) 달라야 한다.
# 임시값(2026-10-11): 3계정 실측 +9.6%(계정1, 구간 ±1.5%) · +2.0% · +1.4% 로 가름이 선다. 42단계 백분위 판정에서 다시 본다
N19_CREATE_MIN_REL = 5.0
N19_MIN_SHOTS = 60                  # 결정력·유효슛 비율 칩 — 나·상대 슛이 각각 이만큼은 있어야(analysis.MIN_SHOTS 와 같은 값으로 시작)
N19_MIN_TACKLES = 60                # 태클 성공 칩 — 태클 시도 하한
# N17 골 사이 시간(habits.goal_flow) — 이 분 모서리로 가른다: <5 · 5~10 · 10~20 · 20+
N17_GAP_EDGES = (5, 10, 20)
# N18 공격 루트(2.7.1 — habits.classify_route) — 상위 3계정 어시 있는 슛 73,385개 실측(2026-10-11):
# 어시 위치 |y−0.5| 은 0.30 밖에서 갈리고(박스 폭 40.3m ÷ 68m = 0.296 — 물리 근거), 측면 어시의 37% 가 골라인(x≥0.98)에 몰린다.
# 컷백(측면·골라인 근처·슛보다 골라인 쪽에서 뒤로 내줌)의 비중은 골라인 문턱 0.88~0.94 에서 24~26% 로 거의 안 변해 0.90(골라인 10.5m 안)으로 둔다.
N18_WIDE_Y = 0.30                   # 어시가 박스 폭 밖(|y−0.5| 이 이상) — 크로스·컷백 후보
N18_BYLINE_X = 0.90                 # 컷백 — 어시 x 가 이 이상(골라인 쪽)이고 슛 x 보다 골라인에 가까울 때
N18_MIN_SHOTS = 200                 # 루트 표를 내는 하한(내 슛) — 미만이면 "아직 못 가릅니다"
N18_MIN_ROUTE = 30                  # 루트 한 줄의 차이 판정 하한 — 나·상대 슛이 각각 이만큼은 있어야(정규 근사 구간을 믿을 수 있는 표본)
# N16 하루 승률 운 범위(2.7.1 — habits.daily_luck) — 날 판정 하한은 달력과 같은 D1_MIN_GAMES(66 U2)
N16_BAND_SIGMA = 2.0                # 띠 = 평균 승률 ± 이 σ(이항)
N16_REQUIRED_DIFFS = (1, 2, 3, 5)   # "몇 판부터 실력 차이로 읽나" 표 — 두 계정 승률 차(%p)
# A3 연승·연패 우연 기준(habits.streak_baseline) — draw_possible 층 안에서 순서를 이 횟수만큼 섞는다. 시드 고정(같은 목록 = 같은 값)
A3_SHUFFLES = 200
A3_SEED = 20261011
A3_QUANTILE = 0.975                 # 연승·연패 각각 이 분위를 넘으면 우연 밖(둘 합쳐 약 5%)
# N20 경기 습관(habits.habit_tables) — 세션 = 이 분 넘게 쉬면 끊는다
SESSION_GAP_MIN = 30
N20_GAP_EDGES = (13, 20, 60)        # 직전 경기 시작과의 간격(분) 모서리: ~13 · 13~20 · 20~60 · 60+  (13분 이하 = 바로 이어서 — 앞 경기 길이가 섞인다)
N20_SESSION_EDGES = (2, 6, 21)      # 세션 안 몇 번째 판: 1 · 2~5 · 6~20 · 21+
N20_HOUR_STEP = 3                   # 시간대 칸 폭(시) — 8칸
N20_MIN_EXPECTED = 5                # 카이제곱 칸 기대 빈도가 이보다 적으면 이웃 칸과 합친다
N20_ALPHA = 0.05                    # 표마다 따로 판정
N20_RESID_Z = 2.0                   # 강조할 칸 잔차 문턱
# 97단계 조각 1(sessions.py) — 근거는 docs/ROADMAP "## 97단계"
Y2_MIN_GAPS = 20                    # 한 판 길이를 세션 안 간격 중앙값으로 잴 최소 간격 수 — 미만이면 아래 기본값
Y2_GAME_MIN_FALLBACK = 12           # 한 판 길이 기본값(분) — 가장 큰 계정 세션 안 간격 중앙값 12.1분(2026-11-11 실측 · ROADMAP F1)
N1_MIN_LOSS = 2                     # 연패 끊는 패턴 — 이 판 이상 연패한 뒤의 판이 대상(F2 가 잰 2연패 이상과 같다)
N1_TESTS = 3                        # 연패 표 개수 = 검정 수 — 표마다 문턱은 N20_ALPHA / 이 값(우연 하나 유의 약 14%를 막는다)
SESSION_SIZE_EDGES = (4, 11, 31)    # 세션 판 수 구간: 1~3 · 4~10 · 11~30 · 31~
Y1_MIN_LOSS = 3                     # 97 조각 2 — 대시보드 머리에 연패 한 줄을 띄울 연패 수(지금 이만큼 이상 연패 중일 때만 · 근거 ROADMAP E1: 연패는 다음 판을 망친다는 근거가 없어 경고가 아니라 사실 한 줄)
Y1_RECENT_H = 6                     # 97 조각 2 — 그리고 마지막 경기가 이 시간 안일 때만(며칠 전 연패는 "지금" 이 아니다)
SESSION_MAX_ROWS = 500              # 세션 표는 최근 이만큼만(표 채우기·열 폭 재기가 줄 수에 비례 — TIMELINE_MAX_ROWS 와 같은 이유)
# 스쿼드 타임라인 · 가계부(12단계 · squad_timeline.py · trade_book.py) — 출전은 선발만(교체 명단 28 은 안 센다)
HOLD_RECENT_GAMES = 50              # 이 경기 수 안에 출전한 카드 = 보유 중
HOLD_GRACE_DAYS = 14                # 산 지 이만큼 안이면 "최근 구매 · 아직 안 씀"(평가 합계에 안 넣고 따로 소계)
TIMELINE_WINDOW = 20                # 사건 앞뒤 이만큼 경기의 승률·득실
# 영입 전후 기록(82) — 근거는 docs/ROADMAP "## 82단계". 앞뒤 100판 승률은 우연과 구분이 안 됐다(실측) — 그래서 "효과"로 안 부른다
ARRIVAL_MIN_GAMES = 100     # 앞뒤 각 이만큼은 있어야 줄을 낸다(U8)
ARRIVAL_WINDOW = 400        # 앞뒤로 견주는 최대 판수
ARRIVAL_RECENT = 10         # 앞 선수·같이 바뀜은 직전 이만큼을 본다 — 한 판 로테이션에 속지 않게
ARRIVAL_GAP = 30            # 이보다 오래 안 쓰면 다시 들어온 것으로 본다
ARRIVAL_BLIP = 5            # 자리 이동 — 이보다 짧게 다른 자리면 깜빡임(앞 구간에 합친다)
ARRIVAL_SQUAD_SWAP = 5      # 한 판에 이만큼 이상 새로 들면 "스쿼드 교체"
ARRIVAL_Z = 2.0             # 경기당 득실차 차이가 표준오차의 이만큼 넘으면 "범위 밖"
# 97 X2 포메이션 바꾼 전후 — 앞뒤 각 이만큼은 있어야 줄을 낸다. 실측(2026-11-11 · 큰 계정 14,644판 · 이웃 구간 14쌍): 짧은 쪽이 100 이상 4쌍 · 50 이상 9쌍 ·
# 30 으로 낮춰도 9쌍 · 20 이면 10쌍(남은 쌍은 3~23판 깜빡임 옆)이라 50 이 무릎이다. ARRIVAL_MIN_GAMES 100 을 그대로 쓰면 줄이 절반 넘게 빠진다
X2_MIN_GAMES = 50
TIMELINE_MIN_GAMES = 10             # 앞뒤 경기가 이보다 적으면 흐림(표본 흐림 규칙 — 1.2.1)
TIMELINE_MAX_ROWS = 1000            # 사건 표는 최근 이만큼 — 표 채우기·열 폭 재기가 줄 수에 비례한다
# 랭커 기록(13단계 · N1 랭커와 비교 · N2 선수 카드 [랭커 기록]) — 오픈API, 하루 캐시(store.ranker_stats)
RANKER_MIN_MATCHES = 10             # 랭커 표본(matchCount — 실측 1~20)이 이보다 적으면 흐림
RANKER_COMPARE_MAX = 40             # 비교 표는 많이 쓴 카드부터 이만큼 — 요청은 RANKER_STATS_BATCH 로 나눠 1번
# 선수로 구단주 찾기(2.1.1 · 12) — fifa.db match_squads 색인(store.backfill_squads)
CARD_OWNER_DAYS = 30                # 이만큼 안에 선발로 쓴 구단주만
ENHANCE_REQUEST_GAP_S = 1.0         # 강화 재료 목록 요청 간격(83) — 응답이 한 번에 1MB 쯤이라 몰아서 묻지 않는다
ENHANCE_DEFAULT_TARGET = 8          # 강화 비용 화면을 처음 열 때 목표 강화
CARD_NAME_SUGGESTIONS = 5           # 선수 이름 칸 자동완성 줄 수(사용자 2026-11-06)
CARD_NAME_MIN_CHARS = 1             # 이만큼 치면 후보를 찾는다 — 조합 중인 글자도 센다(사용자 2026-11-08 "민만 치면 안 나온다" · 옛 2)
SQUAD_BACKFILL_DELAY_S = 30         # 첫 화면 뒤 색인 백필 시작 — 1만 경기 첫 화면(공통 기준 3)에 끼지 않게
SQUAD_BACKFILL_TRAY_DELAY_S = 120   # 트레이로 켜졌으면(첫 화면 없음) 켠 뒤 이만큼
# 랭커 픽(2.1.1 · 6 — rankerpick.py) — 마지막 스냅숏 상위 RANKER_PICK_TOP 명의 최근 경기 하나. 화면(탭)이 보일 때만 받는다(U2)
RANKER_PICK_TOP = 200
RANKER_RECOMMEND_TOP = 1000         # 추천 후보(17단계 ③)는 이 순위 안만 — 범위 밖 줄은 켤 때 정리
RANKER_PICK_DAILY_REQ = 300         # 하루 오픈API 요청 상한(U2 — 개발 단계 키 하루 1,000 의 30%)
RANKER_PICK_STALE_DAYS = 3          # 이만큼 안에 받은 랭커는 다시 안 묻는다(닉네임이 바뀌었으면 바로 다시)
RANKER_PICK_MAX_AGE_DAYS = 14       # 마지막 경기가 이보다 오래된 랭커는 집계에서 뺀다(받은 날이 아니라 경기 날) — 초안
RANKER_PICK_GAP_S = 0.25            # 요청 사이 — 개발 단계 키 초당 5 미만
RANKER_PICK_429_WAIT_S = 60         # 429 를 받으면 이만큼 쉬고 한 번 더 → 또 429 면 그날 멈춘다(초당·하루 429 가 같은 코드라)
RANKER_PICK_MIN_RANKERS = 30        # 이보다 적은 랭커로 낸 카드 비율은 흐림(표본 흐림 규칙 — 1.2.1)
# 구단주 분포 v2(49단계 · ownerdist.py) — 사용자 앱이 자기 서비스 키로 1~3000위 구단주 150명의 최근 1000판을 받는다.
# 표본·층 가중은 2026-10-13 새 표본 검증(ROADMAP "49단계" 조각 ①)에서 통과한 값 그대로 — 바꾸면 검증을 다시 한다
OWNER_DIST_STRATA = (200, 1000, 3000)         # 층 상한 순위 — 1~200 · 201~1000 · 1001~3000
OWNER_DIST_STRATA_POP = (200, 800, 2000)      # 층 인구(= 가중) — 표본은 층당 같은 수라 가중이 모집단 비율을 되살린다
OWNER_DIST_PER_STRATUM = 50
OWNER_DIST_MATCHES = 1000                     # 구단주당 최근 판수
OWNER_DIST_PAGE = 100                         # 목록 한 번에 받는 상한
OWNER_DIST_WORKERS = 4                        # 한 구단주 안에서 상세를 받는 동시 요청 수
OWNER_DIST_MIN_GAMES = 800                    # 이만큼 못 받은 구단주는 분포에서 뺀다
OWNER_DIST_MAX_AGE_DAYS = 30                  # 마지막 경기가 바퀴 기준일보다 이만큼 오래면 뺀다
OWNER_DIST_MIN_OWNERS = 100                   # 제외 뒤 이보다 적으면 그 바퀴는 thin(분포로 안 쓴다) · 지표 하나가 이보다 적으면 그 지표만 41단계
OWNER_DIST_MIN_PER_STRATUM = 20               # 층 하나라도 이보다 적으면 thin — 합계만 보면 50+50+0 이 done 이 되어 가중이 조용히 틀어진다
OWNER_DIST_CHIP_P = 10                        # 칩: 내 백분위 ≤ 이 값(하위) 또는 ≥ 100 − 이 값(상위) — 새 표본 검증값(verify_new.CHIP_P)
OWNER_DIST_SURE_P = 50                        # 칩: 내 값 ±1.96se 안쪽 끝의 백분위가 이 값을 안 넘을 때만(verify_new.SURE_P · 2회차)
OWNER_DIST_DAILY_REQ = 200_000                # 하루 요청 상한 — 서비스 키 한도(2,000만)의 1%
OWNER_DIST_ROUND_REQ = 170_000                # 바퀴 요청 상한
OWNER_DIST_PERSON_REQ = 1020                  # 한 명분 최대(ouid 1 + 목록 10 + 상세 1000 + 여유) — 이만큼 남을 때만 시작
OWNER_DIST_429_WAIT_S = 60                    # 429 를 받으면 전원 이만큼 쉬고 한 번 더 → 또 429 면 그날 멈춘다
OWNER_DIST_ROUND_DAYS = 14                    # 직전 종료 뒤 이만큼 지나야 새 바퀴(②·③이 읽는다)
OWNER_DIST_ROUND_MAX_DAYS = 7                 # 시작 뒤 이만큼 안에 못 끝내면 dropped
OWNER_DIST_STALE_DAYS = 45                    # 분포가 이보다 낡으면 41단계 판정으로(②)
OWNER_DIST_FAIL_MAX = 3                       # dropped|aborted 연속 이만큼이면 토글 끔(③)
OWNER_DIST_SELFCHECK_REQ = 5000               # 누적 요청이 이보다 적은데 429 면 개발 키 오신고로 본다(③)
OWNER_DIST_SEED = 20261016                    # + 바퀴 시작일 ordinal + 층 번호
OWNER_DIST_TICK_S = 600                       # 예약이 "받을 차례인가"를 보는 간격(③ — 진행 바퀴가 있거나 새 바퀴 차례면 로더 시작)
OWNER_DIST_HALT_WAIT_MS = 2000                # [수집 기록 지우기] 가 rank.db 를 지우기 전 로더 멈춤을 기다리는 상한(③b — 화면 스레드가 멈춘다)
# 같은 OVR 비교 자료(122 · squadcmp.py) — 1만 명의 마지막 감독모드 선발을 사용자 서비스 키로. 근거는 DONE.md "## 3.15.1"(122단계)
SQUAD_CMP_TOP = 10_000                        # 마지막 스냅숏의 이 순위까지
SQUAD_CMP_SNAP_MAX_H = 36                     # 스냅숏이 이보다 오래면 받지 않고 수집 회차를 기다린다
SQUAD_CMP_REFRESH_DAYS = 7                    # 마지막으로 물은 뒤 이만큼 지나면 다시 묻는다
SQUAD_CMP_FAIL_DAYS = 3                       # gone·nogame 은 이만큼 뒤에 다시(format 은 다음 날)
SQUAD_CMP_KEEP_DAYS = 14                      # 선발을 받은 지(lineup_at) · 물은 지(checked_at) 이만큼 지나면 지운다 · 마지막 경기가 이보다 오래면 저장 안 함
SQUAD_CMP_MATCHES = 3                         # 감독모드 목록에서 보는 최근 경기 수
SQUAD_CMP_WORKERS = 8                         # 동시에 묻는 사람 수(사람 안에서는 차례로)
SQUAD_CMP_SERIAL_REQ = 50                     # 켠 뒤 첫 이만큼 요청은 한 명씩
SQUAD_CMP_DAILY_REQ = 40_000                  # 하루 요청 상한(서비스 키 한도의 0.2%)
SQUAD_CMP_PERSON_REQ = 5                      # 한 명분 최대(계정 1 + 목록 1 + 상세 3)
SQUAD_CMP_429_WAIT_S = 60                     # 429 → 전원 이만큼 쉬고 한 번 더 → 또 429 면 그날 멈춘다
SQUAD_CMP_SELFCHECK_REQ = 5_000               # 켠 뒤 누적 요청이 이보다 적은데 429 로 멈추면 개발 키로 보고 스스로 끈다
SQUAD_CMP_STREAK = 20                         # gone·format·빈 목록이 서로 다른 사람에서 이만큼 이어지면 저장 없이 멈춘다
SQUAD_CMP_FAIL_STREAK = 20                    # 5xx·연결 실패가 이만큼 이어지면 그 실행을 멈춘다
SQUAD_CMP_TRY_MAX = 3                         # 저장하지 않는 실패로 같은 사람을 하루에 묻는 횟수
SQUAD_CMP_TICK_S = 600                        # 예약 간격
SQUAD_CMP_FIRST_S = 60                        # 앱을 켠 뒤 첫 틱
SQUAD_CMP_HALT_WAIT_MS = 2000                 # [수집 기록 지우기] 가 rank.db 를 지우기 전 로더 멈춤을 기다리는 상한
SQUAD_CMP_UI_TIMEOUT_S = 1                    # 화면 스레드가 squads.db 를 여는 대기(잠겨 있으면 다음 틱에)
# 그 선발에 나온 카드의 시뮬레이터 채우기(조각 ②) — 카드 자동 채우기와 같은 로더가 이어서 한다(간격·형식 멈춤은 CARD_BACKFILL_*). 계수는 따로
SQUAD_CMP_CARD_DAILY_REQ = 400                # 하루 요청 상한(U9 — 카드 자동 채우기 600 과 따로)
SQUAD_CMP_CARD_TICK_REQ = 40                  # 틱 하나의 요청 상한
# 화면 계산(조각 ③ · squadcmp.compare) — 근거는 DONE.md "## 3.15.1단계 › 화면에 내는 값"
SQUAD_CMP_LINEUP_DAYS = 9                     # 남들 선발은 받은 지(lineup_at) 이만큼 안 · 경기 시각은 KEEP_DAYS(14) 안
SQUAD_CMP_GATE_LINEUP = 0.90                  # 관문 A — 스냅숏 사람 중 쓸 선발이 있는 비율
SQUAD_CMP_GATE_CARDS = 0.95                   # 관문 B — 그중 11장을 다 아는 비율(R8: 97% 에서 칸 평균 +6~+16점)
SQUAD_CMP_SEASON_DAYS = 7                     # 관문 C — 시즌 시작 뒤 이만큼 지나야 낸다
SQUAD_CMP_MIN_CELL = 100                      # 나를 뺀 같은 칸 인원이 이보다 적으면 견주지 않는다(둘째 줄도 같은 문턱)
SQUAD_CMP_GAMES_LO = 0.67                     # 둘째 줄(U6) — 내 판수의 이 배 ~ GAMES_HI 배인 사람
SQUAD_CMP_GAMES_HI = 1.5
SQUAD_CMP_TABLE_MIN = 10                      # 칸별 표에 내는 칸의 최소 인원(내 칸은 늘 낸다)
SQUAD_CMP_MY_SCAN = 20                        # 내 마지막 감독모드 선발을 찾을 때 보는 최근 경기 수(빈 판은 건너뛴다)
SQUAD_CMP_COLOR_Q = 25                       # 둘째 줄 안 위 이만큼 % 초록 · 아래 이만큼 % 빨강
# 카드 정보 자동 채우기(51단계 · cardcollect.py) — 카드 페이지 + 능력치 시뮬레이터 + 팀컬러 상세를 한 장부(card_backfill)로.
# 근거는 ROADMAP "## 51단계"(F1~F8 · U2) — 상한은 가계부(PRICE_FETCH_MAX)·칩(CHIP_FETCH_MAX)과 따로 센다
CARD_BACKFILL_DAILY_REQ = 600                 # 하루 요청 상한(U2 — 카드 한 장 = 페이지 + 시뮬레이터 2요청)
# 그중 팀컬러 상세 몫 — 2026-10-18 조각 ① 실측: 상세 한 장이 325KB(페이지 109KB · 시뮬레이터 71KB)라, 백필 둘째 날 팀컬러 수백 개가
# 몰리면 하루 내려받기가 ⑦ 상한 100MB 를 넘는다(600 × 325KB ≈ 195MB). 120 이면 39MB + 나머지 480 × 약 90KB ≈ 82MB
CARD_BACKFILL_TC_DAILY_REQ = 120
CARD_BACKFILL_DAYS = 30                       # 수요 = 검색한 구단주의 최근 이만큼 경기 양쪽 선발(G5)
CARD_BACKFILL_TICK_S = 600                    # 예약 간격
# 개발 PC 경기 수집(tools/dev_matches.py — 이 PC 전용 · 배포판은 안 읽는다). 근거는 ROADMAP "개발 PC 수집 확장" 2판
DEV_MATCH_TOP = 10_000                        # 대상 = rank.db 마지막 스냅숏 이 순위까지
DEV_MATCH_CAP_START = 30_000                  # 첫날 하루 요청 상한(단 1 — 1만 명 마지막 경기 한 판씩)
DEV_MATCH_CAP_GROWTH = 1.5                    # 전날이 막힘 없이 제시간에 끝났으면 다음 날 이만큼 곱한다
DEV_MATCH_CAP_MAX = 10_000_000                # 끝 상한 — 2026-11-11 사용자 "1000만으로" · 실제로는 할 일(단 2 평소 25만~70만 · 단 4 사람당 200 × 남은 사람)과 하루 6시간이 먼저 막는 천장 · 서비스 키 하루 2,000만의 절반. 그 전 100만 — 70만이던 11-02·03·04·08 은 단 2 에서 닿아 단 3·4 를 못 돌았다(2026-11-11 · 동시 64 초당 240 이면 약 70분 · 서비스 키 하루 2,000만의 5%)
DEV_MATCH_BACK_PER_PERSON = 200               # 단 4(거슬러 받기) 한 사람 하루 요청 상한 — 앞 순서 몇 명이 남는 상한을 다 먹지 않게 · 11-11 남은 8,730명이 경기가 오픈API 창(약 한 달) 밖으로 나가기 전에 끝나게 100 → 200
DEV_MATCH_DAY_HOURS = 6                       # 한 번 실행이 스스로 멈추는 시간 · "제시간" 기준
# 게임 중엔 개발 PC 수집을 안 한다(gameguard · 2026-11-08 — 11-06 게임이 "불법 프로그램 감지" 로 꺼진 시각에 dev_matches 가
# 초당 40번 요청 중이었다). 이름은 server/settings.GAME_PROCESSES 와 같다(서버는 config 를 import 하지 않아 따로 둔다)
GAME_PROCESSES = ("fczf.exe", "fclauncher.exe")
# 예약으로 도는 개발 PC 수집(dev_matches · dev_archive · run_unless_game)만 더 보는 게임 — 보안이 아니라 네트워크·디스크를 안 나누려고
# (2026-11-26 사용자가 배그를 할 때). 배포 앱(app_main.GameWatch)은 위 둘만 본다
DEV_GAME_PROCESSES = GAME_PROCESSES + ("tslgame.exe",)
GAME_CHECK_S = 15                             # 수집 중 게임이 켜졌나 다시 보는 간격(초) — 이름 목록만 읽어 싸다
DEV_MATCH_WORKERS = 96                        # 동시에 훑는 사람 수(사람 안에서는 차례로) · 2026-11-11 실측: 8 초당 39.5 · 16 69.7 · 32 135 · 64 240~296(429 0 · CPU 코어 0.8개) · 같은 날 사용자 "CPU 2코어까지" 로 96 — 넘치는 몫은 아래 초당 상한이 깎는다
DEV_MATCH_MAX_RPS = 400                       # 초당 요청 상한(모든 스레드 합) — 서비스 키 한도 초당 500 의 80%. 동시 수만 올리면 응답이 빠른 순간 500 을 넘는다
DEV_MATCH_PAGE = 100                          # 목록 한 번에 받는 수(넥슨 상한)
DEV_MATCH_429_WAIT_S = 60                     # 429 → 전원 쉬고 한 번 더 → 또 429 면 그날 멈춤(막힘)
DEV_MATCH_FAIL_STREAK = 20                    # 5xx·네트워크가 이만큼 연달아면 그날 멈춤(막힘 아님)
DEV_MATCH_BAD_REQ_MAX = 50                    # 키 거절이 아닌 400 이 한 실행에 이만큼이면 그날 멈춤(badreq) — 그 밖엔 그 요청만 버린다(11-15·16 에 실행마다 1개뿐인 400 으로 이틀 멈췄다)
DEV_MATCH_BLOCK_HOLD_DAYS = 3                 # 막힌 날 뒤 이만큼(달력 날) 절반 상한 유지
DEV_MATCH_FLOOR_DAYS = 1                      # 커서 없는 사람은 실행 날 이만큼 전 00:00 KST 보다 옛 경기에서 멈춘다
DEV_MATCH_MISSING_TRIES = 3                   # 상세 실패 경기를 이만큼 다시 받아 보고 포기
CARD_BACKFILL_FIRST_S = 120                   # 앱을 켠 뒤 첫 틱 — 첫 화면(공통 기준 3)에 안 끼게, 10분 안에 닫는 날도 조금은 채우게
CARD_BACKFILL_TICK_REQ = 40                   # 틱 하나의 요청 상한 — 600 을 한 틱에 몰지 않고 앱이 켜진 약 2.5시간에 퍼뜨린다
CARD_BACKFILL_GAP_S = 2                       # 요청 사이(취소로 끊긴다)
# 113 N29 — 모르는 카드가 이만큼이면 팀컬러를 안 보인다. 이 PC 라인업 4,000개에서 가려 봄(11-23): 주 팀컬러는 7장을 가려도 1.3%만
# 바뀌지만 관계까지 켜진 묶음은 1장 17% · 3장 39% 가 바뀐다 — 그 밑은 "실제와 다를 수 있습니다" 를 붙여 보인다
TC_UNKNOWN_HIDE = 4
TC_COMBO_MAX = 4   # 113 K2 — [이력] 위쪽에 보이는 팀컬러 줄 수(1280×720 에서 아래 이력 표가 다섯 줄은 남게)
CARD_BACKFILL_FORMAT_STOP = 5                 # 서로 다른 대상이 이만큼 이어 형식 실패하면 그날 멈춤(card_backfill_format)
CARD_MY_DAYS = 7                              # 요청 순서 ① — 확정 내 계정의 최근 이만큼 선발 카드 시세를 날마다(C5)
CARD_TRY_MAX = 3                              # 형식 실패가 이만큼이면 그 대상은 CARD_TRY_REST_DAYS 쉰다(card_tries)
CARD_TRY_REST_DAYS = 7
CARD_PRICE_KEEP_DAYS = 70                     # card_price_days 보관 — 출처와 무관(켤 때 CachePruneWorker 가 정리)
C6_PANEL_SHARE = 0.90                         # C6 표본 = 등장의 이 비율을 덮는 상위 카드(F5 기준 654장)
C6_REFRESH_DAYS = 7                           # 표본 카드 시세를 다시 읽는 간격(이상)
C6_GAP_MIN = 7                                # 주간 시세 변화가 쓰는 관측 간격(일) — 앱을 하루 안 켜도 9일
C6_GAP_MAX = 10
C6_MIN_CARDS = 200                            # 최근 7일 간격 조건을 만족한 관측이 이보다 적으면 "모으는 중"
C6_RECENT_DAYS = 7                            # 위 "최근" 의 길이 · 많이 오른·내린 카드도 이 안의 관측에서
C6_TOP_N = 10                                 # 많이 오른·내린 카드 줄 수
# 12-09 실데이터(짝 2,528) — 백필이 7일마다 이틀에 몰아 읽어 나머지 날은 2~5장이고 그 막대가 ±15% 튀었다 → 주마다 막대 하나
C6_WEEK_MIN_CARDS = 50                        # 한 주 막대의 최소 짝 수 — 밑이면 그 주는 안 그린다(그 주 관측은 오른·내린 표에는 남는다)
# 산출 기준과 같은 제외 규칙(12-06 대조 ③) — 실데이터에서 짝의 5% · 큰 주의 중앙값을 최대 1%p 움직였다. 출시 7일 규칙은 출시일 자료가 없어 안 쓴다
C6_EXCLUDE_GRADE_FROM = 12                    # 이 강화 이상(12·13강)은 매물이 드물어 값이 튄다
C6_MIN_START_BP = 100_000                     # 앞 관측 시세가 이보다 싸면 뺀다(1 BP 단위 · 10만 BP)
C6_DROP_SAME = True                           # 앞뒤 시세가 똑같은 짝(거래가 없어 값이 안 움직인 카드)은 뺀다
C5_DEFAULT_GAP_DAYS = 7                       # 선발 11장 시세 변화 기본 — 이만큼 전 ↔ 오늘
C5_NEAREST_MAX_DAYS = 3                       # 고른 날에 시세 관측이 없으면 그 앞 가장 가까운 관측일을 이만큼까지
C2_GAP_MAX = 1                                # 팀컬러 상성 — 전력 차 절댓값이 이 안인 경기만
# 경기 기록 spPosition(0~27) → 능력치 시뮬레이터 포지션 칸(16칸 — position_ovrs 의 키). 2026-10-18 조각 ① 실측: 시뮬레이터가 주는 칸은
# ST LW CF RW CAM LM CM RM CDM LWB CB RWB LB SW RB GK 열여섯 — 좌우가 갈린 자리(RCB·LCB 등)는 가운데 칸으로. 28(SUB)은 없다
SIM_POS_OF = {
    0: "GK", 1: "SW", 2: "RWB", 3: "RB", 4: "CB", 5: "CB", 6: "CB", 7: "LB", 8: "LWB",
    9: "CDM", 10: "CDM", 11: "CDM", 12: "RM", 13: "CM", 14: "CM", 15: "CM", 16: "LM",
    17: "CAM", 18: "CAM", 19: "CAM", 20: "CF", 21: "CF", 22: "CF", 23: "RW", 24: "ST", 25: "ST", 26: "ST", 27: "LW",
}
# 11-lite 랭커 기반 추천(17단계 — rankerpick.recommend). 문턱 10 근거: 2026-10-06 스냅숏 1,000위 안에서 10명 이상인
# 팀컬러가 52개 중 23개 · 그 23개가 1,000명 중 938명(94%) — 대부분의 사람은 추천을 받고, 그 밖은 "N명뿐"이 맞다
RANK_TREND_CUTS = (1, 10, 50, 100, 200)  # 랭킹 추이의 컷 그래프(1위 실선 · 나머지 점선) — "상위 구간 200위"까지
RECOMMEND_MIN_RANKERS = 10         # 내 팀컬러 후보가 이보다 적으면 추천 안 함
RECOMMEND_MIN_USERS = 3             # 대체 카드는 후보 중 이만큼 이상이 쓴 것만(한두 명의 취향을 추천으로 내지 않게)
RECOMMEND_FETCH_MAX = 20            # ③ 모자랄 때 1,000위 안에서 더 받는 랭커 — 최대 60요청(하루 상한 안)
RECOMMEND_OPPONENT_MAX = 200        # ② 내 DB 의 상대 후보 상한(순위 순) — 경기 본문을 읽어 그리기 예산(0.3초) 안에
# 스펙업 순서(121단계 · specup.py)
SPECUP_MIN_USERS = 5               # 후보 카드 — 같은 팀컬러 랭커가 같은 자리 줄에 이만큼 쓴 것만(U2 · RECOMMEND_MIN_USERS 와 따로)
SPECUP_GRADES = (8, 9, 10, 11)     # 사는 강화(U3) · 아래 둘은 설정 체크로 더한다
SPECUP_GRADES_MORE = (12, 13)
SPECUP_OPPONENT_MAX = 1500         # 랭커 선발을 읽는 상한 — 11-24 실측(경기 40,379): 같은 팀컬러 최다 1,205명 · 선발을 아는 642명 읽기 0.2초라 안 걸린다
SPECUP_SALARY_CAP = 315            # 팀 급여 상한(선발 11명 · U14) — 2026-10-29 넥슨 공지 6337. 업데이트마다 오른다(check_api 가 내 선발 합과 대조)
SPECUP_CHUNK = {"적게": 1.0, "많이": 0.7}   # 묶음 굵기 — 뒤 걸음 효율이 앞의 이 배수보다 높으면 앞을 건너뛴다(1 = 거꾸로일 때만)
SPECUP_FETCH_MAX = 260             # 하루 요청 상한(쓰임 specup) — 근거는 DONE.md 121 "조각 ② 결과"
# 추천 구단가치 구간 경계(BP) — 칸 테두리 색(U8). 1만 명 분위(11-23 스냅숏)가 10% 49억 · 25% 86억 · 중앙 159억 · 75% 293억 · 90% 572억 · 99% 2,008억
SPECUP_VALUE_EDGES = tuple(x * 100_000_000 for x in (50, 100, 200, 300, 500, 1000, 2000))
SPECUP_MANUAL_MAX = 8              # 직접 넣는 카드 — 하루 상한을 같이 쓴다(카드마다 요청 둘)
SPECUP_COMBO_CHARS = 14            # 직접 넣기 콤보 폭(글자) — 1280 창에서 한 줄에 들어가게
SPECUP_HINT_EMPTY = 3              # 살 카드가 없는 자리가 이만큼이고 12·13강이 꺼져 있으면 켜 보라고 알린다
SPECUP_LINEUP_SCAN = 60            # 내 선발을 찾으려고 먼저 읽는 최근 경기 수(전부 표시한 판·빈 판이면 저장 전체)
# 특성 몫(32단계 U7) — 하루 RANKER_PICK_DAILY_REQ 에서 1~200 다시 확인(3일마다 67명 × 목록·상세 2 = 134)과 추천 ③(20명 × 3 = 60)을
# 먼저 떼고 남은 것(106)만 특성 201~500 이 쓴다 — 특성 탭을 먼저 연 날 랭커 픽·[추천] 이 상한에 걸리지 않게(검토 B)
TRAIT_API_SHARE = RANKER_PICK_DAILY_REQ - 2 * -(-RANKER_PICK_TOP // RANKER_PICK_STALE_DAYS) - 3 * RECOMMEND_FETCH_MAX

# .env 쓰기 — 다른 실행본(설치판·포터블)이 같은 파일을 열고 있으면 os.replace 가 PermissionError 를 낸다.
ENV_WRITE_RETRY = (3, 0.2)  # (다시 시도 횟수, 간격 초)


def _rewrite_env(var: str, value: str | None) -> None:
    """.env 의 그 한 줄만 바꾼다(value 가 None 이면 그 줄을 지운다 · 다른 줄은 그대로).

    임시 파일에 다 쓴 뒤 os.replace 로 바꾼다 — 쓰는 도중 죽거나 다른 실행본이 읽으면
    반쯤 쓴 .env(키가 사라진)를 보게 된다. 끝내 못 바꾸면 OSError 를 그대로 올린다(호출부가 잡는다).
    """
    if DEMO:
        # 둘러보기 — 토글·키 저장이 전부 여기를 지난다. 예외라 부른 쪽의 전역도 안 바뀐다(set_* 는 저장 뒤에 바꾼다)
        raise OSError("둘러보기에서는 저장하지 않습니다")
    lines = []
    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    lines = [ln for ln in lines if not ln.strip().startswith(f"{var}=")]
    if value is not None:
        lines.append(f"{var}={value}")
    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = ENV_PATH.with_name(f"{ENV_PATH.name}.{os.getpid()}.tmp")
    tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    tries, gap = ENV_WRITE_RETRY
    try:
        for i in range(tries + 1):
            try:
                os.replace(tmp, ENV_PATH)
                break
            except PermissionError:
                if i == tries:
                    raise
                time.sleep(gap)
    finally:
        tmp.unlink(missing_ok=True)


def _save_env(var: str, value: str) -> None:
    """.env 의 그 한 줄만 바꾼다 — 이 프로세스의 환경 변수도 같이(_rewrite_env 의 규칙)."""
    _rewrite_env(var, value)
    os.environ[var] = value


def install_id() -> str:
    """서버 모드의 설치 ID — .env 에 있으면 그것, 없으면 무작위로 만들어 적는다. 서버 주소가 없으면 ""(만들지 않는다).
    이름·키와 무관한 값이고, 상한이 아니라 문제 추적용이다(아무나 새로 만들 수 있다)."""
    if not SERVER_URL:
        return ""
    cur = os.getenv(INSTALL_ID_VAR, "").strip()
    if cur:
        return cur
    import uuid
    new = uuid.uuid4().hex
    try:
        _save_env(INSTALL_ID_VAR, new)
    except OSError:
        os.environ[INSTALL_ID_VAR] = new  # 못 적어도 이번 실행은 같은 값으로
    return new


def save_api_key(key: str) -> None:
    """키를 .env 에 쓰고 이 프로세스의 API_KEY 도 바꾼다.

    API_KEY 를 재할당하므로 다른 모듈은 `from config import API_KEY` 가 아니라
    `config.API_KEY` 로 읽어야 한다.
    """
    global API_KEY, KEY_STATE
    key = key.strip()
    if key != API_KEY and OWNER_DIST_ON:
        # 구단주 분포 토글은 "이 키가 서비스 단계"라는 자가 신고다 — 키가 바뀌면 신고도 무효(끄기를 먼저: 못 끄면 키도 안 바꾼다)
        set_owner_dist(False, "key")
    if key != API_KEY and SQUAD_CMP_ON:
        set_squad_cmp(False, "key")   # 122 — 같은 자가 신고
    if key and _store_in_cred(key):
        API_KEY, KEY_STATE = key, "ok"
        return
    if not key and cred_allowed():
        _cred_delete()   # 빈 키로 지우는 길 — 자격 증명에 옛 키가 남아 다음 시작에 되살아나지 않게
    _save_env(API_KEY_VAR, key)   # 자격 증명을 못 쓰는 자리(테스트·다른 폴더·막힌 PC)는 옛 그대로 .env
    API_KEY = key
    KEY_STATE = "ok" if key else "none"


def _store_in_cred(key: str) -> bool:
    """키를 자격 증명에 쓰고 → 다시 읽어 같을 때만 .env 줄을 지운다(J5 — 옮기다 죽어도 키가 사라지지 않는다).
    False 면 아무것도 바뀐 게 없는 것으로 보고 부른 쪽이 .env 에 쓴다. .env 줄을 못 지우면 그 줄이 옛 키로 남아 다음 시작에 이기므로
    이것도 False(= 새 키를 .env 에 써서 그 줄을 덮는다)."""
    if not cred_allowed() or not _cred_write(key):
        return False
    try:
        if _cred_read() != key:
            return False
    except OSError:
        return False
    try:
        _rewrite_env(API_KEY_VAR, None)
    except OSError:
        return False
    os.environ.pop(API_KEY_VAR, None)
    return True


def reload_key() -> str:
    """키를 .env·자격 증명에서 다시 읽는다 — 키 관문의 조용한 다시 읽기·[다시 읽기]. 새 상태를 돌려준다.
    save_api_key 를 거치지 않는다 — 그쪽은 `"" != key` 로 구단주 분포 토글을 "key" 사유로 끈다(M60)."""
    global API_KEY, KEY_STATE
    API_KEY, KEY_STATE = _resolve_key()
    return KEY_STATE


def migrate_key_to_cred() -> str:
    """켤 때 .env 에 키가 남아 있으면 자격 증명으로 옮기고 그 줄을 지운다(J5). 앱 주 프로세스 시작에서 한 번만 —
    config import 때가 아니다(dev_archive·measure_cards·check_api 가 앱과 같이 .env 를 다시 쓰지 않게).
    "moved"(옮김) · "none"(옮길 것 없음) · "skip"(자격 증명을 안 쓰는 자리·못 읽음) · "fail"(못 써서 .env 그대로)."""
    global API_KEY, KEY_STATE
    if not cred_allowed():
        return "skip"
    vals = _read_env_disk()
    if vals is None:
        return "skip"
    env_key = (vals.get(API_KEY_VAR) or "").strip()
    if not env_key:
        return "none"
    if not _store_in_cred(env_key):
        return "fail"
    API_KEY, KEY_STATE = env_key, "ok"
    return "moved"


def set_web_data(on: bool) -> None:
    """넥슨 홈페이지 데이터 읽기를 켜고 끈다 — 저장하고 다음 요청부터 바로 반영."""
    global WEB_DATA
    _save_env(WEB_DATA_VAR, "1" if on else "0")
    WEB_DATA = on
    if not on and RANK_COLLECT:
        # 웹 데이터를 끄면 수집도 끈다 — 웹 데이터를 다시 켜도 수집은 따로 다시 고르게(조용히 되살아나지 않게)
        set_rank_collect(False)
    if not on and CARD_BACKFILL_ON:
        set_card_backfill(False)   # 같은 이유 — 카드 정보 자동 채우기도 따로 다시 켜게(51단계 5판)


def set_rank_collect(on: bool) -> None:
    """랭킹 수집을 켜고 끈다 — 저장하고 이 프로세스에도 바로 반영. 켤 때마다 켠 시각을 새로 적는다(read_rank_on_at)."""
    global RANK_COLLECT
    if on:
        _save_env(RANK_COLLECT_ON_AT_VAR, datetime.now().isoformat(timespec="microseconds"))
    _save_env(RANK_COLLECT_VAR, "1" if on else "0")
    RANK_COLLECT = on


def set_owner_dist(on: bool, reason: str = "") -> None:
    """구단주 분포 토글 — 켜면 지금 시각(개발 키 오신고·연속 실패 판정의 시작점), 끄면 빈 값과 사유(devkey|fail|key · 사용자가 끄면 "")."""
    global OWNER_DIST_ON, OWNER_DIST_OFF
    at = datetime.now().isoformat(timespec="seconds") if on else ""
    why = "" if on else reason
    _save_env(OWNER_DIST_VAR, at)
    _save_env(OWNER_DIST_OFF_VAR, why)
    OWNER_DIST_ON, OWNER_DIST_OFF = at, why


def set_squad_cmp(on: bool, reason: str = "") -> None:
    """같은 OVR 비교 자료 토글(122) — 켜면 지금 시각(개발 키 판정의 시작점), 끄면 빈 값과 사유(devkey|key|blocked · 사용자가 끄면 "").
    지우기는 예약(app_main.SquadCmpScheduler.sync)이 한다 — 끈 자리가 어디든 다음 sync·틱이 상태로 판정해 지운다."""
    global SQUAD_CMP_ON, SQUAD_CMP_OFF
    at = datetime.now().isoformat(timespec="seconds") if on else ""
    why = "" if on else reason
    _save_env(SQUAD_CMP_VAR, at)
    _save_env(SQUAD_CMP_OFF_VAR, why)
    SQUAD_CMP_ON, SQUAD_CMP_OFF = at, why


def set_card_backfill(on: bool, reason: str = "") -> None:
    """카드 정보 자동 채우기 토글 — 켜면 지금 시각(막힘이 이어진 날은 이 뒤 날만 센다), 끄면 빈 값과 사유(blocked · 사용자가 끄면 "")."""
    global CARD_BACKFILL_ON, CARD_BACKFILL_OFF
    at = datetime.now().isoformat(timespec="seconds") if on else ""
    why = "" if on else reason
    _save_env(CARD_BACKFILL_VAR, at)
    _save_env(CARD_BACKFILL_OFF_VAR, why)
    CARD_BACKFILL_ON, CARD_BACKFILL_OFF = at, why


def read_rank_on_at() -> str | None:
    """수집을 마지막으로 켠 시각(.env 를 디스크에서 다시) — 없으면 None(옛 버전에서 켠 사람). 못 읽으면 None."""
    vals = _read_env_disk()
    return ((vals or {}).get(RANK_COLLECT_ON_AT_VAR) or "").strip() or None


def _read_collect_gate(version: int) -> bool:
    """디스크의 .env 로 다시: 웹 데이터 · 수집 켜짐 · 안내 version 이상 동의. 못 읽으면 False(쓰지 않는 쪽으로)."""
    vals = _read_env_disk()
    if vals is None:
        return False
    try:
        accepted = int((vals.get(NOTICE_VAR) or "0").strip() or 0)
    except ValueError:
        accepted = 0
    return ((vals.get(WEB_DATA_VAR) or "0").strip() == "1" and (vals.get(RANK_COLLECT_VAR) or "0").strip() == "1"
            and accepted >= version)


def read_person_allowed() -> bool:
    """사람별 표에 써도 되나 — 디스크의 .env 로 다시(다른 실행본·손 수정): 웹 데이터 · 수집 · 안내 META_NOTICE_VERSION 동의.
    못 읽으면 False(쓰지 않는 쪽으로)."""
    return _read_collect_gate(META_NOTICE_VERSION)


def read_opp_rank_allowed() -> bool:
    """상대 순위 구간(N23 match_opp_rank)을 채워도 되나 — read_person_allowed 와 같되 안내는 OPP_RANK_NOTICE_VERSION.
    사람별 관문(6)만 넘은 옛 동의자는 새 안내(9)를 보기 전까지 쌓이지 않는다."""
    return _read_collect_gate(OPP_RANK_NOTICE_VERSION)


def read_fc_games_allowed() -> bool:
    """사람별 챔스 이상 판수(57 ⓪ fc_games)를 쌓아도 되나 — 안내 FC_GAMES_NOTICE_VERSION. 사람별 관문(6)만 넘은 옛 동의자는
    새 안내(13)를 보기 전까지 쌓이지 않는다(read_opp_rank_allowed 와 같은 까닭)."""
    return _read_collect_gate(FC_GAMES_NOTICE_VERSION)


def read_env_switches() -> tuple[bool, bool]:
    """.env 를 디스크에서 다시 읽어 (웹 데이터, 랭킹 수집) — 다른 실행본이 바꿨을 수 있다(D6 로 껐다든지).

    load_dotenv 는 이미 든 환경 변수를 덮지 않아서 못 쓴다. 읽은 값으로 이 프로세스의 전역도 맞춘다.
    """
    global WEB_DATA, RANK_COLLECT
    vals = _read_env_disk()
    if vals is None:
        return WEB_DATA, RANK_COLLECT  # 못 읽으면 아는 값 그대로
    WEB_DATA = (vals.get(WEB_DATA_VAR) or "0").strip() == "1"
    RANK_COLLECT = (vals.get(RANK_COLLECT_VAR) or "0").strip() == "1"
    return WEB_DATA, RANK_COLLECT


def accept_notice(web_data: bool) -> None:
    """이용 안내 동의 — 웹 데이터 선택과 같이 저장한다(고지 없이 켜진 채 남지 않게)."""
    global NOTICE_ACCEPTED
    set_web_data(web_data)
    _save_env(NOTICE_VAR, str(NOTICE_VERSION))
    NOTICE_ACCEPTED = NOTICE_VERSION


def notice_needed() -> bool:
    """처음 동의가 필요한가 — 이게 참이면 창·수집·업데이트 확인·ELO 기록이 전부 멈춘다.
    v1(1.0.x) 동의자도 여기 든다 — v2 의 수집·ELO 안내를 아직 못 봤다(ROADMAP 1.3.1 검토 B 4-1)."""
    return NOTICE_ACCEPTED < NOTICE_BASE_VERSION


def notice_update_pending() -> bool:
    """옛 동의(기본 범위는 계속 돎) + 새 안내를 아직 안 봄 — 창을 사용자에게 보일 때 한 번 다시 묻는다.
    남은 바뀐 점이 수집 쪽뿐이면(NOTICE_COLLECT_ONLY_FROM 이상) 수집을 켠 사람에게만 — 통째로 RANK_COLLECT 를 붙이면
    수집을 끈 5 이하 동의자가 시세·칩 자동 읽기(4·5)를 영영 못 받는다(32단계 검토 A [상])."""
    if not NOTICE_BASE_VERSION <= NOTICE_ACCEPTED < NOTICE_VERSION:
        return False
    return RANK_COLLECT or NOTICE_ACCEPTED < NOTICE_COLLECT_ONLY_FROM


def track_allowed() -> bool:
    """따라가기 계정의 하루 ELO 기록 — 그 안내(TRACK_NOTICE_VERSION)에 동의한 뒤부터."""
    return NOTICE_ACCEPTED >= TRACK_NOTICE_VERSION


def price_auto_allowed() -> bool:
    """가계부 평가용 시세를 자동으로 읽어도 되나 — 그 안내(PRICE_NOTICE_VERSION) 동의 + 웹 데이터 켜짐."""
    return WEB_DATA and NOTICE_ACCEPTED >= PRICE_NOTICE_VERSION


def chip_auto_allowed() -> bool:
    """축구장 칩의 카드 정보를 자동으로 읽어도 되나 — 그 안내(CHIP_NOTICE_VERSION) 동의 + 웹 데이터 켜짐."""
    return WEB_DATA and NOTICE_ACCEPTED >= CHIP_NOTICE_VERSION


def meta_person_allowed() -> bool:
    """사람별 표(상위 20 연속·최고점·첫 챔스·시즌 FC)에 써도 되나 — 이 프로세스 값으로. 쓰기 직전엔 read_person_allowed 로 다시."""
    return (not notice_needed() and WEB_DATA and RANK_COLLECT and NOTICE_ACCEPTED >= META_NOTICE_VERSION)


def fc_games_view_allowed() -> bool:
    """57 K11 보상판(fc_games 를 읽는다)을 보여도 되나 — 이 프로세스 값으로(meta_person_allowed 꼴). 쓰기는 read_fc_games_allowed."""
    return (not notice_needed() and WEB_DATA and RANK_COLLECT
            and NOTICE_ACCEPTED >= max(META_NOTICE_VERSION, FC_GAMES_NOTICE_VERSION))


def ranker_pick_allowed() -> bool:
    """랭커 픽을 받아도 되나 — 랭킹 수집이 켜져 있고(웹 데이터·처음 동의 포함) 그 안내 버전에 동의했을 때(U1).
    수집 토글 하나로 묶었다 — 켜는 사람이 이미 "다른 구단주 데이터를 모은다"에 동의했다."""
    return (not notice_needed() and WEB_DATA and RANK_COLLECT
            and NOTICE_ACCEPTED >= RANKER_PICK_NOTICE_VERSION)


def opp_score_allowed() -> bool:
    """57 K3 경기 목록에 상대 점수를 보여도 되나 — N23 과 같은 관문(수집 켜짐 + 안내 9) + 안내 14. 내 계정 경기만인지는 EloLoader 가 본다."""
    return (not notice_needed() and WEB_DATA and RANK_COLLECT
            and NOTICE_ACCEPTED >= max(OPP_RANK_NOTICE_VERSION, OPP_SCORE_NOTICE_VERSION))


def trait_allowed() -> bool:
    """포지션 특성을 받아도 되나 — 랭커 픽 조건(수집 켜짐 포함) + 특성 안내(TRAIT_NOTICE_VERSION) 동의."""
    return ranker_pick_allowed() and NOTICE_ACCEPTED >= TRAIT_NOTICE_VERSION


def my_trait_allowed() -> bool:
    """57 K12 내 스쿼드 특성(내 닉네임을 스쿼드메이커에 보낸다)을 받아도 되나 — 특성 관문 + 안내 14. 지우는 조건은 이것의 부정
    (MainWindow.purge_ranker_pick_data — 관문이 어긋나면 지우고 다시 받기를 되풀이한다 · 1회차 A[상]4)."""
    return trait_allowed() and NOTICE_ACCEPTED >= MY_TRAIT_NOTICE_VERSION


def tactic_block() -> str:
    """저장 전술(110 ④)을 못 받는 까닭 — "" 이면 받아도 된다. 차례는 특성(trait_status)과 같다: 안내 18 을 먼저 보면
    수집을 끈 사람에게도 [안내 보기]가 뜬다(U7 — 수집을 켠 사람에게만 다시 묻는다). 처음 동의 전은 맨 앞이다."""
    if notice_needed():
        return "notice"
    if not WEB_DATA:
        return "off_web"
    if not RANK_COLLECT:
        return "off_collect"
    return "" if NOTICE_ACCEPTED >= TACTIC_NOTICE_VERSION else "notice"


def tactic_allowed() -> bool:
    return not tactic_block()


def specup_allowed() -> bool:
    """[스펙업 순서](121) 화면이 보이는 동안 카드 시세·능력치를 자동으로 읽어도 되나 — 처음 동의 · 웹 데이터 · 안내 17.
    카드 자동 채우기 토글은 안 본다(U12). 저장된 값으로 순서를 세우는 쪽은 이 관문과 무관하다(받기만 막는다)."""
    return not notice_needed() and WEB_DATA and NOTICE_ACCEPTED >= SPECUP_NOTICE_VERSION


def predict_check_allowed() -> bool:
    """예측 되짚기(B8)로 넥슨 웹에 물어도 되나 — 디스크의 .env 로 다시(트레이에서 새 안내를 안 본 사람에게 안 나가게)."""
    return _read_collect_gate(PREDICT_CHECK_NOTICE_VERSION)


def owner_dist_v2_allowed() -> bool:
    """새 구단주 분포 바퀴에 자리 재료(pos_json)까지 계산해도 되나 — 디스크의 .env 로(트레이에서 새 안내를 안 본 사람은 v2 NULL)."""
    return _read_collect_gate(OWNER_DIST_V2_NOTICE_VERSION)


def owner_dist_prereq() -> bool:
    """구단주 분포의 전제(이 프로세스 값) — 처음 동의 · 웹 데이터 · 랭킹 수집 · 안내 OWNER_DIST_NOTICE_VERSION 동의.
    전제가 꺼지면 받은 분포까지 지운다 — 토글만 끈 것(분포는 남김)과 다르다."""
    return (not notice_needed() and WEB_DATA and RANK_COLLECT
            and NOTICE_ACCEPTED >= OWNER_DIST_NOTICE_VERSION)


def owner_dist_allowed() -> bool | None:
    """구단주 분포를 받아도 되나 — 전제 + 토글 + 키(이 프로세스 값). 예약은 매 틱 read_owner_dist 로 디스크도 다시 본다.
    키를 읽지 못한 상태(KEY_STATE "fail")는 None — 모른다(J8 보험 ⓐ). 거짓으로 돌려주면 빈 키를 "토글 꺼짐" 으로 읽는다."""
    if KEY_STATE == "fail":
        return None
    return owner_dist_prereq() and bool(OWNER_DIST_ON) and bool(API_KEY)


def read_owner_dist() -> tuple[bool, bool] | None:
    """.env 를 디스크에서 다시 읽어 구단주 분포의 (전제, 토글·키) — 다른 실행본·손 수정. 토글·사유 전역도 맞춘다.
    전제·토글은 이 프로세스 값과 **둘 다** 켜져야 켜짐이다. 못 읽으면 None — 모르는 상태라 아무것도 하지 않는다
    (False 로 돌려주면 .env 를 잠깐 못 읽은 것만으로 받은 분포를 지운다). 키를 읽지 못한 상태(KEY_STATE "fail")도 None 이다(J8 보험 ⓐ —
    빈 키가 "토글·키 꺼짐" 으로 보여 돌던 바퀴를 끝내고 지운다). fail→ok 는 키 관문에서만 일어나므로 여기서 다시 읽지 않는다."""
    global OWNER_DIST_ON, OWNER_DIST_OFF
    if KEY_STATE == "fail":
        return None
    vals = _read_env_disk()
    if vals is None:
        return None
    OWNER_DIST_ON = (vals.get(OWNER_DIST_VAR) or "").strip()
    OWNER_DIST_OFF = (vals.get(OWNER_DIST_OFF_VAR) or "").strip()
    try:
        accepted = int((vals.get(NOTICE_VAR) or "0").strip() or 0)
    except ValueError:
        accepted = 0
    disk = ((vals.get(WEB_DATA_VAR) or "0").strip() == "1" and (vals.get(RANK_COLLECT_VAR) or "0").strip() == "1"
            and accepted >= OWNER_DIST_NOTICE_VERSION)
    return disk and owner_dist_prereq(), bool(OWNER_DIST_ON) and bool(API_KEY)


def squads_db_path() -> Path:
    """같은 OVR 비교 자료(122) — fifa.db·rank.db 와 따로(백업에 안 들어가고 지우기가 서로 안 막힌다). rank.db **옆**으로 계산한다 —
    상수로 두면 RANK_DB_PATH 만 임시 폴더로 옮긴 테스트가 예약·지우기를 돌릴 때 개발 PC 의 진짜 자료를 지운다."""
    return RANK_DB_PATH.with_name("squads.db")


def squad_cmp_open() -> bool:
    """같은 OVR 비교 자료가 이 버전에 열려 있나 — 조각 ①② 동안은 안내 번호 99 로 닫아 둔다(토글·저장 공간 줄을 숨긴다)."""
    return SQUAD_CMP_NOTICE_VERSION <= NOTICE_VERSION


def squad_cmp_prereq() -> bool:
    """같은 OVR 비교 자료(122)의 전제(이 프로세스 값) — 처음 동의 · 웹 데이터 · 랭킹 수집 · 안내 SQUAD_CMP_NOTICE_VERSION 동의."""
    return (not notice_needed() and WEB_DATA and RANK_COLLECT
            and NOTICE_ACCEPTED >= SQUAD_CMP_NOTICE_VERSION)


def squad_cmp_allowed() -> bool | None:
    """받아도 되나 — 전제 + 토글 + 키(이 프로세스 값). 키를 읽지 못한 상태(KEY_STATE "fail")는 None(모른다 — owner_dist_allowed 와 같은 까닭)."""
    if KEY_STATE == "fail":
        return None
    return squad_cmp_prereq() and bool(SQUAD_CMP_ON) and bool(API_KEY)


def read_squad_cmp() -> bool | None:
    """.env 를 디스크에서 다시 읽어 같은 OVR 비교 자료가 켜졌나 — 다른 실행본·손 수정. 토글·사유 전역도 맞춘다. 디스크와 이 프로세스 값이
    **둘 다** 허락해야 참. 전제와 토글을 가르지 않는다 — 어느 쪽이 꺼져도 받은 선발을 지운다(W3). 못 읽거나 키 상태 "fail" 이면 None —
    받지도 지우지도 않는다(False 로 돌려주면 .env 를 잠깐 못 읽은 것만으로 1만 명분을 지운다)."""
    vals = None if KEY_STATE == "fail" else _read_env_disk()
    return None if vals is None else _squad_cmp_of(vals)


def _squad_cmp_of(vals: dict) -> bool:
    global SQUAD_CMP_ON, SQUAD_CMP_OFF
    SQUAD_CMP_ON = (vals.get(SQUAD_CMP_VAR) or "").strip()
    SQUAD_CMP_OFF = (vals.get(SQUAD_CMP_OFF_VAR) or "").strip()
    try:
        accepted = int((vals.get(NOTICE_VAR) or "0").strip() or 0)
    except ValueError:
        accepted = 0
    disk = ((vals.get(WEB_DATA_VAR) or "0").strip() == "1" and (vals.get(RANK_COLLECT_VAR) or "0").strip() == "1"
            and accepted >= SQUAD_CMP_NOTICE_VERSION)
    return disk and squad_cmp_allowed() is True


def card_backfill_allowed() -> bool:
    """카드 정보 자동 채우기를 해도 되나(이 프로세스 값) — 처음 동의 · 웹 데이터 · 안내 CARD_BACKFILL_NOTICE_VERSION · 토글.
    랭킹 수집은 안 본다(U5 — 카드 정보는 사람과 이어지지 않는다). 예약은 매 틱 read_card_backfill 로 디스크도 다시 본다."""
    return (not notice_needed() and WEB_DATA and NOTICE_ACCEPTED >= CARD_BACKFILL_NOTICE_VERSION
            and bool(CARD_BACKFILL_ON))


def read_card_backfill() -> bool | None:
    """.env 를 디스크에서 다시 읽어 카드 정보 자동 채우기가 켜졌나 — 다른 실행본·손 수정. 토글·사유 전역도 맞춘다.
    디스크와 이 프로세스 값이 **둘 다** 허락해야 참이다. 못 읽으면 None — 그 틱은 아무것도 안 한다(켜지도 끄지도 않음)."""
    vals = _read_env_disk()
    return None if vals is None else _card_backfill_of(vals)


def _card_backfill_of(vals: dict) -> bool:
    global CARD_BACKFILL_ON, CARD_BACKFILL_OFF
    CARD_BACKFILL_ON = (vals.get(CARD_BACKFILL_VAR) or "").strip()
    CARD_BACKFILL_OFF = (vals.get(CARD_BACKFILL_OFF_VAR) or "").strip()
    try:
        accepted = int((vals.get(NOTICE_VAR) or "0").strip() or 0)
    except ValueError:
        accepted = 0
    disk = (vals.get(WEB_DATA_VAR) or "0").strip() == "1" and accepted >= CARD_BACKFILL_NOTICE_VERSION
    return disk and card_backfill_allowed()


def _int0(v) -> int:
    try:
        return int(str(v or "").strip() or 0)
    except ValueError:
        return 0


def track_hourly_allowed() -> bool:
    """1시간 기록(137)을 받아도 되나(이 프로세스 값) — 처음 동의 · 웹 데이터 · 토글에 적힌 판 ≥ TRACK_HOURLY_NOTICE_VERSION(R12).
    랭킹 수집은 안 본다(따로 켜는 토글 · 138). 키가 없어도 돈다 — 닉네임 확인(오픈API)만 건너뛴다(M6)."""
    return (not DEMO and not notice_needed() and WEB_DATA
            and _int0(TRACK_HOURLY_ON) >= TRACK_HOURLY_NOTICE_VERSION)


def track_hourly_stale() -> bool:
    """켜 두었는데 위험 문구 판이 올라가 꺼진 것으로 보는가 — [정보] 에 "안내가 바뀌어 꺼졌습니다"(R12 · N13)."""
    return bool(TRACK_HOURLY_ON) and _int0(TRACK_HOURLY_ON) < TRACK_HOURLY_NOTICE_VERSION


def read_laptop_host() -> str | None:
    """.env 를 디스크에서 다시 읽어 노트북 ssh 호스트(138 조각 ②) — 없거나 못 읽으면 None. 둘러보기는 _read_env_disk 가 None 이라 늘 None."""
    vals = _read_env_disk()
    if not vals:
        return None
    return (vals.get(LAPTOP_HOST_VAR) or "").strip() or None


def read_track_hourly() -> bool | None:
    """.env 를 디스크에서 다시 읽어 1시간 기록이 켜졌나 — 다른 실행본·손 수정. 토글 전역도 맞춘다.
    디스크와 이 프로세스 값이 **둘 다** 허락해야 참이다. 못 읽으면 None — 그 틱은 아무것도 안 한다."""
    global TRACK_HOURLY_ON, TRACK_HOURLY_AT, TRACK_HOURLY_OFF
    if DEMO:
        return False
    vals = _read_env_disk()
    if vals is None:
        return None
    TRACK_HOURLY_ON = (vals.get(TRACK_HOURLY_VAR) or "").strip()
    TRACK_HOURLY_AT = (vals.get(TRACK_HOURLY_AT_VAR) or "").strip()
    TRACK_HOURLY_OFF = (vals.get(TRACK_HOURLY_OFF_VAR) or "").strip()
    return (vals.get(WEB_DATA_VAR) or "0").strip() == "1" and track_hourly_allowed()


def set_track_hourly(on: bool, reason: str = "") -> None:
    """1시간 기록 토글 — 켜면 지금 판 번호(확인 창에서 본 판 · R12)와 켠 시각, 끄면 빈 값과 사유(blocked · 사용자가 끄면 "").
    웹 데이터를 꺼도 이 값은 그대로 둔다(다시 켜면 이어짐 · 2회차 진입점 표). 기록은 끄더라도 남긴다(U8)."""
    global TRACK_HOURLY_ON, TRACK_HOURLY_AT, TRACK_HOURLY_OFF
    ver = str(TRACK_HOURLY_NOTICE_VERSION) if on else ""
    at = datetime.now().isoformat(timespec="seconds") if on else ""
    why = "" if on else reason
    _save_env(TRACK_HOURLY_VAR, ver)
    _save_env(TRACK_HOURLY_AT_VAR, at)
    _save_env(TRACK_HOURLY_OFF_VAR, why)
    TRACK_HOURLY_ON, TRACK_HOURLY_AT, TRACK_HOURLY_OFF = ver, at, why


def read_card_row() -> tuple[bool | None, bool | None]:
    """카드 요청 줄(app_main.CardBackfillScheduler)의 두 관문 — (카드 자동 채우기, 같은 OVR 비교 자료). **한 번 읽은** .env 로 같이 판정한다
    (따로 열면 그 사이 바뀐 값으로 엇갈린다). 못 읽으면 (None, None), 키 상태 "fail" 이면 같은 OVR 쪽만 None."""
    vals = _read_env_disk()
    if vals is None:
        return None, None
    return _card_backfill_of(vals), None if KEY_STATE == "fail" else _squad_cmp_of(vals)


# ── 표 칸 그림(40단계) ───────────────────────────────────────────────────
# 크기·비율은 여기 한 곳. ICON_PX 는 표 칸 그림의 높이, 폭은 종류별 가로세로 비율로 정한다.
ICON_PX = 20
TRAIT_ICON_PX = 28
FORMATION_PX = 20
# 종류별 가로/세로 — 표가 비어 있어 그림 폭을 못 잴 때(등록 시점) 열 폭을 먼저 잡는 데 쓴다.
# 2026-10-11 실측: 엠블럼·강화 엠블럼 128×128, 국기 130×78(5:3), 특성 90×90. 시즌·등급 배지는 정사각으로 둔다.
# "emblem" 열에는 구단 엠블럼·강화 엠블럼(정사각)과 국기(5:3)가 같이 올 수 있어 가장 넓은 쪽(국기)으로 폭을 잡는다.
ICON_ASPECT = {"emblem": 130 / 78, "season": 1.0, "division": 1.0, "trait": 1.0, "train": 1.0,
               "formation": 1.0}
# 종류별 그림 높이 — 없으면 ICON_PX. 특성은 그림 + 아래 % 줄이라 더 크게(STACKED_KINDS: 글자 위에 쌓아 그리는 칸)
ICON_HEIGHT = {"trait": TRAIT_ICON_PX, "train": TRAIT_ICON_PX, "formation": FORMATION_PX}
STACKED_KINDS = ("trait", "train")
EMBLEM_HEAD_PX = 32      # 대시보드 머리(구단주 카드) 엠블럼 높이 — 옆 등급 배지(32)와 같다
SHOT_REPLAY_MS = 600     # 경기 상세 [슛] 재생 — 슛 하나를 보여 주는 간격(88 P3)
# 88 C1·U1 업적(records.py) — 종류는 이 표에서 만든다(더하려면 여기 한 줄 · ROADMAP 88단계 U2)
RECORD_STREAKS = (3, 5, 10)          # ① 그 경기로 N연승(longest_streaks 와 같은 기준 — 몰수도 승패 · 무승부는 끊음)
RECORD_COMEBACK_DEFICIT = 2          # ④ 이만큼 뒤지다 이긴 경기(슛 기록 골 수 = 최종 점수일 때만)
RECORD_BIG_WIN_GOALS = 5             # ⑤ 한 경기 이만큼 넣고 승리
RECORD_CLEAN_RUN = 3                 # ⑥ 무실점 연속(몰수 경기는 건너뛴다)
RECORD_HATTRICK = 3                  # ⑦ 내 선수 한 명이 한 경기 이만큼 골
RECORD_MILESTONES = (100, 500, 1000)  # ⑧ 누적 경기·승(몰수 뺌)
RECORD_RECENT_DAYS = 7               # 대시보드 "최근 기록" 칩 — 이 날 수 안
RECORD_RECENT_MAX = 3                # 칩 최대 개수
# 109 U2·L2·F1 내 메모(notes 표) — 경기 표시는 둘뿐이고 둘 다 [표시한 판 빼고 보기] 스위치에 따라 빠진다. (저장 코드, 화면 글자)
MATCH_MARKS = (("cut", "끊김"), ("practice", "연습"))
NOTE_MEMO_MAX = 80                   # 경기 한 줄 메모·상대 메모 글자 수 상한(줄바꿈은 공백으로)
NOTE_TAG_MAX = 12                    # 상대 태그 하나의 글자 수 상한
NOTE_TAGS_MAX = 8                    # 상대 한 명에 붙는 태그 수 상한
TODAY_LINE_TIMEOUT_S = 0.05          # J10 트레이 "오늘 전적" 읽기 연결 — 문장마다 거는 대기(잠겨 있으면 곧 줄을 숨긴다)
TODAY_LINE_BUDGET_MS = 300           # J10 읽기 전체 상한 — 넘으면 끊고 줄 없음(메뉴를 못 여는 것보다 낫다)
TODAY_LINE_PROGRESS_OPS = 1000       # set_progress_handler 가 시계를 보는 간격(SQLite 가상 기계 명령 수)
CHIP_PREVIEW_N = 10                  # U2 최근 검색 칩 미리보기 — 그 계정 최근 이만큼 판의 승·무·패
CHIP_PREVIEW_TIMEOUT_S = 0.2         # U2 칩 읽기 연결 대기 — 작업 스레드라 트레이 줄보다 길게 둔다
EXCLUDE_SHOWN_KEY = "view/exclude_shown"   # [표시한 판 빼고 보기] 스위치 — settings.ini (109 J4 · 계정과 무관)
RIVAL_MIN_GAMES = 5                  # F4 라이벌 — 가장 많이 만난 상대가 이만큼 밑이면 카드를 숨긴다
DAY_PLAYER_MIN_GAMES = 2             # Q2 오늘의 선수 — 그날 이만큼 이상 뛴 선수만(한 판 반짝을 1위로 안 올리게)
Q1_SPARK_N = 10                      # Q1 선수 지표 평점 칸 미니 그래프 — 최근 이만큼 판
Q1_SPARK_W = 40                      # 그래프 폭(px) — 1280 에서 묶음별 남는 폭 119~215px(11-09 실측 · 가장 빠듯한 [수비])
Q1_SPARK_LO, Q1_SPARK_HI = 5.0, 10.0  # 세로 눈금 고정 — 선수마다 늘이면 7.0~7.2 잔떨림이 큰 기복처럼 보인다(줄끼리 견줄 수 있게)
# 143단계 — 참고 화면에서 가져온 그림 ①(ROADMAP "## 143·144단계")
WEEK_DAYS = 7                        # 주별 카드 한 칸 — 시즌 시작(8시 경계)부터 이만큼씩
WEEK_BAND_EDGES = (40.0, 45.0, 55.0, 60.0)   # 주별 카드 승률 5단계 경계(U1 · 내 판단) — 미만이면 아래 단계 · 50%가 가운데
WEEK_MIN_GAMES = 8                   # 주 하나의 승률 표본 — 밑이면 흐리고 "가장 좋았던·힘들었던 주" 에서 뺀다(analysis.MIN_COND 와 같은 값)
DASH_RECENT_N = 20                   # 대시보드 최근 결과 점과 그 아래 득실 막대 — 같은 판을 같은 칸에(143 조각 ① 리뷰 [중])
# 평점 꺾은선 오름·내림 색 — 뒤 절반 평균 − 앞 절반 평균이 이 이상이면 오름 · −이 이하면 내림. 참고 화면 값(끝 − 처음 0.15)은
# 한 판 평점이 크게 출렁여 12-09 실측(이 PC 6계정 · 100판 창 4,728줄)에서 88%에 색이 붙었다(0.7 이어도 50%). 절반 평균 0.5 는 30%.
SPARK_TREND_GAP = 0.5
# 선수 상위 3명 카드 — 그 범위 최다 출전의 이 비율 이상 뛴 선수만(표의 MIN_PLAYER_GAMES 와 따로). 12-14 실화면에서 5경기
# 문턱이면 6경기 뛴 교체 선수가 4,671경기 주전들을 제치고 평점 1·3위였다(사용자 "그렇게 하자" · 비율은 내 판단)
TOP_CARD_MIN_SHARE = 0.1
SPARK_TREND_MIN_N = 4               # 점이 이보다 적으면 색 없음(앞·뒤 절반이 한 판씩이면 끝 − 처음과 같아진다)
# 144단계 — 그림 ②
MOMENTUM_BIN_MIN = 5                 # 경기 상세 기세 그래프 한 칸(분) — 정규 90분이 18칸 · 연장이면 24칸
# 경기 상세 축구장 패스 성공률 테두리(내 판단). 12-14 실측(이 PC 감독모드 최근 3,000경기 · 패스 5번 이상 시도한 선발 56,461명):
# 중앙값 87.5% · 90% 이상 44% · 75% 미만 16%. 시도가 이보다 적으면 한두 번 실패로 색이 갈려 테두리 없이 글자만 둔다.
PASS_RING_GOOD = 90.0
PASS_RING_BAD = 75.0
PASS_RING_MIN_TRIES = 5
FORMATION_HEAD_PX = 36   # 같은 머리의 주 포메이션 축구장(formation_pixmap 에 넘기는 높이)
FORMATION_LINES_FROM_PX = 30   # 이 높이부터 작은 축구장에 선(하프라인·박스)을 긋는다 — 표 칸(20px)에선 선이 점을 흐린다
ICON_CACHE_SUBDIR = "icons"

# 넥슨 오픈API 시각(matchDate·achievementDate·tradeDate·createDate)은 UTC 다 — 2026-10-25 실측(경기 원문 07:54 = 기준 화면
# 16:54 · 거래 원문 10:21 = 게임 거래 기록 19:21). 앱은 KST 벽시계로 쓴다. 읽기는 matchtime.py 한 곳(63단계)
MATCH_DATE_OFFSET_H = 9
# 시즌이 실제로 바뀌는 시각(KST) — 시즌표의 종료일 0시가 아니라 그날 교체 점검 뒤다. 2026-11-02 실측 3경계(07-30·09-10·10-29):
# 옛 시즌 경기가 새벽 03:56 까지 이어지고(등급도 옛 시즌 값) 점검 8~12시간 뒤 새 시즌 첫 경기는 11:36 이 가장 이르다.
# 0시로 자르면 지난 시즌 마지막 새벽 경기가 새 시즌에 들어가 등급 계단이 챔스부터 시작했다. 양쪽 여유가 비슷한 8시.
SEASON_CUTOFF_H = 8

# 본문(위쪽 조회 바 + 페이지) 묶음의 최대 폭(78 ③a) — 넓은 창에서도 이 폭에서 멈추고 가운데 선다.
# 조회 바가 한 줄로 들어가는 폭 + 본문 좌우 여백 40 + 여유. 실측 11-03: 한 줄 폭이 offscreen 1329 · **실제 창 1355**
# (글꼴을 다르게 그린다) — 1380 은 실제 창에서 두 줄이었다. 시즌 이름 길이가 바뀌는 몫까지 45 를 남긴다.
CONTENT_MAX_W = 1680

# 표 높이(78 ③c) — 표는 줄 수만큼만 크고(남는 높이는 아래 빈 곳으로) 자리가 모자라도 이만큼 줄은 보인다(그 아래로는
# 표 안이 아니라 페이지가 스크롤). 실측 11-03 실제 창 1280×720: 기간별 성적 5줄 중 3줄만 보였고, FC 보상 1줄 표 아래
# 빈 상자 222px · 등급 체류 8줄 아래 167px 였다.
TABLE_MIN_ROWS = 5
# 이보다 줄이 많은 표는 예전처럼 남는 높이를 다 쓰고 표 안에서 스크롤한다. 줄 수만큼 키우면 줄바꿈 글이 든 페이지는 Qt 가
# "원하는 높이"로 페이지를 늘려(heightForWidth) 타임라인 126줄이 3,824px 페이지가 됐다(11-03 실측 · 머리글이 스크롤에 밀려 사라진다).
TABLE_FIT_MAX_ROWS = 15

# 숫자 카드 큰 숫자가 새 값까지 올라가는 효과(86 C3) — 화면 스모크는 끈다(글자를 바로 읽어야 해서 · 켠 채 끝까지 도는
# 경우는 따로 잰다). 재할당 전역 — 모듈 경유로 읽는다.
UI_ANIMATE = True
UI_ANIMATE_MS = 300

# 매치 종류. 정식 목록은 메타데이터 matchtype.json 으로 받아오고, 이건 폴백·기본값용.
DEFAULT_MATCH_TYPE = 52  # 감독모드 — 이 앱은 감독모드 전적만 집계한다
FALLBACK_MATCH_TYPES = [
    (50, "공식경기"),
    (52, "감독모드"),
    (40, "볼타"),
    (60, "친선경기"),
]

# 켤 때 마지막으로 본 계정을 바로 열지. 기본은 꺼짐 — 검색 화면부터(2026-10-04 사용자 결정:
# 켜자마자 남의 닉네임으로 검색돼 있는 게 하드코딩처럼 보였다). 켜면 MainWindow.open_last_account.
OPEN_LAST_ACCOUNT = False

DEFAULT_MATCH_LIMIT = 20  # 한 번 조회할 최근 경기 수
MAX_MATCH_LIMIT = 100     # 넥슨 API가 한 번에 주는 상한

# 76 — 위쪽 바 빠른 범위 버튼(시즌으로 거른 뒤 최신 N판 / 마지막 경기 날부터 N일). 옛 "1 ~ 100 [적용]" 자리.
# 자르는 화면은 옛 표시 구간 8곳 + 구단주 비교뿐(app_main.RANGE_KEYS) — 상성·팀컬러는 시즌 그대로(1~2판 승률이 된다)
RANGE_GAMES = (100, 200, 500)
RANGE_DAYS = (1, 3, 5, 10)
# 구단주 비교 — 처음 보는 상대는 상세를 이만큼 받을 때마다 받은 만큼 먼저 그린다(U14 · 3천 판이면 열 번)
COMPARE_PARTIAL_EVERY = 300
# 96 W2 — 상세를 못 받은 경기를 다음 검색에서 다시 묻는 횟수(store.detail_retry). 넘으면 "넥슨이 계속 오류" 로 세고 더 안 묻는다
DETAIL_RETRY_MAX = 3
