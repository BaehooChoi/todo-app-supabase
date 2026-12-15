"""저장소 계층. .env의 STORAGE 값(sqlite | supabase)에 따라 구현을 고른다.

두 구현은 같은 메서드를 가진다. app.py는 어느 쪽인지 모르고 쓴다.
"""
import os
from datetime import datetime

import db


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _norm(name):
    return name.lower()


class SqliteStore:
    name = "sqlite"

    def __init__(self):
        db.init_db()

    def _conn(self):
        return db.get_conn()

    ORDERS = {
        "new": "created_at DESC, id DESC",
        # 마감일 없는 일은 맨 뒤, 같은 마감일끼리는 최신 등록 순
        "due": "due_date IS NULL, due_date ASC, created_at DESC, id DESC",
    }

    def list_todos(self, sort, tag_id):
        sql = "SELECT * FROM todos"
        params = []
        if tag_id is not None:
            sql += " WHERE id IN (SELECT todo_id FROM todo_tags WHERE tag_id = ?)"
            params.append(tag_id)
        sql += f" ORDER BY {self.ORDERS[sort]}"
        with self._conn() as conn:
            todos = [dict(r) for r in conn.execute(sql, params).fetchall()]
            all_tags = [
                dict(r)
                for r in conn.execute(
                    "SELECT g.id, g.name, COUNT(tt.todo_id) AS cnt FROM tags g "
                    "LEFT JOIN todo_tags tt ON tt.tag_id = g.id "
                    "GROUP BY g.id ORDER BY g.name"
                ).fetchall()
            ]
            rows = conn.execute(
                "SELECT tt.todo_id, g.id, g.name FROM todo_tags tt "
                "JOIN tags g ON g.id = tt.tag_id ORDER BY g.name"
            ).fetchall()
        todo_tags = {}
        for r in rows:
            todo_tags.setdefault(r["todo_id"], []).append({"id": r["id"], "name": r["name"]})
        return todos, todo_tags, all_tags

    def list_tags(self):
        with self._conn() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT g.id, g.name, COUNT(tt.todo_id) AS cnt FROM tags g "
                    "LEFT JOIN todo_tags tt ON tt.tag_id = g.id "
                    "GROUP BY g.id ORDER BY g.name"
                ).fetchall()
            ]

    def _attach(self, conn, todo_id, names):
        for name in names:
            row = conn.execute(
                "SELECT id FROM tags WHERE lower(name) = lower(?)", (name,)
            ).fetchone()
            tag_id = (
                row["id"]
                if row
                else conn.execute("INSERT INTO tags (name) VALUES (?)", (name,)).lastrowid
            )
            conn.execute(
                "INSERT OR IGNORE INTO todo_tags (todo_id, tag_id) VALUES (?, ?)",
                (todo_id, tag_id),
            )

    def add_todo(self, title, due, names):
        ts = _now()
        with self._conn() as conn:
            todo_id = conn.execute(
                "INSERT INTO todos (title, due_date, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (title, due, ts, ts),
            ).lastrowid
            self._attach(conn, todo_id, names)
        return todo_id

    def set_due(self, todo_id, due):
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE todos SET due_date = ?, updated_at = ? WHERE id = ?",
                (due, _now(), todo_id),
            )
            return cur.rowcount > 0

    def toggle(self, todo_id):
        with self._conn() as conn:
            row = conn.execute("SELECT is_done FROM todos WHERE id = ?", (todo_id,)).fetchone()
            if row is None:
                return False
            ts = _now()
            if row["is_done"]:
                conn.execute(
                    "UPDATE todos SET is_done = 0, done_at = NULL, updated_at = ? WHERE id = ?",
                    (ts, todo_id),
                )
            else:
                conn.execute(
                    "UPDATE todos SET is_done = 1, done_at = ?, updated_at = ? WHERE id = ?",
                    (ts, ts, todo_id),
                )
            return True

    def delete(self, todo_id):
        with self._conn() as conn:
            return conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,)).rowcount > 0

    def add_tags(self, todo_id, names):
        with self._conn() as conn:
            if conn.execute("SELECT 1 FROM todos WHERE id = ?", (todo_id,)).fetchone() is None:
                return False
            self._attach(conn, todo_id, names)
            conn.execute("UPDATE todos SET updated_at = ? WHERE id = ?", (_now(), todo_id))
            return True

    def remove_tag(self, todo_id, tag_id):
        with self._conn() as conn:
            return (
                conn.execute(
                    "DELETE FROM todo_tags WHERE todo_id = ? AND tag_id = ?", (todo_id, tag_id)
                ).rowcount
                > 0
            )

    def rename_tag(self, tag_id, name):
        """'ok' | 'missing' | 'duplicate'"""
        with self._conn() as conn:
            if conn.execute("SELECT 1 FROM tags WHERE id = ?", (tag_id,)).fetchone() is None:
                return "missing"
            if conn.execute(
                "SELECT 1 FROM tags WHERE lower(name) = lower(?) AND id != ?", (name, tag_id)
            ).fetchone():
                return "duplicate"
            conn.execute("UPDATE tags SET name = ? WHERE id = ?", (name, tag_id))
            return "ok"

    def delete_tag(self, tag_id):
        with self._conn() as conn:
            return conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,)).rowcount > 0


class SupabaseStore:
    """Supabase(Postgres)를 REST API로 사용한다. 로그인한 사용자의 토큰으로 접속한다.

    공개(publishable) 키 + 사용자 토큰으로 호출하므로 DB의 RLS 정책이 그대로 적용된다.
    RLS를 건너뛰는 secret(service_role) 키는 쓰지 않는다.
    """

    name = "supabase"

    def __init__(self, url, key, access_token):
        from supabase import create_client

        self.c = create_client(url, key)
        self.c.postgrest.auth(access_token)  # 이후 모든 요청은 이 사용자의 권한으로 실행된다

    def _t(self, table):
        return self.c.table(table)

    def _all_tags(self):
        return self._t("tags").select("id,name").order("name").execute().data

    def _counts(self, tags, links):
        counts = {t["id"]: 0 for t in tags}
        for link in links:
            if link["tag_id"] in counts:
                counts[link["tag_id"]] += 1
        return [{"id": t["id"], "name": t["name"], "cnt": counts[t["id"]]} for t in tags]

    def list_todos(self, sort, tag_id):
        ids = None
        if tag_id is not None:
            ids = [
                r["todo_id"]
                for r in self._t("todo_tags").select("todo_id").eq("tag_id", tag_id).execute().data
            ]
        if ids is not None and not ids:
            todos = []
        else:
            q = self._t("todos").select("*")
            if ids is not None:
                q = q.in_("id", ids)
            if sort == "due":
                q = q.order("due_date", desc=False, nullsfirst=False)
            q = q.order("created_at", desc=True).order("id", desc=True)
            todos = q.execute().data
        tags = self._all_tags()
        links = self._t("todo_tags").select("todo_id,tag_id").execute().data
        by_id = {t["id"]: t for t in tags}
        todo_tags = {}
        for link in links:
            tag = by_id.get(link["tag_id"])
            if tag:
                todo_tags.setdefault(link["todo_id"], []).append(tag)
        for lst in todo_tags.values():
            lst.sort(key=lambda t: t["name"])
        return todos, todo_tags, self._counts(tags, links)

    def list_tags(self):
        links = self._t("todo_tags").select("todo_id,tag_id").execute().data
        return self._counts(self._all_tags(), links)

    def _attach(self, todo_id, names):
        existing = {_norm(t["name"]): t["id"] for t in self._all_tags()}
        for name in names:
            tag_id = existing.get(_norm(name))
            if tag_id is None:
                tag_id = self._t("tags").insert({"name": name}).execute().data[0]["id"]
                existing[_norm(name)] = tag_id
            self._t("todo_tags").upsert(
                {"todo_id": todo_id, "tag_id": tag_id},
                on_conflict="todo_id,tag_id",
                ignore_duplicates=True,
            ).execute()

    def add_todo(self, title, due, names):
        ts = _now()
        row = (
            self._t("todos")
            .insert({"title": title, "due_date": due, "created_at": ts, "updated_at": ts})
            .execute()
            .data[0]
        )
        self._attach(row["id"], names)
        return row["id"]

    def set_due(self, todo_id, due):
        data = (
            self._t("todos")
            .update({"due_date": due, "updated_at": _now()})
            .eq("id", todo_id)
            .execute()
            .data
        )
        return bool(data)

    def toggle(self, todo_id):
        rows = self._t("todos").select("is_done").eq("id", todo_id).execute().data
        if not rows:
            return False
        ts = _now()
        if rows[0]["is_done"]:
            patch = {"is_done": False, "done_at": None, "updated_at": ts}
        else:
            patch = {"is_done": True, "done_at": ts, "updated_at": ts}
        self._t("todos").update(patch).eq("id", todo_id).execute()
        return True

    def delete(self, todo_id):
        return bool(self._t("todos").delete().eq("id", todo_id).execute().data)

    def add_tags(self, todo_id, names):
        if not self._t("todos").select("id").eq("id", todo_id).execute().data:
            return False
        self._attach(todo_id, names)
        self._t("todos").update({"updated_at": _now()}).eq("id", todo_id).execute()
        return True

    def remove_tag(self, todo_id, tag_id):
        return bool(
            self._t("todo_tags")
            .delete()
            .eq("todo_id", todo_id)
            .eq("tag_id", tag_id)
            .execute()
            .data
        )

    def rename_tag(self, tag_id, name):
        tags = self._all_tags()
        if not any(t["id"] == tag_id for t in tags):
            return "missing"
        if any(t["id"] != tag_id and _norm(t["name"]) == _norm(name) for t in tags):
            return "duplicate"
        self._t("tags").update({"name": name}).eq("id", tag_id).execute()
        return "ok"

    def delete_tag(self, tag_id):
        return bool(self._t("tags").delete().eq("id", tag_id).execute().data)


def supabase_settings():
    """Supabase 접속 주소와 공개(publishable) 키를 .env에서 읽는다."""
    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError(
            "STORAGE=supabase 이지만 .env에 SUPABASE_URL 또는 SUPABASE_PUBLISHABLE_KEY가 없습니다."
        )
    if key.startswith("sb_secret_"):
        raise RuntimeError(
            "SUPABASE_PUBLISHABLE_KEY에 secret 키가 들어 있습니다. "
            "secret 키는 RLS를 건너뛰므로 쓰지 않습니다. sb_publishable_ 로 시작하는 키를 넣어 주세요."
        )
    return url, key


def get_store():
    """sqlite 저장소를 만든다. supabase는 로그인한 사용자의 토큰이 필요하므로
    app.py가 요청마다 SupabaseStore(url, key, access_token)를 만든다."""
    kind = os.getenv("STORAGE", "sqlite").strip().lower()
    if kind == "supabase":
        raise RuntimeError("supabase 저장소는 사용자 토큰이 필요합니다. app.py의 current_store()를 쓰세요.")
    if kind != "sqlite":
        raise RuntimeError("STORAGE 값은 sqlite 또는 supabase 여야 합니다.")
    return SqliteStore()
