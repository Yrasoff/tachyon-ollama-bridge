import json, time, unittest, threading
from unittest.mock import Mock, patch
import core as b, reports as r, storage

PROMPT = storage.PROFILES["Системный администратор"]
T = r.template(PROMPT)


def section(n):
    return f"## {n}. {T[str(n)]}\nДанные {n}"


SIX = "\n".join(section(n) for n in range(1, 7))


def response(content, reason="stop", **kw):
    return json.dumps(
        dict(choices=[dict(message=dict(content=content, **kw), finish_reason=reason)])
    ).encode()


class ReportTests(unittest.TestCase):
    def test_issue_cards_quote(self):
        snap = dict(recent_flight_failures=20)
        phrase = "Flight Recorder: это исторические данные."
        answer = "## 3. Предупреждения\n" + phrase + " Ещё одно предложение."
        issues = r.audit(snap, answer, b"{}")
        row = dict(snapshot=snap, answer=answer, issues=issues)
        result = r.evidence(row)
        self.assertIn("Проверить · § 3", result)
        self.assertIn("Фраза из отчёта | " + phrase, result)
        self.assertIn("recent_flight_failures = 20", result)
        self.assertNotIn("Ещё одно предложение", result)
        self.assertEqual(len(row["issues"]), 1)
        self.assertNotIn("Фраза из отчёта", r.evidence(dict(row, issues=[])))

    def test_issue_cards_without_reliable_quote(self):
        snap = dict(recent_flight_failures=20)
        phrase = "Flight Recorder: это исторические данные."
        issues = r.audit(snap, phrase, b"{}")
        for text in ("", phrase + " " + phrase, "Пароль: xyz. " + phrase,
                     "## 7. Итог\n" + phrase, "Другой текст."):
            result = r.evidence(dict(snapshot=snap, answer=text, issues=issues,
                                     origins={"7": "Bridge"}))
            self.assertIn("Нет однозначной цитаты", result)
            self.assertNotIn("xyz", result)
            self.assertNotIn(phrase, result)

    def test_issue_cards_markdown(self):
        self.assertEqual(r.card_cell("a|b <img>"), r"a\|b &lt;img&gt;")
        s = dict(core_fd_open=49, core_fd_limit=65535)
        text = "## 4. Ресурсы\nFD 51/65535."
        result = r.evidence(dict(snapshot=s, answer=text, issues=r.audit(s, text, b"{}")))
        self.assertIn("Справочно · § 4", result)
        self.assertIn("core_fd_open = 49", result)

    def test_outbound_summary_without_tag(self):
        values = dict(nodes=dict(sample=dict(telemetry=dict(dial_ok=75, dial_fail=0))),
                      recent_flight_failures=20)
        phrase = "Счётчики ошибок узлов (outbound_health) показывают нулевые значения для dial_fail и dial_ok"
        text = ("## 2. Проверки\n" + phrase + ", что свидетельствует об отсутствии активных сессий.\n"
                "## 3. Предупреждения\nСчётчик ошибок узлов (20) относится к общему количеству обработанных операций.")
        issues = r.audit(values, text, b"{}")
        self.assertEqual(len(issues), 3)
        self.assertTrue(any("sample dial_ok=75" in i and "§ 2" in i for i in issues))
        self.assertTrue(any("§ 3" in i and "recent_flight_failures=20" in i for i in issues))
        self.assertFalse(r.audit(values, phrase + " для большинства узлов.", b"{}"))
        self.assertFalse(r.audit(values, "Нулевые dial_ok/dial_fail не доказывают отсутствие активных сессий.", b"{}"))
        self.assertFalse(r.audit(values, "Счётчик ошибок узлов (20) не относится к общему числу операций.", b"{}"))

    def test_small_fd_difference(self):
        def group(n, limit):
            issue, = r.audit(dict(core_fd_open=n, core_fd_limit=limit), f"FD 51/{limit}", b"{}")
            return r.issue_group(issue)
        self.assertEqual(group(49, 65535), "Справочно")
        self.assertEqual(group(48, 65535), "Расхождения")
        self.assertEqual(group(49, 52), "Расхождения")

    def test_outbound_delta_percent(self):
        def sample(ok, fail):
            return dict(nodes=dict(selector=dict(telemetry=dict(dial_ok=ok, dial_fail=fail))))
        old = sample(10, 4)
        self.assertIn("За интервал 1 из 4 (25,00 %)", "\n".join(r.node_table(sample(13, 5), old, 60)))
        self.assertIn("Новых учтённых попыток нет", "\n".join(r.node_table(old, old, 60)))
        self.assertNotIn("За интервал", "\n".join(r.node_table(sample(3, 0), old, 60)))

    def test_fd_mismatch_context(self):
        snapshot = dict(core_fd_open=75, core_fd_limit=65535)
        issues = r.audit(snapshot, "## 4. Ресурсы\nFD 74/65535", b"{}")
        self.assertEqual(len(issues), 1)
        for token in ("§ 4", "74", "75 из 65535", "0,11 %", "+1"):
            self.assertIn(token, issues[0])
        self.assertFalse(r.audit(snapshot, "FD 75/65535", b"{}"))
        self.assertIn("-1", r.audit(snapshot, "FD 76/65535", b"{}")[0])

    def test_per_source_failure_shares(self):
        def sample(ok, fail):
            return dict(nodes=dict(selector=dict(telemetry=dict(dial_ok=ok, dial_fail=fail))))
        row = sample(1570, 43)
        single = "\n".join(r.node_table(row, {}, 0))
        self.assertIn("43 (2,67 %)", single)
        self.assertNotIn("Прирост предполагает", single)
        self.assertNotIn("0,00 %", "\n".join(r.node_table(sample(0, 0), {}, 0)))
        self.assertIn("1 (1,00 %) → 43 (2,67 %)", "\n".join(r.node_table(row, sample(99, 1), 60)))

    def test_active_history_count(self):
        def audit(text):
            return r.audit({"recent_flight_failures": 20}, text, b"{}")
        self.assertIn("§ 2", audit("## 2. Проверка\nСчётчики ошибок узлов показывают 20 активных ошибок.")[0])
        self.assertFalse(audit("Узлы: ошибок 20 в истории."))
        self.assertFalse(audit("Счётчики ошибок узлов не показывают 20 активных ошибок."))
        self.assertFalse(audit("Счётчики ошибок узлов показывают 2 активных ошибки."))

    def test_direct_evidence(self):
        pair = dict(dial_ok=17, dial_fail=2)
        def show(**sources):
            return "\n".join(r.node_table(dict(nodes=dict(direct=sources)), {}, 0))
        self.assertIn("2 из 19 (10,53 %)", show(telemetry=pair, findings=pair))
        self.assertIn("не определена", show(telemetry=dict(dial_ok=0, dial_fail=0)))
        self.assertIn("не рассчитана", show(telemetry=pair, findings=dict(dial_fail=3)))
        self.assertIn("не рассчитана", show(telemetry=dict(dial_ok=17), findings=dict(dial_fail=2)))
        self.assertIn("direct (dial_fail=2)", r.audit(dict(nodes=dict(direct=dict(telemetry=pair))), "dial_ok/dial_fail нулевые для всех тегов", b"{}")[0])

    def test_response_envelopes(self):
        obj = dict(
            root_cause="Причина не установлена.",
            confidence=0.95,
            analysis=SIX + "\nПамять RSS ~24 МБ.",
            remediation_plan=[],
            future={"field": "保留"},
        )
        valid = json.dumps(obj, ensure_ascii=False, indent=2)
        for content in (
            valid,
            "```json\n" + valid + "\n```",
            "\ufeff" + valid,
            json.dumps(valid, ensure_ascii=False),
            valid.replace("\\n", "\n"),
            valid.replace("\n", "\\\n"),
            valid.replace("~24", "\\~24"),
        ):
            envelope, text, kind = r.parse_model_report(content)
            self.assertIsNotNone(envelope, content)
            self.assertEqual(
                {k: v for k, v in obj.items() if k != "analysis"},
                {k: v for k, v in envelope.items() if k != "analysis"},
            )
            self.assertEqual(text.replace("\\~24", "~24"), obj["analysis"])
            self.assertIn(kind, ("json", "normalized_json"))
        self.assertEqual(
            r.parse_model_report("Обычный ответ"), (None, "Обычный ответ", "text")
        )
        for content in (
            valid[:-1],
            valid[:-1] + ', "analysis":"другой"}',
            valid.replace("0.95", "NaN"),
            valid.replace("0.95", "1e999"),
            valid.replace("~24", "\\q24"),
            '{"analysis":""}',
            '{"analysis":123}',
            '{"root_cause":"нет"}',
            valid + "\nс посторонним текстом",
        ):
            envelope, text, kind = r.parse_model_report(content)
            self.assertIsNone(envelope)
            self.assertEqual(kind, "invalid_json")
            self.assertEqual(text, content.strip())
            self.assertEqual(r.unwrap(content), (None, ""))

    def test_missing_closing_fence(self):
        obj = dict(root_cause="Нет", confidence=0.95, analysis=SIX, remediation_plan=[])
        body = json.dumps(obj, ensure_ascii=False, indent=2)
        for prefix in ("```json\n\n", "```JSON \r\n", "```\n"):
            raw = response(prefix + body)
            stats, text = b.decode(200, raw)
            self.assertEqual(stats["report_format"], "normalized_json")
            self.assertEqual(text, SIX)
            normalized = json.loads(r.normalize_model_response(raw))
            self.assertEqual(json.loads(normalized["choices"][0]["message"]["content"]), obj)
            for bad in (body[:-1], body + " хвост", body + body):
                self.assertEqual(r.parse_model_report(prefix + bad)[2], "invalid_json")

    def test_escaped_metric_is_audited(self):
        issues = r.audit(dict(core_rss_bytes=21 * 1048576), "RSS \\~99 МБ", b"{}")
        self.assertTrue(any("RSS" in v for v in issues))

    def test_compact_current_claims(self):
        values = dict(recent_flight_failures=9)
        answer = "Текущие неудачи Flight Recorder (9 записей) не классифицируются как критический отказ. Счётчики dial_ok/dial_fail равны нулю для большинства узлов, что является нормой при отсутствии активных соединений в момент отчёта."
        issues = r.audit(values, answer, b"{}")
        self.assertTrue(any(v.startswith("Flight Recorder") for v in issues))
        self.assertTrue(any(v.startswith("Счётчики outbound") for v in issues))
        self.assertFalse(
            r.audit(
                values,
                "Нулевые dial_ok/dial_fail не доказывают отсутствие активных соединений.",
                b"{}",
            )
        )

    def test_inline_sections_and_known_aliases(self):
        titles = dict(T, **{"1": "Состояние системы", "7": "Заключение"})
        text = "\n".join(f"**{n}. {title}:** Данные {n}" for n, title in titles.items())
        self.assertEqual(self.run_review(text)[1], text)
        self.assertEqual(r.quality(self.stats), "7/7")
        self.ask.assert_not_called()
        parts, _ = r.scan(text, T)
        self.assertEqual(parts[0][2], ["Данные 1"])
        self.assertEqual(parts[-1][2], ["Данные 7"])
        wrong = "1. Состояние системы: ОК\n2. Ресурсы: ОК\n3. DNS: ОК\n4. Firewall: ОК\n5. Узлы: ОК\n6. Исторические инциденты: ОК\n7. Аномалии: ОК\n8. Flight Recorder: ОК"
        check = r.inspect_report(T, wrong)
        self.assertEqual(len(check["missing"]), 6)
        self.assertNotEqual(r.quality(check), "7/7")
        self.assertTrue(r.structural(check))
        self.assertTrue(check["ambiguous_outline"])
        self.assertEqual(self.run_review(wrong)[1], wrong)
        self.ask.assert_not_called()

    def test_inline_missing_repair(self):
        text = "\n".join(
            f"{n}. {title} — Данные {n}" for n, title in T.items() if n != "7"
        )
        _, fixed = self.run_review(text)
        self.assertTrue(fixed.startswith(text))
        self.assertIn("6/7 → 7/7", r.quality(self.stats))

    def test_reports_from_real_trial(self):
        values = dict(
            healthy=True,
            dns_healthy=True,
            wan_healthy=True,
            core_running=True,
            recent_flight_failures=20,
            nodes={
                "direct": {"telemetry": dict(dial_ok=17, dial_fail=2)},
                "idle": {"telemetry": dict(dial_ok=0, dial_fail=0)},
            },
        )

        def issues(text):
            return r.audit(values, text, b"{}")

        # A global zero with an explicit, correct exception is not a direct=0 assertion.
        for text in (
            "dial_fail=0 для всех тегов (кроме direct с 2 историческими отказами).",
            "Все узлы: dial_fail=0, кроме direct: dial_fail=2.",
        ):
            self.assertFalse(
                any("всех узлов" in v or "Сверьте direct" in v for v in issues(text))
            )
        for text in (
            "Узлы (outbounds): текущие dial_fail=0 для всех тегов.",
            "Счётчики ошибок (dial_fail) равны нулю для всех тегов.",
        ):
            self.assertTrue(
                any("всех узлов" in v and "direct" in v for v in issues(text))
            )
        self.assertTrue(
            any(
                "Активность узлов" in v
                for v in issues("Из 60 активных узлов все функционируют корректно.")
            )
        )
        self.assertTrue(
            any(
                "Доля отказов" in v
                for v in issues("direct показывает 2 отказа из 17 успешных.")
            )
        )
        self.assertFalse(
            any(
                "всех узлов" in v
                for v in issues("Для всех узлов: dial_fail=2, dial_ok=0.")
            )
        )
        self.assertTrue(
            any(
                "Нет данных" in v
                for v in r.audit({}, "dial_fail=0 для всех тегов.", b"{}")
            )
        )
        text = (
            "Гипотеза о нестабильности окружения с BusyBox имеет высокую уверенность (92%) на основе истории инцидентов. "
            "Если будут зафиксированы повторные перезаписи, следует рассмотреть замену BusyBox на стабильную версию. "
            "Flight Recorder: последние неудавшиеся сессии (20 записей) не содержат активных ошибок."
        )
        found = issues(text)
        for keyword in (
            "Численная уверенность",
            "История инцидентов",
            "Системные пакеты",
            "Flight Recorder",
        ):
            self.assertTrue(any(keyword in v for v in found), (keyword, found))
        self.assertTrue(
            any("Численная уверенность" in v for v in issues("Уверенность 92.5%."))
        )
        self.assertFalse(
            issues(
                "BusyBox ранее был заменён. Не следует заменять BusyBox. По текущему снимку причина не установлена. Нагрузка GPU 92%."
            )
        )
        self.assertTrue(
            any(
                "Системные пакеты" in v
                for v in issues("Выполните ln -sf /usr/libexec/ip-full /sbin/ip.")
            )
        )
        self.assertTrue(
            any("Системные пакеты" in v for v in issues("Удалите пакет busybox."))
        )

    def test_context_modes_and_raw_evidence(self):
        inactive = [
            dict(
                tag=f"idle-{i:02}", kind="proxy", dial_ok=0, dial_fail=0, selected=False
            )
            for i in range(50)
        ]
        preserved = [
            dict(
                tag="direct", dial_ok=0, dial_fail=2, last_err_class="connect_timeout"
            ),
            dict(tag="failed", dial_ok=0, dial_fail=1),
            dict(tag="wireguard", dial_ok=0, dial_fail=0, wg_up=False),
            dict(tag="new-schema", dial_ok=0, dial_fail=0, extra_metric=7),
            dict(inactive[0]),
        ]
        root = dict(
            healthy=True,
            telemetry=dict(
                outbound_health=inactive + preserved,
                dns_healthy=True,
                future_metric=123,
            ),
            findings=[dict(id="idle-01", severity="warn")],
            rag_hits=[dict(text=str(i) * 200) for i in range(5)],
            recent_incidents=[dict(id=i, detail=str(i) * 100) for i in range(5)],
        )
        original = (
            "Запрос: Проверь idle-02 и direct.\n"
            + r.MARKER
            + "\n"
            + json.dumps(root, indent=2)
        )

        def run(mode, content=original):
            data = dict(messages=[dict(role="user", content=content)])
            summary = r.optimize_context(data, mode, b.KNOWN)
            return data["messages"][0]["content"], summary

        self.assertEqual(run("full")[0], original)
        result, stats = run("balanced")
        self.assertLess(len(result), len(original))
        self.assertEqual(stats["grouped_idle"], 47)
        cleaned = json.loads(result.split(r.MARKER)[1])
        tel = cleaned["telemetry"]
        all_rows = tel["outbound_health"] + [
            dict(g["shared_fields"], tag=t)
            for g in tel["bridge_idle_groups"]
            for t in g["tags"]
        ]
        key = lambda v: json.dumps(v, sort_keys=True)
        self.assertEqual(
            sorted(all_rows, key=key),
            sorted(root["telemetry"]["outbound_health"], key=key),
        )
        self.assertEqual(cleaned["findings"], root["findings"])
        self.assertEqual(tel["future_metric"], 123)
        self.assertEqual(cleaned["rag_hits"], root["rag_hits"])
        compact, stats = run("compact")
        self.assertLess(len(compact), len(result))
        self.assertEqual((stats["rag_omitted"], stats["incidents_omitted"]), (3, 3))
        self.assertEqual(
            json.loads(compact.split(r.MARKER)[1])["recent_incidents"],
            root["recent_incidents"][:2],
        )
        _, stats = run(
            "compact",
            original.replace(
                "Проверь idle-02 и direct.", "Проверь историю инцидентов и базу знаний"
            ),
        )
        self.assertEqual((stats["rag_omitted"], stats["incidents_omitted"]), (0, 0))

    def test_context_preserves_unknown_and_tool_payload(self):
        root = dict(telemetry=dict(dns_healthy=True))
        tool = dict(
            entries=[dict(host="api.telegram.org", error="connect_timeout")], count=1
        )
        data = dict(
            messages=[
                dict(
                    role="user",
                    content="Запрос: direct\n"
                    + r.MARKER
                    + "\n"
                    + json.dumps(root, indent=4),
                ),
                dict(
                    role="assistant",
                    tool_calls=[
                        dict(id="x", function=dict(name="get_flight_failures")),
                        dict(id="bad", function=dict(name=[])),
                    ],
                ),
                dict(role="tool", tool_call_id="x", content=json.dumps(tool, indent=4)),
                dict(role="tool", tool_call_id="unknown", content='  {\n "x": 1 }'),
            ]
        )
        unknown = data["messages"][-1]["content"]
        r.optimize_context(data, "compact", b.KNOWN)
        self.assertEqual(json.loads(data["messages"][2]["content"]), tool)
        self.assertEqual(data["messages"][-1]["content"], unknown)
        for text in ('{"telemetry":{},"telemetry":{}}', '{"telemetry":{"x":NaN}}'):
            raw = "Запрос: direct\n" + r.MARKER + text
            data = dict(messages=[dict(role="user", content=raw)])
            r.optimize_context(data, "compact", b.KNOWN)
            self.assertEqual(data["messages"][0]["content"], raw)

    def test_dns_sources_and_desync_guard(self):
        root = dict(
            healthy=True,
            telemetry=dict(dns_upstream_errors=76),
            findings=[dict(subsystem="dns", evidence=dict(dns_upstream_errors=12))],
        )
        messages = [dict(role="user", content=r.MARKER + json.dumps(root))]
        s = r.snapshot(messages)
        self.assertEqual(s["dns_sources"], {"telemetry": [76], "findings": [12]})
        self.assertNotIn("dns_upstream_errors", s)
        report = r.evidence(dict(snapshot=s, observed=100, issues=[]))
        self.assertIn("раздельные источники", report)
        self.assertIn("значения не складываются", report)
        self.assertTrue(
            any(
                "Desync" in v
                for v in r.audit(
                    s, "Выявлена критическая десинхронизация desync.", b"{}"
                )
            )
        )
        self.assertFalse(
            any(
                "Desync" in v
                for v in r.audit(
                    s, "Критическая десинхронизация не подтверждена.", b"{}"
                )
            )
        )

    def setUp(self):
        self.cfg = dict(
            b.DEFAULT,
            assist=True,
            prompt=PROMPT,
            repair=True,
            conclusion="ai",
            sources=False,
        )
        self.ask = Mock(return_value=(200, response(section(7))))
        self.stats = {}

    def run_review(self, text=SIX, age=0):
        raw = response(text)
        self.original = raw
        return r.review(
            self.cfg,
            raw,
            b.decode(200, raw)[1],
            self.cfg,
            self.stats,
            time.monotonic() - age,
            self.ask,
        )

    def test_check_only(self):
        self.cfg["repair"] = False
        self.assertEqual(self.run_review()[1], SIX)
        self.assertEqual(r.quality(self.stats), "6/7 · нет № 7")
        self.ask.assert_not_called()

    def test_json(self):
        raw, fixed = self.run_review(
            json.dumps(dict(analysis=SIX, actions=[], score=1))
        )
        obj = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
        self.assertEqual(obj, dict(analysis=fixed, actions=[], score=1))
        self.assertEqual(self.stats["original"], SIX)
        self.assertIn("6/7 → 7/7", r.quality(self.stats))
        self.ask.assert_called_once()
        self.assertNotIn("tools", self.ask.call_args.args[0])

    def test_normal(self):
        self.run_review(SIX + "\n" + section(7))
        self.ask.assert_not_called()

    def test_middle(self):
        self.ask.return_value = (200, response(section(2)))
        _, out = self.run_review((SIX + "\n" + section(7)).replace(section(2), ""))
        self.assertEqual(list(r.template(out)), list(T))

    def test_empty(self):
        _, out = self.run_review(SIX + "\n## 7. Итоговое заключение")
        self.assertEqual(out.count("## 7."), 1)
        self.assertIn("Данные 7", out)

    def test_disabled(self):
        self.cfg["check_sections"] = False
        self.run_review()
        self.assertFalse(self.stats)
        self.ask.assert_not_called()

    def test_fallback(self):
        for result in [
            (200, response(section(1))),
            (200, response(section(7), "length")),
            (500, b""),
            (200, b"{"),
            (200, response(section(7), tool_calls=[{}])),
        ]:
            self.ask.return_value = result
            self.assertEqual(self.run_review(), (self.original, SIX))
        self.ask.side_effect = TimeoutError
        self.assertEqual(self.run_review(), (self.original, SIX))

    def test_budget(self):
        self.run_review(age=160)
        self.ask.assert_not_called()

    def test_template(self):
        self.assertEqual(len(T), 7)
        self.assertFalse(r.template("1. Правило\n2. Правило"))
        self.assertFalse(r.template("## 1. A\n## 1. B"))
        self.assertFalse(r.missing({"1": "Заголовок"}, "\\## 1\\. ЗАГОЛОВОК\nДа"))

    def test_http(self):
        events = []
        logs = []
        with b.ThreadingHTTPServer((b.HOST, 0), b.Handler) as s:
            port_patch = patch.object(b, "PORT", s.server_port)
            port_patch.start()
            self.addCleanup(port_patch.stop)
            s.cfg = dict(self.cfg, temperature=0.15, output_limit=1536)
            s.event = lambda *a: events.append(a)
            s.log = lambda text, *a: logs.append(text)
            threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True).start()
            query = b.query
            try:
                with patch.object(
                    b,
                    "query",
                    side_effect=[(200, response(SIX)), (200, response(section(7)))],
                ) as q:
                    code, raw = query(
                        b.CHAT,
                        dict(
                            model=s.cfg["model"],
                            messages=[dict(role="user", content="hello")],
                        ),
                        port=s.server_port,
                    )
                    self.assertEqual(code, 200)
                    self.assertIn(section(7), b.decode(code, raw)[1])
                    self.assertEqual(q.call_count, 2)
                    req = q.call_args_list[0].args[1]
                    self.assertEqual(
                        (req["temperature"], req["max_tokens"]), (0.15, 1536)
                    )
                    self.assertNotIn("Данные", str(logs))
                    self.assertIn("T=0.15 | лимит=1536", logs[0])
                    self.assertIn("6/7 → 7/7", logs[0])
            finally:
                s.shutdown()

    def test_formats(self):
        for style in (
            "**{n}. {t}**",
            "{n}. {t}",
            "### {n}) **{t}:**",
            "## **{n}. {t}**:",
            "{n}) {t}：",
        ):
            text = "\n".join(style.format(n=n, t=t) + "\nОтвет" for n, t in T.items())
            self.run_review(text)
            self.assertEqual(r.quality(self.stats), "7/7")
        self.ask.assert_not_called()

    def test_list_items(self):
        ans = SIX + "\n1. Проверить DNS\n2. Проверить память\n7. Другой пункт"
        self.assertEqual(r.quality(r.inspect_report(T, ans)), "6/7 · нет № 7")

    def test_unrecognized(self):
        self.run_review("Данных мало.\n1. Проверить журнал")
        self.assertIn("не распознаны", r.quality(self.stats))
        self.ask.assert_not_called()

    def test_order_and_duplicates(self):
        self.run_review(section(2) + "\n" + section(1) + "\n" + section(1))
        self.assertTrue(self.stats["unordered"])
        self.assertEqual(self.stats["duplicates"], ["1"])
        self.ask.assert_not_called()

    def test_renamed(self):
        self.run_review(SIX + "\n## 7. Другой заголовок\nТекст")
        self.assertEqual(self.stats["wrong"], ["7"])
        self.assertFalse(self.stats["absent"])
        self.ask.assert_not_called()

    def test_fenced(self):
        fence = chr(96) * 3
        self.assertEqual(
            r.missing(T, SIX + "\n" + fence + "\n" + section(7) + "\n" + fence), ["7"]
        )

    def test_plain_repair(self):
        _, out = self.run_review(SIX.replace("## ", ""))
        self.assertIn(section(7), out)
        self.assertIn("6/7 → 7/7", r.quality(self.stats))


class Telemetry(unittest.TestCase):
    def setUp(self):
        self.values = dict(
            healthy=True, wan_healthy=True, dns_healthy=True, core_running=True
        )
        self.messages = [
            dict(
                role="user",
                content="Запрос: анализ\n\n"
                + r.MARKER
                + "\n"
                + json.dumps(
                    dict(
                        healthy=True,
                        telemetry=dict(
                            dns_healthy=True, dns_probe_ms=8, secret="secret"
                        ),
                        recent_incidents=[dict(dns_probe_ms=125)],
                    )
                ),
            )
        ]

    def test_strict_scope(self):
        self.assertEqual(
            r.snapshot(self.messages),
            dict(healthy=True, dns_healthy=True, dns_probe_ms=8),
        )
        self.assertFalse(
            r.snapshot(self.messages + [dict(role="user", content="dns_healthy=false")])
        )
        self.assertFalse(
            r.snapshot(
                [
                    dict(
                        role="user",
                        content='{"telemetry":{"dns_probe_ms":true,"wan_healthy":"false"}}',
                    )
                ]
            )
        )

    def test_health(self):
        tool = dict(
            role="tool",
            tool_call_id="x",
            content=json.dumps(
                dict(dns=dict(servers=[dict(errors_total=13), dict(errors_total=63)]))
            ),
        )
        self.assertNotIn("dns_upstream_errors", r.snapshot(self.messages + [tool]))
        assistant = dict(
            role="assistant",
            tool_calls=[dict(id="x", function=dict(name="get_core_health"))],
        )
        self.assertEqual(
            r.snapshot(self.messages + [assistant, tool])["dns_upstream_errors"], 76
        )

    def test_plan(self):
        raw = response(
            json.dumps(
                dict(
                    analysis="OK",
                    remediation_plan=[
                        dict(fix_id="switch_to_doh"),
                        dict(fix_id="clear_dns_cache"),
                    ],
                )
            )
        )
        self.assertEqual(len(r.audit(self.values, "OK", raw)), 2)

    def test_contradictions(self):
        self.assertEqual(
            len(
                r.audit(
                    dict(self.values, dns_probe_ms=9),
                    "dns_healthy=false, dns_probe_ms=71. Требуется вмешательство администратора.",
                    b"{}",
                )
            ),
            3,
        )
        self.assertTrue(
            r.audit(
                self.values, "DNS-апстримы — 76 ошибок за последние 10 минут", b"{}"
            )
        )
        self.assertTrue(r.audit(self.values, "Измените маршруты", b"{}"))

    def test_negative(self):
        self.assertFalse(
            r.audit(
                self.values,
                "Вмешательство администратора не требуется. Нестабильность DNS не подтверждена. Не рекомендуется переключаться на DoH.",
                b"{}",
            )
        )

    def test_reset(self):
        old = dict(observed=2, snapshot=dict(dns_upstream_errors=76, wan_probe_ms=25))
        new = dict(observed=102, snapshot=dict(dns_upstream_errors=2, wan_probe_ms=8))
        text = r.evidence(new, old)
        self.assertIn("Возможен сброс", text)
        self.assertIn("-17", text)
        self.assertIn("1 мин 40 с", text)
        self.assertNotIn("-74", text)

    def test_privacy(self):
        with patch.object(storage, "atomic") as save:
            storage.save_rows(
                [
                    dict(
                        snapshot=self.values,
                        observed=10,
                        scope="x",
                        issues=["x"],
                        answer="test",
                    )
                ],
                dict(history=True, reports=True),
            )
            self.assertEqual(save.call_args.args[1], [dict(answer="test")])


class HybridTests(unittest.TestCase):
    def setUp(self):
        self.v = {k: True for k in r.CHECKS}
        self.cfg = dict(b.DEFAULT, assist=True, prompt=PROMPT, repair=True)
        self.ask = Mock(return_value=(200, response(section(7))))
        self.base = SIX.replace(
            "Данные 6", "Изменения конфигурации не требуются. Ошибки исторические."
        )
        self.alarm = "## 7. Итоговое заключение\nТребуется вмешательство администратора. Таймауты указывают на системную проблему."
        self.stats = {}

    def generate(self, answer=None):
        answer = answer or self.base
        raw = response(
            json.dumps(dict(analysis=answer, remediation_plan=[], confidence=0.25))
        )
        encoded, text = r.review(
            self.cfg,
            raw,
            answer,
            self.cfg,
            self.stats,
            time.monotonic(),
            self.ask,
            self.v,
        )
        obj = json.loads(json.loads(encoded)["choices"][0]["message"]["content"])
        self.assertEqual(obj, dict(analysis=text, remediation_plan=[], confidence=0.25))
        return text

    def test_missing(self):
        self.assertIn("Источник · Bridge", self.generate())
        self.ask.assert_not_called()
        self.assertEqual(self.stats["origins"], {"7": "Bridge"})
        self.assertEqual(self.stats["original"], self.base)

    def test_inconsistent(self):
        original = self.base + "\n" + self.alarm
        fixed = self.generate(original)
        self.assertNotIn("Требуется вмешательство", fixed)
        self.assertEqual(self.stats["original"], original)
        self.assertIn("guard", self.stats)

    def test_preserve(self):
        original = (
            self.base
            + "\n## 7. Итоговое заключение\nКритических отказов нет. Вмешательство администратора не требуется."
        )
        self.assertEqual(self.generate(original), original)
        self.assertNotIn("original", self.stats)

    def test_off(self):
        self.cfg["conclusion"] = "off"
        self.assertEqual(self.generate(), self.base)
        self.ask.assert_not_called()

    def test_ai_veto(self):
        self.cfg["conclusion"] = "ai"
        self.ask.return_value = (200, response(self.alarm))
        self.assertEqual(self.generate(), self.base)
        req = self.ask.call_args.args[0]
        self.assertIn(PROMPT, req["messages"][0]["content"])
        self.assertEqual(json.loads(req["messages"][1]["content"])["telemetry"], self.v)
        self.assertIn("отклонён", self.stats["retry"])

    def test_new_cause(self):
        self.cfg["conclusion"] = "ai"
        self.ask.return_value = (
            200,
            response(section(7) + "\nПричина — блокировка UDP провайдером."),
        )
        self.assertEqual(self.generate(), self.base)
        self.assertIn("гипотеза", self.stats["guard"])

    def test_mixed(self):
        self.cfg.update(send_facts=False)
        self.ask.return_value = (200, response(section(2)))
        fixed = self.generate(self.base.replace(section(2), ""))
        self.assertFalse(r.missing(T, fixed))
        self.assertEqual(self.stats["origins"], {"2": "ИИ", "7": "Bridge"})
        self.assertEqual(
            json.loads(self.ask.call_args.args[0]["messages"][1]["content"])[
                "telemetry"
            ],
            {},
        )

    def test_failed(self):
        self.v["wan_healthy"] = False
        self.cfg["conclusion"] = "bridge"
        self.assertIn("WAN", self.generate(self.base + "\n" + section(7)))

    def test_partial(self):
        self.v = {}
        self.assertIn("недостаточно", self.generate())

    def test_rss_fd(self):
        v = dict(
            core_fd_open=46,
            core_fd_limit=65535,
            core_rss_bytes=21848064,
            dns_probe_ms=12,
            wan_probe_ms=21,
            fakeip_v4_used=234,
            fakeip_v4_cap=32768,
        )
        self.assertEqual(
            len(
                r.audit(
                    v,
                    "FD 50/65535, RSS ~21 МБ, DNS: 12 мс, WAN: 21 ms, FakeIP: 234/32768",
                    b"{}",
                )
            ),
            1,
        )
        self.assertEqual(
            len(
                r.audit(
                    v,
                    "FD: 46/65535, RSS 99 МиБ, DNS: 18 мс, WAN: 25 ms, FakeIP: 244/32768",
                    b"{}",
                )
            ),
            4,
        )

    def test_last_known(self):
        old = dict(snapshot=dict(dns_upstream_errors=84), observed=100, scope="s")
        new = dict(snapshot=self.v, observed=618, scope="s")
        output = r.evidence(new, old)
        self.assertIn("8 мин 38 с", output)
        self.assertIn("Последнее известное значение — 84", output)
        self.assertNotIn("Прирост ошибок", output)
        self.assertNotIn("84", r.evidence(new, None, [dict(old, scope="x")]))
        new["snapshot"]["dns_upstream_errors"] = 86
        self.assertIn("Прирост ошибок DNS за интервал +2", r.evidence(new, old))


class Audit62(unittest.TestCase):
    def test_history(self):
        text = "## 3. Предупреждения\nИстория инцидентов содержит записи о прошлых сбросах DNS-кэша (flush_core_dns, clear_dns_cache), но текущее состояние системы стабильно.\n## 4. Состояние компонентов\nFD 49/65535"
        issues = r.audit(dict(core_fd_open=47), text, b"{}")
        self.assertEqual(len(issues), 1)
        self.assertIn("49 · § 4", issues[0])

    def test_multiple(self):
        text = "## 1. Обзор\nFD 50/65535, WAN 19 мс, DNS 7 мс, FakeIP 243/32768, RSS 20 МиБ\n## 4. Ресурсы\nFD 53/65535, WAN 40 мс, DNS 9 мс, FakeIP 240/32768, RSS 40 МиБ"
        issues = r.audit(dict(core_fd_open=50, core_rss_bytes=20971520), text, b"{}")
        self.assertEqual(len(issues), 5)
        self.assertTrue(all("§ 4" in i for i in issues))
        self.assertEqual(
            len(r.audit({}, "core_fd_open=50. FD 53/65535. FD 53/65535", b"{}")), 1
        )

    def test_mixed(self):
        for line in [
            "Ранее выполнен clear_dns_cache, но сейчас рекомендуется flush_core_dns",
            "Не требуется переключение на DoH. Очистите DNS-кэш",
            "История очистки DNS-кэша. Рекомендуется очистить кэш. Очистите кэш",
        ]:
            self.assertEqual(len(r.audit({}, line, b"{}")), 1)
        self.assertFalse(
            r.audit(
                {},
                "Не следует выполнять clear_dns_cache. Ранее выполнен flush_core_dns.",
                b"{}",
            )
        )

    def test_confidence(self):
        self.assertTrue(
            r.audit(
                {},
                "Высокая уверенность: " + "таймауты " * 20 + "связаны с провайдером",
                b"{}",
            )
        )
        self.assertFalse(
            r.audit(
                {},
                "Высокая уверенность в работе ядра. Сбой у провайдера не подтвержден.",
                b"{}",
            )
        )


class Bridge63(unittest.TestCase):
    def snap(self, fail, other=None, tag="direct"):
        node = dict(
            tag=tag, dial_ok=0, dial_fail=fail, last_err_class="connect_timeout"
        )
        root = dict(telemetry=dict(outbound_health=[node], core_fd_open=56))
        if other is not None:
            root["findings"] = [
                dict(
                    subsystem="outbounds",
                    evidence=dict(
                        tag=tag, dial_ok=0, dial_fail=other, err_class="connect_timeout"
                    ),
                )
            ]
        return r.snapshot([dict(role="user", content=r.MARKER + json.dumps(root))])

    def test_comparison(self):
        old = dict(snapshot=self.snap(1903), observed=0)
        new = dict(snapshot=self.snap(2249, 2249), observed=2729)
        result = r.evidence(new, old)
        self.assertIn("+346 (7,61 в минуту)", result)
        self.assertIn("connect_timeout", result)
        self.assertIn(
            "возможен сброс",
            " ".join(r.node_table(old["snapshot"], new["snapshot"], 1)),
        )

    def test_conflict(self):
        v = self.snap(2249, 2220)
        self.assertIn("источники", r.audit(v, "", b"{}")[0])
        self.assertNotIn("+346", " ".join(r.node_table(v, self.snap(1903), 2729)))
        self.assertNotIn("nodes", self.snap(2, tag="x|bad"))
        self.assertNotIn("dial_fail", self.snap(True)["nodes"]["direct"]["telemetry"])
        self.assertFalse(
            r.audit(self.snap(2249), "direct: dial_fail=2249, dial_ok=0", b"{}")
        )
        self.assertIn(
            "Сверьте", r.audit(self.snap(2249), "direct: dial_fail=1903", b"{}")[0]
        )
        self.assertIn("Нет данных", r.audit({}, "direct: dial_fail=2249", b"{}")[0])

    def test_review(self):
        answer = (
            "## 5. Причины\nВысокая уверенность в том, что проблема локализована в пуле узла «direct».\n"
            "или遭遇了 блокировку\n1. **reset_outbound_pool:direct**"
        )
        msgs = r.audit(self.snap(2249), answer, b"{}")
        self.assertEqual(len(msgs), 3)
        self.assertFalse(r.audit({}, "Не выполняйте reset_outbound_pool:direct", b"{}"))
        self.assertFalse(r.audit({}, "Ранее выполнен сброс пула", b"{}"))

    def test_fd_sources(self):
        msg = dict(
            role="user",
            content=r.MARKER + json.dumps(dict(telemetry=dict(core_fd_open=56))),
        )
        call = dict(
            role="assistant",
            tool_calls=[dict(id="a", function=dict(name="get_core_health"))],
        )
        tool = dict(role="tool", tool_call_id="a", content='{"fds":{"open":58}}')
        v = r.snapshot([msg, call, tool])
        self.assertFalse(r.audit(v, "FD 56/65535 и FD 58/65535", b"{}"))
        self.assertTrue(r.audit(v, "FD 56/65535 и FD 59/65535", b"{}"))
        self.assertNotIn("fd_sources", r.snapshot([msg, tool]))

    def test_text_only(self):
        old = dict(
            snapshot=dict(healthy=True),
            observed=0,
            answer="Узел direct: dial_fail=1903",
        )
        new = dict(
            snapshot=dict(healthy=True),
            observed=2729,
            answer="узел «direct» показывает dial_fail=2249",
        )
        output = r.evidence(new, old)
        self.assertIn("Только текст ИИ · direct dial_fail · 1903 → 2249", output)
        self.assertNotIn("7,61", output)


class Bridge64(unittest.TestCase):
    def trace(
        self,
        obj,
        question="Вызови get_flight_failures outbound: direct",
        args='{"outbound":"direct"}',
        cid="x",
    ):
        name = "get_flight_failures"
        user = dict(
            role="user",
            content="Запрос: " + question + "\n" + r.MARKER + '{"telemetry":{}}',
        )
        call = dict(
            role="assistant",
            tool_calls=[dict(id="x", function=dict(name=name, arguments=args))],
        )
        tool = dict(role="tool", tool_call_id=cid, content=json.dumps(obj))
        return r.tool_trace(
            dict(messages=[user, call, tool], tools=[dict(function=dict(name=name))]),
            b.KNOWN,
        )

    def test_control(self):
        for obj in [dict(error="SECRET", entries=[]), {}, dict(entries=None)]:
            trace = self.trace(obj)
            self.assertTrue(list(r.tool_issues(trace)))
            self.assertNotIn("SECRET", str(trace))
        self.assertTrue(list(r.tool_issues(self.trace(dict(entries=[]), args="{}"))))
        self.assertTrue(list(r.tool_issues(self.trace(dict(entries=[]), cid="no"))))
        self.assertFalse(list(r.tool_issues(self.trace(dict(entries=[])))))
        self.assertFalse(self.trace({}, "Не вызывай get_flight_failures")["wanted"])

    def test_node_distribution(self):
        entries = ([dict(outbound="node-A", error_kind="timeout")] * 18
                   + [dict(outbound_tag="node-A", err_class="reset")] * 2
                   + [dict(outbound="node-B", err_class="other")] * 9)
        trace = self.trace(dict(entries=entries), "Вызови get_flight_failures limit: 30.", {"limit": 30})
        md = r.evidence(dict(snapshot=dict(tool_trace=trace)))
        self.assertIn("| node-A | 20 из 29 | 69,0 % | timeout × 18, reset × 2 |", md)
        self.assertIn("| node-B | 9 из 29 | 31,0 % |", md)
        phrase = "Основная масса проблем (20 из 29) сосредоточена на узле node-A."
        self.assertFalse(list(r.flight_issues(trace, phrase)))
        for text in (phrase.replace("20", "21"), "Узел `node-A` — 20 из 30."):
            issues = list(r.flight_issues(trace, text))
            self.assertEqual(len(issues), 1)
            self.assertIn("в выборке 20 из 29", issues[0])

    def test_distribution_unknown_tag(self):
        entries = [dict(outbound="direct"), dict(error_kind="timeout")]
        trace = self.trace(dict(entries=entries))
        md = r.evidence(dict(snapshot=dict(tool_trace=trace)))
        self.assertIn("| Узел не определён | 1 из 2 | 50,0 % | timeout × 1 |", md)
        self.assertIn("| direct | 1 из 2 | 50,0 % | без класса × 1 |", md)
        self.assertFalse(list(r.flight_issues(trace, "Узел direct — 2 из 2")))

    def test_distribution_bounds(self):
        self.assertFalse(r.flight_distribution([]))
        trace = self.trace(dict(entries=[dict(outbound="direct")] * 31))
        md = r.evidence(dict(snapshot=dict(tool_trace=trace)))
        self.assertIn("Получено записей: 31. Показано: 30.", md)
        self.assertIn("| direct | 30 из 30 |", md)
        issues = list(r.flight_issues(trace, "Узел direct — 31 из 31"))
        self.assertEqual(len(issues), 1)
        self.assertIn("часть записей", issues[0])

    def test_event_attribution(self):
        entries = [
            dict(host="Api.Example.org", outbound_tag="direct", error_kind="timeout", ts=1700000000000),
            dict(domain="other.example", outbound="sel-Test", err_class="dns_error", timestamp="2023-11-15T02:13:20+04:00"),
            dict(host="192.0.2.1", outbound="direct", outbound_tag="sel-Test", time="now"),
        ]
        trace = self.trace(dict(entries=entries), args=dict(outbound="direct"))
        report = r.evidence(dict(snapshot=dict(tool_trace=trace)))
        self.assertIn("| direct | api.example.org | timeout | 2023-11-14 22:13:20 |", report)
        self.assertIn("| sel-Test | other.example", report)
        self.assertEqual(report.count("2023-11-14 22:13:20"), 2)
        self.assertIn("| — | 192.0.2.1 | — | — |", report)
        self.assertTrue(any("фильтра" in x for x in r.flight_issues(trace, "")))
        self.assertIn("в 2 из 3", report)

    def test_empty_vs_counter(self):
        s = dict(recent_flight_failures=17)
        self.assertIn("только число записей", r.evidence(dict(snapshot=s)))
        s["tool_trace"] = self.trace(dict(entries=[], total_in_ring=256))
        report = r.evidence(dict(snapshot=s))
        self.assertIn("Выборка пуста", report)
        self.assertNotIn("только число записей", report)
        self.assertNotIn("256", report)

    def test_partial_sample(self):
        trace = self.trace(dict(entries=[None] + [dict(host="test.example")]*30))
        self.assertIn("Показано: 29", r.evidence(dict(snapshot=dict(tool_trace=trace))))
        self.assertTrue(any("часть" in x for x in r.flight_issues(trace, "")))
        for host in ("https://user:pw@example.org", "connect_timeout", "bad|host", "bad.example/path"):
            self.assertIsNone(r.flight_host(host))
        self.assertEqual(r.flight_host("2001:db8::1"), "2001:db8::1")
        self.assertIsNone(r.flight_time("2026-12-28T15:00:00"))
        self.assertEqual(r.flight_host("Host.Example:443"), "host.example:443")
        self.assertEqual(r.flight_host("[2001:db8::1]:80"), "[2001:db8::1]:80")
        self.assertIsNone(r.flight_host("host.example:99999"))

    def test_domains(self):
        e = dict(host="api.telegram.org", error_kind="connect_timeout", token="SECRET")
        trace = self.trace(dict(entries=[e, e, dict(host="https://secret/path")]))
        result = r.evidence(dict(snapshot=dict(tool_trace=trace)))
        self.assertIn("Фильтр outbound · direct", result)
        self.assertEqual(result.count("| — | api.telegram.org |"), 2)
        self.assertNotIn("| direct | api.telegram.org |", result)
        self.assertIn("узел не указан · api.telegram.org · connect_timeout · 2", trace["flights"])
        self.assertNotIn("secret", result.lower())

    def test_scope(self):
        q = "Запрос: Обязательно вызови инструмент get_flight_failures. Дополнительно вызови get_anomalies и get_core_health, если они доступны."
        m = dict(role="user", content=q + r.MARKER + "вызови get_recent_logs")
        trace = r.tool_trace(
            dict(messages=[m], tools=[dict(function=dict(name="get_core_health"))]),
            b.KNOWN,
        )
        self.assertEqual(len(trace["wanted"]), 3)
        self.assertEqual(trace["results"]["get_core_health"], "нет вызова")
        self.assertEqual(len(list(r.tool_issues(trace))), 3)

    def test_split(self):
        msg = "Все 59 узлов показывают dial_fail=0, dial_ok=0. Один узел direct имеет dial_fail=2."
        s = {"nodes": {"direct": {"telemetry": {"dial_fail": 2, "dial_ok": 0}}}}
        issues = r.audit(s, msg, b"{}")
        self.assertFalse(any("Сверьте direct" in v for v in issues))
        self.assertEqual(r.direct_claims(dict(answer=msg)), dict(dial_fail=2))
        self.assertTrue(any("всех узлов" in v for v in issues))

    def test_reset(self):
        def snap(a, b, c):
            return dict(
                nodes={
                    name: dict(telemetry=dict(dial_ok=value, dial_fail=0))
                    for name, value in zip("abcd", (a, b, c, 0))
                }
            )

        a, b2 = snap(72, 503, 1), snap(2, 0, 10)
        out = " ".join(r.node_table(b2, a, 610))
        self.assertIn("общий сброс", out)
        self.assertNotIn("в минуту", out)
        self.assertNotIn("d · telemetry", out)
        self.assertIn("PID", r.reset_reason(dict(core_pid=8032), dict(core_pid=22387)))


class Bridge65(unittest.TestCase):
    def test_fabricated_address(self):
        trace = dict(results={"get_flight_failures": "нет вызова"}, flights=[])
        answer = "| connect_timeout | connect_timeout | 2 | **Всего записей:** 2"
        problems = list(r.flight_issues(trace, answer))
        self.assertEqual(len(problems), 3)
        trace.update(
            results={"get_flight_failures": "записей · 2"},
            flights=["direct · api.telegram.org · connect_timeout · 2"],
        )
        self.assertFalse(
            list(
                r.flight_issues(
                    trace, answer.replace("connect_timeout", "api.telegram.org", 1)
                )
            )
        )
