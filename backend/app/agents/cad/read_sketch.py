import base64

from backend.app.agents.cad.agent import solve
from backend.app.domain.sketch import Sketch


async def observe(provider, image, message, locale, audit) -> Sketch:
    language = "German" if locale == "de" else "English"
    content = [
        {"type": "image", "source": {
            "type": "base64", "media_type": "image/png",
            "data": base64.b64encode(image).decode("ascii"),
        }},
        {"type": "text", "text": (
            "Describe the original part as drawn. Keep requested edits separate from original measures. "
            "Record each explicit measure and "
            "the independent missing dimensions needed to construct it. Use original visible units. "
            "Use region coordinates between zero and one on the supplied oriented image. "
            "Use kind=unknown when a value cannot be read. Mark allow_through only where appropriate. "
            f"Write human-readable labels in {language}. Request context: {message}"
        )},
    ]
    reply = await solve(provider, content, (), Sketch, audit)
    return Sketch.model_validate(reply.output)
