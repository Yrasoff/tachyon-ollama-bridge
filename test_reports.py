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
    def setUp(self):
        self.cfg = dict(b.DEFAULT, assist=True, prompt=PROMPT, repair=True)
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
        self.assertIn("100 с", text)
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
