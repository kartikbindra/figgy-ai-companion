"""Install project-local dependencies. Model weights are an explicit optional download."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--download-model', action='store_true', help='Also download the pinned ~9.34 GB checkpoint')
parser.add_argument('--ui-only', action='store_true', help='Build the interface without installing model packages')
args = parser.parse_args()

def run(command):
    subprocess.run(command, cwd=root, check=True)

venv_python = root / ('.venv/Scripts/python.exe' if sys.platform == 'win32' else '.venv/bin/python')

if not args.ui_only:
    if not venv_python.exists():
        run([shutil.which('python3.12') or shutil.which('python') or sys.executable, '-m', 'venv', str(root / '.venv')])
    run([str(venv_python), '-m', 'ensurepip'])
    run([str(venv_python), '-m', 'pip', 'install', '-e', '.[model]'])

npm_cmd = shutil.which('npm') or ('npm.cmd' if sys.platform == 'win32' else 'npm')
run([npm_cmd, 'ci', '--no-audit', '--no-fund'])
run([npm_cmd, 'run', 'build'])

if args.download_model:
    if args.ui_only:
        raise SystemExit('Omit --ui-only when requesting a model download.')
    run([str(venv_python), 'scripts/download_model.py'])

start_cmd = 'python scripts/start.py' if sys.platform == 'win32' else 'python3 scripts/start.py'
print(f'Ready. Start with: {start_cmd}')
