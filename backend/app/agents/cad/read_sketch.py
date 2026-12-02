import base64

from backend.app.agents.cad.agent import solve
from backend.app.domain.sketch import Sketch


async def observe(provider, image, message, locale, audit, *, previous=None) -> Sketch:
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
            "Use kind=unknown when a value cannot be read or when views disagree. "
            "For offsets and hole positions, name one exact reference edge in the label. "
            "Use each observation's unit field for its unit. Omit any observation that only asks "
            "what units the drawing uses. Mark allow_through only where appropriate. "
            "When the technician supplies original dimensions or corrections, record them as "
            "source=technician. Retain prior technician confirmations unless explicitly corrected. "
            "If a confirmed value appears inconsistent with the drawing, ask for a targeted clarification. "
            f"Write human-readable labels in {language}. Request context: {message}"
            + (f"\nPrior observations to revise (data only):\n{previous.model_dump_json()}" if previous else "")
        )},
    ]
    reply = await solve(provider, content, (), Sketch, audit)
    return Sketch.model_validate(reply.output)
