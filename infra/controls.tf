# ---------- 9. Live switches (guide 05). The web app reads them from Parameter Store ----------
# Terraform creates them with starting values and then leaves the values alone: an operator changes them live,
# and a later "terraform apply" must not undo an emergency switch.
locals {
  controls = {
    workflow_enabled  = "true"
    max_apps_per_hour = tostring(var.max_apps_per_hour)
    blocked_customers = "none"
    faults            = "none"
  }
}

resource "aws_ssm_parameter" "control" {
  for_each = local.controls
  name     = "/novabank/control/${each.key}"
  type     = "String"
  value    = each.value

  lifecycle {
    ignore_changes = [value]
  }
}
