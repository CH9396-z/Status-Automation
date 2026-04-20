import logging

import requests
from bs4 import BeautifulSoup
from config import (
    CONFLUENCE_URL,
    CONFLUENCE_UPDATE_RETRIES,
    MAX_REQUEST_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
    get_confluence_headers,
    get_confluence_token_source,
)


logger = logging.getLogger(__name__)


def _success_result(page_id, operator_message, **extra_fields):
    result = {
        'success': True,
        'page_id': page_id,
        'operator_message': operator_message,
    }
    result.update(extra_fields)
    return result


def _failure_result(page_id, operator_message, error_type, **extra_fields):
    result = {
        'success': False,
        'page_id': page_id,
        'operator_message': operator_message,
        'error_type': error_type,
    }
    result.update(extra_fields)
    return result

def _build_cell_content(soup, status_content):
    """Builds the HTML fragment that will be inserted into the target cell."""
    paragraph = soup.new_tag('p')

    if isinstance(status_content, dict):
        badge_label = status_content.get('badge_label')
        badge_class = status_content.get('badge_class', 'aui-lozenge-current')
        gap_text = status_content.get('gap_text')

        if badge_label:
            badge = soup.new_tag('span')
            badge['class'] = ['status-macro', 'aui-lozenge', badge_class, 'conf-macro', 'output-inline']
            badge['data-macro-name'] = 'status'
            badge.string = str(badge_label)
            paragraph.append(badge)

        if gap_text:
            gap = soup.new_tag('span')
            gap['style'] = 'margin-left: 10px; color: #6b778c; font-weight: 600;'
            gap.string = str(gap_text)
            paragraph.append(gap)

        if badge_label or gap_text:
            return paragraph

        status_content = status_content.get('text', '')

    paragraph.string = str(status_content)
    return paragraph


def _request_page_json(url, method, payload=None, task_user=None):
    """Performs a Confluence API request with timeouts and retries."""
    last_error = None
    token_source = get_confluence_token_source(task_user)

    for attempt in range(1, MAX_REQUEST_RETRIES + 1):
        try:
            logger.info(
                "Calling Confluence API.",
                extra={'method': method, 'attempt': attempt, 'url': url, 'task_user': task_user, 'token_source': token_source},
            )
            response = requests.request(
                method=method,
                url=url,
                json=payload,
                headers=get_confluence_headers(task_user),
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            logger.info(
                "Confluence API call succeeded.",
                extra={'method': method, 'attempt': attempt, 'status_code': response.status_code, 'task_user': task_user, 'token_source': token_source},
            )
            if response.text:
                return response.json()
            return None
        except requests.exceptions.HTTPError as exc:
            last_error = exc
            status_code = exc.response.status_code
            if status_code < 500 and status_code not in (409, 429):
                break
            logger.warning(
                "Retrying Confluence API call after HTTP error.",
                extra={'method': method, 'attempt': attempt, 'status_code': status_code, 'task_user': task_user, 'token_source': token_source},
            )
        except requests.exceptions.RequestException as exc:
            last_error = exc
            logger.warning(
                "Retrying Confluence API call after network error.",
                extra={'method': method, 'attempt': attempt, 'error': str(exc), 'task_user': task_user, 'token_source': token_source},
            )

    raise last_error


def _classify_http_error(exc, page_id, method, task_user=None):
    """Builds a user-facing diagnosis for Confluence authorization and permission failures."""
    status_code = exc.response.status_code
    reason = exc.response.reason
    token_source = get_confluence_token_source(task_user)

    if status_code == 401:
        operator_message = (
            f"Confluence authentication failed for page {page_id}; the {token_source} is invalid, expired, or revoked."
        )
        logger.error(
            "Confluence PAT authentication failed.",
            extra={'page_id': page_id, 'status_code': status_code, 'method': method, 'token_source': token_source},
        )
        return _failure_result(
            page_id,
            operator_message,
            'authentication_failed',
            status_code=status_code,
            reason=reason,
            method=method,
            task_user=task_user,
            token_source=token_source,
        )

    if status_code == 403:
        if method.upper() == 'PUT':
            operator_message = f"Authenticated successfully, but the token owner lacks write access to page {page_id}."
        else:
            operator_message = f"Authenticated successfully, but the token owner lacks read access to page {page_id}."
        logger.error(
            "Confluence PAT lacks required page permissions.",
            extra={'page_id': page_id, 'status_code': status_code, 'method': method, 'token_source': token_source},
        )
        return _failure_result(
            page_id,
            operator_message,
            'permission_denied',
            status_code=status_code,
            reason=reason,
            method=method,
            task_user=task_user,
            token_source=token_source,
        )

    logger.error(
        "Confluence API error during page update.",
        extra={'page_id': page_id, 'status_code': status_code, 'reason': reason, 'method': method},
    )
    return _failure_result(
        page_id,
        f"Confluence API error while updating page {page_id}: HTTP {status_code} {reason}.",
        'api_error',
        status_code=status_code,
        reason=reason,
        method=method,
        task_user=task_user,
        token_source=token_source,
    )


def _validate_target_config(target_config):
    """Validates the shape of the Confluence target configuration."""
    if not isinstance(target_config, dict):
        raise ValueError("confluence_target must be a mapping.")

    page_id = str(target_config.get('page_id', '')).strip()
    if not page_id:
        raise ValueError("confluence_target.page_id must be a non-empty value.")

    location = target_config.get('location')
    if not isinstance(location, dict):
        raise ValueError("confluence_target.location must be a mapping.")
    if location.get('type') != 'table_cell':
        raise ValueError("Only table_cell Confluence targets are supported.")

    normalized_location = {}
    for key in ('table_index', 'row', 'column'):
        value = location.get(key)
        if not isinstance(value, int) or value < 0:
            raise ValueError(f"confluence_target.location.{key} must be a non-negative integer.")
        normalized_location[key] = value

    return page_id, normalized_location

def update_page_status(target_config, new_status, task_user=None):
    """
    Updates a specific cell in a table on a Confluence page with a new status.
    This function performs a complete GET -> Modify -> PUT cycle using Bearer Token authentication.
    """
    page_id, loc = _validate_target_config(target_config)
    table_index = loc['table_index']
    row_index = loc['row']
    col_index = loc['column']

    logger.info(
        "Preparing Confluence page update.",
        extra={
            'page_id': page_id,
            'table_index': table_index,
            'row_index': row_index,
            'col_index': col_index,
            'task_user': task_user,
            'token_source': get_confluence_token_source(task_user),
        },
    )

    get_url = f"{CONFLUENCE_URL}/rest/api/content/{page_id}?expand=body.storage,version"
    update_url = f"{CONFLUENCE_URL}/rest/api/content/{page_id}"
    current_method = 'GET'

    for attempt in range(1, CONFLUENCE_UPDATE_RETRIES + 1):
        try:
            logger.info("Fetching Confluence page content.", extra={'page_id': page_id, 'attempt': attempt, 'task_user': task_user})
            current_method = 'GET'
            page_json = _request_page_json(get_url, 'GET', task_user=task_user)
            current_version = page_json['version']['number']
            current_title = page_json['title']
            html_body = page_json['body']['storage']['value']

            logger.info(
                "Loaded Confluence page content.",
                extra={'page_id': page_id, 'page_title': current_title, 'version': current_version, 'task_user': task_user},
            )

            soup = BeautifulSoup(html_body, 'html.parser')
            all_tables = soup.find_all('table')
            if len(all_tables) <= table_index:
                raise IndexError(f"Table index {table_index} is out of bounds. Page only has {len(all_tables)} table(s).")
            target_table = all_tables[table_index]

            all_rows = target_table.find_all('tr')
            if len(all_rows) <= row_index:
                raise IndexError(f"Row index {row_index} is out of bounds. Table {table_index + 1} only has {len(all_rows)} row(s).")
            target_row = all_rows[row_index]

            all_cells = target_row.find_all(['td', 'th'], recursive=False)
            if len(all_cells) <= col_index:
                all_cells = target_row.find_all(['td', 'th'])
            if len(all_cells) <= col_index:
                raise IndexError(f"Column index {col_index} is out of bounds. Row {row_index + 1} only has {len(all_cells)} cell(s).")
            target_cell = all_cells[col_index]

            target_cell.clear()
            target_cell.append(_build_cell_content(soup, new_status))

            logger.info(
                "Prepared Confluence page update in memory.",
                extra={'page_id': page_id, 'version': current_version, 'task_user': task_user},
            )

            new_payload = {
                "id": page_id,
                "type": "page",
                "title": current_title,
                "version": {"number": current_version + 1},
                "body": {
                    "storage": {"value": str(soup), "representation": "storage"}
                }
            }

            logger.info(
                "Submitting Confluence page update.",
                extra={'page_id': page_id, 'target_version': current_version + 1, 'task_user': task_user},
            )
            current_method = 'PUT'
            _request_page_json(update_url, 'PUT', payload=new_payload, task_user=task_user)
            logger.info(
                "Confluence page updated successfully.",
                extra={'page_id': page_id, 'new_version': current_version + 1, 'task_user': task_user},
            )
            return _success_result(
                page_id,
                f"Confluence page {page_id} updated successfully.",
                new_version=current_version + 1,
                task_user=task_user,
                token_source=get_confluence_token_source(task_user),
            )

        except requests.exceptions.HTTPError as exc:
            if exc.response.status_code == 409 and attempt < CONFLUENCE_UPDATE_RETRIES:
                logger.warning(
                    "Confluence page version conflict. Retrying.",
                    extra={'page_id': page_id, 'attempt': attempt, 'task_user': task_user},
                )
                continue
            return _classify_http_error(exc, page_id, current_method, task_user)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            logger.error(
                "Confluence page structure parsing failed.",
                extra={'page_id': page_id, 'error': str(exc), 'task_user': task_user},
            )
            return _failure_result(
                page_id,
                f"Confluence page structure parsing failed for page {page_id}: {exc}",
                'page_structure_error',
                error=str(exc),
                task_user=task_user,
                token_source=get_confluence_token_source(task_user),
            )
        except requests.exceptions.RequestException as exc:
            logger.error(
                "Confluence network error during page update.",
                extra={'page_id': page_id, 'error': str(exc), 'task_user': task_user},
            )
            return _failure_result(
                page_id,
                f"Confluence network error while updating page {page_id}: {exc}",
                'network_error',
                error=str(exc),
                task_user=task_user,
                token_source=get_confluence_token_source(task_user),
            )

    return _failure_result(
        page_id,
        f"Confluence update for page {page_id} did not complete after all retries.",
        'retry_exhausted',
        task_user=task_user,
        token_source=get_confluence_token_source(task_user),
    )

