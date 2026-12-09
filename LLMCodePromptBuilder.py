
import tkinter as tk
from tkinter import (
    ttk,
    filedialog,
    scrolledtext,
    simpledialog,
    messagebox,
    font,
)
from tkinterdnd2 import DND_FILES, TkinterDnD
from datetime import datetime
import os
import logging
import json

from Loggers import configure_console_logger


configure_console_logger()
logger = logging.getLogger(__name__)


DEFAULT_WHITELISTED_EXTENSIONS = [
    "py",
    "cs",
    "cpp",
    "json",
]

STATE_FILE_NAME = "llm_code_prompt_builder_state.json"
STATE_VERSION = 2

AUTO_SAVE_DELAY_MS = 750
TIMESTAMP_UPDATE_INTERVAL_MS = 1000


# ================================================================
# Helpers
# ================================================================

def format_elapsed_time(seconds):
    """
    Convert elapsed seconds into a human-readable string.
    """
    seconds = max(0, int(seconds))

    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)

    parts = []

    for value, unit in [
        (days, "day"),
        (hours, "hour"),
        (minutes, "minute"),
        (seconds, "second"),
    ]:
        if value > 0 or unit == "second":
            suffix = "" if value == 1 else "s"
            parts.append(f"{value} {unit}{suffix}")

    return ", ".join(parts)


def get_text(widget):
    """
    Retrieve Text widget contents without Tkinter's automatic
    trailing newline.
    """
    return widget.get("1.0", "end-1c")


def set_text(widget, text):
    widget.delete("1.0", tk.END)
    widget.insert("1.0", text)


# ================================================================
# File Information
# ================================================================

class FileInfo:
    def __init__(self, master, file_path, selected=False):
        self.file_path = file_path

        self.check_var = tk.BooleanVar(
            master=master,
            value=selected,
        )

        self.censored_path = self.censor_username(file_path)

        self.checkbox_frame = None
        self.checkbox = None
        self.filename_label = None
        self.directory_label = None

    @staticmethod
    def censor_username(path):
        separator = "\\" if "\\" in path else "/"
        parts = path.split(separator)

        for index, part in enumerate(parts):
            if (
                part.lower() == "users"
                and index + 1 < len(parts)
            ):
                parts[index + 1] = "MyUsername"
                break

        return separator.join(parts)


# ================================================================
# Individual Session
# ================================================================

class PromptBuilderSession(ttk.Frame):
    """
    A completely independent prompt builder session.

    Each instance owns its own:
        - Query
        - Files and checkbox selections
        - Settings
        - Search filter
        - Generated prompt
        - Statistics
        - Last update timestamp
    """

    def __init__(self, parent, app, name, state=None):
        super().__init__(parent)

        self.app = app
        self.name = name

        self.file_entries = {}

        self.last_update = None
        self.last_query_text = ""

        self.loading_state = True

        # --------------------------------------------------------
        # Fonts
        # --------------------------------------------------------

        self.filename_normal_font = font.nametofont(
            "TkDefaultFont"
        ).copy()

        self.filename_normal_font.configure(
            weight="normal"
        )

        self.filename_bold_font = (
            self.filename_normal_font.copy()
        )

        self.filename_bold_font.configure(
            weight="bold"
        )

        self.directory_font = font.nametofont(
            "TkDefaultFont"
        ).copy()

        default_size = self.directory_font.cget("size")

        if default_size > 0:
            self.directory_font.configure(
                size=max(8, default_size - 1)
            )

        elif default_size < 0:
            self.directory_font.configure(
                size=min(-8, default_size + 1)
            )

        # --------------------------------------------------------
        # Session Variables
        # --------------------------------------------------------

        self.recursion_var = tk.BooleanVar(
            master=self,
            value=False,
        )

        self.whitelist_var = tk.StringVar(
            master=self,
            value=", ".join(
                DEFAULT_WHITELISTED_EXTENSIONS
            ),
        )

        self.max_total_file_chars_var = tk.StringVar(
            master=self,
            value="",
        )

        self.path_var = tk.StringVar(
            master=self,
            value="",
        )

        self.search_var = tk.StringVar(
            master=self,
            value="",
        )

        # --------------------------------------------------------
        # Build UI
        # --------------------------------------------------------

        self.build_query_section()
        self.add_separator()

        self.build_options_section()
        self.build_path_section()
        self.build_drag_drop_section()
        self.build_file_buttons()

        self.add_separator()

        self.build_prompt_section()

        # --------------------------------------------------------
        # Restore Session
        # --------------------------------------------------------

        if state:
            self.load_state(state)

        self.loading_state = False

        self.bind_state_events()

        self.filter_files()
        self.update_file_selection_count()
        self.update_timestamp_label_text()

    # ============================================================
    # UI Construction
    # ============================================================

    def add_separator(self):
        ttk.Separator(
            self,
            orient=tk.HORIZONTAL,
        ).pack(
            fill=tk.X,
            padx=10,
            pady=5,
        )

    def build_query_section(self):
        self.query_frame = tk.Frame(self)

        self.query_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5,
        )

        tk.Label(
            self.query_frame,
            text="Query:",
        ).pack(
            side=tk.LEFT,
            anchor="n",
        )

        self.query_input = scrolledtext.ScrolledText(
            self.query_frame,
            height=5,
            wrap=tk.WORD,
        )

        self.query_input.pack(
            side=tk.LEFT,
            expand=True,
            fill=tk.X,
            padx=(5, 0),
        )

    def build_options_section(self):
        self.options_frame = tk.Frame(self)

        self.options_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5,
        )

        # Recursion

        self.recursion_checkbox = tk.Checkbutton(
            self.options_frame,
            text="Recursively Add Files in Subfolders",
            variable=self.recursion_var,
        )

        self.recursion_checkbox.pack(
            side=tk.LEFT
        )

        # Extension whitelist

        tk.Label(
            self.options_frame,
            text="Whitelisted Extensions:",
        ).pack(
            side=tk.LEFT,
            padx=(10, 5),
        )

        self.whitelist_entry = tk.Entry(
            self.options_frame,
            textvariable=self.whitelist_var,
        )

        self.whitelist_entry.pack(
            side=tk.LEFT,
            fill=tk.X,
            expand=True,
            padx=(0, 10),
        )

        # Maximum total characters

        tk.Label(
            self.options_frame,
            text="Max Total File Chars:",
        ).pack(
            side=tk.LEFT,
            padx=5,
        )

        self.max_total_file_chars_entry = tk.Entry(
            self.options_frame,
            textvariable=self.max_total_file_chars_var,
            width=10,
        )

        self.max_total_file_chars_entry.pack(
            side=tk.LEFT
        )

        self.max_total_file_chars_entry.bind(
            "<FocusOut>",
            self.on_max_total_file_chars_change,
        )

        self.max_total_file_chars_entry.bind(
            "<Return>",
            self.on_max_total_file_chars_change,
        )

    def build_path_section(self):
        self.manual_entry_frame = tk.Frame(self)

        self.manual_entry_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5,
        )

        self.path_entry = tk.Entry(
            self.manual_entry_frame,
            textvariable=self.path_var,
        )

        self.path_entry.pack(
            side=tk.LEFT,
            expand=True,
            fill=tk.X,
        )

        self.path_entry.bind(
            "<Return>",
            self.add_path,
        )

        tk.Button(
            self.manual_entry_frame,
            text="Add Path",
            command=self.add_path,
        ).pack(
            side=tk.RIGHT,
            padx=(5, 0),
        )

    def build_drag_drop_section(self):
        self.drag_drop_frame = tk.Frame(
            self,
            height=65,
            bg="light grey",
        )

        self.drag_drop_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5,
        )

        self.drag_drop_frame.pack_propagate(False)

        self.drag_drop_label = tk.Label(
            self.drag_drop_frame,
            text="Drag Files or Folders Here",
            bg="light grey",
        )

        self.drag_drop_label.pack(
            expand=True
        )

        # Register both widgets so dropping directly onto
        # the label also works.

        for widget in [
            self.drag_drop_frame,
            self.drag_drop_label,
        ]:
            widget.drop_target_register(
                DND_FILES
            )

            widget.dnd_bind(
                "<<Drop>>",
                self.drop,
            )

    def build_file_buttons(self):
        self.button_frame = tk.Frame(self)

        self.button_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5,
        )

        tk.Button(
            self.button_frame,
            text="Select File",
            command=self.select_file,
        ).pack(
            side=tk.LEFT
        )

        tk.Button(
            self.button_frame,
            text="Select Folder",
            command=self.select_folder,
        ).pack(
            side=tk.LEFT,
            padx=5,
        )

    def build_prompt_section(self):
        self.prompt_frame = ttk.Panedwindow(
            self,
            orient=tk.HORIZONTAL,
        )

        self.prompt_frame.pack(
            fill=tk.BOTH,
            expand=True,
            padx=10,
            pady=5,
        )

        self.file_controls_frame = tk.Frame(
            self.prompt_frame
        )

        self.prompt_controls_frame = tk.Frame(
            self.prompt_frame
        )

        self.prompt_frame.add(
            self.file_controls_frame,
            weight=1,
        )

        self.prompt_frame.add(
            self.prompt_controls_frame,
            weight=1,
        )

        self.build_file_controls()
        self.build_prompt_controls()

    def build_file_controls(self):
        # --------------------------------------------------------
        # Selection Buttons
        # --------------------------------------------------------

        self.selection_buttons_frame = tk.Frame(
            self.file_controls_frame
        )

        self.selection_buttons_frame.pack(
            fill=tk.X,
            pady=5,
        )

        buttons = [
            ("Select All", self.select_all),
            ("Deselect All", self.deselect_all),
            ("Remove Selected", self.remove_selected),
            ("Remove All", self.remove_all),
        ]

        for text, command in buttons:
            tk.Button(
                self.selection_buttons_frame,
                text=text,
                command=command,
            ).pack(
                side=tk.LEFT,
                padx=3,
            )

        # --------------------------------------------------------
        # Search
        # --------------------------------------------------------

        self.search_frame = tk.Frame(
            self.file_controls_frame
        )

        self.search_frame.pack(
            fill=tk.X,
            pady=5,
        )

        tk.Label(
            self.search_frame,
            text="Search:",
        ).pack(
            side=tk.LEFT,
            padx=5,
        )

        self.search_entry = tk.Entry(
            self.search_frame,
            textvariable=self.search_var,
        )

        self.search_entry.pack(
            side=tk.LEFT,
            fill=tk.X,
            expand=True,
            padx=(0, 10),
        )

        # --------------------------------------------------------
        # Scrollable File List
        # --------------------------------------------------------

        self.file_list_container = tk.Frame(
            self.file_controls_frame
        )

        self.file_list_container.pack(
            fill=tk.BOTH,
            expand=True,
        )

        self.file_list_canvas = tk.Canvas(
            self.file_list_container,
            borderwidth=0,
            highlightthickness=0,
        )

        self.file_list_frame = tk.Frame(
            self.file_list_canvas
        )

        self.file_list_scrollbar = tk.Scrollbar(
            self.file_list_container,
            orient=tk.VERTICAL,
            command=self.file_list_canvas.yview,
        )

        self.file_list_canvas.configure(
            yscrollcommand=self.file_list_scrollbar.set
        )

        self.file_list_scrollbar.pack(
            side=tk.RIGHT,
            fill=tk.Y,
        )

        self.file_list_canvas.pack(
            side=tk.LEFT,
            fill=tk.BOTH,
            expand=True,
        )

        self.file_list_window = (
            self.file_list_canvas.create_window(
                (0, 0),
                window=self.file_list_frame,
                anchor="nw",
            )
        )

        self.file_list_frame.bind(
            "<Configure>",
            self.on_frame_configure,
        )

        self.file_list_canvas.bind(
            "<Configure>",
            self.on_canvas_configure,
        )

    def build_prompt_controls(self):
        # --------------------------------------------------------
        # Update Button
        # --------------------------------------------------------

        tk.Button(
            self.prompt_controls_frame,
            text="Update Prompt",
            command=self.update_prompt,
        ).pack(
            side=tk.TOP,
            pady=5,
        )

        # --------------------------------------------------------
        # Prompt Display
        # --------------------------------------------------------

        tk.Label(
            self.prompt_controls_frame,
            text="Prompt:",
        ).pack(
            side=tk.TOP
        )

        self.text_display = scrolledtext.ScrolledText(
            self.prompt_controls_frame,
            state=tk.DISABLED,
            height=10,
            wrap=tk.WORD,
        )

        self.text_display.pack(
            fill=tk.BOTH,
            expand=True,
        )

        # --------------------------------------------------------
        # Clipboard Button
        # --------------------------------------------------------

        tk.Button(
            self.prompt_controls_frame,
            text="Copy to Clipboard",
            command=self.copy_to_clipboard,
        ).pack(
            side=tk.TOP,
            pady=5,
        )

        # --------------------------------------------------------
        # Statistics
        # --------------------------------------------------------

        self.stats_update_frame = tk.Frame(
            self.prompt_controls_frame
        )

        self.stats_update_frame.pack(
            fill=tk.X
        )

        self.file_selection_count_label = tk.Label(
            self.stats_update_frame,
            text="Selected Files: 0",
        )

        self.file_selection_count_label.pack(
            side=tk.LEFT,
            padx=5,
        )

        self.char_count_label = tk.Label(
            self.stats_update_frame,
            text="Characters: 0",
        )

        self.char_count_label.pack(
            side=tk.LEFT,
            padx=5,
        )

        self.word_count_label = tk.Label(
            self.stats_update_frame,
            text="Words: 0",
        )

        self.word_count_label.pack(
            side=tk.LEFT,
            padx=5,
        )

        self.update_timestamp_label = tk.Label(
            self.prompt_controls_frame,
            text="Last Update: N/A",
            anchor="w",
            justify=tk.LEFT,
        )

        self.update_timestamp_label.pack(
            fill=tk.X,
            padx=5,
            pady=5,
        )

    # ============================================================
    # Automatic State Saving
    # ============================================================

    def bind_state_events(self):
        for variable in [
            self.recursion_var,
            self.whitelist_var,
            self.max_total_file_chars_var,
            self.path_var,
        ]:
            variable.trace_add(
                "write",
                self.on_state_changed,
            )

        self.search_var.trace_add(
            "write",
            self.on_search_changed,
        )

        self.query_input.edit_modified(False)

        self.query_input.bind(
            "<<Modified>>",
            self.on_query_changed,
        )

    def on_state_changed(self, *args):
        self.save_state()

    def on_query_changed(self, event=None):
        if self.query_input.edit_modified():
            self.query_input.edit_modified(False)
            self.save_state()

    def on_search_changed(self, *args):
        self.filter_files()
        self.save_state()

    def save_state(self):
        """
        Ask the main application to automatically save all
        sessions using a debounced save operation.
        """
        if not self.loading_state:
            self.app.schedule_save()

    def get_state(self):
        """
        Serialize this session independently of other tabs.
        """
        return {
            "name": self.name,

            "whitelisted_extensions":
                self.get_whitelisted_extensions(),

            "whitelist_text":
                self.whitelist_var.get(),

            "recursive":
                self.recursion_var.get(),

            "max_total_file_chars":
                self.max_total_file_chars_var.get(),

            "manual_path":
                self.path_var.get(),

            "search":
                self.search_var.get(),

            "query":
                get_text(self.query_input),

            "last_query":
                self.last_query_text,

            "generated_prompt":
                get_text(self.text_display),

            "last_update": (
                self.last_update.isoformat()
                if self.last_update
                else None
            ),

            "files": [
                {
                    "path": path,
                    "selected": bool(
                        info.check_var.get()
                    ),
                }
                for path, info in self.file_entries.items()
            ],
        }

    def load_state(self, state):
        # --------------------------------------------------------
        # Settings
        # --------------------------------------------------------

        whitelist_text = state.get(
            "whitelist_text"
        )

        if whitelist_text is None:
            extensions = state.get(
                "whitelisted_extensions",
                DEFAULT_WHITELISTED_EXTENSIONS,
            )

            if not isinstance(extensions, list):
                extensions = DEFAULT_WHITELISTED_EXTENSIONS

            whitelist_text = ", ".join(
                str(ext) for ext in extensions
            )

        self.whitelist_var.set(
            whitelist_text
        )

        self.recursion_var.set(
            bool(state.get("recursive", False))
        )

        self.max_total_file_chars_var.set(
            str(
                state.get(
                    "max_total_file_chars",
                    "",
                ) or ""
            )
        )

        self.path_var.set(
            state.get("manual_path", "")
        )

        self.search_var.set(
            state.get("search", "")
        )

        # --------------------------------------------------------
        # Query
        # --------------------------------------------------------

        self.last_query_text = state.get(
            "last_query",
            "",
        )

        query = state.get(
            "query",
            self.last_query_text,
        )

        set_text(
            self.query_input,
            query,
        )

        # --------------------------------------------------------
        # Files
        # --------------------------------------------------------

        for file_state in state.get("files", []):
            path = file_state.get("path")

            if not path:
                continue

            selected = bool(
                file_state.get("selected", False)
            )

            # Restore previously saved files even if they
            # no longer match the whitelist or their drive
            # is temporarily disconnected.

            self.add_file(
                path,
                selected=selected,
                ignore_whitelist=True,
                refresh=False,
            )

        # --------------------------------------------------------
        # Generated Prompt
        # --------------------------------------------------------

        prompt_text = state.get(
            "generated_prompt",
            "",
        )

        self.set_prompt_text(prompt_text)

        # --------------------------------------------------------
        # Timestamp
        # --------------------------------------------------------

        saved_timestamp = state.get(
            "last_update"
        )

        if saved_timestamp:
            try:
                self.last_update = (
                    datetime.fromisoformat(
                        saved_timestamp
                    )
                )

            except (ValueError, TypeError):
                self.last_update = None

        self.filter_files()
        self.update_timestamp_label_text()

    # ============================================================
    # Session Empty Check
    # ============================================================

    def is_empty(self):
        """
        Determine whether this session can be closed without
        asking for confirmation.

        A session is empty when it has no files, query,
        generated prompt, or customized settings.

        A session name alone does not make it non-empty.
        """
        return not any([
            bool(self.file_entries),

            bool(
                get_text(self.query_input).strip()
            ),

            bool(
                get_text(self.text_display).strip()
            ),

            bool(
                self.last_query_text.strip()
            ),

            self.last_update is not None,

            bool(
                self.path_var.get().strip()
            ),

            bool(
                self.search_var.get().strip()
            ),

            self.recursion_var.get(),

            self.get_whitelisted_extensions()
            != DEFAULT_WHITELISTED_EXTENSIONS,

            self.max_total_file_chars_var.get().strip()
            not in ("", "0"),
        ])

    # ============================================================
    # Settings
    # ============================================================

    def get_whitelisted_extensions(self):
        return [
            ext.strip().lower().lstrip(".")
            for ext in self.whitelist_var.get().split(",")
            if ext.strip().lstrip(".")
        ]

    def on_max_total_file_chars_change(
        self,
        event=None,
    ):
        value = (
            self.max_total_file_chars_var.get().strip()
        )

        if not value:
            return

        try:
            parsed_value = int(value)

            if parsed_value < 0:
                raise ValueError

        except ValueError:
            logger.warning(
                "[%s] Invalid maximum character limit '%s'. "
                "Resetting to 0.",
                self.name,
                value,
            )

            self.max_total_file_chars_var.set("0")

        self.save_state()

    def get_max_total_file_chars(self):
        value = (
            self.max_total_file_chars_var.get().strip()
        )

        try:
            return max(0, int(value))

        except ValueError:
            return 0

    # ============================================================
    # File Selection
    # ============================================================

    def on_file_checkbox_toggled(self):
        self.update_file_selection_count()
        self.save_state()

    def update_file_selection_count(self):
        """
        Update both the selected file count and the filename
        appearance.

        Selected files have bold filenames.
        Unselected files have normal filenames.
        """
        count = 0

        for info in self.file_entries.values():
            selected = info.check_var.get()

            if selected:
                count += 1

            if info.filename_label is not None:
                desired_font = (
                    self.filename_bold_font
                    if selected
                    else self.filename_normal_font
                )

                # Avoid unnecessarily reconfiguring labels
                # whose font is already correct.

                if (
                    str(info.filename_label.cget("font"))
                    != str(desired_font)
                ):
                    info.filename_label.configure(
                        font=desired_font
                    )

        self.file_selection_count_label.config(
            text=f"Selected Files: {count}"
        )

    def matches_search(self, file_path):
        search_term = (
            self.search_var.get().strip().lower()
        )

        return search_term in file_path.lower()

    def select_all(self):
        """
        Select all files matching the search filter
        in this session only.
        """
        for info in self.file_entries.values():
            if self.matches_search(info.file_path):
                info.check_var.set(True)

        self.update_file_selection_count()
        self.save_state()

    def deselect_all(self):
        """
        Deselect all files matching the search filter
        in this session only.
        """
        for info in self.file_entries.values():
            if self.matches_search(info.file_path):
                info.check_var.set(False)

        self.update_file_selection_count()
        self.save_state()

    def remove_selected(self):
        """
        Remove checked files from this session only,
        including checked files hidden by the search filter.
        """
        selected_paths = [
            path
            for path, info in self.file_entries.items()
            if info.check_var.get()
        ]

        for path in selected_paths:
            self.remove_file(path)

        self.filter_files()
        self.save_state()

    def remove_all(self):
        """
        Remove all files matching the search filter
        in this session only.
        """
        paths_to_remove = [
            path
            for path in self.file_entries
            if self.matches_search(path)
        ]

        for path in paths_to_remove:
            self.remove_file(path)

        self.filter_files()
        self.save_state()

    def remove_file(self, path):
        info = self.file_entries.pop(
            path,
            None,
        )

        if info is not None:
            info.checkbox_frame.destroy()

    # ============================================================
    # File List Management
    # ============================================================

    def filter_files(self, event=None):
        for info in self.file_entries.values():
            info.checkbox_frame.pack_forget()

        for path in sorted(
            self.file_entries,
            key=str.lower,
        ):
            if self.matches_search(path):
                self.file_entries[
                    path
                ].checkbox_frame.pack(
                    anchor="w",
                    fill=tk.X,
                    pady=2,
                )

        self.update_file_selection_count()
        self.on_frame_configure()

    def add_file(
        self,
        file_path,
        selected=False,
        ignore_whitelist=False,
        refresh=True,
    ):
        file_path = os.path.normpath(
            file_path
        )

        if file_path in self.file_entries:
            return

        extension = (
            os.path.splitext(file_path)[1]
            .lower()
            .lstrip(".")
        )

        whitelist = (
            self.get_whitelisted_extensions()
        )

        if (
            not ignore_whitelist
            and whitelist
            and extension not in whitelist
        ):
            logger.info(
                "[%s] Skipping %s because extension '%s' "
                "is not whitelisted.",
                self.name,
                file_path,
                extension,
            )
            return

        file_info = FileInfo(
            master=self,
            file_path=file_path,
            selected=selected,
        )

        file_info.checkbox_frame = tk.Frame(
            self.file_list_frame
        )

        # --------------------------------------------------------
        # Checkbox
        # --------------------------------------------------------

        file_info.checkbox = tk.Checkbutton(
            file_info.checkbox_frame,
            variable=file_info.check_var,
            command=self.on_file_checkbox_toggled,
        )

        file_info.checkbox.pack(
            side=tk.LEFT,
            anchor="n",
        )

        # --------------------------------------------------------
        # Filename and Directory
        # --------------------------------------------------------

        labels_frame = tk.Frame(
            file_info.checkbox_frame
        )

        labels_frame.pack(
            side=tk.LEFT,
            fill=tk.X,
            expand=True,
        )

        filename = os.path.basename(
            file_info.censored_path
        )

        directory = os.path.dirname(
            file_info.censored_path
        )

        wraplength = max(
            100,
            self.file_list_canvas.winfo_width() - 45,
        )

        # Filename is bold only when selected.

        file_info.filename_label = tk.Label(
            labels_frame,
            text=filename,
            font=(
                self.filename_bold_font
                if selected
                else self.filename_normal_font
            ),
            anchor="w",
            justify=tk.LEFT,
            wraplength=wraplength,
            cursor="hand2",
        )

        file_info.filename_label.pack(
            fill=tk.X
        )

        # Smaller directory path underneath.

        file_info.directory_label = tk.Label(
            labels_frame,
            text=directory,
            font=self.directory_font,
            fg="#666666",
            anchor="w",
            justify=tk.LEFT,
            wraplength=wraplength,
            cursor="hand2",
        )

        file_info.directory_label.pack(
            fill=tk.X
        )

        # Clicking either label toggles the checkbox.

        for label in [
            file_info.filename_label,
            file_info.directory_label,
        ]:
            label.bind(
                "<Button-1>",
                lambda event, cb=file_info.checkbox:
                    cb.invoke(),
            )

        self.file_entries[file_path] = file_info

        # Register shortcuts for newly created file widgets.

        self.app.register_shortcut_widgets(
            file_info.checkbox_frame
        )

        if refresh:
            self.filter_files()
            self.save_state()

    def process_file_path(
        self,
        file_path,
        refresh=True,
    ):
        file_path = file_path.strip()

        if (
            len(file_path) >= 2
            and file_path[0] == file_path[-1]
            and file_path[0] in ['"', "'"]
        ):
            file_path = file_path[1:-1]

        if not file_path:
            return

        normalized_path = os.path.normpath(
            file_path
        )

        if normalized_path in self.file_entries:
            return

        if not os.path.exists(normalized_path):
            logger.warning(
                "[%s] Path does not exist: %s",
                self.name,
                normalized_path,
            )
            return

        if os.path.isdir(normalized_path):
            self.process_directory(
                normalized_path,
                refresh=False,
            )

        else:
            self.add_file(
                normalized_path,
                refresh=False,
            )

        if refresh:
            self.filter_files()
            self.save_state()

    def process_directory(
        self,
        dir_path,
        refresh=True,
    ):
        for root, dirs, files in os.walk(dir_path):
            for filename in files:
                file_path = os.path.normpath(
                    os.path.join(
                        root,
                        filename,
                    )
                )

                self.add_file(
                    file_path,
                    refresh=False,
                )

            if not self.recursion_var.get():
                break

        # Refresh only once after processing the directory.

        if refresh:
            self.filter_files()
            self.save_state()

    # ============================================================
    # Canvas / Scrolling
    # ============================================================

    def on_frame_configure(self, event=None):
        self.file_list_canvas.configure(
            scrollregion=(
                self.file_list_canvas.bbox("all")
                or (0, 0, 0, 0)
            )
        )

    def on_canvas_configure(self, event):
        self.file_list_canvas.itemconfigure(
            self.file_list_window,
            width=event.width,
        )

        wraplength = max(
            100,
            event.width - 45,
        )

        for info in self.file_entries.values():
            info.filename_label.configure(
                wraplength=wraplength
            )

            info.directory_label.configure(
                wraplength=wraplength
            )

    def on_mouse_wheel(self, event):
        if getattr(event, "num", None) == 4:
            units = -1

        elif getattr(event, "num", None) == 5:
            units = 1

        else:
            delta = getattr(event, "delta", 0)

            if not delta:
                return

            units = -int(delta / 120)

            if units == 0:
                units = -1 if delta > 0 else 1

        self.file_list_canvas.yview_scroll(
            units,
            "units",
        )

        return "break"

    # ============================================================
    # Path / Drag and Drop
    # ============================================================

    def add_path(self, event=None):
        path = self.path_var.get().strip()

        if path:
            self.process_file_path(path)
            self.path_var.set("")
            self.save_state()

    def select_file(self):
        file_paths = filedialog.askopenfilenames(
            parent=self.app
        )

        for file_path in file_paths:
            self.process_file_path(
                file_path,
                refresh=False,
            )

        if file_paths:
            self.filter_files()
            self.save_state()

    def select_folder(self):
        folder_path = filedialog.askdirectory(
            parent=self.app
        )

        if folder_path:
            self.process_file_path(
                folder_path
            )

    def drop(self, event):
        try:
            file_paths = self.tk.splitlist(
                event.data
            )

        except tk.TclError:
            logger.warning(
                "[%s] Could not parse dropped paths: %s",
                self.name,
                event.data,
            )
            return

        for file_path in file_paths:
            self.process_file_path(
                file_path,
                refresh=False,
            )

        self.filter_files()
        self.save_state()

    # ============================================================
    # Prompt Character Limiting
    # ============================================================

    @staticmethod
    def truncate_content(content, max_chars):
        """
        Keep the beginning and end of the content.

        The truncation separator does not count toward
        the file-content character budget.
        """
        if max_chars <= 0:
            return content

        if len(content) <= max_chars:
            return content

        start_chars = max_chars // 2
        end_chars = max_chars - start_chars

        return (
            content[:start_chars]
            + "\n\n...\n\n"
            + content[-end_chars:]
        )

    def allocate_file_character_limits(
        self,
        file_contents,
        total_limit,
    ):
        """
        Distribute the total file-content character budget
        as evenly as possible across readable files.

        Unused allocations from shorter files are
        redistributed among longer files.
        """
        if total_limit <= 0:
            return list(file_contents)

        allocations = [
            0 for _ in file_contents
        ]

        remaining_budget = total_limit

        remaining_indices = [
            index
            for index, (_, content) in enumerate(
                file_contents
            )
            if content
        ]

        while (
            remaining_indices
            and remaining_budget > 0
        ):
            share, remainder = divmod(
                remaining_budget,
                len(remaining_indices),
            )

            next_indices = []

            for position, index in enumerate(
                remaining_indices
            ):
                _, content = file_contents[index]

                requested = share + (
                    1 if position < remainder else 0
                )

                available = (
                    len(content) - allocations[index]
                )

                granted = min(
                    requested,
                    available,
                )

                allocations[index] += granted
                remaining_budget -= granted

                if allocations[index] < len(content):
                    next_indices.append(index)

            remaining_indices = next_indices

        result = []

        for index, (file_info, content) in enumerate(
            file_contents
        ):
            allocation = allocations[index]

            if allocation <= 0:
                truncated_content = ""

            else:
                truncated_content = (
                    self.truncate_content(
                        content,
                        allocation,
                    )
                )

            result.append(
                (
                    file_info,
                    truncated_content,
                )
            )

        return result

    # ============================================================
    # Prompt Generation
    # ============================================================

    def update_prompt(self):
        checked_files = [
            info
            for info in self.file_entries.values()
            if info.check_var.get()
        ]

        if not checked_files:
            logger.info(
                "[%s] No files selected.",
                self.name,
            )
            return

        query_text = get_text(
            self.query_input
        )

        prompt_parts = [
            query_text,
            "\n\n",
        ]

        missing_paths = []
        readable_files = []

        # --------------------------------------------------------
        # Read Selected Files
        # --------------------------------------------------------

        for file_info in checked_files:
            path = file_info.file_path

            if not os.path.exists(path):
                logger.warning(
                    "[%s] File missing, removing from list: %s",
                    self.name,
                    path,
                )

                missing_paths.append(path)
                continue

            try:
                with open(
                    path,
                    "r",
                    encoding="utf-8",
                ) as file:
                    content = file.read()

                readable_files.append(
                    (
                        file_info,
                        content,
                    )
                )

            except (OSError, UnicodeError) as e:
                logger.warning(
                    "[%s] Error reading file %s: %s",
                    self.name,
                    path,
                    e,
                )

        # --------------------------------------------------------
        # Remove Missing Files
        # --------------------------------------------------------

        for path in missing_paths:
            self.remove_file(path)

        self.filter_files()

        if not readable_files:
            logger.warning(
                "[%s] No selected files could be read.",
                self.name,
            )

            self.save_state()
            return

        # --------------------------------------------------------
        # Allocate Character Budget
        # --------------------------------------------------------

        max_total_file_chars = (
            self.get_max_total_file_chars()
        )

        allocated_files = (
            self.allocate_file_character_limits(
                readable_files,
                max_total_file_chars,
            )
        )

        # --------------------------------------------------------
        # Build Prompt
        # --------------------------------------------------------

        included_file_count = 0

        for file_info, content in allocated_files:
            if (
                max_total_file_chars > 0
                and not content
            ):
                logger.info(
                    "[%s] No character allocation for: %s",
                    self.name,
                    file_info.file_path,
                )

                continue

            prompt_parts.append(
                f"CONTENTS OF "
                f"{file_info.censored_path}:\n\n"
                f"{content}\n\n"
            )

            included_file_count += 1

        prompt_text = "".join(
            prompt_parts
        )

        # --------------------------------------------------------
        # Display Prompt
        # --------------------------------------------------------

        self.set_prompt_text(
            prompt_text
        )

        self.last_query_text = query_text

        self.last_update = (
            datetime.now().astimezone()
        )

        self.update_timestamp_label_text()

        logger.info(
            "[%s] Prompt updated. "
            "Included files: %d | Characters: %d | Words: %d",
            self.name,
            included_file_count,
            len(prompt_text),
            len(prompt_text.split()),
        )

        self.save_state()

    def set_prompt_text(self, prompt_text):
        self.text_display.config(
            state=tk.NORMAL
        )

        set_text(
            self.text_display,
            prompt_text,
        )

        self.text_display.config(
            state=tk.DISABLED
        )

        self.update_counts(
            prompt_text
        )

    # ============================================================
    # Timestamp
    # ============================================================

    def update_timestamp_label_text(self):
        """
        Called every second by the main application.

        Example:
            Last Update: 10:24:35 AM
            (3 minutes, 12 seconds ago)
        """
        if self.last_update is None:
            self.update_timestamp_label.config(
                text="Last Update: N/A"
            )
            return

        if self.last_update.tzinfo is not None:
            now = datetime.now().astimezone()

            displayed_timestamp = (
                self.last_update.astimezone()
            )

        else:
            now = datetime.now()
            displayed_timestamp = self.last_update

        elapsed_seconds = (
            now - self.last_update
        ).total_seconds()

        elapsed_text = format_elapsed_time(
            elapsed_seconds
        )

        formatted_time = (
            displayed_timestamp.strftime(
                "%I:%M:%S %p"
            ).lstrip("0")
        )

        self.update_timestamp_label.config(
            text=(
                f"Last Update: {formatted_time} "
                f"({elapsed_text} ago)"
            )
        )

    # ============================================================
    # Statistics / Clipboard
    # ============================================================

    def update_counts(self, text):
        self.char_count_label.config(
            text=f"Characters: {len(text):,}"
        )

        self.word_count_label.config(
            text=f"Words: {len(text.split()):,}"
        )

    def copy_to_clipboard(self):
        prompt_text = get_text(
            self.text_display
        )

        self.app.clipboard_clear()

        self.app.clipboard_append(
            prompt_text
        )

        logger.info(
            "[%s] Copied prompt to clipboard.",
            self.name,
        )


# ================================================================
# Main Application
# ================================================================

class LLMCodePromptBuilder(TkinterDnD.Tk):
    """
    Main application window.

    Responsible for:
        - Managing named session tabs
        - Automatically saving and restoring all sessions
        - Application-wide keyboard shortcuts
        - Routing mouse scrolling
        - Updating elapsed timestamps every second
    """

    def __init__(self):
        super().__init__()

        self.title(
            "LLM Code Prompt Builder"
        )

        self.geometry("1200x800")
        self.minsize(1000, 650)

        self.sessions = {}

        self.loading_state = True
        self.closing = False

        self.save_after_id = None
        self.timestamp_after_id = None

        self.shortcut_bindtag = (
            "LLMCodePromptBuilderShortcuts"
        )

        self.state_file_path = os.path.join(
            os.path.dirname(
                os.path.abspath(__file__)
            ),
            STATE_FILE_NAME,
        )

        # --------------------------------------------------------
        # Application Menu
        # --------------------------------------------------------

        self.build_menu_bar()

        # --------------------------------------------------------
        # Session Management Toolbar
        # --------------------------------------------------------

        self.session_toolbar = tk.Frame(self)

        self.session_toolbar.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5,
        )

        tk.Button(
            self.session_toolbar,
            text="+ New Session",
            command=self.create_session_dialog,
        ).pack(
            side=tk.LEFT,
            padx=(0, 5),
        )

        tk.Button(
            self.session_toolbar,
            text="Rename Session",
            command=self.rename_active_session,
        ).pack(
            side=tk.LEFT,
            padx=5,
        )

        tk.Button(
            self.session_toolbar,
            text="Close Session",
            command=self.close_active_session,
        ).pack(
            side=tk.LEFT,
            padx=5,
        )

        self.session_count_label = tk.Label(
            self.session_toolbar,
            text="Sessions: 0",
        )

        self.session_count_label.pack(
            side=tk.RIGHT,
            padx=10,
        )

        # --------------------------------------------------------
        # Status Bar
        # --------------------------------------------------------

        self.build_status_bar()

        # --------------------------------------------------------
        # Session Tabs
        # --------------------------------------------------------

        self.notebook = ttk.Notebook(self)

        self.notebook.pack(
            fill=tk.BOTH,
            expand=True,
            padx=5,
            pady=(0, 5),
        )

        self.notebook.bind(
            "<<NotebookTabChanged>>",
            self.on_tab_changed,
        )

        # Do not use notebook.enable_traversal().
        # Custom keyboard bindings handle tab cycling.

        # --------------------------------------------------------
        # Keyboard Shortcuts
        # --------------------------------------------------------

        self.bind_keyboard_shortcuts()

        # --------------------------------------------------------
        # Restore Application State
        # --------------------------------------------------------

        self.load_state()

        if not self.sessions:
            self.create_session(
                name="Default"
            )

        self.loading_state = False

        self.update_session_count()
        self.on_tab_changed()

        # --------------------------------------------------------
        # Automatically Save Window Geometry
        # --------------------------------------------------------

        self.bind(
            "<Configure>",
            self.on_window_configure,
            add="+",
        )

        # --------------------------------------------------------
        # Mouse Scrolling
        # --------------------------------------------------------

        self.bind_all(
            "<MouseWheel>",
            self.on_mouse_wheel,
            add="+",
        )

        self.bind_all(
            "<Button-4>",
            self.on_mouse_wheel,
            add="+",
        )

        self.bind_all(
            "<Button-5>",
            self.on_mouse_wheel,
            add="+",
        )

        # --------------------------------------------------------
        # Timestamp Timer
        # --------------------------------------------------------

        self.update_all_timestamps()

        # --------------------------------------------------------
        # Window Closing
        # --------------------------------------------------------

        self.protocol(
            "WM_DELETE_WINDOW",
            self.on_close,
        )

        # Automatically save newly initialized or migrated
        # state, even if the user has not changed anything.

        self.schedule_save()

    # ============================================================
    # Application Menu
    # ============================================================

    def build_menu_bar(self):
        """
        Build a native menu bar displaying keyboard shortcuts
        alongside their corresponding actions.
        """
        self.menu_bar = tk.Menu(self)

        # --------------------------------------------------------
        # Session Menu
        # --------------------------------------------------------

        self.session_menu = tk.Menu(
            self.menu_bar,
            tearoff=False,
        )

        self.session_menu.add_command(
            label="New Session",
            accelerator="Ctrl+T",
            command=self.create_session_dialog,
        )

        self.session_menu.add_command(
            label="Rename Session",
            accelerator="F2",
            command=self.rename_active_session,
        )

        self.session_menu.add_command(
            label="Close Session",
            accelerator="Ctrl+W",
            command=self.close_active_session,
        )

        self.session_menu.add_separator()

        self.session_menu.add_command(
            label="Next Session",
            accelerator="Ctrl+Tab",
            command=lambda: self.cycle_session(1),
        )

        self.session_menu.add_command(
            label="Previous Session",
            accelerator="Ctrl+Shift+Tab",
            command=lambda: self.cycle_session(-1),
        )

        self.session_menu.add_separator()

        self.session_menu.add_command(
            label="Exit",
            command=self.on_close,
        )

        self.menu_bar.add_cascade(
            label="Session",
            menu=self.session_menu,
        )

        # --------------------------------------------------------
        # Prompt Menu
        # --------------------------------------------------------

        self.prompt_menu = tk.Menu(
            self.menu_bar,
            tearoff=False,
        )

        self.prompt_menu.add_command(
            label="Update Prompt",
            accelerator="Ctrl+R",
            command=self.update_active_prompt,
        )

        self.prompt_menu.add_command(
            label="Copy to Clipboard",
            command=self.copy_active_prompt,
        )

        self.menu_bar.add_cascade(
            label="Prompt",
            menu=self.prompt_menu,
        )

        # --------------------------------------------------------
        # Help Menu
        # --------------------------------------------------------

        self.help_menu = tk.Menu(
            self.menu_bar,
            tearoff=False,
        )

        self.help_menu.add_command(
            label="Keyboard Shortcuts",
            accelerator="F1",
            command=self.show_keyboard_shortcuts,
        )

        self.menu_bar.add_cascade(
            label="Help",
            menu=self.help_menu,
        )

        self.config(
            menu=self.menu_bar
        )

    # ============================================================
    # Status Bar
    # ============================================================

    def build_status_bar(self):
        self.status_bar = ttk.Frame(self)

        self.status_bar.pack(
            side=tk.BOTTOM,
            fill=tk.X,
            padx=5,
            pady=(0, 5),
        )

        ttk.Separator(
            self.status_bar,
            orient=tk.HORIZONTAL,
        ).pack(
            fill=tk.X,
            pady=(0, 5),
        )

        ttk.Label(
            self.status_bar,
            text=(
                "Ctrl+Tab: Next session"
                "    |    "
                "Ctrl+Shift+Tab: Previous session"
                "    |    "
                "F1: Keyboard shortcuts"
            ),
            foreground="#666666",
        ).pack(
            side=tk.LEFT,
            padx=5,
        )

        self.autosave_status_label = ttk.Label(
            self.status_bar,
            text="Auto-save enabled",
            foreground="#666666",
        )

        self.autosave_status_label.pack(
            side=tk.RIGHT,
            padx=5,
        )

    # ============================================================
    # Keyboard Shortcuts
    # ============================================================

    def bind_keyboard_shortcuts(self):
        """
        Register application-wide keyboard shortcuts.

        A dedicated bind tag allows shortcuts to execute
        before default Text and Entry widget bindings.
        """
        shortcuts = {
            "<Control-Tab>":
                self.on_next_session_shortcut,

            "<Control-Shift-Tab>":
                self.on_previous_session_shortcut,

            "<Control-t>":
                self.on_new_session_shortcut,

            "<Control-w>":
                self.on_close_session_shortcut,

            "<Control-r>":
                self.on_update_prompt_shortcut,

            "<F2>":
                self.on_rename_session_shortcut,

            "<F1>":
                self.on_shortcut_help,
        }

        for sequence, callback in shortcuts.items():
            self.bind_class(
                self.shortcut_bindtag,
                sequence,
                callback,
            )

        # Some Linux environments report Shift+Tab
        # using the ISO_Left_Tab keysym.

        try:
            self.bind_class(
                self.shortcut_bindtag,
                "<Control-ISO_Left_Tab>",
                self.on_previous_session_shortcut,
            )

        except tk.TclError:
            pass

        # Register all currently existing widgets.

        self.register_shortcut_widgets(self)

        # Also register widgets that are mapped later.

        self.bind(
            "<Map>",
            self.on_shortcut_widget_mapped,
            add="+",
        )

    def register_shortcut_widgets(self, widget):
        """
        Recursively register widgets for application shortcuts.

        Dialog windows are excluded so shortcuts do not
        interfere with naming or confirmation dialogs.
        """
        if widget.winfo_toplevel() is not self:
            return

        tags = widget.bindtags()

        if self.shortcut_bindtag not in tags:
            widget.bindtags(
                (self.shortcut_bindtag,) + tags
            )

        for child in widget.winfo_children():
            self.register_shortcut_widgets(
                child
            )

    def on_shortcut_widget_mapped(self, event):
        widget = event.widget

        if widget.winfo_toplevel() is not self:
            return

        tags = widget.bindtags()

        if self.shortcut_bindtag not in tags:
            widget.bindtags(
                (self.shortcut_bindtag,) + tags
            )

    def on_next_session_shortcut(self, event=None):
        self.cycle_session(1)
        return "break"

    def on_previous_session_shortcut(self, event=None):
        self.cycle_session(-1)
        return "break"

    def on_new_session_shortcut(self, event=None):
        self.create_session_dialog()
        return "break"

    def on_close_session_shortcut(self, event=None):
        self.close_active_session()
        return "break"

    def on_update_prompt_shortcut(self, event=None):
        self.update_active_prompt()
        return "break"

    def on_rename_session_shortcut(self, event=None):
        self.rename_active_session()
        return "break"

    def on_shortcut_help(self, event=None):
        self.show_keyboard_shortcuts()
        return "break"

    def show_keyboard_shortcuts(self):
        """
        Display a reference window containing all shortcuts.
        """
        messagebox.showinfo(
            "Keyboard Shortcuts",
            (
                "SESSION MANAGEMENT\n"
                "\n"
                "Ctrl + T    New session\n"
                "Ctrl + W    Close session\n"
                "F2          Rename session\n"
                "\n"
                "SESSION NAVIGATION\n"
                "\n"
                "Ctrl + Tab          Next session\n"
                "Ctrl + Shift + Tab  Previous session\n"
                "\n"
                "PROMPT\n"
                "\n"
                "Ctrl + R    Update prompt\n"
                "\n"
                "HELP\n"
                "\n"
                "F1          Keyboard shortcuts\n"
                "\n"
                "All sessions are automatically saved."
            ),
            parent=self,
        )

    def update_active_prompt(self):
        """
        Update only the currently active session's prompt.
        """
        session = self.get_active_session()

        if session is not None:
            session.update_prompt()

    def copy_active_prompt(self):
        """
        Copy only the currently active session's prompt.
        """
        session = self.get_active_session()

        if session is not None:
            session.copy_to_clipboard()

    # ============================================================
    # Session Navigation
    # ============================================================

    def cycle_session(self, direction):
        """
        Cycle through session tabs in either direction.

        direction:
            1  = next session
            -1 = previous session

        Navigation wraps around at either end.
        """
        tabs = self.notebook.tabs()

        if len(tabs) <= 1:
            return

        current_tab = self.notebook.select()

        if current_tab not in tabs:
            self.notebook.select(tabs[0])

        else:
            current_index = tabs.index(
                current_tab
            )

            next_index = (
                current_index + direction
            ) % len(tabs)

            self.notebook.select(
                tabs[next_index]
            )

        # Move keyboard focus to the newly active session.

        session = self.get_active_session()

        if session is not None:
            session.query_input.focus_set()

        self.schedule_save()

    # ============================================================
    # Session Management
    # ============================================================

    def get_active_session(self):
        selected_tab = self.notebook.select()

        if not selected_tab:
            return None

        return self.sessions.get(
            selected_tab
        )

    def get_session_names(self):
        return [
            session.name
            for session in self.sessions.values()
        ]

    def get_unique_session_name(
        self,
        base_name="Session",
    ):
        existing_names = {
            name.casefold()
            for name in self.get_session_names()
        }

        if base_name.casefold() not in existing_names:
            return base_name

        index = 2

        while True:
            candidate = f"{base_name} {index}"

            if candidate.casefold() not in existing_names:
                return candidate

            index += 1

    def create_session(
        self,
        name,
        state=None,
        select=True,
    ):
        name = self.get_unique_session_name(
            name.strip() or "Session"
        )

        session = PromptBuilderSession(
            parent=self.notebook,
            app=self,
            name=name,
            state=state,
        )

        self.notebook.add(
            session,
            text=name,
        )

        tab_id = str(session)

        self.sessions[tab_id] = session

        # Register shortcuts for every widget in the
        # newly created session.

        self.register_shortcut_widgets(
            session
        )

        if select:
            self.notebook.select(
                session
            )

            if not self.loading_state:
                session.query_input.focus_set()

        self.update_session_count()
        self.schedule_save()

        logger.info(
            "Created session: %s",
            name,
        )

        return session

    def create_session_dialog(self):
        suggested_name = (
            self.get_unique_session_name(
                "Session"
            )
        )

        name = simpledialog.askstring(
            "New Session",
            "Enter a name for the new session:",
            initialvalue=suggested_name,
            parent=self,
        )

        if name is None:
            return

        name = name.strip()

        if not name:
            return

        if name.casefold() in {
            existing.casefold()
            for existing in self.get_session_names()
        }:
            messagebox.showwarning(
                "Duplicate Session Name",
                f"A session named '{name}' already exists.",
                parent=self,
            )
            return

        self.create_session(
            name=name
        )

    def rename_active_session(self):
        session = self.get_active_session()

        if session is None:
            return

        new_name = simpledialog.askstring(
            "Rename Session",
            "Enter a new name:",
            initialvalue=session.name,
            parent=self,
        )

        if new_name is None:
            return

        new_name = new_name.strip()

        if not new_name:
            return

        if new_name == session.name:
            return

        existing_names = {
            other.name.casefold()
            for other in self.sessions.values()
            if other is not session
        }

        if new_name.casefold() in existing_names:
            messagebox.showwarning(
                "Duplicate Session Name",
                f"A session named '{new_name}' already exists.",
                parent=self,
            )
            return

        old_name = session.name
        session.name = new_name

        self.notebook.tab(
            session,
            text=new_name,
        )

        self.on_tab_changed()
        self.schedule_save()

        logger.info(
            "Renamed session '%s' to '%s'.",
            old_name,
            new_name,
        )

    def close_active_session(self):
        session = self.get_active_session()

        if session is None:
            return

        # Empty sessions can be closed immediately.
        # Non-empty sessions require confirmation.

        if not session.is_empty():
            confirmed = messagebox.askyesno(
                "Close Session",
                (
                    f"Close session '{session.name}'?\n\n"
                    "This will permanently remove the session "
                    "and its saved settings, query, file list, "
                    "and generated prompt.\n\n"
                    "The actual source files will not be deleted."
                ),
                parent=self,
                default=messagebox.NO,
            )

            if not confirmed:
                return

        tab_id = str(session)
        session_name = session.name

        tabs = self.notebook.tabs()
        closed_index = tabs.index(tab_id)

        self.notebook.forget(
            session
        )

        self.sessions.pop(
            tab_id,
            None,
        )

        session.destroy()

        # Always keep at least one session available.

        if not self.sessions:
            self.create_session(
                name="Default"
            )

        else:
            # Select the next tab, or the previous tab
            # if the last tab was closed.

            remaining_tabs = self.notebook.tabs()

            next_index = min(
                closed_index,
                len(remaining_tabs) - 1,
            )

            self.notebook.select(
                remaining_tabs[next_index]
            )

            active_session = self.get_active_session()

            if active_session is not None:
                active_session.query_input.focus_set()

        self.update_session_count()
        self.on_tab_changed()

        # Save immediately after removing a session.

        self.save_state()

        logger.info(
            "Closed session: %s",
            session_name,
        )

    def on_tab_changed(self, event=None):
        session = self.get_active_session()

        if session:
            self.title(
                f"LLM Code Prompt Builder - {session.name}"
            )

            session.update_timestamp_label_text()

        else:
            self.title(
                "LLM Code Prompt Builder"
            )

        self.schedule_save()

    def update_session_count(self):
        self.session_count_label.config(
            text=f"Sessions: {len(self.sessions)}"
        )

    # ============================================================
    # Automatic Window Geometry Saving
    # ============================================================

    def on_window_configure(self, event):
        """
        Automatically save when the application window
        is moved or resized.
        """
        if event.widget is self:
            self.schedule_save()

    # ============================================================
    # State Saving
    # ============================================================

    def schedule_save(self):
        """
        Debounced automatic saving.

        For example, typing ten characters quickly results
        in one save instead of ten separate disk writes.
        """
        if self.loading_state or self.closing:
            return

        if self.save_after_id is not None:
            self.after_cancel(
                self.save_after_id
            )

        self.autosave_status_label.configure(
            text="Unsaved changes...",
            foreground="#996600",
        )

        self.save_after_id = self.after(
            AUTO_SAVE_DELAY_MS,
            self.save_state,
        )

    def save_state(self):
        if self.save_after_id is not None:
            self.after_cancel(
                self.save_after_id
            )

            self.save_after_id = None

        temporary_path = (
            self.state_file_path + ".tmp"
        )

        try:
            active_session = (
                self.get_active_session()
            )

            # Notebook order is used rather than dictionary
            # order so the saved order matches the visible tabs.

            ordered_sessions = []

            for tab_id in self.notebook.tabs():
                session = self.sessions.get(
                    tab_id
                )

                if session:
                    ordered_sessions.append(
                        session.get_state()
                    )

            state = {
                "version": STATE_VERSION,

                "window_geometry":
                    self.geometry(),

                "active_session": (
                    active_session.name
                    if active_session
                    else None
                ),

                "sessions": ordered_sessions,
            }

            # Write to a temporary file first, then replace
            # the existing state file.
            #
            # This reduces the chance of corrupting saved
            # state if the application is interrupted.

            with open(
                temporary_path,
                "w",
                encoding="utf-8",
            ) as file:
                json.dump(
                    state,
                    file,
                    indent=2,
                    ensure_ascii=False,
                )

            os.replace(
                temporary_path,
                self.state_file_path,
            )

            self.autosave_status_label.configure(
                text="All changes saved",
                foreground="#38761d",
            )

            logger.debug(
                "Saved %d session(s).",
                len(ordered_sessions),
            )

            return True

        except Exception as e:
            logger.exception(
                "Failed to save application state: %s",
                e,
            )

            self.autosave_status_label.configure(
                text="Auto-save failed",
                foreground="#cc0000",
            )

            try:
                if os.path.exists(temporary_path):
                    os.remove(temporary_path)

            except OSError:
                pass

            return False

    # ============================================================
    # State Loading / Migration
    # ============================================================

    def load_state(self):
        if not os.path.exists(
            self.state_file_path
        ):
            return

        try:
            with open(
                self.state_file_path,
                "r",
                encoding="utf-8",
            ) as file:
                state = json.load(file)

            if not isinstance(state, dict):
                raise ValueError(
                    "State must be a JSON object."
                )

        except Exception as e:
            logger.exception(
                "Failed to load application state: %s",
                e,
            )

            # Preserve an unreadable state file instead of
            # immediately overwriting it with an empty session.

            backup_path = (
                self.state_file_path
                + ".invalid."
                + datetime.now().strftime(
                    "%Y%m%d_%H%M%S"
                )
            )

            try:
                os.replace(
                    self.state_file_path,
                    backup_path,
                )

                messagebox.showwarning(
                    "State Loading Failed",
                    (
                        "The saved state could not be loaded.\n\n"
                        "The original file was preserved at:\n"
                        f"{backup_path}"
                    ),
                    parent=self,
                )

            except OSError:
                logger.exception(
                    "Failed to preserve invalid state file."
                )

                # Avoid opening an empty application that
                # could overwrite the unreadable state.

                raise

            return

        # --------------------------------------------------------
        # Migrate Original Single-Session State
        # --------------------------------------------------------

        if "sessions" not in state:
            logger.info(
                "Migrating original single-session state."
            )

            self.create_session(
                name="Default",
                state=state,
            )

            return

        # --------------------------------------------------------
        # Restore Window Geometry
        # --------------------------------------------------------

        geometry = state.get(
            "window_geometry"
        )

        if geometry:
            try:
                self.geometry(geometry)

            except tk.TclError:
                logger.warning(
                    "Invalid saved window geometry: %s",
                    geometry,
                )

        # --------------------------------------------------------
        # Restore Sessions
        # --------------------------------------------------------

        for session_state in state.get(
            "sessions",
            [],
        ):
            if not isinstance(session_state, dict):
                continue

            name = session_state.get(
                "name",
                "Session",
            )

            self.create_session(
                name=name,
                state=session_state,
                select=False,
            )

        # --------------------------------------------------------
        # Restore Active Session
        # --------------------------------------------------------

        active_session_name = state.get(
            "active_session"
        )

        for session in self.sessions.values():
            if session.name == active_session_name:
                self.notebook.select(
                    session
                )
                break

        logger.info(
            "Restored %d session(s).",
            len(self.sessions),
        )

    # ============================================================
    # Timestamp Timer
    # ============================================================

    def update_all_timestamps(self):
        """
        One shared timer updates every session.

        Timestamps are calculated from the actual saved
        datetime rather than incrementing a counter.

        This also accounts for time elapsed while the
        application was closed.
        """
        self.timestamp_after_id = None

        if self.closing:
            return

        for session in self.sessions.values():
            session.update_timestamp_label_text()

        self.timestamp_after_id = self.after(
            TIMESTAMP_UPDATE_INTERVAL_MS,
            self.update_all_timestamps,
        )

    # ============================================================
    # Mouse Scrolling
    # ============================================================

    def on_mouse_wheel(self, event):
        """
        Scroll the active session's file list only when
        the mouse is actually over that file list.

        Scrolling over the query or generated prompt
        retains the Text widget's normal behavior.
        """
        session = self.get_active_session()

        if session is None:
            return

        widget = event.widget

        while widget is not None:
            if widget in [
                session.file_list_canvas,
                session.file_list_frame,
                session.file_list_container,
            ]:
                return session.on_mouse_wheel(
                    event
                )

            widget = getattr(
                widget,
                "master",
                None,
            )

    # ============================================================
    # Application Closing
    # ============================================================

    def on_close(self):
        # Save synchronously before destroying the widgets.

        saved = self.save_state()

        if not saved:
            confirmed = messagebox.askyesno(
                "State Saving Failed",
                (
                    "The application could not save its state.\n\n"
                    "Close anyway?"
                ),
                parent=self,
                default=messagebox.NO,
            )

            if not confirmed:
                return

        self.closing = True

        if self.save_after_id is not None:
            self.after_cancel(
                self.save_after_id
            )

            self.save_after_id = None

        if self.timestamp_after_id is not None:
            self.after_cancel(
                self.timestamp_after_id
            )

            self.timestamp_after_id = None

        self.destroy()


# ================================================================
# Entry Point
# ================================================================

if __name__ == "__main__":
    app = LLMCodePromptBuilder()
    app.mainloop()
