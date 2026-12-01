"""Клиент Seller API Rozetka Маркетплейс (https://api-seller.rozetka.com.ua/apidoc/).

Вход логином/паролем менеджера кабинета → Bearer-токен (~сутки). Все ответы приходят с HTTP 200,
успех определяется полем success. Повторы — только для GET; создание товара не повторяется.
"""
import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config

API = "https://api-seller.rozetka.com.ua"
TIMEOUT = 40
UA = "RozetkaStudio/1.0"


class RozetkaError(Exception):
    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = details


def _http(method, url, body=None, headers=None, retries=0, timeout=TIMEOUT):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    h = {"User-Agent": UA, "Accept": "application/json"}
    if data is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    raise RozetkaError(f"Нет связи с Rozetka: {last}")


def _json(raw, status):
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise RozetkaError(f"Rozetka ответила не JSON (HTTP {status})")


def _error_text(resp):
    err = resp.get("errors") or {}
    if isinstance(err, dict):
        text = err.get("description") or err.get("message") or "ошибка"
        details = err.get("details")
        if isinstance(details, dict):
            parts = []
            for k, v in details.items():
                parts.append(f"{k}: {'; '.join(map(str, v)) if isinstance(v, list) else v}")
            if parts:
                text += " — " + " | ".join(parts)
        return text
    return str(err)


def login(username=None, password=None):
    """Вход. Без аргументов — из настроек. Возвращает сведения о магазине и правах."""
    cfg = config.load()
    username = username if username is not None else cfg.get("rozetka_username")
    password = password if password is not None else config.get_password(cfg)
    if not username or not password:
        raise RozetkaError("Не задан логин или пароль Rozetka (вкладка «Настройки»)")
    pw = base64.b64encode(password.encode("utf-8")).decode()
    status, raw = _http("POST", API + "/sites", {"username": username, "password": pw}, retries=1)
    resp = _json(raw, status)
    if not resp.get("success"):
        raise RozetkaError("Rozetka не пустила: " + _error_text(resp), resp.get("errors"))
    c = resp["content"]
    _mem_token["v"] = c["access_token"]
    try:  # из песочницы Codex (lookup) запись запрещена — тогда токен живёт только в памяти процесса
        config.HOME.mkdir(parents=True, exist_ok=True)
        config.TOKEN_FILE.write_text(json.dumps({"token": c["access_token"], "at": int(time.time()), "user": username}),
                                     encoding="utf-8")
    except OSError:
        pass
    m = c.get("market") or {}
    perms = c.get("permissions") or []
    return {
        "manager": (c.get("seller") or {}).get("fio"),
        "market_id": m.get("id"),
        "market": m.get("title"),
        "market_url": m.get("market_url"),
        "status": m.get("status_label"),
        "can_create_items": "api_items_create" in perms,
        "can_view_items": "items_api" in perms or "api_items_view" in perms,
    }


_mem_token = {"v": None}


def _token():
    cfg = config.load()
    if config.TOKEN_FILE.exists():
        try:
            t = json.loads(config.TOKEN_FILE.read_text(encoding="utf-8"))
            if time.time() - t["at"] < 20 * 3600 and t.get("user") == cfg.get("rozetka_username"):
                return t["token"]
        except (ValueError, KeyError):
            pass
    login()
    return _mem_token["v"]


def call(method, path, body=None, query=None):
    """Запрос к API. Возвращает content; при отказе — RozetkaError с текстом Rozetka."""
    path = path if path.startswith("/") else "/" + path
    url = API + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    retries = 2 if method == "GET" else 0
    for first in (True, False):
        h = {"Authorization": "Bearer " + _token(), "Content-Language": "uk"}
        status, raw = _http(method, url, body, h, retries)
        resp = _json(raw, status)
        if resp.get("success"):
            return resp.get("content")
        if first and "token" in json.dumps(resp.get("errors"), ensure_ascii=False).lower():
            config.TOKEN_FILE.unlink(missing_ok=True)
            continue
        raise RozetkaError(_error_text(resp), resp.get("errors"))


# ---------- товары магазина ----------

def goods(page=1, page_size=50, status="all"):
    path = {"all": "/goods/all", "on-sale": "/goods/on-sale", "not-available": "/goods/not-available",
            "errors": "/goods/errors", "moderation": "/goods/moderation", "new": "/goods/new"}.get(status, "/goods/all")
    c = call("GET", path, query={"page": page, "pageSize": page_size})
    items = []
    for it in c.get("items") or []:
        photos = it.get("photo") or it.get("photo_preview") or []
        items.append({
            "item_id": it.get("item_id"), "rz_item_id": it.get("rz_item_id"),
            "name": it.get("name_ua") or it.get("name"),
            "price": it.get("price"), "price_old": it.get("price_old"),
            "stock": it.get("stock_quantity"),
            "available": it.get("available_title"),
            "status": it.get("upload_status_title"),
            "rz_status": it.get("rz_status"),
            "error": it.get("error_reason"),
            "state": it.get("state"),
            "category": (it.get("rz_category") or {}).get("title_ua") or (it.get("rz_category") or {}).get("title"),
            "producer": (it.get("rz_producer") or {}).get("title") or it.get("price_producer_name"),
            "url": it.get("url"),
            "photo": photos[0] if photos and "no-image" not in str(photos[0]) else None,
            "offer_id": it.get("price_offer_id"),
        })
    return {"count": c.get("count"), "items": items}


# ---------- справочники для создания товара (короткий вид — для Codex) ----------

def _rows(content, key):
    if isinstance(content, dict):
        return content.get(key) or []
    return content or []


LOOKUP_KINDS = ("categories", "producers", "series", "attributes", "values")


def lookup(kind, params):
    """kind: categories | producers | series | attributes | values. Возвращает компактный список."""
    if kind not in LOOKUP_KINDS:
        raise ValueError(f"Неизвестный справочник {kind!r}: " + ", ".join(LOOKUP_KINDS))
    params = dict(params)
    if kind == "attributes":
        params.setdefault("pageSize", 100)
    if kind == "values":
        params.setdefault("pageSize", 100)
    params["pageSize"] = min(int(params.get("pageSize", 100)), 100)
    c = call("GET", "/items-create/" + kind, query=params)
    if kind == "categories":
        return [{"id": r["id"], "title": r.get("title_ua") or r.get("title"), "path": r.get("mpath"),
                 "vendor_required": r.get("is_vendor_required")} for r in _rows(c, "categories")]
    if kind == "producers":
        return [{"id": r["id"], "title": r.get("title"), "status": r.get("status")} for r in _rows(c, "producers")]
    if kind == "series":
        return [{"id": r["id"], "title": r.get("title_ua") or r.get("title")} for r in _rows(c, "series")]
    if kind == "attributes":
        return [{"id": r["id"], "type": r.get("type"), "title": r.get("title_ua") or r.get("title"),
                 "unit": r.get("unit_ua") or None, "filter": bool(r.get("is_filter")),
                 "need_translation": bool(r.get("need_translation"))} for r in _rows(c, "attributes")]
    if kind == "values":
        return [{"id": r["id"], "title": r.get("title_ua") or r.get("title")} for r in _rows(c, "attributeValues")]
    raise RozetkaError(f"Неизвестный справочник: {kind}")


def create_item(body):
    """POST /items-create/create. Не повторяется: при сетевой ошибке товар мог создаться."""
    c = call("POST", "/items-create/create", body=body)
    return (c or {}).get("item") or c


# ---------- правка уже созданного (удалять товары API Rozetka не умеет) ----------

def item_details(item_id):
    """GET /goods/details. None — товара нет (удалён); у удалённого Rozetka отдаёт пустой item."""
    c = call("GET", "/goods/details", query={"item_id": int(item_id)})
    it = (c or {}).get("item") if isinstance(c, dict) else None
    return it if isinstance(it, dict) and it.get("item_id") else None


def update_item(item):
    """PUT /items-create/mass-update-basic-data для одного товара. params — полным списком, иначе сотрутся."""
    c = call("PUT", "/items-create/mass-update-basic-data", body={"items": [item]})
    if not (c or {}).get("items_updated"):
        raise RozetkaError("Rozetka не обновила товар (items_updated = 0)", c)
    return c


def update_price(rz_item_id, price, stock=None):
    """PUT /items/mass-update: цена и количество (только для товаров с rz_item_id)."""
    it = {"item_rz_id": int(rz_item_id), "price": int(price)}
    if stock is not None:
        it["stock_quantity"] = int(stock)
    return call("PUT", "/items/mass-update", body={"items": [it]})
