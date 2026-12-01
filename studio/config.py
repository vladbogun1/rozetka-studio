"""Настройки программы и рабочие папки.

Всё лежит в %APPDATA%\\RozetkaStudio (или в RS_HOME, если задан — для тестов):
  config.json   — настройки; пароль Rozetka зашифрован Windows DPAPI (расшифровать может только этот пользователь Windows)
  token.json    — токен Rozetka (живёт ~сутки)
  history.jsonl — что создано на Rozetka через программу
  work\\<канал>-<id>\\ — пост, фото, черновик, журнал Codex
"""
import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("RS_HOME") or Path(os.environ.get("APPDATA", Path.home())) / "RozetkaStudio")
WORK = HOME / "work"
CONFIG_FILE = HOME / "config.json"
TOKEN_FILE = HOME / "token.json"
HISTORY_FILE = HOME / "history.jsonl"

DEFAULTS = {
    "rozetka_username": "",
    "rozetka_password_enc": "",
    "markup_type": "percent",      # percent | fixed | none
    "markup_value": 10,
    "round_99": True,              # цена оканчивается на 99 (вверх до ближайшего …99); иначе — по round_to
    "round_to": 100,               # округление цены вверх до N грн (когда round_99 выключено)
    "delivery_text": "Відправлення за мінімальною передплатою. Ноутбук надається в оригінальній розкладці клавіатури.",
    "warranty": "",                # пусто — не указывать; иначе текст, например «3 місяці гарантії від продавця»
    "is_approve": False,           # сразу отправлять на модерацию
    "codex_path": "",              # пусто — найти автоматически
    "codex_model": "",             # пусто — модель из настроек Codex
    "parallel": 2,                 # сколько постов Codex ведёт одновременно (1–4), остальные в очереди
    "port": 8765,
}


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        return data
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
        raise OSError("DPAPI не смог обработать пароль")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        kernel32.LocalFree(dst.pbData)


def _dev_env() -> dict:
    """Только для разработки: RS_DEV_ENV=путь к .env с ROZETKA_USERNAME/ROZETKA_PASSWORD (вместо ввода в UI)."""
    path = os.environ.get("RS_DEV_ENV")
    if not path or not Path(path).exists():
        return {}
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def load() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except ValueError:
            pass
    dev = _dev_env()
    if dev.get("ROZETKA_USERNAME") and not cfg.get("rozetka_password_enc"):
        cfg["rozetka_username"] = dev["ROZETKA_USERNAME"]
        cfg["rozetka_password_enc"] = "dev-env"
    return cfg


def save(cfg: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(5):  # Windows не даёт заменить файл, пока его читает другой поток
        try:
            tmp.replace(CONFIG_FILE)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


def set_password(cfg: dict, password: str) -> None:
    cfg["rozetka_password_enc"] = base64.b64encode(_dpapi(password.encode("utf-8"), True)).decode() if password else ""


def get_password(cfg: dict) -> str:
    enc = cfg.get("rozetka_password_enc")
    if not enc:
        return ""
    if enc == "dev-env":
        return _dev_env().get("ROZETKA_PASSWORD", "")
    return _dpapi(base64.b64decode(enc), False).decode("utf-8")


def public(cfg: dict) -> dict:
    """Настройки для интерфейса — без пароля."""
    out = {k: v for k, v in cfg.items() if k != "rozetka_password_enc"}
    out["has_password"] = bool(cfg.get("rozetka_password_enc"))
    return out


def read_history() -> list:
    if not HISTORY_FILE.exists():
        return []
    rows = []
    for line in HISTORY_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


def add_history(rec: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    with HISTORY_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
