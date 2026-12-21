"""Command line: `tally seed`, `tally run`, `tally serve`, `tally mcp`."""
from __future__ import annotations

import argparse
import os
import sys


def cmd_seed(args):
    from .synth.generate import generate

    from . import db
    from .config import settings
    from .synth import catalog

    for cid in db.client_ids():
        with db.client(cid):
            seed = (args.seed if args.seed is not None else settings.seed) + int(cid) - 1
            st = generate(seed=seed, **catalog.client(cid))
            print(f"client {cid}: seeded the ERP copy: {st['customers']} customers, {st['suppliers']} suppliers, {st['documents']} documents "
                  f"({st['lines']} lines); myDATA: {st['mydata']} documents; bank: {st['bank_lines']} statement lines; "
                  f"{st['planted']} mistakes planted")
    if not args.no_run:
        cmd_run(args)


def cmd_run(_args):
    from . import db
    from .domain.recon import run

    for cid in db.client_ids():
        with db.client(cid):
            if not db.has_data():
                continue
            out = run()
            print(f"client {cid}: reconciled: {out['matched_mydata']} documents matched to myDATA, {out['matched_bank']} bank lines matched, "
                  f"{out['findings']} findings; planted mistakes found: {out['planted_found']} of {out['planted']}")


def cmd_serve(args):
    import uvicorn

    from .config import settings
    if settings.demo_mode:
        cmd_seed(argparse.Namespace(no_run=False, seed=None))
    uvicorn.run("tally.web.app:app", host=args.host, port=args.port, reload=args.reload,
                root_path=os.environ.get("ROOT_PATH", ""), proxy_headers=True,
                forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"))


def cmd_mcp(args):
    from .assistant import server

    server.main(http=args.http, host=args.host, port=args.port)


def main(argv=None):
    p = argparse.ArgumentParser(prog="tally")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed", help="generate the synthetic company (books, myDATA, bank), then reconcile")
    s.add_argument("--no-run", action="store_true")
    s.add_argument("--seed", type=int, default=None, help="another seed gives another data set with other mistakes")
    s.set_defaults(fn=cmd_seed)
    r = sub.add_parser("run", help="reconcile again: books against myDATA and the bank, VAT, checks")
    r.set_defaults(fn=cmd_run)
    v = sub.add_parser("serve", help="the web application (with the assistant server at /mcp)")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8005)
    v.add_argument("--reload", action="store_true")
    v.set_defaults(fn=cmd_serve)
    m = sub.add_parser("mcp", help="the assistant (MCP) server alone: stdio by default, --http for the network")
    m.add_argument("--http", action="store_true")
    m.add_argument("--host", default="127.0.0.1")
    m.add_argument("--port", type=int, default=8765)
    m.set_defaults(fn=cmd_mcp)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
