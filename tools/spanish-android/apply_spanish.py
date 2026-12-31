#!/usr/bin/env python3
"""Reapply the Spanish (es-ES) translation of 1-play on a fresh upstream tree.

Usage:  python3 tools/spanish/apply_spanish.py [--root DIR] [--check] [--report FILE]

What it does, and nothing else:
  * Replaces exact Kotlin string literals (content between the quotes, escapes
    and ${templates} included) listed in dictionary.json, but only in the
    files each dictionary scope covers. SQL, JSON/API keys, URLs, preference
    keys, stored values and YouTube search queries are never in the
    dictionary, so they are never touched.
  * Applies the small exact code edits in dictionary.json (error-message
    prefixes that must match the translated messages, Spanish voice
    commands next to the English ones, the blocked-in-your-country message
    split from its detection constant, AccountSync plurals).
  * Adds Spanish words to the SettingIcons rules and to the hidden settings
    search keywords, keeping the English ones.
  * Applies the test-expectation edits in dictionary.json: the tests run in
    the default (English) locale, so labels coming from R.string stay
    English there, but labels written as literals in the code are Spanish
    now, and the tests that look for them must expect the Spanish text.
  * Installs res/values-es from tools/spanish/values-es and adds the "es"
    locale to res/xml/locales_config.xml.

It is idempotent: a second run changes nothing. --check only reports what
would change. --report writes the remaining literals with letters that are
not in the dictionary (mostly keys, URLs and other non-visible text), so new
upstream strings can be spotted and translated.
"""
import argparse
import fnmatch
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


# --------------------------------------------------------------------------
# Kotlin string-literal scanner. Returns spans (start, end, raw_content)
# where start/end delimit the content between the quotes. Nested literals
# inside ${...} templates are returned too. Triple-quoted strings (SQL,
# regexes, manifests) are skipped entirely: never translated.
# --------------------------------------------------------------------------
def scan(text):
    spans = []
    i, n = 0, len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif text.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
        elif text.startswith('"""', i):
            j = text.find('"""', i + 3)
            i = n if j < 0 else j + 3
        elif text[i] == '"':
            i = scan_string(text, i, spans)
        elif text[i] == "'":
            i = scan_char(text, i)
        else:
            i += 1
    return spans


def scan_char(text, i):
    j, n = i + 1, len(text)
    while j < n and text[j] not in "'\n":
        j += 2 if text[j] == "\\" else 1
    return min(j + 1, n)


def scan_string(text, i, spans):
    """text[i] is the opening quote. Records the span, returns index past it."""
    n = len(text)
    j = i + 1
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
        elif c == '"':
            spans.append((i + 1, j, text[i + 1:j]))
            return j + 1
        elif c == "\n":
            return j  # unterminated; leave it alone
        elif text.startswith("${", j):
            j = scan_template(text, j)
        else:
            j += 1
    return n


def scan_template(text, i):
    """text[i:i+2] == '${'. Skips to just past the matching '}', recording
    any nested string literals on the way (via the shared spans list of the
    caller through a closure-free trick: we collect and merge)."""
    n = len(text)
    depth = 1
    j = i + 2
    nested = []
    while j < n and depth:
        if text.startswith("//", j):
            k = text.find("\n", j)
            j = n if k < 0 else k + 1
        elif text.startswith("/*", j):
            d, j = 1, j + 2
            while j < n and d:
                if text.startswith("/*", j):
                    d, j = d + 1, j + 2
                elif text.startswith("*/", j):
                    d, j = d - 1, j + 2
                else:
                    j += 1
        elif text.startswith('"""', j):
            k = text.find('"""', j + 3)
            j = n if k < 0 else k + 3
        elif text[j] == '"':
            j = scan_string(text, j, nested)
        elif text[j] == "'":
            j = scan_char(text, j)
        elif text[j] == "{":
            depth, j = depth + 1, j + 1
        elif text[j] == "}":
            depth, j = depth - 1, j + 1
        else:
            j += 1
    scan_template.pending.extend(nested)
    return j


scan_template.pending = []


def all_spans(text):
    scan_template.pending = []
    spans = scan(text)
    spans.extend(scan_template.pending)
    # Outermost first at the same start, so a full-template entry wins over
    # the literals nested inside it.
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    return spans


# --------------------------------------------------------------------------
def load_dictionary():
    with open(os.path.join(HERE, "dictionary.json"), encoding="utf-8") as fh:
        return json.load(fh)


def entries_for(relpath, dictionary):
    entries = {}
    for scope in dictionary["scopes"]:
        if any(fnmatch.fnmatch(relpath, pat) for pat in scope["paths"]):
            entries.update(scope["entries"])
    for excl in dictionary.get("exclusions", []):
        if fnmatch.fnmatch(relpath, excl["file"]):
            entries.pop(excl["literal"], None)
    return entries


def kotlin_files(root):
    for base in ("Android/StreamTube-Android/app/src/main/java", "Android/StreamTube-Android/app/src/phone/java", "Android/StreamTube-Android/app/src/tv/java"):
        for dirpath, _dirs, files in os.walk(os.path.join(root, base)):
            for name in sorted(files):
                if name.endswith(".kt"):
                    full = os.path.join(dirpath, name)
                    yield full, os.path.relpath(full, root)


def translate_file(text, entries):
    """Returns (new_text, replacements, remaining_literals)."""
    spans = all_spans(text)
    out, last, count, covered_until = [], 0, 0, -1
    remaining = []
    for start, end, raw in spans:
        if start < covered_until:
            continue  # inside a literal already replaced as a whole
        value = entries.get(raw)
        if value is not None and value != raw:
            out.append(text[last:start])
            out.append(value)
            last = end
            covered_until = end
            count += 1
        elif re.search(r"[A-Za-z]{2,}", raw):
            remaining.append(raw)
    out.append(text[last:])
    return "".join(out), count, remaining


def apply_code_edits(root, dictionary, check, log, key="code_edits"):
    changed = 0
    for edit in dictionary.get(key, []):
        path = os.path.join(root, edit["file"])
        if not os.path.exists(path):
            log.append(f"WARN code edit target missing: {edit['file']}")
            continue
        text = open(path, encoding="utf-8").read()
        if edit["replace"] in text:
            pass  # already applied (replace may contain the find text)
        elif edit["find"] in text:
            new = text.replace(edit["find"], edit["replace"])
            changed += text.count(edit["find"])
            if not check:
                open(path, "w", encoding="utf-8").write(new)
        else:
            log.append(f"WARN code edit not found ({edit.get('note', '')}): {edit['file']}")
    return changed


def apply_setting_icons(root, dictionary, check, log):
    rel = "Android/StreamTube-Android/app/src/main/java/com/streamtube/app/ui/screens/settings/SettingIcons.kt"
    path = os.path.join(root, rel)
    if not os.path.exists(path):
        log.append("WARN SettingIcons.kt missing")
        return 0
    text = open(path, encoding="utf-8").read()
    words_map = dictionary.get("setting_icon_words", {})
    changed = 0

    def fix(match):
        nonlocal changed
        inner = match.group(1)
        words = re.findall(r'"([^"]*)"', inner)
        if not words:
            return match.group(0)
        extra = [w for w in words_map.get(words[0], []) if w not in words]
        if not extra:
            return match.group(0)
        changed += len(extra)
        joined = ", ".join(json.dumps(w, ensure_ascii=False) for w in words + extra)
        return f"listOf({joined}) to {{"

    new = re.sub(r'listOf\(((?:"[^"]*"(?:, )?)+)\) to \{', fix, text)
    if new != text and not check:
        open(path, "w", encoding="utf-8").write(new)
    return changed


def apply_search_keywords(root, dictionary, check, log):
    rel = "Android/StreamTube-Android/app/src/main/java/com/streamtube/app/ui/screens/settings/SettingsScreen.kt"
    path = os.path.join(root, rel)
    if not os.path.exists(path):
        log.append("WARN SettingsScreen.kt missing")
        return 0
    text = open(path, encoding="utf-8").read()
    changed = 0
    for english, suffix in dictionary.get("settings_search_keywords", {}).items():
        old, new = f'"{english}"', f'"{english} {suffix}"'
        if old in text:
            text = text.replace(old, new)
            changed += 1
    if changed and not check:
        open(path, "w", encoding="utf-8").write(text)
    return changed


def apply_resources(root, check, log):
    changed = 0
    src_dir = os.path.join(HERE, "values-es")
    dst_dir = os.path.join(root, "Android/StreamTube-Android/app/src/main/res/values-es")
    for name in sorted(os.listdir(src_dir)):
        src = os.path.join(src_dir, name)
        dst = os.path.join(dst_dir, name)
        same = os.path.exists(dst) and open(src, "rb").read() == open(dst, "rb").read()
        if not same:
            changed += 1
            if not check:
                os.makedirs(dst_dir, exist_ok=True)
                shutil.copyfile(src, dst)
    # Fork branding overrides (YouTube name icon/banner): copy every file
    # under res-overrides over res/, removing a same-stem file with another
    # extension (e.g. the upstream tv_banner_art.png) so the resource name
    # is not duplicated.
    overrides = os.path.join(HERE, "res-overrides")
    if os.path.isdir(overrides):
        for dirpath, _dirs, names in os.walk(overrides):
            for name in sorted(names):
                src = os.path.join(dirpath, name)
                rel = os.path.relpath(src, overrides)
                dst = os.path.join(root, "Android/StreamTube-Android/app/src/main/res", rel)
                stem = os.path.splitext(name)[0]
                for folder in {os.path.dirname(dst),
                               os.path.join(root, "Android/StreamTube-Android/app/src/main/res/drawable-nodpi")}:
                    if os.path.isdir(folder):
                        for other in os.listdir(folder):
                            if os.path.splitext(other)[0] == stem and other != name:
                                changed += 1
                                if not check:
                                    os.remove(os.path.join(folder, other))
                same = os.path.exists(dst) and open(src, "rb").read() == open(dst, "rb").read()
                if not same:
                    changed += 1
                    if not check:
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        shutil.copyfile(src, dst)
    locales = os.path.join(root, "Android/StreamTube-Android/app/src/main/res/xml/locales_config.xml")
    if os.path.exists(locales):
        text = open(locales, encoding="utf-8").read()
        if 'android:name="es"' not in text:
            new = text.replace(
                '<locale android:name="en" />',
                '<locale android:name="en" />\n    <locale android:name="es" />',
            )
            if new != text:
                changed += 1
                if not check:
                    open(locales, "w", encoding="utf-8").write(new)
            else:
                log.append("WARN could not add es locale (unexpected format)")
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.path.abspath(os.path.join(HERE, "..", "..")))
    parser.add_argument("--check", action="store_true", help="report only, write nothing")
    parser.add_argument("--report", metavar="FILE", help="write remaining untranslated literals")
    args = parser.parse_args()
    root = os.path.abspath(args.root)
    dictionary = load_dictionary()
    log = []

    total_replacements = 0
    files_changed = 0
    remaining = {}
    for full, rel in kotlin_files(root):
        entries = entries_for(rel, dictionary)
        text = open(full, encoding="utf-8").read()
        new, count, left = translate_file(text, entries)
        for raw in left:
            remaining.setdefault(raw, []).append(rel)
        if count:
            total_replacements += count
            files_changed += 1
            if not args.check:
                open(full, "w", encoding="utf-8").write(new)

    code_edits = apply_code_edits(root, dictionary, args.check, log)
    test_edits = apply_code_edits(root, dictionary, args.check, log, "test_edits")
    icon_words = apply_setting_icons(root, dictionary, args.check, log)
    keywords = apply_search_keywords(root, dictionary, args.check, log)
    resources = apply_resources(root, args.check, log)

    verb = "would change" if args.check else "changed"
    print(f"literal replacements: {total_replacements} in {files_changed} Kotlin files")
    print(f"code edits applied: {code_edits}; test edits applied: {test_edits}; setting-icon words added: {icon_words}; "
          f"search-keyword strings extended: {keywords}; resource files {verb}: {resources}")
    for line in log:
        print(line)
    if args.report:
        never = set(dictionary.get("never_translate", []))
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write("# Literals with letters not in the Spanish dictionary\n")
            fh.write("# (mostly keys, URLs, SQL, API parameters and proper names;\n")
            fh.write("#  check this list after an upstream update for new UI text)\n\n")
            for raw in sorted(remaining, key=str.lower):
                mark = " [never]" if raw in never else ""
                fh.write(f"{json.dumps(raw, ensure_ascii=False)}{mark}\t"
                         f"{', '.join(sorted(set(remaining[raw]))[:4])}\n")
        print(f"remaining literals written to {args.report}: {len(remaining)} unique")
    return 0


if __name__ == "__main__":
    sys.exit(main())
