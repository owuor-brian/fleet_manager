// A stand-in for the parts of supabase-js the app uses, backed by PGlite.
// Every request runs as SQL in its own transaction with the signed-in user's
// role and id, exactly as PostgREST would, so row-level security, triggers
// and the audit log behave as they do in production.
import type { PGlite, Transaction } from '@electric-sql/pglite';

type Row = Record<string, unknown>;
type Role = 'anon' | 'authenticated' | 'service_role';

export interface DemoError {
  message: string;
  code?: string;
  details?: string;
  hint?: string;
}

interface Result {
  data: any;
  error: DemoError | null;
  count: number | null;
  status: number;
  statusText: string;
}

export interface DemoUser {
  id: string;
  email: string;
  app_metadata: Row;
  user_metadata: Row;
  aud: 'authenticated';
  created_at: string;
}

export interface DemoSession {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: DemoUser;
}

export interface ChangeEvent {
  table: string;
  event: 'INSERT' | 'UPDATE' | 'DELETE';
  new: Row | null;
  old: Row | null;
}

const SESSION_KEY = 'fleet-demo-session';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
const NAME = /^[a-z_][a-z0-9_]*$/;
function ident(name: string): string {
  if (!NAME.test(name)) throw new Error(`Unsupported name in demo query: ${name}`);
  return `"${name}"`;
}

function toError(e: unknown): DemoError {
  const err = e as { message?: string; code?: string; detail?: string; hint?: string };
  return { message: err?.message ?? String(e), code: err?.code, details: err?.detail, hint: err?.hint };
}

function parseJson<T>(v: unknown): T {
  return (typeof v === 'string' ? JSON.parse(v) : v) as T;
}

/** Run fn in one transaction as the given role, with auth.uid() = userId. */
export async function withRole<T>(db: PGlite, userId: string | null, role: Role | null, fn: (tx: Transaction) => Promise<T>): Promise<T> {
  return db.transaction(async (tx) => {
    await tx.query(`select set_config('request.jwt.claim.sub', $1, true)`, [userId ?? '']);
    if (role) await tx.exec(`set local role ${role}`);
    return fn(tx);
  });
}

// ---------------------------------------------------------------------------
// Select-list parsing: "id, plate, vehicles(plate, make), notifications(*)"
// ---------------------------------------------------------------------------
type SelItem =
  | { kind: 'star' }
  | { kind: 'col'; name: string; alias?: string }
  | { kind: 'embed'; rel: string; alias?: string; items: SelItem[] };

function splitTopLevel(s: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let cur = '';
  for (const ch of s) {
    if (ch === '(') depth++;
    if (ch === ')') depth--;
    if (ch === ',' && depth === 0) {
      parts.push(cur);
      cur = '';
    } else cur += ch;
  }
  if (cur.trim()) parts.push(cur);
  return parts.map((p) => p.trim()).filter(Boolean);
}

export function parseSelect(s: string): SelItem[] {
  return splitTopLevel(s.replace(/\s+/g, ' ')).map((part): SelItem => {
    if (part === '*') return { kind: 'star' };
    const embed = /^(?:([a-z_][a-z0-9_]*):)?([a-z_][a-z0-9_]*)(?:!inner)?\s*\((.*)\)$/s.exec(part);
    if (embed) return { kind: 'embed', alias: embed[1], rel: embed[2], items: parseSelect(embed[3]) };
    const col = /^(?:([a-z_][a-z0-9_]*):)?([a-z_][a-z0-9_]*)$/.exec(part);
    if (col) return { kind: 'col', alias: col[1], name: col[2] };
    throw new Error(`Unsupported select item in demo: ${part}`);
  });
}

interface ForeignKey {
  tbl: string;
  col: string;
  ref: string;
  refcol: string;
}

class SqlBuilder {
  params: unknown[] = [];
  constructor(private fks: ForeignKey[]) {}

  param(v: unknown): string {
    this.params.push(v);
    return `$${this.params.length}`;
  }

  /** Column expressions for a top-level select over `alias`. */
  columns(table: string, alias: string, items: SelItem[]): string {
    return items
      .map((it) => {
        if (it.kind === 'star') return `${alias}.*`;
        if (it.kind === 'col') return `${alias}.${ident(it.name)} as ${ident(it.alias ?? it.name)}`;
        return `(${this.embed(table, alias, it, 1)}) as ${ident(it.alias ?? it.rel)}`;
      })
      .join(', ');
  }

  private jsonObject(table: string, alias: string, items: SelItem[], depth: number): string {
    const parts: string[] = [];
    const pairs: string[] = [];
    for (const it of items) {
      if (it.kind === 'star') parts.push(`to_jsonb(${alias})`);
      else if (it.kind === 'col') pairs.push(`'${it.alias ?? it.name}', ${alias}.${ident(it.name)}`);
      else pairs.push(`'${it.alias ?? it.rel}', (${this.embed(table, alias, it, depth + 1)})`);
    }
    if (pairs.length) parts.push(`jsonb_build_object(${pairs.join(', ')})`);
    return parts.length ? parts.join(' || ') : `'{}'::jsonb`;
  }

  /** Correlated subquery for an embedded relation, found from foreign keys. */
  private embed(table: string, alias: string, it: Extract<SelItem, { kind: 'embed' }>, depth: number): string {
    const child = `e${depth}`;
    const obj = this.jsonObject(it.rel, child, it.items, depth);
    const toOne = this.fks.find((f) => f.tbl === table && f.ref === it.rel);
    if (toOne) {
      return `select ${obj} from public.${ident(it.rel)} ${child} where ${child}.${ident(toOne.refcol)} = ${alias}.${ident(toOne.col)}`;
    }
    const toMany = this.fks.find((f) => f.tbl === it.rel && f.ref === table);
    if (toMany) {
      return `select coalesce(jsonb_agg(${obj}), '[]'::jsonb) from public.${ident(it.rel)} ${child} where ${child}.${ident(toMany.col)} = ${alias}.${ident(toMany.refcol)}`;
    }
    throw new Error(`No relationship between ${table} and ${it.rel}`);
  }
}

// ---------------------------------------------------------------------------
// Filters
// ---------------------------------------------------------------------------
type Filter =
  | { kind: 'op'; col: string; op: string; value: unknown; negate?: boolean }
  | { kind: 'or'; filters: Filter[] };

const OPS: Record<string, string> = { eq: '=', neq: '<>', gt: '>', gte: '>=', lt: '<', lte: '<=', like: 'like', ilike: 'ilike' };

function parseOr(expr: string): Filter[] {
  return splitTopLevel(expr).map((part) => {
    const m = /^([a-z_][a-z0-9_]*)\.(not\.)?([a-z]+)\.(.*)$/.exec(part);
    if (!m) throw new Error(`Unsupported or() filter in demo: ${part}`);
    let value: unknown = m[4];
    if (m[3] === 'is') value = m[4] === 'null' ? null : m[4] === 'true';
    return { kind: 'op', col: m[1], op: m[3], value, negate: Boolean(m[2]) } as Filter;
  });
}

function renderFilter(f: Filter, alias: string, b: SqlBuilder): string {
  if (f.kind === 'or') return `(${f.filters.map((x) => renderFilter(x, alias, b)).join(' or ')})`;
  const col = `${alias}.${ident(f.col)}`;
  let sql: string;
  if (f.op === 'is') {
    sql = `${col} is ${f.value === null ? 'null' : f.value ? 'true' : 'false'}`;
  } else if (f.op === 'in') {
    sql = `${col}::text = any(${b.param((f.value as unknown[]).map(String))}::text[])`;
  } else if (OPS[f.op]) {
    sql = `${col} ${OPS[f.op]} ${b.param(f.value)}`;
  } else {
    throw new Error(`Unsupported filter in demo: ${f.op}`);
  }
  return f.negate ? `not (${sql})` : sql;
}

// ---------------------------------------------------------------------------
// Query builder (thenable, like supabase-js)
// ---------------------------------------------------------------------------
type Op = 'select' | 'insert' | 'update' | 'delete' | 'upsert';

class QueryBuilder implements PromiseLike<Result> {
  private op: Op = 'select';
  private columns: string | null = null;
  private returning = false;
  private values: Row | Row[] | null = null;
  private onConflict: string | null = null;
  private filters: Filter[] = [];
  private orders: { col: string; ascending: boolean; nullsFirst?: boolean }[] = [];
  private limitN: number | null = null;
  private offsetN: number | null = null;
  private mode: 'many' | 'single' | 'maybeSingle' = 'many';
  private countMode: 'exact' | null = null;
  private head = false;

  constructor(private backend: DemoBackend, private table: string) {}

  select(columns = '*', opts?: { count?: 'exact' | 'planned' | 'estimated'; head?: boolean }) {
    if (this.op === 'select') this.columns = columns;
    else {
      this.returning = true;
      this.columns = columns;
    }
    if (opts?.count) this.countMode = 'exact';
    if (opts?.head) this.head = true;
    return this;
  }
  insert(values: Row | Row[]) {
    this.op = 'insert';
    this.values = values;
    return this;
  }
  upsert(values: Row | Row[], opts?: { onConflict?: string }) {
    this.op = 'upsert';
    this.values = values;
    this.onConflict = opts?.onConflict ?? 'id';
    return this;
  }
  update(values: Row) {
    this.op = 'update';
    this.values = values;
    return this;
  }
  delete() {
    this.op = 'delete';
    return this;
  }

  private add(col: string, op: string, value: unknown, negate = false) {
    this.filters.push({ kind: 'op', col, op, value, negate });
    return this;
  }
  eq(col: string, v: unknown) { return this.add(col, 'eq', v); }
  neq(col: string, v: unknown) { return this.add(col, 'neq', v); }
  gt(col: string, v: unknown) { return this.add(col, 'gt', v); }
  gte(col: string, v: unknown) { return this.add(col, 'gte', v); }
  lt(col: string, v: unknown) { return this.add(col, 'lt', v); }
  lte(col: string, v: unknown) { return this.add(col, 'lte', v); }
  like(col: string, v: string) { return this.add(col, 'like', v); }
  ilike(col: string, v: string) { return this.add(col, 'ilike', v); }
  is(col: string, v: null | boolean) { return this.add(col, 'is', v); }
  in(col: string, v: unknown[]) { return this.add(col, 'in', v); }
  not(col: string, op: string, v: unknown) {
    return this.add(col, op, op === 'is' && v === 'null' ? null : v, true);
  }
  match(obj: Row) {
    for (const [k, v] of Object.entries(obj)) this.eq(k, v);
    return this;
  }
  or(expr: string) {
    this.filters.push({ kind: 'or', filters: parseOr(expr) });
    return this;
  }
  order(col: string, opts?: { ascending?: boolean; nullsFirst?: boolean }) {
    this.orders.push({ col, ascending: opts?.ascending ?? true, nullsFirst: opts?.nullsFirst });
    return this;
  }
  limit(n: number) {
    this.limitN = n;
    return this;
  }
  range(from: number, to: number) {
    this.offsetN = from;
    this.limitN = to - from + 1;
    return this;
  }
  single() {
    this.mode = 'single';
    return this;
  }
  maybeSingle() {
    this.mode = 'maybeSingle';
    return this;
  }

  then<A = Result, B = never>(onfulfilled?: ((value: Result) => A | PromiseLike<A>) | null, onrejected?: ((reason: unknown) => B | PromiseLike<B>) | null): Promise<A | B> {
    return this.execute().then(onfulfilled, onrejected);
  }

  private where(b: SqlBuilder, alias: string): string {
    return this.filters.length ? ` where ${this.filters.map((f) => renderFilter(f, alias, b)).join(' and ')}` : '';
  }

  private tail(): string {
    let sql = '';
    if (this.orders.length) {
      sql += ` order by ${this.orders
        .map((o) => `t0.${ident(o.col)} ${o.ascending ? 'asc' : 'desc'}${o.nullsFirst === undefined ? '' : o.nullsFirst ? ' nulls first' : ' nulls last'}`)
        .join(', ')}`;
    }
    if (this.limitN !== null) sql += ` limit ${Math.max(0, Math.floor(this.limitN))}`;
    if (this.offsetN !== null) sql += ` offset ${Math.max(0, Math.floor(this.offsetN))}`;
    return sql;
  }

  private async execute(): Promise<Result> {
    try {
      const db = await this.backend.db();
      // Read outside the transaction: PGlite runs one thing at a time.
      const fks = await this.backend.foreignKeys();
      const session = this.backend.session;
      const role: Role = session ? 'authenticated' : 'anon';
      return await withRole(db, session?.user.id ?? null, role, (tx) => this.run(tx, fks));
    } catch (e) {
      return { data: null, error: toError(e), count: null, status: 400, statusText: 'Bad Request' };
    }
  }

  private async run(tx: Transaction, fks: ForeignKey[]): Promise<Result> {
    const b = new SqlBuilder(fks);
    const target = `public.${ident(this.table)}`;
    let rows: Row[] | null = null;
    let count: number | null = null;

    if (this.op === 'select') {
      const where = this.where(b, 't0');
      if (this.countMode) {
        const r = await tx.query<{ n: number }>(`select count(*)::int as n from ${target} t0${where}`, b.params);
        count = r.rows[0].n;
      }
      if (!this.head) {
        const cols = b.columns(this.table, 't0', parseSelect(this.columns ?? '*'));
        const sql = `select coalesce(json_agg(x), '[]'::json) as rows from (select ${cols} from ${target} t0${where}${this.tail()}) x`;
        rows = parseJson<Row[]>((await tx.query<{ rows: unknown }>(sql, b.params)).rows[0].rows);
      }
    } else {
      let sql: string;
      if (this.op === 'insert' || this.op === 'upsert') {
        const list = Array.isArray(this.values) ? this.values : [this.values ?? {}];
        const cols = [...new Set(list.flatMap((r) => Object.keys(r)))];
        const data = b.param(JSON.stringify(list));
        sql = `insert into ${target} as t0 (${cols.map(ident).join(', ')}) select ${cols.map((c) => `r.${ident(c)}`).join(', ')} from json_populate_recordset(null::${target}, ${data}::json) r`;
        if (this.op === 'upsert') {
          const keys = this.onConflict!.split(',').map((c) => c.trim());
          const sets = cols.filter((c) => !keys.includes(c)).map((c) => `${ident(c)} = excluded.${ident(c)}`);
          sql += ` on conflict (${keys.map(ident).join(', ')}) ${sets.length ? `do update set ${sets.join(', ')}` : 'do nothing'}`;
        }
      } else if (this.op === 'update') {
        const cols = Object.keys(this.values ?? {});
        const data = b.param(JSON.stringify(this.values));
        sql = `update ${target} as t0 set ${cols.map((c) => `${ident(c)} = r.${ident(c)}`).join(', ')} from json_populate_record(null::${target}, ${data}::json) r${this.where(b, 't0')}`;
      } else {
        sql = `delete from ${target} as t0${this.where(b, 't0')}`;
      }
      if (this.returning) {
        const cols = b.columns(this.table, 't0', parseSelect(this.columns ?? '*'));
        sql = `with w as (${sql} returning t0.*) select coalesce(json_agg(x), '[]'::json) as rows from (select ${cols} from w t0) x`;
        rows = parseJson<Row[]>((await tx.query<{ rows: unknown }>(sql, b.params)).rows[0].rows);
      } else {
        const r = await tx.query(sql, b.params);
        if (this.countMode) count = r.affectedRows ?? null;
      }
    }

    let data: unknown = rows;
    if (this.mode !== 'many' && rows) {
      if (rows.length > 1 || (this.mode === 'single' && rows.length === 0)) {
        return {
          data: null,
          error: { code: 'PGRST116', message: 'JSON object requested, multiple (or no) rows returned' },
          count,
          status: 406,
          statusText: 'Not Acceptable',
        };
      }
      data = rows[0] ?? null;
    }
    return { data, error: null, count, status: this.op === 'insert' ? 201 : 200, statusText: 'OK' };
  }
}

// ---------------------------------------------------------------------------
// Realtime channels, fed by NOTIFY from demo triggers
// ---------------------------------------------------------------------------
type ChangeHandler = { filter: { event?: string; table?: string }; cb: (payload: unknown) => void };

class DemoChannel {
  handlers: ChangeHandler[] = [];
  constructor(private hub: Set<DemoChannel>, readonly topic: string) {}
  on(_type: string, filter: { event?: string; schema?: string; table?: string }, cb: (payload: unknown) => void) {
    this.handlers.push({ filter, cb });
    return this;
  }
  subscribe(cb?: (status: string) => void) {
    this.hub.add(this);
    cb?.('SUBSCRIBED');
    return this;
  }
  async unsubscribe() {
    this.hub.delete(this);
    return 'ok' as const;
  }
}

// ---------------------------------------------------------------------------
// The client
// ---------------------------------------------------------------------------
export class DemoBackend {
  session: DemoSession | null = null;
  private fkCache: Promise<ForeignKey[]> | null = null;
  private authListeners = new Set<(event: string, session: DemoSession | null) => void>();
  private channels = new Set<DemoChannel>();
  private listening: Promise<void> | null = null;

  constructor(private getDb: () => Promise<PGlite>, private storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null = null) {
    const saved = storage?.getItem(SESSION_KEY);
    if (saved) {
      try {
        this.session = JSON.parse(saved) as DemoSession;
      } catch {
        storage?.removeItem(SESSION_KEY);
      }
    }
  }

  async db(): Promise<PGlite> {
    const db = await this.getDb();
    this.listening ??= db.listen('demo_changes', (p) => this.dispatch(JSON.parse(p) as ChangeEvent)).then(() => undefined);
    await this.listening;
    return db;
  }

  foreignKeys(): Promise<ForeignKey[]> {
    this.fkCache ??= this.getDb().then(async (db) => {
      const { rows } = await db.query<ForeignKey>(`
        select src.relname as tbl, a.attname as col, dst.relname as ref, b.attname as refcol
          from pg_constraint c
          join pg_class src on src.oid = c.conrelid
          join pg_class dst on dst.oid = c.confrelid
          join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[1]
          join pg_attribute b on b.attrelid = c.confrelid and b.attnum = c.confkey[1]
         where c.contype = 'f' and c.connamespace = 'public'::regnamespace
           and array_length(c.conkey, 1) = 1
         order by src.relname, c.conname`);
      return rows;
    });
    return this.fkCache;
  }

  dispatch(change: ChangeEvent) {
    for (const ch of this.channels) {
      for (const h of ch.handlers) {
        if (h.filter.table && h.filter.table !== change.table) continue;
        if (h.filter.event && h.filter.event !== '*' && h.filter.event !== change.event) continue;
        h.cb({
          schema: 'public',
          table: change.table,
          eventType: change.event,
          new: change.new ?? {},
          old: change.old ?? {},
          commit_timestamp: new Date().toISOString(),
        });
      }
    }
  }

  private setSession(session: DemoSession | null, event: string) {
    this.session = session;
    if (session) this.storage?.setItem(SESSION_KEY, JSON.stringify(session));
    else this.storage?.removeItem(SESSION_KEY);
    for (const l of this.authListeners) l(event, session);
  }

  private makeSession(u: { id: string; email: string; raw_app_meta_data: Row; raw_user_meta_data: Row }): DemoSession {
    return {
      access_token: `demo-${u.id}`,
      refresh_token: 'demo',
      token_type: 'bearer',
      expires_in: 3600 * 24 * 365,
      user: {
        id: u.id,
        email: u.email,
        app_metadata: u.raw_app_meta_data,
        user_metadata: u.raw_user_meta_data,
        aud: 'authenticated',
        created_at: new Date().toISOString(),
      },
    };
  }

  readonly auth = {
    getSession: async () => {
      // Drop a saved session whose user no longer exists (e.g. after a reset).
      if (this.session) {
        const db = await this.db();
        const { rows } = await db.query('select 1 from auth.users where id = $1', [this.session.user.id]);
        if (!rows.length) this.setSession(null, 'SIGNED_OUT');
      }
      return { data: { session: this.session }, error: null };
    },
    getUser: async () => ({ data: { user: this.session?.user ?? null }, error: null }),
    onAuthStateChange: (cb: (event: string, session: DemoSession | null) => void) => {
      this.authListeners.add(cb);
      return { data: { subscription: { unsubscribe: () => this.authListeners.delete(cb) } } };
    },
    signInWithPassword: async ({ email, password }: { email: string; password: string }) => {
      const db = await this.db();
      const { rows } = await db.query<{ id: string; email: string; raw_app_meta_data: Row; raw_user_meta_data: Row }>(
        'select id, email, raw_app_meta_data, raw_user_meta_data from auth.users where lower(email) = lower($1)',
        [email.trim()],
      );
      if (!rows[0] || !password) {
        return { data: { user: null, session: null }, error: { message: 'Invalid login credentials', status: 400 } };
      }
      const session = this.makeSession(rows[0]);
      this.setSession(session, 'SIGNED_IN');
      return { data: { user: session.user, session }, error: null };
    },
    signOut: async () => {
      this.setSession(null, 'SIGNED_OUT');
      return { error: null };
    },
    resetPasswordForEmail: async () => ({
      data: null,
      error: { message: 'The demo does not send emails. Any password works for the demo accounts.' },
    }),
    updateUser: async () => ({ data: { user: this.session?.user ?? null }, error: null }),
  };

  readonly functions = {
    invoke: async (name: string, opts?: { body?: Row }) => {
      if (name !== 'admin-users') return { data: null, error: { message: `Function ${name} is not part of the demo` } };
      const body = (opts?.body ?? {}) as { email?: string; full_name?: string; role?: string; phone?: string | null };
      const db = await this.db();
      try {
        const isOwner = await withRole(db, this.session?.user.id ?? null, 'authenticated', async (tx) =>
          (await tx.query<{ ok: boolean }>('select public.is_owner() as ok')).rows[0].ok,
        );
        if (!isOwner) return { data: { error: 'Only the owner can invite people' }, error: null };
        const email = (body.email ?? '').trim().toLowerCase();
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return { data: { error: 'Enter a valid email' }, error: null };
        const role = body.role === 'owner' ? 'owner' : 'staff';
        const id = await db.transaction(async (tx) => {
          const exists = await tx.query('select 1 from auth.users where lower(email) = $1', [email]);
          if (exists.rows.length) throw new Error('Someone with this email already has an account');
          const { rows } = await tx.query<{ id: string }>(
            `insert into auth.users (email, raw_user_meta_data, raw_app_meta_data)
             values ($1, jsonb_build_object('full_name', $2::text), jsonb_build_object('role', $3::text)) returning id`,
            [email, body.full_name ?? '', role],
          );
          if (body.phone) await tx.query('update public.profiles set phone = $1 where id = $2', [body.phone, rows[0].id]);
          return rows[0].id;
        });
        return { data: { ok: true, id }, error: null };
      } catch (e) {
        return { data: { error: toError(e).message }, error: null };
      }
    },
  };

  from(table: string) {
    return new QueryBuilder(this, table);
  }

  async rpc(fn: string, args: Row = {}): Promise<Result> {
    try {
      const db = await this.db();
      const keys = Object.keys(args);
      const call = `public.${ident(fn)}(${keys.map((k, i) => `${ident(k)} => $${i + 1}`).join(', ')})`;
      const params = keys.map((k) => {
        const v = args[k];
        return v !== null && typeof v === 'object' ? JSON.stringify(v) : v;
      });
      const res = await withRole(db, this.session?.user.id ?? null, this.session ? 'authenticated' : 'anon', (tx) =>
        tx.query<Row>(`select * from ${call} as result`, params),
      );
      const single = res.rows.length === 1 && res.fields.length === 1;
      const data = single ? (res.rows[0][res.fields[0].name] ?? null) : res.rows;
      return { data: data === '' ? null : data, error: null, count: null, status: 200, statusText: 'OK' };
    } catch (e) {
      return { data: null, error: toError(e), count: null, status: 400, statusText: 'Bad Request' };
    }
  }

  channel(topic: string) {
    return new DemoChannel(this.channels, topic);
  }

  async removeChannel(ch: DemoChannel) {
    return ch.unsubscribe();
  }
}
