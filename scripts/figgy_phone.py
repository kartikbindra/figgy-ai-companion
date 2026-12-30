"""Serve Figgy Phone on its own listener for phones on the same network."""
import argparse
from hmac import compare_digest
from pathlib import Path
import re

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scripts import figgy_adpcm
from scripts.figgy_link import ACTIVITY_PATTERN, MAX_RECORDING, HandheldState, valid_activity


RENDERER = Path(__file__).resolve().parents[1] / 'apps' / 'figgy-desktop' / 'renderer'
MAX_CLIP_BLOCK = 4096
FILES = {'phone.html', 'phone-page.js', 'phone.js', 'styles.css', 'timer.js', 'figtree.css', 'figtree.woff2', 'figtree-ext.woff2'}
HEADERS = {
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': "default-src 'self'; connect-src 'none'; form-action 'none'; frame-ancestors 'none'",
}
LINK_HEADERS = {**HEADERS, 'Content-Security-Policy': HEADERS['Content-Security-Policy'].replace(
    "connect-src 'none'", "connect-src 'self'")}


class StopRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    activity: str = Field(pattern=ACTIVITY_PATTERN)


async def bounded_body(request, limit):
    data = bytearray()
    async for chunk in request.stream():
        if len(chunk) > limit - len(data):
            raise HTTPException(413, 'Request body is too large.')
        data.extend(chunk)
    return data


async def parse_payload(request, model):
    if request.headers.get('content-type', '').partition(';')[0] != 'application/json':
        raise HTTPException(415, 'Send JSON.')
    raw = await bounded_body(request, 1024)
    try:
        return model.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, 'Invalid Figgy link message.') from None


def create_phone_app(link=None, *, phone_token='', device_token=''):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    if link is not None:
        if (phone_token == device_token or any(not 24 <= len(value) <= 128 or not value.isascii() or not value.isalnum()
                                                for value in (phone_token, device_token))):
            raise ValueError('Set distinct FIGGY_PHONE_TOKEN and FIGGY_DEVICE_TOKEN values of at least 24 letters or digits.')

        def authorize(token):
            def check(request: Request):
                authorization = request.headers.get('authorization', '').encode()
                if not compare_digest(authorization, ('Bearer ' + token).encode()):
                    raise HTTPException(401, 'Pairing key was rejected.')
            return Depends(check)

        phone_access = [authorize(phone_token)]
        device_access = [authorize(device_token)]

        @app.middleware('http')
        async def no_cache(request, call_next):
            response = await call_next(request)
            if request.url.path.startswith('/api/'):
                response.headers.update(HEADERS)
            return response

        @app.get('/api/phone/status', dependencies=phone_access)
        def status():
            return link.status()

        @app.post('/api/phone/stop', dependencies=phone_access)
        async def stop(request: Request):
            body = await parse_payload(request, StopRequest)
            if not link.request_stop(body.activity):
                raise HTTPException(409, 'That reply already ended.')
            return {'requested': True}

        @app.post('/api/device/heartbeat', dependencies=device_access)
        async def heartbeat(request: Request):
            return link.heartbeat(await parse_payload(request, HandheldState))

        @app.post('/api/device/recording', dependencies=device_access)
        async def recording(request: Request):
            if request.headers.get('content-type') != 'application/octet-stream':
                raise HTTPException(415, 'Send 16 kHz mono PCM.')
            frames = await bounded_body(request, MAX_RECORDING)
            if not frames or len(frames) % 2:
                raise HTTPException(400, 'Send complete 16-bit samples.')
            if not link.queue_recording(bytes(frames)):
                raise HTTPException(409, 'Figgy Desktop is unavailable or busy.')
            return JSONResponse({'accepted': True}, status_code=202)

        @app.post('/api/device/clip/{clip}', dependencies=device_access)
        async def clip_block(request: Request, clip: str, offset: int, last: bool = False):
            data = await bounded_body(request, MAX_CLIP_BLOCK)
            if not re.fullmatch('[a-f0-9]{8}', clip) or not 0 <= offset <= MAX_RECORDING // 4 - len(data):
                raise HTTPException(400, 'Invalid clip block.')
            if clip != link.delivered and not link.add_to_clip(clip, offset, data):
                raise HTTPException(410, 'Earlier parts of this clip are missing.')
            if not last:
                return {'received': offset + len(data)}
            if not await run_in_threadpool(link.finish_clip, clip, figgy_adpcm.decode):
                raise HTTPException(409, 'Figgy Desktop is unavailable or busy.')
            return JSONResponse({'accepted': True}, status_code=202)

        @app.get('/api/device/audio/{activity}', dependencies=device_access)
        def audio(activity: str, codec: str = 'wav', offset: int = 0, limit: int = 0):
            packed = codec == 'adpcm'
            try:
                found = link.get_audio(activity, packed=packed, offset=offset, limit=limit) if valid_activity(activity) else None
            except ValueError as error:
                raise HTTPException(400, str(error)) from None
            if found is None:
                raise HTTPException(404, 'Reply audio is unavailable.')
            sound, complete = found
            if complete or packed and len(sound) == limit:
                return Response(sound, media_type='audio/x-ima-adpcm' if packed else 'audio/wav')
            if packed and limit:  # 206 means "play this, and ask again for the rest"
                return Response(sound, 206, media_type='audio/x-ima-adpcm')
            raise HTTPException(503, 'The reply is still being spoken.')  # a request for all of it tries again

    @app.get('/')
    @app.get('/{asset}')
    def asset_file(asset: str = 'phone.html'):
        if asset not in FILES:
            raise HTTPException(404)
        if asset == 'phone.html' and link is not None:
            page = (RENDERER / asset).read_text(encoding='utf-8').replace('class="phone-link" hidden', 'class="phone-link"')
            return HTMLResponse(page, headers=LINK_HEADERS)
        return FileResponse(RENDERER / asset, headers=HEADERS)

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8799)
    parser.add_argument('--cert', help='HTTPS certificate trusted by the phone')
    parser.add_argument('--key', help='HTTPS certificate private key')
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error('--cert and --key must be used together')
    uvicorn.run(create_phone_app(), host=args.host, port=args.port, ssl_certfile=args.cert, ssl_keyfile=args.key)


if __name__ == '__main__':
    main()
