FROM alpine:3.20

ARG BANNER_FILE=banner.txt

ENV GREETING_NAME=Wojtek

WORKDIR /app

ADD ${BANNER_FILE} /app/banner.txt
ADD entrypoint.sh /app/entrypoint.sh

RUN chmod +x /app/entrypoint.sh

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["Miłego dnia!"]
