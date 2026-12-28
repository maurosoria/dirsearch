# Logging configuration and ownership

`LogConfig` snapshots the normalized file path, rotation size and configured
proxy credentials used for redaction. It is frozen, excludes credentials from
its representation, and never reads global options during formatting.

| Responsibility | Owner |
| --- | --- |
| File and redaction policy | Immutable `LogConfig` |
| Handler and formatter lifetime | `RunLogger`, owned by the controller's `RunResources` |
| Emitting existing messages | Requesters, fuzzers and scanners borrow the logger |
| Early raw-request parse errors | Parser raises; controller handles diagnostics |

The controller's explicit `run()` starts with disabled logging and prepares its
effective logger after raw input preparation or session restoration. Target transitions reuse
that logger. Checkpoints still store the existing normalized options; no live
logger is serialized and the engine-independent session schema is unchanged.
Errors before the logging preparation boundary remain terminal diagnostics.

`RunLogger` is constructed directly, not retrieved from Python's process-global
named logger registry. It neither replaces another run's handlers nor propagates
records to the host application's root logger. Standalone components default to
a disabled, resource-free logger; callers can explicitly supply a borrowed one.
There is no module-level `logger` or `enable_logging()` compatibility shim.

## Redaction and cleanup

Rendered messages and tracebacks retain the existing redaction of URL userinfo,
query values, bare query tokens and explicitly configured proxy credentials.
Each formatter keeps its own credential snapshot, including credentials with
slashes that cannot be inferred reliably from a generic URL pattern. It is not
a general-purpose scrubber for arbitrary secrets or HTTP headers.

Controller cleanup delegates to [RunResources](run-resources.md), closing logging
after reports, requesters, response stores and terminal cleanup, including their
failure paths. Borrowers do not close it.
`close()` disables new records, detaches the owned handler and acquires the
standard handler lock to drain a current local file write. The file handler also
rejects records dispatched before close but arriving at emission afterwards;
append mode cannot reopen the file after closure. Repeated close is harmless.
These locks cover local file operations, not requests or worker joins. A blocked
filesystem can still block its logger; force-quit does not promise a drain.

Rotation still keeps one backup at the configured size. Separate destinations
are isolated; callers must not independently rotate the same physical log file.
No process-wide destination registry or cross-process file locking is introduced.

## Calibration troubleshooting

Add `--log scan.log` to the failing command. The log includes DEBUG messages
without `--verbose`; that flag changes terminal presentation. Normal wildcard
and duplicate-threshold discards now include their cause and response lengths.
See [calibration safeguards](filter-configuration.md#distinct-content-safeguards)
for the scope of those messages.

`RESPONSE` records include the engine, actual HTTP response version, content
encoding, reported and retained lengths, capture completeness, a bounded
digest, redirect-hop count and final URL.
The version comes from urllib3, HTTPX or reqwest, not an assumption about the
engine default. It is `unknown` when the adapter does not expose it, including
the native byte-preserving raw HTTP fallback. `RESPONSE_DECISION` records
distinguish `match`, `excluded`, `wildcard` and `duplicate` in the Python
classification stages used by all engines.
Existing calibration messages provide the more specific wildcard/threshold
reason where applicable.

`reported_length` is the HTTP `Content-Length` when available. `display_length`
is what dirsearch uses for display and filtering, and `retained_length` counts
the decoded bytes available to the engine's Python response object. Captures
up to 64 KiB get `retained_sha256`. Larger captures get `prefix_sha256` for the
first 64 KiB, and `hashed_length` records how many bytes were used. A prefix
hash or `body_complete=false` cannot establish equality of complete responses.
Native prefilters send their reason (`native_filter`) and metadata without a
body or digest.

The diagnostic records omit bodies, cookies, authorization and arbitrary
HTTP headers. Content encoding is restricted to known coding names. URLs in
these records omit userinfo, queries and fragments. Review logs before sharing,
especially URL paths, hashes of predictable bodies and dependency errors.

Diagnostic hashing requires `--log`, which adds file I/O and at most 64 KiB
of hashing per retained response. Native logging also returns metadata
for otherwise compacted filter exclusions, without transferring their bodies;
normal scans keep the existing compact progress-only path. Compare engines
with logging enabled consistently, not against an unlogged performance run.

For a filtering issue, repeat the failing command with `--log native.log`, then
run the same target, wordlist, filters and concurrency with the Python engine
and `--log python.log`. Include both logs and identify one missing path. This
lets maintainers compare protocol, compression, captured content and decision
without asking the reporter to calculate hashes manually. After upgrading a
native build, run `dirsearch-build-native` to rebuild the matching extension.

A portable way to package the log for an issue is:

```sh
python3 -m zipfile -c scan-log.zip native.log python.log
```

If rotation is enabled and a `.log.1` backup exists, include it as an additional input
to that command. This packages the existing logs; it does not collect config
files, sessions or response artifacts automatically.

## Scope and verification

The same run logger is borrowed by all three engines. Recent native builds
advertise support for response diagnostics and opt-in filtered metadata in
their existing ordered chunk delivery. An older compatible binary still works
with unknown HTTP version and without metadata for compacted exclusions.
Rebuild with `dirsearch-build-native` to enable those fields.

No new CLI flags, dependencies, report formats or session formats are introduced.
The diagnostics do not change HTTP negotiation or establish why a remote CDN
or WAF responded differently. Complete concurrent-controller isolation remains
a separate [backlog](refactoring-backlog.md) acceptance step.

Regression tests cover independent destinations and policies, redacted
tracebacks, rotation, disabled logging, no root propagation or named-registry
retention, late writes after close, preparation/resume, consumer injection and
cleanup failures. Run `python -m unittest discover -s tests -t .`.
`tests/check_packaged_install.py` also exercises `LogConfig` and `RunLogger` from
an installed package. Setuptools discovery and PyInstaller's
`collect_submodules('lib')` include the policy module without new build rules.
