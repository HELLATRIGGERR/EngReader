from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.pdf_translator import translate_pdf_in_place


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Translate an English PDF into a layout-preserving Ukrainian PDF (*_UA.pdf).")
    parser.add_argument("input_pdf", type=Path, help="Path to source English PDF")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output PDF path (defaults to <stem>_UA.pdf)")
    parser.add_argument("--workers", type=int, default=6, help="Parallel translation workers")
    args = parser.parse_args()

    def _cb(done: int, total: int, msg: str) -> None:
        print(f"[{done}/{total}] {msg}", flush=True)

    out = translate_pdf_in_place(args.input_pdf, args.output, max_workers=args.workers, on_progress=_cb)
    print(f"\nГотово! Збережено: {out}")


if __name__ == "__main__":
    main()
