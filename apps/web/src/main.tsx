import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/outfit";
import { App } from "./App";
import "./brand/tokens.css";
import "./brand/components.css";
import "./style.css";

createRoot(document.getElementById("root")!).render(<App />);
