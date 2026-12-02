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
  await expect(page.getByRole("region", { name: "Workspace" })).not.toContainText("housing.step");
  await expect(page.getByRole("region", { name: "Conversation" })).toContainText("housing.step");
  await page.getByRole("button", { name: "Return to source" }).click();
  await expect(first).toHaveCount(0);
  await page.getByRole("button", { name: "Show drawing" }).click();
  await first.press("Enter");
  await expect(first).toHaveAttribute("aria-pressed", "true");
  await second.press("Space");
  await expect(first).toHaveAttribute("aria-pressed", "false");
  await expect(second).toHaveAttribute("aria-pressed", "true");
});

test("the conversation follows live tools, then exposes their history and review", async ({ page }) => {
  const started = Date.UTC(2026, 11, 2, 12);
  await page.clock.install({ time: started + 2600 });
  const meta = { jobId: "cad-job", attempt: 1 };
  let releaseStream!: () => void;
  const streamReady = new Promise<void>((resolve) => { releaseStream = resolve; });
  let first = true;
  const script = "import cadquery as cq\n# <source>\ndef build(p):\n    return cq.Workplane('XY').box(p['length'], 40, 16)\n";
  let sourceRequests = 0;
  await page.route("**/artifacts/cad-source", (route) => {
    sourceRequests += 1;
    return route.fulfill({ json: { script, parameters_mm: { length: 78 } } });
  });
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    const events = [
      { type: "CUSTOM", name: "artifact.uploaded", value: { artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step" } },
      { type: "CUSTOM", name: "job.queued", value: { operation: "chat" }, metadata: meta },
      { type: "CUSTOM", name: "chat.message", value: { text: "Inspect this STEP", artifact_id: "part" }, metadata: meta },
      { type: "RUN_STARTED", metadata: meta, timestamp: started },
      { type: "CUSTOM", name: "cad.stage", value: { stage: "assigned" }, metadata: meta },
      { type: "CUSTOM", name: "cad.stage", value: { stage: "measuring" }, metadata: meta },
      { type: "CUSTOM", name: "memory.consulted", value: { memory_ids: ["source-a"],
        estimated_input_tokens: { selected: 300, eligible: 1200 } }, metadata: meta },
      { type: "CUSTOM", name: "cad.stage", value: { stage: "planning" }, metadata: meta },
      { type: "TOOL_CALL_START", toolCallId: "private-call", toolCallName: "submit_result", metadata: meta, timestamp: started + 2600 },
    ];
    await route.fulfill({ json: { ...snapshot, last_seq: events.length, events: events.map((event, i) => ({ seq: i + 1, event })) } });
  });
  await page.route(/\/events\?/, async (route) => {
    if (!first) return route.fulfill({ status: 204 });
    first = false;
    await streamReady;
    const updates = [
      { type: "CUSTOM", name: "tool.status", value: { call_id: "private-call", name: "submit_result", status: "completed", duration_ms: 600 }, metadata: meta },
      { type: "TOOL_CALL_END", toolCallId: "private-call", metadata: meta },
      { type: "CUSTOM", name: "cad.attempt", value: { attempt: 1, status: "passed", diagnostic: { distance_mm: 0.02 } }, metadata: meta },
      { type: "CUSTOM", name: "cad.reconstructed", value: { passed: true, cad_proposal: "cad-source", revision_id: "internal-revision" }, metadata: meta },
      { type: "CUSTOM", name: "review.requested", value: { review_id: "review", revision_id: "internal-revision", kind: "original_drawing", source_id: "part" } },
      { type: "RUN_FINISHED", metadata: meta, timestamp: started + 3250 },
    ];
    const after = Number(new URL(route.request().url()).searchParams.get("after"));
    await route.fulfill({ status: 200, contentType: "text/event-stream",
      body: updates.map((event, i) => `id: ${after + i + 1}\ndata: ${JSON.stringify(event)}\n\n`).join("") });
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
  await expect(activity).toHaveAttribute("data-state", "running");
  await expect(activity.locator(".trace-assignment")).toHaveText("Assigned to CAD Agent");
  await expect(activity.locator(".trace-step[data-kind=handoff]")).toHaveText("Director assigned this task to CAD Agent");
  await expect(activity.locator(".trace-current")).toContainText("Check result");
  await expect(activity.getByText("Measure source geometry")).toBeVisible();
  const memory = activity.locator(".trace-step").filter({ hasText: "Semvec" });
  await expect(memory.getByText("≈900 tokens saved")).toBeVisible();
  await expect(memory.getByText("≈900 tokens saved")).toHaveAttribute("title",
    "Selected memories use about 300 input tokens out of 1,200 for all eligible memories.");
  const timer = activity.locator(".trace-meta time");
  await expect(timer).toHaveText(/^\d+ sec$/);
  const elapsedWhileRunning = await timer.getAttribute("dateTime");
  await page.clock.fastForward(1000);
  await expect(timer).not.toHaveAttribute("dateTime", elapsedWhileRunning!);
  await expect(activity).toHaveAttribute("data-state", "running");
  expect(await activity.evaluate((node) => node.previousElementSibling?.textContent)).toContain("Inspect this STEP");
  releaseStream();

  await expect(activity).toHaveAttribute("data-state", "completed");
  await expect(activity.locator(".trace-assignment")).toBeVisible();
  await expect(activity.locator(".trace-step[data-kind=handoff]")).toHaveCount(0);
  await expect(activity.locator(".trace-meta time")).toHaveText("3.3 sec");
  await expect(activity.getByText("Measured difference · 0.02 mm")).toBeVisible();
  await activity.getByRole("button", { name: /Activity/ }).click();
  await expect(activity.locator(".trace-step").getByText("Check result")).toHaveCount(1);
  await expect(activity.locator(".trace-step").filter({ hasText: "Check result" })).toContainText("Completed");
  await expect(chat.getByText("submit_result")).toHaveCount(0);
  await expect(chat.getByText("internal-revision")).toHaveCount(0);
  const code = activity.locator("details.trace-code");
  await expect(code.locator("summary")).toHaveText("CadQuery code");
  await expect(code).toHaveJSProperty("open", false);
  expect(sourceRequests).toBe(0);
  await code.locator("summary").click();
  const source = code.locator('pre[aria-label="CadQuery code"] code');
  await expect(source).toBeVisible();
  expect(await source.textContent()).toBe(script);
  await expect(code.locator('pre[aria-label="Build parameters (mm)"]')).toContainText('"length": 78');
  await code.locator("summary").click();
  await expect(source).toBeHidden();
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
