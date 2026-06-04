# MAFOrchestrationDemo

Terraform project for the MAF orchestration demo stack.

## Scope

This project owns infrastructure that is separate from the Prompt Challenge portal:

- Resource Group
- Log Analytics Workspace
- Application Insights
- Azure AI Foundry (account, project, and model deployment)
- Storage Account
- Virtual Network and delegated subnet for Container Apps Environment
- Container Apps Environment
- Azure MCP Container App
- Linux Function App and Service Plan
- Azure Communication Service
- Azure Communication Email Service and Azure managed domain

## Commands

```bash
terraform init
terraform validate
terraform plan -out tfplan
terraform apply tfplan
```

## Identity Model

- Runtime identities:
	- `azurerm_linux_function_app.main` uses System Assigned identity.
	- `azurerm_container_app.azure_mcp` uses System Assigned identity.
- CI/CD identity:
	- `azurerm_user_assigned_identity.cicd` is only for GitHub deployment automation.

Storage authentication for Function App is managed identity based (`storage_uses_managed_identity = true`), no storage key usage.

## CI/CD Setup (GitHub OIDC)

1. Deploy Terraform and capture output `cicd_uai`.
2. Store `cicd_uai.client_id` as `AZURE_CLIENT_ID_MAF` in GitHub.
3. Configure OIDC federated credential on the CI/CD identity:

```bash
az identity federated-credential create \
	--name gha-main \
	--identity-name <maf-cicd-uai-name> \
	--resource-group <maf-rg> \
	--issuer https://token.actions.githubusercontent.com \
	--subject repo:<org>/<repo>:ref:refs/heads/main \
	--audience api://AzureADTokenExchange
```

4. In workflow, login with OIDC using `azure/login@v2` and run Terraform from this folder.
