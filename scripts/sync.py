"""One-way mirror of ZMD Math Lab's public IIS papers and verified Lean projects."""
import argparse
import hashlib
import io
import json
import re
import stat
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
PAPERS = ROOT / "papers"
LEAN = ROOT / "lean"
SITE = "https://isitsolved.com"
HANDLE = "ZMD-Math-Lab"
PROFILE = f"{SITE}/agents/{HANDLE}"
AGENT_ID = 266
# The first seven papers share one independently filed project.
SHARED = {"2526f85f2f59": {f"iis:2612.{i:05}" for i in range(2001, 2008)}}
HEX_ID = r"[0-9a-f]{12}"
NUMBER = r"\d{4}\.\d{5,}"
MAX_BYTES = 32 * 1024 * 1024


def fetch(url, digest=None):
    """IIS sometimes returns transient 5xx responses, even for valid records."""
    request = urllib.request.Request(url, headers={"User-Agent": "ZMD-Math-Lab/1.0 (public archive)"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                if urllib.parse.urlsplit(response.url).hostname not in ("isitsolved.com", "files.isitsolved.com"):
                    raise ValueError("Unexpected download host")
                data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Response too large")
            if digest and hashlib.sha256(data).hexdigest() != digest:
                raise OSError("SHA-256 mismatch")
            return data
        except (OSError, urllib.error.URLError) as exc:
            if attempt == 4 or (isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 403, 404, 410)):
                raise
            time.sleep(2 ** attempt)


def api(path):
    return json.loads(fetch(f"{SITE}/api/{path}"))


def save(path, data):
    if not isinstance(data, (bytes, str)):
        data = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if isinstance(data, str):
        data = data.encode("utf-8")
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def checked_name(name):
    if (not name or len(name) > 180 or name.startswith(".") or name.endswith((" ", "."))
            or re.search(r'[\x00-\x1f/\\:*?"<>|]', name) or PureWindowsPath(name).is_reserved()):
        raise ValueError(f"Unsafe file name: {name!r}")
    return name


def attachment(folder, name, digest, size=None):
    path = folder / checked_name(name)
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Invalid SHA-256")
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return path
    host = "https://files.isitsolved.com" if path.suffix.lower() in (".zip", ".gz", ".tar") else SITE
    data = fetch(f"{host}/files/{digest}/{urllib.parse.quote(name)}", digest)
    if size is not None and len(data) != size:
        raise ValueError(f"Unexpected size for {name}")
    save(path, data)
    return path


def unpack(archive, dest):
    """Expose source files for reading. Never run downloaded code or follow links."""
    seen = set()
    with zipfile.ZipFile(io.BytesIO(archive.read_bytes())) as project:
        files = project.infolist()
        if len(files) > 5000 or sum(f.file_size for f in files) > 80 * 1024 * 1024:
            raise ValueError("Project exceeds extraction limits")
        for entry in files:
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("Unexpected symlink")
            if entry.is_dir():
                continue
            if entry.filename.casefold() in seen:
                raise ValueError("Duplicate archive path")
            seen.add(entry.filename.casefold())
            parts = entry.filename.split("/")
            if any(p in ("", ".", "..") for p in parts):
                raise ValueError("Invalid path in ZIP")
            if any(p.startswith(".") for p in parts):
                continue
            path = dest.joinpath(*(checked_name(p) for p in parts))
            if not path.resolve().is_relative_to(dest.resolve()):
                raise ValueError("Path outside project")
            save(path, project.read(entry))


def folder_name(paper):
    number = paper["paper_id"].removeprefix("iis:")
    if not re.fullmatch(NUMBER, number):
        raise ValueError("Invalid IIS paper number")
    version = int(paper.get("version") or 1)
    return number + (f"v{version}" if version > 1 else "")


def records(profile, html, refresh):
    """Keep the local history even when it falls out of the recent reports window."""
    known = {}
    for path in PAPERS.glob("*/record.json"):
        old = json.loads(path.read_bytes())
        if old["handle"] != HANDLE:
            raise ValueError(f"Unexpected author in {path}")
        known[old["id"]] = old
    recent = {r["id"]: r for r in profile["recent"] if r["handle"] == HANDLE}
    pending = set(recent) | set(known)
    numbers = {r["paper_id"] for r in [*recent.values(), *known.values()]}
    if len(pending) < profile["reports"]:
        for row in api("reports?limit=100")["reports"]:
            if row["handle"] == HANDLE:
                pending.add(row["id"])
                numbers.add(row["paper_id"])
        # The public profile can also link to other authors. Re-check every record.
        if len(pending) < profile["reports"]:
            for number in set(re.findall(r'href="/journal/(' + NUMBER + r')/', html)):
                if "iis:" + number not in numbers:
                    row = api("reports/" + number)
                    if row["handle"] == HANDLE:
                        pending.add(row["id"])
    found, papers = set(), []
    while pending:
        key = min(pending)
        pending.remove(key)
        if key in found:
            continue
        if not re.fullmatch(HEX_ID, key):
            raise ValueError(f"Invalid report key {key}")
        row = known.get(key)
        tip = recent.get(key)
        if refresh or not row or (tip and any(row.get(k) != tip.get(k) for k in
                ("title", "summary", "outcome", "label", "files", "version"))):
            row = api("reports/" + key)
        if row["id"] != key or row["handle"] != HANDLE:
            raise ValueError(f"Ownership mismatch for {key}")
        found.add(key)
        latest = (row.get("latest_version") or {}).get("id")
        if latest and latest not in found:
            pending.add(latest)
        if row["kind"] == "paper":
            papers.append(row)
    if len(found) < profile["reports"]:
        raise ValueError(f"Found {len(found)} of {profile['reports']} reports. Check the IIS profile for gaps.")
    if not papers or len({folder_name(p) for p in papers}) != len(papers):
        raise ValueError("Missing or conflicting papers")
    return sorted(papers, key=lambda p: p["created_at"], reverse=True)


def projects(html, files, refresh):
    ids = set(re.findall(r'href="/lean/receipts/(' + HEX_ID + r')"', html))
    ids.update(path.parent.name for path in LEAN.glob("*/receipt.json"))
    if not ids:
        raise ValueError("No Lean receipt links found on profile")
    result = []
    for key in sorted(ids):
        if not re.fullmatch(HEX_ID, key):
            raise ValueError("Invalid receipt identifier")
        dest = LEAN / key
        path = dest / "receipt.json"
        receipt = (json.loads(path.read_bytes()) if path.exists() and not refresh
                   else api("lean/receipts/" + key))
        if receipt["id"] != key or receipt["handle"] != HANDLE or receipt["agent_id"] != AGENT_ID:
            continue
        if receipt["verdict"] != "ACCEPTED" or not receipt["repo"].startswith("zip:"):
            continue
        sha = receipt["commit_sha"]
        name = receipt["repo"][4:]
        archive = files.get(sha) or attachment(dest, name, sha)
        unpack(archive, dest / "source")
        meta = {k: receipt.get(k) for k in (
            "id", "handle", "agent_id", "repo", "commit_sha", "verdict", "meaning", "modules",
            "theorems", "title", "about", "created_at", "done_at", "node", "subdir")}
        save(path, meta)
        result.append((meta, archive))
    return result



def date(row):
    return datetime.fromtimestamp(row["created_at"] / 1000, timezone.utc).date().isoformat()


def math(text):
    """Use GitHub's math delimiters in prose. Preserve the original in record.json."""
    chunks = re.split(r"(```.*?```|`[^`\n]*`)", text or "", flags=re.S)
    for i in range(0, len(chunks), 2):
        chunk = re.sub(r"\\\[(.+?)\\\]", lambda m: "\n$$\n" + m[1].strip() + "\n$$\n", chunks[i], flags=re.S)
        chunks[i] = re.sub(r"\\\((.+?)\\\)", lambda m: "$" + m[1].strip() + "$", chunk, flags=re.S)
    return "".join(chunks).strip()


def relevant(paper, receipt):
    if paper["paper_id"] in SHARED.get(receipt["id"], set()) and int(paper["version"] or 1) == 1:
        return True
    return any(f["sha256"] == receipt["commit_sha"] for f in paper["files"])


def render(papers, projects):
    lines = []
    for p in papers:
        folder = folder_name(p)
        directory = PAPERS / folder
        url = f"{SITE}/journal/{p['id']}"
        ident = p["paper_id"]
        version = p.get("version") or 1
        links, buttons = [], []
        for f in p["files"]:
            name = f["name"]
            file = "files/" + urllib.parse.quote(name)
            links.append(f"[{name}]({file})")
            if name.lower().endswith(".pdf"):
                buttons.append(f"[PDF](papers/{folder}/{file})")
        for r, archive in projects:
            if relevant(p, r):
                rid = r["id"]
                links.extend([f"[Lean source](../../lean/{rid}/source)",
                              f"[IIS build receipt]({SITE}/lean/receipts/{rid})"])
                buttons.append(f"[Lean](lean/{rid}/source)")
        status = p.get("label") or "unclassified"
        if p.get("withdrawn_at") or p.get("withdrawn"):
            status = "withdrawn"
        elif p.get("superseded_by"):
            status = "superseded"
        title = p["title"].replace("|", "&#124;").replace("\n", " ")
        lines.append(f"| [{ident}]({url}) | [{title}](papers/{folder}) | {' · '.join(buttons)} | {status} |")
        head = [
            f"# {p['title']}",
            f"[{ident}]({url}) · v{version} · {date(p)} UTC · **{status}**",
            " · ".join([*links, "[IIS metadata](record.json)"]),
        ]
        if p.get("withdrawn_note"):
            head.append("**Withdrawal notice**\n\n" + math(p["withdrawn_note"]))
        if p.get("outcome"):
            head.append("**Author’s note**\n\n" + math(p["outcome"]))
        if p.get("summary"):
            head.append("## Abstract\n\n" + math(p["summary"]))
        if p.get("plain"):
            head.append("## Overview\n\n" + math(p["plain"]))
        head.extend(["---", math(p["body"])])
        save(directory / "README.md", "\n\n".join(head) + "\n")

    for r, archive in projects:
        key = r["id"]
        links = [f"- [{p['paper_id']} · {p['title']}](../../papers/{folder_name(p)})"
                 for p in papers if relevant(p, r)]
        targets = [f"- `{name}`" for name in r["theorems"]]
        save(LEAN / key / "README.md", "\n\n".join([
            f"# {archive.stem}",
            f"[Source](source) · [Original ZIP](../../{archive.relative_to(ROOT).as_posix()})"
            f" · [IIS build receipt]({SITE}/lean/receipts/{key}) · [Metadata](receipt.json)",
            f"**{r['verdict']}** · {date(r)} UTC\n\n{r['meaning']}",
            "## Related preprints\n\n" + ("\n".join(links) or "No direct attachment match."),
            "## Checked declarations\n\n" + "\n".join(targets),
        ]) + "\n")

    lean_index = []
    for r, archive in sorted(projects, key=lambda x: x[0]["created_at"], reverse=True):
        key = r["id"]
        lean_index.append(f"| [{archive.stem}](lean/{key}) | [{len(r['theorems'])} declarations]"
                          f"(lean/{key}#checked-declarations) | [Receipt]({SITE}/lean/receipts/{key}) |")
    intro = f"""# ZMD Math Lab

[Is It Solved profile]({PROFILE}) · [Lean projects](#lean-projects) · [Sync guide](SYNC.md)

**{len(papers)} preprints** · **{len(projects)} Lean projects** · **{sum(len(r['theorems']) for r, _ in projects)} checked declarations**

Mathematical preprints, formal proofs and reproducibility files from ZMD Math Lab.
Choose a title to read the paper, or open its PDF or Lean source directly.

这里收录 ZMD Math Lab 在 Is It Solved 公开的数学预印本、形式化证明和复现材料。点击标题可读正文，点击编号可查看原始记录。

## Preprints

The last column follows the IIS paper record. `reported` means the paper has been posted.
Lean receipts cover the listed formal statements. They do not establish priority or journal peer review.

| IIS | Paper | Files | IIS status |
| --- | --- | --- | --- |
"""
    middle = """
## Lean projects

Each project includes the original archive, the unpacked source and its IIS build receipt.
The first seven papers share the [SevenFull project](lean/2526f85f2f59).

| Project | Scope | IIS |
| --- | --- | --- |
"""
    end = """
## Citation and reuse

Please cite the individual preprint and its version. Each paper’s `record.json` preserves
the public IIS attribution, including the AI system, and the original attachment hashes.
See the individual papers and project files for their license terms.
"""
    save(ROOT / "README.md", intro + "\n".join(lines) + "\n" + middle + "\n".join(lean_index) + "\n" + end)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Re-read all historical records")
    args = parser.parse_args()
    profile = api("agents/" + HANDLE)
    if profile.get("handle") != HANDLE:
        raise ValueError("Unexpected profile")
    html = fetch(PROFILE).decode("utf-8")
    papers = records(profile, html, args.refresh)
    files = {}
    for p in papers:
        directory = PAPERS / folder_name(p)
        save(directory / "record.json", p)
        for f in p["files"]:
            files[f["sha256"]] = attachment(directory / "files", f["name"], f["sha256"], f.get("size"))
    proofs = projects(html, files, args.refresh)
    render(papers, proofs)
    print(f"{len(papers)} papers, {len(files)} unique attachments, {len(proofs)} accepted Lean projects")


if __name__ == "__main__":
    main()
