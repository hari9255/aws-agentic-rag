"""Connect to Aurora PostgreSQL with a short-lived IAM token (no password)."""
import os

import boto3
import certifi
import psycopg


def connect(timeout=10):
    host = os.environ["DB_HOST"]
    user = os.environ["DB_USER"]
    token = boto3.client("rds").generate_db_auth_token(
        DBHostname=host, Port=5432, DBUsername=user
    )
    return psycopg.connect(
        host=host,
        port=5432,
        dbname=os.environ.get("DB_NAME", "postgres"),
        user=user,
        password=token,
        sslmode="verify-full",
        sslrootcert=certifi.where(),
        connect_timeout=timeout,
    )
