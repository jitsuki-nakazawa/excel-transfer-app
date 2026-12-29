"""所属課・利用者登録用のAccessデータベース（users.accdb）アクセス層。

初回起動時にpywin32(DAO)でaccdbファイルとテーブルを作成し、
通常のCRUDはpyodbc（Microsoft Access Driver）で行う。
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "users.accdb"
_db_init_lock = threading.Lock()
_db_access_lock = threading.RLock()

# 所属課マスタ（固定リスト）。表示・一覧取得時はアルファベット順に並べ替える。
DEPARTMENT_MASTER: tuple[str, ...] = (
    "実企", "実管", "SS実", "CS実", "回実", "制実",
    "PS実一", "PS実二", "PS実三", "eDR実", "実験部", "その他",
)


def _connection_string(path: Path) -> str:
    return f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};"


def postgres_enabled() -> bool:
    mode = os.environ.get("EXCEL_TRANSFER_STORAGE_MODE", "local").strip().lower()
    has_database = bool(os.environ.get("EXCEL_TRANSFER_DATABASE_URL"))
    has_bucket = bool(os.environ.get("EXCEL_TRANSFER_S3_BUCKET"))
    if mode == "aws":
        if not has_database or not has_bucket:
            raise RuntimeError(
                "AWS保存モードにはEXCEL_TRANSFER_DATABASE_URLとEXCEL_TRANSFER_S3_BUCKETの両方が必要です。"
            )
        return True
    if mode != "local":
        raise RuntimeError("EXCEL_TRANSFER_STORAGE_MODEはlocalまたはawsを指定してください。")
    if has_database or has_bucket:
        raise RuntimeError(
            "AWS保存先の環境変数を設定する場合はEXCEL_TRANSFER_STORAGE_MODE=awsが必要です。"
        )
    return False


def connect_postgres(*, row_factory=None, autocommit: bool = True) -> Any:
    import psycopg
    from psycopg.rows import namedtuple_row

    options = {
        "connect_timeout": 10,
        "row_factory": row_factory or namedtuple_row,
        "autocommit": autocommit,
        "sslmode": os.environ.get("EXCEL_TRANSFER_DATABASE_SSLMODE", "verify-full"),
    }
    sslrootcert = os.environ.get("EXCEL_TRANSFER_DATABASE_SSLROOTCERT")
    if sslrootcert:
        options["sslrootcert"] = sslrootcert
    return psycopg.connect(os.environ["EXCEL_TRANSFER_DATABASE_URL"], **options)


def _execute(cursor, query: str, *parameters):
    if postgres_enabled():
        return cursor.execute(query.replace("?", "%s"), parameters)
    return cursor.execute(query, *parameters)


def _current_time() -> datetime:
    return datetime.now(timezone.utc) if postgres_enabled() else datetime.now()


def _load_pyodbc():
    try:
        import pyodbc
    except ImportError as exc:
        raise RuntimeError(
            "ローカルAccess保存にはpyodbcとMicrosoft Access Database Engineが必要です。"
        ) from exc
    return pyodbc


def _escape_jet_literal(value: str) -> str:
    return value.replace("'", "''")


def _sync_department_master(conn: Any) -> None:
    """既存DBにDEPARTMENT_MASTERの未登録分を追加する（DEPARTMENT_MASTER追加時のマイグレーション用）。"""
    cur = conn.cursor()
    _execute(cur, "SELECT name FROM departments")
    existing = {row.name for row in cur.fetchall()}
    for name in DEPARTMENT_MASTER:
        if name not in existing:
            _execute(cur, "INSERT INTO departments (name) VALUES (?)", name)


def ensure_database() -> None:
    if postgres_enabled():
        conn = connect_postgres()
        try:
            conn.execute("SELECT 1 FROM departments LIMIT 0")
        finally:
            conn.close()
        return
    pyodbc = _load_pyodbc()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        with pyodbc.connect(_connection_string(DB_PATH), autocommit=True) as conn:
            _sync_department_master(conn)
        return
    with _db_init_lock:
        if DB_PATH.exists():  # 別スレッドがロック待ちの間に作成済みの場合はここで抜ける
            with pyodbc.connect(_connection_string(DB_PATH), autocommit=True) as conn:
                _sync_department_master(conn)
            return
        try:
            import pythoncom
            import win32com.client
        except ImportError as exc:
            raise RuntimeError(
                "利用者情報DBの作成にはpywin32が必要です。`pip install pywin32` を実行してください。"
            ) from exc

        # FlaskのワーカースレッドではCOMが未初期化のため、DAO(win32com)呼び出し前に明示的に初期化する。
        pythoncom.CoInitialize()
        try:
            dbe = win32com.client.Dispatch("DAO.DBEngine.120")
            workspace = dbe.Workspaces.Item(0)
            database = workspace.CreateDatabase(str(DB_PATH), ";LANGID=0x0411;CP=932;COUNTRY=0", 64)
            database.Execute(
                "CREATE TABLE departments ("
                "id COUNTER CONSTRAINT pk_departments PRIMARY KEY, "
                "name TEXT(100) NOT NULL, "
                "CONSTRAINT uq_departments_name UNIQUE (name))"
            )
            database.Execute(
                "CREATE TABLE users ("
                "id COUNTER CONSTRAINT pk_users PRIMARY KEY, "
                "department_id LONG NOT NULL, "
                "user_name TEXT(100) NOT NULL, "
                "system_id TEXT(50) NOT NULL, "
                "created_at DATETIME, "
                "CONSTRAINT fk_users_department FOREIGN KEY (department_id) REFERENCES departments (id), "
                "CONSTRAINT uq_users_system_id UNIQUE (system_id))"
            )
            database.Execute(
                "CREATE TABLE usage_log ("
                "id COUNTER CONSTRAINT pk_usage_log PRIMARY KEY, "
                "user_id LONG NOT NULL, "
                "department_id LONG NOT NULL, "
                "created_at DATETIME, "
                "CONSTRAINT fk_usage_log_user FOREIGN KEY (user_id) REFERENCES users (id), "
                "CONSTRAINT fk_usage_log_department FOREIGN KEY (department_id) REFERENCES departments (id))"
            )
            for name in DEPARTMENT_MASTER:
                database.Execute(f"INSERT INTO departments (name) VALUES ('{_escape_jet_literal(name)}')")
            database.Close()
        except Exception as exc:
            if DB_PATH.exists():
                DB_PATH.unlink(missing_ok=True)
            raise RuntimeError(
                "利用者情報DB(Access)の作成に失敗しました。Microsoft Access Database Engineが"
                "インストールされているか確認してください。"
            ) from exc
        finally:
            pythoncom.CoUninitialize()


def get_connection() -> Any:
    if postgres_enabled():
        return connect_postgres()
    ensure_database()
    pyodbc = _load_pyodbc()
    try:
        return pyodbc.connect(_connection_string(DB_PATH), autocommit=True)
    except pyodbc.Error as exc:
        raise RuntimeError(
            "利用者情報DB(Access)に接続できません。Microsoft Access Database Engine "
            "(64bit) がインストールされているか確認してください。"
        ) from exc


@contextmanager
def database_connection() -> Iterator[Any]:
    if postgres_enabled():
        conn = get_connection()
        try:
            yield conn
        finally:
            conn.close()
        return
    with _db_access_lock:
        conn = get_connection()
        try:
            yield conn
        finally:
            conn.close()


_DEPARTMENT_SORT_LAST = ("実験部", "その他")


def list_departments() -> list[dict[str, Any]]:
    with database_connection() as conn:
        cur = conn.cursor()
        _execute(cur, "SELECT id, name FROM departments")
        rows = [{"id": row.id, "name": row.name} for row in cur.fetchall()]
    # 「実験部」「その他」はアルファベット順に関わらず末尾に固定表示する。
    def sort_key(row: dict[str, Any]) -> tuple[int, str]:
        name = row["name"]
        if name in _DEPARTMENT_SORT_LAST:
            return (_DEPARTMENT_SORT_LAST.index(name) + 1, name)
        return (0, name)

    return sorted(rows, key=sort_key)


def list_users() -> list[dict[str, Any]]:
    with database_connection() as conn:
        cur = conn.cursor()
        _execute(
            cur,
            "SELECT u.id, d.name AS department_name, u.user_name, u.system_id, u.created_at "
            "FROM users AS u INNER JOIN departments AS d ON u.department_id = d.id "
            "ORDER BY u.id DESC"
        )
        columns = [col[0] for col in cur.description]
        rows = []
        for record in cur.fetchall():
            row = dict(zip(columns, record))
            if isinstance(row.get("created_at"), datetime):
                row["created_at"] = row["created_at"].strftime("%Y-%m-%d %H:%M")
            rows.append(row)
        return rows


def add_user(department_id: int, user_name: str, system_id: str) -> dict[str, Any]:
    user_name = str(user_name or "").strip()
    system_id = str(system_id or "").strip()
    if not department_id:
        raise ValueError("所属課を選択してください。")
    if not user_name:
        raise ValueError("利用者名を入力してください。")
    if not system_id:
        raise ValueError("情報システムIDを入力してください。")
    with database_connection() as conn:
        cur = conn.cursor()
        _execute(cur, "SELECT id, name FROM departments WHERE id = ?", department_id)
        department = cur.fetchone()
        if department is None:
            raise ValueError("選択された所属課が見つかりません。")
        _execute(cur, "SELECT id FROM users WHERE system_id = ?", system_id)
        if cur.fetchone() is not None:
            raise ValueError("この情報システムIDは既に登録されています。")
        _execute(
            cur,
            "INSERT INTO users (department_id, user_name, system_id, created_at) VALUES (?, ?, ?, ?)",
            department_id,
            user_name,
            system_id,
            _current_time(),
        )
    return {
        "department_id": department_id,
        "department_name": department.name,
        "user_name": user_name,
        "system_id": system_id,
    }


def update_user(system_id: str, department_id: int, user_name: str) -> dict[str, Any]:
    system_id = str(system_id or "").strip()
    user_name = str(user_name or "").strip()
    if not system_id:
        raise ValueError("情報システムIDが不明です。再度サインインしてください。")
    if not department_id:
        raise ValueError("所属課を選択してください。")
    if not user_name:
        raise ValueError("利用者名を入力してください。")
    with database_connection() as conn:
        cur = conn.cursor()
        _execute(cur, "SELECT id, name FROM departments WHERE id = ?", department_id)
        department = cur.fetchone()
        if department is None:
            raise ValueError("選択された所属課が見つかりません。")
        _execute(cur, "SELECT id FROM users WHERE system_id = ?", system_id)
        if cur.fetchone() is None:
            raise ValueError("利用者情報が見つかりません。")
        _execute(
            cur,
            "UPDATE users SET department_id = ?, user_name = ? WHERE system_id = ?",
            department_id,
            user_name,
            system_id,
        )
    return {
        "department_id": department_id,
        "department_name": department.name,
        "user_name": user_name,
        "system_id": system_id,
    }


def find_user_by_system_id(system_id: str) -> dict[str, Any] | None:
    system_id = str(system_id or "").strip()
    if not system_id:
        return None
    with database_connection() as conn:
        cur = conn.cursor()
        _execute(
            cur,
            "SELECT u.id, u.department_id, d.name AS department_name, u.user_name, u.system_id "
            "FROM users AS u INNER JOIN departments AS d ON u.department_id = d.id "
            "WHERE u.system_id = ?",
            system_id,
        )
        row = cur.fetchone()
        if row is None:
            return None
        columns = [col[0] for col in cur.description]
        return dict(zip(columns, row))


def record_usage(system_id: str) -> dict[str, Any]:
    with database_connection() as conn:
        user = find_user_by_system_id(system_id)
        if user is None:
            raise ValueError("情報システムIDが見つかりません。設定画面から利用者登録を行ってください。")
        cur = conn.cursor()
        _execute(
            cur,
            "INSERT INTO usage_log (user_id, department_id, created_at) VALUES (?, ?, ?)",
            user["id"],
            user["department_id"],
            _current_time(),
        )
    return user


def usage_summary() -> list[dict[str, Any]]:
    with database_connection() as conn:
        cur = conn.cursor()
        _execute(
            cur,
            "SELECT d.id, d.name AS department_name, "
            "(SELECT COUNT(*) FROM users AS u WHERE u.department_id = d.id) AS user_count, "
            "(SELECT COUNT(*) FROM usage_log AS g WHERE g.department_id = d.id) AS usage_count, "
            "(SELECT MAX(g2.created_at) FROM usage_log AS g2 WHERE g2.department_id = d.id) AS last_used_at "
            "FROM departments AS d"
        )
        columns = [col[0] for col in cur.description]
        rows = []
        for record in cur.fetchall():
            row = dict(zip(columns, record))
            if isinstance(row.get("last_used_at"), datetime):
                row["last_used_at"] = row["last_used_at"].strftime("%Y-%m-%d %H:%M")
            rows.append(row)
    return sorted(rows, key=lambda row: row["department_name"])
