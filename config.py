import logging
import os
from pathlib import Path
import re

import yaml
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / '.env'
TEMPLATES_FILE = BASE_DIR / 'criteria_templates.yaml'
TASKS_FILE = BASE_DIR / 'automation_tasks.yaml'

load_dotenv(ENV_FILE)

CONFIG_ERRORS = []


def _read_env(name):
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None

def _read_int_env(name, default_value):
    raw_value = os.getenv(name)
    if raw_value is None:
        return default_value
    try:
        return int(raw_value.strip())
    except ValueError:
        CONFIG_ERRORS.append(f"Environment variable {name} must be an integer.")
        return default_value


def _read_bool_env(name, default_value):
    raw_value = os.getenv(name)
    if raw_value is None:
        return default_value

    normalized = raw_value.strip().lower()
    if normalized in ('1', 'true', 'yes', 'on'):
        return True
    if normalized in ('0', 'false', 'no', 'off'):
        return False

    CONFIG_ERRORS.append(f"Environment variable {name} must be a boolean value.")
    return default_value


REQUEST_TIMEOUT_SECONDS = _read_int_env('REQUEST_TIMEOUT_SECONDS', 30)
MAX_REQUEST_RETRIES = _read_int_env('MAX_REQUEST_RETRIES', 3)
CONFLUENCE_UPDATE_RETRIES = _read_int_env('CONFLUENCE_UPDATE_RETRIES', 2)
EXECUTION_HISTORY_FILE_NAME = _read_env('EXECUTION_HISTORY_FILE') or 'artifacts/execution_history.json'


JIRA_URL = _read_env('JIRA_URL')
JIRA_TOKEN = _read_env('JIRA_TOKEN')
CONFLUENCE_URL = _read_env('CONFLUENCE_URL')
CONFLUENCE_TOKEN = _read_env('CONFLUENCE_TOKEN')
CONFLUENCE_TOKEN_OVERRIDE = _read_env('CONFLUENCE_TOKEN_OVERRIDE')
LOG_LEVEL = _read_env('LOG_LEVEL') or 'INFO'
LOG_FORMAT = _read_env('LOG_FORMAT') or '%(asctime)s %(levelname)s [%(name)s] %(message)s'
LOG_TO_FILE = _read_bool_env('LOG_TO_FILE', True)
LOG_BACKUP_COUNT = _read_int_env('LOG_BACKUP_COUNT', 14)
LOG_DIR_NAME = _read_env('LOG_DIR') or 'logs'
LOG_DIR = (BASE_DIR / LOG_DIR_NAME).resolve()
CONFLUENCE_FALLBACK_TO_FILE = _read_bool_env('CONFLUENCE_FALLBACK_TO_FILE', True)
CONFLUENCE_FALLBACK_DIR_NAME = _read_env('CONFLUENCE_FALLBACK_DIR') or 'artifacts/confluence_failed_updates'
CONFLUENCE_FALLBACK_DIR = (BASE_DIR / CONFLUENCE_FALLBACK_DIR_NAME).resolve()
EXECUTION_HISTORY_FILE = (BASE_DIR / EXECUTION_HISTORY_FILE_NAME).resolve()


logger = logging.getLogger(__name__)


def get_jira_headers():
    """Builds Jira request headers on demand."""
    if not JIRA_TOKEN:
        raise RuntimeError('JIRA_TOKEN is not configured.')
    return {
        'Authorization': f'Bearer {JIRA_TOKEN}',
        'Accept': 'application/json',
    }


def get_confluence_headers():
    """Builds Confluence request headers on demand."""
    active_token = get_active_confluence_token()
    if not active_token:
        raise RuntimeError('CONFLUENCE_TOKEN is not configured.')
    return {
        'Authorization': f'Bearer {active_token}',
        'Accept': 'application/json',
        'Content-Type': 'application/json',
    }


def _normalize_user_token_key(user):
    """Normalizes a task user value into a suffix safe for environment-variable lookup."""
    if user is None:
        return None

    normalized = re.sub(r'[^A-Za-z0-9]+', '_', str(user).strip()).strip('_').upper()
    return normalized or None


def get_confluence_user_env_var(user):
    """Returns the user-specific Confluence token environment-variable name."""
    normalized_user = _normalize_user_token_key(user)
    if not normalized_user:
        return None
    return f'CONFLUENCE_TOKEN_{normalized_user}'


def get_active_confluence_token(user=None):
    """Returns the best Confluence token for the given task user with safe fallback order."""
    user_specific_env = get_confluence_user_env_var(user)
    if user_specific_env:
        user_specific_token = _read_env(user_specific_env)
        if user_specific_token:
            return user_specific_token

    if CONFLUENCE_TOKEN_OVERRIDE:
        return CONFLUENCE_TOKEN_OVERRIDE

    return CONFLUENCE_TOKEN


def get_confluence_headers(user=None):
    """Builds Confluence request headers on demand."""
    active_token = get_active_confluence_token(user)
    if not active_token:
        raise RuntimeError('No usable Confluence token is configured for this task.')
    return {
        'Authorization': f'Bearer {active_token}',
        'Accept': 'application/json',
        'Content-Type': 'application/json',
    }


def get_confluence_token_source(user=None):
    """Describes which Confluence token source is active for a given task user."""
    user_specific_env = get_confluence_user_env_var(user)
    if user_specific_env and _read_env(user_specific_env):
        return f'user-specific PAT ({user_specific_env})'
    if CONFLUENCE_TOKEN_OVERRIDE:
        return 'machine-wide PAT override (deprecated)'
    return 'default application token'


def _load_yaml_file(path, default_value):
    try:
        with open(path, 'r', encoding='utf-8') as file_handle:
            loaded = yaml.safe_load(file_handle)
    except FileNotFoundError:
        CONFIG_ERRORS.append(f"Missing configuration file: {path.name}")
        return default_value
    except yaml.YAMLError as exc:
        CONFIG_ERRORS.append(f"Invalid YAML in {path.name}: {exc}")
        return default_value

    if loaded is None:
        return default_value
    return loaded


def _validate_templates(templates):
    if not isinstance(templates, dict):
        CONFIG_ERRORS.append('criteria_templates.yaml must contain a mapping of template names.')
        return {}

    validated_templates = {}
    for template_name, template in templates.items():
        if not isinstance(template_name, str) or not template_name.strip():
            CONFIG_ERRORS.append('Template names must be non-empty strings.')
            continue
        if not isinstance(template, dict):
            CONFIG_ERRORS.append(f"Template '{template_name}' must be a mapping.")
            continue

        source = template.get('source')
        provides = template.get('provides')
        rules = template.get('rules')

        if not isinstance(source, str) or not source.strip():
            CONFIG_ERRORS.append(f"Template '{template_name}' must define a non-empty source.")
            continue
        if not isinstance(provides, list) or not all(isinstance(item, str) and item.strip() for item in provides):
            CONFIG_ERRORS.append(f"Template '{template_name}' must define provides as a list of non-empty strings.")
            continue
        if not isinstance(rules, list) or not rules:
            CONFIG_ERRORS.append(f"Template '{template_name}' must define at least one rule.")
            continue

        valid_rules = []
        for index, rule in enumerate(rules, start=1):
            if not isinstance(rule, dict):
                CONFIG_ERRORS.append(f"Template '{template_name}' rule #{index} must be a mapping.")
                continue
            status = rule.get('status')
            condition = rule.get('condition')
            if not isinstance(status, str) or not status.strip():
                CONFIG_ERRORS.append(f"Template '{template_name}' rule #{index} must have a non-empty status.")
                continue
            if not isinstance(condition, str) or not condition.strip():
                CONFIG_ERRORS.append(f"Template '{template_name}' rule #{index} must have a non-empty condition.")
                continue
            valid_rules.append({'status': status, 'condition': condition})

        if valid_rules:
            validated_templates[template_name] = {
                'source': source,
                'provides': provides,
                'rules': valid_rules,
            }

    return validated_templates


def _validate_tasks(tasks):
    if not isinstance(tasks, list):
        CONFIG_ERRORS.append('automation_tasks.yaml must contain a list of tasks.')
        return []

    validated_tasks = []
    for index, task in enumerate(tasks, start=1):
        if not isinstance(task, dict):
            CONFIG_ERRORS.append(f'Task #{index} must be a mapping.')
            continue

        task_name = task.get('task_name')
        user = task.get('user')
        enabled = task.get('enabled')
        schedule = task.get('schedule')
        template = task.get('template')
        confluence_target = task.get('confluence_target')
        source_details = task.get('source_details')

        if not isinstance(task_name, str) or not task_name.strip():
            CONFIG_ERRORS.append(f'Task #{index} must define a non-empty task_name.')
            continue
        if user is not None:
            if not isinstance(user, str) or not user.strip():
                CONFIG_ERRORS.append(f"Task '{task_name}' must define user as a non-empty string when provided.")
                continue
            if not get_confluence_user_env_var(user):
                CONFIG_ERRORS.append(f"Task '{task_name}' has a user value that cannot be normalized for token lookup.")
                continue
        if not isinstance(enabled, bool):
            CONFIG_ERRORS.append(f"Task '{task_name}' must define enabled as true or false.")
            continue
        if not isinstance(schedule, str) or not schedule.strip():
            CONFIG_ERRORS.append(f"Task '{task_name}' must define a non-empty schedule.")
            continue
        if not isinstance(template, str) or not template.strip():
            CONFIG_ERRORS.append(f"Task '{task_name}' must define a non-empty template.")
            continue
        if not isinstance(confluence_target, dict):
            CONFIG_ERRORS.append(f"Task '{task_name}' must define confluence_target as a mapping.")
            continue
        if not isinstance(source_details, dict):
            CONFIG_ERRORS.append(f"Task '{task_name}' must define source_details as a mapping.")
            continue

        location = confluence_target.get('location')
        if confluence_target.get('page_id') in (None, ''):
            CONFIG_ERRORS.append(f"Task '{task_name}' must define confluence_target.page_id.")
            continue
        if not isinstance(location, dict):
            CONFIG_ERRORS.append(f"Task '{task_name}' must define confluence_target.location as a mapping.")
            continue
        if location.get('type') != 'table_cell':
            CONFIG_ERRORS.append(f"Task '{task_name}' must use confluence_target.location.type=table_cell.")
            continue

        location_valid = True
        for key in ('table_index', 'row', 'column'):
            value = location.get(key)
            if not isinstance(value, int) or value < 0:
                CONFIG_ERRORS.append(f"Task '{task_name}' has invalid confluence_target.location.{key}; it must be a non-negative integer.")
                location_valid = False
        if not location_valid:
            continue

        if 'board_id' not in source_details or not str(source_details.get('board_id')).strip():
            CONFIG_ERRORS.append(f"Task '{task_name}' must define source_details.board_id.")
            continue

        validated_tasks.append(task)

    return validated_tasks


TEMPLATES = _validate_templates(_load_yaml_file(TEMPLATES_FILE, {}))
TASKS = _validate_tasks(_load_yaml_file(TASKS_FILE, []))


def validate_config():
    """Validates that essential configurations and credentials are set."""
    default_confluence_token = CONFLUENCE_TOKEN_OVERRIDE or CONFLUENCE_TOKEN
    required_values = {
        'JIRA_URL': JIRA_URL,
        'JIRA_TOKEN': JIRA_TOKEN,
        'CONFLUENCE_URL': CONFLUENCE_URL,
        'CONFLUENCE_TOKEN': default_confluence_token,
    }

    missing_values = [name for name, value in required_values.items() if not value]
    for error in CONFIG_ERRORS:
        logger.critical(error)

    if missing_values:
        logger.critical("Missing required environment variables.", extra={'missing_values': ', '.join(missing_values)})
        return False
    if REQUEST_TIMEOUT_SECONDS <= 0:
        logger.critical('REQUEST_TIMEOUT_SECONDS must be greater than 0.')
        return False
    if MAX_REQUEST_RETRIES <= 0 or CONFLUENCE_UPDATE_RETRIES <= 0:
        logger.critical('Retry counts must be greater than 0.')
        return False
    if LOG_BACKUP_COUNT <= 0:
        logger.critical('LOG_BACKUP_COUNT must be greater than 0.')
        return False
    if CONFIG_ERRORS:
        return False
    for task in TASKS:
        task_name = task.get('task_name', 'Unnamed Task')
        task_user = task.get('user')
        if get_active_confluence_token(task_user):
            if task_user and get_confluence_token_source(task_user) == 'default application token':
                logger.info(
                    'Task will use the default Confluence token because no user-specific PAT is configured.',
                    extra={'task_name': task_name, 'task_user': task_user},
                )
            continue
        logger.critical(
            'No usable Confluence token is configured for task.',
            extra={'task_name': task_name, 'task_user': task_user, 'expected_env_var': get_confluence_user_env_var(task_user)},
        )
        return False
    if not TASKS:
        logger.info("automation_tasks.yaml is empty. Nothing to do.")
        return False
    return True
