"""Etap 1 (map): jeden pod Indexed Job przetwarza jedną partycję.

Indeks partycji = JOB_COMPLETION_INDEX (Kubernetes wstrzykuje go automatycznie w Indexed Job).
Wynik częściowy zapisywany atomowo pod kluczem (RUN_ID, indeks) -> ponowienie nadpisuje
ten sam plik tym samym wynikiem, więc nie ma podwójnego zliczania.
"""
import json
import os
import sys
import time
import socket
from collections import Counter

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from common import (MODEL, LOG_EVERY, atomic_write_json, classify, dataset_dir, handle_sigterm, log,
                    parse_record, partial_file, partition_file)

STAT_KEYS = ("valid", "positive", "negative", "neutral", "rating_positive", "agree")


def main():
    handle_sigterm("wynik częściowy NIE został zapisany, kontroler Job uruchomi partycję ponownie")
    idx = int(os.environ["JOB_COMPLETION_INDEX"])
    run_id = os.environ["RUN_ID"]
    dataset = os.environ["DATASET"]
    partitions = int(os.environ["PARTITIONS"])
    sleep_s = float(os.environ.get("WORKER_SLEEP_SECONDS", "0"))

    with open(os.path.join(dataset_dir(dataset), "manifest.json")) as f:
        manifest = json.load(f)
    if manifest["partitions"] != partitions:
        log(f"BŁĄD: zbiór ma {manifest['partitions']} partycji, Job ma completions={partitions}")
        sys.exit(1)

    started = time.time()
    log(f"start run={run_id} partycja={idx}/{partitions} zbiór={dataset}")
    if sleep_s > 0:
        log(f"sztuczne opóźnienie {sleep_s}s (tylko do demonstracji awarii)")
        time.sleep(sleep_s)

    analyzer = SentimentIntensityAnalyzer()
    cats = {}
    invalid = Counter()
    read = 0
    with open(partition_file(dataset, idx), encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            read += 1
            rec, reason = parse_record(line)
            if reason:
                invalid[reason] += 1
                if invalid[reason] <= 3:
                    log(f"błędny rekord ({reason}): {line.strip()[:80]!r}")
                continue
            label = classify(analyzer, rec["text"])
            s = cats.setdefault(rec["category"], dict.fromkeys(STAT_KEYS, 0))
            s["valid"] += 1
            s[label] += 1
            rating_pos = rec["rating"] >= 4
            s["rating_positive"] += rating_pos
            s["agree"] += (label == "positive") == rating_pos
            if read % LOG_EVERY == 0:
                log(f"przetworzono {read} rekordów")

    finished = time.time()
    partial = {
        "run_id": run_id,
        "dataset": dataset,
        "partition": idx,
        "pod": socket.gethostname(),
        "model": MODEL,
        "records_read": read,
        "started_at": started,
        "finished_at": finished,
        "counts": {
            "categories": cats,
            "invalid": {"total": sum(invalid.values()), "by_reason": dict(invalid)},
        },
    }
    out = partial_file(run_id, idx)
    if os.path.exists(out):
        log(f"wynik częściowy {out} już istnieje - nadpisuję (zapis idempotentny)")
    atomic_write_json(out, partial)
    log(f"koniec partycji {idx}: {read} rekordów, {sum(invalid.values())} błędnych, {finished - started:.1f}s -> {out}")


if __name__ == "__main__":
    main()
