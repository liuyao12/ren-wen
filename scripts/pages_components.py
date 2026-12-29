"""Compose a Pages release from the current corpus and independently pinned public files."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import urlopen

SOURCE = "liuyao12/chinese-biographical-repository"
SITE = "https://liuyao12.github.io/ren-wen/"
LULI = "data/qing-luli.json"
LULI_BOOKS = {"jc", "dg1822", "jz", "sx1862", "sx1875", "jn1783", "jn1879", "jn1885", "cd1802",
              "dg1835c", "xf1859c", "tz1865h", "tz1868h", "tz1871h", "gx1876h", "gx1877u",
              "gx1880n", "gx1883h", "gx1886u", "gx1895h",
              "xf1856", "hjx1820", "gz1849", "gd1897", "bg1850", "mj1861", "dw1835", "jq1802", "dc1844", "shx1651", "kx1682", "yz1735", "gdw1861", "jq1816", "dg1822nlc", "jq1819", "yn1889", "gx1890h", "dg1835h", "dg1844h", "gx1889h", "bq1881",
              "gd1849", "gd1894", "gd1903", "dg1832", "dg1840", "gd1873", "gd1898", "sd1651", "hxb1789", "tgjn"}
UI = re.compile(r"(?:[\w-]+\.html|assets/(?:[\w-]+/)*[\w.-]+\.(?:js|css))", re.ASCII)


def revision(value):
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("Use the exact CBR commit")
    return value


def selection(scope, paths):
    if scope == "ui":
        names = set(paths.split())
        if not names or not all(UI.fullmatch(name) for name in names):
            raise ValueError("Select root HTML or asset JS/CSS files explicitly")
        return names
    if paths.strip() or scope not in ("full", "luli"):
        raise ValueError("Only UI releases accept paths")
    return {LULI} if scope == "luli" else set()


def live():
    with urlopen(SITE + "deployment.json?check=" + str(time.time_ns()), timeout=45) as response:
        stamp = json.load(response)
    if (stamp["sourceRepository"] != SOURCE or stamp["deploymentRepository"] != "liuyao12/ren-wen"
            or LULI not in stamp["files"]):
        raise ValueError("Unexpected live site")
    return stamp


def source_file(commit, name):
    url = f"https://raw.githubusercontent.com/{SOURCE}/{revision(commit)}/{name}"
    for attempt in range(4):
        try:
            with urlopen(url, timeout=90) as response:
                return response.read()
        except HTTPError as error:
            if error.code not in (502, 503, 504) or attempt == 3:
                raise
            error.close()
            time.sleep(3 * 2**attempt)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def corpus_hash(site):
    """Cover nested data too, including chapters and profiles outside the file manifest."""
    result = hashlib.sha256()
    for path in sorted((site / "data").rglob("*")):
        name = path.relative_to(site).as_posix()
        if name != LULI and path.is_file():
            result.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return result.hexdigest()


def compose(site, stamp, previous, scope, selected, target, fetch=source_file):
    """The fresh staging tree is always built from the full corpus commit."""
    base = revision(stamp["commit"])
    target = revision(target)
    if scope != "full" and base != previous.get("baseCommit", previous["commit"]):
        raise ValueError("Wrong live corpus revision")
    hashes = stamp["files"]
    old = previous["files"]
    pins = {}
    for name, pin in previous.get("componentSources", {}).items():
        if name != LULI and not UI.fullmatch(name):
            raise ValueError("Invalid component path")
        if name in selected or hashes.get(name) == old[name]:
            continue
        if hashes.get(name) != pin["baseHash"]:
            raise ValueError(f"Reconcile {name} with its independently published revision first")
        data = fetch(pin["commit"], name)
        if digest(data) != old[name]:
            raise ValueError(f"Changed pinned file {name}")
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        hashes[name] = old[name]
        pins[name] = pin
    if scope != "full":
        drift = {p for p in set(hashes) | set(old) if hashes.get(p) != old.get(p)} - selected
        if drift:
            raise ValueError(f"Unrequested changes in reconstructed site: {sorted(drift)}")
    for name in sorted(selected):
        path = site / name
        if path.is_symlink() or not path.resolve().is_relative_to(site.resolve()):
            raise ValueError("Selected path is not a regular site file")
        data = fetch(target, name)
        if name == LULI:
            rows = json.loads(data)
            if not rows or not isinstance(rows, list) or any(
                    r.get("book_id") not in LULI_BOOKS or not r.get("person_id")
                    or not r.get("name") or not r.get("id") for r in rows):
                raise ValueError("Unexpected Lüli export")
        if hashes.get(name) != digest(data):
            pins[name] = {"commit": target, "baseHash": hashes.get(name)}
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            hashes[name] = digest(data)
    corpus = corpus_hash(site)
    if scope != "full" and previous.get("corpusHash", corpus) != corpus:
        raise ValueError("Unrequested change to nested corpus data")
    stamp.update(commit=target, baseCommit=base, componentSources=pins, scope=scope, corpusHash=corpus)
    return stamp


def test_index(site, target):
    # Run the source's public-field and search tests against the actual staged UI and data.
    work = Path("build/luli-check")
    (work / "tests").mkdir(exist_ok=True, parents=True)
    (work / "package.json").write_text('{"type":"module"}')
    for name in ["data", "assets"]:
        (work / name).symlink_to((site / name).resolve(), target_is_directory=True)
    test = "tests/qing-luli.test.mjs"
    (work / test).write_bytes(source_file(target, test))
    subprocess.run(["node", "--test", test], cwd=work, check=True)


def main(mode):
    folder = Path(os.environ["RUNNER_TEMP"])
    snapshot = folder / "published.json"
    scope = os.environ.get("RELEASE_SCOPE") or "full"
    target = os.environ.get("REQUESTED_SOURCE", "")
    selected = selection(scope, os.environ.get("UI_FILES", ""))
    if mode == "snapshot":
        if os.environ.get("RECOVERY_RUN") and os.environ.get("VERIFY_ONLY") == "true":
            raise ValueError("Recovery requires a previously verified site")
        if scope != "full":
            revision(target)
            if os.environ.get("RECOVERY_RUN"):
                raise ValueError("Recovery requires a complete release")
        current = live()
        snapshot.write_text(json.dumps(current))
        base = revision(current.get("baseCommit", current["commit"]))
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"base={base}", file=out)
        return
    previous = json.loads(snapshot.read_text())
    if mode == "guard":
        if live() != previous:
            raise SystemExit("Live release changed during staging. Rebuild on the new base.")
        return
    site = Path("_site")
    manifest = site / "deployment.json"
    stamp = json.loads(manifest.read_text())
    if mode == "verify":
        for attempt in range(15):
            if live() == stamp:
                for name in selected:
                    with urlopen(SITE + name + "?check=" + str(time.time_ns()), timeout=60) as response:
                        if digest(response.read()) != stamp["files"][name]:
                            break
                else:
                    return
            time.sleep(8)
        raise SystemExit("The published files do not match the staged release")
    if mode != "stage":
        raise ValueError(mode)
    compose(site, stamp, previous, scope, selected, target if selected else stamp["commit"])
    for name in selected:
        if name.endswith(".js"):
            subprocess.run(["node", "--check", str(site / name)], check=True)
    if scope == "luli":
        test_index(site, target)
    manifest.write_text(json.dumps(stamp, ensure_ascii=False, indent=2) + "\n")
    print("Base", stamp["baseCommit"], "scope", scope, "selected files", sorted(selected))


if __name__ == "__main__":
    main(sys.argv[1])
