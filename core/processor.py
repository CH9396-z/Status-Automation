import logging

from connectors import jira_connector, confluence_connector
from core import fallback_artifacts
from core.rule_evaluator import UnsafeRuleError, evaluate_condition


logger = logging.getLogger(__name__)

STATUS_STYLES = {
    '🟢 On Track': {
        'label': 'ON TRACK',
        'lozenge_class': 'aui-lozenge-success',
    },
    '🟡 At Risk': {
        'label': 'AT RISK',
        'lozenge_class': 'aui-lozenge-moved',
    },
    '🔴 Off Track': {
        'label': 'OFF TRACK',
        'lozenge_class': 'aui-lozenge-error',
    },
}

def _evaluate_rules(rules, context):
    """Evaluates rules in order and returns the first matching status."""
    for rule in rules:
        try:
            if evaluate_condition(rule['condition'], context):
                return rule['status']
        except (KeyError, UnsafeRuleError, TypeError, ValueError, ZeroDivisionError) as e:
            logger.error("Could not evaluate rule condition.", extra={'condition': rule.get('condition'), 'error': str(e)})
            return None
    return None

def _format_percentage(value):
    """Formats percentages without a trailing .0 when the value is a whole number."""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}".rstrip('0').rstrip('.')

def _build_gap_text(context):
    """Builds a readable gap string from time elapsed and work complete metrics."""
    time_elapsed = context.get('time_elapsed')
    work_complete = context.get('work_complete')
    if time_elapsed is None or work_complete is None:
        return None

    difference = round(abs(time_elapsed - work_complete), 1)
    difference_text = _format_percentage(difference)

    if time_elapsed > work_complete:
        return f"{difference_text}% Lag"
    if work_complete > time_elapsed:
        return f"{difference_text}% Ahead"
    return "0% Aligned"

def _build_status_payload(base_status, context):
    """Builds structured status content for Confluence updates."""
    style = STATUS_STYLES.get(
        base_status,
        {
            'label': base_status,
            'lozenge_class': 'aui-lozenge-current',
        },
    )
    gap_text = _build_gap_text(context)

    if gap_text is None:
        html = (
            f"<p><span class=\"status-macro aui-lozenge {style['lozenge_class']} conf-macro output-inline\" "
            f"data-macro-name=\"status\">{style['label']}</span></p>"
        )
        return {
            'text': style['label'],
            'badge_label': style['label'],
            'badge_class': style['lozenge_class'],
            'gap_text': None,
            'html': html,
        }

    html = (
        "<p>"
        f"<span class=\"status-macro aui-lozenge {style['lozenge_class']} conf-macro output-inline\" data-macro-name=\"status\">{style['label']}</span>"
        f"<span style=\"margin-left: 10px; color: #6b778c; font-weight: 600;\">{gap_text}</span>"
        "</p>"
    )
    return {
        'text': f"{style['label']} | {gap_text}",
        'badge_label': style['label'],
        'badge_class': style['lozenge_class'],
        'gap_text': gap_text,
        'html': html,
    }

def _fetch_parameters(template, task_details):
    """Dispatches to the correct data-fetching connector."""
    source_type = template.get('source')
    if not source_type:
        raise ValueError("Template does not specify a source.")
    if not isinstance(task_details, dict):
        raise ValueError("Task source_details must be a mapping.")
        
    if source_type == 'jira_sprint_health_gadget':
        return jira_connector.fetch_sprint_health_parameters(task_details)
    # Add 'elif' blocks here for future source types
    else:
        raise NotImplementedError(f"Source type '{source_type}' is not supported.")

def process_task(task, templates):
    """Processes a single automation task from start to finish."""
    task_name = task.get('task_name', 'Unnamed Task')
    task_user = task.get('user')
    logger.info("Processing task.", extra={'task_name': task_name, 'task_user': task_user})
    update_result = None

    try:
        # 1. Find the correct template
        template_name = task.get('template')
        if not isinstance(templates, dict):
            raise ValueError("Templates must be loaded as a mapping.")
        template = templates.get(template_name)
        if not template:
            raise ValueError(f"Template '{template_name}' not found.")
        if 'source_details' not in task:
            raise ValueError("Task is missing source_details.")
        if 'confluence_target' not in task:
            raise ValueError("Task is missing confluence_target.")

        # 2. Fetch parameters using the appropriate connector
        params = _fetch_parameters(template, task['source_details'])
        if not isinstance(params, dict):
            raise ValueError("Connector did not return parameters as a mapping.")
        logger.info("Fetched task parameters.", extra={'task_name': task_name, 'template': template_name, 'parameters': params})

        # 3. Evaluate rules
        base_status = _evaluate_rules(template.get('rules', []), params)
        if base_status is None:
            raise ValueError("Failed to determine status from rules.")
        new_status = _build_status_payload(base_status, params)
        logger.info("Calculated task status.", extra={'task_name': task_name, 'status_text': new_status['text']})
        
        # 4. Update the target via the Confluence connector
        update_result = confluence_connector.update_page_status(task['confluence_target'], new_status, task_user=task_user)
        if not update_result.get('success', False):
            artifact_path = fallback_artifacts.write_confluence_failure_artifact(task, new_status, update_result)
            if artifact_path is not None:
                update_result['fallback_artifact_path'] = str(artifact_path)
            raise RuntimeError(update_result.get('operator_message', "Confluence update did not complete successfully."))
        logger.info(
            "Task completed successfully.",
            extra={
                'task_name': task_name,
                'task_user': task_user,
                'page_id': update_result.get('page_id'),
                'operator_message': update_result.get('operator_message'),
                'token_source': update_result.get('token_source'),
            },
        )
        return True

    except (KeyError, TypeError, ValueError, RuntimeError) as e:
        logger.error(
            "Task processing failed.",
            extra={
                'task_name': task_name,
                'task_user': task_user,
                'error': str(e),
                'fallback_artifact_path': update_result.get('fallback_artifact_path') if update_result else None,
                'token_source': update_result.get('token_source') if update_result else None,
            },
        )
        return False
