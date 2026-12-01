"""Behavioral coverage for the committed fork patch ledger."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from fork_patches import ForkPatchError, check_fork_patches

LEDGER = 'docs/agents/fork-patches.md'
EMPTY_LEDGER = (
    '# Fork patches\n\n## Patches\n\n'
    '| ID | Upstream path | Class | Reason / protected behavior | Exit condition | Regression test | Marker |\n'
    '| --- | --- | --- | --- | --- | --- | --- |\n'
)


def row(path: str, patch_id: str = 'B01', marker: str = 'inline') -> str:
    return f'| {patch_id} | `{path}` | K1 | Protect native behavior. | Use upstream equivalent. | none | {marker} |\n'


class ForkPatchTest(unittest.TestCase):
    path = 'src/engine.kt'

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'fork-patch-fixture@example.invalid')
        self.git('config', 'user.name', 'Fork Patch Fixture')
        self.write(self.path, 'val upstream = 1\n')
        self.write('src/name with spaces.kt', 'val original = 1\n')
        self.write('src/data.json', '{"upstream": true}\n')
        self.upstream = self.commit()

    def git(self, *args: str) -> str:
        return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

    def write(self, path: str, content: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')

    def commit(self) -> str:
        self.git('add', '-A')
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def register(self, *rows: str) -> str:
        self.write(LEDGER, EMPTY_LEDGER + ''.join(rows))
        return self.commit()

    def check(self) -> int:
        return check_fork_patches(self.root, self.upstream)

    def test_unregistered_upstream_patch_fails(self) -> None:
        self.write(self.path, 'val fork = 2\n')
        self.register()
        with self.assertRaisesRegex(ForkPatchError, 'Unregistered upstream patch: .*src/engine.kt'):
            self.check()

    def test_stale_entry_fails_for_upstream_match_or_fork_only_path(self) -> None:
        self.write('src/fork.kt', '// FORK-PATCH(B02): Fork-only implementation.\n')
        self.register(row(self.path), row('src/fork.kt', 'B02'))
        with self.assertRaises(ForkPatchError) as error:
            self.check()
        self.assertIn("Stale ledger entry: B01 'src/engine.kt'", str(error.exception))
        self.assertIn("Stale ledger entry: B02 'src/fork.kt'", str(error.exception))

    def test_missing_inline_marker_fails(self) -> None:
        self.write(self.path, 'val fork = 2\n')
        head = self.register(row(self.path))
        self.write(self.path, '// FORK-PATCH(B01): Only present in the working tree.\n')
        with self.assertRaisesRegex(ForkPatchError, r'Missing FORK-PATCH\(B01\).*src/engine.kt'):
            check_fork_patches(self.root, self.upstream, head)

    def test_unregistered_source_marker_fails(self) -> None:
        self.write(self.path, '// FORK-PATCH(B01): Known.\n// FORK-PATCH(FP-999): Unknown.\n')
        self.register(row(self.path))
        with self.assertRaisesRegex(ForkPatchError, r'Unregistered FORK-PATCH\(FP-999\).*src/engine.kt'):
            self.check()

    def test_marker_registered_for_another_path_fails(self) -> None:
        other = 'src/name with spaces.kt'
        self.write(self.path, '// FORK-PATCH(B01): Known.\n// FORK-PATCH(B02): Wrong path.\n')
        self.write(other, '// FORK-PATCH(B02): Known.\n')
        self.register(row(self.path), row(other, 'B02'))
        with self.assertRaisesRegex(ForkPatchError, r'Unregistered FORK-PATCH\(B02\).*src/engine.kt'):
            self.check()

    def test_malformed_table_fails(self) -> None:
        valid_row = row(self.path)
        self.write(self.path, '// FORK-PATCH(B01): Known.\n')
        cases = (
            (EMPTY_LEDGER.replace('Exit condition', 'Exit'), valid_row, 'invalid patch table header'),
            (EMPTY_LEDGER.replace('| ---', '| invalid', 1), valid_row, 'invalid patch table separator'),
            (EMPTY_LEDGER, '\n' + valid_row, 'patch table must be contiguous'),
            (EMPTY_LEDGER, valid_row.replace(' | inline', ''), 'expected seven nonempty patch cells'),
            (EMPTY_LEDGER, valid_row.replace('inline', 'unmarked'), 'invalid ID, upstream path, class or marker'),
            (EMPTY_LEDGER, valid_row.replace('K1', 'R0'), 'invalid ID, upstream path, class or marker'),
        )
        for header, entry, message in cases:
            with self.subTest(message=message):
                self.write(LEDGER, header + entry)
                self.commit()
                with self.assertRaisesRegex(ForkPatchError, message):
                    self.check()

    def test_duplicate_key_and_duplicate_path_with_other_id_fail(self) -> None:
        self.write(self.path, '// FORK-PATCH(B01): Known.\n')
        self.register(row(self.path), row(self.path), row(self.path, 'B02'))
        with self.assertRaises(ForkPatchError) as error:
            self.check()
        self.assertIn('duplicate (ID, path)', str(error.exception))
        self.assertIn('duplicate upstream path', str(error.exception))

    def test_invalid_or_missing_baseline_commit_fails(self) -> None:
        self.register()
        blob = self.git('rev-parse', f'{self.upstream}:{self.path}')
        for pin in ('', 'HEAD', self.upstream[:8], 'f' * 40, blob):
            with self.subTest(pin=pin), self.assertRaisesRegex(ForkPatchError, 'Cannot resolve integrated upstream'):
                check_fork_patches(self.root, pin)

    def test_rename_requires_old_path_only(self) -> None:
        self.git('mv', self.path, 'src/renamed.kt')
        self.register()
        with self.assertRaisesRegex(ForkPatchError, 'Unregistered upstream patch: .*src/engine.kt'):
            self.check()
        self.register(row(self.path, marker='sidecar'))
        self.assertEqual(self.check(), 1)

    def test_mode_only_change_is_a_patch(self) -> None:
        (self.root / self.path).chmod(0o755)
        self.register()
        with self.assertRaisesRegex(ForkPatchError, 'Unregistered upstream patch: .*src/engine.kt'):
            self.check()
        self.register(row(self.path, marker='sidecar'))
        self.assertEqual(self.check(), 1)

    def test_tab_newline_and_table_delimiter_in_upstream_path(self) -> None:
        path = 'src/name\twith\npipe|.kt'
        self.write(path, 'val upstream = 1\n')
        self.upstream = self.commit()
        self.write(path, '// FORK-PATCH(B01): Known.\n')
        self.register(row(r'"src/name\twith\npipe\u007c.kt"'))
        self.assertEqual(self.check(), 1)

    def test_all_paths_registered_with_spaces_shared_id_sidecar_and_seam(self) -> None:
        spaced_path = 'src/name with spaces.kt'
        self.write(self.path, '// FORK-PATCH(B01): Known.\n')
        self.write(spaced_path, '// FORK-PATCH(B01): Same behavior.\n')
        self.write('src/data.json', '{"upstream": false}\n')
        self.write('src/seam.kt', '// FORK-PATCH(local-txt): Host-specific TXT handling.\n')
        self.write('docs/example.md', '`FORK-PATCH(example)`\n')
        self.register(row(self.path), row(spaced_path), row('src/data.json', 'FP-001', 'sidecar'),
                      '\n## Fork-only seams\n\n- local-txt `src/seam.kt`\n')
        self.assertEqual(self.check(), 3)
        self.write('src/seam.kt', '// FORK-PATCH(local-txt): Known.\n// FORK-PATCH(extra): Unknown.\n')
        self.commit()
        with self.assertRaisesRegex(ForkPatchError, r'Unregistered FORK-PATCH\(extra\).*src/seam.kt'):
            self.check()


if __name__ == '__main__':
    unittest.main()
