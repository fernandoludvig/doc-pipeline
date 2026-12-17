import json
import urllib.request


def send_webhook(url: str, payload: dict, timeout: float = 5) -> None:
    """POST JSON. Raises on network error or HTTP status >= 400 (urlopen raises HTTPError)."""
    req = urllib.request.Request(url, data=json.dumps(payload, default=str).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout):
        pass
