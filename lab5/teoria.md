# Teoria i opis rozwiązania – Laboratorium 5

## 1. Podstawowe pojęcia (message passing / AMQP)

- **Wiadomość** – porcja danych (tu: liczba, słowo, numer taska) przesyłana między producentem a konsumentem, zwykle zserializowana do JSON.
- **Kolejka (queue)** – bufor FIFO wiadomości czekających na przetworzenie przez konsumenta.
- **Broker** – proces zarządzający kolejkami, routingiem i dostarczaniem wiadomości. W tym zadaniu: **RabbitMQ**, który mówi protokołem **AMQP** (Advanced/Asynchronous Message Queuing Protocol).
- **Producent / konsument** – w naszym przypadku skrypty `run_5_*.py` są producentami (wysyłają zadania), a procesy `celery worker` są konsumentami.
- **Exchange / routing key** (szczegół AMQP, ukryty przez Celery) – wiadomość trafia najpierw do *exchange*, który na podstawie routing key decyduje, do której kolejki ją skierować. Celery robi to automatycznie na podstawie nazwy kolejki (`task_routes`).

## 2. Dlaczego Celery, a nie "goły" pika

`pika` to niskopoziomowy klient AMQP – trzeba samemu serializować wiadomości, otwierać kanały, obsługiwać acki, retry itd. **Celery** jest warstwą abstrakcji:

- `@app.task` zamienia zwykłą funkcję Pythona w zadanie, które można wywołać asynchronicznie (`.delay()` / `.apply_async()`),
- worker sam zarządza poolem procesów/wątków, odbiera wiadomości, wykonuje funkcję i (opcjonalnie) odsyła wynik,
- `task_routes` pozwala kierować konkretne taski do konkretnych kolejek – bez tego wszystkie taski lądują w jednej kolejce domyślnej `celery`,
- **Canvas** (`chain`, `group`, `chord`) pozwala budować potoki zadań (użyte w zadaniu 5.4),
- broker jest wymienny (RabbitMQ, Redis, SQS...) – kod tasków się nie zmienia.

## 3. Architektura rozwiązania i dlaczego jest "minimalna"

```
            ┌────────────────────┐
  skrypty   │   RabbitMQ (Docker) │   Flower (lokalnie, port 5555)
  run_5_*.py│  broker + wyniki    │◄──────── podgląd ──────────────┐
      │     └────────┬───────────┘                                │
      ▼              │ AMQP                                       │
  .delay() ──────────┼──────────────► worker "default" (kolejka celery)   -> generate_random_number
                      │──────────────► worker "scraper" x3 (kolejka scrape) -> fetch_random_wiki_word
                      └──────────────► worker "writer" x1 (kolejka writer) -> save_word_to_poem
```

**Decyzja projektowa:** w kontenerze Docker działa **tylko RabbitMQ** (oficjalny obraz `rabbitmq:3-management`, bez budowania własnego image – i tak nic w nim nie modyfikujemy). Cała logika Celery (workery, skrypty, Flower) działa **lokalnie w venv zarządzanym przez `uv`**. Powody:

1. **Prostota** – nie trzeba budować, tagować i przebudowywać własnych obrazów Dockera przy każdej zmianie kodu taska; edycja pliku `.py` + restart workera wystarczy.
2. **Bezpieczeństwo/porządek na dysku** – jedyny element "systemowy" to jeden kontener, który w całości usuwa `docker compose down`. Nic nie instalujemy globalnie (RabbitMQ nie ląduje jako usługa systemowa), nic nie zapisujemy poza folderem `lab5/` (plik wynikowy to `lab5/data/poem.txt`).
3. Zgodność z treścią zadania 5.1, które wymaga **broker wiadomości** w Dockerze – RabbitMQ to jedyny komponent, który faktycznie musi być osobnym serwisem (nie jest biblioteką Pythona).

## 4. Opis zadań i uzasadnienie decyzji

### 4.1 Zadanie 5.1 – generator liczb losowych
`tasks.generate_random_number()` zwraca `random.randint(0, 200)` (przedział domknięty z obu stron, zgodnie z treścią `[0; 200]`).

`run_5_1.py` woła task 100 razy przez `.delay()` (wysyła 100 wiadomości do kolejki `celery`, nie czekając na wynik), a potem zbiera wyniki przez `.get()` na każdym `AsyncResult`. To właśnie jest asynchroniczność: wszystkie 100 zadań są już w kolejce i mogą być przetwarzane równolegle przez worker(y), zanim program zacznie odbierać wyniki.

Backend wyników to `rpc://` – wynik wraca przez tę samą infrastrukturę AMQP (tymczasowa kolejka odpowiedzi), więc **nie potrzebujemy dodatkowego serwisu** typu Redis tylko do przechowywania wyników.

### 4.2 Zadanie 5.2 – scraping losowego artykułu z Wikipedii
`fetch_random_wiki_word(n)`:
- robi `GET` na `https://pl.wikipedia.org/wiki/Special:Random` (serwer Wikipedii sam przekierowuje – `requests` domyślnie idzie za przekierowaniem),
- parsuje HTML `BeautifulSoup`, wybiera tylko treść artykułu (`#mw-content-text .mw-parser-output`), a z niej same paragrafy `<p>` – dzięki temu nie liczymy słów z menu, infoboksów, przypisów itp.,
- **indeksowanie od 0** (ustalona konwencja – `n=0` zwraca pierwsze słowo). To jest arbitralna decyzja projektowa, trzeba umieć ją uzasadnić: Python domyślnie indeksuje listy od 0, więc jest to naturalne dla implementacji (`words[n]`),
- **obsługa błędów**:
  - zbyt krótki artykuł (mniej niż `MIN_ARTICLE_WORDS=20` słów lub mniej słów niż `n+1`) → losujemy **inny** artykuł (do `MAX_FETCH_ATTEMPTS=5` razy),
  - błąd HTTP / sieciowy (`requests.RequestException`, w tym `raise_for_status()`) → łapiemy wyjątek i próbujemy ponownie,
  - jeśli po wszystkich próbach się nie uda → podnosimy `RuntimeError` z opisem, co Celery zgłosi jako zadanie zakończone błędem (widoczne też w Flower).

**Pułapka:** Wikimedia (serwery Wikipedii) odrzuca żądania z domyślnym `User-Agent` biblioteki `requests` (`python-requests/x.x`) kodem **403 Forbidden** – to element ich polityki ograniczania zautomatyzowanego ruchu bez identyfikacji. Rozwiązanie: wysyłamy własny, opisowy nagłówek `User-Agent` (`REQUEST_HEADERS` w `tasks.py`). To nie jest błąd w logice `n` czy w parsowaniu HTML – żądanie jest odrzucane zanim dojdzie do treści artykułu.

### 4.3 Zadanie 5.3 – zapis "poematu" i synchronizacja

To jest **najważniejszy punkt do zrozumienia na obronie**. Treść zadania wprost ostrzega, że `threading.Lock` nie synchronizuje osobnych procesów/kontenerów – bo blokada w pamięci jednego procesu jest niewidoczna dla innych procesów (każdy proces ma swoją przestrzeń pamięci).

**Wybrane rozwiązanie:** dedykowana kolejka `writer`, do której routowany jest tylko task `save_word_to_poem`, obsługiwana przez **jeden worker z concurrency=1** (jeden proces, jeden wątek wykonawczy). Worker Celery z prefork poolem o rozmiarze 1 wykonuje taski **ściśle sekwencyjnie** – odbiera wiadomość, wykonuje ją do końca, odbiera następną. Dzięki temu w danej chwili dokładnie jedno wywołanie `save_word_to_poem` dotyka pliku `data/poem.txt` – nie ma wyścigu (race condition), **bez żadnej blokady w kodzie**.

Alternatywy (warto znać na pytania prowadzącego, ale nie zaimplementowane – bo ta sytuacja jest prostsza):
- blokada międzyprocesowa na wspólnym wolumenie (np. `fcntl.flock` / biblioteka `portalocker`) – działa, ale wymaga dodatkowej zależności i jest bardziej podatna na błędy (np. gdy proces padnie z blokadą otwartą),
- rozproszona blokada przez Redis (`redis.lock.Lock`) – dobra przy wielu maszynach, ale to kolejny serwis do uruchomienia,
- zapis każdego słowa jako osobny wpis przez broker i agregacja na końcu – bardziej złożone niż potrzeba w tym zadaniu.

Logika zapisu: wczytujemy cały plik, sprawdzamy ostatnią linię – jeśli ma mniej niż 5 słów, dopisujemy do niej; inaczej zaczynamy nową linię. Plik jest nadpisywany w całości przy każdym wywołaniu – to jest bezpieczne właśnie dlatego, że wywołania są sekwencyjne (gwarantowane przez routing + concurrency=1), a nie dlatego, że operacja plikowa jest "atomowa".

### 4.4 Zadanie 5.4 – potok (Celery Canvas: `chain`)

`run_5_4_pipeline.py` buduje:

```python
chain(generate_random_number.s(), fetch_random_wiki_word.s(), save_word_to_poem.s())
```

`chain()` łączy taski tak, że **wynik poprzedniego jest pierwszym argumentem następnego**: wylosowana liczba `n` (5.1) trafia jako argument do `fetch_random_wiki_word(n)` (5.2), a zwrócone słowo trafia jako argument do `save_word_to_poem(word)` (5.3). To naturalnie łączy wszystkie trzy taski w jeden logiczny przepływ: *"wylosuj indeks → znajdź n-te słowo losowego artykułu → dopisz je do poematu"*.

`.s()` tworzy "podpis" (signature) taska – wywołanie z argumentami odłożone w czasie, potrzebne właśnie do budowania `chain`/`group`/`chord`.

**Skalowanie workera scrapującego do 3 instancji** realizujemy flagą `-c 3` (concurrency) przy starcie workera podłączonego do kolejki `scrape` – Celery uruchamia 3 procesy robocze (prefork pool), które równolegle odpytują Wikipedię. To nie wpływa na worker `writer` (musi zostać przy concurrency=1, patrz 4.3).

### 4.5 Zadanie 5.5 – Flower

Flower to webowy panel monitorujący Celery – podsłuchuje zdarzenia wysyłane przez workery do brokera (nie łączy się z workerami bezpośrednio) i pokazuje:
- listę aktywnych workerów i ich obciążenie,
- historię i stan tasków (PENDING/STARTED/SUCCESS/FAILURE/RETRY),
- długość kolejek,
- wykresy przepustowości.

Uruchamiany jest jako kolejny, zwykły proces Pythona (`celery ... flower`) – nie potrzebuje własnego kontenera.

## 5. Jak wszystko uruchomić

Zakładam, że używasz `uv` (env + `uv add` na podstawie `requirements.txt`) i że wszystkie komendy wykonujesz z katalogu `lab5/`.

### Krok 0 – przygotowanie środowiska (jednorazowo)
```bash
cd lab5
uv venv
uv add $(cat requirements.txt)   # albo po kolei: uv add celery requests beautifulsoup4 flower
```

### Krok 1 – start brokera (RabbitMQ w Dockerze)
```bash
docker compose up -d
```
Sprawdzenie, że działa: panel na [http://localhost:15672](http://localhost:15672) (login/pass: `guest`/`guest`).

### Krok 2 – start workerów (3 osobne terminale, każdy w katalogu `lab5/` z aktywnym venv / przez `uv run`)

```bash
# terminal 1 – obsługuje task 5.1 (kolejka domyślna)
uv run celery -A celery_app worker -Q celery -c 2 -n default@%h --loglevel=INFO

# terminal 2 – obsługuje task 5.2, 3 instancje (zadanie 5.4)
uv run celery -A celery_app worker -Q scrape -c 3 -n scraper@%h --loglevel=INFO

# terminal 3 – obsługuje task 5.3, DOKŁADNIE 1 instancja (synchronizacja zapisu!)
uv run celery -A celery_app worker -Q writer -c 1 -n writer@%h --loglevel=INFO
```

### Krok 3 – uruchomienie zadań (kolejny terminal)
```bash
uv run python run_5_1.py           # zadanie 5.1 – 100 losowych liczb
uv run python run_5_2_test.py      # szybki test samego scrapera (5.2)
uv run python run_5_3_test.py      # szybki test samego zapisu (5.3)
uv run python run_5_4_pipeline.py  # zadanie 5.4 – pełny potok 5.1->5.2->5.3
```
Wynik "poematu" znajdziesz w `lab5/data/poem.txt`.

### Krok 4 – Flower (monitoring, zadanie 5.5)
```bash
uv run celery -A celery_app flower --port=5555
```
Panel: [http://localhost:5555](http://localhost:5555).

### Krok 5 – posprzątanie po sobie
```bash
# zatrzymaj workery i flower: Ctrl+C w każdym terminalu
docker compose down     # usuwa kontener RabbitMQ (nic nie zostaje w systemie)
rm -rf data              # opcjonalnie: usuwa wygenerowany poemat
```
Nic z powyższego nie instaluje żadnych usług systemowych, nie modyfikuje plików poza katalogiem `lab5/` i jest w pełni odwracalne.

## 6. Pytania kontrolne (do przygotowania na obronę)

**Czym różni się broker od result backendu?**
Broker (RabbitMQ) przenosi *zadania do wykonania* od producenta do workera. Backend (`rpc://`) przechowuje/przekazuje *wyniki* z workera z powrotem do producenta. To mogą (ale nie muszą) być różne systemy.

**Co się stanie, jeśli worker padnie w trakcie wykonywania taska?**
Domyślnie Celery potwierdza (ack) odebranie wiadomości **zanim** zacznie ją wykonywać (`task_acks_late=False`), więc task padnięty w trakcie wykonania **nie zostanie automatycznie powtórzony** – to świadomy trade-off w tym rozwiązaniu (priorytetem było pokazanie synchronizacji, nie fault-tolerance). Dla większej odporności ustawiłoby się `acks_late=True` + `task_reject_on_worker_lost=True`.

**Dlaczego `threading.Lock` nie wystarczy do synchronizacji zapisu?**
Blokada żyje w pamięci jednego procesu. Każdy worker Celery (a tym bardziej każdy kontener) ma własną, odseparowaną przestrzeń pamięci – `Lock` utworzony w jednym procesie jest niewidoczny dla innych.

**Co robi `.delay()` a co `.get()`?**
`.delay(args)` wysyła wiadomość do brokera i natychmiast wraca z obiektem `AsyncResult` (nie czeka na wykonanie). `.get()` **blokuje** i czeka, aż wynik wróci przez backend.

**Co to jest Celery Canvas (`chain`, `group`, `chord`)?**
Prymitywy do komponowania tasków: `chain` – sekwencyjnie, wynik poprzedniego → argument następnego; `group` – równolegle, bez zależności między nimi; `chord` – `group` + task końcowy wywołany po zakończeniu wszystkich.

**Jak działa routing tasków do kolejek?**
`task_routes` w konfiguracji Celery mapuje nazwę taska na nazwę kolejki. Worker startowany z `-Q <nazwa>` nasłuchuje tylko na wskazanej kolejce (kolejkach).

**Co się zmienia, gdy zwiększamy `-c` (concurrency) workera?**
Worker uruchamia więcej procesów roboczych (prefork pool) odbierających z tej samej kolejki równolegle – więcej tasków może być wykonywanych jednocześnie. Zwiększenie `-c` dla kolejki `writer` **złamałoby** synchronizację zapisu z zadania 5.3.

**Dlaczego backend `rpc://`, a nie np. Redis?**
Bo nie potrzebujemy trwałości wyników ani dodatkowego serwisu – `rpc://` korzysta z już uruchomionego RabbitMQ (tymczasowe kolejki odpowiedzi per-klient). Redis byłby uzasadniony, gdyby potrzebna była trwałość wyników po restarcie albo współdzielenie wyników między wieloma niezależnymi konsumentami.

**Jak Flower "widzi" workery, nie łącząc się z nimi bezpośrednio?**
Workery Celery publikują zdarzenia (eventy) o swoim stanie i wykonywanych taskach do brokera; Flower się do niego podłącza i je nasłuchuje (podobnie jak worker nasłuchuje zadania).

**Jakie są wady tego podejścia (zaobserwowane w praktyce)?**
Narzut na serializację i komunikację sieciową z brokerem (nawet lokalnie, przez TCP), zależność od zewnętrznego procesu (jeśli RabbitMQ nie działa, cały system stoi), złożoność debugowania (logi rozłożone w wielu terminalach/workerach).
