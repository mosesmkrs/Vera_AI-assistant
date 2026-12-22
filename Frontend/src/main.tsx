import React from "react";
import ReactDOM from "react-dom/client";
import { ClerkProvider } from "@clerk/react";
import App from "./App";
import "./styles.css";

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;

if (!publishableKey) {
  document.body.innerHTML = `
    <main class="setup-error">
      <h1>Vera setup needed</h1>
      <p>Add <code>VITE_CLERK_PUBLISHABLE_KEY</code> to <code>Frontend/.env.local</code>, then restart Vite.</p>
    </main>`;
} else {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <ClerkProvider publishableKey={publishableKey}>
        <App />
      </ClerkProvider>
    </React.StrictMode>,
  );
}
