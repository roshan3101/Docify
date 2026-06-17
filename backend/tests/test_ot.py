import pytest
from app.domain.commands import InsertCommand, DeleteCommand, FormatCommand
from app.ot.rich_text_ot import RichTextOTStrategy

ot = RichTextOTStrategy()


# ── Insert vs Insert ──────────────────────────────────────────────────────────

def test_insert_insert_a_before_b():
    op_a = InsertCommand(position=1, chars="X")
    op_b = InsertCommand(position=5, chars="YY")
    result = ot.transform(op_a, op_b)
    assert result.position == 1  # a is before b, no shift


def test_insert_insert_a_after_b():
    op_a = InsertCommand(position=5, chars="X")
    op_b = InsertCommand(position=2, chars="YY")
    result = ot.transform(op_a, op_b)
    assert result.position == 7  # shifted right by len("YY") = 2


def test_insert_insert_same_position_b_wins():
    op_a = InsertCommand(position=3, chars="X")
    op_b = InsertCommand(position=3, chars="YY")
    result = ot.transform(op_a, op_b)
    assert result.position == 5  # a shifts right, b wins tie


def test_insert_insert_preserves_chars():
    op_a = InsertCommand(position=5, chars="Hello")
    op_b = InsertCommand(position=2, chars="AB")
    result = ot.transform(op_a, op_b)
    assert result.chars == "Hello"


# ── Insert vs Delete ──────────────────────────────────────────────────────────

def test_insert_delete_a_before_b():
    op_a = InsertCommand(position=1, chars="X")
    op_b = DeleteCommand(position=4, length=3)
    result = ot.transform(op_a, op_b)
    assert result.position == 1  # a is before b, no shift


def test_insert_delete_a_after_b():
    op_a = InsertCommand(position=8, chars="X")
    op_b = DeleteCommand(position=2, length=3)
    result = ot.transform(op_a, op_b)
    assert result.position == 5  # shifted left by 3


def test_insert_delete_a_inside_deleted_range():
    op_a = InsertCommand(position=4, chars="X")
    op_b = DeleteCommand(position=2, length=5)
    result = ot.transform(op_a, op_b)
    assert result.position == 2  # clamped to start of deleted range


# ── Delete vs Insert ──────────────────────────────────────────────────────────

def test_delete_insert_b_before_a():
    op_a = DeleteCommand(position=5, length=3)
    op_b = InsertCommand(position=2, chars="XX")
    result = ot.transform(op_a, op_b)
    assert result.position == 7  # shifted right by 2
    assert result.length == 3


def test_delete_insert_b_after_a():
    op_a = DeleteCommand(position=2, length=3)
    op_b = InsertCommand(position=8, chars="XX")
    result = ot.transform(op_a, op_b)
    assert result.position == 2
    assert result.length == 3


def test_delete_insert_b_inside_a_range():
    op_a = DeleteCommand(position=2, length=5)
    op_b = InsertCommand(position=4, chars="XX")
    result = ot.transform(op_a, op_b)
    assert result.position == 2
    assert result.length == 7  # expanded by len("XX")


# ── Delete vs Delete ──────────────────────────────────────────────────────────

def test_delete_delete_no_overlap_a_before_b():
    op_a = DeleteCommand(position=1, length=2)
    op_b = DeleteCommand(position=6, length=3)
    result = ot.transform(op_a, op_b)
    assert result.position == 1
    assert result.length == 2


def test_delete_delete_no_overlap_a_after_b():
    op_a = DeleteCommand(position=8, length=2)
    op_b = DeleteCommand(position=2, length=3)
    result = ot.transform(op_a, op_b)
    assert result.position == 5  # shifted left by 3
    assert result.length == 2


def test_delete_delete_partial_overlap_b_after_a_start():
    # a=[2,7), b=[4,8) — overlap is [4,7), surviving part of a is [2,4)
    op_a = DeleteCommand(position=2, length=5)
    op_b = DeleteCommand(position=4, length=4)
    result = ot.transform(op_a, op_b)
    assert result.position == 2
    assert result.length == 2  # only [2,4) survives


def test_delete_delete_partial_overlap_b_before_a_start():
    # a=[4,8), b=[2,6) — overlap is [4,6), surviving part of a is [6,8) → shifts to 2
    op_a = DeleteCommand(position=4, length=4)
    op_b = DeleteCommand(position=2, length=4)
    result = ot.transform(op_a, op_b)
    assert result.position == 2
    assert result.length == 2


def test_delete_delete_a_fully_inside_b():
    # a=[3,5), b=[2,8) — a is entirely consumed
    op_a = DeleteCommand(position=3, length=2)
    op_b = DeleteCommand(position=2, length=6)
    result = ot.transform(op_a, op_b)
    assert result is None


def test_delete_delete_identical_ops():
    op_a = DeleteCommand(position=3, length=4)
    op_b = DeleteCommand(position=3, length=4)
    result = ot.transform(op_a, op_b)
    assert result is None


# ── Format vs Insert/Delete ───────────────────────────────────────────────────

def test_format_insert_b_before_format():
    op_a = FormatCommand(position=5, length=3, attributes={"bold": True})
    op_b = InsertCommand(position=2, chars="XX")
    result = ot.transform(op_a, op_b)
    assert result.position == 7  # shifted right by 2
    assert result.length == 3


def test_format_insert_b_after_format():
    op_a = FormatCommand(position=2, length=3, attributes={"bold": True})
    op_b = InsertCommand(position=8, chars="XX")
    result = ot.transform(op_a, op_b)
    assert result.position == 2  # no shift


def test_format_delete_b_before_format():
    op_a = FormatCommand(position=5, length=3, attributes={"italic": True})
    op_b = DeleteCommand(position=1, length=3)
    result = ot.transform(op_a, op_b)
    assert result.position == 2  # shifted left by 3


def test_format_delete_b_after_format():
    op_a = FormatCommand(position=2, length=3, attributes={"italic": True})
    op_b = DeleteCommand(position=8, length=2)
    result = ot.transform(op_a, op_b)
    assert result.position == 2  # no shift


# ── Command execute / inverse ─────────────────────────────────────────────────

def test_insert_execute():
    content = [{"insert": "A"}, {"insert": "B"}, {"insert": "C"}]
    cmd = InsertCommand(position=1, chars="X")
    result = cmd.execute(content)
    assert result[1] == {"insert": "X", "attributes": {}}


def test_delete_execute():
    content = [{"insert": "A"}, {"insert": "B"}, {"insert": "C"}]
    cmd = DeleteCommand(position=1, length=1)
    result = cmd.execute(content)
    assert len(result) == 2
    assert result[1] == {"insert": "C"}


def test_insert_inverse_is_delete():
    cmd = InsertCommand(position=3, chars="Hello")
    inv = cmd.inverse()
    assert isinstance(inv, DeleteCommand)
    assert inv.position == 3
    assert inv.length == 5


def test_delete_inverse_is_insert():
    cmd = DeleteCommand(position=3, length=2, deleted_chars="Hi")
    inv = cmd.inverse()
    assert isinstance(inv, InsertCommand)
    assert inv.position == 3
    assert inv.chars == "Hi"


# ── Validation ────────────────────────────────────────────────────────────────

def test_insert_validate_negative_position():
    with pytest.raises(ValueError):
        InsertCommand(position=-1, chars="X").validate()


def test_insert_validate_empty_chars():
    with pytest.raises(ValueError):
        InsertCommand(position=0, chars="").validate()


def test_delete_validate_zero_length():
    with pytest.raises(ValueError):
        DeleteCommand(position=0, length=0).validate()
