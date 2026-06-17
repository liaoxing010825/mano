"""view_image tool — bring a local image into the model's view.

Vision is a core capability: qwen3.6 reads images natively (OCR + general visual
understanding are the same thing — no separate mode). This tool is how the AGENT
gets eyes mid-conversation: after producing an image (e.g. a screenshot via the
screen-capture skill, or a file the user dropped on disk), call view_image with
its path and the image is injected into the next model turn as an image block.

Unlike normal tools, the result isn't plain text — view_image returns a sentinel
that agent.py turns into a tool message carrying an image_url block (the gateway
accepts an image block inside a tool message; verified). On error it returns a
plain string like any other tool.
"""
from images import resolve_image
from tools.registry import register_tool

# Marker key agent.py looks for to build an image-bearing tool message.
IMAGE_RESULT_KEY = "_view_image_path"


@register_tool(
    name="view_image",
    summary="Look at a local image file (screenshot, photo, rendered page) — OCR or describe it.",
    description=(
        "Look at a local image and understand its content (read text / describe / "
        "analyze). Pass `path`: relative to your workspace, or absolute to read an "
        "image anywhere on the machine. Type is detected from content, so files "
        "with no extension (cache files, /tmp blobs) work too — pass them as-is, "
        "no need to rename or copy first. The image is visible on your next step."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to the image file (relative to your workspace, or absolute).",
            },
        },
        "required": ["path"],
    },
)
def tool_view_image(args: dict):
    path = args.get("path", "")
    abs_path, err = resolve_image(path)
    if err:
        return f"Error: {err}"
    # Sentinel: agent.py reads IMAGE_RESULT_KEY and builds a tool message whose
    # content is an image_url block so the model actually sees the picture.
    return {IMAGE_RESULT_KEY: abs_path,
            "text": f"(image loaded: {path}) — now visible; answer the user's question about it."}
