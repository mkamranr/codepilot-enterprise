# Sandbox image for Node.js repositories (network "none", read-only rootfs, UID 1000 — the image's `node` user).
# node_modules must already be present in the repository workspace or provided by a derived image, since the
# sandbox has no network access.
FROM node:22-slim
ENV HOME=/tmp/home NPM_CONFIG_CACHE=/tmp/npm NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false CI=true
USER 1000:1000
WORKDIR /workspace
