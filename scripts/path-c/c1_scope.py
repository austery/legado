"""Choose C1 evidence from a complete Git diff and enforce its final result."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from typing import Callable, Mapping, Optional, Sequence
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

from fork_patches import ForkPatchError, check_fork_patches, git, tree_entries

ROOT = Path(__file__).resolve().parents[2]
# KMP upstream integrated in PR #100 (fa1f75a00219).
INTEGRATED_UPSTREAM = '8c3e9417dfefd9a582bcec661eaf4d1ae4b19044'
DOCUMENTS = frozenset({
    'README.md', 'English.md', 'AGENTS.md', 'docs/VALIDATION.md', 'docs/MAINTENANCE.md',
    'engine-ios/README.md', 'native-ios-app/README.md', 'scripts/path-c/README.md',
})
# A merge whose tree is its tested PR head needs no second full regression. Both
# check runs must come from GitHub Actions: the required aggregate, and the heavy
# job that a docs-only or merged run skips, so only a full regression qualifies.
ACTIONS_APP_ID = 15368
TESTED_CHECKS = ('C1 engine regression', 'C1 builds and regular regressions')
# Maps each check name to (check-run id, conclusion), both from one check suite.
CheckLookup = Callable[[str], Mapping[str, tuple[int, str]]]
LINK = re.compile(r'!?\[[^\]\n]*\]\(([^\s)]+)(?:\s+"[^"]*")?\)')


def document(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return (not any(part in ('.', '..') for part in parts)
            and (path in DOCUMENTS or
                 (path.startswith('docs/architecture/') and path.endswith('.md')) or
                 # Agent guidance and the fork patch ledger.
                 (path.startswith('docs/agents/') and path.endswith('.md')) or
                 # Markdown issue templates are read only by GitHub's issue form UI.
                 (parts[:-1] == ('.github', 'ISSUE_TEMPLATE') and path.endswith('.md'))))


def changed_paths(root: Path, base: str, head: str, pull_request: bool) -> list[str]:
    for revision in (base, head):
        if not re.fullmatch(r'[0-9a-f]{40}', revision) or revision == '0' * 40:
            raise ValueError('Missing or invalid comparison revision')
        git(root, 'cat-file', '-e', revision + '^{commit}')
    if git(root, 'rev-parse', 'HEAD').decode().strip() != head:
        raise ValueError('Checkout does not match selected head')
    start = git(root, 'merge-base', base, head).decode().strip() if pull_request else base
    # Disable rename detection: both old and new paths participate, without API limits.
    paths = git(root, 'diff', '--name-only', '--no-renames', '-z', start, head).decode().split('\0')
    return [path for path in paths if path]


def docs_only(root: Path, paths: Sequence[str], base: str, head: str) -> bool:
    if not paths or not all(document(path) for path in paths):
        return False
    for revision in (base, head):
        for path in paths:
            record = git(root, 'ls-tree', revision, '--', path).decode()
            if record and not record.startswith('100644 blob '):
                return False
    return True


def newest_suite(runs: Sequence[Mapping[str, object]]) -> dict[str, tuple[int, str]]:
    """Tested check runs of the newest GitHub Actions check suite that has any of them.

    Both checks must come from one workflow run; a newer run of the same name wins. An
    incomplete newest suite (still running, or partly reported) yields no evidence.
    """
    suites: dict[int, dict[str, tuple[int, str]]] = {}
    for run in runs:
        app, suite = run['app'], run['check_suite']
        if not isinstance(app, dict) or not isinstance(suite, dict) or app['id'] != ACTIONS_APP_ID:
            continue
        name, run_id = str(run['name']), int(str(run['id']))
        checks = suites.setdefault(int(str(suite['id'])), {})
        if run_id > checks.get(name, (-1, ''))[0]:
            checks[name] = (run_id, str(run['conclusion']))
    tested = [suite for suite in suites if any(name in suites[suite] for name in TESTED_CHECKS)]
    if not tested:
        return {}
    newest = suites[max(tested)]
    return newest if all(name in newest for name in TESTED_CHECKS) else {}


def github_checks(sha: str) -> Mapping[str, tuple[int, str]]:
    """Tested checks of one commit from GitHub Actions, or an empty map."""
    repository, token = os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_TOKEN']
    api = os.environ.get('GITHUB_API_URL', 'https://api.github.com')
    request = Request(f'{api}/repos/{quote(repository)}/commits/{sha}/check-runs?filter=all&per_page=100',
                      headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                               'X-GitHub-Api-Version': '2022-11-28'})
    with urlopen(request, timeout=30) as response:
        payload = json.load(response)
    runs = payload['check_runs']
    # A truncated page could hide a newer failed run; never decide on partial evidence.
    if not isinstance(runs, list) or int(payload['total_count']) != len(runs):
        raise ValueError('Incomplete check-run listing')
    return newest_suite(runs)


def tested_merge(root: Path, head: str, lookup: CheckLookup) -> Optional[str]:
    """Return the evidence line when head is a merge with the exact tree of a fully tested PR head."""
    parents = git(root, 'rev-list', '--parents', '-n', '1', head).decode().split()
    if len(parents) != 3:
        return None
    tested = parents[2]
    tree = git(root, 'rev-parse', head + '^{tree}').decode().strip()
    if tree != git(root, 'rev-parse', tested + '^{tree}').decode().strip():
        return None
    checks = lookup(tested)
    if any(checks.get(name, (0, ''))[1] != 'success' for name in TESTED_CHECKS):
        return None
    return f'Merge {head} has tree {tree}, identical to PR head {tested}, where ' + \
        ' and '.join(f'"{name}" (check run {checks[name][0]})' for name in TESTED_CHECKS) + ' succeeded'


def headings(content: str) -> set[str]:
    result: set[str] = set()
    counts: dict[str, int] = {}
    for title in re.findall(r'^#{1,6}\s+(.+?)\s*#*$', content, re.MULTILINE):
        slug = re.sub(r'[^\w\- ]', '', title.lower()).replace(' ', '-')
        count = counts.get(slug, 0)
        counts[slug] = count + 1
        result.add(slug if count == 0 else f'{slug}-{count}')
    return result


def links(content: str) -> set[str]:
    # Exclude fenced examples; only inline Markdown links are checked.
    visible: list[str] = []
    fence: Optional[str] = None
    for line in content.splitlines():
        marker = re.match(r'^\s{0,3}(`{3,}|~{3,})', line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None:
            visible.append(line)
    if fence is not None:
        raise ValueError('Unclosed Markdown fence')
    return set(LINK.findall('\n'.join(visible)))


def check_link(root: Path, source: Path, target: str) -> None:
    parsed = urlsplit(target)
    if parsed.scheme or parsed.netloc or target.startswith('/'):
        return  # Remote and machine-local paths are outside repository static checks.
    filename = unquote(parsed.path)
    destination = (source.parent / filename).resolve() if filename else source.resolve()
    if not destination.is_relative_to(root.resolve()):
        raise ValueError(f'{source.relative_to(root)}: link leaves repository: {target}')
    if not destination.exists():
        raise ValueError(f'{source.relative_to(root)}: missing link: {target}')
    if parsed.fragment and destination.suffix.lower() == '.md':
        content = destination.read_text()
        anchors = headings(content)
        anchors.update(re.findall(r'(?:id|name)=[\"\x27]([^\"\x27]+)', content))
        if unquote(parsed.fragment) not in anchors:
            raise ValueError(f'{source.relative_to(root)}: missing heading: {target}')


def check_documents(root: Path, paths: Sequence[str], base: str) -> None:
    affected = set(paths)
    for path in paths:
        if not document(path) or not (root / path).is_file():
            continue
        content = (root / path).read_text()
        try:
            previous = git(root, 'show', f'{base}:{path}').decode()
        except subprocess.CalledProcessError:
            previous = ''
        try:
            old_links = links(previous)
        except ValueError:
            old_links = set()
        for target in links(content) - old_links:
            check_link(root, root / path, target)
    # Detect inbound links broken by a deleted/renamed document or removed heading.
    tracked = git(root, 'ls-files', '-z').decode().split('\0')
    for path in tracked:
        if not document(path) or not (root / path).is_file():
            continue
        try:
            targets = links((root / path).read_text())
        except ValueError:
            if path in affected:
                raise
            continue  # Existing unrelated fence defects do not block this diff.
        for target in targets:
            parsed = urlsplit(target)
            if parsed.scheme or parsed.netloc or target.startswith('/'):
                continue
            source = root / path
            destination = ((source.parent / unquote(parsed.path)).resolve()
                           if parsed.path else source.resolve())
            if destination.is_relative_to(root.resolve()) and destination.relative_to(root.resolve()).as_posix() in affected:
                check_link(root, root / path, target)


MIRROR = 'refs/remotes/origin/master'


def is_ancestor(root: Path, commit: str, descendant: str) -> bool:
    try:
        git(root, '--no-replace-objects', 'merge-base', '--is-ancestor', commit, descendant)
    except subprocess.CalledProcessError:
        return False
    return True


def check_whitespace(root: Path, paths: Sequence[str], base: str, head: str) -> None:
    diff = ('diff', '--check', base, head)
    pin = INTEGRATED_UPSTREAM
    try:
        if (not re.fullmatch(r'[0-9a-f]{40}', pin)
                or git(root, '--no-replace-objects', 'rev-parse', '--verify', pin + '^{commit}').strip()
                != pin.encode()):
            raise ValueError('Invalid integrated upstream commit')
        if not is_ancestor(root, pin, base):
            # An integration PR brings the pin in itself. Trust it only when the upstream
            # mirror, which a PR cannot move, already contains it.
            if not (is_ancestor(root, pin, MIRROR) and is_ancestor(root, pin, head)):
                raise ValueError('Integrated upstream commit is not verified')
        upstream, current = tree_entries(root, pin), tree_entries(root, head)
    except (ValueError, subprocess.CalledProcessError):
        git(root, *diff)
        return

    remaining = []
    for path in paths:
        name = path.encode()
        entry = current.get(name)
        if entry is None:  # Deleted paths, including rename sources.
            continue
        if entry.split(b' ', 2)[1] == b'blob' and entry == upstream.get(name):
            continue
        remaining.append(name)
    if remaining:
        # git diff has no --pathspec-from-file. xargs preserves NUL-delimited names
        # and splits large path lists into command lines that fit the OS limit.
        subprocess.check_output(
            ['xargs', '-0', 'git', '--no-replace-objects', '--literal-pathspecs', *diff, '--'],
            input=b'\0'.join(remaining) + b'\0', cwd=root, stderr=subprocess.PIPE,
        )


def accepted(mode: str, scope: str, engine: str, process: str, trusted: str, execution: str) -> bool:
    if scope != 'success' or trusted != 'true':
        return False
    if mode in ('docs', 'merged'):
        return engine == process == 'skipped'
    if mode != 'regression' or engine != 'success':
        return False
    # Local execution runs the process suites inside the engine job; cloud keeps a separate local job.
    return process == {'local': 'skipped', 'cloud': 'success'}.get(execution)


def plan(root: Path, event: Mapping[str, object], event_name: str,
         on_classified: Optional[Callable[[str], None]] = None,
         lookup: CheckLookup = github_checks) -> tuple[str, list[str], str]:
    def unclassified(reason: str) -> tuple[str, list[str], str]:
        check_fork_patches(root, INTEGRATED_UPSTREAM)
        return 'regression', [], reason

    if event_name == 'workflow_dispatch':
        return unclassified('Manual validation always runs full regression')
    try:
        if event_name == 'pull_request':
            request = event['pull_request']
            if not isinstance(request, dict):
                raise ValueError('Invalid pull request')
            base_data, head_data = request['base'], request['head']
            if not isinstance(base_data, dict) or not isinstance(head_data, dict):
                raise ValueError('Invalid pull request revisions')
            base, head = str(base_data['sha']), str(head_data['sha'])
        elif event_name == 'push':
            base, head = str(event['before']), str(event['after'])
        else:
            raise ValueError('Unknown event')
        if event_name == 'pull_request' and re.fullmatch(r'[0-9a-f]{40}', base) and re.fullmatch(r'[0-9a-f]{40}', head):
            base = git(root, 'merge-base', base, head).decode().strip()
        paths = changed_paths(root, base, head, False)
        mode = 'docs' if docs_only(root, paths, base, head) else 'regression'
    except (KeyError, subprocess.CalledProcessError) as error:
        return unclassified(f'Comparison unavailable; full regression required ({type(error).__name__})')
    except ValueError as error:
        if str(error).startswith(('Missing or invalid', 'Checkout does not', 'Unknown event', 'Invalid pull request')):
            return unclassified(f'{error}; full regression required')
        raise
    reason = 'Complete pinned diff classified and documentation checked'
    if mode == 'regression' and event_name == 'push':
        try:
            evidence = tested_merge(root, head, lookup)
        except Exception as error:  # Any lookup failure keeps full regression.
            evidence = None
            reason += f'; tested-merge lookup unavailable ({type(error).__name__}), full regression required'
        if evidence:
            mode, reason = 'merged', f'{evidence}; documentation checked'
    if on_classified is not None:
        on_classified(mode)
    check_documents(root, paths, base)
    check_whitespace(root, paths, base, head)
    check_fork_patches(root, INTEGRATED_UPSTREAM, head)
    return mode, paths, reason


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('plan', 'gate'))
    args = parser.parse_args()
    if args.command == 'gate':
        passed = accepted(os.environ.get('MODE', ''), os.environ.get('SCOPE_RESULT', ''),
                          os.environ.get('ENGINE_RESULT', ''), os.environ.get('PROCESS_RESULT', ''),
                          os.environ.get('TRUSTED', ''), os.environ.get('EXECUTION', ''))
        if not passed:
            raise SystemExit('C1 failed: invalid scope/static checks or required job results')
        print({'docs': 'Documentation static checks passed; runtime regression not applicable.',
               'merged': 'Merge tree is a fully tested PR head; runtime regression not repeated.'}
              .get(os.environ['MODE'], 'All C1 regression suites passed.'))
        return
    mode = 'regression'

    def classified(selected: str) -> None:
        nonlocal mode
        mode = selected

    try:
        payload = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
        if not isinstance(payload, dict):
            raise ValueError('Event must be an object')
        mode, paths, reason = plan(ROOT, payload, os.environ['GITHUB_EVENT_NAME'], classified)
        report = f'C1 mode: {mode}\n\n{reason}\n\nChanged files: {len(paths)}\n'
        print(report)
        summary = os.environ.get('GITHUB_STEP_SUMMARY')
        if summary:
            with Path(summary).open('a') as stream:
                stream.write(report)
    except ForkPatchError as error:
        raise SystemExit(str(error)) from None
    finally:
        output = os.environ.get('GITHUB_OUTPUT')
        if output:
            with Path(output).open('a') as stream:
                stream.write(f'mode={mode}\nrun_regression={str(mode not in ("docs", "merged")).lower()}\n')


if __name__ == '__main__':
    main()
