"""Stable entry point shared by the Windows shortcuts and startup registration."""

import os, subprocess, sys
from pathlib import Path
from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox
import slots


def main():
    sys.dont_write_bytecode = True
    qt = QApplication(sys.argv)
    data = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "TachyonBridge03"
    data.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(data / "bridge04.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        (data / "show04").touch()
        return
    restart = False
    try:
        if "--base" in sys.argv:
            slots.save(dict(active=slots.BASE, previous=None))
        folder, recovered = slots.begin()
        sys.path.insert(0, str(folder))
        import app

        if recovered:
            QMessageBox.warning(
                None,
                "Bridge",
                "Предыдущий запуск не завершился. Возвращена резервная версия.",
            )
        target = app.run(qt)
        if target:
            slots.switch(target)
            restart = True
    except Exception as e:
        try:
            s = slots.state()
            if s.get("starting"):
                slots.save(dict(active=s["previous"], previous=None))
                restart = True
        except Exception:
            pass
        QMessageBox.critical(
            None,
            "Bridge",
            str(e)
            + (
                "\nВозвращаем предыдущую версию."
                if restart
                else "\nДля возврата к исходной версии запустите 06-recover.cmd."
            ),
        )
    finally:
        lock.unlock()
    if restart:
        try:
            subprocess.Popen(
                [sys.executable, "-B", str(slots.ROOT / "launch.py")], cwd=slots.ROOT
            )
        except OSError:
            QMessageBox.warning(None, "Bridge", "Запустите 01-start.cmd вручную.")


if __name__ == "__main__":
    main()
