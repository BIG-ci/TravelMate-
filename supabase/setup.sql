-- ============================================================
-- 智旅：Supabase 初始化脚本（可重复执行，幂等）
-- 在 Supabase 控制台 SQL Editor 里执行（已执行过旧版也可直接再跑一遍）。
-- 前置：五张表已建（见项目根目录 sql.txt）。
-- 内容：profiles 增加 gender 字段 + 注册触发器（写入 username/gender）+ 五表 RLS policy。
-- ============================================================

-- 1) profiles 增加 gender 字段（注册时选择的性别）
alter table public.profiles add column if not exists gender text;

-- 2) 注册触发器：把 username / gender 从注册元数据写入 profiles
create or replace function public.handle_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, username, gender)
  values (
    new.id,
    new.raw_user_meta_data ->> 'username',
    new.raw_user_meta_data ->> 'gender'
  );
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- 3) profiles：本人可查/改（插入由触发器完成，无需 insert policy）
drop policy if exists "profiles_select_own" on profiles;
create policy "profiles_select_own" on profiles for select using (auth.uid() = id);
drop policy if exists "profiles_update_own" on profiles;
create policy "profiles_update_own" on profiles for update using (auth.uid() = id);

-- 4) sessions：本人可读写删
drop policy if exists "sessions_select_own" on sessions;
create policy "sessions_select_own" on sessions for select using (auth.uid() = user_id);
drop policy if exists "sessions_insert_own" on sessions;
create policy "sessions_insert_own" on sessions for insert with check (auth.uid() = user_id);
drop policy if exists "sessions_update_own" on sessions;
create policy "sessions_update_own" on sessions for update using (auth.uid() = user_id);
drop policy if exists "sessions_delete_own" on sessions;
create policy "sessions_delete_own" on sessions for delete using (auth.uid() = user_id);

-- 5) messages：经所属会话归属
drop policy if exists "messages_select_own" on messages;
create policy "messages_select_own" on messages for select using (
  exists (select 1 from sessions s where s.id = session_id and s.user_id = auth.uid()));
drop policy if exists "messages_insert_own" on messages;
create policy "messages_insert_own" on messages for insert with check (
  exists (select 1 from sessions s where s.id = session_id and s.user_id = auth.uid()));
drop policy if exists "messages_delete_own" on messages;
create policy "messages_delete_own" on messages for delete using (
  exists (select 1 from sessions s where s.id = session_id and s.user_id = auth.uid()));

-- 6) trips：本人可读写删
drop policy if exists "trips_select_own" on trips;
create policy "trips_select_own" on trips for select using (auth.uid() = user_id);
drop policy if exists "trips_insert_own" on trips;
create policy "trips_insert_own" on trips for insert with check (auth.uid() = user_id);
drop policy if exists "trips_update_own" on trips;
create policy "trips_update_own" on trips for update using (auth.uid() = user_id);
drop policy if exists "trips_delete_own" on trips;
create policy "trips_delete_own" on trips for delete using (auth.uid() = user_id);

-- 7) itinerary_items：经所属行程归属
drop policy if exists "itinerary_items_select_own" on itinerary_items;
create policy "itinerary_items_select_own" on itinerary_items for select using (
  exists (select 1 from trips t where t.id = trip_id and t.user_id = auth.uid()));
drop policy if exists "itinerary_items_insert_own" on itinerary_items;
create policy "itinerary_items_insert_own" on itinerary_items for insert with check (
  exists (select 1 from trips t where t.id = trip_id and t.user_id = auth.uid()));
drop policy if exists "itinerary_items_delete_own" on itinerary_items;
create policy "itinerary_items_delete_own" on itinerary_items for delete using (
  exists (select 1 from trips t where t.id = trip_id and t.user_id = auth.uid()));
