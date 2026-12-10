# Initial host run interrupted by namespace quota

The v0.1 repeat measurements are preserved separately. The first v0.2 native batch completed the two matrix case comparisons and started the original suite; Linux then returned ENOSPC when bubblewrap attempted to create its user namespace. PID 1 was a tail process and approximately 19,900 orphaned bubblewrap helpers were already zombies. The runner failed closed. This checkpoint is partial evidence and must not be counted as a complete suite.

The recovery adds a per-invocation child subreaper, then uses a fresh rootless container identity to restore available namespace capacity. The benchmark protocol and candidate sandbox are retained. A new full run is named separately by its environment in comparison.json and preserves its own trial order and timing samples.
