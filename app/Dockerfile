FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN --mount=type=bind,source=.,target=/src if [ -d /src/wheels ] && ls /src/wheels/*.whl >/dev/null 2>&1; then export PIP_NO_INDEX=1 PIP_FIND_LINKS=/src/wheels; fi; pip install --timeout 120 --retries 6 --no-cache-dir -r requirements.txt
COPY *.py .
USER 10001
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8080"]
