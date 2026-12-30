"""Shared visual styling for the native Tk desktop."""


CANVAS = "#eef2f1"
SURFACE = "#ffffff"
STRIPE = "#f5f8f7"
TEXT = "#182720"
MUTED = "#4a5d54"
BORDER = "#cbd7d1"
SUBTLE_BORDER = "#dce5e0"
ACCENT = "#176658"
SELECTED = "#d8eee6"
FOCUS = "#287c6c"
FONT = "Segoe UI"


def brand_mark(parent, tk, scale):
    """Draw the EvalProof E/check monogram at the current Tk scale."""
    size = round(28 * scale)
    mark = tk.Canvas(parent, width=size, height=size, borderwidth=0, highlightthickness=0,
                     background=CANVAS, takefocus=False)

    def points(*coords):
        return [coord * size / 28 for coord in coords]

    mark.create_polygon(*points(5, 0, 23, 0, 28, 5, 28, 23, 23, 28, 5, 28, 0, 23, 0, 5), fill=ACCENT)
    for stroke in (
        (18, 7, 8, 7, 8, 20, 10.4, 20),
        (8, 13.5, 12.5, 13.5),
        (12.4, 16.6, 15.6, 19.8, 21.7, 13.7),
    ):
        mark.create_line(*points(*stroke), fill=SURFACE, width=2.25 * scale,
                         capstyle="round", joinstyle="round")
    return mark


def apply_theme(window, ttk):
    window.configure(background=CANVAS)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure(".", font=(FONT, 10), background=SURFACE, foreground=TEXT)
    style.configure("Canvas.TFrame", background=CANVAS)
    style.configure("Brand.TLabel", background=CANVAS, foreground=TEXT, font=(FONT, 13, "bold"))
    style.configure("RailCaption.TLabel", background=CANVAS, foreground=MUTED, font=(FONT, 8, "bold"))
    style.configure("Status.TLabel", background=CANVAS, foreground=MUTED, font=(FONT, 9, "bold"))
    style.configure("PageTitle.TLabel", foreground=TEXT, font=(FONT, 20, "bold"))
    style.configure("Section.TLabel", foreground=TEXT, font=(FONT, 11, "bold"))
    style.configure("Muted.TLabel", foreground=MUTED, font=(FONT, 9))
    style.configure("Inset.TFrame", background=STRIPE)
    style.configure("Inset.TLabel", background=STRIPE, foreground=MUTED, font=(FONT, 9))
    style.configure("Inspect.TFrame", background=STRIPE)
    style.configure("InspectHeading.TLabel", background=STRIPE, foreground=TEXT, font=(FONT, 10, "bold"))
    style.configure("InspectValue.TLabel", background=STRIPE, foreground=TEXT, font=(FONT, 15, "bold"))
    style.configure("Workspace.TNotebook", borderwidth=0, padding=0, bordercolor=SURFACE,
                    lightcolor=SURFACE, darkcolor=SURFACE, background=SURFACE)
    style.layout("Workspace.TNotebook.Tab", [])

    style.configure("TButton", padding=(11, 5), bordercolor=BORDER, background=SURFACE, focusthickness=2,
                    lightcolor=SURFACE, darkcolor=SURFACE)
    style.map("TButton", background=[("disabled", STRIPE), ("pressed", SELECTED), ("active", STRIPE)],
              foreground=[("disabled", "#6b7d73")], bordercolor=[("focus", FOCUS)])
    style.configure("Accent.TButton", background=ACCENT, foreground=SURFACE, bordercolor=ACCENT,
                    padding=(14, 5), focusthickness=2, focuscolor=SURFACE)
    style.map("Accent.TButton", background=[("disabled", "#dce7e2"), ("pressed", "#0d5144"),
                                         ("active", "#217667")],
              foreground=[("disabled", MUTED), ("!disabled", SURFACE)],
              bordercolor=[("focus", "#092f27"), ("disabled", BORDER)])
    style.configure("Nav.TButton", anchor="w", padding=(10, 7), background=CANVAS, bordercolor=CANVAS,
                    lightcolor=CANVAS, darkcolor=CANVAS, foreground=MUTED, focuscolor=FOCUS)
    style.map("Nav.TButton", background=[("active", STRIPE)], bordercolor=[("focus", FOCUS)])
    style.configure("Current.Nav.TButton", background=SELECTED, bordercolor=SELECTED,
                    lightcolor=SELECTED, darkcolor=SELECTED, foreground=ACCENT, font=(FONT, 10, "bold"))
    style.map("Current.Nav.TButton", background=[("!disabled", SELECTED)],
              foreground=[("!disabled", ACCENT)], bordercolor=[("focus", FOCUS)])
    style.configure("TEntry", fieldbackground=SURFACE, bordercolor=BORDER, padding=(7, 4))
    style.map("TEntry", fieldbackground=[("readonly", STRIPE)], bordercolor=[("focus", FOCUS)])
    style.configure("TCombobox", fieldbackground=SURFACE, bordercolor=BORDER, padding=(6, 3))
    style.map("TCombobox", fieldbackground=[("readonly", STRIPE)], bordercolor=[("focus", FOCUS)])
    style.configure("TSeparator", background=SUBTLE_BORDER)
    style.configure("TScrollbar", background="#d5e0db", troughcolor=STRIPE, bordercolor=BORDER,
                    arrowcolor=MUTED, gripcount=0)
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#dce7e2",
                    bordercolor=BORDER)

    rowheight = max(26, round(21 * float(window.tk.call("tk", "scaling"))))
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT,
                    bordercolor=SUBTLE_BORDER, rowheight=rowheight)
    style.configure("Treeview.Heading", background=STRIPE, foreground=MUTED, bordercolor=BORDER,
                    relief="flat", padding=(8, 6), font=(FONT, 9, "bold"))
    style.map("Treeview", background=[("selected", SELECTED)],
              foreground=[("selected", TEXT)], bordercolor=[("focus", FOCUS)])


def insert_row(table, index, values, iid=None, tag=None):
    tags = ("stripe",) if index % 2 else ()
    return table.insert("", "end", iid=iid, values=values, tags=tags + ((tag,) if tag else ()))
