import { expect, test } from "@playwright/test";

test("failures show an X and the correction targets the current batch", async ({ page }) => {
  const cases = ["A", "B"].flatMap((side) => ["m8", "m4", "p4", "p8"].map((angle) => `${side}-base-${angle}`));
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "v1", last_seq: 2, events: [
      { seq: 1, event: { type: "CUSTOM", name: "candidate.ready", value: {
        revision_id: "c1", geometry_revision: "v1", artifact_id: "program", points: [],
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "simulation.completed", value: {
        batch_id: "batch-first", artifact_id: "batch-json", program_revision: "c1", geometry_revision: "v1",
        scenario_ids: cases,
        proposal: { transfer_height_mm: 250, reason: "Raise before turning" },
        results: [
          { scenario_id: "A-base-m8", status: "passed", trajectory: "a",
            centering: { initial_angle_deg: 8, residual_angle_deg: 0.02, lateral_offset_mm: 0.01 } },
          { scenario_id: "A-base-p8", status: "failed", trajectory: "b",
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
  await page.route("**/artifacts/a", (route) => route.fulfill({ json: {
    geometry: [], frames: [], status: "passed",
  } }));
  await page.goto("/demo");
  await page.getByRole("button", { name: "Scenario validation", exact: true }).click();
  const grid = page.getByRole("region", { name: "Scenario validation" });
  await expect(grid.getByText("Scenario validation · 1/8")).toBeVisible();
  await expect(grid.getByRole("button", { name: /Pickup position/ })).toHaveCount(8);
  await expect(grid.getByRole("button", { name: /Pickup position A · \+8°/ })).toContainText("×");
  await expect(grid.getByRole("button", { name: /Pickup position A · \+8°/ })).toContainText("Transfer part · Collision · Part / Pickup tray");
  await grid.getByRole("button", { name: /Pickup position A · −8°/ }).click();
  await expect(grid.getByText("Rotation after closing · 0.02°")).toBeVisible();
  await grid.getByRole("button", { name: "Accept correction and rerun" }).click();
  await expect.poll(() => action).toMatchObject({
    kind: "correct_simulation", revision_id: "v1", payload: { artifact_id: "batch-json", decision: "accept" },
  });
});

test("the conversation reconstructs each validation and decision, and opens an earlier batch", async ({ page }) => {
  const failure = { reason: "support contact missing", step: "release", time: 12,
    geometries: ["fixture_right", "piece"], distance_mm: 12.01 };
  const source = (number: number, height?: number) => ({ type: "CUSTOM", name: "simulation.completed", value: {
    batch_id: `batch-${number}`, artifact_id: `artifact-${number}`, program_revision: `candidate-${number}`,
    geometry_revision: "v1", cell_version: "cell-v1",
    proposal: height ? { transfer_height_mm: height, reason: "Raise before turning" } : null,
    results: [{ scenario_id: "A-base0", status: "failed", trajectory: `trace-${number}`, diagnostic: failure }],
  } });
  const decide = (number: number, decision: string, comment = "") => ({ type: "CUSTOM", name: "simulation.correction", value: {
    batch_id: `batch-${number}`, decision, comment,
  } });
  const events = [source(1, 250), decide(1, "accept"), source(2, 300), decide(2, "comment", "Check the destination."),
    decide(2, "accept"), source(3, 350), decide(3, "accept"), source(4),
    { type: "CUSTOM", name: "candidate.ready", value: { artifact_id: "program", revision_id: "candidate-4",
      geometry_revision: "v1", points: [] } }];
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "v1", last_seq: events.length,
      events: events.map((event, index) => ({ seq: index + 1, event })) } });
  });
  await page.route("**/artifacts/trace-*", (route) => route.fulfill({ json: {
    geometry: [], frames: [], status: "failed", diagnostic: failure,
  } }));
  let action: unknown;
  await page.route("**/commands", (route) => {
    action = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "rerun" } });
  });
  await page.goto("/demo");
  const chat = page.getByRole("region", { name: "Conversation" });
  await expect(chat.getByRole("article", { name: /^Validation run/ })).toHaveCount(4);
  await expect(chat.getByText("Validation run 1 · Correction accepted · 250 mm")).toBeVisible();
  await expect(chat.getByText("Validation run 2 · Comment on correction · 300 mm · Check the destination.")).toBeVisible();
  await expect(chat.getByText("Validation run 3 · Correction accepted · 350 mm")).toBeVisible();
  const second = chat.getByRole("article", { name: "Validation run 2" });
  await expect(second.getByText("Transfer height · 250 mm")).toBeVisible();
  await second.getByText("Scenario results").click();
  await expect(second.locator("details").getByText(/Release part .*Support post \/ Part .*12\.01 mm/)).toBeVisible();
  await second.getByRole("button", { name: "View scenarios" }).click();
  const grid = page.getByRole("region", { name: "Scenario validation" });
  await expect(grid.getByText("Historical run · 2")).toBeVisible();
  await expect(grid.getByRole("button", { name: "Run in updated cell" })).toHaveCount(0);
  await grid.getByRole("button", { name: /Tray A · Base ·|Tray A · Base/ }).first().click();
  await expect(grid.locator(".playback canvas")).toBeVisible();
  await expect(grid.locator(".playback [role=alert]")).toHaveCount(0);
  await page.getByLabel("Validation run", { exact: true }).selectOption("");
  await grid.getByRole("button", { name: "Run in updated cell" }).click();
  await expect.poll(() => action).toMatchObject({ kind: "correct_simulation", revision_id: "v1",
    payload: { artifact_id: "artifact-4", decision: "revalidate" } });
});

test("the conversation and workspace show the origin of a grip correction", async ({ page }) => {
  let evidence: "demo_validation" | "plant_procedure" = "demo_validation";
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    await route.fulfill({ json: { ...snapshot, active_revision: "v1", last_seq: 3, events: [
      { seq: 1, event: { type: "CUSTOM", name: "candidate.ready", value: {
        artifact_id: "program", revision_id: "c1", geometry_revision: "v1", points: [],
      }}},
      { seq: 2, event: { type: "CUSTOM", name: "simulation.completed", value: {
        batch_id: "failed-grip", artifact_id: "batch-json", program_revision: "c1", geometry_revision: "v1",
        scenario_ids: ["A-base-m8"], results: [{ scenario_id: "A-base-m8", status: "failed", trajectory: "a",
          diagnostic: { reason: "part did not center", step: "close", time: 5 } }],
        proposal: { grip_profile: "gradual", grip_depth_mm: 4, reason: "Increase pad engagement",
          procedure: { source: { kind: evidence } } },
      }}},
      { seq: 3, event: { type: "CUSTOM", name: "chat.reply", value: {
        text: "Inspect the condition of the finger pads.",
        recommendation_source: "ai_general_knowledge",
      }}},
    ] } });
  });
  let action: unknown;
  await page.route("**/commands", (route) => {
    action = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "rerun" } });
  });
  await page.goto("/demo");
  const chat = page.getByRole("region", { name: "Conversation" });
  await expect(chat.getByText(/Company rules · Lower the jaws by 4 mm/)).toBeVisible();
  await expect(chat.getByText("Company rules", { exact: true })).toBeVisible();
  await expect(chat.getByText(/Source · Demo validation/)).toHaveCount(0);
  await expect(chat.getByText("AI recommendation", { exact: true })).toBeVisible();
  await chat.getByRole("button", { name: "View scenarios" }).click();
  const grid = page.getByRole("region", { name: "Scenario validation" });
  await expect(grid.getByRole("button", { name: /Pickup position A · −8°/ })).toContainText("Close gripper · The jaws closed without centering");
  await expect(grid.getByText(/Lower the jaws by 4 mm/)).toBeVisible();
  await expect(grid.getByText("Company rules", { exact: true })).toBeVisible();
  await expect(grid.getByText("Source · Demo validation", { exact: true })).toHaveCount(0);
  evidence = "plant_procedure";
  await page.reload();
  await expect(chat.getByText("Company rules", { exact: true })).toBeVisible();
  await chat.getByRole("button", { name: "View scenarios" }).click();
  await expect(grid.getByText("Company rules", { exact: true })).toBeVisible();
  await expect(grid.getByText("Source · Plant procedure", { exact: true })).toHaveCount(0);
  await grid.getByRole("button", { name: "Accept correction and rerun" }).click();
  await expect.poll(() => action).toMatchObject({ kind: "correct_simulation", revision_id: "v1",
    payload: { artifact_id: "batch-json", decision: "accept" } });
});

test("the final validation explains measured failures, uncertain results and a stopped worker", async ({ page }) => {
  const cases = ["A", "B"].flatMap((side) => ["m8", "m4", "p4", "p8"].map((turn) => `${side}-base-${turn}`));
  const metadata = { jobId: "validation-job", attempt: 1 };
  let state: "blocked" | "proposal" | "review_tool" | "inconclusive" | "interrupted" = "blocked";
  await page.route(/\/api\/v1\/sessions\/[a-f0-9]+$/, async (route) => {
    const snapshot = await (await route.fetch()).json();
    const results = cases.map((id) => {
      const base = { scenario_id: id, trajectory: "recorded", status: "passed" };
      if (state === "inconclusive") return id === cases[0] ? { ...base, status: "inconclusive",
        diagnostic: { reason: "sampling budget exhausted", step: "transfer", time: 3 } } : base;
      if (id.endsWith("m8")) return { ...base, status: "failed", diagnostic: {
        reason: "collision", step: "lower", time: 2, required_mm: -1,
        distance_mm: id.startsWith("A") ? -1.51 : -1.49,
        geometries: ["robot/gripper/right_pad1", "piece_body"],
      } };
      if (id.endsWith("p8")) return { ...base, status: "failed", diagnostic: {
        reason: "grasp contact missing", step: "close", time: 5,
      } };
      return base;
    });
    const events = [
      { type: "CUSTOM", name: "candidate.ready", value: { artifact_id: "program", revision_id: "c1",
        geometry_revision: "v1", points: [] } },
      { type: "CUSTOM", name: "job.queued", value: { operation: "validate_batch", artifact_id: "program" }, metadata },
      { type: "RUN_STARTED", metadata },
      ...(state === "interrupted" ? [{ type: "RUN_ERROR", code: "failed", message: "Worker stopped", metadata }] : [
        { type: "CUSTOM", name: "simulation.completed", metadata, value: {
          batch_id: "batch", artifact_id: "batch-json", program_revision: "c1", geometry_revision: "v1",
          scenario_ids: cases, grip_profile: "gradual", results, proposal: null,
          agent_recommendation: state !== "inconclusive" ? { author: "agent", actions: ["review_gripper_approach", "review_jaw_contact"] } : undefined,
        } }, { type: "RUN_FINISHED", metadata },
      ]),
      ...(state === "proposal" ? [{ type: "CUSTOM", name: "simulation.grip_proposed", value: {
        batch_id: "batch", artifact_id: "batch-json", proposal: {
          origin: "ai", proposal_id: "grip-ai", grip_profile: "gradual", reason: "Raise the jaws to clear the tilted part.",
          previous_settings: { grip_depth_mm: 4, stroke_per_second: .5 },
          settings: { grip_depth_mm: 3, stroke_per_second: .35 },
        },
      } }] : []),
      ...(state === "review_tool" ? [{ type: "CUSTOM", name: "simulation.grip_advice", value: {
        batch_id: "batch", artifact_id: "batch-json", outcome: "review_tool",
        reason: "Review jaw profiles that offer clearance during descent and bilateral contact after closing.",
      } }] : []),
    ];
    await route.fulfill({ json: { ...snapshot, active_revision: "v1", last_seq: events.length,
      events: events.map((event, index) => ({ seq: index + 1, event })) } });
  });
  await page.route(/\/events\?/, (route) => route.fulfill({ status: 204 }));
  let requested: unknown;
  await page.route("**/commands", (route) => {
    requested = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "ai-job" } });
  });
  await page.route("**/artifacts/recorded", (route) => route.fulfill({ json: {
    geometry: [], status: "failed", frames: [
      { t: 0, step: "approach", positions: [], quaternions: [] },
      { t: 2, step: "lower", positions: [], quaternions: [] },
      { t: 5, step: "close", positions: [], quaternions: [] },
    ],
  } }));
  await page.goto("/demo");
  const chat = page.getByRole("region", { name: "Conversation" });
  await expect(chat.getByText("Validation completed. Program blocked.")).toBeVisible();
  await expect(chat.getByText(/2 scenarios · Lower to grasp .*Largest measured overlap 1\.51 mm \(limit 1 mm\)/)).toBeVisible();
  await expect(chat.getByText(/2 scenarios · Close gripper · The jaws did not establish reliable contact/)).toBeVisible();
  await expect(chat.getByText(/Gradual grip was tested\. The cell has no further procedure/)).toBeVisible();
  const simulationAdvice = "Agent recommendation";
  await expect(chat.getByText(simulationAdvice, { exact: true })).toBeVisible();
  await expect(chat.getByText(/Pickup position A · −8° · Watch the gripper lower/)).toBeVisible();
  await expect(chat.getByText(/Pickup position A · \+8° · Watch the jaws close/)).toBeVisible();
  await chat.getByRole("button", { name: "View scenarios" }).click();
  const grid = page.getByRole("region", { name: "Scenario validation" });
  await expect(grid.getByText("Validation completed. Program blocked.")).toBeVisible();
  await expect(grid.getByText(simulationAdvice, { exact: true })).toBeVisible();
  await expect(grid.getByRole("button", { name: "Accept correction and rerun" })).toHaveCount(0);
  await grid.getByRole("button", { name: "Open Pickup position A · −8°", exact: true }).click();
  const playback = grid.getByRole("region", { name: "Robot simulation" });
  await expect(playback.getByText("2.00 s · Lower to grasp")).toBeVisible();
  await grid.getByRole("button", { name: "Open Pickup position A · +8°", exact: true }).click();
  await expect(playback.getByText("5.00 s · Close gripper")).toBeVisible();
  await grid.getByRole("button", { name: "Ask AI for a grip adjustment" }).click();
  await expect.poll(() => requested).toMatchObject({ kind: "propose_grip_adjustment", revision_id: "v1",
    payload: { artifact_id: "batch-json" } });
  await expect(grid.getByText("The AI is reviewing the failed scenarios.")).toBeVisible();

  state = "proposal";
  await page.reload();
  await expect(chat.getByText(/AI recommendation · Jaw depth 4 → 3 mm/)).toBeVisible();
  await chat.getByRole("button", { name: "View scenarios" }).click();
  await expect(grid.getByText("AI recommendation", { exact: true })).toBeVisible();
  await expect(grid.getByText(/Closing speed 50 → 35%/)).toBeVisible();
  await grid.getByText("Why this adjustment?", { exact: true }).click();
  await expect(grid.getByText("Raise the jaws to clear the tilted part.")).toBeVisible();
  await grid.getByRole("button", { name: "Add a comment" }).click();
  await expect(grid.getByRole("textbox", { name: "Review comment" })).toBeVisible();
  await expect(grid.getByText("If accepted, run all eight scenarios with the same limits.")).toBeVisible();
  await grid.getByRole("button", { name: "Accept correction and rerun" }).click();
  await expect.poll(() => requested).toMatchObject({ kind: "correct_simulation", revision_id: "v1",
    payload: { artifact_id: "batch-json", decision: "accept", proposal_id: "grip-ai" } });

  state = "review_tool";
  await page.reload();
  await expect(chat.getByText(/AI recommendation · Review a different gripper or jaw design/)).toBeVisible();
  await chat.getByRole("button", { name: "View scenarios" }).click();
  await expect(grid.getByText(/Review jaw profiles that offer clearance/)).toBeVisible();
  await expect(grid.getByRole("button", { name: "Accept correction and rerun" })).toHaveCount(0);

  state = "inconclusive";
  await page.reload();
  await expect(chat.getByText("Validation inconclusive.")).toBeVisible();
  await expect(chat.getByText(/1 scenario · Transfer part · Simulation sampling limit reached/)).toBeVisible();
  await expect(chat.getByText("Validation completed. Program blocked.")).toHaveCount(0);
  await expect(chat.getByText(simulationAdvice, { exact: true })).toHaveCount(0);

  state = "interrupted";
  await page.reload();
  await expect(chat.getByText("The simulation worker stopped before publishing a result.")).toBeVisible();
  await expect(chat.getByRole("button", { name: "Retry", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Scenario validation", exact: true }).click();
  await expect(grid.getByText("The simulation worker stopped before publishing a result.")).toBeVisible();
});
