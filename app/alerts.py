"""Compare consecutive complete calendar weeks in a single trade snapshot."""
from datetime import date, timedelta
from statistics import median


def notifications(data, subscriptions):
    end = date.fromisoformat(data['as_of'])
    monday = end - timedelta(days=end.weekday())
    start = monday-timedelta(weeks=2)
    if start.isoformat() < data['coverage_from']:
        return []
    events = []
    for region, threshold in subscriptions:
        code = data['regions'].get(region)
        previous, recent = [], []
        for row in data['rows']:
            day = date.fromisoformat(row['contract_date'])
            if row['region']==code and start <= day < monday:
                target = previous if day < monday-timedelta(weeks=1) else recent
                target.append(int(row['amount_krw']))
        if not previous or not recent:
            continue
        change = (median(recent)/median(previous)-1)*100
        if round(change,8) >= threshold:
            events.append(dict(region=region,change=round(change,2),previous_count=len(previous),
                               recent_count=len(recent),period_end=str(monday-timedelta(days=1)),
                               ref=data['batch_id']))
    return events
