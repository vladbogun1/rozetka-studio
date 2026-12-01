"""Самообновление через GitHub Releases.

Релиз = тег vX.Y.Z с файлами RozetkaStudio.exe и RozetkaStudio.exe.sha256 (их собирает GitHub Actions).
Обновление: скачать новый exe рядом → сверить SHA-256 → переименовать запущенный exe в .old
(Windows это разрешает) → положить новый на его место → запустить новый → выйти.
Старый .old удаляется при следующем запуске. Работает только у собранного exe.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = "vladbogun1/rozetka-studio"
ASSET = "RozetkaStudio.exe"
UA = "RozetkaStudio-updater"
VERSION = "1.0.0"


def _ver(tag):
    parts = []
    for p in tag.lstrip("vV").split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def frozen():
    return bool(getattr(sys, "frozen", False))


def cleanup_old():
    if frozen():
        old = Path(sys.executable).with_suffix(".old")
        for _ in range(10):
            try:
                old.unlink(missing_ok=True)
                return
            except OSError:
                time.sleep(0.5)


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check():
    """{current, latest, available, notes, url, exe_url, sha_url}; ошибки сети — в поле error."""
    res = {"current": VERSION, "available": False, "can_install": frozen()}
    try:
        rel = json.loads(_get(f"https://api.github.com/repos/{REPO}/releases/latest"))
    except Exception as e:
        res["error"] = f"не удалось проверить обновления: {e}"
        return res
    tag = rel.get("tag_name") or ""
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets") or []}
    res.update(latest=tag.lstrip("v"), notes=(rel.get("body") or "")[:2000], url=rel.get("html_url"),
               exe_url=assets.get(ASSET), sha_url=assets.get(ASSET + ".sha256"))
    res["available"] = bool(tag and _ver(tag) > _ver(VERSION) and res["exe_url"] and res["sha_url"])
    return res


def install(info, progress=None):
    """Скачать и подменить exe. Возвращает путь к новому exe (вызывающий перезапускает)."""
    if not frozen():
        raise RuntimeError("Обновление работает только в собранной программе (exe)")
    if not info.get("available"):
        raise RuntimeError("Обновлений нет")
    exe = Path(sys.executable)
    new = exe.with_suffix(".new")
    parts = _get(info["sha_url"]).decode(errors="replace").split()
    if not parts or len(parts[0]) != 64:
        raise RuntimeError("В релизе битый файл контрольной суммы")
    expected = parts[0].lower()

    req = urllib.request.Request(info["exe_url"], headers={"User-Agent": UA})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=60) as r, new.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    if h.hexdigest().lower() != expected:
        new.unlink(missing_ok=True)
        raise RuntimeError("Скачанный файл повреждён (не совпала контрольная сумма) — попробуйте ещё раз")

    old = exe.with_suffix(".old")
    old.unlink(missing_ok=True)
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        os.replace(old, exe)  # вернуть как было
        raise
    return exe


def restart(exe, open_browser=False):
    args = [str(exe)] + ([] if open_browser else ["--no-browser"])
    # новый onefile-exe должен распаковаться заново, а не подхватить _MEI старого процесса
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen(args, env=env, creationflags=0x00000010 if sys.platform == "win32" else 0)
    os._exit(0)
