# syntax=docker/dockerfile:1
# Builds the Vite app, then serves the files with nginx. Build from the repo root.
# No secret belongs here: everything in the bundle is readable in the browser.

FROM node:24-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f AS build
RUN npm install --global pnpm@10.28.0
WORKDIR /src/apps/web
COPY apps/web/package.json apps/web/pnpm-*.yaml ./
RUN --mount=type=cache,target=/pnpm-store \
    pnpm install --frozen-lockfile --store-dir /pnpm-store
COPY apps/web ./
# The app talks to the API that nginx passes to. Without this it could show a simulated market.
ENV VITE_DATA_SOURCE=api
RUN pnpm build

FROM nginxinc/nginx-unprivileged:1.31-alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
COPY infra/nginx/web.conf /etc/nginx/conf.d/default.conf
# The image runs this before nginx starts, and stops if it fails.
COPY --chmod=755 infra/nginx/require-login.sh /docker-entrypoint.d/05-require-login.sh
COPY --from=build /src/apps/web/dist /usr/share/nginx/html
EXPOSE 8080
