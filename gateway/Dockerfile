# ---- build the React + TypeScript UI (typecheck runs as part of `npm run build`) ----
FROM node:20-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- nginx: API gateway + static UI ----
FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=web /web/dist/ /usr/share/nginx/html/
