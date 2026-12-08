"""Build changed UI sources and launch the single-process local instrument."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def needs_build(root=ROOT):
    outputs = [root / 'apps/web/dist' / name for name in ('index.html', 'main.js', 'main.css')]
    if any(not path.is_file() for path in outputs):
        return True
    sources = [root / 'apps/web/index.html', root / 'scripts/build.mjs',
               root / 'package.json', root / 'package-lock.json', *(root / 'apps/web/src').rglob('*')]
    built_at = min(path.stat().st_mtime_ns for path in outputs)
    return any(path.is_file() and path.stat().st_mtime_ns > built_at for path in sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument('--cpu', action='store_true', help='Use CPU if GPU loading fails')
    args, server_args = parser.parse_known_args()
    if '--help' not in server_args and needs_build():
        node = shutil.which('node')
        if not node or not (ROOT / 'node_modules/esbuild').exists():
            cmd = 'python scripts/setup.py --ui-only' if sys.platform == 'win32' else 'python3 scripts/setup.py --ui-only'
            raise SystemExit(f'Install the UI dependencies first: {cmd}')
        print('Building the updated interface…', flush=True)
        subprocess.run([node, 'scripts/build.mjs'], cwd=ROOT, check=True)
    venv_python = ROOT / ('.venv/Scripts/python.exe' if sys.platform == 'win32' else '.venv/bin/python')
    python = venv_python if venv_python.exists() else Path(sys.executable)
    env = os.environ.copy()
    if args.cpu:
        env['NEURON_DJ_DEVICE'] = 'cpu'
    try:
        return subprocess.call([str(python),
            '-u', '-m', 'services.api', *server_args], cwd=ROOT, env=env)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
