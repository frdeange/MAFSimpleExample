# EventoArrow — Microsoft Agent Framework HITL demo

End-to-end **Human-in-the-Loop (HITL)** sample built on the
[Microsoft Agent Framework (MAF)](https://learn.microsoft.com/azure/ai-services/agents/),
Azure AI Foundry, Azure Communication Services (ACS), Azure Functions and an
Azure MCP container app.

A workflow of four agents drafts a change proposal, sends an approval email
with signed `Approve` / `Deny` buttons, blocks until a human clicks one, and
then either executes the change or stops. Decisions travel through an Azure
Storage Queue so the workflow and the Function App stay decoupled.

---

## Table of contents

- [Architecture](#architecture)
- [Repository layout](#repository-layout)
- [How the flow works](#how-the-flow-works)
- [Prerequisites](#prerequisites)
- [1 · Deploy the Azure infrastructure (Terraform)](#1--deploy-the-azure-infrastructure-terraform)
- [2 · Configure the Foundry HITL agent](#2--configure-the-foundry-hitl-agent)
- [3 · Deploy the Function App](#3--deploy-the-function-app)
- [4 · Run the DevUI workflow locally](#4--run-the-devui-workflow-locally)
- [Environment variables reference](#environment-variables-reference)
- [CI/CD with GitHub OIDC](#cicd-with-github-oidc)
- [Operational notes & known limitations](#operational-notes--known-limitations)

---

## Architecture

```mermaid
flowchart LR
    subgraph Local["Developer machine / DevUI"]
        DEV[single_file_maf_devui.py<br/>SequentialBuilder workflow]
    end

    subgraph Foundry["Azure AI Foundry project"]
        MODEL[gpt-5.2 deployment]
        HITL[eventoarrow-mafhitl<br/>hosted agent + MCP email tool]
    end

    subgraph ACA["Container Apps Environment"]
        MCP[Azure MCP container<br/>communication tool]
    end

    subgraph ACS["Azure Communication Services"]
        EMAIL[Email Service<br/>AzureManagedDomain]
    end

    subgraph Func["Azure Function App"]
        FN[function_app.py<br/>/api/approve · /api/deny · /api/confirm]
    end

    subgraph Storage["Storage account (private endpoints)"]
        Q[(approval-decisions queue)]
    end

    USER([Approver inbox])

    DEV -- planner JSON --> HITL
    HITL -- MCP call --> MCP
    MCP -- send email --> EMAIL
    EMAIL -- HTML w/ signed links --> USER
    USER -- click button --> FN
    FN -- enqueue decision --> Q
    DEV -- poll for decision --> Q
```

Everything sits behind the Foundry project: the planner, the waiter and the
executor agents all use the same chat client; the HITL agent is a *hosted*
Foundry agent that owns the MCP email tool. The Function App only validates
HMAC-signed tokens and writes decisions to a queue — it does not call any AI
service itself.

---

## Repository layout

| Path | Purpose |
| --- | --- |
| [single_file_maf_devui.py](single_file_maf_devui.py) | The MAF workflow. Builds four agents (`Change Planner` → `eventoarrow-mafhitl` → `Approval Waiter` → `Execution Agent`) inside a `SequentialBuilder` and serves them through the MAF DevUI on `http://127.0.0.1:8080`. |
| [FunctionApp/](FunctionApp/) | Self-contained Azure Functions (Python v2) project with the approval callbacks. See [FunctionApp/README.md](FunctionApp/README.md). |
| [FunctionApp/function_app.py](FunctionApp/function_app.py) | HTTP triggers `GET /api/approve`, `GET /api/deny` (render a confirmation page), `POST /api/confirm` (the real state-changing endpoint that writes to the queue). The interstitial page exists so Safe-Links / Defender pre-fetch scanners cannot auto-approve a request. |
| [FunctionApp/approval_shared.py](FunctionApp/approval_shared.py) | Reusable helpers: HMAC token sign/verify, signed URL builders, queue I/O (`enqueue_approval_decision`, `wait_for_approval_decision`) and the `prepare_email_approval` factory used by the planner agent. Imported both by the Function App and by `single_file_maf_devui.py`. |
| [FunctionApp/local.settings.sample.json](FunctionApp/local.settings.sample.json) | Template for `local.settings.json` (Functions Core Tools). |
| [FunctionApp/requirements.txt](FunctionApp/requirements.txt) | Runtime dependencies installed remotely by Azure Functions on deploy. |
| [infra/](infra/) | Terraform module that provisions every Azure resource the demo needs. See [infra/README.md](infra/README.md). |
| [infra/main.tf](infra/main.tf) | Resource definitions. |
| [infra/variables.tf](infra/variables.tf) | All tunables (region, project name, model, capacities, subnet prefixes, …). |
| [infra/outputs.tf](infra/outputs.tf) | Outputs you need to plug into `.env` and into the Function App settings. |
| [infra/deploy-interactive.sh](infra/deploy-interactive.sh) | Bash helper that asks for `project_name` / `location` / `subscription_id`, runs `terraform init / validate / plan`, and applies after confirmation. |
| [.env.example](.env.example) | Template for the workflow's runtime configuration (used by `single_file_maf_devui.py`). |

---

## How the flow works

1. **`Change Planner`** calls `load_demo_context()` to grab a mock change-request,
   then calls `request_email_approval(subject, summary, recipient)` (which is a
   thin wrapper around `approval_shared.prepare_email_approval`). That helper:
   - mints a fresh `approval_id` (uuid),
   - creates two short-lived HMAC-signed tokens (`APPROVED` / `DENIED`, 15 min TTL),
   - builds the `approve_url` / `deny_url` pointing at `APPROVAL_FUNCTION_BASE_URL`,
   - returns a ready-to-send HTML body.
   The planner emits a strict JSON payload (no prose) so the next agent can consume it.
2. **`eventoarrow-mafhitl`** (hosted Foundry agent) receives that JSON and
   invokes its MCP `communication` tool against the Azure MCP container. The
   container, in turn, calls Azure Communication Services' Email API and sends
   the HTML to the recipient.
3. **The recipient** clicks `Approve` or `Deny`. The browser hits
   `GET /api/approve?token=…` or `GET /api/deny?token=…` on the Function App.
   To defeat email link scanners that auto-fetch GETs, the Function responds
   with an HTML page that POSTs `/api/confirm` only after a real click.
4. **`/api/confirm`** verifies the HMAC, the expiry, and the expected decision,
   then writes a JSON message
   `{approval_id, decision, actor, resolved_at}` into the
   `approval-decisions` Storage Queue.
5. **`Approval Waiter`** has been polling that queue (`wait_for_approval_decision`,
   default timeout 15 min) since the email was sent. It pulls the message,
   matches it against the `approval_id`, deletes it, and emits a compact JSON.
6. **`Execution Agent`** branches on `decision`:
   `APPROVED` → produces the next operational steps,
   `DENIED` / `TIMED_OUT` → reports that nothing was applied.

> `chain_only_agent_responses=True` is passed to the `SequentialBuilder`
> because the hosted Foundry agent emits paired `mcp_call` + `reasoning`
> response items that the Responses API rejects when re-sent by downstream
> participants. The `strip_foundry_mcp_artifacts` middleware adds an extra
> safety net for any agent that does receive the raw thread.

---

## Prerequisites

- An Azure subscription where you have **Owner** (or Contributor + User Access
  Administrator) at the target Resource Group scope — Terraform creates
  several role assignments.
- The following tooling on the developer machine:
  - [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) ≥ 2.60
    (logged in with `az login` against the right tenant/subscription).
  - [Terraform](https://developer.hashicorp.com/terraform/downloads) ≥ 1.8.
  - [Azure Functions Core Tools v4](https://learn.microsoft.com/azure/azure-functions/functions-run-local)
    (for local Function execution and `func azure functionapp publish`).
  - Python 3.11 + `pip` (the Function App targets 3.11 too).
  - `zip` (used by the deployment snippet in
    [FunctionApp/README.md](FunctionApp/README.md)).
- An Azure region where the Foundry model you choose
  (`gpt-5.2` by default, see [infra/variables.tf](infra/variables.tf)) is
  available with enough capacity.

---

## 1 · Deploy the Azure infrastructure (Terraform)

The Terraform stack in [infra/](infra/) provisions everything below in a
single `apply`:

| Resource | Notes |
| --- | --- |
| Resource Group `rg-<project>-<env>` | Holds every other resource. |
| Log Analytics workspace + Application Insights | Wired into both the Function App and the MCP container. |
| Azure AI Foundry (`Microsoft.CognitiveServices/accounts` kind `AIServices`) + Project + Model deployment | `local_auth_enabled = false`, so all access is via Entra ID. |
| Storage Account (`StandardV2`, LRS) | `public_network_access_enabled = false` by default. Private endpoints for `blob`, `queue` and `table` sub-resources, with matching `privatelink.*.core.windows.net` zones linked to the VNet. |
| Virtual Network with 3 subnets | `aca-infra` (delegated to `Microsoft.App/environments`), `function-integration` (delegated to `Microsoft.Web/serverFarms`), `private-endpoints`. |
| Container Apps Environment + `azure-mcp` Container App | Pulls `mcr.microsoft.com/azure-sdk/azure-mcp:latest` by default; system-assigned MI is granted **Cognitive Services OpenAI User** on the Foundry account. |
| Linux Function App + Service Plan (`B1`) | VNet-integrated through `function-integration`; storage access via system-assigned MI (no connection strings). |
| Azure Communication Service + Email Service + `AzureManagedDomain` | Used by the HITL agent's MCP `communication` tool to send the approval email. |
| User-Assigned Managed Identity `…-cicd-uai` | Dedicated for GitHub OIDC-based deployments. |
| RBAC | Function App MI gets `Storage Blob Data Owner`, `Storage Queue Data Contributor`, `Storage Table Data Contributor` on the storage account. When `assign_current_user_data_roles = true` (default), the same three roles are granted to the user running `terraform apply` so they can hit the private-endpoint-protected storage from their laptop too. CI/CD UAI gets `Contributor` on the RG and on the ACA Environment. |

### Apply

Interactive flow (asks for the three inputs and confirms before applying):

```bash
cd infra
./deploy-interactive.sh
```

Or directly:

```bash
cd infra
terraform init
terraform validate
terraform plan \
  -var "project_name=eventoarrow-maf" \
  -var "location=spaincentral" \
  -var "subscription_id=<optional, defaults to az CLI>" \
  -out tfplan
terraform apply tfplan
```

Common variables to override (full list in [infra/variables.tf](infra/variables.tf)):

| Variable | Default | When to change |
| --- | --- | --- |
| `project_name` | `maf-orchestration-demo` | Drives every resource name. |
| `location` | `spaincentral` | Pick a region where your Foundry model exists. |
| `foundry_model_name` / `foundry_model_version` / `foundry_model_deployment_name` | `gpt-5.2` / `2025-12-11` / `gpt-5.2` | If you want a different model. |
| `foundry_deployment_capacity` | `300` | Lower it if your quota is tight. |
| `mcp_container_image` | `mcr.microsoft.com/azure-sdk/azure-mcp:latest` | Pin a digest for production. |
| `storage_public_network_access_enabled` | `false` | Set to `true` only if you cannot reach the storage account from inside the VNet. |
| `assign_current_user_data_roles` | `true` | Set to `false` in CI to avoid granting data-plane roles to the build identity. |
| `vnet_address_space`, `aca_subnet_prefixes`, `function_subnet_prefixes`, `private_endpoint_subnet_prefixes` | `10.42.0.0/16` and `/24`s | Change to avoid collisions with peered networks. |

### Capture outputs

After `apply`, take note of:

```bash
terraform output -json | jq '.'
```

You will need at least:

| Terraform output | Where it goes |
| --- | --- |
| `function_app_name` | Target for `func azure functionapp publish`. |
| `storage_account_name` | Used to build `APPROVAL_QUEUE_SERVICE_URI` (`https://<name>.queue.core.windows.net/`). |
| `foundry_project_endpoint` | `FOUNDRY_PROJECT_ENDPOINT` in `.env` and in the Function App settings. |
| `communication_service_name` / `email_service_name` | Used when configuring the HITL agent's MCP email tool and the `ACS_FROM_EMAIL` sender. |
| `cicd_uai.client_id` + `azure_auth_context.tenant_id` / `subscription_id` | GitHub OIDC secrets — see [CI/CD section](#cicd-with-github-oidc). |

---

## 2 · Configure the Foundry HITL agent

The hosted agent referenced by `FOUNDRY_HITL_AGENT_NAME`
(`eventoarrow-mafhitl` by default) is **not** created by Terraform — it lives
inside the Foundry project. Create it once in the
[Foundry portal](https://ai.azure.com):

1. Inside the project provisioned above, create a new **Hosted Agent**.
2. Set instructions that:
   - read the incoming planner JSON,
   - call the `communication` MCP tool with `subject`, `html_body`,
     `from_email` (the Azure managed domain sender) and `recipient_email`,
   - emit a confirmation referencing the same `approval_id`.
3. Attach the MCP server hosted by the `azure-mcp` Container App as a tool
   (use its ingress FQDN, e.g.
   `https://<aca_mcp_name>.<region>.azurecontainerapps.io`) and expose only
   the `communication` tool.
4. Optionally pin a version and set `FOUNDRY_HITL_AGENT_VERSION` instead of
   relying on the preview `allow_preview=True` path.

> The MCP container's system-assigned MI already has Cognitive Services /
> Communication access through role assignments created by Terraform. If you
> rebuild the container image, keep the same MI binding.

---

## 3 · Deploy the Function App

The Function App is what holds the public `/api/approve`, `/api/deny` and
`/api/confirm` endpoints that the approval email links to. Deploy **only** the
contents of `FunctionApp/` — do not zip the whole repo.

```bash
cd FunctionApp
func azure functionapp publish "$(terraform -chdir=../infra output -raw function_app_name)" --python
```

Or using a zip (mirrors [FunctionApp/README.md](FunctionApp/README.md)):

```bash
cd FunctionApp
zip -r ../functionapp-package.zip .
az functionapp deployment source config-zip \
  -g "$(terraform -chdir=../infra output -raw resource_group_name)" \
  -n "$(terraform -chdir=../infra output -raw function_app_name)" \
  --src ../functionapp-package.zip
```

Then set the four runtime settings that are **not** managed by Terraform
(Terraform only seeds Application Insights and Python runtime settings — the
HMAC secret and approval URLs are deliberately left to the operator):

```bash
RG="$(terraform -chdir=infra output -raw resource_group_name)"
FN="$(terraform -chdir=infra output -raw function_app_name)"
ST="$(terraform -chdir=infra output -raw storage_account_name)"

HMAC_SECRET="$(openssl rand -hex 32)"   # 64 hex chars

az functionapp config appsettings set -g "$RG" -n "$FN" --settings \
  "APPROVAL_HMAC_SECRET=$HMAC_SECRET" \
  "APPROVAL_QUEUE_NAME=approval-decisions" \
  "APPROVAL_QUEUE_SERVICE_URI=https://${ST}.queue.core.windows.net/" \
  "APPROVAL_FUNCTION_BASE_URL=https://${FN}.azurewebsites.net"
```

**Save the same `HMAC_SECRET` in your local `.env`** — both sides must sign
with the same key or every approval link will fail with
*Invalid token signature*.

The Function App's system-assigned MI is already granted `Storage Queue Data
Contributor` by Terraform, so it can create and write to the queue using
`DefaultAzureCredential` (no keys, no connection strings).

---

## 4 · Run the DevUI workflow locally

Install the Python dependencies for the workflow (the
[agent-framework](https://pypi.org/project/agent-framework/) preview, its
`devui` / `foundry` extras, `azure-identity` and `python-dotenv`):

```bash
python -m venv .venv
source .venv/bin/activate           # PowerShell: .venv\Scripts\Activate.ps1
pip install "agent-framework[foundry,devui]" azure-identity python-dotenv
pip install -r FunctionApp/requirements.txt   # for approval_shared helpers
```

Sign in so `AzureCliCredential` can mint tokens for Foundry **and** the queue:

```bash
az login
az account set --subscription <subscription-id>
```

Create a `.env` next to `single_file_maf_devui.py` from [.env.example](.env.example)
and fill it with the values produced by Terraform plus the same HMAC secret
you set on the Function App. The minimum set is documented in
[Environment variables reference](#environment-variables-reference).

Launch the DevUI:

```bash
python single_file_maf_devui.py
```

A browser tab opens on `http://127.0.0.1:8080`. Run the workflow — you will
see the planner emit JSON, the HITL agent send the email through Azure
Communication Services, the waiter blocking on the queue, and the executor
producing the final response after you click `Approve` or `Deny` in your
inbox.

### Running the Function App locally (optional)

Useful when iterating on the callbacks. Copy
[FunctionApp/local.settings.sample.json](FunctionApp/local.settings.sample.json)
to `FunctionApp/local.settings.json`, set the same HMAC secret as `.env`, and:

```bash
cd FunctionApp
func start
```

Point `APPROVAL_FUNCTION_BASE_URL` (in `.env` and `local.settings.json`) at
the local URL, e.g. `http://localhost:7071`, or expose it via
[devtunnels](https://learn.microsoft.com/azure/developer/dev-tunnels/) /
ngrok if you want the real email links to reach your laptop.

---

## Environment variables reference

Used by `single_file_maf_devui.py` (read from `.env`) and by the Function App
(read from `local.settings.json` locally or App Settings in Azure). The same
`APPROVAL_*` values must match on both sides or signature verification fails.

| Variable | Used by | Description |
| --- | --- | --- |
| `FOUNDRY_PROJECT_ENDPOINT` (or `AZURE_AI_PROJECT_ENDPOINT`) | Workflow | Foundry project URL, e.g. `https://<account>.services.ai.azure.com/api/projects/<project>`. From `terraform output foundry_project_endpoint`. |
| `FOUNDRY_MODEL` / `FOUNDRY_MODEL_DEPLOYMENT_NAME` / `AZURE_AI_MODEL_DEPLOYMENT_NAME` | Workflow | Name of the model deployment to use for the planner / waiter / executor agents. |
| `FOUNDRY_HITL_AGENT_NAME` | Workflow | Hosted Foundry agent that owns the MCP email tool. Defaults to `eventoarrow-mafhitl`. |
| `FOUNDRY_HITL_AGENT_VERSION` | Workflow | Optional. When unset, the code uses `allow_preview=True` (required for Hosted Agents on the Responses preview surface). |
| `APPROVAL_FUNCTION_BASE_URL` | Workflow + Function | Public base URL of the Function App used to build approve/deny links (`https://<funcapp>.azurewebsites.net`). |
| `APPROVAL_QUEUE_NAME` | Workflow + Function | Defaults to `approval-decisions`. The queue is auto-created on first use. |
| `APPROVAL_QUEUE_SERVICE_URI` | Workflow + Function | `https://<storage>.queue.core.windows.net/`. Preferred over a connection string — uses `DefaultAzureCredential`. |
| `APPROVAL_QUEUE_CONNECTION_STRING` | Workflow + Function | Fallback when no `*_SERVICE_URI` is set. `UseDevelopmentStorage=true` works against Azurite for local dev. |
| `APPROVAL_HMAC_SECRET` | Workflow + Function | Shared secret used to HMAC-sign approval tokens. Must be identical on both sides. Generate with `openssl rand -hex 32`. |
| `APPROVAL_RECIPIENT_EMAIL` | Workflow | Default recipient when the planner does not override it. |
| `ACS_FROM_EMAIL` | Workflow | Sender address from the Azure managed domain, e.g. `DoNotReply@<id>.azurecomm.net`. Surfaced in the planner JSON so the HITL agent can pass it to the MCP communication tool. |
| `APPROVAL_TIMEOUT_SECONDS` | Workflow (currently informational; defaults inside `wait_for_human_approval` to `900`) | How long the waiter polls the queue before returning `TIMED_OUT`. |
| `LOG_LEVEL`, `DEFAULT_SCENARIO`, `ENABLE_INSTRUMENTATION`, `ENABLE_SENSITIVE_DATA` | Workflow | Future-use knobs from the demo profile. Safe defaults. |

---

## CI/CD with GitHub OIDC

Terraform provisions a dedicated User-Assigned Managed Identity
(`…-cicd-uai`) and grants it `Contributor` on the resource group and on the
ACA Environment, so a GitHub workflow can deploy Terraform updates and
publish new Function App / container revisions without any client secret.

After `terraform apply`:

```bash
CLIENT_ID=$(terraform -chdir=infra output -json cicd_uai | jq -r '.client_id')
TENANT_ID=$(terraform -chdir=infra output -json azure_auth_context | jq -r '.tenant_id')
SUB_ID=$(terraform -chdir=infra output -json azure_auth_context | jq -r '.subscription_id')

# In GitHub → repo → Settings → Secrets and variables → Actions:
#   AZURE_CLIENT_ID_MAF       = $CLIENT_ID
#   AZURE_TENANT_ID           = $TENANT_ID
#   AZURE_SUBSCRIPTION_ID     = $SUB_ID
```

Then attach a federated credential to the UAI so it trusts pushes to `main`
(see the snippet in [infra/README.md](infra/README.md#cicd-setup-github-oidc))
and log in from your workflow with `azure/login@v2` using those secrets.

---

## Operational notes & known limitations

- **Single approval in flight.** The waiter pulls a single message that
  matches `approval_id`. If you need concurrent approvals, externalize the
  decision state (Table Storage, Cosmos DB) and keep the queue purely as a
  notification channel.
- **No deduplication.** A second click after the first one is recorded will
  enqueue a duplicate message; the first consumed wins. Add a Table-Storage
  lookup keyed by `approval_id` if you need true idempotency.
- **Token lifetime is 15 minutes** by default
  (`prepare_email_approval(expires_in_seconds=900)`). Clicks after that
  return *Token expired* — re-run the workflow.
- **The interstitial `/api/approve` → `/api/confirm` page is intentional.**
  Without it, link scanners in Outlook / Defender for Office 365 pre-fetch
  the GET URL and auto-resolve the approval. Do not change those routes to
  one-shot GETs.
- **Service Plan is `B1`** (see [infra/main.tf](infra/main.tf)), not Flex
  Consumption. There is no cold-start concern for a long-running HITL flow,
  and `B1` keeps the VNet integration straightforward.
- **Storage is locked down by default.** With
  `storage_public_network_access_enabled = false`, anything outside the VNet
  cannot reach the queue. When running the workflow from your laptop, either
  set that variable to `true` plus a firewall allow-list, or run the
  workflow from inside the VNet (e.g. a Codespace / dev container peered to
  it). The `assign_current_user_data_roles = true` default already grants
  you the RBAC half of the picture.
- **`local_auth_enabled = false`** on the Foundry account: every call uses
  Entra ID. Make sure `az login` returns a principal that has at least
  `Cognitive Services OpenAI User` (and `Azure AI Developer` for the
  hosted-agent surface) on the Foundry account.
- **Storage Queue access from local dev machine is blocked.** The storage account
  has `publicNetworkAccess=Disabled` by default, which is a security requirement.
  Running `python single_file_maf_devui.py` on your laptop will fail at the
  `wait_for_approval_decision()` step with a 403 `AuthorizationFailure` when
  polling the queue. This is **expected and by-design**. Your RBAC role
  (`Storage Queue Data Contributor`) is correctly assigned; the network firewall
  is blocking you. The workflow works perfectly when the waiter runs inside Azure
  (e.g. inside a Container App or through a peered dev environment). For local
  testing, use one of:
  1. Deploy and run the workflow in a Container App inside the VNet.
  2. Temporarily add your laptop's IP to the storage firewall allow-list and set
     `storage_public_network_access_enabled = true` in Terraform (revert after testing).
  3. Use an Azurite local storage emulator instead of Azure Storage (point
     `APPROVAL_QUEUE_CONNECTION_STRING` to `UseDevelopmentStorage=true`).