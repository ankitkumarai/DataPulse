"""Whole-question grammar: never silently discard filters or other qualifiers."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from backend.app.ask.comparison_parser import parse_comparison
from backend.app.ask.models import INTENT, AskIntent

AGGREGATIONS = {
    "average": "mean",
    "avg": "mean",
    "mean": "mean",
    "total": "sum",
    "sum": "sum",
    "median": "median",
    "minimum": "min",
    "min": "min",
    "maximum": "max",
    "max": "max",
    "count": "count",
}
BLOCKED = re.compile(
    r"\b(predict|forecast|why|cause|causes|causal|churn|significant|significance|"
    r"python|javascript|sql|shell|execute|eval|exec|delete|update|insert|drop|"
    r"ignore|instructions|password|credential|secret|environment|filesystem|"
    r"excluding)\b|https?://|\.\./|\.\.\\|[;{}]|```",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Parsed:
    intent: AskIntent | None = None
    status: str = "unsupported"
    summary: str = (
        "This question is outside the supported descriptive operations. "
        "Try a summary, a row comparison, a numeric range count, or a chart request."
    )
    choices: tuple[str, ...] = ()


def parse(
    question: str,
    names: tuple[str, ...],
    filename: str | None = None,
    categories: dict[str, tuple[str, ...]] | None = None,
) -> Parsed:
    normalized = re.sub(r"\s+", " ", question.strip()).rstrip("?.").casefold()
    if BLOCKED.search(question):
        return Parsed(
            summary=(
                "Code, external access, filters, predictions, causal claims, "
                "and dataset changes are not supported."
            )
        )

    def simplified(value: str) -> str:
        clean = re.sub(r"[^a-z0-9]", "", value.casefold())
        aliases = {"salery": "salary", "ages": "age"}
        return aliases.get(clean, clean[:-1] if clean.endswith("s") and len(clean) > 3 else clean)

    def words(value: str) -> tuple[str, ...]:
        separated = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", value)
        return tuple(re.findall(r"[a-z0-9]+", separated.casefold()))

    def singular(value: str) -> str:
        value = value.casefold().strip()
        if value == "people":
            return "person"
        if value.endswith("ies") and len(value) > 4:
            return value[:-3] + "y"
        if value.endswith("s") and not value.endswith("ss") and len(value) > 3:
            return value[:-1]
        return value

    generic_entities = {
        "row",
        "record",
        "entry",
        "item",
        "observation",
        "person",
        "data point",
    }
    entity_candidates = set(generic_entities)
    if filename:
        safe_name = filename.replace("\\", "/").rsplit("/", 1)[-1]
        stem = safe_name.rsplit(".", 1)[0]
        filename_words = tuple(
            singular(word)
            for word in words(stem)
            if word not in {"data", "dataset", "file", "table", "csv", "xlsx"}
        )
        entity_candidates.update(filename_words)
        if filename_words:
            entity_candidates.add(" ".join(filename_words))
    identity_terms = {"id", "identifier", "name", "number", "code", "key"}
    for name in names:
        tokens = words(name)
        if len(tokens) > 1 and tokens[-1] in identity_terms:
            entity_candidates.add(" ".join(singular(token) for token in tokens[:-1]))
            entity_candidates.add(singular(tokens[0]))

    def entity_key(value: str) -> str:
        clean = re.sub(
            r"\b(?:all|the|this|these|our|total|dataset|data|file|table)\b",
            " ",
            value.casefold(),
        )
        clean = clean.replace("'s", "").replace("s'", "s")
        normalized_words = [singular(word) for word in words(clean)]
        if len(normalized_words) > 1 and normalized_words[-1] in {
            "row",
            "record",
            "entry",
            "observation",
        }:
            normalized_words.pop()
        return " ".join(normalized_words)

    def entity_matches(value: str) -> bool:
        requested = entity_key(value)
        if not requested:
            return False
        return any(
            requested == candidate
            or (
                abs(len(requested) - len(candidate)) <= 2
                and SequenceMatcher(None, requested, candidate).ratio() >= 0.74
            )
            for candidate in entity_candidates
        )

    def column(value: str) -> str:
        raw = value.strip().strip("`\"'")
        matches = [name for name in names if name.casefold() == raw.casefold()]
        if len(matches) > 1:
            raise ValueError("ambiguous name")
        if matches:
            return matches[0]
        key = simplified(raw)
        normalized = [(name, simplified(name)) for name in names]
        compact = [name for name, candidate in normalized if candidate == key]
        if len(compact) == 1:
            return compact[0]
        scored = sorted(
            (
                (SequenceMatcher(None, key, candidate).ratio(), name)
                for name, candidate in normalized
                if abs(len(key) - len(candidate)) <= 2
            ),
            reverse=True,
        )
        if (
            scored
            and scored[0][0] >= 0.8
            and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08)
        ):
            return scored[0][1]
        return raw

    def contextual_column(value: str) -> str:
        raw = value.strip().strip("`\"'")
        direct = column(raw)
        if direct in names:
            return direct
        suffix = re.fullmatch(r"(.+?)\s+(?:of|for|among|across)\s+(?:all\s+|the\s+)?(.+)", raw)
        if suffix and entity_matches(suffix[2]):
            resolved = column(suffix[1])
            if resolved in names:
                return resolved
        dataset_suffix = re.fullmatch(
            r"(.+?)\s+in\s+(?:the\s+|this\s+)?(?:dataset|data|file|table)", raw
        )
        if dataset_suffix:
            resolved = column(dataset_suffix[1])
            if resolved in names:
                return resolved
        tokens = raw.split()
        for split_at in range(1, len(tokens)):
            entity = " ".join(tokens[:split_at])
            candidate = " ".join(tokens[split_at:])
            if entity_matches(entity):
                resolved = column(candidate)
                if resolved in names:
                    return resolved
        return direct

    def entity_identifier(entity: str) -> str | None:
        requested = entity_key(entity)
        matches: list[str] = []
        for name in names:
            tokens = words(name)
            if len(tokens) < 2 or tokens[-1] not in {
                "id",
                "identifier",
                "number",
                "code",
                "key",
            }:
                continue
            candidate = " ".join(singular(token) for token in tokens[:-1])
            if requested == candidate or (
                abs(len(requested) - len(candidate)) <= 2
                and SequenceMatcher(None, requested, candidate).ratio() >= 0.74
            ):
                matches.append(name)
        return matches[0] if len(matches) == 1 else None

    def phrase_present(phrase: str, text: str = normalized) -> bool:
        tokens = words(phrase)
        if not tokens:
            return False
        pattern = r"\b" + r"\s+".join(re.escape(token) for token in tokens) + r"\b"
        return re.search(pattern, text, re.IGNORECASE) is not None

    def inflections(value: str) -> set[str]:
        """Return conservative whole-word forms without prefix matching."""
        word = value.casefold()
        bases = {word}
        if word.endswith("ied") and len(word) > 4:
            bases.add(word[:-3] + "y")
        elif word.endswith("ed") and len(word) > 4:
            bases.update({word[:-2], word[:-1]})
        elif word.endswith("ing") and len(word) > 5:
            bases.update({word[:-3], word[:-3] + "e"})
        elif word.endswith("ies") and len(word) > 4:
            bases.add(word[:-3] + "y")
        elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            bases.add(word[:-1])
        forms = set(bases)
        for base in bases:
            if base.endswith("y"):
                forms.update({base[:-1] + "ies", base[:-1] + "ied"})
            else:
                forms.add(base + "s")
                forms.add(base + "d" if base.endswith("e") else base + "ed")
                forms.add(base[:-1] + "ing" if base.endswith("e") else base + "ing")
        return forms

    def column_mentioned(name: str) -> bool:
        tokens = words(name)
        if not tokens:
            return False
        if phrase_present(" ".join(tokens)):
            return True
        query_words = set(words(normalized))
        return bool(query_words.intersection(inflections(tokens[-1])))

    def boolean_values(column_name: str) -> tuple[str | None, str | None]:
        values = (categories or {}).get(column_name, ())
        positive = next(
            (
                value
                for value in values
                if simplified(value) in {"yes", "true", "1", "purchased", "active"}
            ),
            None,
        )
        negative = next(
            (
                value
                for value in values
                if simplified(value) in {"no", "false", "0", "notpurchased", "inactive"}
            ),
            None,
        )
        return positive, negative

    def boolean_polarity(column_name: str) -> tuple[bool, bool]:
        tokens = words(column_name)
        if not tokens:
            return False, False
        variants = sorted(inflections(tokens[-1]), key=len, reverse=True)
        term = r"\b(?:" + "|".join(re.escape(value) for value in variants) + r")\b"
        negative_pattern = rf"\b(?:did\s+not|do\s+not|does\s+not|not|no)\s+{term}"
        negative = re.search(negative_pattern, normalized) is not None
        without_negative = re.sub(negative_pattern, " ", normalized)
        positive = re.search(term, without_negative) is not None
        return positive, negative

    def equality_conditions() -> tuple[dict[str, str], ...]:
        if categories is None:
            return ()
        selected: dict[str, str] = {}
        for name in names:
            values = categories.get(name, ())
            mentioned = column_mentioned(name)
            for value in sorted(values, key=len, reverse=True):
                if not phrase_present(value):
                    continue
                if simplified(value) in AGGREGATIONS and not mentioned:
                    continue
                selected[name] = value
                break
            positive_value, negative_value = boolean_values(name)
            if positive_value is not None and negative_value is not None and mentioned:
                positive, negative = boolean_polarity(name)
                if negative:
                    selected[name] = negative_value
                elif positive:
                    selected[name] = positive_value
        return tuple(
            {"column": name, "value": selected[name]} for name in names if name in selected
        )

    def mentioned_measure(excluded: set[str]) -> str | None:
        candidates = [name for name in names if name not in excluded and column_mentioned(name)]
        return candidates[0] if len(candidates) == 1 else None

    def label_column(entity: str, measure: str) -> str | None:
        direct = column(entity)
        if direct in names and direct != measure:
            return direct
        normalized_entity = simplified(entity)
        preferred: list[tuple[int, str]] = []
        for name in names:
            if name == measure:
                continue
            key = simplified(name)
            score = 0
            if "name" in key:
                score += 3
            if "employee" in key or "emp" in key:
                score += 2
            if "id" in key:
                score += 1
            if normalized_entity and normalized_entity in key:
                score += 2
            if score:
                preferred.append((score, name))
        preferred.sort(key=lambda item: (-item[0], names.index(item[1])))
        return preferred[0][1] if preferred else None

    def result(operation: str, **fields: object) -> Parsed:
        return Parsed(INTENT.validate_python({"operation": operation, **fields}), "success", "")

    exact = {
        "summarize the dataset": "dataset_summary",
        "dataset summary": "dataset_summary",
        "what is in this dataset": "dataset_summary",
        "how many rows are there": "row_count",
        "how many duplicate rows are there": "duplicate_count",
        "count duplicate rows": "duplicate_count",
        "what data quality issues should i investigate": "quality_summary",
        "show data quality issues": "quality_summary",
        "quality summary": "quality_summary",
        "summarize eda": "eda_summary",
        "eda summary": "eda_summary",
        "what are the strongest correlations": "correlation",
        "show the strongest correlations": "correlation",
        "which columns have the most missing values": "missingness",
        "what columns have the most missing values": "missingness",
        "show missing values": "missingness",
    }
    if normalized in exact:
        return result(exact[normalized])
    prefix = r"(?:(?:what is|show(?: me)?|calculate|give me) (?:the )?)?"
    aggregation = "|".join(AGGREGATIONS)
    try:
        if categories is not None:
            advanced = parse_comparison(
                normalized, names, categories, contextual_column, entity_matches
            )
            if advanced is not None:
                return result("comparison", **advanced)
        if categories is not None:
            match = re.fullmatch(
                r"(?:what|which) (?:are|is) (?:the )?"
                r"(?:different|distinct|available|unique) (.+?)"
                r"(?: levels?| types?| values?| categories?)?",
                normalized,
            )
            if match:
                return result("distinct_values", column=contextual_column(match[1]))

            for name in names:
                positive_value, negative_value = boolean_values(name)
                positive, negative = boolean_polarity(name)
                if (
                    positive_value is not None
                    and negative_value is not None
                    and positive
                    and negative
                ):
                    return result("value_counts", column=name)

            match = re.search(
                r"(?:for each|per)\s+(.+?)(?:\s+(?:type|category|group))?$", normalized
            )
            if match and normalized.startswith(("how many ", "count ", "show ")):
                return result("value_counts", column=contextual_column(match[1]))

            match = re.fullmatch(
                r"which (.+?)(?: group| level| category)? (?:has|have) (?:the )?"
                r"(highest|lowest|most|fewest) (?:number|count) of (.+)",
                normalized,
            )
            if match:
                direction = "highest" if match[2] in {"highest", "most"} else "lowest"
                conditions = equality_conditions()
                if conditions:
                    return result(
                        "group_rank",
                        group_by=contextual_column(match[1]),
                        conditions=conditions,
                        direction=direction,
                    )

            conditions = equality_conditions()
            if conditions and re.search(r"\b(?:percentage|percent)\b", normalized):
                return result("filtered_percentage", conditions=conditions)

            aggregation_match = re.search(rf"\b({aggregation})\b", normalized)
            if conditions and aggregation_match:
                excluded = {condition["column"] for condition in conditions}
                measure = mentioned_measure(excluded)
                if measure is not None:
                    return result(
                        "filtered_aggregate",
                        column=measure,
                        aggregation=AGGREGATIONS[aggregation_match[1]],
                        conditions=conditions,
                    )

            if conditions and normalized.startswith(("how many ", "count ")):
                return result("filtered_count", conditions=conditions)

        row_count_patterns = (
            r"how many (.+?) (?:are (?:there )?)?(?:in|within) (?:the |this )?dataset",
            r"how many (.+?) does (?:the |this )?dataset (?:have|contain)",
            r"(?:what is )?(?:the )?(?:total )?(?:number|count) of "
            r"(.+?)(?: in (?:the |this )?dataset)?",
            r"count (?:the )?(.+?)(?: in (?:the |this )?dataset)?",
            r"(.+?) count(?: in (?:the |this )?dataset)?",
            r"how many (.+)",
        )
        for pattern in row_count_patterns:
            match = re.fullmatch(pattern, normalized)
            if match and entity_matches(match[1]):
                identifier = entity_identifier(match[1])
                if identifier is not None:
                    return result("unique_count", column=identifier)
                return result("row_count")
        match = re.fullmatch(
            rf"(?:what is )?(?:the )?(.+?)(?:'s|s') ({aggregation}) (?:of )?(.+)",
            normalized,
        )
        if match and entity_matches(match[1]):
            return result(
                "aggregate",
                aggregation=AGGREGATIONS[match[2]],
                column=contextual_column(match[3]),
            )
        match = re.fullmatch(
            prefix + rf"({aggregation}) (?:of )?(.+?) (?:by|for each) (.+)", normalized
        )
        if match:
            return result(
                "group_aggregate",
                aggregation=AGGREGATIONS[match[1]],
                measure=contextual_column(match[2]),
                group_by=contextual_column(match[3]),
            )
        match = re.fullmatch(
            rf"which (.+?) have the (highest|lowest) ({aggregation}) (.+)", normalized
        )
        if match:
            return result(
                "group_aggregate",
                group_by=column(match[1]),
                measure=contextual_column(match[4]),
                aggregation=AGGREGATIONS[match[3]],
                order="descending" if match[2] == "highest" else "ascending",
            )
        match = re.fullmatch(
            r"(?:which|what) (.+?) (?:has|have|gets|earns) (?:the )?"
            r"(highest|lowest|maximum|minimum|max|min) (.+)",
            normalized,
        )
        if match:
            measure = contextual_column(match[3])
            return result(
                "row_extremum",
                measure=measure,
                label=label_column(match[1], measure),
                direction="highest" if match[2] in {"highest", "maximum", "max"} else "lowest",
            )
        match = re.fullmatch(
            r"who (?:has|gets|earns) (?:the )?(highest|lowest|maximum|minimum|max|min) (.+)",
            normalized,
        )
        if match:
            measure = contextual_column(match[2])
            return result(
                "row_extremum",
                measure=measure,
                label=label_column("employee", measure),
                direction="highest" if match[1] in {"highest", "maximum", "max"} else "lowest",
            )
        range_patterns = (
            r"how many (?:.+? )?(?:are there )?(?:in|between) (?:the )?(.+?) "
            r"(?:of|between) (-?\d+(?:\.\d+)?)\s*(?:-|to|and)\s*(-?\d+(?:\.\d+)?)",
            r"how many (?:.+? )?(?:have|with) (.+?) (?:between|from) "
            r"(-?\d+(?:\.\d+)?)\s*(?:-|to|and)\s*(-?\d+(?:\.\d+)?)",
            r"count (?:.+? )?(?:aged|with) (.+?)?\s*(?:between|from)?\s*"
            r"(-?\d+(?:\.\d+)?)\s*(?:-|to|and)\s*(-?\d+(?:\.\d+)?)",
        )
        for pattern in range_patterns:
            match = re.fullmatch(pattern, normalized)
            if match:
                raw_column = (match[1] or "age").strip()
                return result(
                    "range_count",
                    column=column(raw_column),
                    minimum=float(match[2]),
                    maximum=float(match[3]),
                )
        match = re.fullmatch(prefix + rf"({aggregation}) (?:of )?(.+)", normalized)
        if match:
            return result(
                "aggregate",
                aggregation=AGGREGATIONS[match[1]],
                column=contextual_column(match[2]),
            )
        match = re.fullmatch(
            r"(?:show(?: me)? (?:the )?)?distribution of (.+)|show (?:the )?(.+) distribution",
            normalized,
        )
        if match:
            return result("distribution", column=contextual_column(match[1] or match[2]))
        match = re.fullmatch(r"(?:summarize|describe|column summary for) (.+)", normalized)
        if match:
            return result("column_summary", column=contextual_column(match[1]))
        match = re.fullmatch(
            r"(?:how many unique values (?:are there )?in|unique count of) (.+)", normalized
        )
        if match:
            return result("unique_count", column=contextual_column(match[1]))
        match = re.fullmatch(r"(?:show )?(?:outliers in|outlier summary for) (.+)", normalized)
        if match:
            return result("outlier_summary", column=contextual_column(match[1]))
        match = re.fullmatch(
            r"(?:show (?:the )?top categories (?:in|for)|"
            r"which category appears most frequently in) (.+)",
            normalized,
        )
        if match:
            return result("top_categories", column=column(match[1]))
        match = re.fullmatch(
            r"(?:what is|show) (?:the )?correlation between (.+?) and (.+)", normalized
        )
        if match:
            return result("correlation", column_a=column(match[1]), column_b=column(match[2]))
        match = re.fullmatch(
            r"(?:show(?: me)? the relationship between|plot) (.+?) (?:and|against) (.+)", normalized
        )
        if match:
            return result(
                "visualization_lookup",
                chart_type="scatter",
                columns=(column(match[1]), column(match[2])),
            )
        match = re.fullmatch(
            r"(?:create|generate|make) (?:me )?(?:a |an )?"
            r"(histogram|box|bar|scatter|line|pie|donut|area)(?: chart| graph| plot)? "
            r"(?:of|for|using) (.+)",
            normalized,
        )
        if match:
            kind, requested = match[1], match[2]
            parts = re.split(r"\s+(?:by|against|versus|vs\.?|and)\s+", requested, maxsplit=1)
            first = column(parts[0])
            second = column(parts[1]) if len(parts) == 2 else None
            if kind in {"bar", "line", "area"} and second is not None:
                return result(
                    "create_chart",
                    chart_type=kind,
                    x_column=second,
                    y_column=first,
                    aggregation="mean" if kind == "bar" else None,
                )
            return result(
                "create_chart",
                chart_type=kind,
                x_column=first,
                y_column=second,
                aggregation="count" if kind in {"bar", "pie", "donut"} and second is None else None,
            )
        match = re.fullmatch(r"show (.+) over time", normalized)
        if match:
            return result("visualization_lookup", chart_type="line", columns=(column(match[1]),))
        match = re.fullmatch(
            r"show (histogram|box|bar|scatter|line|missingness_bar|pie|donut|area|"
            r"correlation_heatmap) charts?",
            normalized,
        )
        if match:
            return result("visualization_lookup", chart_type=match[1])
        match = re.fullmatch(r"(?:show|show me) (.+)", normalized)
        if match and column(match[1]) in names:
            name = column(match[1])
            return Parsed(
                status="clarification",
                summary="Choose the analysis you want for this column.",
                choices=(
                    f"Average {name}",
                    f"Sum {name}",
                    f"Describe {name}",
                    f"Show the distribution of {name}",
                ),
            )
        if normalized == "which category appears most frequently":
            return Parsed(
                status="clarification",
                summary="Specify a categorical column.",
                choices=tuple(f"Show top categories in {n}" for n in names[:4]),
            )
        if re.fullmatch(r"(?:show|create a chart of) .+ by .+", normalized):
            return Parsed(
                status="clarification",
                summary=(
                    "Specify a chart type and columns, for example: "
                    "create a bar chart of salary by department."
                ),
            )
    except ValueError:
        return Parsed(
            status="clarification",
            summary=(
                "The request or column name is ambiguous. "
                "Use an exact column name and a supported operation."
            ),
        )
    return Parsed()
