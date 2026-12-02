import { expect, test } from "@playwright/test";

test("mark the left dimension on a zoomed drawing and submit that exact ID", async ({ page }) => {
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const source = await (await route.fetch()).json();
    await route.fulfill({ json: { ...source, active_revision: "approved-r1", last_seq: 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step",
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "drawing.ready", value: {
        source_id: "part", revision_id: "approved-r1", mapping_id: "map", drawing_id: "drawing",
      }}},
    ] } });
  });
  await page.route("**/artifacts/map", (route) => route.fulfill({ json: {
    width: 200, height: 100, revision_id: "approved-r1",
    dimensions: [1, 2].map((n) => ({
      dimension_id: `dim-${n}`, feature_id: `cylinder-${n}`, parameter_id: "diameter",
      view_id: "top", label: `Hole ${n}`, value_mm: 8,
      hit_box: [20 * n, 20 * n, 14, 14], reference_options: ["axis"],
    })),
  }}));
  let sent: unknown;
  await page.route("**/commands", (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "edit" } });
  });
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Show drawing" }).click();
  await page.getByRole("button", { name: "+", exact: true }).click();
  const left = page.getByRole("button", { name: "Hole 1 8 mm" });
  const rect = await left.boundingBox();
  if (!rect) throw new Error("Missing selectable left hole");
  await page.mouse.move(rect.x - 6, rect.y + rect.height / 2);
  await page.mouse.down();
  await page.mouse.move(rect.x + rect.width * .75, rect.y + rect.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect(left).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("textbox", { name: "Describe the part change…" }).fill("Add 2 mm");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect.poll(() => sent).toMatchObject({
    kind: "edit_parameter", revision_id: "approved-r1",
    payload: { dimension_id: "dim-1", mapping_id: "map", reference: "axis" },
  });
});

test("the pending variant opens its own 3D mesh", async ({ page }) => {
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const source = await (await route.fetch()).json();
    await route.fulfill({ json: { ...source, active_revision: "approved-r1", last_seq: 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step",
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "variant.ready", value: {
        parent_revision: "approved-r1", revision_id: "variant-r2", mesh_id: "variant-mesh",
        drawing_id: "variant-drawing", mapping_id: "variant-map", before_mm: 100, after_mm: 120,
      }}},
    ] } });
  });
  await page.route("**/artifacts/variant-mesh", (route) => route.fulfill({ json: {
    schema_version: "mesh.v1", revision_id: "variant-r2",
    bounds_mm: [[0, 0, 0], [120, 10, 0]], vertices: [0, 0, 0, 120, 0, 0, 0, 10, 0],
    indices: [0, 1, 2], faces: [{ face_id: "face-0", start: 0, count: 1 }],
  } }));
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Show variant solid" }).click();
  await expect(page.getByText("Variant · variant-r2")).toBeVisible();
  await expect(page.locator("canvas[aria-label='3D part']")).toBeVisible();
});
