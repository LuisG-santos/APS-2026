FROM node:22.23.5-bookworm-slim AS build
WORKDIR /app
COPY --chown=node:node cliente-web/server.mjs ./server.mjs
COPY --chown=node:node cliente-web/public ./public
USER node
RUN node --check server.mjs && node --check public/app.mjs

FROM node:22.23.5-bookworm-slim AS runtime
ENV NODE_ENV=production PORT=8080
WORKDIR /app
COPY --from=build --chown=node:node /app/server.mjs ./server.mjs
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD ["node", "-e", "fetch('http://127.0.0.1:8080/health/ready').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
CMD ["node", "server.mjs"]
