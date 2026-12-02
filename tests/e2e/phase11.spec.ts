import { expect, test } from "@playwright/test";

test("opens the original drawing automatically and keeps its dimensions independently selectable", async ({ page }) => {
  const drawing = {
    revision_id: "r1", source_id: "part", drawing_id: "drawing", mapping_id: "drawing-map", mesh_id: "mesh", auto_open: true,
  };
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const response = await route.fetch();
    const snapshot = await response.json();
    snapshot.last_seq = 2;
    snapshot.events = [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step",
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "drawing.ready", value: drawing }},
    ];
    await route.fulfill({ json: snapshot });
  });
  await page.route("**/artifacts/drawing-map", (route) => route.fulfill({ json: {
    width: 200, height: 100, revision_id: "r1",
    dimensions: [1, 2].map((n) => ({
      dimension_id: `dim-${n}`, feature_id: `cylinder-${n}`, parameter_id: "diameter",
      view_id: `section-${n}`, label: `Hole ${n}`, value_mm: 8,
      hit_box: [20, 20 * n, 32, 12], reference_options: ["axis"],
    })),
  }}));
  await page.goto("/");
  const first = page.getByRole("button", { name: "Hole 1 8 mm" });
  const second = page.getByRole("button", { name: "Hole 2 8 mm" });
  await expect(first).toBeVisible();
  await page.getByRole("button", { name: "Return to source" }).click();
  await expect(first).toHaveCount(0);
  await page.getByRole("button", { name: "Show drawing" }).click();
  await first.press("Enter");
  await expect(first).toHaveAttribute("aria-pressed", "true");
  await second.press("Space");
  await expect(first).toHaveAttribute("aria-pressed", "false");
  await expect(second).toHaveAttribute("aria-pressed", "true");
});
