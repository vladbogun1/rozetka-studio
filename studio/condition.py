"""Состояние товара (Б/В, восстановленный, уценка, новый) — выбирает человек, а не Codex.

Хвост названия ставит программа: так смена состояния срабатывает сразу и одинаково у всех товаров
(стиль взят из уже заведённых товаров магазина: «… - Б/В», «… ВІДНОВЛЕННИЙ - Refurbished», «… - Уцінка»).
Новое состояние — одна запись в CONDITIONS.
"""
import re

CONDITIONS = {
    "used":     {"state": 0, "label": "Б/В", "ua": " - Б/В", "ru": " - Б/У",
                 "prompt": "б/у (Б/В): «Стан — Вживаний, …» — честно и позитивно, по фото и тексту поста"},
    "refurb":   {"state": 2, "label": "Відновлений", "ua": " ВІДНОВЛЕННИЙ - Refurbished",
                 "ru": " ВОССТАНОВЛЕННЫЙ - Refurbished",
                 "prompt": "восстановленный (Refurbished): «Стан — Відновлений (Refurbished), …» — что это значит для покупателя"},
    "markdown": {"state": 3, "label": "Уцінка", "ua": " - Уцінка", "ru": " - Уценка",
                 "prompt": "уценка: «Стан — Уцінка: …» — какой дефект и что всё работает; заполни docket_ua и docket "
                           "(1 короткое предложение про дефект)"},
    "new":      {"state": 1, "label": "Новий", "ua": "", "ru": "", "prompt": "новый: «Стан — Новий, …»"},
}
DOCKET_DEFAULT = {"docket_ua": "Мінімальні сліди користування", "docket": "Минимальные следы использования"}

# все известные хвосты, включая старые варианты («- Refurbished» без «ВІДНОВЛЕННИЙ»), чтобы смена не копила их
_TAILS = sorted({c[l].strip() for c in CONDITIONS.values() for l in ("ua", "ru") if c[l]}
                | {"- Refurbished", "- Б/В", "- Б/У", "- Уцінка", "- Уценка", "ВІДНОВЛЕННИЙ", "ВОССТАНОВЛЕННЫЙ"},
                key=len, reverse=True)
_TAIL_RE = re.compile(r"(\s*(" + "|".join(re.escape(t) for t in _TAILS) + r"))+\s*$", re.IGNORECASE)


def get(code):
    if code not in CONDITIONS:
        raise ValueError("Выберите состояние товара: Б/В, Відновлений, Уцінка или Новий")
    return CONDITIONS[code]


def from_state(state):
    return next((k for k, c in CONDITIONS.items() if c["state"] == state), None)


def strip_tail(name):
    return _TAIL_RE.sub("", name or "").rstrip()


def apply(d, code):
    """Проставить state, хвосты названий и (для уценки) короткий опис дефекта."""
    c = get(code)
    d["_condition"] = code
    d["state"] = c["state"]
    for key, lang in (("name_ua", "ua"), ("name", "ru")):
        if d.get(key):
            d[key] = strip_tail(d[key]) + c[lang]
    if code == "markdown":
        for k, v in DOCKET_DEFAULT.items():
            if not (d.get(k) or "").strip():
                d[k] = v
    else:
        d.pop("docket", None)
        d.pop("docket_ua", None)
    return d
