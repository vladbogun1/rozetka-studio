"""Чтение публичного поста Telegram через embed-страницу t.me (без входа и ключей)."""
import html
import re
import urllib.error
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RozetkaStudio/1.0"
LINK_RE = re.compile(r"t\.me/(?:s/)?([A-Za-z0-9_]{3,})/(\d+)")


class TelegramError(Exception):
    pass


def parse_link(url):
    m = LINK_RE.search(url or "")
    if not m:
        raise TelegramError("Нужна ссылка на пост вида https://t.me/канал/1234")
    return m.group(1), m.group(2)


def _get(url, accept):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt == 2:
                raise TelegramError(f"Telegram не отвечает: {e}")


def fetch(url, out_dir: Path):
    channel, post_id = parse_link(url)
    status, raw = _get(f"https://t.me/{channel}/{post_id}?embed=1&mode=tme", "text/html")
    page = raw.decode("utf-8", "replace")
    if status != 200 or "tgme_widget_message" not in page:
        raise TelegramError("Пост не открылся: канал закрытый или пост удалён")
    if "tgme_widget_message_error" in page:
        raise TelegramError("Telegram пишет, что поста нет")

    text = ""
    tm = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', page, re.S)
    if tm:
        t = re.sub(r"<br\s*/?>", "\n", tm.group(1))
        t = re.sub(r"<[^>]+>", "", t)
        text = html.unescape(t).strip()

    urls = list(dict.fromkeys(re.findall(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)", page)))
    out_dir.mkdir(parents=True, exist_ok=True)
    photos = []
    for i, purl in enumerate(urls, 1):
        st, img = _get(purl, "image/*")
        if st == 200 and img:
            ext = ".png" if img[:4] == b"\x89PNG" else ".webp" if img[8:12] == b"WEBP" else ".jpg"
            name = f"photo-{i}{ext}"
            (out_dir / name).write_bytes(img)
            photos.append(name)
    (out_dir / "post.txt").write_text(text, encoding="utf-8")
    date = re.search(r'<time[^>]*datetime="([^"]+)"', page)
    return {
        "source": f"https://t.me/{channel}/{post_id}",
        "key": f"{channel}-{post_id}",
        "date": date.group(1) if date else None,
        "text": text,
        "photos": photos,
        "has_video": "tgme_widget_message_video" in page,
    }
