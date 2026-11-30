"""Cleanup job: apply the recording retention limit to one organization.

The worker queues this job about once per interval for each org (see
Worker.schedule_cleanups). Transcript, recap and search data are kept; only the audio
files are deleted and the recording is marked as expired.
"""

import logging

from app.core.settings import get_settings
from app.jobs.registry import JobContext, handler
from app.services.retention import expire_recordings
from app.storage import get_storage

logger = logging.getLogger(__name__)


@handler("cleanup")
async def cleanup(ctx: JobContext) -> None:
    settings = get_settings()
    days = settings.recording_retention_days
    if days <= 0:
        logger.info("cleanup %s: retention is off, nothing to do", ctx.schema_name)
        return
    result = await expire_recordings(
        ctx.session_factory, get_storage(), days, settings.cleanup_batch_size
    )
    logger.info(
        "cleanup %s: retention %d days, %d recording(s) expired, %d file(s) deleted, %d failed",
        ctx.schema_name,
        days,
        result.recordings,
        result.files,
        result.failed,
    )
