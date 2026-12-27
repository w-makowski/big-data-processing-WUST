# terminal 1 - obsługuje task 5.1 (kolejka domyślna)
worker1:
	uv run celery -A celery_app worker -Q celery -c 2 -n default@%h --loglevel=INFO

# terminal 2 - obsługuje task 5.2, 3 instancje (zadanie 5.4)
worker2:
	uv run celery -A celery_app worker -Q scrape -c 3 -n scraper@%h --loglevel=INFO

# terminal 3 - obsługuje task 5.3, DOKŁADNIE 1 instancja (synchronizacja zapisu!)
worker3:
	uv run celery -A celery_app worker -Q writer -c 1 -n writer@%h --loglevel=INFO

# zadanie 5.1 - 100 losowych liczb
task1:
	uv run python run_5_1.py

# szybki test samego scrapera (5.2)
task2:
	uv run python run_5_2_test.py

# szybki test samego zapisu (5.3)
task3:
	uv run python run_5_3_test.py

# zadanie 5.4 - pełny potok 5.1->5.2->5.3
task4:
	uv run python run_5_4_pipeline.py

flower:
	uv run celery -A celery_app flower --port=5555
