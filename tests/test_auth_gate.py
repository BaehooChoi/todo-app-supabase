# 실행: 프로젝트 폴더에서  .venv\Scripts\python tests/test_auth_gate.py
# Supabase 모드의 "로그인 게이트"와 "사용자 토큰 전달"을 가짜 저장소로 확인한다.
# (실제 Supabase에는 접속하지 않는다. 실제 RLS 확인은 check_supabase.py로 한다.)
import os
import sys
import time

os.environ["STORAGE"] = "supabase"
os.environ["SUPABASE_URL"] = "https://dummy.supabase.co"
os.environ["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_dummykey0123456789"
os.environ["SECRET_KEY"] = "test-secret-key-0123456789abcdef"
sys.path.insert(0, ".")
import app as A  # noqa: E402
import store as S  # noqa: E402

fails = 0


def ok(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails += 1


# --- 가짜 저장소/가짜 인증 -----------------------------------------------------
DATA = {"tok-A": [{"id": 1, "title": "A의 할 일", "is_done": False, "due_date": None}],
        "tok-B": [{"id": 2, "title": "B의 할 일", "is_done": False, "due_date": None}],
        "tok-A2": [{"id": 1, "title": "A의 할 일", "is_done": False, "due_date": None}]}
CALLS = []


class FakeStore:
    name = "supabase"

    def __init__(self, url, key, token):
        CALLS.append((key, token))
        self.token = token

    def list_todos(self, sort, tag_id):
        return DATA[self.token], {}, []

    def list_tags(self):
        return []


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeAuth:
    def __init__(self):
        self.auth = self

    def sign_in_with_password(self, cred):
        if cred["password"] != "pw-correct":
            raise Exception("Invalid login credentials")
        tok = "tok-A" if cred["email"].startswith("a@") else "tok-B"
        return Obj(session=Obj(access_token=tok, refresh_token="r-" + tok,
                               expires_at=int(time.time()) + 3600, expires_in=3600),
                   user=Obj(email=cred["email"]))

    def sign_up(self, cred):
        return Obj(session=None, user=Obj(email=cred["email"]))

    def refresh_session(self, refresh_token):
        return Obj(session=Obj(access_token="tok-A2", refresh_token="r2",
                               expires_at=int(time.time()) + 3600, expires_in=3600))


A.store_module.SupabaseStore = FakeStore
A._auth_client = lambda: FakeAuth()

# --- 로그인 전에는 막힌다 -------------------------------------------------------
c = A.app.test_client()
r = c.get("/")
ok("로그인 전 목록 접근 -> 로그인으로 이동", r.status_code == 302 and "/login" in r.headers["Location"])
r = c.post("/todos", data={"title": "몰래 추가"})
ok("로그인 전 추가 -> 로그인으로 이동", r.status_code == 302 and "/login" in r.headers["Location"])
r = c.post("/todos/1/delete")
ok("로그인 전 삭제 -> 로그인으로 이동", r.status_code == 302 and "/login" in r.headers["Location"])
ok("로그인 화면은 열림", c.get("/login").status_code == 200 and "로그인" in c.get("/login").get_data(as_text=True))
ok("가입 화면은 열림", c.get("/signup").status_code == 200)
ok("저장소는 아직 만들어지지 않음", CALLS == [])

# --- 로그인 ------------------------------------------------------------------
r = c.post("/login", data={"email": "a@x.com", "password": "wrong"}, follow_redirects=True)
ok("틀린 비밀번호 거절", "올바르지 않습니다" in r.get_data(as_text=True))
r = c.post("/login", data={"email": "a@x.com", "password": "pw-correct"})
ok("A 로그인 -> 목록으로 이동", r.status_code == 302 and r.headers["Location"].endswith("/"))
h = c.get("/").get_data(as_text=True)
ok("A는 자기 할 일이 보임", "A의 할 일" in h and "a@x.com" in h)
ok("A에게 B의 할 일이 안 보임", "B의 할 일" not in h)

# --- 다른 사용자는 자기 토큰으로 접속 ---------------------------------------------
c2 = A.app.test_client()
c2.post("/login", data={"email": "b@x.com", "password": "pw-correct"})
h2 = c2.get("/").get_data(as_text=True)
ok("B는 자기 할 일만 보임", "B의 할 일" in h2 and "A의 할 일" not in h2)
tokens = [t for _, t in CALLS]
ok("요청마다 로그인한 사용자의 토큰으로 저장소를 만듦", "tok-A" in tokens and "tok-B" in tokens)
ok("공개(publishable) 키만 사용(secret 키 아님)", all(k.startswith("sb_publishable_") for k, _ in CALLS))

# --- 만료 임박 토큰은 갱신 ---------------------------------------------------------
with c.session_transaction() as s:
    s["expires_at"] = int(time.time()) + 5
CALLS.clear()
c.get("/")
ok("만료 임박 토큰 갱신 후 새 토큰 사용", CALLS and CALLS[-1][1] == "tok-A2")

# --- 로그아웃 ---------------------------------------------------------------------
r = c.post("/logout")
ok("로그아웃 -> 로그인으로 이동", r.status_code == 302 and "/login" in r.headers["Location"])
r = c.get("/")
ok("로그아웃 후 목록 접근 막힘", r.status_code == 302 and "/login" in r.headers["Location"])

# --- 설정 안전장치 ----------------------------------------------------------------
os.environ["SUPABASE_PUBLISHABLE_KEY"] = "sb_secret_notallowed0123456789"
try:
    S.supabase_settings()
    ok("secret 키를 공개 키 자리에 넣으면 거부", False)
except RuntimeError:
    ok("secret 키를 공개 키 자리에 넣으면 거부", True)

print("\n결과:", "모두 통과" if fails == 0 else f"{fails}개 실패")
sys.exit(1 if fails else 0)
