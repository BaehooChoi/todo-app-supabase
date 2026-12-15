"""Supabase 로그인 + RLS(행 수준 보안)를 계정 2개로 확인하는 스크립트.

사용: .venv\\Scripts\\python check_supabase.py
 - 먼저 앱(http://127.0.0.1:5000/signup)에서 테스트 계정 2개(A, B)를 만들어 둔다.
 - 실행하면 계정 A, B의 이메일·비밀번호를 물어본다. (테스트 계정용이라 입력이 화면에 보이며, 저장·출력하지 않는다)
 - 키 값은 출력하지 않는다. 공개(publishable) 키만 쓰고, RLS를 건너뛰는 secret 키는 쓰지 않는다.

확인하는 것
 1) A가 자기 할 일을 추가·조회·수정할 수 있다 (user_id가 A로 자동 기록됨)
 2) B에게는 A의 할 일이 보이지 않는다
 3) B가 A의 할 일을 수정·삭제해도 아무 일도 일어나지 않는다 (A의 할 일은 그대로)
 4) B가 남의 user_id로 할 일을 넣으려 하면 거부된다
 5) B가 A의 할 일에 B의 태그를 연결하려 하면 거부된다
 6) 로그인하지 않은 상태(공개 키만)로는 읽기·쓰기가 막힌다
"""
import getpass
import os
import sys

import db  # noqa: F401  (.env 읽기)
from supabase import create_client

URL = os.getenv("SUPABASE_URL", "").strip()
PUBLIC = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
missing = [n for n, v in [("SUPABASE_URL", URL), ("SUPABASE_PUBLISHABLE_KEY", PUBLIC)] if not v]
if missing:
    print("FAIL .env에 값이 없습니다:", ", ".join(missing))
    sys.exit(1)
if PUBLIC.startswith("sb_secret_"):
    print("FAIL SUPABASE_PUBLISHABLE_KEY에 secret 키가 들어 있습니다. 공개 키로 바꿔 주세요.")
    sys.exit(1)

failed = 0


def report(name, ok, detail=""):
    global failed
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))
    if not ok:
        failed += 1


def short(e):
    return " ".join(str(e).split())[:90]


def login(label):
    email = input(f"계정 {label} 이메일: ").strip()
    password = input(f"계정 {label} 비밀번호 (테스트 계정이라 화면에 보입니다): ").strip()
    c = create_client(URL, PUBLIC)
    res = c.auth.sign_in_with_password({"email": email, "password": password})
    c.postgrest.auth(res.session.access_token)  # 이후 요청은 이 사용자의 권한으로 실행된다
    return c, res.user.id


try:
    a, a_id = login("A")
    b, b_id = login("B")
except Exception as e:  # noqa: BLE001
    print("FAIL 로그인 실패:", short(e))
    print("     (앱의 /signup 에서 계정을 먼저 만들고, Supabase의 'Confirm email'이 꺼져 있는지 확인하세요)")
    sys.exit(1)
if a_id == b_id:
    print("FAIL 계정 A와 B가 같은 계정입니다. 서로 다른 계정을 쓰세요.")
    sys.exit(1)
print()

todo_id = tag_b = None
try:
    # 1) A가 추가·조회·수정
    row = a.table("todos").insert({"title": "check_supabase: A의 임시 할 일"}).execute().data[0]
    todo_id = row["id"]
    report("A가 할 일 추가", True)
    report("user_id가 A로 자동 기록", row["user_id"] == a_id)
    got = a.table("todos").select("id").eq("id", todo_id).execute().data
    report("A가 자기 할 일 조회", len(got) == 1)
    upd = a.table("todos").update({"is_done": True}).eq("id", todo_id).execute().data
    report("A가 자기 할 일 완료 표시(수정)", bool(upd) and upd[0]["is_done"] is True)

    # 2) B에게는 안 보임
    seen = b.table("todos").select("id").eq("id", todo_id).execute().data
    report("B에게 A의 할 일이 보이지 않음", len(seen) == 0, f"B에게 보인 행 {len(seen)}개")

    # 3) B가 수정·삭제를 시도해도 영향 없음
    b_upd = b.table("todos").update({"title": "B가 바꿈(들어가면 안 됨)"}).eq("id", todo_id).execute().data
    report("B의 수정 시도가 막힘", len(b_upd) == 0, f"영향받은 행 {len(b_upd)}개")
    b_del = b.table("todos").delete().eq("id", todo_id).execute().data
    report("B의 삭제 시도가 막힘", len(b_del) == 0, f"영향받은 행 {len(b_del)}개")
    still = a.table("todos").select("title,is_done").eq("id", todo_id).execute().data
    report("A의 할 일은 그대로 남아 있음",
           len(still) == 1 and still[0]["title"].startswith("check_supabase") and still[0]["is_done"] is True)

    # 4) 남의 user_id로 넣기
    try:
        leaked = b.table("todos").insert({"title": "B가 A 이름으로 넣음", "user_id": a_id}).execute().data
        report("B가 A의 user_id로 추가하는 것이 막힘", not leaked, "데이터가 들어감!" if leaked else "")
        if leaked:
            a.table("todos").delete().eq("id", leaked[0]["id"]).execute()
    except Exception as e:  # noqa: BLE001
        report("B가 A의 user_id로 추가하는 것이 막힘", True, "거부됨: " + short(e))

    # 5) 남의 할 일에 내 태그 연결
    tag_b = b.table("tags").insert({"name": "check_b_tag"}).execute().data[0]["id"]
    try:
        link = b.table("todo_tags").insert({"todo_id": todo_id, "tag_id": tag_b}).execute().data
        report("B가 A의 할 일에 태그 연결하는 것이 막힘", not link, "연결됨!" if link else "")
    except Exception as e:  # noqa: BLE001
        report("B가 A의 할 일에 태그 연결하는 것이 막힘", True, "거부됨: " + short(e))
except Exception as e:  # noqa: BLE001
    report("확인 중 예기치 않은 오류", False, short(e))
finally:
    # 임시 데이터 정리 (각자 자기 것만 지울 수 있다)
    try:
        if todo_id is not None:
            a.table("todos").delete().eq("id", todo_id).execute()
        if tag_b is not None:
            b.table("tags").delete().eq("id", tag_b).execute()
    except Exception as e:  # noqa: BLE001
        print("정리 중 오류:", short(e))

# 6) 로그인하지 않은 상태
anon = create_client(URL, PUBLIC)
try:
    data = anon.table("todos").select("*").execute().data
    report("로그인 없이 읽기가 막힘", len(data) == 0, f"행 {len(data)}개 보임")
except Exception as e:  # noqa: BLE001
    report("로그인 없이 읽기가 막힘", True, "거부됨: " + short(e))
try:
    leaked = anon.table("todos").insert({"title": "로그인 없이 넣은 데이터(들어가면 안 됨)"}).execute().data
    report("로그인 없이 쓰기가 막힘", not leaked, "데이터가 들어감!" if leaked else "")
except Exception as e:  # noqa: BLE001
    report("로그인 없이 쓰기가 막힘", True, "거부됨: " + short(e))

print("\n결과:", "모두 통과" if failed == 0 else f"{failed}개 실패")
sys.exit(1 if failed else 0)
