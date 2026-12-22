"""Stable installer format v1. Keep this module and launch.py compatible."""

import hashlib, json, os, re, tempfile, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = tuple(
    sorted(
        "app.py core.py ui.py metrics.py storage.py reports.py updates.py update_panel.py requirements.txt VERSION".split()
    )
)
VERSION_RE = r"(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})"
BASE = "base"


def normalized(data):
    return data.replace(b"\r\n", b"\n")


def digest(files):
    h = hashlib.sha256()
    for name in FILES:
        h.update(
            name.encode() + b"\0" + hashlib.sha256(normalized(files[name])).digest()
        )
    return h.hexdigest()


def read_files(path):
    return {f: (path / f).read_bytes() for f in FILES}


def version(path):
    v = (path / "VERSION").read_text(encoding="ascii").strip()
    if not re.fullmatch(VERSION_RE, v):
        raise ValueError("Некорректная версия")
    return v


def resolve(token):
    if token == BASE:
        return ROOT
    if not re.fullmatch("[a-f0-9]{64}", token):
        raise ValueError("Некорректный идентификатор сборки")
    folder = ROOT / ".bridge-versions" / token
    if (
        folder.resolve() != folder
        or set(p.name for p in folder.iterdir()) != set(FILES)
        or any((folder / f).is_symlink() for f in FILES)
        or digest(read_files(folder)) != token
    ):
        raise ValueError("Нарушена целостность сборки")
    return folder


def stage(files, expected):
    if not re.fullmatch("[a-f0-9]{64}", expected) or digest(files) != expected:
        raise ValueError("Контрольная сумма SHA-256 не совпадает")
    if normalized(files["requirements.txt"]) != normalized(
        (ROOT / "requirements.txt").read_bytes()
    ):
        raise ValueError("Изменились зависимости. Требуется ручная установка.")
    for name in FILES:
        if name.endswith(".py"):
            compile(files[name], name, "exec")
    parent = ROOT / ".bridge-versions"
    parent.mkdir(exist_ok=True)
    if parent.resolve() != parent:
        raise ValueError("Недопустимый каталог сборок")
    if not (parent / expected).exists():
        tmp = Path(tempfile.mkdtemp(dir=parent))
        try:
            for name in FILES:
                (tmp / name).write_bytes(files[name])
            tmp.rename(parent / expected)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp)
    resolve(expected)
    return expected


def state():
    path = ROOT / ".bridge-state.json"
    if not path.exists():
        return dict(active=BASE, previous=None)
    return json.loads(path.read_text(encoding="utf-8"))


def save(value):
    with tempfile.NamedTemporaryFile(
        mode="w", dir=ROOT, delete=False, encoding="utf-8"
    ) as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, ROOT / ".bridge-state.json")


def switch(target):
    resolve(target)
    current = state()
    if target == current["active"]:
        raise ValueError("Версия уже активна")
    save(dict(active=target, previous=current["active"], trial=True))


def begin():
    s = state()
    if s.get("starting"):
        save(dict(active=s["previous"], previous=None))
        return resolve(s["previous"]), True
    if s.get("trial"):
        s["starting"] = True
        save(s)
    return resolve(s["active"]), False


def ready():
    s = state()
    if s.get("starting"):
        save(dict(active=s["active"], previous=s["previous"]))


if __name__ == "__main__":
    print("Bridge-SHA256: " + digest(read_files(ROOT)))
