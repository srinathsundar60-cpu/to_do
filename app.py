from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "todos.db"
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"


def get_connection() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                completed INTEGER NOT NULL DEFAULT 0,
                priority TEXT NOT NULL DEFAULT 'medium',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="DevOps-Todo", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class TodoCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    priority: Literal["low", "medium", "high"] = "medium"


class TodoUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)
    completed: Optional[bool] = None
    priority: Optional[Literal["low", "medium", "high"]] = None


class TodoOut(BaseModel):
    id: int
    title: str
    description: str
    completed: bool
    priority: Literal["low", "medium", "high"]
    created_at: str


def _row_to_todo(row: sqlite3.Row) -> TodoOut:
    return TodoOut(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        completed=bool(row["completed"]),
        priority=row["priority"],
        created_at=row["created_at"],
    )


@app.get("/")
def index():
    return FileResponse(TEMPLATES_DIR / "index.html")


@app.get("/api/health")
def health_check():
    return {"status": "ok", "database": str(DB_PATH)}


@app.get("/api/todos", response_model=list[TodoOut])
def list_todos(
    status_filter: Literal["all", "active", "completed"] = Query(
        default="all", alias="status"
    )
):
    query = "SELECT id, title, description, completed, priority, created_at FROM todos"
    if status_filter == "active":
        query += " WHERE completed = 0"
    elif status_filter == "completed":
        query += " WHERE completed = 1"
    query += " ORDER BY completed ASC, id DESC"

    with get_connection() as conn:
        rows = conn.execute(query).fetchall()
    return [_row_to_todo(row) for row in rows]


@app.post("/api/todos", response_model=TodoOut, status_code=status.HTTP_201_CREATED)
def create_todo(payload: TodoCreate):
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Title cannot be blank.")

    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO todos (title, description, completed, priority, created_at)
            VALUES (?, ?, 0, ?, ?)
            """,
            (title, payload.description.strip(), payload.priority, created_at),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, title, description, completed, priority, created_at FROM todos WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return _row_to_todo(row)


@app.patch("/api/todos/{todo_id}", response_model=TodoOut)
def update_todo(todo_id: int, payload: TodoUpdate):
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id, title, description, completed, priority, created_at FROM todos WHERE id = ?",
            (todo_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Todo not found.")

        title = existing["title"]
        if payload.title is not None:
            cleaned = payload.title.strip()
            if not cleaned:
                raise HTTPException(status_code=422, detail="Title cannot be blank.")
            title = cleaned

        description = (
            payload.description.strip()
            if payload.description is not None
            else existing["description"]
        )
        completed = (
            int(payload.completed)
            if payload.completed is not None
            else existing["completed"]
        )
        priority = (
            payload.priority if payload.priority is not None else existing["priority"]
        )

        conn.execute(
            """
            UPDATE todos
            SET title = ?, description = ?, completed = ?, priority = ?
            WHERE id = ?
            """,
            (title, description, completed, priority, todo_id),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT id, title, description, completed, priority, created_at FROM todos WHERE id = ?",
            (todo_id,),
        ).fetchone()
    return _row_to_todo(updated)


@app.delete("/api/todos/{todo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_todo(todo_id: int):
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
        conn.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Todo not found.")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
