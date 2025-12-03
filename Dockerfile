FROM python:3.11-slim
WORKDIR /app
COPY . /app

# 필요 패키지 설치
RUN pip install fastmcp
RUN pip install --no-cache-dir -r requirements.txt

CMD ["python", "src/main.py"]
