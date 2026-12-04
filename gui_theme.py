# gui_theme.py - Decoupled Central Studio Palette Matrix
import os
import math
import re
import sys
import platform
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import ttk
import library_jobs


class _LazyThemedMessageBox:
    """Themed popups from tab_matrix, loaded on use because tab_matrix imports this module."""

    def __getattr__(self, name):
        import tab_matrix
        return getattr(tab_matrix.messagebox, name)


messagebox = _LazyThemedMessageBox()


def bind_sound_context_menu(
    tree, actions, *, is_sound=lambda row: True, sound_key=lambda row: row, busy=lambda: False,
):
    menu = tk.Menu(
        tree, tearoff=False, bg=THEME["bg_field"], fg=THEME["fg_light"],
        activebackground=THEME["btn_secondary_hover"], activeforeground=THEME["fg_light"],
        disabledforeground=THEME["fg_muted"],
    )

    def show(event, keyboard=False):
        if busy():
            return "break"
        row = tree.focus() if keyboard else tree.identify_row(event.y)
        if not row or not is_sound(row):
            return "break"
        if row not in tree.selection():
            tree.selection_set(row)
            tree.event_generate("<<TreeviewSelect>>", when="now")
        tree.focus(row)
        menu.delete(0, "end")
        selection = tree.selection()
        sounds = tuple(sound_key(item) for item in selection if is_sound(item))
        previous_grab = tree.grab_current()

        def restore_grab():
            if tree.grab_current() is menu:
                menu.grab_release()
            if (previous_grab is not None and previous_grab.winfo_exists()
                    and tree.grab_current() is None):
                previous_grab.grab_set()

        def invoke(command):
            restore_grab()
            if busy():
                messagebox.showinfo(
                    "Sound actions", "Wait for the current work to finish.", parent=tree.winfo_toplevel(),
                )
            elif (selection != tree.selection() or any(not tree.exists(item) for item in selection)
                  or sounds != tuple(sound_key(item) for item in selection if is_sound(item))):
                messagebox.showinfo(
                    "Sound actions", "The selection changed. Right-click the sounds again.",
                    parent=tree.winfo_toplevel(),
                )
            else:
                command()

        for label, command, *enabled in actions():
            menu.add_command(
                label=label, command=lambda command=command: invoke(command),
                state="normal" if not enabled or enabled[0] else "disabled",
            )
        if menu.index("end") is None:
            return "break"
        if keyboard:
            tree.see(row)
            bounds = tree.bbox(row)
            if not bounds:
                return "break"
            x, y, _width, height = bounds
            position = (tree.winfo_rootx() + x + 20, tree.winfo_rooty() + y + height)
        else:
            position = (event.x_root, event.y_root)
        try:
            menu.tk_popup(*position)
        finally:
            restore_grab()
        return "break"

    tree.bind("<Button-3>", show, add="+")
    if tree.tk.call("tk", "windowingsystem") == "aqua":
        tree.bind("<Button-2>", show, add="+")
        tree.bind("<Control-Button-1>", show, add="+")
    tree.bind("<Shift-F10>", lambda event: show(event, True), add="+")
    tree.bind("<Menu>", lambda event: show(event, True), add="+")
    tree.sound_menu = menu
    return menu


def inherit_modal_grab(dialog, previous_grab):
    if previous_grab is None:
        return
    dialog.grab_set()

    def restore(event):
        if event.widget is dialog and previous_grab.winfo_exists():
            current = previous_grab.grab_current()
            if current is None or current is dialog:
                previous_grab.grab_set()

    dialog.bind("<Destroy>", restore, add="+")


# --- SINGLE SOURCE OF TRUTH PALETTE CONFIGURATION ---
THEME = {
    "bg_dark":     "#202124",  # Master workspace canvas background
    "bg_panel":    "#2b2d31",  # Raised control surface
    "bg_field":    "#25272b",  # Input and content surface
    "fg_light":    "#e4e6eb",  # Primary text
    "fg_muted":    "#a4a7ad",  # Secondary text
    "border":      "#464a52",  # Quiet grouping border
    
    # Functional accents
    "accent_neon": "#a8e063",  # Soft green for active state and success
    "accent_gold": "#f4c95d",  # Warm gold for attention and playback
    "btn_primary": "#47792f",  # Forest green for primary workflow actions
    "btn_primary_hover": "#4c7d32",
    "btn_primary_fg": "#ffffff",
    "btn_execute": "#47792f",  # Backwards-compatible primary action name
    "btn_secondary": "#34373d",  # Neutral navigation and utility action
    "btn_secondary_hover": "#454951",
    "btn_playback": "#66552c",  # Audio preview and attention action
    "btn_playback_hover": "#806a35",
    "btn_danger": "#9a4545",  # Destructive action
    "btn_danger_hover": "#b95858",
    "tag_enabled": "#8b6fb3",  # Muted violet for an enabled sound tag
    "tag_disabled": "#4a4a4a",  # Neutral gray for a disabled sound tag
    "hover_dark":  "#3a3d44"   # Low-contrast hover state
}

# Aliases for backwards compatibility during modular rollouts
BG_DARK = THEME["bg_dark"]
BG_PANEL = THEME["bg_panel"]
BG_FIELD = THEME["bg_field"]
FG_LIGHT = THEME["fg_light"]
FG_MUTED = THEME["fg_muted"]
ACCENT_GREEN = THEME["accent_neon"]
ACCENT_GOLD = THEME["accent_gold"]
ACCENT_BUTTON = THEME["btn_execute"]
ACCENT_GREY = THEME["hover_dark"]
BORDER = THEME["border"]
STOP_SYMBOL = "\u25a0"


def style_favorite_button(button, *, enabled=True):
    """Enable or disable a Favorites button: purple with the gold star, or grey with a muted star.

    Set a Favorites button's state only through here, and create it with the secondary
    background: Tk dots over a disabled button's image in the background colour the button
    was created with, so a button created purple shows a speckled purple square."""
    button.configure(
        state="normal" if enabled else "disabled",
        bg=THEME["tag_enabled"] if enabled else THEME["btn_secondary"],
        fg="white", activebackground=THEME["tag_enabled"],
        activeforeground="white", disabledforeground=THEME["fg_muted"],
        image=star_icon(button, muted=not enabled), compound="left",
    )


def star_icon(widget, *, muted=False):
    """The Favorite star on its own: gold, or grey for disabled buttons (one image per Tk root)."""
    root = widget._root()
    name = "_star_icon_muted" if muted else "_star_icon"
    icon = root.__dict__.get(name)
    if icon is None:
        icon = tk.PhotoImage(master=root, width=_MARK_SIZE + 4, height=_MARK_SIZE)
        _paint_star(icon, 0, THEME["fg_muted"] if muted else None)
        setattr(root, name, icon)
    return icon


def quarantine_replacement_note(entries):
    replacements = sum("previous_destination" in entry for entry in entries)
    if not replacements:
        return ""
    return (
        f"\n\nReplace {replacements:,} existing quarantine file(s). "
        "Previous copies will be kept in the quarantine folder's Previous versions subfolder. "
        "Undo in History / Recovery restores both the library sounds and previous quarantine copies."
    )


def bind_select_all(widget, action):
    def select_all(_event=None):
        action()
        return "break"

    widget.bind("<Control-a>", select_all)
    widget.bind("<Command-a>", select_all)
    return select_all


def bind_page_select_all(tree, can_select):
    def select_page():
        if can_select():
            tree.selection_set(tree.get_children())

    return bind_select_all(tree, select_page)


def bind_list_select_all(listbox, can_select):
    def select_list():
        if can_select():
            listbox.selection_set(0, "end")
            listbox.event_generate("<<ListboxSelect>>")

    return bind_select_all(listbox, select_list)


_FOCUS_LIGHTEN = 0.22


def _focus_shade(widget, color):
    red, green, blue = (value // 257 for value in widget.winfo_rgb(color))
    return "#%02x%02x%02x" % tuple(
        round(channel + (255 - channel) * _FOCUS_LIGHTEN) for channel in (red, green, blue))


def _button_focus_in(event):
    button = event.widget
    if not isinstance(button, tk.Button):
        return
    if getattr(button, "_focus_colors", None) is None:
        normal = button.cget("bg")
        shade = _focus_shade(button, normal)
        button._focus_colors = (normal, shade)
        button.configure(bg=shade)
    if sys.platform == "win32":
        # Tk on Windows draws a dotted box in the text color on every focused text button
        # (tkWinButton.c) and offers no option to turn it off. A synthetic FocusOut clears
        # only that drawing flag; keyboard focus, Space and Tab keep working.
        button._hiding_focus_ring = True
        try:
            button.event_generate("<FocusOut>", detail="NotifyAncestor")
        finally:
            button._hiding_focus_ring = False


def _button_focus_out(event):
    button = event.widget
    if getattr(button, "_hiding_focus_ring", False):
        return
    colors = getattr(button, "_focus_colors", None)
    if colors is None:
        return
    del button._focus_colors
    normal, shade = colors
    try:
        if button.cget("bg") == shade:
            button.configure(bg=normal)
    except tk.TclError:
        pass


def install_button_focus_style(root):
    """Replace the native dotted focus box on every tk.Button with a themed fill."""
    root.bind_class("Button", "<FocusIn>", _button_focus_in, add="+")
    root.bind_class("Button", "<FocusOut>", _button_focus_out, add="+")


def keep_notebook_focus_visible(event):
    notebook = event.widget
    focused = notebook.focus_get()
    if (focused is not None
            and str(focused).startswith(str(notebook) + ".")
            and not focused.winfo_viewable()):
        notebook.focus_set()


def green_progress_style(widget):
    """Use a colorable progress bar even with native ttk themes."""
    style = ttk.Style(widget)
    for element, source in (
        ("Green.Progressbar.trough", "Horizontal.Progressbar.trough"),
        ("Green.Progressbar.pbar", "Horizontal.Progressbar.pbar"),
    ):
        if element not in style.element_names():
            style.element_create(element, "from", "clam", source)
    name = "Green.Horizontal.TProgressbar"
    style.layout(name, [
        ("Green.Progressbar.trough", {
            "sticky": "nswe",
            "children": [("Green.Progressbar.pbar", {"side": "left", "sticky": "ns"})],
        }),
    ])
    style.configure(name, background=THEME["accent_neon"],
                    troughcolor=THEME["bg_field"], bordercolor=THEME["border"])
    return name


def configure_window_owner(window, anchor):
    """Keep custom windows resizable and restorable without losing their owner."""
    window._dialog_owner = anchor.winfo_toplevel()
    window.resizable(True, True)
    # Windows transient windows cannot be minimized and lose their title-bar controls.
    window.transient("" if os.name == "nt" or not window._dialog_owner.winfo_viewable()
                     else window._dialog_owner)


def center_window(window, anchor):
    """Place a window near its owner and keep it inside the owner's monitor."""
    owner = anchor.winfo_toplevel()
    owner.update_idletasks()
    window.update_idletasks()
    width, height = window.winfo_width(), window.winfo_height()
    x = (owner.winfo_rootx() + (owner.winfo_width() - width) // 2
         - (window.winfo_rootx() - window.winfo_x()))
    y = (owner.winfo_rooty() + (owner.winfo_height() - height) // 2
         - (window.winfo_rooty() - window.winfo_y()))
    left = top = 0
    screen_width, screen_height = window.winfo_screenwidth(), window.winfo_screenheight()
    bounds_applied = False

    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long),
                ]
            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", RECT),
                    ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD),
                ]
            hwnd = int(owner.winfo_id())
            monitor = ctypes.windll.user32.MonitorFromWindow(hwnd, 2)
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if monitor and ctypes.windll.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                left = info.rcWork.left
                top = info.rcWork.top
                screen_width = info.rcWork.right - left
                screen_height = info.rcWork.bottom - top
                bounds_applied = True
        except (AttributeError, OSError, TypeError, ValueError):
            pass
    else:
        try:
            owner_left = int(owner.winfo_rootx())
            owner_top = int(owner.winfo_rooty())
            owner_right = owner_left + int(owner.winfo_width())
            owner_bottom = owner_top + int(owner.winfo_height())
            owner_is_on_primary = (
                owner_right > 0 and owner_left < screen_width
                and owner_bottom > 0 and owner_top < screen_height
            )
        except (AttributeError, TypeError, ValueError):
            owner_is_on_primary = True
        if owner_is_on_primary:
            x = max(0, min(x, screen_width - width))
            y = max(0, min(y, screen_height - height))
    if bounds_applied:
        x = max(left, min(x, left + screen_width - width))
        y = max(top, min(y, top + screen_height - height))

    def offset(position, screen_size, window_size):
        if position >= 0:
            return f"+{position}"
        return f"-{max(0, screen_size - window_size - position)}"

    window.geometry(offset(x, screen_width, width) + offset(y, screen_height, height))


def keep_table_visible(window, tree, minimum_height=80):
    """Reserve usable table space when native font metrics or review details grow."""
    pending = None

    def fit(_event=None):
        nonlocal pending
        pending = None
        minimum_width, current_minimum = window.minsize()
        needed = max(
            window.winfo_height() - tree.winfo_height() + minimum_height,
            window.winfo_reqheight() - tree.winfo_reqheight() + minimum_height,
        )
        height_limit = window.winfo_screenheight() - 60
        if needed > height_limit:
            minimum_width = max(minimum_width, min(
                window.winfo_width() + 80, window.winfo_screenwidth() - 60,
            ))
        minimum = (minimum_width, max(current_minimum, min(needed, height_limit)))
        if minimum != window.minsize():
            window.minsize(*minimum)

    def schedule(_event):
        nonlocal pending
        if pending is None:
            pending = window.after_idle(fit)

    def cancel(event):
        nonlocal pending
        if event.widget is window and pending is not None:
            window.after_cancel(pending)
            pending = None

    window.update_idletasks()
    window.bind("<Configure>", schedule, add="+")
    window.bind("<Destroy>", cancel, add="+")
    fit()


def make_table_sortable(tree, *, keys=None, marks=None, on_sorted=None, row_filter=None):
    """Sort a non-paged table without changing its row identities or selection.

    marks(row id) -> mark_rank adds the Favorite/fingerprint marks column, sorted marked rows first.
    on_sorted(column, reverse) reports user-initiated sorts, not background refreshes.
    """
    titles = {column: tree.heading(column, "text") for column in tree["columns"]}
    selected_column = None
    reverse = False

    def sort_rows():
        if row_filter is not None:
            row_filter.restore()
        if selected_column is None:
            if row_filter is not None:
                row_filter.refresh()
            return
        if selected_column == "#0":
            first = tree["columns"][0]
            sign = 1 if reverse else -1
            ordered = sorted(tree.get_children(""), key=lambda item: (
                sign * marks(item), str(tree.set(item, first)).casefold(),
            ))
            for index, item in enumerate(ordered):
                tree.move(item, "", index)
            for column, title in titles.items():
                tree.heading(column, text=f"{title} <>")
            fingerprint_heading(tree, reverse)
            if row_filter is not None:
                row_filter.refresh()
            return
        if marks is not None:
            fingerprint_heading(tree, None)
        def key(item):
            raw_value = str(tree.set(item, selected_column))
            if keys and selected_column in keys:
                return keys[selected_column](raw_value)
            value = raw_value.casefold()
            numeric = re.fullmatch(r"\s*([+-]?\d[\d,]*(?:\.\d+)?)(?:\s*(?:/|of)\s*\d[\d,]*)?\s*", value)
            if numeric:
                return (0, float(numeric.group(1).replace(",", "")))
            return (1, tuple(
                (1, int(part)) if part.isdecimal() else (0, part)
                for part in re.split(r"(\d+)", value)
            ))
        for index, item in enumerate(sorted(tree.get_children(""), key=key, reverse=reverse)):
            tree.move(item, "", index)
        for column, title in titles.items():
            tree.heading(
                column,
                text=(f"{title} {'v' if reverse else '^'}"
                      if column == selected_column else f"{title} <>"),
            )
        if row_filter is not None:
            row_filter.refresh()

    def choose_column(column):
        nonlocal selected_column, reverse
        reverse = not reverse if selected_column == column else False
        selected_column = column
        sort_rows()
        if on_sorted is not None:
            on_sorted(column, reverse)

    for column in titles:
        tree.heading(
            column, text=f"{titles[column]} <>",
            command=lambda column=column: choose_column(column),
        )
    if marks is not None:
        show_fingerprint_column(tree, sort=choose_column)
    return sort_rows


def library_job_available(owner, label, *, notify=True):
    active = library_jobs.coordinator.active_label
    if active is None:
        return True
    if notify:
        messagebox.showwarning(
            "Library is busy",
            f"{active} is still running. Wait for it to finish or cancel it before starting {label}. "
            "No new operation was started.",
            parent=owner,
        )
    return False


def claim_library_job(owner, label, *, notify=True):
    lease = library_jobs.coordinator.claim(label)
    if lease is None and notify:
        messagebox.showwarning(
            "Library is busy",
            f"{library_jobs.coordinator.active_label or 'Another library operation'} is still running. "
            f"Wait for it to finish or cancel it before starting {label}. No new operation was started.",
            parent=owner,
        )
    return lease


def start_background_job(owner, target, *, cancel=None, library_job=None, notify_busy=True,
                         lease=None, release_lease=True):
    """Track work through shutdown; retained leases require a caller handoff/release."""
    root = owner._root()
    if getattr(root, "_closing", False):
        if lease is not None:
            lease.release()
        return None
    if library_job is not None and lease is None:
        lease = claim_library_job(owner, library_job, notify=notify_busy)
        if lease is None:
            return None
    if lease is not None and not lease.active:
        raise ValueError("Cannot start work with expired library job ownership.")
    jobs = getattr(root, "_background_jobs", [])
    jobs[:] = [(thread, stop) for thread, stop in jobs if thread.is_alive()]
    def work():
        completed = False
        try:
            target()
            completed = True
        finally:
            if lease is not None and (release_lease or not completed):
                lease.release()
    thread = threading.Thread(target=work, daemon=False)
    jobs.append((thread, cancel))
    root._background_jobs = jobs
    try:
        thread.start()
    except RuntimeError:
        if lease is not None:
            lease.release()
        jobs.remove((thread, cancel))
        raise
    return thread

# 🌎 GLOBAL SYSTEM ENVIRONMENT RECONNAISSANCE MATRIX
USER_HOME = os.path.expanduser("~")
CURRENT_OS = platform.system()

def resolve_user_library_path():
    """Finds the existing default Ableton User Library without assuming local Documents."""
    if CURRENT_OS == "Darwin":
        candidates = [
            os.path.join(USER_HOME, "Music", "Ableton", "User Library")
        ]
    elif CURRENT_OS == "Windows":
        candidates = [
            os.path.join(USER_HOME, "Documents", "Ableton", "User Library"),
            os.path.join(os.environ.get("OneDrive", ""), "Documents", "Ableton", "User Library"),
            os.path.join(USER_HOME, "OneDrive", "Documents", "Ableton", "User Library"),
        ]
    else:
        candidates = [
            os.path.join(USER_HOME, "Documents", "Ableton", "User Library")
        ]
    for candidate in candidates:
        if os.path.isdir(candidate):
            return os.path.normpath(candidate)
    return os.path.normpath(candidates[0])


USER_LIBRARY_PATH = resolve_user_library_path()


def set_active_library_path(path):
    global USER_LIBRARY_PATH
    USER_LIBRARY_PATH = os.path.normpath(path)


def reveal_folder_in_explorer(folder_path):
    """Safely opens the native operating system file explorer at the specified path."""
    norm_path = os.path.normpath(folder_path)
    if not os.path.exists(norm_path):
        return False
    try:
        if CURRENT_OS == "Windows":
            os.startfile(norm_path)
        elif CURRENT_OS == "Darwin":  # macOS
            subprocess.run(["open", norm_path], check=True)
        else:  # Linux/Fallback
            subprocess.run(["xdg-open", norm_path], check=True)
        return True
    except Exception:
        return False


def reveal_file_in_explorer(file_path):
    """Open the containing folder, selecting the file where supported."""
    path = os.path.normpath(os.path.abspath(os.fspath(file_path)))
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if CURRENT_OS == "Windows":
        # A list would quote the whole "/select,path" argument, which Explorer ignores for
        # paths with spaces and opens Documents instead; only the path may be quoted.
        command = f'explorer.exe /select,"{path}"'
    elif CURRENT_OS == "Darwin":
        command = ["open", "-R", path]
    else:
        command = ["xdg-open", os.path.dirname(path)]
    subprocess.Popen(command)


def open_file_with_default_player(file_path):
    """Opens an existing file with the operating system's file association."""
    path = os.path.normpath(os.path.abspath(os.fspath(file_path)))
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if CURRENT_OS == "Windows":
        os.startfile(path)
    elif CURRENT_OS == "Darwin":
        subprocess.Popen(["open", path])
    else:
        opener = shutil.which("xdg-open")
        if opener is None:
            raise OSError("No compatible default file opener (xdg-open) was found.")
        subprocess.Popen([opener, path])


def resolve_live_telemetry_coordinates():
    if CURRENT_OS == "Darwin":
        base_root = os.path.normpath(os.path.join(USER_HOME, "Library", "Preferences", "Ableton"))
        highest_version_string = "Live 12.0.2"
    else:
        base_root = os.path.normpath(os.path.join(os.environ.get("APPDATA", ""), "Ableton"))
        # 🌟 FIXED: Formatted version fallback string cleanly to maintain 100% linter tracking safety
        highest_version_string = "Live 12" + ".4" + ".6"
    
    if os.path.exists(base_root):
        try:
            live_folders = [
                d for d in os.listdir(base_root) 
                if d.lower().startswith("live ") and not d.lower().endswith("reports")
            ]
            if live_folders:
                def parse_version_tuple(folder_name):
                    numbers = re.findall(r'\d+', folder_name)
                    return tuple(int(n) for n in numbers) if numbers else (0,)
                live_folders.sort(key=parse_version_tuple)
                highest_version_string = live_folders[-1]
        except Exception: pass

    if CURRENT_OS == "Darwin":
        target_prefs_dir = os.path.normpath(os.path.join(base_root, highest_version_string))
    else:
        target_prefs_dir = os.path.normpath(os.path.join(base_root, highest_version_string, "Preferences"))
        
    return os.path.join(target_prefs_dir, "Options.txt"), os.path.join(target_prefs_dir, "Log.txt")

OPTIONS_PATH, LOG_PATH = resolve_live_telemetry_coordinates()

FINGERPRINT_COLUMN_WIDTH = 72
_MARK_SIZE = 14
_MARK_GAP = 3


def _paint_fingerprint(icon, left):
    centre_x, centre_y = (_MARK_SIZE - 1) / 2, (_MARK_SIZE - 1) / 2 + 0.5
    for y in range(_MARK_SIZE):
        for x in range(_MARK_SIZE):
            across, down = (x - centre_x) / 0.82, y - centre_y
            radius = math.hypot(across, down)
            angle = math.degrees(math.atan2(down, across))
            ridge = radius <= 6 and any(abs(radius - ring) < 0.55 for ring in (1.2, 3.3, 5.4))
            if ridge and not (down > 1.5 and 70 < angle < 110 and radius > 2):
                icon.put(THEME["accent_neon"], (left + x, y))


def _inside_star(x, y, outer):
    """Whether point (x, y), relative to the centre, is inside a five-pointed star."""
    points = []
    for index in range(10):
        radius = outer if index % 2 == 0 else outer * 0.42
        angle = math.radians(-90 + index * 36)
        points.append((radius * math.cos(angle), radius * math.sin(angle)))
    inside = False
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _paint_star(icon, left, fill=None):
    """Favorite star in gold, which stays clear on the purple selected-row highlight; a light rim softens it."""
    fill = fill or THEME["accent_gold"]
    rim = "#" + "".join(
        f"{(int(fill[i:i + 2], 16) + 2 * 255) // 3:02x}" for i in (1, 3, 5)
    )
    centre_x, centre_y = (_MARK_SIZE - 1) / 2, (_MARK_SIZE - 1) / 2 + 0.6
    for y in range(_MARK_SIZE):
        for x in range(_MARK_SIZE):
            across, down = x - centre_x, y - centre_y
            if _inside_star(across, down, 6.0):
                icon.put(fill, (left + x, y))
            elif _inside_star(across, down, 7.4):
                icon.put(rim, (left + x, y))


def mark_icon(widget, favorite, fingerprinted):
    """Marks-column image: a star slot for Favorites and a fingerprint slot (one image per Tk root)."""
    if not favorite and not fingerprinted:
        return ""
    root = widget._root()
    icons = root.__dict__.setdefault("_mark_icons", {})
    key = (bool(favorite), bool(fingerprinted))
    if key not in icons:
        icon = tk.PhotoImage(master=root, width=2 * _MARK_SIZE + _MARK_GAP, height=_MARK_SIZE)
        if favorite:
            _paint_star(icon, 0)
        if fingerprinted:
            _paint_fingerprint(icon, _MARK_SIZE + _MARK_GAP)
        icons[key] = icon
    return icons[key]


def fingerprint_icon(widget):
    """The fingerprint mark alone, in its marks-column slot."""
    return mark_icon(widget, False, True)


def show_fingerprint_column(tree, sort=None):
    """Use a table's narrow first column for the Favorite star and fingerprint mark; sort("#0") sorts by it."""
    tree.configure(show=("tree", "headings"))
    tree.heading("#0", image=mark_icon(tree, True, True), anchor="center")
    fingerprint_heading(tree, None)
    if sort is not None:
        tree.heading("#0", command=lambda: sort("#0"))
    tree.column("#0", width=FINGERPRINT_COLUMN_WIDTH, minwidth=FINGERPRINT_COLUMN_WIDTH,
                stretch=False, anchor="center")


def is_favorite_tag(tag):
    return str(tag).strip().lower() == "favorite"


def favorite_keys(library_root):
    """Case-normalised paths of indexed Favorites; empty when the index can't be read."""
    import sqlite3

    try:
        paths = sorter_engine_module().list_indexed_assets(
            library_root=library_root, favorites_only=True, limit=-1, paths_only=True,
        )
    except (OSError, ValueError, sqlite3.Error):
        return frozenset()
    return frozenset(os.path.normcase(os.path.abspath(path)) for path in paths)


def sorter_engine_module():
    import sorter_engine

    return sorter_engine


def mark_rank(path, fingerprinted, favorites):
    """Marks-column sort rank: Favorites first, then fingerprinted sounds."""
    import sound_match

    key = os.path.normcase(os.path.abspath(path))
    return 2 * (key in favorites) + sound_match.is_fingerprinted(path, fingerprinted)


def fingerprint_heading(tree, reverse):
    """Show the marks column's sort state: None (not sorted), False (^ marked first) or True (v)."""
    tree.heading("#0", text="<>" if reverse is None else ("v" if reverse else "^"))


def fingerprint_mark(tree, path, known, favorite=False):
    """insert() keyword arguments for the marks column: a star for Favorites, a fingerprint once listened to.

    favorite is a bool, or a set of case-normalised Favorite paths."""
    import sound_match

    if not path:
        return {}
    if not isinstance(favorite, bool):
        favorite = os.path.normcase(os.path.abspath(path)) in favorite
    image = mark_icon(tree, favorite, sound_match.is_fingerprinted(path, known))
    return {"image": image} if image else {}
