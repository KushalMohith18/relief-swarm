"""Smoke test a running instance using only the standard library.

Usage: python scripts/smoke.py [BASE_URL]   (default http://localhost:8765)
Mutates the shared demo state with one dispatch; run /api/reset afterwards if that matters.
"""
import json
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8765").rstrip("/")
REQUIRED_HEADERS = ["content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy", "x-request-id"]
failures: list[str] = []


def call(path: str, body: dict | None = None, timeout: float = 60.0) -> tuple[int, dict, dict]:
    if not BASE.startswith(("http://", "https://")):
        raise SystemExit("BASE_URL must be http(s)")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (scheme checked above)
            return r.status, {k.lower(): v for k, v in r.headers.items()}, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw or b"{}")
        except ValueError:
            payload = {}
        return e.code, {k.lower(): v for k, v in e.headers.items()}, payload


def check(name: str, ok: bool, info: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}{('  ' + info) if info else ''}")
    if not ok:
        failures.append(name)


def main() -> int:
    status, headers, body = call("/api/health")
    check("health", status == 200 and body.get("ok") is True, f"status={status}")
    missing = [h for h in REQUIRED_HEADERS if h not in headers]
    check("security headers", not missing, f"missing={missing}" if missing else "")

    status, _, state = call("/api/state")
    check("state", status == 200 and "nodes" in state and "orders" in state, f"status={status}")

    status, _, body = call("/api/request", {"item": "water", "quantity": 50, "destination": "ALP"})
    check("dispatch", status == 200 and "unmet" in body, f"status={status} mode={body.get('mode')}")

    status, _, body = call("/api/request", {"item": "water", "quantity": -1, "destination": "NOPE"})
    check("validation error is 422 with detail", status == 422 and "detail" in body, f"status={status}")

    print(f"\n{'OK' if not failures else 'FAILED: ' + ', '.join(failures)} against {BASE}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
