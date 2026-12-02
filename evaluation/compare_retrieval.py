import argparse
import json
from pathlib import Path

from backend.database import get_connection
from backend.embeddings import EMBEDDING_MODEL_KEY, embed_texts
from backend.knowledge import KNOWLEDGE_PASSAGES, find_knowledge_passages
from backend.vector_store import find_nearest_passages
from evaluation.evaluate_retrieval import format_metric


def main(holdout: bool = False) -> None:
    filename = "retrieval_holdout_cases.json" if holdout else "retrieval_cases.json"
    cases = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
    known_ids = {passage.id for passage in KNOWLEDGE_PASSAGES}
    embeddings = embed_texts([case["query"] for case in cases], "query")
    answerable_distances = []
    no_answer_distances = []
    keyword_hits = 0
    vector_hits = 0
    keyword_false_returns = 0

    with get_connection() as connection:
        for case, embedding in zip(cases, embeddings, strict=True):
            expected = set(case["expected_passage_ids"])
            if not expected <= known_ids:
                raise ValueError(f"样例 {case['id']} 引用了未知片段 {sorted(expected - known_ids)}")

            query = case["query"]
            keyword_results = find_knowledge_passages(query)
            keyword_top = keyword_results[0].id if keyword_results else ""
            nearest = find_nearest_passages(connection, EMBEDDING_MODEL_KEY, embedding, limit=len(known_ids) + 1)
            if not nearest or {passage_id for passage_id, _ in nearest} != known_ids:
                raise ValueError("向量索引与当前知识库不一致，请检查 backend.index_knowledge 的运行结果")
            vector_top, distance = nearest[0]

            if expected:
                answerable_distances.append(distance)
                keyword_hits += int(keyword_top in expected)
                vector_hits += int(vector_top in expected)
            else:
                no_answer_distances.append(distance)
                keyword_false_returns += int(bool(keyword_results))

            print(
                f"{case['id']} | {query} | 标注: {', '.join(sorted(expected)) or '无答案'}"
                f" | 关键词: {keyword_top or '无结果'} | 向量: {vector_top} | 距离: {distance:.4f}"
            )

    answerable_count = len(answerable_distances)
    no_answer_count = len(no_answer_distances)
    print(f"有答案首位命中率：关键词 {format_metric(keyword_hits, answerable_count)} | 向量 {format_metric(vector_hits, answerable_count)}")
    print(f"无答案误返回率：关键词 {format_metric(keyword_false_returns, no_answer_count)} | 无阈值向量 {format_metric(no_answer_count, no_answer_count)}")
    if answerable_distances and no_answer_distances:
        print(f"有答案最大首位距离：{max(answerable_distances):.4f} | 无答案最小首位距离：{min(no_answer_distances):.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线比较关键词检索与无阈值向量检索")
    parser.add_argument("--holdout", action="store_true", help="使用独立标注的留出集，不使用基线样例")
    main(holdout=parser.parse_args().holdout)
