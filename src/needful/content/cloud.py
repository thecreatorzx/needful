"""Client for the owner's own cloud server (the Cloudflare Worker). The token is read from the environment or the
laptop's .env file, sent only as a Bearer header, and never logged. Only https (or localhost for development) is allowed."""

import json
import re
import os
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

MAX_BYTES = 5_000_000
TIMEOUT = 20


class CloudError(Exception):
    """Carries a short code only (never the response body or the token). `reason` is the Worker's own fixed error text when it
    is short and plain ("record too large"), else empty."""

    reason = ""


def token(root: Path | None = None, name: str = "NEEDFUL_CLOUD_TOKEN") -> str:
    v = os.environ.get(name, "").strip()
    if v or root is None:
        return v
    try:
        for line in (root / ".env").read_text(encoding="utf-8").splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name:
                return val.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def valid_url(url: str) -> bool:
    p = urlsplit(url or "")
    return bool(p.hostname) and (
        p.scheme == "https" or (p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost"))
    )


class Cloud:
    def __init__(self, url: str, tok: str, opener=None):
        if not valid_url(url):
            raise CloudError("bad_url")
        if not tok:
            raise CloudError("no_token")
        self.base, self.tok = url.rstrip("/"), tok
        self.opener = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))

    def get(self, path: str) -> dict:
        return self.request("GET", path)

    def request(self, method: str, path: str, obj=None) -> dict:
        data = json.dumps(obj).encode("utf-8") if obj is not None else None
        headers = {
            "Authorization": f"Bearer {self.tok}",
            "Accept": "application/json",
            "User-Agent": "Needful/0.1 (owner laptop)",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener(req, TIMEOUT) as r:
                body = r.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            err = CloudError(f"http_{e.code}")
            try:
                why = str(json.loads(e.read(300)).get("error", ""))
                err.reason = why if re.fullmatch(r"[a-z0-9 ]{1,40}", why) else ""
            except Exception:
                pass
            raise err from None
        except Exception:
            raise CloudError("network") from None
        if len(body) > MAX_BYTES:
            raise CloudError("too_large")
        try:
            data = json.loads(body)
        except ValueError:
            raise CloudError("bad_json") from None
        if not isinstance(data, dict):
            raise CloudError("bad_json")
        return data
