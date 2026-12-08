"""Replay each original question through the HTTP API. Q10 follows Q9."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    args = parser.parse_args()
    questions = Path(__file__).with_name("questions.txt").read_text().splitlines()

    def run(item):
        i, question = item
        body = {"question": question}
        if i == 10:
            body["previous_question"] = questions[8]
        req = Request(
            args.url + "/v1/queries",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=100) as response:
            return {"id": i, "input": body, "output": json.load(response)}

    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(run, enumerate(questions, 1)))
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
