"""Официальные фото товара: Codex находит ссылки на сайте производителя, программа их скачивает и проверяет.

Скачивает программа, а не Codex: в песочнице Codex на чужом ПК это ненадёжно, а здесь есть таймаут,
лимит размера, проверка «это правда картинка» и запрет локальных адресов (ссылки приходят из интернета).
"""
import hashlib
import ipaddress
import re
import socket
import urllib.request
from html import unescape
from urllib.parse import urljoin, urlparse

TIMEOUT = 20
MAX_BYTES = 10 * 1024 * 1024      # лимит Rozetka на одно фото
MIN_BYTES = 15 * 1024             # меньше — иконка/превью, а не фото товара
MAX_PHOTOS = 10
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class _NoLocalRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_NoLocalRedirects)


def _check_url(url):
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("не http(s)")
    try:
        infos = socket.getaddrinfo(u.hostname, None)
    except OSError as e:
        raise ValueError(f"адрес не найден: {u.hostname}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:  # is_global отсекает и частные, и CGNAT 100.64/10, и служебные
            raise ValueError("локальный адрес")


def _ext(data):
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


PAGE_MAX_BYTES = 3 * 1024 * 1024
_IMG_RE = re.compile(r"""(?:https?:)?(?://|\\/\\/)[^\s"'<>()\\]*?\.(?:jpe?g|png|webp)(?:\?[^\s"'<>()\\]*)?""", re.I)
_REL_RE = re.compile(r"""(?:src|data-src|data-original|href|content)\s*=\s*["']([^"']+?\.(?:jpe?g|png|webp)(?:\?[^"']*)?)["']""", re.I)
_JUNK_RE = re.compile(r"logo|icon|sprite|favicon|banner|badge|flag|avatar|placeholder|loading|pixel|1x1", re.I)


def page_images(url, limit=60):
    """Картинки со страницы товара — для Codex: в его песочнице HTTPS не работает, страницу открывает программа.

    Только ссылки (сами картинки не качаем): og:image первыми, дальше в порядке появления, без иконок/логотипов.
    """
    url = (url or "").strip()
    _check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.5"})
    try:
        with _opener.open(req, timeout=TIMEOUT) as r:
            raw = r.read(PAGE_MAX_BYTES)
            base = r.geturl()
            charset = r.headers.get_content_charset() or "utf-8"
    except OSError as e:  # HTTPError/URLError/таймаут — Codex увидит причину и возьмёт другую страницу
        raise RuntimeError(f"страница не открылась: {e}") from e
    try:
        html = raw.decode(charset, "replace")
    except LookupError:  # неизвестная кодировка в заголовке
        html = raw.decode("utf-8", "replace")
    og = re.findall(r"""<meta[^>]+(?:og:image|twitter:image)[^>]+content=["']([^"']+)""", html, re.I)
    found = og + [m.group(0) for m in _IMG_RE.finditer(html)] + _REL_RE.findall(html)
    out, seen = [], set()
    for u in found:
        u = unescape(u).replace("\\/", "/").replace("\\u002F", "/")
        u = urljoin(base, u)
        if not u.startswith(("http://", "https://")) or _JUNK_RE.search(u.rsplit("/", 1)[-1]):
            continue
        if u not in seen:
            seen.add(u)
            out.append({"url": u})
        if len(out) >= limit:
            break
    return out


def download(urls, job_dir, known=None):
    """Скачать новые ссылки. known — {url: файл} уже скачанного. Возвращает (known, ошибки)."""
    known = dict(known or {})
    errors = []
    for url in [u for u in (urls or []) if isinstance(u, str)][:MAX_PHOTOS]:
        if url in known and (job_dir / known[url]).exists():
            continue
        try:
            _check_url(url)
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.5"})
            with _opener.open(req, timeout=TIMEOUT) as r:
                data = r.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("больше 10 МБ")
            ext = _ext(data)
            if not ext:
                raise ValueError("не jpg/png/webp")
            if len(data) < MIN_BYTES:
                raise ValueError("слишком маленькая картинка")
            name = "off-" + hashlib.sha1(url.encode()).hexdigest()[:10] + ext
            (job_dir / name).write_bytes(data)
            known[url] = name
        except Exception as e:  # одна плохая ссылка не должна валить остальные
            errors.append(f"{url[:90]} — {e}")
    return known, errors
