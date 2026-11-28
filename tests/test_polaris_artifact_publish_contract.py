"""Guard: a rebuild must not rewrite canonical artifacts when their content has not changed.

The regression pinned down here: the read-model test retargeted three artifact constants by hand
and forgot the fourth, so every run of the suite stamped a fresh ``generated_at`` into the
canonical ``control_plane/runtime/polaris_dashboard.validation_report.json`` and left the working
tree dirty after a supposedly read-only test run. Rebuild-stamp churn is invisible in a diff nobody
reads, which is precisely what makes it worth pinning.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / 'control_plane/runtime/polaris_dashboard.py'

spec = importlib.util.spec_from_file_location('polaris_dashboard_publish_contract', MODULE_PATH)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

# The output root has to live under ROOT: the dashboard renders artifact paths with
# `relative_to(ROOT)`, so a directory outside the repository would break the build itself.
SCRATCH = ROOT / 'tests' / '.tmp_polaris_artifact_publish_contract'


def digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def mtime_ns(path: Path) -> int | None:
    return path.stat().st_mtime_ns if path.exists() else None


class ArtifactPublishContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.canonical = module.artifact_paths()
        self.canonical_digests = {kind: digest(path) for kind, path in self.canonical.items()}
        self.canonical_mtimes = {kind: mtime_ns(path) for kind, path in self.canonical.items()}
        SCRATCH.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        for kind, original in self.canonical.items():
            setattr(module, module.ARTIFACT_CONSTANTS[kind], original)
        if SCRATCH.exists():
            for child in list(SCRATCH.rglob('*')):
                if child.is_file():
                    child.unlink()
            SCRATCH.rmdir()

    def test_redirect_covers_every_artifact(self) -> None:
        """A single call must move *all* artifacts; missing one is the bug this file exists for."""
        module.set_artifact_dir(SCRATCH)
        redirected = module.artifact_paths()
        self.assertEqual(set(redirected), set(module.ARTIFACT_NAMES))
        self.assertEqual(set(module.ARTIFACT_NAMES), set(module.ARTIFACT_CONSTANTS))
        for kind, path in redirected.items():
            self.assertEqual(path.parent, SCRATCH, f'{kind} escaped the redirect')
            self.assertNotEqual(path, self.canonical[kind])
            self.assertEqual(path.name, module.ARTIFACT_NAMES[kind])

    def test_build_never_touches_canonical_artifacts(self) -> None:
        """The acceptance criterion: a build aimed at scratch leaves canonical bytes and mtimes alone."""
        module.set_artifact_dir(SCRATCH)
        module.rebuild_artifacts()
        for kind, target in self.canonical.items():
            self.assertEqual(digest(target), self.canonical_digests[kind], f'canonical {kind} content changed')
            self.assertEqual(mtime_ns(target), self.canonical_mtimes[kind], f'canonical {kind} was rewritten')

    def test_rebuild_reaches_a_fixed_point(self) -> None:
        """Two consecutive rebuilds produce identical content once presence has stabilised.

        Build #1 publishes into an empty scratch directory, and the state it renders records
        whether those artifacts exist and when they were last written — so build #1 mutates its own
        inputs. The fixed point is reached on build #2; from there the content may differ only by
        the rebuild stamp, which is exactly what lets the publish step skip the rewrite.
        """
        module.set_artifact_dir(SCRATCH)
        module.rebuild_artifacts()
        module.rebuild_artifacts()
        second = {kind: module.deterministic_artifact_text(path, kind) for kind, path in module.artifact_paths().items()}
        module.rebuild_artifacts()
        third = {kind: module.deterministic_artifact_text(path, kind) for kind, path in module.artifact_paths().items()}
        self.assertTrue(all(value is not None for value in second.values()))
        self.assertEqual(second, third)

    def test_a_real_change_still_publishes(self) -> None:
        """Idempotency must not decay into a no-op that silently keeps stale artifacts."""
        module.set_artifact_dir(SCRATCH)
        module.rebuild_artifacts()
        target = module.artifact_paths()['validation_report']
        target.write_text(json.dumps({'overall_status': 'fail', 'failure_count': 99}, indent=2), encoding='utf-8')
        tampered = digest(target)
        module.rebuild_artifacts()
        self.assertNotEqual(digest(target), tampered, 'a genuinely stale artifact was not refreshed')
        self.assertEqual(json.loads(target.read_text(encoding='utf-8'))['overall_status'], 'pass')

    def test_build_stamp_alone_is_not_a_content_change(self) -> None:
        """The original symptom: a different generated_at must not count as new content."""
        module.set_artifact_dir(SCRATCH)
        module.rebuild_artifacts()
        target = module.artifact_paths()['validation_report']
        payload = json.loads(target.read_text(encoding='utf-8'))
        self.assertIn('generated_at', payload)
        payload['generated_at'] = '1999-01-01T00:00:00+08:00'
        restamped = SCRATCH / 'restamped.json'
        restamped.write_text(module.dump_json_text(payload), encoding='utf-8')
        self.assertEqual(
            module.deterministic_artifact_text(restamped, 'validation_report'),
            module.deterministic_artifact_text(target, 'validation_report'),
        )

    def test_html_timestamps_stay_inside_the_comparison(self) -> None:
        """HTML embeds data-derived mtimes, so it is compared byte-exact — never normalised."""
        module.set_artifact_dir(SCRATCH)
        module.rebuild_artifacts()
        target = module.artifact_paths()['html']
        text = target.read_text(encoding='utf-8')
        altered = SCRATCH / 'altered.html'
        altered.write_text(text.replace('2026', '2031', 1), encoding='utf-8')
        self.assertNotEqual(
            module.deterministic_artifact_text(altered, 'html'),
            module.deterministic_artifact_text(target, 'html'),
        )


if __name__ == '__main__':
    unittest.main()
