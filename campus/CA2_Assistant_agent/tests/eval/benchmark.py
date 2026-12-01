"""공개 자료만 사용해 검색 순위, 자료 밖 질문의 오답, 로컬 검색 지연을 측정한다."""
import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent


def measure(pairs, search):
    ranks, failures, timings = [], [], []
    for question, expected in pairs:
        start = perf_counter()
        hits = search(question, campus="gwangju")
        timings.append((perf_counter() - start) * 1000)
        ids = [hit["id"] for hit in hits]
        rank = ids.index(expected) + 1 if expected in ids else 0
        ranks.append(rank)
        if rank != 1:
            failures.append([question, expected, ids[:3]])
    return {
        "count": len(pairs), "top1": ranks.count(1), "top3": sum(0 < rank <= 3 for rank in ranks),
        "medianMs": round(statistics.median(timings), 2),
        "p95Ms": round(sorted(timings)[math.ceil(.95 * len(timings)) - 1], 2), "misses": failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-root", type=Path, default=ROOT, help="같은 질문으로 비교할 CA2 코드와 학교 자료")
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    root = args.agent_root.resolve()
    sys.path.insert(0, str(root))
    from assistant import config, search
    folder = root / "knowledge"
    config.KNOWLEDGE_DIRS = (folder,)
    registered = [(q, faq["id"]) for p in sorted(folder.glob("*.json"))
                  for faq in json.loads(p.read_text(encoding="utf-8"))["faq"] for q in faq["questions"]]
    paraphrases = json.loads((FIXTURES / "paraphrases.json").read_text(encoding="utf-8"))
    review = json.loads((FIXTURES / "review_queries.json").read_text(encoding="utf-8"))
    transfer = json.loads((FIXTURES / "transfer_queries.json").read_text(encoding="utf-8"))
    for label, pairs in (("등록 표현", registered), ("기존 변형", paraphrases),
                         ("리뷰 사례", review["answerable"]), ("추가 생활 질문", transfer["answerable"])):
        result = measure(pairs, search.search)
        if not args.details:
            result.pop("misses")
        print(label, json.dumps(result, ensure_ascii=False))
    for label, cases in (("리뷰 자료 밖", review), ("추가 자료 밖", transfer)):
        questions = cases["outOfScope"]
        false_hits = [(q, hits[0]["id"]) for q in questions if (hits := search.search(q, campus="gwangju"))]
        print(label, len(questions), "오답", len(false_hits), false_hits if args.details else "")


if __name__ == "__main__":
    main()
