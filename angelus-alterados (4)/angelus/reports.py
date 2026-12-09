from collections import Counter
from datetime import datetime, time, timedelta
from math import ceil
from zoneinfo import ZoneInfo

from django.utils import timezone

SALES_TIMEZONE = ZoneInfo("America/Fortaleza")
PERIODS = (7, 30, 90)
WEEKDAYS = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
# (nome, hora inicial, hora final exclusiva)
DAYPARTS = (
    ("Manhã", 6, 11),
    ("Almoço", 11, 15),
    ("Tarde", 15, 18),
    ("Jantar", 18, 23),
    ("Madrugada", 23, 6),
)


def chart_rows(values):
    maximum = max((value for _, value in values), default=0)
    return [
        {"label": label, "value": value, "percent": round(value * 100 / maximum) if maximum else 0}
        for label, value in values
    ]


def _in_daypart(hour, start, end):
    return start <= hour < end if start < end else hour >= start or hour < end


def sales_summary(orders, period):
    days = next((option for option in PERIODS if str(option) == period), 30)
    today = timezone.localdate(timezone=SALES_TIMEZONE)
    start = today - timedelta(days=days - 1)
    day_revenue = dict.fromkeys((start + timedelta(days=offset) for offset in range(days)), 0)
    hours = [0] * 24
    hour_revenue = [0] * 24
    grid = [[0] * 24 for _ in WEEKDAYS]
    products = Counter()
    count = revenue = units = today_count = today_revenue = 0
    completed = orders.filter(
        status="done", created__gte=datetime.combine(start, time.min, SALES_TIMEZONE),
        created__lt=datetime.combine(today + timedelta(days=1), time.min, SALES_TIMEZONE),
    )
    for created, total, delivery_fee, items in completed.values_list("created", "total", "delivery_fee", "items").iterator():
        local = timezone.localtime(created, SALES_TIMEZONE)
        subtotal = total - delivery_fee
        revenue += subtotal
        day_revenue[local.date()] += subtotal
        hours[local.hour] += 1
        hour_revenue[local.hour] += subtotal
        grid[local.weekday()][local.hour] += 1
        count += 1
        if local.date() == today:
            today_count += 1
            today_revenue += subtotal
        for item in items:
            products[item["name"]] += item["quantity"]
            units += item["quantity"]

    # Análise de horários: mapa de calor (dia da semana × hora), pico e faixas do dia.
    heat_max = max((cell for row in grid for cell in row), default=0)
    heatmap = [
        {
            "label": WEEKDAYS[index], "total": sum(row),
            "cells": [
                {"hour": hour, "value": value, "level": ceil(value * 4 / heat_max) if value else 0}
                for hour, value in enumerate(row)
            ],
        }
        for index, row in enumerate(grid)
    ]
    weekday_totals = [sum(row) for row in grid]
    peak_hour = hours.index(max(hours)) if count else None
    peak_weekday = WEEKDAYS[weekday_totals.index(max(weekday_totals))] if count else None
    dayparts = []
    for name, begin, end in DAYPARTS:
        orders_in_part = sum(value for hour, value in enumerate(hours) if _in_daypart(hour, begin, end))
        dayparts.append({
            "name": name, "range": f"{begin:02d}h–{end:02d}h", "orders": orders_in_part,
            "share": round(orders_in_part * 100 / count) if count else 0,
        })
    busiest_part = max(dayparts, key=lambda part: part["orders"])["name"] if count else None

    return {
        "days": days, "periods": PERIODS, "count": count, "revenue": revenue, "units": units,
        "ticket": round(revenue / count) if count else 0,
        "today": {"count": today_count, "revenue": today_revenue},
        "daily": chart_rows([(day.strftime("%d/%m"), value) for day, value in reversed(day_revenue.items())]),
        "hourly": chart_rows([(f"{hour:02d}h", value) for hour, value in enumerate(hours)]),
        "hourly_revenue": chart_rows([(f"{hour:02d}h", value) for hour, value in enumerate(hour_revenue)]),
        "weekday": chart_rows(list(zip(WEEKDAYS, weekday_totals))),
        "heatmap": heatmap, "hour_labels": [f"{hour:02d}" for hour in range(24)],
        "peak_hour": peak_hour, "peak_weekday": peak_weekday,
        "dayparts": dayparts, "busiest_part": busiest_part,
        "products": chart_rows(sorted(products.items(), key=lambda row: (-row[1], row[0].casefold()))[:10]),
    }
