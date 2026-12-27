"""Etap 0: przygotowanie danych i podział na partycje na wspólnym magazynie (PVC).

SOURCE=sample  -> plik próbki z obrazu, bez tasowania (wynik znany z expected.json)
SOURCE=amazon  -> pierwsze PER_CATEGORY recenzji z każdej kategorii Amazon Reviews 2023,
                  deterministyczne tasowanie (SEED), podział na równe zakresy review_id.
Wynik: /data/datasets/<DATASET>/part-XXXXX.jsonl + manifest.json (zapisywany na końcu = znacznik ukończenia).
"""
import gzip
import json
import os
import random
import sys
import urllib.request

from common import atomic_write_json, atomic_write_text, dataset_dir, handle_sigterm, log, partition_file

AMAZON_URL = "https://mcauleylab.ucsd.edu/public_datasets/data/amazon_2023/raw/review_categories/{}.jsonl.gz"

DATASET = os.environ["DATASET"]
SOURCE = os.environ.get("SOURCE", "sample")
PARTITIONS = int(os.environ["PARTITIONS"])
SAMPLE_FILE = os.environ.get(
    "SAMPLE_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample", "reviews_sample.jsonl")
)
CATEGORIES = [c.strip() for c in os.environ.get("AMAZON_CATEGORIES", "").split(",") if c.strip()]
PER_CATEGORY = int(os.environ.get("PER_CATEGORY", "20000"))
SEED = int(os.environ.get("SEED", "42"))


def load_sample():
    with open(SAMPLE_FILE, encoding="utf-8") as f:
        return [line.rstrip("\n") for line in f if line.strip()]


def load_amazon():
    lines = []
    for cat in CATEGORIES:
        url = AMAZON_URL.format(cat)
        log(f"pobieram {PER_CATEGORY} pierwszych recenzji: {url}")
        with urllib.request.urlopen(url, timeout=120) as resp, gzip.open(resp, "rt", encoding="utf-8") as gz:
            for i, raw in enumerate(gz):
                if i >= PER_CATEGORY:
                    break
                try:
                    r = json.loads(raw)
                except json.JSONDecodeError:
                    lines.append(raw.strip())  # błędny rekord przechodzi dalej - worker go policzy jako invalid
                    continue
                lines.append(json.dumps({
                    "review_id": f"{cat}-{i:07d}",
                    "category": cat,
                    "rating": r.get("rating"),
                    "title": r.get("title", ""),
                    "text": r.get("text"),
                }, ensure_ascii=False))
    random.Random(SEED).shuffle(lines)
    return lines


def main():
    handle_sigterm("prepare")
    out_dir = dataset_dir(DATASET)
    manifest_path = os.path.join(out_dir, "manifest.json")
    if os.path.exists(manifest_path):
        with open(manifest_path) as f:
            m = json.load(f)
        if m["partitions"] != PARTITIONS:
            log(f"BŁĄD: zbiór {DATASET} istnieje z {m['partitions']} partycjami, a żądano {PARTITIONS}. Użyj innej nazwy.")
            sys.exit(1)
        log(f"zbiór {DATASET} już przygotowany ({m['records']} rekordów) - pomijam")
        return

    lines = load_sample() if SOURCE == "sample" else load_amazon()
    n = len(lines)
    if n < PARTITIONS:
        log(f"BŁĄD: za mało rekordów ({n}) na {PARTITIONS} partycji")
        sys.exit(1)

    sizes = []
    for p in range(PARTITIONS):
        start, end = p * n // PARTITIONS, (p + 1) * n // PARTITIONS
        atomic_write_text(partition_file(DATASET, p), "\n".join(lines[start:end]) + "\n")
        sizes.append(end - start)

    manifest = {
        "dataset": DATASET,
        "source": SOURCE,
        "categories": CATEGORIES if SOURCE == "amazon" else "z pliku próbki",
        "per_category": PER_CATEGORY if SOURCE == "amazon" else None,
        "seed": SEED if SOURCE == "amazon" else None,
        "records": n,
        "partitions": PARTITIONS,
        "partition_sizes": sizes,
        "bytes": sum(os.path.getsize(partition_file(DATASET, p)) for p in range(PARTITIONS)),
        "partition_key": "zakres numerów rekordów (review_id) po deterministycznym tasowaniu",
    }
    atomic_write_json(manifest_path, manifest)
    log(f"gotowe: {json.dumps(manifest, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
