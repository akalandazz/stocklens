import logging

# Attributes every LogRecord has; anything else was passed via `extra=` and is printed.
_STANDARD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class ExtraFieldsFormatter(logging.Formatter):
    """Appends `extra=` fields as key=value pairs, e.g. `ticker=ISRG duration_s=41.2`."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        extras = {k: v for k, v in vars(record).items() if k not in _STANDARD_ATTRS}
        if not extras:
            return text
        fields = " ".join(f"{key}={value}" for key, value in extras.items())
        head, sep, tail = text.partition("\n")
        return f"{head} | {fields}{sep}{tail}"


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(ExtraFieldsFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=level, handlers=[handler], force=True)
    # httpx logs every request URL at INFO. Telegram URLs embed the bot token,
    # so keep these loggers at WARNING regardless of the configured level.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
