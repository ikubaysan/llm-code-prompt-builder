import os
import sqlite3
import logging
import queue
import threading
from datetime import datetime
import tkinter as tk
from tkinter import (
    ttk,
    filedialog,
    scrolledtext,
    simpledialog,
    messagebox,
    font,
)
import subprocess
from tkinterdnd2 import TkinterDnD, DND_FILES
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from Loggers import configure_console_logger
from pathspec import GitIgnoreSpec

configure_console_logger()
logger = logging.getLogger(__name__)

DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    'directory_prompt_builder.sqlite3',
)

TREE_SCROLL_SPEED = 3
PROMPT_SCROLL_SPEED = 3

THEMES = {
    'light': dict(
        background='#F0F0F0',
        foreground='#202020',
        input_background='#FFFFFF',
        button_background='#E1E1E1',
        hover_background='#D5D5D5',
        border='#B0B0B0',
        selection_background='#0078D4',
        selection_foreground='#FFFFFF',
        checkbox_background='#FFFFFF',
        checkbox_border='#808080',
        checkbox_checked='#0078D4',
        checkbox_mark='#FFFFFF',
    ),
    'dark': dict(
        background='#202020',
        foreground='#E0E0E0',
        input_background='#292929',
        button_background='#353535',
        hover_background='#454545',
        border='#505050',
        selection_background='#264F78',
        selection_foreground='#FFFFFF',
        checkbox_background='#292929',
        checkbox_border='#909090',
        checkbox_checked='#0078D4',
        checkbox_mark='#FFFFFF',
    ),
}


def format_size(size):
    if size is None:
        return ''

    if size < 1024:
        return f'{size:,} B'

    for unit in ('KB', 'MB', 'GB', 'TB', 'PB'):
        size /= 1024

        if size < 1024 or unit == 'PB':
            return f'{size:,.1f} {unit}'


def bind_fast_scroll(widget, speed):
    remainder = 0

    def scroll(event):
        nonlocal remainder

        if getattr(event, 'num', None) in (4, 5):
            units = -speed if event.num == 4 else speed
        else:
            remainder += -event.delta * speed / 120
            units = int(remainder)
            remainder -= units

        if units:
            widget.yview_scroll(units, 'units')

        return 'break'

    for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
        widget.bind(sequence, scroll)


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def inside(path, parent):
    try:
        return os.path.commonpath([path, parent]) == parent
    except ValueError:
        return False


def censor(path):
    parts = path.split(os.sep)

    for i, part in enumerate(parts[:-1]):
        if part.lower() == 'users':
            parts[i + 1] = 'MyUsername'
            break

    return os.sep.join(parts)


def content(widget):
    return widget.get('1.0', 'end-1c')


def load_gitignore(directory, errors):
    path = os.path.join(directory, '.gitignore')

    if not os.path.isfile(path) or os.path.islink(path):
        return None

    try:
        with open(
            path,
            encoding='utf-8-sig',
            errors='surrogateescape',
        ) as f:
            return GitIgnoreSpec.from_lines(f)

    except Exception as exc:
        errors.append(f'Unable to parse {path}: {exc}')
        return None


def is_gitignored(path, is_directory, ignore_specs):
    ignored = False

    for base, spec in ignore_specs:
        relative = os.path.relpath(path, base).replace(os.sep, '/')

        if is_directory:
            relative += '/'

        result = spec.check_file(relative)

        if result.include is not None:
            ignored = result.include

    return ignored


def scan(root):
    nodes = {root: True}
    sizes = {}
    errors = []
    stack = [(root, ())]
    ignored_count = 0

    while stack:
        directory, inherited = stack.pop()

        local = load_gitignore(directory, errors)

        specs = (
            inherited + ((directory, local),)
            if local is not None
            else inherited
        )

        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        if (
                            entry.name == '.git'
                            or entry.is_symlink()
                            or getattr(
                                os.path,
                                'isjunction',
                                lambda p: False,
                            )(entry.path)
                        ):
                            continue

                        is_directory = entry.is_dir(
                            follow_symlinks=False
                        )

                        if is_gitignored(
                            entry.path,
                            is_directory,
                            specs,
                        ):
                            ignored_count += 1
                            continue

                        path = norm(entry.path)

                        if is_directory:
                            nodes[path] = True
                            stack.append((entry.path, specs))

                        elif entry.is_file(follow_symlinks=False):
                            nodes[path] = False
                            sizes[path] = entry.stat(
                                follow_symlinks=False
                            ).st_size

                    except OSError as exc:
                        errors.append(str(exc))

        except OSError as exc:
            errors.append(str(exc))

    logger.debug(
        'Indexed %s | Nodes: %s | Ignored entries: %s',
        root,
        len(nodes),
        ignored_count,
    )

    return nodes, sizes, errors


class ChangeHandler(FileSystemEventHandler):
    def __init__(self, events, key):
        self.events = events
        self.key = key

    def on_any_event(self, event):
        if (
            event.event_type in ('created', 'deleted', 'moved')
            or (
                event.event_type == 'modified'
                and not event.is_directory
            )
        ):
            self.events.put(('change', self.key))


class Session(ttk.Frame):
    def __init__(self, app, record):
        super().__init__(app.tabs)

        self.app = app

        (
            self.sid,
            self.name,
            query,
            limit,
            search,
            manual,
            prompt,
            stamp,
        ) = record

        self.roots = {}
        self.rules = {}
        self.expanded = set()
        self.nodes = {}
        self.sizes = {}
        self.items = {}
        self.reverse = {}
        self.states = {}
        self.directory_children = {}
        self.selected_cache = set()

        # The first highlighted item controls range selection
        # and multi-item checkbox operations.
        self.selection_anchor = None

        # Preserve the order in which items were highlighted.
        self.highlight_order = []

        self.search_job = None
        self.search_term = ''
        self.visible = {}
        self.labels = {}
        self.pending = {}
        self.generation = 0
        self.last_update = stamp
        self.dead = False
        self.save_job = None

        self.limit = tk.StringVar(value=limit)
        self.search = tk.StringVar(value=search)
        self.manual = tk.StringVar(value=manual)

        self.build(query, prompt)

        for rid, path in app.db.execute(
            'SELECT id,path FROM roots '
            'WHERE session_id=? ORDER BY id',
            (self.sid,),
        ):
            self.roots[rid] = path

            self.rules[rid] = dict(
                app.db.execute(
                    'SELECT path,checked FROM rules WHERE root_id=?',
                    (rid,),
                )
            )

            self.expanded.update(
                (rid, p)
                for (p,) in app.db.execute(
                    'SELECT path FROM expanded WHERE root_id=?',
                    (rid,),
                )
            )

            self.start_root(rid)

        self.render()

        for var in (self.limit, self.manual):
            var.trace_add('write', self.schedule_save)

        self.search.trace_add('write', self.search_changed)

        self.query.bind('<<Modified>>', self.query_changed)
        self.query.edit_modified(False)

    def open_in_explorer(self, path):
        """
        Open Windows File Explorer with the specified
        file or folder highlighted.
        """
        path = os.path.normpath(os.path.abspath(path))

        if not os.path.exists(path):
            messagebox.showwarning(
                'Path Not Found',
                f'The following path no longer exists:\n\n{path}',
                parent=self.app,
            )
            return

        try:
            subprocess.Popen([
                'explorer.exe',
                '/select,',
                path,
            ])

            logger.debug(
                'Opening in Windows File Explorer: %s',
                path,
            )

        except OSError as exc:
            logger.exception(
                'Unable to open Windows File Explorer: %s',
                path,
            )

            messagebox.showerror(
                'Unable to Open File Explorer',
                str(exc),
                parent=self.app,
            )

    def create_checkbox_images(self):
        colors = self.app.colors
        self.checkbox_images = {}

        for state in range(3):
            image = tk.PhotoImage(
                master=self,
                width=16,
                height=16,
            )

            image.put(
                colors['checkbox_border'],
                to=(1, 1, 15, 15),
            )

            image.put(
                colors['checkbox_background'],
                to=(2, 2, 14, 14),
            )

            if state in (1, 2):
                image.put(
                    colors['checkbox_checked'],
                    to=(1, 1, 15, 15),
                )

            if state == 1:
                for x, y in [
                    (4, 7),
                    (5, 8),
                    (6, 9),
                    (7, 8),
                    (8, 7),
                    (9, 6),
                    (10, 5),
                    (11, 4),
                ]:
                    image.put(
                        colors['checkbox_mark'],
                        to=(x, y, x + 2, y + 2),
                    )

            elif state == 2:
                image.put(
                    colors['checkbox_mark'],
                    to=(4, 7, 12, 9),
                )

            self.checkbox_images[state] = image

    def apply_theme(self):
        self.app.apply_classic_widget_theme(self)

        old_images = self.checkbox_images

        self.create_checkbox_images()

        for key, iid in self.items.items():
            self.tree.item(
                iid,
                image=self.checkbox_images[
                    self.states.get(key, 0)
                ],
            )

    def build(self, query, prompt):
        top = ttk.Frame(self, padding=8)
        top.pack(fill='x')

        ttk.Label(top, text='Query:').pack(anchor='w')

        self.query = scrolledtext.ScrolledText(
            top,
            height=5,
            wrap='word',
        )

        self.query.pack(fill='x')
        self.query.insert('1.0', query)

        row = ttk.Frame(top)
        row.pack(fill='x', pady=4)

        ttk.Label(
            row,
            text='Max Total File Chars:',
        ).pack(side='left')

        ttk.Entry(
            row,
            textvariable=self.limit,
            width=12,
        ).pack(side='left', padx=5)

        entry = ttk.Entry(
            row,
            textvariable=self.manual,
        )

        entry.pack(
            side='left',
            fill='x',
            expand=True,
        )

        entry.bind(
            '<Return>',
            lambda e: self.add_manual(),
        )

        ttk.Button(
            row,
            text='Add Path',
            command=self.add_manual,
        ).pack(side='left')

        drop = ttk.Label(
            top,
            text='Drag Files or Folders Here',
            anchor='center',
            relief='groove',
            padding=15,
        )

        drop.pack(fill='x', pady=4)
        drop.drop_target_register(DND_FILES)

        drop.dnd_bind(
            '<<Drop>>',
            lambda e: self.add_paths(
                self.tk.splitlist(e.data)
            ),
        )

        row = ttk.Frame(top)
        row.pack(fill='x')

        for label, cmd in [
            ('Select File', self.choose_files),
            ('Select Folder', self.choose_folder),
            ('Remove Root', self.remove_root),
            ('Refresh', self.refresh_all),
        ]:
            ttk.Button(
                row,
                text=label,
                command=cmd,
            ).pack(side='left', padx=2)

        pane = self.pane = ttk.Panedwindow(
            self,
            orient='horizontal',
        )

        pane.pack(
            fill='both',
            expand=True,
            padx=8,
            pady=5,
        )

        left = ttk.Frame(pane)
        right = ttk.Frame(pane)

        pane.add(left, weight=1)
        pane.add(right, weight=1)

        self.pane_dragging = False

        pane.bind(
            '<Map>',
            self.pane_mapped,
            add='+',
        )

        pane.bind(
            '<Configure>',
            self.pane_resized,
            add='+',
        )

        pane.bind(
            '<ButtonPress-1>',
            self.pane_press,
            add='+',
        )

        pane.bind(
            '<ButtonRelease-1>',
            self.pane_release,
            add='+',
        )

        row = ttk.Frame(left)
        row.pack(fill='x')

        ttk.Button(
            row,
            text='Select All',
            command=lambda: self.select_all(True),
        ).pack(side='left')

        ttk.Button(
            row,
            text='Deselect All',
            command=lambda: self.select_all(False),
        ).pack(side='left')

        ttk.Label(
            row,
            text='Search:',
        ).pack(side='left', padx=4)

        ttk.Entry(
            row,
            textvariable=self.search,
        ).pack(
            side='left',
            fill='x',
            expand=True,
        )

        treebox = ttk.Frame(left)
        treebox.pack(fill='both', expand=True)

        # Extended selection allows multiple highlighted rows.
        self.tree = ttk.Treeview(
            treebox,
            show='tree headings',
            columns=('size',),
            selectmode='extended',
        )

        self.create_checkbox_images()

        self.tree.heading(
            '#0',
            text='Name',
            anchor='w',
        )

        self.tree.heading(
            'size',
            text='Size',
            anchor='e',
        )

        self.tree.column(
            'size',
            width=100,
            minwidth=80,
            stretch=False,
            anchor='e',
        )

        bind_fast_scroll(
            self.tree,
            TREE_SCROLL_SPEED,
        )

        y = ttk.Scrollbar(
            treebox,
            orient='vertical',
            command=self.tree.yview,
        )

        x = ttk.Scrollbar(
            treebox,
            orient='horizontal',
            command=self.tree.xview,
        )

        self.tree.configure(
            yscrollcommand=y.set,
            xscrollcommand=x.set,
        )

        self.tree.grid(
            row=0,
            column=0,
            sticky='nsew',
        )

        y.grid(
            row=0,
            column=1,
            sticky='ns',
        )

        x.grid(
            row=1,
            column=0,
            sticky='ew',
        )

        treebox.rowconfigure(0, weight=1)
        treebox.columnconfigure(0, weight=1)

        self.normal = font.nametofont(
            'TkDefaultFont'
        ).copy()

        self.bold = self.normal.copy()
        self.bold.configure(weight='bold')

        self.tree.column(
            '#0',
            width=360,
            minwidth=200,
            stretch=True,
        )

        self.tree.tag_configure(
            'normal',
            font=self.normal,
        )

        self.tree.tag_configure(
            'bold',
            font=self.bold,
        )

        # Mouse selection bindings.
        self.tree.bind(
            '<Button-1>',
            self.tree_selection_click,
        )

        self.tree.bind(
            '<Shift-Button-1>',
            self.tree_shift_click,
        )

        self.tree.bind(
            '<Control-Button-1>',
            self.tree_control_click,
        )

        self.tree.bind(
            '<Double-Button-1>',
            self.click_tree,
        )

        # Prevent modified double-clicks from toggling checkboxes.
        self.tree.bind(
            '<Shift-Double-Button-1>',
            self.tree_shift_click,
        )

        self.tree.bind(
            '<Control-Double-Button-1>',
            self.tree_control_click,
        )

        # Keyboard selection bindings.
        self.tree.bind(
            '<space>',
            self.space_tree,
        )

        self.tree.bind(
            '<Shift-Up>',
            lambda e: self.tree_shift_arrow(-1),
        )

        self.tree.bind(
            '<Shift-Down>',
            lambda e: self.tree_shift_arrow(1),
        )

        self.tree.bind(
            '<<TreeviewSelect>>',
            self.tree_selection_changed,
        )

        self.tree.bind(
            '<<TreeviewOpen>>',
            self.open_tree,
        )

        self.tree.bind(
            '<<TreeviewClose>>',
            self.close_tree,
        )

        self.tree.bind(
            '<Button-3>',
            self.context_menu,
        )

        self.selection_label = ttk.Label(left)
        self.selection_label.pack(anchor='w')

        self.scan_label = ttk.Label(
            left,
            wraplength=450,
        )

        self.scan_label.pack(anchor='w')

        ttk.Button(
            right,
            text='Update Prompt',
            command=self.update_prompt,
        ).pack(pady=4)

        self.output = scrolledtext.ScrolledText(
            right,
            wrap='word',
        )

        self.output.pack(
            fill='both',
            expand=True,
        )

        bind_fast_scroll(
            self.output,
            PROMPT_SCROLL_SPEED,
        )

        ttk.Button(
            right,
            text='Copy to Clipboard',
            command=self.copy,
        ).pack(pady=4)

        self.stats = ttk.Label(right)
        self.stats.pack(anchor='w')

        self.timestamp = ttk.Label(right)
        self.timestamp.pack(anchor='w')

        self.set_prompt(prompt)

    def pane_mapped(self, event=None):
        self.apply_pane_ratio()

    def pane_resized(self, event=None):
        self.apply_pane_ratio()

    def apply_pane_ratio(self):
        if (
            self.app.closing
            or self.pane_dragging
            or not self.pane.winfo_ismapped()
        ):
            return

        width = self.pane.winfo_width()

        if width > 1:
            self.pane.sashpos(
                0,
                round(width * self.app.pane_ratio),
            )

    def pane_press(self, event):
        self.pane_dragging = (
            str(
                self.pane.identify(event.x, event.y)
            ) == '0'
        )

    def pane_release(self, event):
        if not self.pane_dragging:
            return

        self.pane_dragging = False

        width = self.pane.winfo_width()

        if width > 1 and not self.app.closing:
            ratio = self.pane.sashpos(0) / width
            self.app.set_pane_ratio(ratio)

    def schedule_save(self, *args):
        if self.save_job is not None:
            self.after_cancel(self.save_job)

        self.save_job = self.after(
            750,
            self.save,
        )

    def query_changed(self, event):
        if self.query.edit_modified():
            self.query.edit_modified(False)
            self.schedule_save()

    def search_changed(self, *args):
        if self.search_job is not None:
            self.after_cancel(self.search_job)

        self.search_job = self.after(
            300,
            self.apply_search,
        )

        self.schedule_save()

    def apply_search(self):
        self.search_job = None
        self.render()

    def save(self):
        if self.save_job is not None:
            self.after_cancel(self.save_job)
            self.save_job = None

        with self.app.db:
            self.app.db.execute(
                'UPDATE sessions '
                'SET query=?,char_limit=?,search=?,manual=? '
                'WHERE id=?',
                (
                    content(self.query),
                    self.limit.get(),
                    self.search.get(),
                    self.manual.get(),
                    self.sid,
                ),
            )

    def add_manual(self):
        self.add_paths([self.manual.get()])
        self.manual.set('')

    def choose_files(self):
        self.add_paths(
            filedialog.askopenfilenames(
                parent=self.app,
            )
        )

    def choose_folder(self):
        path = filedialog.askdirectory(
            parent=self.app,
        )

        if path:
            self.add_paths([path])

    def add_paths(self, paths):
        for raw in paths:
            if not raw.strip():
                continue

            path = norm(
                os.path.expanduser(
                    raw.strip().strip('"')
                )
            )

            if os.path.isfile(path):
                path = os.path.dirname(path)

            if not os.path.isdir(path):
                messagebox.showwarning(
                    'Invalid path',
                    path,
                    parent=self.app,
                )
                continue

            path = norm(os.path.realpath(path))

            if path in self.roots.values():
                continue

            with self.app.db:
                rid = self.app.db.execute(
                    'INSERT INTO roots(session_id,path) '
                    'VALUES (?,?)',
                    (self.sid, path),
                ).lastrowid

            self.roots[rid] = path
            self.rules[rid] = {}

            self.set_expanded(rid, path, True)
            self.start_root(rid)

        self.render()

    def start_root(self, rid):
        self.app.watch(
            self.sid,
            rid,
            self.roots[rid],
        )

        self.request_scan(rid)

    def request_scan(self, rid):
        if rid not in self.roots:
            return

        if rid in self.pending:
            self.pending[rid][1] = True
            return

        self.generation += 1
        token = self.generation

        self.pending[rid] = [token, False]

        root = self.roots[rid]
        events = self.app.events
        sid = self.sid

        def worker():
            try:
                nodes, sizes, errors = scan(root)

            except Exception as exc:
                nodes = {root: True}
                sizes = {}
                errors = [str(exc)]

            events.put(
                (
                    'scan',
                    (
                        sid,
                        rid,
                        token,
                        nodes,
                        sizes,
                        errors,
                    ),
                )
            )

        threading.Thread(
            target=worker,
            daemon=True,
        ).start()

        self.scan_label.configure(
            text='Indexing directories…'
        )

    def receive_scan(
        self,
        rid,
        token,
        nodes,
        sizes,
        errors,
    ):
        pending = self.pending.get(rid)

        if (
            rid not in self.roots
            or not pending
            or pending[0] != token
        ):
            return

        again = pending[1]
        del self.pending[rid]

        changed = self.nodes.get(rid) != nodes
        sizes_changed = self.sizes.get(rid) != sizes

        self.nodes[rid] = nodes
        self.sizes[rid] = sizes

        if errors:
            logger.warning(
                'Scan of %s: %s',
                self.roots[rid],
                errors[:5],
            )

        self.scan_label.configure(
            text=(
                'Some paths could not be indexed; see log.'
                if errors
                else 'Directory index up to date'
            )
        )

        if changed:
            self.render()

        elif sizes_changed:
            for (root_id, path), iid in self.items.items():
                if root_id == rid:
                    value = format_size(sizes.get(path))

                    if self.tree.set(iid, 'size') != value:
                        self.tree.set(
                            iid,
                            'size',
                            value,
                        )

        if again:
            self.request_scan(rid)

    def refresh_all(self):
        for rid, path in self.roots.items():
            self.app.watch(
                self.sid,
                rid,
                path,
            )

            self.request_scan(rid)

    def effective(self, rid, path):
        rules = self.rules[rid]
        root = self.roots[rid]

        while True:
            if path in rules:
                return bool(rules[path])

            if path == root:
                return False

            parent = os.path.dirname(path)

            if parent == path:
                return False

            path = parent

    def set_rule(self, rid, path, checked):
        rules = self.rules[rid]

        removed = [
            p
            for p in rules
            if inside(p, path)
        ]

        with self.app.db:
            self.app.db.executemany(
                'DELETE FROM rules WHERE root_id=? AND path=?',
                [(rid, p) for p in removed],
            )

            self.app.db.execute(
                'INSERT INTO rules(root_id,path,checked) '
                'VALUES (?,?,?)',
                (rid, path, int(checked)),
            )

        for p in removed:
            del rules[p]

        rules[path] = int(checked)

    def select_all(self, checked):
        # Global operation, independent of search filter.
        for rid, path in self.roots.items():
            self.set_rule(rid, path, checked)

        self.refresh_checks()

    def selected_files(self):
        return sorted(
            self.selected_cache,
            key=str.casefold,
        )

    def calculate_states(self):
        self.states.clear()
        self.selected_cache.clear()
        self.directory_children.clear()
        self.visible.clear()

        term = self.search_term

        for rid, root in self.roots.items():
            nodes = self.nodes.get(
                rid,
                {root: True},
            )

            children = {
                p: []
                for p, d in nodes.items()
                if d
            }

            for p in nodes:
                if p != root:
                    children.setdefault(
                        os.path.dirname(p),
                        [],
                    ).append(p)

            for group in children.values():
                group.sort(
                    key=lambda p: (
                        not nodes[p],
                        p.casefold(),
                    )
                )

            self.directory_children[rid] = children

            rules = self.rules[rid]
            order = []
            stack = [(root, False)]

            while stack:
                path, inherited = stack.pop()

                checked = bool(
                    rules.get(path, inherited)
                )

                self.states[rid, path] = int(checked)
                order.append(path)

                if not nodes[path] and checked:
                    self.selected_cache.add(path)

                stack.extend(
                    (child, checked)
                    for child in children.get(path, ())
                )

            visible = set()

            for path in reversed(order):
                kids = children.get(path, ())

                if kids:
                    values = {
                        self.states[rid, child]
                        for child in kids
                    }

                    self.states[rid, path] = (
                        next(iter(values))
                        if len(values) == 1
                        else 2
                    )

                if (
                    not term
                    or term in path.casefold()
                    or any(c in visible for c in kids)
                    or path == root
                ):
                    visible.add(path)

            self.visible[rid] = visible

    def remove_item(self, iid):
        stack = [iid]
        removed_items = set()

        while stack:
            item = stack.pop()
            removed_items.add(item)

            stack.extend(
                self.tree.get_children(item)
            )

            if item == self.selection_anchor:
                self.selection_anchor = None

            key = self.reverse.pop(item, None)

            if key is not None:
                self.items.pop(key, None)
                self.labels.pop(key, None)

        self.highlight_order = [
            item
            for item in self.highlight_order
            if item not in removed_items
        ]

        self.tree.delete(iid)

    def sync_branch(self, parent, keys):
        # Only materialize immediate children of open directories.
        desired = set(keys)

        for iid in self.tree.get_children(parent):
            if self.reverse.get(iid) not in desired:
                self.remove_item(iid)

        opened = []

        for index, key in enumerate(keys):
            rid, path = key

            nodes = self.nodes.get(
                rid,
                {self.roots[rid]: True},
            )

            directory = nodes[path]
            state = self.states[key]

            label = (
                ('📁  ' if directory else '')
                + (
                    path
                    if path == self.roots[rid]
                    else os.path.basename(path)
                )
            )

            tag = (
                'bold'
                if state == 1 and not directory
                else 'normal'
            )

            iid = self.items.get(key)

            is_open = directory and (
                bool(self.search_term)
                or key in self.expanded
            )

            if iid is None:
                iid = self.tree.insert(
                    parent,
                    index,
                    text=label,
                    image=self.checkbox_images[state],
                    tags=(tag,),
                    open=is_open,
                )

                self.items[key] = iid
                self.reverse[iid] = key

                self.labels[key] = (
                    label,
                    tag,
                    state,
                )

            else:
                if self.tree.index(iid) != index:
                    self.tree.move(
                        iid,
                        parent,
                        index,
                    )

                if self.labels.get(key) != (
                    label,
                    tag,
                    state,
                ):
                    self.tree.item(
                        iid,
                        text=label,
                        image=self.checkbox_images[state],
                        tags=(tag,),
                    )

                    self.labels[key] = (
                        label,
                        tag,
                        state,
                    )

                if bool(
                    self.tree.item(iid, 'open')
                ) != is_open:
                    self.tree.item(
                        iid,
                        open=is_open,
                    )

            size = format_size(
                self.sizes.get(rid, {}).get(path)
            )

            if self.tree.set(iid, 'size') != size:
                self.tree.set(
                    iid,
                    'size',
                    size,
                )

            kids = [
                (rid, c)
                for c in self.directory_children[rid].get(
                    path,
                    (),
                )
                if c in self.visible[rid]
            ]

            if is_open:
                opened.append((iid, kids))

            else:
                existing = self.tree.get_children(iid)

                if (
                    kids
                    and len(existing) == 1
                    and existing[0] not in self.reverse
                ):
                    continue

                for child in existing:
                    self.remove_item(child)

                if kids:
                    self.tree.insert(
                        iid,
                        'end',
                        text='',
                    )

        return opened

    def render(self):
        self.search_term = (
            self.search.get().strip().casefold()
        )

        self.calculate_states()

        stack = [
            ('', list(self.roots.items()))
        ]

        while stack:
            parent, keys = stack.pop()

            stack.extend(
                self.sync_branch(parent, keys)
            )

        self.sync_selection_anchor()
        self.update_selection_label()

    def update_selection_label(self):
        self.selection_label.configure(
            text=(
                f'Selected Files: {len(self.selected_cache):,}'
                f' | Watched Directories: {len(self.roots)}'
            )
        )

    def refresh_checks(self):
        # No tree insertion, deletion, or reordering
        # on checkbox changes.
        self.calculate_states()

        for key, iid in self.items.items():
            rid, path = key

            state = self.states[key]

            directory = self.nodes.get(
                rid,
                {self.roots[rid]: True},
            )[path]

            label, old_tag, old_state = self.labels[key]

            tag = (
                'bold'
                if state == 1 and not directory
                else 'normal'
            )

            if (tag, state) != (old_tag, old_state):
                self.tree.item(
                    iid,
                    text=label,
                    image=self.checkbox_images[state],
                    tags=(tag,),
                )

                self.labels[key] = (
                    label,
                    tag,
                    state,
                )

        self.update_selection_label()

    # ---------------------------------------------------------
    # Tree highlighting and multi-selection
    # ---------------------------------------------------------

    def visible_tree_items(self):
        """
        Return all currently visible tree items in display order.

        Includes items outside the current scroll viewport,
        but excludes descendants of collapsed folders and
        placeholder items.
        """
        result = []

        stack = list(
            reversed(
                self.tree.get_children('')
            )
        )

        while stack:
            iid = stack.pop()

            if iid not in self.reverse:
                continue

            result.append(iid)

            if self.tree.item(iid, 'open'):
                stack.extend(
                    reversed(
                        self.tree.get_children(iid)
                    )
                )

        return result

    def sync_selection_anchor(self):
        """
        Keep the selection anchor and highlight order synchronized
        with the actual Treeview selection.

        This also handles selection changes caused by keyboard
        navigation, directory refreshes, and search filtering.
        """
        selected = [
            iid
            for iid in self.tree.selection()
            if iid in self.reverse
        ]

        selected_set = set(selected)

        self.highlight_order = [
            iid
            for iid in self.highlight_order
            if iid in selected_set
        ]

        known = set(self.highlight_order)

        for iid in selected:
            if iid not in known:
                self.highlight_order.append(iid)
                known.add(iid)

        if self.selection_anchor not in selected_set:
            self.selection_anchor = (
                self.highlight_order[0]
                if self.highlight_order
                else None
            )

    def tree_selection_changed(self, event=None):
        self.sync_selection_anchor()

    def highlight_single_item(self, iid):
        """
        Highlight exactly one item and make it the selection anchor.
        """
        if iid not in self.reverse:
            return

        self.selection_anchor = iid
        self.highlight_order = [iid]

        self.tree.focus_set()
        self.tree.focus(iid)
        self.tree.selection_set(iid)

    def tree_selection_click(self, event):
        """
        Normal click: highlight a single item.

        Clicking an expansion indicator retains Tkinter's
        native folder expansion/collapse behavior.
        """
        iid = self.tree.identify_row(event.y)

        element = self.tree.identify_element(
            event.x,
            event.y,
        )

        if iid not in self.reverse:
            return None

        if 'indicator' in element:
            return None

        self.highlight_single_item(iid)

        return 'break'

    def highlight_range(self, target):
        """
        Highlight every visible item between the original
        selection anchor and the target item.

        The original anchor is preserved regardless of
        whether the selection extends upwards or downwards.
        """
        visible = self.visible_tree_items()

        if target not in visible:
            return

        self.sync_selection_anchor()

        anchor = self.selection_anchor

        if anchor not in visible:
            focused = self.tree.focus()

            if focused in visible:
                anchor = focused
            else:
                anchor = target

        anchor_index = visible.index(anchor)
        target_index = visible.index(target)

        start = min(anchor_index, target_index)
        end = max(anchor_index, target_index)

        selected = visible[start:end + 1]

        # Keep the original item first, even when selecting
        # a range upwards.
        if target_index >= anchor_index:
            ordered = selected
        else:
            ordered = list(reversed(selected))

        self.selection_anchor = anchor
        self.highlight_order = ordered

        self.tree.focus_set()
        self.tree.focus(target)
        self.tree.selection_set(selected)
        self.tree.see(target)

    def tree_shift_click(self, event):
        """
        Shift-click: highlight a continuous range.
        """
        iid = self.tree.identify_row(event.y)

        element = self.tree.identify_element(
            event.x,
            event.y,
        )

        if iid not in self.reverse:
            return 'break'

        if 'indicator' in element:
            return 'break'

        self.highlight_range(iid)

        return 'break'

    def tree_control_click(self, event):
        """
        Ctrl-click: add or remove an individual highlighted item.

        The original selection anchor remains unchanged unless
        that item is removed from the highlighted selection.
        """
        iid = self.tree.identify_row(event.y)

        element = self.tree.identify_element(
            event.x,
            event.y,
        )

        if iid not in self.reverse:
            return 'break'

        if 'indicator' in element:
            return 'break'

        self.sync_selection_anchor()

        selected = set(
            self.tree.selection()
        )

        self.tree.focus_set()
        self.tree.focus(iid)

        if iid in selected:
            self.tree.selection_remove(iid)

            self.highlight_order = [
                item
                for item in self.highlight_order
                if item != iid
            ]

            if self.selection_anchor == iid:
                self.selection_anchor = (
                    self.highlight_order[0]
                    if self.highlight_order
                    else None
                )

        else:
            self.tree.selection_add(iid)
            self.highlight_order.append(iid)

            if self.selection_anchor is None:
                self.selection_anchor = iid

        return 'break'

    def tree_shift_arrow(self, direction):
        """
        Shift+Up / Shift+Down: extend or shrink the highlighted
        range using the keyboard.
        """
        visible = self.visible_tree_items()

        if not visible:
            return 'break'

        focused = self.tree.focus()

        if focused not in visible:
            self.highlight_single_item(visible[0])
            self.tree.see(visible[0])
            return 'break'

        index = visible.index(focused)

        target_index = max(
            0,
            min(
                len(visible) - 1,
                index + direction,
            ),
        )

        self.highlight_range(
            visible[target_index]
        )

        return 'break'

    # ---------------------------------------------------------
    # Checkbox operations
    # ---------------------------------------------------------

    def toggle(self, iid):
        """
        Toggle a single item's checkbox.
        """
        key = self.reverse.get(iid)

        if key:
            rid, path = key

            self.set_rule(
                rid,
                path,
                self.states[key] != 1,
            )

            self.refresh_checks()

    def click_tree(self, event):
        """
        Double-click: toggle one item's checkbox.
        """
        iid = self.tree.identify_row(event.y)

        element = self.tree.identify_element(
            event.x,
            event.y,
        )

        if (
            iid in self.reverse
            and 'indicator' not in element
        ):
            self.highlight_single_item(iid)
            self.toggle(iid)

        return 'break'

    def space_tree(self, event=None):
        """
        Toggle all highlighted checkboxes based on the checkbox
        state of the first highlighted item.

        Unchecked anchor:
            Check every highlighted item.

        Checked anchor:
            Uncheck every highlighted item.

        Partially checked folder anchor:
            Check every highlighted item.

        The target state is calculated once, before any
        checkbox changes are made.
        """
        self.sync_selection_anchor()

        selected = [
            iid
            for iid in self.tree.selection()
            if iid in self.reverse
        ]

        # Fall back to the focused item when no items
        # are currently highlighted.
        if not selected:
            focused = self.tree.focus()

            if focused not in self.reverse:
                return 'break'

            self.highlight_single_item(focused)
            selected = [focused]

        anchor = self.selection_anchor

        if anchor not in selected:
            anchor = selected[0]
            self.selection_anchor = anchor

        anchor_key = self.reverse[anchor]

        # Determine the target checkbox state ONCE.
        #
        # Do not independently invert the state of each
        # highlighted item.
        checked = self.states.get(anchor_key, 0) != 1

        # Process parent directories before descendants.
        keys = sorted(
            (
                self.reverse[iid]
                for iid in selected
            ),
            key=lambda key: (
                key[0],
                key[1].count(os.sep),
                len(key[1]),
            ),
        )

        processed_directories = {}

        for rid, path in keys:
            parents = processed_directories.setdefault(
                rid,
                [],
            )

            # A selected parent directory already applies
            # its checkbox state recursively.
            #
            # Skip redundant operations on its descendants.
            if any(
                inside(path, parent)
                for parent in parents
            ):
                continue

            self.set_rule(
                rid,
                path,
                checked,
            )

            nodes = self.nodes.get(
                rid,
                {self.roots[rid]: True},
            )

            if nodes.get(path, False):
                parents.append(path)

        # Refresh once after all checkbox changes.
        self.refresh_checks()

        logger.debug(
            'Set %s highlighted tree item(s) to %s',
            len(selected),
            'checked' if checked else 'unchecked',
        )

        # Prevent Tkinter's default Space behavior from
        # changing the highlighted selection.
        return 'break'

    # ---------------------------------------------------------
    # Directory expansion and context menu
    # ---------------------------------------------------------

    def set_expanded(self, rid, path, opened):
        with self.app.db:
            if opened:
                self.expanded.add((rid, path))

                self.app.db.execute(
                    'INSERT OR IGNORE INTO expanded VALUES (?,?)',
                    (rid, path),
                )

            else:
                self.expanded.discard((rid, path))

                self.app.db.execute(
                    'DELETE FROM expanded '
                    'WHERE root_id=? AND path=?',
                    (rid, path),
                )

    def open_tree(self, event):
        key = self.reverse.get(
            self.tree.focus()
        )

        if key and not self.search.get().strip():
            self.set_expanded(*key, True)
            self.after_idle(self.render)

    def close_tree(self, event):
        key = self.reverse.get(
            self.tree.focus()
        )

        if key and not self.search.get().strip():
            self.set_expanded(*key, False)
            self.after_idle(self.render)

    def context_menu(self, event):
        iid = self.tree.identify_row(event.y)
        key = self.reverse.get(iid)

        if key is None:
            return 'break'

        rid, path = key

        # If the right-clicked item is already highlighted,
        # preserve the existing multi-selection and its anchor.
        #
        # Otherwise, highlight only the right-clicked item.
        if iid not in self.tree.selection():
            self.highlight_single_item(iid)

        menu = tk.Menu(
            self,
            tearoff=False,
        )

        # Available for all files and directories.
        # Always use the specific right-clicked item's path,
        # regardless of how many items are highlighted.
        menu.add_command(
            label='Show in File Explorer',
            command=lambda p=path: self.open_in_explorer(p),
        )

        # Root directories retain their existing removal option.
        if self.roots.get(rid) == path:
            menu.add_separator()

            menu.add_command(
                label='Remove Root',
                command=self.remove_root,
            )

        self.app.apply_classic_widget_theme(menu)

        try:
            menu.tk_popup(
                event.x_root,
                event.y_root,
            )
        finally:
            menu.grab_release()

        return 'break'

    def remove_root(self):
        key = self.reverse.get(
            self.tree.focus()
        )

        if (
            not key
            or self.roots[key[0]] != key[1]
        ):
            messagebox.showinfo(
                'Remove Root',
                'Highlight a root directory first.',
                parent=self.app,
            )
            return

        rid, path = key

        if not messagebox.askyesno(
            'Remove Root',
            f'Remove this watched directory?\n\n'
            f'{path}\n\n'
            f'No actual files will be deleted.',
            parent=self.app,
        ):
            return

        self.app.unwatch(self.sid, rid)

        with self.app.db:
            self.app.db.execute(
                'DELETE FROM roots WHERE id=?',
                (rid,),
            )

        self.roots.pop(rid)
        self.rules.pop(rid)
        self.nodes.pop(rid, None)
        self.sizes.pop(rid, None)
        self.pending.pop(rid, None)

        self.expanded = {
            k
            for k in self.expanded
            if k[0] != rid
        }

        self.render()

    # ---------------------------------------------------------
    # Prompt generation
    # ---------------------------------------------------------

    def set_prompt(self, text):
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.insert('1.0', text)
        self.output.configure(state='disabled')

        self.stats.configure(
            text=(
                f'Characters: {len(text):,}'
                f' | Words: {len(text.split()):,}'
                f' | Lines: {len(text.splitlines()):,}'
            )
        )

    def update_prompt(self):
        if self.pending:
            messagebox.showinfo(
                'Indexing',
                'Wait for directory indexing to finish.',
                parent=self.app,
            )
            return

        files = []
        skipped = []

        for path in self.selected_files():
            try:
                with open(path, encoding='utf-8') as f:
                    text = f.read()

                if '\x00' in text:
                    raise ValueError('Binary file')

                files.append((path, text))

            except (
                OSError,
                UnicodeError,
                ValueError,
            ) as exc:
                skipped.append(path)

                logger.warning(
                    'Skipping %s: %s',
                    path,
                    exc,
                )

        if not files:
            messagebox.showinfo(
                'Update Prompt',
                'No selected files could be read.',
                parent=self.app,
            )
            return

        try:
            limit = max(
                0,
                int(self.limit.get() or '0'),
            )

        except ValueError:
            messagebox.showwarning(
                'Invalid limit',
                'Enter a nonnegative integer.',
                parent=self.app,
            )
            return

        allocations = [
            len(t)
            for _, t in files
        ]

        if limit and sum(allocations) > limit:
            allocations = [0] * len(files)
            remaining = limit

            active = [
                i
                for i, (_, t) in enumerate(files)
                if t
            ]

            while active and remaining:
                share, extra = divmod(
                    remaining,
                    len(active),
                )

                next_active = []

                for pos, i in enumerate(active):
                    amount = min(
                        len(files[i][1]) - allocations[i],
                        share + (pos < extra),
                    )

                    allocations[i] += amount
                    remaining -= amount

                    if allocations[i] < len(files[i][1]):
                        next_active.append(i)

                active = next_active

        parts = [
            content(self.query),
            '\n\n',
        ]

        for (path, text), n in zip(files, allocations):
            if n < len(text):
                if not n:
                    continue

                a = n // 2

                text = (
                    text[:a]
                    + '\n\n...\n\n'
                    + text[-(n - a):]
                )

            parts.append(
                f'CONTENTS OF {censor(path)}:\n\n'
                f'{text}\n\n'
            )

        prompt = ''.join(parts)

        self.set_prompt(prompt)

        self.last_update = (
            datetime.now()
            .astimezone()
            .isoformat()
        )

        with self.app.db:
            self.app.db.execute(
                'UPDATE sessions SET prompt=?,stamp=? WHERE id=?',
                (
                    prompt,
                    self.last_update,
                    self.sid,
                ),
            )

        self.save()
        self.tick()

        if skipped:
            messagebox.showwarning(
                'Files skipped',
                f'{len(skipped)} selected files '
                f'could not be read. See log.',
                parent=self.app,
            )

    def copy(self):
        self.app.clipboard_clear()

        self.app.clipboard_append(
            content(self.output)
        )

    def tick(self):
        if not self.last_update:
            self.timestamp.configure(
                text='Last Update: N/A'
            )
            return

        stamp = datetime.fromisoformat(
            self.last_update
        )

        seconds = max(
            0,
            int(
                (
                    datetime.now().astimezone() - stamp
                ).total_seconds()
            ),
        )

        days, seconds = divmod(seconds, 86400)
        hours, seconds = divmod(seconds, 3600)
        minutes, seconds = divmod(seconds, 60)

        # Display elapsed time in minutes or larger units.
        elapsed = ', '.join(
            f'{v} {u}{"s" if v != 1 else ""}'
            for v, u in [
                (days, 'day'),
                (hours, 'hour'),
                (minutes, 'minute'),
            ]
            if v or u == 'minute'
        )

        self.timestamp.configure(
            text=(
                f'Last Update: '
                f'{stamp.astimezone():%I:%M:%S %p}'
                f' ({elapsed} ago)'
            )
        )

    def is_empty(self):
        return not any(
            (
                self.roots,
                content(self.query).strip(),
                content(self.output),
                self.manual.get(),
                self.search.get(),
                self.limit.get() not in ('', '0'),
            )
        )


class App(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()

        # Prevent the window from being visible
        # during initialization.
        self.withdraw()
        self.attributes('-alpha', 0.0)

        self.title('LLM Code Prompt Builder')
        self.geometry('1200x800')
        self.minsize(900, 600)

        self.db = sqlite3.connect(DB_PATH)
        self.db.execute('PRAGMA foreign_keys=ON')

        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS sessions(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                query TEXT DEFAULT '',
                char_limit TEXT DEFAULT '',
                search TEXT DEFAULT '',
                manual TEXT DEFAULT '',
                prompt TEXT DEFAULT '',
                stamp TEXT
            );

            CREATE TABLE IF NOT EXISTS roots(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER REFERENCES sessions(id)
                    ON DELETE CASCADE,
                path TEXT NOT NULL,
                UNIQUE(session_id,path)
            );

            CREATE TABLE IF NOT EXISTS rules(
                root_id INTEGER REFERENCES roots(id)
                    ON DELETE CASCADE,
                path TEXT,
                checked INTEGER NOT NULL,
                PRIMARY KEY(root_id,path)
            );

            CREATE TABLE IF NOT EXISTS expanded(
                root_id INTEGER REFERENCES roots(id)
                    ON DELETE CASCADE,
                path TEXT,
                PRIMARY KEY(root_id,path)
            );

            CREATE TABLE IF NOT EXISTS settings(
                key TEXT PRIMARY KEY,
                value TEXT
            );
        ''')

        self.events = queue.Queue()

        self.observer = Observer()
        self.observer.start()

        self.watches = {}
        self.sessions = {}
        self.dirty = {}
        self.closing = False
        self.geometry_job = None

        self.style = ttk.Style(self)

        record = self.db.execute(
            "SELECT value FROM settings WHERE key='dark_mode'"
        ).fetchone()

        self.dark_mode = tk.BooleanVar(
            master=self,
            value=bool(record and record[0] == '1'),
        )

        self.apply_theme()

        record = self.db.execute(
            "SELECT value FROM settings WHERE key='pane_ratio'"
        ).fetchone()

        try:
            self.pane_ratio = (
                float(record[0])
                if record
                else 0.5
            )

            if not 0 <= self.pane_ratio <= 1:
                self.pane_ratio = 0.5

        except (ValueError, TypeError):
            self.pane_ratio = 0.5

        self.tabs = ttk.Notebook(self)

        toolbar = ttk.Frame(
            self,
            padding=5,
        )

        toolbar.pack(fill='x')

        for label, cmd in [
            ('+ New Session', self.new),
            ('Rename Session', self.rename),
            ('Close Session', self.close_session),
        ]:
            ttk.Button(
                toolbar,
                text=label,
                command=cmd,
            ).pack(
                side='left',
                padx=3,
            )

        ttk.Label(
            self,
            text=(
                'Ctrl+Tab: Next session'
                ' | Ctrl+Shift+Tab: Previous session'
                ' | F1: Shortcuts'
            ),
        ).pack(
            side='bottom',
            anchor='w',
            padx=8,
        )

        self.tabs.pack(
            fill='both',
            expand=True,
        )

        self.make_menu()

        for record in self.db.execute(
            'SELECT * FROM sessions ORDER BY id'
        ).fetchall():
            self.add_session(record)

        if not self.sessions:
            self.create('Default')

        settings = dict(
            self.db.execute(
                'SELECT key,value FROM settings'
            )
        )

        if settings.get('geometry'):
            try:
                self.geometry(settings['geometry'])
            except tk.TclError:
                pass

        for s in self.sessions.values():
            if str(s.sid) == settings.get('active'):
                self.tabs.select(s)

        self.tabs.bind(
            '<<NotebookTabChanged>>',
            self.tab_changed,
        )

        self.bind(
            '<Configure>',
            self.geometry_changed,
            add='+',
        )

        self.protocol(
            'WM_DELETE_WINDOW',
            self.close,
        )

        # Each recurring callback is scheduled only once.
        self.after(150, self.poll)
        self.after(1000, self.tick)
        self.after(5000, self.recover_watches)

        # Complete layout calculations while hidden.
        self.update_idletasks()

        # Map the window while it is still transparent.
        self.deiconify()

        # Allow Windows and Tkinter to finish rendering.
        self.update_idletasks()

        # Restore visibility after rendering has completed.
        self.after(100, self.show_window)

    def show_window(self):
        if self.closing:
            return

        self.update_idletasks()
        self.attributes('-alpha', 1.0)

    def watch(self, sid, rid, path):
        key = (sid, rid)

        if (
            key in self.watches
            or not os.path.isdir(path)
        ):
            return

        try:
            handler = ChangeHandler(
                self.events,
                key,
            )

            watch = self.observer.schedule(
                handler,
                path,
                recursive=True,
            )

            self.watches[key] = (
                watch,
                handler,
            )

        except Exception:
            logger.exception(
                'Unable to watch %s',
                path,
            )

    def unwatch(self, sid, rid):
        pair = self.watches.pop(
            (sid, rid),
            None,
        )

        if pair:
            watch, handler = pair

            try:
                self.observer.remove_handler_for_watch(
                    handler,
                    watch,
                )

                if not any(
                    w == watch
                    for w, h in self.watches.values()
                ):
                    self.observer.unschedule(watch)

            except KeyError:
                pass

        self.dirty.pop(
            (sid, rid),
            None,
        )

    def recover_watches(self):
        if self.closing:
            return

        for s in self.sessions.values():
            for rid, path in s.roots.items():
                key = (s.sid, rid)
                pair = self.watches.get(key)

                if pair and (
                    not os.path.isdir(path)
                    or not any(
                        e.watch == pair[0]
                        and e.is_alive()
                        for e in self.observer.emitters
                    )
                ):
                    self.unwatch(*key)
                    s.request_scan(rid)

                if key not in self.watches:
                    self.watch(*key, path)
                    s.request_scan(rid)

        self.after(
            5000,
            self.recover_watches,
        )

    def poll(self):
        if self.closing:
            return

        import time

        now = time.monotonic()

        by_id = {
            s.sid: s
            for s in self.sessions.values()
        }

        for _ in range(2000):
            try:
                kind, data = self.events.get_nowait()

            except queue.Empty:
                break

            if kind == 'change':
                sid, rid = data

                if (
                    sid in by_id
                    and rid in by_id[sid].roots
                ):
                    self.dirty[data] = now + 0.5

            else:
                (
                    sid,
                    rid,
                    token,
                    nodes,
                    sizes,
                    errors,
                ) = data

                if sid in by_id:
                    by_id[sid].receive_scan(
                        rid,
                        token,
                        nodes,
                        sizes,
                        errors,
                    )

        for key, due in list(self.dirty.items()):
            if due <= now:
                self.dirty.pop(key, None)

                sid, rid = key

                if sid in by_id:
                    by_id[sid].request_scan(rid)

        self.after(150, self.poll)

    def active(self):
        return self.sessions.get(
            self.tabs.select()
        )

    def add_session(self, record):
        s = Session(self, record)

        self.sessions[str(s)] = s

        self.tabs.add(
            s,
            text=s.name,
        )

        self.register_shortcuts(s)
        s.apply_theme()

        return s

    def create(self, name):
        with self.db:
            sid = self.db.execute(
                'INSERT INTO sessions(name) VALUES (?)',
                (name,),
            ).lastrowid

        s = self.add_session(
            self.db.execute(
                'SELECT * FROM sessions WHERE id=?',
                (sid,),
            ).fetchone()
        )

        self.tabs.select(s)

    def new(self):
        names = {
            s.name.casefold()
            for s in self.sessions.values()
        }

        i = 1

        while f'Session {i}'.casefold() in names:
            i += 1

        name = simpledialog.askstring(
            'New Session',
            'Session name:',
            initialvalue=f'Session {i}',
            parent=self,
        )

        if name and name.strip():
            if name.strip().casefold() in names:
                messagebox.showwarning(
                    'Duplicate name',
                    'That session already exists.',
                    parent=self,
                )

            else:
                self.create(name.strip())

    def rename(self):
        s = self.active()

        if not s:
            return

        name = simpledialog.askstring(
            'Rename Session',
            'Session name:',
            initialvalue=s.name,
            parent=self,
        )

        if not name or not name.strip():
            return

        name = name.strip()

        if any(
            o is not s
            and o.name.casefold() == name.casefold()
            for o in self.sessions.values()
        ):
            messagebox.showwarning(
                'Duplicate name',
                'That session already exists.',
                parent=self,
            )
            return

        with self.db:
            self.db.execute(
                'UPDATE sessions SET name=? WHERE id=?',
                (name, s.sid),
            )

        s.name = name

        self.tabs.tab(
            s,
            text=name,
        )

        self.tab_changed()

    def close_session(self):
        s = self.active()

        if not s:
            return

        if (
            not s.is_empty()
            and not messagebox.askyesno(
                'Close Session',
                f'Permanently remove session {s.name}?\n'
                f'Actual files will not be deleted.',
                parent=self,
                default='no',
            )
        ):
            return

        if s.save_job is not None:
            s.after_cancel(s.save_job)
            s.save_job = None

        if s.search_job is not None:
            s.after_cancel(s.search_job)
            s.search_job = None

        for rid in s.roots:
            self.unwatch(s.sid, rid)

        with self.db:
            self.db.execute(
                'DELETE FROM sessions WHERE id=?',
                (s.sid,),
            )

        self.tabs.forget(s)
        self.sessions.pop(str(s))
        s.destroy()

        if not self.sessions:
            self.create('Default')

        self.tab_changed()

    def cycle(self, direction):
        tabs = self.tabs.tabs()

        if tabs:
            index = (
                tabs.index(self.tabs.select())
                + direction
            ) % len(tabs)

            self.tabs.select(tabs[index])
            self.active().query.focus_set()

    def setting(self, key, value):
        with self.db:
            self.db.execute(
                'INSERT INTO settings VALUES (?,?) '
                'ON CONFLICT(key) DO UPDATE '
                'SET value=excluded.value',
                (key, str(value)),
            )

    def set_pane_ratio(self, ratio):
        if (
            self.closing
            or ratio == self.pane_ratio
        ):
            return

        self.pane_ratio = ratio

        self.setting(
            'pane_ratio',
            ratio,
        )

    def tab_changed(self, event=None):
        if self.closing:
            return

        s = self.active()

        if s:
            self.title(
                'LLM Code Prompt Builder - ' + s.name
            )

            self.setting(
                'active',
                s.sid,
            )

            s.apply_pane_ratio()

    def geometry_changed(self, event):
        if (
            event.widget is self
            and not self.closing
        ):
            if self.geometry_job is not None:
                self.after_cancel(self.geometry_job)

            self.geometry_job = self.after(
                750,
                self.save_geometry,
            )

    def save_geometry(self):
        if self.geometry_job is not None:
            self.after_cancel(self.geometry_job)
            self.geometry_job = None

        if not self.closing:
            self.setting(
                'geometry',
                self.geometry(),
            )

    def toggle_dark_mode(self):
        self.setting(
            'dark_mode',
            int(self.dark_mode.get()),
        )

        self.apply_theme()

    def apply_theme(self):
        self.colors = c = THEMES[
            'dark'
            if self.dark_mode.get()
            else 'light'
        ]

        bg = c['background']
        fg = c['foreground']

        field = c['input_background']
        button = c['button_background']
        hover = c['hover_background']

        border = c['border']
        selected = c['selection_background']
        selected_fg = c['selection_foreground']

        self.style.theme_use('clam')

        self.configure(
            background=bg,
        )

        self.style.configure(
            '.',
            background=bg,
            foreground=fg,
            bordercolor=border,
            lightcolor=border,
            darkcolor=border,
            troughcolor=bg,
            focuscolor=border,
            fieldbackground=field,
            insertcolor=fg,
        )

        self.style.configure(
            'TFrame',
            background=bg,
        )

        self.style.configure(
            'TLabel',
            background=bg,
            foreground=fg,
        )

        self.style.configure(
            'TButton',
            background=button,
            foreground=fg,
            bordercolor=border,
            padding=5,
        )

        self.style.map(
            'TButton',
            background=[
                ('pressed', border),
                ('active', hover),
            ],
            foreground=[
                ('disabled', '#808080'),
            ],
        )

        self.style.configure(
            'TEntry',
            fieldbackground=field,
            foreground=fg,
            insertcolor=fg,
            selectbackground=selected,
            selectforeground=selected_fg,
            bordercolor=border,
        )

        self.style.configure(
            'TNotebook',
            background=bg,
            bordercolor=border,
        )

        self.style.configure(
            'TNotebook.Tab',
            background=button,
            foreground=fg,
            padding=(12, 6),
        )

        self.style.map(
            'TNotebook.Tab',
            background=[
                ('selected', field),
                ('active', hover),
            ],
            foreground=[
                ('selected', fg),
            ],
        )

        self.style.configure(
            'Treeview',
            background=field,
            fieldbackground=field,
            foreground=fg,
            bordercolor=border,
            rowheight=24,
        )

        self.style.map(
            'Treeview',
            background=[
                ('selected', selected),
            ],
            foreground=[
                ('selected', selected_fg),
            ],
        )

        self.style.configure(
            'Treeview.Heading',
            background=button,
            foreground=fg,
            bordercolor=border,
            relief='flat',
        )

        self.style.map(
            'Treeview.Heading',
            background=[
                ('active', hover),
            ],
        )

        for orientation in (
            'Vertical',
            'Horizontal',
        ):
            name = f'{orientation}.TScrollbar'

            self.style.configure(
                name,
                background=button,
                troughcolor=bg,
                bordercolor=border,
                arrowcolor=fg,
                lightcolor=button,
                darkcolor=button,
            )

            self.style.map(
                name,
                background=[
                    ('pressed', border),
                    ('active', hover),
                ],
            )

        self.style.configure(
            'TPanedwindow',
            background=bg,
        )

        self.style.configure(
            'Sash',
            background=border,
            sashthickness=6,
        )

        for option, value in {
            '*Text.background': field,
            '*Text.foreground': fg,
            '*Text.insertBackground': fg,
            '*Text.selectBackground': selected,
            '*Text.selectForeground': selected_fg,
            '*Menu.background': bg,
            '*Menu.foreground': fg,
            '*Menu.activeBackground': selected,
            '*Menu.activeForeground': selected_fg,
        }.items():
            self.option_add(
                option,
                value,
            )

        self.apply_classic_widget_theme(self)

        for session in self.sessions.values():
            session.apply_theme()

    def apply_classic_widget_theme(self, widget):
        c = self.colors

        # ttk widgets must be styled through ttk.Style,
        # not through classic Tkinter configuration options.
        if not isinstance(widget, ttk.Widget):
            if isinstance(widget, tk.Text):
                widget.configure(
                    background=c['input_background'],
                    foreground=c['foreground'],
                    insertbackground=c['foreground'],
                    selectbackground=c['selection_background'],
                    selectforeground=c['selection_foreground'],
                    highlightbackground=c['border'],
                    highlightcolor=c['selection_background'],
                )

            elif isinstance(widget, tk.Scrollbar):
                widget.configure(
                    background=c['button_background'],
                    activebackground=c['hover_background'],
                    troughcolor=c['background'],
                    highlightbackground=c['border'],
                    borderwidth=0,
                )

            elif isinstance(widget, tk.Menu):
                widget.configure(
                    background=c['background'],
                    foreground=c['foreground'],
                    activebackground=c['selection_background'],
                    activeforeground=c['selection_foreground'],
                    selectcolor=c['foreground'],
                )

            elif isinstance(widget, tk.Frame):
                widget.configure(
                    background=c['background'],
                )

        # Always process children, even if their parent
        # is a ttk widget.
        for child in widget.winfo_children():
            self.apply_classic_widget_theme(child)

    def make_menu(self):
        menu = tk.Menu(self)

        actions = [
            (
                'Session',
                [
                    (
                        'New Session',
                        'Ctrl+T',
                        '<Control-t>',
                        self.new,
                    ),
                    (
                        'Rename Session',
                        'F2',
                        '<F2>',
                        self.rename,
                    ),
                    (
                        'Close Session',
                        'Ctrl+W',
                        '<Control-w>',
                        self.close_session,
                    ),
                    (
                        'Next Session',
                        'Ctrl+Tab',
                        '<Control-Tab>',
                        lambda: self.cycle(1),
                    ),
                    (
                        'Previous Session',
                        'Ctrl+Shift+Tab',
                        '<Control-Shift-Tab>',
                        lambda: self.cycle(-1),
                    ),
                    (
                        'Exit',
                        '',
                        '',
                        self.close,
                    ),
                ],
            ),
            (
                'Prompt',
                [
                    (
                        'Update Prompt',
                        'Ctrl+R',
                        '<Control-r>',
                        lambda: (
                            self.active()
                            and self.active().update_prompt()
                        ),
                    ),
                    (
                        'Copy to Clipboard',
                        '',
                        '',
                        lambda: (
                            self.active()
                            and self.active().copy()
                        ),
                    ),
                ],
            ),
            (
                'Help',
                [
                    (
                        'Keyboard Shortcuts',
                        'F1',
                        '<F1>',
                        self.help,
                    ),
                ],
            ),
        ]

        for title, items in actions:
            sub = tk.Menu(
                menu,
                tearoff=False,
            )

            for label, acc, seq, cmd in items:
                sub.add_command(
                    label=label,
                    accelerator=acc,
                    command=cmd,
                )

                if seq:
                    self.bind_class(
                        'PromptShortcuts',
                        seq,
                        lambda e, c=cmd: (
                            c(),
                            'break',
                        )[1],
                    )

            menu.add_cascade(
                label=title,
                menu=sub,
            )

        try:
            self.bind_class(
                'PromptShortcuts',
                '<Control-ISO_Left_Tab>',
                lambda e: (
                    self.cycle(-1),
                    'break',
                )[1],
            )

        except tk.TclError:
            pass

        view_menu = tk.Menu(
            menu,
            tearoff=False,
        )

        view_menu.add_checkbutton(
            label='Dark Mode',
            variable=self.dark_mode,
            command=self.toggle_dark_mode,
        )

        menu.add_cascade(
            label='View',
            menu=view_menu,
        )

        self.configure(menu=menu)

        self.apply_classic_widget_theme(menu)
        self.register_shortcuts(self)

    def register_shortcuts(self, widget):
        tags = widget.bindtags()

        if 'PromptShortcuts' not in tags:
            widget.bindtags(
                ('PromptShortcuts',) + tags
            )

        for child in widget.winfo_children():
            self.register_shortcuts(child)

    def help(self):
        messagebox.showinfo(
            'Keyboard Shortcuts',
            'SESSION SHORTCUTS\n'
            'Ctrl+T: New session\n'
            'Ctrl+W: Close session\n'
            'Ctrl+Tab: Next session\n'
            'Ctrl+Shift+Tab: Previous session\n'
            'Ctrl+R: Update prompt\n'
            'F2: Rename session\n'
            'F1: Help\n'
            '\n'
            'FILE TREE SHORTCUTS\n'
            'Click: Highlight an item\n'
            'Shift+Click: Highlight a range of items\n'
            'Ctrl+Click: Add/remove highlighted items\n'
            'Shift+Up: Extend selection upwards\n'
            'Shift+Down: Extend selection downwards\n'
            'Space: Toggle all highlighted checkboxes\n'
            'Double-click: Toggle an individual checkbox\n'
            '\n'
            'Multi-item checkbox changes are based on '
            'the first highlighted item.\n'
            '\n'
            'Checking or unchecking a folder also applies '
            'to its descendants.',
            parent=self,
        )

    def tick(self):
        if not self.closing:
            for s in self.sessions.values():
                s.tick()

            self.after(
                1000,
                self.tick,
            )

    def close(self):
        if self.closing:
            return

        try:
            for s in self.sessions.values():
                s.save()

            self.save_geometry()
            self.tab_changed()

        except sqlite3.Error as exc:
            if not messagebox.askyesno(
                'Save failed',
                f'{exc}\nClose anyway?',
                parent=self,
            ):
                return

        self.closing = True

        self.observer.stop()
        self.observer.join(timeout=2)

        if self.geometry_job is not None:
            self.after_cancel(self.geometry_job)
            self.geometry_job = None

        self.destroy()
        self.db.close()


if __name__ == '__main__':
    App().mainloop()