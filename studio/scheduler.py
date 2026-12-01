"""Очередь запусков Codex: одновременно работают не больше N задач, остальные ждут по порядку.

Модуль ничего не знает о товарах: ему дают ключ задачи и функцию, он решает, когда её запустить.
Лимит — настройка «parallel» (1–4): каждый запуск Codex тратит лимиты подписки ChatGPT,
а несколько десятков параллельных ходов быстро упираются в них.
"""
import threading
from collections import deque

DEFAULT_LIMIT = 2
MAX_LIMIT = 4

_lock = threading.Lock()
_running = {}        # key -> CodexRun текущего хода (None, пока Codex ещё не запущен: читаем пост, качаем фото)
_waiting = deque()   # (key, fn) по порядку постановки
_stop = set()        # остановлены до того, как Codex успел запуститься (читали пост)


def limit():
    from . import config
    try:
        n = int(config.load().get("parallel") or DEFAULT_LIMIT)
    except (TypeError, ValueError, OSError):  # настройки заняты/битые — очередь всё равно должна работать
        n = DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, n))


def submit(key, fn):
    """Выполнить fn() в своём потоке, когда освободится место. True — запущено сразу, False — встало в очередь."""
    n = limit()  # читает настройки с диска — до замка
    with _lock:
        if key in _running or any(k == key for k, _ in _waiting):
            raise RuntimeError("Эта задача уже в работе или в очереди")
        now = len(_running) < n
        if now:
            _running[key] = None
        else:
            _waiting.append((key, fn))
    if now:
        _spawn(key, fn)
    return now


def _spawn(key, fn):
    def body():
        try:
            fn()
        finally:
            _finish(key)
    threading.Thread(target=body, daemon=True).start()


def _finish(key):
    with _lock:
        _running.pop(key, None)
        _stop.discard(key)
    kick()


def kick():
    """Запустить ждущих, если есть свободные места (после завершения задачи или увеличения лимита)."""
    start = []
    n = limit()  # читает настройки с диска — до замка
    with _lock:
        while _waiting and len(_running) < n:
            k, f = _waiting.popleft()
            _running[k] = None
            start.append((k, f))
    for k, f in start:
        _spawn(k, f)


def set_run(key, run):
    """Запомнить текущий запуск Codex. False — задачу уже остановили, запускать Codex не надо."""
    with _lock:
        if run is not None and key in _stop:
            return False
        if key in _running:
            _running[key] = run
        return True


def is_active(key):
    with _lock:
        return key in _running


def is_queued(key):
    with _lock:
        return any(k == key for k, _ in _waiting)


def position(key):
    """Место в очереди с 1; None — не в очереди."""
    with _lock:
        for i, (k, _) in enumerate(_waiting, 1):
            if k == key:
                return i
    return None


def dequeue(key):
    """Убрать из очереди ещё не начатую задачу. True — убрали."""
    with _lock:
        for item in list(_waiting):
            if item[0] == key:
                _waiting.remove(item)
                return True
    return False


def cancel(key):
    """Остановить задачу: работающий Codex — сразу, а если Codex ещё не запущен — не дать ему запуститься."""
    with _lock:
        run = _running.get(key)
        if key in _running and run is None:
            _stop.add(key)
    if run:
        run.cancel()


def busy():
    """Есть ли работающие или ждущие задачи (обновлять программу посреди работы нельзя)."""
    with _lock:
        return bool(_running or _waiting)


def counts():
    with _lock:
        return {"running": len(_running), "queued": len(_waiting), "limit": limit()}
