FROM flink:2.2.1-scala_2.12-java17

USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip \
 && ln -s /usr/bin/python3 /usr/bin/python \
 && rm -rf /var/lib/apt/lists/*

# nowsze Ubuntu blokuje pip w systemowym Pythonie (PEP 668); starszy pip ignoruje tę zmienną
ENV PIP_BREAK_SYSTEM_PACKAGES=1

COPY requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir -r /tmp/requirements.txt

USER flink
