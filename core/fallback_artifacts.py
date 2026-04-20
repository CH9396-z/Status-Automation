import json
import logging
import re
from datetime import datetime, timezone

import config


logger = logging.getLogger(__name__)


def write_confluence_failure_artifact(task, status_payload, failure_details):
    """Persists the intended Confluence update locally when the remote write fails."""
    if not config.CONFLUENCE_FALLBACK_TO_FILE:
        logger.info("Confluence fallback artifact writing is disabled.")
        return None

    config.CONFLUENCE_FALLBACK_DIR.mkdir(parents=True, exist_ok=True)

    task_name = str(task.get('task_name', 'unnamed-task'))
    page_id = str(task.get('confluence_target', {}).get('page_id', 'unknown-page'))
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    safe_task_name = _slugify(task_name)
    file_path = config.CONFLUENCE_FALLBACK_DIR / f"{timestamp}_{safe_task_name}_{page_id}.json"

    artifact = {
        'created_at_utc': timestamp,
        'task_name': task_name,
        'task_user': task.get('user'),
        'template': task.get('template'),
        'page_id': page_id,
        'source_details': task.get('source_details', {}),
        'status_text': status_payload.get('text') if isinstance(status_payload, dict) else str(status_payload),
        'status_html': status_payload.get('html') if isinstance(status_payload, dict) else None,
        'failure': failure_details,
    }

    with open(file_path, 'w', encoding='utf-8') as file_handle:
        json.dump(artifact, file_handle, indent=2, ensure_ascii=False)

    logger.warning(
        "Saved Confluence fallback artifact locally.",
        extra={
            'task_name': task_name,
            'task_user': task.get('user'),
            'page_id': page_id,
            'artifact_path': str(file_path),
            'token_source': failure_details.get('token_source') if isinstance(failure_details, dict) else None,
        },
    )
    return file_path


def _slugify(value):
    normalized = re.sub(r'[^A-Za-z0-9]+', '-', value.strip()).strip('-').lower()
    return normalized or 'task'