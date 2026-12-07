import { expect, test } from "@playwright/test";

test("the latest draft stays editable across reloads and only the final revision is approved", async ({ page }) => {
  type Entry = { type: "CUSTOM"; name: string; value: Record<string, unknown> };
  const event = (name: string, value: Entry["value"]): Entry => ({ type: "CUSTOM", name, value });
  let revision = "first-variant";
  const events = [
    event("artifact.uploaded", { artifact_id: "part", revision_id: "source", kind: "step", filename: "piece.step" }),
    event("variant.ready", { parent_revision: "original", revision_id: "first-variant" }),
    event("review.requested", { review_id: "first", revision_id: "first-variant", kind: "variant_drawing" }),
    event("review.decided", { review_id: "first", revision_id: "first-variant", decision: "accept" }),
    event("rules.proposed", { review_id: "legacy", variant_revision: "first-variant", entries: [] }),
    event("variant.ready", { parent_revision: "first-variant", revision_id: "second-variant",
      mapping_id: "second-map", drawing_id: "second-sheet", label: "Pocket 1 width", before_mm: 24, after_mm: 26 }),
    event("review.requested", { review_id: "second", revision_id: "second-variant", kind: "variant_drawing" }),
    event("review.decided", { review_id: "second", revision_id: "second-variant", decision: "comment",
      comment: "Check the pocket width" }),
  ];
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: revision, last_seq: events.length,
      events: events.map((entry, index) => ({ seq: index + 1, event: entry })) } });
  });
  await page.route(/\/events\?/, (route) => route.fulfill({ status: 204 }));
  await page.route(/\/artifacts\/(second|third)-map$/, (route) => {
    const isSecond = route.request().url().endsWith("second-map");
    return route.fulfill({ json: {
      width: 300, height: 180, sheet_version: 2, revision_id: isSecond ? "second-variant" : "third-variant",
      dimensions: [{ dimension_id: "diameter", feature_id: "hole", parameter_id: "diameter", view_id: "top",
        label: "Cylinder 1 diameter", value_mm: isSecond ? 8 : 10, hit_box: [90, 60, 20, 15], reference_options: ["axis"] }],
    } });
  });
  const actions: unknown[] = [];
  await page.route("**/commands", (route) => {
    const request = route.request().postDataJSON();
    actions.push(request);
    if (request.kind === "edit_parameter") {
      events.push(event("chat.message", { text: request.payload.message }));
      events.push(event("variant.ready", { base_revision: "first-variant", parent_revision: "second-variant",
        revision_id: "third-variant", mapping_id: "third-map", drawing_id: "third-sheet",
        label: "Cylinder 1 diameter", before_mm: 8, after_mm: 10 }));
      events.push(event("review.requested", { review_id: "third", revision_id: "third-variant", kind: "variant_drawing" }));
    } else if (request.kind === "editing_decision") {
      revision = request.revision_id;
      events.push(event("review.decided", { review_id: "third", revision_id: revision, decision: "accept" }));
      events.push(event("editing.decided", { revision_id: revision, decision: "finish" }));
    }
    return route.fulfill({ status: 202, json: {} });
  });

  await page.goto("/demo");
  const chat = page.getByRole("region", { name: "Conversation" });
  const workspace = page.getByRole("region", { name: "Workspace" });
  const question = chat.getByRole("region", { name: "Have you finished editing the drawing?" });
  const finish = question.getByRole("button", { name: "Finish editing and analyze rules" });
  await expect(finish).toBeInViewport();
  await expect(question.getByRole("button", { name: "Reject", exact: true })).toBeVisible();
  await expect(question.getByRole("button", { name: "Add a comment", exact: true })).toBeVisible();
  await expect(chat.getByRole("button", { name: "Accept", exact: true })).toHaveCount(0);
  await expect(chat.getByText("Review discovered rules")).toHaveCount(0);
  await workspace.getByRole("button", { name: "Cylinder 1 diameter 8 mm" }).click();
  const draft = chat.getByRole("textbox", { name: "Describe the part change…" });
  await draft.fill("Set diameter to 10 mm");
  await draft.press("Enter");
  await expect.poll(() => actions[0]).toMatchObject({ kind: "edit_parameter", revision_id: "second-variant",
    payload: { mapping_id: "second-map", dimension_id: "diameter", message: "Set diameter to 10 mm" } });
  await page.reload();
  await expect(workspace.getByRole("button", { name: "Cylinder 1 diameter 10 mm" })).toBeVisible();
  await expect(chat.getByText("Set diameter to 10 mm", { exact: true })).toBeVisible();
  await expect(chat.getByText("Review discovered rules")).toHaveCount(0);
  await expect(finish).toBeEnabled();
  await finish.click();
  await expect.poll(() => actions[1]).toMatchObject({ kind: "editing_decision", revision_id: "third-variant",
    payload: { decision: "finish" } });
  await page.reload();
  await expect(question).toHaveCount(0);
  await expect(chat.getByText("I finished editing. Analyze the plant rules.")).toBeVisible();
  expect(actions).toHaveLength(2);
});

test("the rules handoff names the recipient in the collapsed activity and in its history", async ({ page }) => {
  const metadata = { jobId: "rules-job", attempt: 1 };
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    const events = [
      { type: "CUSTOM", name: "job.queued", value: { operation: "discover_rules" }, metadata },
      { type: "RUN_STARTED", metadata },
      { type: "CUSTOM", name: "workflow.handoff", value: { role: "reglas" }, metadata },
      { type: "CUSTOM", name: "rules.analyzing", value: { program_count: 7 }, metadata },
      { type: "RUN_FINISHED", metadata },
    ];
    await route.fulfill({ json: { ...snapshot, context: { ...snapshot.context, locale: "de" }, last_seq: events.length,
      events: events.map((event, index) => ({ seq: index + 1, event })) } });
  });
  await page.route(/\/events\?/, (route) => route.fulfill({ status: 204 }));
  await page.goto("/demo");
  const activity = page.locator("[data-job-id=rules-job]");
  const disclosure = activity.getByRole("button", { name: /Aktivität/ });
  await expect(disclosure).toHaveAttribute("aria-expanded", "false");
  await expect(activity.locator(".trace-assignment")).toHaveText("Zugewiesen an Regel-Agent");
  await disclosure.click();
  await expect(activity.locator(".trace-step[data-kind=handoff]")).toHaveText("Direktor delegiert die Aufgabe an Regel-Agent");
});
