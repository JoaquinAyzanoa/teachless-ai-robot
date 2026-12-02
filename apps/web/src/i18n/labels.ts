import type { Copy } from "./text";

const points: Record<string, keyof Copy> = {
  safe: "safePoint", grasp: "graspPoint", tray_approach: "trayApproach",
  seat_approach: "fixtureApproach", seat: "placementPoint",
};
const frames: Record<string, keyof Copy> = {
  cell: "robotCell", part: "part", tray: "tray", seat: "fixture", home: "homeFrame",
};
const fields: Record<string, keyof Copy> = {
  "part.length": "partLength", "part.width": "partWidth", "part.height": "partHeight",
  "grasp.x": "graspX", "tray_approach.z": "trayApproachZ",
  length: "partLength", width: "partWidth", height: "partHeight",
};
const movements: Record<string, keyof Copy> = {
  start: "start", safe: "safePoint", open: "openGripper", approach: "approach", lower: "lowerPart",
  close: "closeGripper", lift: "liftPart", transfer: "transfer", "lower-seat": "lowerFixture",
  release: "releasePart", withdraw: "withdraw", return: "returnSafe",
};
const orientations: Record<string, keyof Copy> = {
  base0: "base", base90: "baseRotated", left: "leftSide", right: "rightSide",
};

export function pointLabel(id: string, copy: Copy, index?: number) {
  return points[id] ? copy[points[id]] : index === undefined ? copy.point : `${copy.point} ${index + 1}`;
}

export function frameLabel(id: string, copy: Copy) {
  return copy[frames[id] ?? "frame"];
}

export function fieldLabel(id: string, copy: Copy, fallback: keyof Copy = "parameter") {
  return copy[fields[id] ?? fallback];
}

export function movementLabel(id: string, copy: Copy) {
  return movements[id] ? copy[movements[id]] : undefined;
}

export function scenarioLabel(id: string, copy: Copy) {
  const pickup = /^([AB])-base-([mp])(\d+)$/.exec(id);
  if (pickup) return `${copy.pickupPosition} ${pickup[1]} · ${pickup[2] === "m" ? "−" : "+"}${pickup[3]}°`;
  const match = /^([AB])-(base0|base90|left|right)$/.exec(id);
  return match ? `${copy.tray} ${match[1]} · ${copy[orientations[match[2]]]}` : copy.scenarios;
}

const simulationReasons: Record<string, keyof Copy> = {
  "no compatible grasp": "noCompatibleGrasp",
  collision: "collision", "insufficient clearance": "clearance",
  "sampling budget exhausted": "samplingLimit", "support contact missing": "supportMissing",
  "grasp contact missing": "graspMissing",
  "part did not center": "partNotCentered",
  "part overhangs receiving tray": "receivingOverhang",
  "point outside cell workspace": "workspaceLimit", "joint limit exceeded": "jointLimit",
  "no feasible inverse-kinematics solution": "validationPoseUnverified",
  "tcp pose did not converge within tolerance": "validationPoseUnverified",
  "linear motion has a discontinuous ik branch": "validationPoseUnverified",
};

export function simulationReason(reason: string, copy: Copy) {
  if (reason.startsWith("No clearance-checked path")) return copy.noClearPath;
  return copy[simulationReasons[reason.toLowerCase()] ?? "simulationIssue"];
}

export function validationInterruption(event: { type: string; code?: string; message?: string } | undefined, copy: Copy) {
  if (event?.type !== "RUN_ERROR") return undefined;
  if (event.code === "cancelled") return copy.validationCancelled;
  if (event.code === "superseded" || event.message === "Candidate geometry revision is stale") return copy.validationSuperseded;
  return event.message === "Worker stopped" ? copy.validationWorkerStopped : copy.validationTechnicalFailure;
}

const ruleReasons: Record<string, keyof Copy> = {
  missing_rule: "missingRule", conflicting_rules: "conflictingRules", missing_input: "missingRuleInput",
  grasp_outside_part: "graspOutside", reach: "unreachable",
};

export function ruleReason(reason: string, copy: Copy) {
  return copy[ruleReasons[reason] ?? "pendingPoints"];
}

const geometryReasons: Record<string, keyof Copy> = {
  "missing-cylinder": "missingCylinder", diameter_mm: "diameterDifference",
  depth_mm: "depthDifference", "through-hole-unverified": "throughUnverified",
  "measure-unverified": "measureUnverified", "measurement-difference": "measureMismatch",
};

export function geometryReason(reason: string, copy: Copy) {
  return copy[geometryReasons[reason] ?? "geometryDifference"];
}

export function operationError(message: string, copy: Copy, operation?: string) {
  const floor = /^Pocket depth and floor thickness must both be positive within the (.+) mm total height$/.exec(message);
  if (floor) return `${copy.pocketFloorLimit} ${floor[1]} mm.`;
  if (message === "The resulting dimension must be finite and positive") return copy.positiveDimension;
  if (message.includes("pocket must stay within the part")) return copy.pocketBoundsError;
  if (message.includes("pocket would cross another feature")) return copy.pocketIntersectionError;
  if (/^(Variant could not preserve|The pocket change did not match)/.test(message)) return copy.variantPreservationError;
  if (message.includes("Upload an individual STEP")) return copy.singlePartStep;
  if (message.includes("Claude")) return copy.modelUnavailable;
  if (/^(Invalid STEP file|STEP contains an invalid solid|Could not import the STEP)/.test(message)) return copy.invalidStep;
  return operation === "edit_parameter" ? displayExplanation(message) || copy.actionError : undefined;
}

export function displayExplanation(value: string) {
  return value
    .replace(/\b(?:upload|model|variant|candidate|rule-set|batch|program)-[\da-f]{8,}\b/gi, "")
    .replace(/\bhist-(?:train|holdout)-\d+\b/gi, "")
    .replace(/\b(?:[\da-f]{32,64}|[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12})\b/gi, "")
    .replace(/\s+([.,:!?])/g, "$1")
    .trim();
}


export function componentLabel(id: string, copy: Copy) {
  const values: Record<string, keyof Copy> = {
    table: "workTable", tray: "pickupTray", receiving_tray: "receivingTray",
    fixture_left: "supportPost", fixture_right: "supportPost", "robot/forearm_link": "forearm",
    back_guard: "guard", part: "part", piece: "part", piece_body: "part",
  };
  if (id.startsWith("robot/gripper/")) return copy.gripper;
  if (id.startsWith("robot/wrist_")) return copy.robotWrist;
  return values[id] ? copy[values[id]] : undefined;
}

export function contextLabel(value: string, copy: Copy) {
  if (value === "Standard tray") return copy.standardTray;
  if (value === "Tall locator installed") return copy.tallLocator;
  return displayExplanation(value);
}

export function dimensionLabel(value: string) {
  return value.replace(/^Cylinder-(\d+) /i, "Cylinder $1 ");
}
