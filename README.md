# Rozetka Studio

Status: **active** · Windows · `RozetkaStudio.exe` (одним файлом)

Программа для продавца на Rozetka Маркетплейс: вставляешь ссылку на пост поставщика в Telegram,
Codex (ИИ от OpenAI) читает текст и фото, ищет категорию, бренд и характеристики в справочниках
Rozetka и собирает карточку товара. Человек проверяет её, правит и нажимает «Создать на Rozetka».
Во вкладке «Мои товары» видны товары магазина со статусами модерации.

## Как пользоваться

1. Скачать `RozetkaStudio.exe` из [последнего релиза](https://github.com/vladbogun1/rozetka-studio/releases/latest)
   и запустить. Откроется консоль с загрузкой, затем браузер с интерфейсом.
2. **Настройки → Rozetka**: логин и пароль менеджера кабинета продавца (роль «Контент», без 2FA).
   Пароль хранится зашифрованным (Windows DPAPI) в `%APPDATA%\RozetkaStudio\config.json`.
3. **Настройки → Codex**: нужен Codex (приложение из Microsoft Store или `npm i -g @openai/codex`)
   и вход в аккаунт ChatGPT. Кнопка «Войти в Codex» откроет вход.
4. **Настройки → Цена**: наценка (% или грн), округление, текст про доставку, гарантия.
5. Вставить ссылку `https://t.me/канал/1234` → «Сделать карточку».

Создать товар в программе можно только кнопкой с подтверждением. У Codex этой команды нет,
писать он может только в папку задачи. Но у него есть сеть (она нужна для справочников), поэтому
программа рассчитана на посты знакомых поставщиков, а не на любые ссылки из интернета.

## Обновления

При запуске программа проверяет последний GitHub Release. Если версия новее, она скачивает exe,
сверяет SHA-256, подменяет себя и перезапускается. Ещё есть кнопка в «Настройках».

Выпуск новой версии:
1. Поднять `VERSION` в `studio/updater.py`.
2. `git tag vX.Y.Z && git push --tags`. GitHub Actions (`.github/workflows/release.yml`)
   соберёт exe и выложит релиз с `RozetkaStudio.exe` и `RozetkaStudio.exe.sha256`.

## Разработка

```powershell
python run.py                 # из исходников, Python 3.12+, без зависимостей
.\build.ps1                   # dist\RozetkaStudio.exe (venv + PyInstaller)
RozetkaStudio.exe lookup categories title=Ноутбуки   # справочники Rozetka (так их зовёт Codex)
```

Переменные окружения: `RS_HOME` задаёт папку данных (по умолчанию `%APPDATA%\RozetkaStudio`),
`RS_DEV_ENV` задаёт путь к `.env` с `ROZETKA_USERNAME`/`ROZETKA_PASSWORD`, только для разработки.

Устройство: `studio/main.py` (консоль), `server.py` (HTTP на 127.0.0.1), `jobs.py` (задачи),
`codex_runner.py` (`codex exec --json`), `prompt.py` (задание и стиль карточек), `rozetka_api.py`,
`telegram.py`, `updater.py`, `web/` (интерфейс без фреймворков).
