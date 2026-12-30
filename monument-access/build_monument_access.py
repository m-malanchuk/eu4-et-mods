"""Generate Extended Timeline monument overrides for culture, tag, and religion requirements."""
from decimal import Decimal
import os
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

os.chdir(Path(__file__).resolve().parent)


STEAM = Path.home() / ".steam/steam/steamapps"
PROJECTS = "common/great_projects"
ET = STEAM / "workshop/content/236850/217416366" / PROJECTS
GME = STEAM / "workshop/content/236850/2469419235" / PROJECTS
MOD = Path("et_monument_access")
TOKEN = re.compile(r'#[^\n]*|"(?:\\.|[^"\\])*"|[{}]|[=<>]+|[^\s{}=<>#"]+')
RESTRICTIONS = {
    "culture", "culture_group", "primary_culture", "accepted_culture",
    "has_accepted_culture", "has_primary_culture", "is_primary_culture",
    "province_is_or_accepts_culture", "owner_culture", "owner_culture_group",
    "has_owner_accepted_culture", "has_owner_culture",
    "province_is_owner_culture_or_owner_has_cultural_union",
    "tag", "was_tag", "original_tag",
}
RELIGION_RESTRICTIONS = {
    "religion", "religion_group", "secondary_religion", "has_harmonized_with",
    "has_owner_religion", "has_owner_religion_or_secularism",
    "province_is_buddhist_or_accepts_buddhism",
    "province_is_or_accepts_religion", "province_is_or_accepts_religion_group",
}

RELIGIOUS_MODIFIERS = {
    "monthly_piety_accelerator": "uses_piety",
    "yearly_karma_decay": "uses_karma",
    "church_power_modifier": "uses_church_power",
    "monthly_fervor_increase": "fervor",
    "papal_influence": "papacy",
    "yearly_patriarch_authority": "has_patriarchs",
    "yearly_doom_reduction": "doom",
    "yearly_authority": "authority",
    "yearly_harmony": "uses_harmony",
}

def end_of_block(tokens, start):
    depth = 1
    for i in range(start + 1, len(tokens)):
        depth += (tokens[i][0] == "{") - (tokens[i][0] == "}")
        if depth == 0:
            return i
    raise ValueError("Unclosed block")

def assignments(tokens, start, stop):
    i = start
    while i + 2 < stop:
        if tokens[i + 1][0] not in ("=", ">", "<", ">=", "<="):
            i += 1
            continue
        value = i + 2
        end = end_of_block(tokens, value) if tokens[value][0] == "{" else value
        yield i, value, end
        i = end + 1

def prune(tokens, lo, hi, restrictions):
    deletions, kept = [], 0
    for key, value, end in assignments(tokens, lo, hi):
        name = tokens[key][0]
        fixed_owner = name == "owned_by" and re.fullmatch(r"[A-Z][A-Z0-9]{2}", tokens[value][0])
        if name in restrictions or fixed_owner:
            deletions.append((tokens[key].start(), tokens[end].end()))
            continue
        if tokens[value][0] == "{":
            inner, remaining = prune(tokens, value + 1, end, restrictions)
            if inner and not remaining:
                deletions.append((tokens[key].start(), tokens[end].end()))
                continue
            deletions.extend(inner)
        if name != "tooltip":
            kept += 1
    return deletions, kept

def mechanic_religions():
    religions = {mechanic: set() for mechanic in RELIGIOUS_MODIFIERS.values()}
    for file in sorted((ET.parent / "religions").glob("*.txt")):
        tokens = [m for m in TOKEN.finditer(file.read_text(encoding="latin-1"))
                  if not m[0].startswith("#")]
        for _, group, group_end in assignments(tokens, 0, len(tokens)):
            if tokens[group][0] != "{":
                continue
            for key, religion, religion_end in assignments(tokens, group + 1, group_end):
                if tokens[religion][0] != "{":
                    continue
                for field, value, _ in assignments(tokens, religion + 1, religion_end):
                    mechanic = tokens[field][0]
                    if mechanic in religions and tokens[value][0] in ("yes", "{"):
                        religions[mechanic].add(tokens[key][0])
    return religions

def split_religious_modifiers(source, tokens, start, stop, religions):
    changes = []
    for key, value, end in assignments(tokens, start + 1, stop):
        kind = tokens[key][0]
        if kind not in {"country_modifiers", "conditional_modifier"} or tokens[value][0] != "{":
            continue
        modifiers, modifier_end = value, end
        extra_condition = ""
        if kind == "conditional_modifier":
            fields = {tokens[k][0]: (v, e) for k, v, e in assignments(tokens, value + 1, end)}
            if "trigger" in fields:
                lo, hi = fields["trigger"]
                ranges, remaining = prune(tokens, lo + 1, hi, RESTRICTIONS)
                first, last = tokens[lo].end(), tokens[hi].start()
                extra_condition = source[first:last]
                for left, right in sorted(ranges, reverse=True):
                    extra_condition = extra_condition[:left-first] + extra_condition[right-first:]
                if (ranges and not remaining) or [t[0] for t in tokens[lo + 1:hi]] == ["always", "=", "yes"]:
                    extra_condition = ""
                    changes.append((first, last, " "))
                else:
                    changes.extend((left, right, "") for left, right in ranges)
            if "modifier" not in fields:
                continue
            modifiers, modifier_end = fields["modifier"]
        native = {}
        for field, literal, last in assignments(tokens, modifiers + 1, modifier_end):
            name = tokens[field][0]
            if name in RELIGIOUS_MODIFIERS:
                native[name] = Decimal(tokens[literal][0])
                changes.append((tokens[field].start(), tokens[last].end(), ""))
        if not native:
            continue
        additions = []
        for name, amount in native.items():
            faiths = religions[RELIGIOUS_MODIFIERS[name]]
            if not faiths:
                continue
            tests = " ".join(f"religion = {faith}" for faith in sorted(faiths))
            additions.append(
                "\n\t\tconditional_modifier = {"
                f"\n\t\t\ttrigger = {{ {extra_condition.strip()} owner = {{ OR = {{ {tests} }} }} }}"
                f"\n\t\t\tmodifier = {{ {name} = {amount} }}"
                "\n\t\t}"
            )
        insert = tokens[end].end()
        changes.append((insert, insert, "".join(additions)))
    return changes

religions = mechanic_religions()

out = MOD / PROJECTS
out.mkdir(parents=True, exist_ok=True)
total = changed = 0
assert GME.is_dir(), "Great Monuments Expanded is required for this build"
for file in sorted({p.name: p for folder in (GME, ET) for p in folder.glob("*.txt")}.values()):
    source = file.read_bytes().decode("latin-1")
    tokens = [match for match in TOKEN.finditer(source) if not match[0].startswith("#")]
    changes = []
    for _, value, end in assignments(tokens, 0, len(tokens)):
        if tokens[value][0] != "{":
            continue
        fields = list(assignments(tokens, value + 1, end))
        if not any(tokens[k][0] == "type" and tokens[v][0] == "monument" for k,v,_ in fields):
            continue
        total += 1
        project_changes = []
        for key, start, stop in fields:
            if tokens[key][0].endswith("_trigger") and tokens[start][0] == "{":
                if tokens[key][0] in {"build_trigger", "can_upgrade_trigger", "can_use_modifiers_trigger"}:
                    if [t[0] for t in tokens[start + 1:stop]] != []:
                        project_changes.append((tokens[start].end(), tokens[stop].start(), " "))
                else:
                    ranges, _ = prune(tokens, start + 1, stop, RESTRICTIONS | RELIGION_RESTRICTIONS)
                    project_changes.extend((a, b, "") for a, b in ranges)
        for key, start, stop in fields:
            if re.fullmatch(r"tier_\d+", tokens[key][0]) and tokens[start][0] == "{":
                changes.extend(split_religious_modifiers(source, tokens, start, stop, religions))
        if project_changes:
            changed += 1
            changes.extend(project_changes)
    if changes or file.name == "01_monuments.txt":
        for start, end, replacement in sorted(changes, reverse=True):
            source = source[:start] + replacement + source[end:]
        (out / file.name).write_bytes(source.encode("latin-1"))

def write_colonial_bonuses():
    """Give the overlord the country bonuses of each active colonial monument."""
    vanilla = STEAM / "common/Europa Universalis IV" / PROJECTS
    projects = {}
    for folder in (vanilla, GME, ET, out):
        for file in sorted(folder.glob("*.txt")):
            projects[file.name] = file

    definitions = {}
    for file in sorted(projects.values()):
        source = file.read_bytes().decode("latin-1")
        tokens = [match for match in TOKEN.finditer(source) if not match[0].startswith("#")]
        for key, start, stop in assignments(tokens, 0, len(tokens)):
            if tokens[start][0] != "{":
                continue
            fields = list(assignments(tokens, start + 1, stop))
            if any(tokens[k][0] == "type" and tokens[v][0] == "monument" for k, v, _ in fields):
                definitions[tokens[key][0]] = (source, tokens, fields)

    modifiers = []
    labels = ["l_english:"]
    for project, (source, tokens, fields) in sorted(definitions.items()):
        def body(start, stop):
            return source[tokens[start].end():tokens[stop].start()].strip()

        settings = {tokens[k][0]: tokens[v][0] for k, v, _ in fields}
        location = settings.get("start", "")
        fixed = location.isdigit() and settings.get("can_be_moved") == "no"

        tiers = sorted(
            int(match[1]) for key, _, _ in fields
            if (match := re.fullmatch(r"tier_([1-9]\d*)", tokens[key][0]))
        )
        next_tier = dict(zip(tiers, tiers[1:]))

        for key, start, stop in fields:
            tier_match = re.fullmatch(r"tier_([1-9]\d*)", tokens[key][0])
            if not tier_match:
                continue
            tier = int(tier_match[1])
            bonuses = []
            for field, value, end in assignments(tokens, start + 1, stop):
                kind = tokens[field][0]
                if kind == "country_modifiers":
                    bonuses.append(("", body(value, end)))
                elif kind == "conditional_modifier":
                    parts = {tokens[k][0]: body(v, e) for k, v, e in assignments(tokens, value + 1, end)}
                    condition = parts.get("trigger", "")
                    # A top-level owner condition describes the beneficiary.
                    condition_tokens = [
                        match for match in TOKEN.finditer(condition)
                        if not match[0].startswith("#")
                    ]
                    owner_checks = [
                        condition_tokens[k] for k, v, _ in
                        assignments(condition_tokens, 0, len(condition_tokens))
                        if condition_tokens[k][0] == "owner" and condition_tokens[v][0] == "{"
                    ]
                    for check in reversed(owner_checks):
                        condition = condition[:check.start()] + "ROOT" + condition[check.end():]
                    bonuses.append((condition, parts.get("modifier", "")))
            for index, (condition, effect) in enumerate(bonuses):
                if not any(not match[0].startswith("#") for match in TOKEN.finditer(effect)):
                    continue
                modifier = f"malanchuk_colonial_monument_{project}_{tier}_{index}"
                upper_bound = ""
                if tier in next_tier:
                    upper_bound = f"NOT = {{ has_great_project = {{ type = {project} tier = {next_tier[tier]} }} }}"
                province_checks = f"""
            has_great_project = {{ type = {project} tier = {tier} }}
            {upper_bound}
            {condition}"""
                if fixed:
                    trigger = f"""{location} = {{
            owner = {{ is_colonial_nation_of = ROOT }}
            {province_checks.strip()}
        }}"""
                else:
                    trigger = f"""any_subject_country = {{
            is_colonial_nation_of = ROOT
            any_owned_province = {{ {province_checks.strip()} }}
        }}"""
                modifiers.append(f"""
{modifier} = {{
    potential = {{ ai = no any_subject_country = {{ is_colonial_nation_of = ROOT }} }}
    trigger = {{ {trigger} }}
    {effect}
}}
""")
                title = project.replace("_", " ").title()
                labels.append(f' {modifier}:0 "Colonial Monument: {title} ({tier})"')
    target = MOD / "common/triggered_modifiers"
    target.mkdir(parents=True, exist_ok=True)
    (target / "malanchuk_colonial_monuments.txt").write_bytes("".join(modifiers).encode("latin-1"))
    localisation = MOD / "localisation"
    localisation.mkdir(exist_ok=True)
    (localisation / "malanchuk_colonial_monuments_l_english.yml").write_text(
        "\n".join(labels) + "\n", encoding="utf-8-sig"
    )
    print(f"Colonial modifiers: {len(modifiers)} across {len(definitions)} monument definitions")


write_colonial_bonuses()

descriptor = 'name="Malanchuk | ET: Monument Access"\nversion="0.13"\nsupported_version="v1.37.5.0"\ndependencies={ "Extended Timeline" "Great Monuments Expanded" }\n'
descriptor = descriptor.rstrip() + '\ntags={ "Gameplay" }\npicture="thumbnail.png"\n'
(MOD / "descriptor.mod").write_text(descriptor)
external = Path(f"{MOD}.mod")
external.write_text(descriptor + f'path="mod/{MOD}"\n')
with ZipFile("monument-access.zip", "w", ZIP_DEFLATED) as archive:
    for file in [external, *sorted(MOD.rglob("*"))]:
        if file.is_file():
            archive.write(file)
print(f"Monuments scanned: {total}; monuments changed: {changed}")
