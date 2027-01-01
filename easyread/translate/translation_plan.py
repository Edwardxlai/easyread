"""Physical-page accounting and settings shared by preview, admission and execution."""
from ..app import agent_page_map as maps, agent_projection as view
from ..engines import detect, engines


def settings_revision(cfg: dict, target: str) -> str:
    """Bind execution to the frozen language. The worker checks the live page cap separately."""
    engine = cfg.get('engine')
    view.require(isinstance(engine, str))
    settings = {k: cfg.get(k) for k in ('engine', engine, 'translation_instructions', 'translation_prompt',
                                        'translate_figure_text', 'figure_images', 'batch_pages',
                                        'paper_concurrency', 'concurrency')}
    # Redrawing may use Codex even when another engine translates the text.
    images = cfg.get('figure_images') or {}
    if (isinstance(images, dict) and images.get('enabled') and images.get('provider', 'codex') == 'codex'
            and cfg.get('translate_figure_text') is not False):
        settings['codex'] = cfg.get('codex')
    return maps.digest(['agent-settings-v1', target, settings])


def intervals(numbers):
    result = []
    for n in sorted(numbers):
        if result and result[-1][1] + 1 == n:
            result[-1][1] = n
        else:
            result.append([n, n])
    return result


def supported(cfg):
    engine = cfg.get('engine')
    if engine not in (*engines.CLI_ENGINES, 'openai') or not isinstance(cfg.get(engine), dict):
        return False
    return engine != 'openai' or detect.ready(cfg, {})


def _within(numbers, physical):
    values = set(numbers)
    view.require(len(values) == len(numbers) and values <= physical)
    return values


def assess(pid, paper, job, cfg, targets):
    info = view.translation_info(paper)
    status = view.job_info(None, job)
    physical = set(info['pages'])
    done = _within(info['done_pages'], physical)
    en = _within(info['en_pages'], done)
    pending = _within(info['boundary_pending'], physical - {1})
    translated = done - en
    state = status['job_state']
    images = status['job_type'] == 'figure-images'
    manual = any(view.number(b.get('page')) not in done for b in view.records(paper, 'blocks'))
    reason = None
    if state in view.ACTIVE:
        reason = 'BUSY'
    elif (status['failed_pages'] or status['boundary_failed']
          or not images and (job.get('error') or state in ('partial', 'cancelled')
                             or state == 'error' and not status.get('agent_plan_invalidated'))):
        reason = 'PREVIOUS_FAILURE'
    elif manual:
        reason = 'UNMARKED_BLOCKS'
    elif not supported(cfg):
        reason = 'ENGINE_UNAVAILABLE'
    report = dict(id=pid, target_pages=None, already_translated_pages=None, new_pages=None,
                  excluded_pages=None, pending_boundaries=None, other_pending_boundaries=None,
                  figure_failure=bool(job.get('image_failed') or images and state in ('partial', 'error', 'cancelled')))
    new = None
    if targets is None:
        reason = reason or 'BODY_UNRESOLVED'
    else:
        target = _within(view.pages(targets), physical)
        view.require(target)
        new = sorted(target - translated)
        related = {n for n in pending if n in target or n - 1 in target}
        report.update(target_pages=intervals(target), already_translated_pages=intervals(target & translated),
                      new_pages=intervals(new), excluded_pages=intervals(physical - target),
                      pending_boundaries=intervals(related), other_pending_boundaries=intervals(pending - related))
        cap = cfg.get('page_cap')
        if type(cap) is not int or cap < 0:
            cap = 60
        if related:
            reason = reason or 'PENDING_BOUNDARIES'
        if cap and len(new) > cap:
            reason = reason or 'PAGE_CAP'
    report.update(state='blocked' if reason else 'ready' if new else 'already_covered', reason=reason)
    return report, new
