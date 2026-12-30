"""Generate the bulk construction submod from an installed Extended Timeline."""
import os
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

os.chdir(Path(__file__).resolve().parent)


ET = Path.home() / ".steam/steam/steamapps/workshop/content/236850/217416366"
MOD = "et_bulk_construction"
PREFIX = "malanchuk_bulk"
PRIORITIES = {
    "local_production_efficiency": ("base_production", "Production development"),
    "local_manpower_modifier": ("base_manpower", "Manpower development"),
    "local_regiment_recruit_speed": ("base_manpower", "Manpower development"),
    "province_trade_power_modifier": ("development", "Total development (trade power estimate)"),
    "local_tax_modifier": ("base_tax", "Tax development"),
}

def write(path, content, encoding="utf-8"):
    file = Path(MOD) / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding=encoding)

def blocks(text, key):
    pattern = rf"(?m)^{key}\s*=\s*\{{"
    for match in re.finditer(pattern, text):
        depth = 1
        for token in re.finditer(r'"[^"]*"|[{}]', text[match.end():]):
            depth += (token[0] == "{") - (token[0] == "}")
            if depth == 0:
                yield text[match.end():match.end() + token.start()]
                break

def read(path):
    return re.sub(r"(?m)#.*", "", (ET / path).read_text(errors="replace"))

definitions = read("common/buildings/00_buildings.txt")
tech = {branch: list(blocks(read(f"common/technologies/{branch}.txt"), "technology"))
        for branch in ("adm", "dip", "mil")}
building_defs = {key: next(blocks(definitions, key))
                 for key in re.findall(r"(?m)^(\w+)\s*=\s*\{", definitions)}
unlocks = {}
for branch, entries in tech.items():
    for level, entry in enumerate(entries):
        for key in re.findall(r"(?m)^\s*(\w+)\s*=\s*yes\b", entry):
            if key in building_defs:
                unlocks.setdefault(key, (branch, level))
manufactories = {key for key, body in building_defs.items()
                 if re.search(r"(?m)^\s*manufactory\s*=\s*\{", body)}
predecessors = {key: match[1] for key, body in building_defs.items()
                if (match := re.search(r"\bmake_obsolete\s*=\s*(\w+)", body))}
ordered = sorted(unlocks, key=lambda key: (unlocks[key][1], key))
building_names = {}
vanilla_loc = Path.home() / ".steam/steam/steamapps/common/Europa Universalis IV/localisation"
for folder in (vanilla_loc, ET / "localisation"):
    for file in sorted(folder.rglob("*_l_english.yml")):
        text = file.read_text(encoding="utf-8-sig", errors="replace")
        building_names.update(re.findall(r'^\s*building_(\w+):[0-9]*\s+"([^"\n]+)"', text, re.M))

events, effects, menu_options = [], [], []
loc = {
    "malanchuk_bulk_cancel": "Cancel",
    "malanchuk_bulk_open_title": "Bulk Construction",
    "malanchuk_bulk_open_desc": "Opens the bulk construction event.",
    "malanchuk_bulk_menu_title": "Bulk Construction",
    "malanchuk_bulk_menu_desc": "Choose a building. The next screen shows how many you can afford and queue.",
    "malanchuk_bulk_next": "Next page",
    "malanchuk_bulk_previous": "Previous page",
    "malanchuk_bulk_hidden_title": "Construction order",
    "malanchuk_bulk_hidden_desc": "Process a bulk construction order.",
    "malanchuk_bulk_hidden_option": "Continue",
}

def ancestors(building):
    result = []
    while building in predecessors and predecessors[building] not in result:
        building = predecessors[building]
        result.append(building)
    return result

def block_contents(body, key):
    # Building properties are indented one level in the source.
    dedented = "\n".join(line[1:] if line.startswith("\t") else line for line in body.splitlines())
    return next(blocks(dedented, key), "")

for index, building in enumerate(ordered, 1):
    block = building_defs[building]
    metric, description = next(
        (priority for key, priority in PRIORITIES.items() if re.search(rf"\b{key}\s*=", block)),
        ("development", "Total development"),
    )
    cost_source = building_defs["manufactory"] if building in manufactories else block
    cost = int(re.search(r"(?m)^\s*cost\s*=\s*(\d+)", cost_source)[1])
    branch, level = unlocks[building]
    successors = [other for other in predecessors if building in ancestors(other)]
    old = ancestors(building)
    slot_options = " ".join(f"has_building = {item}" for item in old)
    slot = f"OR = {{ num_free_building_slots = 1 {slot_options} }}"
    excluded_buildings = {building, *successors}
    if building in manufactories:
        excluded_buildings.update(manufactories)
    excluded = "\n            ".join(
        f"NOT = {{ has_building = {target} }}" for target in sorted(excluded_buildings)
    )
    requirements = [block_contents(block, "build_trigger"), block_contents(block, "potential")]
    goods = block_contents(block, "manufactory").split()
    if goods and "all" not in goods:
        requirements.append("OR = { " + " ".join(f"trade_goods = {good}" for good in goods) + " }")
    if re.search(r"allow_in_gold_provinces\s*=\s*no", block):
        requirements.append("NOT = { trade_goods = gold }")
    requirements = "\n    ".join(filter(None, requirements))
    province_conditions = f"""
            is_city = yes
            controlled_by = ROOT
            {slot}
            NOT = {{ has_any_ongoing_construction = yes }}
            {excluded}
            {requirements}
"""
    province_event = f"{PREFIX}.{index * 10 + 1}"
    effects.append(f"""
{PREFIX}_{building}_order = {{
    every_owned_province = {{
        limit = {{
            {metric} = $MINIMUM$
            controlled_by = ROOT
            owner = {{
                check_variable = {{ which = {PREFIX}_remaining value = 1 }}
                treasury = {cost}
            }}
        }}
        province_event = {{ id = {province_event} }}
    }}
}}
""")
    events.append(f"""
province_event = {{
    id = {province_event}
    title = {PREFIX}_hidden_title
    desc = {PREFIX}_hidden_desc
    is_triggered_only = yes
    hidden = yes
    picture = ECONOMY_eventPicture
    immediate = {{
        if = {{
            limit = {{
                {province_conditions.replace('controlled_by = ROOT', '')}
                owner = {{
                    {branch}_tech = {level}
                    check_variable = {{ which = {PREFIX}_remaining value = 1 }}
                    treasury = {cost}
                }}
            }}
            add_building_construction = {{ building = {building} speed = 1 cost = 0 }}
            if = {{
                limit = {{ has_construction = building }}
                owner = {{
                    add_treasury = -{cost}
                    change_variable = {{ which = {PREFIX}_remaining value = -1 }}
                }}
            }}
        }}
    }}
    option = {{
        name = {PREFIX}_hidden_option
        ai_chance = {{ factor = 1 }}
    }}
}}
""")
    building_event = f"{PREFIX}.{index * 10}"
    menu_options.append(f"""
    option = {{
        name = {PREFIX}_{building}_label
        country_event = {{ id = {building_event} }}
    }}
""")
    loc[f"{PREFIX}_{building}_label"] = building_names.get(building, building.replace("_", " ").title())
    loc[f"{PREFIX}_{building}_desc"] = (f"Requires {branch.upper()} technology {level}. "
                                        "Hover over a batch size for the estimate.")
    quantity_options, quotes = [], []
    queue = "\n".join(
        f"if = {{ limit = {{ check_variable = {{ which = {PREFIX}_remaining value = 1 }} }} "
        f"{PREFIX}_{building}_order = {{ MINIMUM = {tier} }} }}"
        for tier in range(100, -1, -1))
    for maximum in (10, 20, 30, 40, 50, 100):
        key = f"{PREFIX}_{building}_{maximum}"
        count_var = f"{PREFIX}_quote_count_{maximum}"
        price_var = f"{PREFIX}_quote_price_{maximum}"
        cap = "\n".join(
            f"{'if' if n == maximum else 'else_if'} = {{ limit = {{ {branch}_tech = {level} treasury = {cost*n} "
            f"check_variable = {{ which = {PREFIX}_count value = {n} }} }} "
            f"set_variable = {{ which = {count_var} value = {n} }} "
            f"set_variable = {{ which = {price_var} value = {cost*n} }} }}"
            for n in range(maximum, 0, -1))
        quotes.append(f"""
        set_variable = {{ which = {count_var} value = 0 }}
        set_variable = {{ which = {price_var} value = 0 }}
        {cap}
""")
        quantity_options.append(f"""
    option = {{
        name = {key}_quantity
        custom_tooltip = {key}_quote
        hidden_effect = {{
            if = {{
                limit = {{ {branch}_tech = {level} }}
                set_variable = {{ which = {PREFIX}_remaining value = {maximum} }}
                {queue}
                if = {{
                    limit = {{ check_variable = {{ which = {PREFIX}_remaining value = {maximum} }} }}
                    country_event = {{ id = {PREFIX}.2 }}
                }}
            }}
            else = {{ country_event = {{ id = {PREFIX}.2 }} }}
        }}
    }}
""")
        loc[key + "_quantity"] = f"Up to {maximum} ({cost * maximum} ducats for the full batch)"
        loc[key + "_quote"] = (f"Eligible and affordable: [Root.{count_var}.GetValue] of {maximum}. "
                               f"Total: [Root.{price_var}.GetValue] ducats at {cost} each. "
                               f"Full batch: {cost * maximum} ducats. Priority: {description}.")
    events.append(f"""
country_event = {{
    id = {building_event}
    title = {PREFIX}_{building}_label
    desc = {PREFIX}_{building}_desc
    is_triggered_only = yes
    picture = ECONOMY_eventPicture
    immediate = {{ hidden_effect = {{
        set_variable = {{ which = {PREFIX}_count value = 0 }}
        every_owned_province = {{
            limit = {{ {province_conditions} }}
            ROOT = {{ change_variable = {{ which = {PREFIX}_count value = 1 }} }}
        }}
        {''.join(quotes)}
    }} }}
    {''.join(quantity_options)}
    option = {{ name = {PREFIX}_cancel }}
}}
""")
write(f"decisions/{PREFIX}.txt", f"""
country_decisions = {{
    {PREFIX}_open = {{
        major = yes
        potential = {{ ai = no }}
        allow = {{ always = yes }}
        effect = {{ country_event = {{ id = {PREFIX}.900 }} }}
        ai_will_do = {{ factor = 0 }}
    }}
}}
""")
pages = [menu_options[i:i + 4] for i in range(0, len(menu_options), 4)]
page_ids = list(range(900, 900 + len(pages)))
(Path(MOD) / f"common/scripted_triggers/{PREFIX}_pages.txt").unlink(missing_ok=True)
for page, options in enumerate(pages):
    navigation = []
    for label, target in (("next", page + 1), ("previous", page - 1)):
        if 0 <= target < len(pages):
            navigation.append(
                f"option = {{ name = {PREFIX}_{label} "
                f"country_event = {{ id = {PREFIX}.{page_ids[target]} }} }}"
            )
    events.append(f"""
country_event = {{
    id = {PREFIX}.{page_ids[page]}
    title = {PREFIX}_menu_title
    desc = {PREFIX}_menu_desc
    is_triggered_only = yes
    picture = ECONOMY_eventPicture
    {''.join(options)}
    {''.join(navigation)}
    option = {{ name = {PREFIX}_cancel }}
}}
""")
loc[f"{PREFIX}_no_orders"] = ("No orders were placed. Check the building's technology requirement, "
                               "the treasury, and whether a controlled province has a valid building slot.")
events.append(f"""
country_event = {{
    id = {PREFIX}.2
    title = {PREFIX}_menu_title
    desc = {PREFIX}_no_orders
    is_triggered_only = yes
    picture = ECONOMY_eventPicture
    option = {{ name = {PREFIX}_cancel }}
}}
""")
write(f"events/{PREFIX}.txt", f"namespace = {PREFIX}\n" + "\n".join(events))
write(f"common/scripted_effects/{PREFIX}.txt", "\n".join(effects))
write(f"localisation/{PREFIX}_l_english.yml", "l_english:\n" +
      "\n".join(f' {key}:0 "{value}"' for key, value in loc.items()) + "\n", "utf-8-sig")
descriptor = 'name="Malanchuk | ET: Bulk Construction"\nversion="0.7.0"\nsupported_version="v1.37.5.0"\ndependencies={ "Extended Timeline" }\n'
descriptor = descriptor.rstrip() + '\ntags={ "Gameplay" }\npicture="thumbnail.png"\n'
write("descriptor.mod", descriptor)
external = Path(f"{MOD}.mod")
external.write_text(descriptor + f'path="mod/{MOD}"\n')
with ZipFile("bulk-construction.zip", "w", ZIP_DEFLATED) as archive:
    for file in [external, *sorted(Path(MOD).rglob("*"))]:
        if file.is_file():
            archive.write(file)
