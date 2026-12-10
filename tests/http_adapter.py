"""Подключение тестов к настоящему HTTP-обработчику через байтовые потоки."""

from http.client import HTTPResponse
from io import BytesIO
from types import SimpleNamespace

from planner import PlannerHandler


class MemoryConnection:
    def __init__(self, data):
        self.request = BytesIO(data)
        self.response = BytesIO()

    def makefile(self, mode, *_):
        if mode == "rb":
            return self.request
        raise ValueError(f"Unsupported mode: {mode}")

    def sendall(self, data):
        self.response.write(data)


def dispatch(db, path, method="GET", body=b"", content_type="application/json"):
    request = (
        f"{method} {path} HTTP/1.1\r\n"
        "Host: localhost\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode() + body
    connection = MemoryConnection(request)
    PlannerHandler(connection, ("127.0.0.1", 0), SimpleNamespace(db_path=db))
    response = HTTPResponse(SimpleNamespace(makefile=lambda *_: connection.response))
    connection.response.seek(0)
    response.begin()
    return response.status, dict(response.getheaders()), response.read()
