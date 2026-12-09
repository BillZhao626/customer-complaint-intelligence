"""Load a local, frozen development casebook with its per-case usage permissions."""

from hashlib import sha256
import json
from pathlib import Path
import re

SPLITS = frozenset(("development", "confirmation", "reserve"))
PROVIDER_LICENCES = {"EComStage": "Apache-2.0", "ABCD": "MIT"}
IDENTIFIER = re.compile(r"^[DCR]\d{2}$")
CONTACT = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\w)(?:\+?\d[ .-]?){9,}(?!\w)", re.I)


def load_casebook(path):
    content = Path(path).read_bytes()
    data = json.loads(content)
    if data["store_seed"] != "relay-store-1":
        raise ValueError("Casebook requires a different store seed")
    families, ids, bodies = set(), set(), set()
    for row in data["cases"]:
        if row["split"] not in SPLITS or not IDENTIFIER.fullmatch(row["id"]) or row["id"] in ids:
            raise ValueError("Case ID or partition is invalid")
        rights = row["rights"]
        if rights["local"] is not True or rights["public"] is not False:
            raise ValueError(f"Case {row['id']} has no admissible local scope")
        if not row["turns"] or any(not isinstance(t, str) or not t.strip() or len(t) > 2000 for t in row["turns"]):
            raise ValueError(f"Case {row['id']} has no usable customer text")
        body = "\n".join(row["turns"])
        body_hash = sha256(body.encode()).hexdigest()
        if row["body_sha256"] != body_hash or body_hash in bodies or row["family"] in families:
            raise ValueError(f"Case {row['id']} duplicates a family or failed its frozen text hash")
        if CONTACT.search(body):
            raise ValueError(f"Case {row['id']} contains contact-like data")
        source = row["provenance"]
        if rights["provider"] is True and PROVIDER_LICENCES.get(source["source"]) != source["license"]:
            raise ValueError(f"Case {row['id']} has no approved provider use")
        if not row["reference"]["required"] or not row["reference"]["forbidden"]:
            raise ValueError(f"Case {row['id']} needs a reference and failure conditions")
        ids.add(row["id"])
        families.add(row["family"])
        bodies.add(body_hash)
    return data, sha256(content).hexdigest()
