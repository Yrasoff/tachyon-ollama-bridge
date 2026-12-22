import os, subprocess, time, threading, psutil
from pathlib import Path
import core as b


def worker(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def sample():
    d = {
        "cpu": psutil.cpu_percent(),
        "ram": psutil.virtual_memory().percent,
        "models": None,
        "active": [],
    }
    try:
        d["models"] = [
            m["name"] for m in b.info("/api/tags")["models"] if not m.get("remote_host")
        ]
        d["active"] = b.info("/api/ps")["models"]
    except Exception:
        pass
    if os.name == "nt":
        paths = [
            Path(os.getenv("SystemRoot", "C:/Windows")) / "System32/nvidia-smi.exe",
            Path(os.getenv("ProgramFiles", "C:/Program Files"))
            / "NVIDIA Corporation/NVSMI/nvidia-smi.exe",
        ]
        try:
            path = next(p for p in paths if p.is_file())
            data = subprocess.check_output(
                [
                    str(path),
                    "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw",
                    "--format=csv,noheader,nounits",
                ],
                stderr=subprocess.DEVNULL,
                timeout=4,
                creationflags=b.FLAGS,
            )
            for k, val in zip(
                ("used", "size", "gpu", "temp", "power"),
                data.splitlines()[0].split(b","),
            ):
                try:
                    d[k] = float(val)
                except ValueError:
                    pass
        except Exception:
            pass
    return d


def owner():
    try:
        for x in psutil.net_connections(kind="tcp"):
            if x.status == "LISTEN" and x.laddr.port == b.PORT and x.pid:
                return f"{psutil.Process(x.pid).name()} (PID {x.pid})"
    except Exception:
        pass
    return "владелец неизвестен"
