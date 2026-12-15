-- Supabase(Postgres)용 스키마 + 로그인 사용자별 RLS 정책.
-- Supabase 대시보드 > SQL Editor 에 전체를 붙여 넣고 Run 한다. 여러 번 실행해도 된다.
--
-- 주의: 맨 위의 drop 문 때문에 todos/tags/todo_tags 의 기존 데이터가 지워진다.
--       (새 프로젝트이거나 시험 데이터만 있을 때 실행한다)

drop table if exists public.todo_tags;
drop table if exists public.todos cascade;
drop table if exists public.tags  cascade;

-- 표 ---------------------------------------------------------------
-- user_id: 이 행의 주인. 로그인한 사용자의 id(auth.uid())가 자동으로 들어간다.
create table public.todos (
    id         bigint generated always as identity primary key,
    user_id    uuid        not null default auth.uid() references auth.users(id) on delete cascade,
    title      text        not null check (char_length(title) between 1 and 200),
    memo       text,
    is_done    boolean     not null default false,
    due_date   date,
    done_at    timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table public.tags (
    id      bigint generated always as identity primary key,
    user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
    name    text not null check (char_length(name) between 1 and 20),
    color   text
);
-- 같은 사용자 안에서만, 대소문자만 다른 같은 이름은 한 태그로 취급
create unique index tags_user_name_lower_key on public.tags (user_id, lower(name));

create table public.todo_tags (
    todo_id bigint not null references public.todos(id) on delete cascade,
    tag_id  bigint not null references public.tags(id)  on delete cascade,
    primary key (todo_id, tag_id)
);

create index todos_user_id_idx on public.todos (user_id);
create index tags_user_id_idx  on public.tags  (user_id);

-- RLS 켜기 ---------------------------------------------------------
alter table public.todos     enable row level security;
alter table public.tags      enable row level security;
alter table public.todo_tags enable row level security;

-- RLS 정책: 로그인한 사용자(authenticated)는 자기 행만 조회·추가·수정·삭제할 수 있다.
-- using      : 읽기·수정·삭제할 때 "내 행인가"를 검사
-- with check : 추가·수정한 결과가 "내 행인가"를 검사 (남의 user_id로 넣는 것을 막는다)
create policy "todos: 내 행만" on public.todos
    for all to authenticated
    using      ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

create policy "tags: 내 행만" on public.tags
    for all to authenticated
    using      ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

-- 연결 표에는 user_id 열이 없으므로, 연결하려는 할 일과 태그가 모두 내 것일 때만 허용한다.
create policy "todo_tags: 내 할 일과 내 태그만" on public.todo_tags
    for all to authenticated
    using (
        exists (select 1 from public.todos t where t.id = todo_id and t.user_id = (select auth.uid()))
        and
        exists (select 1 from public.tags  g where g.id = tag_id  and g.user_id = (select auth.uid()))
    )
    with check (
        exists (select 1 from public.todos t where t.id = todo_id and t.user_id = (select auth.uid()))
        and
        exists (select 1 from public.tags  g where g.id = tag_id  and g.user_id = (select auth.uid()))
    );

-- 권한(grant) --------------------------------------------------------
-- 로그인 전(anon) 사용자에게는 이 표들에 대한 권한을 주지 않는다.
revoke all on public.todos, public.tags, public.todo_tags from anon;
grant usage on schema public to authenticated;
grant select, insert, update, delete on public.todos, public.tags, public.todo_tags to authenticated;
grant usage, select on all sequences in schema public to authenticated;
