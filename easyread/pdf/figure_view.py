"""按需放大已保存的 PDF 插图，裁剪范围和页码以实际截图为准。"""
from __future__ import annotations

from .figure_layers import render


def variant(ws, src: str, width: int) -> bytes:
    """Only render saved crops and their matching translated labels."""
    if width not in (1024, 2048, 3072, 4096):
        raise ValueError("Invalid figure request")
    for block in ws.load("paper").get("blocks", []):
        if block.get("type") != "figure":
            continue
        if src == block.get("src") and src.startswith("figures/crop-"):
            return render(ws, block, width)[0]
        layer = block.get("translated_image") or {}
        if (src == layer.get("src") and src.startswith("figures/translated-") and src.endswith(".svg")
                and layer.get("source") == block.get("src") and layer.get("labels")):
            return render(ws, block, width, layer["labels"])[0]
    raise ValueError("Missing figure")
