import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/outfit";
import "./style.css";

function App() {
  const [status, setStatus] = useState("Connecting to the local workspace…");
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/v1/health", { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Health check failed");
        setStatus("Workspace ready");
      })
      .catch(() => {
        if (!controller.signal.aborted) setStatus("The local API is unavailable");
      });
    return () => controller.abort();
  }, []);
  return <main><h1>Robot Variants</h1><p role="status">{status}</p></main>;
}

createRoot(document.getElementById("root")!).render(<App />);
