"""Список моделей, которые знает сам Codex: `codex debug models` (JSON с полем slug и visibility).

Не зашиваем имена в программу: набор моделей Codex меняет сам. Результат кэшируем на 10 минут,
а при ошибке отдаём понятную причину, чтобы интерфейс мог показать её вместо пустого списка.
"""
import json
import subprocess
import time

from . import codex_runner

_cache = {"path": None, "at": 0, "models": None}


def _parse(raw):
    data = json.loads(raw)
    items = data.get("models", []) if isinstance(data, dict) else data
    out = []
    for m in items:
        if not isinstance(m, dict) or not m.get("slug"):
            continue
        if m.get("visibility", "list") != "list":  # скрытые модели Codex не предлагаем
            continue
        out.append({"slug": m["slug"], "name": m.get("display_name") or m["slug"],
                    "note": (m.get("description") or "").strip()})
    return out


def list_models(cfg):
    path = codex_runner.find_codex(cfg)
    if not path:
        raise RuntimeError("Codex не найден — укажите путь к codex.exe в настройках")
    fresh = _cache["path"] == path and _cache["models"] is not None and time.time() - _cache["at"] < 600
    if fresh:
        return _cache["models"]
    try:
        out = subprocess.run([path, "debug", "models"], capture_output=True, text=True, timeout=60,
                             creationflags=codex_runner.NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"Codex не ответил: {e}") from e
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout or "codex debug models завершился с ошибкой").strip()[:300])
    try:
        models = _parse(out.stdout)
    except ValueError as e:
        raise RuntimeError("Codex вернул непонятный список моделей") from e
    if not models:
        raise RuntimeError("Codex не вернул ни одной модели")
    _cache.update(path=path, at=time.time(), models=models)
    return models
