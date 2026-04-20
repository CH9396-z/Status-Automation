import logging
import sys
from datetime import datetime
from time import perf_counter

import config
from core import scheduler, processor
from core.execution_history import load_execution_history, mark_task_run_on_date
from core.logging_config import setup_logging


logger = logging.getLogger(__name__)

def main():
    """Main entry point for the Aura agent."""
    setup_logging()
    run_started = perf_counter()
    logger.info("Aura agent initializing.")
    
    # 1. Validate environment and config files
    if not config.validate_config():
        logger.critical("Configuration validation failed. Exiting before task execution.")
        sys.exit(1)

    execution_history = load_execution_history(config.EXECUTION_HISTORY_FILE)
    run_time = datetime.now()
        
    # 2. Check the schedule to see what needs to run
    due_tasks = scheduler.get_due_tasks(config.TASKS, execution_history=execution_history, now=run_time)
    if not due_tasks:
        logger.info("Aura agent run complete with no tasks due.")
        return

    # 3. Process each due task
    success_count = 0
    failure_count = 0
    for task in due_tasks:
        if processor.process_task(task, config.TEMPLATES):
            success_count += 1
            mark_task_run_on_date(
                execution_history,
                config.EXECUTION_HISTORY_FILE,
                task.get('task_name', 'Unnamed Task'),
                run_time.date(),
            )
        else:
            failure_count += 1
    
    logger.info(
        "Aura agent run complete.",
        extra={
            'due_tasks': len(due_tasks),
            'success_count': success_count,
            'failure_count': failure_count,
            'runtime_seconds': round(perf_counter() - run_started, 2),
        },
    )

if __name__ == "__main__":
    main()
