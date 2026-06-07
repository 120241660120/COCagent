FROM python:3.11-slim

WORKDIR /app

# 系统依赖
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 项目文件
COPY agent/ agent/
COPY services/ services/
COPY configs/ configs/
COPY templates/ templates/
COPY static/ static/
COPY data/occupations.json data/
COPY app.py build_knowledge.py ./

# 运行时目录
RUN mkdir -p knowledge chroma_db data/characters logs

EXPOSE 5000

CMD ["python", "app.py"]
