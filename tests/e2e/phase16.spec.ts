import { expect, test } from "@playwright/test";

test("play the prepared reference, pause, and orbit without advancing time", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Attach STEP or photo").setInputFiles("fixtures/parts/housing/housing.step");
  const draft = page.getByRole("textbox", { name: "Describe the part change…" });
  await draft.fill("Inspect the original STEP.");
  await expect(page.getByText("3D preview · Send a message to start CAD")).toBeVisible({ timeout: 15_000 });
  await draft.press("Enter");
  await expect(page.getByText("Inspect the original STEP.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Play original simulation" }).click({ timeout: 20_000 });
  await page.getByRole("button", { name: "Play", exact: true }).click({ timeout: 10_000 });
  const control = page.getByLabel("Playback time");
  await expect.poll(async () => Number(await control.inputValue())).toBeGreaterThan(0.1);
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  const stopped = await control.inputValue();
  const canvas = page.locator("canvas[aria-label='Robot simulation']");
  const bounds = await canvas.boundingBox();
  if (!bounds) throw new Error("Missing robot viewport");
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
  await page.mouse.down();
  await page.mouse.move(bounds.x + bounds.width * .6, bounds.y + bounds.height * .6, { steps: 4 });
  await page.mouse.up();
  expect(await control.inputValue()).toBe(stopped);
});

test("inspect both proposed faces, correct the pair in 3D and submit the selected revision", async ({ page }) => {
  const box = {
    schema_version: "mesh.v1", revision_id: "mesh-revision", bounds_mm: [[0, 0, 0], [78, 40, 16]],
    vertices: [0, 0, 0, 0, 0, 16, 0, 40, 0, 0, 40, 16, 78, 0, 0, 78, 0, 16, 78, 40, 0, 78, 40, 16],
    indices: [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
      .flatMap(([a, b, c, d]) => [a, b, c, a, c, d]),
    faces: Array.from({ length: 6 }, (_, index) => ({ face_id: `face-${index}`, start: 2 * index, count: 2 })),
  };
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const source = await (await route.fetch()).json();
    await route.fulfill({ json: { ...source, last_seq: 4, events: [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "custom", revision_id: "upload", kind: "step", filename: "piece.step",
      } } },
      { seq: 2, event: { type: "CUSTOM", name: "mesh.ready", value: {
        artifact_id: "mesh", source_id: "custom",
      } } },
      { seq: 3, event: { type: "CUSTOM", name: "chat.message", value: { text: "Inspect this part", artifact_id: "custom" } } },
      { seq: 4, event: { type: "CUSTOM", name: "simulation.binding", value: {
        artifact_id: "mesh", source_id: "custom", revision_id: "mesh-revision",
        proposals: [
          { support: "base0", support_faces: ["face-4"], pairs: [
            { faces: ["face-2", "face-3"], width_mm: 40 },
            { faces: ["face-0", "face-1"], width_mm: 78 },
          ] },
          { support: "left", support_faces: ["face-2"], pairs: [] },
        ],
      } } },
    ] } });
  });
  await page.route("**/artifacts/mesh", (route) => route.fulfill({ json: box }));
  let sent: unknown;
  await page.route("**/commands", (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({ json: { job_id: "grasp" }, status: 202 });
  });
  await page.goto("/");
  const review = page.getByRole("region", { name: "Grasp faces" });
  const first = review.getByRole("combobox", { name: "First grasp face", exact: true });
  const second = review.getByRole("combobox", { name: "Second grasp face", exact: true });
  const confirm = review.getByRole("button", { name: "Confirm grasp faces" });
  await expect(first).toHaveValue("face-2");
  await expect(first.locator("option:checked")).toHaveText("Face 3");
  await expect(second).toHaveValue("face-3");
  const canvas = page.locator("canvas[aria-label='3D part']");
  await expect(canvas).toBeVisible();
  await review.getByRole("button", { name: "View first grasp face" }).click();
  const sideA = await canvas.screenshot();
  await review.getByRole("button", { name: "View second grasp face" }).click();
  expect((await canvas.screenshot()).equals(sideA)).toBe(false);
  await first.selectOption("face-0");
  await expect(confirm).toBeDisabled();
  await review.getByRole("button", { name: "View first grasp face" }).click();
  await first.selectOption("");
  await first.focus();
  await canvas.click();
  await expect(first).toHaveValue("face-0");
  await second.selectOption("face-1");
  await expect(review).toContainText("78 mm");
  await confirm.click();
  await expect.poll(() => sent).toMatchObject({
    kind: "simulate_reference", payload: {
      artifact_id: "mesh", mesh_revision: "mesh-revision", support: "base0", grasp_faces: ["face-0", "face-1"],
    },
  });
});
