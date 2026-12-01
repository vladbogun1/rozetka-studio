"""Задачи «пост → товар»: скачать пост, прогнать Codex, держать черновик, проверить и создать на Rozetka.

Состояние задачи в work/<key>/: post.json, job.json, events.jsonl, draft.json, фото.
Сколько задач Codex ведёт одновременно и кто ждёт в очереди — решает scheduler.py.
"""
import base64
import json
import math
import shutil
import threading
import time
from pathlib import Path

from . import codex_runner, condition, config, photos, prompt, rozetka_api, scheduler, telegram

_lock = threading.RLock()


class AlreadyCreated(RuntimeError):
    """Пост уже публиковали — человек решает: обновить тот товар или создать заново."""

    def __init__(self, info):
        super().__init__("Товар по этому посту уже создавали на Rozetka")
        self.info = info
_jobs = {}
BUSY = ("queued", "fetching", "running", "sending")  # задачу нельзя трогать
log = print  # main.py подменяет на красивый вывод в консоль


class Job:
    def __init__(self, key, url):
        self.key, self.url = key, url
        self.dir = config.WORK / key
        self.status = "new"            # new | queued | fetching | running | ready | failed | created | sending
        self.error = None
        self.thread_id = None
        self.events = []
        self.post = None
        self.usage = None
        self.created = None            # ответ Rozetka после создания
        self.condition = None          # used | refurb | markdown | new — см. condition.py
        self.mode = None               # None — новый товар; "update" — перезаполнить target_item_id; "new" — создать ещё раз
        self.target_item_id = None
        self.prev_status = None        # статус до правки Codex — вернуть, если правку отменили
        self.started_at = time.time()
        self.updated_at = time.time()

    # --- хранение ---
    def meta(self):
        d = self.draft() or {}
        return {"key": self.key, "url": self.url, "status": self.status, "error": self.error,
                "thread_id": self.thread_id, "usage": self.usage, "created": self.created,
                "condition": self.condition, "mode": self.mode, "target_item_id": self.target_item_id,
                "started_at": self.started_at, "updated_at": self.updated_at,
                "queue_pos": scheduler.position(self.key) if self.status == "queued" else None,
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
        if j.status == "sending":
            j.status, j.error = "ready", "Программа закрылась во время отправки — проверьте в кабинете Rozetka, создан ли товар"
        elif j.status in BUSY:
            j.status, j.error = ("ready" if j.draft() else "failed"), "Программа была закрыта во время работы"
        j.error = j.error or m.get("error")
        j.thread_id, j.usage, j.created = m.get("thread_id"), m.get("usage"), m.get("created")
        j.condition, j.mode, j.target_item_id = m.get("condition"), m.get("mode"), m.get("target_item_id")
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
    return scheduler.busy()


# ---------- цена ----------

def compute_price(supplier_price, cfg):
    if not supplier_price:
        return None
    try:
        p = float(str(supplier_price).replace(" ", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    if p <= 0:
        return None
    t, v = cfg.get("markup_type"), float(cfg.get("markup_value") or 0)
    if t == "percent":
        p = p * (1 + v / 100)
    elif t == "fixed":
        p = p + v
    p = round(p, 4)  # 85000 * 1.1 = 93500.00000000001 — иначе ceil уводит на шаг выше
    if cfg.get("round_99", True):  # ближайшее «…99» не ниже цены: 93 410 → 93 499, 93 500 → 93 599
        return int(math.ceil((p + 1) / 100) * 100 - 1)
    step = int(cfg.get("round_to") or 1)
    return int(math.ceil(p / step) * step) if step > 1 else int(round(p))


def finalize_draft(job, d, cfg, fetch_photos=False):
    """Дописать то, что решает программа, а не Codex: источник, состояние, цену, модерацию, фото.

    fetch_photos — скачать новые официальные фото (сеть, до минут): только после хода Codex и вне замка.
    """
    d["_source"] = job.url
    d.pop("price_offer_id", None)  # Offer ID не ставим — Rozetka сгенерирует сама
    code = d.get("_condition") or job.condition or condition.from_state(d.get("state"))
    if code:
        condition.apply(d, code)
    if not d.get("_price_manual"):
        d["price"] = compute_price(d.get("_supplier_price"), cfg)
    d.setdefault("is_approve", bool(cfg.get("is_approve")))
    d.setdefault("available", True)
    d.setdefault("stock_quantity", 1)
    post_photos = (job.post or {}).get("photos") or []
    pics = [p if isinstance(p, dict) else {"file": str(p)} for p in (d.get("pictures") or [])]
    if "pictures" not in d:
        pics = [{"file": p} for p in post_photos]
    if fetch_photos:
        pics = _merge_official_photos(job, d, pics)
    d["pictures"] = pics
    return d


def _merge_official_photos(job, d, pics):
    """Скачать новые ссылки из _photo_urls. Первые официальные фото заменяют фото из поста, следующие — дописываются.

    Неудачные ссылки запоминаются в _photo_failed, чтобы не качать их снова при каждом ходе.
    """
    urls = d.get("_photo_urls")
    urls = [u for u in urls if isinstance(u, str)] if isinstance(urls, list) else []
    d["_photo_urls"] = list(dict.fromkeys(urls))
    known = d.get("_photo_files") if isinstance(d.get("_photo_files"), dict) else {}
    known = {u: f for u, f in known.items() if isinstance(f, str)}
    failed = set(d.get("_photo_failed") or [])
    files, errors = photos.download([u for u in d["_photo_urls"] if u not in failed and u not in known], job.dir, known)
    d["_photo_files"] = files
    d["_photo_failed"] = sorted(failed | {u for u in d["_photo_urls"] if u not in files})
    new = [files[u] for u in d["_photo_urls"] if u in files and u not in known]
    job.photo_report = {"official": sum(u in files for u in d["_photo_urls"]), "errors": errors}
    if not new:
        return pics
    if not d.get("_photos_set"):
        d["_photos_set"] = True
        return [{"file": f} for f in new]
    have = {p.get("file") for p in pics}
    return pics + [{"file": f} for f in new if f not in have]


# ---------- запуск ----------

def _run_codex(job, text, images=(), resume=False):
    cfg = config.load()
    run = codex_runner.CodexRun(cfg, job.dir, text, job.add_event, images=images,
                                resume_thread=job.thread_id if resume else None)
    if not scheduler.set_run(job.key, run):
        raise RuntimeError("Остановлено.")
    try:
        ok = run.run()
    finally:
        scheduler.set_run(job.key, None)  # место в очереди держится до конца work(): ещё качаются фото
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
        if d.get("_photo_urls"):
            job.add_event({"kind": "status", "text": f"Скачиваю официальные фото: {len(d['_photo_urls'])} шт…"})
        job.photo_report = {}
        job.write_draft(finalize_draft(job, d, config.load(), fetch_photos=True))
        rep = job.photo_report or {}
        if rep.get("errors"):
            job.add_event({"kind": "warn", "text": f"Не скачались фото: {len(rep['errors'])}",
                           "detail": "\n".join(rep["errors"])})
        if d.get("_photo_urls") is not None and not rep.get("official") and not d.get("_photos_set"):
            job.add_event({"kind": "warn", "text": "Официальные фото не нашлись — стоят фото из поста"})
        job.status, job.error = "ready", (None if ok else "Codex прервался, черновик может быть неполным")
        job.add_event({"kind": "draft", "text": "Черновик готов"})
    job.save()
    log(f"{job.key}: {job.status}" + (f" — {job.error}" if job.error else ""))


def already_info(url, job=None):
    """Последний созданный по посту товар и жив ли он ещё на Rozetka (None — не удалось узнать)."""
    hist = [h for h in config.read_history() if h.get("source") == url]
    recs = [h for h in hist if h.get("item_id")]
    item_id = recs[-1]["item_id"] if recs else ((job.created or {}).get("item_id") if job and job.created else None)
    if not item_id and not hist and not (job and job.status == "created"):
        return None
    exists = None  # None — не знаем (нет item_id или сеть/вход): решает человек
    if item_id:
        try:
            exists = rozetka_api.item_details(item_id) is not None
        except Exception:
            pass
    last = (recs or hist or [{}])[-1]
    return {"item_id": item_id, "exists": exists, "name_ua": last.get("name_ua"), "at": last.get("at")}


def start(url, fresh=False, cond=None, mode=None):
    """fresh=True — собрать карточку заново: старый черновик и сессия Codex удаляются.

    cond — состояние товара (condition.CONDITIONS). Если пост уже публиковали, нужен mode:
    "update" — Codex перезаполнит тот же товар, "new" — создать новый товар.
    """
    channel, post_id = telegram.parse_link(url)
    key = f"{channel}-{post_id}"
    url = f"https://t.me/{channel}/{post_id}"
    if mode not in (None, "update", "new"):
        raise ValueError("Неизвестный режим")
    with _lock:
        job = _jobs.get(key)
        if job and job.status in ("queued", "fetching", "running"):
            return job
        if job and job.status == "ready" and not fresh:
            return job  # черновик уже есть — не затираем правки; переделать можно просьбой к Codex
    condition.get(cond)
    info = None
    if (job and job.status == "created") or _already_created(url):
        info = already_info(url, job)  # сетевой вызов — вне замка
        if info and not mode:
            raise AlreadyCreated(info)
        if info and mode == "update" and not info["item_id"]:
            raise ValueError("Номер старого товара неизвестен — перезаполнить нельзя, только создать новый")
    with _lock:
        job = _jobs.get(key)
        if job and job.status in BUSY:
            raise RuntimeError("Задача по этому посту сейчас в работе")
        job = Job(key, url)
        job.condition = cond
        if info:
            job.mode = mode
            job.target_item_id = info["item_id"] if mode == "update" else None
        if job.dir.exists():
            for f in job.dir.iterdir():
                if f.is_file():
                    f.unlink()
        _jobs[key] = job
        job.status = "queued"
        job.save()

    def work():
        try:
            job.status = "fetching"
            job.save()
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
            ok = _run_codex(job, prompt.first_run(job.post, config.load(), job.condition), images=images)
            _after_codex(job, ok)
        except Exception as e:  # ошибка задачи не должна ронять сервер
            job.status, job.error = "failed", str(e)
            job.add_event({"kind": "error", "text": str(e)})
            job.save()
            log(f"{key}: ошибка — {e}")

    _enqueue(job, work)
    return job


def _idle_status(job):
    """Куда вернуть задачу, если ход Codex отменили или он упал: в прежний статус (например «создан»)."""
    prev = getattr(job, "prev_status", None)
    return prev if prev in ("ready", "created", "failed") else ("ready" if job.draft() else "failed")


def _enqueue(job, work):
    try:
        queued_now = not scheduler.submit(job.key, work)
    except Exception as e:  # иначе задача навсегда осталась бы «в очереди», которой нет
        job.status, job.error = _idle_status(job), str(e)
        job.save()
        raise
    if queued_now:
        n = scheduler.position(job.key)
        job.add_event({"kind": "status", "text": f"В очереди{f' — {n}-я' if n else ''}: Codex занят другими постами"})
        log(f"{job.key}: в очереди")


def refine(key, request):
    job = get(key)
    with _lock:
        if not job.thread_id:
            raise RuntimeError("У задачи нет сессии Codex — запустите заново")
        if job.status == "created" and not job.target_item_id:
            raise RuntimeError("Товар уже создан на Rozetka — нажмите «Сделать заново» и выберите «Перезаполнить»")
        if job.status in BUSY:
            raise RuntimeError("Задача сейчас в работе")
        job.prev_status = job.status
        job.status = "queued"
        job.save()
    job.add_event({"kind": "user", "text": request})

    def work():
        try:
            job.status = "running"
            job.save()
            ok = _run_codex(job, prompt.refine(request), resume=True)
            _after_codex(job, ok)
        except Exception as e:
            job.status, job.error = _idle_status(job), str(e)
            job.add_event({"kind": "error", "text": str(e)})
            job.save()
        finally:
            job.prev_status = None

    _enqueue(job, work)


def _already_created(url):
    """Пост уже публиковали: защита от дубля, даже если задачу удалили из списка."""
    return any(h.get("source") == url for h in config.read_history())


def delete(key):
    """Убрать задачу из программы (папку с черновиком и фото). Товар на Rozetka не трогается."""
    with _lock:
        job = _jobs.get(key)
        if job is None:
            raise KeyError(key)
        if scheduler.is_active(key) or scheduler.is_queued(key) or job.status in BUSY:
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
    """Остановить Codex или убрать задачу из очереди, если она ещё не началась."""
    job = get(key)
    if scheduler.dequeue(key):
        job.status = _idle_status(job)
        job.prev_status = None
        job.error = None if job.draft() else "Убрано из очереди"
        job.add_event({"kind": "error", "text": "Убрано из очереди."})
        job.save()
        return
    scheduler.cancel(key)


def save_draft(key, d):
    job = get(key)
    if job.status in BUSY:
        raise RuntimeError("Codex сейчас правит черновик — подождите")
    job.write_draft(finalize_draft(job, d, config.load()))
    job.save()
    return job.draft()


def set_condition(key, code, draft=None):
    """Сменить состояние: хвост названия и state — сразу, абзац «Стан» в описании перепишет Codex."""
    c = condition.get(code)
    job = get(key)
    with _lock:
        if job.status in BUSY:
            raise RuntimeError("Codex сейчас правит эту карточку — подождите")
        if job.status == "created" and not job.target_item_id:
            raise RuntimeError("Товар уже создан — смените состояние через «Сделать заново»")
        d = draft or job.draft()
        if not d:
            raise ValueError("Черновика нет")
        job.condition = code
        d["_condition"] = code
        job.write_draft(finalize_draft(job, d, config.load()))
        job.save()
    if job.thread_id:
        refine(key, f"Состояние товара теперь: {c['label']}. Перепиши абзац «Стан» в description_ua и description "
                    f"под это состояние ({c['prompt']}). Остальное не меняй.")
        return True
    return False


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
    """Создать товар на Rozetka или (режим update) перезаписать уже созданный."""
    job = get(key)
    with _lock:
        if job.status in BUSY:
            raise RuntimeError("Задача сейчас занята")
        updating = bool(job.target_item_id)
        if not updating and (job.status == "created" or job.created or (_already_created(job.url) and job.mode != "new")):
            raise RuntimeError("Этот товар уже создан на Rozetka")
        d = job.draft()
        if not d:
            raise ValueError("Черновика нет")
        body = build_body(job, d)
        prev, job.status = job.status, "sending"
    try:  # сетевой вызов — без общего замка, чтобы интерфейс не замирал
        if updating:
            item = _update_existing(job, body)
        else:
            item = rozetka_api.create_item(body)
    except Exception:
        job.status = prev
        raise
    job.created = item or {"item_id": None}
    job.status = "created"
    job.save()
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": job.url, "key": job.key,
           "item_id": (item or {}).get("item_id"), "name_ua": d.get("name_ua"), "price": d.get("price"),
           "action": "update" if updating else "create"}
    config.add_history(rec)
    word = "Обновлено" if updating else "Создано"
    job.add_event({"kind": "created", "text": f"{word} на Rozetka: item_id {rec['item_id']}"})
    for w in (item or {}).get("_warnings", []):
        job.add_event({"kind": "warn", "text": w})
    log(f"{job.key}: {word.lower()} на Rozetka, item_id {rec['item_id']}")
    return item


UPDATE_FIELDS = ("name", "name_ua", "producer", "series", "article", "description", "description_ua",
                 "params", "pictures", "docket", "docket_ua", "is_approve", "need_translation")


def _update_existing(job, body):
    """PUT mass-update-basic-data по item_id; цену — /items/mass-update (только если у товара есть rz_item_id)."""
    item_id = job.target_item_id
    det = rozetka_api.item_details(item_id)
    if det is None:
        raise RuntimeError(f"Товара {item_id} больше нет на Rozetka — нажмите «Сделать заново» → «Создать новый»")
    if not body.get("params"):
        raise ValueError("В черновике нет характеристик — обновление стёрло бы их у товара на Rozetka")
    upd = {k: body[k] for k in UPDATE_FIELDS if k in body}
    upd["item_id"] = item_id
    if not det.get("rz_item_id"):
        upd["category_id"] = body.get("category_id")  # категорию Rozetka меняет только у ещё не опубликованных
    rozetka_api.update_item(upd)
    warnings = []
    if det.get("rz_item_id"):
        try:  # основные данные уже записаны — сбой цены не должен выглядеть как «ничего не обновилось»
            rozetka_api.update_price(det["rz_item_id"], body["price"], body.get("stock_quantity"))
        except Exception as e:
            warnings.append(f"Описание обновлено, а цену поменять не удалось: {e} — поправьте в кабинете")
    elif det.get("price") != body["price"]:
        warnings.append(f"Цену ({body['price']} ₴) через API поменять нельзя, пока товар не прошёл модерацию — "
                        f"поменяйте в кабинете (сейчас {det.get('price')} ₴)")
    if det.get("state") is not None and det.get("state") != body.get("state"):
        warnings.append("Состояние товара через API не меняется — поправьте его в кабинете Rozetka")
    return {"item_id": item_id, "updated": True, "_warnings": warnings}
