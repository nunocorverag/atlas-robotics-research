"""Plotly figure builders shared by the Streamlit app and smoke test."""
import plotly.graph_objects as go
from atlas.codes import CODE_LABELS_ES, to_code


COLORS = {"sustained": "#426345", "open": "#9d793e", "acquired": "#62766a", "closed": "#a0442d"}
BACKGROUND = "#f6f4ee"
TEXT = "#262923"


def format_value(value):
    if value is None:
        return "sin dato"
    if isinstance(value, (int, float)):
        return f"{value:,.0f}"
    return str(value)


def axis_value(case: dict, field: str):
    value = case[field]
    if field in {"environment", "segment"}:
        return value
    return value


def build_map_figure(cases: list[dict], x_field: str, y_field: str, log_capital: bool = False):
    valid = [case for case in cases if axis_value(case, x_field) is not None and axis_value(case, y_field) is not None]
    figure = go.Figure()
    for outcome in COLORS:
        group = [case for case in valid if to_code("entity_status", case["outcome"]) == outcome]
        figure.add_trace(go.Scatter(
            x=[axis_value(case, x_field) for case in group],
            y=[axis_value(case, y_field) for case in group],
            mode="markers",
            name=CODE_LABELS_ES[outcome],
            marker={"size": 12, "color": COLORS[outcome], "line": {"color": "#151c24", "width": 1}},
            customdata=[[case["name"], case["who_pays"], case["method_id"] or "sin dato", format_value(case["capital_musd"]), CODE_LABELS_ES[to_code("entity_status", case["outcome"])], f'{case["source"]["file"]}: {case["source"]["quote"]}'] for case in group],
            hovertemplate="<b>%{customdata[0]}</b><br>Quién paga: %{customdata[1]}<br>Método: %{customdata[2]}<br>Capital MUSD: %{customdata[3]}<br>Desenlace: %{customdata[4]}<br>Fuente: %{customdata[5]}<extra></extra>",
        ))
    layout = {"paper_bgcolor": BACKGROUND, "plot_bgcolor": BACKGROUND, "font": {"color": TEXT}, "legend": {"title": "Desenlace"}, "margin": {"l": 40, "r": 20, "t": 40, "b": 40}}
    figure.update_layout(**layout)
    if log_capital and y_field == "capital_musd":
        figure.update_yaxes(type="log")
    if log_capital and x_field == "capital_musd":
        figure.update_xaxes(type="log")
    figure.update_xaxes(title=x_field)
    figure.update_yaxes(title=y_field, gridcolor="#27313d")
    return figure


def build_cash_figure(values: dict):
    from mockup.economics import cumulative_series
    months, rent, sell = cumulative_series(values)
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=months, y=rent, mode="lines", name="Rentar", line={"color": "#a0442d", "width": 3}))
    figure.add_trace(go.Scatter(x=months, y=sell, mode="lines", name="Comprar", line={"color": "#426345", "width": 3, "dash": "dash"}))
    figure.add_hline(y=0, line={"color": "#8c9384", "width": 1})
    figure.update_layout(paper_bgcolor=BACKGROUND, plot_bgcolor=BACKGROUND, font={"color": TEXT}, xaxis_title="Mes", yaxis_title="Efectivo acumulado por robot, USD", margin={"l": 40, "r": 20, "t": 40, "b": 40})
    figure.update_xaxes(gridcolor="#d8d9ce")
    figure.update_yaxes(gridcolor="#d8d9ce", tickformat=",")
    return figure
