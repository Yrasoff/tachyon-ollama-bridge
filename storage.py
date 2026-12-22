import os, json, sys, subprocess, shutil, time
from pathlib import Path
import core as b

DATA = b.DATA
SET = DATA / "settings.json"
DB = DATA / "requests04.json"
import slots

APP = slots.ROOT / "launch.py"
PROFILES = {
    "Стандартный": "",
    "Системный администратор": b.DEFAULT["prompt"]
    + """ Сохраняй уровень предупреждений Local Doctor. В финальном поле analysis заполни все семь разделов Markdown строго по порядку. Для отсутствующих данных укажи это явно. В заключении укажи, требуется ли вмешательство администратора. Не предлагай менять настройки по накопленным счётчикам.
## 1. Общее состояние системы
## 2. Критические проблемы
## 3. Предупреждения
## 4. Состояние компонентов
## 5. Возможные причины
## 6. Рекомендации
## 7. Итоговое заключение""",
    "Сетевой инженер": "На русском. В analysis раздельно оцени WAN, маршруты, DNS, апстримы, ошибки узлов. Не считай накопленные счётчики активной аварией. Уточни интервал, протокол и знаменатель. При нехватке данных запроси доступные инструменты. Не повышай уровень warning без доказательств.",
    "Эксперт OpenWrt": "Отвечай по-русски. Учитывай BusyBox, nftables, APK, пакетные альтернативы и overlay на OpenWrt, если они присутствуют. Для проверки используй доступные инструменты. В analysis приводи только команды чтения. Не предлагай смену ссылок, перезапуск или обновления без проверки зависимостей.",
    "Краткий анализ": "В поле analysis дай до пяти строк по-русски. Статус, подтверждённая проблема, важнейшая метрика и следующий шаг. Если сбой не подтверждён, скажи об этом.",
    "Пользовательский": b.DEFAULT["prompt"],
}


def load():
    c = b.DEFAULT.copy()
    if SET.exists():
        c.update(json.loads(SET.read_text(encoding="utf-8-sig")))
    else:
        c["repair"] = True
    c.setdefault("profile", "Пользовательский" if c["assist"] else "Стандартный")
    c.setdefault("custom", c["prompt"])
    c.setdefault("reports", False)
    c.setdefault("limit", 30)
    b.validate(c)
    return c


def atomic(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def save_config(c):
    b.validate(c)
    if SET.exists() and not (DATA / "settings-before-04.json").exists():
        shutil.copyfile(SET, DATA / "settings-before-04.json")
    if SET.exists() and not (DATA / "settings-before-050.json").exists():
        shutil.copyfile(SET, DATA / "settings-before-050.json")
    atomic(SET, c)


def read_rows():
    if not DB.exists():
        return []
    rows = json.loads(DB.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Неверный формат истории")
    return rows


def save_rows(rows, c):
    keep = []
    count = 0
    for row in reversed(rows[-300:]):
        item = row.copy()
        for key in ("snapshot", "scope", "observed", "issues"):
            item.pop(key, None)
        if (
            item.get("answer")
            and c.get("reports", False)
            and count < c.get("limit", 30)
        ):
            count += 1
        else:
            item.pop("answer", None)
            item.pop("original", None)
        if c["history"] or item.get("answer"):
            keep.append(item)
    atomic(DB, list(reversed(keep)))


def startup(value=None):
    if os.name != "nt":
        return False
    import winreg as reg

    path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    with reg.CreateKey(reg.HKEY_CURRENT_USER, path) as key:
        name = "TachyonOllamaBridge03"
        if value is True:
            exe = Path(sys.executable).with_name("pythonw.exe")
            if not exe.exists():
                raise OSError("pythonw.exe")
            reg.SetValueEx(
                key,
                name,
                0,
                reg.REG_SZ,
                subprocess.list2cmdline([str(exe), "-B", str(APP), "--startup"]),
            )
        elif value is False:
            try:
                reg.DeleteValue(key, name)
            except FileNotFoundError:
                pass
        try:
            return bool(reg.QueryValueEx(key, name)[0])
        except FileNotFoundError:
            return False


def clock(stamp):
    return time.strftime("%d.%m %H:%M:%S", time.localtime(stamp))


def num(x):
    return f"{x:,}".replace(",", " ") if x is not None else "—"
