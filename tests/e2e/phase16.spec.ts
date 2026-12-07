import { expect, test } from "@playwright/test";

test("play the prepared reference, pause, and orbit without advancing time", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/demo");
  await page.getByLabel("Attach STEP or photo").setInputFiles("fixtures/parts/housing/housing.step");
  const draft = page.getByRole("textbox", { name: "Describe the part change…" });
  await draft.fill("Inspect the original STEP.");
  await expect(page.getByText("3D preview · Send a message to start CAD")).toBeVisible({ timeout: 15_000 });
  await draft.press("Enter");
  await expect(page.getByText("Inspect the original STEP.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Play original simulation" }).click({ timeout: 20_000 });
  const result = page.getByRole("region", { name: "Original simulation" });
  await expect(result.getByText(/Initial rotation · .*°/)).toBeVisible({ timeout: 30_000 });
  await expect(result.getByText("Both jaws made contact")).toBeVisible();
  await expect(result.locator(".scenario-card")).toHaveCount(0);
  await result.getByRole("button", { name: "Play", exact: true }).click({ timeout: 10_000 });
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

test("an earlier reference batch opens as one playback without asking for grasp faces", async ({ page }) => {
  let releaseDrawing!: () => void;
  const drawingReady = new Promise<void>((resolve) => { releaseDrawing = resolve; });
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const source = await (await route.fetch()).json();
    const events = [
      { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "custom", revision_id: "upload", kind: "step", filename: "piece.step",
      } },
      { type: "CUSTOM", name: "chat.message", value: { text: "Inspect this part", artifact_id: "custom" } },
      { type: "CUSTOM", name: "simulation.binding", value: { source_id: "custom", artifact_id: "old-proposal" } },
      { type: "CUSTOM", name: "reference.simulated", value: { source_id: "custom", results: [
        { scenario_id: "A-base0", status: "passed", trajectory: "normal", grasp: { width_mm: 40 } },
        { scenario_id: "A-left", status: "failed", trajectory: "side", grasp: { width_mm: 16 },
          diagnostic: { reason: "collision", step: "release", time: 1 } },
      ] } },
    ];
    await route.fulfill({ json: { ...source, last_seq: events.length, events: events.map((event, i) => ({ seq: i + 1, event })) } });
  });
  await page.route(/artifacts\/(normal|side)$/, (route) => route.fulfill({ json: { geometry: [], frames: [], status: "passed" } }));
  let sent = false;
  await page.route(/\/events\?/, async (route) => {
    if (sent) return route.fulfill({ status: 204 });
    sent = true;
    await drawingReady;
    const event = { type: "CUSTOM", name: "drawing.ready", value: { source_id: "custom", revision_id: "original",
      drawing_id: "sheet", auto_open: true, requested_in_chat: true } };
    return route.fulfill({ status: 200, contentType: "text/event-stream", body: `id: 5\ndata: ${JSON.stringify(event)}\n\n` });
  });
  let commands = 0;
  await page.route("**/commands", (route) => { commands++; return route.abort(); });
  await page.goto("/demo");
  await page.getByRole("button", { name: "Play original simulation" }).click();
  const panel = page.getByRole("region", { name: "Original simulation" });
  await expect(panel.getByText("Jaw opening · 40 mm")).toBeVisible();
  releaseDrawing();
  await expect(page.getByRole("button", { name: "Show drawing" })).toBeVisible();
  await expect(panel).toBeVisible();
  await expect(panel.locator(".scenario-card")).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Support face" })).toHaveCount(0);
  expect(commands).toBe(0);
});
