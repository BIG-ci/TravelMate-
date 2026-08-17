"""ChromaDB 偏好记忆存储：写入（去重/冲突失效）与召回（top-k）。"""

import hashlib
import threading
import time
from pathlib import Path

import chromadb

from .filter import SINGLE_SLOT, normalize_value

CHROMA_DIR = Path(__file__).resolve().parent.parent / "chroma_data"
COLLECTION = "user_preferences"
DIM = 128


class _CharBigramEmbedding(chromadb.EmbeddingFunction):
    """离线确定性 embedding：字符 bigram 哈希到固定维，md5 保证跨进程稳定。

    中文短句共享字符/词时向量相近，足以支撑偏好的语义召回，且不联网下载模型。
    """

    def __init__(self, dim=DIM):
        self.dim = dim

    @staticmethod
    def name():
        return "char-bigram-hash"

    def get_config(self):
        return {"dim": self.dim}

    @staticmethod
    def build_from_config(config):
        return _CharBigramEmbedding(dim=config.get("dim", DIM))

    def __call__(self, input):
        out = []
        for text in input:
            vec = [0.0] * self.dim
            s = text or ""
            for i in range(len(s)):
                gram = s[i] if i == len(s) - 1 else s[i : i + 2]
                h = int.from_bytes(hashlib.md5(gram.encode("utf-8")).digest()[:4], "little")
                vec[h % self.dim] += 1.0
            norm = (sum(v * v for v in vec)) ** 0.5 or 1.0
            out.append([v / norm for v in vec])
        return out


class MemoryStore:
    """按 user_id 隔离的偏好记忆存储。写库带锁；同值去重；单值类别冲突使旧值失效。"""

    def __init__(self, path=None):
        self._lock = threading.Lock()
        self._client = chromadb.PersistentClient(path=str(path or CHROMA_DIR))
        self._col = self._client.get_or_create_collection(
            COLLECTION,
            metadata={"hnsw:space": "cosine"},
            embedding_function=_CharBigramEmbedding(),
        )

    def add(self, user_id, category, value, confidence, source):
        """写入一条已通过过滤的偏好。返回 'added' / 'duplicate'。"""
        value = normalize_value(value)

        with self._lock:
            # 去重：同 (user_id, category, value) 已存在且 active -> 跳过
            existing = self._col.get(where={
                "$and": [
                    {"user_id": user_id},
                    {"category": category},
                    {"value": value},
                    {"is_active": True},
                ]
            })
            if existing["ids"]:
                return "duplicate"

            # 冲突：单值类别（预算/节奏）出现新值，旧 active 记忆标记失效
            if category in SINGLE_SLOT:
                old = self._col.get(where={
                    "$and": [
                        {"user_id": user_id},
                        {"category": category},
                        {"is_active": True},
                    ]
                })
                if old["ids"]:
                    self._col.update(ids=old["ids"], metadatas=[{"is_active": False}] * len(old["ids"]))

            self._col.add(
                ids=[_id(user_id, category, value)],
                documents=[value],
                metadatas=[{
                    "user_id": user_id,
                    "category": category,
                    "value": value,
                    "confidence": float(confidence),
                    "source": source,
                    "is_active": True,
                    "ts": time.time(),
                }],
            )
            return "added"

    def recall(self, user_id, query, k=2):
        """召回该用户 top-k 条 active 偏好，按与 query 的语义相似度排序。"""
        where = {"$and": [{"user_id": user_id}, {"is_active": True}]}
        metas = []
        try:
            if (query or "").strip():
                res = self._col.query(
                    query_texts=[query],
                    n_results=k,
                    where=where,
                    include=["metadatas", "documents"],
                )
                metas = res["metadatas"][0] if res.get("metadatas") and res["metadatas"][0] else []
        except Exception:
            metas = []

        if not metas:
            # 无 query 或查询失败：回退为按最近写入取 top-k
            res = self._col.get(where=where, include=["metadatas"])
            metas = sorted(res.get("metadatas") or [], key=lambda m: m.get("ts", 0), reverse=True)[:k]
        return metas or []

    def active(self, user_id):
        """返回该用户所有 active 偏好（供测试/调试用）。"""
        res = self._col.get(where={"$and": [{"user_id": user_id}, {"is_active": True}]}, include=["metadatas"])
        return res.get("metadatas") or []


def _id(user_id, category, value):
    return hashlib.md5(f"{user_id}|{category}|{value}".encode("utf-8")).hexdigest()


_default = None


def _get_default():
    global _default
    if _default is None:
        _default = MemoryStore()
    return _default


def add(user_id, category, value, confidence, source):
    return _get_default().add(user_id, category, value, confidence, source)


def recall(user_id, query, k=2):
    return _get_default().recall(user_id, query, k=k)
