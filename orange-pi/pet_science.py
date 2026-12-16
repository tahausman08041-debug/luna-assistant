"""Chemistry answers that are worked out or looked up here, because the small AI gets them wrong:
electron configurations, atomic numbers, masses and symbols."""
import re

TABLE = """H Hydrogen 1.008|He Helium 4.003|Li Lithium 6.94|Be Beryllium 9.012|B Boron 10.81|C Carbon 12.01|N Nitrogen 14.01|O Oxygen 16.00|F Fluorine 19.00|Ne Neon 20.18|Na Sodium 22.99|Mg Magnesium 24.31|Al Aluminium 26.98|Si Silicon 28.09|P Phosphorus 30.97|S Sulfur 32.06|Cl Chlorine 35.45|Ar Argon 39.95|K Potassium 39.10|Ca Calcium 40.08|Sc Scandium 44.96|Ti Titanium 47.87|V Vanadium 50.94|Cr Chromium 52.00|Mn Manganese 54.94|Fe Iron 55.85|Co Cobalt 58.93|Ni Nickel 58.69|Cu Copper 63.55|Zn Zinc 65.38|Ga Gallium 69.72|Ge Germanium 72.63|As Arsenic 74.92|Se Selenium 78.97|Br Bromine 79.90|Kr Krypton 83.80|Rb Rubidium 85.47|Sr Strontium 87.62|Y Yttrium 88.91|Zr Zirconium 91.22|Nb Niobium 92.91|Mo Molybdenum 95.95|Tc Technetium 98|Ru Ruthenium 101.1|Rh Rhodium 102.9|Pd Palladium 106.4|Ag Silver 107.9|Cd Cadmium 112.4|In Indium 114.8|Sn Tin 118.7|Sb Antimony 121.8|Te Tellurium 127.6|I Iodine 126.9|Xe Xenon 131.3|Cs Caesium 132.9|Ba Barium 137.3"""
ELEMENTS = [tuple(e.split()) for e in TABLE.split("|")]
NAMES = {name.lower(): z for z, (_, name, _) in enumerate(ELEMENTS, 1)}
NAMES.update({"aluminum": 13, "sulphur": 16, "cesium": 55})
HEAVY = {78: ("Pt", "Platinum", "195.1"), 79: ("Au", "Gold", "197.0"), 80: ("Hg", "Mercury", "200.6"), 82: ("Pb", "Lead", "207.2"),
         88: ("Ra", "Radium", "226"), 92: ("U", "Uranium", "238.0")}  # no configurations for these
NAMES.update({e[1].lower(): z for z, e in HEAVY.items()})
SYMBOLS = {s.lower(): z for z, (s, _, _) in enumerate(ELEMENTS, 1)}
ORDER = [(1, "s"), (2, "s"), (2, "p"), (3, "s"), (3, "p"), (4, "s"), (3, "d"), (4, "p"), (5, "s"), (4, "d"), (5, "p"), (6, "s")]
ROOM = {"s": 2, "p": 6, "d": 10}
# One (or two) s electrons that sit in d instead: {atomic number: (s shell, how many)}
MOVED = {24: (4, 1), 29: (4, 1), 41: (5, 1), 42: (5, 1), 44: (5, 1), 45: (5, 1), 46: (5, 2), 47: (5, 1)}


IONIC = {"cacl ?2|calcium chloride": "In calcium chloride, calcium gives one electron to each of two chlorines. The calcium ion is 2, 8, 8, and each chloride ion is 2, 8, 8.",
         "mgcl ?2|magnesium chloride": "In magnesium chloride, magnesium gives one electron to each of two chlorines. The magnesium ion is 2, 8, and each chloride ion is 2, 8, 8.",
         "kcl|potassium chloride": "In potassium chloride, potassium gives one electron to chlorine. The potassium ion is 2, 8, 8, and the chloride ion is 2, 8, 8.",
         "mgo|magnesium oxide": "In magnesium oxide, magnesium gives two electrons to oxygen. The magnesium ion is 2, 8, and the oxide ion is 2, 8.",
         "cao|calcium oxide": "In calcium oxide, calcium gives two electrons to oxygen. The calcium ion is 2, 8, 8, and the oxide ion is 2, 8.",
         "naf|sodium fluoride": "In sodium fluoride, sodium gives one electron to fluorine. The sodium ion is 2, 8, and the fluoride ion is 2, 8."}


def configuration(z):
    left, out = z, {}
    for shell, kind in ORDER:
        if left <= 0:
            break
        out[(shell, kind)] = min(left, ROOM[kind])
        left -= out[(shell, kind)]
    if z in MOVED:
        shell, n = MOVED[z]
        out[(shell, "s")] -= n
        out[(shell - 1, "d")] += n
    return {k: v for k, v in sorted(out.items(), key=lambda i: (i[0][0], "spd".index(i[0][1]))) if v}


def shells(z):
    total = {}
    for (shell, _), n in configuration(z).items():
        total[shell] = total.get(shell, 0) + n
    return [total[k] for k in sorted(total)]


def element(low):
    for word in re.findall(r"[a-z]+", low):
        if word in NAMES:
            return NAMES[word]
    m = re.search(r"\b(?:of|for|is)\s+(?:an?\s+)?([a-z]{1,2})\W*$", low)
    return SYMBOLS.get(m.group(1)) if m else None


CONSTANTS = [
    (r"density of (pure )?water", "The density of water is 1000 kilograms per cubic metre, that's 1 gram per cubic centimetre."),
    (r"density of (sea ?water|salt water)", "Sea water is about 1025 kilograms per cubic metre."),
    (r"density of (ice)\b", "Ice is about 920 kilograms per cubic metre, less than water, so it floats."),
    (r"density of (air)\b", "Air is about 1.2 kilograms per cubic metre at room temperature."),
    (r"density of (mercury)\b", "Mercury is about 13600 kilograms per cubic metre."),
    (r"density of (iron)\b", "Iron is about 7870 kilograms per cubic metre."),
    (r"speed of light", "Light travels at 3 times 10 to the power 8 metres per second in a vacuum."),
    (r"speed of sound", "Sound travels at about 343 metres per second in air at 20 degrees."),
    (r"(value of g|acceleration due to gravity|gravitational acceleration)", "g is about 9.8 metres per second squared on Earth. Your book often uses 10."),
    (r"boiling point of water", "Water boils at 100 degrees Celsius at sea level."),
    (r"(freezing|melting) point of water", "Water freezes at 0 degrees Celsius."),
    (r"specific heat (capacity )?of water", "The specific heat capacity of water is 4200 joules per kilogram per kelvin."),
    (r"charge (of|on) (an |the )?electron", "An electron's charge is minus 1.6 times 10 to the power minus 19 coulombs."),
    (r"planck'?s? constant", "Planck's constant is 6.63 times 10 to the power minus 34 joule seconds."),
    (r"avogadro'?s? (number|constant)", "Avogadro's number is 6.02 times 10 to the power 23 per mole."),
]


def handle(message):
    low = message.lower()
    for pattern, answer in CONSTANTS:
        if re.search(pattern, low):
            return answer
    if re.search(r"\belectron(s|ic)?( shell)? (config\w*|arrangement|structure)\b", low):
        if re.search(r"\b(nacl|salt|sodium chloride)\b", low):
            return ("In salt, sodium gives one electron to chlorine. The sodium ion has the shells 2, 8, "
                    "and the chloride ion has 2, 8, 8. On their own, sodium is 2, 8, 1 and chlorine is 2, 8, 7.")
        ion = next((v for k, v in IONIC.items() if re.search(rf"\b{k}\b", low)), None)
        if ion:
            return ion
        z = element(low)
        if not z:
            return None
        if z in HEAVY:
            return f"I only know the configurations up to barium, number 56. {HEAVY[z][1]} is number {z}."
        spoken = ", ".join(f"{shell} {kind} {n}" for (shell, kind), n in configuration(z).items())
        return f"{ELEMENTS[z - 1][1]} has {z} electron{'s' if z > 1 else ''}: {spoken}. In shells, that's {', '.join(map(str, shells(z)))}."
    m = re.search(r"\b(?:which|what) element\b.*\b(?:atomic )?number (?:is )?(\d{1,3})\b|\belement (?:number )?(\d{1,3})\b", low)
    if m:
        z = int(m.group(1) or m.group(2))
        return f"Element {z} is {ELEMENTS[z - 1][1].lower()}." if 1 <= z <= len(ELEMENTS) else f"Element {z} is {HEAVY[z][1].lower()}." if z in HEAVY else None
    z = element(low)
    if not z:
        return None
    symbol, name, mass = HEAVY.get(z) or ELEMENTS[z - 1]
    if re.search(r"\batomic number\b|\bhow many (protons|electrons)\b", low):
        return f"{name} is number {z}, so it has {z} proton{'s' if z > 1 else ''}."
    if re.search(r"\b(atomic|molar|relative atomic) (mass|weight)\b", low):
        return f"The atomic mass of {name.lower()} is about {mass}."
    if re.search(r"\b(chemical )?symbol\b", low):
        return f"The symbol for {name.lower()} is {', '.join(symbol.upper())}."
    return None
