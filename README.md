# Zabbix-Update-All-Templates


[![](https://img.shields.io/badge/View-My_Profile-green?logo=GitHub)](https://github.com/Udeus)
[![](https://img.shields.io/badge/View-My_Repositories-blue?logo=GitHub)](https://github.com/Udeus?tab=repositories)
![](https://img.shields.io/github/license/udeus/zabbix-import-hosts)

Update all Zabbix templates

## Requirements
- Python 3.x + pip
- Zabbix server 6.0.X or 7.0.X


## Installation and run script
Download scripts:
```
git clone https://github.com/Udeus/Zabbix-Update-All-Templates.git && cd Zabbix-Update-All-Templates
```
<br>

Install the required libraries:
```python3.12
pip install -r requirements.txt
```
<br>

Debian based systems may show an error message "error: externally-managed-environment".
<br>
In this case just install dependencies manually

```
apt install python3-requests python3-tabulate python3-yaml
```

<br>

Run script:
```
python main.py --url <zabbix_address_url> --token <zabbix_api_token>
```
Example:
`
python main.py --url http://192.168.1.105 --token d36cab4cb00097b11bb97739828aed93ec521858de3e007a2d91a2047ff5a72d
`
<br>
<br>

**OR:**

```
python main.py
```
Next type url and token api


## Commands

| Command             | Description                    |
|---------------------|--------------------------------|
| help                | Show all commands              |
| template list       | Show all templates and ID      |
| template update     | Update one template            |
| template update all    | Update all templates                                  |
| template update unused | Update templates not used by any host                 |
| template changes       | Show changed used templates, pick which to update     |
| backup create          | Create backup of one template                         |
| backup create all      | Create backup of all templates                        |
| backup create used     | Create backup of the templates used by hosts          |
| backup list            | Show list of all backups                              |
| backup restore         | Restore selected backup                               |
| backup delete          | Delete selected backup                                |
| backup cleanup         | Delete old backups, keeping the newest ones (asks)    |
| about                  | About script                                          |
| exit                   | Close script                                          |

Ctrl-C at the `Command:` prompt (or Ctrl-D) closes the script like `exit`. Ctrl-C while a command
runs stops that command and returns to the prompt; whatever it already did (templates imported,
backup files written) is not rolled back.

## Non-interactive switches

| Switch                      | Effect                                                                 |
|-----------------------------|------------------------------------------------------------------------|
| `--update`                  | Update only the templates no host or host prototype uses               |
| `--update --include-used`   | Update every template (the old `--update` behaviour)                   |
| `--changes`                 | Diff each used template against upstream, then prompt for which to update |
| `--diff-lines N`            | Diff lines printed per template with `--changes` (default 40, 0 = all) |
| `--backup-used`             | Back up every template used by a host or host prototype                |
| `--cleanup-backups KEEP`    | Delete all but the KEEP newest backups, without asking (KEEP >= 1)     |

The switches combine and always run in this order: `--backup-used`, `--update`, `--changes`,
`--cleanup-backups`. For example `--backup-used --update --cleanup-backups 5` backs up the used
templates, updates the unused ones and then trims `backups/` to the 5 newest. "Newest" means the
highest backup ID. `--backup-used` and `--cleanup-backups` on their own skip the upstream download.

A template counts as used when a host, or a host prototype on a host's discovery rule, links it, directly
or through another template. Host prototypes defined inside templates (VMware, the cloud templates...)
do not count. A file holding several templates counts as used if any of them is.

`--changes` compares the server's own export of each used template with the upstream file
(ignoring `version` and `date`), so local edits on the server show up as `-` lines and would be
overwritten by the update. Full diffs are written to `diffs/`. Before importing the picked
templates it writes their current export to a new backup (`backup list` / `backup restore`).
Without a terminal on stdin it only lists, it never prompts.

### License

License: https://github.com/Udeus/Zabbix-Update-All-Templates?tab=GPL-3.0-1-ov-file
