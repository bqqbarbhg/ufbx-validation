import argparse
import tomllib
import os

from ufbx_validation.driver import Driver
from ufbx_validation.indexer import IndexOptions, index_project
from ufbx_validation.database import migrate

def serve(driver: Driver, args):
    raise NotImplementedError("serve")

def index(driver: Driver, args):
    print("Indexing project...")
    results = driver.execute(index_project, IndexOptions(force=args.force, reset=args.reset))
    for name, info in results.items():
        print(f"  {name}: files={info.file_count}, errors={info.error_count}")

def run(driver: Driver, args):
    raise NotImplementedError("run")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", "-C", required=True, help="Path to config .toml file")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("serve", help="Start a persistent local server")
    p.set_defaults(func=serve)

    p = commands.add_parser("index", help="Index source files")
    p.add_argument("--force", action="store_true", help="Reindex even unchanged files")
    p.add_argument("--reset", action="store_true", help="Delete the existing index before indexing")
    p.set_defaults(func=index)

    p = commands.add_parser("run", help="Execute a single case")
    p.add_argument("case")
    p.set_defaults(func=run)

    args = parser.parse_args()

    with open(args.config, "rb") as file:
        config = tomllib.load(file)

    config_root = os.path.dirname(args.config)
    driver = Driver(config_root, config, args.verbose)
    driver.execute(migrate)

    args.func(driver, args)
