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
      { id: "calc", label: "Center rule", type: "Calculation", previous_mm: 50, value_mm: 60 },
    ],
    edges: [{ id: "link", source: "p1", target: "calc", label: "DERIVED_FROM" }],
  }}));
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "grasp", exact: true }).click();
  const panel = page.getByRole("region", { name: "Point evidence" });
  await expect(panel).toBeVisible();
  await panel.getByLabel("Graph node").selectOption("calc");
  await expect(panel.getByText("60 mm", { exact: true })).toBeVisible();
});
