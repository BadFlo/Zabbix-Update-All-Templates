import argparse
import difflib
import json
import sys
import logging
import re
import os
import shutil
import urllib.request
from zipfile import ZipFile
from time import strftime

import requests
import yaml
from tabulate import tabulate

from utils import zabbix_url, get_file, get_config_value, get_next_backup_id


COMMANDS_LIST = [["help", "Show all commands"],
                 ["template list", "Show all templates and ID"],
                 ["template update", "Update one template"],
                 ["template update all", "Update all templates"],
                 ["template update unused", "Update templates not used by any host"],
                 ["template changes", "Show changed used templates and pick which to update"],
                 ["backup create", "Create backup of one template"],
                 ["backup create all", "Create backup of all templates"],
                 ["backup create used", "Create backup of the templates used by hosts"],
                 ["backup list", "Show list of all backups"],
                 ["backup restore", "Restore selected backup"],
                 ["backup delete", "Delete selected backup"],
                 ["backup cleanup", "Delete old backups, keeping the newest ones"],
                 ["about", "About script"],
                 ["exit", "Close script"]]

DEFAULT_BACKUPS_KEPT = 5

SCRIPT_INFO = [["Version", "1.0"], ["Author", "Andrzej Pietryga"], ["Contact", "https://github.com/Udeus"],
               ["License", "GPL-3.0"], ["Repository", "https://github.com/Udeus/Zabbix-Update-All-Templates"]]

parser = argparse.ArgumentParser(description="Zabbix Update all templates | More info: https://github.com/Udeus/Zabbix-Update-All-Templates")
parser.add_argument("--url", type=str, help="Zabbix url address")
parser.add_argument("--token", type=str, help="API token")
parser.add_argument("--update", action="store_true", help="Update templates not used by any host or host prototype")
parser.add_argument("--include-used", action="store_true", help="With --update: also update used templates (update everything)")
parser.add_argument("--changes", action="store_true", help="List used templates that differ from upstream, show the change and pick which to update")
parser.add_argument("--diff-lines", type=int, default=40, help="With --changes: diff lines shown per template, 0 = full diff (default 40)")
parser.add_argument("--backup-used", action="store_true", help="Back up the templates used by hosts (runs before --update/--changes)")
parser.add_argument("--cleanup-backups", type=int, metavar="KEEP", help="Delete old backups, keeping the KEEP newest (runs last)")
parser.add_argument("--no-verify", action="store_true", help="Turn off verify SSL")
parser.add_argument("--tag", type=str, help="Override Zabbix release tag version (e.g., 6.4 or 6.0)")
args = parser.parse_args()

logging.basicConfig(filename='actions.log', format="[%(asctime)s]%(message)s", datefmt="%Y-%m-%d %H:%M", level=logging.INFO, encoding='utf-8')

verify_ssl = not args.no_verify
zabbix_version = None

if not verify_ssl:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

try:
    terminal_width = os.get_terminal_size().columns
except OSError:
    terminal_width = 80


api_url = zabbix_url(
    get_config_value(
        env_var='ZABBIX_URL',
        arg_value=args.url,
        input_prompt="Zabbix url address: "
    )
)


api_token = get_config_value(
    env_var='ZABBIX_API_TOKEN',
    arg_value=args.token,
    input_prompt="Zabbix API token: "
)


def connect_api(api_date, api_header=False):
    if zabbix_version == '6.0':
        api_header = {'Content-Type': 'application/json-rpc'}
        api_date = json.loads(api_date)
        api_date['auth'] = api_token
        api_date = json.dumps(api_date)
    elif not api_header and zabbix_version != '6.0':
        api_header = {'Authorization': 'Bearer ' + api_token, 'Content-Type': 'application/json-rpc'}

    response = requests.post(api_url, data=api_date, headers=api_header, verify=verify_ssl)

    try:
        response = response.json()['result']
    except KeyError as e:
        logging.error(f"Unexpected error: {e}")
        response = response.json()['error']
        print(f'API error: {response}')

    return response


try:
    data = '{"jsonrpc":"2.0","method":"apiinfo.version","params":{},"id":1}'
    header = {'Content-Type': 'application/json-rpc'}

    zabbix_version = connect_api(data, header)
    if args.tag:
        zabbix_version = args.tag
    else:
        zabbix_version = re.search("^([0-9].[0-9])", zabbix_version).group(0)

except requests.exceptions.SSLError as e:
    logging.error(f"Unexpected error: {e}")
    print(f"Error SSL: {e}")
    quit()

except requests.exceptions.RequestException as e:
    logging.error(f"Unexpected error: {e}")
    print(f"Error API: {e}")
    quit()

except Exception as e:
    logging.error(f"Unexpected error: {e}")
    print(f"Error: {e}")
    quit()


# Check API Token
try:
    data = '{"jsonrpc": "2.0","method": "token.get","params": {"output": "extend"},"id": 1}'
    header = {'Authorization': 'Bearer ' + api_token, 'Content-Type': 'application/json-rpc'}

    connect_api(data, header)

except Exception:
    logging.error("Error API: Correct your token")
    print("Error API: Correct your token")
    quit()


def get_templates():
    api_date = '{"jsonrpc": "2.0","method": "template.get","params": {"output": ["name", "groupid"]},"id": 1}'
    response = connect_api(api_date)
    print(tabulate(response, headers="keys", tablefmt="psql"))


def create_one_backup():
    template_id = input("Template ID: ")

    api_date = f'{{"jsonrpc": "2.0","method": "template.get","params": {{"output": ["name"],"templateids": "{template_id}"}},"id": 1}}'
    template_name = connect_api(api_date)[0]['name']

    api_date = f'{{"jsonrpc": "2.0","method": "configuration.export","params": {{"options": {{"templates": ["{template_id}"]}},"format": "yaml"}},"id": 1}}'
    response = connect_api(api_date)

    backup_id = get_next_backup_id()
    date_create = strftime("%d.%m.%Y")
    time_create = strftime("%H.%M")
    backup_path = f"backups/{backup_id}-{date_create}-{time_create}"
    os.makedirs(backup_path, exist_ok=True)

    with open(f'backups/{backup_id}-{date_create}-{time_create}/{template_name}.yaml', 'w', encoding='utf-8') as f:
        f.write(response)

    logging.info(f'[BACKUP] Backup {template_name} template created')

    print(f"Backup template {template_name} created")


def write_backup(template_list):
    backup_id = get_next_backup_id()
    date_create = strftime("%d.%m.%Y")
    time_create = strftime("%H.%M")
    backup_path = f"backups/{backup_id}-{date_create}-{time_create}"
    os.makedirs(backup_path, exist_ok=True)

    list_length = len(template_list)
    try:
        for template_number, item in enumerate(template_list, 1):
            template_id = item['templateid']
            template_name = item['name']

            api_date = f'{{"jsonrpc": "2.0","method": "configuration.export","params": {{"options": {{"templates": ["{template_id}"]}},"format": "yaml"}},"id": 1}}'
            response = connect_api(api_date)

            print(f'{template_number}/{list_length}')

            with open(f"{backup_path}/{template_name.replace('/', '_')}.yaml", 'w', encoding='utf-8') as f:
                f.write(response)
    except KeyboardInterrupt:
        # A partial backup would later restore as if it were complete.
        shutil.rmtree(backup_path, ignore_errors=True)
        print(f'\nIncomplete backup {backup_path} removed')
        raise

    return backup_path


def create_backups():
    api_date = '{"jsonrpc": "2.0","method": "template.get","params": {"output": ["name", "groupid"]},"id": 1}'
    write_backup(connect_api(api_date))

    logging.info(f'[BACKUP] All backups created')
    print('All backups created')


def create_used_backups():
    try:
        usage = get_template_usage()
    except RuntimeError as e:
        logging.error(f"Unexpected error: {e}")
        print(f"Error: cannot determine template usage, no backup created: {e}")
        return

    used = [{'templateid': t['id'], 'name': t['name']} for t in usage.values() if t['hosts'] or t['prototypes']]
    backup_path = write_backup(sorted(used, key=lambda t: t['name']))

    logging.info(f'[BACKUP] Backup of {len(used)} used templates created: {backup_path}')
    print(f'Backup of {len(used)} used templates created: {backup_path}')


def backup_dirs():
    """Backup directory names, oldest (lowest ID) first."""
    if not os.path.exists("backups"):
        return []
    found = []
    for backup_dir in os.listdir("backups"):
        parts = backup_dir.split('-')
        if len(parts) == 3 and parts[0].isdigit() and os.path.isdir(os.path.join("backups", backup_dir)):
            found.append((int(parts[0]), backup_dir))
    return [backup_dir for _, backup_dir in sorted(found)]


def cleanup_backups(keep=None):
    interactive = keep is None
    if interactive:
        list_backups()
        answer = input(f"Keep how many of the newest backups? [{DEFAULT_BACKUPS_KEPT}]: ").strip()
        try:
            keep = int(answer) if answer else DEFAULT_BACKUPS_KEPT
        except ValueError:
            print(f"Not a number: {answer}")
            return
    if keep < 1:
        print("At least one backup must be kept")
        return

    old = backup_dirs()[:-keep]
    if not old:
        print(f"Nothing to clean up, {len(backup_dirs())} backups found")
        return

    print(f"Backups to delete ({len(old)}): {', '.join(old)}")
    if interactive:
        confirmation = input("Delete them? (yes/no): ").strip().lower()
        if confirmation != 'yes':
            print("Backup cleanup cancelled")
            return

    for backup_dir in old:
        shutil.rmtree(os.path.join("backups", backup_dir))
    logging.info(f"[BACKUP] Cleanup deleted {len(old)} backups: {', '.join(old)}")
    print(f"{len(old)} backups deleted, {keep} newest kept")


def list_backups():
    if not os.path.exists("backups"):
        print("No backups found")
        return

    backups_list = []
    for backup_dir in sorted(os.listdir("backups")):
        backup_path = os.path.join("backups", backup_dir)
        if os.path.isdir(backup_path):
            try:
                id_date_time = backup_dir.split('-')
                if len(id_date_time) == 3:
                    backup_id = id_date_time[0]
                    date = id_date_time[1]
                    time = id_date_time[2]

                    templates_count = len([f for f in os.listdir(backup_path) if f.endswith('.yaml')])
                    backups_list.append([backup_id, date, time, templates_count])
            except:
                continue

    if not backups_list:
        print("No backups found")
    else:
        print(tabulate(backups_list, headers=["ID", "Date", "Time", "Templates count"], tablefmt="psql"))


def delete_backup():
    list_backups()

    backup_id = input("Enter backup ID to delete: ")

    backup_to_delete = None
    for backup_dir in os.listdir("backups"):
        if backup_dir.startswith(f"{backup_id}-"):
            backup_to_delete = backup_dir
            break

    if backup_to_delete is None:
        print(f"Backup with ID {backup_id} not found. Use 'backup list' to see available backups.")
        return

    confirmation = input(f"Are you sure you want to delete backup {backup_to_delete}? (yes/no): ").strip().lower()

    if confirmation.lower() == 'yes':
        try:
            backup_path = os.path.join("backups", backup_to_delete)
            shutil.rmtree(backup_path)
            print(f"Backup {backup_to_delete} has been deleted")
            logging.info(f'[BACKUP] Deleted backup {backup_to_delete}')
        except Exception as e:
            print(f"Error occurred while deleting backup: {e}")
            logging.error(f'[BACKUP] Error deleting backup {backup_to_delete}: {e}')
    else:
        print("Backup deletion cancelled")


def restore_backup():
    list_backups()

    backup_id = input("Enter backup ID to restore: ")

    backup_to_restore = None
    for backup_dir in os.listdir("backups"):
        if backup_dir.startswith(f"{backup_id}-"):
            backup_to_restore = backup_dir
            break

    if backup_to_restore is None:
        print(f"Backup with ID {backup_id} not found. Use 'backup list' to see available backups.")
        return

    backup_path = os.path.join("backups", backup_to_restore)
    if not os.path.exists(backup_path):
        print(f"Backup directory does not exist: {backup_path}")
        return

    confirmation = input(f"Are you sure you want to restore backup {backup_to_restore}? (yes/no): ").strip().lower()

    if confirmation.lower() == 'yes':
        try:
            for file in os.listdir(backup_path):
                if file.endswith('.yaml'):
                    template_file = os.path.join(backup_path, file)
                    update_template(template_file)
                    print(f"Restored template: {file}")

            print(f"Successfully restored backup {backup_to_restore}")
            logging.info(f'[BACKUP] Restored backup {backup_to_restore}')
        except Exception as e:
            print(f"Error occurred while restoring backup: {e}")
            logging.error(f'[BACKUP] Error restoring backup {backup_to_restore}: {e}')
    else:
        print("Backup restoration cancelled")


def update_template(filename):
    print(f'Update: {filename}')
    data_file = get_file(filename)
    api_date = f'{{"jsonrpc": "2.0","method": "configuration.import","params": {{"format": "json","rules": {{"templates": {{"createMissing": true,"updateExisting": true}},"items": {{"createMissing": true,"updateExisting": true,"deleteMissing": true}},"triggers": {{"createMissing": true,"updateExisting": true,"deleteMissing": true}},"discoveryRules": {{"createMissing": true,"updateExisting": true,"deleteMissing": true}},"graphs": {{"createMissing": true,"updateExisting": true,"deleteMissing": true}},"httptests": {{"createMissing": true,"updateExisting": true,"deleteMissing": true}},"templateDashboards": {{"createMissing": true,"updateExisting": true,"deleteMissing": true}},"valueMaps": {{"createMissing": true,"updateExisting": false}}}},"source": {data_file} }},"id": 1}}'
    connect_api(api_date)



def download_templates():
    print(f'Downloading all templates for Zabbix')

    if args.tag:
        ref_path = f"refs/tags/{zabbix_version}"
    else:
        ref_path = f"refs/heads/release/{zabbix_version}"

    repo_url = f'https://git.zabbix.com/rest/api/latest/projects/ZBX/repos/zabbix/archive?at={ref_path}&format=zip'

    name_zip_file = "zabbix.zip"
    try:
        shutil.rmtree("templates")
    except:
        pass

    try:
        urllib.request.urlretrieve(repo_url, name_zip_file)
    except Exception as e:
        logging.error(f"Failed to download templates from {repo_url}: {e}")
        print(f"Error: Failed to download templates for version/tag '{zabbix_version}' — URL not found or invalid.")
        quit()

    with ZipFile(name_zip_file, 'r') as zip_ref:
        zip_ref.extractall("tmp/")
    os.remove(name_zip_file)
    shutil.move("tmp/templates", "templates")
    shutil.rmtree("tmp")



def update_all_template():
    for root, dirs, files in os.walk('templates'):
        for file in files:
            if file.endswith('.yaml'):
                template_file = os.path.join(root, file)
                update_template(template_file)

    logging.info(f'[TEMPLATE] Updated all templates')
    print('All templates updated')


def update_one_template():
    template_name = input("Template Name: ")
    full_template_name = f'name: \'{template_name}\''

    for root, dirs, files in os.walk('templates'):
        for file in files:
            if file.endswith('.yaml'):
                file_path = os.path.join(root, file)
                try:
                    with open(file_path, 'r', encoding='utf-8') as file:
                        content = file.read()
                        if full_template_name in content:
                            update_template(file_path)
                except Exception as e:
                    logging.error(f"Unexpected error: {e}")
                    print(f"Error file {file_path}: {e}")

    logging.info(f'[TEMPLATE] Updated template {template_name}')
    print(f'Updated template {template_name}')


def api_call(method, params):
    response = connect_api(json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}))
    if not isinstance(response, (list, str)):
        raise RuntimeError(f'{method} failed: {response}')
    return response


YAML_LOADER = getattr(yaml, 'CSafeLoader', yaml.SafeLoader)
YAML_DUMPER = getattr(yaml, 'CSafeDumper', yaml.SafeDumper)
upstream_cache = None


def load_upstream_files():
    global upstream_cache
    if upstream_cache is not None:
        return upstream_cache
    upstream = []
    for root, dirs, files in os.walk('templates'):
        for file in sorted(files):
            if not file.endswith('.yaml'):
                continue
            path = os.path.join(root, file)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    export = yaml.load(f, Loader=YAML_LOADER)['zabbix_export']
            except Exception as e:
                logging.error(f"Unexpected error: {e}")
                print(f"Error file {path}: {e}")
                continue
            names = [t['template'] for t in export.get('templates', [])]
            if names:
                upstream.append({'path': path, 'export': export, 'names': names})
    upstream_cache = upstream
    return upstream


def get_template_usage():
    """Return {technical name: {'id', 'name', 'hosts', 'prototypes'}} for every template on the server."""
    templates = api_call('template.get', {"output": ["host", "name"], "selectParentTemplates": ["templateid"]})
    hosts = api_call('host.get', {"output": ["hostid"], "selectParentTemplates": ["templateid"]})
    prototypes = api_call('hostprototype.get', {"output": ["hostid"], "selectTemplates": ["templateid"],
                                                "selectDiscoveryRule": ["hostid"]})

    linked = {t['templateid']: [p['templateid'] for p in t.get('parentTemplates', [])] for t in templates}

    def closure(ids):
        seen, todo = set(), list(ids)
        while todo:
            tid = todo.pop()
            if tid not in seen:
                seen.add(tid)
                todo.extend(linked.get(tid, []))
        return seen

    host_count = {tid: 0 for tid in linked}
    proto_count = {tid: 0 for tid in linked}
    for host in hosts:
        for tid in closure(p['templateid'] for p in host.get('parentTemplates', [])):
            host_count[tid] = host_count.get(tid, 0) + 1
    for proto in prototypes:
        # hostprototype.get also returns the prototypes defined on templates themselves (VMware, cloud
        # templates...). Those monitor nothing until the template is on a host, where the inherited copy
        # is returned and counted anyway.
        if proto.get('discoveryRule', {}).get('hostid') in linked:
            continue
        for tid in closure(p['templateid'] for p in proto.get('templates', [])):
            proto_count[tid] = proto_count.get(tid, 0) + 1

    return {t['host']: {'id': t['templateid'], 'name': t['name'],
                        'hosts': host_count[t['templateid']], 'prototypes': proto_count[t['templateid']]}
            for t in templates}


def is_used(usage, names):
    return any(n in usage and (usage[n]['hosts'] or usage[n]['prototypes']) for n in names)


def update_unused_templates():
    try:
        usage = get_template_usage()
    except RuntimeError as e:
        logging.error(f"Unexpected error: {e}")
        print(f"Error: cannot determine template usage, nothing updated: {e}")
        return

    skipped = []
    updated = 0
    for entry in load_upstream_files():
        if is_used(usage, entry['names']):
            skipped.append(entry)
        else:
            update_template(entry['path'])
            updated += 1

    logging.info(f'[TEMPLATE] Updated {updated} unused templates, skipped {len(skipped)} used')
    print(f'{updated} unused templates updated, {len(skipped)} used templates skipped:')
    for entry in skipped:
        print(f"  {', '.join(entry['names'])}")
    print("Use 'template changes' (or --changes) to review and update used templates")


def export_normalized(export):
    export = {k: v for k, v in export.items() if k not in ('version', 'date')}
    return yaml.dump(export, Dumper=YAML_DUMPER, sort_keys=True, allow_unicode=True, width=1000, default_flow_style=False).splitlines()


def vendor_version(export):
    versions = {str(t.get('vendor', {}).get('version', '?')) for t in export.get('templates', [])}
    return ','.join(sorted(versions))


def parse_selection(answer, count):
    answer = answer.strip().lower()
    if answer == 'all':
        return list(range(1, count + 1))
    picked = []
    for part in answer.replace(' ', '').split(','):
        if not part:
            continue
        if '-' in part:
            start, end = part.split('-', 1)
            picked.extend(range(int(start), int(end) + 1))
        else:
            picked.append(int(part))
    bad = [n for n in picked if not 1 <= n <= count]
    if bad:
        raise ValueError(f'out of range: {bad}')
    return sorted(set(picked))


def show_used_template_changes():
    try:
        usage = get_template_usage()
    except RuntimeError as e:
        logging.error(f"Unexpected error: {e}")
        print(f"Error: cannot determine template usage: {e}")
        return

    changed = []
    for entry in load_upstream_files():
        if not is_used(usage, entry['names']):
            continue
        ids = [usage[n]['id'] for n in entry['names'] if n in usage]
        try:
            current_raw = api_call('configuration.export', {"options": {"templates": ids}, "format": "yaml"})
        except RuntimeError as e:
            print(f"Error exporting {', '.join(entry['names'])}: {e}")
            continue
        current = yaml.load(current_raw, Loader=YAML_LOADER)['zabbix_export']
        diff = list(difflib.unified_diff(export_normalized(current), export_normalized(entry['export']),
                                         'server', 'upstream', n=2, lineterm=''))
        if diff:
            changed.append({**entry, 'current': current, 'current_raw': current_raw, 'diff': diff})

    if not changed:
        print('All used templates match upstream')
        return

    os.makedirs('diffs', exist_ok=True)
    for f in os.listdir('diffs'):
        os.remove(os.path.join('diffs', f))

    rows = []
    for number, entry in enumerate(changed, 1):
        names = entry['names']
        display = ', '.join(usage[n]['name'] if n in usage else n for n in names)
        hosts = sum(usage[n]['hosts'] for n in names if n in usage)
        prototypes = sum(usage[n]['prototypes'] for n in names if n in usage)
        added = sum(1 for l in entry['diff'] if l.startswith('+') and not l.startswith('+++'))
        removed = sum(1 for l in entry['diff'] if l.startswith('-') and not l.startswith('---'))
        entry['display'] = display
        entry['diff_file'] = os.path.join('diffs', f'{number:02d}-{names[0]}.diff'.replace('/', '_'))
        with open(entry['diff_file'], 'w', encoding='utf-8') as f:
            f.write('\n'.join(entry['diff']) + '\n')
        rows.append([number, display, hosts, prototypes,
                     f"{vendor_version(entry['current'])} -> {vendor_version(entry['export'])}", f'+{added} -{removed}'])

        print(f"\n===== [{number}] {display} ({entry['path']})")
        shown = entry['diff'] if args.diff_lines <= 0 else entry['diff'][:args.diff_lines]
        print('\n'.join(shown))
        if len(shown) < len(entry['diff']):
            print(f"... {len(entry['diff']) - len(shown)} more lines in {entry['diff_file']}")

    print()
    print(tabulate(rows, headers=["#", "Template", "Hosts", "Prototypes", "Vendor version", "Diff"], tablefmt="psql"))
    print("'-' lines are the server's current definition (including local changes), '+' lines are upstream")
    print("Full diffs saved in diffs/")

    if not sys.stdin.isatty():
        return

    while True:
        answer = input("Update which (e.g. 1,3,5-7 / all / empty = none): ")
        try:
            picked = parse_selection(answer, len(changed))
            break
        except ValueError as e:
            print(f"Invalid selection: {e}")
    if not picked:
        print('Nothing updated')
        return

    backup_id = get_next_backup_id()
    backup_path = f"backups/{backup_id}-{strftime('%d.%m.%Y')}-{strftime('%H.%M')}"
    os.makedirs(backup_path, exist_ok=True)
    for number in picked:
        entry = changed[number - 1]
        # Named after the first template only: the joined display name of a multi-template file can exceed
        # the 255-byte file name limit.
        first = entry['names'][0]
        file_name = usage[first]['name'] if first in usage else first
        with open(os.path.join(backup_path, f"{file_name.replace('/', '_')}.yaml"), 'w', encoding='utf-8') as f:
            f.write(entry['current_raw'])
    logging.info(f'[BACKUP] Backup {backup_path} created before updating used templates')
    print(f'Backup of the picked templates created: {backup_path}')

    for number in picked:
        entry = changed[number - 1]
        update_template(entry['path'])
        logging.info(f"[TEMPLATE] Updated used template {entry['display']}")
    print(f'{len(picked)} used templates updated')


def help_command():
    print(tabulate(COMMANDS_LIST, headers=["Command", "Description"], tablefmt="psql"))
    print("How to use: https://github.com/Udeus/Zabbix-Update-All-Templates")


def print_about():
    print(tabulate(SCRIPT_INFO, tablefmt="psql"))


def exit_script():
    print("Closing the script...")
    if os.path.exists("templates"):
        shutil.rmtree("templates")
    quit()


commands = {'help': help_command,
            'template list': get_templates,
            'template update': update_one_template,
            'template update all': update_all_template,
            'template update unused': update_unused_templates,
            'template changes': show_used_template_changes,
            'backup create': create_one_backup,
            'backup create all': create_backups,
            'backup create used': create_used_backups,
            'backup list': list_backups,
            'backup restore': restore_backup,
            'backup delete': delete_backup,
            'backup cleanup': cleanup_backups,
            'about': print_about,
            'exit': exit_script}


def execute_command():
    try:
        command = input("Command: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print()
        exit_script()
    action = commands.get(command)
    if action:
        try:
            action()
        except KeyboardInterrupt:
            logging.info(f'[MENU] Command {command} interrupted')
            print(f"\nCommand '{command}' interrupted, anything it finished before stays done")
    else:
        print("Command not found. Type 'help' to see available commands.")


if api_token and api_url:
    if args.backup_used or args.update or args.changes or args.cleanup_backups is not None:
        if args.backup_used:
            create_used_backups()
        if args.update or args.changes:
            download_templates()
        if args.update:
            if args.include_used:
                update_all_template()
            else:
                update_unused_templates()
        if args.changes:
            show_used_template_changes()
        if args.cleanup_backups is not None:
            cleanup_backups(args.cleanup_backups)
        quit()

    download_templates()
    help_command()
    while True:
        execute_command()
