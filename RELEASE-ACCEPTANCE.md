# Final release acceptance

These are **unsigned release-candidate test builds**, not signed/trusted
distributions.
Do not disable Windows Application Control, Gatekeeper or other protection.
If the operating system blocks an app, record the exact message and stop.
Unsigned/ad-hoc signatures do not establish trusted publisher identity.

## Current checkout and release gates

The release-candidate version covered by this checklist is **v2.2.0-rc.12**.
It was [published as an unsigned prerelease](https://github.com/grantdempsey/ableton-library-manager/releases/tag/v2.2.0-rc.12)
from immutable source `ca7f17a657515b20b531fcf8b4e6c6bae9f1987f`.
The [tagged workflow](https://github.com/grantdempsey/ableton-library-manager/actions/runs/47325745502)
passed all Windows and both macOS automated gates. The three public downloads
also passed checksum, CRC, architecture and exact source-manifest verification.
See [RELEASE-HANDOFF.md](RELEASE-HANDOFF.md) for the recorded hashes and remaining
hands-on checks. This repository checklist records publication afterward;
the downloadable checklist remains the unchanged tagged copy.

### Dependency and preparation history

The rc.10 publication attempt at source `9517ddf` failed dependency installation
on Python 3.11 and Intel macOS, so it did not publish. rc.11 keeps the Python
3.11 floor, uses compatible NumPy pins, and builds Intel macOS with Python
3.13 and the last available Intel ONNX Runtime wheel. Fresh validation of
every target remains required. rc.11 passed those dependency installations but
failed macOS source acceptance. rc.12 uses Tk 8.6 release runtimes (Windows
Python 3.14.8; both Macs Python 3.13), reserves usable review-table height,
and corrects fixture audio and native event timing without dropping checks.

The earlier local Windows checkout is
`release_builds/AbletonLibraryManager-v2.2.0-rc.10-windows-local-test-6b0256287d65.zip`.
It is an unsigned test copy from an uncommitted working tree, not the
published rc.9 or a final release. The older `74f1a6c8cd77` checkout is
crash-affected. See [RELEASE-HANDOFF.md](RELEASE-HANDOFF.md) for hashes,
test results and the native playback crash investigation.

Local rc.10 verification passed 1,563 source tests and 1,393 bundled-code
tests (six skips each), plus an isolated bundled layout test. A fresh archive
extraction passed 24 acceptance/review tests. Archive CRCs, all 105 file hashes
and source identity were checked. This does not replace current-revision
GitHub validation or hands-on native acceptance.

Before deciding on a release:

1. Review the intended working-tree changes and establish one clean source
   revision. Build and validate every final package from that same revision.
2. On Windows, use a disposable library to exercise the packaged Review
   samples workflow, including Down-arrow playback, rapid selection changes,
   seeking, Stop, window close and a supported audio-output change. Keep marks
   and files unchanged when playback fails. Record errors; do not assume the
   underlying native fault is fixed merely because it is contained.
3. Run the current-revision macOS Apple Silicon and Intel workflows, including
   extracted-app smoke. Test downloaded apps under normal Gatekeeper policy;
   native UI, display scaling and secondary-monitor checks remain separate.
4. Record outstanding hands-on Live tag, Serum and XO checks rather than
   presenting automated fixtures as third-party acceptance.
5. Decide how to distribute unsigned builds or obtain trusted signing and
   notarization. Verify the exact downloads and checksums; do not bypass OS
   protections or place signing credentials in the repository.

This checklist does not authorize committing, tagging, publishing, changing
security settings, or purchasing signing services.

## Automated manager workflow acceptance (November 12, 2026)

The earlier `windows-20261112-organize-fixes` candidate passed an expanded
disposable-fixture pass: 56 focused source cases (one skip) and 561 bundled-code
cases (three skips). The bundled run exercises 25 production modules extracted
from the executable with host Python/Tk. Application code and the existing
EXE/ZIP hashes are unchanged; no replacement build is needed for these tests.

The full-application tests in `tests/test_release_acceptance.py` now cover:

- Import Copy and Move: Preview, complete JSON export and Apply; audio-only
  exclusion, unchanged preview inputs/profile/library, original preservation
  for Copy, and verified audio/Live-sidecar/index results.
- Global History / Recovery: select the real Move log and use Undo selected
  for both Import and Organize; verify restored audio, tags and index state,
  archived completed history and refreshed history list.
- Organize with backup enabled: Preview, visible Save plan button, Apply, and a
  CRC-checked ZIP containing every original file and metadata sidecar.
- Import Copy/Move and Organize Cancel after one real completed transfer:
  completed files remain, pending sources survive, Apply requires a new
  preview, and completed moves can be undone through History.
- Rename collisions and duplicate Move merges: preserve the existing
  destination, transfer to the reviewed alternate name and restore both
  original sources through History.
- Input changes after preview: both Apply actions report failure, preserve
  the changed input/library and invalidate the approved plan.

Primary Preview/Apply/Cancel buttons receive synthetic Tk press/release events;
radio controls, export menus and History actions use their widget commands.
Dialog responses are supplied by the fixture. Sorting, backup, transfer,
metadata and undo implementations remain real; cancellation uses a bounded
test gate after the first transfer to make the partial-work state repeatable.
This is not physical mouse/keyboard automation of a running packaged process,
high-DPI certification, a power-loss test or acceptance inside Live/Serum/XO.
Native executable startup/resize/fresh/upgrade checks are recorded separately.

Evidence: `release_builds/windows-20261112-organize-fixes/validation/verification.json`
and `workflow-bundled-tests.txt` in the same validation directory. Run the
existing `tests/verify_windows_bundle.py` harness against the candidate to
repeat the bundled tests; use disposable HOME, USERPROFILE, APPDATA and
LOCALAPPDATA values and remove OneDrive environment overrides before importing
application modules. Tests additionally isolate their own profiles/libraries.
Do not run acceptance against personal content.

## Windows: disposable Live test

This tests the current source, not native packaged input or signing. It creates
two short, low-amplitude generated tones and an isolated app profile/index.
Start with monitoring volume low. Keep real projects and libraries untouched.
Do not change Live's User Library location, Options or global taxonomy.

From the repository in PowerShell, create a fixture under your temporary folder:

```powershell
python tests\prepare_live_acceptance.py prepare $env:TEMP
```

Copy the printed fixture path. In the commands below, replace `<fixture>` with
that exact path. Verify the starting state:

```powershell
python tests\prepare_live_acceptance.py verify "<fixture>" baseline
python tests\prepare_live_acceptance.py launch "<fixture>"
```

The second command opens the source app with a disposable profile/index, no
personal vocabulary database discovery and the fixture as its Library. Do not
change its library path or open Advanced preference tools during this test.
The fixture's `runtime` folder holds its settings/recovery data; source code
and your normal application profile are not modified.

1. In Library, confirm exactly two sounds. Audition each briefly, stop, and
   check selection, Ctrl/Shift selection, dropdown response and window resizing.
2. Select **only release_kick.wav**. Open Edit Live tags, choose Genres and enter
   `ALM Release Test` with action add. Click Preview changes and check the sample
   and added tag. The same editor shows assigned tags, edit fields and preview.
   Close/discard the editor without clicking Save changes.
   Run the `baseline` verification again: nothing should have changed.
3. With Live closed, enter the same assignment and click Save changes directly.
   Confirm the summary of affected sounds, tags and sidecars. Preview is optional
   here; the direct-save path prepares the review in the background. Run:

   ```powershell
   python tests\prepare_live_acceptance.py verify "<fixture>" add
   ```

4. Open Live in a blank, unsaved Set. Add **only the fixture's Test Library**
   to Places, not your real library. Wait for indexing and inspect
   release_kick.wav in Live's tag editor. Record whether `Genres|ALM Release Test`
   is visible on the sample and absent from untouched_neighbor.wav.
   Merely finding XML on disk does not count as a Live acceptance pass.
5. Close Live. In the manager, rename that assignment to
   `Character|ALM Round Trip` and save. Run verification with `rename`, reopen
   Live and check that the new assignment appears and the old one is absent.
6. Close Live. Remove the test assignment through the manager and save directly.
   Run verification with `remove`, reopen Live and confirm removal. The neighbor must stay
   unassigned throughout; audio verification must always report unchanged.
7. Record Live's exact version, Windows version, pass/fail for each step, any
   errors, and whether Live needed a rescan/restart to display changes.
   If Live does not recognize a change, stop and retain the fixture for diagnosis.
8. Remove the test folder from Live Places when finished. Do not delete the
   fixture until results and recovery files are no longer needed. Close the
   isolated manager before returning to the normal app.

This deliberately does not automate Live or write your existing content.
**Partial result (October 29, 2026):** the user reported seeing the added tag in
Live and then seeing it disappear after removal. Rename visibility, untouched-
neighbor/audio checks, and exact Live/Windows versions were not reported; the
remaining checks above still need to be recorded before full acceptance.
The user chose to skip further manual acceptance for now, including the updated
direct-save interaction; these checks remain unverified rather than passed.

**Favorites suggestion test (November 18, 2026):** On Windows 11 Home
10.0.26300, Live 12 Suite 12.4.16 displayed the red Favorites marker on a
disposable sample added by the manager; its neighboring sample was unmarked.
With Live closed, the manager undid the batch and verified that both audio
files were unchanged and neither sidecar assignment contained the red
Collection. After restarting Live, the red marker initially remained even after
the scan indicator disappeared and the folder was revisited. Later, the marker
disappeared and the test sample's context menu showed no color selected. The
disposable add and undo therefore appeared in Live, but updates can be delayed;
wait and verify in Live before relying on its displayed state. This check does
not validate the separate manual-tag acceptance procedure above.

## Mac tester downloads

After both jobs pass, download the matching `unsigned-macos-15` (Apple Silicon)
or `unsigned-macos-15-intel` artifact from the Actions run. Each contains a ZIP
created by `ditto`, its SHA-256 checksum and this guide. Do not substitute one
architecture for the other. Verify the ZIP hash against the checksum file.

The CI smoke runs against the ZIP-extracted app before upload. This verifies
native startup/state/Quit, not downloaded-app Gatekeeper approval. Test opening
the downloaded app in Finder with normal protections. If blocked, record it;
do not remove quarantine attributes or disable Gatekeeper.

Once a trusted distribution is available, repeat page navigation, resizing,
Command/Shift selection, dropdowns, audio/stop and Quit while work finishes.
Use only a disposable profile/library. A Mac Live test should mirror the
assignment round trip above, with Live closed during manager writes.

## Signing and distribution decision

- **macOS:** obtain Apple Developer Program access and a Developer ID Application
  identity, then use an approved signing/notarization service or CI secrets.
  Sign nested code correctly, notarize, staple, and test the downloaded final
  package under Gatekeeper. Never paste private keys or passwords into chat.
- **Windows:** choose an appropriate trusted code-signing certificate/service.
  Sign and timestamp the final executable, verify its signature, then test the
  exact downloaded distribution under the normal Application Control policy.
  Signing does not guarantee every managed policy or reputation check accepts it.
- If those accounts/services are unavailable, keep binary distribution as an
  explicitly limited unsigned test, not a clean trusted stable release.
  Source availability is not proof of packaged distribution readiness.

No signing purchase, credential upload, security-policy change, release tag or
publication is authorized by this checklist.
