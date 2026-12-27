# Podjęte kroki podczas uruchamiania projektu:

Po uruchomieniu i wykonaniu startera, wykonano następujące kroki w celu uruchomienia i przetestowania projektu:

0. Przygotowanie termianala

Ustawienie aliasów `k` i `h` uzywanych później w komendach:

```
alias k='kubectl --context k3d-pdm-mini -n pdm-sentiment'
alias h='helm --kube-context k3d-pdm-mini -n pdm-sentiment'
```

1. Narzędzia i zasoby

Wykonano komórkę:

```
docker version && k3d version && helm version && kubectl version --client
```

otrzymano: 

```
Client:
 Version:           27.5.1
 API version:       1.47
 Go version:        go1.22.11
 Git commit:        9f9e405
 Built:             Wed Jan 22 13:37:19 2025
 OS/Arch:           darwin/arm64
 Context:           desktop-linux

Server: Docker Desktop 4.38.0 (181591)
 Engine:
  Version:          27.5.1
  API version:      1.47 (minimum version 1.24)
  Go version:       go1.22.11
  Git commit:       4c9b3b0
  Built:            Wed Jan 22 13:41:25 2025
  OS/Arch:          linux/arm64
  Experimental:     false
 containerd:
  Version:          1.7.25
  GitCommit:        bcc810d6b9066471b0b6fa75f557a15a1cbf31bb
 runc:
  Version:          1.1.12
  GitCommit:        v1.1.12-0-g51d5e946
 docker-init:
  Version:          0.19.0
  GitCommit:        de40ad0
k3d version v5.9.0
k3s version v1.35.5-k3s1 (default)
version.BuildInfo{Version:"v4.3.3", GitCommit:"cd79a8946f4c14b5c153fe988f14d0b2fe32f11c", GitTreeState:"dirty", GoVersion:"go1.27.4", KubeClientVersion:"v1.37"}
Client Version: v1.31.4
Kustomize Version: v5.4.2
```

następnie:

```
docker info | grep -E 'CPUs|Total Memory'
```

```
WARNING: daemon is not using the default seccomp profile
 CPUs: 10
 Total Memory: 8.721GiB
```

3. Budowa obrazów

```
./scripts/build_images.sh 2>&1 | tee results/01-build.txt
```

Skrypt robi dwie rzeczy:

- docker build dwa razy: obrazy pdm-sentiment:1.0.0 i 1.0.1. Różnią się tylko zmienną APP_VERSION. Dwie wersje są potrzebne do upgrade i rollbacku w kroku 12.

- k3d image import kopiuje obrazy do węzłów klastra. Bez tego k8s próbowałby pobrać pdm-sentiment z Docker Hub i pokazałby ErrImagePull

Wywołanie:

```
docker image ls pdm-sentiment
```

zwróciło:

```
REPOSITORY      TAG       IMAGE ID       CREATED              SIZE
pdm-sentiment   1.0.0     c094749265c4   About a minute ago   217MB
pdm-sentiment   1.0.1     447304249423   About a minute ago   217MB
```

4. Kontrola chartu (wymaganie 7)

```
helm lint chart/sentiment 2>&1 | tee results/02-lint.txt
helm lint chart/sentiment -f profiles/values-bench.yaml --set renderJobs=true --set runId=lint
helm template sentiment chart/sentiment -n pdm-sentiment > results/03-template-stale.yaml
helm template sentiment chart/sentiment -n pdm-sentiment -f profiles/values-sample.yaml \
  --set renderJobs=true --set runId=s1 --show-only templates/job-process.yaml
```

- `helm lint` sprawdza chart pod kątem błędów. Druga wersja sprawdza tez szablony Jobów, które nbormalnie są wyłączone przez `renderJobs=False`.
- `helm template` bez `renderJobs` pokazuje tylko część stałą (ConfigMap, PVC, Deployment, Service). Nic nie trafia do klastra
- `helm template ... --show-only templates/job-process.yaml` pokazuje indexed Job

ostatnia komenda daje (fragment):
```
spec:
  completionMode: Indexed
  completions: 4     # liczba partycji
  parallelism: 2    # liczba wykonawców jednocześnie
```

5. Wdrozenie całej części

```
./scripts/deploy.sh 2>&1 | tee results/04-deploy.txt
```

Wykonuje `helm upgrade --install sentiment ... --create-namespace --wait --timeout 3m` i potem `get deploy,svc,pvc,cm,pods -o wide`. Namespace pdm-sentiment powstaje sam

6. Próbka: przygotowanie danych (etap 0)

```
./scripts/prepare_data.sh profiles/values-sample.yaml 2>&1 | tee results/05-prepare-sample.txt
```

Skrypt renderuje Job `prepare-sample-p4`, wysyła go do klastra, czeka na zakończenie i wypisuje logi poda. Pod dzieli 22 rekordy z `reviews_sample.jsonl` na 4 partycje i zapisuje je na PVC razem z manifest.json.

7. Próbka: pipeline (etapy 1 i 2)

```
./scripts/run_pipeline.sh profiles/values-sample.yaml s1 2>&1 | tee results/06-run-s1.txt
```

Argument `s1` to `runId`, identyfikator przebiegu. Dla każdego nowego uruchomienia musi być inny, bo Job `process-s1` już będzie istniał. Skrypt:

- tworzy Indexed Job `process-s1` (4 pody, po 2 naraz) i czeka na Complete,
- wypisuje listę podów z węzłami,
- tworzy Job merge-s1, czeka i wypisuje jego logi.

Do raportu:

JOby i pody:

```
k get jobs,pods -o wide
```

```
NAME                          STATUS     COMPLETIONS   DURATION   AGE     CONTAINERS   IMAGES                SELECTOR
job.batch/merge-s1            Complete   1/1           3s         108s    merge        pdm-sentiment:1.0.0   batch.kubernetes.io/controller-uid=10d2e757-850a-4b2f-a5db-ced5b862f2fc
job.batch/prepare-sample-p4   Complete   1/1           3s         4m41s   prepare      pdm-sentiment:1.0.0   batch.kubernetes.io/controller-uid=e5a2d0f3-05b9-4e7a-b968-70bd1aeb3514
job.batch/process-s1          Complete   4/4           7s         117s    worker       pdm-sentiment:1.0.0   batch.kubernetes.io/controller-uid=dcab81b4-bb10-4024-94a4-9cbf6493a99c

NAME                            READY   STATUS      RESTARTS   AGE     IP           NODE                   NOMINATED NODE   READINESS GATES
pod/merge-s1-tk95j              0/1     Completed   0          108s    10.42.4.12   k3d-pdm-mini-agent-0   <none>           <none>
pod/prepare-sample-p4-rw4q8     0/1     Completed   0          4m41s   10.42.4.7    k3d-pdm-mini-agent-0   <none>           <none>
pod/process-s1-0-7xjcs          0/1     Completed   0          116s    10.42.4.8    k3d-pdm-mini-agent-0   <none>           <none>
pod/process-s1-1-qzmbl          0/1     Completed   0          116s    10.42.4.9    k3d-pdm-mini-agent-0   <none>           <none>
pod/process-s1-2-q4cgz          0/1     Completed   0          113s    10.42.4.10   k3d-pdm-mini-agent-0   <none>           <none>
pod/process-s1-3-tjz59          0/1     Completed   0          113s    10.42.4.11   k3d-pdm-mini-agent-0   <none>           <none>
pod/sentiment-7d457b767-nxbr8   1/1     Running     0          13m     10.42.4.6    k3d-pdm-mini-agent-0   <none>           <none>
```

dołozenie kolumny z indeksem partycji:

```
k get pods -l job-name=process-s1 -L batch.kubernetes.io/job-completion-index
```

```
NAME                 READY   STATUS      RESTARTS   AGE    JOB-COMPLETION-INDEX
process-s1-0-7xjcs   0/1     Completed   0          4m9s   0
process-s1-1-qzmbl   0/1     Completed   0          4m9s   1
process-s1-2-q4cgz   0/1     Completed   0          4m6s   2
process-s1-3-tjz59   0/1     Completed   0          4m6s   3
```

Logi workera:

```
k logs <nazwa-poda-workera>          # błędne rekordy i czas partycji
```

Stan kontrolera JOb:

```
k describe job process-s1
```

```
Name:               process-s1
Namespace:          pdm-sentiment
Selector:           batch.kubernetes.io/controller-uid=dcab81b4-bb10-4024-94a4-9cbf6493a99c
Labels:             app.kubernetes.io/component=worker
                    app.kubernetes.io/instance=sentiment
                    app.kubernetes.io/managed-by=Helm
                    app.kubernetes.io/name=sentiment
                    helm.sh/chart=sentiment-0.1.0
                    pdm/run-id=s1
Annotations:        <none>
Parallelism:        2
Completions:        4
Completion Mode:    Indexed
Suspend:            false
Backoff Limit:      6
Start Time:         Sun, 27 Dec 2026 19:49:53 +0100
Completed At:       Sun, 27 Dec 2026 19:50:00 +0100
Duration:           7s
Pods Statuses:      0 Active (0 Ready) / 4 Succeeded / 0 Failed
Completed Indexes:  0-3
Pod Template:
  Labels:  app.kubernetes.io/component=worker
           app.kubernetes.io/instance=sentiment
           app.kubernetes.io/name=sentiment
           batch.kubernetes.io/controller-uid=dcab81b4-bb10-4024-94a4-9cbf6493a99c
           batch.kubernetes.io/job-name=process-s1
           controller-uid=dcab81b4-bb10-4024-94a4-9cbf6493a99c
           job-name=process-s1
           pdm/run-id=s1
  Containers:
   worker:
    Image:      pdm-sentiment:1.0.0
    Port:       <none>
    Host Port:  <none>
    Command:
      python
      worker.py
    Limits:
      cpu:     1
      memory:  256Mi
    Requests:
      cpu:     500m
      memory:  192Mi
    Environment Variables from:
      sentiment-config  ConfigMap  Optional: false
    Environment:
      RUN_ID:                s1
      DATASET:               sample-p4
      PARTITIONS:            4
      WORKER_SLEEP_SECONDS:  0
    Mounts:
      /data from data (rw)
  Volumes:
   data:
    Type:          PersistentVolumeClaim (a reference to a PersistentVolumeClaim in the same namespace)
    ClaimName:     sentiment-data
    ReadOnly:      false
  Node-Selectors:  <none>
  Tolerations:     <none>
Events:
  Type    Reason            Age    From            Message
  ----    ------            ----   ----            -------
  Normal  SuccessfulCreate  5m54s  job-controller  Created pod: process-s1-0-7xjcs
  Normal  SuccessfulCreate  5m54s  job-controller  Created pod: process-s1-1-qzmbl
  Normal  SuccessfulCreate  5m51s  job-controller  Created pod: process-s1-2-q4cgz
  Normal  SuccessfulCreate  5m51s  job-controller  Created pod: process-s1-3-tjz59
  Normal  Completed         5m48s  job-controller  Job completed
```

8. Odczyt wyniku przez Service

```
./scripts/get_result.sh s1 | tee results/07-result-s1.json
```

Funkcja `svc_get` robi tymczasowy `port-forward`, pobiera `/result?run=s1` przez curl i zamyka tunel. Zwraca JSON z odsetkami per kategoria. Bez argumentu skrypt zwraca najnowszy wynik `(/result)`.

9. Trwałość danych (wymaganie 4)

./scripts/get_result.sh s1 | head -20

```
{
  "counts": {
    "categories": {
      "Books": {
        "agree": 7,
        "negative": 2,
        "neutral": 2,
        "positive": 4,
        "rating_positive": 5,
        "valid": 8
      },
      "Electronics": {
        "agree": 5,
        "negative": 3,
        "neutral": 1,
        "positive": 2,
        "rating_positive": 3,
        "valid": 6
      },
      "Gift_Cards": {
```

k get pods -o wide

```
NAME                        READY   STATUS      RESTARTS   AGE   IP           NODE                   NOMINATED NODE   READINESS GATES
merge-s1-tk95j              0/1     Completed   0          22m   10.42.4.12   k3d-pdm-mini-agent-0   <none>           <none>
prepare-sample-p4-rw4q8     0/1     Completed   0          25m   10.42.4.7    k3d-pdm-mini-agent-0   <none>           <none>
process-s1-0-7xjcs          0/1     Completed   0          22m   10.42.4.8    k3d-pdm-mini-agent-0   <none>           <none>
process-s1-1-qzmbl          0/1     Completed   0          22m   10.42.4.9    k3d-pdm-mini-agent-0   <none>           <none>
process-s1-2-q4cgz          0/1     Completed   0          22m   10.42.4.10   k3d-pdm-mini-agent-0   <none>           <none>
process-s1-3-tjz59          0/1     Completed   0          22m   10.42.4.11   k3d-pdm-mini-agent-0   <none>           <none>
sentiment-7d457b767-nxbr8   1/1     Running     0          33m   10.42.4.6    k3d-pdm-mini-agent-0   <none>           <none>
```

---

Wymiana poda usługi:

k delete pod -l app.kubernetes.io/component=api

```
pod "sentiment-7d457b767-nxbr8" deleted
```

k rollout status deployment/sentiment

```
deployment "sentiment" successfully rolled out
```

k get pods -o wide

```
NAME                        READY   STATUS      RESTARTS   AGE   IP           NODE                   NOMINATED NODE   READINESS GATES
merge-s1-tk95j              0/1     Completed   0          24m   10.42.4.12   k3d-pdm-mini-agent-0   <none>           <none>
prepare-sample-p4-rw4q8     0/1     Completed   0          27m   10.42.4.7    k3d-pdm-mini-agent-0   <none>           <none>
process-s1-0-7xjcs          0/1     Completed   0          24m   10.42.4.8    k3d-pdm-mini-agent-0   <none>           <none>
process-s1-1-qzmbl          0/1     Completed   0          24m   10.42.4.9    k3d-pdm-mini-agent-0   <none>           <none>
process-s1-2-q4cgz          0/1     Completed   0          24m   10.42.4.10   k3d-pdm-mini-agent-0   <none>           <none>
process-s1-3-tjz59          0/1     Completed   0          24m   10.42.4.11   k3d-pdm-mini-agent-0   <none>           <none>
sentiment-7d457b767-k79v5   1/1     Running     0          68s   10.42.4.13   k3d-pdm-mini-agent-0   <none>           <none>
```

widoczny tu jest nowy pod (inna nazwa), ale ten sam węzeł

---

./scripts/get_result.sh s1 | head -20 (wykonane od razu)

```
curl: (52) Empty reply from server
```

./scripts/get_result.sh s1 | head -20 (wykonane po chwili)

```
{
  "counts": {
    "categories": {
      "Books": {
        "agree": 7,
        "negative": 2,
        "neutral": 2,
        "positive": 4,
        "rating_positive": 5,
        "valid": 8
      },
      "Electronics": {
        "agree": 5,
        "negative": 3,
        "neutral": 1,
        "positive": 2,
        "rating_positive": 3,
        "valid": 6
      },
      "Gift_Cards": {
```

otrzymano ten sam wynik -> dane są w PVC, a nie w podzie

---

k get pvc,pv -o wide

```
NAME                                   STATUS   VOLUME                                     CAPACITY   ACCESS MODES   STORAGECLASS   VOLUMEATTRIBUTESCLASS   AGE   VOLUMEMODE
persistentvolumeclaim/sentiment-data   Bound    pvc-bfc56a95-2fdc-4f36-b449-12e3ce77bbac   1Gi        RWO            local-path     <unset>                 39m   Filesystem

NAME                                                        CAPACITY   ACCESS MODES   RECLAIM POLICY   STATUS   CLAIM                          STORAGECLASS   VOLUMEATTRIBUTESCLASS   REASON   AGE   VOLUMEMODE
persistentvolume/pvc-bfc56a95-2fdc-4f36-b449-12e3ce77bbac   1Gi        RWO            Delete           Bound    pdm-sentiment/sentiment-data   local-path     <unset>                          39m   Filesystem
```

kubectl --context k3d-pdm-mini get pv -o jsonpath='{.items[*].spec.nodeAffinity}'; echo

```
{"required":{"nodeSelectorTerms":[{"matchExpressions":[{"key":"kubernetes.io/hostname","operator":"In","values":["k3d-pdm-mini-agent-0"]}]}]}}
```

wypisanie `nodeAffinity` dysku PV. Pokazuje to, ze dysk przypięty jest do konkretnego węzła, dlatego `local-path` (RWO) nie działa dla podów na róznych węzłach.

10. Pomiar skalowania (wymaganie 5)

```
./scripts/prepare_data.sh profiles/values-bench.yaml 2>&1 | tee results/08-prepare-bench.txt
```

Pobiera z internetu 4 kategorie x 30k recenzji i dzieli na 6 partycji.

"bytes": 41041759, "partition_key": "zakres numerów rekordów (review_id) po deterministycznym tasowaniu"

---

```
./scripts/bench.sh
```

Wykonuje 6 przebiegów: 3 z `parallelism=1` i 3 z `parallelism=3`. Kazdy ma nowy `runId` i ten sam zbiór oraz te same zasoby workera. Wypisuje po jednej lini CSV na przebieg, a na końcu podsumowanie.

Wyniki: 

```
=== b1798399458-p1-r1 (parallelism=1) ===
b1798399458-p1-r1,1,43,38.63,120000,2790.7,1,9db2513822b60accba0bb87a4f9a3d049f6b512aab534defaf427b72535a7c19
=== b1798399506-p1-r2 (parallelism=1) ===
b1798399506-p1-r2,1,42,38.35,120000,2857.1,1,9db2513822b60accba0bb87a4f9a3d049f6b512aab534defaf427b72535a7c19
=== b1798399554-p1-r3 (parallelism=1) ===
b1798399554-p1-r3,1,43,39.23,120000,2790.7,1,9db2513822b60accba0bb87a4f9a3d049f6b512aab534defaf427b72535a7c19
=== b1798399605-p3-r1 (parallelism=3) ===
b1798399605-p3-r1,3,15,11.9,120000,8000.0,3,9db2513822b60accba0bb87a4f9a3d049f6b512aab534defaf427b72535a7c19
=== b1798399627-p3-r2 (parallelism=3) ===
b1798399627-p3-r2,3,15,11.59,120000,8000.0,3,9db2513822b60accba0bb87a4f9a3d049f6b512aab534defaf427b72535a7c19
=== b1798399648-p3-r3 (parallelism=3) ===
b1798399648-p3-r3,3,15,11.21,120000,8000.0,3,9db2513822b60accba0bb87a4f9a3d049f6b512aab534defaf427b72535a7c19

Zbiór: 120000 rekordów, 6 partycji. Węzły: NODE                    CPU   MEM;k3d-pdm-mini-agent-0    10    9145028Ki;k3d-pdm-mini-agent-1    10    9145028Ki;k3d-pdm-mini-server-0   10    9145028Ki;
Mediana p=1: 43s  (2790.7 rek/s)
Mediana p=3: 15s  (8000.0 rek/s)
Przyspieszenie (mediana p=1 / mediana p=3): 2.87
Zgodność wyników: OK - wszystkie przebiegi mają identyczny RESULT_SHA256
```

11. Awaria wykonawcy (wymaganie 6a)

Dla wybranego `runId` przebiegu z pliku CSV

```
./scripts/failure_demo.sh b1798399605-p3-r1
```

Skrypt:

- uruchamia nowy Job `process-fail-<ts>` 
- czeka az pierwszy pod będzie Running i po 3 sekundach go usuwa (`kubectl delete pod`)
- czeka az Job się zakończy (kontroler Job tworzy nowy pod z tym samym indeksem)
- odpala merge i porównuje SHA wyniku z przebiegiem wzrocowym

wykonano to dwa razy:

- Przebieg fail-1798403525 (główny). Pod aktywny zabity w trakcie (KILL_AFTER=1). Kontroler ponowił indeks 0 od zera, a wynik jest identyczny z wzorcowym. Dowód: log ofiary urywa się w połowie, status Error, 1 Failed, Completed Indexes: 0-5, zgodne SHA.
- Przebieg fail-1798403129 (dodatkowy). Ofiara zdążyła zapisać wynik, a mimo to kontroler uruchomił zamiennik. Ten nadpisał ten sam plik (już istnieje - nadpisuję) i nic nie zostało policzone podwójnie. To pokazuje idempotencję zapisu.

12. Aktualizacja i rollback (wymaganie 6b)

```
./scripts/upgrade_demo.sh
```

Skrypt wykonuj epo kolei:

- `helm history` i `curl / ` (wersja 1.0.0)
- `helm updgrade --set api.image.tag=1.0.1` i `rollout status`. Kubernetes stopniowo wymienia pod na nową wersję
- sprawdzenie, ze `/` pokazuje `1.0.1`, a `/result` nadal dziala (HTTP 200)
- `helm rollback`, czyli powrót do `1.0.0` i te same sprawdzenia
- liczenie Jobów przed i po. Liczba Jobów nie ma się zmieniać, co dowodzi, ze aktualizacja usługi nie uruchamia pipeliene'u

Cały zapis idzie do `results/upgrade-<data>.txt`

w folderze znajdują się trzy rózne pliki (zawierają przerwane przebiegi z powodu błędu w kodzie który naprawiono). Przyczyną błedu było to, ze tunel startował tak: `k port-forward ... & `, poprawiono na pełne bezpośrednie wywołanie `kubectl`

13. Świezy namespace (wymaganie 7)

Sprawdza czy instrukcja działa od zera:

```
export NS=pdm-fresh
./scripts/deploy.sh
./scripts/prepare_data.sh profiles/values-sample.yaml
./scripts/run_pipeline.sh profiles/values-sample.yaml s1
./scripts/get_result.sh
helm --kube-context k3d-pdm-mini -n pdm-fresh uninstall sentiment
kubectl --context k3d-pdm-mini delete namespace pdm-fresh
unset NS
```

Zmienna `NS` zmienia namespace we wszystkich skryptach. `runId` `s1` moze sie powtórzyc, bo to inny namespace. Obrazy nie wymagają ponownego importu, bo są juz w klastrze

- deploy:

```
Release "sentiment" does not exist. Installing it now.
NAME: sentiment
LAST DEPLOYED: Sun Dec 27 22:09:59 2026
NAMESPACE: pdm-fresh
STATUS: deployed
REVISION: 1
DESCRIPTION: Install complete
TEST SUITE: None
...
```

- prepare_data:

```
Utworzono/istnieje: job.batch/prepare-sample-p4 - czekam na ukończenie...
2026-12-27T21:11:12 [prepare-sample-p4-dsz6w] gotowe: {"dataset": "sample-p4", "source": "sample", "categories": "z pliku próbki", "per_category": null, "seed": null, "records": 22, "partitions": 4, "partition_sizes": [5, 6, 5, 6], "bytes": 2515, "partition_key": "zakres numerów rekordów (review_id) po deterministycznym tasowaniu"}
```

- run_pipeline:

```
22:11:54 start job.batch/process-s1
22:12:03 ukończono job.batch/process-s1
NAME                 READY   STATUS      RESTARTS   AGE   IP           NODE                   NOMINATED NODE   READINESS GATES
process-s1-0-fr6ml   0/1     Completed   0          8s    10.42.4.83   k3d-pdm-mini-agent-0   <none>           <none>
process-s1-1-kwmgw   0/1     Completed   0          8s    10.42.4.82   k3d-pdm-mini-agent-0   <none>           <none>
process-s1-2-gp9n6   0/1     Completed   0          5s    10.42.4.84   k3d-pdm-mini-agent-0   <none>           <none>
process-s1-3-gxvz7   0/1     Completed   0          5s    10.42.4.85   k3d-pdm-mini-agent-0   <none>           <none>
22:12:03 start job.batch/merge-s1
2026-12-27T21:12:04 [merge-s1-8txq6] wynik zapisany
{
  "summary": {
    "Books": {
      "reviews": 8,
      "positive_share": 0.5,
      "negative_share": 0.25,
      "neutral_share": 0.25,
      "rating_positive_share": 0.625,
      "agreement_with_rating": 0.875
    },
    "Electronics": {
      "reviews": 6,
      "positive_share": 0.3333,
      "negative_share": 0.5,
      "neutral_share": 0.1667,
      "rating_positive_share": 0.5,
      "agreement_with_rating": 0.8333
    },
    "Gift_Cards": {
      "reviews": 3,
      "positive_share": 0.3333,
      "negative_share": 0.3333,
      "neutral_share": 0.3333,
      "rating_positive_share": 0.6667,
      "agreement_with_rating": 0.6667
    }
  },
  "invalid": {
    "total": 5,
    "by_reason": {
      "bad_rating": 1,
      "empty_text": 1,
      "invalid_json": 1,
      "missing_category": 1,
      "missing_text": 1
    }
  }
}
RESULT_SHA256=113fd1acf7236b4618b991047fdeb1183ab17a90b25df2f95287b774e0e0f08e
RECORDS_READ=22
RECORDS_VALID=17
MAX_CONCURRENCY=2
WORK_SPAN_SECONDS=3.29
2026-12-27T21:12:04 [merge-s1-8txq6] CHECK OK - wynik zgodny z /app/sample/expected.json
```

- results:

```
{
  "counts": {
    "categories": {
      "Books": {
        "agree": 7,
        "negative": 2,
        "neutral": 2,
        "positive": 4,
        "rating_positive": 5,
        "valid": 8
      },
      "Electronics": {
        "agree": 5,
        "negative": 3,
        "neutral": 1,
        "positive": 2,
        "rating_positive": 3,
        "valid": 6
      },
      "Gift_Cards": {
        "agree": 2,
        "negative": 1,
        "neutral": 1,
        "positive": 1,
        "rating_positive": 2,
        "valid": 3
      }
    },
    "invalid": {
      "by_reason": {
        "bad_rating": 1,
        "empty_text": 1,
        "invalid_json": 1,
        "missing_category": 1,
        "missing_text": 1
      },
      "total": 5
    }
  },
  "dataset": "sample-p4",
  "generated_at": "2026-12-27T21:12:04Z",
  "max_concurrency": 2,
  "model": "vaderSentiment==3.3.2 (leksykon VADER, Hutto & Gilbert 2014)",
  "overall_positive_share": 0.4118,
  "partitions": 4,
  "question": "Jaki odsetek recenzji model klasyfikuje jako pozytywne w każdej kategorii?",
  "records": {
    "invalid": 5,
    "read": 22,
    "valid": 17
  },
  "result_sha256": "113fd1acf7236b4618b991047fdeb1183ab17a90b25df2f95287b774e0e0f08e",
  "run_id": "s1",
  "summary": {
    "Books": {
      "agreement_with_rating": 0.875,
      "negative_share": 0.25,
      "neutral_share": 0.25,
      "positive_share": 0.5,
      "rating_positive_share": 0.625,
      "reviews": 8
    },
    "Electronics": {
      "agreement_with_rating": 0.8333,
      "negative_share": 0.5,
      "neutral_share": 0.1667,
      "positive_share": 0.3333,
      "rating_positive_share": 0.5,
      "reviews": 6
    },
    "Gift_Cards": {
      "agreement_with_rating": 0.6667,
      "negative_share": 0.3333,
      "neutral_share": 0.3333,
      "positive_share": 0.3333,
      "rating_positive_share": 0.6667,
      "reviews": 3
    }
  },
  "work_span_seconds": 3.29,
  "workers": [
    {
      "partition": 0,
      "pod": "process-s1-0",
      "records": 5,
      "seconds": 0.0
    },
    {
      "partition": 1,
      "pod": "process-s1-1",
      "records": 6,
      "seconds": 0.0
    },
    {
      "partition": 2,
      "pod": "process-s1-2",
      "records": 5,
      "seconds": 0.0
    },
    {
      "partition": 3,
      "pod": "process-s1-3",
      "records": 6,
      "seconds": 0.0
    }
  ]
}
```

- uninstall

```
release "sentiment" uninstalled
```

- delete

```
namespace "pdm-fresh" deleted
```
