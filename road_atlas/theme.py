"""Shared colors and Plotly styling."""

from pathlib import Path

from plotly.colors import get_colorscale

COLORS = {
    "ink": "#172e43",
    "muted": "#4e6171",
    "paper": "#ffffff",
    "line": "#cbd2d5",
    "control-border": "#818f98",
    "control-fill": "#edf3f7",
    "control-hover": "#e2ebf1",
    "control-active": "#d4e2eb",
    "link": "#234e70",
    "focus": "#b15d16",
    "alert": "#954a27",
    "masthead": "#152c40",
    "accent": "#d59a53",
    "map-water": "#e5eeea",
}
PLOT_LAYOUT = dict(
    font=dict(family="Inter, Arial, sans-serif", size=14, color=COLORS["ink"]),
    hoverlabel=dict(bgcolor=COLORS["paper"], font_size=14),
    paper_bgcolor=COLORS["paper"],
    plot_bgcolor=COLORS["paper"],
)
COLLISION_COUNT_SCALE = get_colorscale("Cividis_r")


def index_template(template):
    # Keep these styles in the head so the first render uses the same theme.
    palette = ":root{" + "".join(f"--{role}:{color};" for role, color in COLORS.items()) + "}"
    styles = Path(__file__).with_name("dashboard.css").read_text(encoding="utf-8")
    return template.replace("</head>", f"<style>{palette}{styles}</style></head>").replace(
        "<html>", '<html lang="en">'
    )
