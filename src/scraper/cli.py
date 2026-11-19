"""Single entry point: `scraper <source> <command> [options]`.

Each source keeps its own argparse `main()`; this dispatcher only selects the source and
forwards the remaining arguments unchanged.
"""
import importlib
import sys

SOURCES = {
    "novels": "Web novels (lightnovelstranslations, freewebnovel, novelbin, ...)",
    "blogs": "Databricks blog + glossary",
    "medium": "Medium RSS by username",
    "raindrop": "Raindrop.io bookmarks",
    "snowflake": "Snowflake blog",
    "docs": "Documentation sites (Snowflake, Soda, AWS, Databricks, Claude Code)",
}


def _usage() -> str:
    lines = ["usage: scraper <source> <command> [options]", "", "sources:"]
    lines += [f"  {name:<10} {desc}" for name, desc in SOURCES.items()]
    lines += ["", "Run `scraper <source> --help` for that source's commands."]
    return "\n".join(lines)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(_usage())
        return 0
    source, rest = argv[0], argv[1:]
    if source not in SOURCES:
        print(f"scraper: unknown source '{source}'\n\n{_usage()}", file=sys.stderr)
        return 2
    module = importlib.import_module(f"scraper.sources.{source}")
    sys.argv = [f"scraper {source}"] + rest
    return module.main() or 0


if __name__ == "__main__":
    raise SystemExit(main())
