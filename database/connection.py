import os
import psycopg
from dotenv import load_dotenv

load_dotenv()


def get_connection():

    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not configured."
        )

    return psycopg.connect(database_url)


def test_connection():

    with get_connection() as conn:

        with conn.cursor() as cur:

            cur.execute("""
                SELECT
                    current_database(),
                    current_schema(),
                    COUNT(*)
                FROM public.skills;
            """)

            return cur.fetchone()