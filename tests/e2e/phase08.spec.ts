import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test("the imported STEP renders on a rotatable canvas", async ({ page }) => {
  await page.goto("/demo");
  await page.getByLabel("Attach STEP or photo").setInputFiles("fixtures/parts/housing/housing.step");
  const canvas = page.locator("canvas[aria-label='3D part']");
  await expect(canvas).toBeVisible({ timeout: 15_000 });
  const workspace = page.getByRole("region", { name: "Workspace" });
  await expect(workspace.getByText("3D preview · Send a message to start CAD")).toBeVisible();
  await expect(workspace.getByRole("button", { name: "Show drawing" })).toHaveCount(0);
  await expect(workspace.getByRole("button", { name: "Play original simulation" })).toHaveCount(0);
  const sessionId = await page.evaluate(() => sessionStorage.getItem("teachless-session"));
  const snapshot = await (await page.request.get(`/api/v1/sessions/${sessionId}`)).json();
  const queued = snapshot.events.flatMap(({ event }: { event: { name?: string; value?: { operation: string } } }) =>
    event.name === "job.queued" ? [event.value?.operation] : []);
  expect(queued).toEqual(["preview_step"]);
  // Compare the rendered part without the hoverable control over the canvas.
  const screenshot = { style: ".viewer-reset { visibility: hidden; }" };
  const start = await canvas.screenshot(screenshot);
  const bounds = await canvas.boundingBox();
  if (!bounds) throw new Error("Missing viewport bounds");
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
  await page.mouse.down();
  await page.mouse.move(bounds.x + bounds.width * .67, bounds.y + bounds.height * .45, { steps: 5 });
  await page.mouse.up();
  const after = await canvas.screenshot(screenshot);
  expect(after.equals(start)).toBe(false);
  await page.getByRole("button", { name: "Reset view" }).click();
  expect((await canvas.screenshot(screenshot)).equals(start)).toBe(true);
});

test("drop a STEP anywhere in the conversation while keeping the compose draft", async ({ page }) => {
  await page.goto("/demo");
  const chat = page.getByRole("region", { name: "Conversation" });
  const draft = chat.getByRole("textbox", { name: "Describe the part change…" });
  await draft.fill("Keep the original hole diameter");
  const file = await readFile("fixtures/parts/housing/housing.step", "utf8");
  const transfer = await page.evaluateHandle((contents) => {
    const data = new DataTransfer();
    data.items.add(new File([contents], "dropped-housing.step", { type: "model/step" }));
    return data;
  }, file);
  const target = chat.getByRole("log");
  await target.dispatchEvent("dragenter", { dataTransfer: transfer });
  await expect(chat.getByRole("status")).toHaveText("Drop a STEP or photo here");
  await target.dispatchEvent("drop", { dataTransfer: transfer });
  await expect(chat.getByRole("status")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Conversation" })).toContainText("dropped-housing.step");
  await expect(draft).toHaveValue("Keep the original hole diameter");
  await expect(chat.getByLabel("Attach STEP or photo")).toHaveAttribute("type", "file");
});
