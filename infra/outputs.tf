output "upload_url" {
  value = aws_lambda_function_url.upload.function_url
}

output "review_url" {
  value = aws_lambda_function_url.review.function_url
}

output "bucket_name" {
  value = aws_s3_bucket.docs.id
}

output "review_token" {
  value     = random_password.review_token.result
  sensitive = true
}
