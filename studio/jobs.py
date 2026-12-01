"""Задачи «пост → товар»: скачать пост, прогнать Codex, держать черновик, проверить и создать на Rozetka.

Состояние задачи в work/<key>/: post.json, job.json, events.jsonl, draft.json, фото.
Codex одновременно работает только в одной задаче.
"""
import base64
import json
import math
import shutil
import threading
import time
from pathlib import Path

from . import codex_runner, config, prompt, rozetka_api, telegram

_lock = threading.RLock()
_jobs = {}
_active = {"key": None, "run": None}
log = print  # main.py подменяет на красивый вывод в консоль


class Job:
    def __init__(self, key, url):
        self.key, self.url = key, url
        self.dir = config.WORK / key
        self.status = "new"            # new | fetching | running | ready | failed | created
        self.error = None
        self.thread_id = None
        self.events = []
        self.post = None
        self.usage = None
        self.created = None            # ответ Rozetka после создания
        self.started_at = time.time()
        self.updated_at = time.time()

    # --- хранение ---
    def meta(self):
        d = self.draft() or {}
        return {"key": self.key, "url": self.url, "status": self.status, "error": self.error,
                "thread_id": self.thread_id, "usage": self.usage, "created": self.created,
                "started_at": self.started_at, "updated_at": self.updated_at,
                "title": d.get("name_ua") or (self.post or {}).get("text", "")[:80],
                "photo": (self.post or {}).get("photos", [None])[0] if (self.post or {}).get("photos") else None}

    def save(self):
        self.updated_at = time.time()
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "job.json").write_text(json.dumps(self.meta(), ensure_ascii=False, indent=1), encoding="utf-8")

    def add_event(self, ev):
        with _lock:
            ev = dict(ev, n=len(self.events), at=time.time())
            if ev.get("thread_id"):
                self.thread_id = ev["thread_id"]
            if ev.get("kind") == "usage":
                self.usage = ev.get("usage")
            self.events.append(ev)
            self.dir.mkdir(parents=True, exist_ok=True)
            with (self.dir / "events.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    def draft(self):
        p = self.dir / "draft.json"
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except ValueError:
            return None

    def write_draft(self, d):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "draft.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_existing():
    if not config.WORK.exists():
        return
    for jf in config.WORK.glob("*/job.json"):
        try:
            m = json.loads(jf.read_text(encoding="utf-8"))
        except ValueError:
            continue
        j = Job(m["key"], m.get("url"))
        j.status = m.get("status", "failed")
        if j.status in ("fetching", "running"):
            j.status, j.error = "failed", "Программа была закрыта во время работы"
        j.error = j.error or m.get("error")
        j.thread_id, j.usage, j.created = m.get("thread_id"), m.get("usage"), m.get("created")
        j.started_at, j.updated_at = m.get("started_at", 0), m.get("updated_at", 0)
        pj = j.dir / "post.json"
        if pj.exists():
            j.post = json.loads(pj.read_text(encoding="utf-8"))
        ef = j.dir / "events.jsonl"
        if ef.exists():
            for line in ef.read_text(encoding="utf-8").splitlines():
                try:
                    j.events.append(json.loads(line))
                except ValueError:
                    pass
        _jobs[j.key] = j


def init():
    with _lock:
        _load_existing()


def list_jobs():
    with _lock:
        return sorted((j.meta() for j in _jobs.values()), key=lambda m: -m["started_at"])


def get(key):
    with _lock:
        j = _jobs.get(key)
        if not j:
            raise KeyError("Нет такой задачи")
        return j


def busy():
    return _active["key"]


# ---------- цена ----------

def compute_price(supplier_price, cfg):
    if not supplier_price:
        return None
    try:
        p = float(str(supplier_price).replace(" ", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    t, v = cfg.get("markup_type"), float(cfg.get("markup_value") or 0)
    if t == "percent":
        p = p * (1 + v / 100)
    elif t == "fixed":
        p = p + v
    p = round(p, 4)  # 85000 * 1.1 = 93500.00000000001 — иначе ceil уводит на шаг выше
    step = int(cfg.get("round_to") or 1)
    return int(math.ceil(p / step) * step) if step > 1 else int(round(p))


def finalize_draft(job, d, cfg):
    """Дописать то, что решает программа, а не Codex: источник, артикул, цену, модерацию, фото."""
    d["_source"] = job.url
    d.setdefault("price_offer_id", job.key)
    if not d.get("_price_manual"):
        d["price"] = compute_price(d.get("_supplier_price"), cfg)
    d.setdefault("is_approve", bool(cfg.get("is_approve")))
    d.setdefault("available", True)
    d.setdefault("stock_quantity", 1)
    photos = (job.post or {}).get("photos") or []
    pics = [p if isinstance(p, dict) else {"file": str(p)} for p in (d.get("pictures") or [])]
    if "pictures" not in d:
        pics = [{"file": p} for p in photos]
    d["pictures"] = pics
    return d


# ---------- запуск ----------

def _run_codex(job, text, images=(), resume=False):
    cfg = config.load()
    run = codex_runner.CodexRun(cfg, job.dir, text, job.add_event, images=images,
                                resume_thread=job.thread_id if resume else None)
    _active.update(key=job.key, run=run)
    try:
        ok = run.run()
    finally:
        _active.update(key=None, run=None)
    if run.thread_id:
        job.thread_id = run.thread_id
    return ok


def _after_codex(job, ok):
    d = job.draft()
    if ok and d is None:
        job.status, job.error = "failed", "Codex закончил, но не записал draft.json"
    elif d is None:
        job.status = "failed"
        job.error = job.error or "Codex не справился — см. ленту"
    else:
        job.write_draft(finalize_draft(job, d, config.load()))
        job.status, job.error = "ready", (None if ok else "Codex прервался, черновик может быть неполным")
        job.add_event({"kind": "draft", "text": "Черновик готов"})
    job.save()
    log(f"{job.key}: {job.status}" + (f" — {job.error}" if job.error else ""))


def start(url, fresh=False):
    """fresh=True — собрать карточку заново: старый черновик и сессия Codex удаляются."""
    channel, post_id = telegram.parse_link(url)
    key = f"{channel}-{post_id}"
    with _lock:
        if _active["key"]:
            raise RuntimeError(f"Codex уже занят задачей {_active['key']} — дождитесь или остановите её")
        job = _jobs.get(key)
        if job and job.status in ("fetching", "running"):
            return job
        if job and job.status == "sending":
            raise RuntimeError("Товар по этому посту сейчас отправляется на Rozetka")
        if (job and job.status == "created") or _already_created(f"https://t.me/{channel}/{post_id}"):
            raise RuntimeError("Товар по этому посту уже создан на Rozetka (см. «Мои товары»)")
        if job and job.status == "ready" and not fresh:
            return job  # черновик уже есть — не затираем правки; переделать можно просьбой к Codex
        job = Job(key, f"https://t.me/{channel}/{post_id}")
        if job.dir.exists():
            for f in job.dir.iterdir():
                if f.is_file():
                    f.unlink()
        _jobs[key] = job
        job.status = "fetching"
        _active["key"] = key
        job.save()

    def work():
        try:
            log(f"{key}: читаю пост")
            job.add_event({"kind": "status", "text": "Читаю пост в Telegram…"})
            job.post = telegram.fetch(job.url, job.dir)
            (job.dir / "post.json").write_text(json.dumps(job.post, ensure_ascii=False, indent=1), encoding="utf-8")
            job.add_event({"kind": "post", "text": f"Пост прочитан: {len(job.post['photos'])} фото"})
            if not job.post["text"] and not job.post["photos"]:
                raise telegram.TelegramError("В посте нет ни текста, ни фото")
            job.status = "running"
            job.save()
            log(f"{key}: Codex работает")
            images = [job.dir / p for p in job.post["photos"][:6]]
            ok = _run_codex(job, prompt.first_run(job.post, config.load()), images=images)
            _after_codex(job, ok)
        except Exception as e:  # ошибка задачи не должна ронять сервер
            job.status, job.error = "failed", str(e)
            job.add_event({"kind": "error", "text": str(e)})
            job.save()
            log(f"{key}: ошибка — {e}")
        finally:
            with _lock:
                if _active["key"] == key and _active["run"] is None:
                    _active["key"] = None

    threading.Thread(target=work, daemon=True).start()
    return job


def refine(key, request):
    job = get(key)
    with _lock:
        if _active["key"]:
            raise RuntimeError("Codex сейчас занят")
        if not job.thread_id:
            raise RuntimeError("У задачи нет сессии Codex — запустите заново")
        if job.status == "created":
            raise RuntimeError("Товар уже создан на Rozetka — правьте его в кабинете продавца")
        _active["key"] = key
        job.status = "running"
        job.save()
    job.add_event({"kind": "user", "text": request})

    def work():
        try:
            ok = _run_codex(job, prompt.refine(request), resume=True)
            _after_codex(job, ok)
        except Exception as e:
            job.status, job.error = "ready" if job.draft() else "failed", str(e)
            job.add_event({"kind": "error", "text": str(e)})
            job.save()
        finally:
            with _lock:
                if _active["key"] == key and _active["run"] is None:
                    _active["key"] = None

    threading.Thread(target=work, daemon=True).start()


def _already_created(url):
    """Пост уже публиковали: защита от дубля, даже если задачу удалили из списка."""
    return any(h.get("source") == url for h in config.read_history())


def delete(key):
    """Убрать задачу из программы (папку с черновиком и фото). Товар на Rozetka не трогается."""
    with _lock:
        job = _jobs.get(key)
        if job is None:
            raise KeyError(key)
        if _active["key"] == key or job.status in ("fetching", "running", "sending"):
            raise RuntimeError("Задача сейчас в работе — дождитесь или остановите её")
        if job.dir.resolve().parent != config.WORK.resolve():
            raise RuntimeError("Странный путь задачи — не удаляю")
        try:
            shutil.rmtree(job.dir)
        except FileNotFoundError:
            pass
        except OSError as e:
            raise RuntimeError(f"Не удалось удалить папку задачи (файл занят?): {e}") from e
        del _jobs[key]


def cancel(key):
    run = _active.get("run")
    if _active.get("key") == key and run:
        run.cancel()


def save_draft(key, d):
    job = get(key)
    if job.status == "running":
        raise RuntimeError("Codex сейчас правит черновик — подождите")
    job.write_draft(finalize_draft(job, d, config.load()))
    job.save()
    return job.draft()


# ---------- проверка и создание ----------

REQUIRED = {"name": "название (рус.)", "name_ua": "название (укр.)", "category_id": "категория",
            "price": "цена", "stock_quantity": "количество", "pictures": "фото"}


def build_body(job, d):
    missing = [title for k, title in REQUIRED.items() if d.get(k) in (None, "", [], 0) and not (k == "stock_quantity" and d.get(k) == 0)]
    if missing:
        raise ValueError("Не заполнено: " + ", ".join(missing))
    body = {k: v for k, v in d.items() if not k.startswith("_")}
    pics = []
    for p in body["pictures"]:
        if p.get("file"):
            f = (job.dir / p["file"]).resolve()
            if job.dir.resolve() not in f.parents or not f.exists():
                raise ValueError(f"Нет файла фото {p['file']}")
            if f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                raise ValueError(f"{p['file']} — не фото")
            pics.append({"body": base64.b64encode(f.read_bytes()).decode()})
        elif p.get("link"):
            pics.append({"link": p["link"]})
    if not pics:
        raise ValueError("Нет фото")
    body["pictures"] = pics
    body["price"] = int(body["price"])
    if body.get("state") == 3 and not (body.get("docket") and body.get("docket_ua")):
        raise ValueError("Для уценки нужен короткий опис дефекта (docket) на двух языках")
    return body


def check(key):
    job = get(key)
    d = job.draft()
    if not d:
        raise ValueError("Черновика нет")
    build_body(job, d)
    warnings = []
    if not d.get("producer"):
        warnings.append("Не указан производитель — в части категорий он обязателен")
    if len(d.get("params") or []) < 3:
        warnings.append("Мало характеристик — модерация может вернуть")
    dup = [h for h in config.read_history() if h.get("source") == job.url]
    if dup:
        warnings.append(f"Этот пост уже создавали: item_id {dup[-1].get('item_id')} ({dup[-1].get('at')})")
    return {"ok": True, "warnings": warnings}


def send(key):
    job = get(key)
    with _lock:
        if job.status in ("running", "fetching", "sending"):
            raise RuntimeError("Задача сейчас занята")
        if job.status == "created" or job.created or _already_created(job.url):
            raise RuntimeError("Этот товар уже создан на Rozetka")
        d = job.draft()
        if not d:
            raise ValueError("Черновика нет")
        body = build_body(job, d)
        prev, job.status = job.status, "sending"
    try:  # сетевой вызов — без общего замка, чтобы интерфейс не замирал
        item = rozetka_api.create_item(body)
    except Exception:
        job.status = prev
        raise
    job.created = item or {"item_id": None}
    job.status = "created"
    job.save()
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": job.url, "key": job.key,
           "item_id": (item or {}).get("item_id"), "name_ua": d.get("name_ua"), "price": d.get("price")}
    config.add_history(rec)
    job.add_event({"kind": "created", "text": f"Создано на Rozetka: item_id {rec['item_id']}"})
    log(f"{job.key}: создан на Rozetka, item_id {rec['item_id']}")
    return item
