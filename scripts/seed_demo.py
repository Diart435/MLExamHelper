#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Seed demo data for AI Exam Helper (final demo / acceptance stand).

Flow: register (or login) demo user -> create course -> upload sample material
-> wait READY -> create AI test -> wait CREATED. Idempotent-ish: reuses the
demo account; creates a new course each run (delete old demo courses manually
if duplicates appear).

Usage:
    python scripts/seed_demo.py --base-url https://qaizzy.localhost.cc \
        --email demo@exam.local --password 'DemoPass123' \
        --file ml/data/sample.pdf

Requirements: Python 3.10+, no third-party packages.
Passwords are NOT stored anywhere; pass them via CLI args or env.
"""
import argparse, json, mimetypes, os, sys, time, urllib.request, uuid

API = "/api"


def req(method, url, token=None, data=None, headers=None, raw=False):
    h = {"Accept": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    if headers:
        h.update(headers)
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            payload = resp.read()
            return resp.status, (payload if raw else json.loads(payload or b"{}"))
    except urllib.error.HTTPError as e:
        payload = e.read()
        try:
            return e.code, json.loads(payload or b"{}")
        except Exception:
            return e.code, {"error": payload.decode("utf-8", "replace")}


def multipart(file_field, file_path):
    boundary = "----seeddemo" + uuid.uuid4().hex
    fname = os.path.basename(file_path)
    ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
    with open(file_path, "rb") as f:
        content = f.read()
    body = b""
    body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{fname}\"\r\nContent-Type: {ctype}\r\n\r\n".encode()
    body += content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def wait_material(base, token, mid, timeout=600):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st, m = req("GET", f"{base}{API}/materials/{mid}", token)
        status = (m.get("statusMaterial") or "").upper()
        if status == "READY":
            return m
        if status == "ERROR":
            sys.exit(f"material {mid} went to ERROR")
        print(f"  material {mid}: {status or st} ...")
        time.sleep(5)
    sys.exit(f"timeout waiting for material {mid}")


def wait_test(base, token, tid, timeout=900):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st, t = req("GET", f"{base}{API}/tests/{tid}", token)
        status = (t.get("statusTest") or "").upper()
        if status == "CREATED":
            return t
        if status == "ERROR":
            sys.exit(f"test {tid} went to ERROR")
        print(f"  test {tid}: {status or st} ...")
        time.sleep(5)
    sys.exit(f"timeout waiting for test {tid}")


def main():
    ap = argparse.ArgumentParser(description="Seed demo data via public API")
    ap.add_argument("--base-url", default=os.environ.get("BASE_URL", "https://qaizzy.localhost.cc"))
    ap.add_argument("--email", default=os.environ.get("DEMO_EMAIL", "demo@exam.local"))
    ap.add_argument("--password", default=os.environ.get("DEMO_PASSWORD", ""))
    ap.add_argument("--first-name", default="Demo")
    ap.add_argument("--last-name", default="Student")
    ap.add_argument("--course-title", default="Демо-курс (seed)")
    ap.add_argument("--test-title", default="Демо-тест (seed)")
    ap.add_argument("--difficulty", default="medium", choices=["easy", "medium", "hard"])
    ap.add_argument("--file", default="ml/data/sample.pdf",
                    help="material file to upload (PDF/DOCX, <=50MB)")
    ap.add_argument("--skip-test", action="store_true", help="stop after material READY")
    args = ap.parse_args()
    if not args.password:
        sys.exit("password required: --password or DEMO_PASSWORD env")
    if not os.path.exists(args.file):
        sys.exit(f"file not found: {args.file} (run from repo root)")
    base = args.base_url.rstrip("/")

    # 1. register, fall back to login if the account already exists
    st, r = req("POST", f"{base}{API}/auth/register", data={
        "email": args.email, "password": args.password,
        "firstName": args.first_name, "lastName": args.last_name})
    if st in (200, 201):
        token = r["accessToken"]
        print(f"registered {args.email}")
    else:
        st, r = req("POST", f"{base}{API}/auth/login", data={
            "email": args.email, "password": args.password})
        if st != 200:
            sys.exit(f"register={st} login={st}: {r}")
        token = r["accessToken"]
        print(f"logged in as {args.email}")

    # 2. course
    st, c = req("POST", f"{base}{API}/courses", token, {
        "title": args.course_title,
        "courseDescription": "Demo course seeded by scripts/seed_demo.py"})
    if st not in (200, 201):
        sys.exit(f"create course failed {st}: {c}")
    cid = c["courseId"]
    print(f"course {cid}: {c.get('title')}")

    # 3. upload material
    body, ctype = multipart("file", args.file)
    r = urllib.request.Request(f"{base}{API}/materials/upload?courseId={cid}",
                               data=body, method="POST",
                               headers={"Authorization": "Bearer " + token,
                                        "Content-Type": ctype})
    try:
        with urllib.request.urlopen(r, timeout=120) as resp:
            m = json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        sys.exit(f"upload failed {e.code}: {e.read().decode('utf-8','replace')}")
    mid = (m.get("material") or m).get("materialId") or (m.get("material") or m).get("id")
    print(f"material {mid}: {(m.get('material') or m).get('title')}")

    # 4. wait READY
    wait_material(base, token, mid)
    print("material READY")
    if args.skip_test:
        print(f"DONE course={cid} material={mid}")
        return

    # 5. create test
    st, t = req("POST", f"{base}{API}/tests", token, {
        "courseId": cid, "title": args.test_title,
        "difficulty": args.difficulty, "materialIds": [mid]})
    if st not in (200, 201):
        sys.exit(f"create test failed {st}: {t}")
    tid = t.get("testId") or t.get("id")
    print(f"test {tid}: {t.get('title') or args.test_title} ({t.get('statusTest')})")

    # 6. wait CREATED
    wait_test(base, token, tid)
    q = req("GET", f"{base}{API}/tests/{tid}/questions", token)
    nq = len(q[1]) if isinstance(q[1], list) else "?"
    print(f"DONE course={cid} material={mid} test={tid} questions={nq}")
    print(f"Login: {args.base_url}  {args.email} / <your password>")


if __name__ == "__main__":
    main()
