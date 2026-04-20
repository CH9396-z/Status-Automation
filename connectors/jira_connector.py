import logging

import requests
from config import JIRA_URL, MAX_REQUEST_RETRIES, REQUEST_TIMEOUT_SECONDS, get_jira_headers


logger = logging.getLogger(__name__)


def _request_json(url, action_description):
    """Performs a GET request with timeouts and limited retries."""
    last_error = None

    for attempt in range(1, MAX_REQUEST_RETRIES + 1):
        try:
            logger.info("Calling Jira API.", extra={'action': action_description, 'attempt': attempt, 'url': url})
            response = requests.get(url, headers=get_jira_headers(), timeout=REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
            logger.info("Jira API call succeeded.", extra={'action': action_description, 'attempt': attempt, 'status_code': response.status_code})
            return response.json()
        except requests.exceptions.HTTPError as exc:
            last_error = exc
            status_code = exc.response.status_code
            if status_code < 500 and status_code != 429:
                break
            logger.warning("Retrying Jira API call after HTTP error.", extra={'action': action_description, 'attempt': attempt, 'status_code': status_code})
        except requests.exceptions.RequestException as exc:
            last_error = exc
            logger.warning("Retrying Jira API call after network error.", extra={'action': action_description, 'attempt': attempt, 'error': str(exc)})

    raise RuntimeError(f"Jira request failed during {action_description}: {last_error}")


def _parse_metric_value(metric):
    """Validates and converts a sprint metric record into a numeric value."""
    if not isinstance(metric, dict):
        raise ValueError("Each sprint metric must be a mapping.")
    if 'key' not in metric or 'value' not in metric:
        raise ValueError("Sprint metric is missing key/value fields.")

    try:
        return metric['key'], float(metric['value'])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Sprint metric '{metric.get('key', 'unknown')}' has non-numeric value '{metric.get('value')}'.") from exc

def _get_active_sprint_id(board_id):
    """Internal function to find the active sprint for a given Jira board."""
    sprint_query_url = f"{JIRA_URL}/rest/greenhopper/1.0/sprintquery/{board_id}"
    logger.info("Finding active sprint for board.", extra={'board_id': board_id})

    sprint_query_response = _request_json(sprint_query_url, f"finding the active sprint for board {board_id}")

    sprints = sprint_query_response.get('sprints', [])
    if not isinstance(sprints, list):
        raise ValueError("Jira sprint query response does not contain a valid sprints list.")

    for sprint in sprints:
        if isinstance(sprint, dict) and sprint.get('state') == 'ACTIVE':
            sprint_id = sprint.get('id')
            if sprint_id is None:
                raise ValueError("Active sprint response is missing an id.")
            logger.info("Found active sprint.", extra={'board_id': board_id, 'sprint_id': sprint_id, 'sprint_name': sprint.get('name')})
            return sprint_id

    raise RuntimeError(f"No active sprint found for board {board_id}.")

def _get_sprint_health_json(board_id, sprint_id):
    """Internal function to fetch sprint health data from the gadget endpoint."""
    health_url = f"{JIRA_URL}/rest/greenhopper/1.0/gadgets/sprints/health?rapidViewId={board_id}&sprintId={sprint_id}"
    logger.info("Fetching sprint health data.", extra={'board_id': board_id, 'sprint_id': sprint_id})

    health_data = _request_json(health_url, f"fetching health data for sprint {sprint_id}")
    logger.info("Fetched sprint health JSON.", extra={'board_id': board_id, 'sprint_id': sprint_id})
    return health_data

def fetch_sprint_health_parameters(details):
    """
    Orchestrates calls to the Jira API to get sprint health data.
    This is the main function called by the agent processor.
    """
    if not isinstance(details, dict):
        raise ValueError("Task source_details must be a mapping.")

    board_id = str(details.get('board_id', '')).strip()
    if not board_id:
        raise ValueError("Task source_details must include a non-empty board_id.")
    
    # 1. Get the active sprint. This will raise an exception on failure.
    active_sprint_id = _get_active_sprint_id(board_id)
    
    # 2. Get health data for that sprint. This will also raise an exception on failure.
    health_data = _get_sprint_health_json(board_id, active_sprint_id)
    
    # 3. Process the JSON to get the required metrics
    sprint_metrics = health_data.get('sprintMetrics', [])
    if not isinstance(sprint_metrics, list):
        raise ValueError("Jira health response does not contain a valid sprintMetrics list.")

    metrics = dict(_parse_metric_value(metric) for metric in sprint_metrics)
    time_elapsed = metrics.get('duration_completion_percentage', 0.0)
    work_complete = metrics.get('work_completion_percentage', 0.0)

    return {
        'time_elapsed': time_elapsed,
        'work_complete': work_complete
    }

