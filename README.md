# 🎹 Ableton Library Manager

A high-performance, cross-platform desktop tool designed to automate the categorization, sorting, and structural cleanup of Ableton audio libraries, presets, and preferences.

See [development status](ROADMAP.md) for release and documentation references.
For the active candidate, package validation and outstanding platform/manual
gates, see [the current release handoff](RELEASE-HANDOFF.md). Previous builds and
release decisions are archived in [release history](RELEASE-HISTORY.md).

## Everyday workflow

1. Choose the active User Library in the top bar.
2. Open **Add & Organize**, then choose **Add new sounds** or
   **Organize this library**. The first adds supported files from a folder;
   the second sorts sounds already in the active library. Extract ZIP packs
   before importing them.
3. Use **Import now** or **Organize now** for a one-pass operation. A separate
   **Preview changes (optional)** lets you inspect destinations; completed moves can be undone from History /
   Recovery. Keep the Organize backup option enabled unless you have another
   verified backup.
   **Import help…**, **Organize help…**, and **Help for these tools…** open the
   searchable getting-started guide at the matching section; it is also on Home.
   During longer operations, the status line shows the current phase and count.
   A recent filename is an example of current work, not a separate one-file
   operation; Activity keeps the detailed messages. Completion summaries show
   files processed, any not processed, and reported issues; a processed file
   is not necessarily a moved file.
4. Choose **Review samples** for folder listening, duplicate comparison, file
   checks, Favorites discovery, or category and type-tag review.
   The **Organize this library** view keeps **Save plan** and **Repeated-folder
   repair** visible. Repeated-folder repair starts with **Find repeated folders**;
   review the proposed moves, then return with **Back to organizing**. Under
   **Review samples > Check files…**, start a read-only clutter report,
   and review sounds before any reversible archive move. Reports do not depend on
   the contents of your quarantine folder. Live Favorites stay protected automatically.
   For a separate Favorites search, choose **Review samples > Find sounds like my Favorites…**.
   Sound matching starts directly; **Search options…**
   retain name and combined searches. For names, review suggested words and choose **Search**.
   The words are common in your Favorites' names and rare elsewhere. Filter by group, audition sounds,
   mark sounds as Favorite or clutter, then choose **Review choices…**. Close and resume
   an unfinished marked Favorites review while the app remains open without
   losing your choices. Closing an unmarked review starts a fresh search on its
   next opening; **Refresh results** repeats the current search, with approval before
   clearing marks. Name-word selection is part of **Search options…**. Add
   Favorites and archive moves together in one final approval. Favorites save first;
   failed verification prevents moves. Matches are not quality judgments; nothing is sent to an AI
   service and no sound is added until you confirm. The search shows its current
   phase and progress, and **Stop search** leaves previous suggestions unchanged.
   Successfully added checked sounds leave the current suggestion list; unchecked
   sounds remain available. A new search can show those sounds again. This changes Live's red
   Collection, not a separate app-only whitelist. Close Live before changing
   Favorites. After reopening Live, allow time for its Favorites display to
   update and check the results there; the display may briefly show an older state.
   **Undo last batch** removes only Favorites newly added by that
   suggestion batch, including after restarting the app; it stops rather than
   overwriting changed sounds or Live metadata. If an update is interrupted,
   use Undo last batch to check or recover it; conflicting changes require
   manual review. After reviewing in Live, you can dismiss a conflicting
   recovery record without changing Favorites, but that batch can no longer be
   undone here. Other existing Favorites are not removed.
   **History / Recovery** in the top bar contains undo/recovery actions.
5. Use **Library** to search and tag sounds. Live Collections are in its sidebar;
   **Rescan library** is beside metadata freshness at the bottom.
   Use **Select all matching** with searches such as `live:none`, negative
   filename terms, and `type:loop`. The clutter workflow in Organize previews
   indexed candidates under the selected User Library and moves the approved
   candidate set to a folder outside it instead of deleting them. Unindexed
   files and orphaned sidecars are not included yet. **Check duplicates…**
   offers near matches with an optional exact-copy scan. Only confirmed exact
   copies can be preselected; near matches and clutter clues require explicit
   item-level review.
   Click any column heading to sort, and click it again to reverse the order.
   `<>` marks sortable columns, `^` means ascending, and `v` means descending.
   The Library, Favorites suggestions, and clutter review show a sortable
   **Length** column. Lengths are checked in the background and cached; while
   checking, lengths appear as results arrive; sorting is finalized when the
   check finishes. You can stop an ongoing check and retry if needed. `—` means the length is
   not available or has not been checked; unknown lengths sort last.
   Mark sounds as Favorite or for quarantine, then use **Review choices…** to see
   both lists. In either review, **Select all on page** or Ctrl+A (Command+A on Mac)
   selects the current page without marking it. Use Favorites for lasting protection.
   **Find similar…** sits beside playback; **Refresh results** sits beside
   the result filters. The More actions menus, decision-history action, and separate
   audio-problem check have been removed. **Undo last batch** remains beside batch
   actions in Favorites suggestions.
   When a report finds sounds to review, the review opens straight away. Older saved Keep/Never
   decisions can be removed using **Review earlier decisions…** when it appears.
   Supported archive moves use recovery and safety checks.
6. In **Advanced**, edit settings first, then **Save changes** or **Reload settings
   from disk**. The help link opens Ableton's documentation.

Clutter checking is one action: it reviews file and Library information, reads
sound lengths, and checks audio for excessive dead space and other listening hints.
Lengths are cached for unchanged sounds; unavailable lengths are reported, not
treated as short recordings.
**Check duplicates…** recommends near matches and offers an optional full-file
exact-copy scan; duplicate comparisons are not part of clutter reports.
All reports are read-only.

### Clutter review

To review sounds directly while browsing, select them in **Library** and choose
**Move to quarantine…** from the right-click menu. This uses the shared
quarantine preview, progress, Stop and move recovery without starting a clutter
report or changing its pending choices. The preview covers your captured
selection across pages, not subsequently highlighted sounds. Live red Favorites
are excluded; selected sounds' other Live tags are preserved. Only verified
completed moves leave the Library selection; failed, skipped and cancelled
sounds remain for review.

Start with **Review samples > Check files…**, which opens the technical clutter
report. For deliberate thinning without a scan, use **Review a folder…** instead:
it lists indexed audio in a User Library folder and its subfolders, excluding
Serum resources. Favorites are hidden by default; **Show Favorites** includes
them for listening while keeping them protected from quarantine. Nothing is marked automatically. The same
playback, Find similar, sorting, filters, staged choices, preview and reversible
quarantine tools are available. Earlier marked or unverified folder sounds stay
available when you choose another folder; cancellation, failure and empty results
preserve the previous review. Scan the Library first for externally added files.
The dashboard offers separate **Resume ... review** buttons for folder,
duplicate and file-check results while the app remains open, without rescanning.
Favorites searches remain separate under **Find sounds like my Favorites…**.
Saved Favorites are omitted from clutter reports and removed when reopening an
older clutter review. They remain available as protected comparison sounds in
duplicate review.
Listen and choose **Mark Favorite** or **Mark for quarantine**. Quarantine marks
only select files for the final preview; nothing moves until **Move to quarantine**
is approved. Leave other sounds unmarked to keep them unchanged and available for review.
Clutter checks also read audio in small, cancellable blocks to find excessive dead
space, decode failures, mostly quiet recordings with a brief
spike, and repeated passages in long recordings. These are listening hints, not
quality judgments or automatic cleanup candidates. Dead space needs at least two
seconds covering half the file at its edges or in one continuous gap; very quiet
audio is not necessarily unwanted. Repetition hints require at least three
identical, audible four-second sections in a recording of at least 30 seconds;
the comparison uses a rolling
window of 256 sections and ignores silent sections. It does not detect all musical
repetition. Unsupported formats and changed files are reported, not judged bad.
MP3 decoder failures and incomplete MP3 decodes are also reported as checks
unavailable, not clutter evidence. Successfully decoded MP3s can still have real
audio-content findings; the MP3 extension alone never makes a sound clutter.
Audio is never trimmed or altered by the check. Favorites remain excluded.
Serum presets and banks (`.fxp`, `.fxb`, `.serumpreset`) and everything inside
the `Serum 2 Presets` resource tree are excluded from automated reviews, including
clutter, duplicates, audio type/category review, and Favorites suggestions.
This protects Serum's samples, multisamples, and wavetables even when they resemble
ordinary audio. Library browsing, playback, tagging, and Import behavior are unchanged.
Completed audio-clutter checks are saved locally and reused only while the file
and analysis version are unchanged.
Changing review preferences reuses those findings and applies the current choices.
Stopped, failed, or changed-file checks are not saved as completed; stopping keeps
verified completed checks for the next run. Progress counts completed files as they
finish and shows the amount of audio read within an active file. The first scan
still reads each eligible file completely. Local timing logs record audio-check
duration, completed counts, and cache hits without library paths or audio content.
**Check duplicates…** offers **Near duplicates (recommended)** using bounded audio
samples and saved fingerprints. **Near + exact copies (slower)** also reads complete
files to confirm exact copies. Near checks save successful sampled-audio results
locally and reuse them when file identity, size and timestamps still match.
The first check still reads audio; changed or replaced sounds are checked again.
Duplicate review's sortable **Folder fit** column identifies a **Likely better folder**
only when clear Live tags or saved audio category comparisons agree and exactly one
copy is in that category. Select a sound to read the reason. If both folders fit,
neither fits, or the evidence is unclear, the review says so instead of choosing.
Names alone are not category evidence. This background check reads no new audio;
**Stop folder check** retains completed hints. Hints refresh after library changes
and never change Favorites, quarantine marks or the kept exact copy.
Stopping keeps completed saved-check batches for the next run. Read failures are
retried, never treated as successful checks. Matching thresholds are unchanged.
Skipped exact scans are stated explicitly and
provide no preselected cleanup candidates. The saved-fingerprint group search separates loops and one-shots and
compares each member to its group's anchor. Groups are listening suggestions,
not duplicate proof, quality judgments, or automatic cleanup candidates.
Mixed choices use one final preview: Favorites are saved first, then approved
archive moves begin. An unverified Favorites save prevents moves.
Stopping waits for an in-progress Favorites save before stopping further moves.
Favorites and moves retain separate, truthful undo records.

Duplicate results use expandable groups, with up to 50 complete groups per page.
Sorting keeps partners together, and Select expanded sounds does not select
collapsed groups or their headings. Group headings show near/exact type and mark
counts without repetitive Category or Why it was flagged columns. Clutter
results also omit Category but retain their specific explanations.
Both reviews offer collapsible Advanced filters for folder text, file format and
inclusive minimum/maximum seconds. Unknown lengths stay visible with an explicit
count. Invalid bounds leave previous results unchanged; filters and collapsing
groups never discard Favorite or quarantine marks. Partially filtered groups
show the matching count out of the full group.

The other sound-review tables also offer Filter and Advanced filters: Favorites
suggestions, sound categories, Loop / One Shot tags, similar sounds, tag issues,
kick/snare pairs and the manually Live-tagged sound selection. Folder, actual
file format and inclusive length limits combine with text search. Favorites
filter all results before paging; sorting other tables includes hidden rows.
Unknown lengths remain visible. Missing lengths are checked in the background
when needed, with progress, Stop check and retry feedback. Filtering keeps
pending marks; hidden selections are not actionable and return when shown again.
Suggested move/tag previews can filter their display, but approval still covers
**all ready sounds**, as the preview explicitly states.
Enter, including keypad Enter, applies review filters immediately without
triggering a window action or leaving a duplicate delayed text refresh queued.

The clutter workflow is intentionally a review system, not an automatic “bad
sounds” detector. Clutter reports focus on recording and folder clues,
technical audio problems, unreadable files, and metadata-cleanup signals.
The separate duplicate review labels **Exact duplicates** and **Near duplicates**.
Only verified exact copies are preselected; near matches may be useful variations
and require listening and explicit selection. Favorites remain protected.
Clutter checks decode supported audio in small blocks to identify excessive
dead space, quiet spikes and repeated passages in long recordings. They are
listening hints, not a complete integrity check or quality verdict. Quiet endings
alone are not flagged as dead space in sounds up to 10 seconds; long quiet starts
and internal gaps can still be flagged. Compressed
and additional-format analysis uses SoundFile/libsndfile; source runs need
`python -m pip install -r requirements-audio.txt`, while packaged apps include
the decoder. Unsupported or incomplete checks are reported. Only exact duplicates are counted as
reclaimable space and preselected for moving to the archive folder. Filename-and-size matches
alone do not add items to review. Sampled format and near-audio matches, and technical/metadata signals can be
archived only after explicit item-level selection in Review samples.
Use **Hide Favorites** in duplicate results to hide saved red Favorites without
changing marks or group membership. Turn it off to see them again.
The sortable **Similarity** column compares each sound's saved fingerprint with
its group's reference; groups show their lowest member score. A score is not a
quality rating or proof of an exact duplicate. Mark individual sounds in the
Favorite or Clutter column, or select multiple
rows with Ctrl/Shift and use **Mark Favorite** or **Mark for quarantine**. With the
table focused, use the arrow keys to select sounds and Space to toggle clutter.
Highlighted rows are for actions on the current
page; marked sounds remain across pages and when reopening
the report with **Add & Organize > Review samples > Check files… >
Resume clutter report review…**. The Review samples dashboard also offers
separate resume buttons for folder, duplicate and file-check sessions without
rescanning. Use the review windows' navigation to switch between results.
Sounds marked from
Favorites before a report is run appear under **Review marked sounds…**.
**Review samples > Check duplicates…** starts with near-match review; checking
exact contents is an optional slower scan.
Near groups contain very similar sounds found by earlier audio checks. These may be duplicates or variations,
not confirmed exact copies. Near-match review can miss matches.
Similar sounds are not marked automatically; approved choices move to a
recoverable archive folder, not permanent deletion.
The Library, Favorites suggestions, clutter review, sound category review,
and similar-sound results audition a single selected sound
automatically. Use the arrow keys to listen through the list. Playback never
changes checks or Favorites.
Auto-play only uses a controllable player; if one is unavailable for a format,
the status explains why. Use **Play sound** in Favorites suggestions or the
Library, or double-click a Favorites suggestion or clutter item, to try the default player; stop an
external player in that player.
Library, Favorites suggestions, and clutter review show a waveform for one selected
sound. Packaged apps use an in-app streaming player (SoundFile and PortAudio)
for supported WAV encodings, including 24-bit and floating-point audio, plus
AIFF, FLAC, OGG and MP3. It reads small blocks rather than loading an entire
sound into memory. Sounds with more than two channels are mixed to stereo for
audition only; files are never converted or rewritten. The system's default
audio output must support the sound's sample rate.
On Windows, audio playback runs in a separate local process. The status shows
when a preview is starting. If playback stops unexpectedly, the error is shown
without clearing your review choices; try another sound. If it repeats, check
your Windows audio output and include the displayed error in your bug report.
Click the waveform to play from that point using the same player. For formats
the decoder cannot read, seeking falls back to Windows' built-in
audio support or an installed FFplay, MPV, or VLC; if the format cannot be sought,
the app explains why. If a sound opened in a default player, stop it there before
clicking the waveform again.
Long sounds may show a partial preview; a flat partial preview does not
prove the whole file is silent. If the waveform cannot be read, the strip
explains why. The waveform shows audio data, not whether playback is audible.
Packaged SoundFile supports WAV, AIFF, FLAC, OGG, MP3 and other formats supported
by its decoder. For formats it cannot read, an installed FFmpeg and FFprobe on
the system PATH can provide a bounded, sampled waveform; neither is downloaded
automatically. Some files or formats may still be unavailable.
**Review choices…** goes straight to the relevant approval when you have marked
only Favorites or only clutter. If both are marked, choose **Add Favorites…** or
**Review quarantine…**; these remain separate actions. Adding Favorites requires
confirmation with Live closed. Moving clutter reuses your last available
archive folder and shows its destination in the final preview; use
**Change folder…** there to choose another folder. The first move asks for a
folder. Nothing moves until you approve, and only successfully moved sounds leave the list.
Adding Favorites updates Live's red Favorites Collection and adds lasting,
removable protection. Cancelling or returning from review leaves unfinished choices marked.
Marking a Favorite only stages a choice; the subsequent approved save changes
Collection membership, not keyword tags. Both use Live's metadata files.
If several tag files exist but none has an entry for a selected sound, the save
adds the same new record to every existing file. It does not create another
sidecar or change other sounds' records. Matching records stay synchronized;
conflicting existing type records still need review. Failed saves keep your marks.

Placement issues alone do not appear in clutter review. Use **Review sound
categories…** for uncertain or missing routing evidence, including **Needs review**
and older **Other One-Shots** folders. A sound can still appear in clutter for an
independent file-name, length or other clutter clue; its location alone is not one.

Use **Find similar…** beside playback to deliberately look for related audio.
Exact and near duplicate comparisons are kept in their own review, not
automatically added to clutter reports. Clutter uses cached audio headers for
lengths and separately checks supported audio for listening hints. These clues
are not judgments of sound quality or proof that a sound is unwanted. Click
any column heading to sort; click it again to reverse the sort order.

Older Keep and "don't suggest again" decisions remain in effect until removed.
If any exist, **Review earlier decisions…** appears under **Check files…**;
rerun the report after removing them. Their history remains available. Sounds in Live's red Favorites
Collection are always excluded; other Ableton Live Collections are not checked
and do not provide this protection.
Quarantine preparation, optional tagged-sound review, final approval, and move
progress reuse one window. Manually Live-tagged sounds stay protected unless
explicitly included. Use **Select all**
or Ctrl+A (Command+A on Mac) to highlight the full list, then **Include selected**
to recheck them; nothing moves until the final preview is confirmed.
If a quarantine file already exists, the preview offers **Replace & move to quarantine**.
Its previous version is moved into a separate **Previous versions** folder first;
undo restores both files without overwriting an occupied path. A changed, linked,
unreadable or blocked destination is listed under **Need attention before moving**.
Stopping finishes the current replacement before stopping further sounds.
Previous versions remain until restored or deliberately removed; deleting history
or freeing duplicate-recovery space does not remove them.
Bulk quarantine moves reuse the serialized index connection and verified undo-log
cache used by Import/Organize, rather than reopening and reparsing them per sound.
Each sound still has its own durable commit, content checks, metadata transfer,
and recovery journal. Sidecar metadata is indexed once for each transfer's lookups.
In the clutter review, selecting one sound auditions it automatically;
double-click its row to try manual playback. **Stop** ends previews owned by the app.
This uses the same preview behavior as the Library tab. If playback falls back
to the operating system's default player, stop it in that player.
Use **Favorites…**, **Similar sounds…**, and **Clutter…** to switch between
the review views. The first visit offers the corresponding check; later switches
keep each view's results and marked choices. Successfully moved sounds are
removed from the views. Favorites remain protected, and near matches are never
selected automatically.
When several signals apply to one item, its review entry shows each reason
rather than presenting one hint as a conclusive verdict.
Word lists, custom filters, review profiles, and saved sound examples are no
longer used. Earlier saved word files stay on disk but are ignored. Instead,
**Search options…** offers name searches based on your own Favorites.
**Search options… > Similar names…** learns words again for you to review
before searching.
Clutter reports no longer learn names from the quarantine folder. Learned words compare file
names on this computer only; nothing is sent anywhere. Only confirmed exact
duplicates are preselected for archiving.

In the Favorites suggestion list, mark unwanted sounds as clutter, then use
**Review choices…** to review marked sounds and the quarantine preview. Check
its destination before approving any move. To find more sounds like one you
are reviewing, use **Find similar…**; it uses fingerprints and adds review-only rows.

Clutter checking does not run near-match or exact-duplicate comparisons. It
reads recording lengths from headers and checks supported audio in small blocks.
The first check can need substantial file access, especially for cloud-only sounds;
completed checks and unchanged lengths can be reused. Use **Stop clutter report** to cancel.
The previous finished review remains available after cancellation or failure.
There is no Quick/Full mode chooser.
Folder and file-name clues include folders with at least three audio files
averaging 5 MB, and recordings at least 3 minutes long when their length is available. The report also
notes possible related track parts, the same recording name in different
formats, numbered file sets, and names suggesting a full mix or loop. Numbered
files may be alternate takes or different sound layers, so that clue is
informational only.
These are inspection suggestions only; nothing is preselected for storage, and
folder size alone does not add individual files to the review queue. A large
folder also needs kit, construction, or track-part wording in its name to
create file suggestions. Length checks are unavailable when the audio file's
length cannot be read. Names such as “wet,” “processed,” “filler,” or “generic” are not
treated as proof that a sound is low-value; missing BPM/key information is an
organization issue, not a clutter verdict. The report does not yet assess
reverb-tail quality, low-end buildup, or mono compatibility.
Moves to the archive folder are reversible and use the existing undo/recovery journal.
Cleanup candidates still come only from the index. A read-only audit reports
unindexed and missing indexed audio and `.asd` analysis sidecars whose exact
neighboring audio file is missing; none are cleanup candidates. Age/stale
content and other sidecar types are not audited yet. ZIPs with a sibling folder
are compared byte-for-byte under strict entry, size, and count limits; only
exact content matches are reported, and originals are never removed. The audit
also summarizes recognized file roles and lists the largest and oldest indexed
audio files without applying a size or age verdict. Top-level `Imported` and
`Processed` folders receive a read-only inventory of file count, total bytes,
extension mix, nested-folder count/depth, a few top-level folder names and
metadata-reported audio duration where readable. Duration inspection is capped
at 1,000 audio files per root; unsupported, unreadable or over-limit results
are marked partial. Neither folder name creates a cleanup recommendation.
The optional pack-size review works on each containing folder, not these broad
library categories; no age-based filter is used to infer clutter.

The report also scans `.als` Live Sets under the selected library for direct
`FileRef` paths and reads embedded `.als` sets from `.alp` project packs.
`SampleRef` matches are reported as sample usage; additional non-`SampleRef`
paths are shown separately as informational matches and do not count as
verified sample use. `OriginalFileRef` history is excluded. Pack-internal
relative paths are not resolved; only explicit User Library and absolute paths
can match indexed audio. Project references are informational; audio with no
detected sample reference remains review-only and is never eligible for
automatic moves to the archive folder. The report can also scan `.als` files in one explicitly
selected folder outside the library; it never searches the rest of the disk.
The bounded scan supports up to 5,000 sets total, 1,000 packs, 20,000 entries
per pack, 64 MiB expanded per set, 2 GiB compressed per pack, and 512 MiB
total expanded XML. If a project cannot be read or a scan limit is reached,
usage is marked incomplete; the report distinguishes unassessed assets from
assets with no match.

Missing tags, file age, and lack of a detected project reference will remain
review filters rather than automatic archive rules.

`Imported` and `Processed` are not created by the current sorter routes. Their
read-only inventory does not establish provenance or usefulness; compare them
with the organized `Samples` tree and check project references/sidecars before
considering any reversible move. Do not delete either folder based on its name
alone.

New loop layouts default to role/use first, with BPM and key available as
optional facets. Existing saved BPM/key layouts are retained until changed.
The layout recommendation includes a read-only preview for audio loops,
suggesting broad drum/percussion, bass, melodic, vocal, FX/texture, and
kit/stem/phrase categories from filename/folder hints and manual Ableton tags.
Filename loop terms are matched as whole words, not arbitrary substrings.
For loop titles without a `BPM` label, a number immediately after `Loop`,
`Fill`, `Roll`, or `Groove` is also treated as the tempo; a following number
such as `_1` is not mistaken for another tempo.
Conflicting or missing hints go to a clearly named review category. To migrate
existing app-generated loop folders, save the layout, review Organize's exact
preview changes if desired, or run Organize directly; the normal undo path remains
available.
In **Rules > Sample overrides > Saved overrides**, create manual overrides in **Edit rules…**
to correct filing mistakes or express a preference. Optional suggestions scan only
when you choose **Refresh suggestions**, not when Rules opens, fingerprinting
finishes, or Import/Organize completes. Review loop and one-shot suggestions in the same
**Suggestions** view, distinguished by **Sample type** and **Status**. Saved overrides
have a separate view, so the two tables no longer compete for space. The initial
suggestion columns show the name clue, folder, agreement, sound check, type and status;
**More columns** reveals priority, matching pattern, source and how many sounds would sort.
**Refresh suggestions** finds
filename clues that would help file loops by role/use. A clue is offered only
when it is a known sound word (such as shaker, rhodes or cymbals) or your own
manual Live tags back it up; at least 20 loops must contain it, at least 95% of
them must not be contradicted by the rest of their names, and it must sort loops
that have no clear role today. The folder the app
already filed a loop into never counts, so a re-scan cannot reinforce an old
guess, and words that start most names in a pack are treated as pack names. Select one or
more (Ctrl- or Shift-click) to use or hide them; **Use all suggestions** rechecks the
selection within each sample type before approving that batch. One-shots and loops
are saved as separate batches; if a later batch fails, earlier saved choices remain
saved and the remaining suggestions stay available. Existing learned clues do not
train new clues. Accepted clues affect loop
classification only, not the folder levels; choose the layout in **Folder layout**.
Organize applies both to app-managed loop folders. **Stop using loop suggestion**
removes a clue without moving files and puts it in Hidden suggestions.
Hidden suggestions are not used or offered again on refresh. Open
**Hidden suggestions…** to restore one, then refresh its suggestions to recheck it;
restoring never activates a rule or moves files. Previously dismissed suggestions
are also available there. Refresh does not change clues already in use.
In Sample overrides, **Clear suggestions…** hides the shown pending one-shot and loop
suggestions without changing active rules or files; they can be restored from **Hidden suggestions…**.
Unclear loops remain in
**Needs review**; BPM and key stay optional.
A loop word or tempo in a name (including joined words like `Drumloop`) is a
fallback loop clue before one-shot sound rules run, unless the name says "one shot".
Import and Organize share audio-first planning: explicit Live Type tags outrank
local timing checks, which outrank name/folder guesses about loop versus one-shot.
CLAP identifies categories using fixed, text-derived references plus current,
explicit Live-tagged examples, never folder placements alone. Saved timing
results and fingerprints are reused for unchanged sounds; new or changed job
sources need fresh analysis. A first large import can take longer. No separate
whole-library fingerprint run is required. Import and Organize can analyze a
few sounds at once; destination planning still follows the original file order.
Stopping waits for any sound analyses already in progress before finishing.
Uncertain or unavailable categories
stay in place with a reported reason instead of a guessed destination.
Intentional custom overrides and unambiguous Live categories take precedence;
conflicting manual choices are held. Unchanged built-in audio name rules remain
saved but inactive until deliberately enabled as overrides. Analysis never
writes Live tags. Misfiled types can be
re-filed on the next Organize. Named stems,
song starters and full mixes also go with loops: a clear instrument or voice
determines the role, otherwise they go to **Kits, Stems & Phrases**. Explicit
demo tracks and MP3 names ending in "demo" go to **Samples > Demo Tracks**;
ambiguous demo-labelled samples are not assumed to be tracks. When no sound
override or Live tag applies, audio analysis chooses a category only when clear.
Custom loop folders are left alone. MIDI material and richer metadata-based
classification are not covered by this workflow.

To replace old sorting rules with the current built-in defaults, click **Reset all
rules…** at the top of Rules. This resets one-shot, preset and file-type
rules and stops learned loop clues, but keeps hidden suggestions, loop layout, exclusions,
and files unchanged. A "before reset" copy of your rules is kept separately so
routine saves can't push it out. **Restore rules…** next to it lists only saved
rule sets that differ from your current rules, with counts for each, and brings back
just the rules — exclusions, paths and loop layout stay as they are now.

Serum 2 user presets are routed to `Serum 2 Presets\Presets\User\<Category>\<Pack>`.
Nested vendor subfolders are flattened to the first meaningful pack root so
the destination does not grow unnecessarily deep, including older deeply nested
User presets when Organize runs. Name collisions are handled without overwriting;
native Serum resources and existing empty resource folders remain protected.

### Source safety

- Routing folders must be relative to the selected library. Absolute paths,
  traversal components and linked destination paths are rejected; valid nested
  routes support either slash style.
- Ordinary copies create destinations exclusively, verify content, and remove
  their own incomplete output after an I/O failure. Ordinary transfers now stage
  and verify audio before publishing a final filename, with interruption journals
  for audio and sidecar rollback; see transfer recovery below.
- Cancelled scans still complete the UI lifecycle. Organize reports incomplete
  previews and partial/cancelled cleanup rather than claiming the library is clean.
- Unresolved undo entries remain retryable. Completed entries are checkpointed
  when a partial undo finishes, so retry does not repeat those restorations.
  Keep the move logs and duplicate recovery files until recovery is complete.
- Ordinary Import and Organize reserve final filenames in stable source-path
  order before moving anything. Different contents receive ` (duplicate_name)`,
  ` (duplicate_name_2)`, etc. before the extension, matching category-review moves;
  existing names and sample numbering are not rewritten.
  Identical contents at the original or suffixed name are reported as duplicates.
  Planned duplicates wait for their destination's initial copy/move to finish.
  Copy keeps sources; Move merges duplicate tags and retains undo recovery.
  Hidden Live tags are preserved on ordinary copies and moves. Duplicate merges
  involving hidden Live tags are skipped to avoid losing those decisions.
- Preview logs show the exact destination filename and copy/move/duplicate
  decision (first 100 records). Content checks read the files, not just filenames
  or CRC32. Transfers refuse changed sources, changed duplicate targets, and
  newly occupied destinations instead of silently choosing a different name.
  Applying a reviewed plan rechecks every input and destination before transfers;
  preview again after external changes. Complete JSON export includes all planned
  transfers and skip reasons. Exported reports are for review, not resumable jobs.
- Moves no longer overwrite files that appear during transfer. Cross-volume
  transfers use the same staged, verified copies before removing the source.
  These protections do not replace backups or guarantee survival of power loss,
  filesystem corruption, or simultaneous external edits.
- Archive moves from the Library always exclude sounds in Live's red Favorites
  Collection and leaves manually Live-tagged files out of the move unless they
  are selected in the batch review.
  It explains items needing attention in its preview, preserves indexed tags and
  Ableton sidecars through the normal transfer journal, and leaves the move
  available to the existing undo/recovery workflow. The archive folder must
  be outside the active User Library so future scans cannot rediscover it.
  Destinations must be writable, non-linked folders; cross-volume moves use
  staged verified copies and require sufficient free space.
- `RULE_METADATA` exclusion entries are validated as non-empty regular
  expressions when configuration is loaded or edited; invalid exclusions are
  rejected rather than silently ignored during classification.
- Import skips ZIP files; extract packs before choosing the extracted folder.
  The summary reports ZIPs found in scanned folders. Undo / Recovery remains
  available for ZIP imports made by earlier versions; keep their recovery
  files and staging folders until no longer needed.

### One library job at a time

Within one running manager, library-affecting jobs now share exclusive ownership:
ordinary/Serum imports and previews, cleanup (including its backup), undo, nested
repairs, transfer recovery, Live tag saves, favorites/tag-state updates, index
rescans/metadata refreshes, and XO scans/builds. A busy warning names the active
operation; wait for completion or cancel it before starting another. Cancellation
retains ownership until the worker actually finishes. Backup-to-cleanup ownership
is continuous, including the decision to proceed after a backup failure.

Automatic Live metadata monitoring pauses while another operation runs, and
automatic rescans retry without opening busy dialogs. Read-only browsing and
search remain available. This deliberately serializes conflicting jobs even
when different library folders are selected because application/index state is
shared.

App jobs use a per-user process lock as well as in-process coordination, so
instances of this version cannot run conflicting library writes or startup
recovery at the same time. Older manager builds, Live, OneDrive, and external
editors do not participate in this lock; close them before tag writes or
recovery. Whole-job restart reconciliation is not supported.

### Transfer recovery

Ordinary imports, cleanup, nested-file repairs, and ordinary move undo use a verified staging
copy on the destination filesystem. A durable per-transfer JSON journal records
audio identities and the before/after bytes of changed Live sidecars. Final
filenames are published without replacement; the original audio stays until
sidecar writes succeed. A move temporarily needs space for another full copy.
Filesystems must support hard links or (on Windows) a no-replace same-volume
rename; unsupported publication fails explicitly rather than using overwrite.
Complete Serum resource imports retain their separate copy-only implementation.

After an unexpected exit, close Live and let any other manager operation finish
before restarting the manager. On startup, it automatically checks the active User
Library and paths referenced by the app's move history, including original
folders outside the User Library for interrupted undo operations. Recovery runs
in the background before the Library rescan: unfinished transfers are rolled
back, committed transfers are kept, and associated index/undo state is replayed
when the journal contains enough application intent. The app reports recovered
records and any entries retained for review.
If an interrupted tag-editor save is found, the app warns and postpones automatic
transfer recovery; close Live and use **History / Recovery > Retry recovery**
to review the records, then restart the manager after resolving the tag save so
the postponed transfer checks cover all move-history locations.

Changed or conflicting files and invalid records are not silently replaced.
Use **History / Recovery > Retry recovery** to review and retry retained recovery files.
The history list includes completed entries. **Clear completed history** removes
only logs whose undo is fully finished and have no pending recovery journal;
entries tied to unfinished recovery, recovery journals, retained recovery audio,
and backups are kept.
Older journals without application intent can restore audio, but require a
Library rescan to rebuild index state safely. The automatic process is per
transfer, not a restart or resume of an entire Import or Organize job.

- Unfinished transfers roll back their audio and changed sidecars. Transfers
  already marked committed are kept; only their recovery files are cleaned.
- Changed audio, changed sidecars, linked paths, corrupt records, or uncertain
  ownership are not silently replaced. The activity log names retained journals.
  Recovery can be retried after resolving conflicts.
- Recovery journals/staging audio live in
  `Ableton Folder Info/ALM Transfer Recovery` beside the destination.
  Do not remove these while recovery is outstanding. New transfers involving
  the same source/destination folder are blocked until its journals are resolved.
- New application transfers also record their index destination and exact undo
  record before changing audio. Journals stay until SQLite changes commit and
  undo state is reconciled. Confirmed recovery automatically replays committed
  transfers' classification, favorites, retained tag states, and Live-tag cache.
  Rolled-back moves are removed from the outstanding undo count.
- Ordinary move undo records its reverse transfer in the same way. Retrying Undo
  first reconciles associated pending application journals, so it does not repeat
  an already committed restoration.
- Keep the original manager/profile directory, SQLite database, move logs, and
  duplicate backups. Recovery refuses a different index/profile or missing,
  changed, or ambiguous undo record. If index/log reconciliation fails, audio
  already committed stays in place and the journal remains for retry.
- **Older journals without application intent still require a Library rescan.**
  They cannot reconstruct missing classification/undo intent safely. Completed
  duplicate-merge undo is supported through the normal History / Recovery
  workflow, but interruption recovery during duplicate-merge undo, full Serum
  resource copies, and whole-job restart/reconciliation are not covered by the
  application replay protocol.

Automated tests terminate a separate process during copying, publication,
sidecar writes, source deletion, SQLite commit, undo checkpoints, and recovery
itself, including interrupted ordinary undo. They establish those
process-interruption cases, not guaranteed power-loss durability on OneDrive,
network drives, or every filesystem. Comprehensive job/index crash
reconciliation is not covered.

## Distribution status

The published candidate is **v2.2.0-rc.12** for Windows x64, macOS Apple Silicon
and macOS Intel. It is an unsigned prerelease for testing, not a trusted/signed
stable distribution. Automated source, bundled-code, native fresh/upgrade and
extracted-package checks passed for all three targets. See
[candidate release notes](RELEASE-NOTES.md) for changes and known limitations;
hands-on audio-device and Live/Serum/XO acceptance remain separate.

Download the published [v2.2.0-rc.12 release](https://github.com/grantdempsey/ableton-library-manager/releases/tag/v2.2.0-rc.12)
for Windows x64, macOS Apple Silicon, or macOS Intel. Compare your archive with the
release's `SHA256SUMS.txt`, then extract the complete ZIP before running.
These are unsigned community builds: Windows binaries are not signed, and Mac
apps are not Developer ID signed or notarized. OS protections may block them.
**Do not disable or bypass Windows Application Control, Gatekeeper, or other
protections.** Record any block; the documented Python source workflow is an
alternative when appropriate. Keep backups and start with disposable content.

The downloads come from the immutable release tag; later documentation or
development changes do not replace those binaries. All three public archives
were downloaded and checked against the published checksums, exact source
identity and manifest. Prior evidence is in [RELEASE-HISTORY.md](RELEASE-HISTORY.md);
release identity, validation and remaining limits are in
[RELEASE-HANDOFF.md](RELEASE-HANDOFF.md).

**Full tagging parity is not complete.** Library is an editable sound browser;
the separate read-only Ableton catalog viewer and source switch have been removed.
Live tag editing, reviewed batches and database-backed vocabulary suggestions remain.
Racks, presets and other non-audio items do not have an end-to-end editing workflow.
Non-audio write acceptance in Live, virtual device/plugin coverage, full plugin
Format coverage, and native global custom-group/tag lifecycle operations remain
open. Serializing a sidecar successfully is not proof that Live accepts it.

For current release blockers, safety boundaries, the manual test checklist, and
where to resume development, see [RELEASE-HANDOFF.md](RELEASE-HANDOFF.md).
[RELEASE-AUDIT.md](RELEASE-AUDIT.md) is a historical audit; its findings are not
a current unresolved-issue list.

## 🏛️ System Features
- **Platform support:** Includes Windows and macOS path handling. Native Apple Silicon
  and Intel validation passes on macOS 15 for source `e74f77b`, including the
  optional-preview change. Hands-on native input, older macOS releases and
  full Live acceptance remain unverified.
- **Explicit library paths:** Remembers the selected User Library across tabs/builds
  and recognizes common OneDrive Documents locations. This does not isolate files
  from synchronization or prevent cloud locks; Live, OneDrive and external tools
  remain outside the manager's operation lock.
- **Background Execution:** Leverages multi-threaded workers to execute tasks without freezing the interface.
  Closing the app requests a safe cancellation and lets the current file finish before shutting down.
- **Safe Smart Learning:** Repeated metadata-backed filename evidence is persisted as reviewable rule
  candidates. Candidates are never activated automatically. Collecting naming evidence can be
  disabled under Rules > Sample overrides > Saved overrides > Edit rules without disabling sound matching or suggestion scans.
- **Configuration recovery:** The engine's rule-settings writer validates changes and saves atomically. The
  previous valid configuration is kept as `library_config.json.bak` so a malformed or interrupted
  update can be recovered instead of silently falling back to incomplete settings.
  Exclusions and Rules now use that writer too. In-process configuration updates
  are serialized, and temporary files are unique.
- **Rules transactions:** Profile import, rule deletion, file-type addition,
  folder changes, default restoration and loop-layout saves stage changes
  before persistence. Failed saves leave active rules unchanged and never show
  import success. Unrelated profile fields are retained and concurrent disk
  changes during staging are refused.
- **Native Mac safeguards:** File operations preserve POSIX read permissions;
  startup rescans defer while metadata editing is active instead of opening a
  blocking dialog. Explicit manual rescans still explain when editing is busy.

---

## 🎛️ Workspace Layout Modules
1. **Home:** A simple starting point with optional preview. Library status
   suggests one **Next step** from where your library is: choose a library, index sounds, review
   fingerprint sounds, or review your sounds.
2. **Library:** Find and audition indexed sounds, review assigned tags, and edit selected sounds in a dedicated tag editor.
3. **Rules:** Choose **Folder layout**, manage **Sample overrides**, set destinations for presets, racks and MIDI in **Other file rules**, or manage **Folder exclusions** for folders the app should leave alone. Sample suggestions are optional.
4. **Import:** Extract ZIP packs first. Use **Choose folder…** to select the
   extracted folder. Choose Copy or Move, then import or preview.
5. **Organize:** Clean up an existing library after reviewing the available safety options.
6. **Integrations:** Prepare categorized sample folders for XO using the existing folder builder.
7. **Advanced:** Optional Ableton Options.txt settings for experienced users;
   performance logging remains internal.

While Import or Organize runs, progress shows whether files are being planned or
moved and how many are complete. A latest filename is a recent example, not
another file operation.

## 🧠 Smart learning workflow

The current learning foundation is intentionally conservative:

1. A file must be classified from Ableton metadata before its naming tokens become evidence.
2. Evidence is accumulated across runs instead of resetting after each import.
3. A token/category pair reaching 20 observations becomes a pending candidate.
4. Pending candidates are stored separately from `DRUM_KEYWORDS`; they do not change sorting until explicitly approved.
5. Generated expressions are escaped with `re.escape()` and compiled before being stored.
6. Historical observations alone cannot authorize a rule. Refresh suggestions from
   the current Library to establish current file evidence before approval.

This staged workflow prevents a single sample pack or a noisy filename from silently changing the active taxonomy. Optional classification previews show the proposed destination and reason before a file operation.

Refreshing suggestions scans unmatched one-shots throughout the current User
Library's `Samples/One-Shots`, including **Needs review** and older
**Other One-Shots** folders. It can add newly supported
candidates, update evidence and examples for pending candidates in that Library,
or mark unsupported pending candidates for that Library as stale; a later scan
can restore them. Historical candidates without a recorded Library scope may
also be marked stale on the first completed refresh. A refresh never activates
a sorting rule or moves files. It runs automatically when the Rules tab opens
and after imports or Organize operations. To refresh manually, use
**Sample overrides > Refresh suggestions**, beside the results.

## 🔎 Classification preview

**Preview** runs the same classification logic as execution without moving,
copying, deleting, renaming or cleaning up library files. It also leaves the
profile, asset index and sidecar tags unchanged; missing indexes are not created.
WAL-mode indexes are read from a verified disposable snapshot, including committed
WAL entries, so SQLite cannot create bookkeeping files beside the real index.
Concurrent snapshot changes are reported rather than ignored.
Automatic timing logs and operation locks remain local operational bookkeeping,
not library/index writes.
Each preview record reports:

- Source filename
- Proposed destination
- Classification reason, such as `filename_rule`, `ableton_metadata`, `file_extension`,
  `loop_name_or_metadata`, or `audio_fallback`
- A confidence estimate for the classification

When sounds are fingerprinted, the Organize preview then checks each planned standard one-shot
folder in the background and adds an advice-only card when most of its checked incoming sounds
sound like another folder (at least 5 checked, under half agreeing). It never changes the plan;
**Skip sound check** shows the preview immediately.

The preview is written to the execution console, with the first 100 records displayed directly
to keep the interface responsive for large libraries. Use this mode before Move Mode when
reviewing new rules or unfamiliar sample packs. **Save plan** saves the complete
JSON plan, including final filenames, duplicate/collision decisions, skipped paths
and reasons, metadata inputs and routing settings. Export outside both source and
destination; existing reports cannot be overwritten. Unlike timing logs, exported
plans contain paths and tag values: share them only deliberately.

When an optional reviewed plan is applied, Import or Organize regenerates and
compares it before any transfer. The default one-pass actions plan and execute
without a separate review run. Both paths check file inventory, size and
modification time, routing/profile settings, sidecars, index tags and
destinations. Exact hashes remain in use for duplicate decisions and move/undo
recovery. Destination-sidecar identities are included too, so a changed
duplicate target's tags cannot silently alter an approved merge. Changes
detected during planning abort the whole pre-write phase, not only the affected
file. External tools can still change files after validation.
This is not whole-job resume or power-loss durability certification.

### Live tags in previews

Import and Organize previews now read current manual Live sidecars by **full sample
path**, rather than matching assignments by filename or relying on the index cache.
For mapped Sounds and Drums hierarchies (for example `Drums|Snare|Rim`,
`Sounds|Piano & Keys|Synth Keys`, or `Sounds|Bass|808 Bass`), previews show the exact assignments, a suggested one-shot
destination, and whether that evidence agrees with or conflicts with the normal
classification. Specific subtags refine their parent rather than adding a second
vote; distinct sound types remain ambiguous. Drums percussion subtags retain their
percussion role instead of using a leaf such as Bell as a melodic instrument.
Character, Genres, Function, Format, MIDI Tools, unknown categories, generated labels, and automatic/factory Live classifications
are not sound-type evidence.

These are **separate recommendations**, not new routing instructions. Existing rules
retain their precedence; loop classification is
not replaced with a one-shot destination. Preview and actual execution still use the
same normal routing plan. Organize also shows recommendations for tagged samples
that would remain in the catch-all folder. Already organized non-catch-all folders
retain their existing protection from reclassification.
`Type|Loop` and Drums loop hierarchies block one-shot recommendations, as does the
legacy `Sounds|Loop` assignment. Kits, multisamples and impulse responses receive
no audio one-shot recommendation; non-audio items never get an audio one-shot
destination. A Type role alone does not invent an instrument. `Type|One Shot` does
not silently override an existing filename loop classification.

The Rules scan proposes filename words for one-shots that no current rule
handles. A word from the filename alone is offered only when it is a known sound
word, at least 20 samples contain it, and at least 95% of those samples are not
contradicted by another sound word in the same name. Unknown words need your own
manual Live tags. Folders, including the one the app filed a sample into, never
count as evidence, and words that start most names in a pack are treated as pack names. Filename loops and non-one-shot roles are excluded
from manual-evidence learning. Filename-only fallback proposals cannot bypass
mapped manual evidence.
Only manual assignments supply these
labels, never the app's generated category or name tags. As with other suggestions,
pack-name coincidences still require human review.

Candidates retain their source, supporting tag hierarchies, sample counts, example
filenames, Library scope and scan thresholds in the profile. Nothing becomes active until **Use this suggestion** (or **Use all
suggestions**) is chosen. Ctrl- or Shift-click to select several suggestions and use or
hide them together; after each decision the next suggestion is selected. Approval creates a normal filename rule; it does not write
Live tags or move sounds immediately. Scan-based candidates are rechecked against
current files, manual sidecars and rules before approval, using
at least 20 supporters and 90% agreement, or stricter saved thresholds. The recheck reads only
files whose names contain the selected words, so it usually takes about a second. Rechecks run in the background;
counts/examples are refreshed on successful approval. **Use all suggestions**
validates the whole selection before saving any rules: one stale candidate blocks
the selection rather than partially approving it. A profile change detected during
review also aborts without overwriting it. Preview again before running cleanup.

Malformed or unreadable sidecars abort classification before file processing and
report an error; Rules reports failed evidence refreshes instead of treating them as
an empty scan. Pending rows remain snapshots until refreshed or reviewed; they are
not silently removed after external tag changes. A successful **Refresh suggestions**
updates matching candidates and retires unsupported pending candidates in that
Library scope. Retired entries remain stored and can become pending again if a
later scan supports them; dismissed entries are not reset. Failed/unavailable
scans do not retire candidates, and stricter saved thresholds remain enforced.
Older scan-based candidates missing scope/thresholds must be refreshed before
approval; dismissal remains available. Historical pending candidates below 20
supporters are retained but hidden and cannot be approved, even through bulk or
direct approval. Legacy learning-count candidates use accumulated observations,
not a reconstructible distinct-file scan. They must reach 20 to appear for review,
but approval requires refreshing into verified current-file evidence.
XO does not flatten cached Live or generated tags into keyword hints. Its
folder builder preserves existing library categories as described below.

### Loop folder layout

The **Loop folder layout** advisor recommends flat role/use folders only:
`Samples\Loops\<Role / use>`. It does not suggest BPM or key folder levels.
It checks your loops in the background (closing the window stops the check)
and summarizes how many have a clear role and how many need review. It reads
fresh manual sidecars, so manual role tags count toward the role/use figure.
**Save** selects role-only folders; **Organize** applies the saved layout through
the normal preview and move workflow. Opening the window does not change saved
settings or move files. Existing layouts remain supported through
**Advanced layout…**, where optional levels can still be selected manually.

The recommended layout and coverage describe the fallback filename rules, not
predictions from the automatic audio type check or a substituted tag-based plan.
A failed sidecar read displays an error
and leaves **Use recommended** disabled rather than recommending from partial data.

**Reset all rules…** at the top of Rules starts over with the built-in
rules for loops, one-shots, presets and file types without scanning suggestions.
Files, the loop folder layout, folder exclusions and hidden suggestions
are unchanged; undo it with **Restore rules…** beside the reset button.

### One editable Library, shared Live vocabulary

Library no longer includes a read-only Core Library/Packs viewer, a catalog source
switch, or app-only saved searches. The workspace stays focused on finding and
editing indexed sounds. Legacy app-only tag rows remain stored but are inactive.
Favorites follow Live's red Collection, and other Live Collection assignments are
shown alongside manual Ableton keywords.

The read-only Live database adapter also supplies a snapshot of Live tags for
indexed sounds, including automatic tags when present. The Library combines those
with sidecar assignments in one Live tag list, without double-counting. Library checks
one detected database on opening and after a scan; use **Reload tags from Live** after
changes in Live. If multiple databases are found, choose one explicitly with that
button. **Stop Live catalog** cancels a refresh and retains the previous snapshot.
The freshness line reports failures and when the snapshot was taken. Manual sidecar
monitoring is separate and does not automatically refresh the catalog. It does
apply current hidden decisions to the retained snapshot; removing a hidden decision
can reveal a tag still present in that snapshot, which may itself be out of date.

Catalog tags are searchable and filterable and do not affect Favorites or routing.
The editor lists both sidecar assignments and catalog tags; removing or renaming
an automatic tag writes a hidden decision for the selected sounds, and a rename
also writes the replacement as a manual assignment. Folder-inherited tags cannot
be removed or renamed per sound here; change the folder tag in Live instead.
The snapshot contains only exact indexed
path matches; it is not guaranteed to include every tag Live displays, particularly
folder-inherited tags. It never writes Live's database or turns factory content into
editable library items. **Edit Live tags… → Change suggestion source…** can also
choose the database used for tag suggestions.

Two-way tag parity is not yet verified. Close Live before saving tag changes. In
testing, an app-written tag did not appear in an already-open Live session, even
after reselecting the sound; it appeared after reopening Live and indexing. One
folder-inherited tag also appeared in both Live and its catalog, but this does not
establish parity for all folder tags. In a disposable test, Live removed a tag
while an older sidecar still contained its manual assignment; the manager may
therefore display a tag that Live removed. Check changes in Live before relying
on them; do not assume they have synchronized. In that same fixture, an earlier
restore disappeared after another Live restart. With the current tag-editing code,
the restored tag remained visible after two Live launches and indexing. This one
test does not establish reliable restoration in every situation.
In a disposable test, Live's One Shot filter excluded a sound with an app-written
hidden decision while showing an identical control after indexing and another
restart. This does not establish parity for all automatic or inherited tags.
In another disposable test, Live still displayed a folder-inherited tag despite
a per-sound hidden decision. The editor therefore refuses that removal or rename
when the catalog identifies the tag as inherited.
An isolated Windows packaged-build check also confirmed that Live displayed a
manual tag added by the app and showed an automatic One Shot tag unchecked
after removal, then checked after restoration. Restoration cleared the hidden
decision and added a manual assignment. These focused checks do not establish
full parity or resolve conflicting-sidecar precedence.

### Library hints and XO folders

Custom manual assignments are not limited to Sounds. The single Live tag editor
offers an editable group selector covering the
verified catalog groups: Character, Clips, Creator, Devices, Drums, Genres, Grooves,
Key, Sounds, Tunings, and Type. Existing custom groups from indexed manual
assignments are also suggested, and you can type a group explicitly.
Opening a tag/group suggestion list loads Live's stored hierarchy vocabulary in
the background, including unused tags, custom groups/subtags and hierarchy values
stored in metadata. Suggestions serve all actions in the same editor;
they do not assign tags or count as manual evidence. A single detected
Live database is selected automatically; with multiple databases, use
**Change suggestion source…** in the Live tag editor to select one.
Read errors are reported and retain the previous vocabulary. Derived browser
fields are not added as writable tag suggestions.

A plain label uses the selected group (`Genres` + `My style` becomes
`Genres|My style`). An explicit hierarchy always keeps its own group, even when
the picker differs. Plain rename targets use the selected group; use a
full hierarchy to rename across groups explicitly. Changing the group invalidates
the review, and queued actions retain their already-qualified hierarchies.

These are per-file sidecar assignments, not edits to Live's global vocabulary.
Custom groups and field-like categories are not guaranteed to appear in Live merely
because a hierarchy can be serialized. Format, Function and MIDI Tools are read-only
browser fields, not supported custom keyword groups. Factory/Core Library and
Packs are not added to the editable browser by choosing a vocabulary database.
Descriptive groups such as Genres or
Character do not become automatic routing or manual sound-type learning evidence.

Selecting all matching sounds also works with an empty search (the whole indexed
library). Large selection tag summaries load in the background, with editing
temporarily disabled until validation completes. Clear or change selection without
waiting; obsolete summaries are discarded. Select sounds in the results with
Shift or Ctrl (Command on macOS) to build a multi-page selection.

Use Tab and Shift+Tab to move between controls. The main tab bar has keyboard
focus at startup; use its arrow keys or Ctrl+Tab to change pages. Confirmation
dialogs start on their safe default action.

The existing dark theme now uses consistent control typography, visible disabled
states, and keyboard focus accents throughout the app. Library search expands with
the window while preserving compact tag-list space. Advanced settings groups have
clearer visual boundaries; option explanations are available on keyboard focus as
well as hover. These visual updates do not change any options or routing behavior.

In **Integrations → Build XO folder**, choose an output folder, **Scan**,
select the categories you want, then **Build folder**. The builder preserves the
immediate category under `Samples/One-Shots`, including custom folder names:
`Cymbals & Crashes` stays `Cymbals & Crashes`, regardless of filename keywords.
Nested subfolders are flattened into that category in the XO output.
Audio in `Needs review`, older `Other One-Shots` folders, directly under `One-Shots`, or elsewhere in the library
uses the existing filename/folder keyword fallback; unrecognized files are skipped.
Fallback results use the shared library category names: for example, 808 sounds
join `808 Sub Bass` and cymbals join `Cymbals & Crashes`, rather than creating
parallel XO-only categories.
Previously saved custom XO keywords remain available to that fallback, but cannot
override an existing category.

Loops identified by `loop`, `loops`, or `lp` in filenames/folders are excluded
unless **Include loops** is checked. This is name-based filtering, not audio
analysis. Changing that option rescans; scan failures disable Build and report
the error. The resizable builder has a scrollable category list.
The separate XO keyword editor, learning suggestions, manual Live-tag override
and Evidence controls have been removed from this workflow. Live tag editing and
library hints elsewhere in the application are unchanged.

Building uses the reviewed scan snapshot. Files are hard-linked where possible
and copied otherwise; hard links share contents and are not independent backups.
Use the default **XO Samples for Filters** directly beneath your home folder
on Windows or macOS, outside the User Library and cloud-synced folders. On the
same filesystem as the library, hard links can avoid duplicate audio storage.
For a library on another drive, a dedicated local output folder on that drive
is also suitable.

Successful rebuilds replace the entire managed output with the current selected
categories, removing outdated groups. A replacement is built separately before
switching it in; failed or cancelled builds leave the previous output intact.
Destination checks run in the background. While building, the dialog shows the
current phase (checking old output, creating links/copies, verifying replacement,
switching folders or cleanup) and file/byte progress. Cancel stops
before publication and keeps previous output; final switch/cleanup finishes
safely once publication starts. Unchanged verified file hashes are reused within
the job, with file identity/change-time checks, rather than rereading all audio
for each later verification. Large first-time verification still needs disk reads.
The first replacement of an older unmarked folder requires confirmation.
Every rebuild retains the previous output in a sibling `.previous-...` folder
and reports its location. Once checked,
that folder can be removed manually; do not confuse it with original library
content. Later rebuilds refuse output changed outside the builder rather than
silently deleting manually added or edited files. Choose a new destination if
you need to preserve such changes.

Select the output folder in XO and verify the sounds. Originals, manual
sidecars, and manager rules are not changed by the builder. File failures report
source, destination and filesystem error (first 25 in the dialog). Close XO
while rebuilding if it is holding generated files open. The internal
`build_folder` helper remains additive for compatibility; the Build XO folder
interface uses managed replacement.

## ⚙️ Rule lifecycle

Drum rules support lifecycle metadata under `RULE_METADATA` while retaining the legacy
`DRUM_KEYWORDS` mapping:

```json
"RULE_METADATA": {
    "\\bkick(s)?\\b": {
        "priority": 100,
        "enabled": true,
        "exclude": ["\\bloop\\b"]
    }
}
```

- Higher priority rules are evaluated first.
- Disabled rules remain visible in **Rules** but are skipped during sorting.
- Exclusions prevent a rule from matching a filename or source path.
- Legacy rules without metadata remain enabled and receive a stable fallback priority.
- **Rules** includes enable/disable actions and a representative conflict check.

Learned candidates are approved with a default priority of 50, so they do not automatically
override high-priority built-in rules.

## 🏷️ Persistent asset tags

Classifications and tags are stored in a local SQLite database at `library_assets.db`. It uses write-ahead logging (`library_assets.db-wal` and `-shm` sit beside it), so Library pages keep reading while a scan, duration check or catalog refresh writes, instead of failing with "database is locked".
This keeps asset history separate from portable rule configuration:

- `assets` records the normalized path, file identity data, destination, classification reason,
  confidence, and last update time.
- `asset_tags` stores generated classification metadata, manual Ableton assignments
  and Collection memberships read from sidecars, and a favorite marker for Live's
  red Favorites Collection. Legacy app-only rows remain dormant for
  recovery compatibility and are excluded from visible tag APIs.
- `live_catalog_tags` stores the separate read-only catalog snapshot; it is excluded
  from classification and routing and from older builds' persistent tag view.

The index is updated during scans and file operations. Re-indexing an asset refreshes
generated tags and Live sidecar assignments, and replaces stale generated tags
rather than creating duplicates. Preview itself does not index assets. When an asset is moved into the library, its existing
index record and Live Collection memberships move with it instead of leaving a duplicate source record. Copies
remain represented at both paths because both files still exist. Preview output displays
the visible tags for each record, making it possible to inspect Ableton metadata and
classification before changing files.

The **Library** tab exposes the indexed User Library directly. It supports:

- Searching by filename or path
- Filtering by an exact tag
- Viewing the sound folder and all tags in the main preview
- Viewing the full file location in the optional details popup
- Viewing and filtering generated tags, manual Live tags, catalog tags, and Live Collections
- Adding/removing sounds from Live's red Favorites Collection

App-only custom tags are not a feature. Legacy app-only tag rows remain dormant
in the database for recovery compatibility; they are not shown, searchable,
exported, or used for classification and routing.

The browser only shows sound and MIDI records whose paths are inside the configured Ableton
User Library. On Windows, the app checks both local Documents and the OneDrive Documents
location and uses the existing folder. Preview records are shown in the operation
review/export, not added to the Library browser. Tag counts use the same boundary. Library reads the existing index so the page stays
responsive; use Import or Organize to discover and index new files before browsing them.
The results table shows the file name and its folder relative to the User Library; the
inspector repeats the selected sound's folder.

The interface uses a dark neutral surface hierarchy with quiet borders around grouped
controls. Green indicates active or successful states, gold is reserved for status or attention,
and lavender indicates enabled tags and favorites. Buttons use the same role system throughout:
green for constructive actions, charcoal for neutral navigation and playback, and red for
destructive actions.

Search ignores uppercase and lowercase differences, including in accented names and tags.
Use **Apply filter** or press **Enter** in the search box to run a search without rescanning
the library. Favorite uses the same lavender visual treatment as enabled tags. The results
summary shows the visible results for the active search, collection, and tag filters. Tag
counts, collection totals, and the overall indexed-library total load from the indexed User
Library in the background so collection navigation stays responsive.
Import and Organize execution completion (including undo and nested-folder repairs)
invalidates the browser's cached results and counts. They reload immediately if the
browser is visible, or when you next open Library, without another filesystem scan.
Your search, collection, and tag filters are preserved, and paging returns to the first page.

After deleting files with another tool, use **Library > Rescan library** to
update the index and its counts without moving any files. Rescanning discovers new sounds
and removes records and tags for confirmed-missing files inside the selected library.
The app says when the scan starts and finishes. Large libraries may take a while;
audio files and Live tags are not changed by the scan.
Completed Import and Organize operations also remove missing records in their destination
library. Existing Live Collection assignments and dormant legacy data are retained.
Old app-only favorites are not migrated to Live. Unavailable libraries or access errors
are reported rather than treated as deleted files.

Generated filename tags use the `name:` namespace and remain separate from routing rules. For
example, `dark_kick_v2.wav` produces `name:dark` and `name:kick`; these tags improve discovery
without causing unexpected reclassification.

### Synthetic performance baseline

Run the disposable benchmark harness from the repository root:

```powershell
python tests/benchmark_workloads.py --indexed-files 10000 --io-files 500
```

The harness emits JSON and removes its generated libraries, profile, index, lock,
and archive when it exits. On Windows 11 (build 26200), Python 3.14.8, SQLite
3.50.4, one run with 10,000 indexed records and 500 16-KiB files measured:

| Workload | Result |
|---|---:|
| First indexed page query (100 rows plus next-page probe) | 39 ms; 92 KiB peak Python allocation |
| Warm one-result search query (median of 5) | 46 ms; 7 KiB peak Python allocation |
| Unchanged Live sidecar poll across 10,000 records (median of 5) | 269 ms |
| Verified backup of 500 files / 8.2 MB | 2.06 s |
| Cancellation to worker completion, after 2 preview files | 6.6 ms |
| Copy import of 500 files / 8.2 MB | 26.6 s (18.8 files/s) |

These are a local synthetic baseline, not universal budgets or a full UI-rendering
measurement. Query memory uses `tracemalloc` and excludes native SQLite allocations.
Repeat on representative storage and supported platforms before setting performance
budgets or optimizing.

### Save a read-only benchmark of your library

Use the existing app index and save a new JSON report outside your User Library:

```powershell
python .\tests\benchmark_workloads.py --library "C:\path\to\User Library" --report "$env:USERPROFILE\Desktop\library-performance.json"
```

Use your actual library path. The default index is the app's current per-user
`library_assets.db`; `--index "C:\path\to\library_assets.db"` selects another existing
index. Rescan the library in the app first if its index is missing or stale.
`--search "kick"` chooses the warm-search query and `--repeats 5` controls sampling.
On macOS/Linux, use your native library and report paths.

This mode reads a temporary SQLite snapshot of the index and reads Live sidecars,
including ancestor metadata folders used by normal polling. It does not import,
move, preview, back up, rescan, or modify your real index or tags. If sidecars
change during sampling, the benchmark fails rather than refreshing the cache.
Pause other library operations and Live tag edits for a stable measurement.

The report includes a UTC timestamp, platform/runtime versions, counts, query and
poll timings, and Python allocation peaks, but excludes library paths, filenames,
tag values and search text. It cannot overwrite an existing report or write inside
the selected library. This standalone report is separate from automatic app timing logs.
Snapshot queries exclude UI rendering and use a temporary database on the system
temporary filesystem, so they do not measure the original index drive's cold-read
performance. The report stays local; no upload is performed.

### Automatic performance logs from normal runs

No benchmark command is needed for normal app use. **Import/Organize** (including
previews and Serum resource copies), verified backups, Library page rendering/search,
and Live sidecar polling automatically write local JSON-lines timing records.
Unexpected interface errors also show a notice and write the error type and code
location to these local records; the records omit error messages, library paths,
sound names and contents, and are not sent automatically. If a record cannot
be saved, the notice says so. A traceback printed when running from a terminal
may contain private details, so review it before sharing.
Import/Organize records include file counts, transferred bytes, throughput, outcome,
and cancellation-request-to-worker-finish latency when applicable. Backup records
include file and source-byte counts. Browser timings include the query, counts and
widget update work, but not asynchronous sidebar completion or display repaint.
Completed-file throughput includes verified duplicate skips; byte throughput counts
only actual transfers. A separate processed-file rate covers preview work as well.
New records break browser work into page/count queries, row insertion and selected-item
display, and sidecar polling into index scope, fingerprint and refresh phases. These
timings locate bottlenecks without extra scans or weakening transfer verification.
Live-tag monitoring builds its folder scope once per distinct sample folder
rather than repeatedly expanding the same ancestors for every sound. It still
checks the same folders and metadata.
Import records also separate planning, pre-write approval validation and transfers.
Validation rechecks the source inventory and all planned identities before starting
any transfers; its cost is measured rather than hidden in copy throughput.
Unfiltered All sounds pages reuse the exact loaded sidebar count until rescan.
In the reviewed real log, that count query cost 0.283 s median; on an 82,215-record
fixture it cost 233.9 ms versus under 0.007 ms for reuse. This is not a measured
end-to-end speedup on your library. Filtered counts and Live SHA checks are unchanged.

### Adding sounds: cancellation, undo and previous skipped folders

Choose **Copy (keep originals)** or **Move (remove originals)**, then use
**Import now** for a one-pass import or optionally preview first. Copy is the
default. Import includes supported audio and explicitly allowlisted, configured
preset formats and MIDI; unknown resource formats are skipped. For an ordinary
folder containing ZIPs and unpacked files, Add new sounds imports supported
unpacked files and reports ZIPs found in scanned folders as skipped. Extract
the ZIPs before importing their contents. The source and destination folders
must not overlap. Complete Serum resource folders remain copy-only; extract and
remove ZIPs from that resource tree before importing it. Audio wavetables,
multisamples and impulse responses can also have supported audio extensions.
Review the preview and add folder exclusions under **Rules > Folder exclusions** as needed.
Excluded folder names are displayed in lowercase; capitalization does not
affect matching, and saved names retain their original spelling.
Move asks for confirmation because installed presets may break when their sample
paths change. Complete Serum resource roots keep their copy-only safeguards and reviewed plan
within the **Add new sounds** workflow.

**Cancel import** requests a safe stop: in-flight transfers finish, but new files
are not started. Completed copies remain; completed moves can be undone.
**History / Recovery** contains **Undo Move import…**, separate from the
**Add new sounds** choices. It lets you choose the recorded import log (stored in the
per-user `move_logs` folder), review its date, original folders and remaining file
count, and restore its moves and duplicate merges. Changed, missing or occupied
paths are not overwritten; unresolved records remain for retry. Preview and Copy
imports, including Serum resource copies, are not removed by this action.

Rules > Folder exclusions uses the shared per-user profile across builds. If a registered
older profile contains unreviewed exclusions missing from the current profile,
Import/Organize is blocked rather than silently processing those folders.
Use **Rules > Folder exclusions > Review previous exclusions** to explicitly merge exclusions,
leaving other settings unchanged. If an older build was never registered, select
its `library_config.json` using that action. Legacy profiles remain untouched;
no arbitrary folders on your disk are searched automatically.

Diagnostics run in the background without controls on the Advanced page. For
support/development, logs can be retrieved manually from
`performance_logs` beside the app's asset index, normally in its per-user data
directory. Each app session has its own file and session ID; each record includes
a UTC timestamp, platform/Python version, elapsed seconds and numeric measurements.
Files rotate at 2 MiB, keeping one previous segment per session. Automatic retention
targets inactive, marked sessions older than 30 days or exceeding a combined 50 MiB.
Active sessions and legacy logs without activity markers are protected; the target
is not a hard quota when protected data exceeds it.

The internal `housekeeping.storage_summary()` helper can report profile storage,
known build artifacts and selected-library ZIP backups for support/development;
it is not exposed as an end-user control. Inaccessible locations are reported
explicitly. Backups, undo logs and unresolved recovery data are never
automatically removed.

No library paths, filenames, tag values, search text or error messages are recorded;
errors are recorded by exception type only. Nothing is uploaded. You can share these
logs for review after a real run; the assistant does not automatically receive them.
These lightweight logs do not collect memory profiles or perform extra library scans.
An app started from an older packaged build will need an updated build to log timings.

---

## 🛠️ Build and Compilation
The build helper creates a new isolated candidate directory on each invocation,
without stopping apps or deleting existing output. The application core uses
Python's standard library, including Tk, and requires Python 3.11 or newer;
report-only compressed/additional-format health checks use SoundFile/libsndfile,
and in-app playback uses SoundDevice/PortAudio. Source runs can install
these with `python -m pip install -r requirements-audio.txt`.
`requirements-build.txt` includes these dependencies and PyInstaller so packaged apps
bundle their native libraries and license notices (`licenses/sounddevice` and
`licenses/portaudio` for playback). No separate player installation is required
for decoder-supported formats. The build hook excludes unused ASIO binaries.
`requirements-audio.txt` also pins
NumPy and ONNX Runtime for the optional **Sound matching** feature; packaged apps
include ONNX Runtime's native library plus its license and third-party notices in
`licenses/onnxruntime`. The build also bundles the verified audio analysis model
(`sound-listening/audio.int8.onnx`, downloaded once into the build machine's app
data if needed) with its Apache-2.0 license and notice in `licenses/clap-model`, so
fingerprinting needs no download in packaged apps. The currently tested environment
is Python 3.14 on Windows; the build tool version is recorded in
`requirements-build.txt`.
For Intel Macs, use Python 3.11–3.13: the last available Intel ONNX Runtime
wheel is 1.23.2 and does not support Python 3.14. Apple Silicon and Windows
use ONNX Runtime 1.32.0. Python 3.11 uses NumPy 2.4.6; newer runtimes use
NumPy 2.5.5. The dependency file selects these compatible pins automatically.
Release packages use Python 3.14.8 on Windows and Python 3.13 on both Macs,
with Tk 8.6. Python 3.14's newer macOS Tk 9 runtime failed selection and
minimum-layout checks and is not certified for this release.

```powershell
python -m pip install -r requirements-build.txt
python build_app.py
```

Outputs are under `release_builds\candidate-*\dist`. Smoke-test a separate copy
and inspect the final archive for private profiles, asset databases, journals,
sidecar backups and move-recovery data. Never archive a used runtime directory
as the release. A source test pass is not a packaged-app certification.
The app title displays the build version. Packaged metadata still records the base
revision, dirty-source flag, build time, runtime and source-file SHA-256 manifest;
uncommitted changes are not mislabeled as a clean commit.

Build startup considers only marked, inactive managed candidates older than
30 days or exceeding a 5 GiB managed target. Unknown/legacy candidates, active
processes/locks, links and runtime/recovery data block cleanup. Validated
distributions are protected; only their disposable `work` folder is eligible.
After validation, call `housekeeping.mark_validated(candidate)` to record that
boundary. Protected storage can exceed the target; no release or backup is
silently deleted to enforce a quota.

The Windows validation workflow tests Python 3.11 and 3.14.8 and prepares native
build, bundled-code, clean archive and fresh/upgrade/extracted startup gates.
Adding the workflow is not evidence of a successful remote run.

macOS builds must be produced on a Mac; a Windows build is not a Mac app.
The manual `macOS release validation` GitHub workflow prepares separate Apple
Silicon and Intel runs (Python 3.13): source tests, native PyInstaller builds, embedded-code
fixtures, and fresh/upgrade startup plus native Quit smoke. The prepared workflow
passed on both architectures in
[run 40620273566](https://github.com/grantdempsey/ableton-library-manager/actions/runs/40620273566)
at production commit `0836eef`; it does not publish artifacts. On a Mac, after building:

```bash
python3 tests/verify_windows_bundle.py "/path/to/AbletonLibraryManager.app"
python3 tests/smoke_macos_package.py "/path/to/AbletonLibraryManager.app"
```

The legacy-named bundle verifier accepts either platform's package. Its fixtures
use the host interpreter, not native mouse/keyboard automation. The native Mac
smoke launches the exact app with a disposable home and working directory `/`,
then requests macOS Quit. Neither check certifies Live behavior, signing,
notarization or Gatekeeper distribution. Test the final distributed app by
opening it in Finder on each supported architecture too.

For a reproducible Windows startup check, run this against the new package:

```powershell
.\tests\smoke_windows_package.ps1 -PackageDirectory <candidate-dist-directory> -EvidenceDirectory <evidence-directory>
```

The smoke runs copies with disposable fresh/legacy profiles and redirected home
directories. It checks private-state exclusion, window startup/responsiveness,
resize, profile preservation and graceful exit. It does **not** certify packaged
page navigation, editing workflows or Live acceptance.

With the build environment installed, also exercise the executable's embedded
production code against disposable workflow/UI fixtures:

```powershell
python .\tests\verify_windows_bundle.py <candidate-dist-directory>
```

This checks bundled—not working-tree—production modules for whole-app UI,
reviewed tag writes, conflicts, copy/move/undo, Rules and preference safety. It
uses the build interpreter and bundled Tcl/Tk data. It complements native startup
smoke; it is not mouse/keyboard automation of the running executable or proof
that Live accepts every supported metadata shape.

### Advanced Options.txt scope

Advanced exposes only options checked against Ableton's
[Options.txt documentation](https://help.ableton.com/hc/en-us/articles/6003224107292-Options-txt-file):
open the documentation from the tab's help button, or use its displayed URL if
the system browser cannot open the page. The button only opens Ableton's
reference; it does not validate settings or guarantee that Live supports them.

- `-EnableArmOnSelection` (not recommended with Push 2 or Push 3).
- `-DontCombineAPCs`.
- Windows: `-_EnsureKeyMessagesForPlugins`.
- macOS: `-DisableGraphicsHardwareAcceleration` and
  `-DisableAppleSiliconBurstWorkaround`, with rendering/latency cautions.
- `-_PluginAutoPopulateThreshold=` accepts 1–128; blank removes this exact
  managed option and leaves Live's default.

These are experimental, version/platform-dependent settings, not performance
guarantees. Close Live before saving, restart afterward, and validate behavior in
Live. Unlisted/legacy lines are preserved, not certified or silently migrated;
the old differently spelled plug-in threshold and CPU-thread options remain
unmanaged. Reload from disk if preferences changed externally.

## 🎨 Palette Specifications
- **Background:** `#202124`
- **Panel:** `#2b2d31`
- **Field:** `#25272b`
- **Accent Green:** `#a8e063`
- **Accent Lavender:** `#8b6fb3`
- **Accent Gold:** `#f4c95d`

---

## 🤝 Project Credits
- **Engineering:** Grant Dempsey
- **Community:** Developed for the Ancient Future Collective (AFC) production mentorship program.

## 🎨 GUI usability notes

The application shell is sized for the Library and Rules views and remains resizable.
For the safest workflow:

1. Use **Import now** for a one-pass import; **Preview changes (optional)** remains available
   for unfamiliar packs.
2. Keep **Copy (keep originals)** selected unless you intentionally want to move
   files. Completed moves can be undone from History / Recovery.
3. Use the **Library** tab to search by filename or exact tag and curate shared Live tags.
4. Use **Rules** to review suggestions, disable questionable rules, and check conflicts.

The GUI keeps destructive actions explicit and supports undo/recovery. Destination review is
available as an optional preview rather than a required second pass.

If a file cannot be copied, moved, indexed, or otherwise processed, the operation continues
where it is safe to do so and records the source, destination, operation type, and error reason
in the Activity log. The completion summary calls out when individual files need review instead
of hiding failures inside only a total count.

The automated test suite includes temporary-directory integration workflows for Preview, Copy,
and Move modes. These tests verify the complete worker lifecycle, file placement, and searchable
index results without modifying a user's library.

### Import a complete Serum 2 resource folder

In **Add & Organize**, choose **Add new sounds**, then select the installed
**Serum 2 Presets** folder itself, normally under
`Documents/Xfer/Serum 2 Presets` (possibly inside OneDrive on Windows).
Choose **Copy (keep originals)**, and use **Preview changes (optional)** to review the plan.
The importer detects the complete resource root and copies everything inside it into
`User Library/Serum 2 Presets`, without adding another nested `Serum 2 Presets` folder.
The source must contain `Presets`, `Tables`, and `Samples`.

User `.fxp` and `.SerumPreset` files are sorted into
`Presets/User/<Type>/<Pack>/...`, preserving pack subfolders and preset bytes.
Factory presets, wavetables, samples, skins, LFO resources, system files, and empty
resource folders keep their relative paths. Resource audio is not classified as
ordinary Ableton one-shots or loops. A complete resource import is always copy-only: the original Xfer
installation is never moved, deleted, or edited. Preview creates no destination files
or folders and does not index Serum resource audio as library sounds.

Repeat imports skip byte-identical files and keep library-only files. If any existing
file differs or a file/folder conflicts, the import stops before copying anything;
review the Activity log and resolve the conflict rather than overwriting resources.
Overlapping source/destination paths and linked resource paths are rejected. Each new
copy is checked against its source; errors stop the import and are reported explicitly.
Cancellation keeps completed copies and leaves originals untouched.
After copying, select the new resource location in Serum 2 if you want it to use the
library copy, then use **Rescan Folders on Disk** in Serum's preset browser.
The importer does not change Serum's own preferences. A successful
copy verifies the copied files, not that Serum resolves their dependencies. Open a
representative preset in Serum 2 and confirm its samples and tables load. The completion
notice and Activity log show the exact destination and remind you to select the
`Serum 2 Presets` resource root in Serum 2 (including when it is opened inside Ableton),
not the `Presets/User` subfolder. Find the copy under User Library in Ableton's browser,
or add the folder to Places if needed. Neither application's preferences are changed
automatically. Preview only shows the proposed location; setup instructions appear
after a successful copy or an already-identical import.

### Import individual Serum presets

Serum `.SerumPreset` and `.fxp` files (case-insensitive) route to categories beneath
`Serum 2 Presets/Presets/User` directly under the selected User Library;
`.fxb` banks remain in `Serum Banks`.
This is inside Serum 2's required resource root, not alongside it. Recognized preset, device, and MIDI extensions
take precedence over sound-name rules, including nested percussion rules. This is file
sorting, not a Serum preset-editing integration. Existing profiles using the old
`Serum Presets` destination for these two extensions are upgraded and backed up on load.
The previously nested `Serum Presets/Serum 2 Presets/Presets/User` rule is also upgraded.
Other custom destinations are preserved without category routing. Profiles missing the
`.serumpreset` rule can restore missing defaults through **Rules**.
Re-running **Organize Library** migrates loose presets from `Serum Presets` and recovers
`.SerumPreset` files previously misplaced inside `Live Instrument Racks`.
Preview shows these corrections before moving; normal move logs support undo.
The layout is `Presets/User/<Type>/<Pack>`: no extra bank subfolders. Types are
Bass, Lead, Pad, Pluck, Arp, Sequence, Keys, Chord, Drums, FX, Texture, Synth,
Instrument, or Unsorted. Recognized native Serum 2 header tags take precedence,
followed by leading category prefixes, explicit type folders, and exact filename
labels. A clear prefix can correct an earlier wrong folder instead of treating
the app's old destination as proof. For example, `BA`, `BS`, `808`, `NEUROBASS`,
and `WUB` identify Bass; `LD` identifies Lead and `SQ` identifies Sequence.
Conflicting type labels at the selected level remain Unsorted. Mono and Wavetable
are not sound types. This is label-based organization, not audio analysis or engine-state editing.
The pack root is retained without reproducing old type/container hierarchies. Loose
files use an explicit uppercase provider prefix such as ATYYA or SAVEJ as the pack;
otherwise they use `Loose Presets`. Unlabeled ATYYA presets may therefore remain
`Unsorted/ATYYA`, rather than inventing their sound type.
**Organize Library** also reorganizes existing User presets using the reviewed
move plan and normal undo history. Already correctly placed presets stay put.
Factory content, non-preset resources, empty resource folders, and actual `.adg`
racks remain untouched. After applying changes, rescan Serum's preset folders and
verify representative presets and dependencies in Serum.
Changing routing does not move an installed resource folder automatically. If your
resource root is still nested inside `Serum Presets`, move that entire `Serum 2 Presets`
folder to the User Library root in a separately reviewed migration before organizing
loose presets. Import and Organize stop with an explicit error while that nested resource
root exists, rather than silently creating a second resource tree.
Do not merge or replace an existing destination resource root. Remove
the old outer `Serum Presets` folder only when empty, and reselect the resource folder
in Serum 2 if it still points to the former location.

### Live racks

Import and Organize file `.adg` racks by the rack type saved inside the file, into
Live's own User Library folders so they also show up under the matching category in
Live's browser:

| Rack type | Folder |
| --- | --- |
| Audio Effect Rack | `Presets/Audio Effects/Audio Effect Rack` |
| Instrument Rack | `Presets/Instruments/Instrument Rack` |
| Drum Rack | `Presets/Instruments/Drum Rack` |
| MIDI Effect Rack | `Presets/MIDI Effects/MIDI Effect Rack` |

Organize moves racks out of the older flat `Live Instrument Racks` folder with the usual
preview and undo. Racks already in the right folder stay put, including any subfolders you
made there. A rack whose type can't be read stays where it is (or goes to `Live Instrument
Racks` on import). If you changed the `.adg` folder in the rules, your folder is used instead.

Instrument and Audio Effect racks also get one subfolder for what they are for, when that is
clear. Instrument racks use your Live `Sounds` tags first (for example `Sounds|Pad` files into
`Instrument Rack/Pads`), then words in the name such as bass, lead, pad, keys or pluck. Audio
Effect racks use the author's leading label (`VOX - …`, `Delay - …`, `BASS - …`), then the
name, into Drums, Bass, Vocals, Synths & Instruments, Mixing & Mastering, Reverb & Delay,
Distortion & Saturation or Filter & Modulation. When the name points two ways, or your tags
disagree with the name, the rack stays at the rack-type level instead of guessing. Racks
sitting directly in a rack-type folder move into a clear use subfolder; racks in any subfolder
stay where they are.

### Folder nesting safety

The organizer is designed to be safe to run more than once. Files already inside an organized
top-level structure such as `Samples/One-Shots`, `Samples/Loops`, `Midi`, or Ableton preset/device
folders are left where they are, except for loose Serum presets and misplaced `.SerumPreset`
files in `Live Instrument Racks`, racks in `Live Instrument Racks` (see Live racks), plus existing Serum User presets as described above. One-shot percussion is stored under
`Samples/One-Shots/Percussion` (with shakers under its `Shakers` folder). Existing legacy
top-level `Percussion` folders are left untouched. Suspicious repeated structures such as
`Samples/Loops/.../Loops` are not recreated by importing. In-place Organize can move
files out of repeated canonical folders as part of its normal plan, without overwriting
an occupied destination. Preview first to review those moves. This includes non-audio
files that the normal scan accepts; `.asd` files, excluded folders, symbolic links,
and folders beyond the normal scan's depth limit are not included.

For repeated folders outside that scan, **Add & Organize → Organize this library**
still offers **Repeated-folder repair…** and **Find repeated folders**. Its scan has
a different scope, so check the proposed paths carefully, including excluded folders.
The proposed source and
destination are shown before anything changes. Select rows and choose **Repair selected**,
or choose **Repair all found files** to repair the entire list.
Progress shows how many files have been processed. **Stop** finishes the current file
and leaves the remaining files in the list; completed moves can be reviewed in
**History / Recovery**.
Repairs never overwrite an existing file; collisions are skipped and reported in the Activity
log. Routine imports do not perform this correction.

Automatic shell-based force-moving and recursive repair are no longer part of
ordinary cleanup. Reviewed repairs use the same metadata-preserving transfer
and durable move log as normal moves.

Organize cleanup can create a backup before changing the library. The backup is a `.zip` file
saved in an **Ableton Library Backups** folder beside the selected library, rather than inside
the library itself. Keeping it beside the library makes the location easy to find and prevents
the organizer from scanning its own backup during a later cleanup. Home shows
the size of ZIP backups beside the library separately from saved duplicate undo
copies, with a shortcut to History / Recovery for the latter. The shared ZIP
folder may also contain backups of other libraries beside it.
The archive includes Live sidecars and explicit AppleDouble files, verifies its
entry list, CRC and audio/metadata bytes, and refuses unreadable or linked
content. A failure does not start cleanup unless you explicitly choose to
proceed without a backup. This is a content recovery archive, not a complete
macOS filesystem backup: native extended attributes, ACLs and resource forks
not represented as ordinary files are not guaranteed. Keep an independent
Time Machine or equivalent backup.

Ordinary moves now record content identity before transfer; undo refuses
changed destinations. Older ordinary move logs have no identity and are kept
for manual recovery rather than trusting possibly changed files. Duplicate
recovery retains its separate safeguarded handling. Do not delete `move_logs`
by hand; History / Recovery removes old history and saved duplicate copies
safely (see the user guide's "What the app keeps on disk"). Closing waits for active
undo/backup and tracked workers; it can take time and should not be force-quit.

AppleDouble `._` files are metadata, not sounds: indexing, sorting, suggestions,
XO and Live-sidecar reads exclude them. A rescan removes previously indexed
AppleDouble records without deleting the files.

### Finding sounds and managing tags

The **Library** tab is a searchable browser, not another sorting tool. Drag the dividers
to resize Collections/Tags, results, and the inspector. Use
**Show details panel** above the results to hide or restore the right panel.
Playback and Find related sounds sit by the waveform for one selected sound.
Right-click sound rows for **Edit Live tags…**, **Add to Favorites**,
**Remove from Favorites**, and **Move to quarantine…**. These actions replace
the inspector buttons and apply to the selected sounds, including captured off-page selections.
Length checks start automatically; their controls appear
only during work or when a stopped/failed check can be resumed/retried.
Generated search
and classification tags and Live tags have separate
headings. Multiple selections show each tag's assignment count, including tags
present on only some sounds.
Empty manual-tag results do not imply factory tags are missing.
**Previous page** / **Next page** sit below the results with the current page and
visible range. **Auto-check saved tag edits** sits with Library updates in the footer.
It rereads tags saved with each sound. **Reload tags from Live** also reads Live's
automatic catalog tags; it is not a duplicate of the per-sound checks.
**Rescan library** finds added or removed files.
Right-clicking an already-selected sound preserves the multi-selection; clicking a
different sound selects it first. Shift+F10 or the Menu key also opens the sound menu.
Tag editing is disabled while selection details are unavailable or a tag save is open.
Sound menus are also available in clutter, duplicate, Favorites, category,
Loop / One Shot, and similar-sound reviews. **Mark Favorite** and **Mark for
quarantine** queue review choices; they do not save or move anything yet.
**Add to Favorites** saves the selected sounds as Favorites, while **Move to
quarantine…** opens a move preview for approval. Loop / One Shot review keeps
**Tag only…** and **Tag and move…** visible for its checked batch.
Live tags are shared via sidecars. App-only custom tagging has been removed:
legacy labels no longer appear in search, filters, routing, rule learning, or XO
classification. Their database rows remain dormant; nothing is deleted or migrated
into Live. Generated classification/search tags remain supported. The Favorites
filter and sound-menu actions reflect Live's red Favorites Collection; other Collection
assignments and manual Live keywords are listed separately in the inspector's tag summary.
Dropdown choices load in the background and are cached until the index changes;
opening a group/tag dropdown never waits for the indexed-tag query. Failed reads
report an error and retain the previous choices.
Opening or closing the editor does not write tag assignments. The editor captures
the current Library selection, including sounds on other pages, and keeps it fixed
until closed. Reopen it to edit a different selection.
Select several results with Shift or Ctrl (Command on macOS) to edit them together.
The selection count is always shown above the results. **Add to Favorites** and
**Remove favorite** apply only to selected sounds, including those off page, not the
entire filtered library. These actions update the red Favorites Collection in Live's
XMP sidecars; they do not change manual Live keywords or audio. Generated `name:`
and `category:` tags are read-only in the inspector.
Playback and waveform support are unchanged.

The sidebar's **Collections** list shows the Collections assigned to sounds in Live,
including its red Favorites Collection. Active search, collection, and tag filters
appear above the results; click a chip's **x** to remove just that filter, or
**Clear all** to return to All sounds. Changing filters returns to the first results
page.

The Library's **Favorites** filter and favorite buttons use Live's red
**Favorites** Collection:
adding or removing a favorite updates that Collection in its XMP sidecar while
leaving manual Live keywords unchanged. Other Live Collections are indexed and
shown in the inspector's tag summary and the Collections filter. Old app-only favorite rows are retained
but hidden; they are not silently migrated. Use **Edit Live tags…** for manual
keywords shared with Ableton.

### Shared Ableton Live 12 manual tags

**Rescan library** now reads folder-based Live 12 `.xmp` sidecars inside
`Ableton Folder Info`. It preserves full, case-sensitive hierarchies such as
`Sounds|Bass|Synth Bass` and matches relative paths, not just filenames. Sidecar
changes are reread even when the audio file has not changed. Renamed or removed
Live assignments replace the previous cached assignments; dormant legacy rows
are not removed. Invalid or inaccessible sidecars fail the scan explicitly,
leaving its uncommitted index updates rolled back.

Live tags appear as metadata in the inspector.
The searchable cache uses `ableton:` before the exact Live hierarchy, for example
`ableton:Sounds|Test Tag`. This prefix identifies provenance inside the app only;
it is never written to Live. Local tag actions cannot edit these cached entries.
The `.xmp` sidecar remains the source of truth for these manual Live assignments.
Saving sidecars and updating the manager's index confirms only those file operations;
it does not prove that Ableton Live accepts or displays every assignment. Verify
the result in Live, and consult the documented limits below for unsupported tag
shapes and non-audio items.

The left sidebar separates **All tags**, **Live tags**, and
**Generated tags**. Live assignments sort first and display as `Live: Group|Tag`,
while keeping the exact `ableton:` cache identity internally. The group dropdown
is derived from assignments actually indexed in the current search/collection;
it is not a hardcoded list of Ableton tag types. **Find** searches the complete
hierarchy without changing the sound filters or captured selection. Select a tag
row to filter sounds. Collections and saved views have separate sidebar tabs to
leave room for the tag list.

Counts describe assignments on sounds in the configured User Library, not every
tag in Ableton's global vocabulary. An empty Live list can mean there are no
matching sidecar or catalog assignments in that scope, including when tags exist only on
external samples not yet imported into the User Library. **Tag sources / help**
explains these boundaries. Use **Rescan library** after external edits; scans
also read ancestor-folder sidecars that reference samples inside the library.
Malformed sidecars still fail explicitly rather than clearing cached assignments.

Select one or more samples in **Library** and choose **Edit Live tags…**. The
editor keeps that selection fixed and reads its current tags in the background.
The **Live tags** list shows counts such as `18/25` or `25/25`;
click a row to fill in that tag and group, with **remove** selected by default.
Choose **add** to assign a new tag;
suggestions come from indexed Live assignments and the read-only Live vocabulary.
If a catalog keyword references a missing or incomplete hierarchy, loading reports
the problem and retains previous choices instead of silently omitting that tag.
The **Group** field qualifies plain labels; an explicit `Group|Tag|Subtag` hierarchy
overrides that field. Dropdown choices are suggestions, not assigned tags.
Choose **add**, **remove**, or **rename** in this same editor. **Review and save**
reviews the draft and asks for confirmation; **Preview changes** is optional when
you want to inspect per-sample details first. Rename reveals a **Replace with** field
and affects only these sample assignments, not Live's global vocabulary.
**Reload assigned tags** rereads sidecars without changing assignments; it
invalidates any previous preview.

Use **Select all matching** or Ctrl+A (Command+A on Mac) while the sound list is
focused to capture the complete current search/filter result in
the background, or select individual visible sounds with Shift or Ctrl (Command on
macOS).
The selection persists across pages; deselecting a visible row removes just that
sound. The selection count explicitly includes sounds off the current page.
The Live-tag preview describes that off-page scope, and favorite
changes require confirmation when off-page sounds are included.

Selections are explicit snapshots, not live queries: newly indexed matches are
not automatically added. Tag changes may cause selected sounds to disappear from
the current results, but they remain selected with an off-page count until you
clear them. Changing search/filter/collection scope clears the entire selection
on the next result refresh. Library-change notifications also clear it because
file operations may have invalidated paths. **Clear selection** drops all targets,
including off-page sounds. A delayed select-all result is discarded if you have
changed filters or selection in the meantime. Playback/details require exactly
one selected sound.

### Saving or previewing Live-tag edits

Open **Edit Live tags…** to edit the fixed selection captured from Library,
including any sounds off the current page. In **Live tags**,
click an assigned tag to fill in its group and name; otherwise choose an action,
group and tag in **Make a change**. **Add** assigns the tag, **Remove** deletes
it, and **Rename** replaces it on these sounds only. Click **Review and save** to
review the draft and confirm before writing; a separate preview is not required.
Choose **Preview changes** first to inspect exact per-sample details. No second
editor or rename dialog is needed. No queue step is required for a single edit.
For multiple edits, click **Add to list** after each edit to include it
in the batch. Preview and Save include queued edits followed by anything still
in the form. Actions run in that order. For example,
adding and then removing the same tag produces no net assignment change.
Renaming affects only assignments on the captured sounds, not Live's global
taxonomy. Existing indexed hierarchy suggestions are available in the tag dropdown.

When every selected sound is in one one-shot type folder (for example
`Samples/One-Shots/Kicks`) and not all of them have the matching Live tag yet,
the editor offers it ("Tag them Drums|Kick so Live can filter them too?").
**Use this tag** only fills in the form; nothing is written until you review
and save. Mixed folders, catch-all folders and folders that hold several types
get no suggestion.

**Preview changes** reads sidecars in the background without writing
anything. The review shows changed and unchanged sample counts and exact
additions/removals per changed sample (the first 200
changed samples are displayed; the totals and save include all targets).
Editing the queue or entry fields invalidates the review. A no-op review cannot
be saved. If you save without previewing, the app prepares the same review in the
background and asks you to confirm the affected sounds, tags, and sidecars before
writing. If you preview first, **Review and save** writes that reviewed plan once
without another confirmation dialog. Close Live before saving. The warning and
backup/recovery limitations remain visible next to Save. Closing/discarding the
editor instead leaves files unchanged.

Reading and planning can be stopped; saving cannot be stopped safely. These
operations disable the editor controls. Other Live-tag writes and
selected metadata refreshes in this browser are disabled while the batch editor
is open. The app will not close through its normal close button during review or
save; close/discard the editor after it finishes. Unsaved queues are in memory
only and require discard confirmation when closing. There is no mid-save cancel;
do not terminate the app or run competing file operations.

Sidecar changes or changed/missing samples detected after review abort the save;
review again rather than overwrite newer assignments. A save failure retains the
queue but invalidates its plan, and reports rollback/backup details when recovery
is incomplete. If sidecars save but cache refresh fails, the editor explicitly
reports that outcome and clears the completed queue: rescan instead of replaying
the batch. Existing backups and best-effort rollback limitations described below
also apply to queued batches.

### Discovery and curation searches

**More filters…** beside the search controls adds constraints to the current
search. Select several indexed tags with Ctrl/Shift, then choose **Match all**,
**Match any**, or **Exclude selected**. You can also choose **No manual Live tags**,
**Has manual Live tags**, or enter a **Missing Live group** such as `Character`.
The tag picker uses assignments across the configured library, not Live's unused
global vocabulary. Group names can be entered even when no assignment in that
group is indexed yet.

These controls use the same search syntax as the results, result counts, tag
facets, and **Select all matching**:

- `live:none`: no enabled manual Live assignments in the cache (local/generated
  tags do not count).
- `live:tagged`: at least one enabled manual Live assignment.
- `missing-group:Character`: no manual assignment under `Character|...`.
  Group matching is case-insensitive and literal, not a wildcard search.
  Sounds with no Live tags also match a missing-group query.
- `"tag:ableton:Sounds|Bass"`: require an exact tag; multiple `tag:` constraints
  mean match all.
- `"anytag:ableton:Sounds|Bass" "anytag:ableton:Sounds|Synth Bass"`:
  match either exact assignment. All `anytag:` terms across the search form one
  OR set; other constraints still combine with that set using AND.
- `"-tag:ableton:Character|Bright"`: exclude an exact tag.

Quote the entire token when a hierarchy or group includes spaces, for example
`"missing-group:Custom Group"`. The builder handles quoting; double quotes and
control characters in tag names cannot be represented by this search syntax and
are reported explicitly rather than producing a misleading filter.

Example: `bass missing-group:Character` finds bass-related indexed sounds needing
Character assignments. Save the search as a collection, capture its matching
sounds, then open **Edit Live tags…** to curate them. Applying discovery constraints clears
the old captured selection just like other search changes. Existing collection
and selected-tag filters remain in effect. Use **Clear all** to start a new search.

The `live:none`, `live:tagged`, and `missing-group` filters read cached **manual**
assignments only; exact tag searches also include the catalog snapshot. A sound that Live
automatically tagged can still match `live:none` here; this does not assert that
Live considers the sound completely untagged. Rescan or refresh selected sounds
after external sidecar edits before relying on these views.

**Reload assigned tags** rereads sidecars in the background and updates only the
selected sounds' cached Live assignments. It does not write sidecars or audio.
The targets are captured when refresh starts, so selecting another sound does
not redirect the operation. Write controls are disabled during that refresh.
Changes made in Live are also monitored while the Library is visible when
**Auto-check saved tag edits** is enabled (see below). Legacy app-only tag rows remain
stored but are not exposed or exported by these actions.

### Metadata freshness and external changes

**Auto-check saved tag edits** is enabled for the current session by default. While Library
is visible, a background probe checks roughly every five seconds after the last
probe finishes. It hashes `.xmp` files in indexed sounds' folders and their
ancestors, including metadata folders created after the previous check.
Only metadata associated with already-indexed folder locations is monitored;
this is not an audio-file watcher or a whole-drive scan.

The initial check and changed snapshots require two consecutive identical probes
before refreshing the cache. First-time checks can therefore take roughly ten
seconds plus filesystem/refresh time. Sidecars are checked again during refresh;
detected concurrent changes roll back the cache transaction and retry on a later
probe. This is best-effort consistency, not a lock against Live.

The monitor reads metadata and updates the app's Live-tag and Collection cache. It
never writes audio, sidecars, or Live's database. Legacy app-only favorite rows are
retained but no longer shown; Live Collection assignments and manual keywords are
refreshed from sidecars.
Assignments, result counts, tag groups, and the inspector refresh after a
successful sync. Captured selections are not retargeted: sounds disappearing from
filtered results remain selected and explicitly counted as off-page targets.

Monitoring pauses while Library is hidden, during a full scan or selected
metadata refresh, and while its batch editor is open. Live write/refresh controls
are disabled during a monitoring probe; an already-open edit dialog cannot save
until that probe finishes. Disabling **Auto-check saved tag edits** pauses future probes;
an in-flight read/cache transaction may finish. It does not undo an existing
cache update. The setting is session-only.

The freshness line distinguishes **Sounds last scanned** from **Manual tags last checked**
times, both session-local. A successful selected-only refresh does not claim
the whole library is current. Pending changes, paused monitoring, unavailable
libraries, and malformed/inaccessible metadata are shown explicitly. Failed
monitor refreshes retain valid cached assignments and retry; they do not produce
repeated modal error dialogs. A failed manual scan/refresh still reports its error.

Use **Rescan library** to discover new/deleted audio files or newly introduced
folders, and before relying on completeness. A metadata check is not evidence
that the full audio index is fresh. Large/remote libraries can take longer to
probe; monitoring is single-flight, and can be disabled. Close Live during app
sidecar writes as before; automatic read-side refresh does not make concurrent
writing safe. Refresh the Live catalog before editing its automatic tags. If an
older snapshot does not identify tag sources, the editor asks for a catalog
refresh rather than guessing.

Enter the exact hierarchy, for example `Sounds|Bass|Synth Bass`;
plain labels default to `Sounds|Label`. Names preserve case. A rename applies only
to the selected samples; it does not rename Live's global tag definition or delete
unused tag names from Live. Adding a tag, or renaming a tag to it, also clears
that tag's hidden decisions for the selected sounds. Preview lists the changes
by sound; saving without first previewing shows a confirmation with the number
of sidecars affected. Unchanged manual and hidden tags stay in their existing
sidecars rather than being relocated.
The editor shows activity during reading, review, and saving. **Stop** discards a
pending read or review after the current check; an index refresh already underway
may still finish. Saving cannot be stopped safely once it begins.
In one disposable test, Live still displayed a previously restored tag after the
manager cleared an older hidden entry and Live was reopened. This does not verify
every restore or conflicting-sidecar case. In a separate Live 12.4.7 test, a
sound with both a manual and hidden Lead decision in the same sidecar appeared
with Lead and matched its filter. Other conflicting sidecars have behaved
differently. In eight two-sidecar controls, Live reflected the decision in the
sidecar with the later-sorting filename, regardless of creation order or
modification times tested; those results persisted after restarting Live. These
limited tests do not establish a general precedence rule.

Existing sidecars receive uniquely named `.bak` backups beside them. Writes use
temporary files and atomic replacement. Changes detected between planning and
saving abort the edit. A multi-file write failure attempts to restore already
written files, provided no concurrent edit has changed them; backups are retained.
When adding an entry for a sound, the writer reuses the folder's existing sidecars.
If several sidecars exist and none already contains the sound, it adds identical
decisions to each rather than guessing which file Live will read. It never creates
an additional sidecar in that folder or consolidates other sounds' records.
Subsequent edits keep identical records synchronized. In a disposable Live 12.4.16
Windows test, mirrored keyword, hidden keyword, and Collection records were
recognized without changing the unrelated sound's visible keyword.
Conflicting existing sidecars may still
produce different results in Live and the manager. When the same tag is both
assigned and hidden, the selection and editor flag the uncertainty; removing or
renaming that tag is blocked until it is reviewed in Live. Explicitly adding it
restores the assignment and clears the matching hidden decision.
The tag editor records the original and intended sidecars before saving, including
new files. If the app is interrupted, close Live and choose **History / Recovery >
Retry recovery**, then rescan the Library. Incomplete batches are rolled back;
completed batches are kept. Recovery retains its record and refuses to overwrite
sidecars that have since changed. Keep the affected files and `.bak` backups if
recovery reports a conflict; do not repeatedly retry it without reviewing the
changed metadata. Sound-review moves stop before moving another sound while a
tag recovery record is pending. The record covers editor batches, not other tag or
Favorites operations. These checks do **not** lock Ableton or guarantee recovery
after power loss; keep separate backups.
**Close Live while saving or organizing tagged samples**, then reopen
it to verify the result. Unattended concurrent editing is not supported.

Import/copy, organize/move, nested-folder repairs, and undo transfer manual Live
keywords, Collection assignments, and hidden-tag decisions. Copies keep the source
assignments; moves clear them at the source and create them at the destination.
Duplicate merging unions manual keywords and Collections, but skips sounds with
hidden tags because their duplicate undo is not yet supported. Audio transfers use
a recovery journal; keep normal library backups as well. Other per-file XMP
properties are preserved in existing documents but are not carried to a new location.

A disposable Live 12.4.7 sample verified that an externally added manual sidecar
tag appears in Live, and that this app can read its assignments into a temporary
index without modifying the audio or sidecar. A subsequent rename of `Test Tag`
to `Test Tag Renamed` and unassignment of `Round Trip Check` in Live were also
confirmed in the real sidecar and temporary app index. New sidecars generated by
the app's writer were then confirmed in Live on both a copied and a moved
disposable WAV, with manual assignments in the Sounds and Character groups.
The writer and transfer paths are also covered by temporary-directory tests. Colored
Collection editing, factory/device metadata editing, and global tag taxonomy editing are
not part of this sample-tag workflow. Cached Live tags are never converted
into local tags when a sample moves.

The browser reads existing
supported files from the User Library index; use Import or Organize to discover and index new
files before browsing them. Use the **Collections** list
to switch between all sounds, **Favorites**, Loops, One-shots, and MIDI, or choose a tag from
the **Tags** list to browse that collection. Results are paged so large libraries remain
responsive; use **Previous** and **Next** to browse every indexed sound. The selected collection remains
highlighted while you move through its tags. The index includes
common audio formats such as
WAV, AIFF, FLAC, MP3, OGG, M4A, AAC, WMA, Opus, CAF, AU, and SND, plus MIDI files.
Documents such as TXT and PDF files are intentionally excluded. Re-run Preview or Import
after adding support for a format so existing files are indexed. You can also search by filename or use search syntax such as `tag:favorite`, `type:loop`,
`bpm:120`, `key:Am`, and `reason:filename_rule`. Prefix a term or a `tag:`,
`type:`, `bpm:`, `key:`, or `reason:` filter with `-` to exclude matches, for example
`-vocal` or `-reason:filename_rule`. `type:midi` finds MIDI files by extension;
other type searches match paths, destinations, or visible tag text, not audio
analysis. A full key such as `key:Am`, `key:F#m` or `"key:Bb major"` matches exactly:
a key written in the filename, or Live's separate Key root and mode tags (for example
`Key|Gb` plus `Key|Minor`), with sharps and flats treated as the same note. A bare note or
other value, such as `key:8A`, still matches the text anywhere in the name. Select a sound
to see its details and use **Play sound** for a preview. WAV files use the lightweight
in-app player on Windows. Other formats are opened with the operating system's default
audio application, so formats such as MP3, FLAC, OGG, AIFF, M4A, AAC, and Opus
can be played when an appropriate application is installed. Ableton project files such as
`.adv`, `.adg`, `.als`, and `.amxd` are not audio files and are rejected with a clear message.
If VLC, FFplay, or MPV is
installed, the app uses it as a broad decoder before falling back to the operating system.
macOS uses `afplay` when available, and Linux uses `paplay` or `aplay`, with `xdg-open` as
a fallback. The **Stop**
button stops previews started by the lightweight player; previews opened in an external
application must be stopped there. Playback stops automatically when you change category,
tag, search, or tab. Selecting a single sound auditions it automatically;
MIDI files are not auto-played.
To find related sounds, select one sound and choose **Find related sounds** in its
details. The Library shows other indexed sounds sharing at least one of its Live
tags; select a result to see the shared tags. This compares tags, not audio
similarity. Conflicting tag decisions are excluded from matching. The example's tags
are captured when the search starts and catalog tags use a cached Live snapshot;
refresh Live tags and search again after changes in Live. **Stop search** returns
to the Library while the current database check finishes in the background.
**Clear related** removes the related-sound filter. No sounds or tags are changed.
The original sound stays above the results with its own waveform and play button;
the selected result has a separate waveform. The original is not included in
select-all actions.
Once the app has analyzed your one-shots' audio (below), **Find related sounds** offers
**Find sounds with the same Live tags** or **Find similar…**.

**Sound matching (automatic).** After every successful Library scan (including the
one at startup), the app fingerprints new or changed one-shots under
`Samples/One-Shots`, then loops under `Samples/Loops`, in the background, on this
computer. It analyzes the audio of ten seconds of each sound with the LAION CLAP audio encoder; for
sounds longer than ten seconds it averages slices from the start, middle and end (on
a 900-loop sample this matched a loop's own category 85% of the time, against 82%
for the start alone). The encoder is Apache-2.0 licensed (pinned
revision, SHA-256 verified). Packaged builds ship the 37 MB model in
`sound-listening/` with its license and notice in `licenses/clap-model`; source runs
without it show **Download model (37 MB)**, which downloads only the model from
Hugging Face. No audio or library data leaves the computer. On computers with 8 or
more cores it fingerprints a few sounds at once using about half the cores (about
25 ms per one-shot on the tested 16-core PC, so roughly 20 minutes for 45,000
one-shots, plus about an hour for 47,000 longer loops on the first run), leaving the
rest for the app. A line under **Rescan library** shows
"Fingerprinting sounds: X of Y" with a progress bar and **Stop**; **Stop** pauses
automatic fingerprinting until **Resume fingerprinting** or the next app start, and
finished fingerprints are kept. A Library scan, import, or organization starts a
background check for new or changed sounds. One that ends while a run is going queues one
more run rather than starting a second. Later runs only fingerprint new or changed
sounds. Verified app moves and copies carry existing fingerprints to the new path,
including on ordinary undo and transfer recovery, so unchanged audio does not need to
be analyzed again. Other restorations may still need a fresh analysis.
Files that can't be read are remembered and skipped until they change.
When a run finishes, the Library redraws so new fingerprint marks appear, and the
line reports what was done (for example "Fingerprints are up to date for 5,000
sounds"). Fingerprints are stored in a `sound-listening` folder beside the
library index. Tests and tools that scan a library never start fingerprinting;
only the running app turns it on.
**Review sound categories…**, under **Add & Organize > Review samples**,
opens **Review sound categories**. It follows a fingerprinting run in progress
(closing the window doesn't stop it), then starts with fingerprinted samples in
**Needs review** folders for both loops and one-shots, including older **Other One-Shots**
folders, and samples whose saved routing evidence is uncertain or missing even
when filed elsewhere. These placement findings belong to category review, not
clutter; folder location alone no longer hides them from category review.
Switch between **Categories…** and **Loop / One Shot…** within these reviews;
each keeps its own results and checked choices. Tag changes and optional moves
still need their own previews and approvals.
Category reviews omit suggestions matching the current category
folder, including tentative guesses, without clearing saved routing flags or
changing tags. A matching Live type tag does not hide a sound in **Needs review**.
The displayed **Match** is sound similarity, not a placement-correctness probability.
Accepted Live-tagged matches report the mean of their three closest eligible
examples and their own category margin, not the unrelated starter-category score.
Selecting a suggestion explains its evidence source; matching thresholds and
disagreement protections are unchanged.
Open tag/move previews defer background result refresh. Approved actions still
recheck files and tags before applying; this does not bypass stale-plan safeguards.
Nested loop layouts are included. Uncertain sounds show a **best guess** based
on the closest eligible explicitly Live-tagged example, or on starter sounds
when no eligible tagged examples are available. These guesses may be wrong;
the list marks them **Check first**, or **Disagree** when reference sources
conflict. Listen, use **Find similar…**, and right-click for **Edit Live tags…** or
review **Move samples…** before approving. The move preview marks best guesses;
automatic Organize retains its conservative confidence threshold.
Choose **Review whole library** to also check for possible misfiling in organized
and custom folders; that view lists confident category changes, not all samples.
Both views use the same fixed starter references and explicit Live-tagged examples
as Import and Organize, comparing one-shots with one-shots and loops with loops.
Suggestions are not confirmed filing mistakes. Moving sounds alone never supplies
a reference label.

Clutter and duplicate results offer right-click **Edit Live tags…**, **Mark Favorite**,
and **Mark for quarantine** instead of separate toolbar buttons. Marks are choices
for later review, not completed saves or moves.
Clutter results also offer **Review placement…** for a category review restricted to selected sounds;
duplicate results omit that button.
The selected review uses existing fingerprints without waiting for an unrelated
whole-library fingerprinting job. Neither action changes quarantine marks or
moves files without approval. Confirmed moves update the originating clutter
results; unstarted sounds and their marks stay available.

All custom Windows dialogs use the shared window-owner policy so minimize,
maximize and restore remain available, including category/type reviews, tag
editors, previews, Rules dialogs and History / Recovery. Dialogs still open near
their owner. Minimizing a modal dialog does not cancel work or release its
operation safety checks; restore it from its taskbar entry to finish or cancel.

Both sample types now use **Needs review** for unresolved folder destinations.
Normal Organize can move still-unresolved one-shots from the older
**Other One-Shots** name into **Needs review** through the usual transfer,
optional preview, collision checks and Move undo. Opening review never renames
folders. Import puts successfully checked but uncertain sounds in
**Samples > Needs review**, preserving source subfolders without assigning a
sound category or Loop / One Shot tag. These sounds are included in category
review and use the usual copy/move, optional preview, collision checks and Move
undo. Organize leaves other uncertain sounds in place. Missing audio-analysis
support or undecodable sounds remain at their source with an explicit reason.
Nothing is moved or retagged until you approve it. Select sounds
with **Select all** or Ctrl+A (Command+A on Mac), or choose individual sounds,
then choose **Move samples…** to inspect destinations and any unambiguous Live
tags. Select a row to read its full destination or issue. Name conflicts are
shown with a suffix (such as `kick (duplicate_name).wav`, then
`kick (duplicate_name_2).wav` if needed) so both sounds are
kept; if the reviewed destination becomes occupied, the source stays put.
Missing or changed sounds are excluded
from new comparisons until their fingerprints are updated. If Live tags cannot
be read, sound comparison reports the error rather than guessing from folders.
Close Live before applying. For a one-shot category correction, the preview
lists the exact conflicting category tags to remove and the new tag to add.
Check **Update conflicting category tags**, then **Update tags and move** to
approve both together. Unrelated tags, matching category tags and Favorites are
preserved. A conflicting Loop / One Shot tag can also be replaced as part of the
move: review the exact removal and addition, check **Replace conflicting Loop /
One Shot tags**, then approve **Update tags and move**. If category tags also
need changing, the checkbox names both changes. Special Type protections,
inherited tags that cannot be safely replaced, and destinations with ambiguous
Live metadata stay blocked. Check
ambiguous folder metadata in Live rather than deleting metadata files. Loops and
categories without a clear Live tag move without
one. Completed sounds disappear from the list as the batch runs; Stop finishes
the current sound safely and leaves the rest for review. Moves can be undone
through History / Recovery, but Live tag changes remain
and can be edited separately. Right-click sounds and choose **Edit Live tags…** to change tags without moving
files. It opens the tag editor, with a shared
suggested Live tag ready for review when available. **Find similar…**
lists sounds closest to the first selected sound. Audio analysis uses ONNX Runtime (MIT) and
NumPy, which packaged builds include.
Organize preserves an unchanged one-shot's approved category-review placement
even when its filename says `loop` or includes a tempo. This protection uses the
saved placement and indexed file size/time; changed or replaced files are rechecked.
Explicit Live Loop/One Shot tags can deliberately change the type; contradictory
type tags are still reported for review. Category review compares
one-shots with one-shots and loops with loops; it does not decide which of those
two kinds a sound really is.
For that separate decision, Import and Organize automatically run a local,
conservative transient-pattern check before planning, including optional previews.
It uses no CLAP model, fingerprints, Library index, or training. It identifies
a single fading attack as a one-shot or at least five regularly spaced,
strongly repeating attacks as a loop; sustained or ambiguous sounds and audio
longer than 32 seconds retain existing routing. Audio results override name/folder
guesses but never explicit Live Type tags. Progress shows checked sound counts;
cancellation during this phase moves nothing. Unreadable audio produces an Activity
warning and a completion-summary count rather than silently claiming a checked type;
existing routing and normal transfer verification remain in use. The timing check is separate from the following CLAP category phase.
Both reuse unchanged cached results; category analysis may take longer for
new sounds. Uncertain categories stay in place with a reason, even when the
type was identified. A whole-library fingerprint backlog never has to finish first.
Automatic checks do not write manual Live tags.
In **Review samples > Check Loop / One Shot tags…**, review explicit
`Type|Loop` / `Type|One Shot` additions and contrary tag removals
with **Tag only…**, or approve both tags and destinations with **Tag and move…**.
Checkmarks keep the batch separate from the highlighted sound used for listening
and waveform inspection. Both tag actions use checked sounds, including those
hidden by filters; **Check shown** checks only the filtered list. Checks remain
after preview cancellation or failed/unstarted changes, and clear for completed
changes. This does not add a deletion or archive action.
Unchanged timing analysis, including uncertain results, is shared with Import
and Organize and reused on later reviews; file identities and current Live tags
are still checked. Changed files and new audio still require analysis.
**Preparing tag preview** and **Preparing tag-and-move preview** are read-only
checks, not saving or moving. Their progress says that no tags or files have
changed, and **Cancel preview** keeps the results. The approval window counts
actual moves separately from tag-only saves. After approval, **Saving tags (no
move)** and **Moving and saving tags** identify what is happening for each
sound. Stop finishes the current sound; completed changes remain. Source metadata and
tag drafts are checked in bounded batches; failures are retried individually
so valid samples remain available and each problem is reported against its row.
Unreadable, changed, skipped, failed and unstarted files remain available.
Tag saves use the existing recovery journals; moves use transfer journals and undo.
Organize honors explicit type tags over filename/folder guesses, retains custom
category rules within the confirmed type, and holds contradictory type tags for
review. Matching confirmed tags are not repeatedly suggested.
The first column of every sound list (Library, Favorites suggestions, clutter
review, similar-sound results and Review sound categories) shows a gold star for
Favorites and a fingerprint mark for fingerprinted sounds. It sorts like any other
column: ^ lists Favorites first, then fingerprinted sounds, then the rest; v
reverses that; names stay A-Z within each group, across all pages. Favorites
buttons carry the same gold star.
In Refine, **Find similar…** beside playback in **Find sounds to keep**
and clutter review adds up to 25 of the closest-sounding fingerprinted one-shots to the
current list (one-shots for a one-shot, loops for a loop), labelled **Sounds alike**
with a match percentage. The original stays above the list with its waveform and
play button, separate from the selectable matches. **Show all sounds** returns to the full list.
Show all sounds clears matches you didn't mark (marked ones stay listed and the status
line says how many were cleared), and so does closing clutter review. A new search replaces the previous search's
unmarked matches. The item is greyed out unless exactly one sound is selected. Matches are unmarked; listen, then mark Favorite or clutter as usual. Sounds
already in the list, and files that no longer exist, are skipped. A sound-alike row
is never a cleanup candidate on its own; clutter still goes through **Review
choices…** and the move preview. If nothing is fingerprinted yet, the app explains
why and offers the one step needed (**Fingerprint now**, **Resume fingerprinting**
or **Download model (37 MB)**). On small screens the Refine cards scroll,
and the clutter report status and **Stop** stay visible below them.
Fingerprints also feed three suggestions automatically; all are advice only:
- **Find sounds to keep** adds a **Sounds like your Favorites** group: up to 10
  fingerprinted sounds of the same kind (one-shot or loop) per Live Favorite at 85% similarity or higher, with the
  favorite's name and match percentage as the reason. Sounds already suggested by
  words keep their group and gain the match in their reason.
- In clutter review, **Find similar…** adds sounds of the same kind that
  sound like the selected sound as review-only **Sounds alike** rows. They are
  never cleanup candidates.
- **Edit Live tags…** prefers the Live type tag that at least half of the selected
  sounds confidently sound like (judged by the rest of the library, never by the
  selection itself), shows when that disagrees with their folder, and falls back to
  the folder hint while it checks or when fingerprints can't decide.
The cut-offs come from a 44,651 one-shot library, where about 91% of pairs at 92%+
and 76% at 85%+ shared a type folder.
While fingerprinting is still running (for example on a fresh install),
**Organize now**, **Import now**, **Find sounds to keep**
and **Refresh suggestions** open a small **Waiting for
fingerprints** window near the app with live progress, **Cancel** and **Run now
without waiting**. Read-only work starts by itself when fingerprinting finishes;
Organize and Import wait for one click on **Organize now** or **Import now**, so
nothing moves unattended. Without a run in progress, these start immediately.
Folder review and file checks do not need fingerprints and do not wait for them.
**More filters…** lets you choose tags to narrow the current search. It reuses
loaded choices while the library index is unchanged; **More options…** reveals
match-any, exclusion, manual-tag, and missing-group filters.
Supported audio files also show a waveform strip. Shortcuts: **Ctrl+F** focuses search, **Space**
plays or stops the selected sound, and **F** toggles Favorite. The **Saved** sidebar stores
and recalls your favorite search strings. Empty tag lists (for example in Favorites) show
**None**. Tag counts are cached between launches and refreshed whenever the index
changes. Double-click a sound to open its details. Generated `name:` search-tag
buttons can enable or disable those terms without changing the sound file.
App-only custom-tag creation, removal and display are no longer available.

Tags beginning with `name:` or `category:` are generated search/classification metadata.
Manual tags shared with Ableton are edited through **Edit Live tags…**.
Re-indexing refreshes generated tags while
preserving their enabled or disabled state.

Legacy app-only labels, including `type:`, `role:` and `instrument:`, remain stored
but are ignored by search, classification, routing and export. Use Rules for
organization changes; manual Live tags still support reviewed recommendations
and optional XO mode described above.

**Tag disagreements are left in place.** During Organize and Import planning, a
sound whose manual Live tags clearly contradict its planned standard one-shot
folder (different sound type), or that is tagged as a loop but would be filed
as a one-shot, is not moved. It is recorded in the plan as `tags_disagree`,
counted as "Left in place: Live tags disagree", and listed in a sortable
**Review…** window from the preview or completion summary. Already filed
one-shots whose tags disagree with their folder are reported the same way but
never moved. Custom rule folders, the catch-all folder, and tags that list
several sound types including the planned one are not treated as disagreements.

### Rules in everyday use

Most people only need the **Suggestions to review** section. Select a suggestion to enable
**Use this suggestion** and **Hide suggestion**; **Use all suggestions** is available
when no gold suggestions need individual sound review. Choose Use if the repeated naming pattern and
destination look right, or Hide if they do not. The
saved filename overrides are in a separate **Saved overrides** view with **Edit rules…**.
File-type rules remain in **Other file rules**. Normal imports do not require rule editing.

## 🚀 First-launch checklist

Use this checklist the first time you set up the app on a computer. The first test is
intentionally non-destructive.

The manager keeps settings, the asset index, saved views, backups and move logs
in a stable per-user application-data folder, independent of the current
working directory and outside the app bundle:

- Windows: `%LOCALAPPDATA%\AbletonLibraryManager` (or `%APPDATA%` if LocalAppData
  is unavailable).
- macOS: `~/Library/Application Support/AbletonLibraryManager`.
- Linux: `$XDG_DATA_HOME/AbletonLibraryManager`, or
  `~/.local/share/AbletonLibraryManager`.

On first launch, known state in the previous working, executable or source
folder is copied into this location. The SQLite index is copied through
SQLite's backup API and checked for integrity. Original files are retained.
Existing stable files are never overwritten; if a legacy settings file or
database conflicts with the stable profile, the legacy profile and its related
logs remain together and the app warns that manual recovery may be needed.
Choose the shared **Active User Library** from the bar at the top of the
window; Import, Organize and Library all use that selection, which is saved in
the application settings.

### Windows

- [ ] Install Python 3.11 or newer and make sure **Tkinter** is included.
- [ ] Open the project folder.
- [ ] Double-click `Launch-Windows.bat`.
- [ ] If Windows says Python cannot be found, install Python again with **Add Python to PATH**
      enabled, or start the app with:

      ```powershell
      python AbletonLibraryManager.pyw
      ```

- [ ] Confirm that **Active User Library** points to the intended library folder.

### macOS

- [ ] Install Python 3.11 or newer with Tkinter support. Confirm `python3 -m tkinter`
      opens a test window before running the source.
- [ ] Open Terminal and change to the project folder.
- [ ] If needed, allow the launcher to run once:

      ```bash
      chmod +x Launch-Mac.command
      ```

- [ ] Double-click `Launch-Mac.command`, or start it without an executable-bit
      requirement from Terminal with:

      ```bash
      bash Launch-Mac.command
      ```

- [ ] Confirm that **Active User Library** points to:
      `~/Music/Ableton/User Library`, or choose the correct library location.

### Safe first test — Windows or macOS

- [ ] Open **Add & Organize** and choose **Add new sounds**.
- [ ] Choose a small folder containing a few test samples, not your only copy of a library.
- [ ] Leave **Copy (keep originals)** selected.
- [ ] Optionally click **Preview changes (optional)** to inspect destination folders, tags, and confidence.
- [ ] Click **Import now** for a one-pass small copy test.
- [ ] Confirm that the original test files are still in place.
- [ ] Open **Library** and confirm that the test assets can be searched.

### Before using Move files

- [ ] Optionally preview the plan before moving files.
- [ ] Keep a backup of important files.
- [ ] Confirm that the source folder is not a shared, synced, or actively edited folder.
- [ ] Use **Move (remove originals)** only when you intentionally want the source files
      removed after they are copied into the library.

If the app opens but Tkinter is missing, the Python installation needs to be repaired or
reinstalled with Tcl/Tk support. If the automatically detected Ableton path is not correct,
do not run the organizer yet—choose or enter the intended library path first.
