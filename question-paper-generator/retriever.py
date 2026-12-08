"""
Local BM25 / TF-IDF Retrieval and Grounding Engine
Indexes PDF chunks, retrieves relevant context, and validates syllabus coverage.
"""
import math
import re
from collections import Counter
from typing import List, Dict, Any, Tuple, Optional
from pdf_processor import PDFChunk

# Standard English stopwords to focus retrieval on technical domain terms
STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are",
    "aren't", "as", "at", "be", "because", "been", "before", "being", "below", "between", "both",
    "but", "by", "can", "cannot", "could", "did", "do", "does", "doing", "don't", "down", "during",
    "each", "few", "for", "from", "further", "had", "has", "have", "having", "he", "her", "here",
    "hers", "herself", "him", "himself", "his", "how", "i", "if", "in", "into", "is", "isn't", "it",
    "its", "itself", "let's", "me", "more", "most", "mustn't", "my", "myself", "no", "nor", "not",
    "of", "off", "on", "once", "only", "or", "other", "ought", "our", "ours", "ourselves", "out",
    "over", "own", "same", "shan't", "she", "should", "so", "some", "such", "than", "that", "the",
    "their", "theirs", "them", "themselves", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "until", "up", "very", "was", "wasn't", "we", "were", "what",
    "when", "where", "which", "while", "who", "whom", "why", "with", "would", "you", "your"
}


def tokenize(text: str) -> List[str]:
    """Tokenizes text into normalized alphanumeric keywords."""
    tokens = re.findall(r'[a-zA-Z0-9_]+', text.lower())
    return [t for t in tokens if t not in STOPWORDS and len(t) > 1]


class BM25Retriever:
    """
    Lightweight, deterministic, zero-dependency BM25 retrieval system.
    Indexes PDFChunk objects and performs ranking and grounding checks.
    """

    def __init__(self, chunks: List[PDFChunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self.doc_len: List[int] = []
        self.avg_doc_len: float = 0.0
        self.doc_freq: Counter = Counter()
        self.inverted_index: Dict[str, List[Tuple[int, int]]] = {}  # term -> [(chunk_idx, term_freq)]
        self.num_chunks = len(chunks)

        if self.num_chunks > 0:
            self._build_index()

    def _build_index(self) -> None:
        total_len = 0
        term_doc_map = {}

        for idx, chunk in enumerate(self.chunks):
            tokens = tokenize(chunk.text)
            length = len(tokens)
            self.doc_len.append(length)
            total_len += length

            tf = Counter(tokens)
            for term, freq in tf.items():
                if term not in self.inverted_index:
                    self.inverted_index[term] = []
                self.inverted_index[term].append((idx, freq))

                if term not in term_doc_map:
                    term_doc_map[term] = set()
                term_doc_map[term].add(idx)

        self.avg_doc_len = total_len / max(1, self.num_chunks)
        for term, doc_set in term_doc_map.items():
            self.doc_freq[term] = len(doc_set)

    def _idf(self, term: str) -> float:
        df = self.doc_freq.get(term, 0)
        if df == 0:
            return 0.0
        # Standard Lucene/BM25 IDF formula
        return math.log(1.0 + (self.num_chunks - df + 0.5) / (df + 0.5))

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        min_score: float = 0.1
    ) -> List[Dict[str, Any]]:
        """
        Retrieves the top_k most relevant chunks for a query string.
        Returns chunk object, score, and matched terms.
        """
        if self.num_chunks == 0 or not query.strip():
            return []

        q_tokens = tokenize(query)
        if not q_tokens:
            return []

        scores: Dict[int, float] = {}
        matched_terms_per_chunk: Dict[int, List[str]] = {}

        for term in q_tokens:
            if term not in self.inverted_index:
                continue
            idf = self._idf(term)
            if idf <= 0:
                continue

            for idx, tf in self.inverted_index[term]:
                dl = self.doc_len[idx]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / max(1e-5, self.avg_doc_len)))
                term_score = idf * (tf * (self.k1 + 1.0)) / denom

                scores[idx] = scores.get(idx, 0.0) + term_score
                if idx not in matched_terms_per_chunk:
                    matched_terms_per_chunk[idx] = []
                matched_terms_per_chunk[idx].append(term)

        # Sort by score descending
        sorted_indices = sorted(scores.items(), key=lambda x: x[1], reverse=True)

        results = []
        for idx, score in sorted_indices[:top_k]:
            if score < min_score:
                continue
            chunk = self.chunks[idx]
            results.append({
                "chunk": chunk,
                "score": round(score, 4),
                "matched_terms": matched_terms_per_chunk.get(idx, []),
                "doc_name": chunk.doc_name,
                "page_num": chunk.page_num,
                "text": chunk.text,
                "rel_path": chunk.rel_path
            })

        return results

    def check_topic_coverage(
        self,
        topics: List[str]
    ) -> Dict[str, Any]:
        """
        Validates whether requested syllabus topics have supporting evidence in the indexed PDFs.
        Returns supported topics, missing/weak topics, overall coverage score, and warnings.
        """
        if self.num_chunks == 0:
            return {
                "coverage_score": 0.0,
                "supported_topics": [],
                "missing_topics": topics,
                "warnings": ["No reference PDF chunks are loaded. Questions cannot be grounded in source material."]
            }

        supported_topics = []
        missing_topics = []
        warnings = []

        for topic in topics:
            topic_str = topic.strip()
            if not topic_str:
                continue
            matches = self.retrieve(topic_str, top_k=3, min_score=0.2)
            if matches:
                top_match = matches[0]
                supported_topics.append({
                    "topic": topic_str,
                    "best_score": top_match["score"],
                    "best_source": f"{top_match['doc_name']} (Page {top_match['page_num']})"
                })
            else:
                missing_topics.append(topic_str)
                warnings.append(
                    f"Topic '{topic_str}' was not found in the selected reference material. "
                    "Cannot verify ground truth in the current PDFs."
                )

        total_checked = len(supported_topics) + len(missing_topics)
        coverage_score = (len(supported_topics) / total_checked) if total_checked > 0 else 0.0

        return {
            "coverage_score": round(coverage_score, 2),
            "supported_topics": supported_topics,
            "missing_topics": missing_topics,
            "warnings": warnings
        }
