import asyncio
import json
from urllib.parse import urlsplit
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException

from app.core.config import settings
from app.core.database import database
from app.modules.admin_module.dependencies import require_admin
from app.modules.telegram_module import handlers


def application():
    app = FastAPI()
    app.include_router(handlers.router, prefix="/api")
    return app


def request(app, target):
    async def invoke():
        received = asyncio.Queue()
        await received.put({"type": "http.request", "body": b"", "more_body": False})
        messages = []

        async def send(message):
            messages.append(message)

        parsed = urlsplit(target)
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": "GET", "scheme": "http", "path": parsed.path,
                 "raw_path": parsed.path.encode(), "query_string": parsed.query.encode(),
                 "root_path": "", "headers": [], "client": ("127.0.0.1", 1234),
                 "server": ("fixture.invalid", 80)}
        await app(scope, received.get, send)
        status = next(m["status"] for m in messages if m["type"] == "http.response.start")
        body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        return status, json.loads(body)

    return asyncio.run(invoke())


def test_capabilities_require_admin():
    assert request(application(), "/api/telegram/drip-capabilities")[0] == 401


@pytest.mark.parametrize("flags", [(False, False, False), (True, False, False), (True, True, True)])
def test_capabilities_are_only_real_boolean_switches(monkeypatch, flags):
    keys = ("broadcast_enabled", "drip_enabled", "taskiq_enabled")
    for key, value in zip(keys, flags):
        monkeypatch.setattr(settings, key, value)
    app = application()
    app.dependency_overrides[require_admin] = lambda: object()
    status, body = request(app, "/api/telegram/drip-capabilities")
    assert status == 200
    assert body == dict(zip(keys, flags))
    assert all(type(v) is bool for v in body.values())


def test_authenticated_list_works_while_delivery_is_off(monkeypatch):
    monkeypatch.setattr(settings, "broadcast_enabled", False)
    monkeypatch.setattr(settings, "drip_enabled", False)
    monkeypatch.setattr(settings, "taskiq_enabled", False)
    service = AsyncMock(return_value=[])
    monkeypatch.setattr(handlers, "list_drip_newsletters_service", service)
    app = application()
    app.dependency_overrides[require_admin] = lambda: object()

    async def session():
        yield object()

    app.dependency_overrides[database.get_session] = session
    status, body = request(app, "/api/telegram/drip-newsletters?page=1&limit=100")
    assert status == 200 and body == []
    assert service.await_args.kwargs["limit"] == 100
    with pytest.raises(HTTPException) as exc:
        asyncio.run(handlers.create_drip_newsletter(None, "{}", None))
    assert exc.value.status_code == 403
