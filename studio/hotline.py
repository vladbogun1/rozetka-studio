"""Фото ноутбуков из каталога Hotline (hotline.ua): стабильнее сайтов производителей.

Страница поиска Hotline отдаёт данные товаров прямо в HTML (название + массив фото imageLinks),
JS-рендер не нужен. Сайт отвечает обычным запросам с честным User-Agent; защиту от ботов не обходим —
если сайт перестанет отвечать, find() сообщит об этом, а Codex пойдёт на страницу производителя (lookup page).
"""
import http.client
import re
import time
import urllib.parse
import urllib.request

BASE = "https://hotline.ua"
UA = "RozetkaStudio (+https://github.com/vladbogun1/rozetka-studio)"
MAX_ROWS = 6        # сколько товаров отдаём Codex
MAX_IMAGES = 6      # сколько фото у каждого
MAX_TRIES = 3       # исходный запрос + укороченные, если модели в каталоге нет

# title:"…",vendor:{…},section:{…},imageLinks:[{thumb:"…",basic:"…",small:"…",big:"…"},…],videosCount
# Квантификаторы ограничены, чтобы битая страница не вызвала квадратичный разбор.
_ITEM = re.compile(r'title:"((?:[^"\\]|\\.){0,400})",vendor:\{[^}]{0,300}\},section:\{[^}]{0,300}\},'
                   r'imageLinks:\[([^\]]{0,20000})\],videosCount')
_BIG = re.compile(r'big:"((?:[^"\\]|\\.)*)"')


def _unescape(s):
    s = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s)
    return s.replace('\\"', '"').replace("\\\\", "\\")


def _search(query):
    url = f"{BASE}/ua/sr/?q={urllib.parse.quote(query)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "uk,ru;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            html = r.read(3_000_000).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException) as e:
        raise RuntimeError(f"Hotline не ответил: {e}") from e
    rows = []
    for m in _ITEM.finditer(html):
        images = [BASE + _unescape(b) for b in _BIG.findall(m.group(2))]
        if images:
            rows.append({"title": _unescape(m.group(1)), "images": images[:MAX_IMAGES]})
    return rows


def _model_code(query):
    """Модельный код — последнее слово, где есть и буквы, и цифры (B13VFK, 16IRX9, FA507NU)."""
    words = re.findall(r"[A-Za-z0-9\-]+", query)
    codes = [w for w in words if re.search(r"[A-Za-z]", w) and re.search(r"\d", w) and len(w) >= 4]
    if codes:
        return codes[-1].lower()
    numeric = [w for w in words if re.fullmatch(r"\d{4,}", w)]  # у Dell модель — просто число: G15 5530
    return numeric[-1] if numeric else ""


def find(query, pause=1.0):
    """Найти фото по названию модели. Возвращает строки {title, match: exact|near, images}.

    exact — модельный код из запроса есть в названии товара; near — похожий товар (то же семейство,
    но не обязательно та же модель). Если по полному запросу пусто, пробуем короче (без последнего слова).
    """
    words = (query or "").replace('"', " ").replace("'", " ").split()  # кавычки из командной строки не нужны
    query = " ".join(words)
    if not words:
        raise ValueError("Пустой запрос: укажите бренд и модель")
    code = _model_code(query)
    rows = []
    for attempt in range(MAX_TRIES):
        q = " ".join(words[:len(words) - attempt])
        if attempt and len(q.split()) < 2:
            break
        if attempt:
            time.sleep(pause)
        rows = _search(q)
        if rows:
            break
    tokens = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) >= 2]
    kept = []
    for r in rows:
        title = r["title"].lower()
        if code and _starts_word(title, code):
            r["match"] = "exact"
        elif sum(_starts_word(title, t) for t in tokens) >= 2:  # хотя бы два слова запроса — иначе это не ноутбук/не то
            r["match"] = "near"
        else:
            continue  # Hotline ищет по всему каталогу: блоки питания, мыши и т.п. отбрасываем
        r["mpn"] = _mpns(r["title"])
        kept.append(r)
    kept.sort(key=lambda r: r["match"] != "exact")  # sort стабилен: порядок Hotline сохраняется внутри групп
    return kept[:MAX_ROWS]


def _mpns(title):
    """Артикулы производителя из хвоста названия: «Thin 15 B13VE (B13VE-3431XRO, 9S7-16R831-3431)»."""
    m = re.search(r"\(([^()]*)\)\s*$", title)
    return [p.strip() for p in m.group(1).split(",") if p.strip()] if m else []


def _starts_word(title, token):
    """token стоит в названии с начала слова: «13vh» не совпадает с «a13vhg», а «g814jv» совпадает с «g814jvr»."""
    return re.search(r"(?<![a-z0-9])" + re.escape(token), title) is not None
