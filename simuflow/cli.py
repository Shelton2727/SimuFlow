import argparse
import json
import sqlite3
import sys
from pathlib import Path
from .core import load_batch, ingest, summarize
from . import __version__


def main(argv=None):
    parser = argparse.ArgumentParser(prog='simuflow', description='Validate and index simulation CSV batches')
    parser.add_argument('--version', action='version', version=__version__)
    sub = parser.add_subparsers(dest='command', required=True)
    v = sub.add_parser('validate', help='validate a manifest and every referenced CSV')
    v.add_argument('manifest')
    i = sub.add_parser('ingest', help='transactionally insert validated runs')
    i.add_argument('manifest')
    i.add_argument('--db', required=True)
    s = sub.add_parser('summary', help='read per-run statistics from SQLite')
    s.add_argument('--db', required=True)
    s.add_argument('--output', help='write JSON to this new file (no overwrite)')
    args = parser.parse_args(argv)
    try:
        if args.command == 'validate':
            batch = load_batch(args.manifest)
            result = {'validated': len(batch), 'points': sum(len(x['rows']) for x in batch), 'runs': [{'id': x['id'], 'sha256': x['sha256']} for x in batch]}
        elif args.command == 'ingest':
            result = ingest(args.manifest, args.db)
        else:
            result = summarize(args.db)
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if getattr(args, 'output', None):
            with Path(args.output).open('x', encoding='utf-8') as handle:
                handle.write(payload + '\n')
        else:
            print(payload)
        return 0
    except (ValueError, OSError, sqlite3.Error, OverflowError) as exc:
        print(f'simuflow: {exc}', file=sys.stderr)
        return 2
