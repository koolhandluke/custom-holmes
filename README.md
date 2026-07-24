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
├── k8s/
│   ├── values-mcp.yaml     # Helm values overlay for MCP integration
│   └── mcp-server/
│       ├── rbac.yaml        # ServiceAccount, ClusterRole, ClusterRoleBinding
│       ├── deployment.yaml  # MCP server pod (read-only mode)
│       └── service.yaml     # ClusterIP service on port 8000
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

## K8s Remediation MCP Server

Adds deep container diagnostics to Holmes via an MCP server from
[holmes-mcp-integrations](https://github.com/robusta-dev/holmes-mcp-integrations).

**Tools available (read-only mode):**

- `read_file_from_container` -- read config/log files from inside running containers
- `run_preapproved_kubectl_exec_command` -- run `ps`, `top`, `df`, `ls`, `netstat`, `ss` inside containers
- `run_preapproved_diagnostic_image` -- launch short-lived debug pods (netshoot, busybox, curl)
- `get_remediation_mcp_config` -- dump the effective server policy

**Deploy to a cluster:**

```bash
# 1. Build the MCP server image (from holmes-mcp-integrations repo)
docker build -t kubernetes-remediation-mcp:local \
  /path/to/holmes-mcp-integrations/servers/kubernetes-remediation/

# For minikube: build inside minikube's Docker
eval $(minikube docker-env)
docker build -t kubernetes-remediation-mcp:local \
  /path/to/holmes-mcp-integrations/servers/kubernetes-remediation/

# 2. Deploy RBAC, server, and service
kubectl apply -f k8s/mcp-server/rbac.yaml
kubectl apply -f k8s/mcp-server/deployment.yaml
kubectl apply -f k8s/mcp-server/service.yaml

# 3. Upgrade Holmes Helm release with MCP config
helm upgrade holmesgpt <chart> -f k8s/values-mcp.yaml --reuse-values

# 4. Verify
kubectl logs deployment/kubernetes-remediation-mcp  # should show "Allow arbitrary kubectl commands: False"
kubectl logs deployment/holmesgpt-holmes | grep kubernetes_remediation  # should show "Toolset kubernetes_remediation"
```

**Notes:**

- The `namespace` in `rbac.yaml` ClusterRoleBinding and the URL in `values-mcp.yaml`
  must match the namespace where the MCP server is deployed.
- The MCP server runs in read-only mode (`KUBECTL_ALLOW_ARBITRARY_COMMANDS=false`).
  To enable mutations with approval gating, set it to `true` in `deployment.yaml`
  and add `run_kubectl_command` to `approval_required_tools` in the Helm values.
- The server image source is in [holmes-mcp-integrations/servers/kubernetes-remediation](https://github.com/robusta-dev/holmes-mcp-integrations/tree/main/servers/kubernetes-remediation).

## Helm deployment

See `chart/values.yaml` in the design doc for full Helm configuration including
`customSkills` (runbooks) and mTLS Secret mounting.

Design doc: https://docs.google.com/document/d/166BAUdxgSaYuYcu1Y3rPp9wlwHFYFkACUZTmZFjyOFE/edit
