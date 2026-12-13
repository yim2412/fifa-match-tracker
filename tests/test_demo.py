"""둘러보기(96 O2) — 데모 프로세스를 흉내 내 잰다. `python tests/test_demo.py` 로 실행(네트워크 없음).

config.DEMO 는 import 때 정해지므로 이 파일은 **처음부터 데모 프로세스**다: 실제 키·스위치를 env 에 넣은 채로
`demo.prepare(--demo)` → config import. 잰 것:
- 실제 키·스위치를 물려받지 않는다(env 에 있고 .env 에도 있어도)
- 창을 띄우고 검색·토글·연결 점검을 눌러도 HTTP 요청 0 · .env 가 안 생긴다
- [키 넣고 시작] 의 env = 데모 전 원래 env · [키 없이 둘러보기] 의 env 에 키·스위치가 없다
- 데모 폴더 쓸기(잠금 · 60초 · 접두어) · 뮤텍스 이름 · 키 창 결과값
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("FIFA_FILTER_TRACE", "1")   # 109 J2 — core_api 가 모든 분석 함수를 감싸 불린 이름을 모은다(끝 테스트가 표와 대조)
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import watchdog  # noqa: E402

# 실제 사용자 PC 처럼 — 키·스위치가 env 에 올라와 있다(config.load_dotenv 가 .env 를 os.environ 에 올린 상태)
REAL = {"NEXON_API_KEY": "live_realkey_should_not_leak", "FIFA_WEB_DATA": "1", "FIFA_RANK_COLLECT": "1",
        "FIFA_OWNER_DIST": "2026-11-01T00:00:00", "FIFA_SQUAD_CMP": "2026-11-01T00:00:00", "FIFA_CARD_BACKFILL": "2026-11-01T00:00:00",
        "FIFA_SERVER_URL": "http://127.0.0.1:9", "FIFA_NOTICE": "3", "FIFA_UPDATE_CHECK": "1"}
os.environ.update(REAL)
os.environ.pop("FIFA_DATA_DIR", None)
os.environ.pop("FIFA_DEMO", None)
SCRATCH = Path(tempfile.mkdtemp())
ORIGINAL_ENV = dict(os.environ)

import demo  # noqa: E402

SESSION = demo.prepare(["app_main.py", "--demo"], tmp=SCRATCH)

import requests  # noqa: E402
import requests.adapters  # noqa: E402

SENT: list[str] = []
_real_send = requests.adapters.HTTPAdapter.send


def _record_send(self, request, *a, **k):
    SENT.append(request.url)
    raise requests.ConnectionError("테스트 — 네트워크 없음")


requests.adapters.HTTPAdapter.send = _record_send   # 실제로 나가는 HTTP 는 전부 여기를 지난다(세션·requests.get 둘 다)

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)

import config  # noqa: E402
import app_main  # noqa: E402
import demodata  # noqa: E402
import images  # noqa: E402
import models  # noqa: E402
import tray  # noqa: E402

config.SINGLE_INSTANCE = False


def _pump(until, limit_s: float = 30.0) -> bool:
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        _app.processEvents()
        if until():
            return True
        time.sleep(0.02)
    return False


def test_prepare_sets_demo_folder_and_flag():
    assert SESSION is not None and config.DEMO
    assert config.DATA_DIR == SESSION.folder and SESSION.folder.parent == SCRATCH
    assert SESSION.folder.name.startswith(demo.DIR_PREFIX)
    assert demo.DEMO_FLAG == config.DEMO_VAR
    assert demo.prepare(["app_main.py"]) is None, "--demo 가 없으면 아무것도 안 한다"
    assert demo.session() is SESSION


def test_config_ignores_real_keys_and_switches():
    # 대조 — 키·스위치는 env 에 그대로 있다(막지 않았으면 config 가 읽었을 값)
    for k, v in REAL.items():
        assert os.environ.get(k) == v
    assert config.API_KEY == "" and config.SERVER_URL == ""
    assert not config.WEB_DATA and not config.RANK_COLLECT and not config.UPDATE_CHECK
    assert config.OWNER_DIST_ON == "" and config.CARD_BACKFILL_ON == "" and config.SQUAD_CMP_ON == ""
    assert config.NOTICE_ACCEPTED == config.NOTICE_VERSION and not config.notice_needed()
    assert config.MIGRATED == []
    # 디스크의 .env 도 안 읽는다(다른 실행본이 켰다고 쓴 것처럼)
    config.ENV_PATH.write_text("FIFA_WEB_DATA=1\nFIFA_RANK_COLLECT=1\nFIFA_NOTICE=14\n", encoding="utf-8")
    try:
        assert config.read_env_switches() == (False, False)
        assert config.read_owner_dist() is None and config.read_card_backfill() is None and config.read_squad_cmp() is None
        assert not config.read_person_allowed() and not config.predict_check_allowed()
    finally:
        config.ENV_PATH.unlink()


def test_switches_cannot_be_saved_or_flipped():
    for call in (lambda: config.set_web_data(True), lambda: config.set_rank_collect(True),
                 lambda: config.set_owner_dist(True), lambda: config.set_card_backfill(True), lambda: config.set_squad_cmp(True),
                 lambda: config.save_api_key("live_x"), lambda: config.accept_notice(True)):
        try:
            call()
        except OSError:
            pass
        else:
            raise AssertionError("데모에서 저장이 통과했다")
    assert not config.WEB_DATA and not config.RANK_COLLECT and config.API_KEY == ""
    assert not config.OWNER_DIST_ON and not config.CARD_BACKFILL_ON and not config.SQUAD_CMP_ON
    assert not config.ENV_PATH.exists()


def test_generate_is_deterministic_and_parses():
    from datetime import date
    a = demodata.generate(today=date(2026, 11, 10))
    b = demodata.generate(today=date(2026, 11, 10))
    assert json.dumps(list(a.details.values())) == json.dumps(list(b.details.values()))
    assert len(a.ids) == config.DEMO_MATCHES
    ms = [models.parse_match(d, demodata.OUID) for d in a.details.values()]
    assert all(m is not None for m in ms)
    res = {m.result for m in ms}
    assert res == {"승", "무", "패"}, res
    assert all(m.my_goals == sum(1 for s in d["matchInfo"][0]["shootDetail"] if s["result"] == 3)
               for m, d in zip(ms, a.details.values()))
    # 선수 이름은 지어낸 것 — 시즌 번호가 넥슨에 없는 950~
    assert all(r["id"] // 1_000_000 in demodata.CARD_SEASONS for r in a.meta["spid"])


def test_images_never_fetch():
    out = SCRATCH / "img"
    assert images.fetch(951900001, out) is None
    assert images.fetch_icon("https://example.invalid/a.png", out, "season") is None
    assert not out.exists() and not SENT


def _window():
    shell = tray.AppShell(_app, open_window=lambda: None)
    win = app_main._open_window(shell)
    assert win is not None
    return shell, win


_SHELL_WIN: list = []


def test_window_opens_demo_account_without_requests():
    # 대조 — 이 기록기는 실제 요청을 잡는다(빈 검사가 아니다)
    try:
        requests.get("http://127.0.0.1:9/")
    except requests.ConnectionError:
        pass
    assert len(SENT) == 1
    SENT.clear()
    shell, win = _window()
    _SHELL_WIN[:] = [shell, win]
    assert _pump(lambda: len(win._matches_all) == config.DEMO_MATCHES and not (win._loader and win._loader.isRunning())), \
        f"데모 계정이 안 열렸다: {len(win._matches_all)}"
    assert win._nick == demodata.NICK
    # 108 B — 화면은 경기의 시즌 번호로 묶는다. 둘러보기는 시즌표 경계 앞뒤로 번호를 갈라 지금처럼 두 시즌(2회차 M2)
    texts = [win.cb_season.itemText(i) for i in range(1, win.cb_season.count())]
    heads = [t.split(" · ")[0] for t in texts]
    assert len(heads) == 2 and heads[0] == "현재 시즌 (진행 중)" and heads[1].endswith(" 시즌 1"), texts
    assert "저장된 경기" not in texts[1], "시즌표 줄과 짝을 못 지었다"
    assert win.btn_demo_start.isVisible()
    assert not shell.should_hide(), "트레이가 없으니 X 는 끝내기"
    assert SENT == [], SENT


def test_143_pictures_draw_from_demo_data():
    """143 — 둘러보기 자료로 새 그림이 그려진다(득실 막대 · 주별 카드 · 상위 3명 · 전후 카드) · 분포 대비는 빈 상태 글만(분포가 없다)."""
    shell, win = _SHELL_WIN
    win._render_dashboard()
    d = win.dashboard
    assert d.form_bars._items and len(d.form_bars._items) == len(d.dots._items), (len(d.form_bars._items), len(d.dots._items))
    win._render_players(win._slice()[1])
    assert win.player_tops["평점"], "둘러보기 자료로 평점 상위 카드가 비었다"
    win._render_review()
    assert win.review_weeks.cells and not win.gb_review_weeks.isHidden(), "둘러보기 자료로 주별 카드가 비었다"
    assert any(c.band is not None for c in win.review_weeks.cells)
    win._render_arrivals()
    rep = win.arrival_report
    assert win.arrival_card.isHidden() == (not rep.arrivals), (len(rep.arrivals), win.arrival_card.isHidden())
    win._render_distcmp()
    assert win.tbl_distcmp.rowCount() == 0 and win.lb_distcmp_summary.text(), "분포가 없는데 칸 막대 표가 찼다"
    assert SENT == [], SENT


def test_search_toggles_and_check_make_no_requests():
    shell, win = _SHELL_WIN
    win._api_search(demodata.NICK)
    assert _pump(lambda: not (win._loader and win._loader.isRunning()))
    warned = []
    real_warn = app_main.QMessageBox.warning
    app_main.QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[-1]))   # offscreen 에선 모달이 안 닫힌다
    try:
        win._api_search("다른구단주")    # 없는 계정 — 가짜 API 가 "찾지 못함" 으로
        assert _pump(lambda: not (win._loader and win._loader.isRunning()) and warned)
    finally:
        app_main.QMessageBox.warning = real_warn
    assert "지어낸 구단주" in warned[0], warned
    dlg = app_main.AboutDialog(win)
    for chk in (dlg.chk_web, dlg.chk_rank, dlg.chk_owner, dlg.chk_card):
        assert not chk.isVisibleTo(dlg), "켜는 길은 숨긴다"
        chk.setEnabled(True)
        chk.setChecked(True)          # 숨겨도 눌렸다고 치고 — 저장이 막혀 전역이 안 바뀐다
    assert not dlg.btn_check.isEnabled()
    dlg._on_check_start()
    assert isinstance(win.start_connection_check(demodata.NICK), str)
    _pump(lambda: False, 1.5)          # 혹시 띄운 로더가 있으면 돌 시간
    assert not config.WEB_DATA and not config.RANK_COLLECT and not config.OWNER_DIST_ON and not config.CARD_BACKFILL_ON
    assert not config.ENV_PATH.exists(), "데모 폴더에 .env 가 생겼다"
    assert SENT == [], SENT
    dlg.deleteLater()


def test_specup_demo_cells_stand():
    """121 ③ — 둘러보기 자료만으로 [스펙업 순서] 칸이 선다(요청 0 · 이름이 같은 팀컬러를 엠블럼으로 가른다). 자료를 빼면 사유 글이 뜬다."""
    shell, win = _SHELL_WIN
    win._specup_visible = lambda: True
    keep_view = win._current_view
    win._current_view = lambda: ("랭커 픽", "스펙업 순서")
    try:
        win._specup_reset()
        assert _pump(lambda: win._specup_data is not None), "재료를 못 읽었다"
        data = win._specup_data
        assert data.reason == "" and data.nickname == demodata.NICK and data.color_id == demodata.COLOR_ID, (data.reason, data.color_id)
        conn = app_main.store.open_db(config.DB_PATH)
        try:
            same = [m for m in app_main.store.load_teamcolor_meta(conn)[0] if m["name"] == demodata.COLOR]
        finally:
            conn.close()
        assert len(same) == 2, "이름이 같은 짝이 없으면 엠블럼으로 가르는 길을 안 지난다"
        assert data.rankers == demodata.SPECUP_RANKERS >= config.RECOMMEND_MIN_RANKERS
        cells = [c for c in win.specup_grid.rows() if c.order]
        assert len(cells) >= 11 and all(not c.name.isdigit() for c in cells), "지어낸 이름이 없는 카드가 있다"
        assert win.lb_specup_note.text() == app_main.notice.SPECUP_TEXTS["web_off"], win.lb_specup_note.text()
        assert "후보 랭커 12명" in win.lb_specup_base.text()
    finally:
        del win._specup_visible
        win.__dict__.pop("_current_view", None)
        assert win._current_view == keep_view
        win._specup_data = None
    # 자료가 있어서 선 것인지 — 랭커 자료 없이 넣으면 사유가 남는다
    import sqlite3
    import specup
    with tempfile.TemporaryDirectory() as tmp:
        bare = demodata.generate()
        bare.specup = None
        demodata.install(bare, Path(tmp) / "fifa.db", Path(tmp) / "c")
        conn = sqlite3.connect(Path(tmp) / "fifa.db")
        conn.row_factory = sqlite3.Row
        try:
            assert specup.load(conn, None).reason == specup.NO_ME
        finally:
            conn.close()
        assert not (Path(tmp) / config.RANK_DB_PATH.name).exists()
    assert SENT == [], SENT


def test_specup_tab_makes_no_requests():
    """121 ② — 둘러보기에서 [스펙업 순서] 가 보여도 재료만 읽고(저장된 것) 요청은 0. 관문을 억지로 열어도 웹 스위치가 막는다."""
    shell, win = _SHELL_WIN
    import specup
    win._specup_visible = lambda: True
    keep = config.specup_allowed
    try:
        win._specup_reset()
        assert _pump(lambda: win._specup_data is not None), "재료를 못 읽었다(아래가 빈 검사)"
        assert win._specup_fetch is None and not config.specup_allowed()
        win._specup_data = specup.Inputs(lineup=(specup.Slot(0, 951900001, 8),))
        win.start_visible_api_loader()
        assert win._specup_fetch is None
        config.specup_allowed = lambda: True
        win.start_visible_api_loader()
        ld = win._specup_fetch
        assert ld is not None, "관문을 열었는데 안 떴다(위가 빈 검사)"
        assert _pump(lambda: not ld.isRunning() and win._specup_result is not None)
        assert win._specup_result.requests == 0
    finally:
        del win._specup_visible
        config.specup_allowed = keep
        win._specup_data = None
    assert SENT == [], SENT


def test_tactic_buttons_off_and_no_requests():
    """110 ④ E7 — 둘러보기는 홈페이지 데이터가 꺼져 있어 저장 전술 단추가 까닭과 함께 꺼지고, 억지로 열어도 요청 0."""
    import tactics
    shell, win = _SHELL_WIN
    assert not config.tactic_allowed() and config.tactic_block() == "off_web"
    win._sim_pick, win._compare_tactic = (1, "가"), ("ok", "가")
    try:
        win._refresh_tactic_buttons()
        for btn in (win.btn_sim_tactic, win.btn_compare_tactic):
            assert not btn.isEnabled() and "홈페이지 데이터" in btn.toolTip(), btn.toolTip()
        win._open_tactic("가", sn=1)
        win._tactic_target = tactics.Target(1, "가", "o", ({},))
        assert win._start_tactic() is False and win._tactic_workers == [] and "홈페이지 데이터" in win._tactic_dialog.lb_state.text()
        keep = config.tactic_block
        config.tactic_block = lambda: ""      # 관문을 억지로 열어도 웹 스위치가 막는다
        try:
            assert win._start_tactic() is True, "관문을 열었는데 안 떴다(위가 빈 검사)"
            assert _pump(lambda: not win._tactic_running())
        finally:
            config.tactic_block = keep
    finally:
        win._tactic_drop()
        win._sim_pick = win._compare_tactic = None
    assert SENT == [], SENT


def test_restart_uses_original_env():
    shell, win = _SHELL_WIN
    got = []
    real_spawn, real_quit = demo.spawn, shell.quit_app
    demo.spawn = lambda cmd, env: got.append((cmd, env))
    shell.quit_app = lambda fast=False: got.append("quit")
    try:
        win.start_real_app()
    finally:
        demo.spawn, shell.quit_app = real_spawn, real_quit
    (cmd, env), quit_ = got
    assert demo.DEMO_ARG not in cmd and quit_ == "quit"
    # 데모가 넣은 두 이름만 원래대로(PySide6 import 가 PATH 를 바꾼 것은 데모 밖) — 원래 없던 이름이라 빠져야 한다
    assert os.environ.get("FIFA_DATA_DIR") and os.environ.get("FIFA_DEMO") == "1"
    want = {k: v for k, v in os.environ.items() if k not in ("FIFA_DATA_DIR", "FIFA_DEMO")}
    assert env == want, set(env.items()) ^ set(want.items())
    assert all(env.get(k) == ORIGINAL_ENV[k] for k in REAL)


def test_restart_env_with_and_without_data_dir():
    for before in ({"FIFA_DATA_DIR": "X:/mine", "FIFA_UPDATE_CHECK": "0", "A": "1"}, {"A": "1"}):
        env = dict(before)
        sess = demo.prepare(["x", "--demo"], environ=env, tmp=SCRATCH / "case", pid=1, now=time.time())
        try:
            assert env["FIFA_DEMO"] == "1" and env["FIFA_DATA_DIR"] == str(sess.folder)
            assert demo.restart_env(sess, env) == before
        finally:
            demo.cleanup(sess)
    demo._session = SESSION


def test_launch_demo_strips_keys_and_adds_nothing():
    got = []
    real = demo.spawn
    demo.spawn = lambda cmd, env: got.append((cmd, env))
    try:
        app_main.launch_demo()
    finally:
        demo.spawn = real
    (cmd, env), = got
    assert cmd[-1] == demo.DEMO_ARG
    strip = {v for k, v in vars(config).items() if k.endswith("_VAR") and isinstance(v, str)}
    assert {"NEXON_API_KEY", "FIFA_WEB_DATA", "FIFA_SERVER_URL", "FIFA_NOTICE"} <= strip
    assert not (strip & set(env)), strip & set(env)
    assert "FIFA_DATA_DIR" not in env
    assert all(os.environ.get(k) == v for k, v in env.items()), "부모가 무언가를 넣었다"


def test_key_dialog_results_and_open_window_branch():
    dlg = app_main.ApiKeyDialog(allow_demo=True)
    dlg.btn_demo.click()
    assert dlg.result() == app_main.ApiKeyDialog.DEMO_RESULT != QDialog.DialogCode.Accepted
    assert app_main.ApiKeyDialog().btn_demo is None, "키 거절로 다시 뜬 창엔 둘러보기가 없다"
    # 보통 실행의 키 창 길 — config.DEMO 를 잠깐 끄고 잰다
    calls = []
    saved = (config.DEMO, app_main.ApiKeyDialog.exec, app_main.launch_demo)
    config.DEMO = False
    app_main.launch_demo = lambda: calls.append("demo")
    shell = tray.AppShell(_app, open_window=lambda: None)
    shell.quit_app = lambda fast=False: calls.append("quit")
    try:
        for rc, want in ((app_main.ApiKeyDialog.DEMO_RESULT, ["demo", "quit"]), (0, [])):
            calls.clear()
            app_main.ApiKeyDialog.exec = lambda self, rc=rc: rc
            assert app_main._open_window(shell) is None
            assert calls == want, (rc, calls)
    finally:
        config.DEMO, app_main.ApiKeyDialog.exec, app_main.launch_demo = saved


def test_instance_names_and_quit_tells_both():
    assert tray.instance_name().endswith(tray.DEMO_SUFFIX)
    assert not tray.instance_name(demo=False).endswith(tray.DEMO_SUFFIX)
    assert tray.instance_name(demo=True) == tray.instance_name(demo=False) + tray.DEMO_SUFFIX
    asked = []
    real = tray.request_quit
    tray.request_quit = lambda name, *a, **k: asked.append(name) or "none"
    try:
        assert app_main.main(["app", tray.QUIT_ARG]) == 0
    finally:
        tray.request_quit = real
    assert asked == [tray.instance_name(demo=False), tray.instance_name(demo=True)]


def test_sweep_keeps_live_and_fresh_folders():
    tmp = SCRATCH / "sweep"
    tmp.mkdir()
    now = time.time()
    live = tmp / f"{demo.DIR_PREFIX}11-{int(now) - 999}"
    live.mkdir()
    lock = open(live / demo.LOCK_NAME, "w", encoding="utf-8")    # 살아 있는 데모가 쥔 잠금
    (live / "fifa.db").write_text("x", encoding="utf-8")         # 잠기지 않은 파일 — 잠금 unlink 를 먼저 안 하면 지워진다
    dead = tmp / f"{demo.DIR_PREFIX}12-{int(now) - 999}"
    dead.mkdir()
    (dead / demo.LOCK_NAME).write_text("12", encoding="utf-8")
    fresh = tmp / f"{demo.DIR_PREFIX}13-{int(now) - 5}"            # 잠금을 열기 직전
    fresh.mkdir()
    stale = tmp / f"{demo.DIR_PREFIX}14-{int(now) - 999}"          # 잠금 없이 오래됨(만들다 죽음)
    stale.mkdir()
    other = tmp / "피파전적관리-다른것"
    other.mkdir()
    as_file = tmp / f"{demo.DIR_PREFIX}15-{int(now) - 999}"         # 이름은 같은 꼴인데 폴더가 아니다
    as_file.write_text("x", encoding="utf-8")
    try:
        gone = demo.sweep(tmp, now)
    finally:
        lock.close()
    assert set(gone) == {dead, stale}, gone
    assert (live / "fifa.db").exists() and fresh.exists() and other.exists() and as_file.is_file()


def test_sweep_reads_names_before_disk_111():
    """111 — %TEMP% 는 수만 개라 접두어가 다른 항목에 is_dir(디스크 조회)을 하면 켤 때마다 초 단위가 든다(이 PC 5만 3천 개 · 3.1초).
    가짜 scandir 로 잰다: 접두어가 다른 항목은 is_dir 을 안 부르고, 목록은 scandir 에서 온다(가짜에만 있는 폴더를 찾는다)."""
    asked = []

    class _E:
        def __init__(self, name):
            self.name, self.path = name, str(SCRATCH / "nowhere" / name)

        def is_dir(self):
            asked.append(self.name)
            return True

    class _It(list):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    names = [f"other-{i}" for i in range(50)] + [f"{demo.DIR_PREFIX}21-1"]
    real = demo.os.scandir
    demo.os.scandir = lambda p: _It(_E(n) for n in names)
    seen = []
    real_created = demo._created_at
    demo._created_at = lambda f: seen.append(f.name) or None      # 지우기 전에 멈춘다(None = 만든 시각 모름 → 건너뜀)
    try:
        demo.sweep(SCRATCH / "nowhere", time.time())
    finally:
        demo.os.scandir, demo._created_at = real, real_created
    assert asked == [f"{demo.DIR_PREFIX}21-1"], \
        f"is_dir 은 접두어가 맞는 항목에만 한 번씩이어야 한다(scandir 를 안 쓰면 0번 · 이름을 나중에 보면 51번): {len(asked)}번"
    assert seen == [f"{demo.DIR_PREFIX}21-1"], seen


def test_demo_times_form_sessions_and_keep_results():
    """97 — 경기 시각이 균등 무작위면 세션이 안 선다(30분 안에 두 판이 거의 없다). 하루 몇 번 몰아서 한 꼴이어야 하고,
    시각만 바뀌어야 한다(결과·점수·상대는 그대로 — 다른 화면의 숫자가 안 흔들리게)."""
    from datetime import date, datetime, time as dtime, timedelta
    import sessions
    today = date(2026, 11, 10)
    data = demodata.generate(today=today)
    ms = [models.parse_match(d, demodata.OUID) for d in data.details.values()]
    ss = sessions.split_sessions(ms)
    sizes = sorted(len(s.matches) for s in ss)
    # 세션이 선다: 판 수가 2 이상인 세션이 대부분이고 가장 긴 세션이 몇 판이다(균등 무작위면 거의 전부 1판이었다)
    assert sum(1 for z in sizes if z >= 3) >= len(ss) * 0.7 and sizes[-1] >= 5, sizes
    assert len(ss) < config.DEMO_MATCHES / 3, f"세션이 너무 잘게 갈렸다: {len(ss)}"
    # 쉼이 보인다: 같은 날 두 번 하는 날과 하루 쉬는 날이 모두 있다
    days = [s.start.date() for s in ss]
    assert len(days) > len(set(days)), "하루에 한 세션뿐이다"
    assert len(set(days)) < config.DEMO_DAYS, "쉬는 날이 없다"
    # 한 세션 안 간격은 끊김 문턱 안 · 세션은 자정을 안 넘는다
    for s in ss:
        gaps = [(b.match_date - a.match_date).total_seconds() / 60 for a, b in zip(s.matches, s.matches[1:])]
        assert all(g <= config.SESSION_GAP_MIN for g in gaps), gaps
        assert s.start.date() == s.end.date()
    # 범위: 오늘 0시 앞 · 시작 DEMO_DAYS 일 안
    first = min(m.match_date for m in ms)
    last = max(m.match_date for m in ms)
    assert last < datetime.combine(today, dtime(0)) and first >= datetime.combine(today - timedelta(days=config.DEMO_DAYS), dtime(0))
    # 결과·득점은 시각과 무관하게 같은 순서 — 시각 추첨만 바뀌었다(옛 균등 추첨이 쓰던 난수를 건너뛴다)
    results = "".join(m.result for m in ms)   # 시각 추첨을 바꾸기 전 판(2026-11-10 기준)에서 잰 값 — 시각만 바뀌었다는 증거
    assert (results.count("승"), results.count("무"), results.count("패"), results[:12]) == (134, 53, 113, "패패승패승승승패패승패승"), results[:12]
    assert len(data.details) == config.DEMO_MATCHES


def test_zz_every_core_function_the_demo_called_is_in_filter_plan_109():
    """109 J2 ⓑ — 둘러보기 화면을 띄우고 검색·토글을 누르며 부른 분석 함수는 전부 선언 표에 있어야 한다(맨 끝에 돈다)."""
    import core_api
    called = core_api.called_names()
    assert core_api._CALLED is not None, "FIFA_FILTER_TRACE 가 안 켜졌다 — 기록기가 꺼진 채로는 이 검사가 비어 있다"
    unknown = sorted(called - set(core_api.FILTER_PLAN))
    assert not unknown, f"FILTER_PLAN 에 없는 분석 함수가 불렸다: {unknown}"
    print(f"       둘러보기가 부른 분석 함수 {len(called)}개")
    assert len(called) >= 10, f"불린 이름이 너무 적다({sorted(called)}) — 기록기가 일부만 보고 있다"


def test_demo_never_touches_credential_manager_109():
    """둘러보기는 자격 증명 관리자를 읽지도 쓰지도 지우지도 않는다(J8) — FIFA_NO_CRED 가 없어도(둘러보기 판정만으로).
    env 에 진짜 키가 올라와 있고(REAL) 이 프로세스는 DEMO 다. 막지 않았으면 둘러보기가 진짜 키를 읽어 화면에 쓴다."""
    calls = []
    keep = (config._cred_read, config._cred_write, config._cred_delete)
    config._cred_read = lambda *a, **k: calls.append("read") or "live_real"
    config._cred_write = lambda *a, **k: calls.append("write") or True
    config._cred_delete = lambda *a, **k: calls.append("delete") or True
    no_cred = os.environ.pop("FIFA_NO_CRED", None)
    try:
        assert config.DEMO and not config.cred_allowed()
        assert config._resolve_key() == ("", "none")           # _read_env_disk 가 None 이어도 fail 이 아니다(M71)
        assert config.KEY_STATE != "fail" and config.migrate_key_to_cred() == "skip"
        for call in (lambda: config.save_api_key("live_x"), lambda: config.save_api_key("")):
            try:
                call()
                raise AssertionError("둘러보기에서 키가 저장됐다")
            except OSError:
                pass
        assert config.API_KEY == ""
        assert calls == [], calls
    finally:
        config._cred_read, config._cred_write, config._cred_delete = keep
        if no_cred is not None:
            os.environ["FIFA_NO_CRED"] = no_cred


def main() -> int:
    tests = [v for k, v in globals().items() if k.startswith("test_")]   # 적힌 순서 — 창 테스트가 뒤 테스트의 창을 만든다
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
    for sw in _SHELL_WIN[1:]:
        sw._quitting = True
        sw.shutdown(fast=True)
    demo.cleanup(SESSION)
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
