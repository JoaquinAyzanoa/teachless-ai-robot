import { expect, test } from "@playwright/test";

test("the imported STEP renders on a rotatable canvas", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByLabel("Attach STEP or photo").setInputFiles("fixtures/parts/housing/housing.step");
  const canvas = page.locator("canvas[aria-label='3D part']");
  await expect(canvas).toBeVisible({ timeout: 15_000 });
  const start = await canvas.screenshot();
  const bounds = await canvas.boundingBox();
  if (!bounds) throw new Error("Missing viewport bounds");
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
  await page.mouse.down();
  await page.mouse.move(bounds.x + bounds.width * .67, bounds.y + bounds.height * .45, { steps: 5 });
  await page.mouse.up();
  const after = await canvas.screenshot();
  expect(after.equals(start)).toBe(false);
  await page.getByRole("button", { name: "Reset view" }).click();
  expect((await canvas.screenshot()).equals(start)).toBe(true);
});
