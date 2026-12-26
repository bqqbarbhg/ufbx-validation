import argparse
import tomllib
import os

from ufbx_validation.driver import Driver
from ufbx_validation.indexer import IndexOptions, index_project
from ufbx_validation.scheduler import ProcessOptions, process_project
from ufbx_validation.database import migrate
from ufbx_validation.server import serve_http

def do_index(driver: Driver, options: IndexOptions=IndexOptions()):
    print("Indexing project...")
    results = driver.execute(index_project, options)
    for name, info in results.items():
        print(f"  {name}: files={info.file_count}, errors={info.error_count}")

def serve(driver: Driver, args):
    if not args.no_reindex:
        do_index(driver)
    serve_http(driver, args.port)

def index(driver: Driver, args):
    do_index(driver, IndexOptions(force=args.force, reset=args.reset))

def process(driver: Driver, args):
    if not args.no_reindex:
        do_index(driver)

    print("Processing cases...")
    driver.execute(process_project, ProcessOptions(force=args.force))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", "-C", required=True, help="Path to config .toml file")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")
    parser.add_argument("--no-migrate", action="store_true", help="Do not implicitly migrate the database")
    parser.add_argument("--no-reindex", action="store_true", help="Do not implicitly reindex the case")
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("serve", help="Start a persistent local server")
    p.add_argument("--port", type=int, default=8040, help="HTTP server port (default: %(default)s)")
    p.set_defaults(func=serve)

    p = commands.add_parser("index", help="Index source files")
    p.add_argument("--force", action="store_true", help="Reindex even unchanged files")
    p.add_argument("--reset", action="store_true", help="Delete the existing index before indexing")
    p.set_defaults(func=index)

    p = commands.add_parser("process", help="Process source files")
    p.add_argument("--force", action="store_true", help="Reprocess files even if they already have results")
    p.set_defaults(func=process)

    args = parser.parse_args()

    with open(args.config, "rb") as file:
        config = tomllib.load(file)

    config_root = os.path.dirname(args.config)
    driver = Driver(config_root, config, args.verbose)

    if not args.no_migrate:
        driver.execute(migrate)

    args.func(driver, args)
