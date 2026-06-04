output "resource_group_name" {
  description = "Resource Group name for MAFOrchestrationDemo."
  value       = azurerm_resource_group.main.name
}

output "storage_account_name" {
  description = "Storage account name used by the demo."
  value       = azurerm_storage_account.main.name
}

output "function_app_name" {
  description = "Function App name."
  value       = azurerm_linux_function_app.main.name
}

output "container_app_name" {
  description = "Azure MCP Container App name."
  value       = azurerm_container_app.azure_mcp.name
}

output "foundry_project_endpoint" {
  description = "Azure AI Foundry project endpoint."
  value       = "https://${azurerm_cognitive_account.foundry.custom_subdomain_name}.services.ai.azure.com/api/projects/${azurerm_cognitive_account_project.main.name}"
}

output "communication_service_name" {
  description = "Azure Communication Service name."
  value       = azurerm_communication_service.main.name
}

output "email_service_name" {
  description = "Azure Communication Email service name."
  value       = azurerm_email_communication_service.main.name
}

output "cicd_uai" {
  description = "Dedicated CI/CD user-assigned identity details for GitHub deployments."
  value = {
    name         = azurerm_user_assigned_identity.cicd.name
    id           = azurerm_user_assigned_identity.cicd.id
    client_id    = azurerm_user_assigned_identity.cicd.client_id
    principal_id = azurerm_user_assigned_identity.cicd.principal_id
  }
}

output "azure_auth_context" {
  description = "Tenant and subscription values required by GitHub OIDC login."
  value = {
    tenant_id       = data.azurerm_client_config.current.tenant_id
    subscription_id = data.azurerm_client_config.current.subscription_id
  }
}
