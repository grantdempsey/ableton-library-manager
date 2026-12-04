# Product UX directives

- Design for first-time users without removing useful power-user capabilities.
  Use plain language, safe defaults, and short, explicit instructions that say
  what to do next and what will happen.
- Minimize clicks and decisions. Keep the primary workflow obvious; reveal
  advanced controls and recovery actions when relevant, without hiding
  important warnings, progress, errors, or ways to cancel.
- Every new or changed window must match the shared application palette and
  existing control styles, including normal, hover, disabled, and selected
  states. Do not rely on operating-system defaults for unthemed controls.
  Check the actual window alongside existing screens, including at minimum size.
- Long-running work must visibly start immediately and keep the interface
  responsive. Show the current phase and an activity indicator; show meaningful
  counts or progress when known, not a fabricated percentage. Provide a clear
  stop action when safe and accurately explain any work that cannot be stopped.
  Test waiting, progress, cancellation, completion, and failure at minimum size.
- Open dialogs near their owning window, including on secondary monitors.
  Parent native dialogs appropriately; test positioning with a moved main window
  and nested dialogs without forcing them onto the primary monitor.
- Make every table column sortable and visibly indicate how sorting works.
  Sort the full result set before pagination, use appropriate numeric or date
  ordering, and preserve selections and the underlying operation semantics.
- After a successful action, update the visible results, counts, and selection
  to reflect what happened. Keep failed, skipped, and cancelled items available
  for review; do not make clearing a checkmark look like a completed action.
- Keep optional AI handoffs service-neutral where possible. Explain what will
  be shared, never send library content implicitly, and validate returned
  drafts before saving or using them.
- Preserve files that were skipped or could not be verified. Move, undo, and
  recovery must remain truthful and safe even after cancellation or failure.
- Test complete user workflows and minimum-window layouts, not only individual
  controls. Preserve optional previews and consistent Import/Organize behavior.
