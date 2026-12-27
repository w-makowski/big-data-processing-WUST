"""Wspólne funkcje: konfiguracja z env (ConfigMap), ścieżki, atomowy zapis, parsowanie i klasyfikacja."""
import json
import os
import re
import signal
import socket
import sys
import time

# --- konfiguracja aplikacji (w klastrze pochodzi z ConfigMap przez envFrom) ---
DATA_DIR = os.environ.get("DATA_DIR", "/data")
POS_THRESHOLD = float(os.environ.get("POS_THRESHOLD", "0.05"))
NEG_THRESHOLD = float(os.environ.get("NEG_THRESHOLD", "-0.05"))
LOG_EVERY = int(os.environ.get("LOG_EVERY", "5000"))
APP_VERSION = os.environ.get("APP_VERSION", "dev")
MODEL = "vaderSentiment==3.3.2 (leksykon VADER, Hutto & Gilbert 2014)"

RUN_ID_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?$")
BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)


def log(msg):
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} [{socket.gethostname()}] {msg}", flush=True)


def handle_sigterm(what):
    """Python jako PID 1 w kontenerze ignoruje SIGTERM, jeśli nie ma handlera.
    Bez tego kubectl delete pod czekałby 30 s na SIGKILL."""
    def _handler(signum, frame):
        log(f"SIGTERM - przerywam ({what})")
        sys.exit(143)
    signal.signal(signal.SIGTERM, _handler)


def dataset_dir(dataset):
    return os.path.join(DATA_DIR, "datasets", dataset)


def partition_file(dataset, idx):
    return os.path.join(dataset_dir(dataset), f"part-{idx:05d}.jsonl")


def run_dir(run_id):
    return os.path.join(DATA_DIR, "runs", run_id)


def partial_file(run_id, idx):
    return os.path.join(run_dir(run_id), "partials", f"part-{idx:05d}.json")


def atomic_write_text(path, text):
    """Zapis do pliku tymczasowego + os.replace (atomowa zamiana w obrębie jednego systemu plików).
    Czytelnik widzi albo stary, albo kompletny nowy plik - nigdy połowę."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp-{socket.gethostname()}-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def atomic_write_json(path, obj):
    atomic_write_text(path, json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def parse_record(line):
    """Zwraca (rekord, None) albo (None, powód_błędu)."""
    line = line.strip()
    if not line:
        return None, "empty_line"
    try:
        r = json.loads(line)
    except json.JSONDecodeError:
        return None, "invalid_json"
    if not isinstance(r, dict):
        return None, "invalid_json"

    category = r.get("category")
    if not isinstance(category, str) or not category.strip():
        return None, "missing_category"

    text = r.get("text")
    if not isinstance(text, str):
        return None, "missing_text"
    title = r.get("title") if isinstance(r.get("title"), str) else ""
    full = f"{title.strip()}. {text.strip()}" if title.strip() else text.strip()
    full = BR_RE.sub(" ", full).strip()
    if not full:
        return None, "empty_text"

    rating = r.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, (int, float)) or not 1 <= rating <= 5:
        return None, "bad_rating"

    return {"category": category.strip(), "text": full, "rating": float(rating)}, None


def classify(analyzer, text):
    compound = analyzer.polarity_scores(text)["compound"]
    if compound >= POS_THRESHOLD:
        return "positive"
    if compound <= NEG_THRESHOLD:
        return "negative"
    return "neutral"
