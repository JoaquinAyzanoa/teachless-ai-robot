"""Compare CAD measurements with the limits of the configured tool and trays."""

import xml.etree.ElementTree as ET

import numpy as np

from backend.app.domain.capability import CapabilityCheck
from backend.app.tools.cell import cell_scene_path, frames, robot_policy, scenarios
from backend.app.tools.robotics.frames import fit_support, placement_pose, rotated_bounds
from backend.app.tools.robotics.grasp_binding import geometric_grasps, grasps_for_pose


def tray_bounds(cell_version):
    world = ET.parse(cell_scene_path(cell_version)).getroot().find("worldbody")
    bounds = {}
    for geom in world.findall("geom"):
        if geom.attrib["name"] in {"tray", "receiving_tray"}:
            center = np.array([float(v) for v in geom.attrib["pos"].split()[:2]]) * 1000
            half = np.array([float(v) for v in geom.attrib["size"].split()[:2]]) * 1000
            bounds[geom.attrib["name"]] = (center - half, center + half)
    return bounds


def footprint_check(scenario_id, point_id, constraint, pose, size, bounds):
    low, high = rotated_bounds(pose.rotation, size)
    origin = np.asarray(pose.xyz_mm[:2])
    tray_low, tray_high = bounds
    overshoot = max(0.0, float(np.max(tray_low - (low[:2] + origin))),
                    float(np.max((high[:2] + origin) - tray_high)))
    return CapabilityCheck(constraint=constraint, point_id=point_id, scenario_id=scenario_id,
                           passed=overshoot <= 1e-6, measured_mm=round(overshoot, 6), maximum_mm=0)


def assess_capability(program, mesh):
    """Return the allowed grasps and the evidence for every required pose."""
    grasp_x = next(point.xyz_mm[0] for point in program.points if point.point_id == "grasp")
    geometry = geometric_grasps(mesh, grasp_x_mm=grasp_x)
    if program.scenario_input == "fixed-pickup":
        geometry = tuple(support.model_copy(update={
            "pairs": tuple(pair for pair in support.pairs
                           if np.argmax(np.abs(np.subtract(*pair.contact_points_mm))) == 1),
        }) for support in geometry)
    minimum, maximum = robot_policy().gripper_aperture_mm
    allowed = tuple(support.model_copy(update={
        "pairs": tuple(pair for pair in support.pairs if minimum <= pair.width_mm <= maximum),
    }) for support in geometry)
    checks = []
    cell_frames = frames(program.cell_version)
    trays = tray_bounds(program.cell_version)
    size = program.part_size_mm
    for scenario in scenarios(program.cell_version):
        fitted = fit_support(scenario, size)
        pickup = cell_frames[fitted.pose.parent].compose(fitted.pose)
        pairs = grasps_for_pose(geometry, pickup.rotation)
        feasible = grasps_for_pose(allowed, pickup.rotation)
        if pairs:
            required = feasible[0] if feasible else min(
                pairs, key=lambda pair: max(minimum - pair.width_mm, pair.width_mm - maximum),
            )
            checks.append(CapabilityCheck(constraint="gripper_aperture", point_id="grasp",
                                          scenario_id=scenario.scenario_id, passed=bool(feasible),
                                          measured_mm=required.width_mm, minimum_mm=minimum, maximum_mm=maximum))
        else:
            checks.append(CapabilityCheck(constraint="planar_grasp", point_id="grasp",
                                          scenario_id=scenario.scenario_id, passed=False))
        checks.append(footprint_check(scenario.scenario_id, "tray_approach", "pickup_footprint",
                                     pickup, size, trays["tray"]))
        if "receiving_tray" in trays:
            seat = placement_pose(program, pickup, cell_frames)
            checks.append(footprint_check(scenario.scenario_id, "seat", "receiving_footprint",
                                         seat, size, trays["receiving_tray"]))
    return allowed, tuple(checks)


def capability_evidence(program, mesh):
    supports, assessment = assess_capability(program, mesh)
    checks = {}
    for check in assessment:
        checks.setdefault(check.point_id, []).append(check.model_dump(mode="json", exclude_none=True))
    pending = []
    for point_id, results in checks.items():
        failures = [check for check in results if not check["passed"]]
        if failures:
            pending.append({"point_id": point_id, "reason": "capability", "checks": failures})
    return supports, checks, pending
