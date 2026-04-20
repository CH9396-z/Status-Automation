# Aura — Status Automation Agent

An automation agent that fetches sprint health data from Jira, evaluates it against configurable rules, and updates Confluence pages with the resulting status.

## Architecture

```
main.py                          # Supported production entry point
agent.py                         # Compatibility wrapper around main.py
config.py                        # Loads .env credentials & YAML configs
│
├── core/
│   ├── scheduler.py             # Filters tasks by cron schedule
│   └── processor.py             # Orchestrates fetch → evaluate → update
│
├── connectors/
│   ├── jira_connector.py        # Jira REST API calls (sprint health)
│   └── confluence_connector.py  # Confluence GET → Modify → PUT cycle
│
├── automation_tasks.yaml        # Task definitions (WHAT/WHERE/WHEN)
├── criteria_templates.yaml      # Rule templates (HOW to evaluate)
│
└── tests/
    ├── test_jira_data.py        # Standalone Jira API test script
    ├── test_confluence_update.py # Standalone Confluence update test
    └── sample_script.py         # Confluence request helper
```

## How It Works

1. **Schedule check** — `scheduler.py` uses `croniter` to determine whether each enabled task already had a scheduled occurrence earlier today and has not yet completed successfully today.
2. **Data fetch** — `processor.py` matches each task to its template from `criteria_templates.yaml`, then dispatches to the appropriate connector (e.g. `jira_connector`) to fetch live metrics.
3. **Rule evaluation** — The fetched parameters (e.g. `time_elapsed`, `work_complete`) are evaluated against ordered rules using a restricted expression evaluator that supports safe arithmetic and comparisons.
4. **Confluence update** — The resulting status is written to a specific table cell on a Confluence page via the REST API.

## Setup

### Prerequisites

- Python 3.10+
- Access to a Jira and Confluence instance with valid API tokens

### Installation

```bash
pip install -r requirements.txt
```

### Configuration

Create a `.env` file in the project root:

```env
JIRA_URL=https://your-jira-instance.com
JIRA_TOKEN=your-jira-bearer-token

CONFLUENCE_URL=https://your-confluence-instance.com
CONFLUENCE_TOKEN=your-confluence-bearer-token

# Optional per-user PATs for enterprise access constraints
CONFLUENCE_TOKEN_ADMINTRIBE=admintribe_personal_pat
CONFLUENCE_TOKEN_ANOTHERUSER=another_user_personal_pat

# Optional machine-wide override during migration only
CONFLUENCE_TOKEN_OVERRIDE=temporary_machine_wide_pat

# Optional runtime hardening knobs
REQUEST_TIMEOUT_SECONDS=30
MAX_REQUEST_RETRIES=3
CONFLUENCE_UPDATE_RETRIES=2
CONFLUENCE_FALLBACK_TO_FILE=true
CONFLUENCE_FALLBACK_DIR=artifacts/confluence_failed_updates

# Optional logging knobs
LOG_LEVEL=INFO
LOG_TO_FILE=true
LOG_DIR=logs
LOG_BACKUP_COUNT=14
```

### Defining Tasks

Edit `automation_tasks.yaml` to add automation jobs:

```yaml
- task_name: "Squad#1 Sprint Health"
  enabled: true
  schedule: "0 9 * * 1-5"          # 9:00 AM, Mon–Fri
  template: sprint_health_check_v2
  confluence_target:
    page_id: '1105446260'
    location:
      type: table_cell
      table_index: 0
      row: 1
      column: 2
  source_details:
    board_id: '392'
```

### Defining Templates

Edit `criteria_templates.yaml` to add or modify rule templates:

```yaml
sprint_health_check_v2:
  source: jira_sprint_health_gadget
  provides:
    - time_elapsed
    - work_complete
  rules:
    - status: "🔴 Off Track"
      condition: time_elapsed - work_complete > 20
    - status: "🟡 At Risk"
      condition: time_elapsed - work_complete > 10
    - status: "🟢 On Track"
      condition: 'True'
```

Rules are evaluated top-down; the first match wins. Conditions support arithmetic, boolean operators, and comparisons over the values provided by the connector.

## Usage

```bash
# Run via the modular entry point
python main.py

# Or run the compatibility wrapper
python agent.py
```

For this laptop-oriented deployment model, you do not need to run the OS scheduler every minute. Run the agent once a day at a time later than your latest task cron time:

```
0 18 * * 1-5 cd /path/to/project && python main.py
```

The runtime will:

- run each eligible task at most once per calendar day,
- skip duplicate runs later the same day after a successful update,
- still execute a task if the machine starts later in the same day after that task's scheduled cron time.

Example: if a task is configured for `0 9 * * 1-5` and the laptop is asleep at 9:00 AM but the agent runs at 6:00 PM, the task still runs once for that weekday. If the machine is off for the full day, the task is not replayed on the following day.

## Logging

The production runtime logs to stdout and, by default, also writes rotating log files to the `logs/` directory.

- `LOG_LEVEL` controls the minimum level written to console and file.
- `LOG_TO_FILE` enables or disables file logging.
- `LOG_DIR` controls the directory where `aura.log` is written.
- `LOG_BACKUP_COUNT` controls how many daily rotated log files are kept.
- `EXECUTION_HISTORY_FILE` controls where the once-per-day success history is stored.

This makes post-deployment investigation possible without changing code.

## Confluence Access Mitigation

The runtime supports per-user Confluence PAT selection using the task-level `user` field from `automation_tasks.yaml`.

- The runtime first looks for `CONFLUENCE_TOKEN_<NORMALIZED_USER>`, for example `CONFLUENCE_TOKEN_ADMINTRIBE` for `user: "AdminTribe"`.
- If no user-specific PAT exists, it falls back to `CONFLUENCE_TOKEN`.
- `CONFLUENCE_TOKEN_OVERRIDE` is still supported as a temporary migration path, but the preferred enterprise model is per-user PATs.
- This helps when a user already has page access but the shared token does not.
- A PAT does not bypass Confluence permissions; it only uses the access already granted to the token owner.
- If a Confluence update fails, the runtime logs whether the problem looks like an invalid or expired PAT (`401`) or an authenticated user lacking page permission (`403`).
- When an update cannot be written to Confluence, the intended output is saved locally under `artifacts/confluence_failed_updates/` by default so the result is not lost.

## Dependencies

| Package | Purpose |
|---|---|
| `PyYAML` | Parse YAML configuration files |
| `requests` | HTTP calls to Jira & Confluence APIs |
| `beautifulsoup4` | Parse and modify Confluence page HTML |
| `croniter` | Evaluate cron schedule expressions |
| `python-dotenv` | Load `.env` file into environment variables |

