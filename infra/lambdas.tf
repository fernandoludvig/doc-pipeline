# Run scripts/build.sh first: it puts src/docpipe and the runtime dependencies in build/pkg.
data "archive_file" "code" {
  type        = "zip"
  source_dir  = "${path.module}/build/pkg"
  output_path = "${path.module}/build/docpipe.zip"
}

locals {
  table_arn = aws_dynamodb_table.documents.arn
  objects   = "${aws_s3_bucket.docs.arn}/uploads/*"
  log       = ["logs:CreateLogStream", "logs:PutLogEvents"]

  env = {
    TABLE_NAME   = aws_dynamodb_table.documents.name
    QUOTA_TABLE  = aws_dynamodb_table.quota.name
    BUCKET       = aws_s3_bucket.docs.id
    MODEL_ID     = var.bedrock_model_id
    REVIEW_TOKEN = random_password.review_token.result
    DAILY_LIMIT  = tostring(var.daily_upload_limit)
  }

  # Least privilege: each function gets only the calls it makes.
  functions = {
    extract = {
      handler = "docpipe.handlers.extract_handler", timeout = 90, memory = 512
      statements = [
        { Action = ["s3:GetObject"], Resource = [local.objects] },
        { Action = ["dynamodb:PutItem"], Resource = [local.table_arn] },
        { Action = ["bedrock:InvokeModel"], Resource = [
          "arn:aws:bedrock:*::foundation-model/anthropic.claude-*",
          "arn:aws:bedrock:*:${data.aws_caller_identity.me.account_id}:inference-profile/*",
        ] },
      ]
    }
    validate = {
      handler    = "docpipe.handlers.validate_handler", timeout = 10, memory = 256
      statements = [{ Action = ["dynamodb:Query"], Resource = ["${local.table_arn}/index/by_dedupe"] }]
    }
    store = {
      handler    = "docpipe.handlers.store_handler", timeout = 20, memory = 256
      statements = [{ Action = ["dynamodb:UpdateItem"], Resource = [local.table_arn] }]
    }
    enqueue = {
      handler    = "docpipe.handlers.review_enqueue_handler", timeout = 10, memory = 256
      statements = [{ Action = ["dynamodb:UpdateItem"], Resource = [local.table_arn] }]
    }
    review = {
      handler = "docpipe.review_api.handler", timeout = 20, memory = 256
      statements = [
        { Action = ["dynamodb:GetItem", "dynamodb:UpdateItem"], Resource = [local.table_arn] },
        { Action = ["dynamodb:Query"], Resource = ["${local.table_arn}/index/by_status"] },
        { Action = ["s3:GetObject"], Resource = [local.objects] },
      ]
    }
    upload = {
      handler = "docpipe.upload_api.handler", timeout = 10, memory = 256
      statements = [
        { Action = ["dynamodb:UpdateItem"], Resource = [aws_dynamodb_table.quota.arn] },
        { Action = ["dynamodb:GetItem"], Resource = [local.table_arn] },
        { Action = ["s3:PutObject"], Resource = [local.objects] },
      ]
    }
  }

  pipeline_functions = ["extract", "validate", "store", "enqueue"]
}

resource "aws_iam_role" "fn" {
  for_each = local.functions
  name     = "${var.project}-${each.key}"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "fn" {
  for_each = local.functions
  role     = aws_iam_role.fn[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [{ Effect = "Allow", Action = local.log, Resource = ["${aws_cloudwatch_log_group.fn[each.key].arn}:*"] }],
      [for s in each.value.statements : merge({ Effect = "Allow" }, s)],
    )
  })
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.functions
  name              = "/aws/lambda/${var.project}-${each.key}"
  retention_in_days = 14
}

resource "aws_lambda_function" "fn" {
  for_each         = local.functions
  function_name    = "${var.project}-${each.key}"
  role             = aws_iam_role.fn[each.key].arn
  runtime          = "python3.12"
  handler          = each.value.handler
  filename         = data.archive_file.code.output_path
  source_code_hash = data.archive_file.code.output_base64sha256
  timeout          = each.value.timeout
  memory_size      = each.value.memory

  environment {
    variables = merge(local.env, {
      WEBHOOK_URL = coalesce(var.webhook_url, aws_lambda_function_url.receiver.function_url)
    })
  }

  depends_on = [aws_cloudwatch_log_group.fn]
}

resource "aws_lambda_function_url" "upload" {
  function_name      = aws_lambda_function.fn["upload"].function_name
  authorization_type = "NONE"
}

resource "aws_lambda_function_url" "review" {
  function_name      = aws_lambda_function.fn["review"].function_name
  authorization_type = "NONE"
}

resource "aws_lambda_permission" "public_url" {
  for_each               = toset(["upload", "review"])
  statement_id           = "public-function-url"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.fn[each.key].function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

# Demo webhook destination. Separate from the for_each above: the other functions need its URL.
resource "aws_iam_role" "receiver" {
  name = "${var.project}-receiver"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }]
  })
}

resource "aws_cloudwatch_log_group" "receiver" {
  name              = "/aws/lambda/${var.project}-receiver"
  retention_in_days = 14
}

resource "aws_iam_role_policy" "receiver" {
  role = aws_iam_role.receiver.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = local.log, Resource = ["${aws_cloudwatch_log_group.receiver.arn}:*"] }]
  })
}

resource "aws_lambda_function" "receiver" {
  function_name    = "${var.project}-receiver"
  role             = aws_iam_role.receiver.arn
  runtime          = "python3.12"
  handler          = "docpipe.receiver.handler"
  filename         = data.archive_file.code.output_path
  source_code_hash = data.archive_file.code.output_base64sha256
  timeout          = 5
  memory_size      = 128
  depends_on       = [aws_cloudwatch_log_group.receiver]
}

resource "aws_lambda_function_url" "receiver" {
  function_name      = aws_lambda_function.receiver.function_name
  authorization_type = "NONE"
}

resource "aws_lambda_permission" "receiver_url" {
  statement_id           = "public-function-url"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.receiver.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

# Since Oct 2025 a public function URL also needs lambda:InvokeFunction, scoped to calls through the URL.
resource "aws_lambda_permission" "public_invoke" {
  for_each                 = toset(["upload", "review"])
  statement_id             = "public-function-url-invoke"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.fn[each.key].function_name
  principal                = "*"
  invoked_via_function_url = true
}

resource "aws_lambda_permission" "receiver_invoke" {
  statement_id             = "public-function-url-invoke"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.receiver.function_name
  principal                = "*"
  invoked_via_function_url = true
}
