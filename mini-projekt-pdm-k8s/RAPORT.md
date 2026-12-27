# Raport — Sentiment recenzji Amazon na Kubernetes

Mini-projekt: przetwarzanie danych masowych na Kubernetes (k3d + Helm). Wszystkie liczby i cytaty pochodzą z plików w katalogu `results/` (spis w punkcie 6).

## 1. Wstęp

**Cel:** zbudować pipeline wsadowy na Kubernetes, który dzieli zbiór recenzji na partycje, klasyfikuje sentyment w każdej partycji niezależnie, scala wyniki częściowe i udostępnia odpowiedź przez HTTP. Następnie zmierzyć wpływ równoległości oraz sprawdzić zachowanie systemu przy utracie poda wykonawcy i przy aktualizacji usługi.

**Pytanie analityczne:** jaki odsetek recenzji model klasyfikuje jako pozytywne w każdej kategorii produktów?

**Dane:**
- Amazon Reviews 2023, McAuley Lab (UCSD) — Y. Hou i in., *Bridging Language and Items for Retrieval and Recommendation*, arXiv:2403.03952 (2024). Pliki `review_categories/<Kategoria>.jsonl.gz` z `mcauleylab.ucsd.edu/public_datasets/data/amazon_2023/`. Dane udostępnione do celów badawczych.
- **Profil pomiarowy:** 4 kategorie (All_Beauty, Digital_Music, Gift_Cards, Magazine_Subscriptions) × pierwsze 30 000 recenzji = **120 000 recenzji**. Po przygotowaniu zbiór zajmuje **41 041 759 B (ok. 39 MiB)**, podzielony na 6 partycji po 20 000 rekordów (`results/08-prepare-bench.txt`).
- **Profil próbki:** `app/sample/reviews_sample.jsonl` — 22 rekordy (17 poprawnych w 3 kategoriach, 5 celowo błędnych), oczekiwany wynik w `app/sample/expected.json`. Po przygotowaniu 2515 B w 4 partycjach (5, 6, 5, 6 rekordów).
- Pola rekordu: `rating` (1–5), `title`, `text`; kategoria z nazwy pliku; `review_id` nadawany przy przygotowaniu.

**Model:** VADER (`vaderSentiment==3.3.2`, Hutto & Gilbert 2014) — gotowy model leksykalno-regułowy używany w trybie inferencji, bez trenowania. Etykieta: `compound ≥ 0.05` → pozytywna, `≤ −0.05` → negatywna, w przeciwnym razie neutralna (progi w ConfigMap).

## 2. Projekt systemu

```
 UCSD / próbka ─► Job prepare-<ds> ─► PVC: datasets/<ds>/part-0..N.jsonl + manifest.json
                                            │
             Job process-<run> (Indexed, completions = liczba partycji, parallelism = 1|3)
               pod[i] czyta part-i ─► runs/<run>/partials/part-i.json   (zapis atomowy)
                                            │   (skrypt czeka na status Complete)
             Job merge-<run> ─► runs/<run>/result.json  +  latest.json
                                            │
             Deployment sentiment (PVC tylko do odczytu) ◄─ Service sentiment (ClusterIP) ◄─ port-forward / curl
             ConfigMap sentiment-config ─► envFrom we wszystkich kontenerach
```

**Decyzje projektowe:**
- **Indexed Job do przetwarzania.** Indeks ukończenia (`JOB_COMPLETION_INDEX`) wybiera partycję, `parallelism` reguluje liczbę wykonawców, a kontroler Job ponawia nieudane indeksy.
- **Klucz partycji:** zakres numerów rekordów po deterministycznym przetasowaniu (seed 42). Partycje są równe (po 20 000), a koszt CPU podobny. Agregujemy addytywne liczności, więc klucz nie musi pokrywać się z kategorią.
- **Wyniki częściowe pod kluczem (runId, partycja), zapis atomowy** (plik tymczasowy + `os.replace`). Ponowienie partycji nadpisuje ten sam plik tym samym wynikiem, więc nie ma podwójnego zliczania.
- **Agregacja przez sumowanie liczności**, nie uśrednianie odsetków z partycji. Odsetek liczony jest dopiero po zsumowaniu.
- **Część stała w wydaniu Helm, Joby poza nim.** Wydanie zawiera ConfigMap, PVC, Deployment i Service. Joby są renderowane z tego samego chartu (`renderJobs=true`) osobno dla każdego przebiegu. Dzięki temu `helm upgrade` usługi nie uruchamia pipeline'u.
- **Magazyn: PVC `local-path` (RWO).** Wystarczający w k3d, ma ograniczenie do jednego węzła (omówione w 4.2).
- **Dwa obrazy wersji aplikacji** (`1.0.0`, `1.0.1`, różnią się tylko `APP_VERSION`) oraz osobne tagi dla usługi (`api.image.tag`) i wykonawców (`pipeline.image.tag`). Aktualizacja usługi nie zmienia kodu liczącego dane.

## 3. Implementacja

| Komponent | Plik | Rola |
| --- | --- | --- |
| prepare | `app/prepare.py` | pobranie strumieniowe (gzip po HTTP) lub próbka, tasowanie, podział, `manifest.json` (zapisywany na końcu jako znacznik ukończenia); idempotentny |
| worker | `app/worker.py` | partycja = `JOB_COMPLETION_INDEX`; parsowanie i walidacja rekordów, VADER, liczności per kategoria, błędne rekordy wg przyczyny |
| merge | `app/merge.py` | suma wyników częściowych, odsetki z sum, SHA-256 wyniku, współbieżność, kontrola z `expected.json` |
| server | `app/server.py` | `/result`, `/result?run=`, `/runs`, `/healthz`, `/readyz`, `/` (wersja) |
| wspólne | `app/common.py` | konfiguracja z env, atomowy zapis, parsowanie, klasyfikacja, obsługa SIGTERM |
| obraz | `app/Dockerfile` | `python:3.12.8-slim-bookworm`, użytkownik UID 10001, obrazy `pdm-sentiment:1.0.0` i `1.0.1` (217 MB każdy) |
| chart | `chart/sentiment/` | ConfigMap, PVC, Deployment (sondy, zasoby), Service, Joby prepare / process / merge |
| profile | `profiles/values-sample.yaml`, `profiles/values-bench.yaml` | mała próbka / pomiar |
| skrypty | `scripts/*.sh` | budowa obrazów, wdrożenie, przygotowanie danych, przebieg, pomiar, awaria, upgrade |

**Inferencja.** Wejście modelu to `title + ". " + text` z usuniętymi znacznikami `<br />`. Dla każdej poprawnej recenzji liczone jest `SentimentIntensityAnalyzer().polarity_scores(text)["compound"]`, a etykieta wynika z progów z ConfigMap. Dodatkowo liczony jest `agreement_with_rating`: zgodność etykiety „pozytywna” z oceną gwiazdkową ≥ 4. Poprawność inferencji sprawdzona jest na próbce z oczekiwanym wynikiem (punkt 4.1).

**Błędne rekordy.** Worker odrzuca rekord i zapisuje przyczynę (`invalid_json`, `missing_category`, `missing_text`, `empty_text`, `bad_rating`). Przyczyny są sumowane w wyniku (`invalid.by_reason`), a pierwsze trzy z każdego typu trafiają do logu.

**Konfiguracja.** ConfigMap `sentiment-config` (`DATA_DIR`, progi, `LOG_EVERY`, `HTTP_PORT`) jest wstrzykiwany przez `envFrom`. Parametry przebiegu (`RUN_ID`, `DATASET`, `PARTITIONS`, `EXPECTED_FILE`) są w `env` Joba. Secret nie jest potrzebny (dane publiczne, brak poświadczeń). Adnotacja `checksum/config` w Deployment powoduje nowy rollout po zmianie ConfigMap.

**Zasoby i sondy** (z `values.yaml`):
- worker: requests 500m CPU / 192 Mi, limits 1 CPU / 256 Mi (identyczne we wszystkich pomiarach),
- API: requests 50m / 64 Mi, limits 250m / 128 Mi,
- readiness `GET /readyz` (sprawdza, czy `/data` jest zamontowany i czytelny), liveness `GET /healthz`.

**Wdrożenie** (pełna instrukcja w `INSTRUKCJA.md`): `docker build` → `k3d image import` → `helm upgrade --install sentiment chart/sentiment` → `scripts/prepare_data.sh` → `scripts/run_pipeline.sh` → `scripts/get_result.sh`.

**Środowisko:** macOS (arm64), Docker Desktop 4.38.0 (Docker 27.5.1), 10 CPU i 8,7 GiB RAM dla maszyny wirtualnej Dockera; k3d v5.9.0 (domyślny obraz k3s v1.35.5-k3s1), helm v4.3.3, kubectl v1.31.4. Klaster `pdm-mini`: 1 węzeł server + 2 agent, wszystkie trzy w jednej maszynie wirtualnej Dockera.

## 4. Elementy z OCENA.md

### 4.1 Pipeline i poprawność

**Partycjonowanie.** Zbiór pomiarowy: 120 000 rekordów w 6 równych partycjach po 20 000 (klucz opisany w punkcie 2). Próbka: 22 rekordy w 4 partycjach (5, 6, 5, 6).

**Kontrola na próbce.** Przebieg `s1` na profilu próbki kończy się linią `CHECK OK - wynik zgodny z /app/sample/expected.json` (`results/06-run-s1.txt`). Job `process-s1` miał `Completions: 4`, `Parallelism: 2` i `Completed Indexes: 0-3`.

| Kategoria | Poprawnych | Pozytywnych | Odsetek pozytywnych |
| --- | --- | --- | --- |
| Books | 8 | 4 | 0,50 |
| Electronics | 6 | 2 | 0,33 |
| Gift_Cards | 3 | 1 | 0,33 |
| **Razem** | 17 | 7 | 0,41 |

**Błędne rekordy w próbce:** 5 odrzuconych, po jednym z każdej przyczyny (`bad_rating`, `empty_text`, `invalid_json`, `missing_category`, `missing_text`). Wynik próbki jest niezależny od liczby partycji. Ten sam przebieg powtórzony w świeżym namespace (4.3) dał identyczne SHA-256 (`113fd1ac…`).

**Poprawność agregacji.** `merge.py` sumuje liczności z partycji i dopiero z sum liczy odsetki. Próbka ma partycje o różnej wielkości (5 i 6 rekordów), więc błędne uśrednianie średnich dałoby inny wynik niż oczekiwany.

### 4.2 Kubernetes i trwałość

- **Dobór obiektów.** Praca wsadowa to Joby (prepare, process jako Indexed Job, merge). Obsługa HTTP to Deployment + Service typu ClusterIP. Konfiguracja w ConfigMap, dane na PVC.
- **Sondy:** readiness `/readyz`, liveness `/healthz`. Pod API ma `1/1 Ready`, `RESTARTS 0`.
- **Selektor Service.** Service `sentiment` wybiera pody po etykietach `name`, `instance` i `component=api`. Trzecia etykieta odróżnia pody usługi od podów Jobów, które mają te same dwie pierwsze (`results/04-deploy.txt`: `SELECTOR app.kubernetes.io/component=api,...`).
- **Wymiana poda usługi** (`kubectl delete pod -l app.kubernetes.io/component=api`): pod `sentiment-7d457b767-nxbr8` został zastąpiony przez `sentiment-7d457b767-k79v5` na tym samym węźle. Zapytanie `/result?run=s1` po wymianie zwróciło ten sam wynik co przed nią. Pierwsze zapytanie wykonane natychmiast po wymianie zakończyło się błędem `curl: (52) Empty reply from server` (błąd lokalnego tunelu `port-forward` użytego do odczytu, nie samej usługi), drugie po chwili przeszło. Dane są na PVC, a nie w podzie.
- **Rozmieszczenie podów.** `kubectl get pods -o wide` pokazuje, że **wszystkie pody** (prepare, process, merge i API) działają na jednym węźle: `k3d-pdm-mini-agent-0`. Dyski `local-path` są przypięte do węzła: PV ma `nodeAffinity` z `kubernetes.io/hostname In [k3d-pdm-mini-agent-0]`, a PVC ma tryb `RWO`. Scheduler umieszcza więc każdy pod korzystający z tego PVC na tym węźle. Magazyn **nie działałby** dla podów na różnych węzłach. Do pracy wielowęzłowej potrzebny jest magazyn RWX (np. NFS) albo magazyn obiektowy.

### 4.3 Helm i odtwarzalność

- **`helm lint chart/sentiment`:** `1 chart(s) linted, 0 chart(s) failed` (jedyna uwaga: `[INFO] Chart.yaml: icon is recommended`), plik `results/02-lint.txt`.
- **`helm template`** bez `renderJobs` renderuje tylko część stałą (ConfigMap, PVC, Deployment, Service), zapisane w `results/03-template-stale.yaml`. Z `renderJobs=true` i `runId` pokazuje Indexed Job (`completionMode: Indexed`, `completions: 4`, `parallelism: 2`).
- **Profile:** `profiles/values-sample.yaml` (próbka) i `profiles/values-bench.yaml` (pomiar).
- **Świeży namespace `pdm-fresh`.** Instrukcja została wykonana od zera w nowym namespace (`NS=pdm-fresh`): `deploy.sh` (`REVISION: 1`, `Install complete`), `prepare_data.sh` (22 rekordy, 4 partycje), `run_pipeline.sh` (`CHECK OK`, SHA `113fd1ac…`, takie samo jak w pierwszym środowisku), odczyt wyniku, a na koniec `helm uninstall` i `delete namespace`. Obrazy nie wymagały ponownego importu.

### 4.4 Pomiary skalowania

**Warunki.** Zbiór `amazon-120k-p6`: 120 000 rekordów, 6 partycji, ten sam we wszystkich przebiegach. Zasoby pojedynczego wykonawcy identyczne: 500m/1 CPU, 192/256 Mi. Obraz `1.0.0`. Każdy przebieg ma świeży `runId`, więc wyniki częściowe z wcześniejszych nie wpływają na pomiar. Klaster: 3 węzły po 10 CPU i ok. 8,7 GiB (wartości z maszyny wirtualnej Dockera, wszystkie węzły dzielą ten sam sprzęt). **Granice pomiaru:** od `metadata.creationTimestamp` do `status.completionTime` Joba `process-<runId>` (rozdzielczość 1 s). Kolumna *work span* to dodatkowo odstęp od startu pierwszej do końca ostatniej partycji (z wyników częściowych). Dane: `results/bench-20261227-202418.csv`.

| runId | parallelism | czas Joba [s] | work span [s] | rek/s | maks. współbieżność | SHA (12 znaków) |
| --- | --- | --- | --- | --- | --- | --- |
| b1798399458-p1-r1 | 1 | 43 | 38,63 | 2790,7 | 1 | 9db2513822b6 |
| b1798399506-p1-r2 | 1 | 42 | 38,35 | 2857,1 | 1 | 9db2513822b6 |
| b1798399554-p1-r3 | 1 | 43 | 39,23 | 2790,7 | 1 | 9db2513822b6 |
| b1798399605-p3-r1 | 3 | 15 | 11,90 | 8000,0 | 3 | 9db2513822b6 |
| b1798399627-p3-r2 | 3 | 15 | 11,59 | 8000,0 | 3 | 9db2513822b6 |
| b1798399648-p3-r3 | 3 | 15 | 11,21 | 8000,0 | 3 | 9db2513822b6 |

- Mediana czasu: **43 s** dla p=1 (2790,7 rek/s) i **15 s** dla p=3 (8000 rek/s).
- **Przyspieszenie** (mediana p=1 / mediana p=3): **2,87**. Efektywność względem idealnych 3×: 2,87 / 3 ≈ **0,96**.
- **Zgodność wyników:** wszystkie 6 przebiegów ma identyczne `RESULT_SHA256`, więc równoległość nie zmienia wyniku.
- Rzeczywista współbieżność (`max_concurrency` z merge) wyniosła 1 i 3, zgodnie z zadaną równoległością.

**Interpretacja.**
- Przy 6 partycjach i `parallelism=3` Job wykonuje **dwie fale po trzy pody**, a przy `parallelism=1` sześć kolejnych. Idealne przyspieszenie to więc dokładnie 6/2 = 3. Wynik 2,87 jest bliski tej granicy.
- Odstępy między utworzeniem kolejnych podów w przebiegu p=1 wynoszą ok. 7 s (`results/bench-*-logs/*-p1-r3-pods.txt`: wiek podów 51, 43, 36, 29, 22, 15 s). Samo liczenie partycji trwa ok. 4,4 s (log workera), więc pozostałe ok. 2,5 s na pod to **start poda** (planowanie, start kontenera, import Pythona). Ten koszt płaci każda partycja i nie zależy od równoległości. Dlatego 6 × ~7 s ≈ 43 s, a 2 fale × ~7 s ≈ 15 s.
- Czas Joba (43 s i 15 s) jest dłuższy niż *work span* (ok. 38,6 s i 11,6 s), bo obejmuje start pierwszego poda i wykrycie ukończenia przez kontroler. *Work span* nie jest dobrą miarą przyspieszenia: dałby ok. 3,3, czyli więcej niż teoretyczne 3, ponieważ w p=1 zawiera pięć przerw na starty podów, a w p=3 tylko jedną.
- Obciążenie jest na tyle duże, że widać pracę wykonawców (6 partycji po 4,4 s liczenia), ale wystarczająco krótkie, by narzut startu poda (ok. 35% całego cyklu partycji, ok. 2,5 s z ok. 7 s) miał zauważalny udział. Wpływ ma też rozdzielczość pomiaru (1 s przy czasie 15 s to ok. 7%).
- Nie obserwujemy rywalizacji o CPU: trzy pody po 500m (limit 1 CPU) mieszczą się w 10 CPU maszyny, a VADER działa jednowątkowo. Wszystkie pody pracują jednak **na jednym węźle** (`agent-0`, wymuszone przez PVC), więc test nie sprawdza skalowania między węzłami. Do tego dochodzi współdzielony magazyn (zapis wyników częściowych) i fakt, że wszystkie węzły k3d to kontenery na jednym sprzęcie.

### 4.5 Odporność na awarie

Awarię wykonano dwukrotnie na profilu pomiarowym z `parallelism=3`. Wynik porównywany jest z przebiegiem wzorcowym `b1798399605-p3-r1` (SHA `9db25138…`).

**Przebieg główny `fail-1798403525` (`KILL_AFTER=1`, `results/failure-fail-1798403525/`).** Usunięto pod `process-fail-1798403525-0-xc5z6` (indeks 0), gdy był w trakcie liczenia:
- Log ofiary urywa się po 10 000 z 20 000 rekordów (ostatnia linia: `przetworzono 10000 rekordów`), brak linii `koniec partycji`. Wynik częściowy partycji 0 nie został zapisany.
- `pods-watch.txt`: `Running → Terminating → Error`. W zdarzeniach `Killing: Stopping container worker`.
- Kontroler Job utworzył **nowy pod dla tego samego indeksu 0** (`process-fail-1798403525-0-tkwsl`). Jego log pokazuje pełne liczenie partycji od początku (5000 … 20000 rekordów) bez linii „już istnieje”, czyli nic nie było do nadpisania.
- `describe job`: `Pods Statuses: 0 Active / 6 Succeeded / 1 Failed`, `Completed Indexes: 0-5`, czas Joba 21 s (wobec 15 s bez awarii; koszt ponowienia to ok. 6 s).
- `merge`: 120 000 rekordów, 0 błędnych, `MAX_CONCURRENCY=3`, SHA `9db25138…`. **Wynik zgodny z wzorcowym** („WYNIK ZGODNY - brak podwójnego zliczania”).

**Przebieg dodatkowy `fail-1798403129` (domyślne `KILL_AFTER=3`, `results/failure-fail-1798403129/`).** Ofiara zdążyła skończyć liczenie i zapisać wynik (log kończy się linią `koniec partycji 0 … -> part-00000.json`), a mimo to w chwili usunięcia Kubernetes widział ją jako nieukończoną. Kontroler policzył ją jako `Failed` (`1 Failed`) i uruchomił zamiennik, który zapisał: `wynik częściowy … już istnieje - nadpisuję (zapis idempotentny)`. SHA wyniku jest takie samo jak wzorcowe. Ten przebieg pokazuje, że **ponowny zapis tej samej partycji nie powoduje podwójnego zliczania**, ale nie dowodzi utraty pracy w trakcie liczenia, dlatego głównym dowodem jest przebieg `fail-1798403525`.

### 4.6 Aktualizacja i rollback

Skrypt `upgrade_demo.sh`, zapis w `results/upgrade-20261227-215944.txt`. Historia Helm ma 7 rewizji, ponieważ rewizje 1–4 obejmują instalację oraz dwie wcześniejsze próby przerwane błędem w skrypcie pomocniczym (funkcja `svc_get` uruchamiała tymczasowy `port-forward` przez funkcję powłoki, więc `kill` najprawdopodobniej nie zamykał procesu `kubectl`; przyczyny nie potwierdzono bezpośrednio, ale po poprawce wywołującej `kubectl` bezpośrednio skrypt przeszedł bez błędów). Poprawka jest w `scripts/env.sh`. **Kompletny przebieg to rewizje 5 → 6 → 7.**

| Etap | Rewizja | Stan | Dowód |
| --- | --- | --- | --- |
| Przed | 5 | obraz 1.0.0 | `/` zwraca `"version": "1.0.0"`; Jobów: 20 |
| `helm upgrade --set api.image.tag=1.0.1` | 6 | obraz 1.0.1 | `deployment "sentiment" successfully rolled out`; nowy ReplicaSet `sentiment-694d54cd94` 1/1, stary `sentiment-7d457b767` 0/0/0; `/` zwraca `"1.0.1"`; `/result` → 200 OK; Jobów: 20 |
| `helm rollback` | 7 (`Rollback to 5`) | obraz 1.0.0 | stary ReplicaSet znów 1/1, nowy 0/0/0; `/` zwraca `"1.0.0"`; `/result` → 200 OK; Jobów: 20 |

- **Aktualizacja nie uruchamia pipeline'u:** liczba Jobów jest taka sama (20) przed, po upgrade i po rollbacku. Joby nie należą do wydania Helm (`renderJobs=false`), więc `helm upgrade` ich nie dotyka.
- **Wynik po każdej zmianie nadal dostępny**, bo leży na PVC.
- Rollback przywrócił ten sam ReplicaSet co przed upgrade, więc jest szybki (kilka sekund).
- Kolumna `APP VERSION` w `helm history` zawsze pokazuje `1.0.0`, bo jest to `appVersion` z `Chart.yaml`. Faktyczną wersję pokazuje obraz w ReplicaSet i odpowiedź `/`.
- Nie mierzono dostępności usługi *w trakcie* wymiany poda. Widać jedynie, że nowy pod miał `1/1 Ready` przed zakończeniem rolloutu.

### 4.7 Rozszerzenia

- **Inferencja** — model VADER 3.3.2, przygotowanie wejścia i kontrola predykcji na próbce opisane w punktach 3 i 4.1. Predykcje są podstawą odpowiedzi na pytanie analityczne (punkt 5).
- **Dashboard i HPA** — nie wykonano.

## 5. Podsumowanie

**Odpowiedź na pytanie analityczne.** Wynik dla 120 000 recenzji (po 30 000 na kategorię), identyczny we wszystkich przebiegach (SHA `9db25138…`):

| Kategoria | Recenzji | Pozytywne wg VADER | Negatywne | Neutralne | Pozytywne wg oceny (≥ 4) | Zgodność z oceną |
| --- | --- | --- | --- | --- | --- | --- |
| All_Beauty | 30 000 | **82,1%** | 12,3% | 5,7% | 74,7% | 83,2% |
| Digital_Music | 30 000 | **89,0%** | 6,3% | 4,8% | 88,5% | 87,3% |
| Gift_Cards | 30 000 | **89,4%** | 4,3% | 6,3% | 93,2% | 88,6% |
| Magazine_Subscriptions | 30 000 | **84,5%** | 9,6% | 5,9% | 77,3% | 83,6% |
| **Średnio (równe kategorie)** | 120 000 | **ok. 86,2%** | | | ok. 83,4% | |

W każdej kategorii przeważają recenzje pozytywne (82–89%). VADER ocenia All_Beauty i Magazine_Subscriptions jako bardziej pozytywne, niż wynikałoby z gwiazdek (różnica ok. 7 punktów procentowych). Dla Gift_Cards jest mniej pozytywny niż oceny (89,4% wobec 93,2%), a dla Digital_Music prawie się zgadza. Etykieta modelu zgadza się z oceną gwiazdkową w 83–89% recenzji.

**Wnioski z eksperymentów:**
- Przyspieszenie z `parallelism=3` względem 1 wyniosło **2,87** (efektywność 0,96) przy granicy 3,0 wynikającej z podziału 6 partycji na 2 fale. Główne ograniczenie to stały narzut startu poda (ok. 2,5 s na partycję).
- Wynik jest identyczny niezależnie od równoległości i od awarii (jedno SHA we wszystkich 8 przebiegach na zbiorze pomiarowym).
- Po utracie poda wykonawcy kontroler Job ponowił ten sam indeks, a zapis wyniku częściowego pod kluczem (runId, partycja) nie powoduje podwójnego zliczania. Koszt awarii to ok. 6 s.
- Upgrade i rollback usługi HTTP przebiegły bez utraty wyniku i **bez uruchamiania pipeline'u**, dzięki oddzieleniu Jobów od wydania Helm.

**Ograniczenia:**
- Magazyn `local-path` wiąże wszystkie pody z jednym węzłem (a więc test nie sprawdza skalowania między węzłami).
- VADER jest leksykalny, bez rozumienia kontekstu i sarkazmu, działa tylko dla angielskiego. „Pozytywna” oznacza tu wynik modelu, a nie rzeczywistą opinię.
- Pomiar w k3d na jednej maszynie: trzy węzły dzielą CPU i dysk, a wyniki nie przenoszą się wprost na prawdziwy klaster. Rozdzielczość czasu Joba to 1 s.
- Dane: pierwsze 30 000 recenzji z pliku każdej kategorii, a nie losowa próba całej kategorii, więc wynik opisuje tę część danych.
- Kolejność etapów pilnowana jest przez skrypt powłoki, nie przez narzędzie orkiestracji w klastrze.
- Dostępność usługi w trakcie rolloutu nie była mierzona.

## 6. Spis dowodów (`results/`)

| Co | Plik |
| --- | --- |
| Budowa i import obrazów | `01-build.txt` |
| `helm lint` | `02-lint.txt` |
| `helm template` (część stała) | `03-template-stale.yaml` |
| Wdrożenie wydania | `04-deploy.txt` |
| Przygotowanie próbki | `05-prepare-sample.txt` |
| Przebieg próbki `s1` (z `CHECK OK`) | `06-run-s1.txt` |
| Wynik próbki | `07-result-s1.json` |
| Przygotowanie zbioru pomiarowego | `08-prepare-bench.txt` |
| Pomiary skalowania | `bench-20261227-202418.csv`, `bench-20261227-202418-summary.txt`, `bench-20261227-202418-logs/` |
| Awaria (główny dowód) | `failure-fail-1798403525/` |
| Awaria (dodatkowy przebieg) | `failure-fail-1798403129/` |
| Upgrade i rollback (kompletny przebieg) | `upgrade-20261227-215944.txt` |
| Upgrade (przerwane próby, błąd skryptu) | `upgrade-20261227-214240.txt`, `upgrade-20261227-214702.txt` |
