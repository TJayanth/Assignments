"""Download the public documents listed in data/documents/sources.json and verify them."""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "data" / "documents" / "sources.json"
DEFAULT_OUT = ROOT / "generated" / "documents"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch(source, out_dir=DEFAULT_OUT):
    """Return the path of the verified PDF, downloading it if it is not already there."""
    path = Path(out_dir) / f"{source['id']}.pdf"
    if path.is_file() and sha256(path.read_bytes()) == source["sha256"]:
        return path
    request = urllib.request.Request(source["url"],
                                     headers={"User-Agent": "capstone-coursework/0.1"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    if sha256(data) != source["sha256"]:
        raise ValueError(f"{source['id']}: downloaded file differs from the recorded checksum")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def main():
    failed = False
    for source in json.loads(SOURCES.read_text(encoding="utf-8")):
        try:
            print(f"ok      {fetch(source)}")
        except (OSError, ValueError) as error:
            print(f"FAILED  {source['id']}: {error}\n        {source['url']}")
            failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
