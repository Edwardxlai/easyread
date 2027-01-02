"""Image-only jobs share the paper queue, cancellation and persisted progress."""
from __future__ import annotations

from ..app.i18n import tr
from ..engines import usage
from ..engines.engines import Cancelled
from ..translate import figure_images


def select(ws, body: dict) -> list[str]:
    figures = {b["id"]: b for b in ws.load("paper").get("blocks", []) if b.get("type") == "figure" and b.get("src")}
    ids = body.get("ids", [] if body.get("once") else list(figures))
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in figures for i in ids):
        raise ValueError(tr("没有可生成译图的图片，请先整理原文或截取图片"))
    if "force" in body and type(body["force"]) is not bool:
        raise ValueError("force must be a boolean")
    return list(dict.fromkeys(ids))


def check_request(cfg, method, ids, once):
    options = cfg.get("figure_images") or {}
    if once is True:
        if len(ids) != 1 or cfg.get("translate_figure_text") is False:
            raise ValueError(tr("请先在设置中开启生成译图"))
    elif once is not False or not options.get("enabled"):
        raise ValueError(tr("请先在设置中开启生成译图"))
    if method not in figure_images.PROVIDERS or method != options.get("provider", "codex"):
        raise ValueError(tr("译图服务已变化，请刷新后重试"))


def run(jobs, ws, job, cfg, cancel):
    options = cfg.get("figure_images") or {}
    method = job.get("figure_method", options.get("provider", "codex"))
    ids = set(job["figure_ids"])
    check_request(cfg, method, ids, job.get("figure_once", False))
    # An explicit single-image request never changes future paper translations.
    cfg = {**cfg, "translate_figure_text": True, "figure_images": {**options, "enabled": True}}
    blocks = [b for b in ws.load("paper").get("blocks", []) if b.get("id") in ids and b.get("type") == "figure" and b.get("src")]
    missing = ids - {b["id"] for b in blocks}
    engine = cfg.get("engine")
    meter = usage.Meter(engine if engine and engine != "none" else ("openai" if method == "api" else method))
    state = {"done": 0, "total": len(blocks), "message": tr("正在生成译图")}

    def report():
        if cancel.is_set():
            raise Cancelled()
        jobs._write(ws, state="running", **state, usage=meter.snapshot())

    def say(message):
        state["message"] = message
        report()

    def progress(done, total):
        state.update(done=done, total=total)
        report()

    try:
        result = figure_images.generate(ws, cfg, {b.get("page") for b in blocks}, cancel, say, meter,
                                        block_ids=ids, force=job.get("force", False), allow_no_text=True, progress=progress)
    finally:
        run_usage = meter.snapshot()
        if run_usage["calls"]:
            ws.update("job", lambda j: j.update(usage=run_usage, usage_total=usage.merge(j.get("usage_total"), run_usage)))
    if cancel.is_set():
        raise Cancelled()
    result["failed"].update({i: tr("图片已移除或缺少原图") for i in missing})
    errors = result["failed"]
    jobs._write(ws, state="partial" if errors else "done", done=len(ids), total=len(ids),
                image_failed=errors, failed={}, error=next(iter(errors.values()), ""),
                message=tr("译图完成：生成 {n} 张，沿用 {skip} 张，失败 {failed} 张", n=result["generated"],
                           skip=result["skipped"], failed=len(errors)))
