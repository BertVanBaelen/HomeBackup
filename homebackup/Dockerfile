# Base image lives here (build.yaml is deprecated). Multi-arch: the Supervisor picks amd64 or arm64.
# BUILD_FROM must be declared before the first FROM to be usable in the second stage.
ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.12-alpine3.24
# glibc image: the frontend's native build tools (TypeScript, Vite, Tailwind) ship glibc binaries for amd64 and arm64.
# Built natively per architecture by the Supervisor (no cross-build platform flags needed).
FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --legacy-peer-deps
COPY frontend/ ./
RUN npm run build

FROM ${BUILD_FROM}
# the only programs HomeBackup runs. BusyBox's df and blkid lack the options used (df --output, blkid -o export),
# so the GNU/util-linux versions are installed; cifs-utils and nfs-utils provide the share mount helpers.
# tar and zstd are for the Compress option: GNU tar replaces BusyBox's (which lacks what the archive steps use),
# and tar starts zstd itself for --zstd. The CI image job checks that the tar first in PATH reports GNU tar.
# rclone is for cloud targets (R2, Storage Box); its TLS connections need ca-certificates.
RUN apk add --no-cache rsync coreutils util-linux blkid mount umount findutils cifs-utils nfs-utils tar zstd rclone ca-certificates
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/homebackup ./homebackup
RUN pip install --no-cache-dir .
COPY --from=ui /ui/dist ./static
COPY TYPES_AUTHORING.md ./TYPES_AUTHORING.md
# the add-on version, supplied by the Supervisor's build (from config.yaml) and by the builder; main.py reads it.
# Declared late so a new version does not invalidate the cached layers above.
ARG BUILD_VERSION
ENV BUILD_VERSION=${BUILD_VERSION}
ENV HOMEBACKUP_STATIC=/app/static HOMEBACKUP_AUTHORING_DOC=/app/TYPES_AUTHORING.md
# with-contenv: s6-overlay hands the container env (SUPERVISOR_TOKEN, HOMEBACKUP_STATIC) to the process
CMD ["/usr/bin/with-contenv", "python3", "-m", "uvicorn", "homebackup.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8099"]
