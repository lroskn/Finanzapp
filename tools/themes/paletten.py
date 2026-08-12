"""Die vier Themes, je hell und dunkel. Erster Entwurf, wird gemessen."""

THEMES = {
    # ------------------------------------------------------------ Nachtblau
    # Unverändert der Bestand aus base.html — er ist die Referenz, gegen die
    # die drei neuen antreten müssen.
    "nachtblau": {
        "light": {
            "page": "#eef2f9", "bg": "#ffffff", "fg": "#161c2b",
            "muted": "#5f6b85", "line": "#e3e8f1",
            "neg": "#b91c1c", "pos": "#15803d",
            "head-top": "#171d33", "head-bottom": "#3b456b",
            "head-fg": "#ffffff", "curve": "#d5deff",
            "ring-1": "#0d366b", "ring-2": "#1c5cab", "ring-3": "#2a78d6",
            "ring-4": "#5598e7", "ring-5": "#86b6ef", "ring-rest": "#898781",
        },
        "dark": {
            "page": "#0d1017", "bg": "#171b24", "fg": "#e8eaf0",
            "muted": "#98a2b8", "line": "#272d3a",
            "neg": "#f87171", "pos": "#4ade80",
            "head-top": "#10152a", "head-bottom": "#2b3455",
            "head-fg": "#ffffff", "curve": "#d5deff",
            "ring-1": "#cde2fb", "ring-2": "#86b6ef", "ring-3": "#3987e5",
            "ring-4": "#256abf", "ring-5": "#184f95", "ring-rest": "#898781",
        },
    },
    # -------------------------------------------------------------- Graphit
    # Neutrale Flächen, Rampe in Bronze. Ohne die warme Rampe wäre sie von
    # --ring-rest nicht zu unterscheiden.
    "graphit": {
        "light": {
            "page": "#f1f1ef", "bg": "#ffffff", "fg": "#1c1c1a",
            "muted": "#63635e", "line": "#e5e5e1",
            "neg": "#b91c1c", "pos": "#15803d",
            "head-top": "#232320", "head-bottom": "#4d4d47",
            "head-fg": "#ffffff", "curve": "#e8e2d2",
            "ring-1": "#4a320f", "ring-2": "#7c541e", "ring-3": "#9f6e2b",
            "ring-4": "#c9882c", "ring-5": "#dea960", "ring-rest": "#898781",
        },
        "dark": {
            "page": "#111110", "bg": "#1c1c1a", "fg": "#ececea",
            "muted": "#a0a09a", "line": "#2e2e2b",
            "neg": "#f87171", "pos": "#4ade80",
            "head-top": "#171715", "head-bottom": "#3a3a35",
            "head-fg": "#ffffff", "curve": "#e8e2d2",
            "ring-1": "#f4ddbb", "ring-2": "#dea960", "ring-3": "#b57926",
            "ring-4": "#8c6226", "ring-5": "#6b4919", "ring-rest": "#898781",
        },
    },
    # ----------------------------------------------------------------- Moos
    "moos": {
        "light": {
            "page": "#ecf3ee", "bg": "#ffffff", "fg": "#13211a",
            "muted": "#566b5f", "line": "#dfe9e2",
            "neg": "#b91c1c", "pos": "#15803d",
            "head-top": "#122217", "head-bottom": "#33513f",
            "head-fg": "#ffffff", "curve": "#d2f0dd",
            "ring-1": "#1b3e2c", "ring-2": "#30674b", "ring-3": "#418563",
            "ring-4": "#4ba679", "ring-5": "#75c29c", "ring-rest": "#898781",
        },
        "dark": {
            "page": "#0b120e", "bg": "#151d18", "fg": "#e6ede9",
            "muted": "#94a89c", "line": "#252f29",
            "neg": "#f87171", "pos": "#4ade80",
            "head-top": "#0d1712", "head-bottom": "#28402f",
            "head-fg": "#ffffff", "curve": "#d2f0dd",
            "ring-1": "#c5e7d6", "ring-2": "#75c29c", "ring-3": "#43966c",
            "ring-4": "#3a7558", "ring-5": "#2a5941", "ring-rest": "#898781",
        },
    },
    # ------------------------------------------------------------- Pflaume
    "pflaume": {
        "light": {
            "page": "#f3eef7", "bg": "#ffffff", "fg": "#1e1526",
            "muted": "#68597a", "line": "#e8dff0",
            "neg": "#b91c1c", "pos": "#15803d",
            "head-top": "#241730", "head-bottom": "#4b3a5e",
            "head-fg": "#ffffff", "curve": "#e6d6f7",
            "ring-1": "#502360", "ring-2": "#853e9c", "ring-3": "#a25bba",
            "ring-4": "#ba7fce", "ring-5": "#cfa4dd", "ring-rest": "#898781",
        },
        "dark": {
            "page": "#100b15", "bg": "#1b1420", "fg": "#ece6f0",
            "muted": "#a496b3", "line": "#2c2233",
            "neg": "#f87171", "pos": "#4ade80",
            "head-top": "#170f1e", "head-bottom": "#38293f",
            "head-fg": "#ffffff", "curve": "#e6d6f7",
            "ring-1": "#eddaf3", "ring-2": "#cfa4dd", "ring-3": "#b16bc8",
            "ring-4": "#964aaf", "ring-5": "#733687", "ring-rest": "#898781",
        },
    },
}
