import datetime

def get_upcoming_month_period(ref_date: datetime.date):
    year = ref_date.year
    month = ref_date.month
    if month == 12:
        return {"year": year + 1, "month": 1}
    else:
        return {"year": year, "month": month + 1}

def test_transitions():
    # 1. November 2026 -> December 2026
    r1 = get_upcoming_month_period(datetime.date(2026, 11, 23))
    assert r1 == {"year": 2026, "month": 12}, f"Failed: {r1}"

    # 2. December 2026 -> January 2027 (Year rollover)
    r2 = get_upcoming_month_period(datetime.date(2026, 12, 1))
    assert r2 == {"year": 2027, "month": 1}, f"Failed: {r2}"

    # 3. December 31, 2026 -> January 2027
    r3 = get_upcoming_month_period(datetime.date(2026, 12, 31))
    assert r3 == {"year": 2027, "month": 1}, f"Failed: {r3}"

    # 4. January 2027 -> February 2027
    r4 = get_upcoming_month_period(datetime.date(2027, 1, 15))
    assert r4 == {"year": 2027, "month": 2}, f"Failed: {r4}"

    # 5. Leap year February 2028 -> March 2028
    r5 = get_upcoming_month_period(datetime.date(2028, 2, 29))
    assert r5 == {"year": 2028, "month": 3}, f"Failed: {r5}"

    print("All 5 calendar transition unit tests passed successfully!")

if __name__ == "__main__":
    test_transitions()

