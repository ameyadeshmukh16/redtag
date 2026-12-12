# Local helper image: the boxlite SDK has no Windows wheel, so BoxLite control scripts run in here.
FROM python:3.12-slim
RUN pip install -q boxlite python-dotenv httpx
WORKDIR /w
