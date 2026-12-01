"""Check the fork patch ledger against the pinned upstream and candidate Git trees."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from typing import NamedTuple, Optional

ROOT = Path(__file__).resolve().parents[2]
LEDGER = b'docs/agents/fork-patches.md'
TABLE_HEADER = ('ID', 'Upstream path', 'Class', 'Reason / protected behavior',
                'Exit condition', 'Regression test', 'Marker')
CLASSES = frozenset({'K1', 'K2', 'W', 'T', 'Kept-R1'})
PATCH_ID = re.compile(r'(?:B[0-9]{2}|FP-[0-9]{3,})')
SEAM = re.compile(r'- ([a-z0-9-]+) `([^`]+)`')
MARKER = re.compile(rb'FORK-PATCH\(([^()\r\n]*)\)')


class ForkPatchError(ValueError):
    """The committed ledger and upstream differences do not agree."""


class Patch(NamedTuple):
    patch_id: str
    marker: str


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(['git', *args], cwd=root, stderr=subprocess.PIPE)


def tree_entries(root: Path, revision: str) -> dict[bytes, bytes]:
    records = git(root, '--no-replace-objects', 'ls-tree', '-rz', '--full-tree', revision)
    entries = {}
    for record in records.split(b'\0'):
        if record:
            entry, path = record.split(b'\t', 1)
            entries[path] = entry  # Mode, object type and object ID.
    return entries


def patch_trees(root: Path, pin: str, head: str) -> tuple[set[bytes], dict[bytes, bytes], dict[bytes, bytes]]:
    message = f'Cannot resolve integrated upstream commit {pin!r}'
    if not re.fullmatch(r'[0-9a-f]{40}', pin):
        raise ForkPatchError(message)
    try:
        if git(root, '--no-replace-objects', 'rev-parse', '--verify', pin + '^{commit}').strip() != pin.encode():
            raise ForkPatchError(message)
        upstream = tree_entries(root, pin)
    except subprocess.CalledProcessError as error:
        raise ForkPatchError(message) from error
    try:
        current = tree_entries(root, head)
    except subprocess.CalledProcessError as error:
        raise ForkPatchError(f'Cannot read candidate tree {head!r}') from error
    patches = {path for path, entry in upstream.items() if current.get(path) != entry}
    return patches, upstream, current


def regular_blob(root: Path, entry: bytes) -> Optional[bytes]:
    mode, kind, oid = entry.split(b' ') if entry else (b'', b'', b'')
    if not mode.startswith(b'100') or kind != b'blob':
        return None
    try:
        return git(root, '--no-replace-objects', 'cat-file', 'blob', oid.decode('ascii'))
    except subprocess.CalledProcessError as error:
        raise ForkPatchError(f'Cannot read candidate blob {oid.decode("ascii")}') from error


def table_path(cell: str) -> Optional[str]:
    match = re.fullmatch(r'`([^`]+)`', cell)
    if not match:
        return None
    name = match[1]
    if name.startswith('"'):
        try:
            name = json.loads(name)
        except ValueError:
            return None
    return name if isinstance(name, str) and name and '\0' not in name else None


def read_ledger(content: str) -> tuple[dict[bytes, Patch], dict[bytes, str], list[str]]:
    patches: dict[bytes, Patch] = {}
    seams: dict[bytes, str] = {}
    errors = []
    sections = set()
    section = ''
    table_lines = 0
    table_closed = False
    for number, raw_line in enumerate(content.split('\n'), 1):
        line = raw_line.strip()
        if line.startswith('## '):
            section = line[3:]
            if section in ('Patches', 'Fork-only seams'):
                if section in sections:
                    errors.append(f'Ledger line {number}: duplicate {section!r} section')
                sections.add(section)
            continue
        if not line:
            if section == 'Patches' and table_lines:
                table_closed = True
            continue
        if section == 'Fork-only seams':
            match = SEAM.fullmatch(line)
            if not match:
                errors.append(f'Ledger line {number}: expected a seam ID and a code-span path')
                continue
            patch_id, name = match.groups()
            path = os.fsencode(name)
            if path in seams:
                errors.append(f'Ledger line {number}: duplicate seam path {name!r}')
                continue
            seams[path] = patch_id
        elif section == 'Patches':
            if table_closed:
                errors.append(f'Ledger line {number}: patch table must be contiguous')
                table_closed = False
            table_lines += 1
            cells = tuple(cell.strip() for cell in line[1:-1].split('|'))
            valid = line.startswith('|') and line.endswith('|') and len(cells) == len(TABLE_HEADER)
            if table_lines == 1:
                if not valid or cells != TABLE_HEADER:
                    errors.append(f'Ledger line {number}: invalid patch table header')
                continue
            if table_lines == 2:
                if not valid or not all(re.fullmatch(r'-{3,}', cell) for cell in cells):
                    errors.append(f'Ledger line {number}: invalid patch table separator')
                continue
            if not valid or not all(cells):
                errors.append(f'Ledger line {number}: expected seven nonempty patch cells')
                continue
            patch_id, path_cell, patch_class, _, _, _, marker = cells
            name = table_path(path_cell)
            if (not PATCH_ID.fullmatch(patch_id) or name is None or patch_class not in CLASSES
                    or marker not in ('inline', 'sidecar')):
                errors.append(f'Ledger line {number}: invalid ID, upstream path, class or marker')
                continue
            try:
                path = os.fsencode(name)
            except UnicodeEncodeError:
                errors.append(f'Ledger line {number}: upstream path cannot be encoded: {name!r}')
                continue
            if path in patches:
                duplicate = '(ID, path)' if patches[path].patch_id == patch_id else 'upstream path'
                errors.append(f'Ledger line {number}: duplicate {duplicate}: {patch_id} {name!r}')
                continue
            patches[path] = Patch(patch_id, marker)
    if table_lines < 2:
        errors.append('Ledger must contain a Patches section with a complete table header')
    return patches, seams, errors


def check_fork_patches(root: Path, pin: str, head: str = 'HEAD') -> int:
    patches, upstream, current = patch_trees(root, pin, head)
    content = regular_blob(root, current.get(LEDGER, b''))
    if content is None:
        raise ForkPatchError(f'Missing committed ledger {os.fsdecode(LEDGER)}')
    try:
        rows, seams, errors = read_ledger(content.decode('utf-8'))
    except UnicodeDecodeError as error:
        raise ForkPatchError('The committed ledger must use UTF-8') from error

    for path in sorted(patches - rows.keys()):
        errors.append(f'Unregistered upstream patch: {os.fsdecode(path)!r}')
    for path in sorted(rows.keys() - patches):
        errors.append(f'Stale ledger entry: {rows[path].patch_id} {os.fsdecode(path)!r}')
    for path in sorted(seams):
        if path in upstream or path not in current:
            errors.append(f'Stale fork-only seam: {seams[path]} {os.fsdecode(path)!r}')

    for path in sorted(patches | seams.keys()):
        name = os.fsdecode(path)
        row = rows.get(path)
        seam = seams.get(path)
        expected = row.patch_id if row else seam
        data = regular_blob(root, current.get(path, b''))
        markers = set(MARKER.findall(data)) if data is not None and b'\0' not in data else set()
        if expected and (seam or (row and row.marker == 'inline')) and expected.encode() not in markers:
            errors.append(f'Missing FORK-PATCH({expected}) marker: {name!r}')
        for marker in sorted(markers):
            if expected is None or marker != expected.encode():
                errors.append(f'Unregistered FORK-PATCH({os.fsdecode(marker)}) marker: {name!r}')

    if errors:
        raise ForkPatchError('Fork patch ledger check failed:\n' + '\n'.join(f'- {error}' for error in errors))
    return len(patches)


def main() -> None:
    from c1_scope import INTEGRATED_UPSTREAM

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='List patched upstream paths in HEAD')
    args = parser.parse_args()
    try:
        if args.list:
            patches, _, _ = patch_trees(ROOT, INTEGRATED_UPSTREAM, 'HEAD')
            for path in sorted(patches):
                name = os.fsdecode(path)
                print(name if name.isprintable() else repr(name))
        else:
            count = check_fork_patches(ROOT, INTEGRATED_UPSTREAM)
            print(f'Fork patch ledger passed: {count} upstream paths')
    except ForkPatchError as error:
        raise SystemExit(str(error)) from None


if __name__ == '__main__':
    main()
