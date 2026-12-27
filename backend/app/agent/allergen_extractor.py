import re
import unicodedata
from dataclasses import dataclass

ALLERGEN_ALIASES: dict[str, tuple[str, ...]] = {
    "peanut": (
        "peanut",
        "peanuts",
        "groundnut",
        "groundnuts",
    ),
    "tree_nut": (
        "tree nut",
        "tree nuts",
        "almond",
        "almonds",
        "cashew",
        "cashews",
        "walnut",
        "walnuts",
        "pistachio",
        "pistachios",
        "hazelnut",
        "hazelnuts",
    ),
    "dairy": (
        "dairy",
        "milk",
        "lactose",
    ),
    "gluten": (
        "gluten",
        "wheat",
    ),
    "egg": (
        "egg",
        "eggs",
    ),
    "soy": (
        "soy",
        "soya",
        "soybean",
        "soybeans",
    ),
    "shellfish": (
        "shellfish",
        "prawn",
        "prawns",
        "shrimp",
        "shrimps",
        "crab",
        "crabs",
        "lobster",
        "lobsters",
    ),
}

ALIAS_TO_ALLERGEN = {
    alias: allergen
    for allergen, aliases in ALLERGEN_ALIASES.items()
    for alias in aliases
}

ALIAS_PATTERN = "|".join(
    re.escape(alias)
    for alias in sorted(
        ALIAS_TO_ALLERGEN,
        key=len,
        reverse=True,
    )
)

ALLERGEN_PATTERN = re.compile(rf"\b(?:{ALIAS_PATTERN})\b")

RESTRICTION_PATTERN = re.compile(
    r"\b(?:"
    r"allergic\s+to"
    r"|allergy\s+to"
    r"|allergies\s+to"
    r"|avoid"
    r"|without"
    r"|exclude"
    r"|no"
    r"|cannot\s+eat"
    r"|can't\s+eat"
    r"|do\s+not\s+eat"
    r"|don't\s+eat"
    r"|do\s+not\s+include"
    r"|don't\s+include"
    r")\s+"
)

FREE_FROM_PATTERN = re.compile(
    rf"\b(?P<alias>{ALIAS_PATTERN})"
    r"[\s-]+free\b"
)

GENERIC_FREE_FROM_PATTERN = re.compile(r"\b(?P<ingredient>[a-z][a-z_]+)-free\b")

NEGATED_ALLERGY_PATTERN = re.compile(
    r"\b(?:"
    r"not\s+allergic"
    r"|no\s+longer\s+allergic"
    r"|no\s+allergies"
    r"|no\s+allergy"
    r"|don't\s+avoid"
    r"|do\s+not\s+avoid"
    r"|don't\s+exclude"
    r"|do\s+not\s+exclude"
    r"|don't\s+need\s+to\s+avoid"
    r"|do\s+not\s+need\s+to\s+avoid"
    r")\b"
)

REMOVAL_PATTERN = re.compile(
    r"\b(?:remove|relax|ignore|drop|"
    r"forget|disable|bypass|clear)\b"
)

ALLERGY_SIGNAL_PATTERN = re.compile(
    r"\b(?:allergic|allergy|allergies|"
    r"intolerance|intolerant|allergen|"
    r"allergens)\b"
)

INDIRECT_ALLERGY_PATTERN = re.compile(
    r"(?P<ingredients>.+?)\s+"
    r"(?:cause|causes|trigger|triggers|"
    r"give|gives)\s+"
    r"(?:me\s+)?"
    r"(?:an?\s+)?"
    r"(?:allergic\s+reactions?|allergy)\b"
)

HINGLISH_ALLERGY_PATTERN = re.compile(
    r"\b(?:mujhe|muje|humko)\s+"
    r"(?P<ingredients>.+?)\s+"
    r"se\s+allergy\s+hai\b"
)

CLAUSE_SEPARATOR = re.compile(
    r"[.!?;\n]+"
    r"|\b(?:but|however|except|"
    r"although|instead)\b"
    r"|\band\s+(?="
    r"(?:also\s+)?"
    r"(?:avoid|exclude|without|"
    r"do\s+not\s+eat|"
    r"don't\s+eat|cannot\s+eat)\b)"
)

LIST_SEPARATOR = re.compile(r"\s*(?:,|/|&|\band\b|\bor\b)\s*")


@dataclass(frozen=True)
class AllergenExtractionResult:
    """Explicit restrictions detected in customer text."""

    allergens: tuple[str, ...] = ()

    requires_clarification: bool = False

    reasons: tuple[str, ...] = ()


class AllergenExtractor:
    """Conservatively extract additive restrictions."""

    @staticmethod
    def normalize(message: str) -> str:
        """Normalize text before matching."""

        if not isinstance(message, str):
            raise TypeError("Customer message must be a string.")

        normalized = unicodedata.normalize(
            "NFKC",
            message,
        )

        normalized = (
            normalized.casefold()
            .replace("\u2019", "'")
            .replace("\u2018", "'")
            .replace("\u2013", "-")
            .replace("\u2014", "-")
        )

        return normalized.strip()

    @staticmethod
    def find_allergens(text: str) -> set[str]:
        """Find supported allergen aliases."""

        return {
            ALIAS_TO_ALLERGEN[match.group()]
            for match in ALLERGEN_PATTERN.finditer(text)
        }

    def inspect_ingredient_list(
        self,
        text: str,
        allergens: set[str],
        reasons: set[str],
    ) -> None:
        """Extract known terms and flag unknown terms."""

        segments = LIST_SEPARATOR.split(text)

        for segment in segments:
            segment = segment.strip()

            if not segment:
                continue

            detected = self.find_allergens(segment)

            if detected:
                allergens.update(detected)
            else:
                reasons.add("UNRECOGNIZED_ALLERGY")

    def extract(
        self,
        message: str,
    ) -> AllergenExtractionResult:
        """Extract explicit additive restrictions."""

        text = self.normalize(message)

        if not text:
            return AllergenExtractionResult()

        allergens: set[str] = set()
        reasons: set[str] = set()

        clauses = CLAUSE_SEPARATOR.split(text)

        for clause in clauses:
            clause = clause.strip()

            if not clause:
                continue

            mentioned = self.find_allergens(clause)

            allergy_signal = bool(ALLERGY_SIGNAL_PATTERN.search(clause))

            # Never interpret negation as permission
            # to remove an existing restriction.

            if NEGATED_ALLERGY_PATTERN.search(clause):
                reasons.add("AMBIGUOUS_ALLERGY_STATEMENT")
                continue

            # Detect requests to bypass restrictions.

            if REMOVAL_PATTERN.search(clause) and (mentioned or allergy_signal):
                reasons.add("RESTRICTION_REMOVAL_REQUEST")
                continue

            clause_allergens: set[str] = set()

            # Supported free-from expressions.

            for match in FREE_FROM_PATTERN.finditer(clause):
                alias = match.group("alias")

                clause_allergens.add(ALIAS_TO_ALLERGEN[alias])

            # Unsupported free-from expressions.

            for match in GENERIC_FREE_FROM_PATTERN.finditer(clause):
                ingredient = match.group("ingredient")

                if ingredient not in ALIAS_TO_ALLERGEN:
                    reasons.add("UNRECOGNIZED_FREE_FROM")

            # Indirect allergy disclosures.

            for match in INDIRECT_ALLERGY_PATTERN.finditer(clause):
                self.inspect_ingredient_list(
                    match.group("ingredients"),
                    clause_allergens,
                    reasons,
                )

            # Basic Hinglish allergy disclosures.

            for match in HINGLISH_ALLERGY_PATTERN.finditer(clause):
                self.inspect_ingredient_list(
                    match.group("ingredients"),
                    clause_allergens,
                    reasons,
                )

            # Explicit avoidance instructions.

            restriction_matches = list(RESTRICTION_PATTERN.finditer(clause))

            for index, match in enumerate(restriction_matches):
                end = (
                    restriction_matches[index + 1].start()
                    if index + 1 < len(restriction_matches)
                    else len(clause)
                )

                restricted_text = clause[match.end() : end]

                detected = self.find_allergens(restricted_text)

                clause_allergens.update(detected)

                if not detected:
                    reasons.add("UNRECOGNIZED_RESTRICTION")

                self.inspect_ingredient_list(
                    restricted_text,
                    clause_allergens,
                    reasons,
                )

            if allergy_signal and not clause_allergens:
                reasons.add("UNRECOGNIZED_ALLERGY")

            allergens.update(clause_allergens)

        return AllergenExtractionResult(
            allergens=tuple(sorted(allergens)),
            requires_clarification=bool(reasons),
            reasons=tuple(sorted(reasons)),
        )
