# 第 7 周（2026-12-20）最小部署镜像：把 agent_api.py（FastAPI）跑在 uvicorn 上
# 构建：docker build -t ma-ai-agent-learning-api:local .
# 启动：docker compose up --build   （或 docker run --env-file .env -p 8000:8000 ma-ai-agent-learning-api:local）
# 注意：.env 不进镜像（见 .dockerignore），密钥运行时由 compose 的 env_file 注入
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1
ENV API_HOST=0.0.0.0
ENV API_PORT=8000

WORKDIR /app

# 先单独拷依赖清单：改代码不必重装依赖，Docker 层缓存能命中
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# shell 形式（避免 Dockerfile 里出现双引号）；入口是 agent_api.py --serve
CMD python agent_api.py --serve
