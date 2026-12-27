"""Etap 2 (reduce): scalanie wyników częściowych jednego przebiegu.

Sumujemy liczności (nie uśredniamy odsetków z partycji!) i dopiero na końcu liczymy
odsetek = suma pozytywnych / suma poprawnych rekordów w kategorii.
"""
import hashlib
import json
import os
import sys
import time

from common import DATA_DIR, MODEL, atomic_write_json, handle_sigterm, log, partial_file, run_dir
from worker import STAT_KEYS


def max_concurrency(intervals):
    """Ile partycji liczyło się jednocześnie (na podstawie czasów start/koniec z wyników częściowych)."""
    events = sorted([(s, 1) for s, _ in intervals] + [(e, -1) for _, e in intervals])
    cur = best = 0
    for _, d in events:
        cur += d
        best = max(best, cur)
    return best


def main():
    handle_sigterm("merge")
    run_id = os.environ["RUN_ID"]
    dataset = os.environ["DATASET"]
    partitions = int(os.environ["PARTITIONS"])
    expected_file = os.environ.get("EXPECTED_FILE", "")

    paths = [partial_file(run_id, i) for i in range(partitions)]
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        log(f"BŁĄD: brak {len(missing)} wyników częściowych: {missing}")
        sys.exit(1)

    cats, invalid_by_reason, workers = {}, {}, []
    records_read = 0
    for i, p in enumerate(paths):
        with open(p) as f:
            part = json.load(f)
        if part["run_id"] != run_id or part["partition"] != i:
            log(f"BŁĄD: niezgodny plik {p}")
            sys.exit(1)
        records_read += part["records_read"]
        for cat, s in part["counts"]["categories"].items():
            acc = cats.setdefault(cat, dict.fromkeys(STAT_KEYS, 0))
            for k in STAT_KEYS:
                acc[k] += s[k]
        for reason, n in part["counts"]["invalid"]["by_reason"].items():
            invalid_by_reason[reason] = invalid_by_reason.get(reason, 0) + n
        workers.append({
            "partition": i,
            "pod": part["pod"],
            "records": part["records_read"],
            "seconds": round(part["finished_at"] - part["started_at"], 2),
            "started_at": part["started_at"],
            "finished_at": part["finished_at"],
        })

    counts = {
        "categories": {c: cats[c] for c in sorted(cats)},
        "invalid": {"total": sum(invalid_by_reason.values()),
                    "by_reason": {r: invalid_by_reason[r] for r in sorted(invalid_by_reason)}},
    }
    sha = hashlib.sha256(json.dumps(counts, sort_keys=True).encode()).hexdigest()

    summary = {}
    for c, s in counts["categories"].items():
        v = s["valid"]
        summary[c] = {
            "reviews": v,
            "positive_share": round(s["positive"] / v, 4),
            "negative_share": round(s["negative"] / v, 4),
            "neutral_share": round(s["neutral"] / v, 4),
            "rating_positive_share": round(s["rating_positive"] / v, 4),
            "agreement_with_rating": round(s["agree"] / v, 4),
        }
    total_valid = sum(s["valid"] for s in cats.values())
    total_pos = sum(s["positive"] for s in cats.values())
    intervals = [(w["started_at"], w["finished_at"]) for w in workers]

    result = {
        "question": "Jaki odsetek recenzji model klasyfikuje jako pozytywne w każdej kategorii?",
        "run_id": run_id,
        "dataset": dataset,
        "partitions": partitions,
        "model": MODEL,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "records": {"read": records_read, "valid": total_valid, "invalid": counts["invalid"]["total"]},
        "overall_positive_share": round(total_pos / total_valid, 4) if total_valid else None,
        "summary": summary,
        "counts": counts,
        "result_sha256": sha,
        "max_concurrency": max_concurrency(intervals),
        "work_span_seconds": round(max(e for _, e in intervals) - min(s for s, _ in intervals), 2),
        "workers": [{k: w[k] for k in ("partition", "pod", "records", "seconds")} for w in workers],
    }

    atomic_write_json(os.path.join(run_dir(run_id), "result.json"), result)
    atomic_write_json(os.path.join(DATA_DIR, "latest.json"), result)

    log("wynik zapisany")
    print(json.dumps({"summary": summary, "invalid": counts["invalid"]}, indent=2, ensure_ascii=False))
    # linie KEY=VALUE czytane przez skrypty pomiarowe
    print(f"RESULT_SHA256={sha}")
    print(f"RECORDS_READ={records_read}")
    print(f"RECORDS_VALID={total_valid}")
    print(f"MAX_CONCURRENCY={result['max_concurrency']}")
    print(f"WORK_SPAN_SECONDS={result['work_span_seconds']}")
    sys.stdout.flush()

    if expected_file:
        with open(expected_file) as f:
            expected = json.load(f)["counts"]
        if expected == counts:
            log(f"CHECK OK - wynik zgodny z {expected_file}")
        else:
            log("CHECK FAILED - wynik różny od oczekiwanego")
            print("oczekiwano:", json.dumps(expected, sort_keys=True))
            print("otrzymano: ", json.dumps(counts, sort_keys=True))
            sys.exit(1)


if __name__ == "__main__":
    main()
