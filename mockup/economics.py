"""Cash-flow calculations for the Agility Robotics simulator."""


DEFAULTS = {
    "materials_cost": 150000,
    "rent_revenue_year_1": 127000,
    "sale_price": 256000,
    "deployment_cost": 15000,
    "operating_cost_year": 15000,
    "contract_years": 5,
}


def first_year_cash(values: dict) -> tuple[int, int]:
    costs = values["materials_cost"] + values["deployment_cost"] + values["operating_cost_year"]
    return values["rent_revenue_year_1"] - costs, values["sale_price"] - costs


def cumulative_series(values: dict, months: int = 60) -> tuple[list[int], list[float], list[float]]:
    """Return monthly cumulative cash for renting and selling one robot."""
    rent_monthly = (values["rent_revenue_year_1"] - 25000) / 12
    rent = -values["materials_cost"] - values["deployment_cost"] + 25000
    sell = values["sale_price"] - values["materials_cost"] - values["deployment_cost"]
    rent_values, sell_values = [], []
    contract_months = values["contract_years"] * 12
    for month in range(1, months + 1):
        if month <= contract_months:
            rent += rent_monthly
        rent -= values["operating_cost_year"] / 12
        if month % 12 == 0:
            sell -= values["operating_cost_year"]
        rent_values.append(rent)
        sell_values.append(sell)
    return list(range(1, months + 1)), rent_values, sell_values


def payback_month(values: dict) -> int | None:
    months, rent, _ = cumulative_series(values)
    return next((month for month, cash in zip(months, rent) if cash >= 0), None)
