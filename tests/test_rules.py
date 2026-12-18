"""규칙 검사 — CLAUDE.md 에 "이렇게 한다"로만 적혀 있어 검토자가 매번 눈으로 대조하던 것을 기계로.

검토 방법 13(ROADMAP): 여기 있는 규칙은 계획 검토에서 다시 보지 않는다. 규칙마다 두 단언 —
① 지금 코드에 위반이 0 ② **위반을 심은 가짜 소스를 실제로 잡는다**(못 잡으면 ①이 비어 있어도 통과한다).

    python tests/test_rules.py
"""
from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import os
import re
import sqlite3
import sys
import tempfile
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import watchdog  # noqa: E402 — 109 J8 · config 보다 먼저(FIFA_NO_CRED) — 이 파일도 규칙 검사 안에서 config 를 import 한다

APP_FILES = sorted(p for p in ROOT.glob("*.py"))
ALL_PY = APP_FILES + sorted(ROOT.glob("tools/*.py")) + sorted(ROOT.glob("tests/*.py"))

# 색은 theme.py 에서만 — 예외는 넥슨 데이터센터 원본 색(능력치 등급표: 화면 테마가 아니라 넥슨이 정한 값)
COLOR_ALLOW = {("playerinfo.py", "STAT_COLOR_BUCKETS"),
               ("playerinfo.py", "_SKILLMOVE_ON")}          # 스크래핑 표식(HTML 안의 색 글자)
# 임시 정렬(TEMP B-TREE)을 봐줄 표 — 행이 수십 개라 통째 정렬이 공짜다(계정·시즌·수집 상태).
# 1만 행대(matches · match_players · snapshot_rows · elo_history)는 여기 넣지 않는다
SQL_SMALL_TABLES = {"accounts", "seasons", "team_colors", "collect_state", "collect_lock", "snapshots",
                    "cut_elo", "elo_track"}   # elo_track — 최대 config.ELO_TRACK_MAX(5)줄
# 그 밖에 봐줄 문장 — 앱이 안 타는 경로만
SQL_TEMP_ALLOW = {
    # 종류 없는 load_details 는 테스트만 쓴다 — 앱은 항상 종류를 준다(app_main.load_saved)
    "store.py:load_details": re.compile(r"FROM matches m JOIN"),
    # 옛 DB 의 겹친 ELO 줄 정리 — 고유 인덱스를 만들기 전에 DB 마다 한 번만 돈다(인덱스가 생기면 다시 안 돈다)
    "store.py:_ensure_elo_unique": re.compile(r"DELETE FROM elo_history WHERE rowid NOT IN"),
}
# 승률 표본 판정(2.6.1 A6) — 문턱과의 비교식은 models.is_weak(rated, 문턱) 안에서만. 아래는 승률 표본이 아닌 비교
# (파일, 함수, 문턱 이름) → 이유. 줄이 아니라 비교식 단위 — 한 줄에 대상·제외가 같이 있을 수 있다(팀컬러 상대 수)
WEAK_FILES = ("models.py", "stats.py", "analysis.py", "widgets.py", "dashboard.py", "app_main.py",
              "squad_timeline.py", "check_api.py", "teamcolor_calc.py", "cardviews.py")
WEAK_ALLOW = {
    ("models.py", "is_weak", "min_n"): "판정 자신",
    ("cardviews.py", "price_index", "C6_MIN_CARDS"): "시세 관측 카드 장수 — 승률 표본 아님",
    ("cardviews.py", "price_index", "C6_GAP_MIN"): "두 관측 사이 날 수",
    ("cardviews.py", "_kept", "C6_MIN_START_BP"): "카드 시세 하한(BP) — 표본 아님(12-09 C6 제외 규칙)",
    ("cardviews.py", "price_index", "C6_WEEK_MIN_CARDS"): "한 주 막대의 시세 관측 카드 장수 — 승률 표본 아님(12-09)",
    ("teamcolor_calc.py", "active", "_UNKNOWN_MIN"): "같은 팀컬러를 가진 카드 장수 — 승률 표본 아님(113)",
    ("app_main.py", "_period_unit_now", "PERIOD_MIN_POINTS"): "그래프 점(묶음) 수 — 승률 표본 아님(77 A 칩 회색)",
    ("widgets.py", "shows_pass_line", "PASS_MIN_H"): "선수 칩 높이(px) — 표본 아님(144 10 · 패스 줄이 칩 안에 드는 높이)",
    ("widgets.py", "paintEvent", "FACE_MIN_PX"): "선수 칩 얼굴 지름(px) — 표본 아님(144 10 · 글 줄이 셋이면 얼굴을 뺀다)",
    ("widgets.py", "trend", "SPARK_TREND_MIN_N"):"평점 꺾은선 점 수 — 승률 표본 아님(143 6 · 앞·뒤 절반이 한 판씩이 되지 않게)",
    ("app_main.py", "_refresh_card_candidates", "CARD_NAME_MIN_CHARS"): "이름 칸 글자 수 — 표본 아님(83 자동완성)",
    ("app_main.py", "prediction_line", "need"):"predict.need 는 표본 문턱이 아니라 200위 컷까지 점수 차(67 R8 · 3.16.1 한 줄로 — 부호로 '더 필요/여유')",
    ("analysis.py", "_contrast", "MIN_BASE"): "선제골 *비율* 표본(경기 수) — 승률 아님",
    ("analysis.py", "_contrast", "MIN_FLOW"): "선제골 *비율* 표본(경기 수) — 승률 아님",
    ("analysis.py", "_contrast", "MIN_COND"): "선제골 *비율* 표본(경기 수) — 승률 아님",
    ("analysis.py", "_minute_rules", "MIN_GOALS"): "골 수",
    ("analysis.py", "_finishing_rules", "MIN_SHOTS"): "슛 수",
    ("analysis.py", "_goal_type_rules", "MIN_GOALS"): "골 수",
    ("analysis.py", "_creation_rules", "MIN_SHOTS"): "유효슛 수(N19)",
    ("analysis.py", "_creation_rules", "MIN_BASE"): "경기 수 — 승률이 아니라 경기당 유효슛 표본(N19)",
    ("analysis.py", "_creation_rules", "N19_CREATE_MIN_REL"): "상대 대비 크기 문턱(%) — 표본이 아니다",
    ("analysis.py", "_half_rules", "MIN_GOALS"): "골 수(N19)",
    ("stats.py", "enough", "MIN_BUCKET_SHOTS"): "슛 수",
    ("stats.py", "key_players", "min_games"): "선수 출전 수",
    ("stats.py", "compare_summary", "COMPARE_Z_MIN"): "z 값 문턱 — 표본이 아니다(D1)",
    ("stats.py", "compare_summary", "COMPARE_MIN_GAMES"): "경기별 값의 분산을 낼 최소 경기 수 — 승률 표본 아님(D1)",
    ("app_main.py", "_render_compare_extra", "COMPARE_MIN_GAMES"): "위와 같은 경기 수 — 요약을 못 내는 이유 문구(D1)",
    ("stats.py", "weak", "PLAYER_RATING_MIN_GAMES"): "선수 평점 출전 수",
    ("dashboard.py", "_render_clutch", "MIN_GAUGE_GAMES"): "셋째 칸 지킨 비율 = (승+무)÷선제골 경기 — 승률 아님",
    ("widgets.py", "_refit", "_min_pt"): "글자 크기",
    ("widgets.py", "_fit", "MIN_FONT_PX"): "글자 크기",
    ("widgets.py", "shows_price_line", "PRICE_MIN_H"): "위젯 높이",
    ("widgets.py", "shows_face", "FACE_MIN_H"): "위젯 높이",
    ("widgets.py", "_paint_assists", "X_MIN"): "좌표",
    ("app_main.py", "eta_text", "ETA_MIN_DONE"): "남은 시간",
    ("app_main.py", "initial_window", "MIN_WINDOW"): "창 크기",
    ("app_main.py", "_render_attack_route", "N18_MIN_ROUTE"): "루트 슛 수 — 결정력(골÷슛) 차이 표본, 승률 아님(N18)",
    ("app_main.py", "_render_ranker_pick", "RANKER_PICK_MIN_RANKERS"): "랭커 픽 인원",
    ("app_main.py", "_render_recommend", "RANKER_PICK_MIN_RANKERS"): "랭커 픽 인원",
    ("app_main.py", "_rec_sources_text", "RANKER_PICK_MIN_RANKERS"): "랭커 픽 인원",
    ("app_main.py", "_render_rank_trend", "TREND_MIN_SHARE"): "메타 점유",
    ("app_main.py", "_fill_trait_forms", "TRAIT_MIN_PEOPLE"): "특성 인원",
    ("app_main.py", "_render_ranker_compare", "few_me"): "선수 출전 수",
    ("app_main.py", "_render_ranker_compare", "few_r"): "랭커 표본(matchCount)",
    ("app_main.py", "_teamcolor_weak", "TEAMCOLOR_MIN_OPPONENTS"): "상대 수",
    ("app_main.py", "_fill_scout", "few"): "선수 출전 수",
    ("app_main.py", "_build_my_record", "PLAYER_TREND_MIN_SHOTS"): "슛 수",
    ("app_main.py", "_render_players", "few"): "선수 출전 수 ⚠ — 선수 지표 전체의 표본 표시",
    ("app_main.py", "_render_pass_style", "min_tries"): "패스 시도 수",
    ("app_main.py", "rate", "min_tries"): "패스 시도 수",
    ("app_main.py", "_render_pass_style", "few"): "패스 스타일 경기 수 — 승률 아님",
    ("app_main.py", "check_update_now", "UPDATE_ON_CLICK_MIN_S"): "업데이트 확인 간격(초) — 75 U10",
}
MODAL_STATIC = {"QFileDialog", "QInputDialog", "QColorDialog", "QFontDialog", "QMessageBox"}
MODAL_GUARDED_BASE = {"QDialog.exec", "QApplication.exec"}   # 하위 클래스의 exec() 도 이걸로 막힌다


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def _call_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):     # 'mod.attr' — 받는 쪽이 이름이 아니면 '.attr'
        return (f.value.id if isinstance(f.value, ast.Name) else "") + "." + f.attr
    return ""


def _kw(node: ast.Call, name: str):
    return next((k.value for k in node.keywords if k.arg == name), None)


def _const(v) -> object:
    return v.value if isinstance(v, ast.Constant) else None


# ── 규칙 ─────────────────────────────────────────────────────────────────────

def check_combo(srcs: dict[str, str]) -> list[str]:
    """QComboBox 를 직접 만들지 않는다 — 휠이 지나가면 값이 바뀐다(전역 규칙 8 · NoScrollComboBox)."""
    out = []
    for rel, src in srcs.items():
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Call) and _call_name(node) in ("QComboBox", "QtWidgets.QComboBox"):
                out.append(f"{rel}:{node.lineno} QComboBox(...) — NoScrollComboBox 를 쓴다")
    return out


def check_open_on_enter(srcs: dict[str, str]) -> list[str]:
    """목록·표를 여는 연결은 activated/itemActivated(96 K3) — doubleClicked 는 Enter 로 안 열린다.
    둘을 같이 이으면 Windows 에선 더블클릭 한 번에 두 번 열린다(activated 가 더블클릭에도 온다)."""
    out = []
    for rel, src in srcs.items():
        for node in ast.walk(ast.parse(src)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "connect"
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr in ("doubleClicked", "itemDoubleClicked", "cellDoubleClicked")):
                out.append(f"{rel}:{node.lineno} {node.func.value.attr}.connect — activated 로 잇는다(Enter 로도 열리게)")
    return out


def check_dialog_fit(srcs: dict[str, str]) -> list[str]:
    """새 대화상자는 fit_to_screen 으로 연다 — 고정 크기는 150% 노트북에서 넘친다(CLAUDE.md PyQt 9)."""
    out = []
    for rel, src in srcs.items():
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and any(
                    (isinstance(b, ast.Name) and b.id == "QDialog") for b in node.bases):
                if "fit_to_screen(" not in ast.get_source_segment(src, node):
                    out.append(f"{rel}:{node.lineno} class {node.name}(QDialog) — fit_to_screen 이 없다")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = ast.get_source_segment(src, node)
                makes = [c for c in ast.walk(node) if isinstance(c, ast.Call) and _call_name(c) == "QDialog"]
                if makes and "fit_to_screen(" not in body:
                    out.append(f"{rel}:{makes[0].lineno} {node.name}() 의 QDialog(...) — fit_to_screen 이 없다")
    return out


def check_encoding(srcs: dict[str, str]) -> list[str]:
    """글자 파일·자식 프로세스 출력은 인코딩을 적는다 — 이 PC 는 UTF-8, 남의 PC 는 CP949(전역 인코딩 1·3)."""
    out = []
    for rel, src in srcs.items():
        for node in ast.walk(ast.parse(src)):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            has_enc = _kw(node, "encoding") is not None
            if name == "open":
                mode = _const(node.args[1]) if len(node.args) > 1 else _const(_kw(node, "mode"))
                if not (isinstance(mode, str) and "b" in mode) and not has_enc:
                    out.append(f"{rel}:{node.lineno} open(...) — encoding= 이 없다")
            elif name.endswith((".read_text", ".write_text")) and not has_enc:
                out.append(f"{rel}:{node.lineno} {name.lstrip('.')}(...) — encoding= 이 없다")
            elif name in ("subprocess.run", "subprocess.Popen", "subprocess.check_output"):
                text = _const(_kw(node, "text")) or _const(_kw(node, "universal_newlines"))
                if text and not has_enc:
                    out.append(f"{rel}:{node.lineno} {name}(text=True) — encoding= 이 없다(실패 원인이 None 으로 사라진다)")
    return out


def check_signals(srcs: dict[str, str]) -> list[str]:
    """스레드 → 화면 신호에 list·dict 형을 쓰지 않는다 — PyQt6 는 통째로 깊은 복사했고(CLAUDE.md PyQt 8),
    PySide6 는 int 키 dict 를 **빈 `{}` 로 조용히** 보낸다(73단계 M5). 이름은 `Signal`(옛 `pyqtSignal` 도 잡는다)."""
    out = []
    for rel, src in srcs.items():
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Call) and _call_name(node).rsplit(".", 1)[-1] in ("Signal", "pyqtSignal"):
                for a in node.args:
                    if isinstance(a, ast.Name) and a.id in ("list", "dict"):
                        out.append(f"{rel}:{node.lineno} Signal({a.id}, …) — object 로")
    return out


def check_binding(srcs: dict[str, str]) -> list[str]:
    """바인딩은 PySide6 하나(73단계) — `PyQt6`·`sip` 을 import 하는 줄이 남으면 위반. 둘이 섞이면 한 프로세스에
    Qt 가 두 벌 뜨고 배포물에 GPL 이 다시 섞인다. 주석·글 속 'PyQt6' 는 기록이라 안 본다."""
    out = []
    for rel, src in srcs.items():
        for node in ast.walk(ast.parse(src)):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
            for m in mods:
                if m.split(".")[0] in ("PyQt6", "PyQt5", "sip") or m.endswith(".sip"):
                    out.append(f"{rel}:{node.lineno} import {m} — PySide6 로")
                    break
    return out


# Qt 값 객체 — PySide6 와 PyQt6 의 bool() 이 반대인 것들(73단계 M3: QPixmap()·QImage()·QIcon() 은 PySide6 False ·
# QSize()·QMarginsF() 는 거꾸로). `if x:` 로 판정하면 바인딩만 바꿔도 조용히 뒤집힌다 → isNull() 로
QT_VALUE_TYPES = {"QPixmap", "QImage", "QIcon", "QSize", "QSizeF", "QMargins", "QMarginsF", "QPoint", "QPointF",
                  "QRect", "QRectF", "QColor", "QFont"}


def check_value_truth(srcs: dict[str, str]) -> list[str]:
    """함수 안에서 Qt 값 객체 생성 결과를 받은 이름을 `if x:`·`not x`·`x and/or …` 로 판정하는 자리."""
    out = set()
    for rel, src in srcs.items():
        for fn in ast.walk(ast.parse(src)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nodes = list(ast.walk(fn))
            names = {t.id for n in nodes if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                     and _call_name(n.value).rsplit(".", 1)[-1] in QT_VALUE_TYPES
                     for t in n.targets if isinstance(t, ast.Name)}
            for n in nodes if names else ():
                if isinstance(n, (ast.If, ast.While, ast.IfExp)):
                    tests = [n.test]
                elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
                    tests = [n.operand]
                elif isinstance(n, ast.BoolOp):
                    tests = n.values
                else:
                    continue
                for t in tests:
                    if isinstance(t, ast.Name) and t.id in names:
                        out.add(f"{rel}:{n.lineno} Qt 값 객체 {t.id} 를 bool 로 판정 — isNull() 로")
    return sorted(out)


def check_vararg_slots(srcs: dict[str, str]) -> list[str]:
    """`connect(lambda *a: … a …)`·`connect(partial(…))` — PySide6 는 기본 인자 있는 내장 신호(clicked·triggered)에
    가변 인자 래퍼를 이으면 인자를 **0개** 넘긴다(PyQt6 는 `(False,)` · 73단계 M4). 인자를 안 쓰는 `lambda *_:` 와
    기본값 인자 람다(`lambda _=False, n=…:` — 11-01 실측 n 이 안 덮인다)는 괜찮다."""
    out = []
    for rel, src in srcs.items():
        for node in ast.walk(ast.parse(src)):
            if not (isinstance(node, ast.Call) and _call_name(node).endswith(".connect") and node.args):
                continue
            a = node.args[0]
            if isinstance(a, ast.Lambda) and a.args.vararg:
                v = a.args.vararg.arg
                if any(isinstance(n, ast.Name) and n.id == v for n in ast.walk(a.body)):
                    out.append(f"{rel}:{node.lineno} connect(lambda *{v}: …{v}…) — PySide6 는 인자 0개")
            elif isinstance(a, ast.Call) and _call_name(a).rsplit(".", 1)[-1] == "partial":
                out.append(f"{rel}:{node.lineno} connect(partial(…)) — 받는 인자 개수를 대조")
    return out


def check_watchdog(srcs: dict[str, str]) -> list[str]:
    """`main()` 이 있는 테스트 파일은 테스트마다 `watchdog.limit` 안에서 — 시간 한도(멈춤)와 슬롯 예외 수집이
    거기 있다(73단계 F9). 빠지면 PySide6 에선 슬롯 안 단언 실패·모달 차단이 "통과" 로 읽힌다."""
    return [f"{rel} — main() 의 테스트가 watchdog.limit 밖" for rel, src in srcs.items()
            if re.search(r"^def main\(", src, re.M) and "watchdog.limit(" not in src]


def guarded_modals(smoke_src: str) -> set[str]:
    """test_ui_smoke 머리의 모달 차단이 막는 이름들 — 'QMessageBox.warning' · 'QDialog.exec' 꼴."""
    got = set(re.findall(r"^(\w+\.\w+) = _no_modal", smoke_src, re.M))
    for names, cls in re.findall(r"for _n in \(([^)]*)\):\s*\n\s*setattr\((\w+)", smoke_src):
        got |= {f"{cls}.{n}" for n in re.findall(r"\"(\w+)\"", names)}
    return got


def check_modals(srcs: dict[str, str], guarded: set[str]) -> list[str]:
    """앱이 쓰는 모달은 화면 스모크가 막고 있어야 한다 — 안 막으면 회귀가 '실패' 대신 '멈춤'(CLAUDE.md PyQt 6)."""
    out = []
    for rel, src in srcs.items():
        tree = ast.parse(src)
        menus: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) \
                    and _call_name(node.value) == "QMenu":
                menus |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            cls, _, attr = name.partition(".")
            if cls in MODAL_STATIC and attr and name not in guarded:
                if attr.startswith("get") or attr in ("warning", "information", "critical", "question",
                                                      "about", "aboutQt"):
                    out.append(f"{rel}:{node.lineno} {name}(...) — test_ui_smoke 모달 차단에 없다")
            if attr in ("exec", "exec_") and cls in menus and "QMenu.exec" not in guarded:
                out.append(f"{rel}:{node.lineno} {cls}.exec() (QMenu) — test_ui_smoke 모달 차단에 없다")
    return out


HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")


def check_colors(srcs: dict[str, str]) -> list[str]:
    """색은 theme.py 에서만 — 테마를 바꿀 때 고칠 곳이 하나여야 한다(CLAUDE.md 파일 표)."""
    out = []
    for rel, src in srcs.items():
        if rel == "theme.py":
            continue
        tree = ast.parse(src)
        allowed: list[tuple[int, int]] = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and (rel, t.id) in COLOR_ALLOW:
                        allowed.append((node.lineno, node.end_lineno))
        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)
            if any(a <= line <= b for a, b in allowed):
                continue
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and HEX.fullmatch(node.value.strip()):
                out.append(f"{rel}:{line} 색 \"{node.value}\" — theme.py 에 둔다")
            if isinstance(node, ast.Call) and _call_name(node) == "QColor" and len(node.args) >= 3 \
                    and all(isinstance(a, ast.Constant) for a in node.args[:3]):
                out.append(f"{rel}:{line} QColor(r, g, b) — theme.py 에 둔다")
    return out


FONT_SIZE_CSS = re.compile(r"font-size\s*:\s*\d")
FONT_SIZE_CALLS = {"setPixelSize", "setPointSize", "setPointSizeF"}
FONT_SIZE_KW = {"base_pt", "min_pt", "pt"}
# 글씨 크기는 theme.py 의 단계 상수(PX_*·PT_*)로만 — 15→16px 처럼 기본 크기가 바뀔 때 고칠 곳이 하나여야 한다(78 ②).
# charts.py 는 그래프 골든(픽셀까지 같아야) 때문에 80단계 몫이라 뺀다. 예외 표는 (파일, 줄 원문 조각) → 이유.
FONT_SIZE_SKIP = {"theme.py"}
FONT_SIZE_ALLOW: dict[tuple[str, str], str] = {}


def _num(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool)


def check_font_sizes(srcs: dict[str, str]) -> list[str]:
    """숫자 리터럴 글씨 크기 금지 — setPixelSize/PointSize(숫자) · max(숫자, …) 로 줄이는 꼴 · base_pt/min_pt/pt= 숫자 ·
    인자 기본값 · *FONT* 이름에 숫자 대입 · 문자열 안 font-size: 숫자."""
    out = []
    for rel, src in srcs.items():
        if rel in FONT_SIZE_SKIP:
            continue
        lines = src.splitlines()
        tree = ast.parse(src)

        def add(node, what):
            ln = getattr(node, "lineno", 0)
            text = lines[ln - 1] if 0 < ln <= len(lines) else ""
            if any(f == rel and frag in text for f, frag in FONT_SIZE_ALLOW):
                return
            out.append(f"{rel}:{ln} {what} — theme.py 의 단계 상수(PX_*/PT_*)로 둔다")

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = node.func.attr if isinstance(node.func, ast.Attribute) else \
                    node.func.id if isinstance(node.func, ast.Name) else ""
                if name in FONT_SIZE_CALLS and node.args:
                    arg = node.args[0]
                    if _num(arg):
                        add(node, f"{name}({arg.value})")
                    for sub in ast.walk(arg):
                        if isinstance(sub, ast.Call) and _call_name(sub) in ("max", "min") \
                                and any(_num(a) for a in sub.args):
                            add(node, f"{name}({_call_name(sub)}(숫자, …))")
                            break
                for kw in node.keywords:
                    if kw.arg in FONT_SIZE_KW and _num(kw.value):
                        add(node, f"{kw.arg}={kw.value.value}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = node.args
                pos = a.posonlyargs + a.args
                pairs = list(zip(pos[len(pos) - len(a.defaults):], a.defaults)) + \
                    [(x, d) for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]
                for arg, d in pairs:
                    if arg.arg in FONT_SIZE_KW and _num(d):
                        add(d, f"인자 기본값 {arg.arg}={d.value}")
            elif isinstance(node, ast.Assign) and _num(node.value):
                for t in node.targets:
                    nm = t.id if isinstance(t, ast.Name) else t.attr if isinstance(t, ast.Attribute) else ""
                    if "FONT" in nm.upper():
                        add(node, f"{nm} = {node.value.value}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and FONT_SIZE_CSS.search(node.value):
                add(node, "문자열 안 font-size: 숫자")
    return out


def _threshold(name: str) -> bool:
    """문턱 이름 — 밑줄로 자른 조각에 min · need · few* (대소문자 무시). minute 같은 낱말은 안 걸린다."""
    toks = [t.lower() for t in name.split("_") if t]
    return any(t == "min" or t == "need" or t.startswith("few") for t in toks)


def _operand(node) -> str | None:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None


def _names_in(side) -> list[str]:
    """비교식 한쪽 안의 이름 전부 — `MIN_WINDOW[0] + fw` 처럼 첨자·덧셈 안의 문턱도(처음엔 맨 이름만 봐 창 크기 비교를
    놓쳤다). 불리는 함수 이름(`min(a, b)`)은 문턱이 아니라 뺀다."""
    funcs = {id(c.func) for c in ast.walk(side) if isinstance(c, ast.Call)}
    return [n for x in ast.walk(side) if id(x) not in funcs and (n := _operand(x))]


def check_weak(srcs: dict[str, str], allow: dict = WEAK_ALLOW) -> list[str]:
    """문턱과의 대소 비교는 is_weak(rated, 문턱) 로 — 승률 분모(rated)와 다른 수로 흐리면 흐림과 숫자가 어긋난다(A6).
    같은 함수 안에서 문턱을 대입받은 이름(별칭 `few = core.MIN_COND`)도 문턱으로 본다. 예외는 allow 표로만."""
    out = []
    for rel, src in srcs.items():
        for fn in ast.walk(ast.parse(src)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            alias: dict[str, str] = {}
            for node in ast.walk(fn):
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    src_name = _operand(node.value)
                    if src_name and (_threshold(src_name) or src_name in alias):
                        alias[node.targets[0].id] = alias.get(src_name, src_name)
            for node in ast.walk(fn):
                if not isinstance(node, ast.Compare) or not any(
                        isinstance(o, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for o in node.ops):
                    continue
                for n in {n for side in (node.left, *node.comparators) for n in _names_in(side)}:
                    if not (_threshold(n) or n in alias):
                        continue
                    if (rel, fn.name, n) in allow or (rel, fn.name, alias.get(n, "")) in allow:
                        continue
                    out.append(f"{rel}:{node.lineno} {fn.name} — `{ast.unparse(node)}` 는 is_weak(rated, {n}) 로")
    return out


RATE_FILES = ("models.py", "stats.py", "squad_timeline.py", "rankmeta.py", "teamcolor_calc.py", "cardviews.py")


def rate_classes(srcs: dict[str, str]) -> set[str]:
    """승률을 내는 집계 클래스 — RateMixin 을 잇거나 몸통에서 win_pct 를 부른다(필드 이름으로 모으면
    승무패가 list 인 Discipline·ClutchSummary 가 빠지고 win: PassGroup 인 PassStyle 이 잘못 걸린다 — 검토 3회차)."""
    out = set()
    for src in srcs.values():
        for node in ast.walk(ast.parse(src)):
            if not isinstance(node, ast.ClassDef) or node.name == "RateMixin":
                continue
            bases = {_operand(b) for b in node.bases}
            calls = {_call_name(c).split(".")[-1] for c in ast.walk(node) if isinstance(c, ast.Call)}
            if "RateMixin" in bases or "win_pct" in calls:
                out.add(node.name)
    return out


# ── 넥슨 시각 원문은 matchtime 에서만(63단계) ──────────────────────────────────
# 넥슨 오픈API 시각은 UTC 라 직접 파싱하면 9시간 이르다(KST 로 읽던 27곳이 그랬다). 함수 단위로 ⓐ 원문을 읽고(키·SQL 열 문자열)
# ⓑ 같은 함수에서 — 또는 그 함수가 부르는 같은 모듈 함수 한 단계 안에서 — fromisoformat·strptime·`[:10]` 꼴 자르기를 하면 걸린다.
# 원문을 받는 줄과 파싱하는 줄이 갈라진 자리(변수에 받고 다음 줄 · 도우미 함수)가 줄 단위 검사로는 빠지기 때문이다.
# `MatchSummary.match_date` 속성은 이미 KST 라 ⓐ 가 아니다(속성 이름 · 문자열 아님).
RAW_TIME_FILES = ("*.py", "tools/*.py", "server/*.py")
RAW_TIME_KEYS = {"matchDate", "achievementDate", "tradeDate", "createDate", "match_date", "trade_date"}
RAW_TIME_SQL = re.compile(r"\b(match_date|trade_date)\b")
RAW_TIME_SLICES = {10, 16, 19}
RAW_TIME_ALLOW = {   # (파일, 함수, 따라간 도우미 — "" 는 그 함수 안 직접) → 이유. 조각·판정이 끝나면 지운다
    ("rankcollect.py", "fill_opp_rank", "season_raw_snaps"): "도우미의 [:10] 은 rank.db 상태(KST) 자르기 · 원문은 raw_bound/parse",
    ("tradecollect.py", "_top", "_overlap_floor"): "받기 쪽 — tradeDate 원문끼리 비교(경계도 원문 꼴) · 시각으로 안 읽는다",
    ("tools/check_t0.py", "reference", ""): "63 골든 — 앱 코드(matchtime)와 독립인 기준 계산이라 일부러 원문을 직접 읽는다",
    ("tools/measure_cards.py", "b_freeze", "snapshot_list"): "도우미는 rank.db 스냅숏(KST) 읽기 · 원문은 parse/raw_bound",
}


OLD_COLOR_NAMES = ("GREEN", "GREEN_SOFT", "GREEN_HOVER", "RED", "YELLOW", "ON_ACCENT")
_OLD_COLOR_RE = re.compile(r"\b(" + "|".join(OLD_COLOR_NAMES) + r")\b")
_STRING_TOKENS = {tokenize.STRING} | {getattr(tokenize, n) for n in ("FSTRING_MIDDLE", "TSTRING_MIDDLE")
                                      if hasattr(tokenize, n)}


def check_old_color_names(srcs: dict[str, str]) -> list[str]:
    """옛 색 이름(3.1.1 에 지움 — 강조 ACCENT · 좋음/나쁨/주의 GOOD·BAD·WARN 으로 갈랐다)이 코드·글에 없다.

    속성은 그 줄이 실행될 때 읽히므로 스모크가 안 지나는 분기에 남은 `T.GREEN` 은 exe 에서 처음 터진다 —
    그래서 소스로 잰다. 주석은 빼고 문자열(f-string 의 `{GREEN}` · docstring)은 센다."""
    out = []
    for rel, src in srcs.items():
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.NAME and tok.string in OLD_COLOR_NAMES:
                out.append(f"{rel}:{tok.start[0]} 옛 색 이름 {tok.string}")
            elif tok.type in _STRING_TOKENS:
                out += [f"{rel}:{tok.start[0]} 글 속 옛 색 이름 {m.group(1)}" for m in _OLD_COLOR_RE.finditer(tok.string)]
    return out


# 지운 함수(이름으로 다시 부르면 ImportError 가 exe 에서 처음 터진다 — 스모크가 안 지나는 분기)
GONE_NAMES = {"win_rate_bar": "67 R11 — 승률 줄은 widgets.wdl_rate_bar(승·무·패 세 칸 막대 + 옆 글)"}


def check_gone_names(srcs: dict[str, str]) -> list[str]:
    """지운 함수 이름이 코드에 다시 없다 — 이름 토큰만 센다(주석·글 속 "옛 win_rate_bar 자리" 는 기록이라 둔다)."""
    out = []
    for rel, src in srcs.items():
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.NAME and tok.string in GONE_NAMES:
                out.append(f"{rel}:{tok.start[0]} 지운 이름 {tok.string} — {GONE_NAMES[tok.string]}")
    return out


GRADE_FILES = ("app_main.py", "dashboard.py")
_GRADE_NAME = re.compile(r"grade(?!s)")


def _mentions_grade(node) -> bool:
    return any(isinstance(n, ast.Name) and _GRADE_NAME.search(n.id)
               or isinstance(n, ast.Attribute) and _GRADE_NAME.search(n.attr) for n in ast.walk(node))


def _grade_text(node) -> bool:
    """표 칸 (글자, 정렬 키) 의 글자가 강화 하나뿐인가 — f"{g}" · f"+{g}" · str(g …) · 그 셋의 `… if … else "-"`.
    "3 → 5" 처럼 값이 둘인 글이나 "5강 12 · 3강 4" 같은 목록은 배지가 아니다(글자 그대로)."""
    if isinstance(node, ast.IfExp):
        return _grade_text(node.body)
    if isinstance(node, ast.JoinedStr):
        vals = [v for v in node.values if isinstance(v, ast.FormattedValue)]
        lits = [v.value for v in node.values if isinstance(v, ast.Constant)]
        return len(vals) == 1 and all(t in ("", "+") for t in lits) and _mentions_grade(vals[0].value)
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str"
            and len(node.args) == 1 and _mentions_grade(node.args[0]))


def grade_cells(srcs: dict[str, str]) -> dict[str, int]:
    """함수 이름 → 강화 하나뿐인 표 칸 튜플 수(64 P8 진입점 정의 — 첫 실행이 곧 진입점 표)."""
    out: dict[str, int] = {}

    def walk(node, fn):
        for ch in ast.iter_child_nodes(node):
            here = ch.name if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(ch, ast.Tuple) and len(ch.elts) == 2 and fn and _grade_text(ch.elts[0]):
                out[fn] = out.get(fn, 0) + 1
            walk(ch, here)
    for src in srcs.values():
        walk(ast.parse(src), None)
    return out


def check_grade_badges(srcs: dict[str, str], table: dict) -> list[str]:
    """강화 숫자 칸을 만드는 함수 ↔ app_main.GRADE_BADGE_COLUMNS(배지 대리자를 거는 열) — 함수도 칸 수도 같아야."""
    found = grade_cells(srcs)
    want = {fn: len(cols) for fn, (_t, cols) in table.items()}
    return [f"{fn}: 강화 칸 {found.get(fn, 0)}개 · 배지 열 {want.get(fn, 0)}개"
            for fn in sorted(set(found) | set(want)) if found.get(fn, 0) != want.get(fn, 0)]


def _docstring_nodes(tree) -> set[int]:
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                out.add(id(first.value))
    return out


def _raw_time_read(fn, docs: set[int]) -> int | None:
    for n in ast.walk(fn):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            if n.value in RAW_TIME_KEYS or RAW_TIME_SQL.search(n.value):
                return n.lineno
    return None


def _time_parse(fn) -> int | None:
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("fromisoformat", "strptime"):
            return n.lineno
        if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Slice):
            s = n.slice
            if s.lower is None and s.step is None and _const(s.upper) in RAW_TIME_SLICES:
                return n.lineno
    return None


def _local_calls(fn) -> set[str]:
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("self", "cls"):
                out.add(f.attr)
    return out


def check_raw_time(srcs: dict[str, str], allow: dict = RAW_TIME_ALLOW) -> list[str]:
    out = []
    for rel, src in srcs.items():
        if rel == "matchtime.py":
            continue
        tree = ast.parse(src)
        docs = _docstring_nodes(tree)
        fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        parse_at = {f.name: _time_parse(f) for f in fns}
        for f in fns:
            a = _raw_time_read(f, docs)
            if a is None:
                continue
            hits = [("", _time_parse(f))] + [(c, parse_at[c]) for c in sorted(_local_calls(f)) if parse_at.get(c)]
            for via, b in hits:
                if b is not None and (rel, f.name, via) not in allow:
                    where = f":{b} ({via}() 안)" if via else f":{b}"
                    out.append(f"{rel}:{a} {f.name}() — 넥슨 시각 원문을 {where} 에서 직접 파싱 · matchtime 으로")
                    break
    return out


# ── SQL 실행 계획 ────────────────────────────────────────────────────────────

SQL_FILES = ("store.py", "rankcollect.py", "rankerpick.py", "rankmeta.py", "cardcollect.py", "squadcmp.py", "trackseason.py", "trackhourly.py")


def collect_sql() -> dict[str, set[str]]:
    """파싱·수집 테스트를 그대로 돌리며 store·rankcollect 가 낸 SQL 을 모은다 — {문장: {'파일:함수'}}.
    값이 박힌 문장(trace 는 ? 를 값으로 바꿔 준다)이라 그대로 EXPLAIN 할 수 있다."""
    seen: dict[str, set[str]] = {}
    real = sqlite3.connect

    def connect(*a, **k):
        conn = real(*a, **k)

        def trace(sql):
            f = sys._getframe(1)
            while f:
                fn = Path(f.f_code.co_filename).name
                if fn in SQL_FILES:
                    seen.setdefault(" ".join(sql.split()), set()).add(f"{fn}:{f.f_code.co_name}")
                    return
                f = f.f_back
        conn.set_trace_callback(trace)
        return conn

    sqlite3.connect = connect
    try:
        for name in ("test_parsing", "test_rankcollect", "test_trades", "test_rankmeta"):
            spec = importlib.util.spec_from_file_location(f"_rules_{name}", ROOT / "tests" / f"{name}.py")
            mod = importlib.util.module_from_spec(spec)
            with contextlib.redirect_stdout(io.StringIO()):
                spec.loader.exec_module(mod)
                for k, v in sorted(vars(mod).items()):
                    if k.startswith("test_") and "budget" not in k and callable(v):   # 예산 테스트는 14만 행 — trace 로 느려 뺀다
                        try:
                            v()
                        except Exception:  # noqa: BLE001 — 그 테스트의 성패는 그 파일이 본다
                            pass
        _drive_uncovered()
    finally:
        sqlite3.connect = real
    return seen


def _drive_cardcollect(path: Path) -> None:
    """카드 백필 한 바퀴(51단계) — 내 계정 · 상대 · 팀컬러 목록을 심고 가짜 넥슨으로 run 을 두 날(① ② ③ ④ ⑤ 의 SELECT 가 다 돈다)."""
    from datetime import date, timedelta
    import cardcollect
    import config
    import playerinfo
    import store
    import teamcolor
    conn = store.open_db(path)
    store.upsert_account(conn, "me", "me")
    store.set_trade_state(conn, my_ouid="me")
    day = date(2026, 10, 18)
    m = conn.execute("INSERT INTO squad_match (match_id) VALUES ('m1')").lastrowid
    for ouid, spid in (("me", 1), ("opp", 2)):
        o = conn.execute("INSERT INTO squad_owner (ouid, nickname, last_day) VALUES (?, ?, ?) RETURNING id",
                         (ouid, ouid, day.toordinal())).fetchone()[0]
        conn.execute("INSERT INTO match_squads (spid, day, match, owner, po, grade) VALUES (?, ?, ?, ?, 25, 3)",
                     (spid, day.toordinal(), m, o))
    conn.commit()
    store.save_teamcolor_meta(conn, [teamcolor.TeamColorMeta(7, "팀", "teamcolor/a.png", "", 1, 3, [])], day.isoformat())
    conn.close()
    page = lambda s: playerinfo.PlayerInfo(sp_id=s, name="가", ovr=1, height="180cm", body_type="보통",  # noqa: E731
                                           prices={3: "1,000 BP"})
    sim = lambda s: playerinfo.AbilitySim(ovr=1, groups={}, abilities={}, club_options=[(7, "팀")],  # noqa: E731
                                          position_ovrs={c: 1 for c in config.SIM_POS_OF.values()})
    keep = config.WEB_DATA
    config.WEB_DATA = True
    try:
        for d in (day, day + timedelta(days=40)):
            cardcollect.run(path, d, 600, fetch_page=page, fetch_sim=sim, sleep=lambda s: None,
                            fetch_detail=lambda t: ("", [teamcolor.Step(1, 3, [])]), fetch_list=lambda: [])
        conn = store.open_db(path)
        cardcollect.status(conn, day)
        conn.close()
    finally:
        config.WEB_DATA = keep


def _drive_squadcmp(d: Path) -> None:
    """같은 OVR 비교 자료(122) — 명단 없이 한 실행 + 카드 채우기 + 정리 · 상태 줄 · 지우기(Qt 를 띄우는 test_squadcmp 를 부르기엔 무겁다)."""
    from datetime import datetime
    import config
    import squadcmp
    import store
    now, path, fifa = datetime(2026, 11, 25, 12, 0), d / "squads.db", d / "sq_fifa.db"
    conn = squadcmp.open_db(path)
    squadcmp._save_ok(conn, 1, 1, b"x", int(now.timestamp()))
    squadcmp._save_fail(conn, 2, "gone", int(now.timestamp()))
    squadcmp._meta_set(conn, squadcmp.KEY_DAY, "2026-11-24")
    conn.close()
    store.open_db(fifa).close()
    squadcmp.prune(path, now)
    squadcmp.should_run(fifa, path, now)
    squadcmp.status_text(path, now)
    keep, keep_snap = config.squad_cmp_allowed, squadcmp._snapshot
    config.squad_cmp_allowed, squadcmp._snapshot = (lambda: True), (lambda *a: [{"profile_sn": 1, "nickname": "n"}])
    try:
        squadcmp.collect(path, fifa, lambda: None, lambda: None, now_fn=lambda: now)
        conn = squadcmp.open_db(path)
        squadcmp._save_ok(conn, 1, 1, squadcmp.pack_lineup([(7, 25, 5)]), int(now.timestamp()))
        conn.close()
        conn = store.open_db(fifa)   # 검색한 구단주가 있어야 안쪽 SELECT 까지 돈다
        conn.execute("INSERT INTO squad_owner (ouid, nickname, last_day) VALUES ('a', 'a', ?)", (now.toordinal(),))
        store.upsert_account(conn, "a", "a")
        conn.close()
        squadcmp.fill_cards(path, fifa, now.date(), cancel=lambda: True)
    finally:
        config.squad_cmp_allowed, squadcmp._snapshot = keep, keep_snap
    conn = store.open_db(fifa)
    store.squad_take(conn, "2026-11-25", 5, "a")
    store.squad_req(conn, "a")
    # 조각 ③ 화면 읽기 — rank.db 스냅숏 줄 · 닉네임으로 나 찾기 · new_season 시작 · 카드표 · 내 저장 경기
    import rankcollect
    r = sqlite3.connect(":memory:")
    r.executescript(rankcollect.SCHEMA)
    r.execute("INSERT INTO snapshots VALUES (1, '2026-11-25T08:00:00', 1, 0, NULL, 1, 1, NULL)")
    r.execute("INSERT INTO snapshot_rows (snapshot_id, rank, profile_sn, nickname, elo) VALUES (1, 1, 1, 'n', 3000)")
    squadcmp.load_compare(r, path, conn, ouid="a", my_sn=None, nickname="n", table_start=None, now=now)
    r.close()
    conn.close()
    squadcmp.purge(path)


def _drive_uncovered() -> None:
    """파싱·수집 테스트가 안 부르는 읽기 함수 — 화면 스모크만 부른다(Qt 를 띄우기엔 무겁다)."""
    import store
    with tempfile.TemporaryDirectory() as d:
        conn = store.open_db(Path(d) / "f.db")
        try:
            store.all_match_ids(conn)
            store.try_failed(conn, "c:1:page")
            store.today_payloads(conn, "a", 50, "2026-01-01 00:00:00", "2026-01-02 00:00:00")   # 109 J10 트레이 오늘 전적 — test_today_line 도 부른다
            store.load_notes(conn)                              # 109 내 메모 — test_notes·화면 스모크가 부른다
            store.load_card_extras(conn, [1])
            import trackseason                                  # 137 1시간 기록 시즌 가르기 — test_trackseason 이 부른다
            trackseason.judge(conn, "2026-10-28T07:00:00", 1.0, None)
            conn.execute("INSERT INTO elo_hourly (ouid, taken_at, season_from) VALUES ('a', '2026-10-30T09:00:00', '2026-10-01T00:00:00')")
            trackseason.backfill(conn, ["2026-10-29"])
            store.elo_hourly_rows(conn, "a", "2026-10-30T09:00:00")   # 137 ③ [시간별] 읽기 — HourlyLoader(화면 스모크)
            store.elo_cut_hourly_rows(conn, "2026-10-30T09:00:00", (200, 1000))
            trackseason.clear(conn)
            import ranker
            from datetime import datetime
            import trackhourly                                  # 137 1시간 기록 받기 — test_trackhourly 가 부른다(가짜 넥슨 한 바퀴)
            conn.execute("INSERT INTO elo_track (ouid, profile_sn, nickname, added_at) VALUES ('a', 1, 'A', '2026-12-01')")
            conn.commit()
            _ref = "2026-12-09T05:00:00"
            import config
            _on, config.WEB_DATA = config.WEB_DATA, True        # CI 에는 웹 데이터 스위치가 꺼져 있다 — 꺼지면 run 이 SELECT 를 안 돈다
            try:
                trackhourly.run(conn, trackhourly.load_tracked(conn), datetime(2026, 12, 9, 5, 52),
                                fetch_rows=lambda p, **_: ranker.RankPageResult(p, [], "", _ref),
                                fetch_person=lambda n, **_: ranker.RankerInfo(n, rank=3, profile_sn=1, ref_time=_ref),
                                sleep=lambda s: None)
            finally:
                config.WEB_DATA = _on
            store.budget_mark_429(conn, "2026-12-09", f"{trackhourly.KIND}_block")   # 막힌 시각을 읽는 SELECT 까지 돌게
            trackhourly._resting(conn, "2026-12-09", datetime(2026, 12, 9, 6, 0))
            trackhourly.load_ref_state(conn)
            trackhourly.load_status(conn)
            trackhourly.should_turn_off(conn, "2026-12-01T00:00:00")
            store.list_accounts(conn)
            store.load_details_by_ids(conn, ["a", "b"])
            store.load_seasons(conn)
            store.load_team_colors(conn, ["가", "나"])
            store.recent_searches(conn)
            store.set_trade_state(conn, my_ouid="a")            # 108 C 내 계정 — 값이 없으면 accounts 를 안 읽는다
            store.my_account(conn, 50)
            store.match_dates(conn, "a", "2026-01-01")          # 예측(1.3.1) — test_predict·화면 스모크가 부른다
            store.fix_squad_days(conn)                          # 63 옛 줄 날 다시 세기 — test_rankerpick·test_storage 가 부른다
            store.predictions(conn)
            store.predictions(conn, "a")
            store.account_nickname(conn, "a")                   # 거래 화면 띠(1.4.1) — 화면 스모크가 부른다
            store.trait_squads(conn)                            # 포지션 특성(32단계) — test_traits 가 부른다
            store.prune_trait_squads(conn, on_at=None, keep={1})
            store.trait_block_streak(conn)                      # 특성 막힘 날짜(32단계 단계 3) — test_traits 가 부른다
            store.card_block_streak(conn, "card_backfill", "2026-10-01")   # 카드 백필(51단계) — test_cardcollect 가 부른다
            store.card_price_rows(conn, 2)                      # 68 C5·C6 날짜별 시세 — test_cardviews·화면 스모크가 부른다
            store.load_step_members(conn)                       # 110 R1 팀컬러 단계표 — 화면 스모크(SimilarLoader)가 부른다
            _drive_cardcollect(Path(d) / "c.db")
            _drive_squadcmp(Path(d))                            # 같은 OVR 비교 자료(122) — test_squadcmp 가 부른다
            store.owner_round_running(conn)                     # 구단주 분포(49단계) — test_ownerdist 가 부른다
            store.owner_round_last_end(conn, ("done",))
            store.owner_done_hashes(conn, 1)
            store.owner_dist_rows(conn, 1)
            store.owner_req_since(conn, "2026-10-01T00:00:00")
            store.owner_round_results(conn, "2026-10-01")       # 구단주 분포 예약(49단계 ③a) — test_ownerdist 가 부른다
            store.owner_dist_has_data(conn)
            # 57 K12 내 특성 · K9 저장 공간 — test_storage 가 부른다
            store.save_my_traits(conn, "a", sn=1, match_id="m", team="1:0", state="ok", body=[], fetched_at="2026-10-20")
            store.my_traits(conn, "a")
            store.prune_my_traits(conn, "b")
            store.prune_my_traits(conn, None)
            store.table_bytes(conn, store.CARD_TABLES + store.DIST_TABLES)
            # 96 W2 받지 못한 경기 — 화면 스모크(test_missed_details_are_retried_and_counted_96)가 부른다 · 줄이 있어야 안쪽 SQL 이 돈다
            store.record_detail_failures(conn, "a", 52, {"m1": store.RETRY_ERROR}, "2026-11-10")
            store.record_detail_failures(conn, "a", 52, {"m1": store.RETRY_NETWORK}, "2026-11-10")
            store.load_detail_retry(conn, "a", 52)
            store.copy_kept(Path(d) / "f.db", Path(d) / "kept.db")
            # 줄 섞기(50단계 V1) — 옛 done 바퀴 하나를 심어 안쪽 SELECT 까지 돌린다(test_ownerdist 가 부른다)
            conn.execute("INSERT INTO owner_dist_state (seed, started_at, ended_at, result) VALUES (1, 'a', 'b', 'done')")
            conn.execute("INSERT INTO owner_dist (round_id, stratum, n_games) VALUES (1, 1, 1)")
            conn.commit()
            store.owner_dist_mix_pending(conn)
        finally:
            conn.close()
        import rankcollect
        r = rankcollect.open_rank_db(Path(d) / "r.db")
        try:
            rankcollect.raw_snapshots(r)
            rankcollect.snapshot_games(r, 1)
            rankcollect.season_cuts(r)
            import rankerpick                                   # 랭커 픽 대상 · 12 찾기의 팀컬러·순위(2.1.1)
            r.execute("INSERT INTO snapshots (id, taken_at, row_count, dup_count, season_seq, new_season)"
                      " VALUES (1, '2026-10-06T10:00:00', 1, 0, 1, 0)")
            r.execute("INSERT INTO snapshot_rows (snapshot_id, rank, profile_sn, nickname) VALUES (1, 1, 5, 'n')")
            rankerpick.top_rankers(r)
            rankerpick.top_rankers(r, snapshot_id=1)             # 구단주 분포 이어 받기(49단계) — 바퀴를 시작한 스냅숏
            rankerpick.latest_raw_snapshot(r)
            rankerpick.snapshot_index(r)
        finally:
            r.close()
    # 선수 색인 · 랭커 픽 받기·집계·지우기(2.1.1) — 화면 없이 도는 테스트를 그대로
    sys.path.insert(0, str(ROOT / "tests"))
    import rankmeta                                             # 이름 → 엠블럼(40단계) — 시즌 스냅숏이 있어야 JOIN 이 돈다
    import test_rankmeta as trm
    db = trm.DB()
    try:
        db.snap(trm.T0, [{"sn": 1, "rank": 1, "color": "A"}])
        rankmeta.emblems_by_name(db.ro())
    finally:
        db.close()
    import test_rankerpick as trp
    for t in (trp.test_save_indexes_squads, trp.test_backfill_resumes_and_skips_indexed, trp.test_owner_lookup_window_and_grade,
              trp.test_player_scope_owners_merge_cards_and_count_once,   # 선수 단위 조회(50단계 N30) — IN (카드들)

              trp.test_ranker_pick_collects_and_saves, trp.test_ranker_pick_second_429_stops_for_the_day,
              trp.test_ranker_pick_summary, trp.test_clear_removes_ranker_pick_data,
              trp.test_recommend_candidates_sources,    # 11-lite 추천 후보(17단계 — 색인·내 상대 마지막 경기)
              trp.test_pick_days_add_once_by_match_day_only_pick_top):   # 랭커 픽 날짜별(2.3.1 N15)
        t()


def sql_functions() -> set[str]:
    """SELECT 를 품은 함수 — 이게 전부 collect_sql 에 나와야 검사가 빈 게 아니다."""
    out = set()
    for fn in SQL_FILES:
        src = _src(ROOT / fn)
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and re.search(r"\bSELECT\b", ast.get_source_segment(src, node) or ""):
                out.add(f"{fn}:{node.name}")
    return out


def temp_sorts(seen: dict[str, set[str]]) -> tuple[list[str], int]:
    import rankcollect
    import squadcmp
    import store
    dbs = []
    for schema in (store.SCHEMA, rankcollect.SCHEMA, squadcmp.SCHEMA):
        c = sqlite3.connect(":memory:")
        c.executescript(schema)
        dbs.append(c)
    bad, n = [], 0
    for sql, who in seen.items():
        if not re.match(r"(SELECT|UPDATE|DELETE|INSERT|WITH)\b", sql, re.I):
            continue
        plan = None
        for c in dbs:
            try:
                plan = " | ".join(r[3] for r in c.execute("EXPLAIN QUERY PLAN " + sql))
                break
            except sqlite3.Error:
                continue
        if plan is None:
            continue                      # 테스트가 만든 임시 표 등 — 두 스키마 어디에도 없다
        n += 1
        tables = set(re.findall(r"\b(?:FROM|JOIN)\s+(\w+)", sql, re.I))
        if tables and tables <= SQL_SMALL_TABLES:
            continue
        if "TEMP B-TREE" in plan and not any(
                w in SQL_TEMP_ALLOW and SQL_TEMP_ALLOW[w].search(sql) for w in who):
            bad.append(f"{sorted(who)} {sql[:120]} => {plan}")
    return bad, n


# ── 경기 결과 원문 길(108 A) ──────────────────────────────────────────────────
# 승·무·패를 **세는** 자리는 models.result_of(내 쪽 "오류" + 상대 몰수승 = 패), 경기 **내용**으로 평균·짝 비교를 내는 자리는
# 빈 판(models.is_blank)을 건너뛴다. 원문을 읽는 함수가 새로 생기면 어느 쪽인지 표에 적게 한다 — 빠뜨리면 몰수패가
# 한 화면만 "오류"로 빠지거나 지워진 0 이 평균에 섞이는데, 둘 다 예외 없이 숫자만 조용히 틀어진다.
RESULT_FILES = ("*.py",)
RESULT_SKIP_FILES = {"demodata.py", "check_api.py"}   # 지어낸 자료 · 터미널 점검 출력(골든이 따로 본다)
RESULT_READ = re.compile(r"(?<![\w.])(?:_me_opp|_result_of|_wdl_of|result_of)\(|models\.result_of\(|\"matchResult\"")
RESULT_COUNT_CALL = re.compile(r"(?<![\w.])result_of\(|models\.result_of\(")
RESULT_RAW = re.compile(r"(?<![\w.])_result_of\(|\"matchResult\"")
RESULT_BLANK = re.compile(r"(?<![\w.])is_blank\(|models\.is_blank\(|\.blank\b")
RESULT_HELPERS = {"models.result_of", "stats._me_opp", "stats._result_of", "stats._wdl_of"}   # 원문을 읽는 것이 일
C, N, D, A = "count", "content", "dist", "asis"
RESULT_PATHS = {   # 함수 → 처리 묶음 · 이유는 ROADMAP 108 A 표
    "models.parse_match": {C, N},          # result·blank·no_squad 를 채운다 — MatchSummary 길 전부가 여기서
    "stats.win_divisions": {C},            # 달력·운 범위·FC — summarize 와 같은 날별 승무패
    "stats.division_stats": {C, N},
    "records._games": {C, N},              # 점수를 쓰는 업적은 빈 판을 건너뛴다(M1)
    "squad_timeline._Games.__init__": {C},  # 창은 득실 합계만 — 평균 분모가 없다
    "stats.formation_stats": {C}, "teamcolor_calc.combo_rows": {C},
    "stats.opponent_cards": {C},
    "stats.team_profile": {N}, "stats.versus_profile": {N}, "stats.discipline_stats": {N}, "stats.pass_style": {N},
    "stats._per_match": {N}, "stats.clutch_summary": {N}, "stats.goal_minute_buckets": {N},
    "stats.possession_stats": {N}, "stats.shot_summary": {N},
    "habits.goal_flow": {N}, "habits.half_share_diff": {N}, "habits.side_totals": {N}, "habits.attack_routes": {N},
    "habits.pos_diff": {D},                # 구단주 분포와 같은 108 전 기준(J2 · F16)
    # 선수·슛 한 줄씩이 재료이거나 한 경기 화면 — 빈 쪽은 낼 것이 없다
    **{k: {A} for k in (
        "stats.trade_hint", "stats.own_squad", "stats.opponent_squad", "stats.aggregate_players",
        "stats.result_breakdown", "stats.shootout_games", "stats.shot_map", "stats.shot_type_counts",
        "stats.player_finishing_trend", "stats.finishing_ranking", "stats._opp_scope", "stats.key_players",
        "stats.match_sides", "stats.match_versus", "stats.latest_match_with", "stats.match_goals", "stats.match_shots",
        "stats.match_mvp", "stats.rating_trend", "stats.recent_ratings", "stats._my_pair_sums", "records.day_player",
        "sessions.top_scorer", "squad_timeline._lineups", "teamcolor_calc.my_lineups",
        "stats.after_streak_rates", "stats.team_color_baseline")},   # 끝 둘은 MatchSummary.result(이미 result_of)를 _wdl_of 로
}
del C, N, D, A


def _qual_funcs(tree) -> list[tuple[str, ast.AST]]:
    out = []

    def walk(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append((prefix + ch.name, ch))
                walk(ch, prefix + ch.name + ".")
            elif isinstance(ch, ast.ClassDef):
                walk(ch, prefix + ch.name + ".")
            else:
                walk(ch, prefix)
    walk(tree, "")
    return out


def result_readers(srcs: dict[str, str]) -> dict[str, str]:
    """{모듈.함수: 몸통} — 경기 결과 원문(또는 그 도우미)을 읽는 함수. 안쪽 함수는 바깥 몸통에도 든다."""
    out = {}
    for rel, src in srcs.items():
        if rel in RESULT_SKIP_FILES or "/" in rel:
            continue
        lines = src.splitlines()
        for q, f in _qual_funcs(ast.parse(src)):
            body = "\n".join(lines[f.lineno - 1:f.end_lineno])
            if RESULT_READ.search(body):
                out[f"{rel[:-3]}.{q}"] = body
    return out


def check_result_paths(srcs: dict[str, str], table: dict = RESULT_PATHS) -> list[str]:
    out = []
    found = result_readers(srcs)
    for name, body in sorted(found.items()):
        if name in RESULT_HELPERS:
            continue
        kinds = table.get(name)
        if kinds is None:
            out.append(f"{name}: 경기 결과 원문을 읽는데 RESULT_PATHS 에 없다 — 세는 자리면 result_of · 평균이면 is_blank")
            continue
        if "count" in kinds and (not RESULT_COUNT_CALL.search(body) or RESULT_RAW.search(body)):
            out.append(f"{name}: 승무패를 세는 자리인데 models.result_of 를 안 쓰거나 원문(_result_of·matchResult)을 읽는다")
        if "content" in kinds and not RESULT_BLANK.search(body):
            out.append(f"{name}: 평균·짝 비교 자리인데 빈 판(is_blank·.blank)을 안 거른다")
    out += [f"{name}: RESULT_PATHS 에 있는데 원문을 안 읽는다(지운 줄)" for name in sorted(set(table) - set(found))]
    return out


# ── 테스트 ───────────────────────────────────────────────────────────────────

def _all(files) -> dict[str, str]:
    return {_rel(p): _src(p) for p in files}


def test_no_direct_combobox():
    assert check_combo({"x.py": "from PySide6.QtWidgets import QComboBox\nc = QComboBox()\n"}), "심은 위반을 못 잡는다"
    assert not check_combo({"x.py": "c = NoScrollComboBox()\n"})
    assert check_combo(_all(APP_FILES)) == []


def test_lists_open_on_enter_96():
    bad = "t.itemDoubleClicked.connect(f)\nself.lst.doubleClicked.connect(g)\nt.cellDoubleClicked.connect(h)\n"
    assert len(check_open_on_enter({"x.py": bad})) == 3, "심은 위반을 못 잡는다"
    assert not check_open_on_enter({"x.py": "t.itemActivated.connect(f)\nself.lst.activated.connect(g)\n"})
    assert check_open_on_enter(_all(APP_FILES)) == []


def test_dialogs_fit_to_screen():
    bad = "class D(QDialog):\n    def __init__(self):\n        self.resize(600, 400)\n"
    bad_fn = "def f(self):\n    dlg = QDialog(self)\n    dlg.resize(1, 1)\n"
    ok = "def f(self):\n    dlg = QDialog(self)\n    fit_to_screen(dlg, 560, 480)\n"
    assert len(check_dialog_fit({"x.py": bad, "y.py": bad_fn})) == 2, "심은 위반을 못 잡는다"
    assert not check_dialog_fit({"x.py": ok})
    assert check_dialog_fit(_all(APP_FILES)) == []


def test_text_io_names_encoding():
    bad = ("open('a.txt')\nopen('a.txt', 'w')\nPath('a').read_text()\np.write_text('x')\n"
           "subprocess.run(['git'], capture_output=True, text=True)\n")
    ok = ("open('a.bin', 'rb')\nopen('a', encoding='utf-8')\nPath('a').read_text(encoding='utf-8')\n"
          "subprocess.run(['git'], capture_output=True)\n"
          "subprocess.run(['git'], text=True, encoding='utf-8')\n")
    assert len(check_encoding({"x.py": bad})) == 5, check_encoding({"x.py": bad})
    assert check_encoding({"x.py": ok}) == []
    assert check_encoding(_all(ALL_PY)) == []


def test_signals_carry_objects():
    planted = "s = Signal(list, int)\nt = Signal(dict)\nu = QtCore.Signal(dict)\nv = pyqtSignal(list)\n"
    assert len(check_signals({"x.py": planted})) == 4, check_signals({"x.py": planted})
    assert not check_signals({"x.py": "s = Signal(object, int)\n"})
    assert check_signals(_all(APP_FILES)) == []


def test_binding_is_pyside6_only():
    planted = ("from PyQt6.QtCore import Qt\nfrom PyQt6 import sip\nimport PyQt6.QtGui\nimport sip\n"
               "def f():\n    from PyQt6.QtWidgets import QLabel\n")
    assert len(check_binding({"x.py": planted})) == 5, check_binding({"x.py": planted})
    assert not check_binding({"x.py": "from PySide6.QtCore import Qt\nimport shiboken6\n# PyQt6 는 옛 바인딩\n"})
    assert check_binding(_all(ALL_PY)) == []


def test_qt_value_objects_not_judged_by_bool():
    planted = ("def f():\n    p = QPixmap(path)\n    if p:\n        pass\n    return not p\n"
               "def g():\n    s = QSize(0, 0)\n    return s or other\n")
    assert len(check_value_truth({"x.py": planted})) == 3, check_value_truth({"x.py": planted})
    assert not check_value_truth({"x.py": "def f():\n    p = QPixmap(path)\n    if not p.isNull():\n        pass\n"})
    assert check_value_truth(_all(APP_FILES)) == []


def test_vararg_slots_do_not_read_args():
    planted = ("b.clicked.connect(lambda *a: f(a[0]))\nb.clicked.connect(partial(g, 1))\n"
               "b.clicked.connect(functools.partial(g, 1))\n")
    assert len(check_vararg_slots({"x.py": planted})) == 3, check_vararg_slots({"x.py": planted})
    assert not check_vararg_slots({"x.py": "b.clicked.connect(lambda *_: f())\n"
                                           "b.clicked.connect(lambda _=False, n=1: f(n))\n"})
    assert check_vararg_slots(_all(APP_FILES)) == []


def test_every_test_main_runs_under_watchdog():
    planted = {"tests/test_x.py": "def main():\n    for t in tests:\n        t()\n",
               "tests/test_y.py": "def main():\n    with watchdog.limit(t.__name__):\n        t()\n"}
    assert check_watchdog(planted) == ["tests/test_x.py — main() 의 테스트가 watchdog.limit 밖"], check_watchdog(planted)
    files = sorted(ROOT.glob("tests/test_*.py"))
    assert len(files) > 20, "테스트 파일을 못 찾았다(빈 검사)"
    assert check_watchdog(_all(files)) == []


def check_test_heads(srcs: dict[str, str], project: set[str]) -> list[str]:
    """프로젝트 모듈(config 를 직접·간접으로 끌어오는 것)을 import 하는 테스트 파일은 그 첫 import 보다 **위에서** `import watchdog` 를 한다(109 J8).
    머리(watchdog)가 FIFA_NO_CRED=1 을 주므로, 늦으면 config 가 개발 PC 의 진짜 자격 증명을 메모리로 읽는다 —
    임시 폴더·가짜 키로 도는 테스트가 진짜 키를 덮거나 읽는 길. 줄 번호로 비교한다(함수 안 import 도 센다)."""
    out = []
    for rel, src in srcs.items():
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        wd = first = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module.split(".")[0]]
            else:
                continue
            for n in names:
                if n == "watchdog" and (wd is None or node.lineno < wd):
                    wd = node.lineno
                if n in project and (first is None or node.lineno < first):
                    first = node.lineno
        if first is not None and (wd is None or wd > first):
            out.append(f"{rel}:{first} — 프로젝트 모듈 import 가 `import watchdog`(FIFA_NO_CRED) 보다 앞")
    return out


def test_every_test_imports_the_no_cred_head_before_config_109():
    project = {p.stem for p in ROOT.glob("*.py")} | {p.stem for p in ROOT.glob("tools/*.py")} | {"server"}
    # 막지 않았으면: 머리 없이 config 를 import 하는 파일은 그 순간 진짜 자격 증명 관리자를 읽는다
    planted = {"tests/test_late.py": "import config\nimport watchdog\n",
               "tests/test_none.py": "import app_main\n",
               "tests/test_inner.py": "def f():\n    import store\nimport watchdog\n",
               "tests/test_ok.py": "import watchdog\nimport config\n",
               "tests/test_plain.py": "import json\n"}
    got = check_test_heads(planted, project)
    assert [g.split(":")[0] for g in got] == ["tests/test_late.py", "tests/test_none.py", "tests/test_inner.py"], got
    files = sorted(ROOT.glob("tests/test_*.py"))
    assert len(files) > 20, "테스트 파일을 못 찾았다(빈 검사)"
    assert check_test_heads(_all(files), project) == []
    # 머리 자체: watchdog 을 import 하면 FIFA_NO_CRED=1 이 켜진다
    code = "import os, sys; os.environ.pop('FIFA_NO_CRED', None); sys.path.insert(0, r'%s'); import watchdog; print(os.environ.get('FIFA_NO_CRED'))" % (ROOT / "tests")
    import subprocess
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.stdout.strip() == "1", (r.stdout, r.stderr[-300:])


def test_every_modal_the_app_uses_is_blocked_in_smoke():
    guarded = guarded_modals(_src(ROOT / "tests" / "test_ui_smoke.py"))
    # 차단 목록을 못 읽으면 아래 검사가 전부 위반이 되거나(엄격) — 반대로 읽기가 넓으면 비어 있어도 통과한다
    assert {"QMessageBox.warning", "QMessageBox.question", "QDialog.exec", "QApplication.exec"} <= guarded, guarded
    bad = ("QInputDialog.getText(None)\nQMessageBox.about(None, 'a', 'b')\n"
           "def f():\n    m = QMenu()\n    m.exec(pos)\n")
    assert len(check_modals({"x.py": bad}, guarded)) == 3, check_modals({"x.py": bad}, guarded)
    assert not check_modals({"x.py": "QMessageBox.warning(None, 'a', 'b')\n"}, guarded)
    assert check_modals(_all(APP_FILES), guarded) == []


def test_colors_only_in_theme():
    bad = "p.setPen(QColor('#ffffff'))\nc = QColor(10, 20, 30)\n"
    assert len(check_colors({"x.py": bad})) == 2, "심은 위반을 못 잡는다"
    assert not check_colors({"theme.py": "A = '#ffffff'\n"})
    # 예외 표는 그 이름의 할당 안에서만 — 같은 파일 다른 자리는 잡힌다
    assert check_colors({"playerinfo.py": "STAT_COLOR_BUCKETS = ['#ffffff']\nX = '#000000'\n"}) == \
        ["playerinfo.py:2 색 \"#000000\" — theme.py 에 둔다"]
    assert check_colors(_all(APP_FILES)) == []


def test_font_sizes_only_in_theme():
    planted = (
        "f.setPixelSize(14)\n"                                  # 1
        "f.setPointSize(9)\n"                                   # 2
        "f.setPointSizeF(9.5)\n"                                # 3
        "f.setPixelSize(max(9, px - 3))\n"                      # 4
        "w.setStyleSheet(f'color: red; font-size: 13px;')\n"    # 5
        "FitLabel(t, base_pt=30, min_pt=14)\n"                  # 6 (둘이어도 한 줄에 둘)
        "_label('x', pt=18)\n"                                  # 7
        "class A:\n    MIN_FONT_PX = 9\n"                      # 8
        "def g(base_pt=30):\n    pass\n"                       # 10
    )
    found = check_font_sizes({"x.py": planted})
    assert sorted({int(f.split(":")[1].split()[0]) for f in found}) == [1, 2, 3, 4, 5, 6, 7, 9, 10], found
    assert len(found) == 10, found      # 6번 줄은 둘
    ok = ("f.setPixelSize(T.PX_S)\nf.setPointSize(base.pointSize() + 1)\nf.setPixelSize(max(T.PX_FLOOR, px - 3))\n"
          "f.setPixelSize(round(T.BASE_FONT_PX * 2))\nf.setPointSizeF(f.pointSizeF() * 1.25)\n"
          "w.setStyleSheet(f'font-size: {T.PX_S}px;')\nFitLabel(t, base_pt=T.PT_TITLE)\nMIN_FONT_PX = T.PX_FLOOR\n"
          "def g(pt=None):\n    pass\n")
    assert check_font_sizes({"x.py": ok}) == []
    # theme.py 는 상수를 정의하는 자리
    assert check_font_sizes({"theme.py": planted}) == []
    assert len(check_font_sizes({"charts.py": planted})) == 10, "charts.py 가 검사 밖이다(80 에서 뺐다)"
    assert check_font_sizes(_all(APP_FILES)) == []


SPACING_METHODS = {"setSpacing", "setContentsMargins", "addSpacing", "setHorizontalSpacing", "setVerticalSpacing"}
SPACING_STEP = 4   # 86 D2 — 바깥 배치는 8 의 배수 · 부품 안 좁은 간격은 4 까지. 숫자로 박은 여백은 4 의 배수여야 한다


def check_spacing(srcs: dict[str, str]) -> list[str]:
    """레이아웃 여백·간격에 숫자로 박은 값 중 SPACING_STEP 의 배수가 아닌 것. 변수·식은 안 본다(값이 계산이라)."""
    out = []
    for name, src in srcs.items():
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in SPACING_METHODS:
                for a in n.args:
                    c = a.operand if isinstance(a, ast.UnaryOp) else a
                    if isinstance(c, ast.Constant) and isinstance(c.value, int) and c.value % SPACING_STEP:
                        out.append(f"{name}:{n.lineno} {n.func.attr} 의 {c.value} — {SPACING_STEP}px 단위로")
    return out


def test_spacing_on_4px_grid_86():
    planted = ("v.setSpacing(6)\nv.setContentsMargins(12, 10, 12, 10)\nh.addSpacing(-3)\ng.setHorizontalSpacing(14)\n"
               "ok.setSpacing(8)\nok.setContentsMargins(0, 4, 16, 24)\nok.addSpacing(-8)\nok.setSpacing(gap)\n")
    found = check_spacing({"x.py": planted})
    assert [int(f.split(":")[1].split()[0]) for f in found] == [1, 2, 2, 3, 4], found
    assert check_spacing(_all(APP_FILES)) == [], "\n".join(check_spacing(_all(APP_FILES))[:20])


def test_old_color_names_are_gone():
    bad = ('c = T.GREEN\nQSS = f"a {{ color: {GREEN}; }}"\ndef f():\n    """ON_ACCENT 위 글자"""\n'
           "x = theme.RED  # 주석의 YELLOW 는 안 센다\n")
    found = check_old_color_names({"x.py": bad})
    assert [f.split(":")[1].split()[0] for f in found] == ["1", "2", "4", "5"], found
    assert not check_old_color_names({"x.py": "c = T.GOOD  # 옛 GREEN\nd = T.ACCENT_SOFT\ne = 'GREENISH'\n"})
    # test_rules 자신은 위의 심은 위반을 품고 있어 뺀다
    assert check_old_color_names(_all(p for p in ALL_PY if p.name != "test_rules.py")) == []


def test_gone_names_stay_gone():
    planted = 'from widgets import win_rate_bar\nb = widgets.win_rate_bar(1, 0, 0)\n# 주석 win_rate_bar\nx = "win_rate_bar"\n'
    assert [f.split(":")[1].split()[0] for f in check_gone_names({"x.py": planted})] == ["1", "2"], \
        check_gone_names({"x.py": planted})
    assert check_gone_names(_all(p for p in ALL_PY if p.name != "test_rules.py")) == []


def check_loader_meta_calls(src: str, cls: str = "MatchLoader", allowed: str = "_meta") -> list[str]:
    """108 C(3회차 S1) — 앱이 스스로 띄운 검색 로더(auto)는 게임 중 메타를 넥슨에 묻지 않는다. 그 판정은 MatchLoader._meta 한 곳이라
    로더 안에서 get_meta( 를 직접 부르면 게임 중에도 정적 메타 파일을 받는다(옛 _current_grade 가 그랬다)."""
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for fn in node.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name == allowed:
                    continue
                for sub in ast.walk(fn):
                    if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
                            and sub.func.attr == "get_meta"):
                        out.append(f"{cls}.{fn.name}:{sub.lineno} get_meta 직접 — self._meta 를 거친다")
    return out


def test_loader_meta_goes_through_one_helper_108():
    planted = ("class MatchLoader:\n"
               "    def _meta(self, n):\n        return self._api.get_meta(n)\n"
               "    def _current_grade(self):\n        raw = self._api.get_meta('division')\n"
               "    def ok(self):\n        return self._meta('spid')\n"
               "class Other:\n    def f(self):\n        return api.get_meta('spid')\n")
    assert check_loader_meta_calls(planted) == ["MatchLoader._current_grade:5 get_meta 직접 — self._meta 를 거친다"], \
        check_loader_meta_calls(planted)
    bad = check_loader_meta_calls(_src(ROOT / "app_main.py"))
    assert bad == [], bad


def test_grade_cells_are_badged():
    # 64 P8 — 강화 숫자 하나만 든 표 칸은 배지로. 심은 소스: 잡혀야 할 넷(f"{}"·f"+{}"·str()·if-else) · 아닌 셋(변화·목록·라벨)
    planted = ("def a(r, e, t):\n"
               "    r.append([(f'{e.grade}', 1), (f'+{t.cur_grade}' if t else '-', 0)])\n"
               "def b(e, now_grade):\n    return [(str(now_grade or '-'), 0), (str(e.grade_to) if e else '-', 0)]\n"
               "def c(e, c2):\n    x = (f'{e.grade_from} → {e.grade_to}', 0)\n"
               "    y = (' · '.join(f'{g}강' for g in c2.grades), 0)\n    z = QLabel(f'{e.grade}강')\n")
    assert grade_cells({"x.py": planted}) == {"a": 2, "b": 2}, grade_cells({"x.py": planted})
    assert check_grade_badges({"x.py": planted}, {"a": ("t", (1, 2)), "b": ("t", (3,))}) == ["b: 강화 칸 2개 · 배지 열 1개"]
    import app_main
    srcs = {f: _src(ROOT / f) for f in GRADE_FILES}
    bad = check_grade_badges(srcs, app_main.MainWindow.GRADE_BADGE_COLUMNS)
    assert bad == [], bad


def test_weak_samples_go_through_is_weak():
    # 심은 위반 다섯(DONE.md 2.6.1 A6) — 직접 비교 · 별칭 · 경기 수 · 지역 문턱 · config 문턱
    bad = ("def a(b):\n    if b.games < MIN_COND: pass\n"
           "def c(p):\n    few = core.MIN_COND\n    if p.games < few: pass\n"
           "def d(s):\n    if s.total < MIN_BASE: pass\n"
           "def e(games, min_n):\n    weak = games < min_n\n"
           "def f(c):\n    if c.met < config.OPP_CARD_MIN: pass\n")
    assert len(check_weak({"x.py": bad})) == 5, check_weak({"x.py": bad})
    ok = ("def a(b):\n    if core.is_weak(b.rated, MIN_COND): pass\n"
          "def g(minute):\n    if minute < 45: pass\n"
          "def h(a, b, x):\n    if x < min(a, b): pass\n")
    assert check_weak({"x.py": ok}) == []
    # 첨자·덧셈 안의 문턱도(맨 이름만 보던 첫 판은 창 크기 비교 app_main.initial_window 를 놓쳤다)
    assert len(check_weak({"x.py": "def w(a, f):\n    return a >= LIM.MIN_N[0] + f\n"})) == 1
    # 예외는 (파일, 함수, 이름) — 같은 파일 다른 함수는 잡힌다
    assert check_weak({"x.py": "def z(t):\n    return t < X_MIN\n"}, {("x.py", "y", "X_MIN"): ""})
    srcs = {f: _src(ROOT / f) for f in WEAK_FILES}
    assert check_weak(srcs) == [], "\n".join(check_weak(srcs))
    # 표에 쓰이지 않는 줄이 남지 않게 — 지운 코드의 예외가 남으면 다음 위반을 봐준다
    used = set()
    for key in WEAK_ALLOW:
        if check_weak({key[0]: srcs[key[0]]}, {k: v for k, v in WEAK_ALLOW.items() if k != key}):
            used.add(key)
    assert used == set(WEAK_ALLOW), sorted(set(WEAK_ALLOW) - used)


def test_rate_classes_table_is_complete():
    # 표(models.RATE_CLASSES)가 빠지면 test_parsing 의 "mixed 가 bool" 검사가 그 클래스를 안 본다
    import models
    planted = {"x.py": "class A(RateMixin):\n    pass\n"
                       "class B:\n    def rate(self, w):\n        return win_pct(*w, self.mixed)\n"
                       "class C:\n    win: int = 0\n"}
    assert rate_classes(planted) == {"A", "B"}, rate_classes(planted)
    found = rate_classes({f: _src(ROOT / f) for f in RATE_FILES})
    assert found == set(models.RATE_CLASSES), (sorted(found - set(models.RATE_CLASSES)),
                                               sorted(set(models.RATE_CLASSES) - found))


def test_every_query_avoids_temp_sort():
    seen = collect_sql()
    need, ran = sql_functions(), {w for ws in seen.values() for w in ws}
    # 막지 않았으면: 함수가 안 돌면 그 쿼리는 검사 밖이다 — "TEMP 0" 이 빈 검사일 수 있다
    assert need <= ran, f"SQL 을 한 번도 안 낸 함수(검사 밖): {sorted(need - ran)}"
    bad, n = temp_sorts(seen)
    assert n >= 100, f"검사한 문장 {n}개 — 수집이 비었다"
    assert bad == [], "\n".join(bad)


def test_temp_sort_check_catches_unindexed_order():
    # 인덱스 없는 열로 정렬하는 문장을 심으면 잡혀야 한다(예외 표가 넓어 다 통과시키지 않는지도)
    bad, n = temp_sorts({"SELECT payload FROM matches ORDER BY payload": {"store.py:load_details"},
                         "SELECT match_id FROM matches WHERE match_id = 'a'": {"store.py:x"},
                         "SELECT nickname FROM accounts ORDER BY nickname": {"store.py:y"},
                         "SELECT m.payload FROM matches m JOIN accounts a ON a.ouid = m.match_id "
                         "ORDER BY m.payload": {"store.py:z"}})
    # 작은 표만 읽는 정렬은 봐주되, 큰 표가 하나라도 끼면 잡는다
    assert n == 4 and len(bad) == 2, (n, bad)

def test_nexon_times_are_parsed_only_in_matchtime():
    planted = {
        "a.py": "def f(d):\n    return datetime.fromisoformat(d.get('matchDate'))\n",                 # 한 줄
        "b.py": "def f(d):\n    raw = d['matchDate']\n    when = datetime.fromisoformat(raw)\n",        # 두 줄 꼴
        "c.py": "def _p(s):\n    return datetime.strptime(s, '%Y')\n"
                "def f(d):\n    return _p(d.get('matchDate'))\n",                                     # 도우미 함수 꼴
        "d.py": "class L:\n    def _p(self, s):\n        return s[:10]\n"
                "    def f(self, r):\n        return self._p(r['achievementDate'])\n",                 # 메서드 도우미
        "e.py": "def f(c):\n    for r in c.execute('SELECT match_date FROM matches'):\n        yield r[0][:19]\n",  # SQL 열
        "f.py": "def f(r):\n    return r.get('trade_date')[:10]\n",                                    # M4 Row 키
        "g.py": "def f(r):\n    return str(r.get('createDate') or '')[:10]\n",
    }
    found = check_raw_time(planted, allow={})
    assert len(found) == len(planted), found
    ok = {"x.py": "def f(d):\n    '''matchDate 를 [:10] 으로 자르지 않는다'''\n    return matchtime.day(d.get('matchDate'))\n",
          "y.py": "def f(ms):\n    return [m.match_date.isoformat()[:10] for m in ms]\n",     # KST 속성 — 원문 아님
          "matchtime.py": "def parse(raw):\n    return datetime.fromisoformat(raw['matchDate'])\n"}
    assert check_raw_time(ok, allow={}) == [], check_raw_time(ok, allow={})
    files = [p for g in RAW_TIME_FILES for p in sorted(ROOT.glob(g))]
    srcs = _all(files)
    assert check_raw_time(srcs) == [], "\n".join(check_raw_time(srcs))
    # 예외는 (함수, 도우미) 한 쌍만 가린다 — 같은 함수에 직접 파싱을 더 심으면 다시 걸린다(함수 통째로 가리면 fill_opp_rank 안
    # 직접 파싱이 숨는다)
    planted_fill = {"rankcollect.py": srcs["rankcollect.py"].replace(
        "when = matchtime.parse(r[\"match_date\"])", "when = datetime.fromisoformat(r[\"match_date\"])")}
    assert planted_fill["rankcollect.py"] != srcs["rankcollect.py"], "심을 자리가 바뀌었다"
    assert any("fill_opp_rank()" in s for s in check_raw_time(planted_fill)), "예외가 함수 통째를 가린다"
    # 예외 표가 실제로 걸리는 자리만 — 고쳐진 자리를 표에 남기면 다시 생겨도 못 잡는다
    for k in RAW_TIME_ALLOW:
        rest = {kk: v for kk, v in RAW_TIME_ALLOW.items() if kk != k}
        assert any(f" {k[1]}()" in s for s in check_raw_time({k[0]: srcs.get(k[0], "")}, allow=rest)), \
            f"예외 표에 더는 안 걸리는 자리: {k}"


# ── 용어 설명은 한 곳(96 T2) ──
# glossary.TERMS 의 정의 문장이 다른 소스의 문자열에 다시 나오면 FAIL — 두 벌이면 한쪽만 고쳐져 화면마다 뜻이 갈린다.
# (1회차: "용어 이름이 든 말풍선" 꼴 규칙은 표본·FC·점수가 일반어라 오탐이고 dict 로 만든 말풍선을 못 봐서 이 꼴로)
GLOSSARY_SCAN_DIRS = (".", "server", "tools")


def check_glossary_dups(srcs: dict[str, str], terms: dict[str, tuple[str, str]]) -> list[str]:
    out = []
    for name, src in srcs.items():
        for ln, s in _ui_strings(src):
            for key, (_title, text) in terms.items():
                if text in s:
                    out.append(f"{name}:{ln} 용어 '{key}' 의 정의 문장을 다시 썼다 — glossary.tip('{key}') 로")
    return out


def test_result_paths_count_with_result_of_and_skip_blanks_108():
    srcs = _all([p for g in RESULT_FILES for p in sorted(ROOT.glob(g))])
    assert len(result_readers(srcs)) >= 50, f"뽑힌 함수가 {len(result_readers(srcs))}개 — 검사가 비었다(108 계획 표는 47 + 도우미 4)"
    bad = check_result_paths(srcs)
    assert bad == [], "\n".join(bad)
    # 위반을 심은 가짜 소스 넷 — 빈 검사 방지
    t = {"x.cnt": {"count"}, "x.cnt2": {"count"}, "x.avg": {"content"}}
    planted = {"x.py": (
        "def new_one(d, o):\n    me, opp = _me_opp(d, o)\n"                                    # 표 밖
        "def cnt(d, o):\n    me, opp = _me_opp(d, o)\n    return me['matchDetail']['matchResult']\n"   # 세는데 원문
        "def cnt2(d, o):\n    me, opp = _me_opp(d, o)\n    return _result_of(me)\n"           # 세는데 _result_of 만
        "def avg(d, o):\n    me, opp = _me_opp(d, o)\n    return result_of(me, opp)\n")}       # 평균인데 is_blank 없음
    planted["x.py"] = planted["x.py"].replace("['matchResult']", ".get(\"matchResult\")")
    got = check_result_paths(planted, t)
    assert len(got) == 4 and all(any(n in g for g in got) for n in ("new_one", "cnt:", "cnt2", "avg")), got
    ok = {"x.py": "def cnt(d, o):\n    me, opp = _me_opp(d, o)\n    return models.result_of(me, opp)\n"
                  "def avg(d, o):\n    me, opp = _me_opp(d, o)\n    if is_blank(me, opp):\n        return\n"}
    assert check_result_paths(ok, {"x.cnt": {"count"}, "x.avg": {"content"}}) == []
    # 지운 함수가 표에 남으면 FAIL — 남겨 두면 그 이름으로 다시 생겨도 검사 없이 통과한다
    assert any("gone" in g for g in check_result_paths(ok, {"x.cnt": {"count"}, "x.avg": {"content"}, "x.gone": {"asis"}}))


def test_glossary_definitions_live_in_one_place():
    sys.path.insert(0, str(ROOT))
    import glossary
    assert len(glossary.TERMS) >= 7 and all(glossary.HEADERS[k] in glossary.TERMS for k in glossary.HEADERS)
    one = next(iter(glossary.TERMS.values()))[1]
    planted = f'TIP = "{one}"\nOK = glossary.tip("xg")\nF = f"앞 {{x}} {one}"\n'
    assert len(check_glossary_dups({"x.py": planted}, glossary.TERMS)) == 2, "심은 중복(문자열·f-문자열)을 못 잡는다"
    srcs = {}
    for d in GLOSSARY_SCAN_DIRS:
        for p in sorted((ROOT / d).glob("*.py")):
            if p.name != "glossary.py":
                srcs[_rel(p)] = _src(p)
    assert "app_main.py" in srcs and "methods.py" in srcs, "훑는 파일 목록이 비었다"
    bad = check_glossary_dups(srcs, glossary.TERMS)
    assert not bad, "\n".join(bad)


# ── 기준 시각은 widgets.stamp·basis_text 로만(96 W1) ──
# 앱 쪽에서 ISO 글자를 직접 잘라 시각을 쓰면 출처(넥슨 기준 / 받은 시각) 머리말이 빠지고 꼴이 제각각이 된다.
BASIS_FILES = ("app_main.py", "dashboard.py", "widgets.py")
BASIS_ALLOW = {("widgets.py", "stamp"), ("widgets.py", "basis_text")}
_BASIS_BAD = re.compile(r"\[5:16\]|\[11:16\]|\[:16\]\.replace\(\s*[\"']T|(?<![\w])_at\(")


def check_basis_slices(srcs: dict[str, str], allow=BASIS_ALLOW) -> list[str]:
    out = []
    for name, src in srcs.items():
        lines = src.splitlines()
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):   # 주석은 지운다(설명 글에 패턴이 나와도 된다)
            if tok.type == tokenize.COMMENT:
                r, c = tok.start
                lines[r - 1] = lines[r - 1][:c]
        spans = [(n.lineno, n.end_lineno) for n in ast.walk(ast.parse(src))
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and (name, n.name) in allow]
        for i, line in enumerate(lines, 1):
            if _BASIS_BAD.search(line) and not any(a <= i <= b for a, b in spans):
                out.append(f"{name}:{i} 시각을 직접 잘랐다 — widgets.basis_text(출처, 시각) 또는 stamp(시각)")
    return out


def test_basis_times_go_through_one_function():
    planted = ('def f(st, c):\n    a = st["at"][5:16]\n    b = (x or "")[:16].replace("T", " ")\n'
               '    d = self._at(c)\n    e = f"{st[\'r\'][11:16]} 기준"\n'
               '    g = d.tip_at(c, 1)   # [5:16] 은 주석이라 안 센다\n'
               'def stamp(s):\n    return s[5:16]\n')
    got = check_basis_slices({"widgets.py": planted})
    assert len(got) == 4 and all(f":{n} " in "".join(got) for n in (2, 3, 4, 5)), got
    assert len(check_basis_slices({"widgets.py": planted}, allow=set())) == 5, "허용 함수 밖이면 잡아야 한다"
    srcs = {f: _src(ROOT / f) for f in BASIS_FILES}
    bad = check_basis_slices(srcs)
    assert not bad, "\n".join(bad)


# ── 화면 글 말투(docs/STYLE.md · 2026-11-08) ──
# 화면에 나가는 문자열만 본다 — 함수 설명(docstring)·홀로 선 문자열(주석 꼴)은 뺀다. 한글이 든 것만.
STYLE_FILES = ("app_main.py", "widgets.py", "dashboard.py", "analysis.py", "notice.py", "methods.py", "charts.py",
               "habits.py", "records.py", "stats.py", "models.py", "tray.py", "updatecheck.py", "cardcollect.py", "nexon_api.py",
               "config.py", "cardviews.py", "enhance.py", "trade_book.py", "squad_timeline.py", "teamcolor.py",
               "traitcollect.py", "rankmeta.py", "rankerpick.py", "ownerdist.py", "playerinfo.py", "ranker.py", "glossary.py", "teamcolor_calc.py",
               "squadcmp.py")
# 줄표(—)로 문장을 잇는 자리 — 파일마다 지금 개수가 상한(늘면 FAIL · 고쳐서 줄면 여기도 내린다).
# 137 안내 개정(12-08)에서 notice.py 37곳을 고쳐 모든 파일이 0 이다. 다시 예외를 둘 때만 여기 한 줄.
STYLE_DASH_MAX: dict[str, int] = {}
STYLE_BANNED = ("먹혔", "먹힌", "되어집", "되어져", "잊혀지")   # 어색하거나 이중 피동 — 국립국어원 기준
_STYLE_END = re.compile(r"([가-힣]?)([가-힣])다\.(?=\s|$|<|\"|\))")
_STYLE_DOT = re.compile(r"(니다|세요)\.?\s*·")
# 영문·숫자 표기(86 I3) — 한 화면에서 OVR 과 오버롤, %p 와 퍼센트포인트가 섞이지 않게. 화면 글만 본다(식별자는 _ui_strings 가 뺀다)
STYLE_NOTATION = (("오버롤", "OVR"), ("엘로", "ELO"), ("퍼센트", "%"), ("%포인트", "%p"))
_STYLE_CASE = re.compile(r"(?<![A-Za-z_.])(ovr|Ovr|elo|Elo|Fc)(?![A-Za-z_])")   # 대문자로만 쓴다
_STYLE_PCT_GAP = re.compile(r"\d \%")                                              # "50 %" → "50%"


def _ui_strings(src: str) -> list[tuple[int, str]]:
    tree = ast.parse(src)
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))   # docstring 도 여기에 든다(본문 첫 줄의 Expr)
    # f-문자열은 조각을 이어 한 문장으로 본다 — 조각마다 보면 f"{a} — {b}경기" 의 " — " 조각에 한글이 없어 빠졌다
    # (2026-11-08 줄표 0 이라던 app_main 에 남아 있었다). 자리표시는 '{}' 로 둔다.
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            for part in n.values:
                skip.add(id(part))
            text = "".join(p.value if isinstance(p, ast.Constant) and isinstance(p.value, str) else "{}" for p in n.values)
            if re.search("[가-힣]", text):
                out.append((n.lineno, text))
    out += [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip and re.search("[가-힣]", n.value)]
    return out


def style_haera(text: str) -> list[str]:
    """'~다.' 로 끝나는데 합쇼체('~ㅂ니다.')가 아닌 것 — 아니다·한다·쓴다·있다. '니' 앞 글자의 받침이 ㅂ 이면 합쇼체."""
    out = []
    for m in _STYLE_END.finditer(text):
        a, b = m.group(1), m.group(2)
        if b == "니" and a and (ord(a) - 0xAC00) % 28 == 17:
            continue
        out.append(m.group(0))
    return out


def check_style(srcs: dict[str, str]) -> tuple[list[str], dict[str, int]]:
    """→ (0 이어야 하는 위반 줄들, 파일별 줄표 개수)."""
    hard, dash = [], {}
    for name, src in srcs.items():
        n = 0
        for ln, s in _ui_strings(src):
            n += s.count("—")
            for bad in style_haera(s):
                hard.append(f"{name}:{ln} 해라체 끝맺음 '{bad}' — 화면 글은 '~합니다/~입니다'")
            for word in STYLE_BANNED:
                if word in s:
                    hard.append(f"{name}:{ln} 금지어 '{word}'")
            if _STYLE_DOT.search(s):
                hard.append(f"{name}:{ln} 문장 뒤 가운뎃점 — 문장을 끊는다")
            for word, want in STYLE_NOTATION:
                if word in s:
                    hard.append(f"{name}:{ln} 표기 '{word}' — '{want}' 로")
            for m in _STYLE_CASE.finditer(s):
                hard.append(f"{name}:{ln} 표기 '{m.group(1)}' — 대문자로({m.group(1).upper()})")
            if _STYLE_PCT_GAP.search(s):
                hard.append(f"{name}:{ln} 숫자와 % 사이를 띄웠다 — 붙여 쓴다")
        dash[name] = n
    return hard, dash


def test_ui_text_style():
    """화면 글 말투 — 해라체 끝맺음·금지어·문장 뒤 가운뎃점은 0 · 줄표는 파일별 상한(늘면 FAIL, 줄면 상한을 내린다)."""
    planted = ('def f():\n    """설명은 안 본다 — 아니다."""\n'
               '    a = "득점률이 아니다."\n    b = "1골 먹혔습니다."\n    c = "다시 시도합니다 · 3장"\n'
               '    d = "기록이 있습니다. 경기를 쓴다."\n    e = "괜찮습니다 — 이어서"\n    g = "정상입니다. 됩니다."\n'
               '    h = f"{a} — {b}경기"\n')
    hard, dash = check_style({"x.py": planted})
    # 아니다 · 먹혔 · 가운뎃점 · 쓴다 / 줄표 둘(설명 안 것은 안 셈 · f-문자열의 한글 없는 조각도 센다)
    assert len(hard) == 4 and dash == {"x.py": 2}, (hard, dash)
    # 86 I3 표기 — 넷 다 잡고, 대문자·식별자·URL 은 안 잡는다
    notation = ('def f(card):\n    a = "포지션별 오버롤"\n    b = f"ovr {card.ovr}점"\n    c = "승률 50 %입니다"\n'
                '    d = "3퍼센트포인트"\n    e = f"OVR {card.ovr} · ELO 점수"\n    g = "fconline.nexon.com 주소"\n')
    hard_n, _ = check_style({"n.py": notation})
    assert len(hard_n) == 4 and all(":2 " in h or ":3 " in h or ":4 " in h or ":5 " in h for h in hard_n), hard_n
    assert style_haera("기록이 있습니다. 됩니다. 입니다.") == [], "합쇼체를 해라체로 잘못 잡는다"
    srcs = {f: _src(ROOT / f) for f in STYLE_FILES}
    hard, dash = check_style(srcs)
    assert not hard, "\n".join(hard[:20])
    over = {f: (n, STYLE_DASH_MAX.get(f, 0)) for f, n in dash.items() if n > STYLE_DASH_MAX.get(f, 0)}
    assert not over, f"줄표(—)로 문장을 이었다 — 문장을 끊는다(docs/STYLE.md): {over}"
    loose = {f: (dash.get(f, 0), m) for f, m in STYLE_DASH_MAX.items() if dash.get(f, 0) < m}
    assert not loose, f"줄표를 줄였다 — STYLE_DASH_MAX 를 지금 개수로 내린다(다시 늘지 않게): {loose}"


def _public_text_mod():
    spec = importlib.util.spec_from_file_location("check_public_text", ROOT / "tools" / "check_public_text.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_public_text_style():
    """공개 글(README · CHANGELOG) 말투(2026-11-14) — tools/check_public_text.py 가 0 을 내는지.
    CHANGELOG 는 업데이트 뒤 앱 안 "바뀐 점" 창에도 그대로 뜬다. 검사기가 비어 있지 않은지 먼저 심은 위반으로 잰다."""
    mod = _public_text_mod()
    with contextlib.redirect_stdout(io.StringIO()):
        assert mod.selftest(), "검사기 자체 검사가 실패했다(심은 위반을 못 잡는다)"
    hard, dash = mod.check_text("기록이 있습니다. 경기를 쓴다.\n괜찮습니다 — 이어서\n")
    assert len(hard) == 1 and dash == 1, (hard, dash)
    out = io.StringIO()
    old = os.getcwd()
    try:
        os.chdir(ROOT)
        with contextlib.redirect_stdout(out):
            rc = mod.main([])
    finally:
        os.chdir(old)
    assert rc == 0, "공개 글 말투 위반(docs/STYLE.md):\n" + out.getvalue()[-3000:]
    assert out.getvalue().count("[OK]") == len(mod.DEFAULT_TARGETS), out.getvalue()


def test_watchdog_kills_hung_test():
    """테스트 감시(tests/watchdog.py)가 정말 끊는다 — 끝나지 않는 테스트를 1초 한도로 돌리면 종료 코드 3 · 이름 · 멈춘 줄.
    감시가 빠지면 이 자식이 30초 시간 초과로 걸려 빨개진다(2026-10-06 스모크가 18분 멈췄던 일의 장치)."""
    import subprocess
    code = ("import sys; sys.path.insert(0, r'%s'); import watchdog\n"
            "def spin_forever():\n    while True: pass\n"
            "with watchdog.limit('test_spin', 1):\n    spin_forever()\n") % (ROOT / "tests")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=30)
    assert r.returncode == 3, (r.returncode, r.stdout, r.stderr[-500:])
    assert "[멈춤] test_spin" in r.stdout, r.stdout
    assert "spin_forever" in r.stderr, "멈춘 자리(호출 스택)가 안 남았다"


# ── 109 J2 — 표시한 판 거르기 선언 표(core_api.FILTER_PLAN)와 화면의 직접 세는 줄 ──
# 선언 표: core_api 가 내보내는 분석 함수(클래스가 아닌 호출 가능한 이름)는 전부 갈래(F·S·MIX·PASS)와 거를 인자가 적혀 있어야 하고,
# 적힌 인자는 시그니처에 있어야 하며, WinDivision 행을 받는 F·MIX 함수는 그 인자를 표에 적어야 한다(S 가 낸 경기별 줄을 F 가 받는 길 · ⓑ).
def check_filter_plan(plan: dict, funcs: dict) -> list[str]:
    import inspect
    out = []
    for n in sorted(set(funcs) - set(plan)):
        out.append(f"{n}: core_api.FILTER_PLAN 에 갈래가 없다(F·S·MIX·PASS 중 하나를 적는다)")
    for n in sorted(set(plan) - set(funcs)):
        out.append(f"{n}: FILTER_PLAN 에만 있다(지운 함수가 남았다)")
    for n, (kind, args) in sorted(plan.items()):
        if n not in funcs:
            continue
        if kind not in ("F", "S", "MIX", "PASS"):
            out.append(f"{n}: 모르는 갈래 {kind!r}")
            continue
        params = inspect.signature(funcs[n]).parameters
        if kind in ("F", "MIX") and not args:
            out.append(f"{n}: {kind} 인데 인자 이름이 없다")
        if kind in ("S", "PASS") and args:
            out.append(f"{n}: {kind} 인데 인자를 적었다")
        for a in args:
            if a not in params:
                out.append(f"{n}: 적힌 인자 {a!r} 가 시그니처에 없다")
        if kind == "MIX" and "exclude" not in params:
            out.append(f"{n}: MIX 인데 exclude= 인자가 없다")
        if kind in ("F", "MIX"):
            for pn, p in params.items():
                if "WinDivision" in str(p.annotation) and pn not in args:
                    out.append(f"{n}: {pn} 는 WinDivision 행을 받는데 표에 안 적혔다 — 감싸개가 못 뺀다")
    return out


def test_filter_plan_covers_every_core_function_109():
    import inspect
    import core_api
    funcs = dict(vars(core_api.raw))
    exported = {n for n in core_api.__all__ if callable(getattr(core_api, n)) and not inspect.isclass(getattr(core_api, n))
                and n not in core_api.CONTROL_NAMES}
    assert set(funcs) == exported, sorted(set(funcs) ^ exported)     # raw 가 빠짐없이 원래 함수를 든다
    assert len(funcs) >= 200, f"{len(funcs)}개 — 검사가 비었다(11-14 기준 208)"
    assert check_filter_plan(core_api.FILTER_PLAN, funcs) == [], "\n".join(check_filter_plan(core_api.FILTER_PLAN, funcs))
    kinds = {k for k, _ in core_api.FILTER_PLAN.values()}
    assert kinds == {"F", "S", "MIX", "PASS"}, kinds
    # 위반을 심은 가짜 입력 — 못 잡으면 위 단언이 비어 있어도 통과한다
    def f(matches, rows: "list[WinDivision]", exclude=None): ...
    def g(matches): ...
    fs = {"f": f, "g": g}
    assert any("g" in x and "없다" in x for x in check_filter_plan({"f": ("F", ("matches", "rows"))}, fs))          # 표에 없는 함수
    assert any("gone" in x for x in check_filter_plan({"f": ("S", ()), "g": ("S", ()), "gone": ("S", ())}, fs))   # 지운 함수
    assert any("zzz" in x for x in check_filter_plan({"f": ("F", ("zzz",)), "g": ("S", ())}, fs))                 # 시그니처에 없는 인자
    assert any("rows" in x and "WinDivision" in x for x in check_filter_plan({"f": ("F", ("matches",)), "g": ("S", ())}, fs))
    assert any("인자 이름이 없다" in x for x in check_filter_plan({"f": ("F", ()), "g": ("S", ())}, fs))
    assert any("exclude" in x for x in check_filter_plan({"f": ("S", ()), "g": ("MIX", ("matches",))}, fs))
    assert check_filter_plan({"f": ("F", ("matches", "rows")), "g": ("F", ("matches",))}, fs) == []


# 화면 파일이 경기 결과를 직접 세는 꼴 — 감싸개가 못 보는 길이라 core 의 F 함수(wdl·error_count …)로만 센다(J2 ⓐ · M32).
RESULT_COUNT_FILES = ("app_main.py", "dashboard.py", "widgets.py")
_RESULT_COUNT = re.compile(
    r"""["'](?:승|무|패)["']\s+in\s+[\w.\[\]]*\.result\b"""            # "승" in m.result
    r"""|\bin\s+[a-z_]\w*\.result\b"""                                  # k in c.result
    r"""|\.result\s+(?:not\s+)?in\s*[(\[]"""                            # m.result not in ("승", …)
    r"""|\.result\s*[=!]=\s*["'](?:승|무|패)["']"""                      # m.result == "승"
    r"""|\.count\(\s*["'](?:승|무|패)["']\s*\)"""                        # res.count("승")
    r"""|\[\s*\w+\.result\s+for\b"""                                    # [m.result for m in …]
    r"""|\(\s*\w+\.result\s*,\s*f["']""")                               # (m.result, f"…") 결과 점 그래프 재료
# 색·글자만 고르는 줄이거나 이미 F 함수가 거른 목록을 그리는 줄 — (파일, 줄 일부) → 이유. 세는 줄은 여기 넣지 않는다.
RESULT_COUNT_ALLOW = {
    ("app_main.py", 'tag = Tag(m.result, "good" if'): "태그 색·글자만 고른다(세지 않는다)",
    ("app_main.py", 'row.addWidget(Tag(x.result, "good" if'): "태그 색·글자만 고른다(세지 않는다)",
    ("app_main.py", "if k in c.result), None)"): "경기 카드 한 장의 종류를 고른다(콤보 거르기 기준 · 세지 않는다)",
    ("app_main.py", "self.analysis_dots.set_data([(m.result, f"): "결과 점 — core.recent_games(F)가 이미 표시한 판을 뺀 목록을 그린다",
    ("dashboard.py", "self.dots.set_data([(m.result, f"): "결과 점 — core.recent_games(F)가 이미 표시한 판을 뺀 목록을 그린다",
    ("widgets.py", 'return "win" if "승" in self.result else'): "경기 카드 한 장의 색 종류(세지 않는다)",
}


def check_result_counts(srcs: dict[str, str], allow=RESULT_COUNT_ALLOW) -> list[str]:
    out = []
    for name, src in srcs.items():
        lines = src.splitlines()
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):   # 주석은 지운다(설명 글에 꼴이 나와도 된다)
            if tok.type == tokenize.COMMENT:
                r, c = tok.start
                lines[r - 1] = lines[r - 1][:c]
        for i, line in enumerate(lines, 1):
            if _RESULT_COUNT.search(line) and not any(f == name and frag in line for (f, frag) in allow):
                out.append(f"{name}:{i} 결과를 직접 센다 — core.wdl·error_count·decided_shots·recent_games(F)로 옮긴다: {line.strip()[:90]}")
    return out


def test_screens_do_not_count_results_themselves_109():
    srcs = _all([ROOT / f for f in RESULT_COUNT_FILES])
    bad = check_result_counts(srcs)
    assert bad == [], "\n".join(bad)
    # 예외 표가 낡지 않았다 — 줄 일부가 지금도 그 파일에 있어야(지운 줄이 표에 남으면 그 자리가 다시 생겨도 검사 없이 통과한다)
    for (f, frag), why in RESULT_COUNT_ALLOW.items():
        assert why and frag in srcs[f], f"{f}: 예외 표의 줄 {frag!r} 이 없다"
    # 위반을 심은 가짜 소스 — 빈 검사 방지
    planted = {"x.py": (
        'w = sum(1 for m in picked if "승" in m.result)\n'
        'e = sum(1 for m in r if m.result not in ("승", "무", "패"))\n'
        's = sum(m.shoot_total for m in r if m.result in ("승", "무", "패"))\n'
        'res = [m.result for m in ms]\n'
        'n = res.count("승")\n'
        'ok = m.result == "승"\n'
        'k = next(k for k in KINDS if k in c.result)\n'
        'dots.set_data([(m.result, f"{m.opponent}") for m in recent])\n')}
    got = check_result_counts(planted, {})
    assert len(got) == 8, got
    fine = {"x.py": ('v = fut.result()\nhit = s.result == core.SHOT_GOAL\nz = [s for s in shots if s.result in shown]\n'
                     'c = colors.get(s.result, 0)\n# 승 in m.result 는 주석이다\n')}
    assert check_result_counts(fine, {}) == [], check_result_counts(fine, {})


import watchdog  # noqa: E402 — 테스트 하나마다 시간 한도(멈추면 실패 + 호출 스택)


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
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[ERR]  {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    os.chdir(ROOT)
    raise SystemExit(main())
