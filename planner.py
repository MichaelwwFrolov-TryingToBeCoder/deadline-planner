"""Локальный планировщик учебных заданий на Python и SQLite."""

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
MOSCOW = timezone(timedelta(hours=3), "MSK")
MAX_BODY = 8192
PRIORITIES = {"high": 0, "normal": 1, "low": 2}
TASK_ROUTE = re.compile(r"/api/tasks/([1-9][0-9]{0,17})(/completed)?")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/planner.js": ("planner.js", "text/javascript; charset=utf-8"),
}


def local_date() -> date:
    return datetime.now(MOSCOW).date()


@contextmanager
def database(path: Path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with database(path) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            subject TEXT NOT NULL,
            due_date TEXT NOT NULL,
            priority TEXT NOT NULL CHECK (priority IN ('high', 'normal', 'low')),
            completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1))
        )""")


def validated_task(data: dict) -> tuple[str, str, str, str]:
    title = data.get("title")
    subject = data.get("subject")
    due_date = data.get("due_date")
    priority = data.get("priority")

    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100:
        raise ValueError("Введите название задания длиной от 1 до 100 символов.")
    if not isinstance(subject, str) or not 1 <= len(subject.strip()) <= 60:
        raise ValueError("Введите название предмета длиной от 1 до 60 символов.")
    if not isinstance(due_date, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due_date):
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД.")
    try:
        date.fromisoformat(due_date)
    except ValueError:
        raise ValueError("Укажите существующую календарную дату.") from None
    if not isinstance(priority, str) or priority not in PRIORITIES:
        raise ValueError("Выберите допустимый приоритет.")
    return title.strip(), subject.strip(), due_date, priority


def sorted_tasks(rows: list[sqlite3.Row]) -> list[dict]:
    tasks = [dict(row) for row in rows]
    for task in tasks:
        task["completed"] = bool(task["completed"])
    return sorted(
        tasks,
        key=lambda task: (
            task["completed"], task["due_date"], PRIORITIES[task["priority"]], -task["id"]
        ),
    )


class PlannerServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], db_path: Path):
        initialize(db_path)
        self.db_path = db_path
        super().__init__(address, PlannerHandler)


class PlannerHandler(BaseHTTPRequestHandler):
    server: PlannerServer

    def send_content(self, status: int, content: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def respond(self, status: int, data: dict) -> None:
        content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_content(status, content, "application/json; charset=utf-8")

    def read_json(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Тело запроса должно быть в формате JSON.")
        size = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,6}", size) or not 0 < int(size) <= MAX_BODY:
            raise ValueError("Запрос пуст или превышает допустимый размер.")
        try:
            value = json.loads(self.rfile.read(int(size)).decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            raise ValueError("Не удалось прочитать JSON.") from None
        if not isinstance(value, dict):
            raise ValueError("Ожидался JSON-объект.")
        return value

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path in STATIC:
            name, content_type = STATIC[path]
            self.send_content(200, (ROOT / "static" / name).read_bytes(), content_type)
        elif path == "/api/tasks":
            with database(self.server.db_path) as connection:
                tasks = sorted_tasks(connection.execute("SELECT * FROM tasks").fetchall())
            self.respond(200, {"tasks": tasks, "today": local_date().isoformat()})
        else:
            self.respond(404, {"error": "Страница не найдена."})

    def do_POST(self) -> None:
        self.mutate("POST")

    def do_PUT(self) -> None:
        self.mutate("PUT")

    def do_DELETE(self) -> None:
        self.mutate("DELETE")

    def mutate(self, method: str) -> None:
        path = urlsplit(self.path).path
        match = TASK_ROUTE.fullmatch(path)
        creating = method == "POST" and path == "/api/tasks"
        updating = method == "PUT" and match is not None
        deleting = method == "DELETE" and match is not None and not match[2]
        if not (creating or updating or deleting):
            self.respond(404, {"error": "Действие не найдено."})
            return

        # Все изменения принимают JSON, поэтому обычная форма с другого сайта
        # не может вызвать их напрямую через браузер.
        try:
            data = self.read_json()
            task_id = int(match[1]) if match else None
            with database(self.server.db_path) as connection:
                if creating:
                    result = connection.execute(
                        "INSERT INTO tasks (title, subject, due_date, priority) VALUES (?, ?, ?, ?)",
                        validated_task(data),
                    )
                    task_id = result.lastrowid
                elif deleting:
                    result = connection.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
                elif match[2]:
                    if not isinstance(data.get("completed"), bool):
                        raise ValueError("Укажите статус выполнения.")
                    result = connection.execute(
                        "UPDATE tasks SET completed = ? WHERE id = ?", (data["completed"], task_id)
                    )
                else:
                    result = connection.execute(
                        "UPDATE tasks SET title = ?, subject = ?, due_date = ?, priority = ? WHERE id = ?",
                        (*validated_task(data), task_id),
                    )
        except ValueError as error:
            self.respond(400, {"error": str(error)})
            return

        if result.rowcount == 0:
            self.respond(404, {"error": "Задание не найдено."})
            return
        self.respond(201 if creating else 200, {"id": task_id})


def main() -> None:
    bind = os.getenv("PLANNER_BIND", "127.0.0.1")
    port = int(os.getenv("PLANNER_PORT", "8000"))
    db_path = Path(os.getenv("PLANNER_DB", str(ROOT / "data" / "planner.sqlite3")))
    with PlannerServer((bind, port), db_path) as server:
        print(f"Deadline Planner: http://{bind}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
