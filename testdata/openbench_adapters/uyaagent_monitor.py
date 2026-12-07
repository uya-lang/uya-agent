"""OpenBench adapter: uya-agent in monitor (supervisor) mode.

This arm is byte-for-byte the `uyaagent` arm except for one extra argv item:
`--monitor`. Everything else (binary, env, model, effort, isolation, usage
accounting, timeout behavior) is inherited by delegating to `uyaagent.run`,
so the two arms stay comparable and cannot drift.

What `--monitor` changes behaviorally (the point of the comparison):

* The monitor itself cannot write code -- it may only delegate. All edits
  must come from a worker spawned by the monitor.
* The worker it spawns is in the default build mode and *can* write code.
* Under headless flags (`--no-tui --quiet`), whether a background worker can
  complete its full lifecycle (spawn -> task -> finish/teardown) is exactly
  what this arm is meant to measure. This adapter deliberately does NOT
  work around or special-case that lifecycle -- any headless limitation is
  an observed result, not something hidden by the harness.
"""

import os
import sys

# The runner loads adapters with `spec_from_file_location`, which does NOT put
# this directory on sys.path. Add it so the sibling import works both here and
# under a plain `import uyaagent_monitor` from this directory.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from uyaagent import run as _base_run  # noqa: E402

NAME = "uyaagent_monitor"


def run(instruction, workdir, model, timeout_s):
    """Run uya-agent as the monitor arm: baseline argv plus `--monitor`."""
    return _base_run(
        instruction, workdir, model, timeout_s, extra_args=["--monitor"]
    )
