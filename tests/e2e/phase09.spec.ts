import { expect, test } from "@playwright/test";

test("one card focuses two different regions and submits both measurements", async ({ page }) => {
  const values = {
    artifact_id: "sketch-result", review_id: "review", image_id: "photo", source_id: "photo",
    image_size: [100, 50],
    missing: [
      { field_id: "wall", feature_id: "wall", label: "Wall thickness", allow_through: false,
        region: { xmin: .12, ymin: .1, xmax: .2, ymax: .2 } },
      { field_id: "hole", feature_id: "hole", label: "Left hole depth", allow_through: true,
        region: { xmin: .6, ymin: .4, xmax: .7, ymax: .6 } },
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
  await page.goto("/");
  await page.getByLabel("Robot arm").selectOption("arm-a");
  await page.getByLabel("Program", { exact: true }).selectOption("load-a");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("spinbutton", { name: "Wall thickness" }).fill("20");
  await expect(page.getByTestId("sketch-focus")).toHaveAttribute("x", "12");
  await page.getByRole("button", { name: "+", exact: true }).click();
  await page.getByRole("checkbox", { name: "Through hole" }).check();
  await expect(page.getByTestId("sketch-focus")).toHaveAttribute("x", "60");
  await page.getByText("Missing measurements", { exact: true }).locator("..").getByRole("button", { name: "Send" }).click();
  await expect.poll(() => submitted).toMatchObject({ kind: "answer_fields", payload: {
    answers: { wall: { kind: "numeric", value: 20, unit: "mm" }, hole: { kind: "through" } },
  }});
});
