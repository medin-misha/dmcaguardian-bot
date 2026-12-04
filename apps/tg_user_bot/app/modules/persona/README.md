# Модуль persona

Продуктовая воронка DMCAGuardian — презентационный слой команды `/start`.

## Что делает

Системный хендлер `/start` после провижининга пользователя вызывает
`run_start_funnel`, и модуль отправляет цепочку:

1. приветственный текст — питч бесплатного гайда;
2. PDF-гайд из `PERSONA_GUIDE_PATH` (с паузой ~2 секунды, как и обещает текст);
3. видео из `PERSONA_VIDEO_PATH` с подписью и двумя inline-кнопками:
   - «✍️ Написать» — ссылка на аккаунт админа (`ADMIN_CONTACT_URL`);
   - «📩 Оставить заявку» — WebApp-кнопка Client MiniApp (`CLIENT_MINIAPP_URL`);
4. выставляет пользователю состояние `persona_start` в backend
   (`PUT /api/telegram/state`, сервисный токен).

## Устойчивость

- Отсутствующий файл гайда или видео логируется и пропускается — цепочка
  не падает. Если нет видео, подпись с кнопками уходит обычным сообщением,
  чтобы кнопки связи всё равно дошли до пользователя.
- Ошибка backend при выставлении state только логируется: UX `/start`
  важнее фиксации состояния.
- Кнопка «Написать» не показывается, если `ADMIN_CONTACT_URL` не настроен.

## Почему нет router

Обе кнопки — URL и WebApp, их обрабатывает клиент Telegram, callback'ов нет.
Поэтому модуль ничего не регистрирует в `app/bot/registry.py`, а состоит из
сервиса, клавиатур и текстов.

## Ограничения

- Подпись к видео должна укладываться в лимит Telegram 1024 символа —
  это проверяет `tests/test_persona_funnel.py`.
- Состояние пользователя живёт в backend (`user_stats.state`), бот ничего
  не хранит локально.

Release: guide path defaults to None. Only an explicitly approved PDF is delivered. Without it, the funnel sends neutral contact/application buttons and records state; no guide promise or video caption. The legacy training asset is never an approved guide.
