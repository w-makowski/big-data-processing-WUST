import random
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from celery_app import app

RANDOM_WIKI_URL = "https://pl.wikipedia.org/wiki/Special:Random"
POEM_FILE = Path(__file__).resolve().parent / "data" / "poem.txt"
WORDS_PER_LINE = 5
MIN_ARTICLE_WORDS = 20
MAX_FETCH_ATTEMPTS = 5
REQUEST_HEADERS = {"User-Agent": "SZT-lab5-celery-scraper/1.0 (academic task)"}


@app.task(name="tasks.generate_random_number")
def generate_random_number():
    return random.randint(0, 200)


def _fetch_article_words():
    response = requests.get(RANDOM_WIKI_URL, headers=REQUEST_HEADERS, timeout=10)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    content = soup.select_one("#mw-content-text .mw-parser-output")
    paragraphs = content.find_all("p") if content else []
    text = " ".join(p.get_text(" ", strip=True) for p in paragraphs)
    return text.split()


@app.task(name="tasks.fetch_random_wiki_word", bind=True)
def fetch_random_wiki_word(self, n):
    last_error = None
    for _ in range(MAX_FETCH_ATTEMPTS):
        try:
            words = _fetch_article_words()
        except requests.RequestException as exc:
            last_error = exc
            continue
        if len(words) >= MIN_ARTICLE_WORDS and len(words) > n:
            return words[n]
    raise RuntimeError(
        f"Nie udało się pobrać artykułu z co najmniej {max(n + 1, MIN_ARTICLE_WORDS)} "
        f"słowami po {MAX_FETCH_ATTEMPTS} próbach (ostatni błąd: {last_error})"
    )


@app.task(name="tasks.save_word_to_poem")
def save_word_to_poem(word):
    POEM_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines = POEM_FILE.read_text(encoding="utf-8").splitlines() if POEM_FILE.exists() else []
    if lines and len(lines[-1].split()) < WORDS_PER_LINE:
        lines[-1] = f"{lines[-1]} {word}"
    else:
        lines.append(word)
    POEM_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return word
