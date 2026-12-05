FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
# Dependencies in their own layer, keyed only on pyproject.toml, so a code or config
# change does not reinstall them.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt
COPY README.md alembic.ini config.yml ./
COPY main.py config.py log_setup.py models.py ./
COPY ai ./ai
COPY core ./core
COPY db ./db
COPY discovery ./discovery
COPY notifiers ./notifiers
COPY renderers ./renderers
COPY research ./research
COPY sources ./sources
RUN pip install --no-cache-dir --no-deps .
# One growth discovery run (the default command), then exit. Schedule the container to repeat it.
CMD ["sh", "-c", "alembic upgrade head && python main.py discover"]
