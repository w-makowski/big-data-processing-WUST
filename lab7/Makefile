FLINK_RUN = docker compose exec jobmanager /opt/flink/bin/flink run -m jobmanager:8081 -py

.PHONY: up down verify doubles strings count wordcount logs

up:  ## zadanie 7.1 + 7.4: zbuduj obraz i wystartuj klaster (UI: http://localhost:8081)
	docker compose up -d --build

down:  ## zatrzymaj i usuń kontenery (dane w ./data zostają)
	docker compose down

verify:  ## zadanie 7.1: sprawdź, jaki dokładnie Flink i PyFlink jest w obrazie
	docker buildx imagetools inspect flink:2.2.1-scala_2.12-java17 | head -4
	docker compose exec jobmanager /opt/flink/bin/flink --version
	docker compose exec jobmanager pip3 show apache-flink
	docker compose exec jobmanager java -version

doubles:  ## zadanie 7.2
	$(FLINK_RUN) /app/gen_doubles.py

strings:  ## zadanie 7.3a
	$(FLINK_RUN) /app/gen_strings.py

count:  ## zadanie 7.3b
	$(FLINK_RUN) /app/count_chars.py

wordcount:  ## zadanie 7.5
	bash run_wordcount.sh

logs:
	docker compose logs -f
