#!/usr/bin/env python
"""Pipeline penarikan data X (Twitter) via twitterapi.io.

Subcommand:
  balance        cek sisa kredit
  search         advanced search per jendela waktu (query utama / tambahan)
  select-top     pilih tweet utama dari hasil search (hanya match langsung)
  conversations  ambil replies / quotes / retweeters tweet utama
  fill-gaps      lengkapi reply/quote yang kurang, termasuk percakapan lebih dalam
  build          gabungkan JSON mentah menjadi CSV di processed/
  find           cari tweet di data mentah (tanpa API), mis. kandidat exclude
  status         ringkasan progress & ledger

Semua path relatif terhadap folder file ini. API key dibaca dari .env
(TWITTERAPI_KEY) dan tidak pernah ditulis ke file/log/output.
"""
from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
# SCRAPER_STATE: folder state terpisah per proses paralel (raw/ tetap dipakai bersama)
STATE = ROOT / os.environ.get("SCRAPER_STATE", "state")
PROCESSED = ROOT / "processed"
PROGRESS_FILE = STATE / "progress.json"
LEDGER_FILE = STATE / "ledger.json"
TOP_IDS_FILE = STATE / "top_tweets.txt"

TWEET_KINDS = ("search", "search_tambahan", "replies", "quotes")
ENDPOINTS = {
    "search": "/twitter/tweet/advanced_search",
    "search_tambahan": "/twitter/tweet/advanced_search",
    "replies": "/twitter/tweet/replies/v2",
    "quotes": "/twitter/tweet/quotes",
    "retweeters": "/twitter/tweet/retweeters",
    "balance": "/oapi/my/info",
}
FOUND_VIA_RANK = ["search", "search_tambahan", "replies", "quotes",
                  "nested_quoted_tweet", "nested_retweeted_tweet"]

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


# ----------------------------------------------------------------------------
# Util
# ----------------------------------------------------------------------------
class StopPipeline(Exception):
    """Berhenti rapi (budget habis, HTTP 402, dsb.)."""


def load_config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def tz(cfg) -> ZoneInfo:
    return ZoneInfo(cfg.get("timezone", "Asia/Jakarta"))


def parse_local(s: str, cfg) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=tz(cfg))


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_x_time(s) -> datetime | None:
    if not s:
        return None
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            d = datetime.strptime(s, fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            continue
    return None


def read_json(path: Path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def fmt_int(n) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


# ----------------------------------------------------------------------------
# State: progress (checkpoint) dan ledger
# ----------------------------------------------------------------------------
class State:
    def __init__(self, cfg):
        self.cfg = cfg
        self.progress = read_json(PROGRESS_FILE, {"jobs": {}})
        self.ledger = read_json(LEDGER_FILE, {"total_estimated_credits": 0,
                                              "requests": 0, "entries": []})

    def job(self, key):
        return self.progress["jobs"].get(key)

    def set_job(self, key, job):
        job["updated_at"] = now_utc_iso()
        self.progress["jobs"][key] = job
        write_json_atomic(PROGRESS_FILE, self.progress)

    @property
    def spent(self) -> float:
        return self.ledger["total_estimated_credits"]

    def check_budget(self, reserve: float):
        maxc = self.cfg["budget"]["max_credits"]
        if self.spent + reserve > maxc:
            raise StopPipeline(
                f"Budget tercapai: ledger {fmt_int(self.spent)} + cadangan "
                f"{fmt_int(reserve)} > budget.max_credits {fmt_int(maxc)}.")

    def charge(self, kind, job_id, page, n_items, credits):
        self.ledger["total_estimated_credits"] += credits
        self.ledger["requests"] += 1
        self.ledger["entries"].append({
            "t": now_utc_iso(), "kind": kind, "job": job_id, "page": page,
            "items": n_items, "credits": credits})
        write_json_atomic(LEDGER_FILE, self.ledger)


# ----------------------------------------------------------------------------
# HTTP client
# ----------------------------------------------------------------------------
class Client:
    def __init__(self, cfg):
        load_dotenv(ROOT / ".env")
        # TWITTERAPI_KEYS = beberapa key dipisah koma (dipakai bergiliran: pindah ke
        # key berikutnya hanya saat key aktif habis kredit / ditolak).
        keys = [k.strip() for k in os.getenv("TWITTERAPI_KEYS", "").split(",") if k.strip()]
        single = os.getenv("TWITTERAPI_KEY", "").strip()
        if single and single not in keys:
            keys.insert(0, single)
        if not keys:
            raise StopPipeline("TWITTERAPI_KEY / TWITTERAPI_KEYS belum diisi di .env")
        self.keys = keys
        self.ki = 0
        self.cfg = cfg
        self.base = cfg["api"]["base_url"].rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": keys[0]})
        self.min_interval = float(cfg["rate_limit"]["min_interval_seconds"])
        self._last = 0.0

    def use_key(self, i: int):
        self.ki = i
        self.session.headers.update({"X-API-Key": self.keys[i]})

    def _next_key(self, reason: str):
        if self.ki + 1 >= len(self.keys):
            raise StopPipeline(f"{reason} pada key #{self.ki + 1} (key terakhir). "
                               "Progress tersimpan; jalankan ulang setelah top-up.")
        print(f"  ! {reason} pada key #{self.ki + 1}, pindah ke key #{self.ki + 2}")
        self.use_key(self.ki + 1)

    def _wait(self):
        dt = time.monotonic() - self._last
        if dt < self.min_interval:
            time.sleep(self.min_interval - dt)
        self._last = time.monotonic()

    def get(self, path: str, params: dict) -> dict:
        api = self.cfg["api"]
        attempt = -1
        while attempt < int(api["max_retries"]):
            attempt += 1
            self._wait()
            try:
                r = self.session.get(self.base + path, params=params,
                                     timeout=api["timeout_seconds"])
            except requests.RequestException as e:
                # Jangan cetak objek request (berisi header); cukup jenis error.
                wait = api["backoff_base_seconds"] * (2 ** attempt)
                print(f"  ! error jaringan ({type(e).__name__}), retry {wait}s")
                time.sleep(wait)
                continue
            if r.status_code in (401, 402):
                self._next_key("HTTP 402 (kredit habis)" if r.status_code == 402
                               else "HTTP 401 (key ditolak)")
                attempt -= 1  # ganti key bukan percobaan gagal
                continue
            if r.status_code == 429 or r.status_code >= 500:
                ra = r.headers.get("Retry-After")
                wait = float(ra) if ra and ra.isdigit() else \
                    api["backoff_base_seconds"] * (2 ** attempt)
                print(f"  ! HTTP {r.status_code}, retry {attempt + 1} dalam {wait:.0f}s")
                time.sleep(wait)
                continue
            if r.status_code != 200:
                raise StopPipeline(f"HTTP {r.status_code}: {r.text[:300]}")
            data = r.json()
            if isinstance(data, dict) and data.get("status") == "error":
                msg = str(data.get("msg") or data.get("message"))[:300]
                # error transien dari sisi layanan -> retry
                wait = api["backoff_base_seconds"] * (2 ** attempt)
                print(f"  ! API status=error ({msg}), retry dalam {wait}s")
                time.sleep(wait)
                continue
            return data
        raise StopPipeline(f"Gagal setelah {api['max_retries']} retry: {path}")


# ----------------------------------------------------------------------------
# Paginated job runner (checkpoint + ledger + raw page)
# ----------------------------------------------------------------------------
def run_job(client: Client, state: State, kind: str, job_id: str, params: dict,
            max_pages: int, label: str = "") -> dict:
    key = f"{kind}/{job_id}"
    job = state.job(key) or {"status": "pending", "cursor": "", "pages": 0, "items": 0}
    if job["status"] == "done":
        return job
    if job["status"] == "capped" and job["pages"] >= max_pages:
        return job
    items_key = "users" if kind == "retweeters" else "tweets"
    cost = state.cfg["cost"]
    per_item = cost["per_user"] if kind == "retweeters" else cost["per_tweet"]
    reserve = max(cost["min_per_request"], 20 * per_item)
    out_dir = RAW / kind / job_id

    while True:
        if job["pages"] >= max_pages:
            job["status"] = "capped"
            state.set_job(key, job)
            print(f"  [{key}] batas {max_pages} halaman tercapai (capped)")
            break
        state.check_budget(reserve)
        p = dict(params)
        p["cursor"] = job["cursor"]
        data = client.get(ENDPOINTS[kind], p)
        items = data.get(items_key) or []
        page = job["pages"] + 1
        write_json_atomic(out_dir / f"page_{page:04d}.json", {
            "meta": {"kind": kind, "job_id": job_id, "label": label,
                     "endpoint": ENDPOINTS[kind], "params": p, "page": page,
                     "fetched_at_utc": now_utc_iso(), "n_items": len(items)},
            "response": data})
        credits = max(cost["min_per_request"], len(items) * per_item)
        state.charge(kind, job_id, page, len(items), credits)
        job["pages"] = page
        job["items"] += len(items)
        nxt = data.get("next_cursor") or ""
        if (not data.get("has_next_page")) or not nxt or not items or nxt == job["cursor"]:
            job["status"] = "done"
            job["cursor"] = ""
        else:
            job["status"] = "in_progress"
            job["cursor"] = nxt
        state.set_job(key, job)
        print(f"  [{key}] hal {page}: {len(items)} item | ledger {fmt_int(state.spent)}")
        if job["status"] == "done":
            break
    return job


# ----------------------------------------------------------------------------
# Indeks data mentah
# ----------------------------------------------------------------------------
def iter_pages(kinds=None):
    for path in sorted(glob.glob(str(RAW / "*" / "*" / "page_*.json"))):
        p = Path(path)
        kind = p.parent.parent.name
        if kinds and kind not in kinds:
            continue
        with open(p, encoding="utf-8") as f:
            yield kind, p.parent.name, json.load(f)


def norm_tweet(t: dict) -> dict:
    qt = t.get("quoted_tweet") or None
    rt = t.get("retweeted_tweet") or None
    ents = t.get("entities") or {}
    return {
        "id": str(t.get("id")),
        "author": t.get("author") or {},
        "text": t.get("text") or "",
        "created_at": parse_x_time(t.get("createdAt")),
        "lang": t.get("lang") or "",
        "like_count": t.get("likeCount"),
        "reply_count": t.get("replyCount"),
        "retweet_count": t.get("retweetCount"),
        "quote_count": t.get("quoteCount"),
        "view_count": t.get("viewCount"),
        "in_reply_to_tweet_id": str(t.get("inReplyToId") or "") or "",
        "in_reply_to_user_id": str(t.get("inReplyToUserId") or "") or "",
        "conversation_id": str(t.get("conversationId") or "") or "",
        "quoted_tweet_id": str(qt.get("id")) if isinstance(qt, dict) and qt.get("id") else "",
        "retweeted_tweet_id": str(rt.get("id")) if isinstance(rt, dict) and rt.get("id") else "",
        "mentions": [(str(m.get("id_str") or ""), m.get("screen_name") or "")
                     for m in (ents.get("user_mentions") or [])],
    }


class Index:
    """Semua tweet & retweeter dari raw/, snapshot terbaru per tweet_id."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.tweets: dict[str, dict] = {}
        self._rank: dict[str, tuple] = {}
        self.via: dict[str, set] = defaultdict(set)
        self.search_direct: set[str] = set()     # match langsung (bukan nested, bukan RT)
        self.in_search: set[str] = set()         # muncul sebagai item top-level search
        self.retweet_items: set[str] = set()      # item yang merupakan retweet
        self.retweeters: dict[str, dict] = defaultdict(dict)  # tweet_id -> {uid: (user, fetched)}
        self.users: dict[str, tuple] = {}         # uid -> (user dict, fetched)
        self.quote_jobs: dict[str, set] = defaultdict(set)    # target -> quote ids
        self._load()

    def _add(self, raw: dict, via: str, fetched: str, top_level: bool):
        if not isinstance(raw, dict) or not raw.get("id"):
            return None
        t = norm_tweet(raw)
        t["scraped_at"] = fetched
        tid = t["id"]
        rank = (1 if top_level else 0, fetched)
        if tid not in self.tweets or rank >= self._rank[tid]:
            self.tweets[tid] = t
            self._rank[tid] = rank
        self.via[tid].add(via)
        a = t["author"]
        if a.get("id"):
            self._add_user(a, fetched)
        return t

    def _add_user(self, u: dict, fetched: str):
        uid = str(u.get("id"))
        if uid not in self.users or fetched >= self.users[uid][1]:
            self.users[uid] = (u, fetched)

    def _load(self):
        s_start = int(parse_local(self.cfg["search"]["start"], self.cfg).timestamp())
        s_end = int(parse_local(self.cfg["search"]["end"], self.cfg).timestamp())
        active = {q["name"] for q in self.cfg.get("query_tambahan") or []}
        # query bising: hanya tweet yang sudah dibaca manual & dinilai sesuai topik yang diambil
        manual = {q["name"] for q in self.cfg.get("query_tambahan") or [] if q.get("manual_filter")}
        manual_ids = {str(x) for x in self.cfg.get("manual_include_ids") or []}
        for kind, job_id, page in iter_pages():
            fetched = page["meta"]["fetched_at_utc"]
            label = page["meta"].get("label")
            # fromusers_*: penelusuran tweet akun yang sudah terlibat (selalu manual_filter)
            is_from = kind == "search_tambahan" and str(label).startswith(("fromusers", "timeline"))
            # quoteof_*: search quoted_tweet_id:<id> untuk menambal quote yang tak dikembalikan
            # endpoint quotes; quote dari tweet sesuai topik = bagian percakapan, jadi diambil penuh.
            is_quoteof = kind == "search_tambahan" and str(label).startswith(("quoteof", "convo_"))
            if kind == "search_tambahan" and label not in active and not is_from and not is_quoteof:
                continue  # query tambahan yang sudah dibuang dari config
            only = manual_ids if (kind == "search_tambahan" and (label in manual or is_from)) else None
            if kind in ("search", "search_tambahan"):
                # abaikan jendela search di luar rentang config (mis. perpanjangan yang dibatalkan)
                m = re.search(r"since_time:(\d+)", page["meta"].get("params", {}).get("query", ""))
                if m and not (s_start <= int(m.group(1)) < s_end):
                    continue
            resp = page.get("response") or {}
            if kind == "retweeters":
                for u in resp.get("users") or []:
                    if u.get("id"):
                        self.retweeters[job_id][str(u["id"])] = (u, fetched)
                        self._add_user(u, fetched)
                continue
            if kind not in TWEET_KINDS:
                continue
            for raw in resp.get("tweets") or []:
                if only is not None and str(raw.get("id")) not in only:
                    continue
                is_rt = bool(raw.get("retweeted_tweet"))
                t = self._add(raw, kind, fetched, True)
                if t is None:
                    continue
                if is_rt:
                    self.retweet_items.add(t["id"])
                if kind in ("search", "search_tambahan"):
                    self.in_search.add(t["id"])
                    if not is_rt:
                        self.search_direct.add(t["id"])
                if kind == "quotes":
                    self.quote_jobs[job_id].add(t["id"])
                if raw.get("quoted_tweet"):
                    self._add(raw["quoted_tweet"], "nested_quoted_tweet", fetched, False)
                if is_rt:
                    self._add(raw["retweeted_tweet"], "nested_retweeted_tweet", fetched, False)

    def found_via(self, tid) -> str:
        for v in FOUND_VIA_RANK:
            if v in self.via[tid]:
                return v
        return ""

    def excluded_ids(self) -> set[str]:
        seed = {str(x) for x in (self.cfg.get("exclude_tweet_ids") or [])}
        ex = set(seed)
        changed = True
        while changed:
            changed = False
            for tid, t in self.tweets.items():
                if tid in ex:
                    continue
                if (t["conversation_id"] in ex or t["quoted_tweet_id"] in ex
                        or t["in_reply_to_tweet_id"] in ex or t["retweeted_tweet_id"] in ex):
                    ex.add(tid)
                    changed = True
        return ex

    def children_counts(self):
        replies, quotes = Counter(), Counter()
        for tid, t in self.tweets.items():
            if tid in self.retweet_items:
                continue
            if t["in_reply_to_tweet_id"]:
                replies[t["in_reply_to_tweet_id"]] += 1
            if t["quoted_tweet_id"]:
                quotes[t["quoted_tweet_id"]] += 1
        return replies, quotes


def min_created(cfg) -> datetime:
    return parse_local(cfg["select_top"]["min_created_at"], cfg)


def to_int(x) -> int:
    try:
        return int(x or 0)
    except (TypeError, ValueError):
        return 0


# ----------------------------------------------------------------------------
# Subcommands
# ----------------------------------------------------------------------------
def cmd_balance(cfg, args):
    client = Client(cfg)
    grand = 0
    for i in range(len(client.keys)):
        client.use_key(i)
        try:
            data = client.get(ENDPOINTS["balance"], {})
        except StopPipeline as e:
            print(f"key #{i + 1}: gagal ({e})")
            continue
        recharge = to_int(data.get("recharge_credits"))
        bonus = to_int(data.get("total_bonus_credits"))
        grand += recharge + bonus
        print(f"key #{i + 1}: recharge {fmt_int(recharge)} + bonus {fmt_int(bonus)} "
              f"= {fmt_int(recharge + bonus)}")
    print(f"total saldo semua key: {fmt_int(grand)}  (~${grand / 100000:.2f})")
    st = State(cfg)
    print(f"ledger perkiraan terpakai (lokal): {fmt_int(st.spent)} dari budget "
          f"{fmt_int(cfg['budget']['max_credits'])} ({st.ledger['requests']} request)")


def search_sets(cfg, args):
    """Daftar (kind, label, query) yang akan dijalankan."""
    sets = []
    if args.query:
        sets.append(("search_tambahan", args.label or "custom", args.query))
        return sets
    if args.set in ("utama", "all"):
        sets.append(("search", "utama", cfg["query"]))
    if args.set in ("tambahan", "all"):
        for q in cfg.get("query_tambahan") or []:
            sets.append(("search_tambahan", q["name"], q["query"]))
    return sets


def windows(cfg, args):
    start = parse_local(args.start or cfg["search"]["start"], cfg)
    end = parse_local(args.end or cfg["search"]["end"], cfg)
    step = timedelta(hours=args.window_hours or cfg["search"]["window_hours"])
    w = []
    cur = start
    while cur < end:
        nxt = min(cur + step, end)
        w.append((cur, nxt))
        cur = nxt
    return w


def cmd_search(cfg, args):
    sets = search_sets(cfg, args)
    wins = windows(cfg, args)
    max_pages = args.max_pages or cfg["search"]["max_pages_per_window"]
    lang = cfg.get("lang") or ""
    qtype = cfg.get("query_type", "Latest")
    state = State(cfg)
    cost = cfg["cost"]

    jobs = []
    for kind, label, q in sets:
        for a, b in wins:
            full = f"({q})" if " OR " in q else q
            if lang and "lang:" not in q:
                full += f" lang:{lang}"
            full += f" since_time:{int(a.timestamp())} until_time:{int(b.timestamp())}"
            job_id = f"{label}_{a.strftime('%Y%m%dT%H%M')}"
            jobs.append((kind, label, job_id, {"query": full, "queryType": qtype}))

    pending = [j for j in jobs if (state.job(f"{j[0]}/{j[2]}") or {}).get("status") != "done"]
    print(f"Set query: {', '.join(l for _, l, _ in sets)}")
    print(f"Jendela: {len(wins)} x {args.window_hours or cfg['search']['window_hours']} jam "
          f"({wins[0][0]:%Y-%m-%d %H:%M} s.d. {wins[-1][1]:%Y-%m-%d %H:%M} WIB)")
    print(f"Pekerjaan: {len(jobs)} total, {len(pending)} belum selesai, max {max_pages} hal/jendela")
    if args.dry_run:
        minc = len(pending) * cost["min_per_request"]
        print("\n[DRY-RUN] tidak ada request ke API.")
        print(f"  Contoh query: {jobs[0][3]['query']}")
        print(f"  Biaya minimum (1 halaman kosong per jendela): {fmt_int(minc)} kredit")
        print(f"  Biaya per 1.000 tweet yang ditemukan: {fmt_int(1000 * cost['per_tweet'])} kredit")
        print(f"  Batas atas teoretis: {fmt_int(len(pending) * max_pages * 20 * cost['per_tweet'])} kredit")
        print(f"  Ledger saat ini: {fmt_int(state.spent)} / budget {fmt_int(cfg['budget']['max_credits'])}")
        return
    client = Client(cfg)
    for kind, label, job_id, params in pending:
        run_job(client, state, kind, job_id, params, max_pages, label=label)
    print(f"Selesai. Ledger: {fmt_int(state.spent)} kredit.")


def cmd_select_top(cfg, args):
    idx = Index(cfg)
    ex = idx.excluded_ids()
    mc = min_created(cfg)
    st = cfg["select_top"]
    rows, reasons = [], Counter()
    for tid in idx.search_direct:
        t = idx.tweets[tid]
        if tid in ex:
            reasons["dikecualikan (exclude list)"] += 1
            continue
        if not t["created_at"] or t["created_at"] < mc:
            reasons["dibuat sebelum min_created_at"] += 1
            continue
        inter = to_int(t["reply_count"]) + to_int(t["quote_count"]) + to_int(t["retweet_count"])
        if inter < st["min_interactions"]:
            reasons["interaksi < min_interactions"] += 1
            continue
        rows.append((inter, tid, t))
    rows.sort(key=lambda r: (-r[0], r[1]))
    if st.get("top_n"):
        rows = rows[: st["top_n"]]
    STATE.mkdir(exist_ok=True)
    TOP_IDS_FILE.write_text("\n".join(r[1] for r in rows) + ("\n" if rows else ""), encoding="utf-8")
    PROCESSED.mkdir(exist_ok=True)
    with open(PROCESSED / "top_tweets.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tweet_id", "created_at_utc", "interactions", "reply_count",
                    "quote_count", "retweet_count", "found_via"])
        for inter, tid, t in rows:
            w.writerow([tid, t["created_at"].strftime("%Y-%m-%d %H:%M:%S"), inter,
                        t["reply_count"], t["quote_count"], t["retweet_count"], idx.found_via(tid)])
    print(f"Match langsung dari search: {len(idx.search_direct)}")
    for k, v in reasons.items():
        print(f"  dibuang: {k}: {v}")
    print(f"Tweet utama terpilih: {len(rows)} -> {TOP_IDS_FILE.relative_to(ROOT)}")


def read_ids(path) -> list[str]:
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        raise StopPipeline(f"File ID tidak ada: {p}. Jalankan select-top dulu.")
    return [l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def conv_params(cfg, kind, tid):
    if kind == "replies":
        return {"tweetId": tid, "queryType": cfg["conversations"]["replies_query_type"]}
    return {"tweetId": tid}


def quote_time_params(cfg, tid):
    """Quotes dengan filter waktu rentang search: endpoint tanpa filter terbukti hanya
    mengembalikan sebagian kecil quote (mis. 19 dari 129)."""
    a = int(parse_local(cfg["search"]["start"], cfg).timestamp())
    b = int(parse_local(cfg["search"]["end"], cfg).timestamp())
    return {"tweetId": tid, "sinceTime": a, "untilTime": b, "includeReplies": "true"}


def estimate(cfg, kind, count, max_pages):
    c = cfg["cost"]
    per = c["per_user"] if kind == "retweeters" else c["per_tweet"]
    n = min(count, max_pages * 20)
    pages = max(1, -(-n // 20))
    return max(pages * c["min_per_request"], n * per)


COUNT_FIELD = {"replies": "reply_count", "quotes": "quote_count", "retweeters": "retweet_count"}


def cmd_conversations(cfg, args):
    kinds = args.kinds.split(",") if args.kinds else cfg["conversations"]["kinds"]
    ids = read_ids(args.ids_file or TOP_IDS_FILE)
    max_pages = args.max_pages or cfg["conversations"]["max_pages_per_tweet"]
    idx = Index(cfg)
    ex = idx.excluded_ids()
    mc = min_created(cfg)
    state = State(cfg)
    plan, skipped = [], Counter()
    for tid in ids:
        t = idx.tweets.get(tid)
        if tid in ex:
            skipped["dikecualikan"] += 1
            continue
        if t and t["created_at"] and t["created_at"] < mc:
            skipped["sebelum min_created_at"] += 1
            continue
        for kind in kinds:
            cnt = to_int(t[COUNT_FIELD[kind]]) if t else 1
            if cnt == 0:
                skipped[f"{kind}: hitungan 0"] += 1
                continue
            job = state.job(f"{kind}/{tid}")
            if job and (job["status"] == "done" or
                        (job["status"] == "capped" and job["pages"] >= max_pages)):
                skipped[f"{kind}: sudah selesai"] += 1
                continue
            plan.append((kind, tid, cnt))
    est = sum(estimate(cfg, k, c, max_pages) for k, _, c in plan)
    by_kind = Counter(k for k, _, _ in plan)
    print(f"Tweet utama: {len(ids)} | pekerjaan: {len(plan)} ({dict(by_kind)})")
    for k, v in skipped.items():
        print(f"  dilewati: {k}: {v}")
    print(f"Perkiraan kredit (berdasarkan hitungan engagement, max {max_pages} hal): "
          f"{fmt_int(est)} | ledger saat ini {fmt_int(state.spent)} / budget "
          f"{fmt_int(cfg['budget']['max_credits'])}")
    if args.dry_run:
        for kind in kinds:
            e = sum(estimate(cfg, k, c, max_pages) for k, _, c in plan if k == kind)
            print(f"  [DRY-RUN] {kind}: {by_kind[kind]} pekerjaan, ~{fmt_int(e)} kredit")
        return
    client = Client(cfg)
    order = {k: i for i, k in enumerate(kinds)}
    for kind, tid, _ in sorted(plan, key=lambda p: order[p[0]]):
        run_job(client, state, kind, tid, conv_params(cfg, kind, tid), max_pages)
    print(f"Selesai. Ledger: {fmt_int(state.spent)} kredit.")


def gap_candidates(cfg, idx: Index, state: State, kinds, max_pages):
    ex = idx.excluded_ids()
    mc = min_created(cfg)
    thr = cfg["fill_gaps"]["gap_threshold"]
    top = set(read_ids(TOP_IDS_FILE)) if TOP_IDS_FILE.exists() else set()
    replies, quotes = idx.children_counts()
    rts = Counter({tid: len(u) for tid, u in idx.retweeters.items()})
    got = {"replies": replies, "quotes": quotes, "retweeters": rts}
    # cakupan: tweet utama + semua tweet yang ditemukan lewat replies/quotes
    scope = set(top) | {tid for tid, v in idx.via.items() if v & {"replies", "quotes"}}
    out = []
    for tid in scope:
        t = idx.tweets.get(tid)
        if not t or tid in ex or tid in idx.retweet_items:
            continue
        if not t["created_at"] or t["created_at"] < mc:
            continue
        for kind in kinds:
            cnt = to_int(t[COUNT_FIELD[kind]])
            gap = cnt - got[kind][tid]
            if gap < thr:
                continue
            job = state.job(f"{kind}/{tid}")
            if job and (job["status"] == "done" or
                        (job["status"] == "capped" and job["pages"] >= max_pages)):
                continue  # sudah diambil tuntas; sisa selisih = tak terambil (dihapus/terkunci)
            out.append((kind, tid, cnt, gap))
    return out


def cmd_fill_gaps(cfg, args):
    kinds = args.kinds.split(",") if args.kinds else cfg["fill_gaps"]["kinds"]
    max_pages = args.max_pages or cfg["conversations"]["max_pages_per_tweet"]
    rounds = args.rounds or cfg["fill_gaps"]["max_rounds"]
    state = State(cfg)
    client = None
    for rnd in range(1, rounds + 1):
        idx = Index(cfg)
        cands = gap_candidates(cfg, idx, state, kinds, max_pages)
        est = sum(estimate(cfg, k, c, max_pages) for k, _, c, _ in cands)
        print(f"Putaran {rnd}: {len(cands)} pekerjaan "
              f"({dict(Counter(k for k, *_ in cands))}), total selisih "
              f"{sum(g for *_, g in cands)}, perkiraan {fmt_int(est)} kredit")
        if not cands:
            print("Tidak ada selisih yang perlu diambil.")
            break
        if args.dry_run:
            print("[DRY-RUN] berhenti di putaran 1 (putaran berikutnya bergantung hasil).")
            for k, tid, c, g in sorted(cands, key=lambda x: -x[3])[:15]:
                print(f"  {k:8s} {tid} hitungan={c} selisih={g}")
            return
        client = client or Client(cfg)
        for kind, tid, _, _ in cands:
            run_job(client, state, kind, tid, conv_params(cfg, kind, tid), max_pages)
    print(f"Selesai. Ledger: {fmt_int(state.spent)} kredit.")


# ----------------------------------------------------------------------------
# build
# ----------------------------------------------------------------------------
class Anon:
    def __init__(self, cfg, idx: Index):
        load_dotenv(ROOT / ".env")
        self.salt = os.getenv("HASH_SALT", "")
        if not self.salt:
            raise StopPipeline("HASH_SALT belum diisi di .env")
        self.n = cfg["anonymize"]["hash_length"]
        pub = {u.lower() for u in cfg.get("public_accounts") or []}
        self.public_ids = {uid for uid, (u, _) in idx.users.items()
                           if (u.get("userName") or "").lower() in pub}
        self.public_names = pub

    def h(self, uid: str) -> str:
        uid = str(uid)
        if not uid:
            return ""
        if uid in self.public_ids:
            return uid
        return hashlib.sha256((self.salt + uid).encode("utf-8")).hexdigest()[: self.n]

    def mask_text(self, text: str) -> str:
        return re.sub(r"@(\w{1,15})",
                      lambda m: m.group(0) if m.group(1).lower() in self.public_names else "@user",
                      text)


def cmd_build(cfg, args):
    idx = Index(cfg)
    ex = idx.excluded_ids()
    an = Anon(cfg, idx)
    wib = tz(cfg)
    mask = cfg["anonymize"].get("mask_mentions_in_text", False)
    PROCESSED.mkdir(exist_ok=True)

    # --- tweets.csv ---
    keep = [tid for tid in idx.tweets if tid not in ex and tid not in idx.retweet_items]
    keep.sort(key=lambda i: (idx.tweets[i]["created_at"] or datetime.min.replace(tzinfo=timezone.utc), i))
    cols = ["tweet_id", "author_id", "text", "created_at_utc", "created_at_wib", "lang",
            "like_count", "reply_count", "retweet_count", "quote_count", "view_count",
            "in_reply_to_tweet_id", "quoted_tweet_id", "conversation_id", "found_via",
            "in_search_result", "scraped_at"]
    with open(PROCESSED / "tweets.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for tid in keep:
            t = idx.tweets[tid]
            c = t["created_at"]
            w.writerow([tid, an.h(t["author"].get("id", "")),
                        an.mask_text(t["text"]) if mask else t["text"],
                        c.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if c else "",
                        c.astimezone(wib).strftime("%Y-%m-%d %H:%M:%S") if c else "",
                        t["lang"], t["like_count"], t["reply_count"], t["retweet_count"],
                        t["quote_count"], t["view_count"], t["in_reply_to_tweet_id"],
                        t["quoted_tweet_id"], t["conversation_id"], idx.found_via(tid),
                        tid in idx.in_search, t["scraped_at"]])

    # --- edges_events.csv ---
    def ts(d):
        return d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if d else ""

    def author_of(tid):
        t = idx.tweets.get(tid)
        return str(t["author"].get("id", "")) if t else ""

    events = []
    for tid in keep:
        t = idx.tweets[tid]
        src = str(t["author"].get("id", ""))
        if not src:
            continue
        reply_target = t["in_reply_to_user_id"] or (author_of(t["in_reply_to_tweet_id"])
                                                     if t["in_reply_to_tweet_id"] else "")
        if t["in_reply_to_tweet_id"] and reply_target:
            events.append((src, reply_target, "reply", tid, ts(t["created_at"])))
        if t["quoted_tweet_id"]:
            qa = author_of(t["quoted_tweet_id"])
            if qa:
                events.append((src, qa, "quote", tid, ts(t["created_at"])))
        seen = set()
        for mid, _ in t["mentions"]:
            if not mid or mid == reply_target or mid in seen:
                continue
            seen.add(mid)
            events.append((src, mid, "mention", tid, ts(t["created_at"])))
    # retweet: dari endpoint retweeters (tanpa waktu) + item retweet di search (punya waktu)
    rt_seen = {}
    for tid, users in idx.retweeters.items():
        if tid in ex:
            continue
        tgt = author_of(tid)
        if not tgt:
            continue
        for uid in users:
            rt_seen[(uid, tid)] = (uid, tgt, "retweet", tid, "")
    for rid in idx.retweet_items:
        r = idx.tweets[rid]
        orig = r["retweeted_tweet_id"]
        if not orig or orig in ex or rid in ex:
            continue
        uid, tgt = str(r["author"].get("id", "")), author_of(orig)
        if uid and tgt:
            rt_seen[(uid, orig)] = (uid, tgt, "retweet", orig, ts(r["created_at"]))
    events.extend(rt_seen.values())

    with open(PROCESSED / "edges_events.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source", "target", "type", "tweet_id", "timestamp_utc"])
        for s, t_, typ, tid, tsu in events:
            w.writerow([an.h(s), an.h(t_), typ, tid, tsu])

    agg = Counter()
    for s, t_, typ, _, _ in events:
        if s != t_:
            agg[(an.h(s), an.h(t_), typ)] += 1
    with open(PROCESSED / "edges_weighted.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source", "target", "type", "weight"])
        for (s, t_, typ), wt in sorted(agg.items()):
            w.writerow([s, t_, typ, wt])
    # versi Gephi: kolom Type wajib Directed/Undirected, jenis interaksi dipindah ke 'interaction'
    with open(PROCESSED / "edges_weighted_gephi.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Source", "Target", "Type", "Weight", "interaction"])
        for (s, t_, typ), wt in sorted(agg.items()):
            w.writerow([s, t_, "Directed", wt, typ])

    # --- users.csv: akun yang punya profil (penulis tweet tersimpan + retweeter) ---
    uids = {str(idx.tweets[t]["author"].get("id")) for t in keep if idx.tweets[t]["author"].get("id")}
    for tid, users in idx.retweeters.items():
        if tid not in ex:
            uids |= set(users)
    for rid in idx.retweet_items:
        if rid not in ex and idx.tweets[rid]["retweeted_tweet_id"] not in ex:
            uids.add(str(idx.tweets[rid]["author"].get("id")))
    uids.discard("")
    with open(PROCESSED / "users.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "username", "bio", "followers", "following", "account_created_at_utc",
                    "is_blue_verified", "verified_type", "protected", "is_public_account"])
        for uid in sorted(uids, key=an.h):
            u = idx.users.get(uid, ({}, ""))[0]
            pub = uid in an.public_ids
            c = parse_x_time(u.get("createdAt"))
            bio = u.get("description") or ""
            w.writerow([an.h(uid), u.get("userName", "") if pub else "",
                        an.mask_text(bio) if mask else bio,
                        u.get("followers"), u.get("following"),
                        c.strftime("%Y-%m-%d %H:%M:%S") if c else "",
                        u.get("isBlueVerified"), u.get("verifiedType") or "",
                        u.get("protected"), pub])

    nodes = {s for s, *_ in events} | {t_ for _, t_, *_ in events}
    print(f"tweets.csv        : {fmt_int(len(keep))} tweet unik "
          f"({fmt_int(len(ex & set(idx.tweets)))} tweet dikecualikan)")
    print(f"users.csv         : {fmt_int(len(uids))} akun")
    print(f"edges_events.csv  : {fmt_int(len(events))} interaksi "
          f"{dict(Counter(e[2] for e in events))}")
    print(f"edges_weighted.csv: {fmt_int(len(agg))} edge, {fmt_int(len(nodes))} node (incl. mention-only)")


# ----------------------------------------------------------------------------
# find / status
# ----------------------------------------------------------------------------
def cmd_find(cfg, args):
    idx = Index(cfg)
    a_pat = (args.author or "").lower()
    terms = [s.lower() for s in (args.text or [])]
    hits = []
    for tid, t in idx.tweets.items():
        a = t["author"]
        name = f"{a.get('name', '')} @{a.get('userName', '')}".lower()
        if a_pat and a_pat not in name:
            continue
        txt = t["text"].lower()
        if terms and not any(s in txt for s in terms):
            continue
        hits.append(t)
    hits.sort(key=lambda t: -(to_int(t["reply_count"]) + to_int(t["quote_count"])))
    for t in hits[: args.limit]:
        a = t["author"]
        print(f"- {t['id']} | {a.get('name')} (@{a.get('userName')}) | "
              f"{t['created_at']:%Y-%m-%d %H:%M} UTC | replies={t['reply_count']} "
              f"quotes={t['quote_count']} | via={idx.found_via(t['id'])}")
        print("    " + t["text"].replace("\n", " ")[:280])
    print(f"{len(hits)} hasil")


def cmd_status(cfg, args):
    st = State(cfg)
    c = Counter()
    for key, j in st.progress["jobs"].items():
        c[(key.split("/")[0], j["status"])] += 1
    for (k, s), n in sorted(c.items()):
        print(f"{k:16s} {s:12s} {n}")
    print(f"Ledger: {fmt_int(st.spent)} kredit, {st.ledger['requests']} request")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("balance")
    s = sp.add_parser("search")
    s.add_argument("--set", choices=["utama", "tambahan", "all"], default="utama")
    s.add_argument("--start", help="WIB, 'YYYY-MM-DD HH:MM'")
    s.add_argument("--end", help="WIB, 'YYYY-MM-DD HH:MM'")
    s.add_argument("--window-hours", type=int)
    s.add_argument("--query", help="query kustom (disimpan sebagai search_tambahan)")
    s.add_argument("--label", help="label job untuk --query")
    s.add_argument("--max-pages", type=int)
    s.add_argument("--dry-run", action="store_true")
    sp.add_parser("select-top")
    c = sp.add_parser("conversations")
    c.add_argument("--kinds", help="mis. replies,quotes,retweeters")
    c.add_argument("--ids-file")
    c.add_argument("--max-pages", type=int)
    c.add_argument("--dry-run", action="store_true")
    g = sp.add_parser("fill-gaps")
    g.add_argument("--kinds")
    g.add_argument("--max-pages", type=int)
    g.add_argument("--rounds", type=int)
    g.add_argument("--dry-run", action="store_true")
    sp.add_parser("build")
    f = sp.add_parser("find")
    f.add_argument("--author", help="potongan nama/username penulis")
    f.add_argument("--text", nargs="*", help="kata kunci isi (salah satu cocok)")
    f.add_argument("--limit", type=int, default=20)
    sp.add_parser("status")
    args = ap.parse_args()

    cfg = load_config()
    fn = {"balance": cmd_balance, "search": cmd_search, "select-top": cmd_select_top,
          "conversations": cmd_conversations, "fill-gaps": cmd_fill_gaps, "build": cmd_build,
          "find": cmd_find, "status": cmd_status}[args.cmd]
    try:
        fn(cfg, args)
    except StopPipeline as e:
        print(f"\n[BERHENTI] {e}")
        sys.exit(3)
    except KeyboardInterrupt:
        print("\n[DIHENTIKAN] Progress tersimpan; jalankan perintah yang sama untuk melanjutkan.")
        sys.exit(130)


if __name__ == "__main__":
    main()
