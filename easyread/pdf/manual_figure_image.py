"""User-uploaded translated figures, stored alongside automatic crops and edits."""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import io
import re
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError

from ..app.i18n import tr

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_DIMENSION = 12000
MAX_PIXELS = 64_000_000
_DATA_URL_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp|gif|bmp);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
_TRANSLATED_NAME = re.compile(r"^figures/translated-[0-9a-f]{32}\.webp$")


def _decode_image(data_url: object) -> bytes:
    if not isinstance(data_url, str) or not data_url:
        raise ValueError(tr("请选择要上传的图片"))
    match = _DATA_URL_RE.match(data_url.strip())
    if not match:
        raise ValueError(tr("仅支持 PNG、JPEG、WebP、GIF 或 BMP 图片"))
    encoded = re.sub(r"\s+", "", match.group(2))
    if len(encoded) > (MAX_UPLOAD_BYTES * 4 // 3) + 16:
        raise ValueError(tr("图片过大，单张最多 20 MB"))
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(tr("图片数据无效，请重新选择")) from None
    if not raw:
        raise ValueError(tr("图片数据为空，请重新选择"))
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError(tr("图片过大，单张最多 20 MB"))
    try:
        with Image.open(io.BytesIO(raw)) as image:
            width, height = image.size
            if width <= 0 or height <= 0:
                raise ValueError(tr("图片尺寸无效"))
            if width > MAX_DIMENSION or height > MAX_DIMENSION or width * height > MAX_PIXELS:
                raise ValueError(tr("图片分辨率过高，请适当缩小后再上传"))
            image = ImageOps.exif_transpose(image)
            has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
            out = io.BytesIO()
            image.convert("RGBA" if has_alpha else "RGB").save(out, format="WEBP", lossless=True)
            return out.getvalue()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError(tr("无法读取图片文件，请确认图片格式有效")) from None


def _cleanup_unused(ws, rel: str, paper: dict) -> None:
    if not rel or not _TRANSLATED_NAME.fullmatch(rel):
        return
    for block in paper.get("blocks", []):
        if not isinstance(block, dict):
            continue
        if block.get("src") == rel or (block.get("translated_image") or {}).get("src") == rel:
            return
    root = ws.root.resolve()
    target = (root / rel).resolve()
    if target.is_relative_to(root):
        target.unlink(missing_ok=True)


def save(ws, body: dict) -> dict:
    if not isinstance(body, dict):
        raise ValueError("Invalid request body")
    block_id = str(body.get("id", "")).strip()
    if not block_id:
        raise ValueError("Missing figure block id")
    remove = body.get("remove") is True

    if remove:
        state = {"old_src": "", "paper": None}

        def clear(paper):
            block = next((b for b in paper.get("blocks", []) if b.get("id") == block_id and b.get("type") == "figure"), None)
            if not block:
                raise ValueError(tr("图片已不存在，请刷新页面后重试"))
            previous = block.pop("translated_image", None)
            if isinstance(previous, dict):
                state["old_src"] = str(previous.get("src") or "")
            state["paper"] = paper
            return dict(block)

        updated = ws.update("paper", clear)
        if state["old_src"] and state["paper"] is not None:
            _cleanup_unused(ws, state["old_src"], state["paper"])
        return {"block": updated, "removed": bool(state["old_src"])}

    webp_bytes = _decode_image(body.get("data"))
    rel = f"figures/translated-{uuid.uuid4().hex}.webp"
    path = ws.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(webp_bytes)

    state = {"old_src": "", "paper": None}
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def apply(paper):
        block = next((b for b in paper.get("blocks", []) if b.get("id") == block_id and b.get("type") == "figure"), None)
        if not block:
            raise ValueError(tr("图片已不存在，请刷新页面后重试"))
        previous = block.get("translated_image")
        if isinstance(previous, dict):
            state["old_src"] = str(previous.get("src") or "")
        reader = ws.load("reader") or {}
        edit = (reader.get("edits") or {}).get(f"{block_id}#image") or {}
        image_zh = edit["zh"] if edit.get("zh") is not None else block.get("image_zh", "")
        block["translated_image"] = {
            "src": rel,
            "source": str(block.get("src") or ""),
            "target": str((paper.get("meta") or {}).get("target") or "zh"),
            "image_en": str(block.get("image_en") or ""),
            "image_zh": str(image_zh or ""),
            "manual": True,
            "updated": updated_at,
        }
        state["paper"] = paper
        return dict(block)

    try:
        updated = ws.update("paper", apply)
    except Exception:
        path.unlink(missing_ok=True)
        raise

    if state["old_src"] and state["old_src"] != rel and state["paper"] is not None:
        _cleanup_unused(ws, state["old_src"], state["paper"])
    return {"block": updated}
