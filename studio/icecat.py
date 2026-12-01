"""Второй источник фото — Icecat (icecat.biz): открытый международный каталог товаров с официальными фото.

Нужны бренд и артикул производителя (MPN, например 83DF00A7US или NH.QN8AA.001). Артикулы берём из названий
Hotline (в скобках) или из поста поставщика. Открытый доступ (shopname=openIcecat-live) без пароля,
сайт сделан для программных запросов; при ответе 404 данных по товару просто нет.
"""
import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

API = "https://live.icecat.biz/api"
UA = "RozetkaStudio (+https://github.com/vladbogun1/rozetka-studio)"
MAX_IMAGES = 8
MAX_MPNS = 5  # сколько артикулов пробуем за один вызов


def _fetch(brand, mpn):
    qs = urllib.parse.urlencode({"shopname": "openIcecat-live", "lang": "en", "brand": brand, "productcode": mpn})
    req = urllib.request.Request(f"{API}?{qs}", headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read(8_000_000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):  # нет такого товара в открытом каталоге
            return None
        raise RuntimeError(f"Icecat ответил {e.code}") from e
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise RuntimeError(f"Icecat не ответил: {e}") from e
    return data.get("data") or None


def find(brand, mpns):
    """Фото по бренду и списку артикулов. Возвращает [{mpn, title, images}] — только то, где фото нашлись."""
    brand = (brand or "").strip()
    mpns = [m.strip() for m in (mpns or []) if m and m.strip()][:MAX_MPNS]
    if not brand or not mpns:
        raise ValueError("Укажите brand и mpn (артикул производителя)")
    rows = []
    for mpn in mpns:
        data = _fetch(brand, mpn)
        if not data:
            continue
        images = []
        for g in data.get("Gallery") or []:
            url = g.get("Pic") or g.get("Pic500x500")
            if url and url not in images:
                images.append(url)
        if images:
            title = (data.get("GeneralInfo") or {}).get("Title") or mpn
            rows.append({"mpn": mpn, "title": title, "match": "exact", "images": images[:MAX_IMAGES]})
            break  # одной найденной карточки достаточно: у остальных артикулов тот же корпус
    return rows
