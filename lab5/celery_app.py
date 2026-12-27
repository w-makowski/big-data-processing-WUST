from celery import Celery

BROKER_URL = "pyamqp://guest:guest@localhost:5672//"

app = Celery(
    "lab5",
    broker=BROKER_URL,
    backend="rpc://",
    include=["tasks"],
)

app.conf.update(
    task_routes={
        "tasks.fetch_random_wiki_word": {"queue": "scrape"},
        "tasks.save_word_to_poem": {"queue": "writer"},
    },
    broker_connection_retry_on_startup=True,
)
