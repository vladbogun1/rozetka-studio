"""Запуск Codex CLI (`codex exec --json`) и разбор его потока событий.

Где берём Codex (по порядку): путь из настроек → codex.exe в PATH → CLI внутри приложения Codex
из Microsoft Store (…\\app\\resources\\codex.exe) → codex.cmd из npm.
Codex работает в песочнице workspace-write с доступом к сети: пишет только в папку товара,
а справочники Rozetka смотрит командой `RozetkaStudio.exe lookup …`.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
NEW_CONSOLE = 0x00000010 if sys.platform == "win32" else 0

_found = {"path": None, "at": 0}


def _store_codex():
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-AppxPackage -Name OpenAI.Codex).InstallLocation"],
            capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
        loc = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else ""
        p = Path(loc) / "app" / "resources" / "codex.exe"
        return str(p) if loc and p.exists() else None
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def find_codex(cfg):
    custom = (cfg.get("codex_path") or "").strip().strip('"')
    if custom:
        return custom if Path(custom).exists() else None
    if _found["path"] and time.time() - _found["at"] < 600 and Path(_found["path"]).exists():
        return _found["path"]
    path = shutil.which("codex.exe") or _store_codex() or shutil.which("codex.cmd") or shutil.which("codex")
    _found.update(path=path, at=time.time())
    return path


def status(cfg):
    """{found, path, version, logged_in, hint}"""
    path = find_codex(cfg)
    if not path:
        return {"found": False, "hint": "Codex не найден. Установите приложение Codex (Microsoft Store) или "
                                         "`npm i -g @openai/codex`, затем войдите в аккаунт ChatGPT."}
    res = {"found": True, "path": path}
    try:
        v = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
                           encoding="utf-8", errors="replace")
        res["version"] = (v.stdout or v.stderr).strip().splitlines()[-1] if (v.stdout or v.stderr).strip() else "?"
        s = subprocess.run([path, "login", "status"], capture_output=True, text=True, timeout=30,
                           creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
        text = (s.stdout + s.stderr).strip()
        res["logged_in"] = s.returncode == 0 and "not logged" not in text.lower()
        res["login_text"] = text.splitlines()[-1] if text else ""
    except (OSError, subprocess.SubprocessError) as e:
        res.update(logged_in=False, error=str(e))
    if not res.get("logged_in"):
        res["hint"] = "Нажмите «Войти в Codex» — откроется окно входа в аккаунт ChatGPT."
    return res


def open_login(cfg):
    path = find_codex(cfg)
    if not path:
        raise RuntimeError("Codex не найден")
    subprocess.Popen([path, "login"], creationflags=NEW_CONSOLE)


class CodexRun:
    """Один запуск Codex. on_event(dict) получает уже упрощённые события."""

    def __init__(self, cfg, workdir: Path, prompt: str, on_event, images=(), resume_thread=None, extra_dirs=()):
        self.cfg, self.workdir, self.prompt = cfg, Path(workdir), prompt
        self.on_event, self.images, self.resume_thread = on_event, list(images), resume_thread
        self.extra_dirs = list(extra_dirs)
        self.proc = None
        self.thread_id = resume_thread
        self.ok = None
        self.usage = None
        self.stderr_tail = []
        self.cancelled = False

    def _cmd(self, path):
        common = ["--json", "--skip-git-repo-check",
                  "-c", 'sandbox_mode="workspace-write"',
                  "-c", "sandbox_workspace_write.network_access=true",
                  "-c", 'approval_policy="never"',
                  "-c", 'web_search="live"']  # поиск официальных фото на сайте производителя
        if self.extra_dirs:
            roots = ", ".join(json.dumps(Path(d).as_posix()) for d in self.extra_dirs)
            common += ["-c", f"sandbox_workspace_write.writable_roots=[{roots}]"]
        if self.cfg.get("codex_model"):
            common += ["-m", self.cfg["codex_model"]]
        for img in self.images:
            common += ["-i", str(img)]
        if self.resume_thread:
            return [path, "exec", "resume", self.resume_thread] + common + ["-"]
        return [path, "exec", "-C", str(self.workdir)] + common + ["-"]

    def run(self):
        """Блокирующий запуск. Возвращает True, если ход Codex завершился успешно."""
        path = find_codex(self.cfg)
        if not path:
            self.on_event({"kind": "error", "text": "Codex не найден — см. вкладку «Настройки»."})
            self.ok = False
            return False
        env = dict(os.environ)
        env.pop("RS_DEV_ENV", None)  # путь к .env с паролем Codex не нужен
        from . import server  # справочники Codex берёт у запущенной программы: пароль и токен ему не нужны
        if server.URL["v"]:
            env["RS_STUDIO_URL"] = server.URL["v"]
        env["PYTHONUTF8"] = "1"
        for k in [k for k in env if k.startswith("_PYI_") or k.startswith("_MEI")]:
            env.pop(k)  # служебные переменные PyInstaller этого процесса Codex и его командам не нужны
        self.on_event({"kind": "status", "text": "Codex запускается…"})
        try:
            self.proc = subprocess.Popen(self._cmd(path), cwd=str(self.workdir), stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                         creationflags=NO_WINDOW)
        except OSError as e:
            self.on_event({"kind": "error", "text": f"Не удалось запустить Codex: {e}"})
            self.ok = False
            return False
        threading.Thread(target=self._read_stderr, daemon=True).start()
        try:
            self.proc.stdin.write(self.prompt.encode("utf-8"))
            self.proc.stdin.close()
        except OSError:
            pass
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            self._handle(ev)
        self.proc.wait()
        if self.cancelled:
            self.on_event({"kind": "error", "text": "Остановлено."})
            self.ok = False
        elif self.ok is None:
            tail = " ".join(self.stderr_tail[-3:])
            hint = " Похоже, истёк вход в Codex — «Настройки» → «Войти в Codex»." if "401" in tail or "auth" in tail.lower() else ""
            self.on_event({"kind": "error", "text": f"Codex завершился без результата (код {self.proc.returncode}).{hint}",
                           "detail": tail[-1500:]})
            self.ok = False
        return bool(self.ok)

    def cancel(self):
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True,
                               creationflags=NO_WINDOW)
            else:
                self.proc.kill()

    def _read_stderr(self):
        for raw in self.proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                self.stderr_tail.append(line[:500])
                del self.stderr_tail[:-40]

    def _handle(self, ev):
        t = ev.get("type")
        if t == "thread.started":
            self.thread_id = ev.get("thread_id") or self.thread_id
            self.on_event({"kind": "status", "text": "Codex думает…", "thread_id": self.thread_id})
        elif t == "turn.completed":
            self.usage = ev.get("usage")
            self.ok = True
            self.on_event({"kind": "usage", "usage": self.usage})
        elif t == "turn.failed":
            self.ok = False
            err = (ev.get("error") or {}).get("message") or "ход не удался"
            self.on_event({"kind": "error", "text": "Codex: " + err})
        elif t == "error":
            self.on_event({"kind": "warn", "text": ev.get("message") or "ошибка Codex"})
        elif t and t.startswith("item."):
            item = ev.get("item") or {}
            self._item(item, done=(t == "item.completed"))

    def _item(self, item, done):
        it, iid = item.get("type"), item.get("id")
        if it == "agent_message":
            self.on_event({"kind": "message", "id": iid, "text": item.get("text", ""), "done": done})
        elif it == "reasoning":
            self.on_event({"kind": "reasoning", "id": iid, "text": item.get("text", ""), "done": done})
        elif it == "command_execution":
            self.on_event({"kind": "command", "id": iid, "command": _short_cmd(item.get("command", "")),
                           "output": (item.get("aggregated_output") or "")[-6000:],
                           "exit_code": item.get("exit_code"), "status": item.get("status"), "done": done})
        elif it == "file_change":
            self.on_event({"kind": "file", "id": iid, "changes": item.get("changes"), "done": done})
        elif it == "todo_list":
            self.on_event({"kind": "todo", "id": iid, "items": item.get("items"), "done": done})
        elif it == "web_search":
            self.on_event({"kind": "search", "id": iid, "query": item.get("query"), "done": done})
        elif it == "error":
            self.on_event({"kind": "warn", "id": iid, "text": item.get("message", "")})


def _short_cmd(cmd):
    """Убрать обёртку `powershell.exe -Command '…'`, чтобы в ленте была сама команда."""
    c = cmd.strip()
    low = c.lower()
    if "powershell" in low and "-command" in low:
        c = c[low.index("-command") + len("-command"):].strip()
        if len(c) >= 2 and c[0] == c[-1] and c[0] in "'\"":
            c = c[1:-1]
    return c
