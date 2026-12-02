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
  await page.goto("/");
  await page.getByRole("button", { name: "Grasp point", exact: true }).click();
  const panel = page.getByRole("region", { name: "Point evidence" });
  await expect(panel).toBeVisible();
  await expect(panel.getByText("Grasp point", { exact: true })).toHaveCount(2);
  await expect(panel.getByText("variant-66a8245d")).toHaveCount(0);
  await panel.getByLabel("Graph node").selectOption("length");
  await expect(panel.getByRole("link", { name: "Open source" })).toHaveAttribute("href", /approved-svg\?presentation=true#inspect-dim-length$/);
  await panel.getByLabel("Graph node").selectOption("calc");
  await expect(panel.getByText("60 mm", { exact: true })).toBeVisible();
});
