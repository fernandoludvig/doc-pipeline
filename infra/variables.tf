variable "region" {
  type    = string
  default = "us-east-2"
}

variable "project" {
  type    = string
  default = "doc-pipeline"
}

variable "bedrock_model_id" {
  type        = string
  description = "Bedrock model or inference profile id for Claude Haiku. Check with: aws bedrock list-inference-profiles"
}

variable "budget_email" {
  type        = string
  description = "Receives the monthly budget alerts."
}

variable "budget_usd" {
  type    = number
  default = 10
}

variable "daily_upload_limit" {
  type    = number
  default = 50
}

variable "webhook_url" {
  type        = string
  default     = ""
  description = "Destination for approved invoices. Empty = the bundled demo receiver."
}
