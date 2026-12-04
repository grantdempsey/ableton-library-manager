# Development status

See [README.md](README.md) for current features and
[RELEASE-HANDOFF.md](RELEASE-HANDOFF.md) for release validation and outstanding
acceptance checks.

## Next release: stabilization first

Next-release work is focused on stabilization, not a promised release date.
Preserve the current
workflows and useful power-user controls; prioritize reliability, clarity and
release readiness rather than another redesign or new features.

### Pending audit follow-up

The November 25 read-only audit identified these maintenance priorities.
They are planned work, not fixes included in the current candidate.

1. **Visible unexpected errors.** Interface callback failures now show a themed
   notice and record the error type and code location locally without library
   paths or sound contents. Focused tests cover nested dialogs, repeated errors
   and logging failure; a fault-injection Windows package displayed the notice.
   Verify the final package and native macOS behavior before release.
2. **Application-wide ambiguity pass.** Review every user-facing label, button,
   prompt, tooltip, progress message, completion message and error, plus the
   README and user guide. State what to do next and what will happen. Use
   consistent quarantine terminology and explain that approved sounds are
   moved, not permanently deleted. Preserve distinctions between Favorites,
   review priorities, review marks and completed actions. Keep guide tool counts
   and report options synchronized with the current UI. The obsolete five-tool
   description and optional clutter-word instructions were corrected with the
   placement-review follow-up; the full application-wide text pass remains pending.
3. **Truthful build identification.** Missing or invalid packaged identity now
   displays "Build identity unavailable" in the window title, with a regression
   test and a console-free Windows test on disposable damaged copies. Recheck
   the final release package and keep one authoritative current candidate entry
   in the release handoff; retain older builds as history.
4. **Exact-package acceptance.** Complete disposable-library Import and Organize
   workflows, including optional preview, waiting/progress, cancellation,
   completion, failure, undo and recovery. Check minimum-window layouts, moved
   owning windows and nested dialogs. Record outstanding Live tag round trips,
   Serum resource loading and XO indexing checks on the exact final package,
   with application versions and observed results. Do not treat extracted-code
   tests as proof of native or third-party interaction acceptance.

The bounded independent core-code review established no additional
high-confidence findings. It was not a full-app safety certification. Existing
automated coverage is substantial, but remaining manual acceptance and
distribution boundaries must stay explicit; see
[RELEASE-ACCEPTANCE.md](RELEASE-ACCEPTANCE.md) and
[RELEASE-HANDOFF.md](RELEASE-HANDOFF.md).

Folder variety scoring and sample-purchasing recommendations are deferred and
are not part of this release scope.

### Targeted fixes implemented after the audit

- Category review includes fingerprinted sounds with missing/uncertain saved
  routing evidence in ordinary folders, not only Needs review folders.
- Clutter/duplicate results offer direct tag editing and a selected-sound
  placement review, reusing existing approval, move verification and recovery.
- Custom Windows dialogs share a native min/max/restore policy, retaining
  owner positioning and modal safety. Minimizing does not cancel work.

These targeted fixes do not complete the remaining audit or manual release gates.
The stale application-mount fixture and folder-prompt expectation were fixed;
the December 1 Windows source suite passed. Platform and exact-package
acceptance still remain.

## Later opportunities (not next-release commitments)

### Live tag opportunities

Live-tag parity is still being verified, especially inherited tags and conflicting
sidecars.

- **Find related sounds:** Library can find other indexed sounds that share an
  unambiguous cached Live tag, explain matches, and exclude the example before
  pagination. This is tag matching, not acoustic similarity. Catalog freshness
  and full Live parity still require attention.
- **Find missing tags:** Help users find sounds missing useful tag groups and
  review possible additions. Existing discovery filters can already find missing
  groups; a guided workflow should explain what is missing and let users choose
  changes rather than silently assigning tags.
- **Tag-aware organization:** Use trustworthy Live tags as optional evidence for
  organizing sounds, with a clear review of proposed destinations and the same
  safety, preview, and recovery behavior as existing Import and Organize flows.
  Conflicting or stale tags must not silently drive file moves.

Discovery audit: the filter dialog loads tag counts in the background, reuses
them until the index changes, and adds choices in batches, with cancellation
and retry. Advanced matching controls are available under More options. An isolated 40,000-sound,
80,000-tag fixture previously took about 0.26 seconds for the query on one
machine; validate responsiveness on representative libraries before drawing
broader performance conclusions.
