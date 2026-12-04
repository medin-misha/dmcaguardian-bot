"""
Создание и первичная настройка `aiogram.Dispatcher`.

Файл нужен как точка расширения для будущих middleware, filters и общих
настроек роутинга, не перегружая точку входа и сборку приложения.
"""

from aiogram import Dispatcher, F

from app.bot.registry import register_routers


def create_dispatcher() -> Dispatcher:
    """Создает dispatcher и подключает к нему модульные роутеры."""

    dispatcher = Dispatcher()
    dispatcher.message.filter(F.chat.type == "private")
    dispatcher.callback_query.filter(F.message.chat.type == "private")
    register_routers(dispatcher)
    return dispatcher
