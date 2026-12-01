"""Тексты заданий для Codex."""
import sys
from pathlib import Path


def lookup_command():
    """Как Codex вызывает справочники Rozetka: PowerShell-скрипт спрашивает запущенную программу.

    Не exe: в песочнице Codex (режим unelevated) onefile-exe не может распаковаться в %TEMP% → «код 1».
    Скрипт кладём в папку данных — её Codex может читать, а копия в _MEI исчезает с выходом программы.
    """
    from . import config
    src = Path(__file__).resolve().parent / "lookup.ps1"
    dst = config.WORK / "lookup.ps1"
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists() or dst.read_bytes() != src.read_bytes():
        dst.write_bytes(src.read_bytes())
    return f'powershell -NoProfile -ExecutionPolicy Bypass -File "{dst}"'


DRAFT_EXAMPLE = """{
  "_supplier_price": 85000,
  "_doubts": ["что проверить человеку"],
  "name_ua": "Ігровий ноутбук Lenovo Legion Pro 5 / Intel Core i9-14900HX / 32 GB DDR5 / SSD 1 TB / NVIDIA GeForce RTX 5070 8 GB / 16\\" WQXGA IPS 240 Hz",
  "name": "Игровой ноутбук Lenovo Legion Pro 5 / … то же по-русски",
  "category_id": 80004,
  "producer": {"id": 120},
  "series": {"id": 0, "title": "Legion Pro 5"},
  "stock_quantity": 1,
  "state": 0,
  "pictures": [{"file": "photo-1.jpg"}, {"file": "photo-2.jpg"}],
  "params": [
    {"id": 20862, "title": "Процесор", "type": "ComboBox", "value": [{"id": 4614825, "value": "24-ядерний Intel Core i9-14900HX (2.2 - 5.8 ГГц)"}]},
    {"id": 72944, "title": "Глибина в упаковці", "type": "Decimal", "value": 30.5},
    {"id": 20873, "title": "Комплект постачання", "type": "TextArea", "value": "по-русски", "value_ua": "українською"}
  ],
  "description_ua": "<p>…</p><ul><li>…</li></ul>",
  "description": "<p>…</p><ul><li>…</li></ul>"
}"""


def first_run(post, cfg):
    lk = lookup_command()
    warranty = cfg.get("warranty") or ""
    warranty_rule = (f'Гарантию указать характеристикой «Гарантія» — выбери из справочника значение, ближайшее к «{warranty}».'
                     if warranty else "Гарантию НЕ указывать ни в характеристиках, ни в описании (даже если она есть в посте).")
    delivery = (cfg.get("delivery_text") or "").strip()
    delivery_rule = (f'Характеристику «Додатковий текст про доставку» (найди её id в attributes категории) заполни ВСЕГДА ровно этим текстом '
                     f'(value_ua и value одинаковые): «{delivery}». Если такой характеристики в категории нет — добавь этот текст последним абзацем описания.'
                     if delivery else "")
    photos = ", ".join(post["photos"]) or "нет фото"
    return f"""Ты готовишь карточку товара для Rozetka Маркетплейс по посту поставщика из Telegram.
Работай в текущей папке. Отвечай и пиши пояснения по-русски, коротко.

ПОСТ ({post['source']}):
<<<
{post['text']}
>>>
Фото в папке: {photos} (они же приложены картинками — посмотри, что на них).

СПРАВОЧНИКИ ROZETKA — только через эту команду (PowerShell), вывод JSON:
  {lk} categories title=Ноутбуки
  {lk} producers title=Lenovo
  {lk} series category_id=80004 producer_id=120
  {lk} attributes category_id=80004
  {lk} values category_id=80004 attribute_id=20862 title=14900HX
Значения характеристик ищи с title= (часть названия) — иначе списки огромные. Не вызывай одно и то же дважды.
Других способов создавать или менять товары у тебя нет и не нужно.

ЧТО СДЕЛАТЬ:
1. Подбери самую точную конечную категорию (смотри path). Найди производителя; если его нет — {{"id": 0, "title": "Имя"}}.
2. Возьми характеристики категории и заполни все, что точно следуют из поста или фото. Для List/ListValues/ComboBox/
   CheckBoxGroup/CheckBoxGroupValues — только id и value из справочника values. Integer/Decimal — число,
   Text/TextArea/TextInput — строка value (рус.) + value_ua (укр.), CheckBox — true/false.
   Не выдумывай: нет данных или нет подходящего значения — пропусти и упомяни в _doubts.
3. Название name_ua (укр.) и name (рус.) — строго в стиле магазина, через « / », без кода/артикула товара,
   без эмодзи, без слов «б/у» и состояния в названии. Образец для ноутбука:
   «Ігровий ноутбук MSI Thin 15 / Intel Core i5-12450H / 16 GB DDR4 / SSD 512 GB / NVIDIA GeForce RTX 2050 4 GB / 15.6" Full HD IPS 144 Hz»
   (тип+бренд+модель / процессор / ОЗУ+тип / накопитель / видеокарта+память / диагональ, разрешение, матрица, частота).
   «Ігровий ноутбук» — только для игровых, иначе просто «Ноутбук». Для других товаров — по той же логике.
4. Описание description_ua (укр.) и description (рус.) — продающий текст для маркетплейса: какой он классный и топовый.
   Простой HTML (<p>, <ul><li>, <b>, <br>), эмодзи можно и нужно. Структура как у магазина:
   <p>🔥 <b>ASUS ROG Strix G18 — ПОТУЖНІСТЬ БЕЗ КОМПРОМІСІВ!</b></p>
   <p>🚀 1–2 предложения: для кого и чем впечатляет.</p>
   <p>⭐ <b>Переваги ноутбука:</b></p>
   <ul><li>⚡ <b>Процессор</b> — чем хорош на практике</li><li>🎮 <b>Видеокарта</b> — …</li><li>🖥️ <b>Экран</b> — …</li>…</ul>
   затем короткий блок «Характеристики» списком, состояние (для б/у — честно и позитивно) и комплект.
   ВЫРЕЖИ всё про поставщика: контакты, @ники, телефоны, название канала, адреса, самовывоз, способы оплаты,
   рассрочку, trade-in, выкуп, дропшиппинг, допуслуги и их цены.
5. state: 1 новый, 0 б/у, 2 восстановленный, 3 уценка (для 3 ещё docket и docket_ua — что за дефект).
   stock_quantity: для б/у 1, для нового — сколько указано, иначе 1.
6. {warranty_rule}
7. Цену НЕ ставь: в "_supplier_price" — цена из поста целым числом в гривнах (null, если цены нет). Цену посчитает программа.
8. pictures — фото этого товара по именам файлов (порядок: лучшее первым); чужие/рекламные картинки не бери.
9. {delivery_rule}

РЕЗУЛЬТАТ: запиши файл draft.json (UTF-8) в текущей папке, пример формата:
{DRAFT_EXAMPLE}

В конце — 2–5 строк по-русски: что выбрал (категория, производитель, сколько характеристик) и что стоит проверить человеку.
"""


def refine(request):
    lk = lookup_command()
    return f"""Пользователь просит поправить карточку товара: «{request}»

Текущая версия — в draft.json (там могут быть правки пользователя — сохрани их, если просьба их не касается).
Справочники по-прежнему через: {lk} <categories|producers|series|attributes|values> key=value …
Не трогай поля price, _price_manual, _supplier_price и is_approve. Перепиши draft.json целиком и в 1–3 строках скажи, что изменил.
"""
