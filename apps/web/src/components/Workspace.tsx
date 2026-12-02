import { artifactUrl, type Attachment } from "../api/session";
import type { Copy } from "../i18n/text";

export function Workspace({ copy, session, attachment }: {
  copy: Copy; session: string; attachment: Attachment | null;
}) {
  return <section className="panel workspace" aria-label={copy.workspace}>
    <h2>{copy.workspace}</h2>
    <div className="canvas">
      {attachment ? <>
        {attachment.kind !== "step" && <img src={artifactUrl(session, attachment.artifact_id)} alt={attachment.filename} />}
        <p>{attachment.filename}</p>
      </> : <p>{copy.empty}</p>}
    </div>
  </section>;
}
