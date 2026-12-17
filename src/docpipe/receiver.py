"""Demo webhook destination: logs what a real CRM/ERP would receive."""

import json

from docpipe.web import BadRequest, json_body, reply


def handler(event, context):
    try:
        payload = json_body(event)
    except BadRequest as e:
        return reply(400, {"error": str(e)})
    print(json.dumps({"received": payload}))
    return reply(200, {"ok": True})
