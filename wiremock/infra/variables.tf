variable "region" {
  type    = string
  default = "us-east-1"
}

variable "name" {
  description = "Prefix for everything this stack creates."
  type        = string
  default     = "novabank"
}

variable "model_id" {
  description = "Model the agents call. Nova Lite through the US inference profile."
  type        = string
  default     = "us.amazon.nova-lite-v1:0"
}

variable "my_ip_cidr" {
  description = "The only address allowed to open the web app on port 8000, for example 203.0.113.7/32. Find yours at https://checkip.amazonaws.com and add /32."
  type        = string
  sensitive   = true
  validation {
    condition     = can(cidrnetmask(var.my_ip_cidr)) && var.my_ip_cidr != "0.0.0.0/0"
    error_message = "Give one address with /32 (your own IP). 0.0.0.0/0 would open the app to the whole internet."
  }
}

variable "instance_type" {
  description = "Size of the web app instance."
  type        = string
  default     = "t3.small"
}

variable "monthly_budget_usd" {
  description = "Spending alert threshold for the whole account tag project=novabank."
  type        = number
  default     = 50
}

variable "alert_email" {
  description = "Where alarms and budget alerts go. Leave empty to skip both. You must click the confirm link in the email."
  type        = string
  sensitive   = true
  default     = ""
}

variable "customer_notice_email" {
  description = "Demo customer address that receives the decision emails (SNS). Leave empty to only write notices to the log."
  type        = string
  sensitive   = true
  default     = ""
}

variable "max_apps_per_hour" {
  description = "Starting value of the per-customer hourly application limit. An operator changes it live afterwards."
  type        = number
  default     = 10
}

variable "latency_alarm_ms" {
  description = "Alarm when the average time for one application is above this. Measure your normal first (guide 05), then set about twice that."
  type        = number
  default     = 20000
}

variable "token_alarm" {
  description = "Alarm when the average tokens per application is above this. Measure your normal first (guide 05), then set about 1.5 times that."
  type        = number
  default     = 12000
}
