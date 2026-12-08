# The pinned MCP server, built from the subfolder's lock file (never npx @latest).
# Debian-based image: some transitive dependencies (kerberos) ship prebuilt
# binaries for glibc only and have no musl/arm64 builds.
FROM node:22-slim

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

# The server binary comes from the lock-filed install; no runtime downloads.
CMD ["node", "node_modules/.bin/mongodb-mcp-server", "--transport", "http", "--httpHost", "0.0.0.0"]
