import { expect, test } from "@playwright/test";

test("the browser opens directly in the workspace with the default selection", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Robot Variants" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Conversation" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Workspace" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Robot arm" })).toHaveValue("arm-a");
  await expect(page.getByRole("combobox", { name: "Sequence" })).toHaveValue("load-a");
  await expect(page.getByRole("button", { name: "Open workspace" })).toHaveCount(0);
});

test("a missing saved session opens a new workspace automatically", async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem("teachless-session", "missing-session"));
  await page.goto("/");
  await expect(page.getByRole("region", { name: "Workspace" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Sequence" })).toHaveValue("load-a");
  expect(await page.evaluate(() => sessionStorage.getItem("teachless-session"))).toMatch(/^[a-f0-9]{32}$/);
});
