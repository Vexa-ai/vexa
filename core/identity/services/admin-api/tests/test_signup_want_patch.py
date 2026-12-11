"""The start page's answer is one fixed word; anything else is refused."""
import pytest
from pydantic import ValidationError

from admin_api.app.main import UserAdminPatch


def test_a_fixed_answer_is_kept_alone():
    patch = UserAdminPatch(data={"signup_want": "agent"})
    assert patch.data.model_dump(exclude_unset=True) == {"signup_want": "agent"}


@pytest.mark.parametrize("data", [{"signup_want": "I sell shoes"}, {"signup_want": ["agent"]}, {"other": "agent"}])
def test_anything_else_is_refused(data):
    with pytest.raises(ValidationError):
        UserAdminPatch(data=data)
