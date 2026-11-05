"""Explicit Web, Work and Codex adapters over the same server workflow."""

import argparse
import importlib.util
import json
import runpy
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "execution_contract", ROOT / "backend/app/automation_contract.py"
)
contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)


def work_bundle(input_file, output, mode):
    data = json.loads(Path(input_file).read_text())
    products = data.get("products")
    if not isinstance(products, list) or not products:
        raise ValueError("explicit_product_list_required")
    for product in products:
        if not all(product.get(key) for key in ("category", "manufacturer", "model")):
            raise ValueError("concrete_product_identity_required")
    target = Path(output)
    target.mkdir(parents=True, exist_ok=False)
    execution = contract.from_manifest(data, mode, "work-" + uuid.uuid4().hex)
    bundle = {**data, **execution, "executor": "work", "products": products}
    (target / "products.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2)
    )
    prompt = f"""SFFWiki 공용 문서 계약으로 첨부 products.json의 제품만 처리한다.
고정 mode={mode}; run_key={execution['run_key']}; draft_backend={execution['draft_backend']}.
account={data.get('account', '')}; wiki={data.get('wiki', '')}. 값이 있으면 실제 연결 계정과 대조한다.
제품별 prepare_product(publication_intent=\"{mode}\", draft_backend=\"{execution['draft_backend']}\")로 준비한다.
현재 모델로 사양과 본문을 조사·작성하고 submit_product(mode=\"{mode}\")로 제출한다.
JavaScript/PDF/이미지 사양표는 start_source_extraction과 get_source_extraction을 사용한다.
next_page가 있으면 같은 URL의 다음 page_start로 이어 읽는다. 모호한 OCR·모델 열은 검토한다.
mediawiki 초안은 초안:제품명의 공개 위키 문서이며 legacy는 비공개 저장을 유지한다. 게시 성공은 실제 양수 revision과 서버 receipt로 확인한다.
불확실한 전송은 같은 preparation_id/idempotency_key로 get_product_submission만 조회한다.
다른 제품으로 확장하거나 새 예약을 만들지 않는다.
"""
    (target / "WORK_PROMPT.md").write_text(prompt)
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="executor", required=True)
    sub.add_parser("web", add_help=False)
    sub.add_parser("codex", add_help=False)
    work = sub.add_parser("work")
    work.add_argument("--input", required=True)
    work.add_argument("--output", required=True)
    work.add_argument("--mode", required=True, choices=("draft", "publish"))
    args, rest = parser.parse_known_args()
    if args.executor == "work":
        if rest:
            parser.error("unrecognized arguments: " + " ".join(rest))
        work_bundle(args.input, args.output, args.mode)
        return
    entry = "runner.py" if args.executor == "web" else "codex_collect.py"
    sys.path.insert(0, str(ROOT / "mac-chat-runner"))
    sys.argv = [entry, *rest]
    runpy.run_path(str(ROOT / "mac-chat-runner" / entry), run_name="__main__")


if __name__ == "__main__":
    main()
