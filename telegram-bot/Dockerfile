FROM python:3.12-slim

WORKDIR /app

# Agregamos google-generativeai
RUN pip install --no-cache-dir --upgrade python-telegram-bot requests google-generativeai

COPY bot.py .

CMD ["python", "bot.py"]
