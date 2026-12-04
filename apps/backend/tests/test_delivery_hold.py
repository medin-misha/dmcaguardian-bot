import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from app.modules.rmq_module.services.consumer import RMQConsumerService
from app.modules.rmq_module.services.publisher import rmq_publisher


def test_transient_failure_then_confirmed_hold():
    service=RMQConsumerService(MagicMock())
    reg=SimpleNamespace(queue_name="fixture", handler=AsyncMock(side_effect=ConnectionError()))
    incoming=SimpleNamespace(body=b'{"event":"fixture","source":"fixture","payload":{}}', redelivered=False, ack=AsyncMock(), reject=AsyncMock())
    with patch("asyncio.sleep", AsyncMock()), patch.object(rmq_publisher,"publish",AsyncMock()) as publish:
        asyncio.run(service._handle_message(incoming,reg))
        incoming.reject.assert_awaited_once_with(requeue=True); incoming.ack.assert_not_awaited()
        incoming.redelivered=True
        asyncio.run(service._handle_message(incoming,reg))
        incoming.ack.assert_awaited_once(); assert publish.await_args.kwargs["queue_name"] == "fixture.hold"
