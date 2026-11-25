"""Tree-sitter grammars used for symbol extraction, baked into the backend image.

``tree-sitter-language-pack`` downloads grammar libraries on first use. The image downloads them at build time
into ``TREE_SITTER_LANGUAGE_PACK_CACHE_DIR`` (/opt/tree-sitter), so the running system never needs the internet
and air-gapped installations work.

    python -m app.modules.repository_intelligence.grammars download   # image build
    python -m app.modules.repository_intelligence.grammars check      # offline preflight
"""

import sys

from app.modules.repository_intelligence.symbol_extractor import DEFINITIONS

LANGUAGES = tuple(DEFINITIONS)


def missing() -> list[str]:
    import tree_sitter_language_pack as tslp

    have = set(tslp.downloaded_languages())
    return [lang for lang in LANGUAGES if lang not in have]


def main(argv: list[str]) -> int:
    import tree_sitter_language_pack as tslp

    cmd = argv[1] if len(argv) > 1 else "check"
    if cmd == "download":
        tslp.download(list(LANGUAGES))
    elif cmd != "check":
        print("usage: python -m app.modules.repository_intelligence.grammars download|check", file=sys.stderr)
        return 2
    gone = missing()
    if gone:
        print(f"missing tree-sitter grammars in {tslp.cache_dir()}: {', '.join(gone)}", file=sys.stderr)
        return 1
    print(f"tree-sitter grammars available offline: {', '.join(LANGUAGES)} ({tslp.cache_dir()})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
