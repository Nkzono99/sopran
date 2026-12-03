"""``sopran-store``: Store synchronization and raw layout migration.

The synchronization commands are those of :mod:`sopran.core.sync`. This entry
point imports the mission packages first, so their raw layout rules are
registered before ``migrate-raw`` plans a migration.

    sopran-store --data-root /data/sopran_data migrate-raw            # show the plan
    sopran-store --data-root /data/sopran_data migrate-raw --apply    # move files
    sopran-store revert-raw /data/sopran_data/registry/raw-migration-...jsonl
    sopran-store migrate-raw --raw-root /mnt/lab/sopran/raw --apply   # a shared raw directory
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    command = _command(arguments)
    if command not in ("migrate-raw", "revert-raw"):
        from sopran.core.sync import main as sync_main

        return sync_main(arguments)

    import sopran  # noqa: F401  registers the missions' raw layout rules
    from sopran.core.raw_layout import (
        apply_raw_migration,
        plan_raw_migration,
        revert_raw_migration,
    )
    from sopran.core.store import Store

    parser = argparse.ArgumentParser(prog="sopran-store", description=__doc__)
    parser.add_argument("--data-root", help="Store root (default: SOPRAN_DATA_ROOT or config)")
    sub = parser.add_subparsers(dest="command", required=True)
    migrate = sub.add_parser("migrate-raw", help="move raw files to raw/<mission>/<provider>/")
    migrate.add_argument("--apply", action="store_true", help="perform the moves")
    migrate.add_argument("--raw-root", help="migrate this raw directory instead of the Store's")
    migrate.add_argument("--journal", help="journal path (default: <store>/registry/...)")
    revert = sub.add_parser("revert-raw", help="undo a migration from its journal")
    revert.add_argument("journal")
    args = parser.parse_args(arguments)

    if args.command == "revert-raw":
        reverted = revert_raw_migration(args.journal)
        print(json.dumps(reverted.to_metadata(), indent=1))
        return 1 if reverted.conflicts else 0
    if args.raw_root:
        raw_root = Path(args.raw_root)
        store_root = None
    else:
        store = Store(args.data_root) if args.data_root else Store()
        store_root = Path(str(store.root))
        raw_root = store_root / "raw"
    plan = plan_raw_migration(raw_root)
    if not args.apply:
        print(json.dumps({"apply": False, **plan.to_metadata()}, indent=1))
        return 0
    result = apply_raw_migration(plan, store_root=store_root, journal=args.journal)
    print(json.dumps({"apply": True, **result.to_metadata()}, indent=1))
    return 1 if plan.conflicts else 0


def _command(arguments: list[str]) -> str | None:
    skip = False
    for item in arguments:
        if skip:
            skip = False
            continue
        if item == "--data-root":
            skip = True
            continue
        if item.startswith("-"):
            continue
        return item
    return None


if __name__ == "__main__":
    sys.exit(main())
