1) Jaka jest różnica między `ENTRYPOINT` a `CMD`?

**Odpowiedź:**

`ENTRYPOINT` definiuje główną komendę, która zawsze zostanie wykonana przy starcie kontenera (jest "stały"). `CMD` definiuje domyślne argumenty/parametry (lub domyślną komendę, jeśli nie ma `ENTRYPOINT`), które mozna łatwo nadpisać przy `docker run`. Gdy obie instrukcje występują razem, `CMD` staje się domyślnymi argumentami przekazywanymi do `ENTRYPOINT`.

2) Jak każdą z powyższych opcji nadpisać podczas uruchamiania kontenera?

**Odpowiedź:**

- `CMD` nadpisujemy, podając po nazwie obrazu nowe argumenty: `docker run <obraz> <nowe argumenty>`
- `ENTRYPOINT` nadpisujemy flagą `--entrypoint`: `docker run --entrypoint <nowy_entrypoint> <obraz> <argumenty>`
- `ARG` nadpisujemy poprzez `--build-arg` (ale tylko podczas build, nie da się nadpisać przy `docker run`), bo ARG nie występuje juz w zbudowanym obrazie
- `ENV` nadpisje się przez `-e KEY=VALUE` lunb `--env-file`

3) Jaka jest różnica między `ADD` a `COPY`?

**Odpowiedź:**

`COPY` kopiuje pliki/katalogi tylko z lokalnego kontekstu budowania do obrazu – jest proste i przewidywalne. `ADD` robi to samo, ale ma dodatkowe funkcje: potrafi pobrać plik spod podanego URL oraz automatycznie rozpakowuje lokalne archiwa (tar/gzip/...) do katalogu docelowego. Ze względu na te "magiczne" zachowania, dobrą praktyką jest uzywanie `COPY`, a `ADD` tylko wtedy, gdy faktycznie potrzebna jest jedna z tych dodatkowych funkcji.

4) Czy tylko jedno słowo kluczowe `FROM` może występować w pojedynczym pliku Dockerfile?

**Odpowiedź:**

Nie - mozna uzyć wielu instrukcji `FROM` w jednym Dockerfile – jest to tzw. multi-stage build (budowanie wieloetapowe). Każde `FROM` rozpoczyna nowy, niezalezny etap budowania (mozna mu przypisać alias, np. `FROM golang:1.22 AS builder`), a pliki z jednego etapu mozna kopiować do kolejnego za pomocą `COPY --from=<etap>`. Pozwala to np. skompilować aplikację w cięzkim obrazie z narzędziami budującymi, a następnie przenieść tylko wynikowy plik binarny do lekkiego obrazu finalnego.

