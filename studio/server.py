"""Локальный веб-сервер интерфейса (только 127.0.0.1).

Защита от чужих страниц в браузере: Host должен быть локальным, а все POST — с заголовком X-Studio.
"""
import json
import mimetypes
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import codex_models, codex_runner, config, hotline, icecat, jobs, photos, rozetka_api, scheduler, updater

if getattr(sys, "frozen", False):
    WEB = Path(sys._MEIPASS) / "studio" / "web"
else:
    WEB = Path(__file__).resolve().parent / "web"

VERSION = updater.VERSION
_update = {"info": None, "at": 0, "installing": False}


def update_info(refresh=False):
    import time
    if refresh or _update["info"] is None or time.time() - _update["at"] > 6 * 3600:
        _update.update(info=updater.check(), at=time.time())
    return dict(_update["info"], installing=_update["installing"])


def _install_update():
    info = update_info(refresh=True)
    _update["installing"] = True
    try:
        exe = updater.install(info)
        jobs.log(f"Обновлено до {info.get('latest')} — перезапуск")
        updater.restart(exe)
    except Exception as e:
        _update["installing"] = False
        _update["info"] = dict(info, error=str(e))
        jobs.log(f"Обновление не удалось: {e}")
_codex_cache = {"data": None}


def _codex_status(refresh=False):
    if refresh or _codex_cache["data"] is None:
        _codex_cache["data"] = codex_runner.status(config.load())
    return _codex_cache["data"]


class Handler(BaseHTTPRequestHandler):
    server_version = "RozetkaStudio"

    def log_message(self, *a):
        pass

    # --- ответы ---
    def _send(self, code, data, ctype="application/json; charset=utf-8"):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, data=None):
        self._send(200, {"ok": True, **(data or {})})

    def _err(self, msg, code=400, **extra):
        self._send(code, {"ok": False, "error": str(msg), **extra})

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 5_000_000:
            raise ValueError("Слишком большой запрос")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    # --- GET ---
    def do_GET(self):
        if not self._host_ok():
            return self._err("forbidden", 403)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path
        try:
            if p == "/api/ping":
                return self._ok({"app": "rozetka-studio", "version": VERSION})
            if p == "/api/state":
                cfg = config.load()
                return self._ok({"settings": config.public(cfg), "jobs": jobs.list_jobs(), "busy": jobs.busy(),
                                 "version": VERSION})
            if p == "/api/codex":
                return self._ok({"codex": _codex_status(q.get("refresh") == "1")})
            if p == "/api/codex-models":  # модели, которые знает сам Codex
                try:
                    return self._ok({"models": codex_models.list_models(config.load())})
                except RuntimeError as e:
                    return self._ok({"models": [], "error": str(e)})
            if p == "/api/job":
                j = jobs.get(q["key"])
                since = int(q.get("since") or 0)
                return self._ok({"job": j.meta(), "post": j.post, "events": j.events[since:],
                                 "draft": j.draft() if q.get("draft") == "1" else None, "busy": jobs.busy()})
            if p == "/api/goods":
                data = rozetka_api.goods(int(q.get("page") or 1), int(q.get("pageSize") or 50), q.get("status") or "all")
                return self._ok(data)
            if p == "/api/update":
                return self._ok({"update": update_info(q.get("refresh") == "1")})
            if p == "/api/history":
                return self._ok({"history": config.read_history()[::-1]})
            if p.startswith("/work/"):
                return self._file_from_work(p)
            return self._static(p)
        except KeyError as e:
            return self._err(e.args[0] if e.args else "не найдено", 404)
        except rozetka_api.RozetkaError as e:
            return self._err(e, 502)
        except Exception as e:
            return self._err(e, 500)

    def _static(self, p):
        rel = "index.html" if p in ("/", "") else unquote(p.lstrip("/"))
        f = (WEB / rel).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            return self._err("не найдено", 404)
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def _file_from_work(self, p):
        parts = unquote(p).split("/")[2:]
        if len(parts) != 2:
            return self._err("не найдено", 404)
        base = config.WORK.resolve()
        f = (config.WORK / parts[0] / parts[1]).resolve()
        if base not in f.parents or not f.is_file() or f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            return self._err("не найдено", 404)
        self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "image/jpeg")

    # --- POST ---
    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-Studio") != "1":
            return self._err("forbidden", 403)
        p = urlparse(self.path).path
        try:
            b = self._body()
            if p == "/api/settings":
                cfg = config.load()
                for k in ("rozetka_username", "markup_type", "markup_value", "round_to", "round_99", "warranty",
                          "delivery_text", "is_approve", "codex_path", "codex_model", "parallel"):
                    if k in b:
                        cfg[k] = b[k]
                if "parallel" in b:
                    try:
                        cfg["parallel"] = max(1, min(scheduler.MAX_LIMIT, int(b["parallel"])))
                    except (TypeError, ValueError):
                        raise ValueError("Число одновременных постов — от 1 до 4")
                if b.get("rozetka_password"):
                    config.set_password(cfg, b["rozetka_password"])
                config.save(cfg)
                if "rozetka_username" in b or b.get("rozetka_password"):
                    config.TOKEN_FILE.unlink(missing_ok=True)
                if "codex_path" in b:
                    _codex_cache["data"] = None
                if "parallel" in b:
                    scheduler.kick()  # лимит подняли — ждущие посты стартуют сразу
                return self._ok({"settings": config.public(cfg)})
            if p == "/api/rozetka/login":
                return self._ok({"market": rozetka_api.login()})
            if p == "/api/codex/login":
                codex_runner.open_login(config.load())
                _codex_cache["data"] = None
                return self._ok()
            if p == "/api/start":
                j = jobs.start(b.get("url", ""), fresh=bool(b.get("fresh")), cond=b.get("condition"),
                               mode=b.get("mode"))
                return self._ok({"key": j.key})
            if p == "/api/condition":
                refining = jobs.set_condition(b["key"], b.get("condition"), b.get("draft"))
                return self._ok({"refining": refining})
            if p == "/api/refine":
                jobs.refine(b["key"], (b.get("text") or "").strip() or "проверь карточку ещё раз")
                return self._ok()
            if p == "/api/delete":
                jobs.delete(b["key"])
                return self._ok()
            if p == "/api/cancel":
                jobs.cancel(b["key"])
                return self._ok()
            if p == "/api/draft":
                return self._ok({"draft": jobs.save_draft(b["key"], b["draft"])})
            if p == "/api/check":
                return self._ok(jobs.check(b["key"]))
            if p == "/api/send":
                return self._ok({"item": jobs.send(b["key"])})
            if p == "/api/update/install":
                if jobs.busy():
                    raise RuntimeError("Сначала дождитесь, пока Codex закончит")
                threading.Thread(target=_install_update, daemon=True).start()
                return self._ok()
            if p == "/api/lookup":
                # ошибки справочников — с кодом 200: PowerShell 5.1 теряет тело ответа с ошибкой,
                # и Codex увидел бы пустую строку вместо причины
                params = b.get("params") or {}
                if b["kind"] == "photos":  # фото модели из каталога Hotline — основной источник
                    try:
                        return self._ok({"rows": hotline.find(params.get("query"))})
                    except (ValueError, RuntimeError) as e:
                        return self._err(f"{e}. Попробуй страницу производителя: page url=…", 200)
                if b["kind"] == "icecat":  # официальные фото по бренду и артикулу — запасной международный каталог
                    try:
                        mpns = [m for m in re.split(r"[,;\s]+", params.get("mpn") or "") if m]
                        return self._ok({"rows": icecat.find(params.get("brand"), mpns)})
                    except (ValueError, RuntimeError) as e:
                        return self._err(f"{e}. Попробуй страницу производителя: page url=…", 200)
                if b["kind"] == "page":  # картинки со страницы производителя (у Codex в песочнице HTTPS не работает)
                    try:
                        return self._ok({"rows": photos.page_images(params.get("url"))})
                    except (ValueError, RuntimeError) as e:
                        return self._err(f"{e}. Попробуй другую официальную страницу этой модели", 200)
                try:
                    return self._ok({"rows": rozetka_api.lookup(b["kind"], params)})
                except (rozetka_api.RozetkaError, ValueError, KeyError) as e:
                    return self._err(e, 200)
            return self._err("не найдено", 404)
        except jobs.AlreadyCreated as e:
            return self._err(e, 409, already=e.info)
        except rozetka_api.RozetkaError as e:
            return self._err(e, 502, details=e.details)
        except (ValueError, RuntimeError, KeyError) as e:
            return self._err(e.args[0] if e.args else e, 400)
        except Exception as e:
            return self._err(e, 500)


URL = {"v": None}  # адрес запущенного сервера — его получает Codex для справочников


def serve(port):
    URL["v"] = f"http://127.0.0.1:{port}"
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
