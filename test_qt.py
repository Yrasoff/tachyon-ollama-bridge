import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tempfile, threading, unittest, json, time
from pathlib import Path
from unittest.mock import patch
import app, storage, core as b
from test_bridge import Mock
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QKeyEvent


class QtTests(unittest.TestCase):
    def test_context_controls_and_metrics(self):
        w = self.w
        self.assertEqual(w.cfg["context_mode"], "balanced")
        w.context_mode.setCurrentIndex(w.context_mode.findData("compact"))
        self.assertEqual(w.cfg["context_mode"], "balanced")
        w.apply_profile()
        self.assertEqual(w.cfg["context_mode"], "compact")
        model = w.cfg["model"]
        w.data = dict(
            models=[model],
            active=[dict(name=model, size=1, size_vram=1, context_length=32768)],
            model_context=dict(
                model=model, maximum=262144, configured=32768, active=32768
            ),
        )
        w.lastrow = dict(
            model=model,
            inp=21000,
            out=1000,
            total=22000,
            context_capacity=32768,
            context_source="active",
            context_reserve=2048,
            speed=30.0,
        )
        w.last_context_row = dict(
            w.lastrow,
            context_mode="compact",
            context_bytes_before=90000,
            sent_size=60000,
            grouped_idle=40,
        )
        w.update_metrics()
        self.assertIn("262 144", w.context_limits.text())
        self.assertIn("10 768", w.context_usage.text())
        self.assertIn("33%", w.context_transfer.text())
        self.assertIn("30.0", w.context_speed.text())

    def test_statistics_and_history_context_columns(self):
        w = self.w
        request = dict(
            time=0,
            code=200,
            inp=15069,
            out=591,
            total=15660,
            elapsed=26.02,
            size=76381,
            extra=3651,
            calls=[],
            model=w.cfg["model"],
            profile="P",
            context_mode="compact",
            context_bytes_before=83145,
            sent_size=58350,
        )
        legacy = dict(request)
        for k in ("context_mode", "context_bytes_before", "sent_size"):
            legacy.pop(k)
        w.session = [legacy, request]
        w.rows = [legacy, request]
        w.refresh()
        self.assertEqual(w.table.horizontalHeaderItem(5).text(), "Tachyon, Б")
        self.assertEqual(w.table.item(0, 5).text(), "76 381")
        self.assertEqual(w.table.item(0, 10).text(), "83 145")
        self.assertEqual(w.table.item(0, 11).text(), "58 350")
        self.assertEqual(w.table.item(1, 10).text(), "—")
        self.assertIn("Компактный", w.hist.item(0, 7).text())
        self.assertEqual(w.hist.item(1, 7).text(), "—")

    def test_flight_table(self):
        batch = app.reports.flight_batch(
            [dict(outbound="direct", host="host.example:443", ts=1700000000,
                  error_kind="connect_timeout")], {}
        )
        view = self.w.answer
        view.show_evidence("\n".join(app.reports.flight_evidence(batch)))
        summary, table = view.document().rootFrame().childFrames()
        self.assertEqual(summary.cellAt(1, 1).firstCursorPosition().block().text(), "1 из 1")
        self.assertEqual(summary.cellAt(1, 3).firstCursorPosition().block().text(), "connect_timeout × 1")
        self.assertEqual((table.columns(), table.rows()), (4, 2))
        for column, expected in enumerate(("direct", "host.example:443", "connect_timeout", "2023-11-14 22:13:20")):
            self.assertEqual(table.cellAt(1, column).firstCursorPosition().block().text(), expected)

    def test_quote_card_rendering(self):
        w = self.w
        s = dict(recent_flight_failures=20)
        answer = "## 3. Проверка\nFlight Recorder: это исторические данные."
        row = dict(snapshot=s, answer=answer, issues=app.reports.audit(s, answer, b"{}"))
        w.answer.show_evidence(app.reports.evidence(row))
        table = w.answer.document().rootFrame().childFrames()[0]
        self.assertEqual(table.columns(), 2)
        self.assertEqual(table.cellAt(0, 0).format().background().color().name(), "#544125")
        self.assertIn("это исторические данные", w.answer.toPlainText())
        self.assertIn("Что проверить", w.answer.source)

    def test_summary62(self):
        w = self.w
        s = {k: True for k in app.reports.CHECKS}
        s.update({k: 47 for k in app.reports.NUMBERS})
        s["core_fd_limit"] = 65535
        s["nodes"] = {
            "direct": {
                "telemetry": dict(dial_ok=0, dial_fail=2249, error="connect_timeout")
            }
        }
        r = dict(
            snapshot=s,
            scope="example",
            time=time.time(),
            observed=time.time(),
            answer="## 7. Итоговое заключение\n\nПроверено\n\n*Источник · Bridge*",
            issues=app.reports.audit(s, "FD 49/65535", b"{}"),
            model="Qwen",
            profile="P",
            total=1234,
        )
        w.rows = [
            dict(r, observed=r["observed"] - 507, snapshot=dict(s, wan_probe_ms=42)),
            r,
        ]
        w.go(1)
        w.show_report(r)
        w.view_audit()
        for width in (1055, 1600):
            w.resize(width, 740)
            self.a.processEvents()
            self.a.processEvents()
            self.assertTrue(w.summary.isVisible())
            self.assertEqual(
                [x.text() for x in w.badges], ["Есть аномалии", "0", "0", "1", "0", "8 мин 27 с"]
            )
            self.assertEqual(w.answer.verticalScrollBar().value(), 0)
            self.assertEqual(w.answer.horizontalScrollBar().maximum(), 0)
        w.view_audit()
        self.assertTrue(w.summary.isHidden())
        self.assertEqual(w.answer.source, r["answer"])

    @classmethod
    def setUpClass(cls):
        cls.a = QApplication.instance() or QApplication([])
        cls.a.setStyle("Fusion")
        cls.a.setStyleSheet(app.STYLE)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for obj in (app, storage):
            q = patch.multiple(
                obj,
                DATA=self.root,
                DB=self.root / "requests04.json",
                SET=self.root / "settings.json",
            )
            q.start()
            self.addCleanup(q.stop)
        q = patch.object(app, "startup", return_value=False)
        q.start()
        self.addCleanup(q.stop)
        self.old = dict(b.DEFAULT, assist=True, prompt="Мои настройки v0.3.1")
        storage.atomic(storage.SET, self.old)
        self.w = app.Panel(False)
        self.w.resize(1055, 740)
        self.w.show()
        self.a.processEvents()

    def tearDown(self):
        self.w.stop()
        self.a.removeEventFilter(self.w.keys)
        self.w.hide()
        self.w.deleteLater()
        self.a.processEvents()

    def test_ui(self):
        w = self.w
        for i in range(8):
            w.links[i].click()
            self.a.processEvents()
            self.assertEqual(w.pages.currentIndex(), i)
            self.assertFalse(w.grab().isNull())
            self.assertEqual(w.pages.currentWidget().horizontalScrollBar().maximum(), 0)

    def test_migration(self):
        w = self.w
        self.assertEqual(w.prompt.toPlainText(), self.old["prompt"])
        w.profiles.setCurrentText("Краткий анализ")
        w.apply_profile()
        self.assertEqual(storage.load()["custom"], self.old["prompt"])
        w.profiles.setCurrentText("Пользовательский")
        self.assertEqual(w.prompt.toPlainText(), self.old["prompt"])
        self.assertTrue((self.root / "settings-before-04.json").exists())

    def test_keys(self):
        w = self.w
        w.go(5)
        self.a.processEvents()
        w.prompt.setPlainText("Пример")
        w.prompt.setFocus()

        def key(vk):
            ev = QKeyEvent(
                QEvent.KeyPress, Qt.Key_unknown, Qt.ControlModifier, 0, vk, 0
            )
            QApplication.sendEvent(w.prompt, ev)

        key(65)
        key(67)
        self.assertEqual(self.a.clipboard().text(), "Пример")
        key(88)
        self.assertEqual(w.prompt.toPlainText(), "")
        key(86)
        self.assertEqual(w.prompt.toPlainText(), "Пример")

    def test_history(self):
        c = dict(self.old, reports=True, limit=1)
        rows = [dict(answer="one"), dict(answer="two")]
        storage.save_rows(rows, c)
        self.assertEqual(storage.read_rows(), [{}, dict(answer="two")])
        storage.save_rows(rows, self.old)
        self.assertEqual(storage.read_rows(), [{}, {}])

    def test_render_legacy_and_invalid_envelopes(self):
        w = self.w
        original = json.dumps(
            dict(
                analysis="## 1. Общее состояние системы\nПроверено\nRSS ~21 МБ",
                confidence=0.92,
            ),
            ensure_ascii=False,
        ).replace("~21", "\\~21")
        row = dict(time=0, model="Qwen", profile="P", total=1, answer=original)
        w.show_report(row)
        self.assertTrue(w.answer.source.startswith("## 1."))
        self.assertNotIn('"analysis"', w.answer.source)
        self.assertEqual(row["answer"], original)
        w.show_report(dict(row, answer=original[:-1], report_format="invalid_json"))
        self.assertIn("JSON не разобран", w.caption.text())
        self.assertEqual(w.answer.source, original[:-1])
        w.show_report(
            dict(
                row,
                answer="## 1. Проверено",
                report_format="normalized_json",
                model_confidence=0.92,
            )
        )
        self.assertIn("confidence ИИ: 0.92", w.caption.text())

    def test_analysis(self):
        doc = dict(
            choices=[
                dict(
                    message=dict(content=json.dumps(dict(analysis="Состояние"))),
                    finish_reason="stop",
                )
            ]
        )
        self.assertEqual(b.decode(200, json.dumps(doc))[1], "Состояние")
        doc["choices"][0]["finish_reason"] = "length"
        self.assertFalse(b.decode(200, json.dumps(doc))[1])

    def test_audit_cycle(self):
        w = self.w
        now = time.time()
        a = dict(
            observed=now - 20,
            scope="s",
            snapshot=dict(dns_probe_ms=15),
            answer="a",
            time=now - 20,
            profile="p",
            model="m",
            total=1,
        )
        z = dict(a, observed=now, time=now, snapshot=dict(dns_probe_ms=6), answer="b")
        w.rows = [a, z]
        w.show_report(z)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "audit.md"
            z.update(context_mode="compact", issues=["Тест сверки"])
            with patch.object(app.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                w.export_evidence()
            exported = target.read_text(encoding="utf-8")
            self.assertIn("## Сверка с Tachyon", exported)
            self.assertIn("Тест сверки", exported)
            self.assertIn("Компактный", exported)
            self.assertNotIn("-9", exported)
            self.assertEqual(w.answer.source, "b")
        w.auditbtn.click()
        self.assertIn("-9", w.answer.source)
        w.auditbtn.click()
        self.assertEqual(w.answer.source, "b")
        with patch.object(w, "selections", return_value=[z, a]):
            w.compare()
            self.assertIn("-9", w.answer.source)
            self.assertIn("+b", w.answer.source)
            z["scope"] = "next"
            w.compare()
            self.assertNotIn("-9", w.answer.source)

    def test_live(self):
        w = self.w
        with (
            b.ThreadingHTTPServer((b.HOST, 0), Mock) as mock,
            patch.multiple(b, PORT=0, UP=mock.server_port),
        ):
            threading.Thread(
                target=mock.serve_forever, args=(0.01,), daemon=True
            ).start()
            w.switch()
            b.PORT = w.s.server_port
            self.assertIn("PASS", b.check(w.cfg["model"]))
            w.tick()
            self.assertEqual(w.rows, [])
            d = dict(
                model=w.cfg["model"], messages=[dict(role="system", content="SECRET")]
            )
            self.assertEqual(b.query(b.CHAT, d, port=b.PORT)[0], 200)
            time.sleep(0.02)
            w.tick()
            self.assertEqual(w.answer.toPlainText(), "OK")
            self.assertEqual(w.rows[0]["total"], 52)
            self.assertNotIn("answer", storage.read_rows()[0])
            self.assertNotIn("SECRET", storage.DB.read_text())
            self.assertIn(self.old["prompt"], mock.payload["messages"][0]["content"])
            w.stop()
            mock.shutdown()

    def test_tools65(self):
        w = self.w
        self.assertEqual(w.tool_mode.currentData(), "explicit")
        w.tool_mode.setCurrentIndex(w.tool_mode.findData("off"))
        self.assertIn("Применён: Явные", w.applied_tools.text())
        self.assertIn("Применить профиль", w.applied_tools.text())
        w.tool_limit.setValue(2)
        w.tool_verify.setChecked(False)
        w.flight_guard.setChecked(False)
        w.apply_profile()
        cfg = storage.load()
        self.assertEqual(w.applied_tools.text(), "Применён: Отключены")
        self.assertIn("Инструменты: Отключены", w.info.text())
        self.assertEqual(
            (
                cfg["tool_mode"],
                cfg["tool_limit"],
                cfg["tool_verify"],
                cfg["flight_guard"],
            ),
            ("off", 2, False, False),
        )
        w.session = [
            dict(
                service=True,
                time=0,
                code=200,
                elapsed=0.1,
                inp=None,
                out=None,
                total=None,
                size=12,
                extra=0,
                calls=["get_core_health"],
            )
        ]
        w.refresh()
        self.assertIn("Ollama · 0", w.aggregate.text())
        self.assertIn("Bridge · 1", w.aggregate.text())
        self.assertIn("Bridge", w.table.item(0, 8).text())
        w.session.append(
            dict(w.session[0], calls=[], local_control=True, tool_mode="off")
        )
        w.refresh()
        self.assertIn("Bridge · 2", w.aggregate.text())
        self.assertIn("запрос не выполнен", w.table.item(0, 8).text())
        w.pending.add(1)
        w.tool_mode.setCurrentIndex(w.tool_mode.findData("auto"))
        with patch.object(w, "warn") as warn:
            w.apply_profile()
            warn.assert_called_once()
        self.assertEqual(storage.load()["tool_mode"], "off")
        w.pending.clear()

    def test_review_options(self):
        w = self.w
        self.assertEqual(w.mode.currentText(), "Гибридный")
        self.assertTrue(w.opts["ssh"].isEnabled())
        w.opts["ssh"].setChecked(True)
        w.repair.setChecked(True)
        w.mode.setCurrentText("Только Bridge")
        w.review_options["send_facts"].setChecked(False)
        w.apply_profile()
        cfg = storage.load()
        self.assertFalse(cfg["ssh"])
        self.assertNotIn("auto", cfg)
        self.assertEqual(cfg["conclusion"], "bridge")
        self.assertFalse(cfg["send_facts"])
        storage.SET.unlink()
        self.assertTrue(storage.load()["repair"])

    def test_original_conclusion(self):
        row = dict(
            original="## 7. Итоговое заключение\nСрочно",
            answer="## 7. Итоговое заключение\nПроверить",
            time=time.time(),
            model="M",
            profile="P",
            total=5,
        )
        self.w.show_report(row)
        self.w.retry_diff()
        self.assertIn(
            "Исходное заключение ИИ до проверки\n\nСрочно", self.w.answer.toPlainText()
        )

    def test_versions(self):
        w = self.w
        w.profiles.setCurrentText("Системный администратор")
        self.assertEqual(w.outline.count(), 7)
        self.assertFalse(w.repair.isChecked())
        w.repair.setChecked(True)
        w.apply_profile()
        self.assertTrue(storage.load()["repair"])
        self.assertEqual(storage.load()["custom"], self.old["prompt"])
        r = dict(
            answer="A\nB",
            original="A",
            time=time.time(),
            model="M",
            profile="P",
            total=5,
        )
        w.show_report(r)
        w.retry_diff()
        self.assertIn("+B", w.answer.toPlainText())
        w.retry_diff()
        self.assertEqual(w.answer.toPlainText(), r["answer"])
        storage.save_rows([r], w.cfg)
        self.assertNotIn("original", storage.read_rows()[0])
        storage.save_rows([r], dict(w.cfg, reports=True))
        self.assertEqual(storage.read_rows()[0]["original"], "A")

    def test_recheck_local(self):
        from test_reports import SIX

        w = self.w
        w.profiles.setCurrentText("Системный администратор")
        w.apply_profile()
        row = dict(
            answer=SIX.replace("## ", ""),
            required=7,
            missing=list("1234567"),
            model="m",
            time=time.time(),
            profile="p",
            code=200,
            total=1,
        )
        w.rows.append(row)
        w.refresh()
        w.hist.selectRow(0)
        with patch.object(b, "query") as query:
            w.recheck()
            query.assert_not_called()
        self.assertIn("6/7", w.caption.text())
        self.assertIn("нет", w.outline.item(6).text())
        self.assertEqual(len(row["missing"]), 7)
        w.profiles.setCurrentText("Краткий анализ")
        self.assertNotIn("6/7", w.lastcheck.text())

    def test_current_release(self):
        w = self.w
        w.go(7)
        info = dict(
            version=app.updates.CURRENT, notes="### **Test**", sha="a" * 64, pre=True
        )
        w.update_result(("check", info, None))
        self.assertFalse(w.install_btn.isEnabled())
        self.assertIn("последняя", w.install_btn.text())
        self.assertEqual(w.notes.toPlainText().strip(), "Test")
        w.copy_hash.click()
        self.assertEqual(self.a.clipboard().text(), info["sha"])

    def test_update_retry(self):
        w = self.w
        info = dict(version="0.9.1", notes="Test", sha="b" * 64, pre=True)
        with patch.object(w, "tray") as tray:
            for _ in range(2):
                w.update_result(("check", info, None))
            tray.showMessage.assert_called_once()
        w.update_progress("download", 50, 100)
        self.assertIn("50%", w.install_btn.text())
        w.update_result(("install", None, "offline"))
        self.assertTrue(w.progress.isHidden())
        self.assertTrue(w.install_btn.isEnabled())
        self.assertIn("Повторить", w.install_btn.text())

    def test_updates(self):
        w = self.w
        w.go(7)
        w.update_result(
            ("check", dict(version="0.9.1", notes="Test", sha="f" * 64, pre=True), None)
        )
        self.assertTrue(w.install_btn.isEnabled())
        self.assertIn("0.9.1", w.available.text())
        w.channel.setCurrentIndex(0)
        self.assertFalse(w.install_btn.isEnabled())
        self.assertFalse(storage.load()["testing"])
        w.auto_check.setChecked(False)
        self.assertFalse(storage.load()["auto_check"])
        w.update_result(("check", None, "offline"))
        self.assertIn("offline", w.update_status.text())
        self.assertFalse(w.install_btn.isEnabled())
