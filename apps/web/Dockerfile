FROM --platform=$BUILDPLATFORM node:22-alpine AS builder
RUN corepack enable && corepack prepare pnpm@11.28.5 --activate
WORKDIR /app
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY apps/web ./
RUN pnpm typecheck && pnpm build

FROM caddy:2.9.1-alpine
COPY --from=builder /app/dist /srv/web
EXPOSE 80
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=10s \
  CMD wget -q --spider http://127.0.0.1:80/ || exit 1
CMD ["caddy", "file-server", "--root", "/srv/web", "--listen", ":80"]
