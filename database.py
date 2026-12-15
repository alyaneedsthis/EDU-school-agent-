from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

DATABASE_URL = "sqlite:///./eduagent.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _enable_sqlite_fts(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("PRAGMA journal_mode = WAL")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_fts(connection) -> None:
    connection.execute(
        text(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS document_fts
            USING fts5(
                chunk_text,
                document_id UNINDEXED,
                chunk_id UNINDEXED,
                filename UNINDEXED,
                tokenize = 'porter'
            )
            """
        )
    )
    connection.commit()
