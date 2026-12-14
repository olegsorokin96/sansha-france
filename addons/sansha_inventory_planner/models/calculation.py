from math import ceil


def calculate(sold, history_days, horizon_days, on_hand, incoming, outgoing, mode, rounding=1):
    daily = max(sold, 0) / history_days
    demand = daily * horizon_days
    forecasted = on_hand + incoming - outgoing
    # Confirmed outgoing consumes the forecast first; it is not added twice.
    if mode == 'forecast':
        remaining_demand = max(demand - outgoing, 0)
        balance = forecasted - remaining_demand
    else:
        balance = on_hand + (incoming if mode == 'incoming' else 0) - demand
    order = ceil(max(-balance, 0) / rounding - 1e-10) * rounding
    excess = max(balance, 0)
    cover = on_hand / daily if daily else 0
    return dict(daily=daily, demand=demand, forecasted=forecasted,
                order=order, excess=excess, cover=cover)
