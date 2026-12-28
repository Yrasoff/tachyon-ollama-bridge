from PySide6.QtWidgets import *
from PySide6.QtGui import *
from PySide6.QtCore import *
import math

LIME = "#c0f56f"
AQUA = "#58dec4"
MUTED = "#9ba9b5"
RED = "#ff987c"
STYLE = """
QWidget{background:#101418;color:#e9eef1;font:14px 'Segoe UI','DejaVu Sans'}
QLabel{background:transparent}
QFrame#card,QFrame#rail{background:#191f25;border:1px solid #293138;border-radius:13px}
QFrame#rail{background:#151a20;border:0;border-radius:0}
QLabel#title{font-size:25px;font-weight:650}
QLabel#sub{color:#a1b0bc;font-size:13px}
QLabel#value{font-size:21px;font-weight:600}
QLabel#section{font-size:16px;font-weight:600}
QPushButton{border:1px solid #38434c;background:#222b32;color:#e1e9ee;padding:9px 14px;border-radius:8px;font-weight:500}
QPushButton:hover{background:#314048}
QPushButton:disabled{color:#7b8990;background:#202529}
QPushButton#primary{background:#c0f56f;color:#17220b;border:1px solid #c0f56f;font-weight:600}
QPushButton#primary:hover{background:#d6ff96}
QPushButton#primary:disabled{background:#1b2228;color:#8996a3;border:1px solid #303a41;font-weight:400}
QPushButton#nav{text-align:left;padding:12px 10px;border:none;background:transparent;color:#a8b6c1}
QPushButton#nav:hover{background:#20272f}
QPushButton#nav:checked{background:#2b3927;color:#c0f56f;font-weight:600}
QTextEdit,QPlainTextEdit,QLineEdit,QComboBox,QDoubleSpinBox,QSpinBox,QListWidget,QTableWidget{background:#151b20;border:1px solid #313d46;selection-background-color:#355952;selection-color:white;border-radius:8px;padding:7px}
QLineEdit,QComboBox,QDoubleSpinBox,QSpinBox{min-height:21px}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus{border-color:#71c5aa}
QCheckBox{spacing:9px;padding:5px 0}
QCheckBox::indicator{width:17px;height:17px;border-radius:5px;background:#1a2229;border:1px solid #65717a}
QCheckBox::indicator:checked{background:#baf177;border:4px solid #3e573a;width:11px;height:11px}
QProgressBar{border:0;background:#303a41;border-radius:3px;max-height:6px;min-height:6px}
QProgressBar::chunk{border-radius:3px;background:#58dec4}
QProgressBar#lime::chunk{background:#c0f56f}
QHeaderView::section{border:0;background:#202931;color:#a7b6c1;padding:7px;text-align:left}
QTableWidget{alternate-background-color:#182025;padding:0}
QTableWidget::item{padding:5px;border:none}
QScrollArea{border:0}
QScrollBar:vertical{background:#151b20;width:10px}
QScrollBar::handle:vertical{background:#3b4a54;min-height:30px;border-radius:4px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QMenu{background:#1b2228;border:1px solid #36414b}
QMenu::item{padding:7px 20px}
QMenu::item:selected,QComboBox QAbstractItemView::item:selected{background:#344938}
QToolTip{background:#253239;color:white;border:1px solid #47505a;padding:5px}
"""


def label(text="", style="", color=""):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    if color:
        w.setStyleSheet("color:" + color)
    return w


def btn(text, fn, primary=False):
    w = QPushButton(text)
    w.setCursor(Qt.PointingHandCursor)
    if primary:
        w.setObjectName("primary")
    w.clicked.connect(lambda: fn())
    return w


def row(*items):
    lay = QHBoxLayout()
    lay.setSpacing(10)
    for x in items:
        if x is None:
            lay.addStretch()
        elif isinstance(x, QLayout):
            lay.addLayout(x)
        else:
            lay.addWidget(x)
    return lay


def card():
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(17, 14, 17, 14)
    v.setSpacing(9)
    return f, v


def icon():
    px = QPixmap(64, 64)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(LIME))
    p.drawRoundedRect(1, 1, 62, 62, 17, 17)
    p.setBrush(QColor("#111c17"))
    p.drawPolygon(
        QPolygon(
            [
                QPoint(x, y)
                for x, y in [(15, 35), (35, 9), (30, 28), (49, 28), (24, 56), (31, 35)]
            ]
        )
    )
    p.end()
    return QIcon(px)


class Plot(QWidget):
    def __init__(self, color=AQUA):
        super().__init__()
        self.color = QColor(color)
        self.series = []
        self.setMinimumHeight(98)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width() - 10, self.height() - 30
        p.setPen(QColor("#303c44"))
        for i in range(4):
            p.drawLine(4, 6 + h * i // 3, w + 4, 6 + h * i // 3)
        p.setPen(QColor(MUTED))
        if not self.series:
            p.drawText(self.rect(), Qt.AlignCenter, "Пока нет данных")
            return
        peak = max(1, max(self.series))
        pts = [
            QPointF(
                5
                + (
                    w * i / max(1, len(self.series) - 1)
                    if len(self.series) > 1
                    else w / 2
                ),
                h + 6 - h * x / peak,
            )
            for i, x in enumerate(self.series)
        ]
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        area = QPainterPath(path)
        area.lineTo(pts[-1].x(), h + 6)
        area.lineTo(pts[0].x(), h + 6)
        area.closeSubpath()
        grad = QLinearGradient(0, 0, 0, h)
        col = QColor(self.color)
        col.setAlpha(70)
        grad.setColorAt(0, col)
        col.setAlpha(0)
        grad.setColorAt(1, col)
        p.fillPath(area, grad)
        p.setPen(QPen(self.color, 2))
        p.drawPath(path)
        p.setBrush(self.color)
        for pt in pts:
            p.drawEllipse(pt, 2.4, 2.4)
        p.setPen(QColor(MUTED))
        p.drawText(
            4,
            self.height() - 3,
            f"Мин. {min(self.series):g}    /    Макс. {max(self.series):g}",
        )

    def values(self, values):
        self.series = [round(x, 2) for x in values[-24:]]
        self.update()


class Metric(QFrame):
    def __init__(self, name, lime=False):
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(15, 13, 15, 14)
        v.setSpacing(7)
        self.value = label("—", "value")
        self.hint = label("Ожидание данных", "sub")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        if lime:
            self.bar.setObjectName("lime")
        for x in [label(name, "sub"), self.value, self.hint, self.bar]:
            v.addWidget(x)

    def put(self, val, hint, pct=0):
        self.value.setText(val)
        self.hint.setText(hint)
        self.bar.setValue(min(100, max(0, int(pct))))


class Keys(QObject):
    def eventFilter(self, obj, ev):
        if (
            ev.type() in (QEvent.KeyPress, QEvent.ShortcutOverride)
            and isinstance(obj, (QLineEdit, QPlainTextEdit, QTextEdit))
            and ev.modifiers() == Qt.ControlModifier
        ):
            op = {
                65: "selectAll",
                67: "copy",
                86: "paste",
                88: "cut",
                1060: "selectAll",
                1057: "copy",
                1052: "paste",
                1063: "cut",
            }.get(ev.nativeVirtualKey() or ev.key())
            if op:
                ev.accept()
                if ev.type() == QEvent.KeyPress and (
                    op in ("copy", "selectAll") or not obj.isReadOnly()
                ):
                    getattr(obj, op)()
                return True
        return False


def table(columns):
    w = QTableWidget(0, len(columns))
    w.setHorizontalHeaderLabels(columns)
    w.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.setSelectionBehavior(QAbstractItemView.SelectRows)
    w.setSelectionMode(QAbstractItemView.SingleSelection)
    w.verticalHeader().hide()
    w.setShowGrid(False)
    w.verticalHeader().setDefaultSectionSize(34)
    w.setAlternatingRowColors(True)
    w.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    w.horizontalHeader().setSectionResizeMode(len(columns) - 1, QHeaderView.Stretch)
    return w


def fill(w, rows):
    w.setRowCount(len(rows))
    for i, rec in enumerate(rows):
        for j, t in enumerate(rec):
            cell = QTableWidgetItem(str(t))
            cell.setToolTip(str(t))
            if j == 1:
                cell.setForeground(QColor(AQUA if str(t) == "200" else RED))
            w.setItem(i, j, cell)


class MarkdownView(QTextEdit):
    """Display untrusted plain text or Markdown without loading linked resources."""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.source = ""
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.reset_scroll = QTimer(self)
        self.reset_scroll.setSingleShot(True)
        self.reset_scroll.timeout.connect(self.scroll_top)

    def scroll_top(self):
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)

    def loadResource(self, kind, url):
        return QByteArray()

    def show_markdown(self, source):
        import re

        self.source = source
        if not re.search(
            r"(?m)^\s*(?:#{1,6}\s|[-*+]\s|[0-9]+[.)]\s)|\*\*|\x60", source
        ):
            super().setPlainText(source)
        else:
            features = QTextDocument.MarkdownFeature
            self.document().setMarkdown(
                source, features.MarkdownDialectGitHub | features.MarkdownNoHTML
            )
        block = self.document().begin()
        while block.isValid():
            if re.match(
                r"^(?:#+\s*)?7[.)]\s*Итоговое заключение|^Источник · (?:Bridge|ИИ)",
                block.text(),
                re.I,
            ):
                cursor = QTextCursor(block)
                cursor.select(QTextCursor.BlockUnderCursor)
                fmt = QTextCharFormat()
                fmt.setForeground(QColor(LIME))
                fmt.setFontWeight(QFont.Bold)
                cursor.mergeCharFormat(fmt)
            block = block.next()
        self.moveCursor(QTextCursor.Start)
        self.reset_scroll.start(0)

    def show_evidence(self, source):
        self.show_markdown(source)
        for table in self.document().rootFrame().childFrames():
            if isinstance(table, QTextTable):
                heading = table.cellAt(0, 0).firstCursorPosition().block().text()
                group = heading.partition(". ")[2].split(" · ")[0]
                tint = {"Расхождения": "#542934", "Проверить": "#544125",
                        "Справочно": "#223d53", "Нет данных": "#33404c"}.get(group)
                fmt = table.format()
                fmt.setWidth(QTextLength(QTextLength.PercentageLength, 98))
                widths = {2: [55, 45], 4: [34, 23, 23, 20]}.get(table.columns())
                if heading == "Узел" and table.columns() == 4:
                    widths = [19, 31, 23, 27]
                if tint and table.columns() == 2:
                    widths = [28, 72]
                if widths:
                    fmt.setColumnWidthConstraints(
                        [QTextLength(QTextLength.PercentageLength, n) for n in widths]
                    )
                fmt.setBorderBrush(QColor("#35434d"))
                fmt.setCellPadding(7)
                fmt.setTopMargin(10)
                fmt.setBottomMargin(10)
                table.setFormat(fmt)
                for col in range(table.columns()):
                    cell = table.cellAt(0, col)
                    fmt = cell.format()
                    fmt.setBackground(QColor(tint or "#283840"))
                    cell.setFormat(fmt)
                for i in range(1, table.rows()):
                    for j in range(1, table.columns()):
                        cell = table.cellAt(i, j)
                        value = cell.firstCursorPosition().block().text()
                        color = None
                        if value == "OK":
                            color = "#173932"
                        elif value in ("Сбой", "Есть"):
                            color = "#542934"
                        elif value in ("Возможен сброс", "Изменился"):
                            color = "#544125"
                        elif j == 3 and value.startswith(("+", "-")):
                            key = (
                                table.cellAt(i, 0).firstCursorPosition().block().text()
                            )
                            alert = key.startswith(
                                ("Ошибки DNS", "Вытеснения", "Аномалии")
                            )
                            color = (
                                "#544125"
                                if alert and value.startswith("+")
                                else "#223d53"
                            )
                        if color:
                            fmt = cell.format()
                            fmt.setBackground(QColor(color))
                            cell.setFormat(fmt)
        self.moveCursor(QTextCursor.Start)

    def setPlainText(self, text):
        self.source = text
        super().setPlainText(text)
        self.reset_scroll.start(0)
