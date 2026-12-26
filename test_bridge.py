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
        if d.get("test_error"):
            return self.send(
                {
                    "error": {
                        "message": "the prompt is longer than the context length SECRET"
                    }
                },
                400,
            )
        m = {"content": "OK"}
        if "tools" in d:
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
        self.assertIn("целевого", self.mock.payload["messages"][0]["content"])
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

    def test_auto_and_off(self):
        self.tool_request("Вызови get_core_health", ["get_core_health"])
        self.s.cfg.update(tool_mode="auto")
        msg, stats = self.send_step()
        self.assertFalse(stats["service"])
        self.assertIn("ИИ", b.reports.tool_status(stats))
        self.s.cfg.update(tool_mode="off")
        msg, stats = self.send_step()
        self.assertNotIn("tool_calls", msg)
        self.assertIn("отключены", str(stats["issues"]))

    def test_invalid_args_and_no_offer(self):
        self.tool_request(
            "Вызови get_flight_failures limit: 31. Вызови get_anomalies.",
            ["get_flight_failures"],
        )
        msg, stats = self.send_step()
        self.assertNotIn("tools", self.mock.payload)
        self.assertIn("параметры", str(stats["issues"]))
        self.assertIn("не предложен", str(stats["issues"]))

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
