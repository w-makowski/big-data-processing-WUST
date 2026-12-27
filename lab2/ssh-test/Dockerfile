FROM alpine:3.20

RUN apk add --no-cache openssh-server \
    && ssh-keygen -A \
    && adduser -D labuser \
    && mkdir -p /home/labuser/.ssh /home/labuser/data \
    && chmod 700 /home/labuser/.ssh \
    && chown -R labuser:labuser /home/labuser

COPY id_test.pub /home/labuser/.ssh/authorized_keys
RUN chmod 600 /home/labuser/.ssh/authorized_keys \
    && chown labuser:labuser /home/labuser/.ssh/authorized_keys \
    && sed -i 's/#PasswordAuthentication yes/PasswordAuthentication no/' /etc/ssh/sshd_config \
    && passwd -u labuser

EXPOSE 22
CMD ["/usr/sbin/sshd", "-D", "-e"]
