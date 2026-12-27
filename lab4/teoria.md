# Teoria i uzasadnienie rozwiązań – Lab 4 (wątki, procesy, GIL)

Ten plik to notatki "do obrony" listy – teoria potrzebna do zrozumienia zadań oraz wyjaśnienie, czemu rozwiązania wyglądają tak, a nie inaczej. Kod jest celowo minimalny: jeden wspólny wzór matematyczny (suma ważona → współczynniki regresji) wykorzystany we wszystkich czterech implementacjach, `concurrent.futures` zamiast ręcznego zarządzania wątkami/procesami (mniej miejsc na błąd), i tylko jeden, parametryzowany `Dockerfile` w zadaniu 4.4 (zamiast 3–4 osobnych).

**Czy wszystko robimy w Dockerze?** Nie – **tylko zadanie 4.4**. Zadania 4.1–4.3 uruchamiasz lokalnie, w jednym środowisku wirtualnym (Twoim python/numpy). Docker pojawia się wyłącznie w 4.4, bo to tam treść zadania wprost wymaga porównania **kilku wersji Pythona** (3.10/3.11/3.12/3.13) – a to jest dokładnie to, do czego kontenery się nadają: każdy kontener to inna, w pełni izolowana wersja interpretera i zależności, bez instalowania czterech Pythonów na własnym komputerze i podmieniania ich ręcznie.

---

## 1. GIL, wątki i procesy – teoria ogólna

- **GIL (Global Interpreter Lock)** – globalny mutex w CPythonie (referencyjnej implementacji Pythona), który gwarantuje, że **w danym momencie tylko jeden wątek wykonuje bajtkod Pythona**. Istnieje, bo CPython zarządza pamięcią przez *refcounting* (licznik referencji w każdym obiekcie) – bez blokady dwa wątki mogłyby jednocześnie zmieniać ten licznik i uszkodzić go (race condition), prowadząc do wycieków pamięci lub przedwczesnego zwolnienia obiektu.
- **Konsekwencja dla zrównoleglania w Pythonie**:
  - Kod **CPU-bound** (dużo obliczeń czysto w Pythonie, jak nasze sumowanie w `lr_seq`/`lr_thread`) **nie zyskuje** na wielowątkowości – wątki i tak czekają w kolejce po GIL, więc efektywnie wykonują się sekwencyjnie (plus narzut na przełączanie kontekstu między wątkami).
  - Kod **I/O-bound** (czekanie na sieć, dysk) zyskuje na wątkach, bo oczekujący na I/O wątek **zwalnia GIL**, inny może wtedy działać.
  - Operacje w bibliotekach natywnych (NumPy, operacje na plikach) też **zwalniają GIL** na czas wykonania kodu w C, więc wątki wywołujące głównie takie funkcje mogą się realnie zrównoleglić.
  - Jedyny sposób na prawdziwe zrównoleglenie czystego kodu Python na wielu rdzeniach to **procesy** – każdy proces ma własny interpreter i własny GIL.
- **Procesy vs wątki – koszt i model pamięci**:
  - **Wątek**: tworzony w ramach tego samego procesu, dzieli przestrzeń pamięci (zmienne globalne, obiekty) z innymi wątkami. Tworzenie jest szybkie (nie trzeba kopiować przestrzeni adresowej).
  - **Proces**: osobna przestrzeń pamięci, osobny interpreter. Tworzenie wymaga interakcji z jądrem systemu (więcej pracy niż przy wątku) – na macOS/Windows (metoda `spawn`) oznacza to odpalenie **nowego interpretera Pythona od zera** i zaimportowanie modułu z workerem, co jest wyraźnie wolniejsze niż start wątku. Dodatkowo komunikacja między procesami (przekazanie danych, odebranie wyniku) wymaga **serializacji** (pickle) i przesłania przez IPC (pipe/socket) – to kolejny narzut, którego wątki (dzielące pamięć) nie mają.
  - To tłumaczy, czemu w eksperymentach (zad. 4.3) wersja procesowa bywa **wolniejsza** od sekwencyjnej dla małych/średnich zbiorów danych – narzut na start procesów i przesłanie danych może być większy niż zysk z realnego zrównoleglenia prostego sumowania.

---

## 2. Zadanie 4.1 – generowanie danych (`scripts/generate_data.py`)

### Co i czemu

- `generate_data(num_samples)` losuje `X` z rozkładu jednostajnego (`random.uniform`) z zakresu `(-100, 100)`, a `y = 2*x + 5 + szum_gaussowski`. Zaszumienie (`random.gauss(0, 1.0)`) jest ważne – bez niego punkty leżałyby idealnie na jednej prostej i regresja byłaby trywialna (błąd dopasowania = 0), a chcemy realistyczny, ale wciąż liniowy, zbiór danych.
- Dane zapisywane są jako **pickle** (`(X, y)` – para list) do pliku `<num-samples>.pkl`. Pickle, a nie np. CSV, bo: (a) zadanie dopuszcza "inne rozszerzenie", (b) pickle zachowuje natywne typy Pythona bez parsowania tekstu przy wczytaniu (szybciej, bez konwersji string→float), (c) wszystkie cztery implementacje regresji operują na `List[float]`, więc nie trzeba niczego konwertować po wczytaniu.
- `os.makedirs(out_dir, exist_ok=True)` – tworzy katalog wyjściowy, jeśli nie istnieje (bez tego `open(..., "wb")` wyrzuciłby błąd przy nieistniejącym katalogu).

### Pytania, które mogą się pojawić

- *Czemu rozkład jednostajny dla X, a nie np. normalny?* – nie ma to znaczenia dla regresji liniowej (metoda najmniejszych kwadratów nie zakłada żadnego rozkładu X), jednostajny po prostu równomiernie "pokrywa" zadany zakres.
- *Czemu `pickle`, a nie JSON/CSV?* – JSON/CSV wymagałyby serializacji do tekstu i parsowania przy odczycie (dodatkowy narzut czasowy niezwiązany z tym, co mierzymy w zad. 4.3), a pickle zapisuje/odczytuje obiekty Pythona bezpośrednio.

---

## 3. Zadanie 4.2 – cztery implementacje regresji liniowej

### Wspólny rdzeń matematyczny (`lr/base.py`)

Dla prostej regresji liniowej $y = b_0 + b_1 x$ metoda najmniejszych kwadratów ma **rozwiązanie w postaci zamkniętej** (closed-form), bez iteracyjnej optymalizacji (bez gradientu, bez uczenia):

$$b_1 = \frac{n \sum x_iy_i - \sum x_i \sum y_i}{n \sum x_i^2 - (\sum x_i)^2}, \qquad b_0 = \frac{\sum y_i - b_1 \sum x_i}{n}$$

Do policzenia tego wzoru potrzeba tylko **pięciu sum**: $n, \sum x_i, \sum y_i, \sum x_iy_i, \sum x_i^2$. To jest kluczowa obserwacja całego zadania:

> **Suma jest przemienna i łączna** – sumę można policzyć "po kawałkach" (np. po batchach danych) i zsumować wyniki częściowe – otrzymamy ten sam wynik, co licząc sumę na całości za jednym razem.

Dlatego `base.py` definiuje dwie wspólne funkcje: `partial_sums(X, y)` (liczy tych pięć sum dla **fragmentu** danych) i `coef_from_sums(...)` (przelicza sumy na $b_0, b_1$). Wszystkie 4 implementacje używają tego samego wzoru – różnią się tylko **tym, jak i gdzie liczone są sumy częściowe**. To jest właśnie ten sam schemat, na którym działa MapReduce: *map* (policz sumy częściowe na fragmencie), *reduce* (zsumuj fragmenty, policz wynik końcowy).

### `lr_seq.py` – referencja

Jedna, sekwencyjna pętla w czystym Pythonie (generator w `sum(...)`), bez żadnej biblioteki numerycznej. To jest metoda odniesienia – każda inna implementacja powinna dawać **identyczny** wynik liczbowy (bo to ten sam wzór matematyczny), różnić się może tylko **czasem wykonania**.

### `lr_np.py` – NumPy

Te same pięć sum, ale liczone na `np.ndarray`. NumPy jest szybszy, bo:
- operacje wektorowe wykonują się w **skompilowanym kodzie C** (bez narzutu interpretera Pythona na każdą iterację pętli),
- wykorzystują **SIMD** (jedna instrukcja procesora operuje na wielu liczbach naraz),
- dane leżą w **ciągłym, jednorodnym blocie pamięci** (lepsze wykorzystanie cache procesora) – w przeciwieństwie do listy Pythona, która jest listą wskaźników do osobnych obiektów `PyFloat`.

**Szczegół, o który łatwo się potknąć:** `sum_x`/`sum_y` liczymy przez `.sum()`, ale `sum_xy`/`sum_xx` przez **`np.dot(x, y)`/`np.dot(x, x)`**, a nie `(x * y).sum()`. `x * y` policzone osobno tworzy **tymczasową tablicę** o rozmiarze n – trzeba ją zapisać do pamięci (jedno przejście), a potem jeszcze raz przejść po niej, żeby zsumować. `np.dot` (iloczyn skalarny, operacja BLAS Level 1) liczy sumę iloczynów "w locie", bez materializowania tablicy pośredniej – jedno przejście po pamięci i jedna alokacja mniej. Dla dużych `n` to wymierna różnica (mniejszy ruch w pamięci), a przy tej skali operacji (proste redukcje 1-D) to właśnie tego typu szczegóły decydują o tym, czy przyspieszenie względem czystego Pythona jest "spore" czy "umiarkowane" – nie sama obecność słowa `numpy` w kodzie.

### `lr_thread.py` i `lr_proc.py` – podział na batche

Obie implementacje:
1. Dzielą `X, y` na `num_workers` kawałków (`chunk_size = ceil(n / num_workers)`),
2. każdy kawałek liczy `base.partial_sums(...)` **równolegle** (wątek / proces),
3. wyniki częściowe są sumowane (`zip(*partials)` + `sum(...)`) i przeliczane na $b_0, b_1$.

Użyto `concurrent.futures.ThreadPoolExecutor` / `ProcessPoolExecutor` (a nie "gołego" `threading.Thread`/`multiprocessing.Process`) – to prostszy, mniej podatny na błędy interfejs:
- `executor.map(fn, chunks)` sam zbiera wyniki **w oryginalnej kolejności**, nie trzeba ręcznie tworzyć listy wynikowej indeksowanej przez workery ani pilnować, który wątek pisze do którego miejsca,
- `with ... as executor:` gwarantuje poprawne zamknięcie poola i doczekanie się wszystkich workerów (odpowiednik `thread.join()` / `process.join()` dla każdego z nich, zrobione automatycznie),
- wyjątek zgłoszony w workerze jest automatycznie "przeniesiony" i podniesiony w wątku głównym przy odebraniu wyniku (przy ręcznym `threading.Thread` trzeba by to zaimplementować samemu).

**Ważny szczegół implementacyjny – `_partial_sums_chunk` w `lr_proc.py` jest funkcją na poziomie modułu, nie lambdą/metodą.** `ProcessPoolExecutor` musi **zserializować (pickle)** funkcję i argumenty, żeby przesłać je do procesu potomnego. Pickle nie umie serializować lambd ani domknięć (closures) – stąd osobna, nazwana funkcja na poziomie modułu (coś, co pickle może znaleźć po pełnej ścieżce importu `lr.lr_proc._partial_sums_chunk`). W `lr_thread.py` lambda działa bez problemu, bo wątki **dzielą pamięć procesu** – nic nie trzeba serializować.

**Dlaczego `if __name__ == "__main__":` w skryptach jest istotne przy `ProcessPoolExecutor`** – na macOS/Windows nowe procesy tworzone są metodą `spawn`: od zera odpalają nowy interpreter i **importują moduł główny** (`__main__`), żeby znaleźć funkcję-workera. Gdyby kod odpalający eksperymenty nie był owinięty w `if __name__ == "__main__":`, każdy nowy proces próbowałby **od nowa wykonać cały skrypt** (łącznie z tworzeniem kolejnych procesów) – stąd ten idiom jest obowiązkowy, a nie kosmetyczny.

### Jak sprawdzić poprawność

Testy w `tests/test_lr.py` sprawdzają, że dla tych samych danych wejściowych wszystkie 4 implementacje dają identyczne (z dokładnością do błędu numerycznego) współczynniki $b_0, b_1$ oraz błąd dopasowania – to potwierdza, że podział na batche i agregacja sum nie zmienia wyniku matematycznego, tylko sposób jego liczenia.

---

## 4. Zadanie 4.3 – pomiar czasu i wykresy (`scripts/run_experiments.py`)

### Decyzje projektowe

- **`time.perf_counter()`, a nie `time.time()`** – `perf_counter` to zegar monotoniczny o najwyższej dostępnej rozdzielczości, dedykowany do pomiaru *czasu trwania* (nie "czasu zegarowego"). `time.time()` może się przesunąć (np. synchronizacja NTP, zmiana strefy czasowej) i zepsuć pomiar różnicy.
- **Kilka powtórzeń (`NUM_REPEATS = 3`) i uśrednianie** – pierwsze wywołanie w nowym procesie bywa wolniejsze (np. "rozgrzanie" cache procesora, lazy-importy), a czas wykonania zawsze ma szum (inne procesy w systemie, harmonogram OS) – jeden pomiar nie jest wiarygodny, uśrednienie kilku ogranicza wpływ przypadkowych wahań.
- **Mierzymy tylko `fit()`**, nie samo tworzenie modelu czy `predict()` – to jedyna metoda, której różne implementacje faktycznie dotyczą; reszta (np. `__init__`) jest identyczna we wszystkich wariantach i nie wpływa na porównanie.
- **`WORKER_COUNTS = [1, 2, 4, 8]`** – do wykresu skalowania (`scaling.png`): pokazuje, jak rośnie/maleje czas `fit()` wraz z liczbą wątków/procesów, dla **największego** wygenerowanego zbioru (tam różnice są najbardziej widoczne).
- **Skala logarytmiczna na `comparison.png`** – różnice między czystym Pythonem a NumPy bywają rzędu 10–100×, w skali liniowej słabsze metody byłyby "przyklejone do zera" i nieczytelne.
- **Wynik zapisywany też jako surowy JSON (`time_measurements.json`)** – wykresy pokazują tylko średnie, ale surowe pomiary (wszystkie powtórzenia) warto mieć zachowane, np. do policzenia odchylenia standardowego albo ponownego narysowania wykresu inną metodą bez powtarzania eksperymentu.

### Czego można się spodziewać (do obrony wyników)

- **NumPy jest zwykle szybszy, ale nie zawsze i nie dramatycznie – to też warto umieć wyjaśnić, nie tylko "pochwalić się" przyspieszeniem.** Na realnych pomiarach (patrz `data/results/.../time_measurements.json`) `numpy` wygrywa z `sequential` konsekwentnie dla większych zbiorów (n=100 000, n=10 000 000 – przyspieszenie ok. 1.2–1.7×), ale dla najmniejszego zbioru (n=1000) bywa **równy albo wolniejszy** od czystego Pythona. Dwa powody:
  - **Narzut na małych danych** – każde wywołanie `fit()` w `lr_np.py` konwertuje listę Pythona na `ndarray` (`np.asarray`) i dysponuje kilka ufunc-ów; ten koszt jest w dużej mierze stały (niezależny od n) i przy 1000 elementach bywa porównywalny z czasem samego liczenia sum w pętli Pythona. Próg, od którego wektoryzacja faktycznie się opłaca, zależy od tego, jak "lekka" jest operacja na element – tu jest to zwykła suma, więc próg jest relatywnie wysoki.
  - **Umiarkowane (nie ekstremalne) przyspieszenie nawet dla dużych n** – duże przyspieszenia NumPy (10–100×) są typowe dla operacji compute-bound (np. mnożenie macierz–macierz, gdzie dominuje SIMD/BLAS). Tu liczymy tylko proste redukcje (`sum_x`, `sum_y`, `sum_xy`, `sum_xx`) na wektorach 1-D, podczas gdy `lr_seq.py` liczy to samo jednym strumieniowym generatorem, bez żadnych tablic tymczasowych – nawet po użyciu `np.dot` (patrz wyżej) zamiast `(x*y).sum()` w `lr_np.py`, przewaga NumPy nad czystym Pythonem dla tak "lekkiej" operacji jest realna, ale skromna, a nie efektem w stylu "wektoryzacja = zawsze rząd wielkości szybciej".
  - *Pomiary w `data/results/` z przed zmiany `(x*y).sum()` → `np.dot(x, y)` są nadal poprawne jako ilustracja powyższych zjawisk, ale są z wersji sprzed tej optymalizacji – jeśli chcesz zobaczyć efekt samej zmiany, trzeba ponownie odpalić `run_experiments.py`/`run_all.sh`.*
  - Jeśli na wykresie `comparison.png`/w `analysis.ipynb` widzisz pojedynczy punkt łamiący ten trend (np. dla jednej konkretnej wersji Pythona numpy wygląda wyraźnie wolniej niż dla sąsiednich rozmiarów danych) – to najpewniej szum pomiarowy, bo `NUM_REPEATS = 3` w `run_experiments.py` to mało powtórzeń; zwiększenie tej wartości (np. do 7–10) i ponowne odpalenie `run_all.sh` dałoby stabilniejszy obraz.
- **Dla małych/średnich zbiorów `threads`/`processes` bywają wolniejsze niż `sequential`** – narzut na stworzenie poola wątków/procesów i scalenie wyników jest większy niż zysk z równoległego liczenia pięciu prostych sum. To nie jest błąd implementacji, to zjawisko inherentne dla tak "lekkiego" zadania (mało obliczeń na bajt przesłanych danych).
- **`threads` nie przyspiesza realnie dla dużej liczby wątków** – bo sumowanie w Pythonie jest CPU-bound, a GIL serializuje wykonanie bajtkodu (p. sekcja 1). Wzrost liczby wątków głównie zwiększa narzut na przełączanie kontekstu.
- **`processes` może zacząć wygrywać z `sequential` tylko dla bardzo dużych zbiorów** – tam koszt serializacji/startu procesów staje się relatywnie mały wobec czasu samego liczenia sum.
- **Wpływ liczby wątków BLAS na wariant `numpy` jest tu prawdopodobnie znikomy** – `OMP_NUM_THREADS`/`OPENBLAS_NUM_THREADS` kontrolują wewnętrzne wielowątkowanie bibliotek BLAS, które przede wszystkim przyspiesza operacje **Level 2/3 BLAS** (mnożenie macierz–wektor, macierz–macierz, rozkłady). Nasza implementacja `lr_np.py` liczy tylko proste redukcje (`.sum()`, mnożenie element-po-elemencie) na wektorach 1-D – to zwykle pojedynczy, sekwencyjny podprogram C w NumPy, niekorzystający z wielowątkowego BLAS-a. **To jest świadomy, wartościowy wniosek z eksperymentu w Dockerze**: mierzymy to (bo zadanie o to prosi), ale oczekujemy *płaskiej* linii czasu dla `numpy` niezależnie od liczby wątków BLAS – i umiemy to wyjaśnić, zamiast bezkrytycznie twierdzić, że "więcej wątków BLAS = szybciej".

---

## 5. Zadanie 4.4 – wiele wersji Pythona w Dockerze (`Dockerfile`, `run_all.sh`)

### Dlaczego jeden `Dockerfile`, a nie cztery

`ARG PYTHON_VERSION` + `ARG NUMPY_VERSION` + `ARG MATPLOTLIB_VERSION` pozwalają zbudować **ten sam** obraz z inną wersją Pythona/zależności, bez duplikowania pliku:
```bash
docker build --build-arg PYTHON_VERSION=3.12 --build-arg NUMPY_VERSION=1.26.4 -t lab4-py3.12 .
```
To mniej plików do utrzymania i mniejsze ryzyko, że wersje "rozjedą się" przez literówkę w jednej z kopii.

- **`ARG PYTHON_VERSION` zadeklarowane *przed* `FROM`** – to konieczne, bo `FROM python:${PYTHON_VERSION}-slim` używa tej zmiennej już przy wybieraniu obrazu bazowego, czyli zanim "zaczyna się" główny etap builda. Taki `ARG` **jest widoczny tylko w linii `FROM`** – żeby użyć go (albo kolejnych ARG-ów) w `RUN` dalej w pliku, trzeba je zadeklarować **jeszcze raz po `FROM`** (co widać w pliku – `NUMPY_VERSION`/`MATPLOTLIB_VERSION` są zadeklarowane po `FROM`).
- **`python:X.Y-slim` jako obraz bazowy** – zawiera tylko Pythona i minimalny Debian, bez zbędnych narzędzi (w porównaniu do pełnego `python:X.Y`, które dociąga sporo pakietów systemowych niepotrzebnych do uruchomienia skryptów). Zgodnie z zasadą "jak najmniej w obrazie" – mniej warstw, mniejszy rozmiar, mniejsza powierzchnia podatności.
- **Różne wersje NumPy/Matplotlib per wersja Pythona** – to, o czym ostrzega treść zadania: pakiety binarne (`wheel`) są budowane dla konkretnych wersji CPythona (np. `cp310`, `cp313`). `numpy==1.26.4` nie ma wheela dla Pythona 3.13 (trzeba numpy ≥ 2.1), więc **dla 3.13 trzeba użyć nowszej wersji** – stąd mapowanie wersja-Pythona → wersja-NumPy/Matplotlib w `run_all.sh` (tablica `PY_DEP_TRIPLETS`). *Uwaga*: te konkretne numery wersji mogą z czasem się zmienić (nowe wydania); jeśli `pip install` w kontenerze się nie powiedzie przy budowaniu obrazu, to zwykle znak, że dla danej wersji Pythona trzeba podbić numer wersji w tablicy.
- **`ENTRYPOINT ["python3"]`** – obraz jest "wywoływalny" jak sam interpreter: `docker run <obraz> scripts/generate_data.py --num-samples 1000 --out-dir data/datasets` odpowiada lokalnemu `python3 scripts/generate_data.py ...`. Dzięki temu ten sam obraz służy i do generowania danych, i do uruchamiania eksperymentów – wystarczy podać inny skrypt jako argument.
- **Wolumen `-v "$DATA_ROOT:/app/data"`** – jedyny sposób, żeby wyniki (dane, JSON, wykresy PNG) "wyszły" z efemerycznego kontenera (`--rm` usuwa kontener po zakończeniu) na dysk hosta, do katalogu `lab4/data/`, gdzie `run_experiments.py` i tak domyślnie zapisuje swoje wyniki.
- **`.dockerignore` wyklucza `pyproject.toml`, `uv.lock`, `.venv/`, `.python-version`** – te pliki tworzy `uv` dla *Twojego lokalnego* środowiska (venv na jedną konkretną wersję Pythona, np. 3.12). `uv init` ustawia w `pyproject.toml` `requires-python = ">=3.12"` i przypina dokładne wersje NumPy/Matplotlib. `Dockerfile` robi `COPY . /app`, więc bez wykluczenia ten plik trafiłby do obrazu – a przy `pip install -e .` pip **preferuje `pyproject.toml` nad `setup.py`**, jeśli oba są obecne. Dla kontenera z Pythonem 3.10/3.11 `requires-python>=3.12` powoduje błąd instalacji (`Package 'lab4' requires a different Python`), a dla Pythona 3.13 zahardkodowana wersja `numpy==1.26.4` w `pyproject.toml` nadpisałaby wersję `2.1.3` wybraną przez `--build-arg` (a 1.26.4 nie ma wheela dla 3.13). Dlatego pakietowanie **w obrazie Dockera** ma się opierać wyłącznie na `setup.py` (bez pinów wersji Pythona/zależności) – to jedyny plik opisujący pakiet `lr`, który faktycznie wchodzi do kontenera; `pyproject.toml` zostaje tylko lokalnym narzędziem `uv` do pracy nad zadaniami 4.1–4.3.
- **Zmienne `OMP_NUM_THREADS` / `OPENBLAS_NUM_THREADS` / `MKL_NUM_THREADS`** ustawiane jako `-e` przy `docker run` (nie w Dockerfile) – to zmienne **środowiskowe runtime**, nie trzeba przebudowywać obrazu, żeby zmienić liczbę wątków BLAS między przebiegami; `run_all.sh` odpala dwa przebiegi na wersję Pythona: z `blas_threads=1` i z `blas_threads=<liczba rdzeni hosta>`.

### Bezpieczeństwo / "żeby nic nie zaśmiecić"

- `run_all.sh` ma `set -euo pipefail` (przerywa się na pierwszym błędzie, nie "jedzie dalej" po nieudanym kroku) i `cd "$(dirname "$0")"` (zawsze działa względem katalogu `lab4/`, niezależnie skąd go odpalisz).
- Skrypt **nie dotyka niczego poza `lab4/`** (dane trafiają do `lab4/data/`) i lokalnym rejestrem obrazów Dockera. Nic nie jest wysyłane do internetu (poza standardowym `docker build` pobierającym bazowe obrazy `python:*-slim` z Docker Hub) i nic nie nadpisuje Twoich innych projektów.
- Wszystko, co powstaje, jest **łatwo i w pełni odwracalne**:
  - dane/wykresy: `rm -rf lab4/data`,
  - obrazy Dockera: `docker rmi lab4-py3.10 lab4-py3.11 lab4-py3.12 lab4-py3.13` (albo `docker image prune` dla wszystkich nieużywanych obrazów).
- Kontenery startują z `--rm`, więc nie zostają "wisieć" w `docker ps -a` po zakończeniu.

---

## 6. Zbiorcze porównanie wyników (`analysis.ipynb`)

Każde uruchomienie `run_experiments.py` (lokalnie albo w którymś z kontenerów) zapisuje surowe pomiary do osobnego `time_measurements.json` (`data/time_measurements.json` dla uruchomienia lokalnego, `data/results/py<wersja>/blas<N>/time_measurements.json` dla każdej kombinacji z `run_all.sh`). To dobrze dla pojedynczego przebiegu, ale źle do porównywania *między* przebiegami – każdy wykres PNG z `run_experiments.py` dotyczy tylko jednej kombinacji wersja Pythona × BLAS.

`analysis.ipynb` rozwiązuje to w jednym miejscu:
- przechodzi po wszystkich plikach `time_measurements.json` (wzorzec ścieżki `data/results/py*/blas*/...` + opcjonalnie lokalny `data/time_measurements.json`),
- spłaszcza je do jednej "długiej" tabeli (`pandas.DataFrame`: jeden wiersz = jedno powtórzenie pomiaru, z kolumnami `python_version`, `blas_threads`, `dataset_size`, `method`, `time_s`),
- z tej jednej tabeli generuje serię wykresów: porównanie metod, skalowanie wątki/procesy, wpływ wersji Pythona, wpływ liczby wątków BLAS – bez pisania od nowa kodu wczytującego JSON dla każdego porównania.

**Dlaczego długa tabela (`pandas`), a nie ręczne zagnieżdżone słowniki** – porównania w tym zadaniu to w istocie grupowanie i uśrednianie po różnych kombinacjach kolumn (np. "czas vs metoda, dla ustalonej wersji Pythona" albo "czas vs wersja Pythona, dla ustalonej metody") – to dokładnie to, do czego służy `groupby()` w pandas; robienie tego ręcznie na zagnieżdżonych słownikach (jak w surowym JSON-ie) wymagałoby osobnej pętli dla każdego nowego porównania. `pandas` jest tu jedyną nową zależnością (`requirements-notebook.txt`) – nie dotyka to `requirements.txt` używanego w Dockerze (eksperymenty same w sobie nadal nie potrzebują `pandas`), żeby nie komplikować obrazów z zadania 4.4 czymś niepotrzebnym do samego pomiaru czasu.

---

## 7. Antycypowane pytania prowadzącego (szybki Q&A)

- *Czemu wątki w CPythonie nie przyspieszają obliczeń CPU-bound?* – GIL (sekcja 1): tylko jeden wątek na raz wykonuje bajtkod Pythona.
- *Czemu więc w ogóle używać wątków w Pythonie?* – do zadań I/O-bound (sieć, dysk) albo gdy większość czasu spędzana jest w kodzie natywnym (C), który zwalnia GIL – np. operacje NumPy, zapis/odczyt plików.
- *Czym różni się `multiprocessing.Process` od `ProcessPoolExecutor`?* – `ProcessPoolExecutor` (z `concurrent.futures`) to wygodniejsza warstwa nad tym samym mechanizmem co `multiprocessing` – zarządza poolem procesów, kolejkuje zadania, automatycznie zbiera wyniki i propaguje wyjątki; `multiprocessing.Process`/`Pool` to niżej poziomowe API, na którym `ProcessPoolExecutor` jest zbudowany.
- *Czemu funkcja dla procesów (`_partial_sums_chunk`) nie może być lambdą?* – pickle (używany do przesłania zadania do procesu potomnego) nie umie serializować lambd/domknięć, tylko obiekty dostępne "po nazwie" z poziomu modułu.
- *Co by się stało, gdyby zabrakło `if __name__ == "__main__":` przy użyciu `ProcessPoolExecutor` na macOS/Windows?* – metoda `spawn` ponownie importuje moduł główny w każdym nowym procesie; bez tej ochrony kod uruchamiający eksperyment wykonałby się od nowa w każdym procesie potomnym (nieskończona/wybuchająca rekurencja procesów).
- *Czemu podział danych na batche nie zmienia wyniku regresji?* – bo wzór zamknięty (closed-form) korzysta tylko z sum ($\sum x$, $\sum y$, $\sum xy$, $\sum x^2$), a suma jest przemienna i łączna – sumę częściowych sum da się policzyć w dowolnej kolejności i dowolnym podziale, wynik jest identyczny.
- *Dlaczego wersja procesowa bywa wolniejsza od sekwencyjnej mimo "prawdziwej" równoległości?* – koszt stworzenia procesów i serializacji danych/wyników (pickle + IPC) jest tu większy niż ilość "realnej" pracy do zrównoleglenia (same sumy są liczone bardzo szybko).
- *Czemu NumPy jest szybszy, mimo że działa na jednym wątku (jeden proces, GIL)?* – przyspieszenie nie pochodzi z wielowątkowości, a z wektoryzacji: operacje wykonują się w skompilowanym kodzie C, z SIMD i ciągłym układem danych w pamięci (bez narzutu interpretera na każdy element).
- *Co to są wątki BLAS i czemu w tym zadaniu nie widać ich wpływu?* – BLAS (Basic Linear Algebra Subprograms) to biblioteka niskopoziomowych operacji na wektorach/macierzach (np. OpenBLAS, MKL), z której korzysta NumPy przy operacjach takich jak mnożenie macierz–macierz. Wielowątkowość BLAS przyspiesza głównie te "ciężkie" operacje (Level 2/3) – nasza regresja liczy tylko proste sumy/redukcje 1-D, które zwykle nie są wielowątkowane przez BLAS, stąd oczekiwany brak wyraźnego wpływu `OMP_NUM_THREADS`.
- *Czemu w Dockerze testujemy kilka wersji Pythona, a nie tylko eksperymenty?* – bo wydajność wątków/procesów/NumPy może się różnić między wersjami Pythona (np. zmiany w GIL, optymalizacje interpretera) i między wersjami bibliotek – kontener daje czyste, odtwarzalne, izolowane środowisko dla każdej kombinacji, bez instalowania czterech Pythonów lokalnie i ręcznego przełączania między nimi.
- *Czemu `ARG` trzeba czasem deklarować dwa razy (przed i po `FROM`)?* – `ARG` przed `FROM` żyje tylko do momentu wyboru obrazu bazowego; żeby użyć tej (lub kolejnej) zmiennej budowania w instrukcjach **po** `FROM` (np. w `RUN`), trzeba ją (ponownie) zadeklarować w nowym etapie.

---

## 8. Jak uruchomić każde zadanie

### Przygotowanie środowiska (wspólne dla zadań 4.1–4.3, bez Dockera)

```bash
cd lab4

# środowisko wirtualne (przykład z uv, możesz też użyć python3 -m venv)
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt   # numpy, matplotlib
uv pip install -e .                  # instaluje pakiet "lr" w trybie edytowalnym
uv pip install pytest
```

### Zadanie 4.1 – generowanie danych

```bash
python3 scripts/generate_data.py --num-samples 1000 --out-dir data/datasets
# -> data/datasets/1000.pkl
```

### Zadanie 4.2 – testy poprawności 4 implementacji regresji

```bash
pytest -s tests/
```
(powinny przejść wszystkie 4 testy – `test_seq_impl`, `test_numpy_impl`, `test_threads_impl`, `test_proc_impl` – ze zgodnymi wynikami).

### Zadanie 4.3 – eksperymenty czasowe i wykresy

```bash
# najpierw wygeneruj kilka zbiorów różnej wielkości
python3 scripts/generate_data.py --num-samples 1000 --out-dir data/datasets
python3 scripts/generate_data.py --num-samples 10000 --out-dir data/datasets
python3 scripts/generate_data.py --num-samples 100000 --out-dir data/datasets

# uruchom eksperymenty (wyniki domyślnie w data/)
python3 scripts/run_experiments.py --datasets-dir data/datasets
# -> data/time_measurements.json, data/comparison.png, data/scaling.png
```

### Zadanie 4.4 – porównanie wersji Pythona w Dockerze

Wymaga zainstalowanego i działającego Dockera (`docker --version`). Wszystko w jednej komendzie:

```bash
./run_all.sh
```

Skrypt sam: zbuduje obraz dla Pythona 3.10/3.11/3.12/3.13 (z odpowiednio dopasowanymi wersjami NumPy/Matplotlib), wygeneruje zbiory danych (1000/10000/100000 próbek) i uruchomi eksperymenty dla dwóch ustawień liczby wątków BLAS (1 oraz liczba rdzeni hosta) – dla każdej wersji Pythona.

Wyniki: `lab4/data/results/py<wersja>/blas<N>/{time_measurements.json,comparison.png,scaling.png}`.

Żeby odpalić pojedynczy wariant ręcznie (np. do debugowania):
```bash
docker build --build-arg PYTHON_VERSION=3.12 --build-arg NUMPY_VERSION=1.26.4 -t lab4-py3.12 .
docker run --rm -v "$(pwd)/data:/app/data" lab4-py3.12 \
    scripts/generate_data.py --num-samples 1000 --out-dir data/datasets
docker run --rm -e OMP_NUM_THREADS=1 -v "$(pwd)/data:/app/data" lab4-py3.12 \
    scripts/run_experiments.py --datasets-dir data/datasets --out-dir data/results/py3.12/blas1
```

### Zbiorcze porównanie wyników – `analysis.ipynb`

Uruchamiany lokalnie (nie w Dockerze), po tym jak masz już jakiekolwiek pliki `time_measurements.json` (z 4.3 i/lub z `run_all.sh`):

```bash
uv pip install -r requirements-notebook.txt   # doinstalowuje pandas do istniejącego venv
uv pip install jupyter                        # albo otwórz plik w VS Code / JupyterLab, jeśli już masz
jupyter notebook analysis.ipynb
```

W interfejsie notebooka: "Run All" (albo komórka po komórce, od góry). Notebook sam znajdzie wszystkie dostępne pliki wynikowe – im więcej kombinacji wersja Pythona × BLAS masz w `data/results/`, tym więcej wykresów powstanie automatycznie (bez edycji kodu).

### Czyszczenie (w pełni odwracalne, nie dotyka niczego poza tym projektem)

```bash
rm -rf lab4/data                 # wygenerowane dane/wykresy/JSON-y
docker rmi lab4-py3.10 lab4-py3.11 lab4-py3.12 lab4-py3.13   # obrazy zbudowane w 4.4
```
