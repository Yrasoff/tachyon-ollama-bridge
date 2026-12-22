import io, json, tempfile, unittest, zipfile, subprocess, sys, os
from pathlib import Path
from unittest.mock import patch
import slots, updates


def archive(files, version="0.6.1"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as out:
        for name, value in files.items():
            out.writestr("tachyon-ollama-bridge-" + version + "/" + name, value)
    return buffer.getvalue()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        src = slots.ROOT
        self.files = slots.read_files(src)
        for name in (*slots.FILES, "slots.py", "launch.py"):
            (self.root / name).write_bytes((src / name).read_bytes())
        self.files["VERSION"] = b"0.6.1\n"
        self.key = slots.digest(self.files)
        self.release = dict(version="0.6.1", sha=self.key)
        root = patch.object(slots, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_channels(self):
        data = [
            dict(
                tag_name="v0.5.11",
                prerelease=True,
                body="notes\r\nBridge-SHA256: " + self.key + "\r\n",
            ),
            dict(tag_name="v0.5.9"),
            dict(tag_name="v1.0.0", draft=True),
            dict(tag_name="v9.9.9/evil"),
        ]
        with patch.object(updates, "fetch", return_value=json.dumps(data).encode()):
            self.assertEqual(updates.latest(True)["sha"], self.key)
            self.assertEqual(updates.latest(True)["notes"], "notes")
            self.assertEqual(updates.latest(False)["version"], "0.5.9")
            self.assertIsNone(updates.latest(False)["sha"])

    def test_upgrade_rollback(self):
        with patch.object(updates, "fetch", return_value=archive(self.files)) as fetch:
            token = updates.download(self.release)
            fetch.assert_called_once_with(
                "https://codeload.github.com/Yrasoff/tachyon-ollama-bridge/zip/refs/tags/v0.6.1"
            )
        self.assertEqual(slots.state()["active"], slots.BASE)
        slots.switch(token)
        path, _ = slots.begin()
        self.assertEqual(slots.version(path), "0.6.1")
        slots.ready()
        self.assertEqual(slots.state()["previous"], slots.BASE)
        slots.switch(slots.BASE)
        self.assertEqual(slots.begin()[0], self.root)
        slots.ready()
        self.assertEqual(slots.state()["previous"], token)

    def test_crash(self):
        slots.switch(slots.stage(self.files, self.key))
        slots.begin()
        self.assertEqual(slots.begin(), (self.root, True))

    def test_corruption(self):
        with self.assertRaises(ValueError):
            slots.stage(self.files, "0" * 64)
        token = slots.stage(self.files, self.key)
        (slots.resolve(token) / "app.py").write_text("bad")
        with self.assertRaises(ValueError):
            slots.switch(token)
        self.assertEqual(slots.state()["active"], slots.BASE)

    def test_bad_zip(self):
        for name in ["../other", "C:\\bad", "/escape"]:
            with self.assertRaises(ValueError):
                updates.unpack(archive({**self.files, name: b"x"}), "0.6.1")
        with self.assertRaises(ValueError):
            updates.unpack(archive({}), "0.6.1")

    def test_deps(self):
        self.files["requirements.txt"] = b"different"
        with self.assertRaises(ValueError):
            slots.stage(self.files, slots.digest(self.files))

    def test_no_downgrade(self):
        for version in ["0.4.2", "0.5.0", "../../bad"]:
            with self.assertRaises(ValueError):
                updates.download(dict(version=version, sha=self.key))

    @unittest.skipIf(os.name == "nt", "Isolated Linux launcher test")
    def test_restart(self):
        # Start actual launcher in a fresh interpreter, no SSH, ports or external requests.
        token = slots.stage(self.files, self.key)
        slots.switch(token)
        script = """
import sys,launch,slots
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QMessageBox
QMessageBox.critical=lambda *args:sys.exit(3)
def check():
    import app,updates
    assert updates.CURRENT==sys.argv[1]
    assert slots.state()["active"]==sys.argv[2]
    print("ok",updates.CURRENT)
    QApplication.quit()
orig=QApplication.__init__
def init(self,*args):
    orig(self,*args)
    QTimer.singleShot(100,check)
QApplication.__init__=init
import socket
socket.socket.connect=lambda *args: (_ for _ in ()).throw(OSError("offline"))
socket.socket.bind=lambda *args: (_ for _ in ()).throw(OSError("offline"))
launch.main()
"""
        for ver, key in [("0.6.1", token), (updates.CURRENT, slots.BASE)]:
            if key == slots.BASE:
                slots.switch(key)
            proc = subprocess.run(
                [sys.executable, "-B", "-c", script, ver, key],
                cwd=self.root,
                env=dict(
                    os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=str(self.root)
                ),
                capture_output=True,
                timeout=12,
            )
            self.assertIn(b"ok " + ver.encode(), proc.stdout, proc.stderr)
            self.assertNotIn("starting", slots.state())
