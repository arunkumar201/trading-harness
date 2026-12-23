import { execSync } from "node:child_process";

/** The app as the backend serves it, apart from the sample build in dist/. */
export default function build() {
  execSync("pnpm exec vite build --outDir node_modules/.e2e-stack --logLevel warn", {
    env: { ...process.env, VITE_DATA_SOURCE: "api" },
    stdio: "inherit",
  });
}
