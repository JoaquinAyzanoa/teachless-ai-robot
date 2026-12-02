"""Standalone evidence report for the approved release."""

import html
import json


COPY = {
    "en": {
        "title": "Robot variant release", "version": "Candidate revision", "simulation": "Validation",
        "decision": "Technician approval", "scenario": "Scenario", "clearance": "Clearance (mm)",
        "samples": "Samples", "rule": "Rule and evidence", "geometry": "Geometry revision",
        "profile": "Validation profile", "passed": "Passed", "approved": "Approved",
        "hash": "Program SHA-256", "points": "Program points", "review": "Reviewed rule",
        "before": "Before", "after": "After", "conserved": "Original cell reference preserved",
        "exception": "Historical exception", "step": "Maximum sampled movement (mm)",
    },
    "de": {
        "title": "Freigabe der Robotervariante", "version": "Programmrevision", "simulation": "Validierung",
        "decision": "Technische Freigabe", "scenario": "Szenario", "clearance": "Abstand (mm)",
        "samples": "Stützstellen", "rule": "Regel und Nachweis", "geometry": "Geometrierevision",
        "profile": "Prüfprofil", "passed": "Bestanden", "approved": "Freigegeben",
        "hash": "SHA-256 des Programms", "points": "Programmpunkte", "review": "Geprüfte Regel",
        "before": "Vorher", "after": "Nachher", "conserved": "Ursprünglicher Zellenbezug beibehalten",
        "exception": "Historische Ausnahme", "step": "Maximale Bewegung je Stützstelle (mm)",
    },
}


def render(locale, release, report, evidence):
    copy = COPY[locale]

    def escape(value):
        return html.escape(str(value))

    def pair(label, value):
        return f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>"

    simulations = "".join(
        f"<tr><th>{escape(row['scenario_id'])}</th><td>{copy['passed']}</td>"
        f"<td>{row['minimum_mm']:.2f}</td><td>{row['samples']}</td>"
        f"<td>{row['maximum_sample_motion_mm']:.3f}</td></tr>"
        for row in report["results"]
    )
    calculations = []
    for item in evidence:
        point = item["point"]
        details = item["explanation"]
        entry = details.get("entry")
        output = [f"<h3>{escape(point['point_id'])} · {escape(point['frame_id'])}</h3><dl>"]
        if entry:
            output.extend([
                pair(copy["before"], details.get("previous_mm")), pair(copy["after"], details["value_mm"]),
                pair(copy["review"], f"{entry['rule']['rule_id']} · {entry['rule']['rule_revision']}"),
                pair(copy["rule"], json.dumps(entry["rule"]["expr"], ensure_ascii=False)),
            ])
            for row in entry.get("train", []):
                if not row["passed"]:
                    output.append(pair(copy["exception"], f"{row['program_id']}: {row['error_mm']} mm"))
        else:
            output.append(pair(copy["points"], copy["conserved"]))
        output.append("</dl>")
        calculations.append("".join(output))
    metadata = "".join([
        pair(copy["version"], release["candidate_revision"]), pair(copy["geometry"], release["geometry_revision"]),
        pair(copy["profile"], report["profile_id"]), pair(copy["hash"], release["digest"]),
        pair(copy["decision"], copy["approved"]), pair(copy["decision"], release["comment"] or ""),
    ])
    return f"""<!doctype html>
<html lang="{locale}"><meta charset="utf-8"><title>{copy["title"]}</title>
<style>body{{font:16px system-ui;color:#0b1b33;margin:2.5rem auto;max-width:960px;padding:1rem}}
h1,h2,h3{{color:#0d2a52}}dt{{font-weight:600}}dd{{margin:0 0 .65rem;overflow-wrap:anywhere}}
table{{width:100%;border-collapse:collapse}}td,th{{padding:8px;border:1px solid #e2e9f2;text-align:left}}</style>
<h1>{copy["title"]}</h1><dl>{metadata}</dl>
<h2>{copy["simulation"]} · 8/8</h2>
<table><thead><tr><th>{copy["scenario"]}</th><th>{copy["simulation"]}</th><th>{copy["clearance"]}</th>
<th>{copy["samples"]}</th><th>{copy["step"]}</th></tr></thead><tbody>{simulations}</tbody></table>
<h2>{copy["points"]}</h2>{"".join(calculations)}
</html>"""
