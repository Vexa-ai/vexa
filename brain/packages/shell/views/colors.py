from pkg import Colors


# ── Colours ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
# One name per role, (light, dark). Compiled to ui/colors.css, which host.html links before shell.css; shell.css and every ui file hold no colour of their own.
class ShellColors(Colors):
    # neutral greys, two text levels, red and amber badges, a green live dot
    bg = ("#fafafa", "#141414")                 # the page
    card = ("#ffffff", "#1b1b1b")
    hover = ("#f7f7f8", "#202020")              # a card row under the pointer
    band = ("#f4f4f5", "#1b1b1b")               # a muted strip: eyebrows, table heads
    sidebar = ("#f4f4f5", "#181818")
    sidebar_text = ("#18181b", "#ededed")
    sidebar_selected = ("#e4e4e7", "#262626")
    sidebar_hover = ("#ececee", "#202020")      # lighter than selected
    fill = ("#e9e9ec", "#262626")               # the sidebar's current item
    stale = ("#fdb022", "#fdb022")              # the “!” ring and the popup's heading
    stale_tint = ("#fdb0221f", "#fdb0221f")     # behind the words that no longer hold
    toast = ("#18181b", "#18181b")              # the copied pill, dark in both themes
    on_toast = ("#fafafa", "#fafafa")
    on_cover = ("#ffffff", "#ffffff")   # an icon and a badge on a card's cover band (white on the band, both themes)
    toast_ok = ("#86efac", "#86efac")           # its green check
    control = ("#f4f4f5", "#262626")            # a pill or segmented control
    inverse = ("#18181b", "#ededed")            # the avatar
    on_inverse = ("#ffffff", "#141414")
    border_subtle = ("#e4e4e7", "#242424")
    border = ("#e4e4e7", "#2a2a2a")
    text_1 = ("#18181b", "#ededed")
    text_2 = ("#3f3f46", "#d4d4d4")
    text_3 = ("#5f5f66", "#a3a3a3")             # muted: labels, counts, icons
    accent = ("#ad5d35", "#d8855c")             # focus ring, the graph's centre
    accent_hover = ("#9e4f28", "#e2946d")
    on_accent = ("#ffffff", "#241008")
    accent_text = ("#9e4f28", "#e09a76")
    accent_tint = ("#ad5d351f", "#d8855c24")
    flash = ("#ffd60a8c", "#ffcc0052")         # what just changed on a page, for a few seconds (compose.js flash)
    danger = ("#c9403a", "#e0645e")
    danger_text = ("#b91c1c", "#fca5a5")
    danger_tint = ("#fee2e2", "#3a1d1d")
    on_danger = ("#ffffff", "#ffffff")
    warning = ("#b8811f", "#d9a13c")
    warning_text = ("#92400e", "#fcd34d")
    warning_tint = ("#fef3c7", "#3a2e12")
    on_warning = ("#ffffff", "#1a1200")
    success = ("#16a34a", "#4ade80")
    success_text = ("#1b6e4e", "#5fc99a")
    success_tint = ("#2f9e721f", "#48b78724")
    on_success = ("#ffffff", "#08110c")
    info = ("#3b73d6", "#6ea8fe")
    info_text = ("#2d5fb8", "#8dbbff")          # links
    info_tint = ("#3b73d61f", "#6ea8fe24")
    on_info = ("#ffffff", "#ffffff")
    avatar_1 = ("#93c5fd", "#93c5fd")             # a person's initials in a list (pastels)
    avatar_2 = ("#fdba74", "#fdba74")
    avatar_3 = ("#c4b5fd", "#c4b5fd")
    avatar_4 = ("#86efac", "#86efac")
    avatar_5 = ("#f9a8d4", "#f9a8d4")
    avatar_6 = ("#fde68a", "#fde68a")
    on_avatar = ("#18181b", "#141414")
    meeting = ("#8b5fd6", "#b08cf0")
    meeting_text = ("#6e45c0", "#c4a6f5")
    meeting_tint = ("#8b5fd61f", "#b08cf024")
    series_1 = ("#2f6bd0", "#5b9cf5")           # Type colours: graph nodes, chips, eyebrows
    series_2 = ("#946213", "#d6a23a")
    series_3 = ("#1f845f", "#3fb68b")
    series_4 = ("#c03f72", "#e57aa3")
    series_5 = ("#16808f", "#3fbfd2")
    series_6 = ("#5f6676", "#a3a9b8")
    on_series = ("#ffffff", "#181818")
    chart_good = ("#0e9f8e", "#0e9f8e")         # a box's marks by what a value means: told apart by colour-blind readers too
    chart_wait = ("#cc8400", "#c98a1e")
    chart_bad = ("#a13fc0", "#b76fd8")
    chart_going = ("#257de0", "#5b9cf5")
    chart_off = ("#a1a1aa", "#63636b")
    scrim = ("#0000003d", "#00000052")
    shadow = ("#1f1e1d1f", "#00000066")
    contrast = [
        # text, 4.5:1
        ("text_1", "bg", 4.5), ("text_1", "card", 4.5), ("text_1", "control", 4.5), ("text_1", "band", 4.5), ("text_1", "hover", 4.5),
        ("text_2", "bg", 4.5), ("text_2", "card", 4.5), ("text_2", "band", 4.5),
        ("text_3", "bg", 4.5), ("text_3", "card", 4.5), ("text_3", "sidebar", 4.5),
        ("sidebar_text", "sidebar", 4.5), ("sidebar_text", "sidebar_selected", 4.5), ("sidebar_text", "sidebar_hover", 4.5),
        ("on_inverse", "inverse", 4.5), ("on_accent", "accent", 4.5),
        ("accent_text", "bg", 4.5), ("accent_text", "card", 4.5), ("info_text", "bg", 4.5), ("info_text", "card", 4.5),
        ("danger_text", "card", 4.5), ("warning_text", "card", 4.5), ("success_text", "card", 4.5), ("meeting_text", "card", 4.5),
        ("on_series", "series_1", 4.5), ("on_series", "series_2", 4.5), ("on_series", "series_3", 4.5),
        ("on_series", "series_4", 4.5), ("on_series", "series_5", 4.5), ("on_series", "series_6", 4.5),
        # controls and the focus ring, 3:1
        ("accent", "bg", 3), ("accent", "card", 3), ("accent", "sidebar", 3),
        ("info", "card", 3), ("danger", "card", 3), ("warning", "card", 3), ("success", "card", 3), ("meeting", "card", 3),
        ("series_1", "card", 3), ("series_2", "card", 3), ("series_3", "card", 3),
        ("chart_good", "card", 3), ("chart_wait", "card", 3), ("chart_bad", "card", 4.5), ("chart_going", "card", 3),
        ("series_4", "card", 3), ("series_5", "card", 3), ("series_6", "card", 3),
    ]
