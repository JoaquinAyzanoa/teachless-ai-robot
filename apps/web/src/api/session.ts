import type { BaseEvent } from "@ag-ui/core";

export type Locale = "en" | "de";
export type Robot = { id: string; label: string; programs: { id: string; label: string }[] };
export type Attachment = { artifact_id: string; kind: string; filename: string; revision_id: string };
export type ProgramSelection = { robot_id: string; program_id: string };
export type SessionContext = ProgramSelection & {
  robot_label: string;
  program_label: string;
  locale: Locale;
  reference_program_id: string;
};
export type SessionEvent = { seq: number; event: BaseEvent };
export type Snapshot = {
  session_id: string;
  context: SessionContext;
  active_revision: string | null;
  events: SessionEvent[];
  last_seq: number;
};

export class ApiError extends Error {
  constructor(public status: number, public detail: unknown) {
    super(typeof detail === "string" ? detail : "The request could not be completed");
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, init);
  const result = await response.json();
  if (!response.ok) throw new ApiError(response.status, result.detail);
  return result as T;
}

export function post<T>(path: string, data: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

export function command<T = { job_id?: string; active_revision?: string | null }>(
  session: string, kind: string, payload: object, revision: string | null, id: string = crypto.randomUUID(),
) {
  return post<T>(`/sessions/${session}/commands`, {
    command_id: id, kind, payload, revision_id: revision,
  });
}

export function artifactUrl(session: string, artifactId: string): string {
  return `/api/v1/sessions/${session}/artifacts/${artifactId}`;
}


export function drawingUrl(session: string, artifactId: string): string {
  return `${artifactUrl(session, artifactId)}?presentation=true`;
}
