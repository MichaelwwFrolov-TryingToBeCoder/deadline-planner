import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from http_adapter import dispatch
from planner import initialize, local_date


TASK = {
    "title": "Подготовить отчёт",
    "subject": "Промпт-инжиниринг",
    "due_date": "2026-12-11",
    "priority": "high",
}


class PlannerTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.db = Path(scratch.name) / "planner.sqlite3"
        initialize(self.db)
        self.enterContext(redirect_stderr(StringIO()))

    def call(self, path, method="GET", data=None, content_type="application/json"):
        body = json.dumps(data).encode() if data is not None else b""
        status, _, response = dispatch(self.db, path, method, body, content_type)
        return status, json.loads(response)

    def add_task(self, **fields):
        status, response = self.call("/api/tasks", "POST", {**TASK, **fields})
        self.assertEqual(status, 201)
        return response["id"]

    def listed_tasks(self):
        status, response = self.call("/api/tasks")
        self.assertEqual(status, 200)
        return response["tasks"]

    def test_existing_frontend_files_are_served(self):
        for path, snippet in (("/", b"<html"), ("/styles.css", b".sidebar"), ("/planner.js", b"refresh()")):
            with self.subTest(path=path):
                status, _, response = dispatch(self.db, path)
                self.assertEqual(status, 200)
                self.assertIn(snippet, response)

    def test_empty_database_and_server_date(self):
        status, payload = self.call("/api/tasks")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"today": local_date().isoformat(), "tasks": []})

    def test_create_and_update(self):
        task_id = self.add_task(title="  Подготовить отчёт  ")
        self.assertEqual(self.listed_tasks()[0], {"id": task_id, "completed": False, **TASK})
        edited = {**TASK, "subject": "Информатика", "due_date": "2026-12-12"}
        self.assertEqual(self.call(f"/api/tasks/{task_id}", "PUT", edited)[0], 200)
        self.assertEqual(self.listed_tasks()[0], {"id": task_id, "completed": False, **edited})

    def test_toggle_completed_twice_and_reopen(self):
        task_id = self.add_task()
        path = f"/api/tasks/{task_id}/completed"
        for value in (True, True, False):
            self.assertEqual(self.call(path, "PUT", {"completed": value})[0], 200)
            self.assertIs(self.listed_tasks()[0]["completed"], value)

    def test_sort_by_completion_date_priority(self):
        low = self.add_task(priority="low")
        early = self.add_task(due_date="2026-12-01", priority="low")
        high = self.add_task()
        done = self.add_task(due_date="2026-11-01")
        self.call(f"/api/tasks/{done}/completed", "PUT", {"completed": True})
        self.assertEqual([task["id"] for task in self.listed_tasks()], [early, high, low, done])

    def test_delete_and_missing_id(self):
        task_id = self.add_task()
        path = f"/api/tasks/{task_id}"
        self.assertEqual(self.call(path, "DELETE", {})[0], 200)
        self.assertEqual(self.listed_tasks(), [])
        self.assertEqual(self.call(path, "DELETE", {})[0], 404)
        self.assertEqual(self.call(path, "PUT", TASK)[0], 404)

    def test_invalid_input_is_rejected(self):
        for edits in (
            {"title": "   "}, {"title": "а" * 101}, {"subject": 4},
            {"due_date": "20261211"}, {"due_date": "2026-02-29"},
            {"priority": []}, {"priority": "urgent"},
        ):
            with self.subTest(edits=edits):
                self.assertEqual(self.call("/api/tasks", "POST", {**TASK, **edits})[0], 400)
        self.assertEqual(self.listed_tasks(), [])

    def test_rejects_non_json_and_non_object(self):
        self.assertEqual(self.call("/api/tasks", "POST", TASK, "text/plain")[0], 400)
        self.assertEqual(self.call("/api/tasks", "POST", [TASK])[0], 400)

    def test_storage_after_reinitializing_database(self):
        task_id = self.add_task()
        self.call(f"/api/tasks/{task_id}/completed", "PUT", {"completed": True})
        initialize(self.db)
        self.assertEqual(self.listed_tasks()[0], {"id": task_id, "completed": True, **TASK})

    def test_concurrent_additions(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            ids = list(executor.map(lambda value: self.add_task(title=f"Задание {value}"), range(8)))
        self.assertEqual(len(set(ids)), 8)
        self.assertEqual(len(self.listed_tasks()), 8)


if __name__ == "__main__":
    unittest.main()
