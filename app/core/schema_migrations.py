from sqlalchemy import Connection, inspect


def migrate_quote_idempotency_columns(connection: Connection) -> None:
    inspector = inspect(connection)
    if "quotes" not in inspector.get_table_names():
        return

    column_names = {column["name"] for column in inspector.get_columns("quotes")}
    if "idempotency_key" not in column_names:
        connection.exec_driver_sql(
            "ALTER TABLE quotes ADD COLUMN idempotency_key VARCHAR(128)"
        )
    if "request_hash" not in column_names:
        connection.exec_driver_sql(
            "ALTER TABLE quotes ADD COLUMN request_hash VARCHAR(64)"
        )

    inspector = inspect(connection)
    unique_constraints = inspector.get_unique_constraints("quotes")
    unique_indexes = inspector.get_indexes("quotes")
    has_unique_idempotency_key = any(
        constraint.get("column_names") == ["idempotency_key"]
        for constraint in unique_constraints
    ) or any(
        index.get("unique")
        and index.get("column_names") == ["idempotency_key"]
        for index in unique_indexes
    )
    if not has_unique_idempotency_key:
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "uq_quotes_idempotency_key ON quotes (idempotency_key)"
        )
