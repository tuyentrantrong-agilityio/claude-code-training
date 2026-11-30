"""Job handlers. Importing this package registers them in the registry."""

from app.jobs.handlers import cleanup, decode, index, index_document, recap, transcribe

__all__ = ["cleanup", "decode", "index", "index_document", "recap", "transcribe"]
