"""Тексты заданий для Codex."""
import sys
import threading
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
        tmp = dst.with_name(f"lookup.{threading.get_ident()}.tmp")  # несколько задач стартуют одновременно
        tmp.write_bytes(src.read_bytes())
        try:
            tmp.replace(dst)
        except PermissionError:  # другой поток как раз положил тот же файл
            tmp.unlink(missing_ok=True)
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
  "_photo_urls": ["https://psref.lenovo.com/syspool/Sys/Image/Legion/Legion_Pro_5_16IRX9/Legion_Pro_5_16IRX9_CT1_01.png"],
  "pictures": [{"file": "photo-1.jpg"}, {"file": "photo-2.jpg"}],
  "params": [
    {"id": 20862, "title": "Процесор", "type": "ComboBox", "value": [{"id": 4614825, "value": "24-ядерний Intel Core i9-14900HX (2.2 - 5.8 ГГц)"}]},
    {"id": 72944, "title": "Глибина в упаковці", "type": "Decimal", "value": 30.5},
    {"id": 20873, "title": "Комплект постачання", "type": "TextArea", "value": "по-русски", "value_ua": "українською"}
  ],
  "description_ua": "<p>…</p><ul><li>…</li></ul>",
  "description": "<p>…</p><ul><li>…</li></ul>"
}"""


def first_run(post, cfg, cond=None):
    from . import condition
    c = condition.CONDITIONS.get(cond) or condition.CONDITIONS["used"]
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
Python может не быть установлен — команды пиши на PowerShell. Интернет-страницы открывай не сам, а командой page (п. 8).

СОСТОЯНИЕ ТОВАРА выбрал человек: {c['label']}. Опирайся на это, а не на догадки по посту.

ЧТО СДЕЛАТЬ:
1. Подбери самую точную конечную категорию (смотри path). Найди производителя; если его нет — {{"id": 0, "title": "Имя"}}.
2. Возьми характеристики категории и заполни все, что точно следуют из поста или фото. Для List/ListValues/ComboBox/
   CheckBoxGroup/CheckBoxGroupValues — только id и value из справочника values. Integer/Decimal — число,
   Text/TextArea/TextInput — строка value (рус.) + value_ua (укр.), CheckBox — true/false.
   Не выдумывай: нет данных или нет подходящего значения — пропусти и упомяни в _doubts.
3. Название name_ua (укр.) и name (рус.) — строго в стиле магазина, через « / », без кода/артикула товара,
   без эмодзи, без слов «б/у»/«відновлений»/«уцінка» — хвост состояния к названию допишет программа. Образец для ноутбука:
   «Ігровий ноутбук MSI Thin 15 / Intel Core i5-12450H / 16 GB DDR4 / SSD 512 GB / NVIDIA GeForce RTX 2050 4 GB / 15.6" Full HD IPS 144 Hz»
   (тип+бренд+модель / процессор / ОЗУ+тип / накопитель / видеокарта+память / диагональ, разрешение, матрица, частота).
   «Ігровий ноутбук» — только для игровых, иначе просто «Ноутбук». Для других товаров — по той же логике.
4. Описание description_ua (укр.) и description (рус.) — продающий текст для маркетплейса: какой он классный и топовый.
   Простой HTML (<p>, <ul><li>, <b>, <br>), эмодзи можно и нужно. Структура как у магазина:
   <p>🔥 <b>ASUS ROG Strix G18 — ПОТУЖНІСТЬ БЕЗ КОМПРОМІСІВ!</b></p>
   <p>🚀 1–2 предложения: для кого и чем впечатляет.</p>
   <p>⭐ <b>Переваги ноутбука:</b></p>
   <ul><li>⚡ <b>Процессор</b> — чем хорош на практике</li><li>🎮 <b>Видеокарта</b> — …</li><li>🖥️ <b>Экран</b> — …</li>…</ul>
   затем короткий блок «Характеристики» списком, потом абзац <p><b>Стан</b> — …</p> под выбранное состояние —
   {c['prompt']}, и абзац <p><b>Комплект</b> — …</p>.
   ВЫРЕЖИ всё про поставщика: контакты, @ники, телефоны, название канала, адреса, самовывоз, способы оплаты,
   рассрочку, trade-in, выкуп, дропшиппинг, допуслуги и их цены.
5. state не ставь — его ставит программа по выбранному состоянию. stock_quantity: сколько указано в посте, иначе 1.
6. {warranty_rule}
7. Цену НЕ ставь: в "_supplier_price" — цена из поста целым числом в гривнах (null, если цены нет). Цену посчитает программа.
8. ФОТО. Хорошие фото именно этой модели берём так (в твоей песочнице HTTPS не работает — curl/Invoke-WebRequest
   не используй, страницы открывает программа):
   а) СНАЧАЛА каталог Hotline — самый стабильный источник: команда
        {lk} photos <бренд> <серия> <модельный код>     (например: {lk} photos MSI Thin 15 B12UCX)
      Вернёт товары с полями title, match и images. match=exact — модель та же, бери её фото (4–8 штук, лучшее
      первым). match=near — только похожий товар: бери его фото ТОЛЬКО если это тот же корпус и та же серия
      (Thin 15 B13VE ≈ Thin 15 B12UCX — можно; Legion Pro 5 вместо Legion 5 — нельзя). Если пусто — повтори
      с более коротким запросом (бренд + серия); не больше 3 вызовов.
   б) Если у Hotline нет подходящей модели (пусто или нет exact), а у товаров из ответа Hotline есть артикулы
      (поле mpn) либо артикул указан в посте — международный каталог Icecat с официальными фото:
        {lk} icecat brand=MSI mpn=B13VE-3431XRO,9S7-16R831-3431     (бренд как у производителя: MSI, ASUS, Lenovo,
      Acer, HP, Dell; артикулы через запятую, до 5). Фото из Icecat — тот же корпус, что и найденный по артикулу.
   в) Только если ни Hotline, ни Icecat не дали подходящих фото — официальный сайт производителя (asus.com, msi.com, acer.com,
      hp.com, dell.com, lenovo.com, apple.com и т.п.): найди поиском страницу модели и получи картинки командой
        {lk} page url=https://сайт/страница-модели
      Выбирай 4–8 прямых ссылок на крупные фото товара (лучше на белом фоне: спереди, сбоку, сзади, клавиатура,
      порты) нужного цвета; без баннеров, иконок, логотипов, фото другой модели. Страница не открылась или
      фото на ней нет — попробуй другую официальную страницу этой модели.
   Подсказка для Lenovo: psref.lenovo.com собирает фото скриптом, но адреса у них постоянные:
   https://psref.lenovo.com/syspool/Sys/Image/<Семейство>/<Модель>/<Модель>_CT1_01.png … _CT1_08.png
   (пример: Legion/Legion_Pro_5_16IRX10/Legion_Pro_5_16IRX10_CT1_01.png; CT1, CT2 — разные цвета).
   Список — в "_photo_urls" (лучшее первым). Сам ссылки не скачивай и не проверяй — программа скачает и отбросит
   битые. Не трать на поиск больше ~8 шагов; не нашёл — "_photo_urls": [] и строка в _doubts.
   pictures — запасной вариант: фото из поста по именам файлов (лучшее первым), без чужих/рекламных картинок.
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
Фото модели из каталога Hotline: {lk} photos <бренд серия код>; из Icecat: {lk} icecat brand=… mpn=…; со страницы производителя: {lk} page url=… (HTTPS напрямую в песочнице не работает).
Не трогай поля price, _price_manual, _supplier_price, is_approve, state, _condition и поля на _photo.
Хвост состояния в названии («- Б/В», «ВІДНОВЛЕННИЙ - Refurbished», «- Уцінка») допишет программа — не убирай и не дублируй.
Новые официальные фото можно добавить ссылками в "_photo_urls". Перепиши draft.json целиком и в 1–3 строках скажи, что изменил.
"""
