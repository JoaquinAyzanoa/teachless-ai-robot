import { expect, test } from "@playwright/test";

test("mark the left dimension on a zoomed drawing and submit that exact ID", async ({ page }) => {
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const source = await (await route.fetch()).json();
    await route.fulfill({ json: { ...source, active_revision: "approved-r1", last_seq: 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step",
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "drawing.ready", value: {
        source_id: "part", revision_id: "approved-r1", mapping_id: "map", drawing_id: "drawing",
      }}},
    ] } });
  });
  await page.route("**/artifacts/map", (route) => route.fulfill({ json: {
    width: 200, height: 100, revision_id: "approved-r1",
    dimensions: [1, 2].map((n) => ({
      dimension_id: `dim-${n}`, feature_id: `cylinder-${n}`, parameter_id: "diameter",
      view_id: "top", label: `Hole ${n}`, value_mm: 8,
      hit_box: [20 * n, 20 * n, 14, 14], reference_options: ["axis"],
    })),
  }}));
  let sent: unknown;
  await page.route("**/commands", (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "edit" } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Show drawing" }).click();
  await page.getByRole("button", { name: "+", exact: true }).click();
  const left = page.getByRole("button", { name: "Hole 1 8 mm" });
  const rect = await left.boundingBox();
  if (!rect) throw new Error("Missing selectable left hole");
  await page.mouse.move(rect.x - 6, rect.y + rect.height / 2);
  await page.mouse.down();
  await page.mouse.move(rect.x + rect.width * .75, rect.y + rect.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect(left).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("textbox", { name: "Describe the part change…" }).fill("Add 2 mm");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect.poll(() => sent).toMatchObject({
    kind: "edit_parameter", revision_id: "approved-r1",
    payload: { dimension_id: "dim-1", mapping_id: "map", reference: "axis" },
  });
});

test("the outline selects its length across approval and an unmapped mark cannot send a chat command", async ({ page }) => {
  const events = [
    { type: "CUSTOM", name: "artifact.uploaded", value: { artifact_id: "part", revision_id: "source", kind: "step", filename: "piece.step" } },
    { type: "CUSTOM", name: "drawing.ready", value: { source_id: "part", revision_id: "r1", mapping_id: "edge-map",
      drawing_id: "edge-sheet", auto_open: true, requested_in_chat: true } },
    { type: "CUSTOM", name: "review.requested", value: { review_id: "review", revision_id: "r1", kind: "original_drawing" } },
  ];
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: null, last_seq: events.length,
      events: events.map((event, index) => ({ seq: index + 1, event })) } });
  });
  await page.route("**/artifacts/edge-map", (route) => route.fulfill({ json: {
    width: 300, height: 180, revision_id: "r1", sheet_version: 1,
    dimensions: [{ dimension_id: "dim-length", feature_id: "body", parameter_id: "length", view_id: "top",
      label: "Length", value_mm: 78, hit_box: [104, 104, 32, 18], reference_options: ["min", "max", "center"] }],
  } }));
  await page.route(/\/artifacts\/edge-sheet\?presentation=true$/, (route) => route.fulfill({ contentType: "image/svg+xml", body: `
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 180">
      <g id="view-top" fill="none" stroke="black">
        <polyline points="40,30 200,30"/><polyline points="40,90 200,90"/>
        <polyline points="40,30 40,90"/><polyline points="200,30 200,90"/>
        <g id="dim-length">
          <line class="extension-line" x1="40" x2="40" y1="92" y2="125"/>
          <line class="extension-line" x1="200" x2="200" y1="92" y2="125"/>
          <line class="dimension-line" x1="40" x2="200" y1="120" y2="120"/>
        </g>
      </g>
    </svg>` }));
  let releaseApproval!: () => void;
  const approval = new Promise<void>((resolve) => { releaseApproval = resolve; });
  let sentApproval = false;
  await page.route(/\/events\?/, async (route) => {
    if (sentApproval) return route.fulfill({ status: 204 });
    sentApproval = true;
    await approval;
    const event = { type: "CUSTOM", name: "review.decided", value: { review_id: "review", revision_id: "r1", decision: "accept" } };
    return route.fulfill({ contentType: "text/event-stream", body: `id: 4\ndata: ${JSON.stringify(event)}\n\n` });
  });
  const commands: unknown[] = [];
  await page.route("**/commands", (route) => {
    const command = route.request().postDataJSON();
    commands.push(command);
    if (command.kind === "review") releaseApproval();
    return route.fulfill({ status: 202, json: { job_id: "test" } });
  });
  await page.goto("/");
  const drawing = page.getByRole("img", { name: "Dimensioned drawing" });
  await expect(drawing.getByRole("button", { name: "Length 78 mm" })).toBeVisible();
  const entry = page.getByRole("textbox", { name: "Describe the part change…" });
  const send = page.getByRole("button", { name: "Send", exact: true });
  await entry.fill("cámbialo a 80");
  async function mark(points: [number, number][]) {
    const screen = await drawing.evaluate((svg: SVGSVGElement, points) => points.map(([x, y]) => {
      const point = new DOMPoint(x, y).matrixTransform(svg.getScreenCTM()!);
      return { x: point.x, y: point.y };
    }), points);
    await page.mouse.move(screen[0].x, screen[0].y);
    await page.mouse.down();
    for (const point of screen.slice(1)) await page.mouse.move(point.x, point.y, { steps: 4 });
    await page.mouse.up();
  }
  await mark([[220, 95], [240, 95]]);
  await expect(page.getByText("No editable dimension under this mark")).toBeVisible();
  await expect(send).toBeDisabled();
  await entry.press("Enter");
  expect(commands).toHaveLength(0);
  await mark([[44, 90], [121, 92], [194, 89]]);
  await expect(drawing.getByRole("button", { name: "Length 78 mm" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Length · 78 mm", { exact: true })).toBeVisible();
  await expect(page.getByText("Accept this drawing before applying the change.")).toBeVisible();
  await expect(send).toBeDisabled();
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByText("Accept this drawing before applying the change.")).toHaveCount(0);
  await expect(page.getByText("Length · 78 mm", { exact: true })).toBeVisible();
  const row = page.locator(".drawing-mark");
  await expect(row.getByRole("button", { name: "Clear selection" })).toBeVisible();
  await expect.poll(() => row.evaluate((node) => {
    const centers = [...node.children].map((control) => {
      const bounds = control.getBoundingClientRect();
      return bounds.top + bounds.height / 2;
    });
    return Math.max(...centers) - Math.min(...centers);
  })).toBeLessThan(1);
  await page.getByLabel("Fixed reference").selectOption("min");
  await entry.press("Enter");
  await expect.poll(() => commands[1]).toMatchObject({ kind: "edit_parameter", revision_id: "r1",
    payload: { dimension_id: "dim-length", mapping_id: "edge-map", reference: "min", message: "cámbialo a 80" } });
});

test("the pending variant opens its own 3D mesh", async ({ page }) => {
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const source = await (await route.fetch()).json();
    await route.fulfill({ json: { ...source, active_revision: "approved-r1", last_seq: 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "artifact.uploaded", value: {
        artifact_id: "part", revision_id: "source", kind: "step", filename: "housing.step",
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "variant.ready", value: {
        parent_revision: "approved-r1", revision_id: "variant-r2", mesh_id: "variant-mesh",
        drawing_id: "variant-drawing", mapping_id: "variant-map", before_mm: 100, after_mm: 120,
      }}},
    ] } });
  });
  await page.route("**/artifacts/variant-mesh", (route) => route.fulfill({ json: {
    schema_version: "mesh.v1", revision_id: "variant-r2",
    bounds_mm: [[0, 0, 0], [120, 10, 0]], vertices: [0, 0, 0, 120, 0, 0, 0, 10, 0],
    indices: [0, 1, 2], faces: [{ face_id: "face-0", start: 0, count: 1 }],
  } }));
  await page.goto("/");
  await page.getByRole("button", { name: "Show variant solid" }).click();
  await expect(page.getByText("Variant", { exact: true })).toBeVisible();
  await expect(page.getByText("variant-r2")).toHaveCount(0);
  await expect(page.locator('[title*="variant-r2"]')).toHaveCount(0);
  await expect(page.locator("canvas[aria-label='3D part']")).toBeVisible();
});

test("a rejected depth edit explains the limit and a valid edit shows the dependent thickness", async ({ page }) => {
  const metadata = { jobId: "invalid-pocket", attempt: 1 };
  const legacy = { jobId: "ambiguous-pocket", attempt: 1 };
  const question = "What new value should I use for the selected pocket depth?";
  const events = [
    { type: "CUSTOM", name: "artifact.uploaded", value: { artifact_id: "part", revision_id: "source",
      kind: "step", filename: "piece.step" } },
    { type: "CUSTOM", name: "drawing.ready", value: { source_id: "part", revision_id: "r1", mapping_id: "old-map",
      drawing_id: "old-sheet", auto_open: true, requested_in_chat: true } },
    { type: "CUSTOM", name: "job.queued", value: { operation: "edit_parameter" }, metadata },
    { type: "RUN_STARTED", metadata },
    { type: "CUSTOM", name: "workflow.stage", value: { stage: "interpret_edit" }, metadata },
    { type: "RUN_ERROR", code: "failed", metadata,
      message: "Pocket depth and floor thickness must both be positive within the 16 mm total height" },
    { type: "CUSTOM", name: "job.queued", value: { operation: "edit_parameter" }, metadata: legacy },
    { type: "RUN_STARTED", metadata: legacy },
    { type: "CUSTOM", name: "workflow.stage", value: { stage: "interpret_edit" }, metadata: legacy },
    { type: "RUN_ERROR", code: "failed", metadata: legacy, message: question },
    { type: "CUSTOM", name: "variant.ready", value: {
      parent_revision: "r1", revision_id: "r2", mesh_id: "mesh", drawing_id: "new-sheet", mapping_id: "new-map",
      label: "Pocket 1 depth", before_mm: 6, after_mm: 9,
      dependent_dimension: { parameter_id: "floor-thickness", before_mm: 10, after_mm: 7 },
    } },
  ];
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "r1", last_seq: events.length,
      events: events.map((event, index) => ({ seq: index + 1, event })) } });
  });
  await page.route("**/artifacts/new-map", (route) => route.fulfill({ json: {
    width: 300, height: 180, revision_id: "r2", sheet_version: 2, dimensions: [],
  } }));
  await page.goto("/");
  const failed = page.locator("[data-job-id=invalid-pocket]");
  await expect(failed.getByRole("button", { name: /Activity/ })).toHaveAttribute("aria-expanded", "false");
  await expect(failed).toContainText("The pocket and its floor each need a positive thickness within the total part height of 16 mm.");
  const earlier = page.locator("[data-job-id=ambiguous-pocket]");
  await expect(earlier).toContainText("Operation failed");
  await expect(earlier.getByText(question)).toHaveCount(0);
  await expect(earlier.locator("xpath=following-sibling::article[1]")).toHaveAttribute("aria-label", "CAD Agent");
  await expect(earlier.locator("xpath=following-sibling::article[1]")).toContainText(question);
  const workspace = page.getByRole("region", { name: "Workspace" });
  await workspace.getByRole("button", { name: "Show drawing", exact: true }).click();
  await expect(workspace.getByText("Pocket 1 depth · 6 → 9 mm")).toBeVisible();
  await expect(workspace.getByText("Pocket floor thickness · 10 → 7 mm")).toBeVisible();
});

test("the highlighter binds the left pocket wall and submits the editable map on a refreshed sheet", async ({ page }) => {
  const events = [
    { type: "CUSTOM", name: "artifact.uploaded", value: { artifact_id: "part", revision_id: "source", kind: "step", filename: "piece.step" } },
    { type: "CUSTOM", name: "drawing.ready", value: { source_id: "part", revision_id: "r1", mapping_id: "old-map",
      drawing_id: "old-sheet", auto_open: true, requested_in_chat: true } },
    { type: "CUSTOM", name: "drawing.sheet_ready", value: { original_id: "old-sheet", drawing_id: "fresh-sheet", mapping_id: "fresh-map" } },
  ];
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "r1", last_seq: events.length,
      events: events.map((event, index) => ({ seq: index + 1, event })) } });
  });
  await page.route("**/artifacts/fresh-map", (route) => route.fulfill({ json: {
    width: 300, height: 180, revision_id: "r1", sheet_version: 2,
    dimensions: [{ dimension_id: "dim-pocket-1-width", feature_id: "pocket-1", parameter_id: "width", view_id: "top",
      label: "Pocket 1 width", value_mm: 10, hit_box: [155, 65, 24, 18], reference_options: ["min", "max", "center"],
      selection_segments: [[[90, 50], [90, 100]], [[145, 50], [145, 100]]] }],
  } }));
  await page.route(/\/artifacts\/fresh-sheet\?presentation=true$/, (route) => route.fulfill({ contentType: "image/svg+xml", body: `
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 180"><rect x="90" y="50" width="55" height="50" fill="none" stroke="black"/></svg>` }));
  let submitted: unknown;
  await page.route("**/commands", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "test" } });
  });
  await page.goto("/");
  const drawing = page.getByRole("img", { name: "Dimensioned drawing" });
  const width = drawing.getByRole("button", { name: "Pocket 1 width 10 mm" });
  await expect(width).toBeVisible();
  await page.getByRole("button", { name: "+", exact: true }).click();
  const [a, b] = await drawing.evaluate((svg: SVGSVGElement) => [54, 95].map((y) => {
    const p = new DOMPoint(90, y).matrixTransform(svg.getScreenCTM()!);
    return { x: p.x - 6, y: p.y };
  }));
  await page.mouse.move(a.x, a.y);
  await page.mouse.down();
  await page.mouse.move(b.x, b.y, { steps: 10 });
  await page.mouse.up();
  await expect(drawing.locator(".drawing-highlighter")).toHaveAttribute("vector-effect", "non-scaling-stroke");
  await expect(width).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Pocket 1 width · 10 mm", { exact: true })).toBeVisible();
  await page.getByLabel("Fixed reference").selectOption("min");
  const message = page.getByRole("textbox", { name: "Describe the part change…" });
  await message.fill("Cámbialo a 12 mm");
  await message.press("Enter");
  await expect.poll(() => submitted).toMatchObject({ kind: "edit_parameter", revision_id: "r1",
    payload: { mapping_id: "fresh-map", dimension_id: "dim-pocket-1-width", reference: "min" } });
});
