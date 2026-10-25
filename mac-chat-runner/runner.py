"""Excel-only CLI; never auto-replay uncertain deliveries."""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
from http.server import ThreadingHTTPServer
from pathlib import Path

from ledger import Ledger  # noqa: F401
from protocol import validate_report  # noqa: F401
from seed import load_seed
from transport import PORT, handler_for
from execution_contract import from_manifest

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(
        description="Mac Firefox 일반 Chat draft/publish 실행기"
    )
    parser.add_argument("--state", type=Path, default=ROOT / "var" / "run.json")
    parser.add_argument("--input", type=Path, help="세 실행 경로가 공유하는 제품 JSON")
    parser.add_argument(
        "--reconcile",
        action="store_true",
        help="전송된 결과를 서버 원장과 읽기 전용 대조",
    )
    parser.add_argument(
        "--seed",
        type=Path,
        help="지정한 Excel의 Seed products 행만 처리",
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="실행 목록만 고정하고 서버는 시작하지 않음",
    )
    parser.add_argument(
        "--token",
        help="서버 재시작 때 확장 기능 연결 토큰을 유지 (기본값: 매번 새로 생성)",
    )
    parser.add_argument("--status", action="store_true", help="로컬 실행 기록만 확인")
    parser.add_argument(
        "--mode", choices=["draft", "publish"], help="새 실행의 필수 고정 모드"
    )
    parser.add_argument("--account", help="고정 SFFWiki 계정")
    parser.add_argument("--wiki", help="고정 wiki URL/ID")
    parser.add_argument(
        "--migrate-legacy",
        action="store_true",
        help="과거 원장에 명시적 의도 기록; 불확실한 행은 재전송하지 않음",
    )
    args = parser.parse_args()
    if args.status:
        print(
            args.state.read_text(encoding="utf-8")
            if args.state.exists()
            else "실행 기록 없음"
        )
        return
    if args.seed and args.input:
        parser.error("--seed와 --input 중 하나만 사용하세요.")
    if args.seed is None and args.input is None and not args.state.exists():
        parser.error(
            "--seed가 필요합니다. 갤러리 자동 실행은 archive에 보관되었습니다."
        )
    seed = load_seed(args.seed) if args.seed else None
    manifest = json.loads(args.input.read_text()) if args.input else {}
    run_contract = {}
    if args.input:
        for field in ("account", "wiki"):
            if (
                getattr(args, field)
                and manifest.get(field)
                and getattr(args, field) != manifest[field]
            ):
                parser.error("immutable_manifest_" + field)
        selected_mode = args.mode or manifest.get("mode")
        run_contract = from_manifest(
            manifest, selected_mode, "firefox-" + secrets.token_hex(16)
        )
        args.mode = selected_mode
        args.account = args.account or manifest.get("account")
        args.wiki = args.wiki or manifest.get("wiki")
        if not isinstance(manifest.get("products"), list) or not manifest["products"]:
            parser.error("구체적인 products 목록이 필요합니다.")
        products = []
        for i, product in enumerate(manifest["products"]):
            if not all(
                isinstance(product.get(k), str) and product[k].strip()
                for k in ("category", "manufacturer", "model")
            ):
                parser.error("제품 category, manufacturer, model이 필요합니다.")
            products.append(
                {
                    **product,
                    "seed_id": product.get("seed_id") or f"product-{i}",
                    "product_name": product.get("product_name") or product["model"],
                }
            )
        seed = {
            "path": str(args.input),
            "sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(),
            "sheet": "products",
            "products": products,
        }
    if (not args.state.exists() or args.migrate_legacy) and not (
        args.mode and args.account and args.wiki
    ):
        parser.error(
            "새 실행/명시적 migration에는 --mode --account --wiki가 필요합니다."
        )
    ledger = Ledger(
        args.state,
        len(seed["products"]) if seed else 0,
        seed=seed,
        mode=args.mode,
        account=args.account,
        wiki=args.wiki,
        migrate_legacy=args.migrate_legacy,
        run_key=run_contract.get("run_key"),
        draft_backend=run_contract.get("draft_backend"),
    )
    if args.reconcile:
        print(json.dumps(ledger.rpc({"action": "reconcile"})))
        return
    if args.prepare_only:
        print(
            json.dumps(
                {
                    "state": str(args.state.resolve()),
                    "items": len(ledger.data["jobs"]),
                    "seed_source": ledger.data.get("seed_source"),
                },
                ensure_ascii=False,
            )
        )
        return
    token = args.token or secrets.token_urlsafe(32)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), handler_for(ledger, token))
    server.daemon_threads = True
    print(f"Mac 실행기: http://127.0.0.1:{PORT} (Ctrl+C로 종료)", flush=True)
    print(f"확장 기능 연결 토큰: {token}", flush=True)
    print(f"실행 기록: {args.state.resolve()}", flush=True)
    print(
        "Firefox에서 로그인된 Chat 탭 하나를 선택하고 확장 기능의 '작업 시작'을 누르세요. 모든 제품은 선택한 같은 탭에서 순서대로 처리됩니다.",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
