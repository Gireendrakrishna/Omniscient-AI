"""
SQLAlchemy 2.0 Declarative ORM Models (backend/orm_models.py)
Provides typed relational ORM mappings, foreign-key relationships, and query indexes
for both PostgreSQL (`DATABASE_URL=postgresql+psycopg://...`) and SQLite (`omniscient.db`).
"""

from typing import List, Optional
from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from config import get_env
from database import DB_PATH


class Base(DeclarativeBase):
    pass


class UserORM(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String, default="")
    full_name: Mapped[str] = mapped_column(String, nullable=False)
    role: Mapped[str] = mapped_column(String, default="user")
    institution: Mapped[str] = mapped_column(String, default="Omniscient AI University")
    department: Mapped[str] = mapped_column(String, default="Computer Science & AI")
    bio: Mapped[str] = mapped_column(Text, default="")
    streak: Mapped[int] = mapped_column(Integer, default=7)
    created_at: Mapped[str] = mapped_column(String, default="")

    conversations: Mapped[List["ConversationORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    memories: Mapped[List["MemoryORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    submissions: Mapped[List["SubmissionORM"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )


class ConversationORM(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("idx_orm_conv_user_updated", "user_id", "updated_at"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    active_agent: Mapped[str] = mapped_column(String, default="supervisor")
    updated_at: Mapped[str] = mapped_column(String, nullable=False)

    user: Mapped["UserORM"] = relationship(back_populates="conversations")
    messages: Mapped[List["MessageORM"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class MessageORM(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("idx_orm_msg_conv_created", "conversation_id", "created_at"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    sender_role: Mapped[str] = mapped_column(String, nullable=False)
    agent_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations_json: Mapped[str] = mapped_column(Text, default="[]")
    trace_json: Mapped[str] = mapped_column(Text, default="[]")
    attachments_json: Mapped[str] = mapped_column(Text, default="[]")
    optimized_prompt: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String, nullable=False)

    conversation: Mapped["ConversationORM"] = relationship(back_populates="messages")


class MemoryORM(Base):
    __tablename__ = "memories"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    key: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    memory_type: Mapped[str] = mapped_column(String, default="user_preference")
    is_user_approved: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)

    user: Mapped["UserORM"] = relationship(back_populates="memories")


class CourseORM(Base):
    __tablename__ = "courses"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    code: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    difficulty: Mapped[str] = mapped_column(String, default="intermediate")
    is_published: Mapped[int] = mapped_column(Integer, default=1)
    is_enrolled: Mapped[int] = mapped_column(Integer, default=1)
    modules_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[str] = mapped_column(String, nullable=False)

    quizzes: Mapped[List["QuizORM"]] = relationship(back_populates="course")
    assignments: Mapped[List["AssignmentORM"]] = relationship(back_populates="course")


class QuizORM(Base):
    __tablename__ = "quizzes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    course_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("courses.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    difficulty: Mapped[str] = mapped_column(String, default="intermediate")
    time_limit_minutes: Mapped[int] = mapped_column(Integer, default=20)
    questions_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[str] = mapped_column(String, nullable=False)

    course: Mapped[Optional["CourseORM"]] = relationship(back_populates="quizzes")


class AssignmentORM(Base):
    __tablename__ = "assignments"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    course_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("courses.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, default=100.0)
    rubric_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[str] = mapped_column(String, nullable=False)

    course: Mapped[Optional["CourseORM"]] = relationship(back_populates="assignments")
    submissions: Mapped[List["SubmissionORM"]] = relationship(
        back_populates="assignment", cascade="all, delete-orphan"
    )


class SubmissionORM(Base):
    __tablename__ = "submissions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    assignment_id: Mapped[str] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ai_evaluation_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String, default="evaluated")
    submitted_at: Mapped[str] = mapped_column(String, nullable=False)

    assignment: Mapped["AssignmentORM"] = relationship(back_populates="submissions")
    student: Mapped["UserORM"] = relationship(back_populates="submissions")


def get_sqlalchemy_url() -> str:
    dsn = get_env("DATABASE_URL")
    if dsn.startswith("postgresql://"):
        return dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    if dsn.startswith("postgres://"):
        return dsn.replace("postgres://", "postgresql+psycopg://", 1)
    return f"sqlite:///{DB_PATH.as_posix()}"


def build_orm_session_factory(url: Optional[str] = None) -> sessionmaker[Session]:
    target = url or get_sqlalchemy_url()
    engine = create_engine(target, future=True)
    if target.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_fk(dbapi_conn, _conn_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
