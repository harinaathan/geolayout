from app.actions import apply_actions
from app.constraints import coverage_summary, evaluate
from app.llm import Action, fallback_parse
from app.models import Constraint, ConstraintRule, Project, Shape, Zone


def test_zone_clamped_inside_site():
    p = Project()
    p.site.width, p.site.height = 10, 10
    p.zones.append(Zone(name="A", type="bedroom", shape=Shape(x=8, y=8, width=5, height=5)))
    p, violations = evaluate(p)
    z = p.zones[0]
    assert z.shape.x + z.shape.width <= p.site.width + 1e-6
    assert z.shape.y + z.shape.height <= p.site.height + 1e-6
    assert any(v.auto_fixed for v in violations)


def test_overlap_detected():
    p = Project()
    p.site.width, p.site.height = 20, 20
    p.zones.append(Zone(name="A", type="bedroom", shape=Shape(x=0, y=0, width=5, height=5)))
    p.zones.append(Zone(name="B", type="bedroom", shape=Shape(x=2, y=2, width=5, height=5)))
    _, violations = evaluate(p)
    assert any(v.rule == ConstraintRule.NO_OVERLAP and v.severity == "error" for v in violations)


def test_min_area_violation():
    p = Project()
    p.site.width, p.site.height = 20, 20
    z = Zone(name="Tiny", type="bedroom", shape=Shape(x=0, y=0, width=1, height=1))
    z.constraints.append(Constraint(rule=ConstraintRule.MIN_AREA, value=10))
    p.zones.append(z)
    _, violations = evaluate(p)
    assert any(v.rule == ConstraintRule.MIN_AREA for v in violations)


def test_coverage_ratio_violation():
    p = Project()
    p.site.width, p.site.height = 10, 10  # 100 sqm site
    p.zones.append(Zone(name="Big", type="warehouse_bay", shape=Shape(x=0, y=0, width=9, height=9)))  # 81 sqm
    p.constraints_global.append(Constraint(rule=ConstraintRule.MAX_COVERAGE_RATIO, value=0.5))
    _, violations = evaluate(p)
    assert any(v.rule == ConstraintRule.MAX_COVERAGE_RATIO for v in violations)


def test_coverage_summary():
    p = Project()
    p.site.width, p.site.height = 10, 10
    p.zones.append(Zone(name="A", type="bedroom", shape=Shape(x=0, y=0, width=5, height=5)))
    s = coverage_summary(p)
    assert s["site_area_sqm"] == 100
    assert s["built_area_sqm"] == 25
    assert s["coverage_ratio"] == 0.25


def test_apply_template_action_populates_zones():
    p = Project()
    p.site.width, p.site.height = 25, 25
    apply_actions(p, [Action(action="apply_template", structure_type="residential_3bhk")])
    assert len(p.zones) > 0
    assert p.structure_type == "residential_3bhk"
    # global defaults should have been seeded
    assert any(c.rule == ConstraintRule.MAX_COVERAGE_RATIO for c in p.constraints_global)


def test_fallback_parse_create_house():
    p = Project()
    actions, reply = fallback_parse("design a 3bhk house on a 15x20m site", p)
    kinds = [a.action for a in actions]
    assert "set_site" in kinds
    assert "apply_template" in kinds


def test_fallback_parse_add_zone():
    p = Project()
    actions, reply = fallback_parse("add a bedroom", p)
    assert len(actions) == 1
    assert actions[0].action == "add_zone"
    assert actions[0].zone_type == "bedroom"


def test_fallback_parse_setback():
    p = Project()
    actions, reply = fallback_parse("set setback to 2m", p)
    assert actions[0].action == "set_global_constraint"
    assert actions[0].rule == ConstraintRule.MIN_SETBACK
    assert actions[0].value == 2.0
