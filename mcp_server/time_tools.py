"""当前时间工具：返回当前日期/时间与相对日期，供选日期、判断「当天/明天」使用。"""

from datetime import datetime

import pytz


def get_current_time(timezone: str = "Asia/Shanghai") -> dict:
    """返回当前日期与时间（默认中国时区 Asia/Shanghai）。"""
    try:
        tz = pytz.timezone(timezone)
    except pytz.exceptions.UnknownTimeZoneError:
        tz = pytz.timezone("Asia/Shanghai")
    now = datetime.now(tz)
    return {
        "timezone": str(tz),
        "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "weekday": "周" + "一二三四五六日"[now.weekday()],
        "timestamp": int(now.timestamp()),
    }
