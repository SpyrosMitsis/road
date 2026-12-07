"""Road Safety Atlas entry point for local runs and WSGI servers."""

from dash import Dash

from road_atlas.callbacks import register_callbacks
from road_atlas.layout import build_layout
from road_atlas.map_data import map_request
from road_atlas.theme import index_template

app = Dash(__name__, title="Road Safety Atlas", suppress_callback_exceptions=True)
server = app.server
server.add_url_rule("/hex-data", "hex_data", map_request)
app.index_string = index_template(app.index_string)
app.layout = build_layout(app)
register_callbacks(app)


if __name__ == "__main__":
    app.run(debug=False)
