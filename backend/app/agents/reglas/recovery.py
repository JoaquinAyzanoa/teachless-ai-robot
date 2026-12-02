from backend.app.tools.cell import grip_recovery


def suggest_grip_correction(batch: dict) -> dict | None:
    if batch.get("grip_profile", "standard") != "standard":
        return None
    cell = batch.get("cell_version")
    if not cell or not (procedure := grip_recovery(cell)):
        return None
    matched = [row["scenario_id"] for row in batch["results"] if procedure.matches(row)]
    if not matched:
        return None
    return {
        "grip_profile": procedure.grip_profile,
        "grip_depth_mm": procedure.settings.grip_depth_mm,
        "reason": procedure.reason,
        "procedure": {
            "id": procedure.procedure_id, "revision": procedure.revision,
            "cell_version": procedure.cell_version, "source": procedure.source.model_dump(mode="json"),
            "settings": procedure.settings.model_dump(mode="json"),
            "matched_scenarios": matched,
        },
    }


def saved_batch_proposal(batch: dict) -> dict | None:
    proposal = batch.get("proposal")
    # Resolve older reports that predate the procedure or its provenance.
    if (not proposal and "grip_profile" not in batch) or (
        proposal and proposal.get("grip_profile") == "gradual" and not proposal.get("procedure")
    ):
        return suggest_grip_correction(batch)
    return proposal
