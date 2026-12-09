FROM postgres:17-alpine
RUN apk add --no-cache age=1.2.1-r10
ENTRYPOINT ["/bin/sh", "-c"]
