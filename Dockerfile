FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md alembic.ini config.yml ./
COPY main.py pipeline.py interfaces.py config.py log_setup.py models.py ./
COPY ai ./ai
COPY collectors ./collectors
COPY db ./db
COPY discovery ./discovery
COPY notifiers ./notifiers
COPY providers ./providers
COPY renderers ./renderers
COPY steps ./steps
RUN pip install --no-cache-dir .
# One research run, then exit. Schedule the container to repeat it.
CMD ["sh", "-c", "alembic upgrade head && python main.py"]
