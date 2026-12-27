# Teoria i uzasadnienie rozwiązań – Lab 3 (Docker)

Ten plik to notatki "do obrony" listy – teoria potrzebna do zrozumienia zadań oraz wyjaśnienie, czemu rozwiązania wyglądają tak, a nie inaczej. Pliki wykonawcze (Dockerfile, docker-compose.yml, publish.sh) są celowo bardzo minimalne – bez dodatkowych narzędzi, bez wieloetapowych obrazów, bez niepotrzebnych zależności – żeby ograniczyć liczbę rzeczy, które mogą się zepsuć, i żeby każdy element dało się łatwo wytłumaczyć.

---

## 1. Kontenery a maszyny wirtualne (teoria ogólna)

- **Maszyna wirtualna**: hipernadzorca (hypervisor) wirtualizuje sprzęt, na nim działa pełny system operacyjny gościa (własne jądro). Duża izolacja, ale duży narzut (tłumaczenie wywołań systemowych, instrukcji procesora, osobne jądro w pamięci).
- **Kontener**: aplikacje współdzielą jądro systemu hosta. Izolację zapewniają mechanizmy jądra Linux:
  - **namespaces** – izolują *widoczność* zasobów (każdy kontener "widzi" tylko swoje procesy, swoją sieć, swój system plików itd.). Najważniejsze typy: `pid` (procesy), `net` (interfejsy sieciowe, porty), `mnt` (punkty montowania/system plików), `uts` (hostname), `ipc` (komunikacja międzyprocesowa), `user` (mapowanie UID/GID), `cgroup`.
  - **cgroups (control groups)** – ograniczają *zużycie* zasobów (limit CPU, limit RAM, limit I/O) dla grupy procesów.
- Docker (od 2013) dodał na tych mechanizmach jądra Linux warstwę abstrakcji: obrazy wielowarstwowe, rejestr obrazów (Docker Hub), daemon (`dockerd`) do zarządzania cyklem życia kontenerów.
- **Docker vs containerd**: `containerd` to niskopoziomowy *runtime* kontenerów (zarządza cyklem życia kontenera, pobieraniem obrazów), a `runc` to narzędzie, które faktycznie tworzy namespaces/cgroups wg standardu **OCI** (Open Container Initiative). Docker Engine = `dockerd` (API, sieci, wolumeny, compose) + `containerd` + `runc` pod spodem. Pytanie "czym różni się Docker od containerd" to częsty "haczyk" – odpowiedź: Docker to szersza platforma, containerd jest jej częścią/komponentem (i może działać samodzielnie, np. w Kubernetes).

---

## 2. Zadanie 1 – Dockerfile z banerem ASCII

Plik: `Dockerfile`, `banner.txt`, `entrypoint.sh`.

### Dlaczego tak

- **`FROM alpine:3.20`** – Alpine to minimalny obraz bazowy (~5 MB), wystarczający, bo nie potrzebujemy żadnych dodatkowych narzędzi (nie instalujemy np. `figlet`/`cowsay`, tylko wypisujemy wcześniej przygotowany plik tekstowy `banner.txt` poleceniem `cat`). To zgodne z zasadą minimalizmu – mniej warstw, mniejszy obraz, mniej podatności.
- **`ARG BANNER_FILE=banner.txt`** – zmienna dostępna **tylko w czasie budowania obrazu** (`docker build`), nie istnieje już w działającym kontenerze. Użyta do wskazania, który plik z banerem skopiować do obrazu – pozwala np. zbudować inny obraz z innym banerem: `docker build --build-arg BANNER_FILE=inny_banner.txt .` bez zmiany Dockerfile.
- **`ENV GREETING_NAME=Wojtek`** – zmienna dostępna **w czasie działania kontenera** (i w czasie budowy). W przeciwieństwie do `ARG`, można ją nadpisać przy starcie kontenera (`docker run -e GREETING_NAME=Ktos ...`), bez przebudowywania obrazu.
- **`ADD banner.txt /app/banner.txt`** i **`ADD entrypoint.sh /app/entrypoint.sh`** – kopiowanie plików z kontekstu budowania do obrazu. Użyto `ADD` (bo zadanie wymaga tego słowa kluczowego), choć w praktyce dla zwykłego kopiowania lokalnych plików lepszą praktyką jest `COPY` (patrz Zadanie 2, pkt 3) – `ADD` nie jest tu potrzebne funkcjonalnie, tylko dydaktycznie.
- **`RUN chmod +x /app/entrypoint.sh`** – `RUN` wykonuje komendę **podczas budowania obrazu** i zapisuje jej efekt jako nową warstwę obrazu (w odróżnieniu od `CMD`/`ENTRYPOINT`, które wykonują się przy starcie kontenera).
- **`ENTRYPOINT ["/app/entrypoint.sh"]`** + **`CMD ["Miłego dnia!"]`** – `ENTRYPOINT` to "stała" komenda, którą kontener zawsze wykona. `CMD` to domyślny argument przekazany do tego skryptu (`$1` w `entrypoint.sh`). Dzięki temu:
  - `docker run <obraz>` → wypisze baner + "Witaj, Wojtek! Miłego dnia!"
  - `docker run <obraz> "Powodzenia!"` → nadpisuje tylko `CMD`, `ENTRYPOINT` się nie zmienia
  - `docker run --entrypoint sh <obraz>` → nadpisuje `ENTRYPOINT` (np. żeby wejść do kontenera inną komendą)

### Forma exec vs forma shell (częste pytanie)

`ENTRYPOINT ["/app/entrypoint.sh"]` to **forma exec** (JSON-array) – proces startuje jako PID 1 bezpośrednio, poprawnie odbiera sygnały (np. `SIGTERM` z `docker stop`). Forma shell (`ENTRYPOINT /app/entrypoint.sh`) owija komendę w `/bin/sh -c "..."`, przez co PID 1 to shell, a nie nasz proces – sygnały mogą nie trafić tam, gdzie powinny. Dlatego w zadaniu użyto formy exec.

---

## 3. Zadanie 2 – Odpowiedzi teoretyczne

Pełne odpowiedzi są w `zadanie2-odpowiedzi.md`. Tutaj dodatkowy kontekst "na pytania dodatkowe":

- **ENTRYPOINT vs CMD** – patrz wyżej. Dodatkowo: jeśli w Dockerfile jest tylko `CMD` (bez `ENTRYPOINT`), to `docker run <obraz> cokolwiek` **całkowicie zastępuje** `CMD`, a nie dodaje argument.
- **Nadpisywanie** – `CMD` nadpisuje się argumentami po nazwie obrazu, `ENTRYPOINT` flagą `--entrypoint`. Analogicznie `ENV` nadpisuje się `-e KEY=VALUE` lub `--env-file`, a `ARG` **nie da się nadpisać przy `docker run`** – tylko przy `docker build --build-arg`, bo `ARG` nie istnieje już w zbudowanym obrazie.
- **ADD vs COPY** – `ADD` dodatkowo: (1) pozwala podać URL jako źródło (pobiera plik z internetu), (2) automatycznie rozpakowuje lokalne archiwa (`.tar`, `.tar.gz` itd.) do katalogu docelowego. To "magiczne" zachowanie bywa zaskakujące i stanowi potencjalny wektor problemów (np. nieprzewidziana rozpakowana zawartość, brak kontroli nad pobieranym plikiem z sieci), więc oficjalna dokumentacja Dockera rekomenduje `COPY` jako domyślny wybór, a `ADD` tylko gdy faktycznie potrzeba jednej z tych dwóch dodatkowych funkcji.
- **Wielokrotne `FROM`** – to **multi-stage build**. Każde `FROM` zaczyna nowy etap (można nazwać aliasem `AS nazwa`). Pliki między etapami przenosi się `COPY --from=nazwa_etapu /sciezka /cel`. Typowy przykład: etap `builder` z pełnym SDK kompiluje aplikację, a etap finalny (np. `scratch` lub `alpine`) zawiera tylko skompilowany plik binarny – finalny obraz jest dużo mniejszy i nie zawiera narzędzi budujących (mniejsza powierzchnia ataku).

---

## 4. Zadanie 3 – `publish.sh` (budowanie i publikacja obrazu)

### Co robi skrypt i dlaczego tak

1. **Walidacja argumentu** – sprawdza, czy podano ścieżkę i czy plik istnieje, zanim cokolwiek zrobi (szybkie, bezpieczne niepowodzenie).
2. **`DOCKERHUB_USERNAME` jako zmienna środowiskowa**, a nie wpisany na stałe login – dzięki temu skrypt nie zawiera na trwałe cudzych/własnych danych konta, jest reużywalny i nie trzeba go edytować, żeby użyć innego konta. Uruchamia się np.:
   ```bash
   DOCKERHUB_USERNAME=mojlogin ./publish.sh ./Dockerfile
   ```
3. **`docker login`** – autoryzacja do Docker Hub. Hasło/token nigdy nie jest obsługiwane przez skrypt (nie jest przekazywane jako argument czy zapisywane w kodzie) – `docker login` sam poprosi o dane lub użyje już zapisanej sesji (Docker credential store), co jest bezpieczniejsze niż przechowywanie sekretu w pliku.
4. **`docker build -f <Dockerfile> -t <user>/<obraz>:<tag> <kontekst>`** – kontekst budowania to katalog, w którym leży Dockerfile (`dirname`), bo w tym katalogu są też pliki potrzebne do `ADD` (np. `banner.txt`).
5. **Nazewnictwo obrazu** `username/nazwa:tag` – to wymóg Docker Hub: obraz publiczny musi być zatagowany z prefiksem nazwy użytkownika/organizacji, inaczej `docker push` odmówi (próbowałby push do oficjalnej, zastrzeżonej przestrzeni nazw).
6. **`docker push`** – wysyła warstwy obrazu do rejestru. Warstwy, które już istnieją w rejestrze (np. bazowa `alpine`), nie są przesyłane ponownie – to efekt mechanizmu **cache warstw / content-addressable storage** (każda warstwa ma hash, Docker porównuje hashe lokalne i zdalne).

### Dlaczego skrypt NIE jest wykonywany automatycznie

Push obrazu do Docker Hub jest akcją widoczną publicznie i wiąże się z Twoim kontem – dlatego przygotowałem i pozostawiłem wykonanie (`docker login` + faktyczny `./publish.sh`) do Ciebie. Lokalny `docker build` możesz bezpiecznie przetestować samemu w każdej chwili, nic nie publikuje poza Twoją maszyną.

---

## 5. Zadanie 4 – `docker-compose.yml` (content + load-balancer + checker)

### Usługi

- **`content`** – `nginx:1.27-alpine` z domyślną stroną powitalną (nic nie trzeba konfigurować – to minimalna "treść WWW" z zadania).
- **`load-balancer`** – też `nginx:1.27-alpine`, ale z własnym configiem (`nginx-lb.conf` zamontowanym jako wolumen w `/etc/nginx/conf.d/default.conf`), który definiuje blok `upstream` wskazujący na `content:80` i `proxy_pass` do tego upstreamu. To jest najprostsza postać **reverse proxy / load balancer** w nginx.
- **`checker`** – `curlimages/curl` (bardzo mały, dedykowany obraz tylko z `curl`, bez całego systemu operacyjnego) w pętli `while true; curl ...; sleep 5; done`, odpytujący `load-balancer` co 5 sekund i logujący wynik.

### Kluczowe koncepcje do obrony

- **Sieć compose i DNS-based service discovery** – `docker compose` automatycznie tworzy sieć (tu jawnie nazwaną `lab3-net`, typ `bridge`) i podłącza do niej wszystkie usługi. W tej sieci każda usługa jest widoczna dla innych **pod swoją nazwą z `services:`** jako hostname (wewnętrzny DNS Dockera) – stąd `proxy_pass http://content_backend` (gdzie `content_backend` → `server content:80`) i `curl http://load-balancer:80` działają bez znania adresów IP. To właśnie zastępuje przestarzałe `links:` – `links` było potrzebne tylko w starej, domyślnej sieci `bridge` (bez automatycznego DNS); w sieciach definiowanych przez compose (i ogólnie w nazwanych sieciach user-defined) DNS między kontenerami działa od razu.
- **`depends_on`** – ustala **kolejność startu** kontenerów (np. `load-balancer` czeka, aż `content` zacznie się uruchamiać; `checker` czeka na `load-balancer`). **Ważne zastrzeżenie**: samo `depends_on` (bez `condition: service_healthy`) nie czeka, aż usługa będzie *faktycznie gotowa* (np. aż nginx zdąży załadować konfigurację) – tylko aż kontener wystartuje. Stąd ewentualne pierwsze niepowodzenia `checker` na starcie są normalne i to właśnie demonstruje sens polityki `restart`.
- **`restart: unless-stopped`** – polityka restartowania kontenera. Wybrana spośród: `no` (domyślna, nigdy), `always` (zawsze, nawet po ręcznym `docker stop` i restarcie demona), `on-failure` (tylko gdy kontener zakończy się błędem), `unless-stopped` (jak `always`, ale respektuje ręczne zatrzymanie – jeśli sam zatrzymasz kontener, nie wstanie automatycznie po restarcie Dockera). Wybrano `unless-stopped`, bo to typowy kompromis dla usług długożyjących: samonaprawa po awarii/restarcie hosta, ale bez "upartego" wracania, gdy ktoś świadomie zatrzyma usługę.
- **Load balancing – jak to realnie działa i ograniczenie**: blok `upstream` w nginx domyślnie rozkłada ruch metodą **round-robin** między wszystkimi serwerami w upstreamie. Żeby zobaczyć LB między kilkoma kopiami `content`, trzeba przeskalować usługę: `docker compose up --scale content=3`. **Pułapka, o którą mogą zapytać**: otwarty (darmowy) nginx rozwiązuje nazwę `content` w adresy IP **raz, przy starcie/reload**, więc kontenery `content` dodane przez `--scale` *po* starcie load-balancera nie zostaną automatycznie podjęte, dopóki nginx nie zostanie zrestartowany/przeładowany (`docker compose restart load-balancer`) – żeby DNS rozwiązał się od nowa. To różni się od NGINX Plus, który ma dynamiczny `resolver` do bieżącego odpytywania DNS.
- **Dlaczego `curlimages/curl`, a nie np. `alpine` + `apk add curl`** – to gotowy, bardzo mały obraz dedykowany tylko do uruchamiania `curl`, bez potrzeby własnego `RUN apk add`. Zgodne z zasadą "jak najmniej niepotrzebnych rzeczy w obrazie".
- **Porty** – tylko `load-balancer` publikuje port na hosta (`8080:80`), bo tylko przez niego powinien wchodzić ruch z zewnątrz (zgodnie z ideą load balancera jako jedynego punktu wejścia). `content` nie publikuje portu na hosta – jest dostępny wyłącznie wewnątrz sieci compose, co też jest bardziej bezpieczne (nie wystawiamy zbędnie usług na hosta).

---

## 6. Antycypowane pytania prowadzącego (szybki Q&A)

- *Czym różni się `docker-compose` (standalone) od `docker compose` (plugin)?* – `docker-compose` to starszy, osobny program (Python) instalowany dodatkowo; `docker compose` (bez myślnika) to nowszy plugin wbudowany w Docker CLI (Go), aktualny standard – stąd w zadaniu używamy `docker compose up`.
- *Co się stanie, jeśli usunę `networks:` z pliku?* – Compose i tak stworzy domyślną sieć `bridge` dla projektu i podłączy do niej wszystkie usługi z automatycznym DNS między nimi – jawne `networks:` tu służy głównie czytelności/nazewnictwu, nie jest ściśle wymagane do komunikacji.
- *Czy `ENV` ustawione w Dockerfile jest "na stałe"?* – Jest zapisane w metadanych obrazu jako wartość domyślna, ale każdy `docker run -e` może je nadpisać w konkretnym kontenerze bez zmiany obrazu.
- *Czym różni się obraz od kontenera?* – Obraz to niemodyfikowalny, wielowarstwowy szablon tylko do odczytu (wynik `docker build`). Kontener to uruchomiona instancja obrazu z dodaną warstwą zapisywalną (copy-on-write) i własnym stanem procesu/sieci (namespaces) – z jednego obrazu można uruchomić wiele niezależnych kontenerów.
- *Co to jest warstwa (layer) i cache budowania?* – Każda instrukcja Dockerfile (`RUN`, `COPY`/`ADD`, itd.) tworzy nową warstwę. Docker cache'uje warstwy po hashu – jeśli instrukcja i jej kontekst się nie zmieniły, warstwa jest reużywana z cache przy kolejnym `docker build`, co przyspiesza budowanie. Stąd dobra praktyka: instrukcje rzadziej się zmieniające (np. instalacja zależności) umieszcza się wyżej w Dockerfile, a te zmieniające się często (np. kopiowanie kodu źródłowego) – niżej.
