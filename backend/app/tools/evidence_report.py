"""Standalone evidence report for the approved release."""

import html
import re


COPY = {
    "en": {
        "title": "Robot variant release", "simulation": "Validation",
        "decision": "Technician approval", "scenario": "Scenario", "clearance": "Clearance (mm)",
        "samples": "Samples", "rule": "Rule and evidence",
        "passed": "Passed", "approved": "Approved",
        "points": "Program points", "review": "Reviewed rule",
        "before": "Before", "after": "After", "conserved": "Original cell reference preserved",
        "exception": "Historical exception", "step": "Maximum sampled movement (mm)",
        "point": "Point", "frame": "Coordinate frame", "parameter": "Part measurement", "tray": "Tray",
        "pickup": "Pickup position",
        "points_by_id": {"safe": "Safe position", "grasp": "Grasp point", "tray_approach": "Approach tray",
                         "seat_approach": "Approach fixture", "seat": "Placement point"},
        "frames": {"part": "Part", "tray": "Tray", "seat": "Fixture", "home": "Home reference", "cell": "Robot cell"},
        "orientations": {"base0": "Base", "base90": "Base rotated 90°", "left": "Left side", "right": "Right side"},
        "fields": {"part.length": "Part length", "part.width": "Part width", "part.height": "Part height"},
    },
    "de": {
        "title": "Freigabe der Robotervariante", "simulation": "Validierung",
        "decision": "Technische Freigabe", "scenario": "Szenario", "clearance": "Abstand (mm)",
        "samples": "Stützstellen", "rule": "Regel und Nachweis",
        "passed": "Bestanden", "approved": "Freigegeben",
        "points": "Programmpunkte", "review": "Geprüfte Regel",
        "before": "Vorher", "after": "Nachher", "conserved": "Ursprünglicher Zellenbezug beibehalten",
        "exception": "Historische Ausnahme", "step": "Maximale Bewegung je Stützstelle (mm)",
        "point": "Punkt", "frame": "Koordinatensystem", "parameter": "Bauteilmaß", "tray": "Ablage",
        "pickup": "Greifposition",
        "points_by_id": {"safe": "Sichere Position", "grasp": "Greifpunkt", "tray_approach": "Ablage anfahren",
                         "seat_approach": "Vorrichtung anfahren", "seat": "Ablagepunkt"},
        "frames": {"part": "Bauteil", "tray": "Ablage", "seat": "Vorrichtung", "home": "Ausgangsbezug", "cell": "Roboterzelle"},
        "orientations": {"base0": "Basis", "base90": "Basis um 90° gedreht", "left": "Linke Seite", "right": "Rechte Seite"},
        "fields": {"part.length": "Bauteillänge", "part.width": "Bauteilbreite", "part.height": "Bauteilhöhe"},
    },
}


def scenario_label(identifier, copy):
    match = re.fullmatch(r"([AB])-base-([mp])(\d+)", identifier)
    if match:
        position, sign, angle = match.groups()
        return f"{copy['pickup']} {position} · {'−' if sign == 'm' else '+'}{angle}°"
    tray, _, orientation = identifier.partition("-")
    if tray in {"A", "B"} and orientation in copy["orientations"]:
        return f"{copy['tray']} {tray} · {copy['orientations'][orientation]}"
    return copy["scenario"]


def formula(expr, copy):
    match expr["op"]:
        case "constant":
            return f"{expr['value_mm']} mm"
        case "field":
            return copy["fields"].get(expr["id"], copy["parameter"])
        case "scale":
            return f"{expr['factor']} × ({formula(expr['arg'], copy)})"
        case "add" | "subtract":
            operator = "+" if expr["op"] == "add" else "−"
            return f"({formula(expr['left'], copy)} {operator} {formula(expr['right'], copy)})"


def render(locale, release, report, evidence):
    copy = COPY[locale]

    def escape(value):
        return html.escape(str(value))

    def pair(label, value):
        return f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>"

    simulations = "".join(
        f"<tr><th>{escape(scenario_label(row['scenario_id'], copy))}</th><td>{copy['passed']}</td>"
        f"<td>{row['minimum_mm']:.2f}</td><td>{row['samples']}</td>"
        f"<td>{row['maximum_sample_motion_mm']:.3f}</td></tr>"
        for row in report["results"]
    )
    calculations = []
    for item in evidence:
        point = item["point"]
        details = item["explanation"]
        entry = details.get("entry")
        label = copy["points_by_id"].get(point["point_id"], copy["point"])
        frame = copy["frames"].get(point["frame_id"], copy["frame"])
        output = [f"<h3>{escape(label)} · {escape(frame)}</h3><dl>"]
        if entry:
            output.extend([
                pair(copy["before"], details.get("previous_mm")), pair(copy["after"], details["value_mm"]),
                pair(copy["review"], entry["rule"]["explanation"]),
                pair(copy["rule"], formula(entry["rule"]["expr"], copy)),
            ])
            for row in entry.get("train", []):
                if not row["passed"]:
                    output.append(pair(copy["exception"], f"{row['error_mm']} mm"))
        else:
            output.append(pair(copy["points"], copy["conserved"]))
        output.append("</dl>")
        calculations.append("".join(output))
    approval = pair(copy["decision"], copy["approved"])
    if release["comment"]:
        approval += f"<dd>{escape(release['comment'])}</dd>"
    metadata = "".join(
        f'<meta name="{name}" content="{escape(value)}">'
        for name, value in (
            ("program-revision", release["candidate_revision"]), ("geometry-revision", release["geometry_revision"]),
            ("validation-profile", report["profile_id"]), ("program-sha256", release["digest"]),
        )
    )
    return f"""<!doctype html>
<html lang="{locale}"><meta charset="utf-8">{metadata}<title>{copy["title"]}</title>
<style>body{{font:16px system-ui;color:#0b1b33;margin:2.5rem auto;max-width:960px;padding:1rem}}
h1,h2,h3{{color:#0d2a52}}dt{{font-weight:600}}dd{{margin:0 0 .65rem;overflow-wrap:anywhere}}
table{{width:100%;border-collapse:collapse}}td,th{{padding:8px;border:1px solid #e2e9f2;text-align:left}}</style>
<h1>{copy["title"]}</h1><dl>{approval}</dl>
<h2>{copy["simulation"]} · 8/8</h2>
<table><thead><tr><th>{copy["scenario"]}</th><th>{copy["simulation"]}</th><th>{copy["clearance"]}</th>
<th>{copy["samples"]}</th><th>{copy["step"]}</th></tr></thead><tbody>{simulations}</tbody></table>
<h2>{copy["points"]}</h2>{"".join(calculations)}
</html>"""
