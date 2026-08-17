"""RAG 偏好抽取的准确率 / 漏抽率评估，以及过滤规则、存储规则的单元测试。

评估对 20 条标注语句跑真实 LLM 抽取 + 过滤规则，按「类别级」统计：
- 准确率 precision = 正确命中类别数 / 预测类别总数
- 召回率 recall   = 正确命中类别数 / 标注类别总数
- 漏抽率 miss     = 1 - recall

持续用这些指标校准 backend/rag/prompt.py 与 backend/rag/filter.py 的规则。
"""

from backend.config import API_KEY
from backend.rag.extract import extract_preferences
from backend.rag.filter import apply_filters, validate, normalize_value
from backend.rag.store import MemoryStore

from cases import CASES


# ---------------------------------------------------------------------------
# 评估：准确率 / 漏抽率
# ---------------------------------------------------------------------------
def test_extraction_precision_and_miss_rate():
    if not API_KEY:
        raise RuntimeError("未检测到 DEEPSEEK_API_KEY，请先在 .env 配置后再跑抽取评估")

    tp = fn = fp = 0
    report = []
    for case in CASES:
        text = case["text"]
        expected = case["categories"]
        prefs = apply_filters(extract_preferences(text))
        pred = [p["category"] for p in prefs]

        tp += len(set(expected) & set(pred))
        fn += len(set(expected) - set(pred))
        fp += len(set(pred) - set(expected))
        report.append((text, expected, prefs))

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    miss = 1 - recall

    print("\n=== RAG 偏好抽取评估 ===")
    for text, expected, prefs in report:
        pred_str = "、".join(f"{p['category']}:{p['value']}" for p in prefs) or "[]"
        ok = set(expected) == {p["category"] for p in prefs}
        print(f"[{'OK ' if ok else 'MISS'}] {text}")
        print(f"        标注={expected or '[]'}  预测={pred_str}")
    print(f"\n准确率 precision = {precision:.2%}")
    print(f"召回率 recall   = {recall:.2%}")
    print(f"漏抽率 miss     = {miss:.2%}")

    assert miss <= 0.10, f"漏抽率过高 {miss:.2%}，请校准抽取 prompt（backend/rag/prompt.py）"
    assert precision >= 0.80, f"准确率过低 {precision:.2%}，请校准过滤规则（backend/rag/filter.py）"


# ---------------------------------------------------------------------------
# 过滤规则（纯函数，无 LLM，确定性）
# ---------------------------------------------------------------------------
def _pref(category="兴趣", value="老建筑", confidence=0.9, source="我喜欢老建筑"):
    return {"category": category, "value": value, "confidence": confidence, "source": source}


def test_filter_confidence_threshold():
    assert validate(_pref(confidence=0.7))[0] is True
    assert validate(_pref(confidence=0.69))[0] is False


def test_filter_source_must_contain_me():
    assert validate(_pref(source="我喜欢老建筑"))[0] is True
    assert validate(_pref(source="喜欢老建筑"))[0] is False  # 无「我」


def test_filter_value_length():
    assert validate(_pref(value="老建筑"))[0] is True          # 3 字
    assert validate(_pref(value="辣"))[0] is False             # 过短
    assert validate(_pref(value="很" * 31))[0] is False        # 过长（31 字）


def test_filter_invalid_category():
    assert validate(_pref(category="风景"))[0] is False        # 不在四类内


def test_filter_dedupe_same_interest():
    prefs = [_pref(), _pref(value="老建筑")]
    out = apply_filters(prefs)
    assert len(out) == 1  # 同一爱好去重


# ---------------------------------------------------------------------------
# 存储规则（去重 / 冲突失效），用临时 ChromaDB，无需 LLM
# ---------------------------------------------------------------------------
def test_store_dedupe_and_conflict():
    # 用独立临时目录（避免 Windows 下 pytest 基目录 scandir 的权限问题）
    import shutil
    import tempfile

    d = tempfile.mkdtemp(prefix="rag_store_")
    try:
        s = MemoryStore(path=d)
        uid = "user-1"

        # 兴趣为多值类别：两条不同兴趣共存，相同兴趣去重
        assert s.add(uid, "兴趣", "老建筑", 0.9, "我喜欢老建筑") == "added"
        assert s.add(uid, "兴趣", "博物馆", 0.9, "我喜欢博物馆") == "added"
        assert s.add(uid, "兴趣", "老建筑", 0.9, "我喜欢老建筑") == "duplicate"
        interests = {m["value"] for m in s.active(uid) if m["category"] == "兴趣"}
        assert interests == {"老建筑", "博物馆"}

        # 预算为单值类别：新值使旧记忆失效
        assert s.add(uid, "预算", "人均三百以内", 0.9, "我预算人均三百以内") == "added"
        assert s.add(uid, "预算", "预算充足", 0.9, "我预算充足") == "added"
        budgets = [m for m in s.active(uid) if m["category"] == "预算"]
        assert len(budgets) == 1
        assert budgets[0]["value"] == "预算充足"

        # 召回 top-k：只返回 active，且不超过 k 条
        rec = s.recall(uid, "想看老建筑", k=2)
        assert 1 <= len(rec) <= 2
        assert all(m.get("is_active") for m in rec)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_normalize_value():
    assert normalize_value("  老建筑  ") == "老建筑"
    assert normalize_value(" 人均  三百 ") == "人均 三百"
