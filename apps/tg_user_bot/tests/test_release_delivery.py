import asyncio
import importlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import Chat, Message, CallbackQuery, User
from datetime import datetime, UTC
from app.bot.dispatcher import create_dispatcher
from app.core import settings
from app.modules.notification_module.services import consumer_handler as delivery
from app.modules.rmq_module import RMQMessage, RetryableRMQError


@pytest.mark.parametrize('name',['business','persona'])
@pytest.mark.parametrize('case',['missing','empty','unset','legacy'])
def test_unapproved_guide_is_neutral(name, case, tmp_path):
    mod=importlib.import_module('app.modules.'+name+'.service')
    p=tmp_path/('sila_tvorozhka.pdf' if case=='legacy' else 'fixture.pdf')
    if case in ('empty','legacy'): p.write_bytes(b'old' if case=='legacy' else b'')
    message=MagicMock(answer=AsyncMock(),answer_document=AsyncMock(),answer_video=AsyncMock())
    with patch.object(settings,name+'_guide_path',None if case=='unset' else p), patch.object(mod,'_mark_'+name+'_start',AsyncMock()) as mark:
        asyncio.run(mod.run_start_funnel(message))
    message.answer.assert_awaited_once(); message.answer_document.assert_not_awaited(); message.answer_video.assert_not_awaited()
    text=message.answer.await_args.args[0].lower()
    assert not any(s in text for s in ('гайд','pdf','пришлю','файл выше'))
    assert message.answer.await_args.kwargs['reply_markup']; mark.assert_awaited_once()


def test_private_root_filters_and_preserved_updates():
    assert settings.drop_pending_updates is False
    # Root filters apply before child routers, including callbacks and FSM messages.
    with patch('app.bot.dispatcher.register_routers'):
        dp=create_dispatcher()
    for kind in ['group','supergroup','private']:
        msg=Message(message_id=1,date=datetime.now(UTC),chat=Chat(id=42,type=kind))
        cb=CallbackQuery(id='x',from_user=User(id=1,is_bot=False,first_name='fixture'),chat_instance='x',message=msg)
        for observer,event in [(dp.message,msg),(dp.callback_query,cb)]:
            allowed,_=asyncio.run(observer.check_root_filters(event))
            assert bool(allowed) == (kind=='private')


def test_mixed_legacy_queue_holds_before_ack_without_blocking_support():
    message=lambda event: RMQMessage(event=event,payload={'chat_ids':[1],'message':'synthetic'},source='fixture')
    with patch.object(delivery.rmq_publisher,'publish',AsyncMock()) as hold, patch.object(delivery,'send_notification',AsyncMock()) as send:
        old=message('telegram.newsletter'); asyncio.run(delivery.handle_telegram_notification(old))
        hold.assert_awaited_once(); assert hold.await_args.kwargs['payload']['message_id']==old.message_id; send.assert_not_awaited()
        asyncio.run(delivery.handle_telegram_notification(message('telegram.notification'))); send.assert_awaited_once()
        hold.side_effect=ConnectionError()
        with pytest.raises(RetryableRMQError): asyncio.run(delivery.handle_telegram_notification(old))
        assert send.await_count==1


def test_renaming_training_pdf_does_not_approve_it(tmp_path):
    import shutil
    from app.core.config import BASE_DIR
    from app.core.guide import approved_guide
    renamed = tmp_path / 'approved.pdf'
    shutil.copyfile(BASE_DIR / 'assets/sila_tvorozhka.pdf', renamed)
    assert not approved_guide(renamed)


@pytest.mark.parametrize('recipient', [42, '42', '00042', 2**52 - 1])
def test_transactional_send_normalizes_one_private_user(recipient):
    message = RMQMessage(event='telegram.notification', source='fixture', payload={'chat_ids': [recipient], 'message': 'fixture'})
    with patch.object(delivery, 'send_notification', AsyncMock()) as send, patch.object(delivery.rmq_publisher, 'publish', AsyncMock()) as hold:
        asyncio.run(delivery.handle_telegram_notification(message))
    hold.assert_not_awaited()
    send.assert_awaited_once()
    ids = send.await_args.args[0].chat_ids
    assert ids == [int(recipient)] and type(ids[0]) is int


@pytest.mark.parametrize('ids', [[-10012], [0], ['@channel'], [True], [False], [7, 8], [], ['-10012'], ['0'],
                                 ['1e2'], ['１２'], ['+42'], [1.0], [2**52], '7', 7, None])
def test_invalid_transactional_holds_complete_envelope_before_ack(ids):
    from types import SimpleNamespace
    from app.modules.rmq_module.services.consumer import RMQConsumerService

    msg = RMQMessage(event='telegram.notification', source='fixture', payload={'chat_ids': ids, 'file_id': 12, 'message': 'fixture'})
    incoming = SimpleNamespace(body=msg.model_dump_json().encode(), ack=AsyncMock(), reject=AsyncMock(), redelivered=False)
    registration = SimpleNamespace(handler=delivery.handle_telegram_notification, queue_name=delivery.QUEUE_NAME)

    async def confirmed_hold(**kwargs):
        incoming.ack.assert_not_awaited()
        assert kwargs['queue_name'] == kwargs['routing_key'] == 'telegram_notifications.hold'
        assert kwargs['event'] == 'notification.held' and kwargs['payload'] == msg.model_dump(mode='json')

    # A manual broadcast opt-in must never widen the transactional recipient rule.
    with patch.object(settings, 'broadcast_enabled', True), patch.object(delivery.rmq_publisher, 'publish', new_callable=AsyncMock, side_effect=confirmed_hold) as hold, patch.object(delivery, 'send_notification', AsyncMock()) as send:
        asyncio.run(RMQConsumerService(MagicMock())._handle_message(incoming, registration))
    hold.assert_awaited_once()
    incoming.ack.assert_awaited_once()
    incoming.reject.assert_not_awaited()
    send.assert_not_awaited()


def test_uncertain_hold_never_acks_or_sends_invalid_transactional_reply():
    from types import SimpleNamespace
    from app.modules.rmq_module.services.consumer import RMQConsumerService
    msg = RMQMessage(event='telegram.notification', source='fixture', payload={'chat_ids': [True]})
    incoming = SimpleNamespace(body=msg.model_dump_json().encode(), ack=AsyncMock(), reject=AsyncMock(), redelivered=False)
    registration = SimpleNamespace(handler=delivery.handle_telegram_notification, queue_name=delivery.QUEUE_NAME)
    with patch.object(delivery, 'send_notification', AsyncMock()) as send, patch.object(delivery.rmq_publisher, 'publish', AsyncMock(side_effect=TimeoutError())), patch('asyncio.sleep', AsyncMock()):
        asyncio.run(RMQConsumerService(MagicMock())._handle_message(incoming, registration))
    incoming.ack.assert_not_awaited()
    incoming.reject.assert_awaited_once_with(requeue=True)
    send.assert_not_awaited()
