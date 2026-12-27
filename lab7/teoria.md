# Teoria i opis rozwiązania – Laboratorium 7 (Apache Flink)

> Ten lab jest odpowiednikiem lab6 (Spark), tylko z innym silnikiem. Struktura rozwiązania jest celowo ta sama:
> klaster w Docker Compose → aplikacje wysyłane do klastra → dane na wspólnym wolumenie `./data` → UI do podglądu.
> W wielu miejscach pomaga pytanie: „jak to było w Sparku?" – tabela porównawcza jest w sekcji 2.

## 1. Podstawowe pojęcia

- **Flink** – silnik do rozproszonego przetwarzania danych, projektowany **od początku jako strumieniowy** (stream-first). Przetwarzanie wsadowe (batch) to w nim szczególny przypadek strumienia: strumienia **skończonego** (*bounded*). Spark jest odwrotnie – batch-first, a streaming to „mikro-wsady".
- **Bounded / unbounded** – dane skończone (plik, kolekcja) vs nieskończone (Kafka, gniazdo). Wszystkie źródła w tym labie są *bounded*.
- **Tryb wykonania (`RuntimeExecutionMode`)** – `STREAMING` (domyślny), `BATCH`, `AUTOMATIC`. Ustawiamy `BATCH`, bo dane są skończone. Różnice:
  - w `STREAMING` operator `reduce` po `key_by` emituje **każdą aktualizację** (po każdym elemencie nowa suma częściowa); w `BATCH` emituje **tylko wynik końcowy** na klucz – dlatego `sample.py` i nasze aplikacje używają `BATCH`;
  - w `BATCH` wymiany danych między etapami są „blokujące" (etap kończy się, dopiero potem startuje następny), a dane do `reduce` są sortowane/grupowane – bez checkpointów;
  - w `BATCH` `FileSink` finalizuje pliki **na końcu zadania**, a w `STREAMING` dopiero przy checkpointach.
- **DataStream API** – podstawowe API Flinka: `map`, `flat_map`, `filter`, `key_by`, `reduce`, `sink_to`... Używamy go (a nie Table/SQL), bo tak jest napisany `sample.py`.
- **JobManager** – „mózg" klastra: przyjmuje zadania, buduje z nich plan (JobGraph → ExecutionGraph), przydziela zadania slotom, koordynuje. Wystawia **Web UI i REST na porcie 8081**. (odpowiednik Spark Mastera + części drivera)
- **TaskManager** – proces JVM, który wykonuje zadania na danych. Ma **sloty**. (odpowiednik Spark Workera/Executora)
- **Slot** – jednostka zasobów TaskManagera (część jego pamięci zarządzanej; **nie** izolacja CPU). Jedno zadanie o równoległości *p* potrzebuje co najmniej *p* wolnych slotów (dzięki *slot sharing* kolejne operatory tego samego zadania dzielą te same sloty). U nas: 1 TaskManager × 4 sloty. Jeśli slotów brakuje, zadanie czeka na zasoby (i po timeoucie kończy się błędem).
- **Równoległość (parallelism)** – na ile równoległych instancji (*subtasków*) rozbijany jest operator. `env.set_parallelism(4)` = 4 subtaski. (odpowiednik liczby partycji w Sparku)
- **Subtask** – jedna równoległa instancja operatora; ma swój numer (index) 0…p-1.
- **Operator chaining** – sąsiednie operatory o tej samej równoległości i bez przetasowania (np. `map` → `filter`) Flink skleja w jeden task (jeden wątek, bez serializacji między nimi). W UI widać je jako jeden prostokąt.
- **Przetasowanie (shuffle) / partycjonowanie** – zmiana sposobu podziału danych między subtaski: `key_by` (hash po kluczu – ten sam klucz zawsze trafia do tego samego subtaska), `rebalance` (round-robin – równy podział), `rescale`, `broadcast`...
- **Stan (state) i `key_by`** – po `key_by` operatory mogą trzymać stan *per klucz* (np. bieżąca suma w `reduce`). W `BATCH` stan nie musi być trwały, bo wejście jest posortowane po kluczu.
- **Source / Sink** – źródło i ujście danych. `FileSource` czyta pliki (tu: wiersze tekstu), `FileSink` zapisuje.
- **Watermark** – znacznik postępu czasu zdarzeń w strumieniu. W `BATCH` bez znaczenia, ale `from_source` wymaga podania `WatermarkStrategy` (jak w `sample.py`).
- **PyFlink** – nakładka w Pythonie. Kod Pythona **nie** wykonuje obliczeń sam: Python buduje graf (przez most py4j do JVM), a funkcje użytkownika (lambdy, `flat_map`) są serializowane (cloudpickle) i wykonywane w **procesach Pythona uruchamianych obok TaskManagerów** (komunikacja przez Apache Beam Fn API). Dlatego **Python + PyFlink muszą być zainstalowane na każdym węźle**, nie tylko u klienta – to powód własnego obrazu Dockera (sekcja 3).
- **Lazy execution** – jak w Sparku: zdefiniowanie operatorów nic nie liczy, dopiero `env.execute()` (lub `execute_and_collect()`) uruchamia zadanie.

## 2. Flink vs Spark (z lab6) – ściąga

| Spark (lab6) | Flink (lab7) |
|---|---|
| Master | JobManager |
| Worker / Executor | TaskManager (sloty) |
| Driver (`spark-app`, `spark-submit`) | klient: `flink run -py` (u nas uruchamiany w kontenerze `jobmanager`) |
| Partycja | subtask (równoległa instancja operatora) |
| `mapPartitionsWithIndex` (index partycji → ziarno) | lista numerów kawałków `[0..999]` + `rebalance()` + `flat_map` (numer kawałka → ziarno) |
| Spark UI: port 4040 (aplikacja) i 8080 (master) | Flink Web UI: jeden port **8081** |
| DAG w Spark UI (stages) | Job Graph w Web UI (operatory, chaining, shuffle) |
| `write.mode("overwrite")` | `FileSink` **nie nadpisuje** → nasza kontrola „katalog niepusty" |
| `rdd.count()`, `.sum()` – akcje | `execute()` / `execute_and_collect()` |
| batch-first (streaming = mikro-wsady) | stream-first (batch = strumień skończony, `BATCH` mode) |
| `part-0000…` pliki wynikowe | `part-<uuid>-<n>` pliki wynikowe (jeden na subtask) |

## 3. Architektura i zadanie 7.1 (Docker Compose)

```
          przeglądarka ──► http://localhost:8081  (Web UI)
                                   │
   ┌───────────────────────────────▼──────────────┐
   │ jobmanager      (obraz lab7-flink:2.2.1)       │
   │  • przyjmuje zadania, planuje, UI :8081        │
   │  • tu uruchamiamy: flink run -py /app/x.py     │
   │  mount: .:/app (ro), ./data:/app/data          │
   └───────────────────────┬────────────────────────┘
                           │ RPC (jobmanager:6123)
   ┌───────────────────────▼────────────────────────┐
   │ taskmanager     (ten sam obraz)                │
   │  • 4 sloty, 4 GB; wykonuje subtaski + Python   │
   │  mount: ./data:/app/data (zapis/odczyt danych) │
   └────────────────────────────────────────────────┘
              ▲ oba mają ten sam ./data na hoście
```

To jest **Flink w trybie Session Cluster** (standalone): klaster działa cały czas, a zadania wysyłamy do niego po kolei. (Alternatywa z dokumentacji: *Application mode* – jedno zadanie = jeden klaster.)

### Decyzje i uzasadnienia

1. **Własny, minimalny `Dockerfile`** (`FROM flink:2.2.1-scala_2.12-java17` + `python3`, `pip install apache-flink`). Oficjalny obraz Flinka zawiera tylko Javę; PyFlink wymaga Pythona na JobManagerze/kliencie (buduje graf) i na TaskManagerach (wykonuje funkcje). Dokumentacja Flinka opisuje dokładnie ten wzorzec. To jedyny „własny" element – kilka linii.
2. **Konkretny tag `2.2.1-scala_2.12-java17`, nie `latest`** – powtarzalność (jak w lab6 przy Sparku). Wersja PyFlinka (`requirements.txt`: `apache-flink==2.2.1`) **musi być identyczna** z wersją Flinka w obrazie i w lokalnym venv – PyFlink dołącza własne JAR-y i niezgodne wersje nie współpracują.
3. **Dlaczego Java 17** – dokumentacja zgodności Javy: od Flinka 2.0 **Java 17 jest domyślna i zalecana** (obrazy Dockera też), Java 21 ma status „experimental", Java 11 jest wspierana (od 1.10). Zadanie nakazywało nie zakładać automatycznie JDK 21 – wybieramy 17. Ta sama wersja lokalnie (7.0) i w obrazie.
4. **Dlaczego `platform: linux/amd64`** – na PyPI **nie ma gotowych kół (wheels) `apache-flink` dla Linux arm64** (są dla Linux x86_64 oraz macOS x86_64/arm64). Kontener Linux arm64 (domyślny na Macu M1/M2/M3) próbowałby więc budować PyFlinka ze źródeł (kompilator, nagłówki JDK – kłopotliwe). Wymuszenie amd64 = Docker Desktop emuluje x86, pip pobiera gotowe koło. Kosztem jest wolniejsze działanie (emulacja). Na komputerze x86 linia jest bez znaczenia (można ją usunąć).
5. **Weryfikacja pobranej dystrybucji** (wymagana w treści zadania):
   - tag przypięty do konkretnej wersji + obraz **Docker Official Image** (`flink`), który przy budowie sam **weryfikuje podpis GPG** pobranego archiwum Flinka (`.asc`) względem kluczy menedżerów wydań Apache;
   - `make verify` wypisuje digest (SHA-256 manifestu) bazowego obrazu, wersję Flinka (`flink --version`), wersję PyFlinka i Javy – to potwierdza, że działa dokładnie to, co zamierzaliśmy;
   - dodatkowo ręcznie można zweryfikować archiwum z `https://downloads.apache.org/flink/flink-2.2.1/`: `shasum -a 512 -c flink-2.2.1-bin-scala_2.12.tgz.sha512` oraz `gpg --import KEYS && gpg --verify flink-2.2.1-bin-scala_2.12.tgz.asc` (pobieranie najlepiej do osobnego, nowego katalogu; ~500 MB).
   - suma kontrolna chroni przed uszkodzeniem pliku, **podpis GPG** chroni przed podmianą (autentyczność).
6. **Wolumen `./data` w obu serwisach** – tak jak w lab6 (workery montowały `./data`). `FileSink` zapisuje na TaskManagerze, ale `FileSource` **planuje podział plików na JobManagerze** (enumerator listuje pliki), więc oba muszą widzieć te same ścieżki. Skrypty montujemy tylko w JobManagerze i **tylko do odczytu** (`:ro`) – kontener nie może ich zmienić.
7. **Port 8081** – mapowanie z zadania 7.4 (`"8081:8081"` w serwisie `jobmanager`). Jedyny wystawiony port.
8. **Brak `container_name` w `taskmanager`** – dzięki temu można go skalować: `docker compose up -d --scale taskmanager=2` (2×4 sloty).
9. **`FLINK_PROPERTIES`** – oficjalny sposób konfiguracji obrazu: wpisy `klucz: wartość` są dopisywane do konfiguracji Flinka przy starcie. Ustawiamy `jobmanager.rpc.address: jobmanager` (TaskManager znajduje JobManagera po nazwie serwisu w sieci Compose), `taskmanager.numberOfTaskSlots: 4`, `taskmanager.memory.process.size: 4g`.
    - Dodatkowo na JobManagerze: `execution.batch.adaptive.auto-parallelism.enabled: false` – patrz niżej („Adaptive Batch Scheduler").
10. **Bezpieczeństwo/porządek** – kontenery nie mają dostępu do niczego poza `./lab7` (`./data` zapisywalne, reszta read-only); nic nie jest instalowane na hoście poza opcjonalnym JDK w 7.0; kontenery usuwa `docker compose down`.

### Pułapka: Adaptive Batch Scheduler sam obniża równoległość do 1
W trybie `BATCH` Flink 2.x używa domyślnie **Adaptive Batch Scheduler**, który **sam dobiera równoległość** operatorów na podstawie ilości danych na wejściu (domyślnie ok. 16 MB na subtask, `execution.batch.adaptive.auto-parallelism.*`). W naszych generatorach wejście to kilkaset małych liczb (numery kawałków), więc scheduler uznał, że wystarczy 1 subtask – mimo `env.set_parallelism(4)`. Objawy: w UI jeden zajęty slot z 4, a w logu JobManagera `Parallelism of JobVertex: FlatMap -> Sink: Writer is decided to be 1`. (REST: `/jobs/<id>` pokazuje `parallelism: 1` przy `job-parallelism: 4` w `/config`.) Scheduler zakłada, że ilość pracy wynika z rozmiaru wejścia – tu praca jest *generowana* w operatorze, więc to założenie nie działa. Rozwiązanie: wyłączyć auto-dobór (`execution.batch.adaptive.auto-parallelism.enabled: false` na JobManagerze), wtedy obowiązuje równoległość ustawiona w kodzie. (Alternatywa: jawny `.set_parallelism(4)` na każdym operatorze.)

### Pułapka: rozmiar paczki (bundle) Pythona i pamięć JVM
PyFlink wysyła elementy do procesu Pythona i odbiera wyniki **w paczkach (bundle)**. Wyniki trafiają dalej (do sinka) dopiero po zamknięciu paczki, a warunki zamknięcia (`python.fn-execution.bundle.size`, domyślnie 100 000 elementów wejściowych, oraz `python.fn-execution.bundle.time`, 1 s) są sprawdzane **przy przetwarzaniu kolejnych elementów wejściowych**. Nasze wejście to tylko kilkaset małych numerów kawałków, które trafiają do Pythona w ułamku sekundy – żaden warunek nie zdąży zadziałać, więc paczka kończy się dopiero po całym wejściu, a wszystkie wyniki (10 mln obiektów `Double`) czekają naraz w stercie JVM (~1,1 GB). Objawy: najpierw `OutOfMemoryError: Java heap space` (TaskManager kończy się kodem 239), a przy większej stercie – GC bez końca, TaskManager przestaje odpowiadać i JobManager zgłasza `The heartbeat of TaskManager ... timed out`. Rozwiązanie: `python.fn-execution.bundle.size: 10` – paczka zamyka się co 10 kawałków (=100 tys. wyników), więc pamięć jest ograniczona niezależnie od rozmiaru zadania. Dodatkowo `heartbeat.timeout: 120000` (domyślnie 50 s) łagodzi chwilowe zacięcia pod emulacją amd64. Dla zadań, w których jeden element wejściowy generuje bardzo dużo wyników, to częsta pułapka PyFlinka.

### Pułapka: pamięć bezpośrednia (direct memory) i bufory gRPC
Komunikacja JVM ↔ proces Pythona (Apache Beam Fn API) idzie przez gRPC/Netty, który alokuje bufory w **pamięci bezpośredniej** (poza stertą). Jej limit wynika z konfiguracji: *framework off-heap* + *task off-heap* + *network memory* (domyślnie ok. 380 MB przy `process.size: 3g`). Po pierwszym zadaniu (`gen_doubles`) bufory zostały w puli Netty i kolejne zadanie w tym samym TaskManagerze (`gen_strings`) dostało `OutOfMemoryError: Direct buffer memory` (allocated ≈ limit). W klastrze sesyjnym TaskManager żyje między zadaniami, więc takie „pozostałości" kumulują się. Rozwiązanie: `taskmanager.memory.task.off-heap.size: 512m` (zalecenie z samego komunikatu błędu) i `taskmanager.memory.process.size: 4g`, żeby sterta pozostała podobna. Awaryjnie: `docker compose restart taskmanager` między zadaniami (czyści całą pamięć JVM).

## 4. Zadanie 7.0 – Flink lokalnie

- Potrzebne: **JDK 17** (zgodność jak wyżej), **Python 3.9–3.12** (PyFlink 2.2.1 ma koła dla tych wersji; bierzemy 3.11 – nowsze np. 3.13 nie mają kół i zależności by się nie zainstalowały) i `apache-flink==2.2.1`.
- `python sample.py` uruchamia **lokalny, wbudowany mini-klaster** (mini cluster w JVM startowanej przez PyFlink) – bez Dockera. Stąd potrzeba Javy na hoście.
- Co robi `sample.py`: klasyczny WordCount na fragmencie „Hamleta" – `flat_map` (podział na słowa) → `map` na `(słowo, 1)` → `key_by` słowa → `reduce` (suma). `BATCH` + `set_parallelism(1)` → jeden wynik końcowy na słowo, wypisany `ds.print()`.

## 5. Zadanie 7.2 – `gen_doubles.py` (10 mln double)

**Idea (jak w lab6):** zamiast generować liczby na kliencie, rozdzielamy pracę. Tworzymy kolekcję numerów *kawałków* `[0..999]` (po 10 000 liczb każdy), rozdajemy ją 4 subtaskom i każdy kawałek jest generowany własnym generatorem (własne ziarno). Każdy subtask obsługuje ok. 250 kawałków = 2,5 mln liczb.

**Dlaczego drobne kawałki, a nie (jak w Sparku) jeden element na partycję?** Pierwsza wersja miała 4 elementy po 2,5 mln liczb i **TaskManager padł z `OutOfMemoryError: Java heap space`**. PyFlink odsyła wyniki z procesu Pythona do JVM dopiero po zakończeniu „paczki" (*bundle*, zamykanej po przetworzeniu elementu wejściowego, po 1 s lub po 100 000 elementach), więc miliony obiektów `Double` z jednego elementu zalegały naraz w stercie JVM (~700 MB). Przy małych kawałkach paczki kończą się często, a pamięć pozostaje niewielka. To typowa pułapka przy `flat_map` generującym dużo danych z małego wejścia.

Krok po kroku:
1. `base_seed = SystemRandom().getrandbits(64)` – losowane **raz**, w kliencie, z systemowego źródła entropii. Dzięki temu każde uruchomienie daje inne liczby.
2. `env.from_collection([0..999]).rebalance()` – kolekcja źródłowa ma równoległość 1; `rebalance()` (round-robin) rozdziela kawałki po równo między 4 subtaski `flat_map`.
3. `flat_map(gen)` – `gen(index)` tworzy `random.Random(f"{base_seed}-{index}")` i przez `yield` zwraca 10 000 liczb. Generator (`yield`) nie buduje listy w pamięci – strumień liczb płynie dalej na bieżąco.
4. `output_type=Types.DOUBLE()` – **ważne**: bez deklaracji typu PyFlink traktuje wyniki jako „zapiklowane bajty" i `FileSink` zapisałby śmieci zamiast tekstu liczb.
5. `FileSink.for_row_format(..., simple_string_encoder())` – zapisuje wiersz = `toString()` elementu, jedna liczba na linię. Każdy z 4 subtasków pisze własny plik `part-...`. Pliki trafiają do podkatalogu-„bucketa" nazwanego datą i godziną (domyślny `DateTimeBucketAssigner`), np. `data/doubles/2026-11-11--14/part-...`.

### Dlaczego własne ziarno per instancja (pytanie z lab6, aktualne i tu)
- **Ten sam seed w dwóch instancjach ⇒ identyczne ciągi** „losowych" liczb – dostalibyśmy dane zdublowane (np. wiele kawałków z identyczną zawartością) – statystycznie fałszywe, wynik wygląda na 10 mln liczb, a ma tylko 2,5 mln unikalnych.
- Gdyby generator zainicjować tylko na kliencie i wysłać do wszystkich, każda instancja dostałaby **kopię** tego samego stanu → to samo.
- Rozwiązanie: wspólne `base_seed` (losowość między uruchomieniami) + **indeks** (różność między instancjami). W Sparku indeks partycji dawał `mapPartitionsWithIndex`; we Flinku daje go numer kawałka (element kolekcji rozdany przez `rebalance()`) (alternatywnie `RichFunction.get_runtime_context().get_index_of_this_subtask()`).
- `random.Random("tekst")` ziarni się **SHA-512 z tekstu** – deterministycznie i niezależnie od procesu (w odróżnieniu od `hash()`, który w Pythonie jest losowo solony per proces).
- Ziarno budujemy jako tekst `"{base_seed}-{index}"` (a nie jako sumę `base + index`): różne teksty dają przez haszowanie zupełnie różne ziarna, a sąsiednie liczby całkowite jako ziarna to „prosty" wzorzec, którego wolimy unikać. (W lab6 było tak samo.)
- Gwarancja liczby elementów: `CHUNKS × CHUNK` = 1000 × 10 000, więc **dokładnie** 10 000 000.

Rozmiar wyniku: ~200 MB tekstu (jedna liczba ≈ 19–20 B).

### Dlaczego guard „katalog niepusty"
`FileSink` **nie nadpisuje i nie czyści** katalogu (inaczej niż Spark `mode("overwrite")`) – kolejny przebieg dopisałby nowe pliki obok starych, a `count_chars` policzyłby oba zestawy. Zamiast automatycznie kasować (ryzyko), aplikacja **zatrzymuje się z komunikatem**, a Ty usuwasz katalog świadomie (`rm -rf data/doubles`).

## 6. Zadanie 7.3 – `gen_strings.py` + `count_chars.py`

**Generowanie:** ta sama konstrukcja co w 7.2, ale `gen` zwraca `"".join(rng.choices(ascii_letters, k=rng.randint(MIN, MAX)))` – losowa długość z przedziału `[STRING_MIN_LENGTH, STRING_MAX_LENGTH]` (domyślnie 5–20, ustawiane w `docker-compose.yml` w sekcji `environment` lub jednorazowo: `docker compose exec -e STRING_MIN_LENGTH=3 -e STRING_MAX_LENGTH=8 jobmanager ...`). `randint` jest obustronnie domknięte. 100 kawałków × 10 000 = 1 000 000 (rozdzielone na 4 instancje). Wynik: `data/strings/<bucket>/part-...` – jeden string na linię.

**Zliczanie (`count_chars.py`) – to osobna aplikacja** (osobne zadanie Flinka, osobny plik `.py`; łączy je tylko plik na dysku):
1. `FileSource.for_record_stream_format(text_line_format(), "/app/data/strings")` – czyta katalog (rekurencyjnie; pliki ukryte/robocze zaczynające się od `.` lub `_` są pomijane). `process_static_file_set()` oznacza zbiór **skończony** (bounded), a nie monitorowanie katalogu w nieskończoność. Kodowanie: UTF-8.
2. `map(s → (1, len(s), 1))` – krotka (stały klucz, liczba znaków, liczba linii).
3. `key_by(klucz)` + `reduce` – sumuje oba pola. **Stały klucz** = jedna grupa = jedna suma globalna (DataStream API nie ma globalnego `reduce` bez `key_by`). Wada: wszystkie dane trafiają do jednej instancji `reduce` – dla 1 mln linii to nieistotne, dla miliardów lepiej agregować częściowo.
   - **Co widać w UI:** `Reduce` ma `Parallelism: 4`, ale w zakładce SubTasks jeden subtask dostaje cały 1 mln rekordów, a trzy pozostałe 0 (hash stałego klucza trafia zawsze do tego samego subtaska – *data skew*). Sink ma `Parallelism: 1`, bo sink `execute_and_collect()` jest zawsze jednowątkowy (odbiera tylko jeden rekord – wynik). Źródło (4 pliki) i `Map` mają po 250 000 rekordów na subtask. Poprawne rozwiązanie dla dużych danych: agregacja dwuetapowa (klucz losowy 0..p-1 → sumy częściowe → druga redukcja po jednym kluczu).
4. `execute_and_collect()` – odsyła wynik do klienta i wypisuje w terminalu (zamiast `print()`, który pisałby do logów TaskManagera).
5. Tryb `BATCH` ⇒ `reduce` zwraca **jeden** wynik końcowy (w `STREAMING` dostalibyśmy milion sum częściowych).

Weryfikacja: liczba linii musi wynosić 1 000 000, a liczba znaków ≈ 12,5 mln (średnia długość (5+20)/2 = 12,5).

## 7. Zadanie 7.4 – Web UI Flinka

Dostęp: `http://localhost:8081` (mapowanie `"8081:8081"` w `docker-compose.yml`). Jedno UI na cały klaster (w Sparku były dwa: 8080 master i 4040 aplikacja). Zakładki:
- **Overview** – sloty (total/available), liczba TaskManagerów, zadania uruchomione/zakończone.
- **Running Jobs / Completed Jobs** – lista zadań. Kliknięcie w zadanie pokazuje **graf zadania (Job Graph = DAG)**: prostokąty to *operatory sklejone w tasks* (operator chaining), strzałki to wymiany danych z podanym typem (`FORWARD`, `HASH` po `key_by`, `REBALANCE`), a w każdym prostokącie widać równoległość i liczbę przetworzonych rekordów/bajtów.
- Szczegóły zadania: **Timeline**, **Exceptions** (błędy), **Configuration**, **Checkpoints** (w batch puste), a w zakładce subtasków – metryki na instancję (np. nierównomierny podział danych).
- **Task Managers** – lista TM, ich sloty, pamięć, a po wejściu: **Logs**, **Stdout** (tu byłby wynik `print()`), **Metrics**, **Thread Dump**.
- **Job Manager** – konfiguracja (można sprawdzić, że `numberOfTaskSlots` i adres RPC przyszły z `FLINK_PROPERTIES`), logi.
- **Submit New Job** – wgrywanie JAR-ów (dla zadań Pythonowych nieprzydatne – używamy `flink run -py`).

Zakończone zadania **zostają widoczne w „Completed Jobs"** (JobManager trzyma ich historię, dopóki działa) – nie trzeba sztucznie przedłużać zadania `sleep`-em jak w lab6, by zobaczyć DAG.

Co pokazać dla `count_chars`: źródło (`Source: strings_source`, odczyt plików, równoległość 4) → `map` (skleja się w jeden task ze źródłem, chaining) → **HASH** (przetasowanie po `key_by`) → `reduce` → ujście (collect).

## 8. Zadanie 7.5 – `wordcount.py` + `run_wordcount.sh`

- **Źródło danych:** *The Complete Works of William Shakespeare* z Project Gutenberg (`pg100.txt`, ~5,6 MB, domena publiczna, stabilny adres) – nawiązanie do „Hamleta" z `sample.py`. Skrypt `run_wordcount.sh`: (1) tworzy `data/books`, (2) pobiera plik `curl -fL --retry 2` jeśli go jeszcze nie ma (`-f` = błąd HTTP nie zapisuje strony błędu jako „książki"). Próbuje kolejno głównego adresu i **oficjalnego lustra** `gutenberg.pglaf.org` (Gutenberg bywa chwilowo niedostępny – przy pierwszym uruchomieniu zwracał 503 „maintenance"), a pobiera do pliku tymczasowego, który po sukcesie zmienia nazwę – dzięki temu przerwane pobranie nie zostawia niepełnego pliku, który skrypt uznałby później za gotowy, (3) uruchamia aplikację na klastrze przez `flink run`, (4) pokazuje 10 najczęstszych słów i statystyki. `set -euo pipefail` przerywa skrypt przy pierwszym błędzie.
- **Aplikacja** – rozwinięcie `sample.py`: `flat_map` dzieli linię na słowa regexem `[a-z]+(?:'[a-z]+)*` po zamianie na małe litery (normalizacja: „The" i „the" to to samo słowo, interpunkcja nie jest częścią słowa, „don't" zostaje jednym słowem) → `map (słowo,1)` → `key_by` → `reduce` → `map` na tekst `słowo,liczba` → `FileSink`.
- Format wynikowy `słowo,liczba` (zamiast domyślnego `(słowo,liczba)` krotki) ułatwia obróbkę w bashu: `sort -t, -k2,2nr | head -10`. Tekst Gutenberga zawiera też nagłówek i licencję – są wliczone (to „dowolne źródło", nie czyścimy).
- Najczęstsze słowa to oczywiście „the", „and", „i", „to", „of"…

## 9. Jak wszystko uruchomić

Wymagania: Docker Desktop (Compose v2). Wszystkie polecenia w folderze `lab7/`.

### Zadanie 7.0 – lokalnie (bez Dockera)
```bash
# 1) JDK 17 (jedyna rzecz instalowana na hoście); brew instaluje do własnego katalogu, nic nie nadpisuje
brew install openjdk@17
# 2) ustawienia tylko dla TEGO okna terminala (nie edytujemy ~/.zshrc)
export JAVA_HOME="$(brew --prefix openjdk@17)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
java -version            # ma być 17.x

# 3) środowisko Pythona 3.11 przez uv
uv init --bare --python 3.11
uv python pin 3.11
#    w pyproject.toml ustaw: requires-python = ">=3.11,<3.12"
#    (apache-beam, zależność PyFlinka, nie wspiera Pythona >=3.13, a uv lock rozwiązuje zależności
#     dla całego przedziału wersji – bez górnego ograniczenia może zgłosić konflikt)
#    Mac arm64: apache-beam (zależność PyFlinka) nie ma tam gotowego koła i uv buduje go ze źródeł;
#    build wymaga pkg_resources, więc dodaj do pyproject.toml:
#        [tool.uv.extra-build-dependencies]
#        apache-beam = ["setuptools<81"]
#    (kompilacja beam trwa kilka minut; wymaga Xcode Command Line Tools: xcode-select --install)
uv add -r requirements.txt
#    awaryjnie, bez pyproject: uv venv --python 3.11 && uv pip install -r requirements.txt

source .venv/bin/activate
python sample.py         # wypisze (słowo, liczba) dla fragmentu Hamleta
```

### Zadanie 7.1 + 7.4 – klaster i Web UI
```bash
make up                  # = docker compose up -d --build  (pierwsze budowanie: kilka minut, obraz ~1,5 GB)
docker compose ps        # jobmanager i taskmanager: running
make verify              # wersje Flinka / PyFlinka / Javy + digest obrazu bazowego
```
Po ~15–30 s otwórz `http://localhost:8081` – w Overview powinno być **4 sloty**. Logi: `make logs`.
Skalowanie (opcjonalnie): `docker compose up -d --scale taskmanager=2` → 8 slotów.

### Zadanie 7.2
```bash
make doubles
find data/doubles -type f -name 'part-*' -exec cat {} + | wc -l     # ma być 10000000
du -sh data/doubles                                                 # ~200 MB
```

### Zadanie 7.3
```bash
make strings
make count               # wypisze liczbę stringów (1000000) i liczbę znaków (~12,5 mln)
```
Inny przedział długości: edytuj `STRING_MIN_LENGTH` / `STRING_MAX_LENGTH` w `docker-compose.yml` i `docker compose up -d` (odtworzy kontener), albo jednorazowo:
`docker compose exec -e STRING_MIN_LENGTH=3 -e STRING_MAX_LENGTH=8 jobmanager /opt/flink/bin/flink run -m jobmanager:8081 -py /app/gen_strings.py`.

### Zadanie 7.5
```bash
make wordcount           # = bash run_wordcount.sh (pobranie + przetwarzanie + top 10)
```

### Powtórne uruchomienia – porządki (tylko własne, wskazane katalogi)
Aplikacje odmówią zapisu do niepustego katalogu. Usuwaj **wyłącznie** wskazane katalogi wyników:
```bash
ls data                                  # najpierw zobacz, co jest
rm -rf data/doubles                      # przed ponownym make doubles
rm -rf data/strings                      # przed ponownym make strings
rm -rf data/wordcount                    # przed ponownym make wordcount
make down                                # zatrzymanie klastra (dane zostają)
docker image rm lab7-flink:2.2.1         # opcjonalnie: usunięcie zbudowanego obrazu (bazowy flink: osobno)
```

### Gdy coś nie działa
| Objaw | Przyczyna / co zrobić |
|---|---|
| `flink run` – „Connection refused" | JobManager jeszcze startuje; poczekaj chwilę, sprawdź `make logs` |
| Zadanie wisi / „NoResourceAvailable" | brak wolnych slotów: TaskManager nie wstał lub dwa zadania naraz (4 sloty = jedno zadanie o równoległości 4); sprawdź UI → Overview |
| W UI zadanie działa na 1 slocie / parallelism 1 | Adaptive Batch Scheduler obniżył równoległość – patrz sekcja 3; potrzebna linia `execution.batch.adaptive.auto-parallelism.enabled: false` w compose |
| `heartbeat of TaskManager ... timed out` | TaskManager „zamrożony" (najczęściej GC przy pełnej stercie) – patrz pułapka z bundle w sekcji 3; w compose jest `python.fn-execution.bundle.size` i `heartbeat.timeout` |
| `OutOfMemoryError: Direct buffer memory` | limit pamięci bezpośredniej (bufory gRPC Beama); `task.off-heap.size` w compose; doraźnie `docker compose restart taskmanager` |
| `OutOfMemoryError: Java heap space` / TaskManager `Exited (239)` | za dużo wyników naraz w JVM (patrz sekcja 5); po awarii wstań ponownie: `docker compose up -d`, usuń niedokończony `data/...` |
| `... nie jest pusty. Usuń go ręcznie` | to zabezpieczenie; usuń wskazany katalog `data/...` |
| błąd budowania obrazu przy `pip install` | sprawdź czy `platform: linux/amd64` jest w compose (arm64 → brak kół PyFlinka); sprawdź połączenie sieciowe |
| `Permission denied` przy zapisie do `data/` | (głównie Linux) kontener działa jako użytkownik `flink` (uid 9999): `chmod 777 data` lub `sudo chown 9999 data` |
| wolne / `qemu` błędy JVM | emulacja amd64 na ARM; w Docker Desktop włącz „Use Rosetta for x86_64/amd64 emulation" |
| Lokalnie „Java gateway process exited" | `JAVA_HOME` nie wskazuje na JDK 17 (powtórz `export`) |

## 10. Pytania kontrolne (do przygotowania na oddanie)

1. **Czym różni się Flink od Sparka?** Flink: stream-first, batch = strumień skończony; Spark: batch-first, streaming = mikro-wsady. Flink przetwarza rekord po rekordzie, ma natywny stan i czas zdarzeń.
2. **Opisz architekturę klastra z compose.** JobManager (UI, planowanie, port 8081) + TaskManager (4 sloty, wykonuje subtaski i procesy Pythona). Zadania wysyłane `flink run -py`.
3. **Po co własny Dockerfile?** PyFlink wymaga Pythona i `apache-flink` na JobManagerze i TaskManagerach – oficjalny obraz ma tylko Javę.
4. **Dlaczego `platform: linux/amd64`?** Brak kół PyFlinka dla Linux arm64 na PyPI.
5. **Jakie JDK i dlaczego?** 17 – domyślne i zalecane od Flinka 2.0; 21 eksperymentalne. Sprawdza się w dokumentacji zgodności Javy.
6. **Jak zweryfikowałeś dystrybucję Flinka?** Przypięty tag, Docker Official Image (podpis GPG weryfikowany w Dockerfile obrazu), digest, `flink --version`; ręcznie `.sha512` + `.asc` z downloads.apache.org. Suma = integralność, podpis = autentyczność.
7. **Slot vs subtask vs równoległość?** Równoległość = liczba subtasków operatora; subtask = równoległa instancja; slot = zasób TaskManagera, w którym działa (z slot sharing jeden slot trzyma „pionowy wycinek" całego zadania).
8. **Co to operator chaining?** Sklejanie sąsiednich operatorów w jeden task (jeden wątek) – mniej serializacji i przesyłania danych.
9. **Po co `BATCH`?** Dane skończone; `reduce` daje wynik końcowy, a nie przyrostowy; `FileSink` finalizuje pliki na końcu; wydajniejsze (blokujące wymiany, brak checkpointów).
10. **Dlaczego seed per instancja?** Ten sam seed → identyczne ciągi (zdublowane dane). Rozwiązanie: `base_seed` (losowy, raz) + numer kawałka; ziarno z łańcucha (SHA-512), a nie `hash()`.
11. **Po co `rebalance()`?** Źródło `from_collection` ma równoległość 1; `rebalance()` rozdziela kawałki (numery ziaren) równo między instancje `flat_map`.
12. **Po co `output_type`?** Bez niego PyFlink serializuje wyniki jako zapiklowane bajty; sink tekstowy zapisałby je jako nieczytelne dane. Z typem (`DOUBLE`, `STRING`) zapis jest tekstowy.
13. **Dlaczego `FileSink` tworzy podkatalog z datą i wiele plików?** Domyślny bucket assigner (data+godzina); każdy subtask pisze własny plik `part-*` – dlatego mamy 4 pliki (jak partycje w Sparku). Pliki rosną jako *in-progress* (ukryte), potem *pending*, a na końcu *finished*.
14. **Dlaczego JobManager też montuje `./data`?** `FileSource` listuje pliki i dzieli je na splity na JobManagerze (SplitEnumerator); czytanie robią TaskManagery.
15. **Dlaczego `key_by` ze stałym kluczem w `count_chars`?** DataStream nie ma globalnego `reduce` – stały klucz tworzy jedną grupę. Kosztem jest brak równoległości w tym kroku.
16. **Jak uzyskać liczby losowe niezależne między uruchomieniami?** `SystemRandom` (entropia systemu) tylko raz w kliencie.
17. **Co się stanie, jeśli slotów będzie mniej niż równoległość?** Zadanie czeka na zasoby i po timeoucie kończy się błędem; rozwiązanie: więcej TM (`--scale`) lub mniejsza równoległość.
18. **Gdzie widać DAG?** Web UI → zadanie (Running/Completed Jobs) → graf zadania.
19. **Co to watermark i czy jest tu potrzebny?** Znacznik postępu czasu zdarzeń; w BATCH bez znaczenia, ale `from_source` wymaga `WatermarkStrategy`.
20. **Jak działa PyFlink pod spodem?** Python buduje graf w JVM przez py4j; funkcje użytkownika (cloudpickle) wykonywane są w procesach Pythona obok TaskManagera (Beam Fn API).

## 11. Co nie zostało zweryfikowane uruchomieniem

Pliki zostały przygotowane bez uruchamiania. Najbardziej prawdopodobne miejsca ewentualnych poprawek (jeśli coś nie zadziała, od nich zacząć):
- działanie obrazu amd64 pod emulacją na Macu ARM (wydajność, ewentualne błędy JVM),
- szczegóły PyFlinka 2.2.1: nazwy metod (`rebalance`, `execute_and_collect`, `from_collection(..., type_info=...)`) i zachowanie `FileSink` w trybie `BATCH`,
- czas wykonania `make doubles` (10 mln elementów przechodzi przez procesy Pythona, więc pod emulacją może to trwać kilka minut).
