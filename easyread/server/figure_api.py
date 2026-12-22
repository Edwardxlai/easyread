"""阅读页可用的译图选项与按需放大的插图。"""
from __future__ import annotations

from ..app.log import log


def reader_settings(cfg: dict) -> dict:
    options = cfg.get("figure_images") or {}
    return {"figure_images_enabled": options.get("enabled") is True,
            "figure_text_enabled": cfg.get("translate_figure_text") is not False,
            "figure_provider": options.get("provider", "codex")}


def view(handler, ws, query):
    from ..pdf.figure_view import variant
    try:
        src = query["src"][0]
        body = variant(ws, src, int(query["w"][0]))
    except Exception:
        # 原 PDF 不在本机或无法渲染时，阅读器继续显示已经保存的图片。
        log.debug("High resolution figure unavailable", exc_info=True)
        return handler._json(404, {"error": "Figure unavailable"})
    return handler._send(200, body, "image/svg+xml" if src.endswith(".svg") else "image/webp", cache=True)
