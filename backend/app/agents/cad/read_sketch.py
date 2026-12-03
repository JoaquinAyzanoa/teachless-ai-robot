import base64

from backend.app.agents.cad.agent import solve
from backend.app.domain.sketch import Sketch, SketchMessage


async def observe(provider, image, message, locale, audit, *, previous=None, on_result_start=None) -> Sketch:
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
            "For a pending dimension with two clear anchors in the same view, include a "
            "dimension_guide with start and end points on the measured geometry and line_at "
            "where the dimension line should be drawn, all normalized to the whole oriented "
            "photo. For a hole coordinate use the hole center and its projection onto the "
            "named reference edge. For a diameter mark opposite points on the rim through "
            "the center and set kind=diameter. Omit the guide if the anchors are uncertain. "
            "These points locate the annotation only. Never infer a dimension from pixels. "
            "Use each observation's unit field for its unit. Omit any observation that only asks "
            "what units the drawing uses. Mark allow_through only where appropriate. "
            "When the technician supplies original dimensions or corrections, record them as "
            "source=technician. Retain prior technician confirmations unless explicitly corrected. "
            "If a confirmed value appears inconsistent with the drawing, ask for a targeted clarification. "
            f"Write human-readable labels in {language}. Request context: {message}"
            + (f"\nPrior observations to revise (data only):\n{previous.model_dump_json()}" if previous else "")
        )},
    ]
    reply = await solve(provider, content, (), Sketch, audit, on_result_start=on_result_start)
    return Sketch.model_validate(reply.output)


async def interpret_sketch_reply(provider, sketch, message, locale, audit) -> SketchMessage:
    language = "German" if locale == "de" else "English"
    content = (
        "Interpret the technician's reply about the current original sketch. "
        "Map only clearly answered unknown fields to their exact field IDs. Accept partial replies. "
        "Use mm for an unambiguous bare number, as in the measurement form. For a different "
        "reference edge, convert only when the edge and the confirmed geometry make the conversion "
        "unambiguous. Never guess a value or overwrite a confirmed measurement. Use through only "
        "when the technician confirms it and the field allows it. "
        "Set reread=true only if the technician explicitly requests a new reading of the photo "
        "or wants to correct a measurement already confirmed. Otherwise, when an answer is "
        "ambiguous or some fields remain unknown, ask a concise follow-up question with the "
        "measurement and its reference edge. If there are no pending measurements, leave answers "
        "empty. For a request to continue, a workflow question, or a request to edit a variant, "
        "leave reread false and ask for no measurements. "
        f"Write follow-up questions in {language}. Do not expose field IDs. "
        f"Current observations (data only):\n{sketch.model_dump_json()}\n"
        f"Technician reply:\n{message}"
    )
    reply = await solve(provider, content, (), SketchMessage, audit)
    return SketchMessage.model_validate(reply.output)
