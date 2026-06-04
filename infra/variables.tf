variable "project_name" {
  description = "Base project name used to build all Azure resource names."
  type        = string
  default     = "maf-orchestration-demo"
}

variable "location" {
  description = "Azure region where resources are deployed."
  type        = string
  default     = "spaincentral"
}

variable "subscription_id" {
  description = "Target subscription. Leave empty to use active Azure CLI subscription."
  type        = string
  default     = ""
}

variable "environment" {
  description = "Logical environment name used for tags and naming."
  type        = string
  default     = "dev"
}

variable "tags" {
  description = "Common tags applied to all resources."
  type        = map(string)
  default     = {}
}

variable "mcp_container_image" {
  description = "Container image for the Azure MCP container app."
  type        = string
  default     = "mcr.microsoft.com/azure-sdk/azure-mcp:latest"
}

variable "foundry_model_deployment_name" {
  description = "Logical model deployment name used in Foundry."
  type        = string
  default     = "gpt-4.1"
}

variable "foundry_model_name" {
  description = "OpenAI model name used in Foundry deployment."
  type        = string
  default     = "gpt-4.1"
}

variable "foundry_model_version" {
  description = "OpenAI model version used in Foundry deployment."
  type        = string
  default     = "2025-12-11"
}

variable "foundry_rai_policy_name" {
  description = "RAI policy name used in Foundry deployment."
  type        = string
  default     = "Microsoft.DefaultV2"
}

variable "foundry_deployment_sku_name" {
  description = "SKU name for Foundry model deployment."
  type        = string
  default     = "GlobalStandard"
}

variable "foundry_deployment_capacity" {
  description = "Capacity for Foundry model deployment."
  type        = number
  default     = 300
}

variable "storage_public_network_access_enabled" {
  description = "Whether public network access is enabled for the storage account."
  type        = bool
  default     = false
}

variable "vnet_address_space" {
  description = "Address space for the demo virtual network."
  type        = list(string)
  default     = ["10.42.0.0/16"]
}

variable "aca_subnet_prefixes" {
  description = "Subnet prefixes used by the Container Apps environment infrastructure subnet."
  type        = list(string)
  default     = ["10.42.1.0/24"]
}

variable "function_subnet_prefixes" {
  description = "Subnet prefixes used by Function App VNet integration."
  type        = list(string)
  default     = ["10.42.2.0/24"]
}

variable "private_endpoint_subnet_prefixes" {
  description = "Subnet prefixes used by private endpoints."
  type        = list(string)
  default     = ["10.42.3.0/24"]
}

variable "communication_data_location" {
  description = "Azure Communication Services data location."
  type        = string
  default     = "Europe"
}

variable "email_domain_name" {
  description = "Domain name resource for Azure Communication Email."
  type        = string
  default     = "AzureManagedDomain"
}

variable "assign_current_user_data_roles" {
  description = "Whether to grant data-plane roles to the current signed-in user (disable for portable CI/CD-only deployments)."
  type        = bool
  default     = true
}
