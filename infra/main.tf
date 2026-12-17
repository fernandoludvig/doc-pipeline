terraform {
  required_version = ">= 1.6"
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 6.0" }
    archive = { source = "hashicorp/archive", version = "~> 2.4" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # State bucket is created by hand once; see README ("Deploy").
  # terraform init -backend-config="bucket=<state bucket>" -backend-config="region=us-east-1"
  backend "s3" {
    key = "doc-pipeline/terraform.tfstate"
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = var.project }
  }
}

data "aws_caller_identity" "me" {}

resource "random_id" "suffix" {
  byte_length = 4
}

# ---------- Storage ----------

resource "aws_s3_bucket" "docs" {
  bucket        = "${var.project}-${random_id.suffix.hex}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "docs" {
  bucket                  = aws_s3_bucket.docs.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "docs" {
  bucket = aws_s3_bucket.docs.id
  rule {
    id     = "expire-7-days"
    status = "Enabled"
    filter {}
    expiration {
      days = 7
    }
  }
}

resource "aws_s3_bucket_cors_configuration" "docs" {
  bucket = aws_s3_bucket.docs.id
  cors_rule {
    allowed_methods = ["POST"]
    allowed_origins = [trimsuffix(aws_lambda_function_url.upload.function_url, "/")]
    allowed_headers = ["*"]
    max_age_seconds = 300
  }
  cors_rule {
    allowed_methods = ["GET"]
    allowed_origins = [trimsuffix(aws_lambda_function_url.review.function_url, "/")]
    max_age_seconds = 300
  }
}

resource "aws_s3_bucket_notification" "docs" {
  bucket      = aws_s3_bucket.docs.id
  eventbridge = true
}

# Keep in sync with tests/conftest.py
resource "aws_dynamodb_table" "documents" {
  name         = "${var.project}-documents"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "doc_id"

  attribute {
    name = "doc_id"
    type = "S"
  }
  attribute {
    name = "status"
    type = "S"
  }
  attribute {
    name = "created_at"
    type = "S"
  }
  attribute {
    name = "dedupe_key"
    type = "S"
  }

  global_secondary_index {
    name            = "by_status"
    projection_type = "ALL"
    key_schema {
      attribute_name = "status"
      key_type       = "HASH"
    }
    key_schema {
      attribute_name = "created_at"
      key_type       = "RANGE"
    }
  }
  global_secondary_index {
    name            = "by_dedupe"
    projection_type = "KEYS_ONLY"
    key_schema {
      attribute_name = "dedupe_key"
      key_type       = "HASH"
    }
  }
}

resource "aws_dynamodb_table" "quota" {
  name         = "${var.project}-quota"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "day"

  attribute {
    name = "day"
    type = "S"
  }
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
}

resource "random_password" "review_token" {
  length  = 32
  special = false
}

# ---------- Orchestration ----------

resource "aws_iam_role" "sfn" {
  name = "${var.project}-sfn"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "states.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "sfn" {
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = [for k in local.pipeline_functions : aws_lambda_function.fn[k].arn]
    }]
  })
}

resource "aws_sfn_state_machine" "pipeline" {
  name     = "${var.project}-pipeline"
  role_arn = aws_iam_role.sfn.arn
  definition = templatefile("${path.module}/statemachine.asl.json", {
    extract  = aws_lambda_function.fn["extract"].arn
    validate = aws_lambda_function.fn["validate"].arn
    store    = aws_lambda_function.fn["store"].arn
    enqueue  = aws_lambda_function.fn["enqueue"].arn
  })
}

resource "aws_cloudwatch_event_rule" "uploaded" {
  name = "${var.project}-uploaded"
  event_pattern = jsonencode({
    source        = ["aws.s3"]
    "detail-type" = ["Object Created"]
    detail = {
      bucket = { name = [aws_s3_bucket.docs.id] }
      object = { key = [{ prefix = "uploads/" }] }
    }
  })
}

resource "aws_iam_role" "events" {
  name = "${var.project}-events"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "events.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "events" {
  role = aws_iam_role.events.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "states:StartExecution", Resource = aws_sfn_state_machine.pipeline.arn }]
  })
}

resource "aws_cloudwatch_event_target" "pipeline" {
  rule     = aws_cloudwatch_event_rule.uploaded.name
  arn      = aws_sfn_state_machine.pipeline.arn
  role_arn = aws_iam_role.events.arn
  input_transformer {
    input_paths    = { bucket = "$.detail.bucket.name", key = "$.detail.object.key" }
    input_template = "{\"bucket\": <bucket>, \"key\": <key>}"
  }
}

# ---------- Cost ceiling ----------

resource "aws_budgets_budget" "monthly" {
  name         = "${var.project}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = [50, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.budget_email]
    }
  }
}
