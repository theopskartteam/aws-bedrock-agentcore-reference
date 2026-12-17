output "runtime_arns" {
  description = "The seven keys the web app needs in NOVABANK_RUNTIME_ARNS (already written to /etc/novabank.env on the instance)."
  value = merge({ for r, rt in aws_bedrockagentcore_agent_runtime.specialist : r => rt.agent_runtime_arn },
  { coordinator = aws_bedrockagentcore_agent_runtime.coordinator.agent_runtime_arn })
}

output "app_url" {
  description = "Open this in your browser (only your IP can)."
  value       = "http://${aws_eip.app.public_ip}:8000"
}

output "app_instance_id" { value = aws_instance.app.id }
output "app_private_ip" { value = aws_network_interface.app.private_ip }
output "gateway_url" { value = aws_bedrockagentcore_gateway.tools.gateway_url }
output "memory_id" { value = aws_bedrockagentcore_memory.chat.id }
output "guardrail_id" { value = aws_bedrock_guardrail.main.guardrail_id }
output "guardrail_version" { value = aws_bedrock_guardrail_version.main.version }
output "code_bucket" { value = aws_s3_bucket.code.id }
output "dashboard" { value = aws_cloudwatch_dashboard.main.dashboard_name }
output "ops_topic_arn" { value = aws_sns_topic.ops.arn }
output "customer_topic_arn" { value = aws_sns_topic.customer.arn }
