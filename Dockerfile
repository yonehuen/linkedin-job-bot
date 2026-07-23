FROM python:3.11-slim

LABEL maintainer="linkedin-job-bot"

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .

RUN mkdir -p /app/data

ENV PYTHONUNBUFFERED=1
ENV TZ=America/Argentina/Buenos_Aires

CMD ["python", "-u", "bot.py"]
