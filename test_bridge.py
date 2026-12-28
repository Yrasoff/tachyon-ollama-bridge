import unittest, threading, json, socket, sys, tempfile
from pathlib import Path
from unittest.mock import patch
import core as b


class Mock(b.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, obj, status=200):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def do_GET(self):
        self.send({"data": [{"id": b.DEFAULT["model"]}]})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.payload = d
        self.server.request_count = getattr(self.server, "request_count", 0) + 1
        if d.get("test_error"):
            return self.send(
                {
                    "error": {
                        "message": "the prompt is longer than the context length SECRET"
                    }
                },
                400,
            )
        m = {"content": getattr(self.server, "response_content", "OK")}
        if "tools" in d or d.get("test_unsolicited_call"):
            m = {
                "tool_calls": [
                    {"function": {"name": "get_core_health", "arguments": "{}"}}
                ]
            }
        self.send(
            dict(
                usage=dict(prompt_tokens=42, completion_tokens=10, total_tokens=52),
                choices=[dict(message=m, finish_reason="stop")],
            )
        )


class Tests(unittest.TestCase):
    def setUp(self):
        mock = b.ThreadingHTTPServer((b.HOST, 0), Mock)
        threading.Thread(target=mock.serve_forever, args=(0.01,), daemon=True).start()
        self.mock = mock
        self.addCleanup(mock.server_close)
        self.addCleanup(mock.shutdown)
        p = patch.multiple(b, UP=mock.server_port, PORT=0)
        p.start()
        self.addCleanup(p.stop)
        self.logs = []
        self.s = b.Server(b.DEFAULT, lambda m, *a: self.logs.append(m))
        b.PORT = self.s.server_port
        self.s.start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.data = dict(
            model=b.DEFAULT["model"], messages=[dict(role="system", content="SECRET")]
        )

    def test_json_response_repair_end_to_end(self):
        import storage, reports

        events = []
        self.s.event = lambda k, v: events.append((k, v))
        prompt = storage.PROFILES["Системный администратор"]
        expected = reports.template(prompt)
        self.s.cfg.update(
            assist=True,
            prompt=prompt,
            check_sections=True,
            repair=True,
            conclusion="hybrid",
            context_mode="compact",
        )
        self.data["messages"].append(
            dict(
                role="user",
                content="Запрос: Диагностика\n"
                + reports.MARKER
                + json.dumps(
                    dict(
                        healthy=True,
                        telemetry=dict(
                            dns_healthy=True,
                            core_running=True,
                            wan_healthy=True,
                            outbound_health=[
                                dict(tag="direct", dial_ok=17, dial_fail=2)
                            ],
                        ),
                    )
                ),
            )
        )
        answer = "\n\n".join(
            f"## {n}. {title}\nДанные" for n, title in expected.items() if n != "7"
        )
        answer += "\nFD 54/65535, RSS ~21 МБ. dial_fail=0 для всех узлов."
        envelope = dict(
            root_cause="Первопричина не установлена.",
            confidence=0.92,
            analysis=answer,
            remediation_plan=[],
            extra_field={"keep": True},
        )
        malformed = json.dumps(envelope, ensure_ascii=False, indent=2).replace(
            "~21", "\\~21"
        )
        self.mock.response_content = malformed
        status, raw = b.query(b.CHAT, self.data, port=b.PORT)
        self.assertEqual(status, 200)
        doc = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
        self.assertIn("## 7. Итоговое заключение", doc["analysis"])
        self.assertIn("Источник · Bridge", doc["analysis"])
        self.assertTrue(doc["analysis"].startswith("## 1."))
        self.assertEqual(
            {k: v for k, v in doc.items() if k != "analysis"},
            {k: v for k, v in envelope.items() if k != "analysis"},
        )
        stats, displayed = events[-1][1][1:]
        self.assertEqual(displayed, doc["analysis"])
        self.assertEqual(stats["report_format"], "normalized_json")
        self.assertEqual(stats["model_confidence"], 0.92)
        self.assertEqual(stats["origins"], {"7": "Bridge"})
        self.assertIn("6/7 → 7/7", reports.quality(stats))
        self.assertTrue(any("всех узлов" in v for v in stats["issues"]))
        self.assertEqual(self.mock.request_count, 1)
        self.assertNotIn("Первопричина не установлена", str(self.logs))
        self.mock.response_content = malformed[:-1]
        status, raw = b.query(b.CHAT, self.data, port=b.PORT)
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(raw)["choices"][0]["message"]["content"], malformed[:-1]
        )
        stats, displayed = events[-1][1][1:]
        self.assertEqual(stats["report_format"], "invalid_json")
        self.assertEqual(displayed, malformed[:-1].strip())
        self.assertNotIn("origins", stats)
        self.assertEqual(len(stats["issues"]), 1)
        self.assertEqual(self.mock.request_count, 2)

    def test_diagnostic_format_hint(self):
        import storage

        self.s.cfg.update(
            assist=True,
            prompt=storage.PROFILES["Системный администратор"],
            check_sections=True,
        )
        self.data["messages"].append(
            dict(
                role="user",
                content="Запрос: Диагностика\n"
                + b.reports.MARKER
                + json.dumps(dict(healthy=True, telemetry=dict(dns_healthy=True))),
            )
        )
        self.assertEqual(b.query(b.CHAT, self.data, port=b.PORT)[0], 200)
        system = self.mock.payload["messages"][0]["content"]
        self.assertIn("Не заменяй их списком показателей", system)
        self.assertIn("## 7. Итоговое заключение", system)
        self.assertIn("проценты уверенности", system)
        self.s.cfg["check_sections"] = False
        self.assertEqual(b.query(b.CHAT, self.data, port=b.PORT)[0], 200)
        self.assertNotIn(
            "Не заменяй их списком показателей",
            self.mock.payload["messages"][0]["content"],
        )

    def test_context_metadata_and_estimate(self):
        self.assertEqual(
            b.model_context(
                dict(
                    model_info={
                        "general.architecture": "qwen35",
                        "qwen35.context_length": 262144,
                    },
                    parameters="num_ctx 32768\ntemperature 0.1",
                )
            ),
            dict(maximum=262144, configured=32768),
        )
        self.assertEqual(
            b.model_context(dict(parameters="num_ctx 32768\nnum_ctx 4096")), {}
        )
        info = b.context_preflight(
            dict(max_tokens=2048), dict(configured=32768, active=24576), 80000
        )
        self.assertEqual(info["context_capacity"], 24576)
        self.assertEqual(info["context_reserve"], 2048)
        self.assertIn("приблизительная", info["context_warning"])
        self.assertNotIn("context_warning", b.context_preflight({}, {}, 80000))
        payload = dict(
            usage=dict(prompt_tokens=42, completion_tokens=10, total_tokens=52),
            choices=[dict(message=dict(content="OK"), finish_reason="stop")],
            prompt_eval_count=40,
            prompt_eval_duration=1000000000,
            eval_count=10,
            eval_duration=500000000,
        )
        stats, _ = b.decode(200, json.dumps(payload).encode())
        self.assertEqual((stats["input_speed"], stats["speed"]), (40, 20))

    def test_context_transport(self):
        import time

        events = []
        self.s.event = lambda k, v: events.append((k, v))
        self.s.context_info = dict(
            model=self.data["model"],
            sampled=time.monotonic(),
            active=32768,
            configured=32768,
        )
        root = dict(
            healthy=True,
            telemetry=dict(
                outbound_health=[dict(tag="direct", dial_ok=0, dial_fail=2)]
                + [dict(tag=f"proxy-{n}", dial_ok=0, dial_fail=0) for n in range(40)]
            ),
        )
        content = "Запрос: status\n" + b.reports.MARKER + json.dumps(root, indent=4)
        self.data["messages"].append(dict(role="user", content=content))
        for mode in ("full", "balanced", "compact"):
            self.s.cfg["context_mode"] = mode
            self.assertEqual(b.query(b.CHAT, self.data, port=b.PORT)[0], 200)
            stats = events[-1][1][1]
            self.assertEqual(stats["context_mode"], mode)
            self.assertEqual(stats["context_remaining"], 32716)
            self.assertEqual(
                stats["snapshot"]["nodes"]["direct"]["telemetry"]["dial_fail"], 2
            )
            self.assertEqual(len(stats["snapshot"]["nodes"]), 41)
            self.assertEqual(stats["sent_size"], b.payload_size(self.mock.payload))
            if mode == "full":
                self.assertEqual(self.mock.payload["messages"][-1]["content"], content)
            else:
                self.assertLess(stats["sent_size"], stats["context_bytes_before"])
                self.assertEqual(stats["grouped_idle"], 40)

    def test_chat_and_tool(self):
        self.assertIn("PASS", b.check(self.data["model"]))
        self.assertIn("get_core_health", self.logs[-1])
        self.assertIn("42/10/52", self.logs[-1])
        self.assertEqual(self.mock.payload["reasoning_effort"], "none")

    def test_context_and_privacy(self):
        self.data["test_error"] = True
        self.assertEqual(b.query(b.CHAT, self.data, port=b.PORT)[0], 400)
        self.assertIn("контекст", self.logs[-1])
        self.assertNotIn("SECRET", str(self.logs))

    def test_telemetry_transport(self):
        events = []
        self.s.event = lambda k, v: events.append((k, v))
        self.data["messages"].append(
            dict(
                role="user",
                content=b.reports.MARKER
                + "\n"
                + json.dumps(
                    dict(
                        healthy=True,
                        telemetry=dict(
                            dns_healthy=True, dns_probe_ms=8, token="PRIVATE"
                        ),
                    )
                ),
            )
        )
        for enabled in (False, True):
            self.s.cfg.update(assist=enabled)
            status, raw = b.query(b.CHAT, self.data, port=b.PORT)
            self.assertEqual(status, 200)
            self.assertEqual(b.decode(status, raw)[1], "OK")
            self.assertEqual(
                b.reports.GUIDE in self.mock.payload["messages"][0]["content"], enabled
            )
            self.assertEqual(
                events[-1][1][1]["snapshot"],
                dict(healthy=True, dns_healthy=True, dns_probe_ms=8),
            )
            self.assertNotIn("PRIVATE", str(events) + str(self.logs))

    def test_targeted_transport(self):
        events = []
        self.s.event = lambda k, v: events.append((k, v))
        self.s.cfg.update(assist=True, prompt="## 1. Общее состояние", repair=True)
        self.data["messages"].append(
            dict(
                role="user",
                content="Запрос: Вызови get_flight_failures\n"
                + b.reports.MARKER
                + '{"telemetry":{},"healthy":true}',
            )
        )
        status, raw = b.query(b.CHAT, self.data, port=b.PORT)
        self.assertEqual(status, 200)
        stats = events[-1][1][1]
        self.assertEqual(stats["wanted_count"], 1)
        self.assertIn("get_flight_failures", stats["issues"][0])
        self.assertFalse(hasattr(self.mock, "payload"))
        self.assertTrue(stats["local_control"])
        self.assertEqual(stats["returned_tools"], 0)
        self.assertNotIn("retry", stats)

    def tool_request(self, question, names):
        self.data.update(
            tool_choice="auto",
            tools=[
                dict(
                    type="function",
                    function=dict(
                        name=name,
                        parameters=dict(
                            type="object",
                            properties={
                                k: dict(type="integer" if v is int else "string")
                                for k, v in b.PARAMS.get(name, {}).items()
                            },
                        ),
                    ),
                )
                for name in names
            ],
        )
        self.data["messages"].append(
            dict(
                role="user",
                content="Запрос: "
                + question
                + "\n\n"
                + b.reports.MARKER
                + '\n{"healthy":true,"telemetry":{"core_running":true}}',
            )
        )
        self.events = []
        self.s.event = lambda k, v: self.events.append((k, v))
        return self.data

    def send_step(self):
        status, raw = b.query(b.CHAT, self.data, port=b.PORT)
        self.assertEqual(status, 200)
        return json.loads(raw)["choices"][0]["message"], self.events[-1][1][1]

    def test_flight_unfiltered_instructions(self):
        name = "get_flight_failures"
        self.tool_request(
            "Вызови get_flight_failures с параметром limit: 30.\n\n"
            "Не применяй фильтр outbound.\n\n"
            "Покажи все полученные записи в виде таблицы с полями: время события, outbound, адрес назначения, класс ошибки.\n\n"
            "Отсутствующие значения не придумывай. Не выполняй дополнительные вызовы инструментов и не предлагай изменения конфигурации.",
            [name],
        )
        msg, stats = self.send_step()
        self.assertTrue(stats["service"])
        call, = msg["tool_calls"]
        self.assertEqual(call["function"]["name"], name)
        self.assertEqual(json.loads(call["function"]["arguments"]), {"limit": 30})
        self.data["messages"] += [
            msg, dict(role="tool", tool_call_id=call["id"],
                      content='{"entries":[{"outbound":"other","domain":"example.org"}]}'),
        ]
        msg, stats = self.send_step()
        self.assertFalse(stats["service"])
        self.assertIn("example.org", b.reports.evidence(stats))
        self.assertNotIn("tools", self.mock.payload)

    def test_flight_single_parameter_validation(self):
        name = "get_flight_failures"
        for tail in ("limit: 30.", "с параметром: limit=30."):
            self.assertEqual(b.command_args("Вызови " + name + " " + tail, name), {"limit": 30})
        schema = {"type": "object", "properties": {"limit": {"type": "integer"}}}
        self.assertTrue(b.valid_args(name, {"limit": 30}, schema))
        for tail in ("", "limit:", "limit: 30, limit: 5", "limit: 999", "unknown: 1"):
            args = b.command_args("Вызови " + name + " с параметром " + tail, name)
            self.assertFalse(b.valid_args(name, args, schema), tail)

    def test_explicit_roundtrip(self):
        name = "get_flight_failures"
        self.tool_request(
            "Вызови get_flight_failures с параметрами outbound: direct, limit: 30.\nПокажи только таблицу.",
            [name],
        )
        self.s.cfg.update(assist=True, prompt="SEVEN SECTIONS", repair=True)
        msg, stats = self.send_step()
        self.assertFalse(hasattr(self.mock, "payload"))
        self.assertTrue(stats["service"])
        call = msg["tool_calls"][0]
        self.assertEqual(
            json.loads(call["function"]["arguments"]), dict(outbound="direct", limit=30)
        )
        self.data["messages"] += [
            msg,
            dict(
                role="tool",
                tool_call_id=call["id"],
                content='{"entries":[{"host":"api.telegram.org","error_kind":"connect_timeout"}]}',
            ),
        ]
        msg, stats = self.send_step()
        self.assertFalse(stats["service"])
        self.assertEqual(msg["content"], "OK")
        self.assertNotIn("SEVEN SECTIONS", self.mock.payload["messages"][0]["content"])
        self.assertNotIn("tools", self.mock.payload)
        self.assertIn("api.telegram.org", b.reports.evidence(stats))
        self.assertEqual(stats["snapshot"]["tool_trace"]["origins"][name], "Bridge")
        self.assertNotIn("api.telegram.org", str(self.logs))

    def test_sequence_and_budget(self):
        names = ["get_core_health", "get_anomalies", "get_recent_incidents"]
        self.tool_request("Вызови " + ", ".join(names), names)
        self.s.cfg.update(tool_limit=2)
        for name in names[:2]:
            msg, stats = self.send_step()
            call = msg["tool_calls"][0]
            self.assertEqual(call["function"]["name"], name)
            self.data["messages"] += [
                msg,
                dict(
                    role="tool", tool_call_id=call["id"], content='{"error":"failed"}'
                ),
            ]
        msg, stats = self.send_step()
        self.assertNotIn("tool_calls", msg)
        self.assertIn("лимит вызовов", str(stats["issues"]))
        self.assertIn("ошибка инструмента", str(stats["issues"]))
        self.assertEqual(stats["returned_tools"], 2)
        self.assertEqual(stats["unfulfilled_tools"], 3)
        self.assertTrue(stats["local_control"])

    def test_auto_and_off(self):
        self.tool_request("Вызови get_core_health", ["get_core_health"])
        self.s.cfg.update(tool_mode="auto")
        msg, stats = self.send_step()
        self.assertFalse(stats["service"])
        self.assertIn("ИИ", b.reports.tool_status(stats))
        previous = self.mock.payload
        self.s.cfg.update(tool_mode="off")
        msg, stats = self.send_step()
        self.assertNotIn("tool_calls", msg)
        self.assertIn("отключены", str(stats["issues"]))
        self.assertIs(self.mock.payload, previous)
        self.assertTrue(stats["local_control"])
        self.assertEqual(stats["returned_tools"], 0)
        self.assertFalse(stats["tools"])
        self.assertIsNone(stats["total"])
        self.assertIn("Bridge", b.reports.tool_status(stats))
        doc = json.loads(msg["content"])
        self.assertIn("отключены", doc["analysis"])
        self.assertEqual(doc["remediation_plan"], [])
        self.assertEqual(doc["confidence"], 0.0)

    def test_invalid_args_and_no_offer(self):
        self.tool_request(
            "Вызови get_flight_failures limit: 31. Вызови get_anomalies.",
            ["get_flight_failures"],
        )
        msg, stats = self.send_step()
        self.assertFalse(hasattr(self.mock, "payload"))
        self.assertIn("параметры", str(stats["issues"]))
        self.assertIn("не предложен", str(stats["issues"]))
        self.assertTrue(stats["local_control"])
        self.assertEqual(stats["returned_tools"], 0)

    def test_off_exact_user_request(self):
        self.tool_request(
            "Вызови get_core_health и покажи текущее состояние ядра.",
            ["get_core_health"],
        )
        self.s.cfg.update(tool_mode="off", repair=True, tool_verify=False)
        msg, stats = self.send_step()
        self.assertFalse(hasattr(self.mock, "payload"))
        self.assertTrue(stats["service"])
        self.assertTrue(stats["local_control"])
        self.assertEqual(stats["tool_mode"], "off")
        self.assertFalse(stats["tools"])
        self.assertEqual(stats["returned_tools"], 0)
        self.assertIn("вызовы отключены", json.loads(msg["content"])["analysis"])
        self.assertIn("запрос не выполнен", b.reports.tool_status(stats))
        self.assertNotIn("retry", stats)

    def test_invalid_limit_999(self):
        self.tool_request(
            "Вызови get_flight_failures с параметрами outbound: direct, limit: 999.",
            ["get_flight_failures"],
        )
        msg, stats = self.send_step()
        self.assertFalse(hasattr(self.mock, "payload"))
        self.assertTrue(stats["local_control"])
        self.assertEqual(stats["returned_tools"], 0)
        self.assertEqual(stats["unfulfilled_tools"], 1)
        self.assertIn("1–30", json.loads(msg["content"])["analysis"])

    def test_off_general_diagnostic_and_probe(self):
        self.tool_request("Объясни состояние системы.", ["get_core_health"])
        self.s.cfg.update(tool_mode="off")
        msg, stats = self.send_step()
        self.assertEqual(msg["content"], "OK")
        self.assertFalse(stats["service"])
        self.assertNotIn("tools", self.mock.payload)
        self.assertNotIn("tool_choice", self.mock.payload)
        self.assertIn("анализ снимка", b.reports.tool_status(stats))
        self.assertIn(
            "новые вызовы инструментов отключены",
            self.mock.payload["messages"][0]["content"],
        )
        self.assertGreater(stats["extra"], 0)
        self.assertIn("PASS", b.check(self.data["model"]))

    def test_off_rejects_unsolicited_model_call(self):
        self.tool_request("Объясни состояние системы.", ["get_core_health"])
        self.s.cfg.update(tool_mode="off")
        self.data["test_unsolicited_call"] = True
        status, raw = b.query(b.CHAT, self.data, port=b.PORT)
        self.assertEqual(status, 502)
        self.assertIn("Rejected", json.loads(raw)["error"]["message"])
        self.assertFalse(self.events[-1][1][1]["calls"])

    def test_unmatched_reply_is_not_received(self):
        self.tool_request("Вызови get_core_health.", ["get_core_health"])
        msg, _ = self.send_step()
        self.data["messages"] += [
            msg,
            dict(role="tool", tool_call_id="unmatched", content='{"healthy":true}'),
        ]
        msg, stats = self.send_step()
        self.assertTrue(stats["local_control"])
        self.assertEqual(stats["returned_tools"], 0)
        self.assertIn("нет результата", json.loads(msg["content"])["analysis"])
        self.assertFalse(hasattr(self.mock, "payload"))

    def test_explicit_without_telemetry(self):
        self.tool_request("Вызови get_core_health.", ["get_core_health"])
        self.data["messages"][-1]["content"] = (
            "Запрос: Вызови get_core_health.\n" + b.reports.MARKER + "{}"
        )
        self.s.cfg.update(tool_mode="off")
        msg, stats = self.send_step()
        self.assertFalse(hasattr(self.mock, "payload"))
        self.assertTrue(stats["local_control"])
        self.assertEqual(stats["snapshot"]["tool_trace"]["received_count"], 0)

    def test_tool_choice_none(self):
        self.tool_request("Вызови get_core_health.", ["get_core_health"])
        self.data["tool_choice"] = "none"
        msg, stats = self.send_step()
        self.assertTrue(stats["local_control"])
        self.assertFalse(hasattr(self.mock, "payload"))

    def test_partial_target_results(self):
        names = ["get_core_health", "get_flight_failures"]
        self.tool_request(
            "Вызови get_core_health. Вызови get_flight_failures limit: 999.",
            names,
        )
        msg, stats = self.send_step()
        call = msg["tool_calls"][0]
        self.data["messages"] += [
            msg,
            dict(role="tool", tool_call_id=call["id"], content='{"healthy":true}'),
        ]
        msg, stats = self.send_step()
        self.assertFalse(stats["service"])
        self.assertEqual(stats["returned_tools"], 1)
        self.assertEqual(stats["unfulfilled_tools"], 1)
        self.assertIn(
            "проверьте команду и параметры", self.mock.payload["messages"][0]["content"]
        )
        self.assertIn("без результата: 1", b.reports.tool_status(stats))

    def test_empty_flight_result_is_real_reply(self):
        name = "get_flight_failures"
        self.tool_request("Вызови get_flight_failures limit: 30.", [name])
        msg, stats = self.send_step()
        call = msg["tool_calls"][0]
        self.data["messages"] += [
            msg,
            dict(role="tool", tool_call_id=call["id"], content='{"entries":[]}'),
        ]
        msg, stats = self.send_step()
        self.assertFalse(stats["service"])
        self.assertEqual(stats["returned_tools"], 1)
        self.assertEqual(stats["unfulfilled_tools"], 0)
        self.assertEqual(
            stats["snapshot"]["tool_trace"]["results"][name], "записей · 0"
        )

    def test_argument_validation(self):
        for name, args in [
            ("search_kb", dict(query="test")),
            (
                "explain_route",
                dict(
                    target="example.org",
                    client_ip="192.168.1.1",
                    port=443,
                    protocol="tcp",
                ),
            ),
            ("get_recent_logs", dict(level="warn", limit=80)),
            ("get_config_diff", {}),
        ]:
            schema = dict(
                type="object",
                properties={
                    k: dict(type="integer" if type(v) == int else "string")
                    for k, v in args.items()
                },
            )
            parsed = b.command_args("Вызови " + name + " " + json.dumps(args), name)
            self.assertEqual(parsed, args)
            self.assertTrue(b.valid_args(name, args, schema))
            self.assertFalse(b.valid_args(name, dict(args, secret="x"), schema))
        self.assertFalse(b.valid_args("flush_core_dns", {}, dict(type="object")))
        self.assertIsNone(
            b.command_args("Не вызывай get_core_health", "get_core_health")
        )
        self.assertIsNone(
            b.command_args("Вызови get_recent_logs limit=1, limit=2", "get_recent_logs")
        )

    def test_replay_and_unknown(self):
        names = ["get_core_health", "get_anomalies"]
        self.tool_request("Вызови get_core_health", names)
        msg, _ = self.send_step()
        self.data["messages"].append(msg)
        _, offered, remaining = b.plan_calls(self.data, dict(tool_mode="auto"), None)
        self.assertNotIn(names[0], offered)
        self.assertIn(names[1], offered)
        raw = json.dumps(dict(choices=[dict(message=msg)]))
        self.assertFalse(b.check_model_calls(raw, offered, remaining))
        self.assertFalse(
            b.check_model_calls(
                raw.replace(names[0], "flush_core_dns"), offered, remaining
            )
        )

    def test_multiline_args(self):
        cmd = (
            "Вызови get_flight_failures с параметрами:\n- outbound: direct\n- limit: 30"
        )
        self.assertEqual(
            b.command_args(cmd, "get_flight_failures"),
            dict(outbound="direct", limit=30),
        )

    def test_rules(self):
        self.s.cfg.update(assist=True, prompt="Проверка")
        b.query(b.CHAT, self.data, port=b.PORT)
        self.assertEqual(
            self.mock.payload["messages"][0]["content"], "SECRET\nПроверка"
        )
        self.assertNotIn("SECRET", str(self.logs))

    def test_busy_and_routes(self):
        with self.assertRaises(OSError):
            b.Server(b.DEFAULT, print)
        self.assertEqual(b.query("/api/pull", self.data, port=b.PORT)[0], 404)
        self.assertIn(self.s.sid.encode(), b.query("/health", port=b.PORT)[1])
        self.data["model"] = "wrong"
        self.assertEqual(b.query(b.CHAT, self.data, port=b.PORT)[0], 400)

    def test_reconnect(self):
        states = []
        t = b.Tunnel(self.s, states.append)

        def args(*a):
            if states.count("Подключение…") == 1:
                return [sys.executable, "-c", "raise SystemExit(42)"]
            return [
                sys.executable,
                "-c",
                f'print("{self.s.sid}",flush=True);import time;time.sleep(10)',
            ]

        with patch.object(b, "KEY", Path(__file__)), patch.object(b, "ssh_args", args):
            th = threading.Thread(target=t.run, daemon=True)
            th.start()
            for i in range(90):
                if "Проверен" in states:
                    break
                b.time.sleep(0.1)
            t.close()
            th.join(2)
        self.assertFalse(th.is_alive())
        self.assertEqual(states[-1], "Проверен")
        self.assertEqual(states.count("Подключение…"), 2)

    def test_refused(self):
        with socket.socket() as sock:
            sock.bind((b.HOST, 0))
            with patch.object(b, "UP", sock.getsockname()[1]):
                self.assertEqual(b.query(b.CHAT, self.data, port=b.PORT)[0], 502)


if __name__ == "__main__":
    unittest.main()
