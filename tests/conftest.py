import boto3
import pytest
from moto import mock_aws

from docpipe.store import DocumentStore


@pytest.fixture
def aws(monkeypatch):
    for k, v in {"AWS_DEFAULT_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "x",
                 "TABLE_NAME": "documents", "QUOTA_TABLE": "quota", "BUCKET": "docs",
                 "MODEL_ID": "model-x", "WEBHOOK_URL": "https://hook.test/in", "REVIEW_TOKEN": "secret",
                 "DAILY_LIMIT": "50"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        db = boto3.resource("dynamodb")
        # Keep in sync with infra/main.tf
        db.create_table(
            TableName="documents", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "doc_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"}
                                  for n in ("doc_id", "status", "created_at", "dedupe_key")],
            GlobalSecondaryIndexes=[
                {"IndexName": "by_status", "Projection": {"ProjectionType": "ALL"},
                 "KeySchema": [{"AttributeName": "status", "KeyType": "HASH"},
                               {"AttributeName": "created_at", "KeyType": "RANGE"}]},
                {"IndexName": "by_dedupe", "Projection": {"ProjectionType": "KEYS_ONLY"},
                 "KeySchema": [{"AttributeName": "dedupe_key", "KeyType": "HASH"}]},
            ],
        )
        db.create_table(
            TableName="quota", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "day", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "day", "AttributeType": "S"}],
        )
        boto3.client("s3").create_bucket(Bucket="docs")
        yield


@pytest.fixture
def store(aws):
    return DocumentStore(boto3.resource("dynamodb").Table("documents"))
