import { expect, test } from "@playwright/test";

test("one card focuses two different regions and submits both measurements", async ({ page }) => {
  const values = {
    artifact_id: "sketch-result", review_id: "review", image_id: "photo", source_id: "photo",
    image_size: [100, 50],
    missing: [
      { field_id: "wall", feature_id: "wall", label: "Wall thickness", allow_through: false,
        region: { xmin: .12, ymin: .1, xmax: .2, ymax: .2 } },
      { field_id: "hole", feature_id: "hole", label: "Left hole depth", allow_through: true,
        region: { xmin: .6, ymin: .4, xmax: .7, ymax: .6 },
        dimension_guide: { start: { x: .6, y: .45 }, end: { x: .7, y: .45 }, line_at: { x: .6, y: .15 } } },
    ],
  };
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const response = await route.fetch();
    const snapshot = await response.json();
    snapshot.last_seq = 2;
    snapshot.events = [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "photo", revision_id: "photo-r1", kind: "png", filename: "drawing.png",
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "sketch.ready", value: values }},
    ];
    await route.fulfill({ json: snapshot });
  });
  let submitted: unknown;
  await page.route("**/commands", async (route) => {
    submitted = route.request().postDataJSON();
    await route.fulfill({ status: 202, json: { job_id: "answer-test" } });
  });
  await page.goto("/demo");
  await expect(page.getByText("Could you confirm these measurements?", { exact: false })).toBeVisible();
  const reply = page.getByRole("textbox", { name: "Reply with a measurement and its reference edge…" });
  await reply.fill("The wall is 20 mm.");
  await reply.press("Enter");
  await expect.poll(() => submitted).toMatchObject({
    kind: "chat", payload: { message: "The wall is 20 mm.", artifact_id: "photo" },
  });
  await page.getByRole("spinbutton", { name: "Wall thickness" }).fill("20");
  await expect(page.getByTestId("sketch-focus")).toHaveAttribute("x", "12");
  await page.getByRole("button", { name: "+", exact: true }).click();
  await page.getByRole("checkbox", { name: "Through hole" }).check();
  await expect(page.getByTestId("sketch-dimension")).toContainText("?");
  await expect(page.getByTestId("sketch-dimension-line")).toHaveAttribute("x1", "60");
  await expect(page.getByTestId("sketch-dimension-line")).toHaveAttribute("x2", "70");
  await expect(page.getByTestId("sketch-dimension-line")).toHaveAttribute("y1", "7.5");
  await expect(page.getByTestId("sketch-focus")).toHaveCount(0);
  await page.getByText("Missing measurements", { exact: true }).locator("..").getByRole("button", { name: "Send" }).click();
  await expect.poll(() => submitted).toMatchObject({ kind: "answer_fields", payload: {
    answers: { wall: { kind: "numeric", value: 20, unit: "mm" }, hole: { kind: "through" } },
  }});
});

test("the Director asks about the blocked measurement and the verified drawing opens for review", async ({ page }) => {
  const metadata = { jobId: "sketch-cad", attempt: 1 };
  let verified = false;
  let approved = false;
  const diagnostic = [{
    field_id: "hole_center_y", field_label: "Hole center from the front edge",
    reason: "measurement-difference", expected_mm: 20, actual_mm: 36,
  }];
  const event = (name: string, value: Record<string, unknown>, job = false) =>
    ({ type: "CUSTOM", name, value, ...(job ? { metadata } : {}) });
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    const events = [
      event("artifact.uploaded", { artifact_id: "photo", kind: "jpeg", filename: "sketch.jpg" }),
      event("sketch.ready", { artifact_id: "old-sketch", source_id: "photo", image_id: "photo",
        image_size: [100, 50], missing: [] }),
      event("drawing.ready", { source_id: "old-sketch", revision_id: "old-r1", drawing_id: "old-drawing" }),
      event("review.requested", { review_id: "old-review", revision_id: "old-r1", kind: "original_drawing" }),
      event("sketch.ready", { artifact_id: "sketch", source_id: "photo", image_id: "photo",
        image_size: [100, 50], missing: [] }),
      event("job.queued", { operation: "build_original" }, true),
      { type: "RUN_STARTED", metadata },
      event("cad.attempt", { attempt: 4, limit: 6, status: verified ? "passed" : "retry",
        diagnostic: verified ? [] : diagnostic }, true),
      event("cad.reconstructed", { source_id: "sketch", revision_id: "r1", mesh: "sketch-mesh",
        passed: verified, ...(verified ? {} : { stop_reason: "no_progress" }) }, true),
      ...(verified ? [
        event("drawing.ready", { source_id: "sketch", revision_id: "r1", drawing_id: "drawing",
          mapping_id: "drawing-map", mesh_id: "sketch-mesh" }, true),
        event("review.requested", { review_id: "r", revision_id: "r1", kind: "original_drawing" }, true),
        ...(approved ? [event("review.decided", { review_id: "r", revision_id: "r1", decision: "accept" })] : []),
      ] : [
        event("chat.reply", { author: "director", clarification: true,
          text: "Hole center from the front edge · The recorded value is 20 mm. CAD measured 36 mm.\n\nWhat value and reference edge should CAD use for this dimension? Reply here or in the card." }),
        event("sketch.ready", { artifact_id: "clarification", source_id: "photo", image_id: "photo",
          review_id: "clarification-review", clarifies: "sketch", image_size: [100, 50], missing: [
            { field_id: "hole_center_y", feature_id: "hole", label: "Hole center from the front edge",
              allow_through: false, region: { xmin: .12, ymin: .1, xmax: .2, ymax: .2 } },
          ] }),
      ]),
      { type: "RUN_FINISHED", metadata },
    ];
    await route.fulfill({ json: { ...snapshot, active_revision: approved ? "r1" : null, last_seq: events.length,
      events: events.map((entry, index) => ({ seq: index + 1, event: entry })) } });
  });
  await page.route("**/commands", async (route) => {
    expect(route.request().postDataJSON()).toMatchObject({
      kind: "review", payload: { review_id: "r", revision_id: "r1", decision: "accept" },
    });
    approved = true;
    await route.fulfill({ status: 202, json: { job_id: "review-test" } });
  });
  await page.route(/\/events\?/, (route) => route.fulfill({ status: 204 }));
  await page.route("**/artifacts/sketch-mesh", (route) => route.fulfill({ json: {
    bounds_mm: [[0, 0, 0], [1, 1, 1]], vertices: [0, 0, 0, 1, 0, 0, 0, 1, 1], indices: [0, 1, 2],
  } }));
  await page.route("**/artifacts/drawing-map", (route) => route.fulfill({ json: {
    width: 100, height: 50, revision_id: "r1", dimensions: [],
  } }));
  await page.goto("/demo");
  const activity = page.locator("[data-job-id=sketch-cad]");
  const workspace = page.getByRole("region", { name: "Workspace" });
  await expect(activity.locator(".trace-status")).toHaveText("Needs adjustment");
  await expect(activity).toContainText("The last attempts returned the same discrepancies.");
  await expect(activity).toContainText("send corrections with their reference edges");
  await activity.getByRole("button", { name: /Activity/ }).click();
  await expect(activity).toContainText("CAD attempt 4/6");
  await expect(activity).toContainText("Hole center from the front edge · Measurement differs · 20 → 36 mm");
  const question = page.getByText("CAD measured 36 mm.", { exact: false }).locator("..");
  await expect(question).toContainText("Director");
  await expect(question).toContainText("What value and reference edge should CAD use for this dimension?");
  await expect(activity).not.toContainText("What value and reference edge should CAD use for this dimension?");
  await expect(page.getByText("Confirm the highlighted dimensions", { exact: true })).toBeVisible();
  await expect(page.getByRole("spinbutton", { name: "Hole center from the front edge" })).toBeVisible();
  await expect(workspace.getByTestId("sketch-focus")).toHaveAttribute("x", "12");
  await workspace.getByRole("button", { name: "View unverified solid" }).click();
  await expect(workspace.getByText("Unverified reconstruction", { exact: true })).toBeVisible();
  await expect(workspace.locator("canvas")).toBeVisible();
  await workspace.getByRole("button", { name: "Show drawing photo" }).click();
  await expect(workspace.getByRole("img", { name: "Drawing photo" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept", exact: true })).toHaveCount(0);

  verified = true;
  await page.reload();
  await expect(workspace.getByRole("button", { name: "Return to source" })).toBeVisible();
  await expect(workspace.getByRole("link", { name: "Download SVG" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept", exact: true })).toHaveCount(1);
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect.poll(() => approved).toBe(true);
  await page.reload();
  await expect(page.getByText("Select a dimension in the drawing and describe the change.")).toBeVisible();
  await expect(workspace.getByRole("link", { name: "Download SVG" })).toBeVisible();
});
