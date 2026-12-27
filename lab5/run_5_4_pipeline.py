from celery import chain

from tasks import fetch_random_wiki_word, generate_random_number, save_word_to_poem

PIPELINE_RUNS = 25

if __name__ == "__main__":
    pipelines = []
    for _ in range(PIPELINE_RUNS):
        pipeline = chain(
            generate_random_number.s(),
            fetch_random_wiki_word.s(),
            save_word_to_poem.s(),
        )
        pipelines.append(pipeline.delay())

    results = [p.get(timeout=60) for p in pipelines]
    print(f"Potok wykonany {PIPELINE_RUNS} razy, zapisane słowa: {results}")
    print("Wynik końcowy zobacz w pliku data/poem.txt")
