"""Read recorded loopback HTTP response metadata. This tool performs no network I/O."""
import argparse
import ipaddress
import json
from pathlib import Path
from urllib.parse import urlsplit


def _loopback(url):
    parsed = urlsplit(url)
    host = parsed.hostname
    if parsed.scheme not in {"http", "https"} or not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def inspect_har(path):
    with path.open("rb") as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("HAR exceeds 16 MiB")
    entries = json.loads(raw)["log"]["entries"]
    if not isinstance(entries, list):
        raise ValueError("Invalid HAR entries")
    findings = []
    observed = 0
    for index, entry in enumerate(entries):
        url = entry["request"]["url"]
        if not _loopback(url):
            continue
        response = entry["response"]
        headers = {h["name"].casefold(): h["value"] for h in response["headers"]}
        # Inspect each Set-Cookie separately. HAR may contain multiple headers
        # with this name, and their values can contain user credentials.
        if urlsplit(url).scheme == "https":
            for h in response["headers"]:
                if h["name"].casefold() == "set-cookie":
                    attributes = {part.strip().casefold() for part in h["value"].split(";")[1:]}
                    if "secure" not in attributes:
                        findings.append({"rule": "https-cookie-secure", "entry": index,
                                         "message": "Recorded HTTPS cookie lacks the Secure attribute."})
        observed += 1
        content_type = headers.get("content-type", response.get("content", {}).get("mimeType", ""))
        if "text/html" in content_type.casefold() and headers.get("x-content-type-options", "").casefold() != "nosniff":
            findings.append({"rule": "html-response-nosniff", "entry": index,
                             "message": "Recorded HTML response lacks X-Content-Type-Options: nosniff."})
    if not observed:
        raise ValueError("No loopback HTTP responses in HAR")
    return {"inspected_responses": observed, "findings": findings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    args = parser.parse_args()
    try:
        result = inspect_har(args.har)
    except (OSError, KeyError, TypeError, ValueError):
        print(json.dumps({"error": "Invalid or unavailable local HAR"}))
        return 2
    print(json.dumps(result))
    return 1 if result["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
