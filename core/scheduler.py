import logging
from datetime import datetime, timedelta
from croniter import CroniterBadCronError, croniter

from core.execution_history import has_task_run_on_date


logger = logging.getLogger(__name__)


def _has_scheduled_run_today(schedule, now):
    """Returns whether the task had at least one scheduled occurrence earlier today."""
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first_possible_occurrence = croniter(schedule, day_start - timedelta(minutes=1)).get_next(datetime)
    return first_possible_occurrence.date() == now.date() and first_possible_occurrence <= now


def get_due_tasks(tasks, execution_history=None, now=None):
    """
    Filters the master task list to find tasks eligible to run once today.
    """
    now = now or datetime.now()
    due_tasks = []
    execution_history = execution_history or {}
    
    # Check if 'tasks' is a list before iterating
    if not isinstance(tasks, list):
        logger.warning("automation_tasks.yaml is not structured as a list. Skipping schedule check.")
        return []

    for task in tasks:
        if not isinstance(task, dict):
            logger.warning("Found a non-dictionary task entry. Skipping.")
            continue

        if not task.get('enabled', False):
            continue
        
        schedule = task.get('schedule')
        if not schedule:
            logger.warning("Enabled task is missing a schedule. Skipping.", extra={'task_name': task.get('task_name', 'Unnamed Task')})
            continue

        task_name = task.get('task_name', 'Unnamed Task')
        if has_task_run_on_date(execution_history, task_name, now.date()):
            logger.info(
                'Task already completed successfully today. Skipping duplicate run.',
                extra={'task_name': task_name, 'run_date': now.date().isoformat()},
            )
            continue
            
        try:
            if _has_scheduled_run_today(schedule, now):
                due_tasks.append(task)
        except CroniterBadCronError as exc:
            logger.warning(
                "Task has invalid cron schedule. Skipping.",
                extra={'task_name': task_name, 'schedule': schedule, 'error': str(exc)},
            )
            
    if not due_tasks:
        logger.info("No tasks are eligible to run today.", extra={'timestamp': now.strftime('%Y-%m-%d %H:%M')})
    else:
        logger.info("Found tasks eligible to run today.", extra={'due_task_count': len(due_tasks)})
        
    return due_tasks
