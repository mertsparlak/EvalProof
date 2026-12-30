"""Shared visual styling for the native Tk desktop."""


CANVAS = "#eef2f1"
SURFACE = "#ffffff"
STRIPE = "#f5f8f7"
TEXT = "#182720"
MUTED = "#4a5d54"
BORDER = "#cbd7d1"
ACCENT = "#176658"
SELECTED = "#d8eee6"
FOCUS = "#287c6c"
FONT = "Segoe UI"


def apply_theme(window, ttk):
    window.configure(background=CANVAS)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure(".", font=(FONT, 10), background=SURFACE, foreground=TEXT)
    style.configure("Canvas.TFrame", background=CANVAS)
    style.configure("Brand.TLabel", background=CANVAS, foreground=TEXT, font=(FONT, 22, "bold"))
    style.configure("Status.TLabel", background=CANVAS, foreground=MUTED, font=(FONT, 9, "bold"))
    style.configure("Section.TLabel", foreground=TEXT, font=(FONT, 11, "bold"))
    style.configure("Muted.TLabel", foreground=MUTED, font=(FONT, 9))

    style.configure("TNotebook", background=CANVAS, bordercolor=BORDER, padding=0)
    style.configure("TNotebook.Tab", padding=(17, 8), foreground=MUTED, background=CANVAS,
                    font=(FONT, 10, "bold"))
    style.map("TNotebook.Tab", background=[("selected", SURFACE), ("active", SELECTED)],
              foreground=[("selected", ACCENT)], expand=[("selected", (0, 0, 0, 0))])

    style.configure("TButton", padding=(11, 5), bordercolor=BORDER, background=SURFACE, focusthickness=2)
    style.map("TButton", background=[("disabled", STRIPE), ("pressed", SELECTED), ("active", STRIPE)],
              foreground=[("disabled", "#6b7d73")], bordercolor=[("focus", FOCUS)])
    style.configure("Accent.TButton", background=ACCENT, foreground=SURFACE, bordercolor=ACCENT,
                    padding=(14, 5), focusthickness=2, focuscolor=SURFACE)
    style.map("Accent.TButton", background=[("disabled", "#dce7e2"), ("pressed", "#0d5144"),
                                         ("active", "#217667")],
              foreground=[("disabled", MUTED), ("!disabled", SURFACE)],
              bordercolor=[("focus", "#092f27"), ("disabled", BORDER)])
    style.configure("TEntry", fieldbackground=SURFACE, bordercolor=BORDER, padding=(7, 4))
    style.map("TEntry", fieldbackground=[("readonly", STRIPE)], bordercolor=[("focus", FOCUS)])
    style.configure("TCombobox", fieldbackground=SURFACE, bordercolor=BORDER, padding=(6, 3))
    style.map("TCombobox", fieldbackground=[("readonly", STRIPE)], bordercolor=[("focus", FOCUS)])
    style.configure("TSeparator", background=BORDER)
    style.configure("TScrollbar", background="#d5e0db", troughcolor=STRIPE, bordercolor=BORDER,
                    arrowcolor=MUTED, gripcount=0)
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#dce7e2",
                    bordercolor=BORDER)

    rowheight = max(26, round(21 * float(window.tk.call("tk", "scaling"))))
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT,
                    bordercolor=BORDER, rowheight=rowheight)
    style.configure("Treeview.Heading", background=STRIPE, foreground=MUTED, bordercolor=BORDER,
                    relief="flat", padding=(8, 6), font=(FONT, 9, "bold"))
    style.map("Treeview", background=[("selected", SELECTED)],
              foreground=[("selected", TEXT)], bordercolor=[("focus", FOCUS)])


def insert_row(table, index, values, iid=None):
    stripe = ("stripe",) if index % 2 else ()
    return table.insert("", "end", iid=iid, values=values, tags=stripe)
