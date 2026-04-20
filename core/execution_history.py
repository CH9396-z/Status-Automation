import json
import logging
from pathlib import Path


logger = logging.getLogger(__name__)


def load_execution_history(path):
    """Loads the daily execution history from disk."""
    history_path = Path(path)
    if not history_path.exists():
        return {}

    try:
        with history_path.open('r', encoding='utf-8') as file_handle:
            payload = json.load(file_handle)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(
            'Execution history could not be read. Starting with an empty history.',
            extra={'history_path': str(history_path), 'error': str(exc)},
        )
        return {}

    if not isinstance(payload, dict):
        logger.warning(
            'Execution history file has an unexpected format. Starting with an empty history.',
            extra={'history_path': str(history_path)},
        )
        return {}

    return payload


def has_task_run_on_date(history, task_name, run_date):
    """Returns whether a task has already completed successfully on the given date."""
    task_entry = history.get(task_name)
    if not isinstance(task_entry, dict):
        return False
    return task_entry.get('last_success_date') == run_date.isoformat()


def mark_task_run_on_date(history, path, task_name, run_date):
    """Persists a successful task execution for the given date."""
    history_path = Path(path)
    history_path.parent.mkdir(parents=True, exist_ok=True)

    updated_history = dict(history)
    updated_history[task_name] = {
        'last_success_date': run_date.isoformat(),
    }

    temp_path = history_path.with_suffix(f'{history_path.suffix}.tmp')
    with temp_path.open('w', encoding='utf-8') as file_handle:
        json.dump(updated_history, file_handle, indent=2, sort_keys=True)
        file_handle.write('\n')

    temp_path.replace(history_path)
    history.clear()
    history.update(updated_history)