"""Bound the complete body *before* FastAPI selects dependencies or parses forms."""
from tempfile import SpooledTemporaryFile

from starlette.datastructures import UploadFile
from starlette.responses import PlainTextResponse

from app.core.config import settings


def request_limit(path: str) -> int:
    path = path.rstrip('/')
    if path == '/api/requisitions/public':
        return 32 * 1024
    file_limit = None
    if path == '/api/files':
        file_limit = settings.file_upload_max_size_bytes
    elif path.startswith('/api/chat/'):
        file_limit = settings.chat_upload_max_size_bytes
    elif path in {'/api/telegram/newsletter', '/api/telegram/drip-newsletters'}:
        file_limit = settings.newsletter_upload_max_size_bytes
    # Also bound JSON and unrecognised routes; allow some multipart framing.
    return file_limit + 1024 * 1024 if file_limit else 1024 * 1024


class BodyLimit:
    def __init__(self, app, limit_for=request_limit):
        self.app, self.limit_for = app, limit_for

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        limit = self.limit_for(scope['path'])
        async def deny():
            await PlainTextResponse('Request body too large', 413)(scope, receive, send)

        for key, length in scope['headers']:
            if key.lower() == b'content-length' and (not length.isdigit() or len(length) > 16 or int(length) > limit):
                return await deny()
        body = UploadFile(SpooledTemporaryFile(max_size=256 * 1024), size=0)
        try:
            while True:
                part = await receive()
                if part['type'] == 'http.disconnect':
                    return
                chunk = part.get('body', b'')
                if body.size + len(chunk) > limit:
                    return await deny()
                await body.write(chunk)
                if not part.get('more_body', False):
                    break
            await body.seek(0)
            remaining = body.size
            done = False

            async def replay():
                nonlocal remaining, done
                if done:
                    return await receive()
                data = await body.read(min(65536, remaining))
                remaining -= len(data)
                done = not remaining
                return {'type': 'http.request', 'body': data, 'more_body': not done}

            await self.app(scope, replay, send)
        finally:
            await body.close()
