"""Tachyon Ollama Bridge 0.8.0 • Windows"""

import sys, time, os, queue, html, difflib, threading, traceback
from pathlib import Path

if __name__ == "__main__":
    from launch import main

    main()
    sys.exit(0)

from ui import *
import slots, updates
from update_panel import UpdatePanel
import core as b
import reports
from storage import (
    DATA,
    SET,
    DB,
    PROFILES,
    load,
    startup,
    save_config,
    save_rows,
    read_rows,
    clock,
    num,
)
from metrics import worker, sample, owner
from collections import deque


class Panel(QMainWindow, UpdatePanel):
    def __init__(self, launch=True):
        super().__init__()
        self.setWindowTitle(f"Tachyon Ollama Bridge  •  {updates.CURRENT}")
        self.setWindowIcon(icon())
        self.resize(1190, 785)
        self.setMinimumSize(920, 595)
        self.cfg = load()
        self.rows = read_rows()
        self.recheck_result = None
        self.session = []
        self.pending = set()
        self.latest = next((x for x in reversed(self.rows) if x.get("answer")), None)
        self.logs = deque(maxlen=500)
        self.q = queue.Queue()
        self.s = self.tunnel = None
        self.exiting = False
        self.running = False
        self.tries = 0
        self.reconnect = 0
        self.linked = False
        self.checked = False
        self.data = {}
        self.test = False
        self.started = time.monotonic()
        self.generation = 0
        self.lastrow = None
        self.last_context_row = None
        self.ctx = 0
        self.selected = None
        self.tray = None
        self.keys = Keys(self)
        QApplication.instance().installEventFilter(self.keys)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(218)
        layout.addWidget(rail)
        nav = QVBoxLayout(rail)
        nav.setContentsMargins(15, 25, 15, 20)
        nav.setSpacing(4)
        mark = label()
        mark.setPixmap(icon().pixmap(35, 35))
        nav.addLayout(row(mark, label("Tachyon", "value"), None))
        self.version_label = label(f"Bridge  {updates.CURRENT}", "sub")
        nav.addWidget(self.version_label)
        nav.addSpacing(6)
        self.pages = QStackedWidget()
        self.links = []
        self.names = [
            "Обзор",
            "Диагностика",
            "Статистика",
            "Журнал",
            "История",
            "Настройки ИИ",
            "Настройки Bridge",
            "Обновления",
        ]
        for i, n in enumerate(self.names):
            k = btn(f" {i + 1:02}    {n}", lambda j=i: self.go(j))
            k.setObjectName("nav")
            k.setCheckable(True)
            nav.addWidget(k)
            self.links.append(k)
        nav.addStretch()
        self.link = label("SSH · —", "sub")
        self.link.setWordWrap(True)
        self.up = label("Bridge · —", "sub")
        self.age = label("", "sub")
        for widget in (self.up, self.link, self.age):
            nav.addWidget(widget)
        nav.addSpacing(10)
        nav.addLayout(row(btn("В трей", self.hide_tray), btn("Выход", self.quit)))
        body = QVBoxLayout()
        body.setContentsMargins(22, 20, 22, 17)
        body.setSpacing(14)
        layout.addLayout(body, 1)
        self.title = label("", "title")
        self.toggle = btn("Запустить", self.switch)
        self.probe = btn("Проверить модель", self.check, True)
        body.addLayout(row(self.title, None, self.toggle, self.probe))
        self.info = label("", "sub")
        self.info.setWordWrap(True)
        body.addWidget(self.info)
        body.addWidget(self.pages, 1)
        self.footer = label("Готово", "sub")
        self.footer.setWordWrap(True)
        body.addWidget(self.footer)
        for build in [
            self.overview,
            self.report,
            self.stats,
            self.journal,
            self.history,
            self.instructions,
            self.preferences,
            self.update_page,
        ]:
            page = QWidget()
            v = QVBoxLayout(page)
            v.setContentsMargins(0, 0, 5, 0)
            v.setSpacing(13)
            build(v)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(page)
            self.pages.addWidget(area)
        self.go(0)
        self.refresh()
        self.show_report(self.latest)
        self.follow = True
        old = DATA / "history.txt"
        if old.exists():
            for line in old.read_text(encoding="utf-8", errors="replace").splitlines()[
                -300:
            ]:
                self.logs.append(("Архив", line))
            self.draw_log()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        if launch:
            self.install_tray()
            self.timer.start(200)
            self.running = True
            self.start()
            worker(self.watch)
            if self.auto_check.isChecked():
                QTimer.singleShot(1700, self.check_update)
            if "--startup" in sys.argv and self.tray and self.s and self.cfg["ssh"]:
                QTimer.singleShot(500, self.hide_tray)

    def overview(self, v):
        self.gauges = [
            Metric(t, i in (0, 2))
            for i, t in enumerate(
                ("Контекст модели", "Видеопамять", "Загрузка GPU", "Процессор")
            )
        ]
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, w in enumerate(self.gauges):
            grid.addWidget(w, 0, i)
            grid.setColumnStretch(i, 1)
        v.addLayout(grid)
        context_box, detail = card()
        detail.addWidget(label("Контекст и последний запрос", "section"))
        self.context_limits = label("—", "sub")
        self.context_usage = label("—", "sub")
        self.context_transfer = label("—", "sub")
        self.context_speed = label("—", "sub")
        self.context_warning = label("", "sub", "#f0bf68")
        for field in (
            self.context_limits,
            self.context_usage,
            self.context_transfer,
            self.context_speed,
            self.context_warning,
        ):
            field.setWordWrap(True)
            detail.addWidget(field)
        self.context_warning.hide()
        v.addWidget(context_box)
        f, a = card()
        self.graph = Plot()
        self.graph.setMinimumHeight(115)
        self.speed = label("", "sub")
        a.addLayout(row(label("Время ответа", "section"), None, self.speed))
        a.addWidget(self.graph, 1)
        a.addLayout(
            row(
                label("Последние 24 запроса этой сессии", "sub"),
                None,
                label("Новые справа  →", "sub"),
            )
        )
        self.graph.setMinimumWidth(290)
        box, d = card()
        box.setMinimumWidth(255)
        d.addWidget(label("Сеанс", "section"))
        self.numbers = []
        for name in (
            "Запросы",
            "Ошибки",
            "Токены",
            "Переподключения",
            "Последний запрос",
        ):
            val = label("—", "", AQUA)
            d.addLayout(row(label(name, "sub"), None, val))
            self.numbers.append(val)
        line = row(f, box)
        line.setStretch(0, 3)
        line.setStretch(1, 2)
        v.addLayout(line, 2)
        v.addLayout(
            row(
                label("Последние запросы", "section"),
                None,
                btn("Открыть журнал", lambda: self.go(3)),
            )
        )
        self.recent = table(["Время", "HTTP", "Секунды", "Токены", "Этап"])
        self.recent.setMinimumHeight(151)
        v.addWidget(self.recent, 2)

    def report(self, v):
        self.caption = label("", "sub")
        self.caption.setWordWrap(True)
        v.addWidget(self.caption)
        self.diffbtn = btn("Сравнить с исходным", self.retry_diff)
        self.diffbtn.hide()
        self.auditbtn = btn("Сверка с Tachyon", self.view_audit, True)
        v.addLayout(row(self.auditbtn, self.diffbtn, None))
        self.summary = QWidget()
        grid = QHBoxLayout(self.summary)
        grid.setContentsMargins(0, 0, 0, 0)
        self.badges = []
        for title in ("Состояние", "Расхождения", "Проверить", "Справочно", "Нет данных", "Интервал"):
            card = QFrame()
            card.setObjectName("card")
            stack = QVBoxLayout(card)
            stack.addWidget(label(title, "sub"))
            value = label("—", "value")
            value.setWordWrap(True)
            self.badges.append(value)
            stack.addWidget(value)
            grid.addWidget(card, 1)
        v.addWidget(self.summary)
        self.summary.hide()
        self.answer = MarkdownView()
        self.answer.setReadOnly(True)
        self.answer.setMinimumHeight(230)
        self.answer.setStyleSheet("font-size:15px;padding:13px")
        v.addWidget(self.answer, 1)
        v.addLayout(
            row(
                btn("Последний ответ", lambda: self.show_report(self.latest)),
                None,
                btn("Сверка MD", self.export_evidence),
                btn("Копировать", self.copy_report),
                btn("Сохранить TXT", lambda: self.export("txt")),
                btn("Сохранить MD", lambda: self.export("md"), True),
            )
        )
        note = label(
            "Для снимка запустите AI Doctor в Tachyon. Сверка доступна в памяти до выхода. Кнопка «Проверить модель» выполняет только тест связи и вызов инструмента.",
            "sub",
        )
        note.setWordWrap(True)
        v.addWidget(note)

    def stats(self, v):
        self.aggregate = label("", "section")
        self.aggregate.setWordWrap(True)
        v.addWidget(self.aggregate)
        f, a = card()
        a.addWidget(label("Токены за запрос   /   последние 24", "section"))
        self.vol = Plot(LIME)
        a.addWidget(self.vol)
        v.addWidget(f, 1)
        self.table = table(
            [
                "Время",
                "HTTP",
                "Вход",
                "Выход",
                "Всего",
                "Tachyon, Б",
                "Доп. симв.",
                "Сек.",
                "Инструменты",
                "Контекст",
                "Ollama до, Б",
                "Ollama после, Б",
            ]
        )
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            9, QHeaderView.ResizeToContents
        )
        for col in (10, 11):
            self.table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeToContents
            )
        self.table.setMinimumHeight(195)
        v.addWidget(self.table, 2)
        note = label(
            "Статистика за запуск. Tachyon — входящий HTTP JSON; Ollama до/после — байты основного запроса до/после оптимизации. Процент — экономия байтов. Тест модели исключён из итогов.",
            "sub",
        )
        note.setWordWrap(True)
        v.addWidget(note)

    def journal(self, v):
        self.filter = QComboBox()
        self.filter.addItems(["Все", "SSH", "Запросы", "Ошибки", "Система", "Архив"])
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по журналу")
        v.addLayout(
            row(
                self.filter,
                self.search,
                btn(
                    "Копировать всё",
                    lambda: QApplication.clipboard().setText(
                        self.console.toPlainText()
                    ),
                ),
            )
        )
        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setAcceptRichText(False)
        self.console.setStyleSheet(
            "font:13px 'Consolas','DejaVu Sans Mono';padding:8px"
        )
        v.addWidget(self.console, 1)
        self.filter.currentIndexChanged.connect(self.draw_log)
        self.search.textChanged.connect(self.draw_log)
        v.addWidget(
            label(
                "Токены указаны в порядке вход / выход / всего. Архив содержит записи версии 0.3.",
                "sub",
            )
        )

    def history(self, v):
        self.hist = table(
            [
                "Дата",
                "HTTP",
                "Токены",
                "Отчёт",
                "Разделы",
                "Профиль",
                "Модель",
                "Контекст",
            ]
        )
        self.hist.horizontalHeader().setSectionResizeMode(6, QHeaderView.Stretch)
        self.hist.horizontalHeader().setSectionResizeMode(
            7, QHeaderView.ResizeToContents
        )
        self.hist.setSelectionMode(QAbstractItemView.ExtendedSelection)
        v.addWidget(self.hist, 1)
        self.hist.cellDoubleClicked.connect(lambda *_: self.open_selected())
        v.addLayout(
            row(
                btn("Открыть", self.open_selected, True),
                btn("Проверить заново", self.recheck),
                btn("Сравнить два", self.compare),
                None,
                btn("Очистить историю", self.clear),
            )
        )
        n = label(
            "Повторная проверка использует применённый шаблон без обращения к Ollama. Для сравнения выделите два отчёта с Ctrl. «Память» означает, что текст доступен только до выхода. Сохранение на диск настраивается отдельно. Контекст: режим и экономия байтов.",
            "sub",
        )
        n.setWordWrap(True)
        v.addWidget(n)

    def instructions(self, v):
        self.profiles = QComboBox()
        self.profiles.addItems(list(PROFILES))
        self.profiles.setCurrentText(self.cfg["profile"])
        self.custom = self.cfg["custom"]
        self.prev = self.profiles.currentText()
        self.count = label("", "sub")
        self.prompt = QPlainTextEdit()
        self.prompt.setMinimumHeight(225)
        v.addLayout(row(label("Профиль"), self.profiles, None, self.count))
        columns = QHBoxLayout()
        columns.addWidget(self.prompt, 65)
        panel = QFrame()
        panel.setObjectName("card")
        panel.setMinimumWidth(365)
        right = QVBoxLayout(panel)
        right.setSpacing(7)
        tabs = QTabWidget()
        tabs.setStyleSheet(
            "QTabWidget::pane{border:0} QTabBar::tab{background:#202a32;color:#afbfcb;padding:7px} QTabBar::tab:selected{background:#2c3b28;color:#c0f56f}"
        )
        right.addWidget(tabs)
        gen, control = QWidget(), QWidget()
        tabs.addTab(gen, "Генерация")
        tabs.addTab(control, "Заключение")
        tools = QWidget()
        tabs.addTab(tools, "Инструменты")
        layout = QVBoxLayout(tools)
        layout.setContentsMargins(0, 5, 0, 0)
        self.tool_mode = QComboBox()
        for key, title in b.TOOL_MODES.items():
            self.tool_mode.addItem(title, key)
        self.tool_mode.setCurrentIndex(self.tool_mode.findData(self.cfg["tool_mode"]))
        self.applied_tools = label("", "sub")
        self.applied_tools.setWordWrap(True)
        self.tool_mode.currentIndexChanged.connect(self.update_tool_mode)
        self.update_tool_mode()
        self.tool_limit = QSpinBox()
        self.tool_limit.setRange(1, 4)
        self.tool_limit.setToolTip("От 1 до 4 инструментов. По умолчанию 3.")
        self.tool_limit.setValue(self.cfg["tool_limit"])
        self.tool_verify = QCheckBox("Проверять выполнение запроса")
        self.flight_guard = QCheckBox("Сверять ответы Flight Recorder")
        self.tool_verify.setChecked(self.cfg["tool_verify"])
        self.flight_guard.setChecked(self.cfg["flight_guard"])
        layout.addWidget(self.tool_mode)
        layout.addWidget(self.applied_tools)
        layout.addLayout(row(label("Лимит на запрос"), None, self.tool_limit))
        layout.addWidget(self.tool_verify)
        layout.addWidget(self.flight_guard)
        tip = label(
            "Только чтение. Для явного вызова начните строку с «Вызови» и имени инструмента.",
            "sub",
        )
        tip.setWordWrap(True)
        layout.addWidget(tip)
        layout.addStretch()
        general, checks = QVBoxLayout(gen), QVBoxLayout(control)
        for group in (general, checks):
            group.setContentsMargins(0, 5, 0, 0)
        self.temp = QDoubleSpinBox()
        self.temp.setRange(-0.1, 2)
        self.temp.setSingleStep(0.1)
        self.temp.setSpecialValueText("Авто")
        self.temp.setValue(self.cfg["temperature"])
        self.maximum = QSpinBox()
        self.maximum.setRange(0, 131072)
        self.maximum.setSpecialValueText("Авто")
        self.maximum.setValue(self.cfg["output_limit"])
        general.addLayout(row(label("Температура"), None, self.temp))
        general.addLayout(row(label("Лимит токенов"), None, self.maximum))
        general.addWidget(label("Авто сохраняет параметры запроса.", "sub"))
        self.context_mode = QComboBox()
        for key, title in reports.CONTEXT_MODES.items():
            self.context_mode.addItem(title, key)
        self.context_mode.setCurrentIndex(
            self.context_mode.findData(self.cfg["context_mode"])
        )
        self.applied_context = label("", "sub")
        self.applied_context.setWordWrap(True)
        self.context_mode.currentIndexChanged.connect(self.update_context_mode)
        self.update_context_mode()
        general.addLayout(row(label("Контекст"), self.context_mode))
        general.addWidget(self.applied_context)
        context_help = label(
            "Полный — без сокращений; сбалансированный — группировка неактивных узлов; компактный — ещё меньше справок и истории. Размер окна Ollama не меняется.",
            "sub",
        )
        context_help.setWordWrap(True)
        general.addWidget(context_help)
        self.checkparts = QCheckBox("Проверять разделы")
        self.repair = QCheckBox("Дополнять разделы")
        self.checkparts.setChecked(self.cfg["check_sections"])
        self.repair.setChecked(self.cfg["repair"])
        self.mode = QComboBox()
        self.mode.addItems(list(reports.MODES.values()))
        self.mode.setCurrentText(
            reports.MODES.get(self.cfg.get("conclusion"), "Гибридный")
        )
        self.review_options = {}
        self.budget = QSpinBox()
        self.budget.setRange(10, 165)
        self.budget.setSuffix(" с")
        self.budget.setValue(self.cfg["budget"])
        self.budget.setToolTip(
            "Общий бюджет для повтора. Укажите меньше таймаута Tachyon."
        )
        for box in (self.checkparts, self.repair):
            right.addWidget(box)
            box.toggled.connect(self.length)
        general.addLayout(row(label("Бюджет времени"), None, self.budget))
        checks.addWidget(self.mode)
        self.mode.setToolTip(
            "Для раздела «Итоговое заключение». Гибридный режим сохраняет согласованный итог ИИ, иначе его составляет Bridge."
        )
        for k, title in reports.OPTIONS.items():
            box = QCheckBox(title)
            box.setChecked(self.cfg.get(k, True))
            self.review_options[k] = box
            checks.addWidget(box)
        self.sections_label = label("", "sub")
        right.addWidget(self.sections_label)
        self.outline = QListWidget()
        self.outline.setMinimumHeight(78)
        self.outline.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right.addWidget(self.outline, 1)
        self.lastcheck = label("", "sub", AQUA)
        self.lastcheck.setWordWrap(True)
        right.addWidget(self.lastcheck)
        columns.addWidget(panel, 35)
        v.addLayout(columns, 1)
        self.prompt.textChanged.connect(self.length)
        self.profiles.currentTextChanged.connect(self.profile)
        self.profile(self.prev, True)
        v.addLayout(
            row(
                btn("Копировать в свой профиль", self.clone_profile),
                None,
                btn("Применить профиль", self.apply_profile, True),
            )
        )
        n = label(
            "Стандартный профиль оставляет штатную инструкцию Tachyon. Дополнение отправляется вместе с каждым запросом. Фактический размер виден в журнале.",
            "sub",
        )
        n.setWordWrap(True)
        v.addWidget(n)

    def preferences(self, v):
        self.models = QComboBox()
        self.models.setEditable(True)
        self.models.setCurrentText(self.cfg["model"])
        self.router = QLineEdit(self.cfg["router"])
        self.opts = {}
        for title, w in [
            ("Модель Ollama   ·   укажите то же имя в Tachyon", self.models),
            ("Адрес OpenWrt   ·   root, порт 22", self.router),
        ]:
            v.addWidget(label(title, "sub"))
            v.addWidget(w)
        for k, t in [
            ("ssh", "Автоматический SSH и восстановление связи"),
            ("tray", "Сворачивать в трей при закрытии окна"),
            ("auto", "Запускать при входе в Windows"),
            ("history", "Хранить метрики последних 300 запросов"),
            ("reports", "Сохранять тексты отчётов на этом компьютере"),
        ]:
            w = QCheckBox(t)
            w.setChecked(startup() if k == "auto" else self.cfg[k])
            self.opts[k] = w
            v.addWidget(w)
        self.limit = QSpinBox()
        self.limit.setRange(1, 300)
        self.limit.setValue(self.cfg["limit"])
        v.addLayout(row(label("Количество сохраняемых отчётов"), self.limit, None))
        note = label(
            "Тексты могут содержать адреса, домены и другие данные сети. Хранилище локальное, без шифрования. При отключении хранения после подтверждения сохранённые тексты удаляются.",
            "sub",
        )
        note.setWordWrap(True)
        v.addWidget(note)
        v.addLayout(
            row(
                label(
                    "Изменения профиля применяются на вкладке «Настройки ИИ».", "sub"
                ),
                None,
                btn("Сохранить настройки", self.apply, True),
            )
        )
        v.addStretch()

    def go(self, i):
        self.pages.setCurrentIndex(i)
        self.title.setText(self.names[i])
        for j, k in enumerate(self.links):
            k.setChecked(i == j)

    def profile(self, name, first=False):
        if self.prev == "Пользовательский" and not first:
            self.custom = self.prompt.toPlainText()
        self.prev = name
        self.prompt.setReadOnly(name != "Пользовательский")
        self.prompt.setPlainText(
            self.custom if name == "Пользовательский" else PROFILES[name]
        )
        self.prompt.setPlaceholderText("Без дополнительной инструкции")
        self.length()

    def length(self):
        self.repair.setEnabled(self.checkparts.isChecked())
        self.budget.setEnabled(self.checkparts.isChecked() and self.repair.isChecked())
        for control in (self.mode, *self.review_options.values()):
            control.setEnabled(self.budget.isEnabled())
        items = reports.template(self.prompt.toPlainText())
        self.sections_label.setText(f"Разделы шаблона · {len(items)}")
        self.outline.clear()
        key = reports.signature(items)
        last = self.recheck_result
        local = bool(last and last.get("template_id") == key)
        if not local:
            last = next(
                (x for x in reversed(self.rows) if x.get("template_id") == key), {}
            )
        self.lastcheck.setText(
            ("Локальная проверка · " if local else "Последняя проверка · ")
            + reports.quality(last)
        )
        self.lastcheck.setStyleSheet(
            "color:"
            + (RED if last.get("missing") or reports.structural(last) else AQUA)
        )
        for n, title in items.items():
            item = QListWidgetItem(n + ". " + title, self.outline)
            item.setToolTip(title)
            if last:
                desc = "есть"
                if last.get("unrecognized"):
                    desc = "?"
                elif n in last.get("duplicates", []):
                    desc = "повтор"
                elif n in last.get("wrong", []):
                    desc = "название"
                elif n in last.get("empty", []):
                    desc = "пусто"
                elif n in last["missing"]:
                    desc = "нет"
                elif n in last.get("before", []):
                    desc = "добавлен"
                if n in last.get("origins", {}):
                    desc = last["origins"][n]
                item.setText(desc + "   " + n + ". " + title)
                item.setForeground(
                    QColor(
                        AQUA if desc in ("есть", "добавлен", "ИИ", "Bridge") else RED
                    )
                )
                item.setToolTip(desc + " · " + title)
        if not items:
            self.outline.addItem("Нет заголовков вида ## 1. Тема")
        self.count.setText(f"{len(self.prompt.toPlainText())} / 4000 символов")

    def clone_profile(self):
        val = self.prompt.toPlainText()
        if self.prev == "Пользовательский":
            return
        if (
            self.custom
            and QMessageBox.question(
                self, "Профиль", "Заменить пользовательский текст выбранным профилем?"
            )
            != QMessageBox.Yes
        ):
            return
        self.custom = val
        self.profiles.setCurrentText("Пользовательский")

    def update_tool_mode(self, *args):
        mode = self.cfg["tool_mode"]
        changed = self.tool_mode.currentData() != mode
        self.applied_tools.setText(
            "Применён: "
            + b.TOOL_MODES[mode]
            + (" · нажмите «Применить профиль»" if changed else "")
        )
        self.applied_tools.setStyleSheet("color:" + ("#f0bf68" if changed else AQUA))

    def update_context_mode(self, *args):
        mode = self.cfg["context_mode"]
        changed = self.context_mode.currentData() != mode
        self.applied_context.setText(
            "Применён: "
            + reports.CONTEXT_MODES[mode]
            + (" · нажмите «Применить профиль»" if changed else "")
        )
        self.applied_context.setStyleSheet("color:" + ("#f0bf68" if changed else AQUA))

    def apply_profile(self):
        if self.pending or self.test:
            return self.warn("Дождитесь окончания запросов.")
        c = self.cfg.copy()
        name = self.profiles.currentText()
        if name == "Пользовательский":
            self.custom = self.prompt.toPlainText()
        c.update(
            tool_mode=self.tool_mode.currentData(),
            context_mode=self.context_mode.currentData(),
            tool_limit=self.tool_limit.value(),
            tool_verify=self.tool_verify.isChecked(),
            flight_guard=self.flight_guard.isChecked(),
            check_sections=self.checkparts.isChecked(),
            repair=self.repair.isChecked(),
            conclusion=list(reports.MODES)[self.mode.currentIndex()],
            **{k: box.isChecked() for k, box in self.review_options.items()},
            budget=self.budget.value(),
            temperature=self.temp.value() if self.temp.value() >= 0 else -1,
            output_limit=self.maximum.value(),
            custom=self.custom,
            prompt=self.prompt.toPlainText(),
            profile=name,
            assist=name != "Стандартный",
        )
        if c["assist"] and not c["prompt"].strip():
            return self.warn("Заполните инструкцию или выберите стандартный профиль.")
        try:
            save_config(c)
        except Exception as e:
            return self.warn(str(e))
        self.cfg = c
        if self.s:
            self.s.cfg = c.copy()
        self.update_tool_mode()
        self.update_context_mode()
        self.log(
            "Профиль применён · "
            + name
            + " · "
            + b.TOOL_MODES[c["tool_mode"]]
            + " · Контекст: "
            + reports.CONTEXT_MODES[c["context_mode"]]
        )
        self.update_metrics()

    def apply(self):
        c = self.cfg.copy()
        c.update(
            router=self.router.text().strip(),
            model=self.models.currentText().strip(),
            limit=self.limit.value(),
        )
        for k, w in self.opts.items():
            if k != "auto":
                c[k] = w.isChecked()
        if c["ssh"] and not b.KEY.exists():
            return self.warn("Отсутствует ключ Bridge. См. инструкцию 02-key.cmd.")
        if self.pending or self.test:
            return self.warn("Дождитесь окончания запросов.")
        if (
            (
                self.cfg["reports"]
                and (not c["reports"] or c["limit"] < self.cfg["limit"])
            )
            or (self.cfg["history"] and not c["history"])
        ) and QMessageBox.question(
            self,
            "История",
            "Применить новые ограничения и удалить лишние сохранённые записи?",
        ) != QMessageBox.Yes:
            return
        try:
            b.validate(c)
            save_config(c)
            startup(self.opts["auto"].isChecked())
            save_rows(self.rows, c)
        except Exception as e:
            return self.warn(str(e))
        restart = any(c[k] != self.cfg[k] for k in ("router", "ssh", "model"))
        self.cfg = c
        if restart and self.running:
            self.stop()
            self.switch()
        elif self.s:
            self.s.cfg = c.copy()
        self.log("Настройки сохранены")
        self.refresh()
        self.update_metrics()

    def warn(self, s):
        QMessageBox.warning(self, "Tachyon Bridge", s)

    def show_summary(self, r, before):
        s = r.get("snapshot", {})
        self.summary.setVisible(bool(s))
        flags = [s.get(k) for k in reports.CHECKS]
        state, color = (
            ("Есть сбой", RED)
            if False in flags
            else (("Штатное", AQUA) if all(flags) else ("Мало данных", MUTED))
        )
        if all(flags) and s.get("anomalies_count"):
            state, color = "Есть аномалии", "#f0bf68"
        issues = r.get("issues", [])
        groups = [reports.issue_group(i) for i in issues]
        counts = [
            (str(groups.count(name)), tint if name in groups else MUTED)
            for name, tint in (("Расхождения", RED), ("Проверить", "#ffd180"),
                               ("Справочно", "#80bfff"), ("Нет данных", MUTED))
        ]
        interval = "—"
        if before:
            minutes, seconds = divmod(round(r["observed"] - before["observed"]), 60)
            interval = f"{minutes} мин {seconds:02d} с"
        for badge, (value, tint) in zip(
            self.badges,
            [
                (state, color),
                *counts,
                (interval, MUTED),
            ],
        ):
            badge.setText(value)
            badge.setStyleSheet("color:" + tint + ";font-size:17px;font-weight:600")

    def view_audit(self):
        r = self.selected
        if not r:
            return
        if self.auditbtn.text() == "К отчёту ИИ":
            self.show_report(r)
            return
        before = (
            max(
                (
                    v
                    for v in self.rows
                    if v.get("snapshot")
                    and v.get("scope") == r.get("scope")
                    and v["observed"] < r["observed"]
                ),
                key=lambda v: v["observed"],
                default=None,
            )
            if r.get("snapshot")
            else None
        )
        self.follow = r is self.latest
        self.diffbtn.hide()
        self.auditbtn.setText("К отчёту ИИ")
        self.caption.setText(
            "Сверка Bridge   /   "
            + ((clock(before["observed"]) + " → ") if before else "")
            + clock(r.get("observed", r["time"]))
        )
        self.show_summary(r, before)
        self.answer.show_evidence(reports.evidence(r, before, self.rows))

    def show_report(self, r):
        self.summary.hide()
        self.auditbtn.setVisible(bool(r))
        self.auditbtn.setText(
            "Сверка · " + reports.verdict(r) if r else "Сверка с Tachyon"
        )
        self.diffbtn.setVisible(bool(r and r.get("original")))
        self.diffbtn.setText("Сравнить с исходным")
        self.selected = r
        self.follow = r is self.latest
        # Legacy saved reports may contain a JSON envelope; decode for display,
        # without modifying their stored text or old diagnostic counters.
        displayed = dict(r) if r else {}
        text = displayed.get("answer", "")
        if text and "report_format" not in displayed:
            _, text, kind = reports.parse_model_report(text)
            if kind != "text":
                displayed["report_format"] = kind
        if displayed.get("report_format") == "invalid_json":
            self.answer.setPlainText(text)
        else:
            self.answer.show_markdown(text)
        status = reports.response_status(displayed)
        self.caption.setText(
            f"{clock(r['time'])}   /   {r['model']}   /   {r['profile']}   /   {num(r['total'])} токенов  /  {reports.quality(displayed)}"
            + ("   /   " + status if status else "")
            if r
            else "Нет завершённых отчётов"
        )

    def retry_diff(self):
        r = self.selected
        if not r or not r.get("original"):
            return
        if self.diffbtn.text() == "Вернуться к отчёту":
            self.show_report(r)
            return
        self.follow = False
        self.auditbtn.hide()
        self.diffbtn.setText("Вернуться к отчёту")
        sections, _ = reports.scan(r["original"])
        original = next(
            (
                "\n".join(body)
                for _, title, body in sections
                if reports.norm(title) == "итоговое заключение"
            ),
            "",
        )
        prefix = (
            ("Исходное заключение ИИ до проверки\n\n" + original + "\n\n")
            if original
            else ""
        )
        self.answer.setPlainText(
            prefix
            + "\n".join(
                difflib.unified_diff(
                    r["original"].splitlines(),
                    r["answer"].splitlines(),
                    "Исходный",
                    "Дополненный",
                    lineterm="",
                )
            )
        )

    def copy_report(self):
        if self.answer.source:
            QApplication.clipboard().setText(self.answer.source)
            self.footer.setText("Скопировано")

    def export_evidence(self):
        row = self.selected
        if not row or not row.get("snapshot") or self.auditbtn.isHidden():
            return self.warn("Откройте один отчёт со снимком текущего сеанса.")
        # Export only the selected snapshot, even if a newer request finishes.
        text = reports.evidence(row)
        self.save_text(text, "md", "tachyon-audit-", "Сохранить сверку выбранного снимка")

    def export(self, ext):
        text = self.answer.source if ext == "md" else self.answer.toPlainText()
        self.save_text(text, ext, "tachyon-", "Сохранить отчёт")

    def save_text(self, text, ext, prefix, title):
        if not text:
            return self.warn("Пока нет текста для сохранения.")
        name, _ = QFileDialog.getSaveFileName(
            self,
            title,
            time.strftime(prefix + "%Y%m%d-%H%M%S.") + ext,
            f"{ext.upper()} (*.{ext})",
        )
        if name:
            try:
                Path(name).write_text(text, encoding="utf-8")
            except OSError as e:
                self.warn(str(e))

    def selections(self):
        return [
            self.rows[-1 - i.row()] for i in self.hist.selectionModel().selectedRows()
        ]

    def recheck(self):
        rows = self.selections()
        if len(rows) != 1 or not rows[0].get("answer"):
            return self.warn("Выберите одну запись с текстом отчёта.")
        expected = reports.template(self.cfg["prompt"]) if self.cfg["assist"] else {}
        if not expected:
            return self.warn(
                "Примените профиль с пронумерованными заголовками вида ## 1. Тема."
            )
        r = rows[0]
        text = r["answer"]
        if r.get("report_format") == "invalid_json" or "report_format" not in r:
            _, text, kind = reports.parse_model_report(text)
            if kind == "invalid_json":
                return self.warn("JSON ответа не разобран; повторите диагностику.")
        self.recheck_result = reports.inspect_report(expected, text)
        self.length()
        msg = (
            "Повторная проверка · "
            + clock(r["time"])
            + " · "
            + self.cfg["profile"]
            + " · "
            + reports.quality(self.recheck_result)
        )
        self.log(msg)
        self.show_report(r)
        self.caption.setText(msg)
        self.go(1)

    def open_selected(self):
        r = self.selections()
        if len(r) != 1 or not r[0].get("answer"):
            return self.warn("Выберите одну запись с текстом отчёта.")
        self.show_report(r[0])
        self.go(1)

    def compare(self):
        sel = sorted(self.selections(), key=lambda x: x["time"])
        if len(sel) != 2 or not all(x.get("answer") for x in sel):
            return self.warn("Выделите два отчёта с текстом.")
        a, b2 = sel
        diff = difflib.unified_diff(
            a["answer"].splitlines(),
            b2["answer"].splitlines(),
            clock(a["time"]),
            clock(b2["time"]),
            lineterm="",
        )
        text = "\n".join(diff) or "Тексты совпадают"
        self.auditbtn.hide()
        self.summary.hide()
        if a.get("snapshot") and b2.get("snapshot"):
            first, last = sorted(sel, key=lambda x: x["observed"])
            if first["scope"] == last["scope"]:
                text = (
                    reports.evidence(last, first, self.rows)
                    + "\n\n## Различия в отчётах\n\n"
                    + "\n".join("    " + l for l in text.splitlines())
                )
                self.show_summary(last, first)
                self.answer.show_evidence(text)
            else:
                self.answer.setPlainText(
                    "Разные сеансы Bridge. Сравниваются только тексты.\n\n" + text
                )
        else:
            self.answer.setPlainText(text)
        self.diffbtn.hide()
        self.follow = False
        self.caption.setText("Сравнение   /   − предыдущий текст     + новый текст")
        self.go(1)

    def clear(self):
        if (
            QMessageBox.question(
                self,
                "Очистка",
                "Удалить отчёты, статистику и старый журнал 0.3 с диска и из окна?",
            )
            != QMessageBox.Yes
        ):
            return
        try:
            DB.unlink(missing_ok=True)
            (DATA / "history.txt").unlink(missing_ok=True)
        except OSError as e:
            return self.warn(str(e))
        self.logs.clear()
        self.rows.clear()
        self.last_context_row = None
        self.recheck_result = None
        self.session.clear()
        self.latest = None
        self.lastrow = None
        self.show_report(None)
        self.console.clear()
        self.refresh()
        self.update_metrics()

    def log(self, msg, kind="Система"):
        self.logs.append((kind, time.strftime("%H:%M:%S   ") + msg))
        self.footer.setText(msg)
        self.draw_log()

    def draw_log(self, *_):
        f = self.filter.currentText()
        q = self.search.text().lower()
        colors = {"SSH": AQUA, "Ошибки": RED, "Запросы": LIME, "Архив": MUTED}
        lines = [
            f'<div style="color:{colors.get(k, "#c0d0dc")}">{html.escape(s)}</div>'
            for k, s in self.logs
            if (f == "Все" or k == f) and q in s.lower()
        ]
        self.console.setHtml("".join(lines))
        self.console.verticalScrollBar().setValue(
            self.console.verticalScrollBar().maximum()
        )

    def refresh(self):
        rec = [x for x in self.session if not x.get("service")]
        good = [x for x in rec if x["code"] == 200]
        sums = sum(x["total"] or 0 for x in rec)
        avg = sum(x["elapsed"] for x in rec) / max(1, len(rec))
        self.speed.setText(f"Среднее {avg:.2f} с" if rec else "Нет запросов")
        self.graph.values([x["elapsed"] for x in rec])
        self.vol.values([x["total"] or 0 for x in rec])
        self.aggregate.setText(
            f"Ollama · {len(rec)} запросов / {len(good)} успешных / {num(sums)} токенов / {avg:.2f} с    ·    Bridge · {len(self.session)-len(rec)} служебных"
        )
        for l, value in zip(
            self.numbers,
            [
                len(rec),
                len(rec) - len(good),
                num(sums),
                self.reconnect,
                clock(rec[-1]["time"])[-8:] if rec else "—",
            ],
        ):
            l.setText(str(value))
        fill(
            self.recent,
            [
                (
                    clock(x["time"])[-8:],
                    x["code"],
                    f"{x['elapsed']:.2f}",
                    num(x["total"]),
                    (
                        reports.tool_status(x)
                        if x["calls"]
                        or x.get("local_control")
                        or x.get("tool_mode") == "off"
                        else ""
                    )
                    or ("Ответ" if x["code"] == 200 else "Ошибка"),
                )
                for x in reversed(self.session[-6:])
            ],
        )
        fill(
            self.table,
            [
                (
                    clock(x["time"])[-8:],
                    x["code"],
                    num(x["inp"]),
                    num(x["out"]),
                    num(x["total"]),
                    num(x["size"]),
                    num(x["extra"]),
                    f"{x['elapsed']:.2f}",
                    reports.tool_status(x),
                    reports.context_status(x),
                    num(x.get("context_bytes_before")),
                    num(x.get("sent_size")),
                )
                for x in reversed(self.session[-300:])
            ],
        )
        limit = self.cfg["limit"] if self.cfg["reports"] else 0
        items = []
        for x in reversed(self.rows):
            desc = "—"
            if x.get("answer"):
                desc = "На диске" if limit > 0 else "Память"
                limit -= 1
            items.append(
                (
                    clock(x["time"]),
                    x["code"],
                    num(x["total"]),
                    desc,
                    reports.quality(x),
                    x["profile"],
                    x["model"],
                    reports.context_status(x),
                )
            )
        fill(self.hist, items)
        self.length()

    def update_metrics(self):
        d = self.data
        m = self.cfg["model"]
        names = d.get("models")
        if (
            names is not None
            and names != [self.models.itemText(i) for i in range(self.models.count())]
            and not self.models.view().isVisible()
        ):
            old = self.models.currentText()
            self.models.clear()
            self.models.addItems(names)
            self.models.setCurrentText(old)
        item = next(
            (
                x
                for x in d.get("active", [])
                if isinstance(x, dict) and m in (x.get("name"), x.get("model"))
            ),
            None,
        )
        state = (
            "Ollama недоступна"
            if names is None
            else ("Не установлена" if m not in names else "Ожидает запроса")
        )
        if item:
            size = item.get("size") or 0
            gpu = item.get("size_vram") or 0
            state = f"{gpu // 1048576} МиБ · " + (
                "100% GPU" if size and gpu >= size else "Проверьте ollama ps"
            )
        self.ctx = b.positive_int((item or {}).get("context_length")) or 0
        model_info = d.get("model_context", {})
        if model_info.get("model") != m:
            model_info = {}
        if self.s:
            self.s.context_info = dict(model_info)
        self.info.setText(
            f"{m}   /   {state}   /   {self.cfg['profile']}   /   Thinking выкл.   /   Инструменты: {b.TOOL_MODES[self.cfg['tool_mode']]}   /   Контекст: {reports.CONTEXT_MODES[self.cfg['context_mode']]}"
        )
        ctx, mem, gpu, cpu = self.gauges
        total = (
            (self.lastrow or {}).get("total")
            if (self.lastrow or {}).get("model") == m
            else None
        )
        pct = 100 * total / self.ctx if total and self.ctx else 0
        ctx.put(
            f"{pct:.1f} %" if pct else (num(self.ctx) if self.ctx else "—"),
            (
                f"{num(total)} / {num(self.ctx)}"
                if pct
                else ("токенов доступно" if self.ctx else "Модель не загружена")
            ),
            pct,
        )
        self.context_limits.setText(
            f"Максимум модели: {num(model_info.get('maximum'))}   ·   Настроен: {num(model_info.get('configured'))}   ·   Активен: {num(self.ctx or None)}"
        )
        last = self.lastrow if self.lastrow and self.lastrow.get("model") == m else {}
        attempt = (
            self.last_context_row
            if self.last_context_row and self.last_context_row.get("model") == m
            else {}
        )
        capacity = last.get("context_capacity") or self.ctx
        remaining = (
            max(0, capacity - last["total"])
            if capacity and last.get("total") is not None
            else None
        )
        scope = (
            "на момент запроса"
            if last.get("context_source") == "active"
            else (
                "по настроенному окну"
                if last.get("context_source") == "configured"
                else "по текущему окну"
            )
        )
        reserve = last.get("context_reserve")
        after_reserve = (
            max(0, capacity - last["inp"] - reserve)
            if capacity and reserve and last.get("inp") is not None
            else None
        )
        self.context_usage.setText(
            f"Вход: {num(last.get('inp'))}   ·   Выход: {num(last.get('out'))}   ·   Остаток: {num(remaining)} ({scope})   ·   Резерв ответа: {num(reserve)}   ·   Запас входа после резерва: {num(after_reserve)}"
            if last
            else "Токены: нет завершённых запросов к выбранной модели"
        )
        self.context_transfer.setText(
            reports.context_details(attempt)
            if attempt
            else "Передача: нет замера запроса"
        )

        def speed(key):
            value = last.get(key)
            return (
                f"{value:.1f} ток/с"
                if isinstance(value, (int, float)) and value > 0
                else "—"
            )

        self.context_speed.setText(
            f"Скорость по API · Вход: {speed('input_speed')}   ·   Генерация: {speed('speed')}"
        )
        warning = attempt.get("context_warning", "")
        if remaining is not None and capacity and remaining <= capacity * 0.15:
            warning = (
                warning + " " if warning else ""
            ) + "Последний ответ использовал не менее 85% окна контекста."
        self.context_warning.setText(warning)
        self.context_warning.setVisible(bool(warning))
        if d.get("size"):
            mem.put(
                f"{d['used'] / 1024:.1f} ГиБ",
                f"из {d['size'] / 1024:.1f} ГиБ",
                100 * d["used"] / d["size"],
            )
        else:
            mem.put("—", "Нет данных NVIDIA")
        gpu.put(
            f"{d['gpu']:.0f} %" if "gpu" in d else "—",
            "  ·  ".join(
                [
                    f"{d[k]:.0f} {unit}"
                    for k, unit in [("temp", "°C"), ("power", "Вт")]
                    if k in d
                ]
            )
            or "Нет данных",
            d.get("gpu", 0),
        )
        cpu.put(
            f"{d['cpu']:.0f} %" if "cpu" in d else "—",
            f"ОЗУ  {d['ram']:.0f} %" if "ram" in d else "—",
            d.get("cpu", 0),
        )

    def watch(self):
        while not self.exiting:
            self.q.put(("stats", sample(self.cfg["model"])))
            time.sleep(4)

    def switch(self):
        if self.running:
            self.stop()
        else:
            self.running = True
            self.tries = 0
            self.start()

    def start(self):
        if self.s or not self.running:
            return
        self.toggle.setText("Остановить")
        try:
            s = b.Server(self.cfg, lambda msg, *a: self.q.put(("log", msg)))
        except OSError as e:
            self.up.setText("11435 · повтор")
            self.tries += 1
            delay = min(30, 2 ** min(5, self.tries))
            self.log(f"Порт 11435 · {owner()} · {e} · повтор через {delay} с", "Ошибки")
            tag = self.generation
            QTimer.singleShot(
                delay * 1000, lambda: self.start() if self.generation == tag else None
            )
            return
        if startup():
            try:
                startup(True)
            except OSError as e:
                self.log("Автозапуск не обновлён · " + str(e), "Ошибки")
        self.s = s
        self.tries = 0
        s.event = lambda k, d: self.q.put((k, d))
        info = self.data.get("model_context", {})
        if info.get("model") == s.cfg["model"]:
            s.context_info = dict(info)
        s.start()
        self.up.setText("●  127.0.0.1:11435")
        self.up.setStyleSheet("color:" + LIME)
        self.log(f"Bridge {updates.CURRENT} запущен · " + s.cfg["model"])
        if s.cfg["ssh"]:
            self.tunnel = b.Tunnel(s, lambda state: self.q.put(("ssh", s, state)))
            worker(self.tunnel.run)
        else:
            self.link.setText("SSH · ручной режим")

    def stop(self):
        self.running = False
        self.generation += 1
        if self.tunnel:
            self.tunnel.close()
            self.tunnel = None
        if self.s:
            self.s.shutdown()
            self.s.server_close()
            self.s = None
        self.up.setText("Bridge остановлен")
        self.up.setStyleSheet("color:" + MUTED)
        self.link.setText("SSH · —")
        self.linked = False
        self.checked = False
        self.toggle.setText("Запустить")
        self.log("Bridge остановлен")

    def check(self):
        if self.test or not self.s:
            return
        self.test = True
        self.probe.setEnabled(False)
        self.log("Проверка модели…")

        def run():
            try:
                result = b.check(self.cfg["model"])
            except Exception as e:
                result = "Ошибка проверки · " + type(e).__name__
            self.q.put(("test", result))

        worker(run)

    def tick(self):
        for _ in range(100):
            try:
                k, *args = self.q.get_nowait()
            except queue.Empty:
                break
            x = args[0]
            if k == "update_progress":
                self.update_progress(*x)
            elif k == "update":
                self.update_result(x)
            elif k == "stats":
                self.data = x
                self.update_metrics()
            elif k == "test":
                self.test = False
                self.log(x, "Система" if x.startswith("PASS") else "Ошибки")
            elif k == "begin":
                self.pending.add(x)
            elif k == "result":
                start, r, answer = x
                self.pending.discard(start)
                if r["probe"]:
                    continue
                if answer:
                    self.recheck_result = None
                    r["answer"] = answer
                    self.latest = r
                    if self.follow:
                        self.show_report(r)
                self.session.append(
                    {
                        key: v
                        for key, v in r.items()
                        if key
                        not in (
                            "answer",
                            "original",
                            "snapshot",
                            "observed",
                            "scope",
                            "issues",
                        )
                    }
                )
                self.rows.append(r)
                self.rows = self.rows[-300:]
                if r["total"]:
                    self.lastrow = r
                if "sent_size" in r:
                    self.last_context_row = r
                try:
                    save_rows(self.rows, self.cfg)
                except OSError:
                    self.log("Ошибка записи истории", "Ошибки")
                self.refresh()
                self.update_metrics()
            elif k == "log":
                if (
                    self.ctx
                    and "HTTP 200" in x
                    and self.lastrow
                    and self.lastrow.get("model") == self.cfg["model"]
                    and not x.startswith("Тест")
                ):
                    import re

                    tokens = re.search(r"токены [0-9]+/[0-9]+/([0-9]+)", x)
                    if tokens:
                        x += f" | контекст {100*int(tokens[1])/self.ctx:.1f}% из {self.ctx}"
                self.log(
                    x,
                    (
                        "Система"
                        if x.startswith("Оценка контекста:")
                        else "Запросы" if "HTTP 200" in x else "Ошибки"
                    ),
                )
            elif k == "ssh" and self.s is x:
                state = args[1]
                ok = state == "Проверен"
                if ok and self.checked and not self.linked:
                    self.reconnect += 1
                    self.refresh()
                self.checked |= ok
                self.linked = ok
                self.link.setText("SSH · " + state)
                self.link.setStyleSheet("color:" + (AQUA if ok else MUTED))
                self.log("SSH · " + state, "SSH")
        elapsed = int(time.monotonic() - self.started)
        self.age.setText(
            f"Сеанс   {elapsed // 3600:02}:{elapsed // 60 % 60:02}:{elapsed % 60:02}"
        )
        self.probe.setEnabled(bool(self.s) and not self.test and not self.pending)
        if self.pending:
            self.footer.setText(
                f"Идёт запрос   ·   {time.monotonic() - min(self.pending):.1f} с   ·   активных {len(self.pending)}"
            )
        if (DATA / "show04").exists():
            (DATA / "show04").unlink(missing_ok=True)
            self.restore()

    def install_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        t = QSystemTrayIcon(self.windowIcon(), self)
        t.setToolTip(f"Tachyon Ollama Bridge {updates.CURRENT}")
        menu = QMenu(self)
        menu.addAction("Открыть", self.restore)
        menu.addAction("Выход", self.quit)
        t.setContextMenu(menu)
        t.activated.connect(
            lambda reason: (
                self.restore()
                if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
                else None
            )
        )
        t.messageClicked.connect(self.show_updates)
        t.show()
        self.tray = t

    def hide_tray(self):
        if self.tray:
            self.hide()
        else:
            self.showMinimized()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if self.cfg["tray"] and self.tray and not self.exiting:
            e.ignore()
            self.hide()
        else:
            self.quit()
            e.accept()

    def quit(self):
        if self.exiting:
            return
        self.exiting = True
        self.timer.stop()
        self.stop()
        if self.tray:
            self.tray.hide()
        QApplication.quit()


def run(app):
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setApplicationName("Tachyon Ollama Bridge")
    app.setWindowIcon(icon())
    window = Panel()
    window.show()
    app.aboutToQuit.connect(window.quit)
    slots.ready()
    app.exec()
    return window.target
