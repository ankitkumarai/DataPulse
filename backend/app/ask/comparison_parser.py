"""Whole-question comparative grammar with schema-resolved cohorts and events."""

import re
from collections.abc import Callable


def parse_comparison(
    question: str,
    names: tuple[str, ...],
    categories: dict[str, tuple[str, ...]],
    resolve: Callable[[str], str],
    entity: Callable[[str], bool],
) -> dict[str, object] | None:
    def clean(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()

    def group(text: str) -> str:
        text = re.sub(r"\s+(?:background|group|groups|categories|category|type)$", "", text)
        name = resolve(text)
        if name not in names:
            raise ValueError("Unknown grouping column")
        return name

    def event(text: str) -> dict[str, str]:
        text = re.sub(r"^(?:they |the |did |have )", "", text.strip())
        text = re.sub(r"\s+(?:the )?product$", "", text)
        negative = bool(re.match(r"(?:not |did not |non[ -])", text))
        text = re.sub(r"^(?:not |did not |non[ -])", "", text)
        aliases = {"purchase", "purchased", "purchasers", "purchases", "buy", "bought"}
        candidates = []
        for name, values in categories.items():
            key = clean(name)
            matches = key == clean(text) or resolve(text) == name
            if clean(text) in aliases:
                matches = (
                    matches or key in aliases or key in {"purchase status", "purchased product"}
                )
            if not matches:
                continue
            positive = [
                v for v in values if clean(v) in {"yes", "true", "1", "purchased", "active"}
            ]
            negative_values = [
                v for v in values if clean(v) in {"no", "false", "0", "not purchased", "inactive"}
            ]
            pairs = {
                "yes": "No",
                "true": "False",
                "1": "0",
                "purchased": "Not Purchased",
                "active": "Inactive",
                "no": "Yes",
                "false": "True",
                "0": "1",
                "not purchased": "Purchased",
                "inactive": "Active",
            }
            if len(positive) == 1 and not negative_values:
                negative_values = [pairs[clean(positive[0])]]
            elif len(negative_values) == 1 and not positive:
                positive = [pairs[clean(negative_values[0])]]
            if len(positive) == len(negative_values) == 1:
                a, b = positive[0], negative_values[0]
                candidates.append(
                    {
                        "event_column": name,
                        "event_value": b if negative else a,
                        "other_value": a if negative else b,
                    }
                )
        if len(candidates) != 1:
            raise ValueError("Specify an unambiguous outcome column with yes/no values")
        return candidates[0]

    def category_value(text: str, name: str, value: str) -> str | None:
        aliases = {clean(value)}
        if clean(name) in {"gender", "sex"}:
            if clean(value) in {"female", "f"}:
                aliases |= {"women", "woman", "female"}
            elif clean(value) in {"male", "m"}:
                aliases |= {"men", "man", "male"}
        return next(
            (
                alias
                for alias in sorted(aliases, key=len, reverse=True)
                if re.search(r"\b" + re.escape(alias) + r"\b", text)
            ),
            None,
        )

    def cohort(text: str) -> dict[str, object]:
        remaining = text.casefold().replace("-educated", " education").replace("-review", " review")
        remaining = re.sub(r"\b(?:among|with|whose|who|have|has|are|is|the)\b", " ", remaining)
        numeric = []
        pattern = (
            r"(?:(older|younger) than|([a-z_ ]+?) "
            r"(greater than|less than|over|under|at least|at most))"
            r"\s*(-?\d+(?:\.\d+)?)"
        )
        match = re.search(pattern, remaining)
        if match:
            name = group(
                "age" if match[1] else re.sub(r"^.*?\b(?:with|and)\b", "", match[2]).strip()
            )
            op = {
                "older": "gt",
                "younger": "lt",
                "greater than": "gt",
                "less than": "lt",
                "over": "gt",
                "under": "lt",
                "at least": "ge",
                "at most": "le",
            }[match[1] or match[3]]
            numeric.append({"column": name, "comparison": op, "value": float(match[4])})
            remaining = remaining[: match.start()] + " " + remaining[match.end() :]
        conditions = []
        for name, values in categories.items():
            matches = [(v, category_value(remaining, name, v)) for v in values]
            matches = [(v, phrase) for v, phrase in matches if phrase is not None]
            if len(matches) > 1:
                raise ValueError("Multiple cohort values require clarification")
            if matches:
                value, phrase = matches[0]
                owners = [
                    owner
                    for owner, candidates in categories.items()
                    if any(
                        category_value(remaining, owner, candidate) == phrase
                        for candidate in candidates
                    )
                ]
                explicit = [
                    owner
                    for owner in owners
                    if re.search(r"\b" + re.escape(clean(owner)) + r"\b", remaining)
                ]
                if len(owners) > 1:
                    if len(explicit) != 1:
                        raise ValueError("This category value occurs in multiple columns")
                    if explicit[0] != name:
                        continue
                conditions.append({"column": name, "value": value})
                remaining = re.sub(r"\b" + re.escape(phrase) + r"\b", " ", remaining)
                remaining = re.sub(r"\b" + re.escape(clean(name)) + r"\b", " ", remaining)
        remaining = re.sub(r"\b(?:and|of|a|an|education|educated|review)\b", " ", remaining)
        remaining = re.sub(r"\s+", " ", remaining).strip(" ,")
        if remaining and not entity(remaining):
            raise ValueError("Unresolved cohort qualifier")
        if not conditions and not numeric:
            raise ValueError("Specify a cohort")
        return {"conditions": conditions, "numeric_conditions": numeric}

    m = re.fullmatch(
        r"which (.+?) has (?:a |the )?(higher|lower|highest|lowest) average (.+)", question
    )
    if m:
        return {
            "mode": "group_mean",
            "group_by": group(m[1]),
            "measure": group(m[3]),
            "direction": "lowest" if m[2] in {"lower", "lowest"} else "highest",
        }
    m = re.fullmatch(r"what is (?:the )?(.+?) rate (?:among|for|of) (.+)", question)
    if m:
        return {"mode": "rate", **event(m[1]), **cohort(m[2])}
    m = re.fullmatch(r"among (.+?),? (?:what percentage|what percent) (.+)", question)
    if m:
        return {"mode": "rate", **event(m[2]), **cohort(m[1])}
    m = re.fullmatch(r"what (?:percentage|percent) of (.+)", question)
    if m:
        tokens = m[1].split()
        for split in range(1, len(tokens)):
            try:
                outcome = event(" ".join(tokens[split:]))
            except ValueError:
                continue
            population = " ".join(tokens[:split])
            if entity(population):
                return None
            return {"mode": "rate", **outcome, **cohort(population)}
    m = re.fullmatch(r"among (.+?),? how many (.+)", question)
    if m:
        return {"mode": "cohort_count", **event(m[2]), **cohort(m[1])}
    m = re.fullmatch(r"which (.+?) have (?:the )?same number of (.+)", question)
    if m:
        return {"mode": "tied_counts", "group_by": group(m[1]), **event(m[2])}
    m = re.fullmatch(r"which (.+?) (?:seems? |is |are )?(least|most) likely to (.+)", question)
    if m:
        return {
            "mode": "group_rate",
            "group_by": group(m[1]),
            **event(m[3]),
            "direction": "lowest" if m[2] == "least" else "highest",
        }
    m = re.fullmatch(r"are (.+?) (more|less) likely to (.+?) than (.+)", question)
    if m:
        candidates = []
        for name, values in categories.items():
            left = [v for v in values if category_value(m[1], name, v)]
            right = [v for v in values if category_value(m[4], name, v)]
            if len(left) == len(right) == 1 and left != right:
                # Do not ignore extra filters attached to either comparison group.
                lc, rc = cohort(m[1]), cohort(m[4])
                if (
                    len(lc["conditions"]) != 1
                    or len(rc["conditions"]) != 1
                    or lc["numeric_conditions"]
                    or rc["numeric_conditions"]
                ):
                    raise ValueError("Use one category for each comparison group")
                candidates.append(
                    {
                        "mode": "group_rate",
                        "group_by": name,
                        "groups": [left[0], right[0]],
                        "direction": "highest" if m[2] == "more" else "lowest",
                        **event(m[3]),
                    }
                )
        if len(candidates) != 1:
            raise ValueError("Specify the comparison groups")
        return candidates[0]
    m = re.fullmatch(
        r"what is (?:the )?difference between (?:the )?average (.+?) of (.+?) and (.+)", question
    )
    if m:
        first, second = event(m[2]), event(m[3])
        if (
            first["event_column"] != second["event_column"]
            or first["event_value"] == second["event_value"]
        ):
            raise ValueError("Choose opposing outcomes from one column")
        return {
            "mode": "mean_difference",
            "measure": group(m[1]),
            "group_by": first["event_column"],
            "groups": [first["event_value"], second["event_value"]],
        }
    m = re.fullmatch(
        r"(?:give me|show(?: me)?) (?:a )?breakdown of (.+?) by (.+?) and (?:whether they )?(.+)",
        question,
    )
    if m and entity(m[1]):
        return {"mode": "breakdown", "group_by": group(m[2]), **event(m[3])}
    return None
