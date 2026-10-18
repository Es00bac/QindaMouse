"""Regenerate the shells in qindamouse/art/ from tools/artgen/shells/.

    python3 tools/artgen/build.py                  # every shell
    python3 tools/artgen/build.py mmo-12-side ...  # some shells, by art id
"""
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ART_DIR = HERE.parents[1] / "qindamouse" / "art"
sys.path[:0] = [str(HERE), str(HERE / "shells"),str(HERE.parents[1])]


def shells() -> list[str]:
    """Art ids of the shell modules (shells/<art_id with _ for ->.py)."""
    return sorted(p.stem.replace("_", "-") for p in (HERE / "shells").glob("*.py"))


def main(argv: list[str]) -> None:
    from model_art import load_catalogue,build
    catalogue=load_catalogue()
    known = shells()+sorted(catalogue['models'])
    wanted = argv or known
    unknown = [a for a in wanted if a not in known]
    if unknown:
        sys.exit(f"unknown shell {', '.join(unknown)}; known: {', '.join(known)}")
    for art_id in wanted:
        if art_id in catalogue['models']:
            print(build(art_id,catalogue).write(ART_DIR))
            continue
        doc = importlib.import_module(art_id.replace("-", "_")).build()
        if doc.art_id != art_id:
            sys.exit(f"shells/{art_id.replace('-', '_')}.py builds {doc.art_id!r}, expected {art_id!r}")
        print(doc.write(ART_DIR))
    from model_art import write_docs
    write_docs()


if __name__ == "__main__":
    main(sys.argv[1:])
