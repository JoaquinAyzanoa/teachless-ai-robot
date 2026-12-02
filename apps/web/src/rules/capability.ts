import type { Copy } from "../i18n/text";

const labels = {
  gripper_aperture: "apertureCheck", planar_grasp: "planarCheck",
  pickup_footprint: "pickupCheck", receiving_footprint: "receivingCheck",
} as const;

export type CapabilityCheck = {
  constraint: keyof typeof labels; scenario_id: string; passed: boolean;
  measured_mm?: number; minimum_mm?: number; maximum_mm?: number;
};

export function capabilityLabel(check: CapabilityCheck, copy: Copy) {
  return copy[labels[check.constraint]];
}

export function capabilityDetail(check: CapabilityCheck, copy: Copy) {
  const format = (value: number | undefined) => value?.toFixed(2).replace(/\.?0+$/, "");
  if (check.constraint === "planar_grasp") return copy.planarMissing;
  const measured = format(check.measured_mm);
  if (check.constraint === "gripper_aperture") {
    return `${copy.requiredOpening} ${measured} mm · ${copy.supportedOpening} ${format(check.minimum_mm)}–${format(check.maximum_mm)} mm`;
  }
  return `${copy.trayOverhang} ${measured} mm · ${copy.clearanceLimit} ${format(check.maximum_mm)} mm`;
}
