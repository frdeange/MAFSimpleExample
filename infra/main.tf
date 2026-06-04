locals {
  project_slug_raw = lower(replace(var.project_name, "/[^a-z0-9-]/", "-"))
  project_slug     = trim(replace(local.project_slug_raw, "/-+/", "-"), "-")

  base_slug    = local.project_slug != "" ? local.project_slug : "maf"
  compact_name = replace(local.base_slug, "/[^a-z0-9]/", "")
  base_compact = local.compact_name != "" ? local.compact_name : "maf"

  default_tags = merge(
    {
      environment = var.environment
      managedBy   = "terraform"
      project     = var.project_name
      stack       = "MAFOrchestrationDemo"
    },
    var.tags
  )
}

data "azurerm_client_config" "current" {}

resource "random_string" "name_suffix" {
  length  = 5
  special = false
  upper   = false

  keepers = {
    project_name = var.project_name
    location     = var.location
  }
}

locals {
  suffix = random_string.name_suffix.result

  rg_name              = "rg-${local.base_slug}-${var.environment}"
  log_analytics_name   = substr("${local.base_slug}-${local.suffix}-law", 0, 63)
  app_insights_name    = substr("${local.base_slug}-${local.suffix}-appi", 0, 255)
  foundry_name         = substr("${local.base_compact}fdry${local.suffix}", 0, 64)
  foundry_project_name = substr("${local.base_slug}-${local.suffix}-project", 0, 64)
  model_deployment     = substr(var.foundry_model_deployment_name, 0, 64)

  storage_name = substr("${local.base_compact}st${local.suffix}", 0, 24)
  vnet_name    = substr("${local.base_slug}-${local.suffix}-vnet", 0, 64)
  aca_env_name = substr("${local.base_slug}-${local.suffix}-acaenv", 0, 32)
  aca_mcp_name = substr("${local.base_slug}-${local.suffix}-azuremcp", 0, 32)

  service_plan_name = substr("${local.base_slug}-${local.suffix}-plan", 0, 40)
  function_name     = substr("${local.base_slug}-${local.suffix}-func", 0, 60)
  cicd_uai_name     = substr("${local.base_slug}-${local.suffix}-cicd-uai", 0, 128)
  storage_blob_pe_name  = substr("${local.base_slug}-${local.suffix}-st-blob-pe", 0, 80)
  storage_queue_pe_name = substr("${local.base_slug}-${local.suffix}-st-queue-pe", 0, 80)
  storage_table_pe_name = substr("${local.base_slug}-${local.suffix}-st-table-pe", 0, 80)

  communication_name = substr("${local.base_slug}-${local.suffix}-comm", 0, 63)
  email_name         = substr("${local.base_slug}-${local.suffix}-email", 0, 63)
}

resource "azurerm_resource_group" "main" {
  name     = local.rg_name
  location = var.location
  tags     = local.default_tags
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = local.log_analytics_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.default_tags
}

resource "azurerm_application_insights" "main" {
  name                = local.app_insights_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  workspace_id        = azurerm_log_analytics_workspace.main.id
  application_type    = "web"
  tags                = local.default_tags
}

resource "azurerm_cognitive_account" "foundry" {
  name                          = local.foundry_name
  location                      = azurerm_resource_group.main.location
  resource_group_name           = azurerm_resource_group.main.name
  kind                          = "AIServices"
  sku_name                      = "S0"
  custom_subdomain_name         = local.foundry_name
  local_auth_enabled            = false
  public_network_access_enabled = true
  project_management_enabled    = true
  tags                          = local.default_tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_cognitive_account_project" "main" {
  cognitive_account_id = azurerm_cognitive_account.foundry.id
  name                 = local.foundry_project_name
  display_name         = local.foundry_project_name
  location             = azurerm_resource_group.main.location
  description          = "MAF orchestration project managed by Terraform"
  tags                 = local.default_tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_cognitive_deployment" "main" {
  cognitive_account_id       = azurerm_cognitive_account.foundry.id
  name                       = local.model_deployment
  rai_policy_name            = var.foundry_rai_policy_name
  dynamic_throttling_enabled = false
  version_upgrade_option     = "OnceNewDefaultVersionAvailable"

  model {
    format  = "OpenAI"
    name    = var.foundry_model_name
    version = var.foundry_model_version
  }

  sku {
    name     = var.foundry_deployment_sku_name
    capacity = var.foundry_deployment_capacity
  }
}

resource "azurerm_storage_account" "main" {
  name                            = local.storage_name
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  public_network_access_enabled   = var.storage_public_network_access_enabled
  allow_nested_items_to_be_public = false
  tags                            = local.default_tags

  blob_properties {
    versioning_enabled = true
  }
}

resource "azurerm_virtual_network" "main" {
  name                = local.vnet_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = var.vnet_address_space
  tags                = local.default_tags
}

resource "azurerm_user_assigned_identity" "cicd" {
  name                = local.cicd_uai_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.default_tags
}

resource "azurerm_subnet" "aca_infra" {
  name                 = "aca-infra"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = var.aca_subnet_prefixes

  delegation {
    name = "aca-delegation"

    service_delegation {
      name = "Microsoft.App/environments"
      actions = [
        "Microsoft.Network/virtualNetworks/subnets/action",
      ]
    }
  }
}

resource "azurerm_subnet" "function_integration" {
  name                 = "function-integration"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = var.function_subnet_prefixes

  delegation {
    name = "functionapp-delegation"

    service_delegation {
      name = "Microsoft.Web/serverFarms"
      actions = [
        "Microsoft.Network/virtualNetworks/subnets/action",
      ]
    }
  }
}

resource "azurerm_subnet" "private_endpoints" {
  name                 = "private-endpoints"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = var.private_endpoint_subnet_prefixes
}

resource "azurerm_private_dns_zone" "storage_blob" {
  name                = "privatelink.blob.core.windows.net"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.default_tags
}

resource "azurerm_private_dns_zone" "storage_queue" {
  name                = "privatelink.queue.core.windows.net"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.default_tags
}

resource "azurerm_private_dns_zone" "storage_table" {
  name                = "privatelink.table.core.windows.net"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.default_tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "storage_blob" {
  name                  = "${local.base_slug}-${local.suffix}-blob-link"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.storage_blob.name
  virtual_network_id    = azurerm_virtual_network.main.id
  registration_enabled  = false
  tags                  = local.default_tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "storage_queue" {
  name                  = "${local.base_slug}-${local.suffix}-queue-link"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.storage_queue.name
  virtual_network_id    = azurerm_virtual_network.main.id
  registration_enabled  = false
  tags                  = local.default_tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "storage_table" {
  name                  = "${local.base_slug}-${local.suffix}-table-link"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.storage_table.name
  virtual_network_id    = azurerm_virtual_network.main.id
  registration_enabled  = false
  tags                  = local.default_tags
}

resource "azurerm_private_endpoint" "storage_blob" {
  name                = local.storage_blob_pe_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = local.default_tags

  private_service_connection {
    name                           = "${local.base_slug}-${local.suffix}-blob-psc"
    private_connection_resource_id = azurerm_storage_account.main.id
    subresource_names              = ["blob"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "blob-zone-group"
    private_dns_zone_ids = [azurerm_private_dns_zone.storage_blob.id]
  }
}

resource "azurerm_private_endpoint" "storage_queue" {
  name                = local.storage_queue_pe_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = local.default_tags

  private_service_connection {
    name                           = "${local.base_slug}-${local.suffix}-queue-psc"
    private_connection_resource_id = azurerm_storage_account.main.id
    subresource_names              = ["queue"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "queue-zone-group"
    private_dns_zone_ids = [azurerm_private_dns_zone.storage_queue.id]
  }
}

resource "azurerm_private_endpoint" "storage_table" {
  name                = local.storage_table_pe_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = local.default_tags

  private_service_connection {
    name                           = "${local.base_slug}-${local.suffix}-table-psc"
    private_connection_resource_id = azurerm_storage_account.main.id
    subresource_names              = ["table"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "table-zone-group"
    private_dns_zone_ids = [azurerm_private_dns_zone.storage_table.id]
  }
}

resource "azurerm_container_app_environment" "main" {
  name                       = local.aca_env_name
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  infrastructure_subnet_id   = azurerm_subnet.aca_infra.id
  tags                       = local.default_tags
}

resource "azurerm_container_app" "azure_mcp" {
  name                         = local.aca_mcp_name
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  tags                         = local.default_tags

  identity {
    type = "SystemAssigned"
  }

  ingress {
    external_enabled = true
    target_port      = 8080

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1
    max_replicas = 3

    container {
      name   = "azuremcp"
      image  = var.mcp_container_image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        value = azurerm_application_insights.main.connection_string
      }
    }
  }
}

resource "azurerm_role_assignment" "azure_mcp_foundry_openai_user" {
  scope                = azurerm_cognitive_account.foundry.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_container_app.azure_mcp.identity[0].principal_id
}

resource "azurerm_service_plan" "main" {
  name                = local.service_plan_name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  os_type             = "Linux"
  sku_name            = "B1"
  tags                = local.default_tags
}

resource "azurerm_linux_function_app" "main" {
  name                       = local.function_name
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  service_plan_id            = azurerm_service_plan.main.id
  storage_account_name       = azurerm_storage_account.main.name
  virtual_network_subnet_id  = azurerm_subnet.function_integration.id
  storage_uses_managed_identity = true
  https_only                 = true
  tags                       = local.default_tags

  identity {
    type = "SystemAssigned"
  }

  site_config {
    vnet_route_all_enabled = true

    application_stack {
      python_version = "3.11"
    }
  }

  app_settings = {
    "FUNCTIONS_WORKER_RUNTIME"               = "python"
    "APPINSIGHTS_INSTRUMENTATIONKEY"         = azurerm_application_insights.main.instrumentation_key
    "APPLICATIONINSIGHTS_CONNECTION_STRING"  = azurerm_application_insights.main.connection_string
    "WEBSITE_VNET_ROUTE_ALL"                 = "1"
  }
}

resource "azurerm_role_assignment" "function_storage_blob_data_owner" {
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = azurerm_linux_function_app.main.identity[0].principal_id
}

resource "azurerm_role_assignment" "function_storage_queue_data_contributor" {
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Queue Data Contributor"
  principal_id         = azurerm_linux_function_app.main.identity[0].principal_id
}

resource "azurerm_role_assignment" "function_storage_table_data_contributor" {
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Table Data Contributor"
  principal_id         = azurerm_linux_function_app.main.identity[0].principal_id
}

resource "azurerm_role_assignment" "current_user_storage_blob_data_owner" {
  count                = var.assign_current_user_data_roles ? 1 : 0
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "current_user_storage_queue_data_contributor" {
  count                = var.assign_current_user_data_roles ? 1 : 0
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Queue Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "current_user_storage_table_data_contributor" {
  count                = var.assign_current_user_data_roles ? 1 : 0
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Table Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "cicd_rg_contributor" {
  scope                = azurerm_resource_group.main.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.cicd.principal_id
}

resource "azurerm_role_assignment" "cicd_aca_env_contributor" {
  scope                = azurerm_container_app_environment.main.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.cicd.principal_id
}

resource "azurerm_communication_service" "main" {
  name                = local.communication_name
  resource_group_name = azurerm_resource_group.main.name
  data_location       = var.communication_data_location
  tags                = local.default_tags
}

resource "azurerm_email_communication_service" "main" {
  name                = local.email_name
  resource_group_name = azurerm_resource_group.main.name
  data_location       = var.communication_data_location
  tags                = local.default_tags
}

resource "azurerm_email_communication_service_domain" "main" {
  name          = var.email_domain_name
  email_service_id = azurerm_email_communication_service.main.id
  domain_management = "AzureManaged"
  tags             = local.default_tags
}
