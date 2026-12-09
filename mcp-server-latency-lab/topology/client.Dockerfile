# In-network client for vantage-point timing: has the lab's dependencies
# preinstalled so `docker compose run client` needs no network at run time.
FROM python:3.12-slim
RUN pip install --no-cache-dir pymongo httpx python-dotenv
WORKDIR /lab
# the lab source is bind-mounted at run time (.. -> /lab)
