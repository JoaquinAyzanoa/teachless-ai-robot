import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/outfit";
import { App } from "./App";
import { Home } from "./home/Home";
import "./brand/tokens.css";
import "./brand/components.css";
import "./style.css";

const demo = window.location.pathname.replace(/\/+$/, "") === "/demo";

createRoot(document.getElementById("root")!).render(demo ? <App /> : <Home />);
