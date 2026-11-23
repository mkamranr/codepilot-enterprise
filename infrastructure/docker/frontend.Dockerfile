# Builds the SPA and serves it with nginx, which also reverse-proxies /api to the backend.
# Build context is ./frontend; nginx.conf comes from the `nginxconf` additional context (infrastructure/nginx).
FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Fails the image build if the bundle references any CDN (air-gapped production).
RUN npm run build && npm run check:airgap

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY --from=nginxconf nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8080
