# Todo 앱

내 컴퓨터에서 도는 할 일(Todo) 앱입니다. 처음에는 로컬 SQLite DB로 만들고, 같은 앱의 저장소를 Supabase(Postgres)로 바꿔 쓸 수 있게 전환했습니다. `.env`의 `STORAGE` 값 하나로 두 저장소를 오갑니다. Supabase 모드에서는 Supabase Auth로 로그인하고, RLS(행 수준 보안)로 **내 할 일만** 읽고 쓸 수 있습니다.

- 요구사항: [PRD.md](PRD.md)
- 개발 기록(Epic·User Story·Task·스프린트 결과): [백로그_Todo앱.md](백로그_Todo앱.md)

## 기능

- 할 일 추가 / 목록 / 완료 표시 / 삭제
- 마감일: 입력·수정, `지연`·`오늘` 표시, 마감일순 정렬
- 태그: 여러 개 붙이기, 태그로 필터링, 태그 이름 변경·삭제
- 껐다 켜도 데이터 유지 (로컬 DB, Supabase 모두)
- Supabase 모드: 회원가입·로그인(Supabase Auth), 로그인한 사용자별 RLS

## 기술

Python 3 · Flask · SQLite(내장 `sqlite3`) · Supabase(`supabase-py`, Supabase Auth, RLS) · `python-dotenv`

## 실행 방법

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # 만든 뒤 .env를 열어 값을 채웁니다
.venv\Scripts\python app.py # http://127.0.0.1:5000
```

`.env` 주요 값 (실제 값은 저장소에 올리지 않습니다)

| 이름 | 설명 |
| --- | --- |
| `STORAGE` | `sqlite`(기본) 또는 `supabase` |
| `DB_PATH` | SQLite 파일 경로 |
| `SECRET_KEY` | 로그인 세션 서명용 긴 임의 문자열 (`set_supabase_env.ps1`이 자동 생성) |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | Supabase 사용 시. **공개 키만** 씁니다 |

### Supabase로 전환하기

1. Supabase 프로젝트를 만들고, Authentication > Sign In / Providers > Email 에서 **Confirm email**을 끕니다(개발·실습용).
2. [supabase_schema.sql](supabase_schema.sql) 전체를 SQL Editor에 붙여 넣고 Run 합니다. 표 3개, `user_id`, **RLS 켜기와 정책**, 권한이 한 번에 만들어집니다.
3. `.\set_supabase_env.ps1` 을 실행해 Project URL과 Publishable key를 `.env`에 넣습니다. (`STORAGE=supabase`로 바뀝니다)
4. `.venv\Scripts\python app.py` 로 실행하고 http://127.0.0.1:5000/signup 에서 계정을 만듭니다.
5. 계정 2개(A, B)를 만든 뒤 `.venv\Scripts\python check_supabase.py` 로 RLS를 확인합니다.

### 보안 구조

- 화면은 Flask 백엔드에만 요청하고, Supabase 호출은 백엔드가 합니다.
- 백엔드는 **공개 키 + 로그인한 사용자의 토큰**으로 Supabase를 호출하므로 RLS 정책이 실제로 적용됩니다.
- RLS를 건너뛰는 secret(service_role) 키는 쓰지 않습니다. `.env`에도 넣지 않습니다.
- 정책: `todos`·`tags`는 `auth.uid() = user_id`인 행만, `todo_tags`는 내 할 일과 내 태그를 잇는 행만 허용합니다.
- 로그인 정보는 서명된 HttpOnly 쿠키(Flask 세션)에 두고, 토큰이 만료되기 전에 자동으로 갱신합니다.

## 테스트

```powershell
.venv\Scripts\python tests\test_crud.py
.venv\Scripts\python tests\test_due_date.py
.venv\Scripts\python tests\test_tags.py
.venv\Scripts\python tests\test_auth_gate.py   # Supabase 모드의 로그인 게이트(가짜 저장소)
```

임시 DB를 만들어 쓰므로 실제 데이터는 건드리지 않습니다. `test_auth_gate.py`는 Supabase에 접속하지 않고 로그인 게이트와 토큰 전달만 확인합니다. 실제 RLS는 `check_supabase.py`로 확인합니다.

## 작동 화면 (로컬 SQLite)

| 추가 | 완료 표시 |
| --- | --- |
| ![추가](screenshots/local-1-added.jpg) | ![완료](screenshots/local-2-completed.jpg) |

| 서버를 껐다 켠 뒤에도 남음 | 삭제 |
| --- | --- |
| ![재시작 후](screenshots/local-3-after-restart.jpg) | ![삭제](screenshots/local-4-deleted.jpg) |

## 작동 화면 (Supabase)

| 계정 A: 할 일 추가 (저장소 배지 `supabase`) | 계정 B: A의 할 일이 보이지 않음 (RLS) |
| --- | --- |
| ![계정 A](screenshots/supabase-1-A.png) | ![계정 B](screenshots/supabase-2-B-empty.png) |

`check_supabase.py` 실행 결과 (계정 2개로 확인, 모두 통과):

![RLS 자동 확인](screenshots/supabase-3-rls-check.png)

## 확인 기록

> 아래 내용은 제가 직접 확인한 결과로 적습니다.

- 클라우드 전환 확인: set_supabase_env.ps1로 Supabase 주소와 공개 키를 .env에 저장하고 STORAGE=supabase로 바꿔 앱을 다시 켰다. 로그인 화면이 나왔고, 가입한 계정으로 할 일을 추가하니 화면 배지가 supabase로 바뀌며 Supabase에 저장되고 조회됐다.
- RLS 확인: 계정 B로 로그인하니 계정 A의 할 일이 보이지 않았다. check_supabase.py의 11개 항목(B의 수정·삭제 시도, A의 user_id로 추가, 로그인 없는 읽기·쓰기)이 모두 기대한 대로 막히거나 통과해, 결과가 "모두 통과"로 나왔다.
- 겪은 문제: (1) 브라우저 자동 번역이 SQL 편집기의 코드를 한글로 바꿔 보여 번역을 끄고 다시 붙여 넣어 실행했다. (2) check_supabase.py가 비밀번호 입력을 받지 않아 프로그램이 멈춘 것처럼 보였다. 원인은 Windows에서 숨김 입력칸에 붙여 넣기가 되지 않는 것이었고, 테스트 계정은 비밀번호가 보이게 입력받도록 고쳐 해결했다.