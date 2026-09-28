import tkinter as tk
from tkinter import filedialog, scrolledtext, Checkbutton, Label, Frame, Canvas, Scrollbar, Entry
from tkinterdnd2 import DND_FILES, TkinterDnD
from datetime import datetime
import os
import logging
import json
from Loggers import configure_console_logger


configure_console_logger()
logger = logging.getLogger(__name__)


class FileInfo:
    def __init__(self, file_path):
        self.file_path = file_path
        self.check_var = tk.BooleanVar()
        self.censored_path = self.censor_username(file_path)

    @staticmethod
    def censor_username(path):
        parts = path.split('\\')
        if 'Users' in parts and len(parts) > parts.index('Users') + 1:
            parts[parts.index('Users') + 1] = 'MyUsername'
        return '\\'.join(parts)


class LLMCodePromptBuilder(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()

        self.title("LLM Code Prompt Builder")
        self.geometry("1200x750")
        self.resizable(False, False)

        self.last_update = "N/A"
        self.file_entries = {}

        # Track the query used in the last successful Update Prompt.
        self.last_query_text = ""

        # Where to store state.
        self.state_file_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "llm_code_prompt_builder_state.json"
        )

        # ============================================================
        # Query Section
        # ============================================================

        self.query_frame = tk.Frame(self)
        self.query_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5
        )

        self.query_label = tk.Label(
            self.query_frame,
            text="Query:"
        )
        self.query_label.pack(side=tk.LEFT)

        self.query_input = scrolledtext.ScrolledText(
            self.query_frame,
            height=5
        )
        self.query_input.pack(
            side=tk.LEFT,
            expand=True,
            fill=tk.X
        )

        # Separator
        self.add_separator()

        # ============================================================
        # File / Folder Options
        # ============================================================

        self.options_frame = tk.Frame(self)
        self.options_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5
        )

        self.recursion_var = tk.BooleanVar(value=False)

        self.recursion_checkbox = Checkbutton(
            self.options_frame,
            text="Recursively Add Files in Subfolders",
            variable=self.recursion_var
        )
        self.recursion_checkbox.pack(side=tk.LEFT)

        # ------------------------------------------------------------
        # Whitelisted Extensions
        # ------------------------------------------------------------

        self.whitelisted_extensions = [
            'py',
            'cs',
            'cpp',
            'json'
        ]

        self.whitelist_label = tk.Label(
            self.options_frame,
            text="Whitelisted Extensions:"
        )
        self.whitelist_label.pack(
            side=tk.LEFT,
            padx=(10, 0)
        )

        self.whitelist_entry = tk.Entry(
            self.options_frame
        )
        self.whitelist_entry.pack(
            side=tk.LEFT,
            fill=tk.X,
            expand=True,
            padx=(0, 10)
        )

        self.whitelist_entry.insert(
            0,
            ', '.join(self.whitelisted_extensions)
        )

        self.whitelist_entry.bind(
            "<FocusOut>",
            self.on_whitelist_change
        )

        self.whitelist_entry.bind(
            "<Return>",
            self.on_whitelist_change
        )

        # ------------------------------------------------------------
        # Maximum Total File Characters
        # ------------------------------------------------------------

        self.max_total_file_chars_label = tk.Label(
            self.options_frame,
            text="Max Total File Chars:"
        )
        self.max_total_file_chars_label.pack(
            side=tk.LEFT,
            padx=(5, 5)
        )

        self.max_total_file_chars_entry = tk.Entry(
            self.options_frame,
            width=10
        )
        self.max_total_file_chars_entry.pack(
            side=tk.LEFT
        )

        self.max_total_file_chars_entry.bind(
            "<FocusOut>",
            self.on_max_total_file_chars_change
        )

        self.max_total_file_chars_entry.bind(
            "<Return>",
            self.on_max_total_file_chars_change
        )

        # ============================================================
        # Manual Path Entry
        # ============================================================

        self.manual_entry_frame = tk.Frame(self)
        self.manual_entry_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5
        )

        self.path_entry = tk.Entry(
            self.manual_entry_frame
        )
        self.path_entry.pack(
            side=tk.LEFT,
            expand=True,
            fill=tk.X
        )

        self.path_entry.bind(
            '<Return>',
            self.add_path
        )

        self.add_path_button = tk.Button(
            self.manual_entry_frame,
            text="Add Path",
            command=self.add_path
        )
        self.add_path_button.pack(
            side=tk.RIGHT
        )

        # ============================================================
        # Drag and Drop Area
        # ============================================================

        self.drag_drop_frame = tk.Frame(
            self,
            height=100,
            width=1000,
            bg='light grey'
        )
        self.drag_drop_frame.pack(
            side=tk.TOP,
            padx=10,
            pady=10
        )
        self.drag_drop_frame.pack_propagate(False)

        self.drag_drop_label = tk.Label(
            self.drag_drop_frame,
            text="Drag Files or Folders Here",
            bg='light grey'
        )
        self.drag_drop_label.pack(expand=True)

        self.drag_drop_frame.drop_target_register(
            DND_FILES
        )

        self.drag_drop_frame.dnd_bind(
            '<<Drop>>',
            self.drop
        )

        # ============================================================
        # File / Folder Selection Buttons
        # ============================================================

        self.button_frame = tk.Frame(self)
        self.button_frame.pack(
            side=tk.TOP,
            fill=tk.X,
            padx=10,
            pady=5
        )

        self.file_button = tk.Button(
            self.button_frame,
            text="Select File",
            command=self.select_file
        )
        self.file_button.pack(side=tk.LEFT)

        self.folder_button = tk.Button(
            self.button_frame,
            text="Select Folder",
            command=self.select_folder
        )
        self.folder_button.pack(
            side=tk.LEFT,
            padx=5
        )

        # Separator
        self.add_separator()

        # ============================================================
        # Prompt Section
        # ============================================================

        self.prompt_frame = tk.Frame(self)
        self.prompt_frame.pack(
            fill=tk.BOTH,
            pady=5,
            expand=True
        )

        # ============================================================
        # Left: File Controls
        # ============================================================

        self.file_controls_frame = tk.Frame(
            self.prompt_frame
        )
        self.file_controls_frame.pack(
            side=tk.LEFT,
            fill=tk.BOTH,
            expand=True,
            padx=10
        )

        # ------------------------------------------------------------
        # Selection Buttons
        # ------------------------------------------------------------

        self.selection_buttons_frame = tk.Frame(
            self.file_controls_frame
        )
        self.selection_buttons_frame.pack(
            fill=tk.X,
            pady=5
        )

        self.select_all_button = tk.Button(
            self.selection_buttons_frame,
            text="Select All",
            command=self.select_all
        )
        self.select_all_button.pack(
            side=tk.LEFT,
            padx=10
        )

        self.deselect_all_button = tk.Button(
            self.selection_buttons_frame,
            text="Deselect All",
            command=self.deselect_all
        )
        self.deselect_all_button.pack(
            side=tk.LEFT
        )

        self.remove_selected_button = tk.Button(
            self.selection_buttons_frame,
            text="Remove Selected",
            command=self.remove_selected
        )
        self.remove_selected_button.pack(
            side=tk.LEFT,
            padx=5
        )

        self.remove_all_button = tk.Button(
            self.selection_buttons_frame,
            text="Remove All",
            command=self.remove_all
        )
        self.remove_all_button.pack(
            side=tk.LEFT,
            padx=5
        )

        # ------------------------------------------------------------
        # Search Box
        # ------------------------------------------------------------

        self.search_frame = tk.Frame(
            self.file_controls_frame
        )
        self.search_frame.pack(
            fill=tk.X,
            pady=5
        )

        self.search_label = tk.Label(
            self.search_frame,
            text="Search:"
        )
        self.search_label.pack(
            side=tk.LEFT,
            padx=5
        )

        self.search_entry = tk.Entry(
            self.search_frame,
            width=50
        )
        self.search_entry.pack(
            side=tk.LEFT,
            fill=tk.X,
            padx=(0, 10)
        )

        self.search_entry.bind(
            "<KeyRelease>",
            self.filter_files
        )

        # ------------------------------------------------------------
        # File List
        # ------------------------------------------------------------

        self.file_list_container = tk.Frame(
            self.file_controls_frame
        )
        self.file_list_container.pack(
            side="left",
            fill="both",
            expand=True
        )

        self.file_list_canvas = Canvas(
            self.file_list_container,
            borderwidth=0
        )

        self.file_list_frame = Frame(
            self.file_list_canvas
        )

        self.file_list_scrollbar = Scrollbar(
            self.file_list_container,
            orient="vertical",
            command=self.file_list_canvas.yview
        )

        self.file_list_canvas.configure(
            yscrollcommand=self.file_list_scrollbar.set
        )

        self.file_list_scrollbar.pack(
            side="right",
            fill="y"
        )

        self.file_list_canvas.pack(
            side="left",
            fill="both",
            expand=True
        )

        self.file_list_canvas.create_window(
            (0, 0),
            window=self.file_list_frame,
            anchor="nw"
        )

        self.file_list_frame.bind(
            "<Configure>",
            self.on_frame_configure
        )

        # ============================================================
        # Right: Prompt Controls
        # ============================================================

        self.prompt_controls_frame = tk.Frame(
            self.prompt_frame
        )
        self.prompt_controls_frame.pack(
            side=tk.RIGHT,
            fill=tk.BOTH,
            expand=True,
            padx=10
        )

        # ------------------------------------------------------------
        # Update Button
        # ------------------------------------------------------------

        self.button_center_frame = tk.Frame(
            self.prompt_controls_frame
        )
        self.button_center_frame.pack(
            side=tk.TOP,
            pady=0,
            anchor='n'
        )

        self.update_button = tk.Button(
            self.button_center_frame,
            text="Update Prompt",
            command=self.update_prompt
        )
        self.update_button.pack(
            side=tk.TOP,
            pady=5
        )

        # ------------------------------------------------------------
        # Prompt Display
        # ------------------------------------------------------------

        self.text_display_frame = tk.Frame(
            self.prompt_controls_frame
        )
        self.text_display_frame.pack(
            fill=tk.BOTH,
            expand=False,
            pady=0
        )

        self.text_display_label = tk.Label(
            self.text_display_frame,
            text="Prompt:"
        )
        self.text_display_label.pack()

        self.text_display = scrolledtext.ScrolledText(
            self.text_display_frame,
            state='disabled',
            height=10
        )
        self.text_display.pack(
            fill=tk.BOTH,
            expand=True
        )

        # ------------------------------------------------------------
        # Clipboard Button
        # ------------------------------------------------------------

        self.clipboard_button = tk.Button(
            self.prompt_controls_frame,
            text="Copy to Clipboard",
            command=self.copy_to_clipboard
        )
        self.clipboard_button.pack(
            side=tk.TOP,
            pady=5
        )

        # ------------------------------------------------------------
        # Statistics
        # ------------------------------------------------------------

        self.stats_update_frame = tk.Frame(
            self.prompt_controls_frame
        )
        self.stats_update_frame.pack(
            fill=tk.X
        )

        self.file_selection_count_label = tk.Label(
            self.stats_update_frame,
            text="Selected Files: 0"
        )
        self.file_selection_count_label.pack(
            side=tk.LEFT,
            padx=10
        )

        self.char_count_label = tk.Label(
            self.stats_update_frame,
            text="Characters: 0"
        )
        self.char_count_label.pack(
            side=tk.LEFT,
            padx=10
        )

        self.word_count_label = tk.Label(
            self.stats_update_frame,
            text="Words: 0"
        )
        self.word_count_label.pack(
            side=tk.LEFT,
            padx=10
        )

        self.update_timestamp_label = tk.Label(
            self.stats_update_frame,
            text="Latest Update: N/A"
        )
        self.update_timestamp_label.pack(
            side=tk.RIGHT,
            padx=10
        )

        # ============================================================
        # Mouse Scrolling
        # ============================================================

        self.file_list_canvas.bind_all(
            "<MouseWheel>",
            self.on_mouse_wheel
        )

        self.file_list_canvas.bind_all(
            "<Button-4>",
            self.on_mouse_wheel
        )

        self.file_list_canvas.bind_all(
            "<Button-5>",
            self.on_mouse_wheel
        )

        # ============================================================
        # Load / Save State
        # ============================================================

        self.load_state()

        self.protocol(
            "WM_DELETE_WINDOW",
            self.on_close
        )

    # ================================================================
    # State Management
    # ================================================================

    def on_close(self):
        self.save_state()
        self.destroy()

    def on_whitelist_change(self, event=None):
        whitelist_input = self.whitelist_entry.get().strip()

        self.whitelisted_extensions = [
            ext.strip().lower()
            for ext in whitelist_input.split(',')
            if ext.strip()
        ]

        self.save_state()

    def on_max_total_file_chars_change(self, event=None):
        """
        Validate and save the maximum total file-character setting.

        Blank and 0 both mean unlimited.
        """
        value = self.max_total_file_chars_entry.get().strip()

        if value == "":
            self.save_state()
            return

        try:
            parsed_value = int(value)

            if parsed_value < 0:
                raise ValueError

        except ValueError:
            logger.warning(
                "[LLMCodePromptBuilder] Invalid maximum total "
                "file-character limit '%s'. Resetting to 0.",
                value
            )

            self.max_total_file_chars_entry.delete(
                0,
                tk.END
            )

            self.max_total_file_chars_entry.insert(
                0,
                "0"
            )

        self.save_state()

    def get_max_total_file_chars(self):
        """
        Return the configured maximum total number of characters
        available for file contents.

        Returns:
            0 if unlimited/disabled.
            A positive integer if a limit is configured.
        """
        value = self.max_total_file_chars_entry.get().strip()

        if value == "":
            return 0

        try:
            parsed_value = int(value)
        except ValueError:
            logger.warning(
                "[LLMCodePromptBuilder] Invalid maximum total "
                "file-character limit '%s'. Treating as unlimited.",
                value
            )
            return 0

        if parsed_value <= 0:
            return 0

        return parsed_value

    def save_state(self):
        """
        Save application state to JSON.
        """
        try:
            state = {
                "whitelisted_extensions": self.whitelisted_extensions,

                "files": [
                    {
                        "path": path,
                        "selected": bool(
                            info.check_var.get()
                        )
                    }
                    for path, info in self.file_entries.items()
                ],

                "last_query": self.last_query_text,

                "max_total_file_chars":
                    self.max_total_file_chars_entry.get().strip(),
            }

            with open(
                self.state_file_path,
                "w",
                encoding="utf-8"
            ) as f:
                json.dump(
                    state,
                    f,
                    indent=2
                )

        except Exception as e:
            logger.warning(
                "[LLMCodePromptBuilder] Failed to save state: %s",
                e
            )

    def load_state(self):
        """
        Load state from JSON and restore:
        - whitelist
        - maximum total file-character limit
        - file list
        - last query
        """
        if not os.path.exists(self.state_file_path):
            return

        try:
            with open(
                self.state_file_path,
                "r",
                encoding="utf-8"
            ) as f:
                state = json.load(f)

        except Exception as e:
            logger.warning(
                "[LLMCodePromptBuilder] Failed to load state: %s",
                e
            )
            return

        # ------------------------------------------------------------
        # Restore whitelist
        # ------------------------------------------------------------

        exts = state.get(
            "whitelisted_extensions"
        )

        if isinstance(exts, list):
            self.whitelisted_extensions = [
                str(x).strip().lower()
                for x in exts
                if str(x).strip()
            ]

            self.whitelist_entry.delete(
                0,
                tk.END
            )

            self.whitelist_entry.insert(
                0,
                ", ".join(
                    self.whitelisted_extensions
                )
            )

        # ------------------------------------------------------------
        # Restore maximum total file-character limit
        # ------------------------------------------------------------

        max_total_file_chars = state.get(
            "max_total_file_chars"
        )

        if max_total_file_chars is not None:
            self.max_total_file_chars_entry.delete(
                0,
                tk.END
            )

            self.max_total_file_chars_entry.insert(
                0,
                str(max_total_file_chars)
            )

        # ------------------------------------------------------------
        # Restore last query
        # ------------------------------------------------------------

        last_query = state.get(
            "last_query"
        )

        if isinstance(
            last_query,
            str
        ) and last_query.strip():

            self.last_query_text = last_query

            self.query_input.delete(
                "1.0",
                tk.END
            )

            self.query_input.insert(
                "1.0",
                last_query
            )

        # ------------------------------------------------------------
        # Restore files
        # ------------------------------------------------------------

        for file_state in state.get(
            "files",
            []
        ):
            path = file_state.get(
                "path"
            )

            selected = bool(
                file_state.get(
                    "selected"
                )
            )

            if not path:
                continue

            if not os.path.exists(path):
                continue

            self.add_file(path)

            info = self.file_entries.get(
                path
            )

            if info:
                info.check_var.set(
                    selected
                )

        self.filter_files()
        self.update_file_selection_count()

    # ================================================================
    # File Selection
    # ================================================================

    def on_file_checkbox_toggled(self, file_info):
        self.update_file_selection_count()
        self.save_state()

    def update_file_selection_count(self):
        count = sum(
            file_info.check_var.get()
            for file_info in self.file_entries.values()
        )

        self.file_selection_count_label.config(
            text=f"Selected Files: {count}"
        )

    def select_all(self):
        search_term = self.search_entry.get().lower()

        for file_info in self.file_entries.values():
            if search_term in file_info.file_path.lower():
                file_info.check_var.set(True)

        self.update_file_selection_count()
        self.save_state()

    def deselect_all(self):
        search_term = self.search_entry.get().lower()

        for file_info in self.file_entries.values():
            if search_term in file_info.file_path.lower():
                file_info.check_var.set(False)

        self.update_file_selection_count()
        self.save_state()

    # ================================================================
    # Mouse Scrolling
    # ================================================================

    def on_mouse_wheel(self, event):
        if event.num == 4:
            self.file_list_canvas.yview_scroll(
                -1,
                "units"
            )

        elif event.num == 5:
            self.file_list_canvas.yview_scroll(
                1,
                "units"
            )

        else:
            self.file_list_canvas.yview_scroll(
                -1 * int(event.delta / 120),
                "units"
            )

    # ================================================================
    # File List Management
    # ================================================================

    def add_separator(self):
        separator = tk.Frame(
            self,
            height=2,
            bd=1,
            relief=tk.SUNKEN
        )

        separator.pack(
            fill=tk.X,
            padx=5,
            pady=10
        )

    def process_file_path(self, file_path):
        whitelist_input = self.whitelist_entry.get().strip()

        self.whitelisted_extensions = [
            ext.strip().lower()
            for ext in whitelist_input.split(',')
            if ext.strip()
        ]

        if (
            file_path.startswith('"')
            and file_path.endswith('"')
        ) or (
            file_path.startswith("'")
            and file_path.endswith("'")
        ):
            file_path = file_path[1:-1]

        normalized_path = os.path.normpath(
            file_path
        )

        if normalized_path in self.file_entries:
            return

        if not os.path.exists(normalized_path):
            return

        if os.path.isdir(normalized_path):
            self.process_directory(
                normalized_path
            )
        else:
            self.add_file(
                normalized_path
            )

    def filter_files(self, event=None):
        search_term = self.search_entry.get().lower()

        for file_info in self.file_entries.values():
            file_info.checkbox_frame.pack_forget()

        sorted_paths = sorted(
            self.file_entries.keys()
        )

        for path in sorted_paths:
            file_info = self.file_entries[path]

            if search_term in file_info.file_path.lower():
                file_info.checkbox_frame.pack(
                    anchor='w',
                    fill='x'
                )

        self.update_file_selection_count()

    def add_file(self, file_path):
        whitelist_input = self.whitelist_entry.get().strip()

        self.whitelisted_extensions = [
            ext.strip().lower()
            for ext in whitelist_input.split(',')
            if ext.strip()
        ]

        extension = os.path.splitext(
            file_path
        )[1].lower().lstrip('.')

        if (
            self.whitelisted_extensions
            and extension not in self.whitelisted_extensions
        ):
            logger.info(
                "Skipping %s due to extension '%s' "
                "not in whitelist.",
                file_path,
                extension
            )
            return

        if file_path not in self.file_entries:
            file_info = FileInfo(
                file_path
            )

            file_info.checkbox_frame = Frame(
                self.file_list_frame
            )

            file_info.checkbox = Checkbutton(
                file_info.checkbox_frame,
                variable=file_info.check_var,
                command=lambda fi=file_info:
                    self.on_file_checkbox_toggled(fi)
            )

            file_info.checkbox.pack(
                side=tk.LEFT
            )

            file_info.label = Label(
                file_info.checkbox_frame,
                text=file_info.censored_path,
                wraplength=400,
                justify='left'
            )

            file_info.label.pack(
                side=tk.LEFT
            )

            file_info.label.bind(
                "<Button-1>",
                lambda e, cb=file_info.checkbox:
                    cb.invoke()
            )

            self.file_entries[file_path] = file_info

            self.filter_files()
            self.update_file_selection_count()
            self.save_state()

    def process_directory(self, dir_path):
        for root, dirs, files in os.walk(dir_path):
            for file_name in files:
                file_path = os.path.join(
                    root,
                    file_name
                )

                normalized_path = os.path.normpath(
                    file_path
                )

                if normalized_path not in self.file_entries:
                    self.add_file(
                        normalized_path
                    )

            if not self.recursion_var.get():
                break

    def remove_selected(self):
        selected_files = [
            path
            for path, info in self.file_entries.items()
            if info.check_var.get()
        ]

        for path in selected_files:
            self.file_entries[
                path
            ].checkbox_frame.destroy()

            del self.file_entries[path]

        self.filter_files()
        self.update_file_selection_count()
        self.save_state()

    def remove_all(self):
        search_term = self.search_entry.get().lower()

        to_remove = [
            path
            for path, info in self.file_entries.items()
            if search_term in path.lower()
        ]

        for path in to_remove:
            self.file_entries[
                path
            ].checkbox_frame.destroy()

            del self.file_entries[path]

        self.update_file_selection_count()
        self.save_state()

    def on_frame_configure(self, event=None):
        self.file_list_canvas.configure(
            scrollregion=self.file_list_canvas.bbox("all")
        )

    # ================================================================
    # Path / Drag and Drop
    # ================================================================

    def add_path(self, event=None):
        path = self.path_entry.get().strip()

        if path:
            self.process_file_path(path)

            self.path_entry.delete(
                0,
                tk.END
            )

            self.save_state()

    def select_file(self):
        file_path = filedialog.askopenfilename()

        if file_path:
            self.process_file_path(
                file_path
            )

            self.save_state()

    def select_folder(self):
        folder_path = filedialog.askdirectory()

        if folder_path:
            self.process_file_path(
                folder_path
            )

            self.save_state()

    def drop(self, event):
        file_paths = self.parse_file_paths(
            event.data
        )

        for file_path in file_paths:
            self.process_file_path(
                file_path
            )

        self.save_state()

    @staticmethod
    def parse_file_paths(data_string):
        file_paths = []

        if (
            '{' in data_string
            and '}' in data_string
        ):
            current_path = ''
            inside_braces = False

            for char in data_string:
                if char == '{':
                    inside_braces = True
                    current_path = ''

                elif char == '}':
                    inside_braces = False
                    file_paths.append(
                        current_path.strip()
                    )

                elif inside_braces:
                    current_path += char

        else:
            file_paths = data_string.split()

        return file_paths

    # ================================================================
    # Prompt Character Limiting
    # ================================================================

    @staticmethod
    def truncate_content(
        content,
        max_chars
    ):
        """
        Truncate content while keeping both the beginning and end.

        The "..." separator does NOT count toward max_chars.

        Example:

            max_chars = 20

            10 characters from the beginning
            ...
            10 characters from the end

        If content is already <= max_chars, it is returned unchanged.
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
        total_limit
    ):
        """
        Distribute the TOTAL file-content character budget across
        all files.

        If there are 5 files and the limit is 1000, the initial
        allocation is:

            1000 / 5 = 200 characters per file.

        If one of those files only contains 100 characters, it uses
        those 100 characters and the remaining 100 characters are
        redistributed among the remaining files.

        Args:
            file_contents:
                List of (FileInfo, content) tuples.

            total_limit:
                Maximum TOTAL number of file-content characters.

        Returns:
            List of (FileInfo, truncated_content) tuples.
        """
        if total_limit <= 0:
            return [
                (file_info, content)
                for file_info, content in file_contents
            ]

        remaining_budget = total_limit
        remaining_files = list(
            file_contents
        )

        result = []

        while remaining_files:
            files_left = len(
                remaining_files
            )

            # Divide the remaining budget equally between all
            # remaining files.
            allocation = remaining_budget // files_left

            # Ensure we always make progress if there are more files
            # than remaining characters.
            if allocation <= 0:
                allocation = 1

            file_info, content = remaining_files.pop(
                0
            )

            actual_chars = min(
                len(content),
                allocation
            )

            truncated_content = self.truncate_content(
                content,
                actual_chars
            )

            result.append(
                (
                    file_info,
                    truncated_content
                )
            )

            # Only the actual file characters used count against
            # the total budget.
            remaining_budget -= actual_chars

            if remaining_budget <= 0:
                # The remaining files cannot receive any file content.
                for remaining_file_info, remaining_content in remaining_files:
                    result.append(
                        (
                            remaining_file_info,
                            ""
                        )
                    )

                break

        return result

    # ================================================================
    # Prompt Generation
    # ================================================================

    def update_prompt(self):
        # Reload whitelist.
        whitelist_input = self.whitelist_entry.get().strip()

        self.whitelisted_extensions = [
            ext.strip().lower()
            for ext in whitelist_input.split(',')
            if ext.strip()
        ]

        # Get all checked files.
        checked_files = [
            file_info
            for file_info in self.file_entries.values()
            if file_info.check_var.get()
        ]

        if len(checked_files) == 0:
            return

        # Record the query text used for this prompt.
        self.last_query_text = self.query_input.get(
            "1.0",
            tk.END
        ).rstrip("\n")

        prompt_text = (
            self.last_query_text
            + "\n\n"
        )

        missing_paths = []

        # ------------------------------------------------------------
        # First read all files.
        #
        # We need to do this before generating the prompt because the
        # total character budget needs to be distributed across the
        # files that can actually be read.
        # ------------------------------------------------------------

        readable_files = []

        for path, file_info in list(
            self.file_entries.items()
        ):
            if not file_info.check_var.get():
                continue

            # File no longer exists.
            if not os.path.exists(
                file_info.file_path
            ):
                logger.warning(
                    "[LLMCodePromptBuilder] File missing, "
                    "removing from list: %s",
                    file_info.file_path
                )

                missing_paths.append(
                    path
                )

                continue

            # Try reading the file.
            try:
                with open(
                    file_info.file_path,
                    'r',
                    encoding='utf-8'
                ) as file:
                    content = file.read()

                readable_files.append(
                    (
                        file_info,
                        content
                    )
                )

            except OSError as e:
                logger.warning(
                    "[LLMCodePromptBuilder] Error reading file "
                    "%s: %s",
                    file_info.file_path,
                    e
                )

        # ------------------------------------------------------------
        # Remove missing files.
        # ------------------------------------------------------------

        for path in missing_paths:
            file_info = self.file_entries[path]

            file_info.checkbox_frame.destroy()

            del self.file_entries[path]

        if missing_paths:
            self.save_state()

        # ------------------------------------------------------------
        # Get the TOTAL file-content character budget.
        # ------------------------------------------------------------

        max_total_file_chars = (
            self.get_max_total_file_chars()
        )

        # ------------------------------------------------------------
        # Distribute the TOTAL character budget across files.
        # ------------------------------------------------------------

        allocated_files = (
            self.allocate_file_character_limits(
                readable_files,
                max_total_file_chars
            )
        )

        # ------------------------------------------------------------
        # Add files to the generated prompt.
        # ------------------------------------------------------------

        for file_info, content in allocated_files:

            # If the total character budget was exhausted before
            # reaching this file, don't add an empty file section.
            if (
                max_total_file_chars > 0
                and not content
            ):
                logger.info(
                    "[LLMCodePromptBuilder] Total character limit "
                    "exhausted before file could be included: %s",
                    file_info.file_path
                )

                continue

            prompt_text += (
                f"CONTENTS OF "
                f"{file_info.censored_path}:\n\n"
                f"{content}\n"
            )

        # ------------------------------------------------------------
        # Refresh file list / counts.
        # ------------------------------------------------------------

        self.filter_files()
        self.update_file_selection_count()

        # ------------------------------------------------------------
        # Display prompt.
        # ------------------------------------------------------------

        self.text_display.config(
            state='normal'
        )

        self.text_display.delete(
            1.0,
            tk.END
        )

        self.text_display.insert(
            tk.INSERT,
            prompt_text
        )

        self.text_display.config(
            state='disabled'
        )

        # ------------------------------------------------------------
        # Update statistics.
        # ------------------------------------------------------------

        self.update_counts(
            prompt_text
        )

        self.last_update = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        self.update_timestamp_label.config(
            text=f"Latest Update: {self.last_update}"
        )

        # Save state.
        self.save_state()

    # ================================================================
    # Prompt Statistics / Clipboard
    # ================================================================

    def update_counts(self, text):
        char_count = len(text)
        word_count = len(text.split())

        self.char_count_label.config(
            text=f"Characters: {char_count}"
        )

        self.word_count_label.config(
            text=f"Words: {word_count}"
        )

    def copy_to_clipboard(self):
        self.clipboard_clear()

        self.clipboard_append(
            self.text_display.get(
                1.0,
                tk.END
            )
        )


if __name__ == "__main__":
    app = LLMCodePromptBuilder()
    app.mainloop()