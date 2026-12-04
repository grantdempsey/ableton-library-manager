# tab_matrix.py - Core Automation Logic, Profile Portability Engines & Layout Matrix Assemblies
import tkinter as tk
from tkinter import ttk, filedialog, font as tkfont
import re
import os
import sqlite3
import json
import datetime
import copy
import sorter_engine
import gui_theme
import rule_suggester
import loop_rule_suggester
import sound_match
import webbrowser

_drum_tree = None
_synth_tree = None
_status_label_ref = None
_candidate_tree = None
_loop_path_label = None
_auto_suggest_ref = None


def sound_check_text(check):
    """Plain words for a suggestion's sound check, shown in the Rules tab's Sounds column."""
    if not isinstance(check, dict) or check.get("state") == "off":
        return "Not fingerprinted"
    if check.get("state") == "few_examples":
        return "Too few filed sounds to compare"
    checked = check.get("checked") or 0
    if not checked:
        return "No sounds checked"
    agree = check.get("agree") or 0
    if sound_match.sounds_disagree(check):
        text = f"Sound more like {check.get('other') or 'another folder'} ({agree} of {checked} agree)"
    else:
        text = f"{agree} of {checked} agree"
    missing = (check.get("files") or 0) - checked
    if missing > 0:
        text += f"; {missing} not checked"
    return text


def sound_check_sort_key(text):
    """Best agreement first when sorted descending; unchecked suggestions sort together."""
    match = re.search(r"(\d+) of (\d+) agree", text)
    if not match or not int(match.group(2)):
        return (0, 0.0, text)
    return (1, int(match.group(1)) / int(match.group(2)), text)


def refresh_matrix_data():
    """Distributes dictionary rule matrices out cleanly to their respective table grids."""
    if _drum_tree is not None:
        _drum_tree.delete(*_drum_tree.get_children())
        ordered_patterns = sorter_engine._ordered_rule_patterns({
            "DRUM_KEYWORDS": sorter_engine.DRUM_KEYWORDS,
            "RULE_METADATA": sorter_engine.RULE_METADATA,
        })
        try:
            shadowed = sorter_engine.find_shadowed_rules()
        except Exception:
            shadowed = {}
        for pat in ordered_patterns:
            fld = sorter_engine.DRUM_KEYWORDS[pat]
            metadata = sorter_engine.RULE_METADATA.get(pat, {})
            if not metadata.get("enabled", True):
                state = "Disabled"
            elif not sorter_engine.audio_rule_is_override(pat, fld, metadata):
                state = "Saved (inactive)"
            elif pat in shadowed:
                state = "Never wins"
            else:
                state = "Override"
            _drum_tree.insert(
                '', 'end',
                values=(pat, fld, metadata.get("priority", 0), state, rule_clue(pat)),
                tags=("shadowed",) if state == "Never wins" else ()
            )
        _drum_tree.tag_configure("shadowed", foreground="#ffa94d")
        _drum_tree._apply_table_sort()
            
    if _synth_tree is not None:
        _synth_tree.delete(*_synth_tree.get_children())
        for pat, fld in sorter_engine.SYNTH_EXTS.items():
            _synth_tree.insert('', 'end', values=(pat, fld))
        for pat, fld in sorter_engine.NATIVE_EXTS.items():
            _synth_tree.insert('', 'end', values=(pat, fld))
        _synth_tree._apply_table_sort()
    if _candidate_tree is not None:
        selected = {
            (kind, item.get("token"), item.get("target"), item.get("library_root"))
            for row in _candidate_tree.selection()
            if row in _candidate_tree._records
            for kind, item in (_candidate_tree._records[row],)
        }
        _candidate_tree.delete(*_candidate_tree.get_children())
        _candidate_tree._records = {}
        ordered = sorted(sorter_engine.LEARNED_RULE_CANDIDATES,
                         key=lambda c: (-int(c.get("count", 0) or 0), c.get("token", "")))
        for candidate in ordered:
            if sorter_engine.is_reviewable_learning_candidate(candidate) and _for_active_library(candidate):
                try:
                    placement = sorter_engine.suggest_rule_priority(
                        candidate.get("pattern", ""), candidate.get("target", ""))
                    priority = f"{placement['total'] - placement['position'] + 1} of {placement['total']}"
                except (re.error, ValueError):
                    priority = "-"
                check = candidate.get("sound_check")
                row = _candidate_tree.insert(
                    '', 'end',
                    values=(candidate.get("token", ""), candidate.get("target", ""), priority,
                            candidate.get("count", 0), sound_check_text(check), candidate.get("pattern", ""),
                            candidate.get("evidence_source", "legacy metadata"), "One-shot", "Review", "-"),
                    tags=("sound_disagrees",) if sound_match.sounds_disagree(check) else (),
                )
                _candidate_tree._records[row] = ("one-shot", candidate)
        for candidate in sorter_engine.LOOP_ROLE_CANDIDATES:
            if candidate.get("status", "pending") not in {"pending", "approved"} or not sorter_engine.suggestion_in_library(
                candidate, gui_theme.USER_LIBRARY_PATH, allow_unscoped=False
            ):
                continue
            row = _candidate_tree.insert(
                "", "end",
                values=(candidate["token"], candidate["target"], "-",
                        f"{candidate.get('count', 0)}/{candidate.get('evidence_total', 0)}",
                        "Not checked", "-", "Loop names / Live tags", "Loop",
                        "In use" if candidate.get("status") == "approved" else "Review",
                        candidate.get("would_sort", 0)),
            )
            _candidate_tree._records[row] = ("loop", candidate)
        _candidate_tree.tag_configure("sound_disagrees", foreground=gui_theme.THEME["accent_gold"])
        _candidate_tree._apply_table_sort()
        _candidate_tree.selection_set(tuple(
            row for row, (kind, item) in _candidate_tree._records.items()
            if (kind, item.get("token"), item.get("target"), item.get("library_root")) in selected
        ))
        if hasattr(_candidate_tree, "_update_review_controls"):
            _candidate_tree._update_review_controls()

@sorter_engine.serialized_config
def _sync_config_state(status_msg, edit):
    """Persist staged edits before publishing them to active rules."""
    try:
        expected = None
        if os.path.exists(sorter_engine.CONFIG_FILE):
            with open(sorter_engine.CONFIG_FILE, "rb") as handle:
                expected = handle.read()
            disk_data = sorter_engine._validate_config(json.loads(expected))
        else:
            disk_data = sorter_engine._default_config()
        staged = copy.deepcopy(disk_data)
        edit(staged)
        for key in ("DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS"):
            rules = staged.get(key, {})
            if not isinstance(rules, dict):
                raise ValueError(f"{key} must be an object.")
            for pattern, folder in rules.items():
                if not isinstance(pattern, str) or not isinstance(folder, str) or not folder.strip():
                    raise ValueError(f"{key} must map strings to nonempty folder names.")
                if key == "DRUM_KEYWORDS":
                    re.compile(pattern)
        sorter_engine._write_config(staged, expected_content=expected)
    except (OSError, ValueError, TypeError, KeyError, re.error) as error:
        messagebox.showerror("Sync Failure", f"Rules were not changed: {error}")
        return False
    try:
        sorter_engine.load_external_config()
        refresh_matrix_data()
        if _status_label_ref:
            _status_label_ref.config(text=status_msg, fg=gui_theme.THEME["accent_neon"])
    except (OSError, ValueError, tk.TclError) as error:
        messagebox.showerror("Rules Refresh Failure", f"Rules were saved, but could not be refreshed: {error}")
        return False
    return True


def _reset_sorting_rules(data):
    defaults = sorter_engine._default_config()
    for key in ("DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS", "RULE_METADATA", "LOOP_ROLE_HINTS"):
        data[key] = copy.deepcopy(defaults[key])
    for key in ("LEARNED_RULE_CANDIDATES", "LOOP_ROLE_CANDIDATES"):
        for candidate in data.get(key, []):
            if isinstance(candidate, dict) and candidate.get("status") == "approved":
                candidate["status"] = "stale"
                candidate["stale_reason"] = "Rules were reset; refresh to check current support."


def reset_all_rules(anchor):
    """Start over with built-in rules everywhere."""
    if not ask_confirm(
        anchor, "Reset all rules?",
        "Start over with the built-in rules for loops, one-shots, presets and file types. "
        "Saved built-in sample rules stay inactive; audio analysis chooses categories. "
        "Your custom rules, priorities, on/off choices and learned loop clues are removed, "
        "No new suggestions are scanned; choose Refresh suggestions if needed.\n\n"
        "Not changed: your files, loop folder layout, exclusions and hidden suggestions.\n\n"
        "Your current rules are saved first. To undo, click 'Restore rules…' next to this button.",
        "Reset rules",
    ):
        return False
    try:
        sorter_engine.backup_config(label=sorter_engine.BEFORE_RESET_LABEL)
    except OSError as error:
        show_notice(anchor, "Rules not reset", f"Your current rules could not be saved first, so nothing was changed.\n\n{error}",
                    heading="Nothing changed")
        return False
    if not _sync_config_state("All rules reset to defaults.",
                              _reset_sorting_rules):
        return False
    return True


def _backup_title(backup):
    when = backup["when"].strftime("%b %d, %I:%M %p") if backup["when"] else "Unknown time"
    return f"{when}  ·  before reset" if backup["before_reset"] else when


def restore_rules_backup(anchor):
    """Pick an earlier set of rules and bring it back. Only rule sets that differ from now are shown."""
    theme = gui_theme.THEME
    try:
        backups = sorter_engine.rule_backups()
    except (OSError, ValueError) as error:
        show_notice(anchor, "Restore rules", f"Saved rules could not be read: {error}", heading="Couldn't read backups")
        return False
    if not backups:
        show_notice(anchor, "Restore rules",
                    "There are no saved rules that differ from your current rules. "
                    "A copy is saved automatically whenever rules change.",
                    heading="Nothing to restore")
        return False

    dialog = tk.Toplevel(anchor)
    dialog.title("Restore rules")
    dialog.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(dialog, anchor)
    tk.Label(dialog, text="Go back to earlier rules", font=("Segoe UI", 12, "bold"),
             bg=theme["bg_dark"], fg=theme["accent_neon"]).pack(anchor="w", padx=20, pady=(16, 4))
    tk.Label(dialog, text="Pick a saved set of rules. Your current rules are saved first, so you can come back. "
                          "Files, exclusions and loop folder layout are not changed.",
             font=("Segoe UI", 9), bg=theme["bg_dark"], fg=theme["fg_muted"], wraplength=440,
             justify="left").pack(anchor="w", padx=20, pady=(0, 8))
    listbox = tk.Listbox(dialog, height=min(len(backups), 8), width=56, exportselection=False,
                         bg=theme["bg_field"], fg=theme["fg_light"], font=("Segoe UI", 10),
                         selectbackground=theme["tag_enabled"], selectforeground=theme["bg_dark"],
                         activestyle="none", bd=0, highlightthickness=1,
                         highlightbackground=theme["border"], highlightcolor=theme["border"])
    for backup in backups:
        listbox.insert("end", f"{_backup_title(backup)}  —  {sorter_engine.describe_rule_summary(backup['summary'])}")
    default = next((index for index, backup in enumerate(backups) if backup["before_reset"]), 0)
    listbox.selection_set(default)
    listbox.see(default)
    listbox.pack(fill="both", expand=True, padx=20, pady=(0, 8))
    chosen = {"backup": None}

    def restore_selected(_event=None):
        selection = listbox.curselection()
        if selection:
            chosen["backup"] = backups[selection[0]]
            dialog.destroy()

    listbox.bind("<Double-Button-1>", restore_selected)
    row = tk.Frame(dialog, bg=theme["bg_dark"])
    row.pack(fill="x", padx=20, pady=(0, 16))
    tk.Button(row, text="Restore", width=12, command=restore_selected, bg=theme["btn_primary"],
              fg=theme["btn_primary_fg"], activebackground=theme["btn_primary_hover"],
              activeforeground=theme["btn_primary_fg"], bd=0,
              font=("Segoe UI", 9, "bold")).pack(side="right", padx=(8, 0))
    tk.Button(row, text="Cancel", width=12, command=dialog.destroy, bg=theme["btn_secondary"],
              fg=theme["fg_light"], activebackground=theme["btn_secondary_hover"],
              activeforeground=theme["fg_light"], bd=0, font=("Segoe UI", 9, "bold")).pack(side="right")
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    dialog.bind("<Return>", restore_selected)
    _center_over(dialog, anchor)
    dialog.grab_set()
    dialog.wait_window()
    backup = chosen["backup"]
    if not backup:
        return False
    try:
        restored = sorter_engine.restore_rules_from_backup(backup["path"])
    except (OSError, ValueError, TypeError) as error:
        show_notice(anchor, "Restore failed", f"Your rules were not changed: {error}", heading="Nothing changed")
        return False
    refresh_matrix_data()
    if _status_label_ref:
        try:
            _status_label_ref.config(text=f"Rules restored from {_backup_title(backup)}.",
                                     fg=gui_theme.THEME["accent_neon"])
        except tk.TclError:
            pass
    show_notice(anchor, "Rules restored",
                f"Your rules now match {_backup_title(backup)}: {sorter_engine.describe_rule_summary(restored)}.",
                heading="Done")
    return True

# tab_matrix.py - Piece 2: Workspace Serialization Portability Engines (Import/Export)
def execute_profile_json_export(parent_window):
    """Packages and dumps custom studio sorting dictionaries directly inside the User Library."""
    # 🌟 FIXED CROSS-PLATFORM ROUTING: Dynamically tracks studio paths to stay immune to Mac tracebacks
    user_library_default_route = gui_theme.USER_LIBRARY_PATH
    
    target_filepath = filedialog.asksaveasfilename(
        parent=parent_window,
        title="Export rules profile",
        initialdir=user_library_default_route if os.path.exists(user_library_default_route) else None,
        initialfile="ableton_studio_profile.json",
        defaultextension=".json",
        filetypes=[("Rules profile", "*.json")]
    )
    if not target_filepath:
        return

    try:
        profile_package = {
            "profile_identity": "AFC_Production_Workspace",
            "export_timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "DRUM_KEYWORDS": sorter_engine.DRUM_KEYWORDS,
            "SYNTH_EXTS": sorter_engine.SYNTH_EXTS,
            "NATIVE_EXTS": sorter_engine.NATIVE_EXTS,
            "RULE_METADATA": sorter_engine.RULE_METADATA,
            "LOOP_ROLE_HINTS": sorter_engine.LOOP_ROLE_HINTS,
            "IGNORED_DIRECTORIES": getattr(sorter_engine, 'IGNORED_DIRECTORIES', ["No Key Info"])
        }
        
        with open(target_filepath, 'w', encoding='utf-8') as f:
            json.dump(profile_package, f, indent=4)
            
        if _status_label_ref:
            _status_label_ref.config(
                text="Rules profile exported successfully.",
                fg=gui_theme.THEME["accent_gold"],
            )
        messagebox.showinfo(
            "Export successful",
            f"Rules profile exported as {os.path.basename(target_filepath)}.",
        )
    except Exception as e:
        messagebox.showerror("Export failed", f"Could not export rules profile: {str(e)}")

def execute_profile_json_import(parent_window):
    """Ingests external configuration profiles directly out of the User Library to restore rule parameters."""
    # 🌟 FIXED CROSS-PLATFORM ROUTING: Dynamically tracks studio paths to stay immune to Mac tracebacks
    user_library_default_route = gui_theme.USER_LIBRARY_PATH
    
    target_filepath = filedialog.askopenfilename(
        parent=parent_window,
        title="Import rules profile",
        initialdir=user_library_default_route if os.path.exists(user_library_default_route) else None,
        filetypes=[("Rules profile", "*.json")]
    )
    if not target_filepath:
        return

    try:
        with open(target_filepath, 'r', encoding='utf-8') as f:
            imported_package = json.load(f)

        if not any(k in imported_package for k in ["DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS"]):
            messagebox.showerror(
                "Invalid rules profile",
                "This file does not contain a valid rules profile.",
            )
            return

        confirm_overwrite = messagebox.askyesno(
            "Import rules profile?",
            "This profile adds settings to your current rules. If a rule already exists, "
            "the imported version replaces it.\n\nContinue?",
            icon="warning"
        )
        if not confirm_overwrite:
            return

        def merge_profile(data):
            sorter_engine._validate_config(imported_package)
            for key in ("DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS", "LOOP_ROLE_HINTS"):
                if key in imported_package:
                    data.setdefault(key, {}).update(imported_package[key])
            if "RULE_METADATA" in imported_package:
                data.setdefault("RULE_METADATA", {}).update({
                    pattern: metadata for pattern, metadata in imported_package["RULE_METADATA"].items()
                    if pattern in imported_package.get("DRUM_KEYWORDS", {})
                })
            if "IGNORED_DIRECTORIES" in imported_package:
                ignored = imported_package["IGNORED_DIRECTORIES"]
                if any(not isinstance(item, str) for item in ignored):
                    raise ValueError("IGNORED_DIRECTORIES must contain folder names.")
                data["IGNORED_DIRECTORIES"] = sorted(set(data.get("IGNORED_DIRECTORIES", [])) | set(ignored))

        if _sync_config_state("Rules profile imported.", merge_profile):
            messagebox.showinfo(
                "Import complete",
                "Rules profile imported successfully. Sorting rules updated.",
            )
    except Exception as e:
        messagebox.showerror("Import failed", f"Could not import rules profile: {str(e)}")

# Function 1: Window Generation and Geometry Target Anchoring
def _center_over(win, anchor):
    gui_theme.center_window(win, anchor)


def _usable_window(widget):
    try:
        if widget is None or not widget.winfo_exists():
            return None
        window = widget.winfo_toplevel()
        return window if window.winfo_viewable() else None
    except (tk.TclError, AttributeError, KeyError):
        return None


def _grab_holder():
    root = tk._default_root
    try:
        return _usable_window(root.grab_current()) if root is not None else None
    except (tk.TclError, KeyError):
        return None


def active_window():
    """The window the user is working in: a modal window, then the focused one, then the app."""
    root = tk._default_root
    candidates = [_grab_holder()]
    try:
        candidates.append(root.focus_get() if root is not None else None)
    except (tk.TclError, KeyError):
        pass
    candidates.append(_advanced_popup["window"])
    for candidate in candidates:
        window = _usable_window(candidate)
        if window is not None:
            return window
    return root


def dialog_owner(anchor=None):
    """Keep popups over the window in use, even when the caller passed a hidden or covered window."""
    holder = _grab_holder()
    if holder is not None:
        return holder
    owner = _usable_window(anchor)
    if owner is None or owner is tk._default_root:
        return active_window()
    return owner


def _open_modal(dialog, owner):
    previous_grab = _grab_holder()
    _center_over(dialog, owner)
    dialog.grab_set()
    return previous_grab


def _restore_grab(previous_grab):
    try:
        if previous_grab is not None and previous_grab.winfo_exists() and previous_grab.winfo_viewable():
            previous_grab.grab_set()
            previous_grab.focus_set()
    except tk.TclError:
        pass


def themed_dialog(anchor, title, message, buttons, default=None, heading=None, cards=None,
                  keep_buttons_visible=False, *, existing_window=None):
    """Return a modal choice; an existing window is reused and left open for the next phase."""
    theme = gui_theme.THEME
    if existing_window is None:
        anchor = dialog_owner(anchor)
    dialog = existing_window if existing_window is not None else tk.Toplevel(anchor)
    if existing_window is not None:
        for child in dialog.winfo_children():
            child.destroy()
    dialog.title(title)
    dialog.configure(bg=theme["bg_dark"])
    if existing_window is None and anchor.winfo_viewable():
        gui_theme.configure_window_owner(dialog, anchor)
    screen_width = dialog.winfo_screenwidth()
    screen_height = dialog.winfo_screenheight()
    max_width = min(760, max(240, screen_width - 40))
    max_height = max(220, screen_height - 80)
    message_font = tkfont.Font(root=dialog, family="Segoe UI", size=10)
    card_title_font = tkfont.Font(root=dialog, family="Segoe UI", size=10, weight="bold")
    card_body_font = tkfont.Font(root=dialog, family="Segoe UI", size=9)
    content_lines = [(message, message_font)]
    for card_title, card_body in cards or []:
        content_lines.extend((("", message_font), ("", message_font),
                              (card_title, card_title_font), (card_body, card_body_font)))
    content_width = max(
        (font.measure(line) for content, font in content_lines
         for line in content.split("\n")), default=0,
    )
    heading_label = None
    dialog.resizable(True, True)
    result = {"value": default}
    chosen = tk.BooleanVar(master=dialog, value=False)

    def choose(value):
        result["value"] = value
        if existing_window is None:
            dialog.destroy()
        else:
            chosen.set(True)

    if heading:
        heading_label = tk.Label(
            dialog, text=heading, font=("Segoe UI", 12, "bold"), bg=theme["bg_dark"],
            fg=theme["accent_neon"], anchor="w", justify="left",
        )
        heading_label.pack(fill="x", padx=20, pady=(16, 4))
    content_frame = tk.Frame(dialog, bg=theme["bg_dark"])
    content_frame.pack(
        fill="both", expand=True, padx=20,
        pady=(8 if not heading else 0, 0),
    )
    text = tk.Text(
        content_frame, width=30, height=1, wrap="word",
        bg=theme["bg_field"], fg=theme["fg_light"],
        insertbackground=theme["fg_light"], selectbackground=theme["tag_enabled"],
        selectforeground="#ffffff", highlightbackground=theme["border"],
        highlightcolor=theme["tag_enabled"], highlightthickness=1,
        relief="flat", padx=10, pady=8, font=("Segoe UI", 10),
    )
    scrollbar = tk.Scrollbar(
        content_frame, orient="vertical", command=text.yview,
        bg=theme["bg_panel"], troughcolor=theme["bg_dark"],
        activebackground=theme["hover_dark"], bd=0, highlightthickness=0,
    )
    text.configure(yscrollcommand=scrollbar.set)
    text.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")
    if message:
        text.insert("end", message)
    for card_title, card_body in cards or []:
        text.insert("end", "\n\n")
        text.insert("end", card_title + "\n", "card_title")
        text.insert("end", card_body, "card_body")
    text.tag_configure(
        "card_title", font=("Segoe UI", 10, "bold"), foreground=theme["fg_light"],
    )
    text.tag_configure(
        "card_body", font=("Segoe UI", 9), foreground=theme["fg_muted"],
    )
    text.configure(state="disabled")
    row = tk.Frame(dialog, bg=theme["bg_dark"])
    content_frame.pack_forget()
    row.pack(side="bottom", fill="x", padx=20, pady=(6, 16))
    content_frame.pack(
        fill="both", expand=True, padx=20,
        pady=(8 if not heading else 0, 0),
    )
    action_buttons = []
    initial_button = None
    for label, value in buttons:
        primary = value is True or len(buttons) == 1
        button = tk.Button(
            row, text=label, command=lambda v=value: choose(v), padx=16, height=1,
            bg=theme["btn_primary"] if primary else theme["btn_secondary"],
            fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
            activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
            activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
            disabledforeground=theme["fg_muted"],
            bd=0, font=("Segoe UI", 9, "bold"),
        )
        action_buttons.append(button)
        if initial_button is None and type(value) is type(default) and value == default:
            initial_button = button
    button_widths = [button.winfo_reqwidth() for button in action_buttons]
    horizontal_width = sum(button_widths) + 8 * len(button_widths) + 40
    vertical_buttons = len(buttons) > 3 or horizontal_width > max_width
    footer_width = max(button_widths, default=0) + 40 if vertical_buttons else horizontal_width
    width = min(max_width, max(min(320, max_width), content_width + 84, footer_width))
    if heading_label is not None:
        heading_label.configure(wraplength=max(1, width - 40))
    for button in action_buttons if vertical_buttons else reversed(action_buttons):
        button.pack(
            fill="x" if vertical_buttons else None,
            side=None if vertical_buttons else "right",
            padx=(0, 0) if vertical_buttons else (8, 0),
            pady=(0, 4) if vertical_buttons else 0,
        )

    def wrapped_rows(available_width):
        rows = 0
        for content, font in content_lines:
            for line in content.split("\n"):
                line_rows, used = 1, 0
                for part in re.findall(r"\S+\s*|\s+", line):
                    part_width = font.measure(part)
                    if used and used + part_width > available_width:
                        line_rows += 1
                        used = 0
                    if part_width > available_width:
                        line_rows += (part_width - 1) // available_width
                        used = (part_width - 1) % available_width + 1
                    else:
                        used += part_width
                rows += line_rows
        return max(1, rows)

    available_width = max(1, width - 64 - scrollbar.winfo_reqwidth())
    estimated_rows = wrapped_rows(available_width)
    text.configure(height=min(28, estimated_rows))
    dialog.update_idletasks()
    heading_height = heading_label.winfo_reqheight() + 20 if heading_label is not None else 0
    height = 8 + heading_height + text.winfo_reqheight() + row.winfo_reqheight() + 22
    height = min(max_height, max(120, height))
    dialog.geometry(f"{width}x{height}")
    minimum_height = max(120, row.winfo_reqheight() + heading_height + 60) if keep_buttons_visible else 120
    minimum_width = max(320, footer_width) if keep_buttons_visible else 320
    dialog.minsize(min(minimum_width, width), min(minimum_height, height))
    dialog.protocol("WM_DELETE_WINDOW", lambda: choose(default))
    dialog.bind("<Escape>", lambda _e: choose(default))
    if existing_window is None:
        previous_grab = _open_modal(dialog, anchor)
    else:
        previous_grab = _grab_holder()
        dialog.grab_set()
    (initial_button or action_buttons[0]).focus_set()
    if existing_window is None:
        dialog.wait_window()
    else:
        dialog.bind(
            "<Destroy>",
            lambda event: chosen.set(True) if event.widget is dialog else None,
            add="+",
        )
        dialog.wait_variable(chosen)
    _restore_grab(previous_grab)
    return result["value"]


def plain_rule_name(pattern):
    """Readable text for a rule pattern, e.g. '\\bkick(s)?\\b' -> 'kick(s)', '\\brain\\w*\\b' -> 'starts with rain'."""
    prefix = re.fullmatch(r"(?:\\b|\(\?:\^\|\[\^a-zA-Z0-9\]\))([a-zA-Z0-9]+)\\w\*(?:\\b)?", pattern)
    if prefix:
        return f"starts with {prefix.group(1)}"
    core = pattern.replace("(?:^|[^a-zA-Z0-9])", "").replace("(?:$|[^a-zA-Z0-9])", "").replace("\\b", "")
    core = re.sub(r"\(\?:([^)]*)\)", r"(\1)", core).replace("\\s*", " ").replace(")?", ")")
    return core.strip() or pattern


def rule_clue(pattern):
    clue = plain_rule_name(pattern)
    if re.fullmatch(r"[a-zA-Z0-9 _()\-]+", clue):
        return clue
    return "Custom pattern (see Edit rules)"


def open_filename_tester(anchor):
    """Small window: type a filename and see which rule would sort it."""
    theme = gui_theme.THEME
    win = tk.Toplevel(anchor)
    win.title("Test a filename")
    win.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(win, anchor)
    tk.Label(win, text="Test a filename", font=("Segoe UI", 12, "bold"), bg=theme["bg_dark"],
             fg=theme["accent_neon"]).pack(anchor="w", padx=20, pady=(16, 2))
    tk.Label(win, text="Type or paste a file name to see where your rules would send it. Nothing is moved.",
             font=("Segoe UI", 9), bg=theme["bg_dark"], fg=theme["fg_muted"], wraplength=420,
             justify="left").pack(anchor="w", padx=20, pady=(0, 8))
    var = tk.StringVar()
    entry = tk.Entry(win, textvariable=var, width=54, bg=theme["bg_field"], fg=theme["fg_light"],
                     insertbackground=theme["fg_light"], bd=0, highlightthickness=1,
                     font=("Segoe UI", 10))
    entry.pack(padx=20, ipady=5)
    output = tk.Label(win, text="", font=("Segoe UI", 10), bg=theme["bg_field"], fg=theme["fg_light"],
                      wraplength=420, justify="left", anchor="nw", padx=10, pady=8, height=10, width=60)
    output.pack(fill="x", padx=20, pady=12)

    def update(*_):
        name = var.get().strip()
        if not name:
            output.config(text="Result appears here as you type.")
            return
        info = sorter_engine.explain_filename(name)
        lines = []
        if info["file_type"]:
            ext, folder = info["file_type"]
            lines.append(f"File type rule: {ext} files go to '{folder}'.")
        elif info.get("demo"):
            lines.append(f"Goes to: {info['destination']}")
            lines.append("The name identifies a demo track, so it's kept apart from loops and one-shots.")
        elif info["winner"]:
            lines.append(f"Sample override: {info['winner'][1]}" if info.get("audio")
                         else f"Goes to: {info['destination']}")
            lines.append(f"Winning rule: {plain_rule_name(info['winner'][0])}")
            if info["others"]:
                lines.append("")
                lines.append("Also matched, but lower priority:")
                lines += [f"   {plain_rule_name(p)}  ->  {f}" for p, f in info["others"][:6]]
        elif info.get("type_words"):
            lines.append(f"Goes to: {info['destination']}")
            lines.append("No rule matches, but the name includes a common instrument or sound word.")
            lines.append("Your rules and Live tags still come first.")
        else:
            lines.append("No sample override matches. Audio analysis and Live tags choose the category."
                         if info.get("audio") else "No rule matches this file type.")
        if info.get("audio"):
            lines.append("This checks saved overrides only, not audio. Live tags and loop/one-shot analysis "
                         "are checked during Import or Organize; conflicts stay in place.")
        if info["excluded"]:
            lines.append("")
            lines.append("Skipped because of an exclusion:")
            lines += [f"   {plain_rule_name(p)}  ->  {f}" for p, f in info["excluded"][:6]]
        output.config(text="\n".join(lines))

    var.trace_add("write", update)
    update()
    row = tk.Frame(win, bg=theme["bg_dark"])
    row.pack(fill="x", padx=20, pady=(0, 16))
    tk.Button(row, text="Close", width=12, command=win.destroy, bg=theme["btn_secondary"],
              fg=theme["fg_light"], bd=0, font=("Segoe UI", 9, "bold")).pack(side="right")
    win.bind("<Escape>", lambda _e: win.destroy())
    _center_over(win, anchor)
    entry.focus_set()


def open_loop_layout(anchor, library):
    """Pick which folder levels loops are filed into, and in what order."""
    theme = gui_theme.THEME
    names = {"role": "Role / use", "bpm": "Tempo (BPM range)", "key": "Musical key"}
    samples = {"role": "Drums & Percussion", "bpm": "100-114 BPM", "key": "AMIN"}
    win = tk.Toplevel(anchor)
    win.title("Loop folder layout")
    win.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(win, anchor)
    state = {"levels": [[level, level == "role"] for level in sorter_engine.LOOP_LEVELS],
             "recommended": None, "advanced": False}

    def label(text, font=("Segoe UI", 9), fg=None, **pack):
        widget = tk.Label(win, text=text, font=font, bg=theme["bg_dark"], fg=fg or theme["fg_muted"],
                          wraplength=460, justify="left", anchor="w")
        widget.pack(fill="x", padx=20, **pack)
        return widget

    label("Loop folder layout", ("Segoe UI", 12, "bold"), theme["accent_neon"], pady=(16, 2))
    label("Keep loops in one folder by role / use. BPM and key do not need extra folders. "
          "Save this layout, then run Organize to apply it to app-managed folders.", pady=(0, 8))
    if sorter_engine.LOOP_LAYOUT != ["role"]:
        label("Your saved layout is unchanged until you click Save. Advanced settings remain "
              "available for custom layouts.", pady=(0, 8))
    advice = label("Checking how many loops have a clear role… You can save the role-only layout now.",
                   fg=theme["fg_light"], pady=(0, 4))
    progress = ttk.Progressbar(win, mode="indeterminate", style=gui_theme.green_progress_style(win))
    progress.pack(fill="x", padx=20, pady=(0, 8))
    progress.start(12)
    rows = tk.Frame(win, bg=theme["bg_field"])
    example = label("", font=("Consolas", 9), fg=theme["accent_gold"], pady=(10, 2))
    message = label("", fg=theme["fg_light"], pady=(0, 4))

    def toggle_advanced():
        state["advanced"] = not state["advanced"]
        advanced_button.configure(text="Hide advanced layout" if state["advanced"] else "Advanced layout…")
        render()
        _center_over(win, anchor)

    advanced_button = tk.Button(
        win, text="Advanced layout…", command=toggle_advanced, bg=theme["btn_secondary"],
        fg=theme["fg_light"], activebackground=theme["btn_secondary_hover"],
        activeforeground=theme["fg_light"], bd=0, font=("Segoe UI", 9, "bold"),
    )
    advanced_button.pack(anchor="w", padx=20, pady=(0, 6), before=example)

    def enabled_layout():
        return [level for level, on in state["levels"] if on]

    def render():
        if state["advanced"]:
            rows.pack(fill="x", padx=20, before=example)
        else:
            rows.pack_forget()
        for child in rows.winfo_children():
            child.destroy()
        for index, (level, on) in enumerate(state["levels"]):
            row = tk.Frame(rows, bg=theme["bg_field"])
            row.pack(fill="x", padx=8, pady=3)
            var = tk.BooleanVar(value=on)

            def toggle(i=index, v=var):
                state["levels"][i][1] = v.get()
                render()

            tk.Checkbutton(row, text=f"{index + 1}.  {names[level]}", variable=var, command=toggle,
                           bg=theme["bg_field"], fg=theme["fg_light"], selectcolor=theme["bg_dark"],
                           activebackground=theme["bg_field"], activeforeground=theme["fg_light"],
                           font=("Segoe UI", 10), anchor="w").pack(side="left")
            for text, delta in (("▼", 1), ("▲", -1)):
                target = index + delta
                tk.Button(row, text=text, width=3, bd=0, bg=theme["btn_secondary"], fg=theme["fg_light"],
                          state="normal" if 0 <= target < len(state["levels"]) else "disabled",
                          command=lambda i=index, t=target: move(i, t)).pack(side="right", padx=(4, 0))
        parts = ["Samples", "Loops"] + [samples[level] for level in enabled_layout()] + ["My Loop 105 BPM Amin.wav"]
        example.config(text="Example:  " + "\\".join(parts))

    def move(index, target):
        state["levels"][index], state["levels"][target] = state["levels"][target], state["levels"][index]
        message.config(text="")
        render()

    def describe(result):
        stats = result["stats"]
        taxonomy = result.get("role_taxonomy", {})
        role_total = taxonomy.get("total", 0)
        if not result["loops"] and not role_total:
            return "No loops found yet. Role / use is a safe starting layout."
        lines = [f"Recommended: {', then '.join(names[l] for l in result['layout']) or 'no sub-folders'}."]
        percent = round(stats["role"]["coverage"] * 100)
        lines.append(f"•  Role / use: {percent}% of {role_total:,} loops have a clear role.")
        unclear = taxonomy.get("categories", {}).get("Needs review", 0)
        if unclear:
            noun = "loop has" if unclear == 1 else "loops have"
            lines.append(f"{unclear:,} {noun} no clear role yet and would go to Needs review. "
                         "Optional suggestions in Sample overrides can help sort them.")
        return "\n".join(lines)

    def apply_recommendation():
        result = state["recommended"]
        if not result:
            return
        chosen = result["layout"]
        state["levels"] = [[level, True] for level in chosen] + \
                          [[level, False] for level in sorter_engine.LOOP_LEVELS if level not in chosen]
        message.config(text="Recommended layout selected. Click Save to keep it.")
        render()

    def save():
        layout = enabled_layout()
        if _sync_config_state(
            "Loop layout saved: " + (" > ".join(names[l] for l in layout) or "no sub-folders"),
            lambda data: data.update(LOOP_LAYOUT=layout),
        ):
            message.config(text="Saved. Run Organize to apply this layout. "
                                "Only app-managed loop folders are moved; custom folders are left alone.")

    render()
    row = tk.Frame(win, bg=theme["bg_dark"])
    row.pack(fill="x", padx=20, pady=(6, 16))
    tk.Button(row, text="Close", width=10, command=win.destroy, bg=theme["btn_secondary"],
              fg=theme["fg_light"], bd=0, font=("Segoe UI", 9, "bold")).pack(side="right")
    tk.Button(row, text="Save", width=10, command=save, bg=theme["btn_primary"],
              fg=theme["btn_primary_fg"], bd=0, font=("Segoe UI", 9, "bold")).pack(side="right", padx=8)
    recommend_button = tk.Button(row, text="Use recommended", command=apply_recommendation, state="disabled",
                                 bg=theme["tag_enabled"], fg="white", activebackground=theme["tag_enabled"],
                                 activeforeground="white", bd=0, font=("Segoe UI", 9, "bold"), padx=10, pady=3)
    recommend_button.pack(side="left")
    result = {}
    stopped = {"value": False}

    def work():
        try:
            result["value"] = sorter_engine.recommend_loop_layout(
                library, should_cancel=lambda: stopped["value"],
            )
        except (OSError, ValueError, sqlite3.Error) as error:
            result["error"] = str(error)

    def stop_scan(event=None):
        if event is None or event.widget is win:
            stopped["value"] = True

    win.bind("<Destroy>", stop_scan, add="+")

    def poll():
        if getattr(win._root(), "_closing", False):
            return
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        if thread.is_alive():
            win.after(150, poll)
            return
        progress.stop()
        progress.pack_forget()
        if "error" in result or "value" not in result:
            advice.configure(text="Couldn't check your loops: " + result.get("error", "the check did not finish.")
                             + " You can still choose a layout yourself.")
            _center_over(win, anchor)
            return
        state["recommended"] = result["value"]
        advice.config(text=describe(result["value"]))
        recommend_button.config(state="normal")
        _center_over(win, anchor)

    thread = gui_theme.start_background_job(
        win, work, cancel=stop_scan, library_job="Loop layout scan"
    )
    if thread is not None:
        win.after(150, poll)
    else:
        progress.stop()
        progress.pack_forget()
        advice.configure(text="Wait for the current Library operation to finish, then try again.")
    win.bind("<Escape>", lambda _e: win.destroy())
    _center_over(win, anchor)
    return win


def open_suggestion_quarantine(anchor):
    """Review set-aside suggestions and restore them for a fresh scan."""
    theme = gui_theme.THEME
    win = tk.Toplevel(anchor)
    win.title("Hidden suggestions")
    win.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(win, anchor)
    win.geometry("760x420")
    win.minsize(560, 300)
    tk.Label(
        win, text="These suggestions are not used or offered during refresh. "
        "Restore one, then refresh its suggestions to check it against the current library. "
        "Restoring does not enable a rule or move files.",
        bg=theme["bg_dark"], fg=theme["fg_light"], wraplength=520, justify="left",
        anchor="w",
    ).pack(fill="x", padx=12, pady=(12, 6))
    footer = tk.Frame(win, bg=theme["bg_dark"])
    footer.pack(side="bottom", fill="x", padx=12, pady=10)
    status = tk.StringVar(value="Select a suggestion to restore.")
    tk.Label(
        win, textvariable=status, bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w",
    ).pack(side="bottom", fill="x", padx=12)
    body = tk.Frame(win, bg=theme["bg_dark"])
    body.pack(fill="both", expand=True, padx=12)
    scroll = ttk.Scrollbar(body)
    scroll.pack(side="right", fill="y")
    horizontal = ttk.Scrollbar(body, orient="horizontal")
    horizontal.pack(side="bottom", fill="x")
    tree = ttk.Treeview(
        body, columns=("type", "word", "folder", "library"), show="headings",
        selectmode="browse", yscrollcommand=scroll.set, xscrollcommand=horizontal.set,
    )
    tree.pack(fill="both", expand=True)
    scroll.configure(command=tree.yview)
    horizontal.configure(command=tree.xview)
    for column, heading, width in (
        ("type", "Type", 80), ("word", "Filename clue", 120),
        ("folder", "Suggested folder", 160), ("library", "Library", 300),
    ):
        tree.heading(column, text=heading)
        tree.column(column, width=width, anchor="w")
    apply_sort = gui_theme.make_table_sortable(tree)
    records = {}

    def render():
        tree.delete(*tree.get_children())
        records.clear()
        for kind, label, candidates, statuses in (
            ("one-shot", "One-shot", sorter_engine.LEARNED_RULE_CANDIDATES, {"rejected"}),
            ("loop", "Loop", sorter_engine.LOOP_ROLE_CANDIDATES, {"rejected", "removed"}),
        ):
            for candidate in candidates:
                if candidate.get("status") not in statuses:
                    continue
                root = candidate.get("library_root")
                item = tree.insert("", "end", values=(
                    label, candidate.get("token", ""), candidate.get("target", ""),
                    root or "Older suggestion (library not recorded)",
                ))
                records[item] = (kind, candidate.get("token"), candidate.get("target"), root)
        apply_sort()
        restore_button.configure(state="disabled")
        if not records:
            status.set("No hidden suggestions.")

    def restore():
        selection = tree.selection()
        if not selection:
            return
        try:
            sorter_engine.restore_quarantined_suggestion(*records[selection[0]])
        except (OSError, ValueError, sqlite3.Error) as error:
            messagebox.showerror("Restore suggestion", str(error), parent=win)
            return
        render()
        status.set("Restored. Refresh the matching suggestions to check them again.")

    restore_button = tk.Button(
        footer, text="Restore for review", command=restore, state="disabled",
        bg=theme["btn_primary"], fg=theme["btn_primary_fg"],
        activebackground=theme["btn_primary_hover"], activeforeground=theme["btn_primary_fg"],
        disabledforeground=theme["fg_muted"], bd=0, padx=8,
    )
    restore_button.pack(side="left")
    tk.Button(
        footer, text="Close", command=win.destroy, bg=theme["btn_secondary"],
        fg=theme["fg_light"], activebackground=theme["btn_secondary_hover"],
        activeforeground=theme["fg_light"], bd=0, padx=8,
    ).pack(side="right")
    tree.bind(
        "<<TreeviewSelect>>",
        lambda _event: restore_button.configure(state="normal" if tree.selection() else "disabled"),
    )
    render()
    win.bind("<Escape>", lambda _event: win.destroy())
    _center_over(win, anchor)
    return win


def open_loop_role_suggestions(anchor, library):
    """Review filename words that may help file loops by role/use."""
    theme = gui_theme.THEME
    win = tk.Toplevel(anchor)
    win.title("Loop classification suggestions")
    win.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(win, anchor)
    win.geometry("900x470")
    win.minsize(720, 360)

    tk.Label(
        win, text="Loop classification suggestions", font=("Segoe UI", 12, "bold"),
        bg=theme["bg_dark"], fg=theme["accent_neon"], anchor="w"
    ).pack(fill="x", padx=16, pady=(14, 3))
    intro = tk.Label(
        win,
        text="Words found in loop names that could sort loops that are unsorted today. "
             "Each is a known sound word (or matches your Live tags) and the rest of the name agrees. "
             "Ctrl- or Shift-click to choose several. Using a suggestion changes future filing only; "
             "nothing moves until you Organize.",
        font=("Segoe UI", 9), bg=theme["bg_dark"], fg=theme["fg_muted"],
        wraplength=850, justify="left", anchor="w"
    )
    intro.pack(fill="x", padx=16, pady=(0, 8))
    intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(1, event.width)))

    footer = tk.Frame(win, bg=theme["bg_dark"])
    footer.pack(side="bottom", fill="x", padx=16, pady=(5, 14))
    status = tk.Label(
        win, text="Checking loop names…", font=("Segoe UI", 9),
        bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w",
    )
    status.pack(side="bottom", fill="x", padx=16, pady=(6, 2))
    body = tk.Frame(win, bg=theme["bg_dark"])
    body.pack(fill="both", expand=True, padx=16)
    body.columnconfigure(0, weight=1)
    body.rowconfigure(0, weight=1)
    table_frame = tk.Frame(body, bg=theme["bg_dark"])
    table_frame.grid(row=0, column=0, sticky="nsew")
    scroll = ttk.Scrollbar(table_frame)
    scroll.pack(side="right", fill="y")
    tree = ttk.Treeview(
        table_frame, columns=("word", "folder", "sorts", "support", "state"),
        show="headings", yscrollcommand=scroll.set, selectmode="extended",
    )
    tree.pack(fill="both", expand=True)
    scroll.configure(command=tree.yview)
    for column, heading, width in (
        ("word", "Filename clue", 100), ("folder", "Suggested folder", 130),
        ("sorts", "Would sort", 80), ("support", "Agree / checked", 105), ("state", "Status", 65),
    ):
        tree.heading(column, text=heading)
        tree.column(column, width=width, minwidth=60, anchor="w")
    apply_sort = gui_theme.make_table_sortable(tree)

    action_panel = tk.Frame(
        body, bg=theme["bg_field"], bd=0, highlightthickness=1, highlightbackground=theme["border"], highlightcolor=theme["border"], relief="flat", padx=8, pady=4,
    )
    action_panel.grid(row=0, column=1, sticky="ns", padx=(14, 0))
    action_panel.configure(width=230)
    action_panel.grid_propagate(False)
    tk.Label(
        action_panel, text="Suggestion actions",
        font=("Segoe UI", 10, "bold"), bg=theme["bg_field"],
        fg=theme["fg_light"], anchor="w",
    ).pack(fill="x", pady=(0, 3))
    state = {"busy": False, "records": {}}
    buttons = {}
    select_all = gui_theme.bind_page_select_all(tree, lambda: not state["busy"])

    def library_key():
        return (
            os.path.normcase(os.path.abspath(library))
            if isinstance(library, str) and library else None
        )

    def render():
        selected = {
            (state["records"][row]["token"], state["records"][row]["target"])
            for row in tree.selection() if row in state["records"]
        }
        tree.delete(*tree.get_children())
        state["records"].clear()
        current_root = library_key()
        visible = [
            item for item in sorter_engine.LOOP_ROLE_CANDIDATES
            if item.get("status", "pending") in {"pending", "approved"}
            and current_root is not None
            and isinstance(item.get("library_root"), str)
            and os.path.normcase(os.path.abspath(item["library_root"])) == current_root
        ]
        visible.sort(key=lambda item: (-int(item.get("would_sort", 0)), -int(item.get("count", 0)), item.get("token", "")))
        for item in visible:
            iid = tree.insert(
                "", "end",
                values=(
                    item["token"], item["target"],
                    item.get("would_sort", "—"),
                    f"{item['count']}/{item['evidence_total']}",
                    "In use" if item.get("status") == "approved" else "Review",
                ),
            )
            state["records"][iid] = item
        apply_sort()
        tree.selection_set(tuple(
            row for row, item in state["records"].items()
            if (item["token"], item["target"]) in selected
        ))
        update_actions()

    def selected_candidate():
        selection = tree.selection()
        return state["records"].get(selection[0]) if len(selection) == 1 else None

    def selected_pending():
        return [state["records"][iid] for iid in tree.selection()
                if iid in state["records"] and state["records"][iid].get("status", "pending") == "pending"]

    def pending_candidates():
        current_root = library_key()
        if current_root is None:
            return []
        return [
            item for item in sorter_engine.LOOP_ROLE_CANDIDATES
            if item.get("status", "pending") == "pending"
            and isinstance(item.get("library_root"), str)
            and os.path.normcase(os.path.abspath(item["library_root"])) == current_root
        ]

    def update_actions(_event=None):
        candidate = selected_candidate()
        chosen = selected_pending()
        pending = bool(chosen)
        approved = candidate is not None and candidate.get("status") == "approved"
        if "Use this suggestion" in buttons:
            many = len(chosen) > 1
            buttons["Use this suggestion"].configure(
                text=f"Use {len(chosen)} selected suggestions" if many else "Use this suggestion")
            buttons["Hide suggestion"].configure(
                text=f"Hide {len(chosen)} selected" if many else "Hide suggestion")
        enabled = {
            "Select all": bool(tree.get_children()),
            "Use this suggestion": pending,
            "Use all suggestions": bool(pending_candidates()),
            "Hide suggestion": pending,
            "Stop using this suggestion": approved,
            "Refresh suggestions": True,
        }
        for name, button in buttons.items():
            button.configure(
                state="disabled" if state["busy"] or not enabled.get(name, False) else "normal"
            )

    def set_busy(busy):
        state["busy"] = busy
        update_actions()
        if not busy and state.pop("refresh_pending", False):
            render()

    def refresh():
        if state["busy"]:
            return
        if not library or not os.path.isdir(library):
            status.configure(text="The configured User Library is unavailable.")
            messagebox.showerror(
                "Loop suggestions",
                "Check the User Library location before refreshing suggestions.",
                parent=win,
            )
            return
        set_busy(True)
        status.configure(text="Refreshing loop suggestions in the background…")
        result = {}

        def work():
            try:
                suggestions = loop_rule_suggester.suggest_loop_role_rules(library)
                result["added"] = loop_rule_suggester.store_loop_role_suggestions(
                    suggestions, library_root=library
                )
                result["count"] = len(suggestions)
            except (OSError, ValueError, sqlite3.Error) as error:
                result["error"] = str(error)

        def poll():
            if not win.winfo_exists():
                return
            if thread.is_alive():
                win.after(50, poll)
                return
            set_busy(False)
            if "error" in result:
                status.configure(text="Suggestions could not be refreshed.")
                messagebox.showerror("Loop suggestions", result["error"], parent=win)
                return
            render()
            count = result["count"]
            added = result["added"]
            if count:
                status.configure(
                    text=f"Found {count:,} supported suggestion"
                    f"{'s' if count != 1 else ''}; {added:,} new. Select one to review."
                )
            else:
                status.configure(
                    text="No new suggestions; your current filing rules are unchanged."
                )

        thread = gui_theme.start_background_job(
            win, work, library_job="Loop suggestion scan"
        )
        if thread is None:
            set_busy(False)
            status.configure(
                text="Wait for the current Library operation to finish, then refresh suggestions."
            )
            return
        win.after(50, poll)

    def review(decision, candidates):
        if state["busy"] or not candidates:
            return
        set_busy(True)
        status.configure(
            text="Checking current Library support before saving your choice…"
            if decision == "approved" else "Saving your choice…"
        )
        selections = tuple(
            (item["token"], item["target"], item["library_root"])
            for item in candidates
        )
        result = {}

        def work():
            try:
                loop_rule_suggester.review_loop_role_suggestions(selections, decision)
                result["completed"] = True
            except (OSError, ValueError, sqlite3.Error) as error:
                result["error"] = str(error)

        def poll():
            if not win.winfo_exists():
                return
            if thread.is_alive():
                win.after(50, poll)
                return
            set_busy(False)
            if "error" in result:
                status.configure(text="Saving did not finish. Your selection was kept; check saved rules before retrying.")
                messagebox.showerror("Loop suggestions", result["error"], parent=win)
                return
            resume = state.pop("resume_index", None)
            render()
            rows = tree.get_children()
            if rows and resume is not None:
                row = rows[min(resume, len(rows) - 1)]
                tree.selection_set(row)
                tree.focus(row)
                tree.see(row)
            count = len(candidates)
            if decision == "approved":
                status.configure(
                    text=f"Approved {count} suggestion{'s' if count != 1 else ''}. "
                         "Folder layout is separate; run Organize to move files."
                )
            else:
                status.configure(
                    text=f"Hid {count} suggestion{'s' if count != 1 else ''}."
                )

        thread = gui_theme.start_background_job(
            win, work, library_job="Loop suggestion review"
        )
        if thread is None:
            set_busy(False)
            status.configure(
                text="Wait for the current Library operation to finish, then try again."
            )
            return
        win.after(50, poll)

    def remember_place():
        selection = tree.selection()
        state["resume_index"] = min(tree.index(iid) for iid in selection) if selection else None

    def use_selected():
        chosen = selected_pending()
        if not chosen:
            messagebox.showwarning(
                "Select a suggestion", "Select a suggestion marked Review first.", parent=win
            )
            return
        remember_place()
        review("approved", chosen)

    def use_all():
        pending = pending_candidates()
        if not pending:
            status.configure(text="There are no suggestions to review.")
            return
        if ask_confirm(
            win, "Use all loop suggestions",
            f"Use all {len(pending):,} suggestions from this Library? Future Organize runs "
            "will use these filename clues for loop classification. No files move now; "
            "folder layout is separate. If any suggestion is no longer supported, none will be added.",
            yes_text="Use all",
        ):
            review("approved", pending)

    def dismiss_selected():
        chosen = selected_pending()
        if not chosen:
            messagebox.showwarning(
                "Select a suggestion", "Select a suggestion marked Review first.", parent=win
            )
            return
        names = ", ".join(f"'{item['token']} → {item['target']}'" for item in chosen[:3])
        if len(chosen) > 3:
            names += f" and {len(chosen) - 3} more"
        if not ask_confirm(
            win,
            "Hide suggestion?",
            f"Hide {names} for this Library. "
            "Hidden suggestions are not used or offered again on refresh. You can restore them from Hidden suggestions.",
            yes_text="Hide",
        ):
            return
        remember_place()
        review("rejected", chosen)

    def stop_using_selected():
        candidate = selected_candidate()
        if candidate is None or candidate.get("status") != "approved":
            messagebox.showwarning(
                "Select a suggestion", "Select one suggestion marked In use.", parent=win
            )
            return
        if state["busy"]:
            return
        if not ask_confirm(
            win, "Stop using this suggestion?",
            f"Stop using '{candidate['token']}' for loop classification? This affects future "
            "filing only; it does not move files. The suggestion moves to Hidden suggestions, where you can restore it.",
            yes_text="Stop using",
        ):
            return
        set_busy(True)
        status.configure(text="Stopping this suggestion…")
        result = {}

        def work():
            try:
                loop_rule_suggester.remove_loop_role_hint(candidate["token"])
            except (OSError, ValueError, sqlite3.Error) as error:
                result["error"] = str(error)

        def poll():
            if not win.winfo_exists():
                return
            if thread.is_alive():
                win.after(50, poll)
                return
            set_busy(False)
            if "error" in result:
                status.configure(text="The suggestion is still in use.")
                messagebox.showerror("Loop suggestions", result["error"], parent=win)
                return
            render()
            status.configure(text="Stopped using this suggestion; no files moved.")

        thread = gui_theme.start_background_job(
            win, work, library_job="Update loop filing suggestions"
        )
        if thread is None:
            set_busy(False)
            status.configure(
                text="Wait for the current Library operation to finish, then try again."
            )
            return
        win.after(50, poll)

    tree.bind("<<TreeviewSelect>>", update_actions, add="+")
    for text, command, primary in (
        ("Select all", select_all, False),
        ("Use this suggestion", use_selected, True),
        ("Use all suggestions", use_all, False),
        ("Hide suggestion", dismiss_selected, False),
        ("Stop using this suggestion", stop_using_selected, False),
    ):
        button = tk.Button(
            action_panel, text=text, command=command,
            bg=theme["btn_primary"] if primary else theme["btn_secondary"],
            fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
            activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
            activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
            bd=0, highlightthickness=0 if primary else 1, highlightbackground=theme["border"], highlightcolor=theme["border"], relief="flat",
            font=("Segoe UI", 9, "bold" if primary else "normal"),
            height=1, wraplength=190,
        )
        button.pack(fill="x", pady=(0, 3))
        buttons[text] = button
    refresh_button = tk.Button(
        footer, text="Refresh suggestions", command=refresh,
        bg=theme["btn_secondary"], fg=theme["fg_light"],
        activebackground=theme["btn_secondary_hover"],
        activeforeground=theme["fg_light"], bd=0, highlightthickness=1, highlightbackground=theme["border"], highlightcolor=theme["border"], relief="flat",
        font=("Segoe UI", 9, "bold"),
    )
    refresh_button.pack(side="left")
    buttons["Refresh suggestions"] = refresh_button
    tk.Button(
        footer, text="Hidden suggestions…", command=lambda: open_suggestion_quarantine(win),
        bg=theme["btn_secondary"], fg=theme["fg_light"],
        activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
        bd=0, font=("Segoe UI", 9, "bold"),
    ).pack(side="left", padx=8)
    tk.Button(
        footer, text="Close", command=win.destroy, bg=theme["btn_secondary"],
        fg=theme["fg_light"], bd=0, font=("Segoe UI", 9, "bold"),
    ).pack(side="right")
    render()
    win.bind("<Escape>", lambda _event: win.destroy())
    _center_over(win, anchor)
    root = win._root()
    def changed(_event):
        if state["busy"]:
            state["refresh_pending"] = True
        else:
            render()

    binding = root.bind("<<RuleSuggestionsChanged>>", changed, add="+")
    win.bind("<Destroy>", lambda event: (
        root.unbind("<<RuleSuggestionsChanged>>", binding) if event.widget is win else None
    ), add="+")
    refresh()
    return win


def _loop_path_text():
    labels = {"role": "<Role / use>", "bpm": "<BPM range>", "key": "<Key>"}
    parts = [labels[level] for level in sorter_engine.LOOP_LAYOUT if level in labels]
    return "Samples\\Loops\\" + "\\".join(parts) if parts else "Samples\\Loops"


def ask_confirm(anchor, title, message, yes_text="Yes"):
    return bool(themed_dialog(anchor, title, message, [("Cancel", False), (yes_text, True)], default=False))


def ask_confirm_cards(anchor, title, message, yes_text, cards):
    return bool(themed_dialog(anchor, title, message, [("Cancel", False), (yes_text, True)],
                              default=False, cards=cards))


def show_notice(anchor, title, message, heading=None, cards=None):
    themed_dialog(anchor, title, message, [("OK", None)], heading=heading, cards=cards)


_advanced_popup = {"window": None}


def _default_anchor():
    return active_window()


class _ThemedMessageBox:
    """Drop-in for tkinter.messagebox that shows themed dialogs centered over the window in use."""

    @staticmethod
    def _notice(title, message, **kwargs):
        show_notice(kwargs.get("parent") or _default_anchor(), title, message)

    showinfo = showwarning = showerror = _notice

    @staticmethod
    def askyesno(title, message, **kwargs):
        return ask_confirm(kwargs.get("parent") or _default_anchor(), title, message)


messagebox = _ThemedMessageBox()


def ask_fields(anchor, title, message, labels):
    """Modal form centered over `anchor`; returns a list of entered strings or None if cancelled."""
    theme = gui_theme.THEME
    anchor = dialog_owner(anchor)
    dialog = tk.Toplevel(anchor)
    dialog.title(title)
    dialog.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(dialog, anchor)
    result = {"value": None}
    entries = []
    tk.Label(dialog, text=message, font=("Segoe UI", 10), bg=theme["bg_dark"], fg=theme["fg_light"],
             anchor="w", wraplength=380, justify="left").pack(fill="x", padx=20, pady=(16, 8))
    for label in labels:
        tk.Label(dialog, text=label, font=("Segoe UI", 9, "bold"), bg=theme["bg_dark"],
                 fg=theme["fg_muted"], anchor="w").pack(fill="x", padx=20)
        entry = tk.Entry(dialog, font=("Segoe UI", 10), bg=theme["bg_field"], fg=theme["fg_light"],
                         insertbackground=theme["fg_light"], bd=0, relief="flat")
        entry.pack(fill="x", padx=20, pady=(2, 8), ipady=4)
        entries.append(entry)

    def submit():
        result["value"] = [e.get().strip() for e in entries]
        dialog.destroy()

    row = tk.Frame(dialog, bg=theme["bg_dark"])
    row.pack(fill="x", padx=20, pady=(6, 16))
    tk.Button(row, text="Continue", command=submit, width=12, bg=theme["btn_primary"], fg=theme["btn_primary_fg"],
              bd=0, font=("Segoe UI", 9, "bold")).pack(side="right", padx=(8, 0))
    tk.Button(row, text="Cancel", command=dialog.destroy, width=12, bg=theme["btn_secondary"],
              fg=theme["fg_light"], bd=0, font=("Segoe UI", 9, "bold")).pack(side="right")
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    previous_grab = _open_modal(dialog, anchor)
    entries[0].focus_set()
    dialog.wait_window()
    _restore_grab(previous_grab)
    return result["value"]


def launch_interactive_rule_builder(parent_win):
    """Spawns an interactive custom expression template generation dialog popup."""
    popup = tk.Toplevel(parent_win)
    popup.title("Add a custom rule")
    popup.geometry("540x440")
    popup.minsize(340, 360)
    popup.configure(bg=gui_theme.THEME["bg_dark"])
    popup.grab_set()

    gui_theme.configure_window_owner(popup, parent_win)
    _center_over(popup, parent_win)

    # Initialize tracking variables for custom user entry overrides
    var_custom_regex = tk.BooleanVar(value=False)
    var_user_typed_folder = tk.BooleanVar(value=False)

    tk.Label(
        popup, text="Fill in the blanks to build your sorting rule:", 
        font=("Segoe UI", 10, "bold"), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"]
    ).pack(anchor="w", padx=20, pady=(20, 10))

    # Hand off window configurations down to individual field builders
    build_rule_input_matrix_fields(popup, var_custom_regex, var_user_typed_folder)

# Function 2: UI Form Construction and Component Generation Triggers
def build_rule_input_matrix_fields(popup, var_custom_regex, var_user_typed_folder):
    """Assembles layout forms and connects dynamic input elements to tracking loops."""
    f_conv = tk.Frame(popup, bg=gui_theme.THEME["bg_dark"])
    f_conv.pack(fill="x", padx=20, pady=5)

    lbl_prefix = tk.Label(f_conv, text="When file name contains the word:", font=("Segoe UI", 9), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"])
    lbl_prefix.grid(row=0, column=0, sticky="w", pady=6)
    
    ent_token = tk.Entry(f_conv, font=("Segoe UI", 9), bg=gui_theme.THEME["bg_field"], fg=gui_theme.THEME["fg_light"], insertbackground=gui_theme.THEME["fg_light"], bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["tag_enabled"], relief="flat", width=22)
    ent_token.grid(row=0, column=1, padx=8, sticky="w")

    tk.Label(f_conv, text="Move it into a subfolder named:", font=("Segoe UI", 9), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"]).grid(row=1, column=0, sticky="w", pady=6)
    
    f_folder_input = tk.Frame(f_conv, bg=gui_theme.THEME["bg_dark"])
    f_folder_input.grid(row=1, column=1, padx=8, sticky="w")
    
    ent_fld = tk.Entry(f_folder_input, font=("Segoe UI", 9), bg=gui_theme.THEME["bg_field"], fg=gui_theme.THEME["fg_light"], insertbackground=gui_theme.THEME["fg_light"], bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["tag_enabled"], relief="flat", width=22)
    ent_fld.pack(side="left")

    lbl_hint = tk.Label(f_folder_input, text="(or type custom name)", font=("Segoe UI", 8, "italic"), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"])
    lbl_hint.pack(side="left", padx=6)

    # Wipe descriptive auto-text guides upon detecting immediate typing overrides
    ent_fld.bind("<Key>", lambda e: [var_user_typed_folder.set(True), lbl_hint.pack_forget()])

    tk.Label(f_conv, text="✨ Add to an existing sorting folder:", font=("Segoe UI", 9), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"]).grid(row=2, column=0, sticky="w", pady=(14, 2))
    
    cb_existing = ttk.Combobox(f_conv, font=("Segoe UI", 9), state="readonly", width=20)
    existing_folders = sorted(list(set(sorter_engine.DRUM_KEYWORDS.values())))
    cb_existing['values'] = ["-- Select Active Folder --"] + existing_folders
    cb_existing.current(0)
    cb_existing.grid(row=2, column=1, padx=8, pady=(14, 2), sticky="w")

    # Forward configurations down to structural display calculators
    assemble_formula_preview_blocks(popup, f_conv, ent_token, ent_fld, cb_existing, lbl_prefix, lbl_hint, var_custom_regex, var_user_typed_folder)

# Function 3: Text Formula Analyzers and Live Validation Loops
def assemble_formula_preview_blocks(popup, f_conv, ent_token, ent_fld, cb_existing, lbl_prefix, lbl_hint, var_custom_regex, var_user_typed_folder):
    """Sets up the live regex code syntax visualizer block and links variable bindings."""
    f_toggle = tk.Frame(popup, bg=gui_theme.THEME["bg_dark"])
    f_toggle.pack(fill="x", padx=20, pady=(15, 0))

    lbl_preview_title = tk.Label(popup, text="Matching pattern:", font=("Segoe UI", 9, "bold"), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"])

    f_viz = tk.Frame(popup, bg=gui_theme.THEME["bg_field"], bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat")

    lbl_formula = tk.Label(f_viz, text="", font=("Consolas", 10, "bold"), bg=gui_theme.THEME["bg_field"], fg=gui_theme.THEME["accent_neon"], padx=10, pady=10, anchor="w")
    lbl_formula.pack(fill="x")

    def update_live_calculations(*args):
        if var_custom_regex.get():
            lbl_formula.config(text=ent_token.get().strip() or "[Enter a matching pattern]")
            return
        tok = ent_token.get().strip()
        if not tok:
            if not var_user_typed_folder.get(): 
                ent_fld.delete(0, tk.END)
            lbl_formula.config(text="[Enter scan keyword above]")
            return
            
        if not var_user_typed_folder.get():
            suggested_fld = tok.title() + ('s' if not tok.title().endswith('s') else '')
            ent_fld.delete(0, tk.END)
            ent_fld.insert(0, suggested_fld)
            
        lbl_formula.config(text=f"\\b{tok.lower()}(s)?\\b")

    # Map menu select inputs to trigger appropriate recalculation sequences
    cb_existing.bind("<<ComboboxSelected>>", lambda e: [var_user_typed_folder.set(True), lbl_hint.pack_forget(), ent_fld.delete(0, tk.END), ent_fld.insert(0, cb_existing.get()), update_live_calculations()])

    def toggle_custom_mode():
        if var_custom_regex.get():
            cb_existing.config(state="disabled")
            lbl_prefix.config(text="Custom matching pattern (regex):")
            ent_token.delete(0, tk.END)
            lbl_preview_title.pack(anchor="w", padx=20, pady=(15, 2), after=f_toggle)
            f_viz.pack(fill="x", padx=20, pady=4, after=lbl_preview_title)
            lbl_link.pack(side="left", padx=15)
            update_live_calculations()
        else:
            cb_existing.config(state="readonly")
            lbl_prefix.config(text="When file name contains the word:")
            lbl_preview_title.pack_forget()
            f_viz.pack_forget()
            lbl_link.pack_forget()
            ent_token.delete(0, tk.END)
            var_user_typed_folder.set(False)
            update_live_calculations()

    tk.Checkbutton(f_toggle, text="Advanced: use a custom matching pattern", variable=var_custom_regex, command=toggle_custom_mode, bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"], selectcolor=gui_theme.THEME["bg_field"], font=("Segoe UI", 9, "italic")).pack(side="left")
    
    lbl_link = tk.Label(f_toggle, text="[Learn RegExr.com ↗]", font=("Segoe UI", 8, "underline"), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["accent_neon"], cursor="hand2")
    lbl_link.bind("<Button-1>", lambda e: webbrowser.open("https://regexr.com"))

    ent_token.bind("<KeyRelease>", update_live_calculations)
    update_live_calculations()

    # Pass the populated elements to the terminal controller actions row
    build_builder_action_buttons(popup, ent_token, ent_fld, lbl_formula, var_custom_regex)

# Function 4: Parameter Commit Handlers and Action Control Stacks
def build_builder_action_buttons(popup, ent_token, ent_fld, lbl_formula, var_custom_regex):
    """Attaches validation controls and execution buttons to finalize active settings imports."""
    btn_panel = tk.Frame(popup, bg=gui_theme.THEME["bg_dark"])
    btn_panel.pack(fill="x", side="bottom", padx=20, pady=20)
    
    tk.Button(
        btn_panel, text="Cancel", font=("Segoe UI", 9, "bold"), 
        bg=gui_theme.THEME["bg_panel"], fg=gui_theme.THEME["fg_light"], 
        bd=0, padx=18, pady=6, command=popup.destroy
    ).pack(side="left")
    
    def save_new_rule_action():
        f = ent_fld.get().strip()
        p = ent_token.get().strip() if var_custom_regex.get() else lbl_formula.cget("text")
        
        # Shield parameters against empty variables or missing setup values
        if not f or not p or p.startswith("["): 
            messagebox.showwarning(
                "Missing rule details", "Enter a filename clue and a destination folder.",
                parent=popup,
            )
            return
            
        try: 
            re.compile(p)
        except re.error: 
            messagebox.showerror("Invalid matching pattern", "Check the custom pattern and try again.")
            return

        reviewed_rules = copy.deepcopy((sorter_engine.DRUM_KEYWORDS, sorter_engine.RULE_METADATA))
        try:
            placement_preview = sorter_engine.plan_rule_placement(p, f)
        except (ValueError, re.error):
            placement_preview = None
        match_description = (
            f"matching the custom pattern\n{p}" if var_custom_regex.get()
            else f"containing the word '{ent_token.get().strip()}'"
        )
        existing = sorter_engine.DRUM_KEYWORDS.get(p)
        if existing is not None:
            question = (f"Replace the existing rule for {match_description}?\n\n"
                        f"Current folder: '{existing}'\nNew folder: '{f}'")
        else:
            question = f"Add a rule that sends filenames {match_description}\ninto the folder '{f}'?"
        question += "\n\nCustom rules override audio-based classification."
        if placement_preview and placement_preview[1]:
            question += "\n\nIt will be ranked above a broader rule it would otherwise lose to."
        if not ask_confirm(popup, "Replace this rule?" if existing is not None else "Add this rule?",
                           question, "Replace rule" if existing is not None else "Add rule"):
            return
        if reviewed_rules != (sorter_engine.DRUM_KEYWORDS, sorter_engine.RULE_METADATA):
            messagebox.showwarning(
                "Rules updated",
                "Rules changed while you were confirming. Review the current rules and try again.",
                parent=popup,
            )
            return
        try:
            placement = sorter_engine.add_rule_with_smart_priority(p, f)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            _show_rule_update_error(popup, error)
            return
        refresh_matrix_data()
        note = f"Added rule for {f} at priority position {placement['position']} of {placement['total']}"
        if placement["above"]:
            note += " (placed above a broader rule it would otherwise lose to)"
        if _status_label_ref:
            _status_label_ref.config(text=note, fg=gui_theme.THEME["accent_neon"])
        popup.destroy()

    tk.Button(
        btn_panel, text="Save rule", font=("Segoe UI", 9, "bold"),
        bg=gui_theme.THEME["btn_primary"], fg=gui_theme.THEME["btn_primary_fg"],
        activebackground=gui_theme.THEME["btn_primary_hover"], activeforeground=gui_theme.THEME["btn_primary_fg"],
        bd=0, padx=18, pady=6, command=save_new_rule_action
    ).pack(side="right")


def _show_rule_update_error(anchor, error):
    stale_messages = {
        "Sorting rules changed outside this review. Refresh the rules and review the change again. No rule was saved.",
        "Rules or profile changed during review. Retry with current settings.",
    }
    if str(error) not in stale_messages:
        messagebox.showerror("Rule Update Failure", str(error), parent=anchor)
        return
    if not ask_confirm(
        anchor, "Rules changed",
        f"{error}\n\nReload saved rules now? Your change will not be retried. "
        "Review the refreshed rules and confirm again before saving.",
        "Reload rules",
    ):
        return
    try:
        sorter_engine.load_external_config()
        if sorter_engine.CONFIG_LOAD_ERROR:
            raise ValueError(sorter_engine.CONFIG_LOAD_ERROR)
    except (OSError, ValueError, json.JSONDecodeError) as reload_error:
        messagebox.showerror(
            "Could not reload rules",
            f"Rules could not be reloaded. No change was retried.\n\n{reload_error}",
            parent=anchor,
        )
        return
    try:
        refresh_matrix_data()
    except (OSError, ValueError, tk.TclError) as refresh_error:
        messagebox.showerror(
            "Could not refresh rules",
            f"Rules were reloaded, but the list could not be refreshed.\n\n{refresh_error}",
            parent=anchor,
        )
        return
    if _status_label_ref:
        _status_label_ref.config(
            text="Rules reloaded. Review them before confirming your change again.",
            fg=gui_theme.THEME["accent_gold"],
        )

# tab_matrix.py - Piece 4: Graphical Layout Assembly & Action Bindings
def build(parent, status_label_ref, exclusions_factory=None):
    """Initializes the rule canvas ledger tables and maps component references cleanly."""
    global _drum_tree, _synth_tree, _candidate_tree, _status_label_ref
    _status_label_ref = status_label_ref
    
    style = ttk.Style()
    style.configure(
        "Treeview",
        background=gui_theme.THEME["bg_field"],      
        foreground=gui_theme.THEME["fg_light"],      
        fieldbackground=gui_theme.THEME["bg_field"], 
        rowheight=24,
        font=("Segoe UI", 9)
    )
    style.configure(
        "Treeview.Heading",
        background=gui_theme.THEME["bg_panel"],
        foreground=gui_theme.THEME["fg_light"],
        font=("Segoe UI", 9, "bold")
    )
    
    style.map("Treeview", 
        background=[("selected", gui_theme.THEME["tag_enabled"]), ("active", gui_theme.THEME["bg_field"])], 
        foreground=[("selected", "white"), ("active", gui_theme.THEME["fg_light"])]
    )
    style.map("Treeview.Heading",
        background=[("active", gui_theme.THEME["hover_dark"]), ("pressed", gui_theme.THEME["bg_dark"])],
        foreground=[("active", gui_theme.THEME["tag_enabled"]), ("pressed", gui_theme.THEME["fg_light"])]
    )

    header = tk.Frame(parent, bg=gui_theme.THEME["bg_dark"])
    header.pack(fill="x", padx=15, pady=(14, 4))
    title_row = tk.Frame(header, bg=gui_theme.THEME["bg_dark"])
    title_row.pack(fill="x")
    tk.Label(
        title_row, text="Rules & folders", font=("Segoe UI", 12, "bold"),
        bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"]
    ).pack(side="left")
    tk.Button(
        title_row, text="Reset all rules…", command=lambda: reset_all_rules(parent),
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"], bd=0,
        font=("Segoe UI", 9, "bold"), padx=12, pady=3,
    ).pack(side="right")
    tk.Button(
        title_row, text="Restore rules…", command=lambda: restore_rules_backup(parent),
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"], bd=0,
        font=("Segoe UI", 9, "bold"), padx=12, pady=3,
    ).pack(side="right", padx=(0, 8))
    tk.Label(
        header,
        text="Changes affect future imports and organizing; no files move here. "
             "Click table headings to sort (<> / ^ / v).",
        font=("Segoe UI", 9), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"],
        wraplength=900, justify="left"
    ).pack(anchor="w", pady=(2, 0))

    master_workspace = tk.Frame(parent, bg=gui_theme.THEME["bg_dark"])
    master_workspace.pack(fill="both", expand=True, padx=15, pady=10)
    master_workspace.columnconfigure(0, weight=1)
    master_workspace.rowconfigure(0, weight=1)

    sections = ttk.Notebook(master_workspace)
    sections.grid(row=0, column=0, sticky="nsew")
    sections.bind("<<NotebookTabChanged>>", gui_theme.keep_notebook_focus_visible, add="+")
    loops_tab = tk.Frame(sections, bg=gui_theme.THEME["bg_dark"], padx=14, pady=12)
    oneshot_tab = tk.Frame(sections, bg=gui_theme.THEME["bg_dark"], padx=14, pady=12)
    preset_tab = tk.Frame(sections, bg=gui_theme.THEME["bg_dark"], padx=14, pady=12)
    sections.add(loops_tab, text="  Folder layout  ")
    sections.add(oneshot_tab, text="  Sample overrides  ")
    sections.add(preset_tab, text="  Other file rules  ")
    exclusions_panel = None
    if exclusions_factory is not None:
        exclusions_panel = exclusions_factory(sections)
        sections.add(exclusions_panel, text="  Folder exclusions  ")
    for tab in (oneshot_tab, preset_tab):
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=0)
        tab.rowconfigure(0, weight=1)

    sample_intro = tk.Label(
        oneshot_tab,
        text="Most sounds sort automatically. Use an override only to fix a wrong category "
             "or choose a different folder. Nothing moves on this page.",
        bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"],
        anchor="w", justify="left", font=("Segoe UI", 9),
    )
    sample_intro.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
    sample_intro.bind(
        "<Configure>", lambda event: sample_intro.configure(wraplength=max(1, event.width)),
    )
    view_controls = tk.Frame(oneshot_tab, bg=gui_theme.THEME["bg_dark"])
    view_controls.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
    sample_view = tk.StringVar(oneshot_tab, value="Suggestions")
    parent._sample_override_view = sample_view
    oneshot_tab.rowconfigure(0, weight=0)
    oneshot_tab.rowconfigure(2, weight=1)
    lists_frame = tk.Frame(oneshot_tab, bg=gui_theme.THEME["bg_dark"])
    lists_frame.grid(row=2, column=0, sticky="nsew")
    lists_frame.columnconfigure(0, weight=1)
    lists_frame.rowconfigure(0, weight=1)

    # LOOPS TAB
    global _loop_path_label
    tk.Label(loops_tab, text="Loop folders", font=("Segoe UI", 11, "bold"),
             bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"]).pack(anchor="w")
    tk.Label(loops_tab, text="Keep loops in flat folders by role / use. BPM and key do not need extra folders.",
             font=("Segoe UI", 9), bg=gui_theme.THEME["bg_dark"],
             fg=gui_theme.THEME["fg_muted"], wraplength=700, justify="left").pack(anchor="w", pady=(2, 12))
    loop_card = tk.Frame(loops_tab, bg=gui_theme.THEME["bg_field"], bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat", padx=14, pady=12)
    loop_card.pack(fill="x")
    tk.Label(loop_card, text="Loops are filed into", font=("Segoe UI", 9), bg=gui_theme.THEME["bg_field"],
             fg=gui_theme.THEME["fg_muted"]).pack(anchor="w")
    _loop_path_label = tk.Label(loop_card, text=_loop_path_text(), font=("Consolas", 10),
                                bg=gui_theme.THEME["bg_field"], fg=gui_theme.THEME["fg_light"])
    _loop_path_label.pack(anchor="w", pady=(2, 10))

    def edit_loop_layout_from_strip():
        win = open_loop_layout(parent, gui_theme.USER_LIBRARY_PATH)
        win.bind("<Destroy>", lambda e: _loop_path_label.config(text=_loop_path_text())
                 if e.widget is win and _loop_path_label is not None else None, add="+")

    loop_actions = tk.Frame(loop_card, bg=gui_theme.THEME["bg_field"])
    loop_actions.pack(anchor="w")
    tk.Button(loop_actions, text="Edit layout…", command=edit_loop_layout_from_strip,
              bg=gui_theme.THEME["btn_primary"], fg=gui_theme.THEME["btn_primary_fg"],
              activebackground=gui_theme.THEME["btn_primary_hover"],
              activeforeground=gui_theme.THEME["btn_primary_fg"], bd=0, font=("Segoe UI", 9, "bold"), padx=14, pady=4).pack(side="left")

    # ONE-SHOTS TAB, SECTION 1: LEARNING SUGGESTIONS
    candidate_section = tk.Frame(lists_frame, bg=gui_theme.THEME["bg_dark"])
    candidate_section.grid(row=0, column=0, sticky="nsew")
    suggestion_header = tk.Frame(candidate_section, bg=gui_theme.THEME["bg_dark"])
    suggestion_header.pack(fill="x", pady=(0, 2))
    tk.Label(
        suggestion_header, text="Optional sample suggestions",
        font=("Segoe UI", 10, "bold"), bg=gui_theme.THEME["bg_dark"],
        fg=gui_theme.THEME["fg_light"]
    ).pack(side="left", anchor="w")
    def refresh_when_ready():
        import sound_match_dialog
        sound_match_dialog.after_fingerprinting(
            parent, "Refresh suggestions",
            sound_match_dialog.waiting_reason(
                "Refresh suggestions", "check each suggestion against how your sounds actually sound",
            ),
            auto_suggest_from_library,
        )

    refresh_suggestions_button = tk.Button(
        suggestion_header, text="Refresh suggestions",
        command=refresh_when_ready,
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"], bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat",
        font=("Segoe UI", 9, "bold"),
    )
    refresh_suggestions_button.pack(side="right")
    tk.Button(
        suggestion_header, text="Hidden suggestions…",
        command=lambda: open_suggestion_quarantine(parent),
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"], bd=0,
    ).pack(side="right", padx=6)
    clear_suggestions_button = tk.Button(
        suggestion_header, text="Clear suggestions…",
        command=lambda: clear_suggestions(),
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"], disabledforeground=gui_theme.THEME["fg_muted"],
        bd=0,
    )
    clear_suggestions_button.pack(side="right", padx=(0, 6))
    tk.Label(
        candidate_section,
        text="Choose Refresh suggestions to look for exceptions, then select one to review. "
             "Suggestions never move files or change rules until you approve them.",
        font=("Segoe UI", 8), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"],
        wraplength=600, justify="left"
    ).pack(anchor="w", pady=(0, 4))
    sound_row = tk.Frame(candidate_section, bg=gui_theme.THEME["bg_dark"])
    sound_row.pack(fill="x", pady=(0, 4))
    sound_status = tk.Label(
        sound_row, text="Sound check: checking which one-shots are fingerprinted…",
        font=("Segoe UI", 8), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"],
        justify="left", anchor="w",
    )
    sound_link = tk.Button(
        sound_row, text="Fingerprint now", command=lambda: open_sound_matching(),
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"], bd=0, padx=8, font=("Segoe UI", 8, "bold"),
    )
    sound_status.pack(side="left", fill="x", expand=True)
    sound_status.bind(
        "<Configure>", lambda event: sound_status.configure(wraplength=max(1, event.width)))
    listening_state = {"after": None, "watched": None}

    def show_fingerprint_status(status):
        """status is sound_match.fingerprint_status(): (state, listened, total), or None if unknown."""
        import sound_match_dialog

        job = sound_match_dialog.active_job()
        action = None
        if job is not None and job.alive() and job.has_work():
            text = (f"Sound check: {job.progress_text().lower()} in the background. Suggestions are "
                    "re-checked by sound when it finishes.")
        elif status is None:
            text = "Sound check: fingerprints could not be counted right now."
        else:
            state, listened, total = status
            text = {
                "unavailable": "Sound check: not available in this copy of the app. Suggestions use "
                               "names and Live tags only.",
                "none": "Sound check off: no one-shots are fingerprinted yet, so suggestions use names "
                        "and Live tags only. Fingerprints are made automatically after each Library "
                        "scan; they let the app also check that each suggestion's sounds sound like "
                        "its folder.",
                "partial": f"Sound check: {listened:,} of {total:,} one-shots fingerprinted. Suggestions "
                           "are checked against those; the rest are judged by name until a later "
                           "Library scan fingerprints them.",
                "complete": f"Sound check on: all {total:,} one-shots are fingerprinted. The Sounds "
                            "column shows whether each suggestion's sounds match its folder.",
            }[state]
            if state in {"none", "partial"}:
                action = sound_match_dialog.automatic_state()
                if action not in {"paused", "no-model", "failed", "idle"}:
                    action = None
        link_state["action"] = action
        sound_status.configure(text=text)
        if action is None:
            sound_link.pack_forget()
        else:
            sound_link.configure(text=sound_match_dialog.FINGERPRINT_ACTIONS[action])
            if not sound_link.winfo_manager():
                sound_link.pack(side="right", padx=(8, 0), before=sound_status)

    def watch_listening(_event=None):
        """Follow fingerprinting without starting a suggestion scan."""
        import sound_match_dialog

        if listening_state["after"] is not None:
            parent.after_cancel(listening_state["after"])
            listening_state["after"] = None
        try:
            if not parent.winfo_exists():
                return
        except tk.TclError:
            return
        job = sound_match_dialog.active_job()
        listening = job is not None and job.alive() and job.has_work()
        if listening:
            listening_state["watched"] = job
            show_fingerprint_status(None)
        elif listening_state["watched"] is not None:
            listening_state["watched"] = None
            show_fingerprint_status(sound_match.fingerprint_status(gui_theme.USER_LIBRARY_PATH))
        if job is not None and job.alive():
            listening_state["after"] = parent.after(1000, watch_listening)

    link_state = {"action": None}

    def open_sound_matching():
        """Run the one fingerprinting step the status line offers (resume, download, or start now)."""
        import sound_match_dialog

        action = link_state["action"]
        if action is None:
            return
        sound_match_dialog.fingerprint_action(parent, action)
        if sound_match_dialog.automatic_state() in {"running", "downloading"}:
            sound_status.configure(text="Sound check: fingerprinting has started in the background; "
                                        "the Library tab shows progress.")
            sound_link.pack_forget()
        watch_listening()

    def on_listening_changed(_event=None):
        watch_listening()
    parent.winfo_toplevel().bind(
        "<<ListeningChanged>>", on_listening_changed, add="+")
    suggestion_details = tk.Label(
        candidate_section,
        text=f"A word is suggested when at least {sorter_engine.MIN_RULE_EVIDENCE} unsorted sounds share it, "
             "it is a known sound word or matches your Live tags, and at least 95% of those names agree. "
             "Folders this app filed sounds into don't count, and words that start most names in a pack "
             "are treated as pack names. "
             "Refresh checks one-shots and loops again and may mark suggestions stale if they lose "
             "support; it never adds rules or moves files. It runs only when you choose Refresh suggestions, "
             "not when Rules opens or after Import or Organize. "
             "New rules start at the lowest priority unless a more specific rule needs to go first. "
             "Once sounds are fingerprinted, a suggestion turns gold when most of its sounds match a "
             "different folder. Review those individually before using all suggestions. "
             "One-shot and loop choices are saved in separate batches; if a later batch fails, "
             "earlier saved choices stay saved. Loop clues already in use stay listed here.",
        font=("Segoe UI", 8), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"],
        wraplength=600, justify="left",
    )
    details_row = tk.Frame(candidate_section, bg=gui_theme.THEME["bg_dark"])
    details_row.pack(fill="x", pady=(0, 4))
    details_button = tk.Button(
        details_row, text="How suggestions work ▾",
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"], bd=0,
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"],
    )
    def toggle_suggestion_details():
        if suggestion_details.winfo_manager():
            suggestion_details.pack_forget()
            details_button.configure(text="How suggestions work ▾")
        else:
            suggestion_details.pack(anchor="w", pady=(0, 4), after=details_row)
            details_button.configure(text="Hide suggestion details ▴")
    details_button.configure(command=toggle_suggestion_details)
    details_button.pack(side="left")
    more_columns = tk.BooleanVar(candidate_section, value=False)
    compact_columns = ("Type", "Token", "Target", "Support", "State", "Sounds")
    full_columns = ("Type", "Token", "Target", "Support", "State", "Would sort", "Sounds",
                    "Priority", "Generated Pattern", "Source")
    tk.Checkbutton(
        details_row, text="More columns", variable=more_columns,
        command=lambda: _candidate_tree.configure(
            displaycolumns=full_columns if more_columns.get() else compact_columns,
        ),
        bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"],
        selectcolor=gui_theme.THEME["bg_field"],
        activebackground=gui_theme.THEME["bg_dark"], activeforeground=gui_theme.THEME["fg_light"],
    ).pack(side="right")
    empty_suggestions = tk.Label(
        candidate_section, text="No suggestions to review. Choose Refresh suggestions to look for exceptions.",
        bg=gui_theme.THEME["bg_field"], fg=gui_theme.THEME["fg_muted"],
        anchor="w", justify="left", padx=10, pady=10,
    )
    empty_suggestions.bind(
        "<Configure>",
        lambda event: empty_suggestions.configure(wraplength=max(1, event.width - 20)),
    )
    candidate_wrapper = ttk.Frame(candidate_section)
    candidate_wrapper.pack(fill="both", expand=True)
    candidate_scroll = ttk.Scrollbar(candidate_wrapper)
    candidate_scroll.pack(side="right", fill="y")
    candidate_horizontal = ttk.Scrollbar(candidate_wrapper, orient="horizontal")
    candidate_horizontal.pack(side="bottom", fill="x")
    _candidate_tree = ttk.Treeview(
        candidate_wrapper,
        columns=("Token", "Target", "Priority", "Support", "Sounds", "Generated Pattern", "Source",
                 "Type", "State", "Would sort"),
        displaycolumns=compact_columns,
        show="headings", style="Treeview", height=5,
        yscrollcommand=candidate_scroll.set, xscrollcommand=candidate_horizontal.set
    )
    _candidate_tree.pack(fill="both", expand=True)
    candidate_scroll.config(command=_candidate_tree.yview)
    candidate_horizontal.config(command=_candidate_tree.xview)
    for column, heading, width in (
        ("Token", "Name clue", 95), ("Target", "Suggested folder", 135),
        ("Priority", "Priority", 80),
        ("Support", "Names agree", 100), ("Sounds", "Sound check", 130),
        ("Generated Pattern", "Matching pattern", 150),
        ("Source", "How found", 100), ("Type", "Sample type", 85), ("State", "Status", 75),
        ("Would sort", "Would sort", 85)
    ):
        _candidate_tree.heading(column, text=heading)
        _candidate_tree.column(column, width=width, minwidth=60, anchor="w")
    _candidate_tree._apply_table_sort = gui_theme.make_table_sortable(
        _candidate_tree, keys={"Sounds": sound_check_sort_key,
                               "Support": lambda value: int(str(value).split("/")[0]),
                               "Would sort": lambda value: -1 if value == "-" else int(value)})

    # SECTION 2: DRUM MATRIX GRID
    drum_section = tk.Frame(lists_frame, bg=gui_theme.THEME["bg_dark"])
    drum_section.grid(row=0, column=0, sticky="nsew")
    
    tk.Label(drum_section, text="Saved one-shot overrides", font=("Segoe UI", 10, "bold"), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"]).pack(anchor="w", pady=(0, 2))
    drum_explanation = tk.Label(
        drum_section,
        text="These filename rules override audio classification when enabled. "
             "Saved (inactive) rules do not affect sorting. Choose Edit rules to add, enable, "
             "disable or change an override. Loop clues in use appear in Suggestions.",
        font=("Segoe UI", 8), bg=gui_theme.THEME["bg_dark"],
        fg=gui_theme.THEME["fg_muted"], justify="left", anchor="w",
    )
    drum_explanation.pack(fill="x", pady=(0, 4))
    drum_explanation.bind(
        "<Configure>", lambda event: drum_explanation.configure(wraplength=max(1, event.width))
    )
    
    drum_wrapper = ttk.Frame(drum_section)
    drum_wrapper.pack(fill="both", expand=True)
    drum_scroll = ttk.Scrollbar(drum_wrapper)
    drum_scroll.pack(side="right", fill="y")
    drum_horizontal = ttk.Scrollbar(drum_wrapper, orient="horizontal")
    drum_horizontal.pack(side="bottom", fill="x")
    
    _drum_tree = ttk.Treeview(
        drum_wrapper,
        columns=('Regex Pattern', 'Target Destination Folder', 'Priority', 'State', 'Name clue'),
        displaycolumns=('Name clue', 'Target Destination Folder', 'Priority', 'State'),
        show='headings', style="Treeview", height=5,
        yscrollcommand=drum_scroll.set, xscrollcommand=drum_horizontal.set,
    )
    _drum_tree.pack(fill="both", expand=True)
    drum_scroll.config(command=_drum_tree.yview)
    drum_horizontal.config(command=_drum_tree.xview)
    _drum_tree.heading('Regex Pattern', text='What the filename contains')
    _drum_tree.heading('Name clue', text='Name clue')
    _drum_tree.heading('Target Destination Folder', text='Put it in this folder')
    _drum_tree.heading('Priority', text='Priority')
    _drum_tree.heading('State', text='State')
    _drum_tree.column('Name clue', width=320, anchor='w')
    _drum_tree.column('Target Destination Folder', width=200, anchor='w')
    _drum_tree.column('Priority', width=70, anchor='center')
    _drum_tree.column('State', width=100, anchor='center')
    _drum_tree._apply_table_sort = gui_theme.make_table_sortable(_drum_tree)

    # SECTION 3: SYNTH & PRESET EXTENSIONS MATRIX GRID
    synth_section = tk.Frame(preset_tab, bg=gui_theme.THEME["bg_dark"])
    synth_section.grid(row=0, column=0, sticky="nsew")
    
    tk.Label(synth_section, text="Where should presets, racks and other special files go?", font=("Segoe UI", 10, "bold"), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_light"]).pack(anchor="w", pady=(0, 2))
    tk.Label(synth_section, text="These rules organize presets, Ableton devices, and MIDI files by their file type.", font=("Segoe UI", 8), bg=gui_theme.THEME["bg_dark"], fg=gui_theme.THEME["fg_muted"], wraplength=760, justify="left").pack(anchor="w", pady=(0, 4))
    
    synth_wrapper = ttk.Frame(synth_section)
    synth_wrapper.pack(fill="both", expand=True)
    synth_scroll = ttk.Scrollbar(synth_wrapper)
    synth_scroll.pack(side="right", fill="y")
    
    _synth_tree = ttk.Treeview(synth_wrapper, columns=('Extension Pattern', 'Target Destination Folder'), show='headings', style="Treeview", height=5, yscrollcommand=synth_scroll.set)
    _synth_tree.pack(fill="both", expand=True)
    synth_scroll.config(command=_synth_tree.yview)
    _synth_tree.heading('Extension Pattern', text='File type')
    _synth_tree.heading('Target Destination Folder', text='Put it in this folder')
    _synth_tree.column('Extension Pattern', width=320, anchor='w')
    _synth_tree.column('Target Destination Folder', width=200, anchor='w')
    _synth_tree._apply_table_sort = gui_theme.make_table_sortable(_synth_tree)

    def _clear_other_selection(active, other):
        if active.selection() and other.selection():
            other.selection_remove(*other.selection())
    _drum_tree.bind("<<TreeviewSelect>>", lambda _e: _clear_other_selection(_drum_tree, _synth_tree), add="+")
    _synth_tree.bind("<<TreeviewSelect>>", lambda _e: _clear_other_selection(_synth_tree, _drum_tree), add="+")

    # SECTION 3: CONTROL COLUMN PANEL
    action_container = tk.Frame(
        oneshot_tab, bg=gui_theme.THEME["bg_field"],
        bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat", padx=12, pady=12
    )
    action_container.grid(row=2, column=1, sticky="nsew", padx=(15, 0))
    action_container.config(width=230)
    action_container.grid_propagate(False)
    action_container.columnconfigure(0, weight=1)
    action_panel = tk.Frame(action_container, bg=gui_theme.THEME["bg_field"])
    action_panel.grid(row=0, column=0, sticky="new")
    rule_action_panel = tk.Frame(action_container, bg=gui_theme.THEME["bg_field"])
    rule_action_panel.grid(row=0, column=0, sticky="new")

    def change_sample_view(*_args):
        suggestions = sample_view.get() == "Suggestions"
        for widget, visible in (
            (candidate_section, suggestions), (action_panel, suggestions),
            (drum_section, not suggestions), (rule_action_panel, not suggestions),
        ):
            if visible:
                widget.grid()
            else:
                widget.grid_remove()

    for text in ("Suggestions", "Saved overrides"):
        tk.Radiobutton(
            view_controls, text=text, value=text, variable=sample_view, indicatoron=False,
            bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
            selectcolor=gui_theme.THEME["tag_enabled"],
            activebackground=gui_theme.THEME["btn_secondary_hover"],
            activeforeground=gui_theme.THEME["fg_light"],
            disabledforeground=gui_theme.THEME["fg_muted"], bd=1, padx=12, pady=4,
        ).pack(side="left", padx=(0, 5))
    sample_view.trace_add("write", change_sample_view)
    change_sample_view()
    preset_panel = tk.Frame(
        preset_tab, bg=gui_theme.THEME["bg_field"],
        bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat", padx=12, pady=12
    )
    preset_panel.grid(row=0, column=1, sticky="nsew", padx=(15, 0))
    preset_panel.config(width=230)
    preset_panel.grid_propagate(False)
    
    def dialog_anchor():
        popup_ref = advanced_window["popup"]
        if popup_ref is not None and popup_ref.winfo_exists():
            return popup_ref
        return action_panel.winfo_toplevel()

    def handle_rule_deletion():
        drum_sel = _drum_tree.selection()
        synth_sel = _synth_tree.selection() if _synth_tree else None
        
        if drum_sel:
            vals = _drum_tree.item(drum_sel[0], 'values')
            if vals and len(vals) > 0:
                pattern = vals[0]
                if pattern in sorter_engine.DRUM_KEYWORDS:
                    if not ask_confirm(
                        dialog_anchor(), "Delete rule?",
                        f"Permanently delete the rule '{pattern}'?\n\n"
                        "To keep it but stop using it, choose Disable instead.",
                        "Delete"
                    ):
                        return
                    _sync_config_state(f"Deleted sound rule for: {pattern}",
                                       lambda data: data["DRUM_KEYWORDS"].pop(pattern))
        elif synth_sel:
            vals = _synth_tree.item(synth_sel[0], 'values')
            if vals and len(vals) > 0:
                pattern = vals[0]
                if pattern in sorter_engine.SYNTH_EXTS or pattern in sorter_engine.NATIVE_EXTS:
                    if not ask_confirm(
                        dialog_anchor(), "Delete rule?",
                        f"Permanently delete the rule '{pattern}'?", "Delete"
                    ):
                        return
                if pattern in sorter_engine.SYNTH_EXTS:
                    _sync_config_state(f"Deleted preset rule for: {pattern}",
                                       lambda data: data["SYNTH_EXTS"].pop(pattern))
                elif pattern in sorter_engine.NATIVE_EXTS:
                    _sync_config_state(f"Deleted Live rack rule for: {pattern}",
                                       lambda data: data["NATIVE_EXTS"].pop(pattern))
        else:
            messagebox.showwarning("Selection Required", "Please select a rule row from either table category to delete.")

    def set_selected_rule_enabled(enabled):
        selection = _drum_tree.selection()
        if not selection:
            messagebox.showwarning("Selection Required", "Select a sound rule first.")
            return
        pattern = _drum_tree.item(selection[0], "values")[0]
        try:
            sorter_engine.set_rule_metadata(pattern, enabled=enabled)
            refresh_matrix_data()
        except (OSError, ValueError, json.JSONDecodeError) as error:
            _show_rule_update_error(dialog_anchor(), error)

    def move_selected_rule(direction):
        selection = _drum_tree.selection()
        if not selection:
            messagebox.showwarning("Selection Required", "Select a sound rule first.")
            return
        pattern = _drum_tree.item(selection[0], "values")[0]
        try:
            moved = sorter_engine.move_rule(pattern, direction)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            _show_rule_update_error(dialog_anchor(), error)
            return
        refresh_matrix_data()
        for item in _drum_tree.get_children():
            if _drum_tree.item(item, "values")[0] == pattern:
                _drum_tree.selection_set(item)
                _drum_tree.see(item)
                break
        if _status_label_ref and moved:
            _status_label_ref.config(
                text=f"Moved rule {'up' if direction < 0 else 'down'}: {pattern}",
                fg=gui_theme.THEME["accent_neon"]
            )

    def show_rule_conflicts():
        competitions = sorter_engine.find_rule_competitions()
        anchor = dialog_anchor()
        if not competitions:
            show_notice(
                anchor, "Competing rules",
                "Good news: no filename matches two enabled rules that send it to "
                "different folders.", heading="No competing rules"
            )
            return
        cards = [
            (
                f"Names like \"{example}\" go to {winner_folder}",
                f"Rule '{winner}' wins.\n"
                f"Rule '{loser}' would send them to {loser_folder}, but never gets the chance.",
            )
            for winner, loser, winner_folder, loser_folder, example in competitions
        ]
        show_notice(
            anchor, "Competing rules",
            "Some filenames fit two rules at once. The rule higher in the list "
            "wins. If a result below is wrong, select the rule you want to win "
            "and choose \"Raise priority\".",
            heading=f"{len(competitions)} competing rule{'s' if len(competitions) != 1 else ''} found",
            cards=cards
        )

    advanced_window = {"popup": None}

    def open_advanced_options(parent_widget):
        existing = advanced_window["popup"]
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_set()
            return
        theme = gui_theme.THEME
        popup = tk.Toplevel(parent_widget)
        advanced_window["popup"] = popup
        _advanced_popup["window"] = popup
        popup.title("Edit rules")
        popup.configure(bg=theme["bg_dark"])
        gui_theme.configure_window_owner(popup, parent_widget)
        master = parent_widget.winfo_toplevel()
        master.bind(
            "<<NotebookTabChanged>>", lambda _e: popup.winfo_exists() and popup.destroy(), add="+"
        )
        popup.bind("<Destroy>", lambda e: _advanced_popup.update(window=None) if e.widget is popup else None)
        popup.geometry("380x640")
        _center_over(popup, master)
        footer = tk.Frame(popup, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=18, pady=(5, 10))
        tk.Button(
            footer, text="Close", command=popup.destroy,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            bd=0, highlightthickness=1, highlightbackground=theme["border"], highlightcolor=theme["border"], relief="flat", font=("Segoe UI", 9, "bold"), height=1,
        ).pack(fill="x", ipady=4)
        body = tk.Frame(popup, bg=theme["bg_dark"])
        body.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(body, orient="vertical")
        scroll.pack(side="right", fill="y")
        canvas = tk.Canvas(body, bg=theme["bg_dark"], highlightthickness=0, yscrollcommand=scroll.set)
        canvas.pack(fill="both", expand=True)
        scroll.configure(command=canvas.yview)
        content = tk.Frame(canvas, bg=theme["bg_dark"])
        content_window = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        tk.Label(
            content, text="Edit rules", font=("Segoe UI", 12, "bold"),
            bg=theme["bg_dark"], fg=theme["accent_neon"], anchor="w"
        ).pack(fill="x", padx=18, pady=(16, 2))
        explanation = tk.Label(
            content, text="Select a rule in the Rules list, then choose an action. "
            "You will always be asked to confirm before anything changes.",
            font=("Segoe UI", 9), bg=theme["bg_dark"], fg=theme["fg_muted"],
            wraplength=340, justify="left", anchor="w"
        )
        explanation.pack(fill="x", padx=18, pady=(0, 8))
        learning_enabled = tk.BooleanVar(popup, value=sorter_engine.SMART_LEARNING_ENABLED)

        def save_learning_preference():
            try:
                sorter_engine.set_smart_learning_enabled(learning_enabled.get())
            except (OSError, ValueError) as error:
                learning_enabled.set(sorter_engine.SMART_LEARNING_ENABLED)
                messagebox.showerror("Could not save setting", str(error), parent=popup)

        tk.Checkbutton(
            content, text="Collect repeated naming evidence", variable=learning_enabled,
            command=save_learning_preference, bg=theme["bg_dark"], fg=theme["fg_light"],
            selectcolor=theme["bg_field"], activebackground=theme["bg_dark"],
            activeforeground=theme["fg_light"], disabledforeground=theme["fg_muted"],
            bd=0, anchor="w", justify="left", wraplength=280, font=("Segoe UI", 9),
        ).pack(fill="x", padx=18)
        tk.Label(
            content, text="During Import and Organize, collect repeated naming clues for later "
            "one-shot suggestions. Turning this off leaves existing suggestions and rules unchanged; "
            "sound matching and suggestion scans still work. Suggestions always need review.",
            font=("Segoe UI", 9), bg=theme["bg_dark"], fg=theme["fg_muted"],
            wraplength=320, justify="left", anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 10))
        selected_var = tk.StringVar()
        selection_label = tk.Label(
            content, textvariable=selected_var, font=("Segoe UI", 9, "bold"),
            bg=theme["bg_field"], fg=theme["fg_light"], wraplength=340,
            justify="left", anchor="w", padx=8, pady=6
        )
        selection_label.pack(fill="x", padx=18, pady=(0, 10))

        def current_rule():
            drum = _drum_tree.selection()
            if drum:
                values = _drum_tree.item(drum[0], "values")
                return "drum", values[0], values[1]
            other = _synth_tree.selection() if _synth_tree else ()
            if other:
                values = _synth_tree.item(other[0], "values")
                return "file", values[0], values[1]
            return None, None, None

        def update_selected_label(_event=None):
            if not popup.winfo_exists():
                return
            kind, pattern, folder = current_rule()
            selected_var.set(
                f"Selected rule: {pattern}  →  {folder}" if kind
                else "No rule selected. Pick one in the Rules list first."
            )

        def reselect(kind, pattern):
            tree = _drum_tree if kind == "drum" else _synth_tree
            for item in tree.get_children():
                if tree.item(item, "values")[0] == pattern:
                    tree.selection_set(item)
                    tree.see(item)
                    break

        def confirmed_action(requires_sound_rule, question, action):
            kind, pattern, folder = current_rule()
            if not kind:
                messagebox.showwarning("Select a rule", "Select a rule in the Rules list first.", parent=popup)
                return
            if requires_sound_rule and kind != "drum":
                show_notice(
                    popup, "Not needed for file types",
                    "Priority and enable/disable apply to sound rules. Each file type "
                    "(like .fxp) has only one rule, so nothing competes. To stop using "
                    "one, use Remove selected rule; to redirect it, use Change folder."
                )
                return
            if not ask_confirm(popup, "Please confirm", question.format(pattern=pattern, folder=folder)):
                return
            action()
            if kind == "drum" or pattern in sorter_engine.DRUM_KEYWORDS:
                reselect(kind, pattern)
            update_selected_label()

        def remove_action():
            kind, pattern, folder = current_rule()
            if not kind:
                messagebox.showwarning("Select a rule", "Select a rule in the Rules list first.", parent=popup)
                return
            handle_rule_deletion()
            update_selected_label()

        def add_action():
            launch_interactive_rule_builder(parent_widget)

        def add_file_type_action():
            values = ask_fields(
                popup, "Add a file type",
                "Send every file with a given extension (for example .vital or .nmsv) into one folder.",
                ["File extension (e.g. .vital)", "Put it in this folder"]
            )
            if values is None:
                return
            extension, folder = values
            extension = "." + extension.lstrip(".").lower() if extension.strip(". ") else ""
            if not extension or not folder:
                messagebox.showwarning("Missing info", "Enter both an extension and a folder.", parent=popup)
                return
            if extension in sorter_engine.SYNTH_EXTS or extension in sorter_engine.NATIVE_EXTS:
                messagebox.showwarning("Already exists", f"A rule for {extension} already exists. Use 'Change folder' instead.", parent=popup)
                return
            if not ask_confirm(popup, "Add this file type?", f"Send every {extension} file into the folder '{folder}'?", "Add"):
                return
            if not _sync_config_state(f"Added file type rule: {extension} → {folder}",
                                      lambda data: data.setdefault("SYNTH_EXTS", {}).update({extension: folder})):
                return
            reselect("file", extension)
            update_selected_label()

        def change_folder_action():
            kind, pattern, folder = current_rule()
            if not kind:
                messagebox.showwarning("Select a rule", "Select a rule in the Rules list first.", parent=popup)
                return
            values = ask_fields(
                popup, "Change folder", f"Choose a new folder for '{pattern}'.\nCurrently: {folder}",
                ["New folder"]
            )
            if values is None or not values[0]:
                return
            new_folder = values[0]
            if not ask_confirm(popup, "Please confirm", f"Send '{pattern}' to '{new_folder}' instead of '{folder}'?", "Change"):
                return
            key = ("DRUM_KEYWORDS" if kind == "drum" else
                   "NATIVE_EXTS" if pattern in sorter_engine.NATIVE_EXTS else "SYNTH_EXTS")
            if not _sync_config_state(f"Changed folder for {pattern} → {new_folder}",
                                      lambda data: data[key].update({pattern: new_folder})):
                return
            reselect(kind, pattern)
            update_selected_label()

        def restore_defaults_action():
            missing = sorter_engine.missing_default_rules()
            if not missing:
                show_notice(popup, "Restore default rules", "All the built-in rules are already present.", heading="Nothing to restore")
                return
            cards = [
                (plain_rule_name(pattern) if key == "DRUM_KEYWORDS" else pattern, f"→ {folder}")
                for key, rules in missing.items() for pattern, folder in rules.items()
            ]
            if not ask_confirm_cards(
                popup, "Restore default rules?",
                "These built-in rules are missing. They will be added back. Your other rules are left alone.",
                "Restore", cards
            ):
                return
            def restore_missing(data):
                for key, rules in missing.items():
                    data.setdefault(key, {}).update(rules)
            if not _sync_config_state(
                f"Restored {sum(len(r) for r in missing.values())} default rules", restore_missing
            ):
                return
            update_selected_label()

        def advanced_button(text, command, primary=False, danger=False):
            tk.Button(
                content, text=text, command=command,
                bg=theme["btn_primary"] if primary else theme["btn_secondary"],
                fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
                activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
                activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
                bd=0, highlightthickness=0 if primary else 1, highlightbackground=theme["border"], highlightcolor=theme["border"], relief="flat", font=("Segoe UI", 9, "bold")
            ).pack(fill="x", padx=18, pady=(0, 5), ipady=4)

        advanced_button("Add a custom rule", add_action, primary=True)
        advanced_button("Add a file type (.fxp, .vital…)", add_file_type_action)
        advanced_button("Change folder of selected rule", change_folder_action)
        advanced_button("Remove selected rule", remove_action)
        advanced_button(
            "Enable selected rule",
            lambda: confirmed_action(
                True, "Enable the rule '{pattern}'?\n\nFiles matching it will be sorted into '{folder}'.",
                lambda: set_selected_rule_enabled(True)
            )
        )
        advanced_button(
            "Disable selected rule",
            lambda: confirmed_action(
                True, "Disable the rule '{pattern}'?\n\nIt is kept, but no files will be sorted by it until you enable it again.",
                lambda: set_selected_rule_enabled(False)
            )
        )
        advanced_button(
            "Raise priority (checked earlier)",
            lambda: confirmed_action(
                True, "Move the rule '{pattern}' up one step?\n\nThis changes which rule wins when a file matches several.",
                lambda: move_selected_rule(-1)
            )
        )
        advanced_button(
            "Lower priority (checked later)",
            lambda: confirmed_action(
                True, "Move the rule '{pattern}' down one step?\n\nThis changes which rule wins when a file matches several.",
                lambda: move_selected_rule(1)
            )
        )
        advanced_button("Find competing rules", show_rule_conflicts)
        advanced_button("Add missing default rules", restore_defaults_action)
        def resize_content(event):
            canvas.itemconfigure(content_window, width=event.width)
            wrap = max(1, event.width - 54)
            explanation.configure(wraplength=wrap)
            selection_label.configure(wraplength=wrap)
            for widget in content.winfo_children():
                if isinstance(widget, tk.Button):
                    widget.configure(wraplength=wrap)

        canvas.bind("<Configure>", resize_content)

        def scroll_content(event, units=None):
            if units is None and event.delta:
                if gui_theme.CURRENT_OS == "Darwin":
                    units = -max(-3, min(3, event.delta))
                else:
                    units = -3 * (1 if event.delta > 0 else -1) * max(1, abs(event.delta) // 120)
            if units is not None:
                canvas.yview_scroll(units, "units")
                return "break"

        def reveal_focused(event):
            top = event.widget.winfo_y()
            bottom = top + event.widget.winfo_height()
            visible_top = canvas.canvasy(0)
            visible_bottom = visible_top + canvas.winfo_height()
            height = content.winfo_height()
            if height and top < visible_top:
                canvas.yview_moveto(top / height)
            elif height and bottom > visible_bottom:
                canvas.yview_moveto((bottom - canvas.winfo_height()) / height)

        for widget in (canvas, scroll, content, *content.winfo_children()):
            widget.bind("<MouseWheel>", scroll_content, add="+")
            if canvas.tk.call("tk", "windowingsystem") == "x11":
                widget.bind("<Button-4>", lambda event: scroll_content(event, -3), add="+")
                widget.bind("<Button-5>", lambda event: scroll_content(event, 3), add="+")
            if isinstance(widget, tk.Button):
                widget.bind("<FocusIn>", reveal_focused, add="+")

        for tree in (_drum_tree, _synth_tree):
            if tree is not None:
                tree.bind("<<TreeviewSelect>>", update_selected_label, add="+")
        update_selected_label()

    review_state = {"busy": False, "scanning": False}
    review_controls = []
    select_candidates = gui_theme.bind_page_select_all(
        _candidate_tree, lambda: not review_state["busy"] and not review_state["scanning"]
    )

    def update_review_controls(_event=None):
        select_all_button.configure(
            state="normal" if _candidate_tree.get_children()
            and not review_state["busy"] and not review_state["scanning"] else "disabled",
        )
        records = [_candidate_tree._records[row] for row in _candidate_tree.selection()]
        has_suggestions = bool(_candidate_tree.get_children())
        review_heading.configure(text="Review a suggestion" if has_suggestions else "Nothing to review")
        review_instructions.configure(
            text="Select a suggestion, then decide whether to use it. Ctrl- or Shift-click to choose "
                 "several at once." if has_suggestions else
                 "Use automatic sorting as usual. Refresh suggestions only if you want help with an exception.",
        )
        selected = bool(records) and all(item.get("status", "pending") == "pending" for _, item in records)
        selection_state = (
            "normal" if selected and not review_state["busy"] and not review_state["scanning"] else "disabled"
        )
        for control in (use_button, dismiss_button):
            control.configure(state=selection_state)
        stop_using_button.configure(
            state="normal" if len(records) == 1 and records[0][0] == "loop"
            and records[0][1].get("status") == "approved"
            and not review_state["busy"] and not review_state["scanning"] else "disabled"
        )
        count = len(_candidate_tree.selection()) if _candidate_tree else 0
        use_button.configure(text="Use this suggestion" if count <= 1 else f"Use {count} selected suggestions")
        dismiss_button.configure(text="Hide suggestion" if count <= 1 else f"Hide {count} selected")
        use_button.configure(
            bg=gui_theme.THEME["btn_primary"] if selection_state == "normal" else gui_theme.THEME["btn_secondary"],
            disabledforeground=gui_theme.THEME["fg_muted"],
        )
        refresh_suggestions_button.configure(
            bg=gui_theme.THEME["btn_secondary"],
            fg=gui_theme.THEME["fg_light"],
            activebackground=gui_theme.THEME["btn_secondary_hover"],
            activeforeground=gui_theme.THEME["fg_light"],
            disabledforeground=gui_theme.THEME["fg_muted"],
        )
        rows = [row for row in _candidate_tree.get_children()
                if _candidate_tree._records[row][1].get("status", "pending") == "pending"]
        clear_suggestions_button.configure(
            state="normal" if rows and not review_state["busy"] and not review_state["scanning"]
            else "disabled"
        )
        held = any("sound_disagrees" in _candidate_tree.item(row, "tags") for row in rows)
        use_all_button.configure(state="normal" if rows and not held
                                 and not review_state["busy"] and not review_state["scanning"] else "disabled")
        for control, visible in (
            (select_all_button, bool(_candidate_tree.get_children())),
            (use_button, bool(_candidate_tree.get_children())),
            (dismiss_button, bool(_candidate_tree.get_children())),
            (use_all_button, bool(rows)),
            (stop_using_button, len(records) == 1 and records[0][0] == "loop"
             and records[0][1].get("status") == "approved"),
        ):
            control.pack_forget()
            if visible:
                control.pack(fill="x", pady=(0, 5))
        if held:
            use_all_hint.pack(fill="x", pady=(0, 5), after=use_all_button)
        else:
            use_all_hint.pack_forget()
        if _candidate_tree.get_children():
            empty_suggestions.pack_forget()
        else:
            empty_suggestions.pack(fill="x", pady=(0, 6), before=candidate_wrapper)

    def review_candidates(selections, decision, *, scope_library=False):
        if getattr(parent._root(), "_closing", False):
            return
        if review_state["busy"]:
            return
        if review_state["scanning"]:
            messagebox.showwarning("Suggestions refreshing", "Wait for the current suggestion scan before reviewing.")
            return
        review_state["busy"] = True
        refresh_suggestions_button.configure(state="disabled")
        for control in review_controls:
            control.configure(state="disabled")
        update_review_controls()
        if _status_label_ref is not None:
            _status_label_ref.configure(text=(
                "Checking current suggestion support…" if decision == "approved"
                else "Stopping use of the loop suggestion…" if decision == "removed" else "Hiding suggestions…"
            ))
        result = {}
        result["saved"] = 0
        scope_root = gui_theme.USER_LIBRARY_PATH if scope_library else None

        def work():
            try:
                one_shots = tuple((item["token"], item["target"]) for kind, item in selections
                                  if kind == "one-shot")
                loops = tuple((item["token"], item["target"], item["library_root"])
                              for kind, item in selections if kind == "loop")
                if one_shots:
                    if scope_library:
                        sorter_engine.review_learning_candidates(one_shots, decision, library_root=scope_root)
                    else:
                        sorter_engine.review_learning_candidates(one_shots, decision)
                    result["saved"] += len(one_shots)
                if loops:
                    if decision == "removed":
                        loop_rule_suggester.remove_loop_role_hint(loops[0][0])
                    else:
                        loop_rule_suggester.review_loop_role_suggestions(loops, decision)
                    result["saved"] += len(loops)
            except (OSError, ValueError, sqlite3.Error) as error:
                result["error"] = str(error)
            else:
                result["completed"] = True

        def poll():
            if getattr(parent._root(), "_closing", False):
                return
            if not parent.winfo_exists():
                return
            if thread.is_alive():
                parent.after(50, poll)
                return
            review_state["busy"] = False
            refresh_suggestions_button.configure(state="normal")
            for control in review_controls:
                control.configure(state="normal")
            refresh_matrix_data()
            parent.winfo_toplevel().event_generate("<<RuleSuggestionsChanged>>", when="tail")
            rows = _candidate_tree.get_children()
            resume = review_state.pop("resume_index", None)
            if result.get("completed") and rows and resume is not None:
                # Keep the reviewer's place so the next suggestion is one click away.
                row = rows[min(resume, len(rows) - 1)]
                _candidate_tree.selection_set(row)
                _candidate_tree.focus(row)
                _candidate_tree.see(row)
            update_review_controls()
            if not result.get("completed"):
                saved_note = (
                    f"{result['saved']} suggestion(s) saved before the remaining review failed. "
                    if result["saved"] else ""
                )
                if _status_label_ref is not None:
                    _status_label_ref.configure(text=(
                        saved_note + ("Suggestion review did not finish; check saved rules before retrying."
                                      if decision == "approved" and not result["saved"] else
                                      "Remaining suggestions need review; refresh and try again.")
                    ))
                messagebox.showerror(
                    "Candidate Review Failure",
                    saved_note + result.get("error", "Suggestion review did not complete. Refresh Rules before retrying."),
                    parent=parent,
                )
            elif _status_label_ref is not None:
                count = len(selections)
                action = {"approved": "Approved", "rejected": "Dismissed", "removed": "Stopped using"}[decision]
                item_word = "suggestion" if count == 1 else "suggestions"
                _status_label_ref.configure(
                    text=f"{action} {count} {item_word}."
                )

        thread = gui_theme.start_background_job(parent, work)
        if thread is not None:
            parent.after(50, poll)
        else:
            review_state["busy"] = False
            refresh_suggestions_button.configure(state="normal")
            for control in review_controls:
                control.configure(state="normal")
            update_review_controls()

    def review_selected_candidate(decision):
        if getattr(parent._root(), "_closing", False):
            return
        selection = _candidate_tree.selection()
        if not selection:
            messagebox.showwarning("Select a suggestion", "Select a suggestion to review first.")
            return
        chosen = tuple(_candidate_tree._records[row] for row in selection)
        if any(item.get("status", "pending") != "pending" for _, item in chosen):
            show_notice(parent, "Select a suggestion", "Choose suggestions marked Review first.")
            return
        names = ", ".join(f"'{item['token']} → {item['target']}'" for _, item in chosen[:3])
        if len(chosen) > 3:
            names += f" and {len(chosen) - 3} more"
        if decision == "rejected" and not ask_confirm(
            parent,
            "Hide suggestion?",
            f"Hide {names}. Hidden suggestions are not used or offered "
            "again on refresh. You can restore them from Hidden suggestions.",
            yes_text="Hide",
        ):
            return
        review_state["resume_index"] = min(_candidate_tree.index(item) for item in selection)
        review_candidates(chosen, decision)

    def clear_suggestions():
        if getattr(parent._root(), "_closing", False) or review_state["busy"] or review_state["scanning"]:
            return
        rows = [row for row in _candidate_tree.get_children()
                if _candidate_tree._records[row][1].get("status", "pending") == "pending"]
        if not rows:
            return
        chosen = tuple(_candidate_tree._records[row] for row in rows)
        if ask_confirm(
            parent, "Clear sample suggestions?",
            f"Hide all {len(chosen):,} pending sample suggestions shown here? "
            "They won't be offered again until restored from Hidden suggestions. "
            "Active rules and files won't change.",
            yes_text="Clear suggestions",
        ):
            review_candidates(chosen, "rejected", scope_library=True)

    _candidate_tree.bind("<<TreeviewSelect>>", update_review_controls, add="+")

    review_heading = tk.Label(
        action_panel, text="Review a suggestion",
        font=("Segoe UI", 10, "bold"), bg=gui_theme.THEME["bg_field"],
        fg=gui_theme.THEME["fg_light"], anchor="w"
    )
    review_heading.pack(fill="x", pady=(0, 3))
    review_instructions = tk.Label(
        action_panel, text="Select a suggestion, then decide whether to use it. "
                           "Ctrl- or Shift-click to choose several at once.",
        font=("Segoe UI", 9), bg=gui_theme.THEME["bg_field"],
        fg=gui_theme.THEME["fg_muted"], wraplength=190, justify="left", anchor="w"
    )
    review_instructions.pack(fill="x", pady=(0, 6))
    select_all_button = tk.Button(
        action_panel, text="Select all", command=select_candidates,
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"], activeforeground=gui_theme.THEME["fg_light"],
        disabledforeground=gui_theme.THEME["fg_muted"], bd=0, font=("Segoe UI", 9, "bold"),
    )
    select_all_button.pack(fill="x", pady=(0, 5))
    review_controls.append(select_all_button)
    use_button = tk.Button(
        action_panel, text="Use this suggestion",
        bg=gui_theme.THEME["btn_primary"], fg=gui_theme.THEME["btn_primary_fg"],
        activebackground=gui_theme.THEME["btn_primary_hover"],
        activeforeground=gui_theme.THEME["btn_primary_fg"], bd=0,
        font=("Segoe UI", 9, "bold"), height=1,
        command=lambda: review_selected_candidate("approved")
    )
    use_button.pack(fill="x", pady=(0, 5))

    def use_all_candidates():
        if getattr(parent._root(), "_closing", False):
            return
        if review_state["busy"] or review_state["scanning"]:
            show_notice(parent, "Use all suggestions", "Wait for the current suggestion check to finish.")
            return
        reviewable = [record for record in _candidate_tree._records.values()
                      if record[1].get("status", "pending") == "pending"]
        reviewable.sort(key=lambda record: (
            0 if record[0] == "one-shot" else 1,
            (sorter_engine.LEARNED_RULE_CANDIDATES if record[0] == "one-shot"
             else sorter_engine.LOOP_ROLE_CANDIDATES).index(record[1]),
        ))
        if not reviewable:
            show_notice(parent, "Use all suggestions", "There are no suggestions to review.")
            return
        if any(sound_match.sounds_disagree(c.get("sound_check")) for _, c in reviewable):
            show_notice(parent, "Use all suggestions",
                        "Review the gold suggestions individually first; their sounds match another folder.")
            return
        if not ask_confirm(parent, "Use all suggestions",
                           f"Add all {len(reviewable)} suggested sample rules? One-shot and loop suggestions "
                           "are checked and saved as separate batches. If a batch fails, previously saved "
                           "choices stay saved and the remaining suggestions stay available for review. "
                           "No files move now; run Organize to apply the rules.",
                           yes_text="Use all"):
            return
        review_candidates(tuple(reviewable), "approved")

    use_all_button = tk.Button(
        action_panel, text="Use all suggestions",
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"],
        activeforeground=gui_theme.THEME["fg_light"], bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat",
        font=("Segoe UI", 9, "bold"), height=1, command=use_all_candidates
    )
    use_all_button.pack(fill="x", pady=(0, 5))
    use_all_hint = tk.Label(
        action_panel, text="Review gold suggestions individually before using all.",
        font=("Segoe UI", 9), bg=gui_theme.THEME["bg_field"], fg=gui_theme.THEME["fg_muted"],
        wraplength=190, justify="left", anchor="w",
    )
    dismiss_button = tk.Button(
        action_panel, text="Hide suggestion",
        bg=gui_theme.THEME["bg_panel"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_danger_hover"],
        activeforeground="white", bd=0, highlightthickness=1,
        highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat", font=("Segoe UI", 9), height=1,
        command=lambda: review_selected_candidate("rejected")
    )
    dismiss_button.pack(fill="x", pady=(0, 14))
    def stop_using_loop():
        records = [_candidate_tree._records[row] for row in _candidate_tree.selection()]
        if len(records) != 1 or records[0][0] != "loop" or records[0][1].get("status") != "approved":
            return
        if ask_confirm(parent, "Stop using this loop suggestion?",
                       "This changes future filing only. No files move. "
                       "You can restore the suggestion from Hidden suggestions.", yes_text="Stop using"):
            review_candidates(tuple(records), "removed")

    stop_using_button = tk.Button(
        action_panel, text="Stop using loop suggestion", command=stop_using_loop,
        bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
        activebackground=gui_theme.THEME["btn_secondary_hover"], activeforeground=gui_theme.THEME["fg_light"],
        disabledforeground=gui_theme.THEME["fg_muted"], bd=0, font=("Segoe UI", 9), height=1,
    )
    stop_using_button.pack(fill="x", pady=(0, 5))
    review_controls.extend((use_button, use_all_button, dismiss_button, stop_using_button))
    _candidate_tree._update_review_controls = update_review_controls
    update_review_controls()

    tk.Label(
        rule_action_panel, text="Edit saved overrides",
        font=("Segoe UI", 10, "bold"), bg=gui_theme.THEME["bg_field"],
        fg=gui_theme.THEME["fg_light"], anchor="w"
    ).pack(fill="x", pady=(0, 2))
    tk.Label(
        rule_action_panel, text="Select a saved rule, then choose Edit rules. Changes affect future "
                               "organizing, not files already in your library.",
        font=("Segoe UI", 9), bg=gui_theme.THEME["bg_field"],
        fg=gui_theme.THEME["fg_muted"], wraplength=190, justify="left", anchor="w"
    ).pack(fill="x", pady=(0, 6))

    def add_action_button(text, command, *, primary=False, bottom=5, panel=None):
        tk.Button(
            panel or action_panel, text=text,
            bg=gui_theme.THEME["btn_primary"] if primary else gui_theme.THEME["btn_secondary"],
            fg=gui_theme.THEME["btn_primary_fg"] if primary else gui_theme.THEME["fg_light"],
            activebackground=(
                gui_theme.THEME["btn_primary_hover"]
                if primary else gui_theme.THEME["btn_secondary_hover"]
            ),
            activeforeground=gui_theme.THEME["btn_primary_fg"] if primary else gui_theme.THEME["fg_light"],
            bd=0, highlightthickness=0 if primary else 1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat", font=("Segoe UI", 9, "bold"),
            height=2, command=command
        ).pack(fill="x", pady=(0, bottom))

    def auto_suggest_from_library():
        if getattr(parent._root(), "_closing", False):
            return
        if review_state["busy"] or review_state["scanning"]:
            return
        library = gui_theme.USER_LIBRARY_PATH
        if not library or not os.path.isdir(library):
            messagebox.showerror("Rule suggestions", "The configured User Library is unavailable. Check its location before refreshing.")
            return
        review_state["scanning"] = True
        refresh_suggestions_button.configure(state="disabled")
        update_review_controls()
        if _status_label_ref is not None:
            _status_label_ref.configure(text="Checking your library for one-shot and loop suggestions in the background…")
        result = {}

        def work():
            try:
                found = rule_suggester.suggest_rules(library)
                rule_suggester.add_suggestions_as_candidates(found, library_root=library)
                loops = loop_rule_suggester.suggest_loop_role_rules(library)
                loop_rule_suggester.store_loop_role_suggestions(loops, library_root=library)
            except (OSError, ValueError, sqlite3.Error) as error:
                result["error"] = str(error)
            try:
                result["fingerprints"] = sound_match.fingerprint_status(library)
            except (OSError, ValueError, sqlite3.Error):
                result["fingerprints"] = None

        def poll():
            if getattr(parent._root(), "_closing", False):
                return
            if thread.is_alive():
                parent.after(300, poll)
                return
            review_state["scanning"] = False
            refresh_suggestions_button.configure(state="normal")
            update_review_controls()
            try:
                show_fingerprint_status(result.get("fingerprints"))
                refresh_matrix_data()
                parent.winfo_toplevel().event_generate("<<RuleSuggestionsChanged>>", when="tail")
                if result.get("error"):
                    if _status_label_ref:
                        _status_label_ref.config(
                            text=f"Rule suggestions could not be refreshed: {result['error']}",
                            fg=gui_theme.THEME["accent_gold"])
                    else:
                        messagebox.showerror("Rule suggestions", result["error"])
                    return
                if _status_label_ref is not None:
                    _status_label_ref.config(text=_suggestion_summary(), fg=gui_theme.THEME["accent_neon"])
            except tk.TclError:
                pass

        thread = gui_theme.start_background_job(parent, work)
        if thread is not None:
            parent.after(300, poll)
        else:
            review_state["scanning"] = False
            refresh_suggestions_button.configure(state="normal")
            update_review_controls()

    add_action_button("Edit rules…", lambda: open_advanced_options(parent), primary=True, bottom=5,
                      panel=rule_action_panel)
    add_action_button("Test a filename…", lambda: open_filename_tester(parent), bottom=0,
                      panel=rule_action_panel)
    tk.Label(
        preset_panel, text="Advanced options",
        font=("Segoe UI", 10, "bold"), bg=gui_theme.THEME["bg_field"],
        fg=gui_theme.THEME["fg_light"], anchor="w"
    ).pack(fill="x", pady=(0, 2))
    tk.Label(
        preset_panel, text="Add, remove or change where a file type goes. Every change asks you to confirm first.",
        font=("Segoe UI", 9), bg=gui_theme.THEME["bg_field"],
        fg=gui_theme.THEME["fg_muted"], wraplength=190, justify="left", anchor="w"
    ).pack(fill="x", pady=(0, 6))
    add_action_button("Advanced options…", lambda: open_advanced_options(parent), primary=True, bottom=0,
                      panel=preset_panel)

    footer = tk.Frame(master_workspace, bg=gui_theme.THEME["bg_dark"])
    footer.grid(row=1, column=0, sticky="ew", pady=(8, 0))
    for text, command in (("Import profile…", lambda: execute_profile_json_import(parent)),
                          ("Export profile…", lambda: execute_profile_json_export(parent))):
        tk.Button(footer, text=text, command=command, bg=gui_theme.THEME["btn_secondary"],
                  fg=gui_theme.THEME["fg_light"], activebackground=gui_theme.THEME["btn_secondary_hover"],
                  activeforeground=gui_theme.THEME["fg_light"], bd=0, highlightthickness=1, highlightbackground=gui_theme.THEME["border"], highlightcolor=gui_theme.THEME["border"], relief="flat",
                  font=("Segoe UI", 9, "bold")).pack(side="right", padx=(6, 0))

    refresh_matrix_data()
    global _auto_suggest_ref
    _auto_suggest_ref = auto_suggest_from_library
    return exclusions_panel


def _for_active_library(candidate):
    """Suggestions found in another library stay hidden until that library is active again."""
    return sorter_engine.suggestion_in_library(candidate, gui_theme.USER_LIBRARY_PATH, allow_unscoped=True)


def _suggestion_summary():
    one_shots, loops = sorter_engine.pending_rule_suggestion_counts(gui_theme.USER_LIBRARY_PATH)
    if not one_shots and not loops:
        return "Suggestions checked: nothing new to review. No rules or files changed."
    parts = []
    if one_shots:
        parts.append(f"{one_shots} one-shot suggestion{'s' if one_shots != 1 else ''}")
    if loops:
        parts.append(f"{loops} loop suggestion{'s' if loops != 1 else ''}")
    return f"Suggestions checked: {' and '.join(parts)} in Sample overrides. No rules or files changed."


def rescan_suggestions():
    """Run the optional suggestion scan on explicit request."""
    if _auto_suggest_ref is not None:
        try:
            _auto_suggest_ref()
        except tk.TclError:
            pass
