"""Allocate an immutable, independent public number to every non-guest."""

import secrets

import sqlalchemy as sa
from alembic import op

revision = "e8a75b9d3ca1"
down_revision = "9a41d13ffba0"
branch_labels = None
depends_on = None

UID_INDEX = "ix_users_public_id"
SUB_INDEX = "ix_users_mail_subscription"
INSERT = "users_uid_insert"
UPDATE = "users_uid_update"


def backfill(db):
    users = sa.table("users", sa.column("id"), sa.column("public_id", sa.Integer))
    taken = set(
        db.scalars(sa.select(users.c.public_id).where(users.c.public_id.is_not(None)))
    )
    initial = (
        sa.select(users.c.id)
        .where(~users.c.id.startswith("guest-"), users.c.public_id.is_(None))
        .order_by(users.c.id)
        .limit(500)
    )
    assign = (
        users.update()
        .where(users.c.id == sa.bindparam("owner"))
        .values(public_id=sa.bindparam("number"))
    )
    query = initial
    while ids := list(db.scalars(query)):
        values = []
        for owner in ids:
            for _ in range(100):
                candidate = 10_000_000 + secrets.randbelow(90_000_000)
                if candidate not in taken:
                    taken.add(candidate)
                    values.append({"owner": owner, "number": candidate})
                    break
            else:
                raise RuntimeError("Could not allocate a unique public ID")
        db.execute(assign, values)
        query = initial.where(users.c.id > ids[-1])


def guards(dialect):
    if dialect == "mysql":
        # InnoDB rejects reassignment because an issued number is referenced
        # by issued_uids. No stored-program privileges or global flags needed.
        op.create_check_constraint(
            "valid_public_id",
            "users",
            "(id LIKE 'guest-%' AND public_id IS NULL) OR "
            "(id NOT LIKE 'guest-%' AND public_id IS NOT NULL "
            "AND public_id BETWEEN 10000000 AND 99999999)",
        )
        return
    # SQLite's foreign_keys setting is per connection. Enforce the same
    # invariant even for an offline client with foreign keys disabled.
    invalid = """(NEW.id LIKE 'guest-%' AND NEW.public_id IS NOT NULL)
        OR (NEW.id NOT LIKE 'guest-%' AND
           (NEW.public_id IS NULL OR NEW.public_id NOT BETWEEN 10000000 AND 99999999))"""
    for name, action, condition in (
        (
            INSERT,
            "INSERT",
            invalid
            + " OR (NEW.public_id IS NOT NULL AND typeof(NEW.public_id) <> 'integer')",
        ),
        (
            UPDATE,
            "UPDATE OF id, public_id",
            "NEW.public_id IS NOT OLD.public_id OR " + invalid,
        ),
    ):
        op.execute(f"""CREATE TRIGGER {name} BEFORE {action} ON users
            WHEN {condition}
            BEGIN SELECT RAISE(ABORT, 'Invalid or immutable UID'); END""")
    op.execute("""CREATE TRIGGER users_uid_delete AFTER DELETE ON users
        WHEN OLD.public_id IS NOT NULL
        BEGIN DELETE FROM issued_uids WHERE public_id=OLD.public_id; END""")


def upgrade():
    # Retrying a partially applied revision must preserve issued numbers.
    db = op.get_bind()
    inspector = sa.inspect(db)
    if "public_id" not in {col["name"] for col in inspector.get_columns("users")}:
        op.add_column("users", sa.Column("public_id", sa.Integer(), nullable=True))
    indexes = {index["name"] for index in inspector.get_indexes("users")}
    if UID_INDEX not in indexes:
        op.create_index(UID_INDEX, "users", ["public_id"], unique=True)
    if SUB_INDEX not in indexes:
        op.create_index(SUB_INDEX, "users", ["mail_subscription"])
    backfill(db)
    if not inspector.has_table("issued_uids"):
        op.create_table(
            "issued_uids",
            sa.Column(
                "public_id",
                sa.Integer(),
                sa.ForeignKey(
                    "users.public_id", onupdate="RESTRICT", ondelete="CASCADE"
                ),
                primary_key=True,
                autoincrement=False,
            ),
        )
    op.execute("""INSERT INTO issued_uids (public_id)
        SELECT u.public_id FROM users u LEFT JOIN issued_uids i ON u.public_id=i.public_id
        WHERE u.public_id IS NOT NULL AND i.public_id IS NULL""")
    guards(db.dialect.name)


def downgrade():
    if op.get_bind().dialect.name == "sqlite":
        for trigger in ("users_uid_delete", UPDATE, INSERT):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    else:
        op.drop_constraint("valid_public_id", "users", type_="check")
    op.drop_table("issued_uids")
    op.drop_index(SUB_INDEX, table_name="users")
    op.drop_index(UID_INDEX, table_name="users")
    op.drop_column("users", "public_id")
