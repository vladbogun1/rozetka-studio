"""Точка входа: консоль с загрузкой → сервер → браузер. `lookup …` — справочники Rozetka для Codex."""
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

from . import config, jobs, rozetka_api, server, updater

GREEN = (0, 160, 70)
ESC = "\x1b["


def _vt():
    """Включить цвета и юникод в консоли Windows."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.SetConsoleOutputCP(65001)
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)
        k.SetConsoleTitleW("Rozetka Studio")


def rgb(r, g, b, text):
    return f"{ESC}38;2;{r};{g};{b}m{text}{ESC}0m"


def dim(t):
    return f"{ESC}2m{t}{ESC}0m"


def bold(t):
    return f"{ESC}1m{t}{ESC}0m"


LOGO = [
    "██████   ██████  ███████ ███████ ████████ ██   ██  █████ ",
    "██   ██ ██    ██    ███  ██         ██    ██  ██  ██   ██",
    "██████  ██    ██   ███   █████      ██    █████   ███████",
    "██   ██ ██    ██  ███    ██         ██    ██  ██  ██   ██",
    "██   ██  ██████  ███████ ███████    ██    ██   ██ ██   ██",
]


def banner():
    print()
    for i, line in enumerate(LOGO):
        t = i / (len(LOGO) - 1)
        r, g, b = int(0 + 120 * t), int(200 - 60 * t), int(90 + 120 * t)
        print("   " + rgb(r, g, b, line))
    print("   " + rgb(*GREEN, "━" * 22) + bold("  S T U D I O  ") + rgb(*GREEN, "━" * 19))
    print("   " + dim(f"товары из Telegram → Rozetka · Codex  ·  v{server.VERSION}"))
    print()


SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def step(title, fn):
    """Крутилка, пока выполняется fn(); потом ✓/!/✗ и короткий итог."""
    result, error = {}, {}

    def work():
        try:
            result["v"] = fn()
        except Exception as e:  # покажем в строке шага
            error["e"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    i, started = 0, time.time()
    while t.is_alive():
        bar = "".join("▰" if (j + i // 2) % 8 < 3 else "▱" for j in range(8))
        sys.stdout.write(f"\r   {rgb(*GREEN, SPIN[i % len(SPIN)])}  {title:<26} {rgb(*GREEN, bar)} {dim(f'{time.time() - started:4.1f}s')}  ")
        sys.stdout.flush()
        time.sleep(0.08)
        i += 1
    sys.stdout.write("\r" + " " * 70 + "\r")
    if "e" in error:
        print(f"   {rgb(230, 70, 70, '✗')}  {title:<26} {rgb(230, 120, 120, str(error['e'])[:80])}")
        return None
    v = result.get("v")
    mark, note = (v if isinstance(v, tuple) else (True, v or ""))
    if mark == "restart":
        mark, note = True, f"скачана версия {note[1]}"
    sym = rgb(*GREEN, "✓") if mark is True else rgb(240, 180, 40, "!")
    print(f"   {sym}  {title:<26} {dim(str(note))}")
    return v


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _already_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            return json.loads(r.read()).get("app") == "rozetka-studio"
    except Exception:
        return False


def console_log(msg):
    print(f"   {dim(time.strftime('%H:%M:%S'))}  {msg}")


def _self_update():
    """Проверка релиза на GitHub; если есть новее — скачать, подменить exe и перезапуститься."""
    updater.cleanup_old()
    if not updater.frozen():
        return True, "запуск из исходников — пропускаю"
    info = updater.check()
    if info.get("error"):
        return "warn", info["error"][:70]
    if not info.get("available"):
        return True, f"v{updater.VERSION} — последняя"
    exe = updater.install(info)
    return "restart", (exe, info.get("latest"))


def run_app(open_browser=True):
    _vt()
    os.system("")  # на старых консолях тоже включает ANSI
    banner()
    cfg = config.load()
    port = int(cfg.get("port") or 8765)

    if _already_running(port):
        print(f"   {rgb(*GREEN, '✓')}  Программа уже запущена — открываю браузер")
        webbrowser.open(f"http://127.0.0.1:{port}/")
        time.sleep(1.5)
        return

    upd = step("Обновления", _self_update)
    if isinstance(upd, tuple) and upd[0] == "restart":
        exe, ver = upd[1]
        print(f"\n   {rgb(*GREEN, '↻')}  Установлена версия {ver} — перезапускаюсь…")
        time.sleep(1.2)
        updater.restart(exe, open_browser=open_browser)

    def prepare():
        config.WORK.mkdir(parents=True, exist_ok=True)
        jobs.init()
        return True, f"{len(jobs.list_jobs())} задач · {config.HOME}"

    def codex():
        st = server._codex_status(refresh=True)
        if not st.get("found"):
            return "warn", "не найден — подскажу в браузере"
        if not st.get("logged_in"):
            return "warn", f"{st.get('version', '')} · нужно войти в аккаунт"
        return True, f"{st.get('version', '')} · вход выполнен"

    def rozetka():
        c = config.load()
        if not c.get("rozetka_username") or not c.get("rozetka_password_enc"):
            return "warn", "логин не задан — введите в «Настройках»"
        m = rozetka_api.login()
        right = "можно создавать товары" if m["can_create_items"] else "НЕТ права создавать товары"
        return (True if m["can_create_items"] else "warn"), f"{m['market']} · {right}"

    def start_server():
        nonlocal port
        while not _port_free(port):
            port += 1
        server.serve(port)
        return True, f"http://127.0.0.1:{port}"

    step("Подготовка", prepare)
    step("Codex", codex)
    step("Вход в Rozetka", rozetka)
    if step("Сервер", start_server) is None:
        input("\n   Не удалось запустить сервер. Enter — закрыть.")
        return
    url = f"http://127.0.0.1:{port}/"
    if open_browser:
        step("Браузер", lambda: (webbrowser.open(url), (True, "открыт"))[1])

    print()
    print("   " + rgb(*GREEN, "●") + bold(" Работает. ") + f"Интерфейс: {rgb(120, 200, 255, url)}")
    print("   " + dim("Не закрывайте это окно, пока пользуетесь программой. Ctrl+C — выход."))
    print()
    jobs.log = console_log
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\n   Пока!")


def run_lookup(args):
    """`lookup <categories|producers|series|attributes|values> key=value …` — JSON в stdout (для Codex)."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if not args:
        print("lookup <categories|producers|series|attributes|values> key=value …", file=sys.stderr)
        return 2
    try:
        params = dict(a.split("=", 1) for a in args[1:] if "=" in a)
        studio = os.environ.get("RS_STUDIO_URL")
        if studio:  # из Codex: спрашиваем запущенную программу, у неё есть вход в Rozetka
            req = urllib.request.Request(studio + "/api/lookup", method="POST",
                                         data=json.dumps({"kind": args[0], "params": params}).encode(),
                                         headers={"Content-Type": "application/json", "X-Studio": "1"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    resp = json.loads(r.read())
            except urllib.error.HTTPError as e:
                resp = json.loads(e.read() or b"{}")
            if not resp.get("ok"):
                raise RuntimeError(resp.get("error") or "ошибка программы")
            rows = resp["rows"]
        else:
            rows = rozetka_api.lookup(args[0], params)
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "lookup":
        sys.exit(run_lookup(argv[1:]))
    run_app(open_browser="--no-browser" not in argv)
