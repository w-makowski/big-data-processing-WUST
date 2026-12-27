build:
	cd ssh-test && docker compose up -d --build

down:
	cd ssh-test && docker compose down -v

ex-dst:
	cd ssh-test && docker exec -it lab2-host-dst sh

ex-src:
	cd ssh-test && docker exec -it lab2-host-src sh

copy:
	./copy.sh labuser@test-src:/home/labuser/data labuser@test-dst:/home/labuser/data some_file.txt
