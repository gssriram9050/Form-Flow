"""
Conditional Logic Evaluation Engine.

Evaluates field dependencies (trigger values vs comparison rules) and computes
visibility and requirement states for all fields in a form version.
"""
import uuid
from typing import Dict, Any, List, Tuple, Optional
from collections import defaultdict


def get_candidate_values(submitted_value: Any, trigger_field: Any = None) -> List[Any]:
    """
    Extract candidate values for evaluating conditions against dropdown / radio / choice fields.
    Matches against both option_value and its corresponding option_label (case-insensitive trimmed).
    """
    candidates = []
    if submitted_value is not None:
        candidates.append(submitted_value)

    if trigger_field is not None and submitted_value is not None:
        options = getattr(trigger_field, "options", None)
        if options is None and isinstance(trigger_field, dict):
            options = trigger_field.get("options")

        if options:
            sub_items = submitted_value if isinstance(submitted_value, (list, tuple, set)) else [submitted_value]
            for item in sub_items:
                clean_item = str(item).strip().lower()
                clean_item_norm = clean_item.replace("_", " ").replace("-", " ")
                for opt in options:
                    opt_lbl = getattr(opt, "label", None) if not isinstance(opt, dict) else opt.get("label")
                    opt_val = getattr(opt, "value", None) if not isinstance(opt, dict) else opt.get("value")
                    clean_opt_lbl = str(opt_lbl).strip().lower() if opt_lbl is not None else ""
                    clean_opt_val = str(opt_val).strip().lower() if opt_val is not None else ""
                    clean_opt_lbl_norm = clean_opt_lbl.replace("_", " ").replace("-", " ")
                    clean_opt_val_norm = clean_opt_val.replace("_", " ").replace("-", " ")

                    if (
                        clean_item == clean_opt_val
                        or clean_item == clean_opt_lbl
                        or clean_item_norm == clean_opt_val_norm
                        or clean_item_norm == clean_opt_lbl_norm
                    ):
                        if opt_val is not None:
                            candidates.append(opt_val)
                        if opt_lbl is not None:
                            candidates.append(opt_lbl)

    # Also add normalized underscore/space versions of string candidates
    extra = []
    for c in candidates:
        if isinstance(c, str):
            extra.append(c.replace("_", " "))
            extra.append(c.replace(" ", "_"))
    candidates.extend(extra)

    # Deduplicate while preserving order
    seen = set()
    unique_candidates = []
    for c in candidates:
        key = str(c).strip().lower()
        if key not in seen:
            seen.add(key)
            unique_candidates.append(c)
    return unique_candidates


def evaluate_operator(
    operator: str,
    comparison_value: Optional[str],
    submitted_value: Any,
    candidate_values: Optional[List[Any]] = None
) -> bool:
    """
    Evaluate a single condition operator against a submitted field value and candidate values.
    Operators: equals, not_equals, contains, greater_than, is_empty.
    Matches dropdown/radio against both option_value and option_label.
    """
    clean_op = operator.strip().lower()

    if clean_op == "is_empty":
        if submitted_value is None:
            return True
        if isinstance(submitted_value, str):
            return len(submitted_value.strip()) == 0
        if isinstance(submitted_value, (list, dict, set, tuple)):
            return len(submitted_value) == 0
        return False

    candidates = candidate_values if candidate_values is not None else get_candidate_values(submitted_value)

    if clean_op == "equals":
        if submitted_value is None:
            return comparison_value is None or comparison_value == ""
        # Check if submitted_value is a multi-item list where no candidates were expanded
        if isinstance(submitted_value, list) and not candidate_values and len(submitted_value) > 1:
            return False

        clean_comp = str(comparison_value).strip().lower() if comparison_value is not None else ""
        clean_comp_norm = clean_comp.replace("_", " ").replace("-", " ")

        for cand in candidates:
            if cand is None:
                continue
            # Try numeric equality
            if comparison_value is not None:
                try:
                    if float(cand) == float(comparison_value):
                        return True
                except (ValueError, TypeError):
                    pass
            # Case-insensitive trimmed string equality and normalized check
            cand_str = str(cand).strip().lower()
            cand_norm = cand_str.replace("_", " ").replace("-", " ")
            if cand_str == clean_comp or cand_norm == clean_comp_norm:
                return True

        return False

    if clean_op == "not_equals":
        return not evaluate_operator("equals", comparison_value, submitted_value, candidates)

    if clean_op == "contains":
        if submitted_value is None:
            return False
        clean_comp = str(comparison_value).strip().lower() if comparison_value is not None else ""
        clean_comp_norm = clean_comp.replace("_", " ").replace("-", " ")
        if not clean_comp:
            return False

        for cand in candidates:
            if cand is None:
                continue
            cand_str = str(cand).strip().lower()
            cand_norm = cand_str.replace("_", " ").replace("-", " ")
            if (
                clean_comp == cand_str
                or clean_comp_norm == cand_norm
                or clean_comp in cand_str
                or clean_comp_norm in cand_norm
                or cand_str in clean_comp
                or cand_norm in clean_comp_norm
            ):
                return True

        return False

    if clean_op == "greater_than":
        if submitted_value is None or comparison_value is None:
            return False
        # Try numeric comparison
        try:
            return float(submitted_value) > float(comparison_value)
        except (ValueError, TypeError):
            pass
        # Fall back to string comparison (e.g. ISO dates)
        try:
            return str(submitted_value).strip() > str(comparison_value).strip()
        except Exception:
            return False

    return False


def _get_rule_attr(rule: Any, attr: str) -> Any:
    """Helper to extract attribute from SQLAlchemy model or dict."""
    if isinstance(rule, dict):
        return rule.get(attr)
    return getattr(rule, attr, None)


def evaluate_single_rule(
    rule: Any,
    submitted_values: Dict[uuid.UUID, Any],
    fields_by_id: Optional[Dict[uuid.UUID, Any]] = None
) -> bool:
    """Evaluate whether a rule's condition is met."""
    trigger_id = _get_rule_attr(rule, "trigger_field_id")
    if isinstance(trigger_id, str):
        try:
            trigger_id = uuid.UUID(trigger_id)
        except ValueError:
            pass

    operator = _get_rule_attr(rule, "operator")
    comparison_value = _get_rule_attr(rule, "comparison_value")

    submitted_val = submitted_values.get(trigger_id)
    trigger_field = fields_by_id.get(trigger_id) if fields_by_id else None
    candidates = get_candidate_values(submitted_val, trigger_field)

    return evaluate_operator(operator, comparison_value, submitted_val, candidates)


def compute_form_state(
    rules: List[Any],
    fields: List[Any],
    submitted_values: Dict[uuid.UUID, Any]
) -> Tuple[Dict[uuid.UUID, bool], Dict[uuid.UUID, bool]]:
    """
    Computes (visibility_map, required_map) for all fields given their rules and answers.

    Visibility Rules:
    - If a field is targeted by 'show' rule(s): it is visible ONLY IF at least one show rule evaluates to True.
    - If a field is targeted by 'hide' rule(s) (and no show rules): it is hidden IF ANY hide rule evaluates to True.
    - If a field has both show and hide rules: if any hide rule is True, it is hidden; else visible if any show rule is True.
    - If a field has no visibility rules: its visibility equals (not field.is_hidden).

    Requirement Rules:
    - If a field is NOT visible (hidden): it is NEVER required (required = False).
    - If a field is visible:
      - required = (base field.is_required) OR (any 'require' rule targeting this field evaluates to True).
    """
    fields_by_id: Dict[uuid.UUID, Any] = {}
    for f in fields:
        fid = f.id if hasattr(f, "id") else f.get("id")
        if isinstance(fid, str):
            try:
                fid = uuid.UUID(fid)
            except ValueError:
                pass
        fields_by_id[fid] = f

    show_rules = defaultdict(list)
    hide_rules = defaultdict(list)
    require_rules = defaultdict(list)

    for r in rules:
        target_id = _get_rule_attr(r, "target_field_id")
        if isinstance(target_id, str):
            try:
                target_id = uuid.UUID(target_id)
            except ValueError:
                pass
        action = (_get_rule_attr(r, "action") or "").strip().lower()

        if action == "show":
            show_rules[target_id].append(r)
        elif action == "hide":
            hide_rules[target_id].append(r)
        elif action == "require":
            require_rules[target_id].append(r)

    visibility_map: Dict[uuid.UUID, bool] = {}
    required_map: Dict[uuid.UUID, bool] = {}

    for f in fields:
        fid = f.id if hasattr(f, "id") else f["id"]
        if isinstance(fid, str):
            try:
                fid = uuid.UUID(fid)
            except ValueError:
                pass

        base_hidden = bool(f.is_hidden if hasattr(f, "is_hidden") else f.get("is_hidden", False))
        base_required = bool(f.is_required if hasattr(f, "is_required") else f.get("is_required", False))

        f_show = show_rules.get(fid, [])
        f_hide = hide_rules.get(fid, [])
        f_require = require_rules.get(fid, [])

        # Determine visibility
        if f_show and f_hide:
            any_hide_true = any(evaluate_single_rule(r, submitted_values, fields_by_id) for r in f_hide)
            if any_hide_true:
                is_visible = False
            else:
                is_visible = any(evaluate_single_rule(r, submitted_values, fields_by_id) for r in f_show)
        elif f_show:
            is_visible = any(evaluate_single_rule(r, submitted_values, fields_by_id) for r in f_show)
        elif f_hide:
            any_hide_true = any(evaluate_single_rule(r, submitted_values, fields_by_id) for r in f_hide)
            is_visible = not any_hide_true
        else:
            is_visible = not base_hidden

        visibility_map[fid] = is_visible

        # Determine requirement
        if not is_visible:
            required_map[fid] = False
        else:
            if f_require:
                any_require_true = any(evaluate_single_rule(r, submitted_values, fields_by_id) for r in f_require)
                required_map[fid] = base_required or any_require_true
            else:
                required_map[fid] = base_required

    return visibility_map, required_map
