# v2.2.0-rc.13

This is an **unsigned prerelease for testing**, not a signed/notarized stable
distribution. Keep normal OS protections enabled. If the app is blocked, record
the message; do not disable protections or remove quarantine.

This candidate replaces neither the rc.12 tag nor its downloads. Release
publication requires Windows and both macOS validation jobs to pass for the
same clean source revision.

## What's new

- After removing Favorites from a multi-sound selection in Library, the
  completed selection clears so a newly selected sound can be played. Cancelled
  or failed updates keep the selection.
- The Library Collections list has a visible scrollbar for its remaining choices.

## Earlier rc.12 changes

- Corrected release dependency pins for Python 3.11 and Intel Macs. Intel Mac
  packages use Python 3.13 and ONNX Runtime 1.23.2. Apple Silicon uses Python
  3.13 and ONNX Runtime 1.32.0; Windows uses Python 3.14.8 and ONNX Runtime
  1.32.0. Release packages retain Tk 8.6; newer macOS Tk 9 failed UI checks.
  rc.10 and rc.11 were blocked before publication by validation checks.
- Review tables reserve room for visible rows when native font metrics or
  additional listening details need a taller minimum window.

- Windows sample-review windows can be minimized and restored without losing
  pending marks. The main window remains blocked until the review closes.
- **Review samples** now starts with what you want to do: thin a collection,
  compare versions, find sounds to keep, check files, or fix categories and tags.
  Review an indexed folder directly without waiting for a full audio scan.
  Listen and mark choices explicitly; Favorites are hidden by default but can
  be shown for listening while protected. Serum resources are omitted.
  Folder review leaves folder-based priorities to the broader reviews.
- **Compare versions** groups similar sounds for listening, with a sortable
  similarity score and an option to hide Favorites. Similarity is not proof of
  an exact duplicate or a quality rating. A full-file exact-copy check is
  optional; only confirmed exact duplicates can be selected automatically.
- **Check files** looks for technical problems and recording clues, not bad
  music. It reuses unchanged checks, but new or changed audio may take time to
  read. Quiet tails alone do not flag sounds of ten seconds or less.
- **Import and Organize** both support direct execution with an optional
  preview. Successfully analyzed imports without a clear category go to
  `Samples/Needs review`, retaining source subfolders, rather than receiving
  a guessed category. Files that cannot be analyzed stay at their source.
- **Windows audio preview** now uses a separate local process. If playback
  fails there, the review window can report the error without losing its
  choices. This is a containment measure; the previously observed native crash
  has not been conclusively traced to its underlying cause.
- Approved quarantine moves remain recoverable through History / Recovery;
  failed, skipped and unverified items stay available for review. Keep a
  separate backup, and remember that a missing project reference does not
  establish that a sound is unused.

## Before using this build

Use a disposable library first. Extended Windows playback and audio-device
changes, hands-on macOS window behavior, and Live/Serum/XO acceptance remain
separate from automated release checks. The previously observed Windows native
playback fault's underlying cause remains unresolved; process isolation is not
a guarantee against every crash. Keep normal OS protections enabled. See
[RELEASE-HANDOFF.md](RELEASE-HANDOFF.md) for the current candidate and
[RELEASE-ACCEPTANCE.md](RELEASE-ACCEPTANCE.md) for the remaining checks.

## Earlier engineering notes

The detailed notes below record incremental development and measurements.
They are historical context, not a polished release changelog or a promise
that every intermediate workflow is still present.

- Duplicate review now shows sortable folder-fit advice and explains the selected
  sound's evidence. It uses current Live tags and saved category fingerprints,
  does not analyze new audio, and does not choose quarantine items. Ambiguous,
  both-fitting and neither-fitting folders remain explicit; the background check
  can be stopped and refreshes after library changes.
- Near comparisons prepare the shorter waveform's features once per pair instead
  of once per alignment. Two alternating warm-cache synthetic scans improved
  from 11.739/9.612 seconds to 10.205/7.243 seconds, with identical reports:
  32 near matches, 50,000 comparisons and two malformed-audio failures.
  This 320-sound fixture used very short WAVs and mocked saved-fingerprint grouping;
  the measurements isolate comparison work, not a full real-library speed estimate.
- Quarantine collisions now offer replacement, saving the earlier file separately
  before moving the selected sound. Undo restores both; changed or blocked paths
  remain for review. Listening reviews no longer offer Skip: leave sounds unmarked
  to keep them unchanged. Undo now explains occupied and missing paths rather than
  silently leaving those entries pending.
- Loop/One Shot and category replacements check visible, derived, inherited and
  hidden tag decisions. Opposite-tag removals are shown before saving; type review
  requires explicit removal approval. Ambiguous sidecars, inherited conflicts and
  stale approvals remain blocked rather than changing other sounds.
- Rule replacement requires confirmation and refuses external edits made during
  review or saving. Reload is explicit. Exclusion removals recheck their review;
  linked Options.txt files stay untouched. XO rebuilds retain previous output
  for manual review and refuse destination changes at publication.
  ZIP staging checks linked ancestors even before the staging folder exists.
- Category review now reports the score from the evidence that actually supports
  its suggestion. Strong Live-tagged matches no longer display a weaker starter
  score. The window explains that Match is sound similarity, not category accuracy;
  matching thresholds and disagreement protections remain unchanged.
- The feature audit fixes stale Import controls, exclusions after external or
  partial updates, XO rescan failures, and blank rule guidance. History refresh
  preserves selection and previous entries on access failures, and identifies
  quarantine correctly. Library search shortcuts stay out of other dialogs.
  Open tag/move previews defer background result reconciliation so Apply does
  not race with a review refresh; file/tag validation and job ownership remain enforced.
- Placement-only findings no longer enter clutter review; category review still
  includes uncertain or missing routing evidence. Refreshes retain pending
  choices and unverifiable rows, and other app changes update open sound reviews.
  Interrupted diagnostic rechecks keep earlier findings but mark stale results
  unchecked. Partial folder repairs retain failed/skipped rows and selection.
  Live-tag saves broadcast changes even when cache or recovery cleanup needs review.
- Clutter checking became one action, with cached header-only recording lengths
  instead of Quick/Full choices. The separate audio-problem check mentioned in
  earlier drafts was subsequently removed from the review workflow.
- Verified quarantine completion updates review data even when the original
  window callback is gone. Open reviews refresh together; failed/cancelled
  choices remain. Refresh results removes only confirmed missing paths and keeps
  sounds that cannot be verified.
- Near-duplicate checks reuse successful sampled-audio analysis for unchanged
  files, retain completed batches after stopping, and retry failed reads.
  Faster PCM accumulation preserves sampled fingerprints and matching thresholds.
  A 512-sound real-library benchmark retained identical review results and errors:
  15.82 seconds before, 11.68 seconds on the new first run, and 5.96 seconds
  with saved checks. These subset timings are not a full-library estimate.
- Enter and keypad Enter apply review text filters immediately, including
  clutter and duplicates, without triggering unrelated window actions.
  Keypad Enter also applies advanced filter fields.
- Ambiguous Favorites saves now explain that the action changes Live Collection
  membership, not keyword tags, and identify the affected sound. Preflight
  failures explicitly report that no Favorites were saved; pending choices and
  existing metadata files remain intact.
- Shared Filter and Advanced filters now cover all sound-review tables,
  including Favorites, category/type reviews, similar sounds, tag issues and
  pair reviews. Full-result filtering/sorting preserves pending choices;
  unknown lengths stay visible, and invalid limits leave applied results alone.
  Suggested move/tag previews explicitly keep approval scoped to all ready sounds.
- Category-move previews can replace
  conflicting one-shot category tags after explicit approval. The preview
  lists removals/additions; other tags, matching categories and Favorites stay
  unchanged. Type conflicts, ambiguous metadata, stale snapshots and inherited
  tag protections remain enforced. Move undo does not undo Live tag changes.
  Loop / One Shot review confirms column sorting and explains identical values
  instead of leaving a valid sort looking unresponsive.
- The priority editor labels its control
  **Set priority** and explains selecting a folder, changing its priority and
  saving. Clutter reports omit saved Favorites; reopening an older clutter
  review also removes Favorites and their stale marks. Duplicate comparisons
  retain protected Favorites.
- Closing an unmarked Favorites review now makes the next opening start a fresh
  search automatically. Marked reviews still resume safely. One Search options
  control replaces the crowded search-button row; manual refresh and word
  choices remain under More actions.
- Category-move warnings name the specific Loop/One Shot, sound-category or
  special-Type conflict, show current tags and the proposed folder, and explain
  the correct next action. Missing type tags alone do not block category moves;
  existing tag-protection rules are unchanged.
- Duplicate results use expandable
  groups instead of a flat list, keeping partners together across sorting and
  pagination. Repetitive Category/Why it was flagged columns are removed there;
  clutter keeps its specific explanations without Category. Both reviews add
  collapsible folder, format and length filters that preserve all marks, show
  partial group counts, and retain sounds with unknown lengths.
- Home keeps its guides without
  redundant Start here navigation shortcuts, and separates Library status into
  Sounds, Sorting rules, and Cleanup & backups. Category
  reviews omit already-matching category folders, including tentative guesses;
  unresolved folders remain reviewable even with a matching Live type tag.
- Duplicate review recommends
  near matches; the full-file exact-copy scan is optional. Skipped exact scans
  are stated explicitly, with no automatic near-match selections. Type-tag
  issues show single-line summaries and larger full-detail space. Ambiguous
  Live tag files remain protected, with instructions to assign tags in Live
  and rescan rather than guessing or deleting metadata.

- Category review now includes saved uncertain or unclassified placements in
  ordinary sample folders, independently of clutter clues. Results
  have direct Tag samples and selected-sound Review placement actions, with
  explicit tag/move approval and originating-result updates after confirmed moves.
  Selected review does not wait for an unrelated whole-library fingerprint run.
- Custom Windows windows share a resizable owner policy: category/type reviews,
  tag editors, previews, Rules dialogs and History / Recovery retain native
  minimize/maximize/restore controls. Ownership, positioning, drafts, modal
  approval and safe cancellation remain in place.

- Review priorities can be set from Review samples before running either check,
  with no scan required. The results button is highlighted in a dedicated row
  beside the Priority filter instead of squeezed into the search controls.
- The large-library warning remains visible with backup unchecked and when
  returning to Organize. Rules notices no longer replace it, and results from
  a previous library cannot be shown as the current library's size.

- Check clutter now contains only clutter report, resume, and recovery actions.
  Favorites searches stay in their separate entry. Removed Choose similar names
  and quarantine-derived name matching from clutter reports. The report chooser
  now starts directly without a Quick/Full chooser; audio diagnostics are optional.
  Sample-review action buttons have equal widths with aligned descriptions.

- Working-tree candidate: Clutter and duplicate item reviews have editable folder priorities,
  separate for loops and one-shots. An optional suggested setup and reset to
  Normal live in the same window. Priorities only filter/order existing findings;
  they never select quarantine items or change duplicate evidence, Favorites
  protection, or approval. Near-match groups use their earliest folder priority
  so comparison partners stay together; existing exact-duplicate marks remain intact.
- Working-tree change after the last Windows candidate: both unresolved sample
  folder destinations are **Needs review**. Organize can safely migrate the older
  **Other One-Shots** name. Category review starts in those folders, keeps unclear
  samples available for listening and manual tagging, and retains whole-library
  review. The separate Loop / One Shot tag review is unchanged.
- Refine samples now separates finding Favorites, reviewing possible clutter,
  reviewing unresolved categories, and checking Loop / One Shot tags, with a
  short explanation beside each action. Finding sounds to keep opens directly
  instead of asking the user to choose it again in another window.
- Faster type-tag preview preparation batches shared metadata checks without
  bypassing per-file identity checks or approval. Type review reuses unchanged
  Import/Organize analysis, and category review avoids repeated reference-path
  processing. Progress now clearly separates checking audio, preparing a
  read-only preview, saving tags and moving files.
- Type-tag saves avoid redundant reads while retaining sidecar conflict and
  audio identity checks. Tag-and-move preview counts actual moves separately
  from tag-only saves; progress identifies which is happening for each sound.
- Rules recommends flat role/use loop folders, not BPM or key subfolders.
  Custom layout controls remain optional under Advanced layout; saved layouts
  and files are unchanged until the user saves and runs Organize.
- Serum routing recognizes missing Bass/Sequence prefixes and Texture categories,
  and lets a clear preset prefix correct an earlier wrong category folder.
  User presets keep a shallow type/pack layout; native tags remain authoritative,
  conflicting labels remain Unsorted, and preset bytes/resources are preserved.
- Clutter review adds explicit listening prompts for full mixes/song starters,
  possible full drum loops, wet loops and measured loops over 30 seconds.
  Top loops and identifiable ambience/field recordings receive conservative
  exceptions; similar one-shots use saved fingerprints, not quality guesses.
  These clues never become automatic cleanup permissions.
- Needs review category review now offers marked, tentative best guesses from
  similar explicit Live-tagged examples or starter sounds, while keeping similar
  sample search and approval. Automatic organizing remains conservative.
- Working-tree candidate: Import and Organize share audio-first category
  planning and reuse unchanged analysis. The later Import change sends
  successfully analyzed but uncategorized external sounds to Needs review;
  Organize remains conservative with existing uncertain sounds.
  Custom rules are overrides; unchanged built-in audio name rules are inactive.
  First-time analysis of new sounds can take longer and shows its own phase.
- Working-tree candidate: simpler Favorite / Mark for quarantine listening,
  approximate similar-sample review groups, and one combined approval that
  saves Favorites before moving approved sounds. Only exact duplicates are
  automatically selected for cleanup.
- Working-tree candidate: quarantine preparation, optional Live-tag review,
  final approval, and move progress reuse one window. Tagged sounds still
  require explicit selection and rechecking; no moves start before approval.
- Working-tree candidate: bulk quarantine moves reuse index connections and
  verified undo-log parsing, and avoid repeated metadata-field scans of Live
  sidecars. Per-sound durability, protection checks, cancellation, and recovery
  remain in place.
- Working-tree candidate: visible selection buttons in Favorites, clutter and
  duplicate review, saved decisions, sample suggestions, folder repair, and tag
  search. Paginated lists say **Select all on page**; highlighting does not
  approve suggestions, mark sounds, or start an operation. Hotkeys remain available.
- Working-tree candidate: a missing Live tag record in a folder with several
  tag files skips only the affected sound. Safe changes for other sounds remain
  available; an issues-only preview no longer locks the review behind it.
  Failures during saving or recovery still stop the batch for safety.
- Working-tree candidate: reviewed category and type-tag moves reuse the same
  safe index and undo-log infrastructure as quarantine moves. Full Live-tag
  validation remains per sound; metadata-heavy folders can still take longer.
- Working-tree candidate: type-review scans avoid redundant filesystem calls
  while rechecking every path component for each sound. Live-tag reading has
  its own activity phase, and stopping there prevents audio checking from starting.
- Clearer Import/Organize layout, adjacent Preview/Apply controls, expandable
  Activity, working More tools, and a visible global status strip.
- Complete preview-plan export, input revalidation before Apply, conservative
  collision handling, verified transfers, and shared History / Recovery.
- Serum User presets use type / pack organization for imports and existing
  library presets, with preview and supported Move undo. Recognized header tags,
  type folders and filename labels guide routing; unclear types stay Unsorted.
  Preset bytes, Factory content and non-preset resource paths are preserved.
  Complete resource imports remain copy-only; rescan Serum after changes.
- Shared active-library state and exclusive library jobs, retained through
  cancellation and backup handoffs.
- Background startup transfer recovery with explicit unresolved-item reporting.
- XO preserves organized one-shot categories and avoids duplicate fallback
  groups. Successful rebuilds replace unchanged app-managed output; first
  adoption retains the old folder in a sibling backup.
- Responsive XO verification, phase/file/byte feedback, Cancel before
  publication, and safe per-job hash reuse. No elapsed-time display.
- Confirmation buttons fit their labels, including the XO adoption action.
- Organize More tools opens on a completed click rather than hover/press menu
  tracking, and unchanged menu states are not repeatedly rewritten by polling.
- Persistent per-user settings/index and build version/source identity.
- Correct XO containment checks when Windows supplies short-name path aliases.

## Downloads and checks

Choose Windows, macOS Apple Silicon (arm64), or macOS Intel (x86_64); do not
substitute one Mac architecture for the other. Verify the download against
`SHA256SUMS.txt`. Extract the whole archive; keep Windows `_internal` beside
the executable. Preserve your existing settings, logs and recovery data.

Those source, native-build, bundled-code, startup, archive, and macOS gates
were completed for the published rc.9 assets. They do not certify later
uncommitted working-tree changes; those changes require a separate candidate
build and validation pass. All three archives must identify the same clean tagged
source commit. Automated checks do not certify third-party application behavior.

Before using valuable content, follow `RELEASE-ACCEPTANCE.md` with disposable
libraries and keep verified backups. Hands-on Live tag round trips, Serum
resource loading, XO indexing and high-DPI/native interaction acceptance remain
unverified. Signing/notarization is not included in this candidate.
Native Cocoa menu tracking is an explicit manual check: automated tests verify
menu ownership and repair commands on macOS, but do not certify native posting.
The Windows fixture exercises actual native menu posting.

## Known boundaries

- Cancel may leave completed transfers; use History to undo supported Moves.
  Copy imports and Serum resource copies do not have general undo.
- Recovery is per transfer, not whole-job resume or power-loss certification.
- External edits, older manager versions, Live and cloud sync do not share the
  manager's job lock.
- Edited/unknown files in marked XO output cause refusal, not silent deletion.
  A first-adoption backup is retained and must not be confused with originals.
- Native startup and bundled fixtures are not proof of packaged interaction
  workflows or acceptance inside Live, Serum or XO.
