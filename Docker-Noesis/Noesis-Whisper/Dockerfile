FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY whisper_server.py .
COPY llm_client.py .
EXPOSE 9090
CMD ["python", "-u", "whisper_server.py"]