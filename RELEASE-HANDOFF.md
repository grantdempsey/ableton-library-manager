# Current release handoff

Updated December 6, 2026.

## rc.13 preparation

The next unsigned release candidate adds the Library Favorites-selection and
Collections-scrollbar fixes. The local Windows source suite passed 1,575 tests
with seven skips before the version bump. The tagged publication workflow must
validate Windows and both macOS targets and verify all package identities before
publishing; do not treat rc.13 as published before that workflow succeeds.
The rc.12 tag and downloads remain unchanged.

## Published unsigned prerelease — December 4, 2026

[v2.2.0-rc.12 is published](https://github.com/grantdempsey/ableton-library-manager/releases/tag/v2.2.0-rc.12)
for Windows x64, macOS Apple Silicon and macOS Intel. This is an unsigned
testing prerelease, not a signed/notarized stable distribution.

- Immutable tag commit: `ca7f17a657515b20b531fcf8b4e6c6bae9f1987f`.
- Canonical source SHA-256:
  `a8a264e7e51329df2640499ccc993fd9075a9bbe57141396c06125b051ce1aa9`
  (57 source inputs).
- Pre-tag [Windows](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47321467269)
  and [both Mac](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47321467120)
  workflows passed at that exact clean revision.
- The [tagged publication run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47325745502)
  passed all seven jobs: version identity, both Windows source runtimes,
  both complete Mac workflows, Windows packaging and gated publication.
  Source suites contain 1,570 cases with platform-specific skips; packaged
  checks include native fresh/upgrade and extracted-archive acceptance.
- Publication completed at **2026-12-04 11:55:45 UTC**. The public release has
  exactly three platform ZIPs, `SHA256SUMS.txt` and `RELEASE-ACCEPTANCE.md`.
  All five assets were downloaded. Every ZIP passed its published SHA-256,
  full CRC check, binary architecture and embedded version/revision/clean-state
  checks. All three embedded source manifests exactly match the canonical
  committed source; the acceptance asset matches the tagged file.

Verified archive SHA-256 values:

| Platform | SHA-256 |
| --- | --- |
| Windows x64 | `95f8be7ed3a697b9ea8080bad77abad2f562089f5ff12015a5a4da579f2230db` |
| macOS Apple Silicon | `054b21f6255fd7c9f160613d5dd5a2953460ad2e4156095160c59b6d02fb5a96` |
| macOS Intel | `123caf4176c7632428dce4de237745d69875972bfa3c45e856d26e87f4b97112` |

Post-publication documentation commits do not change this tag or its assets.
In particular, updating the README's distribution status changes the checkout's
source hash; it must not be mistaken for the immutable release identity above.
Draft PR #1 remains unmerged. Earlier failed tags were not moved or published.

Remaining hands-on limits are unchanged: normal OS trust/quarantine behavior,
extended playback and audio-device changes, secondary-monitor/native window
behavior, and acceptance inside Live, Serum and XO. Playback process isolation
contains the observed Windows failure path but does not prove its original
device-dependent native cause is fixed. Keep backups, start with disposable
content, and do not bypass OS protections.

## Historical authorization and rc.12 preparation — December 3–4, 2026

The user approved committing, pushing, tagging and publishing the unsigned
prerelease after Windows and both macOS checks pass. The local test
package below is not the final download: CI must rebuild from the reviewed
clean revision. Final platform downloads must have matching embedded source
identities and checksums before the existing gated workflow publishes.
Line endings for generated category references, audio requirements and bundled
license text are pinned to LF so Windows and macOS hash the same source bytes.
Do not bypass failed checks, normal OS protections or native acceptance limits.

Source `9517ddf9201c0160819eddaa6ebcb1c8582b1bff` was committed and pushed
on `release/v2.2.0-rc.10` with tag `v2.2.0-rc.10`. Its gated
[publication run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47279621105)
correctly blocked publication: NumPy 2.5.5 requires Python 3.12+, and ONNX
Runtime 1.32.0 has no Intel Mac wheels. The failed tag will not be moved.

The rc.11 dependency correction selected NumPy 2.4.6 for Python 3.11;
newer runtimes retain 2.5.5. Intel macOS uses Python 3.13 and ONNX Runtime
1.23.2, the last published Intel wheel. Other targets retain ONNX Runtime
1.32.0. These choices were checked against published package metadata;
current-revision source, bundled and native CI must still pass.

The rc.11 tag at `8f0a3c0aa65d0b4c2bf35e2cc0db345d70aaf1cc`
passed all dependency installations, but
[its run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47280090511)
failed macOS source acceptance. Apple Silicon's Python 3.14.10 supplied Tk
9.0.4, with selection and layout differences; the Python 3.13 Intel run
had fewer failures. Neither candidate was published.

The current candidate is **v2.2.0-rc.12**. Both Macs use Python 3.13/Tk 8.6;
Windows packaging and upper-end source tests use the locally verified Python
3.14.8 instead of a floating patch release. Review tables increase their
minimum window height when native metrics or extra details would hide rows.
The POSIX permission test uses a preset so optional audio-model availability
does not determine whether its permission-preservation transfer runs. Native heading-click
tests allow geometry and press events to settle; cancellation fixtures allow
slower runners to reach Stop. Assertions and platform publication gates remain.

Pre-tag validation is tracked in draft [PR #1](https://github.com/grantdempsey/ableton-library-manager/pull/1).
Its first macOS source runs still failed on Tk 8.6; switching runtimes did not
resolve every native issue. In particular, selection tests must expose/map
their widgets before sending virtual events, and popup-centering tests must
keep their owners on the runner's display when asserting an unclamped center.
The tag remains uncreated until current-revision validation passes.

The `6486d47` Apple Silicon source run still found incomplete batch-dialog
startup waits, a background reconciliation race in the tag-and-move fixture,
and native minimum-layout/heading-click failures. Follow-up validation
reserves requested non-table space as well as visible table rows, refreshes
the embedded repair workspace after expanding it, and records native layout
measurements on assertion failures. The isolated playback stop test also
reported a bounded "still stopping" error on this runner; this is not a
successful playback result and remains subject to current-revision checks.
The same revision's Windows jobs found short-screen/high-scaling layout
failures, and Python 3.11 exercised the ordinary-path alias in an extended-path
fingerprint fixture. The review fit helper now widens a cramped window within
screen bounds before clipping rows; Loop / One Shot instructions are shorter
without dropping its safety or privacy information. The extended-path fixture
supplies identical fingerprints for both aliases. A new short-screen regression
and seven related layout/navigation checks passed locally. The preceding full
local run passed 1,564 tests with six skips; final-revision CI remains required.

Source `9ae7537` passed all 1,565 local tests (six skips). Its native Mac
checks still found an undersized original-sound preview, a repair action just
below the viewport, and a first synthetic heading click that did not sort.
Follow-up fitting is coalesced after all child geometry settles, repair
expansion scrolls its actions into view, and synthetic clicks use fresh
monotonic timestamps. A delayed initial library-path fill is also prevented
from clearing a later repair failure or replacing an already chosen path.
Six focused checks passed locally, and the themed folder-review window was
visually checked at its actual minimum size with disposable sounds; no
personal-library window was changed. These are not substitutes for green CI.

The `3290eb4` Apple Silicon run passed all source cases except the heading
click test. A local rapid-click regression then reproduced unintended playback
from heading double-clicks: the row-playback binding did not check the clicked
region. Row-release/playback handlers distinguish headings from rows.
The next native run confirmed that Mac Tk can return a data-row ID at heading
coordinates, causing its default double-click handler to toggle a row instead
of sorting. Heading double-clicks now invoke the existing heading sort command
explicitly. The regression continues to require ascending/descending
sorts, unchanged selections/checks, and no playback from heading clicks.

The `fe1bd42` Apple Silicon source run passed its UI checks, but the playback
stress fixture again hit the explicitly supported bounded-stop error while
cancelling a helper still starting. Active-playback switching now waits for
each helper's ready signal. A separate deterministic delayed-reaping case
requires the stopping error, retained ownership, no replacement helper, and
confirmed process cleanup before playback can be considered stopped. No
production playback timeout, protection, or error reporting was relaxed.

Source `0ab11da` passed Apple Silicon source acceptance and built its app,
but bundled validation rejected PortAudio. The verifier compared resolved
native paths against Resources alone; PyInstaller relocates macOS binaries
to Frameworks and cross-links the bundle directories. Validation now requires
the exact collected native library, resolved inside the same package; host
libraries, outward-pointing links, and unrelated bundled files remain rejected.
Both PortAudio and libsndfile use this check.

The same revision's Windows Python 3.11 source process aborted with
`Tcl_AsyncDelete: async handler deleted by the wrong thread`. A held-decoder
regression reproduced a waveform worker retaining its destroyed Tk preview.
The worker now captures a plain seeking flag instead of the preview, allowing
the UI object to be collected on the main thread while decoding is still
running. All 21 focused waveform/build checks passed locally (one Windows
symlink-privilege skip; real symlinks are covered on macOS). Current platform
checks remain required; this is not proof of the original
device-dependent playback crash's exact cause.

Source `1a4a895` passed all 1,569 local tests in 343.4 seconds (seven skips),
without the preceding interpreter-finalization warning. The prior Intel run
also failed the folder-review cancellation fixture after its 30-second
worker wait. Its follow-up settles the initial workspace before starting
held work and explicitly requires an enabled Stop button; cancellation,
preserved-result, and error assertions remain intact.

Both Macs completed source, bundled, native fresh/upgrade, and extracted-archive
acceptance at `1a4a895`
([run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47292754539)).
Both Windows runtimes completed the suite without the preceding process abort,
but reported a 25-pixel duplicate table immediately after resizing; Python 3.14
also caught a fixture-directory deletion racing a performance-log writer.
The duplicate regression now waits for native resize events to settle, requires
80 pixels rather than 30, and constrains its display to 1024 by 720 at 2x scaling.
The inspector fixture waits for initial sidebar work and joins owned jobs before
removing its files; no filesystem errors are ignored. All 133 focused inspector,
cancellation, and short-screen checks passed locally. Current-revision Windows
and macOS validation is still required before creating the tag.

The `0ce0888` Windows runs confirmed real layout pressure, not just late native
events: the short-screen table settled at 65 pixels and still failed the
stronger 80-pixel requirement. Duplicate help and the folder-check summary
are now shorter, retaining protection, preview, comparison limits, hint
semantics, and every failure count. The themed 2x fixture now reserves 82
pixels on the simulated 1024-by-720 display; its actual window was inspected
and closed without touching personal content. Inspector cleanup passed both
Windows runs.

That revision's Intel source run timed out in an unexpected modal error from
the clutter cancellation fixture: its five-second fake-worker deadline
expired while the test was navigating screens. The fixture now uses the same
bounded 30-second gate as folder cancellation, always releases cancellation
during cleanup, and explicitly asserts that no error dialog was requested.
The actual Stop/result assertions and five-second post-cancel deadline remain.
All 21 related duplicate, folder-hint, and cancellation checks passed locally.

Source `9fa8152` passed all Apple Silicon source, bundled, native fresh/upgrade,
and extracted-archive checks
([run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47298898568)).
Intel source acceptance still failed folder cancellation after the full
30-second fake-worker wait. A controlled continuously replenished Tk event
queue reproduced that exact failure locally in 30.6 seconds: `update()` did
not return to the test's Stop invocation until the held worker timed out.
Using layout-only updates while work is deliberately held, followed by full
event processing after Stop, passed the same reproduction in 0.8 seconds.
The folder fixture now includes the busy-event regression; both cancellation
fixtures retain real Stop, result-preservation, error, and completion-deadline
assertions. All 21 related checks passed again locally in 8.4 seconds.
This corrects test event pumping, not production cancellation or its timeouts.
Both Windows source runtimes and bundled/native/extracted-package validation
also passed at `9fa8152`
([run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47298898688)).
Current-revision native validation, including Intel, remains required before
tagging.

Source `9bfc90e` passed both complete macOS workflows
([run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47303146110))
and Windows Python 3.14 source acceptance. Windows Python 3.11 exited during
a watchdog stack dump without a test summary; its earlier output also reported
Tk variable destruction outside the main thread. Publication stayed blocked.

Lifetime checks found that a destroyed shared filter retained its text-variable
trace, keeping all five audio-check fixture interpreters alive even after
collection. Destruction now removes only that filter's trace. A regression
failed before the fix and verifies collection, cancellation of pending filtering,
and continued use of a shared text variable afterward. All five interpreters
are now released. The plain full-suite runner then exposed another fixture
lifetime problem: later workers could collect finished GUI fixtures, blocking
on Tk calls and delaying Serum test completion. Source and bundled acceptance
now use the same test result class to collect finished fixtures on the main
thread before starting the next case's workers. No assertions, cases, skips,
timeouts, or production worker protections were relaxed.

The corrected local full run completed **1,570 tests in 436.4 seconds**, with
seven skips and no off-thread Tk deallocation warnings. Repeat source
acceptance with `python tests/run_tests.py`, after isolating the user/app-data
environment as described below. Fresh Windows and both macOS checks remain
required for the corrected source before tagging.

Source `36ddfe9` passed both Windows source runtimes and all bundled/native/
extracted-package checks
([run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47309093732)).
Both Macs passed source acceptance and built their apps, but their `runpy`
verifier entry did not put the tests directory on the import path before
loading the shared result class. That import now follows the verifier's
existing path setup. The exact `runpy` entry and shared runner passed a
focused check against the older disposable extracted Windows package; that
entry-point check does not certify the current candidate's binaries.

Source `67e2128` passed both complete macOS workflows
([run](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47313430494)).
Windows Python 3.14 source passed, but Python 3.11 timed out first in a
preset-routing fixture's five-second callback wait. Its still-running workers
then encountered restored/repatched globals and removed fixture files,
producing busy-library and locked-database cascades. No off-thread Tk
deallocation warnings were reported in that run.

The preset helper now uses a per-fixture coordinator, waits for the actual
worker thread to finish, requires its completion notification, and registers
cancel/join cleanup before patched state or files can be removed. Its
30-second bounded join follows the existing reviewed-plan fixtures rather than
treating five seconds as a preset-routing performance requirement. A controlled
six-second worker-cleanup reproduction failed the old helper and passed the
new one; all 47 preset/reviewed-plan checks passed locally. No production
lease, cancellation, routing, or transfer behavior changed.

Source `97bf9e5` passed complete Windows and Apple Silicon validation
([Windows](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47316555133),
[macOS](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47316555119)).
Intel source passed; its bundled suite found one synthetic-keyboard failure:
focus was on an entry instead of the guide button before invocation. The
fixture now sends complete, timestamped Tab press/release pairs and waits for
the actual notebook/guide focus acknowledgement. It does not resend keys,
focus the guide directly, or remove traversal/order assertions. All 42 local
workflow checks, including 20 extra navigation repetitions, passed. Native
Intel validation of this fixture correction is still required.

## Historical rc.10 local release preparation — December 3, 2026

The earlier local version was **2.2.0-rc.10**. This section records evidence
collected before authorization and before the failed tagged CI run above.
Do not treat this local test ZIP as a clean-revision release asset.

The current unsigned local Windows checkout is
`release_builds/AbletonLibraryManager-v2.2.0-rc.10-windows-local-test-6b0256287d65.zip`.
A matching `.sha256` file is beside it.
Source SHA-256:
`6b0256287d65e2b8b28b87b1940644f35756b48c486d438e94c11ca9a237227a`.
Executable SHA-256:
`803c2e29df67af36776bae36415b1394fee58a5356fa10473ed6ee9a747118e4`.
ZIP SHA-256:
`0438e13712c623b4f53f1f754409ede6a66ef92582ad1a41f87684c1bdd259f0`.
All 105 files passed archive CRC, per-file archive/extraction hash, source
manifest and private/runtime-state exclusion checks. Older builds were kept.

Final isolated Windows source verification: **1,563 tests**, six skipped,
324.139 seconds. Final bundled-code verification: **1,393 tests**, six skipped,
273.978 seconds, plus one passing isolated layout test. A fresh ZIP extraction
passed **24 tests**, including the full application acceptance module and the
Windows minimize and Favorites-to-file-review handoffs. Bundled fixtures use
host Tcl/Tk; they do not establish native packaged-GUI or macOS acceptance.
The first source run found a stale grab expectation from before the minimize
fix; its regression now verifies all three owner windows remain disabled on
Windows and are restored on close, while other platforms retain the grab.

Release notes and the embedded version identify rc.10. macOS source and bundled
test steps now have 15-minute limits (the full local source suite exceeds the
old five-minute limit), within a 45-minute job. This workflow change has not
run remotely. GitHub's latest successful publication checked December 3 remains
the old rc.9 run `43373222115`, source
`de81d17159ffa343efe0bcb82a95ad2ca9b2d9fd`; it is not evidence for rc.10.

Remaining publication steps for the corrected candidate:

1. Keep the approved unsigned-prerelease scope while extended native acceptance
   and the underlying playback fault remain unresolved.
2. Validate rc.12 corrections without rewriting the rc.10 or rc.11 tags.
3. Push the reviewed revision for Windows and both macOS CI checks. The existing
   `v*-rc.*` tag workflow automatically publishes an unsigned prerelease only
   after both platform workflows pass and their clean source identities match.
   The user has authorized this gated publication.
4. Verify the resulting downloads and checksums, update the README's published
   release link/status, and record remaining native/Live/Serum/XO limitations.
   A stable release still needs the hands-on gates in RELEASE-ACCEPTANCE.md.

## Windows review minimize fix — December 3, 2026

The earlier unsigned Windows test copy is
`release_builds/AbletonLibraryManager-Windows-test-1fcef2628c43.zip`.
Source SHA-256:
`1fcef2628c43a0001b4f7e80acd5c8d2448f40daa872ec562b8b7bbf1ad65aff`.
Executable SHA-256:
`6b945bba4cdeeadba42b2db6a13ab9cf631d8fd21bc5196c9311cea3de07c20f`.
ZIP SHA-256:
`a669a2a5dac588cab94dfe7464018ef96fe635e10765fc05b782b04f555a69a9`.
All 105 archived files match the built package by SHA-256. Source identity,
the complete source manifest, archive CRCs and runtime-data exclusions passed.

Tk on Windows ignores native minimize commands while a secondary window holds
a Tk grab. Sample reviews now disable their owning windows instead, preserving
the lockout without blocking title-bar Minimize. Nested confirmation/edit
dialogs retain their grabs; returning to the review does not reacquire one.
Closing the review restores only owners it disabled. Other platforms keep
the existing grab behavior.

Fourteen focused source tests and the same fourteen bundled-code tests passed.
They cover folder/clutter/duplicate minimize and restore, marks, owner blocking,
nested tag/placement handoffs, cancelled previews, failed operations, Favorites
navigation and minimum layouts. A themed isolated source review was visually
checked at minimum size, and its actual Windows title-bar Minimize and Restore
buttons worked through desktop automation. The packaged-code fixtures use
host Tcl/Tk; this is not a full native packaged-app walkthrough or current
macOS acceptance. The prior full-suite results below predate this narrow fix.
The checkout remains uncommitted and unsigned; release gates still apply.

## Earlier review navigation checkout — December 3, 2026

The earlier unsigned Windows test copy is
`release_builds/AbletonLibraryManager-Windows-test-63c6b8b30bb6.zip`.
Source SHA-256:
`63c6b8b30bb6bc9438d1dd357dd893789d17cd053951e0cf6a35d21f3a18b589`.
Executable SHA-256:
`de90882cc3e1e0590dc1db5eef73c10c60eefc063b248635d176bd9239fb009d`.
ZIP SHA-256:
`40bd30b894469411b04fb18868bdfb53aac80d44e3aa7dcad71a5a1732995de0`.
All 105 files match the built package by SHA-256. Archive CRCs, the source
manifest, and exclusions for runtime data were checked. The verifier-created
SoundFile bytecode was removed before archiving; subprocess bytecode suppression
was then added to the verifier and checked in a focused bundled run.

Review samples lists Favorites above file checks and priorities. Review windows
use Folder, Duplicates and Favorites consistently; Folder is available when a
folder review exists. File-check results remain resumable from Review samples.
Folder review no longer uses review priorities.

The isolated source suite passed 1,562 tests, with six skips. The bundled-code
suite passed 1,392 tests, with six skips, plus one isolated bundled layout test.
The first bundled run had a temporary file-lock error in Library test cleanup;
that test and the complete suite passed on retry. Both suites emitted Tk
teardown warnings. Bundled UI fixtures use host Tcl/Tk, not the native packaged
window. The new build has not had a native GUI walkthrough or visual review.
It is uncommitted and unsigned; the release gates below still apply.

## Earlier Folder Favorites checkout — December 3, 2026

The earlier unsigned Windows test copy is
`release_builds/AbletonLibraryManager-Windows-test-6108d1804d43.zip`.
Source SHA-256:
`6108d1804d43b18ec1a41b779840a0e3482ce60499454ca270d776ba56b5ef81`.
Executable SHA-256:
`787d31e81ef025886509e752c71a91a1e30377dc812709a2366581e7dcff7642`.
ZIP SHA-256:
`d2cf94124356bddebefff0a72f3ac778b5d5b42c8aff5a92e886c851be18a4ce`.
All 105 files match the built package by SHA-256; archive CRCs, source
manifest and current source identity were checked. The verifier-created
SoundFile bytecode was removed before archiving.

Folder review hides Favorites by default and offers **Show Favorites** for
listening. Saved Favorites stay protected from new quarantine and Favorite
marks. The filter applies before paging; newly protected pending choices are
cleared with an explanation, while other marks and unverified rows remain.
Serum resources remain excluded. An isolated themed source fixture was
visually inspected at its minimum window size; automated tests also check
minimum layouts at multiple scaling factors.

The current source review, cleanup and release acceptance suites passed
319 tests (one skipped); 125 bundled-code tests passed (one skipped) using
host Tcl/Tk. The previous `734a43ec652c` checkout passed 1,557 source tests
and 1,385 extracted bundled-code tests, each with six skips, before this
change. These are not current-build native UI or macOS acceptance.
The checkout is uncommitted and unsigned; the release gates below still apply.

## OPEN release blocker: native audio crash — December 2, 2026, 22:57

The user reported another crash while reviewing sounds, before marking many.
Windows Application event 1000 confirms that the extracted
`AbletonLibraryManager-Windows-test-74f1a6c8cd77` executable crashed at
22:57:53 local time. This is an observed native process crash, not a handled
Python exception or a deterministic reproduction.

- Fault module: `AudioSes.dll`, version `10.0.26100.9818`.
- Exception: `0xc0000005`, at module offset `0x41338`.
- The local minidump records an attempted read at address `0x1`.
- Exception-thread stack memory contains addresses in `AudioSes.dll` and
  `wdmaud.drv`. These were inspected as candidate addresses, not a fully
  validated symbolic call stack.
- Earlier local crashes include heap corruption on December 2 at 19:59 and
  an access violation on November 29, both with audio-related addresses in
  exception-thread stack memory. A December 1 crash instead contains Python
  and Tcl/Tk-related evidence. Do not assume all four have the same cause.

The user subsequently confirmed playback and Down-arrow navigation as the
trigger. Another event at December 3, 00:27:12 records `0xc0000374` heap
corruption in `ntdll.dll`, offset `0x112fc5`, in the same test build.
Changing selection stops and restarts auto-preview. The previous streaming
backend created/started native output on the GUI thread, wrote/stopped/closed
it on a worker, and could abort it from the GUI thread. This is a credible
lifetime risk, not proof of the exact native heap-corruption cause.
No evidence links the crash to the number of marked sounds.
Local dumps were read in place and were not uploaded or added to the package;
audio-device settings were not changed.

Windows playback now uses a separately spawned, stoppable local helper.
The helper owns decoding and native output, including Windows native
fallbacks; the primary stream's entire native lifecycle stays on one thread.
The GUI waits for actual helper exit before releasing a sound for file
operations. It reports unexpected exits rather than claiming completion,
even if a dying helper sent a completion message. Frozen builds dispatch
helper children before GUI imports. Non-Windows playback is unchanged.
Waveform decoding remains in the main process; this does not isolate every
native library used by the application.

Source verification passed real generated silent-WAV playback, seek, six
switches after native output started, 20 rapid start/stop cycles, file rename
after stopping, and forced `0xc0000374` helper termination with the parent
surviving and all helpers reaped. The parent did not import SoundDevice.
A focused actual Review window regression sends Down arrow into a forced
helper failure at 640x400 and checks the window, earlier quarantine mark,
fully visible error status and disabled Stop control. This also passed using
bundled production code with host Tcl/Tk.

The previously passing mock-output/source/bundle suites do not establish native
audio reliability. Process isolation contains the reproduced helper failure;
it does not establish the original native defect's exact cause.
Hold release pending final current-build native
play/switch/seek/stop/completion/window-close and device-change acceptance.
The older `74f1a6c8cd77` ZIP is crash-affected. Manual Play and auto-play share
the preview machinery; disabling auto-play alone was not a verified workaround.

## Windows playback containment checkout — December 3, 2026

The replacement unsigned Windows test copy is
`release_builds/AbletonLibraryManager-Windows-test-734a43ec652c.zip`.
Source SHA-256:
`734a43ec652cf5c99dc6e2e6ebc7fff5697fd967effe5a5748f30623937653d1`.
Executable SHA-256:
`adb722d8229d55302815da7c554a33ec5ab27093ec32d3c87a1d890ed912a51e`.
ZIP SHA-256:
`5bf92be22eb763b4c944201315026ed84b8068b317d839ac90ea95a21f24d937`.
All 105 archived files matched the built package by SHA-256, with archive CRCs,
the complete source manifest and current source identity verified.
The inspected archive contains no unexpected JSON state, database, log,
dump, lock, backup or verifier-created bytecode files.

Source and bundled suites each ran 473 tests successfully, with one skipped.
Coverage includes playback, the actual Review Down-arrow workflow, Favorites
navigation, file-review/cleanup safety, job ownership and release UI.
The Favorites navigation regression now checks the isolated player and reaping
of earlier helpers rather than expecting native output in the GUI process.
The final minimum-size error-visibility check also passed separately in source
and bundle at an asserted actual 640x400 size.
Pylance syntax checks passed for the changed production and test files.

Tests ran with separate USERPROFILE, HOME, APPDATA and LOCALAPPDATA before
Python imports, with OneDrive environment overrides removed. An initial
non-isolated run collided with an open app's per-user job lock; isolated
reruns passed without weakening production locks. Keep this isolation when
validating alongside a running app or another test session.

Real generated silent-WAV playback, seek, six active-output switches, 20 rapid
startup cancellations, stop/file rename and forced `0xc0000374` helper exit
passed both from source and using the actual packaged executable as helper.
A disposable host parent supplied the standard frozen multiprocessing command
line; the frozen child was verified to load `audio_preview` through
`PyiFrozenLoader` and PortAudio/libsndfile from its own package, not the host.
No test runtime hook was added to the distributed executable.
All helpers exited and the parent survived without importing SoundDevice.
These checks also passed after a clean ZIP extraction to a different directory.

Bundled UI tests use host Tcl/Tk; the helper test is not a full executable-GUI
walkthrough. Windows device-change and extended real-library checkout, and
current-build macOS acceptance, remain open. This build is for final checkout,
not a release-certified claim that the original native defect is fixed.

## Goal-based sample review — December 2, 2026

Review samples now separates Thin a collection, Compare versions, Check files,
Find sounds to keep, and Fix categories and tags. Direct folder review lists
indexed audio recursively without decoding it or waiting for fingerprints.
It omits Favorites and protected Serum resources, makes no automatic marks,
and reuses the existing playback, full-result sorting, filters, staged choices,
quarantine preview, transfer recovery and undo. Earlier marked or unverified
folder rows survive changing folders. Cancellation, errors and empty results
preserve earlier results. Folder loading issues remain accessible in full.
Folder, duplicate and technical-report reviews have separate session state
and dashboard resume actions; these sessions are not persisted across restarts.
File-check copy explains scan costs and the limits of technical hints.
The technical report no longer waits for unrelated fingerprinting, and Stop
labels identify the running task. Duplicate rescans also check inactive
duplicate marks before asking to replace a review.

The then-current unsigned Windows test copy was
`release_builds/AbletonLibraryManager-Windows-test-74f1a6c8cd77.zip`.
It is crash-affected and superseded by `734a43ec652c` above.
Source SHA-256:
`74f1a6c8cd773e7cc43e671d5e96b241c7821aac2c3c383d9d3be3bf5a0861bc`.
Executable SHA-256:
`876b04ff95b5183b21d91eac0a08e16669b9452e43242d86c8c8ba1f6c3f2165`.
ZIP SHA-256:
`12fcffc0f855da39d161febda2f9efb5954aa80d363138dfdae8a9ce4f09532b`.
All 105 archived files matched the built package by SHA-256. Source identity
and the complete source manifest matched the final working files. The archive
contained no named private/runtime files in the package inspection. It includes
the preceding uncertain Import destination and duplicate-review improvements.

Source validation passed 173 foundation UI tests, 226 file-review/Favorites/job
ownership tests (one skipped), and 30 release UI tests, run serially.
The same 429 tests passed against bundled production code (one skipped), using
host Tcl/Tk; this does not certify the executable's embedded Tk or native
playback. Folder coverage includes indexed-only selection, containment,
protection, unavailable and linked files, saved Keep decisions, cancellation,
failure, empty results, earlier marks, resume, sorting before pagination,
mixed choices, partial completion, real quarantine previews/moves and undo.
Minimum-size layouts were checked at scaling 1.0, 1.5 and 2.0.
Pylance syntax checks passed for the changed production Python files.

A disposable source fixture with generated audio displayed the new dashboard
at 1020x700 using the shared palette. Native automation did not establish the
folder-opening interaction; no native folder-review acceptance is claimed.
The fixture was closed and its explicit script/shortcut removed. Full native
Windows workflow acceptance, secondary-monitor checks and macOS acceptance
remain open. This ZIP is for final checkout, not a release-certified build.

## Uncertain Import destinations — December 2, 2026

Successfully checked imports without a clear audio category now go to
`Samples/Needs review`, preserving source subfolders without assigning a sound
category or Loop / One Shot tag. Category review includes these sounds.
Organize still leaves other uncertain sounds in place. Unavailable or failed
audio analysis still leaves imports at their source with an explicit reason.
Import completion distinguishes review-folder imports from files left at source.
Copy, optional preview, collision checks, verified transfers and Move undo use
the existing pipeline.

The unsigned Windows test copy is
`release_builds/AbletonLibraryManager-Windows-test-b9e1310f4afa.zip`.
Source SHA-256:
`b9e1310f4afa6ce60afa8d9b4a6b6c50faeb0573bc98faf0cf701aa79f17d461`.
Executable SHA-256:
`18948ec05c57c15e21f808629b1ebb7525ed33e9ad09313fc0ef4742d2a0a597`.
ZIP SHA-256:
`986a3bf30a3230b321899a69a64e32678fb9a68135c4dda20ea1f3b2e9117574`.
All 105 ZIP files matched the built package by SHA-256, with no named private
or runtime files detected. It includes the earlier duplicate-review changes.

Source validation passed 201 category, fingerprint, approved-plan, Import recovery
and completion tests, followed by 30 release UI tests. Bundled validation passed
108 category, approved-plan, recovery and release UI tests using host Tcl/Tk.
One source UI invocation exposed a pre-existing module-name assumption in a
diagnostic test; discovery uses the expected name. A concurrent UI run timed
out in a folder-repair test; running the full module without concurrent Tk tests
passed. Earlier fingerprint tests emitted Tk teardown warnings. Current-build
native Windows visual/workflow acceptance and macOS acceptance remain open.

## Duplicate review test copy — December 2, 2026

Duplicate review now offers an optional Hide Favorites filter and a sortable
similarity score measured against each near group's reference fingerprint.
The group score is its lowest member score, not proof of an exact copy.
Exact groups and older reports without scores do not get invented percentages.
The Sound column was widened in the minimum-size view by reducing group width.

The unsigned Windows test copy is
`release_builds/AbletonLibraryManager-Windows-test-82c6791a7483.zip`.
Its source SHA-256 is
`82c6791a74832913124bc14e23ac0a0dd4fcb9e01bf965a9a62ddaa108ed7fe7`;
its executable SHA-256 is
`20a9ef53a407a057b0907ac04dba5349f9eb19608a8ef3516c4acc2bfa824500`;
its ZIP SHA-256 is
`efa108fb38dc94cfad45f3dce800f7de3e9e89d07c4513032912bf7248c9e651`.
All 105 ZIP files matched the built package by SHA-256; a scan found no named
private or runtime files. The archive is a test copy, not a release.

The complete source UI suite passed 171 tests, and bundled duplicate and
fingerprint suites passed 244 tests (one skipped), using host Tcl/Tk for test
fixtures. The bundled run emitted Tk teardown warnings. An earlier source UI
run failed one Favorite-saving test; that test passed alone and the complete
suite passed on rerun, but the original failure was not explained. A disposable
packaged fixture displayed the duplicate review at minimum size before the
final width adjustment; automated interaction did not establish native
acceptance of the filter or sorting. Current-build native Windows workflow,
minimum-size visual review, and macOS acceptance remain open.

## Short sound tails — December 2, 2026

The dead-space check no longer flags a quiet ending alone in audio up to
10 seconds. Long quiet starts and internal gaps, completely silent files, and
longer recordings remain eligible. The saved audio-check version changed, so
the first clutter scan rechecks earlier findings. The source and bundled
clutter suites each passed 117 tests (one skipped); related audio-health and
sound-matching suites passed 134 tests, with Tk teardown warnings.

The updated unsigned Windows test copy is
`release_builds/AbletonLibraryManager-Windows-test-ee5c49219e93.zip`.
Its source SHA-256 is
`ee5c49219e93e8ba98ff8e23e8c4ffc4b7fa211e765d10d69e1cc0ccaaaf2665`;
its executable SHA-256 is
`675a574c3472fba8e4bc1fd34353dec2a9375de1602f327de3540258cfe37b39`.
All 106 ZIP files matched the built package by SHA-256, with no named private
or runtime files detected. Native testing of this build and macOS acceptance
remain open. The older test copy below does not include this change.

## Repeated-folder integration and Library help

The separate Windows test ZIP is
`release_builds/AbletonLibraryManager-Windows-test-a1cc18ab3be6.zip`.
It was built from the dirty working tree (source SHA-256
`a1cc18ab3be6cf44639dba00a2439d5b39102256d929b030f46f80d33600c1c3`);
the executable SHA-256 is
`d42da70d0465ffe6f5652811027d82435eba4cb13977c5855519da8c2d25c743`.
All 106 ZIP files matched the built package by SHA-256, with no named private
or runtime files detected. The bundle passed 56 focused planning and UI tests,
using host Tcl/Tk for fixtures. This copy is unsigned, not a release, and still
needs current-build native Windows workflow and macOS acceptance.

In-place Organize now plans repeated-folder corrections alongside ordinary
moves; preview is optional and its confirmation explains that non-audio files
may move. Existing destinations are never overwritten: collisions remain in
place and are reported with paths. The separate repair tool remains available
because its scan covers a different scope, including deeper or excluded folders.
Import does not perform these corrections. Reviewed classifications and Live
tags are retained, and completed moves use the usual undo and recovery path.

Library now points to its guide section and makes its existing sound context menu
more discoverable. The guide also documents the existing Library shortcuts.
Focused source tests passed: 283 planning, recovery and UI tests, plus 29 release
UI tests. The full source suite then passed **1,537 tests (six skipped)** using
the project's virtual environment; it emitted the existing Tcl thread-leak
warning. A concurrent run with the system interpreter failed with 12 missing
`sounddevice` errors and three worker-thread errors; it did not provide a clean
validation result. These tests do not replace native visual review of the new
controls or current-source macOS acceptance.

## UI audit follow-up — December 1, 2026

Three independent reviews covered Import/Organize, Library/review dialogs,
and Home/settings. The selected repeated-folder repair now has its own action
and confirmation, while the existing repair-all action remains available.
Repairs run in the background with real counts and a Stop action that waits
for the current file; failed, skipped and unprocessed files remain listed.
At that point normal Organize skipped repeated folders; the later integration
above changes that behavior while retaining repair for a broader scan.
The Serum copy-only warning names the actual option, tag-conflict text no
longer blames only the filename, and stale Home and Rules guidance was updated.
Focused tests include selected repairs across pages, cancelled confirmation,
partial results, a real disposable-file repair, stopping during a transfer,
job ownership and error reporting. Repair controls fit at the minimum window
size in source tests at 1.0, 1.5 and 2.0 Tk scaling.

The full source suite passed **1,529 tests (six skipped)** with an isolated
pinned audio dependency. A progress-log wording change was made during that
run; the subsequent 28-test release UI module and 305 focused UI, acceptance,
repair, Serum and tag-review tests (one skipped) passed on the updated source.
The suite emitted a Tcl thread-leak warning. An earlier run without the audio
dependency had 12 missing-dependency errors.

Windows visual inspection used disposable packaged builds. Home, Library,
Import, Rules, a Rules confirmation and the main Organize screen were inspected
at minimum size. The repair panel could not be opened reliably through the
desktop automation, so this is not full native workflow or visual acceptance.
The modified panel still needs manual review, including minimum size, display scaling, short
monitor work areas and secondary-monitor/nested-dialog positioning. The
Advanced settings layout and fixed-height review dialogs need particular
attention on small or highly scaled displays. macOS and third-party acceptance
remain open. The temporary UI audit package and fixture were removed.

The older source and package results below predate this UI follow-up; they do
not validate its final changes.

## Latest Windows source and test build — December 1, 2026

The latest follow-up fixes interface callback error reporting, rejects damaged
audio models at build and bundle verification, and strengthens transfer
recovery against stale source and byte-identical destination replacement.
The full source suite passed **1,524 tests (six skipped)** in 332.7 seconds;
bundled-code validation passed **1,360 tests (six skipped)** plus one isolated
layout test. Bundled fixtures used host Tcl/Tk and emitted teardown callback
warnings. The source suite also emitted a Tcl thread-leak warning and its
180-second diagnostic heartbeat before finishing. A separate fault-injection
Windows package displayed the themed error notice at minimum main-window size
and saved a local diagnostic; it was not a release candidate and was removed.
The verifier rejected a same-size, modified model in a disposable package copy.

The normal dirty-tree build is
`release_builds/candidate-8378858a310d49da8768b2c33afb2d34/dist/AbletonLibraryManager`.
Its source SHA-256 is
`5c105b2f6f31cff367b4df4acad283528ead38790e2b72a7ca2c17fae5e23090`;
its executable SHA-256 is
`74f2fa682cca07a5f41000183a1ce0ec58e9518b58f64b9386c309a5faa11665`.
This normal build has not yet been accepted as a native executable or final
download. Current-revision macOS, third-party and clean-release acceptance
remain open.

## Earlier Windows test candidate — December 1, 2026

The current dirty source snapshot passed **1,517 source tests (six skipped)** in
315.4 seconds. The rebuilt Windows candidate passed **1,354 bundled-code tests
(six skipped)** plus one isolated layout test. The bundled fixtures used host
Tcl/Tk and emitted teardown callback warnings; they are not native workflow
acceptance. The source suite also emitted a Tcl thread-leak warning and its
180-second diagnostic heartbeat before completing.

The candidate is
`release_builds/candidate-3f21fe0a3e384069b4593b7896fd130e/dist/AbletonLibraryManager`.
Its source SHA-256 is
`4e33320ee3b5e267584021b927594fc5ec7977619caf6634da73dae5f9eb6513`,
based on `40e41f4d2268e6328ca2f0fb2bdb035dffa9caf8` with `git_dirty=true`;
its executable SHA-256 is
`795dabac4b26df7fd10b67fb2399589a0b0a25a5664586288f0b0d389a248b0b`.
The 105-file package passed the named private-state check.

Native smoke passed fresh and legacy-profile startup, resize, responsiveness,
profile preservation and graceful close on disposable copies. A temporary ZIP
was extracted and all 105 file hashes matched; the extracted copy passed the
same smoke. Missing and malformed packaged identity were separately tested in
disposable console-free copies: both displayed **Build identity unavailable**
and closed cleanly. The temporary ZIP was removed; it is not a release download.
Build housekeeping was disabled for this test so existing candidates were not
pruned; a locally available audio model was verified by size and SHA-256 rather
than downloaded.

This is not a final artifact: page navigation, Import/Organize operations and
third-party interaction were not exercised in the native executable. The clean
revision, exact-release rebuild, macOS acceptance, callback-error reporting,
and full in-app wording review remain open.

## Earlier Windows validation snapshot — December 1, 2026

The earlier working-tree snapshot passed **1,516 source tests (six skipped)**
and **1,354 bundled-code tests (six skipped)**, plus one isolated minimum-layout
test. The bundle verifier exercised 47 embedded production modules using host
Tcl/Tk. A native smoke of the same dirty Windows test copy passed fresh- and
legacy-profile startup, responsiveness, resize, profile preservation, and
graceful close. Its executable SHA-256 is
`cc63fd36ca603d57cd9c83f218f96d4414b4f578e12e89b242433ee12b13401e`.
This does not validate page navigation, Import/Organize workflows, or
interaction inside Live, Serum, or XO.

The 106-file test copy at
`release_builds/AbletonLibraryManager-Windows-test-4245cba41f74-38c2eab4/AbletonLibraryManager`
matched its local build output by file inventory and SHA-256, with no detected
private/runtime filenames. Its build identity is
`4245cba41f746d0f11720ca982f7fa50ae029fe3db15b137fb99ec7ac31788fe`
from base revision `40e41f4d2268e6328ca2f0fb2bdb035dffa9caf8`, and records a
dirty source tree. It is an intermediate test artifact, not a release download:
it predates subsequent documentation and build-identity changes. Rebuild from the final
clean source revision and complete remaining platform and manual acceptance
first. The verifier emits known Tk teardown callback notices; see
[RELEASE-AUDIT.md](RELEASE-AUDIT.md) for the full results and remaining gates.

At that point, follow-up focused tests passed for build identity (7 tests) and clutter safety
(115 tests, one skipped), as did the Windows source acceptance module (22
tests); the full suite and packaged smoke have not been rerun for those changes.
The historical successful Apple Silicon and Intel
macOS workflow on revision `50ef2b5c92f22dda8d377ea0e18d7ac42a503076`
does not validate the current worktree. Native macOS acceptance of the final
revision remains required.

## Earlier Windows candidate: 50d49baa3780

The earlier unsigned testing candidate is
`release_builds/candidate-eb52558d6fd042c9a6c83e9a9392a828/dist/AbletonLibraryManager`.
Close the old app before opening `AbletonLibraryManager.exe` there. Keep the
whole distribution together and leave normal OS protections enabled.

- Build version: `2.2.0-rc.9`, with uncommitted source changes.
- Source SHA-256: `50d49baa3780fda91098cce69512ba072c4895742e14cdf4c5256e37056550a6`
- Executable SHA-256: `36784e482618a025bb950c974d6000a4a413e0d0c95b3684e88142778dc7d506`
- Bundled-production-code validation: 1,307 main tests, six skipped, plus one
  successful isolated XO minimum-layout workflow: 1,302 passed and six skipped
  overall. The main suite exercised 46 production modules.
- Candidate and embedded identities, all 55 source-manifest hashes, packaged
  guides/category references and named private-data exclusions verified across
  the 100-file distribution. All packaged JSON is declared build metadata or
  fixed category references.

New improvements, in addition to the earlier conflict fixes:

- Duplicate review's sortable Folder fit column identifies a likely better
  folder only when clear Live tags or current saved audio comparisons agree,
  all folders are recognized, and exactly one copy fits. Both-fitting,
  neither-fitting, custom and uncertain cases do not choose a unique keeper.
  Select a sound for the reason; names alone are never category evidence.
- Folder checking starts in the background with visible activity and counts,
  can be stopped, and retains completed hints after cancellation or failure.
  Library changes invalidate old hints; busy actions defer the fresh check.
  It reads no new audio and never changes marks, Favorites or exact keepers.
- Focused minimum-window fixtures passed at default and 2.0 Tk scaling,
  including waiting, progress, stop, completion, failure and refresh. Full-group
  sorting before pagination preserves path-based quarantine choices.
- Duration-tolerant near comparison prepares shorter-waveform features once
  per pair. Two alternating warm-cache synthetic scans improved from
  11.739/9.612 seconds to 10.205/7.243 seconds with identical reports:
  32 near matches, 50,000 comparisons and two malformed-audio failures.
  The 320-sound fixture used roughly 0.09-second WAVs and mocked saved-fingerprint
  grouping; these 13–25% improvements are not a real-library speed estimate.

Existing Tk teardown notices and intentionally invalid-audio diagnostics remain.
Native executable startup/interaction and Live/Serum/XO acceptance are still
unverified; these disposable bundled-code fixtures use host Python/Tcl/Tk.
No native launch was attempted, and the personal library was not changed.

## Earlier Windows candidate: 1b5e4687f143

The earlier unsigned testing candidate is
`release_builds/candidate-e38bc0a7f8d741feb205533fa112fd82/dist/AbletonLibraryManager`.
Close the old app before opening `AbletonLibraryManager.exe` there. Keep the
whole distribution together and leave normal OS protections enabled.

- Build version: `2.2.0-rc.9`, with uncommitted source changes.
- Source SHA-256: `1b5e4687f1432a77e6513392bf721b849fac4161e7ee5ea9755a5c8ac55f5d54`
- Executable SHA-256: `8d1ab3ba093e202976749602a488736a78c5eb0d92a55cd4af2cb0785519e901`
- Bundled-production-code validation: 1,298 main tests, six skipped, plus one
  successful isolated XO minimum-layout workflow: 1,293 passed and six skipped
  overall. The main suite exercised 46 production modules.
- Candidate and embedded identities, all 55 source-manifest hashes, packaged
  guides/category references and named private-data exclusions verified across
  the 100-file distribution.

New fixes:

- Quarantine can replace an existing destination after saving its previous
  version separately. Both transfers use the normal journal and one undo log;
  undo restores both versions. Changed, occupied, unreadable and linked paths
  remain for attention. Cancellation finishes the current replacement before
  stopping further sounds. Previous versions are not automatically deleted by
  history removal or duplicate-recovery cleanup.
- Skip and Show skipped sounds are no longer listening-review actions.
  Leave sounds unmarked to retain them unchanged and available for review.
  Quarantine previews explain items needing attention instead of treating an
  existing destination as a skipped sound.
- Loop/One Shot changes preview opposite-tag removals; type review requires
  removal approval. Derived catalog conflicts participate in type/category
  checks and their hidden decisions follow moves. Inherited conflicts,
  ambiguous sidecars, contradictory hidden decisions, stale source approvals
  and destination metadata changes remain blocked.
- Rule replacement requires explicit confirmation, protects external edits
  during review/publication, and offers an explicit Reload rules recovery.
  Missing lifecycle metadata is compared using the same implicit defaults.
  Exclusion removal rechecks confirmation state. Linked Options.txt stays
  untouched. XO preserves previous managed output and rechecks publication.
- Shared destination checks reject file/folder obstructions. ZIP staging
  checks linked ancestors before creating a missing folder. Undo reports
  occupied or missing paths explicitly and retains pending recovery entries.

The earlier 0142f0c387e9 candidate failed full validation and is superseded.
The final run includes the implicit-rule-default correction and updated
partial-failure fixtures without dropping their retention assertions.
Existing Tk teardown notices and intentionally invalid-audio diagnostics remain.
Native executable startup/interaction and Live/Serum/XO acceptance are still
unverified; these disposable bundled-code fixtures use host Python/Tcl/Tk.
No native launch was attempted for this candidate.

## Earlier Windows candidate: d81f84230288

The earlier unsigned testing candidate is
`release_builds/candidate-eca3a05d830849cfbfb0112ee2bfa387/dist/AbletonLibraryManager`.
Close the old app before opening `AbletonLibraryManager.exe` there. Keep
`_internal` beside it and leave normal OS protections enabled.

- Build version: `2.2.0-rc.9`, with uncommitted source changes.
- Source SHA-256: `d81f84230288de5ff4e1ad75a14ba6826eb563cdeac87da5860dc157d37ce65b`
- Executable SHA-256: `0530430cce078845712272fbe1d226bf1db1a33b70cd8e99518ae1f1d41c8a78`
- Bundled-production-code validation: 1,264 tests completed successfully with
  six skipped, plus one successful XO minimum-layout workflow in a fresh
  interpreter: 1,259 passed and six skipped overall. The runner now isolates
  that fixture because accumulated Tk roots affected its mapping in the combined
  run; its assertions are unchanged. Main validation exercised 46 production modules.
- Candidate and embedded identities, all 55 source-manifest hashes, packaged
  guides/category references and named private-data exclusions verified across
  the 100-file distribution.

Includes the clutter/refresh changes below, plus the stale-feature audit:
Import actions stay disabled while work is running; exclusions refresh after
external/partial changes; XO clears stale scan data and reports failures;
custom rules start blank with explicit guidance. History retains selection and
earlier entries after access errors and labels quarantine correctly. Library
search shortcuts no longer intercept other dialogs or toggle Favorites on
modified keys. Open tag/move previews defer background reconciliation, fixing
an Apply/refresh ownership race without bypassing file/tag checks or leases.

Category Match scores follow the accepted evidence. Strong Live-tagged matches
previously displayed unrelated starter similarity; they now show their own
top-three-example score and margin. Match remains similarity, not calibrated
placement accuracy. The UI explains the source without replacing progress,
completion or failure messages. Thresholds and disagreement protections remain.

Earlier validation attempts exposed stale fixture expectations, the preview
race and the isolated layout issue; they are not counted as passing runs.
Existing Tk teardown notices and intentionally invalid-audio diagnostics remain.
Native executable startup/interaction and Live/Serum/XO acceptance are still
unverified: these disposable bundled-code fixtures use host Python/Tcl/Tk.
No native launch was attempted for this candidate.

## Clutter and refresh follow-ups included in d81f84230288

These previously source-only changes are now included in the current candidate.

- Review-refresh follow-up: placement-only findings no longer enter clutter.
  Category review still offers them. Library, Favorites, category/type, clutter/
  duplicate, kick/snare, diagnostic and rule-suggestion refresh paths were checked.
  Completed actions refresh their results; pending choices and unverifiable
  entries are retained. Partial folder repair removes only verified moved paths,
  and inaccessible folder scans fail explicitly instead of showing no findings.
  Live-tag saves notify other reviews after success or an uncertain save outcome.
  Validation: 564 affected tests completed successfully in isolated groups
  (one skipped), followed by focused checks of the final refresh-ownership and
  uncertain-Favorites guards. GUI groups use separate interpreters to avoid
  cross-suite Tk state; two minimum-layout checks also pass in isolation.
  Existing Tk teardown notices and invalid-audio fixture diagnostics remain.
  This is source-code validation, not native executable acceptance.
- Check clutter now starts directly, without Quick/Full choices. Recording
  lengths come from cached audio headers; clutter no longer samples audio.
  Long-recording, long-loop and folder-duration findings remain available.
- Optional Check audio problems is available for a folder under Review samples >
  Advanced, or selected sounds under review More actions. Its themed window
  supports filtering, sorting, playback, progress and stopping. Partial results
  and unchecked sounds remain visible; sampled checks never prove that an entire
  file is healthy and never change sound files or Live tags.
- Verified quarantine completions update the shared review results even if the
  original review window has closed. All open reviews refresh after library
  changes. More actions > Refresh results removes only confirmed missing paths;
  unverifiable paths and pending choices remain available with a warning.
- Repeated completion callbacks no longer disrupt Favorites selection or
  continuation. Folder dialogs use the owning toplevel, including when invoked
  from the main Review samples panel.

Validation: the focused source suite passed 178 tests (one skipped). A further
11-test rerun passed after the final Advanced-access, owning-window and button
style changes. The earlier broad run was interrupted by manual interaction with
automated test windows and failed; it is not counted as successful validation.
Automated dialog tests perform their own clicks and cancellations and must be
left untouched.

## Follow-ups included in candidate 359ce0b6a2dc

The new Windows candidate includes the near-duplicate optimization and the
previously held filter/Favorites follow-ups below.

- Clutter/duplicate text fields now apply immediately on Enter or keypad Enter,
  cancel their delayed refresh and consume the key without triggering a window
  action. Shared advanced fields also handle keypad Enter.
- Favorites-only Review choices uses the existing save approval; marking itself
  only stages choices. Collection-only errors now explain that keyword tags are
  not changing and name the affected sound. Ambiguous Favorites preflight
  explicitly reports that no Favorites were saved, with all marks and both
  metadata files retained. Saving still requires a safe Live record; this does
  not bypass ambiguity or guess which file Live reads.

Validation: 14 filter/keyboard tests and 162 Favorites, Live metadata and
sample-type tests passed. Real Return events verify immediate full-result
filtering, retained marks, focus and no window action. Windows Tk maps the
physical keypad Enter to Return and cannot synthesize a separate KP_Enter event;
the tests additionally invoke the registered keypad callbacks. Pylance syntax
checks passed; no diagnostic errors were introduced.

### Near-duplicate timing investigation

Two bounded diagnostics used read-only snapshots of the active databases and
read library audio without changing sound files or Live metadata. The normal,
unprofiled run loaded 75,441 indexed records and prepared 72,857 audio inputs.
Index loading took about 5.1 seconds, project/folder scanning another 6.1 seconds,
and indexed-file preparation another 1.0 second. Sampled audio reading started
at 12.269 seconds; its last progress update showed 10,112 of 72,857 sounds at
88.632 seconds. Cancellation finished at 90.108 seconds.

Near duplicates currently resamples supported indexed audio before comparing
sampled signatures and grouping saved semantic fingerprints; it is not just a
search of the saved fingerprint cache. The profiled run likewise stopped during
audio reading. Sampled audio preparation is therefore the measured bottleneck
so far, with additional project/inventory overhead even for duplicate-only
reviews. Neither diagnostic reached matching, so its cost and the complete scan
duration remain unmeasured. Profiler cumulative times must not be added together
or treated as wall-clock percentages.

Follow-up optimization now replaces PCM scatter accumulation with integer
reductions and seeded, ordered cumulative sums. Exact float addition order,
sample windows, canonical PCM hashes, signatures and matching thresholds are
preserved. Duplicate-only reviews also save successful analysis in the app index
and reuse it for matching file identity, size, timestamps and analysis version.
Unsupported/failed reads are not cached; changed-during-read sounds are reported
unchecked. Completed 128-file cache batches survive cancellation. Damaged cached
analysis is explicitly reported and cleared so a retry can reread the sound.
At that point clutter checks still sampled audio; current clutter checks use
header lengths only. Exact-copy verification still hashes full files.
Project/inventory reporting has not been removed.

Validation: 89 bloat tests passed (one skipped), including multi-window PCM
parity across sample widths/endian formats, cache reuse/invalidation, retained
errors, corruption recovery and cancellation. A read-only benchmark on 256 real
loops and 256 real one-shots retained exact sampled health/fingerprint results
and identical complete review results, including three decoder failures.
Alternating warmed-file audio passes measured median 5.617 seconds before and
4.436 seconds after. Complete subset reviews measured 15.820 seconds before,
11.680 seconds on the new cold-cache run and 5.955 seconds warm, reusing 509
successful checks. These are subset measurements, not a complete-library timing.

## Previous Windows candidate: 359ce0b6a2dc

The previous unsigned working-tree candidate is the folder
`release_builds/candidate-be5613651b994d7bb69c98af68a8a8f8/dist/AbletonLibraryManager`.
Open `AbletonLibraryManager.exe` there after finishing current work and closing
the old app. Keep `_internal` beside the executable. This is a testing
candidate, not a published release.

- Source SHA-256: `359ce0b6a2dc4ad00e29a32739e79fe7d9160882551e12f20b009e1125a25fe3`
- Executable SHA-256: `1aa247b7c06539f85d1330a91bfba0b178a1e3d3900c8606c86c676ac636ea79`
- Build version: `2.2.0-rc.9`, with uncommitted source changes.

Includes the fixes described below and all previously delivered review changes.
Full bundled-production-code validation passed: 1,195 tests, six skipped,
exercising 45 production modules, including the new shared filter module.
Candidate/bundled identities and all 54 source-manifest hashes match;
packaged guides/references match their source hashes. Named private state,
databases, logs, Live sidecars and preset files are excluded.

The packaged-code suite uses host Python/Tcl/Tk and does not certify native
executable startup or mouse/keyboard interaction. Existing Tk teardown messages
and intentionally invalid-audio fixture diagnostics occurred despite passing
assertions. Source visual checks and interaction limitations are detailed below;
native startup/interaction and Live/Serum/XO acceptance remain pending. This
candidate was not launched for a native smoke test; bundled tests verify its
production code using host Python/Tcl/Tk.
No personal-library files were changed by the new filter fixtures.

## Fixes included in candidate 44d3ce2cbe03

Filter and Advanced filters now cover the remaining sound-review tables:
Favorites suggestions, category and Loop / One Shot reviews, similar sounds,
tag issues, kick/snare pairs, manually Live-tagged selections and suggested
move/tag previews. Existing grouped clutter/duplicate filters are preserved.
Folder, actual extension and inclusive duration constraints combine with text;
unknown lengths remain visible and invalid bounds leave applied results intact.
Favorites filters the full result set before pagination. Other tables restore
hidden rows before sorting, preserve pending choices and restore hidden selections
only when shown. Fixed-plan previews explicitly retain approval over all ready sounds.
Lazy duration reads reuse the existing cancellable checker with progress and retry.
The new controls use scoped themed styles, including disabled fields and dropdowns.

Filter validation: 200 affected source tests passed, including full-result
filtering, retained marks, hidden-selection action safety, preview approval scope,
sort order, invalid/unknown lengths, duration progress/stop/retry failure and
minimum layouts at scaling 1.0, 1.5 and 2.0. Two actual minimum-size source windows
(Sounds to check and category replacement preview) were visually checked together
with advanced filters expanded and the application palette. Native synthetic
typing/Return reported completion without changing the field, so interactive
acceptance remains pending; automated Tk workflows passed. Only disposable
synthetic paths and a private fixture profile were used.

The priority editor now labels its control **Set priority** and explicitly
explains selecting a folder, changing the priority and saving.
New clutter reports omit saved Favorites from clutter analysis and state the
omitted count, while retaining accurate project-reference checks. Reopening an older
clutter review rechecks current indexed Favorites and removes protected rows
and stale marks. If that check fails, the review shows an error rather than
opening an unchecked list. Duplicate comparisons retain protected Favorites.
These changes are included in candidate 44d3ce2cbe03 above.

Category-move previews now show exact conflicting one-shot category tags to
remove and the new tag to add. The unchecked **Update conflicting category
tags** control must be approved before **Update tags and move** is enabled;
the engine independently rejects unapproved replacements. Only conflicting
category tags change; compatible categories, other tags and Favorites remain.
Type conflicts, special types, unsafe/inherited metadata, changed audio/tags and
transfer/recovery guards still block unsafe changes. Save failures after a
completed move remain explicit and interrupt the batch. Move undo restores
locations, not Live tag changes, which the preview and completion text explain.

The reported type-review sort failure could not be reproduced: actual heading
press/release tests sort every column in both directions across all result
batches while preserving selected sound identities. Sorting now returns to the
beginning and reports its column/direction, explicitly explaining when all
suggestions have the same value.

Validation: the full clutter safety suite ran 84 tests successfully (one skipped),
40 related review UI tests and 70 Favorites tests passed, including minimum-size layouts and
user-chosen priorities saved independently for one-shots and loops.
Pylance syntax checks passed for the changed production modules and tests.
The isolated source priority editor was visually checked at 640x500 with the
actual shared application theme; the instruction, dropdown and actions fit.
Automated dropdown-selection events verified independent user choices, save
failure/retry and cancellation. Those checks preceded this build.

Category/type follow-up validation: 85 sound/category/UI tests, 29 sample-type
tests and two shared-sort regression tests passed. Coverage includes explicit
approval and cancellation, preserving other tags/Favorites, late edits,
inherited-tag rejection, truthful post-move save failures and undo. The source
category preview was visually checked at 660x400 with the application theme;
full tag details and consent/action controls fit. Automated layouts cover
scaling 1.0, 1.5 and 2.0. Native synthetic checkbox actions did not visibly
toggle, so manual interaction acceptance is still pending; no personal-library
files were changed. The sample-type suite emitted Tk teardown diagnostics
despite passing assertions.
Syntax checks passed. Scoped whitespace checks are clean apart from the
previously documented extra EOF blank line in `gui_theme.py`, left unchanged.
The isolated preview fixture closed and its temporary app profile was removed.

## Previous Windows candidate: 6523e80ab2e3

The previously delivered unsigned working-tree candidate is the folder
`release_builds/candidate-f41ba1c3c00940e8ac2013e8e12f0176/dist/AbletonLibraryManager`.
Open `AbletonLibraryManager.exe` from that folder and keep `_internal` beside
the executable. Finish current work and close the old app before switching.
This is a testing candidate, not a published release.

- Source SHA-256: `6523e80ab2e3b0921c233d4563f0c1b4ce7b3891c01068ca4a965772e196c61f`
- Executable SHA-256: `06077b77935c04ab656548694e1afae9015f7a9a73bcf9d1e9012c6089222d9d`
- Build version: `2.2.0-rc.9`, with uncommitted source changes.

This includes the previous candidate's fixes plus:

- Expandable near/exact duplicate groups, complete-group pagination and mark
  summaries. Duplicate Category and repeated reason columns are removed;
  clutter retains its specific reason without Category.
- Optional folder, format and minimum/maximum-length filters in both reviews.
  Filtering preserves hidden marks, shows partial group counts and keeps
  unknown lengths visible with an explicit count.
- Specific category-move warnings distinguish conflicting Loop/One Shot tags,
  category tags and protected special types, with relevant recovery steps.
  Missing Loop/One Shot tags alone do not block moves. Comparisons currently
  separate loops and one-shots using their folders.
- Closing an unmarked completed Favorites review discards it; reopening starts
  a fresh automatic sound search with no old text filter. Marked reviews
  intentionally resume unfinished choices with an explicit message.
- Less crowded Favorites controls: one Search options button, optional Search
  again/Choose search words under More actions, and Select all beside Show.

Tag/sidecar ambiguity guards and operation ownership remain unchanged. The
reported ambiguous Bass-folder saves may still need tags assigned in Live and
a Library rescan; this candidate does not guess which sidecar to modify.
No personal-library metadata was modified.

Validation:

- Related source suites: 38 review UI tests, 80 sound-matching tests and
  70 Favorites tests passed.
- Complete bundled-production-code suite: 1,165 tests run successfully, six
  skipped, exercising 44 production modules extracted from the executable.
- Candidate and bundled metadata match; all 53 source-manifest file hashes
  match. Named private state, databases, logs and Live sidecars are excluded.
- Scoped whitespace checks passed. Minimum-size automated fixtures cover
  group/filter controls, detailed tag issues and Favorites layouts.

Extracted-code tests use host Python/Tcl/Tk, not native packaged interaction.
Tk teardown/pending-callback diagnostics occurred despite passing assertions.
The grouped source window was visually checked with the shared application
palette, but desktop interaction/resize checks were interrupted, and the final
follow-up visual fixture could not launch because the desktop was locked.
Native startup, full minimum-size interaction and Live/Serum/XO acceptance
remain pending. No alternate UI-launch route was used; the candidate was not
launched against the personal library. Earlier unrelated full-source fixture
failures below remain outstanding; this is not a full-source-suite pass.

## Previous Windows candidate: a0003daeeb76

The previously delivered unsigned working-tree candidate is the folder
`release_builds/candidate-fad64e235718441588c53159107ad2f1/dist/AbletonLibraryManager`.
Open `AbletonLibraryManager.exe` from that folder and keep `_internal` beside
the executable. Finish current work and close the old app before switching.
This is a testing candidate, not a published release.

- Source SHA-256: `a0003daeeb767154d3d784f39e3b194c05085116b41e07b2dce33a6cdffc24d9`
- Build version: `2.2.0-rc.9`, with uncommitted source changes.

Start here keeps the guides without navigation shortcuts; Library status
separates Sounds, Sorting rules, and Cleanup & backups. Category reviews omit
already-matching folders, including tentative guesses, while retaining
unresolved folders with matching Live tags. Duplicate review recommends near
matches and offers full-file exact-copy scanning as an explicit slower option.
Near-only review still reads bounded audio and uses saved fingerprints; it is
not an audio-free scan, and near matches are not automatically marked for removal.

Type-tag issue rows show a short summary without overlapping multiline text.
Full details distinguish audio suggestions from save validation and explain
the safe Live-tag/rescan route. The ambiguous-sidecar write guard is unchanged;
the reported Bass-folder saves may remain blocked until the intended tags are
assigned in Live and the app's Library is rescanned. No personal-library
metadata was modified during investigation.

Validation:

- Focused Home/category source tests: 89 passed.
- Focused duplicate/cleanup tests: 88 run successfully, one skipped.
- Combined related source tests: 268 run successfully, one skipped.
- Complete bundled-production-code suite: 1,158 tests run successfully, six
  skipped, exercising 44 production modules extracted from the executable.
- Initial packaged runs exposed two obsolete acceptance expectations and an
  intermittent synthetic Escape test without keyboard focus. Test fixtures now
  reflect the requested workflows and focus the priority dialog before Escape;
  the complete rerun passed without changing packaged production code.
- Candidate and bundled metadata match. Manifest files match the packaged
  source identity; named private state, databases, logs and Live sidecars are
  excluded from the package.
- Source UI fixtures were visually checked at minimum size and near a moved
  owner on a secondary monitor: Home groups, duplicate choices and readable
  tag issues. Related automated fixtures cover cancellation, progress and
  selection protection.

Extracted-code tests use host Python/Tcl/Tk; they do not certify native executable
startup or complete packaged interaction. The runner also emitted Tk teardown/
pending-callback diagnostics despite passing assertions. Native executable and
Live/Serum/XO acceptance remain pending. The new executable was not launched
against the personal library. Earlier unrelated full-source fixture failures
described below remain outstanding; this is not a full-source-suite pass.

## Previous Windows candidate: 7c54865baf30

The previous delivered unsigned working-tree candidate is the folder
`release_builds/candidate-c30b9cb875564daa9db5400d891d9f96/dist/AbletonLibraryManager`.
Open `AbletonLibraryManager.exe` from that folder and keep `_internal` beside
the executable. This is not a published release.

- Source SHA-256: `7c54865baf30424e26418a320c3b764ac6dfa4d315bfb8bb50411c5632228fe7`
- Build version: `2.2.0-rc.9`, with uncommitted source changes.

This candidate aligns default category-review eligibility with clutter's saved
uncertain/unclassified placement flags, including sounds already in ordinary
folders. Clutter and duplicate results provide direct tag editing and a
selected-sound placement review. Confirmed moves update the originating results;
remaining marks are preserved. Custom Windows dialogs now share native
minimize/maximize/restore behavior without discarding drafts or bypassing
operation ownership, approval or cancellation.

Validation:

- Focused sound/category, Favorites and handoff/layout source suites: 146 tests.
- Source release-window suite: 99 tests, one skipped.
- Complete bundled-production-code suite: 1,153 tests, six skipped, exercising
  44 production modules extracted from the executable.
- Automated fixtures verified category/type minimize, maximize and restore,
  selected tag/move-preview workflows, nested grab restoration and minimum
  clutter layouts at scaling 1.0, 1.5 and 2.0.
- Syntax checks passed for 18 changed Python files. The source identity at build time and
  candidate/bundled metadata match; named private state, databases, logs and
  library sidecars are excluded from the package.

Hands-on visual acceptance was blocked because the desktop was locked; no
attempt was made to unlock it or use another UI-launch route. The pristine
candidate was not launched against the personal library. Extracted-code tests
use host Python/Tcl/Tk and do not certify native executable startup, complete
packaged interaction or Live/Serum/XO acceptance.

The full source-suite attempt was not clean: the application-mount fixture's
fake Organize panel lacks methods added by earlier changes, and a separate
quarantine-folder test expects wording that the existing archive-folder prompt
does not use. The failed startup fixture left a Tk root that blocked a later
modal test; that modal test passed in isolation. These unrelated baseline
issues remain for validation maintenance/the ambiguity pass, not hidden by a
claim that the full source suite passed. Diff whitespace checks also report
pre-existing extra EOF blank lines in the theme and Library modules.

## Previous Windows candidate: bd3281c913e4

The previous delivered unsigned working-tree candidate is the folder
`release_builds/candidate-28c790b088be4ab59886fa90c510f68b/dist/AbletonLibraryManager`.
Open `AbletonLibraryManager.exe` from that folder and keep `_internal` beside
the executable. This is not a published release.

- Source SHA-256: `bd3281c913e4b0f62147e0763c03b30cedad97a8dfd9b362f957853d828f0d90`
- Build version: `2.2.0-rc.9`, with uncommitted source changes.

This candidate includes editable clutter/duplicate review priorities before
running reports, a highlighted priority row in results, simplified clutter
entry/report choices, aligned review action buttons and a persistent
large-library warning independent of the backup checkbox.

Prior verification: the complete bundled-production-code suite ran 1,148 tests
successfully (six skipped), exercising 44 production modules. Focused source
regressions and minimum-layout/native fixture checks also passed. Candidate
and bundled build metadata matched, and package private-data exclusion was
checked. These are prior results, not a new test run for this documentation
update. Native fixture checks and extracted-code tests do not certify complete
interaction workflows in the final executable or in Live, Serum or XO.

## Next release: pending stabilization

Next-release work is tentatively paused until December 1, 2026; this is not a
release-date commitment. The November 25 read-only audit recommends visible
unexpected-error reporting, an application-wide text/ambiguity pass, truthful
packaged build identification and exact-package workflow/integration acceptance.
These follow-ups are not implemented in the candidate above.

The older "Latest" entry is retained below as build history; this update corrects
the documented candidate pointer, not the runtime build-identification failure.
Keep remaining manual acceptance, platform and signing/distribution boundaries
explicit. Do not add variety scoring or other new features to this stabilization
scope. See [ROADMAP.md](ROADMAP.md) for the prioritized work and
[RELEASE-ACCEPTANCE.md](RELEASE-ACCEPTANCE.md) for acceptance procedures.

## Earlier Windows candidate: 298f2a43fbed

The unsigned working-tree review ZIP is
`release_builds/Windows-2026-11-25-298f2a43fbed/AbletonLibraryManager-Windows.zip`.
Extract the whole archive and open `AbletonLibraryManager/AbletonLibraryManager.exe`;
keep its `_internal` folder. This is not a published release.

- Source SHA-256: `298f2a43fbed8ecb5ef05e9d76e401d5c863f502cdbcac2a17de38561f15c22a`
- Executable SHA-256: `ce12021ceb7009417334971086e86b30cd4c3b44ac91185d72d2275774993249`
- ZIP SHA-256: `c5c2f087bd666b8a0244499e4f1caaf06ff7ec8de0e5c66eba28fd2311c76ca`
- Build version: `2.2.0-rc.9`, with uncommitted source changes.

This candidate adds Refine's near-duplicate review, removes XO's repeat
omission option, and includes the updated review filters, suggestion clearing,
and Find sounds to keep layout. Similar sounds require explicit review;
approved removals move to recoverable cold storage rather than being deleted.

Validation: 120 source rules/matching/XO tests passed (one skipped), as did
170 source analysis/cleanup tests (one skipped) and five focused Refine/XO
UI tests. Against bundled production code, 120 rules/matching/XO tests
passed (one skipped), plus 12 focused UI tests. All 100 ZIP files matched
the candidate by SHA-256, CRCs passed, and the archive had no named private
configuration, database, or log files.

Native startup and hands-on visual checks remain unverified. Bundled-code
tests use host Python and Tcl/Tk, not the native executable. Some modal
reviews support maximize/restore but not minimize; this remains open.
macOS, Live integration, signing, distribution and full release acceptance
also remain open.

## Previous Windows candidate

The earlier unsigned review candidate is
`release_builds/Windows-2026-11-25-475afd248bb9/AbletonLibraryManager-Windows.zip`.
Extract the whole archive, then open
`AbletonLibraryManager/AbletonLibraryManager.exe`; keep its `_internal` folder.
It retains version `2.2.0-rc.9`, distinguished by source identity:

- Source SHA-256: `475afd248bb9b5f11fc49412010541a7bd5d42d68e3db251f68864e2dda39d2f`
- Executable SHA-256: `4fd1626176b91827a89602d0021f9c3a086b9e381eba32838181fdb3446f2b63`
- ZIP SHA-256: `104c530e27e5bb574213eee60f04786a505ad43d8f555702c4e6a6bea005c033`

Includes audio-first Import/Organize, clearer Refine choices and read-only
preview progress, shared analysis reuse and faster selected-tag previews,
consistent Needs review folders, unresolved-focused category review,
role-only loop recommendations, improved shallow Serum preset routing and
conservative clutter listening priorities. Favorites, explicit approval,
transfer verification, cancellation, recovery and undo remain in place.

Validation:

- Complete source suite: 1,263 tests, six skipped.
- Packaged-code suite: 1,116 tests, six skipped; 43 production modules loaded
  from the executable, including the loop-layout workflow.
- All 100 archive files matched the candidate by SHA-256; archive CRCs passed.
  Checked for private configuration, databases, logs and other runtime files.
- Generated-fixture timings for 250 selected sounds with shared metadata:
  tag-and-move preview 40.006 to 0.824 seconds; tag-only 39.275 to 0.558 seconds.
  These are preview-preparation measurements, not real-library or save/move
  throughput guarantees. Full content verification is retained.

Native executable startup and hands-on visual acceptance of this candidate
remain unverified. Packaged-code tests use host Python and Tcl/Tk; they do not
prove that embedded Tcl 9 starts correctly. Do not treat this candidate as a
published or fully accepted release. Live/Serum integration acceptance and
other platform limitations below remain open.

## Earlier working-tree review build

The current work is **not the published rc.9** and is not a final release.
A fresh unsigned Windows candidate is at
`release_builds/candidate-49930dfe9bb74b0591dc400fd1200368/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`fcd26211e4be1dfb3006db509ae042efa01e0d7a68adbcb3b1b17e5974d5a494`;
its executable SHA-256 is
`160fb28e930e27cc05a8573d1248402ca76945e3f161d7de05c5a4c8429d7a58`.
Discovery filters reuse loaded choices until library data changes, and advanced
options are hidden until requested. Focused Library, discovery, and release
tests against bundled production code passed: 193 passed and one POSIX-only
test was skipped. The named private/runtime files were absent. These fixtures
used host Python and Tcl/Tk, not the native executable; the source fingerprint
matched the candidate.

The revised dialog still needs a native visual check, including its expanded
options at minimum size. The native executable was not launched against the
real user profile. Live parity and other platform limitations remain open.

## Previous working-tree review build

An earlier unsigned Windows candidate is at
`release_builds/candidate-653ef9638ec3472cb307c3ef26d88535/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`8658c5c896211f69855fd4e8df6066f8c814ae3394c59084d9442ac211a33606`;
its executable SHA-256 is
`cdc78a532a37ce7cace97ae9e2ff93591e4c2c92a022a29a1109d61e68453831`.
Focused discovery, Library, and release tests against bundled production code
passed: 174 passed and one POSIX-only test was skipped. The named private/runtime
files were absent. These fixtures used host Python and Tcl/Tk, not the native
executable. The current source fingerprint matched the candidate.

The discovery and related-sounds screens still need a native visual check,
including minimum-size behavior. No isolated native app session was available
for this candidate, so it was not launched against the real user profile.
The Live parity and platform limitations below remain open.

## Previous working-tree review build

An earlier unsigned Windows candidate is at
`release_builds/candidate-7a7c7ba14bda43eaa9b4edef822905f4/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`521c45c93526a50d90b858ca35a3dfcdd7b4123c010dcc664dd98fb26bb0c8af`;
its executable SHA-256 is
`61394c7efa81986d61378b5ad60f8f8253016bb5aae49576b4f8b2a7431b0042`.
Focused tests against bundled production code passed: 246 passed and one
POSIX-only test was skipped. The named private/runtime files were absent.
The tests used host Python and Tcl/Tk. A user launched a copy of the native
candidate in a separate Windows account; all 89 copied bundle files matched
the candidate by SHA-256. On disposable sounds, the user added and removed a
manual tag and hid an automatic tag through the packaged editor. Sidecar
reads confirmed the writes, and Live 12.4.7 showed the manual addition and
the automatic tag unchecked after reopening. Adding the automatic tag back
cleared the hidden decision and created a manual assignment; Live showed it
checked after reopening.

The README was updated after this build to record those checks, so the current
working-tree source fingerprint differs and that candidate's bundled README
predates that update.

These are focused, user-operated checks, not full Live tag parity or complete
native acceptance. Inherited tag editing and general conflicting-sidecar
precedence remain unresolved; broader packaged workflows, native resize and
upgrade, macOS, signing, and distribution checks remain open.

## Earlier working-tree review builds

A newer unsigned Windows review candidate is at
`release_builds/candidate-f79af21441744772b704bf7b35499c86/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`8658feaa919f17c2da34146fb1807f24b9a495aed49460df53debf55952ca7da`;
its executable SHA-256 is
`b1aabd0f51823010dc704c0b92632ab0ee443afc50fd9daa8c8852b2a359d142`.
Exclusions display consistently in lowercase while retaining their saved
spelling. Case variants are grouped, and matching now ignores capitalization
in indexing, loop and one-shot suggestions, and XO scans.

On Windows, 11 focused source tests and 11 bundled-code tests passed,
covering display, duplicate handling, removal, save failure, protected files,
case-insensitive scans, and generated-loop exceptions. A copied executable
reached input-idle on an isolated desktop and was then terminated; clean
shutdown was not verified. Source identity matched, and named private/runtime
files were absent. Full regression, hands-on visual and Live checks, macOS,
signing, native resize/upgrade, and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-6163a644e61c4ade9cd26e2a25155440/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`7ff8520846291fc1cfd4ee167c92354bade2f747952c937ff90d8a9476910038`;
its executable SHA-256 is
`6d74f626141d2b84de922d3312954199035d97510dcb574d6aaf3e2187355ca5`.
It removes the two guide illustrations and prevents nested pages from
restoring focus to hidden controls. Windows' keyboard-focus indicator
remains visible on a button when it actually has focus.

On Windows, 12 focused source tests and six bundled-code tests passed,
covering the guide, minimum layout, focus, keyboard navigation, and build
identity. A copied executable reached input-idle on an isolated desktop and
was then terminated; clean shutdown was not verified. The source hash matched,
and the removed images and named private/runtime files were absent.
Full regression, hands-on visual and Live checks, macOS, signing, native
resize/upgrade, and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-0265817115014e0bac306122f7c0010b/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`818ff75ad59ac9115e2ef1d93f0a4259f4ec993f1f2e02bdd448a03a04fe46ea`;
its executable SHA-256 is
`ffa7b91f5353208e506d021faf42681f64ea4122556935017d48af7c02aa637f`.
It makes Favorite actions purple and aligns primary actions across Library
and Rules. In One-shots, the highlight shifts from Refresh suggestions to
Use this suggestion when a suggestion is selected.

On Windows, 14 focused source tests and nine bundled-code tests passed,
covering Favorite review workflows, Rules selection and busy states, and
minimum layouts. A copied executable remained running and reached input-idle
on an isolated desktop; it was then terminated, so clean shutdown was not
verified. Source and illustration hashes matched the package, and named
private and runtime files were absent. A full bundled regression was not
repeated; the earlier intermittent Tk teardown and Organize layout failures
remain unresolved. Hands-on visual and Live checks, macOS, signing, native
resize/upgrade, and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-210c63f83f574d28a9ba6ffb0569cfa7/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`4fd1eae33e2b7e6716abe894d564b76c47abe410e70d8e37eac8cc8c28e32f58`;
its executable SHA-256 is
`8633b9d47c4b72ade95d95738e0f5d5999cf009f198696143c85927772ee3094`.
It removes the Prior decision column from clutter review while retaining
older saved decisions and their safeguards.

On Windows, 11 focused source tests and seven bundled-code tests passed,
covering sorting, paging, minimum layouts, legacy decisions and the Keep
override warning. A copied executable remained running and reached
input-idle on an isolated desktop; it was then terminated, so clean shutdown
was not verified. Source and illustration hashes matched the package, and
named private and runtime files were absent. A full bundled regression was
not repeated; the earlier intermittent Tk teardown and Organize layout
failures remain unresolved. Hands-on Live, macOS, signing, native resize/upgrade,
and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-cdd82a6ca25c4094bfb1dbb5929affd3/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`df98c6d650671ca94a2542bafc2a954ec9190e75d6218d2ae8693d0528969465`;
its executable SHA-256 is
`2afb00338eec3ba767e7bfcac9ca2db3169b996df3aa2d56a31d8585fc683c00`.
It makes sound-example removals undoable while settings are open, adds an
examples-list Cancel action, and clarifies saving and discarding settings.

On Windows, seven focused source tests and five bundled-code tests passed,
covering saved and newly added examples, undo, discard, save failure, and
minimum-size layout. A copied executable remained running and reached
input-idle on an isolated desktop; it was then terminated, so clean shutdown
was not verified. Source and illustration hashes matched the package, and
named private and runtime files were absent. A full bundled regression was
not repeated; the earlier intermittent Tk teardown and Organize layout
failures remain unresolved. Hands-on Live, macOS, signing, native resize/upgrade,
and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-6a5081a9f9754f66a057ba77b18ac959/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`c14a4c2a88e8b5a64168b6887338292a105ceabc699089eb7309a198d79057d1`;
its executable SHA-256 is
`8a7cf485b0d2a474f660b9d2ea3a866deaa2544ad9842030a92b2206546b2fc1`.
It adds a save-and-open-report handoff from sound examples and updates the
getting-started guide and reference. Two original workflow illustrations
are included in the guide; they are not screenshots.

On Windows, 11 focused source tests and five bundled-code tests passed,
covering guide rendering, missing images, minimum guide size, build identity,
the example handoff, and retention of failed archive items. The copied native executable
remained running and reached input-idle on an isolated desktop; it was then
terminated, so clean shutdown was not verified. The source and illustration
hashes matched the package, and named private and runtime files were absent.
A full bundled regression was not repeated; the previously observed
intermittent Tk teardown and Organize layout failures remain unresolved.
Hands-on Live, macOS, signing, native resize/upgrade, and distribution-archive
acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-884ee93e76a3446d91c8635d70426d2d/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`b69891eeddc81a9b923de26d430d188d1125886e2da08b7f3e160a1e5b878969`;
its executable SHA-256 is
`1861baa7ba75015d901d5395818adea0f665915a78a6ffcdd4ca35d6534d60e6`.
It removes the two clutter-report cold-storage shortcuts in favor of reviewing
marked choices, and explains that archive review chooses a cold-storage folder.
The Library's selected-sound cold-storage action remains available.

On Windows, 11 focused source tests and nine bundled-code tests passed,
covering both review workflows, partial moves, protected sounds, and minimum
window layouts. A copied executable started, responded, and exited cleanly on
an isolated desktop. Source identity matched the working tree at validation; inspection found
no named private roadmap or runtime files. A full bundled regression was not
repeated; the previously observed intermittent Tk teardown and Organize layout
failures remain unresolved. Hands-on Live, macOS, signing, native resize/upgrade,
and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-270c8ca7933541b5983001367712ff9b/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`fc8c0851230fbc3d246c5f5a2869bc63291b5f8cd49df818ba7d818705e08acb`;
its executable SHA-256 is
`3f7fa008063103ddd7371ae4abbeea9974e4b44e4403d69b2f4d71afed78eaea`.
It adds clear comma-separated extra-word search instructions, and hides the
shared length-check button after a complete check while retaining stop and retry.
It also includes the review and editable-list improvements described below.

On Windows, 12 focused source tests passed before the final wording adjustment;
three affected tests passed afterward. Eleven focused bundled-code tests passed.
A copied executable started, responded, and exited cleanly on an isolated
desktop. The source identity matches the working tree; inspection found no
named private roadmap or runtime files. A separate source test run encountered
the previously observed intermittent Tk teardown/background-worker failure.
A full bundled regression was not repeated; the earlier intermittent Organize
window-layout failure remains unresolved. Hands-on Live, macOS, signing,
native resize/upgrade, and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-6fc12631a8c94607bcc59c33ee31cf02/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`1d34ca41ff494c39bddc07e92c56486f22d76f665c46de2f74fd35f8b9663f97`;
its executable SHA-256 is
`437512d5d6cbab6b0baeddd32cb9210eb753b91cd03d8f6adaa4cf322ec684e2`.
It removes temporary hiding and the Favorites-wide mark and clear actions,
adds page-scoped Ctrl+A/Command+A selection to both reviews, and makes the
editable word lists explicit. Favorites, archive preview and recovery remain.

On Windows, 53 focused source tests passed before the final word-list wording;
10 relevant source tests passed afterward, including editor and review layouts
at multiple scales. Ten focused bundled-code tests passed. A copied executable
started, responded, and exited cleanly on an isolated desktop. The source
identity matches the working tree; inspection found no named private roadmap
or runtime files. A separate bundled test run encountered the previously
observed intermittent Tk teardown/background-worker failure. A full bundled
regression was not repeated; the earlier intermittent Organize window-layout
failure remains unresolved. Hands-on Live, macOS, signing, native resize/upgrade,
and distribution-archive acceptance remain open.

A previous unsigned Windows review candidate is at
`release_builds/candidate-c6215893491046c98b19ce072dbd3201/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`9d1655f3b9237e3d158d23ac903b3d59b11bae43af2a56e0bd27b84d07e4df2d`;
its executable SHA-256 is
`efcf11bf3a6d30721d1d93714a462d7920728e9ad809836271a8a0cb836fe026`.
Clutter review keeps Favorite, clutter, and review choices prominent while
grouping file location, temporary hiding, decision history, and tips under
More actions, consistent with Favorites suggestions. Undo hide and moved-word
review remain visible when relevant.

On Windows, 11 focused source tests and seven bundled-code tests passed,
covering both review workflows, recovery, and minimum-window layouts. A copy
of the native executable started, responded, and exited cleanly on an isolated
desktop. The source identity matches the working tree; inspection found no
named private roadmap or runtime files. A full bundled regression was not
repeated for this candidate; the earlier intermittent Organize window-layout
failure remains unresolved. Hands-on Live, macOS, signing, native resize/upgrade,
and distribution-archive acceptance remain open.

A newer unsigned Windows review candidate is at
`release_builds/candidate-bdf55b39b2dc4a6db73e070dd32cea0a/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`99e3a843553c2da2f2fe425b5ccc18066998d207a8705ee34761ccafb09aba4f`;
its executable SHA-256 is
`46b22ea42d374444e848e8ff630e2240865e8d9cb91ed0d7cfe3d1ab1098ea21`.
It places clearly labeled starting suggestions at the top of the filter editor,
before saved filters and inputs; the examples do not add filters automatically.

On Windows, focused source and bundled-code workflow and minimum-layout tests
passed. A copy of the native executable started, responded, and exited cleanly
on an isolated desktop. The source identity matches the working tree; inspection
found no named private roadmap or runtime files. A full bundled regression was
not repeated for this candidate; the earlier intermittent Organize window-layout
failure remains unresolved. Hands-on Live, macOS, signing, native resize/upgrade,
and distribution-archive acceptance remain open.

A newer unsigned Windows review candidate is at
`release_builds/candidate-afe94649591d4d23869675529ddd437d/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`f43f34cd131fcf6d8a2b23d97702aeec5f9116e98deb654c313ee95d74a6c903`;
its executable SHA-256 is
`cd717a666394cd49c3b72ae96f44a3a1fea6a0f65fb0ec1f06c870d5db504262`.
It makes the combined filter editor easier to find, adds optional starting
examples and clearer action colors, and removes playlist-based profile drafting.
Existing profiles and the review-only behavior are preserved.

On Windows, 101 related source tests ran with one skip before the final
layout adjustments; the affected source workflows were rechecked afterward.
Six focused bundled-code workflow and minimum-layout tests passed. A copy of
the native executable started, responded, and exited cleanly on an isolated
desktop. The source identity matches the working tree; inspection found no
named private roadmap or runtime files. A full bundled regression was not
repeated for this candidate; the previous candidate's intermittent Organize
window-layout failure remains unresolved. Hands-on Live, macOS, signing,
native resize/upgrade, and distribution-archive acceptance remain open.

A newer unsigned Windows review candidate is at
`release_builds/candidate-d68509fdfdf64cd0a5c3dbe2ddb6ee7e/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`fade2a1355a0a285aeb72c6c362fdf1ba83581eb9f8e37d16c78fb0f8d0ec4ca`;
its executable SHA-256 is
`85aeeb3f3e4c5d0eb95bde227dad0ae0c57393c8b86afefd842195952763de0f`.
It adds configurable, review-only clutter rules combining words, length,
BPM, key, and an estimated quiet percentage. No rule is enabled by default.
Matches must be explicitly selected for cold storage unless independently
confirmed as exact duplicates; Favorites remain protected.

On Windows, 189 related source tests ran with one skip, and 43 Favorites tests
passed separately. The bundled-code run had one Organize window-layout failure
among 858 tests, with six skips. That layout test then passed five consecutive
times against both this candidate and the preceding one, but had also failed
on an earlier individual retry; its intermittent behavior remains unresolved.
The custom-rule editor test passed separately against bundled code. A copy of
the native executable started, responded, and exited cleanly on an isolated
desktop. The source identity matches the working tree; inspection found no
named private roadmap or runtime files. Intermittent Tcl teardown warnings were
also observed. Hands-on Live, macOS, signing, native resize/upgrade, and
distribution-archive acceptance remain open.

A separate unsigned Windows review candidate is at
`release_builds/candidate-a46e41a1d23f4f57a4795cc25e4356bb/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`b89ca916c85e5f7237a3645266755be9a3b9025387b02e88744c02a9482e3ef5`;
its executable SHA-256 is
`7d1e409de871986d031d42919fe81689c4582a7b48dc20a0d768a28eb33efd10`.
It keeps the visible list position when Favorite or clutter choices are
updated, including when a sorted clutter list changes order.

On Windows, 123 related source tests and 849 bundled-code tests passed, with
six bundled skips. A copy of the native executable started, responded, and
exited cleanly on an isolated desktop. Its source identity matches the working
tree; inspection found no named private roadmap or runtime files. Hands-on
Live, macOS, signing, native resize/upgrade, and distribution-archive
acceptance remain open.

A separate unsigned Windows review candidate is at
`release_builds/candidate-e1ba542226874b2cac85433ee7c8d9d2/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`59d5dea66980d328ae25e17ec0609d6d9262d977714bfdb049acd502110edef7`;
its executable SHA-256 is
`9b1776cb1d6605ce90187d0b29ad8df31cf6be5bafc164605fc8e3cca9b98143`.
It adds a file-location action and better column sizing in clutter review,
cleans up Refine samples, and removes the duplicate archive-review step
from Favorite suggestions. Existing separately marked clutter remains
outside that handoff's archive preview.

On Windows, 847 bundled-code tests passed with six skips. A copy of the
native executable started, responded, and exited cleanly on an isolated
desktop. Its source identity matches the working tree; inspection found no
named private roadmap or runtime files. Hands-on Live, macOS, signing,
native resize/upgrade, and distribution-archive acceptance remain open.

A separate unsigned Windows review candidate is at
`release_builds/candidate-1aa43227358c44d5b0b2d2d9721e6a97/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`5b37d7a565a6ade61dee094ec08ce662a11749365b5ce0c7c5eb1d6203b09164`;
its executable SHA-256 is
`6f4f187062c7575cf74d028ed0c505dc746431ce67501d9abc1bede75b98a458`.
It adds background-cached, sortable sound lengths in Library, Favorite
suggestions, and clutter review; green progress indicators; shorter,
wrapping playback messages; compact shared dialogs; and consistent Refine
action layouts.

On Windows, 843 bundled-code tests passed with six skips, and 264 related
source tests passed with one skip. A copy of the native executable started,
responded and exited cleanly on an isolated desktop; its source identity
matches the working tree, and inspection found no named private roadmap or
runtime files. The known intermittent Tcl teardown warning appeared during
the source suite. Hands-on Live, macOS, signing, native resize/upgrade, and
distribution-archive acceptance remain open.

## Previous working-tree review build

A separate unsigned Windows review candidate is at
`release_builds/candidate-59cab256af7d418eb0117dff45e081b4/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`2274e81f8500d19fd6efbbec95c8a11458c80433689156a1a59696f944d2a544`;
its executable SHA-256 is
`ada87c9c425df985b4852fa5dc32b9d210b27e46e1cb287c1ff031bf60552934`.
It adds direct Favorite search-word editing and staged Favorite/clutter choices
with separate approval and archive preview, plus the latest review layout.
The report's confirmed exact duplicates are preselected; other clues require
explicit marking.

On Windows, 836 bundled-code tests passed with six skips. The isolated native
executable passed startup, responsiveness, build identity and clean exit;
package inspection found no named private roadmap or runtime files. Focused
source suites also passed, including mixed choices, cancellation, partial
archive, Favorite protection, cross-page selection and high-DPI layouts.
The known intermittent Tcl teardown warning remains unresolved. Hands-on Live,
native upgrade and resize, signing, and distribution-archive checks remain open.

The previous candidate is at
`release_builds/candidate-a89cde5a0297415b930d53a0f22b6655/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`63d270db6e8b4c4a9e6cc856e8eac0d77cd8f591ad38accd5102e532ac887767`;
its executable SHA-256 is
`0c903639283be3ec02b48f781f9fe112edf24f226ae2527f3059a8bd66ea2e78`.
It adds manual playback and clickable checks to Favorites suggestions,
automatic refresh after editing search words, purple selection highlights,
and removes the sampled-waveform text overlay.

On Windows, 832 bundled-code tests passed with six skips. The isolated native
executable passed startup, build identity, responsiveness, and graceful-close
checks; package inspection found no named private runtime files. A known Tcl
interpreter teardown warning recurred in the bundled-code run. Hands-on Live,
native upgrade and resize, signing, and distribution-archive checks remain open.

The previous candidate is at
`release_builds/candidate-85c9c850a84241368085681b6422ff2f/dist/AbletonLibraryManager`.
Its embedded source SHA-256 is
`f2aa970626c9c8b2d121bfbdbfc32ca7228a2bcb9424479855a8189d47fe8423`;
its executable SHA-256 is
`119d549cbb55d00add25601925471158c9a35bc5ce7a5a4889a5eb179708772e`.
It includes the repeated-folder repair UI, Favorites and Library autoplay,
the Favorites-to-clutter review handoff, automatic auditioning in clutter
review, direct review actions, neutral Stop buttons with a square symbol,
and waveform previews. The cause of the reported inaudible WAVs is not yet
verified; waveform visibility does not prove playback is audible.

For that previous candidate, 826 bundled-code tests passed with six skips, and 236 focused
source tests passed, including review workflows and minimum-window layouts.
The native executable passed isolated fresh startup, build identity,
responsiveness, and graceful-close checks. These do not replace hands-on Live
acceptance, native upgrade and resize checks, or distribution-archive checks.

For the previous `candidate-b715afd3ba334a7aa695a5abebcd3c64`, 825 bundled-code
tests passed with six skips, and 220 focused
source tests passed, including review workflows and minimum-window layouts.
The native executable passed isolated fresh startup, build identity,
responsiveness, and graceful-close checks. These do not replace hands-on Live
acceptance, native upgrade and resize checks, or distribution-archive checks.

For the previous `candidate-3bf934916c1a4147a898ce90c588842b`, 818
bundled-code tests passed with six skips, including the guide's
first ZIP Copy/Preview workflow and the indexed-read and Refine layout checks.
These use host Python/Tk with bundled application code; they do not prove
physical input or Live acceptance. The native executable passed isolated fresh
startup, build identity, responsiveness, fixture state and graceful-close
checks on a non-visible desktop. The standard native smoke's window-title
check could not read the title on that desktop, so native upgrade, resizing
and distribution-archive checks have not been verified for this candidate.
The prior candidate `candidate-fbf4992873e94f479d4ef7312e9e7e24` passed
isolated native fresh/upgrade startup, responsiveness, profile preservation
and graceful-close checks, but lacks the latest Refine-only controls.

An earlier bundled run timed out during preset routing after Tk cross-thread
deallocation warnings, then produced cascading busy-job failures. Later full
runs passed; the current focused source run still reported a Tcl interpreter
teardown warning. A focused 62-test investigation passed without reproducing
off-main-thread variable deallocation; its cause remains unresolved.

Current-source native macOS validation on both supported architectures,
hands-on Live workflows, final illustrated screenshots, trusted signing and
downloaded-package checks remain release gates. Do not publish this candidate
as a validated final release.

## Published cross-platform release candidate

**v2.2.0-rc.9 is published as an unsigned prerelease:**
[downloads](https://github.com/grantdempsey/ableton-library-manager/releases/tag/v2.2.0-rc.9).
The public release and all five uploaded assets were verified on November 13,
2026: Windows, macOS arm64 and macOS x86_64 ZIPs, SHA256SUMS.txt, and the
acceptance guide. The checksum file matches GitHub's published archive digests.

- Tagged commit: `de81d17159ffa343efe0bcb82a95ad2ca9b2d9fd`.
- [Release CI run 43373222115](https://github.com/grantdempsey/ableton-library-manager/actions/runs/43373222115)
  passed every job, including Windows Python 3.11/3.14 source tests, both macOS
  source/native/bundled/startup/archive jobs, Windows packaged/native/archive
  checks and synthetic evidence upload, and the final publisher.
- Publication completed at 05:45 UTC. The publisher verified original checksums
  and matching clean commit/version/source identity before publishing.
- Windows ZIP SHA-256:
  `883875d1b0a0daa1146e836cdf2494eda9e19171b800546b4e26856aad344650`.
- macOS arm64 ZIP SHA-256:
  `f41b1a387e7210baf2d08c297ba853d644c79cafd7dde99aa519cee46161f5b0`.
- macOS x86_64 ZIP SHA-256:
  `b3e48bcbdb0df4a407c8ef9772e581dd70d4c91c4218e27f705c590f13e86c8e`.

The published release tag and packaged source remain unchanged. Earlier local
packages described below do not contain the current menu and Serum changes.
No personal presets were moved or copied during release preparation.

The tag-triggered
`release-candidate.yml` workflow calls Windows and both macOS architecture
validation workflows before creating an unsigned GitHub prerelease. Windows
tests Python 3.11 and 3.14; packaging uses Python 3.14.

Publication requires all archives to identify the same clean tagged commit,
version and source hash. Source files use LF checkout endings on every platform
so byte-level build identity is comparable. Release notes and manual acceptance
instructions accompany the candidate. The tagged CI run passed; historical
local build evidence below is not substituted for it.

Hands-on third-party acceptance, high-DPI/native interactions and trusted signing
remain unverified and are explicitly disclosed rather than claimed passed.

## Candidate preparation history

The pending statuses below describe earlier attempts, not the published rc.9.
The first rc.1 run was blocked by source test failures; nothing was published.
The follow-up uses physical temporary directories on CI, fixes XO alias
containment, and makes UI fixture assertions respect mapped widgets and actual
window growth. Linked-path refusal remains unchanged. The failed tag is retained
rather than rewritten.
The rc.2 run cleared the path-related Windows failures but remained blocked by
a second screen-height assertion and native Cocoa menu tracking. The rc.3
fixture compares restored Activity size with its observed expanded size.
Menu ownership/repair commands are tested on all platforms; native Cocoa posting
is explicitly manual acceptance rather than a timer-driven automation claim.
The rc.3 run remained blocked by Windows 3.11 Tk interpreter teardown and
macOS fixture/guard failures; its tag is retained and no release was created.
The rc.4 follow-up uses a regular click-triggered More tools popup and updates
menu entry states only when they change. Native Windows posting remains stable
for the regression's observation interval. Fixtures now release destroyed Tk
roots before main-thread collection, wait for available window geometry and
enabled Cancel controls, isolate XO destinations, and use host-native paths.
XO still refuses linked destinations; dedicated-home refusal is checked first.
Destination folder conflicts are reported before metadata reads.
Final cross-platform validation and publication are still pending.
The rc.4 Windows Python 3.11 source job passed. Both macOS source suites reached
660 cases with only the same XO fixture error: the test patched the default
helper rather than the already-initialized destination constant. The rc.5
fixture patches the actual entry default to a separate temporary output root,
outside the library; production linked-path/overlap guards remain unchanged.
The rc.4 tag is retained and publication stays gated on all platform jobs.
The rc.4 Windows Python 3.14 run completed all source tests but exceeded the
40-file collision fixture's arbitrary 10-second completion bound. The rc.6
stress case allows 30 seconds without reducing any destination, byte, or
source-preservation checks; smaller cases retain their original bound. Timed-out
fixture workers are cancelled/joined before cleanup. The unchanged stress case
passed with serialized 0.3-second-per-file latency in 12.98 seconds.
Both rc.5 macOS source suites passed; arm64 native build also passed. Native
package/bundled/download validation and the final rc.6 gates remain pending.
The follow-up rc.7 fixtures wait for Cancel to be both mapped and enabled before
clicking, covering the intermittent source/bundled macOS timing failure. The
20-file tagged Move/Undo stress case also receives a bounded 30-second transfer
allowance after Windows exceeded its former five-second wait; all metadata,
file-preservation, and undo assertions remain. Final publication is still pending.
The rc.7 Windows 3.11 source job passed again. Windows 3.14 completed 660 cases
with only the separate 21-file learned-rule Move fixture exceeding ten seconds.
The rc.8 fixture uses the same bounded 30-second stress allowance, joins the
worker before restoring shared settings, and cleans its temporary profile.
No production transfer behavior or file-count assertion is weakened.
The rc.8 run passed all Windows 3.11/3.14 source tests, both macOS source/native/
bundled/startup/archive gates, and Windows build/bundled/native/archive checks.
Publication was blocked only when upload-artifact excluded the hidden
`.ci-evidence` directory. The rc.9 workflow explicitly includes hidden files for
that narrowly scoped synthetic evidence upload; missing evidence still fails.
All release/archive identity and checksum gates remain required.

## Candidate scope

The expanded release candidate includes preview-first Import/Organize with
complete JSON exports and pre-write revalidation, shared active-library state,
History / Recovery, serialized library jobs, transfer recovery, conservative
log/build retention, build identity and Windows CI configuration.

The current UI refinement keeps Organize's Preview plan and Apply plan adjacent,
separates backup settings, shows operation controls only during work, and groups
export/repair under More tools. The global library and history controls are no
longer duplicated there. Home, Library, Advanced, Skip Folders, Rules and
Integrations have received the approved clarity pass. The November 12 follow-up
fixes More tools menu posting, lets Organize's Activity area grow vertically, and
reserves space for the global status strip at default and minimum window sizes.
The Options.txt inspection message uses that shared strip; it is not an
Organize operation.

The current untagged follow-up adds read-only bloat/library audits, `.alp`
embedded Live Set scanning, explicitly selected external `.als` project-folder
scanning, a read-only loop role/use report, and role-first routing for new
configurations. Existing saved layouts are preserved until changed;
reorganizing generated loop folders still requires review and explicit
application of Organize's preview. Local Windows source validation passed all
712 tests with four skipped, and `git diff --check` passed. This does not update
or validate the published rc.9 assets: the follow-up has not been packaged or
validated on macOS, with a bundled build, or through hands-on Live/Serum/XO
acceptance.

Serum User presets now use `Presets/User/<Type>/<Pack>/...` for ordinary imports,
complete resource copies, and existing User presets. Recognized native header
tags, explicit type folders, and filename labels determine type; conflicting or
unknown labels remain Unsorted. Pack hierarchy is preserved, with uppercase
provider prefixes or `Loose Presets` as the fallback. Factory/non-preset
resources and preset bytes are unchanged. Existing presets use normal reviewed
Move/Undo; full resources remain copy-only. New planned file/file and file/folder
collisions are refused before copies. Rescan Serum after external changes.

XO preserves existing one-shot categories and uses the shared library names for
uncategorized keyword fallback. This prevents separate 808/cymbal and other
fallback aliases. The builder now replaces unchanged app-managed output only
after a complete successful build, removing outdated groups. Failed/cancelled
builds preserve previous output. Adopting an older unmarked output folder
requires confirmation and retains its original contents in a sibling backup.
Externally modified managed output is refused rather than silently deleted.
Destination verification now runs off the UI thread. The dialog shows phase,
file/byte progress, with Cancel until publication starts.
Per-job verified hashes are reused only while file identity/change time matches;
incomplete staging cleanup does not reread all audio.
The default on Windows/macOS is `~/XO Samples for Filters`: a dedicated folder
outside the library and normally outside cloud sync. Hard links share contents;
originals are not moved.
Confirmation buttons now size to their labels rather than a fixed character
width, preventing the XO adoption action from clipping. Elapsed time has been
removed from XO status; phase/file/byte feedback and Cancel remain.

## Validation and packaging

The last validated local unsigned Windows review candidate is
`release_builds/windows-20261112-dialog-buttons/AbletonLibraryManager`.
Launch `AbletonLibraryManager.exe` from that folder; keep `_internal` beside it.
The matching `AbletonLibraryManager-windows-20261112-dialog-buttons.zip`, build
identity, checksums and validation evidence are in the same release directory.
Superseded packages were removed in the approved November 12 cleanup.
The earlier Organize-fixes build remains as a pre-XO-replacement fallback.
Compiler/intermediate output for this pass was removed. Three older candidate directories
contain settings/databases and recovery history only; those files remain in
their original locations and must not be treated as disposable builds.
This older local package does not contain rc.4's menu or Serum sorting changes.

- rc.4 source preparation: 67 combined UI/state/review cases passed with one
  privilege-related skip; the final full source run passed 660 cases with four
  skips, including resource file/file and file/folder preflight. Cancellation
  ownership fixtures now use their own index/config; 20 repeated cancellations
  completed without failures or retained leases. These are local Python
  3.14 results, not Windows 3.11 or macOS certification. Final tagged CI must
  validate all supported platform jobs before publication.
- Current follow-up: 31 targeted source UI cases passed without skips;
  bundled-code suite: 572 cases passed, four skipped, exercising 25 embedded
  production modules. Button label/padding/bounds were checked at three Tk font
  scales, including both confirmation and cancellation; XO feedback is checked
  to omit elapsed time. The prior XO-progress full source run passed 651 cases,
  four skipped; a full source rerun was not needed for this follow-up.
  XO replacement tests cover obsolete-group removal, cancellation/failure
  preservation, first adoption/backup retention, external changes, destination
  guards and publish-failure rollback. The symlink-specific case skipped on this
  Windows machine because symlink creation privilege was unavailable.
  Added checks prove UI heartbeat/cancellation during destination verification,
  cancellable chunked hashes, invalidation after same-size edits/restored mtime,
  at most two audio reads in a stable hard-linked rebuild and hash-free disposal
  of cancelled staging. The responsive-dialog regression also runs against
  bundled code. Windows uses native file ChangeTime, not creation-time st_ctime,
  when deciding whether a cached digest remains valid.
  New regressions exercise actual Tk menu posting (including native Windows
  menu detection), Activity growth and short-screen scrolling, repair expansion/
  collapse, and global status visibility at default/minimum/taller sizes.
  The expanded workflow pass also covers Copy/Move, JSON export, Organize
  backup, partial-transfer Cancel, History/Undo, collision merges and changed
  inputs after preview. These use real workers/files and synthetic Tk button
  events or widget commands, with fixture dialog responses. They do not claim
  native packaged-process input automation or target-app acceptance.
  See [RELEASE-ACCEPTANCE.md](RELEASE-ACCEPTANCE.md) for the exact coverage/limits.
- Changed Python sources/tests passed Python 3.11 grammar parsing; Pylance
  syntax checks on Organize and the application shell found no errors.
  This does not substitute for Python 3.11 runtime execution.
- Native fresh and same-fixture-profile restart startup, resize and graceful
  close passed; fixture profile files remained present. ZIP-extracted fresh
  startup also passed. These restarts do not claim old-version migration.
- All 34 package files passed private-state exclusion, exact candidate/release
  comparison, ZIP CRC/inventory and extracted SHA-256 comparison.
- Source SHA-256:
  `9bfa0f63cb8195fe17958e2047ca983b7d57112a8c20abe82a559d5a957a82d5`.
- EXE SHA-256:
  `d26224fd9204eb9bc2df68e8621104a9bc01663cce37b3df2b57d2373e3e9330`.
- ZIP SHA-256:
  `7ee6a92e484bc7c2a81ef995c9d6073c38609a51f7649f82fa895937acfdd6a2`.

The historical November 9 UI-refined candidate had 632 source cases and 552
bundled-code cases, three skips each, plus eight-page source fixture captures.
Those are historical results, not a full-source rerun for November 12.
Its build output was removed during cleanup; the recorded results are historical.

This is a dirty-working-tree build, not a clean tagged or signed release.
Prior evidence and hashes are preserved in [RELEASE-HISTORY.md](RELEASE-HISTORY.md).
No commit, push or publication has been performed for this pass.

## Historical local-work gates

The following items described validation still pending for an earlier dirty
working-tree pass. They are not blockers for the published rc.9 assets above;
they remain relevant when preparing a new release from the current source.

- Complete the tagged Windows CI workflow, including Python 3.11. Only Python
  3.14 is installed in this environment; native CI certifies the frozen commit.
- Run current native macOS source/build/extracted-app gates on both supported
  architectures. Earlier macOS results do not certify the current source.
- Record hands-on Live/Serum/XO acceptance using disposable content. Follow
  [RELEASE-ACCEPTANCE.md](RELEASE-ACCEPTANCE.md); sidecar writes, copied resources
  and built folders are not proof that the target app accepts them.
- Obtain approved signing credentials/services before claiming trusted
  distribution. Do not bypass OS protections.

Whole-job resume/power-loss certification and Copy-import/Serum-copy undo are
not covered. Existing per-transfer recovery and verified Move undo remain supported.

## Safety boundaries

Use disposable profiles/libraries for validation. Never distribute used runtime
folders, profiles, databases, journals, undo history or personal paths.
Do not delete unresolved recovery data or library backups as build cleanup.
The manager's lock does not coordinate Live, cloud sync or external edits.

See [README.md](README.md) for the current user workflow.

## Local Windows follow-up: 2026-11-29

Version **2.2.0-rc.9**, build **451e8bf0e84b** includes the conversation's
tagging, playback, clutter, type-override, and Library quarantine fixes, plus
the simplified layouts and shared sound-row context menus. It supersedes local
build **b0aebdf6c241** for these changes, without replacing published assets.

- ZIP: `release_builds/Windows-2026-11-29-451e8bf0e84b/AbletonLibraryManager-Windows.zip`
  (**75,632,380 bytes**). Extract the whole archive and run the executable inside
  the `AbletonLibraryManager` folder; keep `_internal` alongside it.
- Shared sound menus replace duplicated tagging, Favorite, and quarantine
  buttons. Playback, discovery, refresh, and checked-batch type changes remain
  visible. Review marks still require approval; direct quarantine opens the
  existing preview. Removed audio-health and decision-history UI entry points
  do not erase stored decisions.
- Final packaged-code verification: **1,326 cases, six skips**, plus one passing
  isolated layout case; **46 embedded production modules** exercised.
  Selected-row, multi-selection, stale-row, nested modal ownership, minimum-size,
  cancellation, failure, and partial-completion workflows are covered.
- Eleven source cases also passed for affected regression tests and host-only
  compiler fixtures. Compiler fixtures run from source, not packaged dependency
  metadata. The retired standalone audio-health dialog is not a packaged module.
- All **106 package files** passed candidate/copy hash agreement, private-state
  exclusion, ZIP CRC, exact inventory, and ZIP-content hash comparison.
  Candidate and packaged metadata agree with the current production source
  hash and manifest. Native audio dependencies, model, and licenses passed the
  existing bundle verifier.
- Source SHA-256:
  `451e8bf0e84b18de1b046e750b6f781fa4c176217d2beedeb6ee3edd524ccf74`.
- EXE SHA-256:
  `c9b7570316450bb450908a323916b6a0fae89c30daa212b43f1caa3da59a3842`.
- ZIP SHA-256:
  `8f28f41e9e787c7d4591cc2a2c6c7acd08c3dcba39bc27a078c32fedd83ef9f3`.

This is an unsigned dirty-working-tree local build, not a clean tagged release.
No commit, push, or publication was performed. Tests use disposable Tk fixtures
and host Tcl/Tk; they do not independently certify native executable startup,
embedded Tcl 9, native input interaction, or Live/Serum/XO acceptance.

## Local Windows clutter-performance follow-up: 2026-11-29

Version **2.2.0-rc.9**, build **948210092580** supersedes local build
**451e8bf0e84b** for the incremental clutter-check improvements.

- ZIP: `release_builds/Windows-2026-11-29-948210092580/AbletonLibraryManager-Windows.zip`
  (**75,635,787 bytes**). Extract the whole archive and keep `_internal` alongside
  the executable.
- Completed clutter findings are cached by file identity, analysis version, and
  loop-boundary policy. Changes to review preferences reuse audio findings but
  apply current review choices. Failed, changed, unsupported, and unfinished
  checks are not cached as completed. Normal cancellation preserves committed
  checks and flushes verified completed results; this is not power-loss or
  whole-job resume certification.
- At most four audio jobs are pending. Completed files update progress without
  waiting for an earlier long recording, and active-file progress reports the
  actual fraction of audio read. Read blocks remain bounded at 4,096 frames.
  Final report ordering and review-only cleanup semantics are preserved.
- Mono/stereo peak calculations avoid the general channel-axis reduction,
  preserving the existing findings and multichannel behavior. File-cache
  identity reuses XO's existing native Windows change-clock mechanism, now
  shared through `housekeeping.file_cache_identity`.
- Disposable two-minute stereo WAV fixture, five-run medians:
  old analysis **0.2665 seconds**, new analysis **0.1054 seconds** (about **2.5x**).
  A full one-file clutter scan measured **0.1492 seconds cold** and
  **0.0092 seconds warm** (about **16x**). These are local fixture measurements,
  not predicted whole-library performance. Audio-phase timing logs include
  counts and cache hits without library paths or content.
- Source backend/timing suites: **183 cases, two skips**. Additional workflow
  checks cover long status wrapping, reachable Stop at minimum size, and job
  ownership. Final packaged suite: **1,332 cases, six skips**, plus one passing
  isolated layout case; **46 embedded production modules** exercised.
- All **105 package files** passed private-state exclusion, candidate/copy hash
  agreement, ZIP CRC/inventory/content hashes, and production source/manifest
  agreement. Native dependencies, model, and licenses passed the bundle verifier.
- Source SHA-256:
  `948210092580558a22c721f7088bc3b3d6e186622c4c36a2173067aba9bc501a`.
- EXE SHA-256:
  `fae18277207ae755ba197f4d766650a52780182507e1871629d508b83e09897e`.
- ZIP SHA-256:
  `124967de7d890038b4162a3eea0e3d7c2d37d82b2b9648b1eed717e5b0799d6b`.

The layout-only fixture now mocks playback instead of depending on an audio
device. Before that change, it reproduced `PaErrorCode -9983` when stopping an
already-stopped stream in both this build and the previous build. This existing
audio Stop issue is outside the clutter-performance changes and remains
unresolved; native playback acceptance must check it separately.
This unsigned dirty-working-tree build has no independent native executable
startup/input or target-app acceptance certification. No commit, push, or
publication was performed.

## Local Windows MP3 clutter follow-up: 2026-11-29

Version **2.2.0-rc.9**, build **0bcb610a4002** supersedes local build
**948210092580** for MP3 decode-failure classification.

- ZIP: `release_builds/Windows-2026-11-29-0bcb610a4002/AbletonLibraryManager-Windows.zip`
  (**75,637,284 bytes**). Extract the whole archive and keep `_internal` beside
  the executable.
- Unsupported decoder formats are reported as unchecked. MP3 decoder errors
  and incomplete MP3 decodes are not evidence that the sound is unwanted or
  damaged, so they no longer create clutter findings by themselves. Successfully
  decoded MP3s retain genuine audio-content findings. Failed checks remain
  uncached and are retried; rerun Check clutter to replace the old report.
- A normal MP3 decodes with SoundFile **0.14.0** / libsndfile **1.2.2**. The new
  fixtures reproduce missing MP3 support, native MP3 decode failure, incomplete
  decode, and a valid MP3 with excessive silence. MP3 support is not universally
  missing; this does not certify every MP3 encoding or the user's specific files.
- Source clutter suite: **113 cases, one skip**. Targeted packaged suite:
  **115 cases, one skip**, including progress/Stop workflows. The verifier now
  executes SoundFile from the embedded archive and explicitly requires the
  bundled native decoder, rejecting host/system fallback. **43 embedded
  production modules** exercised. No full-suite rerun was needed for this
  localized follow-up.
- All **105 package files** passed source/manifest identity, private-state
  exclusion, copy hashes, ZIP CRC/inventory, and ZIP-content hash checks.
  Native dependencies, model, and license inventory passed.
- Source SHA-256:
  `0bcb610a40021e5936242683d493f60243502a782790f66d3e0a8aebee8b495a`.
- EXE SHA-256:
  `0af03b631eb57296b966200bb6d41837c730eaf607697e5362db66db49022d10`.
- ZIP SHA-256:
  `acd8774003dc7a2a8ee2f23f841bf97580915e559ecee4dc621fe43d6795a75c`.

This is an unsigned dirty-working-tree local build. Native executable
startup/input and target-app acceptance remain unverified. The separate
pre-existing audio Stop issue described above is unchanged. No commit, push,
or publication was performed.

## Local Windows Serum review protection: 2026-11-29

Version **2.2.0-rc.9**, build **52edc5670ec7** supersedes local build
**0bcb610a4002**.

- ZIP: `release_builds/Windows-2026-11-29-52edc5670ec7/AbletonLibraryManager-Windows.zip`
  (**75,637,651 bytes**, **106 files**). Extract the complete archive and keep
  `_internal` beside the executable.
- All automated reviews share `serum_presets.is_review_protected`: Serum preset
  and bank extensions and the entire `Serum 2 Presets` resource tree are excluded.
  Required WAV/FLAC samples, multisamples and wavetables are not clutter,
  duplicate, category/type or Favorites-suggestion candidates. Older saved
  fingerprints from that tree are excluded from comparisons and examples.
- Folder inventory skips protected resource trees rather than calling their
  excluded audio unindexed or reporting missing resource audio. Exact project
  references to indexed Serum resources still match; exclusion must not turn
  these references into unmatched-project warnings.
- Review summaries report omitted Serum resources. Normal Library browsing,
  playback, tags, manual Favorites and Import behavior are preserved.
  Close the earlier app and rerun reviews in this build to replace old findings.
- Source review tests: **191 cases, one skip**. Serum import/routing regressions:
  **45 cases, one skip**. Targeted packaged verification: **227 cases, one skip**,
  exercising **44 embedded production modules**, including bundled SoundFile and
  native libsndfile, audio types, legacy fingerprints and progress/Stop workflows.
  Pylance reported no syntax errors in the five modified production modules.
- Package identity, source manifest, private-state exclusions, copy hashes, ZIP
  CRC/inventory and every file hash passed. No full-suite certification is claimed.
- Source SHA-256:
  `52edc5670ec765ec7afd7c210480727a05709b7650fe8fdf7bbcebf3b7bd9c16`.
- EXE SHA-256:
  `1e3e2178a5dc7ac452c5ca9e894a2ce26bf98956053eaae904fb06908cdd3534`.
- ZIP SHA-256:
  `d23a41c1b56f9756e6f551e3661f3d3ff16c1c227db61d97a8d177ebc7462ef5`.

Packaged Tk fixtures used host Tcl/Tk and emitted `_notice_new_work` teardown
callback warnings; unittest still passed. Native executable startup/input and
target-app acceptance remain unverified. The separate pre-existing audio Stop
issue is unchanged. This is an unsigned dirty-working-tree local build.
No commit, push, or publication was performed.
