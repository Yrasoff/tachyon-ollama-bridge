"""Fetch only official project releases. Never follow URLs supplied in release notes."""

import io, json, re, stat, zipfile, urllib.request
from pathlib import Path
import slots

REPO = "Yrasoff/tachyon-ollama-bridge"
API = "https://api.github.com/repos/" + REPO + "/releases?per_page=100"
CURRENT = slots.version(Path(__file__).resolve().parent)
MAX = 8 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Tachyon-Ollama-Bridge/" + CURRENT}
    )
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=18) as resp:
        if resp.status != 200:
            raise ValueError("Неожиданный ответ GitHub")
        data = resp.read(MAX + 1)
    if len(data) > MAX:
        raise ValueError("Ответ GitHub слишком большой")
    return data


def number(v):
    return tuple(map(int, v.split(".")))


def latest(testing):
    releases = json.loads(fetch(API))
    if not isinstance(releases, list):
        raise ValueError("Некорректный список релизов")
    choices = []
    for r in releases:
        tag = r.get("tag_name", "")
        if (
            r.get("draft")
            or (not testing and r.get("prerelease"))
            or not re.fullmatch("v" + slots.VERSION_RE, tag)
        ):
            continue
        body = r.get("body") or ""
        hashes = re.findall(r"^Bridge-SHA256: ([a-f0-9]{64})[ \t\r]*$", body, re.M)
        choices.append(
            dict(
                version=tag[1:],
                notes=body[:24000],
                sha=hashes[0] if len(hashes) == 1 else None,
                pre=bool(r.get("prerelease")),
            )
        )
    return max(choices, key=lambda x: number(x["version"]), default=None)


def unpack(raw, v):
    result = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > 500 or sum(x.file_size for x in entries) > MAX:
            raise ValueError("Превышен размер распакованного архива")
        for entry in entries:
            root, sep, name = entry.filename.partition("/")
            if (
                not sep
                or root
                not in ("tachyon-ollama-bridge-" + v, "tachyon-ollama-bridge-v" + v)
                or "\\" in name
                or ".." in name.split("/")
                or name.startswith("/")
                or stat.S_ISLNK(entry.external_attr >> 16)
            ):
                raise ValueError("Недопустимый путь в архиве")
            if name in slots.FILES:
                if name in result:
                    raise ValueError("Повтор файла в архиве")
                result[name] = archive.read(entry)
    if set(result) != set(slots.FILES) or result["VERSION"].strip() != v.encode(
        "ascii"
    ):
        raise ValueError("Несовместимый состав или версия архива")
    return result


def download(release):
    v = release["version"]
    if (
        not re.fullmatch(slots.VERSION_RE, v)
        or number(v) <= number(CURRENT)
        or not release["sha"]
    ):
        raise ValueError("Нужен более новый выпуск с контрольной суммой")
    raw = fetch("https://codeload.github.com/" + REPO + "/zip/refs/tags/v" + v)
    return slots.stage(unpack(raw, v), release["sha"])
