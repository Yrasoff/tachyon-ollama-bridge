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
