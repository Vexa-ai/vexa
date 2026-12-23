"""The sign-up answer is one fixed word; anything else is refused."""
import pytest
from pydantic import ValidationError

from vexa_identity.accounts.users import UserAdminPatch


def test_a_fixed_answer_is_kept_alone():
    patch = UserAdminPatch(data={"signup_want": "agent"})
    assert patch.data.model_dump(exclude_unset=True) == {"signup_want": "agent"}


@pytest.mark.parametrize("data", [{"signup_want": "I sell shoes"}, {"signup_want": ["agent"]}, {"other": "agent"}])
def test_anything_else_is_refused(data):
    with pytest.raises(ValidationError):
        UserAdminPatch(data=data)


def test_the_dashboards_test_deliveries_are_kept_and_bounded():
    rows = [{"id": "t1", "event": "test", "status": "delivered"}]
    assert UserAdminPatch(data={"webhook_deliveries": rows}).data.model_dump(exclude_unset=True) == {"webhook_deliveries": rows}
    with pytest.raises(ValidationError):
        UserAdminPatch(data={"webhook_deliveries": rows * 101})
