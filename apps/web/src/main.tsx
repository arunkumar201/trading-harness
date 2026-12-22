import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "@/app/app";
import { createApi } from "@/app/create-api";
import "@/styles/index.css";

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root");

const api = await createApi();
createRoot(root).render(
  <StrictMode>
    <App api={api} />
  </StrictMode>,
);
