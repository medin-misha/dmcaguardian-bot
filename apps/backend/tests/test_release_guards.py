import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.core.config import MainSettings, settings
from app.core.body_limits import BodyLimit, request_limit
from app.modules.admin_module.services import auth
from app.modules.admin_module.schemas import AdminCreate
from app.modules.file_module.services import s3_client
from app.modules.requisition.handlers import PublicReceipt
from app.modules.telegram_module import handlers
from app.modules.telegram_module.schemas import NewsletterRequest, TelegramUserPatch
from app.modules.telegram_module.services.drip_sweep import run_drip_sweep
from app.modules.telegram_module.utils.init_data import parse_telegram_init_data, validate_telegram_init_data


def test_legacy_storage_transition(monkeypatch):
    for key in ('access_key', 'secret_key', 'bucket', 'endpoint'):
        monkeypatch.delenv('s3_' + key)
        monkeypatch.setenv('minio_' + key, {'endpoint':'minio:9000','bucket':'legacy','access_key':'legacy-fixture-key','secret_key':'legacy-secret-synthetic-storage'}[key])
    legacy = MainSettings(_env_file=None)
    assert legacy.s3_bucket == 'legacy' and legacy.s3_endpoint == 's3-proxy:8333'
    monkeypatch.setenv('s3_bucket','current')
    assert MainSettings(_env_file=None).s3_bucket == 'current'
    monkeypatch.setenv('s3_endpoint','minio:9000')
    with pytest.raises(ValidationError): MainSettings(_env_file=None)


@pytest.mark.parametrize('name,value', [('jwt_secret_key','change-me-sensitive-sentinel'), ('service_token',''), ('s3_secret_key','replace-with-secret-key'), ('admin_password','change-me-sensitive-sentinel')])
def test_secrets_fail_without_input(name, value, monkeypatch):
    monkeypatch.setenv(name,value)
    with pytest.raises(ValidationError) as exc: MainSettings(_env_file=None)
    assert name in str(exc.value) and 'input_value=' not in str(exc.value)
    assert not value or value not in str(exc.value)


def test_bootstrap_does_not_recreate_deleted_name():
    session = MagicMock(); session.scalar = AsyncMock(return_value=2)
    ctx = MagicMock(); ctx.__aenter__ = AsyncMock(return_value=session)
    with patch.object(auth.database,'sessionmaker',return_value=ctx), patch.object(settings,'admin_username','removed'), patch.object(settings,'admin_password','unique-fixture-password'):
        asyncio.run(auth.bootstrap_admin())
    session.add.assert_not_called()


def test_identity_receipt_and_password_boundaries():
    with pytest.raises(ValidationError): TelegramUserPatch(telegram_id=42)
    assert TelegramUserPatch(username='alice').username == 'alice'
    assert PublicReceipt.model_validate(SimpleNamespace(id=1,status='pending', email='private',note='internal',payload={'phone':'x'}), from_attributes=True).model_dump() == {'id':1,'status':'pending'}
    with pytest.raises(ValidationError): AdminCreate(username='x',password='я'*37)
    with patch.object(settings,'redis_password','p@ss:/?%'): assert 'p%40ss%3A%2F%3F%25@' in settings.redis_url


@pytest.mark.parametrize('bad', ['', 'user=x', 'x=1&x=2&hash='+'0'*64, 'hash=я'])
def test_invalid_init_data_never_valid(bad):
    assert parse_telegram_init_data(bad,'synthetic',max_age_seconds=60) is None
    assert not validate_telegram_init_data(bad,'synthetic')


def test_broadcast_off_before_creating_or_sweeping():
    with patch.object(settings,'drip_enabled',True): assert asyncio.run(run_drip_sweep()) == 0
    with pytest.raises(HTTPException) as exc: asyncio.run(handlers.send_newsletter(None,'{}'))
    assert exc.value.status_code == 403
    for term in [None,' ','']:
        with pytest.raises(ValidationError): NewsletterRequest(audience='filter',filters={'search':term})
    assert NewsletterRequest(audience='filter',filters={'search':'bob'}).filters.search == 'bob'
    with patch.object(settings,'broadcast_enabled', True), pytest.raises(HTTPException) as exc:
        asyncio.run(handlers.send_newsletter(None,'not-json'))
    assert exc.value.status_code == 422


@pytest.mark.parametrize('link',['http://minio:9000/other/x','http://foreign.invalid/fixture/x','/fixture/../x','/fixture/','sub/fixture/key','http://minio:9000/fixture/a?b=1'])
def test_strict_links(link):
    with pytest.raises(ValueError): s3_client._key_from_link(link)
    assert s3_client._key_from_link('http://minio:9000/fixture/key') == s3_client._key_from_link('key') == 'key'


@pytest.mark.parametrize('headers,parts,status', [([(b'content-length',b'5')],[],413), ([],[b'123',b'45'],413), ([(b'transfer-encoding',b'chunked')],[b'12',b'345'],413), ([],[b'12',b'34'],200)])
@pytest.mark.parametrize('path',['/api/files/','/api/chat/inbound-media','/api/chat/conversations/2/reply','/api/telegram/newsletter','/api/telegram/drip-newsletters','/api/requisitions/public','/api/auth/login'])
def test_early_limit(path,headers,parts,status):
    received=[]; sent=[]
    async def app(scope,receive,send):
        received.append((await receive())['body']); await send({'status':200})
    assert 0 < request_limit(path) <= 21*1024**2
    receive=AsyncMock(side_effect=[{'type':'http.request','body':b,'more_body':i+1<len(parts)} for i,b in enumerate(parts)])
    async def send(msg): sent.append(msg)
    asyncio.run(BodyLimit(app,lambda _:4)({'type':'http','path':path,'headers':headers},receive,send))
    assert sent[0]['status'] == status
    assert received == ([b'1234'] if status == 200 else [])


def test_invalid_db_url_is_redacted(monkeypatch):
    sentinel = 'invalid-sensitive-dsn-sentinel'
    monkeypatch.setenv('database_url', sentinel)
    with pytest.raises(ValidationError) as exc: MainSettings(_env_file=None)
    assert 'database_url' in str(exc.value) and sentinel not in str(exc.value)


def test_preview_uses_delivery_filter():
    data = NewsletterRequest(audience='filter', filters={'search':'alice', 'field':'username'})
    with patch.object(handlers.CRUD, 'count', AsyncMock(return_value=2)) as count:
        assert asyncio.run(handlers.preview_newsletter(data,None)) == {'recipients':2}
    assert count.await_args.kwargs['search'] == 'alice' and count.await_args.kwargs['field'] == 'username'


@pytest.mark.parametrize('active', [False,None])
def test_inactive_or_deleted_admin_token_is_rejected(active):
    from fastapi.security import HTTPAuthorizationCredentials
    from app.core.security import create_access_token
    from app.modules.admin_module.dependencies import get_current_admin
    credentials = HTTPAuthorizationCredentials(scheme='Bearer', credentials=create_access_token(subject=1))
    session = MagicMock(); session.get = AsyncMock(return_value=None if active is None else SimpleNamespace(is_active=active))
    with pytest.raises(HTTPException) as exc: asyncio.run(get_current_admin(session,credentials))
    assert exc.value.status_code == 401


@pytest.mark.parametrize('bad', [-10012, 0, True, False, '@channel', '123', 1.0, 2**52])
def test_registration_rejects_non_private_or_coerced_id(bad):
    from app.modules.telegram_module.schemas import TelegramUserRegister
    with pytest.raises(ValidationError):
        TelegramUserRegister.model_validate({'telegram_user': {'telegram_id': bad}})


def test_registration_accepts_positive_private_id():
    from app.modules.telegram_module.schemas import TelegramUserRegister
    assert TelegramUserRegister.model_validate({'telegram_user': {'telegram_id': 42}}).telegram_user.telegram_id == 42
