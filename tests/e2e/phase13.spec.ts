import { expect, test } from "@playwright/test";

test("accepting a variant keeps CAD open until the technician explicitly starts rule analysis", async ({ page }) => {
  type Entry = { type: "CUSTOM"; name: string; value: Record<string, unknown> };
  const event = (name: string, value: Entry["value"]): Entry => ({ type: "CUSTOM", name, value });
  let revision = "first-variant";
  const events = [
    event("artifact.uploaded", { artifact_id: "part", revision_id: "source", kind: "step", filename: "piece.step" }),
    event("variant.ready", { parent_revision: "original", revision_id: "first-variant" }),
    event("review.requested", { review_id: "first", revision_id: "first-variant", kind: "variant_drawing" }),
    event("review.decided", { review_id: "first", revision_id: "first-variant", decision: "accept" }),
    event("rules.proposed", { review_id: "legacy", variant_revision: "first-variant", entries: [] }),
    event("variant.ready", { parent_revision: "first-variant", revision_id: "second-variant" }),
    event("review.requested", { review_id: "second", revision_id: "second-variant", kind: "variant_drawing" }),
  ];
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: revision, last_seq: events.length,
      events: events.map((entry, index) => ({ seq: index + 1, event: entry })) } });
  });
  await page.route(/\/events\?/, (route) => route.fulfill({ status: 204 }));
  const actions: unknown[] = [];
  await page.route("**/commands", (route) => {
    const request = route.request().postDataJSON();
    actions.push(request);
    if (request.kind === "review") {
      revision = request.revision_id;
      events.push(event("review.decided", { review_id: request.payload.review_id, revision_id: revision, decision: "accept" }));
    } else if (request.kind === "editing_decision") {
      events.push(event("editing.decided", { revision_id: revision, decision: request.payload.decision }));
    }
    return route.fulfill({ status: 202, json: {} });
  });

  await page.goto("/");
  const chat = page.getByRole("region", { name: "Conversation" });
  const question = chat.getByRole("region", { name: "Have you finished editing the drawing?" });
  const finish = question.getByRole("button", { name: "Finish editing and analyze rules" });
  await expect(question).toHaveCount(0);
  await expect(chat.getByText("Review discovered rules")).toHaveCount(0);
  await chat.getByRole("button", { name: "Accept", exact: true }).click();
  await expect.poll(() => actions.length).toBe(1);
  await page.reload();
  await expect(question).toBeVisible();
  await expect(chat.getByText("Review discovered rules")).toHaveCount(0);
  await question.getByRole("button", { name: "Keep editing", exact: true }).click();
  await expect.poll(() => actions[1]).toMatchObject({ kind: "editing_decision", revision_id: "second-variant",
    payload: { decision: "keep_editing" } });
  await page.reload();
  await expect(question.getByText(/Editing is still open/)).toBeVisible();
  await expect(chat.getByRole("textbox", { name: "Describe the part change…" })).toBeEnabled();
  await expect(finish).toBeEnabled();
  await finish.click();
  await expect.poll(() => actions[2]).toMatchObject({ kind: "editing_decision", revision_id: "second-variant",
    payload: { decision: "finish" } });
  await page.reload();
  await expect(question).toHaveCount(0);
  await expect(chat.getByText("I finished editing. Analyze the plant rules.")).toBeVisible();
  expect(actions).toHaveLength(3);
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
  await page.goto("/");
  const activity = page.locator("[data-job-id=rules-job]");
  const disclosure = activity.getByRole("button", { name: /Aktivität/ });
  await expect(disclosure).toHaveAttribute("aria-expanded", "false");
  await expect(activity.locator(".trace-assignment")).toHaveText("Zugewiesen an Regel-Agent");
  await disclosure.click();
  await expect(activity.locator(".trace-step[data-kind=handoff]")).toHaveText("Direktor delegiert die Aufgabe an Regel-Agent");
});
