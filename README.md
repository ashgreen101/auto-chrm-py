# auto-chrm-py

AdsPower-free local Chrome profile runtime desktop tool.

This project is now a clean scaffold for improving local Chrome profile startup,
profile persistence, CDP connection, and future profile sync/migration features.
It intentionally does not include real account data, cloud update logic, or the
old business automation scripts.

## Structure

- `app/runtime/`: local Chrome profile runtime, fingerprint, proxy, extension handling
- `app/scheduler/`: task execution and session management
- `app/services/`: application-facing service layer
- `app/gui/`: desktop GUI for profiles, runtime control, and task execution
- `scripts/`: minimal task-script interface plus one example script
- `config/`: static local configuration and script catalog
- `data/`: local runtime data, profiles, reports, and cache

## Current Capabilities

- Create, update, delete, and list local Chrome profiles
- Persist profile metadata, proxy config, fingerprint config, and runtime state
- Start/stop local Chrome per profile
- Retrieve `ws_url`, `debug_port`, and `pid` for CDP automation
- Run task scripts through the fixed `<module_name>_actions(ws_url, stop_event=None)` interface

## Script Interface

Business scripts live in `scripts/` and must expose an entry function named after
the module:

```python
def sample_chrome_task_actions(ws_url, stop_event=None):
    ...
```

`sample_chrome_task.py` shows how to connect to the running Chrome profile with
Playwright over CDP. Add new scripts to `config/script_catalog.json` so they show
up in the GUI.


## Run Locally

Windows:

```bat
start.bat
```

macOS:

```bash
./start.sh
```

You can also double-click `start.command` in Finder. Both launchers create a local
`venv`, install `requirements.txt`, and run `main.py`. Install Google Chrome
first, or set `config/app_config.json` `chrome_path` to a local Chrome/Chromium
executable.
