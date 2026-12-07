import { expect, test } from "@playwright/test";

test("the browser opens directly in the workspace with the default selection", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByRole("heading", { name: "Robot Variants" })).toBeVisible();
  await expect(page.getByRole("img", { name: "AI Impact Network" })).toBeVisible();
  await expect(page.getByRole("button", { name: "English" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("region", { name: "Conversation" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Workspace" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Robot arm" })).toHaveValue("arm-a");
  await expect(page.getByRole("combobox", { name: "Sequence" })).toHaveValue("load-a");
  await expect(page.getByRole("button", { name: "Open workspace" })).toHaveCount(0);
});

test("the mobile workbench keeps the draft between views and opens the same attachment picker", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/demo");
  const views = page.getByRole("navigation", { name: "Workbench views" });
  const composer = page.getByRole("textbox", { name: "Describe the part change…" });
  await composer.fill("Move the pocket.");
  await views.getByRole("button", { name: "Workspace" }).click();
  await expect(views.getByRole("button", { name: "Workspace" })).toHaveAttribute("aria-pressed", "true");
  const workspace = page.getByRole("region", { name: "Workspace" });
  await expect(workspace.getByRole("heading", { name: "Add a part" })).toBeVisible();
  await expect(page.locator("#chat-pane")).not.toBeVisible();
  const [picker] = await Promise.all([
    page.waitForEvent("filechooser"),
    workspace.getByRole("button", { name: "Attach STEP or photo" }).click(),
  ]);
  expect(await picker.element().getAttribute("type")).toBe("file");
  await views.getByRole("button", { name: "Conversation" }).click();
  await expect(views.getByRole("button", { name: "Conversation" })).toHaveAttribute("aria-pressed", "true");
  await expect(composer).toHaveValue("Move the pocket.");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("a missing saved session opens a new workspace automatically", async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem("teachless-session", "missing-session"));
  await page.goto("/demo");
  await expect(page.getByRole("region", { name: "Workspace" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Sequence" })).toHaveValue("load-a");
  expect(await page.evaluate(() => sessionStorage.getItem("teachless-session"))).toMatch(/^[a-f0-9]{32}$/);
});
