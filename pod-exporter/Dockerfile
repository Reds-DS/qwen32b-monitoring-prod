FROM python:3.13-alpine
RUN apk add --no-cache openssh-client
COPY exporter.py /exporter.py
CMD ["python", "-u", "/exporter.py"]
