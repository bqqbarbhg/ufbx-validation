from ufbx_validation.driver import Context

SCHEMA = """

CREATE TABLE migrations (
    version INTEGER PRIMARY KEY
) STRICT;

CREATE TABLE source_file (
    path TEXT NOT NULL PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    mtime INTEGER NOT NULL,
    size INTEGER NOT NULL,
    info TEXT NOT NULL,
    result TEXT
) STRICT;

CREATE TABLE source_thumbnail (
    path TEXT NOT NULL REFERENCES source_file (path) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    thumbnail BLOB NOT NULL,
    PRIMARY KEY (path, stage)
) STRICT;

CREATE INDEX source_file_queue ON source_file (slug) WHERE result IS NULL;

"""

async def migrate(ctx: Context):

    # TODO: Actual migrations?
    with ctx.transaction() as db:

        migrations = db.execute(
            """
            SELECT 1 FROM sqlite_schema
            WHERE type = 'table' AND name = 'migrations'
            """
        ).fetchone()

        if migrations is None:
            db.executescript(SCHEMA)
