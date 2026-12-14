"""Inspect frozen Python archives and library bytes without executing bundled code."""
from __future__ import annotations

import argparse
import json
import marshal
from pathlib import Path, PureWindowsPath
import types
import zipfile


def walk_code(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from walk_code(value)


def inspect_bundle(bundle, *, forbidden_bytes=()):
    """Return safe relative findings; never print the matching private value."""
    from PyInstaller.archive.readers import CArchiveReader

    bundle = Path(bundle).resolve()
    executable = bundle / ('EfantasDesktop.exe' if (bundle / 'EfantasDesktop.exe').is_file() else 'EfantasDesktop')
    archive = CArchiveReader(str(executable))
    hits, code_count, archive_count, binary_count = [], 0, 0, 0
    needles = tuple(value for value in forbidden_bytes if value)

    def code_check(code, container):
        nonlocal code_count
        for obj in walk_code(code):
            code_count += 1
            name = obj.co_filename
            if Path(name).is_absolute() or PureWindowsPath(name).is_absolute():
                hits.append({'rule': 'absolute_code_filename', 'file': container})
            if any(value in marshal.dumps(obj) for value in needles):
                hits.append({'rule': 'private_value_in_code', 'file': container})

    for name, entry in archive.toc.items():
        typecode = entry[-1]
        if typecode in ('s', 'm', 'M'):
            code_check(marshal.loads(archive.extract(name)), 'executable:' + name)
        elif typecode == 'z':
            embedded = archive.open_embedded_archive(name)
            archive_count += 1
            for module in embedded.toc:
                value = embedded.extract(module)
                if isinstance(value, types.CodeType):
                    code_check(value, 'python:' + module)
    for path in sorted(bundle.rglob('*')):
        relative = path.relative_to(bundle).as_posix()
        if path.is_symlink() and not path.resolve().is_relative_to(bundle):
            hits.append({'rule': 'external_symlink', 'file': relative})
            continue
        if not path.is_file() or path.is_symlink():
            continue
        if path.suffix.lower() == '.zip':
            archive_count += 1
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    if name.endswith('.pyc'):
                        code_check(marshal.loads(z.read(name)[16:]), relative + ':' + name)
        binary_count += 1
        with path.open('rb') as stream:
            tail = b''
            keep = max((len(value) for value in needles), default=1)
            while chunk := stream.read(1024 * 1024):
                data = tail + chunk
                if any(value in data for value in needles):
                    hits.append({'rule': 'private_value_in_file', 'file': relative})
                    break
                tail = data[-keep:]
    unique = [dict(pair) for pair in sorted({tuple(sorted(hit.items())) for hit in hits})]
    return {'schema': 1, 'passed': not unique, 'code_objects': code_count,
            'python_archives': archive_count, 'files': binary_count, 'findings': unique}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    home = str(Path.home()).encode()
    report = inspect_bundle(args.bundle, forbidden_bytes=(home,))
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'code_objects': report['code_objects'],
                      'findings': len(report['findings'])}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
