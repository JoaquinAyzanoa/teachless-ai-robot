from backend.app.domain.program import GRADUAL_GRIP_DEPTH_MM


def suggest_grip_correction(batch: dict) -> dict | None:
    if batch.get("cell_version") != "cell-v3" or batch.get("grip_profile", "standard") != "standard":
        return None
    for row in batch["results"]:
        failure = row.get("diagnostic") or {}
        if row["status"] == "passed" or failure.get("step") != "close":
            continue
        reason = failure.get("reason")
        tray_contact = reason == "collision" and set(failure.get("geometries", ())) == {"tray", "piece_body"}
        if tray_contact or reason in {"part did not center", "grasp contact missing"}:
            return {
                "grip_profile": "gradual",
                "grip_depth_mm": GRADUAL_GRIP_DEPTH_MM,
                "reason": "Lower the jaws for more side contact, close more slowly and allow the part to settle before lifting.",
            }
    return None
