"""Stable category identity: local ``categories.id`` internally, names only for display."""

from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from src.models import Category, CategoryGroup


class CategoryDirectory:
    """All categories of a plan, loaded once, for id <-> name resolution."""

    def __init__(self, db: Session, plan_id: str):
        self._by_id: Dict[str, Category] = {}
        self._ids_by_name: Dict[str, List[str]] = {}
        rows = (
            db.query(Category)
            .join(CategoryGroup, Category.category_group_id == CategoryGroup.id)
            .filter(CategoryGroup.plan_id == plan_id)
            .all()
        )
        for c in rows:
            self._by_id[c.id] = c
            if not c.deleted:
                self._ids_by_name.setdefault(c.name, []).append(c.id)

    def __contains__(self, category_id: Optional[str]) -> bool:
        return bool(category_id) and category_id in self._by_id

    def name(self, category_id: Optional[str]) -> Optional[str]:
        c = self._by_id.get(category_id or "")
        return c.name if c else None

    def ynab_id(self, category_id: Optional[str]) -> Optional[str]:
        c = self._by_id.get(category_id or "")
        return c.ynab_category_id if c else None

    def is_deleted(self, category_id: Optional[str]) -> bool:
        c = self._by_id.get(category_id or "")
        return bool(c and c.deleted)

    def resolve_name(self, name: Optional[str]) -> Optional[str]:
        """The id of the single live category with this name, or None when absent or ambiguous."""
        ids = self._ids_by_name.get(name or "", [])
        return ids[0] if len(ids) == 1 else None

    def identify(self, label: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
        """(id, display name) for a label that is an id, or a legacy/rule name resolved uniquely."""
        if not label:
            return None, None
        if label in self._by_id:
            return label, self._by_id[label].name
        category_id = self.resolve_name(label)
        return category_id, label


# ---------------------------------------------------------------------------
# Creating a category in YNAB from the app
# ---------------------------------------------------------------------------

# YNAB's own groups, which hold no ordinary spending categories
INTERNAL_GROUPS = frozenset({"Internal Master Category", "Credit Card Payments", "Hidden Categories"})


class CategoryError(Exception):
    """A category cannot be created; the message says why in plain terms."""


def _same_name(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def create_category(db: Session, client, plan, name: str, group_id: str) -> Tuple[Category, bool]:
    """Create a category in YNAB and store it under YNAB's ID; ``(category, existing)``.

    A live category of the plan with the same name (ignoring case and surrounding spaces) is returned instead,
    without calling YNAB. YNAB errors propagate and nothing is stored. The caller commits.
    """
    name = (name or "").strip()
    if not name:
        raise CategoryError("Enter a category name.")
    live = (db.query(Category).join(CategoryGroup, Category.category_group_id == CategoryGroup.id)
            .filter(CategoryGroup.plan_id == plan.id, Category.deleted == False).all())  # noqa: E712
    for category in live:
        if _same_name(category.name, name):
            return category, True
    group = db.get(CategoryGroup, group_id)
    if group is None or group.plan_id != plan.id or group.deleted:
        raise CategoryError("This category group was not found in the budget. Sync and try again.")
    if group.name in INTERNAL_GROUPS:
        raise CategoryError(f"Categories cannot be added to YNAB's internal group '{group.name}'.")
    created = client.create_category(plan.ynab_plan_id, group.ynab_category_group_id, name)
    ynab_id = created.get("id")
    if not ynab_id:
        raise CategoryError("YNAB did not return the new category. Sync to see whether it was created.")
    category = db.query(Category).filter(Category.ynab_category_id == ynab_id).first()
    if category is None:                       # a sync may have stored it meanwhile
        category = Category(category_group_id=group.id, ynab_category_id=ynab_id, name=created.get("name") or name)
        db.add(category)
        db.flush()
    return category, False
