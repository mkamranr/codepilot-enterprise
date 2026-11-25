# Sandbox image for Node.js repositories (network "none", read-only rootfs, UID 1000 — the image's `node` user).
# node_modules comes from the profile's dependency step (npm ci --ignore-scripts behind the package proxy, cached
# per project; docs/OPERATIONS.md section 11), from the repository, or from a derived image.
FROM node:22-slim
ENV HOME=/tmp/home NPM_CONFIG_CACHE=/tmp/npm NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false CI=true
USER 1000:1000
WORKDIR /workspace
