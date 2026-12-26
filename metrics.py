import os, subprocess, time, threading, psutil
from pathlib import Path
import core as b


def worker(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


# Only cache scalar model metadata, not the potentially large model_info response.
_SHOW_CACHE = {}


def sample(model=None):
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
        active = b.info("/api/ps")["models"]
        if isinstance(active, list):
            d["active"] = active
    except Exception:
        pass
    if model and model in (d["models"] or []):
        now = time.monotonic()
        cached = _SHOW_CACHE.get(model)
        if not cached or now - cached[0] >= (60 if cached[1] else 10):
            info = {}
            try:
                status, raw = b.query("/api/show", {"model": model}, 5)
                if status == 200:
                    import json

                    info = b.model_context(json.loads(raw))
            except Exception:
                pass
            _SHOW_CACHE.clear()
            _SHOW_CACHE[model] = (now, info)
            cached = _SHOW_CACHE[model]
        d["model_context"] = dict(cached[1], model=model, sampled=now)
        item = next(
            (
                v
                for v in d["active"]
                if isinstance(v, dict) and model in (v.get("name"), v.get("model"))
            ),
            None,
        )
        if item and b.positive_int(item.get("context_length")):
            d["model_context"]["active"] = item["context_length"]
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
