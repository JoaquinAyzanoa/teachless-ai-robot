import type { CustomEvent } from "@ag-ui/core";
import type { Attachment, SessionEvent, Snapshot } from "../api/session";
import type { VariantDrawing } from "../drawing/DrawingView";

export type State = { snapshot: Snapshot | null; events: SessionEvent[]; lastSeq: number };
export const initialState: State = { snapshot: null, events: [], lastSeq: 0 };

export function sessionReducer(state: State, action: { snapshot: Snapshot } | SessionEvent): State {
  if ("snapshot" in action) {
    return { snapshot: action.snapshot, events: action.snapshot.events, lastSeq: action.snapshot.last_seq };
  }
  if (action.seq <= state.lastSeq) return state;
  return { ...state, events: [...state.events, action], lastSeq: action.seq };
}

export function custom(event: SessionEvent["event"], name: string) {
  const candidate = event as CustomEvent;
  return candidate.type === "CUSTOM" && candidate.name === name ? candidate.value : null;
}

export function latestAttachment(events: SessionEvent[]): Attachment | null {
  for (const { event } of [...events].reverse()) {
    const value = custom(event, "artifact.uploaded");
    if (value) return value;
  }
  return null;
}


export function previouslyApprovedDrawings(events: SessionEvent[]) {
  return new Set(events.flatMap(({ event }) => {
    const review = custom(event, "review.decided");
    return review?.decision === "accept" ? [review.revision_id as string] : [];
  }));
}

export function currentVariant(events: SessionEvent[], sourceId: string | undefined, revision: string | null) {
  const uploadIndex = events.findIndex(({ event }) => sourceId &&
    custom(event, "artifact.uploaded")?.artifact_id === sourceId);
  const sourceEvents = events.slice(uploadIndex + 1);
  const rejected = new Set(sourceEvents.flatMap(({ event }) => {
    const review = custom(event, "review.decided");
    return review?.decision === "reject" ? [review.revision_id as string] : [];
  }));
  return sourceEvents.reverse().map(({ event }) => custom(event, "variant.ready") as VariantDrawing | null)
    .find((variant) => variant && !rejected.has(variant.revision_id) &&
      (variant.revision_id === revision || (variant.base_revision ?? variant.parent_revision) === revision)) ?? undefined;
}

export function unattendedDrawings(events: SessionEvent[]) {
  const approved = previouslyApprovedDrawings(events);
  return new Set(events.flatMap(({ event }) => {
    const drawing = custom(event, "drawing.ready");
    return drawing?.auto_open && !drawing.requested_in_chat && !approved.has(drawing.revision_id)
      ? [drawing.revision_id as string] : [];
  }));
}
