"""Image helpers shared by the view_image tool, the agent loop, and the server.

Vision is a CORE capability (qwen3.6 is natively multimodal): an image enters the
model by riding in a message's `content` as an `image_url` block, NOT as text a
script returns. This module centralizes: locating an image under the data
workspace, turning it into a data-URL block, and the bookkeeping that keeps base64
OUT of token estimation, compaction, and session persistence (base64 is huge and
one-shot — it must not bloat those).
"""
import base64
import os

from config import DATA_DIR

# Accepted raster formats the model can read.
_EXT_MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
}
# Cap a single image so one giant file can't blow the request / context.
MAX_IMAGE_BYTES = 12 * 1024 * 1024  # 12 MB
# Flat token cost we charge per image in the local estimate (real count comes
# from the gateway's usage). Keeps estimate_tokens from counting base64 chars.
IMAGE_TOKEN_COST = 1000


def resolve_image(path: str) -> tuple[str | None, str | None]:
    """Resolve a user/agent-supplied image path under the data workspace.

    Returns (abs_path, error). A relative path resolves under DATA_DIR (the
    agent's workspace); an absolute path is taken as-is — this is a local
    single-user tool, so reading e.g. a screenshot under ~/Pictures is fine and
    expected. Validates extension + size so a bad path yields a clean message.
    """
    if not path:
        return None, "no image path given"
    data_root = os.path.realpath(DATA_DIR)
    full = path if os.path.isabs(path) else os.path.join(data_root, path)
    full = os.path.realpath(full)
    ext = os.path.splitext(full)[1].lower()
    if ext not in _EXT_MIME:
        return None, f"not a supported image type ({ext or 'no ext'}); use {', '.join(sorted(_EXT_MIME))}"
    if not os.path.isfile(full):
        return None, f"image not found: {path}"
    size = os.path.getsize(full)
    if size > MAX_IMAGE_BYTES:
        return None, f"image too large ({size} bytes > {MAX_IMAGE_BYTES})"
    return full, None


def image_data_url(abs_path: str) -> str:
    """Read an image file into a base64 data URL for an image_url content block."""
    ext = os.path.splitext(abs_path)[1].lower()
    mime = _EXT_MIME.get(ext, "image/png")
    with open(abs_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def image_block(abs_path: str) -> dict:
    """An OpenAI-style image_url content block for `abs_path`."""
    return {"type": "image_url", "image_url": {"url": image_data_url(abs_path)}}


def is_image_url_block(block) -> bool:
    return isinstance(block, dict) and block.get("type") == "image_url"


def strip_images(content):
    """Replace image_url blocks in a content value with a tiny placeholder, for
    persistence / compaction (drop the base64, keep a marker). Returns a value
    safe to store in session JSON. Plain-string content is returned unchanged."""
    if isinstance(content, str) or content is None:
        return content
    if isinstance(content, list):
        out = []
        for b in content:
            if is_image_url_block(b):
                out.append({"type": "text", "text": "[image]"})
            else:
                out.append(b)
        return out
    return content
