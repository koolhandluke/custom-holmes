# custom-holmes

Custom HolmesGPT image with a Spinnaker shim endpoint.

Given a Spinnaker pipeline execution ID, the shim fetches the failed stages
from Spinnaker Gate and runs a Holmes AI investigation — no HTTP round-trip,
Holmes engine is called directly.

## How it works

```
POST /api/spinnaker/investigate  { "execution_id": "..." }
        │
        ├── calls Spinnaker Gate API → extracts TERMINAL stages
        ├── builds investigation prompt from failed stages
        └── calls Holmes engine directly → returns { analysis, failed_stages }
```

The upstream `server.py` is never modified. `holmes_custom.py` imports it and
registers the extra router on top before starting uvicorn.

## Quickstart (local, stub mode)

```bash
# 1. Clone and enter the repo
git clone <repo-url>
cd custom-holmes

# 2. Create your .env
cp .env.example .env
# Edit .env and set your ANTHROPIC_API_KEY

# 3. Build and start
docker compose up --build

# 4. Test (uses fake failed stages — no Spinnaker needed)
curl -s -X POST http://localhost:5050/api/spinnaker/investigate \
  -H "Content-Type: application/json" \
  -d '{"execution_id": "test-001", "pipeline_name": "deploy-checkout-service"}'

# 5. Check standard Holmes is also working
curl http://localhost:5050/healthz
```

## File structure

```
├── Dockerfile              # FROM robustadev/holmes:0.35.0 + shim files
├── holmes_custom.py        # Entrypoint: imports server.py, registers shim router
├── server_extension.py     # FastAPI router: POST /api/spinnaker/investigate
├── docker-compose.yaml     # Local dev setup
├── holmes-config.yaml      # LLM model config (mounted into container)
├── .env.example            # Copy to .env, fill in ANTHROPIC_API_KEY
└── README.md
```

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | — | Required. Set in `.env` |
| `SPINNAKER_STUB` | `false` | Set `true` to return fake stages (no Spinnaker needed) |
| `SPINNAKER_BASE_URL` | — | Spinnaker Gate URL e.g. `https://gate.spinnaker.internal` |
| `LOG_LEVEL` | `INFO` | Logging level |

## Spinnaker auth (TODO)

Currently unauthenticated. mTLS wiring is marked as TODO in `server_extension.py`:

```python
# TODO: mTLS — create a requests.Session and set:
#   session.cert  = ("/etc/spinnaker-mtls/tls.crt", "/etc/spinnaker-mtls/tls.key")
#   session.verify = "/etc/spinnaker-mtls/ca.crt"
# Mount the Secret via Helm values:
#   spinnakerMtls:
#     secretName: spinnaker-mtls-cert
```

## Helm deployment

See `chart/values.yaml` in the design doc for full Helm configuration including
`customSkills` (runbooks) and mTLS Secret mounting.

Design doc: https://docs.google.com/document/d/166BAUdxgSaYuYcu1Y3rPp9wlwHFYFkACUZTmZFjyOFE/edit
