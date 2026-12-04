from logging import getLogger

from app.modules.rmq_module import RMQMessage, register_consumer
from app.core import settings
from app.modules.rmq_module.services.consumer import RetryableRMQError
from app.modules.rmq_module.services.publisher import rmq_publisher
from ..schemas import TelegramNotification
from .sender import send_notification

logger = getLogger(__name__)

QUEUE_NAME = "telegram_notifications"
EXCHANGE_NAME = "app.events"
ROUTING_KEY = "telegram_notifications"


def _private_recipient(chat_ids: object) -> int | None:
    # Inspect raw JSON before Pydantic can coerce True or a float to an int.
    if not isinstance(chat_ids, list) or len(chat_ids) != 1:
        return None
    value = chat_ids[0]
    # Legacy notification schema permits decimal strings. Normalize only plain
    # ASCII digits in the Bot API's 52-bit user ID range, never an @username.
    if isinstance(value, str) and 1 <= len(value) <= 16 and value.isascii() and value.isdecimal():
        value = int(value)
    return value if type(value) is int and 0 < value < 2**52 else None


async def handle_telegram_notification(message: RMQMessage) -> None:
    """RMQ consumer callback that parses and validates incoming message payload,

    then routes it to the Telegram notification sender service.
    """
    logger.info(
        "[notification_module] Received notification task: message_id=%s source=%s",
        message.message_id,
        message.source,
    )
    # A transactional reply is always to exactly one private Telegram user.
    payload = message.payload
    recipient = _private_recipient(payload.get("chat_ids")) if message.event == "telegram.notification" else None
    if recipient is not None:
        payload = {**payload, "chat_ids": [recipient]}
    elif not (message.event == "telegram.newsletter" and settings.broadcast_enabled):
        # Ack the original only after persistent publication to the unconsumed
        # hold queue. Keep the complete original envelope and stable message ID.
        try:
            await rmq_publisher.publish(event="notification.held", payload=message.model_dump(mode="json"),
                                        queue_name="telegram_notifications.hold", routing_key="telegram_notifications.hold")
        except Exception as exc:
            raise RetryableRMQError("Cannot confirm quarantine") from exc
        return
    # Parse payload using Pydantic schema to validate the contract
    notification = TelegramNotification.model_validate(payload)

    if message.event == "telegram.newsletter" and not notification.broadcast_id:
        notification.broadcast_id = message.message_id

    # Deliver notification to chat via aiogram Bot client
    await send_notification(notification)


# Register this handler with the shared RMQ consumer registry
register_consumer(
    queue_name=QUEUE_NAME,
    exchange_name=EXCHANGE_NAME,
    routing_key=ROUTING_KEY,
    handler=handle_telegram_notification,
)
