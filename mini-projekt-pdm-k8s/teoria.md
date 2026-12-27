# Teoria i uzasadnienia — mini-projekt „Sentiment recenzji na Kubernetes”

Ten plik ma Cię przygotować do rozmowy z prowadzącym: co to jest, jak działa w tym projekcie i **dlaczego tak, a nie inaczej**. Na końcu jest lista pytań z krótkimi odpowiedziami.

---

## 0. Architektura w pigułce

Pytanie analityczne: **jaki odsetek recenzji model klasyfikuje jako pozytywne w każdej kategorii produktów?**

```
                    ┌───────────────────── namespace pdm-sentiment ─────────────────────┐
                    │                                                                    │
 Internet (UCSD) ──►│ Job prepare-<dataset>          PVC sentiment-data (local-path, RWO)│
 albo próbka z      │  pobiera/tasuje/dzieli  ─────► /data/datasets/<ds>/part-0000{0..5} │
 obrazu             │                                 manifest.json                      │
                    │                                      │                              │
                    │ Job process-<runId>  (Indexed)       ▼                              │
                    │  completions = 6, parallelism = 1|3                                 │
                    │  pod idx=0 ──► part-00000 ──► /data/runs/<runId>/partials/part-00000.json
                    │  pod idx=1 ──► part-00001 ──► .../part-00001.json                   │
                    │  ...                                                                │
                    │ Job merge-<runId>  (po ukończeniu process)                          │
                    │  suma partiali ──► /data/runs/<runId>/result.json + /data/latest.json
                    │                                      │                              │
                    │ Deployment sentiment (api) ◄─────────┘ (montuje PVC tylko do odczytu)│
                    │   readiness /readyz, liveness /healthz                              │
                    │ Service sentiment (ClusterIP :80 → :8080) ◄── kubectl port-forward  │
                    │ ConfigMap sentiment-config (progi, DATA_DIR, port) → envFrom         │
                    └────────────────────────────────────────────────────────────────────┘
 Helm: wydanie "sentiment" = ConfigMap + PVC + Deployment + Service (część stała)
       Joby = renderowane z tego samego chartu (`helm template --show-only`) osobno dla każdego przebiegu
```

Kolejność etapów: `prepare_data.sh` (raz na zbiór) → `run_pipeline.sh` (process → czekaj → merge → czekaj).

---

## 1. Podstawowe obiekty Kubernetes

**Pod** — najmniejsza jednostka uruchomieniowa: jeden lub kilka kontenerów, które dzielą sieć (IP) i wolumeny. Pody są „śmiertelne” — usunięty pod nie wraca; to kontrolery tworzą nowe pody.

**Kontroler i pętla uzgadniania (reconciliation loop)** — zapisujesz w API *stan pożądany* (np. „3 repliki”), kontroler ciągle porównuje go ze *stanem faktycznym* i działa, żeby je wyrównać. Deployment, ReplicaSet i Job są kontrolerami.

**ReplicaSet** — pilnuje, żeby istniało N podów pasujących do selektora. **Deployment** zarządza ReplicaSetami: każda zmiana szablonu poda (np. obrazu) tworzy nowy ReplicaSet, a rolling update stopniowo przenosi repliki ze starego do nowego. Stare ReplicaSety (z 0 replik) zostają → `kubectl rollout undo` / historia.

**Etykiety (labels) i selektory** — etykiety to pary klucz=wartość na obiektach; selektor to zapytanie „wszystkie pody z etykietami X i Y”. Deployment znajduje *swoje* pody przez `spec.selector.matchLabels`, a szablon poda musi mieć te etykiety (inaczej API odrzuci Deployment).

**Service** — stały adres (ClusterIP + nazwa DNS `sentiment.pdm-sentiment.svc.cluster.local`) dla zmiennego zbioru podów. Service ma selektor; kontroler EndpointSlice wpisuje do endpointów **tylko pody pasujące do selektora i gotowe (Ready)**. kube-proxy programuje reguły (iptables/IPVS), które rozkładają ruch na te endpointy. `targetPort: http` odwołuje się do nazwanego portu kontenera.

**ClusterIP** — adres dostępny tylko wewnątrz klastra. Z Maca wchodzimy przez `kubectl port-forward svc/sentiment 18080:80` — tunel przez API serwer do **jednego** wybranego poda (port-forward nie robi równoważenia obciążenia, a po wymianie poda trzeba go uruchomić ponownie — dlatego `svc_get` w skryptach otwiera go za każdym razem na nowo).

**Namespace** — logiczna przestrzeń nazw; izoluje nazwy obiektów, ułatwia sprzątanie (`delete namespace` usuwa wszystko w środku). Uwaga: PV i węzły są obiektami *klastrowymi*, nie należą do namespace'u.

---

## 2. Helm

- **Chart** — paczka szablonów manifestów (`templates/`), wartości domyślnych (`values.yaml`) i metadanych (`Chart.yaml`: `version` = wersja chartu, `appVersion` = wersja aplikacji).
- **Szablony** to Go templates + funkcje Sprig: `{{ .Values.api.image.tag }}`, `{{ include "sentiment.labels" . | nindent 4 }}`, `toYaml`, `quote`, `required`. `_helpers.tpl` zawiera definicje (`define`) wielokrotnego użytku, nie generuje manifestu.
- **Przekazywanie wartości** (od najsłabszego): `values.yaml` chartu → pliki `-f` (kolejne nadpisują wcześniejsze) → `--set`. Przykład: `-f profiles/values-bench.yaml --set pipeline.parallelism=3`.
- **`helm template`** — renderuje manifesty lokalnie, bez klastra. **`helm lint`** — sprawdza strukturę chartu i czy szablony się renderują.
- **Wydanie (release)** — konkretna instalacja chartu pod nazwą (`sentiment`) w namespace. Każdy `install/upgrade/rollback` tworzy nową **rewizję**; Helm przechowuje je jako Secrety `sh.helm.release.v1.sentiment.vN` w namespace.
- **`helm upgrade`** — renderuje nowe manifesty i robi *three-way merge*: porównuje stary manifest (z poprzedniej rewizji), stan na żywo i nowy manifest, i wysyła tylko łatki. Bez `--reuse-values` wartości są brane od nowa z chartu + podanych `-f/--set`.
- **`helm rollback sentiment [N]`** — tworzy **nową** rewizję z konfiguracją rewizji N (domyślnie poprzedniej). Historia: `helm history`.
- **`--wait`** — Helm czeka, aż Deploymenty będą gotowe, a PVC związane; bez tego kończy zaraz po wysłaniu manifestów.

### Jak w moim charcie wartości trafiają do manifestów
`values.yaml: api.image.tag: "1.0.0"` → `deployment.yaml: image: "{{ .Values.image.repository }}:{{ .Values.api.image.tag }}"` → `image: "pdm-sentiment:1.0.0"`. `helm upgrade --set api.image.tag=1.0.1` zmienia tylko ten fragment → zmienia się szablon poda → Deployment robi rolling update.

`config.*` z values → `configmap.yaml` → `envFrom` w kontenerach → `os.environ` w Pythonie (`common.py`). Adnotacja `checksum/config` (suma SHA ConfigMapy) w szablonie poda powoduje restart podów usługi przy zmianie konfiguracji (sama zmiana ConfigMapy nie restartuje podów).

---

## 3. Rozgrzewka (Zadanie 1) — co wyjaśnić na przykładzie

1. **Selektor Service → pody:** w starterze Service `nginx-service` ma `selector: app: nginx`, a pody Deploymentu mają `labels: app: nginx`. `kubectl get endpoints nginx-service` pokazuje IP tych podów. Gdyby zmienić etykietę poda (`kubectl label pod <p> app=x --overwrite`), pod wypada z endpointów, a ReplicaSet tworzy nowy pod (bo „zgubił” jedną replikę).
   **W moim projekcie:** Service `sentiment` wybiera `name=sentiment, instance=sentiment, component=api`. Pody Jobów mają te same `name`/`instance`, ale `component=worker|merge|prepare` → **nie** trafiają do Service (i dobrze, bo nie słuchają na porcie HTTP). To dobry przykład, dlaczego selektor musi być wystarczająco precyzyjny.
2. **Deployment → repliki:** `replicas: N` → ReplicaSet utrzymuje N podów. Usunięcie poda = ReplicaSet od razu tworzy nowy. `helm upgrade --set replicaCount=2` → 2/2; `helm rollback demo 1` → 1/1 (rollback jest nową rewizją 3).
3. **Helm → manifesty:** `replicaCount` z values trafia do `spec.replicas`; nazwy obiektów z helpera `fullname` (`<release>-<chart>` → `demo-nginx-example`).

---

## 4. Pipeline: partycjonowanie, wyniki częściowe, agregacja

**Wzorzec map → reduce.** *Map* = każdy wykonawca niezależnie liczy statystyki swojej partycji (wynik częściowy). *Reduce* = osobny etap scala wyniki częściowe. Warunek konieczny: wynik da się złożyć z wyników częściowych — liczności są **addytywne** (suma po partycjach = liczność globalna).

**Schemat danych wejściowych (JSON Lines, jedna recenzja na linię):**
`{"review_id": "All_Beauty-0000042", "category": "All_Beauty", "rating": 5.0, "title": "...", "text": "..."}`.
Kategoria pochodzi z nazwy pliku źródłowego (w Amazon Reviews 2023 każda kategoria to osobny plik).

**Wynik częściowy** (`partials/part-0000i.json`): dla każdej kategorii `valid, positive, negative, neutral, rating_positive, agree` + `invalid.total` i `invalid.by_reason`, czas start/koniec i nazwa poda.

**Wynik końcowy** (`result.json`): sumy + odsetki liczone dopiero z sum, `result_sha256`, `max_concurrency`, czasy partycji.

**Klucz partycji: zakres numerów rekordów (review_id) po deterministycznym przetasowaniu (seed 42).**
- Daje **równe** partycje (± 1 rekord) → równomierne obciążenie wykonawców, przewidywalne pomiary.
- Tasowanie miesza kategorie i długości tekstów → podobny koszt CPU na partycję (recenzje kosmetyków są dłuższe niż recenzje kart podarunkowych — bez tasowania jedna partycja byłaby wolniejsza).
- Klucz **nie musi** pokrywać się z kluczem grupowania (kategorią), bo agregujemy sumy, a nie np. medianę.
- Dlaczego nie partycja = kategoria: tylko 4 kategorie (wymóg „≥ 4 partycje” na styk), bardzo nierówne rozmiary (data skew) i nie da się zmienić liczby partycji niezależnie od danych.
- Dlaczego nie hash(review_id) mod N: też dobry, ale zakres jest prostszy do wyjaśnienia i równie równy.
- Próbka nie jest tasowana (rekordy po kolei), więc partycje mają **różną liczbę rekordów danej kategorii** — test wykrywa błąd uśredniania średnich.

**Dlaczego sumy, a nie średnia z odsetków partycji (przykład z próbki):** jeśli partycja A ma 3 recenzje Books, z czego 3 pozytywne (100%), a partycja B ma 5 recenzji Books, z czego 1 pozytywna (20%), to średnia odsetków = 60%, a poprawnie 4/8 = 50%. Dlatego worker zapisuje liczności, a merge liczy `Σpositive / Σvalid`.

**Obsługa błędnych rekordów:** rekord nie zatrzymuje przetwarzania. `parse_record` zwraca powód: `invalid_json`, `missing_category`, `missing_text`, `empty_text`, `bad_rating` (brak liczby 1–5), `empty_line`. Rekord jest pomijany, liczony w `invalid.by_reason`, a pierwsze 3 przykłady każdego typu trafiają do logu poda. W wyniku widać, ile rekordów odrzucono i dlaczego (to też jest dowód poprawności: `read = valid + invalid`). Przygotowanie tekstu: `title + ". " + text`, usunięcie znaczników `<br />` (występują w danych Amazon).

**Powtarzalna kontrola poprawności:** `app/sample/reviews_sample.jsonl` (22 linie, 3 kategorie, 5 celowo błędnych rekordów) + `expected.json` z oczekiwanymi licznościami. Zdania dobrane tak, by były jednoznaczne dla VADER (słowa sprawdzone w leksykonie: neutralne zdania nie zawierają żadnego słowa z leksykonu → compound = 0). Merge z `EXPECTED_FILE` porównuje wynik i kończy się **błędem** przy niezgodności → Job `merge` ma stan Failed. Wynik nie zależy od liczby partycji (można sprawdzić na 3 i 4 partycjach).

**Automatyzacja kolejności:** `run_pipeline.sh` tworzy `process-<runId>`, czeka na warunek `Complete` (albo `Failed` → przerwanie), dopiero potem tworzy `merge-<runId>`. Merge dodatkowo sam sprawdza, czy istnieje komplet N plików częściowych — nawet uruchomiony za wcześnie nie opublikuje niepełnego wyniku.

---

## 5. Model: VADER (inferencja bez trenowania)

**VADER** (Valence Aware Dictionary and sEntiment Reasoner; Hutto & Gilbert, ICWSM 2014), pakiet `vaderSentiment==3.3.2`, licencja MIT.
- To **gotowy model leksykalno-regułowy**: leksykon ~7 500 słów/emotikonów z ocenami walencji od −4 do +4 (oceniane przez ludzi), plus reguły: negacje („not good”), wzmacniacze („very”), WIELKIE LITERY, wykrzykniki, spójnik „but” (ważniejsza druga część zdania).
- Suma walencji jest normalizowana do **compound ∈ [−1, 1]**: `compound = x / sqrt(x² + 15)`.
- Progi zalecane przez autorów: `compound ≥ 0.05` → positive, `≤ −0.05` → negative, pomiędzy → neutral. Progi są w ConfigMapie (`POS_THRESHOLD`, `NEG_THRESHOLD`).
- **Wersja modelu** = wersja pakietu (leksykon jest w pakiecie) → przypięta w `requirements.txt` i zapisywana w każdym wyniku (`"model"`).

**Dlaczego VADER, a nie BERT/DistilBERT albo TF-IDF + regresja logistyczna:**
- Prowadzący dopuścił gotowy model; liczy się architektura, nie jakość modelu.
- DistilBERT wymaga PyTorcha → obraz ~1–2 GB, długi start poda, duże zużycie RAM — wbrew założeniu „minimalnych kontenerów”.
- TF-IDF + LR wymaga wytrenowania (albo zaufania obcemu plikowi pickle); VADER jest gotowy i deterministyczny.
- VADER jest wystarczająco wolny na CPU (czysty Python), by przy 120 tys. recenzji było widać pracę wykonawców — dobry do pomiaru skalowania.

**Ograniczenia:** nie rozumie kontekstu i sarkazmu, słaby dla długich, mieszanych recenzji, tylko angielski, „neutralne” = brak słów nacechowanych.

**Kontrola predykcji:** (1) próbka z oczekiwanym wynikiem; (2) dla danych Amazon liczymy też `rating_positive_share` (odsetek recenzji z oceną ≥ 4) i `agreement_with_rating` (jak często „VADER mówi pozytywna” zgadza się z „ocena ≥ 4”). To nie jest dokładność w sensie ML, ale sensowny test zdroworozsądkowy.

---

## 6. Job i Indexed Job (praca wsadowa)

**Job** uruchamia pody aż do zadanej liczby **udanych zakończeń**; pod, który się zakończył, nie jest restartowany „w nieskończoność” jak w Deploymencie. Deployment służy do usług, które mają działać cały czas (serwer HTTP) — dlatego wynik serwuje Deployment, a liczenie robi Job.

**Pola:**
- `completions: 6` — ile udanych zakończeń potrzeba (= liczba partycji).
- `parallelism: 1 | 3` — ile podów może działać jednocześnie (regulacja liczby wykonawców).
- `completionMode: Indexed` — każde zakończenie ma **indeks 0…completions−1**; pod dostaje go w zmiennej `JOB_COMPLETION_INDEX`, w adnotacji/etykiecie `batch.kubernetes.io/job-completion-index` i w nazwie hosta (`process-<run>-<idx>`). Indeks wybiera partycję — nie trzeba kolejki zadań ani brokera.
- `backoffLimit: 6` — po tylu nieudanych podach cały Job zostaje oznaczony jako Failed. Nowe pody po porażce są tworzone z wykładniczym opóźnieniem (10 s, 20 s, 40 s…, max 6 min).
- `restartPolicy: Never` — nieudany kontener nie jest restartowany w tym samym podzie; kontroler Job tworzy **nowy pod** dla tego samego indeksu (dobrze widoczne w `kubectl get pods`). Przy `OnFailure` kubelet restartowałby kontener w tym samym podzie.
- Usunięcie poda (`kubectl delete pod`) przed jego sukcesem jest liczone jako porażka (`status.failed`), a indeks wraca do puli do wykonania. Indeksy już ukończone (`Completed Indexes` w `describe job`) nie są powtarzane.
- `podReplacementPolicy` (domyślnie `TerminatingOrFailed`) — nowy pod może powstać, gdy stary jeszcze się kończy. Dlatego zapis wyniku częściowego musi być bezpieczny przy dwóch podach tego samego indeksu (jest: atomowy i deterministyczny).
- Alternatywa: `backoffLimitPerIndex` — limit ponowień per indeks; nie był potrzebny.

**Niezmienność Joba:** `spec.template` ukończonego Joba jest niezmienny, a nazwa musi być unikalna. Dlatego **każdy przebieg = nowy Job** `process-<runId>` (świeże runId → świeże klucze wyników częściowych, bez wpływu poprzednich przebiegów na pomiar).

**Dlaczego Joby nie są w wydaniu Helm:** gdyby `helm upgrade` usługi renderował Joby, mógłby (a) próbować zmienić niezmienny Job → błąd, albo (b) po usunięciu Joba utworzyć go ponownie → niechciany nowy przebieg. Rozdzielenie: wydanie Helm = część stała; Joby = `helm template --show-only ... | kubectl apply` z tego samego chartu (te same helpery, nazwy PVC/ConfigMapy, ten sam obraz). Spełnia wymóg „aktualizacja usługi nie inicjuje przebiegu”.
Alternatywy: Helm hooks (`post-install`) — uruchamiałyby się przy każdym install/upgrade, czyli dokładnie to, czego nie chcemy; Argo Workflows/operator — za dużo infrastruktury do tego zadania.

---

## 7. Sondy (probes)

- **readinessProbe** (`/readyz`, co 5 s): czy pod może przyjmować ruch. Niepowodzenie → pod usuwany z endpointów Service (bez restartu). U mnie: czy katalog `/data` (PVC) jest zamontowany i czytelny. Celowo **nie** wymaga istnienia wyniku — inaczej usługa nie byłaby gotowa przed pierwszym przebiegiem i `helm --wait` by wisiał (`/result` zwraca wtedy 404 z komunikatem).
- **livenessProbe** (`/healthz`, co 10 s): czy proces żyje. 3 niepowodzenia → kubelet restartuje kontener. Celowo prosta (nie zależy od dysku), żeby problem z magazynem nie powodował pętli restartów.
- Readiness ma znaczenie przy rolling update: stary pod jest usuwany dopiero, gdy nowy jest Ready → brak przerwy w dostępności.
- (startupProbe — dla wolno startujących aplikacji; tutaj start trwa < 1 s, więc niepotrzebna.)

---

## 8. Zasoby: requests i limits

- **requests** — gwarancja; scheduler umieszcza pod tylko na węźle z wystarczającą wolną (niezarezerwowaną) ilością. **limits** — górna granica.
- CPU ponad limit → **throttling** (CFS ogranicza czas procesora; proces działa wolniej, nie ginie). Pamięć ponad limit → **OOMKilled** (exit 137).
- Klasy QoS: *Guaranteed* (requests = limits dla CPU i RAM we wszystkich kontenerach), *Burstable* (są jakieś requests, ale ≠ limits), *BestEffort* (brak). Moje kontenery są Burstable.
- Worker: `500m / 1 CPU`, `192Mi / 256Mi` — **te same w obu profilach i dla p=1 i p=3** (wymóg porównywalności pomiaru). Limit 1 CPU = jeden wykonawca nie może „ukraść” więcej mocy przy p=1, więc różnica czasu wynika z równoległości, a nie z tego, że jeden pod dostał całą maszynę. Python i tak używa 1 rdzenia (GIL).
- Prepare ma więcej RAM (trzyma 120 tys. rekordów w pamięci do potasowania).

---

## 9. ConfigMap i Secret

- **ConfigMap** `sentiment-config` → `envFrom` we wszystkich kontenerach: `DATA_DIR`, progi VADER, `LOG_EVERY`, `HTTP_PORT`. To ustawienia aplikacji wspólne dla wszystkich etapów.
- Parametry konkretnego przebiegu (`RUN_ID`, `DATASET`, `PARTITIONS`, `EXPECTED_FILE`) są w `env` Joba, bo zmieniają się z przebiegu na przebieg — gdyby były w ConfigMapie stałego wydania, każdy przebieg wymagałby `helm upgrade`.
- **Secret** — niepotrzebny: dane są publiczne, brak poświadczeń. Gdyby był potrzebny (np. klucze S3), utworzyłbym go poza repozytorium: `kubectl create secret generic s3-creds --from-literal=...` i odwołał się do jego nazwy w values (`existingSecret`). Secret w K8s to tylko base64, nie szyfrowanie — nie commitujemy go.

---

## 10. Obrazy: budowa, wersje, dostarczenie

- Jeden obraz dla wszystkich etapów (`python:3.12.8-slim-bookworm` + vaderSentiment + 4 skrypty); etap wybiera `command` w manifeście. Mniej budowania, jedno źródło prawdy, ~150 MB.
- **Konkretne tagi** (`1.0.0`, `1.0.1`, bazowy `3.12.8-slim-bookworm`), nigdy `latest`: `latest` jest ruchomy → nie wiadomo, co działa, rollback nic nie zmienia, a `imagePullPolicy` dla `latest` domyślnie wynosi `Always`.
- `1.0.1` różni się tylko `APP_VERSION` (widać w `GET /` i nagłówku `X-App-Version`) — wystarcza do pokazania upgrade/rollback. `ARG APP_VERSION` jest na końcu Dockerfile, więc wcześniejsze warstwy są z cache.
- **Dostarczenie do klastra:** k3d to węzły w kontenerach Dockera, które mają **własny** containerd i nie widzą obrazów z Dockera na Macu. `k3d image import` kopiuje obraz do każdego węzła. `imagePullPolicy: IfNotPresent` → kubelet użyje zaimportowanego obrazu i nie pójdzie do Docker Hub. (Alternatywa: lokalny rejestr `k3d registry create` — więcej kroków.)
- Kontener działa jako **użytkownik bez roota** (UID 10001, `runAsNonRoot: true`) — dobra praktyka; local-path tworzy katalogi z prawami 0777, więc zapis na PVC działa.
- **PID 1 i SIGTERM:** proces w kontenerze ma PID 1, a jądro nie stosuje domyślnej akcji „zakończ” dla sygnałów wysłanych do PID 1, jeśli proces nie zainstalował handlera. Python nie ma handlera SIGTERM → bez niego `kubectl delete pod` czekałby 30 s (`terminationGracePeriodSeconds`) na SIGKILL. Dlatego `handle_sigterm()` w `common.py` kończy proces od razu i loguje, że wynik częściowy nie został zapisany.

---

## 11. Trwałość danych: PV, PVC, StorageClass

- **PersistentVolumeClaim** — „zamówienie” na magazyn (rozmiar, tryb dostępu, klasa). **PersistentVolume** — konkretny magazyn. **StorageClass** + provisioner tworzą PV dynamicznie dla PVC.
- k3d/k3s ma domyślną klasę **`local-path`** (Rancher local-path-provisioner): PV to katalog na dysku **jednego węzła** (`/var/lib/rancher/k3s/storage/...` w kontenerze węzła). `volumeBindingMode: WaitForFirstConsumer` → PV powstaje na węźle, na którym zaplanowano pierwszy pod używający PVC; potem PV ma **nodeAffinity** do tego węzła.
- **Tryby dostępu:** RWO (ReadWriteOnce — montowanie na jednym *węźle*, ale wiele podów na tym węźle może korzystać), ROX, RWX (wiele węzłów naraz, np. NFS, CephFS), RWOP (jeden *pod*). local-path obsługuje tylko RWO.
- **Konsekwencja (do `kubectl get pods -o wide`):** wszystkie pody używające PVC — usługa i wszyscy wykonawcy — scheduler umieszcza na **tym samym węźle** (wynika to z nodeAffinity PV). Pipeline działa, ale **nie rozkłada się na wiele węzłów**. W k3d to nie boli (wszystkie węzły i tak dzielą jedną maszynę wirtualną Dockera), ale w prawdziwym klastrze ogranicza skalowanie do jednego węzła i stanowi pojedynczy punkt awarii.
- **Jak zrobić to „naprawdę” wielowęzłowo:** RWX (NFS / Longhorn / CephFS) albo magazyn obiektowy (S3/MinIO) — wtedy worker zapisuje obiekt `runs/<runId>/partials/part-i.json`, a usługa czyta przez HTTP. Wybrałem PVC, bo zadanie dopuszcza PVC, nie wymaga dodatkowych komponentów i poświadczeń.
- **Trwałość względem wymiany poda:** dane są na PV, nie w systemie plików kontenera → nowy pod usługi (po `delete pod`, upgrade, rollback) widzi te same wyniki. Dane giną dopiero po usunięciu PVC (np. `helm uninstall`/`delete namespace`, bo local-path ma `reclaimPolicy: Delete`) lub węzła.
- Usługa montuje PVC **tylko do odczytu** (`readOnly: true`) — nie może nic zepsuć w wynikach.

---

## 12. Idempotencja ponowień i brak podwójnego zliczania

Problem: pod może zginąć w trakcie (albo po zapisie, ale przed zgłoszeniem sukcesu) i partycja zostanie policzona ponownie. Jeśli workery *dopisywałyby* do wspólnego licznika, ponowienie policzyłoby partycję dwa razy.

Rozwiązanie (efekt „exactly-once” przy przetwarzaniu „at-least-once”):
1. **Klucz wyniku = (runId, indeks partycji)**: `runs/<runId>/partials/part-0000i.json`. Jedna partycja → jeden plik, niezależnie od liczby prób.
2. **Deterministyczny wynik**: ta sama partycja + ten sam model → te same liczności. Ponowny zapis nadpisuje plik **tą samą treścią**.
3. **Atomowy zapis**: zapis do `part-0000i.json.tmp-<pod>-<pid>` + `fsync` + `os.replace()` (atomowy `rename` w obrębie jednego systemu plików). Zabity w połowie pod zostawia co najwyżej plik tymczasowy, którego merge nie czyta; czytelnik widzi plik kompletny albo żaden.
4. **Merge czyta dokładnie pliki 0…N−1** (nie „wszystko z katalogu”) i sumuje każdy raz; brak któregoś → błąd zamiast niepełnego wyniku.
5. **Dowód**: `RESULT_SHA256` = SHA-256 kanonicznego JSON z licznościami. Przebieg z awarią ma ten sam SHA co przebieg bez awarii.

---

## 13. Pomiar skalowania

- **Warunki porównywalne:** ten sam zbiór (`amazon-120k-p6`, 120 000 recenzji, 6 partycji po 20 000), te same zasoby wykonawcy, ten sam obraz, świeży runId przy każdym przebiegu, zbiór przygotowany wcześniej (prepare i merge nie są mierzone).
- **Granice pomiaru:** od `metadata.creationTimestamp` do `status.completionTime` Joba `process-<runId>` (zegar API serwera, rozdzielczość 1 s). Obejmuje: planowanie podów, start kontenerów, import VADER, przetwarzanie, zapis, zgłoszenie ukończenia. Dodatkowo `work_span_seconds` = od startu pierwszej do końca ostatniej partycji (czas mierzony w podach) — pokazuje, ile zajmują narzuty startu.
- **Rzeczywista współbieżność:** `max_concurrency` liczona z przedziałów [start, koniec] partycji (algorytm „zamiatania”) — pokazuje, czy faktycznie działały 3 pody naraz (np. przy braku CPU scheduler mógłby uruchomić mniej).
- **Mediana** zamiast średniej — odporna na pojedynczy odstający przebieg (np. pierwszy, „zimny”).
- **Przepustowość** = rekordy / czas [rek/s]. **Przyspieszenie** S = mediana(p=1) / mediana(p=3). Efektywność = S / 3.
- **Oczekiwania:** 6 partycji i p=3 → 2 „fale” po 3 pody zamiast 6 kolejnych → idealnie S = 3. W praktyce mniej, bo:
  - **narzut startu poda** (planowanie, utworzenie kontenera, import Pythona) jest stały na partycję i przy p=1 występuje 6 razy po kolei, a przy p=3 częściowo się nakłada,
  - **prawo Amdahla:** S = 1 / ((1 − f) + f / n), gdzie f to część równoległa; część sekwencyjna (sterowanie Jobem, zgłaszanie ukończenia) ogranicza zysk,
  - **wspólne CPU:** wszystkie węzły k3d to kontenery na jednej VM Dockera; jeśli VM ma mało rdzeni albo coś innego zużywa CPU, 3 pody konkurują o procesor. Node `capacity.cpu` pokazuje CPU całej VM na każdym węźle (zawyżone 3×),
  - **nierówne partycje / ogon:** fala kończy się, gdy skończy najwolniejszy pod (różna długość tekstów),
  - **I/O:** wszystkie pody czytają/piszą na tym samym dysku (tu mało istotne — CPU dominuje),
  - przy bardzo małym obciążeniu narzuty dominują i przyspieszenie może być < 1 (dlatego profil pomiarowy ma 120 tys. rekordów, a nie próbkę).
- **Zgodność wyników:** wszystkie 6 przebiegów musi mieć identyczny `RESULT_SHA256` (bench.sh to sprawdza).

---

## 14. Awaria wykonawcy — co się dzieje krok po kroku

1. `kubectl delete pod <worker>` → API ustawia `deletionTimestamp`, kubelet wysyła SIGTERM.
2. Worker łapie SIGTERM, loguje „przerywam… wynik częściowy NIE został zapisany” i kończy się kodem 143 (pliku `part-0000i.json` nie ma, ewentualnie zostaje `.tmp`).
3. Kontroler Job widzi, że pod indeksu i zniknął bez sukcesu → `status.failed += 1` (≤ backoffLimit, więc Job dalej działa) i tworzy **nowy pod z tym samym indeksem** (`kubectl get pods -l job-name=... -w` pokazuje Terminating → nowy Pending → Running → Completed).
4. Nowy pod przetwarza partycję od początku i zapisuje wynik pod tym samym kluczem.
5. `kubectl describe job`: `Pods Statuses: 0 Active / 6 Succeeded / 1 Failed`, `Completed Indexes: 0-5`, zdarzenia `SuccessfulCreate` (o jedno więcej niż partycji — to pod zastępczy) i `Completed`; w `kubectl get events` widać też `Killing` dla usuniętego poda.
6. Merge → ten sam `RESULT_SHA256` co bez awarii → brak podwójnego zliczania i brak utraty danych.

Logi usuniętego poda giną razem z nim — dlatego skrypt zapisuje je **przed** usunięciem.

---

## 15. Aktualizacja i rollback usługi

- `helm upgrade sentiment chart/sentiment --reuse-values --set api.image.tag=1.0.1 --wait` → nowa rewizja Helm → zmieniony szablon poda → Deployment tworzy nowy ReplicaSet.
- **RollingUpdate** (domyślny): `maxSurge 25%`, `maxUnavailable 25%`; przy 1 replice zaokrąglenia dają surge = 1, unavailable = 0 → najpierw powstaje nowy pod, stary jest usuwany dopiero gdy nowy jest **Ready** (readiness!) → brak przerwy.
- `kubectl rollout status deployment/sentiment` — czeka na koniec rolloutu; `kubectl get rs` — stary RS z 0 replik, nowy z 1.
- `helm rollback sentiment` → rewizja N+1 z konfiguracją poprzedniej → obraz 1.0.0, znów rolling update.
- Weryfikacja: `GET /` zwraca wersję, `/result` nadal zwraca ten sam wynik (PVC), **liczba Jobów się nie zmienia** (Joby nie są częścią wydania).
- `--reuse-values` — zachowuje wartości z poprzedniej rewizji i dokłada `--set`; bez tego upgrade zresetowałby wszystko poza podanym `--set` do domyślnych.

---

## 16. Odtwarzalność

- `helm lint` (dla części stałej i z `renderJobs=true`) + `helm template` dla obu profili.
- Wszystko od zera w nowym namespace (`NS=pdm-fresh`): deploy → prepare → run → wynik → uninstall/delete. Działa, bo nic nie zależy od stanu sprzed (dane powstają w Jobie prepare na nowym PVC).
- **Dwa profile:** `values-sample.yaml` (22 rekordy, znany wynik, szybka prezentacja) i `values-bench.yaml` (120 tys. recenzji do pomiarów).
- Deterministyczność danych pomiarowych: pierwsze 30 000 linii każdego pliku kategorii (kolejność w pliku stała) + tasowanie z `seed=42`.
- Wersje przypięte: obraz bazowy, `vaderSentiment==3.3.2`, `requests==2.32.3`, tagi obrazów.

---

## 17. Dane

- **Amazon Reviews 2023** (McAuley Lab, UCSD; Hou i in., „Bridging Language and Items for Retrieval and Recommendation”, arXiv:2403.03952, 2024). Pliki `https://mcauleylab.ucsd.edu/public_datasets/data/amazon_2023/raw/review_categories/<Kategoria>.jsonl.gz`. Udostępnione do celów badawczych — w raporcie podaj cytowanie.
- Używam kategorii: All_Beauty, Digital_Music, Gift_Cards, Magazine_Subscriptions (małe pliki: 10–95 MB skompresowane), po 30 000 pierwszych recenzji. Prepare czyta strumieniowo (`gzip` na odpowiedzi HTTP) i przerywa po 30 000 liniach — nie pobiera całych plików.
- Pola użyte: `rating` (1–5), `title`, `text`; kategoria z nazwy pliku.

---

## 18. Bezpieczeństwo pracy na własnym komputerze

- Osobny klaster k3d (`pdm-mini`) = kontenery Dockera; usunięcie: `k3d cluster delete pdm-mini`.
- Wszystkie polecenia z jawnym `--context k3d-pdm-mini` i `-n <ns>` — nie da się przypadkiem zmienić innego klastra (np. firmowego) nawet, gdy bieżący kontekst kubectl wskazuje gdzie indziej.
- Dane w PVC wewnątrz węzła k3d, nie w katalogach Maca. Skrypty nie robią `rm` na hoście.
- Kontenery bez roota, usługa montuje dane tylko do odczytu.

---

## 19. Dlaczego tak, a nie inaczej — tabela decyzji

| Decyzja | Wybór | Alternatywa | Dlaczego |
| --- | --- | --- | --- |
| Model | VADER 3.3.2 | DistilBERT, TF-IDF+LR | gotowy, mały, deterministyczny, CPU-bound (widać skalowanie) |
| Obraz | 1 obraz, 4 skrypty | osobne obrazy na etap | mniej budowania i wersji; etap wybiera `command` |
| Serwer HTTP | `http.server` (stdlib) | Flask/FastAPI | zero zależności, wystarcza do GET JSON |
| Przetwarzanie | Indexed Job | kolejka + workery, Spark, operator | indeks = partycja, bez brokera; wbudowana regulacja `parallelism` i ponowienia |
| Klucz partycji | zakres po tasowaniu | kategoria, hash | równe partycje, niezależna liczba partycji |
| Agregacja | sumy liczności | średnia odsetków | poprawna dla partycji różnej wielkości |
| Magazyn | PVC local-path | MinIO/S3, NFS | wbudowany w k3d, bez poświadczeń; ograniczenie do 1 węzła opisane |
| Kolejność etapów | skrypt bash + `kubectl wait` | Argo, Helm hooks, initContainer czekający | najprostsze i jawne; hooks uruchamiałyby pipeline przy upgrade |
| Joby a Helm | `helm template` per przebieg | Joby w wydaniu | upgrade usługi nie startuje przebiegu; niezmienność Jobów |
| Idempotencja | klucz (run, partycja) + atomowy rename | licznik współdzielony / dopisywanie | ponowienie nadpisuje zamiast dodawać |
| Dostarczenie obrazu | `k3d image import` | rejestr | najmniej kroków lokalnie |
| Rozszerzenia (Prometheus, HPA) | pominięte | — | opcjonalne; priorytet: prostota |

---

## 20. Pytania, które mogą paść (z krótkimi odpowiedziami)

1. **Jak Service wie, do których podów wysłać ruch?** Po selektorze etykiet; EndpointSlice zawiera tylko pasujące pody w stanie Ready. U mnie selektor zawiera `component=api`, żeby wykluczyć pody Jobów.
2. **Co się stanie, gdy usunę pod Deploymentu?** ReplicaSet zauważy brak repliki i utworzy nowy pod (inna nazwa, często ten sam węzeł — tu na pewno, bo PV). Wynik nadal dostępny, bo jest na PVC.
3. **Czym różni się Job od Deploymentu?** Job dąży do określonej liczby udanych zakończeń i się kończy; Deployment utrzymuje stale działające repliki. Batch → Job, usługa → Deployment.
4. **Skąd pod wie, którą partycję liczyć?** Z `JOB_COMPLETION_INDEX` (Indexed Job). Indeks i → `part-0000i.jsonl`.
5. **Co oznacza `completions` i `parallelism`?** Liczba udanych zakończeń (= partycji) i maksymalna liczba podów naraz.
6. **Dlaczego nie podwójnie liczysz po ponowieniu?** Wynik częściowy ma deterministyczny klucz (run, partycja), jest zapisywany atomowo i nadpisywany; merge sumuje dokładnie N plików. Dowód: identyczny SHA wyniku.
7. **Co jeśli pod zginie w trakcie zapisu?** Zostanie plik `.tmp`, a `os.replace` się nie wykona → brak `part-i.json` → ponowienie go utworzy. Merge nie czyta `.tmp`.
8. **Co jeśli dwa pody tego samego indeksu działają naraz?** Oba zapisują tę samą treść pod tym samym kluczem atomowo; ostatni wygrywa, wynik ten sam.
9. **Dlaczego każdy przebieg ma nowy runId i nowy Job?** Job jest niezmienny i ma unikalną nazwę; nowe klucze wyników częściowych gwarantują, że stare partiale nie wpływają na pomiar.
10. **Dlaczego helm upgrade nie uruchamia pipeline'u?** Joby nie należą do wydania; są tworzone przez skrypt z `helm template`. Upgrade zmienia tylko ConfigMap/PVC/Deployment/Service.
11. **Readiness vs liveness?** Readiness decyduje o ruchu (usunięcie z endpointów), liveness o restarcie kontenera. Readiness sprawdza montowanie /data, liveness tylko proces.
12. **Czemu readiness nie sprawdza, czy jest wynik?** Bo przed pierwszym przebiegiem usługa byłaby niegotowa i `helm --wait` by się nie kończył; brak wyniku to stan aplikacji (404), nie awaria poda.
13. **Co robią requests i limits?** Requests → planowanie i gwarancja; limits → górna granica (CPU throttling, RAM → OOMKill). QoS Burstable.
14. **Dlaczego te same zasoby dla p=1 i p=3?** Żeby porównywać tylko wpływ równoległości.
15. **Czy magazyn działa na wielu węzłach?** local-path to RWO na jednym węźle; PV ma nodeAffinity, więc wszystkie pody lądują na jednym węźle (widać w `-o wide`). Działa, ale bez rozproszenia. Na wiele węzłów: RWX (NFS) lub S3/MinIO.
16. **RWO pozwala wielu podom?** Tak, jeśli są na tym samym węźle (RWO dotyczy węzła). Jeden pod naraz wymusza dopiero RWOP.
17. **Jak obraz trafia do klastra?** `docker build` lokalnie → `k3d image import` (kopiuje do containerd węzłów) → `imagePullPolicy: IfNotPresent`.
18. **Dlaczego nie `latest`?** Nieokreślona wersja, brak powtarzalności, rollback bez efektu, domyślnie `Always` pull.
19. **Co robi helm rollback?** Tworzy nową rewizję z manifestami wskazanej (domyślnie poprzedniej) rewizji; Deployment wraca do starego obrazu przez rolling update.
20. **Jak przebiega rolling update przy 1 replice?** maxSurge=1, maxUnavailable=0 → nowy pod, czekamy na Ready, potem usuwamy stary.
21. **Dlaczego mediana?** Odporna na odstające przebiegi (zimny start, chwilowe obciążenie Maca).
22. **Dlaczego przyspieszenie < 3?** Narzut startu podów, część sekwencyjna (Amdahl), wspólne CPU VM Dockera, ogon najwolniejszej partycji, granulacja 1 s.
23. **Co mierzysz dokładnie?** Od utworzenia Joba process do jego ukończenia (znaczniki czasu API). Prepare i merge poza pomiarem.
24. **Jak sprawdzasz rzeczywistą współbieżność?** `max_concurrency` z przedziałów czasu partycji + `kubectl get pods -o wide` w trakcie.
25. **Jak obsługujesz błędne rekordy?** Pomijam, liczę według przyczyny, loguję przykłady; nie przerywam przetwarzania. Wynik zawiera `invalid.by_reason`.
26. **Jak wiesz, że wynik jest poprawny?** Próbka z ręcznie policzonym `expected.json` (merge kończy się błędem przy niezgodności), niezależność od liczby partycji, zgodność SHA między przebiegami, `read = valid + invalid`.
27. **Dlaczego średnia średnich jest błędna?** Partycje mają różne liczności w kategorii; średnia odsetków waży partycje równo, a nie rekordy. Liczę Σpos/Σvalid.
28. **Jak działa VADER?** Leksykon słów z walencją + reguły (negacja, wzmacniacze, wielkie litery, „but”, wykrzykniki) → suma znormalizowana do compound ∈ [−1,1]; progi ±0.05.
29. **Po co ConfigMap, skoro to tylko kilka zmiennych?** Oddziela konfigurację od obrazu — zmiana progu nie wymaga przebudowy obrazu; checksum wymusza restart usługi po zmianie.
30. **Po co handler SIGTERM?** Python jako PID 1 ignoruje SIGTERM bez handlera → 30 s czekania na SIGKILL. Handler kończy od razu i loguje przerwanie.
31. **Dlaczego Python jest bez roota?** Zasada najmniejszych uprawnień; ucieczka z kontenera daje mniej. `runAsNonRoot` wymusza to po stronie K8s.
32. **Co się stanie, gdy merge uruchomię przed końcem process?** Zakończy się błędem „brak N wyników częściowych” — nie opublikuje niepełnego wyniku.
33. **Co przy `backoffLimit` przekroczonym?** Job → Failed, pozostałe pody są zatrzymywane; skrypt przerywa się i nie uruchamia merge.
34. **Dlaczego Indexed Job, a nie kolejka (Redis/RabbitMQ)?** Statyczny podział na znaną liczbę partycji nie wymaga dynamicznego przydziału; mniej komponentów. Kolejka miałaby sens przy nieznanej liczbie zadań lub bardzo nierównych partycjach (work stealing).
35. **Jak zrobić to w chmurze/produkcji?** Obraz w rejestrze, magazyn S3 (Secret z poświadczeniami spoza repo), RWX lub obiektowy, Argo Workflows/CronJob do orkiestracji, metryki w Prometheusie.
