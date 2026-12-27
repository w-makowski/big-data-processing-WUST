# Instrukcja uruchomienia — Sentiment recenzji Amazon na Kubernetes

Wszystkie polecenia wykonuj z katalogu `mini-projekt-pdm-k8s/` (poza Zadaniem 1, które jest w `starter/`).

## 0. Przygotowanie i bezpieczeństwo

**Wymagane narzędzia** (Docker Desktop musi być uruchomiony):

```sh
brew install k3d helm          # kubectl już masz: /usr/local/bin/kubectl
docker version && k3d version && helm version && kubectl version --client
```

**Co projekt tworzy na Twoim komputerze i jak to usunąć:**

| Co | Gdzie | Jak usunąć |
| --- | --- | --- |
| Klaster `pdm-mini` (3 kontenery Dockera: 1 server + 2 agent) | Docker | `k3d cluster delete pdm-mini` |
| Wpis kontekstu `k3d-pdm-mini` | `~/.kube/config` | usuwany automatycznie przez `k3d cluster delete` |
| Obrazy `pdm-sentiment:1.0.0`, `1.0.1` (~150 MB) | Docker | `docker rmi pdm-sentiment:1.0.0 pdm-sentiment:1.0.1` |
| Dane (próbka, 120k recenzji, wyniki) | **wewnątrz klastra** (PVC), nie na dysku Maca | znikają razem z namespace'em/klastrem |
| Logi i CSV z pomiarów | `mini-projekt-pdm-k8s/results/` | zwykłe pliki tekstowe |

Zasady bezpieczeństwa wbudowane w skrypty:
- każde polecenie ma jawne `--context k3d-pdm-mini` i `-n pdm-sentiment` — skrypty nie dotkną innego klastra ani namespace'u (bez zmiany „bieżącego” kontekstu kubectl),
- skrypty niczego nie usuwają na dysku; jedyne usuwanie w skryptach to `kubectl delete pod` w demonstracji awarii,
- skrypt przerywa się, jeśli kontekst `k3d-pdm-mini` nie istnieje.

**Klaster** (ten sam co w starterze, jeśli już istnieje — pomiń):

```sh
k3d cluster create pdm-mini --agents 2 --wait --kubeconfig-switch-context=false
kubectl --context k3d-pdm-mini get nodes -o wide
```

Dla wygody (tylko w bieżącym terminalu) możesz ustawić skróty:

```sh
alias k='kubectl --context k3d-pdm-mini -n pdm-sentiment'
alias h='helm --kube-context k3d-pdm-mini -n pdm-sentiment'
```

---

## Zadanie 1 — Rozgrzewka (starter)

```sh
cd starter
# wykonaj kolejno polecenia z starter/README.md (manifesty -> Helm -> upgrade replicaCount=2 -> rollback -> uninstall)
cd ..
```

Co pokazać i wyjaśnić (szczegóły w `teoria.md`, rozdz. 1–3):
- `kubectl --context k3d-pdm-mini -n pdm-start get pods --show-labels` i `get endpoints nginx-service` — Service wybiera pody po etykiecie `app: nginx`,
- po `--set replicaCount=2`: `get deployment demo-nginx-example` → 2/2, po `rollback demo 1` → 1/1,
- `helm template demo ./helm/nginx-example --set replicaCount=5 | grep replicas` — jak wartość z values trafia do manifestu.

Na własnym przykładzie (po wdrożeniu Zad. 3): `k get pods --show-labels`, `k get endpoints sentiment` — Service `sentiment` wybiera tylko pody z `app.kubernetes.io/component=api`, a nie pody Jobów.

---

## Zadania 2–3 — Obrazy, chart, wdrożenie, pipeline na próbce

```sh
# 1) obrazy (1.0.0 i 1.0.1) + import do k3d
./scripts/build_images.sh

# 2) kontrola chartu (Zad. 7 też tego wymaga)
helm lint chart/sentiment
helm lint chart/sentiment -f profiles/values-bench.yaml --set renderJobs=true --set runId=lint
helm template sentiment chart/sentiment -n pdm-sentiment                      # część stała
helm template sentiment chart/sentiment -n pdm-sentiment -f profiles/values-sample.yaml \
  --set renderJobs=true --set runId=s1 --show-only templates/job-process.yaml   # Indexed Job

# 3) wdrożenie stałego wydania: ConfigMap, PVC, Deployment, Service
./scripts/deploy.sh

# 4) mała próbka: przygotowanie partycji -> process (Indexed Job) -> merge (+ kontrola z expected.json)
./scripts/prepare_data.sh profiles/values-sample.yaml
./scripts/run_pipeline.sh profiles/values-sample.yaml s1
#    w logu merge musi być:  CHECK OK - wynik zgodny z /app/sample/expected.json

# 5) wynik przez Service
./scripts/get_result.sh            # najnowszy
./scripts/get_result.sh s1         # konkretny przebieg
```

Ręcznie (jak w starterze): `k port-forward svc/sentiment 8080:80`, a w drugim terminalu `curl -s http://127.0.0.1:8080/result`.

Przydatne obserwacje do raportu:

```sh
k get jobs,pods -o wide
k get pods -l job-name=process-s1 -L batch.kubernetes.io/job-completion-index
k logs <nazwa-poda-workera>          # błędne rekordy i czas partycji
k describe job process-s1
```

(Opcjonalnie) wynik nie zależy od liczby partycji: skopiuj `profiles/values-sample.yaml` do `profiles/values-sample-p3.yaml`, ustaw w kopii `dataset: sample-p3` i `partitions: 3`, potem `./scripts/prepare_data.sh profiles/values-sample-p3.yaml` i `./scripts/run_pipeline.sh profiles/values-sample-p3.yaml s1p3` → też `CHECK OK`.

---

## Zadanie 4 — Trwałość danych

```sh
./scripts/get_result.sh s1 | head -20
k get pods -o wide                                 # kolumna NODE: wszystkie pody na tym samym węźle
k delete pod -l app.kubernetes.io/component=api    # wymiana poda usługi
k rollout status deployment/sentiment
k get pods -o wide                                 # nowy pod (inna nazwa), ten sam węzeł
./scripts/get_result.sh s1 | head -20              # ten sam wynik -> dane są na PVC, nie w podzie
k get pvc,pv -o wide
kubectl --context k3d-pdm-mini get pv -o jsonpath='{.items[*].spec.nodeAffinity}'; echo   # PV przypięty do węzła
```

Ponowienie bez podwójnego zliczania: pokazuje to Zadanie 6 (wynik po awarii = wynik bez awarii).

---

## Zadanie 5 — Skalowanie

```sh
./scripts/prepare_data.sh profiles/values-bench.yaml    # pobiera 4 x 30 000 recenzji (kilka minut, tylko raz)
./scripts/bench.sh                                      # 3x parallelism=1, 3x parallelism=3 (ok. 5–10 min)
```

Wynik: `results/bench-<data>.csv` (tabela), `results/bench-<data>-summary.txt` (mediany, rekordy/s, przyspieszenie, zgodność SHA), `results/bench-<data>-logs/` (logi, `-o wide` podów, zasoby węzłów).

Dodatkowo do raportu zanotuj: `docker info | grep -E 'CPUs|Total Memory'` (rzeczywiste zasoby — wszystkie węzły k3d dzielą tę samą maszynę wirtualną Dockera).

---

## Zadanie 6 — Awaria i aktualizacja

**Awaria wykonawcy** (argument = runId jakiegoś przebiegu z bench, np. z p=3):

```sh
./scripts/failure_demo.sh b1732900000-p3-r1
```

W drugim terminalu możesz na żywo obserwować: `k get pods -l job-name=fail-<...> -w` (nazwę zobaczysz w wyjściu skryptu). Dowody: `results/failure-fail-<ts>/` — logi poda przed usunięciem, logi nowego poda z tym samym indeksem, `describe-job.txt`, `events.txt`, `pods-watch.txt`, `summary.txt` (porównanie SHA).

Wersja ręczna na małej próbce (z opóźnieniem, żeby zdążyć usunąć pod):

```sh
helm template sentiment chart/sentiment -n pdm-sentiment -f profiles/values-sample.yaml --set renderJobs=true \
  --set runId=s2 --set pipeline.workerSleepSeconds=20 --show-only templates/job-process.yaml | k apply -f -
k get pods -l job-name=process-s2 -w          # (osobny terminal)
k logs <pod>                                  # przed usunięciem
k delete pod <pod>
k describe job process-s2
k logs <nowy-pod>
helm template sentiment chart/sentiment -n pdm-sentiment -f profiles/values-sample.yaml --set renderJobs=true \
  --set runId=s2 --show-only templates/job-merge.yaml | k apply -f -
k logs job/merge-s2                           # CHECK OK -> ten sam wynik co s1
```

**Aktualizacja i rollback usługi HTTP:**

```sh
./scripts/upgrade_demo.sh
```

Skrypt: `helm upgrade --set api.image.tag=1.0.1` → `rollout status` → `helm history` → `/` zwraca `"version": "1.0.1"` → `helm rollback` → znów `1.0.0`; po każdym kroku sprawdza `/result` i liczbę Jobów (nie rośnie — aktualizacja nie uruchamia pipeline'u). Zapis: `results/upgrade-<data>.txt`.

Ręcznie:

```sh
h upgrade sentiment chart/sentiment --reuse-values --set api.image.tag=1.0.1 --wait
k rollout status deployment/sentiment
h history sentiment
./scripts/get_result.sh > /dev/null && echo ok ; k get jobs
h rollback sentiment --wait            # bez numeru = poprzednia rewizja
h history sentiment
```

---

## Zadanie 7 — Odtwarzalność od nowego namespace'u

Wszystkie skrypty biorą namespace ze zmiennej `NS`:

```sh
export NS=pdm-fresh
./scripts/deploy.sh
./scripts/prepare_data.sh profiles/values-sample.yaml
./scripts/run_pipeline.sh profiles/values-sample.yaml s1     # CHECK OK
./scripts/get_result.sh
helm --kube-context k3d-pdm-mini -n pdm-fresh uninstall sentiment
kubectl --context k3d-pdm-mini delete namespace pdm-fresh
unset NS
```

Profile: `profiles/values-sample.yaml` (mała próbka, znany wynik) i `profiles/values-bench.yaml` (pomiarowy).

---

## Sprzątanie

```sh
helm --kube-context k3d-pdm-mini -n pdm-sentiment uninstall sentiment
kubectl --context k3d-pdm-mini delete namespace pdm-sentiment     # usuwa też Joby i PVC (dane)
k3d cluster delete pdm-mini                                       # cały klaster
docker rmi pdm-sentiment:1.0.0 pdm-sentiment:1.0.1
```

## (Opcjonalnie) test lokalny bez Kubernetesa

Niepotrzebny do oddania, ale pozwala szybko sprawdzić kod. Dane trafiają do `./_local_data` w katalogu projektu.

```sh
uv add -r app/requirements.txt
export DATA_DIR=$PWD/_local_data DATASET=sample-p4 SOURCE=sample PARTITIONS=4 RUN_ID=local1
uv run python app/prepare.py
for i in 0 1 2 3; do JOB_COMPLETION_INDEX=$i uv run python app/worker.py; done
EXPECTED_FILE=app/sample/expected.json uv run python app/merge.py     # CHECK OK
```

## Najczęstsze problemy

| Objaw | Przyczyna / rozwiązanie |
| --- | --- |
| `ErrImagePull` / `ImagePullBackOff` dla `pdm-sentiment` | obraz nie zaimportowany do k3d (klaster próbuje pobrać go z Docker Hub) → `./scripts/build_images.sh` |
| `helm upgrade --install` wisi na `--wait` | `k get pods`, `k describe pod <api>` — zwykle obraz albo PVC (`k get pvc`) |
| `field is immutable` przy apply Joba | Job o tej nazwie już istnieje → użyj nowego `runId` (albo `k delete job <nazwa>`) |
| `prepare-...` z błędem „istnieje z N partycjami” | zmieniono liczbę partycji przy tej samej nazwie zbioru → zmień `pipeline.dataset` |
| merge: „brak N wyników częściowych” | process nie skończył się sukcesem → `k describe job process-<id>` |
| prepare amazon: timeout/HTTP error | brak internetu w klastrze lub serwer UCSD niedostępny → ponów `prepare_data.sh` (Job jest idempotentny) |
