import os
import time
from datetime import date

from flask import (
    Flask, abort, flash, redirect, render_template, request, session, url_for,
)

import db  # noqa: F401  (.env를 먼저 읽어 들인다)
import store as store_module

app = Flask(__name__)

# .env의 STORAGE(sqlite | supabase)에 따라 저장소가 정해진다.
STORAGE = os.getenv("STORAGE", "sqlite").strip().lower()

_secret = os.getenv("SECRET_KEY", "")
if STORAGE == "supabase" and (len(_secret) < 16 or _secret in ("change-me", "dev-only-change-me")):
    raise RuntimeError(
        "STORAGE=supabase 에서는 .env의 SECRET_KEY를 긴 임의 문자열로 바꿔야 합니다. "
        "(set_supabase_env.ps1을 실행하면 자동으로 만들어 줍니다)"
    )
# 로컬 전용(sqlite) 앱의 flash 메시지용 키. .env의 SECRET_KEY로 교체 가능.
app.secret_key = _secret or "dev-only-change-me"
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

MAX_TITLE = 200
MAX_TAG = 20
SORTS = ("new", "due")

if STORAGE == "supabase":
    # 서버는 공개(publishable) 키만 가진다. 데이터는 로그인한 사용자의 토큰으로 접근한다.
    SB_URL, SB_KEY = store_module.supabase_settings()
    _sqlite_store = None
else:
    SB_URL = SB_KEY = None
    _sqlite_store = store_module.get_store()


def current_store():
    """이 요청을 보낸 사용자의 저장소. supabase 모드에서는 그 사용자의 토큰으로 접속한다."""
    if _sqlite_store is not None:
        return _sqlite_store
    return store_module.SupabaseStore(SB_URL, SB_KEY, session["access_token"])


class _CurrentStore:
    def __getattr__(self, name):
        return getattr(current_store(), name)


store = _CurrentStore()


# ---------------------------------------------------------------------------
# 로그인 (supabase 모드에서만). 인증은 직접 만들지 않고 Supabase Auth에 맡긴다.
# ---------------------------------------------------------------------------
PUBLIC_ENDPOINTS = {"login", "signup", "static"}


def _auth_client():
    """인증용 클라이언트. 사용자 사이에 상태가 섞이지 않도록 호출할 때마다 새로 만든다."""
    from supabase import create_client

    return create_client(SB_URL, SB_KEY)


def _save_session(sess, email):
    session["access_token"] = sess.access_token
    session["refresh_token"] = sess.refresh_token
    session["expires_at"] = sess.expires_at or int(time.time()) + int(sess.expires_in or 3600)
    session["email"] = email


def _auth_message(exc):
    text = str(exc).lower()
    if "invalid login credentials" in text:
        return "이메일 또는 비밀번호가 올바르지 않습니다."
    if "email not confirmed" in text:
        return "이메일 확인이 끝나지 않았습니다. 확인 메일의 링크를 눌러 주세요."
    if "already registered" in text:
        return "이미 가입된 이메일입니다. 로그인해 주세요."
    if "password should be" in text or "at least" in text:
        return "비밀번호는 6자 이상이어야 합니다."
    if "valid email" in text or "invalid format" in text:
        return "이메일 형식이 올바르지 않습니다."
    return "처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요."


@app.before_request
def require_login():
    if STORAGE != "supabase" or request.endpoint in PUBLIC_ENDPOINTS:
        return None
    if not session.get("access_token"):
        return redirect(url_for("login"))
    # 토큰이 곧 만료되면 갱신한다.
    if session.get("expires_at", 0) - time.time() < 60:
        try:
            res = _auth_client().auth.refresh_session(session.get("refresh_token"))
            _save_session(res.session, session.get("email"))
        except Exception:  # noqa: BLE001
            session.clear()
            flash("로그인이 만료되었습니다. 다시 로그인해 주세요.")
            return redirect(url_for("login"))
    return None


@app.context_processor
def inject_user():
    return {"auth_enabled": STORAGE == "supabase", "user_email": session.get("email"), "storage": STORAGE}


@app.route("/login", methods=["GET", "POST"])
def login():
    if STORAGE != "supabase":
        return redirect(url_for("index"))
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not email or not password:
            flash("이메일과 비밀번호를 입력해 주세요.")
        else:
            try:
                res = _auth_client().auth.sign_in_with_password({"email": email, "password": password})
                session.clear()
                _save_session(res.session, res.user.email)
                return redirect(url_for("index"))
            except Exception as exc:  # noqa: BLE001
                flash(_auth_message(exc))
    return render_template("auth.html", mode="login")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if STORAGE != "supabase":
        return redirect(url_for("index"))
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not email or not password:
            flash("이메일과 비밀번호를 입력해 주세요.")
        elif len(password) < 6:
            flash("비밀번호는 6자 이상이어야 합니다.")
        else:
            try:
                res = _auth_client().auth.sign_up({"email": email, "password": password})
                if res.session:  # 이메일 확인이 꺼져 있으면 가입 즉시 로그인된다
                    session.clear()
                    _save_session(res.session, email)
                    return redirect(url_for("index"))
                flash("가입 요청이 접수되었습니다. 이메일 확인이 켜져 있다면 메일의 링크를 누른 뒤 로그인해 주세요.")
                return redirect(url_for("login"))
            except Exception as exc:  # noqa: BLE001
                flash(_auth_message(exc))
    return render_template("auth.html", mode="signup")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login") if STORAGE == "supabase" else url_for("index"))


try:  # 토큰이 만료·거부됐을 때 로그인 화면으로 보낸다
    from postgrest.exceptions import APIError

    @app.errorhandler(APIError)
    def _api_error(exc):
        text = str(exc)
        if "JWT" in text or "PGRST30" in text:
            session.clear()
            flash("로그인이 만료되었습니다. 다시 로그인해 주세요.")
            return redirect(url_for("login"))
        raise exc
except ImportError:  # sqlite 모드에서는 supabase 패키지가 없어도 된다
    pass


# ---------------------------------------------------------------------------
# 할 일
# ---------------------------------------------------------------------------
def back():
    """작업 후 같은 정렬·태그 필터 상태로 목록에 돌아간다."""
    return redirect(
        url_for("index", sort=request.args.get("sort"), tag=request.args.get("tag"))
    )


def parse_due(raw):
    """빈 값이면 (None, True), 올바른 YYYY-MM-DD면 (값, True), 아니면 (None, False)."""
    raw = (raw or "").strip()
    if not raw:
        return None, True
    try:
        return date.fromisoformat(raw).isoformat(), True
    except ValueError:
        return None, False


def parse_tags(raw):
    """쉼표로 구분된 태그 이름을 정리한다. (이름 목록, 오류 문구)를 돌려준다."""
    names, seen = [], set()
    for part in (raw or "").split(","):
        name = " ".join(part.split())
        if not name:
            continue
        if len(name) > MAX_TAG:
            return None, f"태그는 {MAX_TAG}자 이하로 입력해 주세요."
        key = name.lower()
        if key not in seen:
            seen.add(key)
            names.append(name)
    return names, None


@app.get("/")
def index():
    sort = request.args.get("sort", "new")
    if sort not in SORTS:
        sort = "new"
    tag_id = request.args.get("tag", type=int)
    todos, todo_tags, all_tags = store.list_todos(sort, tag_id)
    return render_template(
        "index.html",
        todos=todos,
        sort=sort,
        tag_id=tag_id,
        today=date.today().isoformat(),
        todo_tags=todo_tags,
        all_tags=all_tags,
    )


@app.post("/todos")
def add_todo():
    title = request.form.get("title", "").strip()
    if not title:
        flash("할 일 제목을 입력해 주세요.")
        return back()
    if len(title) > MAX_TITLE:
        flash(f"제목은 {MAX_TITLE}자 이하로 입력해 주세요.")
        return back()
    due, valid = parse_due(request.form.get("due_date"))
    if not valid:
        flash("마감일 형식이 올바르지 않습니다.")
        return back()
    names, error = parse_tags(request.form.get("tags"))
    if error:
        flash(error)
        return back()
    store.add_todo(title, due, names)
    return back()


@app.post("/todos/<int:todo_id>/due")
def set_due(todo_id):
    due, valid = parse_due(request.form.get("due_date"))
    if not valid:
        flash("마감일 형식이 올바르지 않습니다.")
        return back()
    if not store.set_due(todo_id, due):
        abort(404)
    return back()


@app.post("/todos/<int:todo_id>/toggle")
def toggle_todo(todo_id):
    if not store.toggle(todo_id):
        abort(404)
    return back()


@app.post("/todos/<int:todo_id>/delete")
def delete_todo(todo_id):
    if not store.delete(todo_id):
        abort(404)
    return back()


@app.post("/todos/<int:todo_id>/tags")
def add_tags(todo_id):
    names, error = parse_tags(request.form.get("tags"))
    if error:
        flash(error)
        return back()
    if not store.add_tags(todo_id, names):
        abort(404)
    return back()


@app.post("/todos/<int:todo_id>/tags/<int:tag_id>/remove")
def remove_tag(todo_id, tag_id):
    if not store.remove_tag(todo_id, tag_id):
        abort(404)
    return back()


@app.get("/tags")
def tags_page():
    return render_template("tags.html", tags=store.list_tags())


@app.post("/tags/<int:tag_id>/rename")
def rename_tag(tag_id):
    names, error = parse_tags(request.form.get("name"))
    if not error and len(names) != 1:
        error = "태그 이름을 하나만 입력해 주세요."
    if error:
        flash(error)
        return redirect(url_for("tags_page"))
    result = store.rename_tag(tag_id, names[0])
    if result == "missing":
        abort(404)
    if result == "duplicate":
        flash("이미 같은 이름의 태그가 있습니다.")
    return redirect(url_for("tags_page"))


@app.post("/tags/<int:tag_id>/delete")
def delete_tag(tag_id):
    if not store.delete_tag(tag_id):
        abort(404)
    return redirect(url_for("tags_page"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
