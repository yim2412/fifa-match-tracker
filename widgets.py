"""화면 부품 — 랭커 카드 · 요약 카드 · 막대 그래프 행.

app_main 이 UI 흐름에 집중하도록 그리기 부품은 여기로 뺐다.


규칙·함정 (CLAUDE.md 파일 표에서 옮김 — 2026-10-07):
화면 부품 — 랭커 카드, 표(`FitTableWidget`), 축구장 v2(`PitchWidget` — 2.1.1: `PitchCard` 줄 목록을 받아 줄마다 폭을 사람 수로 나눈다 ·
칩은 QPainter 로 크기에 맞춰 그리고 작아지면 얼굴 → 시세 줄 순으로 뺀다 · 위 띠 = 스쿼드 가치·급여 + 자동 읽기가 막힌 이유와 [안내 보기].
OVR·시세는 화면이 `set_card` 로 — 위젯은 계산 안 한다) ·
접는 구획(`Collapsible`), 좁으면 접히는 바(`WrapBar`)·페이지 안 탭(`PageTabs` — 숨기기/보이기라 숨은 탭이 최소 폭을 안 넓힌다 ·
탭줄은 `Card.add_to_title_row` 로 제목 옆)·세로 스크롤 틀(`VScrollArea`)·줄어드는 라벨(`FitLabel`) 등

공통 표현 부품(3.1.1 · 64단계): 승·무·패 세 칸 막대 `WdlBar`(승률 글·표본을 옆에 붙인 줄은 `wdl_rate_bar`) ·
평균 대비 `delta_text`(▲▼ + 색 — 색만으로 말하지 않는다)·표 칸은 `delta_item` · 숫자 카드 `StatCard`(라벨 → 숫자 → 보조 → 변화) ·
태그 `Tag`/`tag_qss`(그 색 글자 + 10% 바탕 — 켜진 결과 필터도 이 꼴). 새 글자/바탕 짝은 test_ui_smoke 대비 표에 한 줄.
"""
from __future__ import annotations

import calendar
import html
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import NamedTuple

from PySide6.QtCore import QAbstractAnimation, QAbstractListModel, QCollator, QEasingCurve, QEvent, QLocale, QVariantAnimation, QModelIndex, QObject, QItemSelectionModel, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QBoxLayout, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
    QApplication, QInputDialog, QLabel, QLineEdit, QListView, QMessageBox, QListWidget, QListWidgetItem, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStyle,
    QSpinBox, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QTextEdit, QToolButton, QToolTip, QVBoxLayout, QWidget,
)  # QGridLayout: 랭커 카드 표, QSizePolicy: 값 칸 가로 확장

import charts
import config
import core_api as core
import theme as T

NA = "—"  # API 가 안 주는 값. 그럴싸한 숫자를 지어 넣지 않는다.

# 표 칸 그림 키가 사는 자리 — UserRole(선수 칸의 spId, 더블클릭이 읽는다)·UserRole+1(흐림 표시)을 건드리지 않는다
ICON_KEY_ROLE = Qt.ItemDataRole.UserRole + 2


class IconCell(NamedTuple):
    """_fill 의 행 데이터에 쓰는 "그림이 붙을 칸" — 글자·정렬 값은 그대로, icon_key 는 그림 종류별 키(set_icon_columns 로
    등록된 열의 종류 기준). 2-튜플 (글자, 정렬값) 은 그대로 쓴다 — 이 형만 분기 하나."""
    text: str
    sort_key: object
    icon_key: object
    name: str = ""   # 특성 칸 — 글자는 "NN%" 만이라 이름은 툴팁·NAME_ROLE 로(TraitIconDelegate 가 그림 없을 때 대신 쓴다)


class VersionCard(QFrame):
    """왼쪽 아래 버전 카드 — 업데이트 상태 · [업데이트] · 내려받기 진행을 한곳에(3.7.2 사용자: 오른쪽 아래 떠 있던 카드를
    없애고 왼쪽 버전 칸을 그 크기로). 검색 화면 구석과 사이드바 맨 아래에 하나씩 늘 있다 — 닫는 단추가 없다.

    제목 = 상태("최신 버전입니다" · "새 버전 v…" · "업데이트 확인 중…") · 아래 줄 = "지금 v…"(누르면 지금 확인 —
    75 U10) · 내려받는 동안은 단추 대신 진행 막대와 받는 양."""
    update_clicked = Signal()
    version_clicked = Signal()
    WIDTH = 300  # 검색 화면 — 사이드바에서는 폭에 맞춘다(fit_width)

    def __init__(self, version: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("versionCard")
        self.version = version
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(4)
        self.lb_title = QLabel()
        self.lb_title.setObjectName("updateStatus")
        f = QFont()
        f.setBold(True)
        f.setPointSize(T.PT_S)
        self.lb_title.setFont(f)
        self.lb_title.setWordWrap(True)
        self.lb_sub = ClickLabel(f"지금 {version}")
        self.lb_sub.setObjectName("versionLabel")
        self.lb_sub.setToolTip("누르면 새 버전이 있는지 지금 확인합니다")
        self.lb_sub.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.lb_sub.clicked.connect(self.version_clicked)
        v.addWidget(self.lb_title)
        v.addWidget(self.lb_sub)
        self.bar = QProgressBar()
        self.bar.setMaximumHeight(10)
        self.bar.setTextVisible(False)
        self.bar.setVisible(False)
        v.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_update = QPushButton("")
        self.btn_update.setObjectName("primary")
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.clicked.connect(self.update_clicked)
        self.btn_update.setVisible(False)
        row.addWidget(self.btn_update)
        v.addLayout(row)
        self._new = False
        self._restyle()
        self.set_status("")

    def _restyle(self) -> None:
        # 새 버전이면 테두리를 강조색으로(옛 오른쪽 카드와 같은 모양) — 평소엔 카드 테두리
        border = T.ACCENT if self._new else T.CARD_BORDER
        self.setStyleSheet(
            f"QFrame#versionCard {{ background: {T.PANEL}; border: 1px solid {border};"
            f" border-radius: {T.RADIUS_CARD}px; }} QLabel {{ border: none; }}")

    def set_status(self, text: str, button: str = "") -> None:
        """상태 글 + 단추 글(빈 글이면 단추를 숨긴다). 상태가 비면 제목 줄도 숨겨 "지금 v…" 만 남는다."""
        self.lb_title.setText(text)
        self.lb_title.setVisible(bool(text))
        self.btn_update.setText(button)
        self.btn_update.setVisible(bool(button) and not self.bar.isVisible())
        new = bool(button)
        if new != self._new:
            self._new = new
            self._restyle()

    def set_busy(self, busy: bool, text: str = "") -> None:
        # 받는 동안은 단추를 숨긴다 — 비활성 단추가 남아 있으면 눌러도 되는지 헷갈린다
        self.bar.setVisible(busy)
        self.btn_update.setVisible(not busy and bool(self.btn_update.text()))
        self.btn_update.setEnabled(not busy)
        self.lb_sub.setText(text if busy else f"지금 {self.version}")
        if busy:
            self.bar.setRange(0, 0)  # 크기를 모를 때는 물결

    def set_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
            self.lb_sub.setText(f"내려받는 중 {done * 100 // total}% · {done / 2**20:.1f} / {total / 2**20:.1f} MB")
        else:
            self.lb_sub.setText(f"내려받는 중 · {done / 2**20:.1f} MB")


class ClickLabel(QLabel):
    """누를 수 있는 글자 — 왼쪽 버튼을 놓을 때 clicked(75 U10 버전 칸). 생김새는 QLabel 그대로."""
    clicked = Signal()

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class FitLabel(QLabel):
    """한 줄 글자가 칸보다 길면 잘리는 대신 글꼴을 줄여 다 보여준다.

    랭커 카드 전적 칸(30pt)에 "906승 393무 903패 (41.1%)" 가 들어오자 512px 이
    필요한데 칸은 329px 이라 양 끝이 잘렸다 — 숫자 자릿수는 계정마다 달라서
    칸 폭을 상수로 맞출 수 없다. 최소 폭은 min_pt 로 다 들어가는 폭으로
    알려서, 레이아웃이 그보다 좁게는 누르지 않게 한다.
    """

    def __init__(self, text: str = "", base_pt: int = T.PT_TITLE, min_pt: int = T.PT_XL,
                 bold: bool = True):
        super().__init__(text)
        self._base_pt = base_pt
        self._min_pt = min_pt
        f = QFont()
        f.setPointSize(base_pt)
        f.setBold(bold)
        super().setFont(f)
        self._refit()

    def _font_at(self, pt: int) -> QFont:
        f = QFont(self.font())
        f.setPointSize(pt)
        return f

    def _text_w(self, pt: int) -> int:
        return QFontMetrics(self._font_at(pt)).horizontalAdvance(self.text())

    def _pad(self) -> int:
        m = self.contentsMargins()
        return m.left() + m.right() + 2 * self.margin() + 2

    def setText(self, text: str) -> None:
        super().setText(text)
        self.updateGeometry()
        self._refit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refit()

    def _refit(self) -> None:
        avail = self.width() - self._pad()
        pt = self._base_pt
        while pt > self._min_pt and self._text_w(pt) > avail:
            pt -= 1
        if self.font().pointSize() != pt:
            super().setFont(self._font_at(pt))

    def sizeHint(self) -> QSize:
        # 원하는 폭은 '줄여서라도 들어가는 폭' — 기본 크기 폭을 원하면 옆 칸을
        # 밀어내 랭커 카드 타일 두 칸의 폭이 값에 따라 들쭉날쭉해진다.
        return self.minimumSizeHint()

    def minimumSizeHint(self) -> QSize:
        fm = QFontMetrics(self._font_at(self._base_pt))
        return QSize(self._text_w(self._min_pt) + self._pad(), fm.height())


class WrapBar(QFrame):
    """가로 바 — 한 줄에 다 들어가면 [왼쪽 | 가운데 … 오른쪽], 아니면 두 줄로
    [왼쪽 … 오른쪽] / [가운데] 를 놓는다.

    위쪽 바가 한 줄로만 놓이던 때는 바의 최소 폭(1296px)이 창 최소 폭을
    1566px 로 묶어, 1366 노트북에선 창이 화면을 넘쳤고 그보다 넓어도 시즌
    칸이 150px 로 눌려 글자가 잘렸다. 최소 폭을 두 줄 배치 기준으로 알려서
    창은 그만큼까지 줄어들고, 줄이 바뀌는 판정은 폭만 보므로 왔다 갔다 하지
    않는다.
    """

    def __init__(self, left: QWidget, middle: QWidget, right: QWidget,
                 sep: QWidget | None = None, object_name: str = "topbar"):
        super().__init__()
        self.setObjectName(object_name)
        self._left, self._middle, self._right, self._sep = left, middle, right, sep
        self._v = QVBoxLayout(self)
        self._v.setContentsMargins(12, 8, 12, 8)
        self._v.setSpacing(8)
        self._row1 = QHBoxLayout()
        self._row2 = QHBoxLayout()
        for row in (self._row1, self._row2):
            row.setSpacing(8)
            self._v.addLayout(row)
        self._two_rows: bool | None = None
        self._arrange(False)

    def _gap(self) -> int:
        return self._row1.spacing()

    def _margins_w(self) -> int:
        m = self._v.contentsMargins()
        return m.left() + m.right()

    def one_row_width(self) -> int:
        parts = [self._left, self._middle, self._right]
        if self._sep is not None:
            parts.append(self._sep)
        return (sum(w.sizeHint().width() for w in parts)
                + self._gap() * len(parts) + self._margins_w())

    def two_row_width(self) -> int:
        top = (self._left.sizeHint().width() + self._right.sizeHint().width()
               + self._gap() * 2)
        return max(top, self._middle.sizeHint().width()) + self._margins_w()

    @staticmethod
    def _clear(row: QHBoxLayout) -> None:
        while row.count():
            row.takeAt(0)

    def _arrange(self, two_rows: bool) -> None:
        if two_rows == self._two_rows:
            return
        self._two_rows = two_rows
        self._clear(self._row1)
        self._clear(self._row2)
        self._row1.addWidget(self._left)
        if two_rows:
            if self._sep is not None:
                self._sep.hide()
            self._row1.addStretch(1)
            self._row1.addWidget(self._right)
            self._row2.addWidget(self._middle)
            self._row2.addStretch(1)
        else:
            if self._sep is not None:
                self._row1.addWidget(self._sep)
                self._sep.show()
            self._row1.addWidget(self._middle)
            self._row1.addStretch(1)
            self._row1.addWidget(self._right)
        self._v.invalidate()
        self.updateGeometry()

    def is_two_rows(self) -> bool:
        return bool(self._two_rows)

    def relayout(self) -> None:
        """안에 든 위젯의 폭이 바뀌었을 때(시즌 목록 갱신 등) 다시 판정한다."""
        self.updateGeometry()
        self._arrange(self.width() < self.one_row_width())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange(self.width() < self.one_row_width())

    def minimumSizeHint(self) -> QSize:
        return QSize(self.two_row_width(), super().minimumSizeHint().height())


class _TabBar(QWidget):
    """PageTabs 의 탭줄 — 한 줄에 안 들어가면 탭 글자를 줄이지 않고 여러 줄로 접는다(WrapBar 와 같은 원리:
    폭만 보고 판정하니 왔다 갔다 하지 않는다). 최소 폭은 가장 넓은 탭 하나 — 탭줄이 창 최소 폭을 묶지 않게."""

    def __init__(self):
        super().__init__()
        self._btns: list[QPushButton] = []
        self._v = QVBoxLayout(self)
        self._v.setContentsMargins(0, 0, 0, 0)
        self._v.setSpacing(4)
        self._rows_now: list[list[int]] | None = None

    def add(self, btn: QPushButton) -> None:
        self._btns.append(btn)
        self._rows_now = None
        self._arrange(self.width() if self.isVisible() else 10 ** 6)

    def _rows_for(self, width: int) -> list[list[int]]:
        gap = 6
        rows: list[list[int]] = [[]]
        used = 0
        for i, b in enumerate(self._btns):
            w = b.sizeHint().width()
            if rows[-1] and used + gap + w > width:
                rows.append([])
                used = 0
            used += (gap if rows[-1] else 0) + w
            rows[-1].append(i)
        return rows

    def _arrange(self, width: int) -> None:
        rows = self._rows_for(width)
        if rows == self._rows_now:
            return
        self._rows_now = rows
        while self._v.count():
            item = self._v.takeAt(0)
            lay = item.layout()
            if lay is not None:
                while lay.count():
                    lay.takeAt(0)
                lay.deleteLater()
        for row in rows:
            h = QHBoxLayout()
            h.setSpacing(4)
            for i in row:
                h.addWidget(self._btns[i])
            h.addStretch(1)
            self._v.addLayout(h)
        self.updateGeometry()

    def row_count(self) -> int:
        return len(self._rows_now or [])

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange(self.width())

    def minimumSizeHint(self) -> QSize:
        w = max((b.sizeHint().width() for b in self._btns), default=0)
        return QSize(w, super().minimumSizeHint().height())


class PageTabs(QWidget):
    """페이지 안 탭(2.1.1) — 탭줄 + 지금 탭의 내용 하나만 보인다.

    QStackedWidget 을 안 쓰고 숨기기/보이기로 바꾼다 — QStackedWidget 은 모든 페이지의 최소 크기 최댓값을 알려,
    넓은 표가 있는 탭 하나가 옆 탭까지 가로로 넓힌다(크기 정책 Ignored 를 따로 걸어야 한다). 숨은 위젯은
    레이아웃 크기 계산에서 빠지므로 그 함정이 처음부터 없다."""

    changed = Signal(int)

    def __init__(self):
        super().__init__()
        self._names: list[str] = []
        self._pages: list[QWidget] = []
        self._btns: list[QPushButton] = []
        self._cur = -1
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.bar = _TabBar()
        v.addWidget(self.bar)
        self._body = QVBoxLayout()
        self._body.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self._body, 1)

    def add_tab(self, name: str, page: QWidget) -> int:
        i = len(self._pages)
        btn = QPushButton(name)
        btn.setObjectName("pageTab")
        btn.setCheckable(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _=False, i=i: self.set_current(i))
        self._names.append(name)
        self._pages.append(page)
        self._btns.append(btn)
        self.bar.add(btn)
        page.setVisible(False)
        self._body.addWidget(page, 1)
        if self._cur < 0:
            self.set_current(0, emit=False)
        return i

    def take_bar(self) -> _TabBar:
        """탭줄을 이 위젯 밖(카드 제목 줄 — Card.add_to_title_row)에 놓을 때. 신호·고르기는 그대로 여기서."""
        self.layout().removeWidget(self.bar)
        return self.bar

    def names(self) -> list[str]:
        return list(self._names)

    def page(self, i: int) -> QWidget:
        return self._pages[i]

    def current_index(self) -> int:
        return self._cur

    def current_name(self) -> str | None:
        return self._names[self._cur] if 0 <= self._cur < len(self._names) else None

    def set_current(self, which: int | str, emit: bool = True) -> bool:
        """이름이나 번호로 고른다 — 없는 이름이면 아무것도 안 하고 False."""
        i = self._names.index(which) if isinstance(which, str) and which in self._names else which
        if not isinstance(i, int) or not 0 <= i < len(self._pages):
            return False
        for j, b in enumerate(self._btns):
            b.setChecked(j == i)
        if i == self._cur:
            return True
        if self._cur >= 0:
            self._pages[self._cur].setVisible(False)
        self._cur = i
        self._pages[i].setVisible(True)
        if emit:
            self.changed.emit(i)
        return True


class CenteredMax(QWidget):
    """자식 하나를 최대 폭에서 멈추고 가운데 둔다 — 남는 폭이 있을 때만 양옆 여백을 준다(78 ③a 본문 폭 상한).
    늘림 칸(addStretch 양옆)으로 하면 상한보다 좁은 1280 창에서도 몇 px 를 가져가, 빠듯하던 [패스 스타일] 카드가
    가로 스크롤을 냈다(실제 창 실측 11-03). 정렬 플래그(AlignHCenter)는 자식이 sizeHint 폭에서 멈춘다."""

    def __init__(self, child: QWidget, max_w: int):
        super().__init__()
        self._child = child
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.addWidget(child)
        self._max = max_w
        self.set_max_width(max_w)

    def set_max_width(self, w: int) -> None:
        self._max = w
        self._child.setMaximumWidth(w)
        self._sync()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._sync()

    def _sync(self) -> None:
        extra = max(0, self.width() - self._max)
        self._lay.setContentsMargins(extra // 2, 0, extra - extra // 2, 0)


class VScrollArea(QScrollArea):
    """세로로만 스크롤되는 페이지 틀.

    창 높이가 페이지 최소 높이(승률 그래프 737px)보다 작으면 페이지를 눌러
    글자를 겹치게 하는 대신 스크롤로 보여준다. 가로는 스크롤을 끄는 대신
    최소 폭을 내용의 최소 폭으로 알려서, 창이 그보다 좁아지지 않게 한다 —
    QScrollArea 는 기본적으로 안의 최소 폭을 밖에 알리지 않아, 그대로 두면
    창이 줄어드는 만큼 가로가 조용히 잘린다.
    """

    def __init__(self, inner: QWidget):
        super().__init__()
        self.setWidget(inner)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def _bar_w(self) -> int:
        return self.verticalScrollBar().sizeHint().width()

    def minimumSizeHint(self) -> QSize:
        w = self.widget()
        need = w.minimumSizeHint().expandedTo(w.minimumSize())
        return QSize(need.width() + self._bar_w(), 120)

    def sizeHint(self) -> QSize:
        hint = self.widget().sizeHint()
        return QSize(hint.width() + self._bar_w(), hint.height())


class Card(QFrame):
    """흰 카드 — 제목(선택) + 본문. 본문 레이아웃은 .body 로 채운다."""

    def __init__(self, title: str = "", margin: int = 18):
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(margin, margin - 4, margin, margin)
        v.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName("cardTitle")
        # 레이아웃에 넣기 전에 보이면 부모 없는 QLabel 이 혼자 창으로 뜬다(켤 때 작은 창 깜빡임 · 2.13.3)
        v.addWidget(self.title)
        self.title.setVisible(bool(title))
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self.body, 1)

    def add_to_title_row(self, w: QWidget) -> None:
        """제목 줄 오른쪽에 붙인다(페이지 안 탭줄) — 제목 아래 따로 두면 그 높이만큼 작은 화면에서 세로 막대가
        생겨 표 폭이 줄었다(2.1.1 — FHD 150% 최소 높이에서 랭커 비교 표 머리글이 2px 잘림)."""
        v = self.layout()
        i = v.indexOf(self.title)
        v.removeWidget(self.title)
        row = QHBoxLayout()
        row.setSpacing(16)
        row.addWidget(self.title)
        row.addWidget(w, 1)
        v.insertLayout(i, row)


class Collapsible(QWidget):
    """누르면 접히고 펴지는 구획(P9) — 머리 한 줄(왼쪽 흐린 제목 · 오른쪽 흐린 12px "펼치기 ▾"/"접기 ▴") + 본문.
    제목·오른쪽 글 어느 쪽을 눌러도 같다 · 올리면 글자가 밝아진다. 접힌 본문은 숨김이라 크기 계산에서 빠진다."""

    HINT = {False: "펼치기 ▾", True: "접기 ▴"}

    def __init__(self, title: str, body: QWidget, opened: bool = False):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        qss = f"QToolButton {{ border: none; color: {T.TEXT_DIM}; }} QToolButton:hover {{ color: {T.TEXT}; }}"
        self.head = QToolButton()
        self.head.setText(title)
        self.head.setCheckable(True)
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.head.setStyleSheet(qss)
        bold = QFont(self.head.font())
        bold.setBold(True)
        self.head.setFont(bold)
        self.hint = QToolButton()
        self.hint.setStyleSheet(qss)
        small = QFont(self.hint.font())
        small.setPixelSize(T.PX_S)
        self.hint.setFont(small)
        for b in (self.head, self.hint):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hint.clicked.connect(self.head.toggle)
        self.head.toggled.connect(self.set_open)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.head)
        row.addStretch(1)
        row.addWidget(self.hint)
        self.body = body
        v.addLayout(row)
        v.addWidget(body)
        self.head.setChecked(opened)
        self.set_open(opened)

    def set_open(self, on: bool) -> None:
        self.hint.setText(self.HINT[on])
        self.body.setVisible(on)

    def is_open(self) -> bool:
        return self.body.isVisibleTo(self)


# 한 글자 폭의 상한을 잡을 때 같이 재는 넓은 글자 — 기본 글꼴 밖(대체 글꼴)에서 오는 종류마다 하나씩
_WIDE_SAMPLES = ("가", "뷁", "漢", "W", "M", "@", "%", "Ⅲ", "😀", "★", "■")


_GAP_CACHE: dict[tuple, int] = {}


def measure_icon_gap(owner: QWidget, w: int, h: int) -> int:
    """그림이 든 칸이 글자만 든 칸보다 몇 px 더 넓어야 하나 — 그림 폭 + Qt 가 아는 간격(실측 6).
    상수 대신 1행 표에 가짜 그림을 넣어 sizeHintForColumn 차이를 묻는다(스타일·글꼴이 바뀌어도 맞게)."""
    key = (w, h, owner.font().pixelSize(), owner.font().pointSizeF(), owner.style().objectName())
    if key not in _GAP_CACHE:
        probe = QTableWidget(1, 1)
        probe.setIconSize(QSize(w, h))
        probe.setItem(0, 0, QTableWidgetItem("가"))
        bare = probe.sizeHintForColumn(0)
        pm = QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)
        probe.item(0, 0).setIcon(QIcon(pm))
        _GAP_CACHE[key] = probe.sizeHintForColumn(0) - bare
        probe.deleteLater()
    return _GAP_CACHE[key]


def _layout_holding(lay, w: QWidget):
    """레이아웃 나무에서 위젯 w 를 바로 담은 레이아웃."""
    for i in range(lay.count()):
        it = lay.itemAt(i)
        if it.widget() is w:
            return lay
        sub = it.layout()
        if sub is not None:
            found = _layout_holding(sub, w)
            if found is not None:
                return found
    return None


def _update_tail(lay) -> None:
    """끝 빈 칸(_add_tail_spacer — 늘 마지막 항목)의 늘림 비율 — 줄 수에서 멈춘 짧은 표만 있으면 1(남는 높이를 받는다),
    긴 표나 다른 늘림 칸(그래프 등)이 있으면 0(그쪽이 받는다). 비율 0 으로 두면 Qt 는 남는 높이를 빈 칸이 아니라
    옆 카드 줄에 줬다(FC 보상 카드 95 → 159px · 78 ③c 실제 창)."""
    last = lay.count() - 1
    if last < 0 or lay.itemAt(last).spacerItem() is None:
        return
    other = False
    for i in range(last):
        it = lay.itemAt(i)
        w = it.widget()
        if isinstance(w, FitTableWidget) and w._fit_rows:
            # 줄 수에 맞추는 동안은 표의 비율을 0 으로 — 비율이 같으면 높이가 모자랄 때 표와 빈 칸이 반씩 나눠
            # 12줄 표가 207px 로 눌렸다. 표는 먼저 제 높이(sizeHint)를 받고 남는 것만 빈 칸으로 간다.
            if w._orig_stretch is None:
                w._orig_stretch = lay.stretch(i)
            fits = w._fits_rows()
            lay.setStretch(i, 0 if fits else w._orig_stretch)
            if not fits and w.isVisibleTo(w.parentWidget() or w):
                other = True
            continue
        if w is not None and not w.isVisibleTo(w.parentWidget() or w):
            continue
        if lay.stretch(i) > 0:
            other = True
    want = 0 if other else 1
    if lay.stretch(last) != want:
        lay.setStretch(last, want)


class FitTableWidget(QTableWidget):
    """열 너비는 값 텍스트 기준으로 잡되, 위젯이 그보다 넓으면 남는 폭을
    각 열의 원래 너비 비율대로 나눠 채운다 — 창을 넓혀도 오른쪽에 빈 칸이
    안 남는다.

    창이 좁아서 기본 폰트 크기로는 다 안 들어갈 때는, 가로 스크롤을 띄우거나
    글자를 자르는 대신 `MIN_FONT_PX`까지 폰트를 줄여가며 다시 재서 맞춘다 —
    글자가 잘리는 것보다 조금 작게라도 전부 보이는 쪽을 택한다.
    """

    MIN_FONT_PX = T.PX_FLOOR  # 이보다 더 줄이면 안 읽혀서 여기서 멈춘다.
    # 열마다 글자 폭 위에 얹는 여백은 상수로 박지 않고 Qt 에게 묻는다
    # (_measure_pad). 예전 상수 42 는 "재는 글꼴 ≠ 그리는 글꼴"(전역 QSS 의
    # font-size 가 setFont 를 이겼다) 시절의 실측값이라, 그 QSS 를 걷어내자
    # 24 로 줄였더니 이번엔 "33.3"(27px)이 53px 칸에서 "3…"로 잘렸다 — Qt 는
    # 그 셀에 60px 가 필요하다고 계산하고 있었다(Fusion 셀 여백 + 체크 표시
    # 자리 등). 스타일·글꼴이 바뀔 때마다 상수를 다시 맞추는 대신 실측한다.
    PAD_SLACK = 2

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._user_extra: dict[int, int] = {}   # set_content_widths 로 준 열별 여백(범위 막대·배지 등)
        self._icon_cols: dict[int, str] = {}    # set_icon_columns — 열 → 그림 종류
        self._icon_extra: dict[int, int] = {}   # 등록 열의 그림 폭 + Qt 가 아는 간격
        self._stacked_cols: list[int] = []      # 글자 위에 그림을 쌓아 그리는 열(특성) — 행 높이가 글꼴을 따라간다
        self._extra: dict[int, int] = {}        # 둘을 합친 값 — 폭 계산은 이것만 읽는다
        self._base_cell_px = T.TABLE_CELL_PX
        self._base_header_px = T.TABLE_HEADER_PX
        self._base_text_widths: dict[int, int] = {}  # 기준 폰트 크기에서 잰 열별 텍스트 폭
        self._fit_cache: dict[int, dict[int, int]] = {}  # cell_px -> 최종 열 너비(+padding+extra)
        self._pad = 0  # 열마다 얹는 여백 — set_content_widths 때 _measure_pad 로 잰다
        # 머리글 크기는 setFont 만으로는 안 그려진다 — 앱 QSS 가 QHeaderView::section 을 꾸미면 Qt 는 머리글을 QSS 의
        # 글꼴(없으면 앱 글꼴 16px)로 그리고 setFont 를 무시한다(PyQt 3 의 반대 방향 · 78 ③ 실제 창 실측 11-03: 재는 글꼴은
        # 14px 인데 그리는 글꼴은 16px — 열 제목이 잘렸고, 표만의 QSS 가 있던 선수 지표는 약 9px 로 굳었다).
        # 그래서 머리글만은 재는 글꼴과 같은 크기를 표 자신의 QSS 에 싣는다(_header_qss). 표마다 준 QSS 는 _user_qss 로 따로 둔다.
        self._user_qss = ""
        self._header_px_now = 0
        self._fit_rows = False          # set_fit_rows — 높이를 줄 수에(78 ③c)
        self._fit_rows_wired = False
        self._orig_stretch: int | None = None   # 담은 레이아웃이 처음 준 늘림 비율(_update_tail 이 줄 수에 맞추는 동안 0 으로)
        hf = QFont(self.horizontalHeader().font())
        hf.setBold(True)
        self.horizontalHeader().setFont(hf)
        self._set_header_px(self._base_header_px)
        self.horizontalHeader().sortIndicatorChanged.connect(self._on_sort_changed)

    def setStyleSheet(self, qss: str) -> None:
        """표마다 주는 QSS(여백 등) — 머리글 크기 줄은 _header_qss 가 뒤에 붙인다."""
        self._user_qss = qss or ""
        super().setStyleSheet(self._user_qss + self._header_qss())

    def _header_qss(self) -> str:
        return f"\nQHeaderView::section {{ font-size: {self._header_px_now}px; font-weight: bold; }}"

    def _set_header_px(self, px: int) -> None:
        """머리글 글꼴(재기용)과 QSS(그리기용)를 같은 크기로 — 바뀔 때만 QSS 를 다시 건다(다시 꾸미기가 싸지 않다)."""
        hdr = self.horizontalHeader()
        f = QFont(hdr.font())
        f.setBold(True)
        f.setPixelSize(px)
        hdr.setFont(f)
        if px != self._header_px_now:
            self._header_px_now = px
            super().setStyleSheet(self._user_qss + self._header_qss())

    def set_base_font_px(self, cell_px: int, header_px: int) -> None:
        """폰트를 줄이지 않아도 될 때(창이 넓을 때) 쓸 기본 크기."""
        self._base_cell_px = cell_px
        self._base_header_px = header_px
        self._set_header_px(header_px)

    def set_content_widths(self, extra: dict[int, int] | None = None) -> None:
        """열 너비 계산에 쓸, 열별 추가 여백(아이콘 등)을 지정하고 즉시 맞춘다.

        표 내용(행/헤더 텍스트)이 바뀔 때만 부르는 지점이라, 여기서 기준
        폰트 크기의 텍스트 폭을 한 번 재서 캐시해 둔다. resizeEvent 는 이
        캐시로 후보 폰트 크기를 추정만 하므로, 창을 드래그하는 동안 표
        전체를 폰트 크기 수만큼 반복 측정하지 않는다."""
        self._user_extra = dict(extra or {})
        self._merge_extra()
        self._pad = self._measure_pad()
        cell_font = QFont(self.font())
        cell_font.setPixelSize(self._base_cell_px)
        header_font = QFont(self.horizontalHeader().font())
        header_font.setBold(True)   # 그리는 쪽(QSS)이 굵게다
        header_font.setPixelSize(self._base_header_px)
        self._base_text_widths = self._measure_text(
            QFontMetrics(cell_font), QFontMetrics(header_font))
        self._fit_cache = {}
        self._fit()

    def _on_sort_changed(self, *_):
        self._fit_cache = {}
        self._fit()

    def refit(self) -> None:
        """내용이 바뀐 뒤 — 지난번 열별 추가 여백을 그대로 두고 다시 잰다. 그림 열 여백은 등록이 따로 갖고 있다."""
        self.set_content_widths(self._user_extra)
        if self._fit_rows:
            self._rows_changed()   # 숨긴 줄(setRowHidden)은 신호가 없다 — 채운 뒤 여기서

    # ── 줄 수만큼의 높이(78 ③c) ────────────────────────────────────────
    def set_fit_rows(self, on: bool = True, keep_all: bool = False) -> None:
        """표 높이를 줄 수에 — 원하는 높이 = 머리글 + 줄 전부(그 이상은 안 커진다 · 남는 높이는 레이아웃의 다른 칸으로),
        최소 = 머리글 + config.TABLE_MIN_ROWS 줄(줄이 그보다 적으면 그 줄 수). 자리가 모자라면 그 사이에서 줄고 표 안이 스크롤된다.
        이게 없으면 1줄짜리 표도 화면 끝까지 늘어 아래가 빈 상자였다(실제 창 1280×720 · FC 보상 222px).
        keep_all: 자리가 모자라도 줄지 않고 페이지가 스크롤된다 — 끝 줄이 가장 중요한 표(강화 비용 — 비중이 큰 끝 단계가 표 안 스크롤에 숨었다)."""
        self._fit_rows = on
        self._fit_keep_all = keep_all
        if on and not self._fit_rows_wired:
            self._fit_rows_wired = True
            m = self.model()
            for sig in (m.rowsInserted, m.rowsRemoved, m.modelReset):
                sig.connect(self._rows_changed)
            self.verticalHeader().sectionResized.connect(self._rows_changed)
            self.verticalHeader().sectionCountChanged.connect(self._rows_changed)
        self._rows_changed()

    def _visible_rows(self) -> int:
        return sum(1 for r in range(self.rowCount()) if not self.isRowHidden(r))

    def _fits_rows(self) -> bool:
        """줄 수만큼 높이를 맞추는 중인가 — 줄이 TABLE_FIT_MAX_ROWS 보다 많으면 아니다(남는 높이를 다 쓰고 안에서 스크롤)."""
        return self._fit_rows and self._visible_rows() <= config.TABLE_FIT_MAX_ROWS

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._fit_rows:
            self._add_tail_spacer()

    def _add_tail_spacer(self) -> None:
        """표가 든 세로 레이아웃 끝에 늘어나는 빈 칸 하나 — 표가 줄 수에서 멈추면 남는 높이를 여기가 받는다.
        없으면 그 높이가 옆 카드·제목으로 가서 FC 보상 카드가 세로로 늘고 주간 요약 제목이 가운데로 떴다(78 ③c 실제 창).
        늘림 비율은 _update_tail 이 정한다. 레이아웃마다 한 번만."""
        lay = self._holding_layout()
        if not isinstance(lay, QVBoxLayout):
            return
        if not lay.property("fitTail"):
            lay.setProperty("fitTail", True)
            lay.addStretch(0)
        _update_tail(lay)

    def _holding_layout(self):
        p = self.parentWidget()
        if p is None or p.layout() is None:
            return None
        return _layout_holding(p.layout(), self)

    def _rows_changed(self, *_) -> None:
        pol = self.sizePolicy()
        want = QSizePolicy.Policy.Maximum if self._fits_rows() else QSizePolicy.Policy.Expanding
        if pol.verticalPolicy() != want:
            pol.setVerticalPolicy(want)
            self.setSizePolicy(pol)
            lay = self._holding_layout()
            if lay is not None and lay.property("fitTail"):
                _update_tail(lay)
        self.updateGeometry()

    def _rows_height(self, limit: int | None = None) -> int:
        """보이는 줄 높이 합(앞에서 limit 줄까지) + 머리글 + 테두리 + 보이는 가로 막대."""
        h = 0
        n = 0
        for r in range(self.rowCount()):
            if self.isRowHidden(r):
                continue
            if limit is not None and n >= limit:
                break
            h += self.rowHeight(r)
            n += 1
        hdr = self.horizontalHeader()
        if hdr.isVisibleTo(self):
            h += hdr.sizeHint().height()
        h += 2 * self.frameWidth()
        if self.horizontalScrollBar().isVisible():
            h += self.horizontalScrollBar().sizeHint().height()
        return h

    def sizeHint(self) -> QSize:
        s = super().sizeHint()
        if self._fits_rows():
            s.setHeight(self._rows_height())
        elif self._fit_rows:   # 긴 표 — 원하는 높이는 최소 줄 수만큼(페이지를 늘리지 않게 · 남는 높이는 Expanding 으로 받는다)
            s.setHeight(self._rows_height(config.TABLE_MIN_ROWS))
        return s

    def minimumSizeHint(self) -> QSize:
        s = super().minimumSizeHint()
        if self._fit_rows:
            s.setHeight(self._rows_height(None if self._fit_keep_all else config.TABLE_MIN_ROWS))
        return s

    # ── 표 칸 그림(40단계) ──────────────────────────────────────────────
    def _merge_extra(self) -> None:
        merged = dict(self._user_extra)
        for c, w in self._icon_extra.items():
            merged[c] = merged.get(c, 0) + w
        self._extra = merged

    def set_icon_columns(self, cols: dict[int, str]) -> None:
        """그림이 들어갈 열을 표를 만들 때 한 번 등록한다({열: 그림 종류}).

        그림이 받아지기 **전부터** 그 열 폭을 잡아 둔다(받은 뒤 열이 넓어지며 흔들리지 않게). 간격은 상수가 아니라
        Qt 에 물은 값(PyQt 4)이라, 등록 때 표가 비어 있어도 따로 만든 1행 표로 잰다. 열 여백은 set_content_widths 가 준 값과
        **합쳐서** 쓴다 — 갈아 끼우지 않는다(범위 막대·강화 배지 여백이 사라지지 않게)."""
        self._icon_cols = dict(cols)
        sizes = {c: self.icon_px_for(k) for c, k in cols.items()}
        widths = {c: w for c, (w, _h) in sizes.items()}
        self._icon_w = max(widths.values(), default=0)
        icon_h = max((h for _w, h in sizes.values()), default=0)
        self.setIconSize(QSize(self._icon_w, icon_h))
        # 아이콘 사각형(setIconSize)은 표 하나라 가장 넓은 종류에 맞추지만, 열 여백은 그 열 그림 폭 + 간격만 — 정사각 배지 열이
        # 국기 폭(33)만큼 넓어지지 않게(구단주 표의 등급 열)
        gap = measure_icon_gap(self, self._icon_w, icon_h) - self._icon_w if cols else 0
        # 특성(trait·train)은 글자 옆이 아니라 **위**에 그리는 칸(TraitIconDelegate) — 열 여백은 더하지 않고(글자 폭이 곧 칸 폭,
        # 여백 0 이라도 _extra 에는 넣어 _measure_pad 가 이 열을 건너뛴다) 행 높이만 그림 + 글자 한 줄로 키운다
        stacked = [c for c, k in cols.items() if k in config.STACKED_KINDS]
        self._stacked_cols = stacked
        self._icon_extra = {c: (0 if c in stacked else widths[c] + gap) for c in cols}
        for c in stacked:
            self.setItemDelegateForColumn(c, TraitIconDelegate(self))
        if stacked:
            self.verticalHeader().setDefaultSectionSize(TraitIconDelegate.row_height(self.fontMetrics()))
        self._merge_extra()

    @staticmethod
    def icon_px_for(kind: str) -> tuple[int, int]:
        """그 종류 그림의 (폭, 높이) — 높이는 종류별 상수(config.ICON_HEIGHT · 없으면 ICON_PX), 폭은 가로세로 비율."""
        h = config.ICON_HEIGHT.get(kind, config.ICON_PX)
        return round(h * config.ICON_ASPECT.get(kind, 1.0)), h

    @property
    def icon_columns(self) -> dict[int, str]:
        return self._icon_cols

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _measure_text(self, cell_fm: QFontMetrics, hdr_fm: QFontMetrics) -> dict[int, int]:
        """열별 텍스트 폭(패딩 제외) — 폰트 크기 하나에 대해 표 전체를 한 번 훑는다.

        결과는 '가장 넓은 글자의 폭'이라 전부 잴 필요가 없다. 같은 글자는 한 번만, 긴 글자부터
        재다가 `글자 수 × 가장 넓은 글자 폭`(그 글자가 가질 수 있는 최대 폭)이 이미 잰 값보다
        작아지면 멈춘다 — 그보다 짧은 글자는 더 넓을 수 없으니 답은 전부 잴 때와 같다.
        상대 전적 표(누적 상대 수천 명)에서 측정이 11.8만 번이었다(2026-10-02 프로파일)."""
        widths: dict[int, int] = {}
        # maxWidth 는 기본 글꼴 안에서만 — 한글·한자·이모지는 다른 글꼴에서 빌려 와 더 넓을 수 있다
        char_max = max([cell_fm.maxWidth(), 1] + [cell_fm.horizontalAdvance(ch) for ch in _WIDE_SAMPLES])
        rows = self.rowCount()
        for c in range(self.columnCount()):
            if self.isColumnHidden(c):
                continue   # 숨긴 열(57 K3 상대 점수)은 폭 계산에서 뺀다 — 넣으면 보이는 열이 그만큼 좁아진다
            w = 0
            header_item = self.horizontalHeaderItem(c)
            if header_item:
                w = hdr_fm.horizontalAdvance(header_item.text())
            texts = set()
            for r in range(rows):
                item = self.item(r, c)
                if item:
                    texts.add(item.text())
            for t in sorted(texts, key=len, reverse=True):
                if len(t) * char_max <= w:
                    break
                w = max(w, cell_fm.horizontalAdvance(t))
            widths[c] = w
        return widths

    def _measure_pad(self) -> int:
        """Qt 가 계산한 열 크기 힌트 − 글자 폭 = 셀/헤더가 글자 외에 먹는 여백.
        셀과 헤더 중 큰 쪽을 모든 열에 같이 쓴다."""
        header = self.horizontalHeader()
        # 머리글 크기를 QSS 로 싣는다(_set_header_px) — 새 QSS 가 아직 안 입혀졌으면 sectionSizeHint 가 옛 꾸밈으로
        # 재서 여백이 작게 나온다(78 ③: 23 대 실제 33 → "포지션" 잘림). 재기 전에 입힌다.
        self.ensurePolished()
        header.ensurePolished()
        cell_fm = QFontMetrics(self.font())
        hdr_fm = QFontMetrics(header.font())
        # 정렬 화살표 자리는 따로 잰다(_arrow_w). 채우는 동안(_fill)은 정렬이 꺼져
        # 있어 그대로 재면 화살표 자리가 빠져 "승률▾" 이 겹쳤고, 반대로 켜고 재면
        # 19열 전부에 15px 씩 붙어 선수 지표가 최소 글꼴로도 안 들어갔다.
        shown = header.isSortIndicatorShown()
        header.setSortIndicatorShown(False)
        pad = 0
        for c in range(self.columnCount()):
            if c in self._extra or self.isColumnHidden(c):
                continue   # 그림 때문에 sizeHint 가 커진 열을 재면 그 여백이 모든 열에 얹힌다
            if self.rowCount():
                tw = max((cell_fm.horizontalAdvance(self.item(r, c).text())
                          for r in range(self.rowCount()) if self.item(r, c)),
                         default=0)
                if tw:
                    pad = max(pad, self.sizeHintForColumn(c) - tw)
            hi = self.horizontalHeaderItem(c)
            if hi:
                pad = max(pad, header.sectionSizeHint(c)
                          - hdr_fm.horizontalAdvance(hi.text()))
        header.setSortIndicatorShown(shown)
        return pad + self.PAD_SLACK

    def _arrow_w(self, header_font: QFont) -> int:
        """그 머리글 글꼴에서 정렬 화살표가 먹는 폭. Qt 는 화살표 자리를 머리글 높이(= 글꼴)에 비례해 잡는다 —
        예전엔 한 번 잰 값(그때의 글꼴)을 모든 크기에 써서, 큰 글꼴일 때 잰 값이면 작은 글꼴에서 남고 반대면
        모자랐다(2.1.1 — 탭으로 옮기며 재는 순서가 바뀌자 1264×480 랭커 비교 '포지션▲' 이 2px 잘림)."""
        if not self.columnCount():
            return 0
        header = self.horizontalHeader()
        # 머리글은 QSS 크기로 그려지고 재진다(_set_header_px) — 글꼴만 바꿔 재면 지금 QSS 크기의 화살표가 나와
        # 줄인 표에서 모자랐다(78 ③: 랭커 비교 '포지션▲' 12px 에서 10 대 실제 22). 잴 때 QSS 크기도 같이 바꾼다.
        saved_px, shown = self._header_px_now, header.isSortIndicatorShown()
        self._set_header_px(header_font.pixelSize())
        header.ensurePolished()
        header.setSortIndicatorShown(False)
        bare = header.sectionSizeHint(0)
        header.setSortIndicatorShown(True)
        arrow = header.sectionSizeHint(0)
        header.setSortIndicatorShown(shown)
        self._set_header_px(saved_px)
        return max(0, arrow - bare)

    def base_width(self) -> int:
        """기본 글꼴로 글자를 줄이지 않고 다 들어갈 표 폭(테두리·세로 막대 포함) — PairBox 가 나란히 둘지 정한다."""
        if not self._base_text_widths:
            return 0
        return (self._estimate_total(self._base_cell_px) + 2 * self.frameWidth()
                + self.verticalScrollBar().sizeHint().width())

    def _estimate_total(self, cell_px: int) -> int:
        """텍스트 폭을 기준 크기 대비 선형 비례로 추정 — 후보 크기를 고르는
        용도라, 표를 다시 훑지 않고 캐시된 기준 폭에 비율만 곱한다."""
        scale = cell_px / self._base_cell_px
        return sum(int(w * scale) + self._pad + self._extra.get(c, 0)
                  for c, w in self._base_text_widths.items())

    def _entry(self, cell_px: int) -> dict:
        """글꼴 크기 하나에 대한 실측 열 폭·글꼴 — 크기별로 캐시."""
        if cell_px not in self._fit_cache:
            header_px = max(self.MIN_FONT_PX - 1,
                            self._base_header_px - (self._base_cell_px - cell_px))
            cell_font = QFont(self.font())
            cell_font.setPixelSize(cell_px)
            header_font = QFont(self.horizontalHeader().font())
            header_font.setBold(True)
            header_font.setPixelSize(header_px)
            text_widths = (self._base_text_widths if cell_px == self._base_cell_px
                          else self._measure_text(QFontMetrics(cell_font),
                                                  QFontMetrics(header_font)))
            sort_col = self.horizontalHeader().sortIndicatorSection()
            arrow = self._arrow_w(header_font)
            self._fit_cache[cell_px] = {
                "widths": {c: w + self._pad + self._extra.get(c, 0)
                          + (arrow if c == sort_col else 0)
                          for c, w in text_widths.items()},
                "cell_font": cell_font,
                "header_font": header_font,
            }
        return self._fit_cache[cell_px]

    def _fit(self) -> None:
        if self.columnCount() == 0 or not self._base_text_widths:
            return
        avail = self.viewport().width()
        if avail <= 0:
            return
        cell_px = self._base_cell_px
        while (self._estimate_total(cell_px) > avail
              and cell_px > self.MIN_FONT_PX):
            cell_px -= 1
        # 추정은 글자 폭이 크기에 정비례한다고 보지만 실측은 조금 더 넓게 나온다 —
        # 표 폭을 3px 씩 훑으면 몇 px 넘쳐 가로 막대가 뜨는 폭이 있었다. 실측 합으로 한 번 더 깎는다.
        while (sum(self._entry(cell_px)["widths"].values()) > avail
               and cell_px > self.MIN_FONT_PX):
            cell_px -= 1
        entry = self._entry(cell_px)
        self.setFont(entry["cell_font"])
        self.horizontalHeader().setFont(entry["header_font"])
        before_px = self._header_px_now
        self._set_header_px(entry["header_font"].pixelSize())
        if self._header_px_now != before_px and not getattr(self, "_refitting", False):
            # 머리글 QSS 가 바뀌면 머리글 높이가 바뀌고 → 세로 막대가 생기거나 없어져 → 보이는 폭이 달라진다. 표 크기는
            # 그대로라 resizeEvent 가 안 와서, 옛 폭으로 맞춘 채 남았다(78 ③: 1264×480 랭커 비교 3px 가로 스크롤). 한 번 더.
            self.updateGeometries()
            if self.viewport().width() != avail:
                self._refitting = True
                try:
                    self._fit()
                finally:
                    self._refitting = False
                return
        if self._stacked_cols:   # 글꼴이 줄면 글자 줄도 낮아진다 — 행 높이를 지금 글꼴로 다시
            self.verticalHeader().setDefaultSectionSize(TraitIconDelegate.row_height(self.fontMetrics()))
        widths = entry["widths"]
        total = sum(widths.values())
        if total <= 0:
            return
        if avail > total:
            extra = avail - total
            for c, w in widths.items():
                self.setColumnWidth(c, w + int(extra * (w / total)))
        else:
            # 최소 글꼴로도 넘치면 열마다 둔 여유(PAD_SLACK)만큼은 깎아 맞춘다 — 글자
            # 폭은 안 건드리므로 안 잘린다. 1280 폭 실데이터 선수 지표가 9px 에서 1px
            # 넘쳐 가로 막대가 떴다. 그보다 많이 넘치면 가로 스크롤로 둔다.
            cut = 0
            over = total - avail
            if 0 < over <= self.PAD_SLACK * len(widths):
                cut = -(-over // len(widths))
            for c, w in widths.items():
                self.setColumnWidth(c, w - cut)


class PairBox(QWidget):
    """표 둘을 나란히 — 둘 다 기본 글꼴로 들어갈 폭이 안 되면 위아래로 쌓는다.

    나란히인 채 좁아지면 FitTableWidget 이 글꼴을 MIN_FONT_PX 까지 줄이고도 넘쳐 가로 스크롤이 떴다(75 — 1280×720 실제
    창 · 메타 분석 › 하루 승률 팀컬러 표 67px · offscreen 은 글꼴 폭이 달라 test_window_size 가 놓쳤다). 판정은 지금
    글꼴이 아니라 기본 글꼴 폭(base_width)이라 쌓은 뒤 넓어진 표가 다시 나란히로 되돌리지 않는다(왔다 갔다 없음)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._tables: list[FitTableWidget] = []

    def add(self, layout, table: FitTableWidget) -> None:
        self._box.addLayout(layout, 1)
        self._tables.append(table)

    def need_width(self) -> int:
        return sum(t.base_width() for t in self._tables) + self._box.spacing() * max(0, len(self._tables) - 1)

    def stacked(self) -> bool:
        return self._box.direction() == QBoxLayout.Direction.TopToBottom

    def relayout(self) -> None:
        """표 내용이 바뀐 뒤에도 부른다 — 폭은 내용(글자 길이)에 달렸다."""
        want = (QBoxLayout.Direction.LeftToRight if self.width() >= self.need_width()
                else QBoxLayout.Direction.TopToBottom)
        if self._box.direction() != want:
            self._box.setDirection(want)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.relayout()


class RowBorderDelegate(QStyledItemDelegate):
    """선택한 행 전체를 셀별 네모가 아니라 하나로 이어진 테두리로 감싼다.

    QSS의 QTableWidget::item:selected 는 셀 하나하나에 테두리를 그려서
    SelectRows 로 여러 칸이 선택돼도 칸마다 따로 박스가 생겼다 — 그래서
    기본 선택 배경/테두리는 죽이고(State_Selected 플래그를 지워서 그리게 함)
    여기서 첫 칸엔 왼쪽 변, 마지막 칸엔 오른쪽 변, 모든 칸에 위아래 변을
    같은 색으로 그려 이어붙인다.
    """

    def paint(self, painter, option, index) -> None:
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        opt = option
        if selected:
            from PySide6.QtWidgets import QStyleOptionViewItem
            opt = QStyleOptionViewItem(option)
            opt.state &= ~QStyle.StateFlag.State_Selected
        super().paint(painter, opt, index)
        if not selected:
            return
        painter.save()
        painter.setPen(QPen(QColor(T.ACCENT), 1))
        rect = option.rect.adjusted(0, 0, -1, -1)
        table = self.parent()
        last_col = table.columnCount() - 1 if table is not None else index.column()
        painter.drawLine(rect.topLeft(), rect.topRight())
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        if index.column() == 0:
            painter.drawLine(rect.topLeft(), rect.bottomLeft())
        if index.column() == last_col:
            painter.drawLine(rect.topRight(), rect.bottomRight())
        painter.restore()


class DivisionBandDelegate(RowBorderDelegate):
    """등급 칸 왼쪽 3px 띠(110 B2) — 색은 칸의 그림 키(등급 배지 CDN 번호 · ICON_KEY_ROLE)로 theme.division_band 에서 찾는다.
    키를 모르거나 범위 밖이면 띠가 없다(칸 모양은 그대로). 선택한 줄 테두리는 부모가 그린 뒤 그 위에 얹는다."""
    BAND_W = 3

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        col = T.division_band(index.data(ICON_KEY_ROLE))
        if col:
            r = option.rect
            painter.fillRect(r.left(), r.top(), self.BAND_W, r.height(), QColor(col))


class BoldColumnDelegate(RowBorderDelegate):
    """그 열 글자를 굵게(65 M9 선수 지표 승률) — 칸에 글꼴을 박으면 FitTableWidget 이 글꼴을 줄일 때 그 칸만 큰 채로 남아
    잘린다(1280 폭 실측). 대리자는 그릴 때마다 표의 지금 글꼴에서 굵게 한다. 폭(sizeHint)은 보통 글꼴로 알린다 —
    _measure_pad 가 열마다 잰 여백 중 가장 큰 값을 모든 열에 쓰므로 굵은 만큼은 쓰는 쪽이 그 열에만 여백으로 준다."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plain = False

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if not self._plain:
            option.font.setBold(True)

    def sizeHint(self, option, index):
        self._plain = True
        try:
            return super().sizeHint(option, index)
        finally:
            self._plain = False


SPARK_ROLE = Qt.ItemDataRole.UserRole + 4   # 평점 칸의 최근 평점 목록(88 Q1) — 칸에 붙여 정렬해도 행을 따라간다


class SparkDelegate(RowBorderDelegate):
    """평점 칸 글자 왼쪽에 최근 평점 꺾은선(88 Q1). 자리는 Qt 의 그림 자리(decoration)를 빌려 비운다 — 글자 위치·
    정렬·줄무늬 바탕은 Qt 가 그대로 그린다. 폭(sizeHint)은 그림 자리 없이 알린다(_measure_pad 가 모든 열에 같은 여백을
    쓰므로 — GradeBadgeDelegate 와 같은 이유). 그 열에 더할 폭은 extra_width 가 Qt 에 물어 준다.
    눈금은 config.Q1_SPARK_LO~HI 고정 · 점이 둘 미만이면 자리만 비운다(줄마다 글자 위치가 같게)."""

    def __init__(self, parent=None, width: int = config.Q1_SPARK_W):
        super().__init__(parent)
        self.spark_w = width
        self._plain = False
        self.last_color: str | None = None   # 마지막에 그린 선 색 — 테스트가 읽는다(143 6)

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if not self._plain:
            option.features |= QStyleOptionViewItem.ViewItemFeature.HasDecoration
            option.decorationSize = QSize(self.spark_w, max(1, option.fontMetrics.height()))
            option.decorationAlignment = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft

    def sizeHint(self, option, index):
        self._plain = True
        try:
            return super().sizeHint(option, index)
        finally:
            self._plain = False

    def extra_width(self, table, col: int) -> int:
        """그 열에 더할 폭 — 그림 자리를 넣었을 때와 뺐을 때 Qt 가 내는 칸 폭 차이(간격 상수를 박지 않는다)."""
        if table.rowCount() == 0:
            return self.spark_w
        index = table.model().index(0, col)
        opt = QStyleOptionViewItem()
        opt.initFrom(table.viewport())
        opt.font = table.font()
        opt.fontMetrics = QFontMetrics(table.font())
        plain = self.sizeHint(opt, index).width()
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, index)
        style = table.style()
        full = style.sizeFromContents(QStyle.ContentsType.CT_ItemViewItem, o, QSize(), table).width()
        return max(self.spark_w, full - plain)

    @staticmethod
    def points(values, rect: QRectF) -> list[QPointF]:
        """평점들 → rect 안 점(왼쪽이 옛것). 눈금 밖 값은 끝에 붙인다. 테스트가 읽는다."""
        if len(values) < 2:
            return []
        lo, hi = config.Q1_SPARK_LO, config.Q1_SPARK_HI
        step = rect.width() / (len(values) - 1)
        out = []
        for i, v in enumerate(values):
            f = (min(hi, max(lo, v)) - lo) / (hi - lo)
            out.append(QPointF(rect.left() + i * step, rect.bottom() - f * rect.height()))
        return out

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        values = index.data(SPARK_ROLE)
        if not values:
            return
        r = self.deco_rect(option, index)
        pts = self.points(list(values), r)
        if not pts:
            return
        col = self.line_color(list(values))
        self.last_color = col
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(col), 1.5))
        painter.drawPolyline(QPolygonF(pts))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(col))
        painter.drawEllipse(pts[-1], 2.0, 2.0)   # 가장 최근 판
        painter.restore()

    def deco_rect(self, option, index) -> QRectF:
        """글자 왼쪽 그림 자리(Qt 가 decoration 으로 비워 둔 곳) — 높이는 줄 높이의 절반 안팎."""
        o = QStyleOptionViewItem(option)
        self.initStyleOption(o, index)
        table = self.parent()
        style = table.style() if table is not None else QApplication.style()
        r = QRectF(style.subElementRect(QStyle.SubElement.SE_ItemViewItemDecoration, o, table))
        h = min(r.height(), max(8.0, option.rect.height() * 0.45))
        return QRectF(r.left() + 1, r.center().y() - h / 2, r.width() - 2, h)

    @staticmethod
    def trend(values) -> int:
        """143 6 — 뒤 절반 평균 − 앞 절반 평균이 config.SPARK_TREND_GAP 이상이면 1(오름) · −그 값 이하면 −1(내림) · 아니면 0.
        점이 SPARK_TREND_MIN_N 보다 적으면 0. 홀수면 가운데 판은 양쪽 다 안 센다."""
        if len(values) < config.SPARK_TREND_MIN_N:
            return 0
        h = len(values) // 2
        d = sum(values[-h:]) / h - sum(values[:h]) / h
        return 1 if d >= config.SPARK_TREND_GAP else -1 if d <= -config.SPARK_TREND_GAP else 0

    def line_color(self, values) -> str:
        return {1: T.CHART_UP, -1: T.CHART_DOWN}.get(self.trend(values), T.CHART_LINE)


PIP_ROLE = Qt.ItemDataRole.UserRole + 5   # 143 2 — (백분위 | None, 색 갈래 1 좋음 · −1 나쁨 · 0 중립) · 칸에 붙여 정렬해도 행을 따라간다
PIP_N = 5                                 # 칸 수 — 백분위 20 단위


def pip_count(pct: float | None) -> int:
    """백분위 → 채운 칸 수(0~PIP_N). 0~20 미만이 1칸 … 80 이상이 5칸 · 모르면 0."""
    if pct is None:
        return 0
    return min(PIP_N, int(pct // (100 / PIP_N)) + 1)


class PipDelegate(SparkDelegate):
    """[분포 대비] 백분위 칸 글자 왼쪽에 5칸 막대(143 2). 자리 잡기는 평점 꺾은선과 같다(그림 자리를 빌린다).
    채운 칸 색은 칸 데이터의 갈래 — 좋음·나쁨은 habits.dist_tone 이 정한다(색 지표 셋이 양 끝일 때만)."""

    GAP = 2.0

    def __init__(self, parent=None, width: int = config.Q1_SPARK_W):
        super().__init__(parent, width)
        self.last_fill: str | None = None   # 테스트가 읽는다

    @staticmethod
    def fill_color(tone: int) -> str:
        return {1: T.GOOD_FILL, -1: T.BAD_FILL}.get(tone, T.CHART_NEUTRAL)

    def paint(self, painter, option, index) -> None:
        RowBorderDelegate.paint(self, painter, option, index)
        data = index.data(PIP_ROLE)
        if not data:
            return
        pct, tone = data
        r = self.deco_rect(option, index)
        h = min(r.height(), 8.0)
        w = (r.width() - self.GAP * (PIP_N - 1)) / PIP_N
        filled = pip_count(pct)
        fill = self.fill_color(tone)
        self.last_fill = fill
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(PIP_N):
            painter.setBrush(QColor(fill if i < filled else T.PANEL_2))
            painter.drawRoundedRect(QRectF(r.left() + i * (w + self.GAP), r.center().y() - h / 2, w, h), 1.5, 1.5)
        painter.restore()


class NoScrollComboBox(QComboBox):
    """휠 스크롤로 값이 바뀌는 사고 방지."""

    def wheelEvent(self, e):
        e.ignore()

    def paintEvent(self, e):
        # QSS 로 ::drop-down 을 꾸미면 Fusion 이 화살표를 안 그린다 — 직접 그린다.
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(T.TEXT_DIM if self.isEnabled() else T.BORDER), 1.6))
        cx, cy = self.width() - 14, self.height() / 2
        p.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2),
                        QPointF(cx + 4, cy - 2)])
        p.end()


class NoScrollSpinBox(QSpinBox):
    """휠 스크롤로 값이 바뀌는 사고 방지(NoScrollComboBox 와 같은 까닭 — 57 K1 경기 수 직접 지정)."""

    def wheelEvent(self, e):
        e.ignore()


class SortableItem(QTableWidgetItem):
    """숫자 열을 문자열로 정렬하면 '10'이 '9'보다 앞에 온다.

    Qt 기본 정렬은 DisplayRole 문자열 비교라, 표시용 문자열("46.0%")과
    정렬용 값(46.0)을 분리해서 비교를 직접 한다.
    """

    def __init__(self, text: str, sort_key=None):
        super().__init__(text)
        self._key = sort_key
        # 표본이 작아 흐린 행 — 어느 열·어느 방향으로 정렬해도 맨 아래로(2.2.1 팀컬러 표: 상대 2명 +25%p 가 맨 위로 오지 않게).
        # Qt 는 내림차순을 같은 비교를 뒤집어(other < self) 쓰므로 지금 방향을 머리글에서 읽어 맞춘다
        self.sink = False

    def __lt__(self, other):
        if isinstance(other, SortableItem) and self.sink != other.sink:
            table = self.tableWidget()
            desc = table is not None and \
                table.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
            return self.sink if desc else other.sink
        if isinstance(other, SortableItem) and self._key is not None \
                and getattr(other, "_key", None) is not None:
            return self._key < other._key
        return qt_item_less(self, other)


_COLLATOR: QCollator | None = None


def qt_item_less(a: QTableWidgetItem, b: QTableWidgetItem) -> bool:
    """Qt 기본 비교(`QTableWidgetItem::operator<`)를 파이썬으로 — PySide6 에선 `super().__lt__` 가 파이썬 쪽
    `__lt__` 로 되돌아와 무한 재귀(프로세스째 죽는다 · 73단계 F7).

    Qt 는 DisplayRole 을 **시스템 로캘의 QCollator** 로 비교한다(코드 단위 비교가 아니다 — "a" < "A" · 이모지 < "가").
    2026-11-01 PyQt6 6.11 실측: 23개 글자 모든 쌍에서 `QCollator(QLocale.system())` 와 불일치 0 · `QLocale.setDefault`
    는 안 탄다(그래서 `QCollator()` 가 아니라 system). 순서는 `tests/test_sort_golden.py`(PyQt6 로 뜬 골든)가 지킨다.
    빈 값(None)은 Qt 처럼 맨 뒤 · 둘 다 숫자면 숫자로(앱은 늘 글자라 안 닿는 길)."""
    global _COLLATOR
    v1, v2 = a.data(Qt.ItemDataRole.DisplayRole), b.data(Qt.ItemDataRole.DisplayRole)
    if v1 is None:
        return False
    if v2 is None:
        return True
    if isinstance(v1, (int, float)) and isinstance(v2, (int, float)):
        return v1 < v2
    if _COLLATOR is None:
        _COLLATOR = QCollator(QLocale.system())
    return _COLLATOR.compare(str(v1), str(v2)) < 0


_COUNT_NUM = re.compile(r"[0-9][0-9,]*(?:\.[0-9]+)?")


def count_number(text: str) -> tuple[re.Match, float] | None:
    """글 안 첫 숫자(쉼표·소수 포함) → (자리, 값). 없으면 None. 앞 부호(+ −)는 자리 밖 글로 남는다."""
    m = _COUNT_NUM.search(text or "")
    if m is None:
        return None
    return m, float(m.group(0).replace(",", ""))


def count_text(final: str, num: tuple[re.Match, float], v: float) -> str:
    """올라가는 중의 글 — final 의 숫자 자리만 v 로(같은 소수 자릿수 · 쉼표를 썼으면 쉼표)."""
    m, _ = num
    raw = m.group(0)
    digits = len(raw.split(".")[1]) if "." in raw else 0
    body = f"{v:,.{digits}f}" if "," in raw else f"{v:.{digits}f}"
    return final[:m.start()] + body + final[m.end():]


class StatCard(QFrame):
    """숫자 카드(P5) — 작은 라벨 → 큰 숫자 → 흐린 보조 줄 → 변화(▲▼). 보조·변화는 비어 있으면 숨는다."""

    def __init__(self, title: str, color: str = T.TEXT):
        super().__init__()
        self.setStyleSheet(
            f"QFrame {{ background: {T.PANEL}; border: 1px solid {T.CARD_BORDER};"
            f" border-radius: {T.RADIUS_CARD}px; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(4)

        self.cap = QLabel(title)
        cf = QFont()
        cf.setPixelSize(T.PX_S)
        self.cap.setFont(cf)
        self.cap.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")

        self.value = QLabel("-")
        f = QFont()
        f.setPointSize(T.PT_2XL)
        f.setBold(True)
        self.value.setFont(f)
        self.value.setStyleSheet(f"color: {color}; border: none;")

        self.sub = QLabel()
        self.sub.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")
        self.sub.hide()
        self.delta = QLabel()
        self.delta.setTextFormat(Qt.TextFormat.RichText)
        self.delta.setStyleSheet("border: none;")
        self.delta.hide()

        for lb in (self.cap, self.value, self.sub, self.delta):
            v.addWidget(lb)
        v.addStretch(1)

    def set(self, text: str) -> None:
        """큰 숫자 — 숫자가 든 글이면 앞 값에서 새 값까지 짧게 올라간다(86 C3). 끝엔 받은 글자 그대로라 쉼표·소수·단위가
        안 틀어진다. 숫자가 없는 글("—")·같은 값·안 보이는 카드·config.UI_ANIMATE 꺼짐이면 바로 쓴다."""
        anim = getattr(self, "_anim", None)
        if anim is not None:
            anim.stop()
            self._anim = None
            self.value.setMinimumWidth(0)
        old = count_number(self.value.text())
        new = count_number(text)
        if (not config.UI_ANIMATE or new is None or not self.isVisible()
                or (old is not None and old[1] == new[1])):
            self.value.setText(text)
            return
        start = old[1] if old is not None else 0.0
        # 도는 동안 글 폭이 자릿수 따라 흔들려 옆 카드가 들썩이지 않게 시작·끝 중 넓은 폭을 먼저 잡는다
        # (끝 글자만 재면 줄어드는 값 — 1,234 → 98 — 은 도는 중 글이 더 넓어 들썩인다)
        fm = self.value.fontMetrics()
        self.value.setMinimumWidth(max(fm.horizontalAdvance(text), fm.horizontalAdvance(count_text(text, new, start))))
        anim = QVariantAnimation(self)
        anim.setStartValue(float(start))
        anim.setEndValue(float(new[1]))
        anim.setDuration(config.UI_ANIMATE_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda v, t=text, n=new: self.value.setText(count_text(t, n, float(v))))
        anim.finished.connect(lambda t=text: self._anim_done(t))
        self._anim = anim
        # 다 돌거나 멈추면 스스로 지운다 — 부모(카드)에 매달린 채 남으면 새로 그릴 때마다 하나씩 쌓인다
        anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _anim_done(self, text: str) -> None:
        self._anim = None
        self.value.setText(text)
        self.value.setMinimumWidth(0)

    def set_sub(self, text: str) -> None:
        self.sub.setText(text)
        self.sub.setVisible(bool(text))

    def set_delta(self, v: float | None, base: float | None, unit: str = "%p", label: str = "",
                  digits: int = 1, neutral: bool = False, lower_better: bool = False) -> None:
        """기준(base) 대비 변화 줄 — 둘 중 하나라도 없으면 숨긴다. label 은 뒤에 붙는 흐린 말("평균 대비").
        neutral = 오르내림에 좋고 나쁨이 없는 값(구단가치·점유율 — 67 R2) — ▲▼ 만, 색은 흐림.
        lower_better = 낮을수록 좋은 값(실점 — 67 R11 구단주 비교) — ▲▼ 는 그대로, 좋음·나쁨 색만 뒤집는다."""
        if v is None or base is None:
            self.delta.setText("")
            self.delta.setProperty("delta_color", None)
            self.delta.hide()
            return
        text, color = delta_text(v, base, unit, digits)
        if neutral:
            color = T.TEXT_DIM
        elif lower_better:
            color = {T.GOOD: T.BAD, T.BAD: T.GOOD}.get(color, color)
        self.delta.setText(f"<span style='color:{color}'>{text}</span>"
                           + (f" <span style='color:{T.TEXT_DIM}'>{label}</span>" if label else ""))
        self.delta.setProperty("delta_color", color)
        self.delta.show()

    def set_title(self, title: str) -> None:
        self.cap.setText(title)

    def set_color(self, color: str) -> None:
        """연승/연패처럼 값에 따라 색이 바뀌어야 하는 카드용."""
        self.value.setStyleSheet(f"color: {color}; border: none;")


class RankerCard(QFrame):
    """감독모드 랭커 카드 — 수치 중심 대시보드형.

    순위·구단가치·점수는 넥슨 API 가 주지 않는다(엔드포인트 자체가 없다.
    존재하지 않는 경로도 같은 400 을 뱉는 것으로 확인). 칸은 두되 값은
    NA 로 남기고 각주로 이유를 밝힌다 — 지어낸 숫자를 넣지 않는다.

    큰 숫자를 타일로 나열해 게임 레벨업 화면처럼. 타일 순서: 순위 · 점수 순으로 눈에 먼저
    들어오게, 전적·구단가치는 아래.
    """

    ROWS = ["순위", "전적", "구단가치", "점수"]
    TILE_ORDER = ["순위", "점수", "전적", "구단가치"]

    def __init__(self):
        super().__init__()
        self.setStyleSheet(
            f"QFrame {{ background: {T.PANEL}; border: 1px solid {T.CARD_BORDER};"
            f" border-radius: {T.RADIUS_CARD}px; }}")
        self.setMaximumWidth(720)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self._head = QFrame()
        head_v = QVBoxLayout(self._head)
        head_v.setContentsMargins(12, 12, 12, 12)
        head_v.setSpacing(4)

        self._head_name = QLabel("-")
        # 늘 서식 글 — 초록 머리 줄엔 태그가 없어 자동 판정이 일반 글로 읽고 &nbsp; 를 그대로 찍었다(95 ~ 3.20.1)
        self._head_name.setTextFormat(Qt.TextFormat.RichText)
        nf = QFont()
        nf.setBold(True)
        nf.setPointSize(T.PT_XL)
        self._head_name.setFont(nf)
        self._head_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._head_name.setStyleSheet("border: none;")
        head_v.addWidget(self._head_name)

        grade_row = QHBoxLayout()
        grade_row.setSpacing(8)
        grade_row.addStretch(1)
        self._head_grade = QLabel("-")
        gf = QFont()
        gf.setBold(True)
        gf.setPointSize(T.PT_4XL)
        self._head_grade.setFont(gf)
        self._head_grade.setStyleSheet("border: none;")
        grade_row.addWidget(self._head_grade)
        self._head_badge = QLabel()
        self._head_badge.setFixedSize(32, 32)
        self._head_badge.setScaledContents(True)
        self._head_badge.setStyleSheet("border: none; background: transparent;")
        grade_row.addWidget(self._head_badge)
        grade_row.addStretch(1)
        head_v.addLayout(grade_row)

        # 내 팀컬러 엠블럼 · 주 포메이션(40단계) — 이미 아는 값에 그림만. 없으면 이 줄 전체가 숨는다
        self._head_icons = QWidget()
        icons_h = QHBoxLayout(self._head_icons)
        icons_h.setContentsMargins(0, 0, 0, 0)
        icons_h.setSpacing(8)
        icons_h.addStretch(1)
        self._head_emblem = QLabel()
        self._head_pitch = QLabel()
        for lb in (self._head_emblem, self._head_pitch):
            lb.setStyleSheet("border: none; background: transparent;")
            lb.setVisible(False)
            icons_h.addWidget(lb)
        icons_h.addStretch(1)
        self._head_icons.setStyleSheet("border: none; background: transparent;")
        self._head_icons.setVisible(False)
        head_v.addWidget(self._head_icons)

        # 역대 최고 등급(1.2.1) — 타일이 아니라 머리 아래 한 줄. 랭커/비랭커 두 모드 모두 같은 자리에 보이고
        # (set_mode 가 숨기지 않는다) 값이 없으면 이 줄만 숨긴다.
        self._head_best = QLabel("")
        self._head_best.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._head_best.setVisible(False)
        self._head_best.setToolTip("감독모드에서 올라가 본 가장 높은 티어(시즌과 무관)와\n"
                                   "그 티어에 가장 최근에 올라선 날입니다. 넥슨 공식 기록입니다.")
        head_v.addWidget(self._head_best)

        v.addWidget(self._head)

        grid = QGridLayout()
        grid.setContentsMargins(24, 24, 24, 8)
        grid.setSpacing(16)
        self._vals: dict[str, QLabel] = {}
        self._caps: dict[str, QLabel] = {}
        self._rows: dict[str, tuple[QWidget, QLabel]] = {}
        for i, name in enumerate(self.TILE_ORDER):
            r, col = divmod(i, 2)
            tile = QFrame()
            tile.setStyleSheet(
                f"QFrame {{ background: {T.PANEL_2}; border-radius: {T.RADIUS_CTRL}px; }}")
            tv = QVBoxLayout(tile)
            tv.setContentsMargins(20, 20, 20, 20)
            tv.setSpacing(4)

            cap = QLabel(name)
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            capf = QFont()
            capf.setPointSize(T.PT_XL)
            cap.setFont(capf)
            cap.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")
            tv.addWidget(cap)
            self._caps[name] = cap

            val = FitLabel(NA, base_pt=T.PT_TITLE, min_pt=T.PT_XL)
            val.setAlignment(Qt.AlignmentFlag.AlignCenter)
            val.setStyleSheet(f"color: {T.TEXT}; border: none;")
            val.setSizePolicy(QSizePolicy.Policy.Expanding,
                              QSizePolicy.Policy.Preferred)
            tv.addWidget(val)

            grid.addWidget(tile, r, col)
            self._vals[name] = val
            self._rows[name] = (tile, val)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)

        self.note = QLabel("")
        self.note.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.note.setStyleSheet(
            f"color: {T.TEXT_DIM}; border: none; padding: 2px 14px 10px;"
            f" font-size: {T.PX_M}px;")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        self.set_mode(False)  # 기본은 랭커 아님 — 확인되면 켠다

    def set_mode(self, is_ranker: bool, grade_name: str = "") -> None:
        """챔피언스 이상(랭커)일 때만 순위·구단가치·점수 타일을 보여준다.

        그 아래 등급은 애초에 넥슨 데이터센터 랭킹(1만 위)에 거의 안 잡히고
        값도 의미가 약해서, 카드 자체를 '랭커 카드'가 아니라 수수한 프로필로
        보이게 헤더 스타일까지 바꾼다. 헤더에는 현재 등급명만 보여준다.
        """
        text = grade_name or ("감독모드 랭커" if is_ranker else "구단주 정보")
        self._head_grade.setText(text)
        if is_ranker:
            self._head.setStyleSheet(
                f"QFrame {{ background: {T.PRIMARY}; border: none;"
                f" border-top-left-radius: {T.RADIUS_CARD}px; border-top-right-radius: {T.RADIUS_CARD}px; }}")
            self._head_name.setStyleSheet(f"color: {T.ON_PRIMARY}; border: none;")
            self._head_grade.setStyleSheet(f"color: {T.ON_PRIMARY}; border: none;")
            self._head_best.setStyleSheet(f"color: {T.ON_PRIMARY}; border: none;")
        else:
            self._head.setStyleSheet(
                f"QFrame {{ background: {T.PANEL_2}; border: none;"
                f" border-top-left-radius: {T.RADIUS_CARD}px; border-top-right-radius: {T.RADIUS_CARD}px; }}")
            self._head_name.setStyleSheet(f"color: {T.TEXT}; border: none;")
            self._head_grade.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")
            self._head_best.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")
        for name in ("순위", "구단가치", "점수"):
            tile, _ = self._rows[name]
            tile.setVisible(is_ranker)

    def set_name(self, text: str, level=None) -> None:
        """헤더 안 이름·레벨 줄 — level 을 주면 "Lv.N" 을 게임 랭킹처럼 레벨 색으로(95). 초록 머리(랭커)에선 머리 글자색 그대로."""
        if level is None:
            self._head_name.setText(html.escape(text))
            return
        lv = html.escape(f"Lv.{level}")
        if self._head_name.styleSheet().startswith(f"color: {T.ON_PRIMARY}"):
            self._head_name.setText(f"{html.escape(text)}&nbsp;&nbsp;{lv}")
        else:
            self._head_name.setText(f"{html.escape(text)}&nbsp;&nbsp;<span style='color:{T.LEVEL}'>{lv}</span>")

    def set_best(self, text: str | None) -> None:
        """역대 최고 등급 줄 — 없으면(None·빈 글자) 숨긴다."""
        self._head_best.setText(text or "")
        self._head_best.setVisible(bool(text))

    def _sync_icons_row(self) -> None:
        self._head_icons.setVisible(not self._head_emblem.isHidden() or not self._head_pitch.isHidden())

    def set_formation(self, pixmap: QPixmap | None, tip: str = "") -> None:
        """주 포메이션 작은 축구장. 그림이 없으면(None·빈 그림) 숨긴다."""
        ok = pixmap is not None and not pixmap.isNull()
        if ok:
            self._head_pitch.setPixmap(pixmap)
        else:
            self._head_pitch.clear()
        self._head_pitch.setToolTip(tip if ok else "")
        self._head_pitch.setVisible(ok)
        self._sync_icons_row()

    def set_emblem(self, path: str | None, tip: str = "") -> None:
        """내 팀컬러 엠블럼(받은 파일 경로). 없거나 깨졌으면 숨긴다 — 글자 자리는 두지 않는다(이름은 다른 화면에 있다)."""
        pm = QPixmap(path) if path else QPixmap()
        ok = not pm.isNull()
        if ok:
            h = config.EMBLEM_HEAD_PX
            self._head_emblem.setPixmap(pm.scaledToHeight(h, Qt.TransformationMode.SmoothTransformation))
        else:
            self._head_emblem.clear()
        self._head_emblem.setToolTip(tip if ok else "")
        self._head_emblem.setVisible(ok)
        self._sync_icons_row()

    def set_badge(self, pixmap_path: str | None) -> None:
        """등급 옆 배지 아이콘. 못 받아왔으면(경로 없음) 그냥 비워 둔다."""
        if pixmap_path:
            self._head_badge.setPixmap(QPixmap(pixmap_path))
            self._head_badge.setVisible(True)
        else:
            self._head_badge.clear()
            self._head_badge.setVisible(False)

    def set(self, name: str, text: str, color: str = T.TEXT) -> None:
        lb = self._vals[name]
        lb.setText(text)
        lb.setStyleSheet(f"color: {color}; border: none;")

    def set_caption(self, name: str, extra: str = "") -> None:
        """타일 제목 줄 — "전적 · 46.7%". 큰 값 줄에 덧붙이면 가장 작은 글씨로도 길어 카드 최소 폭이 대시보드를
        넘겼다(2026-11-09 실데이터: "6802승 1061무 6687패 (46.7%)" 300px → 1280×720 에서 20px 잘림)."""
        self._caps[name].setText(f"{name} · {extra}" if extra else name)


def formation_key(formation: str) -> str:
    """"4-1-2-3-0"(내 경기 · 0 줄 포함 고정 5줄)과 "4-1-2-3"(랭커 · 줄 수가 바뀜)을 같은 모양으로 — 0 줄은 버린다.
    그릴 수 없으면 ""."""
    parts = str(formation or "").split("-")
    if len(parts) < 2 or not all(x.isdigit() for x in parts):   # "4-2-3-1 계열"·"모름" 같은 글자는 모양이 아니다
        return ""
    lines = [int(x) for x in parts if int(x) > 0]
    return "-".join(str(n) for n in lines) if lines else ""


def formation_pixmap(formation: str, px: int | None = None, dpr: float | None = None, positions=()) -> QPixmap:
    """작은 축구장 — 포메이션 줄마다 점. 수비 줄이 아래, 공격 줄이 위, 맨 아래 GK 한 점. 네트워크 없음 · 같은 모양이면 같은 캐시.
    positions(경기 자리 코드 — FormationStat.positions)를 주면 줄 인원을 고르게 펴지 않고 **그 자리**에 찍는다
    (core.PITCH_X · PITCH_Y). 자리를 모르는 길(랭커 포메이션 글자)은 줄 인원으로. 그릴 수 없는 글자("모름" 등)면 빈 QPixmap(isNull)."""
    from PySide6.QtGui import QGuiApplication, QPixmapCache
    key = formation_key(formation)
    if not key:
        return QPixmap()
    px = px or config.FORMATION_PX
    if dpr is None:
        screen = QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen is not None else 1.0
    spots = [c for c in positions if c in core.PITCH_X and c in core.PITCH_Y]
    if spots:
        return _formation_spots_pixmap(tuple(sorted(spots)), px, dpr)
    ck = f"formation:{key}:{px}:{dpr}"
    hit = QPixmapCache.find(ck)
    if hit is not None and not hit.isNull():
        return hit
    lines = [int(x) for x in key.split("-")]
    w = round(px * config.ICON_ASPECT.get("formation", 1.0))
    pm = QPixmap(round(w * dpr), round(px * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _formation_board(p, w, px)
    rows = len(lines) + 1                      # GK + 줄들
    r = max(1.1, px / 15)
    pad_y = r + 1.5
    for i in range(rows):
        count = 1 if i == 0 else lines[i - 1]  # i=0 은 GK(맨 아래), 그 위로 수비 → 공격
        y = px - pad_y - (px - 2 * pad_y) * i / max(1, rows - 1)
        color = T.FORMATION_LINE_COLORS[-1] if i == 0 else _formation_band_color(i - 1, len(lines))
        for j in range(count):
            _formation_dot(p, QPointF(w * (j + 1) / (count + 1), y), r, color, px)
    p.end()
    QPixmapCache.insert(ck, pm)
    return pm


FORMATION_SPREAD = 1.5   # 포메이션 아이콘의 가로 넓힘(가운데 0.5 에서) — 1.0 이면 큰 축구장과 같은 좌표


def _formation_band_color(i: int, n: int) -> str:
    """줄 인원 그림의 i 번째 줄(0 = 수비) 색 — 줄이 n 개면 수비~공격 다섯 띠에 고르게 놓는다(4줄 = 수비·수미·공미·공격).
    랭커 포메이션 글자는 빈 줄(0)을 안 싣고 내 경기와 같은 키를 쓰므로 정확한 띠를 모른다 — 그림 속 높이를 따른다."""
    bands = len(T.FORMATION_LINE_COLORS) - 1          # GK 뺀 다섯
    k = 0 if n <= 1 else round(i * (bands - 1) / (n - 1))
    return T.FORMATION_LINE_COLORS[bands - 1 - min(bands - 1, k)]


def _formation_board(p: QPainter, w: float, h: float) -> None:
    """작은 축구장 판 — 위→아래 그라데이션, 클 때만(config.FORMATION_LINES_FROM_PX) 테두리·하프라인·센터서클·두 박스."""
    from PySide6.QtGui import QLinearGradient
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor(T.FORMATION_PITCH_TOP))
    g.setColorAt(1, QColor(T.FORMATION_PITCH_BOTTOM))
    rad = max(2.0, w * 0.08)
    p.setBrush(g)
    if h < config.FORMATION_LINES_FROM_PX:
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(0, 0, w, h), rad, rad)
        return
    line = QColor(T.FORMATION_LINE)
    thick = max(0.8, w / 60)
    p.setPen(QPen(line, thick))
    p.drawRoundedRect(QRectF(thick / 2, thick / 2, w - thick, h - thick), rad, rad)
    p.drawLine(QPointF(0, h / 2), QPointF(w, h / 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(line, thick / 2))
    p.drawEllipse(QPointF(w / 2, h / 2), w * 0.11, w * 0.11)
    bw, bh = w * 0.6, h * 0.156
    p.drawRect(QRectF((w - bw) / 2, 0, bw, bh))
    p.drawRect(QRectF((w - bw) / 2, h - bh, bw, bh))


def _formation_dot(p: QPainter, at: QPointF, r: float, color: str, h: float) -> None:
    """점 하나 — 테두리(검정 40%)는 선과 같이 큰 그림에서만. 표 칸(r 1.3px)에선 테두리가 점 색을 덮는다."""
    if h < config.FORMATION_LINES_FROM_PX:
        p.setPen(Qt.PenStyle.NoPen)
    else:
        p.setPen(QPen(QColor(T.FORMATION_DOT_EDGE), max(0.4, r * 0.12)))
    p.setBrush(QColor(color))
    p.drawEllipse(at, r, r)


def _formation_spots_pixmap(spots: tuple, px: int, dpr: float) -> QPixmap:
    """formation_pixmap 의 자리 그림 — 점마다 그 자리 좌표(위 = 최전방) · 색은 그 자리의 줄(core.PITCH_ROWS). 같은 자리 묶음이면 같은 캐시."""
    from PySide6.QtGui import QPixmapCache
    ck = f"formation-spots:{','.join(map(str, spots))}:{px}:{dpr}"
    hit = QPixmapCache.find(ck)
    if hit is not None and not hit.isNull():
        return hit
    w = round(px * config.ICON_ASPECT.get("formation", 1.0))
    pm = QPixmap(round(w * dpr), round(px * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _formation_board(p, w, px)
    r = max(1.1, px / 15)
    pad = r + 1.5
    band = {c: i for i, (_, rng) in enumerate(core.PITCH_ROWS) for c in rng}
    for c in spots:
        # PITCH_X 는 큰 축구장(칩 폭)에 맞춘 값이라 작은 그림에선 RAM·CAM·LAM 이 한 덩이로 붙는다 — 가운데에서 넓힌다
        spread = min(1.0, max(0.0, 0.5 + (core.PITCH_X[c] - 0.5) * FORMATION_SPREAD))
        x = pad + (w - 2 * pad) * spread
        y = px - pad - (px - 2 * pad) * core.PITCH_Y[c] / core.PITCH_Y_MAX
        _formation_dot(p, QPointF(x, y), r, T.FORMATION_LINE_COLORS[band.get(c, len(core.PITCH_ROWS) - 1)], px)
    p.end()
    QPixmapCache.insert(ck, pm)
    return pm


NAME_ROLE = Qt.ItemDataRole.UserRole + 3   # 특성 칸의 이름(그림이 없을 때 대신 쓴다 · 툴팁과 같다)


class TraitIconDelegate(RowBorderDelegate):
    """특성 칸 — 넥슨 특성 그림, 아래에 %. 그림이 아직 없거나 못 받았으면(넥슨에 그림이 아예 없는 코드도 있다)
    그 자리에 이름을 줄여 쓴다.

    육각 판은 그림 안에 이미 들어 있다(종류별 금·회색까지 — 넥슨 페이지도 <img> 하나만 놓는다). 예전엔 그 뒤에 금·회색 육각을 또 깔아
    판이 이중으로 보였고 회색 그림이 금색 판에 얹히기도 했다(2026-11-04). 폭은 set_content_widths 의 그림 여백으로 준다
    (GradeBadgeDelegate 와 같은 이유: _measure_pad 가 한 열의 큰 힌트를 모든 열에 얹는다).
    RowBorderDelegate 를 상속해 선택 행 테두리가 이 칸에서 끊기지 않는다."""

    TOP, GAP, BOTTOM = 2, 2, 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.failed = 0   # 테스트가 읽는다 — 기록은 첫 번째만

    @classmethod
    def row_height(cls, fm: QFontMetrics) -> int:
        return cls.TOP + config.TRAIT_ICON_PX + cls.GAP + fm.height() + cls.BOTTOM

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        option.text = ""             # 글자·그림은 직접 그린다(기본 그리기는 배경·선택만)
        option.icon = QIcon()

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        try:
            self._draw(painter, option, index)
        except Exception as e:  # noqa: BLE001 — 칸 하나 그리기 실패로 표가 죽거나 로그가 불어나면 안 된다
            self.failed += 1
            if self.failed == 1:
                import crashlog
                crashlog.note("특성 칸 그리기", e)

    def pad_rect(self, option) -> QRectF:
        """그림이 들어가는 정사각형 — 칸 위쪽 가운데. 테스트가 글자와 겹치는지 잴 때도 쓴다."""
        s = config.TRAIT_ICON_PX
        r = option.rect
        return QRectF(r.x() + (r.width() - s) / 2, r.y() + self.TOP, s, s)

    def text_rect(self, option) -> QRectF:
        r = option.rect
        return QRectF(r.x(), r.y() + self.TOP + config.TRAIT_ICON_PX + self.GAP, r.width(), option.fontMetrics.height())

    def _draw(self, painter, option, index) -> None:
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        name = str(index.data(NAME_ROLE) or "")
        if not name:
            return                    # 빈 칸(줄 수가 모자란 열)
        box = self.pad_rect(option)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        pm = icon.pixmap(config.TRAIT_ICON_PX, config.TRAIT_ICON_PX) if isinstance(icon, QIcon) else QPixmap()
        if not pm.isNull():
            painter.drawPixmap(box.toRect(), pm)
        else:
            # 그림이 없으면 이름만 — 예전 판 위에 이름을 찍으면 이름이 판 밖으로 번져 겹쳐 보였다(일반 특성 8개 —
            # 코드 0·1·3·4·5·6·7·9 — 는 넥슨 CDN 에 그림이 아예 없다(403, 2026-10-11 실측) · 실화면에서 발견)
            small = QFont(option.font)
            small.setPixelSize(max(T.PX_FLOOR, small.pixelSize() - 3) if small.pixelSize() > 0 else T.PX_FLOOR_BADGE)
            painter.setFont(small)
            painter.setPen(QColor(T.TEXT_DIM))
            label = QFontMetrics(small).elidedText(name, Qt.TextElideMode.ElideRight, option.rect.width() - 4)
            painter.drawText(QRectF(option.rect.x(), box.y(), option.rect.width(), box.height()),
                             Qt.AlignmentFlag.AlignCenter, label)
        painter.setFont(option.font)
        painter.setPen(QColor(T.TEXT))
        painter.drawText(self.text_rect(option), Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


def grade_icon_style(grade: int) -> tuple:
    """강화 단계 → theme.GRADE_ICONS 한 줄(바탕, 글자, 위·왼쪽 테두리, 아래·오른쪽 테두리)."""
    for lo, *style in T.GRADE_ICONS:
        if grade >= lo:
            return tuple(style)
    return tuple(T.GRADE_ICONS[-1][1:])


GRADE_HOLO_FROM = 11
GRADE_BADGE_PAD = 6   # 표 밖 배지(줄 목록 칸 · GradeBadge)의 글자 좌우 여백
_grade_holo = {"pm": None}   # 넥슨 11~13강 바탕 그림(images.GRADE_HOLO_URL) — 받기 전·실패면 None 이고 theme 그러데이션으로 그린다


def set_grade_holo(path) -> bool:
    """받은 홀로그램 바탕 그림을 모든 강화 배지에 쓴다. 못 읽으면 그대로 두고 False."""
    pm = QPixmap(str(path)) if path else QPixmap()
    if pm.isNull():
        return False
    _grade_holo["pm"] = pm
    return True


def grade_holo() -> QPixmap | None:
    return _grade_holo["pm"]


def paint_grade_badge(painter, rect: QRectF, grade: int, font) -> None:
    """강화 배지 하나 — 넥슨 공지 꼴(사각 · 위·왼쪽 밝은 테두리). 1~10강은 넥슨 웹 CSS 색, 11~13강은 넥슨 바탕 그림.
    표 칸·줄 목록·축구장 카드가 전부 이것 하나로 그린다(3.6.1 까지는 화면마다 둥근 색 배지가 따로 있었다)."""
    stops, fg, light, dark = grade_icon_style(grade)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    for i, col in enumerate(stops):
        grad.setColorAt(i / (len(stops) - 1), QColor(col))
    painter.setBrush(grad)
    painter.setPen(QPen(QColor(dark), 1))
    painter.drawRoundedRect(rect, 1, 1)   # 공지 배지는 거의 직각
    holo = _grade_holo["pm"]
    if grade >= GRADE_HOLO_FROM and holo is not None:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(rect.adjusted(1, 1, -1, -1), holo, QRectF(holo.rect()))
    painter.setPen(QPen(QColor(light), 1))
    painter.drawLine(QPointF(rect.left() + 1, rect.top()), QPointF(rect.right() - 1, rect.top()))
    painter.drawLine(QPointF(rect.left(), rect.top() + 1), QPointF(rect.left(), rect.bottom() - 1))
    bold = QFont(font)
    bold.setBold(True)   # 공지 숫자는 굵다
    painter.setFont(bold)
    painter.setPen(QColor(fg))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(grade))
    painter.restore()


class GradeBadge(QWidget):
    """강화 배지 하나를 위젯으로 — 레이아웃 안에 글자 대신 놓는 자리(선수 카드 창 시세 칸)."""

    def __init__(self, grade: int, parent=None):
        super().__init__(parent)
        self.grade = int(grade)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{self.grade}강")
        self.setToolTip(f"{self.grade}강")

    def _bold(self) -> QFont:
        f = QFont(self.font())
        f.setBold(True)
        return f

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self._bold())
        return QSize(fm.horizontalAdvance(str(self.grade)) + 2 * GRADE_BADGE_PAD, fm.height() + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        sh = self.sizeHint()
        paint_grade_badge(p, QRectF(0.5, (self.height() - sh.height()) / 2 + 0.5, sh.width() - 1, sh.height() - 1),
                          self.grade, self.font())
        p.end()


class GradeStepDelegate(RowBorderDelegate):
    """강화 비용 '강화 단계' 칸 — "1강 → 2강" 글자를 넥슨 공지 꼴 번호 배지 둘과 화살표로 그린다.

    글자는 칸에 그대로 둔다: 열 폭 계산·잘림 검사·툴팁이 글자를 읽고, 배지 둘 + 화살표는 그 폭 안에 든다.
    읽을 수 없는 글자는 글자 그대로. 그리기 예외는 글자로 넘기고 한 번만 기록한다."""

    PAD_X, GAP, ARROW_W = 5, 4, 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.failed = 0  # 테스트가 읽는다 — 기록은 첫 번째만

    @staticmethod
    def grades_of(text) -> tuple[int, int] | None:
        m = re.fullmatch(r"(\d+)강 → (\d+)강", str(text or ""))
        return (int(m.group(1)), int(m.group(2))) if m else None

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if self.grades_of(index.data()) is not None:
            option.text = ""

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        grades = self.grades_of(index.data())
        if grades is None:
            return
        try:
            self._draw(painter, option, grades)
        except Exception as e:  # noqa: BLE001 — 칸 하나 그리기 실패로 표가 죽거나 로그가 불어나면 안 된다
            self.failed += 1
            if self.failed == 1:
                import crashlog
                crashlog.note("강화 단계 그리기", e)
            painter.save()
            painter.setPen(QColor(T.TEXT))
            painter.drawText(option.rect, Qt.AlignmentFlag.AlignCenter, str(index.data()))
            painter.restore()

    def _draw(self, painter, option, grades: tuple[int, int]) -> None:
        fm = QFontMetrics(option.font)
        bw, bh = fm.horizontalAdvance("13") + 2 * self.PAD_X, min(fm.height() + 2, option.rect.height() - 2)
        total = 2 * bw + 2 * self.GAP + self.ARROW_W
        x = option.rect.center().x() - total / 2 + 0.5
        y = option.rect.center().y() - bh / 2 + 0.5
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_grade_badge(painter, QRectF(x, y, bw, bh), grades[0], option.font)
        ax, cy = x + bw + self.GAP, y + bh / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(T.TEXT_DIM))
        painter.drawPolygon(QPolygonF([QPointF(ax, cy - 1.5), QPointF(ax + 4, cy - 1.5), QPointF(ax + 4, cy - 4),
                                       QPointF(ax + self.ARROW_W, cy), QPointF(ax + 4, cy + 4), QPointF(ax + 4, cy + 1.5), QPointF(ax, cy + 1.5)]))
        paint_grade_badge(painter, QRectF(ax + self.ARROW_W + self.GAP, y, bw, bh), grades[1], option.font)
        painter.restore()


class GradeBadgeDelegate(RowBorderDelegate):
    """선수 지표 '강화' 칸 — 숫자를 넥슨 공지 꼴 배지로(paint_grade_badge).

    RowBorderDelegate 를 상속한다: 표 전체에 걸린 선택 행 테두리가 이 칸에서 끊기지 않게.
    배지 여백(PAD)은 sizeHint 로 알리지 않는다 — FitTableWidget._measure_pad 가 열마다 잰 여백 중
    가장 큰 값 하나를 19열 전부에 쓰므로, 한 열만 키워도 표 전체가 넓어진다. 열 폭은 app_main 이
    app_main._grade_badges 로 이 열에만 준다(1.2.1 계획 검토 A · 쓰는 표는 MainWindow.GRADE_BADGE_COLUMNS).
    그리기 예외는 다시 그릴 때마다 되풀이되므로 글자만 그리는 쪽으로 넘기고 한 번만 기록한다."""

    PAD = 8  # 배지 안쪽 좌우 여백(px) — 열에 더할 폭은 2 × PAD

    def __init__(self, parent=None):
        super().__init__(parent)
        self.failed = 0  # 테스트가 읽는다 — 기록은 첫 번째만

    @staticmethod
    def grade_of(text) -> int | None:
        """칸 글자 → 배지로 그릴 강화(1 이상). "+5" 도 5(int 가 + 를 읽는다) · "3 → 5"(강화 변화)·"-"·0 은 None — 그 칸은 글자 그대로."""
        try:
            g = int(str(text or ""))
        except ValueError:
            return None
        return g if g >= 1 else None

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if self.grade_of(index.data()) is not None:
            option.text = ""  # 글자는 배지 안에 직접 그린다(기본 그리기는 배경·선택 테두리만)

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        g = self.grade_of(index.data())
        if g is None:
            return
        text = str(g)
        try:
            self._badge(painter, option, text)
        except Exception as e:  # noqa: BLE001 — 칸 하나 그리기 실패로 표가 죽거나 로그가 불어나면 안 된다
            self.failed += 1
            if self.failed == 1:
                import crashlog
                crashlog.note("강화 배지 그리기", e)
            painter.save()
            painter.setPen(QColor(T.TEXT))
            painter.drawText(option.rect, Qt.AlignmentFlag.AlignCenter, text)
            painter.restore()

    def _badge(self, painter, option, text: str) -> None:
        fm = QFontMetrics(option.font)
        w = fm.horizontalAdvance(text) + 2 * self.PAD
        h = min(fm.height() + 4, option.rect.height() - 4)
        r = option.rect
        paint_grade_badge(painter, QRectF(r.x() + (r.width() - w) / 2, r.y() + (r.height() - h) / 2, w, h), int(text), option.font)


def sample_text(n: int, mixed: bool) -> str:
    """표본 글자 — 판정(is_weak)과 같은 분모(rated)로. 섞인 묶음이면 무승부를 뺀 "승패 N판"(2.6.1 A6)."""
    return f"승패 {n:,}판" if mixed else f"표본 {n:,}"


def sample_note(n: int, min_n: int, mixed: bool = False) -> str:
    """표본 미달 칸의 툴팁 — 승률 막대·대시보드 막대가 같은 말을 쓴다. n 은 승률 분모(rated)."""
    unit = "판" if mixed else "경기"
    return f"표본이 {'승패 ' if mixed else ''}{n:,}{unit}{'이라' if mixed else '라'} 승률이 크게 흔들립니다(기준 {min_n}{unit})."


def win_rate_note(mixed: bool) -> str:
    """승률 식 설명(머리·툴팁) — 숫자 옆 식 표시를 풀어 쓴 말."""
    return config.WIN_RATE_NOTE_MIXED if mixed else config.WIN_RATE_NOTE_SINGLE


def pct_text(p: float) -> str:
    """비율(%) 정수 글자 — 0 보다 큰데 반올림하면 0 이 되는 값은 "1% 미만"(75 · 2026-11-02 실화면 "1명 0%" — 0% 는 "아무도 안 쓴다"로 읽힌다)."""
    text = f"{p:.0f}"
    if p > 0 and text == "0":   # 0.5 도 "0" 이 된다(짝수 반올림) — 경계를 숫자로 두지 않고 글자로 본다
        return "1% 미만"
    return text + "%"


def win_rate_text(win: int, draw: int, lose: int, mixed: bool, digits: int = 1, short: bool = False) -> str:
    """승률 숫자는 전부 이걸로 — "50.0% · 승÷(승+패) · 무 859"(2.6.1 A6 U5: 같은 경기가 화면마다 다른 식일 수 있어
    숫자 옆에 식과 무승부 수를 늘 붙인다). short 는 좁은 칸 — 섞인 식이면 숫자 뒤 "*"(설명은 win_rate_note 를 툴팁으로).
    분모가 0(섞인 식에서 무승부뿐)이면 "—" — 0.0% 는 "다 졌다"로 읽힌다(실화면 2026-10-11: 0승 1무 0패 → 0.0%*)."""
    if core.rated(win, draw, lose, mixed) == 0:
        return "—" if short else f"승률 없음 · {'승÷(승+패)' if mixed else '승÷전체'} · 무 {draw:,}"
    pct = f"{core.win_pct(win, draw, lose, mixed):.{digits}f}%"
    if short:
        return pct + ("*" if mixed else "")
    return f"{pct} · {'승÷(승+패)' if mixed else '승÷전체'} · 무 {draw:,}"


def wdl_rate_bar(win: int, draw: int, lose: int, extra: str, min_n: int, mixed: bool) -> QWidget:
    """승률 줄 하나(67 R11) — 승·무·패 세 칸 막대(`WdlBar(compact)`) + 옆 글 "승률 N%"·뒤 글·표본.

    승률을 막대로 그리는 곳은 전부 이걸 거친다(표본 흐림 규칙, 1.2.1 — 옛 `win_rate_bar` 자리).
    표본(rated) 미달이면 막대를 흐리고 옆 글 끝에 "· 표본 N" — "프로1 (1경기) 100%" 가 실력처럼 읽히지 않게,
    색만으로 구분하지 않게 글자를 같이 붙인다(적록 색약). 막대는 "N승 N무 N패" 만 쓰므로 승률·섞임 식은
    옆 글과 툴팁이 맡는다. 흐렸는지는 막대의 property("weak")·("games") 로 테스트가 읽는다."""
    n = core.rated(win, draw, lose, mixed)
    weak = core.is_weak(n, min_n)
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    bar = WdlBar(win, draw, lose, weak=weak, compact=True)
    bar.setProperty("weak", weak)
    bar.setProperty("games", n)
    h.addWidget(bar, 1)
    # 글자는 흐리지 않는다 — TEXT_DIM 은 흐린 막대 옆에서 안 읽혔다(1.2.1 실측). 흐림은 막대색과 "표본 N" 이 맡는다.
    side = QLabel("  ".join(x for x in (f"승률 {win_rate_text(win, draw, lose, mixed, short=True)}", extra,
                                        f"· {sample_text(n, mixed)}" if weak else "") if x))
    side.setStyleSheet(f"color: {T.TEXT}; border: none;")
    h.addWidget(side)
    row.bar, row.side = bar, side
    tip = win_rate_note(mixed)
    row.setToolTip(sample_note(n, min_n, mixed) + "\n" + tip if weak else tip)
    return row


_KEY_NUMBER = re.compile(r"[+\-−]?\d[\d,]*(?:\.\d+)?(?:%p|%)?")


def key_number_html(text: str, color: str) -> str:
    """결론 한 줄(P9 · 67 R11) — 글은 TEXT, 숫자(부호·소수·%·%p 포함)만 color 로. 색만으로 말하지 않는다 —
    숫자는 글 그대로 남고 색은 눈길만 끈다. 글은 html 이스케이프(닉네임·이름에 < 가 들어올 수 있다)."""
    out, last = [], 0
    for m in _KEY_NUMBER.finditer(text):
        out.append(html.escape(text[last:m.start()]))
        out.append(f"<span style='color:{color}'>{html.escape(m.group())}</span>")
        last = m.end()
    out.append(html.escape(text[last:]))
    return f"<span style='color:{T.TEXT}'>{''.join(out)}</span>"


def delta_color(diff: float, eps: float = 0.05) -> str:
    """차이 부호 → 색(P3). |diff| < eps 는 반올림하면 0 이라 흐린 글자 — "+0.0%p" 가 초록으로 보이지 않게."""
    return T.GOOD if diff >= eps else T.BAD if diff <= -eps else T.TEXT_DIM


def delta_text(v: float, base: float, unit: str = "%p", digits: int = 1) -> tuple[str, str]:
    """평균(기준) 대비 차이(P3) → ("▲ 3.2%p", 색). 색만으로 말하지 않게 ▲▼ 를 늘 붙인다(적록 색약 — theme 머리말)."""
    diff = v - base
    eps = 0.5 / 10 ** digits
    arrow = "▲" if diff >= eps else "▼" if diff <= -eps else "–"
    return f"{arrow} {abs(diff):.{digits}f}{unit}", delta_color(diff, eps)


def delta_item(item: QTableWidgetItem | None, diff: float, eps: float = 0.05) -> QTableWidgetItem | None:
    """표 칸의 차이 글자(+3.2%p 꼴 — 부호가 이미 있다)에 delta_color 를 입힌다. 칸이 없으면 None 그대로."""
    if item is not None:
        item.setForeground(QColor(delta_color(diff, eps)))
    return item


class _WdlStrip(QWidget):
    """WdlBar 의 막대 — 양 끝 둥근 띠를 경기 수 비례로 승·무·패 세 칸."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setFixedHeight(WdlBar.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.counts = (0, 0, 0)
        self.weak = False
        self.compact = False

    def sizeHint(self) -> QSize:
        return QSize(60, WdlBar.HEIGHT)

    def minimumSizeHint(self) -> QSize:
        return QSize(24, WdlBar.HEIGHT)

    def colors(self) -> list[str]:
        return WdlBar.colors_for(self.weak, self.compact)

    def segments(self) -> list[tuple[float, str]]:
        """(폭 비율, 색) — 0경기 칸은 뺀다. 테스트가 그림 대신 읽는다."""
        return wdl_segments(self.counts, self.colors())

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_wdl_strip(p, QRectF(self.rect()), self.segments())
        p.end()


def wdl_segments(counts: tuple[int, int, int], colors: list[str]) -> list[tuple[float, str]]:
    total = sum(counts)
    return [(n / total, c) for n, c in zip(counts, colors) if n] if total else []


def paint_wdl_strip(p: QPainter, r: QRectF, segments: list[tuple[float, str]]) -> None:
    """승·무·패 띠 그리기 — WdlBar 와 줄 목록 대리자(RateRowList)가 같이 쓴다(65 E6 — 두 벌로 갈리지 않게)."""
    h = r.height()
    path = QPainterPath()
    path.addRoundedRect(r, h / 2, h / 2)
    p.save()
    p.setClipPath(path)
    p.fillRect(r, QColor(T.PANEL_2))
    x = r.left()
    for share, c in segments:
        w = r.width() * share
        p.fillRect(QRectF(x, r.top(), w, h), QColor(c))
        x += w
    p.restore()


class StepBar(QWidget):
    """칸 막대(110 ④) — 전체 top 칸 가운데 value 칸을 채운다. 값에 좋고 나쁨이 없어 흐린 글자색으로 칠한다(초록·빨강은 좋음·나쁨이다)."""
    HEIGHT = 8
    GAP = 2

    def __init__(self, value: int, top: int):
        super().__init__()
        self.value, self.top = value, top
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(top * 8)
        self.setAccessibleName(f"{value}/{top}")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        w = (self.width() - self.GAP * (self.top - 1)) / self.top
        for i in range(self.top):
            p.fillRect(QRectF(i * (w + self.GAP), 0, w, self.height()), QColor(T.TEXT_DIM if i < self.value else T.BORDER))


class WdlBar(QWidget):
    """승·무·패 막대(P2) — 6px 세 칸 막대 + "1,861승 404무 1,774패"(승·패만 색 · 글자가 같이 있어 색은 보조).

    weak 면 막대를 바탕 쪽으로 흐린다(WEAK_MIX — 표본 흐림) · 글자는 흐리지 않는다.
    칸 폭은 경기 수 비례 · 0경기면 빈 띠. 승률 글·표본을 옆에 붙인 줄은 `wdl_rate_bar`."""
    HEIGHT = 6
    DRAW_MIX = 0.4   # 무 칸 = 흐린 글자색 40%
    COMPACT_MIX = 0.8   # 줄 목록 꼴(compact — 65 E6): 승·패 채움 80% — 줄마다 막대가 있어 한 단 덜 진하게

    def __init__(self, w: int = 0, d: int = 0, l: int = 0, weak: bool = False, text_first: bool = False,
                 compact: bool = False):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(4)
        self.strip = _WdlStrip(self)
        self.strip.compact = compact
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setStyleSheet("border: none; font-weight: bold;")
        # 79 — 칸마다 % 가 붙어 글이 길어졌다. 줄바꿈을 허락해야 막대 최소 폭이 글 한 줄 폭이 되지 않는다
        # (구단주 비교 › 리드별 줄이 1280 창에서 가로로 넘쳤다)
        self.label.setWordWrap(True)
        for x in ((self.label, self.strip) if text_first else (self.strip, self.label)):
            v.addWidget(x)
        self.set_counts(w, d, l, weak)

    def set_counts(self, w: int, d: int, l: int, weak: bool = False) -> None:
        self.strip.counts = (w, d, l)
        self.strip.weak = weak
        self.label.setText(wdl_html(w, d, l))
        self.setAccessibleName(wdl_text(w, d, l))
        self.strip.update()

    def counts(self) -> tuple[int, int, int]:
        return self.strip.counts

    @staticmethod
    def colors_for(weak: bool, compact: bool = False) -> list[str]:
        """승·무·패 칸 색 — 표본 미달이면 바탕 쪽으로 흐린다(WEAK_MIX)."""
        # 95 — 게임 승무패 칸: 승 초록 · 무 연회색 · 패 진회색
        fills = (T.GOOD_FILL, T.DRAW_FILL, T.LOSE_FILL)
        cols = [T.blend(T.PANEL, c, WdlBar.COMPACT_MIX) for c in fills] if compact else list(fills)
        return [T.blend(T.PANEL_2, c, T.WEAK_MIX) for c in cols] if weak else cols


def wdl_html(w: int, d: int, l: int) -> str:
    """승·무·패 글 줄(리치 텍스트) — 승은 좋음, 패는 나쁨, 무는 보통 글자 · 칸마다 % (79 — 0경기면 % 없이)."""
    pw, pd, pl = share_pcts((w, d, l))
    pct = lambda n, p: f" {p}%" if n else ""   # noqa: E731 — 0경기 칸은 막대에 색이 없어 % 도 없다
    return (f"<span style='color:{T.GOOD}'>{w:,}승{pct(w, pw)}</span> · <span style='color:{T.TEXT}'>{d:,}무{pct(d, pd)}</span>"
            f" · <span style='color:{T.LOSE}'>{l:,}패{pct(l, pl)}</span>")


def week_band_labels() -> list[str]:
    """주별 카드 5단계 범례 글(143 1) — 경계는 config.WEEK_BAND_EDGES 에서(경계값은 위 단계)."""
    e = [f"{x:g}" for x in config.WEEK_BAND_EDGES]
    return [f"{e[0]}% 미만"] + [f"{a}~{b}%" for a, b in zip(e, e[1:])] + [f"{e[-1]}% 이상"]


class WeekCell(QFrame):
    """주별 카드 한 칸(143 1) — 주차 · 날짜 · 큰 승률 · 승무패 띠 · 득실과 판 수. 바탕은 승률 5단계 색(theme.WEEK_BANDS),
    표본이 모자라면 바탕을 흐리고 승률 글자도 흐린다(색만으로 구분하지 않게 말풍선에 표본 글)."""

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(4)
        self.cap = QLabel()
        self.date = QLabel()
        self.value = QLabel("—")
        self.strip = _WdlStrip(self)
        self.wdl = QLabel()
        self.goals = QLabel()
        for lb, px, bold in ((self.cap, T.PX_S, True), (self.date, T.PX_XS, False), (self.wdl, T.PX_XS, False),
                             (self.goals, T.PX_XS, False)):
            f = QFont()
            f.setPixelSize(px)
            f.setBold(bold)
            lb.setFont(f)
        f = QFont()
        f.setPointSize(T.PT_XL)
        f.setBold(True)
        self.value.setFont(f)
        for x in (self.cap, self.date, self.value, self.strip, self.wdl, self.goals):
            v.addWidget(x)
        self.fill = T.PANEL_2      # 테스트가 읽는다 — 칠한 바탕
        self.band: int | None = None
        self.weak = True

    def set_week(self, c, mixed: bool) -> None:
        self.band, self.weak = c.band, c.weak
        # 흐림·빈 주는 카드 바탕(PANEL) 쪽으로 — 가운데 단계가 PANEL_2 라 그쪽으로 섞으면 흐려도 그대로다
        base = T.WEEK_BANDS[c.band] if c.band is not None else T.PANEL
        self.fill = T.blend(T.PANEL, base, T.WEAK_MIX) if c.weak and c.band is not None else base
        self.setStyleSheet(f"WeekCell {{ background: {self.fill}; border: 1px solid {T.CARD_BORDER};"
                           f" border-radius: {T.RADIUS_CTRL}px; }} QLabel {{ border: none; background: transparent; }}")
        days = (c.end - c.start).days + (1 if (c.end - c.start).seconds else 0)
        self.cap.setText(f"{c.index + 1}주차" + ("" if c.full else f" · {days}일"))
        # 끝 날짜는 적지 않는다 — 경계가 아침 8시라 끝 날이 다음 칸 시작 날과 같다(정확한 시각은 말풍선)
        self.date.setText(f"{c.start.month}월 {c.start.day}일부터")
        self.value.setText(win_rate_text(c.win, c.draw, c.lose, mixed, short=True) if c.games else "—")
        dim = f"color: {T.TEXT_DIM};"
        self.value.setStyleSheet(dim if c.weak or not c.games else f"color: {T.TEXT};")
        for lb in (self.date, self.wdl, self.goals, self.cap):
            lb.setStyleSheet(dim if lb is not self.cap else f"color: {T.TEXT};")
        self.strip.counts = (c.win, c.draw, c.lose)
        self.strip.weak = c.weak
        self.strip.update()
        self.wdl.setText(wdl_text(c.win, c.draw, c.lose) if c.games else "경기 없음")
        self.goals.setText(f"득실 {c.gf:,}:{c.ga:,} · {c.games:,}판" if c.games else "")
        tip = [f"{c.start.month}월 {c.start.day}일 {c.start.hour}시부터 {c.end.month}월 {c.end.day}일 {c.end.hour}시 전까지"]
        if c.games:
            tip.append(f"{wdl_text(c.win, c.draw, c.lose)} · 득실 {c.gf:,}:{c.ga:,}")
            n = core.rated(c.win, c.draw, c.lose, mixed)
            if c.weak:
                tip.append(sample_note(n, config.WEEK_MIN_GAMES, mixed))
            tip.append(win_rate_note(mixed))
        self.setToolTip("\n".join(tip))


class WeekStrip(QWidget):
    """[흐름 › 시즌 돌아보기] 주별 카드(143 1) — 한 줄에 COLS 칸 · 아래 범례와 가장 좋았던·힘들었던 주 한 줄.
    재료는 core.week_cards 의 WeekReview 그대로(계산은 여기서 안 한다)."""

    COLS = 5   # 70일 시즌 10칸이 두 줄 — 1280 창에서 칸마다 날짜 한 줄이 안 잘리는 폭

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.grid = QGridLayout()
        self.grid.setSpacing(8)
        for c in range(self.COLS):
            self.grid.setColumnStretch(c, 1)
        v.addLayout(self.grid)
        legend = QHBoxLayout()
        legend.setSpacing(4)
        self.legend: list[QLabel] = []
        for band, text in enumerate(week_band_labels()):
            sw = QLabel()
            sw.setFixedSize(12, 12)
            sw.setStyleSheet(f"background: {T.WEEK_BANDS[band]}; border: 1px solid {T.CARD_BORDER}; border-radius: 2px;")
            lb = QLabel(text)
            lb.setStyleSheet(f"color: {T.TEXT_DIM};")
            legend.addWidget(sw)
            legend.addWidget(lb)
            legend.addSpacing(8)
            self.legend.append(lb)
        legend.addStretch(1)
        v.addLayout(legend)
        self.note = QLabel()
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        self.cells: list[WeekCell] = []   # 테스트가 읽는다

    def set_data(self, review) -> None:
        for cell in self.cells:
            self.grid.removeWidget(cell)
            cell.deleteLater()
        self.cells = []
        for c in review.weeks:
            cell = WeekCell()
            cell.set_week(c, review.mixed)
            self.grid.addWidget(cell, c.index // self.COLS, c.index % self.COLS)
            self.cells.append(cell)
        self.note.setText(self.best_text(review))

    @staticmethod
    def best_text(review) -> str:
        by = {c.index: c for c in review.weeks}
        rate = lambda c: win_rate_text(c.win, c.draw, c.lose, review.mixed, short=True)   # noqa: E731
        if review.best is None:
            return f"승률을 볼 판이 {config.WEEK_MIN_GAMES}판 이상인 주가 없어 가장 좋았던 주를 고르지 않았습니다."
        b = by[review.best]
        text = f"가장 좋았던 주는 {b.index + 1}주차({rate(b)})"
        if review.worst is None:
            return text + "입니다."
        w = by[review.worst]
        return text + f"이고 가장 힘들었던 주는 {w.index + 1}주차({rate(w)})입니다."


class TopPlayersCard(QFrame):
    """[선수 지표] 지표 하나의 1~3위 카드(143 5) — 줄마다 순위 · 이름 · 값 · 출전. 1위는 순위 칸을 강조색 알약으로.
    고르기는 화면(app_main.top_players)이 하고 여기는 그리기만."""

    N = 3

    def __init__(self, title: str):
        super().__init__()
        self.setStyleSheet(f"TopPlayersCard {{ background: {T.PANEL}; border: 1px solid {T.CARD_BORDER};"
                           f" border-radius: {T.RADIUS_CARD}px; }} QLabel {{ border: none; }}")
        g = QGridLayout(self)
        g.setContentsMargins(12, 8, 12, 8)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(4)
        self.title = QLabel(title)
        f = QFont()
        f.setPixelSize(T.PX_S)
        self.title.setFont(f)
        self.title.setStyleSheet(f"color: {T.TEXT_DIM};")
        g.addWidget(self.title, 0, 0, 1, 3)
        self.rows: list[tuple[QLabel, QLabel, QLabel]] = []   # (순위 · 이름 · 값) — 테스트가 읽는다
        for i in range(self.N):
            rank, name, val = QLabel(str(i + 1)), QLabel(), QLabel()
            rank.setAlignment(Qt.AlignmentFlag.AlignCenter)
            rank.setFixedWidth(24)
            if i == 0:
                rank.setStyleSheet(f"color: {T.ACCENT}; background: {T.ACCENT_SOFT}; border-radius: 8px; font-weight: bold;")
                for lb in (name, val):
                    lb.setStyleSheet("font-weight: bold;")
            else:
                rank.setStyleSheet(f"color: {T.TEXT_DIM};")
            name.setMinimumWidth(0)
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            g.addWidget(rank, i + 1, 0)
            g.addWidget(name, i + 1, 1)
            g.addWidget(val, i + 1, 2)
            self.rows.append((rank, name, val))
        g.setColumnStretch(1, 1)

    def set_rows(self, rows: list[tuple[str, str, str]]) -> None:
        """rows: (이름, 값 글, 말풍선) 최대 N 개 — 모자란 줄은 비운다."""
        for i, (rank, name, val) in enumerate(self.rows):
            has = i < len(rows)
            for lb in (rank, name, val):
                lb.setVisible(has or lb is name)
            name.setText(rows[i][0] if has else ("—" if i == 0 else ""))
            val.setText(rows[i][1] if has else "")
            name.setToolTip(rows[i][2] if has else "")


ROW_KEY_ROLE = Qt.ItemDataRole.UserRole + 6   # 143 3 — 정렬을 켜는 표에서 화면 줄 번호 대신 재료 줄을 찾는 열쇠(첫 칸에 싣는다)


class BeforeAfterCard(QFrame):
    """[영입 전후 기록] 고른 줄 카드(143 3) — 제목 · 큰 승률 차 · "전 → 후" 칸 셋 · 득실 차이 판정 글.
    좋음·나쁨 색을 쓰지 않는다(82 "효과라고 부르지 않는다" · U2) — 범위 밖만 굵게."""

    def __init__(self):
        super().__init__()
        self.setStyleSheet(f"BeforeAfterCard {{ background: {T.PANEL}; border: 1px solid {T.CARD_BORDER};"
                           f" border-radius: {T.RADIUS_CARD}px; }} QLabel {{ border: none; }}")
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 8, 12, 8)
        h.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(4)
        self.title = QLabel()
        self.title.setWordWrap(True)
        f = QFont()
        f.setPixelSize(T.PX_S)
        self.title.setFont(f)
        self.title.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.big = QLabel("—")
        f = QFont()
        f.setPointSize(T.PT_2XL)
        f.setBold(True)
        self.big.setFont(f)
        self.diff = QLabel()
        for x in (self.title, self.big, self.diff):
            left.addWidget(x)
        left.addStretch(1)
        h.addLayout(left, 2)
        self.cells: list[tuple[QLabel, QLabel]] = []   # (머리 · 값) — 테스트가 읽는다
        for _ in range(3):
            box = QVBoxLayout()
            box.setSpacing(4)
            cap, val = QLabel(), QLabel()
            cap.setStyleSheet(f"color: {T.TEXT_DIM};")
            f = QFont()
            f.setPointSize(T.PT_L)
            f.setBold(True)
            val.setFont(f)
            box.addWidget(cap)
            box.addWidget(val)
            box.addStretch(1)
            h.addLayout(box, 1)
            self.cells.append((cap, val))

    def set_row(self, title: str, big: str, cells: list[tuple[str, str]], diff: str, outside: bool) -> None:
        self.title.setText(title)
        self.big.setText(big)
        for (cap, val), (c, v) in zip(self.cells, cells):
            cap.setText(c)
            val.setText(v)
        self.diff.setText(diff)
        self.diff.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;" if outside else f"color: {T.TEXT_DIM};")


def pill_radius(w: QWidget) -> int:
    """알약 모서리(86 A2) — 제 높이를 재서 고정하고 그 절반. QSS 는 높이 절반을 넘는 모서리를 버리고 각지게 그리므로
    상수로 박으면 칩마다(23·25·27px) 어긋난다. 높이가 고정되니 나중에 글자가 바뀌어도 모서리가 맞는다."""
    w.ensurePolished()
    h = w.sizeHint().height()
    w.setFixedHeight(h)
    return h // 2


def tag_qss(color: str, selector: str, extra: str = "", radius: int = 4) -> str:
    """태그 꼴 QSS — 글자 = 그 색 · 바탕 = 그 색 10%(불투명 섞음 · PyQt 2번). Tag 와 켜진 결과 필터가 같이 쓴다
    (extra 는 같은 덩이 뒤에 붙어 앞 값을 덮는다). 대비는 test_ui_smoke 의 "10% 바탕" 행이 잰다."""
    soft = T.blend(T.PANEL, color, 0.10)
    return (f"{selector} {{ color: {color}; background: {soft}; border: 1px solid {soft};"
            f" border-radius: {radius}px; padding: 2px 8px; {extra}}}")


class Tag(QLabel):
    """작은 태그(P10) — 연승·연패·진행 중 같은 상태 한 마디. 알약 모양(86 A2) · 12px · 굵기 500.
    kind: good · bad · warn · muted. 모르는 kind 는 KeyError — 조용히 회색이 되지 않게."""
    KINDS = {"good": "GOOD", "bad": "BAD", "warn": "WARN", "muted": "TEXT_DIM"}

    def __init__(self, text: str = "", kind: str = "muted"):
        super().__init__(text)
        f = QFont()
        f.setPixelSize(T.PX_S)
        f.setWeight(QFont.Weight.Medium)
        self.setFont(f)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._radius = 4
        self.set_kind(kind)
        self._radius = pill_radius(self)   # 모양(패딩)이 잡힌 뒤에 잰다
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        self.color = getattr(T, self.KINDS[kind])
        self.kind = kind
        self.setStyleSheet(tag_qss(self.color, "QLabel", radius=self._radius))


class EmptyState(QWidget):
    """카드 하나가 통째로 빈 자리(86 C4) — 단순한 아이콘 + 지금까지 쓰던 흐린 문구 한 줄. 설명 글은 새로 넣지 않는다(11-02).
    문구는 안의 QLabel 이라 findChildren(QLabel) 로 읽던 테스트가 그대로 본다."""

    def __init__(self, text: str = ""):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 8, 0, 8)
        v.setSpacing(8)
        v.addSpacing(charts.EMPTY_ICON_PX)
        self.label = QLabel(text)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color: {T.TEXT_DIM};")
        v.addWidget(self.label)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)   # 아이콘 몫을 덜 받지 않게

    def text(self) -> str:
        return self.label.text()

    def setText(self, text: str) -> None:
        self.label.setText(text)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        # 문구 위치를 기준으로 그 위에 — 레이아웃이 높이를 덜 주면 빈 칸이 줄어 아이콘이 글자에 붙었다(11-09 촬영)
        cy = self.label.geometry().top() - 8 - charts.EMPTY_ICON_PX / 2
        charts.paint_empty_icon(p, self.width() / 2, max(cy, charts.EMPTY_ICON_PX / 2 + 1))
        p.end()


class _ShareStrip(QWidget):
    """VersusBar 의 막대 — 왼쪽부터 내 몫(share) · 나머지는 상대 색(없으면 빈 띠)."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setFixedHeight(VersusBar.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.share = 0.5
        self.mine_color = T.ACCENT_FILL
        self.opp_color: str | None = None

    def sizeHint(self) -> QSize:
        return QSize(60, VersusBar.HEIGHT)

    def minimumSizeHint(self) -> QSize:
        return QSize(24, VersusBar.HEIGHT)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setClipPath(path)
        p.fillRect(r, QColor(self.opp_color or T.PANEL_2))
        p.fillRect(QRectF(r.left(), r.top(), r.width() * self.share, r.height()), QColor(self.mine_color))
        p.end()


class VersusBar(QWidget):
    """나와 상대 한 줄(65 M1 · 상세 창 경기 정보 M3 도 이 부품) — 위: 라벨 · 오른쪽 "나 vs 상대"(내가 크면 내 숫자 강조색),
    아래: 내 몫 막대. opp_color 를 주면 두 색으로 갈린 막대(상세 창 꼴), 안 주면 빈 띠 위 내 몫만(대시보드 꼴)."""
    HEIGHT = 6

    def __init__(self, label: str, opp_color: str | None = None):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.name = QLabel(label)
        self.name.setStyleSheet(f"color: {T.TEXT_DIM}; border: none;")
        self.nums = QLabel("")
        self.nums.setTextFormat(Qt.TextFormat.RichText)
        self.nums.setStyleSheet("border: none;")
        top.addWidget(self.name)
        top.addStretch(1)
        top.addWidget(self.nums)
        v.addLayout(top)
        self.strip = _ShareStrip(self)
        self.strip.opp_color = opp_color
        v.addWidget(self.strip)

    def set_values(self, mine: float, opp: float, fmt: str = "{:.0f}", unit: str = "", shares: bool = False) -> None:
        """shares — 두 값이 한 전체를 나눈 개수일 때만(79 — 다음 골 나/상대) 칸마다 % 를 붙인다. 성공률처럼 값 자체가
        비율인 줄(82% vs 79%)에 붙이면 "51% 대 49%" 로 틀리게 읽히니 기본은 끔."""
        ahead = mine > opp
        if shares:
            pm, po = share_pcts((mine, opp))
            unit_m, unit_o = f"{unit} {pm}%", f"{unit} {po}%"
        else:
            unit_m = unit_o = unit
        if self.strip.opp_color is None:
            col = T.ACCENT if ahead else T.TEXT
            self.nums.setText(f"<b style='color:{col}'>{fmt.format(mine)}{unit_m}</b>"
                              f" <span style='color:{T.TEXT_DIM}'>vs {fmt.format(opp)}{unit_o}</span>")
        else:
            # 상세 창 꼴 — 파울처럼 적을수록 좋은 줄도 있어 좋고 나쁨 색 대신 큰 쪽만 굵게(작은 쪽 흐림 · 같으면 둘 다 보통)
            def num(v: float, big: bool, same: bool, u: str) -> str:
                text = f"{fmt.format(v)}{u}"
                if same:
                    return f"<span style='color:{T.TEXT}'>{text}</span>"
                return f"<b style='color:{T.TEXT}'>{text}</b>" if big else f"<span style='color:{T.TEXT_DIM}'>{text}</span>"
            same = fmt.format(mine) == fmt.format(opp)
            self.nums.setText(f"{num(mine, ahead, same, unit_m)} <span style='color:{T.TEXT_DIM}'>vs</span> "
                              f"{num(opp, opp > mine, same, unit_o)}")
        tot = mine + opp
        self.strip.share = mine / tot if tot else 0.5
        self.mine_ahead = ahead
        self.strip.update()


class GoalTimeline(QWidget):
    """경기 흐름(65 M3 요약) — 가로 시간 줄 위에 내 골(위 · 강조색) · 아래에 상대 골(OPP_FILL). 연장이 있으면 120분까지.
    색만으로 말하지 않게 화면은 줄 아래에 "12' 이름" 글을 같이 둔다.
    슛(set_shots — 88 P2)을 주면 골 아래에 작은 점으로 깐다: 막힌 유효슛은 진하게 · 빗나간 슛은 더 흐리게. 안 주면 예전 그림 그대로
    (tests/legacy_goal_timeline.py 얼린 사본과 픽셀 대조)."""
    HEIGHT = 52
    SHOT_R = 2.5   # 슛 점 반지름(골은 5)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.goals: list[tuple[float, bool]] = []
        self.shots: list = []   # match_shots 의 TimedShot 중 골이 아닌 것(골은 goals 가 그린다)
        self.extra: bool | None = None   # 연장 여부(stats.went_to_extra) — None 이면 예전 규칙(90분 넘는 점)

    def set_extra(self, extra: bool | None) -> None:
        """연장 여부를 정해 준다 — 후반 추가시간(90분+) 점은 90분 끝에 붙는다(x_of 가 가둔다)."""
        self.extra = extra
        self.update()

    def set_goals(self, goals: list[tuple[float, bool]]) -> None:
        self.goals = list(goals)
        self.update()

    def set_shots(self, shots) -> None:
        """TimedShot 목록(minute · mine · result). 골(result 3)은 set_goals 가 그리므로 여기서 거른다."""
        self.shots = [s for s in shots if s.result != core.SHOT_GOAL]
        self.update()

    @property
    def span(self) -> int:
        if self.extra is not None:
            return 120 if self.extra else 90
        return 120 if any(m > 90 for m, _ in self.goals) or any(s.minute > 90 for s in self.shots) else 90

    def x_of(self, minute: float) -> float:
        m = 8
        return m + (self.width() - 2 * m) * min(max(minute, 0.0), self.span) / self.span

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        mid = self.height() / 2 - 6
        p.setPen(QPen(QColor(T.BORDER), 2))
        p.drawLine(QPointF(self.x_of(0), mid), QPointF(self.x_of(self.span), mid))
        f = QFont(self.font())
        f.setPixelSize(T.PX_XS)
        p.setFont(f)
        p.setPen(QColor(T.TEXT_DIM))
        for tick in (0, 45, 90, 120):
            if tick > self.span:
                continue
            x = self.x_of(tick)
            p.drawLine(QPointF(x, mid - 4), QPointF(x, mid + 4))
            p.drawText(QRectF(x - 20, mid + 14, 40, 14), Qt.AlignmentFlag.AlignCenter, f"{tick}'")
        p.setPen(Qt.PenStyle.NoPen)
        # 흐린 빗나감 → 막힌 유효슛 → 골 순 — 겹치면 골이 맨 위
        for miss in (True, False):
            alpha = T.TIMELINE_MISS_ALPHA if miss else T.TIMELINE_SHOT_ALPHA
            for s in self.shots:
                if (s.result == core.SHOT_OFF_TARGET) != miss:
                    continue
                c = QColor(T.ACCENT_FILL if s.mine else T.OPP_FILL)
                c.setAlphaF(alpha)
                p.setBrush(c)
                p.drawEllipse(QPointF(self.x_of(s.minute), mid - 9 if s.mine else mid + 9), self.SHOT_R, self.SHOT_R)
        for minute, mine in self.goals:
            p.setBrush(QColor(T.ACCENT_FILL if mine else T.OPP_FILL))
            p.drawEllipse(QPointF(self.x_of(minute), mid - 9 if mine else mid + 9), 5, 5)
        p.end()


# ── 줄 카드 목록(3.1.1 P4 · 65) ─────────────────────────────────────────────
# 줄은 위젯이 아니라 대리자가 그리는 그림이다 — 1만 경기를 카드 위젯으로 만들면 메뉴 전환을 못 지킨다(65 E2).
# 거르기·정렬은 모델 안 목록에서 끝낸다(QListView.setRowHidden 은 숨은 줄을 목록으로 들고 있어 1만 줄이면 느리다).
ROW_ROLE = Qt.ItemDataRole.UserRole


class _RowModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.all: list = []
        self.shown: list = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.shown)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.shown):
            return None
        row = self.shown[index.row()]
        if role == ROW_ROLE:
            return row
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return getattr(row, "accessible", "")
        return None

    def reset_rows(self, rows: list, pred) -> None:
        self.beginResetModel()
        self.all = list(rows)
        self.shown = [r for r in self.all if pred(r)] if pred is not None else list(self.all)
        self.endResetModel()


class CardListView(QListView):
    """줄 카드 목록의 틀 — 모델(전체 줄 · 보이는 줄) · 거르기 · 그림 표. 줄 그리기는 대리자가, 줄 모양은 물려받은 쪽이 정한다.

    그림(등급 배지·엠블럼)은 (종류, 키) → 그림 표 하나에 붙는다 — 줄이 아니라 키에 붙어서 정렬·거르기가 바뀌어도
    제 줄을 따라간다(40단계 표 칸 그림의 '키가 행을 따라가나' 와 같은 약속). 받은 뒤엔 보이는 줄만 다시 그린다."""

    def __init__(self):
        super().__init__()
        self._model = _RowModel(self)
        self.setModel(self._model)
        self._pred = None
        self._icons: dict[tuple, QPixmap] = {}
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.setStyleSheet(f"QListView {{ background: {T.BG}; border: none; }}")

    def set_rows(self, rows: list) -> None:
        self._model.reset_rows(rows, self._pred)

    def set_filter(self, pred) -> None:
        """pred(줄) → 보일까. None 이면 전부."""
        self._pred = pred
        self._model.reset_rows(self._model.all, pred)

    def relayout(self) -> None:
        """줄 높이가 바뀌었을 때(대리자 꼴) — 같은 줄로 다시 그린다."""
        self._model.reset_rows(self._model.all, self._pred)

    def rowCount(self) -> int:
        return len(self._model.shown)

    def row(self, r: int):
        return self._model.shown[r]

    def rows(self) -> list:
        """보이는 줄(거른 뒤)."""
        return list(self._model.shown)

    def all_rows(self) -> list:
        return list(self._model.all)

    def current(self):
        idx = self.currentIndex()
        return self.row(idx.row()) if idx.isValid() and idx.row() < self.rowCount() else None

    def icon_keys(self, row) -> tuple:
        """줄이 쓰는 그림 (종류, 키) — 물려받는 쪽이 정한다."""
        return ()

    def icon_entries(self) -> set:
        out = set()
        for row in self._model.all:
            out.update(k for k in self.icon_keys(row) if k[1] is not None)
        return out

    def put_icon(self, kind: str, key, pm: QPixmap) -> None:
        self._icons[(kind, key)] = pm
        self.viewport().update()

    def icon(self, kind: str, key) -> QPixmap | None:
        return self._icons.get((kind, key)) if key is not None else None


@dataclass
class MatchCard:
    """경기 목록 카드 한 줄(65 M2) — 글자는 화면(app_main)이 다 만들어 넣는다. 대리자는 그리기만 한다."""
    match_id: str
    date_text: str
    result: str                     # 승 · 무 · 패 · 몰수승 …
    score: str                      # "3 : 1"
    shootout: str = ""              # "승부차기 4:2" | ""
    opponent: str = "-"
    division_key: object = None     # 그 경기 때 상대 등급 배지 키
    opp_pad: bool = False           # 상대 입력 장치가 패드(U4 — 패드일 때만 아이콘)
    stats: tuple = ()               # ((라벨, 값), …) 오른쪽 — 점유 · 슛 · 패스 · 평점
    color: str = ""                 # 상대 지금 팀컬러
    emblem_key: object = None
    value_text: str = ""            # 상대 지금 구단가치(짧게)
    h2h_text: str = ""              # 맞대결(시즌 범위)
    opp_score: str | None = None    # None = 칸이 없다(관문 미달·남의 목록)
    when: object = None             # 정렬 키
    goal_diff: int = 0
    rating: float = 0.0
    records: tuple = ()             # 88 C1 그 경기에서 생긴 업적 제목 — 일시 옆 작은 알약(안 들어가면 뒤를 뺀다)
    mark: str = ""                  # 109 U2 표시 글자("끊김" · "연습" · 없으면 "") — 있으면 카드를 흐리게 그리고 알약을 붙인다
    memo: str = ""                  # 109 L2 한 줄 메모 — 알약 옆에 다 들어갈 때만 그리고, 아니면 일시 말풍선으로

    @property
    def kind(self) -> str:
        return "win" if "승" in self.result else ("lose" if "패" in self.result else "other")

    @property
    def accessible(self) -> str:
        return f"{self.date_text} {self.result} {self.score} {self.opponent}"


class CardSeg(NamedTuple):
    role: str       # 그린 조각 이름 — 툴팁·넘침 검사가 읽는다
    rect: QRectF
    text: str
    full: float     # 글자가 다 들어가는 폭(그림 조각은 0)


class MatchCardDelegate(QStyledItemDelegate):
    """경기 목록 카드 그리기 — 왼쪽 결과 띠 + 연한 결과 바탕(옛 표 행 색과 같은 T.WIN/LOSE · ROW_TINT),
    ① 일시 ② 결과 알약 · 점수(크게) · 승부차기 · vs 상대 · 등급 배지 · 패드 / 오른쪽 점유·슛·패스·평점
    ③ (상대 정보) 엠블럼 · 팀컬러 · 구단가치 · 맞대결 · 상대 점수. 자리는 layout() 한 곳이 정하고 그리기·툴팁·넘침 검사가 같이 쓴다."""
    MARGIN = 3          # 카드 사이 위아래
    STRIPE = 4
    PAD_X = 12
    PAD_Y = 7
    GAP = 3
    ITEM_GAP = 14       # 오른쪽 숫자 묶음 사이

    def __init__(self, view: CardListView, tips: dict[str, str] | None = None):
        super().__init__(view)
        self.view = view
        self.tips = dict(tips or {})
        self.show_extra = True

    # ── 글꼴 ──
    @staticmethod
    def fonts(base: QFont) -> dict[str, QFont]:
        from PySide6.QtGui import QFontInfo
        px = QFontInfo(base).pixelSize() or T.BASE_FONT_PX
        out = {}
        for name, scale, bold in (("small", 0.85, False), ("main", 1.0, False), ("bold", 1.0, True), ("big", 1.3, True)):
            f = QFont(base)
            f.setPixelSize(max(T.PX_FLOOR, round(px * scale)))
            f.setBold(bold)
            out[name] = f
        return out

    def row_height(self, base: QFont) -> int:
        f = self.fonts(base)
        h = (2 * self.MARGIN + 2 * self.PAD_Y + QFontMetrics(f["small"]).height() + self.GAP
             + QFontMetrics(f["big"]).height())
        if self.show_extra:
            h += self.GAP + QFontMetrics(f["main"]).height()
        return h

    def sizeHint(self, option, index) -> QSize:
        return QSize(max(option.rect.width(), 200), self.row_height(option.font))

    @staticmethod
    def colors(card: MatchCard) -> dict[str, str]:
        """카드 색 — 테스트가 그림 대신 읽는다."""
        tone = {"win": T.WIN, "lose": T.LOSE}.get(card.kind)
        fill = {"win": T.GOOD_FILL, "lose": T.LOSE_FILL}.get(card.kind)
        return {"bg": T.blend(T.PANEL, tone, T.ROW_TINT) if tone else T.PANEL,
                "stripe": fill or T.DRAW_FILL,
                "pill": tone or T.TEXT_DIM}

    # ── 자리 ──
    def layout(self, card: MatchCard, rect, base: QFont) -> list[CardSeg]:
        f = self.fonts(base)
        fm = {k: QFontMetrics(v) for k, v in f.items()}
        r = QRectF(rect).adjusted(0, self.MARGIN, 0, -self.MARGIN)
        left = r.left() + self.STRIPE + self.PAD_X
        right = r.right() - self.PAD_X
        segs: list[CardSeg] = []

        def put(role: str, x: float, y: float, h: float, text: str, font: str, limit: float | None = None) -> float:
            full = fm[font].horizontalAdvance(text) if text else 0
            w = full if limit is None else max(0.0, min(full, limit - x))
            segs.append(CardSeg(role, QRectF(x, y, w, h), text, full))
            return x + w

        y1 = r.top() + self.PAD_Y
        h1 = fm["small"].height()
        x = put("date", left, y1, h1, card.date_text, "small", right) + 8
        if card.mark:                       # 표시 알약이 먼저 — 흐려진 카드에서도 무엇을 표시했는지가 첫눈에 보이게
            w = fm["small"].horizontalAdvance(card.mark) + 12
            if x + w <= right:
                segs.append(CardSeg("mark", QRectF(x, y1, w, h1), card.mark, w))
                x += w + 4
        if card.memo:                       # 안 들어가면 안 그린다(잘린 글 대신 — 일시 말풍선이 전부를 보인다)
            w = fm["small"].horizontalAdvance(card.memo)
            if x + w <= right:
                segs.append(CardSeg("memo", QRectF(x, y1, w, h1), card.memo, w))
                x += w + 8
        for title in card.records:          # 넘치면 그 뒤는 안 그린다(잘린 알약 대신 — 말풍선이 전부를 보인다)
            w = fm["small"].horizontalAdvance(title) + 12
            if x + w > right:
                break
            segs.append(CardSeg("record", QRectF(x, y1, w, h1), title, w))
            x += w + 4
        y2 = y1 + h1 + self.GAP
        h2 = fm["big"].height()
        # 오른쪽 숫자 묶음 — 폭을 먼저 재서 왼쪽 상대 이름이 쓸 수 있는 끝을 정한다
        items = [(lab, val, fm["small"].horizontalAdvance(lab + " "), fm["bold"].horizontalAdvance(val))
                 for lab, val in card.stats]
        total = sum(a + b for _l, _v, a, b in items) + self.ITEM_GAP * max(0, len(items) - 1)
        x = right - total
        stats_left = x
        for lab, val, a, b in items:
            segs.append(CardSeg("stat_label", QRectF(x, y2, a, h2), lab, a))
            segs.append(CardSeg("stat", QRectF(x + a, y2, b, h2), val, b))
            x += a + b + self.ITEM_GAP
        limit = stats_left - 16
        pill_w = fm["small"].horizontalAdvance(card.result) + 14
        segs.append(CardSeg("result", QRectF(left, y2 + (h2 - h1 - 4) / 2, pill_w, h1 + 4), card.result,
                            fm["small"].horizontalAdvance(card.result) + 14))
        x = left + pill_w + 10
        x = put("score", x, y2, h2, card.score, "big", limit) + 6
        if card.shootout:
            x = put("shootout", x, y2, h2, card.shootout, "small", limit) + 6
        x = put("vs", x, y2, h2, "vs", "small", limit) + 5
        icon_h = fm["main"].height()
        reserve = (icon_h * 1.4 + 4 if card.division_key is not None else 0) + (icon_h * 1.3 + 6 if card.opp_pad else 0)
        x = put("opp", x, y2, h2, card.opponent, "bold", limit - reserve) + 4
        if card.division_key is not None:
            segs.append(CardSeg("badge", QRectF(x, y2 + (h2 - icon_h) / 2, icon_h * 1.4, icon_h), "", 0))
            x += icon_h * 1.4 + 4
        if card.opp_pad:
            segs.append(CardSeg("pad", QRectF(x, y2 + (h2 - icon_h) / 2, icon_h * 1.3, icon_h), "", 0))
        if self.show_extra:
            y3 = y2 + h2 + self.GAP
            h3 = fm["main"].height()
            x = left
            if card.emblem_key is not None:
                segs.append(CardSeg("emblem", QRectF(x, y3, h3, h3), "", 0))
                x += h3 + 4
            x = put("color", x, y3, h3, card.color or "-", "main", right)
            parts = [("value", "구단가치", card.value_text or "-"), ("h2h", "맞대결", card.h2h_text or "-")]
            if card.opp_score is not None:
                parts.append(("oppscore", "상대 점수", card.opp_score))
            for role, lab, val in parts:
                x = put(role + "_label", x + 12, y3, h3, lab, "small", right) + 4
                x = put(role, x, y3, h3, val, "main", right)
        return segs

    def overflow(self, card: MatchCard, width: int, base: QFont) -> list[str]:
        """그 폭에서 잘리는 글자 조각 — 스모크가 1280·150% 에서 잰다(PyQt 5 의 카드판)."""
        return [s.role for s in self.layout(card, QRectF(0, 0, width, self.row_height(base)), base)
                if s.text and s.full > s.rect.width() + 0.5]

    # ── 그리기 ──
    @staticmethod
    def opacity(card: MatchCard) -> float:
        """표시한 경기는 목록에 남기되 흐리게(109 U1) — 테스트가 그림 대신 읽는다."""
        return T.MARK_DIM_OPACITY if card.mark else 1.0

    def paint(self, painter, option, index) -> None:
        card = index.data(ROW_ROLE)
        if card is None:
            return
        painter.save()
        try:
            painter.setOpacity(self.opacity(card))
            self._paint(painter, option, card)
        finally:
            painter.restore()

    def _paint(self, p: QPainter, option, card: MatchCard) -> None:
        f = self.fonts(option.font)
        col = self.colors(card)
        r = QRectF(option.rect).adjusted(0, self.MARGIN, 0, -self.MARGIN)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = col["bg"]
        if option.state & QStyle.StateFlag.State_MouseOver:
            bg = T.blend(bg, T.TEXT, 0.04)
        path = QPainterPath()
        path.addRoundedRect(r, T.RADIUS_CTRL, T.RADIUS_CTRL)
        p.fillPath(path, QColor(bg))
        p.save()
        p.setClipPath(path)
        p.fillRect(QRectF(r.left(), r.top(), self.STRIPE, r.height()), QColor(col["stripe"]))
        p.restore()
        if option.state & QStyle.StateFlag.State_Selected:
            p.setPen(QPen(QColor(T.ACCENT), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        fonts = {"date": "small", "score": "big", "shootout": "small", "vs": "small", "opp": "bold",
                 "stat_label": "small", "stat": "bold", "color": "main", "memo": "small"}
        dim = {"date", "shootout", "vs", "stat_label", "memo"}
        for s in self.layout(card, option.rect, option.font):
            if s.role == "result":
                soft = T.blend(T.PANEL, col["pill"], 0.10)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(soft))
                p.drawRoundedRect(s.rect, 4, 4)
                p.setPen(QColor(col["pill"]))
                p.setFont(f["small"])
                p.drawText(s.rect, Qt.AlignmentFlag.AlignCenter, s.text)
                continue
            if s.role == "mark":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(T.blend(T.PANEL, T.TEXT_DIM, 0.25)))
                p.drawRoundedRect(s.rect, s.rect.height() / 2, s.rect.height() / 2)
                p.setPen(QColor(T.TEXT))
                p.setFont(f["small"])
                p.drawText(s.rect, Qt.AlignmentFlag.AlignCenter, s.text)
                continue
            if s.role == "record":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(T.blend(T.PANEL, T.GOOD, 0.12)))
                p.drawRoundedRect(s.rect, s.rect.height() / 2, s.rect.height() / 2)
                p.setPen(QColor(T.GOOD))
                p.setFont(f["small"])
                p.drawText(s.rect, Qt.AlignmentFlag.AlignCenter, s.text)
                continue
            if s.role in ("badge", "emblem"):
                key = card.division_key if s.role == "badge" else card.emblem_key
                pm = self.view.icon("division" if s.role == "badge" else "emblem", key)
                if pm is not None and not pm.isNull():
                    scaled = pm.scaled(s.rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                    p.drawPixmap(QPointF(s.rect.left(), s.rect.top() + (s.rect.height() - scaled.height()) / 2), scaled)
                continue
            if s.role == "pad":
                self._pad(p, s.rect)
                continue
            if not s.text:
                continue
            font = fonts.get(s.role) or ("small" if s.role.endswith("_label") else "main")
            p.setFont(f[font])
            p.setPen(QColor(T.TEXT_DIM if s.role in dim or s.role.endswith("_label") else T.TEXT))
            fmx = QFontMetrics(f[font])
            text = s.text if s.full <= s.rect.width() + 0.5 else fmx.elidedText(
                s.text, Qt.TextElideMode.ElideRight, max(0, int(s.rect.width())))
            p.drawText(s.rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

    @staticmethod
    def _pad(p: QPainter, rect: QRectF) -> None:
        """패드 모양(U4) — 이모지 글꼴은 PC 마다 달라 직접 그린다. 둥근 몸통 + 왼쪽 십자 + 오른쪽 단추 둘."""
        h = rect.height() * 0.62
        body = QRectF(rect.left(), rect.center().y() - h / 2, rect.width(), h)
        p.setPen(QPen(QColor(T.TEXT_DIM), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(body, h / 2, h / 2)
        cx, cy, a = body.left() + body.width() * 0.3, body.center().y(), h * 0.22
        p.drawLine(QPointF(cx - a, cy), QPointF(cx + a, cy))
        p.drawLine(QPointF(cx, cy - a), QPointF(cx, cy + a))
        p.setBrush(QColor(T.TEXT_DIM))
        for dx, dy in ((0.66, -0.12), (0.78, 0.12)):
            p.drawEllipse(QPointF(body.left() + body.width() * dx, cy + h * dy), h * 0.09, h * 0.09)

    def tip_at(self, card: MatchCard, rect, base: QFont, pos) -> str:
        for s in self.layout(card, rect, base):
            if s.rect.adjusted(-2, -2, 2, 2).contains(QPointF(pos)):
                role = s.role.removesuffix("_label")
                if role == "opp" and s.full > s.rect.width() + 0.5:
                    return card.opponent
                if role == "date" and card.memo:
                    return "메모: " + card.memo
                if role in ("mark", "memo"):
                    return ("표시: " + card.mark + " · " if card.mark else "") + ("메모: " + card.memo if card.memo else "")
                if role == "record":
                    return "이 경기 기록: " + ", ".join(card.records)
                if role in self.tips:
                    return self.tips[role]
        return ""

    def helpEvent(self, event, view, option, index) -> bool:
        card = index.data(ROW_ROLE) if index.isValid() else None
        tip = self.tip_at(card, option.rect, option.font, event.pos()) if card is not None else ""
        if tip:
            QToolTip.showText(event.globalPos(), tip, view)
            return True
        QToolTip.hideText()
        return False


class MatchCardList(CardListView):
    """경기 목록(65 M2) — 카드 한 줄 = 경기 하나. 더블클릭 → 경기 상세 창(app_main 이 잇는다)."""

    def __init__(self, tips: dict[str, str] | None = None):
        super().__init__()
        self.card_delegate = MatchCardDelegate(self, tips)
        self.setItemDelegate(self.card_delegate)

    def icon_keys(self, row: MatchCard) -> tuple:
        return (("division", row.division_key), ("emblem", row.emblem_key))

    @property
    def show_extra(self) -> bool:
        return self.card_delegate.show_extra

    def set_show_extra(self, on: bool) -> None:
        if self.card_delegate.show_extra != on:
            self.card_delegate.show_extra = on
            self.relayout()


@dataclass
class RateRow:
    """승률 줄 목록 한 줄(65 P4 · M4~M6) — 이름 · 보조 글 · 오른쪽 "N경기 승 무 패 승률 (±차)" · 아래 3색 막대.
    글자는 화면이 다 만들어 넣는다(승률 식 표시는 win_rate_text 그대로). 대리자는 그리기만 한다."""
    label: str
    win: int = 0
    draw: int = 0
    lose: int = 0
    rate_text: str = "—"
    rate: float = 0.0               # 정렬 값
    diff: float | None = None       # 기준 대비 %p — None 이면 칸이 없다(표본 미달·기준 없음)
    sub: str = ""                   # 보조 글(흐림)
    weak: bool = False              # 표본 미달 — 막대·숫자 흐림 + "표본 N"
    sample: str = ""                # weak 일 때 붙는 "표본 N" 글(sample_text)
    rated: int = 0                  # 승률 분모(판정에 쓴 표본 — 테스트가 weak 와 같이 읽는다)
    icon: tuple = ()                # (종류, 키) — 등급 배지 · 엠블럼 · 포메이션
    tip: str = ""
    key: object = None              # 쓰는 쪽 값(닉네임 등)
    recent: int = 0                 # 작을수록 최근(정렬 "최근 경기")
    value: int | None = None        # 정렬 "팀가치 높은 순"(77 B — [상대 팀컬러] 평균 팀가치 · 모르면 None 은 아래)
    other: int = 0                  # 승·무·패가 아닌 경기("오류" 등) — 경기 수에는 든다(집계의 games 와 같게)

    @property
    def games(self) -> int:
        return self.win + self.draw + self.lose + self.other

    @property
    def accessible(self) -> str:
        return f"{self.label} {self.games}경기 {wdl_text(self.win, self.draw, self.lose)} {self.rate_text}"


RATE_SORTS = (("games", "매치수 순"), ("high", "승률 높은 순"), ("low", "승률 낮은 순"), ("recent", "최근 경기 순"))


def sort_rate_rows(rows: list[RateRow], how: str) -> list[RateRow]:
    """줄 목록 정렬(65 대응표) — 승률 순에서는 표본 미달 줄을 늘 아래로(⑧ — 몇 판짜리 100% 가 맨 위에 오지 않게)."""
    if how == "high":
        return sorted(rows, key=lambda r: (r.weak, -r.rate, -r.games))
    if how == "low":
        return sorted(rows, key=lambda r: (r.weak, r.rate, -r.games))
    if how == "recent":
        return sorted(rows, key=lambda r: r.recent)
    if how == "value":
        return sorted(rows, key=lambda r: (r.weak, r.value is None, -(r.value or 0), -r.games))
    return sorted(rows, key=lambda r: (-r.games, r.recent))


class RateRowDelegate(QStyledItemDelegate):
    """승률 줄 그리기 — 자리는 layout() 한 곳(그리기·툴팁·넘침 검사가 같이 읽는다 — MatchCardDelegate 와 같은 약속)."""
    MARGIN = 3
    PAD_X = 10
    PAD_Y = 6
    GAP = 4
    ITEM_GAP = 10

    def __init__(self, view: CardListView, tips: dict[str, str] | None = None):
        super().__init__(view)
        self.view = view
        self.tips = dict(tips or {})

    fonts = staticmethod(MatchCardDelegate.fonts)

    def row_height(self, base: QFont) -> int:
        f = self.fonts(base)
        line = max(QFontMetrics(f["bold"]).height(), QFontMetrics(f["main"]).height())
        return 2 * self.MARGIN + 2 * self.PAD_Y + line + self.GAP + WdlBar.HEIGHT

    def sizeHint(self, option, index) -> QSize:
        return QSize(max(option.rect.width(), 200), self.row_height(option.font))

    def layout(self, row: RateRow, rect, base: QFont) -> list[CardSeg]:
        f = self.fonts(base)
        fm = {k: QFontMetrics(v) for k, v in f.items()}
        r = QRectF(rect).adjusted(0, self.MARGIN, 0, -self.MARGIN)
        left, right = r.left() + self.PAD_X, r.right() - self.PAD_X
        y = r.top() + self.PAD_Y
        h = max(fm["bold"].height(), fm["main"].height())
        segs: list[CardSeg] = []
        # 오른쪽 숫자 — 폭을 먼저 재서 왼쪽 이름이 쓸 수 있는 끝을 정한다
        pw, pd, pl = share_pcts((row.win, row.draw, row.lose))   # 79 — 막대 색마다 %
        pct = lambda n, p: f" {p}%" if n else ""   # noqa: E731 — 0경기 칸은 막대에 색이 없어 % 도 없다
        nums = [("games", f"{row.games:,}경기", "small"), ("win", f"{row.win:,}승{pct(row.win, pw)}", "bold"),
                ("draw", f"{row.draw:,}무{pct(row.draw, pd)}", "bold"), ("lose", f"{row.lose:,}패{pct(row.lose, pl)}", "bold"),
                ("rate", row.rate_text, "bold")]
        if row.diff is not None and not row.weak:
            nums.append(("diff", f"({row.diff:+.1f})", "main"))
        if row.weak and row.sample:
            nums.append(("sample", row.sample, "small"))
        widths = [fm[font].horizontalAdvance(text) for _r, text, font in nums]
        x = right - sum(widths) - self.ITEM_GAP * (len(nums) - 1)
        nums_left = x
        for (role, text, _font), w in zip(nums, widths):
            segs.append(CardSeg(role, QRectF(x, y, w, h), text, w))
            x += w + self.ITEM_GAP
        limit = nums_left - 16
        x = left
        if row.icon:
            ih = fm["main"].height()
            iw = ih * 1.4
            segs.append(CardSeg("icon", QRectF(x, y + (h - ih) / 2, iw, ih), "", 0))
            x += iw + 6
        full = fm["bold"].horizontalAdvance(row.label)
        w = max(0.0, min(full, limit - x))
        segs.append(CardSeg("label", QRectF(x, y, w, h), row.label, full))
        x += w + 8
        if row.sub and x < limit:
            full = fm["small"].horizontalAdvance(row.sub)
            segs.append(CardSeg("sub", QRectF(x, y, max(0.0, min(full, limit - x)), h), row.sub, full))
        segs.append(CardSeg("bar", QRectF(left, y + h + self.GAP, right - left, WdlBar.HEIGHT), "", 0))
        return segs

    def overflow(self, row: RateRow, width: int, base: QFont) -> list[str]:
        """그 폭에서 잘리는 글자 조각 — 보조 글(sub)은 잘려도 된다(툴팁에 같은 글). 이름·숫자가 잘리면 스모크가 FAIL."""
        return [s.role for s in self.layout(row, QRectF(0, 0, width, self.row_height(base)), base)
                if s.text and s.role != "sub" and s.full > s.rect.width() + 0.5]

    @staticmethod
    def colors(row: RateRow) -> dict[str, str]:
        """글자·막대 색 — 테스트가 그림 대신 읽는다. 승·패 숫자와 차이만 색(기준 화면 매치업 줄) · 표본 미달은 흐림."""
        bar = WdlBar.colors_for(row.weak, compact=True)
        if row.weak:
            return {**{k: T.TEXT_DIM for k in ("win", "draw", "lose", "rate", "diff", "label")}, "bar": bar}
        return {"win": T.GOOD, "draw": T.TEXT, "lose": T.LOSE, "rate": T.TEXT, "label": T.TEXT,
                "diff": delta_color(row.diff) if row.diff is not None else T.TEXT_DIM, "bar": bar}

    def paint(self, painter, option, index) -> None:
        row = index.data(ROW_ROLE)
        if row is None:
            return
        painter.save()
        try:
            self._paint(painter, option, row)
        finally:
            painter.restore()

    def _paint(self, p: QPainter, option, row: RateRow) -> None:
        f = self.fonts(option.font)
        col = self.colors(row)
        r = QRectF(option.rect).adjusted(0, self.MARGIN, 0, -self.MARGIN)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = T.PANEL
        if option.state & QStyle.StateFlag.State_MouseOver:
            bg = T.blend(bg, T.TEXT, 0.04)
        path = QPainterPath()
        path.addRoundedRect(r, T.RADIUS_CTRL, T.RADIUS_CTRL)
        p.fillPath(path, QColor(bg))
        if option.state & QStyle.StateFlag.State_Selected:
            p.setPen(QPen(QColor(T.ACCENT), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        fonts = {"games": "small", "sample": "small", "sub": "small", "diff": "main", "label": "bold"}
        for s in self.layout(row, option.rect, option.font):
            if s.role == "bar":
                paint_wdl_strip(p, s.rect, wdl_segments((row.win, row.draw, row.lose), col["bar"]))
                continue
            if s.role == "icon":
                pm = self.view.icon(*row.icon) if row.icon else None
                if pm is not None and not pm.isNull():
                    scaled = pm.scaled(s.rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                    p.drawPixmap(QPointF(s.rect.left(), s.rect.top() + (s.rect.height() - scaled.height()) / 2), scaled)
                continue
            font = fonts.get(s.role, "bold")
            p.setFont(f[font])
            p.setPen(QColor(col.get(s.role, T.TEXT_DIM)))
            text = s.text if s.full <= s.rect.width() + 0.5 else QFontMetrics(f[font]).elidedText(
                s.text, Qt.TextElideMode.ElideRight, max(0, int(s.rect.width())))
            p.drawText(s.rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

    def tip_at(self, row: RateRow, rect, base: QFont, pos) -> str:
        for s in self.layout(row, rect, base):
            if s.rect.adjusted(-2, -2, 2, 2).contains(QPointF(pos)):
                if s.role in self.tips:
                    return self.tips[s.role]
                break
        return row.tip

    def helpEvent(self, event, view, option, index) -> bool:
        row = index.data(ROW_ROLE) if index.isValid() else None
        tip = self.tip_at(row, option.rect, option.font, event.pos()) if row is not None else ""
        if tip:
            QToolTip.showText(event.globalPos(), tip, view)
            return True
        QToolTip.hideText()
        return False


class RateRowList(CardListView):
    """승률 줄 목록(65 P4 첫 부품) — 상대 전적 · 성적 진단 묶음 · 전술 상대 포메이션 · 경기 결과.
    fixed 면 줄 수만큼 높이를 고정한다(스크롤 페이지 안 — 목록 안 스크롤이 겹치지 않게). 그림은 CardListView 의 (종류, 키) 표."""

    def __init__(self, fixed: bool = False, tips: dict[str, str] | None = None):
        super().__init__()
        self.fixed = fixed
        self.rate_delegate = RateRowDelegate(self, tips)
        self.setItemDelegate(self.rate_delegate)
        if fixed:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QListView { background: transparent; border: none; }")

    def icon_keys(self, row: RateRow) -> tuple:
        return (row.icon,) if row.icon else ()

    def set_rows(self, rows: list) -> None:
        super().set_rows(rows)
        self._fit()

    def set_filter(self, pred) -> None:
        super().set_filter(pred)
        self._fit()

    def _fit(self) -> None:
        if self.fixed:
            self.setFixedHeight(self.rowCount() * self.rate_delegate.row_height(self.font()) + 2 * self.frameWidth() + 2)


class _FitMixin:
    """fixed 면 줄 수만큼 높이를 고정한다(스크롤 페이지 안 — 목록 안 스크롤이 겹치지 않게). RateRowList 와 같은 약속."""

    def _setup_fixed(self, fixed: bool) -> None:
        self.fixed = fixed
        if fixed:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QListView { background: transparent; border: none; }")

    def _fit(self) -> None:
        if self.fixed:
            self.setFixedHeight(self.rowCount() * self.itemDelegate().row_height(self.font()) + 2 * self.frameWidth() + 2)


class MetricCell(NamedTuple):
    text: str                       # 값(굵게)
    label: str                      # 값 아래 작은 라벨(흐림)
    color: str | None = None        # 값 색 — None 이면 글자색
    tip: str = ""
    grade: int | None = None        # 강화 칸이면 값 대신 강화 배지(paint_grade_badge) — text 는 str(grade)


def _metric_cell_w(c: MetricCell, bold: QFontMetrics) -> float:
    """칸 값 폭 — 강화 배지면 좌우 여백까지(넥슨 공지 꼴 배지)."""
    return bold.horizontalAdvance(c.text) + (2 * GRADE_BADGE_PAD if c.grade else 0)


@dataclass
class MetricRow:
    """지표 줄 목록 한 줄(67 R0) — 순위 · 그림 · 이름 + 아래 흐린 보조 글 · 오른쪽 숫자 칸 N개(값 + 그 아래 라벨) ·
    바탕을 fill(0~1)만큼 채움. 글자는 화면이 다 만들어 넣는다. 칸 폭은 목록 전체에서 맞춘다(줄마다 숫자가 같은 줄에 선다)."""
    name: str
    sub: str = ""
    cells: tuple = ()                # (MetricCell, …)
    rank: int | None = None
    icon: tuple = ()                 # (종류, 키) — 엠블럼 · 포메이션
    fill: float | None = None        # 바탕 채움 0~1 — None 이면 없음
    dim: bool = False                # 표본 미달 — 전부 흐림
    tip: str = ""
    key: object = None               # 쓰는 쪽 값(팀컬러 라벨 · 구간 번호)
    sort: dict = None                # 정렬 값(쓰는 쪽이 이름 → 값) — 목록은 안 읽는다
    spark: tuple = ()                # 숫자 칸 왼쪽 추이 꺾은선(110 U10 · 값 목록 · 왼쪽이 옛것) — 목록 어느 줄에든 있으면 전 줄이 자리를 비운다

    @property
    def accessible(self) -> str:
        return " ".join([self.name] + [f"{c.label} {c.text}" for c in self.cells])


class MetricRowDelegate(QStyledItemDelegate):
    """지표 줄 그리기 — 자리는 layout() 한 곳(그리기·툴팁·넘침 검사가 같이 읽는다 — RateRowDelegate 와 같은 약속)."""
    MARGIN = 3
    PAD_X = 10
    PAD_Y = 6
    GAP = 2
    CELL_GAP = 16

    def __init__(self, view: CardListView):
        super().__init__(view)
        self.view = view
        self.col_w: list[float] = []     # 칸마다 폭 — measure() 가 목록 전체에서
        self.spark_on = False            # 어느 줄에든 추이 선이 있으면 전 줄이 선 자리를 비운다(줄마다 이름 폭이 같게)
        self.rank_w = 0.0

    fonts = staticmethod(MatchCardDelegate.fonts)

    def row_height(self, base: QFont) -> int:
        f = self.fonts(base)
        return 2 * self.MARGIN + 2 * self.PAD_Y + QFontMetrics(f["bold"]).height() + self.GAP + QFontMetrics(f["small"]).height()

    def sizeHint(self, option, index) -> QSize:
        return QSize(max(option.rect.width(), 200), self.row_height(option.font))

    def measure(self, rows: list, base: QFont) -> None:
        f = self.fonts(base)
        bold, small = QFontMetrics(f["bold"]), QFontMetrics(f["small"])
        n = max((len(r.cells) for r in rows), default=0)
        w = [0.0] * n
        for r in rows:
            for i, c in enumerate(r.cells):
                w[i] = max(w[i], _metric_cell_w(c, bold), small.horizontalAdvance(c.label))
        self.col_w = w
        self.spark_on = any(r.spark for r in rows)
        ranks = [r.rank for r in rows if r.rank is not None]
        self.rank_w = bold.horizontalAdvance(f"{max(ranks):,}") if ranks else 0.0

    def layout(self, row: MetricRow, rect, base: QFont) -> list[CardSeg]:
        f = self.fonts(base)
        fm = {k: QFontMetrics(v) for k, v in f.items()}
        r = QRectF(rect).adjusted(0, self.MARGIN, 0, -self.MARGIN)
        left, right = r.left() + self.PAD_X, r.right() - self.PAD_X
        top = r.top() + self.PAD_Y
        h1, h2 = fm["bold"].height(), fm["small"].height()
        y2 = top + h1 + self.GAP
        segs: list[CardSeg] = []
        widths = [self.col_w[i] if i < len(self.col_w) else _metric_cell_w(c, fm["bold"])
                  for i, c in enumerate(row.cells)]
        x = right - sum(widths) - self.CELL_GAP * max(0, len(widths) - 1)
        cells_left = x
        for i, (c, w) in enumerate(zip(row.cells, widths)):
            segs.append(CardSeg(f"cell{i}", QRectF(x, top, w, h1), c.text, _metric_cell_w(c, fm["bold"])))
            segs.append(CardSeg(f"label{i}", QRectF(x, y2, w, h2), c.label, fm["small"].horizontalAdvance(c.label)))
            x += w + self.CELL_GAP
        limit = cells_left - 16
        x = left
        if self.rank_w:
            text = f"{row.rank:,}" if row.rank is not None else ""
            segs.append(CardSeg("rank", QRectF(x, top, self.rank_w, h1 + self.GAP + h2), text,
                                fm["bold"].horizontalAdvance(text)))
            x += self.rank_w + 10
        if row.icon:
            ih = h1 + self.GAP + h2 - 4
            segs.append(CardSeg("icon", QRectF(x, top + 2, ih * 1.2, ih), "", 0))
            x += ih * 1.2 + 8
        sw = config.U10_SPARK_W
        if self.spark_on and limit - (sw + 12) - x >= config.U10_NAME_ROOM_PX:   # 좁은 목록은 선보다 이름이 먼저
            segs.append(CardSeg("spark", QRectF(cells_left - 12 - sw, top + 2, sw, h1 + self.GAP + h2 - 4), "", 0))
            limit -= sw + 12
        full = fm["bold"].horizontalAdvance(row.name)
        segs.append(CardSeg("name", QRectF(x, top, max(0.0, min(full, limit - x)), h1), row.name, full))
        if row.sub:
            full = fm["small"].horizontalAdvance(row.sub)
            segs.append(CardSeg("sub", QRectF(x, y2, max(0.0, min(full, limit - x)), h2), row.sub, full))
        return segs

    def overflow(self, row: MetricRow, width: int, base: QFont) -> list[str]:
        """그 폭에서 잘리는 글자 조각 — 보조 글은 잘려도 된다(툴팁). 이름·칸이 잘리면 스모크가 FAIL."""
        return [s.role for s in self.layout(row, QRectF(0, 0, width, self.row_height(base)), base)
                if s.text and s.role != "sub" and s.full > s.rect.width() + 0.5]

    @staticmethod
    def colors(row: MetricRow) -> dict[str, str]:
        """글자 색 — 테스트가 그림 대신 읽는다. 칸 값은 쓰는 쪽 색(평균 대비 등) · 표본 미달은 전부 흐림."""
        out = {"name": T.TEXT, "sub": T.TEXT_DIM, "rank": T.TEXT_DIM, "fill": T.ROW_FILL}
        for i, c in enumerate(row.cells):
            out[f"cell{i}"] = T.TEXT_DIM if row.dim else (c.color or T.TEXT)
            out[f"label{i}"] = T.TEXT_DIM
        if row.dim:
            out["name"] = T.TEXT_DIM
        return out

    def paint(self, painter, option, index) -> None:
        row = index.data(ROW_ROLE)
        if row is None:
            return
        painter.save()
        try:
            self._paint(painter, option, row)
        finally:
            painter.restore()

    def _paint(self, p: QPainter, option, row: MetricRow) -> None:
        f = self.fonts(option.font)
        col = self.colors(row)
        r = QRectF(option.rect).adjusted(0, self.MARGIN, 0, -self.MARGIN)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = T.PANEL
        if option.state & QStyle.StateFlag.State_MouseOver:
            bg = T.blend(bg, T.TEXT, 0.04)
        path = QPainterPath()
        path.addRoundedRect(r, T.RADIUS_CTRL, T.RADIUS_CTRL)
        p.fillPath(path, QColor(bg))
        if row.fill:
            p.save()
            p.setClipPath(path)
            p.fillRect(QRectF(r.left(), r.top(), r.width() * min(1.0, max(0.0, row.fill)), r.height()), QColor(col["fill"]))
            p.restore()
        if option.state & QStyle.StateFlag.State_Selected:
            p.setPen(QPen(QColor(T.ACCENT), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        for s in self.layout(row, option.rect, option.font):
            if s.role == "icon":
                pm = self.view.icon(*row.icon) if row.icon else None
                if pm is not None and not pm.isNull():
                    scaled = pm.scaled(s.rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                    p.drawPixmap(QPointF(s.rect.left() + (s.rect.width() - scaled.width()) / 2,
                                         s.rect.top() + (s.rect.height() - scaled.height()) / 2), scaled)
                continue
            if s.role == "spark":
                self.paint_spark(p, s.rect, row.spark)
                continue
            if s.role.startswith("cell") and row.cells[int(s.role[4:])].grade:
                g = row.cells[int(s.role[4:])].grade
                bw = min(s.full, s.rect.width())
                paint_grade_badge(p, QRectF(s.rect.right() - bw, s.rect.top(), bw, s.rect.height()), g, f["bold"])
                continue
            font = "small" if s.role == "sub" or s.role.startswith("label") else "bold"
            align = Qt.AlignmentFlag.AlignLeft
            if s.role.startswith(("cell", "label", "rank")):
                align = Qt.AlignmentFlag.AlignRight
            p.setFont(f[font])
            p.setPen(QColor(col.get(s.role, T.TEXT_DIM)))
            text = s.text if s.full <= s.rect.width() + 0.5 else QFontMetrics(f[font]).elidedText(
                s.text, Qt.TextElideMode.ElideRight, max(0, int(s.rect.width())))
            p.drawText(s.rect, Qt.AlignmentFlag.AlignVCenter | align, text)

    @staticmethod
    def spark_points(values, rect: QRectF) -> list[QPointF]:
        """추이 값 → rect 안 점(왼쪽이 옛것 · 줄마다 자기 최소~최대로 눈금 — 값이 다 같으면 가운데 가로선). 점이 둘 미만이면 빈 목록. 테스트가 읽는다."""
        if len(values) < 2:
            return []
        lo, hi = min(values), max(values)
        step = rect.width() / (len(values) - 1)
        return [QPointF(rect.left() + i * step,
                        rect.center().y() if hi == lo else rect.bottom() - (v - lo) / (hi - lo) * rect.height())
                for i, v in enumerate(values)]

    def paint_spark(self, p: QPainter, rect: QRectF, values) -> None:
        pts = self.spark_points(values, rect)
        if not pts:
            return
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        p.setPen(QPen(QColor(T.ACCENT), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def tip_at(self, row: MetricRow, rect, base: QFont, pos) -> str:
        for s in self.layout(row, rect, base):
            if s.rect.adjusted(-2, -2, 2, 2).contains(QPointF(pos)):
                if s.role.startswith(("cell", "label")):
                    c = row.cells[int(s.role[4:] if s.role.startswith("cell") else s.role[5:])]
                    if c.tip:
                        return c.tip
                if s.role in ("name", "sub") and s.full > s.rect.width() + 0.5:
                    return f"{row.name} {row.sub}".strip()
                break
        return row.tip

    def helpEvent(self, event, view, option, index) -> bool:
        row = index.data(ROW_ROLE) if index.isValid() else None
        tip = self.tip_at(row, option.rect, option.font, event.pos()) if row is not None else ""
        if tip:
            QToolTip.showText(event.globalPos(), tip, view)
            return True
        QToolTip.hideText()
        return False


class MetricRowList(_FitMixin, CardListView):
    """지표 줄 목록(67 R0 — 팀컬러 목록 · 구단가치 구간 · 메타 변화 · 포지션 특성). 거르기는 모델 안(CardListView) ·
    칸 폭은 set_rows 때 전체 줄에서 잰다(거르기로 줄이 바뀌어도 칸이 흔들리지 않게)."""

    def __init__(self, fixed: bool = False):
        super().__init__()
        self.metric_delegate = MetricRowDelegate(self)
        self.setItemDelegate(self.metric_delegate)
        self._setup_fixed(fixed)

    def icon_keys(self, row: MetricRow) -> tuple:
        return (row.icon,) if row.icon else ()

    def set_rows(self, rows: list) -> None:
        self.metric_delegate.measure(rows, self.font())
        super().set_rows(rows)
        self._fit()

    def set_filter(self, pred) -> None:
        super().set_filter(pred)
        self._fit()


@dataclass
class AvgBar:
    """평균 막대 줄 한 줄(67 R0) — 이름 · 가로 막대(기준선 위/아래 색) · 오른쪽 값 + 흐린 인원. value None 이면 막대 없이 "—"."""
    name: str
    value: float | None
    text: str                        # 값 글자(단위 포함)
    n_text: str = ""                 # 흐린 보조(인원 등)
    icon: tuple = ()
    key: object = None
    tip: str = ""
    mark: float | None = None        # 143 7 — 막대 위 흰 눈금 값(내 점수 등). 없으면 지금 그림 그대로 · 막대 폭 밖이면 끝에 붙인다
    strong: bool = False             # 143 7 — 내 줄(이름·값을 강조 색으로)

    @property
    def accessible(self) -> str:
        return f"{self.name} {self.text} {self.n_text}".strip()


class AvgBarDelegate(QStyledItemDelegate):
    MARGIN = 2
    PAD_X = 10
    PAD_Y = 4
    BAR_H = 10
    BAR_MIN_W = 2.0                  # 기준과 아주 조금 다른 값도 방향이 보이게
    MARK_W = 2.0                     # 143 7 눈금 폭
    NAME_MAX = 0.4                   # 이름 칸 상한(폭 대비)

    def __init__(self, view: "AvgBarList"):
        super().__init__(view)
        self.view = view

    fonts = staticmethod(MatchCardDelegate.fonts)

    def row_height(self, base: QFont) -> int:
        f = self.fonts(base)
        return 2 * self.MARGIN + 2 * self.PAD_Y + max(QFontMetrics(f["bold"]).height(), self.BAR_H)

    def sizeHint(self, option, index) -> QSize:
        return QSize(max(option.rect.width(), 200), self.row_height(option.font))

    def layout(self, row: AvgBar, rect, base: QFont) -> list[CardSeg]:
        f = self.fonts(base)
        bold, small = QFontMetrics(f["bold"]), QFontMetrics(f["small"])
        r = QRectF(rect).adjusted(0, self.MARGIN, 0, -self.MARGIN)
        left, right = r.left() + self.PAD_X, r.right() - self.PAD_X
        h = bold.height()
        y = r.top() + (r.height() - h) / 2
        v = self.view
        segs: list[CardSeg] = []
        x = right - v.n_w
        segs.append(CardSeg("n", QRectF(x, y, v.n_w, h), row.n_text, small.horizontalAdvance(row.n_text)))
        x -= v.text_w + (8 if v.n_w else 0)
        segs.append(CardSeg("text", QRectF(x, y, v.text_w, h), row.text, bold.horizontalAdvance(row.text)))
        bar_right = x - 12
        nx = left
        if row.icon:
            segs.append(CardSeg("icon", QRectF(nx, y, h * 1.2, h), "", 0))
            nx += h * 1.2 + 6
        name_w = min(v.name_w, (right - left) * self.NAME_MAX)
        full = bold.horizontalAdvance(row.name)
        segs.append(CardSeg("name", QRectF(nx, y, min(full, name_w), h), row.name, full))
        bar_left = left + (h * 1.2 + 6 if v.has_icon else 0) + name_w + 12
        width = max(0.0, bar_right - bar_left)
        top = r.top() + (r.height() - self.BAR_H) / 2
        segs.append(CardSeg("track", QRectF(bar_left, top, width, self.BAR_H), "", 0))
        if row.value is not None and v.max_dev > 0 and row.value != v.base:
            # 80 — 기준(가운데 점선)에서 좌우로. 0 에서 재면 값이 비슷한 줄끼리 막대가 거의 같았다(피드백 18)
            mid = bar_left + width / 2
            bw = max(self.BAR_MIN_W, width / 2 * abs(row.value - v.base) / v.max_dev)
            segs.append(CardSeg("bar", QRectF(mid if row.value > v.base else mid - bw, top, bw, self.BAR_H), "", 0))
        if row.mark is not None and width > 0:
            mid = bar_left + width / 2
            f = (row.mark - v.base) / v.max_dev if v.max_dev > 0 else 0.0
            x = mid + width / 2 * max(-1.0, min(1.0, f))
            segs.append(CardSeg("mark", QRectF(x - self.MARK_W / 2, top - 3, self.MARK_W, self.BAR_H + 6), "", 0))
        return segs

    def overflow(self, row: AvgBar, width: int, base: QFont) -> list[str]:
        return [s.role for s in self.layout(row, QRectF(0, 0, width, self.row_height(base)), base)
                if s.text and s.role != "name" and s.full > s.rect.width() + 0.5]

    def colors(self, row: AvgBar) -> dict[str, str]:
        """기준(평균) 위가 좋음이면 위 = 강조 채움 · 아래 = 주의 채움(higher_better=False 면 뒤집는다 — 판수는 적을수록 좋다)."""
        above = row.value is not None and row.value >= self.view.base
        good = above if self.view.higher_better else not above
        # 79 — 기준(점선) 이상 = 좋음 초록 · 아래 = 나쁨 빨강(예전 강조 초록 / 주의 노랑은 뜻이 안 읽혔다 — 피드백 18)
        ink = T.ACCENT if row.strong else T.TEXT
        return {"bar": T.GOOD_FILL if good else T.BAD_FILL, "text": ink, "n": T.TEXT_DIM, "name": ink,
                "track": T.PANEL_2, "base": T.TEXT_DIM, "mark": T.TEXT}

    def paint(self, painter, option, index) -> None:
        row = index.data(ROW_ROLE)
        if row is None:
            return
        painter.save()
        try:
            self._paint(painter, option, row)
        finally:
            painter.restore()

    def _paint(self, p: QPainter, option, row: AvgBar) -> None:
        f = self.fonts(option.font)
        col = self.colors(row)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        segs = self.layout(row, option.rect, option.font)
        for s in segs:
            if s.role in ("track", "bar", "mark"):
                path = QPainterPath()
                path.addRoundedRect(s.rect, T.BAR_RADIUS, T.BAR_RADIUS)
                p.fillPath(path, QColor(col[s.role]))
                continue
            if s.role == "icon":
                pm = self.view.icon(*row.icon) if row.icon else None
                if pm is not None and not pm.isNull():
                    scaled = pm.scaled(s.rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                    p.drawPixmap(QPointF(s.rect.left(), s.rect.top() + (s.rect.height() - scaled.height()) / 2), scaled)
                continue
            font = "small" if s.role == "n" else "bold"
            p.setFont(f[font])
            p.setPen(QColor(col.get(s.role, T.TEXT)))
            text = s.text if s.full <= s.rect.width() + 0.5 else QFontMetrics(f[font]).elidedText(
                s.text, Qt.TextElideMode.ElideRight, max(0, int(s.rect.width())))
            align = Qt.AlignmentFlag.AlignLeft if s.role == "name" else Qt.AlignmentFlag.AlignRight
            p.drawText(s.rect, Qt.AlignmentFlag.AlignVCenter | align, text)
        track = next((s for s in segs if s.role == "track"), None)
        if track is not None:
            x = track.rect.center().x()
            pen = QPen(QColor(col["base"]), 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(x, track.rect.top() - 3), QPointF(x, track.rect.bottom() + 3))

    def helpEvent(self, event, view, option, index) -> bool:
        row = index.data(ROW_ROLE) if index.isValid() else None
        tip = (row.tip or (row.name if row is not None else "")) if row is not None else ""
        if tip:
            QToolTip.showText(event.globalPos(), tip, view)
            return True
        QToolTip.hideText()
        return False


class AvgBarList(_FitMixin, CardListView):
    """평균 막대 줄 목록(67 R0 — 구단가치 구간별 · 팀컬러별 100판당 · 달성 판수). base = 기준선(평균) ·
    higher_better=False 면 기준 아래가 강조(3회차 M8 — 달성 판수는 적을수록 좋다).
    막대는 가운데 기준선에서 좌우로(80) — 길이는 기준과의 차이 ÷ 목록에서 가장 큰 차이."""

    def __init__(self, fixed: bool = True, higher_better: bool = True):
        super().__init__()
        self.higher_better = higher_better
        self.base = 0.0
        self.max_dev = 0.0
        self.name_w = self.text_w = self.n_w = 0.0
        self.has_icon = False
        self.bar_delegate = AvgBarDelegate(self)
        self.setItemDelegate(self.bar_delegate)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._setup_fixed(fixed)

    def icon_keys(self, row: AvgBar) -> tuple:
        return (row.icon,) if row.icon else ()

    def set_rows(self, rows: list, base: float | None = None) -> None:
        """base None 이면 값 있는 줄의 평균."""
        vals = [r.value for r in rows if r.value is not None]
        self.base = base if base is not None else (sum(vals) / len(vals) if vals else 0.0)
        self.max_dev = max((abs(x - self.base) for x in vals), default=0.0)
        f = AvgBarDelegate.fonts(self.font())
        bold, small = QFontMetrics(f["bold"]), QFontMetrics(f["small"])
        self.name_w = max((bold.horizontalAdvance(r.name) for r in rows), default=0)
        self.text_w = max((bold.horizontalAdvance(r.text) for r in rows), default=0)
        self.n_w = max((small.horizontalAdvance(r.n_text) for r in rows), default=0)
        self.has_icon = any(r.icon for r in rows)
        super().set_rows(rows)
        self._fit()


class ShotTypeRows(QWidget):
    """슛 타입 분포(65 M6 · ④ M8 이 같이 쓴다) — 줄마다 이름 · "시도 N · 유효 N · 골 N" · 누적 막대(골 ⊂ 유효 ⊂ 시도 ·
    길이는 가장 많은 줄 대비) · 전환율(골 ÷ 시도). 시도가 min_shots 미만이면 전환율을 숨기고 막대를 흐린다(작은 표본 규칙)."""
    BAR_H = 8

    def __init__(self, tone: str = T.GOOD_FILL, stacked: bool = False):
        super().__init__()
        self.tone = tone
        self.stacked = stacked   # 좁은 자리(슛 맵 오른쪽 패널) — 시도·유효·골 글을 이름 아래 줄로
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(4)
        self.grid.setColumnStretch(1 if stacked else 2, 1)
        self.rows: list[tuple] = []   # (이름, 시도, 유효(골 포함), 골, 전환율 글) — 테스트가 읽는다

    def set_data(self, buckets, min_shots: int) -> None:
        """buckets: stats.ShotBucket 목록(label · shots · on_target(골 포함) · goals)."""
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        self.rows = []
        peak = max((b.shots for b in buckets), default=0)
        for i, b in enumerate(buckets):
            weak = core.is_weak(b.shots, min_shots)
            conv = f"{b.goals / b.shots * 100:.0f}%" if b.shots and not weak else NA
            self.rows.append((b.label, b.shots, b.on_target, b.goals, conv))
            name = QLabel(b.label)
            name.setStyleSheet(f"color: {T.TEXT};")
            parts = (b.goals, b.on_target - b.goals, b.shots - b.on_target)
            # 79 — 막대 세 색마다 %. 골 몫은 오른쪽 전환율 칸(골 ÷ 시도)이 말하고, 막힘·빗나감도 같은 식(÷ 시도 · 보통
            # 반올림 — 전환율과 반올림이 갈리면 "골 39%" 옆에 "40%" 가 선다). 작은 표본이면 전환율처럼 % 를 숨긴다
            share = (lambda n: f" {n / b.shots * 100:.0f}%") if b.shots and not weak else (lambda n: "")
            counts = QLabel(f"시도 {b.shots:,} · 골 {b.goals:,} · 막힘 {parts[1]:,}{share(parts[1])}"
                            f" · 빗나감 {parts[2]:,}{share(parts[2])}")
            # 79 — % 가 붙어 글이 길어졌다. 줄바꿈을 허락해야 최소 폭이 글 한 줄 폭이 되지 않는다
            # (안 하면 [경기 결과]·구단주 비교 슛 지도가 1280 창에서 가로로 넘쳤다 — 스모크 실측 962 < 1161)
            counts.setWordWrap(True)
            counts.setStyleSheet(f"color: {T.TEXT_DIM};")
            strip = _StackStrip(self, parts, peak, self.tone, weak)
            rate = QLabel(conv)
            rate.setStyleSheet(f"color: {T.TEXT_DIM if weak else T.TEXT}; font-weight: bold;")
            rate.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            rate.setToolTip(f"골 ÷ 시도. 시도가 {min_shots}회 미만이면 숨깁니다." if weak else "골 ÷ 시도")
            if self.stacked:
                counts.setStyleSheet(f"color: {T.TEXT_DIM}; font-size: {T.PX_M}px;")
                for c, wdg in enumerate((name, strip, rate)):
                    self.grid.addWidget(wdg, 2 * i, c)
                self.grid.addWidget(counts, 2 * i + 1, 0, 1, 3)
                continue
            for c, wdg in enumerate((name, counts, strip, rate)):
                self.grid.addWidget(wdg, i, c)


class _StackStrip(QWidget):
    """ShotTypeRows 의 누적 막대 — (골, 막힌 유효, 빗나감) 을 가장 많은 줄 대비 길이로."""

    def __init__(self, parent: QWidget, parts: tuple[int, int, int], peak: int, tone: str, weak: bool):
        super().__init__(parent)
        self.parts, self.peak, self.weak = parts, peak, weak
        cols = [tone, T.blend(T.PANEL, tone, 0.45), T.blend(T.PANEL, T.TEXT_DIM, WdlBar.DRAW_MIX)]
        self.cols = [T.blend(T.PANEL_2, c, T.WEAK_MIX) for c in cols] if weak else cols
        self.setFixedHeight(ShotTypeRows.BAR_H)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        total = sum(self.parts)
        span = r.width() * (total / self.peak if self.peak else 0)
        segs = [(n / total * span / r.width(), c) for n, c in zip(self.parts, self.cols) if n] if total else []
        paint_wdl_strip(p, r, segs)
        p.end()


class MeterBar(QWidget):
    """한 값 막대(65 M7 패스 성공률) — 바탕 띠 위에 frac(0~1)만큼 한 색. weak 면 바탕 쪽으로 흐린다(표본 흐림 WEAK_MIX).
    그리기는 승무패 띠와 같은 paint_wdl_strip(모서리·바탕 트랙이 갈리지 않게)."""
    HEIGHT = 6

    def __init__(self, frac: float, color: str, weak: bool = False):
        super().__init__()
        self.frac = max(0.0, min(frac, 1.0))
        self.color = T.blend(T.PANEL_2, color, T.WEAK_MIX) if weak else color
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_wdl_strip(p, QRectF(self.rect()), [(self.frac, self.color)] if self.frac else [])
        p.end()


@dataclass
class ScorerRow:
    """골·어시스트 순위 한 줄(65 M8) — 글자는 화면이 만든다. season = 시즌 배지 그림 키 · grade = 강화(배지)."""
    rank: int
    name: str
    goals: int
    assists: int
    grade: int = 0
    season: object = None
    tip: str = ""

    @property
    def accessible(self) -> str:
        return f"{self.rank}위 {self.name} {self.goals}골 {self.assists}어시"


class ScorerDelegate(QStyledItemDelegate):
    """순위 줄 그리기 — 순위 · 시즌 배지 · 이름 · 강화 배지 · 오른쪽 "N골 M어시". 자리는 layout() 한 곳(RateRowDelegate 와 같은 약속)."""
    PAD_X = 8
    PAD_Y = 4
    BADGE_PAD = 6
    ITEM_GAP = 8

    def __init__(self, view: CardListView):
        super().__init__(view)
        self.view = view

    fonts = staticmethod(MatchCardDelegate.fonts)

    def row_height(self, base: QFont) -> int:
        return 2 * self.PAD_Y + QFontMetrics(self.fonts(base)["bold"]).height() + 2

    def sizeHint(self, option, index) -> QSize:
        return QSize(max(option.rect.width(), 160), self.row_height(option.font))

    def layout(self, row: ScorerRow, rect, base: QFont) -> list[CardSeg]:
        f = self.fonts(base)
        fm = {k: QFontMetrics(v) for k, v in f.items()}
        r = QRectF(rect)
        left, right = r.left() + self.PAD_X, r.right() - self.PAD_X
        h = fm["bold"].height()
        y = r.top() + (r.height() - h) / 2
        segs: list[CardSeg] = []
        nums = [("goals", f"{row.goals}골", "bold"), ("assists", f"{row.assists}어시", "main")]
        widths = [fm[font].horizontalAdvance(text) for _r, text, font in nums]
        x = right - sum(widths) - self.ITEM_GAP
        limit = x - self.ITEM_GAP
        for (role, text, _font), w in zip(nums, widths):
            segs.append(CardSeg(role, QRectF(x, y, w, h), text, w))
            x += w + self.ITEM_GAP
        rank = f"{row.rank}"
        rw = fm["small"].horizontalAdvance("00")
        segs.append(CardSeg("rank", QRectF(left, y, rw, h), rank, fm["small"].horizontalAdvance(rank)))
        x = left + rw + 6
        ih = fm["main"].height()
        segs.append(CardSeg("icon", QRectF(x, y + (h - ih) / 2, ih * 1.4, ih), "", 0))
        x += ih * 1.4 + 6
        badge = f"{row.grade}" if row.grade >= 1 else ""
        bw = fm["small"].horizontalAdvance(badge) + 2 * self.BADGE_PAD if badge else 0
        full = fm["bold"].horizontalAdvance(row.name)
        w = max(0.0, min(full, limit - x - (bw + 6 if bw else 0)))
        segs.append(CardSeg("name", QRectF(x, y, w, h), row.name, full))
        if badge:
            segs.append(CardSeg("grade", QRectF(x + w + 6, y + 1, bw, h - 2), badge, bw))
        return segs

    def overflow(self, row: ScorerRow, width: int, base: QFont) -> list[str]:
        """그 폭에서 잘리거나 겹치는 조각 — 이름은 잘려도 된다(툴팁에 전체) · 숫자·배지가 잘리거나 이름 자리(순위·배지 뒤)를
        파고들면 스모크가 FAIL(숫자는 오른쪽부터 제 폭대로 놓여 폭으로는 안 잘린다 — 왼쪽 끝으로 잰다)."""
        segs = self.layout(row, QRectF(0, 0, width, self.row_height(base)), base)
        name_left = next(s.rect.left() for s in segs if s.role == "name")
        return [s.role for s in segs if s.text and s.role != "name"
                and (s.full > s.rect.width() + 0.5 or (s.role in ("goals", "assists") and s.rect.left() < name_left - 0.5))]

    def paint(self, painter, option, index) -> None:
        row = index.data(ROW_ROLE)
        if row is None:
            return
        painter.save()
        try:
            self._paint(painter, option, row)
        finally:
            painter.restore()

    def _paint(self, p: QPainter, option, row: ScorerRow) -> None:
        f = self.fonts(option.font)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(option.rect, QColor(T.blend(T.PANEL, T.TEXT, 0.04)))
        colors = {"rank": T.TEXT_DIM, "name": T.TEXT, "goals": T.GOOD, "assists": T.TEXT}
        fonts = {"rank": "small", "name": "bold", "goals": "bold", "assists": "main", "grade": "small"}
        for s in self.layout(row, option.rect, option.font):
            if s.role == "icon":
                pm = self.view.icon("season", row.season)
                if pm is not None and not pm.isNull():
                    scaled = pm.scaled(s.rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                    p.drawPixmap(QPointF(s.rect.left(), s.rect.top() + (s.rect.height() - scaled.height()) / 2), scaled)
                continue
            font = f[fonts[s.role]]
            p.setFont(font)
            if s.role == "grade":
                paint_grade_badge(p, s.rect, int(s.text), font)
                continue
            p.setPen(QColor(colors[s.role]))
            text = s.text if s.full <= s.rect.width() + 0.5 else QFontMetrics(font).elidedText(
                s.text, Qt.TextElideMode.ElideRight, max(0, int(s.rect.width())))
            align = Qt.AlignmentFlag.AlignRight if s.role == "rank" else Qt.AlignmentFlag.AlignLeft
            p.drawText(s.rect, Qt.AlignmentFlag.AlignVCenter | align, text)

    def helpEvent(self, event, view, option, index) -> bool:
        row = index.data(ROW_ROLE) if index.isValid() else None
        if row is not None and row.tip:
            QToolTip.showText(event.globalPos(), row.tip, view)
            return True
        QToolTip.hideText()
        return False


class ScorerList(CardListView):
    """골·어시스트 순위(65 M8 · 슛 맵 오른쪽) — 줄 수만큼 높이 고정(스크롤 패널 안). 시즌 배지는 CardListView 의 그림 표."""

    def __init__(self):
        super().__init__()
        self.scorer_delegate = ScorerDelegate(self)
        self.setItemDelegate(self.scorer_delegate)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QListView { background: transparent; border: none; }")

    def icon_keys(self, row: ScorerRow) -> tuple:
        return (("season", row.season),)

    def set_rows(self, rows: list) -> None:
        super().set_rows(rows)
        self.setFixedHeight(self.rowCount() * self.scorer_delegate.row_height(self.font()) + 2 * self.frameWidth() + 2)


class BarRow(QWidget):
    """유형별 골 한 줄 — 이름 · 골수 · 비율 · 막대."""

    def __init__(self, name: str, count: int, total: int, color: str):
        super().__init__()
        pct = (count / total * 100) if total else 0.0
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        lb = QLabel(name)
        lb.setStyleSheet(f"color: {T.TEXT};")
        n = QLabel(f"{count}골")
        n.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
        p = QLabel(f"({pct:.1f}%)")
        p.setStyleSheet(f"color: {T.TEXT_DIM};")
        top.addWidget(lb)
        top.addStretch(1)
        top.addWidget(n)
        top.addWidget(p)
        v.addLayout(top)

        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(int(pct * 10))
        bar.setTextVisible(False)
        bar.setFixedHeight(4)
        bar.setStyleSheet(
            f"QProgressBar {{ background: {T.PANEL_2}; border: none;"
            f" border-radius: 2px; }}"
            f"QProgressBar::chunk {{ background: {color}; border-radius: 2px; }}")
        v.addWidget(bar)


class Segmented(QFrame):
    """작은 전환 단추 묶음(66 G2 — [일별 | 시간별]). 하나만 눌린다 · 못 고르는 칸은 set_option_enabled 로 끄고 이유는 툴팁."""
    changed = Signal(int)

    def __init__(self, options: list[str], current: int = 0):
        super().__init__()
        self.setObjectName("segmented")
        self._qss(6, 5)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self.buttons: list[QPushButton] = []
        for i, text in enumerate(options):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setChecked(i == current)
            b.clicked.connect(lambda _=False, k=i: self.set_current(k, emit=True))
            lay.addWidget(b)
            self.buttons.append(b)
        self._current = current
        # 알약(86 A2) — 단추 높이를 먼저 고정하고 틀은 그 높이 + 여백으로(틀 모서리 = 틀 높이 절반 · 안쪽 단추도 제 절반)
        inner = min((pill_radius(b) for b in self.buttons), default=5)
        self._qss(pill_radius(self), inner)

    def _qss(self, outer: int, inner: int) -> None:
        self.setStyleSheet(
            f"QFrame#segmented {{ border: 1px solid {T.BORDER}; border-radius: {outer}px; }}"
            f"QFrame#segmented QPushButton {{ border: none; border-radius: {inner}px; padding: 2px 12px;"
            f" background: transparent; color: {T.TEXT_DIM}; }}"
            f"QFrame#segmented QPushButton:checked {{ background: {T.ACCENT_SOFT}; color: {T.ACCENT}; }}")

    def current(self) -> int:
        return self._current

    def set_current(self, i: int, emit: bool = False) -> None:
        for k, b in enumerate(self.buttons):
            b.setChecked(k == i)
        if i != self._current:
            self._current = i
            if emit:
                self.changed.emit(i)

    def set_option_enabled(self, i: int, enabled: bool, tip: str = "") -> None:
        self.buttons[i].setEnabled(enabled)
        self.buttons[i].setToolTip(tip)


class ChoiceChips(Segmented):
    """콤보 꼴로 다루는 칩 묶음(67 R1) — findData · currentData · setCurrentIndex · currentIndexChanged.
    거르기 상태를 콤보와 칩이 같이 쓸 때(app_main._tc_filters — 한 곳이 값을 바꾸면 나머지를 신호 없이 맞춘다)."""
    currentIndexChanged = Signal(int)

    def __init__(self, items: list[tuple[str, object]], current: int = 0):
        super().__init__([t for t, _d in items], current)
        self._data = [d for _t, d in items]
        self.changed.connect(self.currentIndexChanged)

    def count(self) -> int:
        return len(self._data)

    def findData(self, data) -> int:
        return self._data.index(data) if data in self._data else -1

    def itemData(self, i: int):
        return self._data[i]

    def currentIndex(self) -> int:
        return self._current

    def currentData(self):
        return self._data[self._current] if 0 <= self._current < len(self._data) else None

    def currentText(self) -> str:
        return self.buttons[self._current].text() if 0 <= self._current < len(self.buttons) else ""

    def setCurrentIndex(self, i: int) -> None:
        self.set_current(i, emit=True)


def chip_toggle(text: str) -> QPushButton:
    """켜고 끄는 칩 하나(67 R1 [비주류]) — QCheckBox 와 같은 setChecked/toggled. 모양은 Segmented 의 눌린 칸."""
    b = QPushButton(text)
    b.setCheckable(True)
    b.setObjectName("chipToggle")

    def qss(r: int) -> str:
        return (f"QPushButton#chipToggle {{ border: 1px solid {T.BORDER}; border-radius: {r}px; padding: 2px 12px;"
                f" background: transparent; color: {T.TEXT_DIM}; }}"
                f"QPushButton#chipToggle:checked {{ background: {T.ACCENT_SOFT}; color: {T.ACCENT}; border-color: {T.ACCENT_SOFT}; }}")
    b.setStyleSheet(qss(6))
    b.setStyleSheet(qss(pill_radius(b)))   # 알약(86 A2)
    return b


class IconCombo(NoScrollComboBox):
    """줄마다 작은 그림이 붙는 콤보(81 — 선수로 구단주 찾기의 시즌 아이콘). 그림은 줄 목록과 같은 길로 받는다
    (app_main._start_list_icons — icon_entries · icon · put_icon)."""
    ICON_PX = 20

    def __init__(self, min_chars: int):
        super().__init__()
        self._icons: dict[tuple, QPixmap] = {}
        self._row_keys: list[tuple] = []
        self.setIconSize(QSize(self.ICON_PX, self.ICON_PX))
        # 후보 글자 길이로 콤보가 늘면 옆 칸이 글자 두 개 폭으로 눌렸다(81 실제 창) — 폭은 글자 수로 정한다
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(min_chars)

    def set_icon_items(self, rows: list[tuple]) -> None:
        """rows: (글자, 값, (종류, 키) | ()) — 받아 둔 그림은 바로 붙는다."""
        self.clear()
        self._row_keys = []
        for text, data, key in rows:
            self.addItem(text, data)
            self._row_keys.append(key)
            pm = self._icons.get(key)
            if pm is not None:
                self.setItemIcon(self.count() - 1, QIcon(pm))

    def icon_entries(self) -> set:
        return {k for k in self._row_keys if k and k[1] is not None}

    def icon(self, kind: str, key) -> QPixmap | None:
        return self._icons.get((kind, key))

    def put_icon(self, kind: str, key, pm: QPixmap) -> None:
        self._icons[(kind, key)] = pm
        for i, k in enumerate(self._row_keys):
            if k == (kind, key):
                self.setItemIcon(i, QIcon(pm))


class GridPicker(QFrame):
    """GridPickCombo 의 펼침 — 창의 자식이라 창 밖으로 안 나간다(피드백 13: 팀컬러 수십 개 목록이 화면 아래로 넘어갔다).
    모달이 아니다(바깥을 누르거나 Esc 면 닫힌다). 고른 값은 콤보가 들고 있어 currentIndexChanged 흐름이 그대로다."""
    TILE_W = 170
    TILE_H = 38
    ICON_PX = 26
    MARGIN = 8           # 창 가장자리와 띄울 폭
    MAX_H = 420

    def __init__(self, combo: "GridPickCombo", search: QLineEdit):
        super().__init__()
        self.combo = combo
        self.search = search
        self._icons: dict[tuple, QPixmap] = {}
        self.setObjectName("gridPick")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(f"QFrame#gridPick {{ background: {T.PANEL}; border: 1px solid {T.CARD_BORDER};"
                           f" border-radius: {T.RADIUS_CARD}px; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(4)
        search.setMaximumWidth(16777215)
        v.addWidget(search)
        self.list = QListWidget()
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setWordWrap(False)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setIconSize(QSize(self.ICON_PX, self.ICON_PX))
        self.list.itemClicked.connect(self._pick)
        v.addWidget(self.list, 1)
        search.returnPressed.connect(self._pick_first)
        self.hide()

    # 줄 목록과 같은 그림 길(app_main._start_list_icons)
    def icon_entries(self) -> set:
        keys = (self.combo.icon_of(self.combo.itemText(i)) for i in range(self.combo.count()))
        return {k for k in keys if k and k[1] is not None}

    def icon(self, kind: str, key) -> QPixmap | None:
        return self._icons.get((kind, key))

    def put_icon(self, kind: str, key, pm: QPixmap) -> None:
        self._icons[(kind, key)] = pm
        for r in range(self.list.count()):
            it = self.list.item(r)
            if self.combo.icon_of(it.text()) == (kind, key):
                it.setIcon(QIcon(pm))

    def fill(self) -> None:
        self.list.clear()
        for i in range(self.combo.count()):
            text = self.combo.itemText(i)
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, i)
            it.setToolTip(text)
            pm = self._icons.get(self.combo.icon_of(text))
            if pm is not None:
                it.setIcon(QIcon(pm))
            self.list.addItem(it)
        self.list.setCurrentRow(self.combo.currentIndex())
        self._apply_tiles()

    def _apply_tiles(self) -> None:
        cols = config.TC_GRID_COLS
        bar = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        self.list.setGridSize(QSize(max((self.list.width() - bar - 2 * self.list.frameWidth()) // cols, 1), self.TILE_H))

    def open(self) -> None:
        win = self.combo.window()
        if self.parentWidget() is not win:
            self.setParent(win)
        self.fill()
        self.place()
        self.show()
        self.raise_()
        self.search.setFocus()
        self._apply_tiles()   # 보인 뒤의 폭으로
        QApplication.instance().installEventFilter(self)

    def place(self) -> None:
        """콤보 바로 아래 — 아래 자리가 모자라고 위가 더 넓으면 위로. 어느 쪽이든 창 안."""
        win, m = self.parentWidget(), self.MARGIN
        cols = config.TC_GRID_COLS
        w = self.TILE_W * cols + 40   # MIN_WINDOW 폭(1280) 안에 늘 든다
        top = self.combo.mapTo(win, QPoint(0, 0))
        below_y = top.y() + self.combo.height()
        rows = -(-self.combo.count() // cols)
        want = min(self.MAX_H, self.search.sizeHint().height() + rows * self.TILE_H + 40)
        below, above = win.height() - below_y - m, top.y() - m
        if want <= below or below >= above:
            h, y = min(want, below), below_y
        else:
            h = min(want, above)
            y = top.y() - h
        self.setGeometry(max(m, min(top.x(), win.width() - w - m)), y, w, h)

    def close_popup(self) -> None:
        if self.isHidden():   # isVisible 이 아니다 — 창이 트레이로 숨은 동안에도 닫고 이벤트 필터를 떼야 한다
            return
        QApplication.instance().removeEventFilter(self)
        self.hide()
        self.search.clear()   # 다음에 열 때 전부 보이게 — 고른 값은 찾기와 무관하게 남는다

    def _pick(self, item) -> None:
        self.combo.setCurrentIndex(item.data(Qt.ItemDataRole.UserRole))
        self.close_popup()

    def _pick_first(self) -> None:
        """찾기 칸에서 Enter — 찾는 글자가 든 첫 칸."""
        needle = self.search.text().strip().lower()
        if not needle or not self.isVisible():
            return
        for r in range(self.list.count()):
            if needle in self.list.item(r).text().lower():
                self._pick(self.list.item(r))
                return

    def eventFilter(self, obj, event) -> bool:
        if self.isHidden():
            return False
        t = event.type()
        if t == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.close_popup()
            return True
        if t == QEvent.Type.MouseButtonPress:
            pos = event.globalPosition().toPoint()
            if not self.rect().contains(self.mapFromGlobal(pos)):
                on_combo = self.combo.rect().contains(self.combo.mapFromGlobal(pos))
                self.close_popup()
                return on_combo   # 콤보를 다시 누르면 닫기만(곧바로 다시 열리지 않게)
        elif t in (QEvent.Type.Resize, QEvent.Type.Hide) and obj is self.parentWidget():
            self.close_popup()
        return False


class GridPickCombo(NoScrollComboBox):
    """펼치면 창 안 격자(엠블럼 + 가로 config.TC_GRID_COLS 칸)가 뜨는 콤보 — 값·신호·채우기는 보통 콤보 그대로.
    search: 찾기 칸(펼침 안으로 옮긴다). icon_of: 글자 → (종류, 키) | (). needIcons: 펼칠 때 — 그림 받기를 부른다."""
    needIcons = Signal()

    def __init__(self, search: QLineEdit):
        super().__init__()
        self.icon_of = lambda _text: ()
        self.picker = GridPicker(self, search)

    def showPopup(self) -> None:
        self.picker.open()
        self.needIcons.emit()

    def hidePopup(self) -> None:
        self.picker.close_popup()

    def sync_popup(self) -> None:
        """찾기로 항목이 바뀐 뒤 — 펼쳐져 있을 때만 다시 채운다."""
        if self.picker.isVisible():
            self.picker.fill()


class ZoomBar(QWidget):
    """그래프 구간 확대 막대(55 G1) — 점 n 개 중 [lo, hi] 를 고른다. 양끝 손잡이를 끌거나, 가운데를 끌어 옮기거나,
    바깥을 눌러 가까운 끝을 그리로. 두 번 누르면 전체. 그래프는 손대지 않고 쓰는 쪽이 range_changed 를 받아 잘라 다시 그린다
    (AreaTrendChart 기본값 그림이 얼린 사본과 같아야 해서 — charts 머리말)."""
    range_changed = Signal(int, int)
    PAD = 10        # 양끝 손잡이가 잘리지 않게
    GRAB = 8        # 손잡이를 잡았다고 보는 거리(px)

    def __init__(self):
        super().__init__()
        self._labels: list[str] = []
        self._key = None
        self._lo = self._hi = 0
        self._drag: tuple[str, float, int, int] | None = None   # (무엇, 누른 x, 그때 lo, 그때 hi)
        self.setMinimumHeight(34)
        self.setMouseTracking(True)
        self.setToolTip("양 끝을 끌어 구간을 좁힐 수 있습니다. 두 번 누르면 전체 구간으로 돌아갑니다.")

    def set_labels(self, labels: list[str], key=None) -> None:
        """점마다 이름(날짜). 이름·key 가 그대로면 고른 구간을 지키고, 바뀌면(새 점·다른 계정) 전체로.
        key 는 계정 — 이름이 날짜뿐이라 두 계정의 날짜 범위가 같으면 이름만으로는 계정이 바뀐 줄 모른다."""
        labels = list(labels)
        if labels != self._labels or key != self._key:
            self._labels, self._key = labels, key
            self._lo, self._hi = 0, max(len(labels) - 1, 0)
        self.update()

    def span(self) -> tuple[int, int]:
        return self._lo, self._hi

    def is_full(self) -> bool:
        return self._lo == 0 and self._hi >= len(self._labels) - 1

    def set_span(self, lo: int, hi: int) -> None:
        n = len(self._labels)
        if n == 0:
            return
        lo, hi = max(0, min(lo, n - 1)), max(0, min(hi, n - 1))
        if lo > hi:
            lo, hi = hi, lo
        if lo == hi and n > 1:   # 점 하나면 선이 안 그려진다 — 늘 둘 이상
            lo, hi = (lo, lo + 1) if lo < n - 1 else (lo - 1, lo)
        if (lo, hi) != (self._lo, self._hi):
            self._lo, self._hi = lo, hi
            self.update()
            self.range_changed.emit(lo, hi)

    def _x_of(self, i: int) -> float:
        n = len(self._labels)
        w = max(self.width() - 2 * self.PAD, 1)
        return self.PAD + (w * i / (n - 1) if n > 1 else w / 2)

    def _i_of(self, x: float) -> int:
        n = len(self._labels)
        w = max(self.width() - 2 * self.PAD, 1)
        return max(0, min(n - 1, round((x - self.PAD) / w * (n - 1)))) if n > 1 else 0

    def mousePressEvent(self, event) -> None:
        if len(self._labels) < 2:
            return
        x = event.position().x()
        xl, xh = self._x_of(self._lo), self._x_of(self._hi)
        if abs(x - xl) <= self.GRAB and abs(x - xl) <= abs(x - xh):
            what = "lo"
        elif abs(x - xh) <= self.GRAB:
            what = "hi"
        elif xl < x < xh:
            what = "move"
        else:   # 바깥 — 가까운 끝을 그리로
            what = "lo" if x < xl else "hi"
            i = self._i_of(x)
            self.set_span(i, self._hi) if what == "lo" else self.set_span(self._lo, i)
        self._drag = (what, x, self._lo, self._hi)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            return
        what, x0, lo0, hi0 = self._drag
        n = len(self._labels)
        if what == "move":
            step = self._i_of(event.position().x()) - self._i_of(x0)
            step = max(-lo0, min(n - 1 - hi0, step))
            self.set_span(lo0 + step, hi0 + step)
        elif what == "lo":
            self.set_span(min(self._i_of(event.position().x()), self._hi - 1), self._hi)
        else:
            self.set_span(self._lo, max(self._i_of(event.position().x()), self._lo + 1))

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None

    def mouseDoubleClickEvent(self, event) -> None:
        self.set_span(0, len(self._labels) - 1)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = len(self._labels)
        if n < 2:
            return
        font = p.font()
        font.setPointSize(T.PT_XS)
        p.setFont(font)
        cy = 9
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.CHART_GRID))
        p.drawRoundedRect(QRectF(self.PAD, cy - 3, self.width() - 2 * self.PAD, 6), 3, 3)
        xl, xh = self._x_of(self._lo), self._x_of(self._hi)
        p.setBrush(QColor(T.CHART_NEUTRAL))
        p.drawRoundedRect(QRectF(xl, cy - 3, max(xh - xl, 1), 6), 3, 3)
        p.setPen(QPen(QColor(T.PANEL), 2))
        p.setBrush(QColor(T.TEXT_DIM))
        for x in (xl, xh):
            p.drawRoundedRect(QRectF(x - 4, cy - 8, 8, 16), 3, 3)
        p.setPen(QColor(T.TEXT_DIM))
        lo_t, hi_t = self._labels[self._lo], self._labels[self._hi]
        p.drawText(QRectF(0, cy + 9, self.width() / 2, 16), Qt.AlignmentFlag.AlignLeft, lo_t)
        p.drawText(QRectF(self.width() / 2, cy + 9, self.width() / 2, 16), Qt.AlignmentFlag.AlignRight,
                   hi_t if self.is_full() else f"{hi_t}  (두 번 눌러 전체)")


class CalCell(NamedTuple):
    """달력 한 칸의 글 — 화면이 계산해 넘긴다(위젯은 계산 안 한다)."""
    rate: str           # "56%"
    sub: str            # "14판 · 60 FC"
    arrow: int          # +1 ▲ · −1 ▼ · 0
    tip: str
    weak: bool = False  # 판수가 적어 화살표를 안 잰 날 — 흐리게
    fc: int = 0         # 그날 승리 보상 FC — 칸 배경 진하기(66 G5)


def cal_cell_colors(fc: int, fc_max: int, weak: bool) -> tuple[str, str]:
    """칸 (배경, 흐린 글자색) — 배경 = PANEL_2 에 CAL_FILL 을 그날 FC ÷ 이 달 최대 × `CAL_FC_MAX_MIX` 만큼(66 G5).
    미달 날·최대 0 은 0(M11 — 미달 날은 흐린 글자 그대로 보여야). 날짜·판수 글자는 TEXT_DIM 이 4.5 밑이면 TEXT 로(M4)."""
    mix = 0.0 if weak or fc_max <= 0 else min(max(fc, 0) / fc_max, 1.0) * config.CAL_FC_MAX_MIX
    bg = T.blend(T.PANEL_2, T.CAL_FILL, mix)
    return bg, (T.TEXT_DIM if T.contrast(T.TEXT_DIM, bg) >= 4.5 else T.TEXT)


class CalendarGrid(QWidget):
    """한 달 달력(55 D1) — 일요일부터 7칸 × 주. 경기가 있던 날만 칸을 채운다 · 배경 진하기 = 그날 FC(66 G5)."""
    HEAD_H = 22
    MIN_CELL_H = 54

    def __init__(self):
        super().__init__()
        self._year, self._month = 2000, 1
        self._cells: dict[int, CalCell] = {}
        self._today = None
        self._fc_max = 0
        self._hits: list[tuple[QRectF, str]] = []
        self.setMouseTracking(True)
        self.setMinimumHeight(self.HEAD_H + 6 * self.MIN_CELL_H)

    def set_data(self, year: int, month: int, cells: dict[int, CalCell], today=None, fc_max: int = 0) -> None:
        self._year, self._month, self._cells, self._today = year, month, dict(cells), today
        self._fc_max = fc_max
        self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        for area, text in self._hits:
            if area.contains(pos):
                QToolTip.showText(event.globalPosition().toPoint(), text, self)
                return
        QToolTip.hideText()

    def leaveEvent(self, event) -> None:
        QToolTip.hideText()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(T.PANEL))
        self._hits = []
        weeks = calendar.Calendar(firstweekday=6).monthdayscalendar(self._year, self._month)   # 6 = 일요일부터
        cw = self.width() / 7
        ch = max((self.height() - self.HEAD_H) / max(len(weeks), 1), 1)
        base = p.font()
        small = QFont(base)
        small.setPointSize(T.PT_XS)
        big = QFont(base)
        big.setPointSize(base.pointSize() + 1)
        big.setBold(True)
        p.setFont(small)
        p.setPen(QColor(T.TEXT_DIM))
        for i, name in enumerate("일월화수목금토"):
            p.drawText(QRectF(i * cw, 0, cw, self.HEAD_H), Qt.AlignmentFlag.AlignCenter, name)
        for r, week in enumerate(weeks):
            for c, d in enumerate(week):
                if not d:
                    continue
                rect = QRectF(c * cw + 2, self.HEAD_H + r * ch + 2, cw - 4, ch - 4)
                cell = self._cells.get(d)
                bg, dim = cal_cell_colors(cell.fc, self._fc_max, cell.weak) if cell else (T.PANEL, T.TEXT_DIM)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(bg))
                p.drawRoundedRect(rect, 4, 4)
                is_today = self._today is not None and self._today == date(self._year, self._month, d)
                p.setPen(QPen(QColor(T.CHART_NEUTRAL if is_today else T.BORDER), 2 if is_today else 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect, 4, 4)
                p.setFont(small)
                p.setPen(QColor(dim))
                p.drawText(rect.adjusted(5, 3, -5, -3), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, str(d))
                if cell is None:
                    continue
                # ▲▼ 는 글자 토큰(GOOD/BAD) — 밝은 CHART_DOWN 은 섞기 0 에서도 3.25 라 진한 칸에서 3.0 을 못 지킨다(66 G5)
                arrow = {1: ("▲", T.GOOD), -1: ("▼", T.BAD)}.get(cell.arrow)
                if arrow:
                    p.setPen(QColor(arrow[1]))
                    p.drawText(rect.adjusted(5, 3, -5, -3), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                               arrow[0])
                p.setFont(big)
                p.setPen(QColor(dim if cell.weak else T.TEXT))
                p.drawText(rect.adjusted(4, 0, -4, -ch * 0.18), Qt.AlignmentFlag.AlignCenter, cell.rate)
                p.setFont(small)
                p.setPen(QColor(dim))
                fm = QFontMetrics(small)
                p.drawText(rect.adjusted(4, 0, -4, -3), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                           fm.elidedText(cell.sub, Qt.TextElideMode.ElideRight, int(rect.width() - 8)))
                self._hits.append((rect, cell.tip))


def short_bp(v: int | None) -> str:
    """칩 한 줄에 들어가는 짧은 금액 — 1.2조 · 3,400억 · 5,600만. 모르면 NA."""
    if not isinstance(v, int) or v <= 0:
        return NA
    for unit, name in ((10 ** 12, "조"), (10 ** 8, "억"), (10 ** 4, "만")):
        if v >= unit:
            if unit == 10 ** 12:
                return f"{v / unit:.1f}".rstrip("0").rstrip(".") + name
            return f"{v // unit:,}{name}"
    return f"{v:,}"


def price_bp(v: int) -> str:
    """시세 한 칸 — 10억 밑은 소수 첫째 자리까지(2.3억 · 37억 · 1,240억 · 1.2조). short_bp 는 억 밑을 버려 2.9억이 2억이 된다."""
    if 10 ** 8 <= v < 10 ** 9:
        return f"{v / 10 ** 8:.1f}".rstrip("0").rstrip(".") + "억"
    return short_bp(v)


@dataclass
class SpecCell:
    """[스펙업 순서](121) 칸 하나 — 글자는 화면이 다 만들어 넣는다. key None 이면 살 것이 없는 자리(회색 칸)."""
    spid: int
    grade: int | None
    name: str
    order: int | None = None         # 순서표 번호(1부터) — 회색 칸은 None
    pos: str = ""                    # 포지션 이름
    line: str | None = None          # 자리 줄(GK·DF·MF·FW) — 포지션 글자색
    gain: str = ""                   # "OVR +2"
    price: str = ""                  # 시세 · 회색 칸은 사유 글
    band: int | None = None          # 추천 구단가치 구간 — 테두리 색
    dim: bool = False
    tip: str = ""

    @property
    def accessible(self) -> str:
        grade = f"{self.grade}강" if self.grade else ""
        return " ".join(x for x in (str(self.order or ""), self.pos, self.name, grade, self.gain, self.price) if x)


class SpecupDelegate(QStyledItemDelegate):
    """스펙업 순서 칸 그리기 — 얼굴 + 강화 배지 · 위 순서와 자리 · 아래 이름·OVR·시세 · 테두리 = 추천 구단가치 구간.
    자리는 layout() 한 곳(그리기·넘침 검사가 같이 읽는다)."""
    MARGIN = 4
    PAD = 6
    GAP = 2
    BORDER = 2

    def __init__(self, view: CardListView):
        super().__init__(view)
        self.view = view

    fonts = staticmethod(MatchCardDelegate.fonts)

    def cell_size(self, base: QFont) -> QSize:
        f = self.fonts(base)
        small, bold = QFontMetrics(f["small"]), QFontMetrics(f["bold"])
        inner = max(SpecupGrid.FACE_PX + 8, bold.horizontalAdvance("OVR +88"), small.horizontalAdvance("계산할 수 없음"),
                    small.horizontalAdvance("8,888억"))
        edge = 2 * (self.MARGIN + self.BORDER + self.PAD)
        return QSize(inner + edge, small.height() * 3 + bold.height() + SpecupGrid.FACE_PX + 4 * self.GAP + edge)

    def sizeHint(self, option, index) -> QSize:
        return self.cell_size(option.font)

    def layout(self, cell: SpecCell, rect, base: QFont) -> list[CardSeg]:
        f = self.fonts(base)
        small, bold = QFontMetrics(f["small"]), QFontMetrics(f["bold"])
        e = self.MARGIN + self.BORDER + self.PAD
        r = QRectF(rect).adjusted(e, e, -e, -e)
        segs: list[CardSeg] = []
        y = r.top()
        order = str(cell.order) if cell.order else ""
        ow, pw = small.horizontalAdvance(order), small.horizontalAdvance(cell.pos)
        segs.append(CardSeg("order", QRectF(r.left(), y, min(ow, r.width()), small.height()), order, ow))
        left = r.right() - min(pw, r.width() - ow - 4)
        segs.append(CardSeg("pos", QRectF(left, y, r.right() - left, small.height()), cell.pos, pw))
        y += small.height() + self.GAP
        px = SpecupGrid.FACE_PX
        face = QRectF(r.center().x() - px / 2, y, px, px)
        segs.append(CardSeg("face", face, "", 0))
        if cell.grade:
            text = str(cell.grade)
            bw = bold.horizontalAdvance(text) + 2 * GRADE_BADGE_PAD
            segs.append(CardSeg("badge", QRectF(face.right() - bw + 8, face.bottom() - small.height(), bw, small.height()), text, bw))
        y += px + self.GAP
        for role, text, fm in (("name", cell.name, small), ("gain", cell.gain, bold), ("price", cell.price, small)):
            segs.append(CardSeg(role, QRectF(r.left(), y, r.width(), fm.height()), text, fm.horizontalAdvance(text)))
            y += fm.height() + self.GAP
        return segs

    def overflow(self, cell: SpecCell, base: QFont) -> list[str]:
        """잘리는 글자 조각 — 이름은 잘려도 된다(말풍선에 전부)."""
        s = self.cell_size(base)
        return [g.role for g in self.layout(cell, QRectF(0, 0, s.width(), s.height()), base)
                if g.text and g.role not in ("name", "badge") and g.full > g.rect.width() + 0.5]

    @staticmethod
    def colors(cell: SpecCell) -> dict[str, str]:
        """테스트가 그림 대신 읽는다."""
        return {"border": T.BORDER if cell.band is None else T.SPECUP_BAND[cell.band], "order": T.TEXT_DIM,
                "pos": T.POS_COLORS.get(cell.line, T.TEXT_DIM), "name": T.TEXT_DIM if cell.order is None else T.TEXT,
                "gain": T.GOOD, "price": T.TEXT_DIM}

    @staticmethod
    def opacity(cell: SpecCell) -> float:
        return T.SPECUP_DIM if cell.dim else 1.0

    def paint(self, painter, option, index) -> None:
        cell = index.data(ROW_ROLE)
        if cell is None:
            return
        painter.save()
        try:
            self._paint(painter, option, cell)
        finally:
            painter.restore()

    def _paint(self, p: QPainter, option, cell: SpecCell) -> None:
        f, col = self.fonts(option.font), self.colors(cell)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        m = self.MARGIN + self.BORDER / 2
        r = QRectF(option.rect).adjusted(m, m, -m, -m)
        path = QPainterPath()
        path.addRoundedRect(r, T.RADIUS_CTRL, T.RADIUS_CTRL)
        bg = T.PANEL
        if option.state & QStyle.StateFlag.State_MouseOver:
            bg = T.blend(bg, T.TEXT, 0.06)
        p.fillPath(path, QColor(bg))
        p.setOpacity(self.opacity(cell))
        p.setPen(QPen(QColor(col["border"]), self.BORDER if cell.band is not None else 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        for s in self.layout(cell, option.rect, option.font):
            if s.role == "face":
                pm = self.view.icon("face", cell.spid)
                if pm is not None and not pm.isNull():
                    p.drawPixmap(s.rect, pm, QRectF(pm.rect()))
                continue
            if s.role == "badge":
                paint_grade_badge(p, s.rect, cell.grade, f["small"])
                continue
            if not s.text:
                continue
            font = "bold" if s.role == "gain" else "small"
            p.setFont(f[font])
            p.setPen(QColor(col[s.role]))
            text = s.text if s.full <= s.rect.width() + 0.5 else QFontMetrics(f[font]).elidedText(
                s.text, Qt.TextElideMode.ElideRight, max(0, int(s.rect.width())))
            p.drawText(s.rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter, text)
        p.setOpacity(1.0)
        if option.state & QStyle.StateFlag.State_Selected:   # 지금 칸 — 흐린 칸에서도 보이게 또렷하게 안쪽에
            ring = QPainterPath()
            ring.addRoundedRect(r.adjusted(3, 3, -3, -3), T.RADIUS_CTRL - 3, T.RADIUS_CTRL - 3)
            p.setPen(QPen(QColor(T.ACCENT), 2))
            p.drawPath(ring)

    def helpEvent(self, event, view, option, index) -> bool:
        cell = index.data(ROW_ROLE) if index.isValid() else None
        if cell is not None and cell.tip:
            QToolTip.showText(event.globalPos(), cell.tip, view)
            return True
        QToolTip.hideText()
        return False


class SpecupGrid(CardListView):
    """스펙업 순서 칸 격자(121) — 왼쪽에서 오른쪽으로 순서대로, 창 폭에 맞춰 줄을 바꾼다. 칸을 위젯으로 만들지 않아 수백 칸도 가볍고,
    화살표·Enter(activated)와 지금 칸 표시는 목록 그대로다(96 K3). 얼굴은 ("face", spid) 그림 표에 받는 대로 붙는다."""
    FACE_PX = 56

    def __init__(self):
        super().__init__()
        self.cell_delegate = SpecupDelegate(self)
        self.setItemDelegate(self.cell_delegate)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setStyleSheet("QListView { background: transparent; border: none; }")

    def put_face(self, spid: int, path: str) -> None:
        pm = QPixmap(path)
        if pm.isNull():
            return
        side = round(self.FACE_PX * self.devicePixelRatioF())
        scaled = pm.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        if scaled.width() != scaled.height():   # 정사각 칸에 늘어나지 않게 가운데에 앉힌다
            box = QPixmap(side, side)
            box.fill(Qt.GlobalColor.transparent)
            q = QPainter(box)
            q.drawPixmap((side - scaled.width()) // 2, (side - scaled.height()) // 2, scaled)
            q.end()
            scaled = box
        self.put_icon("face", spid, scaled)


@dataclass
class PitchCard:
    """축구장 칩 한 장의 재료 — 화면이 경기 기록에서 만든다(widgets 는 계산하지 않는다)."""
    pos_code: int
    pos_name: str
    name: str
    sp_id: int | None
    grade: int | None = None
    note: str = ""      # 시세 줄 대신 쓸 글(⑨ "만난 12회 · 34%"). 비어 있으면 시세
    ring: str = ""      # 144 10 패스 테두리 — "good"·"bad"·"mid"(core.pass_ring) · 비면 없음(경기 상세 축구장만 채운다)
    ring_text: str = ""   # "성공/시도" — 칩이 작아 시세 줄을 뺄 때 같이 빠지고 말풍선에 남는다


PASS_RING_COLORS = {"good": T.GOOD_FILL, "bad": T.BAD_FILL, "mid": T.DRAW_FILL}   # 좋음 초록 · 나쁨 빨강 · 사이는 무 회색
PASS_RING_INSET = 4     # 칩 바깥 테두리(자리 색) 안쪽으로 이만큼 들어간 고리
PASS_RING_W = 2


class _PlayerChip(QWidget):
    """축구장 위 선수 카드 한 장(v2) — 크기는 축구장이 정하고, 내용은 그 크기에 맞춰 그린다.

    위 줄 포지션 · OVR · 강화 배지 / 얼굴 / 시즌 아이콘 + 이름 / 시세(또는 note). 작아지면 얼굴 → 시세 줄 순으로 뺀다
    (글자를 MIN_FONT_PX 밑으로 줄이지 않는다). 클릭하면 clicked — 조회·창은 app_main 몫."""

    clicked = Signal()
    MIN_FONT_PX = T.PX_FLOOR_BADGE
    FACE_MIN_H = 76     # 이보다 낮으면 얼굴을 뺀다
    PRICE_MIN_H = 58    # 이보다 낮으면 시세 줄을 뺀다
    PASS_MIN_H = 66     # 이보다 낮으면 패스 줄을 뺀다(144 10) — 위 줄 16 + 4 + 글 세 줄(14) + 4 가 들어가는 높이
    FACE_MIN_PX = 16    # 얼굴 지름이 이보다 작아질 자리면 얼굴을 뺀다(글 줄이 셋이면 76~83px 칩에서 넘쳤다)

    def __init__(self, card: PitchCard, accent: str):
        super().__init__()
        self.card = card
        self.accent = accent
        self.ovr: int | None = None
        self.price: int | None = None
        self.face: QPixmap | None = None
        self.season: QPixmap | None = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{card.pos_name} · {card.name}{self._pass_tip()}\n누르면 선수 카드")

    def _pass_tip(self) -> str:
        return f"\n패스 {self.card.ring_text}" if self.card.ring_text else ""

    def shows_pass_line(self) -> bool:
        return bool(self.card.ring_text) and self.shows_price_line() and self.height() >= self.PASS_MIN_H

    def set_face(self, pixmap_path: str) -> None:
        pm = QPixmap(pixmap_path)
        if not pm.isNull():
            self.face = pm
            self.update()

    def set_season_icon(self, pixmap_path: str) -> None:
        pm = QPixmap(pixmap_path)
        if not pm.isNull():
            self.season = pm
            self.update()

    def set_card(self, ovr: int | None, price: int | None) -> None:
        self.ovr, self.price = ovr, price
        tip = f"{self.card.pos_name} · {self.card.name}{self._pass_tip()}"
        if ovr is not None:
            tip += f"\nOVR {ovr}: 카드 기본 포지션과 강화 기준입니다. 다른 자리에 세우면 게임 값과 다릅니다."
        self.setToolTip(tip + "\n누르면 선수 카드")
        self.update()

    def shows_price_line(self) -> bool:
        return self.height() >= self.PRICE_MIN_H

    def shows_face(self) -> bool:
        return self.height() >= self.FACE_MIN_H

    def _font(self, px: float, bold: bool = False) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(max(self.MIN_FONT_PX, int(px)))
        f.setBold(bold)
        return f

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QPen(QColor(self.accent), 2))
        p.setBrush(QColor(T.PANEL))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 7, 7)
        ring = PASS_RING_COLORS.get(self.card.ring)
        if ring is not None:   # 나·상대 자리 색 테두리와 섞이지 않게 안쪽 고리로(144 10)
            k = PASS_RING_INSET
            p.setPen(QPen(QColor(ring), PASS_RING_W))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(k, k, w - 2 * k, h - 2 * k), 5, 5)

        # 위 줄 — 포지션 배지(왼) · OVR(가운데) · 강화 배지(오른)
        top_h = max(16, int(h * 0.2))
        small = self._font(top_h * 0.62, bold=True)
        p.setFont(small)
        fm = QFontMetrics(small)
        pos_w = min(w // 2 - 4, fm.horizontalAdvance(self.card.pos_name) + 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.blend(T.PANEL, self.accent, T.CHIP_SOFT_MIX)))   # 태그 꼴 — 글자 = 그 색 · 바탕 = 그 색 10%
        pos_r = QRectF(4, 4, pos_w, top_h - 2)
        p.drawRoundedRect(pos_r, 3, 3)
        p.setPen(QColor(self.accent))
        p.drawText(pos_r, Qt.AlignmentFlag.AlignCenter, self.card.pos_name)
        gw = 0
        if self.card.grade is not None:
            d = top_h - 2
            gw = max(d, fm.horizontalAdvance("13") + 8)   # 사각 배지 — 굵은 두 자리도 안 넘치게
            paint_grade_badge(p, QRectF(w - 4 - gw, 4, gw, d), int(self.card.grade), small)
        if self.ovr is not None:
            p.setPen(QColor(T.TEXT))
            p.drawText(QRectF(pos_r.right(), 4, w - pos_r.right() - max(gw, top_h - 2) - 6, top_h - 2),
                       Qt.AlignmentFlag.AlignCenter, str(self.ovr))

        y = top_h + 4
        line_h = max(self.MIN_FONT_PX + 4, int(h * 0.15))
        rest = h - y - 4
        price_on = self.shows_price_line()
        pass_on = self.shows_pass_line()
        name_lines = 1 + (1 if price_on else 0) + (1 if pass_on else 0)
        if self.shows_face() and rest - name_lines * line_h - 2 >= self.FACE_MIN_PX:
            d = min(w - 16, rest - name_lines * line_h - 2)
            face_r = QRectF((w - d) / 2, y, d, d)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.PANEL_2))
            p.drawEllipse(face_r)
            if self.face is not None:
                p.drawPixmap(face_r.toRect(), self.face)
            y += d + 2

        # 이름 줄 — 시즌 아이콘 + 이름(넘치면 …)
        name_f = self._font(line_h * 0.78, bold=True)
        p.setFont(name_f)
        x0 = 4
        if self.season is not None:
            ic = line_h - 4
            p.drawPixmap(QRectF(x0, y + 2, ic, ic).toRect(), self.season)
            x0 += ic + 2
        avail = w - x0 - 4
        text = QFontMetrics(name_f).elidedText(self.card.name, Qt.TextElideMode.ElideRight, avail)
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(x0, y, avail, line_h), Qt.AlignmentFlag.AlignCenter, text)
        y += line_h

        if price_on:
            line = self.card.note or (short_bp(self.price) if self.price is not None else NA)
            pf = self._font(line_h * 0.7)
            p.setFont(pf)
            p.setPen(QColor(T.TEXT_DIM))
            p.drawText(QRectF(4, y, w - 8, line_h), Qt.AlignmentFlag.AlignCenter,
                       QFontMetrics(pf).elidedText(line, Qt.TextElideMode.ElideRight, w - 8))
            y += line_h
        if pass_on:
            pf = self._font(line_h * 0.7)
            p.setFont(pf)
            p.setPen(QColor(T.TEXT_DIM))
            p.drawText(QRectF(4, y, w - 8, line_h), Qt.AlignmentFlag.AlignCenter,
                       QFontMetrics(pf).elidedText(f"패스 {self.card.ring_text}", Qt.TextElideMode.ElideRight, w - 8))
            y += line_h
        self.drawn_bottom = y   # 테스트가 읽는다 — 마지막 글 줄의 아래 끝(칩 높이를 넘으면 잘린 것)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class _PitchField(QWidget):
    """잔디·선 + 칩 배치. 줄(rows)마다 높이를 똑같이, 줄 안에서는 폭을 사람 수로 나눠 칩이 겹치지 않는다."""

    MARGIN = 10
    GAP = 6
    CHIP_MAX = (118, 112)       # 넓은 화면에서도 이 이상 안 키운다
    GROUP_SPREAD = 1.7          # 줄 안 칸 폭의 상한 = 칩 최대 폭 × 이것 — 둘뿐인 줄이 양 끝으로 벌어지지 않게

    def __init__(self, rows: list[list[_PlayerChip]]):
        super().__init__()
        self._rows = rows
        for row in rows:
            for chip in row:
                chip.setParent(self)
        self.setMinimumSize(340, 420)

    def sizeHint(self) -> QSize:
        return QSize(520, 600)

    def resizeEvent(self, event) -> None:
        self.layout_chips()
        super().resizeEvent(event)

    def layout_chips(self) -> None:
        if not self._rows:
            return
        m, gap = self.MARGIN, self.GAP
        W, H = self.width() - 2 * m, self.height() - 2 * m
        row_h = H / len(self._rows)
        max_w, max_h = self.CHIP_MAX
        for r, row in enumerate(self._rows):
            cell_w = min(W / len(row), max_w * self.GROUP_SPREAD)
            left = m + (W - cell_w * len(row)) / 2
            cw = int(min(max_w, cell_w - gap))
            ch = int(min(max_h, row_h - gap))
            for i, chip in enumerate(row):
                cx = left + cell_w * (i + 0.5)
                cy = m + row_h * (r + 0.5)
                chip.setGeometry(int(cx - cw / 2), int(cy - ch / 2), max(1, cw), max(1, ch))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        n = T.PITCH_STRIPES   # 95 — 게임 잔디 두 색 가로 줄무늬
        for i in range(n):
            y0, y1 = round(h * i / n), round(h * (i + 1) / n)
            p.fillRect(0, y0, w, y1 - y0, QColor(T.PITCH_GRASS[i % 2]))
        p.setPen(QPen(QColor(T.PITCH_LINE), 2))
        m = self.MARGIN
        p.drawRect(m, m, w - 2 * m, h - 2 * m)
        p.drawLine(m, h // 2, w - m, h // 2)
        p.drawEllipse(QPointF(w / 2, h / 2), 46, 46)
        box_w = int((w - 2 * m) * 0.62)
        box_h = 56
        p.drawRect(int(w / 2 - box_w / 2), m, box_w, box_h)
        p.drawRect(int(w / 2 - box_w / 2), h - m - box_h, box_w, box_h)


class PitchWidget(QWidget):
    """스쿼드 축구장 v2 — 위 띠(스쿼드 가치·급여 합 · 자동 읽기가 막힌 이유 + [안내 보기]) + 축구장.

    rows: 줄(위=공격 → 아래=GK)마다 PitchCard 목록(왼쪽 → 오른쪽) — 배치 계산(core.pitch_rows)은 화면이 한다.
    칩의 OVR·시세는 set_card 로 나중에 채운다(캐시 → 자동 읽기). band=False 면 위 띠가 없다(⑨ — 합이 뜻이 없다)."""

    player_clicked = Signal(int)   # spId — 선수 카드를 클릭했을 때
    notice_requested = Signal()    # 띠의 [안내 보기]

    def __init__(self, rows: list[list[PitchCard]], band: bool = True):
        super().__init__()
        self._chips_by_sp: dict[int, list[_PlayerChip]] = {}
        chip_rows = []
        for row in rows:
            chips = []
            for card in row:
                chip = _PlayerChip(card, self._accent_for(card.pos_code))
                chips.append(chip)
                if isinstance(card.sp_id, int):
                    self._chips_by_sp.setdefault(card.sp_id, []).append(chip)
                    chip.clicked.connect(lambda sid=card.sp_id: self.player_clicked.emit(sid))
            chip_rows.append(chips)
        self.field = _PitchField(chip_rows)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        self.band = QWidget()
        hb = QHBoxLayout(self.band)
        hb.setContentsMargins(4, 0, 4, 0)
        self.lb_value = QLabel("")
        self.lb_value.setStyleSheet(f"color: {T.TEXT}; font-weight: bold;")
        self.lb_value.setWordWrap(True)
        self.lb_gate = QLabel("")
        self.lb_gate.setStyleSheet(f"color: {T.TEXT_DIM};")
        self.lb_gate.setWordWrap(True)
        self.btn_notice = QPushButton("안내 보기")
        self.btn_notice.clicked.connect(self.notice_requested.emit)
        self.btn_notice.hide()
        hb.addWidget(self.lb_value, 1)
        hb.addWidget(self.lb_gate, 1)
        hb.addWidget(self.btn_notice)
        self.band.setVisible(band)
        v.addWidget(self.band)
        v.addWidget(self.field, 1)

    # ── 채우기 ──
    def sp_ids(self) -> list[int]:
        return list(self._chips_by_sp)

    def chips(self) -> list[_PlayerChip]:
        return [c for row in self.field._rows for c in row]

    def set_face(self, sp_id: int, pixmap_path: str) -> None:
        for chip in self._chips_by_sp.get(sp_id, ()):
            chip.set_face(pixmap_path)

    def set_season_icon(self, sp_id: int, pixmap_path: str) -> None:
        for chip in self._chips_by_sp.get(sp_id, ()):
            chip.set_season_icon(pixmap_path)

    def set_card(self, sp_id: int, ovr_of, price_of) -> None:
        """그 카드 칩마다 — ovr_of(강화)·price_of(강화) 로 칩의 강화에 맞는 값(같은 카드가 강화 다르게 둘일 수 있다)."""
        for chip in self._chips_by_sp.get(sp_id, ()):
            chip.set_card(ovr_of(chip.card.grade), price_of(chip.card.grade))

    def set_value_text(self, text: str) -> None:
        self.lb_value.setText(text)

    def set_gate(self, text: str, button: bool = False) -> None:
        """자동 읽기가 막힌 이유 한 줄(빈 글이면 숨김) — [안내 보기]는 동의가 답일 때만."""
        self.lb_gate.setText(text)
        self.lb_gate.setVisible(bool(text))
        self.btn_notice.setVisible(button)

    @staticmethod
    def _accent_for(sp_position: int) -> str:
        """GK 노랑 · 수비(1-8) 파랑 · 미드필더 그룹(9-19, 수미·미드·공미 전부) 초록
        · 최전방 공격(20-27) 빨강. 공미(17-19, RAM/CAM/LAM)도 미드필더로 친다 —
        스트라이커·윙어처럼 빨강으로 보이면 헷갈린다는 지적을 반영."""
        if sp_position == 0:
            return T.CHIP_GK
        if 1 <= sp_position <= 8:
            return T.CHIP_DF
        if 9 <= sp_position <= 19:
            return T.CHIP_MF
        return T.CHIP_FW


class ShotMapWidget(QWidget):
    """슛 좌표를 공격 진영 하프 피치 위에 점으로 찍는다(골문이 위).

    좌표는 stats.Shot 의 x·y(0~1). x=1.0 이 골문 쪽이라 위로, y 가 폭(왼→오).
    슛은 x>0.45 근처에만 오므로 하프 피치만 그린다. 색은 골=초록·유효=노랑·
    빗나감=회색, 골대 맞은 슛은 흰 테두리로 표시. 골을 마지막에 그려 위로 얹는다.
    """

    X_MIN = 0.45  # 이보다 뒤(자기 진영)의 슛은 거의 없다 — 아래 경계로 삼는다.
    NEWEST_GOAL_R = 9.0   # 재생 중 방금 들어간 골(보통 골은 6)

    def __init__(self, min_size: tuple[int, int] = (560, 460)):
        super().__init__()
        self.setMinimumSize(*min_size)   # 구단주 비교는 둘을 나란히 놓아 더 작게 준다(1280 창에서 가로 스크롤이 안 생기게)
        self._shots: list = []
        self._assists = False
        self._upto: int | None = None

    def set_shots(self, shots: list, assists: bool = False) -> None:
        """assists 면 골이면서 어시가 있는 슛에만 어시 위치 → 슛 위치 선(1.4.1 N6). 기본값은 예전 그림 그대로 —
        선수 카드 [내 기록]도 이 함수를 쓴다(test_shotmap_default_unchanged)."""
        self._shots = shots or []
        self._assists = assists
        self._upto = None   # 새 목록은 늘 전부 — 재생(set_upto)은 목록을 넘긴 뒤 다시 건다
        self.update()

    def set_upto(self, n: int | None) -> None:
        """재생(88 P3) — None 이면 전부(기본 · 예전 그림 그대로), n 이면 목록 앞 n 개만. n 번째가 골이면 조금 크게."""
        self._upto = None if n is None else max(0, int(n))
        self.update()

    def visible_shots(self) -> list:
        return list(self._shots) if self._upto is None else list(self._shots[:self._upto])

    def _pt(self, x: float, y: float, w: int, h: int, m: int):
        dw, dh = w - 2 * m, h - 2 * m
        xf = max(self.X_MIN, min(1.0, x))
        vt = (1.0 - xf) / (1.0 - self.X_MIN)  # x=1 → 0(위), x=X_MIN → 1(아래)
        return QPointF(m + max(0.0, min(1.0, y)) * dw, m + vt * dh)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        m = 12
        p.fillRect(self.rect(), QColor(T.PITCH))
        line = QColor(T.PITCH_LINE)
        p.setPen(QPen(line, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(m, m, w - 2 * m, h - 2 * m)

        # 골문(위 중앙) · 페널티 박스 · 골 에어리어 · 페널티 스폿
        cx = w / 2
        goal_w = (w - 2 * m) * 0.18
        p.drawLine(int(cx - goal_w / 2), m, int(cx + goal_w / 2), m)
        pen_w = (w - 2 * m) * 0.62
        pen_h = (h - 2 * m) * 0.30
        p.drawRect(int(cx - pen_w / 2), m, int(pen_w), int(pen_h))
        ga_w = (w - 2 * m) * 0.30
        ga_h = (h - 2 * m) * 0.12
        p.drawRect(int(cx - ga_w / 2), m, int(ga_w), int(ga_h))
        p.setBrush(line)
        p.drawEllipse(QPointF(cx, m + (h - 2 * m) * 0.19), 2.5, 2.5)

        if not self._shots:
            p.setPen(QColor(T.TEXT_DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "슛 기록 없음")
            return

        if self._assists:
            self._paint_assists(p, w, h, m)
        colors = {3: QColor(T.PITCH_GOAL), 1: QColor(T.WARN_FILL), 2: QColor(T.PITCH_MISS)}
        shown = self.visible_shots()
        newest = shown[-1] if self._upto is not None and shown else None   # 재생 중 방금 나온 슛
        # 빗나감 → 유효 → 골 순으로 그려서 골이 맨 위에 오게 한다.
        order = sorted(shown, key=lambda s: {2: 0, 1: 1, 3: 2}.get(s.result, 0))
        for s in order:
            c = colors.get(s.result, QColor(T.TEXT_DIM))
            pt = self._pt(s.x, s.y, w, h, m)
            r = 6.0 if s.result == 3 else 4.5
            if s is newest and s.result == 3:
                r = self.NEWEST_GOAL_R
            if s.hit_post:
                p.setPen(QPen(QColor(T.CHART_ON_MARK), 1.5))
            else:
                p.setPen(QPen(c.darker(160), 1))
            p.setBrush(c)
            p.drawEllipse(pt, r, r)

    def assist_lines(self) -> list:
        """그릴 어시스트 선의 슛 — 골이면서 어시 위치가 있는 것만(테스트가 그림 대신 이걸 본다)."""
        if not self._assists:
            return []
        return [s for s in self._shots if s.result == 3 and getattr(s, "assist_x", None) is not None]

    def _paint_assists(self, p: QPainter, w: int, h: int, m: int) -> None:
        """골 점 밑에 깔리게 슛 점보다 먼저. 하프 피치 밖(X_MIN 뒤 — 실측 2.3%)에서 온 어시는 아래 경계에 붙이고
        점 대신 삼각형으로 — 거기서 잘렸다는 뜻."""
        c = QColor(T.PITCH_ASSIST)
        for s in self.assist_lines():
            a = self._pt(s.assist_x, s.assist_y, w, h, m)
            p.setPen(QPen(c, 1.4))
            p.drawLine(a, self._pt(s.x, s.y, w, h, m))
            p.setBrush(c)
            if s.assist_x < self.X_MIN:
                p.drawPolygon(QPolygonF([QPointF(a.x() - 4, a.y()), QPointF(a.x() + 4, a.y()),
                                         QPointF(a.x(), a.y() - 6)]))
            else:
                p.drawEllipse(a, 2.5, 2.5)


def wdl_text(w: int, d: int, l: int) -> str:
    return f"{w}승 {d}무 {l}패"


def share_pcts(counts) -> list[int]:
    """색이 여러 개인 막대의 칸별 % (79 — 색마다 % 를 늘 적는다). 정수 % 를 최대 나머지 방식으로 — 합이 늘 100
    (각각 반올림하면 33·33·33 = 99 처럼 합이 어긋나 읽는 사람이 계산이 틀렸다고 본다). 합이 0 이면 전부 0."""
    counts = [max(0, int(n)) for n in counts]
    total = sum(counts)
    if not total:
        return [0] * len(counts)
    raw = [n * 100 / total for n in counts]
    out = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - out[i]), i))
    for i in order[:100 - sum(out)]:
        out[i] += 1
    return out


def rate_of(w: int, d: int, l: int, mixed: bool) -> float:
    return core.win_pct(w, d, l, mixed)


# ── 기준 시각(96 W1) — 화면의 "언제 값인가" 는 이 둘로만 쓴다 ─────────────────────────────────────────
# 출처마다 머리말이 다르다: 넥슨 페이지가 적은 시각(meta_ref·ref_time·res.at)과 이 PC 가 받은 시각(fetched_at·taken_at·
# priced_at)을 한 꼴로 쓰면 받은 시각이 넥슨 시각으로 둔갑한다. "오늘 14:00" 꼴은 안 쓴다(자정을 넘기면 글이 낡는다).
# 넥슨 오픈API 경기 시각(UTC)은 여기가 아니라 matchtime 이다. 앱 쪽에서 [5:16]·[11:16]·_at( 을 쓰면 test_rules 가 FAIL.
BASIS_NEXON = "nexon"
BASIS_FETCHED = "fetched"
BASIS_HEADS = {BASIS_NEXON: "넥슨 데이터 기준", BASIS_FETCHED: "받은 시각"}


def stamp(at) -> str:
    """시각 → "11-10 14:00"(날짜뿐이면 "11-10"). ISO 글자(초·T 있어도)·datetime·date · 모르면 ""."""
    if not at:
        return ""
    if isinstance(at, datetime):
        return at.strftime("%m-%d %H:%M")
    if isinstance(at, date):
        return at.strftime("%m-%d")
    s = str(at)
    if len(s) >= 16:
        return s[5:16].replace("T", " ")
    if len(s) == 10:
        return s[5:10]
    return s


def basis_text(source: str, at) -> str:
    """기준 시각 한 토막 — 안내 줄 맨 오른쪽에 둔다. 시각을 모르면 ""(머리말만 남기지 않는다)."""
    t = stamp(at)
    return f"{BASIS_HEADS[source]} {t}" if t else ""


class FindBar(QWidget):
    """글 안 찾기(96 T1) — 검색칸 · [이전]·[다음] · "3/7". 찾은 곳은 모두 칠하고(ExtraSelection) 지금 곳은 선택으로 보인다.
    검색어가 비면 아무 일도 안 한다. 글을 setHtml 로 다시 그리면 옛 커서가 죽으니 그린 쪽이 `refind()` 를 부른다."""

    def __init__(self, browser: QTextEdit, parent: QWidget | None = None):
        super().__init__(parent)
        self.browser = browser
        self._hits: list[QTextCursor] = []
        self._i = -1
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("이 페이지에서 찾기")
        self.edit.setClearButtonEnabled(True)
        self.btn_prev = QPushButton("이전")
        self.btn_next = QPushButton("다음")
        self.count = QLabel("")
        h.addWidget(self.edit, 1)
        h.addWidget(self.btn_prev)
        h.addWidget(self.btn_next)
        h.addWidget(self.count)
        self.edit.textChanged.connect(self._on_text)
        self.edit.returnPressed.connect(self.next)
        self.btn_prev.clicked.connect(self.prev)
        self.btn_next.clicked.connect(self.next)

    def _on_text(self, _text: str) -> None:
        self.refind(reset=True)

    def hits(self) -> int:
        return len(self._hits)

    def current(self) -> int:
        """지금 곳(1부터) · 없으면 0."""
        return self._i + 1 if self._hits else 0

    def refind(self, reset: bool = False) -> None:
        """지금 검색어로 처음부터 다시 찾는다. reset 이 아니면 몇 번째였는지를 지킨다(글을 다시 그린 뒤)."""
        text = self.edit.text()
        doc = self.browser.document()
        self._hits = []
        if text:
            cur = doc.find(text, 0)
            while not cur.isNull():
                self._hits.append(QTextCursor(cur))
                cur = doc.find(text, cur)
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(T.ACCENT_SOFT))
        sels = []
        for c in self._hits:
            sel = QTextEdit.ExtraSelection()
            sel.cursor = c
            sel.format = fmt
            sels.append(sel)
        self.browser.setExtraSelections(sels)
        if not self._hits:
            self._i = -1
        elif reset or self._i < 0:
            self._i = 0
        else:
            self._i = min(self._i, len(self._hits) - 1)
        self._show()

    def _show(self) -> None:
        if not self.edit.text():
            self.count.setText("")
            cur = self.browser.textCursor()
            cur.clearSelection()
            self.browser.setTextCursor(cur)
            return
        if not self._hits:
            self.count.setText("0/0")
            return
        self.count.setText(f"{self._i + 1}/{len(self._hits)}")
        self.browser.setTextCursor(self._hits[self._i])
        self.browser.ensureCursorVisible()

    def _step(self, d: int) -> None:
        if not self._hits:
            return
        self._i = (self._i + d) % len(self._hits)
        self._show()

    def next(self) -> None:
        self._step(1)

    def prev(self) -> None:
        self._step(-1)


# ── 키보드만으로 조작(96 K3) ─────────────────────────────────────────
# 앱 하나에 테두리 하나 · 이벤트 거르개 하나(_setup_app 이 건다). 단추마다 QSS :focus 를 두지 않은 이유: 테두리 굵기가
# 바뀌면 단추 크기가 바뀌고(1280 폭 검사), 따로 꾸민 단추(OUTLINE_BUTTON_QSS · Segmented · 태그 꼴 등 10곳 넘음)는
# 제 QSS 가 전역 규칙을 이겨 빠진다. 그리고 마우스로 누른 단추에도 :focus 가 붙어 눌린 채로 보인다.
class FocusRing(QWidget):
    """포커스 받은 위젯 **안쪽**에 그리는 테두리 — 그 위젯의 자식이라 스크롤 영역에 잘리면 같이 잘리고 같이 움직인다."""

    def __init__(self, target: QWidget):
        super().__init__(target)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._follow(target)

    def _follow(self, target: QWidget) -> None:
        if self.parentWidget() is not target:
            old = self.parentWidget()
            if old is not None:
                old.removeEventFilter(self)
            self.setParent(target)
        target.installEventFilter(self)
        self.setGeometry(target.rect())
        self.raise_()
        self.show()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(obj.rect())
        return False

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = T.FOCUS_RING_W
        p.setPen(QPen(QColor(T.ACCENT), w))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(w / 2, w / 2, -w / 2, -w / 2), T.RADIUS_CTRL, T.RADIUS_CTRL)


class KeyboardAid(QObject):
    """앱 전체 이벤트 거르개 — ① Tab·Shift+Tab·단축키로 온 포커스에만 FocusRing(마우스로 누르면 뗀다)
    ② Tab 으로 들어간 목록·표에 고른 줄이 없으면 지금 줄을 고른다(Qt 는 첫 줄을 '지금 줄' 로만 두고 안 그린다 —
    Enter 가 무엇을 여는지 안 보인다) ③ 기본 단추를 정하지 않은 대화상자는 Enter 가 아무 단추도 안 누르게:
    Qt 는 창을 띄울 때 포커스 다음의 autoDefault 단추를 기본으로 골라, 키 창에서 키를 넣고 Enter 를 치면
    [키 없이 둘러보기] 가 눌렸다(2026-11-10 실측). 정한 창(setDefault)은 그대로 · 포커스가 단추에 있으면 그 단추.
    enabled 는 테스트가 '장치가 없으면' 을 재려고 끈다."""
    KEY_REASONS = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
    KEEP_REASONS = (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)
    NO_RING = (QLineEdit, QAbstractSpinBox)        # 글 칸은 QSS :focus 테두리가 이미 있다
    QT_DIALOGS = (QMessageBox, QInputDialog)       # Qt 표준 창은 제 규칙대로
    NO_DEFAULT = "k3NoDefault"                     # 기본 단추를 정하지 않고 띄운 창 표지(동적 속성)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = True
        self.ring: FocusRing | None = None

    def eventFilter(self, obj, event) -> bool:
        if not self.enabled:
            return False
        t = event.type()
        if t == QEvent.Type.FocusIn and isinstance(obj, QWidget) and obj is not self.ring:
            if not isinstance(obj, QPushButton):
                self._drop_followed_default(obj)
            self._focus_in(obj, event.reason())
        elif t == QEvent.Type.Show and isinstance(obj, QDialog) and not isinstance(obj, self.QT_DIALOGS):
            self._mark_no_default(obj)
        return False

    def _ring_alive(self) -> bool:
        import shiboken6
        return self.ring is not None and shiboken6.isValid(self.ring)

    def hide_ring(self) -> None:
        if self._ring_alive():
            self.ring.hide()

    def _focus_in(self, w: QWidget, reason) -> None:
        if reason in self.KEEP_REASONS:
            if self._ring_alive() and self.ring.parentWidget() is not w:
                self.ring.hide()   # 창이 돌아와 다른 위젯에 포커스 — 옛 테두리를 남기지 않는다
            return
        if reason not in self.KEY_REASONS or isinstance(w, self.NO_RING):
            self.hide_ring()
            return
        if self._ring_alive():
            self.ring._follow(w)
        else:
            self.ring = FocusRing(w)
        if isinstance(w, QAbstractItemView):
            QTimer.singleShot(0, lambda v=w: self._mark_current(v))   # 지금 줄은 거르개 뒤 Qt 의 focusInEvent 가 정한다

    @staticmethod
    def _mark_current(view: QAbstractItemView) -> None:
        import shiboken6
        if not shiboken6.isValid(view):
            return
        sm = view.selectionModel()
        cur = view.currentIndex()
        if sm is None or not cur.isValid() or sm.hasSelection():
            return
        if view.selectionMode() == QAbstractItemView.SelectionMode.NoSelection:
            return
        flags = QItemSelectionModel.SelectionFlag.ClearAndSelect
        if view.selectionBehavior() == QAbstractItemView.SelectionBehavior.SelectRows:
            flags |= QItemSelectionModel.SelectionFlag.Rows
        sm.select(cur, flags)

    @staticmethod
    def _drop_followed_default(w: QWidget) -> None:
        """포커스를 받았던 autoDefault 단추는 Qt 가 기본 단추로 **남겨 둔다**(창에 정한 기본이 없으면 되돌릴 곳이 없다) —
        Tab 으로 [문제 알리기] 를 지나 닉네임 칸에서 Enter 를 치면 그 단추가 눌렸다. 단추 아닌 곳에 포커스가 오면 뗀다."""
        dlg = w.window()
        if isinstance(dlg, QDialog) and dlg.property(KeyboardAid.NO_DEFAULT):
            for b in dlg.findChildren(QPushButton):
                if b.isDefault():
                    b.setDefault(False)

    @staticmethod
    def _mark_no_default(dlg: QDialog) -> None:
        """Show 이벤트 때(Qt 가 고르기 **전**) 정한 기본 단추가 없으면 표지를 단다. Qt 가 띄우며 고른 단추는 창이
        활성화될 때 첫 위젯이 포커스를 받으면서 _drop_followed_default 가 뗀다 — 띄울 때 autoDefault 를 잠깐 끄는
        장치도 뒀었는데 변이가 못 잡아(떼는 장치와 겹침) 지웠다."""
        if not any(b.isDefault() for b in dlg.findChildren(QPushButton)):
            dlg.setProperty(KeyboardAid.NO_DEFAULT, True)


_KEYBOARD: KeyboardAid | None = None


def install_keyboard_aid(app: QApplication) -> KeyboardAid:
    """앱에 한 번(_setup_app) — 다시 불러도 하나."""
    global _KEYBOARD
    if _KEYBOARD is None:
        _KEYBOARD = KeyboardAid(app)
        app.installEventFilter(_KEYBOARD)
    return _KEYBOARD


def keyboard_aid() -> KeyboardAid | None:
    return _KEYBOARD


def hide_focus_ring() -> None:
    if _KEYBOARD is not None:
        _KEYBOARD.hide_ring()
