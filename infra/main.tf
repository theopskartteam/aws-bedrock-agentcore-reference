data "aws_caller_identity" "me" {}

locals {
  specialists = ["intake", "document", "policy", "credit", "compliance", "decision"]
  agents      = concat(local.specialists, ["coordinator"])
  tools       = jsondecode(file("${path.module}/tools.json"))
  zip_dir     = "${path.module}/../build/zips"
  account_id  = data.aws_caller_identity.me.account_id
}

# ---------- 1. Where the code lives: one zip per agent plus one for the tools, versioned ----------
resource "aws_s3_bucket" "code" {
  bucket        = "${var.name}-code-${local.account_id}-${var.region}"
  force_destroy = true
}

resource "aws_s3_bucket_versioning" "code" {
  bucket = aws_s3_bucket.code.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_public_access_block" "code" {
  bucket                  = aws_s3_bucket.code.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_object" "code" {
  for_each   = toset(concat(local.agents, ["tools"]))
  bucket     = aws_s3_bucket.code.id
  key        = "novabank-${each.key}.zip"
  source     = "${local.zip_dir}/novabank-${each.key}.zip"
  etag       = filemd5("${local.zip_dir}/novabank-${each.key}.zip")
  depends_on = [aws_s3_bucket_versioning.code]
}

# ---------- 2. Tools: one Lambda, exposed through AgentCore Gateway ----------
resource "aws_iam_role" "tools_lambda" {
  name = "${var.name}-tools-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy_attachment" "tools_lambda_logs" {
  role       = aws_iam_role.tools_lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "tools_lambda_vpc" {
  role       = aws_iam_role.tools_lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_lambda_function" "tools" {
  function_name     = "${var.name}-tools"
  role              = aws_iam_role.tools_lambda.arn
  runtime           = "python3.13"
  architectures     = ["arm64"]
  handler           = "lambda_handler.handler"
  s3_bucket         = aws_s3_object.code["tools"].bucket
  s3_key            = aws_s3_object.code["tools"].key
  s3_object_version = aws_s3_object.code["tools"].version_id
  timeout           = 15
  memory_size       = 256

  # The credit bureau, document service and fraud screening are WireMock on the web app instance (app.tf).
  # The Lambda sits in the same network and reaches it at the instance's private address.
  environment {
    variables = { NOVABANK_EXTERNAL_URL = "http://${aws_network_interface.app.private_ip}:8080" }
  }

  vpc_config {
    subnet_ids         = [aws_network_interface.app.subnet_id]
    security_group_ids = [aws_security_group.tools.id]
  }

  depends_on = [aws_iam_role_policy_attachment.tools_lambda_vpc]
}

resource "aws_iam_role" "gateway" {
  name = "${var.name}-gateway"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "gateway_invoke_tools" {
  name = "invoke-tools-lambda"
  role = aws_iam_role.gateway.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.tools.arn }]
  })
}

resource "aws_bedrockagentcore_gateway" "tools" {
  name            = "${var.name}-gateway"
  role_arn        = aws_iam_role.gateway.arn
  authorizer_type = "AWS_IAM"
  protocol_type   = "MCP"
}

resource "aws_bedrockagentcore_gateway_target" "tools" {
  name               = "${var.name}-tools"
  gateway_identifier = aws_bedrockagentcore_gateway.tools.gateway_id

  credential_provider_configuration {
    gateway_iam_role {}
  }

  target_configuration {
    mcp {
      lambda {
        lambda_arn = aws_lambda_function.tools.arn

        tool_schema {
          dynamic "inline_payload" {
            for_each = local.tools
            content {
              name        = inline_payload.value.name
              description = inline_payload.value.description

              input_schema {
                type = "object"
                dynamic "property" {
                  for_each = inline_payload.value.properties
                  content {
                    name        = property.value.name
                    type        = property.value.type
                    description = property.value.description == "" ? null : property.value.description
                    required    = property.value.required
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}

# ---------- 3. Memory: what the customer already told us ----------
resource "aws_bedrockagentcore_memory" "chat" {
  name                  = "${replace(var.name, "-", "_")}_chat"
  event_expiry_duration = 30
}

# ---------- 4. Guardrail: first and last line of defence on text ----------
resource "aws_bedrock_guardrail" "main" {
  name                      = "${var.name}-guardrail"
  blocked_input_messaging   = "Sorry, I can't process that message."
  blocked_outputs_messaging = "Sorry, I can't share that."

  content_policy_config {
    filters_config {
      type            = "PROMPT_ATTACK"
      input_strength  = "HIGH"
      output_strength = "NONE"
    }
  }

  sensitive_information_policy_config {
    pii_entities_config {
      type   = "US_SOCIAL_SECURITY_NUMBER"
      action = "ANONYMIZE"
    }
    pii_entities_config {
      type   = "CREDIT_DEBIT_CARD_NUMBER"
      action = "ANONYMIZE"
    }
  }
}

resource "aws_bedrock_guardrail_version" "main" {
  guardrail_arn = aws_bedrock_guardrail.main.guardrail_arn
}

# ---------- 5. Agents: seven Runtimes, seven artifacts, seven roles ----------
# Each agent has its own role. The permissions come from ops/iam/agent-<role>-policy.json,
# the same files the console guide uses, so there is one source of truth.
resource "aws_iam_role" "agent" {
  for_each = toset(local.agents)
  name     = "${var.name}-${each.key}-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "agent" {
  for_each = toset(local.agents)
  name     = "agent-permissions"
  role     = aws_iam_role.agent[each.key].id
  policy = replace(replace(replace(file("${path.module}/../ops/iam/agent-${each.key}-policy.json"),
    "<ACCOUNT_ID>", local.account_id), "<REGION>", var.region), "<CODE_BUCKET>", aws_s3_bucket.code.id)
}

# This stack signs in to the Gateway with IAM (authorizer_type AWS_IAM). The console guide uses a Cognito login instead,
# so its agent policies have no Gateway permission. Here each specialist gets it as a second small policy.
resource "aws_iam_role_policy" "agent_gateway" {
  for_each = toset(local.specialists)
  name     = "invoke-gateway"
  role     = aws_iam_role.agent[each.key].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "bedrock-agentcore:InvokeGateway", Resource = aws_bedrockagentcore_gateway.tools.gateway_arn }]
  })
}

locals {
  agent_env = {
    NOVABANK_LLM               = "bedrock"
    NOVABANK_TOOLS             = "gateway"
    NOVABANK_MODEL_ID          = var.model_id
    NOVABANK_GATEWAY_URL       = aws_bedrockagentcore_gateway.tools.gateway_url
    NOVABANK_GATEWAY_TARGET    = aws_bedrockagentcore_gateway_target.tools.name
    NOVABANK_MEMORY_ID         = aws_bedrockagentcore_memory.chat.id
    NOVABANK_GUARDRAIL_ID      = aws_bedrock_guardrail.main.guardrail_id
    NOVABANK_GUARDRAIL_VERSION = aws_bedrock_guardrail_version.main.version
  }
}

resource "aws_bedrockagentcore_agent_runtime" "specialist" {
  for_each           = toset(local.specialists)
  agent_runtime_name = "${replace(var.name, "-", "_")}_${each.key}"
  role_arn           = aws_iam_role.agent[each.key].arn

  agent_runtime_artifact {
    code_configuration {
      entry_point = ["main.py"]
      runtime     = "PYTHON_3_13"
      code {
        s3 {
          bucket     = aws_s3_object.code[each.key].bucket
          prefix     = aws_s3_object.code[each.key].key
          version_id = aws_s3_object.code[each.key].version_id
        }
      }
    }
  }

  network_configuration { network_mode = "PUBLIC" }

  environment_variables = local.agent_env

  depends_on = [aws_iam_role_policy.agent, aws_iam_role_policy.agent_gateway]
}

# The coordinator is created after the specialists because it needs their addresses.
resource "aws_bedrockagentcore_agent_runtime" "coordinator" {
  agent_runtime_name = "${replace(var.name, "-", "_")}_coordinator"
  role_arn           = aws_iam_role.agent["coordinator"].arn

  agent_runtime_artifact {
    code_configuration {
      entry_point = ["main.py"]
      runtime     = "PYTHON_3_13"
      code {
        s3 {
          bucket     = aws_s3_object.code["coordinator"].bucket
          prefix     = aws_s3_object.code["coordinator"].key
          version_id = aws_s3_object.code["coordinator"].version_id
        }
      }
    }
  }

  network_configuration { network_mode = "PUBLIC" }

  environment_variables = merge(local.agent_env, {
    NOVABANK_RUNTIME_ARNS = jsonencode({ for r, rt in aws_bedrockagentcore_agent_runtime.specialist : r => rt.agent_runtime_arn })
  })

  depends_on = [aws_iam_role_policy.agent, aws_iam_role_policy.agent_gateway]
}

# ---------- 6. Watching it and its cost (alarms are in notify.tf) ----------
resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = var.name
  dashboard_body = replace(file("${path.module}/../ops/dashboard.json"), "<ACCOUNT_ID>", local.account_id)
}

resource "aws_budgets_budget" "monthly" {
  count        = nonsensitive(var.alert_email) == "" ? 0 : 1
  name         = "${var.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}
