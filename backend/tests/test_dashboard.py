"""Dashboard domain, atomic repository, limits, ordering and concurrency."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.app.dashboard.errors import DashboardError
from backend.app.dashboard.models import DashboardCreate, DashboardWidget
from backend.app.dashboard.repository import InMemoryDashboardRepository


def widget(**changes: object) -> DashboardWidget:
    return DashboardWidget.model_validate(
        {
            "widget_id": "w1",
            "chart_id": "chart-a",
            "x": 0,
            "y": 0,
            "width": 6,
            "height": 4,
            **changes,
        }
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"x": -1},
        {"y": -1},
        {"width": 0},
        {"height": 0},
        {"width": 13},
        {"height": 121},
        {"width": 0.1},
        {"height": 0.1},
        {"x": 7},
        {"y": 118},
        {"x": float("nan")},
        {"height": float("inf")},
        {"y": True},
        {"width": "6"},
        {"widget_id": "../oops"},
        {"widget_id": ""},
        {"chart_id": ""},
        {"chart_id": "x" * 101},
        {"plotly_spec": {}},
        {"__proto__": {}},
        {"title": " "},
        {"title": "x" * 161},
        {"border_color": "red"},
        {"background_color": "url(https://example.com)"},
        {"colors": ["#12345g"]},
        {"colors": ["#123456"] * 13},
    ],
)
def test_invalid_widget(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        widget(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"name": "  "},
        {"name": "x" * 101},
        {"description": "x" * 1001},
        {"dataset_id": str(uuid4())},
        {"code": "alert(1)"},
        {"name": 123},
    ],
)
def test_invalid_configuration(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DashboardCreate.model_validate(changes)


def test_duplicate_references_overlap_and_limits() -> None:
    first = widget()
    for second in [
        widget(x=6, chart_id="other"),
        widget(x=6, widget_id="other"),
        widget(x=5, widget_id="other", chart_id="other"),
    ]:
        with pytest.raises(ValidationError):
            DashboardCreate(widgets=(first, second))
    with pytest.raises(ValidationError):
        DashboardCreate(
            widgets=tuple(
                widget(widget_id=f"w{i}", chart_id=f"c{i}", x=0, y=i * 3, height=3)
                for i in range(31)
            )
        )


def test_canonical_order_is_independent_of_random_identity() -> None:
    a = widget(widget_id="z")
    b = widget(widget_id="a", chart_id="chart-b", x=6)
    first = DashboardCreate(name="  Sales  ", description=" hi ", widgets=(b, a)).canonical()
    second = DashboardCreate(name="Sales", description="hi", widgets=(a, b)).canonical()
    assert first == second
    assert first.widgets[0].widget_id == "z"
    assert DashboardCreate().widgets == ()


def test_repository_lifecycle_and_isolation() -> None:
    repo = InMemoryDashboardRepository()
    owner = uuid4()
    other = uuid4()
    saved = repo.create(owner, DashboardCreate(widgets=(widget(),)))
    assert repo.get(owner, saved.dashboard_id) == saved
    assert repo.list(owner) == (saved,)
    assert repo.list(other) == ()
    for action in (
        lambda: repo.get(other, saved.dashboard_id),
        lambda: repo.update(other, saved.dashboard_id, DashboardCreate(), 1),
        lambda: repo.delete(other, saved.dashboard_id),
    ):
        with pytest.raises(DashboardError) as exc:
            action()
        assert exc.value.status_code == 404
    # Defensive copies protect records even from deliberately bypassing Pydantic's freeze.
    object.__setattr__(saved, "name", "Tampered")
    assert repo.get(owner, saved.dashboard_id).name == "Untitled dashboard"
    updated = repo.update(owner, saved.dashboard_id, DashboardCreate(name="Updated"), 1)
    assert updated.version == 2 and updated.created_at == saved.created_at
    assert updated.updated_at >= updated.created_at
    with pytest.raises(DashboardError) as exc:
        repo.update(owner, saved.dashboard_id, DashboardCreate(name="Stale"), 1)
    assert exc.value.status_code == 409
    assert repo.get(owner, saved.dashboard_id) == updated
    repo.delete(owner, saved.dashboard_id)
    assert not repo.list(owner)
    with pytest.raises(DashboardError):
        repo.delete(owner, saved.dashboard_id)


def test_atomic_compare_and_swap() -> None:
    repo = InMemoryDashboardRepository()
    owner = uuid4()
    saved = repo.create(owner, DashboardCreate())

    def update(name: str) -> int:
        try:
            repo.update(owner, saved.dashboard_id, DashboardCreate(name=name), 1)
            return 200
        except DashboardError as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(update, ["First", "Second"])) == [200, 409]
    assert repo.get(owner, saved.dashboard_id).version == 2


def test_dashboard_count_limit_and_repository_lifetime() -> None:
    repo = InMemoryDashboardRepository()
    owner = uuid4()
    for _ in range(100):
        repo.create(owner, DashboardCreate())
    with pytest.raises(DashboardError):
        repo.create(owner, DashboardCreate())
    assert len(repo.list(owner)) == 100
    assert not InMemoryDashboardRepository().list(owner)


def test_fractional_widget_dimensions_survive_serialization() -> None:
    item = widget(x=0.125, y=1.25, width=5.375, height=3.625)
    config = DashboardCreate(widgets=(item,))
    assert DashboardCreate.model_validate_json(config.model_dump_json()).widgets == (item,)


def test_small_and_tall_charts_are_supported() -> None:
    assert widget(width=0.75, height=0.75).width == 0.75
    assert widget(height=30).height == 30
