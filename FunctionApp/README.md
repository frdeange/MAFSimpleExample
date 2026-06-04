# Azure Function App — Approval Callbacks

This folder is a self-contained Azure Function App that receives HTTP callbacks from
approval emails sent by the MAF workflow.

## Files

| File | Purpose |
| --- | --- |
| `function_app.py` | HTTP trigger entry points: `GET /api/approve`, `GET /api/deny` |
| `approval_shared.py` | Shared helpers: HMAC token signing/verification, Azure Storage Queue I/O |
| `host.json` | Functions runtime configuration |
| `requirements.txt` | Python dependencies (installed remotely on Flex Consumption) |
| `local.settings.sample.json` | Template for local development settings |

## Deployment (from this folder)

```bash
cd FunctionApp
zip -r ../functionapp-package.zip .
az functionapp deployment source config-zip \
  -g RG-EventoArrow \
  -n eventoarrow-functionapp \
  --src ../functionapp-package.zip
```

## Required App Settings

| Name | Value |
| --- | --- |
| `APPROVAL_HMAC_SECRET` | Shared HMAC secret (64 hex chars) |
| `APPROVAL_QUEUE_NAME` | `approval-decisions` |
| `APPROVAL_QUEUE_SERVICE_URI` | `https://<storage-account>.queue.core.windows.net/` |
| `APPROVAL_FUNCTION_BASE_URL` | Public base URL of the Function App |

The Function App's system-assigned Managed Identity must have the
**Storage Queue Data Contributor** role on the storage account.

## Forbidden App Settings (Flex Consumption SKU)

The following must **NOT** be set:

- `SCM_DO_BUILD_DURING_DEPLOYMENT`
- `ENABLE_ORYX_BUILD`

Flex Consumption handles remote build automatically and rejects these legacy settings.
