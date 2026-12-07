import { expect, test } from "@playwright/test";

test("a point opens its versioned evidence graph", async ({ page }) => {
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "v1", last_seq: 1, events: [
      { seq: 1, event: { type: "CUSTOM", name: "candidate.ready", value: {
        revision_id: "c1", geometry_revision: "v1", artifact_id: "program",
        points: [{ point_id: "grasp", frame_id: "part", xyz_mm: [60, 20, 8] }],
      }}},
    ] } });
  });
  await page.route("**/candidates/c1/points/grasp/evidence", (route) => route.fulfill({ json: {
    status: "ready", root_id: "p1",
    nodes: [
      { id: "p1", label: "grasp", type: "Point", revision: "c1", frame: "part" },
      { id: "calc", label: "grasp.x", type: "Calculation", previous_mm: 50, value_mm: 60 },
      { id: "geometry", label: "variant-66a8245d", type: "PartRevision", revision: "variant-66a8245d" },
      { id: "length", label: "part.length", type: "Dimension", artifact_id: "approved-svg", dimension_id: "dim-length", view: "top" },
    ],
    edges: [{ id: "link", source: "p1", target: "calc", label: "DERIVED_FROM" }],
  }}));
  await page.goto("/demo");
  await page.getByRole("button", { name: "Grasp point", exact: true }).click();
  const panel = page.getByRole("region", { name: "Point evidence" });
  await expect(panel).toBeVisible();
  expect((await panel.locator(".graph-canvas").boundingBox())?.height).toBeLessThanOrEqual(300);
  await expect(panel.getByText("Grasp point", { exact: true })).toHaveCount(2);
  await expect(panel.getByText("variant-66a8245d")).toHaveCount(0);
  await panel.getByLabel("Graph node").selectOption("length");
  await expect(panel.getByRole("link", { name: "Open source" })).toHaveAttribute("href", /approved-svg\?presentation=true#inspect-dim-length$/);
  await panel.getByLabel("Graph node").selectOption("calc");
  await expect(panel.getByText("60 mm", { exact: true })).toBeVisible();
});

test("an incompatible grasp exposes the required opening and the evidence without offering simulation", async ({ page }) => {
  const check = { constraint: "gripper_aperture", scenario_id: "A-base0", passed: false,
    measured_mm: 115, minimum_mm: 4, maximum_mm: 85 };
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "v1", last_seq: 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "candidate.ready", value: {
        revision_id: "superseded", geometry_revision: "v1", artifact_id: "previous", points: [],
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "candidate.pending", value: {
        rule_set_id: "reviewed", revision_id: "v1", evidence_revision_id: "blocked",
        points: [{ point_id: "grasp", reason: "capability", checks: [check] }],
      }}},
    ] } });
  });
  await page.route("**/candidates/blocked/points/grasp/evidence", (route) => route.fulfill({ json: {
    status: "ready", root_id: "point",
    nodes: [
      { id: "point", label: "grasp", type: "Point" },
      { id: "check", label: check.constraint, type: "CapabilityCheck", ...check },
    ],
    edges: [{ id: "link", source: "point", target: "check", label: "CHECKED_BY" }],
  }}));
  await page.goto("/demo");
  const chat = page.getByRole("region", { name: "Conversation" });
  await expect(chat.getByText("Program blocked by cell limits")).toBeVisible();
  await expect(chat.getByText(/Required opening 115 mm · Supported opening 4–85 mm/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Scenario validation" })).toHaveCount(0);
  await chat.getByRole("button", { name: "View check evidence · Grasp point" }).click();
  const graph = page.getByRole("region", { name: "Point evidence" });
  await graph.getByLabel("Graph node").selectOption("check");
  await expect(graph.getByText(/Outside limits · Required opening 115 mm/)).toBeVisible();
});
