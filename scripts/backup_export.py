# -*- coding: utf-8 -*-
"""TITKOSITOTT ADATBAZIS-MENTES (RH-06) — az eles adatbazist CSAK OLVASSA.

  python scripts/backup_export.py export --out <fajl.atbk>
  python scripts/backup_export.py check  --in  <fajl.atbk>
  python scripts/backup_export.py decrypt --in <fajl.atbk> --out-dir <mappa>
  python scripts/backup_export.py emit-row-sql --in <fajl.atbk> --table ac_reports
                                  --key 2026-W46 --out <fajl.sql>

A jelszo KIZAROLAG a BACKUP_PASSPHRASE kornyezeti valtozobol jon (soha nem
parancssori argumentum, soha nincs kiirva). Kovetelmeny: legalabb 32 bajt
valodi veletlen, hexadecimalisan (>= 64 karakter) — ember altal kitalalt
jelszo nem fogadhato el.

MIT MENT: minden ac_* tablat es a pipeline_runs ac_* sorait (a tabla kozos
mas projektekkel; azok sorai nem a mieink). A tablakat es az oszlopokat a
PostgREST sema-leirasabol olvassa (service_role kell), az elsodleges kulcs
szerint rendezve, kulcs-alapu lapozassal.

FORMATUM (.atbk): "ATBK1\\n" + egy fejlec-sor (JSON: kdf, salt, nonce,
cipher) + AES-256-GCM titkositott adat. A kulcs scrypt-tel szarmazik a
jelszobol; a fejlec az AEAD tarsitott adata, tehat azt sem lehet eszrevetlenul
modositani. A titkositott tartalom: gzip(kanonikus JSON {manifest, data}).

PLAINTEXT SOSEM KERUL LEMEZRE az export soran: a JSON a memoriaban keszul,
titkositodik, es csak a titkositott fajl irodik ki. Ha a titkositas barmiert
nem sikerul, nem keletkezik kimeneti fajl.

A MANIFEST tablankent: elsodleges kulcs, sorszam (a lekerdezes elott es utan
is), oszlopok, kulcs-lenyomat, tartalom-lenyomat, soronkenti lenyomatok,
kritikus rekordok (minden heti jelentes, a legnagyobb esemeny-azonosito).
A manifest sajat SHA-256 lenyomatot kap.

A kiiras csak tablanevet, sorszamot es lenyomat-elotagot tartalmaz — adatot
soha.
"""
import base64
import gzip
import hashlib
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAGIC = b"ATBK1\n"
FORMAT = "aircraft-tracker-backup/1"
SCRYPT_PARAMS = {"n": 2 ** 15, "r": 8, "p": 1}
PAGE = 1000
SHARED_FILTERS = {"pipeline_runs": ("script_name", "like.ac_*")}
CRITICAL_WEEK = "2026-W46"


class BackupError(Exception):
    pass


# ── jelszo es titkositas ────────────────────────────────────────────────

def passphrase_from_env(env=None):
    pp = ((env if env is not None else os.environ).get("BACKUP_PASSPHRASE") or "").strip()
    check_passphrase(pp)
    return pp


def check_passphrase(pp):
    """Legalabb 32 bajt veletlen hexben. A hibauzenet SOSEM tartalmazza."""
    if not pp:
        raise BackupError("BACKUP_PASSPHRASE is not set")
    if not re.fullmatch(r"[0-9a-fA-F]{64,}", pp):
        raise BackupError("BACKUP_PASSPHRASE must be at least 64 hexadecimal characters "
                          "(32 random bytes) — generate it, do not invent it")
    low = pp.lower()
    # 64 veletlen hex-jegyben gyakorlatilag mind a 16 jegy elofordul; a
    # kuszob (12) mellett egy valodi veletlen ertek elutasitasa ~1e-7 eselyu.
    if len(set(low)) < 12 or any(low == (low[:k] * (len(low) // k + 1))[:len(low)] for k in range(1, 17)):
        raise BackupError("BACKUP_PASSPHRASE does not look random — generate it, do not invent it")


def _key(pp, salt, params):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=params["n"], r=params["r"], p=params["p"]).derive(
        pp.encode("ascii"))


def encrypt(plaintext, pp):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    check_passphrase(pp)
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = json.dumps({"v": 1, "cipher": "AES-256-GCM", "kdf": "scrypt",
                         "kdf_params": SCRYPT_PARAMS,
                         "salt": base64.b64encode(salt).decode(),
                         "nonce": base64.b64encode(nonce).decode()},
                        sort_keys=True, separators=(",", ":")).encode() + b"\n"
    ct = AESGCM(_key(pp, salt, SCRYPT_PARAMS)).encrypt(nonce, plaintext, MAGIC + header)
    return MAGIC + header + ct


def parse_header(blob):
    if not blob.startswith(MAGIC):
        raise BackupError("not an Aircraft Tracker backup (magic header missing)")
    end = blob.index(b"\n", len(MAGIC))
    header_line = blob[len(MAGIC):end + 1]
    try:
        h = json.loads(header_line)
    except ValueError:
        raise BackupError("backup header is not valid") from None
    if h.get("cipher") != "AES-256-GCM" or h.get("kdf") != "scrypt":
        raise BackupError("unsupported backup format")
    return h, header_line, blob[end + 1:]


def decrypt(blob, pp):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    check_passphrase(pp)
    h, header_line, ct = parse_header(blob)
    key = _key(pp, base64.b64decode(h["salt"]), h["kdf_params"])
    try:
        return AESGCM(key).decrypt(base64.b64decode(h["nonce"]), ct, MAGIC + header_line)
    except InvalidTag:
        raise BackupError("authentication failed — wrong passphrase or the file was modified") from None


# ── kanonikus JSON es lenyomatok ────────────────────────────────────────

def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      default=str).encode("utf-8")


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def pk_sort_key(v):
    return (0, v, "") if isinstance(v, (int, float)) and not isinstance(v, bool) else (1, 0, str(v))


def row_hash(row, columns=None):
    if columns is not None:
        row = {k: row.get(k) for k in columns}
    return sha256(canonical(row))


def table_digest(rows, pk, columns):
    rows = sorted(rows, key=lambda r: pk_sort_key(r.get(pk)))
    hashes = {str(r.get(pk)): row_hash(r, columns) for r in rows}
    return {
        "rows": len(rows),
        "pk_sha256": sha256("\n".join(str(r.get(pk)) for r in rows).encode()),
        "content_sha256": sha256("\n".join(hashes[str(r.get(pk))] for r in rows).encode()),
        "row_sha256": hashes,
    }


def manifest_hash(manifest):
    m = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    return sha256(canonical(m))


# ── forras: PostgREST (eles, csak olvas) ────────────────────────────────

class PostgrestSource(object):
    """Csak GET kereseket kuld. A kulcs es az URL sosem kerul a kimenetbe."""

    def __init__(self, url, key, rest_path="/rest/v1"):
        self.url = url.rstrip("/")
        self._key = key
        self._base = self.url + rest_path      # Supabase: /rest/v1; sima PostgREST: ""

    def _get(self, path, params=None, prefer=None, accept="application/json"):
        q = "?" + urllib.parse.urlencode(params, safe="*.,()\"") if params else ""
        req = urllib.request.Request(
            "{}/{}{}".format(self._base, path, q), method="GET",
            headers={"apikey": self._key, "Authorization": "Bearer " + self._key,
                     "Accept": accept, **({"Prefer": prefer} if prefer else {})})
        last = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    return json.loads(r.read().decode("utf-8")), dict(r.headers)
            except urllib.error.HTTPError as e:
                last = "HTTP {}".format(e.code)
                if e.code not in (429, 500, 502, 503, 504):
                    break
            except Exception as e:  # noqa: BLE001
                last = type(e).__name__
            time.sleep(2 * (attempt + 1))
        raise BackupError("read failed: {} {}".format(path.split("?")[0] or "(schema)", last))

    def discover(self):
        spec, _ = self._get("", accept="application/openapi+json")
        out = {}
        for name, d in (spec.get("definitions") or {}).items():
            if not (name.startswith("ac_") or name in SHARED_FILTERS):
                continue
            cols, pk = [], None
            for col, p in (d.get("properties") or {}).items():
                cols.append({"name": col, "format": p.get("format"), "type": p.get("type")})
                if "<pk/>" in (p.get("description") or ""):
                    pk = col if pk is None else pk + "," + col
            out[name] = {"pk": pk, "columns": cols}
        return out

    def count(self, table):
        params = {"select": "*", "limit": "1"}
        if table in SHARED_FILTERS:
            c, v = SHARED_FILTERS[table]
            params[c] = v
        _, h = self._get(table, params, prefer="count=exact")
        cr = h.get("Content-Range") or h.get("content-range") or ""
        return int(cr.split("/")[-1]) if "/" in cr and cr.split("/")[-1].isdigit() else None

    def fetch(self, table, pk, after, limit):
        params = {"select": "*", "order": "{}.asc".format(pk), "limit": str(limit)}
        if table in SHARED_FILTERS:
            c, v = SHARED_FILTERS[table]
            params[c] = v
        if after is not None:
            # PostgREST a "gt." utani erteket SZO SZERINT veszi: idezojellel a
            # '"rss-…"' szoveghez hasonlitana, es a lapozas mindig az elso
            # oldalt adna vissza (2026-11-15, elso eles futas). Ezert nincs
            # idezes; az URL-kodolast az urlencode vegzi.
            params[pk] = "gt.{}".format(after)
        rows, _ = self._get(table, params)
        return rows


# ── export ──────────────────────────────────────────────────────────────

def _git_sha():
    try:
        head = (ROOT / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref:"):
            return (ROOT / ".git" / head[5:].strip()).read_text().strip()[:12]
        return head[:12]
    except OSError:
        return os.environ.get("GITHUB_SHA", "")[:12] or None


def collect(source, log=print):
    """(manifest, data) — minden tabla, kulcs szerint, ket szamlalassal."""
    schema = source.discover()
    if not schema:
        raise BackupError("no ac_* table visible — is this the service_role key?")
    tables, data = {}, {}
    for t in sorted(schema):
        pk = schema[t]["pk"]
        if not pk or "," in pk:
            raise BackupError("table {} has no single-column primary key".format(t))
        cols = [c["name"] for c in schema[t]["columns"]]
        before = source.count(t)
        rows, after_key = [], None
        # Vedelem a vegtelen lapozas ellen: minden oldalnak a kulcs szerint
        # ELORE kell lepnie, es az oldalak szama nem haladhatja meg a vart
        # erteket. Hiba eseten az export leall (semmi nem irodik ki).
        # (Az adatbazis rendezesi szabalyatol fuggetlen: egy mar latott
        # kulcs ujra = nincs elorehaladas.)
        max_pages = (before // PAGE) + 3 if isinstance(before, int) else 100000
        pages, seen = 0, set()
        while True:
            page = source.fetch(t, pk, after_key, PAGE)
            pages += 1
            keys = {str(r.get(pk)) for r in page}
            if keys & seen:
                raise BackupError("table {}: pagination did not advance — "
                                  "export stopped".format(t))
            seen |= keys
            rows.extend(page)
            if len(page) < PAGE:
                break
            if pages >= max_pages:
                raise BackupError("table {}: more pages than expected ({}) — "
                                  "export stopped".format(t, pages))
            after_key = page[-1][pk]
        after = source.count(t)
        if len({str(r.get(pk)) for r in rows}) != len(rows):
            raise BackupError("table {}: duplicate primary keys in the export".format(t))
        dig = table_digest(rows, pk, cols)
        tables[t] = {"pk": pk, "columns": schema[t]["columns"], "count_before": before,
                     "count_after": after, "filter": SHARED_FILTERS.get(t), **dig}
        data[t] = rows
        stable = before == after == len(rows)
        log("  {:<24} {:>6} rows  content {}…{}".format(
            t, len(rows), dig["content_sha256"][:12],
            "" if stable else "  (changed during export: {} → {})".format(before, after)))
    reports = data.get("ac_reports") or []
    events = data.get("ac_events") or []
    manifest = {
        "format": FORMAT,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_sha": _git_sha(),
        "source_host_sha256": sha256(getattr(source, "url", "").encode())[:16],
        "tables": tables,
        "critical": {
            "report_weeks": sorted(str(r.get("week_label")) for r in reports),
            "critical_week": CRITICAL_WEEK,
            "max_event_id": max((e.get("event_id") or 0 for e in events), default=None),
            "migrations": sorted(str(r.get("name")) for r in data.get("ac_schema_migrations") or []),
        },
    }
    manifest["manifest_sha256"] = manifest_hash(manifest)
    return manifest, data


def pack(manifest, data):
    return gzip.compress(canonical({"format": FORMAT, "manifest": manifest, "data": data}), mtime=0)


def unpack(plaintext):
    try:
        obj = json.loads(gzip.decompress(plaintext))
    except Exception:  # noqa: BLE001
        raise BackupError("decrypted content is not a backup container") from None
    if obj.get("format") != FORMAT:
        raise BackupError("unknown backup format")
    return obj["manifest"], obj["data"]


def verify_container(manifest, data):
    """A mentes onmagaval valo egyezese: manifest-lenyomat + tablak lenyomata."""
    problems = []
    if manifest_hash(manifest) != manifest.get("manifest_sha256"):
        problems.append("manifest hash mismatch")
    for t, m in manifest["tables"].items():
        cols = [c["name"] for c in m["columns"]]
        d = table_digest(data.get(t) or [], m["pk"], cols)
        for k in ("rows", "pk_sha256", "content_sha256"):
            if d[k] != m[k]:
                problems.append("{}: {} mismatch".format(t, k))
    return problems


def _inside_repo(path):
    try:
        Path(path).resolve().relative_to(ROOT.resolve())
        return True
    except ValueError:
        return False


def write_ciphertext(path, blob):
    """Atomi kiiras: ideiglenes nev, majd atnevezes. Csak titkositott tartalom."""
    if not blob.startswith(MAGIC):
        raise BackupError("refusing to write: content is not encrypted")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    with open(tmp, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, path)


def plaintext_markers(blob):
    """Igaz, ha a fajl titkositatlan tartalomra utal (vedelem a feltoltes elott)."""
    try:
        _, _, ct = parse_header(blob)
    except BackupError:
        return ["no backup header"]
    hits = []
    if ct[:2] == b"\x1f\x8b":
        hits.append("gzip stream after the header")
    for m in (b'"manifest"', b'"data"', b"ac_events", b"ac_reports", b"week_label"):
        if m in ct:
            hits.append("plaintext marker {!r}".format(m.decode()))
    return hits


def cmd_export(out, source=None, env=None, log=print):
    pp = passphrase_from_env(env)                     # fail fast, before any read
    if _inside_repo(out):
        raise BackupError("refusing to write a backup inside the repository (it is public)")
    if source is None:
        e = env if env is not None else os.environ
        url, key = (e.get("SUPABASE_URL") or "").strip(), (e.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
        if not url or not key:
            raise BackupError("SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY are not set")
        source = PostgrestSource(url, key)
    log("Export (read-only):")
    manifest, data = collect(source, log)
    problems = verify_container(manifest, data)
    if problems:
        raise BackupError("export failed self-verification: " + "; ".join(problems))
    blob = encrypt(pack(manifest, data), pp)
    del data
    if plaintext_markers(blob):
        raise BackupError("encryption check failed — nothing written")
    write_ciphertext(out, blob)
    log("Encrypted backup written: {} bytes, sha256 {}…, manifest {}…".format(
        len(blob), sha256(blob)[:16], manifest["manifest_sha256"][:16]))
    return manifest


def load(path, env=None):
    pp = passphrase_from_env(env)
    blob = Path(path).read_bytes()
    manifest, data = unpack(decrypt(blob, pp))
    return blob, manifest, data


def cmd_check(path, env=None, log=print):
    blob = Path(path).read_bytes()
    hits = plaintext_markers(blob)
    if hits:
        raise BackupError("NOT an encrypted backup: " + "; ".join(hits))
    _, manifest, data = load(path, env)
    problems = verify_container(manifest, data)
    if problems:
        raise BackupError("; ".join(problems))
    log("Encrypted, authenticated, self-consistent: {} table(s), {} row(s), manifest {}…".format(
        len(manifest["tables"]), sum(m["rows"] for m in manifest["tables"].values()),
        manifest["manifest_sha256"][:16]))
    return manifest


def sql_literal_json(obj):
    text = canonical(obj).decode("utf-8")
    tag = "j" + secrets.token_hex(8)
    while "${}$".format(tag) in text:
        tag = "j" + secrets.token_hex(8)
    return "${0}${1}${0}$::jsonb".format(tag, text)


def row_restore_sql(manifest, data, table, key_col, key_value):
    """Egyetlen sor visszaallitasa (upsert) — kezi, ellenorzott alkalmazasra."""
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", table) or not re.fullmatch(r"[a-z_][a-z0-9_]*", key_col):
        raise BackupError("invalid table / column name")
    m = manifest["tables"].get(table)
    if not m:
        raise BackupError("table {} is not in the backup".format(table))
    rows = [r for r in data.get(table) or [] if str(r.get(key_col)) == str(key_value)]
    if len(rows) != 1:
        raise BackupError("{} row(s) with {}={} in the backup".format(len(rows), key_col, key_value))
    cols = [c["name"] for c in m["columns"]]
    upd = [c for c in cols if c not in (key_col, m["pk"])]
    return ("insert into public.{t} ({cols})\n"
            "overriding system value\n"
            "select {cols} from jsonb_populate_record(null::public.{t}, {lit})\n"
            "on conflict ({k}) do update set {set};\n").format(
        t=table, cols=", ".join(cols), lit=sql_literal_json(rows[0]), k=key_col,
        set=", ".join("{0} = excluded.{0}".format(c) for c in upd))


def main(argv):
    def arg(name):
        return argv[argv.index(name) + 1] if name in argv else None
    try:
        if not argv:
            print(__doc__)
            return 2
        cmd = argv[0]
        if cmd == "export":
            cmd_export(arg("--out"))
        elif cmd == "check":
            cmd_check(arg("--in"))
        elif cmd == "decrypt":
            out_dir = arg("--out-dir")
            if not out_dir or _inside_repo(out_dir):
                raise BackupError("--out-dir is required and must be outside the repository")
            _, manifest, data = load(arg("--in"))
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            out = Path(out_dir) / "aircraft_tracker_backup_{}.json".format(manifest["created_utc"].replace(":", ""))
            out.write_bytes(canonical({"manifest": manifest, "data": data}))
            print("PLAINTEXT written (keep it private, delete it when done): {}".format(out))
        elif cmd == "emit-row-sql":
            out = arg("--out")
            if not out or _inside_repo(out):
                raise BackupError("--out is required and must be outside the repository")
            _, manifest, data = load(arg("--in"))
            table = arg("--table") or "ac_reports"
            key_col = arg("--key-column") or ("week_label" if table == "ac_reports" else manifest["tables"][table]["pk"])
            Path(out).write_text(row_restore_sql(manifest, data, table, key_col, arg("--key")), encoding="utf-8")
            print("Row-restore SQL written for {} {}={}: {} (review it, then run it in the Supabase SQL Editor)".format(
                table, key_col, arg("--key"), out))
        else:
            print(__doc__)
            return 2
        return 0
    except BackupError as e:
        print("BACKUP ERROR: {}".format(e))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
