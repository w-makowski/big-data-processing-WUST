# Teoria i opis rozwiązania – Laboratorium 6

## 1. Podstawowe pojęcia (Spark w trybie wsadowym, batch)

- **Spark** – silnik do rozproszonego przetwarzania danych w pamięci. "Batch" (wsadowy) oznacza, że przetwarzamy skończony, z góry znany zbiór danych od początku do końca (w przeciwieństwie do *streaming*, gdzie dane napływają w sposób ciągły).
- **Driver** – proces, w którym działa nasz kod (uruchomiony przez `spark-submit`), budujący plan obliczeń i rozsyłający zadania. W tym labie driver działa w kontenerze `spark-app`.
- **Master** – proces zarządzający klastrem: wie, jakie workery są dostępne i ile mają zasobów, przydziela driverowi executory. **Nie wykonuje** sam obliczeń na danych.
- **Worker / Executor** – proces, który faktycznie wykonuje zadania (taski) na danych. "Worker" to węzeł (tu: kontener `spark-worker`), `executor` to proces JVM na tym węźle, który dostaje przydzielone zadania od drivera (za zgodą mastera).
- **RDD (Resilient Distributed Dataset)** – podstawowa, niskopoziomowa struktura danych Sparka: rozproszona kolekcja elementów podzielona na **partycje**, z historią transformacji (lineage) pozwalającą odtworzyć utracone partycje bez trwałej replikacji danych.
- **Partycja** – fragment danych przetwarzany niezależnie przez jeden task na jednym executorze. Liczba partycji = górna granica stopnia równoległości dla danej operacji.
- **DataFrame** – wyższopoziomowe API na RDD, z narzuconym schematem (kolumny, typy), zoptymalizowane przez Catalyst/Tungsten. Używamy go w `gen_strings.py` do zapisu (`write.text()`), bo to wygodny format do odczytu "linia = jeden string".
- **Transformacja vs akcja** – transformacje (`map`, `mapPartitionsWithIndex`, `parallelize`) są **leniwe** (lazy) – budują plan, nic nie liczą. Akcje (`count()`, `sum()`, `stats()`, `write`) **wyzwalają** faktyczne wykonanie planu na klastrze.
- **DAG (Directed Acyclic Graph)** – graf zależności między etapami (stage'ami) obliczenia, budowany przez Sparka na podstawie łańcucha transformacji; widoczny w Spark UI (zadanie 6.4).
- **`spark-submit`** – standardowy, idiomatyczny sposób wysyłania aplikacji Sparka do klastra z linii komend: `spark-submit --master <url> skrypt.py`. To `spark-submit` (a nie kod Pythona) ustawia `spark.master`, dlatego w skryptach nie trzeba wołać `.master(...)` w `SparkSession.builder` – wystarczy `getOrCreate()`.

## 2. Architektura systemu (zadanie 6.1)

```
                ┌──────────────────────┐
                │     spark-master      │  :7077 (protokół Sparka)
                │   (zarządza klastrem) │  :8080 (Web UI mastera)
                └───────────┬───────────┘
                            │ rejestracja workerów
             ┌──────────────┼──────────────┐
             ▼              ▼              ▼
      spark-worker-1  spark-worker-2  spark-worker-3   (deploy.replicas: 3)
      1 core / 2GB    1 core / 2GB    1 core / 2GB
      (mount: ./data:/app/data)
             ▲              ▲              ▲
             └──────────────┼──────────────┘
                            │ executory wykonują taski
                            │
                ┌───────────┴────────────────────┐
                │          spark-app              │  (driver)
                │ entrypoint: spark-submit        │
                │   --master spark://master:7077  │
                │ command: main.py / gen_*.py /... │
                │ mount: .:/app  (cały lab6/)      │
                │ port 4040 -> Spark UI aplikacji  │
                └──────────────────────────────────┘
```

Wszystkie trzy serwisy używają **tego samego, konkretnego obrazu** `apache/spark:4.0.2-python3` – to jest kluczowa decyzja dla zadania 6.1.

### Dlaczego `apache/spark:4.0.2-python3`, a nie `bitnami/spark:latest` (jak w oryginalnym pliku)?

Zadanie 6.1 wprost wymaga sprawdzenia, czy `bitnami/spark:latest` jest dostępny i zgodny, i ustalenia **konkretnego, dostępnego tagu** na potrzeby powtarzalności. Po weryfikacji zdecydowano się zamienić obraz na oficjalny `apache/spark` (publikowany przez sam projekt Apache Spark na Docker Hub), z dwóch powodów:

1. **Powtarzalność / dostępność** – `:4.0.2-python3` to konkretny, wersjonowany tag (nie `latest`), jednoznacznie wskazujący dokładną wersję Sparka i Pythona wgraną do obrazu. Tag `latest` zmienia znaczenie w czasie, co utrudnia powtórzenie eksperymentu.
2. **Prostota uruchamiania** – oficjalny obraz `apache/spark` ma wprost dostępne skrypty `/opt/spark/bin/spark-class` i `/opt/spark/bin/spark-submit`, które można wywołać bezpośrednio jako `command`/`entrypoint` w Docker Compose, bez konieczności przechodzenia przez warstwę zmiennych środowiskowych konwencji Bitnami (`SPARK_MODE=master/worker`, własny `docker-entrypoint.sh`). To daje pełną kontrolę i przejrzystość nad tym, co faktycznie się uruchamia w każdym kontenerze.

**Wszystkie trzy serwisy muszą mieć identyczny tag** – driver, master i executory muszą zgadzać się co do wersji Sparka (protokół komunikacji wewnętrznej, format serializacji) i wersji Pythona (serializacja obiektów Python między driverem a executorami przez `cloudpickle`/`py4j`). Niezgodność wersji jest częstą przyczyną trudnych do zdiagnozowania błędów w pracy rozproszonej.

### Jak wystartowane są poszczególne role

- `spark-master`: `command: /opt/spark/bin/spark-class org.apache.spark.deploy.master.Master` – uruchamia proces mastera na porcie `7077` (protokół) i `8080` (Web UI), oba zmapowane na hosta.
- `spark-worker`: `command: /opt/spark/bin/spark-class org.apache.spark.deploy.worker.Worker spark://spark-master:7077` – uruchamia workera i każe mu zarejestrować się w podanym masterze. `deploy.replicas: 3` tworzy 3 niezależne kontenery tej definicji (Docker Compose V2 honoruje `replicas` również bez trybu Swarm). `SPARK_WORKER_MEMORY=2G` / `SPARK_WORKER_CORES=1` to zmienne środowiskowe odczytywane bezpośrednio przez proces `Worker` przy starcie (ograniczają zasoby zgłaszane masterowi przez tego workera).
- `spark-app`: **nie ma własnego `command` dla stałej roli** – ma `entrypoint: ["/opt/spark/bin/spark-submit", "--master", "spark://spark-master:7077"]`, a `command` (domyślnie `["/app/main.py"]`, albo nadpisane przez Makefile) to po prostu **argument dla `spark-submit`**, czyli ścieżka do skryptu, który ma zostać wysłany jako aplikacja. Dzięki temu jeden serwis `spark-app` służy jako uniwersalny "launcher" dla każdej z naszych czterech aplikacji (6.1 przykład, 6.2, 6.3-zapis, 6.3-odczyt) – wystarczy podać inny plik `.py` jako `command`.

### Dlaczego workery również montują `./data:/app/data`

To jest istotny, łatwy do przeoczenia szczegół: `df.write.text(...)` oraz `sc.textFile(...)` odwołują się do **lokalnej ścieżki systemu plików** (nie HDFS/S3). Zapis DataFrame na dysk w Sparku wykonują **executory** (każdy executor zapisuje plik(i) `part-*` dla swoich partycji), a nie driver – driver tylko inicjuje operację. Jeśli ścieżka `/app/data` istniałaby tylko w kontenerze `spark-app` (driverze), executory na workerach próbowałyby pisać do nieistniejącego katalogu we własnych kontenerach i zadanie zawiodłoby (albo część partycji zapisałaby się "w nicość" w kontenerze workera, nieodczytywalną stąd). Montując ten sam katalog hosta (`./data`) pod tę samą ścieżkę (`/app/data`) we **wszystkich** kontenerach (master nie musi, bo nie przetwarza danych), zapewniamy, że driver i wszystkie executory widzą ten sam, współdzielony katalog wyjściowy.

## 3. Struktura kodu – cztery osobne aplikacje, nie jeden `main.py`

W przeciwieństwie do pierwszej wersji (jeden plik z czterema funkcjami wywoływanymi po kolei w jednym procesie), finalne rozwiązanie ma **cztery osobne skrypty**, każdy wysyłany przez **osobne, niezależne wywołanie `spark-submit`**:

| Plik | Zadanie | Co robi |
|---|---|---|
| `main.py` | 6.1 | Przykładowa aplikacja: tworzy `SparkSession`, wypisuje `spark.version` i liczy sumę `1..1000` rozproszoną na 3 partycjach. |
| `gen_doubles.py` | 6.2 | Generuje 10 000 000 losowych doubli w 10 partycjach, liczy statystyki (`count`/`mean`/`min`/`max`). |
| `gen_strings.py` | 6.3 (zapis) | Generuje 1 000 000 losowych stringów o losowej długości z konfigurowalnego przedziału i zapisuje je na dysk. |
| `count_chars.py` | 6.3 (odczyt) | Wczytuje zapisane stringi z dysku i liczy ich liczbę oraz łączną liczbę znaków. |

**Dlaczego to jest lepsze rozwiązanie niż jeden `main.py`:** każde wywołanie `spark-submit` tworzy **nowy, w pełni niezależny driver i `SparkContext`** – to jest dosłownie "osobna aplikacja Sparka" (widoczna jako osobny wpis w historii mastera, z własnym Application ID), a nie tylko osobna funkcja w ramach jednego procesu Pythona. To ściślej odpowiada treści zadań 6.2/6.3 ("stwórz aplikację... stwórz kolejną aplikację").

## 4. Zadanie 6.2 – `gen_doubles.py`: generowanie liczb i problem ziarna (seed)

```python
BASE_SEED = random.SystemRandom().getrandbits(64)   # raz, na driverze

def gen(index, _):
    rng = random.Random(f"{BASE_SEED}-{index}")
    for _ in range(N // PARTS):
        yield rng.random()

nums = sc.parallelize(list(range(PARTS)), PARTS).mapPartitionsWithIndex(gen)
```

### Krok po kroku
1. `list(range(PARTS))` – lista 10 liczb (wymagana przez treść zadania jako punkt wyjścia).
2. `sc.parallelize(..., PARTS)` – **rozproszenie**: Spark dzieli tę listę na `PARTS=10` partycji (jedna liczba = jedna partycja).
3. `mapPartitionsWithIndex(gen)` – wywołuje `gen(partition_index, iterator_elementów_partycji)` **raz na partycję** (nie raz na element!). Funkcja zwraca iterator `1_000_000` (`10_000_000 / 10`) losowych doubli.
4. `nums.stats()` – akcja; zwraca `StatCounter` z policzonymi na klastrze (bez ściągania wszystkich 10 mln liczb do drivera) `count`/`mean`/`min`/`max`/odchyleniem standardowym.

### Dlaczego ziarno = `BASE_SEED + index`, a nie coś innego

**Problem:** generator pseudolosowy (`random.Random`) jest **deterministyczny** – to samo ziarno = ta sama sekwencja "losowych" liczb. W obliczeniach rozproszonych każda partycja wykonuje się w **osobnym procesie** (executor), więc jeśli każda partycja sama "wymyśli" sobie ziarno w naiwny sposób, jest realne ryzyko, że dwie partycje dostaną **to samo** ziarno:
- Ziarno z samego `time.time()` – wiele partycji może wystartować w bardzo bliskiej chwili (Spark dispatch'uje taski do executorów praktycznie równocześnie), a rozdzielczość zegara może nie wystarczyć, by je odróżnić → identyczna sekwencja liczb w dwóch partycjach.
- Ziarno z samego `os.getpid()` – PID-y mogą się powtarzać między różnymi procesami/kontenerami (każdy kontener ma własną przestrzeń PID-ów od 1).

**Rozwiązanie:** `mapPartitionsWithIndex` (w przeciwieństwie do `mapPartitions`) daje dostęp do **indeksu partycji** – liczby **gwarantowanie unikalnej** (0..9) w obrębie jednego RDD. Łącząc:
- jedno, **prawdziwie losowe** `BASE_SEED` wygenerowane **raz, na driverze**, przez `random.SystemRandom().getrandbits(64)` (korzysta z `os.urandom`, czyli z generatora kryptograficznego systemu/jądra – prawdziwa entropia, nie Mersenne Twister), z
- unikalnym `index`,

dostajemy ziarno `f"{BASE_SEED}-{index}"` (string jako seed – `random.Random` akceptuje dowolny hashowalny obiekt, nie tylko liczbę), które:
1. **Nigdy się nie powtórzy między partycjami** w jednym uruchomieniu (indeksy są różne 0..9) – rozwiązuje problem kolizji.
2. **Jest inne przy każdym uruchomieniu programu** (bo `BASE_SEED` pochodzi z prawdziwej entropii, nie ze stałej) – zapewnia, że liczby są rzeczywiście losowe między uruchomieniami, a nie zawsze tą samą sekwencją.

`random.Random()` (Mersenne Twister) jest wystarczający do *generowania* dużej liczby liczb szybko (nie musi być kryptograficznie bezpieczny – to nie jest zastosowanie kryptograficzne), ale do *zainicjowania* ziarna lepiej użyć prawdziwej entropii (`SystemRandom`), by uniknąć przewidywalności/powtarzalności między uruchomieniami.

**Ważna uwaga o `BASE_SEED`:** jest on obliczany **na poziomie modułu, na driverze**, zanim jakikolwiek kod trafi do executorów. Gdy `gen` jest serializowane (`cloudpickle`) i wysyłane do executorów, `BASE_SEED` jedzie razem z nim jako **zamknięta wartość (closure)** – czyli ta sama, jedna wylosowana liczba trafia do wszystkich partycji, a to właśnie `index` różnicuje efektywne ziarno każdej z nich.

**Alternatywa, o której warto wiedzieć:** `numpy.random.default_rng()` z `SeedSequence(entropy, spawn_key=(index,))` – NumPy ma wbudowany mechanizm zaprojektowany właśnie do bezpiecznego tworzenia niezależnych strumieni RNG dla obliczeń równoległych/rozproszonych (lepsze właściwości statystyczne niezależności niż proste `seed + offset` przy starszych generatorach). W tym zadaniu wystarcza standardowa biblioteka `random`, ale to jest "poprawna" odpowiedź na pytanie "jak zrobić to dobrze w praktyce produkcyjnej".

## 5. Zadanie 6.3 – `gen_strings.py` i `count_chars.py`: dwie aplikacje, zapis i odczyt

### Generowanie i zapis (`gen_strings.py`)
- Dokładnie ten sam mechanizm ziarna co w 6.2 (`BASE_SEED` + `index`) i z tych samych powodów – inaczej dwie partycje mogłyby wylosować identyczne stringi.
- Długość każdego stringa: `rng.randint(MIN_LEN, MAX_LEN)` – przedział **konfigurowalny** przez zmienne środowiskowe `STRING_MIN_LENGTH` / `STRING_MAX_LENGTH` ustawione w `docker-compose.yml` (domyślnie 5-20 znaków w kodzie, nadpisywane przez compose) – można je zmienić bez edycji kodu Pythona, tylko w pliku compose.
- Alfabet: `string.ascii_letters` (same litery).
- Zapis: `spark.createDataFrame(strings.map(lambda s: (s,)), "value string").write.mode("overwrite").text("/app/data/strings")`.
  - `mode("overwrite")` pozwala uruchamiać zadanie wielokrotnie bez ręcznego usuwania katalogu wynikowego (surowe `RDD.saveAsTextFile()` rzuciłoby błąd "path already exists" przy drugim uruchomieniu).
  - Zapis trafia do `/app/data/strings` **w kontenerze**, co dzięki wolumenowi `./data:/app/data` (ustawionemu identycznie w `spark-app` i `spark-worker`) ląduje fizycznie w `lab6/data/strings/` na dysku hosta.
- `time.sleep(120)` przed `spark.stop()` – Spark UI aplikacji (`localhost:4040`) **gaśnie w momencie zatrzymania `SparkContext`**. Bez tej pauzy, przy tak szybkim zadaniu, nie zdążylibyśmy wejść do UI i obejrzeć DAG/Timeline (zadanie 6.4) – aplikacja skończyłaby się, zanim przeglądarka zdążyłaby się połączyć. To rozwiązanie **do podglądu/obrony**, nie element "produkcyjny" – warto to umieć wyjaśnić, ale nie trzeba (i nie warto) tego usuwać przed obroną zadania 6.4.

### Odczyt i zliczanie znaków (`count_chars.py`)
- `sc.textFile("/app/data/strings")` – czyta wszystkie pliki `part-*` z katalogu jako RDD, gdzie **każdy element to jedna linia pliku** = jeden zapisany string (bo alfabet nie zawiera znaków nowej linii, więc nie ma ryzyka "rozjechania" danych).
- `lines.count()` – liczba stringów (akcja, zlicza elementy RDD rozproszenie).
- `lines.map(len).sum()` – dla każdej linii liczy jej długość (`map`, transformacja leniwa), a `sum()` (akcja) sumuje te długości rozproszenie na klastrze (redukcja wykonywana przez executory, nie zbieranie 1 000 000 długości do drivera i sumowanie w Pythonie).
- Tu też jest `time.sleep(120)` – z tego samego powodu co wyżej (czas na Spark UI dla tej, drugiej, aplikacji).

### Dlaczego to są faktycznie dwie osobne aplikacje
`gen_strings.py` i `count_chars.py` to dwa **osobne wywołania `spark-submit`** (dwa osobne cele w `Makefile`, uruchamiane osobno, każde tworzy własny `SparkSession`/`SparkContext` od zera). To dokładnie odpowiada treści zadania: "Stwórz aplikację Spark, która wygeneruje... zapisze... Stwórz kolejną aplikację, która wczyta...". Jedynym "mostem" między nimi jest plik na dysku (`/app/data/strings`) – żadnego innego współdzielonego stanu (np. pamięci) nie ma, bo to są naprawdę dwa niezależne procesy.

## 6. Zadanie 6.4 – Spark UI i DAG

### Dlaczego link "Application Detail UI" na `localhost:8080` (Master UI) nie działa / przekierowuje błędnie

To jest typowa, znana pułapka Sparka w Dockerze, **nie błąd w naszej konfiguracji**: Master UI generuje link do UI aplikacji na podstawie adresu, pod jakim driver *advertisuje się wewnątrz sieci klastra* – czyli wewnętrznej nazwy kontenera Docker (np. `spark-app`), widocznej i rozwiązywalnej **tylko z innych kontenerów w tej samej sieci Compose**, a nie z przeglądarki na hoście. Przeglądarka nie potrafi rozwiązać nazwy `spark-app` na adres IP, więc link 404uje/nie przekierowuje.

**Poprawne (i zalecane) obejście:** wejście bezpośrednio na `http://localhost:4040` – port jawnie zmapowany w `docker-compose.yml` dla serwisu `spark-app` (`ports: ["4040:4040"]`). To jest standardowy sposób dostępu do Spark UI aplikacji przy pracy z Dockerem lokalnie, a nie "obejście błędu" – klikanie w link z Master UI po prostu nie jest w tym środowisku wiarygodne.

(Opcjonalnie, dla porządku: dopisanie wpisu `127.0.0.1 spark-app` do `/etc/hosts` na hoście sprawiłoby, że link z Master UI też by zadziałał, bo przeglądarka rozwiązałaby `spark-app` na `localhost`. To tylko kosmetyka – nie jest wymagane do zadania.)

### Jak czytać Timeline – dwa różne widoki, różny poziom szczegółowości

W Spark UI istnieją **dwa różne wykresy typu "timeline"**, łatwo je pomylić:

1. **Zakładka "Jobs" (widok ogólny)** – pokazuje historię wszystkich jobów aplikacji jako **pojedyncze, jednokolorowe słupki** (czas trwania joba) plus znaczniki zdarzeń typu "Executor Added" (tu: 3 takie znaczniki, bo mamy 3 executory). **Na tym poziomie nie ma podziału na kolorowe fazy** – to normalne, to jest zamierzony, uproszczony widok "z lotu ptaka".
2. **Szczegóły konkretnego Stage'a (`Jobs` → klik na job → `Stages` → klik na stage, np. "Stage 0") → sekcja `Event Timeline`** – to jest widok, który dał kolorowe, równoległe paski u kolegi: tam jest **jeden pasek na każdy task** (u nas: 10 tasków, rozłożonych na 3 executorach w kilku "falach", bo tylko 3 taski mogą iść naraz przy 1 rdzeniu na workera), a każdy pasek jest **podzielony kolorami na fazy wykonania tasku** (legenda nad wykresem): Scheduler Delay, Task Deserialization Time, **Executor Computing Time**, Shuffle Read/Write Time, Result Serialization Time, Getting Result Time.

**Dlaczego u nas nawet w tym drugim widoku paski będą w większości jednym kolorem (niebieskim):** zadania 6.2/6.3 **nie wykonują żadnego shuffle'a** (nie ma `groupByKey`, `join`, `sortBy` itp. – operacje, które przemieszają dane między partycjami). Bez shuffle'a fazy "Shuffle Read Time"/"Shuffle Write Time" mają szerokość praktycznie zerową, a "Scheduler Delay"/deserializacja/serializacja są znikomo małe względem czasu liczenia. W efekcie zostaje dominujący, jeden kolor: **Executor Computing Time** – czyli realny czas liczenia (generowania liczb/stringów) na executorze. To jest *poprawny i oczekiwany* wynik, nie błąd czy coś przeoczone – po prostu nasze zadania to proste, lokalne (bez shuffle'a) obliczenia na partycji, a kolega najpewniej miał w swoim zadaniu operację wymagającą przetasowania danych (np. `groupBy`), stąd więcej kolorów.

### Jak czytać DAG dla `count_chars.py`

Wklejony przykład:
```
/app/data/strings [0]
textFile at NativeMethodAccessorImpl.java:0}
/app/data/strings [1]
textFile at NativeMethodAccessorImpl.java:0}
```
→ `PythonRDD [2] count at count_chars.py:8`

**`[0]`, `[1]`, `[2]` to identyfikatory RDD (RDD id), nie indeksy partycji!** Spark przypisuje każdemu utworzonemu RDD unikalny, rosnący numer. `sc.textFile(path)` w PySparku tworzy pod spodem **dwa** RDD na warstwie JVM:
- `[0]` – surowy odczyt plików (odpowiednik `HadoopRDD`/`FileScanRDD`) – stąd oba węzły mają w nazwie "textFile", bo wywodzą się z tego samego wywołania.
- `[1]` – `MapPartitionsRDD`, który dekoduje surowe bajty/linie do Unicode stringów.

Następnie `[2]` (`PythonRDD`) to węzeł, w którym faktycznie wykonuje się **Twój kod Pythona** (`.map(len)` oraz akcja `count()`/`sum()` z linii 8 pliku `count_chars.py`) – Spark uruchamia proces Pythona na executorze, przesyła mu dane z warstwy JVM przez `py4j`/pipe, wykonuje tam zserializowaną funkcję i odsyła wynik z powrotem do JVM.

To jest **kompletny i poprawny** DAG dla tego zadania – jeden stage (bo brak shuffle'a → brak granicy między stage'ami), dokładnie 3 węzły lineage, zakończone akcją `count`. Nic tu nie brakuje.

## 7. Jak wszystko uruchomić

Z katalogu `lab6/`. Dla tego labu **nie jest potrzebny lokalny `venv`/`uv`** – cały kod Pythona wykonuje się wewnątrz kontenerów `apache/spark:4.0.2-python3`, które już mają wgrany `pyspark`. Stąd brak `requirements.txt` w tym katalogu.

### Krok 1 – start klastra (master + 3 workery)
```bash
docker compose up -d spark-master spark-worker
docker compose ps        # sprawdzenie, że jest master + 3 workery
```
Panel mastera: [http://localhost:8080](http://localhost:8080).

### Krok 2 – zadanie 6.1: przykładowa aplikacja (wersja Sparka)
```bash
docker compose up spark-app
```
W logach konsoli zobaczysz bezpośrednio `Wersja Sparka: 4.0.2` (program sam wypisuje `spark.version` – nie trzeba przeszukiwać logów mastera/workera).

### Krok 3 – zadania 6.2 i 6.3 (przez Makefile)
```bash
make gen_doubles     # zadanie 6.2 - 10 mln losowych doubli, statystyki
make gen_strings     # zadanie 6.3 (zapis) - 1 mln losowych stringów -> lab6/data/strings/
make count_chars     # zadanie 6.3 (odczyt) - wczytanie i zliczenie znaków
```
Każda komenda to `docker compose run --rm --service-ports spark-app /app/<skrypt>.py` – nowy, jednorazowy kontener dla jednej aplikacji, z portem 4040 opublikowanym (`--service-ports`) na czas jej działania.

Podczas działania `gen_strings`/`count_chars` masz **120 sekund** (zanim skrypt wywoła `spark.stop()`), żeby otworzyć [http://localhost:4040](http://localhost:4040) i obejrzeć Jobs/Stages/DAG/Event Timeline (zadanie 6.4) – patrz sekcja 6 wyżej, co i jak tam czytać.

### Krok 4 – porządki (bezpieczne, odwracalne)
```bash
docker compose down     # zatrzymuje i usuwa kontenery master/worker/app (definicje, nie obrazy)
rm -rf data              # opcjonalnie: usuwa wygenerowane stringi (tylko ten jeden folder w lab6/)
```
`docker compose down` nie usuwa pobranego obrazu `apache/spark:4.0.2-python3` – jeśli chcesz zwolnić miejsce na dysku: `docker image rm apache/spark:4.0.2-python3` (ręcznie, świadomie, bo obraz może być używany też w innych projektach). Nic w tym labie nie instaluje niczego globalnie na komputerze i nic nie zapisuje poza katalogiem `lab6/` (folder `data/`) – cały lab jest w pełni odwracalny jednym `rm -rf lab6/data` + `docker compose down`.

## 8. Pytania kontrolne (do przygotowania na obronę)

**Czym różni się master od workera?**
Master zarządza klastrem (wie, jakie workery są dostępne, przydziela zasoby driverowi), ale **nie wykonuje** obliczeń na danych. Worker uruchamia executory, które faktycznie przetwarzają partycje danych.

**Dlaczego zamieniono `bitnami/spark:latest` na `apache/spark:4.0.2-python3`?**
Bo zadanie 6.1 wymagało konkretnego, zweryfikowanego, powtarzalnego tagu (nie `latest`). Oficjalny obraz Apache Spark z jednoznacznym tagiem wersji (`4.0.2`) i Pythona zapewnia powtarzalność i prosty, przejrzysty sposób uruchamiania ról (master/worker/driver) wprost przez `spark-class`/`spark-submit`, bez dodatkowej warstwy konwencji producenta obrazu.

**Dlaczego wszystkie trzy serwisy muszą mieć identyczny tag obrazu?**
Driver (aplikacja), master i executory muszą zgadzać się co do wersji Sparka (protokół komunikacji) i wersji Pythona (serializacja obiektów przez `cloudpickle`/`py4j` między driverem a executorami). Niezgodność wersji to częsta przyczyna trudnych do zdiagnozowania błędów w pracy rozproszonej.

**Co to jest partycja i dlaczego liczba partycji ma znaczenie?**
Partycja to fragment danych (lub, jak w 6.2/6.3, "wirtualny" zakres wygenerowany w locie) przetwarzany niezależnie przez jeden task. Liczba partycji ogranicza górną granicę równoległości - przy 10 partycjach i 3 workerach z 1 rdzeniem każdy, w danym momencie maksymalnie 3 partycje są przetwarzane naraz (reszta czeka w kolejce, w kilku "falach").

**Dlaczego `random.seed()` bez argumentu lub oparty tylko na czasie nie jest bezpieczny w obliczeniach rozproszonych?**
Bo wiele partycji może wykonać się w bardzo bliskich momentach w czasie, więc oparcie ziarna tylko o zegar systemowy niesie realne ryzyko, że dwie partycje dostaną to samo ziarno i wygenerują identyczne "losowe" sekwencje. Rozwiązanie użyte w tym labie: unikalny `index` (z `mapPartitionsWithIndex`) + jedno prawdziwie losowe `BASE_SEED` wygenerowane raz na driverze (`random.SystemRandom().getrandbits(64)`), połączone jako `f"{BASE_SEED}-{index}"`.

**Czym różni się `map` od `mapPartitions`/`mapPartitionsWithIndex`?**
`map` wywołuje funkcję dla **każdego elementu** osobno. `mapPartitions` wywołuje funkcję **raz na partycję**, dostając cały iterator elementów tej partycji - pozwala to na operacje "per-partycja" (np. jedno ziarno RNG na partycję, jedno połączenie do bazy na partycję zamiast per-element). `mapPartitionsWithIndex` dodatkowo przekazuje **indeks** partycji.

**Co robi `spark-submit` i czemu nie trzeba w kodzie wołać `.master(...)`?**
`spark-submit --master <url> skrypt.py` uruchamia skrypt jako klienta/driver, od razu ustawiając konfigurację `spark.master` na poziomie uruchomienia procesu (jako property systemowe JVM). `SparkSession.builder.getOrCreate()` odczytuje tę konfigurację automatycznie, więc nie trzeba (i nie warto) tego duplikować w kodzie Pythona.

**Dlaczego `spark-worker` musi też mieć zamontowany wolumen `./data:/app/data`?**
Zapis (`write.text`) i odczyt (`textFile`) na lokalnym systemie plików wykonują **executory** (fizycznie, per partycja), nie driver. Jeśli workery nie widziałyby tej samej, współdzielonej ścieżki co driver, zapisywałyby pliki "w nicość" wewnątrz własnych, efemerycznych kontenerów, niewidoczną ani dla drivera, ani dla hosta.

**Czym różni się `docker compose up` od `docker compose run`, i czemu w Makefile jest `--service-ports`?**
`up` startuje serwis zdefiniowany w compose zgodnie z jego pełną konfiguracją (w tym portami). `run` tworzy nowy, jednorazowy kontener na bazie definicji serwisu, ale **domyślnie nie publikuje portów** z sekcji `ports:` - stąd `--service-ports`, żeby port `4040` (Spark UI aplikacji) był faktycznie dostępny z hosta przy uruchomieniu przez `make`.

**Dlaczego link "Application Detail UI" w Master UI (`:8080`) nie działa, a `localhost:4040` działa?**
Master UI generuje link na podstawie adresu, pod jakim driver advertisuje się *wewnątrz sieci Docker* (np. nazwa kontenera `spark-app`) - adresu nierozwiązywalnego z przeglądarki na hoście. `localhost:4040` działa, bo ten port jest jawnie zmapowany na hosta w `docker-compose.yml`.

**Co pokazuje DAG w Spark UI i dlaczego dla `count_chars.py` jest tylko jeden stage?**
DAG pokazuje graf zależności (lineage) transformacji RDD w ramach joba; liczby w nawiasach kwadratowych to identyfikatory RDD, nie partycje. Granica między stage'ami powstaje tylko przy operacjach wymagających **shuffle'u** (przemieszania danych między partycjami, np. `groupByKey`, `join`). Zadania 6.2/6.3 nie robią shuffle'u, więc ich DAG to zawsze jeden stage.

**Dlaczego timeline w zakładce "Jobs" jest jednokolorowy, a u kolegi widział wielokolorowe, równoległe paski?**
To są dwa różne widoki: "Jobs" pokazuje jeden, jednolity słupek na job (czas trwania + znaczniki executorów). Kolorowy podział na fazy (scheduler delay, deserializacja, czas liczenia, shuffle read/write, serializacja) jest widoczny dopiero w `Event Timeline` wewnątrz szczegółów konkretnego Stage'a, z jednym paskiem na task. U nas nawet tam dominuje jeden kolor (czas liczenia), bo nasze zadania nie wykonują shuffle'u - kolega najpewniej miał operację z przetasowaniem danych.

**Co to jest `time.sleep(120)` w `gen_strings.py`/`count_chars.py` i czy to "dobra praktyka"?**
To nie jest dobra praktyka produkcyjna - to świadomy, tymczasowy zabieg na potrzeby zadania 6.4, żeby `SparkContext` (a wraz z nim Spark UI na porcie 4040) nie zniknął natychmiast po zakończeniu bardzo szybkiego zadania, zanim zdąży się obejrzeć DAG/Timeline w przeglądarce. W prawdziwej aplikacji batchowej by się tego nie robiło (ewentualnie użyłoby się Spark History Servera do podglądu UI po zakończeniu aplikacji).
