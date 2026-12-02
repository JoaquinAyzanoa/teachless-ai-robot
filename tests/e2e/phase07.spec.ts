import { expect, test } from "@playwright/test";

test("switch arm and sequence in the workspace while keeping the attachment and job history", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await expect(page.getByText("What would you like to do today?")).toBeVisible();
  await page.getByLabel("Attach STEP or photo").setInputFiles("fixtures/parts/housing/housing.step");
  await expect(page.getByRole("region", { name: "Workspace" })).toContainText("housing.step");
  const sessionId = await page.evaluate(() => sessionStorage.getItem("teachless-session"));
  const reply = await page.request.post(`/api/v1/sessions/${sessionId}/commands`, {
    data: { command_id: "e2e-probe", kind: "status_probe", payload: { seconds: 15 }, revision_id: null },
  });
  expect(reply.status()).toBe(202);
  const { job_id: jobId } = await reply.json();
  await page.locator(`[data-job-id="${jobId}"]`).getByRole("button", { name: "Cancel job" }).click();
  await expect(page.getByText("Cancelled", { exact: true })).toBeVisible();
  const header = page.getByRole("banner");
  const arm = header.getByRole("combobox", { name: "Robot arm" });
  const sequence = header.getByRole("combobox", { name: "Sequence" });
  await expect(arm.locator("option:checked")).toHaveText("UR5e · Assembly Cell 01");
  await sequence.selectOption("transfer-a");
  await arm.selectOption("arm-b");
  await expect(arm.locator("option:checked")).toHaveText("UR5e · Transfer Station 02");
  await expect(sequence).toHaveValue("transfer-b");
  await expect(sequence.locator("option[value='transfer-a']")).toHaveCount(0);
  await sequence.selectOption("load-b");
  await expect(sequence).toBeEnabled();
  await expect(page.getByRole("region", { name: "Workspace" })).toContainText("housing.step");
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/commands") && response.status() === 202),
    page.getByLabel("Language").selectOption("de"),
  ]);
  await expect(page.getByText("Was möchten Sie heute tun?")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("region", { name: "Arbeitsbereich" })).toContainText("housing.step");
  await expect(page.getByText("Abgebrochen", { exact: true })).toBeVisible();
  await expect(header.getByRole("combobox", { name: "Roboterarm" })).toHaveValue("arm-b");
  await expect(header.getByRole("combobox", { name: "Sequenz" })).toHaveValue("load-b");
  expect(await page.evaluate(() => sessionStorage.getItem("teachless-session"))).toBe(sessionId);
});
