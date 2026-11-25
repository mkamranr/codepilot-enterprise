# Sandbox image for Python repositories. Runs with network "none", a read-only rootfs and UID 1000
# (enforced by the sandbox worker, not only by this file). HOME and caches point at the /tmp tmpfs.
# Project dependencies are installed by the profile's dependency step (pip install --user, behind the package
# proxy, cached per project; docs/OPERATIONS.md section 11). The tests themselves never have network access.
# For system packages or other Python versions, build a derived image (FROM codepilot/sandbox-python).
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==8.3.4 pytest-cov==6.0.0 ruff==0.8.4 mypy==1.14.0 \
    && groupadd -g 1000 sandbox && useradd -u 1000 -g 1000 -M -d /tmp/home -s /usr/sbin/nologin sandbox
ENV HOME=/tmp/home PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
USER 1000:1000
WORKDIR /workspace
