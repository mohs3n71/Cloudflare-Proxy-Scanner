import tkinter as tk
from tkinter import ttk


LIGHT_MODE = "light"
DARK_MODE = "dark"
APPEARANCE_MODES = (LIGHT_MODE, DARK_MODE)

PALETTES = {
    LIGHT_MODE: {
        "workspace": "#eff3f9",
        "background": "#ffffff",
        "surface": "#ffffff",
        "surface_alt": "#eff3f9",
        "text": "#172942",
        "muted": "#526782",
        "border": "#d7e0ec",
        "accent": "#2457da",
        "selection": "#dbeafe",
        "selection_text": "#163e95",
        "active_row": "#ccf6eb",
        "disabled_text": "#8b9298",
    },
    DARK_MODE: {
        "workspace": "#151920",
        "background": "#202326",
        "surface": "#272c35",
        "surface_alt": "#313946",
        "text": "#f1f5ff",
        "muted": "#b3bfd2",
        "border": "#414b5c",
        "accent": "#77a6ff",
        "selection": "#294779",
        "selection_text": "#f2f6ff",
        "active_row": "#514a2f",
        "disabled_text": "#7f878e",
    },
}


def normalize_appearance_mode(value):
    return value if value in APPEARANCE_MODES else LIGHT_MODE


def palette_for(mode):
    return PALETTES[normalize_appearance_mode(mode)]


def apply_theme(root, mode):
    mode = normalize_appearance_mode(mode)
    palette = palette_for(mode)
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    root.configure(background=palette["workspace"])
    family = "Segoe UI" if root.tk.call("tk", "windowingsystem") == "win32" else "Helvetica"
    style.configure(".", font=(family, 10))
    style.configure("TLabelframe.Label", font=(family, 10, "bold"))
    style.configure("Treeview.Heading", font=(family, 9, "bold"))
    style.configure("Title.TLabel", font=(family, 14, "bold"))
    style.configure("Section.TLabel", font=(family, 12, "bold"))
    style.configure("TNotebook.Tab", font=(family, 10, "bold"))
    _configure_options(root, palette)
    _configure_ttk_styles(style, palette)
    _theme_classic_widgets(root, palette)
    return palette


def _configure_options(root, palette):
    options = {
        "*Text.relief": "flat",
        "*Text.borderWidth": 0,
        "*Text.padX": 10,
        "*Text.padY": 8,
        "*Text.font": "TkFixedFont",
        "*Text.background": palette["surface"],
        "*Text.foreground": palette["text"],
        "*Text.insertBackground": palette["text"],
        "*Text.selectBackground": palette["selection"],
        "*Text.selectForeground": palette["selection_text"],
        "*Menu.background": palette["surface"],
        "*Menu.foreground": palette["text"],
        "*Menu.activeBackground": palette["selection"],
        "*Menu.activeForeground": palette["selection_text"],
    }
    for pattern, value in options.items():
        root.option_add(pattern, value)


def _configure_ttk_styles(style, palette):
    background = palette["background"]
    surface = palette["surface"]
    surface_alt = palette["surface_alt"]
    text = palette["text"]
    disabled = palette["disabled_text"]
    border = palette["border"]
    selection = palette["selection"]
    selection_text = palette["selection_text"]

    style.configure(".", background=background, foreground=text, bordercolor=border, lightcolor=border, darkcolor=border)
    style.configure("TFrame", background=background)
    style.configure("Workspace.TFrame", background=palette["workspace"])
    style.configure("Header.TFrame", background="#101d36")
    style.configure("Title.TLabel", foreground="#ffffff", background="#101d36")
    style.configure("Version.TLabel", foreground="#a6bddf", background="#101d36")
    style.configure("Header.TCheckbutton", foreground="#f0f5ff", background="#101d36")
    style.map("Header.TCheckbutton", background=[("active", "#203558")])
    style.configure("Muted.TLabel", foreground=palette["muted"])
    style.configure("Section.TLabel", foreground=text)
    style.configure("Accent.TButton", background="#2457da", foreground="white", bordercolor="#2457da",
                    lightcolor="#2457da", darkcolor="#2457da")
    style.map("Accent.TButton", background=[("disabled", surface_alt), ("pressed", "#173da6"), ("active", "#3166ed")],
              foreground=[("disabled", disabled), ("!disabled", "white")],
              bordercolor=[("disabled", border), ("!disabled", "#2457da")])
    style.configure("TLabel", background=background, foreground=text)
    style.configure("TLabelframe", background=background, bordercolor=border, relief="solid")
    style.configure("TLabelframe.Label", background=background, foreground=palette["accent"])
    style.configure("TButton", background=surface, foreground=text, bordercolor=border, lightcolor=surface, darkcolor=surface, relief="flat", padding=(9, 5))
    style.map(
        "TButton",
        background=[("disabled", surface_alt), ("pressed", selection), ("active", surface_alt)],
        foreground=[("active", selection_text), ("pressed", selection_text), ("disabled", disabled)],
    )
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, background=background, foreground=text)
        style.map(name, background=[("active", background)], foreground=[("disabled", disabled)])

    for name in ("TEntry", "TCombobox"):
        style.configure(name, fieldbackground=surface, foreground=text, bordercolor=border, insertcolor=text, padding=(6, 4), lightcolor=surface, darkcolor=surface)
        style.map(
            name,
            fieldbackground=[("readonly", surface), ("disabled", surface_alt)],
            foreground=[("readonly", text), ("disabled", disabled)],
            selectbackground=[("!disabled", selection)],
            selectforeground=[("!disabled", selection_text)],
        )

    style.configure("TNotebook", background=palette["workspace"], borderwidth=0, tabmargins=(0, 0, 0, 6))
    style.layout("TNotebook.Tab", [
        ("Notebook.tab", {"sticky": "nswe", "children": [
            ("Notebook.padding", {"sticky": "nswe", "children": [
                ("Notebook.focus", {"sticky": "nswe", "children": [
                    ("Notebook.label", {"sticky": "nswe"})
                ]})
            ]})
        ]})
    ])
    style.configure("TNotebook.Tab", background=palette["workspace"], foreground=palette["muted"], padding=(16, 9))
    style.map(
        "TNotebook.Tab",
        background=[("selected", "#2457da"), ("active", selection)],
        foreground=[("selected", "white"), ("active", selection_text)],
    )
    style.configure(
        "Treeview",
        background=surface,
        fieldbackground=surface,
        foreground=text,
        bordercolor=border,
        rowheight=31,
        relief="flat",
    )
    style.map("Treeview", background=[("selected", selection)], foreground=[("selected", selection_text)])
    style.configure("Treeview.Heading", background=surface_alt, foreground=palette["muted"], bordercolor=surface_alt, padding=(6, 7), relief="flat")
    style.map("Treeview.Heading", background=[("active", selection)], foreground=[("active", selection_text)])
    style.configure("TScrollbar", background=border, troughcolor=surface, bordercolor=surface, arrowcolor=palette["muted"], arrowsize=12)
    style.configure("TProgressbar", background=palette["accent"], troughcolor=surface_alt, bordercolor=surface_alt, thickness=5)


def _theme_classic_widgets(widget, palette):
    for child in widget.winfo_children():
        if isinstance(child, (tk.Tk, tk.Toplevel)):
            child.configure(background=palette["background"])
        elif isinstance(child, tk.Text) and child.cget("background") != "#101d36":
            child.configure(
                background=palette["surface"],
                foreground=palette["text"],
                insertbackground=palette["text"],
                selectbackground=palette["selection"],
                selectforeground=palette["selection_text"],
                highlightbackground=palette["border"],
                highlightcolor=palette["accent"],
            )
        elif isinstance(child, tk.Menu):
            child.configure(
                background=palette["surface"],
                foreground=palette["text"],
                activebackground=palette["selection"],
                activeforeground=palette["selection_text"],
            )
        _theme_classic_widgets(child, palette)
