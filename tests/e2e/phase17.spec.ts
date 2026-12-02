import { expect, test } from "@playwright/test";

test("failures show an X and the correction targets the current batch", async ({ page }) => {
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "v1", last_seq: 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "candidate.ready", value: {
        revision_id: "c1", geometry_revision: "v1", artifact_id: "program", points: [],
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "simulation.completed", value: {
        batch_id: "batch-first", artifact_id: "batch-json", program_revision: "c1", geometry_revision: "v1",
        proposal: { transfer_height_mm: 250, reason: "Raise before turning" },
        results: [
          { scenario_id: "A-base0", status: "passed", trajectory: "a" },
          { scenario_id: "A-left", status: "failed", trajectory: "b",
            diagnostic: { reason: "collision", step: "transfer", time: 3.5, geometries: ["part", "tray"] } },
        ],
      }}},
    ] } });
  });
  let action: unknown;
  await page.route("**/commands", (route) => {
    action = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "rerun" } });
  });
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Scenario validation", exact: true }).click();
  const grid = page.getByRole("region", { name: "Scenario validation" });
  await expect(grid.getByText("Scenario validation · 1/8")).toBeVisible();
  await expect(grid.getByRole("button", { name: /A-left/ })).toContainText("×");
  await grid.getByRole("button", { name: "Accept correction and rerun" }).click();
  await expect.poll(() => action).toMatchObject({
    kind: "correct_simulation", revision_id: "v1", payload: { artifact_id: "batch-json", decision: "accept" },
  });
});
