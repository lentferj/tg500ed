#!/usr/bin/env python3
"""Build tg500/data/catalog.json from a copy of the printed TG500 manual.

The TG500 manual's "Voice List" and "Performance List" chapters show every
preset voice/performance with its number and name. This script reads those
tables out of a PDF (via ``pdftotext``) or an already extracted ``.txt`` file
and writes the catalog the browser uses for printed names.

The PDF is not shipped with this project; download it from Yamaha's manual
library (see README). Internal bank names in the manual are the *factory*
names, so they are skipped unless ``--include-internal`` is given: a user's
internal banks have probably changed, and the unit itself is the authority.

Usage::

    python tools/catalog_from_manual.py TG500E1.pdf
    python tools/catalog_from_manual.py TG500E1.txt --out tg500/data/catalog.json
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tg500 import banks, catalog  # noqa: E402

#: ``● Preset Voice Lists 1`` / ``● Internal Performance Lists`` headings.
_HEADING = re.compile(r"●\s*(Preset|Internal)\s+(Voice|Performance)\s+Lists?\s*(\d*)")
#: One ``NN  Name`` pair; the lookahead requires the two-space gap before the
#: next number so names may contain single spaces.
_PAIR = re.compile(r"(\d{2})\s{1,}(.+?)(?=\s{2,}\d{2}\s{1,}|\s*$)")


def extract_text(path: Path) -> str:
    """Return the manual text, converting a PDF with ``pdftotext``."""
    if path.suffix.lower() != ".pdf":
        return path.read_text(encoding="utf-8", errors="replace")
    try:
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as tmp:
            target = Path(tmp.name)
    except OSError as exc:  # pragma: no cover - tempdir failure
        raise SystemExit(f"cannot create a temporary file: {exc}") from exc
    executable = shutil.which("pdftotext")
    if executable is None:
        target.unlink(missing_ok=True)
        raise SystemExit(
            "pdftotext is required for a PDF; install poppler-utils or pass a "
            "text extraction instead"
        )
    try:
        subprocess.run(  # noqa: S603 - fixed binary, paths from the user
            [executable, "-layout", str(path), str(target)],
            check=True,
            capture_output=True,
        )
        return target.read_text(encoding="utf-8", errors="replace")
    except subprocess.CalledProcessError as exc:  # pragma: no cover - bad PDF
        raise SystemExit(
            f"pdftotext failed: {exc.stderr.decode(errors='replace')}"
        ) from exc
    finally:
        target.unlink(missing_ok=True)


def _bank_key(label: str, kind: str, number: str, include_internal: bool) -> str | None:
    """Map a manual heading to a profile bank key."""
    if label == "Preset":
        index = int(number or "1")
        return f"pre{index}-{'voices' if kind == 'Voice' else 'performances'}"
    if not include_internal:
        return None
    index = int(number or "1")
    return f"int{index}-{'voices' if kind == 'Voice' else 'performances'}"


def parse_manual(  # noqa: C901, PLR0912 - one linear table scan
    text: str, *, include_internal: bool = False
) -> dict[str, dict[int, str]]:
    """Parse the voice/performance tables into {bank key: {number: name}}.

    Each manual page holds three banks side by side, each bank printed as a
    low (00-31) and high (32-63) column pair. A heading line names the three
    banks in order; the six pairs on each row are assigned accordingly.
    """
    lines = text.splitlines()
    result: dict[str, dict[int, str]] = {}
    index = 0
    while index < len(lines):
        heading = _HEADING.search(lines[index])
        if heading is None:
            index += 1
            continue
        labels = [heading.groups()]
        # A heading line may carry up to three bank headings.
        for extra in _HEADING.finditer(lines[index], heading.end()):
            labels.append(extra.groups())
        index += 1
        # Skip the column caption line.
        while index < len(lines) and "Voice Name" not in lines[index]:
            if _HEADING.search(lines[index]):
                break
            index += 1
        if index >= len(lines) or "Voice Name" not in lines[index]:
            continue
        index += 1
        keys: list[str | None] = [
            _bank_key(label, kind, number, include_internal)
            for label, kind, number in labels
        ]
        while index < len(lines):
            row = lines[index]
            if _HEADING.search(row) or "Voice Name" in row:
                break
            pairs = _PAIR.findall(row)
            if len(pairs) < 2:
                break
            for column, (number_text, name) in enumerate(pairs):
                bank_slot = column // 2
                if bank_slot >= len(keys):
                    break
                key = keys[bank_slot]
                if key is None:
                    continue
                number = int(number_text)
                cleaned = " ".join(name.split())
                if cleaned:
                    result.setdefault(key, {})[number] = cleaned
            index += 1
    return result


def build_catalog(parsed: dict[str, dict[int, str]], *, source: str) -> catalog.Catalog:
    """Entries limited to numbers the profile bank actually has."""
    entries: list[catalog.Entry] = []
    profile = banks.TG500
    for key, names in sorted(parsed.items()):
        try:
            bank = banks.bank(profile, key)
        except KeyError:
            print(f"skip {key}: not a TG500 bank", file=sys.stderr)
            continue
        kept = 0
        for number, name in sorted(names.items()):
            if 0 <= number < bank.count:
                entries.append(catalog.Entry(key, number, name))
                kept += 1
                continue
            # A voice bank's slot 63 is the drum kit; it lives in the sibling
            # drum bank as its only slot.
            if number == bank.count and key.endswith("-voices"):
                drum_key = key.removesuffix("-voices") + "-drum"
                try:
                    drum_bank = banks.bank(profile, drum_key)
                except KeyError:
                    continue
                if drum_bank.count == 1:
                    entries.append(catalog.Entry(drum_key, 0, name))
                    kept += 1
        print(f"{key}: {kept}/{len(names)} name(s)")
    return catalog.Catalog(
        entries,
        source=source,
        generated=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manual", type=Path, help="TG500 manual (.pdf or .txt)")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "tg500" / "data" / "catalog.json",
        help="catalog path (default: tg500/data/catalog.json)",
    )
    parser.add_argument(
        "--include-internal",
        action="store_true",
        help="also include the manual's factory internal-bank names",
    )
    parser.add_argument(
        "--text-out",
        type=Path,
        default=None,
        help="keep the pdftotext extraction at this path",
    )
    args = parser.parse_args(argv)
    if not args.manual.is_file():
        raise SystemExit(f"no such file: {args.manual}")

    text = extract_text(args.manual)
    if args.text_out is not None:
        args.text_out.write_text(text, encoding="utf-8")
    parsed = parse_manual(text, include_internal=args.include_internal)
    if not parsed:
        raise SystemExit("no voice/performance lists found; is this the TG500 manual?")
    built = build_catalog(parsed, source=f"manual {args.manual}")
    if not built:
        raise SystemExit("the manual produced no usable entries")
    catalog.dump(
        built,
        str(args.out),
        source=built.source,
        generated=built.generated,
        note="printed names from the TG500 manual; live names override them",
    )
    print(f"wrote {len(built)} name(s) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
