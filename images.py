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


def _sniff_mime(abs_path: str) -> str | None:
    """Identify an image by its magic bytes, ignoring the file extension.

    Many real images have NO extension (app caches, /tmp blobs, downloaded files):
    WeChat/WeCom store photos as bare hashes. Trusting the extension rejected those
    even though they're valid JPEGs — and that forced the model to copy the file
    into its workspace just to give it a .jpg name, which then mis-resolved. So we
    read the header and detect the type from content.
    """
    try:
        with open(abs_path, "rb") as f:
            head = f.read(16)
    except OSError:
        return None
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:2] == b"BM":
        return "image/bmp"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def resolve_image(path: str) -> tuple[str | None, str | None]:
    """Resolve a user/agent-supplied image path.

    Returns (abs_path, error). A relative path resolves under the workspace
    (DATA_DIR); an absolute path is taken as-is — this is a single-user on-device
    tool, so reading e.g. a screenshot under ~/Pictures is fine and expected
    (reads are global). The image TYPE is detected from the file's magic bytes, not
    its extension, so an extensionless cache file (e.g. a WeChat photo) loads fine.
    """
    if not path:
        return None, "no image path given"
    data_root = os.path.realpath(DATA_DIR)
    full = path if os.path.isabs(path) else os.path.join(data_root, path)
    full = os.path.realpath(full)
    if not os.path.isfile(full):
        return None, f"image not found: {path}"
    if _sniff_mime(full) is None:
        return None, (f"not a supported image (content not recognized as "
                      f"{', '.join(sorted(set(_EXT_MIME.values())))}): {path}")
    size = os.path.getsize(full)
    if size > MAX_IMAGE_BYTES:
        return None, f"image too large ({size} bytes > {MAX_IMAGE_BYTES})"
    return full, None


def image_data_url(abs_path: str) -> str:
    """Read an image file into a base64 data URL for an image_url content block.

    MIME comes from the magic bytes (not the extension) so an extensionless or
    mislabeled file still gets the right type; falls back to the extension map,
    then PNG."""
    mime = (_sniff_mime(abs_path)
            or _EXT_MIME.get(os.path.splitext(abs_path)[1].lower())
            or "image/png")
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
