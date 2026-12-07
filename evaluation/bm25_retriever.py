"""Jieba + BM25Okapi baseline; no generated queries or case-specific mappings."""
import hashlib
import logging
import re
import time
import unicodedata
from pathlib import Path

import jieba
from rank_bm25 import BM25Okapi

TOKEN_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+(?:\.[0-9]+)?|[\u3400-\u9fff]+")


class BM25Retriever:
    def __init__(self, chunks):
        start = time.perf_counter()
        self.chunks = list(chunks)
        if len({c["chunk_id"] for c in self.chunks}) != len(self.chunks):
            raise ValueError("Duplicate corpus chunks")
        jieba.setLogLevel(logging.WARNING)
        self.segmenter = jieba.Tokenizer()
        self.segmenter.initialize()
        tokens = [self.tokenize(c["content"]) for c in self.chunks]
        self.vocabulary = set(t for row in tokens for t in row)
        self.document_terms = [set(row) for row in tokens]
        self.index = BM25Okapi(tokens, k1=1.5, b=0.75, epsilon=0.25) if self.vocabulary else None
        self.build_seconds = time.perf_counter() - start
        dictionary = Path(jieba.__file__).parent / "dict.txt"
        self.config = {"tokenizer": "nfkc-jieba-HMM-false-identifiers-casefold-v1",
                       "dictionary_sha256": hashlib.sha256(dictionary.read_bytes()).hexdigest(),
                       "k1": 1.5, "b": 0.75, "epsilon": 0.25,
                       "text_fields": ["content"], "no_match": "return_empty",
                       "stopwords": None, "tie_break": "chunk_id ascending"}

    def tokenize(self, text):
        tokens = []
        for block in TOKEN_PATTERN.findall(unicodedata.normalize("NFKC", text)):
            if "\u3400" <= block[0] <= "\u9fff":
                tokens.extend(t for t in self.segmenter.cut(block, HMM=False) if t.strip())
            else:
                tokens.append(block.casefold())
        return tokens

    def retrieve(self, query, *, top_k=3):
        if not isinstance(query, str):
            raise ValueError("Query must be text")
        if type(top_k) is not int or top_k < 1:
            raise ValueError("Top-K must be positive integer")
        terms = self.tokenize(query)
        if self.index is None or not set(terms) & self.vocabulary:
            return []
        scores = self.index.get_scores(terms)
        # Filter by lexical overlap, not score > 0: common-term BM25 IDF can be negative.
        candidates = [i for i, words in enumerate(self.document_terms) if words & set(terms)]
        ranked = sorted(candidates, key=lambda i: (-float(scores[i]), self.chunks[i]["chunk_id"]))
        return [{**self.chunks[i], "rank": rank, "score": float(scores[i])}
                for rank, i in enumerate(ranked[:top_k], 1)]
