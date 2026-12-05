# Container Distribution (GHCR) & Read-Only Live Demo

[简体中文](LIVE_DEMO.zh.md) · [Small-team deployment](DEPLOYMENT.md) · [Guided tour](DEMO.en.md)

This guide covers running the official multi-architecture GHCR container image and hosting an
isolated, zero-API-key, read-only public demo instance behind a reverse proxy.

## 1. Multi-arch container image (GHCR)

Maintainers publish verified multi-arch images (`linux/amd64` and `linux/arm64`) manually via
[`.github/workflows/publish-ghcr.yml`](../.github/workflows/publish-ghcr.yml). The workflow runs
`make check-public`, verifies the bundled frontend hash, builds the locked wheel + hash-pinned
requirements (`make build-wheel`), pushes `ghcr.io/chaw1/datakeel:<version>` and `:latest`, and
attaches GitHub build provenance attestations.

Run the local offline demo directly with Docker:

```bash
docker run --rm -p 127.0.0.1:8765:8765 ghcr.io/chaw1/datakeel:latest demo --host 0.0.0.0
```

Open `http://127.0.0.1:8765` in your browser. No LLM API keys or external database are required.
To verify provenance before deployment:

```bash
gh attestation verify oci://ghcr.io/chaw1/datakeel:latest --owner chaw1
```

## 2. Hosting a read-only public Live Demo

[`compose.demo.yaml`](../compose.demo.yaml) launches an isolated single-container demo instance:

- **Loopback-only port:** binds strictly to `127.0.0.1:8765:8765`.
- **Ephemeral tmpfs SQLite:** stores state only in memory (`/data/demo.db` on `tmpfs`, 512 MiB cap)
  with `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, and 1 CPU / 1 GiB memory
  limits.
- **Zero credentials:** carries no model provider API keys, S3 secrets, or database passwords.

Start the container on the demo host:

```bash
docker compose -f compose.demo.yaml up -d
```

### Read-only reverse proxy (Caddy)

Place Caddy in front of `127.0.0.1:8765` to terminate TLS, overwrite any client-supplied
`X-Datakeel-Actor` header with an unregistered viewer identity, and block write HTTP methods:

```caddyfile
demo.datakeel.example.org {
    @blocked_write {
        not method GET HEAD OPTIONS
    }
    respond @blocked_write "Read-only live demo — run `uvx datakeel demo` locally for full write/approval flows." 403

    header {
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "strict-origin-when-cross-origin"
    }

    reverse_proxy 127.0.0.1:8765 {
        header_up X-Datakeel-Actor "public-demo-viewer"
    }
}
```

### Scheduled clean reset

Because `/data` lives on ephemeral `tmpfs`, restarting the service clears any transient cache or
in-memory state cleanly on a fixed schedule (for example every hour via cron or systemd timer):

```bash
0 * * * * docker compose -f /opt/datakeel/compose.demo.yaml restart demo >/dev/null 2>&1
```

### Verification checklist before exposing the demo host

1. `curl -i https://demo.datakeel.example.org/api/datasets` returns `200` with demo fixtures.
2. `curl -i -X POST https://demo.datakeel.example.org/api/datasets` returns `403` from Caddy.
3. `curl -i -H "X-Datakeel-Actor: local" -X POST https://demo.datakeel.example.org/api/actions/plans` returns `403`.
4. Direct port `8765` is unreachable from outside the host (`127.0.0.1` loopback bind only).
