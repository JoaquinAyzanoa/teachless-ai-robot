import { expect, test } from "@playwright/test";

test("opens the original drawing automatically and keeps its dimensions independently selectable", async ({ page }) => {
  const drawing = {
    revision_id: "r1", source_id: "part", drawing_id: "drawing", mapping_id: "drawing-map", mesh_id: "mesh", auto_open: true, requested_in_chat: true,
  };
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const response = await route.fetch();
    const snapshot = await response.json();
    snapshot.last_seq = 2;
    snapshot.events = [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step",
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "drawing.ready", value: drawing }},
    ];
    await route.fulfill({ json: snapshot });
  });
  await page.route("**/artifacts/drawing-map", (route) => route.fulfill({ json: {
    width: 200, height: 100, revision_id: "r1",
    dimensions: [1, 2].map((n) => ({
      dimension_id: `dim-${n}`, feature_id: `cylinder-${n}`, parameter_id: "diameter",
      view_id: `section-${n}`, label: `Hole ${n}`, value_mm: 8,
      hit_box: [20, 20 * n, 32, 12], reference_options: ["axis"],
    })),
  }}));
  await page.goto("/");
  const first = page.getByRole("button", { name: "Hole 1 8 mm" });
  const second = page.getByRole("button", { name: "Hole 2 8 mm" });
  await expect(first).toBeVisible();
  await page.getByRole("button", { name: "Return to source" }).click();
  await expect(first).toHaveCount(0);
  await page.getByRole("button", { name: "Show drawing" }).click();
  await first.press("Enter");
  await expect(first).toHaveAttribute("aria-pressed", "true");
  await second.press("Space");
  await expect(first).toHaveAttribute("aria-pressed", "false");
  await expect(second).toHaveAttribute("aria-pressed", "true");
});

test("the conversation groups CAD activity and opens review comments on demand", async ({ page }) => {
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    const meta = { jobId: "cad-job", attempt: 1 };
    const events = [
      { type: "CUSTOM", name: "artifact.uploaded", value: { artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step" } },
      { type: "CUSTOM", name: "job.queued", value: { operation: "chat" }, metadata: meta },
      { type: "RUN_STARTED", metadata: meta },
      { type: "CUSTOM", name: "cad.stage", value: { stage: "measuring" }, metadata: meta },
      { type: "CUSTOM", name: "cad.stage", value: { stage: "planning" }, metadata: meta },
      { type: "CUSTOM", name: "tool.status", value: { name: "submit_result", status: "completed" }, metadata: meta },
      { type: "CUSTOM", name: "review.requested", value: { review_id: "review", revision_id: "internal-revision", kind: "original_drawing", source_id: "part" } },
      { type: "RUN_FINISHED", metadata: meta },
    ];
    await route.fulfill({ json: { ...snapshot, last_seq: events.length, events: events.map((event, i) => ({ seq: i + 1, event })) } });
  });
  let submitted: unknown;
  await page.route("**/commands", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: {} });
  });
  await page.goto("/");
  const chat = page.getByRole("region", { name: "Conversation" });
  const activity = chat.locator("[data-job-id=cad-job]");
  await expect(activity).toHaveCount(1);
  await expect(chat.getByText("Measure source geometry")).toBeHidden();
  await activity.getByText("CAD agent").click();
  await expect(chat.getByText("Measure source geometry")).toBeVisible();
  await expect(chat.getByText("Check result")).toBeVisible();
  await expect(chat.getByText("submit_result")).toHaveCount(0);
  await expect(chat.getByText("internal-revision")).toHaveCount(0);
  const review = chat.locator(".review");
  await expect(review.getByText("Original drawing")).toBeVisible();
  await expect(review.getByRole("textbox")).toHaveCount(0);
  await review.getByRole("button", { name: "Add a comment" }).click();
  await review.getByRole("textbox", { name: "Review comment" }).fill("Check this view.");
  await review.getByRole("button", { name: "Send comments" }).click();
  await expect.poll(() => submitted).toMatchObject({
    kind: "review", revision_id: "internal-revision",
    payload: { review_id: "review", decision: "comment", comment: "Check this view." },
  });
});
