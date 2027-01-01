"""One protected paper per request. No legacy /translate option forwarding."""
import re

from ..app import agent_batch as batch, agent_page_map as maps, agent_projection as view, config
from ..app.agent_protocol import Failure
from ..translate import langs, translation_plan

ROUTE = re.compile(r'/api/p/([0-9a-f]{12})/agent-translate')


def _request(handler):
    headers = handler.headers
    sizes = headers.get_all('Content-Length', [])
    batch.require(len(sizes) == 1 and re.fullmatch('[0-9]{1,6}', sizes[0]) and 'Transfer-Encoding' not in headers)
    length = int(sizes[0])
    batch.require(0 < length <= batch.MAX_BYTES)
    raw = handler.rfile.read(length)
    batch.require(len(raw) == length)
    body = batch.decode(raw)
    batch.require(set(body) == {'v', 'map_revision', 'item_revision', 'target_pages', 'new_pages'})
    batch.require(type(body['v']) is int and body['v'] == 1)
    batch.revision(body['map_revision'])
    batch.revision(body['item_revision'])
    batch.numbers(body['target_pages'])
    batch.numbers(body['new_pages'])
    batch.require(set(body['new_pages']) <= set(body['target_pages']))
    return body


def _verify(ws, job, target, body):
    # Jobs.lock -> workspace write lock. Do not acquire either lock again.
    if view.obj(job).get('state') in view.ACTIVE:
        raise Failure('BUSY')
    paper = view.paper_for(ws)
    selector = dict(pages=body['target_pages'], map_revision=body['map_revision'])
    cfg = config.load()
    report, current, language = batch.evaluate(ws, paper, job, cfg, selector, batch.MAX_PAGES, batch.versions(ws))
    if report['state'] != 'ready' or current != body or target != language:
        raise Failure('VERSION_CONFLICT')
    return translation_plan.settings_revision(cfg, target)


def handle(handler, pid):
    handler.close_connection = True
    app = handler.app
    if not app.token or handler.headers.get_all('X-Token') != [app.token]:
        return handler._json(403, dict(id=pid, state='rejected', code='SERVER_UNAVAILABLE'))
    entered = validated = False
    try:
        body = _request(handler)
        with app.location.request('POST', handler.path):
            entered = True
            ws = maps.workspace(app.lib.root, pid)
            batch.versions(ws)  # Reject special files before Jobs loads paper and job.
            target = langs.of_paper(view.paper_for(ws)['meta'], config.load())

            def check(job):
                nonlocal validated
                settings = _verify(ws, job, target, body)
                validated = True
                return settings

            app.jobs.enqueue(ws, pages=body['new_pages'], target=target, cap_check=True, agent_check=check)
    except Exception as exc:
        # After the callback even a familiar error may follow persistence.
        if validated or not isinstance(exc, (Failure, ValueError)):
            return handler._json(500, dict(id=pid, state='unknown', code='OUTCOME_UNKNOWN'))
        code = exc.error['code'] if isinstance(exc, Failure) else ('UNSUPPORTED_DATA' if entered else 'BUSY')
        return handler._json(409, dict(id=pid, state='rejected', code=code))
    return handler._json(200, dict(id=pid, state='queued'))
