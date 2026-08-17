"""Wikivoyage 景点攻略文字：中文优先，英文回退。"""

from .config import get_json


def get_attraction_guide(place: str, max_chars: int = 3000) -> dict:
    """查询景点/城市的攻略文字（来自 Wikivoyage）。中文优先，无中文结果时回退英文。"""
    for lang in ("zh", "en"):
        data = get_json(
            f"https://{lang}.wikivoyage.org/w/api.php",
            {
                "action": "query",
                "prop": "extracts",
                "explaintext": "1",
                "redirects": "1",
                "format": "json",
                "titles": place,
            },
            timeout=20.0,
        )
        pages = (data.get("query") or {}).get("pages") or {}
        for page in pages.values():
            extract = (page.get("extract") or "").strip()
            if extract:
                return {
                    "place": page.get("title", place),
                    "language": lang,
                    "guide": extract[:max_chars],
                }
    return {"error": f"未找到「{place}」的攻略"}
