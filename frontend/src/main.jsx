import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/tokens.css";
import "./styles/app.css";
import App from "./App.jsx";

// After Nexus updates itself, an open window still points at the old build and
// opening a screen fails. Reload once to pick up the new files.
window.addEventListener("vite:preloadError", event => {
  event.preventDefault();
  try {
    const last = Number(sessionStorage.getItem("nexus-reloaded") || 0);
    if (Date.now() - last < 10000) return;
    sessionStorage.setItem("nexus-reloaded", String(Date.now()));
  } catch { /* storage unavailable: still reload */ }
  window.location.reload();
});

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
