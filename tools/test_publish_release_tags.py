"""Test the actual publishing shell helpers without contacting GitHub.

Run with python -m unittest discover -s tools -p test_publish_release_tags.py
Requires bash and jq.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

WORKFLOW = (
    Path(__file__).resolve().parents[1] / ".github/workflows/publish_release.yaml"
)
SHA = "a" * 40


@unittest.skipUnless(
    shutil.which("bash") and shutil.which("jq"), "bash and jq required"
)
class PublishTags(unittest.TestCase):
    """Check tag creation and validation against a simulated GitHub CLI."""

    # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
    def run_case(self, scenario, mode="draft"):
        source = WORKFLOW.read_text(encoding="utf-8")
        start = source.rindex("          resolve_tag_commit() {")
        end = source.index('          count="$(find staging/assets', start)
        helpers = source[start:end]
        mock = r"""
gh() {
  if [[ "$*" == *"git/tags/"* ]]; then
    printf '{"object":{"type":"commit","sha":"%s"}}' "$BUILD_SHA"
  elif [[ "$*" == *"POST"* ]]; then
    touch "$RUNNER_TEMP/posted"
    case "$SCENARIO" in
      race|invalid) echo "HTTP 422" >&2; return 1 ;;
      retry) echo "HTTP 503" >&2; return 1 ;;
    esac
  elif [[ "$SCENARIO" == wrong ]]; then
    printf '{"object":{"type":"commit","sha":"%040d"}}' 0
  elif [[ "$SCENARIO" == annotated ]]; then
    printf '{"object":{"type":"tag","sha":"%040d"}}' 1
  elif [[ "$SCENARIO" == existing || "$SCENARIO" == recovered ]] ||
       [[ -f "$RUNNER_TEMP/posted" && "$SCENARIO" != invalid ]]; then
    printf '{"object":{"type":"commit","sha":"%s"}}' "$BUILD_SHA"
  else
    echo "HTTP 404" >&2; return 1
  fi
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(
                os.environ,
                RUNNER_TEMP=tmp,
                BUILD_SHA=SHA,
                RELEASE_TAG="test",
                GITHUB_REPOSITORY="test/test",
                SCENARIO=scenario,
                MODE=mode,
            )
            result = subprocess.run(
                ["bash", "-c", "set -euo pipefail\n" + mock + helpers + "\nensure_tag"],
                env=env,
                capture_output=True,
                text=True,
            )
            return result.returncode, Path(tmp, "posted").exists()

    def test_existing(self):
        self.assertEqual(self.run_case("existing"), (0, False))

    def test_annotated(self):
        self.assertEqual(self.run_case("annotated"), (0, False))

    def test_missing(self):
        self.assertEqual(self.run_case("missing"), (0, True))

    def test_wrong_commit(self):
        self.assertEqual(self.run_case("wrong"), (1, False))

    def test_concurrent_creation(self):
        self.assertEqual(self.run_case("race"), (0, True))

    def test_unrelated_422(self):
        self.assertEqual(self.run_case("invalid"), (1, True))

    def test_retry(self):
        self.assertEqual(self.run_case("retry"), (1, True))
        self.assertEqual(self.run_case("recovered"), (0, False))

    def test_published_missing_tag(self):
        self.assertEqual(self.run_case("missing", "published"), (1, False))


if __name__ == "__main__":
    unittest.main()
