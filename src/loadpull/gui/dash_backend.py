"""
Dash/Plotly live-plot backend.

Starts a local Dash server in a background thread and opens the viewer
in the default browser. Reads wal.jsonl on a polling interval to update
plots. Exposes an Abort button that sets is_aborted for the runner to
check.

Plot layout is driven by the test script's PLOTS list:

    PLOTS = [
        {"title": "S-Parameters", "type": "line",   "x": "freq_hz", "y": ["S11_real", "S21_real"]},
        {"title": "Load Gamma",   "type": "smith",  "data": "gamma"},
        {"title": "Power",        "type": "polar",  "r": "Pout_dBm", "theta": "phase_deg"},
        {"title": "PAE Contour",  "type": "contour","x": "tuner_x",  "y": "tuner_y", "z": "PAE"},
    ]

Supported plot types: "line", "smith", "polar", "contour"
"""

from __future__ import annotations

import json
import math
import threading
import time
import webbrowser
from pathlib import Path

import dash
from dash import dcc, html, Input, Output, State
import plotly.graph_objects as go

_PORT = 8050
_POLL_INTERVAL_MS = 2000


_CARD  = {"background": "#fff", "border": "1px solid #ddd",
          "borderRadius": "6px", "padding": "16px 20px", "marginBottom": "12px"}
_MONO  = {"fontFamily": "monospace", "fontSize": "13px"}
_BTN   = {"padding": "8px 28px", "fontSize": "14px", "borderRadius": "4px",
          "border": "none", "cursor": "pointer"}


class DashBackend:

    def __init__(self, verbose: bool = False):
        self._plots:              list[dict]              = []
        self._wal_path:           Path | None             = None
        self._preflight_info:     dict                    = {}
        self._aborted             = False
        self._complete            = False
        self._confirmed           = False
        self._running             = False
        self._verbose             = verbose
        self._last_records:       list[dict]              = []
        self._wal_lock            = threading.Lock()
        self._confirmation_event  = threading.Event()
        self._thread:             threading.Thread | None = None
        self._app:                dash.Dash | None        = None

    # ── PlotBackend protocol ──────────────────────────────────────────────────

    @property
    def is_aborted(self) -> bool:
        return self._aborted

    def await_confirmation(self, info: dict, plots: list[dict]) -> bool:
        """Show preflight report in browser and block until Run or Cancel."""
        self._preflight_info = info
        self._plots          = plots
        self._app            = self._build_app()

        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

        self._wait_for_server()
        webbrowser.open(f"http://localhost:{_PORT}")

        self._confirmation_event.wait()
        return self._confirmed

    def start(self, wal_path: Path) -> None:
        """Record wal path — server is already running from await_confirmation."""
        self._wal_path = wal_path
        self._running  = True

    def stop(self) -> None:
        """Best-effort shutdown. Daemon thread exits with the process."""
        pass

    def notify_complete(self) -> None:
        # Acquire lock so no background thread can have the WAL open when the
        # runner deletes it immediately after this method returns.
        with self._wal_lock:
            if self._wal_path is not None and self._wal_path.exists():
                self._read_wal_nolock()
            self._complete = True

    # ── Internal ──────────────────────────────────────────────────────────────

    def _serve(self) -> None:
        if not self._verbose:
            import logging as _logging
            _logging.getLogger("werkzeug").setLevel(_logging.ERROR)
            _logging.getLogger("dash").setLevel(_logging.ERROR)
            self._app.server.logger.setLevel(_logging.ERROR)
        self._app.run(
            host="127.0.0.1",
            port=_PORT,
            debug=False,
            use_reloader=False,
        )

    def _wait_for_server(self, timeout_s: float = 10.0) -> None:
        import urllib.request
        import urllib.error

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"http://localhost:{_PORT}", timeout=0.5)
                return
            except (urllib.error.URLError, OSError):
                time.sleep(0.1)

    def _read_wal_nolock(self) -> list[dict]:
        """Read WAL records without acquiring _wal_lock. Caller must hold it."""
        if self._wal_path is None or not self._wal_path.exists() or self._complete:
            return self._last_records
        all_lines = []
        try:
            with self._wal_path.open() as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            all_lines.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
        except OSError:
            return self._last_records

        # Find the last plot-reset sentinel and discard everything before it
        last_reset = -1
        for i, rec in enumerate(all_lines):
            if rec.get("__plot_reset__"):
                last_reset = i
        records = [r for r in all_lines[last_reset + 1:] if "__plot_reset__" not in r]

        if records:
            self._last_records = records
        return self._last_records

    def _read_wal(self) -> list[dict]:
        """Read WAL records, caching the last successful read.

        After the test ends the WAL is deleted, but this method returns
        the cached records so plots stay populated until the user exits.
        """
        with self._wal_lock:
            return self._read_wal_nolock()

    # ── Dash app ──────────────────────────────────────────────────────────────

    def _build_app(self) -> dash.Dash:
        app = dash.Dash(__name__, update_title=None, suppress_callback_exceptions=True)
        app.title = "loadpull — live plot"

        # Silently swallow stale-tab callback requests (e.g. old tab with a
        # different plot count polling a new server instance).
        @app.server.errorhandler(Exception)
        def _handle_any(e):
            return {"status": "error", "message": str(e)}, 500
        app.layout = html.Div([
            dcc.Store(id="view-store", data="preflight"),
            dcc.Store(id="aborted-store", data=False),
            dcc.Interval(id="interval", interval=_POLL_INTERVAL_MS, n_intervals=0),
            html.Div(id="preflight-view", children=self._build_preflight_view()),
            html.Div(id="running-view",   children=self._build_running_view(),
                     style={"display": "none"}),
        ], style={"fontFamily": "sans-serif", "maxWidth": "1400px",
                  "margin": "0 auto", "padding": "16px"})
        self._register_callbacks(app)
        return app

    def _build_preflight_view(self) -> list:
        info      = self._preflight_info
        name      = info.get("test_name", "")
        bench     = info.get("bench_name", "")
        mock      = info.get("mock", False)
        instrs    = info.get("instruments", [])
        shutdown  = info.get("shutdown_lines", [])
        points    = info.get("point_count", 0)
        est       = info.get("estimated_str", "")
        spp       = info.get("seconds_per_point", 0)
        run_dir   = info.get("run_dir", "")
        mock_tag  = "  [MOCK — no hardware]" if mock else ""

        def _reach_cell(reachable, detail):
            if reachable is None:
                return html.Td("—", style={"color": "#aaa", "paddingLeft": "12px",
                                           "fontSize": "13px"})
            if reachable:
                return html.Td("✓", style={"color": "green", "paddingLeft": "12px"})
            return html.Td(
                [html.Span("✗", style={"color": "red"}),
                 html.Span(f"  {detail}", style={"color": "#c0392b",
                                                  "fontSize": "11px",
                                                  "marginLeft": "6px"})],
                style={"paddingLeft": "12px"},
            )

        instr_rows = [
            html.Tr([
                html.Td(i["name"],    style={**_MONO, "paddingRight": "24px"}),
                html.Td(i["driver"],  style={**_MONO, "paddingRight": "24px"}),
                html.Td(i["address"], style=_MONO),
                html.Td("✓", style={"color": "green", "paddingLeft": "12px"}),
                _reach_cell(i.get("reachable"), i.get("reach_detail", "")),
            ])
            for i in instrs
        ]

        instr_header = html.Tr([
            html.Th("Name",       style={**_MONO, "paddingRight": "24px",
                                         "fontWeight": "bold", "paddingBottom": "6px"}),
            html.Th("Driver",     style={**_MONO, "paddingRight": "24px",
                                         "fontWeight": "bold", "paddingBottom": "6px"}),
            html.Th("Address",    style={**_MONO, "fontWeight": "bold",
                                         "paddingBottom": "6px"}),
            html.Th("Configured", style={"paddingLeft": "12px", "fontWeight": "bold",
                                         "paddingBottom": "6px", "fontSize": "13px"}),
            html.Th("Reachable",  style={"paddingLeft": "12px", "fontWeight": "bold",
                                         "paddingBottom": "6px", "fontSize": "13px"}),
        ])

        shutdown_text = "\n".join(shutdown) if shutdown else "(empty — no shutdown actions)"

        return [
            html.Div([
                html.H2(f"PREFLIGHT: {name}{mock_tag}",
                        style={"margin": "0 0 4px 0", "fontSize": "18px"}),
                html.P(f"Bench: {bench}",
                       style={"margin": "0", "color": "#555"}),
            ], style=_CARD),

            html.Div([
                html.H4("Instruments", style={"margin": "0 0 10px 0"}),
                html.Table(
                    [html.Thead(instr_header), html.Tbody(instr_rows)],
                    style={"borderCollapse": "collapse", "width": "100%"},
                ),
            ], style=_CARD),

            html.Div([
                html.H4("Shutdown sequence", style={"margin": "0 0 10px 0"}),
                html.Pre(shutdown_text, style={**_MONO, "margin": "0",
                                               "whiteSpace": "pre-wrap"}),
            ], style=_CARD),

            html.Div([
                html.Span(f"Estimated points: {points}",
                          style={"marginRight": "32px"}),
                html.Span(f"Estimated duration: {est}  ({spp}s/point)"),
                html.Br(),
                html.Span(f"Output: {run_dir}",
                          style={"color": "#555", "fontSize": "12px"}),
            ], style=_CARD),

            html.Div([
                html.Button("Run", id="run-btn",
                            style={**_BTN, "background": "#2ecc71", "color": "#fff",
                                   "marginRight": "12px"}),
                html.Button("Cancel", id="cancel-btn",
                            style={**_BTN, "background": "#e74c3c", "color": "#fff"}),
                html.Span("", id="confirm-msg",
                          style={"marginLeft": "16px", "color": "#888"}),
            ], style={**_CARD, "display": "flex", "alignItems": "center"}),
        ]

    def _build_running_view(self) -> list:
        graph_ids = [f"plot-{i}" for i in range(len(self._plots))]

        return [
            html.Div([
                html.Span("Running...", id="status-label",
                          style={"fontWeight": "bold"}),
                html.Span("Points: 0", id="point-label",
                          style={"marginLeft": "auto"}),
            ], style={"display": "flex", "padding": "8px 12px", "marginBottom": "8px",
                      "background": "#f5f5f5", "borderRadius": "4px"}),

            html.Div(
                [dcc.Graph(id=gid, style={"flex": "1", "minWidth": "320px"})
                 for gid in graph_ids],
                style={"display": "flex", "flexWrap": "wrap", "gap": "8px"},
            ),

            html.Div([
                html.Button("Abort", id="abort-btn",
                            style={**_BTN, "background": "#e74c3c", "color": "#fff",
                                   "marginLeft": "auto"}),
                html.Button("Exit", id="exit-btn",
                            style={**_BTN, "background": "#555", "color": "#fff",
                                   "marginLeft": "8px", "display": "none"}),
                html.Div(id="_exit_sink", style={"display": "none"}),
            ], style={"display": "flex", "marginTop": "8px", "alignItems": "center"}),
        ]

    def _register_callbacks(self, app: dash.Dash) -> None:
        graph_ids = [f"plot-{i}" for i in range(len(self._plots))]
        n_plots   = len(self._plots)

        # ── View switching ────────────────────────────────────────────────────

        @app.callback(
            Output("preflight-view", "style"),
            Output("running-view",   "style"),
            Input("view-store", "data"),
        )
        def switch_view(view):
            if view == "running":
                return {"display": "none"}, {"display": "block"}
            return {"display": "block"}, {"display": "none"}

        # ── Run button ────────────────────────────────────────────────────────

        @app.callback(
            Output("view-store",   "data"),
            Output("run-btn",      "disabled"),
            Output("cancel-btn",   "disabled"),
            Output("confirm-msg",  "children"),
            Input("run-btn",       "n_clicks"),
            prevent_initial_call=True,
        )
        def on_run(n_clicks):
            self._confirmed = True
            self._confirmation_event.set()
            return "running", True, True, ""

        # ── Cancel button ─────────────────────────────────────────────────────

        @app.callback(
            Output("run-btn",     "disabled", allow_duplicate=True),
            Output("cancel-btn",  "disabled", allow_duplicate=True),
            Output("confirm-msg", "children", allow_duplicate=True),
            Input("cancel-btn",   "n_clicks"),
            prevent_initial_call=True,
        )
        def on_cancel(n_clicks):
            self._confirmed = False
            self._aborted   = True
            self._confirmation_event.set()
            return True, True, "Cancelled."

        # ── Plot updates + exit button visibility ─────────────────────────────

        figure_outputs = [Output(gid, "figure") for gid in graph_ids] if n_plots > 0 else []

        @app.callback(
            figure_outputs
            + [Output("status-label", "children"),
               Output("point-label",  "children"),
               Output("exit-btn",     "style"),
               Output("view-store",   "data", allow_duplicate=True)],
            Input("interval",     "n_intervals"),
            State("view-store",   "data"),
            prevent_initial_call=True,
        )
        def update_running(n, view):
            # If server is running but browser refreshed back to preflight, fix it
            if self._running and view != "running":
                view = "running"
            if view != "running":
                raise dash.exceptions.PreventUpdate
            records   = self._read_wal()
            complete  = self._complete
            status    = "Complete — data saved." if complete else "Running..."
            points    = f"Points: {len(records)}"
            exit_style = {**_BTN, "background": "#2ecc71", "color": "#fff",
                          "marginLeft": "8px", "display": "inline-block"} if complete \
                         else {**_BTN, "display": "none"}
            figures = [self._make_figure(self._plots[i], records)
                       for i in range(n_plots)]
            return figures + [status, points, exit_style, "running"]

        # ── Abort button ──────────────────────────────────────────────────────

        @app.callback(
            Output("aborted-store", "data"),
            Output("abort-btn",     "disabled"),
            Input("abort-btn",      "n_clicks"),
            State("aborted-store",  "data"),
            prevent_initial_call=True,
        )
        def on_abort(n_clicks, already_aborted):
            if not already_aborted:
                self._aborted = True
            return True, True

        # ── Exit button — closes the tab ──────────────────────────────────────

        app.clientside_callback(
            "function(n) { if (n) { window.close(); } return ''; }",
            Output("_exit_sink", "children"),
            Input("exit-btn",    "n_clicks"),
            prevent_initial_call=True,
        )

    # ── Figure builders ───────────────────────────────────────────────────────

    @staticmethod
    def _filter(records: list[dict], spec: dict, *required_keys: str) -> list[dict]:
        """Return records that contain all required keys.

        If the spec has a "group" field, only records matching that group
        are considered. Otherwise all records are searched.
        """
        group = spec.get("group")
        out = []
        for r in records:
            if group and r.get("group") != group:
                continue
            if all(k in r for k in required_keys):
                out.append(r)
        return out

    def _make_figure(self, spec: dict, records: list[dict]) -> go.Figure:
        plot_type = spec.get("type", "line")
        if plot_type == "smith":
            return self._figure_smith(spec, records)
        elif plot_type == "smith_contour":
            return self._figure_smith_contour(spec, records)
        elif plot_type == "polar":
            return self._figure_polar(spec, records)
        elif plot_type == "contour":
            return self._figure_contour(spec, records)
        else:
            return self._figure_line(spec, records)

    def _figure_line(self, spec: dict, records: list[dict]) -> go.Figure:
        """Line chart.

        Spec keys:
            x (str)                  — x-axis field name
            x_scale (float)          — divide x values by this before plotting (e.g. 1e9 → GHz)
            x_label (str)            — x-axis label (defaults to x field name)
            y_label (str)            — y-axis label (defaults to "dB" for dB_pairs, "" otherwise)
            y (str | list[str])      — direct field(s) for y-axis
            dB_pairs (list of pairs) — compute 20·log10(|S|) from [real, imag] pairs.
                                       e.g. [["S11_real","S11_imag"], ["S21_real","S21_imag"]]
        """
        x_key    = spec.get("x", "")
        x_scale  = spec.get("x_scale", 1.0)
        x_label  = spec.get("x_label", x_key)
        y_fields = spec.get("y", [])
        dB_pairs = spec.get("dB_pairs", [])
        if isinstance(y_fields, str):
            y_fields = [y_fields]

        fig     = go.Figure()
        y_label = spec.get("y_label", "")

        # Direct y fields
        for y_key in y_fields:
            rows = self._filter(records, spec, x_key, y_key)
            if rows:
                fig.add_trace(go.Scatter(
                    x      = [r[x_key] / x_scale for r in rows],
                    y      = [r[y_key] for r in rows],
                    mode   = "lines+markers",
                    name   = y_key,
                    marker = dict(size=4),
                    line   = dict(width=1.5),
                ))

        # dB magnitude pairs: 20·log10(sqrt(real² + imag²))
        for pair in dB_pairs:
            if len(pair) != 2:
                continue
            real_key, imag_key = pair
            rows = self._filter(records, spec, x_key, real_key, imag_key)
            if rows:
                dbs  = [20.0 * math.log10(
                            math.sqrt(r[real_key]**2 + r[imag_key]**2) + 1e-12)
                        for r in rows]
                name = real_key.replace("_real", "") + " (dB)"
                fig.add_trace(go.Scatter(
                    x      = [r[x_key] / x_scale for r in rows],
                    y      = dbs,
                    mode   = "lines+markers",
                    name   = name,
                    marker = dict(size=4),
                    line   = dict(width=1.5),
                ))

        fig.update_layout(
            title       = spec.get("title", ""),
            xaxis_title = x_label,
            yaxis_title = y_label,
            margin      = dict(t=40, b=40, l=50, r=20),
            legend      = dict(font=dict(size=10)),
        )
        return fig

    @staticmethod
    def _gamma_to_z(
        reals: list, imags: list, zvals: list | None = None
    ) -> tuple[list, list, list]:
        """Convert reflection coefficients Γ to normalized impedance Z/Z0.

        Points with |Γ| >= 1 (outside the Smith chart) are dropped.
        If zvals is provided, corresponding entries are kept in sync.

        Returns (z_reals, z_imags, z_zvals).
        """
        out_r, out_i, out_z = [], [], []
        for idx, (r, i) in enumerate(zip(reals, imags)):
            g = complex(r, i)
            if abs(g) >= 1.0:
                continue
            z = (1.0 + g) / (1.0 - g)
            out_r.append(z.real)
            out_i.append(z.imag)
            if zvals is not None:
                out_z.append(zvals[idx])
        return out_r, out_i, out_z

    def _figure_smith(self, spec: dict, records: list[dict]) -> go.Figure:
        """Smith chart scatter.

        Spec keys:
            data (str)       — field prefix, expands to {data}_real / {data}_imag
            real (str)       — explicit real field (alternative to data)
            imag (str)       — explicit imag field (alternative to data)
            domain (str)     — "gamma" (convert Γ→Z) or "impedance" (default, pass through)
        """
        data_key = spec.get("data", "")
        real_key = f"{data_key}_real" if data_key else spec.get("real", "")
        imag_key = f"{data_key}_imag" if data_key else spec.get("imag", "")
        domain   = spec.get("domain", "impedance")

        rows  = self._filter(records, spec, real_key, imag_key)
        reals = [r[real_key] for r in rows]
        imags = [r[imag_key] for r in rows]

        if domain == "gamma":
            reals, imags, _ = self._gamma_to_z(reals, imags)

        fig = go.Figure()
        if reals:
            fig.add_trace(go.Scattersmith(
                real   = reals,
                imag   = imags,
                mode   = "markers",
                marker = dict(size=6, opacity=0.8),
                name   = data_key or "Γ",
            ))

        fig.update_layout(
            title  = spec.get("title", ""),
            margin = dict(t=40, b=20, l=20, r=20),
        )
        return fig

    def _figure_smith_contour(self, spec: dict, records: list[dict]) -> go.Figure:
        """Colour-coded scatter on a Smith chart — for load-pull contours.

        Spec keys:
            x (str)      — gamma_real (or impedance real) field
            y (str)      — gamma_imag (or impedance imag) field
            z (str)      — metric field (PAE, Pout, etc.)
            domain (str) — "gamma" (convert Γ→Z) or "impedance" (default)
        """
        x_key  = spec.get("x", "")
        y_key  = spec.get("y", "")
        z_key  = spec.get("z", "")
        domain = spec.get("domain", "impedance")

        rows  = self._filter(records, spec, x_key, y_key, z_key)
        xs    = [r[x_key] for r in rows]
        ys    = [r[y_key] for r in rows]
        zs    = [r[z_key] for r in rows]

        if domain == "gamma":
            xs, ys, zs = self._gamma_to_z(xs, ys, zs)

        fig = go.Figure()
        if xs:
            fig.add_trace(go.Scattersmith(
                real   = xs,
                imag   = ys,
                mode   = "markers",
                marker = dict(
                    color      = zs,
                    colorscale = "Viridis",
                    showscale  = True,
                    size       = 10,
                    opacity    = 0.85,
                    colorbar   = dict(title=dict(text=z_key, side="right")),
                ),
                name = z_key,
            ))

        fig.update_layout(
            title  = spec.get("title", ""),
            margin = dict(t=40, b=20, l=20, r=60),
        )
        return fig

    def _figure_polar(self, spec: dict, records: list[dict]) -> go.Figure:
        """Polar chart. Spec keys: r (str), theta (str, degrees)."""
        r_key     = spec.get("r", "")
        theta_key = spec.get("theta", "")

        rows   = self._filter(records, spec, r_key, theta_key)
        rs     = [r[r_key]     for r in rows]
        thetas = [r[theta_key] for r in rows]

        fig = go.Figure()
        if rs:
            fig.add_trace(go.Scatterpolar(
                r      = rs,
                theta  = thetas,
                mode   = "markers",
                marker = dict(size=6, opacity=0.8),
                name   = r_key,
            ))

        fig.update_layout(
            title  = spec.get("title", ""),
            margin = dict(t=40, b=20, l=20, r=20),
            polar  = dict(angularaxis=dict(direction="counterclockwise")),
        )
        return fig

    def _figure_contour(self, spec: dict, records: list[dict]) -> go.Figure:
        """Scatter-colour plot (upgrades to filled contour when >= 9 points).

        Spec keys: x (str), y (str), z (str).
        """
        x_key = spec.get("x", "")
        y_key = spec.get("y", "")
        z_key = spec.get("z", "")

        rows = self._filter(records, spec, x_key, y_key, z_key)
        xs   = [r[x_key] for r in rows]
        ys   = [r[y_key] for r in rows]
        zs   = [r[z_key] for r in rows]

        fig = go.Figure()

        if not xs:
            pass  # no data yet — return empty figure

        elif len(xs) >= 9:
            # Enough points — attempt a filled contour on an interpolated grid
            try:
                import numpy as np
                from scipy.interpolate import griddata

                xi = np.linspace(min(xs), max(xs), 50)
                yi = np.linspace(min(ys), max(ys), 50)
                zi = griddata((xs, ys), zs, (xi[None, :], yi[:, None]), method="linear")

                fig.add_trace(go.Contour(
                    x          = xi,
                    y          = yi,
                    z          = zi,
                    colorscale = "Viridis",
                    colorbar   = dict(title=dict(text=z_key, side="right")),
                    contours   = dict(showlabels=True, labelfont=dict(size=9)),
                ))
                # Overlay raw measurement points
                fig.add_trace(go.Scatter(
                    x      = xs,
                    y      = ys,
                    mode   = "markers",
                    marker = dict(size=5, color="white", line=dict(width=1, color="black")),
                    name   = "measured",
                    showlegend = False,
                ))
            except Exception:
                # scipy not available or interpolation failed — fall back to scatter
                fig.add_trace(self._scatter_colour(xs, ys, zs, z_key))
        else:  # 1–8 points
            fig.add_trace(self._scatter_colour(xs, ys, zs, z_key))

        fig.update_layout(
            title       = spec.get("title", ""),
            xaxis_title = x_key,
            yaxis_title = y_key,
            margin      = dict(t=40, b=40, l=50, r=20),
        )
        return fig

    @staticmethod
    def _scatter_colour(
        xs: list, ys: list, zs: list, z_label: str
    ) -> go.Scatter:
        """Colour-coded scatter — fallback when too few points for contour."""
        return go.Scatter(
            x      = xs,
            y      = ys,
            mode   = "markers",
            marker = dict(
                color      = zs,
                colorscale = "Viridis",
                showscale  = True,
                size       = 10,
                colorbar   = dict(title=dict(text=z_label, side="right")),
            ),
            name = z_label,
        )
