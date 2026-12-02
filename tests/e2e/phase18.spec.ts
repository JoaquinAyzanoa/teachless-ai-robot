import { expect, test } from "@playwright/test";

test("the approved review exposes the JSON and the localized evidence separately", async ({ page }) => {
  let decision = false;
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const source = await (await route.fetch()).json();
    await route.fulfill({ json: { ...source, active_revision: "v2", last_seq: decision ? 3 : 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "candidate.ready", value: {
        revision_id: "c2", geometry_revision: "v2", artifact_id: "candidate", points: [],
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "release.ready", value: {
        review_id: "release-1", candidate_revision: "c2", geometry_revision: "v2",
        batch_id: "batch", candidate_artifact_id: "candidate", program_digest: "0".repeat(64),
      }}},
      ...(decision ? [{ seq: 3, event: { type: "CUSTOM", name: "release.decided", value: {
        release_id: "release-1", candidate_revision: "c2", decision: "accept",
      }}}] : []),
    ] } });
  });
  await page.route("**/commands", async (route) => {
    const request = route.request().postDataJSON();
    if (request.kind === "release") {
      expect(request.payload.decision).toBe("accept");
      expect(request.payload.candidate_revision).toBe("c2");
      decision = true;
      return route.fulfill({ status: 202, json: { release_id: "release-1" } });
    }
    return route.continue();
  });
  await page.route("**/releases/release-1/program", (route) => route.fulfill({
    json: { schema_version: "program.v1", revision: "c2" },
    headers: { "Content-Disposition": 'attachment; filename="c2.json"' },
  }));

  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await expect(page.getByRole("link", { name: "Download program JSON" })).toHaveCount(0);
  await page.getByRole("button", { name: "Approve program" }).click();
  await expect.poll(() => decision).toBe(true);
  await page.reload();
  const link = page.getByRole("link", { name: "Download program JSON" });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toBe("c2.json");
  await page.getByLabel("Language").selectOption("de");
  await expect(page.getByRole("link", { name: "Nachweisbericht herunterladen" })).toHaveAttribute("href", /locale=de$/);
});
