FROM python:3.14-slim
WORKDIR /app
# Debian's security fixes reach the archive before the next python image;
# the generator is standard library only, so pip isn't needed either.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/* && pip uninstall -y pip
COPY generate.py scenarios.py seed.py ./
USER nobody
CMD ["python", "-u", "generate.py"]
