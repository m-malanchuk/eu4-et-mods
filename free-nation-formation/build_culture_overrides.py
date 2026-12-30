"""Remove country culture gates from ET country formation decisions."""
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
MOD = ROOT / "et_no_endgame_tags"
STEAM = Path.home() / ".local/share/Steam/steamapps"
TOKEN = re.compile(r'#[^\r\n]*|"(?:\\.|[^"\\])*"|[{}=<>]|[^\s{}=<>#"]+')
CULTURE = {"primary_culture", "culture_group", "culture", "accepted_culture",
           "has_accepted_culture", "has_primary_culture", "is_primary_culture"}
LOGIC = {"and", "or", "not", "nor", "nand", "root", "trigger"}


def parse(tokens, i=0):
    nodes = []
    while i < len(tokens) and tokens[i][0] != "}":
        if i + 2 >= len(tokens) or tokens[i + 1][0] != "=":
            i += 1
            continue
        key = tokens[i]
        value = tokens[i + 2]
        i += 3
        children = None
        if value[0] == "{":
            children, i = parse(tokens, i)
            end = tokens[i].end()
            i += 1
        else:
            end = value.end()
        nodes.append((key[0], value[0], children, key.start(), end))
    return nodes, i


def changes(node):
    key, _, children, start, end = node
    key = key.lower()
    if key in CULTURE:
        return [(start, end)]
    if not children or key not in LOGIC:
        return []
    edits = [edit for child in children for edit in changes(child)]
    if key != "trigger" and all((child[3], child[4]) in edits for child in children):
        return [(start, end)]
    return edits


def creates_country(nodes):
    return any(key == "change_tag" or (children and creates_country(children))
               for key, _, children, _, _ in nodes)


def transform(source):
    tokens = [m for m in TOKEN.finditer(source) if not m[0].startswith("#")]
    tree, _ = parse(tokens)
    edits = []
    count = 0
    for key, _, decisions, _, _ in tree:
        if key != "country_decisions" or not decisions:
            continue
        for name, _, sections, _, _ in decisions:
            if not sections or re.search(r'diplomat|inherit', name, re.I):
                continue
            effect = next((body for key, _, body, _, _ in sections if key == "effect"), None)
            if not effect or not creates_country(effect):
                continue
            # A diplomatic formation may be named without a diplomatic suffix.
            if re.search(r'\b(?:senior_union_with|junior_union_with)\s*=', source[sections[0][3]:sections[-1][4]]) and re.search(r'\binherit\s*=', source[sections[0][3]:sections[-1][4]]):
                continue
            removed = [edit for key, _, body, _, _ in sections
                       if key in {"potential", "allow"} and body
                       for child in body for edit in changes(child)]
            if removed:
                edits.extend(removed)
                count += 1
    for start, end in sorted(edits, reverse=True):
        source = source[:start] + source[end:]
    return source, count


def required_provinces(nodes):
    for key, value, children, _, _ in nodes:
        if key in {"owns", "owns_core_province"} and value.isdigit():
            yield value
        elif key.lower() in {"and", "or"} and children:
            yield from required_provinces(children)


def add_visibility(source):
    tokens = [m for m in TOKEN.finditer(source) if not m[0].startswith("#")]
    tree, _ = parse(tokens)
    edits = []
    for key, _, decisions, _, _ in tree:
        if key != "country_decisions" or not decisions:
            continue
        for name, _, sections, _, _ in decisions:
            if not sections or re.search(r'diplomat|inherit', name, re.I):
                continue
            fields = {section[0]: section for section in sections}
            if not all(key in fields for key in ("potential", "allow", "effect")):
                continue
            if not fields["effect"][2] or not creates_country(fields["effect"][2]):
                continue
            if not fields["allow"][2] or not fields["potential"][2]:
                continue
            potential = fields["potential"]
            if "Original conditions for the AI" in source[potential[3]:potential[4]]:
                continue
            if list(required_provinces(potential[2])):
                continue
            allow_text = source[fields["allow"][3]:fields["allow"][4]]
            effect_text = source[fields["effect"][3]:fields["effect"][4]]
            if re.search(r"\b(?:senior_union_with|junior_union_with)\s*=", allow_text) and re.search(r"\binherit\s*=", effect_text):
                continue
            provinces = sorted(set(required_provinces(fields["allow"][2])), key=int)
            if not provinces:
                continue
            start = potential[2][0][3]
            indent = source[source.rfind("\n", 0, start) + 1:start]
            if indent.strip():
                indent = ""
            newline = "\r\n" if "\r\n" in source else "\n"
            entries = ["OR = {", "\tai = yes"]
            entries.extend(f"\towns = {province}" for province in provinces)
            entries.append("}")
            edits.append((start, (newline + indent).join(entries) + newline + indent))
    for start, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[start:]
    return source, len(edits)


def main():
    mod_decisions = MOD / "decisions"
    sources = {}
    for folder in (STEAM / "common/Europa Universalis IV/decisions",
                   STEAM / "workshop/content/236850/217416366/decisions", mod_decisions):
        if not folder.is_dir():
            raise SystemExit(f"Missing decision folder: {folder}")
        sources.update({p.name: p for p in folder.glob("*.txt")})
    local_names = {path.name for path in mod_decisions.glob("*.txt")}
    total = visible = 0
    for name, path in sorted(sources.items()):
        source = path.read_bytes().decode("latin-1")
        updated, count = transform(source)
        gated = 0
        if count or name in local_names:
            updated, gated = add_visibility(updated)
        if count or gated:
            (mod_decisions / name).write_bytes(updated.encode("latin-1"))
            total += count
            visible += gated
    launcher = ROOT / f"{MOD.name}.mod"
    for path in (MOD / "descriptor.mod", launcher):
        text = path.read_text()
        path.write_text(re.sub(r'(?m)^version="[^"]+"', 'version="1.4.6"', text))
    with ZipFile(ROOT / "free-nation-formation.zip", "w", ZIP_DEFLATED) as archive:
        for path in (launcher, *sorted(MOD.rglob("*"))):
            if path.is_file():
                archive.write(path, path.relative_to(ROOT))
    print(f"Removed country culture conditions from {total} decisions. Added visibility gates to {visible} decisions.")


if __name__ == "__main__":
    main()
