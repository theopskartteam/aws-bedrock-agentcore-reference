# ---------- 8. Email: alarms for you, decision notices for customers (guides 04 step 12 and 05) ----------
resource "aws_sns_topic" "ops" {
  name = "${var.name}-ops"
}

resource "aws_sns_topic_subscription" "ops_email" {
  count     = nonsensitive(var.alert_email) == "" ? 0 : 1
  topic_arn = aws_sns_topic.ops.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_sns_topic" "customer" {
  name = "${var.name}-customer-notices"
}

resource "aws_sns_topic_subscription" "customer_email" {
  count     = nonsensitive(var.customer_notice_email) == "" ? 0 : 1
  topic_arn = aws_sns_topic.customer.arn
  protocol  = "email"
  endpoint  = var.customer_notice_email
}

# The five alarms from guide 05. The web app publishes the numbers (metrics.py runs inside it).
locals {
  alarms = {
    "workflow-errors" = {
      metric = "WorkflowErrors", statistic = "Sum", period = 60 * 5, operator = "GreaterThanOrEqualToThreshold"
      threshold = 2, evaluations = 1, datapoints = 1, missing = "notBreaching"
      description = "Two or more applications failed in 5 minutes. Open guide 06 (agent down) or 07 (tools down)."
    }
    "chat-errors" = {
      metric = "ChatErrors", statistic = "Sum", period = 60 * 5, operator = "GreaterThanOrEqualToThreshold"
      threshold = 2, evaluations = 1, datapoints = 1, missing = "notBreaching"
      description = "Two or more chat messages failed in 5 minutes. Open guide 08 (model access)."
    }
    "latency-high" = {
      metric = "ApplicationLatencyMs", statistic = "Average", period = 60 * 5, operator = "GreaterThanThreshold"
      threshold = var.latency_alarm_ms, evaluations = 1, datapoints = 1, missing = "notBreaching"
      description = "Applications are slow. Open guide 09."
    }
    "token-spike" = {
      metric = "TokensPerApplication", statistic = "Average", period = 60 * 5, operator = "GreaterThanThreshold"
      threshold = var.token_alarm, evaluations = 1, datapoints = 1, missing = "notBreaching"
      description = "Applications use many more tokens than normal, so they cost more. Open guide 09."
    }
    "heartbeat-missing" = {
      metric = "Heartbeat", statistic = "Sum", period = 60, operator = "LessThanThreshold"
      threshold = 1, evaluations = 3, datapoints = 3, missing = "breaching"
      description = "The web app stopped sending its heartbeat. The instance or the app is down."
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each            = local.alarms
  alarm_name          = "${var.name}-${each.key}"
  alarm_description   = each.value.description
  namespace           = "NovaBank"
  metric_name         = each.value.metric
  statistic           = each.value.statistic
  period              = each.value.period
  comparison_operator = each.value.operator
  threshold           = each.value.threshold
  evaluation_periods  = each.value.evaluations
  datapoints_to_alarm = each.value.datapoints
  treat_missing_data  = each.value.missing
  alarm_actions       = [aws_sns_topic.ops.arn]
}
