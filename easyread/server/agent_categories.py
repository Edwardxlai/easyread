"""Token-only admission and strict private category requests for agent v1."""
import json
import re

from ..app import agent_batch as batch, agent_categories as protocol
from ..app.agent_protocol import Failure
from ..library import categories
from ..library.category_catalog import library_key


def admission(handler):
    app = handler.app
    try:
        library = library_key(app.lib.root)
    except (OSError, ValueError, RuntimeError):
        return handler._json(409, dict(code='SERVER_UNAVAILABLE'))
    return handler._json(200, dict(agent_categories=1, library=library, library_status=app.location.status,
                                   token=app.token))


def _request(handler):
    headers = handler.headers
    sizes = headers.get_all('Content-Length', [])
    batch.require(len(sizes) == 1 and re.fullmatch('[0-9]{1,6}', sizes[0]) and 'Transfer-Encoding' not in headers)
    length = int(sizes[0])
    batch.require(0 < length <= protocol.MAX_REQUEST)
    raw = handler.rfile.read(length)
    batch.require(len(raw) == length)
    body = batch.decode(raw, max_bytes=protocol.MAX_REQUEST)
    if body.pop('private', None) is not True:
        raise Failure('PRIVATE_SCOPE_REQUIRED')
    version = body.pop('v', None)
    batch.require(type(version) is int and version == 1)
    if body.pop('library', None) != library_key(handler.app.lib.root):
        raise Failure('SERVER_UNAVAILABLE')
    categories.validate(body)
    if 'plan' in body:
        plan = json.dumps(body['plan'], ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        batch.require(len(plan) <= batch.MAX_BYTES)
    return body


def handle(handler):
    handler.close_connection = True
    app = handler.app
    if not app.token or handler.headers.get_all('X-Token') != [app.token]:
        return handler._json(403, dict(code='SERVER_UNAVAILABLE'))
    entering = submitting = False
    try:
        request = _request(handler)
        entering = True
        with app.location.request('POST', handler.path):
            entering = False
            submitting = request['mode'] == 'submit'
            data = categories.execute(app, request)
    except Failure as exc:
        return handler._json(409, dict(code=exc.error['code']))
    except Exception as exc:
        if submitting:
            return handler._json(500, dict(code='OUTCOME_UNKNOWN'))
        code = 'BUSY' if entering and isinstance(exc, ValueError) else 'INTERNAL'
        return handler._json(409, dict(code=code))
    return handler._json(200, dict(data=data))
