// Entry point: index.html loads this file, which draws <App /> inside <div id="root">.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  // StrictMode only adds extra checks during development.
  <StrictMode>
    <App />
  </StrictMode>,
);
