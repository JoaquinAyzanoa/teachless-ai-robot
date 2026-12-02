import { expect, test } from "@playwright/test";

test("the browser and proxied API become ready", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Robot Variants" })).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("Workspace ready");
});
