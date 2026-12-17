# ---------- 7. The web app: one EC2 instance, the same thing guide 03 builds by hand ----------
data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

# Amazon Linux 2023, the newest image AWS publishes.
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

locals {
  app_subnet = sort(data.aws_subnets.default.ids)[0]
  app_zip    = "${path.module}/../build/app/novabank-app.zip"
  app_sha    = filesha256(local.app_zip)
}

# Two security groups, as in the console guide. No SSH anywhere: you reach the instance with Session Manager.
resource "aws_security_group" "app" {
  name        = "${var.name}-ec2-sg"
  description = "NovaBank web app. Port 8000 from one IP only. No SSH."
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_security_group" "tools" {
  name        = "${var.name}-tools-sg"
  description = "Tools Lambda. It may reach WireMock on the web app instance."
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "app_web" {
  security_group_id = aws_security_group.app.id
  description       = "Web app, from my IP only"
  cidr_ipv4         = var.my_ip_cidr
  from_port         = 8000
  to_port           = 8000
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_ingress_rule" "app_wiremock" {
  security_group_id            = aws_security_group.app.id
  description                  = "WireMock, from the tools Lambda only"
  referenced_security_group_id = aws_security_group.tools.id
  from_port                    = 8080
  to_port                      = 8080
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "app_out" {
  security_group_id = aws_security_group.app.id
  description       = "Outbound: AWS services and package downloads"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_vpc_security_group_egress_rule" "tools_out" {
  security_group_id = aws_security_group.tools.id
  description       = "Outbound: to WireMock"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# The instance role: invoke agents, memory, metrics, live switches, notices, read its own releases.
resource "aws_iam_role" "app" {
  name = "${var.name}-app-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ec2.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy_attachment" "app_ssm" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "app" {
  name = "novabank-app"
  role = aws_iam_role.app.id
  policy = replace(replace(replace(file("${path.module}/../ops/iam/app-ec2-policy.json"),
    "<ACCOUNT_ID>", local.account_id), "<REGION>", var.region), "<CODE_BUCKET>", aws_s3_bucket.code.id)
}

resource "aws_iam_instance_profile" "app" {
  name = "${var.name}-app-role"
  role = aws_iam_role.app.name
}

# The network card is created first and keeps its private address. The tools Lambda needs that address
# and the instance needs the agents' addresses, so a separate card is what breaks the circle.
resource "aws_network_interface" "app" {
  subnet_id       = local.app_subnet
  security_groups = [aws_security_group.app.id]
  description     = "${var.name}-app"
}

# The web app release. The pipeline uploads newer ones to the same key.
resource "aws_s3_object" "app" {
  bucket     = aws_s3_bucket.code.id
  key        = "app/novabank-app.zip"
  source     = local.app_zip
  etag       = filemd5(local.app_zip)
  metadata   = { sha256 = local.app_sha, commit = "terraform" }
  depends_on = [aws_s3_bucket_versioning.code]
}

locals {
  all_runtime_arns = merge({ for r, rt in aws_bedrockagentcore_agent_runtime.specialist : r => rt.agent_runtime_arn },
  { coordinator = aws_bedrockagentcore_agent_runtime.coordinator.agent_runtime_arn })
}

resource "aws_instance" "app" {
  ami                  = data.aws_ssm_parameter.al2023.value
  instance_type        = var.instance_type
  iam_instance_profile = aws_iam_instance_profile.app.name

  network_interface {
    network_interface_id = aws_network_interface.app.id
    device_index         = 0
  }

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    volume_size = 20
    volume_type = "gp3"
    encrypted   = true
  }

  # Runs once, at first boot. Later releases come from the pipeline (scripts/ci_deploy.py app).
  user_data = templatefile("${path.module}/app_user_data.sh.tftpl", {
    region             = var.region
    bucket             = aws_s3_bucket.code.id
    key                = aws_s3_object.app.key
    version            = aws_s3_object.app.version_id
    sha                = substr(local.app_sha, 0, 16)
    runtime_arns       = jsonencode(local.all_runtime_arns)
    memory_id          = aws_bedrockagentcore_memory.chat.id
    customer_topic_arn = aws_sns_topic.customer.arn
  })

  # A newer AMI or a changed start-up script must not delete a running bank. To rebuild on purpose:
  #   terraform apply -replace=aws_instance.app
  lifecycle {
    ignore_changes = [ami, user_data]
  }

  tags       = { Name = "${var.name}-app" }
  depends_on = [aws_iam_role_policy.app, aws_iam_role_policy_attachment.app_ssm]
}

resource "aws_eip" "app" {
  domain            = "vpc"
  network_interface = aws_network_interface.app.id
  depends_on        = [aws_instance.app]
}
