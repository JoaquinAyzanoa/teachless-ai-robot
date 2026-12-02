import { expect, test } from "@playwright/test";

test("play the prepared reference, pause, and orbit without advancing time", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByLabel("Attach STEP or photo").setInputFiles("fixtures/parts/housing/housing.step");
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
