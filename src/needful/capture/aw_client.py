"""Read-only client for the local ActivityWatch server (REST). stdlib only; localhost only."""
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone


class AWClient:
    def __init__(self, url: str, timeout: int = 20):
        host = urllib.parse.urlparse(url).hostname
        if host not in ("localhost", "127.0.0.1"):
            raise ValueError("activitywatch.url must be localhost (privacy rule)")
        self.url, self.timeout = url.rstrip("/"), timeout

    def _get(self, path: str, **params):
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        with urllib.request.urlopen(f"{self.url}/api/0/{path}{q}", timeout=self.timeout) as r:  # localhost
            return json.loads(r.read())

    def buckets(self) -> dict:
        return self._get("buckets/")

    def events(self, bucket_id: str, start: datetime, end: datetime) -> list[dict]:
        """start/end are local naive datetimes (a journal day); AW wants UTC."""
        u = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        return self._get(f"buckets/{urllib.parse.quote(bucket_id, safe='')}/events",
                         start=u(start), end=u(end), limit=-1)
