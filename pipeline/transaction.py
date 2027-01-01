"""Run one scheduled update with rollback, retaining independent captures."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from pipeline.vintages import retail_vintages


def files(base):
    result = {}
    for directory, dirs, names in os.walk(base, followlinks=False):
        parent = Path(directory)
        for name in dirs + names:
            if (parent / name).is_symlink():
                raise ValueError(f'unexpected symlink: {parent / name}')
        if parent == base / 'archive' and 'captures' in dirs:
            dirs.remove('captures')
        for name in names:
            path = parent / name
            result[path.relative_to(base)] = path
    return result


def update(root, scratch, operation, *, retail=False):
    data = root / 'data'
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        before = files(data)
        backup = Path(tmp) / 'data'
        for rel, path in before.items():
            dest = backup / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
        try:
            status = operation()
            if not status and retail:
                # Use parsed releases, so a duplicate fetch does not request
                # a deployment. A conflicting copy requires manual review.
                if retail_vintages(root) != retail_vintages(backup.parent):
                    (scratch / 'retail-appendix-nbs_retail').touch()
        except Exception as exc:
            print(f'Source failed: {exc}', file=sys.stderr)
            status = 1
        if status:
            after = files(data)
            for rel in after.keys() - before.keys():
                after[rel].unlink()
            for rel in before:
                dest = data / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup / rel, dest)
        return status if status >= 0 else 1


def main():
    scratch = Path(os.environ['RUNNER_TEMP'])
    try:
        module, *args = sys.argv[1:]
        if module not in ('runner', 'supplement'):
            raise ValueError('Unexpected source entry point')
        command = [sys.executable, '-m', 'pipeline.' + module, *args]
        return update(Path.cwd(), scratch, lambda: subprocess.run(command).returncode,
                      retail=module == 'runner' and args[:2] == ['--source', 'nbs_retail'])
    except Exception:
        (scratch / 'rollback-failed').touch()
        raise


if __name__ == '__main__':
    raise SystemExit(main())
