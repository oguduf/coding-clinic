"""Send bounded synthetic requests to localhost only."""
import argparse
import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=("normal", "errors", "slow"), default="normal")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--url", default="http://localhost:8000/orders")
    args = parser.parse_args()
    if not 1 <= args.count <= 1000: parser.error("count must be 1 to 1000")
    url = urllib.parse.urlsplit(args.url)
    try:
        host_ok = url.hostname == "localhost" or (url.hostname is not None and ipaddress.ip_address(url.hostname).is_loopback)
    except ValueError:
        host_ok = False
    if url.scheme != "http" or not host_ok or url.username or url.password: parser.error("URL must be a localhost HTTP URL")
    mode = {"normal": "normal", "errors": "failure", "slow": "slow"}[args.scenario]
    success = failure = 0
    opener = urllib.request.build_opener(NoRedirect())
    for i in range(args.count):
        data = json.dumps({"order_id": f"SYNTHETIC-{i}", "amount": 10, "simulate": mode}).encode()
        req = urllib.request.Request(args.url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with opener.open(req, timeout=5) as response:
                success += int(response.status == 200)
        except urllib.error.HTTPError:
            failure += 1
        except urllib.error.URLError as exc:
            parser.exit(1, f"Local request failed: {exc.reason}\n")
    print(f"completed: {success} successful, {failure} HTTP errors")


if __name__ == "__main__":
    main()
