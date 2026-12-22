import time
from PySide6.QtWidgets import QCheckBox, QComboBox, QMessageBox, QPlainTextEdit
from ui import label, row, btn, AQUA, LIME
from storage import save_config, clock
from metrics import worker
import slots, updates


class UpdatePanel:
    def update_page(self, v):
        self.target = None
        self.release = None
        self.busy_update = False
        self.channel = QComboBox()
        self.channel.addItems(["Стабильный", "Тестовый"])
        self.channel.setCurrentIndex(int(self.cfg.get("testing", True)))
        self.auto_check = QCheckBox("Проверять при запуске")
        self.auto_check.setChecked(self.cfg.get("auto_check", True))
        self.current = label("Установлена  " + updates.CURRENT, "section", AQUA)
        self.available = label("Доступна  —", "section")
        self.when = label("Последняя проверка · " + self.cfg.get("checked", "—"), "sub")
        v.addLayout(row(self.current, None, self.available))
        v.addLayout(row(label("Канал"), self.channel, None, self.auto_check))
        v.addWidget(self.when)
        self.update_status = label(
            "Проверка обращается к GitHub. Установка выполняется только по вашему запросу.",
            "sub",
        )
        self.update_status.setWordWrap(True)
        v.addWidget(self.update_status)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setPlaceholderText("Здесь появится описание выпуска с GitHub.")
        self.notes.setMinimumHeight(140)
        v.addWidget(self.notes, 1)
        self.check_btn = btn("Проверить обновления", self.check_update)
        self.install_btn = btn("Скачать и установить", self.install_update, True)
        self.back_btn = btn("Откатить", self.rollback)
        self.install_btn.setEnabled(False)
        self.install_btn.setToolTip(
            "Доступно для более новой совместимой версии с SHA-256"
        )
        self.previous = None
        try:
            self.previous = slots.state().get("previous")
            if self.previous:
                self.back_btn.setText(
                    "Вернуть " + slots.version(slots.resolve(self.previous))
                )
        except Exception:
            self.previous = None
        self.back_btn.setEnabled(bool(self.previous))
        v.addLayout(row(self.check_btn, self.install_btn, None, self.back_btn))
        hint = label(
            "Тестовый канал включает предварительные выпуски. При перезапуске отчёты, хранящиеся только в памяти, будут потеряны.",
            "sub",
        )
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.channel.currentIndexChanged.connect(self.update_options)
        self.auto_check.toggled.connect(self.update_options)

    def update_options(self, *_):
        testing = bool(self.channel.currentIndex())
        if self.cfg.get("testing", True) != testing:
            self.release = None
            self.install_btn.setEnabled(False)
            self.available.setText("Доступна  —")
            self.notes.clear()
            self.indicator(False)
            self.update_status.setText("Канал изменён. Проверьте обновления.")
        self.cfg.update(testing=testing, auto_check=self.auto_check.isChecked())
        try:
            save_config(self.cfg)
        except Exception as e:
            self.warn(str(e))

    def indicator(self, active):
        self.version_label.setText(
            "Bridge  " + updates.CURRENT + ("   ● новая" if active else "")
        )
        self.version_label.setStyleSheet("color:" + LIME if active else "")
        self.links[7].setText(" 08    Обновления" + ("  ●" if active else ""))

    def update_task(self, kind, func):
        if self.busy_update:
            return
        self.busy_update = True
        for button in (self.channel, self.check_btn, self.install_btn, self.back_btn):
            button.setEnabled(False)
        self.update_status.setText(
            "Проверяем GitHub…" if kind == "check" else "Загрузка и проверка SHA-256…"
        )

        def run():
            try:
                self.q.put(("update", (kind, func(), None)))
            except Exception as exc:
                self.q.put(("update", (kind, None, str(exc)[:240])))

        worker(run)

    def check_update(self):
        if self.exiting or self.busy_update:
            return
        testing = bool(self.channel.currentIndex())
        self.release = None
        self.notes.clear()
        self.available.setText("Доступна  —")
        self.indicator(False)
        self.update_task("check", lambda: updates.latest(testing))

    def update_result(self, event):
        kind, value, error = event
        self.busy_update = False
        self.channel.setEnabled(True)
        self.check_btn.setEnabled(True)
        self.back_btn.setEnabled(bool(self.previous))
        self.install_btn.setEnabled(bool(self.release and self.release.get("sha")))
        if error is not None:
            self.update_status.setText("Ошибка · " + error)
            self.log("Обновления · " + error, "Ошибки")
            return
        if kind == "install":
            self.update_status.setText("Проверка файлов пройдена.")
            return self.activate_version(value)
        self.cfg["checked"] = clock(time.time())
        self.when.setText("Последняя проверка · " + self.cfg["checked"])
        try:
            save_config(self.cfg)
        except Exception as e:
            self.log("Дата проверки не сохранена · " + str(e), "Ошибки")
        if not value:
            self.update_status.setText("В выбранном канале пока нет выпусков.")
            return
        version = value["version"]
        self.notes.setPlainText(value["notes"])
        self.available.setText(
            "Доступна  " + version + (" · тестовая" if value["pre"] else "")
        )
        newer = updates.number(version) > updates.number(updates.CURRENT)
        self.indicator(newer)
        if newer:
            self.release = value
            self.install_btn.setEnabled(bool(value["sha"]))
            msg = (
                "Доступно обновление " + version
                if value["sha"]
                else "Нет контрольной суммы. Автоустановка недоступна."
            )
        else:
            msg = "В этом канале более новых версий нет."
        self.update_status.setText(msg)
        self.log("GitHub · " + msg)

    def install_update(self):
        if not self.release or self.busy_update:
            return
        if self.pending or self.test:
            return self.warn("Дождитесь окончания диагностики.")
        r = self.release
        if (
            QMessageBox.question(
                self,
                "Установка",
                "Загрузить версию "
                + r["version"]
                + " и перезапустить Bridge? Туннель прервётся, несохранённые отчёты исчезнут.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.update_task("install", lambda: updates.download(r))

    def rollback(self):
        if (
            self.previous
            and not self.busy_update
            and QMessageBox.question(
                self,
                "Откат",
                "Вернуться к предыдущей сборке и перезапустить Bridge? Текущие настройки сохранятся, отчёты в памяти исчезнут.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.activate_version(self.previous)

    def activate_version(self, token):
        if self.pending or self.test:
            self.update_status.setText(
                "Идёт диагностика. Повторите установку после её завершения."
            )
            return
        try:
            slots.resolve(token)
        except Exception as e:
            return self.warn(str(e))
        self.target = token
        self.quit()
