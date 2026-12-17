"""DynamoDB access for processed documents. Table layout lives in infra/main.tf."""

import uuid
from datetime import datetime, timezone

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

PENDING = "pending_review"


def dedupe_key(invoice: dict) -> str | None:
    tax, num = invoice.get("vendor_tax_id"), invoice.get("invoice_number")
    return f"{tax}#{num}" if tax and num else None


class DocumentStore:
    def __init__(self, table):
        self.table = table

    def put(self, doc_id: str, invoice: dict, issues: list[dict], status: str, usage: dict | None = None) -> None:
        # Every attribute goes through #names: several (status, usage) are DynamoDB reserved words.
        fields = {"invoice": invoice, "issues": issues, "status": status}
        if usage is not None:
            fields["usage"] = usage
        key = dedupe_key(invoice)
        if key:
            fields["dedupe_key"] = key
        sets = [f"#{k} = :{k}" for k in fields] + ["#created_at = if_not_exists(#created_at, :now)"]
        names = {f"#{k}": k for k in [*fields, "created_at"]}
        values = {f":{k}": v for k, v in fields.items()} | {":now": datetime.now(timezone.utc).isoformat()}
        update = "SET " + ", ".join(sets)
        if not key:
            update += " REMOVE #dedupe_key"
            names["#dedupe_key"] = "dedupe_key"
        self.table.update_item(Key={"doc_id": doc_id}, UpdateExpression=update,
                               ExpressionAttributeNames=names, ExpressionAttributeValues=values)

    def claim(self, doc_id: str, owner: str | None = None) -> bool:
        """First writer wins. The same owner (a Step Functions retry) may claim again; anyone else may not."""
        owner = owner or str(uuid.uuid4())  # no owner = never matches an earlier claim
        try:
            self.table.put_item(
                Item={"doc_id": doc_id, "status": "processing", "claimed_by": owner,
                      "created_at": datetime.now(timezone.utc).isoformat()},
                ConditionExpression="attribute_not_exists(doc_id) OR (claimed_by = :me AND #s = :proc)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":me": owner, ":proc": "processing"},
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def get(self, doc_id: str) -> dict | None:
        return self.table.get_item(Key={"doc_id": doc_id}).get("Item")

    def find_duplicate(self, key: str, exclude_doc_id: str) -> str | None:
        items = self.table.query(IndexName="by_dedupe", KeyConditionExpression=Key("dedupe_key").eq(key))["Items"]
        return next((i["doc_id"] for i in items if i["doc_id"] != exclude_doc_id), None)

    def list_pending(self, limit: int = 50) -> list[dict]:
        return self.table.query(IndexName="by_status", KeyConditionExpression=Key("status").eq(PENDING),
                                Limit=limit)["Items"]

    def set_status(self, doc_id: str, status: str, error: str | None = None) -> None:
        update, values = "SET #s = :st", {":st": status}
        if error is not None:
            update += ", #e = :e"
            values[":e"] = error
        names = {"#s": "status", **({"#e": "error"} if error is not None else {})}
        self.table.update_item(Key={"doc_id": doc_id}, UpdateExpression=update,
                               ExpressionAttributeNames=names, ExpressionAttributeValues=values)
